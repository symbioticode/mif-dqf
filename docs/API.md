# API Reference — mif-dqf v3.0.0

For the rules behind each verdict, see [DQF_SPECIFICATION.md](DQF_SPECIFICATION.md).

## DQFConfig

```python
from dqf import DQFConfig, DQFMode

config = DQFConfig(
    mode=DQFMode.CERTIFICATION,  # required: CERTIFICATION or DIAGNOSTIC
    c4_max_consecutive_ffill=3,  # C4 fails above this number of repeats
    c4_warn_threshold=2,         # C4 warns above this number of repeats
    c1_enabled=False,            # C1 checks the source label when True
)
```

A repeat is a close equal to the previous one. With the defaults, four equal
closes in a row give a warning and five give a failure. On intraday bars with
volume, a repeat counts only if the bar has no volume or copies the whole
previous bar.

`DQFConfig.from_yaml(path)` reads the same four keys, with `mode` as text;
`config.to_yaml(path)` writes them and `config.to_dict()` returns them. A missing
or invalid mode raises an error, and `c4_warn_threshold` must be lower than
`c4_max_consecutive_ffill`.

---

## DQFValidator

### `validate()`

```python
from dqf import DQFValidator

validator = DQFValidator(config)
report = validator.validate(
    data,                       # DataFrame: open, high, low, close, volume
    calendar="CRYPTO_247",      # required in CERTIFICATION
    timeframe="1d",             # required in CERTIFICATION
    source="binance",           # recorded; checked by C1 when enabled
    source_metadata=None,       # dict read by C1
    raw_data_hash=None,         # computed when absent
    enable_cleaning_log=False,  # True records each affected row
)
```

- `data` needs a timezone-aware `DatetimeIndex`.
- Timeframes: `1m`, `2m`, `5m`, `15m`, `30m`, `90m`, `1h`, `4h`, `1d`, `5d`,
  `1w`, `1mo`, `3mo`. `1D` is refused.
- Calendars: `CRYPTO_247`, `NYSE`, `LSE`, `EURONEXT`, `TSE`, `HKEX`, `SSE`,
  `FOREX_245`.
- Raises `TypeError` when `data` is not a DataFrame. Bad data never raises: it
  gives a report. If the data cannot be hashed (an integer above 2^53, for
  example), the status is `VOID`, `all_issues` has a `HASH` line and
  `manifest["provenance"]["source_hash"]` is `sha256:unhashable`.

### `add_custom_check(check_id, check)`

Adds an ADVISORY check. `check_id` must not be `C1` to `C5` or `PROD`.

---

## DQFReport

| Member | Type | Description |
|---|---|---|
| `overall_status` | `str` | `CERTIFIED`, `WARNING`, `FAIL`, `UNCERTIFIED` or `VOID` |
| `is_certified` | `bool` | `True` only for `CERTIFIED` in CERTIFICATION mode |
| `precondition_gate` | `float` | 1.0, at most 0.8, 0.2 or 0.0 |
| `purity_index` | `float` | MPI, 0 to 100 |
| `all_issues` | `list[str]` | One line per check that did not pass |
| `core_results`, `advisory_results` | `dict` | `PASS`, `WARN`, `FAIL`, `SKIP` or `ERROR` per check |
| `core_messages`, `advisory_messages` | `dict` | Text per check |
| `mif_uid` | `str` | Identity of the check |
| `dqf_version`, `mode`, `calendar` | `str` | Settings used |
| `vitality_score`, `vitality_label` | `int`, `str` | D-SIG v0.5 signal |
| `cleaned_data` | `DataFrame` | The input, unchanged |
| `manifest` | `dict` | Full signed manifest |
| `verify()` | `bool` | `False` if the manifest was changed |
| `to_json()`, `to_yaml()` | `str` | The manifest as text; nothing is written to disk |
| `print_summary()` | | Prints the verdict |
| `has_cleaning_log`, `get_cleaning_log_df()` | `bool`, `DataFrame` or `None` | Rows recorded with `enable_cleaning_log=True` |

```python
if not report.is_certified:
    print(report.overall_status, report.all_issues)
print(report.manifest["provenance"]["thresholds"])
```

---

## Custom checks

```python
from dqf.checks.base import BaseCheck


class EnoughBars(BaseCheck):
    def __init__(self, minimum):
        super().__init__(check_id="C_BARS", check_name="Enough bars")
        self.minimum = minimum

    def run(self, data, **kwargs):
        if len(data) < self.minimum:
            return self._create_fail_result(message=f"{len(data)} bars")
        return self._create_pass_result(message="enough bars")


validator.add_custom_check("C_BARS", EnoughBars(30))
```

`run()` returns `_create_pass_result`, `_create_warning_result`,
`_create_fail_result` or `_create_error_result`. An exception inside `run()` is
recorded as `ERROR`, which counts as a failure.

---

## Functions

```python
from dqf import canonical_hash, detect_calendar

print(canonical_hash(data))        # sha256:..., same with any pandas version
print(detect_calendar("BTC-USD"))  # CRYPTO_24_7, an accepted alias of CRYPTO_247
```

`detect_calendar` guesses from the symbol. Use it to explore, never to certify.

Also exported, for extensions and tests: `BaseCheck`, `CheckResult`, `CheckIssue`,
`IntegrityCheck`, `CalendarAlignmentCheck`, `ForwardFillCheck`,
`IndexTraceabilityCheck`, `SourceUniquenessCheck`, `PRODEnvelope`,
`InterventionLog`, `compute_mpi`, `is_weekend` and `__version__`.
