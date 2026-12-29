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


def make_review(root, complete=True, modify=None):
    sources = [providers.evidence("合成來源", u, "來源") for u in (URL, SECOND)]
    proof = [dict(stance=side, url=u, original=u, excerpt=text, published="2025-01-01",
                  available_at="2025-01-02T12:00:00+08:00")
             for side,u,text in [("支持", URL, "營收合成上升"), ("反證", SECOND, "訂單合成下降")]]
    claim = dict(text="同版論據", classification="AI 分析推論", urls=[URL, SECOND], evidence=proof)
    research = dict(thesis="測試草案", sections=[dict(section=16, claims=[claim])],
                    sources=sources, invalidation=["假設失效"], events=[])
    review = dict(title="合成重大事件", findings="查證結果", evidence=proof,
                  urls=[URL, SECOND if complete else "https://www.sec.gov/duplicate"])
    if modify:
        modify(proof)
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
        self.assertEqual((claim["urls"],claim["section"]), ([URL,SECOND],14))
        self.assertEqual(doc["formal"], "原論點")
        for override in (dict(confirm=False), dict(fingerprint="other"), dict(stamp="old"), dict(id="wrong")):
            self.assertEqual(self.post("/api/approve",dict(row,**override))[0],400)
        self.assertEqual(self.state()["formal_thesis"], "原論點")
        self.assertEqual(self.post("/api/approve",dict(row,note="已查核"))[0],200)
        self.assertEqual(self.state()["formal_thesis"], "測試草案")
        self.assertEqual(self.view(row)["log"][0]["note"], "已查核")
        self.assertNotIn("open_l3", self.state())
        self.assertEqual(self.post("/api/approve",row)[0],400)

    def test_syndication_missing_counterevidence_and_future_content_block_approval(self):
        for edit in (lambda proof:proof.clear(), lambda proof:proof.pop(),
                     lambda proof:proof[-1].update(original=URL+"?utm_source=mirror"),
                     lambda proof:proof[-1].update(excerpt=proof[0]["excerpt"]+"！"),
                     lambda proof:proof[-1].update(available_at="2099-01-02T00:00:00Z")):
            with self.subTest(edit=edit):
                row = make_review(self.root, modify=edit)
                before = self.state()
                gate = self.view(row)["gate"]
                self.assertFalse(gate["ready"])
                self.assertTrue(gate["claims"][0]["gaps"])
                self.assertEqual(self.post("/api/approve",row)[0],400)
                self.assertEqual(before,self.state())

    def test_offline_evidence_attachment_stays_unverified(self):
        row = make_review(self.root)
        folder = self.root/KEY/row["stamp"]
        params = dict(key=KEY,stamp=folder.name,output="json")
        preview = manual.exchange(folder,params)
        prior = self.state()
        answer = dict(標的=KEY,摘要="合成",投資論點="只供審核",來源=[URL,SECOND],論證=[
            dict(立場=side,來源=u,原件=u,片段=text,發布日="2025-02-10",可用時間="2025-02-10T12:00:00Z")
            for side,u,text in (("支持",URL,"測試支持"),("反證",SECOND,"測試反證"))])
        saved = manual.exchange(folder,dict(params,digest=preview["digest"],answer=json.dumps(answer),
                                            format="json"),save=True)
        self.assertTrue(saved["history"][0]["review"]["proof"]["ready"])
        self.assertEqual(self.view(row)["manual"][0]["proof"]["evidence"][1]["excerpt"],"測試反證")
        self.assertEqual(prior,self.state())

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

    def test_scenario_brief_is_dated_and_does_not_invent_probabilities(self):
        bands = [dict(case=k,low_price=10,high_price=20,assumptions="測試假設",weight=.5,
                      triggers="觸發",invalidation="失效",risks="風險") for k in ("Bull","Bear","Base")]
        doc = dict(asset=fixtures.ASSET,date="2026-06-01",quality=dict(date="2026-05-29"),
                   scenarios=[dict(months=m,bands=bands,method="測試",basis="adjusted") for m in (1,3,6,12,36)],
                   risk=dict(drawdown=-18,downside=12,n=100),research=dict(data={}))
        periods = decision.scenario_terms(doc)
        self.assertEqual([g["months"] for g in periods],[1,3,6,12,36])
        for term in periods:
            self.assertEqual(len(term["cases"]),3)
            self.assertTrue(all(c["probability"] is None for c in term["cases"]))
            self.assertEqual(term["cases"][0]["invalidation"],"失效")
        doc["quality"]["blocks"]=["行情衝突"]
        self.assertFalse(any(c["low"] for t in decision.scenario_terms(doc) for c in t["cases"]))
        cards = [c for c in decision.conclusions(doc) if c["group"]=="12 月情境"]
        self.assertEqual(len(cards), 3)
        self.assertTrue(all(c["kind"] == "資料缺口" for c in cards))
        self.assertFalse(any(c["title"]=="最大回撤" and c["kind"]!="資料缺口" for c in decision.conclusions(doc)))

    def test_same_snapshot_citations_and_missing_legacy_fields(self):
        ai_data = dict(sources=[dict(url=URL),dict(url=SECOND,published="2026-08-02")],
                       calendar=[dict(date="2026-08-01",name="合格",urls=[URL,SECOND]),
                                 dict(date="2026-08-02",name="排除",urls=[SECOND])],
                       invalidation=["無引文失效條件"])
        bands = [dict(case=k,low_price=1,high_price=2,urls=[u])
                 for k,u in (("Base",URL),("Bear",SECOND),("Bull",None))]
        report = dict(asset=dict(fixtures.ASSET,type="ETF"),date="2026-06-01",
                      model=dict(index="指數",metrics=[dict(name="年度總費用率",value=.23,period="2026-05-01")]),
                      scenarios=[dict(method="AI 引用資料下的情境假設",months=12,bands=bands)],
                      research=dict(ai=ai_data))
        cards = decision.conclusions(report)
        self.assertEqual(next(c for c in cards if c["value"]=="合格")["urls"], [URL])
        self.assertNotIn("排除",[c["value"] for c in cards])
        self.assertNotIn("無引文失效條件",[c["value"] for c in cards])
        self.assertEqual(next(c["value"] for c in cards if c["title"]=="年度總費用率"),"0.23%")
        cases = decision.scenario_terms(report)[3]["cases"]
        self.assertEqual([c["low"] for c in cases],[None,1,None])
        self.assertIsNone(cases[1]["invalidation"])
        bands[1].update(urls=[URL],low_price=3)
        self.assertIsNone(decision.scenario_terms(report)[3]["cases"][2]["low"])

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
