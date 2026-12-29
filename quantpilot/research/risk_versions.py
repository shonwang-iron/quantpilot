"""User-initiated, append-only local portfolio snapshots. Reads do not recreate the report."""
from ..quant import catalog
from ..quant.tracking import journal
from . import workspace

LANE = "portfolio-risk"


def exchange(folder, data):
    root, key = folder.parent.parent, folder.parent.name
    op = data.get("op")
    rows = journal.load(root,key,LANE) if op in ("open","list") else []
    if op=="list":
        return dict(head=journal.head(rows), items=[dict(id=r["id"], saved=r["saved"], stamp=r["stamp"],
                    version=r["report"]["version"]) for r in reversed(rows)])
    if op=="open":
        for r in rows:
            if r["id"] == data.get("id"):
                return r
        raise ValueError("找不到風險版本")
    if op!="freeze" or data.get("confirm") is not True:
        raise ValueError("請先確認凍結投組")
    peers, weights = data.get("peers"), data.get("weights")
    if (not isinstance(peers,list) or len(peers)>5 or any(not isinstance(k,str) for k in peers)
            or weights is not None and not isinstance(weights,list)):
        raise ValueError("投組或權重格式無效")
    report = workspace.portfolio_view(folder,peers,weights)
    if report.get("reason"):
        raise ValueError(report["reason"])
    if data.get("version") != report["version"]:
        raise ValueError("行情、持股或權重已變更，請重新試算")

    def build(con, previous):
        if previous and previous[-1]["report"]["version"] == report["version"]:
            raise ValueError("最新版本已包含相同試算")
        return dict(saved=catalog.now(), stamp=folder.name, report=report)

    ident = journal.commit(root,key,LANE,data.get("head"),build)
    return dict(id=ident)
