import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

from coachlist.db import Database
from coachlist.models import BookingInput, LedgerInput, TripInput
from coachlist.service import BookingError, CoachDesk, timestamp


class DeskTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 10, 21, 12, tzinfo=UTC)
        self.database = Database(Path(directory.name) / "test.sqlite3")
        self.database.initialize()
        self.desk = CoachDesk(self.database, lambda: self.now)
        self.trip = self.make_trip()

    def make_trip(self, *, capacity=4, hold_hours=2, closes_in=24, departs_in=48):
        return self.desk.create_trip(TripInput(
            title="Saturday away day", origin="Hastings", destination="Manchester", capacity=capacity,
            fare_pence=3500, hold_hours=hold_hours, departure_at=self.now + timedelta(hours=departs_in),
            booking_closes_at=self.now + timedelta(hours=closes_in),
        ))["id"]

    def add(self, name, seats=1):
        return self.desk.add_booking(self.trip, BookingInput(name=name, seats=seats))

    def pay(self, booking, amount, reference="transfer", *, refund=False):
        return self.desk.record_money(
            self.trip, booking["id"], LedgerInput(amount_pence=amount, reference=reference), refund=refund,
        )

    def rows(self):
        return {row["name"]: row for row in self.desk.snapshot(self.trip)["bookings"]}

    def test_waitlist_does_not_split_group_or_skip_it(self):
        two = self.add("Two seats", 2)
        one = self.add("One seat")
        head = self.add("First waiting", 3)
        tail = self.add("Second waiting")
        self.assertEqual((head["status"], tail["status"]), ("waitlisted", "waitlisted"))
        rows = self.rows()
        self.assertEqual((rows["First waiting"]["queue_position"], rows["Second waiting"]["queue_position"]), (1, 2))
        self.assertTrue(self.desk.snapshot(self.trip)["summary"]["queue_blocked"])
        self.desk.cancel(self.trip, two["id"])
        rows = self.rows()
        self.assertEqual(rows["First waiting"]["status"], "held")
        self.assertEqual(rows["Second waiting"]["queue_position"], 1)
        self.desk.cancel(self.trip, one["id"])
        self.assertEqual(self.rows()["Second waiting"]["status"], "held")
        self.assertEqual(self.desk.snapshot(self.trip)["summary"]["available_seats"], 0)

    def test_cancelling_head_releases_free_seats_to_next_group(self):
        self.add("Existing", 3)
        head = self.add("Waiting for two", 2)
        self.add("Waiting for one")
        self.desk.cancel(self.trip, head["id"])
        self.assertEqual(self.rows()["Waiting for one"]["status"], "held")

    def test_expiry_promotes_and_retains_partial_payment_as_refund_due(self):
        hold = self.add("Held", 4)
        self.pay(hold, 2500)
        self.add("Waiting", 3)
        self.now += timedelta(hours=2)
        with self.assertRaisesRegex(BookingError, "active hold"):
            self.pay(hold, 4000, "late")
        rows = self.rows()
        self.assertEqual(rows["Held"]["refund_due_pence"], 2500)
        self.assertEqual(rows["Held"]["status"], "expired")
        self.assertEqual(rows["Waiting"]["hold_until"], timestamp(self.now + timedelta(hours=2)))
        self.assertEqual(self.desk.snapshot(self.trip)["summary"]["refund_due_pence"], 2500)

    def test_cutoff_blocks_new_bookings_and_promotions_including_at_boundary(self):
        self.trip = self.make_trip(capacity=2, closes_in=1)
        hold = self.add("Held", 2)
        self.add("Queued")
        self.now += timedelta(hours=1)
        with self.assertRaisesRegex(BookingError, "closed"):
            self.add("Late")
        self.desk.cancel(self.trip, hold["id"])
        self.assertEqual(self.rows()["Queued"]["status"], "waitlisted")
        summary = self.desk.snapshot(self.trip)["summary"]
        self.assertTrue(summary["closed"])
        self.assertEqual(summary["available_seats"], 2)

    def test_existing_hold_can_be_paid_after_cutoff_and_expires_by_departure(self):
        self.trip = self.make_trip(hold_hours=4, closes_in=1, departs_in=3)
        paid = self.add("Paid later")
        unpaid = self.add("Unpaid")
        self.assertEqual(unpaid["hold_until"], timestamp(self.now + timedelta(hours=3)))
        self.now += timedelta(hours=1)
        self.assertEqual(self.pay(paid, 3500)["status"], "confirmed")
        self.now += timedelta(hours=2)
        self.assertEqual(self.rows()["Unpaid"]["status"], "expired")
        self.assertEqual(self.rows()["Paid later"]["status"], "confirmed")

    def test_money_in_pence_refunds_and_idempotent_references(self):
        booking = self.add("Group", 2)
        self.assertEqual(self.pay(booking, 1234, "first")["balance_pence"], 5766)
        self.assertEqual(self.pay(booking, 1234, "first")["paid_pence"], 1234)
        with self.assertRaisesRegex(BookingError, "already used"):
            self.pay(booking, 1235, "first")
        with self.assertRaisesRegex(BookingError, "exceed"):
            self.pay(booking, 5767, "overpayment")
        confirmed = self.pay(booking, 5766, "final")
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertIsNone(confirmed["hold_until"])
        self.assertEqual(self.pay(booking, 5766, "final")["paid_pence"], 7000)
        with self.assertRaisesRegex(BookingError, "Refunds require"):
            self.pay(booking, 100, "early", refund=True)
        cancelled = self.desk.cancel(self.trip, booking["id"])
        self.assertEqual(cancelled["refund_due_pence"], 7000)
        self.assertEqual(self.pay(booking, 2000, "refund-1", refund=True)["refund_due_pence"], 5000)
        self.assertEqual(self.pay(booking, 2000, "refund-1", refund=True)["refund_due_pence"], 5000)
        with self.assertRaisesRegex(BookingError, "remaining refund balance"):
            self.pay(booking, 5001, "too much", refund=True)
        self.assertEqual(self.pay(booking, 5000, "refund-2", refund=True)["refund_due_pence"], 0)
        activity = self.desk.snapshot(self.trip)["activity"]
        self.assertEqual(sum(row["kind"] == "payment_recorded" for row in activity), 2)
        self.assertEqual(sum(row["kind"] == "refund_recorded" for row in activity), 2)

    def test_checkin_is_idempotent_and_requires_full_payment(self):
        booking = self.add("Boarding", 2)
        with self.assertRaisesRegex(BookingError, "fully paid"):
            self.desk.check_in(self.trip, booking["id"])
        self.pay(booking, 7000)
        checked = self.desk.check_in(self.trip, booking["id"])
        self.now += timedelta(minutes=5)
        self.assertEqual(self.desk.check_in(self.trip, booking["id"]), checked)
        with self.assertRaisesRegex(BookingError, "checked-in"):
            self.desk.cancel(self.trip, booking["id"])
        self.assertEqual(self.desk.snapshot(self.trip)["summary"]["checked_in_seats"], 2)

    def test_group_larger_than_coach_is_never_queued(self):
        with self.assertRaisesRegex(BookingError, "larger"):
            self.add("Too large", 5)
        self.assertEqual(self.rows(), {})

    def test_concurrent_claims_cannot_oversell_last_seat(self):
        self.trip = self.make_trip(capacity=1)
        start = Barrier(8)

        def book(index):
            start.wait(timeout=5)
            return self.add(f"Passenger {index}")["status"]

        with ThreadPoolExecutor(max_workers=8) as workers:
            statuses = list(workers.map(book, range(8)))
        self.assertEqual(statuses.count("held"), 1)
        self.assertEqual(statuses.count("waitlisted"), 7)
        self.assertEqual(self.desk.snapshot(self.trip)["summary"]["available_seats"], 0)

    def test_reopening_database_preserves_bookings(self):
        saved = self.add("Saved")
        reopened = Database(self.database.path)
        reopened.initialize()
        desk = CoachDesk(reopened, lambda: self.now)
        self.assertEqual(desk.snapshot(self.trip)["bookings"], [saved])

    def test_database_rejects_unknown_schema_version(self):
        with sqlite3.connect(self.database.path) as connection:
            connection.execute("PRAGMA user_version = 999")
        with self.assertRaisesRegex(RuntimeError, "Unsupported database schema version"):
            self.database.initialize()
