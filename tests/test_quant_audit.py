"""V2 Phase 5 · deterministic, synthetic, offline acceptance cases."""
from datetime import timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quantpilot import backtest, compare, news_data
from quantpilot.adapters import legacy
from quantpilot.domain.reconcile import PROFILE
from quantpilot.quant import catalog, execution
from quantpilot.research import lab, lab_validation, registry, universe
from tests import test_data_workspace_execution as ledger, test_empirical_evidence as evidence
from tests.test_formal_comparison import forecasts as paired
from tests import test_forecast_tracking as forecasts, test_web_backtest as web


class Profiles(unittest.TestCase):
    def test_cli_parity(self):
        folder = lab.PROJECT / "examples"
        with TemporaryDirectory() as path:
            out = Path(path)
            for mod, flags, result in (
                    (compare, ["--news",folder/"news_demo.csv","--periods",folder/"periods_demo.csv",
                               "--output",out/"periods.json"], out/"periods.json"),
                    (backtest, ["--prices",folder/"ohlc_demo.csv","--signals",folder/"signals_demo.csv",
                                "--output-dir",out], out/"report.json")):
                with patch.object(sys,"argv",["legacy",*map(str, flags)]):
                    mod.main()
                self.assertTrue(result.exists())
            docs = lab.analyse(out, dict(task="profiles", news="ignored"))["profiles"]
            self.assertEqual([d["executionProfile"] for d in docs], [legacy.PERIODS,legacy.NEXT])
            for doc, name in zip(docs, ("periods.json","report.json")):
                self.assertEqual(doc["schemaVersion"],1)
                self.assertEqual(doc["result"],json.loads((out/name).read_text(encoding="utf8")))
            with self.assertRaisesRegex(ValueError,"截止"):
                legacy.run(legacy.PERIODS,dict(news=folder/"news_demo.csv",periods=folder/"periods_demo.csv"),
                           "2026-01-05T00:00:00Z")

    def test_strict_news_and_signal_boundary(self):
        folder = lab.PROJECT/"examples"
        bars = backtest.load_bars(folder/"ohlc_demo.csv")
        close = bars.close_at.iloc[1]
        data = [dict(_time=close+timedelta(seconds=i),score=i) for i in (-1,0,1)]
        aligned,_ = backtest.align_signals(bars,data)
        self.assertEqual(list(aligned.NewsCount.iloc[1:3]),[1,2])
        periods = compare.load_periods(folder/"periods_demo.csv")
        with TemporaryDirectory() as name:
            path = Path(name)/"timing.csv"
            path.write_text("text,available_at\n"+"".join(
                f"profit growth {i},{(periods[0]['_entry']+timedelta(seconds=i)).isoformat()}\n"
                for i in (-1,0,1)),encoding="utf8")
            doc = legacy.run(legacy.PERIODS,dict(news=path, periods=folder/"periods_demo.csv"),
                             "2026-02-01T00:00:00Z")
            self.assertEqual([r["news_count"] for r in doc["result"]["decisions"][:2]],[1,2])

    def test_ledger_links_and_costs(self):
        args = dict(asset=ledger.ASSET, bars=ledger.bars(), orders=[ledger.BUY,ledger.SELL],
                    actions=[ledger.DIV,ledger.SPLIT])
        params = dict(ledger.CONFIG, rules=[dict(ledger.RULE, settlement=2)])
        a = legacy.run(PROFILE,args,"2026-12-20T00:00:00Z",params)
        self.assertEqual(a,legacy.run(PROFILE,args,"2026-12-20T00:00:00Z",params))
        doc = a["result"]
        self.assertEqual(doc,execution.simulate(**args,settings=params,audited=True))
        audit = doc["reconciliation"]
        self.assertEqual([audit[k] for k in ("purchases","sales","fee","tax","slippage")],["800","880","2","2","0"])
        self.assertEqual([r["paid"] for r in audit["links"]],[ledger.DATES[3],None])
        self.assertAlmostEqual(float(audit["turnoverPct"]),168000/float(audit["averageEquity"]),delta=1e-9)
        for link in audit["links"]:
            self.assertEqual(doc["cashflows"][link["flow"]]["amount"],doc["fills"][link["fill"]]["net"])

    def test_news_groups_fit_and_abstentions(self):
        raw = [dict(text=t, available_at=f"2025-02-{i:02d}T12:00:00Z",label=label)
               for i,(t,label) in enumerate([("excellent gains","positive"),("severe losses","negative"),
                                             ("meeting today","neutral"),("good result","positive"),
                                             ("excellent gains!","positive"),("unseenword","neutral"),
                                             ("股票上漲","positive")],1)]
        rows,_ = news_data.preprocess(raw)
        result = lab_validation.evaluate(rows,dict(lexicon=[]))
        frozen = result["frozen"]
        self.assertEqual(frozen["grouped"],1)
        self.assertNotIn("unseenword",frozen["vocabulary"])
        self.assertEqual(result["test"],2)
        self.assertEqual({m["language"] for m in result["metrics"]},{"中文","英文"})
        self.assertTrue(all(m["coverage"]==0 and m["scores"] is None for m in result["metrics"]))
        self.assertNotIn("vocabulary",lab_validation.evaluate(rows[:2],{})["frozen"])
        self.assertEqual(catalog.digest(frozen),result["digest"])

    def test_late_announcement_and_missing_delisting(self):
        data = evidence.fixture()
        period = data["periods"][0]
        period["members"][0].update(publishedAt="2023-12-23",availableAt="2024-01-02")
        period["outcomes"][1].update(announcedAt="2024-05-01",pct=None)
        doc = universe.assess(data,"TW")
        self.assertFalse(doc["independentEligible"])
        self.assertEqual(len(doc["periods"][0]["gaps"]),3)
        self.assertIsNone(doc["averages"])


class Family(unittest.TestCase):
    setUp = web.WebTests.setUp
    replay = web.WebTests.replay
    fixture = web.WebTests.fixture

    def test_groups_attempts_and_replay(self):
        a = self.replay()
        with self.assertRaises(ValueError):
            self.replay(dict(self.cfg,slow=1))
        b = self.replay(dict(self.cfg,benchmark="dca"))
        c = self.replay()
        self.assertEqual(a["checksum"],c["checksum"])
        self.assertEqual(a["results"],c["results"])
        self.assertEqual([r["status"] for r in c["family"]["attempts"]],["success","failed","success","success"])
        self.assertEqual(a["family"]["id"],b["family"]["id"])
        runs = [d["run"] for d in (a,b,c)]
        with self.assertRaises(ValueError):
            self.api.dispatch(dict(op="compare",runs=runs))
        docs = self.api.dispatch(dict(op="groups",runs=runs))
        self.assertEqual([len(r["versions"]) for r in docs],[2,1])
        self.assertNotEqual(docs[0]["basis"],docs[1]["basis"])


class Review(unittest.TestCase):
    setUp = forecasts.ForwardTests.setUp
    call = forecasts.ForwardTests.call
    snapshot = forecasts.ForwardTests.snapshot
    issue = forecasts.ForwardTests.issue

    def test_fail_closed_expired_and_stale_review(self):
        self.snapshot(140)
        preview = self.call("preview")
        saved = self.call("archive",fingerprint=preview["view"]["fingerprint"])
        request = dict(run=saved["run"],model=preview["competition"]["rows"][0]["model"],reason="驗收")
        initial = self.call("govern",action="candidate",**request)["registry"][0]
        self.assertTrue(initial["accepted"],initial)
        self.assertEqual(initial["modelRelease"],catalog.digest(initial["specification"]))
        with self.assertRaisesRegex(ValueError,"變更"):
            self.call("govern",action="approve",**request)
        self.now += timedelta(days=6)
        result = self.call("govern",action="approve",previous=initial["id"],**request)
        last = result["registry"][-1]
        self.assertFalse(last["accepted"])
        self.assertEqual(last["state"],"候選")
        self.assertIn("開盤","".join(last["problems"]))
        self.assertIn("正式配對","".join(last["problems"]))
        self.assertEqual(result["view"]["models"],saved["view"]["models"])
        self.assertFalse(result["entries"])
        self.assertEqual(self.call("govern",action="rollback",previous=last["id"],**request)["registry"][-1]["state"],"退回基準")

    def test_formal_windows_coverage_and_alert_only(self):
        entries = paired(30)
        for e in entries:
            f = e["original"]
            f.update(modelRelease=f["model"],created=self.now.isoformat())
        def compare():
            return registry.forward(entries,self.now-timedelta(days=1),"linear","上行",2)
        with patch.object(registry.tracking, "review") as review:
            registry.alerts(None,"run",{e["original"]["id"]:e for e in entries},self.now.isoformat())
            review.assert_called_once()
            self.assertIn("待複核",review.call_args.args[3])
        for e in entries[1:30:3]:
            e["history"][0]["error"] = 0
        self.assertIn("三窗","".join(compare()[1]))
        for e in entries[1::3]:
            e["history"][0]["error"] = 0
        self.assertEqual(compare()[1],[])
        entries[1]["history"][0]["dataVersion"] = "other"
        self.assertIn("配對不足","".join(compare()[1]))
        entries[1]["history"][0]["dataVersion"] = "settled0"
        entries[1]["original"]["modelRelease"] = "newer"
        self.assertIn("配對不足","".join(compare()[1]))

    def test_issued_correction_chain(self):
        issue = self.issue()["entries"][0]["original"]
        self.snapshot(125)
        first = self.call("settle")["entries"][0]["history"][0]
        self.rows[124]["adjusted"] *= 1.06
        self.snapshot(126)
        entry = self.call("correct",id=issue["id"],previous=first["id"],reason="修訂")["entries"][0]
        self.assertEqual(entry["history"][0],first)
        self.assertEqual([h["releaseRef"] for h in entry["history"]],[issue["modelRelease"]]*2)
        self.assertEqual(entry["history"][1]["previous"],first["id"])
        self.assertNotEqual(first["dataVersion"],entry["history"][1]["dataVersion"])
