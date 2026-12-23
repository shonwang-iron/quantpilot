"""Bounded parameter experiments, using the same account for each independent window."""
from math import comb

from ..quant import catalog, metrics


AXIS = {"factorAI":("factorFloor",5), "qualityTrend":("duration",5), "sectorMood":("duration",5),
        "growth":("growthFloor",5), "value":("cheap",5), "cycle":("duration",5), "mood":("moodFloor",20),
        "hold":("allocation",10), "dca":("allocation",10), "drip":("allocation",10), "ma":("fast",2),
        "rsi":("rsiDays",2), "macd":("signalDays",2), "bands":("bandWidth",.5), "momentum":("lookback",5)}


def candidates(name,cfg):
    key, step = AXIS[name]
    offsets = (0,-1,-2) if key=="allocation" and cfg[key]>90 else (0,-1,1)
    return [{key:round(cfg[key]+k*step, 6)} for k in offsets]


def stress(config):
    scale = config["stress"]
    extra = [("手續費壓力",dict(fee=round(config["fee"]*scale,4),minimum=round(config["minimum"]*scale,4))),
             ("滑價壓力",dict(slip=round(config["slip"]*scale,4)))]
    if config["stop"]:
        extra.append(("停損收窄",dict(stop=config["stop"]*.8)))
    if config["take"]:
        extra.append(("停利收窄",dict(take=config["take"]*.8)))
    if config["stop"] and config["take"]:
        extra.append(("雙觸先停利",dict(takeFirst=True)))
    return extra


def score(result,base,cfg):
    result.update(metrics.compute(result,base,cfg))
    return {entry["key"]:entry["value"] for entry in result["metrics"]}


def compact(r,base,cfg):
    data = score(r,base,cfg)
    bars = r["equity"]
    return dict(total=data["total"], objective=data[cfg["objective"]], drawdown=data["mdd"],
                cost=data["cost"], fills=len(r["fills"]), trades=data["trades"],
                excess=data["total"]-float(base["summary"]["returnPct"]),
                regime="基準上漲" if float(base["summary"]["returnPct"])>0 else "基準持平或下跌",
                ambiguous=sum(bool(s.get("ambiguous")) for s in r["signals"]),
                start=bars[0]["date"],end=bars[-1]["date"],checksum=catalog.digest(r))


def run_trials(con, run, objects, cfg, plan, progress):
    from . import backtests as bt
    names = cfg["strategies"]
    trials, winners, comparisons, bases = [], {}, [], {}
    folds = [*plan["folds"],plan["final"]] if plan else []
    jobs = sum(3*len(names) + (len(names)*(1+len(stress(cfg))) if f["index"] else 0) for f in folds)
    jobs += len(names)*(len(stress(cfg))+(0 if plan else 3))
    def check(_=0):
        progress(45+int(44*len(trials)/max(1,jobs)), f"參數試驗 · {len(trials)} / {jobs}")
    def record(row):
        trials.append(row)
        with con:
            con.execute("INSERT INTO validation_trials VALUES(?,?,?)",(run,len(trials),catalog.encode(row)))
    def attempt(name, phase, fold, start, end, params):
        check()
        item = dict(strategy=name,phase=phase,fold=fold,start=start,end=end,params=params)
        try:
            variant = dict(cfg, **params)
            variant.update(start=start,end=end,strategies=[name])
            bt.parameters(variant)
            train = None
            if fold and phase!="訓練":
                boundary = folds[fold-1]
                train = boundary["trainStart"],boundary["trainEnd"]
            spec = bt.prepare(objects[0],variant,True,train)
            result = bt.evaluate(spec,name,variant,check)
            token = (start,end,variant["fee"],variant["minimum"],variant["slip"],variant["day"])
            if token not in bases:
                spec = bt.prepare(objects[-1],variant,False)
                bases[token]=bt.baseline(spec,variant,check)
            item.update(compact(result,bases[token],variant),status="完成")
            if item["objective"] is None and phase=="訓練":
                item.update(status="無法評分",error="主指標未定義")
        except (ValueError, ArithmeticError, TypeError, KeyError) as exc:
            item.update(status="失敗",error=str(exc))
        record(item)
        return item
    for fold in folds:
        k = fold["index"]
        for name in names:
            rows = [attempt(name,"訓練",k,fold["trainStart"],fold["trainEnd"],p) for p in candidates(name,cfg)]
            valid = [r for r in rows if r["status"]=="完成"]
            if not valid:
                comparisons.append(dict(strategy=name,fold=k,error="無有效訓練候選"))
                continue
            winner = max(valid,key=lambda r:r["objective"])
            if not k:
                winners[name]=winner["params"]
                continue
            test = attempt(name,"驗證",k,fold["start"],fold["end"],winner["params"])
            comparisons.append(dict(strategy=name,fold=k,train=winner,test=test))
            for label, change in stress(cfg):
                attempt(name,label,k,fold["start"],fold["end"],dict(winner["params"],**change))
        with con:
            con.execute("INSERT INTO validation_folds VALUES(?,?,?,?)",(run,k,catalog.encode(fold),
                        catalog.digest([r for r in trials if r["fold"]==k])))
    end = plan["developmentEnd"] if plan else cfg["end"]
    for name in names:
        if not plan:
            for p in candidates(name,cfg):
                attempt(name,"敏感度",None,cfg["start"],end,p)
        for label, params in stress(cfg):
            attempt(name,label,None,cfg["start"],end,params)
    # One-sided sign test on non-overlapping validation folds, with family-wise correction.
    tests = []
    for name in names:
        values = [row["test"]["excess"] for row in comparisons if row["strategy"]==name
                  and row.get("test",{}).get("status")=="完成" and row["test"]["excess"]!=0]
        count, wins = len(values),sum(x>0 for x in values)
        p = sum(comb(count,i) for i in range(wins,count+1))/2**count if count>=2 else None
        tests.append(dict(strategy=name,folds=count,wins=wins,
                          adjusted=min(1,p*3*len(names)) if p is not None else None))
    return dict(plan=plan,trials=trials,winners=winners,comparisons=comparisons,tests=tests,
                objective=cfg["objective"],candidateCount=3*len(names))
