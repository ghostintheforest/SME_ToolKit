"""GUI-only module review panel for Consult Eater.

No vehicle-history queries or module checks are performed here.
"""
import tkinter as tk
from tkinter import ttk

PANEL = '#1f2937'
FIELD = '#334155'
FG = '#f9fafb'
MUTED = '#cbd5e1'
ACCENT = '#38bdf8'

MODULE_CHECKS = {
    'APIM': ('Clear User Data reset', 'Software update'),
    'TCU': ('Software update', 'CAN offered', 'CAN selected'),
    'PCM': ('Software update', 'Programming method', 'Programming outcome'),
    'GWM': ('Software update', 'Programming method', 'Programming outcome'),
    'BCM': ('Software update', 'Programming method', 'Programming outcome'),
}


class ModulesPanel(tk.Frame):
    """Collapsible selector and read-only placeholders for future module checks."""

    def __init__(self, master, on_check=None):
        super().__init__(master, bg=PANEL, padx=10, pady=7)
        self.on_check = on_check
        self.results = {}
        self.expanded = False
        self.selected = tk.StringVar(value='TCU')
        self.heading = tk.StringVar(value='Modules')
        self.summary = tk.StringVar(value='Select a module to review available checks.')
        self.toggle_button = tk.Button(
            self, text='▶', command=self.toggle, bg=PANEL, fg=ACCENT,
            activebackground=FIELD, activeforeground=FG, bd=0, width=3)
        self.toggle_button.grid(row=0, column=0, sticky='w')
        tk.Button(self, textvariable=self.heading, command=self.toggle,
                  bg=PANEL, fg=FG, activebackground=FIELD, activeforeground=FG,
                  font=('Segoe UI', 9, 'bold'), bd=0).grid(row=0, column=1, sticky='w')
        self.columnconfigure(1, weight=1)

        self.details = tk.Frame(self, bg=PANEL)
        self.details.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(8, 0))
        self.details.columnconfigure(1, weight=1)
        tk.Label(self.details, text='Module', bg=PANEL, fg=MUTED,
                 font=('Segoe UI', 9)).grid(row=0, column=0, sticky='w', padx=(0, 10))
        self.combo = ttk.Combobox(self.details, textvariable=self.selected,
                                  values=tuple(MODULE_CHECKS), state='readonly', width=12)
        self.combo.grid(row=0, column=1, sticky='w')
        self.combo.bind('<<ComboboxSelected>>', self._refresh)
        self.checks = tk.Frame(self.details, bg=PANEL)
        self.checks.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(8, 4))
        self.check_button = tk.Button(
            self.details, text='Check APIM', command=self._check, state='disabled',
            bg=FIELD, fg=MUTED, disabledforeground=MUTED, bd=0, padx=9, pady=5,
            font=('Segoe UI', 9))
        self.check_button.grid(row=2, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self._refresh()
        self.details.grid_remove()

    def _refresh(self, _event=None):
        module = self.selected.get()
        for child in self.checks.winfo_children():
            child.destroy()
        for row, label in enumerate(MODULE_CHECKS.get(module, ())):
            tk.Label(self.checks, text=label, bg=PANEL, fg=FG,
                     font=('Segoe UI', 9), anchor='w').grid(row=row, column=0, sticky='w', pady=2)
            tk.Label(self.checks, text='Not checked', bg=PANEL, fg=MUTED,
                     font=('Segoe UI', 9), anchor='w').grid(row=row, column=1, sticky='w', padx=(20, 0), pady=2)
        self.heading.set(f'Modules | {module}')
        self.check_button.configure(state='normal' if module == 'APIM' and self.on_check else 'disabled',
                                    text='Check APIM' if module == 'APIM' else 'Check Module (coming soon)')
        for label, value in self.results.get(module, {}).items():
            self.set_result(label, value, module)

    def _check(self):
        if self.selected.get() == 'APIM' and self.on_check:
            self.on_check()

    def set_result(self, label, value, module='APIM'):
        self.results.setdefault(module, {})[label] = str(value)
        if self.selected.get() != module:
            return
        labels = MODULE_CHECKS.get(module, ())
        if label in labels:
            row = labels.index(label)
            widgets = self.checks.grid_slaves(row=row, column=1)
            if widgets:
                widgets[0].configure(text=str(value), fg=ACCENT)

    def toggle(self):
        self.expanded = not self.expanded
        self.toggle_button.configure(text='▼' if self.expanded else '▶')
        if self.expanded:
            self.details.grid()
        else:
            self.details.grid_remove()

    def reset(self):
        """Clear only display state; do not modify any existing consultation workflow."""
        self.results.clear()
        self.selected.set('TCU')
        self._refresh()
