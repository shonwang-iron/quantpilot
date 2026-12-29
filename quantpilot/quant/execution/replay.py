"""Persist the inputs, result and failure state of each offline ledger run."""
from pathlib import Path

from . import simulate
from .. import catalog
from ..catalog import frozen
from ...domain import price_basis, sessions
from ...domain.ports import git_revision
from ...domain import manifest


def run(root, version, config):
    code = {p.name: catalog.digest(p.read_text(encoding="utf-8")) for p in Path(__file__).parent.glob("*.py")}
    settings = dict(task="ledger", frozen=version, config=config, calendar=sessions.VERSION,
                    revision=git_revision(), engine=code, seed=None, packages="Python 標準函式庫")
    settings["runManifest"] = manifest.build(settings, [version], dict(engine=code, strategy="ledger"))
    with catalog.execution(root, settings) as (con, ident):
        packet = frozen.read(con, version)
        if packet["calendar"] != sessions.VERSION:
            raise ValueError("交易日曆版本不同，請使用相同程式版本")
        asset, data = packet["asset"], packet["data"]
        if not isinstance(config, dict) or config.get("key") != packet["key"]:
            raise ValueError("設定與凍結標的不一致")
        start, end = config.get("start"), config.get("end")
        if not isinstance(start, str) or not isinstance(end, str) or not start < end <= packet["cutoff"]:
            raise ValueError("交易期間需在凍結基準日以內")
        bars = sorted((bar for bar in data["prices"] if start <= bar["date"] <= end), key=lambda b:b["date"])
        if not bars or bars[0]["date"] != start or bars[-1]["date"] != end:
            raise ValueError("起訖日期需有行情")
        ref = price_basis.evidence(data)
        if not isinstance(ref.get("actions"), list) and config.get("assume_no_actions") is not True:
            raise ValueError("缺公司行動紀錄，需明示研究假設 assume_no_actions")
        if any(a.get("kind") not in ("splits", "dividends") or not a.get("date")
               for a in ref.get("actions") or []):
            raise ValueError("需先核對未支援的公司行動或事件日期")
        actions = catalog.events(packet["key"], ref)
        if any(a["kind"] == "splits" and a["ex_date"] >= start for a in actions):
            if config.get("verified_raw_splits") is not True:
                raise ValueError("含拆股歷史，須先核對未還原交易價與股息單位，再確認 verified_raw_splits")
        if not isinstance(config.get("orders"), list) or not isinstance(config.get("settings"), dict):
            raise ValueError("請提供 orders 與 settings")
        result = simulate(asset, bars, config["orders"], actions, config["settings"], audited=True)
        result.update(runManifest=settings["runManifest"], priceBasis=price_basis.describe(bars),
                      version=version, config=config, start=start, end=end, engine=code)
        checksum = catalog.archive(con, catalog.encode(result).encode())
        con.execute("INSERT INTO ledgers VALUES (?,?,?)", (ident, version, checksum))
        con.execute("UPDATE runs SET result=? WHERE id=?", (checksum, ident))
        return dict(run=ident, checksum=checksum, result=result)
