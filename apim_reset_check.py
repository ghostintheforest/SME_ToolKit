"""Read-only APIM Clear User Data evidence check in PTS Vehicle History.

The caller must confirm the correct VIN in PTS; vin is not independently
validated. No vehicle operation is initiated by this module.
"""
import re
from datetime import date, timedelta

from playwright.sync_api import sync_playwright
from services.vehicle_history_check import date_candidates, pts_pages, select_date

CDP = 'http://127.0.0.1:9222'
ACTION = re.compile(r'(reset.*(?:accessory protocol interface module|sync\s*/\s*apim)|apim.*reset)', re.I)
QUESTION = re.compile(r'select the desired function', re.I)
ANSWER = re.compile(r'selected response\s*:\s*2\b', re.I)
SELECTED = re.compile(r'clear all user data selected', re.I)
SUCCESS = re.compile(r'\bDSP DEBUG>\s*Success\b', re.I)
FINISHED = re.compile(r'\[APPLICATION\]\{[^\n}]*status=FINISHED', re.I)
EVENT_SELECTOR = '[id^="eventActionColumn-"]'


def _result(status, message, day=None):
    return {'status': status, 'message': message,
            'session_date': str(day) if day else None}


def evaluate_log(text, rows=()):
    """Verify Option 2 and Procedure Completed in the visible reset table."""
    selected = any(QUESTION.search(r.get('question', '')) and
                   ANSWER.search(r.get('outcome', '')) for r in rows)
    completed = any(re.search(r'procedure\s+completed\.?', r.get('question', ''), re.I)
                    for r in rows)
    if selected and completed:
        return 'found', 'Clear User Data Option 2 and Procedure Completed recorded'
    if selected:
        return 'not_verified', 'Option 2 recorded; Procedure Completed not found'
    match = SELECTED.search(text)
    if match:
        after = text[match.end():]
        if SUCCESS.search(after) and FINISHED.search(after):
            return 'found', 'Clear User Data selected; success and finished recorded'
        return 'not_verified', 'Clear User Data selected; completion not verified'
    return 'not_verified', 'Option 2 not found in APIM reset table'


def _extract_log(frame):
    """Read PTS Question and Outcome/Parameter columns as separate cells."""
    return frame.evaluate(r'''() => {
      const norm = s => (s || '').replace(/\s+/g, ' ').trim();
      const matches = [];
      for (const table of document.querySelectorAll('table')) {
        if (!table.getClientRects().length) continue;
        const header = [...table.querySelectorAll('tr')].find(tr => {
          const cells = [...tr.children].map(c => norm(c.innerText).toLowerCase());
          return cells.includes('question') && cells.some(c => c.includes('outcome'));
        });
        if (!header) continue;
        const names = [...header.children].map(c => norm(c.innerText).toLowerCase());
        const qi = names.indexOf('question');
        const oi = names.findIndex(c => c.includes('outcome'));
        for (const tr of table.querySelectorAll('tr')) {
          const cells = [...tr.children].filter(c => /^(TD|TH)$/.test(c.tagName));
          if (cells.length <= Math.max(qi, oi)) continue;
          matches.push({question: norm(cells[qi].innerText), outcome: norm(cells[oi].innerText)});
        }
      }
      return {text: matches.map(r => r.question + ' ' + r.outcome).join('\n'), rows: matches};
    }''')


def _open_app_log(frame):
    """Open only an unambiguous App Log View control in the selected frame."""
    return frame.evaluate(r'''() => {
      const leaves = [...document.querySelectorAll('td,div,span')].filter(
        e => e.children.length === 0 && (e.textContent || '').trim() === 'App Log');
      const buttons = new Set();
      for (const leaf of leaves) {
        let el = leaf;
        for (let n = 0; n < 6 && el; n++, el = el.parentElement) {
          const found = [...el.querySelectorAll('button,a,[role="button"]')].filter(
            b => (b.innerText || '').trim() === 'View');
          if (found.length === 1) {buttons.add(found[0]); break;}
        }
      }
      if (buttons.size !== 1) return false;
      [...buttons][0].click();
      return true;
    }''')


def _event_count(page):
    total = 0
    for frame in page.frames:
        try:
            total += frame.locator(EVENT_SELECTOR).count()
        except Exception:
            pass
    return total


def _wait_for_events(page):
    """Wait for AngularJS event rows after selecting a session.

    Same readiness heuristic as the successful Clear and Retest service.
    Returns (ready, count), never interprets an empty table as no APIM reset.
    """
    page.wait_for_timeout(1500)
    stable = 0
    previous = None
    for _ in range(20):
        count = _event_count(page)
        stable = stable + 1 if count > 0 and count == previous else 0
        if stable >= 2:
            return True, count
        previous = count
        page.wait_for_timeout(350)
    return False, previous or 0


def _matching_actions(page):
    actions = []
    for frame in page.frames:
        try:
            locator = frame.locator(EVENT_SELECTOR)
            for index in range(locator.count()):
                row = locator.nth(index)
                if ACTION.search(row.inner_text(timeout=1000)):
                    actions.append((frame, row))
        except Exception:
            continue
    return actions


def _evidence_visible(frame):
    evidence = _extract_log(frame)
    return evidence, bool(SELECTED.search(evidence['text']) or
                          any(QUESTION.search(r['question']) for r in evidence['rows']))


def _read_reset(page, frame, row, day):
    """Expand one event and read its inline Question/Outcome table first."""
    try:
        event_id = row.get_attribute('id') or 'APIM event'
        row.scroll_into_view_if_needed(timeout=3000)
        row.click(timeout=5000)
    except Exception as exc:
        return _result('unable_to_verify',
                       f'APIM reset click failed: {type(exc).__name__}', day)

    # PTS displays the Question/Outcome table INLINE immediately below
    # the event. App Log > View is optional, not the first verification step.
    for _ in range(20):
        page.wait_for_timeout(300)
        try:
            evidence, visible = _evidence_visible(frame)
            if visible:
                status, message = evaluate_log(evidence['text'], evidence['rows'])
                return _result(status, message, day)
        except Exception:
            pass

    # Only try View if inline evidence did not render.
    opened = False
    for _ in range(8):
        try:
            if _open_app_log(frame):
                opened = True
                break
        except Exception:
            pass
        page.wait_for_timeout(250)
    if not opened:
        return _result('unable_to_verify',
                       f'{event_id}: click completed but inline reset details and App Log View were not found', day)
    for _ in range(20):
        page.wait_for_timeout(250)
        for candidate in page.frames:
            try:
                evidence, visible = _evidence_visible(candidate)
                if visible:
                    status, message = evaluate_log(evidence['text'], evidence['rows'])
                    return _result(status, message, day)
            except Exception:
                continue
    return _result('unable_to_verify', f'{event_id}: App Log View opened but no reset evidence appeared', day)


def check_apim_clear_user_data(vin=None, days=10):
    """Inspect newest recent matching APIM reset without changing the vehicle."""
    try:
        window = max(1, min(int(days), 10))
    except (ValueError, TypeError):
        window = 10
    today = date.today()
    oldest = today - timedelta(days=window-1)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(CDP, timeout=10000)
            pages = pts_pages(browser)
            if len(pages) != 1:
                return _result('unable_to_verify', f'Expected one PTS tab; found {len(pages)}')
            page = pages[0]
            found_dates = sorted({d for d, _, _ in date_candidates(page)
                                  if oldest <= d <= today}, reverse=True)
            if not found_dates:
                return _result('unable_to_verify', 'No recent VH session dates found')
            for day in found_dates:
                candidates = [(f, label) for d, f, label in date_candidates(page) if d == day]
                if not candidates:
                    return _result('unable_to_verify', 'Session date link disappeared', day)
                frame, label = min(candidates, key=lambda item: len(item[1]))
                ok, reason = select_date(frame, label)
                if not ok:
                    return _result('unable_to_verify', 'Could not select date: '+reason, day)
                ready, count = _wait_for_events(page)
                if not ready:
                    return _result('unable_to_verify',
                                   f'{day}: Vehicle History event rows did not stabilize ({count} rows)', day)
                actions = _matching_actions(page)
                if not actions:
                    continue
                # PTS can show multiple resets in one session (e.g. sequences 2 and 3).
                # Try the last displayed reset first, then earlier resets if unreadable.
                failure = None
                for frame, row in reversed(actions):
                    outcome = _read_reset(page, frame, row, day)
                    if outcome['status'] != 'unable_to_verify':
                        return outcome
                    failure = outcome
                return failure
            return _result('not_found', 'No APIM reset found in recent loaded sessions')
    except Exception as exc:
        return _result('unable_to_verify', 'APIM check failed: '+type(exc).__name__)
