"""Verify the published CLI and read its XLSX independently of the writer."""

import json
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest


pytest.importorskip("openpyxl", reason="install requirements-workbook.txt to test XLSX exports")

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "tools/scripts"
FIXTURES = ROOT / "tests/fixtures"
SCHEMA = ROOT / "outputs/schemas/rcm-schema.json"
sys.path.insert(0, str(SCRIPTS))
from rcm_builder import _write_workbook_outputs  # noqa: E402

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
UC8_HEADERS = (
    "Risk ID", "Risk", "Inherent risk rating", "Control ID", "Control", "Control owner",
    "Frequency", "Source references", "Risk category", "Execution type", "Control nature",
    "Evidence type", "Control significance", "Recorded design effectiveness", "IT control reliability",
)


def _cli(script, *args):
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
        check=False, capture_output=True, text=True, cwd=ROOT, timeout=30,
    )


def _rcm(input_path, matrix, outputs, *options):
    json_path, markdown, workbook = outputs
    workbook_flags = ("--out-xlsx", workbook) if workbook is not None else ()
    return _cli(
        "rcm_builder.py", "--input", input_path, "--it-matrix", matrix, "--schema", SCHEMA,
        "--out-json", json_path, "--out-md", markdown, *workbook_flags, *options,
    )


def _json(path):
    return json.loads(path.read_bytes())


def _outputs(folder, name="rcm"):
    return tuple(folder / f"{name}.{extension}" for extension in ("json", "md", "xlsx"))


def _read_book(path):
    """Read inline OOXML text, booleans and numbers without openpyxl."""
    sheets = {}
    with ZipFile(path) as workbook:
        assert not any(token in part for part in workbook.namelist()
                       for token in ("externalLinks", "connections", "embeddings", "vbaProject"))
        for part in workbook.namelist():
            if part.endswith(".rels"):
                assert all(link.get("TargetMode") != "External" for link in ET.fromstring(workbook.read(part)))
        metadata = ET.fromstring(workbook.read("xl/workbook.xml"))
        assert all(name.get("name") == "_xlnm._FilterDatabase"
                   for name in metadata.findall(".//s:definedName", NS))
        relations = {
            entry.attrib["Id"]: entry.attrib["Target"].lstrip("/")
            for entry in ET.fromstring(workbook.read("xl/_rels/workbook.xml.rels"))
        }
        for tab in metadata.findall("s:sheets/s:sheet", NS):
            assert tab.attrib.get("state", "visible") == "visible"
            target = relations[tab.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]]
            sheet = ET.fromstring(workbook.read(target))
            assert not sheet.findall(".//s:f", NS)
            assert not sheet.findall(".//s:hyperlink", NS)
            assert not [item for item in sheet.iter() if item.get("hidden") == "1"]
            rows = []
            for row in sheet.findall("s:sheetData/s:row", NS):
                values = {}
                for cell in row.findall("s:c", NS):
                    column = re.match(r"[A-Z]+", cell.attrib["r"]).group()
                    kind = cell.get("t", "n")
                    assert kind in ("n", "b", "inlineStr")
                    if kind == "inlineStr":
                        value = cell.findtext("s:is/s:t", "", NS)
                    else:
                        text = cell.findtext("s:v", None, NS)
                        value = None if text is None else (text == "1" if kind == "b" else json.loads(text))
                    values[column] = value
                rows.append(values)
            sheets[tab.attrib["name"]] = (sheet, rows)
    return sheets


def _table(rows, header_position=0):
    header = rows[header_position]
    return [{label: row.get(column) for column, label in header.items()} for row in rows[header_position + 1:]]


def _field(pointer, definition):
    value = definition
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def _review_expectation(risk, control, assessment, pointer):
    s1, s2, s3 = risk["stage1"], risk["stage2"], risk["stage3"]
    text = json.dumps
    return {
        "Risk ID": risk["risk_id"], "Control ID": control["control_id"], "Control JSON pointer": pointer,
        "Process ID": s1["process_id"], "Process code": None, "Process": s1["process_name"],
        "Sub-process ID": s1["sub_process_id"], "Sub-process code": None, "Sub-process": s1["sub_process_name"],
        "Objective ID": s1["objective_id"], "Objective": s1["objective"], "Risk": s1["risk_statement"],
        "Risk category": s1["risk_category"], "Cause": s1["cause"], "Event": s1["event"], "Impact": s1["impact"],
        "Source use cases (JSON)": text(s1["source_use_cases"]), "Risk sources (JSON)": text(s1["risk_sources"]),
        "Source references (JSON)": text(s1["source_references"]), "GIAS flags (JSON)": text(s1["gias_compliance"]),
        "Derived from risk ID": s1.get("derived_from_risk_id"), "UC6 generated": s1.get("uc6_generated"),
        "Control": control["description"], "Control owner": control["control_owner"], "Frequency": control["frequency"],
        "Who": control["who"], "What": control["what"], "When": control["when"], "Where": control["where"],
        "How": control["how"], "Why": control["why"], "Evidence": control["evidence"],
        "Evidence type": control["evidence_type"], "Execution type": control["execution_type"],
        "Control nature": control["nature"], "Control significance": control["significance"],
        "Recorded design effectiveness": control["control_design_effectiveness"], "IT dependent": control["it_dependent"],
        "Inherent impact": s2["inherent_impact"], "Inherent likelihood": s2["inherent_likelihood"],
        "Inherent risk score": s2["inherent_risk_score"], "Inherent risk rating": s2["inherent_risk_rating"],
        "Preliminary residual risk": s2["preliminary_residual_risk"], "Preliminary residual rating": s2["preliminary_residual_rating"],
        "Design gap": s2["design_gap"], "Design gap type": s2["design_gap_type"],
        "Design gap description": s2["design_gap_description"], "Risk has IT dependency": s3["has_it_dependency"],
        "System": assessment["system_name"], "Report": assessment["report_name"],
        "ITGC dependencies (JSON)": text(assessment["itgc_dependency_type"]),
        "IPE validation level": assessment["ipe_validation_level"], "IT control reliability": assessment["control_reliability"],
        "Reliability downgraded": assessment["reliability_downgraded"], "Downgrade reason": assessment["downgrade_reason"],
        "Additional ITGC control required": assessment["additional_itgc_control_required"],
        "ITGC control description": assessment["itgc_control_description"],
        "Final residual risk": s3["final_residual_risk"], "Final residual rating": s3["final_residual_rating"],
        "Residual risk change": s3["residual_risk_change"], "New risk flag": s3["new_risk_flag"],
        "New risk description": s3["new_risk_description"], "Generated UC6 risk IDs (JSON)": text(s3["generated_uc6_risk_ids"]),
    }


@pytest.fixture(scope="module")
def bound_input(tmp_path_factory):
    source = FIXTURES / "uc6_training_planning.json"
    evidence = FIXTURES / "uc6_training_inventory.json"
    matrix = tmp_path_factory.mktemp("bound") / "uc6-matrix.json"
    run = _cli("rcm_uc6_matrix.py", source, matrix, "--evidence", evidence)
    assert run.returncode == 0, run.stderr
    return source, matrix, evidence


def test_native_cli_exports_exact_bound_review_and_uc8_rows(bound_input, tmp_path):
    source, matrix, evidence = bound_input
    baseline = (*_outputs(tmp_path, "baseline")[:2], None)
    review = _outputs(tmp_path, "review")
    uc8 = _outputs(tmp_path, "uc8")
    for paths, profile in ((baseline, ()), (review, ()), (uc8, ("--xlsx-layout", "uc8"))):
        run = _rcm(source, matrix, paths, "--it-evidence", evidence, *profile)
        assert run.returncode == 0, run.stderr
        assert baseline[1].read_bytes() == paths[1].read_bytes()
    canonical = _json(baseline[0])
    for workbook_outputs in (review, uc8):
        regenerated = _json(workbook_outputs[0])
        assert {k: v for k, v in regenerated.items() if k != "generated_at"} == {
            k: v for k, v in canonical.items() if k != "generated_at"
        }

    review_sheets = _read_book(review[2])
    assert list(review_sheets) == ["RCM review", "Context"]
    review_xml, review_rows = review_sheets["RCM review"]
    assert review_xml.find("s:sheetViews/s:sheetView/s:pane", NS).get("topLeftCell") == "C3"
    assert review_xml.find("s:autoFilter", NS).get("ref").startswith("A2:")
    uc8_sheets = _read_book(uc8[2])
    assert list(uc8_sheets) == ["RCM"]
    uc8_xml, uc8_rows = uc8_sheets["RCM"]
    assert not uc8_xml.findall(".//s:mergeCell", NS)
    assert tuple(uc8_rows[0].values()) == UC8_HEADERS

    rows = []
    for risk_index, risk in enumerate(canonical["risks"]):
        assessment_by_id = {a["control_id"]: a for a in risk["stage3"]["controls_it_assessment"]}
        for control_index, control in enumerate(risk["stage2"]["controls"]):
            rows.append(_review_expectation(
                risk, control, assessment_by_id[control["control_id"]],
                f"/risks/{risk_index}/stage2/controls/{control_index}",
            ))
    assert len(canonical["risks"]) == 4 and len(rows) == 6
    assert _table(review_rows, 1) == rows
    uc8_expected = [
        {header: ("; ".join(json.loads(row["Source references (JSON)"]))
                  if header == "Source references" else row[header]) for header in UC8_HEADERS}
        for row in rows
    ]
    assert _table(uc8_rows) == uc8_expected
    context_rows = _table(review_sheets["Context"][1])
    assert len(context_rows) > 10
    review_canonical = _json(review[0])
    for row in context_rows:
        expected = _field(row["Canonical JSON pointer"], review_canonical)
        assert row["Value"] == (json.dumps(expected, ensure_ascii=False) if isinstance(expected, (dict, list)) else expected)
    assert "/uc6_evidence_binding/inventory_sha256" in {row["Canonical JSON pointer"] for row in context_rows}


def _small_input(tmp_path, reference, *, process_code="REV-100"):
    data = {
        "processes": [{
            "process_id": "P-LEDGER", "process_name": "Ledger", "process_code": process_code,
            "sub_processes": [{
                "sub_process_id": "S-REV", "sub_process_name": "Review", "sub_process_code": "#REF!",
            }],
        }],
        "use_cases": [{
            "id": "UC2", "process_id": "P-LEDGER", "sub_process_id": "S-REV", "risks": [{
                "cause": "Synthetic workflow has gaps", "event": "a review is missed",
                "impact": "the training record is incomplete", "source_reference": reference,
            }],
        }],
    }
    source = tmp_path / "input.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    return source


def test_explicit_codes_and_formula_like_source_text_are_literal(tmp_path):
    text = "=1+2"
    source = _small_input(tmp_path, text, process_code="  " + text)
    matrix = FIXTURES / "sample_it_matrix.json"
    review, uc8 = _outputs(tmp_path, "review"), _outputs(tmp_path, "uc8")
    for paths, profile in ((review, "review"), (uc8, "uc8")):
        run = _rcm(source, matrix, paths, "--xlsx-layout", profile)
        assert run.returncode == 0, run.stderr
    review_row = _table(_read_book(review[2])["RCM review"][1], 1)[0]
    assert review_row["Process ID"] == "P-LEDGER" and review_row["Process code"] == "  " + text
    assert review_row["Sub-process ID"] == "S-REV" and review_row["Sub-process code"] == "#REF!"
    assert json.loads(review_row["Source references (JSON)"]) == [text]
    assert _table(_read_book(uc8[2])["RCM"][1])[0]["Source references"] == text


@pytest.mark.parametrize(("reference", "error"), [
    ("source;section", "semicolon-containing source references"),
    (" source ", "padded or semicolon-containing source references"),
    ("   ", "empty, padded or semicolon-containing source references"),
    ("source\rsection", "text Excel cannot represent"),
    ("source\r\nsection", "text Excel cannot represent"),
    ("source_x0041_section", "text Excel cannot represent"),
])
def test_review_preserves_source_refs_uc8_cannot_represent(tmp_path, reference, error):
    source = _small_input(tmp_path, reference)
    matrix = FIXTURES / "sample_it_matrix.json"
    outputs = _outputs(tmp_path)
    run = _rcm(source, matrix, outputs)
    assert run.returncode == 0, run.stderr
    assert json.loads(_table(_read_book(outputs[2])["RCM review"][1], 1)[0]["Source references (JSON)"]) == [reference]
    before = [path.read_bytes() for path in outputs]
    run = _rcm(source, matrix, outputs, "--xlsx-layout", "uc8")
    assert run.returncode == 2 and error in run.stderr and "no output written" in run.stderr
    assert [path.read_bytes() for path in outputs] == before


@pytest.mark.parametrize(("code", "error"), [
    ("A\x01B", "text Excel cannot represent"),
    ("A\rB", "text Excel cannot represent"),
    ("A\r\nB", "text Excel cannot represent"),
    ("code_x0041_B", "text Excel cannot represent"),
    ("😀" * 16_384, "exceeds Excel's text cell limit"),
    (101, "explicit UC1 process_code must be non-empty text"),
])
def test_invalid_workbook_text_leaves_existing_artifacts_intact(tmp_path, code, error):
    source = _small_input(tmp_path, "SOURCE-1", process_code=code)
    outputs = _outputs(tmp_path)
    for path in outputs:
        path.write_bytes(b"existing artifact")
    run = _rcm(source, FIXTURES / "sample_it_matrix.json", outputs)
    assert run.returncode == 2 and error in run.stderr and "no output written" in run.stderr
    assert all(path.read_bytes() == b"existing artifact" for path in outputs)


@pytest.mark.parametrize("kind", ["output", "input-symlink", "matrix-hardlink", "schema-symlink", "parent"])
def test_aliases_are_rejected_before_publication(tmp_path, kind):
    source = _small_input(tmp_path, "SOURCE-1")
    matrix = tmp_path / "matrix.json"
    matrix.write_bytes((FIXTURES / "sample_it_matrix.json").read_bytes())
    json_path, markdown, workbook = _outputs(tmp_path)
    json_path.write_bytes(b"existing JSON")
    markdown.write_bytes(b"existing Markdown")
    if kind == "output":
        workbook.write_bytes(b"existing workbook")
        markdown = workbook
    elif kind == "input-symlink":
        workbook.symlink_to(source)
    elif kind == "matrix-hardlink":
        workbook.hardlink_to(matrix)
    elif kind == "schema-symlink":
        workbook.symlink_to(SCHEMA)
    elif kind == "parent":
        workbook = tmp_path / "future.xlsx"
        markdown = workbook / "nested.md"
        assert not workbook.exists()
    before = {path: path.read_bytes() for path in (source, matrix, SCHEMA, json_path, markdown, workbook) if path.exists()}
    run = _rcm(source, matrix, (json_path, markdown, workbook))
    assert run.returncode == 2 and "no output written" in run.stderr
    assert all(path.read_bytes() == value for path, value in before.items())
    assert not any(path.exists() for path in (markdown, workbook) if path not in before)


def test_invalid_bound_source_protects_existing_outputs_and_new_path(bound_input, tmp_path):
    source, matrix, evidence = bound_input
    bad_evidence = tmp_path / "bad-inventory.json"
    changed = _json(evidence)
    changed["draft_sha256"] = "0" * 64
    bad_evidence.write_text(json.dumps(changed), encoding="utf-8")
    json_path, markdown, workbook = _outputs(tmp_path)
    json_path.write_bytes(b"old JSON")
    markdown.write_bytes(b"old Markdown")
    for existing in (False, True):
        if existing:
            workbook.write_bytes(b"old workbook")
        run = _rcm(source, matrix, (json_path, markdown, workbook), "--it-evidence", bad_evidence)
        assert run.returncode == 2 and "no output written" in run.stderr
        assert json_path.read_bytes() == b"old JSON" and markdown.read_bytes() == b"old Markdown"
        assert workbook.exists() == existing
        if existing:
            assert workbook.read_bytes() == b"old workbook"


@pytest.mark.parametrize(("prior_json", "prior_md", "prior_xlsx"), [
    (True, True, True), (False, True, False), (True, False, True),
])
def test_second_replace_failure_restores_prior_generation(tmp_path, monkeypatch, prior_json, prior_md, prior_xlsx):
    outputs = _outputs(tmp_path)
    baselines = (prior_json, prior_md, prior_xlsx)
    for path, existing in zip(outputs, baselines, strict=True):
        if existing:
            path.write_bytes(b"previous artifact")
    real_replace = Path.replace

    def replace(source, target):
        if source.name == "export" and target == outputs[1]:
            raise OSError("injected second publication failure")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(OSError, match="previous outputs restored"):
        _write_workbook_outputs(outputs, (b"new JSON", b"new Markdown", b"new workbook"))

    for path, existing in zip(outputs, baselines, strict=True):
        assert path.exists() == existing
        if existing:
            assert path.read_bytes() == b"previous artifact"
    assert not list(tmp_path.glob(".rcm-export-*"))


def test_case_alias_between_new_outputs_rolls_back_on_case_insensitive_filesystems(tmp_path):
    probe = tmp_path / "CaSe-PrObE"
    probe.touch()
    if not probe.with_name(probe.name.lower()).exists():
        pytest.skip("filesystem paths are case-sensitive")
    probe.unlink()
    paths = (tmp_path / "rcm.json", tmp_path / "RCM.xlsx", tmp_path / "rcm.xlsx")
    with pytest.raises(OSError, match="previous outputs restored"):
        _write_workbook_outputs(paths, (b"new JSON", b"new Markdown", b"new workbook"))
    assert not any(path.exists() for path in paths)
