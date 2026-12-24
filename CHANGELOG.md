# Changelog

All notable changes to `mif-dqf` are documented in this file.

## [2.0.0] — 2026-12-24

### Breaking changes

- **MIF-UID v2**: the MIF-UID is now the SHA-256 of canonical JSON over
  `{data_hash, dqf_version, calendar, mode, timeframe, thresholds}`. All
  previous MIF-UIDs change. `validate(..., timeframe=...)` is mandatory in
  CERTIFICATION mode; `timeframe` is a closed lowercase list (`1m`, `2m`,
  `5m`, `15m`, `30m`, `90m`, `1h`, `4h`, `1d`, `5d`, `1w`, `1mo`, `3mo`), and
  `1D` is refused.
- **Canonical hash `mif-hash-v2`** (`dqf.canonical_hash`): deterministic across
  pandas/pyarrow versions, independent of column order/case, normalised to UTC
  nanoseconds, rejects non-`DatetimeIndex`, duplicate lowercased columns and
  integers beyond 2^53; text columns are encoded as unambiguous JSON lists and
  missing text values as JSON `null` (distinct from `"None"`).
- **Status model**: `VOID > UNCERTIFIED > FAIL > WARNING > CERTIFIED`.
  - `UNCERTIFIED` (gate 0.0) for valid non-certifiable calendars (`NYSE`,
    `LSE`, `EURONEXT`, `FOREX_245`); only `CRYPTO_247` is certifiable.
  - CORE failures and off-calendar bars/gaps → `VOID`.
  - ADVISORY/check-personal `FAIL` → global `FAIL` (gate 0.2).
  - CORE `WARN` is never ignored (global status at best `WARNING`).
- **C2 OHLCV physics**: zero tolerance in CERTIFICATION (one violation is
  enough for `VOID`); NaN and infinity in any OHLCV column are failures.
- **Unhashable input**: integers beyond 2^53 in `volume` or an extra column use
  the sentinel `sha256:unhashable`, which now forces `VOID` (gate 0.0) and
  prevents two datasets from sharing a MIF-UID.
- **Advisory errors**: any advisory/custom check `ERROR` or exception now gives
  global `FAIL` (gate 0.2), like an advisory `FAIL`.
- **C3 calendar alignment**: strict calendar/timeframe checks, UTC-date daily
  gap detection for `CRYPTO_247`, UTC month (`year * 12 + month`) checks for
  `1mo`/`3mo` and timeframe-step cadence checks for other cadences. Off-calendar
  detection uses UTC weekend **and** venue local weekend for NYSE/LSE/EURONEXT,
  and Saturday UTC for `FOREX_245` (Sunday evening is legitimate). An
  uninferable frequency is informational only; C3 judges cadence.
- **Signature**: `signature.type` is now `sha256_manifest`; value is the SHA-256
  of the canonical complete manifest (excluding `signature`).
  `report.verify() -> bool` detects later modifications. It detects accidents,
  not a forged manifest (use Ed25519 for authenticity).
- **DIAGNOSTIC**: `report.is_certified` is always `False`.
- **C5 index traceability**: missing frequency inference is informational only.

### Added

- `dqf.canonical_hash` public export and `numpy` runtime dependency.
- CI matrix check of the reference `mif-hash-v2` vector (3.10 / pandas 2,
  3.11+ / pandas 3).
- Release gate: wheel installed alone in a fresh `python -m venv`, adversarial
  probes copied to `scripts/adversarial_dqf_check.py` and run outside the repo.
- `CHANGELOG.md`.

### Known issues

The following issues are accepted in 2.0.0 and not fixed in this release:

- **B6**: a caller-provided `raw_data_hash` is recorded as-is (no format
  validation); `"banana"` is accepted, signed and can still be `CERTIFIED`.
  Also, `mif-dal` handoffs provide their own Parquet-derived hash, so their
  MIF-UID remains dependent on pandas/pyarrow versions; do not claim
  reproducible DAL MIF-UIDs.
- **C2**: the manifest still lacks `source_id`, `timestamp` and `ttl`; PROD is
  `PASS` without those fields.
- **C3**: cleaning-log entries are detections, not applied corrections; the
  input DataFrame is left unchanged.
- **C4**: `cleaned_data` is still the input object and can be mutated after
  validation.
- **C6**: `detect_calendar("BTC-USD")` still returns legacy `CRYPTO_24_7`,
  which is refused by CERTIFICATION (`VOID`) unless converted to `CRYPTO_247`.
- **D1 (gates)**: tag publication does not run tests; `pytest.ini` shadows the
  75 % coverage gate from `pyproject.toml`; example 03 status differences are
  documented in its assertions but CI only checks that it runs.
- **D2 (hygiene)**: `py.typed` is declared but absent from the package;
  `LOW_PURITY_WARNING` from spec §5 is not emitted; `c1_enabled=True` can yield
  `WARNING` without a DAL source.

## [1.2.0]

- Optional embedded Parquet cleaning log (`enable_cleaning_log=True`).
- Custom ADVISORY checks via `validator.add_custom_check()`.
