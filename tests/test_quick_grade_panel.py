# -*- coding: utf-8 -*-
"""桌面快捷调色使用真实 Tk 控件验证滑杆行为。"""
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'modules'))

from color_grade import PARAM_DEFS
from quick_grade_panel import QuickGradePanel


@pytest.fixture
def panel_events():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'当前环境没有可用的图形显示：{exc}')
    try:
        changes, commits = [], []
        panel = QuickGradePanel(root, lambda *args: changes.append(args), lambda: commits.append(True))
        panel.pack(fill='x')
        root.update()
        yield root, panel, changes, commits
    finally:
        root.destroy()


def _scales(widget):
    for child in widget.winfo_children():
        if isinstance(child, ttk.Scale):
            yield child
        yield from _scales(child)


def test_load_is_silent_and_uses_template_ranges(panel_events):
    _, panel, changes, commits = panel_events
    scales = list(_scales(panel))
    expected = [(default, low, high) for _, key, default, low, high in PARAM_DEFS
                if key in {'exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'temp'}]
    assert [(scale.get(), float(scale.cget('from')), float(scale.cget('to'))) for scale in scales] == expected
    panel.load({'exposure': 0.35, 'contrast': 1.12})
    assert scales[0].get() == pytest.approx(0.35)
    assert scales[1].get() == pytest.approx(1.12)
    assert scales[4].get() == 1
    assert changes == commits == []
    panel.load(None)
    assert scales[0].get() == 0
    assert scales[1].get() == 1
    assert changes == commits == []


def test_slider_reports_normalized_changes_and_commits_once_on_release(panel_events):
    root, panel, changes, commits = panel_events
    exposure, contrast, highlights, shadows, *_ = _scales(panel)
    shadows.set(0.0124)
    exposure.set(-0.75)
    assert changes == [('shadows', 0.012), ('exposure', -0.75)]
    assert not commits
    exposure.event_generate('<ButtonRelease-1>')
    exposure.event_generate('<ButtonRelease-1>')
    root.update()
    assert commits == [True]

    contrast.focus_force()
    root.update()
    contrast.event_generate('<KeyPress-Right>')
    contrast.event_generate('<KeyRelease-Right>')
    root.update()
    assert changes[-1] == ('contrast', 1.01)
    assert commits == [True, True]

    panel.set_enabled(False)
    assert all(scale.instate(['disabled']) for scale in _scales(panel))
    highlights.event_generate('<KeyPress-Right>')
    highlights.event_generate('<KeyRelease-Right>')
    root.update()
    assert changes[-1] == ('contrast', 1.01)
    panel.set_enabled(True)
    assert all(scale.instate(['!disabled']) for scale in _scales(panel))
