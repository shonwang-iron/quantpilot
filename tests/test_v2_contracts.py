"""V1 golden fixtures and V2 offline contracts, no network or user data."""
import ast
from datetime import timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from quantpilot.domain import calendar_import, indicators, manifest, price_basis, sessions
from quantpilot.quant import catalog
from quantpilot.quant.catalog import frozen
from quantpilot.quant.execution import replay, simulate
from quantpilot.quant.strategies.technical import Indicator
from quantpilot.research import analysis, availability, technicals
from tests.session_samples import dates
from tests.test_point_in_time import fact
from tools import baseline

GOLD = Path(__file__).parent / "golden"


def fixture():
    return json.loads((GOLD / "v1-ledger.json").read_text(encoding="utf-8"))


def ledger(f):
    return simulate(f["asset"], f["prices"], f["orders"], f["actions"], f["settings"])


def replay_pair(root):
    f = fixture()
    key = "TW-2330"
    actions = [dict(date=a["ex_date"], kind=a["kind"], value=a.get("amount", a.get("ratio")),
                    payment_date=a.get("payment_date")) for a in f["actions"]]
    ref = dict(kind="價格", title="日線", series="history", actions=actions)
    rows = f["prices"]
    start, end = rows[0]["date"], rows[-1]["date"]
    packet = dict(key=key, stamp="v1", asset=f["asset"], calendar=sessions.VERSION,
                  cutoff=end, data=dict(prices=rows, sources=[ref]))
    version = frozen.remember(root, packet)
    cfg = dict(key=key, start=start, end=end, orders=f["orders"], settings=f["settings"],
               verified_raw_splits=True)
    return version, cfg


class Contracts(unittest.TestCase):
    def test_research_chart_and_strategy_same_seed_after_warmup(self):
        values = [100+i*4%13 for i in range(35)]
        rows = [dict(date=d, adjusted=p, close=p) for d, p in zip(dates(35, "2026-12-18"), values)]
        old = indicators.LEGACY_CHART
        self.assertIsNone(analysis.technical(rows[:34], indicator_version=old)["macd"])
        legacy = technicals.timeline(rows, indicator_version=old)[-1]
        self.assertAlmostEqual(legacy["dif"], .43547837490605446, delta=1e-9)
        self.assertAlmostEqual(legacy["signal"], .61755848422771, delta=1e-9)
        chart = technicals.timeline(rows)
        for version in (indicators.VERSION, indicators.LEGACY_STRATEGY):
            model = Indicator("macd", dict(fast=12, slow=26, indicatorVersion=version))
            for i, p in enumerate(values):
                result = model.push(p, None)
                if i < 33:
                    self.assertFalse(result)
                    self.assertNotIn("dif", chart[i])
                    continue
                expected = ((.12067184669449205, .08719822607806786) if i == 33 else
                            (.10142424230768654, .09004342932399159))
                research = analysis.technical(rows[:i+1])
                for pair in ((result["value"], result["threshold"]), (chart[i]["dif"], chart[i]["signal"]),
                             (research["macd"], research["macd_signal"])):
                    for a, b in zip(pair, expected):
                        self.assertAlmostEqual(a, b, delta=1e-9)
        for cut in (8, 28, 34):
            model = Indicator("macd", dict(fast=12, slow=26))
            for i, p in enumerate(values):
                result = model.push(2*p if i < cut else p, 2 if i == cut else None)
            self.assertAlmostEqual(result["value"], chart[-1]["dif"], delta=1e-9)

    def test_same_second_and_after_hours_revision(self):
        old = fact(1, version_id="a", historical_available_at="2026-11-06T01:00:00Z")
        new = dict(old, value=9, version_id="b", revised_at="2026-12-17T10:00:00+08:00")
        data = dict(facts=[new, old])
        for time, expected in (("01:59:59", old), ("02:00:00", old), ("02:00:01", new)):
            selected, audit = availability.select(data, "2026-12-17", "TW", historical=True,
                                                  decision="2026-12-17T"+time+"Z")
            self.assertEqual(selected, [expected])
            self.assertEqual(audit["timing"]["readyUtc"][0], "2026-12-17T02:00:00+00:00")
        new["revised_at"] = "2026-12-17T16:00:00+08:00"
        for day, expected in (("2026-12-17", old), ("2026-12-18", new)):
            selected, _ = availability.select(data, day, "TW", historical=True, decision=day+"T05:30:00Z")
            self.assertEqual(selected, [expected])
        self.assertIsNone(availability.available(new, "TW"))
        self.assertIsNone(availability.available(dict(new, revised_at="2026-12-17T16:00:00"),
                                                 "TW", historical=True))
        self.assertEqual(old["value"], 1)
        untimed = dict(new, published_at="2026-12-17T10:00:00+08:00", revised_at="2026-12-17")
        self.assertEqual(availability.published(dict(untimed, market="TW")), "2026-12-17")
        self.assertEqual(availability.reaction(untimed, "TW"), "2026-12-18")

    def test_news_final_availability_includes_late_revision(self):
        from quantpilot.compare import load_news
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "news.csv"
            header = "available_at,text,revised_at\n"
            path.write_text(header+"2026-12-01T01:00:00Z,item,2026-12-01T11:00:00+08:00\n", encoding="utf-8")
            self.assertEqual(load_news(path)[0]["_time"].hour, 3)
            path.write_text(header+"2026-12-01T01:00:00Z,item,2026-12-01\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_news(path)

    def test_raw_ledger_and_delayed_payment(self):
        f = fixture()
        result = ledger(f)
        self.assertEqual(catalog.digest(result), f["digest"])
        self.assertEqual(result["summary"], f["summary"])
        self.assertEqual([r["receivable"] for r in result["equity"]][2:5], ["16", "16", "0"])
        self.assertEqual(result["equity"][3]["available"], "199")
        self.assertEqual(result["equity"][4]["incomePaid"], "16")
        self.assertEqual(price_basis.factor(f["prices"][0]), .49)
        self.assertIsNone(price_basis.factor(dict(f["prices"][0], unadjusted=True)))
        # Reinvest on the ex-date using adjusted prices. Never add the 16 again.
        reference = price_basis.describe(f["prices"][1:5])
        self.assertAlmostEqual(reference["providerAdjustedReturnPct"], 100*((16+16/49)*55/800-1))
        self.assertFalse(reference["extraDividendsOnAdjusted"])
        f["actions"][1]["payment_date"] = None
        self.assertEqual(ledger(f)["equity"][-1]["receivable"], "16")
        f["prices"][0]["price_basis"] = "adjusted"
        with self.assertRaises(ValueError):
            ledger(f)

    def test_exchange_review_and_previous_snapshot(self):
        change = dict(market="US", source="https://www.nyse.com/markets/hours-calendars",
                      published_at="2026-12-10T09:00:00-05:00", days={"2026-12-15": "休市"})
        packet, diff = calendar_import.preview(change, b"synthetic", sessions)
        self.assertEqual(diff["changes"][0]["before"], "開市")
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(ValueError):
                calendar_import.save(packet, "stale", name)
            path = calendar_import.save(packet, diff["approval"], name)
            code = """from quantpilot.domain import sessions as s
print(s.verified('2026-12-15','US'),s.boundary('2026-12-24','US').hour,s.verified('2034-01-03','US'))"""
            self.assertEqual(subprocess.check_output([sys.executable, "-B", "-c", code],
                env=dict(os.environ, QUANTPILOT_CALENDAR=str(path)), text=True).strip(), "False 13 False")
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises((ValueError, KeyError)):
                calendar_import.restore(path, sessions.VERSION, sessions.CALENDARS)
        self.assertTrue(sessions.verified("2026-12-15", "US"))
        for stamp, hour in (("2026-07-06", 20), ("2026-12-15", 21)):
            self.assertEqual(sessions.boundary(stamp, "US").astimezone(timezone.utc).hour, hour)
        for bad in (dict(change, source="https://www.nyse.com.invalid/x"),
                    dict(change, days={"2029-01-02": "開市"})):
            with self.assertRaises(ValueError):
                calendar_import.preview(bad, b"test", sessions)

    def test_run_identity_git_and_distribution(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            version, cfg = replay_pair(root)
            for revision in ("未知", "a"*40):
                with patch.object(manifest.ports, "git_revision", return_value=revision):
                    def run(config):
                        result = replay.run(root, version, config)["result"]
                        return manifest.read(result)
                    a = run(cfg)
                    self.assertEqual(a, run(cfg))
                    self.assertNotEqual(a["digest"], run(dict(cfg, orders=[]))["digest"])
                    self.assertEqual(a["inputs"], [version])
                    if revision == "未知":
                        self.assertEqual(a["source"]["kind"], "distribution")
                    elif (manifest.ROOT.parent / ".git").exists():
                        self.assertEqual(a["source"]["commit"], revision)
                    a["model"] = {}
                    with self.assertRaises(ValueError):
                        manifest.read(dict(runManifest=a))
        self.assertEqual(manifest.read({})["schema"], 0)

    def test_core_import_direction_and_isolated_replay(self):
        for folder in ("domain", "quant"):
            for file in (manifest.ROOT / folder).rglob("*.py"):
                tree = ast.parse(file.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                        self.assertFalse(any("research" in n.split(".") for n in names), file)
        code = """import sys, tempfile, json
from pathlib import Path
from quantpilot.quant import catalog
from quantpilot.quant.execution import simulate
f=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
result=simulate(f['asset'],f['prices'],f['orders'],f['actions'],f['settings'])
assert not any(k.startswith('quantpilot.research') for k in sys.modules)
print(catalog.digest(result))"""
        self.assertEqual(subprocess.check_output([sys.executable, "-B", "-c", code, str(GOLD/"v1-ledger.json")],
                                                 text=True).strip(), fixture()["digest"])

    def test_baseline_rejects_skipped_and_unstable_evidence(self):
        expected = json.loads((GOLD/"v1-release.json").read_text(encoding="utf-8"))["stable"]
        data = dict(expected, mode="release", ok=True, endCommit=expected["commit"],
                    endBuild=expected["build"], endSuiteDigest=expected["suiteDigest"])
        trace = {k: expected[k] for k in ("trade", "html")}
        stress = dict(ok=True, inputDigest=expected["inputDigest"])
        for k in ("batch", "candidates"):
            stress[k] = dict(ok=True, cold=expected[k], warm=expected[k].copy())
        tests = dict(ok=True, tests=544, scripts=38, skipped=[], failures=[], dependencyDifferences=[])
        browser = dict(expected, ok=True, originalTrace=trace, restoredTrace=trace, blocked=0)
        data["stages"] = dict(stress=stress, browser=browser, offline=tests)
        self.assertEqual(baseline.summary(data), expected)
        tests["skipped"].append("test")
        with self.assertRaises(ValueError):
            baseline.summary(data)
        tests["skipped"].clear()
        stress["batch"]["warm"]["count"] += 1
        with self.assertRaises(ValueError):
            baseline.summary(data)
