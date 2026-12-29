"""Historical exploration using frozen inputs. No network calls, forecasts or broker integration."""
from contextlib import closing
from decimal import Decimal
import json
import re
import sqlite3
import threading
import uuid
import zlib

from ..quant import catalog, validation
from ..quant.catalog import frozen, recovery
from ..quant.execution import simulate, rules
from ..quant.strategies import LABELS, Strategy, drawdowns, hybrid, factors
from . import comparison, completion, event_inputs, experiments, holdout, market, quality, sessions, signals
from ..domain.ports import git_revision
from ..domain import manifest, price_basis

NOTICE = "歷史探索 · 未經樣本外驗證，過去表現不保證未來報酬"
STOCK_ONLY = frozenset({"growth","value","qualityTrend"})
INDEX = {"TW": ("TWII-TR", "臺灣加權股價報酬指數"), "US": ("SP500-TR", "S&P 500 Total Return")}


def connection(root, *, write=False):
    path = catalog.path(root)
    if not path.is_file():
        raise ValueError("尚未儲存回測資料")
    if write:
        recovery.migrate(root)
    return closing(sqlite3.connect(path.as_uri()+("?mode=rw" if write else "?mode=ro"), uri=True))


def packet(root, config):
    key, version = config.get("key"), config.get("version")
    if not isinstance(key, str) or not re.fullmatch(r"(TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}", key):
        raise ValueError("請選擇研究標的")
    if version:
        if not isinstance(version, str) or not re.fullmatch("[a-f0-9]{64}", version):
            raise ValueError("凍結版本無效")
        with connection(root) as con:
            obj = frozen.read(con, version)
    else:
        obj = completion.exchange(root, dict(op="inspect", key=key, stamp=config.get("stamp")), packet_only=True)
        local, _ = event_inputs.read(root,key)
        if local:
            obj["data"]["signals"]=local
        event_inputs.attach(root, key, obj["data"])
    asset = obj["asset"]
    if obj["key"] != key or asset["market"]+"-"+asset["symbol"] != key or asset["type"] not in ("股票", "ETF"):
        raise ValueError("需選擇相符的股票或 ETF 快照")
    if obj["calendar"] != sessions.VERSION:
        raise ValueError("交易日曆已變更，請重新凍結")
    return obj


def prices(obj):
    rows = sorted((r for r in obj["data"].get("prices", []) if quality.day(r.get("date"))
                   and r["date"] <= obj["cutoff"]), key=lambda r:r["date"])
    if len(rows) < 2:
        raise ValueError("需至少兩個開市日，請先補齊行情")
    return rows


def describe(root, config):
    obj = packet(root, config)
    rows = prices(obj)
    tail = sessions.recent(rows, obj["asset"]["market"])
    if len(tail) < 2:
        raise ValueError("末段行情不足兩個連續開市日，請先補取歷史資料")
    start = max(len(tail)-252, 19 if len(tail)>=21 else 0)
    return dict(key=obj["key"], stamp=obj["stamp"], first=rows[0]["date"], end=tail[-1]["date"],
                stockOnly=sorted(STOCK_ONLY) if obj["asset"]["type"] == "ETF" else [],
                start=tail[start]["date"], continuous=len(tail), currency=obj["asset"]["currency"],
                versions=frozen.versions(root, obj["key"]), fingerprint=catalog.digest(obj))


def selection(config):
    selected = config.get("strategies")
    if (not isinstance(selected, list) or not 1 <= len(selected) <= len(LABELS) or
            any(not isinstance(name,str) or name not in LABELS for name in selected) or len(set(selected)) != len(selected)):
        raise ValueError("請選擇一至十五種策略")


def parameters(config):
    selection(config)
    selected = config["strategies"]
    if config.get("benchmark") not in ("hold", "dca", "0050"):
        raise ValueError("比較基準無效")
    for name, low, high in (("fast",1,249), ("slow",2,250), ("day",1,31), ("lot",1,100000),
                            ("settlement",0,30)):
        rules.integer(config.get(name), low, high)
    if config["fast"] >= config["slow"]:
        raise ValueError("短均線天數須小於長均線天數")
    for name in ("initial","monthly","allocation","fee","minimum","tax","slip","participation"):
        val = rules.number(config.get(name), name in ("allocation","participation"))
        cap = 100 if name in ("allocation","participation") else 1000 if name in ("fee","tax","slip") else 10**11
        if val > cap or val.as_tuple().exponent < -4:
            raise ValueError("參數超出範圍或超過四位小數")
    if not rules.number(config["initial"]) and not rules.number(config["monthly"]):
        raise ValueError("請設定初始資金或每月入金")
    if not rules.number(config["initial"]) and ("hold" in selected or config["benchmark"] != "dca"):
        raise ValueError("買進持有需設定正值初始本金")
    if not rules.number(config["monthly"]) and (set(selected) & {"dca","drip"} or config["benchmark"] == "dca"):
        raise ValueError("定期定額需設定每月入金")
    validation.options(config)
    hybrid.configure(config)
    if factors.NAME in selected and config.get("factorRecipe",factors.recipe())!=factors.recipe():
        raise ValueError("多因子模型版本或權重不符，請建立新試算")
    if rules.day(config["start"]) >= rules.day(config["end"]):
        raise ValueError("起日必須早於迄日")
    for name in ("verified_raw_splits", "assume_no_actions"):
        if type(config.get(name, False)) is not bool:
            raise ValueError("公司行動確認格式錯誤")


def prepare(obj, cfg, ma, training=None):
    key, data, asset = obj["key"], obj["data"], obj["asset"]
    region, currency = asset["market"], asset["currency"]
    start, end = cfg["start"], cfg["end"]
    rows = prices(obj)
    selected = [r for r in rows if start <= r["date"] <= end]
    if not selected or selected[0]["date"] != start or selected[-1]["date"] != end:
        raise ValueError(key+" 起訖日需有行情，請選擇開市日並核對快照範圍")
    if len(selected) > 3000:
        raise ValueError("單次上限 3,000 個交易日")
    prev = sessions.recent([r for r in rows if r["date"] <= start], region)[:-1]
    trees = hybrid.configure(cfg) if ma else {}
    cfg = dict(cfg, hybrids=trees)
    need = max(hybrid.warmup(s,cfg) for s in cfg["strategies"]) if ma else 0
    history = prev[-need:] if need else []
    if len(history)<need:
        raise ValueError(f"{key} 指標暖機需要起日前 {need} 日，僅有 {len(history)} 日。請延後起日或縮短週期")
    dates = [r["date"] for r in history+selected]
    rules.series(history+selected, region)
    warnings = [obj["warning"]] if obj.get("warning") else []
    if reason := quality.price_block(obj, "close", dates[0], end):
        if cfg.get("mode", "explore") != "explore":
            raise ValueError(key+" "+reason)
        warnings.append(reason+"。僅供歷史探索，不得作為驗證績效。")
    if any(not quality.positive(r.get("close")) for r in history+selected):
        raise ValueError(key+" 缺收盤價，暫停均線與權益比較")
    if any(not quality.positive(r.get("open")) and not r.get("halted") for r in selected):
        raise ValueError(key+" 缺少未還原開盤價，請縮短期間或補齊日線")
    if ma and (cfg.get("stop") or cfg.get("take")) and any(
            not r.get("halted") and not (quality.positive(r.get("high")) and quality.positive(r.get("low"))
            and r["low"]<=min(r["open"],r["close"])<=max(r["open"],r["close"])<=r["high"]) for r in selected):
        raise ValueError("啟用停利停損需有一致的開高低收")
    if any(not quality.positive(r.get("high")) or not quality.positive(r.get("low")) for r in selected):
        warnings.append("部分日線缺高低價，圖表改標收盤點")
    bad = sum(not quality.positive(r.get("volume")) for r in selected)
    if bad:
        warnings.append(f"有 {bad} 日成交量為零或缺失，次日無法依前期量成交")
    ref = market.evidence(data)
    if not isinstance(ref.get("actions"), list):
        if not cfg.get("assume_no_actions"):
            raise ValueError(key+" 缺公司行動清單，請先核對或明示無事件假設")
        warnings.append("假設缺漏期間沒有公司行動")
    if any(r.get("kind") not in ("splits","dividends") or not quality.day(r.get("date"))
           for r in ref.get("actions") or []):
        raise ValueError("公司行動需先核對類型與日期")
    actions = catalog.events(key, ref)
    if any(r["kind"] == "splits" and r["ex_date"] >= dates[0] for r in actions):
        if not cfg.get("verified_raw_splits"):
            raise ValueError(key+" 有拆股影響，請先核對原始價格與股息單位，再勾選已核對")
        warnings.append("依使用者確認的原始價與股息單位計算拆股")
    events = rules.events(actions, dates, currency)
    unpaid = sum(k=="dividends" and d>=start and not term[1] for (d,k),term in events.items())
    if unpaid:
        warnings.append(f"{unpaid} 筆股息缺入帳日，取得權利後僅列應收")
    rule = dict(market=region, product=asset["type"], effective=start, lot=cfg["lot"],
                settlement=cfg["settlement"], participation_pct=cfg["participation"], rounding="half_up",
                slippage_bps=cfg["slip"], buy_bps=cfg["fee"], sell_bps=cfg["fee"],
                buy_minimum=cfg["minimum"], sell_minimum=cfg["minimum"], buy_tax_bps=0, sell_tax_bps=cfg["tax"])
    settings = dict(research_only=True, price_basis="raw", initial=cfg["initial"], decimals=2,
                    monthly=cfg["monthly"], day=cfg["day"], rules=[rule])
    if not rules.number(settings["initial"]) and not any(
            rules.monthly_dates(start, end, cfg["day"])):
        raise ValueError("所選期間沒有預定入金日")
    if any(rules.number(settings[k]) != rules.number(settings[k]).quantize(Decimal("0.01"))
           for k in ("initial","monthly")):
        raise ValueError("入金金額最多兩位小數")
    evidence, missing = {}, {}
    if ma:
        if unpaid and "drip" in cfg["strategies"]:
            missing["drip"] = "股息缺入帳日，請核對公司行動後再投入"
        deps = {k for tree in trees.values() for k in hybrid.keys(tree) if k in signals.LABELS}
        if factors.NAME in cfg["strategies"]:
            deps.update(signals.LABELS)
        cycle_states = {}
        inputs = dict(cfg, strategies=sorted(set(cfg["strategies"]) | deps))
        evidence, gaps = signals.compile_signals(obj, selected, inputs, training, cycle_states=cycle_states)
        missing.update((k,v) for k,v in gaps.items() if k in cfg["strategies"])
        if factors.NAME in cfg["strategies"]:
            daily, issues = factors.build(rows,selected,region,actions,cfg,dict(evidence,cycle=cycle_states),training)
            note = "、".join(f"{why}（{n} 日）" for why,n in issues.items())
            if sum(issues.values())==len(selected):
                missing[factors.NAME] = note
            else:
                evidence[factors.NAME] = daily
                if issues:
                    warnings.append(factors.LABEL+" 部分日期停用，"+note)
        for name, tree in trees.items():
            absent = [gaps[k] for k in hybrid.keys(tree) if k in gaps]
            if absent:
                missing[name] = "、".join(absent)
                continue
            daily = hybrid.compile_tree(name,cfg,dict(evidence,cycle=cycle_states),history,selected,events)
            incomplete = sum(bool(item["missing"]) for item in daily.values())
            if incomplete == len(selected):
                missing[name] = "沒有全部條件同日可用的交易日"
                continue
            if incomplete:
                warnings.append(f"{LABELS[name]} 有 {incomplete} 日條件不全，暫停進場，仍檢查退出")
            evidence[name] = daily
    if asset["type"] == "ETF":
        for name in STOCK_ONLY.intersection(missing):
            missing[name] = "僅適用個股，ETF 無須補件"
    for name,why in missing.items():
        warnings.append(LABELS[name]+"未評估，"+why)
    if missing and len(missing)==len(cfg["strategies"]):
        raise ValueError("。".join(warnings))
    return dict(asset=asset, bars=selected, actions=actions, history=history, events=events, settings=settings,
                evidence=evidence,missing=missing,
                note=dict(key=key, source=ref.get("source") or "本機行情", url=ref.get("url"), stamp=obj["stamp"],
                          date=obj["cutoff"], count=len(selected), warmup=len(history), warnings=warnings))


def reference(obj, rows):
    # Non-tradable, total-return context only. Never substitute a price index.
    code, name = INDEX[obj["asset"]["market"]]
    inp = obj["data"].get("inputs") or {}
    levels = inp.get("return_levels", {}).get(code, {})
    if (not inp.get("url") or inp.get("return_currency") != obj["asset"]["currency"] or
            not quality.day(inp.get("date")) or inp["date"] > obj["cutoff"] or
            not all(quality.positive(levels.get(r["date"])) and r["date"] <= inp["date"] for r in rows)):
        return dict(name=name, code=code, reason="缺同幣別、逐日完整的含息序列，未使用價格指數替代")
    base = levels[rows[0]["date"]]
    return dict(name=name, code=code, url=inp["url"], values=[100*(levels[r["date"]]/base-1) for r in rows])


def benchmark_packet(root, config):
    return packet(root, dict(key="TW-0050", version=config.get("baseVersion"), stamp=config.get("baseStamp")))


def price_limits(obj, start, end):
    """Count usable prior closes and find the uninterrupted price window ending at end."""
    region = obj["asset"]["market"]
    bars = [b for b in prices(obj) if b["date"] <= end and quality.positive(b.get("close"))
            and not b.get("adjusted_only") and b.get("basis", "raw") == "raw"]
    prior = [b for b in bars if b["date"] < start]
    available = len(sessions.recent(prior + [{"date":start}], region)) - 1
    tail = sessions.recent(bars, region)
    if not tail or tail[-1]["date"] != end:
        return max(0, available), [], 0
    # An open is needed for execution, but not for the indicator seed.
    first = max((i+1 for i,b in enumerate(tail)
                 if not b.get("halted") and not quality.positive(b.get("open"))), default=0)
    return max(0, available), tail, max(first, len(tail)-3000)


def strategy_requirements(name, cfg, fund):
    kinds = {"growth":"facts", "value":"facts", "cycle":"industry", "mood":"news"}
    deps = hybrid.keys(cfg["hybrids"][name]) if name in cfg["hybrids"] else [name]
    threshold = "、".join(signals.GAPS[k] for k in deps if k in signals.GAPS)
    if name == factors.NAME:
        deps = ["cycle","mood"] if fund else list(kinds)
        threshold = (f"連續 21 日行情、Ridge 至少 {factors.MINIMUM} 筆訓練樣本"
                     f"及至少 {factors.MIN_WEIGHT}% 可用因子權重")
    elif name == "hold":
        threshold = "初始本金大於零"
    elif name in ("dca","drip"):
        threshold = "每月入金大於零"
    elif name == "ma":
        threshold = f"MA{cfg['fast']}／MA{cfg['slow']}"
    return threshold or "連續收盤價", sorted({"prices","actions"} | {kinds[k] for k in deps if k in kinds})


def preflight(root, config):
    """Use one snapshot per instrument. Never freeze inputs or move the requested dates."""
    selection(config)
    obj = packet(root, config)
    fingerprint = catalog.digest(obj)
    if config.get("fingerprint") and config["fingerprint"] != fingerprint:
        raise ValueError("資料已更新，請重新載入行情範圍")
    cfg = validation.options(config)
    rules.integer(cfg.get("slow"), 2, 250)
    start, end = cfg["start"], cfg["end"]
    if rules.day(start) >= rules.day(end):
        raise ValueError("起日必須早於迄日")
    region = obj["asset"]["market"]
    fund = obj["asset"]["type"] == "ETF"
    available, tail, first = price_limits(obj, start, end)
    base = None
    checked = [fingerprint]
    if cfg["benchmark"] == "0050":
        if region != "TW":
            raise ValueError("0050 僅能與台幣標的比較")
        base = benchmark_packet(root, cfg)
        checked.append(catalog.digest(base))
    if cfg.get("checked") and cfg["checked"] != checked:
        raise ValueError("預覽後資料已更新，請重新檢查")

    def verify(names, first):
        # Recompute validation boundaries (including the factor model's horizon) per group.
        options = dict(config, strategies=names, start=first, fingerprint=None)
        _, specs = plans(root, options, candidate=obj, baseline=base)
        if specs[0]["missing"]:
            raise ValueError("。".join(specs[0]["missing"].values()))
        return [spec["note"] for spec in specs]

    rows, ready, applicable, sources = [], [], [], []
    for name in cfg["strategies"]:
        row = dict(name=name, label=LABELS[name], status="不適用", required=None, available=None,
                   short=None, earliest=None, threshold="", reason="", kinds=[])
        rows.append(row)
        if fund and name in STOCK_ONLY:
            row["reason"] = "僅適用個股，ETF 無須補件"
            continue
        applicable.append(name)
        try:
            single = dict(cfg, strategies=[name])
            single["hybrids"] = hybrid.configure(single)
            need = hybrid.warmup(name, single)
            threshold, kinds = strategy_requirements(name, single, fund)
            index = max(need, first)
            earliest = tail[index]["date"] if index+1 < len(tail) else None
            row.update(required=need, available=min(need, available), short=max(0, need-available),
                       earliest=earliest, threshold=threshold)
            # A parameter error (e.g. zero monthly funding) cannot be repaired by importing data.
            parameters(single)
            row["kinds"] = kinds
            sources = verify([name], start)
        except ValueError as exc:
            row.update(status="需補件", reason=str(exc))
        else:
            row.update(status="可執行", kinds=[])
            ready.append(name)

    # Some combinations change the validation plan. Do not offer an unverified group.
    group_error = ""
    if len(ready) > 1:
        try:
            sources = verify(ready, start)
        except ValueError as exc:
            group_error = str(exc)
            ready, sources = [], []
    common = None
    dates = [r["earliest"] for r in rows if r["name"] in applicable]
    proposed = max(dates) if dates and all(dates) else None
    if proposed and ready != applicable and start < proposed < end:
        try:
            verify(applicable, proposed)
        except ValueError:
            pass  # Delaying the start would not resolve every blocker.
        else:
            common = proposed
    return dict(rows=rows, ready=ready, commonStart=common, checked=checked, sources=sources,
                groupError=group_error)


def plans(root, config, *, candidate=None, baseline=None):
    parameters(config)
    obj = packet(root, config) if candidate is None else candidate
    if config.get("fingerprint") and config["fingerprint"] != catalog.digest(obj):
        raise ValueError("資料已更新，請重新載入行情範圍")
    config = validation.options(config)
    plan = None
    requested_end = config["end"]
    if config["mode"]!="explore":
        dates = [r["date"] for r in prices(obj) if config["start"]<=r["date"]<=config["end"]]
        if not dates or dates[0]!=config["start"] or dates[-1]!=config["end"] or len(dates)>3000:
            raise ValueError("請選擇有效交易日起迄，單次最多 3,000 日")
        if any(not sessions.continuous({"date":a},{"date":b},obj["asset"]["market"]) for a,b in zip(dates,dates[1:])):
            raise ValueError("驗證區間需為連續開市日，請補齊缺口")
        plan = validation.plan(dates,obj["asset"]["market"],config)
        if catalog.path(root).is_file():
            with connection(root) as con:
                if (con.execute("SELECT 1 FROM sqlite_master WHERE name='holdouts'").fetchone()
                        and holdout.used(con,config["key"],plan["final"]["start"])):
                    raise ValueError("保留期間已使用或早於已揭露資料，請核對原紀錄或改用較晚的未見期間")
        config = dict(config,end=plan["developmentEnd"])
    primary = prepare(obj, config, True)
    primary["plan"]=plan
    if plan:
        primary["note"]["warnings"].append(f"已封存 {config['reserve']} 日，開發資料截至 {config['end']}")
    objects, specs = [obj], [primary]
    if config["benchmark"] == "0050":
        if obj["asset"]["market"] != "TW":
            raise ValueError("0050 僅能與台幣標的比較")
        other = baseline if baseline is not None else benchmark_packet(root, config)
        objects.append(other)
        specs.append(prepare(other, config, False))
        if [r["date"] for r in specs[0]["bars"]] != [r["date"] for r in specs[1]["bars"]]:
            raise ValueError("基準開市日與策略不一致")
    if plan:
        # Validate the requested holdout too, without revealing its prices.
        for source in objects:
            if reason := quality.price_block(source, "close", config["start"], requested_end):
                raise ValueError(source["key"]+" "+reason)
    return objects, specs


def evaluate(spec, name, config, update):
    # An unrelated selected strategy must not change the EMA seed or RSI smoother.
    if name in hybrid.LABELS:
        config = dict(config, hybrids=hybrid.configure(config))
    warmup = hybrid.warmup(name, config)
    history = spec["history"][-warmup:] if warmup else []
    model = Strategy(name, config, history, spec["events"], update, spec.get("evidence",{}).get(name))
    settings = dict(spec["settings"], stop=config.get("stop",0), take=config.get("take",0),
                    takeFirst=config.get("takeFirst",False))
    result = simulate(spec["asset"], spec["bars"], [], spec["actions"], settings, decide=model, audited=True)
    result.update(name=LABELS[name], strategy=name, skipped=model.skipped, indicators=model.indicators,
                  maxDrawdown=drawdowns(result["equity"]))
    return result


def baseline(spec,cfg,update):
    name = "dca" if cfg["benchmark"]=="dca" else "hold"
    base = evaluate(spec,name,dict(cfg,allocation=100,stop=0,take=0),update)
    base["name"]=spec["note"]["key"]+" · "+LABELS[name]
    return base


class Cancelled(Exception):
    pass


def execute(root, cfg, progress):
    progress(1, "核對行情與快照")
    from . import family
    try:
        cfg=validation.options(cfg)
        cfg.pop("takeFirst",None)
        cfg["hybrids"] = hybrid.configure(cfg)
        objects, specs = plans(root, cfg)
        fingerprints = [catalog.digest(obj) for obj in objects]
        if cfg.get("checked") and fingerprints != cfg["checked"]:
            raise ValueError("預覽後資料已更新，請重新檢查")
    except ValueError:
        key = cfg.get("key")
        if isinstance(key, str) and key:
            with catalog.execution(root, dict(task="web_backtest", family=family.identity(key),
                                              rejectedDigest=catalog.digest(cfg), config=dict(key=key))):
                raise
        raise
    if factors.NAME in cfg["strategies"]:
        cfg["factorRecipe"] = factors.recipe()
    progress(5, "凍結資料")
    versions = [frozen.remember(root, obj) for obj in objects]
    config = dict(cfg, version=versions[0], fingerprint=versions[0], checked=versions)
    if len(versions)>1:
        config["baseVersion"] = versions[1]
    from ..domain.reconcile import PROFILE
    settings = dict(task="web_backtest", family=family.identity(cfg["key"]), executionProfile=PROFILE, config=config, revision=git_revision(), calendar=sessions.VERSION,
                    seed=None, packages="Python 標準函式庫", engine="v2.5-ledger-1")
    settings["runManifest"] = manifest.build(settings, versions, dict(
        engine=settings["engine"], strategies=cfg["strategies"], factors=cfg.get("factorRecipe")))
    with catalog.execution(root, settings) as (con, run):
        n = len(specs[0]["bars"])
        names = [k for k in cfg["strategies"] if k not in specs[0]["missing"]]
        def step(index, name):
            def update(day):
                progress(10+int(34*(index+day/n)/(len(names)+1)), f"{name} · {day+1} / {n} 日")
            return update
        results = [evaluate(specs[0], name, cfg, step(i,LABELS[name])) for i,name in enumerate(names)]
        benchmark = baseline(specs[-1],cfg,step(len(names),"比較基準"))
        experiments.score(benchmark,benchmark,cfg)
        for result in results:
            experiments.score(result,benchmark,cfg)
            if [(r["date"], r["deposit"]) for r in result["equity"]] != [
                    (r["date"], r["deposit"]) for r in benchmark["equity"]]:
                raise ValueError("現金流日期或金額不符，拒絕比較")
            result["excess"] = float(result["summary"]["returnPct"])-float(benchmark["summary"]["returnPct"])
        plan=specs[0]["plan"]
        experiment=None
        if plan or cfg["sensitivity"] or cfg["stop"] or cfg["take"]:
            experiment=experiments.run_trials(con,run,objects,dict(cfg,strategies=names),plan,progress)
        progress(92, "核對每日權益並儲存")
        report = dict(config=config, runManifest=settings["runManifest"], executionProfile=PROFILE,
                      warnings=sorted({w for r in [*results, benchmark] for w in r["warnings"]}),
                      priceBasis=price_basis.describe(specs[0]["bars"]), experiment=experiment, periodEnd=specs[0]["bars"][-1]["date"],
                      notice="開發期間試算 · 分折結果另列，未包含最終保留集" if plan else NOTICE, sources=[p["note"] for p in specs], results=results,
                      bars=specs[0]["bars"], benchmark=benchmark, reference=reference(objects[0], specs[0]["bars"]),
                      calendar=sessions.VERSION, engine=settings["engine"], revision=settings["revision"])
        report["ranking"] = comparison.board([report])
        checksum = catalog.archive(con, catalog.encode(report).encode())
        progress(99, "完成對帳")
        con.execute("INSERT INTO web_backtests VALUES (?,?,?,?,?,?)",
                    (run,versions[0],cfg["key"],checksum,None,catalog.now()))
        con.execute("UPDATE runs SET result=? WHERE id=?", (checksum,run))
    return run

def saved(root, op, data):
    if op == "list" and not catalog.path(root).exists():
        return []
    with connection(root, write=op=="save") as con:
        if op == "list":
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name='web_backtests'").fetchone():
                return []
            return [dict(run=r, key=k, title=t, created=d, stamp=s, version=v) for r,k,t,d,s,v in con.execute(
                "SELECT w.run_id,w.asset,w.title,w.created,f.stamp,w.version FROM web_backtests w "
                "JOIN frozen_inputs f ON f.version=w.version AND f.asset=w.asset "
                "ORDER BY w.title IS NULL,w.created DESC")]
        run = data.get("run")
        if not isinstance(run, str) or not re.fullmatch("[a-f0-9]{32}", run):
            raise ValueError("回測識別碼無效")
        if op == "save":
            title = data.get("title")
            if not isinstance(title,str) or not 1 <= len(title.strip()) <= 80:
                raise ValueError("研究名稱需為 1～80 字")
            with con:
                if not con.execute("UPDATE web_backtests SET title=? WHERE run_id=?", (title.strip(),run)).rowcount:
                    raise ValueError("找不到回測紀錄")
            return dict(saved=True)
        row = con.execute("SELECT result_id,content_zlib,title,created FROM web_backtests "
                          "JOIN objects ON objects.id=result_id WHERE run_id=?", (run,)).fetchone()
        if not row:
            raise ValueError("找不到回測紀錄")
        try:
            report = json.loads(zlib.decompress(row[1]))
            if catalog.digest(report) != row[0]:
                raise ValueError()
        except (ValueError,zlib.error) as exc:
            raise ValueError("回測結果校驗失敗") from exc
        if not (report.get("config") or {}).get("key") or not report.get("sources"):
            if op == "teaching":
                raise ValueError("舊版紀錄缺少設定或來源，無法建立教學案例")
            asset, version = con.execute("SELECT asset,version FROM web_backtests WHERE run_id=?", (run,)).fetchone()
            return dict(report, run=run, checksum=row[0], title=row[2], created=row[3],
                        legacyOnly=True, legacyAsset=asset, legacyVersion=version)
        if op == "teaching":
            # The dashboard series ends at development. Never load holdout results.
            return {k: report[k] for k in ("bars", "config", "periodEnd")}
        from . import family
        holdout.info(con,run,report)
        report["family"] = family.history(con,report)
        report["runManifest"] = manifest.read(report)
        return dict(report, run=run, checksum=row[0], title=row[2], created=row[3])


class Jobs:
    """Single local worker with cooperative cancellation at each closing decision."""
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = dict(phase="idle")

    def running(self):
        with self.lock:
            return self.state["phase"] == "running"

    def worker(self, cfg):
        def progress(pct, label):
            with self.lock:
                if self.stop.is_set():
                    raise Cancelled()
                self.state.update(percent=pct, message=label)
        try:
            run = execute(self.root, cfg, progress)
            end = dict(phase="done", run=run, percent=100, message="回測完成")
        except Cancelled:
            end = dict(phase="cancelled", message="已取消，原有回測結果仍可開啟")
        except Exception as exc:
            end = dict(phase="failed", message=str(exc) or "執行失敗，請核對資料及設定")
        with self.lock:
            self.state.update(end)

    def dispatch(self, data):
        op = data.get("op")
        cfg = data.get("config", {})
        if not isinstance(cfg, dict):
            raise ValueError("請提供回測設定")
        if op=="reveal":
            if data.get("confirm") is not True or set(data)!={"op","run","confirm"} or self.running():
                raise ValueError("需在回測完成後明確確認揭露原實驗")
            return holdout.reveal(self.root,data["run"])
        if op in ("compare", "groups"):
            runs = data.get("runs")
            if (not isinstance(runs,list) or not 2<=len(runs)<=6
                    or any(not isinstance(x,str) for x in runs) or len(set(runs))!=len(runs)):
                raise ValueError("請選擇 2～6 份不同的回測紀錄")
            reports = [saved(self.root,"open",dict(run=k)) for k in runs]
            if any(r.get("legacyOnly") for r in reports):
                raise ValueError("舊版紀錄缺少設定或來源，僅供查閱，不納入排名")
            return comparison.grouped(reports) if op == "groups" else comparison.board(reports)
        if op == "describe":
            return describe(self.root, cfg)
        if op == "preflight":
            return preflight(self.root, cfg)
        if op == "check":
            objs, specs = plans(self.root, cfg)
            return dict(sources=[p["note"] for p in specs], checked=[catalog.digest(obj) for obj in objs])
        if op in ("save", "open", "list"):
            return saved(self.root, op, data)
        with self.lock:
            if op == "start":
                if self.state["phase"] == "running":
                    raise ValueError("已有回測進行中")
                self.stop.clear()
                self.state = dict(phase="running", job=uuid.uuid4().hex, key=cfg.get("key"),
                                  stamp=cfg.get("stamp"), percent=0, message="準備執行")
                threading.Thread(target=self.worker, args=(cfg,), daemon=True).start()
            elif op == "cancel":
                if data.get("job") != self.state.get("job") or self.state["phase"] != "running":
                    raise ValueError("指定回測已結束")
                if self.state["percent"] >= 99:
                    raise ValueError("回測已完成對帳")
                self.stop.set()
            elif op != "status":
                raise ValueError("回測操作無效")
            return dict(self.state)
