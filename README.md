<div align="center">

<img src="docs/images/cover.jpg" alt="照片水印 · Photo Watermark，玉兰取色条和湖畔胶片框成片" width="100%">

<p>自动读取拍摄参数，给一组照片加上边框、日期或签名。选图、调色和导出都在本机完成。</p>

<p><sub>玉兰和湖景为 AI 生成的样图，机型与曝光参数仅用于演示水印排版。</sub></p>

<p>
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases/download/android-v1.12.0/photo-watermark-android-1.12.0.apk"><strong>下载 Android 1.12.0 · APK</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases/download/v2.5.0/photo_watermark-v2.5.0-win64.zip"><strong>下载 Windows v2.5.0 · ZIP</strong></a>
</p>

<p>
  <a href="https://go-farther-and-farther.github.io/photo_watermark/">项目官网</a> &nbsp;·&nbsp;
  <a href="android/README.md">安卓使用指南</a> &nbsp;·&nbsp;
  <a href="#windows-工作台">Windows 工作台</a> &nbsp;·&nbsp;
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases">全部版本</a> &nbsp;·&nbsp;
  QQ 交流群 <strong>960527149</strong>
</p>

</div>

## Android 1.12.0

适用于 **Android 10 及以上**，当前为开发预览版。[查看更新内容与安装包校验值](https://github.com/go-farther-and-farther/photo_watermark/releases/tag/android-v1.12.0)

<p align="center">
  <img src="docs/images/android-styles-1.12.png" width="32%" alt="全部样式，十二款水印可选">
  <img src="docs/images/android-presets.webp" width="32%" alt="全屏调色，同一张照片的十二种预设效果">
  <img src="docs/images/android-batch.webp" width="32%" alt="给五张照片批量添加拍立得边框和签名">
</p>

- **有线导入**　尼康 Z7 已实测通过 USB 有线连接。连接相机后可挑选 JPEG 或 RAW，第一次完整读卡后，再次连接可以只看新拍的照片。
- **选样式**　新增侧题签、日历卡和银幕，共 12 款水印。进入「样式 → 更多 → 编辑主页」，可以把最常用的四款放在手边。
- **保存方案**　在「方案」里把水印和调色一起保存，下一批照片可以直接套用。重新选图默认从原色开始。
- **调颜色**　用自己的照片对比 12 种预设，按住看原图。还可以调曲线、颜色混合和颜色分级。界面有七套配色，换主题不影响照片。
- **存整组**　一次最多选 50 张，统一加签名，逐张预览后批量保存。也可以选 2–9 张拼成一张图。

从源码构建的 **1.13.0** 在「样式 → 更多」里加入票根、蓝图和倒影，共 15 组样式。上方公开下载与截图仍对应 1.12.0。

[看安卓成片与操作步骤](android/README.md#快速上手) · [从源码构建 APK](android/README.md#构建与测试)

## Windows 工作台

[下载 v2.5.0 便携版并查看校验值](https://github.com/go-farther-and-farther/photo_watermark/releases/tag/v2.5.0)。解压 ZIP 后双击 `photo_watermark.exe`，即可使用下图的三栏工作台，支持 RAW 显影与调色、连拍对比选片和 RAW 多帧超分。也可以[从源码运行](#从源码运行)。

[![Windows v2.5.0 工作台截图，中央并排对比原图和调整后照片，右侧为样式设置](docs/images/windows-workbench.webp)](docs/images/windows-workbench.webp)

1. **选片**　拖入照片或文件夹，常用 JPEG、PNG 和相机 RAW 可以一起选。
2. **预览**　切换边框，调整签名和色彩，放大对照原图和调整后的细节。满意的设置可以复制给一批照片。
3. **导出**　先看预计张数和保存目录，再批量出片。成品另存，默认保留常用拍摄参数，省略 GPS 和设备序列号。

<details>
<summary>查看 Windows 成片示例 · 参数条、取色参数卡、模糊边框和品牌字标</summary>

[![程序导出的睡莲、玉兰、昆虫和湖景四种水印效果](docs/images/watermark-gallery.jpg)](docs/images/watermark-gallery.jpg)

Windows v2.5.0 便携版内置八种水印样式。可以显示相机、镜头、焦距、光圈、快门和 ISO，匹配品牌标识，也可以只留边框或加上自己的签名。

</details>

### 从源码运行

Windows 源码比 v2.5.0 便携版多了以下功能。

- 在「样式」中可多选**时间印、侧题签、日历卡、银幕、胶片、取色条、拍立得**，每款单独出图。命令行可用 `--style stamp,sidebar,calendar,cinema,film,palette,instant`。
- 时间印可在单图预览里拖动。「调整样式」可设置颜色、字号和是否显示时分。照片缺少拍摄日期时，在「文字 → 本张拍摄时间」补填，时间印和日历卡都会使用这项设置。补填仅供当前照片出图，不写回原片。
- 在「调色 → 曲线」查看照片的直方图，调整总曲线或红、绿、蓝通道。单击加点，拖动调整，右键删点。曲线可随调色模板保存，也可以只调当前照片。新增电影冷调、复古暖调等九款预设。

使用带 Tkinter 的 Python，项目在 Windows 上用 Python 3.12 测试。

```powershell
git clone https://github.com/go-farther-and-farther/photo_watermark.git
cd photo_watermark
python -m pip install -r requirements.txt
python photo_watermark.py
```

[Windows 操作和命令行手册](docs/USAGE.md) · [连拍合成指南](docs/super_res/使用提示.md) · [Windows 更新日志](docs/CHANGELOG.md) · [开发文档](docs/TECHNICAL.md)

## 反馈与支持

如果它帮你省下了逐张加框的时间，欢迎点右上角的 **Star**，下次处理照片时也方便找回来。遇到问题或想要新的排版，欢迎在 Issue 里说说你用的设备和照片格式。 [提交反馈](https://github.com/go-farther-and-farther/photo_watermark/issues)

项目采用 MIT 许可证。感谢分享排版思路、提供素材和参与开发的贡献者。 [许可证](LICENSE) · [贡献与致谢](docs/USAGE.md#致谢) · [贡献者名单](docs/AUTHORS.md)
