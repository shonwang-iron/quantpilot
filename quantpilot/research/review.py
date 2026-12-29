"""Offline comparisons are consistency checks, never verification of external claims."""

import hashlib
import math
import re
from collections import defaultdict
from urllib.parse import urlsplit

from . import replies
from .industry import safe_url
from .report import METRICS
from .sampling import history_rows


def references(report):
    data = report.get("research", {}).get("data", {})
    facts = defaultdict(set)
    quality = report.get("quality", {})
    if quality.get("date") and quality.get("price") is not None and not quality.get("blocks"):
        facts["收盤價", quality["date"], report["asset"]["currency"]].add(quality["price"])
    rows = [r for r in data.get("facts", []) if (r.get("filed") or "") <= report["date"]]
    for r in rows + history_rows(rows):
        if r.get("value") is not None:
            facts[METRICS.get(r["metric"], r["metric"]), r.get("period"), r.get("unit")].add(r["value"])
    sources = [*data.get("sources", []), *report.get("events", []),
               *(r.get("evidence", {}) for r in rows)]
    return facts, {s["url"] for s in sources if s.get("url")}


def audit(entry, report, reference=None):
    warnings = []
    try:
        obj = replies.parse(entry["answer"], entry.get("format", "text"), entry["key"]) or {}
    except ValueError:
        obj = {}
    comparable = False
    proof = None
    if obj:
        from datetime import datetime, timezone
        from ..application.claims import audit as check_evidence
        from .thesis import domain
        rows = [dict(stance=e["立場"],url=e["來源"],original=e["原件"],excerpt=e["片段"],
                     published=e["發布日"],available_at=e["可用時間"]) for e in obj.get("論證", [])]
        if rows or obj.get("投資論點"):
            cutoff = datetime.strptime(entry["stamp"], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            proof = check_evidence(obj.get("投資論點",""),rows,obj.get("來源",[]),cutoff,domain)
            warnings.extend(proof["gaps"])
        urls = obj.get("來源", []) + [r["來源"] for r in obj.get("主張", [])]
        if obj.get("資料日期") != report["date"]:
            warnings.append("資料日期缺漏或與研究日不符")
        if obj.get("幣別") != report["asset"]["currency"]:
            warnings.append("幣別缺漏或與研究標的不符")
        comparable = not warnings
        numbers, known = reference or references(report)
        for claim in obj.get("主張", []):
            values = numbers.get((claim["指標"], claim["期間"], claim["單位"]), set())
            label = f"{claim['指標']} {claim['期間']} {claim['數值']}{claim['單位']}"
            if not comparable or len(values) != 1:
                warnings.append(label + " · 無唯一可比資料")
            elif math.isclose(claim["數值"], next(iter(values)), rel_tol=1e-9):
                warnings.append(label + " · 與快照數值相符，仍須核對口徑及原文")
            else:
                warnings.append(label + " · 數值不同，快照為 " + str(next(iter(values))))
        cases = defaultdict(dict)
        for r in obj.get("情境", []):
            if r["價格下限"] is not None:
                cases[r["月數"]][r["類型"]] = (r["價格下限"], r["價格上限"])
        for month in {r["月數"] for r in obj.get("情境", [])}:
            rows = cases[month]
            if len(rows) < 3:
                warnings.append(f"{month} 月情境價格不完整")
            pairs = [rows[k] for k in ("悲觀", "基準", "樂觀") if k in rows]
            if any(a > b for axis in zip(*pairs) for a, b in zip(axis, axis[1:])):
                warnings.append(f"{month} 月情境上下界順序異常")
        if not obj.get("風險") or not obj.get("利多"):
            warnings.append("多空論據未完整列出")
        if not obj.get("主張"):
            warnings.append("未提供可逐筆核對的數值主張")
    else:
        _, known = reference or references(report)
        urls = [u for u in re.findall(r'https://[^\s<>"）)。，、]+', entry["answer"]) if safe_url(u)]
        warnings.append("文字格式僅比對相同段落與可辨識網址，數值待人工核對")
    urls = list(dict.fromkeys(urls))
    if not urls:
        warnings.append("沒有可追溯的 HTTPS 引用")
    elif len({urlsplit(u).hostname for u in urls}) == 1:
        warnings.append("引用集中在單一主機")
    fingerprint = "\n".join((entry["key"], entry["stamp"], entry["prompt"])).encode()
    digest = hashlib.sha256(fingerprint).hexdigest()
    if entry.get("digest", digest) != digest:
        warnings.append("提示詞與儲存時的摘要值不符")
        comparable = False
    return dict(proof=proof, warnings=warnings, urls=urls, matched=len(known.intersection(urls)),
                fields=obj, comparable=comparable, digest=digest)
