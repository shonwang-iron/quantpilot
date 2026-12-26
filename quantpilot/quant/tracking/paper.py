"""Manually advanced single-instrument paper accounts, replayed from immutable local events."""
from decimal import Decimal

from .. import catalog, execution
from ..execution import rules


def settings(config, asset, origin):
    if not isinstance(config, dict):
        raise ValueError("請設定模擬資金與成本")
    def amount(name, upper, positive=False):
        value = rules.number(config.get(name), positive)
        if value > upper or value.as_tuple().exponent < -4:
            raise ValueError("資金或費率超出範圍")
        return str(value)
    initial = amount("initial", 10**12, True)
    if Decimal(initial) != Decimal(initial).quantize(Decimal(".01")):
        raise ValueError("初始本金最多兩位小數")
    fee, minimum = amount("fee", 1000), amount("minimum", 10**6)
    rule = dict(market=asset["market"], product=asset["type"], effective=origin, rounding="half_up",
                lot=rules.integer(config.get("lot"), 1, 10**6), settlement=rules.integer(config.get("lag"), 0, 10),
                participation_pct=amount("participation", 100, True), slippage_bps=amount("slip", 1000),
                buy_bps=fee, sell_bps=fee, buy_minimum=minimum, sell_minimum=minimum,
                buy_tax_bps=0, sell_tax_bps=amount("tax", 1000))
    return dict(initial=initial, rules=[rule], decimals=2, research_only=True, price_basis="raw")


def project(events, calendar):
    """Only resolved orders enter simulate(). Its end-of-backtest expiry is not a paper fill."""
    if not events:
        return None
    start = events[0]
    bars, actions = [start["bar"]], []
    orders, history, pending = [], [], None
    for event in events[1:]:
        if event["op"] == "order":
            pending = event
            history.append(dict(id=event["orderId"], order=event["order"], target=event["target"],
                                created=event["created"], forecast=event.get("forecast"), state="待成交"))
        elif event["op"] == "cancel":
            history[-1].update(state="已撤銷", reason=event["note"])
            pending = None
        elif event["op"] == "advance":
            bars.extend(event["bars"])
            actions.extend(event["actions"])
            if pending:
                if pending["target"] != event["bars"][0]["date"]:
                    raise ValueError("模擬成交日期與預定交易日不符")
                orders.append(pending["order"])
                history[-1].update(index=len(orders), resolved=event["created"])
                pending = None
    result = execution.simulate(start["asset"], bars, orders, actions, start["settings"], calendar=calendar)
    fills = {f["order"]: f for f in result["fills"]}
    matches = {m["id"]: m for m in result["orders"]}
    for entry in history:
        if "index" not in entry:
            continue
        i = entry["index"]
        match = matches[i]
        if match["date"] != entry["target"]:
            raise ValueError("成交結果未對應指定交易日")
        entry.update(state=match["status"] if match["filled"] else "失效", reason=match["constraint"],
                     match=match, fill=fills.get(i))
    return dict(summary=result["summary"], daily=result["equity"], flows=result["cashflows"],
                orders=history, pending=pending, last=bars[-1], settings=start["settings"],
                asset=start["asset"], calendar=calendar.version)


def replay(rows, calendar):
    account = project(rows, calendar)
    if account and rows[-1]["result"] != fingerprint(account):
        raise ValueError("模擬重播結果與原帳本不符，請核對執行版本")
    return account


def fingerprint(account):
    return catalog.digest({k:account[k] for k in ("summary", "orders", "flows", "daily")})
