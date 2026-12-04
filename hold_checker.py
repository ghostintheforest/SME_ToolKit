"""Consult Eater hold tracker, supporting Full/Partial/Escalation/Resolved.

This returns the legacy status keys used by ui/window.py, plus the new
classification in `category`. A GUI update is needed to display the category.
"""
import csv
import re
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / 'data' / 'fsa_holds.csv'
VALID_CATEGORIES = {'full', 'partial', 'escalation', 'resolved'}


def check_hold(fsa):
    fsa = (fsa or '').strip().upper()
    empty = {'affected': '', 'release': '', 'notes': '', 'category': ''}
    if not re.fullmatch(r'\d{2}[A-Z]{1,2}\d{1,2}', fsa):
        return {'status': 'invalid', **empty}
    try:
        with DATA_FILE.open(newline='', encoding='utf-8-sig') as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames or not {'FSA', 'Status', 'Affected', 'Release', 'Notes'}.issubset(reader.fieldnames):
                return {'status': 'error', **empty}
            records = [row for row in reader if (row.get('FSA') or '').strip().upper() == fsa]
    except (OSError, csv.Error):
        return {'status': 'error', **empty}
    if not records:
        return {'status': 'not_listed', **empty}
    if len(records) != 1:
        return {'status': 'error', **empty, 'notes': 'Duplicate FSA entries found.'}
    row = records[0]
    category = (row.get('Status') or '').strip().lower()
    if category not in VALID_CATEGORIES:
        return {'status': 'error', **empty, 'notes': 'Unknown status category.'}
    return {
        'status': 'no_hold' if category == 'resolved' else 'hold',
        'category': category,
        'affected': (row.get('Affected') or '').strip(),
        'release': (row.get('Release') or '').strip(),
        'notes': (row.get('Notes') or '').strip(),
    }
