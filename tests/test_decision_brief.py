"""Synthetic-only decision, evidence, and local thesis review tests."""
from datetime import date
import json
import os
import unittest
from unittest.mock import patch

from quantpilot.research import ai, cli, decision, digest, manual, providers
from tests import test_event_studies as events, test_research as fixtures, test_research_ui as web

KEY = "TW-2330"
URL = "https://data.sec.gov/fixture"
SECOND = "https://www.twse.com.tw/fixture"


def make_review(root, complete=True):
    sources = [providers.evidence("合成來源", u, "來源") for u in (URL, SECOND)]
    claim = dict(text="同版論據", classification="AI 分析推論", urls=[URL])
    research = dict(thesis="測試草案", sections=[dict(section=16, claims=[claim])],
                    sources=sources, invalidation=["假設失效"], events=[])
    review = dict(title="合成重大事件", findings="查證結果",
                  urls=[URL, SECOND if complete else "https://www.sec.gov/duplicate"])
    data = dict(prices=fixtures.prices(300), facts=[], events=[], sources=[])
    path = root / KEY / "state.json"
    cli.save_json(path, dict(formal_thesis="原論點", open_l3=[review["title"]]))
    with patch.dict(os.environ, OPENAI_API_KEY="synthetic"), \
            patch.object(cli, "resolve", return_value=fixtures.ASSET), \
            patch.object(cli, "collect", return_value=data), \
            patch.object(ai, "research", side_effect=[research, dict(reviews=[review], sources=sources)]) as model:
        cli.run("2330", root)
        assert model.call_args.kwargs["review"] == [review["title"]]
    proposal = cli.read_json(path, {})["pending"]
    return dict(key=KEY, stamp=proposal["stamp"], id=proposal["id"],
                fingerprint=proposal["fingerprint"], confirm=True)


class ReviewTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post

    def view(self, row):
        code, data = self.request("GET", "/api/decision/"+KEY+"/"+row["stamp"])
        self.assertEqual(code, 200, data)
        return json.loads(data)

    def state(self):
        return cli.read_json(self.root / KEY / "state.json", {})

    def test_confirm_once_after_verifying_sources(self):
        row = make_review(self.root)
        doc = self.view(row)
        self.assertTrue(doc["gate"]["ready"])
        self.assertEqual(doc["gate"]["events"][0]["domains"], ["sec.gov", "twse.com.tw"])
        claim = next(c for c in doc["cards"] if c["value"] == "同版論據")
        self.assertEqual((claim["urls"],claim["section"]), ([URL],14))
        self.assertEqual(doc["formal"], "原論點")
        for override in (dict(confirm=False), dict(fingerprint="other"), dict(stamp="old"), dict(id="wrong")):
            self.assertEqual(self.post("/api/approve",dict(row,**override))[0],400)
        self.assertEqual(self.state()["formal_thesis"], "原論點")
        self.assertEqual(self.post("/api/approve",dict(row,note="已查核"))[0],200)
        self.assertEqual(self.state()["formal_thesis"], "測試草案")
        self.assertEqual(self.view(row)["log"][0]["note"], "已查核")
        self.assertNotIn("open_l3", self.state())
        self.assertEqual(self.post("/api/approve",row)[0],400)

    def test_return_keeps_l3_and_manual_cannot_promote(self):
        row = make_review(self.root, False)
        folder = self.root / KEY / row["stamp"]
        original = self.state()
        params = dict(key=KEY,stamp=folder.name)
        preview = manual.exchange(folder,params)
        manual.exchange(folder,dict(params,digest=preview["digest"],answer="直接確認",source="測試"),save=True)
        self.assertEqual(self.state(), original)
        doc = self.view(row)
        self.assertEqual(doc["manual"][0]["text"], "直接確認")
        self.assertFalse(doc["gate"]["ready"])
        self.assertEqual(self.post("/api/approve",row)[0],400)
        self.assertEqual(self.post("/api/thesis/return",row)[0],400)
        self.assertEqual(self.post("/api/thesis/return",dict(row,note="需要另一來源"))[0],200)
        saved = self.state()
        self.assertEqual(saved["open_l3"],original["open_l3"])
        self.assertEqual(saved["formal_thesis"],"原論點")
        self.assertNotIn("pending",saved)
        self.assertEqual(saved["returns"][0]["note"],"需要另一來源")

    def test_changed_report_and_historical_snapshot_are_read_only(self):
        row = make_review(self.root)
        folder = self.root / KEY / row["stamp"]
        file = folder/"report.json"
        content = file.read_bytes()
        file.write_bytes(content+b" ")
        self.assertFalse(self.view(row)["gate"]["ready"])
        with self.assertRaises(ValueError):
            cli.approve(self.root,KEY,row["id"])
        file.write_bytes(content)
        newer = folder.parent / "20991231T235959999999Z"
        newer.mkdir()
        (newer/"dashboard.html").touch()
        (newer/"report.json").write_bytes(content)
        self.assertFalse(self.view(row)["current"])
        with self.assertRaises(ValueError):
            cli.approve(self.root,KEY,row["id"])
        self.assertEqual(self.post("/api/approve",row)[0],400)

    def test_missing_evidence_not_priced_or_treated_as_verified(self):
        event = dict(title="合成標題",url=URL,published=date.today().isoformat(),score=1,priced_in="已反映")
        self.assertEqual(digest.pricing(event),"未知")
        self.assertEqual(digest.pricing(dict(event,pricing_urls=[URL],pricing_basis="資料不足")),"未知")
        priced = dict(event, pricing_basis="預期與反應對照", pricing_urls=[SECOND])
        self.assertEqual(digest.pricing(priced),"已反映")
        self.assertEqual(digest.pricing(dict(priced,tier="D")),"未知")
        report = dict(asset=fixtures.ASSET,date=event["published"],events=[event],
                      research=dict(ai=dict(sections=[dict(section=16,claims=[
                          dict(text="未引用",urls=[SECOND])])],sources=[dict(url=URL)])))
        cards = decision.conclusions(report)
        self.assertNotIn("未引用", [c["value"] for c in cards])
        self.assertEqual(next(c["value"] for c in cards if c["title"]=="市場已反映程度"), "未知")


class TraceTests(unittest.TestCase):
    setUp = events.ResearchTests.setUp
    save = events.ResearchTests.save
    replay = events.ResearchTests.replay
    fixture = events.ResearchTests.fixture

    def test_same_snapshot_signal_and_single_fill(self):
        self.save()
        report = self.replay(dict(self.cfg,strategies=["hold","ma"]))
        folder = self.path.parent
        doc = decision.view(folder, {}, self.stamp)
        query = dict(run=report["run"], fingerprint=doc["fingerprint"])
        trace = decision.trace(folder, query)
        self.assertEqual(trace["version"],report["config"]["version"])
        row = trace["results"][0]["orders"][0]
        self.assertEqual(row["bar"]["date"], row["order"]["signal"])
        self.assertEqual(trace["bars"],report["bars"])
        self.assertEqual(row["signals"][0]["signal"],row["order"]["signal"])
        self.assertEqual(row["fills"][0]["order"],row["order"]["id"])
        self.assertEqual(row["fills"][0]["price"],report["results"][0]["fills"][0]["price"])
        self.assertNotIn("experiment",trace)
        with self.assertRaises(ValueError):
            decision.trace(folder,dict(query,fingerprint="other"))
        other = folder.parent / "20200101T000000000000Z"
        other.mkdir()
        (other/"dashboard.html").touch()
        (other/"report.json").write_bytes(self.path.read_bytes())
        with self.assertRaises(ValueError):
            decision.trace(other,query)
