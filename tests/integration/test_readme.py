"""Run every Python example of the README, on accepted then refused data."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

README = Path(__file__).parents[2] / "README.md"
EXAMPLES = re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), re.S)


@pytest.mark.parametrize(("zero_price", "status"), [(False, "CERTIFIED"), (True, "VOID")])
def test_readme_examples(zero_price, status, tmp_path, monkeypatch):
    index = pd.date_range("2024-01-01", periods=60, name="date")
    close = pd.Series(100.0 + np.arange(60), index)
    data = pd.DataFrame(
        {"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 5.0}
    )
    if zero_price:
        data.iloc[30, 2] = 0.0
    data.to_csv(tmp_path / "btc.csv")
    monkeypatch.chdir(tmp_path)

    names: dict = {}
    for example in EXAMPLES:
        exec(example, names)

    assert len(EXAMPLES) == 4
    assert names["report"].overall_status == status
    assert bool(names["report"].all_issues) is zero_price
    assert names["report"].advisory_results["C_VOL"] == "PASS"
    assert (tmp_path / "btc.mif.json").exists()
