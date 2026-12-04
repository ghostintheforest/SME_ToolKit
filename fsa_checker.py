"""Approved FSA lookup and conservative diagnostic-tool precheck."""
import re
from pathlib import Path
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent.parent
APPROVED_FSA_FILE = BASE_DIR / "data" / "approved_fsa.pdf"
FSA_PATTERN = r"[0-9]{2}[A-Z]{1,2}[0-9]{1,2}"
_CODE = re.compile(rf"\b{FSA_PATTERN}\b", re.I)
_TOOL = re.compile(r"(?<![A-Z])(?:IDS\s*[/&+]\s*FDRS|FDRS\s*[/&+]\s*IDS|IDS|FDRS)(?![A-Z])", re.I)


def _read_entries():
    """Return code -> set of tool labels. None means no reliable label."""
    reader = PdfReader(APPROVED_FSA_FILE)
    entries = {}
    for page in reader.pages:
        text = page.extract_text() or ""
        if not text.strip():
            raise ValueError("Unreadable PDF page")
        for line in text.splitlines():
            codes = _CODE.findall(line.upper())
            if not codes:
                continue
            # Only associate a tool if exactly one FSA is on the line.
            # Multi-FSA lines are ambiguous and must not drive routing.
            labels = _TOOL.findall(line.upper()) if len(codes) == 1 else []
            label = None
            if len(labels) == 1:
                raw = re.sub(r"\s+", "", labels[0].upper())
                label = "IDS/FDRS" if "IDS" in raw and "FDRS" in raw else raw
            for code in codes:
                entries.setdefault(code, set()).add(label)
    if not entries:
        raise ValueError("No FSA codes found")
    return entries


def check_fsa(fsa):
    """Backward-compatible approval result: approved/not_found/invalid/error."""
    if not isinstance(fsa, str) or not re.fullmatch(FSA_PATTERN, fsa.strip().upper()):
        return "invalid"
    try:
        entries = _read_entries()
    except Exception:
        return "error"
    return "approved" if fsa.strip().upper() in entries else "not_found"


def precheck_diagnostic_tool(fsa):
    """Return dict with approval, tool, route and reason.

    route is IDS only when the PDF unambiguously labels that FSA IDS.
    Unknown/mixed entries never automatically skip SVC/CVSQ.
    """
    if not isinstance(fsa, str) or not re.fullmatch(FSA_PATTERN, fsa.strip().upper()):
        return {"approval": "invalid", "tool": "unknown", "route": "normal", "reason": "Invalid FSA"}
    code = fsa.strip().upper()
    try:
        entries = _read_entries()
    except Exception as exc:
        return {"approval": "error", "tool": "unknown", "route": "normal", "reason": f"PDF lookup failed: {exc}"}
    if code not in entries:
        return {"approval": "not_found", "tool": "unknown", "route": "normal", "reason": "FSA not listed"}
    labels = entries[code]
    if labels == {"IDS"}:
        return {"approval": "approved", "tool": "IDS", "route": "IDS", "reason": "IDS-only PDF label"}
    if labels == {"FDRS"}:
        return {"approval": "approved", "tool": "FDRS", "route": "FDRS", "reason": "FDRS-only PDF label"}
    if labels == {"IDS/FDRS"}:
        return {"approval": "approved", "tool": "IDS/FDRS", "route": "confirm_tool", "reason": "Mixed-tool campaign"}
    return {"approval": "approved", "tool": "unknown", "route": "normal", "reason": "Missing or ambiguous PDF tool label"}
