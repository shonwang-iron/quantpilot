"""Exercise both extracted source trees with isolated processes and no Git."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def probe(operation, workspace, run):
    from hashlib import sha256
    import io
    import shutil
    from zipfile import BadZipFile

    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            raise PermissionError("禁止外部連線")

    sys.addaudithook(offline)
    from quantpilot.quant import catalog
    from quantpilot.research import backtests, portable, transfer, ui_bundle

    if shutil.which("git") or Path.cwd() not in Path(ui_bundle.__file__).resolve().parents:
        raise RuntimeError("請使用解壓的程式與隔離環境")
    home = workspace / "original"
    backup = workspace / "legacy.zip"
    if operation == "save":
        from tests.test_web_backtest import WebTests
        case = WebTests()
        try:
            case.setUp()
            data = json.loads(case.doc.read_bytes())
            data["asset"]["name"] = "V1 fixture"
            case.doc.write_text(json.dumps(data), encoding="utf8")
            case.doc.with_name("dashboard.html").write_text("<main>V1 合成報告</main>", encoding="utf8")
            run = case.replay()["run"]
            with backup.open("xb") as stream:
                portable.export(case.root, stream)
            shutil.copytree(case.root, home)
        finally:
            case.doCleanups()
    env = transfer.Environments(home)
    if env.active != "original":
        raise ValueError("原環境未保留")
    if operation == "trial":
        try:
            env.receive(io.BytesIO(backup.read_bytes()[:-32]))
        except (ValueError, BadZipFile):
            pass
        else:
            raise ValueError("未拒絕損壞的備份")
        plan = env.receive(backup)
        if not plan["legacy"] or plan["app"] != "1.49.0":
            raise ValueError("來源備份版本不符")
        trial = env.receive(backup, plan["signature"])
        env.activate(dict(id=trial["id"], current="original", confirm=True))
        env = transfer.Environments(home)
        if env.root == home or env.active != trial["id"]:
            raise ValueError("試還原未切換")
    report = backtests.saved(env.root, "open", dict(run=run))
    path, = (env.root / "TW-2330").glob("*/report.json")
    trades = [r["fills"] for r in report["results"]]
    if not any(trades):
        raise ValueError("缺少成交紀錄")
    evidence = dict(run=run, checksum=report["checksum"], trades=catalog.digest(trades),
                    html=sha256(path.with_name("dashboard.html").read_bytes()).hexdigest(),
                    report=sha256(path.read_bytes()).hexdigest(), backup=sha256(backup.read_bytes()).hexdigest())
    if operation == "trial":
        env.activate(dict(current=trial["id"], id="original", confirm=True))
    print(json.dumps(dict(evidence=evidence, version=ui_bundle.VERSION)))


def drill(folder, version):
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        for tree in ("candidate", "rollback"):
            with ZipFile(folder / (tree + ".zip")) as package:
                package.extractall(work / tree)
        results = {}
        run = ""
        for step in ("save", "trial", "reopen"):
            target = "candidate" if step == "trial" else "rollback"
            output = subprocess.check_output(
                [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__).resolve()), step, str(work), run], cwd=work / target,
                env=dict(os.environ, PATH="", PYTHONPATH="", PYTHONNOUSERSITE="1"), timeout=90)
            result = results[step] = json.loads(output)
            if result["version"] != (version if step == "trial" else "1.49.0"):
                raise ValueError("程式版本不符")
            run = result["evidence"]["run"]
        return dict(ok=all(item["evidence"] == results["save"]["evidence"] for item in results.values()),
                    steps=results)


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    probe(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
