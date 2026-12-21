"""Interactive offline evidence review and event-study request boundary."""
from collections import defaultdict

from ..quant import catalog
from . import availability, backtests, event_inputs, event_stream as stream, event_study, intelligence, market, quality, sessions


def select_events(kind, rows, sectors, moods, threshold, heat):
    events = []
    if kind=="industry":
        grouped=defaultdict(list)
        for r in sectors:
            grouped[r["session"],r["kind"]].append(r)
        for (d,k),items in grouped.items():
            measure = "產業營收年增率 %" if items[0]["series"] else " · ".join(str(items[0].get(field,"")) for field in ("kind","name","unit"))
            events.append(dict(session=d,group=k,measure=measure,signal=items[0].get("value") if len(items)==1 else None,title="、".join(r.get("name") or k for r in items),
                               sources=[r["url"] for r in items]))
    elif kind=="sentiment":
        for d,m in moods.items():
            if m["score"] is None or abs(m["score"])<=threshold:
                continue
            if heat and (m["heat"] is None or m["heat"]<heat):
                continue
            events.append(dict(session=d,measure="情緒指數",signal=m["score"],group="正向" if m["score"]>0 else "負向",
                               title=f"情緒 {m['score']:.1f} · {m['scored']} 筆",sources=m["ids"]))
    else:
        for r in rows:
            if r["group"] in ("官方","傳聞"):
                events.append(dict(session=r["session"],group=r["group"],title=r["title"],sources=[r["url"]]))
    return events


def exchange(root, body):
    key,op=body.get("key"),body.get("op")
    if op not in ("view","import","review"):
        raise ValueError("事件研究操作無效")
    kind=body.get("kind","industry")
    threshold,heat=body.get("threshold",20),body.get("heat",0)
    if kind not in ("industry","sentiment","source") or threshold not in (20,40,60) or heat not in (0,50,100,200):
        raise ValueError("事件群組或門檻無效")
    obj=backtests.packet(root,dict(key=key,stamp=body.get("stamp")))
    data,region=obj["data"],obj["asset"]["market"]
    prices=backtests.prices(obj)
    dates=sorted({p["date"] for p in prices if sessions.verified(p["date"],region)})
    if not dates:
        raise ValueError("需有可核對的開市日行情")
    end=dates[-1]
    current=obj["data"].get("signals",{})
    _,labels=event_inputs.read(root,key)
    if op!="view" and (body.get("fingerprint")!=catalog.digest(obj) or body.get("confirm") is not True):
        raise ValueError("請先重新載入核對最新版本，再確認儲存")
    if op=="import":
        current=event_inputs.validate(body.get("content"),key,obj["cutoff"])
        data["signals"]=current
    rows,rejected=stream.news(data,obj["asset"],end)
    if op=="review":
        changes=body.get("labels")
        ids={r["id"] for r in rows}
        if not changes or not isinstance(changes,dict) or any(k not in ids or v not in stream.LABELS for k,v in changes.items()):
            raise ValueError("複核資料與事件清單不符")
        labels.update(changes)
    mood=stream.moods(rows,dates,region,current.get("coverage",[]))
    sectors=stream.sectors(data,region,end)
    cycle=stream.cycles(sectors,dates)
    events=select_events(kind,rows,sectors,mood,threshold,heat)
    proxy=body.get("proxy")
    peer=None
    if proxy:
        if not isinstance(proxy,dict) or not isinstance(proxy.get("key"),str) or proxy["key"]==key or proxy["key"][:2]!=region:
            raise ValueError("產業控制須選同市場的其他標的")
        peer=backtests.packet(root,dict(key=proxy["key"],stamp=proxy.get("stamp")))
    series=backtests.prices(peer) if peer else None
    filings={d for r in data.get("facts",[])+current.get("facts",[]) if r.get("metric") in ("revenue","eps","net_income")
             and (d:=availability.reaction(r,region)) and d<=end}
    filings.update(r["session"] for r in rows if r["topic"]=="財報")
    # Pre-specified family includes overall and subgroup tests over all available filters.
    family=5*(len(stream.INDUSTRY)+1+3*4*3+3)*2
    windows=event_study.study(data,region,dates,events,series,filings,family)
    scores=defaultdict(list)
    for row in rows:
        if row["score"] is not None:
            scores[row["session"]].append(row)
    rolling={d:intelligence.index([r for t in dates[max(0,i-6):i+1] for r in scores[t]])
             for i,d in enumerate(dates)}
    quotes={r["date"]:r.get("close") for r in prices}
    trace=[dict(date=d,price=quotes[d] if quality.positive(quotes[d]) else None,mood=mood.get(d,{}).get("score"),rolling=rolling.get(d),
                cycle=cycle.get(d,{}).get("value"),stage=cycle.get(d,{}).get("stage"))
           for d in dates]
    clean=[dict({k:r.get(k) for k in ("id","published","title","source","url","label","group","topic","session","known","tier")},
                review=labels.get(r["id"])) for r in rows]
    result=dict(key=key,end=end,stamp=obj["stamp"],currency=obj["asset"]["currency"],fingerprint=catalog.digest(obj),
                content=current or dict(key=key,**{k:[] for k in event_inputs.GROUPS}),
                model=stream.classification(rows,labels),rows=clean,rejected=rejected,days=list(mood.values()),
                industry=sectors,trace=trace,windows=windows,events=events,tests=family,kind=kind,heat=heat,
                threshold=threshold,calendar=sessions.VERSION,proxy=proxy,market=market.evidence(data).get("source"),
                refs=[{k:r.get(k) for k in ("source","url","published","series")} for r in data.get("sources",[]) if r.get("series") in ("history","benchmark")],
                proxyRef=market.evidence(peer["data"]) if peer else None,
                controls="大盤＋"+proxy["key"] if peer else "大盤",version="events-v1")
    if op=="import":
        event_inputs.save(root,key,content=current)
    elif op=="review":
        event_inputs.save(root,key,labels=changes)
    return result
