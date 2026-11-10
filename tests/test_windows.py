from src.schemas import CustomerPreferences, UnavailableSlot
from src.windows import build_windows

MON, TUE, WED, SAT = 0, 1, 2, 5


def prefs(**kw):
    kw.setdefault("address_type", "Residential")
    kw.setdefault("needs_clarification", False)
    return CustomerPreferences(**kw)


def test_unknown_answers_use_safe_defaults(cfg):
    w = build_windows("1", prefs(address_type="Unknown"), cfg)
    assert w.allowed_days == [0, 1, 2, 3, 4]          # no Saturday
    assert w.by_day[MON] == [(8 * 60, 17 * 60)]      # nothing after 5 pm


def test_after_5pm_and_weekends(cfg):
    w = build_windows("1", prefs(after_5pm_ok=True, weekends_ok=True), cfg)
    assert SAT in w.allowed_days
    assert w.by_day[MON] == [(8 * 60, 19 * 60)]


def test_business_hours(cfg):
    w = build_windows("1", prefs(address_type="Business", after_5pm_ok=True), cfg)
    assert w.by_day[MON] == [(9 * 60, 17 * 60)]


def test_customer_stated_hours_override_defaults(cfg):
    w = build_windows("1", prefs(address_type="Business", available_from="08:30"), cfg)
    assert w.by_day[MON] == [(8 * 60 + 30, 17 * 60)]
    w = build_windows("1", prefs(available_until="11:00"), cfg)
    assert w.by_day[MON] == [(8 * 60, 11 * 60)]


def test_unavailable_slots(cfg):
    p = prefs(unavailable_slots=[
        UnavailableSlot(day="Monday"),                                  # whole day
        UnavailableSlot(day="Wednesday", start="08:00", end="12:00"),   # morning
    ])
    w = build_windows("1", p, cfg)
    assert MON not in w.allowed_days
    assert w.by_day[WED] == [(12 * 60, 17 * 60)]
    assert w.by_day[TUE] == [(8 * 60, 17 * 60)]


def test_any_day_slot_splits_window(cfg):
    p = prefs(unavailable_slots=[UnavailableSlot(day="Any", start="11:30", end="14:00")])
    w = build_windows("1", p, cfg)
    assert w.by_day[TUE] == [(8 * 60, 11 * 60 + 30), (14 * 60, 17 * 60)]


def test_safe_drop_ignores_part_day_slots_but_not_whole_days(cfg):
    p = prefs(safe_drop_allowed=True, unavailable_slots=[
        UnavailableSlot(day="Monday"),
        UnavailableSlot(day="Wednesday", start="08:00", end="12:00"),
    ])
    w = build_windows("1", p, cfg)
    assert MON not in w.allowed_days
    assert w.by_day[WED] == [(8 * 60, 17 * 60)]


def test_evening_exception_until_2359(cfg):
    p = prefs(after_5pm_ok=True,
              unavailable_slots=[UnavailableSlot(day="Tuesday", start="17:00", end="23:59")])
    w = build_windows("1", p, cfg)
    assert w.by_day[MON] == [(8 * 60, 19 * 60)]
    assert w.by_day[TUE] == [(8 * 60, 17 * 60)]


def test_preferred_days(cfg):
    w = build_windows("1", prefs(preferred_days=["Tuesday", "Thursday"]), cfg)
    assert w.preferred_days == {1, 3}
