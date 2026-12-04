

"""GTAC phone form, opened and read inside the shared Edge window.

v0.2.3: replaces webbrowser + pywinauto window reading. The phone form now
opens as a tab beside PTS and CVSQ, and the VIN is read straight from the
page, so it no longer depends on which tab or window is in front.
"""
import re

from services.edge_session import register_owned_tab, EdgeSessionError, edge_context, ensure_edge, find_tab, open_tab

GTAC_BASE_URL = "https://www.gtac.dealerconnection.com/tsr-se-edit"

TSR_PATTERN = r"[0-9]{9}"
VIN_PATTERN = r"[A-HJ-NPR-Z0-9]{17}"

PAGE_TSR_PATTERN = r"\bTSR\s*[-:#]?\s*([0-9]{9})\b"
PAGE_VIN_PATTERN = r"(?<![A-Z0-9])([A-HJ-NPR-Z0-9]{17})(?![A-Z0-9])"


def is_valid_tsr(tsr):
    """Return True when the value is a nine-digit TSR."""
    return bool(re.fullmatch(TSR_PATTERN, tsr.strip()))


def is_valid_vin(vin):
    """Return True when the value has a basic VIN format."""
    return bool(re.fullmatch(VIN_PATTERN, vin.strip().upper()))


def build_phone_form_url(tsr):
    """Build the GTAC phone-form URL for a TSR."""
    tsr = tsr.strip()
    if not is_valid_tsr(tsr):
        raise ValueError("TSR must contain exactly nine digits.")
    return f"{GTAC_BASE_URL}?contactId={tsr}&type=phoneForm&activeIndex=0"


def _looks_like_vin(value):
    """A real VIN has both letters and digits. Filters out long number strings."""
    return any(c.isalpha() for c in value) and any(c.isdigit() for c in value)


def _find_gtac_tab(context, tsr):
    """Newest tab showing this TSR's GTAC page, or None."""
    for page in reversed(context.pages):
        url = page.url
        if url.startswith(GTAC_BASE_URL) and f"contactId={tsr}" in url:
            return page
    return None


def open_phone_form(tsr):
    """Open the GTAC phone form as a tab. Runs on the browser worker.

    Returns {"status": "opened" | "invalid" | "error", "tsr": str, "message": str}
    """
    tsr = tsr.strip()
    if not is_valid_tsr(tsr):
        return {"status": "invalid", "tsr": tsr, "message": "Enter a valid nine-digit TSR."}

    try:
        url = build_phone_form_url(tsr)
        if ensure_edge(start_url=url) == "launched":
            with edge_context() as context:
                page = find_tab(context, url)
                if page is not None:
                    register_owned_tab(context, page)
            return {"status": "opened", "tsr": tsr,
                    "message": f"Phone form opened for TSR {tsr}."}
        with edge_context() as context:
            open_tab(context, url)
        return {"status": "opened", "tsr": tsr, "message": f"Phone form opened for TSR {tsr}."}
    except EdgeSessionError as error:
        return {"status": "error", "tsr": tsr, "message": str(error)}
    except Exception as error:
        return {"status": "error", "tsr": tsr,
                "message": f"Could not open GTAC: {type(error).__name__}"}


def read_gtac_page(tsr):
    """Read visible TSR and VIN values from this TSR's GTAC tab.

    Returns {"status": "read" | "tab_not_found" | "error",
             "tsrs": set, "vins": set, "message": str}
    """
    try:
        with edge_context() as context:
            page = _find_gtac_tab(context, tsr)
            if page is None:
                return {"status": "tab_not_found", "tsrs": set(), "vins": set(),
                        "message": "GTAC tab not found yet."}
            text = page.inner_text("body", timeout=3000).upper()
    except EdgeSessionError as error:
        return {"status": "error", "tsrs": set(), "vins": set(), "message": str(error)}
    except Exception as error:
        # Page still loading or navigating: treat as not ready rather than failed.
        return {"status": "tab_not_found", "tsrs": set(), "vins": set(),
                "message": f"GTAC page not ready ({type(error).__name__})."}

    tsrs = set(re.findall(PAGE_TSR_PATTERN, text))
    vins = {v for v in re.findall(PAGE_VIN_PATTERN, text) if _looks_like_vin(v)}
    return {"status": "read", "tsrs": tsrs, "vins": vins, "message": "GTAC page read."}


def capture_vehicle(expected_tsr):
    """Capture a VIN only when the GTAC tab matches the expected TSR.

    Returns {"status": "success" | "waiting" | "mismatch" | "multiple_vins" | "error",
             "vin": str, "message": str}
    """
    expected_tsr = expected_tsr.strip()
    if not is_valid_tsr(expected_tsr):
        return {"status": "error", "vin": "", "message": "The expected TSR is invalid."}

    page_result = read_gtac_page(expected_tsr)

    if page_result["status"] == "tab_not_found":
        return {"status": "waiting", "vin": "", "message": page_result["message"]}
    if page_result["status"] == "error":
        return {"status": "error", "vin": "", "message": page_result["message"]}

    page_tsrs = page_result["tsrs"]
    page_vins = page_result["vins"]

    if expected_tsr not in page_tsrs:
        if page_tsrs:
            return {"status": "mismatch", "vin": "",
                    "message": f"The open GTAC page does not match TSR {expected_tsr}."}
        return {"status": "waiting", "vin": "", "message": "The TSR is not visible on the page yet."}

    if len(page_vins) == 1:
        return {"status": "success", "vin": next(iter(page_vins)),
                "message": "Vehicle information captured."}
    if len(page_vins) > 1:
        return {"status": "multiple_vins", "vin": "",
                "message": "Multiple VIN candidates were found. No VIN was selected."}
    return {"status": "waiting", "vin": "", "message": "The VIN is not visible on the page yet."}



