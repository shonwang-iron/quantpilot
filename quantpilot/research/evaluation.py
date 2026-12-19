"""Forward-only validation of the adjusted-return median. No current fundamentals in replay."""

from collections import Counter, defaultdict
from math import ceil
from statistics import mean

from . import sessions
from .analysis import HORIZONS, quantile, validation
from .quality import day, positive

VERSION = "empirical-v3"
CALIBRATION = 39
MIN_TEST = 40
TOLERANCE = {50: 10, 80: 8, 95: 5}
MIN_TRAIN = 60


def interval(center, radius):
    return [max(-100, center-radius), center+radius]


def calibrate(points, center):
    # Choose order statistics once. Later blocks only evaluate the frozen radii.
    fit = points[:CALIBRATION]
    test = points[CALIBRATION:]
    answer = dict(fit=len(fit), test=len(test), required=MIN_TEST, target=CALIBRATION,
                  fitEnd=fit[-1]["maturity"] if fit else None, testStart=test[0]["origin"] if test else None,
                  testEnd=test[-1]["maturity"] if test else None, checks=[], intervals=[], passed=False)
    if len(fit) < CALIBRATION:
        return dict(answer, reason="校準期樣本不足")
    errors = sorted(abs(p["actual"]-p["center"]) for p in fit)
    radii = []
    for level, tolerance in TOLERANCE.items():
        radius = errors[ceil((len(errors)+1)*level/100)-1]
        radii.append(radius)
        hit = mean(abs(p["actual"]-p["center"]) <= radius for p in test) if test else None
        widths = [b-a for a, b in (interval(p["center"], radius) for p in test)]
        answer["checks"].append(dict(level=level, tolerance=tolerance, coverage=hit,
            width=mean(widths) if widths else None,
            ok=len(test) >= MIN_TEST and abs(hit*100-level) <= tolerance+1e-9))
    if len(test) < MIN_TEST:
        return dict(answer, reason="保留測試期樣本不足")
    if not 0 < radii[0] < radii[1] < radii[2]:
        return dict(answer, reason="殘差分布無法區分三層範圍")
    if not all(c["ok"] for c in answer["checks"]):
        return dict(answer, reason="測試覆蓋率超出預設容許差")
    answer.update(passed=True, reason="三層均通過獨立時段檢驗",
                  intervals=[dict(level=k, bounds=interval(center, r)) for k, r in zip(TOLERANCE, radii)])
    return answer


def progress(groups, blocks=()):
    """Report all horizons even if no empirical model could be fitted."""
    walks = {g["months"]: g["walk"] for g in groups if "walk" in g}
    rows = []
    for months, days in HORIZONS.items():
        walk = walks.get(months, {}) if not blocks else {}
        check = walk.get("calibration") or calibrate([], 0)
        n = check["fit"] + check["test"]
        needed = CALIBRATION + MIN_TEST
        minimum = MIN_TRAIN + days*(needed+1)
        status = ("資料未齊" if blocks else "樣本不足" if n < needed else
                  "已通過" if check["passed"] else "覆蓋未過")
        reason = "、".join(blocks) or (check["reason"] if walk else "無足夠連續行情建立模型")
        exclusions = walk.get("exclusions", {})
        if exclusions:
            reason += "。排除 " + "、".join(f"{k} {v} 筆" for k, v in exclusions.items())
        if minimum > 3660:
            reason += "。十年日線不足，優先參考估值或假設情境"
        rows.append(dict(months=months, days=days, minimum=minimum, valid=n, fit=check["fit"],
                         test=check["test"], missing=max(0, needed-n), status=status, reason=reason,
                         start=check["testStart"], end=check["testEnd"]))
    return rows


def segment_ids(prices, market="TW"):
    """Mark discontinuities once, without changing the historical grid of origins."""
    ids = [0]
    for a, b in zip(prices, prices[1:]):
        ids.append(ids[-1]+int(not sessions.continuous(a, b, market)))
    return ids


def replay(prices, months, returns, center):
    """A forecast at close i uses only labels ending at or before i. Targets do not overlap."""
    horizon = HORIZONS[months]
    points = []
    skips = Counter()
    for i in range(horizon+MIN_TRAIN-1, len(prices)-horizon, horizon):
        sample = [v for v in returns[:i-horizon+1] if v is not None]
        if len(sample) < MIN_TRAIN:
            skips["有效訓練報酬不足"] += 1
            continue
        if returns[i] is None:
            skips["驗證期間缺少開市日行情"] += 1
            continue
        low, pred, high = [100*quantile(sample, q) for q in (.1, .5, .9)]
        origin, end = prices[i], prices[i+horizon]
        actual = 100*returns[i]
        points.append(dict(origin=origin["date"], maturity=end["date"], price=origin["close"],
            center=pred, actual=actual, low=low, high=high, train=len(sample),
            error=pred-actual, prediction=origin["close"]*(1+pred/100),
            realized=origin["close"]*(1+actual/100)))
    if not points and not skips:
        skips["歷史長度不足"] += 1
    return dict(points=points, exclusions=dict(skips), calibration=calibrate(points, center),
                stats=metrics(points), testStats=metrics(points[CALIBRATION:]))


def metrics(rows):
    stats = validation([(p["center"], p["actual"], p["low"], p["high"]) for p in rows])
    stats["flat_rmse_pct"] = mean(p["actual"]**2 for p in rows)**.5 if rows else None
    return stats


def version(group):
    if group.get("version"):
        return group["version"]
    return {"EPS × 歷史 PE 敏感度": "eps-pe-v1", "持股加權情境": "holdings-v1",
            "AI 引用資料下的情境假設": "ai-scenario-v1"}.get(group["method"], "scenario-v1")


def identity(row):
    return (row["method"], row.get("version", "legacy"), row["months"], row["basis"])


def monitor(existing, models, prices, issued, market="TW"):
    """Snapshot and settle each model once. Unversioned historical records remain separate."""
    saved = [dict(r) for r in existing]
    positions = {p["date"]: i for i, p in enumerate(prices)}
    keys = {(r["origin"], *identity(r)) for r in saved}
    for group in models if prices else []:
        row = dict(origin=prices[-1]["date"], method=group["method"], version=version(group),
                   months=group["months"], issued=issued, center=group["center"], price=prices[-1]["close"],
                   basis=group["basis"], low=group["bands"][0]["low_return"], high=group["bands"][-1]["high_return"])
        key = (row["origin"], *identity(row))
        if key not in keys:
            saved.append(row)
            keys.add(key)

    closed = []
    pending = Counter()
    excluded = Counter()
    grouped = defaultdict(list)
    for row in saved:
        i = positions.get(row["origin"])
        h = HORIZONS.get(row["months"])
        if row.get("excluded"):
            excluded[row["excluded"]] += 1
            continue
        if not day(row.get("issued")) or row["issued"] < row["origin"] or row["issued"] > issued:
            reason = "發布日無效或晚於核對日"
        elif h is None or row["basis"] not in ("adjusted", "close") or not positive(row.get("price")):
            reason = "期間、口徑或基價無效"
        elif "actual" in row:
            reason = None if row["issued"] < (row.get("maturity") or "") <= issued else "到期日無效或晚於核對日"
        elif i is None:
            pending["無可核對基期行情"] += 1
            continue
        elif i+1 < len(prices) and prices[i+1]["date"] <= row["issued"]:
            reason = "發佈時已有預測期間內的收盤"
        elif i+h >= len(prices) or prices[i+h]["date"] > issued:
            pending["尚未到期"] += 1
            continue
        elif row["basis"] == "close" and abs(prices[i]["close"]/row["price"]-1) > .005:
            reason = "基期價格遭修訂或分割"
        elif any(not sessions.continuous(a, b, market)
                 for a, b in zip(prices[i:i+h], prices[i+1:i+h+1])):
            reason = "預測期間缺少開市日行情"
        else:
            basis = row["basis"]
            base = row["price"] if basis == "close" else prices[i][basis]
            row.update(actual=100*(prices[i+h][basis]/base-1), maturity=prices[i+h]["date"])
            reason = None
        if reason:
            if "actual" not in row and (not day(row.get("issued")) or row["issued"] <= issued):
                row["excluded"] = reason
            excluded[reason] += 1
            continue
        grouped[identity(row)].append(row)
        closed.append(row)

    stats = []
    for (method, ver, months, basis), group in sorted(grouped.items()):
        points = [dict(origin=r["origin"], issued=r["issued"], maturity=r["maturity"],
                       center=r["center"], actual=r["actual"], error=r["center"]-r["actual"],
                       prediction=r["price"]*(1+r["center"]/100), realized=r["price"]*(1+r["actual"]/100))
                  for r in sorted(group, key=lambda r: r["maturity"])]
        stats.append(dict(method=method, version=ver, months=months, basis=basis,
                          points=points, **metrics(group)))
    closed.sort(key=lambda r: r["maturity"], reverse=True)
    return saved, dict(stats=stats, recent=closed[:25], pending=sum(pending.values()), excluded=sum(excluded.values()),
                       pendingReasons=dict(pending), exclusions=dict(excluded))
