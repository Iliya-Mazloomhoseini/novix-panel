from datetime import date, datetime, time, timezone
from html import escape
from zoneinfo import ZoneInfo

import jdatetime

from app.config import settings

TZ = ZoneInfo(settings.timezone)

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def esc(value) -> str:
    return "" if value is None else escape(str(value))


def money(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def parse_int(raw: str) -> int:
    """'450,000' or Persian digits -> 450000. Raises ValueError."""
    cleaned = (raw or "").translate(_FA).translate(_AR)
    cleaned = cleaned.replace(" ", "").replace("٬", "").replace(",", "")
    return int(cleaned)


def jdate(value, with_time: bool = True) -> str:
    if value is None:
        return "—"

    try:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)

        local = value.astimezone(TZ)
        jalali = jdatetime.datetime.fromgregorian(datetime=local)
        pattern = "%Y/%m/%d - %H:%M" if with_time else "%Y/%m/%d"
        return jalali.strftime(pattern)
    except Exception:
        return "—"


def parse_date(value: str):
    """'YYYY-MM-DD' (from a date input) -> aware UTC datetime or None."""
    if not value:
        return None

    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None

    return datetime.combine(day, time.min, tzinfo=TZ).astimezone(
        timezone.utc
    )