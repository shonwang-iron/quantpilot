"""Internal child process for the offline release suite."""
import json
from pathlib import Path
import sys

from .release_check import run_suite


if __name__ == "__main__":
    with Path(sys.argv[1]).open("x", encoding="utf8") as output:
        json.dump(run_suite(), output)
