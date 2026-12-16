# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

import cv2

# 超分「人像组闸」用 OpenCV 的 Haar 级联文件；它们不在 .pyd 里，必须显式带上，
# 否则打包后 cv2.data.haarcascades 指向空目录，人脸一项静默失效。
# 只带用到的两个（约 1.7MB），不带整个 cv2/data（9.3MB）。
_CV2_DATA = os.path.join(os.path.dirname(cv2.__file__), 'data')
_CASCADES = [os.path.join(_CV2_DATA, n) for n in
             ('haarcascade_frontalface_default.xml', 'haarcascade_profileface.xml')]

# 只分发 ExifTool 启动器和运行文件。安装器留下的卸载记录可能包含本机路径。
_EXIFTOOL = Path(os.environ.get('EXIFTOOL_PATH') or
                 Path(os.environ['LOCALAPPDATA']) / 'Programs/ExifTool/ExifTool.exe')
_ENGINE = _EXIFTOOL.parent / 'exiftool_files'
if not (_ENGINE / 'perl.exe').is_file():
    raise FileNotFoundError(f'缺少 ExifTool 运行文件，请将 EXIFTOOL_PATH 指向便携版程序：{_ENGINE}')
_EXIF_DATA = [(str(_EXIFTOOL), 'exiftool')] + [
    (str(p), str(Path('exiftool') / p.parent.relative_to(_EXIFTOOL.parent)))
    for p in _ENGINE.rglob('*') if p.is_file() and not p.name.lower().startswith('unins')
]

a = Analysis(
    ['photo_watermark.py'],
    # exif_viewer/compressor/sr_gui 等库模块在 modules/ 下（扁平 import，
    # 源码模式靠 photo_watermark.py 顶部的 sys.path 引导；打包时靠这里的 pathex）
    pathex=['modules'],
    binaries=[],
    # 内嵌品牌Logo、默认配置、演示照片与艺术字体：单独发 exe 也能用（exe 旁有同名文件时优先用外面的，可自定义）
    # 完整版：内置整个 ExifTool 便携目录（ExifTool.exe 启动器 + exiftool_files 引擎），EXIF 查看全格式可靠解析
    # Playfair Display Italic：SIL OFL 许可，可再分发（艺术字体样式默认用）
    datas=[('logos', 'logos'), ('水印设置.ini', '.'), ('input/demo_photo.jpg', 'input'),
           ('web', 'web'),
            ('assets/wordmarks', 'assets/wordmarks'),
           ('assets/fonts', 'assets/fonts')]
           + _EXIF_DATA
           + [(p, 'cv2/data') for p in _CASCADES],
    # JPEG 与 JXL 的编解码组件按需加载，PyInstaller 无法从顶层包自动发现。
    # 两种母版都要能读写；JXL 原生模块隐式导入的 Cython 共享组件也必须带上。
    # 缺任一项都会让 JXL 成品的验收与断点恢复误报缺编解码器。
    hiddenimports=['imagecodecs', 'imagecodecs._jpeg8', 'imagecodecs._jpegxl',
                   'imagecodecs._shared_cython'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # numpy/cv2 不再排除：超分窗口（sr_gui/sr_process，懒加载）依赖它们
    excludes=['pandas', 'scipy', 'torch', 'torchvision', 'tensorflow', 'keras', 'matplotlib', 'pygame', 'nltk', 'cryptography', 'sklearn', 'IPython', 'sympy'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='photo_watermark',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
