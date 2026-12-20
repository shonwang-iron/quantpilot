"""Fixed-horizon benchmarks. Return units are percentage points."""
from bisect import insort
from collections import Counter
from math import expm1, log, sqrt
from random import Random
from statistics import fmean, pstdev

from ...research import evaluation, sessions, simulation
from ...research.analysis import HORIZONS

DAYS = (5, 20, 60, 120, 250)
MODELS = {
    "zero": ("隨機漫步", "zero-v1", "預期報酬為零，價格無可預測漂移"),
    "mean": ("歷史平均", "mean-v1", "已完成的同期限報酬平均可延續，易受極端值影響"),
    "median": ("歷史中位數", evaluation.VERSION, "已完成的同期限報酬中位數可延續"),
}


def horizon(unit, length):
    if type(length) is int:
        if unit == "sessions" and length in DAYS:
            return length
        if unit == "months" and length in HORIZONS:
            return HORIZONS[length]
    raise ValueError("請選擇有效的交易日或月期限")


def target(origin, region, days):
    stamp = origin
    for _ in range(days):
        stamp = sessions.next_session(stamp, region)
        if stamp is None:
            break
    return stamp


def metrics(rows):
    """Do not treat an undefined return MAPE or an absent band as a zero."""
    n = len(rows)
    errors = [p["center"]-p["actual"] for p in rows]
    prices = [p["prediction"]-p["realized"] for p in rows]
    bands = [p for p in rows if p.get("low") is not None]
    def direction(x):
        return (x > 0)-(x < 0)
    def avg(values):
        return fmean(values) if values else None
    def rmse(values):
        return sqrt(fmean(x*x for x in values)) if values else None
    return dict(n=n, mae=avg(list(map(abs, errors))), rmse=rmse(errors),
                mape=avg([100*abs(e/p["actual"]) for p,e in zip(rows,errors) if p["actual"]]),
                zeros=sum(p["actual"] == 0 for p in rows),
                priceMAE=avg(list(map(abs, prices))), priceRMSE=rmse(prices),
                priceMAPE=avg([100*abs(e/p["realized"]) for p,e in zip(rows,prices) if p["realized"]]),
                direction=avg([100*(direction(p["center"]) == direction(p["actual"])) for p in rows]),
                bands=len(bands), coverage=avg([100*(p["low"] <= p["actual"] <= p["high"]) for p in bands]),
                width=avg([p["high"]-p["low"] for p in bands]))


def fan(rows, region, basis, h):
    """Draw contiguous log-return blocks, using a shorter last block if needed."""
    tail = simulation.sample(rows, region)
    if len(tail) < simulation.MIN_BARS:
        return dict(reason=f"扇形圖需末段連續 {simulation.MIN_BARS} 日，目前 {len(tail)} 日")
    levels = [log(r[basis]) for r in tail]
    rng = Random(simulation.SEED)
    totals = [0.] * simulation.PATHS
    out = [dict(day=0, values=[0.]*5)]
    step = min(simulation.BLOCK, max(1, h//5))
    blocks = {}
    for day in range(0, h, step):
        width = min(step, h-day)
        if width not in blocks:
            blocks[width] = [b-a for a,b in zip(levels, levels[width:])]
            if not day and pstdev(blocks[width]) < 1e-10:
                return dict(reason="區塊報酬缺少變異，無法建立扇形圖")
        totals = [v+rng.choice(blocks[width]) for v in totals]
        ordered = sorted(totals)
        if ordered[0] < -40 or ordered[-1] > 40:
            return dict(reason="模擬值超出範圍，請核對價格與公司行動")
        out.append(dict(day=day+width, values=[
            100*expm1(simulation.quantile_sorted(ordered,q)) for q in (.05,.25,.5,.75,.95)]))
    return dict(points=out, seed=simulation.SEED, paths=simulation.PATHS, block=step,
                start=tail[0]["date"], end=tail[-1]["date"], version="partial-block-v1")


def analyze(rows, region, basis, h):
    segments = evaluation.segment_ids(rows, region)
    returns = [(b[basis]/a[basis]-1)*100 if segments[i] == segments[i+h] else None
               for i,(a,b) in enumerate(zip(rows,rows[h:]))]
    ordered, points, skips = [], {k: [] for k in MODELS}, Counter()
    q = simulation.quantile_sorted
    def centers():
        result = {"zero": 0.}
        if len(ordered) >= evaluation.MIN_TRAIN:
            result.update(mean=fmean(ordered), median=q(ordered,.5))
        return result

    # On date i the newest usable training outcome starts at i-h.
    first = h + evaluation.MIN_TRAIN - 1
    for i in range(h, len(rows)):
        if returns[i-h] is not None:
            insort(ordered, returns[i-h])
        if i < first or (i-first) % h or i+h >= len(rows):
            continue
        if len(ordered) < evaluation.MIN_TRAIN:
            skips["有效訓練報酬不足"] += 1
            continue
        if returns[i] is None:
            skips["驗證期間缺開市日行情"] += 1
            continue
        price, actual = rows[i]["close"], returns[i]
        for name, center in centers().items():
            points[name].append(dict(origin=rows[i]["date"], maturity=rows[i+h]["date"],
                train=len(ordered), price=price, center=center, actual=actual, error=center-actual,
                prediction=price*(1+center/100), realized=price*(1+actual/100),
                low=q(ordered,.1), high=q(ordered,.9)))
    candidates, price = [], rows[-1]["close"]
    current = centers()
    for name,(label,version,assumption) in MODELS.items():
        replay = points[name]
        center = current.get(name)
        check = evaluation.calibrate(replay, center or 0.)
        status = ("已通過" if check["passed"] else "樣本不足" if check["test"] < evaluation.MIN_TEST
                  else "覆蓋未過")
        # Same non-overlapping grid for all benchmarks. Report the held-out part separately.
        candidates.append(dict(model=name, method=label, version=version, assumption=assumption,
            center=center, prediction=price*(1+center/100) if center is not None else None,
            direction=None if center is None else "上漲" if center>0 else "下跌" if center<0 else "持平",
            calibration=check, status=status, points=replay, stats=metrics(replay),
            testStats=metrics(replay[evaluation.CALIBRATION:])))
    bands = []
    if len(ordered) >= evaluation.MIN_TRAIN:
        for label,a,b in [("悲觀",.1,.35),("基準",.35,.65),("樂觀",.65,.9)]:
            low,high = q(ordered,a), q(ordered,b)
            bands.append(dict(label=label, low=low, high=high,
                              lowPrice=price*(1+low/100), highPrice=price*(1+high/100)))
    return dict(models=candidates, train=len(ordered), skips=dict(skips),
                omitted=len(returns)-len(ordered), bands=bands, minimum=evaluation.MIN_TRAIN,
                fan=fan(rows,region,basis,h))
