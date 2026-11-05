from datetime import UTC, datetime
from types import SimpleNamespace

from nexorq.delivery.schedule import digest_slots, quiet_now


def profile(**changes):
    values = dict(
        timezone="Europe/Kyiv",
        timezone_confirmed=True,
        morning_enabled=True,
        evening_enabled=True,
        morning_time="08:00",
        evening_time="20:00",
        quiet_enabled=True,
        quiet_start="23:00",
        quiet_end="07:00",
    )
    return SimpleNamespace(**(values | changes))


def test_local_slots_and_quiet_hours_across_midnight():
    user = profile()
    assert digest_slots(user, datetime(2026, 11, 4, 6, 15, tzinfo=UTC)) == [
        ("2026-11-04:morning", "morning")
    ]
    assert digest_slots(user, datetime(2026, 11, 4, 9, 0, tzinfo=UTC)) == []
    assert quiet_now(user, datetime(2026, 11, 4, 22, 0, tzinfo=UTC))
    assert not quiet_now(user, datetime(2026, 11, 4, 12, 0, tzinfo=UTC))
    assert (
        digest_slots(profile(timezone_confirmed=False), datetime(2026, 11, 4, 6, 15, tzinfo=UTC))
        == []
    )


def test_repeated_dst_hour_has_same_slot_key_and_missing_hour_does_not_send_early():
    user = profile(
        timezone="Europe/Berlin", morning_time="02:30", evening_enabled=False, quiet_enabled=False
    )
    assert digest_slots(user, datetime(2026, 10, 25, 0, 40, tzinfo=UTC)) == [
        ("2026-10-25:morning", "morning")
    ]
    assert digest_slots(user, datetime(2026, 10, 25, 1, 40, tzinfo=UTC)) == [
        ("2026-10-25:morning", "morning")
    ]
    assert digest_slots(user, datetime(2026, 3, 29, 0, 45, tzinfo=UTC)) == []
    assert digest_slots(user, datetime(2026, 10, 25, 2, 50, tzinfo=UTC)) == []


def test_previous_day_evening_slot_is_caught_up_after_midnight():
    user = profile(timezone="UTC", morning_enabled=False, evening_time="23:30", quiet_enabled=False)
    assert digest_slots(user, datetime(2026, 11, 5, 0, 15, tzinfo=UTC)) == [
        ("2026-11-04:evening", "evening")
    ]
