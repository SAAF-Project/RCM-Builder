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
