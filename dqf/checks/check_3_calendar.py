"""
Check 3: Calendar Alignment — DQF 2.0.0

Validates that OHLCV data conforms to the declared trading calendar.

CERTIFICATION mode:
  - calendar MUST be explicitly provided (NYSE, LSE, EURONEXT, CRYPTO_247,
    FOREX_245).
  - timeframe MUST be explicitly provided and is a closed lowercase list.
  - Only CRYPTO_247 is certifiable; other accepted calendars yield
    UNCERTIFIED unless bars are off-calendar (C3 FAIL -> VOID).
  - Gaps are failures for CRYPTO_247.

DIAGNOSTIC mode:
  - Calendar auto-detection is permitted.
  - Non-blocking warnings for calendar anomalies.
"""

from typing import Any

import pandas as pd

from dqf.checks.base import BaseCheck, CheckResult
from dqf.core.enums import (
    SEVERITY_CRITICAL,
    SEVERITY_ERROR,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_PASS,
    STATUS_WARN,
    DQFMode,
)
from dqf.utils.calendar import CALENDAR_ALIASES, detect_calendar, is_weekend
from dqf.utils.daily_sessions import VENUE_TIMEZONES, compare_daily, daily_scope_error
from dqf.utils.mpi import InterventionLog

WEEKDAY_ONLY_CALENDARS = frozenset({*VENUE_TIMEZONES, "FOREX_245"})
ACCEPTED_CALENDARS = WEEKDAY_ONLY_CALENDARS | {"CRYPTO_247"}
TIMEFRAMES = frozenset(
    {"1m", "2m", "5m", "15m", "30m", "90m", "1h", "4h", "1d", "5d", "1w", "1mo", "3mo"}
)
TIMEFRAME_SECONDS = {
    "1m": 60,
    "2m": 120,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "90m": 5400,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
    "5d": 5 * 86400,
    "1w": 7 * 86400,
    "1mo": 30 * 86400,
    "3mo": 90 * 86400,
}


class CalendarAlignmentCheck(BaseCheck):
    """Check 3: Calendar Alignment (CORE)."""

    def __init__(self) -> None:
        super().__init__(check_id="check_3_calendar", check_name="Calendar Alignment")

    def run(
        self,
        data: pd.DataFrame,
        symbol: str | None = None,
        source: str | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> CheckResult:
        try:
            self._validate_dataframe(data)
            self._validate_datetime_index(data)

            mode: DQFMode = kwargs["mode"]
            calendar: str | None = kwargs.get("calendar", None)
            if isinstance(calendar, str):
                calendar = CALENDAR_ALIASES.get(calendar.upper(), calendar)
            require_timezone: bool = kwargs.get("require_timezone", True)
            allow_weekends: bool = kwargs.get("allow_weekends", False)
            timeframe: str | None = kwargs.get("timeframe", None)

            details: dict[str, Any] = {
                "symbol": symbol,
                "source": source,
                "row_count": len(data),
                "mode": mode.value,
            }

            if require_timezone and data.index.tz is None:
                return self._create_result(
                    status=STATUS_FAIL,
                    severity=SEVERITY_ERROR,
                    message="Index is not timezone-aware",
                    details=details,
                )
            if data.index.tz is not None:
                details["timezone"] = str(data.index.tz)

            duplicates = int(data.index.duplicated().sum())
            if duplicates > 0:
                details["duplicate_timestamps"] = duplicates
                return self._create_result(
                    status=STATUS_FAIL,
                    severity=SEVERITY_ERROR,
                    message=f"Found {duplicates} duplicate timestamps",
                    details=details,
                )

            if mode == DQFMode.CERTIFICATION:
                return self._run_certification(data, calendar, timeframe, details, allow_weekends)
            return self._run_diagnostic(data, symbol, calendar, details, allow_weekends)

        except Exception as e:
            return self._create_result(
                status=STATUS_ERROR,
                severity=SEVERITY_CRITICAL,
                message=f"Calendar check failed: {str(e)}",
                details={"error": str(e), "error_type": type(e).__name__},
            )

    def _run_certification(
        self,
        data: pd.DataFrame,
        calendar: str | None,
        timeframe: str | None,
        details: dict,
        allow_weekends: bool,
    ) -> CheckResult:
        if calendar is None:
            return self._create_result(
                status=STATUS_FAIL,
                severity=SEVERITY_CRITICAL,
                message=(
                    "ERROR_MISSING_METADATA: calendar must be explicitly declared "
                    "in CERTIFICATION mode. "
                    f"Accepted: {', '.join(sorted(ACCEPTED_CALENDARS))}"
                ),
                details=details,
            )

        cal_upper = calendar.upper()
        if cal_upper not in ACCEPTED_CALENDARS:
            return self._create_result(
                status=STATUS_FAIL,
                severity=SEVERITY_ERROR,
                message=(
                    f"Unknown calendar '{calendar}'. "
                    f"Accepted: {', '.join(sorted(ACCEPTED_CALENDARS))}"
                ),
                details=details,
            )

        if timeframe is None:
            return self._create_result(
                status=STATUS_FAIL,
                severity=SEVERITY_CRITICAL,
                message=(
                    "ERROR_MISSING_METADATA: timeframe must be explicitly declared "
                    "in CERTIFICATION mode. "
                    f"Accepted: {', '.join(sorted(TIMEFRAMES))}"
                ),
                details=details,
            )
        if timeframe not in TIMEFRAMES:
            return self._create_result(
                status=STATUS_FAIL,
                severity=SEVERITY_ERROR,
                message=(
                    f"Invalid timeframe '{timeframe}'. Accepted lowercase values: "
                    f"{', '.join(sorted(TIMEFRAMES))}"
                ),
                details=details,
            )

        details["calendar"] = cal_upper
        details["calendar_source"] = "DECLARED"
        details["timeframe"] = timeframe
        details["certifiable"] = cal_upper == "CRYPTO_247"
        if cal_upper != "CRYPTO_247" and timeframe == "1d" and len(data) > 0:
            scope_error = daily_scope_error(data.index, cal_upper)
            if scope_error is None:
                details["certifiable"] = True
                return self._check_daily_sessions(data, cal_upper, details)
            details["uncertified_reason"] = scope_error
        return self._validate_against_calendar(
            data, cal_upper, details, allow_weekends, DQFMode.CERTIFICATION, timeframe
        )

    def _check_daily_sessions(
        self, data: pd.DataFrame, calendar: str, details: dict
    ) -> CheckResult:
        found = compare_daily(data.index, calendar)
        issues = []
        for kind, label in (
            ("missing", "missing session(s)"),
            ("extra", "bar(s) outside the calendar"),
            ("duplicated", "duplicate session date(s)"),
        ):
            details[f"{kind}_sessions"] = len(found[kind])
            details[f"{kind}_sample"] = [str(d.date()) for d in found[kind][:10]]
            if len(found[kind]):
                issues.append(f"{len(found[kind])} {label}")
        if calendar == "FOREX_245":
            utc = data.index.tz_convert("UTC")
            details["sundays"] = int((utc.day_of_week == 6).sum())
        details["off_calendar_bars"] = len(found["extra"])
        if issues:
            result = self._create_result(
                status=STATUS_FAIL,
                severity=SEVERITY_ERROR,
                message=f"Calendar alignment issues: {'; '.join(issues)}",
                details=details,
            )
            result.interventions = InterventionLog(calendar_removals=len(found["extra"]))
            return result
        result = self._create_result(
            status=STATUS_PASS,
            severity=SEVERITY_INFO,
            message=f"{len(data)} daily bars match the {calendar} calendar",
            details=details,
        )
        result.interventions = InterventionLog()
        return result

    def _run_diagnostic(
        self,
        data: pd.DataFrame,
        symbol: str | None,
        calendar: str | None,
        details: dict,
        allow_weekends: bool,
    ) -> CheckResult:
        if calendar is not None and calendar.upper() in ACCEPTED_CALENDARS:
            effective_calendar = calendar.upper()
            details["calendar_source"] = "DECLARED"
        else:
            if symbol:
                detected = detect_calendar(symbol, data)
            else:
                has_weekends = any(is_weekend(dt) for dt in data.index)
                detected = "CRYPTO_24_7" if has_weekends else "NYSE"
            effective_calendar = detected.upper() if detected != "UNKNOWN" else "NYSE"
            details["calendar_source"] = "INFERRED_CALENDAR"
            details["detected_calendar"] = effective_calendar

        details["calendar"] = effective_calendar
        details["certifiable"] = False
        result = self._validate_against_calendar(
            data, effective_calendar, details, allow_weekends, DQFMode.DIAGNOSTIC, None
        )
        if result.details is not None:
            result.details["mode_annotation"] = "DIAGNOSTIC — not eligible for MIF certification"
        return result

    @staticmethod
    def _off_calendar_mask(index: pd.DatetimeIndex, calendar: str) -> pd.Series:
        utc = index.tz_convert("UTC")
        if calendar == "FOREX_245":
            return pd.Series(utc.day_of_week == 5, index=index, dtype=bool)
        if calendar in VENUE_TIMEZONES:
            local = index.tz_convert(VENUE_TIMEZONES[calendar])
            utc_weekend = utc.day_of_week.isin([5, 6])
            local_weekend = local.day_of_week.isin([5, 6])
            return pd.Series(utc_weekend & local_weekend, index=index, dtype=bool)
        return pd.Series(False, index=index, dtype=bool)

    def _check_crypto_gaps(self, data: pd.DataFrame, timeframe: str, details: dict) -> list[str]:
        issues: list[str] = []
        idx = data.index.tz_convert("UTC")
        if timeframe == "1d":
            dates = idx.normalize()
            unique_dates = dates.drop_duplicates()
            duplicate_dates = len(dates) - len(unique_dates)
            if duplicate_dates:
                details["duplicate_utc_dates"] = duplicate_dates
                issues.append(f"{duplicate_dates} duplicate UTC date(s)")
            expected = pd.date_range(unique_dates.min(), unique_dates.max(), freq="D", tz="UTC")
            missing = expected.difference(unique_dates)
            details["missing_bars"] = len(missing)
            details["missing_sample"] = [str(d) for d in missing[:10]]
            if len(missing) > 0:
                issues.append(f"{len(missing)} missing daily bar(s)")
            return issues

        if timeframe in ("1mo", "3mo"):
            step = 1 if timeframe == "1mo" else 3
            months = pd.Series(idx.year * 12 + idx.month)
            mismatches = int((months.diff().dropna() != step).sum())
            details["missing_bars"] = mismatches
            if mismatches > 0:
                issues.append(f"{mismatches} gap(s) not equal to timeframe {timeframe}")
            return issues

        seconds = TIMEFRAME_SECONDS.get(timeframe)
        if seconds is not None and len(idx) > 1:
            deltas = idx.to_series().diff().dropna()
            expected_delta = pd.Timedelta(seconds=seconds)
            mismatches = int((deltas != expected_delta).sum())
            details["missing_bars"] = mismatches
            if mismatches > 0:
                issues.append(f"{mismatches} gap(s) not equal to timeframe {timeframe}")
        return issues

    def _validate_against_calendar(
        self,
        data: pd.DataFrame,
        calendar: str,
        details: dict,
        allow_weekends: bool,
        mode: DQFMode,
        timeframe: str | None,
    ) -> CheckResult:
        issues: list[str] = []
        off_calendar_count = 0
        cleaning_entries: list[dict] = []

        if calendar in WEEKDAY_ONLY_CALENDARS and not allow_weekends:
            mask = self._off_calendar_mask(data.index, calendar)
            off_calendar_count = int(mask.sum())
            if off_calendar_count > 0:
                weekend_bars = data.index[mask]
                details["weekend_bars"] = off_calendar_count
                issues.append(f"{off_calendar_count} bar(s) outside {calendar} calendar")
                for dt in weekend_bars:
                    cleaning_entries.append(
                        {
                            "row_index": str(dt),
                            "check_id": "C3",
                            "intervention": "calendar_removal",
                            "field": "all",
                            "value_before": None,
                            "value_after": None,
                            "gravity": 0.2,
                        }
                    )

        details["off_calendar_bars"] = off_calendar_count

        if len(data) > 2:
            freq = pd.infer_freq(data.index)
            details["inferred_frequency"] = str(freq) if freq is not None else None
            details["frequency_inferred"] = freq is not None

        if mode == DQFMode.CERTIFICATION and calendar == "CRYPTO_247" and timeframe:
            issues.extend(self._check_crypto_gaps(data, timeframe, details))

        log = InterventionLog(calendar_removals=off_calendar_count)

        if issues:
            # In CERTIFICATION, off-calendar bars and gaps are CORE failures.
            status = STATUS_FAIL if mode == DQFMode.CERTIFICATION else STATUS_WARN
            severity = SEVERITY_ERROR if status == STATUS_FAIL else SEVERITY_WARNING
            result = self._create_result(
                status=status,
                severity=severity,
                message=f"Calendar alignment issues: {'; '.join(issues)}",
                details=details,
            )
        else:
            result = self._create_result(
                status=STATUS_PASS,
                severity=SEVERITY_INFO,
                message=f"Calendar alignment validated ({calendar})",
                details=details,
            )

        result.interventions = log
        result.cleaning_entries = cleaning_entries
        return result
