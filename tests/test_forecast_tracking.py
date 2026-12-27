"""No network or user catalog. All publication clocks and quotes are synthetic."""
import json
import math
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from quantpilot.quant import catalog, models
from quantpilot.research import analysis, evaluation, quality, sessions, tracking


def prices(n=150, region="TW"):
    rows = []
    d = date(2023, 1, 1)
    while len(rows)<n:
        if sessions.trading(d,region):
            p = 100 + (len(rows)*13 % 29)/10 + math.sin(len(rows)/7)
            rows.append(dict(date=d.isoformat(), close=p, adjusted=p, open=p, high=p+1, low=p-1, volume=1000))
        d += timedelta(days=1)
    return rows


class ModelTests(unittest.TestCase):
    def test_deadlines_and_calendar_limits(self):
        self.assertEqual([models.horizon("sessions",x) for x in models.DAYS], [5,20,60,120,250])
        self.assertEqual(models.horizon("months",1),21)
        self.assertEqual(models.target("2026-12-18","TW",5),"2026-12-28")
        self.assertEqual(models.target("2026-11-25","US",1),"2026-11-27")
        self.assertEqual(sessions.boundary("2026-11-27","US").hour,13)
        self.assertIsNone(models.target("2027-12-30","TW",5))
        for unit,h in [("months", True),("sessions",1),("months",20),("weeks",5)]:
            with self.assertRaises(ValueError):
                models.horizon(unit,h)

    def test_legacy_median_and_no_lookahead(self):
        rows = prices(420)
        old = analysis.historical_scenarios(rows)[0]
        result = models.analyze(rows,"TW","adjusted",21)
        actual = result["models"][2]
        self.assertEqual(actual["center"],old["center"])
        self.assertEqual([p["center"] for p in actual["points"]],
                         [p["center"] for p in old["walk"]["points"]])
        rows[95]["adjusted"] *= 1.05
        new = models.analyze(rows,"TW","adjusted",21)
        for before, after in zip(result["models"],new["models"]):
            self.assertTrue(before["points"])
            self.assertEqual(before["points"][0]["center"],after["points"][0]["center"])
            for a,b in zip(before["points"],before["points"][1:]):
                self.assertLessEqual(a["maturity"],b["origin"])

    def test_calibration_gate(self):
        def point(i,x):
            return dict(origin=str(i), maturity=str(i+1), center=0, actual=x)
        train = [point(i,i+1) for i in range(39)]
        test = [point(39+i,i+1) for i in range(40)]
        passed = evaluation.calibrate(train+test,0)
        self.assertTrue(passed["passed"])
        self.assertEqual(len(passed["intervals"]),3)
        for seq,why in [(train[:-1],"校準期"),(train+test[:-1],"測試期"),
                        (train+[point(40+i,500) for i in range(40)],"覆蓋率")]:
            check = evaluation.calibrate(seq,0)
            self.assertFalse(check["passed"])
            self.assertIn(why,check["reason"])
            self.assertFalse(check["intervals"])

    def test_fan_reproducible_partial_block_no_gap_bridge(self):
        rows = prices(520,"US")
        result = models.fan(rows,"US","close",250)
        self.assertEqual(result,models.fan(rows,"US","close",250))
        self.assertEqual(result["points"][-1]["day"],250)
        self.assertEqual(result["paths"],10000)
        self.assertTrue(all(r["values"]==sorted(r["values"]) for r in result["points"]))
        del rows[-60]
        self.assertIn("505",models.fan(rows,"US","close",20)["reason"])

    def test_undefined_statistics_and_no_fabricated_training(self):
        rows = prices(30)
        v = models.analyze(rows,"TW","close",20)
        self.assertEqual([m["center"] for m in v["models"]],[0,None,None])
        self.assertFalse(v["bands"])
        self.assertTrue(all(m["status"]=="樣本不足" for m in v["models"]))
        stat = models.metrics([dict(center=0,actual=0,prediction=100,realized=100)])
        self.assertIsNone(stat["mape"])
        self.assertEqual(stat["zeros"],1)
        self.assertEqual(stat["direction"],100)
        self.assertIsNone(stat["coverage"])
        self.assertIsNone(models.metrics([])["mae"])


class ForwardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.rows = prices()
        self.payload = dict(key="TW-2330", unit="sessions", length=5, basis="adjusted")
        time = patch.object(tracking,"clock",side_effect=lambda:self.now)
        time.start()
        self.addCleanup(time.stop)
        self.snapshot(120)

    def snapshot(self, count, rows=None, minutes=5):
        bars = self.rows[:count] if rows is None else rows
        self.now = sessions.boundary(self.rows[count-1]["date"],"TW")+timedelta(minutes=minutes)
        stamp = self.now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.payload["stamp"] = stamp
        folder = self.root/self.payload["key"]/stamp
        folder.mkdir(parents=True)
        asset = dict(market="TW",symbol="2330",currency="TWD",type="股票")
        data = dict(prices=bars, sources=[dict(title="日線",kind="價格",series="history",actions=[],source="合成")])
        obj = dict(asset=asset, date=self.rows[count-1]["date"],research=dict(data=data))
        (folder/"dashboard.html").touch()
        (folder/"report.json").write_text(json.dumps(obj),encoding="utf8")

    def call(self,op,**kwargs):
        request = dict(self.payload,op=op,confirm=True)
        return tracking.exchange(self.root,dict(request,**kwargs))

    def issue(self):
        v = self.call("preview")["view"]
        return self.call("issue",fingerprint=v["fingerprint"])

    def conflict(self):
        path = self.root/self.payload["key"]/self.payload["stamp"]/"report.json"
        doc = json.loads(path.read_text())
        data = doc["research"]["data"]
        data["quote"] = dict(date=doc["date"], price=150)
        doc["quality"] = quality.assess(doc["asset"], data, today=date.fromisoformat(doc["date"]))[2]
        path.write_text(json.dumps(doc))

    def test_quality_blocks_both_bases_without_registering(self):
        self.conflict()
        for basis in ("close", "adjusted"):
            self.payload["basis"] = basis
            view = self.call("preview")["view"]
            self.assertIn("0.5%", view["blocked"])
            self.assertIn(view["origin"], view["blocked"])
            with self.assertRaisesRegex(ValueError, "0.5%"):
                self.issue()
        self.assertFalse(self.call("list")["entries"])

    def test_exclusion_retry_and_reject_conflicted_correction(self):
        self.issue()
        self.snapshot(125)
        self.conflict()
        blocked = self.call("settle")
        self.assertTrue(all(e["state"] == "排除" for e in blocked["entries"]))
        self.assertTrue(all(g["stats"]["n"] == 0 for g in blocked["groups"]))
        self.assertEqual(self.call("settle")["changed"], 0)
        self.snapshot(125, minutes=6)
        entry = self.call("settle")["entries"][0]
        self.assertIn("0.5%", entry["history"][0]["reason"])
        self.assertEqual(entry["state"], "已結算")
        self.snapshot(125, minutes=7)
        self.conflict()
        with self.assertRaisesRegex(ValueError, "0.5%"):
            self.call("correct", id=entry["original"]["id"], previous=entry["history"][-1]["id"], reason="更正")
        self.assertEqual(self.call("list")["entries"][0], entry)

    def test_adjusted_only_and_legacy_origin_revalidation(self):
        obj = tracking.backtests.packet(self.root, self.payload)
        obj["qualityBlocks"] = [quality.UNADJUSTED]
        self.assertIn("缺少還原價", tracking.preview(obj, self.payload, self.now)["blocked"])
        self.assertFalse(tracking.preview(obj, dict(self.payload, basis="close"), self.now)["blocked"])
        # Simulate a pre-fix issuance that did not consult snapshot quality blocks.
        self.conflict()
        with patch.object(quality, "price_block", return_value=""):
            self.issue()
            self.snapshot(125)
            legacy = self.call("settle")
        self.assertTrue(all(e["state"] == "已結算" for e in legacy["entries"]))
        result = self.call("revalidate", prior=None, signature=legacy["monitor"]["signature"])
        validation = result["validations"][-1]
        self.assertEqual(len(validation["failures"]), 3)
        self.assertTrue(all("0.5%" in row["reason"] for row in validation["failures"]))
        self.assertFalse(validation["verified"])
        self.assertEqual(result["entries"], legacy["entries"])

    def test_old_issue_with_conflict_cannot_receive_new_score(self):
        self.conflict()
        with patch.object(quality, "price_block", return_value=""):
            self.issue()
        self.snapshot(125)
        outcome = self.call("settle")
        self.assertTrue(all(e["state"] == "排除" for e in outcome["entries"]))
        self.assertTrue(all("原始預測" in e["history"][0]["reason"] for e in outcome["entries"]))

    def test_later_conflict_does_not_block_earlier_maturity(self):
        self.issue()
        self.snapshot(126)
        self.conflict()
        self.assertTrue(all(e["state"] == "已結算" for e in self.call("settle")["entries"]))

    def test_split_registration_uses_same_frozen_median(self):
        regime = self.call("preview")["view"]["regime"]
        self.assertNotEqual(regime,"無法判定")
        self.assertEqual(self.call("preview",unit="months",length=1)["view"]["regime"],regime)
        self.issue()
        preview = tracking.preview

        def expanded(*args):
            v = preview(*args)
            v["models"].append(dict(v["models"][0],model="extension",method="測試延伸",version="x-v1"))
            return v

        with patch.object(tracking,"preview",side_effect=expanded):
            self.assertEqual(self.issue()["changed"],1)
        self.snapshot(125)
        result = self.call("settle")
        self.assertEqual(len({r["original"]["run"] for r in result["entries"]}),2)
        group, = result["formal"]["groups"]
        self.assertEqual(group["n"],1)
        self.assertFalse(group["rankings"])
        self.assertEqual(next(r["n"] for r in result["monitor"]["groups"] if r["model"]=="extension"),1)

    def test_preview_read_only_identity_and_repeated_issue(self):
        self.assertFalse(self.call("preview")["entries"])
        self.assertFalse(catalog.path(self.root).exists())
        for settings in [dict(confirm=False),dict(fingerprint="wrong")]:
            with self.assertRaises(ValueError):
                self.call("issue",**settings)
        self.assertEqual(self.issue()["changed"],3)
        self.assertEqual(self.issue()["changed"],0)
        for unit,length in [("sessions",20),("months",1)]:
            self.payload.update(unit=unit,length=length)
            self.assertEqual(self.issue()["changed"],3)
        self.payload["basis"]="close"
        doc = self.issue()
        self.assertEqual(len(doc["groups"]),12)
        self.assertTrue(all(e["state"]=="待到期" for e in doc["entries"]))
        self.assertEqual(self.call("settle")["changed"],0)

    def test_late_or_future_issue_blocked(self):
        saved = self.now
        self.now = sessions.boundary(self.rows[120]["date"],"TW",False)
        with self.assertRaisesRegex(ValueError,"開盤"):
            self.issue()
        self.now = saved-timedelta(minutes=2)
        with self.assertRaisesRegex(ValueError,"快照時間"):
            self.issue()

    def test_missing_exact_date_retry_exclusions_and_adjustment(self):
        initial = self.issue()
        self.now = sessions.boundary(self.rows[124]["date"],"TW")
        self.assertEqual(self.call("list")["entries"][0]["state"],"到期待結算")
        self.assertEqual(self.call("settle")["entries"][0]["state"],"逾期缺價")
        self.assertEqual(self.call("settle")["changed"],0)
        self.snapshot(126,self.rows[:124]+self.rows[125:126])
        self.assertEqual(self.call("settle")["changed"],0)
        self.snapshot(127,self.rows[:122]+self.rows[123:127])
        self.assertEqual(self.call("settle")["entries"][0]["state"],"排除")
        revised = [dict(r,adjusted=r["adjusted"]*.5) for r in self.rows[:128]]
        self.snapshot(128,revised)
        result = self.call("settle")
        self.assertEqual(result["changed"],3)
        self.assertEqual(self.call("settle")["changed"],0)
        self.assertEqual([g["stats"]["n"] for g in result["groups"]],[1,1,1])
        for entry,previous in zip(result["entries"],initial["entries"]):
            self.assertEqual(entry["original"],previous["original"])
            last = entry["history"][-1]
            self.assertEqual(last["maturity"],self.rows[124]["date"])
            self.assertAlmostEqual(last["realized"],self.rows[124]["close"])
            self.assertEqual(len(entry["history"]),3)

    def test_correction_replaced_in_score_only(self):
        self.issue()
        self.snapshot(125)
        initial = self.call("settle")["entries"][0]
        fid = initial["original"]["id"]
        parent = initial["history"][0]["id"]
        change = dict(id=fid,previous=parent,reason="來源更正")
        with self.assertRaises(ValueError):
            self.call("correct",**change)
        self.rows[124]["adjusted"] *= 1.06
        self.snapshot(126)
        with self.assertRaises(ValueError):
            self.call("correct",id=fid,previous=parent,reason="")
        self.assertEqual(self.call("settle")["changed"],0)
        result = self.call("correct",**change)
        updated = result["entries"][0]
        self.assertEqual(initial["history"],updated["history"][:1])
        self.assertEqual(updated["history"][-1]["previous"],parent)
        self.assertEqual(result["groups"][0]["stats"]["n"],1)
        self.assertAlmostEqual(result["groups"][0]["stats"]["mae"],abs(updated["history"][-1]["error"]))
        with self.assertRaises(ValueError):
            self.call("correct",**change)
        self.assertEqual(self.call("review",**change)["changed"],1)
        self.assertEqual(self.call("review",**change)["changed"],0)
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            self.assertFalse(con.execute("PRAGMA foreign_key_check").fetchall())
            for table in ("forecasts","settlements","forecast_reviews"):
                for sql in ["UPDATE {0} SET payload='x'", "DELETE FROM {0}", "INSERT OR REPLACE INTO {0} SELECT * FROM {0}"]:
                    with self.assertRaises(sqlite3.IntegrityError):
                        con.execute(sql.format(table))

    def test_duplicate_result_on_new_snapshot_is_not_a_revision(self):
        self.issue()
        self.snapshot(125)
        first = self.call("settle")["entries"][0]
        self.snapshot(126)
        result = self.call("correct", id=first["original"]["id"],
                           previous=first["history"][0]["id"], reason="嘗試重算")
        self.assertEqual(result["changed"],0)
        self.assertEqual(result["entries"][0],first)
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("INSERT OR REPLACE INTO settlements SELECT 'new',forecast_id,previous,"
                            "run_id,version,payload,checksum FROM settlements LIMIT 1")

    def test_wrong_close_basis_is_excluded(self):
        self.payload["basis"] = "close"
        self.issue()
        self.rows[119]["close"] *= 1.2
        self.snapshot(125)
        result = self.call("settle")
        self.assertTrue(all(e["state"]=="排除" for e in result["entries"]))
        self.assertTrue(all(not g["stats"]["n"] and g["excluded"]==1 for g in result["groups"]))
