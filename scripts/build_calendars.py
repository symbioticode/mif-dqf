"""Génère dqf/utils/sessions.py. Exécuté à la main, jamais à l'installation. Exige exchange_calendars==4.13.4."""

import hashlib
import json
import sys

import exchange_calendars as xc
import pandas as pd

END = "2027-12-31"
ENDS = {"SSE": "2026-12-31"}  # la Chine publie ses jours fériés année par année
# EURONEXT commence en 2003 : avant, Paris et Lisbonne n'ont pas les mêmes séances.
SOURCES = {
    "NYSE": ("XNYS", "2000-01-01"),
    "LSE": ("XLON", "2000-01-01"),
    "EURONEXT": ("XPAR", "2003-01-01"),
    "TSE": ("XTKS", "2000-01-01"),
    "HKEX": ("XHKG", "2000-01-01"),
    "SSE": ("XSHG", "2000-01-01"),
}
out = {}
for name, (code, start) in SOURCES.items():
    end = ENDS.get(name, END)
    cal = xc.get_calendar(code, start=start, end=end)
    weekdays = pd.date_range(start, end, freq="B")
    sessions = cal.sessions_in_range(cal.first_session, cal.last_session)
    assert not (sessions.day_of_week >= 5).any(), f"{name}: séance le week-end"
    out[name] = [d.strftime("%Y%m%d") for d in weekdays.difference(sessions)]
digest = hashlib.sha256(json.dumps(out, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
lines = [
    '"""Jours de semaine fermés par place. Fichier généré par scripts/build_calendars.py : ne pas modifier."""',
    "",
    f'CALENDAR_DATA_VERSION = "mif-calendar-v1:{digest[:16]}"',
    "CALENDAR_START = {" + ", ".join(f'"{n}": "{s}"' for n, (_, s) in SOURCES.items()) + "}",
    "CALENDAR_END = {" + ", ".join(f'"{n}": "{ENDS.get(n, END)}"' for n in SOURCES) + "}",
    "",
    "WEEKDAY_CLOSURES: dict[str, str] = {",
]
for name, days in out.items():
    lines.append(f'    "{name}": (')
    lines += ['        "' + " ".join(days[i : i + 9]) + ' "' for i in range(0, len(days), 9)]
    lines.append("    ),")
lines.append("}")
open(sys.argv[1], "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
for n, v in out.items():
    print(n, len(v), "fermetures", v[-4:])
for code in ("XAMS", "XBRU", "XLIS"):
    c = xc.get_calendar(code, start="2003-01-01", end=END)
    p = xc.get_calendar("XPAR", start="2003-01-01", end=END)
    print(
        code,
        "vs XPAR:",
        [str(x)[:10] for x in p.sessions.symmetric_difference(c.sessions)][:12],
        len(p.sessions.symmetric_difference(c.sessions)),
    )
print(digest[:16])
