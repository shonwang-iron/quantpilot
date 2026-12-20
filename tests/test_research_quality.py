import json
import tempfile
import unittest

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from tests.session_samples import dates
from quantpilot.research import cli, intelligence as intel, providers, quality, refresh, report, workspace

ASSET = dict(symbol="2330", name="台積電", type="股票", market="TW", currency="TWD")
TODAY = date.today()


def stamp(offset=0):
    return (TODAY - timedelta(days=offset)).isoformat()


def history(n=150):
    return [dict(date=d, close=100, adjusted=99) for d in dates(n, TODAY)]


def story(title, n=0, **kwargs):
    row = dict(title=title, source="測試", url=f"https://example.org/{n}", published=stamp())
    row.update(kwargs)
    return row


class PriceTests(unittest.TestCase):
    def setUp(self):
        self.last, self.end = dates(2, TODAY)

    def test_clip_history_without_changing_original(self):
        data = dict(prices=history(), quote=dict(price=100, date=self.last))
        rows, _, check = quality.assess(ASSET, data)
        self.assertEqual(rows[-1]["date"], self.last)
        self.assertEqual(data["prices"][-1]["date"], self.end)
        self.assertEqual(check["blocks"], [])
        self.assertTrue(check["warnings"])
        built = report.build(ASSET, data, None, [])
        self.assertTrue(built["scenarios"])
        self.assertEqual(built["charts"][0]["data"][0]["points"][-1]["x"], self.last)

    def test_conflicting_or_missing_closes_block_all_models(self):
        for price, rows in ((102, history()), (100, history()[:-1])):
            data = dict(prices=rows, quote=dict(price=price, date=self.end))
            fake = dict(scores=[dict(category="technical", score=100, rationale="test", urls=[])])
            built = report.build(ASSET, data, fake, [])
            self.assertTrue(built["quality"]["blocks"])
            self.assertEqual(built["scenarios"], [])
            self.assertIsNone(built["rating"]["items"]["technical"]["score"])

    def test_anomalies_and_staleness(self):
        for last in (dict(close=-1), dict(adjusted=0), dict(date="bad"), dict(date=stamp(-2)),
                     dict(adjusted=201), dict(unadjusted=True)):
            rows = history()
            rows[-1].update(last)
            self.assertTrue(quality.assess(ASSET, dict(prices=rows))[2]["blocks"])
        self.assertTrue(quality.assess(ASSET, dict(prices=history()[:-9]))[2]["blocks"])
        rows = history()
        rows += [dict(rows[-1], close=200)]
        self.assertTrue(quality.assess(ASSET, dict(prices=rows))[2]["blocks"])

    def test_intraday_and_completed_close_are_separate(self):
        client = providers.Client()
        result = {"timestamp": [100, 90000], "meta": {"currentTradingPeriod": {
            "regular": {"start": 89000, "end": 100000}}},
            "indicators": {"quote": [{k: [11, 12] for k in ("close", "open", "low", "high", "volume")}],
                           "adjclose": [{"adjclose": [10, 11]}]}}
        with patch.object(client, "json", return_value={"chart": {"result": [result]}}), \
                patch.object(providers.time, "time", return_value=95000):
            rows, source = providers.yahoo_prices(dict(ASSET), client)
        self.assertEqual([r["close"] for r in rows], [11])
        self.assertEqual(source["intraday"]["price"], 12)

    def test_diagnostics_and_bad_benchmark(self):
        data = dict(prices=history(), benchmark=[dict(date=stamp(), adjusted=0, close=0)])
        _, bench, q = quality.assess(ASSET, data, ["Reddit 公開討論：HTTP Error 403"])
        self.assertFalse(bench)
        self.assertFalse(q["blocks"])
        sources = {s["id"]: s for s in q["sources"]}
        self.assertIn("403", sources["reddit"]["detail"])
        self.assertEqual(sources["reddit"]["status"], "失敗")


class NewsTests(unittest.TestCase):
    def test_language(self):
        for title, value in [("Commission report", 0), ("Company denies layoffs", None),
                             ("未見營收成長", None), ("營收成長放緩", -1),
                             ("營收成長加速", 1), ("Growth slows", -1), ("Earnings miss", -1)]:
            self.assertEqual(intel.sentiment_score(title), value, title)

    def test_dedup_keeps_sources_and_material_differences(self):
        head = "台積電第三季營收年增20%獲利創新高"
        raw = [story(head + " - 測試"), story(head, 1, level="L3"),
               story(head.replace("20", "21"), 2), story(head, 3, published=stamp(8))]
        groups = intel.prepare_events(raw, asset=ASSET)
        self.assertEqual(len(groups), 3)
        self.assertEqual(len(groups[0]["reports"]), 2)
        self.assertEqual(groups[0]["level"], "L3")
        heat = intel.sentiment(groups)["heat"]["30"]
        self.assertEqual((heat["count"], heat["reports"]), (3, 4))

    def test_recurring_filings_survive_and_spam_dropped(self):
        events = [story("10-Q 公告", i, official=True, kind="官方重大公告") for i in range(2)]
        events += [story("加 LINE 保證獲利", 3)]
        self.assertEqual(len(intel.prepare_events(events)), 2)

    def test_paraphrase_same_figures_and_distinct_rumours(self):
        text = "台積電營收年增20%"
        raw = [story(text), story("台積電營業收入較去年同期成長20%", 1),
               story(text, 2, kind="尚未證實的市場傳聞")]
        items = intel.prepare_events(raw, asset=ASSET)
        self.assertEqual(len(items), 2)
        self.assertEqual(len(items[0]["reports"]), 2)
        self.assertIsNone(items[1]["score"])

    def test_source_tiers_and_exclusions(self):
        raw = [story("台積電公告", official=True), story("台積電營收成長", 1, kind="尚未證實的市場傳聞"),
               story("其他公司營收成長", 2), story("2330 利多", 3, kind="投資社群討論"),
               story("台積電成長", 4, source="Reuters"), story("台積電上漲", 5, published="invalid")]
        items = intel.prepare_events(raw, asset=ASSET)
        self.assertEqual([r["tier"] for r in items[:5]], ["S", "D", "待核實", "C", "B"])
        window = intel.sentiment(items)["windows"]["30"]
        self.assertEqual(window["count"], 1)
        self.assertIsNone(window["index"])
        self.assertEqual(window["channels"]["社群討論"]["count"], 1)

    def test_low_diversity_and_weekly_divergence(self):
        events = [dict(score=1 if n < 10 else -1, source="同一媒體", published=stamp(0 if n < 10 else 8))
                  for n in range(15)]
        w = intel.sentiment(events)["windows"]["30"]
        self.assertEqual(w["concentration"], 100)
        self.assertIn("集中", w["reliability"])
        rows = [dict(date=stamp(8), adjusted=110), dict(date=stamp(), adjusted=100)]
        heat, divergence = intel.signals(events, rows, TODAY)
        self.assertIn("兩倍", heat)
        self.assertIn("背離", divergence)


class RetryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = "TW-2330"
        self.stamp = "20200101T000000000000Z"
        self.folder = self.root / self.key / self.stamp
        self.data = dict(prices=history(), events=[story("新聞"), story("討論", 1, kind="投資社群討論")])
        cli.save_json(self.folder / "report.json", dict(asset=ASSET, research=dict(data=self.data),
                      errors=["Reddit 公開討論：403", "台股財務：測試"]))
        (self.folder / "dashboard.html").write_text("test")
        cli.save_json(self.folder.parent / "state.json", {"formal_thesis": "原論點", "open_l3": ["事件"]})

    def test_single_source_no_ai_and_no_overwrite(self):
        path = self.folder / "report.json"
        before = path.read_bytes()
        with patch.object(providers, "reddit", return_value=[story("2330 上漲", 2, kind="投資社群討論")]), \
                patch.object(cli, "collect") as collect, patch.object(cli.ai, "research") as ai:
            cli.run(self.key, self.root, retry=("reddit", self.stamp))
            ai.assert_not_called()
            collect.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        newest = sorted(self.folder.parent.glob("*/report.json"))[-1]
        self.assertNotEqual(path, newest)
        payload = json.loads(newest.read_text(encoding="utf-8"))
        self.assertEqual(payload["errors"], ["台股財務：測試"])
        self.assertEqual(payload["research"]["formal_thesis"], "原論點")
        self.assertEqual([x["title"] for x in payload["research"]["data"]["events"]], ["新聞", "2330 上漲"])
        self.assertEqual(workspace.summary(newest.parent)["quality"]["retry"]["from"], self.stamp)
        with self.assertRaises(ValueError):
            refresh.snapshot_path(self.root, self.key, self.stamp)

    def test_retry_failure_leaves_history_untouched(self):
        with patch.object(providers, "reddit", side_effect=OSError("403")), self.assertRaises(ValueError):
            cli.run(self.key, self.root, retry=("reddit", self.stamp))
        self.assertEqual(len(list(self.folder.parent.glob("*/report.json"))), 1)
        with self.assertRaises(ValueError):
            refresh.snapshot_path(self.root, "../invalid", self.stamp)
        with self.assertRaises(ValueError):
            refresh.fetch(ASSET, {}, providers.Client(), "flow")
