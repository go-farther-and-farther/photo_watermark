# -*- coding: utf-8 -*-
"""全部视图网格布局验证：只排已勾选样式 + 拉大窗口自适应 + 截图目视。

为什么独立脚本不入 pytest：tkinterdnd2 的 tkdnd 二进制包无法在本进程
已有第二个 Tk 解释器时加载（display fixture 先建 root 会卡死），见
tests/test_ui_layout.py 同名小节的说明。

用法: py -3 devtests/layout_shot_grid.py   （弹一次主窗口，自动截图四张）
"""
import contextlib
import io
import sys
import time
import tkinter as tk
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import tkinterdnd2  # noqa: E402
from tkinter import ttk  # noqa: E402

OUT_DIR = PROJECT_ROOT / 'devtests'
STYLE_LABELS = ('白底条形', '半透明', '纯色边框', '模糊边框',
                '艺术字体', '官方LOGO', '无水印(仅压缩)')
fails = []
captured = []


def _walk(w, pred):
    out = []
    for c in w.winfo_children():
        if pred(c):
            out.append(c)
        out.extend(_walk(c, pred))
    return out


def _shot(root, name):
    root.update_idletasks()
    root.attributes('-topmost', True)
    root.lift()
    root.update()
    from PIL import ImageGrab
    scale = ImageGrab.grab().width / root.winfo_screenwidth()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    img = ImageGrab.grab(bbox=(int(x * scale), int(y * scale),
                               int((x + w) * scale), int((y + h) * scale)))
    out = OUT_DIR / name
    img.save(out)
    print(f'SHOT {out} ({img.width}x{img.height})')


def _snapshot(root):
    cbs = _walk(root, lambda c: isinstance(c, ttk.Checkbutton)
                and str(c.cget('text')) in STYLE_LABELS)
    cells = [f for f in _walk(root, lambda c: isinstance(c, ttk.Frame)
                              and c.winfo_children()
                              and isinstance(c.winfo_children()[0], tk.Canvas))
             if f.grid_info()]
    checked = [str(cb.cget('text')) for cb in cbs if cb.instate(['selected'])]
    return checked, len(cells)


def _check(name, cond, detail):
    print(('PASS' if cond else 'FAIL'), name, detail)
    if not cond:
        fails.append(f'{name}: {detail}')


def main():
    orig = tkinterdnd2.TkinterDnD.Tk

    class Rec(orig):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            captured.append(self)
            self.after(1800, self._s1)

        def _cells_geo(self):
            """每格画布的实际尺寸，验证格子真的变大。"""
            root = self
            out = []
            for f in _walk(root, lambda c: isinstance(c, ttk.Frame)
                           and c.winfo_children()
                           and isinstance(c.winfo_children()[0], tk.Canvas)):
                if f.grid_info():
                    cv = f.winfo_children()[0]
                    out.append((cv.winfo_width(), cv.winfo_height()))
            return out

        def _grid_rc(self):
            """已摆放格子的 (用过几行, 用过几列)。"""
            frames = [f for f in _walk(self, lambda c: isinstance(c, ttk.Frame)
                       and c.winfo_children()
                       and isinstance(c.winfo_children()[0], tk.Canvas)) if f.grid_info()]
            if not frames:
                return 0, 0
            rows = {f.grid_info()['row'] for f in frames}
            cols = {f.grid_info()['column'] for f in frames}
            return len(rows), len(cols)

        def _cv_aspect(self):
            geo = self._cells_geo()
            if not geo:
                return 0
            w, h = geo[0]
            return (w / h) if h else 0

        def _demo_aspect(self):
            from PIL import Image
            with Image.open(PROJECT_ROOT / 'input' / 'demo_photo.jpg') as im:
                return im.width / im.height

        def _s1(self):
            self.deiconify()
            checked, n_cells = _snapshot(self)
            _check('初始格子数=预览样式数', n_cells == len([c for c in checked if c != '无水印(仅压缩)']),
                   f'勾{len(checked)}个 格{n_cells}个 geo={self._cells_geo()[:2]}')
            _shot(self, 'layout_grid_默认勾选.png')
            # 恰好两张横图（示例照 1.5:1）→ 应上下堆叠（2行1列），画布贴照片比例
            for cb in _walk(self, lambda c: isinstance(c, ttk.Checkbutton)
                            and str(c.cget('text')) in STYLE_LABELS):
                want = str(cb.cget('text')) in ('白底条形', '半透明')
                if cb.instate(['selected']) != want:
                    cb.invoke()
            self.after(1500, self._s2h)

        def _s2h(self):
            checked, n_cells = _snapshot(self)
            rc = self._grid_rc()
            _check('2张横图=上下堆叠', len(checked) == 2 and n_cells == 2 and rc == (2, 1),
                   f'勾{len(checked)} 格{n_cells} 行列{rc}')
            asp, want = self._cv_aspect(), self._demo_aspect()
            _check('画布贴照片比例', abs(asp - want) <= 0.1, f'画布{asp:.3f} vs 照片{want:.3f}')
            _shot(self, 'layout_grid_2横图上下.png')
            # 3 张横图 + 窄高窗口 → 应竖着排 3 行 1 列，且不横向溢出
            for cb in _walk(self, lambda c: isinstance(c, ttk.Checkbutton)
                            and str(c.cget('text')) == '模糊边框'):
                if not cb.instate(['selected']):
                    cb.invoke()
            self.geometry('1000x1150+0+0')
            self.after(2000, self._s2n)

        def _s2n(self):
            checked, n_cells = _snapshot(self)
            rc = self._grid_rc()
            _check('窄高窗口3张=竖排3行1列', len(checked) == 3 and n_cells == 3 and rc == (3, 1),
                   f'勾{len(checked)} 格{n_cells} 行列{rc}')
            frames = [f for f in _walk(self, lambda c: isinstance(c, ttk.Frame)
                       and c.winfo_children()
                       and isinstance(c.winfo_children()[0], tk.Canvas)) if f.grid_info()]
            win_right = self.winfo_rootx() + self.winfo_width()
            cell_right = max(f.winfo_rootx() + f.winfo_width() for f in frames)
            _check('格子不横向溢出窗口', cell_right <= win_right + 8,
                   f'格子右缘{cell_right} 窗口右缘{win_right}')
            panels = _walk(self, lambda c: isinstance(c, ttk.LabelFrame)
                           and '实时预览' in str(c.cget('text')))
            pw_ = panels[0].winfo_width() if panels else 0
            geo = self._cells_geo()
            _check('竖排格子占满面板宽', geo and geo[0][0] >= pw_ - 60,
                   f'首格宽 {geo[0][0] if geo else 0} / 面板宽 {pw_}')
            _shot(self, 'layout_grid_窄高3张竖排.png')
            self.geometry('')                     # 还原自然尺寸
            for cb in _walk(self, lambda c: isinstance(c, ttk.Checkbutton)
                            and str(c.cget('text')) in STYLE_LABELS):
                if not cb.instate(['selected']):
                    cb.invoke()
            self.after(1500, self._s2)

        def _s2(self):
            checked, n_cells = _snapshot(self)
            # 无水印(仅压缩)不参与预览：全勾 7 个 → 6 格（横图→3行×2列）
            rc = self._grid_rc()
            _check('全勾7个显示6格', len(checked) == 7 and n_cells == 6 and rc == (3, 2),
                   f'勾{len(checked)} 格{n_cells} 行列{rc}')
            asp, want = self._cv_aspect(), self._demo_aspect()
            _check('画布贴照片比例(6格)', abs(asp - want) <= 0.1, f'画布{asp:.3f} vs 照片{want:.3f}')
            _shot(self, 'layout_grid_全勾6格.png')
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            self.geometry(f'{sw}x{sh}+0+0')
            self.after(2000, self._s3)

        def _s3(self):
            checked, n_cells = _snapshot(self)
            _check('拉大后仍6格', n_cells == 6, f'格{n_cells}')
            geo = self._cells_geo()
            _check('拉大后格子横向变宽', all(w > 400 for w, _ in geo[:2]),
                   f'前两格宽高={geo[:2]}')
            # 最后一格底边不得贴出窗口（防裁切）
            last = [f for f in _walk(self, lambda c: isinstance(c, ttk.Frame)
                     and c.winfo_children()
                     and isinstance(c.winfo_children()[0], tk.Canvas)) if f.grid_info()]
            if last:
                bot = max(f.winfo_rooty() + f.winfo_height() for f in last)
                _check('末行不被窗口底裁切', bot <= self.winfo_rooty() + self.winfo_height(),
                       f'末格底={bot} 窗口底={self.winfo_rooty() + self.winfo_height()}')
            # 多列时最右格不得超出窗口右缘（与 _s2n 同口径；多列格子宽按列数
            # 均分后才量得出真实溢出，2 列时代码写死恰好放得下、量不出来）
            if last:
                win_right = self.winfo_rootx() + self.winfo_width()
                cell_right = max(f.winfo_rootx() + f.winfo_width() for f in last)
                _check('拉大后格子不横向溢出窗口', cell_right <= win_right + 8,
                       f'格子右缘{cell_right} 窗口右缘{win_right} 溢出{cell_right - win_right}px')
            _shot(self, 'layout_grid_拉大窗口.png')
            self.after(1500, self._s4)

        def _s4(self):
            """只勾「无水印(仅压缩)」/全部取消：全屏不该开黑窗、缩放不再报错。"""
            # 全屏按钮是预览面板视图行里的 ttk.Button「⛶ 全屏」；标题栏那个
            # 同名 tk.Button 走窗口全屏切换（F11 同款），别点错
            fs_btns = _walk(self, lambda c: isinstance(c, ttk.Button)
                            and str(c.cget('text')) == '⛶ 全屏')
            _check('找到预览区全屏按钮', bool(fs_btns), f'{len(fs_btns)} 个')
            # 取消勾选/缩放期间会触发格子重排，重排里的异常打印全部截获备查
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                for cb in _walk(self, lambda c: isinstance(c, ttk.Checkbutton)
                                and str(c.cget('text')) in STYLE_LABELS):
                    want = str(cb.cget('text')) == '无水印(仅压缩)'
                    if cb.instate(['selected']) != want:
                        cb.invoke()
                self.update_idletasks()
                self.update()
                before = [w for w in self.winfo_children()
                          if isinstance(w, tk.Toplevel)]
                if fs_btns:
                    fs_btns[0].invoke()
                self.update_idletasks()
                self.update()
                now = [w for w in self.winfo_children()
                       if isinstance(w, tk.Toplevel)]
                for w in now:
                    if w not in before:
                        w.destroy()
                # 缩放窗口：没有任何可预览样式时不再走格子尺寸除法
                self.geometry('1100x760+0+0')
                for _ in range(30):
                    self.update()
                    time.sleep(0.03)
            noise = buf.getvalue()
            _check('只勾无水印不开全屏黑窗', len(now) == len(before),
                   f'全屏后 Toplevel 数 {len(before)}→{len(now)}')
            self.update_idletasks()
            hint = _walk(self, lambda c: isinstance(c, ttk.Label)
                         and ('勾选上方样式' in str(c.cget('text'))
                              or '没有可预览的效果' in str(c.cget('text'))))
            _check('空态提示显示', any(c.winfo_ismapped() for c in hint),
                   f'提示标签 {len(hint)} 个')
            _check('全取消后缩放无[内容自适应失败]',
                   '内容自适应失败' not in noise,
                   (noise.strip() or '无异常输出')[:160])
            self.destroy()

    tkinterdnd2.TkinterDnD.Tk = Rec

    import tkinter.messagebox as _mb
    for _n in ('showinfo', 'showwarning', 'showerror'):
        setattr(_mb, _n, lambda *a, **kw: 'ok')
    for _n in ('askyesno', 'askokcancel', 'askretrycancel'):
        setattr(_mb, _n, lambda *a, **kw: True)

    import photo_watermark as pw
    pw.select_paths_gui()

    print('=' * 50)
    if fails:
        print(f'RESULT: {len(fails)} 项失败')
        for f in fails:
            print(' -', f)
        sys.exit(1)
    print('RESULT: 全部通过')


if __name__ == '__main__':
    main()
