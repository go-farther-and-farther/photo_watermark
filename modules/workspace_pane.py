"""适配矮窗口的工作台侧栏。"""
import tkinter as tk
from tkinter import ttk


class ScrollPane(ttk.Frame):
    def __init__(self, parent, theme):
        super().__init__(parent, style='Workspace.TFrame')
        self.canvas = theme.bind_colors(tk.Canvas(self, width=260, height=1, highlightthickness=0),
                                       background='panel')
        self.rail = ttk.Scrollbar(self, orient='vertical', style='Workspace.TScrollbar',
                                  command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, padding=9, style='Workspace.TFrame')
        self.item = self.canvas.create_window(0, 0, anchor='nw', window=self.body)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.configure(yscrollcommand=self._scrollbar, yscrollincrement=12)
        self.canvas.bind('<Configure>', self._resize)
        self.body.bind('<Configure>', self._resize)
        self.winfo_toplevel().bind('<MouseWheel>', self._wheel, add='+')

    def _resize(self, _event):
        self.canvas.itemconfigure(self.item, width=self.canvas.winfo_width())
        self.canvas.configure(scrollregion=self.canvas.bbox(self.item))

    def _scrollbar(self, first, last):
        self.rail.set(first, last)
        # 保留滚动条宽度，防止窄窗因显示/隐藏而反复换行。
        if not self.rail.winfo_manager():
            self.rail.pack(side='right', fill='y', before=self.canvas)
        self.rail.state(['disabled' if float(first) == 0 and float(last) == 1 else '!disabled'])

    def _wheel(self, event):
        widget = event.widget
        while widget is not None and widget is not self:
            widget = getattr(widget, 'master', None)
        if widget is self and not self.rail.instate(['disabled']):
            self.canvas.yview_scroll(-3 if event.delta > 0 else 3, 'units')
            return 'break'
