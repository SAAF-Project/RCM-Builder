from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
SCRIPTS = ROOT / "tools/scripts"
sys.path.insert(0, str(SCRIPTS))

from rcm_builder import build_draft_rcm, run_pipeline
from rcm_uc6_matrix import UC6EvidenceError, compile_matrix, read_json, review_scope

INPUT = FIXTURES / "uc6_training_planning.json"
INVENTORY = FIXTURES / "uc6_training_inventory.json"


@pytest.fixture
def source():
    data = read_json(INPUT)
    return data, review_scope(data, build_draft_rcm(data)), read_json(INVENTORY)


def cli(script, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *map(str, args)],
        cwd=ROOT, capture_output=True, text=True,
    )


def test_uc6_inventory_reaches_native_stage3(tmp_path):
    scope = tmp_path / "scope.json"
    matrix = tmp_path / "it-matrix.json"
    result = tmp_path / "rcm.json"
    assert cli("rcm_uc6_matrix.py", INPUT, scope).returncode == 0
    assert read_json(scope)["draft_sha256"] == read_json(INVENTORY)["draft_sha256"]
    assert cli("rcm_uc6_matrix.py", INPUT, matrix, "--evidence", INVENTORY).returncode == 0
    process = cli("rcm_builder.py", "--input", INPUT, "--it-matrix", matrix, "--it-evidence",
                  INVENTORY, "--out-json", result, "--out-md", tmp_path / "rcm.md")
    assert process.returncode == 0, process.stderr
    rcm = read_json(result)
    assessed = {
        row["control_id"]: row for risk in rcm["risks"][:2]
        for row in risk["stage3"]["controls_it_assessment"]
    }
    assert set(assessed) == {"CTRL-0001", "CTRL-0002", "CTRL-0003", "CTRL-0004"}
    assert assessed["CTRL-0001"]["system_name"] == "Practice Ledger"
    assert assessed["CTRL-0001"]["ipe_validation_level"] == "N/A"
    assert assessed["CTRL-0001"]["control_reliability"] == "Not Assessed"
    assert "untested" in assessed["CTRL-0001"]["downgrade_reason"]
    for risk in rcm["risks"]:
        assert risk["stage3"]["final_residual_risk"] == risk["stage2"]["inherent_risk_score"]
    derived = [risk for risk in rcm["risks"] if risk["stage1"].get("uc6_generated")]
    assert len(derived) == 2
    assert derived[0]["stage1"]["source_references"] == [
        "FIND-001", "INC-017", "training-control-walkthrough#1", "training-asset-register#2",
        "training-control-walkthrough#2", "training-asset-register#3", "training-report-catalog#5",
    ]
    assert derived[1]["stage1"]["source_references"] == [
        "TRAINING-SECTION-3", "training-control-walkthrough#3", "training-asset-register#2",
        "training-control-walkthrough#4", "training-asset-register#3", "training-report-catalog#5",
    ]
    assert rcm["uc6_evidence_binding"] == {
        "contract": "saaf.uc6-it-matrix/v2",
        "draft_sha256": read_json(matrix)["uc6_draft_sha256"],
        "inventory_sha256": read_json(matrix)["uc6_evidence_sha256"],
    }
    for risk in derived:
        assert risk["stage2"]["preliminary_residual_risk"] == risk["stage2"]["inherent_risk_score"]
        assert risk["stage3"]["controls_it_assessment"][0]["control_reliability"] == "Not Assessed"
    assert assessed["CTRL-0002"]["system_name"] == "Practice Reporting"
    assert assessed["CTRL-0002"]["report_name"] == "Journal exception export"
    assert assessed["CTRL-0002"]["ipe_validation_level"] == "Weak"
    assert assessed["CTRL-0002"]["control_reliability"] == "Unreliable"
    assert assessed["CTRL-0004"]["itgc_dependency_type"] == ["Operations", "Change"]


@pytest.mark.parametrize(("collection", "index", "key", "replacement", "expected"), [
    ("systems", 0, "name", "  ", "invalid evidence"),
    ("reports", 0, "system_generated", "true", "invalid evidence"),
    ("reports", 0, "system_id", "missing", "unknown report system"),
    ("bindings", 0, "system_id", "missing", "unknown system"),
    ("bindings", 1, "report_id", "missing", "unknown or mismatched report"),
    ("bindings", 1, "system_id", "LEDGER-TRAIN", "unknown or mismatched report"),
    ("bindings", 0, "control_id", "CTRL-6666", "control coverage mismatch"),
    ("bindings", 1, "control_id", "CTRL-0001", "duplicate control_id"),
    ("bindings", 0, "itgc_dependency_types", ["type"], "invalid evidence"),
])
def test_rejects_incomplete_or_inconsistent_evidence(source, collection, index, key, replacement, expected):
    _, scope, evidence = source
    evidence[collection][index][key] = replacement
    with pytest.raises(UC6EvidenceError, match=expected):
        compile_matrix(scope, evidence)


def test_rejects_missing_control_and_required_report(source):
    _, scope, evidence = source
    empty = deepcopy(evidence)
    empty["bindings"].pop()
    with pytest.raises(UC6EvidenceError, match="missing: CTRL-0004"):
        compile_matrix(scope, empty)
    del evidence["bindings"][1]["report_id"]
    with pytest.raises(UC6EvidenceError, match="invalid evidence"):
        compile_matrix(scope, evidence)


def test_rejects_evidence_for_different_meaning_with_same_control_ids(source):
    data, scope, evidence = source
    matrix = compile_matrix(scope, evidence)
    data["use_cases"][0]["risks"][0]["impact"] = "Different consequence"
    changed = review_scope(data, build_draft_rcm(data))
    assert [row["control_id"] for row in changed["it_controls"]] == [
        row["control_id"] for row in scope["it_controls"]
    ]
    with pytest.raises(UC6EvidenceError, match="different RCM draft"):
        run_pipeline(data, matrix, it_evidence=evidence)


def test_rejects_tampered_or_unbound_handoff(source):
    data, scope, evidence = source
    matrix = compile_matrix(scope, evidence)
    with pytest.raises(UC6EvidenceError, match="requires its UC6 evidence"):
        run_pipeline(data, matrix)
    with pytest.raises(UC6EvidenceError, match="does not match"):
        run_pipeline(data, {"it_dependency_matrix": matrix["it_dependency_matrix"]}, it_evidence=evidence)
    matrix["it_dependency_matrix"][1]["ipe_details"]["reconciliation_exists"] = True
    with pytest.raises(UC6EvidenceError, match="does not match"):
        run_pipeline(data, matrix, it_evidence=evidence)


def test_cli_does_not_replace_inputs_or_publish_invalid_matrix(source, tmp_path):
    matrix = tmp_path / "matrix.json"
    process = cli("rcm_uc6_matrix.py", INPUT, matrix, "--evidence", INVENTORY)
    assert process.returncode == 0, process.stderr
    original = matrix.read_bytes()
    assert cli("rcm_uc6_matrix.py", INPUT, matrix).returncode == 2
    report = tmp_path / "rcm.md"
    process = cli("rcm_builder.py", "--input", INPUT, "--it-matrix", matrix,
                  "--it-evidence", INVENTORY, "--out-json", matrix, "--out-md", report)
    assert process.returncode == 2
    assert matrix.read_bytes() == original
    assert not report.exists()
    invalid = tmp_path / "broken.json"
    invalid.write_text('{"systems": [], "systems": []}', encoding="utf-8")
    output = tmp_path / "not-published.json"
    process = cli("rcm_uc6_matrix.py", INPUT, output, "--evidence", invalid)
    assert process.returncode == 2
    assert "duplicate JSON member" in process.stderr
    assert not output.exists()


def test_legacy_matrix_allows_unrelated_contract_metadata(source):
    data, _, _ = source
    matrix = read_json(FIXTURES / "sample_it_matrix.json")
    expected = run_pipeline(data, matrix)
    matrix["contract"] = "engagement-matrix/v2"
    matrix["draft_sha256"] = "external draft reference"
    actual = run_pipeline(data, matrix)
    assert actual["risks"] == expected["risks"]
    assert "uc6_evidence_binding" not in actual



def test_previous_bound_matrix_is_verified_and_enriched_from_its_source(source, tmp_path):
    data, scope, evidence = source
    current = compile_matrix(scope, evidence)
    previous = deepcopy(current)
    previous["contract"] = "saaf.uc6-it-matrix/v1"
    for row in previous["it_dependency_matrix"]:
        del row["source_references"]
    current_result = run_pipeline(data, current, it_evidence=evidence)
    upgraded_result = run_pipeline(data, previous, it_evidence=evidence)
    assert upgraded_result["risks"] == current_result["risks"]
    assert upgraded_result["uc6_evidence_binding"] == current_result["uc6_evidence_binding"]
    matrix_path = tmp_path / "v1-matrix.json"
    matrix_path.write_text(json.dumps(previous), encoding="utf-8")
    report_json, report_md = tmp_path / "rcm.json", tmp_path / "rcm.md"
    process = cli("rcm_builder.py", "--input", INPUT, "--it-matrix", matrix_path,
                  "--it-evidence", INVENTORY, "--out-json", report_json, "--out-md", report_md)
    assert process.returncode == 0, process.stderr
    result = read_json(report_json)
    assert result["risks"] == current_result["risks"]
    assert result["uc6_evidence_binding"] == current_result["uc6_evidence_binding"]
    assert "training-report-catalog#5" in report_md.read_text(encoding="utf-8")

    previous["it_dependency_matrix"][1]["ipe_details"]["editable_after_export"] = False
    with pytest.raises(UC6EvidenceError, match="does not match"):
        run_pipeline(data, previous, it_evidence=evidence)
