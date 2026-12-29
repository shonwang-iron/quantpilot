"""Loopback-only V2 reads and local job control. No outbound operations."""
from collections import deque
from contextlib import contextmanager
import hmac
import json
import os
import re
import secrets
import threading
import time

from .contracts import KEY, STAMP, Problem, fields
from . import market
from ..application import jobs, health

JOB_PATH = re.compile(r"/jobs/([a-f0-9]{32})(?:/(cancel|resume))?")
MAX_BODY = 64 * 1024


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Problem()
    return obj


def invalid_number(_):
    raise Problem()


class LocalAPI:
    def __init__(self, server):
        self.server = server
        self.token = server.token
        self.root = server.root
        self.center = server.data_tasks
        self.secret = secrets.token_bytes(32)
        self.lock = threading.Lock()
        self.inflight = 0
        self.times = deque()
        self.diagnostics = health.Diagnostics()
        self.enabled = os.getenv("QUANTPILOT_V2", "1") != "0"

    def check(self):
        if self.server.token != self.token or self.server.restart_requested:
            raise Problem("STALE_SESSION")

    @contextmanager
    def quota(self):
        with self.lock:
            now = time.monotonic()
            while self.times and now-self.times[0] >= 60:
                self.times.popleft()
            if self.inflight >= 4 or len(self.times) >= 60:
                raise Problem("RATE_LIMITED")
            self.times.append(now)
            self.inflight += 1
        try:
            yield
        finally:
            with self.lock:
                self.inflight -= 1

    def dispatch(self, method, route, body):
        if method == "POST" and route == "/layouts":
            from ..research import layouts
            with self.server.operation_lock:
                self.check()
                return 200, layouts.exchange(self.root, body)
        if method == "POST" and route == "/market/query":
            return 200, market.query(self.root, body, self.secret, self.diagnostics)
        if route == "/health":
            if method=="POST" and body.get("op")=="locate":
                fields(body,("op","task"))
                ident = self.diagnostics.locate(body.get("task"),self.center.exchange(dict(op="list"))["jobs"])
                if not ident:
                    raise Problem("NOT_FOUND")
                return 200, dict(status="ok",jobId=ident)
            if method=="POST" and body==dict(op="clear",confirm=True) and body.get("confirm") is True:
                self.diagnostics.clear()
            elif method!="GET" and body!=dict(op="inspect"):
                raise Problem()
            tasks = self.center.exchange(dict(op="list"))["jobs"]
            return 200, dict(status="ok", data=dict(inflight=self.inflight, requests=len(self.times),
                                                    busy=self.center.running(), **self.diagnostics.view(tasks)))
        match = JOB_PATH.fullmatch(route)
        if route != "/jobs" and not match:
            raise Problem("NOT_FOUND")
        operation = (match[2] or "status") if match else "start"
        if (operation == "status") != (method == "GET"):
            raise Problem("NOT_FOUND")
        fields(body, ("items", "idempotencyKey") if not match else ("idempotencyKey",))
        key = body.get("idempotencyKey")
        if method == "POST" and (not isinstance(key, str) or not re.fullmatch("[A-Za-z0-9_-]{1,96}", key)):
            raise Problem(field="idempotencyKey")
        if not match:
            items = body.get("items")
            if not isinstance(items, list) or not items:
                raise Problem(field="items")
            if len(items) > 20:
                raise Problem("TOO_LARGE", "items")
            for item in items:
                fields(item, ("key", "stamp"))
                if (not isinstance(item.get("key"), str) or not KEY.fullmatch(item["key"])
                        or ".." in item["key"] or not isinstance(item.get("stamp"), str)
                        or not STAMP.fullmatch(item["stamp"])):
                    raise Problem(field="items")
        try:
            if operation == "status":
                view = jobs.transition(self.center, match[1], operation, key)
            else:
                with self.server.operation_lock:
                    self.check()
                    if operation in ("start", "resume") and (self.server.jobs.status()["phase"] == "running"
                            or self.server.backtests.running() or self.server.lab_lock.locked()):
                        raise jobs.Conflict()
                    view = (jobs.transition(self.center, match[1], operation, key) if match else
                            jobs.submit(self.center, items, key))
        except jobs.Conflict:
            raise Problem("JOB_CONFLICT") from None
        except (KeyError, ValueError):
            raise Problem("NOT_FOUND") from None
        return (200 if operation == "status" else 202), dict(
            jobId=view["id"], status=view["state"], cancellable=view["state"] == "running",
            data={k: view[k] for k in ("done", "total", "counts", "elapsed")})

    def handle(self, handler, path):
        start = time.monotonic()
        status, response = self._handle(handler, path)
        route = path[len("/api/v2"):]
        if route != "/health":
            match = JOB_PATH.fullmatch(route)
            job = response.get("jobId") or (match[1] if match and status!=403 else None)
            self.diagnostics.record(route, status, response, time.monotonic()-start, job)
        return status, response

    def _handle(self, handler, path):
        rid = secrets.token_hex(12)
        try:
            # Drain a bounded body before replying, including on disabled/stale sessions.
            # Otherwise Winsock may reset the connection before the response is read.
            if handler.command == "POST":
                length = int(handler.headers.get("Content-Length", "0"))
                if length > MAX_BODY:
                    raise Problem("TOO_LARGE")
                handler.connection.settimeout(10)
                payload = handler.rfile.read(max(0, length))
            if not self.enabled:
                raise Problem("NOT_FOUND")
            token = handler.headers.get("X-Quantpilot-Token", "")
            origin = handler.headers.get("Origin")
            if (not handler.allowed_host() or not token.isascii() or not hmac.compare_digest(self.token, token)
                    or origin is not None and origin != "http://"+handler.headers.get("Host", "")):
                raise Problem("FORBIDDEN")
            self.check()
            body = {}
            if handler.command == "POST":
                if length <= 0 or handler.headers.get_content_type() != "application/json":
                    raise Problem()
                body = json.loads(payload, object_pairs_hook=unique, parse_constant=invalid_number)
                if not isinstance(body, dict):
                    raise Problem()
            with self.quota():
                self.check()
                try:
                    status, result = self.dispatch(handler.command, path[len("/api/v2"):], body)
                    json.dumps(result, allow_nan=False)
                except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError):
                    raise Problem("INVALID_SNAPSHOT") from None
                self.check()
            return status, dict(requestId=rid, **result)
        except Problem as exc:
            return exc.response(rid)
        except (ValueError, TypeError, RecursionError):
            return Problem().response(rid)
        except OSError:
            return Problem("UNAVAILABLE").response(rid)
