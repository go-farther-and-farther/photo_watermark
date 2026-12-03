"""预览使用归一化中心同步浏览，仅把可见的像素绘制到画布。"""
from dataclasses import dataclass
from math import ceil, floor

from PIL import Image, ImageTk


FULL_IMAGE = (0., 0., 1., 1.)


@dataclass
class Viewport:
    center: tuple = (.5, .5)
    zoom: float = 1.0
    native: bool = False

    def fit(self):
        self.center = (.5, .5)
        self.zoom = 1.0
        self.native = False

    def actual_size(self):
        self.zoom = 1.0
        self.native = True

    @property
    def zoomed(self):
        return self.native or self.zoom > 1

    def fit_scale(self, canvas, image):
        return min(1.0, *(max(1, size - 10) / edge for size, edge in zip(canvas, image)))

    def scale(self, canvas, image, fit=None):
        return self.zoom * (1.0 if self.native else fit or self.fit_scale(canvas, image))

    def box(self, canvas, image, aperture=FULL_IMAGE, fit=None):
        scale = self.scale(canvas, image, fit)
        size = tuple(value * scale for value in image)
        center = self.center
        if self.zoomed:
            center = tuple(start + point * part for start, part, point in zip(aperture, aperture[2:], center))
        return tuple(screen / 2 - offset * dim for screen, offset, dim in zip(canvas, center, size)) + size

    def photo_point(self, canvas, image, point, aperture=FULL_IMAGE, fit=None):
        x, y, w, h = self.box(canvas, image, aperture, fit)
        ax, ay, aw, ah = aperture
        return ((point[0] - x) / w - ax) / aw, ((point[1] - y) / h - ay) / ah

    def _center_on(self, canvas, image, point, image_point, aperture, fit):
        scale = self.scale(canvas, image, fit)
        self.center = tuple(min(1., max(0., photo - (cursor - screen / 2) / (edge * scale * part)))
                            for screen, edge, cursor, photo, part in zip(canvas, image, point, image_point, aperture[2:]))

    def zoom_at(self, canvas, image, point, factor, aperture=FULL_IMAGE, fit=None):
        location = self.photo_point(canvas, image, point, aperture, fit)
        self.zoom = min(16., max(1., self.scale(canvas, image, fit) * factor / (fit or self.fit_scale(canvas, image))))
        self.native = False
        if self.zoom == 1:
            self.fit()
        else:
            self._center_on(canvas, image, point, location, aperture, fit)

    def pan(self, canvas, image, delta, aperture=FULL_IMAGE, fit=None):
        if self.zoomed:
            point = tuple(size / 2 + move for size, move in zip(canvas, delta))
            self._center_on(canvas, image, point, self.center, aperture, fit)


class CanvasPreview:
    def __init__(self, canvas, viewport, *, compare=False):
        self.canvas = canvas
        self.viewport = viewport
        self.item = canvas.create_image(0, 0, anchor='nw')
        self.image = self.photo = None
        self.compare = compare
        self.shared_fit = None

    @property
    def aperture(self):
        return self.image.info.get('preview_aperture', FULL_IMAGE) if self.compare and self.image else FULL_IMAGE

    @property
    def size(self):
        return self.canvas.winfo_width(), self.canvas.winfo_height()

    def tile(self, image):
        """返回可见区域和在画布上的位置，画布外的高倍放大区域不分配位图。"""
        if image is None:
            return None, (0, 0)
        cw, ch = self.size
        x, y, w, h = self.viewport.box((cw, ch), image.size, self.aperture, self.shared_fit)
        left, top = max(0, floor(x)), max(0, floor(y))
        right, bottom = min(cw, ceil(x + w)), min(ch, ceil(y + h))
        if right <= left or bottom <= top:
            return None, (left, top)
        region = (max(0., (left - x) * image.width / w), max(0., (top - y) * image.height / h),
                  min(image.width, (right - x) * image.width / w),
                  min(image.height, (bottom - y) * image.height / h))
        result = image.resize((right - left, bottom - top), Image.Resampling.LANCZOS, box=region)
        return ImageTk.PhotoImage(result, master=self.canvas), (left, top)

    def redraw(self):
        self.photo, xy = self.tile(self.image)
        self.canvas.coords(self.item, *xy)
        self.canvas.itemconfigure(self.item, image=self.photo or '')
