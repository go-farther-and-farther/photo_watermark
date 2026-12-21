<div align="center">

<img src="docs/images/cover.jpg" alt="照片水印 Photo Watermark，玉兰取色条和湖畔胶片框成片" width="100%">

<p><strong>读出拍摄参数，选好边框和签名，给整组照片一次出图。</strong><br>免费开源，照片在本机处理，成品另存。</p>

<p>
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases/download/v2.5.0/photo_watermark-v2.5.0-win64.zip"><strong>下载 Windows v2.5.0 · ZIP</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases/download/android-v1.12.0/photo-watermark-android-1.12.0.apk"><strong>下载 Android 1.12.0 · APK</strong></a>
</p>

<p>
  <a href="https://go-farther-and-farther.github.io/photo_watermark/">在线对比水印效果</a> &nbsp;·&nbsp;
  <a href="#windows-工作台">电脑加水印</a> &nbsp;·&nbsp;
  <a href="#连拍选片与合成">连拍合成</a> &nbsp;·&nbsp;
  <a href="#android-1120">手机出图</a> &nbsp;·&nbsp;
  <a href="#从源码运行">从源码运行</a> &nbsp;·&nbsp;
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases">全部版本</a>
</p>

<sub>封面的玉兰和湖景为 AI 样图，机型和曝光参数仅作演示。</sub>

</div>

## 第一次使用

| 设备 | 怎样打开 | 成片默认位置 |
| --- | --- | --- |
| [Windows 64 位便携版](https://github.com/go-farther-and-farther/photo_watermark/releases/tag/v2.5.0) | 把 ZIP 完整解压，双击 `photo_watermark.exe`，无需安装 Python | 选文件保存在原图旁，选文件夹保存在其中的 `watermark_output` |
| [Android 10 及以上预览版](https://github.com/go-farther-and-farther/photo_watermark/releases/tag/android-v1.12.0) | 在手机上打开 APK，按提示安装 | 系统相册里的「照片水印」 |

建议先试一张相机原片。截图或聊天软件压缩过的图片可能缺少 EXIF，机型、快门等信息会显示不全。

## Windows 工作台

1. **选图**　拖入一张照片，或点左侧「选择文件夹」导入整组。JPEG、PNG 和相机 RAW 可以一起选。
2. **试样式**　右侧「样式」先勾选「白底条形」，在「文字」里填签名。用「原图对比」检查色调和细节。
3. **导出**　点「导出预览」确认张数和保存目录，再点「开始处理」。勾选多款样式时，每款单独出图。

> **批量处理提示**　点缩略图可以切换预览。「开始处理」会导出整批照片。只想处理几张时，在「选择照片」里只导入需要的文件。

[![Windows v2.5.0 工作台，左侧选片、中间原图对比、右侧样式设置](docs/images/windows-workbench.webp)](docs/images/windows-workbench.webp)

<details>
<summary>查看 Windows 成片示例 · 参数条、取色参数卡、模糊边框和品牌字标</summary>

[![程序导出的睡莲、玉兰、昆虫和湖景四种水印效果](docs/images/watermark-gallery.jpg)](docs/images/watermark-gallery.jpg)

Windows v2.5.0 便携版内置八种水印样式。可以显示相机、镜头、焦距、光圈、快门和 ISO，匹配品牌标识，也可以只留边框或加上自己的签名。

</details>

[Windows 操作与命令行手册](docs/USAGE.md) · [更新日志](docs/CHANGELOG.md)

## 连拍选片与合成

Windows 顶部有两个连拍入口，按目标选择。

| 想做什么 | 打开哪里 |
| --- | --- |
| 对比表情、对焦，挑出最好的一张 | 「连拍工作台」在本机浏览器中并排查看照片 |
| 把同一场景的多张照片合成一张，降低噪点或增加细节 | v2.5.0 点「超分」，当前源码点「超分合成」 |

**第一次合成**　点「选择照片…」，选同一场景连续拍摄的 4–16 张 RAW。用「自动推荐」和「均衡」，分析结束后核对勾选和保存位置，点「② 合成选中组」。成品默认在原图旁，DNG 母版可以继续调色。

要处理多组连拍，点「选择文件夹…」再点「① 分析当前输入」。[查看倍率选择、跳过原因和断点续跑](docs/super_res/使用提示.md)

## Android 1.12.0

1. **选图**　点「从相册选择」，一次最多选 50 张。相机原片也可以从「文件 / RAW」打开。
2. **试样式**　在「样式 → 更多」里选一款水印，点「文字」填签名。「调色」里可以用当前照片对比 12 种预设，按住「原图」看变化。
3. **保存**　点右上角「保存」。常用的水印和调色可以一起存进「方案」，下次选好照片直接套用。

<p align="center">
  <img src="docs/images/android-styles-1.12.png" width="32%" alt="全部样式，十二款水印可选">
  <img src="docs/images/android-presets.webp" width="32%" alt="全屏调色，同一张照片的十二种预设效果">
  <img src="docs/images/android-batch.webp" width="32%" alt="给五张照片批量添加拍立得边框和签名">
</p>

- **自定义主页**　在「样式 → 更多 → 编辑主页」把 12 款水印中常用的四款放在手边。
- **有线导入**　尼康 Z7 已实测通过 USB 挑选 JPEG 或 RAW，第一次完整读卡后可只看新拍的照片。
- **拼图**　选择 2–9 张照片拼成一张，适合把一组作品发在一起。

[安卓使用指南](android/README.md#快速上手) · [从源码构建 APK](android/README.md#构建与测试)

## 从源码运行

**以下改动只在当前源码中提供。** 顶部的安装包和截图分别对应 Windows v2.5.0 与 Android 1.12.0。

- **Windows 选片与合成**　用 `Ctrl + O` 选图，`Ctrl + Shift + O` 选文件夹。左侧按住 Ctrl 或 Shift 多选至少 4 张同场景连拍，点「合成所选连拍」，直接分析这几张。RAW 合成改进了细纹伪色、暗部噪点和高光边缘的处理。
- **Windows 水印与调色**　新增时间印、侧题签、日历卡、银幕、胶片、取色条和拍立得。可拖动时间印，缺少日期时在「文字 → 本张拍摄时间」补填。调色增加总曲线、红绿蓝通道曲线和九款预设。
- **Android 1.13.0**　在「样式 → 更多」加入票根、蓝图和倒影，共 15 组样式。

<details>
<summary>查看 Windows 源码版的启动界面和连拍分组</summary>

工作台启动时用示例照片预览。导入后，左侧的三步提示会换成照片缩略图。

[![源码版启动界面，左侧三步导引，右侧水印样式](docs/images/windows-source-start.png)](docs/images/windows-source-start.png)

下图用模拟分组演示「只选推荐」和「清空勾选」。点「运行日志」可查看分析和合成过程。

[![源码版超分合成窗口，勾选了两组推荐连拍，另有一组主体在移动](docs/images/windows-source-burst.png)](docs/images/windows-source-burst.png)

</details>

Windows 推荐使用带 Tkinter 的 Python 3.12。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/go-farther-and-farther/photo_watermark.git
cd photo_watermark
py -3.12 -m pip install -r requirements.txt
py -3.12 photo_watermark.py
```

也可以用 `py -3.12 sr_gui.py` 直接打开连拍合成，或在命令行用 `--style stamp,sidebar,calendar,cinema,film,palette,instant` 选择新增样式。[开发文档](docs/TECHNICAL.md)

## 反馈与支持

[提交问题或建议](https://github.com/go-farther-and-farther/photo_watermark/issues) · QQ 交流群 **960527149**。反馈时请附上系统、软件版本、照片格式和复现步骤。

项目采用 [MIT 许可证](LICENSE)。感谢分享排版思路、提供素材和参与开发的贡献者。[贡献与致谢](docs/USAGE.md#致谢) · [贡献者名单](docs/AUTHORS.md)
