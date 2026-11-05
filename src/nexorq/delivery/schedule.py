from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


def quiet_now(user, now: datetime) -> bool:
    if not user.quiet_enabled:
        return False
    local = now.astimezone(ZoneInfo(user.timezone)).strftime("%H:%M")
    start, end = user.quiet_start, user.quiet_end
    if start == end:
        return True
    return start <= local < end if start < end else local >= start or local < end


def digest_slots(user, now: datetime) -> list[tuple[str, str]]:
    if not user.timezone_confirmed or quiet_now(user, now):
        return []
    zone = ZoneInfo(user.timezone)
    local = now.astimezone(zone)
    result = []
    for day in (local.date() - timedelta(days=1), local.date()):
        for kind in ("morning", "evening"):
            if not getattr(user, kind + "_enabled"):
                continue
            hour, minutes = map(int, getattr(user, kind + "_time").split(":"))
            # A repeated time uses its first occurrence; a missing spring time
            # shifts forward by the DST gap through the UTC round trip.
            scheduled = datetime(
                day.year, day.month, day.day, hour, minutes, tzinfo=zone, fold=0
            ).astimezone(UTC)
            elapsed = now.astimezone(UTC) - scheduled
            if timedelta(0) <= elapsed < timedelta(hours=2):
                result.append((f"{day.isoformat()}:{kind}", kind))
    return result
