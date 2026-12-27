"""Offline exercises cannot issue a forecast, create a run or change an account."""
import json
import unittest

from quantpilot.quant.strategies import LABELS
from quantpilot.quant.strategies.technical import Indicator
from quantpilot.research import academy
from tests import test_research_ui as web


class AcademyTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post
    path = "/api/academy"

    def exercise(self, **params):
        status, raw = self.post(self.path,params)
        self.assertEqual(status,200,raw)
        return json.loads(raw)

    def test_indicator_parity_and_warmup(self):
        short = self.exercise(op="indicators",count=3)
        self.assertFalse(any(short["values"].values()))
        for trend,n in ((True,14),(False,6)):
            case = self.exercise(op="indicators",trend=trend,period=n)
            for name in ("ma","rsi","macd","bands","momentum"):
                engine = Indicator(name,dict(fast=n//2,slow=n,signalDays=3,rsiDays=n,
                                             bandDays=n,bandWidth=2,lookback=n,skip=0))
                for price in case["prices"]:
                    expected = engine.push(price,None)
                self.assertEqual(case["values"][name],expected)

    def test_all_strategies_order_trace_no_storage(self):
        before = set(self.root.rglob("*"))
        self.assertEqual(len(LABELS),15)
        for key in LABELS:
            with self.subTest(strategy=key):
                doc = self.exercise(op="practice",strategy=key)
                self.assertTrue(doc["fills"])
                signals = {r["id"]:r for r in doc["orders"]}
                for row in doc["fills"]:
                    order = signals[row["order"]]
                    self.assertLess(order["signal"],row["date"])
                    self.assertTrue(order["reason"])
                    self.assertEqual(order["filled"],row["qty"])
        dry = self.exercise(op="practice",strategy="drip",volume=0)
        self.assertFalse(dry["fills"])
        self.assertTrue(dry["orders"][0]["constraint"])
        self.assertEqual(before,set(self.root.rglob("*")))

    def test_token_bounds_and_unknown_operations(self):
        self.assertEqual(self.request("POST",self.path,{"op":"practice"})[0],403)
        for params in (dict(op="issue"),dict(op="evidence",key="../",stamp="bad"),
                       dict(op="indicators",period=False),dict(op="indicators",count=121),
                       dict(op="practice",strategy="hold",slip=-1),
                       dict(op="practice",strategy="hold",allocation=101),
                       dict(op="practice",strategy="unknown")):
            self.assertEqual(self.post(self.path,params)[0],400)

    def test_exact_snapshot_only_and_no_future_sources(self):
        key = "TW-2330"
        stamp = "20251218T210000000000Z"
        folder = self.root/key/stamp
        folder.mkdir(parents=True)
        (folder/"dashboard.html").touch()
        path = folder/"report.json"
        for kind in ("ETF","股票"):
            asset = dict(symbol="2330",market="TW",currency="TWD",type=kind)
            rows = [dict(metric="eps",filed=d,evidence=dict(url="https://www.twse.com.tw/"+d))
                    for d in ("2025-12-01","2026-02-02")]
            report = dict(asset=asset,date="2025-12-18",research=dict(data=dict(facts=rows)))
            raw = json.dumps(report).encode()
            path.write_bytes(raw)
            evidence = self.exercise(op="evidence",key=key,stamp=stamp)
            self.assertEqual(evidence["type"],kind)
            self.assertEqual(evidence["stamp"],stamp)
            self.assertEqual([r["date"] for r in evidence["sources"]],["2025-12-01"])
            self.assertEqual(path.read_bytes(),raw)
            self.assertIsNone(evidence["bar"])
