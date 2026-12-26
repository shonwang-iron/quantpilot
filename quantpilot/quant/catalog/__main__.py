"""Local maintenance commands. No network or in-place restore."""
import argparse
import json
from pathlib import Path
import sqlite3

from . import path, recovery


def main():
    parser = argparse.ArgumentParser(description="QuantPilot 研究資料庫維護")
    parser.add_argument("--root", type=Path, default=Path("research_output"), help="研究輸出目錄")
    sub = parser.add_subparsers(dest="command", required=True)
    for op in ("status", "backup", "migrate", "verify", "restore"):
        task = sub.add_parser(op)
        if op in ("verify", "restore"):
            task.add_argument("file", type=Path, help="備份 SQLite 檔案，旁邊需有同名 JSON")
        if op == "restore":
            task.add_argument("--to", type=Path, required=True, help="全新還原工作目錄")
    args = parser.parse_args()
    try:
        if args.command == "backup":
            result = dict(backup=str(recovery.snapshot(path(args.root))))
        elif args.command == "verify":
            result = recovery.verify(args.file)
        elif args.command == "restore":
            result = dict(restored=str(recovery.restore(args.file, args.to)))
        elif args.command == "migrate":
            result = recovery.migrate(args.root)
        else:
            result = recovery.status(args.root)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
