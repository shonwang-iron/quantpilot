"""Preview an offline exchange bulletin and optionally approve its exact digest."""
import argparse
import json
from pathlib import Path

from quantpilot.domain import calendar_import, sessions


def main():
    parser = argparse.ArgumentParser(description="交易所日曆差異預覽與人工核准")
    parser.add_argument("file", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--approve")
    parser.add_argument("--output", type=Path, default=Path("quant_output/calendars"))
    args = parser.parse_args()
    try:
        packet, report = calendar_import.preview(calendar_import.read(args.file),
                                                 args.evidence.read_bytes(), sessions)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.approve:
            print(calendar_import.save(packet, args.approve, args.output).resolve())
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
