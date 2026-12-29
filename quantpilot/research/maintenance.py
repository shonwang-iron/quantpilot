"""Offline inventory of source evidence. Never infer a download from a report assessment."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3
import zlib

from ..quant import catalog
from ..quant.catalog import recovery
from . import decision, import_schema, quality, standard_import, transfer_catalog

DAYS = {"每日":1, "每週":7, "每月":31, "每季":92}
SHA = re.compile("[a-f0-9]{64}")
RAW_LIMIT = 16 * 1024**2


def freshness(item, now):
    days = DAYS.get(item["config"]["frequency"])
    if not days:
        return "手動，無期限"
    if not item.get("lastSuccess"):
        return "尚無通過紀錄"
    try:
        passed = datetime.fromisoformat(item["lastSuccess"])
        if passed > now:
            return "時間異常"
        return "已過期" if now >= passed + timedelta(days=days) else "期限內"
    except (TypeError, ValueError):
        return "時間異常"


def profile(item, now):
    cfg = item["config"]
    changed = item.get("observed") is not None and bool(item["headers"]) and set(item["observed"]) != set(item["headers"])
    freshness_label = freshness(item, now)
    alerts = []
    if freshness_label in ("已過期","時間異常"):
        alerts.append(freshness_label)
    if changed:
        alerts.append("格式異動")
    if any(s in item["status"] for s in ("失敗","隔離","限流")):
        alerts.append(item["status"])
    return dict(id=item["id"], name=cfg["name"], market=cfg["market"], kind=cfg["kind"],
                frequency=cfg["frequency"], freshness=freshness_label, alerts=alerts,
                status=item["status"], change=item.get("formatChange"),
                attempts=item["attempts"], successes=item["successes"], lastSuccess=item["lastSuccess"],
                fetches=item.get("fetches",0), received=item.get("received",0),
                lastReceived=item.get("lastReceived"), lastAttempt=item.get("lastAttempt"))


def columns(previous, current):
    return dict(added=sorted(current-previous), removed=sorted(previous-current))


def imports(root, profiles, refs):
    db = standard_import.database(root)
    if not db.exists():
        return []
    known = {p["id"] for p in profiles}
    by_name = {(p["name"],p["market"],p["kind"]):p["id"] for p in profiles}
    batches, prior = [], {}
    with recovery.reader(db) as con:
        for version, created, kind, name, original, payload, check, changes in con.execute(
                "SELECT version,created,kind,name,original,payload,checksum,changes FROM batches ORDER BY rowid"):
            config, rows = json.loads(original), json.loads(payload)
            if catalog.digest(rows) != check:
                raise ValueError("匯入庫校驗失敗，請先核對備份")
            source = config.get("sourceProfile") or {}
            ident = source.get("id")
            legacy = bool(source and not ident)
            if legacy:
                ident = by_name.get((source["name"],source["market"],kind))
            fields = set(config.get("mapping") or {})
            assets = sorted({standard_import.asset(row) for row in rows})
            key = (ident or source.get("name") or name, kind, tuple(assets))
            old = prior.get(key)
            prior[key] = version, fields
            edits = json.loads(changes)
            batches.append(dict(version=version, created=created, kind=import_schema.KINDS.get(kind,kind),
                                name=name, source=ident if ident in known else None, legacy=legacy, assets=assets,
                                total=len(rows), bytes=len(config["content"].encode()), hash=hashlib.sha256(config["content"].encode()).hexdigest(),
                                previous=old[0] if old else None, columns=columns(old[1],fields) if old else None,
                                changes=len(edits), examples=edits[:5], reports=refs.get(version,[])))
    return batches[::-1]


def source_catalog(root):
    """Only catalog-attested source versions can expose an archived original."""
    db = catalog.path(root)
    if db.resolve()!=db or db.is_symlink():
        raise ValueError("研究目錄不可連結至其他位置")
    datasets, copies = {}, defaultdict(set)
    frozen = 0
    if db.exists():
        with recovery.reader(db) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "frozen_inputs" in tables:
                frozen = con.execute("SELECT count(*) FROM frozen_inputs").fetchone()[0]
            if "datasets" in tables:
                for ident, raw in con.execute("SELECT id,manifest FROM datasets"):
                    data = json.loads(raw)
                    if catalog.digest(data)!=ident:
                        raise ValueError("資料集清單校驗失敗")
                    datasets[ident] = data
                    for s in data.get("sources",[]):
                        if s.get("raw"):
                            copies[s["raw"]].add(s["version"])
    return datasets, copies, frozen


def original(root, version):
    if not isinstance(version,str) or not SHA.fullmatch(version):
        raise ValueError("來源版本無效")
    db = catalog.path(root)
    if db.resolve()!=db or not db.is_file():
        raise ValueError("來源目錄不存在")
    with recovery.reader(db) as con:
        row = con.execute("""SELECT s.metadata,s.raw,o.content_zlib FROM sources s
                            JOIN objects o ON s.raw=o.id WHERE s.version=?""",(version,)).fetchone()
    if not row:
        raise ValueError("此版本未保存來源原件")
    metadata, digest, packed = row
    meta = json.loads(metadata)
    if catalog.digest(meta)!=version or meta.get("raw")!=digest:
        raise ValueError("來源版本校驗失敗")
    stream = zlib.decompressobj()
    raw = stream.decompress(packed, RAW_LIMIT+1)
    if len(raw)>RAW_LIMIT:
        raise ValueError("來源原件超過 16 MiB，請改查同版報告")
    if not stream.eof or stream.unused_data or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("原件校驗失敗")
    try:
        text = raw.decode("utf8")
    except UnicodeError:
        raise ValueError("原件不是 UTF-8 文字，請改查同版報告") from None
    transfer_catalog.check_text(text)
    return dict(version=version,hash=digest,text=text)


def report_assets(data):
    """One normalized shape per feed, not the unobserved network response schema."""
    rows = defaultdict(list)
    for name in ("prices","benchmark","monthly","multiples","facts","events"):
        for r in data.get(name) or []:
            if isinstance(r,dict):
                key = {"prices":"history"}.get(name,name)
                if name=="facts":
                    key=quality.fact_provider(r)
                elif name=="events":
                    key=quality.event_provider(r)
                rows[key].append(r)
    return {key:(len(items),{k for r in items for k in r}) for key,items in rows.items()}


def source_rows(sources):
    result = []
    for s in sources:
        url = s.get("url")
        result.append(dict(title=s.get("title") or s.get("source") or "未命名來源",
                           provider=s.get("source"), date=s.get("published"), obtained=s.get("obtained"),
                           url=url if decision.safe_url(url) and not transfer_catalog.SECRET.search(url) else None,
                           version=s.get("version"), raw=s.get("raw")))
    return result


def reports(root, datasets, entries):
    groups, refs, versions, issues = {}, defaultdict(list), [], []
    hosts = {}
    prior = {}
    for item in sorted(entries, key=lambda x:x["stamp"]):
        key, stamp = item["key"],item["stamp"]
        folder = root/key/stamp
        try:
            doc, fingerprint = decision.snapshot(folder)
            data = (doc.get("research") or {}).get("data") or {}
            identity = (doc.get("manifest") or {}).get("dataset")
            dataset = datasets.get(identity)
            if dataset and dataset.get("asset")!=key:
                raise ValueError("標的不符")
            shapes = report_assets(data)
            feeds = doc.get("quality",{}).get("sources") or []
            if any(not isinstance(feed.get(k), str) for feed in feeds for k in ("id", "name", "status")):
                raise ValueError("報告來源格式無效")
            sources = source_rows(dataset["sources"] if dataset else data.get("sources") or [])
            hashes = set(SHA.findall(catalog.encode(doc)))
            if dataset:
                hashes.update(SHA.findall(catalog.encode(dataset)))
            stats = doc.get("fetchStats", {})
            if not isinstance(stats, dict):
                raise ValueError("擷取紀錄格式異常")
            for row in stats.values():
                if (not isinstance(row, dict) or type(row.get("attempts")) is not int
                        or type(row.get("received")) is not int or not 0 <= row["received"] <= row["attempts"]
                        or (row.get("lastReceived") is not None and not isinstance(row["lastReceived"], str))):
                    raise ValueError("擷取次數異常")
        except (KeyError,AttributeError,TypeError,ValueError,OSError,RecursionError):
            issues.append(key+" / "+stamp+" 無法核對，已略過")
            continue
        ref = dict(key=key,stamp=stamp,date=doc.get("date"))
        for host, row in stats.items():
            summary = hosts.setdefault(host, dict(host=host, attempts=0, received=0, lastReceived=None, history=[]))
            summary["attempts"] += row["attempts"]
            summary["received"] += row["received"]
            if row.get("lastReceived"):
                summary["lastReceived"] = row["lastReceived"]
            summary["history"].append(dict(**ref, attempts=row["attempts"], received=row["received"]))
        for h in hashes:
            refs[h].append(ref)
        before = prior.get(key)
        if identity and not dataset:
            issues.append(key+" / "+stamp+" 找不到相符資料集，僅列報告來源")
        series = (dataset or {}).get("versions",{})
        old = before["series"] if before else {}
        changes = [dict(name=k,before=old.get(k),after=series.get(k)) for k in sorted(old.keys()|series.keys())
                   if old.get(k)!=series.get(k)] if before and old and series else []
        v = dict(**ref, dataset=identity, fingerprint=fingerprint, sources=sources, series=series,
                 previous=before["stamp"] if before else None, comparable=bool(old and series), changes=changes, checks=[])
        versions.append(v)
        prior[key]=v
        for feed in feeds:
            name, status = feed["id"],feed["status"]
            group = groups.setdefault((key,name),dict(key=key,id=name,name=feed["name"],total=0,
                                                       success=0,lastSuccess=None,history=[]))
            if status in ("已取得","部分異常","失敗","需核對","日期未知"):
                group["total"]+=1
            if status=="已取得":
                group["success"]+=1
                group["lastSuccess"]=stamp
            count, fields = shapes.get(name,(0,set()))
            last = group.get("_fields")
            change = columns(last,fields) if fields and last and fields!=last else None
            if fields:
                group["_fields"]=fields
            check = dict(**ref,name=feed["name"],status=status,impact=feed.get("impact"),
                         dataDate=feed.get("date"),count=count,change=change)
            group["history"].append(check)
            v["checks"].append(check)
    for group in groups.values():
        group.pop("_fields",None)
        group["history"].reverse()
    for host in hosts.values():
        host["history"].reverse()
    return list(groups.values()), versions[::-1], refs, issues, list(hosts.values())


def file_size(path):
    if path.is_symlink() or path.resolve()!=path:
        raise ValueError("資料目錄含重新導向，請核對路徑")
    return path.stat().st_size if path.is_file() else 0


def storage(root, entries):
    """Count files in this environment only. Nested restored environments are separate."""
    folder = catalog.path(root).parent
    groups = {"研究報告":0,"研究目錄與匯入庫":0,"任務與暫存":0,"目錄備份":0}
    for entry in entries:
        path = root/entry["key"]/entry["stamp"]
        groups["研究報告"] += sum(file_size(p) for p in path.iterdir() if p.is_file() and not p.is_symlink())
    for db in (catalog.path(root),standard_import.database(root)):
        for suffix in ("","-wal","-shm","-journal"):
            groups["研究目錄與匯入庫"] += file_size(db.with_name(db.name+suffix))
    for name, label in (("data_tasks","任務與暫存"),("backups","目錄備份")):
        directory = folder/name
        if directory.resolve()!=directory:
            raise ValueError("資料目錄不可重新導向")
        if directory.is_dir():
            for path in directory.iterdir():
                if path.resolve()!=path or path.is_symlink():
                    continue
                if path.is_file():
                    groups[label]+=file_size(path)
                elif name=="data_tasks" and path.is_dir():
                    groups[label]+=sum(file_size(p) for p in path.iterdir() if p.is_file() and not p.is_symlink())
    return groups


def verify_backups(root):
    folder = catalog.path(root).parent/"backups"
    if folder.resolve()!=folder:
        raise ValueError("備份路徑無效")
    results = []
    files = set(folder.glob("catalog-*.sqlite3"))
    files.update(p.with_suffix(".sqlite3") for p in folder.glob("catalog-*.json"))
    for path in sorted(files,reverse=True):
        try:
            meta = path.with_suffix(".json")
            if path.resolve()!=path or meta.resolve()!=meta or not path.is_file() or not meta.is_file():
                raise ValueError
            recovery.verify(path)
            status = "通過"
        except (ValueError,TypeError,OSError,sqlite3.Error):
            status = "缺件或校驗失敗"
        results.append(dict(file=path.name,status=status))
    return dict(backups=results)


def inventory(root, entries, manager):
    datasets, copies, frozen = source_catalog(root)
    groups, versions, refs, issues, hosts = reports(root,datasets,entries)
    now = datetime.now(timezone.utc)
    profiles = [profile(item,now) for item in manager.load()["sources"].values()]
    batches = imports(root,profiles,refs)
    hashes = defaultdict(list)
    for batch in batches:
        hashes[batch["hash"]].append(batch["version"])
    duplicate = []
    for kind, table in (("封存來源", copies), ("匯入原件", hashes)):
        for h, ids in table.items():
            if len(ids) > 1:
                linked = {(r["key"], r["stamp"]): r for digest in [h, *sorted(ids)] for r in refs.get(digest, [])}
                duplicate.append(dict(kind=kind, hash=h, versions=sorted(ids), reports=list(linked.values())))
    from ..application.health import sources
    return dict(anonymousSources=sources(profiles,groups,hosts),asof=now.isoformat(),profiles=profiles,groups=groups,versions=versions,batches=batches,
                hosts=hosts,sizes=storage(root,entries),frozen=frozen,duplicates=duplicate,issues=issues)
