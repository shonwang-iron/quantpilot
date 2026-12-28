import math
from datetime import date
from statistics import mean

def quantile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * p
    lo = int(index)
    return ordered[lo] + (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo]) * (index - lo)


def validation(points):
    # Percentage points. Flat return is the out-of-sample baseline.
    errors = [pred-actual for pred, actual, lo, hi in points]
    def direction(x):
        return (x > 0) - (x < 0)
    return dict(origins=len(points), mae_pct=mean(map(abs, errors)) if points else None,
                rmse_pct=math.sqrt(mean(x*x for x in errors)) if points else None,
                coverage=mean(lo <= actual <= hi for _, actual, lo, hi in points) if points else None,
                width_pct=mean(hi-lo for _, _, lo, hi in points) if points else None,
                direction=mean(direction(p) == direction(a) for p, a, _, _ in points) if points else None,
                flat_mae_pct=mean(abs(a) for _, a, _, _ in points) if points else None)


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


HORIZONS = {1: 21, 3: 63, 6: 126, 12: 252, 36: 756}
LABELS = {"growth":"基本面成長","value":"估值區間","cycle":"產業景氣循環","mood":"市場情緒"}
