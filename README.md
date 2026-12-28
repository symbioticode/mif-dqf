# MIF-DQF — Data Quality Framework

[![Tests](https://github.com/symbioticode/mif-dqf/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/symbioticode/mif-dqf/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/mif-dqf)](https://pypi.org/project/mif-dqf/)
[![Python versions](https://img.shields.io/pypi/pyversions/mif-dqf)](https://pypi.org/project/mif-dqf/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](https://github.com/symbioticode/mif-dqf/blob/main/LICENSE)
[![Changelog](https://img.shields.io/badge/changelog-md-blue)](https://github.com/symbioticode/mif-dqf/blob/main/CHANGELOG.md)

**mif-dqf** is the data quality layer of the [MIF ecosystem](#the-mif-ecosystem).
It checks an OHLCV series, returns a verdict, and signs a manifest that
identifies exactly which data was checked and how.

---

## Why mif-dqf?

A missing day, a duplicated bar or a high below the close changes a result
without raising an error. mif-dqf finds these defects before any computation.

- The verdict is deterministic: same data and same settings give the same
  `MIF-UID`, whatever the pandas or pyarrow version.
- Data is never corrected. `report.cleaned_data` is the input, unchanged.
- A refusal gives its reason in `report.all_issues`.

**What CERTIFIED does not mean:** that the prices are true. A false high that
respects H≥O/C is certified. Compare with a second source, for example with
`compare_streams` in mif-dal, before relying on extremes.

---

## The MIF Ecosystem

```
External data sources
        ↓
[mif-dal]   assembles the stream and delegates to mif-dqf
        ↓
[mif-dqf]   certifies physical validity (OHLCV physics, calendar, gaps)
        ↓
[mif-core]  qualifies metrics and strategies (PyPI: mif-foundation)
```

[mif-dal](https://github.com/symbioticode/mif-dal) calls mif-dqf internally.
Use mif-dqf directly when you already hold the data.

---

## Installation

```bash
pip install mif-dqf
```

The package is `mif-dqf`; the import is `dqf`.

---

## Quick Start

```python
import pandas as pd
from dqf import DQFConfig, DQFMode, DQFValidator

data = pd.read_csv("btc.csv", index_col=0, parse_dates=True)
data.index = data.index.tz_localize("UTC")  # a timezone is required

validator = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION))
report = validator.validate(data, calendar="CRYPTO_247", timeframe="1d")

print(report.overall_status)  # CERTIFIED
print(report.mif_uid)         # sha256:...
print(report.all_issues)      # [] or one line per check that did not pass
```

`data` needs the columns `open`, `high`, `low`, `close`, `volume`.

### Diagnostic mode

For exploration. The calendar is optional and the result is never a
certification (`is_certified` is always `False`).

```python
report = DQFValidator(DQFConfig(mode=DQFMode.DIAGNOSTIC)).validate(data)
print(report.overall_status, report.purity_index)
```

---

## Checks

| ID | Check | Refuses or reports | On failure |
|---|---|---|---|
| C2 | OHLCV integrity | High below low, open or close; low above open or close; price ≤ 0; negative volume; NaN or infinity. Relative tolerance 1e-9 | `VOID` |
| C3 | Calendar | Missing or extra bars for the declared calendar and timeframe | `VOID` |
| C5 | Index | Duplicate, unsorted or timezone-free dates | `VOID` |
| C4 | Forward-fill | Five equal closes in a row; warns at four. Intraday, only bars without volume or copied whole count | `FAIL` |
| C1 | Source label | Inconsistent source label. Off by default: `c1_enabled=True` and `validate(..., source="...")` | `FAIL` |

The manifest also carries `PROD`, the envelope seal.

### Statuses

| Status | Meaning | `precondition_gate` |
|---|---|---|
| `CERTIFIED` | Every check passed | 1.0 |
| `WARNING` | At least one warning | 0.8 at most |
| `FAIL` | C4, C1 or a custom check failed | 0.2 |
| `UNCERTIFIED` | The calendar cannot be certified at this timeframe or date | 0.0 |
| `VOID` | C2, C3 or C5 failed | 0.0 |

`purity_index` (MPI, 0 to 100) measures how many values are affected. It is not
a probability that the data is right.

### Calendars

| Calendar | Certifiable |
|---|---|
| `CRYPTO_247` | All supported timeframes |
| `NYSE`, `LSE`, `EURONEXT`, `TSE`, `HKEX` | Daily, until the end of 2027 |
| `SSE` | Daily, until the end of 2026 |
| `FOREX_245` | Daily, 00:00 UTC bars; Sundays allowed, Saturdays refused |

Exchange sessions come from frozen tables. An exceptional closure decided after
a table was generated gives a false `VOID` until the table is updated.
`FOREX_245` does not know Good Friday, when spot gold and silver are closed.

---

## The Manifest

```python
from pathlib import Path

Path("btc.mif.json").write_text(report.to_json(), encoding="utf-8")
print(report.verify())  # True while the manifest is unchanged
```

`MIF-UID` is the SHA-256 of the data hash, mif-dqf version, calendar, mode,
timeframe and thresholds. It identifies a check; a refused series has one too.
Compare UIDs only within one mif-dqf version.

The signature detects accidental changes. It has no key, so it does not protect
against a forger.

### Cleaning log

`validate(..., enable_cleaning_log=True)` records each affected row.
`report.get_cleaning_log_df()` returns a DataFrame, or `None`, with the columns
`row_index`, `check_id`, `intervention`, `field`, `value_before`, `value_after` and
`gravity`. The manifest carries it as base64 Parquet in `cleaning_log`.

---

## Custom Checks

```python
from dqf.checks.base import BaseCheck


class MinimumVolume(BaseCheck):
    def __init__(self, minimum):
        super().__init__(check_id="C_VOL", check_name="Minimum volume")
        self.minimum = minimum

    def run(self, data, **kwargs):
        low = int((data["volume"] < self.minimum).sum())
        if low:
            return self._create_warning_result(message=f"{low} bars below {self.minimum}")
        return self._create_pass_result(message="volume is sufficient")


validator.add_custom_check("C_VOL", MinimumVolume(1.0))
report = validator.validate(data, calendar="CRYPTO_247", timeframe="1d")
print(report.advisory_results["C_VOL"])
```

A custom check can cause `WARNING` or `FAIL`, never `VOID`. It is listed in the
manifest but does not change the `MIF-UID`.

---

## Development

```bash
git clone https://github.com/symbioticode/mif-dqf.git
cd mif-dqf
pip install -e ".[dev]"
pytest tests/
```

See [CONTRIBUTING.md](https://github.com/symbioticode/mif-dqf/blob/main/CONTRIBUTING.md).

---

## Documentation

| Document | Description |
|---|---|
| [docs/DQF_SPECIFICATION.md](https://github.com/symbioticode/mif-dqf/blob/main/docs/DQF_SPECIFICATION.md) | Formal specification, source of truth |
| [docs/API.md](https://github.com/symbioticode/mif-dqf/blob/main/docs/API.md) | Public API reference |
| [docs/ARCHITECTURE.md](https://github.com/symbioticode/mif-dqf/blob/main/docs/ARCHITECTURE.md) | Design and decisions |
| [docs/TROUBLESHOOTING.md](https://github.com/symbioticode/mif-dqf/blob/main/docs/TROUBLESHOOTING.md) | Common problems |
| [examples/](https://github.com/symbioticode/mif-dqf/tree/main/examples) | Four complete scripts |

---

## License

MIT — see [LICENSE](https://github.com/symbioticode/mif-dqf/blob/main/LICENSE).

Part of the [MIF ecosystem](https://github.com/symbioticode) by symbioticode.
