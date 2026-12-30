"""Chart state, cancellation and offline renderer integrity."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import unittest

from quantpilot.research.ui_bundle import ASSETS


class LinkedCharts(unittest.TestCase):
    def test_pinned_assets(self):
        for name, digest in (
            ("echarts/echarts.min.js", "bf4a223524e40b77c304bec67e1222cf551f14880cf42c69dc046558e11c07b1"),
            ("lightweight-charts/lightweight-charts.standalone.production.js",
             "e6bd6516d9ab9cb897c0d6438e3fe1126f2fdce07e68c23836e84d527de81f52"),
        ):
            path = ASSETS / "vendor" / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            for doc in ("LICENSE.txt", "NOTICE.txt"):
                self.assertTrue(path.with_name(doc).read_text(encoding="utf8").strip())

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_local_comparison_intersection_and_pagination(self):
        code = (ASSETS / "comparison.js").read_text(encoding="utf8")
        core = (ASSETS / "linkstore.js").read_text(encoding="utf8")
        checks = Path(__file__).with_name("comparison_checks.js").read_text(encoding="utf8")
        subprocess.run(["node", "-"], input=(core+code+checks).encode(), check=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_chart_state_and_requests(self):
        code = (ASSETS / "linkstore.js").read_text(encoding="utf8")
        checks = Path(__file__).with_name("linked_checks.js").read_text(encoding="utf8")
        subprocess.run(["node", "-"], input=(code+checks).encode(), check=True, timeout=20)
