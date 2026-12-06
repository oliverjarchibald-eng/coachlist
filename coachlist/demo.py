"""Fictional passengers for a repeatable walkthrough."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from coachlist.models import BookingInput, LedgerInput, TripInput
from coachlist.service import CoachDesk


def seed(desk: CoachDesk) -> None:
    if desk.list_trips():
        return
    london = ZoneInfo("Europe/London")
    today = desk.clock().astimezone(london).date()
    days_to_sunday = (6 - today.weekday()) % 7 + 7
    sunday = today + timedelta(days=days_to_sunday)
    trip = desk.create_trip(TripInput(
        title="Manchester United v Liverpool",
        origin="Hastings",
        destination="Old Trafford",
        departure_at=datetime.combine(sunday, time(7, 15), london),
        booking_closes_at=datetime.combine(sunday - timedelta(days=2), time(12), london),
        capacity=16,
        fare_pence=3500,
        hold_hours=24,
    ))
    passengers = [
        ("Alex Morgan", 3, 10500),
        ("Sam Bennett", 2, 7000),
        ("Jamie Clarke", 2, 7000),
        ("Ellie Shaw", 2, 7000),
        ("Chris Taylor", 2, 7000),
        ("Robin Wells", 1, 3500),
        ("Riley Parker", 2, 3500),
        ("Jordan Hayes", 3, 0),
        ("Casey Reed", 1, 0),
    ]
    for index, (name, seats, payment) in enumerate(passengers, 1):
        booking = desk.add_booking(trip["id"], BookingInput(name=name, seats=seats))
        if payment:
            desk.record_money(trip["id"], booking["id"], LedgerInput(
                amount_pence=payment, reference=f"DEMO-{index:03}",
            ), refund=False)
