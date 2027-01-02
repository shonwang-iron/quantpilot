"""Build reproducible, tracked-source-only archives. Never install or publish."""
from hashlib import sha256
from importlib import metadata
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
from zipfile import ZipFile, ZipInfo

from quantpilot.research import updates

ROOT = Path(__file__).resolve().parents[1]
V1 = "0414b986f5fbbf7424b622fe446803d15bd87f2e"
FORMAT = "quantpilot.candidate.v2"
FILES = {"candidate.zip", "rollback.zip", "sbom.json", "licenses.tsv", "checks.json", "changes.md"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf8").strip()


def archive(commit, path):
    names = git("ls-tree", "--name-only", commit).splitlines()
    roots = [n for n in names if n in {"quantpilot", "docs", "README.md", "RESEARCH.md", "examples",
                                      "LICENSE", "tests", "tools"} or re.fullmatch(r"requirements-[a-z]+\.txt", n)]
    raw = subprocess.check_output(["git", "archive", "--format=tar", commit, "--", *roots], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tree, ZipFile(path, "x") as out:
        for entry in sorted(tree, key=lambda e: e.name):
            if entry.isdir() or entry.name.endswith("/.gitattributes"):
                continue
            if not entry.isfile() or (entry.name not in {
                    "LICENSE", "quantpilot/research/tutorials/EP01/EP01-master.mp4",
                    "quantpilot/research/tutorials/EP01/EP01.zh-TW.vtt",
                    "quantpilot/research/tutorials/EP02/EP02-master.mp4",
                    "quantpilot/research/tutorials/EP02/EP02.zh-TW.vtt",
                    "quantpilot/research/tutorials/EP03/EP03-master.mp4",
                    "quantpilot/research/tutorials/EP03/EP03.zh-TW.vtt"} and Path(entry.name).suffix.lower() not in {
                    ".md", ".txt", ".py", ".mjs", ".js", ".html", ".css", ".csv", ".json", ".svg", ".jsonl", ".png"}):
                raise ValueError("未審查的檔案 " + entry.name)
            out.writestr(ZipInfo(entry.name), tree.extractfile(entry).read())
        version = updates.parse_catalog(tree.extractfile("quantpilot/research/releases.py").read())
    return version["version"]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)+"\n").encode())


def inventory(folder, pins):
    components, rows = [], ["name\tversion\tscope\tlicense or notice\treview"]
    for name, version in sorted(pins.items()):
        try:
            pkg = metadata.distribution(name)
            info = pkg.metadata
            label = info.get("License-Expression") or info.get("License") or "NOASSERTION"
            if len(label)>100 or not re.fullmatch(r"[A-Za-z0-9 .()+_-]+", label):
                label = "NOASSERTION"
            actual = pkg.version
        except metadata.PackageNotFoundError:
            actual, label = "missing", "NOASSERTION"
        rows.append(f"{name}\t{actual}\tacceptance only\t{label}\tpending")
        components.append(dict(type="library", name=name, version=version, scope="optional",
                               properties=[dict(name="quantpilot:installed", value=actual),
                                           dict(name="quantpilot:licenseMetadata", value=label)]))
    with ZipFile(folder / "candidate.zip") as bundle:
        for name, version in (("echarts", "5.6.0"), ("lightweight-charts", "5.0.9")):
            prefix = "quantpilot/research/vendor/"+name+"/"
            js, = [p for p in bundle.namelist() if p.startswith(prefix) and p.endswith(".js")]
            notices = ["LICENSE.txt", "NOTICE.txt"] + (["LICENSE-d3.txt"] if name == "echarts" else [])
            for file in notices:
                if not bundle.read(prefix+file).strip():
                    raise ValueError("缺授權文件")
            rows.append(f"{name}\t{version}\tbundled\t{prefix}{','.join(notices)}\tpending")
            components.append(dict(type="library", name=name, version=version,
                                   hashes=[{"alg":"SHA-256","content":sha256(bundle.read(js)).hexdigest()}]))
    rows.append("QuantPilot\t"+updates.current()["version"]+"\tsource\tproject rights\tpending")
    (folder/"licenses.tsv").write_bytes(("\n".join(rows)+"\n").encode())
    write(folder/"sbom.json", dict(bomFormat="CycloneDX", specVersion="1.5", version=1, components=components))


def seal(folder, commit):
    index = dict(format=FORMAT, channel="test", commit=commit, version=updates.current()["version"],
                 rollback=V1, models=[], files={p:digest(folder/p) for p in FILES})
    path = folder/"candidate.json"
    write(path, index)
    expected = digest(path)
    (folder/"candidate.sha256").write_bytes(f"{expected}  candidate.json\n".encode("ascii"))
    return expected


def verify(folder, commit, expected):
    # Use the operator's trusted values. Never trust the digest adjacent to the ZIP.
    path = folder/"candidate.json"
    if path.is_symlink() or not re.fullmatch("[a-f0-9]{40}", commit) or digest(path) != expected:
        raise ValueError("來源或清單雜湊不符")
    index = json.loads(path.read_bytes())
    if (index["format"] != FORMAT or index["channel"] != "test" or index["commit"] != commit
            or index["rollback"] != V1 or index["models"] != [] or set(index["files"]) != FILES):
        raise ValueError("發行清單不符")
    for name in sorted(FILES):
        file = folder/name
        if file.is_symlink() or digest(file) != index["files"][name]:
            raise ValueError("檔案校驗失敗 "+name)
    for name, version in (("candidate", index["version"]), ("rollback", "1.49.0")):
        with ZipFile(folder/(name+".zip")) as package:
            if package.testzip() or updates.parse_catalog(package.read(updates.CATALOG))["version"] != version:
                raise ValueError("封存檔版本不符")
    checks = json.loads((folder/"checks.json").read_bytes())
    if checks["commit"] != commit or checks["version"] != index["version"]:
        raise ValueError("驗收來源不符")
    return checks
