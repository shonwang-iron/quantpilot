"""Update checks never change a checkout, launch an installer or require the network."""
import json
import unittest
from unittest.mock import patch

from quantpilot.research import updates, ui_bundle
from tests import test_research_ui as web


def release(version):
    return ('RELEASES = (release("' + version + '", "測試", ("新功能", "start")),)').encode()


class VersionTests(unittest.TestCase):
    def test_catalog_and_export_use_running_source_of_truth(self):
        raw = (ui_bundle.ASSETS/"releases.py").read_bytes()
        self.assertEqual(updates.parse_catalog(raw), updates.current())
        self.assertEqual(updates.validate(json.loads(json.dumps(updates.current())))["version"], ui_bundle.VERSION)
        self.assertGreater(updates.version_key("1.10.0"), updates.version_key("1.9.99"))
        for value in (None, True, "v2", "01.2.0", "1.2.3-rc", "1.0", "1.2.3.4", "0.0.-1", "１.２.３"):
            with self.assertRaises(ValueError):
                updates.version_key(value)

    def test_beta_versions_sort_numerically_before_stable(self):
        ordered = ["1.49.0", "2.0.0.beta.1", "2.0.0.beta.2", "2.0.0.beta.10", "2.0.0", "2.0.1.beta.1"]
        keys = [updates.version_key(v) for v in ordered]
        self.assertEqual(keys, sorted(set(keys)))
        for value in ("2.0.0.beta", "2.0.0.beta.0", "2.0.0.beta.01", "2.0.0.beta.-1",
                      "2.0.0.beta.1.2", "2.0.0.beta.１", "2.0.0.beta.1000000"):
            with self.subTest(version=value), self.assertRaises(ValueError):
                updates.version_key(value)

    def test_reject_invalid_metadata_and_never_evaluate_remote_code(self):
        for diff in (dict(app="another"),dict(version="1.2.3 "),dict(format="v2"),dict(title=""),
                     dict(changes=["a"*301]),dict(changes=[]),dict(url="https://example.org")):
            with self.assertRaises(ValueError):
                updates.validate(dict(updates.current(), **diff))
        for raw in (b"no",b"x"*(updates.LIMIT+1),b"RELEASES=(release(eval('1'), 'a'),)",b"\xff"):
            with self.assertRaises(ValueError):
                updates.parse_catalog(raw)
        with patch("builtins.print") as side_effect:
            self.assertEqual(updates.parse_catalog(b"print('side effect')\n"+release("8.0.0"))["version"],"8.0.0")
        side_effect.assert_not_called()

    def test_cached_ref_cannot_fetch_missing_objects(self):
        with patch.object(updates.subprocess,"run") as git, patch.object(updates.Path,"exists",return_value=True):
            git.return_value.stdout=release("1.0.0")
            self.assertEqual(updates.cached()["version"], "1.0.0")
            self.assertIn("refs/remotes/origin/main:quantpilot/research/releases.py",git.call_args.args[0])
            env=git.call_args.kwargs["env"]
            self.assertEqual((env["GIT_NO_LAZY_FETCH"],env["GIT_ALLOW_PROTOCOL"]),("1",""))
            git.side_effect=FileNotFoundError
            with self.assertRaisesRegex(ValueError,"本機紀錄"):
                updates.cached()

    @patch.object(updates.urllib.request,"build_opener")
    def test_no_credentials_or_external_redirects(self, opener):
        connection=opener.return_value.open
        response=connection.return_value.__enter__.return_value
        response.status=200
        response.geturl.return_value=updates.REMOTE
        response.read.return_value=release("1.2.3")
        self.assertEqual(updates.online()["version"],"1.2.3")
        req=connection.call_args.args[0]
        self.assertEqual(req.full_url,updates.REMOTE)
        self.assertIsNone(req.data)
        self.assertNotIn("Authorization",req.headers)
        self.assertIsNone(opener.call_args.args[0]().redirect_request())
        response.read.assert_called_once_with(updates.LIMIT+1)
        response.geturl.return_value="https://example.org"
        with self.assertRaises(ValueError):
            updates.online()
        connection.side_effect=TimeoutError("private details")
        with self.assertRaisesRegex(ValueError,"無法取得") as err:
            updates.online()
        self.assertNotIn("private",str(err.exception))


class UpdateApiTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post
    path = "/api/updates"

    def ask(self, code=200, **request):
        status, raw=self.post(self.path,request)
        self.assertEqual(status,code,raw)
        return json.loads(raw)

    @patch.object(updates,"online")
    def test_default_offline_and_numeric_comparison(self, online):
        before=set(self.root.rglob("*"))
        current=self.ask(op="local")
        self.assertEqual(current["status"], "unknown")
        self.assertEqual(current["disk"],current["current"]["version"])
        for version, expected in ((ui_bundle.VERSION,"same"), ("0.9.99","older"), ("99.9.10","newer")):
            doc=dict(updates.current(),version=version)
            self.assertEqual(self.ask(op="import",manifest=doc)["status"], expected)
        with patch.object(updates, "cached", return_value=updates.current()):
            self.assertEqual(self.ask(op="cached")["status"],"same")
        online.assert_not_called()
        self.assertEqual(before,set(self.root.rglob("*")))

    @patch.object(updates, "online")
    def test_csrf_explicit_online_consent_and_busy(self, online):
        data=dict(op="online",confirm=True)
        self.assertEqual(self.request("POST",self.path,data)[0],403)
        for req in (dict(op="online"),dict(data,confirm=1),dict(data,url="https://example.org"),dict(op="install")):
            self.ask(400, **req)
        self.ask(400,op="import",manifest=dict(updates.current(),title="a"*20000))
        with self.server.update_lock:
            self.ask(409,**data)
        online.assert_not_called()
        online.return_value=updates.current()
        self.assertEqual(self.ask(**data)["status"],"same")
        online.assert_called_once_with()

    def test_disk_upgrade_pending_and_unreadable_disk(self):
        new=dict(updates.current(),version="90.0.0")
        with patch.object(ui_bundle,"build_id",return_value="new-build"),patch.object(updates,"parse_catalog",return_value=new):
            row=self.ask(op="import",manifest=new)
            self.assertTrue(row["changed"])
            self.assertEqual(row["status"],"restart")
        with patch.object(ui_bundle,"build_id",side_effect=OSError()):
            row=self.ask(op="local")
            self.assertIsNone(row["disk"])
            self.assertTrue(row["changed"])
