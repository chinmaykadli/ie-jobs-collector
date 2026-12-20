"""GET-only local employer-feed ingestion. No applications, mail or production writes."""
import argparse, hashlib, json, pathlib, re, time, urllib.request, urllib.error, uuid
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
import ranking

REVIEW_FIELDS = ('review_state', 'reviewed_at', 'review_note')

IRISH = re.compile(r'\b(ireland|dublin|cork|galway|limerick|waterford|kilkenny|athlone|tralee|kildare|naas|leixlip|maynooth|drogheda|dundalk|letterkenny|sligo|cavan|ennis|shannon|castlebar|tullamore|mullingar|wexford|wicklow|carlow|nenagh|clonmel|dun laoghaire|dún laoghaire|ballincollig|swords|tallaght|bray|portlaoise|dungarvan|tipperary|meath|donegal|leopardstown)\b',re.I)
NORTHERN = re.compile(r'\b(northern ireland|belfast|derry|antrim|newry)\b',re.I)
US_STATES='AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC'.replace(' ','|')
# foreign markers: US/Canada/Australia names, US state codes (case-sensitive so 'in'/'or'/'me' never count), and feed prefixes like US-CA-Dublin
FOREIGN_DUBLIN = re.compile(r'\b(ohio|california|pennsylvania|texas|georgia|virginia|florida|united states|usa|us|canada|australia|new zealand)\b|(?-i:(?:^|[\s,-])(?:'+US_STATES+r')(?:$|[\s,-]))|\b[A-Z]{2}-(?:[A-Z]{2}-)?Dublin\b',re.I)

def irish_location(loc):
    parts=re.split(r'[;|/]|\s+(?:or|and)\s+',loc,flags=re.I)
    def ok(part):
        if not IRISH.search(part) or NORTHERN.search(part): return False
        if re.search(r'\bireland\b',part,re.I): return True   # explicit country evidence wins
        return not FOREIGN_DUBLIN.search(part)
    return any(ok(part) for part in parts)

def retry_delay(error, default=3600):
    # Respect a rate-limit/server Retry-After; never retry within this run.
    value = error.headers.get('Retry-After') if isinstance(error,urllib.error.HTTPError) and error.headers else None
    if value:
        try: return max(default,int(value))
        except ValueError:
            try: return max(default,(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds())
            except (ValueError,TypeError): pass
    return default

def failure_backoff(error, sid, streak):
    # Sustained rate-limit guard for shared-egress boards (Workday cxs, Rippling):
    # streak-scaled windows replace hourly re-hammering so a hot board cannot get
    # the runner egress flagged for every other source. Healthy boards (streak<3)
    # keep the base delay; other ATSs are untouched.
    raw = retry_delay(error)
    if sid.split(':',1)[0] in ('workday','rippling'):
        scaled = 3600
        if streak >= 10: scaled = 6*3600
        elif streak >= 6: scaled = 3*3600
        # Park at most six hours on our own account: a 24h park turned a
        # transient 429 into a board that never came back (streaks of 68).
        # A server Retry-After is still honoured in full.
        return min(max(raw, scaled), max(6*3600, raw))
    return raw

# Workday subset rotation: 29+ cxs boards share runner egress, so hourly sweeps
# trip Workday rate limits (429 storms). Each Workday board fetches only in its
# deterministic 3-hourly slot; rotated-away sources keep prior state and report
# as ROTATED (not degraded, no stale/ERROR marking).
ROTATION_N=8
def _rotation_slot(sid,n=ROTATION_N):
    return int(hashlib.sha1(sid.encode()).hexdigest(),16)%n

def _jitter(sid, span):
    """Deterministic per-source jitter in seconds, so retries do not all land
    on the same minute of the hour."""
    return int(hashlib.sha1(('jitter:'+sid).encode()).hexdigest(),16)%span

LANES = re.compile(r'\b(operations?|operational|project|program(me)?|pmo|business|strategy|strategic|analyst|coordinat\w*|implementation|onboarding|customer|client|enablement|supply|procurement|planning|quality|process|partnership|commercial|founder|chief of staff|account|revenue|sales|technical support|graduate)\b', re.I)

def remote_ireland_pending(loc, ireland=False):
    if ireland or NORTHERN.search(loc): return False
    if not re.search(r'\b(remote|emea|europe|european union|worldwide)\b',loc,re.I): return False
    # Broad regions still need employer confirmation; named foreign-country-only remote is not an Ireland lead.
    if re.search(r'\b(emea|europe|european union|worldwide|global)\b',loc,re.I): return True
    if re.search(r'\b(north america|united states|usa|us|u\.s\.|canada|united kingdom|uk|germany|france|spain|italy|netherlands|australia|india|singapore|boston|new york|california|ohio)\b',loc,re.I): return False
    return True

def posted_utc(value, semantics):
    if value is None: return None
    try:
        if semantics=='createdAt_epoch_ms': return datetime.fromtimestamp(float(value)/1000,timezone.utc).isoformat()
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if dt.tzinfo is None:return None
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError,TypeError,OverflowError): return None

NON_CHANGE_KEYS={'remote_ireland_eligibility_unverified','source_posted_at_utc','source_posted_at_original','content_schema_version','description_checked_at','description_freshness'}
def volatile_keys(job):
    # relative text such as Workday 'Posted 3 Days Ago' changes every day without the posting changing
    return {'source_posted_at'} if job.get('timestamp_semantics')=='relative_text_not_a_date' else set()
def equivalent_multilocation(previous, job):
    # Multi-location boards can reorder rows without changing available locations.
    if job.get('ats') not in {'rippling', 'workable'}:
        return False
    def locations(record):
        return {part.strip() for part in record.get('location', '').split(';') if part.strip()}
    return locations(previous) == locations(job)

def changed_fields(previous,job):
    skip=NON_CHANGE_KEYS|volatile_keys(job)
    return sorted(k for k,v in job.items() if k not in skip and previous.get(k)!=v and not (k=='location' and equivalent_multilocation(previous,job)) and not (ats_schema_upgrade(previous,job) and k=='description'))
def fingerprint(job):
    job={k:v for k,v in job.items() if k not in volatile_keys(job)}
    return hashlib.sha256(json.dumps(job,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def lever_description(j):
    # Lever keeps requirements/responsibilities in lists, outside company intro.
    sections=[]
    for plain,html in [('openingPlain','opening'),('descriptionBodyPlain','descriptionBody')]:
        v=j.get(plain) or j.get(html)
        if v: sections.append(v)
    if not sections:
        v=j.get('descriptionPlain') or j.get('description')
        if v: sections.append(v)
    lists=j.get('lists',[])
    if not isinstance(lists,list): raise ValueError('Lever lists schema drift')
    for item in lists:
        if not isinstance(item,dict) or not isinstance(item.get('content',''),str):
            raise ValueError('Lever list item schema drift')
        sections.append((item.get('text','')+'\n'+item.get('content','')).strip())
    additional=j.get('additionalPlain') or j.get('additional')
    if additional: sections.append(additional)
    return '\n\n'.join(sections)

class NormalizedJobs(list):
    """Valid jobs with explicit, stable-ID provider-record quarantine evidence."""
    def __init__(self):
        super().__init__()
        self.quarantined_records = []

def normalize(source, payload):
    ats=source['ats']
    if ats=='lever':
        if not isinstance(payload,list): raise ValueError('Lever expected list, not a zero result')
        jobs=payload
    else:
        if not isinstance(payload,dict) or not isinstance(payload.get('jobs'),list): raise ValueError('Expected jobs array, schema drift not zero')
        jobs=payload['jobs']
    normalized=NormalizedJobs()
    normalized.provider_rows=len(jobs)
    for j in jobs:
        if not isinstance(j,dict) or j.get('id') is None: raise ValueError('Job missing stable id')
        if ats == 'ashby' and (type(j['id']) not in (int, str) or not str(j['id']).strip()):
            raise ValueError('Job missing stable id')
        title=j.get('title') if ats!='lever' else j.get('text')
        if not title:
            # A malformed Ashby post must not prevent valid posts refreshing.
            # Its stable ID remains visible; ingest preserves unseen baseline
            # jobs and does not advance full-source success while partial.
            if ats == 'ashby' and (title is None or title == ''):
                normalized.quarantined_records.append({'id': str(j['id']), 'reason': 'Job missing title'})
                continue
            raise ValueError('Job missing title')
        if ats=='greenhouse':
            loc=j.get('location',{}).get('name',''); description=j.get('content',''); url=j.get('absolute_url'); posted=None; updated=j.get('updated_at'); dtype='updated_at_is_not_posted_at'
        elif ats=='ashby':
            loc=j.get('location',''); description=j.get('descriptionPlain') or j.get('descriptionHtml',''); url=j.get('jobUrl'); posted=j.get('publishedAt'); updated=None; dtype='publishedAt'
            extras=[x.get('location','') for x in j.get('secondaryLocations',[]) if isinstance(x,dict)];loc='; '.join([loc]+extras)
        else:
            loc=j.get('categories',{}).get('location','');description=lever_description(j);url=j.get('hostedUrl'); posted=j.get('createdAt');updated=None;dtype='createdAt_epoch_ms'
        if not url or not url.startswith('https://'): raise ValueError('Missing authoritative job link')
        ireland=irish_location(loc)
        remote_uncertain=remote_ireland_pending(loc, ireland)
        normalized.append({'key':f"{ats}:{source['token']}:{j['id']}",'company':source['company'],'ats':ats,'id':str(j['id']),'title':title,'location':loc,'irish_location_match':ireland,'remote_ireland_eligibility_unverified':bool(remote_uncertain),'context_candidate':bool(LANES.search(title+' '+description)),'job_url':url,'apply_url':j.get('applyUrl'),'source_posted_at':posted,'source_posted_at_utc':posted_utc(posted,dtype),'source_posted_at_original':posted,'source_updated_at':updated,'timestamp_semantics':dtype,'employment_type':j.get('employmentType') or j.get('commitment'),'description':description,'description_state':'PRESENT' if description.strip() else 'MISSING','description_freshness':'LIVE_FEED' if description.strip() else 'NOT_FETCHED','review_state':'NOT_REVIEWED','source_url':source['url'],**({'content_schema_version':2} if ats=='lever' else {})})
    return normalized

def ats_schema_upgrade(previous,job):
    return job.get('ats')=='lever' and previous.get('content_schema_version',1)<job.get('content_schema_version',1)

def pagination_evidence(payload, source=None):
    # A valid jobs array is not proof that the provider returned every page.
    if isinstance(payload,dict):
        more=payload.get('hasMore',payload.get('has_more'))
        next_page=payload.get('nextPage',payload.get('next_page',payload.get('nextCursor')))
        if more is True or next_page: return 'INCOMPLETE'
        # Greenhouse's documented list envelope reports total job posts. Only
        # its configured adapter may use that metadata as completeness proof.
        # Count distinct stable IDs too: a repeated row must not hide a missing
        # post. Bad advertised totals fail closed, preserving prior records.
        if source and source.get('ats') == 'greenhouse':
            meta = payload.get('meta')
            if isinstance(meta, dict) and 'total' in meta:
                total, jobs = meta['total'], payload.get('jobs')
                if type(total) is not int or total < 0 or not isinstance(jobs, list):
                    return 'INCOMPLETE'
                ids = [j.get('id') if isinstance(j, dict) else None for j in jobs]
                valid_ids = all(type(jid) in (int, str) and str(jid) for jid in ids)
                complete = valid_ids and total == len(jobs) == len({str(jid) for jid in ids})
                return 'COMPLETE_EXPLICIT' if complete else 'INCOMPLETE'
        if more is False: return 'COMPLETE_EXPLICIT'
    return 'NOT_VERIFIED'

def source_status(jobs, provider_rows, partial):
    """Separate an empty board from a filter that kept nothing.

    A source whose provider returned zero rows is a dead token or a board the
    employer has left, and calling that OK_ZERO let five of them look healthy for
    weeks while contributing nothing. Only a source that returned rows and kept
    none of them is OK_ZERO.
    """
    if partial:
        return 'DEGRADED_PARTIAL'
    if jobs:
        return 'OK_NONEMPTY'
    if provider_rows == 0:
        return 'EMPTY_FROM_PROVIDER'
    return 'OK_ZERO'


def receipt_fields(source, sid, now, previous):
    return {'checked_at':now,'source_url':source['url'],
            'http_status':None,'response_verified':False,'postings_fetched':None,
            'new_raw_count':None,'qualified_count':None,
            'qualification_state':'NOT_ASSESSED','pagination_state':'NOT_VERIFIED',
            'failure_reason':'','failure_streak':previous.get('failure_streak',0)}

def ingest(sources, destination, fetcher=None):
    dest=pathlib.Path(destination);dest.mkdir(parents=True,exist_ok=True)
    p=dest/'state.json';old=json.loads(p.read_text()) if p.exists() else {'jobs':{},'sources':{}}
    state=json.loads(json.dumps(old));health=[];changes=[];fresh_sources=set();now=datetime.now(timezone.utc).isoformat()
    # Circuit breaker: one Workday 429 in a run means the runner egress is
    # already hot, so the remaining Workday boards are skipped for this run
    # instead of hammering the same limit and deepening every streak.
    workday_tripped=False
    for source in sources:
        sid=source['ats']+':'+source['token'];start=time.monotonic()
        previous_source=old['sources'].get(sid,{})
        receipt=receipt_fields(source,sid,now,previous_source)
        retry_at=previous_source.get('next_attempt_at')
        if not fetcher and retry_at and now<retry_at:
            health.append(receipt|{'source':sid,'status':'BACKOFF','next_attempt_at':retry_at,'last_success_at':previous_source.get('last_success_at'),'failure_reason':previous_source.get('error','Backoff active')});continue
        if not fetcher and source.get('ats')=='workday' and workday_tripped:
            health.append(receipt|{'source':sid,'status':'RATE_LIMITED_SKIPPED','last_success_at':previous_source.get('last_success_at'),'failure_reason':'Workday rate limit hit earlier in this run; board skipped, streak unchanged'})
            continue
        if not fetcher and source.get('ats')=='workday' and ROTATION_N>1:
            slot=_rotation_slot(sid);hour_slot=datetime.now(timezone.utc).hour%ROTATION_N
            if slot!=hour_slot:
                health.append(receipt|{'source':sid,'status':'ROTATED','last_success_at':previous_source.get('last_success_at'),'rotation_slot':slot})
                state['sources'][sid]=previous_source|{'status':'ROTATED','last_attempt_at':now}
                continue
        try:
            if fetcher: payload=fetcher(source)
            else:
                if source.get('ats')=='workday': time.sleep(2)  # spread in-slot hits; burst trips shared-egress 429s
                req=urllib.request.Request(source['url'],headers={'Accept':'application/json','User-Agent':'PersonalJobFeedResearch/0.1'})
                with urllib.request.urlopen(req,timeout=20) as r:
                    receipt['http_status']=r.getcode()
                    # Not every response object carries headers (test doubles, older
                    # stubs), so read them defensively instead of assuming they exist.
                    _headers=getattr(r,'headers',None)
                    _ctype=((_headers.get('Content-Type') if _headers else '') or '').lower()
                    _body=r.read()
                # Provider feeds are not all JSON: Personio serves XML at /xml.
                # Branch on content type, with a leading '<' as the fallback, so an XML
                # feed reaches its own parser instead of json.load failing on it. A JSON
                # body takes the same path it always took.
                _first=_body.lstrip()[:1]
                if 'xml' in _ctype or _first in (b'<','<'):
                    payload=_body.decode('utf-8','replace') if isinstance(_body,(bytes,bytearray)) else _body
                    receipt['payload_format']='XML'
                else:
                    payload=json.loads(_body);receipt['payload_format']='JSON'
                receipt['response_verified']=True
            receipt['pagination_state']=pagination_evidence(payload, source)
            _proof=globals().get('pagination_proof_fn')
            if _proof:
                _p=_proof(payload, source, receipt['pagination_state'])
                if _p: receipt['pagination_proof']=_p
            # Name the real condition instead of always blaming a further page.
            _why=globals().get('pagination_reason_fn')
            if _why and receipt['pagination_state'] in ('INCOMPLETE','NOT_VERIFIED'):
                receipt['pagination_reason']=_why(payload, source) or ''
            raw=payload if isinstance(payload,list) else payload.get('jobs') if isinstance(payload,dict) else None
            if isinstance(raw,list): receipt['postings_fetched']=len(raw)
            # How many rows the provider itself returned, before anything is kept
            # or dropped. None means the envelope does not expose it.
            provider_rows=len(raw) if isinstance(raw,list) else None
            if receipt['pagination_state']=='INCOMPLETE': raise ValueError('Incomplete pagination: %s; prior baseline retained' % (receipt.get('pagination_reason') or 'further page indicated'))
            jobs=normalize(source,payload);seen=set();fresh_sources.add(sid)
            if getattr(jobs,'provider_rows',None) is not None: provider_rows=jobs.provider_rows
            quarantined=getattr(jobs,'quarantined_records',[])
            partial=bool(quarantined)
            if partial:
                receipt.update(quarantined_count=len(quarantined),quarantined_records=quarantined,
                               valid_postings_count=len(jobs),failure_reason='Provider records quarantined; source coverage partial')
            _enrich=globals().get('desc_enricher')
            if _enrich:
                _en,_ef,_es=_enrich(jobs,state)
                receipt['desc_enriched']=_en;receipt['desc_fetch_failed']=_ef
            receipt.update(postings_fetched=len(jobs)+len(quarantined),provider_rows=provider_rows,new_raw_count=0,
                           failure_streak=previous_source.get('failure_streak',0)+1 if partial else 0)
            for job in jobs:
                key=job['key'];seen.add(key);h=fingerprint(job);previous=old['jobs'].get(key)
                record=job|{'hash':h,'first_seen_at':previous['first_seen_at'] if previous else now,'last_seen_at':now,'last_check_at':now,'source_status':'OK','stale':False,'active':True}
                # Human/agent review decisions persist across runs. A materially
                # changed description invalidates an earlier verdict, because the
                # evidence it rested on is gone; other edits keep it.
                if previous:
                    if previous.get('review_state') not in (None,'NOT_REVIEWED') and 'description' in changed_fields(previous,job):
                        record['review_state']='NOT_REVIEWED';record['review_invalidated_at']=now;record['review_invalidated_reason']='description_changed'
                    else:
                        for k in REVIEW_FIELDS:
                            if k in previous: record[k]=previous[k]
                record['last_changed_at']=now if (not previous or changed_fields(previous,job)) else previous.get('last_changed_at',previous.get('first_seen_at',now))
                state['jobs'][key]=record
                if not previous:
                    changes.append({'key':key,'kind':'NEW','at':now});receipt['new_raw_count']+=1
                elif changed_fields(previous,job): changes.append({'key':key,'kind':'CHANGED','at':now,'fields':changed_fields(previous,job)})
                elif ats_schema_upgrade(previous,job): changes.append({'key':key,'kind':'CONTENT_SCHEMA_BASELINE','at':now})
                elif not previous.get('active',True): changes.append({'key':key,'kind':'REAPPEARED','at':now})
            for key,previous in old['jobs'].items():
                if key.startswith(sid+':') and key not in seen and previous.get('active',True):
                    if partial:
                        state['jobs'][key].update(stale=True,source_status='DEGRADED_PARTIAL',last_check_at=now)
                    else:
                        state['jobs'][key]['active']=False;changes.append({'key':key,'kind':'REMOVED_FROM_FEED','at':now})
            status=source_status(jobs,provider_rows,partial)
            last_success=previous_source.get('last_success_at') if partial else now
            health.append(receipt|{'source':sid,'status':status,'total':len(jobs),'irish':sum(j['irish_location_match'] for j in jobs),'seconds':round(time.monotonic()-start,3),'last_success_at':last_success})
            state['sources'][sid]={'last_success_at':last_success,'status':status,'failure_streak':receipt['failure_streak']}
            if partial:
                state['sources'][sid].update(last_partial_at=now,quarantined_records=quarantined,error=receipt['failure_reason'])
        except Exception as e:
            # Preserve prior data and last success. Errors never mark jobs closed or zero.
            for key,record in state['jobs'].items():
                if key.startswith(sid+':'): record.update(stale=True,source_status='ERROR',last_check_at=now)
            receipt.update(failure_reason=str(e),failure_streak=previous_source.get('failure_streak',0)+1)
            if isinstance(e,urllib.error.HTTPError): receipt['http_status']=e.code
            if isinstance(e,urllib.error.HTTPError) and e.code==429 and source.get('ats')=='workday': workday_tripped=True
            state['sources'][sid]=previous_source|{'failure_streak':receipt['failure_streak'],'status':'ERROR','last_attempt_at':now,'error':str(e),'next_attempt_at':datetime.fromtimestamp(datetime.now(timezone.utc).timestamp()+failure_backoff(e,sid,receipt['failure_streak'])+_jitter(sid,900),timezone.utc).isoformat()}
            health.append(receipt|{'source':sid,'status':'ERROR','error':str(e),'last_success_at':previous_source.get('last_success_at'),'seconds':round(time.monotonic()-start,3)})
    state['checked_at']=now
    active=[j for j in state['jobs'].values() if j['active'] and j['irish_location_match']]
    # Remote-country eligibility is a review state, never an exclusion: broad
    # remote roles stay queued as REMOTE_COUNTRY_REVIEW_PENDING until a review
    # resolves whether the employer allows Ireland.
    remote_pending=[j for j in state['jobs'].values() if j['active'] and not j['irish_location_match'] and j.get('remote_ireland_eligibility_unverified')]
    queue=[dict(j,eligibility_review_state='IRELAND_LOCATION_MATCHED') for j in active]+[dict(j,eligibility_review_state='REMOTE_COUNTRY_REVIEW_PENDING') for j in remote_pending]
    queue=ranking.rank_queue(queue)
    unreviewed=[j for j in queue if j.get('review_state','NOT_REVIEWED')=='NOT_REVIEWED']
    oldest=min((j['first_seen_at'] for j in unreviewed),default=None)
    summary={'checked_at':now,'run_id':uuid.uuid4().hex,'expected_interval_seconds':3600,'fresh_until':(datetime.fromisoformat(now)+timedelta(seconds=5400)).isoformat(),'freshness_rule':'A cached copy older than fresh_until, or one whose run_id repeats across polls, is stale and must not be treated as current.','source_health':health,'new_count':sum(c['kind']=='NEW' for c in changes),'changes_count':sum(c['kind']!='CONTENT_SCHEMA_BASELINE' for c in changes),'schema_baseline_count':sum(c['kind']=='CONTENT_SCHEMA_BASELINE' for c in changes),'irish_active_raw':len(active),'remote_location_pending':sum(j['active'] and j.get('remote_ireland_eligibility_unverified',False) for j in state['jobs'].values()),'context_candidates_unreviewed':sum(j['context_candidate'] for j in active),'standing_feed':False,'coverage':str(len(sources))+' explicit employer boards only. No whole-board/global coverage claim.'}
    summary.update(fit_counts={'raw_irish_active':len(active),'remote_country_review_pending':len(remote_pending),'verified_fit':sum(j.get('review_state')=='VERIFIED_FIT' for j in queue),'verified_unfit':sum(j.get('review_state')=='VERIFIED_UNFIT' for j in queue),'not_reviewed':len(unreviewed)},
                   review_backlog={'unreviewed_count':len(unreviewed),'oldest_unreviewed_first_seen_at':oldest,'oldest_unreviewed_age_days':round((datetime.fromisoformat(now)-datetime.fromisoformat(oldest)).total_seconds()/86400,1) if oldest else 0})
    summary.update(source_receipt_schema_version=3,
                   degraded_sources=[h['source'] for h in health if h['status'] in ['ERROR','BACKOFF','DEGRADED_PARTIAL']],
                   empty_from_provider_sources=[h['source'] for h in health if h['status']=='EMPTY_FROM_PROVIDER'],
                   not_polled_this_run=[h['source'] for h in health if h['status'] in ['ROTATED','RATE_LIMITED_SKIPPED']],
                   pagination_unverified_sources=[h['source'] for h in health if h['pagination_state']=='NOT_VERIFIED'],
                   qualification_state='NOT_ASSESSED',qualified_count=None)
    # The atomic state file is the recovery authority, including bounded journal and health.
    prior_events=old.get('journal',[])
    if not prior_events and (dest/'changes.jsonl').exists():
        prior_events=[json.loads(line) for line in (dest/'changes.jsonl').read_text().splitlines() if line]
    state['journal']=(prior_events+changes)[-5000:]
    state['source_health']=health
    state['summary']=summary
    for name,value in [('state.json',state),('raw-irish-queue.json',queue),('health.json',summary),('last-changes.json',changes)]:
        tmp=dest/(name+'.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2));tmp.replace(dest/name)
    tmp=dest/'changes.jsonl.tmp';tmp.write_text('\n'.join(json.dumps(c) for c in state['journal'])+'\n');tmp.replace(dest/'changes.jsonl')
    return summary

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--sources',default='sources.json');a.add_argument('--output',default='output');args=a.parse_args();print(json.dumps(ingest(json.loads(pathlib.Path(args.sources).read_text()),args.output),indent=2))
