"""Public-event and decision-time populations. Never backdate a late download."""
from collections import Counter, defaultdict
from datetime import date, timedelta
import re

from ..quant import catalog
from ..domain.availability import before
from . import availability, industry, intelligence, sessions
from .quality import day

VERSION = "headline-rules-v1"
LABELS = ("正向", "中性", "負向", "未判定", "傳聞")
TOPICS = {
    "財報": r"財報|營收|獲利|法說|盈餘|earnings|revenue|profit|10-[qk]",
    "政策": r"關稅|政策|制裁|禁令|監管|選舉|出口管制|tariff|regulat|sanction|ban\b",
    "總經": r"利率|通膨|央行|匯率|升息|降息|gdp|inflation|rate[s]?\b|fed\b",
    "供需": r"訂單|需求|庫存|產能|供應|demand|supply|inventor",
    "技術": r"晶片|量產|技術|專利|製程|半導體|\bai\b|chip|technolog",
}
INDUSTRY = ("產業營收","需求","供給","庫存","產能利用率","資本支出","供應鏈","競爭","技術量產","政策")


def topic(row):
    text = row.get("title") or row.get("name") or ""
    return next((k for k,v in TOPICS.items() if re.search(v,text,re.I)),
                "政策或總經未細分" if row.get("kind")=="政策與總體經濟" else "其他")


def ready(row, region, *, check_collection=False):
    historical = bool(row.get("historical_available_at"))
    t = availability.available(row,region,historical=historical)
    if not t:
        return None
    local = sessions.local_clock(t,region)
    if not local:
        return None
    # Filing replay uses independently verified publication vintages. News and
    # industry observations also have to clear the actual collection clock.
    if historical and check_collection:
        for source in (row, row.get("evidence") or {}):
            for key in ("first_obtained", "obtained", "computed_at", "available_at"):
                if source.get(key):
                    value = sessions.local_clock(source[key], region)
                    if not value:
                        return None
                    local = max(local, value)
    stamp = local.date().isoformat()
    boundary = sessions.boundary(stamp,region)
    return stamp if boundary and before(local, boundary) else sessions.next_session(stamp,region)


def headlines(data):
    return [*data.get("events", []), *data.get("signals", {}).get("news", []),
            *data.get("event_batches", {}).get("news", [])]


def sampled(data):
    meta = (data.get("coverage") or {}).get("news") or {}
    days = set(meta.get("sampled", []) if isinstance(meta, dict) else [])
    days.update(data.get("signals", {}).get("coverage", []))
    days.update(r["published"] for r in data.get("event_batches", {}).get("empty", []))
    return days


def publication_days(data, rows, region, dates):
    """Publication dates for evidence review, distinct from reaction and trade dates."""
    observed = sampled(data)
    groups = defaultdict(list)
    raw = Counter()
    for r in headlines(data):
        if r.get("origin") != "AI":
            raw[sessions.event_time(r, region).get("published")] += 1
    for r in rows:
        groups[r["published"]].append(r)
    records = []
    d, end = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    while d <= end:
        stamp = d.isoformat()
        items = groups[stamp]
        count = len(items)
        scored = sum(r["score"] is not None for r in items)
        if count:
            state = "可分類" if scored else "未分類"
        elif raw[stamp]:
            state = "排除或待反應"
        else:
            state = "已查無新聞" if stamp in observed else "未採樣"
        records.append(dict(date=stamp, state=state, count=count if count or state=="已查無新聞" else None,
                            scored=scored if count else None, unclassified=count-scored if count else None,
                            sampled=stamp in observed))
        d += timedelta(days=1)
    return dict(days=records, counts=dict(Counter(r["state"] for r in records)),
                unclassified=sum(r["unclassified"] or 0 for r in records),
                emptyEvidence=[r for r in data.get("event_batches", {}).get("empty", [])
                               if dates[0]<=r["published"]<=dates[-1]])


def news(data, asset, end, strict=False):
    region = asset["market"]
    rejects = Counter()
    candidates = []
    for original in headlines(data):
        r = dict(original)
        if not r.get("url") or not r.get("title") or r.get("origin")=="AI":
            rejects["缺原文或非公開樣本"] += 1
            continue
        if re.search(r"傳聞|傳言|未證實|rumou?r",r["title"],re.I):
            r["kind"]="尚未證實的市場傳聞"
        # Preserve actual availability, separate from event_time's publication fallback.
        original_time = ready(dict(r,evidence=dict(r.get("evidence") or {},url=r["url"])),region,
                              check_collection=True)
        parsed = intelligence.prepare_events([r],asset=dict(asset,name=asset.get("name","")))
        if not parsed or not parsed[0]["relevant"]:
            rejects["垃圾或無關"] += 1
            continue
        row = parsed[0]
        public = row.get("effective_session")
        stamp = original_time if strict else public
        if not public or not stamp or stamp>end or public>end:
            rejects["缺有效時點或晚於截止"] += 1
            continue
        label = "傳聞" if row["tier"]=="D" else {"未評估":"未判定"}.get(row["sentiment"],row["sentiment"])
        group = "傳聞" if label=="傳聞" else "官方" if row.get("official") else row["channel"]
        ident = catalog.digest([VERSION,row["title"],row["url"],row["published"],row["source"] if "source" in row else None])
        candidates.append(dict(row,id=ident,label=label,topic=topic(row),group=group,session=stamp,
                               known=original_time,_key=intelligence.title_key(row)))
    kept, seen, nearby = [], set(), defaultdict(list)
    for r in sorted(candidates,key=lambda r:(r["session"],r.get("local_time") or "",r["id"])):
        ordinal = date.fromisoformat(r["published"]).toordinal()
        if r["url"] in seen or any(intelligence.same_event(r,old)
                                   for d in range(ordinal-2,ordinal+3) for old in nearby.get(d,())):
            rejects["重複"] += 1
            continue
        nearby[ordinal].append(r)
        kept.append(r)
        seen.add(r["url"])
    return kept, dict(rejects)


def classification(rows, labels):
    matrix = [[0]*len(LABELS) for _ in LABELS]
    strata, sources = defaultdict(Counter), Counter()
    for r in rows:
        sources[r.get("source") or "未知"]+=1
        cell = strata[(r["group"],r["label"])]
        cell["total"]+=1
        if r["id"] in labels:
            cell["reviewed"]+=1
            matrix[LABELS.index(r["label"])][LABELS.index(labels[r["id"]])]+=1
    n = len(rows)
    reviewed = sum(map(sum,matrix))
    scored = sum(r["score"] is not None for r in rows)
    return dict(version=VERSION,total=n,scored=scored,coverage=scored/n if n else None,
                sources=[dict(name=k,n=count,share=count/n) for k,count in sources.most_common()],
                concentration=sum((c/n)**2 for c in sources.values()) if n else None,
                topics=dict(Counter(r["topic"] for r in rows)), labels=LABELS, matrix=matrix,
                strata=[[a,b,c["total"],c["reviewed"]] for (a,b),c in sorted(strata.items())],
                reviewed=reviewed, agreement=sum(row[i] for i,row in enumerate(matrix))/reviewed if reviewed else None)


def moods(rows, dates, region, coverage=(), trusted=False, empty_at=None):
    buckets = defaultdict(list)
    for row in rows:
        if not trusted or row["tier"] in ("S","A","B"):
            buckets[row["session"]].append(row)
    observed = set(coverage) | {row["session"] for row in rows}
    empty_at = empty_at or {}
    result = {}
    for i,d in enumerate(dates):
        today = buckets[d]
        if not today:
            continue
        previous = dates[max(0,i-20):i]
        complete = (len(previous)==20 and all(x in observed or empty_at.get(x, "9999") <= d for x in previous)
                    and all(sessions.next_session(a,region)==b for a,b in zip(previous,previous[1:]+[d])))
        base = sum(len(buckets[x]) for x in previous)/20 if complete else None
        scored = [r for r in today if r["score"] is not None]
        result[d] = dict(date=d,n=len(today),scored=len(scored),score=intelligence.index(scored),
                         baseline=base,heat=100*(len(today)/base-1) if base else None,
                         ids=[r["id"] for r in scored],groups=dict(Counter(r["group"] for r in today)))
    return result


def sectors(data, region, end, strict=False):
    result = []
    for obj in (data.get("industry") or {}, data.get("signals") or {}, data.get("event_batches") or {}):
        for field in ("series","indicators","impacts"):
            for r in obj.get(field,[]):
                kind = "產業營收" if field=="series" else r.get("metric","供應鏈")
                if kind not in INDUSTRY or not day(r.get("date")) or not industry.safe_url(r.get("url")):
                    continue
                timed = dict(r,published=r["date"],evidence=dict(r.get("evidence") or {},url=r["url"]))
                pub = availability.reaction(timed,region)
                at = ready(timed,region,check_collection=True)
                stamp = at if strict else pub
                if stamp and stamp<=end and (not r.get("period") or r["period"]<=r["date"]):
                    result.append(dict(r,session=stamp,known=at,kind=kind,series=field=="series"))
    return sorted(result,key=lambda r:(r["session"],r["date"]))


def cycles(events, dates, audit=None):
    by_date = defaultdict(list)
    for row in events:
        if row["series"] and industry.quarter(row) is not None:
            by_date[row["session"]].append(row)
    known, result = {}, {}
    for d in sorted(set(by_date)|set(dates)):
        for r in by_date[d]:
            k = r["period"]
            old = known.get(k)
            if old and old["date"]==r["date"] and (old["value"]!=r["value"] or old.get("name")!=r.get("name")):
                known[k]=dict(r,conflict=True)
            elif not old or r["date"]>old["date"]:
                known[k]=r
        tail = sorted(known.values(),key=lambda r:r["period"])[-3:]
        stage, note = industry.cycle(tail,d)
        if any(r.get("conflict") for r in tail):
            stage, note = "未評估", "同季同發布日的數值矛盾，請核對版本。"
        if audit is not None and d==dates[-1]:
            audit.update(quarters=tail, stage=stage, reason=note)
        if stage!="未評估":
            result[d]=dict(stage=stage,note=note,value=tail[-1]["value"],url=tail[-1]["url"],
                           period=tail[-1]["period"],session=tail[-1]["session"])
    if audit is not None:
        audit["last"] = result[max(result)] if result else None
    return result
