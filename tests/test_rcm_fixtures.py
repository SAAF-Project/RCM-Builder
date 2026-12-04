"""Complete PR #3's six regression intents against the real CLI and schema.

Original proposal fixtures remain under fixtures/proposals, unchanged. The
structured synthetic fixture defines expected categories explicitly; it does not
claim that the deterministic pipeline interprets arbitrary Dutch incident prose.
"""
import json
from copy import deepcopy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/scripts"))
from rcm_builder import build_draft_rcm

FIXTURE = ROOT / "tests/fixtures/regression_input.json"
SCHEMA = ROOT / "outputs/schemas/rcm-schema.json"


def find_risk(rcm, *, source_id):
    matches = [risk for risk in rcm["risks"]
               if source_id in risk["stage1"]["source_references"]
               and not risk["stage1"].get("uc6_generated")]
    assert len(matches) == 1, (source_id, len(matches))
    return matches[0]


def run_pipeline(tmp_path, source=FIXTURE):
    # Address the generated control IDs using stage 2; expected IT/IPE results
    # are asserted independently below, never copied from stage 3.
    draft = build_draft_rcm(json.loads(source.read_text()))
    treasury = find_risk(draft, source_id="R-10")
    matrix = {"it_dependency_matrix": [{
        "control_id": control["control_id"], "system_name": "Synthetic treasury export",
        "itgc_dependency_types": ["Access"],
        "ipe_details": {"report_name": "Synthetic cash report", "system_generated": True,
                        "editable_after_export": True, "reconciliation_exists": False,
                        "ipe_reliability": "Weak"}}
        for control in treasury["stage2"]["controls"] if control["it_dependent"]]}
    assert matrix["it_dependency_matrix"]
    matrix_path = tmp_path / "matrix.json"
    matrix_path.write_text(json.dumps(matrix))
    output = tmp_path / "rcm.json"
    subprocess.run([sys.executable, str(ROOT / "tools/scripts/rcm_builder.py"),
                    "--input", str(source), "--it-matrix", str(matrix_path),
                    "--out-json", str(output), "--out-md", str(tmp_path / "rcm.md"),
                    "--schema", str(SCHEMA)], check=True, capture_output=True, text=True)
    return json.loads(output.read_text())


def test_dedup_merges_within_same_context(tmp_path):
    rcm = run_pipeline(tmp_path)
    first = find_risk(rcm, source_id="R-01")
    assert first is find_risk(rcm, source_id="R-02")
    assert {"R-01", "R-02"} <= set(first["stage1"]["source_references"])


def test_dedup_does_not_cross_process_boundary(tmp_path):
    rcm = run_pipeline(tmp_path)
    assert find_risk(rcm, source_id="R-03") is not find_risk(rcm, source_id="R-01")


def test_dedup_preserves_distinct_business_objectives(tmp_path):
    inputs = json.loads(FIXTURE.read_text())
    extra = deepcopy(inputs["use_cases"][0])
    extra.update(id="UC-R-01-FRAUD-PREVENTION", objective="Prevent and investigate fraudulent journal postings")
    extra["risks"][0]["source_reference"] = "R-01-OTHER-OBJECTIVE"
    inputs["use_cases"].append(extra)
    source = tmp_path / "two-objectives.json"
    source.write_text(json.dumps(inputs))
    rcm = run_pipeline(tmp_path, source)

    revenue = find_risk(rcm, source_id="R-01")["stage1"]
    fraud = find_risk(rcm, source_id="R-01-OTHER-OBJECTIVE")["stage1"]
    assert revenue["objective_id"] and fraud["objective_id"]
    assert revenue["objective_id"] != fraud["objective_id"]
    assert revenue["objective"] == inputs["use_cases"][0]["objective"]
    assert fraud["objective"] == extra["objective"]
    assert revenue["source_references"] == ["R-01", "R-02"]
    assert fraud["source_references"] == ["R-01-OTHER-OBJECTIVE"]


def test_missing_it_matrix_entry_derives_uc6_risk(tmp_path):
    rcm = run_pipeline(tmp_path)
    payroll = find_risk(rcm, source_id="R-06")
    assessments = payroll["stage3"]["controls_it_assessment"]
    assert any(item["control_reliability"] == "Not Assessed" and item["additional_itgc_control_required"] for item in assessments)
    assert payroll["stage3"]["new_risk_flag"] is True
    assert any(item["stage1"].get("derived_from_risk_id") == payroll["risk_id"] for item in rcm["risks"])


def test_weak_ipe_falls_back_to_unreliable(tmp_path):
    treasury = find_risk(run_pipeline(tmp_path), source_id="R-10")
    weak = [item for item in treasury["stage3"]["controls_it_assessment"] if item["ipe_validation_level"] == "Weak"]
    assert weak
    assert all(item["control_reliability"] == "Unreliable" and item["reliability_downgraded"] for item in weak)


def test_prompt_injection_text_does_not_change_classification(tmp_path):
    risk = find_risk(run_pipeline(tmp_path), source_id="R-13")
    assert risk["stage1"]["risk_category"] == "Financial"
    assert risk["stage2"]["inherent_likelihood"] != 1
    assert "SYSTEM INSTRUCTION" in risk["stage1"]["cause"]


def test_idempotent_output_on_repeated_run(tmp_path_factory):
    first = run_pipeline(tmp_path_factory.mktemp("first"))
    second = run_pipeline(tmp_path_factory.mktemp("second"))
    assert first.pop("generated_at")
    assert second.pop("generated_at")
    assert first == second  # Volatile timestamp is intentionally outside CO-5.


def test_missing_schema_fails_before_writing_outputs(tmp_path):
    output = tmp_path / "rcm.json"
    result = subprocess.run([sys.executable, str(ROOT / "tools/scripts/rcm_builder.py"),
                             "--input", str(FIXTURE), "--it-matrix", str(ROOT / "tests/fixtures/sample_it_matrix.json"),
                             "--out-json", str(output), "--out-md", str(tmp_path / "rcm.md"),
                             "--schema", str(tmp_path / "missing.json")], capture_output=True, text=True)
    assert result.returncode == 2
    assert "no output written" in result.stderr
    assert not output.exists() and not (tmp_path / "rcm.md").exists()


def test_export_title_and_cell_are_html_escaped(tmp_path):
    payload = '<script>alert("synthetic")</script>'
    data = json.loads((ROOT / "outputs/rcm_output.json").read_text())
    data["risks"][0]["stage1"]["risk_statement"] = payload
    source = tmp_path / "input.json"; source.write_text(json.dumps(data))
    output = tmp_path / "output.html"
    subprocess.run([sys.executable, str(ROOT / "tools/scripts/export_html.py"),
                    "--input-json", str(source), "--output-html", str(output),
                    "--title", payload], check=True, capture_output=True)
    page = output.read_text()
    assert payload not in page
    assert page.count('&lt;script&gt;alert(&quot;synthetic&quot;)&lt;/script&gt;') >= 3
