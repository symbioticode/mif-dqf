"""Séances quotidiennes attendues par calendrier (places boursières et FOREX_245)."""

import pandas as pd

from dqf.utils.sessions import CALENDAR_END, CALENDAR_START, WEEKDAY_CLOSURES

VENUE_TIMEZONES = {
    "NYSE": "America/New_York",
    "LSE": "Europe/London",
    "EURONEXT": "Europe/Paris",
    "TSE": "Asia/Tokyo",
    "HKEX": "Asia/Hong_Kong",
    "SSE": "Asia/Shanghai",
}
# Fermetures forex admises mais non exigées : les fournisseurs diffèrent.
FOREX_OPTIONAL = ((1, 1), (12, 25))


def session_dates(index: pd.DatetimeIndex, calendar: str) -> pd.DatetimeIndex:
    """Date de séance de chaque barre quotidienne, sans fuseau.

    Une barre datée à minuit UTC porte déjà sa date. Sinon, la date est celle de la place :
    minuit à Paris tombe la veille en UTC.
    """
    utc = index.tz_convert("UTC").tz_localize(None)
    if calendar == "FOREX_245":
        return utc.normalize()
    local = index.tz_convert(VENUE_TIMEZONES[calendar]).tz_localize(None).normalize()
    at_midnight = utc == utc.normalize()
    return pd.DatetimeIndex(utc.where(at_midnight, local))


def daily_scope_error(index: pd.DatetimeIndex, calendar: str) -> str | None:
    """Raison pour laquelle le quotidien n'est pas certifiable, ou None."""
    if calendar == "FOREX_245":
        utc = index.tz_convert("UTC")
        return (
            None if (utc == utc.normalize()).all() else "forex daily bars must start at 00:00 UTC"
        )
    dates = session_dates(index, calendar)
    start, end = CALENDAR_START[calendar], CALENDAR_END[calendar]
    if dates.min() < pd.Timestamp(start) or dates.max() > pd.Timestamp(end):
        return f"dates outside the {calendar} calendar table ({start} to {end})"
    return None


def compare_daily(index: pd.DatetimeIndex, calendar: str) -> dict[str, pd.DatetimeIndex]:
    """Séances manquantes, dates hors calendrier et dates en double."""
    dates = session_dates(index, calendar)
    unique = dates.unique()
    weekdays = pd.date_range(unique.min(), unique.max(), freq="B")
    if calendar == "FOREX_245":
        optional = [(d.month, d.day) in FOREX_OPTIONAL for d in weekdays]
        missing = weekdays[[not o for o in optional]].difference(unique)
        extra = unique[unique.day_of_week == 5]  # le dimanche soir est une séance
    else:
        closed = pd.to_datetime(WEEKDAY_CLOSURES[calendar].split(), format="%Y%m%d")
        expected = weekdays.difference(closed)
        missing, extra = expected.difference(unique), unique.difference(expected)
    return {"missing": missing, "extra": extra, "duplicated": dates[dates.duplicated()]}
