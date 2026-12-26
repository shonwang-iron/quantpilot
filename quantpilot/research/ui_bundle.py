"""Immutable research UI assets and identity for one server lifetime."""

import base64
import hashlib
import json
import re
import secrets
import subprocess
import time
from html import escape
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .releases import RELEASES

ASSETS = Path(__file__).resolve().parent
APP = "quantpilot.research.ui"
VERSION = RELEASES[0]["version"]
PORT = 8765
FILES = {"paper.js": "text/javascript", "decision.js": "text/javascript", "chartdata.js": "text/javascript", "chartcenter.js": "text/javascript", "hybrid.js": "text/javascript", "events.js": "text/javascript", "tracking.js": "text/javascript", "validation.js": "text/javascript", "backtest.js": "text/javascript", "completion.js": "text/javascript", "chartbrief.js": "text/javascript", "ui.html": "text/html", "ui.js": "text/javascript",
         "overview.js": "text/javascript", "lab.js": "text/javascript",
         "charts.js": "text/javascript", "profiles.js": "text/javascript",
         "reviewboard.js": "text/javascript", "analytics.js": "text/javascript", "scenario.js": "text/javascript",
         "guide.js": "text/javascript", "quant.js": "text/javascript", "desk.js": "text/javascript", "explore.js": "text/javascript", "ui.css": "text/css"}


def git_revision():
    def git(*args):
        return subprocess.run(["git", "-C", str(ASSETS), *args], capture_output=True,
                              timeout=2, check=True).stdout.decode("ascii", errors="replace").strip()

    try:
        commit = git("rev-parse", "--short=10", "HEAD")
        if re.fullmatch("[a-f0-9]{10,40}", commit):
            return commit + ("*" if git("status", "--porcelain", "--", ".") else "")
    except (OSError, subprocess.SubprocessError):
        pass
    return "未知"


def sources():
    return sorted(p for p in ASSETS.iterdir() if p.suffix in {".py", ".js", ".css", ".html"})


def signature():
    quant = sorted((ASSETS.parent / "quant").rglob("*.py"))
    return [(str(path.relative_to(ASSETS.parent)), path.stat().st_mtime_ns) for path in sources()+quant]


class Bundle:
    def __init__(self, token):
        self.initial = signature()
        digest = hashlib.sha256()
        self.files = {}
        for relative, _ in self.initial:
            path = ASSETS.parent / relative
            name = path.name
            body = path.read_bytes()
            digest.update(name.encode() + hashlib.sha256(body).digest())
            if name in FILES:
                self.files[name] = body
        self.info = dict(app=APP, version=VERSION, commit=git_revision(),
                         build=digest.hexdigest()[:16], instance=secrets.token_hex(12))
        page = self.files["ui.html"].decode()
        page = page.replace("__CSRF_TOKEN__", token)
        for key, value in self.info.items():
            page = page.replace("__QP_" + key.upper() + "__", value)
        page = page.replace("__QP_RELEASES__", escape(json.dumps(RELEASES, ensure_ascii=False)))
        for name in ("chartbrief", "desk", "completion", "explore", "overview", "validation", "hybrid", "backtest", "events", "tracking", "chartdata", "chartcenter", "decision", "paper", "lab", "charts", "profiles", "reviewboard", "analytics", "scenario", "quant", "guide", "ui"):
            sha = hashlib.sha256(self.files[name + ".js"]).digest()
            page = page.replace("__SRI_" + name.upper() + "__", "sha256-" + base64.b64encode(sha).decode())
        self.files["ui.html"] = page.encode()
        self.changed = False
        self.next_check = 0

    def status(self):
        now = time.monotonic()
        if not self.changed and now >= self.next_check:
            self.next_check = now + 5
            try:
                self.changed = signature() != self.initial
            except OSError:
                self.changed = True
        return dict(self.info, changed=self.changed)


def existing_service(port):
    """Only reuse a recognized loopback UI. Never send credentials to a port owner."""
    def read(path):
        conn = HTTPConnection("127.0.0.1", port, timeout=1.5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.read(16384) if response.status == 200 else b""
        finally:
            conn.close()

    try:
        raw = read("/api/version")
        if raw:
            info = json.loads(raw)
            if isinstance(info, dict) and info.get("app") == APP and info.get("instance"):
                return "current" if info.get("version") == VERSION and not info.get("changed") else "outdated"
        page = read("/")
        if b'name="quantpilot-token"' in page and b"QuantPilot" in page:
            return "legacy"
    except (OSError, HTTPException, ValueError):
        pass
    return None
