"""Deterministic historical population, evidence and release workload checks."""
from copy import deepcopy
from datetime import date, timedelta
import json
import unittest
from unittest.mock import patch

from quantpilot.quant.models import competition, walk
from quantpilot.research import evaluation, universe
from tests import test_research_ui as web
from tools import release_check, release_stress


def fixture():
    doc = universe.template("TW")
    doc["pool"] = "測試"
    doc["periods"][0].update(start="2024-01-02", end="2024-03-31", known="2023-12-20",
        selectedAt="2023-12-25", settled="2024-04-03", version="v1", complete=True,
        delistingsChecked=True, expected=3, rosterSource="https://example.org/roster",
        outcomeSource="https://example.org/returns",
        members=[dict(id=k, symbol=str(i+1000), selected=i==0) for i,k in enumerate("abc")],
        outcomes=[dict(id="b", pct=0, delisted=None), dict(id="c", pct=-100, delisted="2024-02-01"),
                  dict(id="a", pct=10, delisted=None)])
    return doc


class PopulationTests(unittest.TestCase):
    def test_delistings_selection_and_equal_weights(self):
        report = universe.assess(fixture(),"TW")
        self.assertTrue(report["eligible"])
        self.assertEqual(report["averages"], dict(full=-30, selected=10, survivors=5,
                                                  selectionGap=40, survivorGap=35))
        self.assertEqual(report["periods"][0]["exits"][0]["symbol"],"1002")

    def test_unavailable_history_keeps_single_asset_scope(self):
        for fields in (dict(known="2024-01-02"), dict(selectedAt="2024-01-03"), dict(complete=False),
                       dict(expected=4), dict(delistingsChecked=False), dict(version=""),
                       dict(settled="2026-02-01"),dict(rosterSource="http://example.org")):
            doc=fixture()
            doc["periods"][0].update(fields)
            report=universe.assess(doc,"TW","2025-01-01")
            self.assertFalse(report["eligible"],fields)
            self.assertIsNone(report["averages"])
            self.assertIn("單標的", report["scope"])
        for missing in (None, "absent"):
            doc=fixture()
            rows=doc["periods"][0]["outcomes"]
            if missing:
                del rows[1]
            else:
                rows[1]["pct"]=None
            item=universe.assess(doc,"TW")["periods"][0]
            self.assertEqual(item["missing"],["1002"])
            self.assertIsNone(item["returns"])

    def test_duplicate_invalid_or_overlapping_inputs_are_rejected(self):
        for member in ("members","outcomes","periods"):
            doc=fixture()
            rows=doc[member] if member=="periods" else doc["periods"][0][member]
            rows.append(deepcopy(rows[-1]))
            with self.assertRaises(ValueError):
                universe.assess(doc,"TW")
        for value in (float("inf"),float("nan"),-101,True):
            doc=fixture()
            doc["periods"][0]["outcomes"][1]["pct"]=value
            with self.assertRaises(ValueError):
                universe.assess(doc,"TW")
        with self.assertRaises(ValueError):
            universe.assess(fixture(),"US")


class PopulationApiTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post

    def test_read_only_and_protected(self):
        path="/api/universe"
        original=set(self.root.rglob("*"))
        body=dict(op="assess",document=fixture(),market="TW")
        self.assertEqual(self.request("POST",path,body)[0],403)
        self.assertEqual(self.post(path,dict(body,market="US"))[0],400)
        self.assertEqual(json.loads(self.post(path,dict(op="template",market="US"))[1])["currency"],"USD")
        self.assertTrue(json.loads(self.post(path,body)[1])["eligible"])
        self.assertEqual(original,set(self.root.rglob("*")))


def study():
    candidates=[]
    for key, bias in [("zero",3), ("median",2), ("mean",4), ("ridge",1)]:
        points=[]
        for i in range(90):
            d=date(2020,1,1)+timedelta(days=i)
            points.append(dict(origin=d.isoformat(),maturity=(d+timedelta(days=1)).isoformat(),
                actual=0,center=bias,error=bias,prediction=100+bias,realized=100))
        candidates.append(dict(model=key,version="v1",method=key,points=points))
    regimes={r["origin"]:"合成" for r in points}
    return dict(models=candidates,comparison=walk.compare(candidates,regimes),runtime=dict(models={"ridge":1.2}))


class CompetitionTests(unittest.TestCase):
    def test_reproducible_screen_only_scores_mature_common_windows(self):
        view=study()
        before=deepcopy(view)
        result=competition.compare(view)
        self.assertEqual(result["n"],90-evaluation.CALIBRATION)
        self.assertEqual((result["base"],result["candidate"]),("median","ridge"))
        self.assertEqual(len(result["rows"][0]["windows"]),3)
        self.assertEqual(before,view)

    def test_inadequate_coverage_cost_alignment_and_unstable_gain(self):
        view=study()
        view["models"][-1]["points"][-1]["error"]=20
        self.assertIsNone(competition.compare(view)["candidate"])
        for attr in ("cost","coverage","sample","alignment","overlap","calibration","legacy","failure"):
            view=study()
            common=view["comparison"]
            if attr=="cost":
                view["runtime"]["models"]["ridge"]=60
            if attr=="coverage":
                common["rows"][-1]["available"]=5
            if attr=="sample":
                common["testOrigins"]=common["testOrigins"][-39:]
            if attr=="alignment":
                view["models"][-1]["points"][-1]["actual"]=2
            if attr=="overlap":
                view["models"][-1]["points"][-2]["maturity"]="2030-01-01"
            if attr=="calibration":
                common["testOrigins"][0]=view["models"][0]["points"][0]["origin"]
            if attr=="legacy":
                view.pop("runtime")
            if attr=="failure":
                view["models"][-1]["failure"]="缺少有效輸入"
            result=competition.compare(view)
            self.assertIsNone(result["candidate"],attr)
            self.assertTrue(result["rows"][0]["reasons"],attr)

    def test_registration_window_and_historical_quality_are_separate(self):
        view=study()
        view.update(blocked="已超過登記時段", evidenceBlock="")
        self.assertEqual(competition.compare(view)["candidate"], "ridge")
        view["evidenceBlock"]="行情不可用"
        self.assertIsNone(competition.compare(view)["candidate"])

    def test_optional_failure_stays_visible(self):
        view=study()
        view["optional"]=[dict(method="選用",model="forest",reason="缺少套件")]
        self.assertEqual(competition.compare(view)["rows"][-1]["reasons"],["缺少套件"])


class ReleaseWorkloadTests(unittest.TestCase):
    def test_mismatch_or_short_workload_fails(self):
        self.assertFalse(release_stress.repeat(iter([[1],[2]]).__next__,1)["ok"])
        with self.assertRaises(ValueError):
            release_stress.measure(lambda:[],100)

    def test_local_only_and_failure_isolation(self):
        for event,args in [("socket.sendto",(None,("192.0.2.10",53))),
                           ("socket.connect",(None,("::ffff:192.0.2.10",80))),
                           ("socket.gethostbyname",("example.org",))]:
            with self.assertRaises(PermissionError):
                release_check.restrict_network(event,args)
        with patch.object(release_check.sys,"addaudithook"),patch.object(release_check,"offline",return_value=dict(ok=True)), \
                patch.object(release_stress,"check",side_effect=ValueError("fixture")), \
                patch.object(release_check,"browser",return_value=dict(ok=True)), \
                patch.object(release_check,"live") as live, patch("sys.stderr"):
            result=release_check.phases("release",None,None)
        self.assertFalse(result["ok"])
        self.assertTrue(result["stages"]["browser"]["ok"])
        self.assertFalse(result["stages"]["stress"]["ok"])
        live.assert_not_called()
