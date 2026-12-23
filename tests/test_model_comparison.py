"""Synthetic-only tests for the common grid, eligibility gates and factor strategy."""
import unittest
from unittest.mock import patch

from quantpilot.quant import models, validation
from quantpilot.quant.models import features, optional, walk
from quantpilot.quant.strategies import factors
from quantpilot.research import backtests as bt
from tests import test_forecast_tracking as cases
from tests import test_event_studies as events


def replay(rows,h=5):
    with patch.object(models,"fan",return_value=dict(reason="測試略過模擬")):
        result=models.analyze(rows,"TW","close",h)
    walk.expand(result,rows,"TW","close",h,"none",set())
    return result


class ModelTests(unittest.TestCase):
    def test_no_future_data_and_common_origins(self):
        bars=cases.prices(620)
        before=replay(bars)
        self.assertEqual(len(before["models"]),7)
        common=before["comparison"]
        self.assertGreaterEqual(len(common["testOrigins"]),40)
        self.assertEqual({r["stats"]["n"] for r in common["rows"]},{len(common["origins"])})
        self.assertLess(common["rows"][3]["share"],1)
        for point in before["models"][4]["points"]:
            self.assertLessEqual(point["trainEnd"],point["origin"])
            self.assertAlmostEqual(sum(point["impact"].values()),point["center"])
        for row in bars[350:]:
            row["close"]*=1.15
        after=replay(bars)
        def early(model):
            return [(r["origin"],r["center"]) for r in model["points"] if r["origin"]<bars[350]["date"]]
        for a,b in zip(before["models"],after["models"]):
            self.assertTrue(early(a))
            self.assertEqual(early(a),early(b))

    def test_rankings_require_common_test_and_preserve_ties(self):
        def candidate(name, error, direction, n=40):
            return dict(model=name, method=name, version="v1", available=n,
                        test=dict(n=n, mae=error, rmse=error, direction=direction))

        common = dict(minimum=40, testOrigins=list(range(40)), rows=[
            candidate("a", 1, 50), candidate("b", 1, 60), candidate("c", 2, 70),
            candidate("missing", None, None, 0), candidate("short", 0, 100, 39)])
        boards = walk.rankings(common)
        self.assertEqual([r["rank"] for r in boards["mae"]], [1, 1, 3, None, None])
        self.assertEqual(boards["direction"][0]["model"], "c")
        self.assertTrue(all(r["reason"] for r in boards["rmse"][-2:]))
        common["testOrigins"].pop()
        self.assertTrue(all(r["rank"] is None for r in walk.rankings(common)["mae"]))

    def test_known_line_and_arima_differences(self):
        data=[((v,v,v,1.),3*v+2) for v in range(100)]
        self.assertAlmostEqual(features.estimate("linear",tuple(data),(4,4,4,1.))[0],14)
        bars=cases.prices(160)
        for i,r in enumerate(bars):
            r["close"]=100+i*.1
        panel=features.Panel(bars,"TW","close",5)
        with self.assertRaisesRegex(ValueError,"變異"):
            panel.arima(159)
        with self.assertRaises(ValueError):
            features.valid(-100.)

    def test_missing_and_flat_data(self):
        bars=cases.prices(155)
        del bars[-4]
        v=replay(bars)
        for m in v["models"][3:]:
            self.assertIsNone(m["center"])
            self.assertTrue(m["failure"])
            self.assertFalse(m["calibration"]["intervals"])
        for row in bars:
            row["close"]=100.
        v=replay(bars)
        self.assertTrue(all(m["center"] is None for m in v["models"][3:]))
        self.assertIsNone(v["models"][0]["stats"]["mape"])
        self.assertTrue(v["comparison"]["origins"])

    def test_no_bridge_over_split_and_locked_train(self):
        bars=cases.prices(260)
        split=bars[165]["date"]
        panel=features.Panel(bars,"TW","close",5,{split})
        self.assertNotIn(166,panel.features)
        training=(bars[30]["date"],bars[154]["date"])
        a,until=panel.train(222,training)
        self.assertEqual(until,training[1])
        self.assertEqual(a,panel.train(252,training)[0])
        self.assertEqual(len(a),120)
        self.assertFalse(any(s<split<=e for s,e in zip(panel.starts,panel.ends)))

    def test_alert_requires_three_blocks(self):
        rows=[dict(origin=str(i),maturity=str(i+1),error=2.) for i in range(30)]
        base={r["origin"]:dict(error=1.) for r in rows}
        self.assertFalse(walk.monitor(rows[:-1],base)["alert"])
        self.assertTrue(walk.monitor(rows,base)["alert"])
        for r in rows[-10:]:
            r["error"]=.5
        self.assertFalse(walk.monitor(rows,base)["alert"])

    def test_cpu_only_xgboost_distribution(self):
        panel=features.Panel(cases.prices(150),"TW","close",5)
        with patch.dict(optional.SPECS,{"xgb":("XGBoost","xgboost",100)}),patch.object(
                optional.metadata,"version",side_effect=[optional.metadata.PackageNotFoundError(),"3.5"]),patch.object(
                optional.subprocess,"run",return_value=optional.subprocess.CompletedProcess(
                    [],0,'{"rows":[{"i":149,"center":1.25}],"peakMiB":123}')):
            runtime={}
            result,reason,version=optional.compare("xgb",panel,[149],runtime)
            self.assertEqual(result[149]["center"],1.25)
            self.assertEqual(version,"cpu-3.5")
            self.assertEqual(runtime["peakMiB"],123)
            self.assertFalse(reason)

    def test_optional_disabled_unavailable_and_timeout(self):
        panel=features.Panel(cases.prices(550),"TW","close",5)
        self.assertIn("1500",optional.compare("lstm",panel,[549])[1])
        with patch.object(optional.metadata,"version",side_effect=optional.metadata.PackageNotFoundError):
            self.assertIn("缺少",optional.compare("forest",panel,[549])[1])
        with patch.object(optional.metadata,"version",return_value="1"),patch.object(
                optional.subprocess,"run",side_effect=optional.subprocess.TimeoutExpired("model",45)):
            self.assertIn("時間上限",optional.compare("forest",panel,[549])[1])


class StudyTests(unittest.TestCase):
    setUp=cases.ForwardTests.setUp
    call=cases.ForwardTests.call
    snapshot=cases.ForwardTests.snapshot

    def test_archive_reopen_separate_from_registration(self):
        self.snapshot(140)
        preview=self.call("preview")["view"]
        with self.assertRaisesRegex(ValueError,"版本"):
            self.call("archive",fingerprint="x")
        saved=self.call("archive",fingerprint=preview["fingerprint"])
        self.assertFalse(saved["entries"])
        self.assertEqual(len(saved["studies"]),1)
        self.snapshot(145)
        reopened=self.call("open",run=saved["run"])
        self.assertEqual(reopened["rankings"],saved["rankings"])
        self.assertNotIn("rankings",reopened["view"])
        restored=reopened["view"]
        self.assertEqual(restored["fingerprint"],preview["fingerprint"])
        self.assertEqual(restored["origin"],self.rows[139]["date"])
        with self.assertRaises(ValueError):
            self.call("open",key="TW-0050",run=saved["run"])
        with self.assertRaises(ValueError):
            self.call("issue",fingerprint=preview["fingerprint"])

    def test_runtime_telemetry_does_not_change_snapshot_identity(self):
        self.snapshot(140)
        def trial(kind,panel,origins,runtime):
            runtime.update(elapsed=2 if self.first else 4,peakMiB=120)
            return {},"測試略過",None
        with patch.object(optional,"compare",side_effect=trial):
            self.first=True
            v=self.call("preview",extra="forest")["view"]
            self.first=False
            saved=self.call("archive",extra="forest",fingerprint=v["fingerprint"])
            self.assertEqual(saved["view"]["runtime"]["elapsed"],4)
            self.assertEqual(saved["view"]["fingerprint"],v["fingerprint"])

    def test_issue_and_settle_all_candidates(self):
        self.snapshot(140)
        preview=self.call("preview")["view"]
        args=dict(fingerprint=preview["fingerprint"])
        doc=self.call("issue",**args)
        self.assertEqual(doc["changed"],7)
        self.assertEqual(self.call("issue",**args)["changed"],0)
        self.assertTrue(all(r["original"]["assetType"]=="股票" for r in doc["entries"]))
        self.snapshot(145)
        result=self.call("settle")
        self.assertEqual(result["changed"],7)
        self.assertEqual(len(result["groups"]),7)
        self.assertTrue(all(g["stats"]["n"]==1 for g in result["groups"]))
        self.assertEqual(self.call("settle")["changed"],0)

    def test_months_are_not_sessions(self):
        self.snapshot(145)
        doc=self.call("preview",unit="months",length=1)
        self.assertEqual(len(doc["view"]["models"]),3)
        self.assertNotIn("rankings",doc)
        with self.assertRaises(ValueError):
            self.call("preview",extra="arbitrary")


class FactorTests(unittest.TestCase):
    setUp=events.ResearchTests.setUp
    fixture=events.ResearchTests.fixture
    save=events.ResearchTests.save
    replay=events.ResearchTests.replay

    def test_insufficient_evidence_preserves_baseline(self):
        cfg=dict(self.cfg,strategies=["factorAI","hold"])
        report=self.replay(cfg)
        self.assertEqual([r["strategy"] for r in report["results"]],["hold"])
        self.assertIn("65%","".join(report["sources"][0]["warnings"]))
        with self.assertRaisesRegex(ValueError,"未評估"):
            self.replay(dict(cfg,strategies=["factorAI"]))

    def test_frozen_contributions_and_thresholds(self):
        self.save()
        cfg=dict(self.cfg,strategies=["factorAI"],factorFloor=10)
        report=self.replay(cfg)
        self.assertEqual(report["config"]["factorRecipe"],factors.recipe())
        strategy=report["results"][0]
        self.assertTrue(strategy["fills"])
        self.assertTrue(all(o["date"]>o["signal"] for o in strategy["orders"] if o["filled"]))
        for row in strategy["indicators"]:
            self.assertLessEqual(row["trainEnd"],row["date"])
            if row["value"] is not None:
                self.assertAlmostEqual(row["value"],sum(v for v in row["parts"].values() if v is not None))
                self.assertGreaterEqual(row["available"],65)
        self.doc["facts"].clear()
        self.save()
        self.assertEqual(self.replay(report["config"])["checksum"],report["checksum"])
        with self.assertRaises(ValueError):
            bt.parameters(dict(cfg,factorRecipe={"version":"modified"}))
        self.assertEqual(validation.options(cfg)["horizon"],5)

    def test_factor_walk_forward_freezes_labels_and_handles_short_training(self):
        self.save()
        cfg=dict(self.cfg,start=self.rows[self.i-175]["date"],end=self.rows[self.i+35]["date"],
                 strategies=["factorAI"],factorFloor=10,mode="split",train=130,reserve=10,window=10)
        report=self.replay(cfg)
        self.assertEqual(report["config"]["horizon"],5)
        exp=report["experiment"]
        self.assertIn("factorAI",exp["winners"])
        fold=exp["plan"]["folds"][0]
        data=bt.packet(self.root,report["config"])
        variant=dict(report["config"],start=fold["start"],end=fold["end"])
        spec=bt.prepare(data,variant,True,(fold["trainStart"],fold["trainEnd"]))
        self.assertEqual({r["trainEnd"] for r in spec["evidence"]["factorAI"].values()},{fold["trainEnd"]})
        with self.assertRaisesRegex(ValueError,"100"):
            bt.prepare(data,variant,True,(self.rows[self.i]["date"],fold["trainEnd"]))

    def test_future_quotes_do_not_change_earlier_trades(self):
        from copy import deepcopy
        self.save()
        cfg=validation.options(dict(self.cfg,strategies=["factorAI"],factorFloor=10))
        packet=bt.packet(self.root,cfg)
        revised=deepcopy(packet)
        boundary=self.rows[self.i+15]["date"]
        for row in revised["data"]["prices"]:
            if row["date"]>=boundary:
                for k in ("open","high","low","close","adjusted"):
                    row[k]*=1.2
        def early(obj):
            r=bt.evaluate(bt.prepare(obj,cfg,True),"factorAI",cfg,lambda _:None)
            return [f for f in r["fills"] if f["date"]<boundary]
        self.assertTrue(early(packet))
        self.assertEqual(early(packet),early(revised))

    def test_no_renormalization(self):
        yes=dict(score=1,reason="測試",source="測試")
        sample=dict(ridge=yes,trend=yes,growth=yes)
        self.assertEqual(factors.combine(sample,10)["value"],65)
        self.assertIsNone(factors.combine(dict(sample,growth=None),10)["value"])
        self.assertIsNone(factors.combine(dict(sample,ridge=None,cycle=yes,value=yes,mood=yes),10)["value"])
