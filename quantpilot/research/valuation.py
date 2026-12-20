"""Financial ratios from matching fiscal periods, valuation history and transparent scores."""

from collections import defaultdict
from datetime import date
from statistics import mean, median

from .analysis import quantile
from .quality import day, positive


def years(facts, market, cutoff):
    """Annual rows, or complete additive calendar-year quarters. Keep balance sheets separate."""
    flows, balances, quarters = defaultdict(dict), defaultdict(dict), defaultdict(dict)
    money, per_share = ("元", "元/股") if market == "TW" else ("USD", "USD/shares")
    for r in sorted(facts, key=lambda f: f.get("filed") or ""):
        end, start, name, v = day(r.get("period")), day(r.get("start")), r["metric"], r.get("value")
        if not end or end > cutoff or (r.get("filed") or "") > cutoff or v is None:
            continue
        if r["unit"] != (per_share if name == "eps" else "shares" if name == "shares" else money):
            continue
        if not start:
            if name in {"assets", "equity", "liabilities", "cash", "debt", "shares", "inventory",
                        "receivables", "current_assets", "current_liabilities", "long_debt", "short_debt"}:
                balances[end][name] = v
            continue
        length = (date.fromisoformat(end)-date.fromisoformat(start)).days
        if 350 <= length <= 380:
            flows[end][name] = v
        elif 75 <= length <= 105 and r.get("period_basis") != "年初至今累計":
            quarters[name][end] = (start, v)
    for name in ("revenue", "net_income", "operating_income", "gross_profit", "interest", "tax", "pretax"):
        for year in {d[:4] for d in quarters[name]}:
            rows = [quarters[name].get(year + "-" + md) for md in ("03-31", "06-30", "09-30", "12-31")]
            if all(r and r[0] == f"{year}-{1+3*i:02}-01" for i, r in enumerate(rows)):
                flows[year+"-12-31"].setdefault(name, sum(r[1] for r in rows))
    trailing = {}
    eps = sorted(quarters["eps"].items())
    for i in range(3, len(eps)):
        four = eps[i-3:i+1]
        if all((date.fromisoformat(b[1][0])-date.fromisoformat(a[0])).days == 1
               for a, b in zip(four, four[1:])):
            trailing[four[-1][0]] = sum(r[1][1] for r in four)
    for end, row in flows.items():
        if "eps" in row:
            trailing[end] = row["eps"]
        if "operating_cash_flow" in row and "capex" in row:
            row["fcf"] = row["operating_cash_flow"] - abs(row["capex"])
    for row in balances.values():
        if "short_debt" in row and "long_debt" in row:
            row.setdefault("debt", row["short_debt"] + row["long_debt"])
    return flows, balances, trailing


def growth(series, span):
    if not series:
        return None
    end = max(series)
    prior = [p for p in series if abs((date.fromisoformat(end)-date.fromisoformat(p)).days - 365.25*span) <= 15]
    if len(prior) == 1 and series[prior[0]] > 0 and series[end] > 0:
        return 100 * ((series[end]/series[prior[0]])**(1/span)-1)


def discounted(cash, growth_pct, rate, terminal):
    """Five annual cash flows plus terminal value, all inputs per share and in percent."""
    if cash <= 0 or not -100 < growth_pct <= 100 or not -100 < terminal < rate <= 100 or rate <= 0:
        raise ValueError("折現率須高於終值成長率，現金流須為正")
    ratio = (100+growth_pct)/(100+rate)
    return cash*(sum(ratio**i for i in range(1, 6)) + ratio**5*(100+terminal)/(rate-terminal))


def distributions(data, history, current, cutoff):
    result = {}
    for key in ("pe", "pb", "ps"):
        points = {}
        for r in history:
            d = day(r.get("price_date"))
            if d and d <= cutoff and (r.get("date") or d) <= cutoff and positive(r.get(key)):
                points[d] = r[key]
        for r in data.get("multiples", []):
            d = day(r.get("date"))
            if d and d <= cutoff and positive(r.get(key)):
                points[d] = r[key]
        months = {}
        for d, val in sorted(points.items()):
            if d[:7] < cutoff[:7]:
                months[d[:7]] = (d, val)
        sample = list(months.values())[-60:]
        values = [v for _, v in sample]
        now = current.get(key)
        info = dict(current=now, points=sample, n=len(values))
        if len(values) >= 12:
            info["quantiles"] = [quantile(values, p) for p in (.1, .25, .5, .75, .9)]
            if positive(now):
                info["percentile"] = 100*mean(1 if v < now else .5 if v == now else 0 for v in values)
        result[key] = info
    return result


def stock(asset, data, fin, check, history):
    price = check["price"] if not check["blocks"] else None
    cutoff = check["date"] or date.today().isoformat()
    sector = asset.get("sector") or ""
    financial = any(x in sector for x in ("金融", "銀行", "保險", "證券"))
    flows, balances, eps = years(data.get("facts", []), asset["market"], cutoff)
    metrics, factors = [], defaultdict(list)
    def add(name, value, unit, period, method, numerator=None, denominator=None):
        metrics.append(dict(name=name, value=value, unit=unit, period=period, method=method,
                            numerator=numerator, denominator=denominator))
    def factor(key, name, raw, multiplier, offset=0):
        score = max(0, min(100, offset + multiplier*raw))
        factors[key].append(dict(name=name, raw=raw, multiplier=multiplier, offset=offset, score=score))
    for key, label in (("revenue", "營收"), ("eps", "EPS"), ("fcf", "自由現金流"), ("dividends", "現金股利總額")):
        if financial and key == "fcf":
            continue
        series = eps if key == "eps" else {d: abs(r[key]) if key == "dividends" else r[key]
                                         for d, r in flows.items() if key in r}
        for n in (3, 5):
            value = growth(series, n)
            if value is not None:
                title = f"{label} {n} 年 CAGR"
                add(title, value, "%", max(series), "近四季或年度 EPS，其他用完整年度；兩端均須為正")
                if n == 3 and (not financial or key == "eps") and key != "dividends":
                    factor("fundamental", title, value, 2, 50)
    for key, title in (("revenue", "營收年增"), ("eps", "EPS 年增")):
        yoy = fin["comparisons"].get(key+"_yoy") or fin["comparisons"].get(key+"_ytd_yoy")
        if yoy and (not financial or key == "eps"):
            factor("fundamental", title, yoy["value"], 1, 50)
    fiscal = max((d for d, row in flows.items() if "net_income" in row or "revenue" in row), default=None)
    f = flows.get(fiscal, {})
    b = balances.get(fiscal, {})
    previous = next((r for d, r in balances.items() if fiscal and
                     350 <= (date.fromisoformat(fiscal)-date.fromisoformat(d)).days <= 380), {})
    def average(key):
        if key in b and key in previous:
            return (b[key]+previous[key])/2
    income, sales = f.get("net_income"), f.get("revenue")
    for key, label in (("equity", "ROE"), ("assets", "ROA")):
        avg = average(key)
        if income is not None and positive(avg):
            val = 100*income/avg
            add(label, val, "%", fiscal, "年度淨利／期初期末平均" + ("權益" if key == "equity" else "資產"), income, avg)
            if key == "equity":
                factor("fundamental", label, val, 3, 30)
    if not financial:
        for key, label in (("capex", "資本支出率"), ("operating_income", "營業利益率"), ("fcf", "自由現金流率")):
            if positive(sales) and key in f:
                add(label, 100*(abs(f[key]) if key == "capex" else f[key])/sales, "%", fiscal, "年度金額／營收",
                    abs(f[key]) if key == "capex" else f[key], sales)
        if positive(income) and "operating_cash_flow" in f:
            conversion = f["operating_cash_flow"]/income
            add("盈餘現金轉換率", conversion*100, "%", fiscal, "年度營業現金流／淨利", f["operating_cash_flow"], income)
            factor("financial", "盈餘現金轉換率", conversion*100, .8)
        for key, num, title in (("inventory", sales-f["gross_profit"] if sales and "gross_profit" in f else None,
                                "存貨週轉率"), ("receivables", sales, "應收帳款週轉率")):
            if positive(average(key)) and positive(num):
                add(title, num/average(key), "次", fiscal, "年度銷貨成本或營收／期初期末平均餘額", num, average(key))
        if f.get("interest") and "operating_income" in f:
            cover = f["operating_income"]/abs(f["interest"])
            add("利息保障倍數", cover, "倍", fiscal, "營業利益／利息費用絕對值",
                f["operating_income"], abs(f["interest"]))
            factor("financial", "利息保障倍數", cover, 12.5)
        if all(average(k) is not None for k in ("equity", "cash", "debt")) and positive(f.get("pretax")):
            capital = average("equity")+average("debt")-average("cash")
            tax = f.get("tax", -1)/f["pretax"]
            if capital > 0 and 0 <= tax <= 1 and "operating_income" in f:
                add("ROIC", 100*f["operating_income"]*(1-tax)/capital, "%", fiscal,
                    "營業利益 ×（1－有效稅率）／平均投入資本（權益＋有息負債－現金）",
                    f["operating_income"]*(1-tax), capital)
    if positive(income) and "dividends" in f:
        add("現金配發率", 100*abs(f["dividends"])/income, "%", fiscal, "支付現金股利／年度淨利", abs(f["dividends"]), income)
    if "buybacks" in f:
        add("庫藏股支出", abs(f["buybacks"]), asset["currency"], fiscal, "年度現金流量表")
    latest = max(balances, default=None)
    balance = balances.get(latest, {})
    if not financial:
        if "debt" in balance and "cash" in balance:
            add("淨負債", balance["debt"]-balance["cash"], asset["currency"], latest, "有息負債減現金")
        if positive(balance.get("current_liabilities")) and "current_assets" in balance:
            ratio = balance["current_assets"]/balance["current_liabilities"]
            add("流動比率", ratio, "倍", latest, "流動資產／流動負債",
                balance["current_assets"], balance["current_liabilities"])
            factor("financial", "流動比率", ratio, 50)
        debt = fin["derived"].get("liabilities_ratio")
        if debt:
            factor("financial", "權益比率", 100-debt["value"], 1)
    trailing = eps[max(eps)] if eps and (date.fromisoformat(cutoff)-date.fromisoformat(max(eps))).days <= 460 else None
    if trailing is not None:
        add("近四季 EPS", trailing, asset["currency"]+"/股", max(eps), "完整年度或連續四季合計，單季相加為近似值")
    current = {}
    for key in ("pe", "pb"):
        row = fin["latest"].get(key) or {}
        if price and row.get("period") == cutoff and positive(row.get("value")):
            current[key] = row["value"]
    if price and positive(trailing):
        current.setdefault("pe", price/trailing)
    shares = balance.get("shares")
    if price and positive(shares) and positive(balance.get("equity")):
        current.setdefault("pb", price*shares/balance["equity"])
    if price and positive(sales) and positive(b.get("shares")):
        current["ps"] = price*b["shares"]/sales
        if all(k in b for k in ("debt","cash")) and all(k in f for k in ("operating_income","da")):
            ebitda = f["operating_income"] + abs(f["da"])
            if ebitda > 0 and not financial:
                add("EV／EBITDA 近似", (price*b["shares"]+b["debt"]-b["cash"])/ebitda, "倍",
                    fiscal, "現價 × 年底股數＋淨負債，除以年度營業利益加折舊攤銷")
    estimates = data.get("inputs", {})
    forward = estimates.get("forward_eps")
    if price and positive(forward):
        add("預估本益比", price/forward, "倍", cutoff, "現價／外部提供未來十二個月 EPS")
        if positive(estimates.get("growth_pct")):
            add("PEG", price/forward/estimates["growth_pct"], "倍", cutoff, "預估本益比／預估年成長百分數")
    buckets = distributions(data, history, current, cutoff)
    for key in (("pb",) if financial else ("pe", "pb", "ps")):
        rank = buckets[key].get("percentile")
        if rank is not None:
            factor("valuation", key.upper()+" 百分位", rank, -1, 100)
    cash = None
    if not financial and positive(f.get("fcf")) and positive(b.get("shares")):
        cash = f["fcf"]/b["shares"]
    if positive(estimates.get("fcfe_per_share")):
        cash = estimates["fcfe_per_share"]
    rate, terminal = estimates.get("discount_pct", 10), estimates.get("terminal_pct", 2)
    g = estimates.get("growth_pct", 0)
    dcf = None
    if price and cash and rate > terminal and not financial:
        dcf = dict(cash=cash, rate=rate, terminal=terminal, growth=g, value=discounted(cash, g, rate, terminal),
                   basis="外部 FCFE" if estimates.get("fcfe_per_share") else f"{fiscal} 自由現金流／期末股數近似，未調整淨舉債")
    scores = {}
    for k, parts in factors.items():
        if k != "valuation" and len(parts) < 2:
            continue
        scores[k] = dict(score=mean(p["score"] for p in parts), factors=parts,
                         rationale="等權平均 · "+"、".join(
                             f"{p['name']} {p['raw']:.2f}（{p['score']:.1f} 分）" for p in parts))
    sales_basis = None
    if not financial and positive(sales) and positive(b.get("shares")) and income is not None:
        sales_basis = dict(period=fiscal, perShare=sales/b["shares"], margin=100*income/sales,
                           growth=growth({d: row["revenue"] for d, row in flows.items() if "revenue" in row}, 1))
    earnings = dict(period=max(eps), growth=growth(eps, 1)) if eps and trailing is not None else None
    return dict(salesBasis=sales_basis, earnings=earnings, metrics=metrics, profile="金融業" if financial else "一般企業", sector=sector, scores=scores,
                multiples=buckets, trailing=trailing, growth=growth(eps, 3), dcf=dcf, fiscal=fiscal)
