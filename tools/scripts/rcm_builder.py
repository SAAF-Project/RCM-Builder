"""
RCM Builder — Stages 1 & 2
Ingests structured use-case JSON, normalizes and deduplicates risks,
drafts mitigating controls, scores inherent/residual risk.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

_RISK_STMT_RE = re.compile(
    r"As a result of (.+), there is a risk that (.+), leading to (.+)\.",
    re.IGNORECASE,
)


def _content_key(risk_statement: str) -> str:
    """
    Extract the semantic content portions of a canonical risk statement,
    stripping the shared boilerplate template words so that similarity
    scoring compares only the meaningful cause/event/impact tokens.
    """
    m = _RISK_STMT_RE.match(risk_statement)
    if m:
        return " ".join(m.groups())
    return risk_statement


# ---------------------------------------------------------------------------
# Stage 1 — Ingest, Normalize, Deduplicate
# ---------------------------------------------------------------------------

def parse_use_cases(input_data: dict) -> list[dict]:
    """
    Flatten all risks from all use cases into a single list.
    Each item carries its originating use-case metadata.
    """
    flat: list[dict] = []
    for uc in input_data.get("use_cases", []):
        for raw_risk in uc.get("risks", []):
            flat.append({
                "source_use_case": uc["id"],
                "process_id":      uc["process_id"],
                "process_name":    uc["process_name"],
                "objective":       uc["objective"],
                "cause":           raw_risk["cause"].strip(),
                "event":           raw_risk["event"].strip(),
                "impact":          raw_risk["impact"].strip(),
                "risk_category":   raw_risk.get("risk_category", "Operational"),
            })
    return flat


def normalize_risk(risk: dict) -> dict:
    """
    Build the canonical Cause → Event → Impact risk statement.
    Returns a copy of the dict with 'risk_statement' added.
    """
    cause  = risk["cause"].strip().rstrip(".")
    event  = risk["event"].strip().rstrip(".")
    impact = risk["impact"].strip().rstrip(".")

    statement = (
        f"As a result of {cause}, "
        f"there is a risk that {event}, "
        f"leading to {impact}."
    )
    return {**risk, "risk_statement": statement}


def deduplicate_risks(
    risks: list[dict],
    similarity_threshold: float = 0.65,
) -> list[dict]:
    """
    Merge semantically overlapping risks (by risk_statement similarity).
    Preserves source traceability in a 'source_use_cases' list.
    Returns canonical risk entries with 'source_use_cases' (plural).
    """
    canonical: list[dict] = []

    for risk in risks:
        stmt = risk.get("risk_statement", "")
        stmt_key = _content_key(stmt)
        merged = False
        for canon in canonical:
            canon_key = _content_key(canon["risk_statement"])
            score = fuzz.token_sort_ratio(stmt_key, canon_key)
            if score >= similarity_threshold * 100:
                # Merge: add source to existing canonical entry
                src = risk.get("source_use_case") or risk.get("source_use_cases", [])
                if isinstance(src, str):
                    src = [src]
                for s in src:
                    if s not in canon["source_use_cases"]:
                        canon["source_use_cases"].append(s)
                merged = True
                break
        if not merged:
            new_entry = dict(risk)
            # Normalise to plural source list
            src = new_entry.pop("source_use_case", None)
            if src and "source_use_cases" not in new_entry:
                new_entry["source_use_cases"] = [src]
            elif src:
                if src not in new_entry["source_use_cases"]:
                    new_entry["source_use_cases"].append(src)
            canonical.append(new_entry)

    return canonical


# ---------------------------------------------------------------------------
# Stage 2 — Control Design, Risk Scoring, Draft RCM Assembly
# ---------------------------------------------------------------------------

# Reduction factors by control strength
_REDUCTION = {"High": 0.60, "Medium": 0.35, "Low": 0.15, None: 0.00}

# Default control templates keyed by risk category
_CONTROL_TEMPLATES: dict[str, dict] = {
    "Financial Reporting": {
        "description":    "Management review of journal entries exceeding materiality threshold",
        "who":            "Finance Manager / Controller",
        "what":           "Reviews and approves all journal entries above the defined materiality threshold",
        "when":           "Prior to period-end close, within 2 business days of entry creation",
        "where":          "ERP General Ledger Module",
        "how":            "Uses system-generated exception report filtered by amount and account code; investigates unusual entries; documents approval in the system",
        "why":            "Prevents unauthorized or unsupported entries from being posted, reducing risk of misstatement",
        "evidence":       "Signed/approved exception report with reviewer comments retained in document management system",
        "execution_type": "IT-Dependent",
        "nature":         "Preventive",
        "significance":   "Key",
        "control_strength": "High",
        "it_dependent":   True,
    },
    "Operational": {
        "description":    "Quarterly user access review against current HR roster",
        "who":            "IT Security Manager / Process Owner",
        "what":           "Compares active system user list against current employee/contractor roster and revokes access for leavers",
        "when":           "Quarterly, within 10 business days of quarter-end",
        "where":          "Identity and Access Management (IAM) system",
        "how":            "Runs active-user access report from IAM system; cross-references against HR termination/transfer data; submits access removal tickets for exceptions",
        "why":            "Detects and removes unauthorized access that could enable fraudulent or erroneous transactions",
        "evidence":       "Completed access review sign-off form with exception log and remediation tickets",
        "execution_type": "IT-Dependent",
        "nature":         "Detective",
        "significance":   "Key",
        "control_strength": "Medium",
        "it_dependent":   True,
    },
    "Compliance": {
        "description":    "Policy attestation and compliance training completion tracking",
        "who":            "Compliance Officer",
        "what":           "Tracks and enforces completion of mandatory policy attestations and compliance training modules",
        "when":           "Annually, with follow-up for incomplete items within 30 days",
        "where":          "Learning Management System (LMS) / Compliance portal",
        "how":            "Runs completion report from LMS; escalates non-completions to department heads; records attestation sign-offs",
        "why":            "Ensures employees are aware of and acknowledge compliance obligations, reducing violation risk",
        "evidence":       "LMS completion report; signed attestation log",
        "execution_type": "IT-Dependent",
        "nature":         "Preventive",
        "significance":   "Key",
        "control_strength": "Medium",
        "it_dependent":   True,
    },
    "Strategic": {
        "description":    "Monthly KPI dashboard review by senior management",
        "who":            "Senior Management / Board Committee",
        "what":           "Reviews KPI dashboard for deviations from strategic targets and approves corrective actions",
        "when":           "Monthly, within 5 business days of month-end",
        "where":          "Business Intelligence / Reporting platform",
        "how":            "Management receives automated dashboard report; discusses significant variances; records decisions and action items in meeting minutes",
        "why":            "Detects early signs of strategic drift and enables timely corrective action",
        "evidence":       "Signed board/committee meeting minutes with KPI variance commentary",
        "execution_type": "Manual",
        "nature":         "Detective",
        "significance":   "Key",
        "control_strength": "Medium",
        "it_dependent":   False,
    },
}

_DEFAULT_TEMPLATE = _CONTROL_TEMPLATES["Operational"]


def draft_control(risk: dict, control_index: int) -> dict:
    """
    Produce a single control for the given risk using the category-specific template.
    control_index is 1-based and used to generate CTRL-XXXX IDs.
    """
    category = risk.get("stage1", {}).get("risk_category", "Operational")
    template = _CONTROL_TEMPLATES.get(category, _DEFAULT_TEMPLATE)
    return {
        "control_id": f"CTRL-{control_index:04d}",
        **template,
    }


def score_inherent_risk(impact: int, likelihood: int) -> int:
    """Impact × Likelihood, both clamped to [1, 5]."""
    impact     = max(1, min(5, impact))
    likelihood = max(1, min(5, likelihood))
    return impact * likelihood


def calculate_preliminary_residual(
    inherent_score: int,
    control_strength: str | None,
) -> float:
    """
    Reduce inherent score by the control strength reduction factor.
    With no controls (control_strength=None), residual equals inherent.
    """
    reduction = _REDUCTION.get(control_strength, 0.00)
    return round(inherent_score * (1 - reduction), 2)


def _assign_inherent_scores(risk_category: str) -> tuple[int, int]:
    """Return (impact, likelihood) defaults by risk category."""
    defaults = {
        "Financial Reporting": (4, 3),
        "Operational":         (3, 3),
        "Compliance":          (3, 2),
        "Strategic":           (4, 2),
    }
    return defaults.get(risk_category, (3, 3))


def build_draft_rcm(input_data: dict) -> dict:
    """
    Full Stage 1 + Stage 2 pipeline.
    Returns a dict matching the three-stage schema (stage3 absent at this point).
    """
    raw_risks = parse_use_cases(input_data)
    normalized = [normalize_risk(r) for r in raw_risks]
    deduped = deduplicate_risks(normalized)

    control_counter = 0
    output_risks: list[dict] = []

    for idx, risk in enumerate(deduped, start=1):
        risk_id = f"RISK-{idx:04d}"
        category = risk.get("risk_category", "Operational")
        impact, likelihood = _assign_inherent_scores(category)
        inherent_score = score_inherent_risk(impact, likelihood)

        control_counter += 1
        staged_risk: dict = {
            "risk_id": risk_id,
            "stage1": {
                "process_id":       risk.get("process_id", ""),
                "process_name":     risk.get("process_name", ""),
                "objective":        risk.get("objective", ""),
                "cause":            risk["cause"],
                "event":            risk["event"],
                "impact":           risk["impact"],
                "risk_statement":   risk["risk_statement"],
                "risk_category":    category,
                "source_use_cases": risk.get("source_use_cases", []),
            },
        }

        ctrl = draft_control(staged_risk, control_counter)
        prelim_residual = calculate_preliminary_residual(inherent_score, ctrl["control_strength"])

        staged_risk["stage2"] = {
            "inherent_impact":           impact,
            "inherent_likelihood":       likelihood,
            "inherent_risk_score":       inherent_score,
            "preliminary_residual_risk": prelim_residual,
            "design_gap":                False,
            "controls":                  [ctrl],
        }

        output_risks.append(staged_risk)

    return {
        "rcm_version":  "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "risks":         output_risks,
    }
