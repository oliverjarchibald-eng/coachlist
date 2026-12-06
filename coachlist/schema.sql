BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    departure_at TEXT NOT NULL,
    booking_closes_at TEXT NOT NULL CHECK (booking_closes_at <= departure_at),
    capacity INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 100),
    fare_pence INTEGER NOT NULL CHECK (fare_pence BETWEEN 1 AND 100000),
    hold_hours INTEGER NOT NULL CHECK (hold_hours BETWEEN 1 AND 168),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    name TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    seats INTEGER NOT NULL CHECK (seats > 0),
    status TEXT NOT NULL CHECK (status IN ('waitlisted', 'held', 'confirmed', 'cancelled', 'expired')),
    created_at TEXT NOT NULL,
    hold_until TEXT,
    checked_in_at TEXT,
    CHECK ((status = 'held') = (hold_until IS NOT NULL)),
    CHECK (checked_in_at IS NULL OR status = 'confirmed')
);

CREATE INDEX IF NOT EXISTS bookings_trip_status ON bookings(trip_id, status, id);
CREATE INDEX IF NOT EXISTS bookings_due_holds ON bookings(trip_id, hold_until) WHERE status = 'held';

CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    amount_pence INTEGER NOT NULL CHECK (amount_pence <> 0),
    reference TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (booking_id, reference)
);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    booking_id INTEGER REFERENCES bookings(id),
    kind TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS activity_trip ON activity(trip_id, id DESC);

PRAGMA user_version = 1;
COMMIT;
