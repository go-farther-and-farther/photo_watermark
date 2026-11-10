# Photo Watermark - 相机照片水印边框生成器

给相机照片添加水印边框，显示拍摄参数（EXIF信息），支持批量处理。

当前源码版本：**v2.2.1**。

- 主界面、设置、超分、清糊片和 EXIF 窗口统一居中，适配父窗口所在屏幕及任务栏工作区。
- 超分参数分组排列，表格与日志支持滚动；合成、取消按钮随任务状态启用，支持空格勾选。
- 修复部分连拍组在筛除模糊帧时合成中断，以及回补帧被误记为已剔除的问题。
- 设置支持缩放与双向滚动，保存按钮固定在底部；打开设置不会改变主界面字号。
- 清糊片的「只看这张之后」支持直接选择 RAW 照片，自动定位所在文件夹，边界照片本身不参与处理。
- 修复压缩输出重名、EXIF 重复旋转、透明预览差异及连拍亚秒时间解析。

## 功能特点

- **自动读取EXIF拍摄参数**
  - 相机型号、镜头型号
  - 光圈、快门速度、ISO、焦距
  - 文件创建日期

- **EXIF 信息查看窗口（快门数）**
  - 主窗口标题栏「📷 EXIF」按钮或选图区「查看EXIF」一键打开
  - 拖入/选择 NEF、JPEG 等文件或整个文件夹，批量显示：机身、**快门数**、快门速度、光圈、ISO、焦距、拍摄时间、镜头
  - 双击行查看完整信息；坏文件标红不中断
  - 解析引擎自动选择：内置 ExifTool → 系统安装的 ExifTool → exifread 回退

- **多帧超分合成（连拍分组版）**
  - 主窗口标题栏「🔬 超分」按钮打开独立窗口，也可单独运行 `python sr_gui.py`
  - **自动扫描判定**：给一个几百上千张的照片文件夹（RAW+JPG 混放），自动找出连拍组并判定
    ✅ 可超分（默认勾选）/ 🧊 仅降噪（三脚架）/ ❌ 不可（帧数、抖动、内容运动）/ ✔️ 已完成（不重复合成），勾选后批量合成
  - 对齐（平移+旋转+光度校正）→ SR 网格鲁棒融合，RAW 组默认输出 **Linear DNG 母版**——Lightroom 里 Kelvin 色温、相机配置文件、镜头矫正全部可调（Adobe Super Resolution 同款思路），另附 sRGB JPG 预览；完整 EXIF 自动继承（ExifTool，含镜头型号）
  - **直接多选本次连拍**，只分析选中文件；文件夹批量扫描保留为独立入口，高级参数默认收起
  - 默认保留 **2x 无损压缩 DNG 母版 + 2x JPG**，可选择建议保留最好的 1–2 张 RAW；50% 仅为体积参考，不强制缩图或自动删片
  - 已移除外部闭源融合引擎的入口和调用，使用内置合成管线
  - 手持连拍 16-25 张、每帧有自然亚像素位移时，可合成出真实细节超过单帧的超分图
  - 可选依赖：`rawpy`、`opencv-python`、`tifffile`、`piexif`（仅超分功能需要，缺了不影响水印和 EXIF 功能）
  - 算法细节见 [docs/super_res/README.md](docs/super_res/README.md)

- **自动匹配品牌Logo**
  - 根据相机品牌自动选择对应Logo
  - 支持：Nikon、Canon、Sony、Fuji、Hasselblad、Olympus、OM System、Pentax、Panasonic
  - 可自定义Logo图片

- **六种水印样式 + 无水印纯压缩**
  - `strip` — 白底黑字条形边框（默认，尼康/佳能风格）
  - `transparent` — 半透明水印
  - `border` — 纯色边框
  - `blur` — 模糊边框（取图片边缘模糊，效果自然好看）
  - `art` — 艺术字体（品牌艺术字+拍摄参数叠加照片底部，无边框；默认内置 Montserrat Italic 粗斜体——风格接近相机品牌 LOGO 字样，可换成任意 TTF/OTF 艺术字体）
  - `wordmark` — 官方LOGO（品牌官方LOGO字标图+机型+参数叠加照片底部，无边框；内置 16 品牌透明字标，字标大小/颜色独立可调，未匹配品牌时回退艺术字）
  - `none` — 无水印(仅压缩)：不加水印，把图片压缩/转换成 JPG 输出到源图旁的子文件夹（默认 `JPEG`），文件名保持原名、源图不动；适合游戏截图、批量减小体积

- **压缩/缩放/目标体积（`none` 样式 + 通用缩放）**
  - **最大边长**：保持原尺寸（默认）/ 8K / 4K / 2K / 自定义像素，只缩不放，**对所有样式生效**（先缩放再画水印，边框比例不变形）；12K 游戏截图缩到 4K 后体积约为原来的 1/9
  - **目标体积 (MB)**：`none` 输出自动调整 JPEG 质量（30-95）使文件不超过目标值，压不到时按质量 30 输出并提示；0=关闭
  - **安全**：源图永不被修改；压缩后反而变大的文件自动跳过；写入采用临时文件+原子替换
  - PNG 内嵌的工作流元数据（ComfyUI/SD）自动存为同名 `.json` 放进输出子文件夹
  - 设置位置：设置窗口 → 总设置 → 输出设置（对应 `水印设置.ini` → `[压缩设置]`）

- **自定义边框背景图**
  - 可自由选择一张图片作为水印边框的背景（strip/纯色边框样式生效）
  - 背景图透明度可调（半透明效果，照片边缘透出来更自然）

- **图形化设置窗口（分两个选项卡）**
  - **总设置**：签名、默认样式、品牌Logo、边框背景图、JPEG质量/采样、输出选项、智能样式等全局设置，按用途分为「水印文字与样式 / 边框外观 / 输出设置 / 其他」四组
  - **样式设置**：半透明水印、白条边框、纯色边框、艺术字体各自的参数单独调整
  - 选择窗口点「设置」打开，保存后立即生效；支持**一键恢复默认**（标题栏右侧「恢复默认」链接）
  - 设置保存在 `水印设置.ini` 中，无需手动编辑文件

- **实时预览（所见即所得）**
  - **选择窗口右侧**实时预览：**全部视图**（2×2 缩略图网格同时显示全部勾选样式）和**单个视图**（单个大图）两种模式；**只勾选一种样式时自动切换为单个大图**
  - 勾选/取消样式、改品牌Logo、换照片即时刷新；未选照片时用配置的示例照片（`水印设置.ini` → `默认预览照片`，默认 `input/Sony.JPG`）展示效果
  - **⛶ 全屏预览**：点预览区右上角「全屏」，全屏大图查看水印效果，◀ ▶ 切换样式，ESC 关闭
  - **设置窗口右侧内嵌网格预览**：五种样式同步更新 —— 拖动滑杆（边框高度/Logo大小/透明度/字体/背景图…）、改颜色/位置/品牌/签名，各效果同时刷新
  - **滑杆数值可直接输入**：想填多少填多少，不受滑杆范围限制，输入即实时生效
  - **照片卡片自带拖放热区**：虚线框提示，把照片/文件夹拖进来即可

- **支持批量处理**
  - 支持整个文件夹批量处理
  - 支持JPG、PNG、TIFF、BMP格式

- **智能样式（默认开启）**
  - 横版照片自动用白条边框，**竖版照片自动用模糊边框**（避免白条样式在竖图上过粗难看），方形用半透明
  - 可在设置窗口关闭；关闭后竖版仍用白条时，白条高度按短边计算，比例与横版一致
  - 手动指定 `--style` 时智能样式不生效（尊重你的选择）

- **自动旋转校正**
  - 根据EXIF方向信息自动旋转图片

## 快速开始

### 方式1：直接运行exe（推荐）

1. 下载 `photo_watermark.exe`
2. 双击运行，弹出窗口：
   - 勾选水印样式（可多选，默认已选配置中的样式）
   - 点「选择照片」（可多选）或「选择文件夹（批量处理）」
3. 自动处理并保存：
   - 单张/多张照片 → 输出到照片所在目录（自动命名）
   - 文件夹 → 输出到其下的 `watermark_output` 文件夹
4. 处理完**不会退出**，自动回到选择窗口，可继续选择下一批照片；点「取消」退出

**快捷方式：拖拽** —— 打开程序后，直接把照片/文件夹**拖到选择窗口上**松手即可（会提示已选数量），调整样式后点「开始处理」；也可以多选后直接拖到 `photo_watermark.exe` 图标上（自动弹样式窗口）。

默认隐藏黑窗口（可在 `水印设置.ini` 中改「显示控制台窗口」），处理完成或出错时用弹窗提示。
如果输出文件已存在，会跳过并提示（可删除旧文件，或在设置中开启覆盖）。

### 方式2：命令行运行

```bash
# 处理单张图片
photo_watermark.exe input.jpg -o output.jpg

# 处理整个文件夹
photo_watermark.exe ./input/ -o ./output/

# 或者用Python运行
python photo_watermark.py input.jpg -o output.jpg
```

## 下载

### 直接下载exe

下载 **`photo_watermark_v2.1.2.exe`**（约 93MB），无需安装 Python 环境。文件名带版本号，
方便区分和分享；程序内部版本与文件名一致。

**单一全量版**：内置整个 ExifTool，在任何电脑上零依赖，对任何品牌/格式（NEF、ARW、CR3 等）
都能可靠读取快门数，并含完整超分（含月亮/行星 ROI 堆栈）与调色模板。

**v2.1 更新**
- **新增调色模板**：线性光 8 参数（曝光/对比/高光/阴影/饱和度/色温/色调/黑点），
  模板随 `水印设置.ini` 分发、可自定义，强度 0–100% 连续可调；只作用于照片本体，
  水印与 Logo 不受影响
- **新增月亮/行星 ROI 堆栈**：自动识别"暗背景亮小主体"，裁到主体做亚像素配准
  （平移+旋转）、lucky 选帧、细网格融合、按实测 PSF 去卷积与多尺度小波锐化；
  输出裁到主体的 Linear DNG 母版，不再产出 99.6% 是黑的巨幅画布
- **修复**：黑主导画面（月亮/星空/深空）预览被全帧分位拉伸成白饼
- **修复（2.1.1）**：白天大天空场景的预览把天空顶成纯白（亮部平台判据 + 白点留 25% 余量）

> 许可说明：内嵌的 [ExifTool](https://exiftool.org/)（Phil Harvey 著）采用 **Artistic License 1.0 / GPL 双许可**，允许随软件再分发，因此内置打包合法。

### 源码安装

```bash
git clone https://github.com/go-farther-and-farther/photo_watermark.git
cd photo_watermark
pip install -r requirements.txt
```

## 使用方法

### 基本用法

**方式A：图形界面选择（最常用，无需命令行）**

双击exe（或运行 `python photo_watermark.py`），弹出窗口后：
- 勾选水印样式（可多选，默认勾选配置中的样式）
- 点「选择照片」→ 在资源管理器中可**多选**照片（Ctrl/Shift），处理结果保存到照片所在目录
- 点「选择文件夹」→ 批量处理文件夹内所有照片，结果保存到其下的 `watermark_output` 文件夹
- 点「设置...」→ 打开设置窗口，可改签名、样式、边框背景图（可半透明）、颜色、输出等，保存后立即生效
- 处理完自动回到选择窗口，可继续处理下一批；点「取消」退出

**方式B：命令行**

```bash
# 处理单张图片（输出到同目录，自动命名）
photo_watermark.exe input.jpg

# 处理单张图片（指定输出路径）
photo_watermark.exe input.jpg -o output.jpg

# 处理整个文件夹（输出到同级watermark_output文件夹）
photo_watermark.exe ./photos/

# 处理整个文件夹（指定输出目录）
photo_watermark.exe ./photos/ -o ./output/
```

### 选择水印样式

```bash
# 白底黑字条形边框（默认）
photo_watermark.exe input.jpg --style strip

# 半透明水印
photo_watermark.exe input.jpg --style transparent --position bottom-right

# 纯色边框
photo_watermark.exe input.jpg --style border --border-color black

# 模糊边框（推荐，效果自然）
photo_watermark.exe input.jpg --style blur

# 艺术字体（品牌艺术字+参数，叠加照片底部）
photo_watermark.exe input.jpg --style art

# 无水印(仅压缩)：转 JPG 输出到源图旁 JPEG/ 子文件夹，可配合设置里的最大边长/目标体积
photo_watermark.exe screenshot.png --style none
```

### 自定义文字

```bash
# 添加摄影师名字
photo_watermark.exe input.jpg --text "©摄影师"

# 添加自定义文字 + 指定样式
photo_watermark.exe input.jpg --style border --text "©2026 My Photo"
```

### 命令行参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `input` | 输入图片或文件夹路径 | 留空则弹出窗口选择（`水印设置.ini` 可设置默认路径） |
| `-o, --output` | 输出路径 | `config.py` 配置（留空则自动命名） |
| `-s, --style` | 水印样式：`strip` / `transparent` / `border` / `blur` / `art` / `wordmark` / `none`（无水印仅压缩） | `config.py` 配置 |
| `-t, --text` | 自定义水印文字 | 无 |
| `-p, --position` | 半透明水印位置：`top-left` / `top-right` / `bottom-left` / `bottom-right` | `config.py` 配置 |
| `--border-color` | 边框颜色（`black`/`white`/`gray` 或 RGB 如 `255,255,255`） | `config.py` 配置 |
| `--text-color` | 文字颜色 | `config.py` 配置 |
| `--opacity` | 半透明水印的透明度（0-255） | `config.py` 配置 |
| `--quality` | JPEG输出质量（1-100） | `config.py` 配置 |
| `--logo` | 自定义Logo图片路径 | 自动匹配品牌 |

### 多帧超分（可选功能）

超分是独立工具，不经过水印管线，有自己的命令行入口：

```bash
# 安装可选依赖（水印功能不需要）
pip install rawpy opencv-python numpy tifffile exifread piexif

# 单组合成：指定连拍文件夹
python sr_process.py --input ./raw_burst/ --output result.tif --scale 2

# 批量：整个文件夹自动按拍摄时间分成多组连拍，逐组合成（GUI 同款逻辑）
python sr_gui.py
```

**默认输出**：不指定输出路径时，成品写在原片所在目录，用本组起止文件名命名
（如 `DSC_0950-DSC_0965_2x.dng` / `.jpg`），在资源管理器里按名称排序时紧邻原片；
默认不再新建 `SR输出/批次` 目录，也不生成对比图。仍可手动选择其他输出位置。

**质量排序 TXT**：每组在同前缀位置写一份 `_质量排序.txt`（UTF-8 BOM，记事本直接
可读），控制台同步打印。列出本组**每一张**照片的排名、相对最佳百分比和锐度参考
分，由你决定保留几张；接近的分差视为同档，自动指标不作为自动删片依据。

| 档位 | 帧数 | 计算步骤 | 适用 |
|------|------|----------|------|
| 性能 | 8 | 快速全局对齐，不做局部校正和 JPG 反卷积 | 先看效果、机器较慢 |
| 均衡 | 16 | 全局精修 + JPG 锐化 | 日常手持连拍（默认） |
| 质量 | 24 | 增加局部校正（视差） | 静态细节；耗时和内存更多 |

档位只改计算深度，不改倍率、母版尺寸和 DNG 格式，倍率单独设置。2 倍表示宽高各
2 倍（像素 4 倍），1.5 倍表示 2.25 倍像素；2 倍网格融合后缩回 1.5 倍仍有降噪收益，
但不会凭空多出 4 倍细节。质量档 24 张高像素 RAW 的帧缓存可能到数 GB，开始合成时
若提示内存偏紧，可降档或减少帧数（程序不会自动改你的设置）。

断点恢复：同一输出目录重跑时，已登记且成品验收通过的组直接跳过；若
`_质量排序.txt` 被删，会用登记表 `.sr_done.json` 里的排名数据补回，不重跑 RAW。

详细参数与算法说明见 [docs/super_res/README.md](docs/super_res/README.md)。

### 糊片清理（可选工具）

连拍几十张挑最锐的那几张，剩下的糊片直接删掉。三种用法，逻辑完全一样：

**① 主界面按钮**（推荐）：点顶部的「🧹 清糊片」→ 选文件夹 → 「① 扫描出报告」→
看联系表和清单 → 「③ 移入回收站」。窗口里可以调删除线、组间隔、只看某张之后，
还能选要不要连带同名 JPG。

**② 拖到 bat**：把文件夹拖到 `清糊片.bat` 上，它先跑报告、问过你再删。

**③ 命令行**：

```bash
# 只出报告，不删任何文件（默认就是这一步）
py blur_cull.py "D:\Pictures\raw\109_PANA"

# 只看某张之后拍的（按文件名编号，不含该文件）
py blur_cull.py "D:\Pictures\raw\109_PANA" --after P1093278.RW2

# 确认报告后真删（进回收站，可恢复；同名 JPG 一起删）
py blur_cull.py "D:\Pictures\raw\109_PANA" --after P1093278.RW2 --apply
```

不想敲命令就把文件夹拖到 `清糊片.bat` 上：它先跑一遍报告，问过你再删。

判定规则：同一场景的连拍按 EXIF 时间分组（默认 30 秒内、2 张以上算一组），
组内以最锐帧为 100%，**相对锐度 < 80% 判糊**、80–90% 只标"软"不删。单张孤立的
照片没有同场景对照，永不删除。报告与联系表（糊的描红框）落在
`%TEMP%\blur_cull\<文件夹名>\`。

锐度用 **2×2 合并后**的灰度图算 3×3 拉普拉斯方差：夜景高感时全分辨率的拉普拉斯
方差会被噪点抬高（实测同一场景 1/10s 与 1/20s 全分辨率差 80%、4× 降采样后只差 3%），
直接在全分辨率上比会把"噪点最多的那张"误判成最锐。

| 参数 | 默认 | 说明 |
|------|------|------|
| `--ratio` | 0.80 | 删除线：相对锐度低于它判糊 |
| `--review` | 0.90 | 软帧上限：低于它只标记不删 |
| `--gap` | 30 | 同组最大间隔秒数 |
| `--first` / `--last` | - | 按文件名编号限定处理范围（闭区间） |
| `--apply` | 关 | 真的删除；默认 dry-run |
| `--confirm` | 关 | 出完报告后交互确认再删（bat 用这个） |
| `--hard` | 关 | 永久删除，不进回收站 |
| `--keep-jpg` | 关 | 保留同名 JPG，不跟着 RAW 一起删 |
| `--out` | `%TEMP%\blur_cull\<文件夹名>` | 报告输出目录 |

## 支持的品牌

程序会根据照片EXIF中的品牌自动匹配对应的Logo（相机 + 手机/无人机）：

| 品牌 | Logo文件 | 品牌 | Logo文件 |
|------|----------|------|----------|
| Nikon | `nikon_logo.png` | 小米 | `xiaomi_logo.png` |
| Canon | `canon_logo.png` | 华为 | `huawei_logo.png` |
| Sony | `sony_logo.png` | 荣耀 | `honor_logo.png` |
| Fujifilm | `fuji_logo.png` | 苹果 | `apple_logo.png` |
| Hasselblad | `hasselblad_logo.png` | 大疆 | `dji_logo.png` |
| Olympus / OM System | `olympus_logo.png` | 三星 | `samsung_logo.png` |
| Pentax | `pentax_logo.png` | 谷歌 | `google_logo.png` |
| Panasonic | `panasonic_logo.png` | vivo / OPPO | `vivo_logo.png` / `oppo_logo.png` |
| Ricoh | `ricoh_logo.png` | 徕卡 | `leica_logo.png` |

- 未匹配到品牌或 Logo 文件缺失时不使用 Logo（不影响水印文字）
- 手机/无人机品牌的 Logo 文件可自行放入 `logos/` 文件夹（如 `xiaomi_logo.png`）
- **手动选择Logo**：每次处理时可在**选择窗口**（或拖拽弹出的样式窗口）里的「品牌Logo」下拉直接指定品牌（如选「哈苏」就强制用哈苏Logo），比EXIF自动识别更灵活；也可在设置窗口 → 品牌 里设全局默认
- **Logo自动裁剪留白**：程序会自动裁剪 logo 图片四周的空白边距（如哈苏 2048x2048 白底大图），让 logo 内容占满边框高度、显示更大
- **Logo大小可调**：设置窗口 → 白条边框 → 「Logo高度」滑杆（或 `水印设置.ini` → `[白条边框] → Logo高度`，0.5=小 / 0.7=默认 / 0.9=大）

## 自定义配置

**三层配置（默认 + 个人 + 代码兜底）：**

| 文件 | 作用 | 更新程序时 |
|------|------|-----------|
| `水印设置.ini` | 默认配置模板（带注释说明），随程序发布 | 随新版一起更新 |
| `用户设置.ini` | **你的个人设置**，由设置窗口自动生成（已加入 .gitignore） | 保留，不会被覆盖 |
| `config.py` | 代码默认值（开发者/命令行兜底） | 随新版一起更新 |

程序启动时按 **默认ini → 个人ini（覆盖）→ config.py 兜底** 加载。**个人设置存独立文件的好处**：以后更新程序只需替换 exe 和 `水印设置.ini`，你的签名、样式等个人设置原样保留；新版新增的配置项自动用新默认值。

exe 用户只需要 `config.py`、`水印设置.ini`、`logos/` 与 exe 放一起（`用户设置.ini` 会在第一次保存设置时自动生成在同目录）。

**推荐方式：在设置窗口里改配置**（选择窗口 → 设置...），保存后立即生效，无需手动编辑任何文件。

### 通用设置

```python
DEFAULT_STYLE = 'strip'         # 默认水印样式：strip / transparent / border / blur
DEFAULT_INPUT = ''              # 默认输入路径（留空则弹出窗口选择）
DEFAULT_OUTPUT = ''             # 默认输出路径（留空则自动处理，见下表）
JPEG_QUALITY = 95               # JPEG输出质量 (1-100)
JPEG_SUBSAMPLING = 0            # JPEG色度采样：0=4:4:4最清晰 1=4:2:2 2=4:2:0文件小
FONT_SIZE_RATIO = 3             # 字体大小 = 边框高度 / 此值
SHOW_CONSOLE_WINDOW = False     # 是否显示控制台窗口（exe模式生效，False=隐藏黑窗口）
BORDER_BACKGROUND_IMAGE = ''    # 边框背景图路径（留空=纯色背景）
BORDER_BACKGROUND_OPACITY = 128 # 边框背景图透明度 (0-255)，128=半透明
COMPRESS_MAX_EDGE = 0           # 最大边长(像素)：0=不缩放；7680=8K 3840=4K 2560=2K（只缩不放，对所有样式生效）
COMPRESS_TARGET_MB = 0          # 目标体积(MB)：>0 时 none 样式自动调质量(30-95)压到目标；0=关闭
COMPRESS_SUBFOLDER = 'JPEG'     # none 样式输出的子文件夹名（源图旁创建，文件名保持原名）
```

**路径配置说明：**

| 配置项 | 留空 `''`（推荐） | 设置路径 |
|--------|-----------|----------|
| `DEFAULT_INPUT` | 弹出窗口选择照片（可多选）或文件夹 | 直接使用该路径，不弹窗 |
| `DEFAULT_OUTPUT` | 单张/多张照片：输出到照片所在目录 `{原名}_{样式}_watermark.{ext}`；文件夹：创建 `watermark_output` | 输出到指定目录 |

### strip 样式配置（白底黑字条形边框）

```python
BORDER_HEIGHT_RATIO = 0.08      # 边框高度（相对于图片高度）

# 左侧布局（相机型号 + 镜头型号）
LEFT_MARGIN_RATIO = 0.025       # 左侧边距
LINE_SPACING = 6                # 两行文字间距

# 右侧布局（Logo + 拍摄参数 + 日期）
RIGHT_MARGIN_RATIO = 0.025      # 右侧边距
LOGO_PARAMS_SPACING_RATIO = 0.03  # Logo和参数间距
LOGO_HEIGHT_RATIO = 0.7        # Logo高度比例
VERTICAL_OFFSET_RATIO = 0.15    # 文字距顶部偏移

# 文字颜色 (R, G, B)
COLOR_CAMERA = (30, 30, 30)     # 相机型号颜色
COLOR_LENS = (120, 120, 120)    # 镜头型号颜色
COLOR_PARAMS = (30, 30, 30)     # 拍摄参数颜色
COLOR_DATE = (100, 100, 100)    # 日期颜色
COLOR_BORDER = (255, 255, 255)  # 边框背景颜色
```

### transparent 样式配置（半透明水印）

```python
TRANSPARENT_POSITION = 'bottom-right'  # 位置：top-left / top-right / bottom-left / bottom-right
TRANSPARENT_OPACITY = 128              # 透明度 (0-255)
TRANSPARENT_FONT_RATIO = 0.03          # 字体大小比例（相对于图片宽度）
TRANSPARENT_TEXT_COLOR = (255, 255, 255)  # 文字颜色
TRANSPARENT_MARGIN_RATIO = 0.02        # 边距比例
```

### border 样式配置（纯色边框）

```python
BORDER_FRAME_COLOR = (0, 0, 0)         # 边框颜色
BORDER_TEXT_COLOR = (255, 255, 255)     # 文字颜色
BORDER_SIDE_RATIO = 0.04               # 左右两侧边框宽度比例
BORDER_BOTTOM_RATIO = 0.08             # 底部边框宽度比例
```

### blur 样式配置（模糊边框）

```python
BLUR_BORDER_RATIO = 0.06               # 边框宽度比例（相对于图片宽度）
BLUR_INTENSITY = 15                    # 模糊强度（像素），推荐 10-30
BLUR_TEXT_COLOR = (255, 255, 255)       # 文字颜色
BLUR_TEXT_SHADOW = True                 # 是否添加文字阴影
BLUR_CORNER_RADIUS = 0.05              # 圆角半径（相对于图片宽度），0 无圆角
```

### art 样式配置（艺术字体）

```python
ART_FONT_PATH = ''                     # 品牌大字字体路径（TTF/OTF/TTC），留空=内置 Montserrat Italic
ART_FONT_RATIO = 0.028                 # 品牌大字高度（相对照片宽度比例），0.020小 0.028默认 0.040大
ART_PARAMS_RATIO = 0.015               # 第二行参数字体大小（相对照片宽度比例）
ART_TEXT_COLOR = (255, 255, 255)       # 文字颜色
ART_TEXT_SHADOW = True                 # 柔和阴影（白字在亮背景上推荐开）
```

> 字体说明：内置 Montserrat Italic（Google Fonts，SIL OFL 许可，可再分发，exe 已内嵌），粗斜几何无衬线风格接近相机品牌 LOGO 字样。
> 另附 Playfair Display Italic（优雅衬线体，风格接近 Hasselblad/Canon 字样），路径 `assets/fonts/PlayfairDisplay-Italic.ttf`。
> 想换字体：把任意 TTF/OTF 放到 `assets/fonts/` 或任意位置，在设置窗口「艺术字体」里选路径（或改 `水印设置.ini` → `[艺术字体]` → `艺术字体路径`）。
> 文字内容走 `文字模板` 段：`艺术格式`（第一行，默认 `{相机}`）和 `艺术参数格式`（第二行，默认 `{焦距} {光圈} {快门} {ISO}`）。

### wordmark 样式配置（官方LOGO）

```python
WORDMARK_RATIO = 0.04                  # 品牌LOGO字标高度（相对照片宽度比例），0.030小 0.040默认 0.055大
WORDMARK_TEXT_COLOR = (255, 255, 255)  # 字标/文字颜色（字标图统一着色）
WORDMARK_TEXT_SHADOW = True            # 柔和阴影（白字在亮背景上推荐开）
```

> 字标图来自 `assets/wordmarks/`（16 品牌透明PNG，从品牌官方LOGO抠出的文字）。
> 机型文字（如 "Z7 2"）用艺术字体（`ART_FONT_PATH`），与字标同高。
> 参数行大小共用 `ART_PARAMS_RATIO`。未匹配到品牌字标时自动回退 `art` 样式渲染。

**注意：exe用户需要将 `config.py`、`水印设置.ini`、`assets/fonts/`、`assets/wordmarks/` 和 `logos/` 文件夹放在exe同目录下（exe 内已内嵌默认字体、字标和Logo，不带也能用）。**

## 效果预览

### strip 样式（白底黑字条形边框）

```
┌──────────────────────────────────────┐
│           原始照片区域                │
├──────────────────────────────────────┤
│ NIKON Z 7      [Logo] 120mm F5.6 1/125 ISO1100 │
│ NIKKOR Z 24-120mm f/4 S         2026-07-25     │
└──────────────────────────────────────┘
```

### transparent 样式（半透明水印）

```
┌──────────────────────────────────────┐
│                              ┌─────────────┐
│                              │ 水印文字    │
│           原始照片区域        └─────────────┘
│                                              
└──────────────────────────────────────┘
```

### border 样式（纯色边框）

```
┌──────────────────────────────────────┐
│ ┌──────────────────────────────────┐ │
│ │                                  │ │
│ │         原始照片区域              │ │
│ │                                  │ │
│ └──────────────────────────────────┘ │
│        拍摄参数 | 自定义文字         │
└──────────────────────────────────────┘
```

### blur 样式（模糊边框）

```
┌──────────────────────────────────────┐
│  ╭────────────────────────────╮      │
│  │                            │      │
│  │       原图（圆角）          │ 模糊 │
│  │                            │ 边框 │
│  ╰────────────────────────────╯      │
│        120mm F5.6 1/125 ISO1100      │
│            2026-07-26                 │
└──────────────────────────────────────┘
```

### art 样式（艺术字体，无边框）

```
┌──────────────────────────────────────┐
│                                      │
│           原始照片区域                │
│                                      │
│          NIKON Z 7        ← 艺术字体 │
│       120mm F5.6 1/200 ISO64         │
└──────────────────────────────────────┘
```

### wordmark 样式（官方LOGO，无边框）

```
┌──────────────────────────────────────┐
│                                      │
│           原始照片区域                │
│                                      │
│        Nikon Z7 2      ← 官方字标图  │
│       120mm F5.6 1/200 ISO64         │
└──────────────────────────────────────┘
```

第一行是品牌官方LOGO字标图（内置 16 品牌透明字标，`assets/wordmarks/`，
统一着色为文字颜色+柔和阴影），机型跟在字标后（艺术字体，同高），如 `Nikon Z7 2`；
未匹配到品牌LOGO时自动回退为艺术字体文字。
字标大小独立可调（设置→官方LOGO字标，默认 0.040）。

## 项目结构

```
photo_watermark/
├── photo_watermark.exe    # 可执行文件（Windows）
├── photo_watermark.py     # 主程序（源码）
├── config.py              # 配置文件
├── logos/                  # Logo文件夹
│   ├── nikon_logo.png
│   ├── canon_logo.png
│   ├── sony_logo.png
│   ├── fuji_logo.png
│   ├── hasselblad_logo.jpeg
│   ├── olympus_logo.jpeg
│   ├── pentax_logo.jpeg
│   └── panasonic_logo.jpeg
├── assets/fonts/           # 艺术字体（内置 Montserrat-Italic.ttf、PlayfairDisplay-Italic.ttf，均 SIL OFL）
├── assets/wordmarks/       # 官方LOGO字标（16品牌透明PNG，wordmark 样式第一行用）
├── blur_cull.py           # 糊片清理（连拍分组 + 相对锐度，糊的移入回收站）
├── 清糊片.bat             # 糊片清理的拖拽入口（先出报告再问你要不要删）
├── pkg/                   # 打包配置（开发者用）
│   ├── setup.py
│   └── pyproject.toml
├── requirements.txt       # 依赖
├── README.md              # 说明文档
├── TECHNICAL.md           # 技术文档（开发者参考）
├── LICENSE                # 许可证
└── .gitignore             # Git忽略文件
```

## 依赖

- Python 3.6+（源码运行需要）
- Pillow >= 10.0.0
- exifread >= 3.0.0

## 许可证

MIT License

内置字体 **Montserrat**（默认，粗斜体接近品牌 LOGO 风格）与 **Playfair Display**（备用衬线体，Google Fonts）均采用 **SIL Open Font License 1.1**，允许随软件再分发。

## 开发者文档

如需参与开发或了解项目内部实现，请参考 [TECHNICAL.md](TECHNICAL.md)，包含：

- 架构概述和模块说明
- 核心函数详解
- 配置系统工作原理
- 数据流图
- 打包说明
- 扩展指南（添加新品牌、新样式等）

## 贡献

欢迎提交Issue和Pull Request！

## 更新日志

- **v2.1.2**：超分母版默认改「1.5x（4×6→6×9）+ 2x JPG」——2x 网格融合后按线性光降到 1.5x，DNG 模式输出 1.5x Linear DNG（体积约 2x 的 56%），JPG 仍 2x 全尺寸；CLI 新增 `--master 1.5` / `--no-dng`
- **v1.7.4**：官方LOGO字标从 `art` 样式中拆出，成为独立样式 **`wordmark`（官方LOGO）**：品牌官方LOGO字标+机型+参数叠加照片底部（无边框），字标大小独立可调（默认 0.040，比之前大，0.020–0.080 滑杆）、独立颜色/阴影设置；未匹配品牌时自动回退艺术字。`art` 样式回归纯艺术字（字体文件可自定义）；设置窗口新增「官方LOGO字标」区块，六样式预览同步更新
  - 字标图重制：连通区域过滤去掉源 logo 上的对角虚线等杂质（修复 nikon 字标偏小问题，i 的点按形状特征保留）；渲染时紧凑裁剪+机型文字与字标同高（参考图版式）
- **v1.7.3**：`art` 样式第一行优先使用**品牌官方LOGO字标**（内置 16 个品牌的透明字标图：Nikon/Canon/Sony/Fuji/Hasselblad/Olympus/Panasonic/Pentax/Ricoh/Leica/Xiaomi/Huawei/Apple/DJI/Vivo/OPPO，统一着色为文字颜色+柔和阴影，机型跟在字标后，如 "Nikon Z7 2"）；未匹配品牌时自动回退艺术字体；设置窗口新增「使用官方LOGO字标」勾选框（可切回纯艺术字）；EXIF 机型规范化（`Z7_2` → `Z7 2`）；输出文件已存在时自动 `_2`、`_3` 唯一命名
- **v1.7.2**：`art` 样式默认字体换为 Montserrat Italic（粗斜几何无衬线，风格接近相机品牌 LOGO 字样）；Playfair Display Italic 保留为可选字体（`assets/fonts/`，两个字体都内嵌 exe）；参数字体默认略加大（0.0135→0.015）
- **v1.7.1**：新增 `art` 艺术字体样式（品牌艺术字+参数叠加照片底部，无边框）；内置 Playfair Display Italic（SIL OFL，exe 内嵌，可在设置窗口换任意 TTF/OTF 艺术字体）；设置窗口新增「艺术字体」区块（大字/参数字号、颜色、阴影、字体文件），五种样式预览同步更新
- **v1.6.4**：默认预览照片可配置（`水印设置.ini` → `默认预览照片`，默认 `input/Sony.JPG`）
- **v1.6.3**：移除窗口强制置顶；照片卡片改虚线拖放热区（消除底部空白）；新增 ⛶ 全屏预览（◀ ▶ 切样式，ESC 关闭）；预览框加大；设置按钮醒目化
- **v1.6.2**：只勾选一种样式时自动切换单个大图视图；辅助文字对比度优化
- **v1.6.1**：修复白条内长文字与Logo重叠（自动截断省略号）；设置预览改 2×2 四格同步更新；总设置分四组；恢复默认降级为链接；品牌Logo两处语义区分；JPEG采样通俗化标签
- **v1.6.0**：实时预览（2×2 网格/全部与单个视图）；设置窗口重构为总设置/样式设置选项卡；滑杆数值可直接输入；Logo自动裁剪留白、大小可调；尼康logo修复；界面美化

## 致谢

**依赖库：**

- [Pillow](https://python-pillow.org/) - Python图像处理库
- [exifread](https://github.com/ianare/exif-py) - EXIF信息读取库

**AI 开发协助：**

- [Claude](https://www.anthropic.com/claude) - 参与本项目早期版本的开发
- [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness) - AI 编程助手，参与 v1.5/v1.6 版本的 Logo 修复、实时预览、设置重构、界面美化等开发
- **ZCode**（GLM 模型驱动） - AI 编程助手，参与 v2.x 版本的超分辨率与月亮堆栈、渲染调色 v4、糊片清理、自动双图对比、DNG 母版、GUI 集成与 exe 打包修复等开发
