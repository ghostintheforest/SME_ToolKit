"""Read-only APIM Software Update attempt check in PTS Vehicle History.

Caller confirms the VIN manually. This does not verify update success.
"""
import re
from datetime import date, timedelta
from playwright.sync_api import sync_playwright
from services.vehicle_history_check import date_candidates, pts_pages, select_date, date_from_label

CDP = 'http://127.0.0.1:9222'
EVENT_SELECTOR = '[id^="eventActionColumn-"]'
UPDATE = re.compile(r'(?:Accessory Protocol Interface Module\s*\[APIM\]|\[APIM\])\s*Software Update', re.I)


def _result(status, message, day=None, event=None, checked=0):
    return {'status': status, 'message': message,
            'session_date': str(day) if day else None,
            'event': event, 'sessions_checked': checked}


def _events(page):
    found = []
    for frame in page.frames:
        try:
            locator = frame.locator(EVENT_SELECTOR)
            for index in range(locator.count()):
                cell = locator.nth(index)
                if cell.is_visible():
                    found.append((cell.get_attribute('id') or '',
                                  ' '.join(cell.inner_text(timeout=1000).split())))
        except Exception:
            continue
    return found


def _selected_session_date(page):
    for frame in page.frames:
        try:
            labels = frame.evaluate(r'''() => [...document.querySelectorAll('h1,h2,h3,h4,strong,b,span,div')]
              .filter(e => !e.children.length && /(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}/i.test(e.textContent || ''))
              .map(e => e.textContent.trim()).slice(0,5)''')
            for label in labels:
                dt = date_from_label(label)
                if dt:
                    return dt
        except Exception:
            continue
    return None


def _wait_for_events(page, day):
    for _ in range(25):
        if _selected_session_date(page) == day:
            break
        page.wait_for_timeout(300)
    else:
        return False, 'Selected session date not confirmed'
    page.wait_for_timeout(1500)
    previous, stable = None, 0
    for _ in range(20):
        events = _events(page)
        signature = tuple(events)
        stable = stable + 1 if events and signature == previous else 0
        if stable >= 2:
            return True, events
        previous = signature
        page.wait_for_timeout(350)
    return False, 'Vehicle History event rows did not stabilize'


def check_apim_update(vin=None, days=10):
    """Find a recorded APIM update attempt in the newest recent session.

    Status: found, not_found, or unable_to_verify. Does not expand or
    launch a programming operation, or infer completion from event presence.
    """
    try:
        window = max(1, min(int(days), 10))
    except (ValueError, TypeError):
        window = 10
    today = date.today()
    oldest = today - timedelta(days=window - 1)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(CDP, timeout=10000)
            pages = pts_pages(browser)
            if len(pages) != 1:
                return _result('unable_to_verify', f'Expected one PTS tab; found {len(pages)}')
            page = pages[0]
            # date_candidates() returns (date, frame, label), not four values.
            days_found = sorted({d for d, _, _ in date_candidates(page)
                                 if oldest <= d <= today}, reverse=True)
            if not days_found:
                return _result('unable_to_verify', 'No recent Vehicle History session dates found')
            checked = 0
            for day in days_found:
                choices = [(frame, label) for d, frame, label in date_candidates(page) if d == day]
                if not choices:
                    return _result('unable_to_verify', 'Session date link disappeared', day, checked=checked)
                frame, label = min(choices, key=lambda pair: len(pair[1]))
                ok, reason = select_date(frame, label)
                if not ok:
                    return _result('unable_to_verify', 'Could not select date: ' + reason, day, checked=checked)
                ready, events = _wait_for_events(page, day)
                if not ready:
                    return _result('unable_to_verify', events, day, checked=checked)
                checked += 1
                matches = [(event_id, title) for event_id, title in events if UPDATE.search(title)]
                if matches:
                    event_id, title = matches[-1]
                    return _result('found', 'APIM Software Update attempt recorded; completion not assessed',
                                   day, {'id': event_id, 'title': title}, checked)
            return _result('not_found', 'No APIM Software Update event in checked sessions', checked=checked)
    except Exception as exc:
        return _result('unable_to_verify', 'APIM update check failed: ' + type(exc).__name__)
