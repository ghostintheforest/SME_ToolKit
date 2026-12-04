"""SME ToolKit Tkinter interface. Conditional vehicle-tool loading and IDS precheck."""
import queue
import re
import tkinter as tk
from tkinter import ttk
from pathlib import Path

from services.browser_worker import BrowserWorker
from services.consultation_rules import select_checklist, apim_reset_option, CHECKLISTS_26S09
from services.cvsq_api import get_vehicle_software
from services.edge_session import close_owned_tabs
from services.fsa_checker import check_fsa, precheck_diagnostic_tool
from services.gtac import capture_vehicle, is_valid_tsr, open_phone_form
from services.hold_checker import check_hold
from services.hotkeys import HotkeyManager
from services.message_parser import parse_consultation
from services.pts import open_pts
from services.vehicle_history_check import check_clear_retest
from services.apim_reset_check import check_apim_clear_user_data
from services.apim_update_check import check_apim_update
from ui.self_test_panel import SelfTestPanel, evaluate_clear_retest
from ui.modules_panel import ModulesPanel

BG, PANEL, FIELD = '#111827', '#1f2937', '#334155'
FG, MUTED, ACCENT = '#f9fafb', '#cbd5e1', '#38bdf8'
RED, GREEN, AMBER = '#ef4444', '#86efac', '#fbbf24'
MAX_CAPTURE_ATTEMPTS = 15
QUEUE_CHECK_DELAY_MS = 100


def should_open_vehicle_tools(consultation_type, fsa, approved_status=None):
    """Skip automated PTS/SVC/CVSQ for unlisted or no-FSA transfers."""
    if str(consultation_type or '').strip().upper() != 'TRANSFER':
        return True
    if not str(fsa or '').strip():
        return False
    if approved_status is None:
        approved_status = check_fsa(str(fsa).strip().upper())
    return approved_status == 'approved'


def open_vehicle_tools(vin, fsa='', svc_revision=0):
    pts = open_pts(vin, fsa=fsa)
    try:
        cvsq = get_vehicle_software(vin)
    except Exception as exc:
        cvsq = {'status': 'error', 'message': f'CVSQ failed: {type(exc).__name__}'}
    svc = pts.get('svc_status', 'Unable to verify.') if fsa else 'Waiting for an FSA.'
    return {'vin': vin, 'pts': pts, 'cvsq': cvsq, 'svc': svc,
            'fsa': fsa, 'svc_revision': svc_revision}


def open_ids_pts(vin):
    """Open PTS only. Passing no FSA avoids the existing SVC lookup."""
    return open_pts(vin, fsa='')


def short_message(value, limit=140):
    lines = str(value or '').strip().splitlines()
    first = lines[0] if lines else ''
    return first if len(first) <= limit else first[:limit-3] + '...'


def format_hold_vehicle_names(text):
    return re.sub(r'\b(?:MY\s*)?(\d{2}|\d{4})\s+P708\b',
                  lambda m: f"{('20'+m[1]) if len(m[1]) == 2 else m[1]} Ford Super Duty",
                  text, flags=re.I)


def style_phone_button(root, style):
    def surface(edge, shade):
        width, height = 72, 34
        image = tk.PhotoImage(master=root, width=width, height=height)
        rows = []
        for y in range(height):
            grain = (0, 3, -2, 1, -1)[y % 5]
            tone = shade + (height-1-y)*11//(height-1) + grain
            steel = f'#{tone:02x}{tone+8:02x}{tone+18:02x}'
            colors = [edge]*width if y in (0, height-1) else [edge]+[steel]*(width-2)+[edge]
            rows.append('{'+' '.join(colors)+'}')
        image.put(' '.join(rows))
        return image
    images = (surface('#556478', 39), surface('#38d7eb', 47), surface('#23abc1', 32),
              surface('#8fc7d5', 39), surface('#374151', 29))
    root.phone_button_images = images
    style.element_create('PhoneButton.border', 'image', images[0],
                         ('disabled', images[4]), ('pressed', images[2]),
                         ('active', images[1]), ('focus', images[3]), border=2, sticky='nsew')
    style.layout('Phone.Action.TButton', [('PhoneButton.border', {'sticky': 'nsew', 'children': [
        ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})]})])
    style.configure('Phone.Action.TButton', foreground=FG, padding=(10, 7), font=('Segoe UI', 10))


def set_window_icon(root):
    assets = Path(__file__).resolve().parents[1] / 'assets'
    for filename in ('head.png', 'head', 'head.ico'):
        path = assets / filename
        if not path.is_file():
            continue
        try:
            if path.suffix.lower() == '.ico':
                root.iconbitmap(str(path))
            else:
                image = tk.PhotoImage(master=root, file=str(path))
                icons = []
                for target in (16, 24, 32, 48):
                    factor = max(1, (max(image.width(), image.height())+target-1)//target)
                    icons.append(image.subsample(factor, factor) if factor > 1 else image)
                root.iconphoto(True, *icons)
                root._sme_toolkit_window_icons = icons
            break
        except tk.TclError:
            continue


def build_title_strip(parent):
    strip = tk.Frame(parent, bg=BG)
    strip.columnconfigure(0, weight=1)
    tk.Label(strip, text='SME ToolKit', bg=BG, fg='#ff4054',
             font=('Segoe Script', 14, 'bold')).grid(row=0, column=0, sticky='w')
    underline = tk.Canvas(strip, height=3, bg=BG, highlightthickness=0, bd=0)
    underline.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(2, 0))
    def redraw(event):
        w = max(1, event.width)
        underline.delete('all')
        underline.create_line(0, 1, w, 1, fill=FIELD)
        underline.create_line(0, 1, min(90, w), 1, fill='#ff4054', width=3)
        if w > 40:
            underline.create_line(w-28, 1, w-8, 1, fill='#00d5e8', width=3)
    underline.bind('<Configure>', redraw)
    return strip


def create_window():
    root = tk.Tk()
    set_window_icon(root)
    root.title('SME ToolKit')
    root.geometry('620x550')
    root.minsize(520, 390)
    root.configure(bg=BG)
    root.attributes('-topmost', True)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('Dark.TFrame', background=BG)
    style.configure('Card.TFrame', background=PANEL)
    style.configure('Card.TLabel', background=PANEL, foreground=FG, font=('Segoe UI', 10))
    style.configure('Dark.TEntry', fieldbackground=FIELD, foreground=FG, insertcolor=FG,
                    bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD, padding=(7, 3))
    for name, bg, border in [('Listed.Dark.TEntry', '#14532d', '#4ade80'),
                             ('Unlisted.Dark.TEntry', '#651e27', '#f87171')]:
        style.configure(name, fieldbackground=bg, bordercolor=border,
                        lightcolor=border, darkcolor=border)
    style_phone_button(root, style)
    style.configure('Phone.Action.TButton', font=('Consolas', 9, 'bold'), foreground=FG, padding=(7, 5))
    main = ttk.Frame(root, padding=(20, 12, 20, 20), style='Dark.TFrame')
    main.pack(fill='both', expand=True)
    main.columnconfigure(0, weight=1)
    build_title_strip(main).grid(row=0, column=0, sticky='ew', pady=(0, 12))

    fields = {'TSR': tk.StringVar(), 'FSA': tk.StringVar()}
    consultation_heading = tk.StringVar(value='CONSULTATION')
    status = tk.StringVar(value='Copy a Teams message, then load it.')
    captured_vin = tk.StringVar(value='')
    cvsq_heading = tk.StringVar(value='CVSQ | Waiting for vehicle')
    cvsq_text = tk.StringVar(value='No vehicle loaded.')
    state = {'session': 0, 'revision': 0, 'attempt': 0, 'capture_running': False,
             'loading': False, 'closing': False, 'cvsq_expanded': False,
             'cvsq_data': None, 'vh_running': False, 'apim_running': False,
             'apim_update_running': False, 'svc_modules': [], 'self_test_result': None}
    checklist_vars = []
    browser_worker = BrowserWorker()
    hotkey_manager = HotkeyManager()
    hotkey_queue = queue.Queue()

    def is_jira():
        return consultation_heading.get() == 'JIRA CONSULTATION'

    def is_transfer():
        return consultation_heading.get() == 'TRANSFER CONSULTATION'

    def is_ids_fsa():
        fsa = fields['FSA'].get().strip().upper()
        return bool(fsa) and precheck_diagnostic_tool(fsa).get('route') == 'IDS'

    def set_indicator(widget, text, color=MUTED):
        widget.configure(text=text, foreground=color)

    def clear_checklist():
        checklist_title.set('')
        for child in checklist_body.winfo_children():
            child.destroy()
        checklist_vars.clear()
        checklist_frame.grid_remove()
        apim_button.pack_forget()
        apim_label.pack_forget()
        apim_update_button.pack_forget()
        apim_update_label.pack_forget()
        manual_frame.pack_forget()
        apim_status.set('')
        apim_update_status.set('')

    def update_fsa_status(*_):
        clear_checklist()
        fsa = fields['FSA'].get().strip().upper()
        result = check_fsa(fsa) if fsa else 'invalid'
        fsa_entry.configure(style={'approved': 'Listed.Dark.TEntry',
                                   'not_found': 'Unlisted.Dark.TEntry'}.get(result, 'Dark.TEntry'))
        if result in ('approved', 'not_found', 'invalid'):
            fsa_status_label.grid_remove()
        else:
            set_indicator(fsa_status_label, 'FSA status: Unable to read approved FSA list.', AMBER)
            fsa_status_label.grid()
        reset_clear_retest()
        state['vh_running'] = False
        state['apim_running'] = False
        state['apim_update_running'] = False

    def update_hold_status(*_):
        fsa = fields['FSA'].get().strip().upper()
        result = check_hold(fsa) if fsa else {'status': 'invalid'}
        if result['status'] == 'hold':
            category = str(result.get('category') or 'Hold').strip().upper()
            if category not in ('FULL', 'PARTIAL', 'ESCALATION'):
                category = 'HOLD'
            affected = str(result.get('affected') or 'Not specified').strip()
            set_indicator(hold_status_label, f'{fsa} | {category} HOLD\nAffected: {affected}', RED)
            hold_status_label.grid()
        elif result['status'] in ('no_hold', 'not_listed', 'invalid'):
            hold_status_label.grid_remove()
        else:
            set_indicator(hold_status_label, 'Hold list unavailable.', AMBER)
            hold_status_label.grid()

    def update_clear_retest_badge():
        result = state['self_test_result']
        if state['vh_running']:
            label, level, reason = 'C&R: Checking', 'neutral', 'Checking Vehicle History'
        elif result is None:
            label, level, reason = 'C&R: Check', 'neutral', 'Click to check Vehicle History'
        else:
            level, reason = evaluate_clear_retest(result, state['svc_modules'])
            if result.get('status') == 'found':
                label = 'C&R: ' + ('Pass' if level == 'green' else 'DTC' if level == 'red' else 'Review')
            elif result.get('status') == 'not_found':
                label = 'C&R: Not found'
            else:
                label = 'C&R: Unverified'
        colors = {
            'green': (GREEN, '#183a2c', '#326449'),
            'red': (RED, '#431f28', '#8c3949'),
            'amber': (AMBER, '#453719', '#8b6b30'),
            'neutral': (MUTED, FIELD, '#526179'),
        }
        fg, bg, border = colors[level]
        clear_retest_badge.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        clear_retest_badge_dot.configure(bg=bg, fg=fg)
        clear_retest_badge_text.configure(bg=bg, fg=fg, text=label)
        if is_jira() and not is_ids_fsa():
            clear_retest_badge.grid()
        else:
            clear_retest_badge.grid_remove()
        clear_retest_badge._reason = reason

    def activate_clear_retest():
        """First click checks; later clicks toggle evidence without re-running."""
        if not is_jira() or is_ids_fsa() or state['vh_running']:
            return
        if state['self_test_result'] is None:
            request_self_test()
        else:
            toggle_clear_retest_details()

    def toggle_clear_retest_details():
        if self_test_panel.winfo_manager():
            self_test_panel.grid_remove()
            refresh_self_test.grid_remove()
        else:
            self_test_panel.grid()
            refresh_self_test.grid()

    def refresh_clear_retest():
        if state['vh_running'] or not is_jira() or is_ids_fsa():
            return
        state['self_test_result'] = None
        refresh_self_test.grid_remove()
        request_self_test()

    def reset_clear_retest():
        state['self_test_result'] = None
        state['svc_modules'] = []
        self_test_panel.reset()
        update_clear_retest_badge()
        self_test_panel.grid_remove()
        refresh_self_test.grid_remove()

    def show_svc_badge(result, modules=None):
        if result == 'Complete':
            fg, bg, border = GREEN, '#183a2c', '#326449'
        elif result == 'Not Complete':
            fg, bg, border = RED, '#431f28', '#8c3949'
        else:
            fg, bg, border = MUTED, FIELD, '#526179'
        names = [m.strip().upper() for m in (modules or []) if isinstance(m, str) and m.strip()]
        text = 'SVC: '+', '.join(names) if names else 'SVC'
        svc_badge.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        svc_badge_dot.configure(fg=fg, bg=bg)
        svc_badge_text.configure(text=text, fg=fg, bg=bg)
        svc_badge.grid()
        state['svc_modules'] = names
        update_clear_retest_badge()

    def reset_svc_status(*_):
        state['revision'] += 1
        svc_badge.grid_remove()
        state['svc_modules'] = []
        update_clear_retest_badge()

    def cancel_vehicle_capture():
        state['session'] += 1
        state['attempt'] = 0
        state['capture_running'] = False
        state['vh_running'] = False
        state['apim_running'] = False
        state['apim_update_running'] = False
        captured_vin.set('')
        modules_panel.reset()
        apim_update_status.set('')
        reset_clear_retest()
        reset_svc_status()

    def update_self_test_visibility(*_):
        if not is_jira():
            clear_checklist()
            state['apim_running'] = False
            state['apim_update_running'] = False
        if is_jira() and not is_ids_fsa():
            clear_retest_badge.grid()
        else:
            state['vh_running'] = False
            reset_clear_retest()
            clear_retest_badge.grid_remove()

    def on_tsr_changed(*_):
        cancel_vehicle_capture()
        if not state['loading'] and fields['TSR'].get().strip():
            status.set('TSR changed. Open the phone form to capture vehicle information.')

    def submit_capture_job(session, tsr):
        if state['closing'] or session != state['session'] or state['capture_running']:
            return
        if fields['TSR'].get().strip() != tsr:
            cancel_vehicle_capture()
            status.set('Vehicle capture cancelled because the TSR changed.')
            return
        state['capture_running'] = True
        if not browser_worker.submit(('capture', session), capture_vehicle, tsr):
            state['capture_running'] = False
            status.set('Browser worker unavailable.')

    def schedule_capture_job(session, tsr, delay):
        if not state['closing']:
            root.after(delay, lambda: submit_capture_job(session, tsr))

    def handle_capture_result(job):
        if job['job_id'][1] != state['session']:
            return
        state['capture_running'] = False
        state['attempt'] += 1
        if job['status'] == 'failed':
            status.set('GTAC browser reading failed: '+type(job['error']).__name__)
            return
        result = job['result']
        if result['status'] == 'success':
            vin = result['vin']
            captured_vin.set(vin)
            fsa = fields['FSA'].get().strip().upper()
            precheck = precheck_diagnostic_tool(fsa) if fsa else {'route': 'normal'}
            if precheck['route'] == 'IDS':
                svc_badge.grid_remove()
                state['svc_modules'] = []
                update_clear_retest_badge()
                state['cvsq_data'] = None
                cvsq_heading.set('CVSQ | Not required (IDS)')
                cvsq_text.set('IDS: CVSQ/SVC skipped.')
                clear_checklist()
                status.set('IDS FSA identified. Opening PTS without SVC/CVSQ...')
                if not browser_worker.submit(('ids_pts', state['session'], fsa, vin), open_ids_pts, vin):
                    status.set('IDS identified, but browser worker unavailable.')
                return
            approval = check_fsa(fsa) if fsa and is_transfer() else None
            if not should_open_vehicle_tools('Transfer' if is_transfer() else 'Other', fsa, approval):
                svc_badge.grid_remove()
                state['svc_modules'] = []
                update_clear_retest_badge()
                state['cvsq_data'] = None
                cvsq_heading.set('CVSQ | Not required')
                cvsq_text.set('Skipped for this transfer.')
                if approval == 'error':
                    status.set('VIN captured. Approved FSA list unavailable; SVC/CVSQ skipped pending review.')
                else:
                    status.set('VIN captured. Transfer without listed FSA: SVC/CVSQ not required.')
                return
            status.set('Vehicle captured. Opening PTS and CVSQ...')
            if not browser_worker.submit(('tools', state['session'], state['revision']),
                                         open_vehicle_tools, vin, fsa, state['revision']):
                status.set('Vehicle captured, but browser worker unavailable.')
            return
        if result['status'] in ('mismatch', 'multiple_vins', 'error'):
            status.set('Vehicle capture stopped: '+short_message(result.get('message')))
            return
        if state['attempt'] < MAX_CAPTURE_ATTEMPTS:
            status.set(f"Waiting for GTAC phone form ({state['attempt']}/{MAX_CAPTURE_ATTEMPTS})...")
            schedule_capture_job(state['session'], fields['TSR'].get().strip(), 1000)
        else:
            status.set('Vehicle information was not captured. Confirm the phone form and VIN.')

    def apim_eligible():
        return is_jira() and apim_reset_option(fields['FSA'].get())['visible']

    def request_apim_check():
        if not apim_eligible():
            return
        vin = captured_vin.get().strip().upper()
        if not vin:
            apim_status.set('Capture the VIN first.')
            return
        if state['apim_running']:
            return
        state['apim_running'] = True
        apim_status.set('APIM Clear User Data | Checking...')
        jid = ('apim_reset', state['session'], vin, fields['FSA'].get().strip().upper())
        if not browser_worker.submit(jid, check_apim_clear_user_data, vin, 10):
            state['apim_running'] = False
            apim_status.set('APIM Clear User Data | Worker unavailable')

    def request_module_apim_checks():
        if modules_panel.selected.get() != 'APIM':
            return
        vin = captured_vin.get().strip().upper()
        if not vin:
            modules_panel.set_result('Software update', 'Capture VIN first')
            modules_panel.set_result('Clear User Data reset', 'Capture VIN first')
            return
        if state['apim_running'] or state['apim_update_running']:
            return
        # Module review is user-requested, independent of FSA checklist eligibility.
        state['apim_running'] = True
        state['apim_update_running'] = True
        fsa = fields['FSA'].get().strip().upper()
        modules_panel.set_result('Software update', 'Checking...')
        modules_panel.set_result('Clear User Data reset', 'Checking...')
        if not browser_worker.submit(('module_apim_update', state['session'], vin, fsa),
                                     check_apim_update, vin, 10):
            state['apim_update_running'] = False
            modules_panel.set_result('Software update', 'Worker unavailable')
        if not browser_worker.submit(('module_apim_reset', state['session'], vin, fsa),
                                     check_apim_clear_user_data, vin, 10):
            state['apim_running'] = False
            modules_panel.set_result('Clear User Data reset', 'Worker unavailable')

    def handle_module_apim_result(job):
        jid = job['job_id']
        if (len(jid) != 4 or jid[1] != state['session'] or
                jid[2] != captured_vin.get().strip().upper() or
                jid[3] != fields['FSA'].get().strip().upper()):
            return
        result = job.get('result') or {} if job['status'] != 'failed' else {}
        date_text = result.get('session_date') or ''
        if jid[0] == 'module_apim_update':
            state['apim_update_running'] = False
            label = 'Software update'
            message = ('Attempt recorded ' + date_text if result.get('status') == 'found'
                       else 'Not found (10 days)' if result.get('status') == 'not_found'
                       else 'Unable to verify')
        else:
            state['apim_running'] = False
            label = 'Clear User Data reset'
            message = ('Option 2 recorded ' + date_text if result.get('status') == 'found'
                       else 'Not found (10 days)' if result.get('status') == 'not_found'
                       else 'Option 2 not verified' if result.get('status') == 'not_verified'
                       else 'Unable to verify')
        modules_panel.set_result(label, message.strip())

    def handle_apim_result(job):
        jid = job['job_id']
        if (len(jid) != 4 or jid[1] != state['session'] or
            jid[2] != captured_vin.get().strip().upper() or
            jid[3] != fields['FSA'].get().strip().upper() or not apim_eligible()):
            return
        state['apim_running'] = False
        result = job['result'] if job['status'] != 'failed' else {'status': 'unable_to_verify'}
        state_name = result.get('status')
        date_text = result.get('session_date') or ''
        if state_name == 'found':
            apim_status.set('APIM Clear User Data | Option 2 recorded '+date_text)
        elif state_name == 'not_found':
            apim_status.set('APIM Clear User Data | Not found (10 days)')
        elif state_name == 'not_verified':
            apim_status.set('APIM Clear User Data | Option 2 not verified')
        else:
            apim_status.set('APIM Clear User Data | Unable to verify')

    def request_apim_update_check():
        if not apim_eligible():
            return
        vin = captured_vin.get().strip().upper()
        if not vin:
            apim_update_status.set('Capture the VIN first.')
            return
        if state['apim_update_running']:
            return
        state['apim_update_running'] = True
        apim_update_status.set('APIM Update | Checking...')
        jid = ('apim_update', state['session'], vin, fields['FSA'].get().strip().upper())
        if not browser_worker.submit(jid, check_apim_update, vin, 10):
            state['apim_update_running'] = False
            apim_update_status.set('APIM Update | Worker unavailable')

    def handle_apim_update_result(job):
        jid = job['job_id']
        if (len(jid) != 4 or jid[1] != state['session'] or
            jid[2] != captured_vin.get().strip().upper() or
            jid[3] != fields['FSA'].get().strip().upper() or not apim_eligible()):
            return
        state['apim_update_running'] = False
        if job['status'] == 'failed':
            result = {'status': 'unable_to_verify',
                      'message': 'Browser worker failed: ' + type(job['error']).__name__}
        else:
            result = job['result'] or {}
        state_name = result.get('status')
        if state_name == 'found':
            day = result.get('session_date') or 'date unavailable'
            apim_update_status.set('APIM Update | Attempt recorded ' + day)
        elif state_name == 'not_found':
            apim_update_status.set('APIM Update | Not found (10 days)')
        else:
            detail = short_message(result.get('message') or 'Unknown error', 110)
            apim_update_status.set('APIM Update | Unable to verify: ' + detail)

    def choose_26s09_module(module):
        if fields['FSA'].get().strip().upper() != '26S09' or not is_jira():
            return
        items = CHECKLISTS_26S09.get(module)
        if items:
            display_checklist({'title': f'26S09 | {module} checklist', 'items': items}, manual=True)

    def display_checklist(selection, manual=False):
        clear_checklist()
        fsa = fields['FSA'].get().strip().upper()
        eligibility = apim_reset_option(fsa)
        show_apim = is_jira() and eligibility['visible']
        if not selection and not show_apim:
            return
        title = selection['title'] if selection else f'{fsa} | APIM reset verification'
        checklist_title.set(title + (' (Manual)' if manual else ''))
        checklist_frame.grid()
        if selection and fsa == '26S09' and is_jira() and not selection['items']:
            manual_frame.pack(anchor='w', pady=(6, 0))
        if show_apim and False:  # APIM actions now live in Modules panel.
            apim_button.pack(anchor='w', pady=(5, 2))
            apim_label.pack(anchor='w')
            apim_update_button.pack(anchor='w', pady=(5, 2))
            apim_update_label.pack(anchor='w')
            if eligibility['conditional']:
                apim_status.set('Conditional: review applicable FSA procedure before using this result.')
        if title == '26S09 | TCU checklist':
            tk.Label(checklist_body, text='TCU selected for review.',
                     bg=PANEL, fg=MUTED, font=('Segoe UI', 9)).pack(anchor='w')

    def update_cvsq_display(result):
        state['cvsq_data'] = None
        if result.get('status') != 'success':
            cvsq_heading.set('CVSQ | Unavailable')
            cvsq_text.set(short_message(result.get('message', 'No response.')))
            return
        state['cvsq_data'] = result.get('data') or {}
        modules = [str(m.get('module') or '?') for seq in state['cvsq_data'].get('sequences', [])
                   for m in seq.get('modules', [])]
        cvsq_heading.set(f'CVSQ | {modules[0]} ({len(modules)} modules)' if modules else 'CVSQ | 0 modules')
        cvsq_text.set(' > '.join(modules) if modules else 'No sequences found.')

    def toggle_cvsq():
        state['cvsq_expanded'] = not state['cvsq_expanded']
        cvsq_toggle.configure(text='▼' if state['cvsq_expanded'] else '▶')
        if state['cvsq_expanded']:
            cvsq_details.grid()
            root.geometry(f'{root.winfo_width()}x{max(root.winfo_height(), 480)}')
        else:
            cvsq_details.grid_remove()

    def handle_tools_result(job):
        if job['job_id'][1] != state['session']:
            return
        if job['status'] == 'failed':
            status.set('Opening PTS/CVSQ failed: '+type(job['error']).__name__)
            if job['job_id'][2] == state['revision'] and fields['FSA'].get().strip():
                show_svc_badge('Unable to verify')
            return
        result = job['result']
        if result['vin'] != captured_vin.get() or result['fsa'] != fields['FSA'].get().strip().upper():
            return
        if result['svc_revision'] == state['revision'] and not result['svc'].startswith('Waiting for'):
            show_svc_badge(result['svc'], result['pts'].get('svc_modules', []))
        update_cvsq_display(result['cvsq'])
        display_checklist(select_checklist(result['fsa'], result['cvsq']))
        pts_ok = result['pts']['status'] == 'opened'
        cvsq_ok = result['cvsq']['status'] == 'success'
        if pts_ok and cvsq_ok:
            status.set('Vehicle captured. PTS opened; CVSQ data retrieved.')
        elif pts_ok:
            status.set('PTS opened. CVSQ: '+short_message(result['cvsq'].get('message')))
        elif cvsq_ok:
            status.set('CVSQ data retrieved. PTS: '+short_message(result['pts'].get('message')))
        else:
            status.set('PTS: '+short_message(result['pts'].get('message'))+
                       ' | CVSQ: '+short_message(result['cvsq'].get('message')))

    def request_self_test():
        if not is_jira() or is_ids_fsa():
            return
        vin = captured_vin.get().strip().upper()
        if not vin:
            status.set('Capture a vehicle before checking Vehicle History.')
            return
        if state['vh_running']:
            return
        state['vh_running'] = True
        state['self_test_result'] = None
        update_clear_retest_badge()
        self_test_panel.heading.set('Clear and Retest | Checking...')
        self_test_panel.details.set('Keep PTS Vehicle History session dates visible.')
        job_id = ('self_test', state['session'], vin, fields['FSA'].get().strip().upper())
        if not browser_worker.submit(job_id, check_clear_retest, vin, 10):
            state['vh_running'] = False
            state['self_test_result'] = {'status': 'unable_to_verify', 'message': 'Browser worker unavailable'}
            self_test_panel.set_result(state['self_test_result'])
            update_clear_retest_badge()

    def handle_self_test_result(job):
        jid = job['job_id']
        if (not is_jira() or is_ids_fsa() or len(jid) != 4 or jid[1] != state['session'] or
            jid[2] != captured_vin.get() or jid[3] != fields['FSA'].get().strip().upper()):
            return
        state['vh_running'] = False
        result = job['result'] if job['status'] != 'failed' else {
            'status': 'unable_to_verify', 'message': 'VH worker failed: '+type(job['error']).__name__}
        state['self_test_result'] = result
        self_test_panel.set_result(result)
        update_clear_retest_badge()
        root.geometry(f'{root.winfo_width()}x{max(root.winfo_height(), 610)}')

    def process_browser_results():
        if state['closing']:
            return
        for job in browser_worker.get_completed():
            jid = job['job_id']
            if not isinstance(jid, tuple) or not jid:
                continue
            if jid[0] == 'clear_tabs':
                if jid[1] == state['session']:
                    if job['status'] == 'failed':
                        status.set('Consultation cleared. Browser cleanup failed.')
                    elif job['result'].get('remaining'):
                        status.set('Consultation cleared. Some tabs remain.')
                    else:
                        status.set('Consultation cleared. Previous tabs closed.')
            elif jid[0] == 'phone' and jid[1] == state['session']:
                if job['status'] == 'failed':
                    status.set('Opening GTAC failed: '+type(job['error']).__name__)
                elif job['result']['status'] == 'opened':
                    status.set(f"Phone form opened for TSR {job['result']['tsr']}. Waiting for GTAC...")
                    schedule_capture_job(jid[1], job['result']['tsr'], 1500)
                else:
                    status.set(short_message(job['result'].get('message')))
            elif jid[0] == 'capture':
                handle_capture_result(job)
            elif jid[0] == 'ids_pts':
                if (jid[1] == state['session'] and jid[2] == fields['FSA'].get().strip().upper()
                    and jid[3] == captured_vin.get().strip().upper()):
                    if job['status'] == 'failed':
                        status.set('IDS | PTS opening failed: '+type(job['error']).__name__)
                    else:
                        pts = job['result'] or {}
                        if pts.get('status') == 'opened':
                            status.set('IDS | PTS opened. Check Network Test and Read Vehicle Data.')
                        else:
                            status.set('IDS | PTS: '+short_message(pts.get('message')))
            elif jid[0] == 'tools':
                handle_tools_result(job)
            elif jid[0] == 'self_test':
                handle_self_test_result(job)
            elif jid[0] in ('module_apim_update', 'module_apim_reset'):
                handle_module_apim_result(job)
            elif jid[0] == 'apim_reset':
                handle_apim_result(job)
            elif jid[0] == 'apim_update':
                handle_apim_update_result(job)
        root.after(QUEUE_CHECK_DELAY_MS, process_browser_results)

    def open_gtac_contact():
        tsr = fields['TSR'].get().strip()
        if not is_valid_tsr(tsr):
            status.set('Enter a valid nine-digit TSR.')
            return
        cancel_vehicle_capture()
        status.set(f'Opening phone form for TSR {tsr}...')
        if not browser_worker.submit(('phone', state['session']), open_phone_form, tsr):
            status.set('Browser worker unavailable.')

    def load_message():
        try:
            text = root.clipboard_get()
        except tk.TclError:
            status.set('Unable to read clipboard.')
            return
        if not text.strip():
            status.set('Clipboard is empty.')
            return
        try:
            parsed = parse_consultation(text)
        except Exception as exc:
            status.set('Message parsing failed: '+type(exc).__name__)
            return
        cancel_vehicle_capture()
        cvsq_heading.set('CVSQ | Waiting for vehicle')
        cvsq_text.set('No vehicle loaded.')
        state['cvsq_data'] = None
        state['loading'] = True
        try:
            for name, var in fields.items():
                var.set(parsed['fields'].get(name, ''))
            kind = parsed.get('consult_type', 'Unknown')
            consultation_heading.set(f'{kind.upper()} CONSULTATION' if kind in
                                     ('SPOC', 'RVC', 'Transfer', 'Jira') else 'CONSULTATION')
        finally:
            state['loading'] = False
        update_self_test_visibility()
        missing = [name for name in fields if not parsed['fields'].get(name)]
        if is_transfer() and not fields['FSA'].get().strip():
            missing = [name for name in missing if name != 'FSA']
        status.set('Missing or conflicting: '+', '.join(missing) if missing else
                   'Message captured. Ready to open phone form.')

    def clear_fields():
        cancel_vehicle_capture()
        state['loading'] = True
        try:
            for var in fields.values():
                var.set('')
            consultation_heading.set('CONSULTATION')
        finally:
            state['loading'] = False
        update_self_test_visibility()
        state['cvsq_data'] = None
        clear_checklist()
        cvsq_heading.set('CVSQ | Waiting for vehicle')
        cvsq_text.set('No vehicle loaded.')
        if state['cvsq_expanded']:
            toggle_cvsq()
        status.set('Consultation cleared. Closing previous tabs...')
        if not browser_worker.submit(('clear_tabs', state['session']), close_owned_tabs):
            status.set('Consultation cleared. Browser cleanup unavailable.')

    card = ttk.Frame(main, padding=16, style='Card.TFrame')
    card.grid(row=1, column=0, sticky='ew')
    card.columnconfigure(0, weight=1)
    heading_row = tk.Frame(card, bg=PANEL)
    heading_row.grid(row=0, column=0, sticky='ew', pady=(0, 10))
    tk.Label(heading_row, textvariable=consultation_heading, bg=PANEL, fg=MUTED,
             font=('Segoe UI', 9, 'bold')).pack(anchor='w')
    tk.Frame(heading_row, bg=ACCENT, width=24, height=2).pack(anchor='w', pady=(2, 0))
    field_row = ttk.Frame(card, style='Card.TFrame')
    field_row.grid(row=1, column=0, sticky='ew', pady=5)
    field_row.columnconfigure(1, weight=0, minsize=105)
    field_row.columnconfigure(3, weight=0, minsize=64)
    field_row.columnconfigure(4, weight=1)
    svc_badge = tk.Frame(field_row, bg=FIELD, highlightthickness=1)
    svc_badge_dot = tk.Label(svc_badge, text='●', bg=FIELD, fg=MUTED, font=('Segoe UI', 7))
    svc_badge_dot.pack(side='left', padx=(7, 3), pady=2)
    svc_badge_text = tk.Label(svc_badge, text='', bg=FIELD, fg=MUTED,
                              font=('Segoe UI', 8, 'bold'))
    svc_badge_text.pack(side='left', padx=(0, 7), pady=2)
    svc_badge.grid(row=0, column=4, padx=(8, 0), sticky='w')
    svc_badge.grid_remove()
    clear_retest_badge = tk.Frame(field_row, bg=FIELD, highlightthickness=1)
    clear_retest_badge_dot = tk.Label(clear_retest_badge, text='●', bg=FIELD, fg=MUTED,
                                     font=('Segoe UI', 7))
    clear_retest_badge_dot.pack(side='left', padx=(7, 3), pady=2)
    clear_retest_badge_text = tk.Label(clear_retest_badge, text='C&R: Not checked', bg=FIELD,
                                      fg=MUTED, font=('Segoe UI', 8, 'bold'))
    clear_retest_badge_text.pack(side='left', padx=(0, 7), pady=2)
    clear_retest_badge.grid(row=0, column=5, padx=(8, 0), sticky='w')
    clear_retest_badge.grid_remove()
    for child in (clear_retest_badge, clear_retest_badge_dot, clear_retest_badge_text):
        child.bind('<Button-1>', lambda _event: activate_clear_retest())
        child.configure(cursor='hand2')
    for index, (name, var) in enumerate(fields.items()):
        ttk.Label(field_row, text=name, style='Card.TLabel').grid(
            row=0, column=index*2, sticky='w', padx=(0, 12))
        entry = ttk.Entry(field_row, textvariable=var, style='Dark.TEntry',
                          width=(12 if name == 'TSR' else 7), font=('Segoe UI', 9))
        entry.grid(row=0, column=index*2+1, sticky='w', padx=(0, 14 if index == 0 else 0))
        if name == 'FSA':
            fsa_entry = entry
    tk.Frame(card, bg=FIELD, height=1).grid(row=3, column=0, sticky='ew', pady=(8, 8))
    info = ttk.Frame(card, style='Card.TFrame')
    info.grid(row=4, column=0, sticky='ew')
    info.columnconfigure(0, weight=1)
    tk.Label(info, text='STATUS', bg=PANEL, fg=MUTED,
             font=('Segoe UI', 9, 'bold')).grid(row=0, column=0, sticky='w')
    status_label = ttk.Label(info, textvariable=status, style='Card.TLabel',
                             wraplength=520, justify='left')
    status_label.grid(row=1, column=0, sticky='ew', pady=(4, 0))
    fsa_status_label = ttk.Label(info, text='', style='Card.TLabel',
                                 wraplength=520, justify='left')
    fsa_status_label.grid(row=2, column=0, sticky='ew', pady=(6, 0))
    fsa_status_label.grid_remove()
    hold_status_label = ttk.Label(info, text='', style='Card.TLabel',
                                  wraplength=520, justify='left')
    hold_status_label.grid(row=3, column=0, sticky='ew', pady=(4, 0))
    hold_status_label.grid_remove()
    checklist_title = tk.StringVar(value='')
    checklist_frame = tk.Frame(info, bg=PANEL)
    checklist_frame.grid(row=4, column=0, sticky='ew', pady=(8, 0))
    tk.Label(checklist_frame, textvariable=checklist_title, bg=PANEL, fg=ACCENT,
             font=('Segoe UI', 9, 'bold')).pack(anchor='w')
    checklist_body = tk.Frame(checklist_frame, bg=PANEL)
    checklist_body.pack(fill='x', pady=(3, 0))
    apim_status = tk.StringVar(value='')
    apim_button = tk.Button(checklist_frame, text='Check APIM Clear User Data',
                            command=request_apim_check, bg=FIELD, fg=FG,
                            activebackground=PANEL, activeforeground=FG,
                            font=('Segoe UI', 9), bd=0, padx=9, pady=5)
    apim_label = tk.Label(checklist_frame, textvariable=apim_status, bg=PANEL,
                          fg=ACCENT, font=('Segoe UI', 9), anchor='w')
    apim_update_status = tk.StringVar(value='')
    apim_update_button = tk.Button(checklist_frame, text='Check APIM Update',
                                   command=request_apim_update_check, bg=FIELD, fg=FG,
                                   activebackground=PANEL, activeforeground=FG,
                                   font=('Segoe UI', 9), bd=0, padx=9, pady=5)
    apim_update_label = tk.Label(checklist_frame, textvariable=apim_update_status,
                                 bg=PANEL, fg=ACCENT, font=('Segoe UI', 9), anchor='w',
                                 justify='left', wraplength=510)
    manual_frame = tk.Frame(checklist_frame, bg=PANEL)
    tk.Label(manual_frame, text='Select module manually:', bg=PANEL, fg=MUTED,
             font=('Segoe UI', 9)).pack(side='left', padx=(0, 8))
    for module in ('APIM', 'TCU'):
        tk.Button(manual_frame, text=module, command=lambda m=module: choose_26s09_module(m),
                  bg=FIELD, fg=FG, activebackground=PANEL, activeforeground=FG,
                  bd=0, padx=9, pady=4).pack(side='left', padx=(0, 5))
    checklist_frame.grid_remove()
    modules_panel = ModulesPanel(main, on_check=request_module_apim_checks)
    self_test_panel = SelfTestPanel(info)
    self_test_panel.grid(row=5, column=0, sticky='ew', pady=(8, 0))
    self_test_panel.grid_remove()
    refresh_self_test = tk.Button(
        info, text='Refresh Clear and Retest', command=lambda: refresh_clear_retest(),
        bg=FIELD, fg=FG, activebackground=PANEL, activeforeground=FG,
        font=('Segoe UI', 9), bd=0, padx=9, pady=5, cursor='hand2')
    refresh_self_test.grid(row=6, column=0, sticky='w', pady=(4, 0))
    refresh_self_test.grid_remove()
    update_self_test_visibility()
    update_clear_retest_badge()

    def wrap_status(event):
        width = max(1, event.width-4)
        for widget in (status_label, fsa_status_label, hold_status_label):
            widget.configure(wraplength=width)
    info.bind('<Configure>', wrap_status)
    cvsq_panel = tk.Frame(main, bg=PANEL, padx=10, pady=5)
    cvsq_panel.grid(row=2, column=0, sticky='ew', pady=(7, 0))
    cvsq_panel.columnconfigure(1, weight=1)
    cvsq_toggle = tk.Button(cvsq_panel, text='▶', command=toggle_cvsq, bg=PANEL, fg=ACCENT,
                            activebackground=FIELD, activeforeground=FG, bd=0, width=3)
    cvsq_toggle.grid(row=0, column=0, sticky='w')
    tk.Button(cvsq_panel, textvariable=cvsq_heading, command=toggle_cvsq, bg=PANEL, fg=FG,
              activebackground=FIELD, activeforeground=FG, font=('Segoe UI', 9, 'bold'),
              bd=0).grid(row=0, column=1, sticky='w')
    cvsq_details = tk.Frame(cvsq_panel, bg=PANEL)
    cvsq_details.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(4, 0))
    cvsq_details.columnconfigure(0, weight=1)
    cvsq_canvas = tk.Canvas(cvsq_details, bg=FIELD, highlightthickness=0, height=30)
    cvsq_canvas.grid(row=0, column=0, sticky='ew')
    cvsq_scroll = tk.Scrollbar(cvsq_details, orient='horizontal', command=cvsq_canvas.xview)
    cvsq_scroll.grid(row=1, column=0, sticky='ew')
    cvsq_canvas.configure(xscrollcommand=cvsq_scroll.set)
    cvsq_label = tk.Label(cvsq_canvas, textvariable=cvsq_text, bg=FIELD, fg=FG,
                          font=('Segoe UI', 9), padx=8, pady=5, anchor='w')
    cvsq_canvas.create_window((0, 0), window=cvsq_label, anchor='nw')
    cvsq_label.bind('<Configure>', lambda *_: cvsq_canvas.configure(scrollregion=cvsq_canvas.bbox('all')))
    cvsq_details.grid_remove()
    modules_panel.grid(row=3, column=0, sticky='ew', pady=(7, 0))
    buttons = ttk.Frame(main, style='Dark.TFrame')
    buttons.grid(row=4, column=0, sticky='ew', pady=(8, 0))
    for index, (label, action) in enumerate((('Load message', load_message),
                                              ('Open phone form', open_gtac_contact),
                                              ('Clear', clear_fields))):
        buttons.columnconfigure(index, weight=1)
        ttk.Button(buttons, text=label, command=action, style='Phone.Action.TButton').grid(
            row=0, column=index, sticky='ew', padx=4, pady=4)
    tk.Label(main, text='Ctrl+Alt+Shift+F6 Load | F7 Open GTAC | F8 Clear',
             bg=BG, fg=MUTED, font=('Segoe UI', 9)).grid(row=5, column=0, sticky='w', pady=(8, 0))
    fields['TSR'].trace_add('write', on_tsr_changed)
    fields['FSA'].trace_add('write', update_fsa_status)
    fields['FSA'].trace_add('write', update_self_test_visibility)
    fields['FSA'].trace_add('write', update_hold_status)
    fields['FSA'].trace_add('write', reset_svc_status)
    consultation_heading.trace_add('write', update_self_test_visibility)
    update_fsa_status()
    update_hold_status()

    def process_hotkey_queue():
        if state['closing']:
            return
        while True:
            try:
                action = hotkey_queue.get_nowait()
            except queue.Empty:
                break
            try:
                action()
            except Exception as exc:
                status.set('Hotkey action failed: '+type(exc).__name__)
        root.after(QUEUE_CHECK_DELAY_MS, process_hotkey_queue)

    for shortcut, action in (('ctrl+alt+shift+f6', load_message),
                             ('ctrl+alt+shift+f7', open_gtac_contact),
                             ('ctrl+alt+shift+f8', clear_fields)):
        try:
            hotkey_manager.register(shortcut, lambda action=action: hotkey_queue.put(action))
        except Exception as exc:
            print('Global hotkey unavailable:', type(exc).__name__)

    def close_application():
        state['closing'] = True
        cancel_vehicle_capture()
        try:
            hotkey_manager.cleanup()
        finally:
            browser_worker.shutdown()
            root.destroy()

    root.protocol('WM_DELETE_WINDOW', close_application)
    root.after(QUEUE_CHECK_DELAY_MS, process_browser_results)
    root.after(QUEUE_CHECK_DELAY_MS, process_hotkey_queue)
    root.mainloop()
