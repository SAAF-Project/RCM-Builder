import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'scripts'))

import pytest
from rcm_it_validator import (
    assess_it_dependency,
    evaluate_ipe_reliability,
    derive_control_reliability,
    apply_it_validation,
)


def test_assess_it_dependency_returns_itgc_types():
    matrix_entry = {
        "control_id": "CTRL-0001",
        "itgc_dependency_types": ["Access", "Change"],
    }
    result = assess_it_dependency(matrix_entry)
    assert result["itgc_dependency_type"] == ["Access", "Change"]


def test_assess_it_dependency_non_it_control():
    result = assess_it_dependency(None)
    assert result["itgc_dependency_type"] == []
    assert result["ipe_reliability"] == "N/A"


def test_evaluate_ipe_strong():
    ipe_details = {
        "system_generated": True,
        "editable_after_export": False,
        "reconciliation_exists": True,
    }
    assert evaluate_ipe_reliability(ipe_details) == "Strong"


def test_evaluate_ipe_weak():
    ipe_details = {
        "system_generated": True,
        "editable_after_export": True,
        "reconciliation_exists": False,
    }
    assert evaluate_ipe_reliability(ipe_details) == "Weak"


def test_evaluate_ipe_moderate_editable_with_reconciliation():
    ipe_details = {
        "system_generated": True,
        "editable_after_export": True,
        "reconciliation_exists": True,
    }
    assert evaluate_ipe_reliability(ipe_details) == "Moderate"


def test_evaluate_ipe_none_when_not_system_generated():
    ipe_details = {
        "system_generated": False,
        "editable_after_export": True,
        "reconciliation_exists": False,
    }
    assert evaluate_ipe_reliability(ipe_details) == "None"


def test_derive_control_reliability_high():
    ctrl = {"significance": "Key", "nature": "Preventive", "control_strength": "High"}
    ipe = "Strong"
    assert derive_control_reliability(ctrl, ipe) == "High"


def test_derive_control_reliability_downgraded_on_weak_ipe():
    ctrl = {"significance": "Key", "nature": "Preventive", "control_strength": "High"}
    ipe = "Weak"
    reliability, downgraded = derive_control_reliability(ctrl, ipe, return_downgrade=True)
    assert reliability == "Low"
    assert downgraded is True


def test_apply_it_validation_enriches_stage3():
    draft_rcm = {
        "rcm_version": "1.0.0",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "risks": [
            {
                "risk_id": "RISK-0001",
                "stage1": {"risk_category": "Financial Reporting", "source_use_cases": ["UC-01"]},
                "stage2": {
                    "inherent_risk_score": 12,
                    "preliminary_residual_risk": 4.8,
                    "design_gap": False,
                    "controls": [
                        {
                            "control_id": "CTRL-0001",
                            "it_dependent": True,
                            "significance": "Key",
                            "nature": "Preventive",
                            "control_strength": "High",
                        }
                    ],
                },
            }
        ],
    }
    it_matrix = {
        "it_dependency_matrix": [
            {
                "control_id": "CTRL-0001",
                "itgc_dependency_types": ["Access", "Change"],
                "ipe_details": {
                    "system_generated": True,
                    "editable_after_export": False,
                    "reconciliation_exists": True,
                    "ipe_reliability": "Strong",
                },
            }
        ]
    }
    result = apply_it_validation(draft_rcm, it_matrix)
    risk = result["risks"][0]
    assert "stage3" in risk
    assert risk["stage3"]["has_it_dependency"] is True
    assert risk["stage3"]["final_residual_risk"] <= risk["stage2"]["preliminary_residual_risk"]
    assert len(risk["stage3"]["controls_it_assessment"]) == 1
    assessment = risk["stage3"]["controls_it_assessment"][0]
    assert assessment["control_reliability"] == "High"
    assert assessment["reliability_downgraded"] is False


def test_apply_it_validation_not_assessed_for_missing_matrix_entry():
    draft_rcm = {
        "rcm_version": "1.0.0",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "risks": [
            {
                "risk_id": "RISK-0001",
                "stage1": {"risk_category": "Operational", "source_use_cases": ["UC-01"]},
                "stage2": {
                    "inherent_risk_score": 9,
                    "preliminary_residual_risk": 5.85,
                    "design_gap": False,
                    "controls": [
                        {
                            "control_id": "CTRL-9999",
                            "it_dependent": True,
                            "significance": "Key",
                            "nature": "Detective",
                            "control_strength": "Medium",
                        }
                    ],
                },
            }
        ],
    }
    it_matrix = {"it_dependency_matrix": []}  # empty — no entry for CTRL-9999
    result = apply_it_validation(draft_rcm, it_matrix)
    risk = result["risks"][0]
    assessment = risk["stage3"]["controls_it_assessment"][0]
    assert assessment["control_reliability"] == "Not Assessed"
    # No reduction applied: final residual = inherent score (no reduction)
    assert risk["stage3"]["final_residual_risk"] == 9.0
