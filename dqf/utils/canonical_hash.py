"""Canonical data hash (mif-hash-v2)."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd


def canonical_hash(df: pd.DataFrame) -> str:
    """mif-hash-v2 : identité des données, indépendante des versions de pandas et pyarrow."""
    names = [str(c).lower() for c in df.columns]
    if len(set(names)) != len(names):
        raise ValueError("colonnes dupliquées après mise en minuscules")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("DatetimeIndex requis pour canonical_hash")

    ohlcv = [c for c in ("open", "high", "low", "close", "volume") if c in names]
    order = ohlcv + sorted(set(names) - set(ohlcv))
    data = df.set_axis(names, axis=1)
    index = data.index
    tz = "naive" if index.tz is None else "UTC"
    if index.tz is not None:
        index = index.tz_convert("UTC").tz_localize(None)
    header = {"format": "mif-hash-v2", "columns": order, "rows": len(data), "tz": tz}
    digest = hashlib.sha256(json.dumps(header, sort_keys=True).encode())
    digest.update(index.to_numpy().astype("datetime64[ns]").astype("<i8").tobytes())
    for name in order:
        column = data[name]
        if pd.api.types.is_numeric_dtype(column):
            if pd.api.types.is_integer_dtype(column):
                non_null = column.dropna()
                if len(non_null) and (non_null.max() > 2**53 or non_null.min() < -(2**53)):
                    raise ValueError("entier au-delà de 2^53 non représentable en float64")
            values = column.to_numpy(dtype="float64", na_value=np.nan) + 0.0
            values[np.isnan(values)] = np.nan
            digest.update(values.astype("<f8").tobytes())
        else:
            encoded = json.dumps(
                [
                    None if absent else str(value)
                    for value, absent in zip(column, column.isna(), strict=True)
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            digest.update(("txt:" + encoded).encode("utf-8"))
    return "sha256:" + digest.hexdigest()
