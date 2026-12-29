"""Daily, cash-flow-neutral performance. All returns exposed in percentage points."""
from datetime import date
from math import exp, expm1, isfinite, log, sqrt
from statistics import mean, stdev

YEAR = 252
EPS = 1e-12


def xirr(rows):
    """With deposits only, terminal wealth is monotone in log(1+r)."""
    end = date.fromisoformat(rows[-1]["date"])
    flows = [(float(r["deposit"]), (end-date.fromisoformat(r["date"])).days/365)
             for r in rows if float(r["deposit"]) > 0]
    terminal = float(rows[-1]["equity"])
    if not flows or flows[0][1] <= 0 or terminal <= sum(c for c,t in flows if not t):
        return None
    def value(x):
        return sum(c*exp(min(680,x*t)) for c,t in flows)-terminal
    low, high = -36., 680.
    if value(low)>0 or value(high)<0:
        return None
    for _ in range(100):
        mid = (low+high)/2
        if value(mid)>0:
            high = mid
        else:
            low = mid
    return 100*expm1((low+high)/2)


def returns(rows):
    vals = [float(r["nav"]) for r in rows]
    return [v/p-1 if p else 0. for p,v in zip(vals,vals[1:])]


def completed(result):
    """Treat scaling in/out as one trade until shares return to zero."""
    income = {r["date"]:float(r["amount"]) for r in result["cashflows"] if r["kind"]=="dividend"}
    pnl, trips = 0., []
    for fill in result["fills"]:
        pnl += sum(income.pop(d) for d in list(income) if d <= fill["date"])
        pnl += float(fill["realized"])
        if fill["side"]=="sell" and fill["position"]==0:
            trips.append((round(pnl, 8), fill["holdingDays"]))
            pnl = 0.
    return trips


def periods(rows, daily):
    totals = {}
    for row, ret in zip(rows[1:],daily):
        for key in (row["date"][:7], row["date"][:4]):
            totals[key] = totals.get(key,1)*(1+ret)
    return {k:(v-1)*100 for k,v in totals.items()}


def recovery(rows):
    peak = 1.
    since = rows[0]["date"]
    worst = 0.
    peak_date = recovered = None
    for row in rows:
        nav = float(row["nav"])
        if nav>=peak:
            if worst<0 and not recovered:
                recovered = row["date"]
            peak, since = nav, row["date"]
        elif nav/peak-1 < worst:
            worst, peak_date, recovered = nav/peak-1, since, None
    if not peak_date:
        return 0
    if recovered:
        return (date.fromisoformat(recovered)-date.fromisoformat(peak_date)).days
    return None


def compute(result, base, cfg):
    rows, other = result["equity"], base["equity"]
    if [(r["date"],r["deposit"]) for r in rows] != [(r["date"],r["deposit"]) for r in other]:
        raise ValueError("策略與基準入金或交易日不一致")
    if result["asset"]["currency"] != base["asset"]["currency"]:
        raise ValueError("策略與基準幣別不一致")
    daily, bench = returns(rows), returns(other)
    rf = (1+float(cfg.get("riskFree",0))/100)**(1/YEAR)-1
    mar = (1+float(cfg.get("mar",0))/100)**(1/YEAR)-1
    n = len(daily)
    days = (date.fromisoformat(rows[-1]["date"])-date.fromisoformat(rows[0]["date"])).days
    end = float(rows[-1]["nav"])
    growth = log(end)*365/days if days and end>0 else None
    cagr = 100*expm1(growth) if growth is not None and growth<680 else None
    sigma = stdev(daily) if n>=2 else None
    downside = sqrt(mean(min(0,x-mar)**2 for x in daily)) if n>=2 else 0.
    beta = alpha = None
    if n>=2:
        m, b = mean(daily), mean(bench)
        denom = sum((x-b)**2 for x in bench)
        if denom>EPS:
            beta = sum((x-m)*(y-b) for x,y in zip(daily,bench))/denom
            alpha = 100*YEAR*(m-rf-beta*(b-rf))
    dd, summary = result["maxDrawdown"], result["summary"]
    trades = completed(result)
    wins = [p for p,_ in trades if p>0]
    losses = [-p for p,_ in trades if p<0]
    streak = longest = 0
    for p,_ in trades:
        streak = streak+1 if p<0 else 0
        longest = max(streak,longest)
    count = len(trades)
    usage = [float(r["marketValue"])/float(r["equity"]) for r in rows if float(r["equity"])>0]
    out = []
    def add(key, label, val, unit="", why="樣本不足"):
        if val is not None and not isfinite(val):
            val = None
        out.append(dict(key=key,label=label,value=val,unit=unit,reason=why if val is None else ""))
    add("total","總報酬",float(summary["returnPct"]),"%")
    add("cagr","CAGR",cagr,"%","缺有效年化區間")
    add("xirr","XIRR",xirr(rows),"%","無唯一可計算的年化解")
    add("vol","年化波動",sigma*sqrt(YEAR)*100 if sigma is not None else None,"%")
    add("mdd","最大回撤",dd,"%")
    add("sharpe","Sharpe",(mean(daily)-rf)*sqrt(YEAR)/sigma if sigma and sigma>EPS else None,
        why="波動為零或資料不足")
    add("sortino","Sortino",(mean(daily)-mar)*sqrt(YEAR)/downside if downside>EPS else None,
        why="無下行偏差或資料不足")
    add("calmar","Calmar",cagr/abs(dd) if dd and cagr is not None else None,why="無回撤或無年化值")
    add("win","勝率",100*len(wins)/count if count else None,"%","尚未完整平倉")
    add("payoff","均盈／均虧",mean(wins)/mean(losses) if wins and losses else None,why="需同時有盈利與虧損")
    add("pf","Profit Factor",sum(wins)/sum(losses) if losses else None,why="無已平倉虧損")
    add("alpha","年化 Alpha",alpha,"%","基準無變異或樣本不足")
    add("beta","Beta",beta,why="基準無變異或樣本不足")
    add("trades","完整交易次數",count,"次")
    add("days","平均持有時間",mean(t for _,t in trades) if count else None,"日","尚未完整平倉")
    add("cost","總交易成本",float(summary["costs"]),result["asset"]["currency"])
    audit = result.get("reconciliation")
    if audit:
        add("turnover", "雙邊換手率", float(audit["turnoverPct"]) if audit["turnoverPct"] is not None else None,
            "%", "平均權益非正")
        for key, label in (("fee","手續費"), ("tax","交易稅"), ("slippage","滑價")):
            add(key, label, float(audit[key]), result["asset"]["currency"])
    add("usage","資金使用率",100*mean(usage) if usage else None,"%")
    add("streak","最長連續虧損",longest if count else None,"次","尚未完整平倉")
    add("recovery","最大回撤恢復時間",recovery(rows),"日","截至期末尚未恢復")
    return dict(metrics=out,periods=periods(rows,daily), daily=[v*100 for v in daily])
