import json
import tempfile
import unittest

from datetime import date, timedelta
from pathlib import Path

from tests.session_samples import dates
from quantpilot.research import (analysis, digest, forecast, intelligence, manual,
                                 render, report, schema, scoring, workspace)


ASSET = dict(symbol="2330", name="測試股票", type="股票", market="TW", currency="TWD")
DAY = date(2025, 10, 20)
URL = "https://example.org/item/"


def event(n, **extra):
    item = dict(title=f"測試股票財務資料第 {n} 件", url=URL+str(n), source="測試",
                kind="官方重大公告", published=DAY.isoformat(), sentiment="正向", official=True)
    return dict(item, **extra)


def daily(n):
    return [dict(date=day, adjusted=100, close=100, volume=1000)
            for day in dates(n, DAY)]


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.rows = daily(70)
        self.flows = [dict(date=r["date"], net_shares={"三大法人買賣超股數": 100, "外資": 90},
                           evidence={"url": URL}) for r in self.rows[-5:]]
        self.sector = dict(series=[dict(period="2025-"+p, value=5, date="2025-10-01", url=URL)
                                   for p in ("03-31", "06-30", "09-30")])
        self.model = dict(profile="一般企業", scores={
            k: dict(score=v, rationale=k) for k, v in [("fundamental", 90), ("financial", 70), ("valuation", 60)]})
        self.mood = intelligence.sentiment(intelligence.prepare_events([event(i) for i in range(5)]), DAY)

    def evaluate(self, asset=ASSET):
        return scoring.stock(asset, self.model, analysis.technical(self.rows), self.mood, self.sector,
                             self.rows, self.flows, DAY.isoformat())

    def test_complete_evidence_and_thresholds(self):
        r = self.evaluate()
        self.assertEqual(list(r["weights"].values()), [25, 20, 15, 10, 10, 10, 10])
        self.assertEqual(r["coverage"], 100)
        self.assertEqual(r["total"], 73)
        self.assertEqual(r["items"]["flow"]["score"], 70)
        self.assertEqual(r["items"]["risk"]["score"], 100)
        self.assertTrue(all(x["inputs"] and x["rationale"] for x in r["items"].values()))
        self.assertEqual([scoring.label(n) for n in [100, 90, 89.99, 80, 70, 60, 50, 49.99, 0]],
                         ["高度正向", "高度正向", "正向", "正向", "偏正向", "中立", "偏負向", "負向", "負向"])

    def test_no_weight_redistribution_or_alignment_by_position(self):
        self.flows[-1] = self.flows[0]
        r = self.evaluate()
        self.assertEqual(r["missing"], ["flow"])
        self.assertEqual(r["coverage"], 90)
        self.assertIsNone(r["total"])
        self.sector["series"][-1]["date"] = "2025-10-21"
        self.mood["windows"]["30"]["count"] = 4
        self.assertEqual(self.evaluate()["missing"], ["industry", "flow", "sentiment"])

    def test_finance_and_no_us_flow_proxy(self):
        self.model["profile"] = "金融業"
        r = self.evaluate(dict(ASSET, market="US"))
        self.assertEqual(r["weights"]["valuation"], 25)
        self.assertEqual(r["items"]["fundamental"]["score"], 90)
        self.assertEqual(r["missing"], [])
        self.assertNotIn("flow", r["weights"])
        self.assertIsNotNone(r["total"])
        self.assertIn("PB", r["reason"])

    def test_market_and_horizon_presets(self):
        versions = set()
        for market in ("TW", "US"):
            asset = dict(ASSET, market=market)
            for horizon, technical in ((3, 15), (12, 10), (36, 5)):
                rating = scoring.stock(asset, self.model, analysis.technical(self.rows), self.mood, self.sector,
                                       self.rows, self.flows, DAY.isoformat(), horizon)
                self.assertEqual(rating["coverage"], 100)
                self.assertEqual(rating["weights"]["technical"], technical)
                self.assertEqual("flow" in rating["items"], market == "TW")
                versions.add(schema.score_version(asset, horizon))
        self.assertEqual(len(versions), 6)
        self.model["scores"].pop("valuation")
        missing = self.evaluate(dict(ASSET, market="US"))
        self.assertEqual(missing["coverage"], 80)
        self.assertEqual(missing["missing"], ["valuation"])
        self.assertIsNone(missing["total"])

    def test_same_version_only_and_change_reason(self):
        r = dict(self.evaluate(), version="stock-7-v2")
        prev = dict(scoring.summary(r), date="2025-10-19")
        old = dict(prev, score_version="stock-v1", score=10)
        self.flows[-1]["net_shares"]["三大法人買賣超股數"] = -100
        now = dict(self.evaluate(), version=r["version"])
        review = scoring.comparison(now, prev, [old, prev])
        self.assertEqual(len(review["history"]), 1)
        self.assertEqual(list(review["changes"]), ["flow"])
        self.assertIn("10.00%", review["changes"]["flow"]["prior"])
        cross = scoring.comparison(now, old, [old])
        self.assertFalse(cross["comparable"])
        self.assertFalse(cross["changes"])
        self.assertEqual(cross["previous"]["score"], 10)


class DecisionTests(unittest.TestCase):
    def test_calendar_filters_old_unknown_and_unsourced_dates(self):
        rows = [dict(date=d, name=d, urls=[URL]) for d in ("2025-10-25", "未知", "2025-10-21", "2025-10-19")]
        rows.append(dict(date="2026-01-01", name="無連結", urls=[]))
        self.assertEqual(digest.catalysts(dict(calendar=rows), DAY.isoformat()), [rows[2], rows[0]])

    def test_rolling_gaps_exclusions_and_provenance(self):
        raw = [event(i) for i in range(5)] + [event(0), event(6, published="2025-10-21"),
               event(7, kind="尚未證實的市場傳聞", official=False)]
        events = intelligence.prepare_events(raw)
        m = intelligence.sentiment(events, DAY)
        self.assertEqual(m["windows"]["7"]["count"], 5)
        self.assertEqual(m["timeline"][-1]["observed"], 6)
        self.assertEqual(m["timeline"][-1]["index"], 100)
        self.assertIsNone(m["timeline"][-2]["index"])
        self.assertEqual(len(m["timeline"]), 90)
        self.assertIsNone(intelligence.timeline(events, DAY+timedelta(days=8))[-1]["index"])
        self.assertEqual(digest.status(event(0)), "官方公告")
        self.assertEqual(digest.status(event(0, origin="AI")), "官方原文待核")
        self.assertEqual(digest.status(raw[-1]), "未證實傳聞")

    def test_valuation_and_historical_ranges_are_distinct(self):
        rows = daily(200)
        model = dict(profile="一般企業", trailing=5, growth=7,
                     multiples={"pe": {"quantiles": [10, 15, 20, 25, 30]}})
        selected, _ = forecast.project(model, 100, rows, analysis.historical_scenarios(rows), [], {})
        self.assertEqual([g["months"] for g in selected], [1, 3, 6, 12, 36])
        self.assertEqual(selected[0]["basis"], "adjusted")
        self.assertIn("未單獨設定", selected[0]["bands"][0]["driver_note"])
        for group in selected:
            self.assertEqual(len(group["bands"]), 3)
            for b in group["bands"]:
                self.assertTrue(b["triggers"] and b["risks"] and b["invalidation"])
                self.assertIsNone(b["weight"])
                if group["basis"] == "close":
                    self.assertTrue(b["growth_range"] and b["pe_range"])
        self.assertFalse(forecast.project({}, None, [], [], [], {})[0])

    def test_v3_navigation_and_private_thesis(self):
        ai = dict(sections=[dict(section=n, claims=[dict(text=text, urls=[URL], classification="分析")])
                            for n, text in [(4, "公告甲"), (5, "情緒乙"), (16, "草案丙")]])
        doc = report.build(ASSET, {}, ai, [], state=dict(formal_thesis="私人丁",
                           pending=dict(id="review123", status="待確認")))
        self.assertEqual([s["id"] for s in doc["sections"]], list(schema.SECTIONS))
        self.assertIn("決策摘要", str(doc["sections"][0]))
        self.assertIn("草案丙", str(doc["sections"][13]))
        self.assertIn("私人丁", str(doc["sections"][13]))
        self.assertIn('href="#s16"', render.dashboard(doc))
        self.assertNotIn('href="#s17"', render.dashboard(doc))
        def prompt(group):
            return manual.prepare(doc, dict(key="TW-2330", stamp="test", groups=[group], topics=["events"]))["prompt"]
        self.assertIn("公告甲", prompt("news"))
        self.assertNotIn("情緒乙", prompt("news"))
        self.assertIn("情緒乙", prompt("mood"))
        self.assertNotIn("公告甲", prompt("mood"))
        for name in manual.choices(doc)[0]:
            self.assertNotIn("私人丁", prompt(name))
            self.assertNotIn("review123", prompt(name))

    def test_legacy_report_links_rating_and_read_only_summary(self):
        doc = report.build(ASSET, {}, None, [])
        doc.pop("version")
        doc["sections"] = [dict(title=k, blocks=[dict(type="text", kind="測試", text=k)]) for k in schema.LEGACY]
        doc["rating"] = dict(items=dict(technical=dict(score=25, rationale="舊規則")), coverage=5, total=None)
        doc["snapshot"] = dict(score=None)
        self.assertIn('href="#s18"', render.dashboard(doc))
        self.assertEqual(schema.topic(doc, 4)["title"], "news")
        self.assertEqual(schema.section(doc, "thesis")["title"], "thesis")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"TW-2330"/"test"
            folder.mkdir(parents=True)
            (folder/"dashboard.html").touch()
            path = folder/"report.json"
            path.write_text(json.dumps(doc), encoding="utf8")
            before = path.read_bytes()
            data = workspace.summary(folder)
            self.assertEqual(data["scoreVersion"], "legacy")
            self.assertIn("technical", data["rating"]["labels"])
            self.assertNotIn("weights", data["rating"])
            self.assertEqual(path.read_bytes(), before)
