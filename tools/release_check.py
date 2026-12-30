"""Run from the repository root with python -m tools.release_check [release|offline|browser|bench|linked|comparison|stress|live]."""
import argparse
from contextlib import contextmanager
from datetime import date
import json
import hashlib
from importlib import metadata
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

from quantpilot.quant import catalog
from quantpilot.quant.catalog import recovery
from quantpilot.research import providers, ui_bundle, updates

ROOT = Path(__file__).resolve().parents[1]


def restrict_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname", "socket.gethostbyaddr"):
        address = args[1] if event in ("socket.connect", "socket.sendto") else args[0]
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost", None):
            raise PermissionError("離線驗收禁止外部連線")


def offline():
    # Isolate test imports, process-wide audit hooks and mock environments from release identity checks.
    with tempfile.TemporaryDirectory() as temp:
        summary = Path(temp) / "suite.json"
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.offline_suite", str(summary)],
                       check=True, cwd=ROOT)
        return json.loads(summary.read_text(encoding="utf8"))


def sanitize():
    for key in list(os.environ):
        if key.upper().endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_CREDENTIALS")) or key in (
                "SEC_USER_AGENT", "QUANTPILOT_SENTIMENT_MODEL", "PYTHONPATH"):
            del os.environ[key]
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def run_suite():
    sys.addaudithook(restrict_network)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    differences = []
    for requirement in (ROOT / "requirements-acceptance.txt").read_text(encoding="utf8").splitlines():
        if not requirement or requirement.startswith("#"):
            continue
        package, expected = requirement.split("==")
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            installed = None
        if installed != expected:
            differences.append(dict(package=package, expected=expected, installed=installed))
    files = sorted(ui_bundle.ASSETS.glob("*.js"))
    for file in files:
        subprocess.run(["node", "--check", str(file)], check=True, timeout=20)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    result = unittest.TextTestRunner().run(suite)
    return dict(ok=result.wasSuccessful() and result.testsRun > 0 and not result.skipped and not differences,
                tests=result.testsRun, scripts=len(files), dependencyDifferences=differences, skipped=[test.id() for test, _ in result.skipped],
                failures=[test.id() for test, _ in result.failures + result.errors])


def live():
    """Only probe public, unauthenticated sources. Never store responses or request headers."""
    client = providers.Client()
    checks = []
    for market, symbol, kind in [("TW","2330","股票"), ("TW","0050","ETF"), ("US","AAPL","股票"), ("US","^GSPC","指數")]:
        asset = dict(market=market, symbol=symbol, name=symbol, type=kind)
        item = dict(symbol=symbol, source="TWSE" if market=="TW" else "Yahoo Finance")
        try:
            if market == "TW":
                quote, _ = providers.tw_latest(asset, client)
                day, price = quote["date"], quote["price"]
            else:
                rows, _ = providers.yahoo_prices(asset, client)
                day, price = rows[-1]["date"], rows[-1]["close"]
            age = (date.today() - date.fromisoformat(day)).days
            item.update(date=day, ok=bool(price and price > 0 and 0 <= age <= 7))
            if not item["ok"]:
                item["error"] = "價格或日期過期，請核對休市與來源"
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError) as exc:
            item.update(ok=False, error=type(exc).__name__, status=getattr(exc, "code", None))
        checks.append(item)
    return dict(ok=all(item["ok"] for item in checks), providers=checks)


@contextmanager
def chart_server(linked=False, comparison=False):
    """Keep full chart fixtures independent of the legacy and migration checks."""
    from quantpilot.research.ui import Server
    from tests.test_event_studies import ResearchTests, benchmark
    from tests.test_research_history import TW, document
    case = ResearchTests()
    try:
        case.setUp()
        case.save()
        case.replay(dict(case.cfg, strategies=["hold", "ma"], mode="split", train=35, window=10, reserve=10))
        if linked:
            apple = case.fixture("US-AAPL", case.rows)
            doc = json.loads(apple.read_text(encoding="utf8"))
            doc["asset"]["name"] = "Apple 測試"
            apple.write_text(json.dumps(doc), encoding="utf8")
            idx = case.fixture("TW-IDX.TWII", case.rows)
            doc = json.loads(idx.read_text(encoding="utf8"))
            doc["asset"].update(type="指數", name="合成大盤", currency="點")
            idx.write_text(json.dumps(doc), encoding="utf8")
            from tests.test_event_studies import fact, headline
            doc = json.loads(case.path.read_text(encoding="utf8"))
            stamp = case.rows[-15]["date"]
            clock = stamp+"T16:30:00+08:00"
            filing = fact("revenue", 989898, "2026-03-31", stamp)
            filing["evidence"]["published_at"] = clock
            data = doc["research"]["data"]
            data["facts"] = [filing]
            article = dict(headline(stamp, 876), published_at=clock, event_date=stamp)
            data["events"] = [dict(article, url=article["url"]+str(i)) for i in range(3)]
            data["events"][-1].update(source="延後轉載", obtained=case.rows[-12]["date"]+"T10:00:00+08:00")
            case.path.write_text(json.dumps(doc), encoding="utf8")
        path = case.fixture("TW-0050", benchmark(case.rows, .24))
        doc = json.loads(path.read_text(encoding="utf8"))
        from tests.test_etf_inputs import TARGET, evidence, levels, save
        asset = doc["asset"]
        asset["name"] = "元大測試用產業代理"
        doc["research"]["data"]["fund"] = dict(index=TARGET)
        path.write_text(json.dumps(doc), encoding="utf8")
        component = dict(component="2330", component_name="合成成分", sector="測試產業")
        save(case.root, "etf", [evidence(asset, "2026-06-29", **component, weight=100, complete=True),
                                evidence(asset, **component, weight=45, complete=False)])
        fees = [evidence(asset, metric="年度總費用率", value=.2, unit="%")]
        if linked:
            fees.append(evidence(asset, "2026-06-29", metric="年度總費用率", value=.4, unit="%"))
        save(case.root, "fees", fees)
        save(case.root, "nav", levels(asset))
        save(case.root, "index", [dict(r, url="https://example.org/index") for r in levels(asset)])
        # Separate asset to exercise missing volume, payment and publication even without a bar gap.
        path = case.root / "TW-2454" / case.stamp
        path.mkdir(parents=True)
        doc = document(dict(TW, symbol="2454"))
        data = doc["research"]["data"]
        next(r for r in data["prices"] if r["date"]=="2025-08-05")["volume"] = 0
        data["sources"][0]["actions"] = [dict(date="2025-08-05", kind="dividends", value=2)]
        data["facts"] = [dict(metric="eps",period="2025-06-30",unit="元/股",value=1)]
        (path/"report.json").write_text(json.dumps(doc), encoding="utf8")
        (path/"dashboard.html").touch()
        if comparison:
            # Synthetic, distinct local reports. The first peer has one missing session.
            for n in range(1, 20):
                rows = [dict(r, adjusted=r["close"]*(1+n*i/100000))
                        for i,r in enumerate(case.rows[-252:]) if n != 1 or i != 222]
                path = case.fixture(f"TW-{9000+n}", rows)
                doc = json.loads(path.read_text(encoding="utf8"))
                doc["asset"]["name"] = f"合成比較 {n}"
                path.write_text(json.dumps(doc), encoding="utf8")
        with Server(("127.0.0.1", 0), case.root) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield server.server_port
            finally:
                server.shutdown()
                thread.join()
    finally:
        case.doCleanups()


def browser(executable, evidence=None, *, bench=False):
    from quantpilot.research.ui import Server
    from tests.test_research_history import TW, US, document
    assets = [TW, US, dict(TW, symbol="0050", type="ETF"), dict(US, symbol="SPX", type="指數")]
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        root = Path(folder).resolve() / "research_output"
        for asset in assets:
            key = asset["market"] + "-" + asset["symbol"]
            dest = root / key / "20261218T210000000000Z"
            dest.mkdir(parents=True)
            legacy = document(asset)
            for bar in legacy["research"]["data"]["prices"]:
                bar["volume"] = 100000
            (dest / "report.json").write_text(json.dumps(legacy), encoding="utf8")
            (dest / "dashboard.html").write_text("<main>舊版合成報告</main>", encoding="utf8")
        with catalog.execution(root, dict(task="fixture")):
            pass
        with Server(("127.0.0.1", 0), root) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                comparison = str(bench).startswith("compare-")
                with chart_server(bench == "linked" or comparison, comparison) as charts:
                    return browser_check(executable, profile, server.server_port, charts, evidence, bench)
            finally:
                server.shutdown()
                thread.join()


def browser_check(executable, profile, port, charts, evidence=None, bench=False):
    args = [executable, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--disable-quic", "--proxy-server=http://127.0.0.1:1",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            "--remote-debugging-port=0", "--user-data-dir="+profile, "about:blank"]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        active = Path(profile) / "DevToolsActivePort"
        for _ in range(150):
            if active.is_file() and active.stat().st_size:
                break
            time.sleep(.1)
        debug = int(active.read_text().splitlines()[0])
        result = subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), str(debug), str(port), str(charts),
                                 str(evidence) if evidence else "", bench or "release"],
                                check=True, stdout=subprocess.PIPE, timeout=420 if bench == 'budget' else 180)
        return json.loads(result.stdout)
    finally:
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)


def suite_digest():
    inputs = [ROOT / "requirements-acceptance.txt"]
    for folder in ("tests", "tools"):
        inputs.extend(sorted((ROOT / folder).glob("*.py")))
    inputs.extend(sorted((ROOT / "tools").glob("*.mjs")))
    inputs.extend(sorted((ROOT / "tests").glob("*.js")))
    inputs.extend(sorted((ROOT / "tests/golden").glob("*.json")))
    return catalog.digest([(p.relative_to(ROOT).as_posix(), recovery.sha256(p)) for p in inputs])


def comparison_passed(runs):
    if [r["count"] for r in runs] != [1, 5, 20]:
        return False
    for r in runs:
        if (r["blocked"] or r["duplicates"] or not r["ok"] or r["pages"] != (2 if r["count"] == 20 else 1)
                or r["common"] < 2 or r["count"] == 1 and not r["projectionAndCancel"]):
            return False
        for phase in ("cold", "warm"):
            sample = r[phase]
            if (any(sample[k]["n"] != 10 for k in ("query","projection","render"))
                    or not 0 < sample["query"]["p95"] < 500):
                return False
    return True


def comparison_check(executable, evidence):
    # Separate disposable profiles and servers keep each run inside the normal local API quota.
    runs = [browser(executable, evidence, bench=f"compare-{n}") for n in (1, 5, 20)]
    return dict(ok=comparison_passed(runs), runs=runs)


def phases(mode, executable, evidence):
    from . import release_stress
    if mode == "live":
        return live()
    sys.addaudithook(restrict_network)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    if mode in ("bench", "linked"):
        return browser(executable, evidence, bench=mode)
    tasks = dict(offline=offline, stress=release_stress.check, browser=lambda: browser(executable, evidence),
                 linked=lambda: browser(executable, evidence, bench="linked"),
                 comparison=lambda: comparison_check(executable, evidence))
    if mode != "release":
        return tasks[mode]()
    results = {}
    for key, task in tasks.items():
        start = time.perf_counter()
        try:
            results[key] = task()
        except Exception as exc:
            print(key, exc, file=sys.stderr)
            results[key] = dict(ok=False, error=type(exc).__name__)
        results[key]["seconds"] = round(time.perf_counter()-start, 3)
    return dict(ok=all(r["ok"] for r in results.values()), stages=results)


def main():
    parser = argparse.ArgumentParser(description="QuantPilot 發布驗收")
    parser.add_argument("mode", choices=("offline","browser","stress","bench","linked","comparison","release","live"), default="offline", nargs="?")
    parser.add_argument("--browser", default=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    args = parser.parse_args()
    os.chdir(ROOT)
    sanitize()
    report = dict(mode=args.mode, started=catalog.now(), version=ui_bundle.VERSION,
                  commit=ui_bundle.git_revision(), build=ui_bundle.build_id(ui_bundle.signature()),
                  suiteDigest=suite_digest(), schema=recovery.VERSION, python=platform.python_version(), sqlite=sqlite3.sqlite_version)
    folder = ROOT / "quant_output" / "acceptance"
    folder.mkdir(parents=True, exist_ok=True)
    name = report["started"][:19].replace(":", "") + "-" + args.mode + "-" + uuid.uuid4().hex[:8]
    try:
        if args.mode != "live":
            report["node"] = subprocess.check_output(["node", "--version"], text=True, timeout=10).strip()
        result = phases(args.mode, args.browser, folder/name)
        report.update(result)
        report["endBuild"] = ui_bundle.build_id(ui_bundle.signature())
        report["endCommit"] = ui_bundle.git_revision()
        report["endSuiteDigest"] = suite_digest()
        if (report["build"] != report["endBuild"] or report["commit"] != report["endCommit"]
                or report["suiteDigest"] != report["endSuiteDigest"]):
            report.update(ok=False, error="驗收期間程式版本已變動，請重跑")
        if report["ok"] and args.mode == "release":
            manifest = folder / name / "quantpilot-version.json"
            manifest.write_text(json.dumps(updates.current(), ensure_ascii=False, indent=2), encoding="utf8")
            report["versionFile"] = dict(file=manifest.name, sha256=recovery.sha256(manifest))
    except Exception as exc:
        report.update(ok=False, error=type(exc).__name__)
        print(exc, file=sys.stderr)
    report["finished"] = catalog.now()
    file = folder / (name + ".json")
    data = json.dumps(report, ensure_ascii=False, indent=2)
    file.write_text(data, encoding="utf8")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    file.with_suffix(".sha256").write_text(f"{digest}  {file.name}\n", encoding="ascii")
    print(data, file)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
