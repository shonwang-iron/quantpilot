"""All prices, signals and transaction costs below are synthetic."""
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.quant.catalog import frozen
from quantpilot.quant.execution import simulate, replay
from quantpilot.research import completion, refresh

ASSET = dict(market="TW", currency="TWD", type="股票", symbol="2330")
DATES = ["2026-12-"+str(i) for i in (11, 14, 15, 16, 17, 18)]
RULE = dict(market="TW", product="股票", effective="2026-01-01", buy_bps=0, sell_bps=0,
            buy_minimum=1, sell_minimum=1, buy_tax_bps=0, sell_tax_bps=23,
            lot=1, settlement=0, rounding="half_up", participation_pct=100, slippage_bps=0)
CONFIG = dict(initial=1000, research_only=True, price_basis="raw", decimals=0, rules=[RULE])
BUY = dict(signal=DATES[0], side="buy", qty=8, reason="測試買進")
SELL = dict(signal=DATES[3], side="sell", qty=16, reason="測試賣出")
DIV = dict(ex_date=DATES[2], kind="dividends", amount=2, payment_date=DATES[2])
SPLIT = dict(ex_date=DATES[3], kind="splits", ratio="2:1")


def bars():
    return [dict(date=d, open=p, close=p, volume=100, adjusted=8888) for d, p in
            zip(DATES, (100, 100, 98, 49, 55, 60))]


class LedgerTests(unittest.TestCase):
    def test_roadmap_reconciliation_and_determinism(self):
        args = (ASSET, bars(), [BUY, SELL], [DIV, SPLIT, DIV], CONFIG)
        result = simulate(*args)
        self.assertEqual(result, simulate(*args))
        self.assertEqual([row["available"] for row in result["equity"]], ["1000","199","215","215","1092","1092"])
        self.assertEqual([row["shares"] for row in result["equity"]], [0,8,8,16,0,0])
        self.assertEqual(result["summary"]["costs"], "4")
        self.assertAlmostEqual(float(result["summary"]["returnPct"]), 9.2)
        self.assertEqual(result["fills"][0]["time"]["utc"], "2026-12-14T01:00:00+00:00")
        self.assertEqual(result["fills"][-1]["realized"], "76")
        self.assertEqual(result["fills"][-1]["holdingDays"], 3)

    def test_monthly_rollover_changes_principal_only(self):
        rows = [dict(date=d, open=1, close=1, volume=1) for d in
                ["2026-10-30","2026-11-02","2026-11-03"]]
        result = simulate(ASSET, rows, [], [], dict(CONFIG, monthly=500, day=31))
        self.assertEqual(result["summary"]["principal"], "1500")
        self.assertEqual(result["summary"]["equity"], "1500")
        self.assertEqual(Decimal(result["summary"]["returnPct"]), 0)
        self.assertEqual(result["cashflows"][1]["scheduled"], "2026-10-31")
        self.assertEqual(result["cashflows"][1]["paid"], "2026-11-02")

    def test_cash_is_reserved_and_unpaid_income_is_not_spendable(self):
        cfg = dict(CONFIG, rules=[dict(RULE, settlement=2)])
        r = simulate(ASSET, bars(), [BUY, dict(BUY, qty=5), dict(SELL, qty=9)], [dict(DIV,payment_date=None)], cfg)
        self.assertEqual([f["qty"] for f in r["fills"]], [8,1,9])
        self.assertEqual(r["equity"][1]["settled"], "1000")
        self.assertEqual(r["equity"][1]["available"], "98")
        self.assertEqual(r["equity"][2]["receivable"], "18")
        self.assertEqual(r["summary"]["available"], "98")
        self.assertEqual(r["orders"][1]["status"], "部分成交")

    def test_dividend_right_precedes_trade_and_payment_is_delayed(self):
        results = simulate(ASSET, bars(), [BUY, dict(SELL, signal=DATES[1], qty=8)],
                           [dict(DIV,payment_date=DATES[4])], CONFIG)
        self.assertEqual(results["equity"][2]["receivable"], "16")
        self.assertEqual(results["equity"][4]["receivable"], "0")
        self.assertEqual(results["equity"][4]["equity"], results["equity"][2]["equity"])
        ex = simulate(ASSET, bars(), [dict(BUY,signal=DATES[1])], [DIV], CONFIG)
        self.assertEqual(ex["summary"]["dividends"], "0")

    def test_prior_volume_shared_and_future_volume_cannot_change_fills(self):
        rows = bars()
        rows[0]["volume"] = 10
        cfg = dict(CONFIG,rules=[dict(RULE,participation_pct=50)])
        first = simulate(ASSET,rows,[BUY,BUY],[],cfg)
        rows[1]["volume"] = 0
        second = simulate(ASSET,rows,[BUY,BUY],[],cfg)
        self.assertEqual(first["fills"],second["fills"])
        self.assertEqual(first["fills"][0]["qty"],5)
        self.assertEqual(first["orders"][1]["status"],"拒單")

    def test_halts_limits_missing_volume_and_expiration(self):
        rows = bars()
        rows[1].update(halted=True, open=None, close=None)
        rows[2].update(limit_up=True, volume=None)
        orders = [dict(BUY, ttl=4), dict(SELL,signal=DATES[-1])]
        r = simulate(ASSET,rows,orders,[],CONFIG)
        self.assertEqual([x["status"] for x in r["orders"]],["延後","延後","延後","成交","到期"])
        self.assertEqual(r["orders"][2]["constraint"],"缺前期成交量")
        self.assertEqual(r["fills"][0]["date"], DATES[4])

    def test_no_credit_short_or_invalid_lot(self):
        r = simulate(ASSET,bars(),[BUY,dict(BUY,side="sell")],[],dict(CONFIG,initial=50))
        self.assertFalse(r["fills"])
        self.assertEqual([x["constraint"] for x in r["orders"]],["可用現金不足","持股不足"])
        self.assertFalse(simulate(ASSET,bars(),[BUY],[],dict(CONFIG,rules=[dict(RULE,lot=1000)]))["fills"])

    def test_slippage_only_once_zero_fees_and_dated_rules(self):
        no_fee = dict(RULE,buy_minimum=0,sell_minimum=0,sell_tax_bps=0)
        cfg = dict(CONFIG,rules=[no_fee,dict(no_fee,effective=DATES[1],slippage_bps=100)])
        r = simulate(ASSET,bars(),[BUY],[],cfg)
        self.assertEqual(r["summary"]["available"],"192")
        self.assertEqual(r["summary"]["costs"],"8")
        self.assertEqual(r["summary"]["shares"],8)
        self.assertEqual(simulate(ASSET,bars(),[BUY],[],dict(cfg,liquidate=True))["summary"]["shares"],0)
        zero = simulate(ASSET,bars(),[BUY],[],dict(CONFIG,rules=[no_fee]))
        self.assertEqual(zero["summary"]["costs"],"0")

    def test_us_fee_rounding_and_unsettled_sale_cannot_be_spent(self):
        asset = dict(ASSET, market="US", currency="USD", symbol="AAPL")
        rule = dict(RULE, market="US", settlement=1, buy_minimum=0, sell_minimum=0,
                    buy_bps=1, sell_tax_bps=0)
        config = dict(CONFIG, rules=[rule], initial=801, decimals=2)
        orders = [BUY, dict(SELL, signal=DATES[1], qty=8), dict(BUY, signal=DATES[1])]
        result = simulate(asset,bars(),orders,[],config)
        self.assertEqual(result["fills"][0]["fee"], "0.08")
        self.assertEqual(result["fills"][0]["time"]["utc"], "2026-12-14T14:30:00+00:00")
        self.assertEqual(result["orders"][2]["status"], "拒單")
        self.assertEqual(result["equity"][2]["receivable"], "784.00")
        self.assertEqual(result["equity"][3]["available"], "784.92")

    def test_invalid_data_and_unsupported_corporate_actions(self):
        for rows, actions, cfg in [(bars()[0:1]+bars()[2:],[],CONFIG),
                                   (bars(),[DIV,dict(DIV,amount=5)],CONFIG),
                                   (bars(),[dict(SPLIT,ratio="1:3")],CONFIG),
                                   (bars(),[],dict(CONFIG,price_basis="adjusted")),
                                   (bars(),[],dict(CONFIG,rules=[]))]:
            with self.assertRaises(ValueError):
                simulate(ASSET,rows,[BUY],actions,cfg)


class CompletionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.stamp = "20261219T100000000000Z"
        self.setup_asset(ASSET)

    def setup_asset(self,asset):
        self.key = "TW-"+asset["symbol"]
        self.folder = self.root/self.key
        folder = self.folder/self.stamp
        folder.mkdir(parents=True)
        data = dict(prices=bars(),sources=[dict(kind="價格",title="日線",series="history",actions=[])],
                    fund=dict(index="測試指數"))
        self.report = folder/"report.json"
        self.report.write_text(json.dumps(dict(asset=asset,date=DATES[-1],research=dict(data=data))))
        self.info = self.call("inspect")

    def call(self,op,**kw):
        return completion.exchange(self.root,dict(key=self.key,stamp=self.stamp,op=op,**kw))

    def industry(self):
        doc = self.info["template"]
        doc["sector"]="測試"
        for i,row in enumerate(doc["series"]):
            row.update(source="測試",date=row["period"],url="https://example.org/a",value=i)
        return dict(content=json.dumps(doc),version=self.info["version"])

    def test_gaps_preview_and_stale_import(self):
        self.assertTrue(self.info["rows"][0]["ready"])
        self.assertFalse(self.info["rows"][2]["ready"])
        before=self.report.read_bytes()
        args=self.industry()
        p=self.call("preview",**args)
        self.assertTrue(p["after"][2]["ready"])
        path=self.folder/"industry.json"
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            self.call("save",**args,approval="bad")
        self.call("save",**args,approval=p["approval"])
        self.assertTrue(path.exists())
        with self.assertRaises(ValueError):
            self.call("save",**args,approval=p["approval"])
        self.assertEqual(self.report.read_bytes(),before)

    def test_legacy_snapshot_and_invalid_local_file(self):
        path = self.folder/"industry.json"
        path.write_text("invalid")
        info = self.call("inspect")
        self.assertTrue(info["warning"])
        self.assertTrue(info["rows"][0]["ready"])
        self.report.write_text("{}")
        with self.assertRaisesRegex(ValueError,"舊快照"):
            self.call("inspect")

    def test_industry_history_sources_and_units(self):
        args = self.industry()
        doc = json.loads(args["content"])
        row = dict(metric="產能利用率", name="範例", value=80, unit="%", period="2026-09-30", note="合成",
                   date="2026-10-15", source="測試", url="https://example.org/x")
        doc.update(indicators=[row,dict(row,metric="產業營收",unit="百萬元")])
        p = self.call("preview", content=json.dumps(doc), version=self.info["version"])
        self.assertIn("indicators",p["changes"])
        row["value"] = 101
        with self.assertRaises(ValueError):
            self.call("preview", content=json.dumps(doc), version=self.info["version"])

    def test_etf_templates_and_return_comparison(self):
        for symbol in ("0050","0056"):
            self.setup_asset(dict(ASSET,symbol=symbol,type="ETF"))
            doc=self.info["template"]
            self.assertEqual(len(doc["tracking"]),61)
            self.assertIsNone(doc["expense_pct"])
            doc.update(expense_pct=.3, expense_effective=DATES[0],url="https://example.org/f",
                       benchmark_url="https://example.org/b")
            for i,row in enumerate(doc["tracking"]):
                row.update(nav=10+i,index=20+i)
            p=self.call("preview",content=json.dumps(doc),version=self.info["version"])
            self.assertTrue(p["after"][-1]["ready"])
            self.assertFalse(p["after"][-2]["ready"])
            doc["benchmark_currency"]="USD"
            with self.assertRaises(ValueError):
                self.call("preview",content=json.dumps(doc),version=self.info["version"])

    def test_freeze_replay_after_source_change_and_failed_run(self):
        version=self.call("freeze",version=self.info["version"])["frozen"]
        self.assertEqual(version,self.call("freeze",version=self.info["version"])["frozen"])
        self.assertEqual(len(frozen.versions(self.root,self.key)),1)
        cfg=dict(key=self.key,start=DATES[0],end=DATES[-1],orders=[BUY],settings=CONFIG)
        first=replay.run(self.root,version,cfg)
        self.report.write_text("{}")
        second=replay.run(self.root,version,cfg)
        self.assertNotEqual(first["run"],second["run"])
        self.assertEqual(first["checksum"],second["checksum"])
        with self.assertRaises(ValueError):
            replay.run(self.root,version,dict(cfg,key="TW-0050"))
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM ledgers").fetchone()[0],2)
            self.assertEqual(con.execute("SELECT count(*) FROM runs WHERE status='failed'").fetchone()[0],1)
            self.assertFalse(con.execute("PRAGMA foreign_key_check").fetchall())

    def test_integrity_check_and_generated_configuration(self):
        version = self.call("freeze",version=self.info["version"])["frozen"]
        result = replay.run(self.root,version,self.info["example"])
        self.assertEqual(result["result"]["summary"]["shares"], 1)
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            con.execute("UPDATE objects SET content_zlib=? WHERE id=?", (b"corrupt",version))
            con.commit()
        with self.assertRaisesRegex(ValueError,"校驗失敗"):
            replay.run(self.root,version,self.info["example"])

    def test_retry_empty_history_preserves_previous(self):
        data=dict(prices=bars())
        with patch.object(refresh.p,"yahoo_prices",return_value=([],{})), self.assertRaises(ValueError):
            refresh.fetch(ASSET,data,None,"history")
        self.assertEqual(data["prices"],bars())
