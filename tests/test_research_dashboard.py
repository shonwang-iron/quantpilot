import json
import tempfile
import unittest

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tests.session_samples import dates
from quantpilot.research import (instruments, manual, market, providers, quality,
                                report, schema, workspace)


TW = dict(symbol="0050", name="測試基金", market="TW", type="ETF", currency="TWD")
US = dict(symbol="AAPL", name="測試公司", market="US", type="股票", currency="USD")


def prices(count=500, end=None, region="TW"):
    last = end or date.today()
    days = dates(count, last, region)
    return [dict(date=d, close=100, adjusted=95,
                 open=99, low=98, high=101, volume=500) for d in days]


def make_overview(asset, data, today):
    rows, _, check = quality.assess(asset, data, today=today)
    return market.overview(asset, data, rows, check, {}, today.isoformat())


class WindowTests(unittest.TestCase):
    def test_calendar_windows_and_warmup(self):
        rows = prices(1800, date(2024, 2, 29), "US")
        for months in market.MONTHS:
            window = market.price_window(rows, months, "adjusted", {})
            self.assertFalse(window["partial"])
            self.assertEqual(len(window["warmup"]), 239)
            self.assertLess(window["warmup"][-1][0], window["rows"][0][0])
            self.assertEqual(window["end"], "2024-02-29")
        self.assertEqual(window["start"], "2019-02-28")
        self.assertEqual(window["rows"][0][0], "2019-02-28")
        self.assertAlmostEqual(window["rows"][0][1], 99*.95)
        self.assertEqual(window["rows"][0][-1], 500)
        self.assertEqual(rows[-1]["open"], 99)
        self.assertTrue(market.price_window(rows[-30:], 60, "close", {})["partial"])
        with self.assertRaises(ValueError):
            market.price_window(rows, 2, "close", {})
        with self.assertRaises(ValueError):
            market.price_window(rows, 1, "bad", {})

    def test_date_gaps_and_return_basis(self):
        today = date(2026, 1, 9)
        rows = [dict(date=d, close=100, adjusted=95, high=101, low=98, volume=500)
                for d in dates(400, today, "US")]
        rows[-1]["close"] = 98
        rows[-1]["adjusted"] = 95
        rows = [r for r in rows if r["date"] != "2026-01-02"]
        view = make_overview(US, dict(prices=rows), today)
        self.assertAlmostEqual(view["returns"]["close"]["7"]["value"], -2)
        self.assertEqual(view["returns"]["adjusted"]["7"]["value"], 0)
        self.assertEqual(view["returns"]["close"]["7"]["start"], "2025-12-31")
        self.assertEqual(view["returns"]["close"]["ytd"]["start"], "2025-12-31")
        self.assertEqual(view["range"], [98, 101])
        self.assertEqual(view["drawdown"], 0)
        short = make_overview(US, dict(prices=rows[-5:]), today)
        self.assertNotIn("year", short["returns"]["close"])
        self.assertNotIn("range", short)
        self.assertNotIn("volatility", short)

    def test_same_day_value_only(self):
        today = date(2025, 3, 10)
        data = dict(prices=prices(500, today, "US"), facts=[
            dict(metric="shares", unit="shares", value=200, period=today.isoformat(),
                 published_at="2025-03-10T13:00:00Z"),
            dict(metric="dividend_yield", unit="%", value=3, period=today.isoformat(),
                 filed=(today+timedelta(days=1)).isoformat())])
        v = make_overview(US, data, today)["valuation"]
        self.assertEqual(v["size"][0], 20000)
        self.assertNotIn("yield", v)
        data["fund"] = {"flow": {"outstanding_units": 12, "nav": 20,
                                 "evidence": {"published": today.isoformat()}}}
        fund = make_overview(TW, data, today)
        self.assertEqual(fund["valuation"]["size"][0], 240)

    def test_lagging_data_keeps_history_but_blocks_forecast(self):
        rows = prices(100)
        data = dict(prices=rows[:-1], quote=dict(date=rows[-1]["date"], price=100))
        kept, _, q = quality.assess(TW, data)
        self.assertEqual(len(market.history_only(kept, q)), 99)
        self.assertFalse(make_overview(TW, data, date.today())["returns"])
        self.assertFalse(report.build(TW, data, None, [])["scenarios"])
        data["prices"].append(dict(rows[-1], close=110))
        kept, _, q = quality.assess(TW, data)
        self.assertFalse(market.history_only(kept, q))

    def test_backfill_never_splices_mixed_data(self):
        rows = prices(4)
        client = providers.Client()
        ref = dict(kind="價格", title="歷史日線", source="測試", url="https://example.org")
        data = dict(prices=rows[:-1], sources=[ref], quote=dict(date=rows[-1]["date"], price=100))
        for bad in (rows[1:], rows[:-1], rows[:-1]+[dict(rows[-1], close=120)],
                    rows[:-1]+[dict(rows[-1], unadjusted=True)]):
            with patch.object(providers, "yahoo_prices", return_value=(bad, ref)):
                providers.reconcile_history(TW, data, client)
            self.assertEqual(data["prices"], rows[:-1])
            self.assertEqual(data["alignment"]["status"], "補取失敗")
        with patch.object(providers, "yahoo_prices", return_value=(rows, ref)) as get:
            providers.reconcile_history(TW, data, client)
            providers.reconcile_history(TW, data, client)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(data["prices"], rows)
        self.assertFalse(quality.assess(TW, data)[2]["blocks"])

    def test_exchange_gap_requires_unscaled_neighbors_and_source_evidence(self):
        client = providers.Client()
        bars = [dict(b, adjusted=100) for b in prices(3)]
        stamp = bars[1]["date"]
        ref = dict(kind="價格", source="測試", title="歷史日線", url="https://example.org",
                   series="history", missing=[stamp], actions=[])
        exchange = dict(kind="價格", source="測試", title="交易所未還原日線", url="https://example.org/bar")
        rows = [bars[0], bars[2]]
        data = dict(prices=rows, quote=dict(date=stamp, price=100), sources=[ref])
        with patch.object(providers, "yahoo_prices", return_value=(rows, ref)), \
                patch.object(providers, "tw_history", return_value=([dict(bars[1], unadjusted=True)], exchange)):
            providers.reconcile_history(TW, data, client)
        result, _, check = quality.assess(TW, data)
        self.assertFalse(check["blocks"])
        self.assertEqual(check["alignment"]["exchange"], [stamp])
        self.assertEqual(result[-1]["adjustment_basis"], "unit_factor")
        self.assertIn("推算", str(check["warnings"]))
        for change in (dict(actions=[dict(date=stamp, kind="splits")]), dict(missing=[])):
            with self.assertRaises(ValueError):
                providers.exchange_bar(TW, client, rows, dict(ref, **change), stamp, data["quote"])
        rows[0]["adjusted"] = 98
        with self.assertRaises(ValueError):
            providers.exchange_bar(TW, client, rows, ref, stamp, data["quote"])

    def test_provider_local_session_and_corporate_actions(self):
        client = providers.Client()
        stamp = int(datetime(2025, 1, 2, 18, tzinfo=timezone.utc).timestamp())
        data = dict(meta={}, timestamp=[stamp], events=dict(splits={"a": dict(date=stamp, splitRatio="2:1")}),
                    indicators={"quote": [{k: [10] for k in ("open", "high", "low", "close", "volume")}],
                                "adjclose": [{"adjclose": [9]}]})
        with patch.object(client, "json", return_value={"chart": {"result": [data]}}):
            rows, ref = providers.yahoo_prices(dict(TW), client)
        self.assertEqual(rows[0]["date"], "2025-01-03")
        self.assertEqual(ref["actions"][0]["date"], "2025-01-03")
        self.assertEqual(market.price_window(rows, 1, "adjusted", ref)["rows"][0][4], 9)


class CompatibilityTests(unittest.TestCase):
    def test_index_routing_and_manual_analysis(self):
        for alias, market_code in (("加權指數", "TW"), ("^TWII", "TW"), ("S&P 500", "US"),
                                   ("IXIC", "US"), ("道瓊指數", "US")):
            asset = providers.resolve(alias, None)
            self.assertEqual(asset["market"], market_code)
            self.assertEqual(instruments.resolve_index(workspace.symbol(alias)), asset)
            self.assertNotIn("sec", quality.available(asset))
            self.assertNotIn("tw", quality.available(asset))
            self.assertNotIn("holdings", quality.available(asset))
        doc = report.build(asset, {"prices": prices(100)}, None, [])
        self.assertEqual(doc["model"]["profile"], "指數")
        self.assertIsNone(doc["rating"]["total"])
        self.assertEqual(doc["asset"]["currency"], "點")
        preview = manual.prepare(doc, dict(key="US-IDX.DJI", stamp="test"))
        self.assertNotIn("value", preview["presets"])
        with self.assertRaises(ValueError):
            providers.resolve("^INVALID", None)

    def test_ambiguous_company_name(self):
        client = providers.Client()
        with patch.object(client, "json", return_value={"a": dict(title="Demo Inc", ticker="A"),
                                                       "b": dict(title="Demo Corp", ticker="B")}):
            with self.assertRaisesRegex(ValueError, "多個代號"):
                providers.resolve("Demo", client)

    def test_old_and_reordered_sections(self):
        doc = report.build(US, {}, None, [])
        self.assertEqual(doc["version"], schema.REPORT_VERSION)
        self.assertEqual(doc["rating"]["version"], doc["snapshot"]["score_version"])
        query = dict(key="US-AAPL", stamp="test", mode="full")
        baseline = manual.prepare(doc, query)["prompt"]
        doc["sections"].reverse()
        self.assertEqual(baseline, manual.prepare(doc, query)["prompt"])
        doc["sections"].reverse()
        for s in doc["sections"]:
            s.pop("id")
        self.assertEqual(baseline, manual.prepare(doc, query)["prompt"])
        changes = report.summarize_changes(dict(score=10), dict(score_version="v2", score=80))
        self.assertIn("版本不同", str(changes))
        self.assertNotIn("10 變為 80", str(changes))

    def test_snapshot_window_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"US-AAPL"/"stamp"
            folder.mkdir(parents=True)
            data = {"prices": prices(800, region="US")}
            doc = report.build(US, data, None, [])
            doc["research"] = dict(data=data)
            path = folder/"report.json"
            original = json.dumps(doc)
            path.write_text(original)
            (folder/"dashboard.html").write_text("test")
            self.assertTrue(workspace.series(folder, 60, "close")["partial"])
            self.assertGreater(len(workspace.series(folder, 36, "adjusted")["rows"]), 252)
            self.assertEqual(workspace.summary(folder)["overview"]["change"], 0)
            self.assertEqual(path.read_text(), original)
