"""Plan local data checks without fetching, importing or mutating research records."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import re

from ..quant.strategies import LABELS, hybrid
from . import completion, event_inputs, event_stream, health_observations as obs, history, market, quality, refresh, sessions

MODES = {"gaps": (obs.GAP, obs.UNSAMPLED), "stale": (obs.OLD,), "revisions": (obs.CONFLICT,)}
DEFAULT = dict(strategies=["hold", "dca", "ma"], slow=20)


def validate_dates(start, end):
    if not all(isinstance(d, str) and quality.day(d)==d for d in (start, end)) or start>end:
        raise ValueError("請核對起訖日，起日不得晚於迄日")
    if (date.fromisoformat(end)-date.fromisoformat(start)).days > 3660:
        raise ValueError("單次健檢最多十年，請分段查詢")
    return start, end


def interval(preset, request, obj, config):
    if preset=="custom":
        return validate_dates(request.get("start"), request.get("end"))
    if preset=="strategy" and config:
        return validate_dates(config.get("start"), config.get("end"))
    end = date.fromisoformat(obj.get("asof", obj["cutoff"]))
    if preset=="strategy":
        # Same default window as the strategy desk, without shortening it when data is missing.
        region = obj["asset"]["market"]
        dates = prior_sessions(end+timedelta(days=1), region, 252)
        if len(dates)<252:
            raise ValueError("交易日曆不足以回推 252 日，請改選自訂區間")
        return dates[-1], dates[0]
    if preset in ("7d", "30d", "90d"):
        start = end-timedelta(days=int(preset[:-1])-1)
    elif preset in ("1y", "3y", "5y"):
        year = end.year-int(preset[0])
        try:
            start = end.replace(year=year)
        except ValueError:  # Leap day
            start = date(year, 2, 28)
        start += timedelta(days=1)
    else:
        raise ValueError("請選擇健檢區間")
    return validate_dates(start.isoformat(), end.isoformat())


def prior_sessions(start, region, count):
    dates = []
    while len(dates)<count and start>date.min:
        start -= timedelta(days=1)
        if start.year not in sessions.CALENDARS[region]:
            break
        if sessions.trading(start, region):
            dates.append(start.isoformat())
    return dates


def warmup(config, region, start, index, now):
    cfg = dict(DEFAULT, **config)
    names = cfg["strategies"]
    if (not isinstance(names, list) or not 1<=len(names)<=len(LABELS)
            or any(not isinstance(n, str) or n not in LABELS for n in names) or len(set(names))!=len(names)):
        raise ValueError("請重新選擇回測策略")
    for field in ("slow","rsiDays","signalDays","bandDays","lookback","skip"):
        if field in cfg and (type(cfg[field]) is not int or not (0 if field=="skip" else 1)<=cfg[field]<=500):
            raise ValueError("暖機參數超出範圍")
    cfg["hybrids"] = hybrid.configure(cfg)
    needs = {n:hybrid.warmup(n, cfg) for n in names}
    dates = prior_sessions(date.fromisoformat(start), region, max(needs.values()))
    available = 0
    for stamp in dates:
        if obs.price_cell(stamp, region, index, now)[0]!=obs.OK:
            break
        available += 1
    return [dict(strategy=LABELS[n], required=count, available=min(count, available),
                 short=max(count-available, 0), start=dates[count-1] if count and count<=len(dates) else None,
                 end=dates[0] if count and dates else None) for n,count in needs.items()]


def previous(root, obj):
    folder = refresh.snapshot_path(root, obj["key"], obj["stamp"]).parent.parent
    earlier = [p for p in folder.iterdir() if re.fullmatch(r"\d{8}T\d{12}Z", p.name)
               and p.name < obj["stamp"] and (p/"dashboard.html").is_file()]
    if not earlier:
        return None
    path = max(earlier, key=lambda p:p.name)/"report.json"
    if path.resolve()!=path or not path.is_file():
        raise ValueError("前版研究路徑無效")
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if any(asset[k]!=obj["asset"][k] for k in ("market","symbol","type","currency")):
        raise ValueError("前版研究標的或幣別不符")
    cutoff = quality.day(report.get("quality", {}).get("date")) or quality.day(report.get("date"))
    if not cutoff:
        raise ValueError("前版研究缺基準日")
    return dict(stamp=path.parent.name, asset=obj["asset"], data=report["research"]["data"], cutoff=cutoff,
                asof=quality.day(report.get("date")) or cutoff)


def group_ranges(cells, mode, changed):
    """Coalesce actionable dates without treating weekends as missing sessions."""
    ranges, prior = [], None
    for stamp in sorted(cells):
        state, reason, _ = cells[stamp]
        if state==obs.CLOSED:
            continue
        if stamp in changed:
            state, reason = "修訂", "與前版同日或同期紀錄不同，請核對來源"
        selected = state in MODES[mode] or state=="修訂"
        if state in (obs.OK, obs.EMPTY, obs.NA):
            prior = None
            continue
        if prior != (state, reason):
            ranges.append(dict(start=stamp, end=stamp, count=1, state=state, reason=reason, selected=selected))
        else:
            ranges[-1]["end"] = stamp
            ranges[-1]["count"] += 1
        prior = state, reason
    return ranges


def summarize(obj, kind, cells, old, mode, end, today):
    title, source, impact = obs.KINDS[kind]
    if kind=="prices":
        source = (market.evidence(obj["data"]).get("source") or "未註明來源")+" · "+source
    observed = sorted(d for d,c in cells.items() if c[0] in (obs.OK, obs.EMPTY, obs.OLD))
    latest = observed[-1] if observed else None
    age = (today-date.fromisoformat(latest)).days if latest else None
    if (kind=="prices" and latest and age>7 and end>=obj["cutoff"]
            and cells[latest][0]==obs.OK):
        cells[latest] = obs.OLD, "最新行情距市場今日逾 7 天", cells[latest][2]
    common = [d for d in cells.keys() & old.keys() if cells[d][2] is not None and old[d][2] is not None]
    changed = {d for d in common if cells[d][2]!=old[d][2]}
    ranges = group_ranges(cells, mode, changed)
    counts = Counter(v[0] for v in cells.values())
    meta = obs.coverage(obj["data"],kind)
    scheduled = (kind=="etf" and meta.get("disclosures")) or (kind in ("facts","industry") and meta.get("due"))
    known = (kind in ("prices","actions","news") or scheduled) and not any(
        counts[s] for s in (obs.UNKNOWN, obs.UNSAMPLED, obs.NA))
    total = len(cells)-counts[obs.CLOSED]-counts[obs.HALT]
    complete = round(100*(counts[obs.OK]+counts[obs.EMPTY])/total, 1) if known and total else None
    return dict(kind=kind, title=title, source=source, impact=impact, first=observed[0] if observed else None,
                last=latest, age=age, complete=complete, counts=counts, ranges=ranges,
                requests=sum(r["selected"] for r in ranges), compared=len(common), changed=len(changed),
                calendar=[[d,"修訂" if d in changed else cells[d][0],cells[d][1]] for d in sorted(cells)])


def inspect(obj, request, now, prior=None, *, step=None, root=None):
    kinds, mode = request.get("kinds", ["prices"]), request.get("mode", "gaps")
    if (not isinstance(kinds,list) or not 1<=len(kinds)<=len(obs.KINDS)
            or any(not isinstance(k,str) or k not in obs.KINDS for k in kinds) or len(set(kinds))!=len(kinds)
            or not isinstance(mode,str) or mode not in MODES):
        raise ValueError("請選擇資料類型與核對方式")
    region = obj["asset"]["market"]
    today = sessions.local_clock(now.isoformat(), region).date()
    config = request.get("strategy", {})
    if not isinstance(config, dict) or config and (config.get("key"),config.get("stamp"))!=(obj["key"],obj["stamp"]):
        raise ValueError("回測設定與最新研究不符，請重新選擇")
    start, end = interval(request.get("period","3y"), request, obj, config)
    if step:
        step("清洗", start=start, end=end, records=len(obj["data"].get("prices", [])))
    index = obs.price_index(obj)
    before = obs.price_index(prior) if prior else None
    if step:
        step("驗證")
    groups = []
    for kind in kinds:
        current = obj
        # Revision comparisons and repair fingerprints must always use the original snapshots.
        if kind == "etf" and mode != "revisions" and root is not None and obj["asset"]["type"] == "ETF":
            from .etf_inputs import project
            local = project(root, obj["asset"], obj["data"], min(end, obj["cutoff"]))
            current = dict(obj, data=dict(obj["data"], etf_history=local["etf_history"]))
        cells = obs.observations(current, kind, start, end, now, index)
        old = obs.observations(prior, kind, start, end, now, before) if prior else {}
        group = summarize(obj, kind, cells, old, mode, end, today)
        if kind == "news":
            cutoff = min(obj.get("asof",obj["cutoff"]),end)
            rows, _ = event_stream.news(obj["data"],obj["asset"],cutoff)
            coverage = event_stream.publication_days(obj["data"],rows,region,[start,cutoff])
            group["sampling"] = coverage["counts"]
            group["unclassified"] = coverage["unclassified"]
        groups.append(group)
    # The simulation threshold concerns the full tail ending at the last observed bar.
    # Neither the selected range nor a hypothetical repair is counted as extra history.
    # Simulation uses validated closing levels, independently of executable volume.
    rows, _ = quality.clean(obj["data"].get("prices", []), min(end, obj["cutoff"]))
    rows = [r for r in rows if index[1].get(r["date"], (None,))[0]!=obs.CONFLICT
            and not r.get("halted") and sessions.verified(r["date"],region)
            and sessions.boundary(r["date"],region)<=now]
    warnings = [obj.get("warning","")]
    if "prices" in kinds:
        warnings.extend(i["reason"] for i in quality.price_issues(obj) if not i["date"])
    return dict(key=obj["key"], stamp=obj["stamp"], cutoff=obj["cutoff"], today=today.isoformat(),
                start=start, end=end, mode=mode, calendar=sessions.VERSION, previous=prior and prior["stamp"],
                groups=groups, sample=history.sample(rows, region), warning="。".join(filter(None,warnings)),
                warmup=warmup(config, region, start, index, now), customStrategy=bool(config))


def read_inputs(root, request):
    key, stamp = request.get("key"), request.get("stamp")
    if not isinstance(key,str) or not isinstance(stamp,str):
        raise ValueError("請指定本機最新研究")
    obj = completion.exchange(root, dict(key=key, stamp=stamp, op="inspect"), packet_only=True, include_report_date=True)
    local, _ = event_inputs.read(root, key)
    if local:
        obj["data"]["signals"] = local
    event_inputs.attach(root, key, obj["data"])
    obj["asof"] = obj.pop("reportDate") or obj["cutoff"]
    prior = previous(root, obj) if request.get("mode")=="revisions" else None
    return obj, prior


def exchange(root, request):
    obj, prior = read_inputs(root, request)
    return inspect(obj, request, datetime.now(timezone.utc), prior, root=root)
