"""
Integration tests for DQFValidator + DQFReport — v1.1

Full end-to-end pipeline:
  DQFConfig → DQFValidator.validate() → DQFReport (MIF-Lite manifest)

Covers:
  - CERTIFICATION mode: clean data → CERTIFIED, MPI=100, gate=1.0
  - CERTIFICATION mode: integrity violations → VOID (CORE FAIL)
  - CERTIFICATION mode: missing calendar → VOID (C3 ERROR_MISSING_METADATA)
  - CERTIFICATION mode: advisory WARN (ffill) → WARNING, gate ≤ 0.8
  - DIAGNOSTIC mode: no calendar → auto-detect, result not VOID
  - Manifest structure: all required top-level keys present
  - DQFReport properties: overall_status, purity_index, gate, mif_uid
  - DQFReport.is_certified, print_summary (smoke), to_json, to_yaml
  - DQFValidator type safety: wrong config type → TypeError
  - PROD always in core_results
  - C1 always SKIP in Phase 1
  - Determinism: same df + same args → same mif_uid
"""

import json

import pandas as pd
import pytest
import yaml

from dqf.core.config import DQFConfig
from dqf.core.enums import (
    STATUS_CERTIFIED,
    STATUS_VOID,
    STATUS_WARNING,
    DQFMode,
)
from dqf.core.report import DQFReport
from dqf.core.validator import DQFValidator

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def cert_config():
    return DQFConfig(mode=DQFMode.CERTIFICATION)


@pytest.fixture
def diag_config():
    return DQFConfig(mode=DQFMode.DIAGNOSTIC)


@pytest.fixture
def clean_nyse_df():
    """Weekday-only, timezone-aware, physics-valid OHLCV data."""
    dates = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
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


@pytest.fixture
def df_with_integrity_violation():
    """Data with High < Low on one bar — C2 CORE FAIL."""
    dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    df = pd.DataFrame(
        {
            "open": [100.0] * 10,
            "high": [90.0] + [105.0] * 9,  # row 0: high < low
            "low": [95.0] * 10,
            "close": [102.0] * 10,
            "volume": [1_000_000] * 10,
        },
        index=dates,
    )
    return df


@pytest.fixture
def df_with_ffill():
    """Data with 4 consecutive identical close values — C4 ADVISORY WARN."""
    dates = pd.date_range("2024-01-01", periods=15, freq="D", tz="UTC")
    close = [
        100.0,
        101.0,
        102.0,
        103.0,
        104.0,
        104.0,
        104.0,
        104.0,  # 4 identical → 3 ffills → WARN
        105.0,
        106.0,
        107.0,
        108.0,
        109.0,
        110.0,
        111.0,
    ]
    return pd.DataFrame(
        {
            "open": [c - 1 for c in close],
            "high": [c + 2 for c in close],
            "low": [c - 2 for c in close],
            "close": close,
            "volume": [1_000_000] * 15,
        },
        index=dates,
    )


# ---------------------------------------------------------------------------
# CERTIFICATION mode
# ---------------------------------------------------------------------------


class TestCertificationMode:
    def test_clean_data_certified(self, cert_config, clean_nyse_df):
        """Clean NYSE data in CERTIFICATION mode → CERTIFIED."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert isinstance(report, DQFReport)
        assert report.overall_status == STATUS_CERTIFIED
        assert report.is_certified is True

    def test_certified_gate_is_1(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.precondition_gate == 1.0

    def test_certified_mpi_is_100_for_clean_data(self, cert_config, clean_nyse_df):
        """No interventions on clean data → MPI = 100."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.purity_index == pytest.approx(100.0)

    def test_integrity_violation_returns_void(self, cert_config, df_with_integrity_violation):
        """C2 FAIL (High < Low) → overall VOID, gate = 0.0."""
        validator = DQFValidator(cert_config)
        report = validator.validate(
            df_with_integrity_violation, calendar="CRYPTO_247", timeframe="1d"
        )

        assert report.overall_status == STATUS_VOID
        assert report.precondition_gate == 0.0
        assert report.is_certified is False

    def test_missing_calendar_returns_void(self, cert_config, clean_nyse_df):
        """C3 CORE FAIL on missing calendar → VOID."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar=None, timeframe="1d")

        assert report.overall_status == STATUS_VOID
        assert report.core_results.get("C3") in ("FAIL", "ERROR")

    def test_missing_calendar_exposes_specific_message(self, cert_config, clean_nyse_df):
        """C3 failure must surface CheckResult.message, not just the bare status."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar=None, timeframe="1d")

        c3_message = report.core_messages.get("C3")
        assert c3_message
        assert c3_message not in ("FAIL", "ERROR")

    def test_advisory_ffill_warn_returns_warning(self, cert_config, df_with_ffill):
        """C4 WARN → manifest STATUS_WARNING, gate ≤ 0.8."""
        validator = DQFValidator(cert_config)
        report = validator.validate(df_with_ffill, calendar="CRYPTO_247", timeframe="1d")

        # CORE checks must all pass for WARNING (not VOID)
        assert report.overall_status in (STATUS_WARNING, STATUS_CERTIFIED)
        if report.overall_status == STATUS_WARNING:
            assert report.precondition_gate <= 0.8

    def test_prod_always_in_core_results(self, cert_config, clean_nyse_df):
        """PROD must appear in manifest checks.core as 'PASS'."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert "PROD" in report.core_results
        assert report.core_results["PROD"] == "PASS"

    def test_c1_always_skip_phase1(self, cert_config, clean_nyse_df):
        """C1 is SKIP in Phase 1 (DAL not connected)."""
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.advisory_results.get("C1") == "SKIP"


# ---------------------------------------------------------------------------
# DIAGNOSTIC mode
# ---------------------------------------------------------------------------


class TestDiagnosticMode:
    def test_no_calendar_does_not_void(self, diag_config, clean_nyse_df):
        """DIAGNOSTIC + no calendar → auto-detect, result is not VOID."""
        validator = DQFValidator(diag_config)
        report = validator.validate(clean_nyse_df)

        assert report.overall_status != STATUS_VOID

    def test_diagnostic_manifest_has_mode_annotation(self, diag_config, clean_nyse_df):
        """Provenance.mode is 'DIAGNOSTIC'."""
        validator = DQFValidator(diag_config)
        report = validator.validate(clean_nyse_df)

        assert report.mode == "DIAGNOSTIC"

    def test_diagnostic_calendar_unknown_when_omitted(self, diag_config, clean_nyse_df):
        """Without explicit calendar in DIAGNOSTIC, calendar may be UNKNOWN or inferred."""
        validator = DQFValidator(diag_config)
        report = validator.validate(clean_nyse_df)

        # Calendar is either auto-detected or UNKNOWN — either is valid
        assert isinstance(report.calendar, str)


# ---------------------------------------------------------------------------
# Manifest structure
# ---------------------------------------------------------------------------


class TestManifestStructure:
    def test_required_top_level_keys(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")
        required = {
            "@context",
            "@type",
            "mif_uid",
            "status",
            "checks",
            "vitality_signal",
            "provenance",
            "signature",
        }
        assert required.issubset(report.manifest.keys())

    def test_mif_uid_starts_with_sha256(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.mif_uid.startswith("sha256:")

    def test_sig_type_sha256_manifest(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.manifest["signature"]["type"] == "sha256_manifest"

    def test_cleaning_log_uri_is_null(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.manifest["provenance"]["cleaning_log_uri"] is None

    def test_vitality_label_in_dsig_vocabulary(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.vitality_label in {"EXCELLENT", "GOOD", "DEGRADED", "CRITICAL"}


# ---------------------------------------------------------------------------
# DQFReport properties and serialisation
# ---------------------------------------------------------------------------


class TestReportProperties:
    def test_to_json_returns_valid_json(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")
        parsed = json.loads(report.to_json())

        assert parsed["@context"] == "https://mif.dev/v1"
        assert "mif_uid" in parsed

    def test_to_yaml_returns_valid_yaml(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")
        parsed = yaml.safe_load(report.to_yaml())

        assert "mif_uid" in parsed
        assert parsed["@type"] == "DataCertification"

    def test_print_summary_does_not_raise(self, cert_config, clean_nyse_df, capsys):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")
        report.print_summary()  # must not raise

        captured = capsys.readouterr()
        assert "DQF" in captured.out
        assert report.overall_status in captured.out

    def test_repr_contains_status(self, cert_config, clean_nyse_df):
        validator = DQFValidator(cert_config)
        report = validator.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d")

        assert report.overall_status in repr(report)


# ---------------------------------------------------------------------------
# DQFValidator type safety and determinism
# ---------------------------------------------------------------------------


class TestValidatorContract:
    def test_wrong_config_type_raises(self):
        with pytest.raises(TypeError, match="DQFConfig"):
            DQFValidator("not_a_config")

    def test_non_dataframe_raises(self, cert_config):
        validator = DQFValidator(cert_config)
        with pytest.raises(TypeError, match="DataFrame"):
            validator.validate("not_a_df", calendar="NYSE")

    def test_determinism_same_inputs_same_uid(self, cert_config, clean_nyse_df):
        """Same df + same args must yield the same mif_uid."""
        v1 = DQFValidator(cert_config)
        v2 = DQFValidator(cert_config)
        uid1 = v1.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d").mif_uid
        uid2 = v2.validate(clean_nyse_df, calendar="CRYPTO_247", timeframe="1d").mif_uid

        assert uid1 == uid2

    def test_different_calendars_different_uid(self, cert_config, clean_nyse_df):
        """Calendar is part of MIF-UID — different calendars → different UIDs."""
        v = DQFValidator(cert_config)
        uid_nyse = v.validate(clean_nyse_df, calendar="NYSE", timeframe="1d").mif_uid
        uid_lse = v.validate(clean_nyse_df, calendar="LSE", timeframe="1d").mif_uid

        assert uid_nyse != uid_lse

    def test_repr_contains_mode(self, cert_config):
        v = DQFValidator(cert_config)
        assert "CERTIFICATION" in repr(v)


class TestA1CertificationTolerance:
    def test_single_integrity_violation_in_certification_is_void(self, cert_config):
        """Une seule barre High < Low suffit à rendre VOID en CERTIFICATION."""
        dates = pd.date_range("2024-01-01", periods=366, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0] * 366,
                "high": [105.0] * 366,
                "low": [95.0] * 366,
                "close": [102.0] * 366,
                "volume": [1000.0] * 366,
            },
            index=dates,
        )
        df.iloc[10, df.columns.get_loc("high")] = 90.0
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == STATUS_VOID
        assert report.precondition_gate == 0.0


class TestA5AdvisoryFail:
    def test_advisory_fail_returns_fail(self, cert_config):
        """Un FAIL advisory/custom donne le statut global FAIL (gate 0.2)."""
        from dqf.checks.base import BaseCheck

        class Veto(BaseCheck):
            def __init__(self):
                super().__init__("X_VETO", "veto")

            def run(self, data, **kwargs):
                return self._create_fail_result(message="refus")

        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0 + i for i in range(10)],
                "high": [105.0 + i for i in range(10)],
                "low": [95.0 + i for i in range(10)],
                "close": [102.0 + i for i in range(10)],
                "volume": [1000.0] * 10,
            },
            index=dates,
        )
        validator = DQFValidator(cert_config)
        validator.add_custom_check("X_VETO", Veto())
        report = validator.validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == "FAIL"
        assert report.precondition_gate == 0.2
        assert report.is_certified is False

    def test_five_frozen_bars_returns_fail(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
        close = [100.0 + i for i in range(20)]
        df = pd.DataFrame(
            {
                "open": close,
                "high": [c + 1 for c in close],
                "low": [c - 1 for c in close],
                "close": close,
                "volume": [1000.0] * 20,
            },
            index=dates,
        )
        df.iloc[5:10] = df.iloc[5].values
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.advisory_results["C4"] == "FAIL"
        assert report.overall_status == "FAIL"
        assert report.precondition_gate == 0.2


class TestC1DiagnosticNeverCertified:
    def test_diagnostic_report_is_never_certified(self, diag_config, clean_nyse_df):
        """DIAGNOSTIC ne peut jamais rendre is_certified=True."""
        report = DQFValidator(diag_config).validate(clean_nyse_df)
        assert report.mode == "DIAGNOSTIC"
        assert report.is_certified is False


class TestB1B3CanonicalHashIdentity:
    def _frame(self, periods=366):
        dates = pd.date_range("2024-01-01", periods=periods, freq="D", tz="UTC")
        return pd.DataFrame(
            {
                "open": [100.0 + i * 0.01 for i in range(periods)],
                "high": [101.0 + i * 0.01 for i in range(periods)],
                "low": [99.0 + i * 0.01 for i in range(periods)],
                "close": [100.0 + i * 0.01 for i in range(periods)],
                "volume": [1000.0] * periods,
            },
            index=dates,
        )

    def test_b1_swapped_columns_change_uid_and_verdict(self, cert_config):
        df = self._frame()
        swapped = df.rename(columns={"high": "low", "low": "high"})
        validator = DQFValidator(cert_config)
        a = validator.validate(df, calendar="CRYPTO_247", timeframe="1d")
        b = validator.validate(swapped, calendar="CRYPTO_247", timeframe="1d")
        assert a.overall_status == "CERTIFIED"
        assert b.overall_status == "VOID"
        assert a.mif_uid != b.mif_uid

    def test_b2_naive_index_changes_uid(self, cert_config):
        df = self._frame()
        naive = df.copy()
        naive.index = naive.index.tz_localize(None)
        validator = DQFValidator(cert_config)
        a = validator.validate(df, calendar="CRYPTO_247", timeframe="1d")
        b = validator.validate(naive, calendar="CRYPTO_247", timeframe="1d")
        assert a.mif_uid != b.mif_uid
        assert b.overall_status == "VOID"

    def test_b3_temporal_resolution_does_not_change_uid(self, cert_config):
        df = self._frame()
        ns = df.copy()
        us = df.copy()
        ns.index = ns.index.as_unit("ns")
        us.index = us.index.as_unit("us")
        validator = DQFValidator(cert_config)
        assert (
            validator.validate(ns, calendar="CRYPTO_247", timeframe="1d").mif_uid
            == validator.validate(us, calendar="CRYPTO_247", timeframe="1d").mif_uid
        )

    def test_unhashable_index_returns_void_instead_of_raising(self, cert_config):
        df = self._frame(10).reset_index(drop=True)
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == "VOID"
        assert report.manifest["provenance"]["source_hash"] == "sha256:unhashable"


class TestB4ManifestSignature:
    def test_verify_detects_manifest_tampering(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0 + i for i in range(10)],
                "high": [105.0 + i for i in range(10)],
                "low": [95.0 + i for i in range(10)],
                "close": [102.0 + i for i in range(10)],
                "volume": [1000.0] * 10,
            },
            index=dates,
        )
        df.iloc[0, df.columns.get_loc("high")] = 90.0
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == "VOID"
        assert report.verify() is True
        report.manifest["status"].update(overall="CERTIFIED", precondition_gate=1.0)
        assert report.verify() is False


class TestB5ThresholdsInUid:
    def test_relaxed_thresholds_change_uid(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
        close = [100.0 + i for i in range(20)]
        df = pd.DataFrame(
            {
                "open": close,
                "high": [c + 1 for c in close],
                "low": [c - 1 for c in close],
                "close": close,
                "volume": [1000.0] * 20,
            },
            index=dates,
        )
        df.iloc[5:9] = df.iloc[5].values  # 4 identical bars -> 3 ffills
        loose = DQFConfig(
            mode=DQFMode.CERTIFICATION,
            c4_warn_threshold=5,
            c4_max_consecutive_ffill=10,
        )
        validator = DQFValidator(cert_config)
        a = validator.validate(df, calendar="CRYPTO_247", timeframe="1d")
        b = DQFValidator(loose).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert a.overall_status == "WARNING"
        assert b.overall_status == "CERTIFIED"
        assert a.mif_uid != b.mif_uid


class TestA3A4CalendarVerdicts:
    def test_a3_crypto_daily_gap_is_void(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=366, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0 + i * 0.01 for i in range(366)],
                "high": [101.0 + i * 0.01 for i in range(366)],
                "low": [99.0 + i * 0.01 for i in range(366)],
                "close": [100.0 + i * 0.01 for i in range(366)],
                "volume": [1000.0] * 366,
            },
            index=dates,
        )
        sparse = df.iloc[::5]
        report = DQFValidator(cert_config).validate(sparse, calendar="CRYPTO_247", timeframe="1d")
        assert report.core_results["C3"] == "FAIL"
        assert report.overall_status == "VOID"
        assert report.precondition_gate == 0.0

    def test_a4_clean_nyse_is_certified(self, cert_config):
        dates = pd.bdate_range("2024-01-02", periods=21, tz="UTC")
        dates = dates[dates != pd.Timestamp("2024-01-15", tz="UTC")][:20]
        df = pd.DataFrame(
            {
                "open": [100.0 + i for i in range(20)],
                "high": [101.0 + i for i in range(20)],
                "low": [99.0 + i for i in range(20)],
                "close": [100.0 + i for i in range(20)],
                "volume": [1000.0] * 20,
            },
            index=dates,
        )
        report = DQFValidator(cert_config).validate(df, calendar="NYSE", timeframe="1d")
        assert report.core_results["C3"] == "PASS"
        assert report.overall_status == "CERTIFIED"
        assert report.precondition_gate == 1.0
        assert report.is_certified is True

    def test_a4_nyse_with_weekend_bars_is_void(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=20, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0 + i for i in range(20)],
                "high": [101.0 + i for i in range(20)],
                "low": [99.0 + i for i in range(20)],
                "close": [100.0 + i for i in range(20)],
                "volume": [1000.0] * 20,
            },
            index=dates,
        )
        report = DQFValidator(cert_config).validate(df, calendar="NYSE", timeframe="1d")
        assert report.core_results["C3"] == "FAIL"
        assert report.overall_status == "VOID"
        assert report.precondition_gate == 0.0

    def test_a3_timeframe_missing_in_certification_is_void(self, cert_config):
        dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
        df = pd.DataFrame(
            {
                "open": [100.0 + i for i in range(10)],
                "high": [101.0 + i for i in range(10)],
                "low": [99.0 + i for i in range(10)],
                "close": [100.0 + i for i in range(10)],
                "volume": [1000.0] * 10,
            },
            index=dates,
        )
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247")
        assert report.core_results["C3"] == "FAIL"
        assert report.overall_status == "VOID"


class TestReview1P0UnhashableAndAdvisoryError:
    def _frame(self, periods=10):
        dates = pd.date_range("2024-01-01", periods=periods, freq="D", tz="UTC")
        return pd.DataFrame(
            {
                "open": [100.0 + i for i in range(periods)],
                "high": [101.0 + i for i in range(periods)],
                "low": [99.0 + i for i in range(periods)],
                "close": [100.0 + i for i in range(periods)],
                "volume": [1000.0] * periods,
            },
            index=dates,
        )

    def test_unhashable_integer_volume_forces_void(self, cert_config):
        df = self._frame()
        df["volume"] = [2**53 + 1] * len(df)
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.manifest["provenance"]["source_hash"] == "sha256:unhashable"
        assert report.overall_status == "VOID"
        assert report.precondition_gate == 0.0
        assert report.is_certified is False

    @pytest.mark.parametrize("column", ["volume", "extra"])
    def test_unhashable_data_gives_its_reason(self, cert_config, column):
        df = self._frame()
        df[column] = [2**53 + 1] * len(df)
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == "VOID"
        assert len(report.all_issues) == 1
        assert report.all_issues[0].startswith("HASH VOID: data cannot be hashed")

    def test_unhashable_integer_extra_column_forces_void(self, cert_config):
        df = self._frame()
        df["extra"] = [2**53 + 1] * len(df)
        report = DQFValidator(cert_config).validate(df, calendar="CRYPTO_247", timeframe="1d")
        assert report.overall_status == "VOID"
        assert report.precondition_gate == 0.0

    def test_advisory_check_exception_returns_fail(self, cert_config):
        from dqf.checks.base import BaseCheck

        class Boom(BaseCheck):
            def __init__(self):
                super().__init__("X_BOOM", "boom")

            def run(self, data, **kwargs):
                raise RuntimeError("boom")

        validator = DQFValidator(cert_config)
        validator.add_custom_check("X_BOOM", Boom())
        report = validator.validate(self._frame(), calendar="CRYPTO_247", timeframe="1d")
        assert report.advisory_results["X_BOOM"] == "ERROR"
        assert report.overall_status == "FAIL"
        assert report.precondition_gate == 0.2

    def test_advisory_check_error_result_returns_fail(self, cert_config):
        from dqf.checks.base import BaseCheck

        class Err(BaseCheck):
            def __init__(self):
                super().__init__("X_ERR", "err")

            def run(self, data, **kwargs):
                return self._create_error_result(message="error")

        validator = DQFValidator(cert_config)
        validator.add_custom_check("X_ERR", Err())
        report = validator.validate(self._frame(), calendar="CRYPTO_247", timeframe="1d")
        assert report.advisory_results["X_ERR"] == "ERROR"
        assert report.overall_status == "FAIL"
        assert report.precondition_gate == 0.2
