"""Durable, single-worker local tasks. A verified file is the smallest checkpoint."""
from collections import Counter
from copy import deepcopy
import errno
import re
import threading
import time
import uuid

from ..quant import catalog
from ..application import jobs as job_files
from ..infra import policy
from . import gap_repair, task_steps, transfer, transfer_catalog

LIMIT = 32 * 1024**2
OUTCOMES = ("success", "skipped", "conflict", "failed")
RETRIES = 2
ID = re.compile("[a-f0-9]{32}")


class Stopped(Exception):
    pass


def summary(job):
    rows = job["items"]
    counts = Counter(r["outcome"] for r in rows)
    known = [r["gaps"] for r in rows if r.get("gaps") is not None]
    return dict(id=job["id"], state=job["state"], kind=job["kind"], created=job["created"],
                seconds=sum(r.get("elapsed",0) for r in rows), retries=sum(r.get("retries",0) for r in rows),
                retryLimit=RETRIES, total=job["total"], done=sum(counts[k] for k in OUTCOMES),
                counts={k:counts[k] for k in OUTCOMES}, gaps=sum(known) if known else None,
                unknown=len(rows)-len(known), error=job.get("error", ""))


def prepare(folder, data):
    kind = "import" if data["op"] == "import" else "health"
    items, options = data.get("items"), data.get("options", {})
    if (not isinstance(items, list) or not 1 <= len(items) <= 200
            or not all(isinstance(i, dict) for i in items)
            or not isinstance(options, dict) or len(catalog.encode(options)) > 16384):
        raise ValueError("每批請選擇 1 至 200 個項目並核對健檢條件")
    transfer_catalog.check_text(catalog.encode(options))
    if kind == "import" and sum(len(str(x.get("content", "")).encode()) for x in items) > 16*1024**2:
        raise ValueError("每批交換檔上限 16 MiB")
    rows = []
    for i, item in enumerate(items):
        if kind == "import":
            row = task_steps.stage_input(folder, i, item)
        else:
            key, stamp = item.get("key"), item.get("stamp")
            if (not isinstance(key, str) or not 0 < len(key) <= 40
                    or stamp is not None and (not isinstance(stamp, str) or len(stamp) > 24)):
                raise ValueError("請核對標的與快照")
            transfer_catalog.check_text(key)
            row = dict(key=key, stamp=stamp, source="本機研究快照")
        rows.append(dict(row, stage="掃描", outcome=None, records=0, retries=0, elapsed=0, error=""))
    return dict(id=folder.name, kind=kind, state="running", created=catalog.now(), total=None,
                options=options, items=rows, events=[])


class TaskCenter:
    def __init__(self, root):
        self.root = root
        self.base = catalog.path(root).parent / "data_tasks"
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.current = self.worker = None
        self.started = None

    def folder(self, ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            raise ValueError("任務編號無效")
        path = self.base / ident
        if path.resolve() != path:
            raise ValueError("任務目錄無效")
        return path

    def running(self):
        with self.lock:
            return self.current is not None

    def close(self):
        with self.lock:
            if self.current:
                self.stop.set()
                worker = self.worker
            else:
                return
        worker.join()

    def save(self, job):
        transfer.write_atomic(self.folder(job["id"]) / "task.json", job)

    def read(self, ident):
        if self.current and self.current["id"] == ident:
            return self.current
        folder = self.folder(ident)
        try:
            job = transfer.load(folder / "task.json")
            if job["id"] != ident or not isinstance(job["items"], list) or len(job["items"]) > 200:
                raise ValueError
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ValueError("任務不存在或紀錄損壞，請核對編號與環境") from exc
        if job["state"] in ("running", "pausing", "cancelling"):
            job["state"] = "cancelled" if job["state"] == "cancelling" else "interrupted"
        return job

    def view(self, job):
        rows = deepcopy(job["items"])
        if job is self.current and self.started:
            i, start = self.started
            rows[i]["elapsed"] += time.monotonic()-start
        return dict(summary(job), items=rows, public=job["kind"] == "repair" and job["options"]["public"],
                    elapsed=sum(r["elapsed"] for r in rows))

    def result(self, job, i):
        if type(i) is not int or not 0 <= i < len(job["items"]):
            raise ValueError("請選擇任務項目")
        row = job["items"][i]
        if not row.get("digest"):
            raise ValueError("尚未完成重驗")
        result = transfer.load(self.folder(job["id"]) / f"{i}.json")
        if catalog.digest(result) != row["digest"]:
            raise ValueError("暫存校驗失敗，請重新建立任務")
        return result

    def repair(self, folder, data):
        parent = self.read(data.get("id"))
        if parent["kind"] != "health":
            raise ValueError("請先選擇健檢結果")
        result = self.result(parent, data.get("index"))
        plan = result.get("repair")
        if not plan or plan["fingerprint"] != data.get("fingerprint"):
            raise ValueError("缺少相符的補件範圍，請重新健檢")
        public = data.get("public") is True
        if public and data.get("confirmPublic") is not True:
            raise ValueError("連網補取公開區間前請另行確認")
        items = data.get("files", [])
        if (not isinstance(items, list) or len(items)>20 or not all(isinstance(x,dict) for x in items)
                or sum(len(str(x.get("content","")).encode()) for x in items)>16*1024**2):
            raise ValueError("每批補件上限 20 檔、合計 16 MiB")
        files = []
        for i, item in enumerate(items):
            staged = task_steps.stage_input(folder, i, item, repair=True)
            if staged.get("invalid"):
                raise ValueError(staged["invalid"])
            files.append(staged)
        key, stamp = result["key"], result["stamp"]
        request = dict(parent["options"], key=key, stamp=stamp)
        job = prepare(folder, dict(op="start", items=[dict(key=key, stamp=stamp)]))
        job.update(kind="repair", options=dict(plan=plan, files=files, public=public, request=request,
                                               parent=parent["id"], index=data["index"]))
        job["items"][0].update(source="本機快照"+(f"、指定 {len(files)} 檔" if files else "")+
                               ("、Yahoo Finance" if public else ""), start=plan["start"], end=plan["end"])
        return job

    def exchange(self, data, *, identity=None, action=None):
        with self.lock:
            op = data.get("op")
            if op == "list":
                jobs = []
                if self.base.resolve() != self.base:
                    raise ValueError("任務目錄無效")
                paths = (p for p in self.base.iterdir() if ID.fullmatch(p.name) and p.resolve() == p) if self.base.exists() else ()
                for path in sorted(paths, key=lambda p:p.stat().st_mtime_ns, reverse=True):
                    if len(jobs) == 50:
                        break
                    try:
                        jobs.append(summary(self.read(path.name)))
                    except (ValueError, KeyError, TypeError, OSError):
                        continue
                return dict(jobs=jobs)
            if op in ("start", "import", "repair"):
                if self.current:
                    raise ValueError("已有執行中任務，請先暫停或等待結束")
                folder = self.folder(identity[0] if identity else uuid.uuid4().hex)
                folder.mkdir(parents=True)
                try:
                    job = self.repair(folder, data) if op == "repair" else prepare(folder, data)
                except Exception:
                    for path in folder.glob("*.input"):
                        path.unlink()
                    folder.rmdir()
                    raise
                if identity:
                    job["requestDigest"] = identity[1]
                return self.launch(job, op)
            job = self.read(data.get("id"))
            if action:
                job.setdefault("actions", []).append(action)
            if op == "status":
                return self.view(job)
            if op == "result":
                return self.result(job, data.get("index"))
            if op == "template":
                result = self.result(job, data.get("index"))
                if job["kind"] != "health" or not result.get("repair"):
                    raise ValueError("請先選擇有日線缺口的健檢")
                return gap_repair.template(result, result["repair"]["days"])
            if op == "log":
                view = self.view(job)
                for r in view["items"]:
                    for key in ("digest", "inputHash", "invalid"):
                        r.pop(key, None)
                return dict(view, events=deepcopy(job["events"]))
            if op in ("pause", "cancel") and job is self.current and job["state"] == "running":
                job["state"] = "pausing" if op == "pause" else "cancelling"
                self.save(job)
                self.stop.set()
                return self.view(job)
            if op == "cancel" and job["state"] in ("paused", "interrupted"):
                job["state"] = "cancelled"
                folder = self.folder(job["id"])
                job_files.cleanup(folder, job)
                (folder / "pages.pending").unlink(missing_ok=True)
                self.event(job, "cancelled")
                self.save(job)
                return self.view(job)
            if self.current:
                raise ValueError("請先等待執行中任務停止")
            if (op in ("resume","retry") and job["kind"] == "repair" and job["options"]["public"]
                    and data.get("confirmPublic") is not True):
                raise ValueError("公開來源續傳或重試前請再次確認連網")
            if op == "resume" and job["state"] in ("paused", "interrupted", "cancelled"):
                return self.launch(job, op)
            if op == "retry" and job["state"] == "completed":
                failed = [r for r in job["items"] if r["outcome"] == "failed" and r["retries"] < RETRIES]
                if failed:
                    for r in failed:
                        r.pop("retryAfter", None)
                        r.update(outcome=None, error="", stage="掃描", retries=r["retries"]+1)
                    return self.launch(job, op)
            raise ValueError("目前狀態無法執行此操作，或已達重試上限")

    def launch(self, job, op):
        if op in ("resume", "retry"):
            job_files.cleanup(self.folder(job["id"]), job)
        job.update(state="running", error="")
        self.event(job, op)
        self.save(job)
        self.current = job
        self.stop.clear()
        self.worker = threading.Thread(target=self.run, args=(job,), daemon=True)
        try:
            self.worker.start()
        except RuntimeError as exc:
            self.current = None
            raise ValueError("無法啟動任務，請稍後按編號續傳") from exc
        return self.view(job)

    @staticmethod
    def event(job, stage, index=None, **info):
        job["events"].append(dict(time=catalog.now(), index=index, stage=stage, **info))

    def step(self, job, i, stage, **info):
        with self.lock:
            if self.stop.is_set():
                raise Stopped
            job["items"][i].update(info, stage=stage)
            self.event(job, stage, i)

    def process(self, job, i):
        def step(stage, **info):
            self.step(job, i, stage, **info)

        folder = self.folder(job["id"])
        row = job["items"][i]
        step("讀取本機檔案", error="")
        if row.get("invalid"):
            raise ValueError(row["invalid"])
        if job["kind"] == "repair":
            result, info, verify = gap_repair.process(self.root, folder, job["options"], step)
            result.update(parent=job["options"]["parent"], index=job["options"]["index"])
        elif job["kind"] == "health":
            result, info, verify = task_steps.health(self.root, row, job["options"], step)
        else:
            result, info, verify = task_steps.compare(self.root, row, folder / f"{i}.input", step)
        step("另存")
        digest = catalog.digest(result)
        path = folder / f"{i}.json"
        transfer.write_atomic(path, result)
        step("重驗")
        if catalog.digest(transfer.load(path)) != digest:
            raise ValueError("暫存重驗失敗")
        if job["kind"] == "repair":
            # The worker performs the final write under the same lock as cancellation.
            return dict(info, digest=digest, commit=verify())
        verify()
        return dict(info, digest=digest)

    def attempt(self, job, i):
        row = job["items"][i]
        while True:
            try:
                return self.process(job, i)
            except Stopped:
                raise
            except policy.RateLimited as exc:
                return dict(outcome="failed", error=str(exc), retryAfter=exc.delay)
            except OSError as exc:
                if (exc.errno in (errno.EAGAIN, errno.EBUSY) or getattr(exc, "winerror", None) in (32, 33)
                        or (row["stage"] == "讀取公開區間" and isinstance(exc, (TimeoutError, ConnectionError)))) and row["retries"] < RETRIES:
                    wait = 2**row["retries"]
                    self.step(job, i, "等待重試", retries=row["retries"]+1, error=f"來源忙碌，等待 {wait} 秒")
                    with self.lock:
                        self.save(job)
                    if self.stop.wait(wait):
                        raise Stopped
                    continue
                message = ("公開來源無法讀取，請核對連線或改用離線補件" if row["stage"] == "讀取公開區間"
                           else "檔案忙碌或無法讀寫，請核對權限與可用空間")
            except ValueError as exc:
                message = str(exc)[:240]
            except Exception:
                message = "資料格式異常，請檢查來源、日期與欄位"
            return dict(outcome="failed", error=message)

    def run(self, job):
        try:
            with self.lock:
                job["total"] = len(job["items"])
                self.event(job, "掃描")
            for i, row in enumerate(job["items"]):
                if self.stop.is_set():
                    raise Stopped
                if row["outcome"]:
                    # A missing checkpoint must not silently survive a restart as a success.
                    if row["outcome"] != "failed":
                        try:
                            self.result(job, i)
                        except (ValueError, OSError):
                            with self.lock:
                                row.pop("digest", None)
                                row.update(outcome="failed", gaps=None, error="暫存已遺失或損壞，請重試此項")
                                self.event(job, "failed", i, error=row["error"])
                                self.save(job)
                    continue
                with self.lock:
                    self.started = i, time.monotonic()
                info = self.attempt(job, i)
                with self.lock:
                    if self.stop.is_set():
                        raise Stopped
                    commit = info.pop("commit", None)
                    if commit:
                        try:
                            commit()
                        except (ValueError, OSError) as exc:
                            info = dict(outcome="failed", error=str(exc)[:240])
                    row["elapsed"] += time.monotonic()-self.started[1]
                    self.started = None
                    row.update(info)
                    self.event(job, row["outcome"], i, error=row["error"], retries=row["retries"])
                    self.save(job)
        except Stopped:
            pass
        except Exception:
            with self.lock:
                job["error"] = "無法保存進度，請核對本機空間與權限後續傳"
        finally:
            with self.lock:
                if self.started:
                    i, start = self.started
                    job["items"][i]["elapsed"] += time.monotonic()-start
                    self.started = None
                if job["error"]:
                    job["state"] = "interrupted"
                elif all(row["outcome"] for row in job["items"]):
                    job["state"] = "completed"
                elif job["state"] == "cancelling":
                    job["state"] = "cancelled"
                else:
                    job["state"] = "paused" if job["state"] == "pausing" else "interrupted"
                self.event(job, job["state"])
                try:
                    job_files.cleanup(self.folder(job["id"]), job)
                    if job["state"] == "cancelled" or all(r["outcome"] and r["outcome"] != "failed" for r in job["items"]):
                        (self.folder(job["id"]) / "pages.pending").unlink(missing_ok=True)
                    self.save(job)
                except OSError:
                    # The previous atomic manifest stays recoverable as interrupted.
                    pass
                finally:
                    self.current = None
