"""Data shapes shared across the app.

`CustomerPreferences` is what Gemini fills in from a customer's reply email.
Its field descriptions are sent to the model, so they double as instructions.
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field

Weekday = Literal[
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]
WEEKDAYS: list[str] = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]


class UnavailableSlot(BaseModel):
    """A time when the customer cannot accept a delivery."""

    day: Literal[
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
        "Any",
    ] = Field(
        description="Day this applies to. Use 'Any' only if it applies to every day; "
        "otherwise add one entry per day."
    )
    start: Optional[str] = Field(
        default=None,
        description="Start time HH:MM (24h). Leave both start and end empty for the whole day.",
    )
    end: Optional[str] = Field(
        default=None,
        description="End time HH:MM (24h). Leave both start and end empty for the whole day.",
    )


class CustomerPreferences(BaseModel):
    """Answers extracted from a customer's reply to the delivery questions."""

    address_type: Literal["Residential", "Business", "Unknown"] = Field(
        description="Is the delivery address residential or a business?"
    )
    preferred_days: list[Weekday] = Field(
        default_factory=list,
        description="Days the customer prefers. Empty if they gave none or said any day.",
    )
    unavailable_slots: list[UnavailableSlot] = Field(
        default_factory=list,
        description="Days/times the customer cannot accept delivery. Also use this for "
        "day-specific exceptions, e.g. 'after 5pm only on Mondays' means after_5pm_ok=true "
        "plus 17:00-23:59 unavailable on each other weekday.",
    )
    available_from: Optional[str] = Field(
        default=None,
        description="Earliest delivery time HH:MM on any day, only if the customer states one "
        "(e.g. reception opens 08:30).",
    )
    available_until: Optional[str] = Field(
        default=None,
        description="Latest delivery time HH:MM on any day, only if the customer states one "
        "(e.g. 'mornings before 11am' -> 11:00).",
    )
    safe_drop_allowed: Optional[bool] = Field(
        default=None,
        description="Can the driver leave the order on the property (or with reception/"
        "concierge) if nobody is there? Null if unanswered or undecided.",
    )
    safe_drop_instructions: Optional[str] = Field(
        default=None, description="Where the order can be left safely."
    )
    after_5pm_ok: Optional[bool] = Field(
        default=None, description="Available for deliveries after 5 pm? Null if unanswered."
    )
    weekends_ok: Optional[bool] = Field(
        default=None, description="Available on weekends? Null if unanswered."
    )
    other_notes: Optional[str] = Field(
        default=None,
        description="Anything else useful for the driver: gate codes, fragile items, call ahead.",
    )
    needs_clarification: bool = Field(
        description="True if any question was left unanswered, vague or 'will get back to you'."
    )
    clarification_reason: Optional[str] = Field(
        default=None, description="Short note on what needs to be clarified with the customer."
    )


class Order(BaseModel):
    order_id: str
    customer_name: str
    email: str
    address: str
