"""Synthetic offline handoff, no release, no real operator approval."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import release_package as pkg, release_review as review, v2_acceptance as gate

COMMIT = "c"*40
VERSION = "2.0.0"
HASH = "f"*64


def restored(version=VERSION):
    proof = dict(checksum=HASH, trades=HASH, html=HASH, report=HASH, backup=HASH, run="synthetic")
    return dict(ok=True, steps={key:dict(version=v,evidence=proof.copy()) for key,v in
                                (("save","1.49.0"), ("trial",version), ("reopen","1.49.0"))})


def checks():
    tests = dict(ok=True,tests=3,skipped=[],failures=[],scripts=1,dependencyDifferences=[])
    trace = dict(html=HASH,trade=HASH)
    screen = dict(ok=True,blocked=0,originalTrace=trace,restoredTrace=trace,
                  chartViews=19,views=[],keys=[],browser="edge")
    batch = dict(ok=True,cold=dict(count=2,sha256=HASH),warm=dict(count=2,sha256=HASH))
    stress = dict(ok=True,batch=batch,candidates=batch,inputDigest=HASH)
    source = dict(commit=COMMIT,version=VERSION,build="demo",suiteDigest=HASH)
    metrics = dict(query=dict(n=10,p95=100),projection=dict(n=10,p95=2),render=dict(n=10,p95=20))
    comparisons = [dict(count=n, pages=2 if n==20 else 1, common=120, cold=metrics, warm=metrics,
                        duplicates=0, ok=True, blocked=0, projectionAndCancel=n==1) for n in (1,5,20)]
    regression = dict(ok=True,**source,mode="release",schema=1,python="3",sqlite="3",node="24",
                      endCommit=COMMIT,endBuild="demo",endSuiteDigest=HASH,
                      stages=dict(offline=tests,stress=stress,browser=screen,linked=dict(ok=True,blocked=0),
                                  comparison=dict(ok=True,runs=comparisons)))
    probe = dict(probe=dict(reason="ok",status=200,ms=10))
    sample = dict(ok=True,blocked=0,browser="edge",cold=100,warm=100,probes=[probe]*2)
    rounds = [dict(count=size,round=i,digest=HASH,queries=1,longTasks=[],
                   **{k:dict(n=n,p95=10) for k,(n,_) in gate.BUDGETS.items()})
              for size in gate.COUNTS for i in range(1,4)]
    perf = dict(ok=True,blocked=0,browser="edge",violations=[],rounds=rounds,
                startup={k:gate.percentile([100]*20) for k in ("cold","warm")},
                samples=[sample]*20,probes=[probe]*12)
    return dict(ok=True,failed=[],**source,stages=dict(quick=deepcopy(tests),regression=regression,
                                                       restore=restored(),performance=perf))


def approved(target):
    form = review.template(*target)
    form.update(owner="test-only",reviewedAt="2026-01-01T12:00:00Z",decision="approved",openP0=0,
                p0Evidence="fixture",cleanDesktop=True,desktopEvidence="fixture",rollbackCopy=True,
                rollbackEvidence="fixture")
    for row in form["rights"].values():
        row.update(status="approved",reviewer="synthetic",evidence="test-only")
    return form


class ReviewTests(unittest.TestCase):
    def test_only_complete_review_for_the_same_stable_source(self):
        target = COMMIT, VERSION, HASH
        form = approved(target)
        self.assertTrue(review.decision(form,*target,{},restored())["releaseReady"])
        for field,value in (("openP0",1),("openP0",False),("owner"," "),("decision","pending"),
                            ("reviewedAt",""),("cleanDesktop",1),("rollbackCopy",False),
                            ("rollbackEvidence",""),("p0Evidence","")):
            with self.subTest(field=field):
                self.assertTrue(review.blockers(dict(form,**{field:value}),*target))
        for name in review.RIGHTS:
            incomplete = deepcopy(form)
            incomplete["rights"][name]["status"] = "pending"
            self.assertTrue(review.blockers(incomplete,*target))
        for field in ("commit","version","manifest"):
            with self.assertRaises(ValueError):
                review.blockers(dict(form,**{field:"other"}),*target)
        beta = COMMIT,"2.0.0.beta.9",HASH
        self.assertFalse(review.decision(approved(beta),*beta,{},restored(beta[1]))["releaseReady"])

    def test_green_summary_never_hides_rejections(self):
        self.assertEqual(review.check_acceptance(checks())["tests"],3)
        for path, value in (
                ("quick.skipped", ["case"]),
                ("regression.stages.offline.dependencyDifferences", ["drift"]),
                ("regression.endCommit", "d"*40),
                ("regression.stages.linked.blocked", 1),
                ("regression.stages.comparison.runs", []),
                ("performance.probes", []),
                ("performance.violations", ["latency"]),
                ("restore.steps.trial.evidence.trades", "a"*64),
                ("restore.steps.reopen.version", VERSION)):
            with self.subTest(path=path), self.assertRaises(ValueError):
                data = checks()
                obj = data["stages"]
                *parts, key = path.split(".")
                for name in parts:
                    obj = obj[name]
                obj[key] = value
                review.check_acceptance(data)

    def test_real_comparison_requires_all_sizes_and_cold_warm_samples(self):
        for field,value in (("duplicates",1), ("pages",1), ("common",0), ("blocked",1)):
            data = checks()
            runs = data["stages"]["regression"]["stages"]["comparison"]["runs"]
            runs[-1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                review.check_acceptance(data)
        for phase in ("cold","warm"):
            data = checks()
            runs = data["stages"]["regression"]["stages"]["comparison"]["runs"]
            runs[0][phase]["query"]["p95"] = 500
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                review.check_acceptance(data)

    def test_verified_copy_offline_record_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as t, patch.object(pkg,"git",side_effect=AssertionError):
            root = Path(t)
            for name,ver in (("candidate",VERSION), ("rollback","1.49.0")):
                with ZipFile(root/(name+".zip"),"x") as out:
                    out.writestr(pkg.updates.CATALOG,f'RELEASES=(release("{ver}", "Demo", ("One","start")),)')
                    out.writestr("requirements-acceptance.txt","demo==1\n")
            (root/"changes.md").write_text("demo")
            items = [dict(name="demo",version="1",properties=[{"name":"quantpilot:installed","value":"1"}]),
                     dict(name="echarts",version="2"), dict(name="lightweight-charts",version="3")]
            pkg.write(root/"sbom.json",dict(components=items))
            (root/"licenses.tsv").write_text("name\tversion\ndemo\t1\necharts\t2\nlightweight-charts\t3\nQuantPilot\t2.0.0\n")
            pkg.write(root/"checks.json",checks())
            with patch.object(pkg.updates,"current",return_value={"version":VERSION}):
                target = COMMIT, VERSION, pkg.seal(root,COMMIT)
            path = root/"review.json"
            with patch.object(review.rollback_check,"drill",return_value=restored()) as drill:
                record, digest = review.assess(root,*target,approved(target),path)
                self.assertTrue(record["releaseReady"])
                self.assertNotEqual(root,drill.call_args.args[0])
                with self.assertRaises(FileExistsError):
                    review.assess(root,*target,approved(target),path)
                with self.assertRaises(ValueError):
                    review.assess(root,COMMIT,VERSION,HASH,approved((COMMIT,VERSION,HASH)),root/"other.json")
                drill.assert_called_once()
            self.assertTrue(review.verify(root,*target,path,digest)[0]["releaseReady"])
            record["review"]["openP0"] = 2
            pkg.write(path,record)
            for pinned in (digest, pkg.digest(path)):
                with self.assertRaises(ValueError):
                    review.verify(root,*target,path,pinned)
            (root/"rollback.zip").write_bytes(b"bad")
            with self.assertRaises(ValueError):
                review.verify(root,*target,path,pkg.digest(path))

    def test_reject_duplicate_fields(self):
        with self.assertRaises(ValueError):
            review.unique([("openP0",1),("openP0",0)])
