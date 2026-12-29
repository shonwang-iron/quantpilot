"""In-process compatibility service. Only callers on the local machine can supply paths."""
from hashlib import sha256
from pathlib import Path

from .. import backtest, compare
from ..domain import sessions
from ..domain.reconcile import PROFILE
from ..quant import catalog, execution

PERIODS = "nonoverlapping_round_trips"
NEXT = "next_bar_open"


def run(executionProfile, inputRefs, asOf, parameters=None):
    cutoff = compare.timestamp(asOf)
    params = dict(parameters or {})
    warnings = ["成交、成本與暖機規則依模式而異，禁止跨模式排名。"]
    if executionProfile == PROFILE:
        bars = inputRefs["bars"]
        market = inputRefs["asset"]["market"]
        if any(sessions.boundary(row["date"], market) > cutoff for row in bars):
            raise ValueError("帳本只接受截止前已收盤交易日")
        sources = {k: catalog.digest(v) for k, v in inputRefs.items()}
        result = execution.simulate(**inputRefs, settings=params, audited=True)
        warnings.extend(result["warnings"])
    else:
        if executionProfile not in (PERIODS, NEXT):
            raise ValueError("未知成交模式")
        paths = {k: Path(v) for k, v in inputRefs.items()}

        def hashes():
            return {k: sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}

        sources = hashes()
        if executionProfile == PERIODS:
            news = compare.load_news(paths["news"])
            train = compare.load_news(paths["train"]) if "train" in paths else None
            periods = compare.load_periods(paths["periods"])
            if periods[-1]["_exit"] > cutoff or any(r["_time"] > cutoff for r in news):
                raise ValueError("區間或新聞超過截止時間")
            result = compare.compare(news, periods, train, **params)
        else:
            prices = backtest.load_bars(paths["prices"])
            signals = backtest.load_signals(paths["signals"], params.get("method"))
            if prices.close_at.max() > cutoff or any(r["_time"] > cutoff for r in signals):
                raise ValueError("行情或訊號超過截止時間")
            bars, quality = backtest.align_signals(prices, signals)
            result, _, _ = backtest.run_backtest(bars, **{k: v for k, v in params.items() if k != "method"})
            result["signal_quality"] = quality
        if sources != hashes():
            raise ValueError("執行期間輸入已變更，請重新執行")
    spec = dict(schemaVersion=1, asOf=asOf, inputRefs=sources, parameters=params, executionProfile=executionProfile)
    return dict(**spec, checksum=catalog.digest([spec, result]), warnings=warnings, result=result)


def examples(folder):
    refs = {name: folder / (name + "_demo.csv") for name in ("news", "periods", "ohlc", "signals")}
    cutoff = "2026-02-01T00:00:00Z"
    rows = [run(PERIODS, dict(news=refs["news"], periods=refs["periods"]), cutoff)]
    try:
        rows.append(run(NEXT, dict(prices=refs["ohlc"], signals=refs["signals"]), cutoff))
    except ImportError:
        rows.append(dict(executionProfile=NEXT, warnings=["缺少本機 backtesting 或 pandas 套件"]))
    return dict(profiles=rows)
