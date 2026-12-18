# 协作约定（给 AI 助手的项目规则）

本文件是项目级的长期约定，开工前先读。详细技术说明见 `devdocs/`。

## 磁盘空间

- **单项任务预计新增占用峰值超过 5 GB，必须先征得用户同意。** 先说明用途、预计峰值、存放路径和清理计划，等用户明确同意后再执行。按整个任务合计，包含下载、解压、模拟器镜像和快照、模型、构建及测试临时文件，不能分批绕过。执行中发现会超出时也要先停下来询问。
- 清理超过 5 GB 的已有文件时，先列出范围、大小和能否恢复，取得用户同意后按清单执行。
- 模拟器优先复用同一台，临时截图关闭快照保存。收尾时检查本次新增的缓存和临时副本，保留用户素材、交付文件和离线构建依赖（尤其是 `android/build/raw-deps/`）。

## 交付边界

### Windows 桌面版

**默认只做到 `.py` 为止**——改代码、跑测试、本地 `git commit`。下面这些**由用户自己执行**，
除非他在当次对话里明确让你做：

- ❌ 不动 `photo_watermark.py` 顶部的 `VERSION`（发版时按需递增）
- ❌ 不跑 PyInstaller、不生成/覆盖 `photo_watermark.exe` / `dist\*`

用户的原话：*"你以后做到 py 就行了，我感觉效果不错就更新版本号 打包到 exe 然后推送 GitHub"*。

需要发版时，把命令列给他就行（见 `devdocs/构建与发布.md`，`build_release.ps1`
会自动读 `VERSION` 并生成带版本号的 exe）：

```bash
# 1. 升版本号：photo_watermark.py 顶部 VERSION
# 2. 打包（默认只生成 dist\photo_watermark_<版本>.exe；要根目录固定名加 -RootSync）
powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1 -Python "C:\Users\LQL\AppData\Local\Programs\Python\Python312\python.exe"
# 3. 发布（把下方占位符换成本次版本号与说明）
git push origin main
git tag -a "<版本>" -m "<版本及说明>" && git push origin "<版本>"
```

### 安卓版

- 安卓功能、界面改动和修复默认交付**可安装的调试 APK**，供用户在 vivo X100 Pro 上验证。
- 递增安卓 `versionCode` 和 `versionName`，使用同一调试签名，核对版本和签名后把 APK 放在 `android/output/`，汇报时附上下载链接。
- 桌面版和安卓版均只做本地提交。推送、打 tag 或创建 Release 需用户当次明确授权。

## 代码与测试

- 解释器：`py -3`（系统 Python 3.12，装了 rawpy/cv2/tifffile/piexif；仓库 `.venv` 里没有 rawpy）
- 提交前跑全量：`py -3 -m pytest -q`（GUI 项建议用独立桌面跑，
  见 `分析输出/后台全量测试.py`）
- 注释、docstring、提交信息一律中文；提交信息写清"改了什么 + 为什么 + 实测数据"
- 新功能配单测，放在 `tests/`，用合成数据，不依赖真实 RAW

## 安卓界面改动：先出预览图

- 用户手机是 vivo X100 Pro，屏幕 2800×1260（竖屏 1260×2800，20:9）。界面改动先按这个分辨率
  出预览图。无论改动大小，都由助手自行生成并检查预览图，发现问题后修正并继续实现，无需等待用户确认。
- 这台电脑没有接手机，真机效果一律由用户验证，汇报时要写明哪些没验证
- 安卓调色功能的进度、已定方案和待办见 `devdocs/2026-12-02_安卓0.8.0调色交接.md`

## 先查现成工具，别重复造轮子

- **月亮 / 小主体（超分、堆栈、锐度度量）动手前先读 `devdocs/月面锐度度量.md`**：
  度量口径、已知坑（交点搜索窗、中文路径、warpAffine 求逆、2x 尺度）、以及每批素材的存档结论。
- 已有实现，直接 import，缺什么补什么，不要另写平行脚本（库模块都在 `modules/` 下，
  源码运行时由入口 `photo_watermark.py` / `sr_gui.py` 顶部的 sys.path 引导加载）：
  `modules/sr_moon.py`（`detect_bright_subject` / `estimate_psf_sigma` / `select_lucky` / `fuse_rois` /
  `wavelet_sharpen`）、`modules/sr_process.py`（全链路）、`devtests/moon_metrics.py`（ESF/σ/噪声测量）、
  `devtests/sr_resolution.py`。
- 每批素材的数字和结论在该批 `说明.md`（`Pictures\raw\SR输出\<批次>\`）。**拿它当基线，别重新推一遍。**

## 处理用户照片时的安全线

- **未成组的散照/独立画面一律不删**：即使已有超分成品，散照每一张都是独立画面，
  只能由用户本人决定删除；助手不得自动清理。
- 删除一律走**回收站**（`blur_cull.delete_files(recycle=True)`），不做永久删除
- 大批量删除前先 dry-run 打印清单和总大小
- 只读分析可以随便做；**写/删用户素材前，先确认路径是绝对路径且确实存在**
