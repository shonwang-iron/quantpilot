"""Reproducible historical block resampling. All summaries use the full simulated population."""
from datetime import date
from math import expm1, isfinite, log, sqrt
from random import Random
from statistics import mean, pstdev

from .analysis import HORIZONS

PATHS = 10000
SEED = 73
BLOCK = 21
VERSION = "block21-v2"
MIN_BARS = 505


def quantile_sorted(values, level):
    index = (len(values)-1)*level
    i = int(index)
    return values[i] + (values[min(i+1, len(values)-1)]-values[i])*(index-i)


def distribution(ordered, bins=28):
    """Losses reported as the negative signed return, including fractional mass at the tail cutoff."""
    n = len(ordered)
    mass = n/20
    k = int(mass)
    cvar = -(sum(ordered[:k])+(mass-k)*ordered[k])/mass
    start, end = ordered[0], ordered[-1]
    width = (end-start)/bins
    counts = [0]*(bins if width else 1)
    for v in ordered:
        counts[min(bins-1, int((v-start)/width)) if width else 0] += 1
    return dict(n=n, minimum=start, maximum=end, counts=counts, var=-quantile_sorted(ordered, .05),
                cvar=cvar, loss=sum(r < 0 for r in ordered)/n,
                percentiles=[quantile_sorted(ordered, q) for q in (.05, .25, .50, .75, .95)])


def sample(prices):
    """Only use a contiguous recent history, without bridging long trading suspensions."""
    rows = prices[-1261:]
    for i in range(len(rows)-1, 0, -1):
        if (date.fromisoformat(rows[i]["date"])-date.fromisoformat(rows[i-1]["date"])).days > 14:
            return rows[i:]
    return rows


def run(prices, paths=PATHS):
    paths = max(PATHS, paths)
    rows = sample(prices)
    if len(rows) < MIN_BARS:
        return []
    levels = [log(r["adjusted"]) for r in rows]
    moves = [b-a for a, b in zip(levels, levels[1:])]
    blocks = [b-a for a, b in zip(levels, levels[BLOCK:])]
    if pstdev(blocks) < 1e-10:
        return []
    rng = Random(SEED)
    values = [0.0]*paths
    traces = [[0.0] for _ in range(min(40, paths))]
    groups = []
    vol = pstdev(moves)*sqrt(252)*100
    for m in range(1, min(36, (len(levels)-1)//BLOCK)+1):
        for i in range(paths):
            values[i] += rng.choice(blocks)
        if any(not isfinite(v) or abs(v) > 40 for v in values):
            return []
        for i, trace in enumerate(traces):
            trace.append(100*expm1(values[i]))
        if m not in HORIZONS:
            continue
        returns = sorted(100*expm1(v) for v in values)
        bounds = [quantile_sorted(returns, q) for q in (.10, .35, .65, .90)]
        bands = [dict(case=k, low_return=lo, high_return=hi, weight=None,
                      assumptions=f"{paths} 條路徑，每月重抽 21 交易日的連續還原報酬")
                 for k, lo, hi in zip(("Bear", "Base", "Bull"), bounds, bounds[1:])]
        detail = dict(seed=SEED, block=BLOCK, start=rows[0]["date"], end=rows[-1]["date"],
                      sessions=len(moves), blocks=len(blocks), volatility=vol, average=mean(returns),
                      price=rows[-1]["close"], paths=[t.copy() for t in traces], **distribution(returns))
        groups.append(dict(months=m, method="區塊重抽蒙地卡羅", version=VERSION, basis="adjusted", bands=bands,
                           center=quantile_sorted(returns, .5), simulation=detail))
    return groups
