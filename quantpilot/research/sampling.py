"""Consistent evidence selection for generated reports and AI handoffs."""

import re
from collections import defaultdict
from datetime import date


def reliability(count):
    if count < 5:
        return "樣本不足，暫不評價"
    if count < 20:
        return "低可信度"
    if count < 50:
        return "中等可信度"
    return "樣本較充足，仍需檢查來源分布"


def ranked_events(events, today):
    def priority(row):
        official = bool(row.get("official"))
        level = {"L3": 5, "L2": 4}.get(row.get("level"))
        if not level:
            level = (3 if official else 2 if row.get("confidence") == "高" else
                     0 if row.get("kind") in ("投資社群討論", "尚未證實的市場傳聞") else 1)
        return level, official, row.get("impact") or 0, row["published"]

    recent = []
    for row in events:
        try:
            day = date.fromisoformat((row.get("published") or "")[:10])
        except ValueError:
            continue
        if 0 <= (today - day).days < 90:
            recent.append(row)
    return sorted(recent, key=priority, reverse=True)


def basis(row):
    period = row.get("period") or ""
    metric = row["metric"]
    if metric in ("assets", "equity", "liabilities", "shares", "parent_equity", "current_assets",
                  "current_liabilities", "cash", "inventory", "receivables", "long_debt", "short_debt"):
        return "期末"
    if metric.endswith("_ytd") or (re.fullmatch(r"\d{4}-Q[1-4]", period)
                                   and metric in ("gross_margin", "operating_margin")):
        return "年度" if period.endswith("-Q4") else "累計"
    if row.get("start"):
        days = (date.fromisoformat(period) - date.fromisoformat(row["start"])).days
        if 350 <= days <= 380:
            return "年度"
        if row.get("period_basis") == "年初至今累計" or 150 <= days <= 290:
            return "累計"
        if 75 <= days <= 105:
            return "單季"
    if re.fullmatch(r"\d{4}-Q[1-4]", period):
        return "單季"
    return "月度" if metric.startswith("monthly_") else "當期"


def history_rows(facts, *, full=False):
    """Keep like periods together. Only sum complete calendar years of additive flows."""
    groups = defaultdict(dict)
    for row in facts:
        if row.get("value") is None or not row.get("period"):
            continue
        series = groups[row["metric"], row["unit"], basis(row)]
        old = series.get(row["period"])
        if old is None or (row.get("filed") or "") > (old.get("filed") or ""):
            series[row["period"]] = row

    for (metric, unit, kind), series in list(groups.items()):
        if kind != "單季" or metric not in ("revenue", "net_income", "operating_income", "gross_profit"):
            continue
        # FinMind supplies individual calendar quarters; annual EPS is not additive.
        for year in {p[:4] for p in series}:
            rows = [series.get(year + "-" + end) for end in ("03-31", "06-30", "09-30", "12-31")]
            if not all(r and r.get("start") == f"{year}-{i*3+1:02d}-01" and
                       r.get("evidence", {}).get("source") == "FinMind 財報彙整" for i, r in enumerate(rows)):
                continue
            end = year + "-12-31"
            groups[metric, unit, "年度"].setdefault(end, dict(
                rows[-1], start=year + "-01-01", value=sum(r["value"] for r in rows), aggregated=True))

    output = []
    for (metric, unit, kind), series in sorted(groups.items()):
        periods = sorted(series, reverse=True)
        limit = {"單季": 8, "期末": 8, "累計": 8, "年度": 5}.get(kind, 1)
        for period in (periods if full else periods[:limit]):
            row = series[period]
            prior = None
            if kind in ("年度", "單季", "期末", "累計", "月度"):
                for q, prev in series.items():
                    if q >= period:
                        continue
                    if len(q) == len(period) == 10:
                        days = (date.fromisoformat(period) - date.fromisoformat(q)).days
                        if not 350 <= days <= 380 or bool(row.get("start")) != bool(prev.get("start")):
                            continue
                        if row.get("start") and abs((date.fromisoformat(row["start"]) -
                                                    date.fromisoformat(prev["start"])).days - days) > 14:
                            continue
                    elif not period[:4].isdigit() or q != str(int(period[:4]) - 1) + period[4:]:
                        continue
                    prior = prev["value"]
                    break
            yoy = 100 * (row["value"] - prior) / abs(prior) if prior else None
            output.append(dict(row, basis=kind, yoy=yoy))
    return output


def compact_facts(facts):
    """Avoid repeating full evidence objects in the paid research input."""
    sources, rows = {}, []
    for row in history_rows(facts):
        ref = row.get("evidence", {})
        url = ref.get("url")
        if url and url not in sources:
            sources[url] = {"id": f"S{len(sources)+1:02}", "url": url,
                            "source": ref.get("source"), "official": ref.get("official")}
        item = {k: row[k] for k in ("metric", "basis", "start", "period", "unit", "value", "filed", "aggregated")
                if k in row}
        item["yoy_pct"] = round(row["yoy"], 2) if row["yoy"] is not None else None
        item["ref"] = sources[url]["id"] if url else None
        rows.append(item)
    return {"rows": rows, "sources": list(sources.values())}
