"""FastAPI endpoints and same-origin browser shell."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from coachlist.manifest import manifest
from coachlist.models import BookingInput, LedgerInput, TripInput
from coachlist.service import BookingError, CoachDesk

STATIC = Path(__file__).with_name("static")


def create_app(desk: CoachDesk, *, demo: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        desk.database.initialize()
        yield

    app = FastAPI(title="CoachList", version="0.1.0", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
            if origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "Cross-origin changes are blocked."}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(BookingError)
    async def booking_error(_request: Request, exception: BookingError):
        return JSONResponse({"detail": str(exception)}, status_code=exception.status)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/settings")
    def settings():
        return {"demo": demo}

    @app.get("/api/trips")
    def list_trips():
        return desk.list_trips()

    @app.post("/api/trips", status_code=201)
    def create_trip(data: TripInput):
        return desk.create_trip(data)

    @app.get("/api/trips/{trip_id}")
    def trip(trip_id: int):
        return desk.snapshot(trip_id)

    @app.post("/api/trips/{trip_id}/bookings", status_code=201)
    def add_booking(trip_id: int, data: BookingInput):
        return desk.add_booking(trip_id, data)

    @app.post("/api/trips/{trip_id}/bookings/{booking_id}/payments")
    def payment(trip_id: int, booking_id: int, data: LedgerInput):
        return desk.record_money(trip_id, booking_id, data, refund=False)

    @app.post("/api/trips/{trip_id}/bookings/{booking_id}/refunds")
    def refund(trip_id: int, booking_id: int, data: LedgerInput):
        return desk.record_money(trip_id, booking_id, data, refund=True)

    @app.post("/api/trips/{trip_id}/bookings/{booking_id}/cancel")
    def cancel(trip_id: int, booking_id: int):
        return desk.cancel(trip_id, booking_id)

    @app.post("/api/trips/{trip_id}/bookings/{booking_id}/check-in")
    def check_in(trip_id: int, booking_id: int):
        return desk.check_in(trip_id, booking_id)

    @app.get("/api/trips/{trip_id}/manifest.csv")
    def export_manifest(trip_id: int, include_contacts: bool = False):
        snapshot = desk.snapshot(trip_id)
        return Response(
            manifest(snapshot["bookings"], include_contacts=include_contacts),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="coachlist-trip-{trip_id}.csv"'},
        )

    return app
