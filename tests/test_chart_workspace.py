"""V2 Phase 4. All disclosures and market observations here are synthetic."""
import json
import unittest
from zipfile import ZipFile

from quantpilot.research import chart_evidence as evidence, etf_inputs, layouts, transfer
from tests import test_portable_transfer as archives, test_v2_platform as platform
from tests import test_etf_inputs as funds
from tests.test_event_studies import fact, headline

PAIR = ["2025-03-01", "2025-04-30"]
LEGACY = dict(schemaVersion=1, panels=["price", "rsi"], range=PAIR)


class LayoutTests(unittest.TestCase):
    setUp = archives.TransferTests.setUp
    trial = archives.TransferTests.trial
    export = archives.TransferTests.export

    def test_backup_reopen_and_v1_copy(self):
        original = self.export()
        before = original.getvalue()
        items = layouts.exchange(self.home, dict(op="save", slot="study", rev=0, layout=LEGACY))["items"]
        archive = self.export()
        with ZipFile(archive) as f:
            self.assertEqual(json.loads(f.read("research_output/layouts.json")), items)
        trial = self.trial(archive)
        self.manager.activate(dict(current="original", id=trial["id"], confirm=True))
        self.assertEqual(layouts.read(self.manager.root), items)
        self.manager.activate(dict(current=trial["id"], id="original", confirm=True))
        self.assertEqual(before, original.getvalue())

    def test_repeated_rsi_round_trip_and_isolated_identity(self):
        saved = layouts.validate(LEGACY)
        self.assertEqual(layouts.validate(saved), saved)
        widgets = [dict(type="rsi", id="rsi", option="rsi7", group="A", width=1, height=1),
                   dict(type="rsi", id="rsi-2", option="rsi21", group="rsi-2", width=2, height=2)]
        ranges = dict(saved["ranges"], **{"rsi-2": ["2025-03-15", PAIR[1]]})
        layout = dict(saved, schemaVersion=3, widgets=widgets, ranges=ranges, active="rsi-2")
        items = layouts.exchange(self.home, dict(op="save", slot="custom", rev=0, layout=layout))["items"]
        self.assertEqual(items["custom"]["layout"], layout)
        trial = self.trial(self.export())
        self.manager.activate(dict(current="original", id=trial["id"], confirm=True))
        self.assertEqual(layouts.read(self.manager.root), items)

    def test_reject_invalid_widget_options_and_unsafe_ids(self):
        widget = dict(type="rsi", id="rsi", group="A", option="rsi", width=1, height=1)
        doc = dict(layouts.validate(LEGACY), schemaVersion=3)
        widgets = [widget] + [dict(widget, id=f"rsi-{n}") for n in range(2, 13)]
        self.assertEqual(layouts.validate(dict(doc, widgets=widgets))["widgets"], widgets)
        for bad in [dict(id="__proto__"), dict(id="price"), dict(id="rsi-1"), dict(option="close"),
                    dict(option="rsi999"), dict(option=True), dict(option={}), dict(group="rsi-2"),
                    dict(symbol="TW-2330"), dict(url="https://example.org")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                layouts.validate(dict(doc, widgets=[widget | bad]))
        for invalid in [[widget, widget], widgets + [dict(widget, id="price", type="price", option="price")]]:
            with self.assertRaises(ValueError):
                layouts.validate(dict(doc, widgets=invalid))
        with self.assertRaises(ValueError):
            layouts.validate(dict(doc, widgets=[widget], active="rsi-2"))

    def test_layout_rejects_bad_control_or_payload(self):
        standard = layouts.validate(LEGACY)
        for bad in [dict(LEGACY, schemaVersion=77), dict(LEGACY, range=PAIR[::-1]),
                    dict(LEGACY, panels=["rsi","rsi"]), dict(LEGACY, panels=["script"]),
                    dict(standard, prices=[123]), dict(standard, widgets=[dict(
                        type="rsi", group="price", width=1, height=1)]),
                    dict(standard, widgets=[dict(type="rsi", group="A", width=True, height=2)])]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                layouts.validate(bad)


class ChartAPI(unittest.TestCase):
    setUp = platform.LocalQueries.setUp
    tearDown = platform.LocalQueries.tearDown
    request = platform.LocalQueries.request
    post = platform.LocalQueries.post
    ask = platform.LocalQueries.ask

    def test_layout_lock_and_preview(self):
        def post(data, code=200):
            return self.ask(data, code, "/layouts")
        layout = post(dict(op="preview", layout=LEGACY))["layout"]
        self.assertEqual(layout["schemaVersion"], 2)
        self.assertFalse(post(dict(op="list"))["items"])
        save = dict(op="save", slot="study", rev=0, layout=layout)
        first = post(save)["items"]
        post(save, 409)
        post(dict(save, rev=1, layout=dict(layout, schemaVersion=5)), 400)
        self.assertEqual(post(dict(op="list"))["items"], first)

    def test_widget_rsi_warms_up_before_query_and_resets_after_gap(self):
        from quantpilot.research import technicals
        req = dict(platform.QUERY, linked=True, workspace=True, basis="adjusted")
        bars = self.ask(req)["data"]["bars"]
        by_day = {bar["row"][0]:bar["linked"] for bar in bars}
        self.assertEqual(by_day["2025-07-31"]["rsi7"], 50)
        self.assertIsNone(by_day["2025-08-04"]["rsi6"])
        self.assertIsNone(by_day["2025-08-05"]["rsi21"])
        series = [20,21,18,19,24,21,19,22,25,18]
        short, long = [list(technicals.rsi_series(series, n)) for n in (6,9)]
        self.assertEqual(short[:6], [None]*6)
        self.assertAlmostEqual(short[6], 100*7/15)
        self.assertAlmostEqual(long[9], 100*13/28)
        self.assertNotEqual(short[9], long[9])

    def test_cards_and_financial_release(self):
        doc = json.loads(self.file.read_text(encoding="utf8"))
        data = doc["research"]["data"]
        row = fact("revenue", 567, "2025-06-30", "2025-07-30")
        row["evidence"]["published_at"] = "2025-07-30T16:00:00+08:00"
        data["facts"] = [row, dict(row, unit="USD")]
        transfer.write_atomic(self.file, doc)
        req = dict(platform.QUERY, linked=True, workspace=True, basis="adjusted")
        result = self.ask(req)["meta"]["sources"][platform.KEY]["workspace"]
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["cards"][0]["ready"], "2025-07-31")
        self.assertEqual(result["events"][0]["type"], "財報")
        self.ask(dict(req, basis="raw"), 422)
        doc["asset"]["type"] = "指數"
        transfer.write_atomic(self.file, doc)
        meta = self.ask(dict(req, basis="raw"))["meta"]["sources"][platform.KEY]
        self.assertEqual(meta["unit"], "點")
        self.assertNotIn("cards", meta["workspace"])


class EvidenceTests(unittest.TestCase):
    def test_reprints_respect_observation_date_and_window_maturity(self):
        asset = dict(symbol="2330", name="台積電", market="TW")
        first = headline("2025-03-17", 8)
        later = dict(headline("2025-03-19", 8), url=first["url"]+"b", source="Late")
        for end,count in [("2025-03-17",1),("2025-03-21",2)]:
            groups, _ = evidence.news(dict(events=[first,later]), asset, end)
            for stats in evidence.windows(groups,set(),end).values():
                self.assertEqual((stats["count"],stats["raw"]),(1,count))
                self.assertEqual("Late" in stats["sources"],count==2)
            reaction = evidence.reactions(groups,dict(rows=[],bench=[]),"TW",end)["2025-03-17"]
            self.assertEqual(reaction["maturity"],"2025-03-24")
            self.assertIn("未到期",reaction["gap"])
            self.assertNotIn("car",reaction)

    def test_news_dedup_missing_and_late(self):
        asset = dict(symbol="2330", name="台積電", market="TW")
        row = headline("2025-03-17", 8)
        raw = [dict(row, url=row["url"]+str(n)) for n in range(3)]
        groups, rejected = evidence.news(dict(events=raw), asset, "2025-03-21")
        self.assertEqual((len(groups), rejected), (1, 0))
        coverage = evidence.windows(groups, {"2025-03-18"}, "2025-03-21")
        for n in (7, 30, 90):
            w = coverage[str(n)]
            self.assertEqual((w["count"], w["raw"], len(w["missing"])), (1, 3, n-2))
            self.assertIsNone(w["index"])
        info = evidence.timing(dict(row, obtained="2025-03-18T17:00:00+08:00"), "TW")
        self.assertEqual((info["reaction"], info["ready"]), ("2025-03-17", "2025-03-19"))

    def test_historical_fund_does_not_use_latest_fee_for_all_dates(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()/"research_output"
            asset = funds.asset_for("0050")
            rows = funds.levels(asset)
            funds.save(root, "nav", rows)
            funds.save(root, "index", [dict(r, url="https://example.org/t") for r in rows])
            fees = [funds.evidence(asset, dt, metric="年度總費用率", value=v, unit="%")
                    for dt, v in [("2026-06-29", .2), ("2026-06-30", .3)]]
            funds.save(root, "fees", fees)
            result = etf_inputs.history(root, asset, dict(fund=dict(index=funds.TARGET)), funds.END)
            self.assertEqual(sorted(f["value"] for f in result["fees"]), [.2, .3])
            self.assertEqual(result["tracking"][-1]["value"], 0)
