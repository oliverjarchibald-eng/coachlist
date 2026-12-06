"""Inputs shared by the HTTP API and the demo fixtures."""

from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TripInput(Input):
    title: Name
    origin: Name
    destination: Name
    departure_at: AwareDatetime
    booking_closes_at: AwareDatetime
    capacity: int = Field(ge=1, le=100, strict=True)
    fare_pence: int = Field(ge=1, le=100_000, strict=True)
    hold_hours: int = Field(default=24, ge=1, le=168, strict=True)

    @model_validator(mode="after")
    def check_dates(self):
        if self.booking_closes_at > self.departure_at:
            raise ValueError("Booking must close by departure.")
        return self


class BookingInput(Input):
    name: Name
    contact: Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)] = ""
    seats: int = Field(default=1, ge=1, le=100, strict=True)


class LedgerInput(Input):
    amount_pence: int = Field(ge=1, le=10_000_000, strict=True)
    reference: Name
