"""Transactional booking, waitlist and payment rules."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from coachlist.db import Database
from coachlist.models import BookingInput, LedgerInput, TripInput

Connection = sqlite3.Connection
Row = sqlite3.Row
ACTIVE = {"held", "confirmed"}
CLOSED = {"cancelled", "expired"}

BOOKING_SELECT = """
    SELECT b.*, COALESCE(
        (SELECT SUM(l.amount_pence) FROM ledger l WHERE l.booking_id = b.id), 0
    ) AS paid_pence
    FROM bookings b
"""


class BookingError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


class CoachDesk:
    def __init__(self, database: Database, clock: Callable[[], datetime] | None = None):
        self.database = database
        self.clock = clock or (lambda: datetime.now(UTC))

    def create_trip(self, data: TripInput) -> dict:
        with self.database.write() as connection:
            now = timestamp(self.clock())
            closes = timestamp(data.booking_closes_at)
            if closes <= now:
                raise BookingError(422, "The booking deadline must be in the future.")
            trip_id = connection.execute(
                """INSERT INTO trips (title, origin, destination, departure_at, booking_closes_at,
                                      capacity, fare_pence, hold_hours, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (data.title, data.origin, data.destination, timestamp(data.departure_at), closes,
                 data.capacity, data.fare_pence, data.hold_hours, now),
            ).lastrowid
            self._event(connection, trip_id, None, "trip_created", now)
            return dict(self._trip(connection, trip_id))

    def list_trips(self) -> list[dict]:
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM trips ORDER BY departure_at DESC, id DESC"
            )]

    def snapshot(self, trip_id: int) -> dict:
        with self._trip_write(trip_id) as (connection, trip, now):
            bookings = [self._booking_data(row, trip) for row in connection.execute(
                BOOKING_SELECT + " WHERE b.trip_id = ? ORDER BY b.id", (trip_id,)
            )]
            confirmed = sum(row["seats"] for row in bookings if row["status"] == "confirmed")
            held = sum(row["seats"] for row in bookings if row["status"] == "held")
            available = trip["capacity"] - confirmed - held
            waiting = [row for row in bookings if row["status"] == "waitlisted"]
            for position, booking in enumerate(waiting, start=1):
                booking["queue_position"] = position
            activity = []
            for row in connection.execute(
                """SELECT a.*, b.name FROM activity a LEFT JOIN bookings b ON b.id = a.booking_id
                   WHERE a.trip_id = ? ORDER BY a.id DESC LIMIT 50""", (trip_id,),
            ):
                activity.append(dict(row) | {"details": json.loads(row["details"])})
            return {
                "trip": dict(trip), "bookings": bookings, "activity": activity,
                "summary": {
                    "confirmed_seats": confirmed, "held_seats": held, "available_seats": available,
                    "waitlisted_groups": len(waiting),
                    "waitlisted_seats": sum(row["seats"] for row in waiting),
                    "checked_in_seats": sum(row["seats"] for row in bookings if row["checked_in_at"]),
                    "net_collected_pence": sum(row["paid_pence"] for row in bookings),
                    "active_balance_pence": sum(row["balance_pence"] for row in bookings),
                    "refund_due_pence": sum(row["refund_due_pence"] for row in bookings),
                    "closed": now >= trip["booking_closes_at"],
                    "next_expiry_at": min(
                        (row["hold_until"] for row in bookings if row["hold_until"]), default=None,
                    ),
                    "queue_blocked": bool(waiting and 0 < available < waiting[0]["seats"]),
                },
            }

    def add_booking(self, trip_id: int, data: BookingInput) -> dict:
        with self._trip_write(trip_id) as (connection, trip, now):
            if now >= trip["booking_closes_at"]:
                raise BookingError(409, "Booking has closed for this trip.")
            if data.seats > trip["capacity"]:
                raise BookingError(422, "The group is larger than the coach capacity.")
            has_queue = connection.execute(
                "SELECT 1 FROM bookings WHERE trip_id = ? AND status = 'waitlisted' LIMIT 1", (trip_id,),
            ).fetchone()
            can_hold = not has_queue and data.seats <= self._available(connection, trip)
            status = "held" if can_hold else "waitlisted"
            hold_until = self._hold_deadline(trip, now) if can_hold else None
            booking_id = connection.execute(
                """INSERT INTO bookings (trip_id, name, contact, seats, status, created_at, hold_until)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (trip_id, data.name, data.contact, data.seats, status, now, hold_until),
            ).lastrowid
            self._event(connection, trip_id, booking_id, "booking_held" if can_hold else "waitlisted", now)
            return self._booking_data(self._booking(connection, trip_id, booking_id), trip)

    def record_money(self, trip_id: int, booking_id: int, data: LedgerInput, *, refund: bool) -> dict:
        with self._trip_write(trip_id) as (connection, trip, now):
            booking = self._booking(connection, trip_id, booking_id)
            amount = -data.amount_pence if refund else data.amount_pence
            previous = connection.execute(
                "SELECT amount_pence FROM ledger WHERE booking_id = ? AND reference = ?",
                (booking_id, data.reference),
            ).fetchone()
            if previous:
                if previous["amount_pence"] != amount:
                    raise BookingError(409, "That reference is already used for a different amount or entry type.")
                return self._booking_data(booking, trip)

            total = booking["seats"] * trip["fare_pence"]
            if refund:
                if booking["status"] not in CLOSED or booking["paid_pence"] < data.amount_pence:
                    raise BookingError(409, "Refunds require a cancelled or expired booking and a remaining refund balance.")
            elif booking["status"] != "held" or booking["paid_pence"] + amount > total:
                raise BookingError(409, "Payments require an active hold and cannot exceed the outstanding fare.")

            connection.execute(
                "INSERT INTO ledger (booking_id, amount_pence, reference, created_at) VALUES (?, ?, ?, ?)",
                (booking_id, amount, data.reference, now),
            )
            self._event(connection, trip_id, booking_id, "refund_recorded" if refund else "payment_recorded", now,
                        amount_pence=data.amount_pence, reference=data.reference)
            if not refund and booking["paid_pence"] + amount == total:
                connection.execute("UPDATE bookings SET status = 'confirmed', hold_until = NULL WHERE id = ?", (booking_id,))
                self._event(connection, trip_id, booking_id, "confirmed", now)
            return self._booking_data(self._booking(connection, trip_id, booking_id), trip)

    def cancel(self, trip_id: int, booking_id: int) -> dict:
        with self._trip_write(trip_id) as (connection, trip, now):
            booking = self._booking(connection, trip_id, booking_id)
            if booking["status"] == "cancelled":
                return self._booking_data(booking, trip)
            if booking["status"] == "expired" or booking["checked_in_at"]:
                raise BookingError(409, "Expired and checked-in bookings cannot be cancelled.")
            connection.execute("UPDATE bookings SET status = 'cancelled', hold_until = NULL WHERE id = ?", (booking_id,))
            self._event(connection, trip_id, booking_id, "cancelled", now)
            self._reconcile(connection, trip, now)
            return self._booking_data(self._booking(connection, trip_id, booking_id), trip)

    def check_in(self, trip_id: int, booking_id: int) -> dict:
        with self._trip_write(trip_id) as (connection, trip, now):
            booking = self._booking(connection, trip_id, booking_id)
            if booking["status"] != "confirmed":
                raise BookingError(409, "Check-in requires a fully paid booking.")
            if not booking["checked_in_at"]:
                connection.execute("UPDATE bookings SET checked_in_at = ? WHERE id = ?", (now, booking_id))
                self._event(connection, trip_id, booking_id, "checked_in", now)
            return self._booking_data(self._booking(connection, trip_id, booking_id), trip)

    @contextmanager
    def _trip_write(self, trip_id: int) -> Iterator[tuple[Connection, Row, str]]:
        # Keep deadline changes even when a user action is rejected after reconciliation.
        rejected = None
        with self.database.write() as connection:
            trip = self._trip(connection, trip_id)
            now = timestamp(self.clock())
            self._reconcile(connection, trip, now)
            connection.execute("SAVEPOINT action")
            try:
                yield connection, trip, now
            except BookingError as exc:
                connection.execute("ROLLBACK TO action")
                rejected = exc
            connection.execute("RELEASE action")
        if rejected:
            raise rejected

    def _reconcile(self, connection: Connection, trip: Row, now: str) -> None:
        due = connection.execute(
            """UPDATE bookings SET status = 'expired', hold_until = NULL
               WHERE trip_id = ? AND status = 'held' AND hold_until <= ? RETURNING id""",
            (trip["id"], now),
        ).fetchall()
        for row in sorted(due, key=lambda item: item["id"]):
            self._event(connection, trip["id"], row["id"], "expired", now)
        if now >= trip["booking_closes_at"]:
            return

        available = self._available(connection, trip)
        if not available:
            return
        waiting = connection.execute(
            "SELECT id, seats FROM bookings WHERE trip_id = ? AND status = 'waitlisted' ORDER BY id",
            (trip["id"],),
        ).fetchall()
        for row in waiting:
            if row["seats"] > available:
                break
            connection.execute(
                "UPDATE bookings SET status = 'held', hold_until = ? WHERE id = ?",
                (self._hold_deadline(trip, now), row["id"]),
            )
            self._event(connection, trip["id"], row["id"], "promoted", now)
            available -= row["seats"]

    @staticmethod
    def _available(connection: Connection, trip: Row) -> int:
        used = connection.execute(
            "SELECT COALESCE(SUM(seats), 0) FROM bookings WHERE trip_id = ? AND status IN ('held', 'confirmed')",
            (trip["id"],),
        ).fetchone()[0]
        return trip["capacity"] - used

    @staticmethod
    def _trip(connection: Connection, trip_id: int) -> Row:
        trip = connection.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if trip is None:
            raise BookingError(404, "Trip not found.")
        return trip

    @staticmethod
    def _booking(connection: Connection, trip_id: int, booking_id: int) -> Row:
        booking = connection.execute(
            BOOKING_SELECT + " WHERE b.trip_id = ? AND b.id = ?", (trip_id, booking_id),
        ).fetchone()
        if booking is None:
            raise BookingError(404, "Booking not found on this trip.")
        return booking

    @staticmethod
    def _booking_data(booking: Row, trip: Row) -> dict:
        fare = trip["fare_pence"] * booking["seats"]
        return dict(booking) | {
            "fare_pence": fare,
            "balance_pence": fare - booking["paid_pence"] if booking["status"] in ACTIVE else 0,
            "refund_due_pence": booking["paid_pence"] if booking["status"] in CLOSED else 0,
        }

    @staticmethod
    def _hold_deadline(trip: Row, now: str) -> str:
        end = datetime.fromisoformat(now) + timedelta(hours=trip["hold_hours"])
        return min(timestamp(end), trip["departure_at"])

    @staticmethod
    def _event(connection: Connection, trip_id: int, booking_id: int | None, kind: str, now: str, **details) -> None:
        connection.execute(
            "INSERT INTO activity (trip_id, booking_id, kind, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (trip_id, booking_id, kind, json.dumps(details), now),
        )
