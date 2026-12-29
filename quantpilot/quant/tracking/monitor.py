"""Out-of-sample error monitoring for issued forecasts only."""
from collections import Counter, defaultdict

from .. import catalog
from ..models import metrics, walk
from ...domain import evaluation


def identity(f):
    return tuple(f.get(k, "未知") for k in
                 ("key", "assetType", "regime", "calendar", "unit", "length", "basis", "currency", "calendarDigest"))


def invalid_pair(entry, ref):
    """Both issue and settlement vintages must agree, even for split registrations."""
    f, b = entry["original"], ref["original"]
    if any(e.get("calendarReview") and not e["calendarReview"].get("approved") for e in (entry,ref)):
        return "日曆待核對"
    if any(e["state"]!="已結算" or not e["history"] for e in (entry,ref)):
        return "尚未共同結算"
    if f.get("referenceVersion", b["version"]) != b["version"]:
        return "基準版本不同"
    outcome, other = entry["history"][-1], ref["history"][-1]
    if (not f.get("dataVersion") or not outcome.get("dataVersion")
            or f["dataVersion"] != b["dataVersion"] or f.get("price") != b.get("price")
            or outcome["dataVersion"] != other["dataVersion"] or outcome["actual"] != other["actual"]
            or outcome.get("realized") != other.get("realized")
            or outcome["maturity"] != f["target"] or other["maturity"] != f["target"]):
        return "實際值或版本不同"
    return None


def comparison(entries):
    """Compare complete issued rosters, never selecting models based on their outcomes."""
    origins = defaultdict(list)
    for entry in entries:
        f = entry["original"]
        origins[identity(f), f["origin"], f["target"]].append(entry)
    cohorts = defaultdict(list)
    for (key, origin, target), group in origins.items():
        roster = tuple(sorted({(e["original"]["model"], e["original"]["version"]) for e in group}))
        releases = tuple(sorted(e["original"].get("modelRelease","legacy") for e in group))
        cohorts[key, roster, releases].append((origin, target, group))
    minimum = evaluation.MIN_TEST
    results = []
    for (key, roster, releases), dates in sorted(cohorts.items(), key=lambda item: str(item[0])):
        models = [k for k, _ in roster]
        samples = {k: [] for k in models}
        pairs, skips = [], Counter()
        names = {}
        for origin, target, group in sorted(dates, key=lambda row: row[:2]):
            by_model = {e["original"]["model"]:e for e in group}
            names.update({model:r["original"]["method"] for model,r in by_model.items()})
            if len(by_model) != len(group):
                skips["同日模型或版本不唯一"] += 1
                continue
            if len(models)<2 or "median" not in by_model:
                skips["缺中位數基準或其他模型"] += 1
                continue
            if any(v in ("未知","無法判定",None,"") for v in key[:8]):
                skips["分組條件不完整"] += 1
                continue
            ordered = [by_model[k] for k in models]
            reasons = [invalid_pair(e,by_model["median"]) for e in ordered]
            if any(reasons):
                skips[next(r for r in reasons if r)] += 1
                continue
            if pairs and origin < pairs[-1]["target"]:
                skips["預測期間重疊"] += 1
                continue
            ids = []
            for entry in ordered:
                f, outcome = entry["original"], entry["history"][-1]
                samples[f["model"]].append(dict(f, **outcome))
                ids.append([f["id"],outcome["id"]])
            pairs.append(dict(origin=origin,target=target,ids=ids))
        n = len(pairs)
        rankings = {}
        if n >= minimum:
            rows = [dict(model=k,method=names[k],version=v,available=True,test=metrics(samples[k]))
                    for k,v in roster]
            rankings = walk.rankings(dict(testOrigins=[p["origin"] for p in pairs],minimum=minimum,rows=rows))
        results.append(dict(key=key[0],assetType=key[1],regime=key[2],calendar=key[3],unit=key[4],
                            length=key[5],basis=key[6],currency=key[7],calendarDigest=key[8],
                            models=[dict(model=k,method=names[k],version=v) for k,v in roster],
                            releases=list(releases),total=len(dates),n=n,remaining=max(0,minimum-n),skipped=dict(skips),
                            pairs=pairs,rankings=rankings))
    return dict(minimum=minimum,groups=results)


def assessment(entries):
    """Compare forecasts from the same issue and settlement vintage, never simulated origins."""
    groups, medians = defaultdict(list), defaultdict(list)
    for e in entries:
        f = e["original"]
        key = identity(f)
        if f["model"] == "median":
            medians[key, f["origin"], f["target"]].append(e)
        else:
            groups[key, f["model"], f["version"], f.get("modelRelease")].append(e)
    result = []
    for (key, model, version, release), group in groups.items():
        samples, baseline, ids, skips = [], {}, [], Counter()
        base_version = None
        for entry in sorted(group, key=lambda e: e["original"]["origin"]):
            f = entry["original"]
            if entry["state"] != "已結算":
                skips[entry["state"]] += 1
                continue
            candidates = medians[key, f["origin"], f["target"]]
            if len(candidates)!=1:
                skips["缺唯一同日基準"] += 1
                continue
            ref = candidates[0]
            if reason := invalid_pair(entry,ref):
                skips[reason] += 1
                continue
            b = ref["original"]
            outcome, other = entry["history"][-1], ref["history"][-1]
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
        result.append(dict(model=model, modelRelease=release, method=group[0]["original"]["method"], version=version,
                           assetType=key[1], regime=key[2], calendar=key[3], unit=key[4], length=key[5],
                           basis=key[6], benchmark=base_version, n=len(samples), skipped=dict(skips),
                           modelStats=metrics(samples), baseStats=metrics(list(baseline.values())),
                           pairs=ids, **rolling))
    return dict(groups=result, alerts=sum(r["alert"] for r in result), block=walk.BLOCK,
                repeats=walk.REPEATS, ratio=walk.RATIO, floor=walk.FLOOR,
                signature=catalog.digest([[e["original"]["id"],e["state"],e["history"][-1]["id"] if e["history"] else None]
                                          for e in entries]))
