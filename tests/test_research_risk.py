"""Fixed synthetic snapshots. All portfolio and indicator checks run offline."""
import json
import math
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from unittest.mock import patch

from tests.session_samples import dates
from quantpilot.research import portfolio, providers, risk_panel, workspace, report, refresh
from quantpilot.research.instruments import resolve_index

END = date(2026, 12, 18)
DAY = END.isoformat()
STAMP = "20261218T120000000000Z"


def series(n=128, market="US"):
    rows = []
    for i, day in enumerate(dates(n, END, market)):
        value = 100+math.sin(i/5)+i/15
        rows.append(dict(date=day, adjusted=value,
                         close=value, volume=1000))
    return rows


def fixture(key, holdings=None, legacy=False):
    region, code = key.split("-")
    names = {"0050": "元大台灣50", "0056": "元大高股息", "SPY": "SPDR S&P 500 ETF Trust"}
    asset = resolve_index(code) or dict(market=region, symbol=code, name=names.get(code, code),
            type="ETF" if code in names else "股票", currency="USD" if region == "US" else "TWD")
    data = dict(prices=series(market=region))
    if holdings is not None:
        domain = "ssga.com" if region == "US" else "yuantaetfs.com"
        data["fund"] = dict(holdings=[dict(symbol=s, weight=w) for s, w in holdings],
                            holdings_evidence=dict(published=DAY, official=True, url="https://www."+domain+"/fund"))
    doc = dict(asset=asset, date=DAY, research=dict(data=data))
    if not legacy:
        doc.update(quantVersion=2, events=[], model={})
    return doc


def write(root, key, *args, **kwargs):
    path = root/key/STAMP
    path.mkdir(parents=True)
    (path/"report.json").write_text(json.dumps(fixture(key, *args, **kwargs)), encoding="utf-8")
    (path/"dashboard.html").touch()
    return path


class ExposureTests(unittest.TestCase):
    def test_tw_direct_and_multiple_funds_partial_without_rescaling(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main = write(root, "TW-2330")
            write(root, "TW-0050", [("2330", 60), ("2454", 10)])
            write(root, "TW-0056", [("2454", 5)])
            result = workspace.portfolio_view(main, ["TW-0050", "TW-0056"], [40, 40, 20])
            x = result["exposure"]
            self.assertEqual(x["rows"][0]["parts"], {"TW-2330": 40, "TW-0050": 24})
            self.assertEqual(x["rows"][1]["weight"], 5)
            self.assertEqual((x["covered"], x["unknown"], x["overlapping"]), (69, 31, 69))
            self.assertAlmostEqual(sum(c["points"] for c in result["contributions"]),
                                   result["risk"][-1]["volatility"])
            self.assertAlmostEqual(sum(c["share"] for c in result["contributions"]), 100)

    def test_us_fund_and_legacy_without_mutation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main = write(root, "US-AAPL", legacy=True)
            write(root, "US-SPY", [("AAPL", 6), ("CASH", 3)])
            raw = (main/"report.json").read_bytes()
            p = workspace.portfolio_view(main, ["US-SPY"], None)
            self.assertEqual(p["exposure"]["rows"][0]["weight"], 53)
            view = workspace.quant_view(json.loads(raw))
            self.assertTrue(view["preview"])
            self.assertEqual(len(view["indicators"]), 8)
            self.assertEqual(raw, (main/"report.json").read_bytes())

    def test_indices_are_not_stocks(self):
        with TemporaryDirectory() as tmp:
            for key in ("TW-IDX.TWII", "US-IDX.GSPC"):
                path = write(Path(tmp).resolve(), key)
                p = workspace.portfolio_view(path, [], None)
                self.assertNotIn("exposure", p)
                self.assertEqual(p["basis"], "close")
                indicators = workspace.quant_view(fixture(key))["indicators"]
                self.assertEqual(indicators[1]["status"], "不適用")
                self.assertEqual(indicators[2]["status"], "不適用")

    def test_cutoffs_source_and_bad_weights(self):
        doc = fixture("TW-0050", [("2330", 60)])
        asset, fund = doc["asset"], doc["research"]["data"]["fund"]
        source = fund["holdings_evidence"]
        for edit in (dict(official=False), dict(supplemental=True), dict(published="2026-12-19"),
                     dict(event_date="2026-12-17"), dict(url="https://yuantaetfs.com.invalid/")):
            x = dict(fund, holdings_evidence=dict(source, **edit))
            self.assertFalse(portfolio.disclosed(asset, x, DAY)[0])
        for code in ("2330", "2454"):
            x = dict(fund, holdings=fund["holdings"]+[dict(symbol=code, weight=60)])
            self.assertFalse(portfolio.disclosed(asset, x, DAY)[0])
        members = [dict(asset=fixture("TW-2330")["asset"], key="TW-2330", end=DAY),
                   dict(asset=asset, fund=fund, key="TW-0050", end="2026-12-17")]
        self.assertEqual(portfolio.lookthrough(members, [50, 50])["rows"][0]["weight"], 80)
        self.assertEqual(portfolio.lookthrough(members[::-1], [50, 50])["unknown"], 50)

    def test_hedge_and_short_history(self):
        values = [1, -1]*5
        inverse = [-x for x in values]
        self.assertIsNone(portfolio.contributions([values, inverse], [0]*10, [50, 50]))
        c = portfolio.contributions([values, inverse], [x*.5 for x in values], [75, 25])
        self.assertAlmostEqual(c[1]["share"], -50)
        m = dict(asset=fixture("TW-2330")["asset"], key="TW-2330", end=DAY, stamp=STAMP,
                 source={}, rows=series(20))
        result = portfolio.analyze([m])
        self.assertEqual(result["exposure"]["covered"], 100)
        self.assertNotIn("contributions", result)


class IndicatorTests(unittest.TestCase):
    def test_stock_eight_indicators_units_and_lookahead(self):
        doc = fixture("US-AAPL")
        data = doc["research"]["data"]
        points = [(r["date"], 30+i/10) for i, r in enumerate(series(22))]+[("2026-12-19", 999)]
        data["macro"] = {key: dict(history=points) for key in ("美國 10 年期公債殖利率", "美元兌新台幣")}
        data["facts"] = [dict(period="2026-09-30", filed="2026-12-17", unit="USD", metric=k, value=v)
                         for k, v in [("liabilities", 35), ("assets", 100)]]
        data["facts"].append(dict(data["facts"][0], filed="2026-12-19", value=999))
        events = [dict(relevant=True, tier="B", published=DAY, effective_session=DAY, url=str(i),
                       kind="政策與總體經濟" if i == 0 else "產業趨勢") for i in range(5)]
        events += [dict(events[0], tier="D"), dict(events[0], effective_session="2026-12-21")]
        model = dict(multiples=dict(pe=dict(current=25)))
        rows = risk_panel.panel(doc["asset"], data, data["prices"], model, events, DAY)
        self.assertEqual([r["kind"] for r in rows], list(portfolio.DISCLOSURES))
        self.assertTrue(all(r["value"] > 0 for r in rows[:2]))
        self.assertEqual([r["value"] for r in rows[2:5]], [25, 35, None])
        for row, expected in zip(rows[5:], [210, 7, 20]):
            self.assertAlmostEqual(row["value"], expected)
        data["facts"][0]["unit"] = "TWD"
        self.assertIsNone(risk_panel.panel(doc["asset"], data, [], model, [], DAY)[3]["value"])

    def test_report_contains_all_eight_and_conflicting_values_are_excluded(self):
        doc = fixture("US-AAPL")
        result = report.build(doc["asset"], dict(prices=[], facts=[], sources=[], events=[]), {}, [])
        rows = next(b["rows"] for section in result["sections"] for b in section["blocks"]
                    if b.get("headers", [""])[0] == "八大風險")
        self.assertEqual([r[0] for r in rows], list(portfolio.DISCLOSURES))
        data = dict(facts=[dict(period="2026-09-30", filed="2026-12-17", unit="USD", metric=key, value=value)
                           for key, value in [("assets", 80), ("assets", 100), ("liabilities", 20)]])
        panel = risk_panel.panel(doc["asset"], data, series(), dict(multiples=dict(pe=dict(current=15))),
                                [], DAY, pe_ok=False)
        self.assertIsNone(panel[2]["value"])
        self.assertIsNone(panel[3]["value"])
        self.assertIn("矛盾", panel[3]["note"])

    def test_partial_macro_refresh_preserves_other_series(self):
        client = providers.Client()
        data = {"macro": {"美國 CPI": {"value": 300, "date": "2026-11-01"}}}
        rates = b"observation_date,DGS10,DEXTAUS\n2026-12-17,4,32\n"
        with patch.object(client, "get", side_effect=[rates, OSError("offline")]):
            refresh.fetch(fixture("US-AAPL")["asset"], data, client, "macro")
        self.assertEqual(data["macro"]["美國 CPI"]["value"], 300)
        self.assertEqual(data["macro"]["美元兌新台幣"]["value"], 32)
        self.assertTrue(client.errors)

    def test_gaps_and_fund(self):
        doc = fixture("TW-0056", [("2330", 8)])
        data = doc["research"]["data"]
        rows = risk_panel.panel(doc["asset"], data, [], {}, [], DAY)
        self.assertEqual(rows[4]["value"], 8)
        self.assertEqual(rows[3]["status"], "不適用")
        self.assertTrue(all(rows[i]["status"] == "資料不足" for i in [0, 1, 5, 6, 7]))
        self.assertTrue(all(r["note"] for r in rows))
        old = {"series": dict(history=[(r["date"], 2) for r in series(60)[:25]])}
        self.assertIsNone(risk_panel.environment(old, "series", DAY, False)[0])

    def test_fred_missing_values_and_fallback(self):
        client = providers.Client()
        rates = b"observation_date,DGS10,DEXTAUS\n2026-12-17,4,32\n2026-12-18,4.1,.\n"
        cpi = b"observation_date,CPIAUCSL\n2026-11-01,302\n"
        with patch.object(client, "get", side_effect=[rates, cpi]):
            result = providers.macro_data(client)
        self.assertEqual(result["美元兌新台幣"]["date"], "2026-12-17")
        self.assertEqual(result["美國 10 年期公債殖利率"]["date"], DAY)
        with patch.object(client, "get", side_effect=[OSError(), b"date,DGS10\n2026-12-18,4\n", cpi]):
            fallback = providers.macro_data(client)
        self.assertNotIn("美元兌新台幣", fallback)
        self.assertIn("美國 10 年期公債殖利率", fallback)
