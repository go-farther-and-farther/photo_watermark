# -*- coding: utf-8 -*-
"""照片工作台的界面配色与实时预览。"""
import json
import re
import tkinter as tk
from tkinter import colorchooser, ttk

from ui_common import place_window


FIELDS = {'window': '窗口背景', 'panel': '面板背景', 'accent': '强调色', 'canvas': '照片画布'}
PRESETS = {
    '夜蓝': ('#11151d', '#181e29', '#abb8ff', '#0b1018'),
    '石墨': ('#161616', '#222222', '#c4c4c4', '#101010'),
    '雾白': ('#e4e9f0', '#f5f7fb', '#375eb1', '#d7dee8'),
    '暖砂': ('#e9dfd2', '#fbf4e9', '#99492e', '#ddd0bf'),
    '松绿': ('#141d1a', '#1c2b25', '#8ac8a2', '#0e1713'),
}
DEFAULT_PRESET = next(iter(PRESETS))
CUSTOM = '自定义'
CONFIG_SECTION = '界面外观'
CONFIG_KEY = '工作台配色'


def valid_color(value):
    return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None


def preset_colors(name):
    return dict(zip(FIELDS, PRESETS[name]))


def read_appearance(raw):
    """兼容没有配色设置和手工编辑过的配置文件。"""
    try:
        setting = json.loads(raw)
    except (ValueError, TypeError):
        setting = {}
    if not isinstance(setting, dict):
        setting = {}
    name = setting.get('preset')
    if not isinstance(name, str) or name not in (*PRESETS, CUSTOM):
        name = DEFAULT_PRESET
    custom = setting.get('custom')
    if not isinstance(custom, dict):
        custom = {}
    return name, {role: custom[role].lower() for role in FIELDS if valid_color(custom.get(role))}


def _rgb(color):
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def _mix(base, color, strength):
    channels = (round(x + (y - x) * strength) for x, y in zip(_rgb(base), _rgb(color)))
    return '#{:02x}{:02x}{:02x}'.format(*channels)


def _foreground(background):
    rgb = (channel / 255 for channel in _rgb(background))
    linear = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb)
    luminance = sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))
    return '#000000' if luminance > .179 else '#ffffff'


def _palette(name, custom):
    colors = preset_colors(DEFAULT_PRESET if name == CUSTOM else name)
    if name == CUSTOM:
        colors.update(custom)
    panel, accent = colors['panel'], colors['accent']
    text = _foreground(panel)
    header = _mix(colors['window'], accent, .14)
    field = _mix(panel, text, .07)
    selection = _mix(panel, accent, .22)
    return dict(colors, text=text, muted=_mix(panel, text, .70),
                border=_mix(panel, text, .25), field=field, field_text=_foreground(field),
                hover=_mix(panel, text, .12), selection=selection, selection_text=_foreground(selection),
                thumb=_mix(panel, accent, .68),
                header=header, header_text=_foreground(header), accent_text=_foreground(accent),
                error='#ffd0cb' if text == '#ffffff' else '#9c2020')


class WorkspaceTheme:
    """更新工作台的 ttk 样式和直接绘制颜色的控件。"""

    def __init__(self, root, raw, font):
        self.root = root
        self.style = ttk.Style(root)
        self.style.theme_use('clam')
        for prefix, kind in (('Horizontal', 'TScale'), ('Vertical', 'TScrollbar')):
            self.style.layout(f'{prefix}.Workspace.{kind}', self.style.layout(f'{prefix}.{kind}'))
        self.style.configure('Workspace.TNotebook.Tab', padding=(14, 8))
        self.style.configure('Workspace.TButton', padding=(7, 5))
        self.style.configure('WorkspacePrimary.TButton', font=font, padding=(12, 6))
        self.style.configure('Workspace.TLabelframe.Label', font=font)
        self._widgets = []
        self._subscribers = []
        self.saved = read_appearance(raw)
        self.apply(*self.saved)

    def bind_colors(self, widget, **roles):
        self._widgets.append((widget, roles))
        widget.configure(**{option: self.colors[role] for option, role in roles.items()})
        return widget

    def subscribe(self, callback):
        self._subscribers.append(callback)
        callback(self.colors)

    def apply(self, name, custom):
        self.colors = c = _palette(name, custom)
        style = self.style
        for kind in ('Frame', 'Label', 'Labelframe', 'Labelframe.Label', 'Notebook', 'Notebook.Tab',
                     'Checkbutton', 'Radiobutton', 'Button', 'Combobox', 'Entry'):
            style.configure(f'Workspace.T{kind}', background=c['panel'], foreground=c['text'],
                            bordercolor=c['border'], lightcolor=c['panel'], darkcolor=c['panel'],
                            focuscolor=c['accent'], indicatorcolor=c['field'])
        for kind in ('Button', 'Checkbutton', 'Radiobutton', 'Notebook.Tab', 'Combobox'):
            style.map(f'Workspace.T{kind}',
                      background=[('selected', c['selection']), ('active', c['hover'])],
                      foreground=[('disabled', c['muted']), ('selected', c['selection_text'])],
                      indicatorcolor=[('alternate', c['accent']), ('selected', c['accent'])])
        style.configure('WorkspaceMuted.TLabel', background=c['panel'], foreground=c['muted'])
        style.configure('WorkspaceError.TLabel', background=c['panel'], foreground=c['error'])
        style.configure('Workspace.TPanedwindow', background=c['window'])
        style.configure('Workspace.TCombobox', fieldbackground=c['field'], arrowcolor=c['text'],
                        foreground=c['field_text'], selectbackground=c['selection'],
                        selectforeground=c['selection_text'])
        style.map('Workspace.TCombobox', fieldbackground=[('readonly', c['field'])])
        style.configure('Workspace.TEntry', fieldbackground=c['field'], foreground=c['field_text'],
                        insertcolor=c['field_text'], selectbackground=c['selection'],
                        selectforeground=c['selection_text'])
        style.map('Workspace.TEntry', fieldbackground=[('disabled', c['panel'])],
                  foreground=[('disabled', c['muted'])])
        for name in ('Horizontal.Workspace.TScale', 'Vertical.Workspace.TScrollbar'):
            style.configure(name, background=c['thumb'], troughcolor=c['field'],
                            arrowcolor=_foreground(c['thumb']), bordercolor=c['border'],
                            lightcolor=c['thumb'], darkcolor=c['thumb'], gripcount=0)
            style.map(name, background=[('active', c['accent'])])
        style.configure('WorkspacePrimary.TButton', background=c['accent'], foreground=c['accent_text'],
                        lightcolor=c['accent'], darkcolor=c['accent'], bordercolor=c['border'])
        style.map('WorkspacePrimary.TButton', background=[('disabled', c['field']),
                  ('active', _mix(c['accent'], c['accent_text'], .12))],
                  foreground=[('disabled', c['muted'])])
        self._widgets[:] = [(widget, roles) for widget, roles in self._widgets if widget.winfo_exists()]
        for widget, roles in self._widgets:
            widget.configure(**{option: c[role] for option, role in roles.items()})
        for callback in self._subscribers:
            callback(c)


def open_appearance_window(theme, write_setting):
    """预览直接作用到工作台；保存失败可继续编辑或取消。"""
    root = theme.root
    win = tk.Toplevel(root)
    win.withdraw()
    win.title('界面配色')
    win.transient(root)
    selected, saved_custom = theme.saved
    name = tk.StringVar(win, value=selected)
    preset = preset_colors(DEFAULT_PRESET if selected == CUSTOM else selected)
    custom = dict(preset, **saved_custom) if saved_custom else None

    body = ttk.Frame(win, style='Workspace.TFrame', padding=16)
    body.pack(fill='both', expand=True)
    body.columnconfigure(2, weight=1)
    ttk.Label(body, text='配色方案', style='Workspace.TLabel').grid(row=0, column=0, sticky='w')
    picker = ttk.Combobox(body, textvariable=name, values=(*PRESETS, CUSTOM),
                          state='readonly', style='Workspace.TCombobox')
    picker.grid(row=0, column=1, columnspan=3, sticky='ew', padx=(10, 0), pady=(0, 8))
    fields, rows = {}, []
    message = tk.StringVar(win)
    editing_fields = False

    def values():
        return {role: var.get().strip().lower() for role, var in fields.items()}

    def preview(*_):
        nonlocal custom
        if editing_fields or name.get() != CUSTOM:
            return
        chosen = values()
        if all(map(valid_color, chosen.values())):
            custom = chosen
            message.set('')
            theme.apply(CUSTOM, chosen)
        else:
            message.set('请输入六位色值，例如 #123456。')

    def populate(colors):
        nonlocal editing_fields
        editing_fields = True
        try:
            for role, var in fields.items():
                var.set(colors[role])
        finally:
            editing_fields = False

    def select(_event=None):
        scheme = name.get()
        colors = (custom or preset) if scheme == CUSTOM else preset_colors(scheme)
        populate(colors)
        for entry, button in rows:
            entry.state(['!disabled' if scheme == CUSTOM else 'disabled'])
            button.state(['!disabled' if scheme == CUSTOM else 'disabled'])
        message.set('')
        theme.apply(scheme, colors)

    def copy_preset():
        # 允许从当前预设重新开始，也可直接选「自定义」继续上次编辑。
        nonlocal custom
        if name.get() != CUSTOM:
            custom = dict(preset)
            name.set(CUSTOM)
            select()

    def change_preset(event):
        nonlocal preset
        if name.get() != CUSTOM:
            preset = preset_colors(name.get())
        select(event)

    def pick_color(role):
        current = fields[role].get().strip()
        _, color = colorchooser.askcolor(color=current if valid_color(current) else theme.colors[role],
                                          parent=win, title=FIELDS[role])
        if color:
            fields[role].set(color)

    def cancel(_event=None):
        theme.apply(*theme.saved)
        win.destroy()

    def save():
        if name.get() == CUSTOM:
            preview()
            if message.get():
                return
        setting = (name.get(), custom or {})
        if not write_setting(CONFIG_SECTION, CONFIG_KEY,
                             json.dumps(dict(preset=setting[0], custom=setting[1]), ensure_ascii=False)):
            message.set('配色保存失败，请重试。')
            return
        theme.saved = setting
        win.destroy()

    for row, (role, label) in enumerate(FIELDS.items(), 1):
        ttk.Label(body, text=label, style='Workspace.TLabel').grid(row=row, column=0, sticky='w', pady=4)
        var = fields[role] = tk.StringVar(win)
        var.trace_add('write', preview)
        entry = ttk.Entry(body, textvariable=var, width=12, style='Workspace.TEntry')
        entry.grid(row=row, column=1, padx=10, sticky='ew')
        swatch = tk.Label(body, width=4)
        swatch.grid(row=row, column=2, sticky='ew', padx=(0, 8))
        theme.bind_colors(swatch, background=role)
        button = ttk.Button(body, text='选色…', style='Workspace.TButton', command=lambda r=role: pick_color(r))
        button.grid(row=row, column=3)
        rows.append((entry, button))

    ttk.Button(body, text='以此预设自定义', style='Workspace.TButton', command=copy_preset).grid(
        row=5, column=0, columnspan=4, sticky='w', pady=(9, 0))
    ttk.Label(body, textvariable=message, style='WorkspaceError.TLabel').grid(
        row=6, column=0, columnspan=4, sticky='w', pady=4)
    actions = ttk.Frame(body, style='Workspace.TFrame')
    actions.grid(row=7, column=0, columnspan=4, sticky='e')
    ttk.Button(actions, text='取消', style='Workspace.TButton', command=cancel).pack(side='left', padx=6)
    ttk.Button(actions, text='保存', style='WorkspacePrimary.TButton', command=save).pack(side='left')
    picker.bind('<<ComboboxSelected>>', change_preset)
    select()
    win.protocol('WM_DELETE_WINDOW', cancel)
    win.bind('<Escape>', cancel)
    place_window(win, root, min_size=(340, 280))
    win.grab_set()
    picker.focus_set()
