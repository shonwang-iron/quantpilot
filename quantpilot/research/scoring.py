"""Versioned research scores. Missing dimensions never transfer weight to other signals."""

from math import isfinite
from statistics import mean

from .analysis import combine
from .industry import recent_quarters
from .quality import positive

WEIGHTS = dict(fundamental=25, industry=20, valuation=15, technical=10, flow=10, sentiment=10, risk=10)
LABELS = dict(zip(WEIGHTS, ("基本面", "產業成長", "估值合理性", "技術趨勢", "籌碼與資金", "市場情緒", "風險控制")))
TIERS = ((90, "高度正向"), (80, "正向"), (70, "偏正向"), (60, "中立"), (50, "偏負向"), (0, "負向"))


def label(total):
    if total is None:
        return "資料不足，無完整總分"
    return next(name for bound, name in TIERS if total >= bound)


HORIZONS = (3, 12, 36)


def preset(base, horizon, long_term, short_term):
    if horizon not in HORIZONS:
        raise ValueError("評分期限應為 3、12 或 36 個月")
    shift = {3: -5, 12: 0, 36: 5}[horizon]
    weights = base.copy()
    for longer, shorter in zip(long_term, short_term):
        weights[longer] += shift
        weights[shorter] -= shift
    return weights


def finish(values, weights, labels, horizon, reason):
    result = combine(values, weights, {k: labels[k] for k in weights})
    if result["total"] is not None:
        result["total"] = round(result["total"], 2)
    result.update(label=label(result["total"]), horizon=horizon, reason=reason,
                  missing=[k for k in weights if result["items"][k]["score"] is None])
    return result


def stock(asset, model, tech, mood, sector, rows, flows, asof, horizon=12):
    weights = preset(WEIGHTS, horizon, ("fundamental", "industry"), ("technical", "risk"))
    reason = f"{horizon} 個月研究。"
    if asset["market"] == "US":
        del weights["flow"]
        weights["fundamental"] += 5
        weights["valuation"] += 5
        reason += "美股採六維，無台股三大法人項，基本面與估值各增 5 個百分點。"
    else:
        reason += "台股採七維，法人資料缺漏時保留缺項。"
    if model["profile"] == "金融業":
        weights["fundamental"] -= 5
        weights["valuation"] += 5
        reason += "金融業不套用一般企業槓桿比率，基本面移 5 個百分點至 PB 估值。"
    values = {}

    def add(key, value, why, **inputs):
        values[key] = dict(score=None if value is None else round(max(0, min(100, value)), 2),
                           rationale=why, inputs=inputs)

    factors = model.get("scores", {})
    core = factors.get("fundamental")
    health = factors.get("financial")
    if core:
        parts = [core] + ([health] if health and model["profile"] != "金融業" else [])
        add("fundamental", mean(p["score"] for p in parts),
            "可用基本面及財務健康子項等權。" + "。".join(p["rationale"] for p in parts),
            components=parts, fiscal=model.get("fiscal"))
    else:
        add("fundamental", None, "基本面需至少兩項可比的成長或獲利指標。")

    series = sector.get("series", [])[-3:]
    if recent_quarters(series, asof) and all(r.get("date", "") <= asof for r in series):
        yoy = mean(r["value"] for r in series)
        add("industry", 50+2*yoy, f"本機補充待核實。近三季產業營收年增均值 {yoy:.2f}%，50 ＋ 2 × 均值。", series=series)
    if "industry" not in values:
        add("industry", None, "需三個連續季度的產業營收年增率，末季距基準日不得超過 150 天。", series=series)

    value = factors.get("valuation")
    add("valuation", value["score"] if value else None,
        value["rationale"] if value else "需同日估值及至少 12 個歷史月份。",
        factors=value.get("factors", []) if value else [],
        multiples={k: {f: v.get(f) for f in ("current", "n", "percentile")}
                   for k, v in model.get("multiples", {}).items()})
    ma = tech.get("averages", {})
    if positive(ma.get("20")) and positive(ma.get("60")):
        spread = ma["20"]/ma["60"]-1
        add("technical", 50+500*spread, f"MA20 相對 MA60 乖離 {spread:.2%}，50 ＋ 5 × 乖離百分數。",
            ma20=ma["20"], ma60=ma["60"], date=tech["date"])
    else:
        add("technical", None, "需 60 筆可驗證的還原日線。")

    # A missing day is not zero flow. Do not add the published total to its components.
    by_day = {r["date"]: r for r in flows}
    samples = []
    if asset["market"] == "TW" and len({r["date"] for r in rows[-5:]}) == 5:
        for row in rows[-5:]:
            flow = by_day.get(row["date"], {})
            net = flow.get("net_shares", {}).get("三大法人買賣超股數")
            if type(net) in (float, int) and isfinite(net) and positive(row.get("volume")):
                samples.append(dict(date=row["date"], net=net, volume=row["volume"],
                                    url=flow.get("evidence", {}).get("url")))
    if len(samples) == 5:
        ratio = 100*sum(r["net"] for r in samples)/sum(r["volume"] for r in samples)
        add("flow", 50+2*ratio, f"五日三大法人淨買超占成交股數 {ratio:.2f}%，50 ＋ 2 × 占比百分數。", days=samples)
    elif "flow" in weights:
        add("flow", None, f"近五個交易日需完整法人與成交股數，已配對 {len(samples)} 日。", days=samples)

    w = mood["windows"]["30"]
    idx = w.get("index") if w["count"] >= 5 else None
    add("sentiment", 50+idx/2 if idx is not None else None,
        f"30 日有效樣本 {w['count']} 筆，50 ＋ 情緒指數 {idx:.2f}／2。{w['reliability']}" if idx is not None
        else "30 日有效樣本未滿五筆。", count=w["count"], index=idx, counts=w["counts"])
    if len(rows) >= 61:
        prices = [r["adjusted"] for r in rows[-253:]]
        peak = prices[0]
        dd = 0
        for price in prices:
            peak = max(peak, price)
            dd = max(dd, 100*(1-price/peak))
        vol = tech["annualized_volatility_pct"]
        add("risk", 100-vol-dd, f"近 {len(prices)-1} 日，100 − 年化波動 {vol:.2f}% − 最大回撤幅度 {dd:.2f}%。高分代表風險較低。",
            volatility=vol, drawdown=dd, start=rows[-len(prices)]["date"], end=rows[-1]["date"])
    else:
        add("risk", None, "至少需 60 筆日報酬才能評估下行風險。")

    return dict(finish(values, weights, LABELS, horizon, reason), asof=asof)


def summary(rating):
    return dict(score=rating["total"], coverage=rating["coverage"], score_months=rating.get("horizon"), score_version=rating["version"],
                dimensions={k: v["score"] for k, v in rating["items"].items()},
                rationales={k: v["rationale"] for k, v in rating["items"].items()})


def comparison(rating, previous, history):
    version = rating["version"]
    same = bool(previous and previous.get("score_version") == version)
    trail = [dict(date=s["date"], score=s.get("score"), coverage=s.get("coverage"))
             for s in history if s.get("date") and s.get("score_version") == version][-60:]
    diffs = {}
    if same:
        for k, row in rating["items"].items():
            before = previous.get("dimensions", {}).get(k)
            after = row["score"]
            if before != after:
                diffs[k] = dict(before=before, after=after, reason=row["rationale"],
                                prior=previous.get("rationales", {}).get(k))
    prev = {k: previous.get(k) for k in ("date", "score", "score_version", "coverage", "dimensions")} if previous else None
    return dict(previous=prev, comparable=same, changes=diffs, history=trail)
