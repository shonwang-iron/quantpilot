"""Chronological train/validation/test boundaries. No quote values in the splitter."""
from datetime import datetime
from math import isfinite

from ...research import sessions
from ..execution.rules import integer

DEFAULTS = dict(mode="explore", folds=3, window=30, train=60, reserve=40, horizon=1, gap=1,
                objective="total", stress=2, stop=0, take=0, riskFree=0, mar=0,
                rsiDays=14, rsiLow=30, rsiHigh=70, signalDays=9, bandDays=20,
                bandWidth=2, lookback=60, skip=5, threshold=0, sensitivity=False,
                factorFloor=20, growthFloor=5, cheap=25, duration=20, moodFloor=20, heatFloor=50)
RANGES = dict(factorFloor=(1,100),growthFloor=(0,100),cheap=(5,45),duration=(1,250),moodFloor=(0,80),heatFloor=(0,200),
              folds=(2,8),window=(5,500),train=(10,2000),reserve=(5,1000),horizon=(1,250),
              gap=(0,100),rsiDays=(2,200),signalDays=(2,100),bandDays=(2,250),lookback=(2,500),skip=(0,250))


def options(cfg):
    c = {**DEFAULTS, **cfg}
    for k, (lo,hi) in RANGES.items():
        integer(c[k],lo,hi)
    if (c["mode"] not in ("explore","split","expanding","rolling")
            or c["objective"] not in ("total","sharpe","calmar") or type(c["sensitivity"]) is not bool):
        raise ValueError("請核對切分模式與預先指定的主指標")
    for k,lo,hi in (("stress",1,5),("stop",0,99),("take",0,1000),("riskFree",-50,100),("mar",-50,100),
                    ("bandWidth",.1,10),("threshold",-99,1000),("rsiLow",0,99),("rsiHigh",1,100)):
        v = c[k]
        if type(v) not in (int,float) or not isfinite(v) or not lo<=v<=hi:
            raise ValueError(f"{k} 需介於 {lo}～{hi}")
    if c["rsiLow"]>=c["rsiHigh"]:
        raise ValueError("RSI 買進門檻須低於賣出門檻")
    if c["mode"]!="explore" and not float(c.get("initial",0)):
        raise ValueError("分折驗證需有初始資金")
    if "factorAI" in c.get("strategies",[]):
        c["horizon"] = max(5,c["horizon"])
    return c


def purge(samples, begin, end, embargo_end):
    """All endpoints inclusive. Embargo is only needed if later rows are allowed."""
    kept, removed = [], dict(overlap=0, embargo=0, unavailable=0)
    for sample in samples:
        at, ready, until = (datetime.fromisoformat(sample[k]) for k in ("decision","available","labelEnd"))
        if any(t.tzinfo is None for t in (at,ready,until)) or until<at:
            raise ValueError("無效的時點或標籤區間")
        if ready>at:
            removed["unavailable"]+=1
        elif at<=end and until>=begin:
            removed["overlap"]+=1
        elif end<at<=embargo_end:
            removed["embargo"]+=1
        else:
            kept.append(sample)
    return kept, removed


def plan(days, region, c):
    if c["mode"]=="explore":
        return None
    folds = 1 if c["mode"]=="split" else c["folds"]
    n, width, gap, horizon = len(days), c["window"], c["gap"], c["horizon"]
    cut = n-c["reserve"]
    first = cut-width*folds
    minimum = c["reserve"]+width*folds+c["train"]+gap+horizon
    if n<minimum:
        raise ValueError(f"驗證樣本不足，需 {minimum} 個交易日，目前 {n} 日。請延長區間或縮短視窗")
    if len(set(days))!=n or sorted(days)!=days:
        raise ValueError("交易日重複或順序錯誤")
    clocks = [sessions.boundary(d,region) for d in days]
    if any(t is None for t in clocks):
        raise ValueError("切分區間含未知或休市日期")
    samples = [dict(index=i, decision=t.isoformat(), available=t.isoformat(),
                    labelEnd=clocks[min(n-1,i+horizon)].isoformat(), censored=i+horizon>=n) for i,t in enumerate(clocks[:cut])]
    def fold(index, start, stop):
        left = start-gap-horizon-c["train"] if c["mode"]=="rolling" else 0
        # Protect the lead gap plus the entire validation window.
        kept, counts = purge(samples[left:start-gap],clocks[start-gap],clocks[stop-1],clocks[stop-1])
        if len(kept)<c["train"] or kept[-1]["labelEnd"][:10]>=days[start]:
            raise ValueError("有效訓練標籤不足或跨界")
        return dict(index=index, trainStart=days[left], trainEnd=days[kept[-1]["index"]],
                    start=days[start], end=days[stop-1], size=len(kept), gap=gap, purged=counts["overlap"],
                    embargo=counts["embargo"], maxAvailable=kept[-1]["available"],
                    maxLabel=kept[-1]["labelEnd"], decision=kept[-1]["decision"])
    return dict(mode=c["mode"], folds=[fold(i+1, first+i*width, first+(i+1)*width) for i in range(folds)],
                final=fold(0,cut,n), developmentEnd=days[cut-1], samples=samples)
