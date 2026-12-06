# 拜耳 RAW 直融与多帧合成重设计规格书

- **日期**：2026-12-07
- **目标平台**：Windows 桌面端（`sr_gui.py` + `modules/sr_bayer.py` + `modules/sr_process.py` + `modules/sr_suggest.py` + `modules/sr_profiles.py`）
- **核心面向机型与场景**：无硬件像素位移（Pixel Shift）的高像素无低通机身（如 Nikon Z7 / Z7 II 4575 万像素、Z6 2450 万像素、松下 G100 等）手持与三脚架多帧 RAW 合成

---

## 1. 背景与现存痛点

1. **单帧先解拜耳 + 双三次插值平均导致“慢、占内存、纹理变肉”**
   - 现有 `sr_process.read_raw_camera_linear()` 对每一帧先调用 `LibRaw AHD` 解拜耳生成 3 通道 `uint16` RGB（每帧 75% 颜色值来自单帧插值猜测，Z7 单帧缓存 274 MB，16 帧约 4.4 GB），再在 `2x` 网格上做 `cv2.remap(..., INTER_CUBIC)` 加权平均。
   - 实测 `Z6` 16 帧合成耗时 169.6 秒，且未锐化线性 DNG 母版的建筑局部纹理能量降至最佳单帧的 **92%**（先猜色再平滑插值等效低通滤波），同时单帧解拜耳残留的摩尔纹无法像真摇摇乐那样通过多帧真 R/G/B 采样彻底抵消。
   - 选 `1x` 母版时仍固定先跑 `2x`（Z7 为 1.83 亿像素）再下采样回 `1x`，白白消耗约 4 倍计算量。
2. **模式概念重叠、三脚架/少帧连拍定位不清**
   - 界面同时暴露「性能/均衡/质量」计算档位、「母版倍率 1.0–2.0」与隐藏的「内部放大倍率 2」，用户难以直观对应尼康摇摇乐的「4/8 张原像素去伪色净彩」与「16 张 4 倍像素超分」两类清晰用途。
3. **自动筛片存在两类漏检与一类崩溃**
   - **漏放接片/换构图**：默认分组间隔 `2.0s` 过宽，且 `sr_suggest.py` 忽略了 `cv2.phaseCorrelate` 的置信度 `response`（实测横向接片组 `DSC_2292-DSC_2300` 单向平移 109% 画幅、`response=0.01`，换构图组 `DSC_3684-DSC_3687` 间隔 `1.76s`、`response=0.00`，均被误判为 `ok`）。
   - **漏放拍动物/焦点主体持续运动**：仅检查全图平均变化 `>15%`。实测长焦拍动物组（`DSC_0715`、`DSC_0761`）背景静止占 90%+，全图平均变化仅 `3.9%` 而被放行，但焦点清晰块跨帧持续变化高达 `43.6%–55.1%`，合成必糊。
   - **未捕获不支持的 RAW 压缩格式**：遇到尼康高效率压缩（HE / HE* TicoRAW）`.NEF` 时，`rawpy` 抛出 `LibRawFileUnsupportedError` 直接中断整批目录扫描。

---

## 2. 设计目标与边界

- **核心收益**：
  1. 新增 `modules/sr_bayer.py` 实现**引导式拜耳核回归直融（Guided Bayer Kernel Regression）**，跳过多帧单张解拜耳与 `INTER_CUBIC` 低通，单帧缓存体积降 **67%**（45MP 单帧 274 MB → 91 MB），`1x` 模式直接在原生网格重建。
  2. 对标尼康 `.NEFX`：**Linear DNG 母版保持 100% 纯净相机线性重建**（零锐化/反卷积振铃伪影，白平衡直接由传感器原生 `camera_whitebalance` 精确写入 `AsShotNeutral`，消除旧版 `_undo_daylight_bake` 的约 4% 蓝通道偏差）；光学 RL 反卷积仅用于可选的直出 JPG 预览。
  3. 重构为清晰的**「自动推荐 / 1x 原像素净彩 / 1.5x 折中超分 / 2x 满血超分」**模式体系。
  4. 纯算法自动拦截**接片扫景、换构图、拍动物（焦点主体持续运动）**及不支持的压缩 RAW，全程无需人工目检或上传图像。
- **工程约束**：
  - 严格仅依赖现有打包白名单库：`numpy`、`cv2`、`rawpy`、`tifffile`、`exifread`（**禁止引入 `scipy`、`torch`、`numba`**，与 `photo_watermark.spec` 的 `excludes` 保持一致）。
  - 保持现有归档清单（`sr_archive.py`）、断点续跑登记（`.sr_done.json`）、月亮/小主体 ROI 堆栈（`sr_moon.py`）与三通道兜底管线（JPG/TIFF/X-Trans/Linear DNG 输入）兼容。
  - 默认只交付源码与单测，不修改 `VERSION`，不重打 `exe`（遵循 `AGENTS.md`）。

---

## 3. 合成模式重构与自动推荐

### 3.1 模式定义（`modules/sr_profiles.py` & `sr_gui.py`）

将主界面的模式选择收拢为 `mode ∈ {'auto', '1x', '1.5x', '2x'}`：

| 模式键值 | 界面名称 | 目标倍率 `scale` | 默认最多用帧 `max_frames` | 适用条件与预期收益 |
|---|---|---:|---:|---|
| `'auto'` | `自动推荐（默认）` | 按组实测选定 | 随推荐档位 | 扫描阶段根据可用帧数与二维亚像素相位覆盖度自动选 `1x` / `1.5x` / `2x` |
| `'1x'` | `1x 原像素净彩` | `1.0` | `12` | 4–12 张手持微抖或三脚架连拍；**直接在 1x 网格拜耳直融**，消除无低通摩尔纹/伪色，暗部信噪比提升 1.5–2 档，母版保持原生像素（Z7 为 4575 万） |
| `'1.5x'` | `1.5x 折中超分` | `1.5` | `14` | 8–16 张手持微移；**直接在 1.5x 网格拜耳重建**（Z7 约 1.03 亿像素），兼顾细节增益与母版体积 |
| `'2x'` | `2x 满血超分` | `2.0` | `16` | 10–16+ 张且亚像素相位分布均匀；**2x 网格拜耳窄核重建**（Z7 约 1.83 亿像素） |

> 向后兼容：`sr_profiles.profile_kwargs()` 保留原函数签名与 `'性能'/'均衡'/'质量'` 别名以兼容旧 CLI/测试，新增 `mode_kwargs(mode)` 服务新版模式系统；`process(..., scale=...)` 支持浮点倍率 `1.0 / 1.5 / 2.0` 原生网格直出。

### 3.2 扫描推荐判据（`modules/sr_suggest.py`）

通过防误合闸门（见第 5 节）后，统计有效静止帧数 $N_{\text{still}}$ 与二维亚像素相位覆盖度：
- 将各帧中心位移的小数部分 $(dx - \text{round}(dx), dy - \text{round}(dy)) \in [-0.5, 0.5)^2$ 投射到 $2\times 2$ 亚像素象限，统计命中的象限数 $Q \in \{1, 2, 3, 4\}$ 及两两最大亚像素距离 `spread`：
  1. $N_{\text{still}} \ge 10$ 且 `spread >= 0.45` 且 $Q \ge 3$ → 推荐 `'2x'`（状态标签 `ok_2x`，界面显示 `🔬 推荐 2x 超分`）；
  2. $N_{\text{still}} \ge 8$ 且 `spread >= 0.35` 且 $Q \ge 2$ → 推荐 `'1.5x'`（状态标签 `ok_1_5x`，界面显示 `📐 推荐 1.5x 超分`）；
  3. $N_{\text{still}} \ge 4$（含三脚架 `spread < 0.35` 或 4–7 张短连拍） → 推荐 `'1x'`（状态标签 `ok_1x`，界面显示 `✨ 推荐 1x 净彩`，不再标为贬义的“仅降噪”）。
  *(注：`Verdict` 新增字段 `recommended_scale: float`（`1.0 / 1.5 / 2.0`），`status` 对所有可合成组保持 `'ok'` 或兼容旧枚举，由 `recommended_scale` 驱动 `auto` 模式选档与表格徽章显示，确保旧调用方判 `v.status in ('ok', 'denoise_only')` 不破坏。)*

---

## 4. 拜耳 RAW 直融核心架构（`modules/sr_bayer.py`）

### 4.1 模块职责与接口

新建 `modules/sr_bayer.py`，对外暴露四个核心纯函数/入口，不耦合 GUI：

```python
def probe_bayer_raw(raw_path) -> bool:
    """判定是否为标准 2x2 平面拜耳 RAW（排除 JPG/TIFF、X-Trans 6x6、Foveon、LinearRaw DNG）。"""

def read_bayer_frame(raw_path) -> dict:
    """读取单帧原生拜耳马赛克并完成逐通道黑/白电平线性归一化与 EXIF 旋转对齐。
    返回:
      {
        'mosaic': np.ndarray (H, W) uint16,      # [0, 65535] 相机原生线性域（未乘白平衡）
        'cfa_rgb': np.ndarray (2, 2) uint8,      # 旋转对齐后 (y%2, x%2) 对应的 RGB 通道号 {0:R, 1:G, 2:B}
        'cam_mul': tuple[float, float, float],   # (r_mul, g_mul, b_mul) 供 AsShotNeutral 计算
        'as_shot_neutral': list[float],          # [g_mul/r_mul, 1.0, g_mul/b_mul]
      }
    """

def build_reference_guide(raw_path, target_cfa_norm) -> np.ndarray:
    """仅对单张参考帧做一次高质量 AHD 解拜耳，并按同帧拜耳各通道中位数严格对齐到 mosaic 线性量纲，
    返回 (H, W, 3) uint16 作为防重影裁判与稀疏覆盖兜底底图。"""

def reconstruct_bayer(raw_files, warps, proj, fields, usable, ref_idx,
                      gains_u, biases_u, w_us, wexp_active,
                      crop_xywh, scale: float, use_deghost: bool = True,
                      tile: int = 512, workers: int = 0,
                      bayer_frames: list | None = None) -> np.ndarray:
    """在目标网格 (round(crop_h*scale), round(crop_w*scale), 3) 上执行分块两阶段引导式拜耳核回归，
    返回 float32 [0, 1] 相机原生线性 RGB。"""
```

### 4.2 传感器裁剪、奇偶尺寸与 EXIF 旋转相位一致性

这是防止全图红绿错位或 0.5px 色散的关键约束：
1. 从 `raw.raw_image_visible`（形状 `(H_v, W_v)`）与 `raw.raw_colors_visible` 读取可见区。若 `H_v` 或 `W_v` 为奇数，裁掉末尾 1 行/列使其保持偶数 `(H_e, W_e)`，保证 `2×2` 周期完整。
2. 逐 CFA 原始通道 $c \in \{0, 1, 2, 3\}$ 扣减 `black_level_per_channel[c]`，除以有效满井跨度 `white_c - black_c`（优先取 `camera_white_level_per_channel[c]`，缺省取 `raw.white_level`）；若 `G2` 与 `G1` 存在非零白平衡比差异（`abs(cam_mul[3] - cam_mul[1]) > 1e-4`），将 `G2` 乘以 `cam_mul[3] / cam_mul[1]` 均衡到 `G1`；裁剪到 `[0, 1]` 后量化为 `uint16`（`0..65535`）。
3. 将 `raw_colors_visible[:2, :2]` 通过 `raw.color_desc`（如 `b'RGBG'`）映射为 RGB 索引矩阵 `cfa0`（值域 `{0, 1, 2}`）。
4. 按 `raw.sizes.flip` 对 `mosaic` 与 `cfa0` **同步执行完全相同的 `np.rot90`**：
   - `flip == 0`：不旋转；
   - `flip == 3`：`k = 2`（180°）；
   - `flip == 5`：`k = 1`（逆时针 90°）；
   - `flip == 6`：`k = 3`（顺时针 90°）。
   因为 `(H_e, W_e)` 均为偶数，旋转后任意正立像素 `(y, x)` 的真实颜色通道严格等于 `cfa_rgb[y & 1, x & 1]`，且尺寸与 `raw.postprocess()` 正立图逐像素一致。

### 4.3 两阶段引导式拜耳核回归与防彩虹鬼影（Tile 内计算流）

对目标网格分块 `(ty:ty+th, tx:tx+tw)`，目标像素 `(X, Y)` 对应参考帧正立 1x 场景坐标：
$$s_x = \frac{X + 0.5}{\text{scale}} - 0.5 + \text{crop\_x0}, \quad s_y = \frac{Y + 0.5}{\text{scale}} - 0.5 + \text{crop\_y0}$$

每帧 $i \in \text{usable}$ 经全局变换 $P_i$ 与可选局部视差场 $F_i$ 映射到该帧正立 1x 传感器坐标 $(m_x, m_y)$，其 `mosaic` 按 `(py, px) ∈ {(0,0),(0,1),(1,0),(1,1)}` 拆分为 4 张无插值子平面 $S_{i, py, px}$（尺寸 `(H/2, W/2)`，对应传感器坐标 $x = 2u + px, y = 2v + py$）：

1. **参考底图与低频结构防鬼影权重 $w_{\text{motion}, i}$**：
   - 将单帧参考引导图 $I_{\text{ref}}$ 双三次重采样到当前目标分块得到 $R_{\text{tile}}$（形状 `(th, tw, 3)`）。
   - 为避免把真实的亚像素高频细节和摩尔纹消除误判成运动，运动检测在**低频结构域**进行：对帧 $i$ 的 4 个子平面合并成半尺寸快速亮度图（`(G1+G2)/2` 及 `R, B`），做 $\sigma = 1.2$（半尺寸单位，等效全尺寸 `2.4px`）高斯平滑后重采样到目标块，经 `gains_u[i], biases_u[i]` 光度校正后与平滑后的参考块求三通道相对结构残差：
     $$r_i = \frac{\max_c |\tilde{I}_i^{(c)} - \tilde{I}_{\text{ref}}^{(c)}|}{\tau_0 + 0.12 \cdot |\nabla \tilde{I}_{\text{ref}}| + 0.06 \cdot \tilde{I}_{\text{ref}}}$$
     其中 $\tau_0$ 取帧噪声底（默认线性域 `0.008`，约 520/65535）。运动权重为平滑 Cauchy 衰减：
     $$w_{\text{motion}, i} = \frac{1}{(1 + (r_i / 1.5)^2)^2}$$
   - 树叶晃动、行人移动（尺度 $\ge 3\text{ px}$）处 $r_i \gg 1.5 \Rightarrow w_{\text{motion}, i} \to 0$；静态细密百叶窗/织物摩尔纹（尺度 $1\text{–}2\text{ px}$，低频均值一致）处 $r_i \approx 0 \Rightarrow w_{\text{motion}, i} \approx 1$，**既彻底消除摩尔纹，又杜绝彩色马赛克鬼影**。

2. **第一阶段：绿色通道骨干重建 $\hat{G}$**：
   - 对每帧的两个绿色子平面 $(py, px) \in \mathcal{P}_G$，子网格浮点坐标 $u_f = (m_x - px)/2,\; v_f = (m_y - py)/2$，取周围 $2\times 2$ 真实感光点 $(u_0 + a, v_0 + b)$（$a, b \in \{0, 1\}$），到目标点的 1x 传感器物理距离平方为：
     $$d^2 = (2(u_f - (u_0 + a)))^2 + (2(v_f - (v_0 + b)))^2$$
   - 空间核权重 $w_s = \exp(-d^2 / (2\sigma_G^2))$，其中 `1x` 模式取 $\sigma_G = 0.42\text{ px}$，`1.5x / 2x` 模式取 $\sigma_G = 0.36\text{ px}$。
   - 乘上帧综合权重 $w_{\text{total}, i} = w_{\text{motion}, i} \cdot w_{\text{frame}, i} \cdot w_{\text{exp}, i}$ 累加得到多帧绿通道估计 $\hat{G}_{\text{raw}}$ 与有效近距命中权重和 $W_G^{\text{near}}$（仅统计 $d \le 0.75\text{ px}$ 的真实近距观测）。
   - 按覆盖度软融合底图：$\alpha_G = \text{clip}(W_G^{\text{near}} / 0.6, 0, 1)$，$\hat{G} = \alpha_G \hat{G}_{\text{raw}} + (1 - \alpha_G) R_{\text{tile}, G}$。

3. **第二阶段：红/蓝通道直融 + 多帧 $\hat{G}$ 引导色差兜底**（分块带 `halo = 6` 目标像素外扩边以供邻域采样，写回时裁取核心 `th × tw`）：
   - 对 $c \in \{R, B\}$ 各自对应的单一子平面 $(py, px)$，取周围 $2\times 2$ 真实感光点 $(u_0+a, v_0+b)$，其相对当前映射点 $(m_x, m_y)$ 的 1x 传感器偏移为 $\Delta m_x = 2(u_0+a)+px - m_x,\; \Delta m_y = 2(v_0+b)+py - m_y \in (-2, 2)$，距离平方 $d^2 = \Delta m_x^2 + \Delta m_y^2$：
     - **近距真值直融项**（窄核 $\sigma_{\text{direct}} = 0.45\text{ px}$）：当某帧真实红/蓝像素直接落在目标点附近（$d \le 0.65\text{ px}$）时，直接采信其光度校正后的物理测量值 $V_i$，实现尼康摇摇乐式的独立真 R/G/B 采样；
     - **多帧 $\hat{G}$ 引导色差项**（宽核 $\sigma_{\text{chroma}} = 0.80\text{ px}$）：该感光点在目标网格外扩块 $\hat{G}_{\text{pad}}$ 上的同场景坐标为 $(X + \text{scale}\cdot\Delta m_x,\; Y + \text{scale}\cdot\Delta m_y)$（偏移不超过 `4px`，严格落在 `halo=6` 内），双线性采样得 $\hat{G}_{\text{sample}}$，构造无伪色残差 $V_i - \hat{G}_{\text{sample}} + \hat{G}(Y, X)$。
   - 融合策略：近距有效权重和 $W_c^{\text{near}}$ 充足处直接采用窄核直融值；4–6 张短连拍或三脚架零位移导致某像素缺直接 R/B 命中时，平滑过渡到多帧 $\hat{G}$ 引导色差项；在运动去鬼影区域（$\sum w_{\text{motion}, i}$ 低）平滑回退到 $R_{\text{tile}, c}$。**全图零破洞、零拉链伪影、零彩虹鬼影。**

---

## 5. 纯代码自动筛片闸门升级（`modules/sr_suggest.py` & `modules/sr_process.py`）

基于 `_test_bursts` 25 组真实素材的数值标定，新增三道前置防误合规则与一道格式异常保护：

1. **快门感知连拍分组间隔（`scan_photos`）**：
   - 读取每张照片的 `DateTimeOriginal + SubSecTime` 的同时顺手读取 `EXIF ExposureTime`（开销为零，同一次文件头解析）。
   - 当调用方使用默认自动间隔（`gap=None` 或默认模式）时，相邻两帧允许的最大同组间隔为：
     $$\Delta t_{\max} = \max(0.65\text{ s},\; 2.5 \times t_{\text{exp}})$$
     （普通高速/低速连拍帧间隔 `0.10–0.30s` 稳定归组；`1/4s` 慢门夜景连拍间隔 `0.42s` 正常归组；相隔 `1.5s+` 的重拍或手动接片自动拆开。GUI 高级设置中手填 `组内最大间隔` 时以用户填写值为准；用户通过「选择照片…」手动框选的一批照片仍允许已抽帧精简过的旧组合成。）

2. **相位相关置信度与单向接片扫景闸门（`_judge_sample` & `reconstruct`）**：
   - **失配帧剔除**：`estimate_shift` 返回的 `response < 0.22` 时，判定该帧与参考帧构图失配（换构图或严重模糊），直接剔除（修复此前 `response=0.00~0.18` 仍按 FFT 卷绕假峰值算位移的漏洞）。
   - **接片扫景拦截**：对组内时间序抽样帧计算相邻步进位移 $(dx_k, dy_k)$，记净位移 $L_{\text{net}} = \|\sum (dx_k, dy_k)\|$、总路程 $L_{\text{path}} = \sum \|(dx_k, dy_k)\|$。若：
     $$\frac{L_{\text{net}}}{W_{\text{full}}} > 0.05 \quad \text{且} \quad \frac{L_{\text{net}}}{L_{\text{path}}} > 0.80$$
     直接判定整组 `status = 'no'`，原因：`f"疑似接片或单向摇摄扫景（单向平移占画幅 {net_pct:.0f}%），不适合超分合成"`。

3. **焦点主体持续运动闸门——拦截拍动物/飞鸟（`_judge_sample` & `reconstruct`）**：
   - 将对齐并做中位亮度归一后的半尺寸残差图 `GaussianBlur(|ali - ref_g|, 1.5) > 0.055` 划分为 `8×6` 网格（48 块），同时按参考帧高频能量取前 25% 最锐分块作为 `focus_tiles`（焦点主体区）。
   - 统计每块跨所有可用非参考帧的平均变化率 `persist_tile[r, c]` 与焦点区中位变化率 `focus_med`：
     - 若 `max(persist_tile) > 0.35` 且 `focus_med > 0.10`（即对焦主体所在区域跨多帧持续变形移动，如动物转头/走动，实测动物组为 `43.6%–55.1%` / `11.4%–15.2%`，而静态风景组均 `< 25%` / `< 8%`），直接判定整组 `status = 'no'`，原因：`f"焦点主体持续运动（局部连续变化 {persist_pct:.0f}%，如动物/飞鸟活动），建议保留单张"`。

4. **不支持 RAW 格式的优雅降级**：
   - 在 `sr_suggest.judge_group`、`align.read_raw_as_gray` 与批处理入口捕获 `rawpy.LibRawError`：若为不支持的编码格式（如尼康 HE/HE* RAW），扫描表标为 `❌ RAW 压缩格式暂不支持（需无损压缩或未压缩 RAW）`，绝不中断其余组的扫描与合成。

---

## 6. 数据流、对齐衔接与性能预算

```
输入 RAW 序列
  ├─ [1] 扫描/预检 (sr_suggest.py)
  │    └─ 快门感知分组 → 相位置信度门控 → 接片扫景拦截 → 焦点主体持续运动拦截 → 推荐 1x/1.5x/2x
  ├─ [2] 对齐与选帧 (align.py + sr_process.py)
  │    └─ 复用现有半尺寸相位相关 → 锐度门控 → 亚像素均匀选帧 → 全尺寸精修 + ECC 欧氏/单应 + 局部视差场
  │       （优化：拜耳模式下直接从 read_bayer_frame 的 2x2 合并亮度生成 ref_gray/fg，省去第二次 LibRaw 解码！）
  ├─ [3] 重建分支
  │    ├─ 标准 2x2 拜耳 RAW 组 → sr_bayer.reconstruct_bayer(scale ∈ {1.0, 1.5, 2.0})
  │    └─ JPG/TIFF/X-Trans/LinearDNG 组 → 回退现有三通道 reconstruct()
  └─ [4] 母版与预览输出 (sr_process.py)
       ├─ Linear DNG 母版：直写纯净重建 u16 + 原生精确 AsShotNeutral + ColorMatrix1 + EXIF 继承
       └─ 可选 JPG 预览：dng_camera_to_srgb 色彩变换 + 可选 RL 反卷积 + 渲染 v4 软肩拉伸
```

**内存与并行预算（以 Z7 4575 万像素 16 帧为例）：**
- 帧缓存：`16 × 8256 × 5504 × 2 B ≈ 1.46 GB`（旧版 `4.38 GB`），参考引导图 `1 × 274 MB`。
- 分块大小：`512 × 512` 目标像素块，`ThreadPoolExecutor` 按 `_worker_count` 与剩余内存 60% 上限自动并发，块内固定 `cv2.setNumThreads(1)` 防线程超订，所有插值坐标严格保持 `float32`。

---

## 7. 测试与验收计划

1. **自动化单元测试（`tests/`，纯合成数据，零外部文件依赖）**：
   - `tests/test_sr_bayer.py`（新增）：
     - 合成高对比倾斜细密黑白条纹 → 模拟 RGGB 拜耳采样与多帧亚像素位移：验证 `reconstruct_bayer(scale=1.0)` 相比单帧解拜耳显著消除红蓝伪色（色度残差 RMS 下降 `>60%`），且边缘纹理能量不低于单帧；
     - 合成欠采样高频棋盘/斜边 → 验证 `reconstruct_bayer(scale=2.0)` 与 `scale=1.5` 的 PSNR / 梯度相关性显著优于单帧双三次放大及旧版插值平均；
     - EXIF 旋转一致性：测试 `flip ∈ {0, 3, 5, 6}` 与奇偶 `crop_x0, crop_y0` 下红、绿、蓝三通道零串色；
     - 运动防彩虹鬼影：在合成拜耳序列第 2–4 帧插入移动色块，验证输出无彩色马赛克伪影且移动区平滑回退至参考帧；
     - 三脚架零位移边界：全零位移 `(0, 0)` 8 帧拜耳输入下无空洞、噪声按 $\approx 1/\sqrt{8}$ 下降。
   - `tests/test_sr_suggest_gates.py`（新增）：
     - 单向递增平移合成帧被准确识别为「接片扫景」拦截；
     - 低相关性异景帧（`response < 0.22`）被准确剔除；
     - 静态背景 + 局部焦点块持续变形（模拟动物活动）被准确拦截，而边缘小幅晃动正常放行；
     - 模拟 `LibRawFileUnsupportedError` 时 `scan_and_judge` 不崩溃并返回明确不可合成原因；
     - `1x / 1.5x / 2x` 自动推荐档位随帧数与亚像素象限覆盖正确切换。
   - 全量回归：`C:\Users\LQL\AppData\Local\Programs\Python\Python312\python.exe -m pytest -q` 原有 475 项 + 新增用例全部通过。

2. **本地实片纯数值对比验收（`_test_bursts/`，不读取/上传任何画面）**：
   - 对 `_test_bursts` 全目录跑新版扫描，核验接片组（`DSC_2292-DSC_2300`）、换构图组（`DSC_3684-DSC_3687`、`DSC_0696-DSC_0702`）与动物运动组（`DSC_0715-DSC_0728`、`DSC_0761-DSC_0776`）被代码 100% 自动跳过；
   - 选取代表性 Z7 II / Z6 静态组跑新旧 `1x` 与 `2x` A/B 纯数值评测（记录总耗时、峰值内存、DNG 结构校验、天空平坦区 MAD 噪声 $\sigma$、建筑局部高频能量比与伪色色度方差），对比图仅写入本地磁盘供用户自行目检。
