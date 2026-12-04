# RCM Builder

A three-stage Python pipeline that builds a **Risk Control Matrix (RCM)** from structured audit use-case inputs. It consolidates upstream UC2-UC5 risk sources, normalizes and deduplicates risks, designs risk-specific controls, validates IT dependencies, and writes draft JSON, Markdown and optional Excel for review.

---

## Pipeline Overview

| Stage | Module | What it does |
|-------|--------|-------------|
| **Stage 1** | `rcm_builder.py` | Ingest UC1-UC5 risk inputs → normalize risks (Cause→Event→Impact) → deduplicate overlapping risks → preserve traceability |
| **Stage 2** | `rcm_builder.py` | Design risk-specific controls (5W+H) → score inherent risk using taxonomy + risk appetite → calculate preliminary residual risk |
| **Stage 3** | `rcm_it_validator.py` | Assess IT dependencies (ITGC) → evaluate IPE validation → classify control reliability → recalculate final residual risk → introduce UC6-derived IT risks when needed |

---

## Installation

Python 3.11+ required.

```bash
pip install -r requirements.txt
```

Dependencies: `jsonschema`, `rapidfuzz`, `pytest`

---

## Usage

### Run the full pipeline

```bash
python tools/scripts/rcm_builder.py \
  --input <path/to/use_cases.json> \
  --it-matrix <path/to/it_matrix.json> \
  --out-json outputs/rcm_output.json \
  --out-md outputs/rcm_output.md \
  --schema outputs/schemas/rcm-schema.json
```

**Arguments:**

| Argument | Required | Default | Description |
|----------|----------|---------|-------------|
| `--input` | Yes | — | Path to use-case input JSON |
| `--it-matrix` | Yes | — | Path to legacy unbound IT matrix JSON or a bound UC6 matrix |
| `--it-evidence` | For bound UC6 matrices only | — | Reviewed evidence inventory used to compute the bound matrix |
| `--out-json` | No | `outputs/rcm_output.json` | Output JSON path |
| `--out-md` | No | `outputs/rcm_output.md` | Output Markdown table path |
| `--out-xlsx` | No | — | Also write a native Excel workbook |
| `--xlsx-layout` | No | `review` | Choose `review` or `uc8` when exporting Excel |
| `--schema` | No | `outputs/schemas/rcm-schema.json` | JSON schema for validation |

The CLI validates the RCM and stages every requested file before replacing output
files. Output paths must be distinct and preserve the input files. On POSIX, the
published files have owner-only read and write permissions (`0600`). On a caught
I/O error during publication, the CLI attempts to restore earlier replacements
or remove newly published files. On local storage, the CLI locks all destination
directories before staging. A competing RCM export to any of those directories
exits without replacing output files. Use a separate directory for each parallel
run and leave `.rcm-export.lock` in place. Readers can observe the separate
replacements during publication. A process or machine interruption may require
recovery from the staging directories.

### Try it with the sample fixtures

```bash
python tools/scripts/rcm_builder.py \
  --input tests/fixtures/sample_input.json \
  --it-matrix tests/fixtures/sample_it_matrix.json
```

Expected output:
```
Schema validation: PASSED
JSON output written to: outputs/rcm_output.json
Markdown output written to: outputs/rcm_output.md
```

### Prepare reviewed Markdown or plain-text risk tables

For the semi-structured UC7 intake described in [The Control Freaks plan](https://github.com/SAAF-Project/SAAF-Project/blob/main/plans/hackathon-2/the-control-freaks-uc7-rcm-builder.md), convert one reviewed pipe table to the existing RCM input JSON. The approved UC1 JSON supplies `processes` and optional engagement `context`. Prepare or review those inputs separately before the run.

```text
| use_case | source_reference | process_id | sub_process_id | objective | cause | event | impact | risk_category |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| UC3 | INC-015 | P-LEDGER | S-REVIEW | Review the approval records | A list is incomplete | A review is missed | An exception stays unresolved | Operational |
```

```sh
python tools/scripts/rcm_risk_table.py --table reviewed-risks.md --uc1 approved-uc1.json --out reviewed-rcm-input.json
python tools/scripts/rcm_uc6_matrix.py reviewed-rcm-input.json review-scope.json
# Review the exported scope and prepare approved-evidence.json.
python tools/scripts/rcm_uc6_matrix.py reviewed-rcm-input.json approved-matrix.json --evidence approved-evidence.json
python tools/scripts/rcm_builder.py --input reviewed-rcm-input.json --it-matrix approved-matrix.json --it-evidence approved-evidence.json
```

Use the shown header and one contiguous UTF-8 table. Plain-text `.txt` files use the same structure. Use distinct source references for separate risk occurrences within the same use case, process, sub-process and business objective. A single reviewed source may be referenced for different objectives if each row matches its own UC1 objective. Cell values are literal text and use ordinary characters without a pipe inside the field. The converter requires an exact UC1 process, sub-process and objective match for every row. It records source references, resolved objective IDs, physical lines and the SHA-256 of the original table in the new JSON. It creates a new file and refuses ambiguous, incomplete or unbound rows. This route accepts reviewed typed tables. Other Markdown or narrative input requires separate mapping and review.

For bound UC6, derive the review scope and matrix from this same converted JSON. Keep the table, UC1 map and generated input together for provenance. A previously bound matrix from a different draft requires a new review even if the risk IDs match. The regular JSON and native workbook routes retain their existing contract.

This addition uses synthetic examples and was prepared with AI assistance for the SAAF symposium on 8 December 2026. Thank you to The Control Freaks for documenting the Stage 1 intake and provenance goals.

### Export an Excel review matrix or UC8 table

Install the optional workbook dependency with the reviewed pins used for the UC8
Office reader.

```bash
python -m pip install --require-hashes -r requirements-workbook.txt
python tools/scripts/rcm_builder.py \
  --input tests/fixtures/sample_input.json \
  --it-matrix tests/fixtures/sample_it_matrix.json \
  --out-json rcm.json --out-md rcm.md --out-xlsx rcm-review.xlsx
```

- **`review`** opens a filterable `RCM review` sheet with one row per control
  occurrence in canonical order. The leading columns show the existing risk and
  control IDs, their descriptions, and the control's JSON pointer. The remaining
  groups cover the linked process and objective, risk sources, 5W+H control
  design, scoring, IT assessment and UC6 follow-up. `Context` shows engagement
  details, quality checks, warnings and bound UC6 digests. Source lists and
  structured fields are written as JSON text to preserve their values and order.
- **`uc8`** produces a single `RCM` sheet with the fields the UC8 Office reader
  can verify. Run the same command with `--xlsx-layout uc8` and an appropriate
  `--out-xlsx` path. The workbook uses semicolon-delimited references.
  If a reference is blank, padded or itself contains a semicolon, use the JSON
  for UC8 and the review workbook for Excel.

The review layout displays optional `process_code` and `sub_process_code` supplied
as text on the matching UC1 `processes` and `sub_processes` records. Omitted codes
are blank. Process, sub-process, risk, control and objective IDs keep their
canonical values. The RCM JSON continues as the authoritative record.

Excel exports contain data-only cells. Text that would be truncated or altered
in a spreadsheet causes export rejection before publication.

The original UC7 plans are credited to
[Frank van Dissel and Lauren Browne](https://github.com/SAAF-Project/SAAF-Project/blob/05e406e1a129185af84dcb74f665944d66bcfe4b/plans/hackathon-2/frank-van-dissel-uc7-rcm-builder.md)
and [The Control Freaks](https://github.com/SAAF-Project/SAAF-Project/blob/05e406e1a129185af84dcb74f665944d66bcfe4b/plans/hackathon-2/the-control-freaks-uc7-rcm-builder.md)
(Ilona Hofland, Imane Akhyar, Peter Jongen, Guus Focken, Bart Loow, Joey Wild and
Mourad Fakirou). AI assisted this implementation in preparation for the SAAF
symposium on 8 December 2026.

### File handoff to UC8

Supply structured risk records in `--input` JSON, such as `use_cases[].risks`
or the named UC2–UC5 collections. The UC1 `processes` map is optional. See the
[declared input contract](#declared-input-completeness-and-recovery).
Always supply `--it-matrix`. For a bound UC6 matrix, also supply its reviewed
inventory as `--it-evidence` so the builder can verify the matrix against the
current draft. Omit `--it-evidence` for a legacy unbound matrix. The upstream
inputs and downstream exports are exchanged as files between separate runs.

A human auditor reviews and approves the exact RCM before transfer. This is a
manual step recorded in the mandate, outside CLI enforcement. Hand the approved
JSON to UC8 as `--rcm`. For the Excel route, export a candidate workbook with
`--out-xlsx` and `--xlsx-layout uc8` and hand the approved workbook to UC8 as
`--rcm` with the authoritative JSON from the same run as `--rcm-context`.
Keep both approved files unchanged. UC8 checks the risk/control occurrences and
supported fields against the companion JSON, uses its source references and adds
the physical worksheet row. It records the SHA-256 of each input file as
`rcm_sha256` and, for the companion, `rcm_context_sha256`.

The paired Excel and JSON handoff was verified with synthetic inputs on RCM
`c78d273` and UC8 `7457609`. The replay checked matching rows, source references
and hashes with mocked UC8 provider transport. Desktop Excel and external audit
platform import remain untested. CAAT suitability, data mapping and approval to
execute require separate review.
[RCM draft PR #9](https://github.com/SAAF-Project/RCM-Builder/pull/9) and
[UC8 draft PR #13](https://github.com/SAAF-Project/Audit-Work-Program-Agent-UC-8-/pull/13)

AI assisted this documentation in preparation for the SAAF symposium on
8 December 2026.

---

### Build and verify an IT dependency matrix from reviewed evidence

This deterministic UC6 handoff takes structured evidence from an independently
reviewed system register, report inventory and control walkthrough. The reviewer
first exports the IT-dependent proposed controls and their draft digest. Supply the
digest and one evidence-backed binding for each listed control using the
[UC6 inventory schema](outputs/schemas/uc6-evidence.schema.json).

```bash
python tools/scripts/rcm_uc6_matrix.py planning.json scope.json
# Record the reviewed systems, reports, and bindings in it-evidence.json.
python tools/scripts/rcm_uc6_matrix.py planning.json it-matrix.json --evidence it-evidence.json
python tools/scripts/rcm_builder.py --input planning.json --it-matrix it-matrix.json \
  --it-evidence it-evidence.json --out-json rcm.json --out-md rcm.md
```

Each binding supplies a control ID, primary host system, dependency types and a
source reference. An IPE binding also identifies a report on that system and
declares its generation, editability and reconciliation characteristics. For an
application-only binding, IPE is recorded as N/A. The compiler checks coverage
and cross-references. Bound-mode scoring gives no risk reduction credit for IT
controls on the basis of dependency mapping alone. The RCM CLI independently recalculates the expected matrix
from the same evidence and rejects a different planning draft, a modified matrix
or missing source inventory before producing output. The result records the
draft and inventory digests. A derived IT risk keeps the source references
from every contributing control binding, system and report. A v1 bound matrix is accepted only when its original rows match
the recomputed inventory. RCM then uses the recomputed v2 evidence references.
Existing unbound matrices remain supported through the legacy invocation above.

Retain the scope, reviewed inventory, produced matrix and RCM results together
as private engagement evidence. Source references are declarations by the person
preparing the inventory and require corroboration. This handoff covers one
primary system and optionally one report per control. Automated discovery,
silent IPE dependencies, multi-system mappings, ITGC testing and human approval
remain separate work. The synthetic fixture belongs to the RCM CLI test suite.

AI assisted the documentation and test implementation in preparation for the
SAAF symposium on 8 December 2026. The underlying UC6 proposal is credited to
[Frank van Dissel and Lauren Browne](https://github.com/SAAF-Project/SAAF-Project/blob/8d585523ee6bf0c4a307a83b2684271ae78cd192/plans/hackathon-2/frank-van-dissel-uc6-it-dependency-identifier.md).

## Input File Formats

When the input includes a non-empty UC1 `processes` map, risk records refer to a process by
`process_id` and may refer to a child by `sub_process_id`. Child IDs are scoped to their
parent. JSON and Markdown identify uncovered sub-processes under their specific parent.
The builder fills missing labels from that map and checks supplied labels against
it. A process-level risk can omit the child ID and label. Unknown or ambiguous references
stop the run before it writes either export. Without a UC1 map the builder retains the
source records’ existing labels.

### Use-case input (`--input`)

The pipeline supports both the legacy `use_cases[]` structure and richer UC2-UC5-style collections such as `historical_risks`, `incidents`, `fraud_scenarios`, `regulatory_risks`, and `risk_sources`.

```json
{
  "use_cases": [
    {
      "id": "UC-01",
      "process_id": "PRC-001",
      "process_name": "Revenue Recognition",
      "objective": "Ensure revenue is recognized accurately and in the correct period",
      "risks": [
        {
          "cause": "Lack of controls over journal entry posting",
          "event": "unauthorized journal entries are recorded",
          "impact": "financial statements are materially misstated",
          "risk_category": "Financial Reporting"
        }
      ]
    }
  ]
}
```

**Canonical `risk_category` values:** `Financial` | `Operational` | `IT` | `Compliance` | `Fraud` | `Strategic`

Legacy aliases such as `Financial Reporting` are normalized automatically.

### IT dependency matrix (`--it-matrix`)

```json
{
  "it_dependency_matrix": [
    {
      "control_id": "CTRL-0001",
      "system_name": "ERP General Ledger Module",
      "itgc_dependency_types": ["Access", "Change"],
      "ipe_details": {
        "report_name": "Journal Entry Exception Report",
        "system_generated": true,
        "editable_after_export": false,
        "reconciliation_exists": true,
        "ipe_reliability": "Strong"
      }
    }
  ]
}
```

**`itgc_dependency_types`:** `Access` | `Change` | `Operations`

**`ipe_reliability`** (optional — computed from flags if omitted):

| `system_generated` | `editable_after_export` | `reconciliation_exists` | Result |
|--------------------|------------------------|------------------------|--------|
| false | any | any | `None` |
| true | false | true | `Strong` |
| true | true | false | `Weak` |
| true | true | true | `Moderate` |
| true | false | false | `Moderate` |

---

## Output Files

### JSON (`--out-json`)

Full three-stage structured output validated against `outputs/schemas/rcm-schema.json`.

Each risk entry contains:
- **stage1:** Process context, objective linkage, risk statement (Cause→Event→Impact), canonical category, risk source traceability, and source references
- **stage2:** Inherent impact/likelihood, control designs (5W+H), design effectiveness, design gaps, and preliminary residual risk
- **stage3:** IT dependency types, system/report context, IPE validation, control reliability, additional ITGC control requirements, final residual risk, and optional UC6-derived risk creation

### Markdown (`--out-md`)

Pipe-separated table for human review and downstream ingestion including traceability, design-effectiveness, system/report, and UC6 refinement columns.

---

## Risk Scoring

**Inherent Risk Score** = Impact (1–5) × Likelihood (1–5) → range 1–25

**Default base scores by category (before appetite/source calibration):**

| Category | Impact | Likelihood | Score |
|----------|--------|------------|-------|
| Financial | 4 | 4 | 16 |
| Operational | 3 | 3 | 9 |
| IT | 4 | 3 | 12 |
| Compliance | 4 | 3 | 12 |
| Fraud | 5 | 4 | 20 |
| Strategic | 4 | 2 | 8 |

**Preliminary Residual Risk** = Inherent Score × (1 − Design Effectiveness Reduction)

| Control Design Effectiveness | Reduction |
|-----------------------------|-----------|
| Strong | 60% |
| Moderate | 35% |
| Weak | 15% |

**Final Residual Risk** = Inherent Score × (1 − Reliability Reduction)

| Control Reliability | Reduction |
|--------------------|-----------|
| Reliable | 60% |
| Partially Reliable | 35% |
| Unreliable | 15% |
| Not Assessed | 0% |

**Control reliability is downgraded to Unreliable** when IPE validation is `Weak` or `None`.
**Control reliability is set to Not Assessed** when an IT-dependent control has no entry in the IT matrix.
**Stage 3 may introduce UC6-derived IT risks** when IT dependencies or IPE validation are insufficient.

---

## Project Structure

```
RCM Builder/
├── tools/scripts/
│   ├── rcm_builder.py          # Stage 1 & 2 pipeline + CLI entry point
│   └── rcm_it_validator.py     # Stage 3 IT validation module
├── tests/
│   ├── fixtures/
│   │   ├── sample_input.json       # Sample use-case input
│   │   └── sample_it_matrix.json   # Sample IT dependency matrix
│   ├── test_rcm_builder.py         # Unit + integration tests (Stage 1, 2)
│   └── test_rcm_it_validator.py    # Unit tests (Stage 3)
├── outputs/
│   ├── schemas/
│   │   └── rcm-schema.json         # Three-stage JSON schema
│   ├── rcm_output.json             # Sample pipeline output (JSON)
│   └── rcm_output.md               # Sample pipeline output (Markdown)
├── prompts/audit-use-cases/
│   └── rcm-builder-agent.md        # System prompt for AI-assisted RCM building
├── regulatory/control-mappings/
│   └── rcm-frameworks.md           # COSO/COBIT reference tables
└── requirements.txt
```

---

## Running Tests

```bash
python -m pytest tests/ -v
```

37 offline tests covering: rich source ingestion, traceability, risk normalization, deduplication, risk-specific control design, appetite-aware scoring, IT dependency assessment, IPE evaluation, reliability downgrade logic, UC6-derived risk generation, full pipeline schema validation, and Markdown output.

---

## Using with an AI Agent

The file `prompts/audit-use-cases/rcm-builder-agent.md` contains a system prompt for an LLM-based RCM builder. It describes the intended behavior; the prompt alone does not enforce it:

- Canonical Cause→Event→Impact risk format
- No duplicate or orphan risks
- Mandatory control classification (Execution Type, Nature, Significance)
- IT dependency flagging for Stage 3 validation

See [File handoff to UC8](#file-handoff-to-uc8) for the approved inputs to the
Audit Work Program Agent.

---

## Reference

See `regulatory/control-mappings/rcm-frameworks.md` for full reference tables:
- COSO ERM risk categories
- Control execution types, nature, and significance criteria
- ITGC dependency types (COBIT)
- IPE reliability levels
- Inherent risk score matrix
- Residual risk reduction factors

---

## Limitations & human-review gate

The output is a **draft** Risk Control Matrix. A human auditor must review and approve it before it is used or handed to the Audit Work Program Agent (UC8); `agent.yaml` lists this approval under `human_approval_required_for`. Do not use it unattended.

Known limitations, as far as they can be read from the code and this README:

- Scoring is rule-based. Inherent risk starts from fixed default scores per risk category (see *Risk Scoring*), so it reflects the taxonomy, not an assessment of the entity.
- Controls are designed by rules from the risk text. They are proposals, not tested controls.
- Deduplication uses fuzzy text matching (default threshold 0.65) within the same process, sub-process and stated business objective. Risks for different objectives stay separate, even when their descriptions match. Missing business objectives and near-threshold rewordings still need human review.
- UC6-derived IT risks get fixed placeholder scores (impact 4, likelihood 3).
- The pipeline only knows what is in the input files. It does not check whether the inputs are complete.
- TODO(owner): add any other limitations you know of (for example, input volumes or risk categories not tested).

## Guardrails

The pipeline is deterministic Python. It reads the input JSON files and writes the output files, and it calls no model and runs no shell commands. No prohibited command from SAAF's `regulatory/guardrails/allowed-commands.md` (`rm`, `sudo`, `curl`, `wget`, `ssh`, `scp`, `chmod`, `chown`, `cron`, runtime `pip install`) appears in `tools/scripts/`. Dependencies are installed once, before a run (see *Installation*), never at runtime.

The prompt in `prompts/audit-use-cases/rcm-builder-agent.md` is for separate, LLM-assisted use. TODO(owner): if you use it with an AI tool, state which model and tool permissions apply.

## Maintainer, licence and plan

- **Maintainer(s):** TODO(owner): name the maintainer(s) and the SAAF session / team (developer + auditor).
- **Licence:** TODO(owner): licence to be decided by Stichting SAAF.
- **Plans:** related use-case 7 plans in SAAF-Project are [`plans/hackathon-2/the-control-freaks-uc7-rcm-builder.md`](https://github.com/SAAF-Project/SAAF-Project/blob/main/plans/hackathon-2/the-control-freaks-uc7-rcm-builder.md) and [`plans/hackathon-2/frank-van-dissel-uc7-rcm-builder.md`](https://github.com/SAAF-Project/SAAF-Project/blob/main/plans/hackathon-2/frank-van-dissel-uc7-rcm-builder.md). The implementation plan is [`docs/superpowers/plans/2026-04-21-rcm-builder.md`](docs/superpowers/plans/2026-04-21-rcm-builder.md). TODO(owner): confirm which plan this repository implements.
- **Audit criteria:** `AUDIT-CRITERIA.md` is proposed in PR #3 (issue #2).


## Geteste CI en afhandeling van bestaand werk

`.github/workflows/rcm-tests.yml` draait de offline testsuite op Python 3.11 en 3.12,
met gepinde Actions, alleen leesrechten en zonder bewaarde checkoutcredentials.
`constraints-ci.txt` legt de gebruikte testafhankelijkheden vast; installeer lokaal
met `python -m pip install -r requirements.txt -c constraints-ci.txt` voor dezelfde
pakketversies. De runtimevereisten in `requirements.txt` blijven daarnaast zichtbaar.

De criteria van Tijn Helsloot uit PR #3 zijn eerder via PR #7 gedocumenteerd. Deze
batch behoudt zijn auteurscommits, HTML-titlefix en zes regressie-intenties.
De oorspronkelijke voorgestelde raw-arrayfixtures blijven ongewijzigd onder
`tests/fixtures/proposals/`; ze passen niet rechtstreeks op het invoercontract.
`tests/fixtures/regression_input.json` bevat expliciete synthetische testgevallen.
Deze tests bewijzen geen automatische betekenisextractie uit Nederlandse incidenttekst.

De CLI schrijft geen nieuwe output wanneer het vereiste schema ontbreekt.
De proces- en subprocesvelden moeten nu beide gelijk zijn om te kunnen ontdubbelen;
een ontbrekend subproces wist dus geen bekende procesgrens meer uit. Ontbreken
procesvelden aan beide kanten, dan bewijst een match nog geen gedeelde echte
bedrijfscontext: de auditor moet de inputkwaliteit en bronverwijzingen controleren.
Herhaalde runs hebben dezelfde inhoud, uitgezonderd de bedoelde `generated_at`-tijd.
De HTML-export neutraliseert titel én tabelcellen; er wordt geen browsercode uit
synthetische invoer uitgevoerd.

Alle tests zijn lokaal/synthetisch. Geen provider, klantomgeving, productie-ITGC,
modelweerbaarheid of menselijk goedkeuringsproces is hiermee getoetst. Het manifest
beschrijft de beoogde grenzen; `max_runtime_minutes` en de goedkeuring vóór UC8 zijn
niet als afdwingbare runtimegate geïmplementeerd. Een groene PR-run is geen merge
of automatische productiegoedkeuring. Eigenaar, CODEOWNERS en licentie blijven
expliciete besluiten; er wordt geen gebruiksrecht of verantwoordelijke verzonnen.

## Declared input completeness and recovery

The declared `use_cases[].risks` and named UC2–UC5 risk collections require
objects in their arrays. Malformed collection types, contentless declared records or mixed valid/invalid
records now stop processing before new JSON/Markdown is written. Existing output
files remain intact; the CLI exits 2 and identifies incomplete risk input. This
does not establish that upstream source data is complete. Unrelated metadata
remains tolerated. Simultaneous collection aliases inside a named group must
contain identical records; differing aliases fail visibly rather than silently
discarding the later collection. Identical aliases are processed once.

At the top level, declare risks in `use_cases`, a named UC2–UC5 collection,
`risks`, `findings` or `risk_sources`. Move a custom risk collection into
`risk_sources` with an explicit source reference. Unrecognised root fields,
including `rows`, `items`, `records` and fields of a single unwrapped risk, stop
the CLI even alongside valid risks. Put custom metadata under `metadata`.
`context`, `processes` and the existing Planning handoff fields remain supported.
Inside `use_cases[]` and named groups, keep supplementary structured metadata
under `metadata` or `notes`. Unsupported sibling collections fail before export.
Schema-tagged dossiers such as a UC3 disposition draft require a separate
reviewed conversion before they can supply risks. UC6 still uses `--it-matrix`.

All 37 prior tests are retained; 27 additional cases exercise mixed records,
nested/named collections, metadata compatibility and the real CLI preserving
previous artifacts. No model, provider or new producer/adapter is introduced.

Thank you for your contribution. In preparation for the SAAF symposium on
8 December 2026, this follow-up preserves Tijn Helsloot's original PR #3 commits
and their integration in [PR #6](https://github.com/SAAF-Project/RCM-Builder/pull/6).
It was prepared without prior individual coordination. Validation and recovery
details are recorded in the PR and CI. A complete verified Git bundle and restored
clone precede this repair; revert the follow-up commit or review a first-parent
merge revert against later work, without rewriting history. Original source PRs
are not closed before their adoption is verified on the default branch.
