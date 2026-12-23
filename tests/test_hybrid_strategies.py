"""Offline hybrid strategy and saved-run comparison regression tests."""
import copy
import unittest

from quantpilot.quant.strategies import hybrid, Strategy
from quantpilot.research import backtests as bt, comparison
from tests import test_event_studies as samples


def item(buy=False, sell=False):
    return dict(reason="樣本", source="測試", buy=buy, sell=sell)


class HybridTests(unittest.TestCase):
    fixture = samples.ResearchTests.fixture
    replay = samples.ResearchTests.replay
    save = samples.ResearchTests.save

    def setUp(self):
        samples.ResearchTests.setUp(self)
        self.cfg.update(strategies=list(hybrid.LABELS),duration=3)

    def test_tree_and_or_exit_precedence_and_missing(self):
        t = hybrid.default("qualityTrend")
        left = t["groups"][0]
        left["signals"].append("value")
        data = dict(ma=item(True),growth=item(True),value=item())
        self.assertTrue(hybrid.decide(t,data)["buy"])
        left["entry"]="AND"
        self.assertFalse(hybrid.decide(t,data)["buy"])
        t["entry"]="OR"
        result=hybrid.decide(t,data)
        self.assertTrue(result["buy"])
        self.assertEqual(result["weight"],40)
        data["growth"]=item(sell=True)
        conflict=hybrid.decide(t,data)
        self.assertFalse(conflict["buy"])
        self.assertTrue(conflict["sell"])
        self.assertIn("退出優先",conflict["reason"])
        data.pop("value")
        self.assertTrue(hybrid.decide(t,data)["sell"])
        t["exit"]="AND"
        self.assertFalse(hybrid.decide(t,data)["sell"])
        self.assertFalse(hybrid.decide(t,data)["buy"])

    def test_schema_rejects_bad_versions_weights_and_conditions(self):
        for prop,value in (("cap",True),("cap",101),("exit","XOR"),("version","old"),("groups",[])):
            t=dict(hybrid.default("sectorMood"),**{prop:value})
            with self.assertRaises(ValueError):
                bt.parameters(dict(self.cfg,hybrids={"sectorMood":t}))
        for prop,value in (("signals",["value","value"]),("signals",["mood"]),("signals",[]),
                           ("weight",61),("weight",True),("entry","eval")):
            t=hybrid.default("qualityTrend")
            t["groups"][0][prop]=value
            with self.assertRaises(ValueError):
                bt.parameters(dict(self.cfg,hybrids={"qualityTrend":t}))

    def test_allocation_and_priority(self):
        from decimal import Decimal
        tree=dict(hybrid.default("sectorMood"),entry="OR",cap=50)
        cfg=dict(self.cfg, hybrids={"sectorMood":tree})
        d=self.cfg["start"]
        signal=hybrid.decide(tree, dict(cycle=item(True),mood=item()))
        strategy=Strategy("sectorMood",cfg,[],{},lambda _:None,{d:signal})
        row=dict(date=d,mark=Decimal(100),shares=0,marketValue=0,available=10000,equity=10000,deposit=10000)
        order=strategy(0,row)
        self.assertEqual(order["qty"],30)
        self.assertEqual(order["budget"],3000)
        row.update(shares=30,marketValue=3000,deposit=0)
        self.assertIsNone(strategy(1,row))
        self.assertEqual(strategy(3,row)["side"],"sell")

    def test_frozen_trees_trades_and_state(self):
        self.save()
        report=self.replay()
        self.assertEqual(len(report["results"]),2)
        for r in report["results"]:
            self.assertTrue(r["fills"])
            self.assertEqual(report["config"]["hybrids"][r["strategy"]]["version"],hybrid.VERSION)
            self.assertTrue(all(o["signal"]<o["date"] for o in r["orders"] if o["filled"]))
            self.assertTrue(all("權重" in o["reason"] for o in r["orders"]))
        sector=report["results"][1]
        self.assertIn("持有期滿",sector["orders"][1]["reason"])
        self.assertIn("情緒與熱度",sector["orders"][0]["reason"])
        self.doc["news"]=[]
        self.save()
        self.assertEqual(self.replay(report["config"])["checksum"],report["checksum"])
        self.assertEqual(len(self.replay()["results"]),1)

    def test_no_joint_support_or_missing_evidence(self):
        with self.assertRaisesRegex(ValueError,"未評估"):
            self.replay()
        report=self.replay(dict(self.cfg,strategies=["hold","sectorMood"]))
        self.assertEqual(len(report["ranking"]["rows"]),1)
        self.assertTrue(report["sources"][0]["warnings"])

    def test_each_technical_leaf_and_independent_warmup(self):
        self.save()
        tree=hybrid.default("qualityTrend")
        tree["groups"][1]["signals"]=list(hybrid.DOMAINS["qualityTrend"][1])
        cfg=dict(self.cfg,strategies=["qualityTrend"],hybrids={"qualityTrend":tree})
        report=self.replay(cfg)
        self.assertEqual(report["sources"][0]["warmup"],65)
        first=report["results"][0]["indicators"][0]
        self.assertIn("MACD",first["reason"])
        self.assertIn("RSI",first["reason"])
        self.assertIn("布林",first["reason"])
        self.assertIn("動能",first["reason"])
        self.assertNotIn("均線 缺資料",first["reason"])

    def test_sector_signal_cannot_backdate_news(self):
        self.save()
        cfg=dict(self.cfg,strategies=["sectorMood"])
        first=self.replay(cfg)["results"][0]["orders"][0]["signal"]
        for news in self.doc["news"][-6:]:
            news.update(samples.proof(self.rows[self.i+1]["date"]))
        self.doc["coverage"]=[first]
        self.save()
        later=self.replay(cfg)["results"][0]["orders"][0]["signal"]
        self.assertGreater(later,first)

    def test_comparison_matches_and_uses_actual_flows(self):
        cfg=dict(self.cfg,strategies=["hold","ma"])
        a=self.replay(cfg)
        b=self.replay(dict(cfg,strategies=["hold"]))
        combined=self.api.dispatch(dict(op="compare",runs=[a["run"],b["run"]]))
        self.assertEqual(len(combined["rows"]),3)
        hold=[r["rank"] for r in combined["rows"] if r["strategy"]=="hold"]
        self.assertEqual(hold[0],hold[1])
        for k,new in (("monthly",0),("day",12),("fee",5),("objective","sharpe")):
            other=self.replay(dict(cfg,**{k:new}))
            with self.assertRaisesRegex(ValueError,"無法合併"):
                self.api.dispatch(dict(op="compare",runs=[a["run"],other["run"]]))
        altered=copy.deepcopy(a)
        altered["results"][0]["equity"][3]["deposit"]="25"
        with self.assertRaisesRegex(ValueError,"現金流"):
            comparison.board([altered])
        with self.assertRaises(ValueError):
            self.api.dispatch(dict(op="compare",runs=[a["run"],a["run"]]))

    def test_no_fills_do_not_rank(self):
        result=self.replay(dict(self.cfg,strategies=["hold"],initial=1,monthly=0))
        self.assertIsNone(result["ranking"]["rows"][0]["rank"])
        self.assertEqual(result["ranking"]["rows"][0]["reason"],"期間無成交")

    def test_hybrid_holdout_with_missing_sentiment(self):
        self.save()
        cfg=dict(self.cfg, mode="split", train=30, window=10, reserve=10, duration=10)
        report=self.replay(cfg)
        self.assertEqual(report["ranking"]["period"],"開發期")
        self.assertEqual(report["ranking"]["end"],self.rows[self.i+30]["date"])
        self.assertEqual(set(report["experiment"]["winners"]),set(hybrid.LABELS))
        args=dict(op="reveal",run=report["run"],confirm=True)
        self.assertFalse(self.api.dispatch(args)["verified"])
        opened=self.api.dispatch(dict(op="open",run=report["run"]))
        final=opened["experiment"]["released"]["results"]
        self.assertIn("metrics",final["qualityTrend"])
        self.assertIn("未評估",final["sectorMood"]["error"])
        self.assertTrue(self.api.dispatch(args)["verified"])
        self.assertEqual(report["ranking"],opened["ranking"])

    def test_protection_blocks_same_day_entry(self):
        self.save()
        report=self.replay(dict(self.cfg,strategies=["qualityTrend"],stop=.1))
        result=report["results"][0]
        protected={r["signal"] for r in result["signals"] if r.get("protective")}
        self.assertTrue(protected)
        self.assertFalse(any(r["side"]=="buy" and r["signal"] in protected for r in result["signals"]))
        self.assertTrue(any("保護委託優先" in m["reason"] for m in result["indicators"]))

    def test_hybrid_experiment_can_rerun(self):
        self.save()
        report=self.replay(dict(self.cfg,strategies=["qualityTrend"],duration=10,sensitivity=True))
        trials=report["experiment"]["trials"]
        self.assertTrue(all(t["status"]=="完成" for t in trials))
        self.assertEqual({r["params"]["duration"] for r in trials if r["phase"]=="敏感度"},{5,10,15})
