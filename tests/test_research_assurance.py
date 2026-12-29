"""Phase 6 · synthetic local evidence only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quantpilot.application import health
from quantpilot.research import portfolio, risk_versions, workspace
from tests import test_research_quant as quant, test_research_risk as risk, test_v2_platform as v2


class PortfolioVersions(unittest.TestCase):
    def test_unknown_exposure_59_returns_constant_and_mixed_currency(self):
        rows = quant.prices(61, "US")
        a,b = quant.member("A",rows),quant.member("B",rows[:-1])
        b["asset"]["type"] = "ETF"
        result = portfolio.analyze([a,b],[60,40])
        self.assertEqual((result["n"],result["exposure"]["unknown"]),(59,40))
        self.assertNotIn("correlations",result)
        self.assertNotIn("tail",result)
        self.assertIn("60",result["reason"])
        b["rows"] = [dict(r,adjusted=100) for r in rows]
        result = portfolio.analyze([a,b],[60,40])
        self.assertIsNone(result["correlations"][0][1])
        self.assertAlmostEqual(sum(c["tail"] for c in result["tail"]["components"]),
                               result["risk"][-1]["distribution"]["cvar"])
        b["asset"]["currency"] = "TWD"
        with self.assertRaisesRegex(ValueError,"幣別"):
            portfolio.analyze([a,b])

    def test_frozen_version_survives_source_change_and_stale_preview_is_rejected(self):
        with TemporaryDirectory() as path:
            root = Path(path).resolve()
            folder = risk.write(root,"TW-2330")
            file = risk.write(root,"TW-0050",[("2330",60)])/"report.json"
            def exchange(op,**kw):
                return risk_versions.exchange(folder,dict(op=op,**kw))
            doc = workspace.portfolio_view(folder,["TW-0050"],[50,50])
            args = dict(weights=[50,50],peers=["TW-0050"],version=doc["version"])
            self.assertFalse(exchange("list")["items"])
            with self.assertRaises(ValueError):
                exchange("freeze",**args)
            saved = exchange("freeze",confirm=True,**args)
            file.write_text(json.dumps(risk.fixture("TW-0050",[("2330",30)])),encoding="utf8")
            with self.assertRaisesRegex(ValueError,"變更"):
                exchange("freeze",confirm=True,head=saved["id"],**args)
            reopened = exchange("open",id=saved["id"])["report"]
            self.assertEqual(reopened["exposure"]["unknown"],20)
            self.assertEqual(reopened["version"],doc["version"])
            self.assertEqual(exchange("list")["head"],saved["id"])


class Lab(unittest.TestCase):
    def test_five_terms_and_no_implied_probability(self):
        doc = risk.fixture("TW-2330",legacy=True)
        terms = workspace.quant_view(doc)["forecastLab"]
        self.assertEqual([t["months"] for t in terms],[1,3,6,12,36])
        self.assertFalse(terms[-1]["methods"])
        self.assertIn("估值情境缺少適用資料",terms[-1]["gaps"])
        self.assertTrue(terms[0]["methods"])
        for group in terms[0]["methods"]:
            self.assertFalse(group["calibrated"])
            self.assertIsNone(group["mae"])
            self.assertTrue(all(c["probability"] is None and c["low"] is not None for c in group["cases"]))

    def test_resampled_paths_are_not_test_samples(self):
        doc = risk.fixture("TW-2330",legacy=True)
        doc["research"]["data"]["prices"] = risk.series(800, "TW")
        terms = workspace.quant_view(doc)["forecastLab"]
        for t in terms:
            sim, = [g for g in t["methods"] if g["kind"]=="重抽樣"]
            self.assertEqual((sim["paths"],sim["test"],sim["calibrated"]),(10000,0,False))
            self.assertTrue(all(c["assumptions"] and c["probability"] is None for c in sim["cases"]))


class LocalHealth(unittest.TestCase):
    setUp = v2.LocalQueries.setUp
    tearDown = v2.LocalQueries.tearDown
    request = v2.LocalQueries.request
    post = v2.LocalQueries.post
    ask = v2.LocalQueries.ask

    def test_hits_misses_stale_rejection_error_and_clear(self):
        self.ask(v2.QUERY)
        self.ask(v2.QUERY)
        self.ask(dict(v2.QUERY,extra="secret-path"),400)
        self.ask(dict(v2.QUERY,asOf="2020-01-01T00:00:00Z"),409)
        with patch("quantpilot.api.market.snapshot", side_effect=OSError("secret-path")):
            self.ask(v2.QUERY,503)
        data = self.ask(None,route="/health")["data"]
        self.assertEqual(data["cache"]["hits"],1)
        self.assertEqual(data["cache"]["entries"],1)
        row, = data["latency"]
        self.assertEqual((row["n"],row["rejected"],row["errors"],row["stale"]),(5,1,1,1))
        self.assertLessEqual(row["p50"],row["p95"])
        for private in ("secret-path",v2.KEY,v2.STAMP,self.server.token):
            self.assertNotIn(private,json.dumps(data))
        self.ask(dict(op="clear"),400,"/health")
        reset = self.ask(dict(op="clear",confirm=True),route="/health")["data"]
        self.assertFalse(reset["latency"])
        self.assertEqual(reset["cache"]["entries"],0)
        self.assertTrue(self.file.is_file())

    def test_partial_source_and_task_pseudonym(self):
        result, = health.sources([dict(name="secret",freshness="已過期",lastSuccess="2025",attempts=3,
                                      successes=2,fetches=4,received=3)],[],[])
        self.assertEqual((result["missing"],result["stale"],result["rejected"],result["errors"]),(0,1,1,1))
        diag = health.Diagnostics()
        diag.record("/jobs",503,{},.015,"secret")
        jobs = [dict(id="secret",total=5,done=5,counts=dict(failed=1, conflict=2),error="secret")]
        view = diag.view(jobs)
        self.assertEqual(view["recent"][0]["task"],view["tasks"][0]["task"])
        self.assertNotIn("secret",json.dumps([view,result]))
        self.assertEqual(view["latency"][0]["p95"],15)
        alias = view["tasks"][0]["task"]
        self.assertEqual(diag.locate(alias,jobs),"secret")
        diag.clear()
        self.assertIsNone(diag.locate(alias,jobs))
