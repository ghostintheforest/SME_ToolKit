"""Consult Eater consultation parser v0.3.1.

extract_fields() remains compatible with the current ui/window.py.
parse_consultation() exposes consultation type, evidence and field states.
"""
import html
import re


FSA = r'\d{2}[A-Z]{1,2}\d{1,2}'
VIN = r'[A-HJ-NPR-Z0-9]{17}'


def normalize_message(text):
    text = html.unescape(text or '')
    text = re.sub(r'<\s*br\s*/?\s*>', '\n', text, flags=re.I)
    text = re.sub(r'</\s*(?:p|div|li|tr|h[1-6])\s*>', '\n', text, flags=re.I)
    text = re.sub(r'</?[A-Za-z][\w:-]*(?:\s+[^<>]*?)?\s*/?>', '', text)
    text = html.unescape(text)
    text = text.replace('\r\n', '\n').replace('\r', '\n').replace('\xa0', ' ')
    return '\n'.join(re.sub(r'[ \t]+', ' ', line).strip()
                     for line in text.split('\n')).strip()


def _values(text, patterns):
    found = []
    for pattern in patterns:
        found.extend(m.group(1).upper() for m in re.finditer(pattern, text, re.I | re.M))
    return sorted(set(found))


def _detect_type(text):
    # Require distinctive cues; avoid classifying every mention of Jira as a Jira consult.
    rules = {
        'Jira': [r'jira consultation', r'what fsa was the tsr submitted for',
                 r'which diagnostic tool is supported for this fsa',
                 r'did the technician perform(?:ed)? self.test'],
        'Transfer': [r'transfer consultation', r'reason behind transfer',
                     r'which tac group', r'mode of transfer'],
        'RVC': [r'rvc consultation', r'repair validation code',
                r'module being requested', r'components requiring a repair validation code'],
        'SPOC': [r'spoc consultation', r'question to the group',
                 r'your research findings', r'actions taken so far'],
    }
    scores = {kind: sum(bool(re.search(p, text, re.I)) for p in cues)
              for kind, cues in rules.items()}
    best = max(scores.values())
    winners = [kind for kind, score in scores.items() if score == best and score > 0]
    return winners[0] if len(winners) == 1 else 'Unknown'


def parse_consultation(message):
    text = normalize_message(message)
    tsrs = _values(text, [
        r'\b(?:contact\s*id|tsr(?:\s*(?:number|#|id))?|gtac(?:\s*(?:number|#|id))?)\s*[:#=\-]?\s*(\d{9})\b',
        r'^\s*(\d{9})\s*$'
    ])
    # An explicit template answer outranks recall mentions in the case narrative.
    # Multiple distinct answers to the explicit question still count as a conflict.
    explicit_fsas = _values(text, [
        rf'\bwhat fsa was the tsr submitted for\s*\??\s*[:#=\-]?\s*({FSA})\b',
    ])
    fsas = explicit_fsas or _values(text, [
        rf'\b(?:fsa\s*(?:#|number)?|recall\s*(?:#|number)?)\s*[:#=\-]?\s*({FSA})\b',
        rf'\bfsa\s*#?\s*\(if applicable\)\s*[:#=\-]?\s*({FSA})\b',
    ])
    tools = _values(text, [
        r'\b(?:diagnostic\s*tool|supported\s*tool|scan\s*tool)\s*[:#=\-]?\s*(FDRS|IDS)\b',
        r'\bwhich diagnostic tool is supported for this fsa\s*\??\s*[:#=\-]?\s*(FDRS|IDS)\b',
    ])
    vins = _values(text, [
        rf'\b(?:vin|vehicle identification number)\s*[:#=\-]?\s*({VIN})\b',
    ])
    kind = _detect_type(text)
    candidates = {'TSR': tsrs, 'FSA': fsas, 'Diagnostic tool': tools, 'VIN': vins}
    required = {
        'SPOC': {'TSR', 'FSA'},
        'RVC': {'TSR', 'FSA', 'VIN'},
        'Transfer': {'TSR', 'VIN'},
        'Jira': {'FSA', 'Diagnostic tool'},
        'Unknown': set(),
    }[kind]
    # A Jira consult may omit a contact ID in the template, so don't flag it as required.
    # A transfer may legitimately have no FSA.
    states = {}
    values = {}
    for name, matches in candidates.items():
        values[name] = matches[0] if len(matches) == 1 else ''
        states[name] = ('conflicting' if len(matches) > 1 else
                        'found' if matches else
                        'missing' if name in required else 'not provided / optional')
    return {'consult_type': kind, 'fields': values,
            'states': states, 'candidates': candidates, 'normalized_text': text}


def extract_fields(text):
    """Legacy return shape expected by the existing GUI."""
    values = parse_consultation(text)['fields']
    return {key: values[key] for key in ('TSR', 'FSA', 'Diagnostic tool')}
