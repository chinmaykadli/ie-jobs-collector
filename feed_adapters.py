"""Public-feed adapters for three ATS providers the collector does not yet read well.

Added 20 Dec 2026 for the weekly scraper evolution round:
  * BambooHR   - per-tenant JSON at {tenant}.bamboohr.com/careers/list
  * Personio   - per-tenant XML at {tenant}.jobs.personio.com/xml
  * Workable   - per-tenant widget JSON at apply.workable.com/api/v1/widget/accounts/{slug}

Each function returns a list of records in exactly the shape ats_extra.normalize()
produces, so the ingest path can consume them without a second normalisation step.
Parsing only: no network calls live in this module, so it can be tested offline.
"""
import re
import xml.etree.ElementTree as ET

TAG = re.compile(r"<[^>]+>")

COVERAGE = "FULL_FEED_PAGINATION_PER_RECEIPT"


def _rec(source, ats, jid, title, url, loc, posted, dtype, desc, company=None, employment_type=None):
    """One record in the collector's normalised shape."""
    import ingest as I  # imported lazily so tests can stub it

    ireland = I.irish_location(loc)
    nodesc = not (desc or "").strip()
    return {
        "key": "%s:%s:%s" % (ats, source["token"], jid),
        "company": company or source["company"],
        "ats": ats,
        "id": str(jid),
        "title": title,
        "location": loc,
        "irish_location_match": bool(ireland),
        "remote_ireland_eligibility_unverified": bool(I.remote_ireland_pending(loc, ireland)),
        "context_candidate": bool(I.LANES.search((title or "") + " " + (desc or ""))) and not nodesc,
        "description_state": "MISSING" if nodesc else "PRESENT",
        "coverage_scope": COVERAGE,
        "job_url": url,
        "apply_url": None,
        "source_posted_at": posted,
        "source_posted_at_utc": None,
        "source_posted_at_original": posted,
        "source_updated_at": None,
        "timestamp_semantics": dtype,
        "employment_type": employment_type,
        "description": desc or "",
        "review_state": "NOT_REVIEWED",
        "source_url": source["url"],
    }


def normalize_bamboohr(source, payload):
    """BambooHR public careers JSON: {"meta":{"totalCount":n},"result":[{...}]}

    Location caveat: atsLocation.country is null on every record seen live, so
    country is inferred from the city string. A remote role with city "." has no
    usable location at all and is kept with an empty location, not guessed.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("result"), list):
        raise ValueError("Expected bamboohr result array, schema drift not zero")
    tenant = source["token"]
    out = []
    for row in payload["result"]:
        if not isinstance(row, dict):
            raise ValueError("BambooHR row not an object")
        jid = row.get("id")
        title = (row.get("jobOpeningName") or "").strip()
        if not jid or not title:
            continue
        locs = row.get("location") or {}
        ats_loc = row.get("atsLocation") or {}
        city = (locs.get("city") or "").strip()
        if city in (".", "-"):
            city = ""
        parts = [city, (locs.get("state") or "").strip(), (ats_loc.get("country") or "").strip()]
        loc = ", ".join(p for p in parts if p)
        if row.get("isRemote") in (True, "true", 1):
            loc = (loc + "; Remote").strip("; ") if loc else "Remote"
        url = "https://%s.bamboohr.com/careers/%s" % (tenant, jid)
        desc = TAG.sub(" ", row.get("description") or "")
        out.append(_rec(source, "bamboohr", jid, title, url, loc, None, "not_published", desc,
                        employment_type=row.get("employmentStatusLabel")))
    return out


def normalize_personio(source, xml_text):
    """Personio public XML feed: <workzag-jobs><position>...</position></workzag-jobs>

    The feed can exceed a 50k-character fetch cap; callers that fetch through a
    capped reader should trim to the last complete </position> before calling,
    which this function also tolerates (unterminated tail is dropped, not fatal).
    """
    if not isinstance(xml_text, str) or "<position" not in xml_text:
        raise ValueError("Expected personio XML with position elements, schema drift not zero")
    body = xml_text
    if "</workzag-jobs>" not in body:
        cut = body.rfind("</position>")
        if cut == -1:
            raise ValueError("Personio XML truncated before any complete position")
        body = body[: cut + len("</position>")] + "</workzag-jobs>"
    root = ET.fromstring(body)
    tenant = source["token"]
    out = []
    for pos in root.findall(".//position"):
        jid = (pos.findtext("id") or "").strip()
        title = (pos.findtext("name") or "").strip()
        if not jid or not title:
            continue
        office = (pos.findtext("office") or "").strip()
        dept = (pos.findtext("department") or "").strip()
        loc = office or dept
        created = (pos.findtext("createdAt") or "").strip() or None
        desc_parts = [d.text or "" for d in pos.findall(".//jobDescription/value")]
        desc = TAG.sub(" ", " ".join(desc_parts))
        url = "https://%s.jobs.personio.com/job/%s" % (tenant, jid)
        out.append(_rec(source, "personio", jid, title, url, loc, created, "createdAt", desc,
                        employment_type=(pos.findtext("employmentType") or "").strip() or None))
    return out


def normalize_workable_widget(source, payload):
    """Workable widget JSON: {"name":..., "jobs":[{shortcode,title,city,country,...}]}

    This is the per-tenant feed; the existing Workable path reads a board page and
    produced nothing this week. Widget rows carry city and country directly, which
    the board scrape does not.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("Expected workable jobs array, schema drift not zero")
    slug = source["token"]
    out = []
    for job in payload["jobs"]:
        if not isinstance(job, dict):
            raise ValueError("Workable job row not an object")
        jid = job.get("shortcode") or job.get("id")
        title = (job.get("title") or "").strip()
        if not jid or not title:
            continue
        loc = ", ".join(x for x in [(job.get("city") or "").strip(),
                                    (job.get("state") or "").strip(),
                                    (job.get("country") or "").strip()] if x)
        url = job.get("url") or "https://apply.workable.com/%s/j/%s/" % (slug, jid)
        desc = TAG.sub(" ", job.get("description") or "")
        out.append(_rec(source, "workable", jid, title, url, loc, job.get("published_on"),
                        "published_on_date", desc))
    return out
