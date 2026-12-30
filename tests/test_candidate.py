"""Synthetic failure paths for offline release checks."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import release_package as pkg, v2_acceptance as gate


class CandidateTests(unittest.TestCase):
    def test_partial_desktop_failure_retains_completed_rounds(self):
        from contextlib import nullcontext

        def interrupted(executable, profile, port, charts, evidence, bench):
            if bench == "startup":
                return {"cold":123,"warm":45}
            pkg.write(Path(evidence)/"progress.json", dict(stage="5000-2-open", rounds=[{"count":1260}]))
            raise TimeoutError()

        with patch.object(gate.rc, "chart_server", return_value=nullcontext(1234)), \
                patch.object(gate.rc, "browser_check", side_effect=interrupted):
            result = gate.performance("edge")
        self.assertFalse(result["ok"])
        self.assertEqual(result["failedStage"],"budget")
        self.assertEqual(len(result["samples"]),20)
        self.assertEqual(result["partial"]["stage"],"5000-2-open")
        self.assertEqual(result["partial"]["rounds"][0]["count"],1260)

    def test_environment_and_dependency_policy(self):
        with patch.dict(os.environ, {"TEST_PASSWORD":"x", "TEST_API_KEY":"x", "GH_TOKEN":"x"}, clear=True):
            gate.rc.sanitize()
            self.assertEqual(set(os.environ), {"HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"requirements-acceptance.txt").write_text("example==1.0\n")
            (root/"requirements-all.txt").write_text("other>=2\n")
            with self.assertRaises(ValueError):
                gate.pins(root)

    def test_skips_missing_packages_and_drift_fail_closed(self):
        rc = gate.rc
        with patch.object(rc.ui_bundle, "ASSETS") as assets, patch.object(rc.unittest.defaultTestLoader, "discover"), \
                patch.object(rc.unittest, "TextTestRunner") as runner, patch.object(rc.sys, "addaudithook"), \
                patch.object(rc.metadata, "version") as version, patch.dict(os.environ):
            assets.glob.return_value = []
            result = runner.return_value.run.return_value
            result.testsRun, result.skipped, result.failures, result.errors = 1, [], [], []
            result.wasSuccessful.return_value = True
            version.side_effect = rc.metadata.PackageNotFoundError
            missing = rc.run_suite()
            self.assertFalse(missing["ok"])
            self.assertIsNone(missing["dependencyDifferences"][0]["installed"])
            version.side_effect = lambda name:"0"
            self.assertFalse(rc.run_suite()["ok"])
            version.side_effect = gate.pins().__getitem__
            self.assertTrue(rc.run_suite()["ok"])
            result.skipped = [(self, "unsupported")]
            self.assertFalse(rc.run_suite()["ok"])

    def test_required_samples_strict_limits_and_duplicate_requests(self):
        start = {key:gate.percentile(range(1,21)) for key in ("cold", "warm")}
        rounds = [dict(count=size, round=i, digest="fixture", queries=1, longTasks=[200],
                       **{k:dict(n=n, p95=limit-1) for k,(n,limit) in gate.BUDGETS.items()})
                  for size in gate.COUNTS for i in range(1,4)]
        self.assertEqual(gate.violations(start, rounds), [])
        start["cold"]["p95"] = 3000
        rounds[0]["cursor"]["n"] -= 1
        rounds[1]["zoom"]["p95"] = 100
        rounds[2].update(longTasks=[201], queries=2, digest="other")
        self.assertEqual(len(gate.violations(start, rounds[:-1])), 7)

    def test_offline_recheck_rejects_mismatched_sources_and_modified_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root, commit = Path(temp), "a"*40
            for name in ("candidate", "rollback"):
                version = "1.49.0" if name=="rollback" else pkg.updates.current()["version"]
                with ZipFile(root/(name+".zip"), "x") as out:
                    out.writestr(pkg.updates.CATALOG, f'RELEASES=(release("{version}", "Demo", ("One","start")),)')
            for name in ("sbom.json", "licenses.tsv", "changes.md"):
                (root/name).write_text("{}")
            pkg.write(root/"checks.json", dict(commit=commit, version=pkg.updates.current()["version"], ok=False))
            expected = pkg.seal(root, commit)
            with patch.object(pkg, "git", side_effect=AssertionError):
                self.assertFalse(pkg.verify(root, commit, expected)["ok"])
                for sha, digest in (("b"*40, expected), (commit, "0"*64)):
                    with self.assertRaises(ValueError):
                        pkg.verify(root, sha, digest)
                (root/"rollback.zip").write_bytes(b"broken")
                with self.assertRaises(ValueError):
                    pkg.verify(root, commit, expected)
                with self.assertRaises(ValueError):
                    pkg.updates.validate(json.loads((root/"candidate.json").read_bytes()))
