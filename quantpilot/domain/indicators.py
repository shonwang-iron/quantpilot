"""Versioned streaming MACD. Counts are one-based observations within a segment."""
VERSION = "sma-v2"
LEGACY_CHART = "first-v1"
LEGACY_STRATEGY = "sma-v1"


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


class MACD:
    def __init__(self, fast=12, slow=26, signal=9, *, version=VERSION):
        if version not in (VERSION, LEGACY_CHART, LEGACY_STRATEGY):
            raise ValueError("未知 MACD 版本")
        if not 0 < fast < slow or signal < 1:
            raise ValueError("MACD 週期錯誤")
        self.version = version
        self.fast, self.slow, self.signal = EMA(fast), EMA(slow), EMA(signal)
        self.first = slow + signal - (0 if version == LEGACY_CHART else 1)
        self.count = 0

    def scale(self, ratio):
        for ema in (self.fast, self.slow, self.signal):
            ema.scale(ratio)

    def _push(self, ema, value):
        if self.version != LEGACY_CHART:
            return ema.push(value)
        alpha = 2 / (ema.length + 1)
        ema.value = value if ema.value is None else alpha*value + (1-alpha)*ema.value
        return ema.value

    def push(self, price):
        self.count += 1
        fast, slow = self._push(self.fast, price), self._push(self.slow, price)
        if slow is None:
            return None
        diff = fast - slow
        signal = self._push(self.signal, diff)
        if self.count >= self.first:
            return diff, signal, diff - signal
        return None
