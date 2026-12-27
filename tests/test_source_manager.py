"""Synthetic source profiles, no external DNS or HTTP."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from quantpilot.research import source_http as web, source_profiles, standard_import
from quantpilot.research.source_manager import SourceManager


LOCAL = dict(name="測試淨值",purpose="核對",kind="nav",market="TW",symbol="0050")
WEB = dict(LOCAL,type="api",url="https://example.org/prices",terms="https://example.org/terms")
TABLE = "日期,淨值,幣別,報酬口徑\n2025-08-01,101,TWD,價格\n"
VALUE = dict(date="2025-08-01",value=101,currency="TWD",return_basis="價格")
ONLINE = dict(online=True,termsChecked=True)


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/"research_output"
        self.manager=SourceManager(self.root)
        self.current={}
        self.token=None

    def call(self,op,**kwargs):
        data=dict(op=op,id=self.current.get("id"),revision=self.current.get("revision"),token=self.token)
        result=self.manager.exchange(dict(data,**kwargs))
        self.current=next(s for s in result["sources"] if s["id"]==result["id"])
        self.token=result.get("token") or result.get("sample",{}).get("token")
        return result

    def local(self,content=TABLE):
        return self.call("test",content=content,name="test.csv")["sample"]

    def enable(self):
        return self.call("enable",confirm=True)

    def test_local_only_mapping_confirmation_and_source_conflict(self):
        with patch.object(web.socket,"getaddrinfo",side_effect=AssertionError("DNS")):
            self.call("save",config=LOCAL)
            source=TABLE.replace("淨值","外部碼")
            sample=self.local(source)
            self.assertTrue(sample["blocked"])
            with self.assertRaises(ValueError):
                self.enable()
            mapped=self.call("map",mapping=dict(sample["mapping"],外部碼="value"))["sample"]
            self.assertEqual(mapped["preview"][0]["row"]["symbol"],"0050")
            self.assertFalse(mapped["blocked"])
            self.assertEqual(standard_import.history(self.root),[])
            with self.assertRaises(ValueError):
                self.call("confirm",confirm=True)
            self.enable()
            self.assertEqual(standard_import.history(self.root),[])
            self.call("confirm",confirm=True)
            self.assertEqual(len(standard_import.history(self.root)),1)
            self.manager=SourceManager(self.root)
            self.assertEqual(self.local(source)["counts"]["duplicate"],1)
            conflict=self.local(source.replace("101","109"))
            self.assertEqual(conflict["counts"]["conflict"],1)
            self.assertFalse(self.current["enabled"])
            self.assertEqual(conflict["changes"][0]["changes"]["value"],[101,109])
            with self.assertRaises(ValueError):
                self.enable()
            self.assertEqual(len(standard_import.history(self.root)),1)

    def test_drift_needs_explicit_review(self):
        self.call("save",config=LOCAL)
        self.local()
        self.enable()
        changed=self.local(TABLE.replace("淨值","value"))
        self.assertTrue(changed["drift"])
        self.assertFalse(self.current["enabled"])
        with self.assertRaises(ValueError):
            self.call("map",mapping=changed["mapping"])
        self.call("map",mapping=changed["mapping"],acceptChange=True)
        self.assertFalse(self.current["enabled"])
        self.enable()
        self.assertTrue(self.current["enabled"])
        self.assertIn("value",self.current["headers"])

    def test_prefer_disable_and_stale_test(self):
        for n in (1,2):
            self.current={}
            self.call("save",config=dict(LOCAL,name=str(n),priority=n))
            self.local()
            self.enable()
        self.assertFalse(self.current["primary"])
        result=self.call("prefer")
        self.assertTrue(self.current["primary"])
        self.assertEqual(result["sources"][0]["config"]["name"],"2")
        self.local()
        self.call("disable")
        with self.assertRaises(ValueError):
            self.call("confirm",confirm=True)
        with self.assertRaises(ValueError):
            self.call("prefer")
        self.assertFalse(self.current["enabled"])

    def test_offline_edits_and_permission_gates(self):
        with patch.object(web.socket,"getaddrinfo",side_effect=AssertionError("DNS")):
            self.call("save",config=WEB)
            for flags in ({},{"online":True},{"termsChecked":True}):
                with self.assertRaisesRegex(ValueError,"條款"):
                    self.call("test",**flags)
            self.call("save",config=dict(WEB,type="page"))
            with self.assertRaisesRegex(ValueError,"手動匯入"):
                self.call("test",**ONLINE)
            for config in (dict(WEB,official=True),dict(WEB,apiKey="do-not-save"),
                           dict(WEB,url="https://example.org/?api_key=bad"),
                           dict(WEB,url="https://example.org/?%74oken=x")):
                with self.assertRaises(ValueError):
                    self.call("save",config=config)
        self.assertNotIn("do-not-save",self.manager.path.read_text(encoding="utf8"))

    def test_one_page_only_ephemeral_secret_and_cooldown(self):
        secret="example-private-credential"
        self.call("save",config=dict(WEB,auth="bearer",symbolParam="ticker",startParam="from",
                                     endParam="to",pageParam="page",path="body.rows"))
        args=dict(ONLINE,apiKey=secret,start="2025-08-01",end="2025-08-12",page=3)
        with patch.object(web,"fetch",return_value=json.dumps(dict(body=dict(rows=[VALUE]))).encode()) as get:
            response=self.call("test",**args)
            self.assertFalse(response["sample"]["blocked"])
            query=parse_qs(urlsplit(get.call_args.args[0]).query)
            self.assertEqual(query,dict(ticker=["0050"],page=["3"],**{"from":["2025-08-01"],"to":["2025-08-12"]}))
            self.assertNotIn(secret,json.dumps(response))
            with self.assertRaisesRegex(ValueError,"間隔"):
                self.call("test",**args)
            self.assertEqual(get.call_count,1)
        self.assertNotIn(secret,self.manager.path.read_text(encoding="utf8"))
        self.assertNotIn(secret,str(self.manager.sample))

    def test_csv_and_atom_are_manual_and_do_not_claim_official_status(self):
        self.call("save",config=dict(WEB,type="csv"))
        with patch.object(web,"fetch",return_value=TABLE.encode("utf-8-sig")) as get:
            sample=self.call("test",**ONLINE)["sample"]
            self.assertEqual(sample["counts"]["add"],1)
            self.enable()
            self.call("confirm",confirm=True)
            self.assertEqual(get.call_count,1)
        self.assertEqual(next(standard_import.versions(self.root,"nav"))[1]["source"],"第三方 · 測試淨值")
        feed=b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Report</title>
                 <link href="https://example.org/abc"/><updated>2025-08-01T00:00:00Z</updated></entry></feed>"""
        self.call("save",config=dict(WEB,url="https://atom.example.org/feed",type="feed",kind="news"))
        with patch.object(web,"fetch",return_value=feed):
            sample=self.call("test",**ONLINE)["sample"]
            self.assertFalse(sample["blocked"])
            self.assertEqual(sample["preview"][0]["row"]["url"],"https://example.org/abc")

    def test_echo_is_discarded_even_when_json_escaped(self):
        self.call("save",config=dict(WEB,auth="api"))
        body=json.dumps([dict(VALUE,extra="secret-echo-123")]).replace("echo",r"\u0065cho")
        with patch.object(web,"fetch",return_value=body.encode()),self.assertRaises(ValueError) as error:
            self.call("test",apiKey="secret-echo-123",**ONLINE)
        self.assertIsNone(self.manager.sample)
        self.assertNotIn("secret-echo-123",str(error.exception))
        self.assertNotIn("secret-echo-123",self.manager.path.read_text(encoding="utf8"))

    def test_expired_and_edited_previews_cannot_activate(self):
        self.call("save",config=LOCAL)
        self.local()
        with patch("time.monotonic",return_value=self.manager.sample["expires"]+1):
            with self.assertRaisesRegex(ValueError,"失效"):
                self.enable()
        self.local()
        old=self.token
        self.call("save",config=dict(LOCAL,symbol="2330"))
        with self.assertRaises(ValueError):
            self.call("enable",token=old,confirm=True)
        self.assertFalse(self.current["enabled"])

    def test_rate_limit_persists_by_host(self):
        self.call("save",config=WEB)
        with patch.object(web,"fetch",side_effect=web.RateLimited(3600)):
            with self.assertRaisesRegex(ValueError,"3600"):
                self.call("test",**ONLINE)
        self.manager=SourceManager(self.root)
        self.current={}
        self.call("save",config=dict(WEB,name="另一來源"))
        with self.assertRaisesRegex(ValueError,"等待間隔"):
            self.call("test",**ONLINE)

    def test_feed_has_no_official_or_historical_upgrade(self):
        self.call("save",config=dict(WEB,kind="news",type="feed"))
        rss=b"""<rss><channel><item><title>Quarterly report</title><link>https://example.org/release</link>
                   <pubDate>Fri, 01 Aug 2025 00:00:00 GMT</pubDate></item></channel></rss>"""
        with patch.object(web,"fetch",return_value=rss):
            result=self.call("test",**ONLINE)
        row=result["sample"]["preview"][0]["row"]
        self.assertNotIn("version_id",row)
        self.assertNotIn("official",row)
        self.assertIn("第三方",row["source"])
        self.assertFalse(result["sample"]["blocked"])
        self.assertFalse(self.current["enabled"])

    def test_tested_data_must_still_match_when_confirming(self):
        self.call("save",config=LOCAL)
        self.local()
        self.enable()
        args=dict(name="v.csv",kind="nav",content=TABLE.replace("101","85"),
                  defaults=dict(market="TW",symbol="0050",source="A",file_id="a"))
        preview=standard_import.exchange(self.root,dict(args,op="preview"))
        standard_import.exchange(self.root,dict(args,op="confirm",approval=preview["approval"],confirm=True))
        with self.assertRaisesRegex(ValueError,"已變更"):
            self.call("confirm",confirm=True)
        self.assertFalse(self.manager.exchange({"op":"list"})["sources"][0]["enabled"])

    def test_timezone_boundaries(self):
        cfg=source_profiles.settings(dict(WEB,startParam="start",endParam="end",dateFormat="epoch",
                                          timezone="America/New_York"))
        query=parse_qs(urlsplit(source_profiles.build_url(cfg,dict(start="2025-03-09",end="2025-03-09"))).query)
        self.assertEqual(int(query["end"][0])-int(query["start"][0])+1,23*3600)


class PublicTransport(unittest.TestCase):
    def test_denies_nonpublic_answers_and_redirects(self):
        for url in ("http://example.org","https://127.0.0.1/a","https://localhost/",
                    "https://[::1]","https://example.org:8080","https://u:p@example.org",
                    "https://[::ffff:127.0.0.1]","https://192.168.1.2/"):
            with self.assertRaises(ValueError):
                web.endpoint(url)
        with patch.object(web.socket,"getaddrinfo",return_value=[
                (2,1,6,"",("8.8.8.8",443)),(2,1,6,"",("127.0.0.1",443))]):
            with self.assertRaisesRegex(ValueError,"非公開"):
                web.address("example.org")
        with patch.object(web,"address",return_value="8.8.8.8"), \
                patch.object(web,"request",return_value=("https://10.0.0.2/private",None)) as get:
            with self.assertRaises(ValueError):
                web.fetch(WEB["url"])
            self.assertEqual(get.call_count,1)

    def test_same_host_revalidates_and_key_cannot_leave_origin(self):
        with patch.object(web,"address",side_effect=["8.8.8.8",ValueError("已變更")]), \
                patch.object(web,"request",return_value=("/next",None)) as get:
            with self.assertRaisesRegex(ValueError,"已變更"):
                web.fetch(WEB["url"])
            self.assertEqual(get.call_count,1)
        with patch.object(web,"address",return_value="8.8.8.8"), \
                patch.object(web,"request",return_value=("https://other.example.org/",None)) as get:
            with self.assertRaisesRegex(ValueError,"跨網域"):
                web.fetch(WEB["url"],"test-key","api")
            self.assertEqual(get.call_count,1)
        with patch.object(web,"address",return_value="8.8.8.8"), \
                patch.object(web,"request",return_value=(None,b'test-key')):
            with self.assertRaisesRegex(ValueError,"捨棄"):
                web.fetch(WEB["url"],"test-key","api")
