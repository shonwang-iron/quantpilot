import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from quantpilot import news_data
from quantpilot.research import lab, providers


class ResearchIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.payload = dict(key="TW-2330", stamp="20260110T080000000000Z")
        self.asset = dict(market="TW", symbol="2330", name="台積電", type="股票")
        self.event = dict(title="台積電營收成長", obtained="2026-01-10T07:00:00Z", published="2026-01-02")
        self.prices = [dict(date=f"2026-01-0{i}", open=100, high=105, low=99, close=102, adjusted=51)
                       for i in range(5, 10)]
        self.save(self.payload["stamp"], [self.event])

    def save(self, stamp, events):
        folder = self.root / "TW-2330" / stamp
        folder.mkdir(parents=True, exist_ok=True)
        data = dict(asset=self.asset, date="2026-01-10", research={"data": dict(events=events, prices=self.prices)})
        (folder/"report.json").write_text(json.dumps(data), encoding="utf-8")
        (folder/"dashboard.html").touch()
        return data

    def test_shared_rss_preserves_publisher_and_timestamps(self):
        client = Mock()
        client.get.return_value = b"""<rss><channel><item><title>&lt;b&gt;Growth&lt;/b&gt;</title>
        <source>Publisher</source><link>https://example.org/1</link>
        <pubDate>Fri, 02 Jan 2026 12:00:00 GMT</pubDate></item></channel></rss>"""
        now = "2026-01-03T09:00:00+00:00"
        with patch.object(providers, "utcnow", return_value=now):
            row, = providers.news_rss(self.asset, client)
        self.assertEqual((row["title"], row["source"]), ("Growth", "Publisher"))
        self.assertEqual(row["available_at"], now)
        self.assertEqual(row["published_at"], "2026-01-02T12:00:00+00:00")
        self.assertEqual(news_data.parse_feed(client.get.return_value, "legacy", now)[0]["source"], "legacy")
        client.get.return_value = b"<!DOCTYPE rss><rss/>"
        with self.assertRaises(ValueError):
            providers.news_rss(self.asset, client)

    def test_import_validation_dedup_metrics_and_jsonl_round_trip(self):
        news = """available_at,text,label
2026-01-09T08:00:00+08:00,<b>台積電營收成長</b>,positive
2026-01-08T08:00:00+08:00,台積電營收成長,positive
2026-01-10T08:00:01Z,台積電虧損,negative
2026-01-09T08:00:00,台積電公告,neutral
2026-01-09T08:00:00Z,台積電沒有成長,neutral"""
        result = lab.analyse(self.root, dict(self.payload, news=news))
        self.assertEqual([result[k] for k in ("duplicates", "future", "rejected", "unscored", "scored")],
                         [1, 1, 1, 1, 1])
        self.assertEqual(result["evaluation"]["accuracy"], 1)
        self.assertEqual(result["rows"][0]["available_at"], "2026-01-08T00:00:00+00:00")
        exported = "\n".join(json.dumps(r) for r in result["cleaned"])
        self.assertEqual(lab.analyse(self.root, dict(self.payload, news=exported))["distribution"], {"positive": 1})

    def test_late_duplicate_cannot_change_known_label_or_sources(self):
        news = """available_at,text,label,source
2026-01-09T08:00:00Z,台積電營收成長,positive,A
2026-01-11T08:00:00Z,台積電營收成長,negative,B"""
        result = lab.analyse(self.root, dict(self.payload, news=news))
        self.assertEqual(result["future"], 1)
        self.assertEqual(result["cleaned"][0]["sources"], ["A"])
        self.assertEqual(result["evaluation"]["accuracy"], 1)

    def test_legacy_obtained_is_not_backdated_to_publication(self):
        result = lab.analyse(self.root, dict(self.payload, task="ridge"))
        self.assertIn("開盤前", result["limitation"])
        self.assertNotIn("experiment", result)
        self.assertEqual(result["rows"][0]["published_at"], "")

    def test_earliest_observation_and_no_future_snapshot(self):
        self.save("20260106T090000000000Z", [dict(self.event, obtained="2026-01-06T08:00:00Z")])
        self.save("20260111T080000000000Z", [dict(self.event, title="台積電利空")])
        result = lab.analyse(self.root, dict(self.payload, task="ridge"))
        self.assertEqual(result["snapshots"], 2)
        self.assertEqual(result["rows"][0]["available_at"], "2026-01-06T08:00:00+00:00")
        self.assertIn("31", result["limitation"])

    def test_bad_ohlc_is_blocked_and_adjustments_are_consistent(self):
        report = self.save(self.payload["stamp"], [self.event])
        bar = lab.session_bars(report)[0]
        self.assertEqual((bar["Open"], bar["Close"]), (50, 51))
        self.prices[-1]["low"] = 103
        with self.assertRaisesRegex(ValueError, "不一致"):
            lab.session_bars(report)

    def test_bad_options_and_paths(self):
        for change in (dict(cost=float("nan")), dict(cost=True), dict(cost=-1), dict(task="shell"),
                       dict(key="../TW-2330"), dict(stamp="../"), dict(news='{"symbol":"0050"}')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                lab.analyse(self.root, dict(self.payload, **change))

    def test_no_model_or_dependencies_keeps_standard_engines(self):
        with patch.dict(os.environ, QUANTPILOT_SENTIMENT_MODEL=""), patch.object(lab.util, "find_spec", return_value=None):
            self.assertFalse(any(lab.environment()["available"].values()))
            with self.assertRaisesRegex(ValueError, "本機"):
                lab.analyse(self.root, dict(self.payload, engine="deep"))
            for engine in ("rules", "lexicon"):
                self.assertTrue(lab.analyse(self.root, dict(demo=True, engine=engine))["scored"])

    def test_worker_does_not_change_reports(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = lab.worker(self.root, self.payload)
        self.assertEqual(result["distribution"], {"positive": 1})
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    @unittest.skipUnless(lab.environment()["available"]["ridge"], "requires scikit-learn")
    def test_demo_walk_forward(self):
        result = lab.analyse(self.root, dict(demo=True, task="ridge", engine="lexicon"))
        self.assertTrue(result["demo"])
        self.assertGreater(result["experiment"]["test"], 0)
        self.assertIn("combined", result["experiment"]["methods"])

    @unittest.skipUnless(lab.environment()["available"]["test"], "requires backtesting")
    def test_real_schema_pre_open_strict_cutoff_and_next_session_entry(self):
        for hour, traded in ((8, 1), (9, 0)):
            data = dict(self.payload, task="test", news=f"available_at,text\n2026-01-07T0{hour}:00:00+08:00,台積電營收成長")
            result = lab.analyse(self.root, data)
            if traded:
                self.assertEqual(result["experiment"]["metrics"]["# Trades"], 1)
            else:
                self.assertIn("尾端", result["limitation"])
