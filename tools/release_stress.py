"""Isolated release workloads using the real task queue, execution and accounting engines."""
import time
import tracemalloc

from quantpilot.quant import catalog, validation
from quantpilot.research import backtests, data_tasks
from tests.test_web_backtest import WebTests


def batch(center, items, options):
    job = center.exchange(dict(op="start", items=items, options=options))
    center.worker.join(120)
    if center.running():
        raise TimeoutError("批次工作逾時")
    result = center.exchange(dict(op="status", id=job["id"]))
    if result["state"] != "completed" or result["counts"]["success"] != len(items):
        raise ValueError("批次未全部通過")
    # Verify all checkpoints, not just the worker status.
    return [(item["key"], center.exchange(dict(op="result", id=job["id"], index=i))["groups"])
            for i, item in enumerate(items)]


def grid(packet, config):
    results = []
    for fast in range(1, 11):
        for slow in range(11, 21):
            cfg = validation.options(dict(config, fast=fast, slow=slow, strategies=["ma"]))
            backtests.parameters(cfg)
            spec = backtests.prepare(packet, cfg, True)
            result = backtests.evaluate(spec, "ma", cfg, lambda _: None)
            if not result["equity"]:
                raise ValueError("缺少權益曲線")
            results.append(dict(fast=fast, slow=slow, digest=catalog.digest(result)))
    return results


def measure(fn, expected):
    tracemalloc.start()
    try:
        cpu, start = time.process_time(), time.perf_counter()
        rows = fn()
        elapsed, cost = time.perf_counter()-start, time.process_time()-cpu
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    if len(rows) != expected:
        raise ValueError("壓力測試筆數不符")
    return dict(count=len(rows), seconds=round(elapsed, 6), cpuSeconds=round(cost, 6),
                pythonPeakBytes=peak, sha256=catalog.digest(rows))


def repeat(fn, expected):
    cold, warm = measure(fn, expected), measure(fn, expected)
    return dict(cold=cold, warm=warm, ok=cold["sha256"] == warm["sha256"])


def check():
    # Use a disposable fixture, never the operator's working catalog.
    fixture = WebTests()
    try:
        fixture.setUp()
        keys = [fixture.key, "TW-0050", *[f"TW-{7000+i}" for i in range(18)]]
        for key in keys[1:]:
            fixture.fixture(key, fixture.rows)
        items = [dict(key=k, stamp=fixture.stamp) for k in keys]
        cfg = dict(fixture.cfg, start=fixture.rows[21]["date"])
        options = dict(period="custom", start=cfg["start"], end=cfg["end"], kinds=["prices"])
        center = data_tasks.TaskCenter(fixture.root)
        try:
            health = repeat(lambda: batch(center, items, options), 20)
        finally:
            center.close()
        packet = backtests.packet(fixture.root, cfg)
        trials = repeat(lambda: grid(packet, cfg), 100)
        return dict(ok=health["ok"] and trials["ok"], batch=health, candidates=trials,
                    inputDigest=catalog.digest([packet, items, options, cfg]),
                    scope="合成本機資料，首次及同程序重跑。CPU 為程序秒數，記憶體為 Python 配置尖峰。")
    finally:
        fixture.doCleanups()
