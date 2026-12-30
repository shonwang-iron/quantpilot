"""Chronological, grouped news evaluation. Never fit on the preview or held-out rows."""
from datetime import date
import re
import unicodedata

from .. import compare, sentiment
from ..quant.catalog import digest


def _groups(rows):
    groups, keys = {}, {}
    for i, row in enumerate(sorted(rows, key=lambda r: (r["available_at"], r["id"]))):
        text = unicodedata.normalize("NFKC", row["text"]).casefold()
        aliases = ["text:" + re.sub(r"[\W_]", "", text)]
        if row.get("url"):
            aliases.append("url:" + row["url"])
        matches = {keys[k] for k in aliases if k in keys}
        group = min(matches, default=i)
        groups.setdefault(group, []).append(row)
        for old in matches - {group}:
            groups[group].extend(groups.pop(old))
            keys.update({k: group for k, v in keys.items() if v == old})
        keys.update(dict.fromkeys(aliases, group))
    return groups, keys


def freeze(rows, boundary=None):
    """Use UTC-normalized observations, before global deduplication or conflict removal."""
    if boundary is None:
        dates = sorted({r["available_at"][:10] for r in rows if r.get("label")})
        boundary = dates[len(dates)*3//4] if len(dates)>1 else None
        mode = "automatic"
    else:
        if not isinstance(boundary, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", boundary):
            raise ValueError("測試起日須為 UTC 日期 YYYY-MM-DD")
        date.fromisoformat(boundary)
        mode = "fixed"
    early, late = [], []
    for row in rows:
        (late if boundary and row["available_at"][:10] >= boundary else early).append(row)
    train, seen = _groups(early)
    test, aliases = _groups(late)
    # A holdout URL can bridge several training groups. Never union them retroactively.
    overlaps = {}
    for alias, group in aliases.items():
        if alias in seen:
            overlaps.setdefault(group, set()).add(seen[alias])
    labelled, events = [], []
    for split, groups in (("train", train), ("test", test)):
        for group, members in groups.items():
            first = members[0]
            crossed = overlaps.get(group, ()) if split == "test" else ()
            labels = {r["label"] for r in members if r.get("label")}
            for old in crossed:
                labels.update(r["label"] for r in train[old] if r.get("label"))
            conflict = len(labels)>1 or any("conflicting_labels" in r.get("quality_flags", ()) for r in members)
            if crossed or conflict:
                events.append(dict(split=split, id=first["id"], available=first["available_at"],
                                   size=len(members), overlap=bool(crossed), conflict=conflict))
                continue
            if not first.get("label"):
                continue
            lang = "中文" if re.search(r"[\u3400-\u9fff]", first["text"]) else (
                "英文" if re.search("[a-zA-Z]", first["text"]) else "其他")
            labelled.append(dict(first, language=lang, groupSize=len(members), split=split))
    return dict(schemaVersion=2, labels=list(sentiment.LABELS), testFromUTC=boundary, boundaryMode=mode,
                rows=labelled, inputDigest=digest(rows), grouped=len(rows)-len(train)-len(test),
                qualityEvents=events, trainingDigest=digest([r for r in labelled if r["split"]=="train"]))


def evaluate(rows, predictions, boundary=None):
    data = freeze(rows, boundary)
    train = [r for r in data["rows"] if r["split"] == "train"]
    test = [r for r in data["rows"] if r["split"] == "test"]
    notes, metrics = [], []
    methods = {name: {r["id"]: r["prediction"]["label"] for r in values} for name, values in predictions.items()}
    if data["qualityEvents"]:
        events = data["qualityEvents"]
        notes.append(f"排除 {len(events)} 組，含跨期轉載 {sum(e['overlap'] for e in events)} 組、"
                     f"標註衝突 {sum(e['conflict'] for e in events)} 組，兩者可能重疊。")
    if not test:
        notes.append("測試期沒有可用的獨立標註，請核對 UTC 分界與取樣日期。")
    if set(r["label"] for r in train) == set(sentiment.LABELS):
        model = sentiment.NaiveBayes().fit(train)
        data["vocabulary"] = sorted(model.vocabulary)
        data["fitDigest"] = digest(dict(model="naive-bayes-v1", documents=model.documents,
                                        counts=model.counts, totals=model.totals))
        methods["訓練期貝氏"] = {}
        for r in test:
            p = model.predict(r["text"])
            if p.get("probabilities"):
                methods["訓練期貝氏"][r["id"]] = p["label"]
    else:
        notes.append("訓練期未涵蓋正、中、負三類，停用貝氏模型，保留規則及詞典。")
    for lang in sorted({r["language"] for r in test}):
        subset = [r for r in test if r["language"] == lang]
        if len({r["label"] for r in subset}) < 3:
            notes.append(lang + "測試集未涵蓋三類，分數僅供檢查。")
        for name, labels in methods.items():
            pairs = [(r["label"], labels[r["id"]]) for r in subset if r["id"] in labels]
            metrics.append(dict(language=lang, method=name, total=len(subset), coverage=len(pairs)/len(subset),
                                scores=compare.classification(pairs)))
    return dict(frozen=data, digest=digest(data), training=len(train), test=len(test),
                metrics=metrics, warnings=notes)
