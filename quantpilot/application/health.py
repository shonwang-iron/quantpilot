"""Bounded in-memory diagnostics. No payloads, paths, instrument names or exception strings."""
from collections import Counter, OrderedDict, defaultdict, deque
from math import ceil
import secrets
from threading import Lock


def counters():
    return dict(missing=0, stale=0, rejected=0, errors=0)


def sources(profiles, groups, hosts):
    """Only anonymous ordinal labels and counts leave the local maintenance view."""
    rows = []
    for p in profiles:
        row = counters()
        row["stale"] = int(p["freshness"] in ("已過期","時間異常"))
        row["missing"] = int(not p["lastSuccess"])
        row["rejected"] = max(0,p["attempts"]-p["successes"])
        row["errors"] = max(0,p["fetches"]-p["received"])
        rows.append(dict(label="自訂 "+str(len(rows)+1), **row))
    for i,g in enumerate(groups,1):
        row = counters()
        for check in g["history"]:
            state = check["status"]
            if state=="失敗":
                row["errors"] += 1
            elif state in ("需核對","部分異常","異常","拒絕","隔離","限流"):
                row["rejected"] += 1
            elif state in ("過期","已過期"):
                row["stale"] += 1
            elif state != "已取得":
                row["missing"] += 1
        rows.append(dict(label="資料類別 "+str(i), **row))
    for i,h in enumerate(hosts,1):
        rows.append(dict(label="擷取 "+str(i),missing=0,stale=0,rejected=0,errors=h["attempts"]-h["received"]))
    return rows


def category(status, result):
    code = result.get("error",{}).get("code")
    if status>=500:
        return "errors"
    if code in ("STALE_SESSION","SNAPSHOT_CHANGED"):
        return "stale"
    if status==404:
        return "missing"
    if status>=400:
        return "rejected"
    if result.get("status")=="empty" or "MISSING_SESSIONS" in result.get("warnings",[]):
        return "missing"
    return "ok"


class Diagnostics:
    def __init__(self):
        self.lock = Lock()
        self.rows = deque(maxlen=512)
        self.cache = OrderedDict()
        self.hits = self.misses = self.generation = 0
        self.labels = {}

    def clear(self):
        with self.lock:
            self.rows.clear()
            self.labels.clear()
            self.cache.clear()
            self.generation += 1
            self.hits = self.misses = 0

    def history(self, key, build):
        with self.lock:
            epoch = self.generation
            if key in self.cache:
                self.hits += 1
                self.cache.move_to_end(key)
                return dict(self.cache[key])
            self.misses += 1
        result = build()
        with self.lock:
            if epoch == self.generation:
                self.cache[key] = dict(result)
                # Hold one complete 20-symbol batch across cursor pages.
                if len(self.cache)>20:
                    self.cache.popitem(last=False)
        return result

    def alias(self, ident):
        if not ident:
            return None
        if ident not in self.labels:
            if len(self.labels)>=512:
                self.labels.pop(next(iter(self.labels)))
            self.labels[ident] = secrets.token_hex(5)
        return self.labels[ident]

    def locate(self, alias, jobs):
        with self.lock:
            return next((j["id"] for j in jobs if alias and self.labels.get(j["id"]) == alias), None)

    def record(self, route, status, response, elapsed, job=None):
        name = {"/layouts":"版面","/market/query":"行情查詢"}.get(route,"其他")
        if route=="/jobs" or route.startswith("/jobs/"):
            name = "資料任務"
        with self.lock:
            self.rows.append(dict(service=name, outcome=category(status,response), ms=round(elapsed*1000,3),
                                  status=status, task=self.alias(job)))

    def view(self, jobs):
        with self.lock:
            rows = list(self.rows)
            cache = dict(hits=self.hits, misses=self.misses, entries=len(self.cache))
            tasks = [dict(task=self.alias(j["id"]), total=j["total"], done=j["done"],
                          failed=j["counts"]["failed"], conflicts=j["counts"]["conflict"],
                          missing=j.get("gaps"), retries=j.get("retries",0), ms=round(j.get("seconds",0)*1000,3))
                     for j in jobs]
        by_service = defaultdict(list)
        for r in rows:
            by_service[r["service"]].append(r)
        latency = []
        for name, batch in by_service.items():
            times = sorted(r["ms"] for r in batch)
            n = len(times)
            counts = Counter(r["outcome"] for r in batch)
            latency.append(dict(service=name,n=n,p50=times[ceil(.5*n)-1],p95=times[ceil(.95*n)-1],
                                maximum=times[-1], **{k:counts[k] for k in counters()}))
        return dict(latency=latency, cache=cache, tasks=tasks, recent=rows[-50:][::-1])
