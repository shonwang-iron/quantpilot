"""Immutable research UI assets and identity for one server lifetime."""

import base64
import hashlib
import json
import secrets
from ..domain.ports import git_revision
import threading
import time
from html import escape
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .releases import RELEASES

ASSETS = Path(__file__).resolve().parent
APP = "quantpilot.research.ui"
VERSION = RELEASES[0]["version"]
PORT = 8765
FILES = {"comparison.js": "text/javascript", "chartworkspace.js": "text/javascript", "chartworkspace.css": "text/css", "linkstore.js": "text/javascript", "linked.js": "text/javascript", "linked.css": "text/css",
         "vendor/echarts/echarts.min.js": "text/javascript",
         "vendor/lightweight-charts/lightweight-charts.standalone.production.js": "text/javascript",
         **{"vendor/"+lib+"/"+filename+".txt": "text/plain" for lib in ("echarts", "lightweight-charts")
            for filename in ("NOTICE", "LICENSE")}, "vendor/echarts/LICENSE-d3.txt": "text/plain",
         "classroom.js":"text/javascript", "learning.js":"text/javascript", "maintenance.js":"text/javascript", "curriculum.js":"text/javascript", "academy.js":"text/javascript", "reading.js":"text/javascript", "workflow.js":"text/javascript", "sources.js":"text/javascript", "imports.js":"text/javascript", "repair.js":"text/javascript", "tasks.js":"text/javascript", "transfer.js":"text/javascript", "datahealth.js": "text/javascript", "paper.js": "text/javascript", "decision.js": "text/javascript", "chartdata.js": "text/javascript", "chartcenter.js": "text/javascript", "hybrid.js": "text/javascript", "events.js": "text/javascript", "tracking.js": "text/javascript", "validation.js": "text/javascript", "backtest.js": "text/javascript", "completion.js": "text/javascript", "chartbrief.js": "text/javascript", "ui.html": "text/html", "ui.js": "text/javascript",
         "overview.js": "text/javascript", "lab.js": "text/javascript",
         "charts.js": "text/javascript", "profiles.js": "text/javascript",
         "reviewboard.js": "text/javascript", "analytics.js": "text/javascript", "scenario.js": "text/javascript",
         "guide.js": "text/javascript", "quant.js": "text/javascript", "desk.js": "text/javascript", "explore.js": "text/javascript", "ui.css": "text/css"}


def signature():
    root = ASSETS.parent
    files = set(root.rglob("*.py")) | {ASSETS / name for name in FILES}
    return [(p.relative_to(root).as_posix(), p.stat().st_mtime_ns) for p in sorted(files)]


def build_id(files, assets=None):
    digest = hashlib.sha256()
    for relative, _ in files:
        path = ASSETS.parent / relative
        body = path.read_bytes()
        digest.update(relative.encode() + b"\0" + hashlib.sha256(body).digest())
        if assets is not None and path.is_relative_to(ASSETS):
            name = path.relative_to(ASSETS).as_posix()
            if name in FILES:
                assets[name] = body
    return digest.hexdigest()[:16]


class Bundle:
    def __init__(self, token, environment="original"):
        self.files = {}
        build = build_id(signature(), self.files)
        self.info = dict(app=APP, version=VERSION, commit=git_revision(),
                         build=build, instance=secrets.token_hex(12))
        self.disk = build
        self.lock = threading.Lock()
        page = self.files["ui.html"].decode()
        page = page.replace("__CSRF_TOKEN__", token).replace("__QP_ENVIRONMENT__",environment)
        for key, value in self.info.items():
            page = page.replace("__QP_" + key.upper() + "__", value)
        page = page.replace("__QP_RELEASES__", escape(json.dumps(RELEASES, ensure_ascii=False)))
        for name in ("comparison", "chartworkspace", "linkstore", "linked", "chartbrief", "desk", "reading", "workflow", "completion", "explore", "overview", "validation", "hybrid", "backtest", "events", "tracking", "chartdata", "chartcenter", "decision", "sources", "imports", "repair", "tasks", "maintenance", "datahealth", "transfer", "paper", "lab", "charts", "profiles", "reviewboard", "analytics", "scenario", "quant", "guide", "curriculum", "learning", "classroom", "academy", "ui"):
            sha = hashlib.sha256(self.files[name + ".js"]).digest()
            page = page.replace("__SRI_" + name.upper() + "__", "sha256-" + base64.b64encode(sha).decode())
        for key, name in (("EC", "vendor/echarts/echarts.min.js"),
                          ("LW", "vendor/lightweight-charts/lightweight-charts.standalone.production.js")):
            digest = hashlib.sha256(self.files[name]).digest()
            page = page.replace("__VENDOR_"+key+"__", "sha256-"+base64.b64encode(digest).decode())
        self.files["ui.html"] = page.encode()
        self.changed = False
        self.next_check = 0

    def status(self, *, refresh=False):
        with self.lock:
            now = time.monotonic()
            if refresh or now >= self.next_check:
                self.next_check = now + 5
                try:
                    self.disk = build_id(signature())
                except OSError:
                    self.disk = None
                # Once stale, keep the warning until a new worker starts.
                self.changed |= self.disk != self.info["build"]
            return dict(self.info, diskBuild=self.disk, changed=self.changed)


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
                matching = (info.get("version") == VERSION and not info.get("changed")
                            and info.get("build") == build_id(signature()))
                return "current" if matching else "outdated"
        page = read("/")
        if b'name="quantpilot-token"' in page and b"QuantPilot" in page:
            return "legacy"
    except (OSError, HTTPException, ValueError):
        pass
    return None
