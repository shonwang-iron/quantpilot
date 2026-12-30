"""Phase 7 offline checks. No installation, publication, scheduling or user data."""
import argparse
import ast
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

from . import baseline, release_check as rc, release_package as pkg, rollback_check

ROOT = rc.ROOT
COUNTS = (1260, 5000, 50000, 100000)
BUDGETS = {"api": (100, 500), "cursor": (40, 50), "zoom": (10, 100)}
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def pins(root=ROOT):
    locked, required = {}, set()
    for path in root.glob("requirements-*.txt"):
        for raw in path.read_text(encoding="utf8").splitlines():
            line = raw.split("#")[0].strip()
            if not line:
                continue
            if path.name == "requirements-acceptance.txt":
                rule = re.fullmatch(r"([\w.-]+)==([\w.]+)", line)
                if not rule or rule[1].lower() in {p.lower() for p in locked}:
                    raise ValueError("驗收相依清單無效")
                locked[rule[1]] = rule[2]
            elif re.fullmatch(r"-r requirements-[a-z]+\.txt", line):
                if not (root/line[3:]).is_file():
                    raise ValueError("缺少需求檔")
            else:
                rule = re.fullmatch(r"([\w.-]+)(?:==|>=)[\d.]+(?:,<[\d.]+)?", line)
                if not rule:
                    raise ValueError("未審查的相依項目")
                required.add(rule[1])
    if not locked or required - locked.keys():
        raise ValueError("驗收清單缺少 " + str(sorted(required - locked.keys())))
    return locked


def quick():
    locked = pins()
    scripts = []
    for directory in ("quantpilot", "tools", "tests"):
        for path in sorted((ROOT/directory).rglob("*")):
            if path.suffix == ".py":
                ast.parse(path.read_bytes(), filename=str(path))
            if path.suffix in (".js", ".mjs"):
                scripts.append(path)
    for path in scripts:
        subprocess.run(["node", "--check", str(path)], check=True, timeout=20)
    suite = unittest.defaultTestLoader.loadTestsFromNames([
        "tests.test_updates", "tests.test_v2_contracts", "tests.test_release_check", "tests.test_candidate",
        "tests.test_release_review", "tests.test_linked_charts"])
    result = unittest.TextTestRunner().run(suite)
    return dict(ok=result.wasSuccessful() and result.testsRun > 0 and not result.skipped,
                tests=result.testsRun, scripts=len(scripts), dependencies=len(locked),
                skipped=[t.id() for t, _ in result.skipped],
                failures=[t.id() for t, _ in result.errors + result.failures])


def isolated_quick():
    # Unit tests may clear process-wide environment variables, including Git configuration.
    child = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "tools.v2_acceptance", "quick"],
                           cwd=ROOT, stdout=subprocess.PIPE, timeout=300)
    result = json.loads(child.stdout)
    result["ok"] = result["ok"] and child.returncode == 0
    return result


def percentile(values):
    ordered = sorted(values)
    return dict(n=len(values), p50=ordered[math.ceil(.5*len(values))-1],
                p95=ordered[math.ceil(.95*len(values))-1])


def violations(startup, rounds):
    errors = []
    expected = [(n, i) for n in COUNTS for i in range(1, 4)]
    if [(r["count"], r["round"]) for r in rounds] != expected:
        errors.append("組別或輪次不完整")
    for name in ("cold", "warm"):
        sample = startup[name]
        if sample["n"] != 20 or not 0 < sample["p95"] < 3000:
            errors.append(f"{name} 首屏 {sample}，要求 20 次且 P95 < 3000 ms")
    digests = {}
    for row in rounds:
        label = f'{row["count"]} #{row["round"]}'
        if digests.setdefault(row["count"], row["digest"]) != row["digest"]:
            errors.append(label+" 夾具變動")
        for key, (n, limit) in BUDGETS.items():
            sample = row[key]
            if sample["n"] != n or not 0 < sample["p95"] < limit:
                errors.append(f"{label} {key} {sample}，要求 {n} 次且 P95 < {limit} ms")
        if row["queries"] != 1:
            errors.append(label+" 查詢數異常")
        longest = max(row["longTasks"], default=0)
        if longest > 200:
            errors.append(f"{label} 主執行緒 {longest} ms > 200 ms")
    return errors


def performance(executable):
    samples = []
    with tempfile.TemporaryDirectory() as evidence, rc.chart_server(True) as port:
        progress = Path(evidence)/"progress.json"
        def measure(mode):
            progress.write_text("{}", encoding="utf8")
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
                return rc.browser_check(executable, profile, port, port, evidence, bench=mode)
        try:
            for i in range(20):
                stage = f"startup-{i+1}"
                samples.append(measure("startup"))
            stage = "budget"
            report = measure("budget")
        except Exception as exc:
            try:
                partial = json.loads(progress.read_bytes())
            except (ValueError, OSError):
                partial = {}
            return dict(ok=False, error=type(exc).__name__, failedStage=stage, samples=samples,
                        partial=partial, fixture="TC-PERF-001.v1")
    startup = {k:percentile([r[k] for r in samples]) for k in ("cold", "warm")}
    failures = violations(startup, report["rounds"])
    if any(s["blocked"] or not s["ok"] or s["browser"] != report["browser"] for s in samples):
        failures.append("冷暖啟動環境異常")
    report.update(ok=report["ok"] and not failures and not report["blocked"], startup=startup,
                  samples=samples, violations=failures, fixture="TC-PERF-001.v1", platform=platform.platform(),
                  diskBytes=shutil.disk_usage(ROOT).total)
    return report


def identity():
    if pkg.git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("工作目錄有變更，請從乾淨提交驗收")
    if pkg.git("rev-parse", "v1.49.0^{commit}") != pkg.V1:
        raise ValueError("回退標籤不符")
    return dict(commit=pkg.git("rev-parse", "HEAD"), suiteDigest=rc.suite_digest(),
                build=rc.ui_bundle.build_id(rc.ui_bundle.signature()))


def regression(executable, folder):
    info = dict(mode="release", **identity(), version=rc.ui_bundle.VERSION, schema=rc.recovery.VERSION,
                python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                node=subprocess.check_output(["node", "--version"], text=True, timeout=10).strip())
    info.update(rc.phases("release", executable, folder/"desktop"))
    for key, value in identity().items():
        info["end"+key[0].upper()+key[1:]] = value
    if info["ok"]:
        try:
            baseline.summary(info)
            if info["stages"]["linked"]["blocked"] or info["stages"]["browser"]["chartViews"] != 19:
                raise ValueError("連動或圖表覆蓋不足")
        except ValueError as exc:
            info.update(ok=False, error=str(exc))
    return info


def candidate(executable):
    source = identity()
    version = rc.updates.current()["version"]
    folder = ROOT/"quant_output"/"acceptance"/("candidate-"+source["commit"][:10]+"-"+uuid.uuid4().hex[:8])
    folder.mkdir(parents=True)
    print(folder, flush=True)
    report = dict(**source, version=version, started=rc.catalog.now(), stages={}, releaseReady=False,
                  pending=["負責人確認同一 SHA、乾淨桌機與零未解 P0", "專案、相依、資料與模型授權複核"])
    if (pkg.archive(source["commit"], folder/"candidate.zip") != version
            or pkg.archive(pkg.V1, folder/"rollback.zip") != "1.49.0"):
        raise ValueError("封存版本不符")
    pkg.inventory(folder, pins())
    shutil.copyfile(ROOT/"docs"/"release.md", folder/"changes.md")
    tasks = dict(quick=isolated_quick, restore=lambda:rollback_check.drill(folder, version),
                 regression=lambda:regression(executable, folder), performance=lambda:performance(executable))
    for key, task in tasks.items():
        print(key, flush=True)
        try:
            result = task()
        except Exception as exc:
            print(key, type(exc).__name__, exc, file=sys.stderr)
            result = dict(ok=False, error=type(exc).__name__)
        report["stages"][key] = result
        pkg.write(folder/"checks.json", report)
    failed = [k for k, v in report["stages"].items() if not v["ok"]]
    if identity() != source:
        raise ValueError("驗收期間原始碼或版本變更")
    report.update(ok=not failed, failed=failed, finished=rc.catalog.now())
    pkg.write(folder/"checks.json", report)
    expected = pkg.seal(folder, source["commit"])
    pkg.verify(folder, source["commit"], expected)
    from .release_review import template
    pkg.write(folder/"review-template.json", template(source["commit"], version, expected))
    return dict(ok=not failed, failed=failed, commit=source["commit"], version=version, manifest=expected,
                pending=report["pending"], releaseReady=False)


def main():
    parser = argparse.ArgumentParser(description="QuantPilot 離線發行驗收")
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("quick")
    commands.add_parser("candidate").add_argument("--browser", default=EDGE)
    verify = commands.add_parser("verify")
    verify.add_argument("folder", type=Path)
    verify.add_argument("--commit", required=True)
    verify.add_argument("--sha256", required=True)
    args = parser.parse_args()
    rc.sanitize()
    sys.addaudithook(rc.restrict_network)
    if args.mode == "verify":
        report = pkg.verify(args.folder, args.commit, args.sha256)
        result = dict(ok=report["ok"], integrity=True, failed=report["failed"], releaseReady=False)
    else:
        os.chdir(ROOT)
        result = quick() if args.mode == "quick" else candidate(args.browser)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
