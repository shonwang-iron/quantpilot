"""Offline forward validation with artificial sessions and an isolated ledger."""
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.quant.tracking import monitor
from quantpilot.research import paper, sessions, tracking
from tests import test_forecast_tracking as cases


CONFIG = dict(initial=50000, fee=10, tax=30, slip=5, minimum=0, participation=10, lot=1, lag=2)


class PaperTests(unittest.TestCase):
    setUp = cases.ForwardTests.setUp
    snapshot = cases.ForwardTests.snapshot
    call = cases.ForwardTests.call
    issue = cases.ForwardTests.issue

    def view(self):
        return paper.exchange(self.root, dict(self.payload, op="view"))

    def post(self, op, **changes):
        v = self.view()
        data = dict(self.payload, op=op, confirm=True, head=v["head"], version=(v["quote"] or {}).get("version"))
        return paper.exchange(self.root, dict(data, **changes))

    def test_opt_in_immutable_and_stale_requests(self):
        self.assertIsNone(self.view()["account"])
        with self.assertRaises(ValueError):
            self.post("start", config=CONFIG, confirm=False)
        self.assertFalse(catalog.path(self.root).exists())
        start = self.post("start", config=CONFIG)
        with self.assertRaises(ValueError):
            self.post("start", config=CONFIG)
        for args in [dict(side="sell"), dict(qty=True), dict(qty=1.5), dict(qty=0), dict(note=" "),
                     dict(version="changed"), dict(forecast="unknown")]:
            with self.assertRaises(ValueError):
                self.post("order", **dict(dict(side="buy", qty=1, note="觀察"), **args))
        order = self.post("order", side="buy", qty=5, note="測試")
        with self.assertRaises(ValueError):
            self.post("note", head=start["head"], note="過期")
        with self.assertRaises(ValueError):
            self.post("order", side="buy", qty=1, note="重送")
        self.post("cancel", orderId=order["account"]["pending"]["orderId"], note="撤回")
        v = self.post("note", note="留存觀察")
        self.assertEqual(v["account"]["orders"][0]["state"], "已撤銷")
        self.assertEqual(len(v["events"]), 4)
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            for sql in ["DELETE FROM forward_log", "UPDATE forward_log SET id=id",
                        "INSERT OR REPLACE INTO forward_log SELECT * FROM forward_log LIMIT 1"]:
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(sql)

    def test_reject_quality_blocks_and_require_explicit_action_assumption(self):
        self.post("start", config=CONFIG)
        self.snapshot(121)
        path = self.root / self.payload["key"] / self.payload["stamp"] / "report.json"
        doc = json.loads(path.read_text(encoding="utf8"))
        doc["quality"] = dict(blocks=["收盤價互相矛盾"])
        path.write_text(json.dumps(doc), encoding="utf8")
        self.assertIn("互相矛盾", self.view()["warning"])
        with self.assertRaisesRegex(ValueError, "互相矛盾"):
            self.post("advance")
        doc.pop("quality")
        doc["research"]["data"]["sources"][0].pop("actions")
        path.write_text(json.dumps(doc), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "公司行動"):
            self.post("advance")
        self.assertTrue(self.post("advance", assume=True)["events"][-1]["assumed"])

    def test_no_backdating_gaps_or_late_cancel(self):
        self.post("start", config=CONFIG)
        self.now = sessions.boundary(self.rows[120]["date"], "TW", False)
        with self.assertRaises(ValueError):
            self.post("order", side="buy", qty=10, note="開盤後送出")
        self.snapshot(121)
        self.post("advance")
        o = self.post("order", side="buy", qty=10, note="收盤後")["account"]["pending"]
        self.assertEqual(o["target"], self.rows[121]["date"])
        with self.assertRaises(ValueError):
            self.post("advance")
        self.now = sessions.boundary(o["target"], "TW")
        self.assertEqual(self.view()["account"]["orders"][-1]["state"], "逾期缺價")
        with self.assertRaises(ValueError):
            self.post("cancel", orderId=o["orderId"], note="事後撤銷")
        self.snapshot(123, self.rows[:121]+self.rows[122:123])
        with self.assertRaisesRegex(ValueError, "連續"):
            self.post("advance")
        self.assertIsNotNone(self.view()["account"]["pending"])
        self.snapshot(124, self.rows[:121]+[dict(self.rows[121], open=None)]+self.rows[122:124])
        a = self.post("advance")["account"]
        self.assertEqual(a["orders"][-1]["state"], "失效")
        self.assertTrue(a["orders"][-1]["reason"])
        self.assertEqual(a["summary"]["shares"], 0)

    def test_partial_fill_sale_and_offline_replay(self):
        self.post("start", config=CONFIG)
        self.post("order", side="buy", qty=120, note="成交量限制")
        self.snapshot(121)
        self.assertEqual(self.view()["account"]["summary"]["shares"], 0)
        a = self.post("advance")["account"]
        self.assertEqual(a["summary"]["shares"], 100)
        self.assertEqual(a["orders"][0]["state"], "部分成交")
        self.assertGreater(float(a["summary"]["costs"]), 0)
        self.post("order", side="sell", qty=50, note="減碼")
        self.snapshot(122)
        b = self.post("advance")["account"]
        self.assertEqual(b["summary"]["shares"], 50)
        self.assertEqual(a["orders"][0], b["orders"][0])
        self.payload["stamp"] = None
        self.assertEqual(self.view()["account"], b)
        self.assertTrue(self.view()["warning"])

    def test_link_and_revalidate_without_changing_forecasts(self):
        initial = self.issue()
        v = self.post("start", config=CONFIG)
        self.post("order", side="buy", qty=10, note="追蹤", forecast=v["forecasts"][0]["id"])
        self.snapshot(125)
        d = self.call("settle")
        a = self.post("advance")["account"]
        self.assertEqual(a["orders"][0]["outcome"]["state"], "已結算")
        with self.assertRaises(ValueError):
            self.call("revalidate", prior=None, signature=initial["monitor"]["signature"])
        check = dict(prior=None, signature=d["monitor"]["signature"])
        r = self.call("revalidate", **check)
        first = r["validations"][0]
        self.assertFalse(first["failures"])
        self.assertEqual(len(first["verified"]), 3)
        with self.assertRaises(ValueError):
            self.call("revalidate", **check)
        with patch.object(tracking.frozen, "read", side_effect=ValueError("損毀")):
            r = self.call("revalidate", prior=first["id"], signature=check["signature"])
        self.assertEqual(len(r["validations"][-1]["failures"]), 3)
        self.assertEqual(r["validations"][0], first)
        self.assertEqual(r["entries"], d["entries"])
        self.assertEqual(self.view()["account"], a)


class MonitorTests(unittest.TestCase):
    def test_only_consecutive_complete_paired_windows_alert(self):
        entries = []
        for i in range(30):
            start = date(2024, 1, 1) + timedelta(days=i*7)
            for model, center in [("median", 1), ("linear", 2)]:
                ident = str(i)+model
                f = dict(id=ident, run=str(i), origin=start.isoformat(), target=(start+timedelta(days=7)).isoformat(),
                         key="TW-2330", assetType="股票", regime="盤整", calendar="1", unit="sessions", length=5,
                         basis="close", currency="TWD", model=model, method=model, version="1",
                         dataVersion="origin", center=center, prediction=100+center)
                actual = dict(id="s"+ident, maturity=f["target"], realized=100, actual=0, error=center,
                              dataVersion="final")
                entries.append(dict(original=f, history=[actual], state="已結算"))
        self.assertEqual(monitor.assessment(entries)["alerts"], 1)
        self.assertEqual(monitor.assessment(entries[:-2])["alerts"], 0)
        for k in ["regime", "assetType", "length", "version", "origin", "dataVersion"]:
            with patch.dict(entries[-1]["original"], {k:"different"}):
                self.assertEqual(monitor.assessment(entries)["alerts"], 0)
        entries[-1]["state"] = "逾期缺價"
        group = monitor.assessment(entries)["groups"][0]
        self.assertEqual(group["skipped"], {"逾期缺價":1})
        self.assertFalse(group["alert"])
