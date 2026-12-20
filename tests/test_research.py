import json
import tempfile
import unittest

from datetime import date
from pathlib import Path
from unittest.mock import patch

from tests.session_samples import dates
from quantpilot.research import ai, analysis, cli, funds, providers, render, report


def prices(n=900):
    days = dates(n, "2025-12-31")
    return [{"date": days[i], "close": 100 + i * .1,
             "adjusted": 100 + i * .1, "volume": 1000} for i in range(n)]


def fact(metric, value, period="2026-Q3", unit="千元"):
    return {"metric": metric, "value": value, "period": period, "unit": unit,
            "evidence": providers.evidence("財報", "https://www.twse.com.tw/data", "證交所",
                                           "2026-11-01", period, True)}


ASSET = {"symbol": "2330", "name": "台積電", "market": "TW", "currency": "TWD", "type": "股票"}


class AnalysisTests(unittest.TestCase):
    def test_technical_and_no_short_history(self):
        t = analysis.technical(prices(300))
        self.assertAlmostEqual(t["averages"]["5"], 129.7)
        self.assertEqual(t["rsi14"], 100)
        self.assertEqual(t["state"].split("，")[0], "多頭趨勢")
        self.assertIsNone(analysis.technical(prices(5))["averages"]["240"])
        self.assertEqual(t["max_drawdown_pct"], 0)

    def test_relative_uses_matching_dates(self):
        p = prices(80)
        b = [dict(r, adjusted=100) for r in p]
        t = analysis.technical(p, b)
        self.assertGreater(t["relative_return_pct"]["20"], 0)

    def test_financial_ratios_and_yoy(self):
        f = analysis.financials([fact("revenue_ytd", 120), fact("revenue_ytd", 100, "2025-Q3"),
                                 fact("net_income_ytd", 30), fact("parent_equity", 100),
                                 fact("assets", 200), fact("liabilities", 100)])
        self.assertAlmostEqual(f["comparisons"]["revenue_ytd_yoy"]["value"], 20)
        self.assertEqual(f["derived"]["liabilities_ratio"]["value"], 50)
        self.assertEqual(f["derived"]["roe_annualized"]["value"], 40)

    def test_missing_scores_are_not_filled(self):
        fin = analysis.financials([])
        mood = analysis.sentiment([], date(2026, 12, 17))
        scores = analysis.scores(fin, {}, mood)
        self.assertEqual(scores["coverage"], 0)
        self.assertIsNone(scores["total"])
        self.assertTrue(all(x["score"] is None for x in scores["items"].values()))

    def test_sentiment_windows_dedup_and_unknown(self):
        raw = [{"title": "營收成長", "url": "https://example.org/a", "published": "2026-12-16"},
               {"title": "營收成長", "url": "https://example.org/b", "published": "2026-12-16"},
               {"title": "無法判讀", "url": "https://example.org/c", "published": "2026-12-16"},
               {"title": "虧損", "url": "https://example.org/d", "published": "2026-10-01"}]
        events = analysis.prepare_events(raw)
        mood = analysis.sentiment(events, date(2026, 12, 17))
        self.assertEqual(mood["windows"]["7"]["count"], 1)
        self.assertIsNone(mood["windows"]["7"]["index"])
        self.assertIn("樣本不足", mood["windows"]["7"]["reliability"])
        self.assertEqual(mood["heat"]["7"]["count"], 2)

    def test_scenarios_and_validation(self):
        self.assertEqual(analysis.historical_scenarios(prices(30)), [])
        hist = analysis.historical_scenarios(prices(1800))
        self.assertTrue(any(g["months"] == 36 for g in hist))
        self.assertTrue(all(g["validation"]["origins"] for g in hist))
        stress = analysis.valuation_stress(100, 20)
        self.assertEqual(len(stress), 5)
        self.assertTrue(all(b["low_price"] <= b["high_price"] for g in stress for b in g["bands"]))
        self.assertEqual(analysis.valuation_stress(100, None), [])

    def test_ai_source_filter(self):
        result = {k: [] for k in ("sections", "events", "trends", "chain", "scores", "scenarios",
                                   "competitors", "risks", "calendar", "fund_details", "reviews")}
        result["sections"] = [{"section": 1, "claims": [
            {"text": "有來源", "urls": ["https://www.sec.gov/a"]},
            {"text": "無來源", "urls": ["https://fake.example/a"]}]}]
        cleaned = ai.validate(result, ["https://www.sec.gov/a"])
        self.assertEqual(len(cleaned["sections"][0]["claims"]), 1)
        self.assertFalse(ai.official_domain("https://sec.gov.evil.example/a"))


class WorkflowTests(unittest.TestCase):
    def test_l3_requires_independent_review_and_approval(self):
        state = {}
        research = {"thesis": "新論點", "sections": [{"section": 16, "claims": [{"text": "依據"}]}]}
        supplement = {"reviews": [{"title": "事件", "findings": "查證", "urls":
                                    ["https://data.sec.gov/a", "https://www.sec.gov/b"]}]}
        cli.pending_thesis(state, ASSET, research, supplement, ["事件"])
        self.assertFalse(state["pending"]["review_complete"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli.save_json(root / "TW-2330" / "state.json", state)
            with self.assertRaises(ValueError):
                cli.approve(root, "2330", state["pending"]["id"])
            supplement["reviews"][0]["urls"] = ["https://www.sec.gov/a", "https://www.twse.com.tw/b"]
            cli.pending_thesis(state, ASSET, research, supplement, ["事件"])
            self.assertTrue(state["pending"]["review_complete"])
            cli.save_json(root / "TW-2330" / "state.json", state)
            cli.approve(root, "2330", state["pending"]["id"])
            saved = cli.read_json(root / "TW-2330" / "state.json", {})
            self.assertEqual(saved["formal_thesis"], "新論點")
            self.assertNotIn("pending", saved)

    def test_open_l3_cannot_be_bypassed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli.save_json(root / "TW-2330" / "state.json",
                          {"open_l3": ["新事件"], "pending": {"id": "abc", "thesis": "論點",
                                                               "review_complete": True, "events": []}})
            with self.assertRaises(ValueError):
                cli.approve(root, "2330", "abc")

    def test_report_and_escape(self):
        asset = dict(ASSET, name="<script>alert(1)</script>")
        data = {"prices": prices(300), "facts": [fact("pe", 20, "2026-12-16", "倍")],
                "events": [], "sources": []}
        result = report.build(asset, data, None, ["來源限制"])
        self.assertEqual(len(result["sections"]), 16)
        self.assertEqual(len(result["charts"]), 13)
        html = render.dashboard(result)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "report"
            render.write_report(result, folder)
            self.assertTrue((folder / "dashboard.html").exists())
            self.assertEqual(len(json.loads((folder / "report.json").read_text(encoding="utf-8"))["sections"]), 16)

    def test_update_compares_snapshot(self):
        a = {"price": 100, "facts": {}, "trends": {"需求": "中性"}, "scenarios": {}, "event_titles": []}
        b = dict(a, price=110, trends={"需求": "正向"}, event_titles=["公告"])
        changes = report.summarize_changes(a, b)
        self.assertTrue(any("需求" in s for s in changes))
        self.assertTrue(any("公告" in s for s in changes))

    def test_cli_mocked_research(self):
        data = {"prices": prices(300), "facts": [], "events": [], "sources": []}
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, "resolve", return_value=ASSET), \
                patch.object(cli, "collect", return_value=data):
            root = Path(tmp)
            cli.run("2330", root, no_ai=True)
            cli.run("2330", root, no_ai=True)
            state = cli.read_json(root / "TW-2330" / "state.json", {})
            self.assertEqual(len(state["history"]), 2)
            self.assertEqual(cli.read_json(root / "last.json", {})["key"], "TW-2330")


class ProviderTests(unittest.TestCase):
    def test_roc_and_number(self):
        self.assertEqual(providers.roc_date("1151216"), "2026-12-16")
        self.assertIsNone(providers.roc_date("1151399"))
        self.assertEqual(providers.number("1,200.5%"), 1200.5)
        self.assertIsNone(providers.number("NaN"))

    def test_fund_concentration(self):
        rows = [{"symbol": "A", "weight": 60, "sector": "科技"},
                {"symbol": "B", "weight": 20, "sector": "科技"}]
        result = funds.concentration(rows)
        self.assertEqual(result["sectors"]["科技"], 80)
        self.assertEqual(result["disclosed_weight"], 80)

    def test_tw_financial_fields(self):
        class Fake:
            def attempt(self, label, fn, default=None):
                return fn()
            def json(self, url):
                if "06_L_ci" in url:
                    return [{"公司代號": "2330", "年度": "115", "季別": "3",
                             "營業收入": "100", "淨利（損益）歸屬於母公司業主": "20"}]
                if "07_L_ci" in url:
                    return [{"公司代號": "2330", "年度": "115", "季別": "3",
                             "資產總計": "200", "負債總計": "100", "權益總計": "100"}]
                return []
        facts = providers.tw_fundamentals(ASSET, Fake())
        self.assertEqual({r["metric"]: r["value"] for r in facts}["assets"], 200)
        self.assertEqual({r["metric"]: r["value"] for r in facts}["net_income_ytd"], 20)

    def test_finmind_cash_flow_basis(self):
        class Fake:
            def attempt(self, label, fn, default=None):
                return fn()
            def json(self, url, **kwargs):
                rows = []
                if "CashFlowsStatement" in url:
                    rows = [{"stock_id": "2330", "date": "2026-09-30", "type": k, "value": v}
                            for k, v in (("CashFlowsFromOperatingActivities", 100),
                                         ("PropertyAndPlantAndEquipment", -40))]
                return {"status": 200, "data": rows}
        facts = providers.tw_history_financials(ASSET, Fake())
        self.assertEqual(facts[0]["start"], "2026-01-01")
        self.assertFalse(facts[0]["evidence"]["official"])
        self.assertEqual(analysis.financials(facts)["derived"]["free_cash_flow"]["value"], 60)


if __name__ == "__main__":
    unittest.main()
