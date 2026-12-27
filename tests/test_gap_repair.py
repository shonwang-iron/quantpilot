"""Synthetic daily bars, offline files and mocked public price windows."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from quantpilot.quant.catalog import frozen
from quantpilot.research import backtests, data_tasks, gap_repair, providers, transfer
from tests.test_data_tasks import ITEM, OPTIONS
from tests.test_research_history import TARGET, bar, document


class RepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "research_output"
        self.center = data_tasks.TaskCenter(self.root)
        self.addCleanup(self.center.close)
        self.path = self.report(document(), ITEM["stamp"])

    def report(self, doc, stamp="20261217T210000000000Z"):
        path = self.root / ITEM["key"] / stamp / "report.json"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.with_name("dashboard.html").touch()
        transfer.write_atomic(path, doc)
        return path

    def run_job(self, **body):
        job = self.center.exchange(body)
        self.center.worker.join(10)
        self.assertFalse(self.center.running())
        result = self.center.exchange(dict(op="status", id=job["id"]))
        self.assertEqual(result["state"], "completed",result)
        return result

    def read(self, job):
        self.assertFalse(job["items"][0]["error"],job["items"][0])
        return self.center.exchange(dict(op="result",id=job["id"],index=0))

    def inspect(self, options=None):
        job = self.run_job(op="start",items=[ITEM],options=options or OPTIONS)
        self.health = self.read(job)
        self.args = dict(op="repair",id=job["id"],index=0,fingerprint=self.health["repair"]["fingerprint"])

    def attachment(self, rows, **fields):
        doc = gap_repair.template(self.health,self.health["repair"]["days"])
        doc["data"]["prices"] = rows
        doc["priceEvidence"].update(source="測試",url="https://example.org/test",actions=[],
                                    obtained="2025-08-05T22:00:00+00:00")
        return dict(name="bars.json",content=json.dumps(dict(doc,**fields)))

    def test_no_network_template_then_fill_and_repeat(self):
        original = self.path.read_bytes()
        self.inspect(dict(OPTIONS,end="2026-12-18"))
        with patch.object(providers.Client,"get",side_effect=AssertionError("network")):
            empty = self.read(self.run_job(**self.args))
            self.assertEqual(empty["remaining"],[TARGET])
            self.assertIsNone(empty["version"])
            self.assertIsNone(empty["template"]["data"]["prices"][0]["close"])
            files = [self.attachment([bar(TARGET)])]
            done = self.read(self.run_job(**self.args, files=files))
            again = self.read(self.run_job(**self.args, files=files))
        self.assertEqual(done["version"],again["version"])
        self.assertEqual(done["sample"]["count"],507)
        self.assertEqual(done["remaining"],[])
        self.assertTrue(any(r["before"] and not r["reason"] for r in done["strategies"]))
        self.assertEqual(len(frozen.versions(self.root,ITEM["key"])),1)
        self.assertEqual(self.path.read_bytes(),original)
        obj = backtests.packet(self.root,dict(ITEM,version=done["version"]))
        self.assertEqual(obj["data"]["gapRepair"]["evidence"][TARGET]["origin"],"bars.json")

    def test_previous_report_and_contiguous_gap(self):
        old = document()
        old["research"]["data"]["prices"].append(bar(TARGET))
        self.report(old)
        doc = document()
        doc["research"]["data"]["prices"].remove(bar("2025-07-31"))
        self.report(doc,ITEM["stamp"])
        self.inspect()
        self.assertEqual(self.health["repair"]["ranges"],[["2025-07-31",TARGET]])
        result = self.read(self.run_job(**self.args))
        self.assertEqual(result["added"],["2025-07-31",TARGET])
        self.assertEqual(result["publicCalls"],0)
        self.assertEqual(result["remaining"],[])

    def test_bad_rows_conflicts_and_actions_are_not_frozen(self):
        self.inspect()
        for rows in ([bar(TARGET,2)],[dict(bar(TARGET),volume=0)],
                     [bar(TARGET),dict(bar(TARGET),volume=15)]):
            result = self.read(self.run_job(**self.args,files=[self.attachment(rows)]))
            self.assertIn(TARGET,result["conflicts"])
            self.assertIsNone(result["version"])
        for overrides in (dict(actions=[dict(date=TARGET)]),dict(obtained="2025-08-01T02:00:00Z")):
            item = self.attachment([bar(TARGET)])
            doc = json.loads(item["content"])
            doc["priceEvidence"].update(overrides)
            item.update(content=json.dumps(doc))
            self.assertIn(TARGET,self.read(self.run_job(**self.args,files=[item]))["conflicts"])
        self.assertEqual(frozen.versions(self.root, ITEM["key"]),[])

    def test_stale_and_currency_mismatch(self):
        self.inspect()
        wrong = self.attachment([bar(TARGET)],currency="USD")
        self.assertIn("幣別",self.run_job(**self.args,files=[wrong])["items"][0]["error"])
        self.report(document(factor=2),ITEM["stamp"])
        self.assertIn("重新健檢",self.run_job(**self.args)["items"][0]["error"])

    def test_opt_in_public_merges_window_and_rechecks_anchors(self):
        doc = document()
        doc["research"]["data"]["prices"].remove(bar("2025-07-31"))
        self.report(doc,ITEM["stamp"])
        self.inspect()
        with self.assertRaisesRegex(ValueError,"另行確認"):
            self.center.exchange(dict(self.args,public=True))
        rows = [bar(d) for d in ["2025-07-30","2025-07-31",TARGET,"2025-08-04"]]
        ref = providers.evidence("日線","https://example.org","測試",actions=[])
        with patch.object(providers,"yahoo_prices",return_value=(rows,ref)) as get:
            result = self.read(self.run_job(**self.args,public=True,confirmPublic=True))
            self.assertEqual(get.call_count,1)
            self.assertEqual(get.call_args.kwargs["window"],("2025-07-30","2025-08-04"))
            self.assertEqual(result["remaining"],[])

    def test_strategy_includes_warmup_without_changing_period(self):
        cfg = dict(ITEM,start="2025-08-04",end="2025-08-08",strategies=["hold","ma"],benchmark="hold",
                   initial=100000, monthly=1000, lot=1, settlement=2, fast=5, slow=20, day=1, fee=0,
                   minimum=0, tax=0, slip=0, allocation=100, participation=10,
                   verified_raw_splits=False,assume_no_actions=False)
        self.inspect(dict(period="strategy",strategy=cfg))
        self.assertEqual(self.health["repair"]["days"],[TARGET])
        result = self.read(self.run_job(**self.args,files=[self.attachment([bar(TARGET)])]))
        self.assertEqual(result["config"],cfg)
        hold, ma = result["strategies"]
        self.assertFalse(hold["before"],hold)
        self.assertIn("暖機",ma["before"])
        self.assertFalse(ma["reason"],ma)

    def test_cancel_at_recheck_does_not_publish(self):
        self.inspect()
        step = self.center.step
        def cancel(job,index,stage,**info):
            if stage=="重驗":
                self.center.exchange(dict(op="cancel",id=job["id"]))
            step(job,index,stage,**info)
        with patch.object(self.center,"step",cancel):
            job = self.center.exchange(dict(self.args,files=[self.attachment([bar(TARGET)])]))
            self.center.worker.join(5)
        status = self.center.exchange(dict(op="status",id=job["id"]))
        self.assertEqual(status["state"],"cancelled")
        self.assertEqual(frozen.versions(self.root, ITEM["key"]),[])

    def test_network_retries_need_new_consent(self):
        self.inspect()
        with patch.object(providers,"yahoo_prices",side_effect=OSError("offline")):
            job = self.run_job(**self.args,public=True,confirmPublic=True)
        self.assertEqual(job["counts"]["failed"],1)
        with self.assertRaisesRegex(ValueError,"再次確認"):
            self.center.exchange(dict(op="retry",id=job["id"]))

    def test_edge_gap_requires_manual_period_review(self):
        self.inspect(dict(OPTIONS,start="2024-01-02",end="2024-01-05"))
        result = self.read(self.run_job(**self.args))
        self.assertTrue(result["remaining"])
        self.assertIsNone(result["version"])
        self.assertTrue(all("兩側" in reason for reason in result["reasons"].values()))

    def test_repaired_rows_carry_forward_with_same_version(self):
        self.inspect()
        job = self.run_job(**self.args,files=[self.attachment([bar(TARGET)])])
        done = self.read(job)
        self.assertEqual(self.read(self.run_job(**self.args))["version"],done["version"])
        self.assertEqual(len(frozen.versions(self.root,ITEM["key"])),1)

    def test_transaction_failure_keeps_original(self):
        original = self.path.read_bytes()
        self.inspect()
        with patch.object(frozen,"read",side_effect=ValueError("重驗失敗")):
            job = self.run_job(**self.args,files=[self.attachment([bar(TARGET)])])
        self.assertEqual(job["counts"]["failed"],1)
        self.assertEqual(frozen.versions(self.root, ITEM["key"]),[])
        self.assertEqual(self.path.read_bytes(),original)
