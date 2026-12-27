"""Read-only ETF views over confirmed local batches. Never update a saved report."""
from collections import defaultdict
import sqlite3

from . import holdings, sessions, standard_import


def _local(row, field):
    return sessions.local_clock(row[field], row["market"]).date().isoformat()


def _ref(row, batch):
    return holdings.ReviewedDisclosure(
        source="本機核對 · "+row["source"], url=row["url"], official=False, supplemental=True,
        event_date=row["date"], published=_local(row, "published_at"),
        available=_local(row, "available_at" if row.get("available_at") else "obtained"),
        obtained=row["obtained"], file_id=row["file_id"], version_id=row["version_id"], batch=batch)


def _read(root, asset, kind, cutoff, notes):
    key = asset["market"]+"-"+asset["symbol"]
    rows = []
    ignored = 0
    for batch, row in standard_import.versions(root, kind, key):
        if row["date"] > cutoff:
            continue
        if row.get("reviewed") is not True or (kind != "index" and not holdings.issuer_matches(asset, row)):
            ignored += 1
            continue
        ref = _ref(row, batch)
        if max(ref["published"], ref["available"]) > cutoff:
            ignored += 1
            continue
        rows.append((row, ref))
    if ignored:
        name = {"fees":"費率", "nav":"淨值", "index":"指數", "etf":"持股"}[kind]
        notes.append(f"{name}有 {ignored} 列未核對、來源不符或當時尚不可用，已排除。")
    return rows


def _baskets(fund, rows, notes):
    groups = defaultdict(list)
    for row, ref in rows:
        groups[row["date"]].append((row, ref))
    for stamp in sorted(groups, reverse=True):
        group = groups[stamp]
        if len({ref["batch"] for _, ref in group}) != 1:
            notes.append(f"{stamp} 有多批持股，無法確認同一份揭露，暫停採用。")
            continue
        first, ref = group[0]
        ref["complete"] = first["complete"]
        items = [dict(symbol=r["component"], name=r.get("component_name"), sector=r.get("sector"),
                      weight=r["weight"]) for r, _ in group]
        # A late publication may be inspected in history but never used as a same-day position.
        yield stamp, dict(fund, holdings=items, holdings_evidence=ref)


def _tracking(fund, nav, index, currency):
    if not nav or not index:
        return dict(tracking_gap="缺已核對的基金淨值或追蹤指數，無法同日配對")
    target = fund.get("index")
    if not target or target == "不適用" or any(r.get("benchmark") != target for r, _ in nav+index):
        return dict(tracking_gap="缺實際追蹤指數或名稱與快照不符，不採大盤替代")
    if not currency or any(r.get("currency") != currency for r, _ in nav+index):
        return dict(tracking_gap="基金與指數需明列相同幣別，點數無法代替幣別")
    if any(r.get("return_basis") != "含息" for r, _ in nav+index):
        return dict(tracking_gap="基金與指數須逐日同為含息口徑")
    levels = {r["date"]: (r["value"], ref) for r, ref in nav}
    comparison = {r["date"]: (r["value"], ref) for r, ref in index}
    missing = levels.keys() ^ comparison.keys()
    if missing:
        return dict(tracking_gap=f"{len(missing)} 日缺少配對，首日 {min(missing)}，不補值")
    if len(levels) != len(nav) or len(comparison) != len(index):
        return dict(tracking_gap="配對日期重複")
    end = max(levels)
    return dict(date=end, currency=currency, benchmark_currency=currency, benchmark=target,
                basis="total_return", benchmark_basis="total_return", evidence=levels[end][1],
                benchmark_url=comparison[end][1]["url"], benchmark_ref=comparison[end][1],
                tracking=[dict(date=d, nav=levels[d][0], index=comparison[d][0]) for d in sorted(levels)])


def project(root, asset, data, cutoff):
    """Use latest eligible fees, exact baskets and independently sourced return levels."""
    if asset.get("type") != "ETF":
        return data
    fund = dict(data.get("fund") or {})
    notes, history = [], []
    result = dict(data, fund=fund, etf_history=history, etf_notes=notes)
    try:
        baskets, fees, nav, index = [
            _read(root, asset, kind, cutoff, notes) for kind in ("etf", "fees", "nav", "index")]
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        notes.append("本機 ETF 匯入版本無法讀取或校驗失敗，僅顯示快照資料。")
        return result

    active = holdings.check(asset, fund, cutoff)
    for stamp, basket in _baskets(fund, baskets, notes):
        ref = basket["holdings_evidence"]
        audit = holdings.check(asset, basket, stamp)
        history.append(dict(date=stamp, ref=ref, complete=audit["complete"], items=basket["holdings"],
                            usable=audit["usable"], unknown=audit["unknown"], reason=audit["reason"]))
        if stamp == cutoff and audit["weights"]:
            if active["weights"]:
                notes.append("同日已有官方持股，本機持股只供比對，不合併權重。")
            else:
                result["fund"] = fund = basket

    totals = [(r, ref) for r, ref in fees if r["metric"] in ("年度總費用率", "總費用率") and r["unit"] == "%"]
    if totals:
        effective = max(r["date"] for r, _ in totals)
        current = [(r, ref) for r, ref in totals if r["date"] == effective]
        if len({r["value"] for r, _ in current}) == 1:
            row, ref = current[0]
            fund["local_fee"] = dict(expense_pct=row["value"], expense_effective=effective, evidence=ref)
        else:
            notes.append("同一生效日的總費用率互相矛盾，暫停採用本機費率。")
    elif fees:
        notes.append("只有個別費率，無法推算年度總費用率。")
    if nav or index:
        result["etf_tracking"] = _tracking(fund, nav, index, asset["currency"])
    if baskets or fees or nav or index:
        notes.append("本機核對資料僅供試算，未經系統官方驗證，不會改寫原始報告與評分。")
    return result
