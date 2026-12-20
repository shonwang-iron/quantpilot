import json
import math
import tempfile
import unittest

from pathlib import Path

from tests.session_samples import dates
from quantpilot.research import analysis, evaluation, forecast, portfolio, simulation, workspace


def prices(n, market="TW"):
    rows = []
    for i, day in enumerate(dates(n, "2018-01-01", market, forward=True)):
        price = 100+i/100+math.sin(i*.31)+math.cos(i*.03)
        rows.append(dict(date=day, close=price, adjusted=price))
    return rows


def member(symbol, rows):
    return dict(key="US-"+symbol, stamp="20261217T000000000000Z", source={}, rows=rows, end=rows[-1]["date"],
                asset=dict(type="股票", market="US", currency="USD", name=symbol, symbol=symbol))


class ForwardTests(unittest.TestCase):
    def test_training_cutoff_append_and_future_revision(self):
        rows = prices(620)
        old = analysis.historical_scenarios(rows[:350])
        new = analysis.historical_scenarios(rows)
        for a, b in zip(old, new):
            points = a["walk"]["points"]
            self.assertEqual(points, b["walk"]["points"][:len(points)])
            self.assertEqual(points[0]["train"], 60)
            self.assertTrue(all(p["maturity"] == q["origin"] for p, q in zip(points, points[1:])))
        before = old[0]["walk"]["points"][0]
        self.assertEqual(before["origin"], rows[80]["date"])
        rows[101]["adjusted"] *= 1.2
        after = analysis.historical_scenarios(rows)[0]["walk"]["points"][0]
        for key in ("center", "prediction", "high", "low", "train"):
            self.assertEqual(before[key], after[key])
        self.assertNotEqual(before["actual"], after["actual"])

    def test_calibration_separate_holdout_and_frozen_radii(self):
        rows = [dict(origin=i, maturity=i+1, actual=x, center=0)
                for i, x in enumerate([*range(1, 40), *range(1, 41)])]
        self.assertFalse(evaluation.calibrate(rows[:-1], 5)["intervals"])
        result = evaluation.calibrate(rows, 5)
        self.assertTrue(result["passed"])
        self.assertEqual([t["bounds"] for t in result["intervals"]], [[-15, 25], [-27, 37], [-33, 43]])
        self.assertEqual([c["coverage"] for c in result["checks"]], [.5, .8, .95])
        for row in rows[39:]:
            row["actual"] = 100
        failed = evaluation.calibrate(rows, 5)
        self.assertFalse(failed["passed"])
        self.assertFalse(failed["intervals"])
        self.assertEqual([r["width"] for r in failed["checks"]], [40, 64, 76])
        groups = analysis.historical_scenarios(prices(1800))
        self.assertGreaterEqual(groups[0]["walk"]["calibration"]["test"], 40)
        self.assertLess(groups[1]["walk"]["calibration"]["test"], 40)
        self.assertFalse(groups[1]["walk"]["calibration"]["intervals"])

    def test_discontinuous_history(self):
        rows = prices(700)
        del rows[90:130]
        group = analysis.historical_scenarios(rows)[0]
        self.assertEqual(sum(group["walk"]["exclusions"].values()), 1)
        self.assertLess(group["samples"], len(rows)-21)
        self.assertTrue(all(r["origin"] != rows[80]["date"] for r in group["walk"]["points"]))

    def test_frozen_forecasts_by_version_and_basis(self):
        rows = prices(210)
        g = analysis.historical_scenarios(rows[:130])[0]
        groups = [g, dict(g, version="v3"), dict(g, basis="close")]
        issued = rows[129]["date"]
        saved, tracking = forecast.monitor([], groups, rows[:130], issued)
        self.assertEqual(tracking["pending"], 3)
        saved, perf = forecast.monitor(saved, groups, rows[:130], issued)
        self.assertEqual(len(saved), 3)
        saved, perf = forecast.monitor(saved, [], rows, rows[-1]["date"])
        self.assertEqual(len(perf["stats"]), 3)
        self.assertIn("flat_rmse_pct", perf["stats"][0])
        self.assertEqual(perf["stats"][0]["points"][0]["issued"], issued)
        rows[150]["adjusted"] *= .9
        self.assertEqual(forecast.monitor(saved, [], rows, rows[-1]["date"])[1], perf)
        self.assertEqual(saved[0]["maturity"], rows[150]["date"])

    def test_invalid_and_late_forecast_excluded(self):
        rows = prices(160)
        g = analysis.historical_scenarios(rows[:120])[0]
        saved, _ = forecast.monitor([], [g], rows[:120], rows[120]["date"])
        saved.append(dict(saved[0], issued=None, version="invalid"))
        _, perf = forecast.monitor(saved, [], rows, rows[-1]["date"])
        self.assertEqual(perf["excluded"], 2)
        self.assertEqual(len(perf["exclusions"]), 2)
        self.assertFalse(perf["stats"])


class SimulationTests(unittest.TestCase):
    def test_paths_reproducible_full_distribution(self):
        rows = prices(760)
        sims = forecast.bootstrap(rows)
        self.assertEqual(sims, forecast.bootstrap(rows))
        self.assertEqual([s["months"] for s in sims], [1, 3, 6, 12, 36])
        for group in sims:
            r = group["simulation"]
            self.assertEqual(sum(r["counts"]), 10000)
            self.assertEqual(r["n"], 10000)
            self.assertEqual(r["seed"], 73)
            self.assertEqual(len(r["paths"]), 40)
            self.assertEqual(len(r["paths"][0]), group["months"]+1)
            self.assertEqual(r["paths"][0], sims[-1]["simulation"]["paths"][0][:group["months"]+1])
            self.assertGreaterEqual(r["cvar"], r["var"])
            self.assertEqual(group["center"], r["percentiles"][2])

    def test_short_flat_and_gap(self):
        self.assertFalse(forecast.bootstrap(prices(504)))
        self.assertFalse(forecast.bootstrap([dict(r, adjusted=100) for r in prices(600)]))
        rows = prices(780)
        self.assertFalse(forecast.bootstrap(rows[:400]+rows[500:]))
        self.assertEqual([g["months"] for g in forecast.bootstrap(rows[:505])], [1, 3, 6, 12])

    def test_fractional_tail(self):
        r = simulation.distribution([-8, -4, -3, -1]+[0]*66)
        self.assertAlmostEqual(r["cvar"], 15.5/3.5)
        self.assertAlmostEqual(r["loss"], 4/70)
        self.assertEqual(simulation.distribution([0]*60)["counts"], [60])


class PortfolioTests(unittest.TestCase):
    def test_align_by_both_endpoints_and_skip_breaks(self):
        rows = prices(85, "US")
        peer = rows[:40]+rows[41:]
        out = portfolio.analyze([member("A", rows), member("B", peer)], [30, 70])
        self.assertEqual(out["n"], 82)
        self.assertEqual(out["breaks"], 1)
        self.assertAlmostEqual(out["concentration"], .58)
        self.assertAlmostEqual(out["correlations"][0][1], 1)
        self.assertIsNone(out["risk"][-1]["stress"][-1]["worst"])
        self.assertAlmostEqual(out["risk"][0]["volatility"], out["risk"][-1]["volatility"])
        self.assertNotIn("risk", portfolio.analyze([member("A", rows[:60])]))

    def test_hedge_correlation_and_input_validation(self):
        rows = prices(110, "US")
        inverse = [dict(rows[0])]
        for a, b in zip(rows, rows[1:]):
            inverse.append(dict(b, adjusted=inverse[-1]["adjusted"]*(2-b["adjusted"]/a["adjusted"])))
        a, b = member("A", rows), member("B", inverse)
        out = portfolio.analyze([a, b])
        self.assertAlmostEqual(out["correlations"][0][1], -1)
        self.assertAlmostEqual(out["risk"][-1]["volatility"], 0)
        for invalid in ([33, 33], [100], [float("nan"), 5], [-50, 150]):
            with self.assertRaises(ValueError):
                portfolio.analyze([a, b], invalid)
        with self.assertRaises(ValueError):
            portfolio.analyze([a, a])
        b["asset"]["currency"] = "TWD"
        with self.assertRaises(ValueError):
            portfolio.analyze([a, b])

    def test_snapshot_cutoff_legacy_preview_and_quality_block(self):
        rows = prices(150, "US")
        with tempfile.TemporaryDirectory() as tmp:
            def write(symbol, stamp):
                folder = Path(tmp).resolve()/("US-"+symbol)/stamp
                folder.mkdir(parents=True)
                doc = dict(asset=member(symbol, rows)["asset"], date=rows[-1]["date"],
                           research=dict(data=dict(prices=rows)))
                (folder/"report.json").write_text(json.dumps(doc), encoding="utf-8")
                (folder/"dashboard.html").touch()
                return folder, doc
            base, doc = write("A", "20180530T000000000000Z")
            write("B", "20180531T000000000000Z")
            with self.assertRaises(ValueError):
                workspace.portfolio_view(base, ["US-B"], None)
            peer, _ = write("B", "20180529T000000000000Z")
            out = workspace.portfolio_view(base, ["US-B"], None)
            self.assertEqual(out["members"][1]["stamp"], peer.name)
            q = workspace.quant_view(doc)
            self.assertTrue(q["preview"])
            self.assertTrue(q["historical"])
            self.assertFalse(q["performance"])
            self.assertNotIn("alternatives", doc)
            doc["date"] = "2019-01-01"
            self.assertFalse(workspace.quant_view(doc)["historical"])
