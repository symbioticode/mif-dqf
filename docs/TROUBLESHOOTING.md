# Troubleshooting — mif-dqf

Start with the reason given by the report:

```python
from dqf import DQFConfig, DQFMode, DQFValidator

validator = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION))
report = validator.validate(data, calendar="CRYPTO_247", timeframe="1d")
print(report.overall_status, report.all_issues)
```

## VOID

| Check | Usual cause | What to do |
|---|---|---|
| C2 | High below low, open or close outside the range, price ≤ 0, NaN | Inspect the bars; try another source |
| C3 | No calendar or timeframe given, or `1D` instead of `1d` | Declare both, in lowercase for the timeframe |
| C3 | Missing or extra bars | Certify the healthy periods separately, for example month by month |
| C5 | Dates duplicated, unsorted or without timezone | `data.index = data.index.tz_localize("UTC")`, then `data.sort_index()` |

If `all_issues` is empty, the data could not be hashed: look for an integer above
2^53, often in `volume`, and convert the column to float.

An exceptional exchange closure decided after the calendar tables were generated
gives a false `VOID`. Report it in an issue.

## UNCERTIFIED

The data may be good, but mif-dqf cannot judge it: intraday bars of an exchange
or forex, dates outside the calendar table, or forex daily bars not at 00:00 UTC.

## FAIL or WARNING on C4

Four equal closes in a row warn, five fail. On intraday bars that have volume,
only bars without volume or copied whole count. If the price really stood still,
raise the thresholds in `DQFConfig`: the `MIF-UID` records the choice.

## Gold and silver on forex

`FOREX_245` expects a bar on Good Friday, when spot gold and silver are closed. A
year that contains it is `VOID`.

## The MIF-UID changed

It depends on the data, the mif-dqf version, the calendar, the mode, the timeframe
and the thresholds. Compare UIDs only within one version.

## `ModuleNotFoundError: No module named 'mif_dqf'`

The package is `mif-dqf`; the import is `dqf`.

## `TypeError` on `DQFConfig`

The mode is required and is not a text: `DQFConfig(mode=DQFMode.CERTIFICATION)`.

## A certified price looks wrong

`CERTIFIED` means the bars have a valid shape. Compare with a second source.
