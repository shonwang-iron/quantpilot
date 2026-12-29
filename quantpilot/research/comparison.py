"""Compare only like-for-like development or exploration runs."""
from math import isfinite

from ..quant import catalog


def basis(report, result):
    c, settings = report["config"], result["settings"]
    fund = [(d["date"],d["deposit"]) for d in result["equity"]]
    costs = [{k:v for k,v in rule.items() if k!="product"} for rule in settings["rules"]]
    return {
        "成交語義": result.get("executionProfile", report.get("executionProfile", "ledger.v1")),
        "標的與幣別": [c["key"], result["asset"]["currency"]],
        "行情與事件版本": [c["version"],report["calendar"],report["engine"]],
        "期間與交易日": [c["start"],c["end"],catalog.digest([d for d,_ in fund])],
        "現金流": [settings["initial"],settings["monthly"],settings["day"] if float(settings["monthly"]) else None,
                 [(d,v) for d,v in fund if float(v)]],
        "成本與成交規則": [settings["price_basis"],costs],
        "股息與拆股假設": [c.get("assume_no_actions",False),c.get("verified_raw_splits",False)],
        "比較基準": [c["benchmark"],c.get("baseVersion") if c["benchmark"]=="0050" else None],
        "主指標": [c.get("objective","total"),c.get("riskFree",0),c.get("mar",0)],
        "驗證模式": [c.get("mode","explore"), (report.get("experiment") or {}).get("plan") and
                [c.get(k) for k in ("train","folds","window","reserve","gap","horizon")]],
    }


def board(reports):
    reference, rows = None, []
    for report in reports:
        current = basis(report, report["benchmark"])
        if reference is None:
            reference = current
        objective = report["config"].get("objective","total")
        for result in report["results"]:
            match = basis(report, result)
            reasons = [key for key in reference if match[key]!=reference[key] or match[key]!=current[key]]
            if reasons:
                raise ValueError("無法合併排名，請核對"+"、".join(reasons))
            if result["asset"] != report["results"][0]["asset"]:
                raise ValueError("策略標的不一致")
            values = {m["key"]:m["value"] for m in result.get("metrics",[])}
            score = values.get(objective)
            reason = ""
            if not result["fills"]:
                reason = "期間無成交"
            elif score is None or not isfinite(score):
                reason = "主指標未定義"
            rows.append(dict(run=report.get("run"), strategy=result["strategy"], name=result["name"],
                             score=None if reason else score, total=values.get("total"), mdd=values.get("mdd"),
                             cost=values.get("cost"), count=len(result["fills"]), reason=reason, rank=None))
    rows.sort(key=lambda x:(x["score"] is None,-(x["score"] or 0)))
    rank = None
    for i,row in enumerate(rows):
        if row["score"] is None:
            continue
        if not i or rows[i-1]["score"] != row["score"]:
            rank = i+1
        row["rank"] = rank
    return dict(rows=rows, basis=catalog.digest(reference), objective=objective,
                funding="定期投入" if float(reference["現金流"][1]) else "一次投入",
                deposits=len(reference["現金流"][-1]), start=reports[0]["config"]["start"],
                end=reports[0]["periodEnd"], currency=reference["標的與幣別"][1],
                period="開發期" if reference["驗證模式"][0]!="explore" else "歷史探索")


def grouped(reports):
    """Never manufacture a common rank when the comparison basis differs."""
    groups = {}
    for report in reports:
        key = catalog.digest(basis(report, report["benchmark"]))
        groups.setdefault(key, []).append(report)
    return [dict(board(items), benchmark=items[0]["config"]["benchmark"],
                 profile=items[0].get("executionProfile", "ledger.v1"),
                 versions={r["run"]:r["config"]["version"] for r in items}) for items in groups.values()]
