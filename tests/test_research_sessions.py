import tempfile
import unittest

from pathlib import Path
from datetime import date
from unittest.mock import patch

from tests.session_samples import dates
from quantpilot.research import (analysis, availability, cli, etf, evaluation, portfolio, profiles,
                                 providers, quality, report, schema, sessions, simulation, technicals)

TW = dict(symbol="2330", name="測試", market="TW", currency="TWD", type="股票")
US = dict(symbol="AAPL", name="測試", market="US", currency="USD", type="股票")


def bar(stamp, price=100):
    return dict(date=stamp, close=price, adjusted=price, volume=200)


def series(n):
    days = dates(88, "2025-05-29", "US") + dates(n-88, "2025-05-30", "US", forward=True)
    return [bar(day, 100+i*.01) for i, day in enumerate(days)]


class SessionTests(unittest.TestCase):
    def test_known_holidays_are_continuous(self):
        for region, start, end in (("TW", "2025-01-22", "2025-02-03"),
                                   ("TW", "2026-02-11", "2026-02-23"),
                                   ("US", "2025-01-08", "2025-01-10"),
                                   ("US", "2026-07-02", "2026-07-06"),
                                   ("US", "2025-03-07", "2025-03-10")):
            rows = [bar(start), bar(end)]
            self.assertEqual(sessions.audit(rows, region)["count"], 0)
            self.assertEqual(len(portfolio.paired(rows, "close", region)), 1)
        check = quality.assess(TW, dict(prices=[bar("2026-02-11")]), today=date(2026, 2, 22))[2]
        self.assertFalse(check["blocks"])
        self.assertFalse(sessions.audit([bar("2032-01-02")], "US")["supported"])

    def test_shared_missing_session_breaks_all_windows(self):
        rows = series(160)
        del rows[87]  # 2025-05-29, Thursday
        members = [dict(key=k, rows=rows, asset=US, stamp="1", source={}, end=rows[-1]["date"]) for k in "AB"]
        result = portfolio.analyze(members)
        self.assertEqual(result["n"], len(rows)-2)
        self.assertEqual(result["breaks"], 1)
        self.assertEqual(simulation.sample(rows, "US"), rows[87:])
        self.assertEqual(technicals.timeline(rows, market="US")[87]["ma"], {})
        self.assertEqual(sessions.audit(rows, "US")["latest"], ["2025-05-29"])
        walk = analysis.historical_scenarios(rows, "US")[0]["walk"]
        self.assertIn("驗證期間缺少開市日行情", walk["exclusions"])
        record = dict(origin=rows[80]["date"], issued=rows[80]["date"], price=100,
                      method="測試", months=1, basis="adjusted")
        saved, stats = evaluation.monitor([record], [], rows, rows[-1]["date"], "US")
        self.assertEqual(stats["excluded"], 1)
        self.assertNotIn("actual", saved[0])
        self.assertNotIn("excluded", record)

    def test_evening_closing_time_dst_and_early_closes(self):
        def timing(value, region="US"):
            return sessions.event_time(dict(published_at=value), region)
        self.assertEqual(timing("2025-03-07T20:00:00Z")["session"], "盤中")
        self.assertEqual(timing("2025-03-10T20:00:00Z")["session"], "盤後")
        self.assertEqual(timing("2026-11-27T18:00:00Z")["effective_session"], "2026-11-30")
        self.assertEqual(timing("2025-03-10")["session"], "僅日期")
        row = dict(published="2025-01-22T20:00:00+08:00", title="公告", level="L3")
        events = technicals.markers(["2025-01-22", "2025-02-03"], [row], [])
        self.assertNotIn("2025-01-22", events)
        self.assertEqual(events["2025-02-03"][0]["session"], "盤後")
        self.assertEqual(events["2025-02-03"][0]["date"], "2025-01-22")

    def test_backfill_weekday_without_quote_and_no_holiday_fetch(self):
        rows = [bar("2025-03-07"), bar("2025-03-11")]
        replacement = [rows[0], bar("2025-03-10"), rows[1]]
        client = providers.Client()
        data = dict(prices=rows, sources=[])
        with patch.object(providers, "yahoo_prices", return_value=(replacement, dict(kind="價格"))) as fetch:
            providers.reconcile_history(US, data, client)
            self.assertEqual(data["prices"], replacement)
            self.assertEqual(data["alignment"]["gaps"], ["2025-03-10"])
            providers.reconcile_history(US, data, client)
            self.assertEqual(fetch.call_count, 1)

    def test_publication_and_observation_revisions(self):
        fact = dict(metric="eps", period="2025-03-31", value=1, unit="元/股", evidence={})
        known = dict(fact, evidence=dict(published="2025-05-05"))
        late = dict(known, published_at="2025-05-05T14:00:00+08:00")
        data = dict(facts=[fact, known, late, dict(known, filed="2025-05-06")])
        self.assertEqual(availability.known(data, "2025-05-05", "TW"), [])
        self.assertEqual(availability.known(data, "2025-05-06", "TW"), [late])
        monthly = dict(monthly=[dict(period="2025-04", value=10)])
        self.assertFalse(profiles.company(TW, monthly, [], "2025-05-05")["series"])
        old = availability.revisions(dict(prices=[bar("2025-05-05")], facts=[known]), {}, "2025-05-05")[0]
        new = dict(prices=[bar("2025-05-05", 102)], facts=[dict(known, value=2)])
        _, delta = availability.revisions(new, old, "2025-05-05")
        self.assertEqual(delta["count"], 2)
        self.assertEqual(old["quotes"]["2025-05-05"][0], 100)

    def test_snapshot_versions_and_missing_evidence(self):
        data = dict(prices=[bar(date.today().isoformat())], facts=[
            dict(metric="pe", period=date.today().isoformat(), unit="倍", value=20, evidence={})])
        old = report.build(US, data, None, [], score_months=3)
        self.assertEqual(old["quality"]["excludedFacts"], 1)
        self.assertIsNone(old["snapshot"]["pe"])
        self.assertEqual(old["snapshot"]["score_months"], 3)
        now = report.build(US, data, None, [], old["snapshot"], {"observations": old["_observations"]}, 36)
        self.assertFalse(now["score_review"]["comparable"])
        self.assertEqual(now["quality"]["revisions"]["count"], 0)
        self.assertTrue(now["quality"]["revisions"]["compared"])
        self.assertNotIn("flow", now["rating"]["missing"])

    def test_cli_reuses_horizon_and_keeps_original_report(self):
        data = dict(prices=[bar(date.today().isoformat())], events=[], sources=[], facts=[])
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, "resolve", return_value=US), \
                patch.object(cli, "collect", return_value=data):
            root = Path(tmp)
            cli.run("AAPL", root, no_ai=True, score_months=36)
            file = next((root/"US-AAPL").glob("*/report.json"))
            original = file.read_bytes()
            data["prices"][0]["close"] = 101
            cli.run("AAPL", root, no_ai=True)
            self.assertEqual(file.read_bytes(), original)
            latest = max((root/"US-AAPL").glob("*/report.json"))
            saved = cli.read_json(latest, {})
            self.assertEqual(saved["rating"]["horizon"], 36)
            self.assertEqual(saved["quality"]["revisions"]["count"], 1)
            self.assertNotIn("_observations", saved)
            self.assertTrue(saved["score_review"]["comparable"])

    def test_funds_keep_distinct_weights_and_share_thresholds(self):
        scores = {k: dict(score=85, rationale=k) for k in etf.WEIGHTS if k != "sentiment"}
        mood = dict(windows={"30": dict(index=70, count=7)})
        for horizon in (3, 12, 36):
            rating = etf.rating(dict(scores=scores), mood, horizon)
            self.assertEqual(rating["coverage"], 100)
            self.assertEqual(rating["label"], "正向")
            self.assertEqual(len(rating["weights"]), 9)
            self.assertNotEqual(schema.score_version(dict(US, type="ETF"), horizon),
                                schema.score_version(dict(TW, type="ETF"), horizon))

    def test_progress_preserves_calibration_gates(self):
        empty = evaluation.progress([])
        self.assertEqual([r["minimum"] for r in empty], [1740, 5100, 10140, 20220, 60540])
        self.assertTrue(all(r["missing"] == 79 and r["status"] == "樣本不足" for r in empty))
        self.assertEqual(evaluation.progress([], ["缺行情"])[0]["status"], "資料未齊")
        for values, status in ((list(range(1, 41)), "已通過"), ([100]*40, "覆蓋未過")):
            points = [dict(center=0, actual=i, origin="a", maturity="b") for i in list(range(1, 40))+values]
            check = evaluation.calibrate(points, 0)
            group = dict(months=1, walk=dict(calibration=check))
            progress = evaluation.progress([group])[0]
            self.assertEqual(progress["status"], status)
            self.assertEqual(progress["valid"], 79)
            self.assertEqual(bool(check["intervals"]), status == "已通過")
