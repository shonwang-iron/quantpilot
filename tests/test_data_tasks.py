"""Local task recovery checks with deterministic stage barriers and synthetic reports."""
from copy import deepcopy
import errno
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from quantpilot.research import data_tasks, task_steps, transfer
from tests.test_data_health import STAMP
from tests.test_research_history import TARGET, bar, document

ITEM = dict(key="TW-2330", stamp=STAMP)
OPTIONS = dict(period="custom", start="2025-07-31", end="2025-08-04", kinds=["prices"])


class DataTaskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "research_output"
        self.report = self.root / ITEM["key"] / STAMP / "report.json"
        self.report.parent.mkdir(parents=True)
        self.report.with_name("dashboard.html").touch()
        transfer.write_atomic(self.report, document())
        self.center = data_tasks.TaskCenter(self.root)
        self.addCleanup(self.center.close)

    def get(self, op="status", **kwargs):
        return self.center.exchange(dict(op=op, id=self.ident, **kwargs))

    def start(self, items, op="start"):
        job = self.center.exchange(dict(op=op, items=items, options=OPTIONS))
        self.ident = job["id"]
        self.assertIsNone(job["total"])
        return job

    def finish(self):
        self.center.worker.join(8)
        self.assertFalse(self.center.running())
        return self.get()

    def test_mixed_health_retry_caps_and_result_integrity(self):
        self.start([ITEM, dict(key="MISSING")])
        job = self.finish()
        self.assertEqual((job["done"],job["total"],job["gaps"],job["unknown"]), (2,2,1,1))
        self.assertEqual(job["counts"], dict(success=1,conflict=0,skipped=0,failed=1))
        self.assertEqual(self.get("result", index=0)["groups"][0]["counts"]["缺漏"], 1)
        log = self.get("log")
        self.assertEqual([e["stage"] for e in log["events"]][1:7],
                         ["掃描","讀取本機檔案","清洗","驗證","另存","重驗"])
        self.assertNotIn("digest", log["items"][0])
        with patch.object(task_steps, "health", wraps=task_steps.health) as check:
            for n in range(data_tasks.RETRIES):
                self.get("retry")
                self.assertEqual(self.finish()["items"][1]["retries"],n+1)
            self.assertEqual(check.call_count,data_tasks.RETRIES)
            with self.assertRaises(ValueError):
                self.get("retry")
        transfer.write_atomic(self.center.folder(self.ident)/"0.json", {})
        with self.assertRaisesRegex(ValueError,"校驗"):
            self.get("result",index=0)

    def suspend(self, op):
        entered, proceed = threading.Event(), threading.Event()
        original = self.center.step

        def block(job, i, stage, **kwargs):
            if i == 1 and stage == "重驗":
                entered.set()
                proceed.wait(8)
            original(job, i, stage, **kwargs)

        with patch.object(self.center, "step", block):
            self.start([ITEM, ITEM])
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.get()["done"],1)
                with self.assertRaises(ValueError):
                    self.get("start", items=[ITEM])
                self.get(op)
            finally:
                proceed.set()
            job = self.finish()
        self.assertEqual(job["done"], 1)
        with self.assertRaisesRegex(ValueError,"重驗"):
            self.get("result",index=1)
        return job

    def test_pause_cancel_resume_only_unfinished_after_restart(self):
        self.assertEqual(self.suspend("pause")["state"],"paused")
        self.assertEqual(self.get("cancel")["state"],"cancelled")
        self.center = data_tasks.TaskCenter(self.root)
        self.addCleanup(self.center.close)
        self.assertEqual(self.get("list")["jobs"][0]["id"], self.ident)
        with patch.object(task_steps, "health", wraps=task_steps.health) as check:
            self.get("resume")
            self.assertEqual(self.finish()["counts"]["success"],2)
            self.assertEqual(check.call_count,1)

    def test_cancel_during_write_and_crash_recovery(self):
        before = self.report.read_bytes()
        self.assertEqual(self.suspend("cancel")["state"],"cancelled")
        path = self.center.folder(self.ident)/"task.json"
        transfer.write_atomic(path,dict(transfer.load(path),state="running"))
        self.assertEqual(self.get()["state"],"interrupted")
        self.assertFalse(self.center.running())
        self.get("resume")
        self.assertEqual(self.finish()["done"],2)
        self.assertEqual(self.report.read_bytes(),before)

    def test_damaged_checkpoint_is_reported_on_resume(self):
        self.suspend("pause")
        transfer.write_atomic(self.center.folder(self.ident)/"0.json", {})
        self.get("resume")
        self.assertEqual(self.finish()["counts"]["failed"],1)
        self.get("retry")
        self.assertEqual(self.finish()["counts"]["success"],2)

    def test_bounded_busy_backoff_and_resume(self):
        with patch.object(task_steps, "health", side_effect=BlockingIOError(errno.EAGAIN,"busy")), \
                patch.object(self.center.stop,"wait",return_value=False) as wait:
            self.start([ITEM])
            job = self.finish()
            self.assertEqual(job["counts"]["failed"],1)
            self.assertEqual([c.args[0] for c in wait.call_args_list],[1,2])

    def test_exchange_candidates_conflicts_skips_and_invalid_files_are_isolated(self):
        before = self.report.read_bytes()
        initial = transfer.exchange(self.root, dict(ITEM, **OPTIONS))
        candidate, conflict, invalid = (deepcopy(initial) for _ in range(3))
        candidate["data"]["prices"].append(bar(TARGET))
        conflict["data"]["prices"][0]["close"] += 5
        invalid["data"]["prices"][0]["close"] = 0
        files = [dict(name=f"{n}.json",content=json.dumps(obj))
                 for n,obj in enumerate([candidate, conflict, initial, invalid])]
        self.start(files+[dict(name="bad.json",content="{")], "import")
        job = self.finish()
        self.assertEqual(job["counts"],dict(success=1, conflict=1, skipped=1, failed=2))
        self.assertEqual(self.get("result",index=0)["candidates"]["prices"],[bar(TARGET)])
        self.assertEqual(job["items"][0]["gaps"],1)
        self.assertEqual(self.report.read_bytes(),before)
        self.assertNotIn("close",json.dumps(self.get("log")))

    def test_output_is_private_and_environment_scoped(self):
        self.start([ITEM])
        self.finish()
        other = data_tasks.TaskCenter(self.root.parent/"elsewhere")
        for ident in ["../",self.ident,None]:
            with self.assertRaises(ValueError):
                other.exchange(dict(op="status",id=ident))
        with self.assertRaises(ValueError):
            self.get("result",index=-1)
        with self.assertRaises(ValueError):
            self.get("import",items=[dict(name="../report.json",content="{}")])
