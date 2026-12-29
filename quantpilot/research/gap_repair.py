"""Recheck a health task, reconcile missing sessions and freeze a separate strategy input."""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone

from ..quant import catalog
from ..adapters.provider import Windows
from ..infra import policy
from ..quant.catalog import frozen
from . import backtests, data_health, market, providers, quality, transfer
from . import health_observations as obs, repair_sources as sources, verified_inputs


def scope(packet, result, now):
    prices = next((g for g in result["groups"] if g["kind"] == "prices"), None)
    kinds = [g["kind"] for g in result["groups"] if g["kind"] in ("prices","actions","facts")]
    if not kinds or packet["asset"]["type"] not in ("股票", "ETF"):
        return None
    region = packet["asset"]["market"]
    days = [day for day,state,_ in prices["calendar"] if state == obs.GAP] if prices else []
    first = result["start"]
    if prices and result["customStrategy"]:
        first = min([first]+[w["start"] for w in result["warmup"] if w["start"]])
        index = obs.price_index(packet)
        days.extend(day for day in obs.days(first, result["start"]) if day < result["start"]
                    and obs.price_cell(day, region, index, now)[0] == obs.GAP)
    blocks = sources.groups(days, region)
    return dict(kinds=kinds,strategy=result["customStrategy"],days=sorted(days), ranges=[[b[0], b[-1]] for b in blocks], start=first,
                end=result["end"], currency=packet["asset"]["currency"], limit=sources.MAX_PUBLIC)


def template(result, days):
    plan = result["repair"]
    return dict(format="quantpilot.repair.v1", key=result["key"], stamp=result["stamp"],
                start=plan["start"], end=plan["end"], currency=plan["currency"],
                priceEvidence=dict(source="", url="", obtained="", actions=None),
                data=dict(prices=[dict(date=d, **dict.fromkeys(sources.FIELDS)) for d in days]))


def baseline(root, request, expected):
    packet, prior = data_health.read_inputs(root, request)
    if catalog.digest([packet, prior]) != expected:
        raise ValueError("原快照或本機補件已變更，請重新健檢")
    return packet


def strategy_checks(root, packet, request, check):
    rows = []
    cfg = request.get("strategy")
    if not cfg:
        # Without user parameters, check only the available price and warmup history.
        prices = next((g for g in check["groups"] if g["kind"] == "prices"), None)
        if not prices:
            return []
        # A freshness warning is not a missing historical bar. Keep actual quality flags.
        index = obs.price_index(packet)
        now = datetime.now(timezone.utc)
        cells = [obs.price_cell(day, packet["asset"]["market"], index, now)[0]
                 for day,state,_ in prices["calendar"] if state != obs.CLOSED]
        for item in check["warmup"]:
            reason = ""
            if len(cells) < 2 or any(s != obs.OK for s in cells):
                reason = "交易日行情不完整或未核實"
            elif item["short"]:
                reason = f"暖機仍差 {item['short']} 日"
            rows.append(dict(strategy=item["strategy"], reason=reason))
        return rows
    for name in cfg["strategies"]:
        reason = ""
        if packet["asset"]["type"] == "ETF" and name in backtests.STOCK_ONLY:
            rows.append(dict(strategy=backtests.LABELS[name], reason="ETF 不適用，無須補件"))
            continue
        options = dict(cfg, strategies=[name], fingerprint=None)
        try:
            backtests.plans(root, options, candidate=packet)
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "請回策略回測確認參數"
        rows.append(dict(strategy=backtests.LABELS[name], reason=reason))
    return rows


def reconcile(packet, plan, candidates, windows, step, warnings):
    region = packet["asset"]["market"]
    prices, problems = obs.price_index(packet)
    ordered = sorted(prices)
    original = market.evidence(packet["data"])
    selected, refs, reasons, conflicts = {}, {}, {}, {}
    calls = 0
    requested = set()
    for block in sources.groups(plan["days"], region):
        try:
            left, right = sources.window(block, prices, ordered, region, original, packet["cutoff"])
            if any(r["date"] in problems for r in (left,right)):
                raise ValueError("相鄰日線有品質疑慮，請先核對")
        except ValueError as exc:
            reasons.update(dict.fromkeys(block, str(exc)))
            continue
        if windows and any(not candidates[d] for d in block):
            if calls >= sources.MAX_PUBLIC:
                reasons.update(dict.fromkeys(block, "已達本次公開查詢上限，請另選區間確認"))
            else:
                calls += 1
                step("讀取公開區間", records=calls)
                try:
                    requested.update(block)

                    def fetch():
                        client = providers.Client(approval=windows.approval)
                        return sources.public_rows(packet["asset"], client, left, right)

                    def validate(row, ref):
                        return sources.check(row, ref, left, right, region, datetime.now(timezone.utc))

                    for row, ref in windows.fetch(left, right, fetch, validate):
                        if row["date"] in block:
                            candidates[row["date"]].append((row, ref))
                except policy.RateLimited:
                    raise
                except (ValueError, KeyError, IndexError, TypeError):
                    warnings.append(block[0]+" 公開來源無法核對，請檢查格式、權限及相鄰日線")
        now = datetime.now(timezone.utc)
        for day in block:
            valid = {}
            invalid = []
            for row, ref in candidates[day]:
                try:
                    clean, evidence = sources.check(row, ref, left, right, region, now)
                    valid.setdefault(obs.bar_value(clean), (clean, evidence))
                except ValueError as exc:
                    invalid.append(str(exc))
            if len(valid)>1 or invalid:
                why = "、".join(sorted(set(invalid))) or "來源提供不同日線，請人工核對"
                origins = sorted({str(ref.get("origin", "")) for _,ref in candidates[day]})
                conflicts[day] = why+"（"+"、".join(origins)+"）"
                reasons[day] = conflicts[day]
            elif valid:
                selected[day], refs[day] = next(iter(valid.values()))
            else:
                reasons.setdefault(day,"查無可核對日線，請匯入補件")
    if conflicts:
        for day in selected:
            reasons[day] = "同批有衝突，暫緩另存，請核對後重送"
        selected.clear()
        refs.clear()
    return selected, refs, reasons, conflicts, requested


def amended(packet, selected, refs):
    obj = deepcopy(packet)
    data = obj["data"]
    data["prices"] = sorted(data["prices"] + list(selected.values()), key=lambda r:r["date"])
    data["gapRepair"] = dict(parent=catalog.digest(packet), evidence=refs)
    source = market.evidence(data)
    if isinstance(source.get("missing"), list):
        source["missing"] = [d for d in source["missing"] if d not in selected]
    alignment = data.get("alignment") or {}
    if isinstance(alignment.get("gaps"), list):
        old = alignment["gaps"]
        alignment["gaps"] = [d for d in old if d not in selected]
        if old and not alignment["gaps"]:
            obj["qualityBlocks"] = [b for b in obj.get("qualityBlocks",[]) if b != "近期日線缺漏，暫停計算"]
    obj["qualityIssues"] = quality.price_issues(obj)
    return obj


def freeze(root, packet, version):
    if catalog.path(root).exists():
        with backtests.connection(root) as con:
            if (con.execute("SELECT 1 FROM sqlite_master WHERE name='frozen_inputs'").fetchone()
                    and con.execute("SELECT 1 FROM frozen_inputs WHERE version=?", (version,)).fetchone()):
                frozen.read(con, version)
                return
    frozen.remember(root, packet, verify=True)


def process(root, folder, options, step):
    request = options["request"]
    plan = options["plan"]
    packet = baseline(root, request, plan["fingerprint"])
    stamp = catalog.digest(packet)
    wanted = set(plan["days"])
    warnings = []
    step("清洗", start=plan["start"], end=plan["end"], records=len(wanted))
    files = []
    for i, item in enumerate(options["files"]):
        doc = transfer.load(folder / f"{i}.input")
        if catalog.digest(doc) != item["inputHash"]:
            raise ValueError("補件暫存已變更，請重新選檔")
        files.append((item["source"],doc))
    entries = verified_inputs.candidates(root,packet,plan)
    local = list(sources.local_sources(root, packet, wanted, warnings)) if wanted else []
    candidates = defaultdict(list)
    for row, ref in [*sources.file_sources(files, packet, wanted), *local]:
        candidates[row["date"]].append((row, ref))
    step("驗證")
    windows = (Windows(root, folder, packet["key"], plan["fingerprint"], policy.Approval(options["public"]))
               if options["public"] else None)
    selected, refs, reasons, conflicts, requested = reconcile(packet, plan, candidates, windows, step, warnings)
    receipt = windows.prepare(requested) if requested and not conflicts else None
    now = datetime.now(timezone.utc)
    before = data_health.inspect(packet, request, now)
    if scope(packet, before, now)["days"] != plan["days"]:
        raise ValueError("缺漏範圍有變動，請重新健檢")
    updated = amended(packet, selected, refs) if selected else packet
    if conflicts and entries:
        warnings.append("同批日線有衝突，暫緩套用原件補件。")
    updated, applied, skipped = verified_inputs.apply(updated, [] if conflicts else entries, plan, now)
    before_inputs = verified_inputs.audit(packet,plan,templates=False)
    after_inputs = verified_inputs.audit(updated,plan,templates=False)
    after = data_health.inspect(updated, request, now)
    remaining = scope(updated, after, now)["days"]
    if any(g["kind"] == "prices" and g["counts"][obs.OLD] for g in after["groups"]):
        warnings.append("行情仍有過期標記，歷史資料完整不代表即時行情可用")
    index = obs.price_index(updated)
    if set(remaining) != wanted - selected.keys() or any(
            obs.price_cell(day, packet["asset"]["market"], index, now)[0] != obs.OK for day in selected):
        raise ValueError("補後日線或缺口重驗失敗，保留原版本")
    prior = strategy_checks(root, packet, request, before)
    strategies = strategy_checks(root, updated, request, after)
    for item, old in zip(strategies, prior):
        item["before"] = old["reason"]
    version = catalog.digest(updated) if selected or applied else None
    result = dict(key=packet["key"], stamp=packet["stamp"], version=version, publicCalls=windows.calls if windows else 0,
                  beforeInputs=before_inputs, afterInputs=after_inputs, applied=applied, skipped=skipped,
                  before=len(wanted), remaining=remaining, added=sorted(selected), evidence=refs,
                  reasons=reasons, conflicts=conflicts, warnings=warnings, strategies=strategies,
                  configured=bool(request.get("strategy")), config=request.get("strategy"), beforeSample=before["sample"], sample=after["sample"],
                  template=template(dict(packet,repair=plan),remaining) if remaining else None)
    info = dict(records=len(wanted)+len(entries), gaps=len(remaining)+len(after_inputs["volume"])+len(after_inputs["payments"]),
                conflicts=len(conflicts), added=len(selected)+len(applied),
                outcome="conflict" if conflicts else "success" if version else "skipped")

    if receipt:
        result["provider"] = receipt

    def verify():
        for i, item in enumerate(options["files"]):
            if catalog.digest(transfer.load(folder / f"{i}.input")) != item["inputHash"]:
                raise ValueError("指定檔案暫存在重驗時變動，請重新選檔")
        current = baseline(root, request, plan["fingerprint"])
        if (catalog.digest(current) != stamp or
                catalog.digest(entries)!=catalog.digest(verified_inputs.candidates(root,current,plan)) or
                wanted and catalog.digest(local)!=catalog.digest(list(sources.local_sources(root,current,wanted,[])))):
            raise ValueError("來源在處理期間異動，請重新健檢")

        def commit():
            if version:
                freeze(root, updated, version)
            if receipt:
                windows.save()

        return commit

    return result, info, verify
