"""FSA-specific UI eligibility and manually verified checklist selection.

Showing a verification option is not an approval or proof that a procedure
is required for the particular vehicle/concern.
"""

CHECKLISTS_26S09 = {
    'APIM': (
        ('APIM01', 'APIM Reset with Clear User Data confirmed'),
        ('APIM02', 'Option 2: Remove Voice Application attempted'),
        ('APIM03', 'APIM update retry and result documented'),
    ),
    'TCU': (
        ('TCU01', 'Exact TCU programming error documented'),
        ('TCU02', 'Resource ID version checked in Vehicle History'),
        ('TCU03', 'If Resource ID below 56.0, FDRS reinstall and retry result confirmed'),
    ),
}

# Candidate FSA applicability for displaying a manual verification option.
# Conditional entries require symptom/procedure review before using results.
APIM_RESET_RULES = {
    '22S14': {'conditional': False},
    '25S28': {'conditional': False},
    '25S49': {'conditional': False},
    '26S09': {'conditional': False},
    '26C11': {'conditional': True},
    '25S72': {'conditional': True},
}


def apim_reset_option(fsa):
    """Return visibility metadata for the APIM reset check button.

    This does not establish that Clear User Data is the exact required reset
    for a particular FSA, symptom, or software path.
    """
    key = str(fsa or '').strip().upper()
    rule = APIM_RESET_RULES.get(key)
    return {
        'visible': rule is not None,
        'conditional': bool(rule and rule['conditional']),
        'fsa': key,
    }


def select_checklist(fsa, cvsq_result):
    """Return a selection based only on the first CVSQ module for 26S09."""
    if str(fsa).strip().upper() != '26S09':
        return None
    if not isinstance(cvsq_result, dict) or cvsq_result.get('status') != 'success':
        return {'title': '26S09 | CVSQ unavailable', 'items': ()}
    sequences = (cvsq_result.get('data') or {}).get('sequences') or []
    modules = [m.get('module', '').strip().upper()
               for seq in sequences if isinstance(seq, dict)
               for m in (seq.get('modules') or []) if isinstance(m, dict)
               and isinstance(m.get('module'), str)]
    if not modules:
        return {'title': '26S09 | No CVSQ modules', 'items': ()}
    first = modules[0]
    if first not in CHECKLISTS_26S09:
        return {'title': f'26S09 | {first or "Unknown"}: Manual review required', 'items': ()}
    return {'title': f'26S09 | {first} checklist', 'items': CHECKLISTS_26S09[first]}
