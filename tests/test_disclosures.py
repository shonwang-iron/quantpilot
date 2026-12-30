"""Synthetic TWSE and SEC extracts. No issuer filing or network connection is required."""
import json
import unittest

from quantpilot.research import availability, backtests, disclosures, standard_import
from tests import test_verified_inputs as verified
from tests.test_data_tasks import ITEM

PUBLIC = "2025-08-05T10:00:00+08:00"
REVISED = "2025-08-14T16:00:00+08:00"
TIMES = dict(published_at=PUBLIC, available_at=PUBLIC, obtained="2025-08-06T10:00:00+08:00", version_id="v1")
TW = dict(TIMES, 公司代號="2330", 資料年月="11407", unit="千元", url=disclosures.TW_URL,
          file_id="synthetic", **{"營業收入-當月營收": 100})
US = dict(TIMES, symbol="DEMO", start="2024-01-01", end="2024-12-31", val=200, unit="USD",
          form="10-K", tag="Revenues", accn="0000000000-25-000001",
          url="https://www.sec.gov/Archives/edgar/data/123/000000000025000001/report.htm")


def args(feed, *rows):
    return dict(kind="facts", disclosure=feed, rightsConfirmed=True, name="fixture.json", content=json.dumps(rows))


class Disclosures(unittest.TestCase):
    setUp = verified.VerifiedInputs.setUp
    fixture = verified.VerifiedInputs.fixture
    report = verified.VerifiedInputs.report
    call = verified.VerifiedInputs.call
    commit = verified.VerifiedInputs.commit
    repair = verified.VerifiedInputs.repair
    inspect = verified.VerifiedInputs.inspect
    read = verified.VerifiedInputs.read
    run_job = verified.VerifiedInputs.run_job

    def test_preview_requires_consent_and_fresh_confirmation(self):
        data = args(disclosures.TW, TW)
        with self.assertRaisesRegex(ValueError, "有權"):
            self.call("preview", **dict(data, rightsConfirmed=False))
        preview = self.call("preview", **data)
        self.assertFalse(standard_import.database(self.root).exists())
        self.assertEqual(preview["preview"][0]["row"]["period"], "2025-07")
        with self.assertRaisesRegex(ValueError, "重新試匯"):
            self.call("confirm", **dict(data, name="other.json"), approval=preview["approval"], confirm=True)
        saved = self.commit(data)
        self.assertTrue(saved["original"]["rightsConfirmed"])
        with self.assertRaisesRegex(ValueError, "重新試匯"):
            self.call("confirm", **data, approval=preview["approval"], confirm=True)
        self.assertEqual(len(self.call("history")), 1)

    def test_tw_monthly_csv_gaps_and_duplicate(self):
        data = dict(args(disclosures.TW), name="tw.csv",
                    content=",".join(TW) + "\n" + ",".join(map(str, TW.values())) + "\n")
        self.commit(data)
        self.assertEqual(self.call("preview", **data)["counts"]["duplicate"], 1)
        query = dict(disclosure=disclosures.TW, symbol="2330", start="2025-06", end="2025-08")
        before, july, after = self.call("coverage", **query)["periods"]
        self.assertEqual((before["period"], after["period"]), ("2025-06", "2025-08"))
        self.assertTrue(before["reason"] and before["nextStep"])
        self.assertEqual(july["versions"][0]["value"], 100)
        with self.assertRaises(ValueError):
            self.call("coverage", **dict(query, start="1999-01"))

    def test_invalid_evidence_never_enters_the_library(self):
        for feed, sample, cases in [
            (disclosures.TW, TW, [dict(market="US"), dict(metric="eps"), dict(資料年月="11413"), dict(unit="元"), dict(available_at=""),
                                 dict(url=US["url"]), dict(obtained="2025-08-01T00:00:00Z"),
                                 dict(published_at="2025-08-05"), dict(version_id="")]),
            (disclosures.US, US, [dict(accn=US["accn"][:-1]+"2"), dict(unit="TWD"), dict(form="10-K/A"),
                                 dict(form="10-Q"), dict(start="2024-10-01"), dict(tag="Assets"),
                                 dict(end_year=2023), dict(url=US["url"].replace(".gov", ".gov.example"))])]:
            for changes in cases:
                with self.subTest(changes=changes):
                    trial = self.call("preview", **args(feed, sample | changes))
                    self.assertEqual(trial["counts"]["rejected"], 1, trial)
        self.assertFalse(self.call("history"))

    def test_sec_amendment_history_and_no_rollback(self):
        data = args(disclosures.US, US)
        self.commit(data)
        corrected = dict(US, form="10-K/A", val=180, version_id="v2", revised_at=REVISED,
                         accn="0000000000-25-000002", url=US["url"].replace("000001", "000002"),
                         available_at=REVISED, obtained=REVISED)
        for change in (dict(version_id="v1"), dict(revised_at=PUBLIC), dict(start="2024-01-03"), dict(accn=US["accn"],url=US["url"])):
            trial = self.call("preview", **args(disclosures.US, corrected | change))
            self.assertEqual(trial["counts"]["conflict"], 1)
        saved = self.commit(args(disclosures.US, corrected))
        self.assertEqual(saved["changes"][0]["changes"]["value"], [200, 180])
        self.assertEqual(self.call("preview", **data)["counts"]["duplicate"], 1)
        result = self.call("coverage", disclosure=disclosures.US, symbol="demo", start="2024", end="2025")
        self.assertEqual([r["value"] for r in result["periods"][0]["versions"]], [180, 200])
        self.assertFalse(result["periods"][1]["versions"])

    def test_preview_compares_against_latest_import_with_snapshot_present(self):
        self.fixture([dict(metric="monthly_revenue", period="2025-07", value=100, unit="千元")])
        first = self.commit(args(disclosures.TW, TW))
        second = self.commit(args(disclosures.TW, dict(TW, revised_at=REVISED, available_at=REVISED,
                             obtained=REVISED, version_id="v2", **{"營業收入-當月營收": 90})))
        later = "2025-08-20T11:00:00+08:00"
        third = dict(TW, revised_at=later, available_at=later, obtained=later, version_id="v3",
                     **{"營業收入-當月營收": 95})
        preview = self.call("preview", **args(disclosures.TW, third))
        self.assertEqual(second["changes"][0]["version"], first["version"])
        self.assertEqual(preview["changes"][0]["version"], second["version"])
        self.assertEqual(preview["changes"][0]["changes"]["value"], [90, 95])

    def test_repair_freezes_versions_and_preserves_original_research(self):
        self.fixture([])
        original = self.path.read_bytes()
        self.commit(args(disclosures.TW, TW))
        options = dict(verified.OPTIONS, kinds=["facts"])
        first = self.repair(options)
        revised = dict(TW, revised_at=REVISED, available_at=REVISED, obtained=REVISED, version_id="v2",
                       **{"營業收入-當月營收": 90})
        self.commit(args(disclosures.TW, revised))
        second = self.repair(options)
        self.assertNotEqual(first["version"], second["version"])
        old, new = [backtests.packet(self.root, dict(ITEM, version=v["version"]))["data"] for v in (first, second)]
        self.assertEqual([r["value"] for r in old["facts"]], [100])
        self.assertEqual(availability.known(new, "2025-08-13", "TW")[0]["value"], 100)
        self.assertEqual(availability.known(new, "2025-08-19", "TW")[0]["value"], 90)
        evidence = new["facts"][-1]["evidence"]
        self.assertFalse(evidence["official"])
        self.assertEqual(evidence["disclosure"]["feed"], disclosures.TW)
        self.assertEqual(self.path.read_bytes(), original)
