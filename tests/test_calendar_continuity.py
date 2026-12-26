"""Offline calendar upgrades against isolated, synthetic paper and forecast journals."""
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.quant.tracking import calendars
from quantpilot.research import sessions, tracking
from tests import test_paper_trading as cases


class CalendarTests(unittest.TestCase):
    setUp = cases.PaperTests.setUp
    snapshot = cases.PaperTests.snapshot
    view = cases.PaperTests.view
    post = cases.PaperTests.post
    call = cases.PaperTests.call
    issue = cases.PaperTests.issue

    def pending(self):
        self.post("start", config=cases.CONFIG)
        return self.post("order", side="buy", qty=10, note="日曆測試")

    def test_term_menu_cross_year_half_day_and_unverified_years(self):
        self.assertEqual(self.call("terms")["targets"]["sessions-5"]["target"], self.rows[124]["date"])
        self.assertFalse(catalog.path(self.root).exists())
        tw = tracking.terms("2026-12-18", "TW")
        self.assertEqual(len(tw["targets"]), 10)
        self.assertTrue(tw["targets"]["sessions-250"]["target"])
        self.assertIsNone(tw["targets"]["months-12"]["target"])
        us = tracking.terms("2026-12-18", "US")
        for menu in (tw, us):
            self.assertIsNone(menu["targets"]["months-36"]["target"])
        taipei, ny = calendars.current("TW"), calendars.current("US")
        self.assertEqual(taipei.target("2026-12-31", 1), "2027-01-04")
        self.assertIsNone(taipei.boundary("2028-01-03", "TW"))
        self.assertIsNone(ny.boundary("2029-01-03", "US"))
        self.assertEqual(taipei.boundary("2026-11-27", "TW").strftime("%H:%M"), "13:30")
        self.assertEqual(ny.boundary("2026-11-27", "US").strftime("%H:%M"), "13:00")
        rows = [(d, s, z, a, "16:00" if d=="2026-11-27" else b) for d,s,z,a,b in ny.rows]
        newer = calendars.Calendar("US", "changed", rows)
        diff = calendars.compare(ny, newer, "2026-11-25", "2026-11-27",
                                 signal="2026-11-25", target="2026-11-27")
        self.assertFalse(diff["compatible"])
        self.assertEqual(diff["changes"][0]["before"][-1], "13:00")

    def test_explicit_paper_continuation_does_not_fill(self):
        initial = self.pending()
        self.snapshot(121)
        with patch.object(sessions, "VERSION", "next"):
            review = self.view()["calendarReview"]
            self.assertTrue(review["compatible"])
            self.assertEqual(review["oldTarget"], self.rows[120]["date"])
            self.assertEqual(review["newDue"], self.rows[122]["date"])
            with self.assertRaises(ValueError):
                self.post("advance")
            for changes in [dict(confirm=False), dict(signature="stale"), dict(head=initial["events"][0]["id"])]:
                with self.assertRaises(ValueError):
                    self.post("calendar", **dict(dict(signature=review["signature"]), **changes))
            result = self.post("calendar", signature=review["signature"])
            self.assertEqual(result["events"][:-1], initial["events"])
            self.assertIsNone(result["calendarReview"])
            self.assertEqual(result["account"]["pending"], initial["account"]["pending"])
            self.assertEqual(result["account"]["summary"]["shares"], 0)
            self.assertEqual(self.post("advance")["account"]["summary"]["shares"], 10)

    def test_changed_open_replays_filled_order_at_original_clock(self):
        self.pending()
        self.snapshot(121)
        original = self.post("advance")
        real = sessions.hours
        day = self.rows[120]["date"]
        def changed(d, market):
            return (550, 810) if d.isoformat()==day else real(d, market)
        with patch.object(sessions, "VERSION", "next"), patch.object(sessions, "hours", changed):
            state = self.view()
            self.assertEqual(state["account"]["orders"], original["account"]["orders"])
            review = state["calendarReview"]
            self.assertEqual(review["changes"][0]["after"][2], "09:10")
            self.assertEqual(review["affectedOrders"][0]["id"], original["account"]["orders"][0]["id"])
            self.assertFalse(review["compatible"])
            with self.assertRaises(ValueError):
                self.post("calendar", signature=review["signature"])

    def test_added_closure_does_not_move_order_or_settlement(self):
        initial = self.pending()
        self.snapshot(125)
        real = sessions.schedule
        for index in (120, 122):
            day = self.rows[index]["date"]
            def revised(market):
                for row in real(market):
                    yield (day, "休市", row[2], None, None) if row[0]==day else row
            with patch.object(sessions, "VERSION", "next"), patch.object(sessions, "schedule", revised):
                review = self.view()["calendarReview"]
                self.assertFalse(review["compatible"])
                self.assertEqual(review["oldTarget"] != review["newTarget"], index==120)
                self.assertNotEqual(review["oldDue"], review["newDue"])
                self.assertEqual(review["affectedOrders"][0]["due"], self.rows[122]["date"])
                with self.assertRaises(ValueError):
                    self.post("advance")
                self.assertEqual(self.view()["events"], initial["events"])

    def test_missing_calendar_does_not_reset_account(self):
        initial = self.pending()
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            con.execute("DELETE FROM sessions WHERE market='TW'")
            con.commit()
        with patch.object(sessions, "VERSION", "next"):
            state = self.view()
            self.assertIsNone(state["account"])
            self.assertIn("找不到", state["calendarReview"]["reason"])
            self.assertEqual(state["events"], initial["events"])
            with self.assertRaises(ValueError):
                self.post("start", config=cases.CONFIG)

    def test_corrupted_calendar_blocks_account_and_forecasts_even_without_upgrade(self):
        self.issue()
        self.pending()
        self.snapshot(125)
        with closing(sqlite3.connect(catalog.path(self.root))) as con:
            con.execute("UPDATE sessions SET closes='15:00' WHERE market='TW' AND day=?", (self.rows[120]["date"],))
            con.commit()
        self.assertIn("校驗失敗", self.view()["calendarReview"]["reason"])
        with self.assertRaises(ValueError):
            self.post("advance")
        for row in self.call("settle")["entries"]:
            self.assertIn("校驗失敗", row["calendarReview"]["reason"])
            self.assertEqual(row["state"], "排除")

    def test_unverified_settlement_cannot_be_ordered(self):
        self.rows = [dict(self.rows[0], date="2027-12-29")]
        self.snapshot(1)
        state = self.post("start", config=cases.CONFIG)
        self.assertIn("交割日", state["quote"]["blocked"])
        with self.assertRaisesRegex(ValueError, "交割日"):
            self.post("order", side="buy", qty=1, note="測試")
        self.assertFalse(self.view()["account"]["orders"])

    def test_forecasts_require_individual_confirmation(self):
        self.issue()
        self.snapshot(125)
        with patch.object(sessions, "VERSION", "next"):
            first = self.call("list")["entries"][0]
            fid = first["original"]["id"]
            with self.assertRaises(ValueError):
                self.call("calendar", id=fid, signature="stale")
            self.call("calendar", id=fid, signature=first["calendarReview"]["signature"])
            results = self.call("settle")["entries"]
            self.assertEqual([e["original"]["id"] for e in results if e["state"]=="已結算"], [fid])
            self.assertTrue(all(e["original"]["calendar"]!="next" for e in results))
            self.assertTrue(all(e["state"]=="排除" for e in results if e["original"]["id"]!=fid))

    def test_revalidation_uses_original_close_despite_changed_maturity(self):
        self.issue()
        self.snapshot(125)
        settled = self.call("settle")
        day, real = self.rows[124]["date"], sessions.hours
        def late(d, market):
            return (540, 900) if d.isoformat()==day else real(d, market)
        with patch.object(sessions, "VERSION", "next"), patch.object(sessions, "hours", late):
            entry = self.call("list")["entries"][0]
            self.assertFalse(entry["calendarReview"]["compatible"])
            with self.assertRaises(ValueError):
                self.call("calendar", id=entry["original"]["id"], signature=entry["calendarReview"]["signature"])
            result = self.call("revalidate", prior=None, signature=settled["monitor"]["signature"])
            self.assertFalse(result["validations"][0]["failures"])
            self.assertEqual(len(result["validations"][0]["verified"]), len(settled["entries"]))
