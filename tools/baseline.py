"""Compare two offline release artifacts, emitting only stable, portable evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def require(ok, message):
    if not ok:
        raise ValueError(message)


def summary(report):
    require(report["mode"] == "release" and report["ok"], "需使用通過的完整驗收")
    keys = ("version", "commit", "build", "suiteDigest", "schema", "python", "sqlite", "node")
    result = {k: report[k] for k in keys}
    require(re.fullmatch("[a-f0-9]{10,40}", result["commit"]), "需使用乾淨提交")
    for k in ("commit", "build", "suiteDigest"):
        require(result[k] == report["end"+k[0].upper()+k[1:]], "驗收過程版本變動")
    stages = report["stages"]
    test, stress, browser = (stages[k] for k in ("offline", "stress", "browser"))
    require(all(s["ok"] for s in stages.values()) and test["tests"] > 0 and not
            (test["failures"] or test["skipped"] or test["dependencyDifferences"]), "測試或相依狀態不符")
    result.update(tests=test["tests"], scripts=test["scripts"], inputDigest=stress["inputDigest"])
    for k in ("batch", "candidates"):
        task = stress[k]
        require(task["ok"], "壓力測試失敗")
        result[k] = {field: task["cold"][field] for field in ("count", "sha256")}
        require(all(task["warm"][f] == v for f, v in result[k].items()), "冷熱結果不同")
    require(not browser["blocked"] and browser["originalTrace"] == browser["restoredTrace"], "離線還原差異")
    result.update({k: browser[k] for k in ("browser", "chartViews", "views", "keys")})
    result.update({k: browser["originalTrace"][k] for k in ("html", "trade")})
    return result


def compare(paths):
    results, hashes = [], []
    for path in paths:
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        require(path.with_suffix(".sha256").read_text().split()[0] == digest, "報告校驗失敗")
        hashes.append(digest)
        results.append(summary(json.loads(content)))
    require(len(results) == 2 and len(set(hashes)) == 2, "請提供兩次獨立驗收")
    require(results[0] == results[1], "兩次驗收環境或業務結果不同")
    return dict(reports=sorted(hashes), stable=results[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reports", type=Path, nargs=2)
    print(json.dumps(compare(parser.parse_args().reports), ensure_ascii=False, indent=2))
