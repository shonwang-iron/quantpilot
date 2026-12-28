"""Information readiness, normalized to UTC. A decision requires a strict lead."""
from datetime import datetime, timedelta, timezone
import math


def latest(values, delay=0):
    if type(delay) not in (float, int) or not math.isfinite(delay) or delay < 0:
        raise ValueError("延遲必須是有限非負秒數")
    instants = []
    for value in values:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError("時間必須包含時區")
        instants.append(value.astimezone(timezone.utc))
    return max(instants) + timedelta(seconds=delay)


def before(ready, decision, *, inclusive=False):
    a, b = latest([ready]), latest([decision])
    return a <= b if inclusive else a < b
