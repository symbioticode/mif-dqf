"""DQF 2.1.0 — exchange and forex daily calendars (synthetic tests)."""

from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from dqf import DQFConfig, DQFMode, DQFValidator
from dqf.checks.check_3_calendar import CalendarAlignmentCheck
from dqf.utils.calendar import CALENDAR_ALIASES, detect_calendar
from dqf.utils.daily_sessions import VENUE_TIMEZONES
from dqf.utils.sessions import (
    CALENDAR_DATA_VERSION,
    CALENDAR_END,
    CALENDAR_START,
    WEEKDAY_CLOSURES,
)

VENUES = ("NYSE", "LSE", "EURONEXT", "TSE", "HKEX", "SSE")


def _frame(dates: pd.DatetimeIndex) -> pd.DataFrame:
    close = [100.0 + i * 0.1 for i in range(len(dates))]
    return pd.DataFrame(
        {
            "open": close,
            "high": [x + 1 for x in close],
            "low": [x - 1 for x in close],
            "close": close,
            "volume": [1000.0] * len(dates),
        },
        index=dates,
    )


def _certified(dates: pd.DatetimeIndex, calendar: str, timeframe: str = "1d"):
    return DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION)).validate(
        _frame(dates), calendar=calendar, timeframe=timeframe
    )


def _sessions(calendar: str, year: int) -> pd.DatetimeIndex:
    weekdays = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="B")
    closed = pd.to_datetime(WEEKDAY_CLOSURES[calendar].split(), format="%Y%m%d")
    return weekdays.difference(closed).tz_localize("UTC")


def _holiday_2024(calendar: str) -> pd.DatetimeIndex:
    closed = pd.to_datetime(WEEKDAY_CLOSURES[calendar].split(), format="%Y%m%d")
    return closed[(closed.year == 2024)][:1].tz_localize("UTC")


class TestCalendarTable:
    def test_table_digest_is_recomputed(self):
        out = {cal: WEEKDAY_CLOSURES[cal].split() for cal in WEEKDAY_CLOSURES}
        digest = hashlib.sha256(
            json.dumps(out, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        assert CALENDAR_DATA_VERSION == f"mif-calendar-v1:{digest[:16]}"
        assert digest[:16] == "78a6eca4e0854837"
        assert CALENDAR_START["EURONEXT"] == "2003-01-01"
        assert CALENDAR_END["SSE"] == "2026-12-31"

    def test_generator_script_present(self):
        from pathlib import Path

        text = Path("scripts/build_calendars.py").read_text()
        assert "exchange_calendars==4.13.4" in text
        assert "CALENDAR_DATA_VERSION" in text


class TestVenueYearSynthetic:
    @pytest.mark.parametrize("venue", VENUES)
    def test_full_year_is_certified(self, venue: str) -> None:
        report = _certified(_sessions(venue, 2024), venue)
        assert report.overall_status == "CERTIFIED"
        assert report.is_certified is True
        assert report.manifest["provenance"]["calendar_data"] == CALENDAR_DATA_VERSION

    @pytest.mark.parametrize("venue", VENUES)
    def test_missing_session_is_void(self, venue: str) -> None:
        dates = _sessions(venue, 2024)
        report = _certified(dates.delete(10), venue)
        assert report.core_results["C3"] == "FAIL"
        assert report.overall_status == "VOID"

    @pytest.mark.parametrize("venue", VENUES)
    def test_holiday_bar_is_void(self, venue: str) -> None:
        dates = _sessions(venue, 2024)
        holiday = _holiday_2024(venue)
        all_dates = dates.union(holiday)
        report = _certified(all_dates, venue)
        assert report.core_results["C3"] == "FAIL"
        assert report.overall_status == "VOID"

    @pytest.mark.parametrize("venue", VENUES)
    def test_outside_table_is_uncertified(self, venue: str) -> None:
        date = "2027-01-04" if venue == "SSE" else "1999-12-29"
        report = _certified(pd.DatetimeIndex([date], tz="UTC"), venue)
        assert report.overall_status == "UNCERTIFIED"
        assert report.precondition_gate == 0.0

    @pytest.mark.parametrize("venue", VENUES)
    def test_intraday_venue_is_uncertified(self, venue: str) -> None:
        report = _certified(_sessions(venue, 2024)[:5], venue, timeframe="1h")
        assert report.overall_status == "UNCERTIFIED"


class TestHardcodedClosures:
    @pytest.mark.parametrize(
        "date",
        [
            "2001-09-11",
            "2001-09-12",
            "2001-09-13",
            "2001-09-14",
            "2012-10-29",
            "2012-10-30",
            "2018-12-05",
            "2025-01-09",
        ],
    )
    def test_nyse_closed(self, date: str) -> None:
        report = _certified(pd.DatetimeIndex([date], tz="UTC"), "NYSE")
        assert report.core_results["C3"] == "FAIL"

    @pytest.mark.parametrize("date", ["2011-04-29", "2022-09-19"])
    def test_lse_closed(self, date: str) -> None:
        report = _certified(pd.DatetimeIndex([date], tz="UTC"), "LSE")
        assert report.core_results["C3"] == "FAIL"

    def test_lse_open_on_2012_05_28(self) -> None:
        report = _certified(pd.DatetimeIndex(["2012-05-28"], tz="UTC"), "LSE")
        assert report.core_results["C3"] == "PASS"
        assert report.overall_status == "CERTIFIED"


class TestLocalAndUtcIndex:
    @pytest.mark.parametrize("venue", VENUES)
    def test_same_verdict_utc_vs_local_midnight(self, venue: str) -> None:
        dates = _sessions(venue, 2024)
        utc = pd.DatetimeIndex([pd.Timestamp(d.date(), tz="UTC") for d in dates])
        local = pd.DatetimeIndex([pd.Timestamp(d.date(), tz=VENUE_TIMEZONES[venue]) for d in dates])
        a = _certified(utc, venue)
        b = _certified(local, venue)
        assert a.overall_status == "CERTIFIED"
        assert b.overall_status == a.overall_status


class TestForex:
    def _weekdays(self, tz="UTC") -> pd.DatetimeIndex:
        return pd.bdate_range("2024-01-01", "2024-01-31", tz=tz)

    def test_weekdays_without_sunday(self) -> None:
        report = _certified(self._weekdays(), "FOREX_245")
        assert report.overall_status == "CERTIFIED"

    def test_weekdays_with_sundays(self) -> None:
        sundays = pd.date_range("2024-01-07", "2024-01-28", freq="W-SUN", tz="UTC")
        dates = self._weekdays().union(sundays).sort_values()
        report = _certified(dates, "FOREX_245")
        assert report.overall_status == "CERTIFIED"
        assert report.manifest["checks"]["core_messages"]["C3"]

    def test_sundays_count_in_c3_details(self) -> None:
        sundays = pd.date_range("2024-01-07", "2024-01-28", freq="W-SUN", tz="UTC")
        dates = self._weekdays().union(sundays).sort_values()
        result = CalendarAlignmentCheck().run(
            data=_frame(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="FOREX_245",
            timeframe="1d",
        )
        assert result.status == "PASS"
        assert result.details["sundays"] == 4

    def test_missing_tuesday_is_void(self) -> None:
        dates = self._weekdays().delete(1)  # Tue 2024-01-02
        report = _certified(dates, "FOREX_245")
        assert report.overall_status == "VOID"

    def test_saturday_is_void(self) -> None:
        saturday = pd.DatetimeIndex(["2024-01-06"], tz="UTC")
        dates = self._weekdays().union(saturday).sort_values()
        report = _certified(dates, "FOREX_245")
        assert report.overall_status == "VOID"

    def test_bars_at_22_utc_are_uncertified(self) -> None:
        dates = pd.DatetimeIndex(
            ["2024-01-02 22:00", "2024-01-03 22:00", "2024-01-04 22:00", "2024-01-05 22:00"],
            tz="UTC",
        )
        report = _certified(dates, "FOREX_245")
        assert report.overall_status == "UNCERTIFIED"


class TestCryptoUnchanged:
    def test_clean_crypto_daily_certified(self) -> None:
        dates = pd.date_range("2024-01-01", periods=366, freq="D", tz="UTC")
        report = _certified(dates, "CRYPTO_247")
        assert report.overall_status == "CERTIFIED"

    def test_crypto_missing_day_void(self) -> None:
        dates = pd.date_range("2024-01-01", periods=366, freq="D", tz="UTC")
        report = _certified(dates.delete(10), "CRYPTO_247")
        assert report.overall_status == "VOID"

    @pytest.mark.parametrize(("frozen", "expected"), [(4, "WARNING"), (5, "FAIL")])
    def test_crypto_frozen_bars_unchanged(self, frozen: int, expected: str) -> None:
        dates = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
        df = _frame(dates)
        df.iloc[5 : 5 + frozen] = df.iloc[5].values
        report = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION)).validate(
            df, calendar="CRYPTO_247", timeframe="1d"
        )
        assert report.overall_status == expected


class TestAliases:
    def test_detect_calendar_aliases_normalized_in_manifest(self) -> None:
        assert detect_calendar("BTC-USD") == "CRYPTO_24_7"
        dates = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
        report = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION)).validate(
            _frame(dates), calendar=detect_calendar("BTC-USD"), timeframe="1d"
        )
        assert report.overall_status == "CERTIFIED"
        assert report.manifest["provenance"]["calendar"] == "CRYPTO_247"
        assert CALENDAR_ALIASES["FOREX_24_5"] == "FOREX_245"
