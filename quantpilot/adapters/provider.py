"""Local source receipts and resumable, bounded historical price windows."""
from datetime import datetime, timezone
import math
import time

from ..infra import policy
from ..quant import catalog


def description(cfg, ident):
    return dict(id=ident, market=cfg["market"], kind=cfg["kind"], zone=cfg["timezone"],
                frequency=cfg["frequency"], interval=cfg["interval"], auth=cfg["auth"],
                termsProvided=bool(cfg.get("terms")), redistribution=False)


def receipt(content, previous=None):
    # A manual preview may retain fingerprints, never the uploaded body or authorization.
    hashes = (previous or {}).get("versions", [])
    digest = catalog.digest(content)
    return dict(current=digest, versions=hashes if digest in hashes else [*hashes, digest])


class Windows:
    """One writer per environment (TaskCenter). Commit all validated windows together."""

    host = "query1.finance.yahoo.com"

    def __init__(self, root, folder, key, fingerprint, approval, *, interval=0.25, clock=time.time):
        from ..research import transfer
        self.io = transfer
        self.approval = approval
        self.interval = max(.25, interval)
        self.clock = clock
        self.key = key
        self.scope = catalog.digest(["yahoo", key, "prices", fingerprint])
        base = catalog.path(root).parent / "provider_history"
        self.file = base / (catalog.digest(["yahoo", key, "prices"])+".json")
        self.throttle = base / "yahoo-limit.json"
        self.partial = folder / "pages.pending"
        if base.resolve() != base or folder.resolve() != folder:
            raise ValueError("來源紀錄路徑無效")
        self.state = self.io.load(self.file) if self.file.exists() else dict(
            provider="yahoo", symbol=key, kind="prices", latest={}, versions={}, watermark=None)
        self.calls = 0
        self.pages = {}
        if self.partial.exists():
            doc = self.io.load(self.partial)
            if doc["scope"] == self.scope and catalog.digest(doc["pages"]) == doc["digest"]:
                self.pages = doc["pages"]

    def stamp(self):
        return datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.io.write_atomic(self.file, self.state)

    def fetch(self, left, right, transport, validate):
        self.approval.require("market", "https://"+self.host)
        window = catalog.digest([left, right])
        if window in self.pages:
            rows = self.pages[window]
            return [validate(*pair) for pair in rows]
        now = self.clock()
        gate = self.io.load(self.throttle) if self.throttle.exists() else {}
        if gate.get("retryAt", 0) > now:
            raise policy.RateLimited(math.ceil(gate["retryAt"]-now))
        wait = gate.get("next", 0) - now
        if wait > 1:
            raise policy.RateLimited(math.ceil(wait))
        if wait > 0:
            time.sleep(wait)
        self.state.update(lastAttempt=self.stamp(), status="讀取中")
        self.save()
        self.io.write_atomic(self.throttle, {"next": self.clock()+self.interval})
        try:
            self.calls += 1
            rows = [validate(*pair) for pair in transport()]
            unique = {}
            for bar, ref in rows:
                day = bar["date"]
                if not left["date"] < day < right["date"] or (
                        day in unique and unique[day][0] != bar):
                    raise ValueError("來源日線超出範圍或同日資料矛盾")
                unique[day] = [bar, ref]
            rows = list(unique.values())
        except policy.RateLimited as exc:
            retry = self.clock()+exc.delay
            self.io.write_atomic(self.throttle, dict(retryAt=retry))
            self.state.update(status="來源限流，請稍後重試", retryAt=retry,
                              diagnostic=policy.diagnostic("market", status=429, retryAfter=exc.delay))
            self.save()
            raise
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            self.state.update(status="讀取中斷或資料異常，未更新水位")
            self.save()
            raise
        self.pages[window] = rows
        self.io.write_atomic(self.partial, dict(scope=self.scope, pages=self.pages, digest=catalog.digest(self.pages)))
        return rows

    def prepare(self, expected):
        """Only advance a complete window. Keep old observations on a revision."""
        incoming = {}
        for page in self.pages.values():
            for bar, ref in page:
                day = bar["date"]
                if day in incoming and incoming[day][0] != bar:
                    raise ValueError("重疊頁面數值矛盾")
                incoming[day] = bar, ref
        if not incoming or not set(expected).issubset(incoming):
            self.state["status"] = "資料仍有缺口，未推進水位"
            return self.describe(max(expected))
        for day, (bar, ref) in incoming.items():
            ident = catalog.digest([self.key, bar])
            self.state["versions"].setdefault(ident, dict(bar=bar, obtained=ref["obtained"],
                                                         previous=self.state["latest"].get(day)))
            self.state["latest"][day] = ident
        self.state.pop("diagnostic", None)
        self.state.pop("retryAt", None)
        self.state.update(watermark=max(self.state["latest"]), status="已核對指定區間", lastSuccess=self.stamp())
        return self.describe(max(expected))

    def describe(self, expected):
        state = self.state
        return dict(provider="yahoo", symbol=self.key, kind="prices", versions=len(state["versions"]),
                    lastAttempt=state.get("lastAttempt"), lastSuccess=state.get("lastSuccess"),
                    watermark=state["watermark"], retryAt=state.get("retryAt"),
                    stale=not state["watermark"] or state["watermark"] < expected or state.get("status") != "已核對指定區間",
                    status=state.get("status", "沒有成功紀錄"))
