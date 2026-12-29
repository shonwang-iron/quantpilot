"""Single-instrument long-only, next-open, historical research ledger."""
from collections import defaultdict
from decimal import Decimal, localcontext

from ...domain import price_basis, sessions, reconcile
from .rules import ZERO, Rule, clock, day, events, integer, monthly_dates, number, series


def plain(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def order_book(orders, dates, region, calendar=sessions):
    signals = defaultdict(list)
    for i, row in enumerate(orders, 1):
        stamp, side = row["signal"], row["side"]
        if stamp not in dates or side not in ("buy", "sell") or not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ValueError("請填入有效收盤訊號日、方向及理由")
        qty = integer(row["qty"], 1, 10**12)
        signals[stamp].append(dict(id=i, signal=stamp, decision=clock(stamp, region, True, calendar), side=side,
                                   qty=qty, remaining=qty, reason=row["reason"],
                                   life=integer(row.get("ttl", 1), 1, 10000)))
    return signals


class Account:
    def __init__(self, market, calendar=sessions):
        self.calendar = calendar
        self.market = market
        self.settled = self.basis = self.realized = self.contributed = ZERO
        self.fees = self.tax = self.slip = self.income = ZERO
        self.qty, self.opened = 0, None
        self.purchased = self.paid = self.today_paid = ZERO
        self.unsettled, self.flows, self.orders, self.daily, self.fills = [], [], [], [], []

    @property
    def cash(self):
        return self.settled + sum(min(ZERO, r["amount"]) for r in self.unsettled)

    def cashflow(self, kind, amount, due, **extra):
        entry = dict(date=self.stamp, kind=kind, amount=amount, due=due, **extra)
        if due and due <= self.stamp:
            self.settled += amount
            entry["paid"] = self.stamp
        else:
            self.unsettled.append(entry)
        self.flows.append(entry)

    def begin(self, stamp, rule, actions, pending):
        self.stamp, self.rule = stamp, rule
        self.today_paid = ZERO
        for entry in self.unsettled[:]:
            if entry["due"] and entry["due"] <= stamp:
                self.settled += entry["amount"]
                entry["paid"] = stamp
                self.unsettled.remove(entry)
                if entry["kind"] == "dividend":
                    self.today_paid += entry["amount"]
        ratio = actions.get((stamp, "splits"))
        if ratio:
            def scale(qty):
                new = qty*ratio
                if new.denominator != 1:
                    raise ValueError("拆併股產生不足一股的餘額，缺少現金補償規則")
                return int(new)
            before = self.qty
            self.qty = scale(self.qty)
            for order in pending:
                order["remaining"] = scale(order["remaining"])
            self.cashflow("split", ZERO, stamp, before=before, after=self.qty, ratio=str(ratio))
        dividend = actions.get((stamp, "dividends"))
        if dividend and self.qty:
            amount, due = dividend
            total = rule.money(self.qty*amount)
            self.income += total
            self.cashflow("dividend", total, due, qty=self.qty, perShare=amount)
            if due and due<=stamp:
                self.today_paid += total
        self.paid += self.today_paid

    def capacity(self, order, bar, volume):
        rule, side, wanted = self.rule, order["side"], order["remaining"]
        if bar.get("halted"):
            return 0, "停牌"
        if bar.get("limit_up" if side == "buy" else "limit_down"):
            return 0, "開盤封住漲跌停"
        if not bar.get("open"):
            return 0, "缺開盤價"
        if volume is None:
            return 0, "缺前期成交量"
        if wanted < rule.lot:
            return 0, "不足交易單位"
        qty, reason = wanted, ""
        if wanted > volume:
            qty, reason = volume, "前期量參與上限"
        if side == "sell" and qty > self.qty:
            qty, reason = self.qty, "持股不足"
        qty -= qty % rule.lot
        if qty and side == "buy":
            lo, hi = 0, qty//rule.lot
            while lo < hi:
                mid = (lo+hi+1)//2
                cost = -rule.quote(side, number(bar["open"], True), mid*rule.lot)["net"]
                if cost <= min(self.cash, order.get("budget", self.cash)):
                    lo = mid
                else:
                    hi = mid-1
            if lo*rule.lot < qty:
                qty, reason = lo*rule.lot, "配置或現金不足" if "budget" in order else "可用現金不足"
        if qty and not reason and qty < wanted:
            reason = "交易單位限制"
        return qty, reason or ("" if qty else "不足交易單位")

    def match(self, order, bar, volume, previous):
        side, stamp, rule = order["side"], self.stamp, self.rule
        qty, reason = self.capacity(order, bar, volume)
        time = (dict(local=stamp+" 盤中，時刻未知",utc=None) if order.get("intraday")
                else clock(stamp, self.market, False, self.calendar))
        available = self.cash
        if qty:
            price = number(bar["open"], True)
            fill = rule.quote(side, price, qty)
            if not fill["gross"] or (side == "sell" and fill["net"] < 0):
                qty, reason = 0, "成交金額或扣費後賣款不足"
        if qty:
            due = stamp
            for _ in range(rule.lag):
                due = self.calendar.next_session(due, self.market) if due else None
            pnl = ZERO
            if side == "buy":
                if not self.qty:
                    self.opened = stamp
                self.qty += qty
                self.basis -= fill["net"]
                self.purchased -= fill["net"]
            else:
                cost = self.basis if qty == self.qty else rule.money(self.basis*qty/self.qty)
                self.basis -= cost
                self.qty -= qty
                pnl = fill["net"]-cost
                self.realized += pnl
            self.fees += fill["fee"]
            self.tax += fill["tax"]
            self.slip += fill["slippage"]
            self.cashflow(side, fill["net"], due, order=order["id"])
            self.fills.append(dict(order=order["id"], time=time, date=stamp, effective=rule.start, side=side,
                                   qty=qty, open=order.get("sessionOpen",price), due=due, realized=pnl, opened=self.opened,
                                   holdingDays=(day(stamp)-day(self.opened)).days if side=="sell" else None,
                                   position=self.qty, cashBefore=available, cashAfter=self.cash, **fill))
            if not self.qty:
                self.opened = None
            order["remaining"] -= qty
        order["life"] -= 1
        retry = bool(order["remaining"] and order["life"])
        status = "成交" if not order["remaining"] else "部分成交" if qty else "延後" if retry else "拒單"
        self.orders.append(dict(**order, date=stamp, time=time, filled=qty, status=status, constraint=reason,
                                volumeDate=previous, capacity=volume, retry=retry))
        return qty, retry

    def protect(self, bar, settings, capacity, previous, orders):
        loss = number(settings.get("stop",0))/100
        gain = number(settings.get("take",0))/100
        if not (loss or gain) or not self.qty or bar.get("halted"):
            return
        op, hi, lo = (number(bar.get(k), True) for k in ("open","high","low"))
        if not lo<=op<=hi or not lo<=number(bar["close"],True)<=hi:
            raise ValueError("停利停損需完整且一致的開高低收")
        basis = self.basis/self.qty
        lower, upper = basis*(1-loss), basis*(1+gain)
        gap = bool((loss and op<=lower) or (gain and op>=upper))
        down, up = bool(loss and lo<=lower), bool(gain and hi>=upper)
        if not (down or up):
            return
        both = down and up and not gap
        stop = (op<=lower and loss) if gap else down and not (both and settings.get("takeFirst"))
        trigger = op if gap else lower if stop else upper
        note = ("跳空" if gap else "同日雙觸" if both else "盤中")+("停損" if stop else "停利")
        item = dict(signal=self.stamp, side="sell", qty=self.qty, reason=note, protective=True,
                    trigger=trigger, sessionOpen=op, ambiguous=both, intraday=not gap)
        orders.append(item)
        order = dict(item, id=len(orders), remaining=self.qty, life=1,
                     decision=clock(self.stamp, self.market, False, self.calendar))
        self.match(order, dict(bar,open=trigger), capacity, previous)

    def close(self, bar, prev, deposit):
        market_value = self.rule.money(self.qty * number(bar["close"], True)) if self.qty else ZERO
        receivable = sum((max(ZERO, r["amount"]) for r in self.unsettled), ZERO)
        unpaid = sum((r["amount"] for r in self.unsettled if r["kind"] == "dividend"), ZERO)
        if self.income - self.paid != unpaid:
            raise ArithmeticError("股息應收與實付不符")
        equity = self.cash+receivable+market_value
        unrealized = market_value-self.basis
        if min(self.cash, self.qty, self.basis) < 0 or equity != self.contributed+self.realized+unrealized+self.income:
            raise ArithmeticError("帳本未平衡")
        prior = prev["equity"] if prev else ZERO
        factor = equity/(prior+deposit) if prior+deposit else Decimal(1)
        nav = (prev["nav"] if prev else Decimal(1))*factor
        self.daily.append(dict(date=self.stamp, mark=bar["close"], deposit=deposit, principal=self.contributed,
                               purchased=self.purchased, dividendPaid=self.today_paid, incomePaid=self.paid,
                               settled=self.settled, payable=self.settled-self.cash, available=self.cash,
                               receivable=receivable, shares=self.qty, basis=self.basis, marketValue=market_value,
                               realized=self.realized, unrealized=unrealized, dividends=self.income, equity=equity,
                               pnl=equity-self.contributed, nav=nav, returnPct=(nav-1)*100,
                               fees=self.fees, tax=self.tax, slippage=self.slip, costs=self.fees+self.tax+self.slip))


def simulate(asset, bars, orders, actions, settings, *, decide=None, calendar=sessions, audited=False):
    """Deterministic offline simulation. Never submit trades. No inferred broker terms."""
    with localcontext() as ctx:
        ctx.prec = 60
        try:
            result = _simulate(asset, bars, orders, actions, settings, decide, calendar)
            if not audited:
                # Preserve the V1 wire format and golden digest for existing Python callers.
                for name in ("executionProfile", "reconciliation", "warnings"):
                    del result[name]
            return result
        except (KeyError, AttributeError, TypeError, IndexError) as exc:
            raise ValueError("帳本資料格式或必要設定缺漏 " + str(exc)) from exc


def _simulate(asset, bars, orders, actions, settings, decide, calendar):
    region = asset["market"]
    if (region not in ("TW", "US") or asset["type"] not in ("股票", "ETF")
            or asset["currency"] != {"TW":"TWD","US":"USD"}[region]):
        raise ValueError("僅支援同幣別台美股或 ETF")
    if settings.get("research_only") is not True or settings.get("price_basis") != "raw":
        raise ValueError("請明確確認研究模式及未還原交易價格")
    if type(settings.get("liquidate", False)) is not bool:
        raise ValueError("清算設定需為布林值")
    series(bars, region, calendar)
    precision = Decimal(1).scaleb(-integer(settings["decimals"], 0, 6))
    rules = sorted((Rule(r, asset, precision) for r in settings["rules"]), key=lambda r: r.start)
    dates = [row["date"] for row in bars]
    if (not rules or rules[0].start > dates[0] or len(set(r.start for r in rules)) != len(rules)):
        raise ValueError("需提供自首日起生效且無重複日期的交易規則")
    price_basis.check_execution(bars)
    actions = events(actions, dates, asset["currency"])
    if decide and orders:
        raise ValueError("策略與手動委託不得混用")
    orders = list(orders)
    signals = order_book(orders, set(dates), region, calendar)
    initial, monthly = number(settings["initial"]), number(settings.get("monthly", 0))
    if any(n != n.quantize(precision) for n in (initial, monthly)):
        raise ValueError("入金超出貨幣精度")
    dues = list(monthly_dates(dates[0], dates[-1], integer(settings.get("day", 1), 1, 31))) if monthly else []
    account, pending = Account(region, calendar), []
    last_close = None
    for i, bar in enumerate(bars):
        stamp = bar["date"]
        rule = next(r for r in reversed(rules) if r.start <= stamp)
        account.begin(stamp, rule, actions, pending)
        deposit = initial if not i else ZERO
        if deposit:
            account.cashflow("initial", deposit, stamp)
        while dues and dues[0] <= stamp:
            deposit += monthly
            account.cashflow("monthly", monthly, stamp, scheduled=dues.pop(0))
        account.contributed += deposit
        previous = bars[i-1] if i else {}
        volume = previous.get("volume")
        capacity = None if volume is None else int(number(volume)*rule.participation)
        if settings.get("liquidate") and i == len(bars)-1:
            for order in pending:
                account.orders.append(dict(**order, date=stamp, status="取消", constraint="預定期末清算", filled=0))
            pending = []
            if account.qty:
                pending.append(dict(id=0, signal=previous["date"], decision=clock(previous["date"], region, True, calendar),
                                    side="sell", qty=account.qty, remaining=account.qty, reason="預定期末開盤清算", life=1))
        outstanding = []
        for order in pending:
            qty, retry = account.match(order, bar, capacity, previous.get("date"))
            if capacity is not None:
                capacity -= qty
            if retry:
                outstanding.append(order)
        before_protection = len(orders)
        account.protect(bar, settings, capacity, previous.get("date"), orders)
        if bar.get("close") is None and account.qty and last_close is None:
            raise ValueError("缺少停牌估值依據")
        if bar.get("close") is not None:
            last_close = number(bar["close"], True)
        elif (stamp, "splits") in actions and last_close:
            ratio = actions[stamp, "splits"]
            last_close = last_close*ratio.denominator/ratio.numerator
        account.close(dict(bar, close=last_close), account.daily[-1] if account.daily else None, deposit)
        if decide:
            state = account.daily[-1]
            if len(orders) > before_protection:
                state = dict(state, protective=orders[-1]["reason"])
            decision = decide(i, state)
            if decision:
                order = order_book([decision], {stamp}, region, calendar)[stamp][0]
                orders.append(decision)
                order["id"] = len(orders)
                if "budget" in decision:
                    order["budget"] = number(decision["budget"], True)
                outstanding.append(order)
        pending = outstanding+signals.get(stamp, [])
    for order in pending:
        account.orders.append(dict(**order, date=dates[-1], status="到期", constraint="期末無後續開盤", filled=0))
    audit = reconcile.reconcile(account, rules)
    warnings = sorted({o["constraint"] for o in account.orders if o.get("constraint")})
    if account.unsettled:
        warnings.append("期末仍有待交割或未收款項")
    return plain(dict(executionProfile=reconcile.PROFILE, reconciliation=audit, warnings=warnings,
                      asset=asset, settings=settings, calendar=calendar.VERSION, cashflows=account.flows,
                      signals=orders, orders=account.orders, fills=account.fills, equity=account.daily,
                      summary=account.daily[-1], unsettled=account.unsettled))
