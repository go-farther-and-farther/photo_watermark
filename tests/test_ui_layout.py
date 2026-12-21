# -*- coding: utf-8 -*-
"""真实 Tk 窗口的布局、操作状态与弹窗归属回归，不读取用户照片。"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))


@pytest.fixture(scope='module')
def display():
    import tkinter as tk

    try:
        win = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'当前环境没有可用的图形显示：{exc}')
    win.withdraw()
    yield win
    if win.winfo_exists():
        win.destroy()


@pytest.fixture
def root(display):
    import tkinter as tk

    before = set(display.tk.call('after', 'info'))
    win = tk.Toplevel(display)
    win.withdraw()
    yield win
    for callback in set(display.tk.call('after', 'info')) - before:
        display.tk.call('after', 'cancel', callback)
    if win.winfo_exists():
        win.destroy()


def test_child_windows_keep_the_workspace_theme(display):
    from tkinter import ttk
    from exif_viewer import open_exif_window

    style = ttk.Style(display)
    previous = style.theme_use()
    style.theme_use('clam')
    try:
        child = open_exif_window(parent=display)
        try:
            assert style.theme_use() == 'clam'
        finally:
            child.destroy()
    finally:
        style.theme_use(previous)


def test_main_window_can_preview_cancel_and_save_interface_colors(monkeypatch, tmp_path):
    import configparser
    import tkinter as tk
    from tkinter import ttk
    import photo_watermark as pw

    settings = configparser.ConfigParser(interpolation=None)
    monkeypatch.setattr(pw, '_ini_config', settings)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'get_base_dir', lambda: tmp_path)
    settings_path = tmp_path / '用户设置.ini'

    def walk(parent):
        for widget in parent.winfo_children():
            yield widget
            yield from walk(widget)

    def inspect(win):
        try:
            style = ttk.Style(win)
            background = style.lookup('Workspace.TFrame', 'background')
            canvas = next(w for w in walk(win) if isinstance(w, tk.Canvas)
                          and '_move_watermark_drag' in w.bind('<B1-Motion>'))
            original_canvas = canvas.cget('background')
            button = next((w for w in walk(win) if isinstance(w, ttk.Button)
                           and w.cget('text') == '配色'), None)
            assert button is not None
            for confirm in ('取消', '保存'):
                button.invoke()
                dialog = next(w for w in win.winfo_children() if isinstance(w, tk.Toplevel))
                picker = next(w for w in walk(dialog) if isinstance(w, ttk.Combobox))
                assert len(picker.cget('values')) >= 6
                panel_colors = set()
                for index in range(len(picker.cget('values')) - 1):
                    picker.current(index)
                    picker.event_generate('<<ComboboxSelected>>')
                    panel_colors.add(style.lookup('Workspace.TFrame', 'background'))
                assert len(panel_colors) >= 5
                picker.current(len(picker.cget('values')) - 1)
                picker.event_generate('<<ComboboxSelected>>')
                field = [w for w in walk(dialog) if isinstance(w, ttk.Entry)
                         and not isinstance(w, ttk.Combobox)][-1]
                field.delete(0, 'end')
                field.insert(0, '#123456')
                assert canvas.cget('background') == '#123456'
                next(w for w in walk(dialog) if isinstance(w, ttk.Button)
                     and w.cget('text') == confirm).invoke()
                if confirm == '取消':
                    assert not settings_path.exists()
                    assert style.lookup('Workspace.TFrame', 'background') == background
                    assert canvas.cget('background') == original_canvas
            assert settings_path.is_file()
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui()
    settings.read(settings_path, encoding='utf-8')

    def inspect_reopened(win):
        try:
            canvas = next(w for w in walk(win) if isinstance(w, tk.Canvas)
                          and '_move_watermark_drag' in w.bind('<B1-Motion>'))
            assert canvas.cget('background') == '#123456'
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect_reopened)
    pw.select_paths_gui()


@pytest.mark.parametrize('tool', ['sr', 'blur', 'exif'])
def test_tool_windows_open_away_from_screen_corner(root, tool):
    """独立启动也应居中显示，不能依赖窗口管理器的左上角默认值。"""
    if tool == 'sr':
        from sr_gui import App
        App(root)
    elif tool == 'blur':
        from blur_gui import App
        App(root)
    else:
        from exif_viewer import open_exif_window
        window = open_exif_window(parent=root)
        root = window
    root.update_idletasks()
    assert (root.winfo_x(), root.winfo_y()) != (0, 0)
    assert root.winfo_y() > 20


def test_sr_blank_table_click_does_not_toggle_previous_row(root):
    """点表格空白处不会误取消上次选中的组。"""
    from sr_gui import App
    from sr_suggest import Verdict

    app = App(root)
    app._populate([Verdict([Path('frame.jpg')] * 4, 0, 'ok', '测试')], 0, False)
    app.tree.selection_set('1')
    app._on_tree_click(SimpleNamespace(x=20, y=10000))
    assert app.checked == {1}


def test_sr_parallel_choices_and_stop_action(root):
    """常用并行数可选也可手填，停止只在合成阶段可点且不打断当前组。"""
    from sr_gui import App
    app = App(root)
    assert '24' in app.thread_picker.cget('values')
    assert str(app.thread_picker.cget('state')) != 'readonly'
    app.var_threads.set('16')
    assert app._read_threads() == 16
    app.var_threads.set('自动')
    assert app._read_threads() == 0
    app.var_threads.set('-1')
    with pytest.raises(ValueError):
        app._read_threads()
    assert app.btn_stop.instate(['disabled'])
    app._composing = True
    app._set_buttons(False)
    app._batch_started = time.monotonic()
    app._group_info = (1, 12, '组01_153833', app._batch_started)
    app._phase = '融合并行: 请求 24，实际 12（按任务数及可用内存分配）'
    app._update_run_status()
    root.geometry('900x680')
    root.update_idletasks()
    assert app.pbar.winfo_rootx() + app.pbar.winfo_width() <= root.winfo_rootx() + root.winfo_width()
    assert app.btn_stop.winfo_viewable()
    assert not app.btn_stop.instate(['disabled'])
    app.btn_stop.invoke()
    assert app._stop_after_group.is_set()
    assert app.btn_stop.instate(['disabled'])
    assert '本组完成后停止' in app.var_status.get()
    app.q.put(('batch_done', {'stopped': True, 'remaining': 2, 'failed': 0,
                             'ok': 1, 'skipped': 0, 'unsuitable': 0}))
    app._poll()
    assert not app._busy and not app._composing
    assert '已停止' in app.var_status.get() and '2' in app.var_status.get()
    app._composing = True
    app._set_buttons(False)
    app.q.put(('batch_error', '模拟写盘失败'))
    app._poll()
    assert '失败' in app.var_status.get()
    assert not app._busy and not app._composing


def test_sr_compose_disabled_until_groups_are_checked(root):
    """合成按钮随勾选状态变化，尚未扫描时不能误触。"""
    from sr_gui import App
    from sr_suggest import Verdict
    from tkinter import ttk

    app = App(root)

    def buttons(widget):
        for child in widget.winfo_children():
            if isinstance(child, ttk.Button):
                yield child
            yield from buttons(child)

    compose = next(b for b in buttons(root) if '合成选中' in str(b.cget('text')))
    assert compose.instate(['disabled'])
    app._populate([Verdict([Path('frame.jpg')] * 4, 0, 'ok', '测试')], 0, False)
    assert not compose.instate(['disabled'])
    app._set_buttons(False)
    assert compose.instate(['disabled'])
    app._set_buttons(True)
    assert not compose.instate(['disabled'])
    app.tree.focus('1')
    app._on_tree_click(SimpleNamespace(keysym='space'))
    assert compose.instate(['disabled'])


def test_sr_selected_file_picker_analyzes_only_explicit_files(root, monkeypatch, tmp_path):
    """选照片后直接分析本批；取消选择不改变已有输入。"""
    import sr_gui
    app = sr_gui.App(root)
    files = [tmp_path / f'frame{i}.nef' for i in range(4)]
    for path in files:
        path.write_bytes(b'fake')
    calls = []
    monkeypatch.setattr(sr_gui.filedialog, 'askopenfilenames', lambda **kw: [str(p) for p in files[::-1]])
    monkeypatch.setattr(app, '_detect', lambda: calls.append(list(app.selected_files)))
    app._pick_files()
    assert app.selected_files == files
    assert calls == [files]
    assert '4' in app.var_src.get()
    assert Path(app.var_dst.get()) == tmp_path
    monkeypatch.setattr(sr_gui.filedialog, 'askopenfilenames', lambda **kw: ())
    app._pick_files()
    assert app.selected_files == files and len(calls) == 1


def test_sr_group_shortcuts_only_restore_recommendations(root):
    """批量选择排除已完成和强制勾选的组，清空时不能启动合成。"""
    from sr_gui import App
    from sr_suggest import Verdict

    app = App(root)
    assert app.btn_detect.instate(['disabled'])
    app._populate([Verdict([Path('frame.nef')] * 5, 0, status, '测试')
                   for status in ('ok', 'no', 'denoise_only', 'done')], 3, False)
    app.tree.focus('2')
    app._on_tree_click(SimpleNamespace(keysym='space'))
    assert app.checked == {1, 2, 3}
    assert '强制尝试' in app.var_status.get()
    app.btn_recommend.invoke()
    assert app.checked == {1, 3}
    assert app.var_selection.get() == '已选 2 组'
    assert [app.tree.set(i, 'check') for i in app.tree.get_children()] == ['☑', '☐', '☑', '☐']
    app.btn_clear.invoke()
    assert not app.checked and app.btn_compose.instate(['disabled'])
    app._set_buttons(False)
    app.btn_recommend.invoke()
    assert not app.checked
    app._set_buttons(True)
    app.btn_recommend.invoke()
    assert app.checked == {1, 3} and app.btn_compose.instate(['!disabled'])
    root.geometry('900x680')
    app.var_advanced.set(True)
    app._toggle_advanced()
    root.update()
    assert app.tree.bbox('1') and app.btn_compose.winfo_viewable()
    app.var_advanced.set(False)
    app._toggle_advanced()
    root.update()
    assert app.plan.winfo_viewable()


def test_sr_input_and_scan_errors_are_actionable(root, monkeypatch, tmp_path):
    """RAW 与同名 JPG 不重复计数，分析失败或空结果不能显示成功。"""
    import sr_gui

    app = sr_gui.App(root)
    files = [tmp_path / name for name in ('a.nef', 'a.jpg', 'b.nef', 'c.nef')]
    for path in files:
        path.touch()
    errors = []
    monkeypatch.setattr(sr_gui.messagebox, 'showerror', lambda title, text, **kw: errors.append(text))
    app.load_files(files)
    assert '当前共 3 张' in errors[0] and not app.selected_files
    assert not app._busy
    app.q.put(('scan_error', '读取错误'))
    app._poll()
    assert '分析失败' in app.var_status.get()
    assert app.results.index('current') == 1
    assert '读取错误' in app.txt.get('1.0', 'end')
    app.q.put(('__VERDICTS__', [], 3, False))
    app._poll()
    assert '没有找到连拍组' in app.var_status.get()
    assert app.results.index('current') == 0
    assert app.btn_compose.instate(['disabled'])
    assert app.btn_recommend.instate(['disabled'])


def test_sr_typed_destination_survives_new_input(root, monkeypatch, tmp_path):
    """保留手填保存目录，打开文件夹按钮不能启动普通文件。"""
    import sr_gui

    opened = []
    monkeypatch.setattr(sr_gui.os, 'startfile', opened.append, raising=False)
    app = sr_gui.App(root)
    assert app.btn_open.instate(['disabled'])
    app.var_dst.set(str(tmp_path))
    app._default_destination(tmp_path / '新输入')
    app.btn_open.invoke()
    assert opened == [str(tmp_path.resolve())]
    file = tmp_path / '普通文件.txt'
    file.touch()
    app.var_dst.set(str(file))
    app.btn_open.invoke()
    assert len(opened) == 1 and '检查路径' in app.var_status.get()


def test_sr_simple_output_controls_and_no_external_engine(root, monkeypatch):
    """保留数量、压缩与高级设置分开，外部引擎不再显示。"""
    from tkinter import ttk
    import sr_gui
    monkeypatch.setattr(sr_gui, '_keep_raw_cfg', 1)
    monkeypatch.setattr(sr_gui, '_compression_cfg', 'jpeg_lossless')
    app = sr_gui.App(root)
    assert app.var_keep_raw.get() == 1
    assert app.var_master.get() == '2.0'
    assert app.var_compression.get() == '无损压缩'
    assert not app.var_compare.get(), '正常合成默认不生成额外的对比图'
    assert app.advanced_frame.winfo_manager() == ''
    app.var_advanced.set(True)
    app._toggle_advanced()
    assert app.advanced_frame.winfo_manager() == 'pack'
    def texts(widget):
        for child in widget.winfo_children():
            if isinstance(child, (ttk.Label, ttk.Button, ttk.Checkbutton)):
                yield str(child.cget('text'))
            yield from texts(child)
    assert not any('K14' in text for text in texts(root))


def test_sr_plan_hints_are_separated_on_screen(root):
    """三条可见建议各自靠住自己的控件，不能首尾相连读成一句话。"""
    import sr_gui
    app = sr_gui.App(root)
    root.geometry('1160x820+40+40')
    root.update()
    hints = [app.keep_raw_hint, app.dng_hint, app.master_hint]
    for hint in hints:
        assert hint.winfo_viewable()
    for left, right in zip(hints, hints[1:]):
        gap = right.winfo_rootx() - (left.winfo_rootx() + left.winfo_width())
        assert gap >= 12, f'建议文字间距只有 {gap}px，会和下一条连在一起'


def test_sr_profile_changes_work_but_not_master_scale(root, monkeypatch, tmp_path):
    """切换档位真实传递计算选项，不能用缩小母版冒充更快。"""
    import sr_gui
    import sr_process
    from sr_suggest import Verdict
    app = sr_gui.App(root)
    app.var_master.set('1.25')
    app.var_profile.set('性能')
    app._apply_profile()
    assert app.var_topk.get() == 8 and not app.var_rl.get()
    app.var_profile.set('质量')
    app._apply_profile()
    assert app.var_topk.get() == 24 and app.var_rl.get()
    assert app.var_master.get() == '1.25'
    app.var_profile.set('性能')
    app._apply_profile()
    files = [tmp_path / f'DSC_{i:04}.NEF' for i in range(1, 5)]
    app._populate([Verdict(files, 0, 'ok', '合成测试')], 0, False)
    app.var_dst.set(str(tmp_path))
    monkeypatch.setattr(sr_gui, '_exe_dir', str(tmp_path))
    received = {}
    def batch(groups, out_dir, kwargs, **rest):
        received.update(groups=groups, kwargs=kwargs)
        return {'ok': 1, 'skipped': 0, 'failed': 0, 'unsuitable': 0}
    monkeypatch.setattr(sr_process, 'run_batch', batch)
    class ImmediateThread:
        def __init__(self, target, **kwargs): self.target = target
        def start(self): self.target()
        def is_alive(self): return False
    monkeypatch.setattr(sr_gui.threading, 'Thread', ImmediateThread)
    app._run()
    assert received['groups'][0][0] == 'DSC_0001-DSC_0004'
    kwargs = received['kwargs']
    assert kwargs['max_frames'] == 8
    assert not kwargs['use_homography'] and not kwargs['use_local_align']
    assert kwargs['use_deghost'] and kwargs['use_noise_weight']
    assert kwargs['master_scale'] == 1.25


def test_sr_usage_guide_is_readonly_scrollable_and_reuses_its_window(root):
    """使用说明可滚动、复用和重开，查看说明不改变用户选片或参数。"""
    import tkinter as tk
    import sr_gui

    app = sr_gui.App(root)
    app.var_profile.set('质量')
    app.var_master.set('1.25')
    app.selected_files = [Path('仅用于测试.nef')]
    before = (app.var_profile.get(), app.var_master.get(), list(app.selected_files))
    app.btn_usage.invoke()
    window = app._usage_window
    root.update()
    assert window.master is root and window.winfo_viewable()
    assert window.grab_current() is None, '说明窗口不能阻塞正在进行的任务'
    pending = list(window.winfo_children())
    text_widgets = []
    while pending:
        widget = pending.pop()
        pending.extend(widget.winfo_children())
        if isinstance(widget, tk.Text):
            text_widgets.append(widget)
    text, = text_widgets
    assert str(text.cget('state')) == 'disabled'
    assert text.cget('wrap') == 'word' and text.cget('yscrollcommand')
    window.geometry('520x360')
    root.update()
    assert text.yview()[1] < 1, '小窗口下说明应支持滚动查看'
    text.yview_moveto(1)
    root.update()
    assert text.yview()[0] > 0
    app.btn_usage.invoke()
    assert app._usage_window is window, '重复打开应复用同一窗口'
    window.destroy()
    app.btn_usage.invoke()
    assert app._usage_window is not window and app._usage_window.winfo_exists()
    assert before == (app.var_profile.get(), app.var_master.get(), app.selected_files)


def test_sr_usage_guide_stays_available_during_composition(root):
    """忙碌时仍可查看提示，且不改变合成状态或发出停止请求。"""
    import sr_gui

    app = sr_gui.App(root)
    app._composing = True
    app._set_buttons(False)
    assert not app.btn_usage.instate(['disabled'])
    app.btn_usage.invoke()
    root.update()
    assert app._usage_window.winfo_viewable()
    assert app._busy and app._composing
    assert not app._stop_after_group.is_set()


@pytest.mark.parametrize('tool', ['sr', 'blur'])
def test_tool_validation_dialog_belongs_to_its_window(root, monkeypatch, tool, tmp_path):
    """输入错误提示归属于当前工具，避免跑到主窗口后面。"""
    calls = []
    if tool == 'sr':
        import sr_gui as gui
        app = gui.App(root)
        app.var_src.set(str(tmp_path / '不存在'))
        action = app._detect
        method = 'showerror'
    else:
        import blur_gui as gui
        app = gui.App(root)
        app.folder.set(str(tmp_path / '不存在'))
        action = app._scan
        method = 'showwarning'
    monkeypatch.setattr(gui.messagebox, method, lambda *a, **kw: calls.append(kw))
    action()
    assert calls and calls[0].get('parent') is root


def test_blur_after_picker_sets_folder_and_excludes_selected_frame(root, monkeypatch, tmp_path):
    """直接选照片即可定位文件夹和编号边界，仍然不包含所选照片。"""
    import tkinter as tk
    from tkinter import ttk
    import blur_gui
    import blur_cull

    folder = tmp_path / '中文照片目录'
    folder.mkdir()
    for name in ('DSC_0655.NEF', 'DSC_0656.NEF', 'DSC_0658.NEF'):
        (folder / name).write_bytes(b'fake raw')
    app = blur_gui.App(root)
    app.folder.set(str(tmp_path))
    calls = []

    def choose(**kwargs):
        calls.append(kwargs)
        return str(folder / 'DSC_0656.NEF')

    monkeypatch.setattr(blur_gui.filedialog, 'askopenfilename', choose)
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)
    buttons = [w for w in walk(root) if isinstance(w, (tk.Button, ttk.Button))
               and '选照片' in str(w.cget('text'))]
    assert buttons, '只看这张之后应提供照片选择按钮'
    buttons[0].invoke()
    assert app.folder.get() == str(folder)
    assert app.after.get() == 'DSC_0656.NEF'
    assert calls[0]['parent'] is root
    assert calls[0]['initialdir'] == str(tmp_path)
    assert [p.name for p in blur_cull.filter_files(
        blur_cull.scan_folder(folder), after=app.after.get())] == ['DSC_0658.NEF']


@pytest.mark.parametrize('choice', ['', '无编号.NEF', 'DSC_0656.txt'])
def test_blur_after_picker_cancel_or_invalid_keeps_existing_filter(
        root, monkeypatch, tmp_path, choice):
    """取消或误选不改变已有范围，非法照片给出所属窗口的提示。"""
    import blur_gui

    app = blur_gui.App(root)
    app.folder.set(str(tmp_path))
    app.after.set('DSC_0600.NEF')
    selected = tmp_path / choice if choice else None
    if selected:
        selected.write_bytes(b'fake raw')
    monkeypatch.setattr(blur_gui.filedialog, 'askopenfilename',
                        lambda **kwargs: str(selected) if selected else '')
    warnings = []
    monkeypatch.setattr(blur_gui.messagebox, 'showwarning',
                        lambda *a, **kw: warnings.append(kw))
    app._pick_after()
    assert app.folder.get() == str(tmp_path)
    assert app.after.get() == 'DSC_0600.NEF'
    assert len(warnings) == bool(choice)
    if warnings:
        assert warnings[0]['parent'] is root


@pytest.mark.parametrize('area', [
    (0, 0, 1920, 1040), (0, 0, 1024, 720),
    (-1920, 0, 0, 1040), (1920, -200, 3200, 700),
])
def test_window_size_stays_inside_work_area(area):
    """覆盖小屏、任务栏、副屏负坐标和屏幕纵向错位。"""
    from ui_common import window_geometry

    w, h, x, y = window_geometry((1240, 820), area)
    assert area[0] + 32 <= x and x + w <= area[2] - 32
    assert area[1] + 32 <= y and y + h <= area[3] - 32


def test_dialog_center_tracks_parent_instead_of_primary_screen():
    from ui_common import window_geometry

    assert window_geometry((600, 400), (-1920, 0, 0, 1040),
                           (-1600, 200, -600, 900)) == (600, 400, -1400, 350)


def test_sr_child_is_positioned_relative_to_visible_parent(root, monkeypatch):
    from sr_gui import open_sr_window
    import ui_common

    area = (0, 0, 1920, 1040)
    monkeypatch.setattr(ui_common, 'get_work_area', lambda *a: area)
    root.geometry('900x600+200+100')
    root.deiconify()
    root.update_idletasks()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    rect = (x, y, x + root.winfo_width(), y + root.winfo_height())
    child = open_sr_window(root)
    child.update_idletasks()
    _, _, expected_x, expected_y = ui_common.window_geometry((1160, 820), area, rect)
    assert abs(child.winfo_x() - expected_x) <= 2
    assert abs(child.winfo_y() - expected_y) <= 2


def test_main_small_screen_keeps_preview_and_start_accessible(monkeypatch):
    """窄屏预览不能被左侧长说明挤成细条，主操作仍保持可见。"""
    import tkinter as tk
    from tkinter import ttk
    import photo_watermark as pw
    import ui_common

    area = (0, 0, 1024, 720)
    monkeypatch.setattr(ui_common, 'get_work_area', lambda *a: area)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'update_ini_value', lambda *a: True)
    monkeypatch.setattr(tk, '_default_root', None)
    observed = {}

    def inspect(win, n=0):
        try:
            win.update()
            win.update_idletasks()
            def walk(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from walk(child)
            for widget in walk(win):
                if isinstance(widget, ttk.Radiobutton) and widget.cget('text') == '单个视图':
                    observed['preview_width'] = widget.master.master.winfo_width()
                if isinstance(widget, ttk.Button) and widget.cget('text') == '开始处理':
                    observed['start_visible'] = widget.winfo_viewable()
                    observed['start_bottom'] = widget.winfo_rooty() + widget.winfo_height()
                if isinstance(widget, ttk.Button) and widget.cget('text') == '取消':
                    observed['footer_visible'] = widget.winfo_viewable()
                    observed['footer_bottom'] = widget.winfo_rooty() + widget.winfo_height()
            observed['window_bottom'] = win.winfo_rooty() + win.winfo_height()
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui()
    assert observed['preview_width'] >= 240
    assert observed['start_visible']
    assert observed['start_bottom'] <= observed['window_bottom']
    assert observed['footer_visible']
    assert observed['footer_bottom'] <= observed['window_bottom']


def test_main_transfers_only_selected_burst_and_requires_export_style(monkeypatch, tmp_path):
    """工作台仅传递多选的连拍，空样式不再意外导出默认白条。"""
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image
    import photo_watermark as pw
    import sr_gui
    from preview_strip import PreviewStrip

    paths = [str(tmp_path / f'照片{i}.jpg') for i in range(5)]
    for path in paths:
        Image.new('RGB', (60, 40)).save(path)
    monkeypatch.setattr(tk, '_default_root', None)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'DEFAULT_STYLE', 'strip')
    monkeypatch.setattr(filedialog, 'askopenfilenames', lambda **_: paths)
    scans = []
    monkeypatch.setattr(sr_gui.App, '_detect', lambda app: scans.append(app.selected_files))

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    def inspect(win):
        try:
            win.update()
            controls = {str(w.cget('text')): w for w in walk(win) if isinstance(w, (ttk.Button, ttk.Checkbutton))}
            strip = next(w for w in walk(win) if isinstance(w, PreviewStrip))
            assert not strip.winfo_viewable()
            controls['选择照片（可多选）'].invoke()
            win.update()
            compose = controls['合成所选连拍']
            assert compose.winfo_viewable() and compose.instate(['disabled'])
            strip.select_all()
            strip._on_click(SimpleNamespace(x=5, y=5, state=4))
            compose.invoke()
            assert scans == [[Path(p) for p in paths[1:]]]
            assert strip.photos == paths
            controls['白底条形'].invoke()
            assert controls['开始处理'].instate(['disabled'])
            assert controls['导出预览'].instate(['disabled'])
            controls['无水印(仅压缩)'].invoke()
            assert controls['开始处理'].instate(['!disabled'])
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui()


def test_main_launches_burst_workbench_and_closes_it_with_the_window(monkeypatch, tmp_path):
    from urllib.error import URLError
    from urllib.request import urlopen
    import tkinter as tk
    from tkinter import filedialog

    from PIL import Image
    import photo_watermark as pw
    import ui_common

    first = tmp_path / '第一组'
    second = tmp_path / '第二组'
    for folder in (first, second):
        folder.mkdir()
        Image.new('RGB', (64, 64)).save(folder / '样张.jpg')

    selections = iter(('', str(first), str(first), str(second)))
    opened = []
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **kw: next(selections))
    monkeypatch.setattr(pw.webbrowser, 'open', lambda url: opened.append(url) or True)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(tk, '_default_root', None)
    monkeypatch.setattr(ui_common, 'get_work_area', lambda *args: (0, 0, 1024, 720))

    def inspect(win):
        def buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Button):
                    yield str(child.cget('text')), child
                yield from buttons(child)

        try:
            win.update()
            win.update_idletasks()
            controls = dict(buttons(win))
            for tool in ('超分', '清糊片'):
                assert any(tool in label and button.winfo_viewable()
                           for label, button in controls.items())
            workbench = controls['连拍工作台']
            assert workbench.winfo_viewable(), {
                '窗口宽度': win.winfo_width(),
                '按钮': [(label, button.winfo_width(), button.winfo_reqwidth())
                         for label, button in controls.items()],
            }
            workbench.invoke()
            assert not opened
            workbench.invoke()
            with urlopen(f'{opened[0]}api/scan', timeout=2) as response:
                assert '第一组' in response.read().decode()
            workbench.invoke()
            assert opened[0] == opened[1]
            workbench.invoke()
            assert opened[2] != opened[0]
            with urlopen(f'{opened[2]}api/scan', timeout=2) as response:
                assert '第二组' in response.read().decode()
            with pytest.raises(URLError):
                urlopen(opened[0], timeout=2)
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui()
    with pytest.raises(URLError):
        urlopen(opened[-1], timeout=2)


def test_main_stays_visible_and_responsive_during_processing(monkeypatch, tmp_path):
    import threading
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image
    import photo_watermark as pw

    photo = tmp_path / 'sample.png'
    Image.new('RGB', (600, 400)).save(photo)
    output = tmp_path / 'framed.png'
    monkeypatch.setattr(sys, 'argv', ['photo_watermark.py', '--output', str(output)])
    monkeypatch.setattr(pw, 'DEFAULT_INPUT', '')
    monkeypatch.setattr(pw, 'DEFAULT_STYLE', 'blur')
    monkeypatch.setattr(pw, 'AUTO_OPEN_OUTPUT', False)
    monkeypatch.setattr(pw, 'ensure_external_configs', lambda: None)
    monkeypatch.setattr(filedialog, 'askopenfilenames', lambda **kw: (str(photo),))
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(tk, '_default_root', None)
    release = threading.Event()
    started = threading.Event()
    calls = []
    export_settings = []

    original = pw.process_single_image

    def process(input_path, *args, **kwargs):
        calls.append(input_path)
        export_settings.append((args[2], kwargs.get('quality', pw.JPEG_QUALITY)))
        started.set()
        release.wait(3)
        return original(input_path, *args, **kwargs)

    monkeypatch.setattr(pw, 'process_single_image', process)

    def inspect(win):
        def buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    yield child
                yield from buttons(child)

        controls = {str(btn.cget('text')): btn for btn in buttons(win)}
        start = controls['开始处理']
        try:
            win.update()
            controls['选择照片（可多选）'].invoke()
            monkeypatch.setattr(pw, 'DEFAULT_TEXT', '新签名')
            monkeypatch.setattr(pw, 'JPEG_QUALITY', 91)
            start.invoke()
            assert started.wait(2)
            win.update()
            assert win.winfo_viewable()
            assert start.instate(['disabled'])
            start.invoke()
            assert calls == [str(photo)]
            assert export_settings == [('新签名', 91)]
            release.set()
            deadline = time.monotonic() + 2
            while start.instate(['disabled']) and time.monotonic() < deadline:
                win.update()
                time.sleep(0.01)
            assert start.instate(['!disabled'])
            assert output.is_file()
        finally:
            release.set()
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.main()


def test_clicking_thumbnail_changes_preview_and_shortcuts_without_changing_batch(monkeypatch, tmp_path):
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image
    import photo_watermark as pw
    from preview_strip import PreviewStrip

    paths = [tmp_path / '横图.jpg', tmp_path / '竖图.jpg']
    for path, size in zip(paths, ((400, 280), (280, 400))):
        Image.new('RGB', size, 'white').save(path)
    paths = [str(path) for path in paths]
    calls = []
    monkeypatch.setattr(filedialog, 'askopenfilenames', lambda **_: paths)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'DEFAULT_STYLE', 'blur')
    monkeypatch.setattr(pw, 'COMPRESS_MAX_EDGE', 3840)
    monkeypatch.setattr(pw, 'JPEG_QUALITY', 95)
    monkeypatch.setattr(pw, 'open_settings_window', lambda *a, **kw: calls.append(kw) or False)
    monkeypatch.setattr(tk, '_default_root', None)

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    def inspect(win):
        try:
            controls = {str(w.cget('text')): w for w in walk(win) if isinstance(w, ttk.Button)}
            controls['选择照片（可多选）'].invoke()
            win.update()
            strip = next(w for w in walk(win) if isinstance(w, PreviewStrip))
            assert strip.winfo_viewable()
            strip.canvas.event_generate('<Button-1>', x=20, y=strip.CANVAS_HEIGHT + 8)
            assert win.getvar('pv_note_var').endswith('竖图.jpg')
            controls['调整样式'].invoke()
            controls['4K · JPEG 95'].invoke()
            assert [(call['focus'], call['preview_photo']) for call in calls] == [
                ('blur', paths[1]), ('output', paths[1])]
            controls['开始处理'].invoke()
        finally:
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass  # 「开始处理」在没有处理回调时会销毁主窗口。

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    assert pw.select_paths_gui()[:2] == (paths, 'blur')


def test_focused_output_saves_only_output_controls(root, monkeypatch):
    from tkinter import ttk
    import photo_watermark as pw

    saved_items = []
    monkeypatch.setattr(pw, 'update_ini_value', lambda *item: saved_items.append(item) or True)
    monkeypatch.setattr(pw, 'refresh_globals_from_ini', lambda: None)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    root.deiconify()
    root.update_idletasks()

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    visible = []

    def inspect():
        win = next(w for w in root.winfo_children() if w.title() == 'Photo Watermark - 设置')
        try:
            win.update_idletasks()
            visible.extend(w.cget('text') for w in walk(win)
                           if isinstance(w, ttk.LabelFrame) and w.winfo_viewable())
            next(w for w in walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '保存').invoke()
        finally:
            if win.winfo_exists():
                win.destroy()

    root.after(100, inspect)
    assert pw.open_settings_window(root, focus='output')
    assert visible == ['输出设置']
    keys = {(section, key) for section, key, _ in saved_items}
    assert ('基础设置', 'JPEG质量') in keys and ('压缩设置', '最大边长') in keys
    assert ('基础设置', '默认样式') not in keys


def test_settings_small_screen_keeps_save_visible_without_changing_main_font(
        root, monkeypatch):
    """小屏通过滚动访问设置，保存固定在底部，打开设置不改变主界面字号。"""
    import tkinter.font as font
    from tkinter import ttk
    import photo_watermark as pw
    import ui_common

    monkeypatch.setattr(ui_common, 'get_work_area', lambda *a: (0, 0, 1024, 720))
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    root.geometry('600x400+100+100')
    root.deiconify()
    root.update_idletasks()
    default_font = font.nametofont('TkDefaultFont', root=root)
    old_size = default_font.cget('size')
    default_font.configure(size=10)
    observed = {}

    def inspect():
        win = next(w for w in root.winfo_children() if w.title() == 'Photo Watermark - 设置')
        try:
            win.update_idletasks()
            def walk(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from walk(child)
            save = next(w for w in walk(win)
                        if isinstance(w, ttk.Button) and w.cget('text') == '保存')
            observed['save_visible'] = save.winfo_viewable()
            observed['save_bottom'] = save.winfo_rooty() + save.winfo_height()
            observed['window_bottom'] = win.winfo_rooty() + win.winfo_height()
            observed['size'] = win.winfo_width(), win.winfo_height()
            observed['font_size'] = default_font.cget('size')
            observed['state'] = win.state()
            observed['parent_visible'] = root.winfo_viewable()
            observed['save_geometry'] = save.winfo_geometry()
            observed['footer_geometry'] = save.master.winfo_geometry()
        finally:
            win.destroy()

    root.after(100, inspect)
    try:
        pw.open_settings_window(parent=root)
        assert observed['save_visible'], str(observed)
        assert observed['save_bottom'] <= observed['window_bottom']
        assert observed['size'][0] <= 960 and observed['size'][1] <= 656
        assert observed['font_size'] == 10
    finally:
        default_font.configure(size=old_size)


def test_grade_settings_expose_and_save_raw_highlight_recovery(root, monkeypatch):
    from tkinter import ttk
    import photo_watermark as pw

    saved_items = []
    observed = {}
    monkeypatch.setattr(pw, 'RAW_RECOVER_HIGHLIGHTS', True)
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'update_ini_value', lambda *item: saved_items.append(item) or True)
    monkeypatch.setattr(pw, 'refresh_globals_from_ini', lambda: None)
    root.deiconify()

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    def inspect():
        win = next(w for w in root.winfo_children() if w.title() == 'Photo Watermark - 设置')
        try:
            win.update_idletasks()
            toggle = next(w for w in walk(win) if isinstance(w, ttk.Checkbutton)
                          and w.cget('text') == '高光恢复（仅 RAW）')
            observed['visible'] = toggle.winfo_viewable()
            observed['default'] = toggle.instate(['selected'])
            toggle.invoke()
            next(w for w in walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '保存').invoke()
        finally:
            if win.winfo_exists():
                win.destroy()

    root.after(100, inspect)
    assert pw.open_settings_window(root, show_grade=True)
    assert observed == {'visible': 1, 'default': True}
    assert ('基础设置', 'RAW高光恢复', '否') in saved_items


def test_main_window_drags_preview_watermark_and_saves_quick_grade(display, tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image
    import photo_watermark as pw
    from quick_grade_panel import QuickGradePanel

    source = tmp_path / '预览.png'
    Image.new('RGB', (640, 420), '#264876').save(source)
    writes, templates = [], []
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: str(source))
    monkeypatch.setattr(pw, 'read_exif', lambda _: {})
    monkeypatch.setattr(pw, 'DEFAULT_STYLE', 'transparent')
    monkeypatch.setattr(pw, 'DEFAULT_TEXT', 'Photo')
    monkeypatch.setattr(pw, 'TRANSPARENT_POSITION', 'bottom-right')
    monkeypatch.setattr(pw, 'GRADE_TEMPLATE', pw.color_grade.OFF_TEMPLATE)
    monkeypatch.setattr(pw, 'GRADE_TEMPLATES', {})
    monkeypatch.setattr(pw, 'update_ini_value', lambda *value: writes.append(value) or True)
    monkeypatch.setattr(pw.color_grade, 'save_template',
                        lambda _, name, params: templates.append((name, dict(params))))
    layers = {}
    pw.render_preview(str(source), ['transparent'], custom_text='Photo', _preview_layers=layers)

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)

    def inspect(win):
        try:
            dock = next(w for w in walk(win) if isinstance(w, ttk.Notebook))
            assert [dock.tab(tab, 'text') for tab in dock.tabs()] == ['样式', '文字', '调色']
            canvas = next(w for w in walk(win) if isinstance(w, tk.Canvas)
                          and '_move_watermark_drag' in w.bind('<B1-Motion>'))
            reset = next(w for w in walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '恢复右下')
            deadline = time.monotonic() + 5
            while not reset.winfo_ismapped() and time.monotonic() < deadline:
                win.update()
                time.sleep(.02)
            assert reset.winfo_ismapped()
            left, top, right, bottom = canvas.bbox(canvas.find_all()[0])
            x0, y0, x1, y1 = layers['bounds']
            x = round(left + (x0 + x1) / 2 * (right - left) / 640)
            y = min(bottom - 2, round(top + (y0 + y1) / 2 * (bottom - top) / 420))
            canvas.event_generate('<ButtonPress-1>', x=x, y=y)
            canvas.event_generate('<B1-Motion>', x=x - 60, y=y - 40)
            canvas.event_generate('<ButtonRelease-1>', x=x - 60, y=y - 40)
            assert isinstance(pw.TRANSPARENT_POSITION, tuple)
            assert pw.TRANSPARENT_POSITION[0] < 1 and pw.TRANSPARENT_POSITION[1] < 1
            assert ('半透明水印', '位置', pw.watermark_position_setting(pw.TRANSPARENT_POSITION)) in writes

            next(w for w in walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '快捷调色').invoke()
            win.update_idletasks()
            panel = next(w for w in walk(win) if isinstance(w, QuickGradePanel))
            assert panel.winfo_ismapped()
            exposure = next(w for w in walk(panel) if isinstance(w, ttk.Scale))
            exposure.set(-.75)
            assert pw.GRADE_TEMPLATES[pw.GRADE_TEMPLATE]['exposure'] == -.75
            exposure.event_generate('<ButtonRelease-1>')
            assert templates == [('当前调色', {'exposure': -.75})]
            assert ('基础设置', '调色模板', '当前调色') in writes

            next(w for w in walk(win) if isinstance(w, ttk.Radiobutton) and w.cget('text') == '原图对比').invoke()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                win.update()
                compare = [w for w in walk(win) if isinstance(w, tk.Canvas) and w.winfo_ismapped()
                           and w.bind('<Double-Button-1>') and w is not canvas]
                images = [w.itemcget(item, 'image') for w in compare for item in w.find_all()
                          if w.type(item) == 'image' and w.itemcget(item, 'image')]
                if len(images) == 2:
                    break
                time.sleep(.02)
            assert len(set(images)) == 2
            native = next(w for w in walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '1:1')
            native.invoke()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                win.update()
                if any(isinstance(w, ttk.Label) and w.cget('text') == '100%' for w in walk(win)):
                    break
                time.sleep(.02)
            else:
                pytest.fail('对比视图未切换到 100%')
            assert all(w.bbox(w.find_all()[0])[2] > 0 for w in compare)
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui()


def test_copy_edit_to_selected_photos_and_review_export(display, tmp_path, monkeypatch):
    import threading
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image
    import photo_watermark as pw
    from preview_strip import PreviewStrip
    from quick_grade_panel import QuickGradePanel
    from curve_editor import CurveEditor
    from tkinter import simpledialog

    photos = [tmp_path / f'{label}.png' for label in 'ABC']
    for file in photos:
        Image.new('RGB', (640, 420), '#224466').save(file)
    monkeypatch.setattr(filedialog, 'askopenfilenames', lambda **_: tuple(map(str, photos)))
    monkeypatch.setattr(simpledialog, 'askstring', lambda *args, **kwargs: '2024-02-29 07:08')
    monkeypatch.setattr(pw, 'get_demo_photo', lambda: '')
    monkeypatch.setattr(pw, 'DEFAULT_STYLE', 'compose')
    monkeypatch.setattr(pw, 'GRADE_TEMPLATE', pw.color_grade.OFF_TEMPLATE)
    monkeypatch.setattr(pw, 'update_ini_value', lambda *_: True)
    finished = threading.Event()
    observed = {}

    def start_export(plan, _brand, edits):
        observed.update(plan=plan, edits=edits)
        finished.set()
        return '完成'

    def walk(parent):
        for widget in parent.winfo_children():
            yield widget
            yield from walk(widget)

    def inspect(win):
        def control(kind, name):
            return next(w for w in walk(win) if isinstance(w, kind) and w.cget('text') == name)

        try:
            win.update()
            control(ttk.Button, '选择照片（可多选）').invoke()
            dock = next(w for w in walk(win) if isinstance(w, ttk.Notebook))
            dock.select(1)
            win.update()
            control(ttk.Radiobutton, '仅调整这张').invoke()
            control(ttk.Button, '左上').invoke()
            control(ttk.Button, '本张拍摄时间…').invoke()
            dock.select(2)
            win.update()
            control(ttk.Checkbutton, '调色仅用于当前照片').invoke()
            panel = next(w for w in walk(win) if isinstance(w, QuickGradePanel))
            next(w for w in walk(panel) if isinstance(w, ttk.Scale)).set(-.75)
            editor = next(w for w in walk(win) if isinstance(w, CurveEditor))
            editor.master.select(editor)
            win.update()
            x, y = map(round, editor._pixel(124, 146))
            editor.canvas.event_generate('<ButtonPress-1>', x=x, y=y)
            editor.canvas.event_generate('<ButtonRelease-1>', x=x, y=y)
            assert len(editor.points) == 3
            curves = editor.curves

            strip = next(w for w in walk(win) if isinstance(w, PreviewStrip))
            strip.canvas.event_generate('<Button-1>', x=10, y=strip.CANVAS_HEIGHT + 8, state=4)
            assert strip.selection() == list(map(str, photos[:2]))
            control(ttk.Button, '复制水印和调色到所选').invoke()
            control(ttk.Button, '导出预览').invoke()
            win.update()
            dialog = next(w for w in win.winfo_children() if isinstance(w, tk.Toplevel))
            assert dialog.title() == '导出预览'
            assert any(isinstance(w, ttk.Label) and '预计 3 张成片' in w.cget('text') for w in walk(dialog))
            control(ttk.Button, '关闭').invoke()
            control(ttk.Button, '开始处理').invoke()
            assert finished.wait(2)
            keys = list(map(pw.photo_edit_key, photos))
            assert observed['edits'][keys[0]]['positions']['compose_signature'] == 'top-left'
            assert observed['edits'][keys[1]]['positions']['compose_signature'] == 'top-left'
            assert observed['edits'][keys[1]]['grade'][0] == {'exposure': -.75, 'curves': curves}
            assert observed['edits'][keys[0]]['captured'] == '2024-02-29 07:08'
            assert 'captured' not in observed['edits'][keys[1]]
            assert observed['edits'][keys[2]]['positions'] == {}
            assert observed['edits'][keys[2]]['grade'][0] == {}
            assert len(observed['plan']) == 3
        finally:
            win.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', inspect)
    pw.select_paths_gui(on_export=start_export)


# ---------- 预览照片选择与提示（选 RAW 不再静默回退示例图） ----------

def test_pick_preview_photo_prefers_supported_files(tmp_path):
    """文件后缀在支持列表 → 直接返回；文件夹 → 取其中第一张支持格式。"""
    import photo_watermark as pw
    jpg = tmp_path / "IMG_0001.JPG"
    jpg.write_bytes(b"jpg")
    assert pw.pick_preview_photo([str(jpg)]) == str(jpg)
    up = tmp_path / "IMG_0002.JPG"          # 大写后缀同样命中
    up.write_bytes(b"jpg")
    assert pw.pick_preview_photo([str(up)]) == str(up)

    folder = tmp_path / "raw_and_jpg"
    folder.mkdir()
    (folder / "DSC_0001.NEF").write_bytes(b"x")
    (folder / "DSC_0002.jpg").write_bytes(b"jpg")
    assert pw.pick_preview_photo([str(folder)]) == str(folder / "DSC_0002.jpg")


def test_pick_preview_photo_accepts_raw(tmp_path):
    """选 RAW 文件或仅含 RAW 的文件夹时保留原始选择。"""
    import photo_watermark as pw
    nef = tmp_path / "DSC_0950.NEF"
    nef.write_bytes(b"x")
    assert pw.pick_preview_photo([str(nef)]) == str(nef)

    folder = tmp_path / "raw_only"
    folder.mkdir()
    for n in range(3):
        (folder / f"DSC_000{n}.RW2").write_bytes(b"x")
    assert pw.pick_preview_photo([str(folder)]) == str(folder / "DSC_0000.RW2")

    assert pw.pick_preview_photo([]) is None
    assert pw.pick_preview_photo(None) is None


def test_preview_strip_includes_explicit_files_and_folder_photos_once(tmp_path):
    import photo_watermark as pw
    jpg = tmp_path / 'B.JPG'
    raw = tmp_path / 'A.RW2'
    jpg.touch()
    raw.touch()
    (tmp_path / 'notes.txt').touch()
    assert list(pw.iter_preview_photos([tmp_path, raw, jpg])) == [str(jpg), str(raw)]
    assert list(pw.iter_preview_photos([raw, tmp_path])) == [str(raw), str(jpg)]


def test_preview_note_text_branches(tmp_path):
    """三分支文案：未选 → 原说明；可预览 → 显示文件名；无可预览 → 显式提示。"""
    import photo_watermark as pw
    jpg = tmp_path / "IMG_1.jpg"
    jpg.write_bytes(b"jpg")
    assert pw.preview_note_text(None, False) == "未选照片时自动使用示例照片预览"
    assert pw.preview_note_text(str(jpg), True) == f"预览照片：{jpg.name}"
    note = pw.preview_note_text(None, True)
    assert "可预览" in note and "示例图" in note


# ---------- 全部视图网格形状（纯函数；格子排布的 GUI 行为由
# devtests/layout_shot_grid.py 独立脚本验证——tkinterdnd2 在 pytest 进程里
# 与 display fixture 的既有 Tk 解释器冲突会卡死，不能进 CI） ----------

def test_grid_shape_all_branches():
    """勾选数 → 行列数：1 个整幅大图，2 个一行两格，3-4→2×2，5-6→2×3，7→2×4。"""
    import photo_watermark as pw
    assert pw.grid_shape(0) == (0, 0)
    assert pw.grid_shape(1) == (1, 1)
    assert pw.grid_shape(2) == (1, 2)
    assert pw.grid_shape(3) == (2, 2)
    assert pw.grid_shape(4) == (2, 2)
    assert pw.grid_shape(5) == (3, 2)
    assert pw.grid_shape(6) == (3, 2)
    assert pw.grid_shape(7) == (4, 2)
    assert pw.grid_shape(-3) == (0, 0)


# ---------- 预览样式集：无水印(仅压缩)不参与预览 ----------

def test_preview_styles_excludes_none_and_keeps_order():
    """无水印(none)不改变照片本体、预览无信息量 → 不参与预览；
    其余样式按 STYLE_OPTIONS 定义顺序输出。"""
    import photo_watermark as pw
    codes = [k for k, _, _ in pw.STYLE_OPTIONS]
    assert 'none' in codes and 'parameter_card' in codes
    got = pw.preview_styles(codes)
    assert 'none' not in got and len(got) == len(codes) - 1
    assert got == [k for k in codes if k != 'none']          # 顺序不变
    assert pw.preview_styles(['none']) == []                 # 只勾无水印 → 空集
    assert pw.preview_styles([]) == []
    assert pw.preview_styles(None) == []
    # 乱序输入仍按定义顺序输出
    assert pw.preview_styles(['none', 'blur', 'strip']) == ['strip', 'blur']


# ---------- 智能网格方向：横图上下堆叠、竖图左右并排；画布贴照片形状 ----------

def test_grid_shape_auto_follows_photo_orientation():
    """无面板尺寸时按照片方向启发式：横图行多列少、竖图行少列多；未知回退均衡。"""
    import photo_watermark as pw
    assert pw.grid_shape_auto(0, 1.33) == (0, 0)
    assert pw.grid_shape_auto(1, 1.33) == (1, 1)
    # 2 张：横图上下、竖图左右、方图视作横图
    assert pw.grid_shape_auto(2, 1.5) == (2, 1)
    assert pw.grid_shape_auto(2, 1.0) == (2, 1)
    assert pw.grid_shape_auto(2, 0.75) == (1, 2)
    # 3 个以上：横图 行=ceil(n/2) 列=2；竖图 行=2 列=ceil(n/2)
    assert pw.grid_shape_auto(3, 1.33) == (2, 2)
    assert pw.grid_shape_auto(4, 1.33) == (2, 2)
    assert pw.grid_shape_auto(5, 1.33) == (3, 2)
    assert pw.grid_shape_auto(6, 1.33) == (3, 2)
    assert pw.grid_shape_auto(3, 0.75) == (2, 2)
    assert pw.grid_shape_auto(5, 0.75) == (2, 3)
    assert pw.grid_shape_auto(6, 0.75) == (2, 3)
    # 方向未知 → 原均衡布局
    assert pw.grid_shape_auto(2, None) == pw.grid_shape(2)
    assert pw.grid_shape_auto(7, None) == pw.grid_shape(7)


def test_grid_shape_auto_picks_best_area_for_panel_shape():
    """给面板尺寸时按「图片显示面积最大」择优：
    窄高面板竖着排（3张横图=3行1列，每格占满面板宽）、宽扁面板横着排。"""
    import photo_watermark as pw
    # 用户实测场景：面板 ~520×1150（窄高），3 张横图 → 竖着排 3 行 1 列
    assert pw.grid_shape_auto(3, 1.5, 520, 1150) == (3, 1)
    # 2 张横图在窄高面板 → 上下
    assert pw.grid_shape_auto(2, 1.5, 520, 1150) == (2, 1)
    # 宽扁面板（1290×600）横图 → 左右/少行多列
    assert pw.grid_shape_auto(2, 1.5, 1290, 600) == (1, 2)
    assert pw.grid_shape_auto(3, 1.5, 1290, 600) == (1, 3)
    # 常规最大化窗口（1290×880）6 张横图 → 2×3
    assert pw.grid_shape_auto(6, 1.5, 1290, 880) == (2, 3)
    # 6 张横图在窄高面板 → 3×2（行优先占满宽度）
    assert pw.grid_shape_auto(6, 1.5, 520, 1150) == (3, 2)
    # 竖图在窄高面板 → 仍竖着排（每格宽度是最大瓶颈）
    assert pw.grid_shape_auto(2, 0.75, 520, 1150) == (2, 1)
    # 用户实测场景的精确复现：面板 288×1036（窄高）→ 竖排 3 行 1 列
    assert pw.grid_shape_auto(3, 1.5, 288, 1036) == (3, 1)
    # 面板尺寸无效（<120，窗口未量好）→ 回退启发式
    assert pw.grid_shape_auto(3, 1.5, 0, 0) == (2, 2)
    assert pw.grid_shape_auto(3, 1.5, 100, 100) == (2, 2)
    # 极小但有效的面板：面积择优仍给可行解（格子按下限 80×60；
    # r=3 时 hug=90×60 面积 5400 > r=1 的 80×53=4267 → 竖排胜出）
    assert pw.grid_shape_auto(3, 1.5, 200, 150) == (3, 1)


def test_fit_aspect_box_hugs_photo_shape():
    """画布取格内照片长宽比的最大内接矩形：横图在窄高格里限宽、在宽扁格里限高。"""
    import photo_watermark as pw
    assert pw.fit_aspect_box(100, 100, None) == (100, 100)      # 未知→整格
    w, h = pw.fit_aspect_box(460, 790, 4 / 3)                   # 横图进窄高格→限宽
    assert abs(w - 460) < 1 and abs(h - 345) < 1 and abs(w / h - 4 / 3) < 0.01
    w, h = pw.fit_aspect_box(956, 300, 4 / 3)                   # 横图进宽扁格→限高
    assert abs(w - 400) < 1 and abs(h - 300) < 1
    w, h = pw.fit_aspect_box(500, 700, 0.75)                    # 竖图进更瘦的格→限宽
    assert abs(w - 500) < 1 and abs(h - 666.7) < 1
    w, h = pw.fit_aspect_box(300, 700, 0.75)                    # 竖图进宽格→限高
    assert abs(w - 300) < 1 and abs(h - 400) < 1
    w, h = pw.fit_aspect_box(0, 100, 1.33)                      # 异常尺寸原样返回
    assert (w, h) == (0, 100)
    w, h = pw.fit_aspect_box(100, 100, 99)                      # 极端比例夹紧到 5:1 防御荒谬值
    assert abs(w - 100) < 1 and abs(h - 20) < 1


# ---------- 格子尺寸口径统一（多列溢出回归）：选形评估的格子 = 实际画出的格子 ----------

def test_grid_shape_auto_shapes_fit_inside_panel():
    """任意选出的行列组合，行宽/列高都必须放进面板，多列不再横向溢出。

    旧口径把格宽按 2 列写死：(pw-44)//2。3 列以上每列还有自己的 padx
    与画布高亮开销没被摊进去，实测最大化窗口 6 格溢出 693px；且
    _fit_state 缓存面板尺寸后溢出永不自愈。现在选形（grid_shape_auto）
    与摆放（_apply_preview_layout）共用 grid_cell_box，口径一致。"""
    import photo_watermark as pw
    for n in range(1, 8):
        for aspect in (1.5, 0.75):
            for panel_w, panel_h in ((1290, 880), (1900, 900), (520, 1150), (800, 900)):
                rows, cols = pw.grid_shape_auto(n, aspect, panel_w, panel_h)
                if rows == 0:
                    continue
                box_w, box_h = pw.grid_cell_box(rows, cols, panel_w, panel_h)
                w, _h = pw.fit_aspect_box(box_w, box_h, aspect)
                # 行宽 = 每格画布宽 + 高亮边框 2 + padx 12；LabelFrame 内边距 20
                row_w = cols * (int(w) + 2 + 12)
                assert row_w <= panel_w - 20, \
                    (n, aspect, panel_w, panel_h, rows, cols, row_w)
                # 列高 = 每行画布盒 + 图注/pady 43（同一 43 口径）
                assert rows * (box_h + 43) <= panel_h - 20, \
                    (n, aspect, panel_w, panel_h, rows, cols)


def test_grid_cell_box_positive_and_keeps_two_column_budget():
    """grid_cell_box 对任意行列不除零、结果恒为正；2 列口径与旧实现一致
    （选形结果不因统一口径而变）；空网格仍回 (0,0) 不进尺寸计算。"""
    import photo_watermark as pw
    assert pw.grid_shape_auto(0, 1.5, 800, 900) == (0, 0)
    for rows, cols in ((0, 0), (1, 1), (3, 1), (1, 7), (6, 2)):
        box_w, box_h = pw.grid_cell_box(rows, cols, 800, 900)
        assert box_w > 0 and box_h > 0
    box_w, box_h = pw.grid_cell_box(3, 2, 1290, 880)
    # 横向 = 旧预算 (pw-44)/2 再减画布高亮 2px/列（旧 44 恰好=内边距 20+两列
    # padx 24，量到 2 列时一致；高亮 2px 是旧口径漏掉的溢出来源之一）
    assert abs(box_w - (1290 - 20 - 14 * 2) / 2) < 1e-9
    assert abs(box_h - ((880 - 100) / 3 - 43)) < 1e-9   # 旧纵向预算 (ph-100)/r - 43


# ---------- 照片长宽比带 EXIF 方向转正（竖拍被当横图的回归）----------

def test_image_aspect_honors_exif_orientation(tmp_path):
    """相机竖拍存横向像素 + Orientation=6/8：布局长宽比必须按转正后算。

    旧 _image_aspect 直接用 im.size，竖拍照片长宽比 1.5（横）而预览渲染
    是 0.67（竖），两边口径不一致，「竖图左右并排」永远排不出来。"""
    import photo_watermark as pw
    from PIL import Image
    im = Image.new('RGB', (600, 400), (10, 20, 30))
    for tag in (5, 6, 7, 8):                            # 5-8 都表示旋转了 90°
        p = tmp_path / f'orientation_{tag}.jpg'
        exif = Image.Exif()
        exif[0x0112] = tag
        im.save(p, exif=exif.tobytes())
        got = pw.image_aspect(str(p))
        assert abs(got - 400 / 600) < 1e-6, (tag, got)
    for tag in (1, 2, 3, 4):                            # 不换向的取向原样保留
        p = tmp_path / f'plain_{tag}.jpg'
        exif = Image.Exif()
        exif[0x0112] = tag
        im.save(p, exif=exif.tobytes())
        assert abs(pw.image_aspect(str(p)) - 1.5) < 1e-6, tag
    # 无 EXIF → 原始像素比；坏文件/None/空串 → None（布局回退均衡模式）
    p = tmp_path / 'no_exif.jpg'
    im.save(p)
    assert abs(pw.image_aspect(str(p)) - 1.5) < 1e-9
    bad = tmp_path / 'bad.jpg'
    bad.write_bytes(b'not an image')
    assert pw.image_aspect(str(bad)) is None
    assert pw.image_aspect(None) is None
    assert pw.image_aspect('') is None


def test_sr_synth_modes_and_auto_per_group_routing(root, monkeypatch, tmp_path):
    """验证自动推荐/1x净彩/1.5x/2x 模式徽章显示及自动按组分配目标倍率。"""
    import sr_gui
    import sr_process
    from sr_suggest import Verdict

    monkeypatch.setattr(sr_gui, '_exe_dir', str(tmp_path))
    app = sr_gui.App(root)
    assert app.var_mode.get() == '自动推荐'

    g1 = [tmp_path / f'DSC_{i:04}.NEF' for i in range(1, 5)]
    g2 = [tmp_path / f'DSC_{i:04}.NEF' for i in range(11, 20)]
    g3 = [tmp_path / f'DSC_{i:04}.NEF' for i in range(31, 45)]
    verdicts = [
        Verdict(g1, 0, 'denoise_only', '三脚架净彩', suggested_frames=4, recommended_scale=1.0),
        Verdict(g2, 0, 'ok', '折中超分', suggested_frames=9, recommended_scale=1.5),
        Verdict(g3, 0, 'ok', '满血超分', suggested_frames=14, recommended_scale=2.0),
    ]
    app._populate(verdicts, 0, False)
    assert app.checked == {1, 2, 3}
    row_badges = [app.tree.item(str(i), 'values')[4] for i in (1, 2, 3)]
    assert '1x 净彩' in row_badges[0]
    assert '1.5x 超分' in row_badges[1]
    assert '2x 超分' in row_badges[2]

    app.var_dst.set(str(tmp_path))
    captured = {}

    def fake_batch(groups, out_dir, kwargs, **rest):
        captured.update(groups=groups, kwargs=kwargs, rest=rest)
        return {'ok': 3, 'skipped': 0, 'failed': 0, 'unsuitable': 0}

    monkeypatch.setattr(sr_process, 'run_batch', fake_batch)

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
        def is_alive(self):
            return False

    monkeypatch.setattr(sr_gui.threading, 'Thread', ImmediateThread)
    app._run()
    gkw = captured['rest']['group_kwargs']
    assert gkw['DSC_0001-DSC_0004']['scale'] == 1.0
    assert gkw['DSC_0001-DSC_0004']['max_frames'] == 12
    assert gkw['DSC_0011-DSC_0019']['scale'] == 1.5
    assert gkw['DSC_0011-DSC_0019']['max_frames'] == 14
    assert 'DSC_0031-DSC_0044' not in gkw and captured['kwargs']['scale'] == 2.0

    # 手动切到固定 1x 原像素净彩模式：不再按组拆分，统一走 1.0x 原生网格
    app.var_mode.set('1x 原像素净彩')
    app._apply_mode()
    captured.clear()
    app._run()
    assert captured['kwargs']['scale'] == 1.0
    assert captured['kwargs']['master_scale'] is None
    assert 'group_kwargs' not in captured['rest']


def test_sr_manual_topk_override_and_forced_no_group(root, monkeypatch, tmp_path):
    """自动模式+均衡档下用户手填最大帧数不被静默截断；手动勾选不建议组可触发 strict_gates=False 强制合成。"""
    import types
    import sr_gui
    import sr_process
    from sr_suggest import Verdict

    monkeypatch.setattr(sr_gui, '_exe_dir', str(tmp_path))
    app = sr_gui.App(root)
    app.var_mode.set('自动推荐')
    app._apply_mode()
    app.var_profile.set('均衡')
    app._apply_profile()

    g_ok = [tmp_path / f'DSC_{i:04}.NEF' for i in range(1, 7)]
    g_force = [tmp_path / f'DSC_{i:04}.NEF' for i in range(11, 17)]
    g_unsupported = [tmp_path / f'DSC_{i:04}.NEF' for i in range(21, 25)]
    app._populate([
        Verdict(g_ok, 0, 'ok', '推荐 1x 净彩', suggested_frames=6, recommended_scale=1.0),
        Verdict(g_force, 0, 'no', '焦点主体持续运动（局部连续变化 40%）', recommended_scale=0.0),
        Verdict(g_unsupported, 0, 'no', 'RAW 压缩格式暂不支持（HE*）', recommended_scale=0.0),
    ], 0, False)
    assert app.checked == {1}

    # 空格尝试勾选不支持的压缩格式组应被拒绝；勾选运动拦截组应允许强制尝试
    app.tree.focus('3')
    app._on_tree_click(types.SimpleNamespace(keysym='space', y=0))
    assert 3 not in app.checked
    app.tree.focus('2')
    app._on_tree_click(types.SimpleNamespace(keysym='space', y=0))
    assert app.checked == {1, 2}

    # 用户手动将“每组最多用帧”改为 20（不同于自动默认 16），不应被 1x 档位的 12 截断
    app.var_topk.set(20)
    app.var_dst.set(str(tmp_path))
    captured = {}

    def fake_batch(groups, out_dir, kwargs, **rest):
        captured.update(groups=groups, kwargs=kwargs, rest=rest)
        return {'ok': 2, 'skipped': 0, 'failed': 0, 'unsuitable': 0}

    monkeypatch.setattr(sr_process, 'run_batch', fake_batch)

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
        def is_alive(self):
            return False

    monkeypatch.setattr(sr_gui.threading, 'Thread', ImmediateThread)
    app._run()
    assert captured['kwargs']['max_frames'] == 20
    gkw = captured['rest']['group_kwargs']
    assert gkw['DSC_0001-DSC_0006']['max_frames'] == 20
    assert gkw['DSC_0001-DSC_0006']['scale'] == 1.0
    assert gkw['DSC_0011-DSC_0016']['strict_gates'] is False
    assert gkw['DSC_0011-DSC_0016']['scale'] == 1.0
    assert gkw['DSC_0011-DSC_0016']['max_frames'] == 20
