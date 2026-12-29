"""Read-only update discovery. Neither a release catalogue nor an imported file is executed."""
import ast
from datetime import datetime, timezone
import http.client
import os
from pathlib import Path
import re
import subprocess
import urllib.request
from ..infra import policy

from . import ui_bundle

FORMAT = "quantpilot.version.v1"
CATALOG = "quantpilot/research/releases.py"
REMOTE = "https://raw.githubusercontent.com/shonwang-iron/quantpilot/main/" + CATALOG
LIMIT = 256 * 1024
MAX_MANIFEST = 16 * 1024


_NUMBER = r"(?:0|[1-9][0-9]{0,5})"
_VERSION = re.compile(rf"({_NUMBER})\.({_NUMBER})\.({_NUMBER})(?:\.beta\.([1-9][0-9]{{0,5}}))?")


def version_key(value):
    """Order beta builds numerically before the stable build of the same version."""
    match = _VERSION.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("版本格式須為三段數字，可加上 .beta.正整數，例如 2.0.0 或 2.0.0.beta.1")
    major, minor, patch, beta = match.groups()
    return int(major), int(minor), int(patch), beta is None, int(beta or 0)


def validate(doc):
    if (not isinstance(doc, dict) or set(doc) != {"format", "app", "version", "title", "changes"}
            or doc["app"] != ui_bundle.APP or doc["format"] != FORMAT):
        raise ValueError("請使用 QuantPilot 版本清單 JSON，不接受研究備份或其他應用程式的檔案")
    version_key(doc["version"])
    changes = doc["changes"]
    if not isinstance(changes, list) or not 1 <= len(changes) <= 12:
        raise ValueError("版本清單缺少更新摘要或項目過多")
    for text in [doc["title"], *changes]:
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 300 or not text.isprintable():
            raise ValueError("版本清單的標題或摘要格式錯誤")
    return doc


def manifest(version, title, changes):
    return validate(dict(format=FORMAT, app=ui_bundle.APP, version=version, title=title, changes=changes))


def current():
    entry = ui_bundle.RELEASES[0]
    return manifest(entry["version"], entry["title"], [text for text, _ in entry["features"]])


def parse_catalog(raw):
    """Read only literal strings in the first release entry, including pre-manifest releases."""
    if len(raw) > LIMIT:
        raise ValueError("版本紀錄過大")
    try:
        tree = ast.parse(raw.decode("utf-8-sig"))
        value, = [node.value for node in tree.body if isinstance(node, ast.Assign)
                  and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                  and node.targets[0].id == "RELEASES"]
        if not isinstance(value, ast.Tuple):
            raise ValueError
        first = value.elts[0]
        if not isinstance(first, ast.Call) or not isinstance(first.func, ast.Name) or first.func.id != "release":
            raise ValueError

        def literal(node):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                raise ValueError
            return node.value

        version, title, *features = first.args
        return manifest(literal(version), literal(title), [literal(item.elts[0]) for item in features])
    except (IndexError, AttributeError, SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("版本紀錄格式不符，無法判斷是否有更新") from exc


def cached():
    # Only local Git objects. Do not fetch missing blobs in a partial clone.
    root = ui_bundle.ASSETS.parents[1]
    if not (root / ".git").exists():
        raise ValueError("找不到本機 Git 版本，請匯入版本清單或手動連網檢查")
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
    try:
        raw = subprocess.run(["git", "-C", str(root), "cat-file", "blob",
                              "refs/remotes/origin/main:" + CATALOG], env=env,
                             capture_output=True, check=True, timeout=4).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("沒有可用的 origin/main 本機紀錄，請匯入清單或手動連網檢查") from exc
    return parse_catalog(raw)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def online():
    policy.Approval(True).require("updates", REMOTE)
    req = urllib.request.Request(REMOTE, headers={"User-Agent": "QuantPilot-UpdateCheck",
                                                 "Cache-Control": "no-cache", "Accept-Encoding": "identity"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=8) as response:
            if response.status != 200 or response.geturl() != REMOTE:
                raise ValueError
            raw = response.read(LIMIT + 1)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise ValueError("無法取得 GitHub main 版本，請確認網路或改用離線清單。未變更程式。") from exc
    return parse_catalog(raw)


def check(bundle, data):
    op = data.get("op")
    candidate = None
    if op == "online" and data.get("confirm") is True and set(data) == {"op", "confirm"}:
        candidate = online()
    elif op == "import" and set(data) == {"op", "manifest"}:
        candidate = validate(data["manifest"])
    elif op == "cached" and set(data) == {"op"}:
        candidate = cached()
    elif op != "local" or set(data) != {"op"}:
        raise ValueError("請選擇檢查方式，連網前須明確同意本次查詢")
    info = bundle.status(refresh=True)
    disk = None
    if info["diskBuild"]:
        try:
            with (Path(ui_bundle.ASSETS) / "releases.py").open("rb") as stream:
                disk = parse_catalog(stream.read(LIMIT+1))["version"]
        except (OSError, ValueError):
            pass
    result = dict(source=op, checked=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  current=current(), disk=disk, build=info["build"], diskBuild=info["diskBuild"],
                  changed=info["changed"], candidate=candidate, status="unknown")
    if candidate:
        installed = version_key(info["version"])
        compared = version_key(candidate["version"])
        result["status"] = "newer" if compared > installed else "older" if compared < installed else "same"
        if compared > installed and disk and version_key(disk) >= compared:
            result["status"] = "restart"
    return result
