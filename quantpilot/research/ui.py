"""Local research control panel. Run with python -m quantpilot.research.ui."""

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
import zipfile
import zlib
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import academy, academy_cases, academy_tutor, analytics, backtests, completion, data_health, decision, events, history, industry, lab, manual, quality, refresh, render, tracking, workspace
from . import data_tasks, maintenance, paper, portable, source_manager, standard_import, task_cleanup, transfer, universe, updates
from ..quant.catalog import path as catalog_path, recovery
from ..api.v2 import LocalAPI
from ..infra import policy
from .cli import approve
from .thesis import latest_stamp
from . import tutorials
from .ui_bundle import Bundle, FILES, PORT, existing_service


KEY = re.compile(r"(?:TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}\Z")
STAMP = re.compile(r"\d{8}T\d{12}Z\Z")
RESTART = 75


def safe_path(root, key, stamp=None):
    if not KEY.fullmatch(key) or ".." in key or (stamp is not None and not STAMP.fullmatch(stamp)):
        raise ValueError("研究路徑無效")
    path = (root / key / stamp if stamp else root / key).resolve()
    if not path.is_relative_to(root):
        raise ValueError("研究路徑超出資料夾")
    return path


def read_object(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


class Jobs:
    """One interactive job at a time, with bounded output and cancellation."""

    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.process = None
        self.phase = "idle"
        self.query = ""
        self.lines = deque(maxlen=300)
        self.started = None
        self.elapsed = 0
        self.cancelled = False
        self.tasks = []
        self.revision = 0

    def status(self):
        with self.lock:
            elapsed = time.monotonic() - self.started if self.phase == "running" else self.elapsed
            return {"tasks": [dict(t) for t in self.tasks], "revision": self.revision,
                    "phase": self.phase, "query": self.query, "lines": list(self.lines),
                    "elapsed": round(elapsed, 1), "ai_available": bool(os.getenv("OPENAI_API_KEY"))}

    def start(self, query, use_ai, months=None):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 80 or any(ord(c) < 32 for c in query):
            raise ValueError("請輸入有效的股票名稱或代號")
        self._start([query.strip()], use_ai, months=months)

    def batch(self, values, use_ai, months=None):
        if not isinstance(values, list) or not values:
            raise ValueError("請選擇要更新的代號")
        queries = list(dict.fromkeys(workspace.symbol(v) for v in values))
        self._start(queries, use_ai, months=months)

    def repair(self, data):
        key, stamp, day, approval = (data.get(k) for k in ("key", "stamp", "date", "approval"))
        if not (all(isinstance(v, str) for v in (key, stamp, day, approval))
                and quality.day(day) == day and re.fullmatch("[a-f0-9]{64}", approval)):
            raise ValueError("補取預覽參數無效")
        refresh.snapshot_path(self.root, key, stamp)
        self._start([key], False, ("repair", stamp, day, approval))

    def retry(self, data):
        key, stamp, source = (data.get(field) for field in ("key", "stamp", "source"))
        if not all(isinstance(x, str) for x in (key, stamp, source)) or source not in quality.SOURCES:
            raise ValueError("重試參數無效")
        path = refresh.snapshot_path(self.root, key, stamp)
        report = read_object(path)
        asset = report.get("asset") or {}
        if not isinstance(report.get("research", {}).get("data"), dict):
            raise ValueError("快照缺少原始資料，請重新研究")
        if asset.get("market", "") + "-" + asset.get("symbol", "") != key or source not in quality.available(asset):
            raise ValueError("此研究不支援指定來源")
        self._start([key], False, (source, stamp))

    def _start(self, queries, use_ai, retry=None, months=None):
        if months is not None and (type(months) is not int or months not in (3, 12, 36)):
            raise ValueError("評分期限應為 3、12 或 36 個月")
        if not isinstance(use_ai, bool):
            raise ValueError("AI 設定無效")
        if use_ai and not os.getenv("OPENAI_API_KEY"):
            raise ValueError("尚未設定 OPENAI_API_KEY")
        with self.lock:
            if self.phase == "running":
                raise ValueError("已有研究正在執行")
            self.query, self.phase, self.cancelled = queries[0], "running", False
            self.started, self.elapsed = time.monotonic(), 0
            self.tasks = [{"query": q, "state": "waiting"} for q in queries]
            self.lines.clear()
            threading.Thread(target=self._run, args=(use_ai, retry, months), daemon=True).start()

    def _run(self, use_ai, retry=None, months=None):
        args = [sys.executable, "-u", "-m", "quantpilot.research", "--output", str(self.root)]
        if months is not None:
            args.extend(["--score-months", str(months)])
        if not use_ai:
            args.append("--no-ai")
        if retry and retry[0] == "repair":
            args.extend(["--from-stamp", retry[1], "--apply-history", *retry[2:]])
        elif retry:
            args.extend(["--retry-source", retry[0], "--from-stamp", retry[1]])
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        if not use_ai:
            env.pop("OPENAI_API_KEY", None)
        for i, task in enumerate(self.tasks, 1):
            with self.lock:
                if self.cancelled:
                    break
                task["state"] = "running"
                self.query = task["query"]
                self.lines.append(f"[{i}/{len(self.tasks)}] 開始研究")
            try:
                with self.lock:
                    if self.cancelled:
                        break
                    self.process = process = subprocess.Popen(
                        args + ["--", self.query], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", env=env,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                with process.stdout:
                    for line in process.stdout:
                        with self.lock:
                            if message := policy.progress(line):
                                self.lines.append(message)
                            if line.startswith("部分來源無法取得"):
                                task["limited"] = True
                code = process.wait()
            except (OSError, ValueError):
                code = -1
                with self.lock:
                    self.lines.append("研究子程序無法啟動或讀取")
                    if self.process is not None and self.process.poll() is None:
                        self.process.kill()
                        self.process.wait()
            with self.lock:
                self.process = None
                task["state"] = "cancelled" if self.cancelled else "failed" if code else "done"
                if code and not self.cancelled:
                    self.lines.append(f"研究失敗，結束碼 {code}")
                self.revision += 1
        with self.lock:
            for task in self.tasks:
                if task["state"] in ("waiting", "running"):
                    task["state"] = "cancelled"
            failed = sum(t["state"] == "failed" for t in self.tasks)
            self.elapsed = time.monotonic() - self.started
            self.phase = ("cancelled" if self.cancelled else "failed" if failed == len(self.tasks)
                          else "partial" if failed else "done")
            self.lines.append({"cancelled": "研究已停止。", "done": "研究完成。",
                               "partial": "部分研究失敗。", "failed": "研究失敗。"}[self.phase])
            self.revision += 1

    def cancel(self):
        with self.lock:
            if self.phase != "running" or self.cancelled:
                raise ValueError("目前沒有執行中的研究")
            self.cancelled = True
            process = self.process
            self.lines.append("正在停止研究…")
            if process is None:
                return
            try:
                process.terminate()
            except ProcessLookupError:
                pass

        def reap():
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()

        threading.Thread(target=reap, daemon=True).start()


def maintenance_entries(root):
    """Include incomplete snapshots so missing files never imply no references."""
    entries = []
    if root.exists():
        for folder in root.iterdir():
            if not KEY.fullmatch(folder.name) or ".." in folder.name or not folder.is_dir():
                continue
            if safe_path(root, folder.name) != folder:
                raise ValueError("研究目錄不可重新導向")
            for snapshot in folder.iterdir():
                if not STAMP.fullmatch(snapshot.name) or not snapshot.is_dir():
                    continue
                if safe_path(root, folder.name, snapshot.name) != snapshot:
                    raise ValueError("快照目錄不可重新導向")
                entries.append(dict(key=folder.name, stamp=snapshot.name))
    return entries


def reports(root):
    if not root.exists():
        return []
    entries = []
    for directory in root.iterdir():
        try:
            key = directory.name
            folder = safe_path(root, key)
            if folder != directory or not folder.is_dir():
                continue
            state = read_object(folder / "state.json")
            pending = state.get("pending") or {}
            for snapshot in folder.iterdir():
                if not STAMP.fullmatch(snapshot.name):
                    continue
                path = safe_path(root, key, snapshot.name)
                if path == snapshot and (path / "dashboard.html").is_file() and (path / "report.json").is_file():
                    entries.append({"key": key, "stamp": snapshot.name,
                                    "has_manual": any(path.glob("manual-*.json")),
                                    "url": "/report/" + key + "/" + snapshot.name,
                                    "pending": {"id": pending.get("id"), "thesis": pending.get("thesis"),
                                                "status": pending.get("status"), "events": pending.get("events", [])}
                                    if pending else None})
        except (ValueError, OSError):
            continue
    entries.sort(key=lambda item: item["stamp"], reverse=True)
    latest = {}
    for item in entries:
        key = item["key"]
        if key not in latest:
            try:
                view = workspace.summary(root / key / item["stamp"])
                latest[key] = {k: view[k] for k in ("name", "type", "currency", "price", "quoteDate")}
            except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError):
                latest[key] = {}
            item["latest"] = latest[key]
        else:
            item["pending"] = None
        item["name"] = latest[key].get("name", key)
    return entries


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, root):
        super().__init__(address, Handler)
        self.environments = transfer.Environments(root)
        self.root = self.environments.root
        self.data_tasks = data_tasks.TaskCenter(self.root)
        self.sources = source_manager.SourceManager(self.root)
        self.cleanup = task_cleanup.Cleanup()
        self.classroom = academy_cases.Classroom()
        self.source_lock = threading.Lock()
        self.update_lock = threading.Lock()
        self.tutor_lock = threading.Lock()
        self.jobs = Jobs(self.root)
        self.backtests = backtests.Jobs(self.root)
        self.token = secrets.token_urlsafe(32)
        self.operation_lock = threading.Lock()
        self.lab_lock = threading.Lock()
        self.restart_requested = False
        self.api_v2 = LocalAPI(self)
        try:
            self.bundle = Bundle(self.token, self.environments.active)
        except Exception:
            self.server_close()
            raise

    def server_close(self):
        if hasattr(self, "data_tasks"):
            self.data_tasks.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host", "").lower() in {"127.0.0.1:" + str(port), "localhost:" + str(port)}

    def send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if content_type.startswith("text/html") and self.path.startswith("/report/"):
            # Portable reports may contain inline scripts. Keep them outside the control panel origin.
            self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-modals allow-popups; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; frame-ancestors 'none'")
        elif content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # A tab can close or reload while the response is being written.
            self.close_connection = True

    def json(self, status, data):
        self.send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path.startswith("/api/v2/"):
            return self.json(*self.server.api_v2.handle(self, self.path))
        if not self.allowed_host():
            return self.json(403, {"error": "主機不允許"})
        path = urlsplit(self.path).path
        try:
            if path.startswith("/tutorials/"):
                return tutorials.serve(self, path)
            if path == "/favicon.ico":
                return self.send(204, b"", "image/x-icon")
            if path == "/api/status":
                return self.json(200, dict(self.server.jobs.status(), service=self.server.bundle.status()))
            if path == "/api/version":
                # Boot/reconnect only need the immutable identity of the active worker.
                if urlsplit(self.path).query == "mode=identity":
                    return self.json(200, self.server.bundle.info)
                return self.json(200, self.server.bundle.status(refresh=True))
            if path == "/api/reports":
                return self.json(200, reports(self.server.root))
            if path == "/api/watchlist":
                return self.json(200, workspace.watchlist(self.server.root))
            if path == "/" or path[1:] in FILES:
                bundle = self.server.bundle
                query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if "v" in query and query["v"] != [bundle.info["build"]]:
                    return self.json(409, {"error": "介面版本已變更，請重新載入"})
                name = "ui.html" if path == "/" else path[1:]
                return self.send(200, bundle.files[name], FILES[name] + "; charset=utf-8")
            parts = path.split("/")
            if len(parts) == 5 and parts[1] == "api" and parts[2] in ("snapshot", "series", "analytics", "quant", "portfolio", "decision"):
                folder = safe_path(self.server.root, parts[3], parts[4])
                if folder != self.server.root / parts[3] / parts[4]:
                    raise ValueError("報告路徑無效")
                try:
                    if parts[2] == "decision":
                        state_path = folder.parent / "state.json"
                        if state_path.is_symlink():
                            raise ValueError("研究狀態路徑無效")
                        latest = latest_stamp(folder.parent)
                        return self.json(200, decision.view(folder, read_object(state_path), latest))
                    if parts[2] == "portfolio":
                        args = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=12)
                        if set(args) - {"peer", "weight"}:
                            raise ValueError("組合試算參數無效")
                        weights = [float(v) for v in args["weight"]] if "weight" in args else None
                        return self.json(200, workspace.portfolio_view(folder, args.get("peer", []), weights))
                    if parts[2] in ("analytics", "quant"):
                        file = folder / "report.json"
                        if file.resolve() != file or not (folder / "dashboard.html").is_file():
                            raise ValueError("報告路徑無效")
                        doc = read_object(file)
                        if doc["asset"]["market"]+"-"+doc["asset"]["symbol"] != parts[3]:
                            raise ValueError("報告代號不符")
                        return self.json(200, workspace.quant_view(doc) if parts[2] == "quant" else analytics.build(doc, self.server.root))
                    if parts[2] == "series":
                        args = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                        months = int(args.get("months", ["3"])[0])
                        return self.json(200, workspace.series(folder, months, args.get("basis", ["close"])[0],
                                                              args.get("peer", [""])[0], args.get("sector", [""])[0]))
                    return self.json(200, workspace.summary(folder))
                except (OSError, KeyError, IndexError, TypeError, AttributeError) as exc:
                    raise ValueError("報告資料不完整") from exc
            if len(parts) == 4 and parts[1] == "report":
                file = (safe_path(self.server.root, parts[2], parts[3]) / "dashboard.html").resolve()
                if file.is_relative_to(self.server.root) and file.is_file():
                    page = render.reader(file.read_text(encoding="utf-8")).encode("utf-8")
                    page = manual.with_notes(page, file.parent)
                    return self.send(200, page, "text/html; charset=utf-8")
        except (ValueError, OSError) as exc:
            return self.json(400, {"error": str(exc)})
        self.json(404, {"error": "找不到頁面"})

    def maintain(self, data):
        server = self.server
        op = data.get("op")
        if (server.source_lock.locked() or server.data_tasks.running() or server.backtests.running()
                or server.jobs.status()["phase"]=="running" or server.lab_lock.locked()):
            raise ValueError("請先等待研究、來源、回測及資料任務完成")
        try:
            if op=="verify":
                return maintenance.verify_backups(server.root)
            if op=="raw":
                return maintenance.original(server.root,data.get("version"))
            entries = maintenance_entries(server.root)
            if op=="inventory":
                return maintenance.inventory(server.root,entries,server.sources)
            if op in ("preview","clean"):
                return server.cleanup.exchange(server.data_tasks,entries,data)
        except (sqlite3.Error,KeyError,IndexError,AttributeError,zlib.error,TypeError) as exc:
            raise ValueError("無法核對本機版本或來源原件，請檢查資料完整性") from exc
        raise ValueError("不支援的資料維護操作")

    def transfer(self, data):
        server = self.server
        env = server.environments
        op = data.get("op")
        if op=="status":
            return self.json(200, env.status())
        if server.source_lock.locked() or server.update_lock.locked() or server.tutor_lock.locked():
            return self.json(409, {"error":"請先等待來源操作完成"})
        if server.jobs.status()["phase"]=="running" or server.lab_lock.locked() or server.backtests.running() or server.data_tasks.running():
            return self.json(409, {"error":"請等待研究、回測、資料任務與研究工具結束"})
        if op=="exchange":
            return self.json(200, transfer.exchange(server.root, data))
        if data.get("confirm") is not True:
            raise ValueError("請確認本機備份或環境切換")
        if op=="switch":
            # Rotate the token before allowing any more writes from another tab.
            token = secrets.token_urlsafe(32)
            if not isinstance(data.get("id"),str):
                raise ValueError("請選擇環境")
            root = env.resolve(data["id"])
            bundle = Bundle(token, data["id"])
            jobs, tests = Jobs(root), backtests.Jobs(root)
            result = env.activate(data)
            server.token, server.root, server.bundle = token, root, bundle
            server.jobs, server.backtests = jobs, tests
            server.data_tasks = data_tasks.TaskCenter(root)
            server.sources = source_manager.SourceManager(root)
            server.api_v2 = LocalAPI(server)
            server.cleanup = task_cleanup.Cleanup()
            server.classroom = academy_cases.Classroom()
            return self.json(200, result)
        if op!="export":
            raise ValueError("不支援的備份操作")
        if "browser" in data and data.get("includeBrowser") is not True:
            raise ValueError("請另行確認納入瀏覽器資料")
        with tempfile.TemporaryFile() as stream:
            portable.export(server.root, stream, data.get("browser"))
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", "attachment; filename=QuantPilot.zip")
            self.send_header("Content-Length", str(stream.tell()))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            stream.seek(0)
            try:
                shutil.copyfileobj(stream,self.wfile,1024*1024)
            except ConnectionError:
                self.close_connection = True

    def upload(self, length, token, path):
        trial = None
        if path=="/api/transfer/trial":
            trial = self.headers.get("X-Backup-Signature","")
            if not trial or self.headers.get("X-Confirm-Trial")!="yes":
                raise ValueError("請先預覽並確認試還原")
        if self.headers.get_content_type()!="application/zip" or not 0<length<=portable.MAX_UPLOAD:
            raise ValueError("請選擇 2 GiB 以內的完整 ZIP 備份")
        portable.space(Path(tempfile.gettempdir()),length)
        with tempfile.TemporaryFile() as stream:
            remaining = length
            while remaining:
                chunk = self.rfile.read(min(remaining,1024*1024))
                if not chunk:
                    raise ValueError("備份上傳中斷")
                stream.write(chunk)
                remaining -= len(chunk)
            with self.server.operation_lock:
                if self.server.restart_requested or token!=self.server.token:
                    raise ValueError("環境已切換，請重新載入")
                result = self.server.environments.receive(stream,trial)
                return self.json(200,result)

    def do_POST(self):
        if self.path.startswith("/api/v2/"):
            return self.json(*self.server.api_v2.handle(self, self.path))
        token = self.headers.get("X-Quantpilot-Token", "")
        origin = self.headers.get("Origin")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            path = urlsplit(self.path).path
            permitted = (self.allowed_host() and token.isascii() and hmac.compare_digest(token,self.server.token)
                         and (not origin or origin=="http://"+self.headers.get("Host","")))
            if path in ("/api/transfer/preview","/api/transfer/trial"):
                if not permitted:
                    return self.json(403, {"error":"請求驗證失敗"})
                self.connection.settimeout(60)
                return self.upload(length,token,path)
            limit = {"/api/updates": updates.MAX_MANIFEST, "/api/sources": standard_import.LIMIT, "/api/imports": standard_import.LIMIT, "/api/data-tasks": data_tasks.LIMIT, "/api/transfer":portable.MAX_PREFS+8192, "/api/manual/save": 400000, "/api/manual/preview": 16384,
                     "/api/universe": 8 * 1024**2, "/api/events": 4200000, "/api/completion": 4200000, "/api/industry": 1050000, "/api/lab": 4000000}.get(path, 8192)
            if not 0 <= length <= limit:
                raise ValueError("請求大小無效")
            # Unread request bytes can reset the connection on Windows before a 403 arrives.
            self.connection.settimeout(10)
            body = self.rfile.read(length)
            if not permitted or token!=self.server.token:
                return self.json(403, {"error": "請求驗證失敗，請重新整理頁面"})
            if not length or self.headers.get_content_type() != "application/json":
                raise ValueError("請求格式無效")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("請求格式無效")
            if path == "/api/updates":
                with self.server.operation_lock:
                    if not self.server.update_lock.acquire(blocking=False):
                        return self.json(409, {"error": "正在檢查版本，請稍候"})
                try:
                    if token != self.server.token or self.server.restart_requested:
                        return self.json(409, {"error": "環境已變更，請重新載入"})
                    status = updates.check(self.server.bundle, data)
                finally:
                    self.server.update_lock.release()
                return self.json(200, status)
            if path == "/api/academy" and data.get("op") == "tutor-send":
                with self.server.operation_lock:
                    if token != self.server.token or self.server.restart_requested:
                        return self.json(409, {"error": "環境已變更，請重新載入"})
                    if self.server.tutor_lock.locked():
                        return self.json(409, {"error":"教學解說進行中"})
                    packet = academy_tutor.approve(self.server.classroom, data)
                    self.server.tutor_lock.acquire()
                try:
                    return self.json(200, academy_tutor.explain(*packet))
                finally:
                    self.server.tutor_lock.release()
            if path == "/api/sources":
                # A manual HTTP test should not block polling or other page navigation.
                with self.server.operation_lock:
                    if token!=self.server.token or self.server.restart_requested:
                        return self.json(409, {"error":"環境已變更，請重新載入"})
                    if not self.server.source_lock.acquire(blocking=False):
                        return self.json(409, {"error":"請等待來源操作完成"})
                try:
                    if data.get("op")=="confirm":
                        with self.server.operation_lock:
                            if self.server.data_tasks.running():
                                raise ValueError("請等資料任務結束後再匯入")
                            result=self.server.sources.exchange(data)
                    else:
                        result=self.server.sources.exchange(data)
                    return self.json(200,result)
                except (KeyError,IndexError,AttributeError,TypeError,ArithmeticError,sqlite3.Error,OSError,UnicodeError):
                    return self.json(400, {"error":"請核對來源設定、檔案與欄位格式"})
                finally:
                    self.server.source_lock.release()
            if path == "/api/data-health":
                try:
                    return self.json(200, data_health.exchange(self.server.root, data))
                except (KeyError, AttributeError, IndexError, ArithmeticError) as exc:
                    raise ValueError("無法核對資料，請檢查快照內容與策略設定") from exc
            if path in ("/api/lab", "/api/history/preview"):
                if path == "/api/lab" and data.get("task") != "environment":
                    lab.options(data)
                with self.server.operation_lock:
                    if (token!=self.server.token or self.server.restart_requested or self.server.data_tasks.running()
                            or not self.server.lab_lock.acquire(blocking=False)):
                        return self.json(409, {"error": "研究工具忙碌中，請稍後再試"})
                try:
                    if path == "/api/history/preview":
                        return self.json(200, history.inspect(self.server.root, data))
                    return self.json(200, lab.worker(self.server.root, data))
                finally:
                    self.server.lab_lock.release()
            with self.server.operation_lock:
                if token!=self.server.token or self.server.restart_requested:
                    return self.json(409, {"error": "服務或環境已變更，請重新載入"})
                launching = (path in ("/api/run", "/api/batch", "/api/retry-source", "/api/history/apply")
                             or path == "/api/backtest" and data.get("op") == "start")
                if launching and self.server.data_tasks.running():
                    return self.json(409, {"error":"請先等資料任務完成或取消"})
                if path == "/api/data-tasks" and data.get("op") in ("start","repair","import","resume","retry"):
                    if (self.server.jobs.status()["phase"] == "running" or self.server.lab_lock.locked()
                            or self.server.backtests.running()):
                        return self.json(409, {"error":"請等研究、回測與研究工具結束"})
                if path=="/api/maintenance":
                    return self.json(200, self.maintain(data))
                if path=="/api/imports":
                    if data.get("op")=="confirm" and self.server.data_tasks.running():
                        return self.json(409, {"error":"請先等待本機資料任務完成，再重新試匯"})
                    return self.json(200, standard_import.exchange(self.server.root, data))
                if path=="/api/data-tasks":
                    return self.json(200, self.server.data_tasks.exchange(data))
                if path=="/api/transfer":
                    return self.transfer(data)
                if path == "/api/events":
                    try:
                        return self.json(200, events.exchange(self.server.root, data))
                    except (KeyError, AttributeError, ArithmeticError, sqlite3.Error) as exc:
                        raise ValueError("請核對事件資料與控制序列，"+str(exc)) from exc
                if path == "/api/paper":
                    if data.get("op") != "view" and self.server.jobs.status()["phase"] == "running":
                        raise ValueError("請等待研究更新完成，再核對最新快照")
                    try:
                        return self.json(200, paper.exchange(self.server.root, data))
                    except (KeyError, AttributeError, IndexError, ArithmeticError, sqlite3.Error) as exc:
                        raise ValueError("無法核對模擬帳本，請檢查快照與設定") from exc
                if path == "/api/academy":
                    if data.get("op") == "evidence":
                        key, stamp = data.get("key"), data.get("stamp")
                        if not isinstance(key,str) or not isinstance(stamp,str):
                            raise ValueError("請指定學堂快照")
                        folder = safe_path(self.server.root,key,stamp)
                        if folder != self.server.root / key / stamp:
                            raise ValueError("研究路徑無效")
                        try:
                            return self.json(200, academy.evidence(folder))
                        except (KeyError, AttributeError, IndexError) as exc:
                            raise ValueError("快照缺少可核對的資料") from exc
                    if data.get("op") == "tutor-preview":
                        return self.json(200, academy_tutor.preview(self.server.classroom, data))
                    if data.get("op") in ("macro", "grade", "start", "step", "runs"):
                        try:
                            return self.json(200, self.server.classroom.exchange(self.server.root, data))
                        except (KeyError, TypeError, AttributeError, IndexError, sqlite3.Error) as exc:
                            raise ValueError("無法核對學堂資料，請換一個案例") from exc
                    return self.json(200, academy.exchange(data))
                if path == "/api/portfolio":
                    from . import risk_versions
                    folder = safe_path(self.server.root, data.get("key",""), data.get("stamp",""))
                    if folder != self.server.root / data["key"] / data["stamp"]:
                        raise ValueError("請指定研究快照")
                    return self.json(200, risk_versions.exchange(folder,data))
                if path == "/api/universe":
                    if data.get("market") not in ("TW", "US"):
                        raise ValueError("請選擇台股或美股")
                    if data.get("op") == "template":
                        return self.json(200, universe.template(data["market"]))
                    if data.get("op") == "assess":
                        return self.json(200, universe.assess(data.get("document"), data["market"]))
                    raise ValueError("不支援的標的池操作")
                if path == "/api/tracking":
                    try:
                        return self.json(200, tracking.exchange(self.server.root, data))
                    except (KeyError, AttributeError, ArithmeticError, sqlite3.Error) as exc:
                        raise ValueError("請核對預測設定及資料，" + str(exc)) from exc
                if path == "/api/decision/trace":
                    key, stamp = data.get("key"), data.get("stamp")
                    if not isinstance(key, str) or not isinstance(stamp, str):
                        raise ValueError("請指定研究版本")
                    folder = safe_path(self.server.root, key, stamp)
                    if folder != self.server.root / key / stamp:
                        raise ValueError("研究路徑無效")
                    try:
                        return self.json(200, decision.trace(folder, data))
                    except (KeyError, AttributeError, IndexError, sqlite3.Error) as exc:
                        raise ValueError("無法核對回測版本，請重選紀錄") from exc
                if path == "/api/backtest":
                    try:
                        return self.json(200, self.server.backtests.dispatch(data))
                    except (KeyError, AttributeError, ArithmeticError, sqlite3.Error) as exc:
                        raise ValueError("請核對回測資料及設定，" + str(exc)) from exc
                if path == "/api/catalog":
                    try:
                        if data.get("op") == "status":
                            return self.json(200, recovery.status(self.server.root))
                        if data.get("op") != "backup" or data.get("confirm") is not True:
                            raise ValueError("請明確確認建立本機備份")
                        if self.server.jobs.status()["phase"] == "running" or self.server.lab_lock.locked() or self.server.backtests.running():
                            return self.json(409, {"error": "請等待研究與回測完成後再備份"})
                        file = recovery.snapshot(catalog_path(self.server.root))
                        return self.json(200, dict(recovery.status(self.server.root), saved=file.name))
                    except sqlite3.Error as exc:
                        raise ValueError("研究目錄無法讀取或校驗失敗") from exc
                if path == "/api/restart":
                    if (self.server.source_lock.locked() or self.server.tutor_lock.locked()
                            or self.server.update_lock.locked()):
                        return self.json(409, {"error":"請等待來源操作完成"})
                    if self.server.jobs.status()["phase"] == "running" or self.server.lab_lock.locked() or self.server.backtests.running():
                        return self.json(409, {"error": "請等研究完成後再重新啟動服務"})
                    self.server.restart_requested = True
                    self.json(202, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                if path == "/api/completion":
                    if data.get("op") in ("save", "freeze") and self.server.jobs.status()["phase"] == "running":
                        raise ValueError("請等研究完成後再儲存或凍結版本")
                    return self.json(200, completion.exchange(self.server.root, data))
                if path == "/api/industry":
                    key = data.get("key", "")
                    folder = safe_path(self.server.root, key)
                    if folder != self.server.root / key:
                        raise ValueError("研究路徑無效")
                    if "content" in data and self.server.jobs.status()["phase"] == "running":
                        raise ValueError("請等研究完成後再儲存產業資料")
                    return self.json(200, industry.edit(folder, data))
                if path in ("/api/manual/preview", "/api/manual/save"):
                    key, stamp = data.get("key"), data.get("stamp")
                    if not isinstance(key, str) or not isinstance(stamp, str):
                        raise ValueError("請指定研究報告")
                    folder = safe_path(self.server.root, key, stamp)
                    if folder != self.server.root / key / stamp:
                        raise ValueError("研究路徑無效")
                    result = manual.exchange(folder, data, save=path == "/api/manual/save")
                    return self.json(200, result)
                elif path == "/api/watchlist":
                    return self.json(200, workspace.watchlist(self.server.root, data))
                elif path == "/api/batch":
                    self.server.jobs.batch(data.get("symbols"), data.get("ai", False), data.get("scoreMonths"))
                elif path == "/api/history/apply":
                    self.server.jobs.repair(data)
                elif path == "/api/retry-source":
                    self.server.jobs.retry(data)
                elif path == "/api/run":
                    self.server.jobs.start(data.get("query"), data.get("ai", False), data.get("scoreMonths"))
                elif path == "/api/cancel":
                    self.server.jobs.cancel()
                elif path in ("/api/approve", "/api/thesis/return"):
                    if self.server.jobs.status()["phase"] == "running":
                        raise ValueError("請等研究完成後再確認論點")
                    key, ident = data.get("key", ""), data.get("id", "")
                    folder = safe_path(self.server.root, key)
                    if folder != self.server.root / key or (folder / "state.json").is_symlink():
                        raise ValueError("研究狀態路徑無效")
                    state = read_object(folder / "state.json")
                    if not isinstance(ident, str) or (state.get("pending") or {}).get("id") != ident or not ident:
                        raise ValueError("確認代碼不存在或已過期")
                    pending = state["pending"]
                    returning = path == "/api/thesis/return"
                    stamp = data.get("stamp")
                    if pending.get("stamp") or returning:
                        if (not stamp or stamp != pending.get("stamp") or stamp != latest_stamp(folder)
                                or data.get("confirm") is not True or not data.get("fingerprint")):
                            raise ValueError("請重新核對最新研究版本並明確確認")
                    approve(self.server.root, key, ident, quiet=True, stamp=stamp,
                            fingerprint=data.get("fingerprint"), note=data.get("note", ""), return_draft=returning)
                else:
                    return self.json(404, {"error": "找不到操作"})
            return self.json(200, {"ok": True})
        except (zipfile.BadZipFile, zlib.error, sqlite3.Error, EOFError, KeyError, AttributeError, IndexError) as exc:
            if not path.startswith("/api/transfer"):
                raise
            self.json(400, {"error":"無法讀取備份或研究內容，請核對 ZIP、清單和資料庫完整性"})
        except (ValueError, TypeError, OSError, OverflowError, RecursionError) as exc:
            return self.json(400, {"error": str(exc)})


def open_browser(url):
    """Browser launch must never prevent the HTTP server from responding."""
    try:
        opened = webbrowser.open(url, new=2)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        print("無法自動開啟瀏覽器，請手動開啟 " + url, flush=True)


def restart_workers(root):
    # Keep the original PowerShell session in the foreground. Each subsequent
    # restart replaces the worker, without adding another supervisor.
    command = [sys.executable, "-B", "-m", "quantpilot.research.ui",
               "--output", str(root), "--no-browser", "--worker"]
    try:
        while True:
            code = subprocess.call(command)
            if code != RESTART:
                return code
    except KeyboardInterrupt:
        return 0


def main():
    parser = argparse.ArgumentParser(description="本機投資研究操作介面")
    parser.add_argument("--port", type=int, choices=[PORT], default=PORT, help="固定使用 8765")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, default=Path("research_output"))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        server = Server(("127.0.0.1", args.port), args.output)
    except OSError as exc:
        state = existing_service(args.port)
        if not state:
            parser.exit(1, f"無法啟動 QuantPilot。請檢查 8765 是否被其他程式占用或介面檔案是否完整。{exc}\n")
        url = f"http://127.0.0.1:{args.port}/"
        print(url, flush=True)
        print("QuantPilot 已在執行，沿用原有服務與資料夾，不會重複啟動。", flush=True)
        if state == "legacy":
            print("偵測到舊版服務，請在原終端機按 Ctrl+C 停止，再重新執行啟動指令。", flush=True)
        elif state == "outdated":
            print("偵測到版本變更，請在研究中心按「重新啟動服務」。", flush=True)
        if not args.no_browser and state != "legacy":
            open_browser(url)
        return 0
    url = "http://127.0.0.1:" + str(server.server_port) + "/"
    print(url, flush=True)
    if not args.no_browser:
        browser = threading.Timer(.2, open_browser, args=(url,))
        browser.daemon = True
        browser.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if server.jobs.status()["phase"] == "running":
            server.jobs.cancel()
            process = server.jobs.process
            if process is not None:
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
        return 0
    finally:
        server.server_close()
    if server.restart_requested:
        return RESTART if args.worker else restart_workers(server.environments.home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
