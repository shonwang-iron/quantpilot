import json
import shutil
import subprocess
import unittest

from datetime import date
from unittest.mock import Mock

from tests.session_samples import dates
from quantpilot.research import (analytics, capital, industry, quality, refresh,
                                technicals, ui_bundle, updates)


END = "2025-03-31"
ASSET = dict(symbol="2330", market="TW", currency="TWD", type="股票")
REF = dict(source="測試", url="https://example.org/series", published=END)


def rows(n):
    return [dict(date=day,
                 close=100+i, high=101+i, low=99+i, volume=10, adjusted=100+i) for i, day in enumerate(dates(n, END))]


class CapitalTests(unittest.TestCase):
    def test_dealers_and_missing_group(self):
        group = [dict(name=name, buy=buy, sell=5) for name, buy in [
            ("Foreign_Investor", 10), ("Investment_Trust", 1), ("Dealer_self", 6),
            ("Dealer_Hedging", 7), ("Foreign_Dealer_Self", 900)]]
        result = capital.net_by_group(group)
        self.assertEqual(result[capital.TOTAL], 4)
        self.assertEqual(result[capital.DEALER], 3)
        self.assertNotIn(capital.TOTAL, capital.net_by_group(group[:3]))
        self.assertFalse(capital.net_by_group(group*2))

    def test_finmind_cutoff_scope_and_retry(self):
        client = Mock()
        point = dict(stock_id="2330", date=END, ForeignInvestmentSharesRatio="15.2")
        client.json.return_value = dict(data=[point, dict(point, stock_id="1111"),
            dict(point, date="2025-04-01"), dict(point, date="2024-10-31")])
        data = dict(prices=rows(100))
        for _ in range(2):
            refresh.fetch(ASSET, data, client, "foreign_ownership")
        self.assertEqual(data["capital"]["外資持股"]["points"], {END: {"foreign": 15.2}})
        self.assertEqual(len(data["sources"]), 1)
        self.assertNotIn("token", data["sources"][0]["url"])
        self.assertEqual(data["retry"]["id"], "foreign_ownership")
        checks = quality.source_health(ASSET, data, [], END, None, [])
        self.assertEqual(next(r["date"] for r in checks if r["id"] == "foreign_ownership"), END)
        client.json.return_value = dict(data=[])
        with self.assertRaises(ValueError):
            capital.fetch(client, "2330", "融資融券", END)

    def test_balances_do_not_mix_with_net_flows(self):
        self.assertEqual(capital.parse("大戶持股", [dict(HoldingSharesLevel="1,000,001以上", percent=42),
                        dict(HoldingSharesLevel="total", percent=100)]), {"large": 42})
        self.assertEqual(capital.parse("融資融券", [dict(MarginPurchaseTodayBalance=123,
                         ShortSaleTodayBalance=0)]), {"margin": 123, "short": 0})
        self.assertEqual(capital.parse("外資持股", [dict(ForeignInvestmentSharesRatio=101)]), {})

    def test_partial_coverage_and_official_priority(self):
        prices = rows(40)
        earlier = prices[-3]["date"]
        extra = {"法人歷史": dict(points={earlier: {capital.TOTAL: -3}, END: {capital.TOTAL: 999}},
                               evidence=REF), "外資持股": dict(points={END: {"foreign": 15}})}
        official = dict(date=END, net_shares={capital.TOTAL: 10})
        flows = capital.institutions(dict(capital=extra, institutions=official), [], END)
        windows = capital.windows(prices, flows, [], extra, END)
        self.assertEqual([len(r["days"]) for r in windows.values()], [5, 21, 40])
        self.assertTrue(windows["90"]["partial"])
        w = windows["7"]
        self.assertEqual(w["summary"]["total"], dict(count=2, sum=7))
        self.assertIsNone(w["summary"]["trust"]["sum"])
        self.assertNotIn("totalSum", w["days"][-2])
        self.assertEqual(w["days"][-1]["totalSum"], 7)
        self.assertEqual(w["balances"], [dict(date=END, foreign=15)])

    def test_fund_snapshots_coverage_and_same_day_premium(self):
        asset = dict(market="US", symbol="SPY", type="ETF", currency="USD")
        ref = dict(REF, official=True, url="https://www.ssga.com/holdings")
        fund = dict(holdings=[dict(symbol="A", weight=60, region="美國")], holdings_evidence=ref,
                    flow=dict(nav=80, outstanding_units=10, net_unit_change=-1, estimated_flow=-80, evidence=REF))
        snap = capital.fund_snapshot(dict(fund=fund), END, asset)
        self.assertIsNone(snap["positions"]["hhi"])
        self.assertEqual(snap["positions"]["coverage"], 60)
        self.assertEqual(snap["fund"]["assets"], 800)
        fund["holdings"].append(dict(symbol="B", weight=40))
        complete = capital.fund_snapshot(dict(fund=fund), END, asset)
        history = capital.fund_history([dict(fund_stats=snap)], complete)
        self.assertEqual(len(history["positions"]), 1)
        self.assertAlmostEqual(history["positions"][0]["hhi"], .52)
        result = analytics.fund_view(asset, dict(fund=fund), history, rows(1), END)
        self.assertEqual(result["activity"][0]["premium"], 25)
        self.assertEqual(result["regions"], {"美國": 60})
        self.assertIsNone(analytics.fund_view(asset, dict(fund=fund), history, [], END)["activity"][0]["premium"])

    def test_tracking_only_when_index_currency_and_basis_align(self):
        tracking = [dict(date=r["date"], nav=r["close"], index=r["close"]*2) for r in rows(80)]
        levels = {"0050": {p["date"]: p["nav"] for p in tracking}, "PEER": {p["date"]: p["index"] for p in tracking}}
        inputs = dict(date=END, currency="TWD", return_currency="TWD", basis="total_return",
                      benchmark="IDX", benchmark_currency="TWD", benchmark_basis="total_return",
                      url="https://example.org/nav", benchmark_url="https://example.org/index", tracking=tracking, return_levels=levels)
        def run(**kwargs):
            data = dict(fund=dict(index="IDX"), inputs=dict(inputs, **kwargs))
            return analytics.fund_view(dict(ASSET, type="ETF", symbol="0050"), data, {}, rows(80), END)
        x = run()
        self.assertAlmostEqual(x["tracking"][-1]["error"], 0)
        self.assertIsNone(x["tracking"][59]["error"])
        self.assertAlmostEqual(x["peers"][0]["own"], x["peers"][0]["other"])
        for change in [dict(currency="USD"), dict(benchmark="X"), dict(basis="close")]:
            self.assertEqual(run(**change)["tracking"], [])


class SeriesTests(unittest.TestCase):
    def test_causal_ranges_missing_bars_and_volume(self):
        sample = rows(65)
        line = technicals.timeline(sample)
        self.assertEqual(line[:-1], technicals.timeline(sample[:-1]))
        self.assertNotIn("atr", line[13])
        self.assertAlmostEqual(line[14]["atr"], 2)
        self.assertNotIn("adx", line[26])
        self.assertEqual(line[27]["adx"], 100)
        self.assertTrue(line[-1]["upper"] > line[-1]["ema20"] > line[-1]["lower"])
        self.assertEqual(line[-1]["obv"], 640)
        self.assertTrue(0 < line[8]["d"] < line[8]["k"] < 100)
        sample[-2].update(volume=None, high=None)
        last = technicals.timeline(sample)[-1]
        self.assertFalse({"k","d","adx","atr"}.intersection(last))
        self.assertEqual(last["obv"], 0)

    def test_month_end_and_missing_month(self):
        data = [dict(date=d, adjusted=v, close=100) for d, v in
                [("2024-12-31",100), ("2025-01-02",108), ("2025-01-31",110), ("2025-03-04",120)]]
        result = analytics.calendar_returns(data)
        self.assertEqual(len(result["monthly"]), 1)
        self.assertAlmostEqual(result["monthly"][0]["value"], 10)
        self.assertFalse(result["yearly"])
        self.assertEqual(analytics.calendar_returns(data, True)["monthly"][0]["value"], 0)
        self.assertAlmostEqual(analytics.calendar_returns(data[:3])["yearly"][0]["value"], 10)

    def test_indicator_contract_and_paired_changes(self):
        key = "TW-2330"
        docs = dict(key=key, sector="測試", indicators=[
            dict(metric=metric, name=metric, period=f"2024-{i:02}-01", unit="億元", date=END, value=i*i*m,
                 source="測試", url=REF["url"], note="季節性未調整")
            for metric, m in [("供給", 1), ("需求", -1)] for i in range(1, 9)])
        industry.validate(docs, key, END)
        s = analytics.indicators(docs, {}, END)
        self.assertAlmostEqual(analytics.relations(s)[0]["value"], -1)
        s[0]["points"].pop(2)
        self.assertIsNone(analytics.relations(s)[0]["value"])
        row = docs["indicators"][0]
        for change in (dict(date="2030-01-01"), dict(note=""), dict(value=float("nan")),
                       dict(metric="年費率", value=101, unit="%"), dict(url="javascript:alert(1)")):
            with self.assertRaises(ValueError):
                industry.validate(dict(docs, indicators=[dict(row, **change)]), key, END)

    def test_release_history_matches_service_and_preserves_early_updates(self):
        releases = ui_bundle.RELEASES
        self.assertEqual(releases[0]["version"], ui_bundle.VERSION)
        numbered = [updates.version_key(r["version"]) for r in releases if r["version"]]
        self.assertEqual(numbered, sorted(set(numbered), reverse=True))
        self.assertTrue({updates.version_key(f"1.{i}.0") for i in range(1, 16)}.issubset(numbered))
        self.assertEqual([r["pr"] for r in releases if not r["version"]], [6, 5])
        self.assertTrue(set(range(5, 21)).issubset({r["pr"] for r in releases}))
        for entry in releases:
            self.assertTrue(entry["title"] and entry["features"])
            self.assertTrue(all(text for text, _ in entry["features"]))
            if entry["pr"]:
                date.fromisoformat(entry["merged"])

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_release_search_and_guide_keys(self):
        script = (ui_bundle.ASSETS/"guide.js").read_text(encoding="utf8")
        check = """
const assert=require("node:assert/strict");
for(const entry of releases){
  assert.ok(matchesRelease(entry,""));
  for(const [,key] of entry.features){
    if(key!==null)assert.ok(guideTopics.some(t=>t.key===key),key);
  }
}
const found=q=>releases.filter(r=>matchesRelease(r,q)).map(r=>r.pr);
for(const query of ["V1.14.0","1.14","phase 24","Phase 23～24","PR #20","＃２０","ETF 穿透"]){
  assert.deepEqual(found(query),[20]);
}
assert.deepEqual(found("v1.1"),[7]);
const beta={...releases[0],version:"2.0.0.beta.10",phases:[]};
for(const q of ["v2.0","2.0.0","V2.0.0.BETA.10"])assert.ok(matchesRelease(beta,q));
assert.ok(!matchesRelease(beta,"v2.0.0.beta.1"));
assert.deepEqual(found("Phase 10"),[11]);
assert.deepEqual(found("Phase 10.5"),[12]);
assert.deepEqual(found("PR #5"),[5]);
assert.deepEqual(found("沒有此項更新"),[]);
"""
        script += "\nconst releases="+json.dumps(ui_bundle.RELEASES)+";\n"+check
        subprocess.run(["node", "-"], input=script.encode("utf8"), check=True, timeout=15)

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_guide_topics_and_destinations(self):
        code = (ui_bundle.ASSETS/"guide.js").read_text(encoding="utf8")
        desk = (ui_bundle.ASSETS/"desk.js").read_text(encoding="utf8")
        self.assertNotIn("request(", code)
        check = """
const assert=require("node:assert/strict");
const $=()=>({value:"TW-2330"});
const topic=key=>guideTopics.find(t=>t.key===key);
assert.equal(new Set(guideTopics.map(t=>t.key)).size,guideTopics.length);
for(const t of guideTopics){
  assert.ok(t.summary && t.note && t.steps.length && t.search.includes(t.title.toLowerCase()));
  if(t.target || !t.id)assert.ok(guideDestination(t).launch);
}
for(const page of Object.keys(pages))assert.ok(topic(page));
assert.ok(guideDestination(topic("start")).launch);
reportItems.push({key:"TW-2330",latest:{type:"股票"}});
assert.ok(guideDestination(topic("ETF 結構")).launch);
reportItems.push({key:"TW-0050",latest:{type:"ETF"}});
assert.equal(guideDestination(topic("ETF 結構")).target,"#instrument");
reportItems[0].latest.type="ETF";
for(const page of Object.keys(pages))assert.equal(guideDestination(topic(page)).page,page);
for(const t of guideTopics.filter(t=>!t.id)){
  assert.equal(guideDestination(t).study,t.title);
}
"""
        subprocess.run(["node", "-"], input=(desk+"\nlet reportItems=[];\n"+code+check).encode("utf8"),
                       check=True, timeout=15)

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_scenario_math_and_no_writes(self):
        code = (ui_bundle.ASSETS/"scenario.js").read_text(encoding="utf8")
        self.assertNotIn("request(", code)
        check = """
const assert=require('node:assert/strict');
const p={annual:10,tilt:4,concentration:50,tracking:-1,fee:1,fx:5,repricing:0};
assert.ok(Math.abs(scenarioFactor(p,true)-1.155)<1e-10);
const path=scenarioPath(100,scenarioFactor(p,false),20,12);
assert.equal(path.length,13);
assert.equal(path[0].low,100);
assert.ok(Math.abs(path[12].center-110)<1e-8);
assert.ok(path[12].low<110&&path[12].high>110);
assert.equal(scenarioPath(100,1,0,36)[36].high,100);
assert.ok(Math.abs(revenueValue(100,10,20,15,12)-330)<1e-8);
assert.ok(Number.isNaN(revenueValue(100,10,-1,15,12)));
assert.ok(Number.isNaN(revenueValue(100,-100,5,15,12)));
assert.ok(Math.abs(scenarioFactor({...p,coverage:25,earnings:18},true)-1.176)<1e-10);
assert.equal(scenarioFactor({...p,coverage:0,earnings:NaN},true),scenarioFactor(p,true));
"""
        subprocess.run(["node", "-"], input=(code+check).encode("utf8"), check=True, timeout=15)
