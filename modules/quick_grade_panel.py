# -*- coding: utf-8 -*-
"""主窗口的快捷调色滑杆，数值与调色模板一致。"""
import tkinter as tk
from functools import partial
from tkinter import font, ttk

from color_grade import PARAM_DEFS


_QUICK_KEYS = ('exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'temp')
_FIELDS = tuple(field for field in PARAM_DEFS if field[1] in _QUICK_KEYS)


class QuickGradePanel(ttk.Frame):
    """即时发出参数变化，鼠标或键盘收手后通知调用方保存。"""

    def __init__(self, parent, on_change, on_commit, *, stack=False, style_prefix='', fields=None):
        super().__init__(parent, style=style_prefix + 'TFrame')
        self._on_change = on_change
        self._on_commit = on_commit
        self._fields = fields if fields is not None else _FIELDS
        self._scales = {}
        self._variables = {}
        self._labels = {}
        self._changed = False
        self._loading = False
        columns = 1 if stack else 2
        self.columnconfigure(tuple(range(columns)), weight=1, uniform='quick_grade')
        label_width = max(font.nametofont('TkDefaultFont', root=self).measure(field[0])
                          for field in self._fields) + 6 if stack and self._fields else 0

        for index, (title, key, default, low, high) in enumerate(self._fields):
            row, column = divmod(index, columns)
            cell = ttk.Frame(self, style=style_prefix + 'TFrame')
            cell.grid(row=row, column=column, sticky='ew', padx=(0, 8) if column == 0 else 0, pady=2)
            cell.columnconfigure(1, weight=1)
            cell.columnconfigure(0, minsize=label_width)
            ttk.Label(cell, text=title, width=0 if stack else 4, style=style_prefix + 'TLabel').grid(
                row=0, column=0, sticky='w')
            digits = 3 if key == 'shadows' else 2
            variable = tk.DoubleVar(self, value=default)
            value_label = ttk.Label(cell, text=f'{default:.{digits}f}', width=6, anchor='e',
                                    style=style_prefix + 'TLabel')
            scale = ttk.Scale(cell, from_=low, to=high, length=90, takefocus=True, variable=variable,
                              command=partial(self._change, key, digits), style=style_prefix + 'TScale')
            scale.grid(row=0, column=1, sticky='ew')
            value_label.grid(row=0, column=2, sticky='e')
            self._scales[key] = scale
            self._variables[key] = variable
            self._labels[key] = value_label

            step = 10 ** -digits
            for name, delta in (('Left', -step), ('Down', -step), ('Right', step), ('Up', step)):
                scale.bind(f'<KeyPress-{name}>', partial(self._step, scale, delta))
                scale.bind(f'<KeyRelease-{name}>', self._commit)
            scale.bind('<ButtonRelease-1>', self._commit)

    def load(self, params):
        """载入模板参数，缺少的项使用恒等值，不触发变化或保存。"""
        params = params or {}
        self._loading = True
        try:
            for _, key, default, low, high in self._fields:
                digits = 3 if key == 'shadows' else 2
                value = max(low, min(high, params.get(key, default)))
                self._variables[key].set(value)
                self._labels[key].configure(text=f'{value:.{digits}f}')
        finally:
            self._changed = False
            self._loading = False

    def set_enabled(self, enabled):
        """启用或锁定整组滑杆。"""
        state = '!disabled' if enabled else 'disabled'
        for scale in self._scales.values():
            scale.state([state])

    def _change(self, key, digits, raw_value):
        if self._loading or self._scales[key].instate(['disabled']):
            return
        value = round(float(raw_value), digits)
        old_value = float(self._labels[key].cget('text'))
        self._variables[key].set(value)
        if value != old_value:
            self._labels[key].configure(text=f'{value:.{digits}f}')
            self._changed = True
            self._on_change(key, value)

    def _step(self, scale, delta, _event):
        if scale.instate(['!disabled']):
            scale.set(scale.get() + delta)
        return 'break'

    def _commit(self, _event):
        if self._changed:
            self._changed = False
            self._on_commit()
