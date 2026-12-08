"""Liveness classification, dedup keys and the applied-here precheck. Pure functions, no network.
A false 'expired' is worse than a miss, so only definitive signals expire a role; everything else stays 'uncertain'."""
import datetime as dt, hashlib, re, urllib.parse

# ---- liveness -------------------------------------------------------------
BOT_WALL = re.compile(r'just a moment|checking your browser|cf-ray|ray id|captcha|are you a robot|access denied|verify you are human', re.I)
HARD_EXPIRED = re.compile(
    r'no longer (?:available|accepting)|(?:has|have) been filled(?! out)|position (?:is )?filled|(?:has|have) expired|\bis closed\b(?!-loop)|'
    r'no longer open|vacancy (?:is )?closed|applications? (?:are |is )?closed|'
    r'nicht mehr verf\u00fcgbar|stelle (?:wurde )?besetzt|n.est plus disponible|offre pourvue|niet meer beschikbaar|vacature vervuld|'
    r'ya no est\u00e1 disponible|vaga encerrada|n\u00e3o est\u00e1 mais dispon\u00edvel', re.I)
SOFT_EXPIRED = re.compile(r'job expired|expired job|posting expired|\b\d+\s+jobs? found\b|no jobs? found', re.I)
GENERIC_PATHS = {'', '/', '/careers', '/careers/', '/jobs', '/jobs/', '/vacancies', '/vacancies/', '/search', '/job-search'}
SIGNIN = re.compile(r'/(?:log-?in|sign-?in|sso|auth)\b', re.I)
UNCERTAIN_STATUS = {401, 403, 429, 451}

def _title_named(body, title, ratio=0.6):
    words = [w for w in re.findall(r'[a-z0-9]+', (title or '').lower()) if len(w) > 2]
    if not words: return False
    low = body.lower()
    return sum(1 for w in words if w in low) / len(words) >= ratio

def classify_liveness(status, final_url, body, apply_controls, expected_title=None, deadline=None, today=None, job_id_in_url=True):
    """Return (verdict, reason); verdict in active|expired|uncertain."""
    today = today or dt.date.today(); body = body or ''
    if status in (404, 410): return 'expired', 'http_%d' % status
    if BOT_WALL.search(body): return 'uncertain', 'bot_wall'
    if status in UNCERTAIN_STATUS or (status or 0) >= 500: return 'uncertain', 'http_%s_throttled_or_error' % status
    path = urllib.parse.urlparse(final_url or '').path
    if SIGNIN.search(path): return 'uncertain', 'signin_redirect'
    if (path.lower() in GENERIC_PATHS or not job_id_in_url) and not _title_named(body, expected_title):
        return 'expired', 'redirected_to_listing_title_absent'
    if HARD_EXPIRED.search(body): return 'expired', 'hard_banner'
    if deadline and deadline < today: return 'expired', 'past_deadline'
    if apply_controls: return 'active', 'apply_control'
    if SOFT_EXPIRED.search(body): return 'expired', 'soft_banner_no_apply'
    if len(body.split()) < 50: return 'uncertain', 'too_little_text'
    return 'uncertain', 'content_without_apply_control'

def next_missing_runs(prev, present, feed_state):
    """Consecutive-miss counter. Only a COMPLETE_EXPLICIT feed can count an absence."""
    if present: return 0
    return prev + 1 if feed_state == 'COMPLETE_EXPLICIT' else prev

def feed_status(missing_runs, n=3):
    return 'expired' if missing_runs >= n else 'uncertain'

# ---- dedup keys -----------------------------------------------------------
TRACK = re.compile(r'^(?:utm_.*|gh_src|lever-source|lever-origin|source|ref|fbclid|gclid|trk|src|referrer)$', re.I)

def normalize_url(url):
    p = urllib.parse.urlsplit(url.strip())
    q = sorted((k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not TRACK.match(k))
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/') or '/', urllib.parse.urlencode(q), ''))

def workday_req_key(url):
    p = urllib.parse.urlsplit(url)
    if 'myworkdayjobs.com' not in p.netloc.lower(): return None
    m = re.search(r'_((?:JR|R)-?\d+)(?:-\d+)?$', p.path.rstrip('/'))
    return m.group(1) if m else None

SUFFIX = {'ltd', 'limited', 'inc', 'plc', 'llc', 'dac', 'uc', 'gmbh', 'ireland', 'irl', 'uk', 'co', 'company', 'corp', 'corporation'}
def _tokens(name):
    t = re.findall(r'[a-z0-9]+', (name or '').lower().replace('&', ' and '))
    while t and t[-1] in SUFFIX: t.pop()
    return t

def company_title_key(company, title):
    return ' '.join(_tokens(company)) + '|' + ' '.join(re.findall(r'[a-z0-9]+', (title or '').lower()))

def simhash(text, min_words=12):
    w = re.findall(r'[a-z0-9]+', (text or '').lower())
    if len(w) < min_words: return None
    v = [0] * 64
    for i in range(len(w) - 2):
        h = int.from_bytes(hashlib.blake2b(' '.join(w[i:i + 3]).encode(), digest_size=8).digest(), 'big')
        for b in range(64): v[b] += 1 if (h >> b) & 1 else -1
    return sum(1 << b for b in range(64) if v[b] > 0)

def simhash_similarity(a, b):
    return 1 - bin(a ^ b).count('1') / 64

def dedup(jobs, threshold=0.92, window_days=90):
    """Return {duplicate_key: canonical_key}. Rules: same normalized URL, workday req key, company+title, or
    simhash >= threshold within window_days. Canonical is the earliest-seen job; the map points at the root."""
    jobs = sorted(jobs, key=lambda j: j['seen'])
    roots, out = [], {}
    for j in jobs:
        u = normalize_url(j['job_url']); wk = workday_req_key(j['job_url']); ct = company_title_key(j['company'], j['title']); sh = simhash(j.get('description'))
        hit = None
        for r in roots:
            if r['u'] == u or (wk and r['wk'] == wk) or r['ct'] == ct: hit = r; break
            if sh is not None and r['sh'] is not None and abs((j['seen'] - r['seen']).days) <= window_days and simhash_similarity(sh, r['sh']) >= threshold: hit = r; break
        if hit: out[j['key']] = hit['key']
        else: roots.append({'key': j['key'], 'u': u, 'wk': wk, 'ct': ct, 'sh': sh, 'seen': j['seen']})
    return out

# ---- applied-here precheck ------------------------------------------------
def applied_here(company, applied):
    """blocked=True on an exact normalized-name match (spaces ignored). A candidate that merely starts with an applied name
    returns review=True and blocked=False so a person decides. Never matches on substrings inside a word."""
    ct = _tokens(company)
    res = {'blocked': False, 'review': False, 'matched': None}
    if not ct: return res
    for a in applied:
        at = _tokens(a)
        if not at: continue
        if ''.join(ct) == ''.join(at): return {'blocked': True, 'review': False, 'matched': a}
        if len(ct) > len(at) and ct[:len(at)] == at and not res['review']: res = {'blocked': False, 'review': True, 'matched': a}
    return res
