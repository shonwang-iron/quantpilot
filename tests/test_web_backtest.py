"""Synthetic trading sessions for the historical exploration page."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.research import backtests as bt, sessions


def prices(region="TW"):
    rows = []
    for i in range(100):
        d = date(2026, 3, 2) + timedelta(days=i)
        if sessions.trading(d, region):
            price = 100 + abs((len(rows) % 14)-7)
            rows.append(dict(date=d.isoformat(), open=price, high=price+1, low=price-1, close=price,
                             adjusted=price*2, volume=100000))
    return rows


class WebTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.api = bt.Jobs(self.root)
        self.stamp = "20260612T000000000000Z"
        self.rows = prices()
        self.key = "TW-2330"
        self.doc = self.fixture(self.key,self.rows)
        self.cfg = dict(key=self.key,stamp=self.stamp,strategies=["hold","dca","ma"],benchmark="hold",
                        start=self.rows[6]["date"],end=self.rows[-1]["date"],fast=2,slow=5,day=15,initial=10000,
                        monthly=2000,allocation=90,fee=10,tax=20,slip=5,minimum=1,lot=1,settlement=1,participation=5)

    def fixture(self,key,rows,actions=None):
        market, symbol = key.split("-")
        asset = dict(market=market,symbol=symbol,currency="TWD" if market=="TW" else "USD",
                     type="ETF" if symbol=="0050" else "股票")
        data = dict(prices=rows, sources=[dict(title="日線",kind="價格",series="history",
                    actions=actions or [],url="https://example.org/prices",source="測試")])
        folder=self.root/key/self.stamp
        folder.mkdir(parents=True,exist_ok=True)
        (folder/"dashboard.html").touch()
        path=folder/"report.json"
        path.write_text(json.dumps(dict(asset=asset,date=rows[-1]["date"],research=dict(data=data))))
        return path

    def replay(self, cfg=None):
        run = bt.execute(self.root,cfg or self.cfg,lambda *_: None)
        return self.api.dispatch(dict(op="open",run=run))

    def test_scoped_quality_in_exploration_and_validation(self):
        doc = json.loads(self.doc.read_text())
        doc["research"]["data"]["quote"] = dict(date=self.cfg["end"], price=150)
        self.doc.write_text(json.dumps(doc))
        report = self.replay()
        note = report["sources"][0]
        self.assertIn("0.5%", " ".join(note["warnings"]))
        self.assertIn(self.cfg["end"], " ".join(note["warnings"]))
        earlier = self.replay(dict(self.cfg, end=self.rows[-2]["date"]))
        self.assertFalse(earlier["sources"][0]["warnings"])
        obj = bt.packet(self.root, self.cfg)
        with self.assertRaisesRegex(ValueError, "0.5%"):
            bt.prepare(obj, dict(self.cfg, mode="split"), True)
        obj.pop("qualityIssues")  # Legacy packet without per-date scopes
        obj["data"].pop("quote")
        obj["qualityBlocks"] = ["日線缺少還原價，無法排除除息或分割影響"]
        self.assertFalse(bt.prepare(obj, self.cfg, True)["note"]["warnings"])

    def test_three_strategies_match_cashflows_and_execute_after_signal(self):
        report=self.replay()
        self.assertIn("未經樣本外驗證",report["notice"])
        self.assertEqual(len(report["results"]),3)
        self.assertEqual(report["sources"][0]["warmup"],4)
        for r in report["results"]:
            self.assertEqual([d["deposit"] for d in r["equity"]],
                             [d["deposit"] for d in report["benchmark"]["equity"]])
            self.assertLessEqual(r["maxDrawdown"],0)
            self.assertTrue(r["fills"])
            for f in r["fills"]:
                order=r["orders"][f["order"]-1]
                self.assertLess(order["signal"],f["date"])
                self.assertEqual(sessions.next_session(order["signal"],"TW"),f["date"])
        self.assertEqual(len(report["results"][0]["fills"]),1)
        self.assertGreater(len(report["results"][1]["fills"]),1)
        self.assertIn("sell",[f["side"] for f in report["results"][2]["fills"]])
        self.assertIn("reason",report["reference"])

    def test_saved_version_survives_snapshot_change_and_tampering_fails(self):
        report=self.replay()
        run=report["run"]
        self.api.dispatch(dict(op="save",run=run,title="測試"))
        self.assertEqual(bt.saved(self.root,"list",{})[0]["title"],"測試")
        self.doc.unlink()
        other=self.replay(report["config"])
        self.assertNotEqual(other["run"],run)
        self.assertEqual(other["checksum"],report["checksum"])
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            self.assertFalse(con.execute("PRAGMA foreign_key_check").fetchall())
            con.execute("UPDATE objects SET content_zlib=? WHERE id=?",(b"bad",report["checksum"]))
            con.commit()
        with self.assertRaisesRegex(ValueError,"校驗"):
            bt.saved(self.root,"open",dict(run=run))

    def test_future_prices_do_not_affect_earlier_signals(self):
        old=self.replay()["results"][2]
        self.rows[-1].update(open=40,close=40,high=41,low=39)
        self.fixture(self.key,self.rows)
        now=self.replay()["results"][2]
        self.assertEqual(old["equity"][:-1],now["equity"][:-1])
        self.assertEqual([s for s in old["signals"] if s["signal"]<self.cfg["end"]],
                         [s for s in now["signals"] if s["signal"]<self.cfg["end"]])

    def test_dividend_cannot_finance_dca_at_a_higher_open(self):
        for r in self.rows:
            r.update(open=110,close=100,low=100,high=110)
        stamp=self.rows[9]["date"]
        self.fixture(self.key,self.rows,[dict(kind="dividends",date=stamp,payment_date=stamp,value=50)])
        cfg=dict(self.cfg,allocation=100,fee=0,tax=0,slip=0,minimum=0,strategies=["dca"])
        summary=self.replay(cfg)["results"][0]["summary"]
        self.assertGreater(float(summary["dividends"]),0)
        self.assertLessEqual(float(summary["basis"]),float(summary["principal"]))

    def test_benchmark_rejects_missing_dates_and_stale_checks(self):
        cfg=dict(self.cfg,benchmark="0050",baseStamp=self.stamp)
        self.fixture("TW-0050",self.rows)
        cfg["checked"]=self.api.dispatch(dict(op="check",config=cfg))["checked"]
        report=self.replay(cfg)
        self.assertEqual(report["benchmark"]["asset"]["symbol"],"0050")
        self.rows[-1]["volume"]=88888
        self.fixture("TW-0050",self.rows)
        with self.assertRaisesRegex(ValueError,"預覽"):
            self.replay(cfg)
        self.fixture("TW-0050",self.rows[:-1])
        with self.assertRaisesRegex(ValueError,"起訖日"):
            self.replay(cfg)

    def test_short_history_and_a_missing_cashflow(self):
        self.fixture(self.key,self.rows[:25])
        result=bt.describe(self.root,self.cfg)
        self.assertEqual(result["start"],self.rows[19]["date"])
        cfg=dict(self.cfg,initial=0,strategies=["dca"],benchmark="dca",
                 start=self.rows[1]["date"],end=self.rows[2]["date"])
        with self.assertRaisesRegex(ValueError,"入金日"):
            bt.plans(self.root,cfg)

    def test_missing_actions_need_explicit_assumption(self):
        obj=json.loads(self.doc.read_text())
        del obj["research"]["data"]["sources"][0]["actions"]
        self.doc.write_text(json.dumps(obj))
        with self.assertRaisesRegex(ValueError,"公司行動"):
            bt.plans(self.root,self.cfg)
        _,specs=bt.plans(self.root,dict(self.cfg,assume_no_actions=True))
        self.assertTrue(specs[0]["note"]["warnings"])

    def test_market_reference_requires_complete_total_returns(self):
        obj=bt.packet(self.root,self.cfg)
        levels={r["date"]:100+i for i,r in enumerate(self.rows)}
        obj["data"]["inputs"]=dict(return_levels={"TWII-TR":levels},return_currency="TWD",
                                  url="https://example.org/tr",date=self.cfg["end"])
        self.assertEqual(bt.reference(obj,self.rows)["values"][0],0)
        del levels[self.rows[1]["date"]]
        self.assertIn("reason",bt.reference(obj,self.rows))

    def preflight(self, **changes):
        return self.api.dispatch(dict(op="preflight", config=dict(self.cfg, **changes)))

    def test_six_warmup_sessions_preserve_original_or_use_one_common_start(self):
        cfg = dict(self.cfg, slow=20)
        result = self.api.dispatch(dict(op="preflight", config=cfg))
        self.assertEqual(result["ready"], ["hold", "dca"])
        ma = result["rows"][2]
        self.assertEqual((ma["status"], ma["required"], ma["available"], ma["short"]),
                         ("需補件", 19, 6, 13))
        self.assertEqual(ma["earliest"], self.rows[19]["date"])
        self.assertEqual(result["commonStart"], ma["earliest"])
        self.assertEqual(cfg["start"], self.rows[6]["date"])
        self.assertFalse(catalog.path(self.root).exists())
        for start, names in [(cfg["start"], result["ready"]), (result["commonStart"], cfg["strategies"])]:
            report = self.replay(dict(cfg, start=start, strategies=names, checked=result["checked"]))
            self.assertEqual(report["config"]["strategies"], names)
            self.assertEqual(len(report["results"]), len(names))
            for item in report["results"] + [report["benchmark"]]:
                self.assertEqual(item["equity"][0]["date"], start)
                self.assertEqual(item["equity"][-1]["date"], cfg["end"])

    def test_preflight_no_false_common_start_or_silent_signal_exclusion(self):
        result = self.preflight(slow=20, end=self.rows[19]["date"])
        self.assertIsNone(result["commonStart"])
        result = self.preflight(slow=20, strategies=["hold","ma","growth","qualityTrend"])
        self.assertEqual(result["ready"], ["hold"])
        self.assertIsNone(result["commonStart"])
        self.assertIn("淨利", result["rows"][2]["reason"])
        self.assertEqual(result["rows"][3]["required"], 19)
        self.assertIn("facts", result["rows"][2]["kinds"])
        self.assertEqual(self.preflight(monthly=0)["ready"], ["hold","ma"])

    def test_preflight_etf_excludes_company_metrics(self):
        self.fixture("TW-0050", self.rows)
        result = self.preflight(key="TW-0050", strategies=["hold","growth","value","qualityTrend"])
        self.assertEqual(result["ready"], ["hold"])
        for item in result["rows"][1:]:
            self.assertEqual(item["status"], "不適用")
            self.assertFalse(item["kinds"])
        self.assertNotIn("淨利", str(result))

    def test_preflight_guards_inputs_and_benchmark(self):
        with self.assertRaisesRegex(ValueError, "資料已更新"):
            self.preflight(fingerprint="obsolete")
        with self.assertRaisesRegex(ValueError, "策略"):
            self.preflight(strategies=["hold","hold"])
        self.fixture("TW-0050", self.rows)
        result = self.preflight(benchmark="0050", baseStamp=self.stamp, slow=20)
        self.assertEqual(len(result["checked"]), 2)
        self.assertEqual(result["ready"], ["hold","dca"])
        with self.assertRaisesRegex(ValueError, "版本|變更|更新"):
            self.replay(dict(self.cfg, benchmark="0050", baseStamp=self.stamp, checked=result["checked"][:1]))

    def test_preflight_restart_after_gap_and_unusable_close(self):
        self.rows[12]["close"] = None
        self.fixture(self.key, self.rows[:4]+self.rows[5:])
        result = self.preflight()
        self.assertFalse(result["ready"])
        self.assertEqual(result["rows"][2]["available"], 1)
        self.assertEqual(result["rows"][0]["earliest"], self.rows[13]["date"])
        self.assertEqual(result["commonStart"], self.rows[17]["date"])
        self.assertIsNone(self.preflight(end=self.rows[12]["date"])["commonStart"])

    def test_preflight_snapshot_changes_require_a_new_check(self):
        result = self.preflight()
        self.rows[0]["volume"] += 1
        self.fixture(self.key, self.rows)
        with self.assertRaisesRegex(ValueError, "資料已更新"):
            self.preflight(checked=result["checked"])
        with self.assertRaisesRegex(ValueError, "資料已更新"):
            self.replay(dict(self.cfg, checked=result["checked"]))

    def test_preflight_mixed_strategies_explain_different_dependencies(self):
        result = self.preflight(strategies=["hold","rsi","macd","momentum","sectorMood","dca"],
                                rsiDays=7, signalDays=4, lookback=8, skip=2, monthly=0)
        self.assertEqual(result["ready"], ["hold"])
        self.assertEqual([r["required"] for r in result["rows"]], [0,7,7,10,0,0])
        self.assertEqual(set(result["rows"][4]["kinds"]), {"prices","actions","industry","news"})
        self.assertFalse(result["rows"][5]["kinds"])
        self.assertIn("入金", result["rows"][5]["reason"])

    def test_missing_warmup_does_not_block_price_only(self):
        cfg=dict(self.cfg,start=self.rows[0]["date"])
        with self.assertRaisesRegex(ValueError,"暖機"):
            self.replay(cfg)
        cfg["strategies"]=["hold"]
        self.assertEqual(len(self.replay(cfg)["results"]),1)

    def test_us_sessions_and_parameter_errors(self):
        rows=prices("US")
        self.fixture("US-AAPL",rows)
        cfg=dict(self.cfg,key="US-AAPL",start=rows[7]["date"],end=rows[-1]["date"])
        report=self.replay(cfg)
        self.assertEqual(report["results"][0]["asset"]["currency"],"USD")
        for patch_cfg in [dict(benchmark="0050"),dict(slow=2),dict(monthly=0),dict(fee=-1),
                          dict(strategies=["invalid"]),dict(verified_raw_splits="false")]:
            with self.assertRaises(ValueError):
                bt.plans(self.root,dict(cfg,**patch_cfg))

    def test_cancel_does_not_publish_partial_results(self):
        def stop(pct,label):
            if pct>15:
                raise bt.Cancelled()
        with self.assertRaises(bt.Cancelled):
            bt.execute(self.root,self.cfg,stop)
        self.assertFalse(self.api.dispatch(dict(op="list")))
        with patch.object(bt,"execute",side_effect=bt.Cancelled):
            self.api.worker(self.cfg)
        self.assertEqual(self.api.dispatch(dict(op="status"))["phase"],"cancelled")
