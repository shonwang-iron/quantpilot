"""Out-of-sample error monitoring for issued forecasts only."""
from collections import Counter, defaultdict

from .. import catalog
from ..models import metrics, walk


def identity(f):
    return tuple(f.get(k, "未知") for k in
                 ("key", "assetType", "regime", "calendar", "unit", "length", "basis", "currency"))


def assessment(entries):
    """Compare forecasts from the same issue and settlement vintage, never simulated origins."""
    groups, medians = defaultdict(list), {}
    for e in entries:
        f = e["original"]
        key = identity(f)
        if f["model"] == "median":
            medians[key, f["run"], f["origin"], f["target"]] = e
        else:
            groups[key, f["model"], f["version"]].append(e)
    result = []
    for (key, model, version), group in groups.items():
        samples, baseline, ids, skips = [], {}, [], Counter()
        base_version = None
        for entry in sorted(group, key=lambda e: e["original"]["origin"]):
            f = entry["original"]
            if entry["state"] != "已結算":
                skips[entry["state"]] += 1
                continue
            ref = medians.get((key, f["run"], f["origin"], f["target"]))
            if not ref or ref["state"] != "已結算":
                skips["缺同批已結算基準"] += 1
                continue
            b = ref["original"]
            outcome, other = entry["history"][-1], ref["history"][-1]
            if (b["dataVersion"] != f["dataVersion"] or outcome["actual"] != other["actual"]
                    or outcome["dataVersion"] != other["dataVersion"]):
                skips["實際值或版本不同"] += 1
                continue
            if base_version is not None and base_version != b["version"]:
                skips["基準版本不同"] += 1
                continue
            if samples and samples[-1]["maturity"] > f["origin"]:
                skips["預測期間重疊"] += 1
                continue
            base_version = b["version"]
            samples.append(dict(f, **outcome))
            baseline[f["origin"]] = dict(b, **other)
            ids.append([f["id"], outcome["id"], b["id"], other["id"]])
        rolling = walk.monitor(samples,baseline)
        result.append(dict(model=model, method=group[0]["original"]["method"], version=version,
                           assetType=key[1], regime=key[2], calendar=key[3], unit=key[4], length=key[5],
                           basis=key[6], benchmark=base_version, n=len(samples), skipped=dict(skips),
                           modelStats=metrics(samples), baseStats=metrics(list(baseline.values())),
                           pairs=ids, **rolling))
    return dict(groups=result, alerts=sum(r["alert"] for r in result), block=walk.BLOCK,
                repeats=walk.REPEATS, ratio=walk.RATIO, floor=walk.FLOOR,
                signature=catalog.digest([[e["original"]["id"],e["state"],e["history"][-1]["id"] if e["history"] else None]
                                          for e in entries]))
