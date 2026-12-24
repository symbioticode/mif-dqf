"""The manifest records both the spec version and the installed package version."""

import numpy as np
import pandas as pd

from dqf import DQFConfig, DQFMode, DQFValidator
from dqf.core.validator import DQF_VERSION


def _frame() -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
    c = np.linspace(100, 130, 30)
    return pd.DataFrame(
        {"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1.0}, index=idx
    )


def test_provenance_carries_spec_and_package_versions():
    report = DQFValidator(DQFConfig(mode=DQFMode.DIAGNOSTIC)).validate(
        _frame(), calendar="CRYPTO_247"
    )
    prov = report.manifest["provenance"]
    assert prov["dqf_version"] == DQF_VERSION
    assert isinstance(prov["package_version"], str) and prov["package_version"]
