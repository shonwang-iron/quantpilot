"""Portable run identity, independent of run ID, output path and wall clock."""
import hashlib
import json
import platform
import sqlite3
from pathlib import Path

from . import indicators, ports, price_basis

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def source(root=ROOT):
    # Hash distributed code, including uncommitted edits. Normalize Git line endings.
    files = [(p.relative_to(root).as_posix(), hashlib.sha256(
        p.read_bytes().replace(b"\r\n", b"\n")).hexdigest())
        for p in sorted(root.rglob("*")) if p.suffix in {".py", ".html", ".css", ".js"} and p.is_file()]
    if not files:
        raise ValueError("找不到可識別的程式來源")
    tree = digest(sorted(files))
    revision = ports.git_revision(full=True) if (root.parent / ".git").exists() else "未知"
    if revision == "未知":
        return dict(kind="distribution", tree=tree, releaseDigest=tree, commit=None, dirty=None)
    return dict(kind="git", tree=tree, commit=revision.rstrip("*"), dirty=revision.endswith("*"))


def build(settings, inputs, model):
    seed = settings.get("seed")
    spec = dict(schema=1, source=source(), model=model, inputs=inputs,
                calendar=settings["calendar"], indicator=settings.get("config", {}).get("indicatorVersion", indicators.VERSION),
                price=price_basis.VERSION,
                timing="strict-before-v2", parameters=settings.get("config", {}),
                seed=seed, randomness="fixed" if seed is not None else "deterministic",
                environment=dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version))
    return dict(spec, digest=digest(spec))


def read(report):
    value = report.get("runManifest")
    if value is None:
        return dict(schema=0, status="舊版缺少執行清單，無法核對程式來源")
    if not isinstance(value, dict) or value.get("digest") != digest(
            {k: v for k, v in value.items() if k != "digest"}):
        raise ValueError("執行清單校驗失敗")
    return value
