"""Run CoachList locally on the organiser’s machine."""

import argparse
from pathlib import Path

import uvicorn

from coachlist.api import create_app
from coachlist.db import Database
from coachlist.demo import seed
from coachlist.service import CoachDesk


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CoachList booking desk locally.")
    parser.add_argument("--db", type=Path, help="Path to a SQLite database")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--demo", action="store_true", help="Load fictional trip data into an empty database")
    options = parser.parse_args()
    database_path = options.db or Path("coachlist-demo.sqlite3" if options.demo else "coachlist.sqlite3")
    desk = CoachDesk(Database(database_path))
    if options.demo:
        desk.database.initialize()
        seed(desk)
    uvicorn.run(create_app(desk, demo=options.demo), host="127.0.0.1", port=options.port)


if __name__ == "__main__":
    main()
