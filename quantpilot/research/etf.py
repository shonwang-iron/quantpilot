"""Fund-specific diagnostics. Never treat the broad market as the fund's target index."""

from math import log10, sqrt
from statistics import mean, median, stdev

from . import holdings, scoring, sessions
from .quality import day, positive

WEIGHTS = dict(quality=20, diversity=15, tracking=15, costs=10, liquidity=10,
               rules=10, risk=10, flow=5, sentiment=5)
LABELS = dict(zip(WEIGHTS, ("成分股品質", "分散程度", "追蹤品質", "基金費用", "流動性",
                              "指數編製透明度", "風險與回撤", "資金流向", "市場情緒")))


def tracking(rows, cutoff, market="TW"):
    # Paired, same-currency, distribution-adjusted NAV and total-return index levels.
    if not isinstance(rows, list) or any(not isinstance(r, dict) or not day(r.get("date")) for r in rows):
        return None
    ordered = sorted(rows, key=lambda r: r["date"])
    if len(ordered) < 61 or len({r["date"] for r in ordered}) != len(ordered):
        return None
    if any(r["date"] > cutoff or not positive(r.get("nav"))
           or not positive(r.get("index")) for r in ordered):
        return None
    if any(not sessions.continuous(a, b, market)
           for a, b in zip(ordered, ordered[1:])):
        return None
    ordered = ordered[-253:]
    active = [(b["nav"]/a["nav"]-b["index"]/a["index"])*100 for a, b in zip(ordered, ordered[1:])]
    first, last = ordered[0], ordered[-1]
    return dict(n=len(active), start=first["date"], end=last["date"], error=stdev(active)*sqrt(252),
                difference=100*(last["nav"]/first["nav"]-last["index"]/first["index"]))


def benchmark_check(fund, inputs, cutoff, currency, market):
    if inputs.get("tracking_gap"):
        return None, inputs["tracking_gap"]
    if not inputs.get("tracking"):
        return None, ("缺實際追蹤指數名稱及含息配對序列" if not fund.get("index") else "缺含息淨值與基準指數配對序列")
    if not day(inputs.get("date")) or inputs["date"] > cutoff:
        return None, "資料日期無效或晚於行情基準日"
    if not inputs.get("benchmark_currency") or not inputs.get("benchmark_basis"):
        return None, "缺指數幣別或含息口徑，不能沿用基金聲明"
    if (not currency or inputs.get("currency") != currency
            or inputs.get("benchmark_currency") != currency):
        return None, "基金與指數必須同幣別"
    if not fund.get("index") or fund["index"] == "不適用" or inputs.get("benchmark") != fund["index"]:
        return None, "缺實際追蹤指數或指數名稱不符"
    if inputs.get("basis") != "total_return" or inputs.get("benchmark_basis") != "total_return":
        return None, "基金與指數必須同為含息口徑"
    ref = inputs.get("evidence") or {}
    if not holdings.https(inputs.get("url") or ref.get("url")) or not holdings.https(inputs.get("benchmark_url")):
        return None, "需分別提供基金及含息指數的 HTTPS 來源"
    if ref.get("published") and (not day(ref["published"]) or ref["published"] > cutoff):
        return None, "含息資料發布晚於基準日或日期無效"
    if isinstance(inputs["tracking"], list) and any(
            isinstance(row, dict) and any(k in row and row[k] != inputs[k] for k in
                ("currency", "benchmark_currency", "basis", "benchmark_basis", "benchmark"))
            for row in inputs["tracking"]):
        return None, "配對列幣別、指數或含息口徑不一致"
    stats = tracking(inputs["tracking"], inputs["date"], market)
    return (stats, f"通過 · {stats['n']} 筆同幣別含息報酬") if stats else (None, "需至少 61 筆連續、同日、正值且不重複的配對")


def fee_info(fund, inputs, cutoff, currency, asset=None):
    profile = fund.get("profile", {})
    options = []
    local = fund.get("local_fee", {})
    for item in (profile, local, inputs):
        if item is local and not isinstance(item.get("evidence"), holdings.ReviewedDisclosure):
            continue
        ref = item.get("evidence") or {}
        if item is inputs and (item.get("currency") != currency or not day(item.get("date"))
                               or item["date"] > cutoff):
            continue
        stamp = ref.get("published") or (ref.get("obtained") or "")[:10]
        value = item.get("expense_pct")
        if (not day(stamp) or stamp > cutoff or type(value) not in (int, float) or not 0 <= value <= 100
                or not holdings.https(ref.get("url"))):
            continue
        effective = day(item.get("expense_effective") or ref.get("event_date"))
        if effective and effective > cutoff:
            continue
        options.append((value, dict(ref, effective=effective, scoreable=bool(
            effective and day(ref.get("published")) and ref.get("official") is True and item is profile
            and not ref.get("supplemental") and holdings.issuer_matches(asset, ref)))))
    return max(options, key=lambda pair: (pair[1]["effective"] or "", pair[1]["scoreable"]),
               default=(None, {}))


def analyse(asset, data, rows, tech, cutoff):
    fund, inputs = data.get("fund", {}), data.get("inputs", {})
    profile, flow = fund.get("profile", {}), fund.get("flow", {})
    scores, metrics = {}, []
    def add(name, value, unit, period, method):
        metrics.append(dict(name=name, value=value, unit=unit, period=period, method=method))
    def score(key, value, reason):
        scores[key] = dict(score=max(0, min(100, value)), rationale=reason)
    audit = holdings.check(asset, fund, cutoff)
    date_h, weights, full = audit["date"], audit["weights"], audit["complete"]
    total = audit["usable"]
    add("未識別持股權重", audit["unknown"], "%", cutoff, "100% 減同日可用權重，缺持股時全數未識別")
    if weights:
        add("可識別持股權重", total, "%", date_h, "未涵蓋部位不補值")
        top = sorted(weights.values(), reverse=True)
        add("最大已揭露部位", top[0], "%", date_h, "來源同日且代號不重複")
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
    fee, fee_ref = fee_info(fund, inputs, cutoff, asset["currency"], asset)
    if fee is not None:
        add("年度總費用率", fee, "%", fee_ref.get("effective") or fee_ref.get("published") or (fee_ref.get("obtained") or "")[:10],
            "官方已公布總費用率" if fee_ref["scoreable"] else "待核實或生效日不明，僅供描述")
        if fee_ref["scoreable"]:
            score("costs", 100-100*fee, f"100－100 × 總費用率 {fee:g}%")
    if profile.get("rules") and fund.get("index") and day(profile_day) and profile_day <= cutoff:
        score("rules", 100, "已揭露指數名稱及定期調整規則，只衡量揭露完整度")
    track, reason = benchmark_check(fund, data.get("etf_tracking", inputs), cutoff, asset["currency"], asset["market"])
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
                holdings_date=date_h, holdingsAudit=audit, tracking=track, tracking_reason=reason, fund_profile=profile, index=fund.get("index"))


def rating(model, mood, horizon=12):
    values = dict(model.get("scores", {}))
    w = mood["windows"]["30"]
    if w["count"] >= 5 and w["index"] is not None:
        values["sentiment"] = dict(score=50+w["index"]/2, rationale="50＋30 日情緒指數／2")
    weights = scoring.preset(WEIGHTS, horizon, ("quality", "tracking"), ("liquidity", "risk"))
    return scoring.finish(values, weights, LABELS, horizon,
                          f"{horizon} 個月研究。ETF 採九維基金權重，依持股、追蹤與費用等資料評估。")
