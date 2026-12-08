"""HireHive public jobs API (https://<tenant>.hirehive.com/api/v2/jobs). GET only, no account.
pull() walks every page and returns one aggregate payload; any failed page raises, so a partial board never reads as complete."""
import json, re, urllib.parse, urllib.request

HOST = re.compile(r'^[a-z0-9][a-z0-9-]*\.hirehive\.com$')
MAX_PAGES = 50

def valid_url(url):
    p = urllib.parse.urlparse(url)
    return p.scheme == 'https' and bool(HOST.match(p.hostname or '')) and p.path == '/api/v2/jobs'

def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'PersonalJobFeedResearch/0.1', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        if r.getcode() != 200: raise IOError('HireHive HTTP %s' % r.getcode())
        return json.loads(r.read().decode('utf-8'))

def pull(url, fetch=None, max_pages=MAX_PAGES):
    if not valid_url(url.split('?')[0] if '?' in url else url): raise ValueError('Not a HireHive jobs API URL')
    fetch = fetch or _get
    base = url.split('?')[0]
    items, meta, page = [], None, 1
    while True:
        if page > max_pages: raise ValueError('HireHive pagination did not terminate')
        data = fetch('%s?page_size=100&page=%d' % (base, page))
        if not isinstance(data, dict) or not isinstance(data.get('items'), list) or not isinstance(data.get('meta'), dict):
            raise ValueError('Unexpected HireHive envelope')
        items.extend(data['items']); meta = data['meta']
        if not meta.get('has_next_page'): break
        page += 1
    meta = dict(meta); meta['has_next_page'] = False; meta['total_items'] = meta.get('total_items'); meta['pages_fetched'] = page
    return {'meta': meta, 'items': items}

def pagination_state(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('items'), list) or not isinstance(payload.get('meta'), dict):
        return 'NOT_VERIFIED'
    m, items = payload['meta'], payload['items']
    ids = [j.get('id') for j in items if isinstance(j, dict)]
    if m.get('has_next_page') or m.get('total_items') != len(items): return 'INCOMPLETE'
    if len(ids) != len(items) or not all(ids) or len(set(ids)) != len(ids): return 'INCOMPLETE'
    return 'COMPLETE_EXPLICIT'
