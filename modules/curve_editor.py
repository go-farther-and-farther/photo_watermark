"""工作台和高级调色共用的四通道曲线编辑器。"""
import tkinter as tk
from tkinter import ttk

import tone_curves as tc


class CurveEditor(ttk.Frame):
    CHANNELS = ('总曲线', '红', '绿', '蓝')
    INKS = ('#f1f4fa', '#ff7c77', '#57df9d', '#77baff')
    PAD = 9

    def __init__(self, parent, on_change, on_commit=None, *, size=190, style_prefix=''):
        super().__init__(parent, style=style_prefix + 'TFrame', padding=6)
        self.curves = tc.EMPTY
        self.histogram = None
        self.on_change = on_change
        self.on_commit = on_commit
        self.selected = None
        self.changed = False
        self.enabled = True
        self.channel = ttk.Combobox(self, values=self.CHANNELS, state='readonly', width=7,
                                    style=style_prefix + 'TCombobox')
        self.channel.current(0)
        self.channel.grid(row=0, column=0, sticky='ew')
        self.channel.bind('<<ComboboxSelected>>', self._switch)
        self.reset = ttk.Button(self, text='重置通道', width=8, command=self._reset, style=style_prefix + 'TButton')
        self.reset.grid(row=0, column=1, padx=(5, 0))
        self.columnconfigure(0, weight=1)
        self.canvas = cv = tk.Canvas(self, width=size, height=size, background='#171c24',
                                     highlightthickness=0, cursor='crosshair')
        cv.grid(row=1, column=0, columnspan=2, sticky='ew', pady=6)
        self.hint = ttk.Label(self, style=style_prefix + 'TLabel')
        self.hint.grid(row=2, column=0, columnspan=2, sticky='w')
        ttk.Label(self, text='单击加点，拖动调整，右键删点', wraplength=size,
                  style=style_prefix + 'TLabel').grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        cv.bind('<Configure>', self._draw)
        cv.bind('<ButtonPress-1>', self._press)
        cv.bind('<B1-Motion>', self._drag)
        cv.bind('<ButtonRelease-1>', self._release)
        cv.bind('<ButtonPress-3>', self._remove)

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.channel.configure(state='readonly' if enabled else 'disabled')
        self.reset.configure(state='normal' if enabled else 'disabled')

    def load(self, curves):
        self.curves = curves or tc.EMPTY
        self.changed = False
        self._switch()

    def set_histogram(self, histogram):
        if self.histogram != histogram:
            self.histogram = histogram
            self._draw()

    def _switch(self, event=None):
        self.selected = None
        self._draw()

    @property
    def points(self):
        return self.curves[self.channel.current()]

    def _update(self, points):
        if points == self.points:
            return
        channels = list(self.curves)
        channels[self.channel.current()] = tuple(points)
        self.curves = tuple(channels)
        self.changed = True
        self._draw()
        self.on_change(self.curves)

    def _reset(self):
        self.selected = None
        self._update(tc.LINE)
        self._release()

    def _release(self, event=None):
        if self.changed:
            self.changed = False
            if self.on_commit:
                self.on_commit()

    def _size(self):
        return (max(1, self.canvas.winfo_width() - 2 * self.PAD),
                max(1, self.canvas.winfo_height() - 2 * self.PAD))

    def _pixel(self, x, y):
        w, h = self._size()
        return self.PAD + w * x / 255, self.PAD + h * (1 - y / 255)

    def _value(self, event):
        w, h = self._size()
        return (min(255, max(0, round(255 * (event.x - self.PAD) / w))),
                min(255, max(0, round(255 * (1 - (event.y - self.PAD) / h)))))

    def _hit(self, event):
        distances = []
        for point in self.points:
            px, py = self._pixel(*point)
            distances.append((event.x - px) ** 2 + (event.y - py) ** 2)
        return distances.index(min(distances)) if min(distances) <= 10 ** 2 else None

    def _press(self, event):
        if not self.enabled:
            return
        self.selected = self._hit(event)
        if self.selected is not None:
            self._draw()
            return
        x, y = self._value(event)
        points = self.points
        if len(points) >= tc.MAX_POINTS or any(px == x for px, _ in points):
            return
        i = self.selected = sum(px < x for px, _ in points)
        self._update(points[:i] + ((x, y),) + points[i:])

    def _drag(self, event):
        i = self.selected
        if not self.enabled or i is None:
            return
        x, y = self._value(event)
        points = self.points
        if i == 0 or i == len(points) - 1:
            x = points[i][0]
        else:
            x = max(points[i-1][0] + 1, min(x, points[i+1][0] - 1))
        self._update(points[:i] + ((x, y),) + points[i+1:])

    def _remove(self, event):
        i = self._hit(event)
        if self.enabled and i is not None and 0 < i < len(self.points) - 1:
            self.selected = None
            self._update(self.points[:i] + self.points[i+1:])
            self._release()

    def _draw(self, event=None):
        cv = self.canvas
        cv.delete('all')
        channel = self.channel.current()
        ink = self.INKS[channel]
        if self.histogram:
            # 预览照片的 RGB 直方图，每两级合并一栏，平方根缩放保留低频细节。
            values = self.histogram
            if channel:
                values = values[256 * (channel - 1):256 * channel]
            bins = [sum(values[i::256]) + sum(values[i+1::256]) for i in range(0, 256, 2)]
            peak = max(1, max(bins))
            path = [self._pixel(0, 0)]
            for i, value in enumerate(bins):
                path.append(self._pixel(255 * i / 127, 241 * (value / peak) ** .5))
            path.append(self._pixel(255, 0))
            cv.create_polygon(path, fill=('#485364', '#693937', '#245842', '#2b4a6b')[channel])
        for i in range(5):
            t = 255 * i / 4
            cv.create_line(self._pixel(t, 0), self._pixel(t, 255), fill='#38414f')
            cv.create_line(self._pixel(0, t), self._pixel(255, t), fill='#38414f')
        cv.create_line(self._pixel(0, 0), self._pixel(255, 255), fill='#98a4b5', dash=(3, 4))
        for ch, curve in enumerate(self.curves):
            if ch != channel and curve != tc.LINE:
                cv.create_line([self._pixel(*p) for p in curve], fill=self.INKS[ch], width=1)
        cv.create_line([self._pixel(*p) for p in self.points], fill=ink, width=2)
        for i, point in enumerate(self.points):
            x, y = self._pixel(*point)
            cv.create_oval(x-4, y-4, x+4, y+4, fill=ink if i == self.selected else '#171c24',
                           outline=ink, width=2)
        hint = f'{len(self.points)} / {tc.MAX_POINTS} 个控制点'
        if self.selected is not None:
            x, y = self.points[self.selected]
            hint = f'输入 {x}    输出 {y}'
        self.hint.configure(text=hint)
