"""Fund-specific diagnostics. Never treat the broad market as the fund's target index."""

from collections import defaultdict
from math import log10, sqrt
from statistics import mean, median, stdev

from . import scoring, sessions
from .quality import day, positive

WEIGHTS = dict(quality=20, diversity=15, tracking=15, costs=10, liquidity=10,
               rules=10, risk=10, flow=5, sentiment=5)
LABELS = dict(zip(WEIGHTS, ("成分股品質", "分散程度", "追蹤品質", "基金費用", "流動性",
                              "指數編製透明度", "風險與回撤", "資金流向", "市場情緒")))


def exposures(fund):
    weights = defaultdict(float)
    for r in fund.get("holdings", []):
        if r.get("symbol") and positive(r.get("weight")):
            weights[r["symbol"].strip().upper()] += r["weight"]
    return dict(weights)


def tracking(rows, cutoff, market="TW"):
    # Paired, same-currency, distribution-adjusted NAV and total-return index levels.
    ordered = sorted(rows, key=lambda r: r["date"])
    if len(ordered) < 61 or len({r["date"] for r in ordered}) != len(ordered):
        return None
    if any(not day(r["date"]) or r["date"] > cutoff or not positive(r.get("nav"))
           or not positive(r.get("index")) for r in ordered):
        return None
    ordered = ordered[-253:]
    if any(not sessions.continuous(a, b, market)
           for a, b in zip(ordered, ordered[1:])):
        return None
    active = [(b["nav"]/a["nav"]-b["index"]/a["index"])*100 for a, b in zip(ordered, ordered[1:])]
    first, last = ordered[0], ordered[-1]
    return dict(n=len(active), start=first["date"], end=last["date"], error=stdev(active)*sqrt(252),
                difference=100*(last["nav"]/first["nav"]-last["index"]/first["index"]))


def analyse(asset, data, rows, tech, cutoff):
    fund, inputs = data.get("fund", {}), data.get("inputs", {})
    if not day(inputs.get("date")) or inputs["date"] > cutoff:
        inputs = {}
    profile, flow = fund.get("profile", {}), fund.get("flow", {})
    scores, metrics = {}, []
    def add(name, value, unit, period, method):
        metrics.append(dict(name=name, value=value, unit=unit, period=period, method=method))
    def score(key, value, reason):
        scores[key] = dict(score=max(0, min(100, value)), rationale=reason)
    date_h = (fund.get("holdings_evidence") or {}).get("published")
    weights = exposures(fund)
    total = sum(weights.values())
    full = bool(day(date_h) and date_h <= cutoff and 99 <= total <= 101)
    if weights:
        add("可識別持股權重", total, "%", date_h, "未涵蓋部位不補值")
        top = sorted(weights.values(), reverse=True)
        add("最大已揭露部位", top[0], "%", date_h, "同代號持股加總")
        if len(top) >= 10:
            add("已揭露前十大", sum(top[:10]), "%", date_h, "依持股權重排序")
    if full:
        hhi = sum((w/total)**2 for w in weights.values())
        add("集中度 HHI", hhi, "", date_h, "權重正規化後的平方和")
        add("有效持股數", 1/hhi, "檔", date_h, "1／HHI")
        score("diversity", 50*log10(1/hhi), f"50 × log10（有效持股數 {1/hhi:.1f}）")
    roe = profile.get("roe")
    profile_day = profile.get("evidence", {}).get("published")
    if roe is not None and day(profile_day) and profile_day <= cutoff:
        add("成分股加權 ROE", roe, "%", profile_day, "發行商公布口徑")
        score("quality", 30+3*roe, f"30＋3 × 發行商加權 ROE {roe:g}%")
    if inputs.get("expense_pct") is not None:
        fee = inputs["expense_pct"]
        add("年度總費用率", fee, "%", inputs["date"], "補充資料，非個別經理費")
        score("costs", 100-100*fee, f"100－100 × 總費用率 {fee:g}%")
    if profile.get("rules") and fund.get("index") and day(profile_day) and profile_day <= cutoff:
        score("rules", 100, "已揭露指數名稱及定期調整規則，只衡量揭露完整度")
    track = tracking(inputs.get("tracking", []), cutoff, asset["market"]) if inputs.get("benchmark") == fund.get("index") and fund.get("index") else None
    if track:
        desc = f"{track['start']} 起共 {track['n']} 個日報酬，淨值與標的指數均含息"
        add("年化追蹤誤差", track["error"], "%", track["end"], desc)
        add("累積追蹤差距", track["difference"], "百分點", track["end"], desc)
        score("tracking", 100-25*track["error"], f"100－25 × 年化追蹤誤差 {track['error']:.2f}%")
    if len(rows) >= 20 and all(r.get("volume") is not None and r["volume"] >= 0 for r in rows[-20:]):
        turnover = median(r["close"]*r["volume"] for r in rows[-20:])
        anchor = 100000000 if asset["market"] == "TW" else 5000000
        add("20 日成交額中位數", turnover, asset["currency"], cutoff, "未還原收盤價 × 成交股數")
        score("liquidity", 100*turnover/(turnover+anchor), f"成交額中位數 {turnover:,.0f}／（該值＋{anchor:,}）×100")
    vol = tech.get("annualized_volatility_pct")
    if vol is not None and len(rows) >= 252:
        score("risk", 100-vol+tech["max_drawdown_pct"],
              f"100－年化波動 {vol:.1f}－最大回撤絕對值 {abs(tech['max_drawdown_pct']):.1f}")
    if (flow.get("evidence", {}).get("published") == cutoff and positive(flow.get("outstanding_units"))
            and flow.get("net_unit_change") is not None):
        rate = 100*flow["net_unit_change"]/flow["outstanding_units"]
        add("單位淨變動率", rate, "%", cutoff, "單位淨變動／流通單位，分割時可能失真")
        if abs(rate) < 10:
            score("flow", 50+10*rate, f"50＋10 × 單日單位淨變動率 {rate:.2f}%")
        if rows and positive(flow.get("nav")):
            add("收盤折溢價", 100*(rows[-1]["close"]/flow["nav"]-1), "%", cutoff, "同日收盤價／每單位淨值－1")
    return dict(metrics=metrics, scores=scores, profile="ETF", complete=full, weight=total,
                holdings_date=date_h, tracking=track, fund_profile=profile, index=fund.get("index"))


def rating(model, mood, horizon=12):
    values = dict(model.get("scores", {}))
    w = mood["windows"]["30"]
    if w["count"] >= 5 and w["index"] is not None:
        values["sentiment"] = dict(score=50+w["index"]/2, rationale="50＋30 日情緒指數／2")
    weights = scoring.preset(WEIGHTS, horizon, ("quality", "tracking"), ("liquidity", "risk"))
    return scoring.finish(values, weights, LABELS, horizon,
                          f"{horizon} 個月研究。ETF 採九維基金權重，依持股、追蹤與費用等資料評估。")
