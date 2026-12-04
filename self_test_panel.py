"""Tkinter Clear and Retest status + collapsible DTC list for Consult Eater.

This widget is self-contained. Parent must place it inside the STATUS frame.
Call panel.set_result(result) on Tkinter's main thread only.
"""
import tkinter as tk

PANEL = '#202a39'
FIELD = '#17202d'
FG = '#e8edf5'
MUTED = '#b9c5d6'
ACCENT = '#45b8f5'


def evaluate_clear_retest(result, svc_modules):
    """Return (color state, reason) without assuming unverified data is a pass."""
    result = result or {}
    status = result.get('status')
    if status == 'not_found':
        return 'red', 'No Self Test found in checked sessions'
    if status != 'found':
        return 'amber', 'Clear and Retest not verified'
    dtcs = result.get('dtcs')
    if not isinstance(dtcs, list):
        return 'amber', 'DTC data unavailable'
    if not isinstance(svc_modules, (list, tuple, set)):
        return 'amber', 'SVC module list unavailable'
    names = {str(m).strip().upper() for m in svc_modules if isinstance(m, str) and m.strip()}
    if not names:
        return 'amber', 'SVC module list unavailable'
    for row in dtcs:
        if not isinstance(row, dict):
            return 'amber', 'Unrecognized DTC entry'
        if str(row.get('module') or '').strip().upper() in names:
            return 'red', 'DTC on an SVC module'
    observed = {str(row.get('module') or '').strip().upper() for row in result.get('rows', [])
                if isinstance(row, dict)}
    if not names.issubset(observed):
        return 'amber', 'Not all SVC modules appear in Self Test results'
    return 'green', 'No DTCs on SVC modules'


class SelfTestPanel(tk.Frame):
    def __init__(self, master, **kwargs):
        super().__init__(master, bg=PANEL, **kwargs)
        self.heading = tk.StringVar(value='Clear and Retest | Not checked')
        self.details = tk.StringVar(value='')
        self.expanded = False
        self.toggle = tk.Button(self, text='▶', width=3, bg=PANEL, fg=ACCENT,
                                activebackground=FIELD, activeforeground=FG,
                                bd=0, command=self.toggle_dtcs)
        self.toggle.grid(row=0, column=0, sticky='w')
        self.toggle.grid_remove()
        tk.Label(self, textvariable=self.heading, bg=PANEL, fg=FG,
                 font=('Segoe UI', 9, 'bold'), anchor='w').grid(row=0, column=1, sticky='ew')
        self.columnconfigure(1, weight=1)
        tk.Label(self, textvariable=self.details, bg=PANEL, fg=MUTED,
                 font=('Segoe UI', 9), anchor='w').grid(row=1, column=1, sticky='ew')
        self.dtc_frame = tk.Frame(self, bg=PANEL)
        self.dtc_frame.grid(row=2, column=0, columnspan=2, sticky='ew')
        self.dtc_frame.grid_remove()
        self.dtc_rows = []

    def toggle_dtcs(self):
        if not self.dtc_rows:
            return
        self.expanded = not self.expanded
        self.toggle.configure(text='▼' if self.expanded else '▶')
        if self.expanded:
            self.dtc_frame.grid()
        else:
            self.dtc_frame.grid_remove()

    def reset(self):
        self.heading.set('Clear and Retest | Not checked')
        self.details.set('')
        self.dtc_rows = []
        self.expanded = False
        self.toggle.configure(text='▶')
        self.toggle.grid_remove()
        self.dtc_frame.grid_remove()
        for widget in self.dtc_frame.winfo_children():
            widget.destroy()

    def set_result(self, result):
        self.reset()
        state = result.get('status')
        if state == 'found':
            self.heading.set('Clear and Retest | ' + str(result.get('session_date') or 'Found'))
            self.dtc_rows = result.get('dtcs') or []
            self.details.set(f"{result.get('modules_checked', 0)} module results | "
                             f"{result.get('pass_count', 0)} Pass | {len(self.dtc_rows)} DTC(s)")
            if self.dtc_rows:
                self.toggle.grid()
                for item in self.dtc_rows:
                    code = item.get('dtc', '')
                    ft = item.get('failure_type', '')
                    line = f"{item.get('module', '?')} | {code}" + (f":{ft}" if ft else '')
                    desc = item.get('description', '').replace('\n', ' ').strip()
                    status = item.get('status_byte', '')
                    if status:
                        line += f" | ST {status}"
                    if desc:
                        line += f"\n{desc}"
                    tk.Label(self.dtc_frame, text=line, bg=PANEL, fg=FG,
                             justify='left', anchor='w', wraplength=460,
                             font=('Segoe UI', 9)).pack(fill='x', anchor='w', pady=2)
        elif state == 'not_found':
            self.heading.set('Clear and Retest | Not found (last 10 days)')
        else:
            self.heading.set('Clear and Retest | Unable to verify')
            self.details.set(result.get('message', 'No verified result'))
