# CoachList

CoachList is a booking desk for organisers of supporter coach trips. It replaces the spreadsheet and chat history with one place to hold seats, record bank transfers, manage a waiting list, and check people in at the pickup point.

The project is based on the workflow from an actual Hastings–Old Trafford coach trip. The included demo uses the 16-seat capacity and £35 return fare, with fictional passengers and a future departure date.

## Run it locally

Requires Python 3.11+ with SQLite 3.35+ and a browser. From the repository root on Ubuntu, macOS or WSL:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
coachlist --demo
```

Open [the trip desk](http://127.0.0.1:8000). The [API documentation](http://127.0.0.1:8000/docs) is generated from the FastAPI routes. In Windows PowerShell, use `.venv\Scripts\Activate.ps1` to activate the environment.

Run `coachlist` without `--demo` to start with a separate, empty database. Use `--db /path/to/file.sqlite3` to choose an explicit database file, or `--port 8001` to use a different loopback port.

## Try the demo

1. Open the **Waitlist** tab. Jordan's group needs three seats, and Casey needs one. Two seats are free, so Jordan stays first and Casey stays second.
2. In **Bookings**, cancel Riley's two-seat hold. Jordan and Casey both move to held status, in order. Open **Closed** to find Riley's £35 refund balance and log the refund after sending it.
3. Record payment for Jordan's group, then check in the booking. The passenger CSV includes confirmed groups and their check-in timestamps. The default export omits contact details.
4. Open **Draft trip update** to copy the route, fare and current availability into a message. The draft contains no passenger details.

## Booking rules

| Event | Result |
| --- | --- |
| Group requests seats | CoachList holds the whole group if there is room and the queue is empty. Otherwise it joins the end of the queue. |
| A hold expires or a group cancels | Seats return to inventory. Before the cutoff, CoachList offers them to waiting groups in order. It stops when the next group cannot fit. |
| Booking cutoff passes | New bookings and waitlist offers stop. Existing holds remain payable until their deadline, capped at departure. |
| Organiser records a payment | An active hold becomes confirmed when its entire fare is paid. A repeated reference and amount on the same booking are safe to retry. |
| A paid booking expires or is cancelled | The remaining net payment becomes a refund balance. The organiser records refunds after returning the money. |
| Organiser checks in a booking | A fully paid group is marked as boarded together. The operation can be safely retried. |

## How it works

- `coachlist/static/` contains the organiser UI. It calls a same-origin JSON API and polls the active trip for updated holds.
- `coachlist/api.py` validates input and serves the UI, API docs and passenger CSV.
- `coachlist/service.py` owns business rules. The clock is injectable, so tests can advance time without sleeping.
- `coachlist/db.py` and `schema.sql` own persistence. A SQLite `BEGIN IMMEDIATE` transaction serialises seat claims. Expiring holds, promoting groups, adding a ledger entry, and writing the associated activity are atomic within each operation.
- Money is stored as integer pence. Payments and refunds are ledger entries. Payment and refund references are unique per booking, and entries are never overwritten by a retry.

CoachList is a single-organiser app served on loopback. All transfers, refunds and group messages happen outside the app. Enter trip times in your device's local time. The desk displays UK time, and the database stores UTC. Holds reconcile when a trip is read or changed. The app needs to be running for an open browser tab to keep reconciling holds while you work.

## Tests

```bash
python -m unittest discover -s tests -v
node --check coachlist/static/desk.js  # Optional, requires Node.js
```

The time-controlled tests cover exact cutoff boundaries, queue order, partial payments, idempotent retries and expiry. A concurrent test has eight requests contend for the last seat. The API tests cover CSV output, date validation and booking isolation across trips. The GitHub Actions workflow runs the suite on Python 3.11–3.13.

## Next iterations

- Check in named passengers individually, so a group can arrive at different times or pickup points.
- Preview bank CSV imports and match transfers to bookings, with ambiguous matches left for manual review.
- Add an organiser access model before supporting shared use from multiple devices.

Passenger databases stay local. The repository ignores SQLite databases and their sidecar files. The application and demo use separate databases by default.
