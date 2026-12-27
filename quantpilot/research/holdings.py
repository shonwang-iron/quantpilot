"""One dated issuer disclosure, with separate raw and usable coverage."""
from collections import Counter
from math import isfinite
import re
from urllib.parse import urlsplit

from . import issuers
from .quality import day, positive


def https(value):
    try:
        url = urlsplit(value or "")
        return url.hostname if url.scheme == "https" and not url.username else None
    except (TypeError, ValueError, AttributeError):
        return None


def issuer_matches(asset, ref):
    identity = issuers.identify(asset) if asset else None
    host = https(ref.get("url"))
    return bool(identity and host and (host == identity["domain"] or host.endswith("."+identity["domain"])))


class ReviewedDisclosure(dict):
    """Transient local evidence. Serialized report fields cannot grant this status."""


def check(asset, fund, cutoff):
    ref = fund.get("holdings_evidence") or {}
    stamp = day(ref.get("event_date") or ref.get("published"))
    issuer = issuer_matches(asset, ref)
    verified = issuer and ref.get("official") is True and not ref.get("supplemental")
    raw, codes, rows = 0., set(), []
    duplicate = invalid = False
    items = fund.get("holdings") or []
    region = (asset or {}).get("market")
    for row in items:
        if not isinstance(row, dict):
            invalid = True
            continue
        code, weight = row.get("symbol"), row.get("weight")
        if type(weight) not in (int, float) or not isfinite(weight) or weight < 0:
            invalid = True
            continue
        raw += weight
        code = code.strip().upper() if isinstance(code, str) else ""
        if code and code in codes:
            duplicate = True
        codes.add(code)
        if (not positive(weight) or not re.fullmatch(r"[0-9]{4,6}[A-Z]?" if region == "TW" else
                                                     r"[A-Z][A-Z0-9.-]{0,14}", code)
                or re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", code)  # ISIN requires a ticker mapping.
                or code in {"USD", "TWD", "CASH", "OTHER", "UNKNOWN", "N.A.", (asset or {}).get("symbol")}
                or row.get("market", region) != region):
            continue
        rows.append(dict(row, symbol=code))
    issues = []
    if not items:
        issues.append("缺少持股")
    if invalid:
        issues.append("持股權重無效")
    if duplicate:
        issues.append("持股代號重複")
    if raw > 100.000001:
        issues.append("持股合計超過 100%")
    reviewed = issuer and isinstance(ref, ReviewedDisclosure)
    if not (verified or reviewed):
        issues.append("補充持股尚待官方核實" if issuer else "請核對基金發行商及持股來源")
    if (not stamp or stamp != cutoff or not day(ref.get("published")) or ref["published"] > cutoff
            or (reviewed and ref["available"] > cutoff)):
        issues.append("需取得與組合基準日相同且當時已發布的持股")
    if not rows:
        issues.append("缺少可辨識持股")
    identified = sum(r["weight"] for r in rows)
    weights = {} if issues else {r["symbol"]: r["weight"] for r in rows}
    complete = bool(weights and ref.get("complete") is not False and len(rows) == len(items) and abs(100-identified) <= .000001)
    return dict(date=stamp, cutoff=cutoff, published=ref.get("published"), raw=raw, count=len(items),
                identified=identified, usable=sum(weights.values()), verified=verified, complete=complete,
                unknown=max(0, 100-sum(weights.values())), reviewed=reviewed,
                reason="。".join(issues), weights=weights,
                use="停用" if issues else "完整持股" if complete else "部分揭露，僅計已知曝險")


def view(asset, fund, cutoff):
    from .funds import concentration
    audit = check(asset, fund, cutoff)
    rows = []
    for row in fund.get("holdings", []) if audit["weights"] else []:
        code = str(row.get("symbol") or "").strip().upper()
        if code in audit["weights"]:
            rows.append(dict(row, symbol=code))
    return dict(fund, **concentration(rows), audit=audit)


def components(asset, data, cutoff):
    audit = check(asset, data.get("fund", {}), cutoff)
    if not audit["complete"]:
        return []
    rows = data.get("components", [])
    counts = Counter(r.get("symbol") for r in rows)
    return [dict(r, weight=audit["weights"][r["symbol"]]) for r in rows
            if r.get("date") == cutoff and r.get("symbol") in audit["weights"]
            and counts[r["symbol"]] == 1 and (r.get("issued") or cutoff) <= cutoff]
