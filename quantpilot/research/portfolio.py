"""Read-only risk diagnostics from aligned, same-market snapshots. No holdings are traded."""
from collections import defaultdict
from math import isfinite, sqrt
import re
from urllib.parse import urlsplit

from . import issuers
from .quality import day, positive
from statistics import correlation, mean, pstdev

from . import sessions
from .simulation import distribution

MIN_OBS = 60
MAX_ASSETS = 6
DISCLOSURES = {
    "市場": "歷史波動與尾損可能低估跳空、停牌或相關性突變。",
    "流動性": "未計成交深度、買賣價差、稅費與每日再平衡成本。",
    "估值": "重抽未模擬估值倍數重定價，請對照情境試算。",
    "財務": "未模擬違約、再融資或盈餘下修，需核對財報與現金流。",
    "集中": "穿透僅涵蓋同日可辨識的第一層持股。未揭露、衍生品與跨市場曝險可能低估集中程度。",
    "利率": "未拆解殖利率曲線與存續期間，升息可能同時影響多個部位。",
    "匯率": "以報價幣別計算，未換算投資人本幣或計入避險。",
    "政策": "關稅、監管、資本管制等新衝擊可能超出歷史樣本。",
}


def check_weights(weights, n):
    if not 1 <= n <= MAX_ASSETS:
        raise ValueError("請選一至六個標的")
    if weights is None:
        return [100/n]*n
    if (len(weights) != n or any(type(w) not in (int, float) or not isfinite(w)
            or not 0 < w <= 100 for w in weights) or abs(sum(weights)-100) > .000001):
        raise ValueError("各項權重須為正數且合計 100%")
    return weights


def paired(rows, field, market="TW"):
    result = {}
    for a, b in zip(rows, rows[1:]):
        if sessions.continuous(a, b, market):
            result[a["date"], b["date"]] = 100*(b[field]/a[field]-1)
    return result


def stress(dates, returns):
    """Worst overlapping observed windows. Never join disjoint stretches."""
    worst = []
    for length in (1, 5, 21, 63):
        record = None
        trials = 0
        for i in range(len(dates)-length+1):
            total = 1.0
            for j in range(i, i+length):
                if j > i and dates[j-1][1] != dates[j][0]:
                    break
                total *= 1+returns[j]/100
            else:
                trials += 1
                value = (total-1)*100
                if record is None or value < record["value"]:
                    record = dict(start=dates[i][0], end=dates[i+length-1][1], value=value)
        worst.append(dict(length=length, trials=trials, worst=record))
    return worst


def disclosed(asset, fund, cutoff):
    """First-level weights in percent. Never rescale partial portfolios."""
    ref = fund.get("holdings_evidence") or {}
    stamp = day(ref.get("event_date") or ref.get("published"))
    identity = issuers.identify(asset)
    try:
        url = urlsplit(ref.get("url") or "")
        host = (url.hostname or "").lower()
    except ValueError:
        host = ""
    if not identity or not host or url.scheme != "https" or not (
            host == identity["domain"] or host.endswith("."+identity["domain"])):
        return {}, "請核對基金發行商及持股來源"
    if not stamp or stamp != cutoff or not day(ref.get("published")) or ref["published"] > cutoff:
        return {}, "需取得與組合基準日相同且當時已發布的持股"
    if not ref.get("official") or ref.get("supplemental"):
        return {}, "補充持股尚待官方核實"
    tw = asset["market"] == "TW"
    holdings = {}
    for row in fund.get("holdings") or []:
        if not isinstance(row, dict):
            continue
        code, weight = row.get("symbol"), row.get("weight")
        if not isinstance(code, str) or not positive(weight):
            continue
        code = code.strip().upper()
        if (not re.fullmatch(r"[0-9]{4,6}[A-Z]?" if tw else r"[A-Z][A-Z0-9.-]{0,14}", code)
                or code in {"USD", "TWD", "CASH", asset["symbol"]}
                or row.get("market", asset["market"]) != asset["market"]):
            continue
        if code in holdings:
            return {}, "持股代號重複，需先核對來源"
        holdings[code] = weight
    if sum(holdings.values()) > 100.000001:
        return {}, "持股合計超過 100%，需核對權重"
    return holdings, "" if holdings else "缺少可辨識持股"


def lookthrough(members, weights):
    cutoff = members[0]["end"]  # Holdings are dated independently of the common return sample.
    parts, sources = defaultdict(dict), []
    for member, weight in zip(members, weights):
        asset, key = member["asset"], member["key"]
        if asset["type"] != "ETF":
            if asset["type"] == "股票":
                parts[key][key] = weight
            else:
                sources.append(dict(key=key, ref={}, coverage=0, reason="標的類型待確認", date=None))
            continue
        fund = member.get("fund") or {}
        positions, reason = disclosed(asset, fund, cutoff)
        ref = fund.get("holdings_evidence") or {}
        sources.append(dict(key=key, ref=ref, coverage=sum(positions.values()), reason=reason,
                            date=ref.get("event_date") or ref.get("published")))
        for symbol, share in positions.items():
            parts[asset["market"]+"-"+symbol][key] = weight*share/100
    rows = [dict(key=k, weight=sum(p.values()), parts=p) for k, p in parts.items()]
    rows.sort(key=lambda r: (-r["weight"], r["key"]))
    covered = sum(r["weight"] for r in rows)
    return dict(date=cutoff, rows=rows, sources=sources, covered=covered, unknown=max(0, 100-covered),
                overlapping=sum(r["weight"] for r in rows if len(r["parts"]) > 1))


def contributions(vectors, combined, weights):
    """Euler allocation of annualized population volatility, in percentage points."""
    sigma = pstdev(combined)
    if sigma < 1e-10:
        return None
    center = mean(combined)
    result = []
    for vector, weight in zip(vectors, weights):
        avg = mean(vector)
        cov = mean((x-avg)*(r-center) for x, r in zip(vector, combined))
        component = weight/100*cov/sigma
        result.append(dict(points=component*sqrt(252), share=100*component/sigma))
    return result


def analyze(members, weights=None):
    weights = check_weights(weights, len(members))
    if len(set(m["key"] for m in members)) != len(members):
        raise ValueError("標的不可重複")
    if len({(m["asset"]["market"], m["asset"]["currency"]) for m in members}) != 1:
        raise ValueError("僅接受同市場及同幣別標的")
    indices = [m["asset"]["type"] == "指數" for m in members]
    if any(indices) and not all(indices):
        raise ValueError("指數只可與其他點位指數比較")
    basis = "close" if all(indices) else "adjusted"
    series = [paired(m["rows"], basis, m["asset"]["market"]) for m in members]
    common = sorted(set.intersection(*(set(s) for s in series)))[-1260:]
    metadata = [dict(key=m["key"], name=m["asset"]["name"], stamp=m["stamp"], weight=w,
                     ref=m["source"], observations=len(s), end=m["end"])
                for m, w, s in zip(members, weights, series)]
    result = dict(members=metadata, basis=basis, n=len(common), start=common[0][0] if common else None,
                  end=common[-1][1] if common else None, required=MIN_OBS)
    if not all(indices):
        result["exposure"] = lookthrough(members, weights)
    if len(common) < MIN_OBS:
        return dict(result, reason="共同起迄日報酬未滿 60 筆，無法估計風險")
    vectors = [[s[pair] for pair in common] for s in series]
    combined = [sum(w*r for w, r in zip(weights, day))/100 for day in zip(*vectors)]
    result["correlations"] = [[correlation(a, b) if min(a) < max(a) and min(b) < max(b) else None
                              for b in vectors] for a in vectors]
    risk = []
    for name, vector in zip([m["key"] for m in members]+["試算組合"], vectors+[combined]):
        risk.append(dict(name=name, annual=mean(vector)*252, volatility=pstdev(vector)*sqrt(252),
                         distribution=distribution(sorted(vector)), stress=stress(common, vector)))
    result.update(risk=risk, contributions=contributions(vectors, combined, weights),
                  breaks=sum(a[1] != b[0] for a, b in zip(common, common[1:])),
                  concentration=sum((w/100)**2 for w in weights))
    return result
