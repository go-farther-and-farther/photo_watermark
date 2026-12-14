<div align="center">

<img src="docs/images/cover.jpg" alt="照片水印 Photo Watermark，封面展示带 Nikon Z7 拍摄参数的睡莲照片" width="100%">

<h1>照片水印 · Photo Watermark</h1>

<p>自动读取拍摄参数，给照片加边框和签名。选图、预览、批量出片，整个过程都在本机完成。</p>

<p>QQ 交流群 <strong>960527149</strong></p>

<p>
  <a href="https://github.com/go-farther-and-farther/photo_watermark/releases/latest"><strong>下载 Windows 版</strong></a>
  &nbsp;·&nbsp;
  <a href="android/README.md"><strong>Android 开发预览</strong></a>
  &nbsp;·&nbsp;
  <a href="#效果预览"><strong>看成片</strong></a>
</p>

</div>

## 效果预览

[![程序实际生成的四种水印效果：睡莲白底参数条、玉兰取色参数卡、昆虫模糊边框、林间小路品牌字标](docs/images/watermark-gallery.jpg)](docs/images/watermark-gallery.jpg)

Windows 源码版内置八种水印样式。可以显示相机、镜头、焦距、光圈、快门和 ISO，匹配品牌标识，也可以只留边框或加上自己的签名。

## 选一个版本

| 平台 | 适合用来做什么 | 获取方式 |
| --- | --- | --- |
| **Windows** | 批量加水印、RAW 显影与调色、连拍对比选片、RAW 多帧超分 | [公开便携版（ZIP）](https://github.com/go-farther-and-farther/photo_watermark/releases/latest) · [从源码运行](#从源码运行) |
| **Android 10+** | 手机加水印、2–9 张拼图、曲线调色和批量导出 | [开发预览与 APK 构建说明](android/README.md) |

当前 Windows 源码是 **v2.5.0**，下图展示该版本的工作台。GitHub 公开发布页目前提供 **v1.6.6**，解压 ZIP 后双击 EXE 即可试用基础水印功能。体验下图的工作台可从源码运行。

## Windows 工作台

[![Windows v2.5.0 工作台截图，中央并排对比原图和调整后照片，右侧为样式设置](docs/images/windows-workbench.webp)](docs/images/windows-workbench.webp)

1. **选片**。拖入照片或文件夹，常用 JPEG、PNG 和相机 RAW 可以一起选。
2. **预览**。切换边框，调整签名和色彩，放大对照原图和调整后的细节。满意的设置可以复制给一批照片。
3. **导出**。先看预计张数和保存目录，再批量出片。成品另存，带水印的成片默认保留常用拍摄参数，省略 GPS 和设备序列号。

### 从源码运行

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
