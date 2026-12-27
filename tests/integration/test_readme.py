"""Run every Python example of the README and of the user documents."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).parents[2]


def examples(name):
    return re.findall(r"```python\n(.*?)```", (ROOT / name).read_text(encoding="utf-8"), re.S)


def ohlcv():
    index = pd.date_range("2024-01-01", periods=60, name="date", tz="UTC")
    close = pd.Series(100.0 + np.arange(60), index)
    return pd.DataFrame(
        {"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 5.0}
    )


@pytest.mark.parametrize(("zero_price", "status"), [(False, "CERTIFIED"), (True, "VOID")])
def test_readme_examples(zero_price, status, tmp_path, monkeypatch):
    data = ohlcv()
    data.index = data.index.tz_localize(None)
    if zero_price:
        data.iloc[30, 2] = 0.0
    data.to_csv(tmp_path / "btc.csv")
    monkeypatch.chdir(tmp_path)

    names: dict = {}
    blocks = examples("README.md")
    for example in blocks:
        exec(example, names)

    assert len(blocks) == 4
    assert names["report"].overall_status == status
    assert bool(names["report"].all_issues) is zero_price
    assert names["report"].advisory_results["C_VOL"] == "PASS"
    assert (tmp_path / "btc.mif.json").exists()


@pytest.mark.parametrize(("name", "count"), [("docs/API.md", 5), ("docs/TROUBLESHOOTING.md", 1)])
def test_document_examples(name, count):
    names: dict = {"data": ohlcv()}
    blocks = examples(name)
    for example in blocks:
        exec(example, names)

    assert len(blocks) == count
    assert names["report"].is_certified
