"""Research CLI with local snapshots and explicit thesis approval."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import ai, feeds, industry, quality, refresh, research_inputs, schema
from .providers import Client, collect, resolve
from .render import write_report
from .report import build
from ..quant import catalog
from . import history, lineage, market, sessions, simulation
from .ui_bundle import VERSION, git_revision


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def asset_key(asset):
    key = asset["market"] + "-" + asset["symbol"]
    if not re.fullmatch(r"[A-Z0-9.\-]+", key) or ".." in key:
        raise ValueError("標的代號無效")
    return key


def pending_thesis(state, asset, research, supplement, l3):
    if not research or not research.get("thesis"):
        return
    claims = [c for section in research.get("sections", []) if section["section"] == 16
              for c in section["claims"]]
    if not claims:
        return
    thesis = research["thesis"]
    if thesis == state.get("formal_thesis") and not l3:
        state.pop("pending", None)
        return
    reviewed = set()
    for review in (supplement or {}).get("reviews", []):
        def domain(url):
            host = (urlsplit(url).hostname or "").lower().split(".")
            return ".".join(host[-3:] if len(host) >= 3 and host[-2:] in
                            (["gov", "tw"], ["com", "tw"], ["co", "uk"]) else host[-2:])
        hosts = {domain(u) for u in review["urls"] if domain(u)}
        if len(hosts) >= 2 and review.get("findings"):
            reviewed.add(review["title"].strip().casefold())
    complete = all(t.strip().casefold() in reviewed for t in l3)
    token = hashlib.sha256((asset_key(asset) + thesis + json.dumps(l3, ensure_ascii=False) +
                            datetime.now(timezone.utc).isoformat()).encode("utf-8")).hexdigest()[:12]
    state["pending"] = {"id": token, "thesis": thesis, "review_required": bool(l3),
                        "review_complete": complete, "events": l3, "reviews": (supplement or {}).get("reviews", []),
                        "status": ("補充研究不足，暫停確認" if l3 and not complete else "待使用者確認")}


def approve(root, query, token, *, quiet=False):
    key = None
    if query:
        upper = query.strip().upper().replace(".TW", "")
        candidates = ([upper] if upper.startswith(("TW-", "US-")) else
                      ["TW-" + upper, "US-" + upper])
        key = next((k for k in candidates if re.fullmatch(r"[A-Z0-9.\-]+", k)
                    and ".." not in k and (root / k / "state.json").exists()), None)
    if not key:
        key = read_json(root / "last.json", {}).get("key") if not query else None
    if not key or not re.fullmatch(r"[A-Z0-9.\-]+", key) or ".." in key:
        raise ValueError("找不到研究狀態，請指定股票代號")
    path = root / key / "state.json"
    state = read_json(path, {})
    pending = state.get("pending") or {}
    if pending.get("id") != token:
        raise ValueError("確認代碼不存在或已過期")
    if pending.get("review_required") and not pending.get("review_complete"):
        raise ValueError("L3 補充研究尚未完成，無法修改正式論點")
    if set(state.get("open_l3", [])) - set(pending.get("events", [])):
        raise ValueError("有尚未完成補充研究的 L3 事件，無法修改正式論點")
    previous = state.get("formal_thesis")
    state["formal_thesis"] = pending["thesis"]
    state.setdefault("approvals", []).append({"id": token, "at": datetime.now(timezone.utc).isoformat(),
                                             "previous": previous})
    state.pop("pending", None)
    state.pop("open_l3", None)
    save_json(path, state)
    if not quiet:
        print("已確認本機正式投資論點。")


def run(query, root, no_ai=False, retry=None, score_months=None):
    settings = dict(version=VERSION, revision=git_revision(), retry=retry, no_ai=bool(no_ai or retry),
                    calendar=sessions.VERSION, seed=simulation.SEED)
    with catalog.execution(root, settings) as execution:
        return _run(query, root, no_ai, retry, score_months, execution)


def _run(query, root, no_ai, retry, score_months, execution):
    print("正在辨識標的…", flush=True)
    client = Client(progress=lambda message: print(message, flush=True))
    if retry:
        source, stamp = retry[:2]
        original = read_json(refresh.snapshot_path(root, query, stamp), {})
        asset = original["asset"]
        if asset_key(asset) != query or (source != "repair" and source not in quality.available(asset)):
            raise ValueError("來源與研究標的不符")
        no_ai = True
    else:
        asset = resolve(query, client)
    key = asset_key(asset)
    state_path = root / key / "state.json"
    state = read_json(state_path, {})
    previous = state.get("latest")
    print("正在更新公開資料及新聞…", flush=True)
    if retry:
        data = original["research"]["data"]
        if source == "repair":
            print("正在重新核對補取預覽…", flush=True)
            history.apply(original, retry[2], retry[3], client, stamp)
            data.pop("retry", None)
            prefixes = ()
        else:
            name, _, prefixes = quality.SOURCES[source]
            print("只重取 " + name + "，其餘資料沿用原快照。", flush=True)
            client.attempt(name, lambda: refresh.fetch(asset, data, client, source))
            if client.errors:
                raise ValueError("；".join(client.errors))
            data["retry"]["from"] = stamp
            data.pop("repair", None)
        data.pop("industry", None)
        client.errors.extend(e for e in original.get("errors", [])
                             if not e.startswith(prefixes + ("AI 網路研究", "L3 補充研究", "未設定 OPENAI_API_KEY")))
    else:
        data = collect(asset, client)
    if asset["type"] == "股票":
        data["public_series"] = feeds.merge(state.get("public_series", []), data.get("public_series", []))
        state["public_series"] = data["public_series"]
    research_inputs.attach(root, asset, data, client.errors)
    result = supplement = None
    if not no_ai and os.environ.get("OPENAI_API_KEY"):
        print("正在進行網路 AI 研究…", flush=True)
        result = client.attempt("AI 網路研究", lambda: ai.research(
            asset, data, since=(previous or {}).get("date")))
    elif not no_ai:
        client.errors.append("未設定 OPENAI_API_KEY，產業與質化研究需設定後執行。")
    l3 = list(dict.fromkeys(state.get("open_l3", []) + [
        e["title"] for e in (result or {}).get("events", []) if e.get("level") == "L3"]))
    if l3:
        state["open_l3"] = l3
    if l3 and result:
        print("正在補充研究 L3 事件…", flush=True)
        supplement = client.attempt("L3 補充研究", lambda: ai.research(asset, data, review=l3))
    pending_thesis(state, asset, result, supplement, l3)
    if supplement and result:
        result["sources"] += supplement.get("sources", [])
    local = root / key / "industry.json"
    if local.exists():
        try:
            data["industry"] = industry.load(local, key, datetime.now().date().isoformat())
        except (ValueError, OSError, OverflowError, RecursionError) as exc:
            client.errors.append("產業資料：" + str(exc))
    if score_months is None:
        score_months = (original.get("rating", {}).get("horizon") if retry else
                        (previous or {}).get("score_months")) or 12
    first = lineage.observe(data, state.get("observations", {}), asset["market"])
    report = build(asset, data, result, client.errors, previous, state, score_months)
    report["computed_at"] = catalog.now()
    report["_observations"]["versions"] = first
    state["observations"] = report.pop("_observations")
    state["forecast_log"] = report.pop("_forecast_log")
    for review in (supplement or {}).get("reviews", []):
        schema.section(report, "thesis")["blocks"].append({"type": "text", "kind": "L3 補充研究",
            "text": review["title"] + "　" + review["findings"] + "\n" + " ".join(review["urls"])})
    if l3 and not (state.get("pending") or {}).get("review_complete"):
        schema.section(report, "thesis")["blocks"].append({
            "type": "text", "kind": "L3 補充研究",
            "text": "部分事件尚未取得兩個獨立來源，正式論點維持不變。"})
    report["research"] = {"data": data, "ai": result, "supplement": supplement,
                          "formal_thesis": state.get("formal_thesis"), "pending": state.get("pending")}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = root / key / stamp
    refs = data.get("sources", [])
    benchmark = next((s for s in refs if s.get("series") == "benchmark"), {})
    series = {name: (quality.clean(data.get(name, []), report["date"])[0], ref)
              for name, ref in (("prices", market.evidence(data)), ("benchmark", benchmark))}
    report["manifest"] = catalog.record(execution, key, stamp, data, series, refs, client.cache,
                                         sessions.VERSION, score_months, sessions.schedule(asset["market"]))
    catalog.observations(execution, lineage.ledger(asset, data, report), report["model"].get("holdingsAudit"))
    if retry:
        refresh.snapshot_path(root, key, retry[1])
    write_report(report, folder)
    state["latest"] = report["snapshot"]
    state["history"] = (state.get("history", []) + [report["snapshot"]])[-1000:]
    save_json(state_path, state)
    save_json(root / "last.json", {"key": key})
    print("研究報告已儲存 " + str(folder / "dashboard.html"))
    print("研究評分 " + report["rating"]["label"])
    if state.get("pending"):
        print("待確認論點代碼 " + state["pending"]["id"] + "　" + state["pending"]["status"])
    if client.errors:
        print("部分來源無法取得，詳見報告第 16 節。")
    return key


def main():
    parser = argparse.ArgumentParser(description="個股、ETF 與指數研究")
    parser.add_argument("symbol", nargs="?", help="股票名稱或代號，也可輸入 更新研究")
    parser.add_argument("--output", type=Path, default=Path("research_output"), help="本機研究資料夾")
    parser.add_argument("--no-ai", action="store_true", help="停用付費 AI 網路研究")
    parser.add_argument("--score-months", type=int, choices=(3, 12, 36), help="評分期限，預設沿用前次，首次為 12 個月")
    parser.add_argument("--retry-source", choices=quality.SOURCES, help="僅重取指定公開來源")
    parser.add_argument("--apply-history", nargs=2, metavar=("DATE", "APPROVAL"), help="套用已預覽的單日補取")
    parser.add_argument("--from-stamp", help="最新研究快照時間碼")
    parser.add_argument("--approve-thesis", metavar="ID", help="確認指定待審核論點")
    args = parser.parse_args()
    root = args.output.resolve()
    try:
        if args.apply_history:
            if not (args.from_stamp and args.symbol) or args.retry_source or args.approve_thesis:
                raise ValueError("請指定最新研究快照、標的及補取預覽")
            run(args.symbol, root, no_ai=True, retry=("repair", args.from_stamp, *args.apply_history))
            return
        if args.retry_source or args.from_stamp:
            if not (args.retry_source and args.from_stamp and args.symbol) or args.approve_thesis:
                raise ValueError("需同時提供標的鍵、來源及最新快照時間碼")
            run(args.symbol, root, no_ai=True, retry=(args.retry_source, args.from_stamp))
            return
        if args.approve_thesis:
            approve(root, args.symbol, args.approve_thesis)
            return
        def execute(query):
            if query.strip() == "更新研究":
                key = read_json(root / "last.json", {}).get("key", "")
                if not re.fullmatch(r"(TW|US)-[A-Z0-9.\-]+", key) or ".." in key:
                    raise ValueError("尚無前次研究，請先輸入標的")
                query = key.split("-", 1)[1]
            return run(query, root, args.no_ai, score_months=args.score_months)
        if args.symbol:
            execute(args.symbol)
            return
        print("輸入股票、ETF 或指數名稱與代號，輸入「更新研究」或「離開」。")
        while True:
            try:
                query = input("研究標的　").strip()
            except EOFError:
                break
            if query in ("離開", "exit", "quit"):
                break
            if query:
                try:
                    execute(query)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    print("研究失敗 " + str(exc), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, "研究失敗 " + str(exc) + "\n")
