

"""CVSQ tab automation for Consult Eater.

Uses the shared Edge CDP session. Selectors include accessible-name fallbacks
because CVSQ's page controls can change between deployments.
"""
import re
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from services.edge_session import register_owned_tab, edge_context, ensure_edge, find_tab, open_tab

CVSQ_URL = 'https://cvsq-orchestrator-ui-app-889918314308.us-central1.run.app/home'
CVSQ_HOST = 'https://cvsq-orchestrator-ui-app-889918314308.us-central1.run.app'
VIN_PATTERN = r'[A-HJ-NPR-Z0-9]{17}'


def _vin_field(page):
    candidates = [
        page.get_by_role('textbox', name=re.compile(r'vehicle identification number|\bvin\b', re.I)),
        page.locator('input#vinInput'),
        page.locator('input[placeholder*="VIN" i]'),
        page.locator('input[aria-label*="VIN" i]'),
        page.locator('input[type="text"]'),
    ]
    for candidate in candidates:
        if candidate.count() == 1 and candidate.first.is_visible():
            return candidate.first
    raise RuntimeError('CVSQ VIN field not uniquely identified. Inspect the input element in DevTools.')


def _submit(page, field):
    buttons = [
        page.get_by_role('button', name=re.compile(r'^search$', re.I)),
        page.locator('#searchBtn'),
        page.locator('button[type="submit"]'),
    ]
    for button in buttons:
        if button.count() == 1 and button.first.is_visible() and button.first.is_enabled():
            button.first.click(timeout=5000)
            return
    # The screenshot indicates Enter can submit. Use only when no enabled button exists.
    field.press('Enter', timeout=5000)


def open_cvsq(vin):
    vin = (vin or '').strip().upper()
    if not re.fullmatch(VIN_PATTERN, vin):
        return {'status': 'error', 'message': 'Invalid VIN format.'}
    try:
        launched = ensure_edge(start_url=CVSQ_URL) == 'launched'
        with edge_context() as context:
            page = find_tab(context, CVSQ_HOST) if launched else None
            if page is None:
                page = open_tab(context, CVSQ_URL)
            elif launched:
                register_owned_tab(context, page)
            page.wait_for_load_state('domcontentloaded', timeout=15000)
            # Allow a SPA to finish mounting its form.
            field = None
            for _ in range(15):
                try:
                    field = _vin_field(page)
                    break
                except RuntimeError:
                    page.wait_for_timeout(1000)
            if field is None:
                raise RuntimeError('VIN input not found after page loaded.')
            field.click(timeout=5000)
            field.fill(vin, timeout=5000)
            field.dispatch_event('input')
            field.dispatch_event('change')
            actual = field.input_value(timeout=5000).strip().upper()
            if actual != vin:
                return {'status': 'error', 'message': f'CVSQ VIN entry did not persist (field value length {len(actual)}).'}
            _submit(page, field)
        return {'status': 'opened', 'message': 'CVSQ VIN entered and search submitted.'}
    except PlaywrightTimeoutError:
        return {'status': 'error', 'message': 'CVSQ timed out waiting for the page or search control.'}
    except Exception as error:
        return {'status': 'error', 'message': f'CVSQ: {type(error).__name__}: {error}'}



