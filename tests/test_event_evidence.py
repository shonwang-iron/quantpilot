"""Synthetic point-in-time evidence, controls and daily CAR checks."""
import json
import unittest

from quantpilot.research import (backtests, data_health, event_stream, events, signals, standard_import)
from tests import test_event_studies as fixtures


class EventEvidence(unittest.TestCase):
    setUp = fixtures.ResearchTests.setUp
    fixture = fixtures.ResearchTests.fixture
    save = fixtures.ResearchTests.save

    def day(self, offset):
        return self.rows[self.i+offset]["date"]

    def reviewed(self, date, **values):
        stamp = date+"T10:00:00+08:00"
        return dict(market="TW", symbol="2330", source="Reuters", file_id="test", version_id="v1",
                    url="https://example.org/"+date, published_at=stamp, available_at=stamp,
                    obtained=stamp, reviewed=True, **values)

    def commit(self, kind, rows):
        args = dict(kind=kind, name="evidence.json", content=json.dumps(rows))
        trial = standard_import.exchange(self.root, dict(args, op="preview"))
        self.assertEqual(trial["counts"]["add"], len(rows), trial["issues"][:2])
        standard_import.exchange(self.root, dict(args, op="confirm", confirm=True, approval=trial["approval"]))

    def test_coverage_and_labels_are_independent(self):
        self.doc["coverage"] = [self.day(-3)]
        self.doc["news"] = [fixtures.headline(self.day(0), 5),
                            dict(fixtures.headline(self.day(-1), 7), title="台積電 2330 展場照片")]
        view = self.save()
        days = {r["date"]:r for r in view["coverage"]["days"]}
        self.assertEqual([days[self.day(i)]["state"] for i in range(-3, 1)],
                         ["已查無新聞", "未採樣", "未分類", "可分類"])
        self.assertIsNone(days[self.day(-2)]["count"])
        self.assertEqual(days[self.day(-3)]["count"], 0)
        self.assertEqual(view["coverage"]["unclassified"], 1)
        result = events.exchange(self.root, dict(self.req, op="review", confirm=True,
                                  labels={view["rows"][0]["id"]:"正向"}, fingerprint=view["fingerprint"]))
        self.assertEqual(result["coverage"], view["coverage"])
        self.assertEqual(result["model"]["reviewed"], 1)

    def test_local_series_empty_day_and_late_headline(self):
        self.commit("industry", [
            self.reviewed(r["date"], industry="測試業", period=p, metric="產業營收年增率",
                          value=r["value"], unit="%")
            for p, r in zip(("2024-Q2","2024-Q3","2024-Q4"), self.doc["series"])])
        late = dict(self.reviewed(self.day(0), title="2330 台積電營收年增 25%"),
                    obtained=self.day(8)+"T18:00:00+08:00")
        empty = self.reviewed(self.day(-1), sample_status="已查無新聞")
        self.commit("news", [empty, late])
        result = events.exchange(self.root, self.req)
        self.assertEqual(result["cycleAudit"]["last"]["stage"], "復甦")
        self.assertEqual(result["coverage"]["counts"]["已查無新聞"], 1)
        self.assertEqual(result["rows"][0]["known"], self.day(9))
        self.assertFalse(result["content"].get("news"))
        obj = backtests.packet(self.root, self.req)
        self.assertFalse(event_stream.news(obj["data"], obj["asset"], self.day(8), True)[0])
        health = data_health.exchange(self.root, dict(self.req, period="custom", start="2024-06-01",
                                      end=self.day(10), kinds=["industry","news"]))
        self.assertEqual(health["groups"][0]["counts"]["完整"], 3)
        self.assertEqual(health["groups"][1]["counts"]["已查無事件"], 1)
        self.assertEqual(health["groups"][1]["sampling"]["已查無新聞"], 1)

    def test_mixed_industries_and_missing_quarter_never_form_a_cycle(self):
        self.doc["series"][0]["name"] = "不同產業"
        result = self.save()
        self.assertIsNone(result["cycleAudit"]["last"])
        self.assertFalse(any(r["stage"] for r in result["trace"]))
        self.doc["series"].pop(1)
        self.assertIn("三季", self.save()["cycleAudit"]["reason"])

    def test_strict_strategy_cannot_use_postdated_obtained(self):
        rows = [dict(r, obtained=self.day(5)+"T15:00:00+08:00") for r in self.doc["news"]]
        obj = dict(asset=dict(market="TW", name="台積電", symbol="2330", type="股票"),
                   data=dict(events=rows,prices=self.rows))
        result, _ = signals.compile_signals(obj, self.rows, dict(strategies=["mood"], heatFloor=0, moodFloor=20))
        self.assertNotIn(self.day(0), result["mood"])
        self.assertFalse(event_stream.news(obj["data"], obj["asset"], self.day(5), True)[0])

    def test_spam_and_after_close_are_not_empty(self):
        self.doc["news"] = [dict(fixtures.headline(self.day(-1),1),title="加 LINE 保證獲利"),
                            dict(fixtures.headline(self.day(0),2),published_at=self.day(0)+"T16:00:00+08:00")]
        self.doc["coverage"] = [self.day(-1), self.day(0)]
        result = self.save()
        days = {r["date"]:r for r in result["coverage"]["days"]}
        self.assertEqual(days[self.day(-1)]["state"],"排除或待反應")
        self.assertEqual(days[self.day(0)]["state"],"可分類")
        self.assertEqual(result["rows"][0]["session"],self.day(1))

    def test_reject_invalid_sample_and_monthly_series(self):
        for kind,row in (("news",self.reviewed(self.day(0),sample_status="已查無新聞",title="2330 公告")),
                         ("industry",self.reviewed(self.day(0),industry="測試",period="2024-12",
                                                   metric="營收年增率",value=5,unit="%"))):
            trial=standard_import.exchange(self.root,dict(kind=kind,op="preview",name="row.json",
                                                         content=json.dumps([row])))
            self.assertEqual(trial["counts"]["rejected"],1)

    def test_late_empty_day_does_not_unlock_earlier_baseline(self):
        self.doc["news"].pop(0)
        self.doc["coverage"]=[self.day(-20)]
        self.save()
        row=dict(self.reviewed(self.day(-20),sample_status="已查無新聞"),
                 obtained=self.day(2)+"T12:00:00+08:00")
        self.commit("news",[row])
        obj=backtests.packet(self.root,self.req)
        result,_=signals.compile_signals(obj,self.rows,dict(strategies=["mood"],heatFloor=0,moodFloor=20))
        self.assertNotIn(self.day(0),result["mood"])
        self.assertIsNotNone(events.exchange(self.root,self.req)["days"][-1]["heat"])

    def test_canonical_window_path_and_control_diagnostics(self):
        single = self.save()
        self.fixture("TW-0050", fixtures.benchmark(self.rows,.24))
        double = events.exchange(self.root,dict(self.req,proxy=dict(key="TW-0050",stamp=self.stamp)))
        for factors, doc in enumerate((single, double), 1):
            self.assertEqual(doc["control"]["factors"], factors)
            for window in doc["windows"]:
                row = window["rows"][0]
                path = row["path"]
                self.assertEqual(path[window["width"]][0], row["session"])
                self.assertEqual(path[window["width"]][1], row["ar0"])
                self.assertEqual(path[-1][2], row["windowCAR"])
                self.assertEqual(path[-1][4], row["car"])
                self.assertIsNone(path[0][4])
                self.assertLess(row["estimation"][1], row["start"])
                self.assertIn("10",window["summary"]["testLimit"])
        self.assertNotEqual(single["studyVersion"],double["studyVersion"])
        self.assertEqual(single["windows"][0]["rows"][0]["eventId"],
                         double["windows"][0]["rows"][0]["eventId"])
