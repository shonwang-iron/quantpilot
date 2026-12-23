"""Price-only, walk-forward regressors with explicit maturity and gap boundaries."""
from bisect import bisect_left, bisect_right
from functools import lru_cache
from math import isfinite, sqrt
from statistics import fmean, pstdev

from ...research import evaluation

NAMES = ("單日報酬", "5 日動能", "20 日動能", "20 日波動")
MINIMUM = 100
WINDOW = 252
RIDGE = 10
MIX = (-.10, .30, .40, -.20)


class Panel:
    def __init__(self, rows, region, basis, h, splits=()):
        self.h = h
        self.dates = [r["date"] for r in rows]
        self.level = p = [r[basis] for r in rows]
        self.index = {d:i for i,d in enumerate(self.dates)}
        segments = evaluation.segment_ids(rows,region)
        self.features, self.starts = {}, []
        self.samples, self.ends, self.boundary = [], [], []
        left = 0
        for i,d in enumerate(self.dates):
            if i and (segments[i]!=segments[i-1] or d in splits or abs(p[i]/p[i-1]-1)>.5):
                left = i
            self.boundary.append(left)
            if i-left>=20:
                vol = pstdev(100*(p[j]/p[j-1]-1) for j in range(i-19,i+1))
                self.features[i] = (*(100*(p[i]/p[i-k]-1) for k in (1,5,20)),vol)
            if i-left>=20+h:
                self.starts.append(self.dates[i-h])
                self.ends.append(d)
                self.samples.append((self.features[i-h],100*(p[i]/p[i-h]-1)))

    def train(self, i, training=None, size=WINDOW):
        first, end = training or (self.dates[0],self.dates[i])
        stop = bisect_right(self.ends,min(end,self.dates[i]))
        start = max(bisect_left(self.starts,first),stop-size)
        return tuple(self.samples[start:stop]), self.ends[stop-1] if stop>start else None

    def arima(self, i):
        # ARIMA(1,1,0) with drift, conditional least squares on first differences.
        start = max(self.boundary[i],i-WINDOW)
        if i-start<MINIMUM+1:
            raise ValueError("ARIMA 需至少 102 筆連續行情")
        p = self.level
        delta = [p[j]-p[j-1] for j in range(start+1,i+1)]
        intercept, phi = simple(delta[:-1],delta[1:])
        if abs(phi)>=1:
            raise ValueError("差分自迴歸係數不穩定")
        last, change = delta[-1],0.
        for _ in range(self.h):
            last = intercept + phi*last
            change += last
        return 100*change/p[i], {"差分截距":intercept,"自迴歸係數":phi},len(delta)-1


def simple(x,y):
    a,b = fmean(x),fmean(y)
    ss = sum((v-a)**2 for v in x)
    if ss<1e-12:
        raise ValueError("特徵缺少變異")
    beta = sum((v-a)*(w-b) for v,w in zip(x,y))/ss
    return b-beta*a,beta


def solve(a):
    # Fixed four-column positive-definite Ridge system with intercept centered out.
    for i,line in enumerate(a):
        pivot = line[i]
        if pivot<=1e-12:
            raise ValueError("迴歸系統無法識別")
        a[i] = [x/pivot for x in line]
        for j,row in enumerate(a):
            if j!=i:
                a[j] = [x-row[i]*y for x,y in zip(row,a[i])]
    return tuple(row[-1] for row in a)


@lru_cache(maxsize=512)
def fit(kind, samples):
    if len(samples)<MINIMUM:
        raise ValueError(f"已到期訓練樣本不足 {MINIMUM} 筆")
    x,y = zip(*samples)
    columns = list(zip(*x))
    if kind=="linear":
        a,b = simple(columns[2],y)
        return a, (0.,)*4, (0.,0.,b,0.)
    means = tuple(map(fmean,columns))
    scales = [sqrt(fmean((v-m)**2 for v in col)) for col,m in zip(columns,means)]
    if max(scales)<1e-9:
        raise ValueError("訓練特徵缺少變異")
    z = [[(v-m)/s if s>1e-9 else 0. for v in col] for col,m,s in zip(columns,means,scales)]
    if kind=="multi":
        composite = [sum(v*w for v,w in zip(row,MIX)) for row in zip(*z)]
        offset,b = simple(composite,y)
        weights = [b*w for w in MIX]
    elif kind=="ridge":
        offset = fmean(y)
        rhs = [v-offset for v in y]
        weights = solve([[sum(a*b for a,b in zip(col,other))+(RIDGE if i==j else 0)
                          for j,other in enumerate([*z,rhs])] for i,col in enumerate(z)])
    else:
        raise ValueError("無效迴歸模型")
    return offset,means,tuple(w/s if s>1e-9 else 0. for w,s in zip(weights,scales))


def estimate(kind, samples, features):
    a,means,weights = fit(kind,samples)
    impacts = {k:(v-m)*w for k,v,m,w in zip(NAMES,features,means,weights)}
    impacts["截距"] = a
    return sum(impacts.values()),impacts


def valid(center):
    if not isfinite(center) or center<=-100 or center>1000:
        raise ValueError("估計超出可用範圍，需重新檢驗")
    return center
