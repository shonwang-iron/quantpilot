"""Chronological validation, isolated final measurements and execution edge cases."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import math
import sqlite3
import unittest

from quantpilot.quant import catalog, metrics, validation
from quantpilot.quant.strategies import Strategy
from quantpilot.quant.strategies.technical import Indicator
from tests import test_web_backtest as web, test_data_workspace_execution as ledger


class ValidationTests(unittest.TestCase):
    fixture = web.WebTests.fixture
    replay = web.WebTests.replay

    def setUp(self):
        web.WebTests.setUp(self)
        self.cfg.update(mode="expanding", train=15, window=8, folds=2, reserve=10, gap=1, horizon=3)

    def test_boundaries(self):
        days = [r["date"] for r in self.rows]
        for mode, n in [("split", 1), ("rolling", 2), ("expanding", 2)]:
            plan = validation.plan(days, "TW", dict(self.cfg, mode=mode))
            self.assertEqual(len(plan["folds"]), n)
            self.assertEqual(plan["final"]["start"], days[-10])
            for f in [*plan["folds"], plan["final"]]:
                self.assertLess(f["maxAvailable"], f["maxLabel"])
                self.assertLess(f["maxLabel"][:10], f["start"])
                self.assertEqual((f["purged"], f["gap"], f["embargo"]), (3, 1, 0))
                if mode == "rolling":
                    self.assertEqual(f["size"], 15)
        with self.assertRaisesRegex(ValueError, "不足"):
            validation.plan(days[:30], "TW", self.cfg)

    def test_overlap_unavailable_and_embargo(self):
        def t(n):
            return datetime(2026, 5, 1, tzinfo=timezone.utc) + timedelta(days=n)
        samples = [dict(decision=t(i).isoformat(), available=t(j).isoformat(), labelEnd=t(k).isoformat())
                   for i,j,k in [(0,0,1), (1,2,1), (2,2,3), (4,4,4), (5,5,6), (7,7,8)]]
        kept, counts = validation.purge(samples, t(3), t(4), t(6))
        self.assertEqual(kept, [samples[0], samples[-1]])
        self.assertEqual(counts, dict(overlap=2, embargo=1, unavailable=1))

    def test_holdout_prices_never_enter_development(self):
        a = self.replay()
        for r in self.rows[-10:]:
            r.update(open=400, low=300, high=501, close=500, volume=0)
        self.fixture(self.key, self.rows)
        b = self.replay()
        self.assertNotEqual(a["config"]["version"], b["config"]["version"])
        for k in ("experiment", "results", "bars", "benchmark"):
            self.assertEqual(a[k], b[k])
        exp = a["experiment"]
        self.assertEqual(a["bars"][-1]["date"], self.rows[-11]["date"])
        self.assertTrue(any(t["status"]=="失敗" and t["params"]=={"fast":0} for t in exp["trials"]))
        self.assertTrue(all(t["end"] <= a["periodEnd"] for t in exp["trials"]))
        self.assertEqual(exp["accesses"], 0)
        self.assertNotIn("released", exp)
        with closing(sqlite3.connect(catalog.path(self.root))) as db:
            for table, count in (("validation_trials", len(exp["trials"])), ("validation_folds", 3)):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table} WHERE run_id=?", (a["run"],)).fetchone()[0], count)

    def test_explicit_reveal_and_read_only_recheck(self):
        explored = self.replay(dict(self.cfg, mode="explore"))
        self.assertFalse(explored["validationEligibility"]["eligible"])
        a = self.replay()
        b = self.replay(dict(self.cfg, allocation=60))
        data = dict(op="reveal", run=a["run"], confirm=True)
        for change in [dict(confirm=False), dict(config=self.cfg)]:
            with self.assertRaisesRegex(ValueError, "確認"):
                self.api.dispatch(dict(data, **change))
        self.assertFalse(self.api.dispatch(data)["verified"])
        self.assertTrue(self.api.dispatch(data)["verified"])
        out = self.api.dispatch(dict(op="open", run=a["run"]))["experiment"]
        self.assertEqual(out["accesses"], 2)
        with self.assertRaisesRegex(ValueError, "已使用"):
            self.replay(dict(self.cfg, allocation=70))
        self.assertTrue(out["released"]["previouslyExplored"])
        self.assertFalse(out["independentEligible"])
        self.assertFalse(out["independentResults"])
        self.assertEqual(out["released"]["results"]["ma"]["params"], out["winners"]["ma"])
        with self.assertRaisesRegex(ValueError, "重疊"):
            self.api.dispatch(dict(data, run=b["run"]))

    def test_indicators_independent_of_other_selected_strategies(self):
        cfg = dict(self.cfg, mode="explore", strategies=["rsi"], rsiDays=2, lookback=5, skip=1)
        alone = self.replay(cfg)["results"][0]
        both = self.replay(dict(cfg, strategies=["rsi", "momentum"]))["results"][0]
        self.assertEqual(alone, both)

    def test_first_unseen_release_is_independent_once(self):
        doc = self.replay()
        self.assertFalse(doc["experiment"]["independentEligible"])
        req = dict(run=doc["run"],confirm=True,op="reveal")
        self.api.dispatch(req)
        before = self.api.dispatch(dict(op="open",run=doc["run"]))["experiment"]
        self.assertTrue(before["independentEligible"])
        self.assertIn("ma",before["independentResults"])
        self.api.dispatch(req)
        after = self.api.dispatch(dict(op="open",run=doc["run"]))["experiment"]
        self.assertEqual(before["independentResults"],after["independentResults"])
        self.assertEqual(after["accesses"],2)

    def test_other_development_period_warning(self):
        old = self.replay()
        self.replay(dict(self.cfg, reserve=6))
        opened = self.api.dispatch(dict(op="open", run=old["run"]))
        self.assertTrue(opened["experiment"]["previouslyExplored"])

    def test_eight_strategies_stress_and_risk_metrics(self):
        cfg = dict(self.cfg, strategies=["hold","dca","drip","ma","rsi","macd","bands","momentum"],
                   rsiDays=3, signalDays=2, bandDays=4, lookback=3, skip=1, stop=5, take=10)
        doc = self.replay(cfg)
        self.assertEqual(len(doc["results"]), 8)
        trials = doc["experiment"]["trials"]
        self.assertTrue({"手續費壓力","滑價壓力","雙觸先停利"}.issubset({t["phase"] for t in trials}))
        for r in doc["results"]:
            self.assertEqual(len(r["metrics"]), 23)
            self.assertTrue({"turnover","fee","tax","slippage"} <= {m["key"] for m in r["metrics"]})
            self.assertTrue(all(m["reason"] if m["value"] is None else math.isfinite(m["value"]) for m in r["metrics"]))
            self.assertAlmostEqual(r["periods"]["2026"], float(r["summary"]["returnPct"]), places=5)
            self.assertEqual(len(r["daily"]), len(r["equity"])-1)


class TradingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(date=d, volume=1000, open=100, high=100, low=100, close=100) for d in ledger.DATES]
        self.cfg = dict(ledger.CONFIG, initial=10000, rules=[dict(ledger.RULE, buy_minimum=0, sell_minimum=0, sell_tax_bps=0)])

    def test_dual_hit_order_and_gap(self):
        self.rows[1].update(high=120, low=80)
        def trade(first=False):
            return ledger.simulate(ledger.ASSET, self.rows, [ledger.BUY], [],
                                   dict(self.cfg, stop=10, take=10, takeFirst=first))
        for first, price in [(False,90), (True,110)]:
            out = trade(first)
            self.assertTrue(out["signals"][-1]["ambiguous"])
            fill = out["fills"][-1]
            self.assertIsNone(fill["time"]["utc"])
            self.assertEqual(float(fill["price"]), price)
            self.assertEqual(float(fill["open"]), 100)
        self.rows[1].update(high=100, low=100)
        self.rows[2].update(open=70, low=65, high=115)
        out = trade(True)
        self.assertEqual(float(out["fills"][-1]["price"]), 70)
        self.assertIn("跳空停損", out["orders"][-1]["reason"])

    def test_reinvest_only_cash_received_once(self):
        div = dict(ledger.DIV, payment_date=ledger.DATES[3])
        for strategy, shares in [("drip",102), ("dca",100)]:
            model = Strategy(strategy, dict(fast=2,slow=3,allocation=100), [], {}, lambda _:None)
            out = ledger.simulate(ledger.ASSET, self.rows, [], [div,div], self.cfg, decide=model)
            self.assertEqual(out["equity"][-1]["shares"], shares)
            self.assertEqual(float(out["equity"][-1]["equity"]), 10200)
            if strategy=="drip":
                self.assertEqual([f["date"] for f in out["fills"]], [ledger.DATES[1], ledger.DATES[4]])

    def test_indicator_signals_and_warmup(self):
        cfg = dict(fast=2, slow=3, signalDays=2, bandDays=3, bandWidth=1, rsiDays=2, lookback=2, skip=1)
        for name, prices in [("rsi",[5,4,3]), ("macd",[1,2,3,6]), ("bands",[5,5,3]), ("momentum",[1,2,3,1])]:
            model = Indicator(name, cfg)
            for v in prices[:-1]:
                self.assertFalse(model.push(v, None))
            self.assertTrue(model.push(prices[-1], None)["buy"], name)

    def test_cashflow_and_undefined_ratios(self):
        rows = [dict(date=d, deposit=c, equity=v, marketValue=0, nav=1) for d,c,v in
                [("2025-01-01",100,100), ("2025-05-01",0,100), ("2026-01-01",50,160)]]
        self.assertAlmostEqual(metrics.xirr(rows),10)
        rows[-1]["equity"] = 150
        result = dict(equity=rows, summary=dict(returnPct=0, costs=0), asset=ledger.ASSET,
                      fills=[], cashflows=[], maxDrawdown=0)
        fields = {v["key"]:v for v in metrics.compute(result, result, {})["metrics"]}
        for key in ("sharpe","sortino","win","alpha","beta","calmar","pf"):
            self.assertIsNone(fields[key]["value"])
            self.assertTrue(fields[key]["reason"])
