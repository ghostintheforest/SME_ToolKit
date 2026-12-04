
"""Open PTS and optionally check SVC and capture the vehicle diagnostic tool.

The diagnostic-tool result is returned as ``diagnostic_tool`` (FDRS/IDS or '').
No GUI changes are required to keep existing callers working.
"""

import re
from urllib.parse import parse_qs, urlparse

from services.edge_session import EdgeSessionError, edge_context, ensure_edge, register_owned_tab
from services.fsa_api import decode_svc_inputs, validate_fsa, verify_captured_vin

PTS_BASE_URL = "https://www.fordtechservice.dealerconnection.com/"
VIN_PATTERN = r"[A-HJ-NPR-Z0-9]{17}"
DECODE_TIMEOUT_MS = 15000
TOOL_TIMEOUT_MS = 6000


def build_pts_url(vin):
    vin = vin.strip().upper()
    if not re.fullmatch(VIN_PATTERN, vin):
        raise ValueError("Invalid VIN format.")
    return f"{PTS_BASE_URL}?comefrom=HOT&params={vin}"


def _matches_decode(response, vin):
    parsed = urlparse(response.url)
    if (parsed.scheme.lower() != 'https'
            or parsed.netloc.lower() != urlparse(PTS_BASE_URL).netloc.lower()
            or parsed.path.rstrip('/').rsplit('/', 1)[-1].lower() != 'decodevehicle'
            or response.status != 200):
        return False
    return [value.upper() for value in parse_qs(parsed.query).get('vin', [])] == [vin]


def _matches_diagnostic_tool(response, vin):
    parsed = urlparse(response.url)
    if (parsed.scheme.lower() != 'https'
            or parsed.netloc.lower() != urlparse(PTS_BASE_URL).netloc.lower()
            or parsed.path.rstrip('/').rsplit('/', 1)[-1].lower() != 'diagnostictoolversion'
            or response.status != 200):
        return False
    return [value.upper() for value in parse_qs(parsed.query).get('vin', [])] == [vin]


def _read_diagnostic_tool(response):
    """Accept a plain-text or JSON string response, but never guess a tool."""
    try:
        payload = response.json()
    except Exception:
        try:
            payload = response.text()
        except Exception:
            return ''
    if isinstance(payload, str):
        value = payload.strip().strip('"').upper()
        return value if value in ('FDRS', 'IDS', 'FJDS') else ''
    # A future response format can be supported after its structure is verified.
    return ''


def _check_svc(context, decode, vin, fsa):
    try:
        decode_svc_inputs(decode, vin)
    except ValueError:
        return 'Unable to verify (PTS vehicle details did not match or were incomplete).', []
    page = None
    try:
        page = context.new_page()
        verification = verify_captured_vin(vin, fsa, page=page, decode_payload=decode)
        status = verification['svc_status']
        raw_modules = verification.get('result', {}).get('modules', [])
        modules = [m.strip().upper() for m in raw_modules if isinstance(m, str) and m.strip()] if isinstance(raw_modules, list) else []
        if status not in ('Complete', 'Not Complete', 'Unable to verify'):
            status = 'Unable to verify'
        return status, modules
    except Exception:
        return 'Unable to verify (PTS Software Verification did not return a usable result).', []
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass


def _open_pts_with_capture(url, vin, fsa):
    """Listen before navigation so both automatic requests can be captured."""
    launched = ensure_edge(start_url='about:blank') == 'launched'
    with edge_context() as context:
        page = next((tab for tab in context.pages if tab.url == 'about:blank'), None) if launched else None
        if page is None:
            page = context.new_page()
        # PTS is a Consult Eater-created tab, including the blank tab launched
        # with our dedicated Edge profile. Register its exact CDP target so
        # Clear closes it without touching unrelated Edge tabs.
        register_owned_tab(context, page)
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        diagnostic_responses = []

        def on_response(response):
            if _matches_diagnostic_tool(response, vin):
                diagnostic_responses.append(response)

        page.on('response', on_response)
        navigated = False
        decode = None
        svc = 'Waiting for an FSA.' if not fsa else 'Unable to verify (PTS vehicle decode was not captured).'
        svc_modules = []
        try:
            if fsa:
                try:
                    with page.expect_response(lambda reply: _matches_decode(reply, vin),
                                              timeout=DECODE_TIMEOUT_MS) as captured:
                        page.goto(url, wait_until='domcontentloaded', timeout=45000)
                        navigated = True
                    decode = captured.value.json()
                except PlaywrightTimeout:
                    if not navigated:
                        raise
                except ValueError:
                    if not navigated:
                        raise
                    svc = 'Unable to verify (PTS vehicle decode was not readable).'
                except Exception:
                    if not navigated:
                        raise
                    svc = 'Unable to verify (PTS vehicle decode could not be read).'
            else:
                page.goto(url, wait_until='domcontentloaded', timeout=45000)
                navigated = True

            # The request fires automatically but may complete after DOMContentLoaded.
            if not diagnostic_responses:
                try:
                    page.wait_for_response(lambda reply: _matches_diagnostic_tool(reply, vin),
                                           timeout=TOOL_TIMEOUT_MS)
                except (PlaywrightTimeout, AttributeError):
                    # Playwright versions without wait_for_response use a bounded event loop.
                    if not diagnostic_responses:
                        page.wait_for_timeout(TOOL_TIMEOUT_MS if not hasattr(page, 'wait_for_response') else 100)
            diagnostic_tool = _read_diagnostic_tool(diagnostic_responses[-1]) if diagnostic_responses else ''
        finally:
            page.remove_listener('response', on_response)

        if fsa and decode is not None:
            svc, svc_modules = _check_svc(context, decode, vin, fsa)
    return {'status': 'opened', 'message': 'PTS opened.', 'svc_status': svc,
            'diagnostic_tool': diagnostic_tool, 'svc_modules': svc_modules}


def open_pts(vin, fsa=None):
    """Run on the browser worker; preserve existing status and SVC keys."""
    try:
        url = build_pts_url(vin)
        vin = vin.strip().upper()
        svc = 'Waiting for an FSA.'
        if fsa:
            try:
                fsa = validate_fsa(fsa)
            except ValueError:
                svc = 'Waiting for a valid FSA.'
                fsa = None
        result = _open_pts_with_capture(url, vin, fsa)
        if svc == 'Waiting for a valid FSA.':
            result['svc_status'] = svc
        return result
    except (ValueError, EdgeSessionError) as error:
        return {'status': 'error', 'message': str(error),
                'svc_status': 'Unable to verify (PTS did not open).', 'diagnostic_tool': ''}
    except Exception as error:
        return {'status': 'error', 'message': f'PTS failed: {type(error).__name__}',
                'svc_status': 'Unable to verify (PTS could not finish loading).',
                'diagnostic_tool': ''}





