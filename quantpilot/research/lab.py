"""Read-only bridge between research snapshots and the original QuantPilot tools."""

import argparse
import csv
import io
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from importlib import metadata, util
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfoNotFoundError

from .. import backtest, compare, feature_strategy, news_data, sentiment
from . import availability, intelligence, quality, sessions

PROJECT = Path(__file__).resolve().parents[2]
PACKAGES = {
    "snownlp": "snownlp", "vaderSentiment": "vaderSentiment", "scikit-learn": "sklearn",
    "numpy": "numpy", "scipy": "scipy", "pandas": "pandas", "backtesting": "backtesting",
    "torch": "torch", "transformers": "transformers", "tzdata": "tzdata",
}
GROUPS = {"nlp": ("snownlp", "vaderSentiment"), "ridge": ("numpy", "scipy", "scikit-learn"),
          "test": ("backtesting", "pandas"), "deep": ("torch", "transformers"), "rl": ("torch", "numpy")}
ENGINES = ("rules", "lexicon", "nlp", "deep")
TASKS = ("sentiment", "ridge", "test", "profiles")


def local_model():
    value = os.environ.get("QUANTPILOT_SENTIMENT_MODEL")
    if not value:
        return None
    path = Path(value)
    if (path.is_absolute() and (path / "config.json").is_file()
            and (path / "model.safetensors").is_file()):
        return path
    return None


def environment():
    packages = {}
    for name, module in PACKAGES.items():
        try:
            packages[name] = metadata.version(name) if util.find_spec(module) else None
        except (metadata.PackageNotFoundError, ImportError, ValueError):
            packages[name] = None
    available = {k: all(packages[n] for n in names) for k, names in GROUPS.items()}
    model = local_model()
    return dict(python=sys.version.split()[0], venv=sys.prefix != sys.base_prefix,
                project=Path(sys.prefix).resolve() == (PROJECT/".venv").resolve(),
                packages=packages, available=available, model=model.name if model else None)


def options(payload):
    engine, task = payload.get("engine", "rules"), payload.get("task", "sentiment")
    if engine not in ENGINES or task not in TASKS:
        raise ValueError("無效的分析引擎或研究項目")
    cost = payload.get("cost", 10)
    if type(cost) not in (int, float) or not 0 <= cost < 1000:
        raise ValueError("單邊成本須介於 0 至未滿 1000 個基點")
    return engine, task, cost


def read_snapshot(folder):
    path = folder / "report.json"
    if path.resolve() != path or not (folder/"dashboard.html").is_file():
        raise ValueError("找不到完整研究快照")
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if asset["market"] + "-" + asset["symbol"] != folder.parent.name:
        raise ValueError("研究代號與快照不符")
    return report


def public_records(report, snapshot_at=None):
    """Never pass private prompts, manually pasted answers or AI events into a model."""
    raw = report.get("research", {}).get("data", {}).get("events", [])
    for row in raw:
        title = news_data.clean_text(row.get("title"))
        if (not title or intelligence.SPAM.search(title) or intelligence.source_tier(row) == "D"
                or not (row.get("official") or intelligence.related(title, report["asset"]))):
            continue
        # For old reports the completed snapshot is the earliest provable processing bound.
        item = dict(row, computed_at=row.get("computed_at") or snapshot_at)
        ready = availability.available(item, report["asset"]["market"])
        yield dict(title=title, text=title, url=row.get("url") or "", source=row.get("source") or "",
                   published_at=row.get("published_at") or "",
                   available_at=ready or "")


def read_input(text, symbol):
    if not isinstance(text, str) or not text.strip() or len(text) > 1000000:
        raise ValueError("請提供 100 萬字內的 CSV 或 JSONL 新聞")
    text = text.lstrip("\ufeff").strip()
    rows = ([json.loads(line) for line in text.splitlines() if line.strip()] if text.startswith("{")
            else list(csv.DictReader(io.StringIO(text))))
    if not rows or len(rows) > 2000:
        raise ValueError("每次可匯入 1～2000 筆新聞")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("每行須為一筆新聞物件")
        for field in ("sources", "quality_flags"):
            row.pop(field, None)
        if any(not isinstance(v, str) for v in row.values()):
            raise ValueError("新聞欄位須為文字")
        if row.get("symbol") and row["symbol"].strip().upper() != symbol:
            raise ValueError("新聞代號與研究標的不符")
    return rows


def dataset(root, payload):
    if payload.get("demo") is True:
        return news_data.read_records(PROJECT/"examples"/"feature_news_demo.csv"), None, "DEMO", None, 0
    key, stamp = payload.get("key"), payload.get("stamp")
    if (not isinstance(key, str) or not re.fullmatch(r"(?:TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}", key)
            or ".." in key or not isinstance(stamp, str) or not re.fullmatch(r"\d{8}T\d{12}Z", stamp)):
        raise ValueError("請選擇有效研究快照")
    folder = root / key / stamp
    report = read_snapshot(folder)
    cutoff = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
    if "news" in payload:
        raw = read_input(payload["news"], report["asset"]["symbol"])
        market = report["asset"]["market"]
        for row in raw:
            if row.get("available_at"):
                clocks = [availability.utc(row[k], market) for k in
                          ("published_at", "available_at", "first_obtained", "obtained", "computed_at")
                          if row.get(k)]
                row["available_at"] = max(clocks, key=datetime.fromisoformat) if all(clocks) else ""
        return raw, report, key, cutoff, 0
    raw = list(public_records(report, cutoff.isoformat()))
    count = 1
    # For historical tests recover first observations across previous runs of the same asset.
    if payload.get("task") in ("ridge", "test"):
        for prev in sorted(folder.parent.iterdir(), reverse=True):
            if count >= 60:
                break
            if prev.name < stamp and re.fullmatch(r"\d{8}T\d{12}Z", prev.name) and (prev/"dashboard.html").is_file():
                when = datetime.strptime(prev.name, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
                raw.extend(public_records(read_snapshot(prev), when.isoformat()))
                count += 1
    return raw, report, key, cutoff, count


def score(rows, engine):
    texts = [r["text"] for r in rows]
    if engine == "nlp":
        from ..nlp_sentiment import NLPSentiment
        return NLPSentiment("auto").predict_many(texts)
    if engine == "deep":
        from ..deep_sentiment import DeepSentiment
        model = local_model()
        if model is None:
            raise ValueError("未設定可用的本機三分類模型，請使用其他引擎")
        return DeepSentiment(str(model)).predict_many(texts)
    if engine == "lexicon":
        return [sentiment.lexicon_sentiment(t) for t in texts]
    results = []
    for text in texts:
        value = intelligence.sentiment_score(text)
        results.append(dict(score=value, label={1: "positive", 0: "neutral", -1: "negative"}.get(value),
                            status="ok" if value is not None else "unknown"))
    return results


def classify(rows, engine):
    predictions = score(rows, engine)
    if len(predictions) != len(rows):
        raise ValueError("模型結果與新聞筆數不符")
    results = []
    pairs = []
    for row, prediction in zip(rows, predictions):
        value = prediction["score"]
        if value is None or prediction.get("status") == "no_lexicon_matches":
            continue
        if not math.isfinite(value) or not -1 <= value <= 1:
            raise ValueError("模型分數無效")
        if row.get("label"):
            pairs.append((row["label"], prediction["label"]))
        compact = {k: prediction.get(k) for k in ("label", "score", "status")}
        results.append(dict(row, prediction=compact, score=value, backend=prediction.get("backend", engine)))
    return results, compare.classification(pairs)


def session_bars(report):
    """Daily session proxies for a research-only replay, never actual intraday fills."""
    asset = report["asset"]
    data = report["research"]["data"]
    rows, _, status = quality.assess(asset, data, today=datetime.fromisoformat(report["date"]).date())
    if status["blocks"]:
        raise ValueError("行情檢查未通過，實驗暫停。" + "、".join(status["blocks"]))
    if asset.get("type") == "指數":
        raise ValueError("指數無法直接模擬個股成交")
    bars = []
    for row in rows[-756:]:
        opened = sessions.boundary(row["date"], asset["market"], False)
        end = sessions.boundary(row["date"], asset["market"])
        if not opened or not end:
            raise ValueError("實驗行情含休市日或未知交易日")
        if not all(quality.positive(row.get(k)) for k in ("open", "high", "low", "close", "adjusted")):
            raise ValueError("快照缺少有效開高低收或還原價，無法模擬交易")
        if not row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]:
            raise ValueError("快照開高低收不一致，無法模擬交易")
        factor = row["adjusted"] / row["close"]
        bars.append(dict(open_at=opened.isoformat(), close_at=end.isoformat(),
                         **{k.title(): row[k]*factor for k in ("open", "high", "low", "close")}))
    return bars


def periods(bars):
    return [dict(entry_at=r["open_at"], exit_at=r["close_at"], _entry=compare.timestamp(r["open_at"]),
                 _exit=compare.timestamp(r["close_at"]), _open=r["Open"], _close=r["Close"]) for r in bars]


class Predictions:
    def __init__(self, rows):
        self.rows = rows

    def predict_many(self, texts):
        return [r["prediction"] for r in self.rows]


def experiment(rows, report, task, cost):
    demo = report is None
    if demo:
        with (PROJECT/"examples"/"ohlc_demo.csv").open(encoding="utf-8-sig") as fp:
            bars = [{**r, **{k: float(r[k]) for k in ("Open", "High", "Low", "Close", "Volume")}}
                    for r in csv.DictReader(fp)]
    else:
        bars = session_bars(report)
    if len(bars) < 4:
        raise ValueError("可用交易日不足")
    calendar = periods(bars)
    eligible = []
    for r in rows:
        when = compare.timestamp(r["available_at"])
        if calendar[0]["_entry"]-timedelta(days=4) <= when < calendar[-1]["_entry"]:
            eligible.append(dict(r, _time=when))
    if not eligible:
        raise ValueError("沒有在歷史開盤前已取得的有效新聞。請累積快照或匯入含取得時間的同標的新聞。")
    if task == "ridge":
        samples = feature_strategy.build_samples(eligible, calendar, Predictions(eligible))
        active = [s for s in samples if s["news_count"]]
        minimum = 2 if demo else 30
        if len(active) <= minimum:
            raise ValueError(f"僅有 {len(active)} 個含新聞交易日，至少需 {minimum+1} 日才能逐期驗證。")
        first = active[max(minimum, len(active)-60)]["period"]["_entry"]
        result = feature_strategy.backtest(active, first, min_train=minimum, cost_bps=cost)
        return dict(executionProfile="ridge.periods", methods=result["methods"], test=len(result["decisions"]), train=minimum,
                    start=result["decisions"][0]["entry_at"], end=result["decisions"][-1]["exit_at"])
    # The old backtest enters on the next bar. Defer any intraday story until the next session.
    import pandas as pd
    frame = pd.DataFrame(bars)
    frame["open_at"] = pd.to_datetime(frame["open_at"], utc=True)
    frame = frame.set_index("open_at")
    aligned, audit = backtest.align_signals(frame, eligible, pre_open=True)
    if not aligned["NewsCount"].iloc[1:-2].sum():
        raise ValueError("新聞落在暖機期或行情尾端，缺少足夠的後續開盤資料。")
    result, _, _ = backtest.run_backtest(aligned, cost_bps=cost)
    return dict(executionProfile="next_bar_open.pre_open", metrics=result["metrics"], alignment=audit, start=bars[0]["open_at"], end=bars[-1]["open_at"])


def analyse(root, payload):
    engine, task, cost = options(payload)
    from . import lab_validation
    if task == "profiles":
        from ..adapters import legacy
        return legacy.examples(PROJECT/"examples")
    raw, report, key, cutoff, snapshots = dataset(root, payload)
    rows, stats = news_data.preprocess(raw, cutoff=cutoff)
    limit = 150 if engine == "deep" else 1500
    if not rows:
        raise ValueError("缺少可用新聞。請核對來源、發布日、含時區的實際取得時間及快照截止日。")
    if len(rows) > limit:
        raise ValueError(f"本次有 {len(rows)} 筆，請縮小新聞輸入範圍至 {limit} 筆以內。")
    scored, metrics = classify(rows, engine)
    result = dict(key=key, demo=report is None, engine=engine, task=task, cost=cost, snapshots=snapshots,
                  input=len(raw), rejected=len(stats["rejected"]), duplicates=stats["duplicates_removed"],
                  future=stats.get("after_cutoff", 0), unscored=len(rows)-len(scored), scored=len(scored),
                  distribution=dict(Counter(r["prediction"]["label"] for r in scored)),
                  average=mean(r["score"] for r in scored) if scored else None, evaluation=metrics,
                  rows=scored, cleaned=rows)
    # Keep the preview/legacy experiment contract. Validation needs every original observation.
    validation_raw = raw
    if report is None:
        validation_raw = sum((news_data.read_records(PROJECT/"examples"/file)
                              for file in ("train_demo.csv", "news_demo.csv")), [])
        labelled, _ = news_data.preprocess(validation_raw)
    else:
        labelled = rows
    originals, _ = news_data.preprocess(validation_raw, cutoff=cutoff, deduplicate=False)
    predictions = {name: scored if name == engine and labelled is rows else classify(labelled, name)[0]
                   for name in dict.fromkeys(("rules", "lexicon", engine))}
    result["validation"] = lab_validation.evaluate(originals, predictions, payload.get("testFromUTC"))
    if task != "sentiment":
        try:
            result["experiment"] = experiment(scored, report, task, cost)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            result["limitation"] = str(exc)
    return result


def worker(root, payload):
    """Run optional imports in a separate process. Inputs are data, never command-line code."""
    python = PROJECT/".venv"/("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        python = sys.executable
    env = dict(os.environ, PYTHONUTF8="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    try:
        proc = subprocess.run([str(python), "-B", "-m", "quantpilot.research.lab", "--root", str(root)],
                              cwd=PROJECT, env=env, input=json.dumps(payload, ensure_ascii=False),
                              capture_output=True, encoding="utf-8", errors="replace", timeout=180)
        if proc.returncode:
            raise ValueError("研究工具程序無法啟動，請檢查專案環境。")
        result = json.loads(proc.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("研究工具逾時，請縮小輸入範圍。") from exc
    if "error" in result:
        raise ValueError(result["error"])
    return result


def main():
    parser = argparse.ArgumentParser(description="研究工具離線工作程序")
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        payload = json.load(sys.stdin)
        if payload.get("task") == "environment":
            result = environment()
        else:
            result = analyse(args.root.resolve(), payload)
        output = json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (ImportError, RuntimeError, OSError) as exc:
        output = json.dumps({"error": "套件或模型無法載入，請檢查環境或改用詞典。"+str(exc)[:160]})
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, IndexError, csv.Error) as exc:
        output = json.dumps({"error": str(exc)[:240]})
    print(output)


if __name__ == "__main__":
    main()
