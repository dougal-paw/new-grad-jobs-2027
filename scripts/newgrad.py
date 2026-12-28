"""Open new-grad, entry-level and junior roles from public Greenhouse, Ashby and Lever job boards -> jobs.json.
Boards come from dougal-paw/ats-job-boards (boards.csv). Visa rules and country matching come from its scripts/visa.py
(put it on PYTHONPATH). Usage: python scripts/newgrad.py [--limit N] [--boards boards.csv]"""
import csv, datetime, html, json, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import visa  # dougal-paw/ats-job-boards scripts/visa.py

UA = {"User-Agent": "new-grad-jobs-tracker (+https://github.com/dougal-paw/new-grad-jobs-2027)"}
LIST = {"greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
        "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
        "lever": "https://api.lever.co/v0/postings/{}?mode=json",
        "lever-eu": "https://api.eu.lever.co/v0/postings/{}?mode=json"}
NEWGRAD = re.compile(r"\b(early[- ]careers?|new[- ]grad(uate)?s?|recent grad(uate)?s?|university grad(uate)?s?|college grad(uate)?s?|campus hire|class of 20\d\d|20\d\d (new )?grad(uate)?s?|grad(uate)?s?(?! (student|research|teaching|assistant|school|admissions|fellow|nurse|program manager))|associate product manager|apm|early[- ]careers?|entry[- ]level|junior|jr\.?|trainee|apprentice(ship)?|rotational program(me)?|absolvent(in)?|berufseinsteiger(in)?|jeune dipl[ôo]m[ée]e?|(engineer|developer|analyst|scientist|specialist|technician|designer|accountant|executive|representative|associate|consultant) I(?![IVX/])|(engineer|developer|analyst|scientist) 1(?!\d))\b", re.I)
NOT_NEWGRAD = re.compile(r"\b(interns?|internships?|co-?op|werkstudent(in)?|working student|praktikum|praktikant(in)?|stagiaire|recruit\w*|undergrad\w*|postdoc\w*|post-?doctoral|graduate (student|research|teaching)|talent acquisition|campus recruiter|university recruiter|early careers? (recruiter|partner|manager|lead|program manager|coordinator)|director|head of|supervisor|mentor|faculty|professor|ai training|ai trainer|ai tutor|data annotat\w*)\b", re.I)
GRAD = re.compile(r"\b(early[- ]careers?|new[- ]grad|recent grad|grad(uate)?s?\b|university|college|campus|class of|absolvent|dipl[ôo]m)", re.I)
APPR = re.compile(r"\b(apprentice|trainee)", re.I)
SEASON = re.compile(r"\b(summer|fall|autumn|winter|spring)\s*(20\d\d)\b|\b(20\d\d)\s*(summer|fall|autumn|winter|spring)\b", re.I)

def get(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read())
        except Exception as e:
            if getattr(e, "code", None) == 404: return None
            time.sleep(2 + 3 * attempt)
    return None

def strip(h): return re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(h or "")))

SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|head|vp|chief|expert|architect|(engineer|developer|analyst|scientist) (II|III|IV|2|3|4))\b", re.I)

def is_newgrad(title):
    if SENIOR.search(title) or NOT_NEWGRAD.search(title): return False
    return bool(NEWGRAD.search(title))

def kind(title):
    return "new-grad" if GRAD.search(title) else "apprentice" if APPR.search(title) else "entry-level"

def jobs(row):
    ats, slug = row["ats"], row["slug"]
    if ats.startswith("lever"): time.sleep(1)
    data = get(LIST[ats].format(slug))
    if not data: return []
    out = []
    if ats == "greenhouse":
        for j in data.get("jobs", []):
            if not is_newgrad(j.get("title") or ""): continue
            d = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{j['id']}") or {}
            out.append(dict(title=j["title"], url=j["absolute_url"], posted=j.get("first_published") or j.get("updated_at"),
                            locs=[(j.get("location") or {}).get("name")] + [o.get("location") or o.get("name") for o in d.get("offices") or []],
                            text=strip(d.get("content")), company=j.get("company_name")))
    elif ats == "ashby":
        for j in data.get("jobs", []):
            if not j.get("isListed", True) or not is_newgrad(j.get("title") or ""): continue
            out.append(dict(title=j["title"], url=j.get("jobUrl"), posted=j.get("publishedAt"),
                            locs=[j.get("location"), ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")] + [x.get("location") for x in j.get("secondaryLocations") or []],
                            text=j.get("descriptionPlain") or strip(j.get("descriptionHtml")), remote=j.get("isRemote")))
    else:
        for j in data:
            c = j.get("categories") or {}
            if not is_newgrad(j.get("text") or "") or re.search(r"intern", c.get("commitment") or "", re.I): continue
            out.append(dict(title=j["text"], url=j.get("hostedUrl"),
                            posted=datetime.datetime.utcfromtimestamp(j["createdAt"] / 1000).isoformat() + "Z" if j.get("createdAt") else None,
                            locs=[c.get("location"), j.get("country")] + list(c.get("allLocations") or []),
                            text=" \n".join([j.get("descriptionPlain") or "", j.get("additionalPlain") or ""] + [strip(l.get("content")) for l in j.get("lists") or []]),
                            remote=j.get("workplaceType") == "remote"))
    for o in out:
        o["company"] = row["company_name"] or o.get("company") or slug
        o["ats"], o["board"] = ats, row["board_url"]
        o["locs"] = [l for l in dict.fromkeys(x.strip() for x in o["locs"] if x and x.strip())]
        o["countries"] = sorted(visa.countries(o["locs"]))
        o["visa"], o["visa_quote"] = visa.classify(o.pop("text") or "")
        m = SEASON.search(o["title"])
        o["season"] = (f"{(m.group(1) or m.group(4)).title()} {m.group(2) or m.group(3)}".replace("Autumn", "Fall")) if m else ""
        o["kind"] = kind(o["title"])
        o["posted"] = (o["posted"] or "")[:10]
    return out

def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    path = sys.argv[sys.argv.index("--boards") + 1] if "--boards" in sys.argv else "boards.csv"
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["ats"] in LIST]
    rows = rows[:limit] if limit else rows
    gh = [r for r in rows if not r["ats"].startswith("lever")]
    lv = [r for r in rows if r["ats"].startswith("lever")]
    res = []
    with ThreadPoolExecutor(6) as ex:
        for x in ex.map(jobs, gh): res += x
    with ThreadPoolExecutor(1) as ex:
        for x in ex.map(jobs, lv): res += x
    seen, uniq = set(), []
    for o in res:
        if o["url"] and o["url"] not in seen: seen.add(o["url"]); uniq.append(o)
    uniq.sort(key=lambda o: (o["posted"] or "", o["company"].lower()), reverse=True)
    meta = {"generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "boardsScanned": len(rows), "jobs": len(uniq), "byKind": {k: sum(o["kind"] == k for o in uniq) for k in ("new-grad", "entry-level", "apprentice")}}
    json.dump({"meta": meta, "jobs": uniq}, open("jobs.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(meta)

if __name__ == "__main__":
    main()
