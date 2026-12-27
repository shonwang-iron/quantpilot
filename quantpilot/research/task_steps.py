"""Local-only worker steps. Never write to the research tree or publish candidates."""
import json
from datetime import datetime, timezone

from ..quant import catalog
from . import data_health, gap_repair, quality, transfer, transfer_catalog, verified_inputs
from .health_observations import CONFLICT, GAP, KINDS


def health(root, row, options, step):
    if not row["stamp"]:
        raise ValueError("沒有本機研究快照。")
    request = dict(options, key=row["key"], stamp=row["stamp"])
    packet, prior = data_health.read_inputs(root, request)
    fingerprint = catalog.digest([packet, prior])
    now = datetime.now(timezone.utc)
    result = data_health.inspect(packet, request, now, prior, step=step, root=root)
    plan = gap_repair.scope(packet, result, now)
    if plan:
        inputs = verified_inputs.audit(packet,plan)
        result["inputs"] = inputs
        if plan["days"] or inputs["volume"] or inputs["payments"] or inputs["facts"]:
            result["repair"] = dict(plan, fingerprint=fingerprint)
    groups = result["groups"]
    conflicts = sum(g["counts"][CONFLICT] for g in groups)
    info = dict(start=result["start"], end=result["end"], records=sum(len(g["calendar"]) for g in groups),
                source="、".join(dict.fromkeys(g["source"] for g in groups)),
                gaps=sum(g["counts"][GAP] for g in groups), conflicts=conflicts,
                outcome="conflict" if conflicts else "success")

    transfer_catalog.check_text(info["source"])

    def verify():
        if catalog.digest(data_health.read_inputs(root, request)) != fingerprint:
            raise ValueError("健檢期間本機來源有變動，請重新核對")

    return result, info, verify


def baseline(root, doc):
    data = doc.get("data")
    if (doc.get("format") != "quantpilot.exchange.v1" or doc.get("restorable") is not False
            or not isinstance(data, dict) or not data or not data.keys() <= KINDS.keys()):
        raise ValueError("請使用資料中心匯出的區間交換 JSON")
    return transfer.exchange(root, dict(doc, kinds=list(data)))


def match_rows(doc, local):
    """Conservative date matching. Multiple observations on a day may need review."""
    if doc.get("currency") != local["currency"]:
        raise ValueError("交換檔幣別與本機不同")
    candidates, conflicts, skipped = {}, {}, 0
    for kind, rows in doc["data"].items():
        if not isinstance(rows, list):
            raise ValueError("資料類型下必須是陣列")
        known = {}
        for row in local["data"][kind]:
            day = transfer.date_of(kind, row, local["key"][:2])
            known.setdefault(day, set()).add(catalog.digest(row))
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise ValueError(f"{kind} 第 {i} 筆格式錯誤")
            day = transfer.date_of(kind, row, local["key"][:2])
            if not day or not local["start"] <= day <= local["end"]:
                raise ValueError(f"{kind} 第 {i} 筆日期無效或超出區間")
            if kind == "prices" and quality.clean([row], day)[1]:
                raise ValueError(f"日線第 {i} 筆缺少有效收盤價或還原價")
            hashes = known.setdefault(day, set())
            digest = catalog.digest(row)
            if digest in hashes:
                skipped += 1
                continue
            target = conflicts if hashes else candidates
            target.setdefault(kind, []).append(row)
            hashes.add(digest)
    return dict(candidates=candidates, conflicts=conflicts, skipped=skipped)


def compare(root, row, path, step):
    doc = transfer.load(path)
    if catalog.digest(doc) != row["inputHash"]:
        raise ValueError("暫存輸入已變更，請重新選檔")
    step("清洗")
    local = baseline(root, doc)
    records = sum(len(v) for v in doc["data"].values() if isinstance(v, list))
    step("驗證", key=local["key"], stamp=local["stamp"], start=local["start"], end=local["end"],
         records=records)
    result = match_rows(doc, local)
    conflicts = sum(map(len, result["conflicts"].values()))
    candidates = sum(map(len, result["candidates"].values()))
    gaps = None
    if "prices" in doc["data"]:
        check = data_health.exchange(root, dict(local, kinds=["prices"], period="custom"))
        gaps = check["groups"][0]["counts"][GAP]
    info = dict(outcome="conflict" if conflicts else "success" if candidates else "skipped",
                candidates=candidates, conflicts=conflicts, skipped=result["skipped"], gaps=gaps)

    def verify():
        if catalog.digest(transfer.load(path)) != row["inputHash"]:
            raise ValueError("交換檔暫存已變更，請重新選檔")
        if catalog.digest(baseline(root, doc)) != catalog.digest(local):
            raise ValueError("比對期間本機來源有變動，請重新核對")

    return result, info, verify


def stage_input(folder, index, item, *, repair=False):
    """Store only exchange files. One malformed upload must not drop the batch."""
    name, content = item.get("name"), item.get("content")
    if (not isinstance(name, str) or not 0 < len(name) <= 180 or "/" in name or "\\" in name
            or not isinstance(content, str)):
        raise ValueError("請選擇本機交換檔")
    transfer_catalog.check_text(name)
    row = dict(source=name, key="", stamp=None)
    try:
        if len(content.encode()) > 8 * 1024**2:
            raise ValueError("單檔上限 8 MiB")
        doc = json.loads(content.lstrip("\ufeff"))
        formats = ["quantpilot.exchange.v1"]
        if repair:
            formats.append("quantpilot.repair.v1")
        if not isinstance(doc, dict) or doc.get("format") not in formats:
            raise ValueError("請使用區間交換 JSON，完整備份請用試還原")
        transfer_catalog.check_text(catalog.encode(doc))
        row["inputHash"] = catalog.digest(doc)
        transfer.write_atomic(folder / f"{index}.input", doc)
    except (json.JSONDecodeError, RecursionError, UnicodeError):
        row["invalid"] = "JSON 格式錯誤或巢狀過深，請修正後重新選檔"
    except ValueError as exc:
        row["invalid"] = str(exc)
    return row
