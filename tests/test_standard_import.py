"""All inputs synthetic. Trial imports must never overwrite a report or become signals."""
import json
from pathlib import Path
import tempfile
import unittest

from quantpilot.research import standard_import as imports, transfer, data_tasks
from tests.test_data_tasks import ITEM, OPTIONS
from tests.test_research_history import document, bar, TARGET

COMMON = dict(market="TW",symbol="0050",source="測試",url="https://example.org/data")
PRICE = dict(bar(TARGET), **COMMON, currency="TWD",product="ETF",basis="原始",volume_unit="股",
             action_check="無事件",obtained="2025-08-02T01:00:00+08:00")
TIME = "2025-08-01T17:00:00+08:00"


class StandardImports(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "research_output"

    def call(self, op, **kwargs):
        return imports.exchange(self.root, dict(op=op,**kwargs))

    def args(self, kind, *rows):
        return dict(name="test.json",content=json.dumps(rows),kind=kind,defaults=COMMON)

    def commit(self, args, expected=1):
        result = self.call("preview",**args)
        self.assertEqual(result["counts"]["add"],expected,result["issues"])
        saved = self.call("confirm",**args,confirm=True,approval=result["approval"])
        return self.call("read", version=saved["version"])

    def test_nine_categories(self):
        cases = {
            "prices":PRICE,
            "actions":dict(date=TARGET,kind="股息",amount=1,currency="TWD",reinvest=True,payment_date="2025-08-04"),
            "etf":dict(date=TARGET,component="2330",weight=48,complete=False,published_at=TIME),
            "facts":dict(period="2025-Q2",metric="營收",value=125,unit="TWD",published_at=TIME),
            "industry":dict(industry="測試",period="2025-07",metric="產量",value=0,unit="件",published_at=TIME),
            "news":dict(published=TARGET,text="測試",available_at=TIME,tags="其他",review="未確認"),
            "fees":dict(date=TARGET,metric="經理費",value=.15,unit="%"),
            "nav":dict(date=TARGET,value=1,currency="TWD",return_basis="價格"),
            "index":dict(date=TARGET,value=1200,currency="點數",return_basis="含息"),
        }
        self.assertEqual(set(cases),set(self.call("schema")))
        for kind,row in cases.items():
            with self.subTest(kind=kind):
                doc=self.commit(self.args(kind,row))
                self.assertEqual(doc["rows"][0]["symbol"],"0050")
                self.assertEqual(doc["kind"],kind)
                self.assertIn("created",doc)

    def test_csv_mapping_rejection_and_approval(self):
        data = dict(kind="prices",name="x.csv", defaults=COMMON, content=(
            "\ufeff交易日,市價,開盤價,最低價,最高價,量單位,成交量,商品類型,價格口徑,幣別\n"
            "2025-08-01,100,100,99,101,股,1000,ETF,原始,TWD\n"
            "2025-02-30,100,100,99,101,股,-1,ETF,原始,TWD\n"
            "2025-08-01,100,100,99,101,股,1000,ETF,原始,TWD\n"))
        meta = self.call("columns", **data)
        self.assertEqual(meta["mapping"]["交易日"],"date")
        missing=self.call("preview",**data)
        self.assertIn("收盤價",{r["field"] for r in missing["issues"]})
        data["mapping"]={"市價":"close"}
        trial=self.call("preview",**data)
        self.assertEqual(trial["counts"],dict(add=1,duplicate=1,conflict=0,rejected=1))
        self.assertEqual({(r["line"],r["column"]) for r in trial["issues"]},
                         {(3,"交易日"),(3,"成交量"),(4,"交易日")})
        self.assertFalse(imports.database(self.root).exists())
        with self.assertRaisesRegex(ValueError,"重新試匯"):
            self.call("confirm",approval=trial["approval"],confirm=True,**dict(data,content=data["content"]+"\n"))
        with self.assertRaises(ValueError):
            self.call("confirm",approval=trial["approval"],**data)
        doc=self.commit(data)
        self.assertEqual(len(doc["rows"]),1)
        self.assertEqual(doc["original"]["content"],data["content"])
        self.assertEqual(doc["original"]["mapping"]["市價"],"close")
        with self.assertRaisesRegex(ValueError,"重新試匯"):
            self.call("confirm",approval=trial["approval"],confirm=True,**data)
        self.assertEqual(len(self.call("history")),1)

    def test_jsonl_partial_failure_and_time_evidence(self):
        item=dict(text="測試",available_at=TIME,published_at=TIME)
        body=dict(kind="news",name="records.jsonl",defaults=COMMON,
                  content=json.dumps(item)+"\n\nbad\n"+json.dumps(dict(item,available_at="2025-08-01T17:00")))
        trial=self.call("preview",**body)
        self.assertEqual(trial["reference"],1)
        self.assertEqual([r["line"] for r in trial["problemRows"]],[3,4])
        row=self.commit(body)["rows"][0]
        self.assertEqual(row["published"],TARGET)
        self.assertNotIn("obtained",row)
        self.assertNotIn("version_id",row)

    def test_disclosure_cannot_exceed_existing_basket(self):
        row=dict(date=TARGET,component="2330",weight=60,complete=False,published_at=TIME)
        self.commit(self.args("etf",row))
        trial=self.call("preview",**self.args("etf",dict(row,component="2454",weight=41)))
        self.assertEqual(trial["counts"]["rejected"],1)
        self.assertEqual(trial["issues"][0]["field"],"權重")

    def test_legacy_document_and_local_time_order(self):
        row=dict(industry="測試",period="2025-07",metric="產量",value=0,unit="件",published_at=TIME)
        self.commit(dict(name="one.json",kind="industry",content=json.dumps(row),defaults=COMMON))
        news=dict(title="測試",available_at=TIME,published_at="2025-08-01T19:00:00+08:00")
        trial=self.call("preview",**self.args("news",news))
        self.assertEqual(trial["issues"][0]["field"],"可用時間")
        exchange=dict(format="quantpilot.exchange.v1",key="TW-0050",currency="TWD",
                      priceEvidence=dict(source="測試",url=COMMON["url"],actions=[],obtained=TIME),
                      data=dict(prices=[bar(TARGET)]))
        version=self.commit(dict(kind="prices",name="exchange.json",defaults=dict(product="ETF"),
                                 content=json.dumps(exchange)))
        self.assertEqual(version["rows"][0]["symbol"],"0050")

    def test_revision_and_conflict(self):
        row=dict(period="2025-Q2",metric="營收",value=80,unit="TWD",published_at=TIME,version_id="v1")
        args=self.args("facts",row,dict(row,value=55))
        self.assertEqual(self.call("preview",**args)["counts"]["conflict"],2)
        original=self.commit(self.args("facts",row))
        self.assertEqual(self.call("preview",**self.args("facts",dict(row,value=75)))["counts"]["conflict"],1)
        doc=self.commit(self.args("facts",dict(row,value=75,revised_at="2025-08-03T12:00:00Z",version_id="v2")))
        self.assertEqual(doc["changes"][0]["version"],original["version"])
        self.assertEqual(doc["changes"][0]["changes"]["value"],[80,75])

    def test_invalid_dates_units_and_conditional_fields(self):
        for kind,row,key in [
            ("prices",dict(PRICE,symbol=50),"代號"),
            ("prices",dict(PRICE,high=2),"最高價"),
            ("prices",dict(PRICE,volume=-1),"成交量"),
            ("prices",dict(PRICE,currency="USD"),"幣別"),
            ("prices",dict(PRICE,basis="還原",adjusted=None),"還原價"),
            ("prices",dict(PRICE,factor=5),"還原因子"),
            ("prices",dict(PRICE,date="2025-08-02"),"交易日"),
            ("actions",dict(date=TARGET,kind="股息",currency="TWD",amount=1,reinvest="是"),"入帳日"),
            ("actions",dict(date=TARGET,kind="分割"),"分割比例"),
            ("facts",dict(period="2025-Q3",published_at=TIME),"發布時間"),
            ("etf",dict(date=TARGET,weight=26,component="2330",published_at=TIME,complete=True),"權重"),
            ("news",dict(published=TARGET,available_at="2025-07-31T10:00:00Z",title="x"),"可用時間"),
        ]:
            with self.subTest(kind=kind,key=key):
                result=self.call("preview",**self.args(kind,row))
                self.assertIn(key,[r["field"] for r in result["issues"]])
                self.assertEqual(result["counts"]["rejected"],1)

    def test_import_is_only_a_candidate_until_repair(self):
        path=self.root/ITEM["key"]/ITEM["stamp"]/"report.json"
        path.parent.mkdir(parents=True)
        path.with_name("dashboard.html").touch()
        transfer.write_atomic(path,document())
        before=path.read_bytes()
        args=self.args("prices",dict(PRICE,symbol="2330",product="股票"))
        self.commit(args)
        center=data_tasks.TaskCenter(self.root)
        self.addCleanup(center.close)
        def complete(data):
            job=center.exchange(data)
            center.worker.join(5)
            return job["id"],center.exchange(dict(op="result",id=job["id"],index=0))
        ident,health=complete(dict(op="start",items=[ITEM],options=OPTIONS))
        self.assertEqual(health["repair"]["days"],[TARGET])
        _,done=complete(dict(op="repair",id=ident,index=0,fingerprint=health["repair"]["fingerprint"]))
        self.assertEqual(done["added"],[TARGET])
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(self.call("preview",**args)["counts"]["duplicate"],1)

    def test_credential_and_ambiguous_headers(self):
        for filename,content in [("test.csv","date,date\n1,2"),("bad.json",'{"x":1,"x":2}'),
                                 ("test.json",'{"token":"private-value"}'),("../file.csv","name\n1")]:
            with self.assertRaises(ValueError):
                self.call("columns",kind="prices",name=filename,content=content)
