"""Close-only decisions. The shared ledger owns fills and external cash flows."""
from decimal import Decimal
from .technical import Indicator, lookback
from . import hybrid, factors
from ...research.signals import LABELS as EXTERNAL
from collections import deque

from ..execution.rules import ZERO, number


LABELS = {factors.NAME:factors.LABEL, **EXTERNAL, **hybrid.LABELS, "hold": "買進持有", "dca": "定期定額", "ma": "均線交叉", "drip": "定期定額與股息再投入",
          "rsi": "RSI 超買超賣", "macd": "MACD 趨勢", "bands": "布林通道", "momentum": "動能"}


class Strategy:
    def __init__(self, name, config, history, actions, progress, evidence=None):
        self.evidence = evidence or {}
        self.duration = config.get("duration",20)
        self.entered = None
        self.name = name
        self.fast, self.slow = config["fast"], config["slow"]
        self.weight = number(config["allocation"])/100
        if name in hybrid.LABELS:
            self.weight = min(self.weight, number(config["hybrids"][name]["cap"])/100)
        self.progress = progress
        self.history = deque(maxlen=self.slow)
        self.splits = {d: ratio for (d, kind), ratio in actions.items() if kind == "splits"}
        self.previous = None
        self.indicator = Indicator(name, config)
        self.indicators, self.skipped = [], []
        for row in history:
            self.push(row["date"], number(row["close"], True))
            self.indicator.push(float(row["close"]), self.splits.get(row["date"]))

    def push(self, stamp, price):
        # Only rescale preceding observations once the split is effective.
        if stamp in self.splits:
            r = self.splits[stamp]
            self.history = deque((v*r.denominator/r.numerator for v in self.history), maxlen=self.slow)
        self.history.append(price)
        def mean(length):
            if len(self.history) >= length:
                return sum(list(self.history)[-length:])/length
        return mean(self.fast), mean(self.slow)

    def __call__(self, i, row):
        self.progress(i)
        stamp, price = row["date"], row["mark"]
        fast, slow = self.push(stamp, price)
        self.indicators.append(dict(date=stamp, fast=float(fast) if fast else None, slow=float(slow) if slow else None))
        signal = self.indicator.push(float(price), self.splits.get(stamp))
        self.indicators[-1].update(signal)
        side = "buy"
        target = self.weight
        if self.name == "hold":
            if i:
                return
            reason = "首日收盤配置，後續入金留現金"
        elif self.name == "drip":
            if not row["deposit"] and not row["dividendPaid"]:
                return
            reason = "已入帳股息再投入" if row["dividendPaid"] else "當日入金與未用預算"
        elif self.name == "dca":
            if not row["deposit"]:
                return
            reason = "當日入金與未用本金，股息留現金"
        elif self.name in EXTERNAL or self.name in hybrid.LABELS or self.name==factors.NAME:
            item = self.evidence.get(stamp)
            if item:
                self.indicators[-1].update(item)
            if not row["shares"]:
                self.entered = None
            elif self.entered is None:
                self.entered = i
            mixed = self.name in hybrid.LABELS or self.name==factors.NAME
            if mixed and item:
                target *= number(item["weight"])/100
                self.indicators[-1]["target"] = float(target*100) if item["buy"] else None
            expired = ((mixed or self.name in ("cycle","mood")) and self.entered is not None
                       and i-self.entered+1>=self.duration)
            if expired:
                side,reason = "sell", f"持有期滿 {self.duration} 個交易日"
                if mixed:
                    reason += " · "+item["reason"]
                    self.indicators[-1].update(reason=reason,buy=False,sell=True,target=None)
            elif not item:
                return
            elif item["sell"] and row["shares"]:
                side,reason = "sell",item["reason"]
            elif mixed and row.get("protective"):
                note = "保護委託優先（"+row["protective"]+"），當日不再進場 · "+item["reason"]
                self.indicators[-1].update(reason=note,buy=False,target=None)
                return
            elif item["buy"] and (not row["shares"] or row["deposit"]):
                reason = item["reason"]
                if mixed:
                    reason += f" · 目標配置 {target*100:g}%"
            else:
                return
        elif self.name in ("rsi","macd","bands","momentum"):
            if not signal:
                return
            prior = self.previous
            self.previous = (signal["buy"],signal["sell"])
            reason = LABELS[self.name]+f" · {signal['value']:.4f}"
            if signal["sell"] and row["shares"]:
                side = "sell"
            elif not signal["buy"] or (prior and prior[0] and not row["deposit"]):
                return
        else:
            if slow is None:
                return
            above = fast > slow
            prior, self.previous = self.previous, above
            if above and not prior:
                reason = "短均線上穿長均線" if prior is not None else "期初短均線高於長均線"
            elif not above and prior:
                side, reason = "sell", "短均線回落至長均線或以下"
            elif above and row["deposit"]:
                reason = "多頭期間新增入金"
            else:
                return
        if side == "sell":
            if row["shares"]:
                return dict(signal=stamp, side=side, qty=row["shares"], reason=reason)
            self.skipped.append(dict(date=stamp, reason="目前無持股可賣"))
            return
        # Use only closing information. A gap up cannot consume earmarked income.
        if self.name not in ("hold","drip","dca"):
            budget = min(row["available"], row["equity"]*target-row["marketValue"])
        else:
            income = row["incomePaid"] if self.name=="drip" else ZERO
            budget = min(row["available"], (row["principal"]+income)*self.weight-row["purchased"])
        qty = int(max(ZERO, budget)//price)
        if not qty:
            self.skipped.append(dict(date=stamp, reason="配置餘額不足一股"))
            return
        return dict(signal=stamp, side=side, qty=qty, reason=reason, budget=budget)


def drawdowns(rows):
    peak = Decimal(1)
    worst = ZERO
    for row in rows:
        nav = number(row["nav"])
        peak = max(peak, nav)
        row["drawdown"] = float(100*(nav/peak-1))
        worst = min(worst, row["drawdown"])
    return float(worst)
