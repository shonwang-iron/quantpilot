"""Explicit research assumptions. Quantities in shares, rates in basis points."""
from calendar import monthrange
from datetime import date, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
from fractions import Fraction

from ...research import sessions

ZERO = Decimal(0)
BPS = Decimal(10000)


def number(value, positive=False):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("請提供有效數值") from None
    if not n.is_finite() or n < 0 or (positive and not n) or n > 10**18:
        raise ValueError("金額、價格、數量或費率超出範圍")
    return n


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"請提供 {low} 到 {high} 的整數")
    return value


def day(value):
    try:
        d = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("日期需為 YYYY-MM-DD") from None
    if d.isoformat() != value:
        raise ValueError("日期需為 YYYY-MM-DD")
    return d


def clock(stamp, region, close, calendar=sessions):
    when = calendar.boundary(stamp, region, close)
    return dict(local=when.isoformat(), utc=when.astimezone(timezone.utc).isoformat())


def series(bars, region, calendar=sessions):
    previous = None
    for row in bars:
        stamp = row["date"]
        if (not calendar.verified(day(stamp).isoformat(), region)
                or previous and not calendar.continuous(previous, row, region)):
            raise ValueError("需採已核對的連續交易日，停牌請明列當日紀錄")
        if row.get("adjusted_only") or row.get("basis", "raw") != "raw":
            raise ValueError("成交與市值只接受未還原價格")
        if not row.get("halted") or row.get("close") is not None:
            number(row.get("close"), True)
        for name in ("halted", "limit_up", "limit_down"):
            if type(row.get(name, False)) is not bool:
                raise ValueError("停牌及漲跌停欄位須為布林值")
        previous = row
    if not bars:
        raise ValueError("缺少交易日線")


def monthly_dates(first, last, target):
    """Keep the originating month even when the deposit rolls into the next month."""
    start, stop = day(first), day(last)
    cursor = start.replace(day=1)
    while cursor <= stop:
        due = cursor.replace(day=min(target, monthrange(cursor.year, cursor.month)[1]))
        if start <= due <= stop:
            yield due.isoformat()
        cursor = cursor.replace(day=28) + timedelta(days=4)
        cursor = cursor.replace(day=1)


def events(actions, dates, currency):
    unique, ids = {}, {}
    for row in actions:
        when = day(row["ex_date"]).isoformat()
        if when < dates[0] or when > dates[-1]:
            continue
        kind = row["kind"]
        if when not in dates or row.get("currency", currency) != currency:
            raise ValueError("公司行動日期或幣別不符")
        if kind == "splits":
            try:
                ratio = Fraction(str(row["ratio"]).replace(":", "/"))
            except (ValueError, ZeroDivisionError):
                raise ValueError("拆股比例無效") from None
            if not 0 < ratio <= 1000000:
                raise ValueError("拆股比例無效")
            term = ratio
        elif kind == "dividends":
            due = row.get("payment_date")
            if due is not None and day(due).isoformat() < when:
                raise ValueError("股息入帳日早於除息日")
            term = (number(row["amount"], True), due)
        else:
            raise ValueError("不支援此公司行動")
        if (when, kind) in unique and unique[when, kind] != term:
            raise ValueError("同日公司行動互相矛盾，請先核對")
        if row.get("id") and ids.setdefault(row["id"], (when, kind)) != (when, kind):
            raise ValueError("公司行動代碼重複")
        unique[when, kind] = term
    return unique


class Rule:
    def __init__(self, row, asset, precision):
        if (row["market"], row["product"]) != (asset["market"], asset["type"]):
            raise ValueError("交易規則與市場或商品不符")
        self.start = day(row["effective"]).isoformat()
        self.lot = integer(row["lot"], 1, 10**9)
        self.lag = integer(row["settlement"], 0, 30)
        self.precision = precision
        self.rounding = {"half_up": ROUND_HALF_UP, "down": ROUND_DOWN}.get(row["rounding"])
        if not self.rounding:
            raise ValueError("需指定 half_up 或 down 捨入模式")
        self.participation = number(row["participation_pct"], True)/100
        if self.participation > 1:
            raise ValueError("參與率不可超過 100%")
        self.slip = number(row["slippage_bps"])/BPS
        self.rates = {}
        for side in ("buy", "sell"):
            fee = number(row[side+"_bps"])/BPS
            tax = number(row[side+"_tax_bps"])/BPS
            if max(self.slip, fee+tax) >= 1:
                raise ValueError("成本或滑價設定過高")
            self.rates[side] = (fee, tax, number(row[side+"_minimum"]))

    def money(self, amount):
        return amount.quantize(self.precision, rounding=self.rounding)

    def quote(self, side, price, qty):
        rate, tax, minimum = self.rates[side]
        unit = price*(1+self.slip if side == "buy" else 1-self.slip)
        gross = self.money(unit*qty)
        fees = self.money(max(gross*rate, minimum))
        taxes = self.money(gross*tax)
        net = (-gross if side == "buy" else gross)-fees-taxes
        return dict(price=unit, gross=gross, fee=fees, tax=taxes, net=net,
                    slippage=abs(gross-self.money(price*qty)))
