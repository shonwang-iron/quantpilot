"""Offline repair of individual fields. No report is rewritten or used as live market data."""
import unittest

from quantpilot.research import availability, backtests, event_stream, market, signals
from tests import test_gap_repair as jobs, test_standard_import as imports
from tests.test_data_tasks import ITEM
from tests.test_research_history import bar, document

DAY = "2025-08-05"
PAID = "2025-08-12"
META = dict(market="TW", symbol="2330", source="合成測試原件", url="https://mops.twse.com.tw/fixture",
            file_id="fixture-01", reviewed=True, version_id="1", obtained="2025-09-01T10:00:00+08:00")
ACTION = dict(META, kind="股息", date=DAY, amount=2, currency="TWD", payment_date=PAID)
PRICE = dict(META, **bar(DAY), currency="TWD", product="股票", basis="原始", volume_unit="股")
FACT = dict(META, period="2025-06-30", start="2025-04-01", metric="revenue", unit="TWD", value=50,
            published_at="2025-08-05T19:00:00+08:00", available_at="2025-08-06T09:00:00+08:00")
OPTIONS = dict(period="custom", start="2025-06-01", end="2025-08-29", kinds=["prices","actions","facts"])


class VerifiedInputs(unittest.TestCase):
    setUp = jobs.RepairTests.setUp
    report = jobs.RepairTests.report
    run_job = jobs.RepairTests.run_job
    read = jobs.RepairTests.read
    inspect = jobs.RepairTests.inspect
    call = imports.StandardImports.call
    args_for = imports.StandardImports.args
    commit = imports.StandardImports.commit

    def fixture(self, facts=None):
        doc = document()
        data = doc["research"]["data"]
        next(r for r in data["prices"] if r["date"] == DAY)["volume"] = 0
        data["sources"][0]["actions"] = [dict(date=DAY, kind="dividends", value=2)]
        data["facts"] = facts if facts is not None else [
            dict(metric="revenue", period="2025-06-30", value=50, unit="TWD", start="2025-04-01")]
        self.report(doc, ITEM["stamp"])

    def submit(self, kind, *rows):
        return self.commit(self.args_for(kind, *rows), len(rows))

    def repair(self, options=OPTIONS):
        self.inspect(options)
        return self.read(self.run_job(**self.args))

    def test_reconcile_501_without_inventing_publication(self):
        source = dict(metric="eps", period="2025-06-30", unit="元/股", value=2, obtained=META["obtained"])
        self.fixture([dict(source) for _ in range(486)] +
                     [dict(source, published_at="2030-08-01T10:00:00Z") for _ in range(10)] +
                     [dict(source, period=f"2025-06-0{i}", published_at=FACT["published_at"]) for i in range(1,6)])
        result = self.repair(dict(OPTIONS, kinds=["facts"]))
        audit = result["afterInputs"]["facts"]
        self.assertEqual(audit["total"], 501)
        self.assertEqual(audit["counts"], {"缺發布日或時間無效":486,"發布晚於基準日":10,"採用":5})
        self.assertEqual(sum(r[2] for r in audit["groups"]), 501)
        self.assertIsNone(result["version"])

    def test_volume_payment_and_publication_only_in_frozen_copy(self):
        self.fixture()
        original = self.path.read_bytes()
        for kind,row in (("prices",PRICE),("actions",ACTION),("facts",FACT)):
            self.submit(kind, row)
        result = self.repair(dict(OPTIONS,start=DAY))
        self.assertEqual(result["before"], 0)
        self.assertEqual(result["beforeInputs"]["volume"], [DAY])
        self.assertFalse(result["afterInputs"]["volume"])
        self.assertFalse(result["afterInputs"]["payments"])
        self.assertEqual(len(result["applied"]), 3)
        doc = backtests.packet(self.root, dict(ITEM,version=result["version"]))["data"]
        self.assertEqual(next(r for r in doc["prices"] if r["date"]==DAY)["volume"], 10)
        self.assertEqual(market.evidence(doc)["actions"][0]["payment_date"], PAID)
        fact, = doc["facts"]
        self.assertEqual(event_stream.ready(fact,"TW"), "2025-08-06")
        self.assertEqual(fact["evidence"]["obtained"], META["obtained"])
        self.assertEqual(fact["evidence"]["file_id"], META["file_id"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.repair(dict(OPTIONS,start=DAY))["version"], result["version"])

    def test_unverified_and_conflicts_do_not_fill_fields(self):
        self.fixture()
        for kind, row in (("actions",dict(ACTION,amount=3)), ("prices",dict(PRICE,open=99)),
                          ("facts",dict(FACT,reviewed=False))):
            trial = self.call("preview", **self.args_for(kind,row))
            self.assertEqual(trial["counts"]["add"],0)
        for row in (dict(ACTION,url="https://twse.com.tw.example.org/test"),
                    dict(ACTION,obtained=""), dict(ACTION,file_id=""),
                    dict(FACT,available_at=""),dict(FACT,published_at="")):
            kind = "facts" if "metric" in row else "actions"
            self.assertEqual(self.call("preview",**self.args_for(kind,row))["counts"]["rejected"],1)
        result = self.repair()
        self.assertIsNone(result["version"])
        self.assertEqual(result["beforeInputs"],result["afterInputs"])

    def test_revisions_are_replayed_only_when_known(self):
        self.fixture()
        self.submit("facts", FACT)
        revised = "2025-08-14T16:00:00+08:00"
        self.submit("facts",dict(FACT,version_id="2",value=42,revised_at=revised,available_at=revised))
        result = self.repair(dict(OPTIONS,kinds=["facts"]))
        doc = backtests.packet(self.root, dict(ITEM,version=result["version"]))["data"]
        self.assertEqual(availability.known(doc,"2025-08-13","TW")[0]["value"],50)
        self.assertEqual(availability.known(doc,"2025-08-19","TW")[0]["value"],42)
        self.assertEqual(set(signals.facts(doc,"TW","2025-08-13")),{"2025-08-06"})
        self.assertEqual(result["afterInputs"]["facts"]["counts"],{"採用":1,"舊版修訂":1})

    def test_dividend_preflight_needs_matching_receipt(self):
        self.fixture()
        cfg = dict(ITEM,start="2025-08-04",end="2025-08-29",strategies=["hold","drip"],benchmark="hold",
                   initial=100000,monthly=1000,lot=1,settlement=2,fast=5,slow=20,day=10,fee=0,
                   minimum=0,tax=0,slip=0,allocation=100,participation=10)
        self.assertEqual(backtests.preflight(self.root,cfg)["ready"],["hold"])
        self.submit("actions",ACTION)
        self.assertEqual(backtests.preflight(self.root,cfg)["ready"],["hold"])
        done = self.repair(dict(period="strategy",strategy=cfg,kinds=["actions"]))
        self.assertIn("入帳日",done["strategies"][1]["before"])
        self.assertFalse(done["strategies"][1]["reason"])
        self.assertEqual(backtests.preflight(self.root,dict(cfg,version=done["version"]))["ready"],["hold","drip"])

    def test_preserve_nested_evidence_without_trusting_official_flag(self):
        self.fixture()
        fact = dict(FACT)
        evidence = {key:fact.pop(key) for key in ("url","source","version_id","file_id","obtained","available_at")}
        fact["evidence"] = dict(evidence,official=True)
        trial = self.call("preview",**self.args_for("facts",dict(fact,version_id="other")))
        self.assertEqual(trial["counts"]["rejected"],1)
        self.submit("facts",fact)
        done = self.repair(dict(OPTIONS,kinds=["facts"]))
        applied, = done["applied"]
        self.assertEqual(applied["evidence"]["url"],evidence["url"])
        self.assertFalse(applied["evidence"]["official"])

    def test_contradictory_documents_and_late_receipt(self):
        self.fixture()
        other = dict(FACT,available_at="2025-08-07T09:00:00+08:00")
        trial = self.call("preview",**self.args_for("facts",FACT,other))
        self.assertEqual(trial["counts"]["conflict"],2)
        self.submit("facts",dict(FACT,available_at="2025-09-01T09:00:00+08:00"))
        done = self.repair(dict(OPTIONS,kinds=["facts"]))
        self.assertIsNone(done["version"])
        self.assertIn("可用時間",done["skipped"][0]["reason"])

    def test_mixed_conflict_does_not_publish_partial_version(self):
        self.fixture()
        self.submit("actions",ACTION)
        self.inspect(OPTIONS)
        file = jobs.RepairTests.attachment(self,[bar("2025-08-01",factor=.5)])
        done = self.read(self.run_job(**self.args,files=[file]))
        self.assertTrue(done["conflicts"])
        self.assertIsNone(done["version"])
        self.assertEqual(done["afterInputs"]["payments"],[DAY])

    def test_growth_strategy_unlocks_only_with_single_quarter_inputs(self):
        self.fixture([])
        rows = [dict(FACT, metric=k, unit="%" if k=="operating_margin" else "TWD")
                for k in ("revenue","net_income","operating_margin","operating_cash_flow")]
        rows.extend(dict(r,period="2024-06-30",start="2024-04-01",value=40) for r in rows[:2])
        self.submit("facts", *rows)
        cfg = dict(ITEM,start="2025-08-06",end="2025-08-29",strategies=["growth"],benchmark="hold",
                   initial=100000,monthly=1000,lot=1,settlement=2,fast=5,slow=20,day=1,fee=0,
                   minimum=0,tax=0,slip=0,allocation=100,participation=10,growthFloor=0)
        result = self.repair(dict(period="strategy",strategy=cfg,kinds=["facts"]))
        check, = result["strategies"]
        self.assertTrue(check["before"])
        self.assertFalse(check["reason"],check)
