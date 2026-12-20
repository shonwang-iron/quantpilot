import json
import unittest
from datetime import date

from quantpilot.research import analysis, brief, manual, replies, sampling


def quarter(year, n, value, metric="revenue"):
    ends = ("03-31", "06-30", "09-30", "12-31")
    return {"metric": metric, "value": value, "unit": "元", "period": f"{year}-{ends[n-1]}",
            "start": f"{year}-{n*3-2:02d}-01",
            "evidence": {"source": "FinMind 財報彙整", "url": "https://example.org/source"}}


class SamplingTests(unittest.TestCase):
    def test_recent_quarters_and_full_years(self):
        facts = [quarter(y, i, y-2019) for y in range(2020, 2027) for i in range(1, 5)]
        facts.pop()
        facts += [quarter(2025, n, 1, "eps") for n in range(1, 5)]
        rows = sampling.history_rows(list(reversed(facts)))
        quarters = [r for r in rows if r["metric"] == "revenue" and r["basis"] == "單季"]
        years = [r for r in rows if r["basis"] == "年度"]
        self.assertEqual(len(quarters), 8)
        self.assertEqual(quarters[0]["period"], "2026-09-30")
        self.assertAlmostEqual(quarters[0]["yoy"], 100 / 6)
        self.assertEqual([y["period"][:4] for y in years], ["2025", "2024", "2023", "2022", "2021"])
        self.assertEqual(years[0]["value"], 24)
        self.assertEqual(years[0]["yoy"], 20)
        self.assertEqual(len(sampling.compact_facts(facts)["sources"]), 1)

    def test_basis_deduplication_and_zero_base(self):
        q = quarter(2025, 4, 101)
        rows = sampling.history_rows([q, dict(q, start="2025-01-01", value=500),
            dict(q, filed="2026-01-02", value=105), quarter(2024, 4, 0),
            dict(quarter(2025, 3, 1, "operating_cash_flow"), start="2025-01-01")])
        self.assertEqual({r["basis"] for r in rows}, {"年度", "單季", "累計"})
        latest = next(r for r in rows if r["basis"] == "單季")
        self.assertEqual(latest["value"], 105)
        self.assertIsNone(latest["yoy"])
        self.assertEqual(sampling.basis(dict(q, metric="assets", start=None)), "期末")

    def test_priority_and_window(self):
        item = {"published": "2026-12-12", "level": "L1"}
        events = [dict(item, title=str(n)) for n in range(15)] + [
            dict(item, title="官方", official=True), dict(item, title="重要", level="L2"),
            dict(item, title="超期", level="L3", published="2026-06-01"),
            dict(item, title="未來", level="L3", published="2026-12-31"),
            dict(item, title="重大", level="L3", published="2026-11-01"),
            dict(item, title="可信", confidence="高"), dict(item, title="社群", kind="投資社群討論")]
        rows = sampling.ranked_events(events, date(2026, 12, 17))
        self.assertEqual([e["title"] for e in rows[:4]], ["重大", "重要", "官方", "可信"])
        self.assertEqual(rows[-1]["title"], "社群")
        self.assertEqual(len(rows), 20)
        self.assertIn("另有 1 則 L3", brief.event_text([rows[0]] * 9))

    def test_reliability_thresholds_and_no_ai_override(self):
        for n, label in [(0,"不足"), (4,"不足"), (5,"低"), (19,"低"), (20,"中等"), (49,"中等"), (50,"充足")]:
            mood = analysis.sentiment([{"score": 1, "published": "2026-12-01"}] * n, date(2026,12,1))
            w = mood["windows"]["30"]
            self.assertIn(label, w["reliability"])
            self.assertEqual(w["index"], 100 if n >= 5 else None)
            ai = {"scores": [{"category":"sentiment", "score":100, "rationale":"", "urls":[]}]}
            score = analysis.scores(analysis.financials([]), {}, mood, ai)
            self.assertEqual(score["items"]["sentiment"]["score"], 100 if n >= 5 else None)


class BriefTests(unittest.TestCase):
    def setUp(self):
        self.report = {"asset": {"type": "股票", "name": "測試", "currency": "TWD", "market": "TW", "symbol": "2330"},
                       "date": "2026-12-18", "sections": [{"blocks": []} for _ in range(18)],
                       "research": {"data": {"facts": [dict(quarter(2025, 4, 10), filed="2026-02-02"), dict(quarter(2026, 1, 11), filed="2026-05-04")]}}}
        self.data = {"key": "TW-2330", "stamp": "stamp"}

    def test_presets_and_gaps(self):
        available = set()
        for kind in ("股票", "ETF"):
            self.report["asset"]["type"] = kind
            default = manual.prepare(self.report, self.data)
            for name, preset in default["presets"].items():
                available.add(name)
                result = manual.prepare(self.report, dict(self.data, mode=name))
                self.assertEqual(set(result["selected"]), set(preset["groups"]))
                self.assertEqual(set(result["directions"]), set(preset["topics"]))
                self.assertIn("請優先搜尋", result["prompt"])
        self.assertEqual(len(available), 10)
        self.assertIn("challenge", available)
        self.assertIn("反方論證", manual.prepare(self.report, dict(self.data, mode="challenge"))["prompt"])
        self.assertIn("成分股（缺少）", default["prompt"])
        self.assertNotIn("DCF", default["prompt"])
        with self.assertRaises(ValueError):
            manual.prepare(self.report, dict(self.data, mode="value"))

    def test_unique_links_and_legacy_sentiment(self):
        self.report["sentiment"] = {"windows": {"7": {"count": 1, "index": 100, "label": "高度樂觀",
            "counts": {"正向": 1, "中性": 0, "負向": 0}}}}
        self.report["sections"][4]["blocks"].append({"type":"table", "headers":["指數"], "rows":[["高度樂觀"]]})
        prompt = manual.prepare(self.report, self.data)["prompt"]
        self.assertIn("樣本不足", prompt)
        self.assertNotIn("高度樂觀", prompt)
        self.assertEqual(prompt.count("https://example.org/source"), 1)
        text = brief.indexed_sources("https://a.net/foo https://a.net/foo https://b.net/")
        self.assertEqual(text.count("[S01]"), 3)
        self.assertEqual(text.count("https://"), 2)

    def test_reply_rendering_and_validation(self):
        obj = {"標的":"TW-2330", "摘要":"<script>", "風險":["a"], "來源":["https://example.org/"],
               "情境":[dict(replies.SCENARIO, 假設="測試", 價格下限=10, 價格上限=20)]}
        raw = json.dumps(obj)
        self.assertEqual(replies.parse("```json\n" + raw + "\n```", "json", "TW-2330"), obj)
        rendered = replies.render(raw, "json", "TW-2330", "TWD")
        self.assertIn("TWD 10～20", rendered)
        self.assertNotIn("<script>", rendered)
        for change in ({"標的":"US-SPY"}, {"來源":["javascript:alert(1)"]}, {"摘要":""},
                       {"情境":[dict(obj["情境"][0], 價格下限=30)]}, {"風險":"a"}, {"other":1}):
            with self.assertRaises(ValueError):
                replies.parse(json.dumps(dict(obj, **change)), "json", "TW-2330")
        safe = replies.markdown("## 摘要\n- **測試**\n\n|a|b|\n|---|---|\n|1|2|\n<img onerror=x>")
        for fragment in ("<strong>", "<table>", "<ul>", "<h4>", "&lt;img"):
            self.assertIn(fragment, safe)
        self.assertNotIn("<img", safe)
