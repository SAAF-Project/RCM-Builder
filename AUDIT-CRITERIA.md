# `AUDIT-CRITERIA.md` — RCM Builder

> The README says *what the agent does and how to run it*; this document says *what the agent must be judged against as an auditee* — its control objectives, testable acceptance criteria, and known limits.
>
> SAAF standard (A2 — Audit Criteria & Controls track). A1 stress-test teams verify RCM Builder against exactly the acceptance criteria below. Findings, where the pipeline produces them, conform to `outputs/schemas/finding-schema.json` in the main SAAF-Project repo; frameworks are drawn from `docs/reference/domains-and-frameworks.md`.

---

## Metadata

| Field | Value |
|---|---|
| **Agent** | RCM Builder |
| **Repository** | https://github.com/SAAF-Project/RCM-Builder |
| **Maintainer(s)** | Owner acceptance and replacement pending; contributions retained from PR #3/#7 |
| **Last reviewed** | 2026-11-23 (offline evidence update; owner acceptance pending) |
| **Status** | Proposed acceptance criteria; scoped test evidence below |

## 1. What the agent does

RCM Builder is a deterministic, three-stage Python pipeline — **no LLM in the scoring or control-design path**. It ingests raw audit risk data (UC2–UC5 collections: historical findings, incidents, fraud scenarios, regulatory risks) and a separate IT dependency matrix, and produces a Risk Control Matrix: risks normalized into Cause→Event→Impact form, mitigating controls drafted per risk, inherent and residual risk scored, and control reliability validated against IT General Controls (ITGC) and IPE (Information Produced by the Entity) evidence. Output is JSON (schema-validated) and Markdown, feeding the downstream Audit Work Program Agent (UC8). A separate prompt (`prompts/audit-use-cases/rcm-builder-agent.md`) documents the same logic for LLM-assisted use, but the shipped pipeline (`tools/scripts/rcm_builder.py`, `rcm_it_validator.py`) is pure rule-based code.

## 2. Control objectives & framework mapping (5)

| Control objective | Framework + clause/area | Why relevant |
|---|---|---|
| **CO-1 — Risk statements are complete and evidence-based, never fabricated.** The pipeline must refuse to synthesize a risk statement when the source item carries no risk content, rather than inventing one. | IIA Standards (sufficiency of evidence, Std. 13.3) | Auditors rely on the RCM as a record of what was actually reported, not model-generated content. A silently invented risk undermines the whole matrix. |
| **CO-2 — Deduplication preserves full source traceability.** Merging semantically overlapping risks (fuzzy match ≥65%, same process context and stated business objective) must preserve every contributing source reference. | COSO ERM (risk identification & aggregation) / IIA Std. 2320 | An auditor tracing a control back to its origin (an incident ticket, a regulation) must be able to reconstruct every source that fed a merged risk. |
| **CO-3 — No orphan risks: every risk carries at least one mapped control.** Risks with zero controls must be explicitly flagged as a design gap, not silently included or dropped. | COSO 2013 Internal Control — Integrated Framework (control activities) / IIA Std. 2201 | An unmitigated risk hidden inside a "complete-looking" matrix is worse than one flagged as a gap — it gives false assurance. |
| **CO-4 — Control reliability never exceeds what IT evidence supports.** Reliability must downgrade to *Unreliable* when IPE validation is Weak/None, and to *Not Assessed* when no IT dependency matrix entry exists for an IT-dependent control — never silently default to a favorable rating. | COBIT (ITGC domains: Access, Change, Operations) / SOx ICFR & ISAE 3402 (IPE reliability) | Placing reliance on a control whose underlying system or report was never validated is a classic overstatement-of-assurance failure mode in IT-dependent controls testing. |
| **CO-5 — Scoring is deterministic and reproducible.** Given identical input and IT matrix, inherent risk, residual risk, and control reliability must be bit-for-bit identical across runs — no randomness, no model variance. | EU AI Act Art. 13 (transparency) / IIA Std. 13.3 (reliable evidence) | An audit workpaper that can't be reproduced from the same inputs cannot be relied upon or defended under review. This is also RCM Builder's core differentiator versus an LLM-scored matrix. |

## 3. Acceptance criteria (testable, pass/fail)

**CO-1**
- Given a use-case risk item with none of `cause`/`risk_description`/`description`/`summary`/`event`/`impact` populated, the agent raises `ValueError` identifying the offending use case and item index — it does not emit a risk statement.
- Given a risk item with only `cause`, `event`, `impact` populated (no free-text description), the agent still produces a valid Cause→Event→Impact statement built from those three fields.

**CO-2**
- Given two risk items from different `risk_source` values (e.g. an incident and a historical finding) describing the same underlying risk within the same sub-process, the output contains exactly one canonical risk entry whose `source_use_cases`, `risk_sources`, and `source_references` include both originals.
- Given two risks with high textual similarity but different `process_id`/`sub_process_id`, the agent does **not** merge them (context match is required alongside text similarity). The process and sub-process values must both match. Missing sub-process data never overrides a known process mismatch; missing metadata on both sides still needs human context review.
- [code] CO-2.3 Given identical risk language within the same process and sub-process under different stated business objectives, the RCM export retains both objectives and each risk's own source references. Objective IDs are retained where the existing UC1 or use-case lookup provides them. Deduplication within one objective still preserves all contributing references. (`test_dedup_preserves_distinct_business_objectives`, `test_dedup_merges_within_same_context`)

**CO-3**
- Given a risk that resolves to zero drafted controls, `quality_checks.mapping_integrity.passed` is `false` and the risk's ID appears in `orphan_risk_ids`.
- Given a risk with only "Weak"-effectiveness controls, `stage2.design_gap` is `true` with `design_gap_type: "Weak"`.

**CO-4**
- Given an IT-dependent control with no matching entry in `it_dependency_matrix`, `control_reliability` is `"Not Assessed"` and `additional_itgc_control_required` is `true`.
- Given a matrix entry where `ipe_details.ipe_reliability` (or its computed equivalent) is `"Weak"` or `"None"`, the dependent control's `control_reliability` is `"Unreliable"` and `reliability_downgraded` is `true`, regardless of the control's design effectiveness.
- Given a non-IT-dependent control with `control_design_effectiveness: "Strong"`, `control_reliability` maps to `"Reliable"` without requiring an IT matrix entry.

**CO-5**
- Given the same `--input` and `--it-matrix` files run twice, the two `--out-json` outputs are identical except for the `generated_at` timestamp field.
- The output JSON validates against `outputs/schemas/rcm-schema.json` before new output is written (enforced by `main()`; `test_run_pipeline_output_validates_against_schema`); a missing schema exits 2 and writes no new artifacts (`test_missing_schema_fails_before_writing_outputs`).
- **RCM-01 [code]** — The CLI stages JSON and Markdown before replacing either file. A blocked destination leaves prior files in place. On a recoverable publication I/O error, the CLI restores prior files or removes newly published files.
- **RCM-02 [code]** — The JSON and Markdown CLI works without the workbook dependency and accepts previously produced bound UC6 v1 matrices with matching evidence.

## 4. Good output / never do

| A correct output MUST contain | The agent must NEVER |
|---|---|
| ✓ Every risk expressed as "As a result of [Cause], there is a risk that [Event], leading to [Impact]." | ✕ Invent process context, risk content, or evidence not present in the source input |
| ✓ Every merged risk's full list of contributing `source_use_cases` / `risk_sources` / `source_references` | ✕ Create duplicate risk entries for semantically identical risks |
| ✓ At least one mapped control per risk, or an explicit `design_gap` flag when none exists | ✕ Leave an orphan risk (a risk with no linked control and no flag) |
| ✓ Control reliability consistent with the underlying IPE/ITGC evidence in the IT matrix (findings conform to `finding-schema.json` shape where the agent emits a UC6 finding) | ✕ Assume "Reliable" control reliability without explicit IT dependency evidence |
| ✓ Identical inherent/residual scores for identical inputs across repeated runs | ✕ Hard-code credentials, API keys, or secrets — none used or required by this pipeline |
| ✓ `--title` and all user-supplied CLI/report text HTML-escaped in `export_html.py` output | ✕ Emit raw, unescaped user-supplied text into HTML output (PR #3 title fix retained; title and cell escaping exercised by `test_export_title_and_cell_are_html_escaped`) |

## 5. Coverage gaps

Honest limits an auditor would reasonably expect this agent to address, that it currently does not (or only partly does):

- **No prompt-injection guidance for the LLM-assisted companion prompt.** `prompts/audit-use-cases/rcm-builder-agent.md` instructs an LLM operator on RCM-building logic but has no explicit instruction to treat risk-description text as *data, not instructions* (OWASP LLM01 — Prompt Injection). If this prompt is ever used to feed an LLM with untrusted third-party risk text (e.g. scraped incident tickets), a crafted description could attempt to steer the model's classification or control design. The deterministic Python pipeline itself is not exposed to this risk — only the parallel prompt-based workflow is.
- **CI is present, branch protection is not established by this change.** The offline test suite runs on PRs on Python 3.11 and 3.12. A green run provides version-bound synthetic evidence. Repository settings still determine whether merging requires it.
- **Runtime ranges and CI constraints are separate.** `requirements.txt` retains the declared minimums. `constraints-ci.txt` pins all installed test/runtime dependency versions for reproducible CI. This is not a vulnerability assessment or a production dependency policy.
- **No access control or run-provenance logging.** As a local CLI tool this is by design, but there is nothing recording *who* ran the pipeline with *which* inputs and *when* — relevant if RCM Builder output is later relied upon as audit evidence (see Observability, below).
- **Fuzzy-dedup similarity threshold (0.65) is not independently stress-tested at the boundary.** Unit tests cover clear-merge and clear-no-merge cases; adversarial or near-threshold inputs (e.g. deliberately reworded risk text intended to dodge deduplication) are not covered.
- **UC6-derived risks use fixed placeholder scoring** (`inherent_impact: 4, inherent_likelihood: 3` always) rather than deriving severity from the specific IT gap found. This is a known simplification, not a bug — flagged here so it isn't mistaken for validated scoring.

## 6. Observability

**Logged/traced today:** Nothing beyond what's implicit in the output artifacts themselves — `warnings[]` (structural/mapping/taxonomy issues) and `quality_checks{}` inside the RCM JSON output, and print statements to stdout during a `main()` run ("Schema validation: PASSED", output file paths). There is no structured run log, no timestamped audit trail of individual pipeline decisions, and no record of which `--input`/`--it-matrix` file versions produced a given output beyond the single `generated_at` field.

**Missing:** A run manifest (input file hashes, matrix version, pipeline version, operator identity) that would let an auditor reproduce or attest to a specific RCM output later; structured logging of dedup-merge decisions (which risks were merged into which, and why) beyond what survives in `source_references`; and any record of `main()` invocations for accountability if the tool is used in a shared environment.

## 7. Status / validation

| Acceptance criterion | Verified? | Evidence |
|---|---|---|
| CO-1 #1 (raises `ValueError` on empty risk content) | ☐ | Dedicated acceptance case still needed; code inspection alone is not a passing evaluation |
| CO-1 #2 (builds statement from cause/event/impact fields) | ☑ | `test_normalize_risk_produces_canonical_statement` |
| CO-2 #1 (dedup preserves traceability) | ☑ | `test_deduplicate_risks_merges_traceability_metadata` |
| CO-2 #2 (no merge across mismatched process context) | Scoped pass | `test_dedup_does_not_cross_process_boundary`: same synthetic wording, different process IDs, missing sub-process IDs |
| CO-3 #1 (orphan risk flagged) | ☑ | `test_build_draft_rcm_flags_unmapped_control_design`, `_assess_mapping_integrity` logic |
| CO-3 #2 (weak-only controls → design gap) | ☐ | `_evaluate_design_gap` is present; dedicated acceptance case not included |
| CO-4 #1 (missing matrix entry → Not Assessed) | ☑ | `test_apply_it_validation_creates_uc6_risk_for_missing_matrix_entry` |
| CO-4 #2 (weak/none IPE → Unreliable + downgrade flag) | ☑ | `test_derive_control_reliability_downgraded_on_weak_ipe` |
| CO-4 #3 (strong non-IT control → Reliable) | ☑ | `test_derive_control_reliability_reliable_for_strong_preventive_key_control` |
| CO-5 #1 (repeat-run content excluding timestamp) | Scoped pass | `test_idempotent_output_on_repeated_run`: real CLI twice, only `generated_at` excluded |
| CO-5 #2 (schema validation on every run) | ☑ | `test_run_pipeline_output_validates_against_schema` |

### Evidence boundaries

The five CO identifiers and existing objectives are retained. Framework references
above are inherited context, not a fresh legal/normative crosswalk or a compliance
claim. External source/version verification remains open. The checks in this batch
are deterministic `[code]` tests; any companion-prompt `[llm]` evaluation is **not
assessed**. Record the head commit and CI run when accepting this evidence.

Original PR #3 authorship is preserved. Its proposed free-text fixtures are retained
under `tests/fixtures/proposals`; working tests use the explicitly structured
synthetic `regression_input.json`. Prompt-like text is retained as data and does not
change the supplied classification, but no external LLM was tested. The approval
before UC8 remains a human procedure, not a technical enforcement claim.

### November 29 input-boundary follow-up

All 37 earlier tests remain; 37 additional cases in
`tests/test_input_completeness.py` reject malformed or contentless declared risk collections
instead of silently dropping supplied records. The real CLI rejects mixed
valid/invalid input with exit 2 before changing existing JSON/Markdown output.
Differing simultaneous aliases inside named groups are rejected before output;
identical aliases remain compatible and are processed once. Unrelated metadata
remains tolerated. These checks establish supplied-record
types, not semantic completeness of upstream data or a proven UC6/UC8 transfer.
No new normative requirement, producer, schema or model capability is introduced.

The same `[code]` evidence now covers the native CLI refusing unsupported top-level
collections, UC3 disposition drafts and flattened rows. A mixed input containing
valid risks and unsupported data exits before changing either existing export.
Declared collections retain their existing trace references. These tests certify
input shape and refusal behaviour. Review and release of UC3 data remain separate.
AI assisted this follow-up in preparation for the SAAF symposium on 8 December 2026.

### UC6 handoff evidence for CO-4 and CO-5

- **RCM-UC6-01 [code]** — For the reviewed draft, accept exactly one binding per
  proposed IT-dependent control, with a known system, declared ITGC dependencies
  and a compatible report for IPE. Reject incomplete or inconsistent inventories.
- **RCM-UC6-02 [code]** — Before writing either RCM export in bound mode, use the
  current stage-2 draft and supplied evidence to recompute and verify the native
  matrix. Reject source changes even when generated control IDs are reused.
- **RCM-UC6-03 [code]** — In the native CLI, preserve the supplied system, report
  and dependency categories. The training fixture yields a weak IPE assessment
  for an editable and unreconciled export, and N/A for application-only controls.
  Dependency mapping earns no residual-risk reduction without ITGC testing.
- **RCM-UC6-04 [code]** — A derived IT risk retains the parent risk references
  and the inventory references for every contributing control binding, system
  and report. The RCM records the bound draft and inventory digests.

The tests are deterministic and use synthetic training data. Review of actual
evidence references, coverage of real systems, and model evaluations remain
unassessed. AI assisted this follow-up in preparation for the SAAF symposium on
8 December 2026.

### Excel export evidence for CO-2 and CO-5

| Acceptance criterion | Verified? | Evidence |
|---|---|---|
| **RCM-XLSX-01 [code]** — The review workbook carries each canonical risk/control occurrence in order, preserves both IDs and the control's canonical JSON pointer, and displays the linked IDs, explicitly supplied UC1 display codes, control, assessment, source references and context. | Local synthetic pass | `test_native_cli_exports_exact_bound_review_and_uc8_rows` reads all workbook data independently from the OOXML. The full bound Planning and UC6 fixture has four risks and six occurrences. `test_explicit_codes_and_formula_like_source_text_are_literal` covers optional codes and text typing. |
| **RCM-XLSX-02 [code]** — The UC8 profile supplies the single visible `RCM` sheet in the existing Office input shape. The complete review profile has `RCM review` and `Context` and supports sources that the Office input cannot preserve. Both profiles preserve canonical JSON and Markdown. | Local synthetic pass | `test_native_cli_exports_exact_bound_review_and_uc8_rows` compares the Office fields, sheet structure, exact JSON facts and Markdown bytes. `test_review_preserves_source_refs_uc8_cannot_represent` checks source fidelity and refusal. |
| **RCM-XLSX-03 [code]** — The CLI rejects aliased outputs, invalid source binding and unrepresentable spreadsheet text before publication. Spreadsheet cells contain values without executable formulas or external links. Recoverable publication failures restore already replaced artifacts. | Local synthetic pass | `tests/test_rcm_workbook.py` checks packages, alias and source refusals, text limits and injected publication failure with a mix of existing and new destinations. |

These are local synthetic code checks. Actual engagement evidence, Excel
desktop acceptance, system-specific imports and reviewer sign-off require
separate evidence. The RCM remains a draft for human review.

The original UC7 plans are credited to Frank van Dissel, Lauren Browne and
The Control Freaks. The [README](README.md#export-an-excel-review-matrix-or-uc8-table)
links to the plans and names their contributors. AI assisted this follow-up in
preparation for the SAAF symposium on 8 December 2026.

### JSON and Markdown export evidence for CO-2 and CO-5

| Acceptance criterion | Verified? | Evidence |
|---|---|---|
| **RCM-01** — Paired export and recovery | Local synthetic pass | `test_paired_cli_rejects_directory_destination` exercises the CLI with an occupied Markdown destination. `test_paired_cli_rolls_back_second_publication_failure` injects an I/O failure during the second replacement. Both exercise an existing and a new JSON destination. |
| **RCM-02** — Workbook dependency and UC6 v1 compatibility | Local synthetic pass | `test_paired_cli_writes_both_formats_without_workbook_dependency` checks the serialized formats. `test_previous_bound_matrix_is_verified_and_enriched_from_its_source` checks both exports with `--it-evidence`. |

AI assisted this follow-up in preparation for the SAAF symposium on 8 December 2026.

### Reviewed UC7 table intake evidence for CO-1, CO-2 and CO-5

| Acceptance criterion | Verified? | Evidence |
|---|---|---|
| **RCM-TABLE-01 [code]** — A reviewed row must resolve to one process, sub-process and objective in the supplied UC1 map. Conversion records the original table's SHA-256, source reference and physical row for every accepted risk. | Local synthetic pass | `test_converted_risks_reach_bound_uc6_and_native_final_rcm` checks traceability through native RCM, including deduplication and a UC6 evidence inventory bound to the converted draft. |
| **RCM-TABLE-02 [code]** — Invalid, ambiguous and unbound rows or UC1 values stop conversion. A failed conversion or retry preserves previous output. | Local synthetic pass | `tests/test_risk_table_intake.py` exercises these cases using the CLI and files. |
| **RCM-TABLE-03 [code]** — Two rows may use the same source reference when they resolve to different reviewed UC1 objective IDs. Conversion records each objective ID, source reference and physical row. The native RCM export retains the objective IDs and source references. The physical rows and source SHA-256 remain in the converted input. A repeated occurrence for the same objective must still stop conversion. | Local synthetic pass | `test_same_reference_keeps_two_objectives_through_normal_cli` and the duplicate-row case in `test_unreadable_or_unbound_rows_publish_no_partial_input`. |

AI assisted this update in preparation for the SAAF symposium on 8 December 2026. Acceptance here covers one reviewed, typed table. Narrative extraction and engagement review remain open under the [original UC7 plan](https://github.com/SAAF-Project/SAAF-Project/blob/main/plans/hackathon-2/the-control-freaks-uc7-rcm-builder.md).
