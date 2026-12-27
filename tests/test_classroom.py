"""Practice must never write to research storage or include hidden values in responses."""
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from quantpilot.research import academy_cases as cases, academy_tutor as tutor
from tests import test_research_ui as web


class ClassroomTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post
    path = "/api/academy"

    def ask(self, code=200, **args):
        status, text = self.post(self.path, args)
        self.assertEqual(status, code, text)
        return json.loads(text)

    def test_vintages_and_locked_grades(self):
        for key in cases.MACRO:
            first = self.ask(op="macro", name=key)
            self.assertNotIn("revision", first)
            self.assertNotIn("why", first)
            self.assertNotIn("2026", json.dumps(first))
            answer = "高於" if first["actual"] > first["expected"] else (
                "等於" if first["actual"] == first["expected"] else "低於")
            self.ask(400, op="grade", ticket=first["ticket"], choice="其他")
            result = self.ask(op="grade", ticket=first["ticket"], choice=answer)
            self.assertTrue(result["correct"])
            if key in ("cpi", "pmi"):
                self.assertNotEqual(first["actual"], result["revision"]["actual"])
            self.ask(400, op="grade", ticket=first["ticket"], choice=answer)
        self.ask(400, op="macro", name="unknown")

    def test_step_is_one_use_and_requires_a_decision(self):
        before = set(self.root.rglob("*"))
        self.assertEqual(self.ask(op="runs"), [])
        doc = self.ask(op="start", run="demo")
        self.assertEqual(len(doc["bars"]), 12)
        req = dict(op="step", ticket=doc["ticket"], choice="看多", reason="突破", risk="量縮")
        for bad in [req, dict(req, invalid=" "), dict(req, invalid="字"*201), dict(req, choice="")]:
            self.ask(400, **bad)
        req["invalid"] = "跌破前低"
        next_doc = self.ask(**req)
        self.assertEqual(next_doc["bars"][:-1], doc["bars"])
        self.assertEqual(next_doc["excess"], 0)
        self.ask(400, **req)
        for i in range(7):
            next_doc = self.ask(op="step", choice="觀望", ticket=next_doc["ticket"])
            self.assertEqual(len(next_doc["bars"]), 14+i)
            self.assertEqual(next_doc["finished"], i == 6)
        self.ask(400, op="step", choice="觀望", ticket=next_doc["ticket"])
        self.assertEqual(before, set(self.root.rglob("*")))

    def test_historical_allowlist_and_equal_prefix(self):
        rows = [dict(date=f"2025-02-{i:02d}", open=100, high=101, low=99, close=100,
                     volume=None, adjusted=77777, earnings="future") for i in range(1, 21)]
        report = dict(config=dict(key="TW-2330"), periodEnd=rows[-1]["date"], bars=rows,
                      experiment=dict(released="secret"), events=["tomorrow"])
        with patch.object(cases.backtests, "saved", return_value=report) as read:
            def begin():
                doc = self.ask(op="start", run="a"*32)
                self.assertEqual(read.call_args.args[1], "teaching")
                return doc.pop("ticket"), doc

            _, original = begin()
            rows[12].update(high=90001, close=90000)
            ticket, changed = begin()
            self.assertEqual(original, changed)
            self.assertEqual(set(changed), {"bars", "finished", "currency", "name"})
            self.assertEqual(set(changed["bars"][0]), {"open","close","low","high","date","volume"})
            self.assertNotIn("90000", json.dumps(changed))
            preview = self.ask(op="tutor-preview", ticket=ticket)
            self.assertIn("缺漏", preview["local"])
            self.assertNotIn("90000", preview["body"])
            step = self.ask(op="step", ticket=ticket, choice="觀望")
            self.assertEqual(step["bars"][-1]["close"], 90000)
            self.assertEqual(step["strategy"], 0)
            self.assertEqual(step["excess"], -step["baseline"])
            report["periodEnd"] = rows[11]["date"]
            self.ask(400, op="start", run="a"*32)
        self.ask(400, op="start", run="../data")

    def test_expiry_and_csrf(self):
        self.assertEqual(self.request("POST", self.path, {"op":"start","run":"demo"})[0], 403)
        doc = self.ask(op="start", run="demo")
        self.ask(400, op="grade", ticket=doc["ticket"], choice="高於")
        with patch.object(cases.time, "monotonic", return_value=10**12):
            self.ask(400, op="step", ticket=doc["ticket"], choice="觀望")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fake-private-key"})
    @patch.object(tutor.urllib.request, "build_opener")
    def test_tutor_only_sends_exact_preview_once(self, opener):
        doc = self.ask(op="start", run="demo")
        p = self.ask(op="tutor-preview", ticket=doc["ticket"], content="private journal")
        self.assertNotIn("private", p["body"])
        payload = json.loads(p["body"])
        self.assertFalse(payload["store"])
        self.assertEqual(json.loads(payload["input"][1]["content"])["bars"], doc["bars"][-2:])
        self.assertEqual(hashlib.sha256(p["body"].encode()).hexdigest(), p["fingerprint"])
        req = dict(op="tutor-send", ticket=p["ticket"], consent=True, fingerprint=p["fingerprint"])
        self.ask(400, **dict(req, consent=1))
        self.ask(400, **dict(req, body="edited"))
        opener.assert_not_called()
        answer = dict(status="completed", output=[dict(type="message", content=[
            dict(type="output_text", text="[教材] 實體連接開收。[圖表] 比較前收。")])])
        opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(answer).encode()
        response = self.ask(**req)
        self.assertEqual(response["fingerprint"], p["fingerprint"])
        sent = opener.return_value.open.call_args.args[0]
        self.assertEqual(sent.full_url, tutor.ENDPOINT)
        self.assertEqual(sent.data.decode(), p["body"])
        self.ask(400, **req)
        opener.assert_called_once()

    @patch.object(tutor.urllib.request, "build_opener")
    def test_advanced_or_changed_preview_and_missing_credentials(self, opener):
        doc = self.ask(op="start", run="demo")
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            for mode in ("offline", "altered", "advanced"):
                p = self.ask(op="tutor-preview", ticket=doc["ticket"])
                self.assertFalse(p["available"])
                if mode == "advanced":
                    self.ask(op="step", choice="觀望", ticket=doc["ticket"])
                self.ask(400, op="tutor-send", ticket=p["ticket"], consent=True,
                         fingerprint="bad" if mode == "altered" else p["fingerprint"])
        opener.assert_not_called()
