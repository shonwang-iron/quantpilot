"""Versioned local archives. Only named QuantPilot files may cross the workspace boundary."""
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

from ..quant import catalog
from ..quant.catalog import recovery
from . import layouts, transfer_catalog as database, workspace
from .releases import RELEASES

from ..infra import migration

FORMAT = migration.FORMAT
DB = "quant_output/catalog.sqlite3"
PREFS = "browser.json"
MANIFEST = "manifest.json"
MAX_UPLOAD = 2*1024**3
MAX_TOTAL = 8*1024**3
MAX_FILE = 128*1024**2
MAX_PREFS = 4*1024**2
KEY = r"(?:TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}"
STAMP = r"[0-9]{8}T[0-9]{12}Z"
REPORT = rf"{KEY}/{STAMP}/(?:report\.json|report\.md|dashboard\.html|manual-[A-Za-z0-9_-]+\.json)"
ALLOWED = re.compile(rf"(?:last|watchlist|sources|settings|layouts)\.json|{KEY}/(?:state|industry|inputs|sources|settings|draft)\.json|{REPORT}")
PREFERENCE = re.compile(rf"qp:theme|quantpilot\.hybrid-v1|qp:modes:v1:(?:etf|stock)|qp:draft:v1:/report/{KEY}/{STAMP}")
EXCLUDED = [
    "不含環境變數、金鑰、登入憑證與私人連線設定。請在新電腦重新設定。",
    "不含快取、來源補件歷程、待續傳頁面、備份、暫存檔、其他環境與未識別檔案。缺原始證據時須按來源授權重新取得。",
    "資料僅供個人本機轉移，請核對來源使用限制，勿公開分享備份。",
]


def allowed(name):
    return (isinstance(name,str) and ".." not in name and "./" not in name and
            (name in (DB, PREFS) or name.startswith("research_output/") and
             bool(ALLOWED.fullmatch(name[len("research_output/"):]))))


def preferences(values):
    if (not isinstance(values,dict) or len(catalog.encode(values).encode())>MAX_PREFS or
            any(not PREFERENCE.fullmatch(k) or ".." in k or not isinstance(v,str) for k,v in values.items())):
        raise ValueError("瀏覽器設定名稱或大小無效")
    for key,value in values.items():
        database.check_text(value)
        if key=="qp:theme":
            if value not in ("dark","light"):
                raise ValueError("佈景設定無效")
        elif not isinstance(json.loads(value),dict):
            raise ValueError("瀏覽器範本格式錯誤")
    return values


def files(root):
    """Walk only the three expected levels. Exclude caches, other environments and backups."""
    result = {}
    def visit(folder,depth):
        for file in folder.iterdir():
            rel = file.relative_to(root).as_posix()
            if ".." in rel:
                continue
            descend = (depth==0 and re.fullmatch(KEY,file.name) or depth==1 and re.fullmatch(STAMP,file.name))
            if not descend and not ALLOWED.fullmatch(rel):
                continue
            if file.is_symlink() or file.resolve()!=file:
                raise ValueError("研究資料不可使用連結路徑")
            if descend:
                visit(file,depth+1)
            elif file.is_file():
                result["research_output/"+rel] = file
    if root.exists():
        visit(root,0)
    return result


def inventory(root):
    return {name:(file.stat().st_size,file.stat().st_mtime_ns) for name,file in files(root).items()}


def public_settings(value):
    if isinstance(value, list):
        return [public_settings(item) for item in value]
    if not isinstance(value,dict):
        return value
    result = {}
    for k,v in value.items():
        if re.search(r"key|token|password|secret|auth|cookie|header|credential|login|passwd|proxy",k,re.I):
            continue
        if isinstance(v,str) and database.SECRET.search(v):
            continue
        result[k] = public_settings(v)
    return result


def verify_reports(root):
    reports = {}
    assets = set()
    for name,file in files(root).items():
        folder = file.parent
        if not file.stat().st_size or file.stat().st_size>MAX_FILE:
            raise ValueError("研究檔案空白或過大")
        text = file.read_text(encoding="utf-8-sig")
        database.check_text(text)
        if file.name=="dashboard.html" and not text.strip():
            raise ValueError("報告頁面空白")
        if file.suffix==".json":
            obj = json.loads(text)
            if file.name!="watchlist.json" and not isinstance(obj, (dict,list)):
                raise ValueError("研究檔案格式錯誤")
            if file.name == layouts.FILE:
                layouts.collection(obj)
            if file.name=="report.json":
                if not (folder/"dashboard.html").is_file():
                    raise ValueError("缺少報告頁面")
                workspace.summary(folder)
                assets.add(folder.parent.name)
                reports[folder.parent.name,folder.name] = obj.get("manifest")
            elif file.name=="state.json" and obj.get("latest_stamp"):
                stamp = obj["latest_stamp"]
                if not re.fullmatch(STAMP,stamp) or not (folder/stamp/"report.json").is_file():
                    raise ValueError("研究狀態指向不存在的報告")
        if re.fullmatch(STAMP,folder.name) and not (folder/"report.json").is_file():
            raise ValueError("快照缺少 report.json")
    watch = workspace.watchlist(root)
    return reports,dict(reports=len(reports),assets=len(assets),watchlist=len(watch))


def space(folder, amount):
    free = shutil.disk_usage(folder).free
    if free < amount:
        raise ValueError(f"可用空間不足，需 {amount:,} 位元組，目前 {free:,} 位元組")
    return free


def export(root, destination, browser=None):
    """Take a stable snapshot under the caller's operation lock and a SQLite writer guard."""
    root = Path(root).resolve()
    before = inventory(root)
    db = catalog.path(root)
    size = sum(s for s,_ in before.values())
    if size>MAX_TOTAL or any(s>MAX_FILE for s,_ in before.values()):
        raise ValueError("資料過大，請改用分段交換檔")
    exclusions = EXCLUDED.copy()
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp).resolve()
        space(stage, 3*(db.stat().st_size if db.exists() else 0)+2*size+MAX_PREFS)
        copy = stage/DB
        copy.parent.mkdir()
        (stage/"research_output").mkdir()
        with database.consistent(root,copy):
            for name,file in files(root).items():
                target = stage/name
                target.parent.mkdir(parents=True,exist_ok=True)
                if file.name in ("sources.json","settings.json"):
                    doc = json.loads(file.read_text(encoding="utf-8-sig"))
                    cleaned = public_settings(doc)
                    if cleaned!=doc:
                        exclusions.append(name+" 已排除私人欄位，請在目的端重新設定。")
                    target.write_text(catalog.encode(cleaned),encoding="utf8")
                else:
                    shutil.copyfile(file,target)
            if before!=inventory(root):
                raise ValueError("備份期間研究資料已變更，請重試")
            created = catalog.now()
        reports, counts = verify_reports(stage/"research_output")
        counts.update(database.validate(copy,reports))
        with recovery.reader(copy) as con:
            missing = con.execute("SELECT count(*) FROM sources WHERE raw IS NULL").fetchone()[0]
        if missing:
            exclusions.append(f"{missing} 筆來源僅保留出處，原始回應未封存。請依報告連結與授權向原來源取得。")
        names = [DB,*sorted(before)]
        if browser is not None:
            (stage/PREFS).write_text(catalog.encode(preferences(browser)),encoding="utf8")
            names.append(PREFS)
        else:
            exclusions.append("未包含瀏覽器草稿、偏好和策略範本。需要時請在原瀏覽器另行勾選授權。")
        entries = [dict(path=n,size=(stage/n).stat().st_size,sha256=recovery.sha256(stage/n)) for n in names]
        manifest = dict(format=FORMAT, contracts=migration.configuration(), created=created, app=RELEASES[0]["version"], schema=recovery.VERSION,
                        counts=counts, excluded=exclusions, files=entries)
        raw = catalog.encode(manifest).encode()
        if len(raw)>16*1024**2 or len(entries)>50000 or sum(e["size"] for e in entries)>MAX_TOTAL:
            raise ValueError("備份超出可還原範圍")
        with ZipFile(destination,"w",compression=ZIP_DEFLATED,compresslevel=4) as archive:
            for n in names:
                archive.write(stage/n,n)
            archive.writestr(MANIFEST,raw)
            archive.comment = hashlib.sha256(raw).hexdigest().encode()
        if destination.tell()>MAX_UPLOAD:
            raise ValueError("壓縮備份超過 2 GiB，請分開保管資料")
    return manifest


def manifest_of(archive):
    names = archive.namelist()
    if (len(names)>50001 or len(names)!=len(set(n.casefold() for n in names))
            or MANIFEST not in names or archive.getinfo(MANIFEST).file_size>16*1024**2):
        raise ValueError("備份清單缺失、過大或檔案重複")
    for info in archive.infolist():
        if (info.orig_filename!=info.filename or info.flag_bits & 1 or info.compress_type not in (ZIP_STORED,ZIP_DEFLATED)
                or stat.S_IFMT(info.external_attr>>16) not in (0,stat.S_IFREG)
                or info.filename!=MANIFEST and not allowed(info.filename)):
            raise ValueError("備份含不允許的路徑或壓縮格式")
    raw = archive.read(MANIFEST)
    if archive.comment!=hashlib.sha256(raw).hexdigest().encode():
        raise ValueError("備份清單校驗不符")
    doc = json.loads(raw)
    migration.check(doc, {r["version"] for r in RELEASES if r["version"]})
    if (not datetime.fromisoformat(doc["created"]).tzinfo or not isinstance(doc["counts"],dict)
            or not isinstance(doc["excluded"],list) or not all(isinstance(x,str) for x in doc["excluded"])):
        raise ValueError("備份清單欄位無效")
    items = {r["path"]:r for r in doc["files"]}
    if DB not in items or len(items)!=len(doc["files"]) or set(items)!=set(names)-{MANIFEST}:
        raise ValueError("封裝檔案與清單不符")
    for n,item in items.items():
        if (type(item["size"]) is not int or item["size"]!=archive.getinfo(n).file_size or
                not 0<item["size"]<=(MAX_TOTAL if n==DB else MAX_PREFS if n==PREFS else MAX_FILE)
                or not re.fullmatch("[0-9a-f]{64}",item["sha256"])):
            raise ValueError("檔案大小或校驗欄位不符")
    total = sum(r["size"] for r in doc["files"])
    if total>MAX_TOTAL:
        raise ValueError("解壓縮資料超出限制")
    return doc,total


def check_files(archive, doc, stage=None):
    for item in doc["files"]:
        name = item["path"]
        digest = hashlib.sha256()
        size = 0
        if stage:
            (stage/name).parent.mkdir(parents=True,exist_ok=True)
        with archive.open(name) as src, ((stage/name).open("xb") if stage else nullcontext()) as out:
            for block in iter(lambda:src.read(1024*1024),b""):
                size += len(block)
                if size>item["size"]:
                    raise ValueError("超出預期檔案長度")
                digest.update(block)
                if out:
                    out.write(block)
        if (size,digest.hexdigest())!=(item["size"],item["sha256"]):
            raise ValueError("備份檔案校驗失敗")
