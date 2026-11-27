"""在回环地址用合成照片验证网页工作台。"""

import http.client
import io
import json
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def workspace(tmp_path):
    folder = tmp_path / '连拍素材'
    folder.mkdir()
    image = Image.new('RGB', (480, 720), '#ded8c0')
    draw = ImageDraw.Draw(image)
    for x in range(0, 480, 16):
        draw.rectangle((x, 100, x + 7, 620), fill='#203349')

    def save(photo, name, timestamp=None):
        exif = photo.getexif()
        if timestamp:
            exif[306] = timestamp
        photo.save(folder / name, exif=exif)

    save(image, '清晰.JPG', '2026:11:27 14:23:00')
    save(image.filter(ImageFilter.GaussianBlur(5)), '模糊.JPG', '2026:11:27 14:23:01')
    save(image.copy(), '独立.JPG')
    (folder / '损坏.JPG').write_bytes(b'invalid')
    (folder / '笔记.txt').write_text('仅供测试', encoding='utf-8')
    return folder


@pytest.fixture
def request_web(workspace):
    from burst_web import make_server

    with make_server(workspace) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def request(route, method='GET', headers=None):
            client = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                client.request(method, route, headers=headers or {})
                reply = client.getresponse()
                return reply.status, dict(reply.getheaders()), reply.read()
            finally:
                client.close()

        yield request
        server.shutdown()
        worker.join()


def completed_scan(request):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status, _, body = request('/api/scan')
        assert status == 200
        scan = json.loads(body)
        if scan['state'] != 'scanning':
            assert scan['state'] == 'ready', scan
            return scan
        time.sleep(0.025)
    pytest.fail('扫描没有完成')


def test_sharpness_is_relative_to_burst_and_unscored_frames_are_preserved(request_web):
    scan = completed_scan(request_web)
    assert scan['folder'] == '连拍素材'
    groups = scan['groups']
    assert [len(group['frames']) for group in groups] == [2, 1, 1]
    frames = {frame['name']: frame for group in groups for frame in group['frames']}
    assert frames['清晰.JPG']['relative'] == 1.0
    assert frames['模糊.JPG']['decision'] == '糊'
    assert frames['独立.JPG']['decision'] == '保留'
    assert frames['损坏.JPG']['relative'] is None


def test_local_page_serves_a_thumbnail_and_a_larger_preview(request_web):
    status, _, page = request_web('/')
    assert status == 200 and '连拍工作台' in page.decode()
    assert request_web('/favicon.ico')[0] == 204
    for asset in ('/burst.css', '/burst.js'):
        assert request_web(asset)[0] == 200
    best = completed_scan(request_web)['groups'][0]['frames'][0]
    for variant, expected_size in [('thumb', (160, 240)), ('preview', (480, 720))]:
        status, headers, body = request_web(f'/api/{variant}/{best["id"]}')
        assert status == 200
        assert headers['Content-Type'] == 'image/jpeg'
        with Image.open(io.BytesIO(body)) as photo:
            assert photo.size == expected_size


def test_web_routes_are_read_only_and_accept_only_local_frame_ids(request_web, workspace):
    completed_scan(request_web)
    before = {photo.name: photo.read_bytes() for photo in workspace.iterdir()}
    assert request_web('/api/preview/../%E7%AC%94%E8%AE%B0.txt')[0] == 404
    assert request_web('/api/preview/9999')[0] == 404
    assert request_web('/api/delete', method='POST')[0] == 405
    assert request_web('/api/scan', headers={'Host': 'example.invalid'})[0] == 403
    assert request_web('/api/scan', headers={'Sec-Fetch-Site': 'cross-site'})[0] == 403
    assert {photo.name: photo.read_bytes() for photo in workspace.iterdir()} == before


def test_corrupt_raw_without_sidecar_reports_unavailable_preview(workspace):
    (workspace / '损坏.JPG').rename(workspace / '损坏.NEF')
    from burst_web import BurstScan

    pytest.importorskip('rawpy')

    scan = BurstScan(workspace.resolve(), 2.0)
    scan.scan()
    frame = next(frame for group in scan.state['groups'] for frame in group['frames']
                 if frame['name'] == '损坏.NEF')
    with pytest.raises(OSError):
        scan.image(frame['id'], 'preview')
