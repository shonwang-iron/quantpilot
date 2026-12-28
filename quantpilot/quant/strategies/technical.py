"""Streaming indicators. Each update consumes one close and no later bars."""
from collections import deque
from ...domain.indicators import MACD, VERSION, LEGACY_CHART
from statistics import fmean, pstdev


def lookback(name,c):
    return {"ma":c["slow"]-1, "rsi":c.get("rsiDays",14),
            "macd":c["slow"]+c.get("signalDays",9)-2 + int(c.get("indicatorVersion") == LEGACY_CHART), "bands":c.get("bandDays",20)-1,
            "momentum":c.get("lookback",60)+c.get("skip",5)}.get(name,0)


class Indicator:
    def __init__(self,name,cfg):
        self.name, self.c = name,cfg
        self.window = deque(maxlen=lookback(name,cfg)+1)
        if name == "macd":
            self.macd = MACD(cfg["fast"], cfg["slow"], cfg.get("signalDays", 9),
                             version=cfg.get("indicatorVersion", VERSION))
        self.up = self.down = 0.
        self.changes = 0

    def push(self, price, split):
        if split:
            factor = 1/float(split)
            self.window = deque((v*factor for v in self.window),maxlen=self.window.maxlen)
            self.up *= factor
            self.down *= factor
            if self.name == "macd":
                self.macd.scale(factor)
        self.window.append(price)
        c,w = self.c,self.window
        if self.name=="ma" and len(w)==w.maxlen:
            fast, slow = fmean(list(w)[-c["fast"]:]), fmean(w)
            return dict(value=fast, threshold=slow, buy=fast>slow, sell=fast<=slow)
        if self.name=="macd":
            point = self.macd.push(price)
            if point is not None:
                diff, avg, _ = point
                return dict(value=diff,threshold=avg,buy=diff>avg,sell=diff<=avg)
        if self.name=="rsi" and len(w)>1:
            delta, n = price-w[-2], c.get("rsiDays",14)
            self.changes += 1
            k = min(self.changes,n)
            self.up += (max(delta,0)-self.up)/k
            self.down += (max(-delta,0)-self.down)/k
            if self.changes>=n:
                val = 100*self.up/(self.up+self.down) if self.up+self.down else 50.
                return dict(value=val,buy=val<=c.get("rsiLow",30),sell=val>=c.get("rsiHigh",70))
        if len(w)==w.maxlen and self.name=="bands":
            mid, width = fmean(w), pstdev(w)*c.get("bandWidth",2)
            return dict(value=price,lower=mid-width,upper=mid+width,
                        buy=price<mid-width,sell=price>mid+width)
        if len(w)==w.maxlen and self.name=="momentum":
            v = 100*(w[-1-c.get("skip",5)]/w[0]-1)
            return dict(value=v,buy=v>c.get("threshold",0),sell=v<=c.get("threshold",0))
        return {}
