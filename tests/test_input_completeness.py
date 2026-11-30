"""Declared risk inputs must not silently discard malformed supplied records."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools/scripts"))
from rcm_builder import RiskInputError, build_draft_rcm, parse_use_cases, run_pipeline


def source():
    return json.loads((ROOT/"tests/fixtures/sample_input.json").read_text())


@pytest.mark.parametrize("bad", [None, "malformed supplied entry", 12, True, []])
def test_mixed_legacy_records_are_rejected_instead_of_discarded(bad):
    data=source();data["use_cases"][0]["risks"].append(bad)
    with pytest.raises(RiskInputError,match="must be an object"):
        build_draft_rcm(data)


@pytest.mark.parametrize("bad", [None, "not an array", {}, 5])
def test_declared_legacy_collections_require_arrays(bad):
    for field in ("use_cases", "risks"):
        data=source()
        if field=="use_cases":data[field]=bad
        else:data["use_cases"][0][field]=bad
        with pytest.raises(RiskInputError,match="must be an array"):
            parse_use_cases(data)


@pytest.mark.parametrize("name", ["incidents","historical_risks","risk_sources","uc2"])
def test_named_risk_collections_reject_wrong_types_and_mixed_entries(name):
    valid=source()["use_cases"][0]["risks"][0]
    for value in (None, "wrong collection type", [valid,"malformed record"]):
        data=source();data[name]=value
        with pytest.raises(RiskInputError):parse_use_cases(data)


@pytest.mark.parametrize("name", ["historical_risks", "custom_source"])
def test_nested_declared_collection_rejects_malformed_records(name):
    valid=source()["use_cases"][0]["risks"][0]
    for value in ([valid,None], "wrong collection type"):
        data=source();data[name]=[{"risks":value}]
        with pytest.raises(RiskInputError):parse_use_cases(data)


def test_unrelated_scalar_list_and_dict_metadata_remains_tolerated():
    baseline=source();data=copy.deepcopy(baseline)
    data.update(notes=["synthetic metadata",12,None], submitted_by="synthetic owner", metadata={"labels":["draft"]})
    assert parse_use_cases(data)==parse_use_cases(baseline)
    first=run_pipeline(baseline,{"it_dependency_matrix":[]});second=run_pipeline(data,{"it_dependency_matrix":[]})
    first.pop("generated_at");second.pop("generated_at")
    assert first==second


@pytest.mark.parametrize("key", ["rows", "items", "records", "custom_source", "it_dependency_matrix"])
@pytest.mark.parametrize("include_supported_source", [False, True])
def test_unknown_top_level_collections_are_not_risk_sources(key, include_supported_source):
    data = source() if include_supported_source else {}
    data[key] = [{"description": "Unapproved synthetic disposition", "incident_id": "D-01"}]
    with pytest.raises(RiskInputError, match=f"unsupported risk input field '{key}'"):
        build_draft_rcm(data)


def test_declared_source_wrappers_still_accept_and_trace_records():
    record = {"description": "Synthetic declared risk", "source_reference": "D-01"}
    data = source()
    data["risk_sources"] = [{"items": [record]}]
    data["metadata"] = {"rows": [record]}
    risks = parse_use_cases(data)
    assert len(risks) == 4
    assert risks[-1]["source_reference"] == "D-01"


@pytest.mark.parametrize("field", ["rows", "findings", "unlabelled_collection"])
def test_legacy_groups_reject_undeclared_sibling_collections(field):
    data = source()
    data["use_cases"][0][field] = [{"description": "Unapproved synthetic disposition"}]
    with pytest.raises(RiskInputError, match=f"unsupported field '{field}'"):
        build_draft_rcm(data)


@pytest.mark.parametrize("payload", [
    {"rows": [{"description": "Unapproved synthetic disposition"}]},
    {"rows": {"description": "Unapproved synthetic disposition"}},
    {"rows": "Unapproved synthetic disposition"},
    {"rows": None},
    {"description": "Unapproved synthetic disposition", "incident_id": "D-01"},
    {"dispositions": {"rows": [{"description": "Unapproved synthetic disposition"}]}},
    {"schema": "uc3-disposition-draft/v1", "dispositions": {"rows": []}},
    {"risk_sources": [{"schema": "uc3-disposition-draft/v1", "items": [
        {"description": "Unapproved synthetic disposition"}]}]},
    {"risk_sources": {"items": [{"schema": "uc3-disposition-draft/v1",
                                "description": "Unapproved synthetic disposition"}]}},
    {"risk_sources": {"items": [{"description": "Declared synthetic risk"}],
                      "rows": [{"description": "Undeclared synthetic disposition"}]}},
    {"risk_sources": [{"items": [{"description": "Declared synthetic risk"}],
                       "custom_collection": {"summary": "Undeclared synthetic disposition"}}]},
])
def test_cli_refuses_disposition_data_before_replacing_output(tmp_path, payload):
    incoming = tmp_path / "input.json"
    incoming.write_text(json.dumps({**source(), **payload}), encoding="utf-8")
    output = tmp_path / "result.json"
    markdown = tmp_path / "result.md"
    output.write_bytes(b"previous reviewed JSON artifact")
    markdown.write_bytes(b"previous reviewed Markdown artifact")
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/scripts/rcm_builder.py"),
         "--input", str(incoming), "--it-matrix", str(ROOT / "tests/fixtures/sample_it_matrix.json"),
         "--out-json", str(output), "--out-md", str(markdown),
         "--schema", str(ROOT / "outputs/schemas/rcm-schema.json")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "incomplete risk input" in result.stderr and "no output written" in result.stderr
    assert "Schema validation: PASSED" not in result.stdout
    assert output.read_bytes() == b"previous reviewed JSON artifact"
    assert markdown.read_bytes() == b"previous reviewed Markdown artifact"


@pytest.mark.parametrize("ambiguous_alias", [False, True])
def test_real_cli_rejects_partial_input_without_touching_existing_artifacts(tmp_path, ambiguous_alias):
    data=source()
    if ambiguous_alias:
        data["historical_risks"]={"risks":[{"description":"First risk"}],
                                  "findings":[{"description":"Second risk"}]}
    else:
        data["use_cases"][0]["risks"].append("malformed supplied risk")
    incoming=tmp_path/"input.json";incoming.write_text(json.dumps(data))
    output=tmp_path/"result.json";markdown=tmp_path/"result.md"
    output.write_bytes(b"previous reviewed JSON artifact");markdown.write_bytes(b"previous reviewed Markdown artifact")
    result=subprocess.run([sys.executable,str(ROOT/"tools/scripts/rcm_builder.py"),
        "--input",str(incoming),"--it-matrix",str(ROOT/"tests/fixtures/sample_it_matrix.json"),
        "--out-json",str(output),"--out-md",str(markdown),"--schema",str(ROOT/"outputs/schemas/rcm-schema.json")],
        capture_output=True,text=True)
    assert result.returncode==2
    assert "incomplete risk input" in result.stderr and "no output written" in result.stderr
    assert "Schema validation: PASSED" not in result.stdout
    assert output.read_bytes()==b"previous reviewed JSON artifact"
    assert markdown.read_bytes()==b"previous reviewed Markdown artifact"


def test_wrong_root_and_use_case_entries_cannot_become_a_partial_result():
    for data in ([],None,{"use_cases":[source()["use_cases"][0],None]}):
        with pytest.raises(RiskInputError):build_draft_rcm(data)


@pytest.mark.parametrize("value", [{"not_risk":"supplied invalid record"}, [{}], [{"note":"supplied record"}], [{"description":"  "}], {"risks":[{}]}])
def test_contentless_declared_records_cannot_disappear_or_create_placeholder_risks(value):
    data=source();data["historical_risks"]=value
    with pytest.raises(RiskInputError,match="no substantive risk content"):
        build_draft_rcm(data)


@pytest.mark.parametrize("value", [[], {"risks":[]}, [{"risks":[]}]])
def test_explicit_empty_named_collections_remain_compatible(value):
    data=source();data["historical_risks"]=value
    assert parse_use_cases(data)==parse_use_cases(source())


def test_named_single_risk_with_supported_text_fields_still_produces_a_record():
    data=source();data["historical_risks"]={"description":"Synthetic historical risk","source_reference":"H-01"}
    risks=parse_use_cases(data)
    assert len(risks)==4 and risks[-1]["source_reference"]=="H-01"


@pytest.mark.parametrize("as_list", [False, True])
@pytest.mark.parametrize("alias", ["findings", "records"])
def test_distinct_simultaneous_named_aliases_fail_instead_of_discarding_records(as_list, alias):
    wrapper={"risks":[{"description":"First supplied risk","source_reference":"A"}],
             alias:[{"description":"Second supplied risk","source_reference":"B"}]}
    data=source();data["historical_risks"]=[wrapper] if as_list else wrapper
    with pytest.raises(RiskInputError,match="ambiguous risk collection aliases"):
        parse_use_cases(data)


@pytest.mark.parametrize("empty_first", [False, True])
def test_empty_alias_cannot_hide_a_supplied_collection(empty_first):
    supplied=[{"description":"Supplied risk"}]
    wrapper={"risks":[] if empty_first else supplied,
             "findings":supplied if empty_first else []}
    data=source();data["historical_risks"]=wrapper
    with pytest.raises(RiskInputError,match="ambiguous risk collection aliases"):
        parse_use_cases(data)


@pytest.mark.parametrize("records", [[], [{"description":"Risk A","source_reference":"A"}],
    [{"description":"Risk A","source_reference":"A"},{"description":"Risk B","source_reference":"B"}]])
def test_identical_aliases_remain_compatible_and_are_processed_once(records):
    data=source();data["historical_risks"]={"risks":records}
    expected=parse_use_cases(data)
    # Object field ordering does not make otherwise identical aliases ambiguous.
    data["historical_risks"]["findings"]=[dict(reversed(list(item.items()))) for item in records]
    assert parse_use_cases(data)==expected
