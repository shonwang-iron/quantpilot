"""Independent cash and position roll-forward over exact, unsimplified execution values."""
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction

PROFILE = "ledger.next-open.v2"


def reconcile(account, rules):
    by_date, settlements = defaultdict(list), defaultdict(list)
    orders = {(r["id"], r["date"]): r for r in account.orders if r["filled"]}
    fills = {(f["order"], f["date"]): (i, f) for i, f in enumerate(account.fills)}
    if orders.keys() != fills.keys() or len(fills) != len(account.fills):
        raise ArithmeticError("成交與委託不一致")
    for i, flow in enumerate(account.flows):
        by_date[flow["date"]].append((i, flow))
        if flow.get("paid"):
            if not flow["due"] or flow["paid"] < flow["due"]:
                raise ArithmeticError("未到交割日即入帳")
            settlements[flow["paid"]].append(flow)
    cash = payable = receivable = purchases = sales = Decimal(0)
    totals = dict.fromkeys(("fee", "tax", "slippage"), Decimal(0))
    shares, links = 0, []
    for row in account.daily:
        d = row["date"]
        for rec in settlements[d]:
            if rec["date"] == d:
                continue
            cash += rec["amount"]
            if rec["amount"] < 0:
                payable += rec["amount"]
            else:
                receivable -= rec["amount"]
        for index, flow in by_date[d]:
            amount, kind = flow["amount"], flow["kind"]
            if kind == "split":
                if shares != flow["before"] or shares*Fraction(flow["ratio"]) != flow["after"]:
                    raise ArithmeticError("拆股前後股數不平")
                shares = flow["after"]
            if kind in ("buy", "sell"):
                key = flow["order"], d
                idx, fill = fills.pop(key)
                order = orders[key]
                rule = next(r for r in reversed(rules) if r.start <= d)
                price = order.get("trigger", fill["open"])
                quote = rule.quote(kind, price, fill["qty"])
                if (fill["side"] != kind or order["side"] != kind or order["filled"] != fill["qty"]
                        or any(fill[k] != v for k, v in quote.items()) or amount != fill["net"]
                        or fill["due"] != flow["due"] or fill["cashBefore"] != cash-payable):
                    raise ArithmeticError("委託、成交、費稅或交割金額不符")
                for k in totals:
                    totals[k] += fill[k]
                if kind == "buy":
                    shares += fill["qty"]
                    purchases += fill["gross"]
                else:
                    shares -= fill["qty"]
                    sales += fill["gross"]
                links.append(dict(order=key[0], signal=order["signal"], date=d, fill=idx,
                                  flow=index, due=flow["due"], paid=flow.get("paid")))
            if flow.get("paid") == d:
                cash += amount
            elif amount < 0:
                payable -= amount
            else:
                receivable += amount
            if kind in ("buy", "sell") and (fill["cashAfter"] != cash-payable or shares != fill["position"]):
                raise ArithmeticError("成交後可用資金或庫存不符")
        if (min(shares, cash-payable, payable, receivable) < 0 or
                (cash, payable, receivable, shares, cash-payable) !=
                (row["settled"], row["payable"], row["receivable"], row["shares"], row["available"])
                or cash-payable+receivable+row["marketValue"] != row["equity"]
                or sum(totals.values()) != row["costs"]):
            raise ArithmeticError("逐日交割對帳失敗")
    if fills:
        raise ArithmeticError("成交缺少資金流水")
    avg = sum(r["equity"] for r in account.daily)/len(account.daily)
    return dict(days=len(account.daily), links=links, purchases=purchases, sales=sales,
                averageEquity=avg, turnoverPct=(purchases+sales)*100/avg if avg>0 else None, **totals)
