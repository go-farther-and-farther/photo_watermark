"""在本机浏览器中按组查看连拍、比较锐度和标记超分候选。"""

import argparse
import io
import json
import re
import sys
import threading
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'modules'))

import blur_cull as bc


ASSETS = {
    '/': ('burst.html', 'text/html; charset=utf-8'),
    '/burst.css': ('burst.css', 'text/css; charset=utf-8'),
    '/burst.js': ('burst.js', 'text/javascript; charset=utf-8'),
}
IMAGE_ROUTE = re.compile(r'/api/(thumb|preview)/([0-9]{1,9})')
IMAGE_SIZES = {'thumb': 240, 'preview': 2048}


class BurstScan:
    def __init__(self, folder, gap, cancel_cb=None):
        self.folder = folder
        self.gap = gap
        self.cancel_cb = cancel_cb
        self.state = {'state': 'scanning', 'folder': folder.name, 'done': 0, 'total': 0}
        self.paths = ()
        self.image = lru_cache(maxsize=48)(self._image)
        self.image_slots = threading.BoundedSemaphore(2)

    def _local_file(self, path):
        return path.is_file() and path.resolve().parent == self.folder

    def scan(self):
        try:
            extensions = bc.RAW_EXTS + bc.SIDECAR_EXTS + ('.png',)
            files = [p for p in self.folder.iterdir()
                     if p.suffix.lower() in extensions and self._local_file(p)]
            # 超分入口同样优先用 RAW，避免把同一快门的两种格式当成两帧。
            raw_stems = {p.stem.lower() for p in files if p.suffix.lower() in bc.RAW_EXTS}
            files = sorted(p for p in files if p.suffix.lower() not in bc.SIDECAR_EXTS
                           or p.stem.lower() not in raw_stems)
            frames = [bc.Frame(path) for path in files]
            self.state = {**self.state, 'total': len(frames)}
            bc.score_frames(frames, verbose=False, on_progress=self._progress, workers=2,
                            cancel_cb=self.cancel_cb)
            if self.cancel_cb is not None and self.cancel_cb():
                return
            groups = bc.group_by_time(frames, gap=self.gap)
            bc.assign_relative(groups)
            bc.decide(groups)
            self.paths = tuple(frame.path for group in groups for frame in group)
            indices = {path: i for i, path in enumerate(self.paths)}
            results = [self._group(group, indices) for group in groups]
            self.state = {**self.state, 'state': 'ready', 'groups': results}
        except (OSError, ValueError, ImportError, RuntimeError) as exc:
            self.state = {**self.state, 'state': 'error', 'error': str(exc)}

    def _progress(self, done, total, _frame):
        self.state = {**self.state, 'done': done, 'total': total}

    @staticmethod
    def _group(group, indices):
        return {
            'id': group[0].group,
            'time': group[0].time_text,
            'notes': bc.exposure_conflicts(group),
            'frames': [{
                'id': indices[frame.path], 'name': frame.name, 'path': str(frame.path),
                'relative': frame.rel if frame.scored and len(group) > 1 else None,
                'decision': bc.DEC_LABEL[frame.decision] if frame.scored else '未评分',
                'shutter': frame.shutter, 'iso': frame.iso, 'fnum': frame.fnum,
            } for frame in group],
        }

    def _image(self, frame_id, variant):
        path = self.paths[frame_id]
        if not self._local_file(path):
            raise FileNotFoundError(path)
        limit = IMAGE_SIZES[variant]
        with self.image_slots:
            photo = self._preview(path, limit)
            with photo, io.BytesIO() as output:
                photo.thumbnail((limit, limit), Image.Resampling.LANCZOS)
                photo.convert('RGB').save(output, 'JPEG', quality=88 if variant == 'preview' else 78)
                return output.getvalue()

    @staticmethod
    def _raster(source, limit):
        with Image.open(source) as image:
            image.draft('RGB', (limit, limit))
            return ImageOps.exif_transpose(image)

    def _preview(self, path, limit):
        if path.suffix.lower() not in bc.RAW_EXTS:
            return self._raster(path, limit)

        sidecar = bc.sidecar_for(path)
        if sidecar is not None and self._local_file(sidecar):
            try:
                return self._raster(sidecar, limit)
            except (OSError, ValueError, Image.DecompressionBombError):
                pass

        try:
            import rawpy
        except ImportError as exc:
            raise OSError('缺少 RAW 解码支持') from exc

        try:
            with rawpy.imread(str(path)) as raw:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        return self._raster(io.BytesIO(thumb.data), limit)
                    if thumb.format == rawpy.ThumbFormat.BITMAP:
                        return Image.fromarray(thumb.data)
                except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError, OSError):
                    pass
                return Image.fromarray(raw.postprocess(half_size=True, use_camera_wb=True, output_bps=8))
        except rawpy.LibRawError as exc:
            raise OSError(f'无法解码 {path.name}') from exc


class BurstHTTPServer(ThreadingHTTPServer):
    def __init__(self, handler, cancelled):
        self.cancelled = cancelled
        super().__init__(('127.0.0.1', 0), handler)

    def server_close(self):
        self.cancelled.set()
        super().server_close()


def make_server(folder, gap=2.0):
    """绑定本机回环地址，启动一次目录扫描并提供只读预览。"""
    folder = Path(folder).resolve(strict=True)
    if not folder.is_dir():
        raise NotADirectoryError(folder)
    assets = {route: (content_type, (ROOT / 'web' / name).read_bytes())
              for route, (name, content_type) in ASSETS.items()}
    cancelled = threading.Event()
    scan = BurstScan(folder, gap, cancel_cb=cancelled.is_set)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content_type, content):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def _error(self, status, message):
            self._send(status, 'text/plain; charset=utf-8', message.encode())

        def do_GET(self):
            host, port = self.server.server_address
            if (self.headers.get('Host') != f'{host}:{port}' or
                    self.headers.get('Sec-Fetch-Site') not in (None, 'none', 'same-origin')):
                return self._error(403, '只接受此工作台的本机请求')
            if self.path in assets:
                return self._send(200, *assets[self.path])
            if self.path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
                return
            if self.path == '/api/scan':
                return self._send(200, 'application/json; charset=utf-8',
                                  json.dumps(scan.state, ensure_ascii=False).encode())
            match = IMAGE_ROUTE.fullmatch(self.path)
            if match and int(match[2]) < len(scan.paths):
                try:
                    content = scan.image(int(match[2]), match[1])
                except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
                    return self._error(422, '无法生成此照片的预览')
                return self._send(200, 'image/jpeg', content)
            self._error(404, '找不到此页面或照片')

        def do_POST(self):
            self._error(405, '工作台只提供读取操作')

        def log_message(self, *_args):
            pass

    server = BurstHTTPServer(Handler, cancelled)
    threading.Thread(target=scan.scan, daemon=True).start()
    return server


class BurstWebSession:
    """让桌面窗口持有一个工作台，换目录或关闭时停止旧服务。"""

    def __init__(self):
        self.folder = None
        self._server = None

    def open(self, folder):
        folder = Path(folder).resolve(strict=True)
        if folder != self.folder:
            server = make_server(folder)
            self.close()
            self._server = server
            self.folder = folder
            threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        host, port = self._server.server_address
        return f'http://{host}:{port}/'

    def close(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self.folder = None


def choose_folder():
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        return filedialog.askdirectory(parent=root, title='选择连拍照片目录', mustexist=True)
    finally:
        root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', nargs='?', help='照片目录，省略时打开系统目录选择窗口')
    parser.add_argument('--gap', type=float, default=2.0, help='同组相邻照片最大间隔（秒，默认 2）')
    parser.add_argument('--no-browser', action='store_true', help='仅打印访问地址')
    args = parser.parse_args()
    if not 0 < args.gap < float('inf'):
        parser.error('分组间隔须为有限正数')
    folder = args.folder or choose_folder()
    if not folder:
        return
    try:
        server = make_server(folder, args.gap)
    except OSError as exc:
        parser.error(f'无法打开工作台：{exc}')
    with server:
        host, port = server.server_address
        url = f'http://{host}:{port}/'
        print(f'连拍工作台 {url}（按 Ctrl+C 退出）', flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
