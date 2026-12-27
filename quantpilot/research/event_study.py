"""Event-time diagnostics on one exchange. OLS fits precede the entire plotted window."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from math import comb, prod
from statistics import correlation, fmean, median, pstdev

from ..quant import catalog
from . import sessions
from .quality import day, positive

WINDOWS = (5,20,60,120,250)


def series(rows, region, end):
    quotes, rejected = {}, set()
    for r in rows or []:
        d=day(r.get("date"))
        if not d or d>end or not sessions.verified(d,region):
            continue
        v=r.get("adjusted")
        if not positive(v) or r.get("unadjusted") or (d in quotes and quotes[d]!=v):
            rejected.add(d)
        else:
            quotes[d]=v
    for d in rejected:
        quotes.pop(d,None)
    dates=sorted(quotes)
    return {b:100*(quotes[b]/quotes[a]-1) for a,b in zip(dates,dates[1:])
            if sessions.next_session(a,region)==b and abs(quotes[b]/quotes[a]-1)<=.5}


def fit(sample, factors):
    if len(sample)<60:
        return None
    y,x,z=zip(*sample)
    a,b,c=map(fmean,(y,x,z))
    def cov(v,w,m,n):
        return fmean((i-m)*(j-n) for i,j in zip(v,w))
    xx,xy=cov(x,x,b,b),cov(x,y,b,a)
    if xx<1e-12:
        return None
    if factors==1:
        return (a-xy/xx*b,xy/xx,0.)
    zz,xz,zy=cov(z,z,c,c),cov(x,z,b,c),cov(z,y,c,a)
    det=xx*zz-xz*xz
    if det<=max(1e-12,xx*zz*1e-8):
        return None
    beta=(xy*zz-zy*xz)/det
    gamma=(zy*xx-xy*xz)/det
    return (a-beta*b-gamma*c,beta,gamma)


def change(seq):
    return 100*(prod(1+x/100 for x in seq)-1)


def drawdown(seq):
    peak=level=1.
    worst=0.
    for x in seq:
        level*=1+x/100
        peak=max(peak,level)
        worst=min(worst,level/peak-1)
    return 100*worst


def window(dates, i, width, stock, market, sector, region, factors):
    left,right=i-width,i+width
    if left<0 or right>=len(dates):
        return "前後行情不足"
    days=dates[left:right+1]
    if any(d not in stock for d in days) or any(sessions.next_session(a,region)!=b for a,b in zip(days,days[1:])):
        return "交易日缺口或異常報酬"
    prior=dates[max(0,left-120):left]
    def paired(d):
        return d in stock and d in market and (factors==1 or d in sector)
    fit_days=[d for d in prior if paired(d)]
    params=fit([(stock[d],market[d],sector.get(d,0)) for d in fit_days],factors)
    gap=None
    if not all(map(paired,days)):
        gap="控制序列缺價"
    elif not params:
        gap="估計樣本未滿 60 筆或控制序列無法識別"
    raw=[stock[d] for d in days]
    post=raw[width+1:]
    before=change(raw[:width])
    after=change(post)
    row=dict(start=days[0],end=days[-1],before=before,day=raw[width],after=after,
             volatility=pstdev(post),drawdown=drawdown(post),
             reversal=abs(before)>=10 and before*after<0,controlGap=gap,
             estimation=[fit_days[0],fit_days[-1],len(fit_days)] if fit_days else None,
             coefficients=params,car=None,windowCAR=None,path=None)
    if not gap:
        a,b,c=params
        ar=[stock[d]-a-b*market[d]-c*sector.get(d,0) for d in days]
        # Chart, inspector and exports consume this path without re-accumulating a slice.
        path = []
        cumulative = post_event = 0.
        for offset, (stamp, value) in enumerate(zip(days, ar), -width):
            cumulative += value
            if offset > 0:
                post_event += value
            path.append([stamp, value, cumulative, offset, post_event if offset > 0 else None])
        row.update(preCAR=sum(ar[:width]),ar0=ar[width],car=post_event,daily=ar,
                   windowCAR=cumulative,path=path)
    return row


def lead_lag(rows):
    # Never pool unlike indicator types or units. Only non-overlapping windows enter.
    samples = defaultdict(list)
    for r in rows:
        if r.get("signal") is not None:
            samples[r["measure"]].append(r)
    output=[]
    for measure,items in sorted(samples.items()):
        x=[r["signal"] for r in items]
        def corr(k):
            y=[r[k] for r in items]
            if len(x)>=10 and min(x)<max(x) and min(y)<max(y):
                return correlation(x,y)
        output.append(dict(measure=measure,n=len(items),before=corr("before"),
                           day=corr("day"),after=corr("after")))
    return output


def summary(rows, family):
    matched=[r for r in rows if r["car"] is not None]
    def avg(k):
        return fmean(r[k] for r in rows) if rows else None
    sample=[r["car"] for r in matched if abs(r["car"])>1e-10]
    n=len(sample)
    positive_count=sum(x>0 for x in sample)
    p=None
    if n>=10:
        tail=sum(comb(n,i) for i in range(min(positive_count,n-positive_count)+1))
        p=min(1.,family*2*tail/2**n)
    return dict(n=len(rows),controlled=len(matched),before=avg("before"),day=avg("day"),after=avg("after"),
                median=median(r["after"] for r in rows) if rows else None,
                up=100*fmean(r["after"]>0 for r in rows) if rows else None,
                volatility=avg("volatility"),worst=min((r["drawdown"] for r in rows),default=None),
                reversal=sum(r["reversal"] for r in rows),car=fmean(r["car"] for r in matched) if matched else None,
                p=p,tests=n,testLimit=("非零事件後 CAR 不滿 10 筆，未檢定" if n<10 else
                                        f"雙尾符號檢定，Bonferroni 校正 {family} 項，事件未必獨立"))


def study(data,region,dates,events,sector_rows,filings,family):
    end=dates[-1]
    stock=series(data["prices"],region,end)
    market=series(data.get("benchmark",[]),region,end)
    sector=series(sector_rows or [],region,end)
    factors=2 if sector_rows is not None else 1
    pos={d:i for i,d in enumerate(dates)}
    output=[]
    events=sorted(events,key=lambda r:r["session"])
    release_dates=sorted(set(filings))
    for width in WINDOWS:
        skipped=Counter()
        rows=[]
        last=-1
        grouped=defaultdict(list)
        for event in events:
            i=pos.get(event["session"])
            if i is None:
                skipped["事件日無行情"]+=1
                continue
            result=window(dates,i,width,stock,market,sector,region,factors)
            if isinstance(result,str):
                skipped[result]+=1
                continue
            overlap=i-width<=last
            related=release_dates[bisect_left(release_dates,result["start"]):bisect_right(release_dates,result["end"])]
            identity = catalog.digest([event["session"], event["group"], event.get("title"), event.get("sources")])
            row=dict(result,**event,eventId=identity[:20],overlap=overlap,filings=related)
            rows.append(row)
            if overlap:
                skipped["與先前納入事件重疊"]+=1
                continue
            last=i+width
            grouped[event["group"]].append(row)
        accepted=[r for r in rows if not r["overlap"]]
        output.append(dict(width=width,summary=summary(accepted,family),lag=lead_lag(accepted),
                           groups={k:summary(v,family) for k,v in grouped.items()},
                           skipped=dict(skipped),rows=rows))
    return output
