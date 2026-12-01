"""Export an already validated RCM as a review workbook or UC8 table."""

import json
import re
from io import BytesIO
from textwrap import wrap
from zipfile import ZipFile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


# A literal CR in the writer's XML is normalized to LF by a conforming parser.
_LOSSY_XML_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]")
_EXCEL_ESCAPE = re.compile(r"_x[0-9A-Fa-f]{4}_")
_REVIEW_GROUPS = (
    ("Occurrence", "193451", 19, (
        ("Risk ID", "risk_id"), ("Control ID", "control_id"),
    )),
    ("Risk and control", "204969", 50, (
        ("Risk", "risk_statement"), ("Control", "description", 54),
        ("Control JSON pointer", "control_pointer", 36),
    )),
    ("Process and objective", "255763", 23, (
        ("Process ID", "process_id"), ("Process code", "process_code"),
        ("Process", "process_name", 26), ("Sub-process ID", "sub_process_id"),
        ("Sub-process code", "sub_process_code"), ("Sub-process", "sub_process_name", 26),
        ("Objective ID", "objective_id"), ("Objective", "objective", 40),
    )),
    ("Risk and sources", "204969", 25, (
        ("Risk category", "risk_category"),
        ("Cause", "cause", 35), ("Event", "event", 35), ("Impact", "impact", 35),
        ("Source use cases (JSON)", "source_use_cases"),
        ("Risk sources (JSON)", "risk_sources", 35),
        ("Source references (JSON)", "source_references", 42),
        ("GIAS flags (JSON)", "gias_compliance", 29),
        ("Derived from risk ID", "derived_from_risk_id"),
        ("UC6 generated", "uc6_generated"),
    )),
    ("Control design", "255763", 23, (
        ("Control owner", "control_owner", 28),
        ("Frequency", "frequency"), ("Who", "who", 28), ("What", "what", 45),
        ("When", "when", 32), ("Where", "where", 38), ("How", "how", 52),
        ("Why", "why", 52), ("Evidence", "evidence", 50),
        ("Evidence type", "evidence_type"), ("Execution type", "execution_type"),
        ("Control nature", "nature"), ("Control significance", "significance"),
        ("Recorded design effectiveness", "control_design_effectiveness"),
        ("IT dependent", "it_dependent"),
    )),
    ("Risk scoring and design gaps", "204969", 23, (
        ("Inherent impact", "inherent_impact"), ("Inherent likelihood", "inherent_likelihood"),
        ("Inherent risk score", "inherent_risk_score"), ("Inherent risk rating", "inherent_risk_rating"),
        ("Preliminary residual risk", "preliminary_residual_risk"),
        ("Preliminary residual rating", "preliminary_residual_rating"),
        ("Design gap", "design_gap"), ("Design gap type", "design_gap_type"),
        ("Design gap description", "design_gap_description", 45),
    )),
    ("IT assessment", "255763", 24, (
        ("Risk has IT dependency", "has_it_dependency"),
        ("System", "system_name", 32), ("Report", "report_name", 32),
        ("ITGC dependencies (JSON)", "itgc_dependency_type"),
        ("IPE validation level", "ipe_validation_level"),
        ("IT control reliability", "control_reliability"),
        ("Reliability downgraded", "reliability_downgraded"),
        ("Downgrade reason", "downgrade_reason", 50),
        ("Additional ITGC control required", "additional_itgc_control_required"),
        ("ITGC control description", "itgc_control_description", 52),
    )),
    ("Final residual risk and UC6 follow-up", "204969", 23, (
        ("Final residual risk", "final_residual_risk"), ("Final residual rating", "final_residual_rating"),
        ("Residual risk change", "residual_risk_change"), ("New risk flag", "new_risk_flag"),
        ("New risk description", "new_risk_description", 54),
        ("Generated UC6 risk IDs (JSON)", "generated_uc6_risk_ids"),
    )),
)

# Order and names follow the UC8 Office RCM table contract.
_UC8_COLUMNS = (
    ("Risk ID", "risk_id", 18), ("Risk", "risk_statement", 63),
    ("Inherent risk rating", "inherent_risk_rating", 22), ("Control ID", "control_id", 18),
    ("Control", "description", 63), ("Control owner", "control_owner", 27),
    ("Frequency", "frequency", 17), ("Source references", "source_references", 42),
    ("Risk category", "risk_category", 20), ("Execution type", "execution_type", 19),
    ("Control nature", "nature", 20), ("Evidence type", "evidence_type", 24),
    ("Control significance", "significance", 23),
    ("Recorded design effectiveness", "control_design_effectiveness", 26),
    ("IT control reliability", "control_reliability", 24),
)
_UC8_REQUIRED = {"risk_id", "risk_statement", "inherent_risk_rating", "control_id"}
_UC8_MAX_ROWS = 2_000
_MIB = 1024 * 1024


def _process_codes(input_data):
    """Keep only explicit display codes from the already bound UC1 process map."""
    codes = {}

    def code(record, key):
        if key not in record:
            return None
        value = record[key]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"explicit UC1 {key} must be non-empty text")
        return value

    for process in input_data.get("processes", []):
        pid = process["process_id"]
        parent_code = code(process, "process_code")
        codes[pid, ""] = parent_code, None
        for child in process.get("sub_processes", []):
            codes[pid, child["sub_process_id"]] = parent_code, code(child, "sub_process_code")
    return codes


def _occurrences(rcm, codes):
    for risk_index, risk in enumerate(rcm["risks"]):
        stage1, stage2, stage3 = (risk[f"stage{index}"] for index in (1, 2, 3))
        assessment_by_control = {row["control_id"]: row for row in stage3["controls_it_assessment"]}
        process_code, child_code = codes.get(
            (stage1["process_id"], stage1.get("sub_process_id", "")), (None, None)
        )
        for control_index, control in enumerate(stage2["controls"]):
            yield {
                **stage1, **stage2, **stage3, **control,
                **assessment_by_control.get(control["control_id"], {}),
                "risk_id": risk["risk_id"],
                "control_pointer": f"/risks/{risk_index}/stage2/controls/{control_index}",
                "process_code": process_code,
                "sub_process_code": child_code,
            }


def _write_row(sheet, position, values, widths, *, color=None, alternate=False):
    background = color or ("EDF4F7" if alternate else "FFFFFF")
    fill = PatternFill("solid", fgColor=background)
    font = Font(name="Calibri", size=11, bold=bool(color), color="FFFFFF" if color else "152E46")
    text_alignment = Alignment(horizontal="left", vertical="top", wrap_text=True, indent=1)
    number_alignment = Alignment(horizontal="center", vertical="top")
    line_count = 1
    for index, (value, width) in enumerate(zip(values, widths, strict=True), start=1):
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
            # Protect Excel's escaped-character syntax while keeping the JSON value exact.
            value = _EXCEL_ESCAPE.sub(lambda match: r"\u005f" + match[0][1:], value)
        cell = sheet.cell(position, index)
        if isinstance(value, str):
            if _LOSSY_XML_TEXT.search(value) or _EXCEL_ESCAPE.search(value):
                raise ValueError(f"{sheet.title}!{cell.coordinate} has text Excel cannot represent")
            if len(value.encode("utf-16-le")) // 2 > 32_767:
                raise ValueError(f"{sheet.title}!{cell.coordinate} exceeds Excel's text cell limit")
            cell.value = value
            cell.data_type = "s"
            line_count = max(line_count, sum(
                max(1, len(wrap(line, width=max(8, int(width * 0.9) - 2))))
                for line in value.splitlines() or [""]
            ))
        else:
            cell.value = value
        cell.fill = fill
        cell.font = font
        cell.alignment = number_alignment if isinstance(value, (int, float)) else text_alignment
    sheet.row_dimensions[position].height = min(409, max(23, 16 * line_count + 5))


def _format_table(sheet, widths, header_row, *, freeze):
    sheet.freeze_panes = freeze
    sheet.sheet_view.showGridLines = False
    sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(widths))}{sheet.max_row}"
    for position, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(position)].width = width


def _context_rows(rcm):
    yield "RCM version", "/rcm_version", rcm["rcm_version"]
    yield "Generated at", "/generated_at", rcm["generated_at"]
    context = rcm["context"]
    yield "Organization", "/context/organization_name", context["organization_name"]
    yield "Assessment period", "/context/assessment_period", context["assessment_period"]

    def pointer_key(key):
        return key.replace("~", "~0").replace("/", "~1")

    for category, appetite in context["risk_appetite"].items():
        yield "Risk appetite", f"/context/risk_appetite/{pointer_key(category)}", appetite
    for pid, process in context["processes"].items():
        pointer = f"/context/processes/{pointer_key(pid)}"
        yield "Process", f"{pointer}/process_name", process["process_name"]
        yield "Process description", f"{pointer}/description", process["description"]
        for index, child in enumerate(process["sub_processes"]):
            child_path = f"{pointer}/sub_processes/{index}"
            yield "Sub-process ID", f"{child_path}/sub_process_id", child["sub_process_id"]
            yield "Sub-process", f"{child_path}/sub_process_name", child["sub_process_name"]
            for offset, objective in enumerate(child["business_objectives"]):
                yield "Business objective (JSON)", f"{child_path}/business_objectives/{offset}", objective
    for index, warning in enumerate(rcm["warnings"]):
        yield "Warning", f"/warnings/{index}", warning
    for check, fields in rcm["quality_checks"].items():
        pointer = f"/quality_checks/{check}"
        yield "Quality check passed", f"{pointer}/passed", fields["passed"]
        for key, items in fields.items():
            if key != "passed":
                for index, item in enumerate(items):
                    yield "Quality check detail", f"{pointer}/{key}/{index}", item
    for key, value in rcm.get("uc6_evidence_binding", {}).items():
        yield "UC6 evidence binding", f"/uc6_evidence_binding/{key}", value


def _review(workbook, rows, rcm):
    sheet = workbook.active
    sheet.title = "RCM review"
    columns = []
    palette = []
    for group, color, default_width, fields in _REVIEW_GROUPS:
        start = len(columns) + 1
        columns.extend((label, key, widths[0] if widths else default_width)
                       for label, key, *widths in fields)
        end = len(columns)
        sheet.merge_cells(start_row=1, start_column=start, end_row=1, end_column=end)
        group_cell = sheet.cell(1, start, group)
        group_cell.font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
        group_cell.alignment = Alignment(vertical="center", indent=1)
        fill = PatternFill("solid", fgColor=color)
        for column in range(start, end + 1):
            sheet.cell(1, column).fill = fill
        palette.extend([fill] * len(fields))
    sheet.row_dimensions[1].height = 25
    labels, keys, widths = zip(*columns)
    _write_row(sheet, 2, labels, widths, color="193451")
    for cell, fill in zip(sheet[2], palette, strict=True):
        cell.fill = fill
    for position, row in enumerate(rows, start=3):
        _write_row(sheet, position, (row.get(key) for key in keys), widths, alternate=position % 2 == 0)
    _format_table(sheet, widths, 2, freeze="C3")

    context = workbook.create_sheet("Context")
    widths = (27, 55, 74)
    _write_row(context, 1, ("Field", "Canonical JSON pointer", "Value"), widths, color="193451")
    for position, row in enumerate(_context_rows(rcm), start=2):
        _write_row(context, position, row, widths, alternate=position % 2 == 0)
    _format_table(context, widths, 1, freeze="A2")


def _uc8_text(value, key):
    if value is None and key not in _UC8_REQUIRED:
        return None
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"UC8 cannot preserve an empty, padded or non-text {key!r}")
    return value


def _uc8(workbook, rows):
    sheet = workbook.active
    sheet.title = "RCM"
    labels, keys, widths = zip(*_UC8_COLUMNS)
    _write_row(sheet, 1, labels, widths, color="193451")
    seen = set()
    for position, row in enumerate(rows, start=2):
        if position > _UC8_MAX_ROWS + 1:
            raise ValueError(f"UC8 accepts at most {_UC8_MAX_ROWS} RCM rows")
        occurrence = row["risk_id"], row["control_id"]
        if occurrence in seen:
            raise ValueError("UC8 requires distinct risk/control occurrences")
        seen.add(occurrence)
        refs = row["source_references"]
        if any(not ref or ref != ref.strip() or ";" in ref for ref in refs):
            raise ValueError("UC8 cannot preserve empty, padded or semicolon-containing source references")
        values = (
            "; ".join(refs) if key == "source_references" else _uc8_text(row.get(key), key)
            for key in keys
        )
        _write_row(sheet, position, values, widths, alternate=position % 2 == 0)
    _format_table(sheet, widths, 1, freeze="C2")


def build_workbook(rcm, layout, input_data):
    workbook = Workbook()
    if layout == "uc8":
        _uc8(workbook, _occurrences(rcm, {}))
    else:
        _review(workbook, _occurrences(rcm, _process_codes(input_data)), rcm)
    with BytesIO() as pending:
        workbook.save(pending)
        if layout == "uc8":
            with ZipFile(pending) as parts:
                expanded = sum(part.file_size for part in parts.infolist())
            if pending.getbuffer().nbytes > 8 * _MIB or expanded > 32 * _MIB:
                raise ValueError("UC8 workbook exceeds its compressed or expanded size limit")
        return pending.getvalue()
