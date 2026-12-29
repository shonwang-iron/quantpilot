"""Workspace selection and local transfer. A trial is never the active workspace."""
import json
import os
from pathlib import Path
import re
import tempfile
import uuid
from zipfile import ZipFile

from ..quant import catalog
from ..infra import migration
from ..quant.catalog import recovery
from . import availability, data_health, event_inputs, market, portable, quality, refresh, transfer_catalog, workspace
from .health_observations import KINDS, day_of

HOME = "original"


def write_atomic(file, data):
    temp = file.with_name(uuid.uuid4().hex+".tmp")
    try:
        with temp.open("x", encoding="utf8") as out:
            out.write(catalog.encode(data))
            out.flush()
            os.fsync(out.fileno())
        temp.replace(file)
    finally:
        temp.unlink(missing_ok=True)


def load(file):
    if file.resolve()!=file or not file.is_file():
        raise ValueError("找不到已驗證的環境")
    return json.loads(file.read_text(encoding="utf8"))


class Environments:
    def __init__(self, home):
        self.home = Path(home).resolve()
        self.base = catalog.path(self.home).parent/"environments"
        if self.base.resolve()!=self.base:
            raise ValueError("環境目錄不可使用連結路徑")
        self.pointer = self.base/"active.json"
        self.active = load(self.pointer)["id"] if self.pointer.exists() else HOME
        self.root = self.resolve(self.active)

    def resolve(self, ident):
        if ident==HOME:
            return self.home
        if not isinstance(ident,str) or not re.fullmatch("[a-f0-9]{32}",ident):
            raise ValueError("環境識別碼無效")
        folder = self.base/ident
        root = folder/"research_output"
        if (root.resolve()!=root or not root.is_dir() or not (folder/portable.DB).is_file()
                or (folder/portable.DB).resolve()!=folder/portable.DB or load(folder/"verified.json")["id"]!=ident):
            raise ValueError("還原環境不完整，請核對備份")
        return root

    def status(self):
        choices = [dict(id=HOME,created=None,used=True,browser=False)]
        if self.base.exists():
            for folder in sorted(self.base.iterdir()):
                if re.fullmatch("[a-f0-9]{32}",folder.name) and (folder/"verified.json").is_file():
                    meta = load(folder/"verified.json")
                    choices.append(dict(id=folder.name,created=meta["created"],used=meta["used"],
                                        browser=(folder/portable.PREFS).is_file()))
        return dict(active=self.active,root=str(self.root),choices=choices)

    def receive(self, stream, trial=None):
        """Preview checks every byte without extraction. Trial checks the same upload again."""
        with ZipFile(stream) as archive:
            doc,total = portable.manifest_of(archive)
            signature = catalog.digest(doc)
            if trial is not None and (trial!=signature or not trial):
                raise ValueError("檔案與預覽不符，請重新選擇備份")
            owner = next(p for p in (self.base,*self.base.parents) if p.exists())
            required = total+len(doc["files"])*4096+4*1024**2
            free = portable.space(owner,required)
            if trial is None:
                portable.check_files(archive,doc)
                existing = portable.files(self.root)
                incoming = {f["path"]:f["sha256"] for f in doc["files"] if f["path"].startswith("research_output/")}
                changes = sum(recovery.sha256(existing[n])!=incoming[n] for n in incoming.keys() & existing.keys())
                local = transfer_catalog.counts(catalog.path(self.root))
                local["reports"] = sum(n.endswith("/report.json") for n in existing)
                local["assets"] = len({n.split("/")[1] for n in existing if n.endswith("/report.json")})
                local["watchlist"] = len(workspace.watchlist(self.root))
                return dict(current=local,created=doc["created"],app=doc["app"],schema=doc["schema"],signature=signature,
                            format=doc["format"], targetSchema=recovery.VERSION,
                            legacy=doc["format"] == migration.LEGACY, contracts=doc.get("contracts"),
                            counts=doc["counts"],excluded=doc["excluded"],size=total,required=required,free=free,
                            browser=portable.PREFS in archive.namelist(),files=len(doc["files"]),
                            added=len(incoming.keys()-existing.keys()),onlyHere=len(existing.keys()-incoming.keys()),
                            changed=changes)
            if self.base.resolve()!=self.base:
                raise ValueError("環境路徑已變更")
            self.base.mkdir(parents=True,exist_ok=True)
            ident = uuid.uuid4().hex
            with tempfile.TemporaryDirectory(dir=self.base) as temp:
                stage = Path(temp)/"trial"
                (stage/"research_output").mkdir(parents=True)
                portable.check_files(archive,doc,stage)
                migration.upgrade_copy(stage, portable.DB, doc)
                reports, counts = portable.verify_reports(stage/"research_output")
                counts.update(transfer_catalog.validate(stage/portable.DB,reports))
                expected = dict(doc["counts"])
                if doc["schema"] == 4:
                    expected.setdefault("forward_log", 0)
                if counts!=expected:
                    raise ValueError("資料筆數與清單不符")
                if (stage/portable.PREFS).exists():
                    portable.preferences(load(stage/portable.PREFS))
                upgraded = migration.trial_manifest(stage, dict(doc, counts=counts), portable.DB)
                write_atomic(stage/"verified.json",dict(id=ident,used=False,created=doc["created"],
                             manifest=upgraded, signature=catalog.digest(upgraded), original=signature))
                stage.rename(self.base/ident)
            return dict(id=ident,counts=counts,root=str(self.resolve(ident)))

    def activate(self, request):
        ident = request.get("id")
        if request.get("confirm") is not True or request.get("current")!=self.active or ident==self.active:
            raise ValueError("請重新核對環境並明確確認切換")
        root = self.resolve(ident)
        prefs = None
        if ident!=HOME:
            folder = root.parent
            meta = load(folder/"verified.json")
            if not meta["used"]:
                if "signature" in meta and meta["signature"] != catalog.digest(meta["manifest"]):
                    raise ValueError("試還原清單已變更")
                expected = {f["path"]:f["sha256"] for f in meta["manifest"]["files"]}
                actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*")
                          if p.is_file() and p!=folder/"verified.json"}
                if actual!=expected.keys() or any(not portable.allowed(n) or (folder/n).resolve()!=folder/n or
                        recovery.sha256(folder/n)!=h for n,h in expected.items()):
                    raise ValueError("試還原後內容已變更，請重新驗證")
            if request.get("preferences") is True:
                prefs = portable.preferences(load(folder/portable.PREFS))
        self.base.mkdir(parents=True,exist_ok=True)
        if ident!=HOME and not meta["used"]:
            write_atomic(folder/"verified.json",dict(meta,used=True))
            try:
                write_atomic(self.pointer,dict(id=ident))
            except OSError:
                write_atomic(folder/"verified.json",meta)
                raise
        else:
            write_atomic(self.pointer,dict(id=ident))
        self.root, self.active = root, ident
        return dict(id=ident,root=str(root),preferences=prefs)


def date_of(kind,row,region):
    if kind=="news":
        return day_of(row.get("published_at") or row.get("published"), region)
    if kind in ("facts","industry"):
        return availability.period_end(row.get("period"))
    return quality.day(row.get("date"))


def exchange(root, request):
    """Filtered observations, never a restorable environment or a database dump."""
    key, stamp = request.get("key"), request.get("stamp")
    start,end = data_health.validate_dates(request.get("start"), request.get("end"))
    kinds = request.get("kinds")
    if (not isinstance(key,str) or not isinstance(stamp,str) or not isinstance(kinds,list)
            or not 1<=len(kinds)<=len(KINDS) or any(k not in KINDS for k in kinds)):
        raise ValueError("請選擇研究標的與資料類型")
    path = refresh.snapshot_path(root,key,stamp)
    doc = load(path)
    asset,data = doc["asset"],doc["research"]["data"]
    region = asset["market"]
    if region+"-"+asset["symbol"]!=key:
        raise ValueError("快照與標的不符")
    signals = event_inputs.read(root,key)[0] or {}
    fund = data.get("fund") or {}
    ref = fund.get("holdings_evidence") or {}
    rows = {
        "prices":data.get("prices",[]),
        "actions":market.evidence(data).get("actions") or [],
        "facts":data.get("facts",[])+signals.get("facts",[]),
        "industry":(data.get("industry") or {}).get("series",[])+signals.get("series",[]),
        "news":data.get("events",[])+signals.get("news",[]),
        "etf":[dict(date=ref.get("event_date") or ref.get("published"),holdings=fund.get("holdings",[]),
                    evidence=ref)] if ref else [],
    }
    result = {k:[r for r in rows[k] if start<=(date_of(k,r,region) or "")<=end] for k in kinds}
    payload = dict(format="quantpilot.exchange.v1",restorable=False,notice="區間交換檔，不可用於完整復原",
                   key=key,stamp=stamp,start=start,end=end,currency=asset["currency"],data=result)
    if "prices" in kinds:
        ref = market.evidence(data)
        payload["priceEvidence"] = {k:ref.get(k) for k in ("source", "url", "obtained")}
        if isinstance(ref.get("actions"), list):
            payload["priceEvidence"]["actions"] = [a for a in ref["actions"]
                                                  if not quality.day(a.get("date")) or start <= a["date"] <= end]
    transfer_catalog.check_text(catalog.encode(payload))
    return payload
