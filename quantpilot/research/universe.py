"""Offline, equal-weight diagnostics on independently documented historical cohorts."""
from datetime import date
import math
import re
from statistics import fmean
from urllib.parse import urlsplit

from ..quant import catalog
from . import quality, transfer_catalog

FORMAT = "quantpilot.universe.v1"


def template(market):
    return dict(format=FORMAT, pool="", market=market, currency="TWD" if market=="TW" else "USD",
                basis="total_return_pct", periods=[
                    dict(start="", end="", known="", selectedAt="", settled="", version="",
                         rosterSource="", outcomeSource="", expected=0, complete=False, delistingsChecked=False,
                         members=[dict(id="", symbol="", selected=False)],
                         outcomes=[dict(id="", pct=None, delisted=None)])])


def day(value):
    return isinstance(value, str) and quality.day(value) == value and len(value) == 10


def source(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 1024:
        return False
    url = urlsplit(value)
    return (url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
            and not transfer_catalog.SECRET.search(value) and not any(c.isspace() for c in value))


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,63}", value)


def cohort(row, today):
    if not isinstance(row, dict):
        raise ValueError("每期須為物件")
    start, end, known, selected, settled = [row.get(k) for k in ("start","end","known","selectedAt","settled")]
    if not all(map(day, (start,end,known,selected,settled))) or not start < end:
        raise ValueError("請填有效的 YYYY-MM-DD 日期，起日須早於迄日")
    gaps = []
    if not known <= selected < start:
        gaps.append("名單或選股決策未在期初前可得")
    if not end <= settled <= today:
        gaps.append("期末尚未結算或超出可用日期")
    if not identifier(row.get("version")) or not all(source(row.get(k)) for k in ("rosterSource","outcomeSource")):
        gaps.append("缺可追溯版本或 HTTPS 名單及結果來源")
    members, outcomes = row.get("members"), row.get("outcomes")
    if not isinstance(members, list) or not isinstance(outcomes, list):
        raise ValueError("請分開提供期初成分 members 和期末結果 outcomes")
    if (type(row.get("expected")) is not int or row["expected"] != len(members)
            or len(members)<2 or row.get("complete") is not True):
        gaps.append("成分數不足或未確認完整名單")
    if row.get("delistingsChecked") is not True:
        gaps.append("尚未核實期間下市與終止上市結果")
    roster, symbols, actual = {}, set(), {}
    for m in members:
        if (not isinstance(m,dict) or not identifier(m.get("id")) or not identifier(m.get("symbol"))
                or type(m.get("selected")) is not bool):
            raise ValueError("成分需穩定 id、當期 symbol 與布林 selected")
        symbol = m["symbol"].upper()
        if m["id"] in roster or symbol in symbols:
            raise ValueError("同一期出現重複成分")
        if "publishedAt" in m or "availableAt" in m:
            pub, seen = m.get("publishedAt"), m.get("availableAt")
            if not (day(pub) and day(seen) and pub <= seen <= selected):
                gaps.append(symbol + " 公告或實際可用日缺漏、倒置或晚於決策")
        roster[m["id"]] = m
        symbols.add(symbol)
    for obs in outcomes:
        if not isinstance(obs,dict) or not identifier(obs.get("id")) or obs["id"] not in roster or obs["id"] in actual:
            raise ValueError("結果必須逐一對應期初成分，不能重複或新增事後標的")
        value = obs.get("pct")
        if value is not None and (type(value) not in (float,int) or not -100 <= value <= 1e8 or not math.isfinite(value)):
            raise ValueError("總報酬率必須為有限百分數，最低為 −100%")
        exit_day = obs.get("delisted")
        if "delisted" not in obs or (exit_day is not None and not (day(exit_day) and start <= exit_day <= end)):
            raise ValueError("每筆須填 delisted，存續填 null，下市填期間內日期")
        if "announcedAt" in obs and not (exit_day and day(obs["announcedAt"]) and obs["announcedAt"] <= settled):
            gaps.append(roster[obs["id"]]["symbol"] + " 下市公告與結算日不符")
        actual[obs["id"]] = obs
    missing = [m["symbol"] for k,m in roster.items() if actual.get(k,{}).get("pct") is None]
    if missing:
        gaps.append("缺少期末或下市清算總報酬，不以零補值")
    picked = [k for k,m in roster.items() if m["selected"]]
    survivors = [k for k,r in actual.items() if r["delisted"] is None]
    exits = [dict(id=k,symbol=roster[k]["symbol"],date=r["delisted"],pct=r["pct"])
             for k,r in actual.items() if r["delisted"]]
    if not picked or len(picked)==len(roster):
        gaps.append("需同時有事前入選及未入選成分")
    if not survivors:
        gaps.append("無存續對照組")
    if settled > today or settled < end:
        exits = []
    result = dict(start=start, end=end, members=len(roster), picked=len(picked), missing=missing,
                  version=row.get("version") if identifier(row.get("version")) else None,
                  sources={k:row[k] for k in ("rosterSource","outcomeSource") if source(row.get(k))},
                  known=known, selectedAt=selected, settled=settled, exits=exits, gaps=gaps, returns=None)
    if not gaps:
        def mean(keys):
            return fmean(actual[k]["pct"] for k in keys)
        entire = mean(roster)
        result["returns"] = dict(full=entire, selected=mean(picked), survivors=mean(survivors),
                                 selectionGap=mean(picked)-entire, survivorGap=mean(survivors)-entire)
    return result


def assess(doc, market, today=None):
    if market not in ("TW","US") or not isinstance(doc,dict) or doc.get("format") != FORMAT:
        raise ValueError("請使用歷史標的池 JSON 範本")
    if (doc.get("market") != market or doc.get("currency") != ("TWD" if market=="TW" else "USD")
            or doc.get("basis") != "total_return_pct"):
        raise ValueError("請核對所選市場、幣別與含息總報酬口徑")
    pool = doc.get("pool")
    periods = doc.get("periods")
    if not isinstance(pool,str) or not 1 <= len(pool.strip()) <= 100 or not isinstance(periods,list) or len(periods)>500:
        raise ValueError("請填入標的池名稱及最多 500 期資料")
    now = today or date.today().isoformat()
    reports = []
    for row in periods:
        item = cohort(row,now)
        if reports and item["start"] < reports[-1]["end"]:
            raise ValueError("各期須按日期排序且報酬窗口不可重疊")
        reports.append(item)
    valid = bool(reports) and not any(r["gaps"] for r in reports)
    averages = None
    if valid:
        averages = {k:fmean(r["returns"][k] for r in reports) for k in reports[0]["returns"]}
    return dict(pool=pool, market=market, currency=doc["currency"], basis=doc["basis"], asof=now, periods=reports, eligible=valid,
                independentEligible=False, averages=averages, digest=catalog.digest(doc),
                scope="等權歷史標的池對照" if valid else "資料不足，維持單標的探索")
