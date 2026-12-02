"""Salon time zone handling.

Appointment times are stored in UTC and shown in the salon's own time zone,
so reminders go out at the right moment wherever the bot is hosted.
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, available_timezones

UTC = UTC

# Offered as buttons in Settings. Any other IANA zone can be typed.
COMMON_ZONES = [
    "Asia/Yerevan",
    "Asia/Tbilisi",
    "Europe/Moscow",
    "Asia/Dubai",
    "Europe/Istanbul",
    "Europe/Berlin",
    "Europe/London",
    "Europe/Paris",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "UTC",
]

_zone = None  # ZoneInfo once the owner has picked one; None = follow the server clock
_clock = lambda: datetime.now(UTC)  # replaced in tests  # noqa: E731
_server_zone = None  # None = the machine's own clock; tests set a ZoneInfo to act as another server


def _server_local(dt):
    """Read a value with the server's own clock, used only while no salon zone is set."""
    if _server_zone is None:
        return dt.astimezone()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_server_zone)
    return dt.astimezone(_server_zone)


def set_zone(name):
    """Switch to an IANA zone such as "Asia/Yerevan". None goes back to the server clock.

    Returns False and changes nothing when the name is not a known zone.
    """
    global _zone
    if not name:
        _zone = None
        return True
    try:
        _zone = ZoneInfo(name)
    except (KeyError, ValueError, OSError):  # ZoneInfoNotFoundError is a KeyError
        return False
    return True


def zone_name():
    return _zone.key if _zone else None


def now_utc():
    return _clock()


def to_local(value):
    """Stored value (ISO string or datetime) as an aware datetime in the salon's zone."""
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    if dt.tzinfo is None:  # legacy value with no offset: it was already salon wall-clock time
        return dt.replace(tzinfo=_zone) if _zone else _server_local(dt)
    return dt.astimezone(_zone) if _zone else _server_local(dt)


def now_local():
    return to_local(now_utc())


def today():
    return now_local().date()


def to_utc(dt):
    """A naive datetime is read as salon wall-clock time; an aware one is converted."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_zone) if _zone else _server_local(dt)
    return dt.astimezone(UTC)


def to_storage(dt):
    """UTC ISO text. Every stored value has the same shape, so SQL can compare them as text."""
    return to_utc(dt).replace(microsecond=0).isoformat()


def day_bounds(day):
    """Start and end of a salon calendar day, as UTC datetimes."""
    start = to_utc(datetime.combine(day, time.min))
    end = to_utc(datetime.combine(day + timedelta(days=1), time.min))
    return start, end


def offset_label(at=None):
    """Offset of the salon zone right now, like "UTC+04:00"."""
    offset = to_local(at or now_utc()).utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def find_zones(text, limit=8):
    """Match what the owner typed: an exact zone name, or part of a city name."""
    wanted = text.strip().replace(" ", "_").lower()
    if not wanted:
        return []
    zones = sorted(z for z in available_timezones() if "/" in z or z == "UTC")
    exact = [z for z in zones if z.lower() == wanted]
    if exact:
        return exact
    city = [z for z in zones if z.rsplit("/", 1)[-1].lower() == wanted]
    if city:
        return city[:limit]
    return [z for z in zones if wanted in z.rsplit("/", 1)[-1].lower()][:limit]
