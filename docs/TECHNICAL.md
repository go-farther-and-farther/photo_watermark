# Photo Watermark 技术文档

## 目录

- [架构概述](#架构概述)
- [模块说明](#模块说明)
- [核心函数](#核心函数)
- [配置系统](#配置系统)
- [数据流](#数据流)
- [打包说明](#打包说明)
- [项目网页](#项目网页)
- [性能](#性能)
- [扩展指南](#扩展指南)

---

## 架构概述

### 仓库级结构（2026-11-23 重构后）

入口和运行时锚定文件在根目录，库模块在 `modules/`（扁平 import，不做 Python 包）：

```
photo_watermark.py   主入口（水印管线 + 选择/设置/预览 GUI；VERSION 在文件顶部）
sr_gui.py            超分窗口（可单独运行；锚定 exe/脚本旁的 sr_gui.ini）
config.py            代码兜底配置（exe 用户可改）
清糊片.bat            拖拽入口，内部调 modules\blur_cull.py
photo_watermark.spec + build_release.ps1   打包链路（CI 同用）
水印设置.ini / 用户设置.ini                  默认配置 / 个人配置

modules/             17 个库模块，互相扁平 import（见下表）
```

`photo_watermark.py` 与 `sr_gui.py` 顶部各有一段 sys.path 引导：把自身目录下的
`modules/` 插进 `sys.path`（打包后由 spec 的 `pathex=['modules']` 承担同样职责）。
因此 modules/ 内部互相 `import align`、`from exif_reader import ...` 全部保持
扁平写法，移动模块不需要改模块内容。

主程序通过**懒加载**打开子窗口（点按钮才 import，缺可选依赖只影响对应按钮）：
`from sr_gui import open_sr_window`（超分）、`from blur_gui import open_blur_window`
（清糊）、`from exif_viewer import open_exif_window`（EXIF，顶层 try-import 降级）。

### 水印核心数据流

```
┌─────────────────────────────────────────────────────────┐
│                      main() 入口                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ argparse    │  │ tkinter     │  │ 参数解析     │     │
│  │ 命令行解析   │  │ 文件选择    │  │ 颜色/路径    │     │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘     │
│         └────────────────┼────────────────┘             │
│                          ▼                               │
│              process_single_image()                      │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ read_exif() │  │ auto_rotate │  │ get_logo()  │     │
│  │ EXIF读取    │  │ 图片旋转    │  │ Logo匹配    │     │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘     │
│         └────────────────┼────────────────┘             │
│                          ▼                               │
│           ┌──────────────────────────┐                   │
│           │    水印样式分发           │                   │
│           └─────────┬────────────────┘                   │
│     ┌───────────┬───┴────┬───────────┐                   │
│     ▼           ▼        ▼           ▼                   │
│ ┌──────────┐ ┌────────┐ ┌────────┐ ┌────────┐          │
│ │  strip   │ │transpa-│ │ border │ │  blur  │          │
│ │ 白底边框  │ │rent半透明│ │纯色边框│ │模糊边框 │          │
│ └──────────┘ └────────┘ └────────┘ └────────┘          │
│                          ▼                               │
│                   Image.save() 输出                       │
└─────────────────────────────────────────────────────────┘
```

---

```
┌─────────────────────────────────────────────────────────┐
│                      main() 入口                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ argparse    │  │ tkinter     │  │ 参数解析     │     │
│  │ 命令行解析   │  │ 文件选择    │  │ 颜色/路径    │     │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘     │
│         └────────────────┼────────────────┘             │
│                          ▼                               │
│              process_single_image()                      │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ read_exif() │  │ auto_rotate │  │ get_logo()  │     │
│  │ EXIF读取    │  │ 图片旋转    │  │ Logo匹配    │     │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘     │
│         └────────────────┼────────────────┘             │
│                          ▼                               │
│           ┌──────────────────────────┐                   │
│           │    水印样式分发           │                   │
│           └─────────┬────────────────┘                   │
│     ┌───────────┬───┴────┬───────────┐                   │
│     ▼           ▼        ▼           ▼                   │
│ ┌──────────┐ ┌────────┐ ┌────────┐ ┌────────┐          │
│ │  strip   │ │transpa-│ │ border │ │  blur  │          │
│ │ 白底边框  │ │rent半透明│ │纯色边框│ │模糊边框 │          │
│ └──────────┘ └────────┘ └────────┘ └────────┘          │
│                          ▼                               │
│                   Image.save() 输出                       │
└─────────────────────────────────────────────────────────┘
```

---

## 模块说明

### 文件结构

**根目录入口**

| 文件 | 用途 | 行数 |
|------|------|------|
| `photo_watermark.py` | 主程序：水印管线 + 选择/设置/预览 GUI + 子窗口入口 | ~5760 |
| `sr_gui.py` | 超分窗口（判定表格、档位、断点恢复入口） | ~880 |
| `config.py` | 代码兜底配置 | ~210 |

**modules/ 库模块**（按功能分组）

| 模块 | 用途 | 行数 |
|------|------|------|
| `modules/sr_process.py` | 超分全链路：对齐/融合/DNG 母版/JPG 渲染 | ~3060 |
| `modules/sr_acceptance.py` | 成品验收（含月亮指标，懒加载 devtests/moon_metrics） | ~700 |
| `modules/blur_cull.py` | 清糊片 CLI 核心：分组 + 并行解码打分 + 判定 | ~700 |
| `modules/blur_gui.py` | 清糊片窗口（联系表、勾选删除） | ~520 |
| `modules/sr_suggest.py` | 连拍分组判定（快筛 + 深判） | ~490 |
| `modules/sr_moon.py` | 月亮/小主体 ROI 堆栈 | ~460 |
| `modules/signature_fonts.py` | 签名字体登记、缺字回退与多字体混排绘制 | ~350 |
| `modules/exif_reader.py` | ExifTool/exifread 双引擎解析（含 exiftool 查找链） | ~380 |
| `modules/exif_viewer.py` | EXIF 查看窗口（快门数） | ~360 |
| `modules/color_grade.py` | 线性光调色模板 + 八色带分颜色 + 白/黑色阶与亮度 | ~540 |
| `modules/output_exif.py` | 成品 EXIF：拍摄参数白名单过滤、RAW 成品重建 EXIF | ~240 |
| `modules/quad_compare.py` | 四格对比图（纯函数 + CLI） | ~310 |
| `modules/align.py` | 帧间配准（相位相关 → ECC） | ~260 |
| `modules/sr_archive.py` | SR 成品登记表（断点恢复） | ~220 |
| `modules/compressor.py` | 压缩/缩放/目标体积后端 | ~190 |
| `modules/sr_portrait.py` | 人像组闸（Haar 逐帧检测） | ~190 |
| `modules/parameter_card.py` | 取色 / 徕卡参数卡版式渲染 | ~150 |
| `modules/raw_photo.py` | 单张 RAW 显影（16 位 sRGB；高光恢复、显影阶段曝光） | ~130 |
| `modules/ui_common.py` | GUI 公共（主题、窗口居中） | ~80 |
| `modules/quick_grade_panel.py` | 主窗口快捷调色滑杆控件 | ~90 |
| `modules/preview_viewport.py` | 同步缩放和平移、可见区域采样 | |
| `modules/workspace_pane.py` | 工作台滚动侧栏 | |
| `modules/workspace_appearance.py` | 配色预设、即时预览与配置读写 | |
| `modules/card_options.py` | 参数卡字段 / 配色选项与具名模板读写 | ~50 |
| `modules/super_res.py` | JPG 锐化/降噪（enhance_sharpness / denoise） | ~50 |
| `modules/sr_profiles.py` | 性能/均衡/质量三档参数 | ~20 |

**测试与工具**

| 位置 | 用途 |
|------|------|
| `tests/` | 单元测试和真实 Tk 窗口回归（`py -3 -m pytest -q`） |
| `devtests/` | 一次性诊断/冒烟脚本（含 moon_metrics 锐度度量，被 sr_acceptance 懒加载） |
| `docs/super_res/` | 超分算法文档与使用提示 |
| `pkg/` | 打包元数据（setup.py / pyproject.toml，较陈旧） |

### 依赖关系

```
photo_watermark.py（根入口）
├── config.py                      代码兜底（try-import，可缺失）
├── modules/exif_viewer.py         顶层 try-import，缺了只禁用 EXIF 按钮
├── modules/compressor.py          硬依赖（none 样式后端）
├── modules/color_grade.py         硬依赖（调色模板）
├── modules/raw_photo.py           硬依赖（RAW 显影；rawpy 在函数内懒加载）
├── modules/parameter_card.py / card_options.py   硬依赖（两种参数卡样式）
├── modules/signature_fonts.py     硬依赖（签名字体）
├── modules/output_exif.py         硬依赖（成品 EXIF）
├── modules/ui_common.py           硬依赖（GUI 公共）
└── 懒加载：modules/sr_gui.py → modules/{sr_suggest,sr_archive,sr_profiles,sr_process,...}
           modules/blur_gui.py → modules/blur_cull → modules/exif_reader

modules/sr_process.py
├── align.py / super_res.py / sr_moon.py
└── 可选重依赖：rawpy / opencv-python / tifffile / piexif / exifread / imagecodecs
    （只影响超分功能；水印与清糊片 JPG 路径不需要）
```

**运行时外部依赖**：ExifTool（exif_reader 查找链：`EXIFTOOL_PATH` 环境变量 →
PyInstaller `_MEIPASS` → 脚本/exe 同目录（含 `exiftool/` 子目录，源码模式还兜底
仓库根）→ PATH → 常见安装位置）。人像组闸的 Haar 级联来自 cv2 自带 data 目录
（打包时由 spec 显式带上两个 xml）。

---

## 核心函数

### 1. `read_exif(image_path: str) -> Dict`

读取照片的EXIF元数据。

**返回值：**
```python
{
    'camera': 'NIKON Z 7',           # 相机型号
    'lens': 'NIKKOR Z 24-120mm f/4', # 镜头型号
    'aperture': 'F5.6',              # 光圈
    'shutter': '1/125s',             # 快门速度
    'iso': 'ISO1100',                # ISO
    'focal_length': '120mm',         # 焦距
    'datetime': '2026:07:26',        # 拍摄时间
    'orientation': 1,                # EXIF方向（1-8）
    'brand': 'NIKON'                 # 品牌（用于Logo匹配）
}
```

**关键逻辑：**
- 品牌名称清理：去掉 `CORPORATION`、`CORP.` 等冗余词
- 光圈格式化：整数不显示小数点（`F8` 而非 `F8.0`）
- 时间处理：使用文件创建时间，格式化为 `YYYY:MM:DD`

### 2. `get_logo_by_brand(brand: str, logo_dir: str = '') -> str`

根据品牌自动匹配Logo文件。

**品牌映射表：**（节选，完整表见 `photo_watermark.py → get_logo_by_brand()`，
含小米/华为/荣耀/苹果/大疆/三星/谷歌/vivo/OPPO 等手机与无人机品牌）
```python
brand_logo_map = {
    'NIKON': 'nikon_logo.png',
    'CANON': 'canon_logo.png',
    'SONY': 'sony_logo.png',
    'FUJI': 'fuji_logo.png',
    'HASSELBLAD': 'hasselblad_logo.png',
    'OLYMPUS': 'olympus_logo.png',
    'OM DIGITAL': 'olympus_logo.png',  # OM System（前身奥林巴斯）
    'OM SYSTEM': 'olympus_logo.png',
    'PENTAX': 'pentax_logo.png',
    'RICOH': 'ricoh_logo.png',         # 理光独立Logo
    'LEICA': 'leica_logo.png',
    'PANASONIC': 'panasonic_logo.png',
}
```

**匹配逻辑：**
1. 清理品牌名称（大写、去空格）
2. 遍历映射表，检查品牌名是否包含关键字
3. 返回第一个**存在**的 Logo 文件路径（文件缺失继续找下一个关键字）
4. 未匹配到品牌或 Logo 缺失时返回空（**不使用 Logo**，不影响水印文字）

### 3. `auto_rotate_image(image: Image, orientation: int) -> Image`

根据EXIF Orientation值旋转图片。

| Orientation | 操作 |
|-------------|------|
| 1 | 正常（不旋转） |
| 2 | 水平翻转 |
| 3 | 旋转180° |
| 4 | 垂直翻转 |
| 5 | 顺时针90° + 水平翻转 |
| 6 | 顺时针270°（逆时针90°） |
| 7 | 逆时针90° + 水平翻转 |
| 8 | 顺时针90° |

### 4. `apply_white_border(image, exif_data, custom_text, logo_path)`

白底黑字边框样式（strip 样式，尼康/佳能风格）。

**布局：**
```
┌────────────────────────────────────────────┐
│                原始照片区域                  │
├────────────────────────────────────────────┤
│ NIKON Z 7           [Logo] 120mm F5.6 1/125 ISO1100 │
│ NIKKOR Z 24-120mm f/4 S              2026-07-25     │
└────────────────────────────────────────────┘
```

**参数来源：**
- 边框高度：`BORDER_HEIGHT_RATIO`
- 左侧边距：`LEFT_MARGIN_RATIO`
- 右侧边距：`RIGHT_MARGIN_RATIO`
- Logo和参数间距：`LOGO_PARAMS_SPACING_RATIO`
- 文字颜色：`COLOR_CAMERA`、`COLOR_LENS`、`COLOR_PARAMS`、`COLOR_DATE`
- 边框背景：`COLOR_BORDER`

### 5. `apply_transparent_watermark(image, text, position, opacity, font_ratio, text_color, margin_ratio)`

半透明水印样式。

**特点：**
- 创建 RGBA 透明图层
- 绘制阴影效果（偏移1-2像素）
- 合并图层后转回 RGB

**位置计算：**
```python
positions = {
    'top-left': (margin, margin),
    'top-right': (width - text_width - margin, margin),
    'bottom-left': (margin, height - text_height - margin),
    'bottom-right': (width - text_width - margin, height - text_height - margin),
}
```

### 6. `apply_color_border(image, exif_data, custom_text, border_color, text_color, border_side_ratio, border_bottom_ratio)`

纯色边框样式。

**布局：**
```
┌──────────────────────────────────────────┐
│  ┌──────────────────────────────────┐    │
│  │                                  │    │
│  │         原始照片区域              │    │
│  │                                  │    │
│  └──────────────────────────────────┘    │
│          拍摄参数 | 自定义文字            │
└──────────────────────────────────────────┘
```

**参数：**
- 左右边框：`BORDER_SIDE_RATIO`（默认4%）
- 底部边框：`BORDER_BOTTOM_RATIO`（默认8%，比两侧宽）
- 文字居中显示

---

## 配置系统

### 三层配置（默认 ini → 个人 ini → 代码兜底）

| 文件 | 作用 | 更新程序时 |
|------|------|-----------|
| `水印设置.ini` | 默认配置模板（带中文注释），随程序发布 | 随新版一起更新 |
| `用户设置.ini` | 个人设置，设置窗口保存到这里（git 忽略） | 保留，不被覆盖 |
| `config.py` | 代码兜底默认值（命令行/开发用） | 随新版一起更新 |

加载顺序：**默认 ini → 个人 ini（覆盖）→ config.py 兜底**。设置窗口改的是个人 ini，
更新程序只换 exe 和 `水印设置.ini`，个人设置不丢；新版新增的配置项自动用新默认值。

超分窗口另有独立的 `sr_gui.ini`（线程数/归档开关等，git 忽略），锚定在 exe 或
`sr_gui.py` 所在目录。

### 命令行参数覆盖

```
命令行参数 > 三层 ini/config.py
```

**None 值处理：**
```python
# 命令行不指定时，argparse 默认为 None
parser.add_argument('--border-color', default=None)

# 传入函数时，None 表示使用配置默认值
def apply_color_border(border_color=None):
    if border_color is None:
        border_color = BORDER_FRAME_COLOR  # 来自三层配置
```

### 参数传递机制

```
main() 
  ├── args = parser.parse_args()    # 解析命令行
  ├── kwargs = {                    # 组装参数字典
  │     'position': args.position,
  │     'border_color': border_color,
  │     'text_color': text_color,
  │     ...
  │   }
  └── process_single_image(**kwargs)
        └── apply_xxx(..., **kwargs)
              └── 使用 config 默认值或 kwargs 覆盖
```

**None 值处理：**
```python
# 命令行不指定时，argparse 默认为 None
parser.add_argument('--border-color', default=None)

# 传入函数时，None 表示使用 config 默认值
def apply_color_border(border_color=None):
    if border_color is None:
        border_color = BORDER_FRAME_COLOR  # 来自 config.py
```

### 配置项分类

| 分类 | 配置项 | 说明 |
|------|--------|------|
| **通用** | `DEFAULT_STYLE` | 默认水印样式 |
| | `DEFAULT_INPUT` | 默认输入路径（空=弹窗） |
| | `DEFAULT_OUTPUT` | 默认输出路径（空=自动） |
| | `SHOW_CONSOLE_WINDOW` | 是否显示控制台窗口（exe模式，False=隐藏） |
| | `JPEG_QUALITY` | JPEG 质量 |
| | `FONT_SIZE_RATIO` | 字体大小比例 |
| **strip** | `BORDER_HEIGHT_RATIO` | 边框高度 |
| | `LEFT_MARGIN_RATIO` | 左侧边距 |
| | `RIGHT_MARGIN_RATIO` | 右侧边距 |
| | `LOGO_HEIGHT_RATIO` | Logo 高度 |
| | `COLOR_*` | 各种颜色 |
| **transparent** | `TRANSPARENT_POSITION` | 水印位置 |
| | `TRANSPARENT_OPACITY` | 透明度 |
| | `TRANSPARENT_FONT_RATIO` | 字体大小 |
| | `TRANSPARENT_TEXT_COLOR` | 文字颜色 |
| **border** | `BORDER_FRAME_COLOR` | 边框颜色 |
| | `BORDER_TEXT_COLOR` | 文字颜色 |
| | `BORDER_SIDE_RATIO` | 左右边框宽度 |
| | `BORDER_BOTTOM_RATIO` | 底部边框宽度 |

---

## 数据流

### 单张图片处理流程

```
输入图片路径
    │
    ▼
Image.open() ──────────────────────────┐
    │                                  │
    ▼                                  │
read_exif() ──► exif_data              │
    │           ├── camera             │
    │           ├── lens               │
    │           ├── brand ─────────────┼──► get_logo_by_brand()
    │           ├── aperture           │         │
    │           ├── shutter            │         ▼
    │           ├── iso                │    logo_path
    │           ├── focal_length       │
    │           └── orientation ───────┼──► auto_rotate_image()
    │                                  │         │
    ▼                                  │         ▼
┌──────────────────────────────────────┼─────────┘
│         样式分发                      │
├──────────┬───────────┬──────────┬────────┤
│ strip    │transparent│ border   │ blur   │
│          │           │               │
│ 左侧:    │ 位置计算   │ 四周边框      │
│ 相机+镜头 │ 阴影绘制   │ 底部文字      │
│ 右侧:    │ 文字绘制   │               │
│ Logo+参数 │ 图层合并   │               │
│ 底部:日期 │           │               │
├──────────┴───────────┴───────────────┤
│                  │                    │
│                  ▼                    │
│           result.save()              │
│                  │                    │
│                  ▼                    │
│            输出文件路径                │
└──────────────────────────────────────┘
```

### 批量处理流程

```
输入文件夹
    │
    ▼
glob("*.{jpg,jpeg,png,tiff,bmp}")
    │
    ▼
去重 + 排序
    │
    ▼
for img_file in image_files:
    │
    ├── 生成输出文件名: {stem}_watermark{suffix}
    │
    └── process_single_image()
            │
            ▼
        统计 success_count / total
            │
            ▼
        返回 (成功数, 总数, 用时秒数)
```

### Windows 工作台

- `select_paths_gui()` 组织左栏选片、中央预览和右栏样式、文字、调色。单图与对比共用预览中心和缩放状态，对比时根据照片在成片里的区域对齐。请求 100% 时载入原尺寸，画布只生成可见区域的位图。
- `apply_composition()` 先生成边框，再逐层画相机型号、拍摄参数和签名。预览与导出通过同一个 `apply_single_style()` 调用。
- GUI 按标准化照片路径记录单张位置、调色和复制的水印。开始处理前冻结设置，`gui_export_plan()` 在导出预览和实际处理间复用选片、样式和目的地规则。
- 工作台配色记录在 `用户设置.ini` 的 `[界面外观]` 段。共用主窗口的子窗口只配置各自的控件样式，避免覆盖工作台主题。

---

## 打包说明

### 标准流程（build_release.ps1 + photo_watermark.spec）

```bash
# 1. 升版本号：photo_watermark.py 顶部 VERSION
# 2. 打包（自动读 VERSION，产物 dist\photo_watermark_<版本>.exe）
powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1 \
    -Python "C:\Python路径\python.exe"
# 3. 发布
git push origin main
git tag -a vX.Y.Z -m "..." && git push origin vX.Y.Z
```

脚本内部调用 `pyinstaller photo_watermark.spec -y --noconfirm`，把
`dist\photo_watermark.exe` 复制为带版本号的文件名；`-RootSync` 可额外在根目录
放一份固定名副本。

### spec 关键配置（photo_watermark.spec）

- **`pathex=['modules']`**：库模块都在 modules/ 下且为扁平 import，PyInstaller
  靠这个路径做静态分析（懒加载的 sr_gui/sr_process 也靠它定位）。
- **datas**：`logos/`、`水印设置.ini`、`input/demo_photo.jpg`、
  `assets/wordmarks/`、`assets/fonts/`、本机 ExifTool 便携目录、人像闸的两个
  Haar 级联 xml。
- **hiddenimports**：`imagecodecs` 及其 JPEG/JXL 子模块（JXL 母版读写必需，
  按需加载无法被自动发现）。
- **excludes**：pandas/scipy/torch 等重库；numpy/cv2 不能排除（超分懒加载链需要）。

### exe 用户的目录约定

exe 内已内嵌字体、字标、Logo 与默认配置；exe 旁放同名文件可覆盖自定义：
- `config.py`、`水印设置.ini`（可选，`用户设置.ini` 首次保存设置时自动生成）
- `logos/`、`assets/fonts/`、`assets/wordmarks/`（可选）

### GitHub Actions

`.github/workflows/build-release.yml` 在打 tag 后自动打包并出 Release 资产
（依赖 requirements.txt，打包 zip 里附 config.py、水印设置.ini、logos）。

---

## 项目网页

网页入口是 `docs/index.html`，样式、脚本、图片和字体都通过相对路径加载。可直接打开 HTML，也可以在仓库根目录运行 `py -3 -m http.server 8000 --bind 127.0.0.1 --directory docs`，访问 `http://127.0.0.1:8000/`。

首次发布时，在仓库的 Settings → Pages 中选择 **Deploy from a branch**，指定 `main` 和 `/docs` 后保存。保留 `docs/.nojekyll`，GitHub Pages 会按原样提供整个目录。后续推送该目录的修改即可更新网页。

发布新安装包后，同步更新 `README.md` 和 `docs/index.html` 的下载地址、版本号与使用说明。网页只链接已发布的安装包。首屏样片取自 `input/` 下的三张项目演示图，更新时同步 `docs/images/` 的同名文件与页面参数。

## 扩展指南

### 添加新品牌 Logo

1. **添加 Logo 文件**
   ```bash
   # 放入 logos/ 文件夹，命名规范：{brand}_logo.{png|jpeg}
   cp new_brand_logo.png logos/newbrand_logo.png
   ```

2. **更新品牌映射**
   ```python
   # photo_watermark.py → get_logo_by_brand()
   brand_logo_map = {
       ...
       'NEWBRAND': 'newbrand_logo.png',
   }
   ```

3. **更新 README**（品牌表格）

### 添加新水印样式

1. **在 config.py 添加配置项**
   ```python
   # ==================== new_style 样式 ====================
   NEW_STYLE_PARAM1 = value1
   NEW_STYLE_PARAM2 = value2
   ```

2. **在 photo_watermark.py 添加函数**
   ```python
   def apply_new_style(image, exif_data, custom_text='', **kwargs):
       # 实现新样式
       return result_image
   ```

3. **在 process_single_image() 添加分支**
   ```python
   elif style == 'new_style':
       result = apply_new_style(image, exif_data, custom_text, **kwargs)
   ```

4. **在 argparse 添加选项**
   ```python
   parser.add_argument('-s', '--style', choices=['strip', 'transparent', 'border', 'blur', 'new_style'])
   ```

5. **更新 config.py 的 DEFAULT_STYLE 注释**

### 修改字体

```python
# photo_watermark.py → get_font()
font_paths = [
    'C:/Windows/Fonts/msyh.ttc',      # 微软雅黑
    'C:/Windows/Fonts/simhei.ttf',     # 黑体
    'C:/Windows/Fonts/simsun.ttc',     # 宋体
    'C:/Windows/Fonts/arial.ttf',      # Arial
]
```

优先级：从上到下，第一个成功加载的字体被使用。

### 修改日期格式

```python
# photo_watermark.py → read_exif()
# 当前逻辑：优先 EXIF 拍摄时间，回退到文件创建时间
for tag in ['EXIF DateTimeOriginal', 'EXIF DateTimeDigitized', 'Image DateTime']:
    if tag in tags:
        exif_data['datetime'] = str(tags[tag]).strip()
        break
if not exif_data['datetime']:
    ctime = os.path.getctime(image_path)
    exif_data['datetime'] = datetime.fromtimestamp(ctime).strftime('%Y:%m:%d %H:%M:%S')
```

---

## 已知限制

1. **字体依赖系统** — 需要 Windows 系统字体，Linux/Mac 需修改字体路径
2. **Logo 格式** — 支持 PNG 和 JPEG，PNG 需带 Alpha 通道才能透明
3. **EXIF 读取** — 部分照片可能缺少 EXIF 信息，相关字段留空
4. **内存占用** — 大尺寸照片处理时内存占用较高
5. **日期来源** — 优先使用 EXIF 拍摄时间，缺失时回退到文件创建时间

---

## 性能

### 已实现的并行

| 链路 | 做法 | 实测 |
|------|------|------|
| 清糊片扫描（`blur_cull.score_frames`） | 首帧串行定预算，其余帧线程池并行解码打分（rawpy/cv2 释放 GIL）；内存闸按解码灰度 4 倍估每路峰值，灰度 >200MB 降到 4 路，封顶 8；帧对象只在主线程按序回填，进度语义与串行一致 | 24 张 12MP JPG：串行 1.44s → 并行 0.33s（**4.4×**），分数逐位一致（2026-11-23） |
| 超分读帧/对齐/精修（`sr_process`） | 读帧并行按单帧尺寸封顶（45MP 一路峰值约 0.8GB，>200MB 收到 4 路）；对齐/精修/融合/DNG 压缩分阶段并行，融合块自适应（大输出自动 1024→512） | 45MP 真实组 3×+，32GB 内存安全（2026-11-11） |

清糊片 CLI 加 `--workers`（默认 0=按 CPU 与剩余内存自动）；GUI 不传参数自动享受并行。

### 已知串行点（有意保留）

- **主程序批量水印**（`process_multiple_files` / `batch_process`）：逐张串行。
  `process_single_image` 依赖全局配置（预览靠"临时覆盖全局配置 + 互斥锁"实现），
  并行前需先把配置参数化，改动面中等；单批照片量大时收益可观，尚未做。
- **超分判定**（`sr_suggest.scan_and_judge`）：逐组串行、组内样张顺序解码，
  大文件夹判定时可感知，未并行。

### 通用建议

1. **JPEG 质量** — 非必要不使用 100，95 足够且文件更小
2. **内存** — 质量档 24 帧 45MP RAW 的帧缓存约 6.6GB；程序只提示不自动降档

---

*文档版本：v2.0.0*
*最后更新：2026-11-23（对齐 modules/ 重构与并行扫描；更早内容见 git 历史）*
