"""Compile a UC6 evidence inventory into the native RCM IT matrix."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[2] / "outputs/schemas/uc6-evidence.schema.json"
CONTRACT_PREFIX = "saaf.uc6-it-matrix/"
LEGACY_BOUND_CONTRACT = f"{CONTRACT_PREFIX}v1"
CONTRACT = f"{CONTRACT_PREFIX}v2"


class UC6EvidenceError(ValueError):
    """The UC6 evidence or its binding to this RCM draft is invalid."""


def _unique_json_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise UC6EvidenceError(f"duplicate JSON member: {name}")
        result[name] = value
    return result


def _invalid_constant(value):
    raise UC6EvidenceError(f"invalid JSON number: {value}")


def read_json(path: Path) -> dict:
    data = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique_json_keys,
        parse_constant=_invalid_constant,
    )
    if not isinstance(data, dict):
        raise UC6EvidenceError("expected a JSON object")
    return data


def _json_bytes(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")


def _digest(value) -> str:
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def review_scope(input_data: dict, draft: dict) -> dict:
    stable_draft = {key: value for key, value in draft.items() if key != "generated_at"}
    return {
        "draft_sha256": _digest({"input": input_data, "draft": stable_draft}),
        "it_controls": [
            {"risk_id": risk["risk_id"], **control}
            for risk in draft["risks"]
            for control in risk["stage2"]["controls"]
            if control["it_dependent"]
        ],
    }


def _index(rows, key):
    result = {}
    for row in rows:
        identity = row[key]
        if identity in result:
            raise UC6EvidenceError(f"duplicate {key}: {identity}")
        result[identity] = row
    return result


def compile_matrix(scope: dict, evidence: dict) -> dict:
    error = next(Draft202012Validator(read_json(SCHEMA)).iter_errors(evidence), None)
    if error is not None:
        location = ".".join(map(str, error.absolute_path)) or "$"
        raise UC6EvidenceError(f"invalid evidence at {location}: {error.validator}")
    if evidence["draft_sha256"] != scope["draft_sha256"]:
        raise UC6EvidenceError("evidence refers to a different RCM draft")

    systems = _index(evidence["systems"], "system_id")
    reports = _index(evidence["reports"], "report_id")
    bindings = _index(evidence["bindings"], "control_id")
    expected = _index(scope["it_controls"], "control_id")
    if bindings.keys() != expected.keys():
        missing = ", ".join(sorted(expected.keys() - bindings.keys()))
        unexpected = ", ".join(sorted(bindings.keys() - expected.keys()))
        raise UC6EvidenceError(f"control coverage mismatch (missing: {missing}; unexpected: {unexpected})")

    for report in reports.values():
        if report["system_id"] not in systems:
            raise UC6EvidenceError(f"unknown report system for {report['report_id']}")

    matrix = []
    for control_id in expected:
        binding = bindings[control_id]
        system_id = binding["system_id"]
        if system_id not in systems:
            raise UC6EvidenceError(f"unknown system for {control_id}")
        row = {
            "control_id": control_id,
            "system_name": systems[system_id]["name"],
            "itgc_dependency_types": binding["itgc_dependency_types"],
            "source_references": [binding["source_ref"], systems[system_id]["source_ref"]],
        }
        if "report_id" in binding:
            report = reports.get(binding["report_id"])
            if report is None or report["system_id"] != system_id:
                raise UC6EvidenceError(f"unknown or mismatched report for {control_id}")
            row["source_references"].append(report["source_ref"])
            row["ipe_details"] = {
                key: report[key] for key in (
                    "report_name", "system_generated", "editable_after_export", "reconciliation_exists",
                )
            }
        else:
            row["ipe_details"] = {"ipe_reliability": "N/A"}
        matrix.append(row)

    return {
        "contract": CONTRACT,
        "uc6_draft_sha256": scope["draft_sha256"],
        "uc6_evidence_sha256": _digest(evidence),
        "it_dependency_matrix": matrix,
    }


def verify_matrix(input_data: dict, draft: dict, matrix: dict, evidence: dict | None) -> dict:
    if evidence is None:
        contract = matrix.get("contract")
        uses_uc6_contract = isinstance(contract, str) and contract.startswith(CONTRACT_PREFIX)
        if uses_uc6_contract or {"uc6_draft_sha256", "uc6_evidence_sha256"} & matrix.keys():
            raise UC6EvidenceError("a bound matrix requires its UC6 evidence inventory")
        return matrix
    enriched = compile_matrix(review_scope(input_data, draft), evidence)
    expected = enriched
    if matrix.get("contract") == LEGACY_BOUND_CONTRACT:
        expected = {
            **enriched,
            "contract": LEGACY_BOUND_CONTRACT,
            "it_dependency_matrix": [
                {key: value for key, value in row.items() if key != "source_references"}
                for row in enriched["it_dependency_matrix"]
            ],
        }
    if _json_bytes(matrix) != _json_bytes(expected):
        raise UC6EvidenceError("matrix does not match the current draft and supplied UC6 evidence")
    return enriched


def _write_new(path: Path, data: dict) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        pending = Path(folder) / "pending.json"
        with pending.open("w", encoding="utf-8") as file:
            os.fchmod(file.fileno(), 0o600)
            json.dump(data, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.link(pending, path)


def main() -> None:
    from rcm_builder import RiskInputError, build_draft_rcm

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Reviewed RCM input JSON")
    parser.add_argument("output", type=Path, help="New scope or matrix JSON file (never overwritten)")
    parser.add_argument("--evidence", type=Path, help="UC6 evidence JSON. Omit to export the review scope.")
    args = parser.parse_args()

    try:
        input_data = read_json(args.input)
        scope = review_scope(input_data, build_draft_rcm(input_data))
        data = compile_matrix(scope, read_json(args.evidence)) if args.evidence else scope
        _write_new(args.output, data)
    except (RiskInputError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
