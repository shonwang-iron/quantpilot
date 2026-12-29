"""Local forecast desk. Only explicit actions append to the catalog."""
from datetime import datetime, timezone

from ..quant import catalog, models, tracking
from ..quant.catalog import frozen
from ..quant.models import competition, walk
from ..quant.tracking import calendars, journal, monitor
from .ui_bundle import git_revision
from . import backtests, market, quality, sessions


def clock():
    return datetime.now(timezone.utc)


def captured(obj):
    return datetime.strptime(obj["stamp"], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)


def history(obj, basis, now, start=None, end=None, *, calendar=sessions):
    region = obj["asset"]["market"]
    by_day, bad = {}, set()
    limit = min(obj["cutoff"], end or obj["cutoff"])
    supplied = min(captured(obj), now)
    for r in obj["data"].get("prices", []):
        stamp = quality.day(r.get("date"))
        if not stamp or stamp > limit or (start and stamp < start):
            continue
        close = calendar.boundary(stamp,region)
        if not close or close > supplied:
            continue
        if (not quality.positive(r.get("close")) or not quality.positive(r.get(basis))
                or (basis=="adjusted" and r.get("unadjusted"))
                or (stamp in by_day and any(by_day[stamp][k]!=r[k] for k in ("close",basis)))):
            bad.add(stamp)
            continue
        by_day[stamp] = r
    return [by_day[d] for d in sorted(by_day) if d not in bad], sorted(bad)


def window(origin, region, now):
    following = sessions.next_session(origin,region)
    if not following:
        return "交易日曆範圍不足"
    if not sessions.boundary(origin,region) <= now < sessions.boundary(following,region,False):
        return "請在最近收盤後、下一交易日開盤前使用最新日線建立正式預測"
    return ""


def terms(origin, region):
    """Availability for every menu option, independent of model fitting."""
    targets = {}
    for unit, values in (("sessions", models.DAYS), ("months", models.HORIZONS)):
        for length in values:
            days = models.horizon(unit, length)
            targets[f"{unit}-{length}"] = dict(days=days, target=models.target(origin, region, days))
    return dict(origin=origin, market=region, calendar=sessions.VERSION,
                through=max(sessions.CALENDARS[region]), targets=targets)


def check_calendars(con, entries, region):
    """Attach a read-only comparison. Approval is tied to one forecast and two schedules."""
    previous, current = {}, None
    for entry in entries:
        f = entry["original"]
        if current is None:
            current = calendars.current(region)
        token = (f["calendar"], f.get("calendarDigest"))
        try:
            if token not in previous:
                previous[token] = calendars.load(con, region, *token)
            old = previous[token]
            if old.version == current.version:
                if old.digest != current.digest:
                    raise ValueError("同版日曆內容不符，請先核對本機備份")
                continue
            review = calendars.compare(old, current, f["origin"], f["target"],
                                       signal=f["origin"], days=f["days"], target=f["target"])
            due = old.boundary(f["target"], region)
            if not due or due != datetime.fromisoformat(f["due"]):
                review.update(reason="原始到期時間與封存日曆不符", compatible=False)
            review["signature"] = catalog.digest([f["id"], review["signature"]])
            review["approved"] = review["compatible"] and any(
                r.get("calendarReview", {}).get("signature") == review["signature"] for r in entry["reviews"])
        except ValueError as exc:
            review = calendars.unavailable(f["calendar"], exc)
        entry["calendarReview"] = review
    return previous


def preview(obj, data, now):
    region = obj["asset"]["market"]
    basis, unit, length = (data.get(k) for k in ("basis","unit","length"))
    h = models.horizon(unit,length)
    if basis not in ("close","adjusted"):
        raise ValueError("價格口徑無效")
    rows,bad = history(obj,basis,now)
    if not rows:
        raise ValueError("沒有可用的已收盤行情，請更新研究或改選收盤價")
    origin = rows[-1]["date"]
    target = models.target(origin,region,h)
    registration = window(origin,region,now) if target else "到期日超出已核對的交易日曆，僅提供歷史重播"
    blocked = ""
    if captured(obj)>now:
        blocked = "快照時間晚於系統時間，請核對電腦時鐘"
    if bad and bad[-1]>=origin:
        blocked = "最新行情缺值、矛盾或缺還原價格，請先更新研究"
    ref = market.evidence(obj["data"])
    if basis=="adjusted" and any(abs(b["adjusted"]/a["adjusted"]-1)>.5
                                 for a,b in zip(rows,rows[1:]) if sessions.continuous(a,b,region)):
        blocked = "相鄰還原價變動超過 50%，請核對公司行動"
    # Include the cutoff so an invalid last bar cannot silently move the origin back.
    if reason := quality.price_block(obj, basis, end=obj["cutoff"]):
        blocked = reason
    result = models.analyze(rows,region,basis,h)
    extra = data.get("extra","none")
    splits = {a.get("date") for a in ref.get("actions") or [] if a.get("kind")=="splits"} if basis=="close" else set()
    if unit=="sessions":
        walk.expand(result,rows,region,basis,h,extra,splits)
    elif extra!="none":
        raise ValueError("選用模型僅支援交易日")
    else:
        panel = walk.Panel(rows[-21:],region,basis,h,splits)
        result["regime"] = walk.market_regime(panel,len(panel.dates)-1)
    import platform
    from ..domain import manifest
    from ..quant.models.features import NAMES
    result.update(python=platform.python_version(), features=list(NAMES), program=manifest.source())
    result.update(dataVersion=catalog.digest(obj),revision=git_revision(),assetType=obj["asset"]["type"])
    # Runtime and peak memory vary on repeated runs and do not change model identity.
    signature = catalog.digest([{k:v for k,v in result.items() if k!="runtime"},unit,length,basis,sessions.VERSION])
    return dict(result, key=obj["key"], currency=obj["asset"]["currency"],
                unit=unit, length=length, days=h, basis=basis, calendar=sessions.VERSION,
                origin=origin, price=rows[-1]["close"], start=rows[0]["date"], target=target,
                due=sessions.boundary(target,region).isoformat() if target else None,
                blocked=blocked or registration, evidenceBlock=blocked, invalid=len(bad), source=ref.get("source") or "本機日線",
                url=ref.get("url"), stamp=obj["stamp"], fingerprint=signature)


def resolve(obj, f, now, *, calendar=sessions):
    region = obj["asset"]["market"]
    def failed(reason, state="排除"):
        return dict(state=state, reason=reason)
    if f["calendar"]!=calendar.VERSION or f["currency"]!=obj["asset"]["currency"]:
        return failed("交易日曆版本或幣別已改變")
    if reason := quality.price_block(obj, f["basis"], f["origin"], f["target"]):
        return failed(reason)
    rows,bad = history(obj,f["basis"],now,f["origin"],f["target"],calendar=calendar)
    if bad:
        return failed("區間內行情矛盾、無效或缺還原價格")
    if not rows or rows[-1]["date"]!=f["target"]:
        return failed("未取得指定到期日收盤，請更新研究後再結算","逾期缺價")
    if len(rows)!=f["days"]+1 or rows[0]["date"]!=f["origin"]:
        return failed("基期或中間交易日缺價，不以其他日期代替")
    basis = f["basis"]
    if basis=="close":
        actions = market.evidence(obj["data"]).get("actions") or []
        if any(a.get("kind")=="splits" and f["origin"]<str(a.get("date"))<=f["target"] for a in actions):
            return failed("期間發生拆併股，收盤價口徑不可直接比較")
        if abs(rows[0]["close"]/f["price"]-1)>.005:
            return failed("基期收盤價遭修訂或分割")
    elif any(abs(b[basis]/a[basis]-1)>.5 for a,b in zip(rows,rows[1:])):
        return failed("相鄰還原價變動超過 50%，請核對公司行動")
    # Adjusted prices must be compared within one revision, never across two snapshots.
    ratio = rows[-1][basis]/(rows[0][basis] if basis=="adjusted" else f["price"])
    actual = (ratio-1)*100
    return dict(state="已結算", maturity=f["target"], actual=actual,
                realized=f["price"]*ratio, close=rows[-1]["close"], error=f["center"]-actual,
                baseValue=rows[0][basis], endValue=rows[-1][basis], stamp=obj["stamp"])


def revalidate(root, data):
    """Recompute outcomes on the original frozen inputs. Never issue, fit or replace a model."""
    key = data["key"]
    if data.get("confirm") is not True or "prior" not in data or not data.get("signature"):
        raise ValueError("請先核對並明確確認重新驗證")

    def check(con, logs):
        now = clock()
        entries = list(tracking.records(con,key,now).values())
        if not entries or monitor.assessment(entries)["signature"] != data["signature"]:
            raise ValueError("正式預測紀錄已改變，請重新載入")
        failures, verified, saved = [], [], {}
        for entry in entries:
            if entry["state"] != "已結算":
                continue
            f, settled = entry["original"], entry["history"][-1]
            try:
                origin = frozen.read(con, f["dataVersion"])
                final = frozen.read(con, settled["dataVersion"])
                if (origin["key"] != key or final["key"] != key or origin["stamp"] != f["stamp"]
                        or final["stamp"] != settled["stamp"] or captured(origin) > datetime.fromisoformat(f["created"])
                        or captured(final) > datetime.fromisoformat(settled["created"])):
                    raise ValueError("原始或結算快照時點不符")
                if reason := quality.price_block(origin, f["basis"]):
                    raise ValueError(reason)
                token = (f["calendar"], f.get("calendarDigest"))
                if token not in saved:
                    saved[token] = calendars.load(con, origin["asset"]["market"], *token)
                calendar = saved[token]
                bars, bad = history(origin,f["basis"],datetime.fromisoformat(f["created"]),calendar=calendar)
                if (not bars or bars[-1]["date"] != f["origin"] or bars[-1]["close"] != f["price"]
                        or f["origin"] in bad):
                    raise ValueError("基期收盤不符")
                outcome = resolve(final,f,datetime.fromisoformat(settled["created"]),calendar=calendar)
                if outcome["state"] != "已結算" or any(settled.get(k)!=v for k,v in outcome.items()):
                    raise ValueError(outcome.get("reason") or "到期報酬或誤差不符")
                verified.append([f["id"],settled["id"]])
            except (ValueError, ArithmeticError, KeyError, TypeError) as exc:
                failures.append(dict(id=f["id"], settlement=settled["id"], reason=str(exc)))
                entry["state"] = "重驗失敗"
        return dict(created=now.isoformat(), verified=verified, failures=failures, total=len(entries),
                    signature=data["signature"], assessment=monitor.assessment(entries),
                    revision=git_revision(), calendar=sessions.VERSION)
    return journal.commit(root,key,"revalidate",data["prior"],check)


def exchange(root, data):
    op, key = data.get("op"), data.get("key")
    if op == "govern" and isinstance(key, str):
        from . import registry
        registry.record(root, data, clock, window, check_calendars)
        op = "open"
    if op not in ("preview","issue","settle","correct","review","list","archive","open","revalidate","calendar","terms") or not isinstance(key,str):
        raise ValueError("請選擇標的及操作")
    now = clock()
    result = {}
    if op=="revalidate":
        result["validationId"] = revalidate(root,data)
        op = "list"
    if op=="open":
        if not isinstance(data.get("run"),str):
            raise ValueError("請選擇比較試算")
        result["view"] = tracking.studies(root,key,data["run"])
    elif op not in ("review","list","calendar"):
        obj = backtests.packet(root,dict(key=key,stamp=data.get("stamp")))
        if op=="terms":
            basis = data.get("basis", "close")
            if basis not in ("adjusted", "close"):
                raise ValueError("價格口徑無效")
            bars,_ = history(obj,basis,now)
            if not bars:
                raise ValueError("沒有已核對的收盤日，無法推算到期日")
            return terms(bars[-1]["date"], obj["asset"]["market"])
        if op in ("preview","issue","archive"):
            result["view"] = preview(obj,data,now)
    if op not in ("preview","list","open"):
        if data.get("confirm") is not True:
            raise ValueError("請明確確認寫入預測紀錄")
        reason = data.get("reason","")
        if op in ("correct","review") and (not isinstance(reason,str) or not 1<=len(reason.strip())<=500):
            raise ValueError("請填寫 1～500 字的更正或註記原因")
        if op in ("issue","archive"):
            view = result["view"]
            if data.get("fingerprint")!=view["fingerprint"]:
                raise ValueError("預覽版本已變更，請重新載入")
            if op=="issue" and view["blocked"]:
                raise ValueError(view["blocked"])
        if op not in ("review","calendar"):
            if captured(obj)>now:
                raise ValueError("快照時間晚於系統時間")
            version = frozen.remember(root,obj)
        with catalog.execution(root,dict(task="forecast_"+op, key=key, calendar=sessions.VERSION)) as (con,run):
            con.execute("BEGIN IMMEDIATE")
            now = clock()
            created = now.isoformat()
            if op in ("issue","archive"):
                tracking.archive(con,run,version,view,created)
                result["run"] = run
            if op=="archive":
                changed = 1
            elif op=="issue":
                block = window(view["origin"],obj["asset"]["market"],now)
                if block:
                    raise ValueError(block)
                calendar = calendars.current(obj["asset"]["market"])
                calendars.remember(con, calendar)
                changed = tracking.register(con,run,version,view,created,calendar.digest)
            else:
                entries = tracking.records(con,key,now)
                clocks = check_calendars(con, entries.values(), key[:2])
                # Recheck frozen issuance data too, including legacy forecasts.
                origin_blocks = {}
                def settle(entry):
                    original = entry["original"]
                    review = entry.get("calendarReview")
                    if review and not review.get("approved"):
                        return dict(state="排除", reason=review["reason"] or "日曆版本異動，請先確認接續")
                    identity = original["dataVersion"], original["basis"]
                    if identity not in origin_blocks:
                        origin_blocks[identity] = quality.price_block(frozen.read(con, identity[0]), identity[1])
                    if origin_blocks[identity]:
                        return dict(state="排除", reason="原始預測"+origin_blocks[identity])
                    token = original["calendar"], original.get("calendarDigest")
                    return resolve(obj, original, now, calendar=clocks[token])

                if op=="settle":
                    changed = 0
                    for entry in entries.values():
                        if entry["state"] not in ("已結算","待到期"):
                            outcome = settle(entry)
                            changed += tracking.append(con,run,version,entry,outcome,created)
                else:
                    entry = entries.get(data.get("id"))
                    if not entry:
                        raise ValueError("找不到原始預測")
                    if op=="calendar":
                        review = entry.get("calendarReview")
                        if not review or not review["compatible"] or review.get("approved"):
                            raise ValueError("無可確認的日曆接續，請核對差異")
                        if data.get("signature") != review["signature"]:
                            raise ValueError("日曆核對內容已變更，請重新載入")
                        changed = int(tracking.review(con,run,entry,
                            "確認接續日曆 "+review["before"]+" → "+review["after"]+"，到期日不變",created,review))
                    elif op=="review":
                        changed = int(tracking.review(con,run,entry,reason.strip(),created))
                    else:
                        if entry["state"]!="已結算":
                            raise ValueError("只能更正已結算的結果")
                        prior = entry["history"][-1]
                        if data.get("previous")!=prior["id"] or obj["stamp"]<=prior["stamp"]:
                            raise ValueError("更正需使用較新快照並核對上次結算")
                        outcome = settle(entry)
                        if outcome["state"] != "已結算":
                            raise ValueError("更正未採用，"+outcome["reason"])
                        changed = int(tracking.append(con,run,version,entry,outcome,created,reason.strip()))
                if changed and op in ("settle","correct"):
                    from .registry import alerts
                    fresh = tracking.records(con,key,now)
                    check_calendars(con, fresh.values(), key[:2])
                    alerts(con,run,fresh,created)
            result["changed"] = changed
    # Computed for display only. Keep archived studies and fingerprints unchanged.
    if comparison := result.get("view", {}).get("comparison"):
        result["rankings"] = walk.rankings(comparison)
        result["competition"] = competition.compare(result["view"])
    entries = tracking.ledger(root,key,now)
    if entries:
        with backtests.connection(root) as con:
            check_calendars(con, entries, key[:2])
    return dict(result, registry=journal.load(root,key,"model-review"), entries=entries, studies=tracking.studies(root,key), groups=tracking.summarize(entries),
                formal=monitor.comparison(entries), monitor=monitor.assessment(entries), validations=journal.load(root,key,"revalidate"), asof=now.isoformat())
