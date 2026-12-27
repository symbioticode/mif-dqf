"""DQF 3.0.0 corrections (synthetic data only)."""

import numpy as np
import pandas as pd
import pytest

from dqf import DQFConfig, DQFMode, DQFValidator

PRICES = ["open", "high", "low", "close"]


def series(n=400, freq="D"):
    index = pd.date_range("2022-01-01", periods=n, freq=freq, tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.Series(100 * np.exp(rng.normal(0, 0.01, n).cumsum()), index)
    open_ = close.shift().fillna(100.0)
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) * 1.002,
            "low": np.minimum(open_, close) * 0.998,
            "close": close,
            "volume": rng.uniform(1, 9, n),
        }
    )


def check(df, timeframe="1d", c1=False, **kwargs):
    config = DQFConfig(mode=DQFMode.CERTIFICATION, c1_enabled=c1)
    return DQFValidator(config).validate(df, calendar="CRYPTO_247", timeframe=timeframe, **kwargs)


class TestPriceTolerance:
    def test_one_ulp_is_certified(self):
        df = series()
        k = df.index[200]
        df.loc[k, "high"] = np.nextafter(df.loc[k, ["open", "close"]].max(), 0)
        df.loc[k, "low"] = np.nextafter(df.loc[k, ["open", "close"]].min(), np.inf)
        report = check(df)
        assert report.overall_status == "CERTIFIED"
        assert report.purity_index == 100.0

    @pytest.mark.parametrize("scale", [1e-8, 1.0, 1e5])
    def test_relative_1e_6_is_refused_at_any_price_level(self, scale):
        df = series()
        df[PRICES] *= scale
        k = df.index[200]
        df.loc[k, "high"] = df.loc[k, ["open", "close"]].max() * (1 - 1e-6)
        assert check(df).overall_status == "VOID"

    def test_tolerance_is_signed(self):
        report = check(series())
        assert report.manifest["provenance"]["thresholds"]["c2_price_tolerance"] == 1e-9
        report.manifest["provenance"]["thresholds"]["c2_price_tolerance"] = 1.0
        assert not report.verify()


class TestZeroPrice:
    @pytest.mark.parametrize("column", PRICES)
    def test_zero_price_is_refused(self, column):
        df = series()
        df.loc[df.index[200], column] = 0.0
        assert check(df).overall_status == "VOID"

    def test_bar_entirely_at_zero_is_refused(self):
        df = series()
        df.loc[df.index[200], PRICES] = 0.0
        assert check(df).overall_status == "VOID"

    def test_zero_volume_is_accepted(self):
        df = series()
        df.loc[df.index[200], "volume"] = 0.0
        assert check(df).overall_status == "CERTIFIED"


class TestForwardFillUsesVolume:
    def flat(self):
        df = series(freq="h")
        df.loc[df.index[200:206], PRICES] = df.loc[df.index[199], PRICES].to_numpy()
        return df

    def test_quiet_market_that_traded_is_certified(self):
        assert check(self.flat(), "1h").overall_status == "CERTIFIED"

    def test_repeats_without_volume_fail(self):
        df = self.flat()
        df.loc[df.index[200:206], "volume"] = 0.0
        assert check(df, "1h").overall_status == "FAIL"

    def test_daily_frozen_price_fails_even_with_volume(self):
        df = series()
        df.loc[df.index[200:206], PRICES] = df.loc[df.index[199], PRICES].to_numpy()
        assert check(df).overall_status == "FAIL"

    def test_bars_copied_with_their_volume_fail(self):
        df = self.flat()
        df.loc[df.index[200:206]] = df.loc[df.index[199]].to_numpy()
        assert check(df, "1h").overall_status == "FAIL"

    def test_source_without_any_volume_keeps_the_strict_rule(self):
        df = self.flat()
        df["volume"] = 0.0
        assert check(df, "1h").overall_status == "FAIL"


class TestSourceReachesC1:
    def test_clean_series_with_source_is_certified(self):
        report = check(series(), c1=True, source="binance")
        assert report.advisory_results["C1"] == "PASS"
        assert report.overall_status == "CERTIFIED"
        assert report.manifest["provenance"]["source"] == "binance"

    def test_source_and_metadata_that_disagree_fail(self):
        report = check(series(), c1=True, source="binance", source_metadata={"source": "yahoo"})
        assert report.overall_status == "FAIL"

    def test_missing_source_still_warns(self):
        assert check(series(), c1=True).overall_status == "WARNING"

    def test_c1_stays_off_by_default(self):
        report = check(series(), source="binance")
        assert report.advisory_results["C1"] == "SKIP"

    def test_c1_changes_the_uid(self):
        df = series()
        assert check(df, source="a").mif_uid != check(df, c1=True, source="a").mif_uid


class TestAllIssues:
    def test_empty_when_certified(self):
        assert check(series()).all_issues == []

    def test_names_the_failed_check(self):
        df = series()
        df.loc[df.index[5], "low"] = 0.0
        issues = check(df).all_issues
        assert len(issues) == 1 and issues[0].startswith("C2 FAIL: ")

    def test_uncertifiable_series_is_explained(self):
        index = pd.date_range("2024-01-02 15:00", periods=4, freq="h", tz="UTC")
        df = series(4).set_axis(index)
        report = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION)).validate(
            df, calendar="NYSE", timeframe="1h"
        )
        assert report.overall_status == "UNCERTIFIED"
        assert report.all_issues
