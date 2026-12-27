"""Explicit, expiring cleanup of redundant completed import comparison inputs only."""
from collections import defaultdict
import secrets
import time

from ..quant import catalog
from ..quant.catalog import recovery
from . import data_tasks, maintenance, transfer


def checked_input(center, ident, index, expected):
    path = center.folder(ident) / f"{index}.input"
    if path.is_symlink() or path.resolve()!=path or not path.is_file() or path.stat().st_nlink!=1:
        raise ValueError("暫存路徑無效")
    doc = transfer.load(path)
    if doc.get("format")!="quantpilot.exchange.v1" or catalog.digest(doc)!=expected:
        raise ValueError("交換檔校驗失敗")
    return path


def candidates(center, entries):
    """No path is accepted from the client. Retain one independently verified copy."""
    base = center.base
    if base.is_symlink() or base.resolve()!=base:
        raise ValueError("暫存根目錄無效")
    copies = defaultdict(list)
    if not base.is_dir():
        return []
    for folder in sorted(base.iterdir()):
        if not data_tasks.ID.fullmatch(folder.name) or folder.is_symlink() or folder.resolve()!=folder:
            continue
        try:
            job = center.read(folder.name)
            if (job["kind"]!="import" or job["state"]!="completed" or job.get("archived")
                    or job.get("error") or any(r["outcome"]=="failed" for r in job["items"])):
                continue
            for i,row in enumerate(job["items"]):
                if row["outcome"]!="skipped" or row.get("archived"):
                    continue
                digest = row["inputHash"]
                if not (folder/f"{i}.input").exists():
                    continue
                path = checked_input(center,folder.name,i,digest)
                result = center.result(job,i)
                if result["candidates"] or result["conflicts"] or not result["skipped"]:
                    continue
                copies[digest,recovery.sha256(path)].append(dict(task=folder.name,index=i,bytes=path.stat().st_size,
                    source=row["source"],digest=digest,result=row["digest"],created=job["created"]))
        except (KeyError,ValueError,OSError,TypeError,AttributeError):
            continue
    if not any(len(group)>1 for group in copies.values()):
        return []
    # An unreadable report or catalog invalidates the preview instead of assuming no reference.
    datasets, raw, _ = maintenance.source_catalog(center.root)
    _, _, refs, errors, _ = maintenance.reports(center.root,datasets,entries)
    if errors:
        raise ValueError("部分報告無法核對引用，暫停清理")
    targets = []
    for (digest, checksum), group in copies.items():
        if len(group)<2 or digest in refs or digest in raw or checksum in refs or checksum in raw:
            continue
        keep, *extra = sorted(group,key=lambda x:(x["created"],x["task"],x["index"]))
        targets.extend(dict(row,hash=checksum,keepTask=keep["task"],keepIndex=keep["index"]) for row in extra)
    return targets


class Cleanup:
    def __init__(self):
        self.pending = None

    def exchange(self, center, entries, data):
        with center.lock:
            if center.running():
                raise ValueError("請先等待資料任務結束")
            if data["op"]=="preview":
                self.pending = None
                rows = candidates(center,entries)
                token = secrets.token_hex(24) if rows else None
                if rows:
                    self.pending = (token,time.monotonic()+300,center.root,catalog.digest(rows))
                return dict(token=token,rows=rows,bytes=sum(r["bytes"] for r in rows))
            if (data["op"]!="clean" or not self.pending or data.get("confirm") is not True
                    or data.get("token")!=self.pending[0] or set(data)!={"op","confirm","token"}):
                raise ValueError("請先預覽並明確確認這一批清理清單")
            _, expires, root, expected = self.pending
            self.pending = None
            if time.monotonic()>=expires or root!=center.root:
                raise ValueError("預覽已過期或切換環境，請重新預覽")
            rows = candidates(center,entries)
            if catalog.digest(rows)!=expected:
                raise ValueError("暫存或引用已改變，請重新預覽")
            count = size = 0
            for row in rows:
                try:
                    path = checked_input(center,row["task"],row["index"],row["digest"])
                    keeper = checked_input(center,row["keepTask"],row["keepIndex"],row["digest"])
                    if recovery.sha256(keeper)!=row["hash"] or recovery.sha256(path)!=row["hash"]:
                        break
                    path.unlink()
                    count += 1
                    size += row["bytes"]
                except (OSError,ValueError):
                    break
            return dict(removed=count,bytes=size,remaining=len(rows)-count)
