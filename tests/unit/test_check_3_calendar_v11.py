"""
Unit tests for Check 3: Calendar Alignment — DQF v1.1 delta

Tests the v1.1 additions:
  - CERTIFICATION mode: calendar required, ERROR_MISSING_METADATA on missing
  - CERTIFICATION mode: unknown calendar → FAIL
  - CERTIFICATION mode: valid calendar → validated against it
  - DIAGNOSTIC mode: auto-detection permitted, INFERRED_CALENDAR flag
  - DIAGNOSTIC mode: pre-declared calendar accepted
  - Interventions: calendar_removal count for off-calendar bars
  - Weekend bars counted as calendar_removal for weekday-only calendars
  - CRYPTO_247: weekends allowed, zero removals
"""

import pandas as pd
import pytest

from dqf.checks.check_3_calendar import ACCEPTED_CALENDARS, CalendarAlignmentCheck
from dqf.core.enums import STATUS_FAIL, STATUS_PASS, DQFMode

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _make_nyse_df(periods: int = 10, tz: str = "UTC") -> pd.DataFrame:
    """NYSE session-only data (fixed open dates, no weekends/holidays)."""
    sessions = [
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
        "2024-01-08",
        "2024-01-09",
        "2024-01-10",
        "2024-01-11",
        "2024-01-12",
        "2024-01-16",
    ]
    dates = (
        pd.DatetimeIndex(sessions[:periods], tz=tz)
        if periods <= len(sessions)
        else pd.bdate_range("2024-01-02", periods=periods, freq="B", tz=tz)
    )
    return pd.DataFrame(
        {
            "open": [100.0 + i for i in range(len(dates))],
            "high": [105.0 + i for i in range(len(dates))],
            "low": [95.0 + i for i in range(len(dates))],
            "close": [102.0 + i for i in range(len(dates))],
            "volume": [1_000_000] * len(dates),
        },
        index=dates,
    )


def _make_df_with_weekends(periods: int = 14, tz: str = "UTC") -> pd.DataFrame:
    """Calendar data that includes weekend bars."""
    dates = pd.date_range("2024-01-01", periods=periods, freq="D", tz=tz)
    return pd.DataFrame(
        {
            "open": [100.0 + i for i in range(len(dates))],
            "high": [105.0 + i for i in range(len(dates))],
            "low": [95.0 + i for i in range(len(dates))],
            "close": [102.0 + i for i in range(len(dates))],
            "volume": [1_000_000] * len(dates),
        },
        index=dates,
    )


# ---------------------------------------------------------------------------
# CERTIFICATION mode — calendar required
# ---------------------------------------------------------------------------


class TestCertificationMode:
    def test_missing_calendar_returns_fail(self):
        """CERTIFICATION + no calendar → FAIL with ERROR_MISSING_METADATA."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar=None, timeframe="1d")

        assert result.status == STATUS_FAIL
        assert "ERROR_MISSING_METADATA" in result.message

    def test_missing_calendar_message_lists_accepted(self):
        """Error message must list accepted calendar names."""
        check = CalendarAlignmentCheck()
        result = check.run(
            data=_make_nyse_df(), mode=DQFMode.CERTIFICATION, calendar=None, timeframe="1d"
        )

        for cal in ACCEPTED_CALENDARS:
            assert cal in result.message

    def test_unknown_calendar_returns_fail(self):
        """Unrecognised calendar name → FAIL."""
        check = CalendarAlignmentCheck()
        result = check.run(
            data=_make_nyse_df(),
            mode=DQFMode.CERTIFICATION,
            calendar="TOKYO_EXCHANGE",
            timeframe="1d",
        )
        assert result.status == STATUS_FAIL

    def test_valid_calendar_nyse_clean_data_passes(self):
        """NYSE calendar + weekday-only data → PASS."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")

        assert result.status == STATUS_PASS

    def test_valid_calendar_nyse_with_weekends_fails(self):
        """NYSE calendar + off-calendar bars → FAIL (VOID) in v2.0.0."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends()
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")

        assert result.status == STATUS_FAIL

    def test_crypto_247_with_weekends_passes(self):
        """CRYPTO_247 allows weekend bars → PASS."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends()
        result = check.run(
            data=df, mode=DQFMode.CERTIFICATION, calendar="CRYPTO_247", timeframe="1d"
        )

        assert result.status == STATUS_PASS

    def test_calendar_stored_in_details(self):
        """Declared calendar must appear in result details."""
        check = CalendarAlignmentCheck()
        result = check.run(
            data=_make_nyse_df(), mode=DQFMode.CERTIFICATION, calendar="LSE", timeframe="1d"
        )

        assert result.details.get("calendar") == "LSE"
        assert result.details.get("calendar_source") == "DECLARED"

    @pytest.mark.parametrize("cal", sorted(ACCEPTED_CALENDARS))
    def test_all_accepted_calendars_do_not_fail_on_name(self, cal):
        """Every accepted calendar name must not trigger unknown-calendar FAIL."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar=cal, timeframe="1d")

        # Result may be PASS or WARN (weekend data for weekday-only cals)
        # but must NOT fail on calendar name validation
        assert "Unknown calendar" not in result.message


# ---------------------------------------------------------------------------
# DIAGNOSTIC mode — auto-detection permitted
# ---------------------------------------------------------------------------


class TestDiagnosticMode:
    def test_no_calendar_auto_detects(self):
        """DIAGNOSTIC + no calendar → auto-detect, result not FAIL."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.DIAGNOSTIC)

        assert result.status != STATUS_FAIL

    def test_inferred_calendar_flag_set(self):
        """DIAGNOSTIC without calendar must set calendar_source to INFERRED_CALENDAR."""
        check = CalendarAlignmentCheck()
        result = check.run(data=_make_nyse_df(), mode=DQFMode.DIAGNOSTIC)

        assert result.details.get("calendar_source") == "INFERRED_CALENDAR"

    def test_declared_calendar_in_diagnostic_accepted(self):
        """DIAGNOSTIC + valid calendar → treated as declared, not inferred."""
        check = CalendarAlignmentCheck()
        result = check.run(
            data=_make_nyse_df(),
            mode=DQFMode.DIAGNOSTIC,
            calendar="NYSE",
        )
        assert result.details.get("calendar_source") == "DECLARED"

    def test_mode_annotation_in_details(self):
        """DIAGNOSTIC results carry a mode annotation in details."""
        check = CalendarAlignmentCheck()
        result = check.run(data=_make_nyse_df(), mode=DQFMode.DIAGNOSTIC)

        annotation = result.details.get("mode_annotation", "")
        assert "DIAGNOSTIC" in annotation

    def test_diagnostic_mode_no_calendar(self):
        """DIAGNOSTIC mode without calendar kwarg runs auto-detection."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.DIAGNOSTIC)

        assert result.status != STATUS_FAIL


# ---------------------------------------------------------------------------
# Interventions
# ---------------------------------------------------------------------------


class TestCalendarInterventions:
    def test_clean_nyse_data_zero_removals(self):
        """No weekend bars → calendar_removal = 0."""
        check = CalendarAlignmentCheck()
        df = _make_nyse_df()
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")

        assert result.interventions is not None
        assert result.interventions.calendar_removals == 0

    def test_weekend_bars_counted_as_removals(self):
        """Weekend bars in NYSE data → calendar_removal > 0."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends(periods=14)  # 14 days = ~4 weekend bars
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")

        assert result.interventions is not None
        assert result.interventions.calendar_removals > 0

    def test_removal_count_matches_details(self):
        """calendar_removal count matches off_calendar_bars in details."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends(periods=14)
        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")

        assert result.interventions.calendar_removals == result.details["off_calendar_bars"]

    def test_crypto_247_zero_removals_with_weekends(self):
        """Weekends allowed for CRYPTO_247 → zero removal interventions."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends(periods=14)
        result = check.run(
            data=df, mode=DQFMode.CERTIFICATION, calendar="CRYPTO_247", timeframe="1d"
        )

        assert result.interventions is not None
        assert result.interventions.calendar_removals == 0

    def test_diagnostic_mode_also_emits_interventions(self):
        """Interventions are emitted in DIAGNOSTIC mode too."""
        check = CalendarAlignmentCheck()
        df = _make_df_with_weekends(periods=14)
        result = check.run(data=df, mode=DQFMode.DIAGNOSTIC, calendar="NYSE")

        assert result.interventions is not None


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


class TestCalendarErrorPaths:
    def test_missing_datetime_index_raises_error(self):
        """Non-DatetimeIndex → ERROR result."""
        check = CalendarAlignmentCheck()
        df = pd.DataFrame({"close": [1, 2, 3]}, index=[0, 1, 2])

        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")
        assert result.status in (STATUS_FAIL, "ERROR")

    def test_no_timezone_returns_fail(self):
        """Timezone-naive index → FAIL when require_timezone=True (default)."""
        check = CalendarAlignmentCheck()
        dates = pd.bdate_range("2024-01-02", periods=5, freq="B")  # tz-naive
        df = pd.DataFrame({"close": range(5)}, index=dates)

        result = check.run(data=df, mode=DQFMode.CERTIFICATION, calendar="NYSE", timeframe="1d")
        assert result.status == STATUS_FAIL


def _daily_df(dates):
    n = len(dates)
    return pd.DataFrame(
        {
            "open": [100.0 + i for i in range(n)],
            "high": [101.0 + i for i in range(n)],
            "low": [99.0 + i for i in range(n)],
            "close": [100.0 + i for i in range(n)],
            "volume": [1000.0] * n,
        },
        index=dates,
    )


class TestCalendarV2Contract:
    def test_missing_timeframe_certification_fails(self):
        result = CalendarAlignmentCheck().run(
            data=_make_nyse_df(), mode=DQFMode.CERTIFICATION, calendar="CRYPTO_247"
        )
        assert result.status == STATUS_FAIL
        assert "timeframe" in result.message

    def test_uppercase_timeframe_rejected(self):
        result = CalendarAlignmentCheck().run(
            data=_make_nyse_df(),
            mode=DQFMode.CERTIFICATION,
            calendar="CRYPTO_247",
            timeframe="1D",
        )
        assert result.status == STATUS_FAIL
        assert "Invalid timeframe" in result.message

    def test_crypto_daily_gap_fails(self):
        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
        df = _daily_df(dates).drop(dates[4])
        result = CalendarAlignmentCheck().run(
            data=df, mode=DQFMode.CERTIFICATION, calendar="CRYPTO_247", timeframe="1d"
        )
        assert result.status == STATUS_FAIL
        assert result.details["missing_bars"] == 1

    def test_crypto_intraday_gap_fails(self):
        dates = pd.date_range("2024-01-01", periods=10, freq="h", tz="UTC")
        df = _daily_df(dates).drop(dates[4])
        result = CalendarAlignmentCheck().run(
            data=df, mode=DQFMode.CERTIFICATION, calendar="CRYPTO_247", timeframe="1h"
        )
        assert result.status == STATUS_FAIL

    def test_crypto_regular_daily_passes(self):
        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="CRYPTO_247",
            timeframe="1d",
        )
        assert result.status == STATUS_PASS

    def test_european_midnight_local_is_not_false_weekend(self):
        dates = pd.DatetimeIndex(
            [
                "2024-01-02",
                "2024-01-03",
                "2024-01-04",
                "2024-01-05",
                "2024-01-08",
                "2024-01-09",
                "2024-01-10",
                "2024-01-11",
                "2024-01-12",
            ],
            tz="Europe/Paris",
        )
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="EURONEXT",
            timeframe="1d",
        )
        assert result.status == STATUS_PASS
        assert result.details["off_calendar_bars"] == 0

    def test_forex_sunday_evening_is_legitimate(self):
        dates = pd.DatetimeIndex(
            [
                "2024-01-05 21:00:00+00:00",
                "2024-01-07 21:00:00+00:00",
                "2024-01-08 21:00:00+00:00",
            ]
        )
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="FOREX_245",
            timeframe="1d",
        )
        assert result.status == STATUS_PASS

    def test_forex_saturday_utc_is_off_calendar(self):
        dates = pd.DatetimeIndex(["2024-01-05 21:00:00+00:00", "2024-01-06 12:00:00+00:00"])
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="FOREX_245",
            timeframe="1d",
        )
        assert result.status == STATUS_FAIL
        assert result.details["off_calendar_bars"] == 1


class TestReview1MonthlyTimeframes:
    def test_crypto_monthly_regular_passes(self):
        dates = pd.date_range("2024-01-01", periods=12, freq="MS", tz="UTC")
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="CRYPTO_247",
            timeframe="1mo",
        )
        assert result.status == STATUS_PASS

    def test_crypto_quarterly_regular_passes(self):
        dates = pd.date_range("2024-01-01", periods=8, freq="QS", tz="UTC")
        result = CalendarAlignmentCheck().run(
            data=_daily_df(dates),
            mode=DQFMode.CERTIFICATION,
            calendar="CRYPTO_247",
            timeframe="3mo",
        )
        assert result.status == STATUS_PASS

    def test_crypto_monthly_gap_fails(self):
        dates = pd.date_range("2024-01-01", periods=12, freq="MS", tz="UTC")
        df = _daily_df(dates).drop(dates[4])
        result = CalendarAlignmentCheck().run(
            data=df,
            mode=DQFMode.CERTIFICATION,
            calendar="CRYPTO_247",
            timeframe="1mo",
        )
        assert result.status == STATUS_FAIL
