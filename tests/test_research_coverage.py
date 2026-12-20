"""Offline acceptance cases for source gating, interpretation and scenario inputs."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from datetime import date, timedelta
from unittest.mock import Mock, patch

from tests.session_samples import dates
from quantpilot.research import (analytics, coverage, digest, etf, feeds, funds, industry, issuers,
                                 providers, quality, refresh, report, research_inputs)

STOCK = dict(symbol="NVDA", name="NVIDIA", type="股票", currency="USD", market="US")
FUND = dict(STOCK, symbol="IVV", name="iShares Core S&P 500 ETF", type="ETF")
TW = dict(symbol="006208", name="富邦台50", market="TW", currency="TWD", type="ETF")
END = "2025-03-31"


class SourceTests(unittest.TestCase):
    def test_fund_identity_before_fetch(self):
        client = providers.Client()
        for asset in (dict(FUND, symbol="OTHER", name="SPDR something"),
                      dict(FUND, name="Vanguard ETF"), dict(TW, fund={"基金代號": "0050"})):
            self.assertIsNone(issuers.identify(asset))
            self.assertNotIn("holdings", quality.available(asset))
            with patch.object(client, "get") as get:
                funds.collect_fund(asset, client, {})
                get.assert_not_called()
        self.assertEqual(issuers.identify(TW)["issuer"], "富邦投信")
        self.assertEqual(issuers.identify(providers.resolve("IVV", client))["adapter"], "ishares")

    def test_benchmark_name_does_not_supply_total_return_data(self):
        client = providers.Client()
        data = dict(fund={}, sources=[])
        funds.collect_fund(providers.resolve("QQQ", client), client, data)
        self.assertEqual(data["fund"]["index"], "Nasdaq-100 Index")
        self.assertNotIn("holdings", data["fund"])
        self.assertIsNone(etf.benchmark_check(data["fund"], {}, END, "USD", "US")[0])

    def test_issuer_csv_market_weights_and_fee_date(self):
        csv = ('iShares Core S&P 500 ETF\nFund Holdings as of,"Mar 31, 2025"\n\n'
               'Ticker,Name,Asset Class,Notional Weight,Market Weight,Location\n'
               'AAPL,Apple,Equity,88,7.3,USA\nUSD,Cash,Cash,10,1,USA\n').encode()
        html = ('{&quot;ticker&quot;:&quot;IVV&quot;,"name":"Benchmark Index","value":"S\\u0026P 500 Index"},'
                '{"name":"Expense Ratio:","value":"0.03"}').encode()
        client = providers.Client()
        data = dict(fund={}, sources=[])
        with patch.object(client, "get", side_effect=[csv, html]):
            funds.collect_fund(FUND, client, data)
        fund = data["fund"]
        self.assertEqual(fund["count"], 1)
        self.assertEqual(fund["disclosed_weight"], 7.3)
        self.assertEqual(fund["index"], "S&P 500 Index")
        self.assertEqual(fund["profile"]["expense_pct"], .03)
        self.assertNotIn("costs", etf.analyse(FUND, data, [], {}, date.today().isoformat())["scores"])
        with patch.object(client, "get", return_value=csv.replace(b"500", b"400")):
            with self.assertRaises(ValueError):
                refresh.fetch(FUND, data, client, "holdings")
        self.assertEqual(fund["count"], 1)

    def test_supplement_requires_correct_issuer_and_no_duplicates(self):
        url = "https://www.fubon.com/example"
        values = dict(key="TW-006208", currency="TWD", issuer="富邦投信", url=url,
                      date=END, holdings=[dict(symbol="2330", weight=30)])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root/"TW-006208"/"inputs.json"
            path.parent.mkdir()
            data = {"fund": {}, "prices": [], "facts": []}
            for change in ({}, dict(issuer="元大投信"), dict(url=url.replace(".com", ".com.invalid")),
                           dict(holdings=values["holdings"]*2)):
                path.write_text(json.dumps(dict(values, **change)), encoding="utf-8")
                errors = []
                research_inputs.attach(root, TW, data, errors)
                if change:
                    self.assertTrue(errors)
                    self.assertNotIn("holdings", data["fund"])
                else:
                    self.assertFalse(errors)
                    self.assertEqual(data["fund"]["disclosed_weight"], 30)
                    self.assertFalse(data["fund"]["holdings_evidence"]["official"])

    def test_tracking_contract_for_scores_and_displays(self):
        rows = [dict(date=d, nav=1, index=2) for d in dates(61, END, "US")]
        self.assertEqual(etf.tracking(rows, END, "US")["n"], 60)
        calendar_days = [dict(date=(date.fromisoformat(END)-timedelta(days=i)).isoformat(), nav=1, index=2)
                for i in range(61)]
        base = dict(currency="USD", date=END, benchmark="Test", basis="total_return", tracking=rows,
                    benchmark_currency="USD", benchmark_basis="total_return", url="https://example.org/nav",
                    benchmark_url="https://example.org/return")
        fund = dict(index="Test")
        for change in ({}, dict(benchmark_currency=None), dict(benchmark_basis=None), dict(benchmark_url=None),
                       dict(currency="TWD"), dict(benchmark_currency="EUR"), dict(benchmark="X"),
                       dict(basis="price"), dict(benchmark_basis="price"), dict(date="2025-04-01"),
                       dict(tracking=calendar_days), dict(tracking=rows[:-1]), dict(tracking=rows+[rows[0]])):
            inputs = dict(base, **change)
            data = dict(fund=fund, inputs=inputs)
            results = etf.analyse(FUND, data, [], {}, END)
            self.assertEqual("tracking" in results["scores"], not change)
            self.assertEqual(bool(results["tracking"]), not change)
            matrix = {r["name"]: r for r in coverage.matrix(FUND, data, END, [])}
            self.assertEqual(matrix["含息追蹤基準"]["status"] == "已核對", not change)

    def test_monthly_sector_is_not_quarterly_scoring_data(self):
        def item(symbol, current, previous):
            return {"產業別": "半導體", "公司代號": symbol, "資料年月": "11402", "出表日期": "1140312",
                    "營業收入-當月營收": current, "營業收入-去年當月營收": previous}
        asset = dict(TW, symbol="2330", type="股票")
        client = Mock()
        client.json.return_value = [item("2330", 80, 50), item("1111", 40, 50), item("2222", 200, 0)]
        points = feeds.sector_data(asset, client)
        self.assertAlmostEqual(points[0]["value"], 20)
        data = dict(public_series=points)
        sector = industry.analyse(asset, data, {}, END)
        self.assertEqual(len(sector["indicators"]), 1)
        self.assertFalse(sector["series"])
        self.assertEqual(feeds.merge(points, [dict(points[0], value=10)])[0]["value"], 10)

    def test_us_production_filter(self):
        client = Mock()
        client.get.return_value = b"observation_date,value\n2025-03-01,70\n2025-04-01,.\n2199-07-01,80"
        points = feeds.sector_data(STOCK, client)
        self.assertEqual([p["value"] for p in points], [70])
        self.assertIn("IPG3344S", points[0]["url"])

    def test_permission_and_consensus_filters(self):
        client = providers.Client()
        with patch.dict(os.environ, {"FINNHUB_API_KEY": ""}), patch.object(client, "json") as get:
            matrix = coverage.matrix(STOCK, {}, END, [])
            self.assertIn("需權限", {r["mode"] for r in matrix})
            feeds.collect(dict(STOCK, symbol="TEST"), {}, client)
            get.assert_not_called()
        client = Mock()
        client.json.return_value = [dict(symbol="NVDA", period=END, strongBuy=2, buy=0, hold=0, sell=0, strongSell=1)]
        point = feeds.consensus(STOCK, client, "評級")[0]
        self.assertAlmostEqual(point["value"], 11/3)
        self.assertNotIn("token", point["url"])
        client.json.return_value = dict(symbol="NVDA", lastUpdated=END, targetMean=100)
        self.assertEqual(feeds.consensus(STOCK, client, "市場預期")[0]["value"], 100)
        client.json.return_value["symbol"] = "XX"
        with self.assertRaises(ValueError):
            feeds.consensus(STOCK, client, "市場預期")

    def test_earnings_uses_same_period_and_holding_weights(self):
        holdings = [dict(symbol=k, weight=w) for k,w in zip("ABCD", [20, 40, 10, 30])]
        data = dict(fund=dict(holdings=holdings, holdings_evidence=dict(published=END, official=True, url="https://ishares.com/h")),
                    components=[dict(symbol=k, date=END if k!="D" else "2025-01-01", weight=99,
                                     earnings=dict(growth=g, period="2024-12-31" if k!="C" else "2024-09-30"))
                                for k,g in zip("ABCD", [10, 25, 0, 12])])
        result = analytics.constituent_growth(data, END, FUND)
        self.assertEqual(result["coverage"], 60)
        self.assertEqual(result["growth"], 20)
        self.assertIsNone(analytics.constituent_growth(data, "2025-04-01", FUND))

    def test_event_categories_keep_unknown_separate(self):
        event = dict(official=True, method="來源分類", score=1)
        for changes, expected in (({}, "已確認利多"), (dict(score=-1), "已確認利空"),
                                  (dict(score=0), "中立事件"), (dict(origin="AI"), "潛在利多"),
                                  (dict(official=False, score=-1), "潛在利空"), (dict(tier="D"), "未經證實的傳聞"),
                                  (dict(score=None), "方向待核對")):
            self.assertEqual(digest.category(dict(event, **changes)), expected)

    def test_chart_context_only_includes_sourced_claims(self):
        ai = {"sections": [dict(section=5, claims=[dict(text="沒有引用"), dict(text="有引用", urls=["https://example.org"])]),
                           dict(section=11, claims=[dict(text="估值", urls=["https://example.org"])])]}
        context = report.chart_context({}, ai, END, True)
        self.assertEqual(list(context["ai"]), ["5"])
        self.assertIn("有引用", context["ai"]["5"])
