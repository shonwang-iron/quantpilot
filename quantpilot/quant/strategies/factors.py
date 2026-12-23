"""Versioned point-in-time strategy. Missing inputs never receive invented scores."""
from collections import Counter
from . import hybrid
from ...research import sessions
from ..models.features import Panel, estimate, valid, MINIMUM, WINDOW, RIDGE

NAME = "factorAI"
LABEL = "AI 多因子綜合"
WEIGHTS = {"ridge":35,"trend":15,"growth":15,"value":10,"cycle":15,"mood":10}
TITLES = dict(hybrid.NAMES,ridge="Ridge",trend="20 日動能")
MIN_WEIGHT = 65
HORIZON = 5


def recipe():
    return dict(version="factor-v1",weights=dict(WEIGHTS),minimum=MIN_WEIGHT,horizon=HORIZON,
                model="ridge-v1",window=WINDOW,minimumTrain=MINIMUM,penalty=RIDGE)


def combine(factors, threshold):
    missing, parts, notes, sources = [],{},[],[]
    available = 0
    for key,weight in WEIGHTS.items():
        item = factors.get(key)
        if not item:
            missing.append(TITLES[key])
            parts[key] = None
            notes.append(TITLES[key]+" 缺資料")
            continue
        value = item["score"] if "score" in item else int(item["buy"])-int(item["sell"])
        parts[key] = weight*value
        available += weight
        notes.append(f"{TITLES[key]} {parts[key]:+.2f}（{item['reason']}）")
        ref = item["source"]
        sources.extend(ref if isinstance(ref,list) else [ref])
    score = sum(v for v in parts.values() if v is not None)
    enabled = bool(factors.get("ridge") and factors.get("trend") and available>=MIN_WEIGHT)
    state = "停用" if not enabled else "進場" if score>=threshold else "退出" if score<=-threshold else "觀察"
    if enabled and missing:
        state += "（缺項未補權重）"
    reason = f"{state} · 可用 {available}% · "+(f"分數 {score:+.2f}／門檻 ±{threshold} · " if enabled else "")
    return dict(buy=enabled and score>=threshold,sell=enabled and score<=-threshold,weight=100,
                value=score if enabled else None,available=available,missing=missing,parts=parts,
                source=sources,reason=reason+"、".join(notes))


def build(rows, bars, region, actions, cfg, data, training):
    splits = {a["ex_date"] for a in actions if a["kind"]=="splits"}
    counts = Counter(r["date"] for r in rows)
    panel = Panel([r for r in rows if r["date"]<=bars[-1]["date"] and counts[r["date"]]==1
                   and sessions.verified(r["date"],region) and type(r.get("close")) in (float,int)
                   and 0<r["close"]<1e15],region,"close",HORIZON,splits)
    if not training and cfg.get("mode","explore")!="explore":
        training = (cfg["start"],cfg["end"])
    output, gaps = {},Counter()
    for bar in bars:
        d = bar["date"]
        i = panel.index[d]
        factors = {k:data[k].get(d) for k in ("growth","value","cycle","mood")}
        issue = None
        x = panel.features.get(i)
        samples,until = panel.train(i,training)
        impact = {}
        if x is None:
            issue = "缺少連續 21 日行情"
        else:
            factors["trend"] = dict(score=max(-1,min(1,x[2]/10)),reason=f"{x[2]:+.2f}%",source="收盤價 "+d)
            try:
                center,impact = estimate("ridge",samples,x)
                valid(center)
                factors["ridge"] = dict(score=max(-1,min(1,center/5)),source="收盤價 "+d,
                    reason=f"5 日估計 {center:+.2f}%，訓練 {len(samples)} 筆至 {until}")
            except (ValueError,ArithmeticError) as exc:
                issue = str(exc)
        signal = combine(factors,cfg["factorFloor"])
        if not issue and signal["value"] is None:
            issue = "可用因子權重未達 65%，需補充具時點的基本面或產業等資料"
        if issue:
            gaps[issue]+=1
            signal["reason"] = issue+" · "+signal["reason"]
        signal.update(trainEnd=until,train=len(samples),impact=impact)
        output[d]=signal
    return output,gaps
