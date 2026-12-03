import json
import os
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'scripts'))

from rcm_builder import (  # noqa: E402
    build_draft_rcm,
    calculate_preliminary_residual,
    deduplicate_risks,
    draft_control,
    main,
    normalize_risk,
    parse_use_cases,
    run_pipeline,
    score_inherent_risk,
    to_markdown_table,
)


SAMPLE_INPUT = {
    "context": {
        "risk_appetite": {
            "financial_reporting": "Low - Minimal tolerance for misstatement",
            "operational": "Moderate - Acceptable disruption within budget",
            "compliance": "Zero - No tolerance for violations",
            "strategic": "Moderate"
        }
    },
    "processes": [
        {
            "process_id": "PRC-001",
            "process_name": "Revenue Recognition",
            "sub_processes": [
                {
                    "sub_process_id": "SP-001.1",
                    "sub_process_name": "Journal Entry Processing",
                    "business_objectives": [
                        "Ensure revenue is recognized accurately"
                    ]
                }
            ]
        }
    ],
    "use_cases": [
        {
            "id": "UC-01",
            "process_id": "PRC-001",
            "sub_process_id": "SP-001.1",
            "process_name": "Revenue Recognition",
            "sub_process_name": "Journal Entry Processing",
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
            "sub_process_id": "SP-001.1",
            "process_name": "Revenue Recognition",
            "sub_process_name": "Journal Entry Processing",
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

RICH_SOURCE_INPUT = {
    "processes": [
        {
            "process_id": "PRC-100",
            "process_name": "User Access Management",
            "sub_processes": [
                {
                    "sub_process_id": "SP-100.1",
                    "sub_process_name": "Access Provisioning",
                    "business_objectives": [
                        "Ensure only authorized users receive system access"
                    ]
                }
            ]
        }
    ],
    "incidents": [
        {
            "process_id": "PRC-100",
            "process_name": "User Access Management",
            "sub_process_id": "SP-100.1",
            "sub_process_name": "Access Provisioning",
            "objective": "Ensure only authorized users receive system access",
            "incident_id": "INC-2026-041",
            "risk_description": "As a result of weak approval controls, there is a risk that unauthorized privileged access is granted, leading to data breaches.",
            "risk_category": "IT"
        }
    ],
    "fraud_scenarios": [
        {
            "process_id": "PRC-100",
            "process_name": "User Access Management",
            "sub_process_id": "SP-100.1",
            "sub_process_name": "Access Provisioning",
            "objective": "Ensure only authorized users receive system access",
            "finding_id": "FRAUD-12",
            "description": "Approvers collude to provision access without proper review",
            "event": "fraudulent access requests are approved",
            "impact": "sensitive systems can be manipulated for personal gain",
            "risk_category": "Fraud"
        }
    ],
    "regulatory_risks": [
        {
            "process_id": "PRC-100",
            "process_name": "User Access Management",
            "sub_process_id": "SP-100.1",
            "sub_process_name": "Access Provisioning",
            "objective": "Ensure only authorized users receive system access",
            "regulation_reference": "GDPR Art. 32",
            "summary": "Failure to restrict access to personal data",
            "event": "unauthorized users access regulated information",
            "impact": "regulatory penalties and customer harm",
            "risk_category": "Compliance"
        }
    ]
}

IT_MATRIX = {
    "it_dependency_matrix": [
        {
            "control_id": "CTRL-0001",
            "system_name": "ERP General Ledger Module",
            "itgc_dependency_types": ["Access", "Change"],
            "ipe_details": {
                "report_name": "Journal Entry Exception Report",
                "system_generated": True,
                "editable_after_export": False,
                "reconciliation_exists": True,
                "ipe_reliability": "Strong"
            }
        },
        {
            "control_id": "CTRL-0002",
            "system_name": "ERP General Ledger Module",
            "itgc_dependency_types": ["Access", "Change"],
            "ipe_details": {
                "report_name": "Journal Entry Exception Report",
                "system_generated": True,
                "editable_after_export": True,
                "reconciliation_exists": False,
                "ipe_reliability": "Weak"
            }
        }
    ]
}

SCHEMA_PATH = pathlib.Path(__file__).parents[1] / "outputs" / "schemas" / "rcm-schema.json"


def test_parse_use_cases_returns_flat_risk_list_with_traceability():
    risks = parse_use_cases(SAMPLE_INPUT)
    assert len(risks) == 2
    assert risks[0]["source_use_case"] == "UC-01"
    assert risks[0]["risk_source"]
    assert risks[0]["source_reference"]
    assert risks[0]["risk_category"] == "Financial"


def test_parse_use_cases_supports_rich_uc2_to_uc5_collections():
    risks = parse_use_cases(RICH_SOURCE_INPUT)
    assert len(risks) == 3
    assert {risk["risk_category"] for risk in risks} == {"IT", "Fraud", "Compliance"}
    assert any(risk["source_reference"] == "INC-2026-041" for risk in risks)
    assert any("Fraud" in risk["risk_category"] for risk in risks)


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


def test_deduplicate_risks_merges_traceability_metadata():
    risks = [
        normalize_risk({
            "source_use_case": "UC-02",
            "risk_source": "Historical Audit Findings",
            "source_reference": "AUD-1",
            "cause": "Weak approval controls",
            "event": "unauthorized access is granted",
            "impact": "sensitive data is exposed",
            "risk_category": "IT"
        }),
        normalize_risk({
            "source_use_case": "UC-04",
            "risk_source": "Fraud Scenarios",
            "source_reference": "FR-9",
            "cause": "Weak approval controls",
            "event": "unauthorized access is granted",
            "impact": "sensitive data is exposed",
            "risk_category": "Fraud"
        }),
    ]
    deduped = deduplicate_risks(risks, similarity_threshold=0.60)
    assert len(deduped) == 1
    assert deduped[0]["source_use_cases"] == ["UC-02", "UC-04"]
    assert deduped[0]["risk_sources"] == ["Historical Audit Findings", "Fraud Scenarios"]
    assert deduped[0]["source_references"] == ["AUD-1", "FR-9"]


@pytest.mark.parametrize("category", ["Financial", "Operational", "IT", "Compliance", "Fraud"])
def test_draft_control_it_dependent_consistent_with_execution_type(category):
    risk = {
        "stage1": {
            "risk_category": category,
            "process_name": "Access Management",
            "sub_process_name": "Access Provisioning",
            "objective": "Ensure access is approved",
            "event": "unauthorized access is granted"
        }
    }
    control = draft_control(risk, control_index=1)
    assert control["it_dependent"] == (control["execution_type"] in ("IT-Dependent", "Automated"))


def test_draft_control_structure_uses_uc7_terms():
    risk = {
        "stage1": {
            "risk_category": "IT",
            "process_name": "User Access Management",
            "sub_process_name": "Access Provisioning",
            "objective": "Ensure only authorized users receive access",
            "event": "unauthorized access is granted"
        }
    }
    control = draft_control(risk, control_index=1)
    assert control["control_id"] == "CTRL-0001"
    assert control["execution_type"] in ("Manual", "IT-Dependent", "Automated")
    assert control["nature"] in ("Preventive", "Detective")
    assert control["significance"] in ("Key", "Non-Key")
    assert control["control_design_effectiveness"] in ("Strong", "Moderate", "Weak")
    for field in (
        "who", "control_owner", "what", "when", "frequency", "where",
        "how", "why", "evidence", "evidence_type"
    ):
        assert field in control and control[field]


def test_score_inherent_risk():
    assert score_inherent_risk(impact=4, likelihood=3) == 12
    assert score_inherent_risk(impact=5, likelihood=5) == 25
    assert score_inherent_risk(impact=1, likelihood=1) == 1


def test_calculate_preliminary_residual_strong_control():
    residual = calculate_preliminary_residual(inherent_score=20, control_design_effectiveness="Strong")
    assert residual == pytest.approx(8.0)


def test_build_draft_rcm_has_required_uc7_keys():
    result = build_draft_rcm(SAMPLE_INPUT)
    assert result["rcm_version"] == "2.0.0"
    assert "warnings" in result
    assert "quality_checks" in result
    risk = result["risks"][0]
    assert risk["stage1"]["objective_id"] == "OBJ-0001"
    assert risk["stage1"]["risk_sources"]
    assert risk["stage1"]["source_references"]
    assert risk["stage1"]["risk_category"] == "Financial"
    assert len(risk["stage2"]["controls"]) >= 1
    assert risk["stage2"]["inherent_risk_rating"] in ("Low", "Medium", "High")


def test_build_draft_rcm_warns_on_empty_sub_process():
    input_data = {
        "processes": [
            {
                "process_id": "PRC-010",
                "process_name": "Access Management",
                "sub_processes": [
                    {
                        "sub_process_id": "SP-010.1",
                        "sub_process_name": "Provisioning",
                        "business_objectives": ["Ensure access is approved before provisioning"]
                    },
                    {
                        "sub_process_id": "SP-010.2",
                        "sub_process_name": "Termination",
                        "business_objectives": ["Remove access promptly for leavers"]
                    }
                ]
            }
        ],
        "use_cases": [
            {
                "id": "UC-10",
                "process_id": "PRC-010",
                "sub_process_id": "SP-010.1",
                "process_name": "Access Management",
                "sub_process_name": "Provisioning",
                "objective": "Ensure access is approved before provisioning",
                "risks": [
                    {
                        "cause": "Requests are approved outside the workflow",
                        "event": "access is provisioned without authorization",
                        "impact": "unauthorized users gain access to systems",
                        "risk_category": "IT"
                    }
                ]
            }
        ]
    }

    result = build_draft_rcm(input_data)
    assert result["quality_checks"]["structural_integrity"]["passed"] is False
    assert any("SP-010.2 - Termination" in warning for warning in result["warnings"])


def test_build_draft_rcm_flags_unmapped_control_design():
    input_data = {
        "use_cases": [
            {
                "id": "UC-20",
                "process_id": "PRC-020",
                "sub_process_id": "SP-020.1",
                "process_name": "IT Change Management",
                "sub_process_name": "Change Request",
                "objective": "Ensure changes are properly documented",
                "risks": [
                    {
                        "cause": "Emergency changes bypass standard approval workflow",
                        "event": "unapproved changes are deployed to production",
                        "impact": "system instability or security vulnerabilities",
                        "risk_category": "Operational"
                    }
                ]
            }
        ]
    }
    result = build_draft_rcm(input_data)
    assert result["risks"][0]["stage2"]["design_gap_type"] in ("None", "Unmapped")


def test_build_draft_rcm_flags_redundant_control_designs_within_same_objective():
    input_data = {
        "use_cases": [
            {
                "id": "UC-30",
                "process_id": "PRC-030",
                "sub_process_id": "SP-030.1",
                "process_name": "User Access Management",
                "sub_process_name": "Access Provisioning",
                "objective": "Ensure new user access is approved before provisioning",
                "risks": [
                    {
                        "cause": "Approvals are captured outside the access workflow",
                        "event": "access is granted without documented authorization",
                        "impact": "unauthorized users gain access to systems",
                        "risk_category": "IT"
                    },
                    {
                        "cause": "Provisioning requests are copied from outdated onboarding trackers",
                        "event": "accounts are created with excessive permissions",
                        "impact": "users receive inappropriate system access",
                        "risk_category": "IT"
                    }
                ]
            }
        ]
    }
    result = build_draft_rcm(input_data)
    assert result["risks"][1]["stage2"]["design_gap_type"] == "Redundant"


def test_run_pipeline_output_validates_against_schema():
    import jsonschema

    schema = json.loads(SCHEMA_PATH.read_text())
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    jsonschema.validate(result, schema)


def test_run_pipeline_stage3_present_and_uc6_fields_populated():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    risk = result["risks"][0]
    assert "stage3" in risk
    assert risk["stage3"]["final_residual_risk"] <= risk["stage2"]["preliminary_residual_risk"]
    assessment = risk["stage3"]["controls_it_assessment"][0]
    assert assessment["system_name"] == "ERP General Ledger Module"
    assert assessment["report_name"] == "Journal Entry Exception Report"
    assert assessment["ipe_validation_level"] == "Strong"
    assert assessment["control_reliability"] == "Reliable"


def test_run_pipeline_introduces_uc6_risk_when_reliability_is_weak():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    original_risk = result["risks"][1]
    assert original_risk["stage3"]["new_risk_flag"] is True
    assert original_risk["stage3"]["generated_uc6_risk_ids"]
    derived_risks = [risk for risk in result["risks"] if risk["stage1"].get("uc6_generated")]
    assert derived_risks
    assert derived_risks[0]["stage1"]["risk_category"] == "IT"


def test_to_markdown_table_contains_new_uc7_headers():
    result = run_pipeline(SAMPLE_INPUT, IT_MATRIX)
    markdown = to_markdown_table(result)
    assert "| Risk Sources |" in markdown
    assert "| Source References |" in markdown
    assert "| Additional ITGC Control |" in markdown
    assert "RISK-0001" in markdown


@pytest.fixture
def paired_cli(tmp_path):
    root = pathlib.Path(__file__).resolve().parents[1]
    script = root / "tools/scripts/rcm_builder.py"
    fixtures = root / "tests/fixtures"
    report_json, report_md = tmp_path / "report.json", tmp_path / "report.md"
    args = [
        script, "--input", fixtures / "sample_input.json",
        "--it-matrix", fixtures / "sample_it_matrix.json", "--schema", SCHEMA_PATH,
        "--out-json", report_json, "--out-md", report_md,
    ]
    return list(map(str, args)), report_json, report_md


@pytest.mark.parametrize("existing_json", [True, False])
def test_paired_cli_rejects_directory_destination(paired_cli, existing_json):
    args, report_json, report_md = paired_cli
    if existing_json:
        report_json.write_bytes(b"previous JSON")
    report_md.mkdir()
    existing_entry = report_md / "keep.txt"
    existing_entry.write_bytes(b"previous directory contents")

    run = subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True, timeout=30)

    assert report_json.exists() == existing_json
    if existing_json:
        assert report_json.read_bytes() == b"previous JSON"
    assert existing_entry.read_bytes() == b"previous directory contents"
    assert run.returncode == 2 and "RCM output paths must be regular files" in run.stderr
    assert not run.stdout


def test_paired_cli_preserves_outputs_when_second_directory_is_busy(paired_cli):
    args, report_json, report_md = paired_cli
    report_md = report_md.parent / "z-review" / report_md.name
    args[args.index("--out-md") + 1] = str(report_md)
    report_md.parent.mkdir()
    report_json.write_bytes(b"previous JSON")
    report_md.write_bytes(b"previous Markdown")
    command = [sys.executable, "-B", *args]

    sentinel = report_md.parent / ".rcm-export.lock"
    with sentinel.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            refused = subprocess.run(command, capture_output=True, text=True, timeout=30)
            assert refused.returncode == 2, refused.stdout
            assert "could not lock RCM output directory" in refused.stderr
            assert not refused.stdout
            assert report_json.read_bytes() == b"previous JSON"
            assert report_md.read_bytes() == b"previous Markdown"
            assert not list(report_json.parent.glob(".rcm-export-*"))
            assert not list(report_md.parent.glob(".rcm-export-*"))
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    retry = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert retry.returncode == 0, retry.stderr
    result = json.loads(report_json.read_bytes())
    assert result["risks"]
    assert report_md.read_text(encoding="utf-8") == to_markdown_table(result)


def test_paired_cli_rejects_reserved_lock_destination(paired_cli):
    args, report_json, report_md = paired_cli
    sentinel = report_md.parent / ".rcm-export.lock"
    sentinel.touch()
    args[args.index("--out-md") + 1] = str(sentinel)

    run = subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True, timeout=30)

    assert run.returncode == 2
    assert "reserved for the RCM export lock" in run.stderr
    assert sentinel.read_bytes() == b""
    assert not report_json.exists()


@pytest.mark.parametrize("existing_json", [True, False])
def test_paired_cli_rolls_back_second_publication_failure(paired_cli, monkeypatch, capsys, existing_json):
    args, report_json, report_md = paired_cli
    if existing_json:
        report_json.write_bytes(b"previous JSON")
    report_md.write_bytes(b"previous Markdown")
    real_replace = pathlib.Path.replace

    def replace(source, target):
        if source.name == "export" and target == report_md:
            assert json.loads(report_json.read_bytes())["risks"]
            raise OSError("injected second publication failure")
        return real_replace(source, target)

    monkeypatch.setattr(pathlib.Path, "replace", replace)
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code == 2
    output = capsys.readouterr()
    assert "injected second publication failure; previous outputs restored" in output.err
    assert not output.out
    assert report_json.exists() == existing_json
    if existing_json:
        assert report_json.read_bytes() == b"previous JSON"
    assert report_md.read_bytes() == b"previous Markdown"
    assert not list(report_json.parent.glob(".rcm-export-*"))


def test_paired_cli_writes_both_formats_without_workbook_dependency(paired_cli, monkeypatch):
    args, report_json, report_md = paired_cli
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setitem(sys.modules, "rcm_workbook", None)

    main()

    result = json.loads(report_json.read_bytes())
    assert result["risks"]
    assert report_json.read_bytes() == json.dumps(result, indent=2).encode("utf-8")
    assert report_md.read_bytes() == to_markdown_table(result).encode("utf-8")
