"""Live search history is not part of a signed backtest or its holdout."""
import json
from math import comb

from ..quant import catalog


def identity(key):
    # Varying dates, snapshots, benchmarks or parameters must not reset the search.
    return catalog.digest(["strategy-family-v1", key])


def history(con, report):
    key = report["config"]["key"]
    rows = []
    trials = con.execute("SELECT 1 FROM sqlite_master WHERE name='validation_trials'").fetchone()
    for run, started, status, raw in con.execute(
            "SELECT id,started,status,settings FROM runs WHERE settings LIKE '%web_backtest%' ORDER BY rowid"):
        record = json.loads(raw)
        cfg = record.get("config", {})
        if record.get("task") != "web_backtest" or cfg.get("key") != key:
            continue
        n = failed = 0
        if trials:
            for payload, in con.execute("SELECT payload FROM validation_trials WHERE run_id=?", (run,)):
                n += 1
                failed += json.loads(payload)["status"] == "失敗"
        rows.append(dict(run=run, started=started, status=status, trials=n, failed=failed,
                         parameters=record.get("rejectedDigest") or catalog.digest(cfg),
                         strategies=len(cfg.get("strategies", []))))
    penalty = sum(max(1, r["strategies"])+r["trials"] for r in rows)
    tests = []
    for t in (report.get("experiment") or {}).get("tests", []):
        n = t["folds"]
        p = sum(comb(n,i) for i in range(t["wins"], n+1))/2**n if n >= 2 else None
        tests.append(dict(strategy=t["strategy"], adjusted=min(1, penalty*p) if p is not None and penalty else None))
    return dict(id=identity(key), attempts=rows, comparisons=penalty, tests=tests)
