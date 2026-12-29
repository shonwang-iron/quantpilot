"""Chronological, grouped news evaluation. Never fit on the preview or held-out rows."""
import re
import unicodedata

from .. import compare, sentiment
from ..quant.catalog import digest


def freeze(rows):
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
    labelled = []
    for members in groups.values():
        first = members[0]
        if not first.get("label") or any(
                r.get("label") not in (None, "", first["label"]) or "conflicting_labels" in r.get("quality_flags", ())
                for r in members):
            continue
        lang = "中文" if re.search(r"[\u3400-\u9fff]", first["text"]) else (
            "英文" if re.search("[a-zA-Z]", first["text"]) else "其他")
        labelled.append(dict(first, language=lang, groupSize=len(members)))
    days = sorted({r["available_at"][:10] for r in labelled})
    boundary = days[max(1, len(days)*3//4)] if len(days) > 1 else None
    for r in labelled:
        r["split"] = "test" if boundary and r["available_at"][:10] >= boundary else "train"
    return dict(schemaVersion=1, labels=list(sentiment.LABELS), testFromUTC=boundary, rows=labelled,
                inputDigest=digest(rows), grouped=len(rows)-len(groups))


def evaluate(rows, predictions):
    data = freeze(rows)
    train = [r for r in data["rows"] if r["split"] == "train"]
    test = [r for r in data["rows"] if r["split"] == "test"]
    notes, metrics = [], []
    methods = {name: {r["id"]: r["prediction"]["label"] for r in values} for name, values in predictions.items()}
    if not test:
        notes.append("至少需要兩個 UTC 日期的人工標註，暫無保留集。")
    if set(r["label"] for r in train) == set(sentiment.LABELS):
        model = sentiment.NaiveBayes().fit(train)
        data["vocabulary"] = sorted(model.vocabulary)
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
