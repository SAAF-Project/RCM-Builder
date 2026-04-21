import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'scripts'))

import pytest
from rcm_builder import parse_use_cases, normalize_risk, deduplicate_risks


SAMPLE_INPUT = {
    "use_cases": [
        {
            "id": "UC-01",
            "process_id": "PRC-001",
            "process_name": "Revenue Recognition",
            "objective": "Ensure revenue is recognized accurately",
            "risks": [
                {
                    "cause": "Lack of controls over journal entry posting",
                    "event": "unauthorized journal entries are recorded",
                    "impact": "financial statements are misstated",
                    "risk_category": "Financial Reporting"
                }
            ]
        },
        {
            "id": "UC-02",
            "process_id": "PRC-001",
            "process_name": "Revenue Recognition",
            "objective": "Ensure revenue is recognized accurately",
            "risks": [
                {
                    "cause": "Inadequate segregation of duties in journal entry process",
                    "event": "unauthorized journal entries are posted without detection",
                    "impact": "revenue figures are overstated in financial reports",
                    "risk_category": "Financial Reporting"
                }
            ]
        }
    ]
}


def test_parse_use_cases_returns_flat_risk_list():
    risks = parse_use_cases(SAMPLE_INPUT)
    assert len(risks) == 2
    assert risks[0]["source_use_case"] == "UC-01"
    assert risks[0]["process_id"] == "PRC-001"
    assert "cause" in risks[0]
    assert "event" in risks[0]
    assert "impact" in risks[0]


def test_normalize_risk_produces_canonical_statement():
    risk = {
        "cause": "Lack of controls over journal entry posting",
        "event": "unauthorized journal entries are recorded",
        "impact": "financial statements are misstated"
    }
    result = normalize_risk(risk)
    assert result["risk_statement"] == (
        "As a result of Lack of controls over journal entry posting, "
        "there is a risk that unauthorized journal entries are recorded, "
        "leading to financial statements are misstated."
    )


def test_normalize_risk_strips_whitespace():
    risk = {"cause": "  bad cause  ", "event": "  bad event  ", "impact": "  bad impact  "}
    result = normalize_risk(risk)
    assert result["risk_statement"] == (
        "As a result of bad cause, "
        "there is a risk that bad event, "
        "leading to bad impact."
    )


def test_normalize_risk_strips_trailing_period():
    risk = {"cause": "bad cause.", "event": "bad event.", "impact": "bad impact."}
    result = normalize_risk(risk)
    assert result["risk_statement"] == (
        "As a result of bad cause, there is a risk that bad event, leading to bad impact."
    )


def test_deduplicate_risks_merges_overlapping():
    risks = parse_use_cases(SAMPLE_INPUT)
    normalized = [normalize_risk(r) | r for r in risks]
    deduped = deduplicate_risks(normalized, similarity_threshold=0.60)
    assert len(deduped) == 1
    assert "UC-01" in deduped[0]["source_use_cases"]
    assert "UC-02" in deduped[0]["source_use_cases"]


def test_deduplicate_risks_preserves_distinct_risks():
    risks = [
        {"risk_statement": "As a result of A, there is a risk that B, leading to C.", "source_use_case": "UC-01"},
        {"risk_statement": "As a result of X, there is a risk that Y, leading to Z.", "source_use_case": "UC-02"},
    ]
    deduped = deduplicate_risks(risks, similarity_threshold=0.60)
    assert len(deduped) == 2


from rcm_builder import draft_control, score_inherent_risk, calculate_preliminary_residual, build_draft_rcm


@pytest.mark.parametrize("category", ["Financial Reporting", "Operational", "Compliance", "Strategic"])
def test_draft_control_it_dependent_consistent_with_execution_type(category):
    risk = {"stage1": {"risk_category": category}}
    ctrl = draft_control(risk, control_index=1)
    assert ctrl["it_dependent"] == (ctrl["execution_type"] in ("IT-Dependent", "Automated"))


def test_draft_control_structure():
    risk = {
        "risk_id": "RISK-0001",
        "stage1": {
            "process_name": "Revenue Recognition",
            "objective": "Ensure accurate revenue recognition",
            "cause": "Lack of controls over journal entry posting",
            "event": "unauthorized journal entries are recorded",
            "impact": "financial statements are misstated",
            "risk_category": "Financial Reporting",
            "source_use_cases": ["UC-01"]
        }
    }
    ctrl = draft_control(risk, control_index=1)
    assert ctrl["control_id"] == "CTRL-0001"
    assert ctrl["execution_type"] in ("Manual", "IT-Dependent", "Automated")
    assert ctrl["nature"] in ("Preventive", "Detective")
    assert ctrl["significance"] in ("Key", "Non-Key")
    assert ctrl["it_dependent"] == (ctrl["execution_type"] in ("IT-Dependent", "Automated"))
    for field in ("who", "what", "when", "where", "how", "why", "evidence"):
        assert field in ctrl and ctrl[field]


def test_score_inherent_risk():
    assert score_inherent_risk(impact=4, likelihood=3) == 12
    assert score_inherent_risk(impact=5, likelihood=5) == 25
    assert score_inherent_risk(impact=1, likelihood=1) == 1


def test_score_inherent_risk_clamps_values():
    assert score_inherent_risk(impact=6, likelihood=0) == score_inherent_risk(impact=5, likelihood=1)


def test_calculate_preliminary_residual_high_control():
    # High-strength control reduces inherent risk by 60%
    residual = calculate_preliminary_residual(inherent_score=20, control_strength="High")
    assert residual == pytest.approx(8.0)


def test_calculate_preliminary_residual_no_controls_is_inherent():
    residual = calculate_preliminary_residual(inherent_score=20, control_strength=None)
    assert residual == 20.0


def test_build_draft_rcm_has_required_keys():
    result = build_draft_rcm(SAMPLE_INPUT)
    assert "rcm_version" in result
    assert "risks" in result
    assert len(result["risks"]) >= 1
    r = result["risks"][0]
    assert "risk_id" in r
    assert "stage1" in r
    assert "stage2" in r
    assert len(r["stage2"]["controls"]) >= 1
    assert r["stage2"]["design_gap"] is False


def test_build_draft_rcm_no_orphan_risks():
    result = build_draft_rcm(SAMPLE_INPUT)
    for r in result["risks"]:
        assert len(r["stage2"]["controls"]) >= 1, f"{r['risk_id']} has no controls"
        assert r["stage2"]["design_gap"] is False


def test_parse_use_cases_raises_on_missing_cause():
    bad_input = {
        "use_cases": [
            {
                "id": "UC-BAD",
                "process_id": "PRC-001",
                "process_name": "Test",
                "objective": "Test objective",
                "risks": [{"event": "something happens", "impact": "bad outcome"}]  # missing cause
            }
        ]
    }
    with pytest.raises(ValueError, match="missing required field 'cause'"):
        parse_use_cases(bad_input)


from rcm_builder import run_pipeline, to_markdown_table
import json
import pathlib

SCHEMA_PATH = pathlib.Path(__file__).parents[1] / "outputs" / "schemas" / "rcm-schema.json"
IT_MATRIX = {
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


def test_run_pipeline_output_validates_against_schema():
    import jsonschema
    schema = json.loads(SCHEMA_PATH.read_text())
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    # Should not raise
    jsonschema.validate(result, schema)


def test_run_pipeline_stage3_present():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    for risk in result["risks"]:
        assert "stage3" in risk
        assert "final_residual_risk" in risk["stage3"]


def test_to_markdown_table_contains_headers():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    md = to_markdown_table(result)
    assert "| Risk ID |" in md
    assert "| Process |" in md
    assert "| Inherent Risk |" in md
    assert "| Final Residual Risk |" in md


def test_to_markdown_table_contains_risk_data():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    md = to_markdown_table(result)
    assert "RISK-0001" in md
    assert "CTRL-0001" in md
