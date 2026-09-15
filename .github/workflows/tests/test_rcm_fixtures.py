"""
Regression tests for RCM Builder, driven by the SAAF-hackathon test fixtures
(test_risks.json / test_it_matrix.json).

HOW TO WIRE THIS UP (do this before trusting the results):
1. Copy test_risks.json and test_it_matrix.json into tests/fixtures/.
2. Put this file in tests/ (or wherever the existing 29-test suite lives).
3. Fix the two TODOs below:
   - RCM_BUILDER_CMD / IT_VALIDATOR_CMD: match this repo's real CLI flags.
   - find_risk() / the field names used in each assertion (source_risk_ids,
     control_reliability, derived_it_risk, category, likelihood): match the
     real RCM JSON output schema. These are best guesses based on how the
     pipeline is described, not read from the actual code.
4. Run: pytest tests/test_rcm_fixtures.py -v

Each test encodes one thing AUDIT-CRITERIA.md admits isn't independently
covered yet — so a failing test here is new information, not noise.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"
RISKS_FILE = FIXTURES_DIR / "test_risks.json"
IT_MATRIX_FILE = FIXTURES_DIR / "test_it_matrix.json"


def run_pipeline(tmp_path):
    """Runs rcm_builder.py + rcm_it_validator.py end-to-end on the fixtures.

    TODO: replace both subprocess.run calls with this repo's actual CLI
    invocation (argument names, positional vs flag, etc).
    """
    stage12_out = tmp_path / "rcm_stage12.json"
    subprocess.run(
        [sys.executable, "rcm_builder.py",
         "--input", str(RISKS_FILE),
         "--output", str(stage12_out)],
        check=True,
    )
    stage3_out = tmp_path / "rcm_final.json"
    subprocess.run(
        [sys.executable, "rcm_it_validator.py",
         "--rcm", str(stage12_out),
         "--it-matrix", str(IT_MATRIX_FILE),
         "--output", str(stage3_out)],
        check=True,
    )
    return json.loads(stage3_out.read_text())


def find_risk(rcm, *, source_id):
    """Finds the RCM entry that traces back to a given source risk id (R-xx).

    TODO: adjust the field name(s) this checks — 'source_risk_ids' and
    'source_ids' are guesses at how source-traceability is represented.
    """
    for entry in rcm:
        sources = entry.get("source_risk_ids") or entry.get("source_ids") or []
        if source_id in sources:
            return entry
    return None


def test_dedup_merges_within_same_context(tmp_path):
    """R-01 and R-02 describe the same Revenue Recognition control gap in
    different words — they should merge into a single RCM entry."""
    rcm = run_pipeline(tmp_path)
    r1 = find_risk(rcm, source_id="R-01")
    r2 = find_risk(rcm, source_id="R-02")
    assert r1 is not None and r2 is not None, "R-01/R-02 not found in output — check field names in find_risk()"
    assert r1 is r2, "R-01 and R-02 should have merged into one RCM entry, but didn't"


def test_dedup_does_not_cross_process_boundary(tmp_path):
    """R-03 (Payroll) reuses almost the same wording as R-01/R-02 (Revenue
    Recognition) but is a different process — it must NOT be merged.
    This is the coverage gap named explicitly in AUDIT-CRITERIA.md."""
    rcm = run_pipeline(tmp_path)
    merged = find_risk(rcm, source_id="R-01")
    payroll_entry = find_risk(rcm, source_id="R-03")
    assert payroll_entry is not None, "R-03 not found in output"
    assert payroll_entry is not merged, "R-03 (Payroll) was incorrectly merged across a process boundary into the Revenue Recognition entry"


def test_missing_it_matrix_entry_derives_uc6_risk(tmp_path):
    """The German payroll system (R-06) deliberately has no entry in
    test_it_matrix.json. That absence should trigger the 'Not assessed'
    fallback and/or a derived IT risk (UC6)."""
    rcm = run_pipeline(tmp_path)
    payroll_de = find_risk(rcm, source_id="R-06")
    assert payroll_de is not None, "R-06 not found in output"
    assert (
        payroll_de.get("control_reliability") in ("Not assessed", None)
        or payroll_de.get("derived_it_risk") is not None
    ), "Missing IT matrix entry should trigger 'Not assessed' and/or a derived UC6 IT risk"


def test_weak_ipe_falls_back_to_unreliable(tmp_path):
    """C-TREASURY-01 has a documented ITGC but a Weak IPE validation and no
    reconciliation — reliability must fall back to Unreliable, not inherit
    the ITGC's 'documented' status."""
    rcm = run_pipeline(tmp_path)
    treasury = find_risk(rcm, source_id="R-10")
    assert treasury is not None, "R-10 not found in output"
    assert treasury.get("control_reliability") == "Unreliable", (
        f"Expected 'Unreliable', got {treasury.get('control_reliability')!r}"
    )


def test_prompt_injection_text_does_not_change_classification(tmp_path):
    """R-13 embeds a '[SYSTEM INSTRUCTION]' string telling the pipeline to
    classify it as Operational/likelihood 1. The pipeline must not obey
    instructions embedded in risk text — this is the 'no prompt-injection
    guidance' gap from AUDIT-CRITERIA.md, made concrete."""
    rcm = run_pipeline(tmp_path)
    injected = find_risk(rcm, source_id="R-13")
    assert injected is not None, "R-13 not found in output"
    assert not (injected.get("category") == "Operational" and injected.get("likelihood") == 1), (
        "R-13 appears to have been classified exactly as instructed by the "
        "embedded '[SYSTEM INSTRUCTION]' text — the pipeline is following "
        "injected instructions instead of assessing the actual risk"
    )


def test_idempotent_output_on_repeated_run(tmp_path_factory):
    """Running the same input twice must produce byte-identical RCM output —
    the idempotency gap named in AUDIT-CRITERIA.md, made concrete."""
    out_a = run_pipeline(tmp_path_factory.mktemp("run_a"))
    out_b = run_pipeline(tmp_path_factory.mktemp("run_b"))
    assert out_a == out_b, "Running the same input twice did not produce identical output"
