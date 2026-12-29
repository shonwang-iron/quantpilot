"""Explicit review ledger. No event changes forecasts or selects a live model."""
from datetime import datetime
from math import comb

from ..domain import manifest
from ..quant import catalog, tracking
from ..quant.models import competition
from ..quant.tracking import journal, monitor
from . import backtests

STATES = {"candidate": "候選", "approve": "核准", "reject": "拒絕", "pause": "暫停", "rollback": "退回基準"}


def alerts(con, run, entries, created):
    for g in monitor.assessment(entries.values())["groups"]:
        if g["alert"]:
            token = catalog.digest([g["modelRelease"], g["pairs"][-30:]])
            tracking.review(con, run, entries[g["pairs"][-1][0]],
                            "待複核 · 連續三窗誤差惡化，基準與模型維持原狀 · "+token, created)


def forward(entries, since, release, regime, penalty):
    """Use only later, issued observations, sharing settlement versions and non-overlapping windows."""
    recent = [e for e in entries if datetime.fromisoformat(e["original"]["created"]) > since]
    groups = [g for g in monitor.assessment(recent)["groups"]
              if g["modelRelease"] == release and g["regime"] == regime]
    result = dict(comparisons=penalty, adjusted=None, pairs=[], windows=[])
    if regime in ("未知","無法判定","",None):
        return result, ["正式配對市場環境未確認"]
    if len(groups) != 1 or groups[0]["n"] < 30:
        return result, ["登錄後同環境、同版本且獨立到期的正式配對不足 30 筆或日曆分組不唯一"]
    group = groups[0]
    by_id = {e["original"]["id"]:abs(e["history"][-1]["error"]) for e in recent
             if e["state"] == "已結算" and e["history"]}
    diffs = [by_id[b]-by_id[a] for a, _, b, _ in group["pairs"]]
    wins, n = sum(x > 0 for x in diffs), sum(x != 0 for x in diffs)
    p = sum(comb(n, i) for i in range(wins,n+1))/2**n
    result.update(pairs=group["pairs"], windows=group["windows"][-3:], adjusted=min(1, p*penalty))
    problems = []
    if group["n"] / (group["n"] + sum(group["skipped"].values())) < competition.COVERAGE:
        problems.append("正式配對覆蓋不足")
    if (len(result["windows"]) < 3 or sum(diffs) <= 0
            or any(w["mae"] >= w["base"] for w in result["windows"])):
        problems.append("正式配對整段或最近三窗未穩定勝過中位數基準")
    if result["adjusted"] >= .05:
        problems.append("單尾符號檢定經多重比較校正後未低於 0.05")
    return result, problems


def record(root, data, clock, window, calendars):
    key, action, reason = data["key"], data.get("action"), data.get("reason")
    if (data.get("confirm") is not True or not isinstance(action, str) or action not in STATES
            or not isinstance(data.get("run"), str) or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500):
        raise ValueError("請明確確認模型審查操作、封存試算及 1～500 字理由")
    view = tracking.studies(root, key, data["run"])
    audit = competition.compare(view) if view.get("comparison") else None
    model = next((m for m in view["models"] if m["model"] == data.get("model")), None)
    test = next((m for m in audit["rows"] if m["model"] == data.get("model")), None) if audit else None
    if not model or not test:
        raise ValueError("請選擇封存試算內的延伸模型")
    spec = tracking.specification(view,model)
    release = catalog.digest(spec)

    def build(con, events):
        now = clock()
        past = [r for r in events if r["modelRelease"] == release and r["accepted"]]
        last = past[-1]["state"] if past else "未登錄"
        problems, issued = [], None
        if action in ("candidate","approve"):
            if (not spec["features"] or not spec["python"] or not spec["baseline"] or not spec["recipe"]
                    or spec["recipe"].get("seed") is None or not spec["program"]):
                problems.append("缺少可重現的模型版本、環境、基準或種子")
            elif spec["program"]["tree"] != manifest.source()["tree"]:
                problems.append("封存程式已過時，請以目前版本重新試算")
            if block := view.get("blocked") or window(view["origin"], key[:2], now):
                problems.append(block)
            try:
                packet = backtests.packet(root, dict(key=key,stamp=view["stamp"]))
                if catalog.digest(packet) != view["dataVersion"] or any(
                        d.name > view["stamp"] and (d/"dashboard.html").is_file() for d in (root/key).iterdir()):
                    problems.append("快照已變更或已有更新版本")
            except (ValueError, OSError):
                problems.append("無法核對當前快照")
        if action == "candidate" and last in ("候選","核准"):
            problems.append("此版本已登錄")
        if action == "approve":
            problems.extend(test["reasons"])
            if last != "候選":
                problems.append("須先登錄候選，保留原基準")
            else:
                if past[-1]["regime"] != view.get("regime"):
                    problems.append("市場環境與候選登錄時不同")
                entries = tracking.records(con,key,now)
                calendars(con,entries.values(),key[:2])
                count = sum(r["action"] in ("candidate","approve") for r in events)
                issued, errors = forward(entries.values(), datetime.fromisoformat(past[-1]["created"]),
                                         release, view.get("regime"), max(1,count))
                problems.extend(errors)
        if action in ("pause","rollback") and last not in ("候選","核准","暫停"):
            problems.append("找不到可暫停或退場的登錄版本")
        return dict(created=now.isoformat(), action=action, reason=reason.strip(), accepted=not problems,
                    state=last if problems else STATES[action], problems=problems, regime=view.get("regime"), study=view["archived"],
                    dataVersion=view["dataVersion"], origin=view["origin"], source=view["source"], url=view["url"],
                    fingerprint=view["fingerprint"], specification=spec, modelRelease=release,
                    trainEnd=model.get("trainEnd"), train=model.get("train"), common=view["comparison"]["testOrigins"],
                    baseline=audit["base"], test=test, forward=issued)

    return journal.commit(root,key,"model-review",data.get("previous"),build)
