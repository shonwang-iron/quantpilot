import json
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

from tests.session_samples import dates
from quantpilot.research import (analysis, instruments, market, profiles, providers,
                                refresh, research_inputs, technicals, ui_bundle, workspace)


US = dict(type="股票", name="Company", symbol="TEST", currency="USD", market="US")
END = "2025-12-31"


def bars(n=300, market="TW"):
    return [dict(date=day,
                 open=100, high=101, low=99, close=100, adjusted=100, volume=20) for day in dates(n, END, market)]


def point(k, end, value, start=None, unit="USD", **extra):
    extra.setdefault("filed", end if len(end) == 10 else "2024-04-15")
    return dict(metric=k, period=end, value=value, start=start, unit=unit,
                evidence={"source": "測試資料"}, **extra)


class TechnicalTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 Node.js 進行 JavaScript 語法檢查")
    def test_javascript_syntax(self):
        for name in ui_bundle.FILES:
            if name.endswith(".js"):
                with self.subTest(name=name):
                    subprocess.run(["node", "--check", str(ui_bundle.ASSETS/name)], check=True)

    def test_warmup_alignment_and_no_lookahead(self):
        data = bars()
        for i, r in enumerate(data):
            r["adjusted"] += i % 8
        line = technicals.timeline(data)
        self.assertNotIn("240", line[238]["ma"])
        self.assertIn("240", line[239]["ma"])
        self.assertNotIn("10", line[8]["ma"])
        self.assertIsNone(line[13]["rsi"])
        # V1 chart seeded at the first observation and held back its 34th bar.
        legacy = technicals.timeline(data, indicator_version="first-v1")
        self.assertNotIn("dif", legacy[33])
        self.assertIn("dif", legacy[34])
        self.assertNotIn("dif", line[32])
        self.assertIn("dif", line[33])
        self.assertNotIn("volatility", line[19])
        old = analysis.technical(data)
        self.assertAlmostEqual(old["macd"], line[-1]["dif"])
        self.assertAlmostEqual(old["rsi14"], line[-1]["rsi"])
        for m in market.MONTHS:
            rows = market.price_window(data, m, "adjusted", {})["rows"]
            view = technicals.window(line, rows)
            self.assertEqual([r["date"] for r in view], [r[0] for r in rows])
            self.assertEqual(view[-1]["ma"], line[-1]["ma"])
            self.assertEqual(view[0]["drawdown"], 0)
        data[-1]["adjusted"] = 500
        self.assertEqual(technicals.timeline(data)[:-1], line[:-1])

    def test_split_dividend_adjusted_and_short_history(self):
        data = bars(42)
        for i, r in enumerate(data):
            price = 202 if i < 23 else 101 if i < 36 else 100
            r.update(open=price, close=price, high=price, low=price)
        window = market.price_window(data, 6, "adjusted", {})
        points = technicals.window(technicals.timeline(data), window["rows"])
        self.assertTrue(all(r[1] == r[4] == 100 for r in window["rows"]))
        self.assertTrue(all(not r["flags"] and "60" not in r["ma"] and r["drawdown"] == 0 for r in points))
        self.assertEqual(points[-1]["volatility"], 0)
        self.assertEqual(points[-1]["rsi"], 50)

    def test_holiday_event_and_filed_date(self):
        data = [dict(r, date=d) for r, d in zip(bars(2), ["2025-01-03", "2025-01-06"])]
        event = dict(published="2025-01-04", title="週末消息", level="L3")
        facts = [point("eps", "2024-12-31", 20, filed="2025-01-05"), point("eps", "2025-01-03", 50, filed=None)]
        line = technicals.timeline(data, [event, dict(event, published="2025-01-07")], facts)
        self.assertFalse(line[0]["events"])
        self.assertEqual([r["date"] for r in line[1]["events"]], ["2025-01-04", "2025-01-05"])

    def test_signals_use_prior_prices_and_require_real_volume(self):
        data = bars(65)
        data[-1].update(adjusted=105, volume=31)
        last = technicals.timeline(data)[-1]
        self.assertEqual(last["resistance"], 100)
        self.assertIn("放量突破", last["flags"])
        self.assertIn("黃金交叉", last["flags"])
        data[-1].update(volume=None)
        self.assertNotIn("放量突破", technicals.timeline(data)[-1]["flags"])
        data[-1].update(adjusted=95)
        self.assertIn("跌破支撐", technicals.timeline(data)[-1]["flags"])


class ProfileTests(unittest.TestCase):
    def test_like_periods_yoy_qoq_and_no_future(self):
        facts = [point("revenue", end, value, start) for start, end, value in [
            ("2024-01-01", "2024-03-31", 10), ("2025-01-01", "2025-03-31", 20),
            ("2025-04-01", "2025-06-30", 25), ("2025-10-01", END, 40), ("2025-01-01", END, 200)]]
        facts += [point("eps", END, 80, "2025-10-01", filed="2026-01-02"),
                  point("gross_profit", "2025-06-30", 12.5, "2025-04-01"),
                  point("operating_income", "2025-06-30", 20, "2025-04-01", unit="元")]
        s = profiles.company(US, {}, facts, "2026-01-02")["series"]
        self.assertFalse(any(r["key"] in ("eps", "operating_margin") for r in s))
        sales = next(r["points"] for r in s if r["key"] == "revenue" and r["basis"] == "單季")
        self.assertEqual(sales[1]["yoy"], 100)
        self.assertEqual(sales[2]["qoq"], 25)
        self.assertNotIn("qoq", sales[-1])
        self.assertEqual(next(r for r in s if r["key"] == "gross_margin")["points"][0]["value"], 50)
        self.assertEqual(profiles.period_end("2025-Q1"), "2025-03-31")

    def test_cash_flow_and_capital(self):
        facts = [point(k, END, v, "2025-01-01") for k, v in
                 dict(operating_cash_flow=12, capex=-5, net_income=20, operating_income=30, pretax=20, tax=4).items()]
        for d in ("2024-12-31", END):
            facts += [point(k, d, v) for k, v in dict(equity=100, cash=20, debt=40).items()]
        s = profiles.company(US, {}, facts, "2026-01-02")["series"]
        m = {r["key"]: r["points"][0]["value"] for r in s}
        self.assertEqual((m["fcf"], m["roe"], m["roic"]), (7, 20, 20))

    def test_month_not_dataset_date_and_official_precedence(self):
        row = dict(date="2024-04-01", stock_id="2330", revenue=10000, revenue_year=2024, revenue_month=3)
        client = Mock()
        client.json.return_value = dict(data=[row, dict(row, stock_id="1234", revenue_year=2023)])
        monthly, ref = providers.tw_monthly({"symbol": "2330"}, client)
        self.assertEqual(monthly, [dict(period="2024-03", value=10, filed=None)])
        facts = [point("monthly_revenue", "2024-03", 15, unit="千元")]
        s = profiles.company(dict(US, market="TW"), dict(monthly=monthly, sources=[ref]), facts, END)
        self.assertEqual(s["series"][0]["points"][0]["value"], 15)
        data = {"sources": [ref], "prices": bars(1)}
        refresh.fetch(dict(US, symbol="2330", market="TW"), data, client, "monthly")
        self.assertEqual(data["monthly"], monthly)
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(data["retry"]["id"], "monthly")

    def test_etf_partial_holdings_and_tracking(self):
        rows = bars(65, "US")
        data = dict(fund=dict(index="target", holdings_evidence=dict(published=END, official=True, url="https://ssga.com/test"),
                    holdings=[dict(symbol=chr(64+i), weight=i, sector="科技" if i < 4 else None) for i in range(1, 12)],
                    flow=dict(nav=80, evidence=dict(published=END))),
                    inputs=dict(benchmark="target", benchmark_currency="USD", benchmark_basis="total_return",
                                url="https://example.org/nav", benchmark_url="https://example.org/index", currency="USD", basis="total_return", date=END,
                                tracking=[dict(date=r["date"], nav=20, index=3) for r in rows]))
        asset = dict(US, type="ETF", symbol="SPY", name="SPDR S&P 500 ETF Trust")
        p = profiles.profile(asset, data, [], rows, END)
        self.assertEqual((len(p["top"]),p["weight"],p["sectors"],p["premium"]), (10,66,{"科技":6},25))
        self.assertEqual(p["tracking"]["error"], 0)
        self.assertNotIn("dcf", p)
        for invalid in (dict(currency="TWD"), dict(benchmark="market"), dict(basis="price")):
            self.assertIsNone(profiles.profile(asset, dict(data, inputs=dict(data["inputs"], **invalid)), [], rows, END)["tracking"])
        data["fund"]["holdings_evidence"]["published"] = "2026-01-01"
        self.assertFalse(profiles.profile(asset, data, [], rows, END)["top"])

    def test_index_sourced_values_only(self):
        asset = instruments.resolve_index("^SOX")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root/"US-IDX.SOX"/"inputs.json"
            path.parent.mkdir()
            data = dict(prices=bars(5))
            doc = dict(key="US-IDX.SOX", currency="點", date=END, url="https://example.org", pe=16)
            path.write_text(json.dumps(doc))
            research_inputs.attach(root, asset, data, [])
            profile = profiles.profile(asset, data, [], data["prices"], END)
            self.assertEqual(profile["pe"], 16)
            self.assertNotIn("pe", profiles.profile(asset, data, [], data["prices"][:-1], END))


class ComparisonTests(unittest.TestCase):
    def test_supplied_series_currency_dates_and_level_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()/"inputs.json"
            doc = dict(key="US-TEST", date=END, currency="USD", url="https://example.org",
                       return_currency="USD", return_levels={"TEST": {"2025-12-30": 20, END: 22}})
            path.write_text(json.dumps(doc))
            self.assertEqual(research_inputs.read(path, "US-TEST", END, "USD")["return_levels"], doc["return_levels"])
            for change in [dict(return_currency="TWD"), dict(return_levels={"TEST": {END: 20, "2026-01-01": 21}}),
                           dict(sector_index=dict(name="industry", close={END: 20, "2025-12-30": 0}))]:
                path.write_text(json.dumps(dict(doc, **change)))
                with self.assertRaises(ValueError):
                    research_inputs.read(path, "US-TEST", END, "USD")

    def test_rebase_and_whole_group_fallback(self):
        prices = bars(4)
        prices[-1].update(close=110, adjusted=125)
        index = instruments.benchmark(US)
        b = dict(asset=US, rows=prices, index=index, source={}, bench=bars(3), benchRef={})
        w = market.price_window(prices, 3, "adjusted", {})
        levels = {s: {r["date"]: i+1 for i, r in enumerate(prices)} for s in ("TEST","IDX.GSPC","SECTOR")}
        b["inputs"] = dict(return_currency="USD", date=END, return_levels=levels, evidence={},
                           sector_index=dict(name="產業", close=levels["SECTOR"]))
        v = profiles.relative(b, [], w, [])
        self.assertEqual(v["basis"], "total_return")
        self.assertEqual(v["points"][0][1:], [100,100,100])
        self.assertEqual(v["points"][-1][1:], [200,200,200])
        del levels["IDX.GSPC"][END]
        v = profiles.relative(b, [], w, [])
        self.assertEqual(v["basis"], "close")
        self.assertAlmostEqual(v["points"][-1][1], 110)
        self.assertEqual(v["points"][0][0], prices[1]["date"])
        b["source"]["actions"] = [dict(date=END, kind="splits")]
        self.assertFalse(profiles.relative(b, [], w, [])["points"])

    def test_snapshot_selection_is_bounded_by_time_and_market(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            def save(code, stamp, price):
                folder = root/("US-"+code)/stamp
                folder.mkdir(parents=True)
                rows = bars(50)
                rows[-1].update(close=price, adjusted=price)
                report = dict(asset=dict(US,symbol=code), date=END, research=dict(data=dict(prices=rows)))
                (folder/"report.json").write_text(json.dumps(report))
                (folder/"dashboard.html").touch()
                return folder
            test = save("TEST","20260102T000000000000Z",100)
            save("PEER","20260103T000000000000Z",120)
            self.assertTrue(workspace.series(test,3,"adjusted","US-PEER")["relative"]["errors"])
            save("PEER","20260101T000000000000Z",105)
            s = workspace.series(test,3,"adjusted","US-PEER")
            self.assertEqual(s["relative"]["points"][-1][2],105)
            for invalid in ("TW-2330", "../TEST", "US-TEST"):
                with self.assertRaises(ValueError):
                    workspace.series(test,3,"adjusted",invalid)
