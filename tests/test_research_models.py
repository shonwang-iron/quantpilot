import json
import tempfile
import unittest

from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from tests.session_samples import dates
from quantpilot.research import (analysis, cli, etf, forecast, funds, providers, quality, report,
                                research_inputs, valuation, workspace)

ASSET = dict(symbol="2330", market="TW", name="測試公司", currency="TWD", type="股票")
FUND = dict(ASSET, type="ETF", symbol="0056", name="元大高股息")
TODAY = date.fromisoformat(dates(1, date.today())[0])


def rows(n=600):
    return [dict(date=day, close=100+i/100,
                 adjusted=100+i/100, volume=500000) for i, day in enumerate(dates(n, TODAY))]


def fact(metric, amount, year, unit="元", instant=False):
    r = dict(metric=metric, value=amount, period=f"{year}-12-31", filed=f"{year}-12-31", unit=unit,
             evidence={"url": "https://example.org/test", "source": "測試"})
    if not instant:
        r["start"] = f"{year}-01-01"
    return r


def statements():
    facts = []
    for y in range(TODAY.year-6, TODAY.year):
        scale = 1.1**(y-TODAY.year+1)
        for metric, value in dict(revenue=200, operating_income=40, net_income=30, interest=4,
                                  pretax=36, tax=9, operating_cash_flow=45, capex=-15, da=10).items():
            facts.append(fact(metric, value*scale, y))
        facts.append(fact("eps", 3*scale, y, "元/股"))
        for k, v in dict(assets=200, equity=100, debt=60, cash=10, current_assets=45,
                         current_liabilities=30, shares=10).items():
            facts.append(fact(k, v, y, "shares" if k=="shares" else "元", True))
    return facts


def sample():
    return dict(prices=rows(), facts=statements(), events=[], sources=[],
                multiples=[dict(date=f"{TODAY.year-1}-{m:02}-10", pe=10+m, pb=m/4) for m in range(1,13)])


class StockTests(unittest.TestCase):
    def test_growth_quality_valuation_and_discounting(self):
        result = report.build(ASSET, sample(), None, [])
        m = result["model"]
        metrics = {x["name"]: x["value"] for x in m["metrics"]}
        self.assertAlmostEqual(metrics["ROE"], 30)
        self.assertAlmostEqual(metrics["ROA"], 15)
        self.assertAlmostEqual(metrics["ROIC"], 20)
        self.assertAlmostEqual(metrics["盈餘現金轉換率"], 150)
        self.assertAlmostEqual(metrics["自由現金流 5 年 CAGR"], 10)
        self.assertAlmostEqual(metrics["EPS 3 年 CAGR"], 10)
        self.assertEqual(m["dcf"]["cash"], 3)
        self.assertEqual(m["multiples"]["pe"]["n"], 12)
        self.assertEqual(m["multiples"]["pe"]["percentile"], 100)
        self.assertEqual(result["rating"]["items"]["valuation"]["score"], 0)
        self.assertTrue(result["model"]["scores"]["financial"]["score"])
        self.assertAlmostEqual(valuation.discounted(10,0,10,0), 100)
        with self.assertRaises(ValueError):
            valuation.discounted(10,5,2,2)

    def test_missing_data_and_financial_sector(self):
        result = report.build(dict(ASSET, sector="金融保險業"), sample(), None, [])
        self.assertIsNone(result["model"]["dcf"])
        self.assertNotIn("financial", result["model"]["scores"])
        self.assertFalse(any("EPS ×" in g["method"] for g in result["alternatives"]))
        self.assertIsNone(valuation.growth({"2020-01-01": -1, "2023-01-01": 5}, 3))

    def test_no_future_or_wrong_units_or_gapped_eps(self):
        facts = [fact("eps", 9, 2021, "USD/shares"), dict(fact("eps", 7, 2022, "元/股"), filed="2025-04-01")]
        for end, start in [("03-31","01-01"), ("06-30","04-01"), ("12-31","10-01")]:
            facts.append(dict(fact("eps",2,2023,"元/股"), period="2023-"+end,start="2023-"+start))
        self.assertEqual(valuation.years(facts,"TW","2024-01-01")[2], {})
        buckets = valuation.distributions({"multiples":[dict(date="2020-01-01",pe=20),
                             dict(date="2020-01-15",pe=12),dict(date="2020-02-15",pe=2)]}, [],
                             {"pe":10}, "2020-02-20")
        self.assertEqual(buckets["pe"]["points"], [("2020-01-15",12)])
        self.assertNotIn("percentile", buckets["pe"])

    def test_multiples_do_not_cancel(self):
        a,b = [analysis.valuation_stress(100,pe)[3]["bands"][1] for pe in (10,40)]
        self.assertNotEqual(a["low_price"],b["low_price"])
        result = report.build(ASSET,sample(),None,[])
        self.assertEqual([g["months"] for g in result["scenarios"]],list(analysis.HORIZONS))
        self.assertIn("EPS",result["scenarios"][3]["method"])
        self.assertAlmostEqual(result["model"]["salesBasis"]["perShare"], 20)
        self.assertAlmostEqual(result["model"]["salesBasis"]["margin"], 15)
        self.assertAlmostEqual(result["snapshot"]["earnings"]["growth"], 10)

    def test_inputs_are_bounded_and_dated(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp).resolve()/"inputs.json"
            obj = dict(key="TW-2330",currency="TWD",date="2022-12-01",url="https://example.org",discount_pct=8)
            file.write_text(json.dumps(obj))
            self.assertEqual(research_inputs.read(file,"TW-2330","2023-01-01","TWD")["discount_pct"],8)
            for update in [dict(growth_pct=999),dict(date="2024-01-01"),dict(discount_pct=2),dict(url="bad"),
                           dict(tracking=[{}]), dict(currency="USD")]:
                file.write_text(json.dumps(dict(obj,**update)))
                with self.assertRaises(ValueError):
                    research_inputs.read(file,"TW-2330","2023-01-01","TWD")


class ETFTests(unittest.TestCase):
    def test_realistic_chinese_fields_and_nav_date(self):
        client = Mock()
        text = "公告日期：|2025/02/04|已發行受益權單位總數|20,000|與前日已發行單位差異數|50|2025/02/03|每受益權單位淨資產價值(元)|NTD 50"
        client.get.return_value = text.replace("|","<br>").encode()
        flow = funds.yuanta_flow(client, "0056")
        self.assertEqual(flow["estimated_flow"],2500)
        self.assertEqual(flow["evidence"]["published"],"2025-02-03")
        self.assertIn("0056",client.get.call_args.args[0])
        self.assertIn("holdings",quality.available(FUND))

    def test_no_inferred_portfolio_or_broad_index_tracking(self):
        data = dict(fund=dict(holdings=[dict(symbol="A",weight=45)], index="目標",
                              holdings_evidence=dict(published=TODAY.isoformat())),
                    prices=rows(), benchmark=rows(), facts=[])
        res = report.build(FUND,data,None,[])
        self.assertFalse(res["model"]["complete"])
        self.assertEqual(sum(res["rating"]["weights"].values()),100)
        self.assertEqual(len(res["rating"]["items"]),9)
        self.assertNotIn("technical",res["rating"]["items"])
        for k in ("diversity","tracking","costs"):
            self.assertIsNone(res["rating"]["items"][k]["score"])
        self.assertIsNone(res["rating"]["total"])

    def test_full_holdings_and_matched_tracking(self):
        prices = rows(65)
        paired = [dict(date=r["date"],nav=r["close"],index=2*r["close"]) for r in prices]
        ref = dict(published=TODAY.isoformat(), event_date=TODAY.isoformat(),
                   url="https://www.yuantaetfs.com/test", official=True)
        data = dict(fund=dict(index="目標", holdings=[dict(symbol=k,weight=50) for k in ("2330", "2454")],
                              holdings_evidence=ref, profile=dict(expense_pct=.25, evidence=ref)),
                    inputs=dict(tracking=paired, benchmark="目標", date=TODAY.isoformat(),
                                currency="TWD", basis="total_return", evidence=ref, benchmark_currency="TWD",
                                benchmark_basis="total_return", benchmark_url="https://example.org/index"))
        m = etf.analyse(FUND, data, prices, {}, TODAY.isoformat())
        self.assertAlmostEqual(m["tracking"]["error"],0)
        self.assertAlmostEqual(m["scores"]["costs"]["score"],75)
        self.assertAlmostEqual(next(x["value"] for x in m["metrics"] if x["name"]=="有效持股數"),2)
        self.assertIsNone(etf.tracking(paired+[paired[0]],TODAY.isoformat()))
        data["inputs"]["benchmark"]="其他"
        self.assertIsNone(etf.analyse(FUND,data,prices,{},TODAY.isoformat())["tracking"])

    def test_component_coverage(self):
        data = dict(components=[dict(weight=89, forecasts={"12":[[-30,-20],[-5,5],[10,20]]})])
        self.assertFalse(forecast.constituent_models(data))
        data["components"][0]["weight"]=95
        self.assertEqual(forecast.constituent_models(data)[0]["bands"][1]["high_return"],5)


class ForecastTests(unittest.TestCase):
    def test_partial_ai_does_not_drop_other_horizons(self):
        ai = dict(scenarios=[dict(case=k,months=12,low_return=x,high_return=x+5,
                   assumptions="假設", rationale="測試",weight=None) for k,x in zip(forecast.CASES,(-20,0,20))])
        out = report.build(ASSET,dict(prices=rows(1800)),ai,[])
        self.assertEqual([g["months"] for g in out["scenarios"]],list(analysis.HORIZONS))
        self.assertIn("AI",out["scenarios"][3]["method"])
        self.assertNotIn("validation",out["scenarios"][3])
        ai["scenarios"][0].update(low_return=40,high_return=50)
        self.assertFalse(report.ai_scenarios(ai,100))

    def test_deterministic_resampling_and_risk(self):
        prices = rows()
        self.assertEqual(forecast.bootstrap(prices,50),forecast.bootstrap(prices,50))
        self.assertFalse(forecast.bootstrap(prices[:200]))
        self.assertAlmostEqual(forecast.risk(prices,prices)["beta"],1)
        risk = forecast.risk(prices[:-1]+[dict(prices[-1],adjusted=80)],[])
        self.assertIsNone(risk["recovery"])
        self.assertLess(risk["drawdown"],0)
        self.assertGreaterEqual(risk["cvar"],risk["var"])

    def test_validation_metrics_and_flat_benchmark(self):
        result = analysis.validation([(2,4,0,3),(-1,-1,-2,5)])
        self.assertAlmostEqual(result["mae_pct"],1)
        self.assertAlmostEqual(result["rmse_pct"],2**.5)
        self.assertAlmostEqual(result["flat_mae_pct"],2.5)
        self.assertEqual(result["direction"],1)
        self.assertEqual(result["coverage"],.5)
        self.assertEqual(result["width_pct"],5)

    def test_first_only_and_actual_frozen_until_maturity(self):
        prices = rows(23)
        group = dict(method="demo",months=1,center=3,basis="close",
                     bands=[dict(low_return=-5),{},dict(high_return=5)])
        issued = prices[0]["date"]
        log,perf = forecast.monitor([], [group], prices[:1], issued)
        log,_ = forecast.monitor(log, [dict(group,center=10)], prices[:1], issued)
        self.assertEqual(len(log),1)
        self.assertEqual(log[0]["center"],3)
        self.assertEqual(forecast.monitor(log,[],prices[:21],TODAY.isoformat())[1]["pending"],1)
        closed,perf = forecast.monitor(log,[],prices,TODAY.isoformat())
        self.assertAlmostEqual(perf["recent"][0]["actual"],.21)
        self.assertNotIn("actual",log[0])
        prices[21]["close"]=200
        self.assertEqual(forecast.monitor(closed,[],prices,TODAY.isoformat())[0],closed)
        prices[0]["close"]=50
        self.assertEqual(forecast.monitor(log,[],prices,TODAY.isoformat())[1]["excluded"],1)

    def test_cli_persists_and_summary_renders(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli,"resolve",return_value=ASSET), \
                patch.object(cli,"collect",return_value=sample()), patch("builtins.print"):
            root = Path(tmp).resolve()
            for _ in range(2):
                cli.run("2330",root,no_ai=True)
            state = cli.read_json(root/"TW-2330"/"state.json",{})
            latest = sorted((root/"TW-2330").glob("*/report.json"))[-1]
            payload = cli.read_json(latest,{})
            self.assertNotIn("_forecast_log",payload)
            self.assertEqual(len(state["forecast_log"]),len(payload["alternatives"]))
            self.assertTrue(workspace.summary(latest.parent)["performance"]["pending"])
            self.assertEqual(len(payload["sections"]),16)
            self.assertEqual(len(payload["charts"]),13)
