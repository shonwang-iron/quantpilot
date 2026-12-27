"""Synthetic issued forecasts. A second registration may reuse an identical frozen baseline."""
from datetime import date, timedelta
import unittest
from unittest.mock import patch

from quantpilot.quant.tracking import monitor
from quantpilot.research import evaluation


def forecasts(n):
    entries = []
    for i in range(n):
        start = date(2024, 1, 1)+timedelta(days=i*7)
        for model, center in (("median", 1), ("linear", 2), ("ridge", 1)):
            ident = str(i)+model
            original = dict(id=ident, run=ident, origin=start.isoformat(),
                            target=(start+timedelta(days=7)).isoformat(), key="TW-2330",
                            assetType="股票", regime="上行", calendar="A", calendarDigest="ABC",
                            unit="sessions", length=5, basis="close", currency="TWD",
                            model=model, method=model, version=model+"-1",
                            dataVersion="input"+str(i), center=center, prediction=100+center)
            result = dict(id="s"+ident, maturity=original["target"], realized=100, actual=0,
                          error=center, dataVersion="settled"+str(i))
            entries.append(dict(original=original, history=[result], state="已結算"))
    return entries


class FormalComparison(unittest.TestCase):
    def test_split_registration_and_tied_ranks(self):
        entries = forecasts(evaluation.MIN_TEST)
        report = monitor.comparison(entries)
        group, = report["groups"]
        self.assertEqual(group["n"],evaluation.MIN_TEST)
        self.assertEqual([r["rank"] for r in group["rankings"]["mae"]],[1,1,3])
        self.assertEqual(group["pairs"][0]["ids"][0][0],"0linear")
        self.assertTrue(monitor.assessment(entries)["alerts"])
        for item in monitor.assessment(entries)["groups"]:
            self.assertEqual(item["n"],evaluation.MIN_TEST)
        self.assertEqual(monitor.comparison(entries[::-1]),report)

    def test_insufficient_data_shows_progress_only(self):
        self.assertFalse(monitor.comparison([])["groups"])
        entries = forecasts(evaluation.MIN_TEST)
        entries[1]["state"]="待到期"
        group, = monitor.comparison(entries)["groups"]
        self.assertFalse(group["rankings"])
        self.assertEqual(group["remaining"],1)
        self.assertEqual(group["n"],evaluation.MIN_TEST-1)
        self.assertFalse(group.get("stats"))
        for entry in entries:
            entry["state"]="排除"
        group, = monitor.comparison(entries)["groups"]
        self.assertEqual(group["n"],0)
        self.assertFalse(group["rankings"])

    def test_mismatches_never_join_or_fallback(self):
        entries = forecasts(evaluation.MIN_TEST)
        for field in ("key","origin","target","currency","calendarDigest","regime","assetType",
                      "unit","length","basis","version","dataVersion"):
            with self.subTest(field=field), patch.dict(entries[1]["original"],{field:"other"}):
                self.assertFalse(any(g["rankings"] for g in monitor.comparison(entries)["groups"]))
        for field in ("actual","dataVersion","maturity"):
            with self.subTest(field=field), patch.dict(entries[1]["history"][0],{field:"other"}):
                self.assertEqual(monitor.comparison(entries)["groups"][0]["remaining"],1)
        entries[1]["calendarReview"] = {"approved":False}
        self.assertFalse(monitor.comparison(entries)["groups"][0]["rankings"])

    def test_overlap_duplicate_and_correction(self):
        entries = forecasts(2)
        for entry in entries[3:]:
            entry["original"]["origin"]="2024-01-04"
        group, = monitor.comparison(entries)["groups"]
        self.assertEqual(group["n"],1)
        self.assertEqual(group["skipped"]["預測期間重疊"],1)
        entries = forecasts(1)
        entries[0]["history"].append(dict(entries[0]["history"][0],id="corrected",dataVersion="new"))
        self.assertEqual(monitor.comparison(entries)["groups"][0]["n"],0)
        self.assertFalse(any(r["n"] for r in monitor.assessment(entries)["groups"]))
        for entry in entries[1:]:
            entry["history"][0]["dataVersion"]="new"
        self.assertEqual(monitor.comparison(entries)["groups"][0]["n"],1)
        self.assertEqual(monitor.comparison(entries+[entries[0]])["groups"][0]["n"],0)
