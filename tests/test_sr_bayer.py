# -*- coding: utf-8 -*-
"""引导式拜耳核回归直融引擎（modules/sr_bayer.py）纯合成数据单元测试。"""
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

cv2 = pytest.importorskip('cv2')

import sr_bayer  # noqa: E402


def _sample_bayer_mosaic(rgb_01, cfa_rgb):
    """从正立 [0,1] 浮点 RGB 图像按 (2,2) cfa_rgb 抽取单通道 uint16 拜耳马赛克。"""
    h, w, _ = rgb_01.shape
    u16 = (np.clip(rgb_01, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)
    mosaic = np.empty((h, w), dtype=np.uint16)
    for py in range(2):
        for px in range(2):
            c = int(cfa_rgb[py, px])
            mosaic[py::2, px::2] = u16[py::2, px::2, c]
    return mosaic


def _make_bayer_frame_dict(rgb_01, cfa_rgb=None, cam_mul=(1.8, 1.0, 1.5)):
    if cfa_rgb is None:
        cfa_rgb = np.array([[0, 1], [1, 2]], dtype=np.uint8)  # RGGB
    mosaic = _sample_bayer_mosaic(rgb_01, cfa_rgb)
    r_m, g_m, b_m = [float(x) for x in cam_mul[:3]]
    return {
        'mosaic': mosaic,
        'cfa_rgb': cfa_rgb,
        'cam_mul': (r_m, g_m, b_m),
        'as_shot_neutral': [g_m / r_m, 1.0, g_m / b_m],
    }


def _translation_warps(shifts):
    """构造 ref -> frame 的 3x3 齐次平移变换矩阵列表。"""
    out = []
    for dx, dy in shifts:
        W = np.eye(3, dtype=np.float64)
        W[0, 2] = float(dx)
        W[1, 2] = float(dy)
        out.append(W)
    return out


def _fuse(frames, shifts, *, scale=1.0, exposures=None, ref=0, tile=64, workers=1):
    """用已知几何与曝光测试直融，排除位移估计对画质指标的影响。"""
    n = len(frames)
    h, w = frames[0]['mosaic'].shape
    gains = np.ones(n) if exposures is None else min(exposures) / np.asarray(exposures)
    return sr_bayer.reconstruct_bayer(
        raw_files=[None] * n, warps=_translation_warps(shifts), proj=[False] * n,
        fields={}, usable=list(range(n)), ref_idx=ref, gains_u=gains, biases_u=np.zeros(n),
        w_us=None, wexp_active=exposures is not None, crop_xywh=(8, 8, w - 16, h - 16),
        scale=scale, use_deghost=True, tile=tile, workers=workers, bayer_frames=frames)


class TestBayerLinearColor:
    @pytest.mark.parametrize('scale', [1.0, 1.5, 2.0])
    def test_neutral_texture_before_white_balance(self, scale):
        """灰色细纹在传感器上三通道幅度不同。恢复白平衡后应无彩边且亮度接近真值。"""
        ratios = np.float32([0.50, 1.0, 0.65])
        shifts = [(0, 0), (1, 0), (0, 1), (1, 1), (0.25, 0.5), (0.5, 0.25),
                  (0.75, 1.25), (-0.35, -0.6), (-0.6, 0.1), (0.25, -0.6), (1.6, 1.25), (0.05, 0.85)]

        def texture(x, y):
            return 0.42 + 0.21 * np.sin(1.77 * x + 0.8 * y) + 0.11 * np.cos(0.5 * x - 1.2 * y)

        y, x = np.mgrid[:192, :192].astype(np.float32)
        frames = [_make_bayer_frame_dict(texture(x - dx, y - dy)[..., None] * ratios,
                                         cam_mul=1 / ratios) for dx, dy in shifts]
        result = _fuse(frames, shifts, scale=scale)
        coords = (np.arange(len(result), dtype=np.float32) + 0.5) / scale - 0.5 + 8
        target = texture(coords[None, :], coords[:, None])[..., None] * ratios
        balanced = result / ratios
        chroma = balanced[..., [0, 2]] - balanced[..., 1:2]
        assert np.sqrt(np.mean(chroma ** 2)) < 0.02
        assert -10 * np.log10(np.mean((result - target) ** 2)) > 32

    @pytest.mark.parametrize('ref', [0, 1, 3])
    def test_bracket_preserves_highlights_with_any_reference(self, ref):
        """亮参考帧全通道或只有红色过曝时，暗帧应补回高光，平坦区也保持最暗帧曝光。"""
        scene = np.full((160, 192, 3), 0.10, dtype=np.float32)
        scene[32:128, 24:88] = 0.90
        scene[32:128, 104:168] = (0.8, 0.2, 0.1)
        exposures = [2.0, 1.0, 0.5, 0.25]
        frames = [_make_bayer_frame_dict(scene * e) for e in exposures]
        result = _fuse(frames, [(0, 0)] * 4, exposures=exposures, ref=ref)
        # 同时检查离高光边界仅四个像素的区域，防止隔点退回参考帧出现棋盘纹。
        for y, x in [(8, 64), (60, 20), (60, 48), (60, 128)]:
            expected = scene[y + 8, x + 8] * min(exposures)
            assert np.allclose(result[y:y + 8, x:x + 8], expected, atol=0.001)

    def test_moving_region_falls_back_in_master_exposure(self):
        """静态背景正常合成，运动遮挡处退回参考图时也不能突然变亮。"""
        exposures = [2.0, 1.0, 0.5, 0.25]
        frames = []
        for i, e in enumerate(exposures):
            scene = np.full((128, 128, 3), 0.2, np.float32)
            if i:
                scene[24:104, 24:104] = (0.01, 0.02, 0.01)
            frames.append(_make_bayer_frame_dict(scene * e))
        result = _fuse(frames, [(0, 0)] * 4, exposures=exposures)
        assert np.allclose(result[40:64, 40:64], 0.05, atol=0.001)

    def test_noisy_flat_field_and_tile_invariance(self):
        """高感平坦区不应被噪点触发窄核，切换分块和并行度不应产生接缝。"""
        rng = np.random.default_rng(73)
        shifts = [(0, 0), *rng.uniform(-2, 2, (7, 2))]
        frames = [_make_bayer_frame_dict(0.15 + rng.normal(0, 0.03, (146, 182, 3)))
                  for _ in shifts]
        one = _fuse(frames, shifts, scale=1.5, tile=512)
        many = _fuse(frames, shifts, scale=1.5, tile=64, workers=2)
        assert np.allclose(one, many, atol=2e-5)
        assert abs(float(one.mean()) - 0.15) < 0.001
        assert float(one[..., 1].std()) < 0.009


class TestBayerMosaicPreparationAndFlip:
    @pytest.mark.parametrize('flip,rot_k', [(0, 0), (3, 2), (5, 1), (6, 3)])
    @pytest.mark.parametrize('crop_off', [(0, 0), (3, 5), (4, 7), (5, 6)])
    def test_flip_and_odd_crop_preserve_exact_rgb_channels(self, flip, rot_k, crop_off):
        """测试 EXIF flip ∈ {0,3,5,6} 与奇偶 crop_xywh 组合下红/绿/蓝三通道零串色。"""
        h, w = 96, 128
        # 构造红、绿、蓝分明且带空间渐变的相机线性真值图
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        gt = np.zeros((h, w, 3), dtype=np.float32)
        gt[:, :, 0] = 0.75 - 0.15 * (xx / w)   # R 显著最高
        gt[:, :, 1] = 0.42 + 0.10 * (yy / h)   # G 居中
        gt[:, :, 2] = 0.14 + 0.08 * (xx / w)   # B 最低

        # 逆旋转回模拟传感器的未旋转原始方向（并加 1 行 1 列奇数尾巴测裁剪）
        inv_k = (4 - rot_k) % 4
        gt_sensor = np.rot90(gt, k=inv_k)
        sh_s, sw_s = gt_sensor.shape[:2]
        # 传感器原始 CFA 采用 BGGR（编码到 color_desc=b'RGBG' 中 R=0,G1=1,B=2,G2=3）
        raw_cfa_cell = np.array([[2, 1], [3, 0]], dtype=np.uint8)
        raw_colors = np.tile(raw_cfa_cell, (sh_s // 2 + 1, sw_s // 2 + 1))[:sh_s + 1, :sw_s + 1]

        black = [1000, 1008, 1004, 1008]
        white = [16383, 16383, 16383, 16383]
        # 模拟 G2 灵敏度偏低 5%（cam_mul[3] = 1.05 * cam_mul[1]）
        cam_mul = [2.0, 1.0, 1.6, 1.05]

        raw_vis = np.zeros((sh_s + 1, sw_s + 1), dtype=np.uint16)
        rgb_idx_for_raw = {0: 0, 1: 1, 2: 2, 3: 1}
        for py in range(2):
            for px in range(2):
                rc = int(raw_colors[py, px])
                ch = rgb_idx_for_raw[rc]
                span = white[rc] - black[rc]
                vals = gt_sensor[py::2, px::2, ch].copy()
                if rc == 3:
                    vals = vals / 1.05  # 模拟传感器 G2 原始读数偏低，待 prepare_bayer_data 校正
                raw_vis[:sh_s, :sw_s][py::2, px::2] = np.clip(
                     np.round(vals * span + black[rc]), 0, 65535
                ).astype(np.uint16)

        frame_dict = sr_bayer.prepare_bayer_data(
            raw_vis, raw_colors, b'RGBG', black, white, cam_mul, flip=flip
        )
        assert frame_dict['mosaic'].shape == (h, w)
        assert frame_dict['mosaic'].dtype == np.uint16
        assert frame_dict['as_shot_neutral'] == pytest.approx([0.5, 1.0, 0.625], rel=1e-3)

        # 用 4 帧微小亚像素平移跑 reconstruct_bayer，并叠加奇偶裁切偏移 crop_off
        cx0, cy0 = crop_off
        cw, ch_crop = w - 16, h - 16
        shifts = [(0.0, 0.0), (0.5, 0.0), (0.0, 0.5), (0.5, 0.5)]
        b_frames = []
        for dx, dy in shifts:
            M = np.float32([[1, 0, -dx], [0, 1, -dy]])
            shifted_gt = cv2.warpAffine(gt, M, (w, h), flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_REPLICATE)
            b_frames.append(_make_bayer_frame_dict(shifted_gt, cfa_rgb=frame_dict['cfa_rgb']))
        b_frames[0] = frame_dict

        usable = [0, 1, 2, 3]
        out = sr_bayer.reconstruct_bayer(
            raw_files=[None] * 4,
            warps=_translation_warps(shifts),
            proj=[False] * 4,
            fields={},
            usable=usable,
            ref_idx=0,
            gains_u=np.ones(4, dtype=np.float32),
            biases_u=np.zeros(4, dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(cx0, cy0, cw, ch_crop),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )
        gt_crop = gt[cy0:cy0 + ch_crop, cx0:cx0 + cw]
        assert out.shape == gt_crop.shape
        # 核心区三通道均值与逐像素误差必须严格对应 R/G/B，绝不能红绿蓝串色
        err = np.abs(out[4:-4, 4:-4] - gt_crop[4:-4, 4:-4])
        assert float(err.mean()) < 0.008
        assert float(err.max()) < 0.03


class TestMoireAndFalseColorElimination:
    def test_1x_bayer_fusion_eliminates_false_color_on_tilted_stripes(self):
        """合成高对比倾斜细密黑白条纹：1x 拜耳直融相比单帧解拜耳伪色下降 >60%，边缘能量不低于单帧。"""
        h, w = 160, 160
        # 在高倍连续坐标上解析生成接近奈奎斯特频率的倾斜黑白光栅（真值严格 R=G=B 无色）
        # 模拟手持微抖（振幅 0~1.6px，自然覆盖 2x2 拜耳色彩相位与亚像素相位）
        shifts = [
            (0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0),
            (0.5, 1.5), (1.5, 0.5), (-0.35, 0.65), (0.65, -0.35),
        ]
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)

        def render_analytic(dx, dy):
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            # 帧坐标 (xx, yy) 对应参考场景坐标 (xx - dx, yy - dy)
            sx = xx - dx
            sy = yy - dy
            # 周期约 2.15px 的倾斜高频无色条纹（单帧拜耳在此频段必出强烈红蓝伪色摩尔纹）
            phase = (sx * 0.94 + sy * 0.34) * (2.0 * np.pi / 2.15)
            luma = 0.50 + 0.36 * np.sin(phase)
            return np.stack([luma, luma, luma], axis=2).astype(np.float32)

        gt_ref = render_analytic(0.0, 0.0)
        b_frames = [_make_bayer_frame_dict(render_analytic(dx, dy), cfa_rgb=cfa) for dx, dy in shifts]

        # 单帧解拜耳基线（取参考帧 guide）
        single_rgb = sr_bayer.build_reference_guide(None, b_frames[0]).astype(np.float32) / 65535.0

        fused_1x = sr_bayer.reconstruct_bayer(
            raw_files=[None] * len(shifts),
            warps=_translation_warps(shifts),
            proj=[False] * len(shifts),
            fields={},
            usable=list(range(len(shifts))),
            ref_idx=0,
            gains_u=np.ones(len(shifts), dtype=np.float32),
            biases_u=np.zeros(len(shifts), dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(8, 8, w - 16, h - 16),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )
        s_crop = single_rgb[8:h - 8, 8:w - 8][6:-6, 6:-6]
        f_crop = fused_1x[6:-6, 6:-6]

        # 色度伪色 RMS：真值为黑白图，任何 R-G 或 B-G 非零分量全都是拜耳伪色！
        chroma_single = float(np.sqrt(np.mean((s_crop[:, :, 0] - s_crop[:, :, 1]) ** 2
                                              + (s_crop[:, :, 2] - s_crop[:, :, 1]) ** 2)))
        chroma_fused = float(np.sqrt(np.mean((f_crop[:, :, 0] - f_crop[:, :, 1]) ** 2
                                             + (f_crop[:, :, 2] - f_crop[:, :, 1]) ** 2)))
        assert chroma_fused < chroma_single * 0.35, (
            f"伪色消除不足: single={chroma_single:.4f}, fused={chroma_fused:.4f}"
        )

        # 亮度高频纹理能量不低于单帧（不能靠糊平画面来消伪色）
        luma_single = s_crop.mean(axis=2)
        luma_fused = f_crop.mean(axis=2)
        hf_single = float((luma_single - cv2.GaussianBlur(luma_single, (0, 0), 1.5)).std())
        hf_fused = float((luma_fused - cv2.GaussianBlur(luma_fused, (0, 0), 1.5)).std())
        assert hf_fused >= hf_single * 1.00, (
            f"纹理能量退化: single={hf_single:.4f}, fused={hf_fused:.4f}"
        )


class TestSubpixelSuperResolutionGain:
    @pytest.mark.parametrize('scale', [1.5, 2.0])
    def test_subpixel_sr_beats_single_bicubic_and_cubic_remap_average(self, scale):
        """合成欠采样高频斜边与细节：1.5x 与 2x 拜耳重建 PSNR 显著优于单帧放大及旧版插值平均。"""
        h1, w1 = 96, 96
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)

        def scene_at(sx, sy):
            """连续场景真值函数（含超越 1x 奈奎斯特的细纹理、斜向边缘与色彩结构）。"""
            g1 = 0.18 * np.sin((sx * 1.35 - sy * 0.75) * np.pi)
            g2 = 0.14 * np.cos((sx * 0.55 + sy * 1.45) * np.pi)
            edge = 0.16 * np.tanh((sx * 0.6 + sy * 0.8 - 45.0) * 1.8)
            base = 0.50 + g1 + g2 + edge
            r = np.clip(base + 0.08 * np.sin(sx * 0.25), 0.05, 0.95)
            g = np.clip(base, 0.05, 0.95)
            b = np.clip(base - 0.08 * np.cos(sy * 0.25), 0.05, 0.95)
            return np.stack([r, g, b], axis=-1).astype(np.float32)

        # 12 帧手持微移（覆盖 2x2 拜耳晶胞与 0.5px 亚像素相位）
        shifts = [
            (0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0),
            (0.50, 0.0), (0.0, 0.50), (0.50, 0.50), (1.50, 1.50),
            (1.50, 0.50), (0.50, 1.50), (-0.35, 1.25), (1.25, -0.35),
        ]
        yy1, xx1 = np.mgrid[0:h1, 0:w1].astype(np.float32)
        b_frames = [_make_bayer_frame_dict(scene_at(xx1 - dx, yy1 - dy), cfa_rgb=cfa)
                    for dx, dy in shifts]

        crop = (8, 8, w1 - 16, h1 - 16)
        sr_h = round(crop[3] * scale)
        sr_w = round(crop[2] * scale)
        sx_t = (np.arange(sr_w, dtype=np.float32) + 0.5) / scale - 0.5 + crop[0]
        sy_t = (np.arange(sr_h, dtype=np.float32) + 0.5) / scale - 0.5 + crop[1]
        SX, SY = np.meshgrid(sx_t, sy_t)
        gt_sr = scene_at(SX, SY)

        out_bayer = sr_bayer.reconstruct_bayer(
            raw_files=[None] * len(shifts),
            warps=_translation_warps(shifts),
            proj=[False] * len(shifts),
            fields={},
            usable=list(range(len(shifts))),
            ref_idx=0,
            gains_u=np.ones(len(shifts), dtype=np.float32),
            biases_u=np.zeros(len(shifts), dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=crop,
            scale=scale,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )

        # 对照 1：单帧解拜耳 + INTER_CUBIC 放大
        ref_dem = sr_bayer.build_reference_guide(None, b_frames[0]).astype(np.float32) / 65535.0
        single_bicubic = cv2.remap(ref_dem, SX, SY, interpolation=cv2.INTER_CUBIC,
                                   borderMode=cv2.BORDER_REPLICATE)

        # 对照 2：模拟旧管线——每帧各自先解拜耳，再 cv2.remap(INTER_CUBIC) 平均
        legacy_acc = np.zeros_like(gt_sr)
        for bf, (dx, dy) in zip(b_frames, shifts):
            dem = sr_bayer.build_reference_guide(None, bf).astype(np.float32) / 65535.0
            legacy_acc += cv2.remap(dem, SX + dx, SY + dy, interpolation=cv2.INTER_CUBIC,
                                    borderMode=cv2.BORDER_REPLICATE)
        legacy_avg = legacy_acc / len(shifts)

        def psnr(a, b):
            mse = float(np.mean((a[6:-6, 6:-6] - b[6:-6, 6:-6]) ** 2))
            return 10.0 * np.log10(1.0 / max(mse, 1e-12))

        psnr_bayer = psnr(out_bayer, gt_sr)
        psnr_single = psnr(single_bicubic, gt_sr)
        psnr_legacy = psnr(legacy_avg, gt_sr)
        assert psnr_bayer > psnr_single + 2.5, (
            f"{scale}x PSNR 未显著超越单帧: bayer={psnr_bayer:.2f}dB vs single={psnr_single:.2f}dB"
        )
        assert psnr_bayer > psnr_legacy + 1.5, (
            f"{scale}x PSNR 未显著超越旧插值平均: bayer={psnr_bayer:.2f}dB vs legacy={psnr_legacy:.2f}dB"
        )


class TestDeghostAndTripodBoundary:
    def test_moving_colored_block_leaves_zero_rainbow_ghost(self):
        """第 1-3 帧出现移动高亮色块时，输出无彩虹马赛克伪影且完全对齐干净参考帧。"""
        h, w = 128, 128
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        bg = np.stack([
            0.30 + 0.10 * np.sin(xx * 0.12),
            0.35 + 0.10 * np.cos(yy * 0.12),
            0.32 + 0.08 * np.sin((xx + yy) * 0.08),
        ], axis=2).astype(np.float32)

        shifts = [(0.0, 0.0), (0.5, 0.0), (0.0, 0.5), (0.5, 0.5), (-0.3, 0.4), (0.4, -0.3)]
        b_frames = []
        for i, (dx, dy) in enumerate(shifts):
            M = np.float32([[1, 0, -dx], [0, 1, -dy]])
            frm = cv2.warpAffine(bg, M, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
            if i in (1, 2, 3):
                # 在不同位置插入纯红/纯蓝高饱和移动块
                bx = 24 + i * 18
                by = 36 + i * 8
                frm[by:by + 24, bx:bx + 24] = np.array([0.92, 0.08, 0.85], dtype=np.float32)
            b_frames.append(_make_bayer_frame_dict(frm, cfa_rgb=cfa))

        out = sr_bayer.reconstruct_bayer(
            raw_files=[None] * len(shifts),
            warps=_translation_warps(shifts),
            proj=[False] * len(shifts),
            fields={},
            usable=list(range(len(shifts))),
            ref_idx=0,
            gains_u=np.ones(len(shifts), dtype=np.float32),
            biases_u=np.zeros(len(shifts), dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(4, 4, w - 8, h - 8),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )
        gt_crop = bg[4:h - 4, 4:w - 4]
        diff = np.abs(out[4:-4, 4:-4] - gt_crop[4:-4, 4:-4])
        assert float(diff.max()) < 0.035, f"残留彩色鬼影: max_diff={float(diff.max()):.4f}"
        assert float(diff.mean()) < 0.006

    def test_tripod_zero_shift_8_frames_no_holes_and_sqrt8_noise_reduction(self):
        """三脚架全零位移 (0,0) 8 帧输入下无空洞，平坦区噪声下降显著（>= 2.3x）。"""
        h, w = 128, 128
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)
        rng = np.random.default_rng(20261207)
        clean = np.empty((h, w, 3), dtype=np.float32)
        clean[:, :, 0] = 0.42
        clean[:, :, 1] = 0.48
        clean[:, :, 2] = 0.36

        sigma0 = 0.030
        n_frames = 8
        b_frames = []
        for _ in range(n_frames):
            noisy = np.clip(clean + rng.normal(0.0, sigma0, clean.shape).astype(np.float32), 0.0, 1.0)
            b_frames.append(_make_bayer_frame_dict(noisy, cfa_rgb=cfa))

        out = sr_bayer.reconstruct_bayer(
            raw_files=[None] * n_frames,
            warps=_translation_warps([(0.0, 0.0)] * n_frames),
            proj=[False] * n_frames,
            fields={},
            usable=list(range(n_frames)),
            ref_idx=0,
            gains_u=np.ones(n_frames, dtype=np.float32),
            biases_u=np.zeros(n_frames, dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(0, 0, w, h),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )
        assert np.isfinite(out).all()
        core = out[8:-8, 8:-8]
        # 均值保持无偏
        assert float(core[:, :, 0].mean()) == pytest.approx(0.42, abs=0.005)
        assert float(core[:, :, 1].mean()) == pytest.approx(0.48, abs=0.005)
        assert float(core[:, :, 2].mean()) == pytest.approx(0.36, abs=0.005)
        # 各通道残余噪声 std 均相比 sigma0 下降 >= 2.4 倍（理论 >= sqrt(8)=2.83x）
        for c in range(3):
            std_c = float(core[:, :, c].std())
            assert std_c < sigma0 / 2.4, f"通道 {c} 降噪不足: std={std_c:.5f} vs sigma0={sigma0}"

    def test_large_2x3_affine_shift_preserves_chroma_alignment(self):
        """实片 (2, 3) 仿射矩阵含大位移 (15~28px) 时，二阶段逆映射必须精确对齐色差无伪色渗色。"""
        h, w = 160, 160
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        # 构造高对比黑白阶跃边缘（真实色差 R-G = B-G = 0）：若逆矩阵退化为单位阵会在边缘产生严重伪色晕
        edge = (0.15 + 0.70 / (1.0 + np.exp(np.clip(-(xx - 80.0) * 1.5, -40.0, 40.0)))
                * (0.5 + 0.5 / (1.0 + np.exp(np.clip(-(yy - 80.0) * 1.5, -40.0, 40.0))))).astype(np.float32)
        gt = np.stack([edge, edge, edge], axis=2)

        shifts = [(0.0, 0.0), (14.5, -18.5), (-12.5, 20.5), (16.0, 15.5), (-15.5, -14.0), (8.5, -22.0)]
        b_frames = []
        warps_2x3 = []
        for dx, dy in shifts:
            M_gen = np.float32([[1.0, 0.0, dx], [0.0, 1.0, dy]])
            frm = cv2.warpAffine(gt, M_gen, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
            b_frames.append(_make_bayer_frame_dict(frm, cfa_rgb=cfa))
            # (SX, SY) -> (SX + dx, SY + dy)，严格传入 (2, 3) 仿射矩阵验证求逆分支
            warps_2x3.append(np.array([[1.0, 0.0, dx], [0.0, 1.0, dy]], dtype=np.float64))

        out = sr_bayer.reconstruct_bayer(
            raw_files=[None] * len(shifts),
            warps=warps_2x3,
            proj=[False] * len(shifts),
            fields={},
            usable=list(range(len(shifts))),
            ref_idx=0,
            gains_u=np.ones(len(shifts), dtype=np.float32),
            biases_u=np.zeros(len(shifts), dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(28, 28, w - 56, h - 56),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
        )
        rg_err = float(np.abs(out[:, :, 0] - out[:, :, 1]).max())
        bg_err = float(np.abs(out[:, :, 2] - out[:, :, 1]).max())
        assert rg_err < 0.025 and bg_err < 0.025, (
            f"(2,3) 大位移仿射逆映射色差失准: max|R-G|={rg_err:.4f}, max|B-G|={bg_err:.4f}"
        )

    def test_release_input_and_quarter_res_lowfreq_resident_budget(self):
        """融合期启用 release_input=True 时立即释放原 mosaic 且低频防鬼影图为 1/4 分辨率 3 元组。"""
        h, w, n = 128, 160, 5
        cfa = np.array([[0, 1], [1, 2]], dtype=np.uint8)
        rng = np.random.default_rng(99)
        img = rng.uniform(0.2, 0.8, (h, w, 3)).astype(np.float32)
        b_frames = [_make_bayer_frame_dict(img, cfa_rgb=cfa) for _ in range(n)]

        lf_nonref = sr_bayer._build_lowfreq_struct(b_frames[1], need_chroma=True, return_ref_hf=False)
        assert len(lf_nonref) == 3
        assert lf_nonref[0].shape == (h // 4, w // 4)
        lf_ref, grad_h, hf_h = sr_bayer._build_lowfreq_struct(b_frames[0], need_chroma=True, return_ref_hf=True)
        assert len(lf_ref) == 3 and grad_h.shape == (h // 2, w // 2) and hf_h.shape == (h // 2, w // 2)

        out = sr_bayer.reconstruct_bayer(
            raw_files=[None] * n,
            warps=_translation_warps([(0.0, 0.0)] * n),
            proj=[False] * n,
            fields={},
            usable=list(range(n)),
            ref_idx=0,
            gains_u=np.ones(n, dtype=np.float32),
            biases_u=np.zeros(n, dtype=np.float32),
            w_us=None,
            wexp_active=False,
            crop_xywh=(0, 0, w, h),
            scale=1.0,
            use_deghost=True,
            tile=64,
            workers=2,
            bayer_frames=b_frames,
            release_input=True,
        )
        assert out.shape == (h, w, 3)
        assert all(fd['mosaic'] is None for fd in b_frames)
