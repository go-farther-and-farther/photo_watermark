# -*- coding: utf-8 -*-
"""复现诊断：选择照片后预览仍显示示例图。

自动驱动主窗口「选择照片」按钮（对话框打补丁返回测试文件），
用包一层日志的 render_preview 记录每次渲染的入参/异常，
区分三种假设：
  H1 选了不支持的格式（RAW）→ _first_photo 静默回退示例图
  H2 渲染线程崩溃 → 轮询死循环、画面停在旧图
  H3 渲染成功但显示层没换图
用法: py -3 devtests/preview_select_repro.py
"""
import sys
import tempfile
import tkinter as tk
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import tkinterdnd2  # noqa: E402
from tkinter import filedialog as _fd  # noqa: E402
from tkinter import ttk as _ttk  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix='preview_repro_'))
JPG = TMP / '测试照片.jpg'
NEF = TMP / '测试照片.NEF'

calls = []          # render_preview 调用日志
captured = []       # 捕获的 Tk 根窗口


def _make_inputs():
    from PIL import Image
    Image.new('RGB', (1200, 800), (100, 150, 200)).save(JPG)
    NEF.write_bytes(b'fake raw bytes')      # 只有后缀有意义


def _find_button(w, text):
    for c in w.winfo_children():
        if isinstance(c, (tk.Button, _ttk.Button)) and text in (str(c.cget('text')) or ''):
            return c
        r = _find_button(c, text)
        if r:
            return r
    return None


def _canvases(w, out):
    for c in w.winfo_children():
        if isinstance(c, tk.Canvas):
            out.append(c)
        _canvases(c, out)
    return out


def _dump_display(tag):
    """打印每个 Canvas 上显示的 PhotoImage 尺寸，判断画面停在谁身上。"""
    root = captured[0]
    cvs = _canvases(root, [])
    info = []
    for cv in cvs:
        try:
            for item in cv.find_all():
                img_name = ''
                try:
                    img_name = cv.itemcget(item, 'image')
                except Exception:
                    pass
                if img_name:
                    w = root.nametowidget(img_name).width() if img_name else 0
                    info.append(f'{cv.winfo_name()}#{item}:{img_name}({w}px)')
        except Exception:
            pass
    print(f'[{tag}] 画布显示: {info or "（无图像 item）"}')


def _patch_render(pw):
    orig = pw.render_preview

    def wrapped(photo, styles, **kw):
        calls.append(('call', Path(photo).name if photo else photo))
        try:
            r = orig(photo, styles, **kw)
            calls.append(('ok', Path(photo).name if photo else photo))
            return r
        except Exception as e:
            calls.append(('raise', Path(photo).name if photo else photo, repr(e)))
            raise

    pw.render_preview = wrapped


def main():
    _make_inputs()
    orig_tk = tkinterdnd2.TkinterDnD.Tk

    class Rec(orig_tk):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            captured.append(self)
            self.after(2500, self._pick_jpg)

        def _pick_jpg(self):
            import photo_watermark as pw
            _patch_render(pw)
            _fd.askopenfilenames = lambda **kw: (str(JPG),)
            btn = _find_button(self, '选择照片')
            print('SMOKE 找到选择照片按钮:', btn is not None)
            btn.invoke()
            self.after(3000, self._pick_nef)

        def _pick_nef(self):
            print('SMOKE ---- 选 JPG 之后 ----')
            note = self.getvar('pv_note_var')
            ok_render = any(c[0] == 'ok' and c[1] == JPG.name for c in calls)
            print(f'SMOKE JPG 提示: {note}')
            print(f'SMOKE JPG 渲染命中测试照片: {ok_render}')
            assert '预览照片' in note and JPG.name in note, f'JPG 提示不对: {note}'
            assert ok_render, 'JPG 未被渲染'
            calls.clear()

            _fd.askopenfilenames = lambda **kw: (str(NEF),)
            btn = _find_button(self, '选择照片')
            btn.invoke()
            self.after(3000, self._finish)

        def _finish(self):
            note = self.getvar('pv_note_var')
            print(f'SMOKE NEF 提示: {note}')
            demo_render = any(c[0] == 'ok' and c[1] == 'demo_photo.jpg' for c in calls)
            print(f'SMOKE NEF 回退渲染示例图: {demo_render}')
            assert 'RAW' in note and '示例图' in note, f'NEF 应显式提示 RAW: {note}'
            assert demo_render, 'NEF 场景应回退渲染示例图'
            print('SMOKE PASS：选 JPG 正常预览，选 NEF 显式提示不再静默')
            self.destroy()

    tkinterdnd2.TkinterDnD.Tk = Rec

    # 防止收尾路径弹窗阻塞
    import tkinter.messagebox as _mb
    for name in ('showinfo', 'showwarning', 'showerror', 'askyesno', 'askokcancel'):
        setattr(_mb, name, lambda *a, **kw: 'yes' if name.startswith('ask') else 'ok')

    import photo_watermark as pw
    pw.main()
    print('SMOKE done')


if __name__ == '__main__':
    main()
