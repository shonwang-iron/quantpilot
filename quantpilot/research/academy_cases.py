"""Server-side point-in-time lessons. Only already published exploration bars are eligible."""
import math
import secrets
import time

from . import backtests, quality, sessions
from .releases import RELEASES

VERSION = RELEASES[0]["version"]
# All releases below are fictional, including expectations, dates and revisions.
# name, frequency, unit, previous, expected, first, later vintage, interpretation
MACRO = {
    "cpi": ("CPI 季調月增率", "月", "%", .2, .3, .4, .3,
            "月增率高於預期，可能推高利率預期。若需求同步增強，企業獲利預期也可能上修。季調值可能修訂。"),
    "pmi": ("製造業 PMI", "月", "指數點", 48.8, 50.2, 49.6, 49.8,
            "較前期改善，仍低於 50 且不及預期。訂單回升和庫存積壓對後續生產的含義不同。"),
    "rate": ("政策利率目標區間上限", "決議", "%", 4.5, 4.25, 4.25, None,
             "下調 25 基點符合預期。融資成本可能下降，市場也可能擔心景氣惡化。"),
    "curve": ("公債殖利率差 10 年減 2 年", "日", "基點", -30, -15, -10, None,
              "長率 4.10% 減短率 4.20% 得 −10 基點。倒掛收斂可能來自短率下滑或長率上升，兩者成因不同。"),
    "fx": ("美元兌新台幣", "日", "新台幣／美元", 32, 32.2, 31.8, None,
           "一美元換得較少新台幣。美元營收換算可能承壓，美元計價進口成本也可能下降，還要查避險部位。"),
    "vix": ("VIX", "日", "指數點", 16, 18, 20, None,
            "選擇權隱含的未來約 30 天年化波動預期升高。避險需求與風險重估都可能影響報價，無法據此確定漲跌。"),
}


def release(name):
    title, frequency, unit, previous, expected, first, _, _ = MACRO[name]
    period = "2025-03" if frequency == "月" else "2025-04-10"
    return dict(name=title, frequency=frequency, unit=unit, period=period,
                at="2025-04-10 14:00 UTC", previous=previous, expected=expected, actual=first)


def grade(name, choice):
    if choice not in ("高於", "等於", "低於"):
        raise ValueError("請先選擇相對預期的判斷")
    *_, expected, first, later, why = MACRO[name]
    delta = round(first - expected, 4)
    answer = "高於" if delta > 0 else "低於" if delta < 0 else "等於"
    return dict(correct=choice == answer, answer=answer, difference=delta, why=why,
                revision=dict(at="2026-02-12 14:00 UTC", actual=later) if later is not None else None)


def synthetic():
    stamp, price = "2025-03-03", 100
    bars = []
    for i in range(20):
        start = price + (secrets.randbelow(11) - 5) / 10
        price = round(start + (secrets.randbelow(41) - 20) / 10, 2)
        bars.append(dict(date=stamp, open=round(start, 2), close=price, volume=1000+secrets.randbelow(1100),
                         high=round(max(start, price)+.6, 2), low=round(min(start, price)-.6, 2)))
        stamp = sessions.next_session(stamp, "TW")
    return "合成行情", "TWD", bars


def history(root, run):
    if run == "demo":
        return synthetic()
    report = backtests.saved(root, "teaching", {"run": run})
    rows = report["bars"]
    key = report["config"]["key"]
    if len(rows) < 20 or not quality.day(report["periodEnd"]):
        raise ValueError("需至少 20 根已公開的日 K")
    start = secrets.randbelow(len(rows)-19)
    bars = []
    for row in rows[start:start+20]:
        bar = {k: row.get(k) for k in ("date", "open", "high", "low", "close", "volume")}
        if (not quality.day(bar["date"]) or bar["date"] > report["periodEnd"]
                or (bars and bars[-1]["date"] >= bar["date"])
                or not all(quality.positive(bar[k]) for k in ("open", "high", "low", "close"))
                or not bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["open"], bar["close"]) <= bar["high"]
                or row.get("basis", "raw") != "raw" or row.get("adjusted_only")):
            raise ValueError("該段日 K 資料不足或價格口徑不符，請換一段練習")
        if not (type(bar["volume"]) in (int, float) and math.isfinite(bar["volume"]) and bar["volume"] >= 0):
            bar["volume"] = None
        bars.append(bar)
    return key, "TWD" if key.startswith("TW-") else "USD", bars


def validate_decision(data):
    if data.get("choice") not in ("看多", "看空", "觀望"):
        raise ValueError("請選擇看多、看空或觀望")
    if data["choice"] != "觀望":
        for field in ("reason", "risk", "invalid"):
            value = data.get(field)
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 200:
                raise ValueError("請填寫判斷理由、主要風險和失效條件，各限 200 字，也可以選擇觀望")


def frame(case):
    visible = case["bars"][:case["cursor"]]
    return dict(name=case["name"], currency=case["currency"], bars=visible,
                finished=len(visible) == len(case["bars"]))


class Classroom:
    """Bounded, in-memory, single-use steps under the service operation lock."""
    def __init__(self):
        self.pending = {}

    def put(self, kind, value, seconds=1800):
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        if len(self.pending) >= 96:
            self.pending.pop(next(iter(self.pending)))
        token = secrets.token_urlsafe(24)
        self.pending[token] = (now + seconds, kind, value)
        return token

    def get(self, data, kind, consume=False):
        token = data.get("ticket")
        record = self.pending.get(token) if isinstance(token, str) else None
        if not record or record[0] <= time.monotonic() or record[1] != kind:
            raise ValueError("練習已更新或過期，請重新開始")
        if consume:
            del self.pending[token]
        return record[2]

    def exchange(self, root, data):
        op = data["op"]
        if op == "macro":
            name = data.get("name")
            if not isinstance(name, str) or name not in MACRO:
                raise ValueError("請選擇總經題目")
            return dict(ticket=self.put("macro", name), **release(name))
        if op == "grade":
            name = self.get(data, "macro")
            result = grade(name, data.get("choice"))
            self.get(data, "macro", consume=True)
            return result
        if op == "runs":
            return [dict(run=r["run"], key=r["key"]) for r in backtests.saved(root, "list", {})]
        if op == "start":
            name, currency, bars = history(root, data.get("run"))
            case = dict(name=name, currency=currency, bars=bars, cursor=12, wealth=1.0)
            return dict(ticket=self.put("replay", case), **frame(case))
        if op == "step":
            validate_decision(data)
            case = self.get(data, "replay", consume=True)
            pos = case["cursor"]
            if pos >= len(case["bars"]):
                raise ValueError("本回合已結束，請開始新回合")
            before, after = case["bars"][pos-1:pos+1]
            case["cursor"] += 1
            change = (after["close"]/before["close"] - 1)*100
            baseline = (after["close"]/case["bars"][11]["close"] - 1)*100
            if data["choice"] == "看多":
                case["wealth"] *= after["close"]/before["close"]
            verdict = "觀望未計分" if data["choice"] == "觀望" else (
                "持平" if change == 0 else "方向相符" if (change > 0) == (data["choice"] == "看多") else "方向相反")
            return dict(ticket=self.put("replay", case), **frame(case), verdict=verdict,
                        change=round(change, 4), baseline=round(baseline, 4),
                        strategy=round((case["wealth"] - 1)*100, 4),
                        excess=round((case["wealth"] - 1)*100 - baseline, 4))
        raise ValueError("不支援的學堂操作")
