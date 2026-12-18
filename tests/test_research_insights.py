import json
import tempfile
import unittest
from pathlib import Path

from quantpilot.research import industry, manual, replies, report, review, workspace


ASSET = dict(market="TW", symbol="2330", name="測試", type="股票", currency="TWD")
URL = "https://example.org/industry"
REF = dict(source="測試來源", date="2025-10-12", url=URL)


def series(values):
    return [dict(REF, period=p, value=v) for p, v in
            zip(("2025-03-31", "2025-06-30", "2025-09-30"), values)]


class IndustryTests(unittest.TestCase):
    def test_cycle_gaps_and_staleness(self):
        for values, expected in [((-5, -3, 1), "復甦"), ((3, 4, 5), "成長"), ((1, 4, 2), "高峰跡象"),
                                 ((5, 4, 2), "放緩"), ((2, 1, -3), "衰退"), ((0, 0, 0), "未評估")]:
            rows = series(values)
            self.assertEqual(industry.cycle(rows, "2025-10-15")[0], expected)
            self.assertEqual(industry.cycle(rows, "2026-05-15")[0], "未評估")
            self.assertEqual(industry.cycle(rows[:2], "2025-10-15")[0], "未評估")
            rows[0]["period"] = "2024-12-31"
            self.assertEqual(industry.cycle(rows, "2025-10-15")[0], "未評估")

    def test_cutoff_and_unverified_ai(self):
        before = industry.analyse(ASSET, {}, {}, "2025-08-05")
        self.assertFalse(before["nodes"])
        ai = dict(chain=[dict(name="測試", role="上游", relation="待確認", urls=[URL, "javascript:x"])],
                  industry_outlook=[dict(years=1, published="2025-09-09", urls=[URL], text="測試")])
        after = industry.analyse(ASSET, {}, ai, "2025-08-06")
        self.assertFalse(after["outlook"])
        self.assertEqual(after["nodes"][-1]["urls"], [URL])
        self.assertIn("待核實", after["nodes"][-1]["status"])
        self.assertEqual(after["nodes"][0]["status"], "官方歷史公告")
        self.assertEqual(industry.analyse(ASSET, {}, ai, "2025-09-09")["outlook"][0]["years"], 1)

    def test_industry_input_and_stale_editor(self):
        doc = dict(key="TW-2330", sector="測試", series=series((1, 2, 3)),
                   nodes=[dict(REF, role="競爭者", name="同業", relation="測試")],
                   peers=[dict(REF, name="同業", metric="營收", period="2025-06", unit="元", value=1)],
                   outlook=[dict(REF, years=3, text="情境")])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "TW-2330"
            folder.mkdir()
            old = industry.edit(folder, {})
            saved = industry.edit(folder, dict(old, content=json.dumps(doc)))
            with self.assertRaises(ValueError):
                industry.edit(folder, old)
            for change in (dict(key="TW-0050"), dict(series=doc["series"]*2), dict(series=[dict(REF)]),
                           dict(series=[dict(doc["series"][0], value=float("nan"))]),
                           dict(nodes=[dict(doc["nodes"][0], url="https://a@evil.org")]),
                           dict(nodes=[dict(doc["nodes"][0], date="2999-10-01")]),
                           dict(outlook=[dict(doc["outlook"][0], years=2)])):
                with self.assertRaises(ValueError):
                    industry.edit(folder, dict(saved, content=json.dumps(dict(doc, **change))))
            self.assertEqual(industry.load(folder / "industry.json", "TW-2330", "2025-11-01"), doc)
            built = report.build(ASSET, {"industry": doc}, None, [])
            self.assertEqual(len(built["sections"]), 18)
            self.assertEqual(len(built["charts"]), 13)
            self.assertEqual(built["charts"][5]["kind"], "line")
            self.assertIn("競爭者／同業", built["snapshot"]["industry_state"])
            self.assertIn(URL, str(built["sections"][7]))
            self.assertIn("同業", str(built["sections"][8]))
            self.assertIn("情境", str(built["sections"][6]))

    def test_institution_days(self):
        a = dict(date="2025-01-01", net_shares={"投信": 5})
        b = dict(a, date="2025-01-02")
        rows = industry.flow_history([{"flow": a}, {"flow": b}, {}], dict(a, net_shares={"投信": -2}), a["date"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["net_shares"]["投信"], -2)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.report = dict(asset=ASSET, date="2025-10-12", quality=dict(date="2025-10-09", price=10))
        self.claim = {"指標": "收盤價", "期間": "2025-10-09", "數值": 10, "單位": "TWD", "來源": URL}
        self.data = {"標的": "TW-2330", "摘要": "測試", "資料日期": "2025-10-12", "幣別": "TWD", "主張": [self.claim]}

    def audit(self, obj):
        return review.audit(dict(key="TW-2330", stamp="stamp", prompt="問題", format="json",
                                 answer=json.dumps(obj)), self.report)

    def test_matching_and_conflicting_numbers(self):
        result = self.audit(self.data)
        self.assertTrue(result["comparable"])
        self.assertIn("與快照數值相符", str(result))
        self.assertEqual(result["matched"], 0)
        self.claim["數值"] = 11
        self.assertIn("數值不同", str(self.audit(self.data)))
        self.claim["單位"] = "USD"
        self.assertIn("無唯一可比", str(self.audit(self.data)))
        self.data["幣別"] = "USD"
        self.assertFalse(self.audit(self.data)["comparable"])

    def test_case_order_and_rejected_claims(self):
        def case(name, value):
            return {"月數": 12, "類型": name, "價格下限": value, "價格上限": value, "假設": "測試"}
        self.data["情境"] = [case("基準", 10), case("悲觀", 20)]
        self.assertIn("順序異常", str(self.audit(self.data)))
        for key, value in [("數值", float("inf")), ("數值", False), ("來源", "javascript:x"), ("期間", "")]:
            bad = dict(self.data, 主張=[dict(self.claim, **{key: value})])
            with self.assertRaises(ValueError):
                replies.parse(json.dumps(bad), "json", "TW-2330")

    def test_no_manual_data_in_public_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "TW-2330" / "stamp"
            path.mkdir(parents=True)
            doc = report.build(ASSET, {}, None, [])
            doc.pop("industry")
            original = json.dumps(doc)
            (path / "report.json").write_text(original)
            (path / "dashboard.html").write_text("<main></main>")
            data = dict(key="TW-2330", stamp="stamp", mode="challenge")
            result = manual.exchange(path, data)
            response = manual.exchange(path, dict(data, answer="PRIVATE_TEST " + URL,
                                       format="markdown", digest=result["digest"]), save=True)
            self.assertEqual(response["history"][0]["review"]["urls"], [URL])
            summary = workspace.summary(path)
            self.assertNotIn("PRIVATE_TEST", str(summary))
            self.assertIn("industry", summary)
            self.assertEqual(original, (path / "report.json").read_text())
            self.assertFalse((path.parent / "state.json").exists())
