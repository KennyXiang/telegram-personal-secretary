"""All user-facing times are in the owner's zone; storage uses ISO strings with offset."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core.i18n import L

_tz = ZoneInfo("UTC")
WEEKDAYS_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS = "一二三四五六日"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def set_tz(name: str) -> None:
    global _tz
    _tz = ZoneInfo(name)


def tz() -> ZoneInfo:
    return _tz


def now() -> datetime:
    return datetime.now(_tz).replace(microsecond=0)


def parse(s: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM', 'YYYY-MM-DD' or ISO; naive values are in the owner's zone."""
    s = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=_tz)
        except ValueError:
            pass
    dt = datetime.fromisoformat(s)
    return dt.astimezone(_tz) if dt.tzinfo else dt.replace(tzinfo=_tz)


def to_db(dt: datetime) -> str:
    """Stored times are UTC ISO strings so they sort/compare correctly as text."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def from_db(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(_tz)


def fmt(dt: datetime | str | None) -> str:
    if dt is None:
        return ""
    if isinstance(dt, str):
        dt = from_db(dt) if "+" in dt or dt.endswith("Z") else parse(dt)
    dt = dt.astimezone(_tz)
    return f"{dt:%Y-%m-%d %H:%M} " + weekday(dt)


def weekday(dt: datetime) -> str:
    return L(WEEKDAYS_EN[dt.weekday()], "周" + WEEKDAYS[dt.weekday()])


def day_name(dt: datetime) -> str:
    """For greetings: "Thu, December 31" / "12月31日，周四"."""
    return L(f"{weekday(dt)}, {MONTHS[dt.month - 1]} {dt.day}", f"{dt.month}月{dt.day}日，{weekday(dt)}")
