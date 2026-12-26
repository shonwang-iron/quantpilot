"""Offline regressions for Phase 26–27. All prices and disclosures are synthetic."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.research import (analytics, availability, capital, cli, coverage, etf, holdings, industry, lab,
                                  lineage, portfolio, profiles, providers, report, risk_panel, workspace)
from tests.session_samples import dates

TW = dict(market="TW", symbol="2330", name="測試", currency="TWD", type="股票")
FUND = dict(TW, symbol="0050", name="元大台灣50", type="ETF")
END = "2026-12-18"
REF = dict(published=END, event_date=END, source="元大投信", official=True, url="https://yuantaetfs.com/h")


def fact(value=100, **extra):
    row = dict(metric="revenue", period="2026-09-30", start="2026-07-01", value=value, unit="元",
               filed="2026-11-05", evidence=dict(source="測試", url="https://example.org/f"))
    return dict(row, **extra)


def fixture():
    return dict(facts=[], events=[], sources=[], prices=[
        dict(date=d, close=100, adjusted=100, volume=200) for d in dates(80, END)])


class TimeTests(unittest.TestCase):
    def test_revision_selection_is_order_independent_and_respects_delay(self):
        old = fact(1, version_id="a", historical_available_at="2026-11-06T09:00:00+08:00")
        new = fact(2, version_id="b", filed="2026-12-17", historical_available_at="2026-12-18T10:00:00+08:00")
        for facts in ([new, old], [old, new]):
            data = dict(facts=facts)
            self.assertEqual(availability.known(data, "2026-12-17", "TW"), [old])
            self.assertEqual(availability.known(data, END, "TW"), [new])
            for second, expected in ((4, old), (5, new)):
                self.assertEqual(availability.known(data, END, "TW", historical=True, delay=5,
                    decision=f"2026-12-18T02:00:0{second}Z"), [expected])
            self.assertFalse(availability.known(data, END, "TW", decision="2026-12-18T05:30:00Z"))
        self.assertFalse(availability.known(dict(facts=[old, dict(old, value=42)]), END, "TW"))

    def test_import_uses_latest_provable_news_time(self):
        row = dict(title="測試", published_at="2026-12-18T08:00:00+08:00",
                   available_at="2026-12-18T08:01:00+08:00", obtained="2026-12-18T08:02:00+08:00",
                   computed_at="2026-12-18T08:03:00+08:00")
        payload = dict(key="TW-2330", stamp="20261219T100000000000Z",
                       news="\n".join(json.dumps(r) for r in [row, dict(row, computed_at="無效")]))
        with patch.object(lab, "read_snapshot", return_value=dict(asset=TW)):
            rows, *_ = lab.dataset(Path("."), payload)
        self.assertEqual(rows[0]["available_at"], "2026-12-18T00:03:00+00:00")
        self.assertFalse(rows[1]["available_at"])

    def test_derived_values_retain_inputs_and_processing_time(self):
        data = fixture()
        data["facts"] = [fact(), fact(25, metric="gross_profit"), fact(30, metric="operating_cash_flow"),
                         fact(-8, metric="capex")]
        doc = report.build(TW, data, None, [])
        doc["computed_at"] = "2026-12-19T01:00:00Z"
        metrics = {r["metric"]: r for r in lineage.ledger(TW, data, doc) if r["category"] == "derived"}
        margin = metrics["gross_margin"]
        self.assertEqual((margin["numerator"], margin["denominator"], margin["unit"]), (25, 100, "%"))
        self.assertEqual(margin["availableUtc"], doc["computed_at"])
        self.assertEqual(metrics["free_cash_flow"]["operands"], [30, 8])
        self.assertEqual(metrics["free_cash_flow"]["formulaVersion"], 1)
        bank = report.build(dict(TW, sector="金融業"), data, None, [])
        self.assertNotIn("free_cash_flow", bank["calculations"])

    def test_non_calendar_and_wrong_units(self):
        row = fact(start="2026-06-28", period="2026-09-26")
        self.assertFalse(availability.eligible(row, END, "TW"))
        self.assertFalse(availability.eligible(fact(unit="USD"), END, "TW"))
        self.assertFalse(availability.eligible(fact(filed="2026-08-01"), END, "TW"))
        item = dict(row, fiscal_period="Q3", fiscal_year=2026, evidence=dict(REF, published="2026-11-05"))
        self.assertTrue(availability.eligible(item, END, "TW"))
        self.assertFalse(availability.eligible(dict(item, fiscal_period=None), END, "TW"))

    def test_future_and_unknown_values_do_not_enter_charts_or_summary(self):
        data = fixture()
        data["facts"] = [fact(), fact(110, start="2026-04-01", period="2026-06-30"),
                         fact(999999, filed="2026-12-22"), fact(888888, filed=None)]
        with tempfile.TemporaryDirectory() as tmp:
            doc = report.build(TW, data, None, [])
            doc["research"] = dict(data=data)
            folder = Path(tmp)/"TW-2330"/"20261219T100000000000Z"
            cli.save_json(folder/"report.json", doc)
            (folder/"dashboard.html").touch()
            summary = workspace.summary(folder)
            self.assertEqual(doc["quality"]["factAudit"]["used"], 2)
            self.assertEqual(len(doc["charts"][3]["data"][0]["points"]), 2)
            for output in (doc["charts"], doc["snapshot"], summary["profile"], summary["growth"], doc["model"]):
                self.assertNotIn("999999", json.dumps(output))
                self.assertNotIn("888888", json.dumps(output))

    def test_observation_versions_and_501_breakdown(self):
        facts = [fact(i, filed=None) for i in range(486)] + [fact(i, filed="2026-12-19") for i in range(10)]
        facts.extend(fact(i, metric=k) for i, k in enumerate(("revenue","gross_profit","tax","capex","interest")))
        _, audit = availability.select(dict(facts=facts), END, "TW")
        self.assertEqual(audit["counts"], {"缺發布日或時間無效":486, "發布晚於基準日":10, "採用":5})
        first = fact(obtained="2026-12-12T12:00:00Z")
        saved = lineage.observe(dict(facts=[first]), {}, "TW")
        second = fact(obtained="2026-12-17T13:00:00Z")
        revision = dict(second, value=20)
        lineage.observe(dict(facts=[second, revision]), dict(versions=saved), "TW")
        self.assertEqual(second["first_obtained"], first["obtained"])
        self.assertEqual(revision["first_obtained"], revision["obtained"])

    def test_seven_and_five_and_late_source(self):
        rows = [dict(score=1, published="2026-11-19" if i < 2 else "2026-12-01",
                     obtained="2026-12-19T00:00:00Z", effective_session="2026-12-02") for i in range(7)]
        c = availability.windows(rows, "2026-12-19", END, "TW")["counts"]
        self.assertEqual((c["research"], c["public"], c["leftWindow"], c["late"], c["forward"]), (5,7,2,7,0))
        story = dict(rows[0], title="台積電營收成長", official=True, available_at="2026-12-01T08:00:00Z",
                     computed_at="2026-12-19T01:00:00Z")
        item, = lab.public_records(dict(asset=TW, research=dict(data=dict(events=[story]))))
        self.assertEqual(item["available_at"], "2026-12-19T01:00:00+00:00")

    def test_industry_periods_must_be_proven(self):
        rows = [dict(period=f"2026-{m:02}-11", date="2026-10-01", value=2,
                     source="測試", url="https://example.org/yoy") for m in (3,6,9)]
        doc = dict(key="TW-2330", sector="測試", series=rows)
        self.assertFalse(industry.recent_quarters(rows, END))
        with self.assertRaisesRegex(ValueError, "季末"):
            industry.validate(doc, doc["key"], END)
        for i, r in enumerate(rows, 1):
            r.update(fiscal_period=f"2026-Q{i}", fiscal_url="https://example.org/fiscal")
        self.assertTrue(industry.validate(doc, doc["key"], END))
        self.assertTrue(industry.recent_quarters(rows, END))
        rows[2]["date"] = END
        self.assertFalse(industry.recent_quarters(rows, END))
        self.assertEqual(len(industry.available_series(rows, END, "TW")), 2)

    def test_sec_amendment_preserves_original(self):
        rows = [dict(form=form, start="2026-06-28", end="2026-09-26", val=value, fp="Q3", fy=2026,
                     filed=when, accn=f"000-{value}") for form, value, when in [
                         ("10-Q", 1, "2026-11-05"), ("10-Q/A", 2, "2026-12-10")]]
        tag = providers.SEC_TAGS["revenue"][0]
        payload = {"facts":{"us-gaap":{tag:{"units":{"USD":rows}}}}}
        with patch.object(providers.Client, "json", return_value=payload):
            result = providers.sec_fundamentals({"cik":123}, providers.Client())
        self.assertEqual([r["value"] for r in result], [1,2])
        self.assertEqual(availability.known(dict(facts=result), "2026-11-30", "US")[0]["value"], 1)


class HoldingTests(unittest.TestCase):
    def test_checks_across_all_views(self):
        for name, pairs, ref, expected, full in (
            ("正常", [("2330",60),("2454",40)], REF, 100, True),
            ("部分", [("2330",60)], REF, 60, False),
            ("重複", [("2330",60),("2330 ",40)], REF, 0, False),
            ("超額", [("2330",60),("2454",40.5)], REF, 0, False),
            ("異日", [("2330",100)], dict(REF, event_date="2026-12-17"), 0, False),
            ("未核實", [("2330",100)], dict(REF, official=False), 0, False),
            ("異站", [("2330",100)], dict(REF, url="https://yuantaetfs.com.invalid/h"), 0, False)):
            with self.subTest(name=name):
                fund = dict(holdings=[dict(symbol=k, weight=v) for k,v in pairs], holdings_evidence=ref)
                data = dict(fund=fund, components=[dict(symbol="2330", date=END,
                            earnings=dict(period="2026-09-30", growth=5))])
                model = etf.analyse(FUND, data, [], {}, END)
                self.assertEqual(model["weight"], expected)
                self.assertEqual("diversity" in model["scores"], full)
                self.assertEqual(sum(portfolio.disclosed(FUND, fund, END)[0].values()), expected)
                snap = capital.fund_snapshot(data, END, FUND)
                self.assertEqual(snap.get("positions", {}).get("hhi") is not None, full)
                self.assertEqual(bool(analytics.constituent_growth(data, END, FUND)), full)
                self.assertEqual(profiles.profile(FUND, data, [], [], END)["weight"] or 0, expected)
                panel = risk_panel.panel(FUND, data, [], model, [], END)
                self.assertEqual(panel[4]["value"] is not None, bool(expected))
                access = next(x for x in coverage.matrix(FUND, data, END, []) if x["name"] == "發行商與持股")
                self.assertIn(model["holdingsAudit"]["use"], access["status"])
                self.assertFalse(holdings.check(FUND, fund, "2026-12-17")["weights"])

    def test_fee_without_official_effective_date_never_scores(self):
        fund = dict(profile=dict(expense_pct=.5, evidence=REF))
        self.assertIn("costs", etf.analyse(FUND, dict(fund=fund), [], {}, END)["scores"])
        for ref in (dict(REF, official=False), dict(REF, published=None, obtained=END+"T12:00:00Z"),
                    dict(REF, url="https://yuantaetfs.com.example.org/h"),
                    dict(REF, event_date="2027-01-01")):
            fund = dict(profile=dict(expense_pct=.5, evidence=ref))
            self.assertNotIn("costs", etf.analyse(FUND, dict(fund=fund), [], {}, END)["scores"])

    def test_catalog_migration_memberships_and_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db = catalog.path(root)
            db.parent.mkdir()
            with closing(sqlite3.connect(db)) as con:
                con.executescript("CREATE TABLE prior(id INTEGER); INSERT INTO prior VALUES (1); PRAGMA user_version=1;")
            data = fixture()
            data.update(fund=dict(holdings=[dict(symbol="2330", weight=60)], holdings_evidence=REF), facts=[fact()])
            with patch.object(cli, "resolve", return_value=FUND), patch.object(cli, "collect", return_value=data):
                cli.run("0050", root, no_ai=True)
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("PRAGMA user_version").fetchone(), (5,))
                self.assertEqual(con.execute("SELECT * FROM prior").fetchall(), [(1,)])
                self.assertEqual(con.execute("SELECT as_of, symbol, weight, complete FROM memberships").fetchall(),
                                 [(END,"2330",60,0)])
                self.assertEqual(con.execute("SELECT metric FROM observations WHERE category='fact'").fetchone(),
                                 ("revenue",))
                self.assertFalse(con.execute("PRAGMA foreign_key_check").fetchall())
