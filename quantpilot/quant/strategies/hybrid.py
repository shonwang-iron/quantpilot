"""Two bounded condition trees. Every leaf uses information known by the close."""
from .technical import Indicator, lookback

VERSION = "hybrid-v1"
LABELS = {"qualityTrend": "基本面＋技術面", "sectorMood": "產業趨勢＋市場情緒"}
DOMAINS = {
    "qualityTrend": (("growth", "value"), ("ma", "rsi", "macd", "bands", "momentum")),
    "sectorMood": (("cycle",), ("mood",)),
}
NAMES = {"growth":"基本面成長", "value":"估值分位", "ma":"均線", "rsi":"RSI", "macd":"MACD",
         "bands":"布林通道", "momentum":"動能", "cycle":"產業景氣", "mood":"情緒與熱度"}


def default(name):
    groups = [dict(signals=[domain[0]], entry="OR", exit="OR", weight=w)
              for domain, w in zip(DOMAINS[name], (60, 40))]
    return dict(version=VERSION, entry="AND", exit="OR", cap=100, groups=groups)


def validate(node, keys):
    if not isinstance(node, dict) or set(node) != set(keys):
        raise ValueError("混合策略條件欄位不符")
    if any(node[k] not in ("AND", "OR") for k in ("entry", "exit")):
        raise ValueError("進出場條件僅支援 AND 或 OR")


def configure(cfg):
    trees = cfg.get("hybrids", {})
    if not isinstance(trees, dict) or any(k not in DOMAINS for k in trees):
        raise ValueError("混合策略名稱無效")
    active = {}
    for name in DOMAINS:
        if name not in cfg.get("strategies", []):
            continue
        tree = trees.get(name, default(name))
        validate(tree, ("version", "entry", "exit", "cap", "groups"))
        if tree["version"] != VERSION:
            raise ValueError("不支援此混合策略版本，請重新設定")
        if type(tree["cap"]) is not int or not 1 <= tree["cap"] <= 100:
            raise ValueError("混合策略配置上限需為 1～100 的整數")
        groups = tree["groups"]
        if not isinstance(groups, list) or len(groups) != 2:
            raise ValueError("需保留兩個條件群組")
        for group, allowed in zip(groups, DOMAINS[name]):
            validate(group, ("signals", "entry", "exit", "weight"))
            keys = group["signals"]
            if (not isinstance(keys, list) or not 1 <= len(keys) <= len(allowed)
                    or any(k not in allowed for k in keys) or len(set(keys)) != len(keys)):
                raise ValueError("各組須選擇有效且不重複的條件")
            if type(group["weight"]) is not int or not 1 <= group["weight"] <= 99:
                raise ValueError("各組權重須為 1～99 的整數")
        if sum(group["weight"] for group in groups) != 100:
            raise ValueError("兩組權重合計須為 100%")
        active[name] = tree
    return active


def keys(tree):
    return [k for group in tree["groups"] for k in group["signals"]]


def warmup(name, cfg):
    if name not in DOMAINS:
        return lookback(name, cfg)
    return max(lookback(k, cfg) for k in keys(cfg["hybrids"][name]))


def technical(key, cfg, history, bars, actions):
    # Keep each indicator's seed independent of the other selected strategies.
    length = lookback(key, cfg)
    indicator = Indicator(key, cfg)
    output = {}
    for i, bar in enumerate(history[-length:] + bars):
        d = bar["date"]
        data = indicator.push(float(bar["close"]), actions.get((d, "splits")))
        if i < length or not data:
            continue
        values = "、".join(f"{label} {data[k]:.4f}" for k,label in (
            ("value","值"), ("threshold","訊號線"), ("upper","上軌"), ("lower","下軌")) if k in data)
        if key=="ma":
            values = f"短均 {data['value']:.4f}、長均 {data['threshold']:.4f}"
        output[d] = dict(data, reason=values, source="收盤價 "+d)
    return output


def joined(op, flags):
    return all(flags) if op == "AND" else any(flags)


def decide(tree, leaves):
    groups, notes, sources, missing = [], [], [], []
    for group in tree["groups"]:
        buy, sell, details = [], [], []
        for key in group["signals"]:
            item = leaves.get(key)
            buy.append(bool(item and item["buy"]))
            sell.append(bool(item and item["sell"]))
            if not item:
                missing.append(NAMES[key])
                details.append(NAMES[key]+" 缺資料")
                continue
            state = "進場命中" if item["buy"] else "退出命中" if item["sell"] else "未命中"
            details.append(f"{NAMES[key]} {state}（{item['reason']}）")
            src = item["source"]
            sources.extend(src if isinstance(src,list) else [src])
        enter = joined(group["entry"], buy)
        leave = joined(group["exit"], sell)
        groups.append((enter, leave, group["weight"]))
        heading = f"{group['weight']}% 組"
        if len(details)>1:
            heading += f"（進 {group['entry']}／退 {group['exit']}）"
        notes.append(heading+" · "+"、".join(details))
    weight = sum(w for yes, _, w in groups if yes)
    exit_hit = joined(tree["exit"], [g[1] for g in groups])
    entry_hit = joined(tree["entry"], [g[0] for g in groups])
    allow = entry_hit and not missing and not exit_hit
    action = "退出優先" if exit_hit else "缺資料暫停進場" if missing else "進場" if allow else "觀察"
    prefix = f"{action} · 進 {tree['entry']}／退 {tree['exit']} · 命中權重 {weight}%"
    return dict(buy=allow, sell=exit_hit, missing=missing, weight=weight, source=sources,
                reason=" · ".join([prefix, *notes]))


def compile_tree(name, cfg, data, history, bars, actions):
    tree = cfg["hybrids"][name]
    series = {k:data[k] if k in data else technical(k,cfg,history,bars,actions) for k in keys(tree)}
    return {bar["date"]:decide(tree, {k:stream.get(bar["date"]) for k,stream in series.items()})
            for bar in bars}
