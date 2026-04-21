# RCM Builder

A three-stage Python pipeline that builds a **Risk Control Matrix (RCM)** from structured audit use-case inputs. It normalizes and deduplicates risks, designs mitigating controls, validates IT dependencies, and outputs both JSON and Markdown artifacts ready for downstream audit consumption.

---

## Pipeline Overview

| Stage | Module | What it does |
|-------|--------|-------------|
| **Stage 1** | `rcm_builder.py` | Ingest use-case JSON → normalize risks (Cause→Event→Impact) → deduplicate overlapping risks |
| **Stage 2** | `rcm_builder.py` | Design controls (5W+H) → score inherent risk → calculate preliminary residual risk |
| **Stage 3** | `rcm_it_validator.py` | Assess IT dependencies (ITGC) → evaluate IPE reliability → downgrade control reliability → recalculate final residual risk |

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
| `--it-matrix` | Yes | — | Path to IT dependency matrix JSON |
| `--out-json` | No | `outputs/rcm_output.json` | Output JSON path |
| `--out-md` | No | `outputs/rcm_output.md` | Output Markdown table path |
| `--schema` | No | `outputs/schemas/rcm-schema.json` | JSON schema for validation |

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

---

## Input File Formats

### Use-case input (`--input`)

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

**Valid `risk_category` values:** `Financial Reporting` | `Operational` | `Compliance` | `Strategic`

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
- **stage1:** Process context, risk statement (Cause→Event→Impact), category, source use-case traceability
- **stage2:** Inherent risk score, control designs (5W+H), preliminary residual risk
- **stage3:** IT dependency types, IPE reliability, control reliability, final residual risk

### Markdown (`--out-md`)

Pipe-separated table with 14 columns for human review and downstream ingestion:

```
| Risk ID | Process | Risk Statement | Category | Inherent Risk | Control ID |
| Control Description | Exec Type | Nature | Significance | IPE Reliability |
| Control Reliability | Final Residual Risk | Sources |
```

---

## Risk Scoring

**Inherent Risk Score** = Impact (1–5) × Likelihood (1–5) → range 1–25

**Default scores by category:**

| Category | Impact | Likelihood | Score |
|----------|--------|------------|-------|
| Financial Reporting | 4 | 3 | 12 |
| Operational | 3 | 3 | 9 |
| Compliance | 3 | 2 | 6 |
| Strategic | 4 | 2 | 8 |

**Residual Risk** = Inherent Score × (1 − Reduction Factor)

| Control Reliability | Reduction |
|--------------------|-----------|
| High | 60% |
| Medium | 35% |
| Low | 15% |
| Not Assessed | 0% |

**Control reliability is downgraded to Low** when IPE reliability is `Weak` or `None`.
**Control reliability is set to Not Assessed** when an IT-dependent control has no entry in the IT matrix.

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

32 tests covering: risk normalization, deduplication, control design, inherent/residual scoring, IT dependency assessment, IPE evaluation, reliability downgrade logic, full pipeline schema validation, and Markdown output.

---

## Using with an AI Agent

The file `prompts/audit-use-cases/rcm-builder-agent.md` contains a system prompt for an LLM-based RCM builder. It enforces:

- Canonical Cause→Event→Impact risk format
- No duplicate or orphan risks
- Mandatory control classification (Execution Type, Nature, Significance)
- IT dependency flagging for Stage 3 validation

The pipeline's JSON output is designed for downstream ingestion by an **Audit Work Program Agent** (Use Case 8).

---

## Reference

See `regulatory/control-mappings/rcm-frameworks.md` for full reference tables:
- COSO ERM risk categories
- Control execution types, nature, and significance criteria
- ITGC dependency types (COBIT)
- IPE reliability levels
- Inherent risk score matrix
- Residual risk reduction factors
