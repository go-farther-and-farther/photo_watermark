# Windows 使用手册

[返回项目主页](../README.md) · [Windows 更新日志](CHANGELOG.md)

本手册适用于 Windows v2.5.0。[下载 64 位便携版](https://github.com/go-farther-and-farther/photo_watermark/releases/tag/v2.5.0)，解压后双击 `photo_watermark.exe` 即可使用。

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

- **RAW 显影出片（主窗口直接处理 RAW）**
  - 选择照片时可混选 RAW 原片（NEF/NRW/DNG/ARW/CR2/CR3/RAF/ORF/RW2/PEF/SRW），按传感器数据显影后再画水印，不用先转 JPG
  - 显影后再套调色模板（调色作用在照片本体），EXIF 方向由显影阶段处理；带 EXIF 的成品直接可用
  - **高光恢复**（默认开）：按相机白平衡做无削顶的高光重建，过曝区不死白、保留颜色；调色模板里的曝光挪到显影阶段应用，压曝光时能找回高光层次（「按住看原图」显示的是不做高光恢复的原始显影）。设置 → 调色 → 「高光恢复（仅 RAW）」可关
  - RAW 默认出 JPG 成品，文件名保留来源扩展名（如 `P1093278.RW2` → `P1093278.RW2_strip_watermark.jpg`），与同名 JPG 原片的成品互不覆盖
  - 需要 `rawpy` 可选依赖（与超分共用，缺了不影响普通图片）

- **多帧超分合成（连拍分组版）**
  - **RAW 多帧超分目前仅支持电脑端，手机端暂不支持。** 高像素 RAW 连拍合成耗时较长，且需要较大的内存空间。
  - 主窗口标题栏「🔬 超分」按钮打开独立窗口，也可单独运行 `python sr_gui.py`
  - **自动扫描判定**：给一个几百上千张的照片文件夹（RAW+JPG 混放），自动找出连拍组并判定
    ✅ 可超分（默认勾选）/ 🧊 仅降噪（三脚架）/ ❌ 不可（帧数、抖动、内容运动）/ ✔️ 已完成（不重复合成），勾选后批量合成
  - 对齐（平移+旋转+光度校正）→ SR 网格鲁棒融合，RAW 组默认输出 **Linear DNG 母版**——Lightroom 里 Kelvin 色温、相机配置文件、镜头矫正全部可调（Adobe Super Resolution 同款思路），另附 sRGB JPG 预览；完整 EXIF 自动继承（ExifTool，含镜头型号）
  - **直接多选本次连拍**，只分析选中文件；文件夹批量扫描保留为独立入口，高级参数默认收起
  - 默认保留 **2x 无损压缩 DNG 母版 + 2x JPG**，可选择建议保留最好的 1–2 张 RAW；50% 仅为体积参考，不强制缩图或自动删片
  - 已移除外部闭源融合引擎的入口和调用，使用内置合成管线
  - 手持连拍 16-25 张、每帧有自然亚像素位移时，可合成出真实细节超过单帧的超分图
  - 可选依赖：`rawpy`、`opencv-python`、`tifffile`、`piexif`（仅超分功能需要，缺了不影响水印和 EXIF 功能）
  - 算法细节见 [docs/super_res/README.md](super_res/README.md)

- **连拍工作台（浏览器对比选片）**
  - 主窗口标题栏「连拍工作台」按钮：选一个连拍文件夹，自动在浏览器打开本机页面
  - 按 EXIF 拍摄时间自动分组；「双图对比」里 A/B 两个对比位随意换图，支持放大/缩小/复位看细节
  - 挑中的候选可一键「复制候选路径」，回到主窗口继续加水印或交给清糊片/超分处理
  - 换目录或退出程序时自动停掉本机服务、结束待处理的帧

- **自动匹配品牌Logo**
  - 根据相机品牌自动选择对应Logo
  - 支持：Nikon、Canon、Sony、Fuji、Hasselblad、Olympus、OM System、Pentax、Panasonic
  - 可自定义Logo图片

- **八种水印样式 + 无水印纯压缩**
  - `strip` — 白底黑字条形边框（默认，尼康/佳能风格）
  - `transparent` — 半透明水印
  - `border` — 纯色边框
  - `blur` — 模糊边框（取图片边缘模糊，效果自然好看）
  - `art` — 艺术字体（品牌艺术字+拍摄参数叠加照片底部，无边框；默认内置 Montserrat Italic 粗斜体——风格接近相机品牌 LOGO 字样，可换成任意 TTF/OTF 艺术字体）
  - `wordmark` — 官方LOGO（品牌官方LOGO字标图+机型+参数叠加照片底部，无边框；内置 16 品牌透明字标，字标大小/颜色独立可调，未匹配品牌时回退艺术字）
  - `parameter_card` — 取色参数卡（从照片下缘取色，分开显示已有的焦距、光圈、快门和 ISO）
  - `leica_card` — 徕卡参数卡（红色圆标和 LG1056 参数字体可通过本地素材加载）
  - 两种参数卡可在「设置 → 水印模板」切换字段和深浅配色、补充缺失机型的显示文字并保存具名模板。
  - `none` — 无水印(仅压缩)：不加水印，把图片压缩/转换成 JPG 输出到源图旁的子文件夹（默认 `JPEG`），文件名保持原名、源图不动；适合游戏截图、批量减小体积

- **压缩/缩放/目标体积（`none` 样式 + 通用缩放）**
  - **最大边长**：保持原尺寸（默认）/ 8K / 4K / 2K / 自定义像素，只缩不放，**对所有样式生效**（先缩放再画水印，边框比例不变形）；12K 游戏截图缩到 4K 后体积约为原来的 1/9
  - **目标体积 (MB)**：`none` 输出自动调整 JPEG 质量（30-95）使文件不超过目标值，压不到时按质量 30 输出并提示；0=关闭
  - **安全**：源图永不被修改；压缩后反而变大的文件自动跳过；写入采用临时文件+原子替换
  - PNG 内嵌的工作流元数据（ComfyUI/SD）自动存为同名 `.json` 放进输出子文件夹
  - 设置位置：设置窗口 → 总设置 → 输出设置（对应 `水印设置.ini` → `[压缩设置]`）

- **成品保留拍摄参数（默认开）**
  - 带水印的成品保留相机、镜头、光圈、快门、ISO、焦距、拍摄时间等拍摄参数，发图后仍能看到拍摄信息
  - 同时去掉 GPS 定位、内嵌缩略图、MakerNote 和机身/镜头序列号，不泄露位置和设备信息；RAW 显影的成品按显影读到的参数重建 EXIF
  - 仅对带水印的 JPEG/PNG 成品生效；设置 → 总设置 → 输出设置 → 「成品保留拍摄参数」可关

- **自定义边框背景图**
  - 可自由选择一张图片作为水印边框的背景（strip/纯色边框样式生效）
  - 背景图透明度可调（半透明效果，照片边缘透出来更自然）

- **签名字体（内置 8 款开源字体）**
  - 「自定义文字/签名」可以单独选字体，八种水印样式全部生效；默认「跟随全局字体」，和参数文字一致
  - 内置：Montserrat 斜体、Playfair 斜体、马善政楷书、龙藏手写、得意黑、站酷快乐体、文楷 GB2312（霞鹜文楷的 GB2312 子集，因原字体声明了保留字体名而改名）、思源宋体（GB2312 子集）；均为 SIL OFL 1.1，exe 内嵌
  - 字体没收录的字（生僻字、emoji）自动用全局字体补上，不会出现方框
  - 设置 → 总设置 → 签名字体；各样式页顶部的「签名」行也能改。「艺术字体」样式的品牌大字同样可以从内置字体里下拉选择，或填自己的字体文件

- **图形化设置窗口（总设置 / 样式设置 / 水印模板 / 调色 / 分颜色）**
  - **总设置**：签名、签名字体、默认样式、品牌Logo、边框背景图、JPEG质量/采样、输出选项（含保留拍摄参数）、智能样式等全局设置，按用途分为「水印文字与样式 / 边框外观 / 输出设置 / 其他」四组
  - **样式设置**：半透明水印、白条边框、纯色边框、艺术字体各自的参数单独调整
  - **水印模板**：两种参数卡（取色/徕卡）可切换显示字段和深浅配色，补充缺失机型的显示文字，保存成具名模板随时调用
  - **调色**：曝光/对比/高光/阴影/饱和/色温/色调/黑点，加上中间调、自然饱和度和**白色色阶 / 黑色色阶 / 亮度**三个光线滑杆，以及「黑点按图像自动」「高光恢复（仅 RAW）」两个开关；调好可另存具名模板（随个人设置分发），模板+强度作用于整批照片本体，水印与 Logo 不受影响
  - **分颜色**：红 / 橙 / 黄 / 绿 / 浅绿 / 蓝 / 紫 / 洋红 八个色带分别调色相、饱和度、明度，与调色模板一起保存；旧模板里的「橙红 / 绿叶 / 蓝天」三段自动对应到橙 / 绿 / 蓝
  - **快捷入口**：主窗口「调整样式」按钮直达当前勾选样式的参数区；底部输出按钮显示当前输出档（如 `原尺寸 · JPEG 95`），点击直达输出设置——保存的签名和质量立即用于导出
  - 选择窗口点「设置」打开，保存后立即生效；支持**一键恢复默认**（标题栏右侧「恢复默认」链接）
  - 个人设置保存在 `用户设置.ini`，默认值从 `水印设置.ini` 读取

- **实时预览（所见即所得）**
  - **工作台中央实时预览**可切换「全部视图」「单个视图」「原图对比」。只勾选一种样式时自动切换到单个大图。
  - **网格智能布局**：横图上下堆叠、竖图左右并排，画布贴照片形状；按面板实际形状择优行列，拉大缩小窗口自动重排、不溢出不裁切；无水印(仅压缩)不占格子
  - **渐进显示**：每个样式算完立即上屏，重渲染时旧线程自动取消，勾满样式也不卡顿
  - **选片缩略图条**：多选照片后在缩略图条后台加载小图（RAW 读内嵌缩略图），点缩略图切换预览照片，批处理仍用整组选片；选了 RAW 时直接显影预览，预览区注明「RAW 显影：文件名」；所选内容里没有可预览的图片时明确提示「预览暂用示例图」
  - 勾选/取消样式、改品牌 Logo、换照片时即时刷新。未选照片时使用 `水印设置.ini` 中的「默认预览照片」，默认为 `input/demo_photo.jpg`。
  - `input/Sony.JPG`（湖景）和 `input/FUJIFILM.jpg`（玉兰）是 AI 生成的样图，使用模拟的相机型号与曝光参数，供测试品牌识别和水印排版。
  - **按住看原图**：按住按钮临时显示未加水印调色的原图，松手恢复，方便对照
  - **拖动水印**：在「单个视图」拖动半透明或艺术字体水印，或在「文字」页用九宫格定位。位置可跟随整批或仅调整当前照片。
  - **主窗口调色**：右侧「调色」提供光线滑杆与八个色带，可边调边看。整批快捷调色保存为「当前调色」，勾选「调色仅用于当前照片」后改动应用到当前照片。更多参数在「高级调色」。
  - **⛶ 全屏预览**：点预览区右上角「全屏」，全屏大图查看水印效果，◀ ▶ 切换样式，ESC 关闭
  - **设置窗口右侧内嵌网格预览**：勾选的水印样式同步更新 —— 拖动滑杆（边框高度/Logo大小/透明度/字体/背景图…）、改颜色/位置/品牌/签名，各效果同时刷新
  - **滑杆数值可直接输入**：想填多少填多少，不受滑杆范围限制，输入即实时生效
  - 照片和文件夹可直接拖入主窗口

- **支持批量处理**
  - 支持整个文件夹批量处理
  - 支持JPG、PNG、TIFF、BMP格式，RAW 原片可显影出片（见上文「RAW 显影出片」）
  - 完成提示按实际输出统计生成、跳过、失败各多少张，不再"无成品也报成功"

- **智能样式（默认开启）**
  - 横版照片自动用白条边框，**竖版照片自动用模糊边框**（避免白条样式在竖图上过粗难看），方形用半透明
  - 可在设置窗口关闭；关闭后竖版仍用白条时，白条高度按短边计算，比例与横版一致
  - 手动指定 `--style` 时智能样式不生效（尊重你的选择）

- **自动旋转校正**
  - 根据EXIF方向信息自动旋转图片

## 快速开始

### 方式1：直接运行exe（推荐）

1. 启动 v2.5.0 源码或运行同版本 EXE。公开安装包的界面以发布页版本为准。
2. 双击打开工作台，在左栏选照片或文件夹，在右栏选样式、改文字和调色。
3. 通过「导出预览」查看预计张数和保存目录，再点「开始处理」。
   - 单张/多张照片 → 输出到照片所在目录（自动命名）
   - 文件夹 → 输出到其下的 `watermark_output` 文件夹
4. 处理完成后可在同一窗口继续选下一批照片，点「取消」退出。

**快捷方式：拖拽** —— 打开程序后，直接把照片/文件夹**拖到选择窗口上**松手即可（会提示已选数量），调整样式后点「开始处理」；也可以多选后直接拖到 `photo_watermark.exe` 图标上（自动弹样式窗口）。

默认隐藏黑窗口（可在 `水印设置.ini` 中改「显示控制台窗口」），处理完成或出错时用弹窗提示。
普通水印成片遇到同名文件时默认添加编号，开启覆盖设置后会使用原文件名。

### 方式2：命令行运行

```bash
# 处理单张图片
photo_watermark.exe input.jpg

# 处理整个文件夹
photo_watermark.exe ./input/

# 或者用Python运行
python photo_watermark.py input.jpg
```

## 下载

### Windows 便携版

[下载 Windows v1.6.6 便携版（ZIP）](https://github.com/go-farther-and-farther/photo_watermark/releases/download/v1.6.6/photo_watermark-v1.6.6-win64.zip)，解压后运行 EXE，无需安装 Python。新版工作台需要[从源码运行](#源码安装)。

发行包内置的 [ExifTool](https://exiftool.org/) 由 Phil Harvey 开发，采用 Artistic License 1.0 / GPL 双许可。

### 源码安装

```bash
git clone https://github.com/go-farther-and-farther/photo_watermark.git
cd photo_watermark
pip install -r requirements.txt
```

### 安卓版（开发预览）

支持 Android 10 及以上，提供 EXIF 水印、2–9 张拼图、调色、性能档位和 JPG / PNG 批量导出。构建和试用见 [安卓版说明](../android/README.md)。

## 使用方法

### Windows 工作台

1. **选片与对比**。点左栏缩略图切换照片。单图或「原图对比」里用滚轮在指针位置缩放，放大后拖动平移，双击或点「1:1」与「适应」切换显示比例。拖动两侧分隔线可以调整栏宽。
2. **组合边框和文字**。在「样式」勾选「自由组合」，挑选模糊边框、深浅纯色框、白底参数条或无边框。相机型号、拍摄参数、签名各自开关。在「文字」页选文字项，再用九宫格定位。签名可选择字体。
3. **批量复制**。先点要作为来源的照片，再按 Ctrl 或 Shift 选择目标，点击「复制水印和调色到所选」。选择「此照片恢复随整批」可清除当前照片的独立调整。单张调整随当前批次使用。
4. **检查导出**。底栏会显示预计张数，点「导出预览」可以查看各目录分别预计保存多少张。尺寸过小的原片和无水印压缩没有减小体积的文件可能跳过。
5. **调整界面配色**。右上角「配色」可切换五套预设，或自定义窗口背景、面板背景、强调色和照片画布。预览会即时更新，点「保存」后重启仍生效。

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

# 处理整个文件夹（输出到其下的 watermark_output 文件夹）
photo_watermark.exe ./photos/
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
| `-o, --output` | 启动工作台后只选一张照片或一个文件夹时使用的输出路径 | 留空按自动输出规则处理 |
| `-s, --style` | 水印样式：`strip` / `transparent` / `border` / `blur` / `art` / `wordmark` / `parameter_card` / `leica_card` / `none`（无水印仅压缩） | `config.py` 配置 |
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
python modules/sr_process.py --input ./raw_burst/ --output result.tif --scale 2

# 批量：整个文件夹自动按拍摄时间分成多组连拍，逐组合成（GUI 同款逻辑）
python sr_gui.py
```

**默认输出**：不指定输出路径时，成品写在原片所在目录，用本组起止文件名命名
（如 `DSC_0950-DSC_0965_2x.dng` / `.jpg`），在资源管理器里按名称排序时紧邻原片；
默认不再新建 `SR输出/批次` 目录，也不生成对比图。仍可手动选择其他输出位置。

关闭超分窗口的「出 JPG 预览」（CLI 使用 `--no-jpg`）后，RAW 连拍只输出 DNG
母版及其内嵌预览，跳过 JPG 专用锐化与编码；月亮／小主体堆栈也遵守该开关。

**质量排序 TXT**：每组在同前缀位置写一份 `_质量排序.txt`（UTF-8 BOM，记事本直接
可读），控制台同步打印。列出本组**每一张**照片的排名、相对最佳百分比和锐度参考
分，由你决定保留几张；接近的分差视为同档，自动指标不作为自动删片依据。

**第一次使用**：先选同一场景连续拍的 8–16 张照片，用「均衡」试一组；看表格判定，
勾选后合成。DNG 用来继续调色，JPG 用来直接看图或分享；只用 Lightroom 可在高级
调整里关闭 JPG。窗口右侧的「使用提示」可随时打开，更多例子见[使用提示](super_res/使用提示.md)。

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
照片目录改名或复制后，登记表按当前位置解析成品；旧登记同样兼容。当前目录的
成品缺失或损坏仍会重新处理，不会拿旧目录中的另一份成品代替验收。

详细参数与算法说明见 [docs/super_res/README.md](super_res/README.md)。

### 糊片清理（可选工具）

连拍几十张挑最锐的那几张，剩下的糊片直接删掉。三种用法，逻辑完全一样：

**① 主界面按钮**（推荐）：点顶部的「🧹 清糊片」→ 选文件夹 → 「① 扫描出报告」→
看联系表和清单 → 「③ 移入回收站」。窗口里可以调删除线、组间隔、只看某张之后，
还能选要不要连带同名 JPG。

**② 拖到 bat**：把文件夹拖到 `清糊片.bat` 上，它先跑报告、问过你再删。

**③ 命令行**：

```bash
# 只出报告，不删任何文件（默认就是这一步）
py modules\blur_cull.py "D:\Pictures\raw\109_PANA"

# 只看某张之后拍的（按文件名编号，不含该文件）
py modules\blur_cull.py "D:\Pictures\raw\109_PANA" --after P1093278.RW2

# 确认报告后真删（进回收站，可恢复；同名 JPG 一起删）
py modules\blur_cull.py "D:\Pictures\raw\109_PANA" --after P1093278.RW2 --apply
```

不想敲命令就把文件夹拖到 `清糊片.bat` 上：它先跑一遍报告，问过你再删。

判定规则：同一场景的连拍按 EXIF 时间分组（默认 30 秒内、2 张以上算一组），
组内以最锐帧为 100%，**相对锐度 < 80% 判糊**、80–90% 只标"软"不删。单张孤立的
照片没有同场景对照，永不删除。报告与联系表（糊的描红框）落在
`%TEMP%\blur_cull\<文件夹名>\`。

锐度用 **2×2 合并后**的灰度图算 3×3 拉普拉斯方差：夜景高感时全分辨率的拉普拉斯
方差会被噪点抬高（实测同一场景 1/10s 与 1/20s 全分辨率差 80%、4× 降采样后只差 3%），
直接在全分辨率上比会把"噪点最多的那张"误判成最锐。

扫描解码**自动并行**（按 CPU 与剩余内存决定路数，超大帧自动降路防内存打满），
几百张的文件夹扫描比串行快约 4 倍；`--workers` 可手动指定，GUI 不用设置自动生效。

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
| `--workers` | 0 | 解码打分并行数（0=按 CPU 与剩余内存自动；超大帧自动降到 4 路防内存打满） |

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
SIGNATURE_FONT = 'default'      # 签名字体：default=跟随全局字体；montserrat / playfair / mashanzheng / longcang / smileysans / zcool_kuaile / lxgw_wenkai / noto_serif_sc
KEEP_SHOOTING_EXIF = True       # 带水印成品保留拍摄参数（同时去掉定位和机身/镜头序列号）
RAW_RECOVER_HIGHLIGHTS = True   # RAW 高光恢复（仅 RAW 生效）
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
├── photo_watermark.py     # 主程序（源码入口）
├── sr_gui.py              # 超分窗口（主程序「🔬 超分」按钮打开，也可 python sr_gui.py 单独运行）
├── config.py              # 代码默认配置
├── modules/               # 库模块（核心实现都在这里，扁平 import，入口负责把目录加进 sys.path）
│   ├── sr_process.py      #   超分全链路（CLI 可单独跑）
│   ├── sr_moon.py         #   月亮/小主体 ROI 堆栈
│   ├── blur_cull.py       #   糊片清理 CLI（连拍分组 + 相对锐度，糊的移入回收站）
│   ├── blur_gui.py        #   糊片清理窗口
│   ├── exif_viewer.py     #   EXIF 查看窗口（快门数）
│   ├── raw_photo.py       #   单张 RAW 显影（16 位 sRGB，高光恢复 + 显影阶段曝光）
│   ├── signature_fonts.py #   签名字体登记、缺字回退与多字体混排绘制
│   ├── output_exif.py     #   成品 EXIF：保留拍摄参数、去掉定位和序列号；RAW 成品重建 EXIF
│   ├── quick_grade_panel.py #  主窗口快捷调色滑杆
│   ├── preview_viewport.py  #  单图与原图对比的缩放和平移
│   ├── workspace_pane.py    #  工作台侧栏滚动
│   ├── workspace_appearance.py #  工作台预设和自定义配色
│   └── align.py / color_grade.py / compressor.py / exif_reader.py / quad_compare.py / ui_common.py …
├── logos/                  # Logo文件夹
│   ├── nikon_logo.png
│   ├── canon_logo.png
│   ├── sony_logo.png
│   ├── fuji_logo.png
│   ├── hasselblad_logo.jpeg
│   ├── olympus_logo.jpeg
│   ├── pentax_logo.jpeg
│   └── panasonic_logo.jpeg
├── assets/fonts/           # 内置字体：Montserrat、Playfair Display、马善政楷书、龙藏手写、得意黑、站酷快乐体、文楷 GB2312、思源宋体（均 SIL OFL）
├── assets/wordmarks/       # 官方LOGO字标（16品牌透明PNG，wordmark 样式第一行用）
├── tests/                 # 单元测试（py -3 -m pytest -q）
├── docs/                  # 文档
│   ├── TECHNICAL.md       #   技术文档（开发者参考）
│   ├── super_res/         #   超分算法与使用文档
│   └── AUTHORS.md         #   作者与致谢
├── 清糊片.bat             # 糊片清理的拖拽入口（先出报告再问你要不要删）
├── pkg/                   # 打包配置（开发者用）
│   ├── setup.py
│   └── pyproject.toml
├── requirements.txt       # 依赖
├── README.md              # 说明文档
├── LICENSE                # 许可证
└── .gitignore             # Git忽略文件
```

## 依赖

- Python 3.6+（源码运行需要）
- Pillow >= 10.0.0
- exifread >= 3.0.0

## 许可证

MIT License

内置字体均采用 **SIL Open Font License 1.1**，允许随软件再分发：**Montserrat**（艺术字体样式默认，粗斜体接近品牌 LOGO 风格）、**Playfair Display**（备用衬线体，Google Fonts）、**马善政楷书**、**龙藏手写**、**得意黑**、**站酷快乐体**、**文楷 GB2312**（霞鹜文楷的 GB2312 子集，原字体声明了保留字体名，子集按许可改名）、**思源宋体**（GB2312 子集）。后六款的许可证全文见 `android/app/src/main/assets/licenses/fonts/`。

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

## 致谢

感谢 [benbaobaoshigemi](https://github.com/benbaobaoshigemi) 分享水印排版思路和本地徕卡参数卡素材。 [OpenMiLEICAWaterMarkCli](https://github.com/benbaobaoshigemi/OpenMiLEICAWaterMarkCli) · [完整贡献者名单](AUTHORS.md)

**依赖库：**

- [Pillow](https://python-pillow.org/) - Python图像处理库
- [exifread](https://github.com/ianare/exif-py) - EXIF信息读取库

**AI 开发协助：**

- **Codex** - 参与 Windows 和 Android 开发，协助实现取色参数卡与回归测试
- [Claude](https://www.anthropic.com/claude) - 参与本项目早期版本的开发
- [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness) - AI 编程助手，参与 v1.5/v1.6 版本的 Logo 修复、实时预览、设置重构、界面美化等开发
- **ZCode**（GLM 模型驱动） - AI 编程助手，参与 v2.x 版本的超分辨率与月亮堆栈、渲染调色 v4、糊片清理、自动双图对比、DNG 母版、GUI 集成与 exe 打包修复等开发
