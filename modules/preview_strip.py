"""桌面预览的可滚动照片缩略图，按可见范围后台加载。"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageOps, ImageTk

from raw_photo import is_raw


def _thumbnail(path):
    try:
        if is_raw(path):
            import rawpy
            with Path(path).open('rb') as stream, rawpy.imread(stream) as raw:
                thumb = raw.extract_thumb()
            source = Image.open(BytesIO(thumb.data)) if thumb.format == rawpy.ThumbFormat.JPEG else Image.fromarray(thumb.data)
        else:
            source = Image.open(path)
        with source:
            source.draft('RGB', (90, 54))
            image = ImageOps.exif_transpose(source)
            image.thumbnail((90, 54))
            return image.convert('RGB')
    except Exception:
        # 损坏的照片或没有内嵌缩略图的 RAW 仍保留文件名，可点开看主预览。
        return None


class PreviewStrip(ttk.Frame):
    CELL_WIDTH = 108
    CANVAS_HEIGHT = 76

    def __init__(self, parent, on_select):
        super().__init__(parent, name='preview_strip')
        self.on_select = on_select
        self.photos = []
        self.index = 0
        self._generation = 0
        self._images = OrderedDict()
        self._future = None
        self._paint_job = None
        self._poll_job = None
        self._loader = ThreadPoolExecutor(max_workers=1, thread_name_prefix='缩略图')
        self.canvas = tk.Canvas(self, height=self.CANVAS_HEIGHT, width=1, bg='#f5f7fa',
                                highlightthickness=0, takefocus=True, xscrollincrement=self.CELL_WIDTH)
        self.canvas.pack(fill='x')
        self.scrollbar = ttk.Scrollbar(self, orient='horizontal', command=self.canvas.xview)
        self.scrollbar.pack(fill='x')
        self.canvas.configure(xscrollcommand=self._on_scroll)
        self.canvas.bind('<Configure>', lambda _: self._queue_paint())
        self.canvas.bind('<Button-1>', self._on_click)
        self.canvas.bind('<Left>', lambda _: self._step(-1))
        self.canvas.bind('<Right>', lambda _: self._step(1))
        self.canvas.bind('<MouseWheel>', self._on_wheel)
        self.bind('<Destroy>', self._close)

    @property
    def reserved_height(self):
        return self.CANVAS_HEIGHT + self.scrollbar.winfo_reqheight() if len(self.photos) > 1 else 0

    def set_photos(self, photos):
        self.photos = list(photos)
        self.index = 0
        self._generation += 1
        self._images.clear()
        self.canvas.configure(scrollregion=(0, 0, self.CELL_WIDTH * len(self.photos), self.CANVAS_HEIGHT))
        self.canvas.xview_moveto(0)
        self._queue_paint()

    def _on_scroll(self, start, end):
        self.scrollbar.set(start, end)
        self._queue_paint()

    def _on_click(self, event):
        self.canvas.focus_set()
        self.select_index(int(self.canvas.canvasx(event.x)) // self.CELL_WIDTH)

    def _on_wheel(self, event):
        self.canvas.xview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    def _step(self, delta):
        self.select_index(self.index + delta)
        return 'break'

    def select_index(self, index):
        if not 0 <= index < len(self.photos) or index == self.index:
            return
        self.index = index
        start = self.canvas.canvasx(0)
        offset = index * self.CELL_WIDTH
        if not start <= offset < start + self.canvas.winfo_width() - self.CELL_WIDTH:
            self.canvas.xview_moveto(index / len(self.photos))
        self._queue_paint()
        self.on_select(self.photos[index])

    def _queue_paint(self):
        if self._paint_job is None:
            self._paint_job = self.after_idle(self._paint)

    def _paint(self):
        self._paint_job = None
        self.canvas.delete('all')
        if len(self.photos) < 2 or self.canvas.winfo_width() <= 1:
            return
        start = max(0, int(self.canvas.canvasx(0)) // self.CELL_WIDTH)
        end = min(len(self.photos), start + self.canvas.winfo_width() // self.CELL_WIDTH + 2)
        missing = []
        for index in range(start, end):
            path = self.photos[index]
            x = index * self.CELL_WIDTH
            active = index == self.index
            self.canvas.create_rectangle(x + 4, 1, x + 103, 73,
                                         fill='#e3edfa' if active else '#ffffff',
                                         outline='#3d6ea8' if active else '#d5dce8', width=2 if active else 1)
            if path in self._images:
                thumb = self._images[path]
                self._images.move_to_end(path)
            else:
                missing.append(path)
                thumb = None
            if thumb is not None:
                self.canvas.create_image(x + 54, 29, image=thumb)
            else:
                self.canvas.create_text(x + 54, 29, text=Path(path).suffix.upper()[1:], fill='#6a7a94')
            name = Path(path).name
            if len(name) > 15:
                name = name[:6] + '…' + name[-7:]
            self.canvas.create_text(x + 54, 64, text=name, fill='#31465e')
        if self._future is None and missing:
            self._future = self._loader.submit(_thumbnail, missing[0])
            self._poll_job = self.after(25, self._poll, self._generation, missing[0])

    def _poll(self, generation, path):
        if not self._future.done():
            self._poll_job = self.after(25, self._poll, generation, path)
            return
        image = self._future.result()
        self._future = self._poll_job = None
        if generation == self._generation:
            self._images[path] = ImageTk.PhotoImage(image, master=self) if image is not None else None
            while len(self._images) > 64:
                self._images.popitem(last=False)
        self._queue_paint()

    def _close(self, _event):
        for job in (self._paint_job, self._poll_job):
            if job is not None:
                self.after_cancel(job)
        self._loader.shutdown(wait=False, cancel_futures=True)
