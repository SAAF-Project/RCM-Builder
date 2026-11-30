"""Supplied UC1 identifiers bind risk labels before drafting and UC6 refinement."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/scripts"))

from rcm_builder import run_pipeline, to_markdown_table


def inputs():
    return {
        "processes": [
            {"process_id": key, "process_name": parent, "sub_processes": [
                {"sub_process_id": "S", "sub_process_name": child,
                 "business_objectives": ["Review synthetic entries"]}]}
            for key, parent, child in [("P1", "Ledger", "Ledger review"), ("P2", "Orders", "Order review")]
        ],
        "historical_risks": [
            {"finding_id": key, "process_id": key, "sub_process_id": "S",
             "objective": "Review synthetic entries", "cause": "Manual handoff",
             "event": "A practice entry is missed", "impact": "The training ledger is incomplete"}
            for key in ("P1", "P2")
        ],
    }


def test_parent_scopes_child_labels_and_refinement_preserves_them():
    data = inputs()
    source = copy.deepcopy(data)
    rcm = run_pipeline(data, {})
    assert data == source
    expected = {"P1": ("Ledger", "Ledger review"), "P2": ("Orders", "Order review")}
    seen = set()
    for row in rcm["risks"]:
        stage = row["stage1"]
        assert (stage["process_name"], stage["sub_process_name"]) == expected[stage["process_id"]]
        seen.add(stage["process_id"])
    assert seen == set(expected)


def test_coverage_uses_both_parent_and_child_in_json_and_markdown():
    data = inputs()
    data["historical_risks"] = data["historical_risks"][:1]
    rcm = run_pipeline(data, {})
    coverage = rcm["quality_checks"]["structural_integrity"]
    assert coverage == {"passed": False, "empty_sub_processes": [
        {"process_id": "P2", "process_name": "Orders",
         "sub_process_id": "S", "sub_process_name": "Order review"}]}
    assert "P2/S" in to_markdown_table(rcm)
    assert "Order review" in to_markdown_table(rcm)
    full = run_pipeline(inputs(), {})
    assert full["quality_checks"]["structural_integrity"] == {"passed": True, "empty_sub_processes": []}
    assert "Uncovered UC1" not in to_markdown_table(full)


def test_process_without_child_reference_and_legacy_without_map():
    data = inputs()
    for row in data["historical_risks"]:
        del row["sub_process_id"]
    result = run_pipeline(data, {})
    assert [(row["stage1"]["process_name"], row["stage1"]["sub_process_name"])
            for row in result["risks"] if not row["stage1"].get("uc6_generated")] == [
        ("Ledger", ""), ("Orders", "")]
    del data["processes"]
    data["historical_risks"][0]["process_name"] = "Original local label"
    assert run_pipeline(data, {})["risks"][0]["stage1"]["process_name"] == "Original local label"


def test_legacy_group_can_supply_only_ids_when_uc1_is_present():
    data = inputs()
    row = data.pop("historical_risks")[0]
    data["use_cases"] = [{"id": "UC2", "process_id": "P2", "sub_process_id": "S",
                          "objective": row["objective"], "risks": [{"cause": row["cause"],
                          "event": row["event"], "impact": row["impact"]}]}]
    result = run_pipeline(data, {})
    assert result["risks"][0]["stage1"]["sub_process_name"] == "Order review"


def test_nested_risk_parent_override_does_not_inherit_another_process_label():
    data = inputs()
    row = data.pop("historical_risks")[0]
    row.update(process_id="P2")
    data["historical_risks"] = {"use_cases": [
        {"id": "UC2", "process_id": "P1", "process_name": "Ledger", "sub_process_id": "S",
         "sub_process_name": "Ledger review", "risks": [row]}
    ]}
    stage = run_pipeline(data, {})["risks"][0]["stage1"]
    assert (stage["process_name"], stage["sub_process_name"]) == ("Orders", "Order review")


@pytest.mark.parametrize("case", ["wrong_parent", "wrong_child", "empty_parent", "missing_id_for_child_label",
                                  "parent_name_conflict", "child_name_conflict", "duplicate_parent",
                                  "duplicate_child", "unclear_parent_label", "unclear_child_label"])
def test_unresolvable_input_leaves_previous_files_untouched(case, tmp_path):
    data = inputs()
    row = data["historical_risks"][0]
    if case == "wrong_parent":
        row["process_id"] = "unknown"
    elif case == "wrong_child":
        row["sub_process_id"] = "unknown"
    elif case == "empty_parent":
        row.pop("process_id")
    elif case == "missing_id_for_child_label":
        row.pop("sub_process_id")
        row["sub_process_name"] = "Ledger review"
    elif case == "parent_name_conflict":
        row["process_name"] = "Orders"
    elif case == "child_name_conflict":
        row["sub_process_name"] = "Order review"
    elif case == "duplicate_parent":
        data["processes"].append(copy.deepcopy(data["processes"][0]))
    elif case == "duplicate_child":
        data["processes"][0]["sub_processes"].append(copy.deepcopy(data["processes"][0]["sub_processes"][0]))
    elif case == "unclear_parent_label":
        data["processes"][0]["process_name"] = " "
    elif case == "unclear_child_label":
        data["processes"][0]["sub_processes"][0]["sub_process_name"] = " "
    src = tmp_path / "input.json"
    src.write_text(json.dumps(data))
    previous = [tmp_path / "out.json", tmp_path / "out.md"]
    for output in previous:
        output.write_text("previous fixture")
    run = subprocess.run([sys.executable, "tools/scripts/rcm_builder.py", "--input", str(src),
                          "--it-matrix", "tests/fixtures/sample_it_matrix.json", "--out-json",
                          str(previous[0]), "--out-md", str(previous[1])], cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 2
    assert "UC1" in run.stderr and "no output written" in run.stderr
    assert all(output.read_text() == "previous fixture" for output in previous)

@pytest.mark.parametrize("level", ["group", "risk"])
@pytest.mark.parametrize("field", ["process_name", "sub_process_name"])
@pytest.mark.parametrize("value", [False, 0, None, [], {}])
def test_declared_uc1_labels_must_be_strings(level, field, value):
    from rcm_builder import RiskInputError
    data = inputs()
    risk = data.pop("historical_risks")[0]
    group = {"process_id": "P1", "sub_process_id": "S", "risks": [risk]}
    data["historical_risks"] = [group]
    (risk if level == "risk" else group)[field] = value
    with pytest.raises(RiskInputError, match=field):
        run_pipeline(data, {})


def test_empty_labels_can_resolve_from_the_supplied_map():
    data = inputs()
    for risk in data["historical_risks"]:
        risk.update(process_name="", sub_process_name="")
    stages = [r["stage1"] for r in run_pipeline(data, {})["risks"]]
    assert all(row["process_name"] and row["sub_process_name"] for row in stages)
