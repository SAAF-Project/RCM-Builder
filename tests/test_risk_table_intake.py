"""Exercise the normal table → RCM JSON → UC6/RCM command-line route."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'tools/scripts'
FIXTURES = ROOT / 'tests/fixtures'
HEADER = ('use_case', 'source_reference', 'process_id', 'sub_process_id', 'objective',
          'cause', 'event', 'impact', 'risk_category')


def row(values):
    return '| ' + ' | '.join(values) + ' |'


def run(script, *arguments):
    return subprocess.run([sys.executable, '-B', str(SCRIPTS / script), *map(str, arguments)], cwd=ROOT,
                          capture_output=True, text=True, timeout=30)


@pytest.fixture
def inputs(tmp_path):
    planning = json.loads((FIXTURES / 'uc6_training_planning.json').read_bytes())
    uc1 = tmp_path / 'uc1.json'
    uc1.write_text(json.dumps({'processes': planning['processes']}))
    body = []
    for case in planning['use_cases']:
        risk, = case['risks']
        values = {**case, **risk, 'use_case': case['id']}
        body.append(row(values[key] for key in HEADER))
    return uc1, [row(HEADER), row(['---'] * len(HEADER)), *body]


def converter(table, uc1, converted):
    return run('rcm_risk_table.py', '--table', table, '--uc1', uc1, '--out', converted)


def test_converted_risks_reach_bound_uc6_and_native_final_rcm(tmp_path, inputs):
    uc1, lines = inputs
    table = tmp_path / 'reviewed-risks.md'
    table.write_bytes(('\n' + '\r\n'.join(lines) + '\r\n').encode())
    converted = tmp_path / 'approved-input.json'
    process = converter(table, uc1, converted)
    assert process.returncode == 0, process.stderr
    converted_data = json.loads(converted.read_bytes())
    assert converted_data['metadata']['source_sha256'] == sha256(table.read_bytes()).hexdigest()
    sources = converted_data['metadata']['source_rows']
    assert [item['line'] for item in sources] == [4, 5, 6]
    assert [item['source_reference'] for item in sources] == ['FIND-001', 'INC-017', 'TRAINING-SECTION-3']
    assert [item['id'] for item in converted_data['use_cases']] == ['UC2', 'UC3', 'UC5']
    assert converted.stat().st_mode & 0o777 == 0o600

    scope_file = tmp_path / 'scope.json'
    process = run('rcm_uc6_matrix.py', converted, scope_file)
    assert process.returncode == 0, process.stderr
    scope = json.loads(scope_file.read_bytes())
    old_training_evidence = json.loads((FIXTURES / 'uc6_training_inventory.json').read_bytes())
    assert old_training_evidence['draft_sha256'] != scope['draft_sha256']
    rejected = tmp_path / 'old-evidence-matrix.json'
    process = run('rcm_uc6_matrix.py', converted, rejected, '--evidence', FIXTURES / 'uc6_training_inventory.json')
    assert process.returncode == 2 and 'different RCM draft' in process.stderr and not rejected.exists()
    # The test reviewer chooses the synthetic inventory again for the actual new draft.
    old_training_evidence['draft_sha256'] = scope['draft_sha256']
    evidence = tmp_path / 'reviewed-training-evidence.json'
    evidence.write_text(json.dumps(old_training_evidence))
    matrix = tmp_path / 'matrix.json'
    process = run('rcm_uc6_matrix.py', converted, matrix, '--evidence', evidence)
    assert process.returncode == 0, process.stderr
    output = tmp_path / 'rcm.json'
    process = run('rcm_builder.py', '--input', converted, '--it-matrix', matrix, '--it-evidence', evidence,
                  '--out-json', output, '--out-md', tmp_path / 'rcm.md')
    assert process.returncode == 0, process.stderr
    result = json.loads(output.read_bytes())
    first, second = [risk['stage1'] for risk in result['risks'] if not risk['stage1'].get('uc6_generated')]
    assert first['source_references'] == ['FIND-001', 'INC-017']
    assert first['source_use_cases'] == ['UC2', 'UC3']
    assert first['process_name'] == 'Training ledger' and first['objective_id'] == 'OBJ-1001'
    assert second['source_references'] == ['TRAINING-SECTION-3'] and second['objective_id'] == 'OBJ-1002'
    assert result['uc6_evidence_binding']['draft_sha256'] == scope['draft_sha256']


@pytest.mark.parametrize(('replacement', 'message'), [
    (lambda lines: lines[1:], 'header differs'),
    (lambda lines: [*lines[:2], '', *lines[2:]], 'exactly one contiguous risk table'),
    (lambda lines: [*lines[:2], lines[2].replace('Review the approval records', 'invented objective'), *lines[3:]], 'objective do not match'),
    (lambda lines: [*lines[:2], lines[2].replace('Operational', 'Unknown'), *lines[3:]], 'unsupported use case or risk category'),
    (lambda lines: [*lines, lines[2]], 'duplicate risk source occurrence'),
    (lambda lines: [*lines, 'Unstructured prose outside the reviewed table'], 'expected a complete pipe-delimited table row'),
])
def test_unreadable_or_unbound_rows_publish_no_partial_input(tmp_path, inputs, replacement, message):
    uc1, lines = inputs
    table = tmp_path / 'reviewed.txt'
    table.write_text('\n'.join(replacement(lines)))
    converted = tmp_path / 'approved-input.json'
    process = converter(table, uc1, converted)
    assert process.returncode == 2 and message in process.stderr
    assert not converted.exists()


def test_same_reference_keeps_two_objectives_through_normal_cli(tmp_path, inputs):
    uc1, lines = inputs
    source = json.loads(uc1.read_bytes())
    second_objective = "Record separate sign-off for the reviewed ledger"
    source["processes"][0]["sub_processes"][0]["business_objectives"].append({
        "objective_id": "OBJ-1999", "objective_description": second_objective,
    })
    uc1.write_text(json.dumps(source))
    table = tmp_path / "two-reviewed-rows.md"
    first_row = lines[2]
    second_row = first_row.replace("Review the approval records", second_objective)
    table.write_text("\n".join([*lines[:2], first_row, second_row]))

    converted = tmp_path / "approved-input.json"
    result = converter(table, uc1, converted)
    assert result.returncode == 0, result.stderr
    payload = json.loads(converted.read_bytes())
    assert payload["metadata"]["source_sha256"] == sha256(table.read_bytes()).hexdigest()
    assert [(entry["line"], entry["source_reference"], entry["objective_id"])
            for entry in payload["metadata"]["source_rows"]] == [
        (3, "FIND-001", "OBJ-1001"), (4, "FIND-001", "OBJ-1999"),
    ]

    empty_matrix = tmp_path / "empty-it-matrix.json"
    empty_matrix.write_text(json.dumps({"it_dependency_matrix": []}))
    output = tmp_path / "rcm.json"
    result = run("rcm_builder.py", "--input", converted, "--it-matrix", empty_matrix,
                 "--out-json", output, "--out-md", tmp_path / "rcm.md")
    assert result.returncode == 0, result.stderr
    risks = [risk for risk in json.loads(output.read_bytes())["risks"]
             if not risk["stage1"].get("uc6_generated")]
    assert len({risk["risk_id"] for risk in risks}) == len(risks) == 2
    assert {risk["stage1"]["objective_id"] for risk in risks} == {"OBJ-1001", "OBJ-1999"}
    assert all(risk["stage1"]["source_references"] == ["FIND-001"] for risk in risks)


def test_existing_conversion_is_preserved_and_text_objectives_are_supported(tmp_path, inputs):
    uc1, lines = inputs
    map_data = json.loads(uc1.read_bytes())
    child = map_data['processes'][0]['sub_processes'][0]
    child['business_objectives'] = [item['objective_description'] for item in child['business_objectives']]
    uc1.write_text(json.dumps(map_data))
    table = tmp_path / 'reviewed.txt'
    table.write_text('\n'.join(lines))
    converted = tmp_path / 'approved-input.json'
    first = converter(table, uc1, converted)
    assert first.returncode == 0, first.stderr
    original = converted.read_bytes()
    again = converter(table, uc1, converted)
    assert again.returncode == 2
    assert converted.read_bytes() == original


def test_ambiguous_uc1_objective_does_not_publish_input(tmp_path, inputs):
    uc1, lines = inputs
    map_data = json.loads(uc1.read_bytes())
    objectives = map_data['processes'][0]['sub_processes'][0]['business_objectives']
    objectives.append({**objectives[0], 'objective_id': 'OBJ-AMBIGUOUS'})
    uc1.write_text(json.dumps(map_data))
    table = tmp_path / 'reviewed.txt'
    table.write_text('\n'.join(lines))
    converted = tmp_path / 'approved-input.json'
    process = converter(table, uc1, converted)
    assert process.returncode == 2 and 'UC1 objective description is ambiguous' in process.stderr
    assert not converted.exists()


@pytest.mark.parametrize(('replacement', 'message'), [
    (17, 'business_objectives entries must be text or objects'),
    ({'objective_id': 71, 'objective_description': 'Review the approval records'}, 'objective_id must be a non-empty string'),
    ({'objective_description': '  '}, 'objective description must be a non-empty string'),
])
def test_invalid_uc1_objectives_fail_before_existing_output_is_opened(tmp_path, inputs, replacement, message):
    uc1, lines = inputs
    map_data = json.loads(uc1.read_bytes())
    map_data['processes'][0]['sub_processes'][0]['business_objectives'][0] = replacement
    uc1.write_text(json.dumps(map_data))
    table = tmp_path / 'reviewed.txt'
    table.write_text('\n'.join(lines))
    converted = tmp_path / 'approved-input.json'
    converted.write_bytes(b'prior reviewed version')
    process = converter(table, uc1, converted)
    assert process.returncode == 2 and message in process.stderr
    assert converted.read_bytes() == b'prior reviewed version'


def test_invalid_risk_appetite_stops_before_publishing_rcm_input(tmp_path, inputs):
    uc1, lines = inputs
    map_data = json.loads(uc1.read_bytes())
    map_data['context'] = {'risk_appetite': None}
    uc1.write_text(json.dumps(map_data))
    table = tmp_path / 'reviewed.txt'
    table.write_text('\n'.join(lines))
    converted = tmp_path / 'approved-input.json'
    process = converter(table, uc1, converted)
    assert process.returncode == 2 and 'risk_appetite must be an object' in process.stderr
    assert not converted.exists()
