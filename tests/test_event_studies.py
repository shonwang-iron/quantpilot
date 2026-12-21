"""Offline, synthetic evidence only. No user catalog or network calls."""
from datetime import date, timedelta
import json
import math
from pathlib import Path
import tempfile
import unittest

from quantpilot.quant import validation
from quantpilot.research import (backtests as bt, event_study, events, signals, event_stream as stream,
                                 risk_panel, sessions)
from tests import test_forecast_tracking as samples
from tests import test_web_backtest as web


def proof(stamp):
    return dict(version_id="v1",historical_available_at=stamp+"T10:00:00+08:00")


def fact(name, value, period, stamp, start=None):
    unit = "倍" if name in ("pe","pb") else "%" if name=="operating_margin" else "元"
    return dict(metric=name, value=value, period=period, start=start, unit=unit,
                evidence=dict(published_at=stamp+"T09:00:00+08:00", source="原始版本",
                              url="https://example.org/finance"), **proof(stamp))


def headline(stamp,i,kind="一般新聞"):
    return dict(published=stamp,published_at=stamp+"T09:00:00+08:00", title=f"台積電 2330 營收年增 {i}%",
                kind=kind, source="Reuters",url=f"https://example.org/n/{i}",**proof(stamp))


def inputs(rows):
    dates = [r["date"] for r in rows]
    i=next(i for i,d in enumerate(dates) if d>="2025-03-17")
    facts=[]
    for year,stamp,values in [(2023,"2024-02-22",[100,10,15,15]),(2024,dates[i],[130,15,16,20])]:
        for k,v in zip(("revenue","net_income","operating_margin","operating_cash_flow"),values):
            facts.append(fact(k,v,str(year)+"-12-31",stamp,str(year)+"-10-01"))
    for n,d in enumerate(dates[i-25:i+12]):
        for k in ("pe","pb"):
            value=5 if n==25 else 90 if n>25 else 20+n
            facts.append(fact(k,value,d,d))
    series=[]
    for period,stamp,v in [("2024-06-30","2024-08-12",-10),("2024-09-30","2024-11-14",-8),
                           ("2024-12-31","2025-03-14",5)]:
        series.append(dict(period=period,date=stamp,value=v,url="https://example.org/industry",
                           source="產業統計",**proof(stamp)))
    news=[headline(d,j) for j,d in enumerate(dates[i-20:i])]
    news.extend(headline(dates[i],j) for j in range(30,36))
    return dict(key="TW-2330",facts=facts,news=news,series=series),i


def benchmark(rows,scale):
    return [dict(date=r["date"],close=x,adjusted=x) for n,r in enumerate(rows)
            if (x:=100+math.sin(n*scale)*2+math.cos(n*.173))]


class ResearchTests(unittest.TestCase):
    fixture=web.WebTests.fixture
    replay=web.WebTests.replay

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.stamp="20261220T100000000000Z"
        self.key="TW-2330"
        self.api=bt.Jobs(self.root)
        self.rows=samples.prices(840)
        self.doc,self.i=inputs(self.rows)
        self.path=self.fixture(self.key,self.rows)
        report=json.loads(self.path.read_text())
        report["asset"]["name"]="台積電"
        report["research"]["data"]["benchmark"]=benchmark(self.rows,.05)
        self.path.write_text(json.dumps(report))
        self.req=dict(key=self.key,stamp=self.stamp,op="view",kind="sentiment")
        self.cfg=dict(key=self.key,stamp=self.stamp,start=self.rows[self.i-40]["date"],
                      end=self.rows[self.i+40]["date"],benchmark="hold",fast=2,slow=5,day=15,
                      initial=10000,monthly=100,allocation=90,fee=10,tax=20,slip=5,minimum=1,
                      lot=1,settlement=1,participation=5,strategies=list(signals.LABELS))

    def save(self):
        view=events.exchange(self.root,self.req)
        return events.exchange(self.root,dict(self.req,op="import",confirm=True,content=self.doc,
                                               fingerprint=view["fingerprint"]))

    def test_four_strategies_and_frozen_rerun(self):
        self.save()
        result=self.replay()
        self.assertEqual(len(result["results"]),4)
        for row in result["results"]:
            self.assertTrue(row["fills"],row["name"])
            self.assertTrue(any(m.get("reason") for m in row["indicators"]))
            for order in row["orders"]:
                if order["filled"]:
                    self.assertGreater(order["date"],order["signal"])
        self.doc["news"]=[]
        self.save()
        self.assertEqual(self.replay(result["config"])["checksum"],result["checksum"])
        self.assertEqual(len(self.replay()["results"]),3)

    def test_no_evidence_is_not_a_zero_performance(self):
        with self.assertRaisesRegex(ValueError,"未評估"):
            self.replay()
        a=self.replay(dict(self.cfg,strategies=["hold","cycle","mood"]))
        self.assertEqual(len(a["results"]),1)
        self.assertIn("未評估","".join(a["sources"][0]["warnings"]))

    def test_late_facts_and_news_never_move_earlier_trades(self):
        self.save()
        before=self.replay()["results"]
        stamp=self.rows[self.i+25]["date"]
        future=fact("net_income",1,"2024-12-31",stamp,"2024-10-01")
        self.doc["facts"].append(future)
        late=headline(self.rows[self.i]["date"],322)
        late.update(proof(stamp))
        self.doc["news"].append(late)
        self.save()
        after=self.replay()["results"]
        for a,b in zip(before,after):
            self.assertEqual([r for r in a["indicators"] if r["date"]<stamp],
                             [r for r in b["indicators"] if r["date"]<stamp])
        self.assertIn("sell",[o["side"] for o in after[0]["orders"]])

    def test_frozen_valuation_training_set(self):
        cfg=validation.options(dict(self.cfg,strategies=["value"]))
        bars=self.rows[self.i:self.i+10]
        fit=(self.rows[self.i-25]["date"],self.rows[self.i-3]["date"])
        obj=dict(asset=dict(type="股票",market="TW"),data=dict(signals=self.doc))
        data,missing=signals.compile_signals(obj,bars,cfg,fit)
        self.assertFalse(missing)
        self.assertTrue(data["value"][bars[0]["date"]]["buy"])
        self.assertEqual(data["value"][bars[-1]["date"]]["value"],100)
        _,missing=signals.compile_signals(obj,bars,cfg,(self.rows[self.i-10]["date"],fit[1]))
        self.assertIn("value",missing)

    def test_review_matrix_and_spam(self):
        self.doc["news"].append(dict(self.doc["news"][0]))
        self.doc["news"].append(dict(self.doc["news"][1],title="加 LINE 保證獲利"))
        result=self.save()
        self.assertEqual(result["model"]["total"],26)
        self.assertEqual(result["model"]["concentration"],1)
        self.assertEqual(result["rejected"]["重複"],1)
        self.assertEqual(result["rejected"]["垃圾或無關"],1)
        self.assertIsNone(result["model"]["agreement"])
        payload=dict(self.req,op="review",confirm=True,fingerprint=result["fingerprint"],
                     labels={result["rows"][0]["id"]:"負向"})
        for _ in range(2):
            item=events.exchange(self.root,payload)
            self.assertEqual(item["model"]["reviewed"],1)
            self.assertEqual(item["model"]["matrix"][0][2],1)
            self.assertEqual(item["fingerprint"],result["fingerprint"])
        with self.assertRaises(ValueError):
            events.exchange(self.root,dict(payload,labels={"not-a-row":"正向"}))

    def test_windows_overlap_and_both_controls(self):
        self.save()
        self.fixture("TW-0050",benchmark(self.rows,.24))
        v=events.exchange(self.root,dict(self.req,proxy=dict(key="TW-0050",stamp=self.stamp),heat=200))
        self.assertEqual(len(v["events"]),1)
        self.assertEqual(v["days"][-1]["heat"],500)
        for w in v["windows"]:
            self.assertEqual(w["summary"]["controlled"],1)
            row=w["rows"][0]
            self.assertEqual(len(row["daily"]),2*w["width"]+1)
            self.assertLess(row["estimation"][1],row["start"])
            self.assertAlmostEqual(sum(row["daily"][w["width"]+1:]),row["car"])
            self.assertIsNone(w["summary"]["p"])
            self.assertTrue(row["filings"])
        ds=[r["date"] for r in self.rows]
        cases=[dict(session=ds[i],group="營收") for i in [self.i,self.i+1]]
        windows=event_study.study(dict(prices=self.rows,benchmark=benchmark(self.rows,.08)),"TW",ds,cases,None,[],5)
        self.assertTrue(all(w["rows"][1]["overlap"] and w["summary"]["n"]==1 for w in windows))

    def test_zero_baseline_unknown_or_missing_control(self):
        self.doc["news"]=self.doc["news"][-6:]
        self.doc["coverage"]=[r["date"] for r in self.rows[self.i-20:self.i]]
        self.assertIsNone(self.save()["days"][-1]["heat"])
        self.assertEqual(events.exchange(self.root,dict(self.req,heat=50))["events"],[])
        self.fixture("TW-0050",benchmark(self.rows,.05))
        study=events.exchange(self.root,dict(self.req,proxy=dict(key="TW-0050",stamp=self.stamp)))
        self.assertTrue(study["windows"][0]["rows"][0]["controlGap"])
        self.assertIsNone(study["windows"][0]["summary"]["car"])

    def test_industry_and_time_only_release(self):
        self.save()
        result=events.exchange(self.root,dict(self.req,kind="industry"))
        self.assertEqual(len(result["events"]),3)
        self.assertEqual(result["events"][-1]["session"],"2025-03-17")
        self.assertTrue(any(r["stage"]=="復甦" for r in result["trace"]))
        with self.assertRaises(ValueError):
            events.exchange(self.root,dict(self.req,op="import",content=self.doc,confirm=False))

    def test_correlation_minimum_and_sign_test(self):
        cases = [dict(measure="需求",signal=i,before=-i,day=0,after=i,car=i+1,volatility=1,
                      drawdown=-1,reversal=False) for i in range(20)]
        self.assertIsNone(event_study.lead_lag(cases[:9])[0]["after"])
        values = event_study.lead_lag(cases)[0]
        self.assertAlmostEqual(values["before"],-1)
        self.assertAlmostEqual(values["after"],1)
        self.assertIsNone(values["day"])
        self.assertAlmostEqual(event_study.summary(cases,5)["p"],10/2**20)

    def test_reject_synthetic_labels_and_unverified_import(self):
        self.doc["news"][0]["sentiment"]="正向"
        with self.assertRaisesRegex(ValueError,"新聞"):
            self.save()
        self.doc["news"][0].pop("sentiment")
        self.doc["facts"][0].pop("version_id")
        with self.assertRaisesRegex(ValueError,"版本"):
            self.save()

    def test_reject_invalid_industry_fields_before_saving(self):
        for invalid in (dict(name=["需求"]),dict(unit=3),dict(unit="  ")):
            row=dict(self.doc["series"][0],metric="需求",name="訂單",unit="件")
            row.update(invalid)
            self.doc["indicators"]=[row]
            with self.assertRaisesRegex(ValueError,"產業"):
                self.save()
        self.assertFalse(events.exchange(self.root,dict(self.req,kind="industry"))["events"])

    def test_long_macro_gap(self):
        start=date(2025,1,1)
        history=[((start+timedelta(days=i)).isoformat(),i+1) for i in [0,*range(91,112)]]
        value,_,note=risk_panel.environment({"rate":dict(history=history)},"rate",history[-1][0],False)
        self.assertIsNone(value)
        self.assertIn("最大缺口 91 天",note)
        self.assertEqual(stream.topic(dict(title="關稅政策公告")),"政策")
        self.assertEqual(stream.topic(dict(title="央行宣布升息")),"總經")
