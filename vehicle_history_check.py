"""Read-only PTS Vehicle History Clear and Retest verification.
Run from BrowserWorker; requires authenticated PTS Vehicle History in Edge.
Recorded results do not establish a successful diagnostic outcome.
"""
import re
from datetime import date, datetime, timedelta
from playwright.sync_api import sync_playwright

CDP = 'http://127.0.0.1:9222'
PTS_HOST = 'fordtechservice.dealerconnection.com'
NEEDLE = 'All CMDTCs Clear and Retest'
DATE_RE = re.compile(r'\b(?:20\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]20\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+20\d{2})\b', re.I)


def date_from_label(text):
    match = DATE_RE.search(text or '')
    if not match:
        return None
    value = match.group(0).replace(',', '')
    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%m/%d/%Y', '%m-%d-%Y', '%m.%d.%Y', '%b %d %Y', '%B %d %Y'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def pts_pages(browser):
    return [p for c in browser.contexts for p in c.pages if not p.is_closed() and PTS_HOST in p.url.lower()]


def date_candidates(page):
    candidates = []
    for frame in page.frames:
        try:
            labels = frame.evaluate(r'''() => {
                const out=[];
                for (const el of document.querySelectorAll('a,button,[role="button"],[ng-click],[onclick]')) {
                    if (!el.getClientRects().length) continue;
                    const t=(el.innerText||'').trim().replace(/\s+/g,' ');
                    if (t.length>95 || !/(20\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[/.\-]\d{1,2}[/.\-]20\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2},? 20\d{2})/i.test(t)) continue;
                    out.push(t);
                }
                return [...new Set(out)].slice(0,100);
            }''')
            for label in labels:
                dt = date_from_label(label)
                if dt:
                    candidates.append((dt, frame, label))
        except Exception:
            continue
    return candidates


def select_date(frame, label):
    loc = frame.get_by_text(label, exact=True)
    if loc.count() != 1:
        return False, f'Ambiguous date label ({loc.count()} matches)'
    try:
        loc.click(timeout=5000)
        return True, 'clicked'
    except Exception as exc:
        return False, type(exc).__name__


def _result_links(page):
    found = []
    for frame in page.frames:
        try:
            links = frame.locator('[id="resultsTableLink"]').filter(has_text=re.compile(re.escape(NEEDLE), re.I))
            for i in range(links.count()):
                link = links.nth(i)
                if link.is_visible():
                    found.append((frame, link))
        except Exception:
            continue
    return found


def _self_test_actions(page):
    actions = []
    for frame in page.frames:
        try:
            loc = frame.locator('[id^="eventActionColumn-"]').filter(has_text=re.compile(r'^\s*Self Test\s*$', re.I))
            for i in range(loc.count()):
                el = loc.nth(i)
                if el.is_visible():
                    actions.append((frame, el))
        except Exception:
            continue
    return actions


def expand_self_tests(page):
    """Probe-style force-click, confirming a result appears after each action."""
    actions = _self_test_actions(page)
    errors = []

    def sequence(item):
        try:
            return int(item[1].get_attribute('id').rsplit('-', 1)[-1])
        except (AttributeError, ValueError, IndexError):
            return -1

    # The standalone probe succeeded by clicking a visible DIV and then
    # waiting for AngularJS. Do not interpret a successful click as expansion.
    for frame, action in sorted(actions, key=sequence, reverse=True):
        if _result_links(page):
            break
        event_id = action.get_attribute('id') or 'unknown'
        try:
            action.click(force=True, timeout=2000)
        except Exception as exc:
            errors.append(f'{event_id}: click {type(exc).__name__}')
            continue
        for _ in range(8):
            if _result_links(page):
                break
            page.wait_for_timeout(250)
        if not _result_links(page):
            errors.append(f'{event_id}: click completed but Clear and Retest did not appear')
    return len(actions), errors


def _selected_session_date(page):
    for frame in page.frames:
        try:
            labels = frame.evaluate(r'''() => [...document.querySelectorAll('h1,h2,h3,h4,strong,b,span,div')]
              .filter(el => !el.children.length && /(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}/i.test(el.textContent||''))
              .map(el => el.textContent.trim()).slice(0,5)''')
            for label in labels:
                dt = date_from_label(label)
                if dt:
                    return dt
        except Exception:
            continue
    return None


def open_retest_and_read(page):
    candidates = _result_links(page)
    if not candidates:
        return {'status':'unverified', 'reason':'No visible Clear and Retest result link found.'}
    ranked = []
    for position, (frame, link) in enumerate(candidates):
        try:
            label = link.inner_text(timeout=2000)
        except Exception:
            label = ''
        match = re.search(r'Last Updated\s+(\d{1,2}:\d{2}:\d{2}\s*[AP]M)', label, re.I)
        seconds = -1
        if match:
            try:
                t = datetime.strptime(match.group(1).upper().replace(' ', ''), '%I:%M:%S%p').time()
                seconds = t.hour*3600 + t.minute*60 + t.second
            except ValueError:
                pass
        ranked.append((seconds, position, frame, link))
    if len(ranked)>1 and all(item[0] == -1 for item in ranked):
        return {'status':'unverified', 'reason':'Multiple Clear and Retest entries without readable timestamps.'}
    _, _, frame, link = max(ranked, key=lambda item: (item[0],item[1]))
    target = link.get_attribute('data-target')
    if not target or not re.fullmatch(r'#[A-Za-z][A-Za-z0-9_-]*', target):
        return {'status':'unverified','reason':'Result link has no recognizable collapse target.'}
    try:
        is_open = frame.evaluate('''target => { const el=document.querySelector(target); return !!el && !!el.getClientRects().length && !!el.querySelector('div[id="selftestTable"]'); }''', target)
        if not is_open:
            link.click(timeout=5000)
    except Exception as exc:
        return {'status':'unverified','reason':f'Result click failed: {type(exc).__name__}'}
    for _ in range(24):
        try:
            result = frame.evaluate(r'''target => {
              const section=document.querySelector(target);
              if (!section) return {state:'target_missing'};
              const rows=[...section.querySelectorAll('div[id="selftestTable"]')];
              if (!rows.length) return {state:'rows_not_loaded'};
              const data=rows.map(row=>{
                const top=row.querySelector('[name^="selfTestEventTableRow-"]');
                if (!top) return null;
                const cell=s=>(top.querySelector(s)?.innerText||'').trim();
                const detail=top.querySelector('[name^="selfTestResultTableRow-"]');
                const ftst=[...(detail?.querySelectorAll('.dinull-div-row-ft-st-cell-width')||[])].map(x=>x.innerText.trim());
                return {module:cell('.st-results-table-column-2'),network:cell('.st-results-table-column-3'),
                  dtc:(detail?.querySelector('.dinull-div-row-saecode-cell-width')?.innerText||'').trim(),
                  failure_type:ftst[0]||'',status_byte:ftst[1]||'',
                  description:(detail?.querySelector('.dinull-div-row-description-cell-width')?.innerText||'').trim(),
                  dtc_type:cell('.st-results-table-column-8'),
                  color:top.querySelector('.st-results-table-column-1')?.className||''};
              }).filter(x=>x&&x.module);
              return {state:data.length?'rows_found':'rows_empty',rows:data,count:rows.length};
            }''', target)
        except Exception as exc:
            return {'status':'unverified','reason':f'DIV extraction failed: {type(exc).__name__}'}
        if result['state']=='rows_found':
            return {'status':'rows_found','target':target,**result}
        page.wait_for_timeout(250)
    return {'status':'unverified','reason':f'No populated Self-Test DIV rows found in {target} after 6 seconds.'}


def _out(status, message, session_date=None, rows=None, sessions_checked=0):
    rows = rows or []
    dtcs = [r for r in rows if r.get('dtc','').strip().lower() not in ('','pass')]
    return {'status':status,'message':message,'session_date':str(session_date) if session_date else None,
            'modules_checked':len(rows),'pass_count':len(rows)-len(dtcs),
            'dtcs':dtcs,'rows':rows,'sessions_checked':sessions_checked}


def check_clear_retest(vin=None, days=10):
    """VIN is caller-associated; verify the PTS tab is for the correct vehicle."""
    today = date.today()
    oldest = today-timedelta(days=max(1,min(int(days),10))-1)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(CDP,timeout=10000)
            pages = pts_pages(browser)
            if len(pages)!=1:
                return _out('unable_to_verify',f'Expected one PTS tab; found {len(pages)}')
            page=pages[0]
            # VIN must be confirmed manually in PTS; no unverified URL assumption.
            sessions={}
            for dt,frame,label in date_candidates(page):
                if oldest<=dt<=today and (dt not in sessions or len(label)<len(sessions[dt])):
                    sessions[dt]=label
            if not sessions:
                return _out('unable_to_verify','No recent Vehicle History session links found')
            checked=0
            uncertain=[]
            for dt in sorted(sessions,reverse=True):
                options=[(frame,label) for day,frame,label in date_candidates(page) if day==dt]
                if not options:
                    return _out('unable_to_verify','Session link disappeared',sessions_checked=checked)
                frame,label=min(options,key=lambda pair:len(pair[1]))
                ok,why=select_date(frame,label)
                if not ok:
                    return _out('unable_to_verify','Could not select session: '+why,sessions_checked=checked)
                loaded=False
                for _ in range(25):
                    if _selected_session_date(page)==dt:
                        loaded=True
                        break
                    page.wait_for_timeout(300)
                if not loaded:
                    return _out('unable_to_verify',f'Could not confirm loaded session date {dt}',sessions_checked=checked)
                # The session heading can update before AngularJS renders
                # its event rows. Allow a short settling delay, then require
                # the event table to remain populated across two polls.
                page.wait_for_timeout(1500)
                stable = 0
                previous_count = None
                for _ in range(20):
                    event_count = 0
                    for event_frame in page.frames:
                        try:
                            event_count += event_frame.locator('[id^="eventActionColumn-"]').count()
                        except Exception:
                            pass
                    if event_count > 0 and event_count == previous_count:
                        stable += 1
                    else:
                        stable = 0
                    if stable >= 2:
                        break
                    previous_count = event_count
                    page.wait_for_timeout(350)
                if stable < 2:
                    return _out('unable_to_verify',
                                f'{dt}: Vehicle History event rows did not finish loading',
                                dt, sessions_checked=checked)
                checked+=1
                actions,errors=expand_self_tests(page)
                if not actions:
                    # The table is loaded, but there may genuinely be no Self
                    # Test on this date. Continue to the next recent session.
                    continue
                for _ in range(12):
                    if _result_links(page):
                        break
                    page.wait_for_timeout(250)
                if not _result_links(page):
                    # Do not search older dates after a newer Self Test could
                    # not be inspected; that could hide the latest result.
                    detail = '; '.join(errors) if errors else 'No Clear and Retest link appeared'
                    return _out('unable_to_verify',
                                f'{dt}: Self Test found, expansion not verified. {detail}',
                                dt, sessions_checked=checked)
                result=open_retest_and_read(page)
                if result.get('status')!='rows_found':
                    return _out('unable_to_verify',result.get('reason','Could not read results'),dt,sessions_checked=checked)
                return _out('found','Clear and Retest results retrieved',dt,result['rows'],checked)
            if uncertain:
                return _out('unable_to_verify','; '.join(uncertain),sessions_checked=checked)
            return _out('not_found','No Self Test Clear and Retest entry in checked sessions',sessions_checked=checked)
    except Exception as exc:
        return _out('unable_to_verify','Vehicle History check failed: '+type(exc).__name__)
