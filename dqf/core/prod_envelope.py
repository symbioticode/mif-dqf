"""
PROD Envelope — DQF v1.1
Provenance & Reliability Operational Data.

Produces the MIF-Lite manifest (.mif.json).

This component is NOT a data check. It is the trust mechanism of the output
format — the seal applied after all checks have run. It is called by
DQFValidator only when the pipeline completes without an unhandled exception.

Cryptographic strategy (2.0.0):
  sig_type: "sha256_manifest"
  Signature = SHA-256 of the canonical JSON of the complete manifest excluding
  the signature field. This detects accidental modifications, not a forger;
  authenticity would require a key (e.g. Ed25519).

MIF-UID formula (spec §6):
  MIF-UID = SHA-256(canonical_json({data_hash, dqf_version, calendar, mode,
  timeframe, thresholds}))

Vitality score mapping (D-SIG v0.5 labels):
  [85, 100] → EXCELLENT
  [60,  84] → GOOD
  [35,  59] → DEGRADED
  [ 0,  34] → CRITICAL
"""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field

from dqf.core.enums import (
    PRECONDITION_GATE,
    STATUS_CERTIFIED,
    STATUS_FAIL,
    STATUS_UNCERTIFIED,
    STATUS_VOID,
    STATUS_WARNING,
    DQFMode,
)
from dqf.utils.mpi import InterventionLog, compute_mpi
from dqf.utils.sessions import CALENDAR_DATA_VERSION

# D-SIG v0.5 vitality thresholds
_VITALITY_THRESHOLDS = [
    (85, "EXCELLENT"),
    (60, "GOOD"),
    (35, "DEGRADED"),
    (0, "CRITICAL"),
]


def _vitality_label(score: int) -> str:
    """Map a vitality score (0–100) to a D-SIG v0.5 label."""
    for threshold, label in _VITALITY_THRESHOLDS:
        if score >= threshold:
            return label
    return "CRITICAL"


def _canonical_json(value: object) -> str:
    """Canonical JSON: sorted keys, compact separators, UTF-8."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def verify_manifest(manifest: dict) -> bool:
    """Verify the manifest signature; returns False on any mismatch or error."""
    try:
        signature = manifest.get("signature")
        if not isinstance(signature, dict) or signature.get("type") != "sha256_manifest":
            return False
        value = signature.get("value")
        if not isinstance(value, str):
            return False
        body = {key: item for key, item in manifest.items() if key != "signature"}
        expected = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
        return hmac.compare_digest(value, expected)
    except Exception:
        return False


def _mpi_to_vitality_score(mpi: float, overall_status: str) -> int:
    """
    Map MPI and overall status to a D-SIG vitality score (0–100 integer).

    VOID  → 0   (data cannot be trusted at all)
    FAIL  → 10  (an ADVISORY or custom check failed)
    Other → int(mpi), proportional to data purity
    """
    if overall_status == STATUS_VOID:
        return 0
    if overall_status == STATUS_FAIL:
        return 10
    return int(mpi)


@dataclass
class PRODEnvelope:
    """
    Builds and signs the MIF-Lite manifest for a completed DQF validation.

    Called by DQFValidator after all checks have run.  Not a check itself.

    Args:
        mode             : DQFMode used for this validation run.
        core_results     : Dict[check_id → status_str] for CORE checks.
                           Must include "PROD" (set to "PASS" by the validator).
        advisory_results : Dict[check_id → status_str] for ADVISORY checks.
        core_messages    : Dict[check_id → message_str] for CORE checks.
                           Mirrors core_results keys.
        advisory_messages: Dict[check_id → message_str] for ADVISORY checks.
                           Mirrors advisory_results keys.
        raw_data_hash    : Hex SHA-256 of the raw input DataFrame (prefixed
                           "sha256:"). Computed by the validator if not provided
                           by the caller.
        dqf_version      : DQF package version string (e.g. "2.0.0").
        calendar         : Declared trading calendar (e.g. "NYSE").
                           "UNKNOWN" if not provided in DIAGNOSTIC mode.
        intervention_log : InterventionLog aggregated from all checks.
        n_total_points   : Total OHLCV points = DataFrame.shape[0] * 5.
    """

    mode: DQFMode
    core_results: dict
    advisory_results: dict
    raw_data_hash: str
    dqf_version: str
    calendar: str
    intervention_log: InterventionLog
    n_total_points: int
    cleaning_log_bytes: bytes | None = field(default=None)
    core_messages: dict = field(default_factory=dict)
    advisory_messages: dict = field(default_factory=dict)
    timeframe: str | None = None
    certifiable: bool = False
    source: str | None = None
    thresholds: dict = field(
        default_factory=lambda: {"c4_max_consecutive_ffill": 3, "c4_warn_threshold": 2}
    )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_overall_status(self) -> str:
        """
        Derive overall status from check results.

        Priority: VOID > UNCERTIFIED > FAIL > WARNING > CERTIFIED.
        """
        if self.raw_data_hash == "sha256:unhashable" or any(
            v in ("FAIL", "ERROR") for v in self.core_results.values()
        ):
            return STATUS_VOID
        if self.mode == DQFMode.CERTIFICATION and not self.certifiable:
            return STATUS_UNCERTIFIED
        if any(v in ("FAIL", "ERROR") for v in self.advisory_results.values()):
            return STATUS_FAIL
        if any(v == "WARN" for v in self.core_results.values()) or any(
            v == "WARN" for v in self.advisory_results.values()
        ):
            return STATUS_WARNING
        return STATUS_CERTIFIED

    def _compute_mif_uid(self) -> str:
        """
        MIF-UID = SHA-256(canonical_json({data_hash, dqf_version, calendar,
        mode, timeframe, thresholds})).

        Computed on raw data, not cleaned data (spec §6).
        """
        payload = {
            "data_hash": self.raw_data_hash,
            "dqf_version": self.dqf_version,
            "calendar": self.calendar.upper(),
            "mode": self.mode.value,
            "timeframe": self.timeframe or "unknown",
            "thresholds": self.thresholds,
        }
        return "sha256:" + hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()

    def _compute_manifest_sig(self, manifest_without_signature: dict) -> str:
        """SHA-256 of the canonical manifest body (detects accidents, not forgery)."""
        payload = _canonical_json(manifest_without_signature).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def _cleaning_log_uri(self) -> str | None:
        """
        Return cleaning_log_uri for the manifest provenance block.

        Phase 1 (no bytes): None
        Phase 1 (bytes embedded): "embedded:sha256:<hex>"
        Phase 2: external Parquet URI will be used instead.
        """
        if self.cleaning_log_bytes is None:
            return None
        digest = hashlib.sha256(self.cleaning_log_bytes).hexdigest()
        return f"embedded:sha256:{digest}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(self) -> dict:
        """
        Assemble and return the MIF-Lite manifest as a Python dict.

        The dict is the canonical representation; to_json() serialises it.
        All invariants from spec §3–§7 are enforced here:
          - CORE FAIL or unhashable sentinel → VOID → gate 0.0
          - non-CRYPTO_247 calendar in CERTIFICATION → UNCERTIFIED → gate 0.0
          - ADVISORY FAIL/ERROR → FAIL  → gate 0.2
          - ADVISORY WARN → WARNING     → gate capped by MPI (max 0.8)
          - Clean run  → CERTIFIED      → gate 1.0
          - sig_type   always "sha256_manifest" (canonical full manifest)
          - cleaning_log_uri always null in Phase 1
          - vitality_signal.label always in D-SIG v0.5 vocabulary
        """
        overall_status = self._compute_overall_status()
        mpi = compute_mpi(self.intervention_log, self.n_total_points)
        mif_uid = self._compute_mif_uid()

        # Gate value from spec §7 table
        gate = PRECONDITION_GATE.get(overall_status, 0.0)

        # Cap gate on MPI when WARNING (spec §7: "MPI-based cap, max 0.8")
        if overall_status == STATUS_WARNING:
            gate = min(gate, mpi / 100.0)

        vitality_score = _mpi_to_vitality_score(mpi, overall_status)

        manifest = {
            "@context": "https://mif.dev/v1",
            "@type": "DataCertification",
            "mif_uid": mif_uid,
            "status": {
                "overall": overall_status,
                "precondition_gate": round(gate, 4),
                "purity_index": round(mpi, 2),
            },
            "checks": {
                "core": self.core_results,
                "advisory": self.advisory_results,
                "core_messages": self.core_messages,
                "advisory_messages": self.advisory_messages,
            },
            "vitality_signal": {
                "score": vitality_score,
                "label": _vitality_label(vitality_score),
                "trend": "STABLE",  # Phase 2: compare against historical MPI
            },
            "provenance": {
                "dqf_version": self.dqf_version,
                # Spec version above (enters the MIF-UID); installed package version here.
                "package_version": _package_version(),
                "mode": self.mode.value,
                "source": self.source,
                "source_hash": self.raw_data_hash,
                "calendar": self.calendar.upper(),
                "timeframe": self.timeframe,
                "calendar_data": CALENDAR_DATA_VERSION,
                "thresholds": dict(self.thresholds),
                "cleaning_log_uri": self._cleaning_log_uri(),
            },
        }

        if self.cleaning_log_bytes is not None:
            manifest["cleaning_log"] = base64.b64encode(self.cleaning_log_bytes).decode("ascii")

        manifest["signature"] = {
            "type": "sha256_manifest",
            "value": self._compute_manifest_sig(manifest),
        }
        return manifest

    def to_json(self, indent: int = 2) -> str:
        """Serialise the manifest as a JSON string."""
        return json.dumps(self.build(), indent=indent, ensure_ascii=False)


def _package_version() -> str:
    """Installed mif-dqf distribution version, or "unknown" when not installed."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("mif-dqf")
    except PackageNotFoundError:
        return "unknown"
