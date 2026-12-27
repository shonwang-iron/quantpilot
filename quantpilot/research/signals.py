"""Signals from timestamped releases. All decisions occur at the session close."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date

from . import availability, event_stream as stream, sessions
from .quality import day, positive

LABELS = {"growth":"基本面成長","value":"估值區間","cycle":"產業景氣循環","mood":"市場情緒"}
GAPS = {"growth":"需可得的同季營收、淨利、營益率與營業現金流",
        "value":"需 12 筆先前 PE、PB 及當日正倍數，請核對訓練窗",
        "cycle":"需有可得時間的連續三季產業營收年增率",
        "mood":"需當日 5 筆可信分類及前 20 交易日可核對的非零熱度基線"}


def facts(data,region,end):
    changes = defaultdict(list)
    for row in [*data.get("facts",[]),*data.get("signals",{}).get("facts",[])]:
        if row.get("metric") not in ("revenue","net_income","operating_margin","operating_cash_flow","pe","pb"):
            continue
        at = stream.ready(row,region)
        if not (row.get("evidence") or {}).get("url") or not day(row.get("period")) or not at or at>end or availability.reason(row,at,region):
            continue
        changes[at].append(row)
    return changes


def growth(known, d, cfg):
    periods = sorted({p for k,p in known if k=="revenue"})
    if not periods:
        return
    now = periods[-1]
    if not day(now) or (date.fromisoformat(d)-date.fromisoformat(now)).days>180:
        return
    prior = next((x for x in reversed(periods[:-1]) if day(x) and
                  355<=(date.fromisoformat(now)-date.fromisoformat(x)).days<=375),None)
    if not prior:
        return
    fields = ["revenue","net_income","operating_margin","operating_cash_flow"]
    current = [known.get((k,now)) for k in fields]
    old = [known.get((k,prior)) for k in fields[:2]]
    if not all(current+old):
        return
    for row in current+old:
        if not day(row.get("start")) or not 75<=(date.fromisoformat(row["period"])-date.fromisoformat(row["start"])).days<=105:
            return
    if len({r["start"] for r in current})>1 or old[0]["start"]!=old[1]["start"]:
        return
    if not all(positive(b["value"]) and a["unit"]==b["unit"] for a,b in zip(current,old)):
        return
    sales, profit = [100*(a["value"]/b["value"]-1) for a,b in zip(current,old)]
    margin, cash = (r["value"] for r in current[2:])
    buy = min(sales,profit)>=cfg["growthFloor"] and margin>0 and cash>0
    return dict(value=sales,buy=buy,sell=not buy,source=current[0]["evidence"]["url"],
                reason=f"{now} 對 {prior} 營收 {sales:.2f}%、淨利 {profit:.2f}%、營益率 {margin:g}%、營業現金流 {cash:g} {current[-1]['unit']}")


def financial(data, dates, region, cfg, names, training):
    changes = facts(data,region,dates[-1])
    fit_start,fit_end = training or (dates[0],dates[-1])
    known, versions, result = {}, {}, {k:{} for k in names}
    # Freeze reference distributions on the purged training period before OOS.
    reference = None
    for d in sorted(set(dates)|set(changes)):
        if training and d>fit_end and reference is None and "value" in names:
            reference = {metric:sorted(r["value"] for (k,period),r in known.items()
                         if k==metric and r and positive(r["value"]) and fit_start<=period<=fit_end)
                         for metric in ("pe","pb")}
        for r in changes[d]:
            key = r["metric"],r["period"]
            stamp, t = availability.publication(r,region)
            revision = (stamp,t.isoformat() if t else "")
            if key not in versions or revision>versions[key]:
                known[key],versions[key] = r,revision
            elif revision==versions[key] and known[key] and (known[key]["value"],known[key]["unit"])!=(r["value"],r["unit"]):
                known[key]=None
        if d<dates[0]:
            continue
        if "growth" in names:
            signal = growth(known,d,cfg)
            if signal:
                result["growth"][d]=signal
        if "value" not in names or not changes.get(d):
            continue
        candidates = [r["period"] for r in changes[d] if r["metric"] in ("pe","pb")]
        if not candidates:
            continue
        p=max(candidates)
        pair = [known.get((k,p)) for k in ("pe","pb")]
        if not all(r and positive(r["value"]) for r in pair) or (date.fromisoformat(d)-date.fromisoformat(p)).days>7:
            continue
        if not training:
            reference = {}
            for metric in ("pe","pb"):
                reference[metric]=sorted(r["value"] for (k,period),r in known.items()
                    if k==metric and r and positive(r["value"]) and fit_start<=period<=fit_end
                    and period<p)
        if not reference or (training and p<=fit_end) or min(map(len,reference.values()))<12:
            continue
        ranks = [100*bisect_right(reference[r["metric"]],r["value"])/len(reference[r["metric"]]) for r in pair]
        result["value"][d]=dict(value=sum(ranks)/2,buy=max(ranks)<=cfg["cheap"],sell=min(ranks)>=100-cfg["cheap"],
            source=pair[0]["evidence"]["url"], reason=f"{p} PE／PB 百分位 {ranks[0]:.1f}／{ranks[1]:.1f}，參考窗 {fit_start} 至 {min(fit_end,d)}")
    return result


def compile_signals(obj, bars, cfg, training=None, *, cycle_states=None):
    selected = set(cfg["strategies"]) & LABELS.keys()
    if not selected:
        return {},{}
    dates = [b["date"] for b in bars]
    data, region = obj["data"],obj["asset"]["market"]
    output = {name:{} for name in selected}
    if obj["asset"]["type"]=="股票" and selected & {"growth","value"}:
        output.update(financial(data,dates,region,cfg,selected & {"growth","value"},training))
    if "cycle" in selected:
        events = stream.sectors(data,region,dates[-1],True)
        last = None
        for d,row in stream.cycles(events,dates).items():
            if d<dates[0]:
                continue
            stage = row["stage"]
            up = stage in ("成長","復甦")
            state = dict(value=row["value"],buy=up,sell=not up,
                         source=row["url"],reason=stage+" · "+row["note"])
            if cycle_states is not None:
                cycle_states[d] = state
            if stage!=last:
                last=stage
                output["cycle"][d]=state
    if "mood" in selected:
        rows,_ = stream.news(data,obj["asset"],dates[-1],True)
        days = sorted({r["date"] for r in data["prices"] if r["date"]<=dates[-1] and sessions.verified(r["date"],region)})
        # A coverage date alone cannot prove when it was known. A late headline
        # corroborates a monitored session only once the headline is available.
        monitored = set(data.get("signals", {}).get("coverage", []))
        empty_at = {}
        for row in rows:
            public = row["effective_session"]
            if public in monitored and public < row["session"]:
                empty_at.setdefault(public, row["session"])
        for row in data.get("event_batches", {}).get("empty", []):
            known = stream.ready(dict(row, evidence={"url":row["url"]}), region, check_collection=True)
            if known:
                stamp = row["published"]
                empty_at[stamp] = min(known, empty_at.get(stamp, known))
        for d,r in stream.moods(rows,days,region,trusted=True,empty_at=empty_at).items():
            if d<dates[0] or r["score"] is None or r["heat"] is None:
                continue
            active = r["heat"]>=cfg["heatFloor"]
            output["mood"][d]=dict(value=r["score"],buy=active and r["score"]>cfg["moodFloor"],
                sell=active and r["score"]< -cfg["moodFloor"],source=r["ids"],
                reason=f"情緒 {r['score']:.1f}，熱度 {r['heat']:+.1f}%，可信分類 {r['scored']} 筆")
    missing = {name:GAPS[name] for name in sorted(selected) if not output[name]}
    return output,missing
