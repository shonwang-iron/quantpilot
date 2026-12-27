"""Synthetic issuer disclosures and paired levels. No market downloads."""
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone

from quantpilot.research import (analytics, data_health, etf, etf_inputs, holdings, portfolio,
                                 profiles, standard_import, workspace)
from tests.session_samples import dates


END = "2026-06-30"
TARGET = "合成含息基準"


def asset_for(symbol):
    us = symbol == "SPY"
    return dict(type="ETF", symbol=symbol, market="US" if us else "TW",
                name="SPDR Example" if us else "元大測試", currency="USD" if us else "TWD")


def evidence(asset, date=END, **values):
    us = asset["market"] == "US"
    stamp = date + ("T17:00:00-04:00" if us else "T17:00:00+08:00")
    return dict(market=asset["market"], symbol=asset["symbol"], date=date,
                source="合成資料", url="https://"+("ssga.com" if us else "yuantaetfs.com")+"/test",
                published_at=stamp, obtained=stamp, reviewed=True, version_id="v1", file_id="sample", **values)


def save(root, kind, rows):
    data = dict(kind=kind, name="test.json", content=json.dumps(rows))
    trial = standard_import.exchange(root, dict(data, op="preview"))
    if trial["counts"]["add"] != len(rows):
        raise AssertionError(trial["issues"][:2])
    standard_import.exchange(root, dict(data, op="confirm", approval=trial["approval"], confirm=True))


def levels(asset):
    return [evidence(asset, d, value=100+i, currency=asset["currency"], benchmark=TARGET,
                     return_basis="含息") for i, d in enumerate(dates(61, END, asset["market"]))]


class EtfInputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "research_output"
        self.asset = asset_for("0050")
        self.raw = dict(fund=dict(index=TARGET))

    def project(self, date=END):
        return etf_inputs.project(self.root, self.asset, self.raw, date)

    def test_full_and_partial_disclosures(self):
        for symbol in ("0050", "0056", "SPY"):
            with self.subTest(symbol=symbol):
                a = self.asset = asset_for(symbol)
                x, y = ("AAA", "BBB") if symbol=="SPY" else ("2330", "2454")
                prior = "2026-06-29"
                save(self.root, "etf", [
                    evidence(a, prior, component=x, weight=70, complete=True, sector="合成"),
                    evidence(a, prior, component=y, weight=30, complete=True),
                    evidence(a, component=x, weight=45, complete=False),
                    evidence(a, component="CASH", weight=5, complete=False)])
                save(self.root, "fees", [evidence(a, prior, metric="年度總費用率", value=.2, unit="%"),
                                         evidence(a, metric="經理費", value=.1, unit="%")])
                rows = levels(a)
                save(self.root, "nav", rows)
                save(self.root, "index", [dict(r, url="https://example.org/index", value=2*r["value"]) for r in rows])
                old = self.project(prior)
                self.assertTrue(holdings.check(a, old["fund"], prior)["complete"])
                self.assertIsNone(profiles.fund_profile(old, [], prior, a["currency"], a["market"], a)["tracking"])
                data = self.project()
                view = profiles.fund_profile(data, [], END, a["currency"], a["market"], a)
                self.assertEqual(view["tracking"]["n"], 60)
                self.assertEqual(view["tracking"]["error"], 0)
                self.assertEqual(view["fee"], .2)
                self.assertEqual(view["feeRef"]["effective"], prior)
                self.assertFalse(view["feeRef"]["scoreable"])
                self.assertEqual([h["date"] for h in view["history"]], [END, prior])
                audit = holdings.check(a, data["fund"], END)
                self.assertEqual(audit["unknown"], 55)
                self.assertFalse(audit["verified"] or audit["complete"])
                member = dict(asset=a, key=symbol, fund=data["fund"], end=END)
                self.assertEqual(portfolio.lookthrough([member], [100])["unknown"], 55)
                self.assertNotIn("holdings", self.raw["fund"])
                self.assertIsNone(holdings.check(a, json.loads(json.dumps(data["fund"])), END)["weights"].get(x))

    def test_refresh_after_import_preserves_snapshot_and_stock_separation(self):
        from tests.test_research_history import document
        a = self.asset
        folder = self.root / "TW-0050" / "20261220T100000000000Z"
        folder.mkdir(parents=True)
        doc = document(a)
        doc["date"] = END
        obj = doc["research"]["data"]
        obj["prices"] = [p for p in obj["prices"] if p["date"] <= END]
        obj["fund"] = self.raw["fund"]
        path = folder/"report.json"
        path.write_text(json.dumps(doc), encoding="utf8")
        (folder/"dashboard.html").touch()
        original = path.read_bytes()
        self.assertFalse(workspace.summary(folder)["holdings"])
        save(self.root, "etf", [evidence(a, component="2330", weight=70, complete=False),
                                evidence(a, "2026-06-29", component="2454", weight=100, complete=True)])
        summary = workspace.summary(folder)
        self.assertEqual(summary["holdings"], {"2330":70})
        self.assertEqual(summary["growth"], [])
        points = analytics.fund_view(a, etf_inputs.project(self.root, a, obj, END), {}, [], END)["positions"]
        self.assertEqual([p["hhi"] for p in points], [1, None])
        self.assertFalse(any(p["verified"] for p in points))
        health = data_health.inspect(dict(data=obj, asset=a, key="TW-0050", stamp=folder.name, cutoff=END),
                                     dict(kinds=["etf"], period="custom", start="2026-06-29", end=END),
                                     datetime.now(timezone.utc), root=self.root)
        self.assertIn("30.00%", health["groups"][0]["calendar"][-1][2])
        self.assertEqual(path.read_bytes(), original)

    def test_wrong_domain_missing_metadata_and_partial_declaration(self):
        a = self.asset
        row = evidence(a, component="2330", weight=100, complete=False)
        for kind, bad in (("etf", dict(row, url="https://yuantaetfs.com.example.org/test")),
                          ("index", dict(levels(a)[0], currency="")),
                          ("nav", dict(levels(a)[0], benchmark=""))):
            preview = standard_import.exchange(self.root, dict(kind=kind, name="test.json", op="preview",
                                                               content=json.dumps([bad])))
            self.assertEqual(preview["counts"]["rejected"], 1)
        save(self.root, "etf", [row])
        model = etf.analyse(a, self.project(), [], {}, END)
        self.assertNotIn("diversity", model["scores"])
        self.assertFalse(model["complete"])

    def test_spy_isin_without_ticker_does_not_count_as_lookthrough(self):
        self.asset = a = asset_for("SPY")
        save(self.root, "etf", [evidence(a, component="AAA", weight=40, complete=True),
                                evidence(a, component="US0000000000", weight=60, complete=True)])
        audit = holdings.check(a, self.project()["fund"], END)
        self.assertFalse(audit["complete"])
        self.assertEqual(audit["unknown"], 60)

    def test_early_gap_cannot_be_hidden_by_sample_window(self):
        sample = dates(256, END)
        pairs = [dict(date=d, nav=10, index=100) for d in sample]
        self.assertEqual(etf.tracking(pairs, END)["n"], 252)
        pairs.pop(1)
        self.assertIsNone(etf.tracking(pairs, END))

    def test_no_backfill_or_lookahead(self):
        a = self.asset
        item = evidence(a, component="2330", weight=100, complete=False)
        save(self.root, "etf", [dict(item, obtained="2026-07-01T18:00:00+08:00")])
        save(self.root, "fees", [evidence(a, "2026-07-01", metric="總費用率", value=.3, unit="%")])
        self.assertEqual(holdings.check(a, self.project()["fund"], END)["unknown"], 100)
        self.assertIsNone(etf.fee_info(self.project()["fund"], {}, END, "TWD", a)[0])
        later = self.project("2026-07-01")
        self.assertEqual(holdings.check(a, later["fund"], "2026-07-01")["unknown"], 100)
        self.assertFalse(later["etf_history"][0]["complete"])
        self.assertIs(self.raw, etf_inputs.project(self.root, dict(a,type="股票"), self.raw, END))

    def test_reject_unpaired_price_only_and_wrong_target(self):
        nav = levels(self.asset)
        save(self.root, "nav", nav)
        save(self.root, "index", nav[:-1])
        def check():
            return profiles.fund_profile(self.project(), [], END, "TWD", "TW", self.asset)
        self.assertIn("配對", check()["trackingReason"])
        save(self.root, "index", [dict(nav[-1], return_basis="價格")])
        self.assertIsNone(check()["tracking"])
        self.assertIn("含息", check()["trackingReason"])

    def test_missing_currency_and_mismatched_benchmark(self):
        nav = levels(self.asset)
        save(self.root, "nav", nav)
        save(self.root, "index", [dict(r, currency="點數") for r in nav])
        view = profiles.fund_profile(self.project(), [], END, "TWD", "TW", self.asset)
        self.assertIn("幣別", view["trackingReason"])
        self.assertIsNone(view["tracking"])
        for target in ("其他", None):
            self.raw["fund"]["index"] = target
            view = profiles.fund_profile(self.project(), [], END, "TWD", "TW", self.asset)
            self.assertIn("指數", view["trackingReason"])
            self.assertIsNone(view["tracking"])
