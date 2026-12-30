"""Reconcile reviewed documents with a snapshot, never with the current download date."""
from collections import Counter, defaultdict
from copy import deepcopy

from . import availability, disclosures, event_stream, health_observations as obs, import_schema, market
from . import quality, sessions, standard_import


def audit(packet, plan, *, templates=True):
    """The full snapshot denominator is independent of the selected repair interval."""
    data, region = packet["data"], packet["asset"]["market"]
    kinds = plan.get("kinds", ["prices"])
    start, end = plan["start"], min(plan["end"], packet["cutoff"])
    result = dict(volume=[], payments=[], facts=None, templates={})
    if "prices" in kinds:
        rows = [r for r in data.get("prices", []) if quality.day(r.get("date"))
                and start <= r["date"] <= end and not r.get("halted") and r.get("volume") in (None,0)]
        result["volume"] = sorted({r["date"] for r in rows})
        result["templates"]["prices"] = [
            dict(date=r["date"], basis="原始", volume_unit="股",
                 **{k:r.get(k) for k in ("open","high","low","close","adjusted")}) for r in rows] if templates else []
    if "actions" in kinds:
        missing = [a for a in market.evidence(data).get("actions") or []
                   if a.get("kind")=="dividends" and quality.day(a.get("date"))
                   and start <= a["date"] <= end and not quality.day(a.get("payment_date"))]
        result["payments"] = sorted({a["date"] for a in missing})
        result["templates"]["actions"] = [
            dict(date=a["date"], kind="股息", amount=a.get("value")) for a in missing] if templates else []
    if "facts" in kinds and packet["asset"]["type"]=="股票":
        rows = data.get("facts", [])
        _, report = availability.select(data, packet["cutoff"], region)
        reasons = report.pop("reasons")
        report["replay"] = sum(why=="採用" and bool(at := event_stream.ready(r, region))
                               and at<=packet["cutoff"] for r,why in zip(rows,reasons))
        result["facts"] = report
        result["templates"]["facts"] = [
            {k:r.get(k) for k in ("period","metric","start","unit","value")}
            for r,why in zip(rows,reasons) if why=="缺發布日或時間無效"
            and start <= (availability.period_end(r.get("period")) or "") <= end] if templates else []
    return result


def candidates(root, packet, plan):
    if "kinds" not in plan:  # Do not change the scope of saved tasks from earlier releases.
        return []
    entries = []
    for kind in plan["kinds"]:
        if kind not in ("prices","actions","facts"):
            continue
        for version,row in standard_import.versions(root, kind, packet["key"]):
            if not row.get("reviewed"):
                continue
            if kind=="facts":
                if packet["asset"]["type"]!="股票":
                    continue
                period = availability.period_end(row["period"])
                if not period or period>plan["end"]:
                    continue
                known = sessions.local_clock(row["available_at"],row["market"]).date().isoformat()
                if not plan.get("strategy") and max(known,period)<plan["start"]:
                    continue
            elif (not plan["start"]<=row["date"]<=plan["end"] or
                  (kind=="prices" and row["date"] in plan["days"])):
                continue
            entries.append((kind,version,row))
    return entries


def fill_volume(packet, row, now, index, occurrences):
    day = row["date"]
    if row["product"]!=packet["asset"]["type"] or row["currency"]!=packet["asset"]["currency"]:
        return "標的類型或幣別不同"
    bar = index[0].get(day)
    if not bar or bar.get("volume") not in (None,0):
        return "缺少對應日線或既有成交量不可覆寫"
    if not standard_import.supplemental("prices",row,bar | {"currency":row["currency"]}):
        return "開高低收或還原價不符"
    if occurrences[day]!=1:
        return "同日有多筆行情"
    checked = dict(bar, volume=row["volume"])
    if obs.price_cell(day,row["market"],({day:checked},index[1]),now)[0]!=obs.OK:
        return "日線、還原價、停牌或交易日未核實"
    bar["volume"] = checked["volume"]


def fill_payment(packet, row):
    actions = market.evidence(packet["data"]).get("actions") or []
    matches = [a for a in actions if a.get("kind")=="dividends" and a.get("date")==row["date"]]
    if not matches or not sessions.verified(row["date"],row["market"]):
        return "找不到對應的除息交易日"
    if row["currency"]!=packet["asset"]["currency"] or any(
            a.get("value")!=row["amount"] or a.get("currency",row["currency"])!=row["currency"]
            or a.get("payment_date") for a in matches):
        return "股息金額、幣別或既有入帳日不符"
    if row["payment_date"]>packet["cutoff"]:
        return "入帳日晚於行情基準日"
    for action in matches:
        action["payment_date"] = row["payment_date"]


def fill_fact(packet, row, evidence, end):
    region = row["market"]
    facts = packet["data"].setdefault("facts", [])
    period = availability.period_end(row["period"])
    same = [f for f in facts if f.get("metric")==row["metric"]
            and availability.period_end(f.get("period"))==period and f.get("unit")==row["unit"]]
    candidate = dict(metric=row["metric"], period=period, unit=row["unit"], value=row["value"],
                     published_at=row["published_at"], historical_available_at=row["available_at"],
                     version_id=row["version_id"], obtained=row["obtained"], evidence=evidence)
    if row.get("start"):
        candidate["start"] = row["start"]
        same = [r for r in same if not r.get("start") or r["start"]==row["start"]]
    if row.get("revised_at"):
        candidate["revised_at"] = row["revised_at"]
        revision = sessions.local_clock(row["revised_at"],region)
        for previous in same:
            day, clock = availability.publication(previous,region)
            if day and (revision<=clock if clock else revision.date().isoformat()<=day):
                return "修訂時間未晚於已知版本"
    elif same:
        if len(same)!=1 or same[0].get("value")!=row["value"] or same[0].get("historical_available_at"):
            return "原值、期間或版本不唯一，請核對修訂原件"
        prior = same[0]
        published, clock = availability.publication(prior,region)
        release, instant = availability.publication(candidate,region)
        if published and (published!=release or clock and clock!=instant):
            return "既有發布時間與補件矛盾"
        if prior.get("evidence"):
            candidate["previous_evidence"] = prior["evidence"]
        for field in ("start","period_basis","fiscal_year","fiscal_period"):
            if field in prior:
                candidate.setdefault(field,prior[field])
    why = availability.reason(candidate,end,region)
    at = event_stream.ready(candidate,region)
    if why or not at or at>end:
        return why or "歷史可用時間晚於檢查迄日"
    if same and not row.get("revised_at"):
        facts[facts.index(same[0])] = candidate
    else:
        facts.append(candidate)


def apply(packet, entries, plan, now):
    """Recheck the canonical fields even when a batch came from a restored library."""
    if not entries:
        return packet, [], []
    updated = deepcopy(packet)
    applied, skipped = [], []
    index = obs.price_index(updated)
    occurrences = Counter(r.get("date") for r in updated["data"].get("prices", []))
    groups = defaultdict(list)
    for kind,version,row in entries:
        groups[standard_import.identity(kind,row)+(kind,)].append((version,row))
    for ident,items in groups.items():
        kind = ident[-1]
        for version,row in reversed(items):  # oldest first so a later revision keeps its predecessor
            label = row.get("date") or row["period"]+" "+row["metric"]
            if kind=="actions" and row["kind"]!="dividends":
                continue
            ref = row.get("disclosure") or {}
            if kind == "facts" and ref.get("feed") in disclosures.TITLES:
                clean, errors = disclosures.normalize(ref["feed"], row, now)
            else:
                clean, errors = import_schema.normalize(kind,row,now)
            evidence = {k:row[k] for k in ("source","url","file_id","version_id","obtained","published_at",
                                          "available_at","revised_at","disclosure") if k in row}
            evidence.update(batch=version, reviewed=True, official=False)
            if errors or clean!=row or row.get("reviewed") is not True:
                why = "原件欄位或時間無法重驗"
            elif kind!="facts" and len(items)>1:
                why = "多份補件，請先釐清版本"
            elif kind=="prices":
                why = fill_volume(updated,row,now,index,occurrences)
            elif kind=="actions":
                why = fill_payment(updated,row)
            else:
                why = fill_fact(updated,row,evidence,min(plan["end"],packet["cutoff"]))
            if why:
                skipped.append(dict(kind=kind,label=label,reason=why))
            else:
                applied.append(dict(kind=kind,label=label,evidence=evidence,unit=row.get("volume_unit") or row.get("unit"),
                                    value=row.get({"prices":"volume","actions":"payment_date","facts":"value"}[kind])))
    if applied:
        updated["data"]["inputEvidence"] = applied
    return updated, applied, skipped
