"""Confirmed passenger manifest in a spreadsheet-friendly format."""

import csv
import io


def spreadsheet_text(value: str) -> str:
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def manifest(bookings: list[dict], *, include_contacts: bool = False) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    columns = ["Booking ID", "Lead passenger", "Seats", "Checked in (UTC)"]
    if include_contacts:
        columns.append("Contact")
    writer.writerow(columns)
    for booking in bookings:
        if booking["status"] != "confirmed":
            continue
        row = [booking["id"], spreadsheet_text(booking["name"]), booking["seats"], booking["checked_in_at"] or ""]
        if include_contacts:
            row.append(spreadsheet_text(booking["contact"]))
        writer.writerow(row)
    return buffer.getvalue()
