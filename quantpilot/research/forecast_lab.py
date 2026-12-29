"""Forecast lab reads candidate groups separately, without promoting a scenario weight."""
from . import decision, forecast


def periods(report, groups, blocks, price):
    by_month = {m:[] for m in (1,3,6,12,36)}
    if not blocks:
        for g in groups:
            months = g.get("months")
            if months not in by_month:
                continue
            sim, walk = g.get("simulation"), g.get("walk")
            kind = ("重抽樣" if sim else "統計預測" if walk or g.get("basis")=="adjusted" else
                    "AI 假設" if "AI" in g.get("method","") else "估值情境")
            candidate = dict(g, bands=[dict(b) for b in g.get("bands", [])])
            # Legacy snapshots only retain returns. Convert them at their own close for the preview.
            if price and kind in ("重抽樣","統計預測"):
                for band in candidate["bands"]:
                    for bound in ("low","high"):
                        value = band.get(bound+"_return")
                        if decision.number(value):
                            band.setdefault(bound+"_price",price*(1+value/100))
                    if band.get("case") in forecast.CASES:
                        forecast.describe(candidate,band)
            term = next(r for r in decision.scenario_terms(dict(report, scenarios=[candidate])) if r["months"]==months)
            test = (walk or {}).get("testStats") or {}
            check = (walk or {}).get("calibration") or {}
            n = check.get("test",0)
            term.update(kind=kind, samples=g.get("samples"), test=n, paths=(sim or {}).get("n"),
                        sessions=(sim or {}).get("sessions"), seed=(sim or {}).get("seed"),
                        mae=test.get("mae_pct") if n else None, rmse=test.get("rmse_pct") if n else None,
                        calibration=check.get("reason"), calibrated=bool(check.get("passed") and n>=40))
            by_month[months].append(term)
    result = []
    for m, rows in by_month.items():
        gaps = list(blocks)
        for kind in ("估值情境", "統計預測", "重抽樣"):
            if not any(r["kind"]==kind and all(not c["reason"] for c in r["cases"]) for r in rows):
                gaps.append(kind+"缺少適用資料")
        result.append(dict(months=m, methods=rows, gaps=gaps))
    return result
