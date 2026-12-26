import json
import sqlite3
import tempfile
import unittest
import zlib
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.research import availability, cli, history, providers, sessions, simulation, workspace
from tests.session_samples import dates

TW = dict(market="TW", symbol="2330", currency="TWD", name="測試", type="股票")
US = dict(market="US", symbol="AAPL", currency="USD", name="Test", type="股票")
TARGET = "2025-08-01"


def bar(day, factor=1):
    return dict(date=day, open=100, high=101, low=99, close=100, volume=10,
                adjusted=100*factor, unadjusted=False)


def document(asset=TW, factor=1):
    days = dates(169, "2025-07-31", asset["market"]) + dates(337, "2025-08-04", asset["market"], forward=True)
    source = providers.evidence("歷史日線", "https://example.org/history", "測試", kind="價格",
                                series="history", missing=[TARGET], actions=[])
    return dict(asset=asset, date=days[-1], research=dict(data=dict(
        prices=[bar(day, factor) for day in days], sources=[source], facts=[], events=[])))


def exchange():
    return [dict(bar(TARGET), unadjusted=True)], providers.evidence(
        "交易所未還原日線", "https://example.org/exchange", "測試交易所", official=True, kind="價格")


class IntegrityTests(unittest.TestCase):
    def test_market_endpoints_and_unknown_dates(self):
        for start, end in (("2025-03-07", "2025-03-08"), ("2025-03-09", "2025-03-10"),
                           ("2025-01-08", "2025-01-09"), ("2032-01-05", "2032-01-06")):
            self.assertFalse(sessions.continuous(bar(start), bar(end), "US"))
        self.assertEqual(sessions.recent([bar("2025-03-08")], "US"), [])
        self.assertTrue(sessions.continuous(bar("2017-02-17"), bar("2017-02-18"), "TW"))
        self.assertFalse(sessions.continuous(bar("2017-02-17"), bar("2017-02-20"), "TW"))
        row = dict(published_at="2032-01-05T17:00:00Z")
        self.assertIsNone(sessions.event_time(row, "US")["effective_session"])
        self.assertFalse(availability.eligible(row, "2032-01-06", "US"))
        timing = sessions.event_time(dict(published_at="2026-11-28T02:00:00+08:00"), "US")
        self.assertEqual((timing["day_type"], timing["effective_session"]), ("半日市", "2026-11-30"))

    def test_unverified_factor_never_spliced(self):
        report = document(factor=.9807)
        data = report["research"]["data"]
        self.assertEqual(len(simulation.sample(data["prices"])), 337)
        with patch.object(providers, "yahoo_prices", return_value=(data["prices"], data["sources"][0])), \
                patch.object(providers, "tw_history") as raw:
            result, _ = history.preview(report, TARGET, providers.Client())
            raw.assert_not_called()
        self.assertFalse(result["ready"])
        self.assertEqual(result["before"], dict(count=337, start="2025-08-04", minimum=505, short=168))
        self.assertEqual(len(data["prices"]), 506)

    def test_actions_and_factor_disagreement(self):
        doc = document()
        data = doc["research"]["data"]
        source = data["sources"][0]
        with patch.object(providers, "tw_history") as get:
            for kind in ("splits", "dividends"):
                source["actions"] = [dict(date=TARGET, kind=kind, value=1)]
                self.assertFalse(history.preview(doc, TARGET, providers.Client())[0]["ready"])
            source.pop("actions")
            self.assertFalse(history.preview(doc, TARGET, providers.Client())[0]["ready"])
            source["actions"] = []
            data["prices"][168]["adjusted"] = 98
            self.assertFalse(history.preview(doc, TARGET, providers.Client())[0]["ready"])
            get.assert_not_called()

    def test_non_unit_match_requires_published_adjusted_price(self):
        for asset in (US, TW):
            doc = document(asset, .97)
            source = doc["research"]["data"]["sources"][0]
            fresh = [bar(d, .97) for d in ("2025-07-31", TARGET, "2025-08-04")]
            with patch.object(providers, "yahoo_prices", return_value=(fresh, source)), \
                    patch.object(providers, "tw_history", side_effect=lambda *a, **kw: exchange()):
                result, refs = history.preview(doc, TARGET, providers.Client())
                self.assertTrue(result["ready"], result)
                self.assertEqual(len(refs), 2 if asset == TW else 1)
                self.assertEqual(result["bar"]["adjusted"], 97)
                fresh[1]["adjusted"] = 98
                self.assertFalse(history.preview(doc, TARGET, providers.Client())[0]["ready"])

    def test_cli_version_chain_and_preview_no_write(self):
        class ResearchDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 18)

        data = document()["research"]["data"]
        div = dict(kind="dividends", date="2025-02-03", value=2)
        data["sources"][0]["actions"] = [div, div, dict(kind="splits", value="2:1", date="2025-02-04")]
        def collect(asset, client):
            client.cache["https://example.org/history"] = b"raw quote"
            return data

        with patch("quantpilot.research.report.date", ResearchDate), tempfile.TemporaryDirectory() as tmp, \
                patch.object(cli, "resolve", return_value=TW), \
                patch.object(cli, "collect", side_effect=collect), patch("builtins.print"), \
                patch.object(providers, "tw_history", side_effect=lambda *a, **kw: exchange()):
            root = Path(tmp).resolve()/"research_output"
            key = cli.run("2330", root, no_ai=True)
            old = next((root/key).glob("*/report.json"))
            doc = cli.read_json(old, {})
            self.assertEqual(doc["date"], "2026-12-18")
            original = old.read_bytes()
            stamp = old.parent.name
            db = catalog.path(root)
            # A manual operation has no research dataset and cannot become the next report's parent.
            from quantpilot.quant.tracking import journal
            journal.commit(root, key, "paper", None, lambda con, rows: dict(note="測試"))
            files = {p: p.stat().st_mtime_ns for p in root.parent.rglob("*") if p.is_file()}
            p = history.inspect(root, dict(key=key, stamp=stamp, date=TARGET))
            self.assertTrue(p["ready"], p)
            self.assertEqual(p["after"]["count"], 507)
            self.assertEqual(files, {f: f.stat().st_mtime_ns for f in root.parent.rglob("*") if f.is_file()})
            with self.assertRaisesRegex(ValueError, "重新預覽"):
                cli.run(key, root, retry=("repair", stamp, TARGET, "0"*64))
            self.assertEqual(len(list((root/key).glob("*/report.json"))), 1)
            cli.run(key, root, retry=("repair", stamp, TARGET, p["approval"]))
            self.assertEqual(old.read_bytes(), original)
            new = max((root/key).glob("*/report.json"))
            m = cli.read_json(new, {})["manifest"]
            self.assertEqual(m["parent"], doc["manifest"]["run"])
            self.assertNotEqual(m["previous"]["prices"], m["versions"]["prices"])
            self.assertEqual(m["previous"]["actions"], m["versions"]["actions"])
            self.assertEqual(workspace.summary(new.parent)["quality"]["history"]["repair"]["newGaps"], 0)
            with self.assertRaisesRegex(ValueError, "較新"):
                history.inspect(root, dict(key=key, stamp=stamp, date=TARGET))
            with closing(sqlite3.connect(db)) as con:
                self.assertFalse(con.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(con.execute("SELECT count(*) FROM actions").fetchone()[0], 2)
                self.assertEqual(con.execute("SELECT opens, closes FROM sessions WHERE day=?",
                                             (TARGET,)).fetchone(), ("09:00", "13:30"))
                self.assertEqual(con.execute("SELECT count(*) FROM sources WHERE raw IS NOT NULL").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT count(*) FROM runs WHERE status='failed'").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT factor FROM bars WHERE day=?", (TARGET,)).fetchone()[0], 1)
                manifest = json.loads(con.execute("SELECT manifest FROM datasets WHERE id=?",
                                                  (doc["manifest"]["dataset"],)).fetchone()[0])
                raw = con.execute("SELECT content_zlib FROM objects WHERE id=?",
                                  (manifest["sources"][0]["raw"],)).fetchone()[0]
                self.assertEqual(zlib.decompress(raw), b"raw quote")
