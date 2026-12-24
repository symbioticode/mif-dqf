#!/usr/bin/env python3
"""Sondes de reproduction — audit mif-dqf du 2026-12-22.

Usage : python audit_probes_mif_dqf.py   (dans un venv où mif-dqf est installé)

Chaque sonde répond DÉFAUT, CONFORME ou ERREUR SONDE. Une sonde qui n'a pas pu
s'exécuter n'est jamais comptée comme réussie.
A = verdict faux ; B = identité et preuve ; C = contrat, spec, documentation ;
K = comportements conformes attendus. Code retour : 1 s'il reste un défaut.

Porte de release : `--connus B6,C2` tolère ces défauts listés, et eux seuls.

Ne pas lancer depuis la racine du dépôt si l'on vise le paquet installé
(le dossier local `dqf/` masquerait celui-ci). Le chemin importé est affiché.
"""

from __future__ import annotations

import hashlib
import inspect
import logging
import sys
import warnings
from importlib.metadata import metadata, version
from pathlib import Path

import numpy as np
import pandas as pd

logging.disable(logging.CRITICAL)
warnings.filterwarnings("ignore")

import dqf  # noqa: E402
from dqf import (  # noqa: E402
    BaseCheck,
    DQFConfig,
    DQFMode,
    DQFValidator,
    detect_calendar,
)

PROBES = []


def probe(pid, title):
    def register(fn):
        PROBES.append((pid, title, fn))
        return fn

    return register


def frame(rows=366, start="2024-01-01"):
    """Série saine : OHLC cohérent, aucune valeur répétée, index UTC journalier."""
    index = pd.date_range(start, periods=rows, tz="UTC")
    close = 100 + np.random.default_rng(0).normal(0, 1, rows).cumsum() * 0.01
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1000.0,
        },
        index=index,
    )


def broken_bars(df, first, count):
    """Rend `count` barres physiquement impossibles (High < Low)."""
    df = df.copy()
    rows = slice(first, first + count)
    df.iloc[rows, df.columns.get_loc("high")] = df["low"].iloc[rows].values - 5
    return df


def frozen_bars(count):
    df = frame()
    df.iloc[100 : 100 + count] = df.iloc[100].values
    return df


def validate(df, calendar="CRYPTO_247", mode=DQFMode.CERTIFICATION,
             config=None, validator=None, **kwargs):  # fmt: skip
    validator = validator or DQFValidator(config or DQFConfig(mode=mode))
    # Compatible 2.0.0 : déclarer la cadence dès que l'API le permet.
    if "timeframe" in inspect.signature(validator.validate).parameters:
        kwargs.setdefault("timeframe", "1d")
    return validator.validate(df, calendar=calendar, **kwargs)


# ── A : verdicts faux ───────────────────────────────────────────────────────


@probe("A1", "Barres impossibles certifiées (tolérance cachée de 1 %)")
def a1():
    one = validate(broken_bars(frame(), 10, 1))
    many = validate(broken_bars(frame(3650, "2015-01-01"), 100, 12))
    return one.is_certified or many.is_certified, (
        f"1 barre H<L sur 366 → {one.overall_status} ; "
        f"12 sur 3650 → {many.overall_status} (gate {many.precondition_gate})"
    )


@probe("A2", "NaN et inf certifiés")
def a2():
    nan = frame()
    nan[list(nan.columns)] = np.nan
    inf = frame()
    inf.iloc[10:13, inf.columns.get_loc("high")] = np.inf
    first, second = validate(nan), validate(inf)
    return first.is_certified or second.is_certified, (
        f"100 % NaN → {first.overall_status} MPI={first.purity_index} ; "
        f"high=inf → {second.overall_status}"
    )


@probe("A3", "Trous dans la série certifiés")
def a3():
    df = frame()
    hole = validate(df.drop(df.index[30:330]))
    sparse = validate(df.iloc[::5])
    return hole.is_certified or sparse.is_certified, (
        f"66/366 lignes → {hole.overall_status} (C3={hole.core_results['C3']}) ; "
        f"1 jour sur 5 → {sparse.overall_status} MPI={sparse.purity_index}"
    )


@probe("A4", "Barres hors calendrier certifiées (WARN d'un check CORE ignoré)")
def a4():
    r = validate(frame(), calendar="NYSE")
    return r.is_certified, (
        f"366 jours 7j/7 déclarés NYSE → {r.overall_status} "
        f"(C3={r.core_results['C3']}, gate {r.precondition_gate})"
    )


@probe("A5", "FAIL advisory ignoré : données pires, verdict meilleur")
def a5():
    class Veto(BaseCheck):
        def __init__(self):
            super().__init__("X_VETO", "veto")

        def run(self, data, **kwargs):
            return self._create_fail_result(message="refus")

    four, five = validate(frozen_bars(4)), validate(frozen_bars(5))
    validator = DQFValidator(DQFConfig(mode=DQFMode.CERTIFICATION))
    validator.add_custom_check("X_VETO", Veto())
    veto = validate(frame(), validator=validator)
    return five.is_certified or veto.is_certified, (
        f"4 barres gelées → {four.overall_status} ; 5 → {five.overall_status} "
        f"(C4={five.advisory_results['C4']}) ; check perso FAIL → "
        f"{veto.overall_status}"
    )


# ── B : identité et preuve ──────────────────────────────────────────────────


@probe("B1", "MIF-UID aveugle aux noms de colonnes")
def b1():
    original = frame()
    swapped = original.rename(columns={"high": "low", "low": "high"})
    a, b = validate(original), validate(swapped)
    return a.mif_uid == b.mif_uid, (
        f"high/low intervertis : {a.overall_status} vs {b.overall_status}, "
        f"même UID={a.mif_uid == b.mif_uid}"
    )


@probe("B2", "Même MIF-UID pour un verdict CERTIFIED et un verdict VOID")
def b2():
    aware = frame()
    naive = aware.copy()
    naive.index = naive.index.tz_localize(None)
    a, b = validate(aware), validate(naive)
    same = a.mif_uid == b.mif_uid
    return same and a.overall_status != b.overall_status, (
        f"UTC → {a.overall_status} ; sans fuseau → {b.overall_status} ; "
        f"même UID={same}"
    )


@probe("B3", "MIF-UID dépend de la résolution temporelle (version de pandas)")
def b3():
    ns, us = frame(), frame()
    ns.index = ns.index.as_unit("ns")
    us.index = us.index.as_unit("us")
    a, b = validate(ns), validate(us)
    default = pd.date_range("2024-01-01", periods=1, tz="UTC").unit
    return a.mif_uid != b.mif_uid, (
        f"mêmes instants en ns et µs : UID identiques={a.mif_uid == b.mif_uid} "
        f"(défaut de ce pandas : {default})"
    )


@probe("B4", "Manifeste réécrit sans que rien ne le détecte")
def b4():
    r = validate(broken_bars(frame(), 10, 20))
    before = r.overall_status
    verify = getattr(r, "verify", None)
    intact = bool(verify()) if verify else False
    r.manifest["status"].update(overall="CERTIFIED", precondition_gate=1.0)
    if verify:
        still_ok = bool(verify())
    else:
        signed = hashlib.sha256(r.mif_uid.encode()).hexdigest()
        still_ok = signed == r.manifest["signature"]["value"]
    return verify is None or not intact or still_ok, (
        f"{before} réécrit en CERTIFIED : verify() présente={verify is not None}, "
        f"intact avant={intact}, encore accepté après={still_ok}"
    )


@probe("B5", "Seuils relâchés : autre verdict, même MIF-UID")
def b5():
    df = frozen_bars(4)
    loose = DQFConfig(
        mode=DQFMode.CERTIFICATION, c4_warn_threshold=5, c4_max_consecutive_ffill=10
    )
    a, b = validate(df), validate(df, config=loose)
    same = a.mif_uid == b.mif_uid
    return same and a.overall_status != b.overall_status, (
        f"défaut → {a.overall_status} ; relâché → {b.overall_status} ; "
        f"même UID={same}"
    )


@probe("B6", "raw_data_hash arbitraire accepté et signé")
def b6():
    r = validate(frame(), raw_data_hash="banana")
    stored = r.manifest["provenance"]["source_hash"]
    return r.is_certified, f"source_hash={stored!r} → {r.overall_status}"


# ── C : contrat, spec, documentation ────────────────────────────────────────


@probe("C1", "DIAGNOSTIC rend is_certified=True (spec §2.2)")
def c1():
    r = validate(frame(), calendar=None, mode=DQFMode.DIAGNOSTIC)
    return r.is_certified, f"mode={r.mode} is_certified={r.is_certified}"


@probe("C2", "Enveloppe PROD sans source_id, timestamp ni ttl (spec §4)")
def c2():
    manifest = validate(frame()).manifest
    present = set(manifest) | set(manifest["provenance"]) | set(manifest["signature"])
    missing = [f for f in ("source_id", "timestamp", "ttl") if f not in present]
    return bool(missing), f"absents : {missing}"


@probe("C3", "Journal de nettoyage : corrections déclarées, données inchangées")
def c3():
    df = broken_bars(frame(), 10, 1)
    r = validate(df, enable_cleaning_log=True)
    log = r.get_cleaning_log_df()
    declared = 0 if log is None else int((log.intervention == "physical_correction").sum())
    unchanged = r.cleaned_data.equals(df)
    return declared > 0 and unchanged, (
        f"{declared} « physical_correction » ; données inchangées={unchanged}"
    )


@probe("C4", "cleaned_data est l'objet d'entrée, modifiable après coup")
def c4():
    df = frame()
    r = validate(df)
    df.iloc[0, 3] = -999.0
    return r.cleaned_data is df, (
        f"même objet={r.cleaned_data is df} ; close[0] « certifié » = "
        f"{r.cleaned_data.iloc[0, 3]}"
    )


@probe("C5", 'README : exemples comparant à "PASS", un statut inexistant')
def c5():
    meta = metadata("mif-dqf")
    readme = meta.get_payload() or meta["Description"] or ""
    hits = readme.count('overall_status == "PASS"')
    status = validate(frame()).overall_status
    return hits > 0, f"{hits} comparaisons à \"PASS\" ; données saines → {status!r}"


@probe("C6", "Nom de calendrier du README et de detect_calendar refusé")
def c6():
    name = detect_calendar("BTC-USD")
    r = validate(frame(), calendar=name)
    return r.overall_status == "VOID", (
        f"detect_calendar('BTC-USD')={name!r} → {r.overall_status}"
    )


# ── K : ce qui doit rester vrai ─────────────────────────────────────────────


@probe("K0", "Contrôle positif : données saines 1d CRYPTO_247 → CERTIFIED")
def k0():
    r = validate(frame())
    return r.overall_status != "CERTIFIED", r.overall_status


def expect_void(df, calendar="CRYPTO_247"):
    r = validate(df, calendar=calendar)
    return r.overall_status != "VOID", r.overall_status


@probe("K1", "Plus de 1 % de violations → VOID")
def k1():
    return expect_void(broken_bars(frame(), 10, 20))


@probe("K2", "Timestamps dupliqués → VOID")
def k2():
    df = frame()
    return expect_void(pd.concat([df.iloc[:10], df.iloc[9:]]))


@probe("K3", "Index non trié → VOID")
def k3():
    return expect_void(frame().iloc[::-1])


@probe("K4", "Index sans fuseau → VOID")
def k4():
    df = frame()
    df.index = df.index.tz_localize(None)
    return expect_void(df)


@probe("K5", "Calendrier absent ou inconnu en certification → VOID")
def k5():
    first, _ = expect_void(frame(), calendar=None)
    second, _ = expect_void(frame(), calendar="XYZ")
    return first or second, "absent et 'XYZ' testés"


@probe("K6", "Colonne OHLCV manquante → VOID")
def k6():
    return expect_void(frame().drop(columns=["volume"]))


@probe("K7", "4 barres gelées → WARNING")
def k7():
    r = validate(frozen_bars(4))
    return r.overall_status != "WARNING", r.overall_status


def main():
    print(
        f"mif-dqf {version('mif-dqf')} · pandas {pd.__version__} · "
        f"numpy {np.__version__} · Python {sys.version.split()[0]}\n"
        f"dqf importé depuis {Path(dqf.__file__).parent}\n"
    )
    known = set()
    if "--connus" in sys.argv:
        known = set(sys.argv[sys.argv.index("--connus") + 1].split(","))
    counts = {"défaut": 0, "conforme": 0, "erreur": 0}
    unexpected = []
    for pid, title, fn in PROBES:
        try:
            defect, evidence = fn()
        except Exception as exc:  # une sonde qui casse n'est pas un succès
            counts["erreur"] += 1
            print(f"ERREUR SONDE {pid:3} {title}\n     {type(exc).__name__}: {exc}")
            continue
        counts["défaut" if defect else "conforme"] += 1
        if defect and pid not in known:
            unexpected.append(pid)
        print(f"{'DÉFAUT  ' if defect else 'CONFORME'} {pid:3} {title}\n     {evidence}")
    print(
        f"\nDéfauts : {counts['défaut']} · conformes : {counts['conforme']} · "
        f"sondes en erreur : {counts['erreur']}"
    )
    if known:
        print(f"Défauts non listés dans --connus : {unexpected or 'aucun'}")
    return 1 if unexpected or counts["erreur"] else 0


if __name__ == "__main__":
    sys.exit(main())
