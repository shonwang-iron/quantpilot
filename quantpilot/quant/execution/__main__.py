"""python -m quantpilot.quant.execution VERSION CONFIG.json"""
import argparse
import json
from pathlib import Path

from .replay import run


def main():
    parser = argparse.ArgumentParser(description="使用凍結資料重播離線交易帳本")
    parser.add_argument("version", help="資料補齊工作區的凍結版本")
    parser.add_argument("config", type=Path, help="含交易規則與收盤訊號的 JSON 檔案")
    parser.add_argument("--root", default=Path("research_output"), type=Path)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        result = run(args.root, args.version, config)
    except (OSError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
