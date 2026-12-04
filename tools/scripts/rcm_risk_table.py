"""Convert one reviewed UC2–UC5 risk table into the existing RCM input contract."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import re

from rcm_builder import parse_context
from rcm_uc6_matrix import _write_new, read_json


MAX_TABLE_BYTES = 2 * 1024 * 1024
COLUMNS = ('use_case', 'source_reference', 'process_id', 'sub_process_id', 'objective',
           'cause', 'event', 'impact', 'risk_category')
USE_CASES = {'UC2', 'UC3', 'UC4', 'UC5'}
CATEGORIES = {'Financial', 'Operational', 'IT', 'Compliance', 'Fraud', 'Strategic'}
SEPARATOR = re.compile(r':?-{3,}:?')


def cells(line: str, number: int) -> list[str]:
    text = line.strip()
    if not text.startswith('|') or not text.endswith('|'):
        raise ValueError(f'line {number}: expected a complete pipe-delimited table row')
    parts = [part.strip() for part in text[1:-1].split('|')]
    if len(parts) != len(COLUMNS) or any(not part for part in parts):
        raise ValueError(f'line {number}: each declared column needs exactly one value')
    return parts


def process_index(context: dict) -> dict[tuple[str, str], dict[str, str]]:
    engagement = context.get('context', {})
    if set(context) - {'context', 'processes'} or not isinstance(engagement, dict):
        raise ValueError('UC1 file must contain only an optional context and the processes list')
    if not isinstance(engagement.get('risk_appetite', {}), dict):
        raise ValueError('UC1 context risk_appetite must be an object')
    processes = parse_context(context, strict_objectives=True)['processes']
    if not processes:
        raise ValueError('UC1 file must contain reviewed process and objective records')
    index = {}
    for pid, process in processes.items():
        for child in process['sub_processes']:
            key = (pid, child['sub_process_id'])
            objective_ids = {}
            for objective in child['business_objectives']:
                description = objective['objective_description']
                identifier = objective['objective_id']
                if objective_ids.setdefault(description, identifier) != identifier:
                    raise ValueError(f'UC1 objective description is ambiguous for {key!r}: {description!r}')
            index[key] = objective_ids
    return index



def convert(raw: bytes, source_name: str, context: dict) -> dict:
    if len(raw) > MAX_TABLE_BYTES:
        raise ValueError('risk table exceeds the 2 MiB input limit')
    lines = [(number, line.rstrip('\r')) for number, line in enumerate(raw.decode('utf-8-sig').split('\n'), 1)
             if line.strip()]
    if len(lines) < 3:
        raise ValueError('supply the table header, separator and at least one populated risk row')
    header, separator, *rows = lines
    if tuple(cells(header[1], header[0])) != COLUMNS:
        raise ValueError('risk table header differs from the documented field order')
    if not all(SEPARATOR.fullmatch(part) for part in cells(separator[1], separator[0])):
        raise ValueError(f'line {separator[0]}: invalid table separator')
    if any(n != separator[0] + offset + 1 for offset, (n, _) in enumerate(rows)) or separator[0] != header[0] + 1:
        raise ValueError('supply exactly one contiguous risk table')

    index = process_index(context)
    source_digest = sha256(raw).hexdigest()
    seen = set()
    cases = []
    source_rows = []
    for number, line in rows:
        fields = dict(zip(COLUMNS, cells(line, number), strict=True))
        use_case = fields.pop('use_case')
        reference, pid, cid = (fields[key] for key in ('source_reference', 'process_id', 'sub_process_id'))
        if use_case not in USE_CASES or fields['risk_category'] not in CATEGORIES:
            raise ValueError(f'line {number}: unsupported use case or risk category')
        objective_id = index.get((pid, cid), {}).get(fields['objective'])
        if objective_id is None:
            raise ValueError(f'line {number}: process, sub-process and objective do not match the reviewed UC1 map')
        identity = (use_case, reference, pid, cid, objective_id)
        if identity in seen:
            raise ValueError(f'line {number}: duplicate risk source occurrence for this business objective')
        seen.add(identity)
        source_rows.append({'use_case': use_case, 'source_reference': reference, 'process_id': pid,
                            'sub_process_id': cid, 'objective_id': objective_id, 'line': number})
        cases.append({'id': use_case, 'process_id': pid, 'sub_process_id': cid, 'objective': fields['objective'], 'risks': [fields]})
    return {**context, 'use_cases': cases,
            'metadata': {'source': source_name, 'source_sha256': source_digest, 'source_rows': source_rows,
                         'format': 'reviewed_rcm_risk_table'}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--table', type=Path, required=True)
    parser.add_argument('--uc1', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.table.open('rb') as stream:
            table = stream.read(MAX_TABLE_BYTES + 1)
        result = convert(table, args.table.name, read_json(args.uc1))
        _write_new(args.out, result)
    except (OSError, TypeError, ValueError) as error:
        parser.error(f'{error}; no new output written')


if __name__ == '__main__':
    main()
