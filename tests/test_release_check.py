from datetime import date
import unittest
from unittest.mock import patch

from tools import release_check


class ReleaseTests(unittest.TestCase):
    def test_live_probe_uses_expected_fields_and_isolates_outages(self):
        def quote(asset, client):
            if asset["symbol"] == "0050":
                raise TimeoutError("private details")
            return dict(price=10, date=date.today().isoformat()), {}

        def history(asset, client):
            self.assertEqual(asset["name"], asset["symbol"])
            return [dict(close=10, date=date.today().isoformat())], {}

        with patch.object(release_check.providers, "tw_latest", side_effect=quote), \
                patch.object(release_check.providers, "yahoo_prices", side_effect=history):
            result = release_check.live()
        self.assertFalse(result["ok"])
        self.assertEqual([r["ok"] for r in result["providers"]], [True, False, True, True])
        self.assertNotIn("private details", str(result))

    def test_offline_guard_allows_local_ui_only(self):
        release_check.restrict_network("socket.connect", (None, ("127.0.0.1", 8765)))
        with self.assertRaises(PermissionError):
            release_check.restrict_network("socket.getaddrinfo", ("example.org", 443))
