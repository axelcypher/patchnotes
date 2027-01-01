"""Days and vague periods as an editor writes them: 2026-12-24, "Ende Mai 2027", "Frühjahr 2027", "1. Quartal 2027"."""
import re
from calendar import monthrange
from datetime import date

from ...db import FIRST_YEAR, Invalid, clean_text, parse_day

MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
SEASONS = {"Frühjahr": 3, "Frühling": 3, "Sommer": 6, "Herbst": 9, "Winter": 12}
PARTS = ("Anfang", "Mitte", "Ende")
PERIOD = re.compile(rf"(?:({'|'.join(PARTS)}) )?(?:({'|'.join(MONTHS)}|{'|'.join(SEASONS)}|[1-4]\. Quartal) )?(\d{{4}})", re.IGNORECASE)
FORMS = "a day like 2026-01-31 or a period like Mai 2027, Ende Mai 2027, Anfang 2027, Frühjahr 2027, 1. Quartal 2027, 2027"


def _months(year, month, count):
    """First and last day of `count` months from there on."""
    last = month + count - 1
    end_year, end_month = year + (last - 1) // 12, (last - 1) % 12 + 1
    return date(year, month, 1), date(end_year, end_month, monthrange(end_year, end_month)[1])


def parse(value, name="datum"):
    """{"datum", "von", "bis"}: what is shown and the first and last day it can mean."""
    value = clean_text(name, value, 40, True)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        day = parse_day(value, name).isoformat()
        return {"datum": day, "von": day, "bis": day}
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        value = f"{MONTHS[int(value[5:]) - 1]} {value[:4]}"
    found = PERIOD.fullmatch(value)
    if not found or not FIRST_YEAR <= int(found[3]) <= 9000:
        raise Invalid(f"{name} must be {FORMS}")
    part, period, year = (found[1] or "").capitalize(), found[2] or "", int(found[3])
    month = next((n for n, shown in enumerate(MONTHS, 1) if shown.casefold() == period.casefold()), 0)
    season = next((shown for shown in SEASONS if shown.casefold() == period.casefold()), "")
    if month:
        first, last = _months(year, month, 1)
        period = MONTHS[month - 1]
        thirds = {"Anfang": (first, first.replace(day=10)), "Mitte": (first.replace(day=11), first.replace(day=20)), "Ende": (first.replace(day=21), last)}
    elif season or period:
        if part:
            raise Invalid(f"{name} must be {FORMS}")
        first, last = _months(year, SEASONS[season], 3) if season else _months(year, int(period[0]) * 3 - 2, 3)
        period, thirds = season or f"{period[0]}. Quartal", {}
    else:
        first, last = _months(year, 1, 12)
        thirds = {"Anfang": _months(year, 1, 3), "Mitte": _months(year, 5, 4), "Ende": _months(year, 10, 3)}
    if part:
        first, last = thirds[part]
    return {"datum": " ".join(filter(None, (part, period, str(year)))), "von": first.isoformat(), "bis": last.isoformat()}


def week_of(day):
    """The ISO week of a day, Monday to Sunday: 2027-01-01 is in 2026.KW53."""
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year}.KW{week:02}"


def parse_week(value, name="woche"):
    """2026.KW53 (or 2026-W53) as 2026.KW53."""
    found = re.fullmatch(r"(\d{4})[.-](?:KW|W)(\d{2})", value, re.ASCII) if isinstance(value, str) else None
    try:
        if not found or not FIRST_YEAR <= int(found[1]) <= 9000:
            raise ValueError
        date.fromisocalendar(int(found[1]), int(found[2]), 1)
    except ValueError:
        raise Invalid(f"{name} must be a week like 2026.KW53, patches are weekly") from None
    return f"{found[1]}.KW{found[2]}"


def days_of(week):
    """Monday and Sunday of a week."""
    year, number = int(week[:4]), int(week[-2:])
    return date.fromisocalendar(year, number, 1).isoformat(), date.fromisocalendar(year, number, 7).isoformat()


def weeks_of_month(value):
    """First and last week of a month like 2026.12, None for anything else: addresses from the time of the monthly patches."""
    if not re.fullmatch(r"\d{4}[.-](0[1-9]|1[0-2])", value, re.ASCII) or not FIRST_YEAR <= int(value[:4]) <= 9000:
        return None
    first, last = _months(int(value[:4]), int(value[5:]), 1)
    return week_of(first.isoformat()), week_of(last.isoformat())
