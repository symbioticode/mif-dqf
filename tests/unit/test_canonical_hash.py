"""Tests for mif-hash-v2 (dqf.canonical_hash)."""

import numpy as np
import pandas as pd
import pytest

from dqf import canonical_hash


def _reference_frame():
    index = pd.date_range("2024-01-01", periods=5, tz="UTC")
    o = [100.0, 101.0, 102.0, 103.0, 104.0]
    return pd.DataFrame(
        {
            "open": o,
            "high": [x + 1 for x in o],
            "low": [x - 1 for x in o],
            "close": o,
            "volume": 10.0,
        },
        index=index,
    )


class TestCanonicalHash:
    def test_reference_value(self):
        assert canonical_hash(_reference_frame()) == (
            "sha256:124ad2ca65b596ccf0bcc0a8044b3afeb7ac72b2004badc21bf04807a807abfc"
        )

    def test_reordered_and_uppercase_columns_same_hash(self):
        df = _reference_frame()
        renamed = df.rename(columns=str.upper)[["VOLUME", "CLOSE", "LOW", "HIGH", "OPEN"]]
        assert canonical_hash(renamed) == canonical_hash(df)

    def test_new_york_timezone_same_instants_same_hash(self):
        df = _reference_frame()
        ny = df.tz_convert("America/New_York")
        assert canonical_hash(ny) == canonical_hash(df)

    def test_microsecond_index_same_hash(self):
        df = _reference_frame()
        ns = df.copy()
        us = df.copy()
        ns.index = ns.index.as_unit("ns")
        us.index = us.index.as_unit("us")
        assert canonical_hash(ns) == canonical_hash(us)

    def test_integer_volume_same_hash(self):
        df = _reference_frame()
        int_volume = df.assign(volume=10)
        assert canonical_hash(int_volume) == canonical_hash(df)

    def test_swapped_high_low_different_hash(self):
        df = _reference_frame()
        swapped = df.rename(columns={"high": "low", "low": "high"})
        assert canonical_hash(swapped) != canonical_hash(df)

    def test_naive_index_different_hash(self):
        df = _reference_frame()
        naive = df.copy()
        naive.index = naive.index.tz_localize(None)
        assert canonical_hash(naive) != canonical_hash(df)

    def test_non_datetime_index_rejected(self):
        df = _reference_frame().reset_index(drop=True)
        with pytest.raises(ValueError):
            canonical_hash(df)

    def test_duplicate_columns_after_lowercase_rejected(self):
        df = _reference_frame()
        df = pd.concat([df, df[["open"]]], axis=1)
        df.columns = ["open", "high", "low", "close", "volume", "OPEN"]
        with pytest.raises(ValueError):
            canonical_hash(df)

    def test_integer_beyond_2_power_53_rejected(self):
        df = _reference_frame()
        df["volume"] = [2**53 + 1] * len(df)
        with pytest.raises(ValueError):
            canonical_hash(df)

    def test_text_column_json_list_is_unambiguous(self):
        df = _reference_frame()
        left = df.assign(note=["a\x1fb", "c", "d", "e", "f"])
        right = df.assign(note=["a", "b\x1fc", "d", "e", "f"])
        assert canonical_hash(left) != canonical_hash(right)

    def test_nan_has_single_representation(self):
        df = _reference_frame()
        df.loc[df.index[0], "close"] = np.nan
        assert canonical_hash(df) == canonical_hash(df.copy())


class TestCanonicalHashTextMissing:
    def test_text_none_encodes_null_not_string_None(self):
        df = _reference_frame()
        missing = df.assign(
            note=pd.Series(["a", None, "b", "c", "d"], index=df.index, dtype=object)
        )
        literal = df.assign(
            note=pd.Series(["a", "None", "b", "c", "d"], index=df.index, dtype=object)
        )
        assert canonical_hash(missing) != canonical_hash(literal)

    def test_text_none_and_nan_both_encode_null(self):
        df = _reference_frame()
        with_none = df.assign(
            note=pd.Series(["a", None, "b", "c", "d"], index=df.index, dtype=object)
        )
        with_nan = df.assign(
            note=pd.Series(["a", np.nan, "b", "c", "d"], index=df.index, dtype=object)
        )
        assert canonical_hash(with_none) == canonical_hash(with_nan)
