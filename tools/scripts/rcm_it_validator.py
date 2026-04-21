"""
RCM IT Validator — Stage 3
Assesses IT dependency types, IPE reliability, and recalculates final residual risk.
"""

from __future__ import annotations

# Residual risk reduction factors post-Stage 3 validation
_RELIABILITY_REDUCTION = {
    "High":         0.60,
    "Medium":       0.35,
    "Low":          0.15,
    "Not Assessed": 0.00,
}


def assess_it_dependency(matrix_entry: dict | None) -> dict:
    """
    Extract ITGC dependency types from a matrix entry.
    Returns a dict with 'itgc_dependency_type' and raw 'ipe_reliability'.
    """
    if matrix_entry is None:
        return {"itgc_dependency_type": [], "ipe_reliability": "N/A"}

    ipe_details = matrix_entry.get("ipe_details", {})
    ipe_reliability = ipe_details.get("ipe_reliability") or evaluate_ipe_reliability(ipe_details)

    return {
        "itgc_dependency_type": matrix_entry.get("itgc_dependency_types", []),
        "ipe_reliability":      ipe_reliability,
    }


def evaluate_ipe_reliability(ipe_details: dict) -> str:
    """
    Derive IPE reliability level from ipe_details properties.

    Rules:
    - Not system-generated → None
    - System-generated, not editable, reconciliation exists → Strong
    - System-generated, editable=True + reconciliation=True → Moderate
    - System-generated, editable=False + reconciliation=False → Moderate
    - System-generated, editable AND no reconciliation → Weak
    """
    if not ipe_details.get("system_generated", False):
        return "None"

    editable       = ipe_details.get("editable_after_export", False)
    reconciliation = ipe_details.get("reconciliation_exists", False)

    if not editable and reconciliation:
        return "Strong"
    if editable and not reconciliation:
        return "Weak"
    return "Moderate"


def derive_control_reliability(
    control: dict,
    ipe_reliability: str,
    return_downgrade: bool = False,
) -> str | tuple[str, bool]:
    """
    Determine final control reliability.

    Downgrade rules:
    - IPE is Weak or None → downgrade to Low regardless of other factors
    - Key + Preventive + High strength → High
    - Otherwise → Medium
    - Non-Key → Low

    Returns reliability string, or (reliability, downgraded_bool) if return_downgrade=True.
    """
    downgraded = False

    if ipe_reliability in ("Weak", "None"):
        reliability = "Low"
        downgraded = True
    elif control.get("significance") == "Non-Key":
        reliability = "Low"
    elif (
        control.get("significance") == "Key"
        and control.get("nature") == "Preventive"
        and control.get("control_strength") == "High"
    ):
        reliability = "High"
    else:
        reliability = "Medium"

    if return_downgrade:
        return reliability, downgraded
    return reliability


def apply_it_validation(draft_rcm: dict, it_matrix: dict) -> dict:
    """
    Enrich the draft RCM with Stage 3 IT validation data.
    Mutates and returns the draft_rcm dict with 'stage3' added to each risk.
    """
    # Build lookup: control_id → matrix entry
    matrix_lookup: dict[str, dict] = {
        entry["control_id"]: entry
        for entry in it_matrix.get("it_dependency_matrix", [])
    }

    for risk in draft_rcm.get("risks", []):
        controls = risk.get("stage2", {}).get("controls", [])
        inherent_score = risk.get("stage2", {}).get("inherent_risk_score", 0)
        has_it = any(c.get("it_dependent", False) for c in controls)

        it_assessments: list[dict] = []
        best_reduction = 0.0

        for ctrl in controls:
            ctrl_id = ctrl["control_id"]
            is_it   = ctrl.get("it_dependent", False)

            if not is_it:
                # Non-IT control: reliability from control_strength directly
                strength    = ctrl.get("control_strength", "Medium")
                reliability = {"High": "High", "Medium": "Medium", "Low": "Low"}.get(strength, "Medium")
                assessment  = {
                    "control_id":             ctrl_id,
                    "itgc_dependency_type":   [],
                    "ipe_reliability":        "N/A",
                    "control_reliability":    reliability,
                    "reliability_downgraded": False,
                    "downgrade_reason":       "",
                }
            else:
                matrix_entry  = matrix_lookup.get(ctrl_id)
                if matrix_entry is None:
                    # IT-dependent control with no matrix entry: treat as Not Assessed
                    assessment = {
                        "control_id":             ctrl_id,
                        "itgc_dependency_type":   [],
                        "ipe_reliability":        "N/A",
                        "control_reliability":    "Not Assessed",
                        "reliability_downgraded": False,
                        "downgrade_reason":       "No IT dependency matrix entry found for this control.",
                    }
                    it_assessments.append(assessment)
                    # "Not Assessed" has 0.00 reduction — no update to best_reduction
                    continue
                dep_info      = assess_it_dependency(matrix_entry)
                ipe_rel       = dep_info["ipe_reliability"]
                reliability, downgraded = derive_control_reliability(ctrl, ipe_rel, return_downgrade=True)
                downgrade_reason = (
                    f"IPE reliability is '{ipe_rel}'; control reliability downgraded to Low."
                    if downgraded else ""
                )
                assessment = {
                    "control_id":             ctrl_id,
                    "itgc_dependency_type":   dep_info["itgc_dependency_type"],
                    "ipe_reliability":        ipe_rel,
                    "control_reliability":    reliability,
                    "reliability_downgraded": downgraded,
                    "downgrade_reason":       downgrade_reason,
                }

            it_assessments.append(assessment)

            reduction = _RELIABILITY_REDUCTION.get(assessment["control_reliability"], 0.0)
            if reduction > best_reduction:
                best_reduction = reduction

        final_residual = round(inherent_score * (1 - best_reduction), 2)

        risk["stage3"] = {
            "has_it_dependency":      has_it,
            "controls_it_assessment": it_assessments,
            "final_residual_risk":    final_residual,
        }

    return draft_rcm
