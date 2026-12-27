# DQF Specification v1.4
**Status**: Canonical — supersedes DQF_SPECIFICATION.md v1.3 — describes mif-dqf 3.0.0
**Last Updated**: 2026-12-27
**Authors**: dravitch, Claude (Anthropic)

---

## 1. Purpose and Scope

DQF (Data Quality Framework) is the foundational validation layer of the MIF
ecosystem. Its single responsibility: **guarantee that data entering any MIF
computation is physically valid and traceable**.

DQF does not evaluate strategies. It does not judge market probability. It
enforces the laws of OHLCV physics and the integrity of the data stream. Any
layer above DQF (DAL, MIF Layer 1–5) may assume these guarantees hold.

DQF is published as an **independent Python package**. It has no dependency on
MIF or DAL. MIF and DAL depend on DQF.

---

## 2. Operational Modes

DQF operates in two distinct modes. The mode must be explicitly declared at
instantiation. There is no default.

### 2.1 Certification Mode

Used by MIF to certify a metric under controlled conditions.

- All MIF-CORE checks are active and non-bypassable.
- The trading calendar and the cadence (`timeframe`) must be explicitly declared.
  Auto-detection is forbidden.
- **Timeframes** (`timeframe`) are a closed list, lowercase:
  `1m`, `2m`, `5m`, `15m`, `30m`, `90m`, `1h`, `4h`, `1d`, `5d`, `1w`, `1mo`, `3mo`.
  `1d` is the daily cadence. Any other spelling, including `1D`, is refused in
  CERTIFICATION mode. DAL converts its own codes with an explicit table (not
  `.lower()`; in DAL `1M` means one minute).
- Transformation is a **pure, versioned function**. Its output is deterministic
  across machines and environments for a given DQF version.
- The MIF-UID is computed from canonical JSON:
  `SHA-256(JSON({data_hash, dqf_version, calendar, mode, timeframe, thresholds}))`,
  with sorted keys and compact separators. `calendar` is uppercase; `mode` is
  `CERTIFICATION` or `DIAGNOSTIC`; `thresholds` is detailed in Section 6.2.
- Certification is recorded as: `Validated under DQF v3.0.0`.

### 2.2 Diagnostic Mode

Used by practitioners (traders, quants) to assess their own data against the
MIF standard.

- MIF-ADVISORY checks are active with configurable thresholds.
- Calendar auto-detection is permitted.
- `timeframe` is optional; when absent, cadence checks are not performed.
- The MPI score (Section 5) is emitted as an informational signal.
- Results carry the annotation: `DIAGNOSTIC — not eligible for MIF
  certification`. `DQFReport.is_certified` is always `False` in DIAGNOSTIC mode.

---

## 3. Check Classification

### 3.1 MIF-CORE (Non-negotiable)

These checks cannot be disabled in Certification Mode. A CORE `FAIL` or `ERROR`
returns `STATUS: VOID`.

| Check | Name | What it enforces |
|-------|------|-----------------|
| PROD  | Stream Identity | Envelope present, no unhandled exception |
| C2    | OHLCV Physics | L>0, H≥L, H≥O/C, L≤O/C (relative tolerance 1e-9), V≥0, no NaN/inf in OHLCV |
| C3    | Calendar Alignment | Declared calendar and timeframe respected, no gaps |
| C5    | Index Traceability | DatetimeIndex, unique, chronological, timezone-aware |

### 3.2 MIF-ADVISORY (Configurable)

Active by default. Configurable via `DQFConfig`. Deviations from Gold Standard
thresholds are recorded in the manifest and in the MIF-UID. A `WARN` on a CORE
or ADVISORY check is never ignored; it caps the global status at `WARNING`. A
`FAIL` or `ERROR` on an ADVISORY check (including a custom check and an exception
raised by it) gives global `FAIL` (gate 0.2).

| Check | Name | Default threshold | What it measures |
|-------|------|------------------|-----------------|
| C1    | Stream Integrity | off (`c1_enabled`) | Consistency of the source label given to `validate(source=...)`; not a proof of origin |
| C4    | Forward-Fill Limits | max 3 consecutive | Interpolation density: every repeated close counts. Intraday with volume: only when the bar has no volume or copies the whole previous bar |

### 3.3 Status priority

`VOID` > `UNCERTIFIED` > `FAIL` > `WARNING` > `CERTIFIED`.

- `VOID`: CORE `FAIL`/`ERROR` or unhashable input sentinel (gate 0.0).
- `UNCERTIFIED`: valid non-certifiable calendar in CERTIFICATION mode
  (gate 0.0).
- `FAIL`: advisory/check `FAIL` or `ERROR` (gate 0.2).
- `WARNING`: any `WARN` without higher-priority status (gate max 0.8, MPI-capped).
- `CERTIFIED`: no failure/warning, certification eligible (gate 1.0).

---

## 4. The DQF Pipeline

### PROD — Stream Identity & Signature

Every validation emits a signed manifest: `signature = SHA-256` of the
canonical JSON of the complete manifest excluding `signature` itself, with
sorted keys and compact separators. `DQFReport.verify()` returns `False` if the
manifest was modified after signature. Without a key, this detects accidents,
not a forger; authenticity would require Ed25519.

### C1 — Stream Integrity

**ADVISORY**. Off by default, reported as `SKIP`. When enabled (`c1_enabled`), it
warns when `validate(source=...)` has no source label. It fails when the label
differs from `source_metadata["source"]`, or when a `source` column in the data
holds several values. A constant `source` column is not compared with the label. It does not prove the origin. mif-dal does not enable it.

### C2 — OHLCV Physics [CORE]

- High ≥ Low
- Open, High, Low, Close > 0; a price of zero is refused
- High ≥ Open, High ≥ Close
- Low ≤ Open, Low ≤ Close
- Volume ≥ 0; a volume of zero is accepted
- Comparisons between prices use a relative tolerance of 1e-9
- No NaN or infinity in Open, High, Low, Close, Volume

A single violation marks C2 `FAIL` in Certification Mode. No violation-rate
tolerance applies. In DIAGNOSTIC mode the check remains advisory, but a `FAIL`
still follows the global status rules.

### C3 — Calendar Alignment [CORE]

In **Certification Mode**, `calendar` and `timeframe` must be explicitly
declared.

- Missing or unknown calendar → `FAIL` (`ERROR_MISSING_METADATA` for missing).
- Missing or invalid timeframe (including uppercase `1D`) → `FAIL`.
- **Certifiable calendars (2.1.0)**: `CRYPTO_247` at all supported cadences;
  `NYSE`, `LSE`, `EURONEXT`, `TSE`, `HKEX`, `SSE` and `FOREX_245` in daily
  (`1d`) mode within their calendar table ranges. Other cadences for these
  calendars stay `UNCERTIFIED`.
- Calendar tables (`mif-calendar-v1`, digest `78a6eca4e0854837`, generated by
  `scripts/build_calendars.py` with `exchange_calendars==4.13.4`):
  `NYSE` 2000–2027, `LSE` 2000–2027, `EURONEXT` 2003–2027, `TSE` 2000–2027,
  `HKEX` 2000–2027, `SSE` 2000–2026, `FOREX_245` without limit. Dates outside
  the table range → `UNCERTIFIED`, never guessed.
- Session-date rule: a bar at 00:00 UTC uses its UTC date; otherwise its
  session date is the venue local date (midnight in Paris is the previous day
  in UTC). `FOREX_245` uses UTC dates.
- Equities daily (`1d`): exactly one bar per session between first and last
  session; missing session, bar on a closed day, or duplicate session date →
  C3 `FAIL` (`VOID`). Details include counts and at most 10 sample dates.
- Forex daily (`1d`): one bar at 00:00 UTC each weekday; Jan 1 and Dec 25 are
  optional; Sunday is admitted; Saturday is forbidden. Bars at another time →
  `UNCERTIFIED`. A missing Sunday is not detected; the Sunday count is reported
  in C3 details.
- `CRYPTO_247` rules are unchanged: no weekend exclusion; daily UTC dates and
  intraday step checks.
- C3 declares `details["certifiable"]`; the envelope applies it. Missing
  declaration defaults to false.
- `provenance.calendar_data = "mif-calendar-v1:<16 hex>"` (covered by the
  signature; MIF-UID formula unchanged, value changes with `dqf_version`).
- Aliases: `detect_calendar()` legacy names `CRYPTO_24_7` and `FOREX_24_5`
  are accepted as aliases of `CRYPTO_247` and `FOREX_245`; the manifest records
  the official name.
- Gap detection for `CRYPTO_247`:
  - `1d`: exactly one bar per UTC date between the first and last date
    (inclusive); duplicate or missing UTC dates → `FAIL`.
  - `1mo` / `3mo`: one bar every 1 or 3 UTC months (`year * 12 + month`
    difference); otherwise → `FAIL`.
  - other declared cadences: consecutive timestamp spacing must equal the
    declared timeframe step; otherwise → `FAIL`.
- In DIAGNOSTIC mode, calendar auto-detection remains permitted and checks are
  informational; results are never certifiable.

### C4 — Forward-Fill Limits [ADVISORY]

Detects excessive interpolation in the input stream. Configurable via
`c4_max_consecutive_ffill` (default: 3) and `c4_warn_threshold` (default: 2). A
repeat is a close equal to the previous one. On intraday bars with volume, it
counts only if the bar has no volume or copies the whole previous bar. Four
identical closes → `WARN`; five or more → `FAIL`. Thresholds are recorded in the
manifest and enter the MIF-UID.

### C5 — Index Traceability [CORE]

- `DatetimeIndex` required
- No duplicate timestamps
- Strictly chronological (ascending)
- Timezone-aware (tz-naive index rejected in Certification Mode)

An uninferable frequency is **information only** (stored in details); cadence
is judged by C3. A CORE `WARN` is never ignored and caps the global status at
`WARNING` at best.

---

## 5. MIF Purity Index (MPI)

The MPI is a score (0–100) lowered by each defect found. DQF does not modify the data.

```
MPI = 100 × (1 - Σ(interventions_i × gravity_i) / N_total_points)
```

| Defect | Gravity |
|------------------|---------|
| Physical violation (e.g. H < L) | 1.0 |
| Repeated price (forward-fill) | 0.5 |
| Bar outside the calendar | 0.2 |

`N_total_points` = number of bars × 5. Each broken rule counts once, so one bar
can count several times: a high below the low, the open and the close counts for
at least three.

A `LOW_PURITY_WARNING` flag for MPI < 60 in Certification Mode was planned. It is
not emitted in 3.0.0.

---

## 6. MIF-UID, Canonical Hash and Version Policy

### 6.1 Data hash — `mif-hash-v2` (`dqf.canonical_hash`)

`canonical_hash(df)` computes a deterministic `sha256:` digest independent of
pandas/pyarrow versions:

- `DatetimeIndex` required; reject any other index type.
- Column names are lowercased; duplicate names after lowercasing raise
  `ValueError`.
- OHLCV columns (`open`, `high`, `low`, `close`, `volume`) come first in that
  fixed order, followed by the remaining columns sorted.
- Timestamps are converted to UTC int64 nanoseconds; naive indexes encode
  `tz: "naive"`, aware indexes `tz: "UTC"`.
- Numeric values are encoded as little-endian float64; `-0.0` becomes `0.0` and
  NaNs have one representation. Integer values beyond 2^53 are rejected
  (`ValueError`).
- Text columns are encoded as a JSON list (unambiguous) after a `txt:` prefix;
  missing values (None/NaN/NaT) are encoded as JSON `null`, distinct from the
  literal string `"None"`.
- The header is `{"format":"mif-hash-v2","columns":[...],"rows":N,"tz":"..."}`,
  serialized as sorted-key JSON. The reference OHLCV fixture hashes to
  `sha256:124ad2ca65b596ccf0bcc0a8044b3afeb7ac72b2004badc21bf04807a807abfc`.

If the input cannot be hashed (for example a non-`DatetimeIndex` or an integer
beyond 2^53 in `volume` or an extra column), `validate()` does not raise: it
uses the sentinel `raw_data_hash = "sha256:unhashable"` and the sentinel itself
forces a `VOID` report (gate 0.0), even when the checks otherwise pass. The
MIF-UID is then computed normally with that sentinel. A caller-provided `raw_data_hash` is recorded as-is
(format validation is a known issue, B6).

### 6.2 MIF-UID

```
MIF-UID = "sha256:" + SHA-256(canonical_json({
  "data_hash": raw_data_hash,
  "dqf_version": DQF_VERSION,
  "calendar": calendar.upper(),
  "mode": mode.value,
  "timeframe": timeframe,
  "thresholds": {c1_enabled, c2_price_tolerance, c4_max_consecutive_ffill, c4_warn_threshold}
}))
```

`canonical_json` uses sorted keys and compact separators. The MIF-UID changes
whenever data hash, version, calendar spelling case, mode, timeframe or
thresholds change.

### 6.3 Version policy

- **Major** (`x.0.0`): any change to CORE check logic, canonical hash, cleaning
  algorithm, or MIF-UID format invalidates prior MIF-UIDs for strict comparison.
- **Minor** (`x.y.0`): may expand what is certifiable only if no already
  certified data ceases to be certified.
- DQF 2.0.0 was a major release; 2.1.0 is a minor release that expands
  certifiable calendars (daily equities and forex) without changing `CRYPTO_247`
  verdicts.
- DQF 3.0.0 is a major release: C2 gains a price tolerance and refuses zero
  prices, and the MIF-UID thresholds are extended.

---

## 7. MIF Integration — precondition_gate

```
precondition_gate(DQF) = {
    1.0   if overall_status == CERTIFIED
    cap   if overall_status == WARNING (MPI-based, max 0.8)
    0.2   if overall_status == FAIL
    0.0   if overall_status == UNCERTIFIED
    0.0   if overall_status == VOID
}
```

DAL enforces that certified streams must use a certifiable calendar and must
reject `UNCERTIFIED`/`FAIL`/`VOID` in its certification path.

---

## 8. Deprecations

| Removed | Reason | Replacement |
|---------|--------|-------------|
| Check 7 (Logging) | Infrastructure concern, not a data check | PROD envelope |
| Check 6 (Sanity Tests) | Statistical judgment, not physical law | MIF Layer 1 |
| C2 violation-rate tolerance in Certification | Spec says no tolerance | C2 FAIL on any violation |
| Calendar auto-detection in Certification Mode | Non-deterministic | Mandatory declared calendar |
| C3 ignoring gaps | Holes were certified | C3 gap/cadence failure |
| Status `PASS` in examples | DQF statuses are CERTIFIED/WARNING/FAIL/VOID/UNCERTIFIED | Use documented statuses |

---

## 9. Open Questions (Layer 1 Scope)

- Statistical sanity tests (extreme returns, volatility spikes, zero-volume
  days) — moved to MIF Layer 1.
- Multi-source fusion validation — DAL responsibility before DQF handoff.
- Cross-asset consistency checks — outside DQF.

---

*This specification is the single source of truth for DQF design decisions.
Calendar source: `exchange_calendars==4.13.4` via `scripts/build_calendars.py`
(the table is generated, never edited by hand; no market data is committed).
Known issues accepted since 2.1.0: B6 (raw hash format), C2 (missing PROD fields
source_id/timestamp/ttl), C3/C4 (cleaning log vs in-place cleaned data
semantics). An exceptional exchange closure after table generation produces a
false `VOID` until the table is updated. Tables expire at end-2026 for `SSE`
and end-2027 for other venues. A missing forex Sunday is not detected. Two
unhashable datasets still share a MIF-UID sentinel, but both are `VOID`.*
