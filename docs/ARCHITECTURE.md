# DQF Architecture

How mif-dqf 3.0.0 is built. The rules are in
[DQF_SPECIFICATION.md](DQF_SPECIFICATION.md), which prevails in case of conflict.

## Pipeline

```
DataFrame + calendar + timeframe
        │
        ▼
DQFValidator.validate()
        │  canonical_hash(data)                      identity of the data
        │  C2, C3, C5                                CORE
        │  C4, C1 if enabled, custom checks          ADVISORY
        ▼
PRODEnvelope.build()
        │  status: VOID > UNCERTIFIED > FAIL > WARNING > CERTIFIED
        │  MPI, precondition_gate, MIF-UID
        │  SHA-256 signature of the whole manifest
        ▼
DQFReport    manifest + the input data, unchanged
```

Checks run one after the other and never stop at the first failure. An exception
inside a check becomes `ERROR` for that check, not a crash.

## Components

```
dqf/
├── core/
│   ├── config.py         # DQFConfig
│   ├── enums.py          # modes, statuses, gates
│   ├── validator.py      # DQFValidator, DQF_VERSION
│   ├── prod_envelope.py  # status, MIF-UID, signature
│   └── report.py         # DQFReport
├── checks/
│   ├── base.py           # BaseCheck, CheckResult
│   ├── check_1_source.py
│   ├── check_2_integrity.py
│   ├── check_3_calendar.py
│   ├── check_4_ffill.py
│   └── check_5_trace.py
└── utils/
    ├── canonical_hash.py # mif-hash-v2
    ├── sessions.py       # frozen calendar tables, generated
    ├── daily_sessions.py # sessions of a daily series
    ├── calendar.py       # aliases, calendar guess for exploration
    ├── mpi.py            # purity index
    └── cleaning_log.py   # optional log of affected rows
```

## Decisions

| Decision | Reason |
|---|---|
| No dependency on mif-dal or MIF Core | The other layers rely on it, not the reverse |
| Data is never modified | A correction is a choice that belongs to the user |
| The mode has no default | A certification must be asked for |
| Hash of the values, not of a file | A file hash changes with the pandas or pyarrow version |
| Frozen calendar tables | The verdict does not change with an external library |
| Thresholds inside the MIF-UID | Two different settings cannot share an identity |
| Signature without a key | It detects accidents, not forgery |
| Methods return text | Writing to disk is left to the caller |

## Extension

Custom checks use the public `add_custom_check()`, see [API.md](API.md). They are
ADVISORY: they can cause `WARNING` or `FAIL`, never `VOID`.

There is no public way to add a calendar. The tables come from
`scripts/build_calendars.py` and are never edited by hand.

## Not checked

- Whether a price is plausible or true.
- The origin of the data. C1 compares labels given by the caller.
- Extreme returns and volatility, which belong to MIF Core.
- Two sources against each other, see `compare_streams` in mif-dal.
