"""Offline release review. Never change the candidate, install it, tag or publish."""
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

from . import baseline, release_check, release_package as pkg, rollback_check

RIGHTS = ("project", "dependencies", "data", "models")
FORMAT = "quantpilot.release-review.v1"
RECORD = "quantpilot.release-decision.v1"


def template(commit, version, manifest):
    return dict(format=FORMAT, commit=commit, version=version, manifest=manifest,
                owner="", reviewedAt="", decision="pending", openP0=None, p0Evidence="",
                cleanDesktop=False, desktopEvidence="", rollbackCopy=False, rollbackEvidence="",
                rights={name:dict(status="pending", reviewer="", evidence="") for name in RIGHTS})


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("審查文件欄位重複")
    return obj


def load(path, expected=None):
    raw = path.read_bytes()
    if expected is not None and sha256(raw).hexdigest() != expected:
        raise ValueError("審查紀錄雜湊不符")
    return json.loads(raw, object_pairs_hook=unique)


def has_reference(value):
    return isinstance(value, str) and value.isprintable() and bool(value.strip())


def blockers(form, commit, version, manifest):
    required = template(commit, version, manifest)
    if (form.keys() != required.keys() or form["rights"].keys() != required["rights"].keys()
            or any(form[k] != required[k] for k in ("format", "commit", "version", "manifest"))):
        raise ValueError("審查表格式、提交、版本或清單不符")
    reasons = []
    if form["decision"] != "approved" or not has_reference(form["owner"]):
        reasons.append("負責人未核准")
    try:
        stamp = datetime.fromisoformat(form["reviewedAt"].replace("Z", "+00:00"))
        if not stamp.tzinfo or stamp > datetime.now(timezone.utc):
            raise ValueError
    except (AttributeError, ValueError):
        reasons.append("需有效的含時區審查時間")
    if type(form["openP0"]) is not int or form["openP0"] != 0 or not has_reference(form["p0Evidence"]):
        reasons.append("未解 P0 尚未確認歸零")
    for flag, ref, message in (("cleanDesktop","desktopEvidence","目標桌機未確認"),
                               ("rollbackCopy","rollbackEvidence","原版與資料副本未確認")):
        if form[flag] is not True or not has_reference(form[ref]):
            reasons.append(message)
    for name, row in form["rights"].items():
        if (row.keys() != required["rights"][name].keys() or row["status"] != "approved"
                or not has_reference(row["reviewer"]) or not has_reference(row["evidence"])):
            reasons.append("權利未核對 · "+name)
    return sorted(reasons)


def check_drill(result, version):
    steps = result["steps"]
    if result["ok"] is not True or set(steps) != {"save", "trial", "reopen"}:
        raise ValueError("回退演練不完整")
    evidence = steps["save"]["evidence"]
    for name in ("checksum", "trades", "report", "html", "backup"):
        if not re.fullmatch("[a-f0-9]{64}", evidence[name]):
            raise ValueError("缺少回退雜湊")
    for step, value in steps.items():
        if (not has_reference(evidence["run"]) or value["evidence"] != evidence
                or value["version"] != (version if step == "trial" else "1.49.0")):
            raise ValueError("跨版還原版本或內容不一致")


def check_acceptance(report):
    from .v2_acceptance import percentile, violations

    stages = report["stages"]
    if (report["ok"] is not True or report["failed"] != []
            or set(stages) != {"quick", "regression", "restore", "performance"}
            or any(row["ok"] is not True for row in stages.values())):
        raise ValueError("完整候選驗收未通過")
    for group in (stages["quick"], stages["regression"]["stages"]["offline"]):
        if (type(group["tests"]) is not int or group["tests"] < 1 or group["skipped"] != []
                or group["failures"] != [] or group.get("dependencyDifferences", []) != []):
            raise ValueError("缺少測試、跳過、失敗或套件版本不同")
    regression = stages["regression"]
    if any(regression[k] != report[k] for k in ("version", "commit", "suiteDigest", "build")):
        raise ValueError("回歸與候選來源不同")
    expected = {"offline", "stress", "browser", "linked", "comparison"}
    if (regression["ok"] is not True or set(regression["stages"]) != expected
            or any(r["ok"] is not True for r in regression["stages"].values())):
        raise ValueError("缺少完整回歸紀錄")
    if not release_check.comparison_passed(regression["stages"]["comparison"]["runs"]):
        raise ValueError("本機多檔查詢缺少驗收或超出延遲預算")
    summary = baseline.summary(regression)
    if summary["chartViews"] != 19 or regression["stages"]["linked"]["blocked"] != 0:
        raise ValueError("桌機或連動驗收不完整")
    check_drill(stages["restore"], report["version"])
    perf = stages["performance"]
    samples = perf["samples"]
    if (perf["blocked"] != 0 or perf["violations"] != [] or len(samples) != 20
            or any(s["ok"] is not True or s["blocked"] != 0 or s["browser"] != perf["browser"] for s in samples)):
        raise ValueError("桌機量測不完整")
    startup = {k:percentile([r[k] for r in samples]) for k in ("cold","warm")}
    if startup != perf["startup"] or violations(startup, perf["rounds"]):
        raise ValueError("效能預算未通過")
    for group in samples+[perf]:
        probes = group["probes"]
        if len(probes) != (12 if group is perf else 2) or any(
                p["probe"]["reason"] != "ok" or p["probe"]["status"] != 200 for p in probes):
            raise ValueError("啟動版本驗證失敗")
    return dict(tests=summary["tests"], build=summary["build"], suiteDigest=summary["suiteDigest"],
                chartViews=summary["chartViews"], startup=startup, rounds=len(perf["rounds"]))


def check_inventory(folder, version):
    with ZipFile(folder/"candidate.zip") as archive:
        lines = archive.read("requirements-acceptance.txt").decode("utf8").splitlines()
    pins = dict(line.split("==") for line in lines if line and not line.startswith("#"))
    items = load(folder/"sbom.json")["components"]
    versions = {row["name"]:row["version"] for row in items}
    if (not pins or len(versions) != len(items)
            or versions.keys() != pins.keys() | {"echarts","lightweight-charts"}
            or any(versions[k] != v for k,v in pins.items())):
        raise ValueError("套件清冊缺件或版本不符")
    for item in items:
        if item["name"] in pins:
            props = {p["name"]:p["value"] for p in item["properties"]}
            if props["quantpilot:installed"] != item["version"]:
                raise ValueError("驗收套件實際安裝版本不符")
    with (folder/"licenses.tsv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if len(rows) != len(items)+1 or {r["name"]:r["version"] for r in rows} != dict(versions, QuantPilot=version):
        raise ValueError("授權表與相依清冊不一致")
    return len(rows)


def validate(folder, commit, version, manifest):
    report = pkg.verify(folder, commit, manifest)
    if report["version"] != version:
        raise ValueError("指定版本與候選包不同")
    summary = check_acceptance(report)
    summary["licenseRows"] = check_inventory(folder, version)
    summary["files"] = load(folder/"candidate.json", manifest)["files"]
    return summary


def decision(form, commit, version, manifest, acceptance, drill):
    reasons = blockers(form, commit, version, manifest)
    check_drill(drill, version)
    approved = not reasons
    if not pkg.updates.version_key(version)[3]:
        reasons.append("測試版本不得正式放行")
    return dict(format=RECORD, review=form, acceptance=acceptance, rollback=drill,
                reviewApproved=approved, releaseReady=not reasons, blockers=reasons)


def assess(folder, commit, version, manifest, form, output):
    # Take a private, verified copy before executing either archive. Never read user databases.
    blockers(form, commit, version, manifest)
    if output.exists():
        raise FileExistsError("請保留既有審查紀錄，改用新檔名")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        for name in pkg.FILES | {"candidate.json"}:
            path = folder/name
            if path.is_symlink() or not path.is_file():
                raise ValueError("缺少候選檔案或含連結 "+name)
            shutil.copyfile(path, work/name)
        summary = validate(work, commit, version, manifest)
        drill = rollback_check.drill(work, version)
    record = decision(form, commit, version, manifest, summary, drill)
    record.update(recordedAt=datetime.now(timezone.utc).isoformat(), python=platform.python_version())
    raw = (json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+"\n").encode()
    with output.open("xb") as target:
        target.write(raw)
    return record, sha256(raw).hexdigest()


def verify(folder, commit, version, manifest, path, expected):
    record = load(path, expected)
    current = validate(folder, commit, version, manifest)
    checked = decision(record["review"], commit, version, manifest, current, record["rollback"])
    if (record.keys() != checked.keys() | {"recordedAt", "python"}
            or any(record[k] != value for k,value in checked.items())):
        raise ValueError("審查結論與驗收證據不一致")
    return checked, expected


def main():
    parser = argparse.ArgumentParser(description="離線發行審查與回退核驗，不發布版本")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("assess", "verify"):
        cmd = commands.add_parser(name)
        cmd.add_argument("folder", type=Path)
        cmd.add_argument("--commit", required=True)
        cmd.add_argument("--version", required=True)
        cmd.add_argument("--sha256", required=True, help="獨立取得的候選清單 SHA-256")
        cmd.add_argument("--record", required=True, type=Path)
        if name == "assess":
            cmd.add_argument("--review", type=Path, help="省略時只演練，所有人工欄位均待審")
        else:
            cmd.add_argument("--record-sha256", required=True)
    args = parser.parse_args()
    release_check.sanitize()
    sys.addaudithook(release_check.restrict_network)
    identity = args.commit, args.version, args.sha256
    try:
        if args.action == "assess":
            form = load(args.review) if args.review else template(*identity)
            result, digest = assess(args.folder, *identity, form, args.record)
        else:
            result, digest = verify(args.folder, *identity, args.record, args.record_sha256)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, BadZipFile, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(releaseReady=False, error=str(exc) if isinstance(exc, ValueError)
                              else type(exc).__name__), ensure_ascii=False))
        return 1
    print(json.dumps(dict(recordSHA256=digest, integrity=True, rollback=True,
                          reviewApproved=result["reviewApproved"], releaseReady=result["releaseReady"],
                          blockers=result["blockers"]), ensure_ascii=False))
    return 0 if result["releaseReady"] else 2


if __name__ == "__main__":
    sys.exit(main())
