"""Streaming indicators. Each update consumes one close and no later bars."""
from collections import deque
from statistics import fmean, pstdev


def lookback(name,c):
    return {"ma":c["slow"]-1, "rsi":c.get("rsiDays",14),
            "macd":c["slow"]+c.get("signalDays",9)-2, "bands":c.get("bandDays",20)-1,
            "momentum":c.get("lookback",60)+c.get("skip",5)}.get(name,0)


class EMA:
    def __init__(self, length):
        self.length, self.count, self.total, self.value = length,0,0.,None

    def scale(self, ratio):
        self.total *= ratio
        if self.value is not None:
            self.value *= ratio

    def push(self, x):
        self.count += 1
        if self.count <= self.length:
            self.total += x
            if self.count == self.length:
                self.value = self.total/self.length
        else:
            self.value += (x-self.value)*2/(self.length+1)
        return self.value


class Indicator:
    def __init__(self,name,cfg):
        self.name, self.c = name,cfg
        self.window = deque(maxlen=lookback(name,cfg)+1)
        self.fast, self.slow, self.signal = EMA(cfg["fast"]), EMA(cfg["slow"]), EMA(cfg.get("signalDays",9))
        self.up = self.down = 0.
        self.changes = 0

    def push(self, price, split):
        if split:
            factor = 1/float(split)
            self.window = deque((v*factor for v in self.window),maxlen=self.window.maxlen)
            self.up *= factor
            self.down *= factor
            for ema in (self.fast,self.slow,self.signal):
                ema.scale(factor)
        self.window.append(price)
        c,w = self.c,self.window
        if self.name=="ma" and len(w)==w.maxlen:
            fast, slow = fmean(list(w)[-c["fast"]:]), fmean(w)
            return dict(value=fast, threshold=slow, buy=fast>slow, sell=fast<=slow)
        if self.name=="macd":
            fast, slow = self.fast.push(price), self.slow.push(price)
            if slow is not None:
                diff = fast-slow
                avg = self.signal.push(diff)
                if avg is not None:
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
