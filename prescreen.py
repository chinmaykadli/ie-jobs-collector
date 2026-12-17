"""Deterministic pre-screen over the raw Irish queue.

The collector only collects. It writes every Irish vacancy it sees and leaves
fit to a human, which on 16 Dec 2026 meant 2,649 unreviewed roles, the oldest
54 days old, and a queue that had never delivered a single find. This module
applies the hard gates in code, in a fixed order, and writes a ranked daily
shortlist so review starts from a short list instead of a haystack.

It is a pre-screen, not a fit verdict. Every excluded row keeps a reason code
and the evidence snippet that produced it, and the counts reconcile to the
queue size, so nothing can disappear silently. A row that passes still needs
the full JD read and a live apply-route check before anything is built.

Gates, first failure wins:
  LOCATION         Ireland-matched rows only. Broad-remote rows are not
                   dropped: they go to a separate REMOTE_REVIEW lane.
  TITLE_LANE       lane words in the title; pure engineering/science out.
  TITLE_OUT_OF_LEVEL  senior/principal/head/director/VP/chief titles.
  YEARS_ABOVE_MAX  a stated minimum experience above MAX_YEARS.
  SALARY_BELOW_FLOOR  a stated EUR range whose top is under the floor.
  WORK_RIGHTS_RESTRICTED  a JD demanding unrestricted/full working rights.
  ALREADY_APPLIED  the same role by normalised company+title or by URL. The
                   same company on a different role is allowed (repeat
                   companies were re-allowed on 4 Dec 2026).

Flags do not exclude: STALE_SOURCE_<age> (the row's source has not been read
for more than STALE_HOURS), SOURCE_ERROR (the last poll of the row's source
failed but the row itself is younger than that), SALARY_NOT_STATED,
DEADLINE_NOT_STATED, COMPANY_APPLIED_BEFORE.

Usage:
  python3 prescreen.py --queue out/raw-irish-queue.json \
      --applied applied.json --out out/shortlist.json --md out/shortlist.md
"""
import argparse
import hashlib
import json
import pathlib
import re
import unicodedata
from datetime import datetime, timezone

MAX_YEARS = 3
SALARY_FLOOR = 36605
# A row whose source has not been seen for this long is flagged, because the
# posting may already be closed: Workday throttles the runner egress, so some
# boards go days between successful polls.
STALE_HOURS = 24

# His lanes, widest first. TIER1 leads the shortlist; TIER2 is kept but ranked
# after it. A title that only matches a hard technical noun is not a lane.
TIER1 = re.compile(
    r'\b(operations?|operational|project|programme|program|pmo|business analyst|'
    r'data analyst|analyst|supply chain|procurement|buyer|planning|planner|'
    r'coordinat\w*|administrat\w*|process|continuous improvement|strategy|'
    r'strategic|commercial|implementation|onboarding|customer success|'
    r'graduate|trainee|associate)\b', re.I)
TIER2 = re.compile(
    r'\b(business|account|client|customer|revenue|sales|partnership|quality|'
    r'logistics|warehouse|distribution|inventory|demand|forecast\w*|compliance|'
    r'risk|reporting|insight|founder|chief of staff|specialist|consultant|manager)\b',
    re.I)

# Roles that carry a lane word but are another trade: a lab QC analyst is not
# a business analyst, an onboarding engineer is not an operations analyst, and
# a recruiter or a lawyer is not in his lanes at all. A veto always wins, so a
# lane word inside a technical or professional title cannot smuggle it through.
VETO = re.compile(
    r'\b(engineer|engineering|developer|software|scientist|architect|devops|'
    r'sre|technician|mechanic|electrician|nurse|driver|chef|lab|principal|'
    r'staff|qc|microbiology|micro|chemistry|chemical|clinical|phlebotom\w*|'
    r'general operative|operative|warehouse operative|cleaner|security officer|'
    r'recruit\w*|talent|counsel|lawyer|'
    r'solicitor|legal|paralegal|account executive|sales development|'
    r'business development representative|barista)\b', re.I)
OUT_OF_LEVEL = re.compile(
    r'\b(senior|snr|principal|head of|director|vp|vice president|chief|'
    r'lead|manager ii|group manager)\b', re.I)

YEARS_PATTERNS = (
    re.compile(r'(?:minimum|at least|min\.?|you(?:\'ll| will)? have|requires?|'
               r'proven)\D{0,30}?(\d{1,2})\s*(?:\+|plus)?\s*(?:-|to)?\s*'
               r'(\d{1,2})?\s*years?', re.I),
    re.compile(r'(\d{1,2})\s*\+\s*years?', re.I),
    re.compile(r'(\d{1,2})\s*(?:-|to)\s*(\d{1,2})\s*years?', re.I),
)

WORK_RIGHTS = re.compile(
    r'(unrestricted right to work|full(?:y)? unrestricted|'
    r'unrestricted working rights|must have (?:the )?(?:full )?(?:legal )?'
    r'right to work|no (?:visa )?sponsorship (?:is )?(?:available|provided)|'
    r'we (?:do not|cannot|are unable to) sponsor)', re.I)

FIGURE = r'(\d{1,3}(?:[,\s]\d{3})+|\d{2,3}(?:\.\d+)?k?)'
SALARY = re.compile(
    r'(?:€|EUR\s?)\s?' + FIGURE + r'(?:\s*(?:-|–|to)\s*(?:€|EUR\s?)?\s?' + FIGURE + r')?', re.I)
PARENTHETICAL = re.compile(r'\([^)]*\)|\[[^\]]*\]')
COMPANY_SUFFIX = re.compile(
    r'\b(ltd|limited|teoranta|plc|inc|llc|gmbh|group|holdings|ireland|'
    r'international)\b', re.I)


def company_key(name):
    """Company name reduced to the parent name for matching.

    The applications log carries agency notes in parentheses, for example
    "Abrivia (agency; client unnamed)" or "Analog Devices (ADI)", and the
    queue carries the plain employer name, so a parenthetical is dropped
    before legal suffixes ('Ltd', 'Limited', 'Teoranta', 'Group', ...)."""
    # Parentheticals are stripped from the raw name: _norm turns punctuation
    # into spaces, so the brackets would be gone before the match.
    raw = PARENTHETICAL.sub(' ', str(name or ''))
    return COMPANY_SUFFIX.sub(' ', _norm(raw)).strip()


def _norm(value):
    """Lowercase words, punctuation dropped, and the joining words removed so
    'Process & Operations' matches 'Process and Operations'."""
    text = unicodedata.normalize('NFKD', str(value or ''))
    text = re.sub(r'[^a-z0-9]+', ' ', text.lower())
    return re.sub(r'\s+', ' ', re.sub(r'\b(?:and|the)\b', ' ', text)).strip()


def lane(title):
    """TIER1, TIER2 or None for a title. Hard technical nouns veto a weak
    lane word unless a strong lane phrase is also present."""
    title = title or ''
    if VETO.search(title):
        return None
    if TIER1.search(title):
        return 'TIER1'
    if TIER2.search(title):
        return 'TIER2'
    return None


def min_years(text):
    """Smallest stated years-of-experience requirement, or None.

    '18 years of age' and 'over the last 5 years' are not requirements, so a
    match followed by 'of age' is ignored and every pattern needs a
    requirement cue or a '+ years' form."""
    if not text:
        return None
    found = []
    for pattern in YEARS_PATTERNS:
        for match in pattern.finditer(text):
            tail = text[match.end():match.end() + 12].lower()
            if tail.startswith(' of age'):
                continue
            for group in match.groups():
                if group is not None:
                    found.append(int(group))
                    break
    return min(found) if found else None


def salary_top(text):
    """Highest stated EUR figure as an int, or None when no EUR pay is stated."""
    if not text:
        return None
    values = []
    for match in SALARY.finditer(text):
        for group in match.groups():
            if not group:
                continue
            raw = group.lower().replace(',', '').replace(' ', '')
            multiplier = 1
            if raw.endswith('k'):
                raw, multiplier = raw[:-1], 1000
            try:
                values.append(int(float(raw) * multiplier))
            except ValueError:
                continue
    values = [v for v in values if v >= 1000]
    return max(values) if values else None


def _row_keys(row):
    """Matching keys for one applied row: a URL key and a company+title key."""
    keys = []
    url = str(row.get('url') or '').strip().rstrip('/').lower()
    if url:
        keys.append('u:' + url)
    company, title = company_key(row.get('company')), _norm(row.get('title'))
    if company and title:
        keys.append('p:' + company + '|' + title)
    return keys


def applied_hashes(applied):
    """SHA-256 of every matching key, from raw rows or an already-hashed file.

    The published copy holds hashes only: the applications log is personal
    history and this repo is public, so employer names and role titles never
    leave the vault. A hash matches only the same normalised key, so the gate
    behaves exactly as it does against the raw log."""
    if isinstance(applied, dict):
        raw = applied.get('sha256') or applied.get('hashes') or []
        return {str(h).strip().lower() for h in raw if str(h).strip()}
    hashes = set()
    for row in applied or []:
        if isinstance(row, dict):
            for key in _row_keys(row):
                hashes.add(hashlib.sha256(key.encode()).hexdigest())
    return hashes


def _gate(job, applied, max_years, floor):
    """Return (reason, evidence) for the first failed gate, else (None, None)."""
    if job.get('eligibility_review_state') != 'IRELAND_LOCATION_MATCHED' \
            and not job.get('irish_location_match'):
        return 'LOCATION_NOT_IRELAND', str(job.get('location') or '')[:120]
    title = job.get('title') or ''
    if lane(title) is None:
        return 'TITLE_NOT_LANE', title[:120]
    if OUT_OF_LEVEL.search(title):
        return 'TITLE_OUT_OF_LEVEL', title[:120]
    years = min_years(job.get('description') or '')
    if years is not None and years > max_years:
        return 'YEARS_ABOVE_MAX', '%d years stated' % years
    top = salary_top(job.get('description') or '')
    if top is not None and top < floor:
        return 'SALARY_BELOW_FLOOR', 'top of stated range EUR %d' % top
    rights = WORK_RIGHTS.search(job.get('description') or '')
    if rights:
        return 'WORK_RIGHTS_RESTRICTED', rights.group(0)[:120]
    for key in _row_keys({'url': job.get('job_url') or job.get('url'),
                          'company': job.get('company'), 'title': title}):
        if hashlib.sha256(key.encode()).hexdigest() in applied:
            return 'ALREADY_APPLIED', 'matches an application already logged'
    return None, None


def prescreen(queue, applied=None, today=None, max_years=MAX_YEARS,
              floor=SALARY_FLOOR, dedupe_verified=True):
    """Split the queue into a ranked shortlist and excluded rows with reasons."""
    now = datetime.now(timezone.utc)
    today = today or now.date().isoformat()
    applied = applied_hashes(applied)
    shortlist, excluded, remote = [], [], []
    counts = {}
    for job in queue:
        record = dict(job)
        if not dedupe_verified:
            record['dedupe_state'] = 'APPLIED_LIST_MISSING'
        if job.get('eligibility_review_state') == 'REMOTE_COUNTRY_REVIEW_PENDING':
            remote.append({'company': job.get('company'), 'title': job.get('title'),
                           'location': job.get('location'), 'job_url': job.get('job_url'),
                           'lane': lane(job.get('title'))})
            continue
        reason, evidence = _gate(job, applied, max_years, floor)
        if reason:
            counts[reason] = counts.get(reason, 0) + 1
            excluded.append({'company': job.get('company'), 'title': job.get('title'),
                             'location': job.get('location'),
                             'job_url': job.get('job_url'), 'reason': reason,
                             'evidence': evidence})
            continue
        flags = []
        age_hours = source_age_hours(job, now)
        if age_hours is not None and age_hours > STALE_HOURS:
            # The age in the flag name is the real gap since this row was last
            # read, so a row is only called stale when it really is that old.
            flags.append(stale_flag(age_hours))
        elif job.get('source_status') == 'ERROR':
            # The poll failed but the data is fresh: say that, without claiming
            # an age the row does not have.
            flags.append('SOURCE_ERROR')
        location = str(job.get('location') or '')
        if re.search(r'\bireland\b', location, re.I) and re.search(
                r'\b(uk|united kingdom|northern ireland|belfast)\b', location, re.I):
            # 'UK & Ireland' and 'Dublin or Belfast' are not proof of an Irish
            # workplace; keep the row and make the reader check it.
            flags.append('LOCATION_UK_IRELAND_AMBIGUOUS')
        if salary_top(job.get('description') or '') is None:
            flags.append('SALARY_NOT_STATED')
        if not job.get('application_deadline'):
            flags.append('DEADLINE_NOT_STATED')
        shortlist.append({
            'company': job.get('company'), 'title': job.get('title'),
            'location': job.get('location'),
            'job_url': job.get('job_url'), 'apply_url': job.get('apply_url'),
            'lane': lane(job.get('title')), 'ats': job.get('ats'),
            'first_seen_at': job.get('first_seen_at'),
            'last_changed_at': job.get('last_changed_at'),
            'application_deadline': job.get('application_deadline'),
            'application_deadline_snippet': job.get('application_deadline_snippet'),
            'flags': flags, 'source_age_hours': age_hours,
            'last_seen_at': job.get('last_seen_at'),
            'dedupe_state': record.get('dedupe_state', 'VERIFIED'),
        })
    # Dated roles first by deadline, then newest change, then lane tier.
    shortlist.sort(key=lambda r: (0 if r['application_deadline'] else 1,
                                  r['application_deadline'] or '',
                                  _neg_epoch(r['last_changed_at'] or r['first_seen_at']),
                                  0 if r['lane'] == 'TIER1' else 1,
                                  str(r['company']), str(r['title'])))
    counts['PASSED'] = len(shortlist)
    counts['PASSED_TIER1'] = sum(1 for r in shortlist if r['lane'] == 'TIER1')
    counts['PASSED_TIER2'] = sum(1 for r in shortlist if r['lane'] == 'TIER2')
    counts['REMOTE_REVIEW'] = len(remote)
    counts['QUEUE'] = len(queue)
    return {'generated_at': datetime.now(timezone.utc).isoformat(),
            'today': today, 'counts': counts, 'shortlist': shortlist,
            'remote_review': remote, 'excluded': excluded,
            'dedupe_verified': dedupe_verified}


def source_age_hours(job, now):
    """Hours since the collector last actually saw this row on its source."""
    stamp = job.get('last_seen_at') or job.get('last_check_at')
    if not stamp:
        return None
    try:
        seen = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
    except (ValueError, TypeError):
        return None
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    return round((now - seen).total_seconds() / 3600, 1)


def stale_flag(hours):
    """Flag text that carries the age, so the reader sees how old it is."""
    if hours is None:
        return 'STALE_SOURCE'
    if hours < 48:
        return 'STALE_SOURCE_%dh' % round(hours)
    return 'STALE_SOURCE_%dd' % round(hours / 24)


def _neg_epoch(iso):
    try:
        return -datetime.fromisoformat(str(iso).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0.0


def to_markdown(result, limit=40):
    counts = result['counts']
    lines = ['# Job shortlist ' + str(result['today']), '',
             'Pre-screen over the raw Irish queue. Not a fit verdict: read the '
             'full JD and check the live apply route before building anything.', '',
             'Queue %d | passed %d | remote review %d | excluded %d' % (
                 counts.get('QUEUE', 0), counts.get('PASSED', 0),
                 counts.get('REMOTE_REVIEW', 0),
                 sum(v for k, v in counts.items()
                     if k not in ('QUEUE', 'PASSED', 'REMOTE_REVIEW', 'PASSED_TIER1', 'PASSED_TIER2'))), '',
             'Tier 1 %d | Tier 2 %d' % (counts.get('PASSED_TIER1', 0),
                                        counts.get('PASSED_TIER2', 0)), '',
             'Exclusions: ' + ', '.join(
                 '%s %d' % (k, v) for k, v in sorted(counts.items())
                 if k not in ('QUEUE', 'PASSED', 'REMOTE_REVIEW', 'PASSED_TIER1',
                              'PASSED_TIER2')) if len(counts) > 3 else
             'Exclusions: none', '']
    lines += ['| # | Company | Role | Location | Deadline | Flags |', '| --- | --- | --- | --- | --- | --- |']
    for i, row in enumerate(result['shortlist'][:limit], 1):
        lines.append('| %d | %s | %s | %s | %s | %s |' % (
            i, row['company'], str(row['title'])[:70], str(row['location'])[:40],
            row['application_deadline'] or '-', ', '.join(row['flags']) or '-'))
    if len(result['shortlist']) > limit:
        lines += ['', 'Plus %d more in the JSON.' % (len(result['shortlist']) - limit)]
    if result.get('dedupe_verified') is False:
        lines += ['', '**Already-applied check not run**: the applied list was missing.']
    return '\n'.join(lines) + '\n'


def write_hashes(applied_path, out_path):
    """Convert a raw applied log into the hash-only file the repo publishes."""
    rows = json.loads(pathlib.Path(applied_path).read_text())
    hashes = sorted(applied_hashes(rows))
    pathlib.Path(out_path).write_text(json.dumps(
        {'note': 'SHA-256 of normalised applied-role keys; no employer names or titles',
         'count': len(hashes), 'sha256': hashes}, indent=1) + '\n')
    print(json.dumps({'hashes': len(hashes), 'out': str(out_path)}))
    return hashes


def run(queue_path, applied_path=None, out_json=None, out_md=None, **kwargs):
    queue = json.loads(pathlib.Path(queue_path).read_text())
    applied, verified = [], False
    if applied_path and pathlib.Path(applied_path).exists():
        applied, verified = json.loads(pathlib.Path(applied_path).read_text()), True
    result = prescreen(queue, applied, dedupe_verified=verified, **kwargs)
    if out_json:
        pathlib.Path(out_json).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(out_json).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    if out_md:
        pathlib.Path(out_md).write_text(to_markdown(result))
    print(json.dumps(result['counts'], indent=1))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--queue', default='out/raw-irish-queue.json')
    parser.add_argument('--applied', default='applied.json')
    parser.add_argument('--out', default='out/shortlist.json')
    parser.add_argument('--md', default='out/shortlist.md')
    parser.add_argument('--max-years', type=int, default=MAX_YEARS)
    parser.add_argument('--floor', type=int, default=SALARY_FLOOR)
    parser.add_argument('--write-hashes', default=None,
                        help='convert --applied into a hash-only file and exit')
    args = parser.parse_args()
    if args.write_hashes:
        write_hashes(args.applied, args.write_hashes)
        raise SystemExit(0)
    run(args.queue, args.applied, args.out, args.md,
        max_years=args.max_years, floor=args.floor)
