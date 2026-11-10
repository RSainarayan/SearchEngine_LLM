"""Turns a customer's answers into the times we are allowed to deliver.

Pure Python (no APIs), so the rules are easy to test and tweak.
Unknown answers fall back to safe defaults: no weekends, nothing after 5 pm.

Times are minutes. "Absolute" minutes count from Monday 00:00 of the planning week
(day_index * 1440 + minute of day), which is what the route solver uses.
"""

from dataclasses import dataclass, field

from .schemas import WEEKDAYS, CustomerPreferences

DAY_MINUTES = 24 * 60
Interval = tuple[int, int]  # (start, end), inclusive start, exclusive end, minutes


def hhmm_to_min(text: str) -> int:
    h, m = text.strip().split(":")
    return int(h) * 60 + int(m)


def min_to_hhmm(minutes: int) -> str:
    minutes %= DAY_MINUTES
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass
class DeliveryWindows:
    order_id: str
    by_day: dict[int, list[Interval]] = field(default_factory=dict)  # day index -> intervals
    preferred_days: set[int] = field(default_factory=set)

    @property
    def allowed_days(self) -> list[int]:
        return sorted(self.by_day)

    def absolute_intervals(self) -> list[Interval]:
        return [
            (d * DAY_MINUTES + s, d * DAY_MINUTES + e)
            for d in self.allowed_days
            for s, e in self.by_day[d]
        ]

    def describe(self) -> str:
        if not self.by_day:
            return "No possible delivery time"
        parts = []
        for d in self.allowed_days:
            times = ", ".join(f"{min_to_hhmm(s)}-{min_to_hhmm(e)}" for s, e in self.by_day[d])
            parts.append(f"{WEEKDAYS[d][:3]} {times}")
        return "; ".join(parts)


def _subtract(intervals: list[Interval], cut: Interval) -> list[Interval]:
    out = []
    for s, e in intervals:
        if cut[1] <= s or cut[0] >= e:
            out.append((s, e))
            continue
        if s < cut[0]:
            out.append((s, cut[0]))
        if cut[1] < e:
            out.append((cut[1], e))
    return out


def build_windows(order_id: str, prefs: CustomerPreferences, cfg: dict,
                  min_minutes: int = 15) -> DeliveryWindows:
    shift_start = hhmm_to_min(cfg["shift_start"])
    shift_end = hhmm_to_min(cfg["shift_end"])
    working = [WEEKDAYS.index(d) for d in cfg["working_days"]]
    safe_drop = prefs.safe_drop_allowed is True

    # Daily start/end before day-specific exceptions.
    start, end = shift_start, shift_end
    if prefs.after_5pm_ok is not True:
        end = min(end, hhmm_to_min(cfg["standard_end"]))
    if prefs.address_type == "Business":
        start = max(start, hhmm_to_min(cfg["business_start"]))
        end = min(end, hhmm_to_min(cfg["business_end"]))
    # Times the customer stated themselves override the defaults (within the shift).
    if prefs.available_from:
        start = max(shift_start, hhmm_to_min(prefs.available_from))
    if prefs.available_until:
        end = min(shift_end, hhmm_to_min(prefs.available_until))

    windows = DeliveryWindows(
        order_id=order_id,
        preferred_days={WEEKDAYS.index(d) for d in prefs.preferred_days},
    )

    for day in working:
        if day >= 5 and prefs.weekends_ok is not True:
            continue
        intervals = [(start, end)] if start < end else []

        for slot in prefs.unavailable_slots:
            if slot.day != "Any" and WEEKDAYS.index(slot.day) != day:
                continue
            whole_day = not slot.start and not slot.end
            if whole_day:
                intervals = []
                break
            # With safe drop nobody needs to be home, so "I'm out" times don't matter.
            # Businesses keep their slots: those are usually "too busy to receive".
            if safe_drop and prefs.address_type != "Business":
                continue
            cut_start = hhmm_to_min(slot.start) if slot.start else 0
            cut_end = hhmm_to_min(slot.end) if slot.end else DAY_MINUTES
            if slot.end in ("23:59", "24:00"):
                cut_end = DAY_MINUTES
            intervals = _subtract(intervals, (cut_start, cut_end))

        intervals = [(s, e) for s, e in intervals if e - s >= min_minutes]
        if intervals:
            windows.by_day[day] = intervals

    return windows
