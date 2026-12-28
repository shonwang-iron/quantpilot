"""Local UTC clock and source revision ports."""
import re
import subprocess
from pathlib import Path
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def git_revision(*, full=False):
    def git(*args):
        return subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), *args], capture_output=True,
                              timeout=5, check=True).stdout.decode("ascii", errors="replace").strip()

    try:
        commit = git("rev-parse", "HEAD") if full else git("rev-parse", "--short=10", "HEAD")
        if re.fullmatch("[a-f0-9]{10,40}", commit):
            return commit + ("*" if git("status", "--porcelain", "--", "..") else "")
    except (OSError, subprocess.SubprocessError):
        pass
    return "未知"
