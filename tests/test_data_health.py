"""Offline health planning. Calendar fixtures use synthetic bars, never a quote service."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from quantpilot.research import data_health as health
from tests.test_research_history import TW, US, TARGET, bar, document

NOW = datetime(2026, 12, 18, 22, tzinfo=timezone.utc)
STAMP = "20261218T210000000000Z"


def packet(rows, asset=TW, **extra):
    return dict(key=asset["market"]+"-"+asset["symbol"], stamp=STAMP, asset=asset, cutoff="2026-12-18",
                data=dict(prices=rows, **extra))


def query(obj, start, end, kind="prices", **extra):
    request = dict(period="custom", start=start, end=end, kinds=[kind], **extra)
    return health.inspect(obj, request, NOW)["groups"][0]


class DataHealthTests(unittest.TestCase):
    def test_sample_deficit_is_not_the_gap_count_and_is_recomputed(self):
        report = document()
        rows = report["research"]["data"]["prices"]
        rows[-10]["volume"] = 0
        obj = packet(rows)
        req = dict(period="custom", start=rows[0]["date"], end=obj["cutoff"])
        result = health.inspect(obj, req, NOW)
        self.assertEqual(result["groups"][0]["counts"]["缺漏"], 1)
        self.assertEqual(result["groups"][0]["ranges"][0]["start"], TARGET)
        self.assertEqual((result["sample"]["count"],result["sample"]["short"]), (337,168))
        rows.append(bar(TARGET))
        updated = health.inspect(obj, req, NOW)
        self.assertEqual(updated["sample"]["count"], 507)
        self.assertEqual(updated["groups"][0]["requests"], 0)
        self.assertEqual(updated["groups"][0]["counts"]["未核實"], 1)

    def test_leading_interior_trailing_holidays_halt_and_duplicate(self):
        obj = packet([bar("2025-08-05"),dict(bar("2025-08-08"),halted=True),
                      bar("2025-08-11"),dict(bar("2025-08-11"),close=101)])
        g = query(obj,"2025-08-01","2025-08-12")
        self.assertEqual(g["requests"], 3)
        self.assertEqual([r["count"] for r in g["ranges"] if r["selected"]], [2,2,1])
        self.assertEqual(g["counts"], {"休市":4, "缺漏":5, "停牌":1, "完整":1, "衝突":1})
        self.assertEqual(g["first"], g["last"])
        self.assertEqual(g["complete"], round(100/7,1))

    def test_unknown_calendar_and_incomplete_session_are_not_missing(self):
        obj = packet([], US)
        g = query(obj,"2029-01-02","2029-01-02")
        self.assertIsNone(g["complete"])
        self.assertEqual(g["counts"], {"未核實":1})
        req = dict(period="custom",start="2026-11-27",end="2026-11-27")
        before = datetime(2026,11,27,17,59,tzinfo=timezone.utc)
        self.assertEqual(health.inspect(obj,req,before)["groups"][0]["requests"], 0)
        self.assertEqual(health.inspect(obj,req,before.replace(hour=18))["groups"][0]["requests"], 1)

    def test_unaligned_observed_day_does_not_create_false_gap(self):
        obj=packet([bar(TARGET),bar("2025-08-04")])
        obj["cutoff"]=TARGET
        g=query(obj,TARGET,"2025-08-04")
        self.assertEqual(g["counts"], {"過期":1, "休市":2, "未核實":1})
        self.assertEqual(g["requests"],0)
        self.assertIsNone(g["complete"])

    def test_market_local_news_no_events_and_unsampled(self):
        news = [dict(published_at="2025-08-02T01:00:00Z", title="測試")]
        obj = packet([], US, events=news, coverage={"news":{"sampled":["2025-08-02"]}})
        g = query(obj, "2025-08-01", "2025-08-03", "news")
        self.assertEqual([c[1] for c in g["calendar"]], ["完整","已查無事件","未取樣"])
        self.assertIsNone(g["complete"])
        self.assertEqual(g["requests"],1)

    def test_dividend_without_payment_and_unsampled_action_days(self):
        src = dict(title="日線",series="history",kind="價格",actions=[dict(kind="dividends",date=TARGET,value=2)])
        obj = packet([bar(TARGET),bar("2025-08-04")], sources=[src])
        g = query(obj, TARGET,"2025-08-05","actions")
        self.assertEqual(g["counts"], {"缺漏":1, "未取樣":1, "已查無事件":1, "休市":2})
        self.assertIn("入帳日",g["ranges"][0]["reason"])

    def test_disclosures_and_fiscal_deadlines_never_assume_daily_coverage(self):
        obj = packet([], coverage={"facts":{"due":{"2025-03-31":"2025-05-15","2025-06-30":"2025-08-15"}}})
        facts = query(obj,"2025-01-01",TARGET,"facts")
        self.assertEqual(facts["counts"], {"缺漏":1})
        self.assertEqual(facts["calendar"][0][0],"2025-03-31")
        self.assertEqual(facts["complete"], 0)
        self.assertEqual(query(obj,TARGET,TARGET,"etf")["counts"], {"不適用":1})
        etf = packet([],dict(TW,symbol="0050",type="ETF"),coverage={"etf":{"disclosures":[TARGET]}})
        self.assertEqual(query(etf,"2025-01-01",TARGET,"etf")["counts"], {"缺漏":1})
        self.assertEqual(query(etf,TARGET,TARGET,"industry")["counts"], {"不適用":1})
        self.assertEqual(query(obj,"2025-01-01",TARGET,"industry")["counts"], {"未核實":2})

    def test_periods_cross_year_and_validation(self):
        obj = packet([])
        obj["cutoff"]="2024-02-29"
        for period, start in [("7d","2024-02-23"),("30d","2024-01-31"),("90d","2023-12-02"),
                              ("1y","2023-03-01"),("3y","2021-03-01"),("5y","2019-03-01")]:
            self.assertEqual(health.interval(period,{},obj,{})[0], start)
        for req in [dict(kinds=[]),dict(kinds=["prices"]*2),dict(mode="write"),dict(period="bad"),
                    dict(period="custom",start=TARGET,end="2025-07-31"),dict(period="custom"),
                    dict(period="custom",start="1999-01-01",end="2025-01-01"),
                    dict(strategy=dict(key="US-AAPL",stamp=STAMP))]:
            with self.assertRaises(ValueError):
                health.inspect(obj,req,NOW)

    def test_strategy_warmup_is_separate_from_requested_interval(self):
        obj = packet([bar("2025-07-31"),bar(TARGET)])
        cfg = dict(key=obj["key"],stamp=STAMP,start=TARGET,end=TARGET,strategies=["hold","ma","macd"],slow=20)
        result = health.inspect(obj,dict(period="strategy",strategy=cfg),NOW)
        self.assertEqual(result["groups"][0]["counts"], {"完整":1})
        self.assertEqual([w["short"] for w in result["warmup"]],[0,18,26])
        self.assertEqual(result["warmup"][1]["end"],"2025-07-31")
        self.assertEqual(health.inspect(obj,dict(period="strategy"),NOW)["groups"][0]["counts"]["缺漏"],252)

    def test_stale_and_revision_requests_are_distinct_and_read_only(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve()
            for stamp, factor in (("20261217T210000000000Z",1.1),(STAMP,1)):
                folder=root/"TW-2330"/stamp
                folder.mkdir(parents=True)
                report=document(factor=factor)
                (folder/"report.json").write_text(json.dumps(report),encoding="utf8")
                (folder/"dashboard.html").touch()
            req=dict(key="TW-2330",stamp=STAMP,period="7d",mode="revisions")
            def snapshot():
                return {p:p.read_bytes() for p in root.rglob("*") if p.is_file()}
            before=snapshot()
            result=health.exchange(root,req)
            self.assertEqual(result["groups"][0]["changed"],5)
            self.assertEqual(result["groups"][0]["requests"],1)
            self.assertEqual(before,snapshot())
            with self.assertRaises(ValueError):
                health.exchange(root,dict(req,stamp=result["previous"]))
        obj=packet([bar(TARGET)])
        obj["cutoff"]=TARGET
        self.assertEqual(query(obj,TARGET,TARGET,mode="stale")["requests"],1)
        self.assertEqual(query(obj,TARGET,TARGET)["requests"],0)
