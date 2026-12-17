"""Local research control panel. Run with python -m quantpilot.research.ui."""

import argparse
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import manual
from .cli import approve


KEY = re.compile(r"(?:TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}\Z")
STAMP = re.compile(r"\d{8}T\d{12}Z\Z")
ASSETS = Path(__file__).resolve().parent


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

    def status(self):
        with self.lock:
            elapsed = time.monotonic() - self.started if self.phase == "running" else self.elapsed
            return {"phase": self.phase, "query": self.query, "lines": list(self.lines),
                    "elapsed": round(elapsed, 1), "ai_available": bool(os.getenv("OPENAI_API_KEY"))}

    def start(self, query, use_ai):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 80 or any(ord(c) < 32 for c in query):
            raise ValueError("請輸入有效的股票名稱或代號")
        query = query.strip()
        if not isinstance(use_ai, bool):
            raise ValueError("AI 設定無效")
        if use_ai and not os.getenv("OPENAI_API_KEY"):
            raise ValueError("尚未設定 OPENAI_API_KEY")
        with self.lock:
            if self.phase == "running":
                raise ValueError("已有研究正在執行")
            self.query, self.phase, self.cancelled = query, "running", False
            self.started, self.elapsed = time.monotonic(), 0
            self.lines.clear()
            self.lines.append("研究已啟動，正在辨識標的及取得公開資料…")
            args = [sys.executable, "-u", "-m", "quantpilot.research", "--output", str(self.root)]
            if not use_ai:
                args.append("--no-ai")
            args.extend(["--", query])
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            try:
                self.process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                text=True, encoding="utf-8", errors="replace", env=env,
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                self.phase = "failed"
                self.lines.append(str(exc))
                raise ValueError("無法啟動研究程序") from exc
            threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, process):
        try:
            with process.stdout:
                for line in process.stdout:
                    with self.lock:
                        self.lines.append(line.rstrip()[:2000])
            code = process.wait()
        except OSError as exc:
            code = -1
            with self.lock:
                self.lines.append(str(exc))
        with self.lock:
            self.elapsed = time.monotonic() - self.started
            self.phase = "cancelled" if self.cancelled else "done" if code == 0 else "failed"
            self.lines.append({"cancelled": "研究已停止。", "done": "研究完成。",
                               "failed": "研究失敗，結束碼 " + str(code)}[self.phase])
            self.process = None

    def cancel(self):
        with self.lock:
            if self.phase != "running" or self.process is None:
                raise ValueError("目前沒有執行中的研究")
            self.cancelled = True
            process = self.process
            self.lines.append("正在停止研究…")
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


def reports(root):
    if not root.exists():
        return []
    entries = []
    for directory in root.iterdir():
        try:
            key = directory.name
            folder = safe_path(root, key)
            if not folder.is_dir():
                continue
            state = read_object(folder / "state.json")
            pending = state.get("pending") or {}
            for snapshot in folder.iterdir():
                if not STAMP.fullmatch(snapshot.name):
                    continue
                path = safe_path(root, key, snapshot.name)
                if (path / "dashboard.html").is_file() and (path / "report.json").is_file():
                    entries.append({"key": key, "stamp": snapshot.name,
                                    "has_manual": any(path.glob("manual-*.json")),
                                    "url": "/report/" + key + "/" + snapshot.name,
                                    "pending": {"id": pending.get("id"), "thesis": pending.get("thesis"),
                                                "status": pending.get("status"), "events": pending.get("events", [])}
                                    if pending else None})
        except (ValueError, OSError):
            continue
    return sorted(entries, key=lambda item: item["stamp"], reverse=True)[:100]


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, root):
        super().__init__(address, Handler)
        self.root = root.resolve()
        self.jobs = Jobs(self.root)
        self.token = secrets.token_urlsafe(32)
        self.operation_lock = threading.Lock()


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
        if content_type.startswith("text/html"):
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
        if not self.allowed_host():
            return self.json(403, {"error": "主機不允許"})
        path = urlsplit(self.path).path
        try:
            if path == "/favicon.ico":
                return self.send(204, b"", "image/x-icon")
            if path == "/api/status":
                return self.json(200, self.server.jobs.status())
            if path == "/api/reports":
                return self.json(200, reports(self.server.root))
            if path in ("/", "/ui.js", "/ui.css"):
                filename, mime = {"/": ("ui.html", "text/html"), "/ui.js": ("ui.js", "text/javascript"),
                                  "/ui.css": ("ui.css", "text/css")}[path]
                body = (ASSETS / filename).read_text(encoding="utf-8").replace("__CSRF_TOKEN__", self.server.token)
                return self.send(200, body.encode("utf-8"), mime + "; charset=utf-8")
            parts = path.split("/")
            if len(parts) == 4 and parts[1] == "report":
                file = (safe_path(self.server.root, parts[2], parts[3]) / "dashboard.html").resolve()
                if file.is_relative_to(self.server.root) and file.is_file():
                    page = manual.with_notes(file.read_bytes(), file.parent)
                    return self.send(200, page, "text/html; charset=utf-8")
        except (ValueError, OSError) as exc:
            return self.json(400, {"error": str(exc)})
        self.json(404, {"error": "找不到頁面"})

    def do_POST(self):
        token = self.headers.get("X-Quantpilot-Token", "")
        origin = self.headers.get("Origin")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            path = urlsplit(self.path).path
            limit = {"/api/manual/save": 400000, "/api/manual/preview": 16384}.get(path, 8192)
            if not 0 <= length <= limit:
                raise ValueError("請求大小無效")
            # Unread request bytes can reset the connection on Windows before a 403 arrives.
            self.connection.settimeout(10)
            body = self.rfile.read(length)
            if (not self.allowed_host() or not token.isascii() or not hmac.compare_digest(token, self.server.token)
                    or (origin and origin != "http://" + self.headers.get("Host", ""))):
                return self.json(403, {"error": "請求驗證失敗，請重新整理頁面"})
            if not length or self.headers.get_content_type() != "application/json":
                raise ValueError("請求格式無效")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("請求格式無效")
            with self.server.operation_lock:
                if path in ("/api/manual/preview", "/api/manual/save"):
                    key, stamp = data.get("key"), data.get("stamp")
                    if not isinstance(key, str) or not isinstance(stamp, str):
                        raise ValueError("請指定研究報告")
                    folder = safe_path(self.server.root, key, stamp)
                    if folder != self.server.root / key / stamp:
                        raise ValueError("研究路徑無效")
                    result = manual.exchange(folder, data, save=path == "/api/manual/save")
                    return self.json(200, result)
                elif path == "/api/run":
                    self.server.jobs.start(data.get("query"), data.get("ai", False))
                elif path == "/api/cancel":
                    self.server.jobs.cancel()
                elif path == "/api/approve":
                    if self.server.jobs.status()["phase"] == "running":
                        raise ValueError("請等研究完成後再確認論點")
                    key, ident = data.get("key", ""), data.get("id", "")
                    folder = safe_path(self.server.root, key)
                    state = read_object(folder / "state.json")
                    if not isinstance(ident, str) or (state.get("pending") or {}).get("id") != ident or not ident:
                        raise ValueError("確認代碼不存在或已過期")
                    approve(self.server.root, key, ident, quiet=True)
                else:
                    return self.json(404, {"error": "找不到操作"})
            return self.json(200, {"ok": True})
        except (ValueError, TypeError, OSError) as exc:
            return self.json(400, {"error": str(exc)})


def open_browser(url):
    """Browser launch must never prevent the HTTP server from responding."""
    try:
        opened = webbrowser.open(url, new=2)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        print("無法自動開啟瀏覽器，請手動開啟 " + url, flush=True)


def main():
    parser = argparse.ArgumentParser(description="本機投資研究操作介面")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output", type=Path, default=Path("research_output"))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        server = Server(("127.0.0.1", args.port), args.output)
    except (OSError, OverflowError) as exc:
        parser.exit(1, "無法啟動介面，請檢查連接埠或使用 --port 8766。" + str(exc) + "\n")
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
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
