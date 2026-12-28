"""Common-origin non-overlapping validation, with explicit coverage and failure logs."""
from collections import Counter
from statistics import fmean
from time import perf_counter

from . import metrics, optional
from .features import Panel, MINIMUM, WINDOW, MIX, RIDGE, estimate, valid
from ...research import evaluation

CORE = {
    "linear": ("線性迴歸","20 日動能與未來報酬維持線性關係"),
    "ridge": ("Ridge","以標準化的 1、5、20 日報酬及 20 日波動擬合，固定 L2 懲罰 10"),
    "multi": ("多因子迴歸","以反轉、動能及低波動的固定組合擬合報酬斜率"),
    "arima": ("ARIMA(1,1,0)","一階差分與前期差分呈穩定線性關係，含漂移，以條件最小平方法估計"),
}
BLOCK, REPEATS, RATIO, FLOOR = 10,3,1.20,.1


def monitor(points, baseline):
    # Non-overlapping trailing blocks prevent one outlier from triggering three alarms.
    windows = []
    n = len(points)
    for end in range(n,BLOCK-1,-BLOCK):
        part = points[end-BLOCK:end]
        error = fmean(abs(r["error"]) for r in part)
        other = fmean(abs(baseline[r["origin"]]["error"]) for r in part)
        windows.append(dict(start=part[0]["origin"],end=part[-1]["maturity"],mae=error,base=other,
                            worse=error>other*RATIO and error-other>=FLOOR))
    alert = len(windows)>=REPEATS and all(r["worse"] for r in windows[:REPEATS])
    return dict(windows=windows[::-1],alert=alert,
                note="持續落後，建議重新驗證" if alert else
                "未滿 30 筆，無法判定" if len(windows)<REPEATS else "未觸發持續惡化")


def rankings(comparison):
    """Rank only post-calibration results on identical non-overlapping origins."""
    n = len(comparison["testOrigins"])
    minimum = comparison["minimum"]
    boards = {}
    for metric, descending in (("mae", False), ("rmse", False), ("direction", True)):
        rows = []
        for candidate in comparison["rows"]:
            stats = candidate["test"]
            score = stats.get(metric)
            reason = ""
            if not candidate["available"]:
                reason = "模型無可用重播"
            elif n < minimum:
                reason = f"共同獨立測試僅 {n} 筆，需 {minimum} 筆"
            elif stats["n"] != n or score is None:
                reason = "共同樣本或指標不完整"
            rows.append(dict(model=candidate["model"], method=candidate["method"],
                             version=candidate["version"], n=stats["n"], rank=None,
                             score=score, reason=reason))
        eligible = [r for r in rows if not r["reason"]]
        eligible.sort(key=lambda r: r["score"], reverse=descending)
        for i, row in enumerate(eligible):
            if len(eligible) < 2:
                row["reason"] = "可比較模型不足兩種"
            elif i and row["score"] == eligible[i-1]["score"]:
                row["rank"] = eligible[i-1]["rank"]
            else:
                row["rank"] = i + 1
        boards[metric] = sorted(rows, key=lambda r: r["rank"] or len(rows) + 1)
    return boards


def compare(models, regimes):
    grid = {m["model"]:{p["origin"]:p for p in m["points"]} for m in models}
    active = [k for k,v in grid.items() if v]
    dates = sorted(set.intersection(*(set(grid[k]) for k in active))) if active else []
    # Each model must also have left its own calibration segment.
    tests = set(dates)
    for k in active:
        tests.difference_update(list(grid[k])[:evaluation.CALIBRATION])
    out = []
    for m in models:
        name = m["model"]
        common = [grid[name][d] for d in dates] if name in active else []
        test = [p for p in common if p["origin"] in tests]
        rolling = monitor(common, grid["median"])
        by_regime = {key:metrics([p for p in common if regimes[p["origin"]]==key])
                     for key in sorted(set(regimes.values()))}
        out.append(dict(model=name,method=m["method"],version=m["version"],stats=metrics(common),
                        test=metrics(test),regimes=by_regime,rolling=rolling,
                        available=len(grid[name]),excluded=len(grid["zero"])-len(grid[name]),
                        share=len(grid[name])/len(grid["zero"]) if grid["zero"] else None))
    return dict(rows=out, origins=dates, testOrigins=sorted(tests),total=len(grid["zero"]),
                minimum=evaluation.MIN_TEST,block=BLOCK,repeats=REPEATS,ratio=RATIO,floor=FLOOR)


def market_regime(panel, i):
    if i not in panel.features:
        return "無法判定"
    change = panel.features[i][2]
    return "上行" if change>5 else "下行" if change< -5 else "盤整"


def expand(result, rows, region, basis, h, extra, splits):
    if extra not in ("none",*optional.SPECS):
        raise ValueError("請選擇支援的選用模型")
    panel = Panel(rows,region,basis,h,splits)
    base = result["models"][0]["points"]
    grid = {panel.index[p["origin"]]:p for p in base}
    now = len(rows)-1
    origins = [*grid,now]

    def regime(i):
        return market_regime(panel, i)

    regimes = {panel.dates[i]:regime(i) for i in origins}
    attempts = []
    runtime = {"models": {}}
    specs = dict(CORE)
    package = None
    for key,(label,library,minimum) in optional.SPECS.items():
        reason = "未選用"
        if key==extra:
            predictions,reason,package = optional.compare(key,panel,origins,runtime)
            if not reason:
                specs[key] = (label,"僅使用歷史價格特徵，固定種子，無自動選參")
        attempts.append(dict(model=key,method=label,library=library,minimum=minimum,reason=reason,
                             package=package if key==extra else None))
    for key,(label,assumption) in specs.items():
        started = perf_counter()
        points,skips = [],Counter()
        current,why = {},None
        for i in origins:
            try:
                if i not in panel.features:
                    raise ValueError("缺少連續 21 日特徵")
                if i!=now and panel.boundary[i+h]>i:
                    raise ValueError("到期區間有拆股、缺口或異常跳動")
                limit = WINDOW if key in CORE else optional.SPECS[key][2]
                samples,until = panel.train(i,size=limit)
                if len(samples)<MINIMUM:
                    raise ValueError("同期限已到期訓練樣本不足 100 筆")
                count = len(samples)
                if key=="arima":
                    center,impact,count = panel.arima(i)
                    until = panel.dates[i]
                elif key in CORE:
                    center,impact = estimate(key,samples,panel.features[i])
                else:
                    answer = predictions.get(i)
                    if not answer:
                        raise ValueError("未達選用模型門檻或超過最近 90 個重播日")
                    if answer.get("error"):
                        raise ValueError(answer["error"])
                    center,impact = answer["center"],{}
                center = valid(center)
                snapshot = dict(center=center,train=count,trainEnd=until,impact=impact,
                                regime=regime(i),prediction=rows[i]["close"]*(1+center/100))
                if i==now:
                    current = snapshot
                else:
                    p = grid[i]
                    points.append(dict(snapshot,origin=p["origin"],maturity=p["maturity"],
                                       actual=p["actual"],error=center-p["actual"],price=p["price"],
                                       realized=p["realized"]))
            except (ArithmeticError,ValueError) as exc:
                if i==now:
                    why = str(exc)
                else:
                    skips[str(exc)] += 1
        center = current.get("center")
        check = evaluation.calibrate(points,center or 0.)
        if center is None:
            check.update(passed=False,intervals=[],reason=why)
        status = ("未執行" if center is None else "已通過" if check["passed"] else
                  "樣本不足" if check["test"]<evaluation.MIN_TEST else "覆蓋未過")
        version = key+"-v1"+("-"+package if key==extra else "")
        result["models"].append(dict(model=key,method=label,version=version,assumption=assumption,
            center=center,prediction=current.get("prediction"),train=current.get("train",0),
            trainEnd=current.get("trainEnd"),impact=current.get("impact",{}),failure=why,skips=dict(skips),
            direction=None if center is None else "上漲" if center>0 else "下跌" if center<0 else "持平",
            calibration=check,status=status,points=points,stats=metrics(points),
            testStats=metrics(points[evaluation.CALIBRATION:])))
        elapsed = perf_counter() - started
        if key == extra:
            elapsed += runtime.get("elapsed", 0)
        runtime["models"][key] = round(elapsed, 6)
    result.update(comparison=compare(result["models"],regimes),regime=regime(now),optional=attempts,runtime=runtime,
                  recipe=dict(version="walk-v1",seed=optional.SEED,extra=extra,minimum=MINIMUM,
                              window=WINDOW,weights=MIX,penalty=RIDGE,timeout=optional.TIMEOUT))
