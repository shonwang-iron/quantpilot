"""One controlled reveal per asset and time range, always using persisted decisions."""
import json
import sqlite3
from contextlib import closing

from ..quant import catalog
from .experiments import compact


def used(con, key, start):
    return con.execute("SELECT 1 FROM holdouts WHERE asset=? AND end>=?", (key,start)).fetchone() is not None


def exposed_before(con, key, start, end, run):
    # Explorations display the entire range. In split runs only the development part was visible.
    for settings, boundary in con.execute(
            "SELECT r.settings,f.boundaries FROM runs r JOIN web_backtests w ON w.run_id=r.id "
            "LEFT JOIN validation_folds f ON f.run_id=r.id AND f.ordinal=0 "
            "WHERE w.asset=? AND r.id<>?", (key,run)):
        old = json.loads(settings)["config"]
        if old["start"]<=end and old["end"]>=start and (not boundary or json.loads(boundary)["start"]>start):
            return True
    return False


def info(con,run,report):
    exp = report.get("experiment")
    if not exp or not exp["plan"]:
        report["validationEligibility"] = dict(eligible=False, reason="探索試算，未保留未見期間")
        return
    row = con.execute("SELECT payload,checksum,created FROM holdouts WHERE run_id=?", (run,)).fetchone()
    if row:
        body = json.loads(row[0])
        if catalog.digest(body)!=row[1]:
            raise ValueError("保留集結果校驗失敗")
        exp["released"]=dict(body,created=row[2],checksum=row[1])
    else:
        f = exp["plan"]["final"]
        key = report["config"]["key"]
        exp["blocked"] = used(con,key,f["start"])
        exp["previouslyExplored"] = exposed_before(con,key,f["start"],f["end"],run)
    # Preserve the signed measurement. Rechecking it never creates a second test.
    released = exp.get("released")
    seen = released.get("previouslyExplored", True) if released else exp["previouslyExplored"]
    valid = {name:r for name,r in released["results"].items() if not r.get("error")} if released else {}
    if exp.get("blocked"):
        status = "期間已使用或早於已揭露期間"
    elif seen:
        status = "曾用於探索或開發，僅供描述"
    elif not released:
        status = "本機未見重疊，尚未揭露"
    elif not valid:
        status = "缺有效策略結果"
    else:
        status = "本機未見期間，首次揭露結果"
    exp["independentEligible"] = bool(valid and not seen and not exp.get("blocked"))
    exp["independentResults"] = valid if exp["independentEligible"] else {}
    exp["validationStatus"] = status
    report["validationEligibility"] = dict(eligible=exp["independentEligible"], reason=status)
    exp["accesses"]=con.execute("SELECT count(*) FROM holdout_access WHERE run_id=?",(run,)).fetchone()[0]


def reveal(root,run):
    from . import backtests as bt
    report=bt.saved(root,"open",dict(run=run))
    experiment=report.get("experiment") or {}
    if not experiment.get("plan") or not experiment["winners"]:
        raise ValueError("缺少已封存的驗證與有效候選")
    cfg = report["config"]
    window = experiment["plan"]["final"]
    key, start, end = cfg["key"],window["start"],window["end"]
    from ..quant.catalog import recovery
    recovery.migrate(root)
    with closing(sqlite3.connect(catalog.path(root),timeout=10)) as con:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT run_id,checksum FROM holdouts WHERE asset=? AND start<=? AND end>=?",
                               (key,end,start)).fetchone()
        if previous and previous[0]!=run:
            raise ValueError("保留期間與已揭露實驗重疊，請另選後續未見區間")
        if con.execute("SELECT 1 FROM holdouts WHERE asset=? AND end>=? AND run_id<>?",
                       (key,start,run)).fetchone() and not previous:
            raise ValueError("再次驗證須選擇較晚的未見區間")
        exposed = (experiment["released"]["previouslyExplored"] if previous
                   else exposed_before(con,key,start,end,run))
        flag = "verify" if previous else "reveal"
        try:
            result = measure(root,report,start,end,exposed)
            digest = catalog.digest(result)
            if previous:
                if digest!=previous[1]:
                    raise ValueError("重算與首次揭露的校驗碼不同，保留原始結果")
            else:
                con.execute("INSERT INTO holdouts VALUES(?,?,?,?,?,?,?)",
                            (run,key,start,end,catalog.encode(result),digest,catalog.now()))
        except Exception:
            con.rollback()
            with con:
                con.execute("INSERT INTO holdout_access VALUES(?,?,?)",(run,"failed",catalog.now()))
            raise
        with con:
            con.execute("INSERT INTO holdout_access VALUES(?,?,?)",(run,flag,catalog.now()))
    return dict(verified=bool(previous))


def measure(root,report,start,end,exposed):
    from . import backtests as bt
    cfg=dict(report["config"],start=start,end=end)
    obj=bt.packet(root,cfg)
    base_obj=bt.packet(root,dict(key="TW-0050",version=cfg["baseVersion"])) if cfg["benchmark"]=="0050" else obj
    base=bt.baseline(bt.prepare(base_obj,cfg,False),cfg,lambda _:None)
    out={}
    for name,params in report["experiment"]["winners"].items():
        variant=dict(cfg,strategies=[name],**params)
        final=report["experiment"]["plan"]["final"]
        try:
            spec=bt.prepare(obj,variant,True,(final["trainStart"],final["trainEnd"]))
        except ValueError as exc:
            if name not in bt.signals.LABELS and name not in bt.hybrid.LABELS and name!=bt.factors.NAME:
                raise
            out[name]=dict(params=params,error=str(exc))
            continue
        result=bt.evaluate(spec,name,variant,lambda _:None)
        out[name]=dict(compact(result,base,variant),metrics=result["metrics"],params=params)
    return dict(results=out,previouslyExplored=exposed,start=start,end=end,baseline=base["summary"],
                sourceRun=report["run"], frozen=cfg["version"])
