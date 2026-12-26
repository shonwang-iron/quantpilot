"""Local-only paper trading. No broker, credentials, scheduling or live data adapters."""
from contextlib import closing
from datetime import datetime
import sqlite3
import re
import uuid

from ..quant import catalog
from ..quant import tracking as forecasts
from ..quant.execution import rules
from ..quant.tracking import calendars, journal, paper
from . import backtests, market, quality, sessions, tracking

LANE = "paper"
FIELDS = ("date", "open", "high", "low", "close", "volume", "halted", "limit_up", "limit_down",
          "adjusted_only", "basis")


def inputs(root, key, stamp, now):
    if not isinstance(stamp, str):
        raise ValueError("請先建立研究快照")
    obj = backtests.packet(root, dict(key=key, stamp=stamp))
    if reason := quality.price_block(obj, "close"):
        raise ValueError(reason)
    if tracking.captured(obj) > now:
        raise ValueError("快照晚於目前時間，請核對時鐘")
    region = obj["asset"]["market"]
    rows, bad = tracking.history(obj, "close", now)
    if not rows or (bad and bad[-1] >= rows[-1]["date"]):
        raise ValueError("尚無已收盤的有效日線，請先更新研究")
    # Reject conflicting opens or volume even if the two closes agree.
    by_day = {r["date"]:{k:r[k] for k in FIELDS if k in r} for r in rows}
    for r in obj["data"]["prices"]:
        if r.get("date") in by_day and {k:r[k] for k in FIELDS if k in r} != by_day[r["date"]]:
            raise ValueError("同日行情欄位互相矛盾，請重新研究")
    last = by_day[rows[-1]["date"]]
    rules.series([last], region)
    ref = market.evidence(obj["data"])
    target = sessions.next_session(last["date"], region)
    blocked = tracking.window(last["date"], region, now)
    if blocked:
        blocked = "已超過送單時段或交易日曆不足。請於最近收盤後、下一交易日開盤前更新研究。"
    if not quality.positive(last.get("volume")):
        blocked = "缺少有效前期成交量，無法計算模擬成交上限"
    asset = {k:obj["asset"][k] for k in ("type","market","currency","symbol")}
    quote = dict(asset=asset, stamp=stamp, version=catalog.digest(obj), source=ref.get("source") or "本機日線",
                 url=ref.get("url"), bar=last, target=target, blocked=blocked, calendar=sessions.VERSION,
                 actionsKnown=isinstance(ref.get("actions"), list))
    return quote, by_day, ref


def update(account, quote, bars, ref, request, now):
    region = account["asset"]["market"]
    previous = account["last"]["date"]
    end = quote["bar"]["date"]
    if end <= previous:
        raise ValueError("尚未取得後續已收盤行情，請先更新研究")
    pending = account["pending"]
    if pending and (tracking.captured(quote) <= datetime.fromisoformat(pending["created"])
                    or now < sessions.boundary(pending["target"], region)):
        raise ValueError("需使用委託後取得的指定交易日收盤快照")
    if previous in bars and bars[previous]["close"] != account["last"]["close"]:
        raise ValueError("前次收盤價已修訂，無法接續原始價格")
    days = []
    current = previous
    while current < end:
        current = sessions.next_session(current, region)
        if not current or current not in bars:
            raise ValueError("缺少連續交易日 "+str(current)+"，不以其他日期代替")
        bar = bars[current]
        if bar.get("open") is not None and not quality.positive(bar["open"]):
            raise ValueError("開盤價無效，請核對原始行情")
        days.append(bar)
    if not quote["actionsKnown"] and request.get("assume") is not True:
        raise ValueError("缺少公司行動清單，請核對後明確勾選無事件假設")
    for item in ref.get("actions") or []:
        if item.get("kind") not in ("dividends", "splits") or not quality.day(item.get("date")):
            raise ValueError("公司行動日期或種類不完整")
    actions = [a for a in catalog.events(request["key"], ref) if previous < a["ex_date"] <= end]
    split = any(a["kind"] == "splits" for a in actions)
    if split and request.get("verified") is not True:
        raise ValueError("發生拆併股，請確認原始價格與配股單位")
    if pending and (not days or days[0]["date"] != pending["target"]):
        raise ValueError("缺少指定交易日行情")
    return dict(bars=days, actions=actions, assumed=not quote["actionsKnown"], verifiedSplit=split)


def eligible(entries, quote):
    if not quote:
        return []
    return [dict(id=f["id"], method=f["method"], version=f["version"], target=f["target"],
                 center=f["center"], basis=f["basis"], length=f["length"], unit=f["unit"])
            for entry in entries if entry["state"]=="待到期" for f in [entry["original"]]
            if f["dataVersion"]==quote["version"] and f["origin"]==quote["bar"]["date"]]


def reason(request):
    note = request.get("note", "")
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 500:
        raise ValueError("請填寫 1～500 字的理由或觀察")
    return note.strip()


def order(account, quote, request, entries):
    if account["pending"]:
        raise ValueError("仍有待成交委託，請先核對或撤銷")
    if quote["blocked"]:
        raise ValueError(quote["blocked"])
    if quote["bar"] != account["last"]:
        raise ValueError("行情尚未同步或已修訂，請先核對帳本")
    side = request.get("side")
    qty = rules.integer(request.get("qty"), 1, 10**9)
    rule = account["settings"]["rules"][0]
    if side not in ("buy","sell") or qty % rule["lot"]:
        raise ValueError("方向無效或數量不是交易單位的整數倍")
    if side=="sell" and qty>account["summary"]["shares"]:
        raise ValueError("持股不足，不允許放空")
    if side=="buy" and not rules.number(account["summary"]["available"]):
        raise ValueError("可用現金不足")
    forecast = None
    if request.get("forecast"):
        forecast = next((f for f in eligible(entries, quote) if f["id"]==request["forecast"]), None)
        if not forecast:
            raise ValueError("預測尚未登記、已到期或資料版本不符")
    return dict(orderId=uuid.uuid4().hex, target=quote["target"], forecast=forecast,
                order=dict(signal=quote["bar"]["date"], side=side, qty=qty, reason=reason(request)))


def account_state(con, rows):
    if not rows:
        return None, None, None
    anchor = next(r for r in reversed(rows) if r["op"] in ("start", "calendar"))
    region = rows[0]["asset"]["market"]
    old = calendars.load(con, region, anchor["calendar"], anchor.get("calendarDigest"))
    account = paper.replay(rows, old)
    review = None
    current = calendars.current(region)
    if old.version != current.version:
        review = calendars.for_account(account, old, current)
    elif old.digest != current.digest:
        review = calendars.unavailable(old.version, "同版日曆內容不符，請先核對本機備份")
    return account, old, review


def event_for(root, request, rows, now, con):
    op, key = request["op"], request["key"]
    account, calendar, review = account_state(con, rows)
    if rows and now < datetime.fromisoformat(rows[-1]["created"]):
        raise ValueError("時間早於前次操作")
    event = dict(op=op, created=now.isoformat())
    if op=="start" and account:
        raise ValueError("已有模擬帳戶，禁止重設")
    if op!="start" and not account:
        raise ValueError("請先明確開始本機模擬")
    if op=="calendar":
        if not review or not review["compatible"]:
            raise ValueError(review["reason"] if review else "目前沒有可接續的日曆異動")
        if request.get("signature") != review["signature"]:
            raise ValueError("日曆核對內容已變更，請重新載入")
        calendar = calendars.current(account["asset"]["market"])
        calendars.remember(con, calendar)
        event.update(calendar=calendar.version, calendarDigest=calendar.digest, review=review)
    elif review and op!="note":
        raise ValueError(review["reason"] or "交易日曆版本已變更，請先確認接續")
    elif op=="note":
        event.update(note=reason(request))
    elif op=="cancel":
        pending = account["pending"]
        if not pending or pending["orderId"]!=request.get("orderId"):
            raise ValueError("找不到待成交委託")
        if now >= calendar.boundary(pending["target"], account["asset"]["market"], False):
            raise ValueError("已過開盤時間，不可撤銷")
        event.update(note=reason(request), orderId=pending["orderId"])
    else:
        quote, bars, ref = inputs(root,key,request.get("stamp"),now)
        if quote["version"] != request.get("version"):
            raise ValueError("研究版本已改變，請重新整理")
        if op == "start" and quote["blocked"]:
            raise ValueError(quote["blocked"])
        if account and (account["calendar"]!=sessions.VERSION or account["asset"]!=quote["asset"]):
            raise ValueError("帳戶標的、幣別或交易日曆版本不符")
        event.update(quote)
        if op=="start":
            calendar = calendars.current(quote["asset"]["market"])
            calendars.remember(con, calendar)
            event["calendarDigest"] = calendar.digest
            event.update(settings=paper.settings(request.get("config"),quote["asset"],quote["bar"]["date"]))
        elif op=="order":
            lag = account["settings"]["rules"][0]["settlement"]
            if quote["target"] and not calendar.target(quote["target"], lag):
                raise ValueError("交割日超出已核對的交易日曆，無法送單")
            event.update(order(account,quote,request,list(forecasts.records(con,key,now).values())))
        elif op=="advance":
            event.update(update(account,quote,bars,ref,request,now))
    if account and not review and not rows[0].get("calendarDigest"):
        calendars.remember(con, calendar)
    projected = paper.project([*rows, event], calendar)
    if op=="calendar" and paper.fingerprint(projected) != paper.fingerprint(account):
        raise ValueError("新舊日曆重播結果不符，不可接續")
    if op in ("order", "cancel"):
        target = event["target"] if op == "order" else account["pending"]["target"]
        if tracking.clock() >= sessions.boundary(target, account["asset"]["market"], False):
            raise ValueError("已過開盤時間，無法追加委託或撤銷")
    event["result"] = paper.fingerprint(projected)
    return event


def view(root, key, stamp):
    now = tracking.clock()
    rows = journal.load(root,key,LANE)
    account = review = None
    if rows:
        with closing(sqlite3.connect(catalog.path(root).as_uri()+"?mode=ro", uri=True)) as con:
            try:
                account, calendar, review = account_state(con, rows)
            except ValueError as exc:
                # Preserve access to the original journal even if replay is unavailable.
                anchor = next(r for r in reversed(rows) if r["op"] in ("start","calendar"))
                review = calendars.unavailable(anchor["calendar"], exc)
    quote, warning = None, ""
    try:
        quote,_,_ = inputs(root,key,stamp,now)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warning = str(exc)
    entries = forecasts.ledger(root,key,now)
    if account:
        pending = account["pending"]
        account["cancelable"] = bool(not review and pending and now < calendar.boundary(pending["target"],account["asset"]["market"],False))
        if pending and review:
            account["orders"][-1].update(state="日曆待核對", reason=review["reason"] or "請確認接續新版日曆")
        elif pending and now >= calendar.boundary(pending["target"],account["asset"]["market"]):
            account["orders"][-1]["state"] = "到期待核對" if quote and quote["bar"]["date"]>=pending["target"] else "逾期缺價"
        linked = {e["original"]["id"]:e for e in entries}
        for item in account["orders"]:
            f = item.get("forecast")
            if f and f["id"] in linked:
                entry = linked[f["id"]]
                item["outcome"] = dict(state=entry["state"], latest=entry["history"][-1] if entry["history"] else None)
    if account and quote and not review and not quote["blocked"]:
        if not calendar.target(quote["target"], account["settings"]["rules"][0]["settlement"]):
            quote["blocked"] = "交割日超出已核對的交易日曆，無法送單"
    return dict(key=key, quote=quote, warning=warning, calendarReview=review, head=journal.head(rows), account=account,
                events=rows, forecasts=eligible(entries,quote), asof=now.isoformat())


def exchange(root, data):
    key, op = data.get("key"), data.get("op")
    if not isinstance(key,str) or not re.fullmatch(r"(TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}",key) or ".." in key:
        raise ValueError("請選擇股票或 ETF")
    if op not in ("view","start","order","advance","cancel","note","calendar"):
        raise ValueError("無效的模擬操作")
    if op!="view":
        if data.get("confirm") is not True or "head" not in data:
            raise ValueError("請明確確認本機模擬操作")
        if op!="start" and not data["head"]:
            raise ValueError("請先明確開始本機模擬")
        journal.commit(root,key,LANE,data["head"],
                       lambda con, rows: event_for(root,data,rows,tracking.clock(),con))
    return view(root,key,data.get("stamp"))
