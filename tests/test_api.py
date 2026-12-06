import csv
import io
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from coachlist.api import create_app
from coachlist.db import Database
from coachlist.service import CoachDesk


class ApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        desk = CoachDesk(Database(Path(directory.name) / "api.sqlite3"), lambda: datetime(2026, 4, 20, tzinfo=UTC))
        self.client = self.enterContext(TestClient(create_app(desk), base_url="http://localhost"))
        self.trip_data = {
            "title": "Away trip", "origin": "Hastings", "destination": "Manchester", "capacity": 2,
            "fare_pence": 3500, "departure_at": "2026-04-26T07:15:00+01:00", "booking_closes_at": "2026-04-24T12:00:00+01:00",
        }

    def create_trip(self):
        response = self.client.post("/api/trips", json=self.trip_data)
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_manifest_only_includes_confirmed_groups_and_omits_contacts_by_default(self):
        trip = self.create_trip()
        path = f"/api/trips/{trip['id']}"
        confirmed = self.client.post(f"{path}/bookings", json={"name": "=Formula()", "contact": "+44 123", "seats": 2}).json()
        self.client.post(f"{path}/bookings", json={"name": "Waitlisted"})
        payment = self.client.post(f"{path}/bookings/{confirmed['id']}/payments", json={"amount_pence": 7000, "reference": "bank"})
        self.assertEqual(payment.json()["status"], "confirmed")
        response = self.client.get(f"{path}/manifest.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment;", response.headers["content-disposition"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Lead passenger"], "'=Formula()")
        self.assertNotIn("Contact", rows[0])
        with_contacts = self.client.get(f"{path}/manifest.csv?include_contacts=true")
        self.assertEqual(list(csv.DictReader(io.StringIO(with_contacts.text)))[0]["Contact"], "'+44 123")

    def test_http_validates_date_order_strict_pence_and_timezone(self):
        for change in ({"fare_pence": 35.50}, {"departure_at": "2026-04-26T07:15:00"},
                       {"booking_closes_at": "2026-04-27T12:00:00Z"}):
            with self.subTest(change=change):
                self.assertEqual(self.client.post("/api/trips", json=self.trip_data | change).status_code, 422)
        self.assertEqual(self.create_trip()["departure_at"], "2026-04-26T06:15:00.000000+00:00")

    def test_booking_cannot_be_changed_from_another_trip(self):
        a, b = self.create_trip(), self.create_trip()
        booking = self.client.post(f"/api/trips/{a['id']}/bookings", json={"name": "Passenger"}).json()
        response = self.client.post(f"/api/trips/{b['id']}/bookings/{booking['id']}/cancel")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(f"/api/trips/{a['id']}").json()["bookings"][0]["status"], "held")

    def test_shell_docs_and_origin_guard(self):
        self.assertIn("CoachList", self.client.get("/").text)
        self.assertEqual(self.client.get("/static/desk.js").status_code, 200)
        self.assertIn("/api/trips/{trip_id}", self.client.get("/openapi.json").json()["paths"])
        rejected = self.client.post("/api/trips", json=self.trip_data, headers={"Origin": "https://example.org"})
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "example.org"}).status_code, 400)
        same_origin = self.client.post("/api/trips", json=self.trip_data, headers={"Origin": "http://localhost"})
        self.assertEqual(same_origin.status_code, 201)
