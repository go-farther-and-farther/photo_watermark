package org.photowatermark.android;

// 在保持亮度的色度平面上混合颜色，并沿色度方向压缩超出色域的值。
final class HslMixer {
    private static final int LUT_N = 1024;
    private static final int[] CENTERS = {0, 30, 55, 110, 165, 215, 275, 320};
    private final float[] lutSin = new float[LUT_N];
    private final float[] lutCos = new float[LUT_N];
    private final float[] lutXs = new float[LUT_N];
    private final float[] lutDy = new float[LUT_N];
    private final boolean neutral;

    HslMixer(HslAdjustments adjustments) {
        neutral = adjustments.isNone();
        if (neutral) return;
        int band = 0;
        for (int j = 0; j < LUT_N; j++) {
            double hue = (j + .5) * 360 / LUT_N;
            while (band + 1 < CENTERS.length && hue >= CENTERS[band + 1]) band++;
            int next = (band + 1) % CENTERS.length;
            int end = next == 0 ? 360 : CENTERS[next];
            double t = (hue - CENTERS[band]) / (end - CENTERS[band]);
            double weight = t * t * t * (t * (6 * t - 15) + 10);
            HslAdjustments.Adjustment left = adjustments.adjustment(band);
            HslAdjustments.Adjustment right = adjustments.adjustment(next);
            double hueMix = mix(left.hue(), right.hue(), weight);
            double theta = Math.toRadians(.30 * hueMix);
            lutSin[j] = (float) Math.sin(theta);
            lutCos[j] = (float) Math.cos(theta);
            lutXs[j] = (float) (mix(left.saturation(), right.saturation(), weight) / 100);
            lutDy[j] = (float) (.45 * mix(left.lightness(), right.lightness(), weight) / 100);
        }
    }

    private static double mix(int left, int right, double weight) {
        return (1 - weight) * left + weight * right;
    }

    private static float sstep(float t) {
        t = Math.max(0f, Math.min(1f, t));
        return t * t * t * (t * (6f * t - 15f) + 10f);
    }

    private static int pack(float v) {
        int q = (int) Math.floor(v * 255f + .5f);
        return Math.max(0, Math.min(255, q));
    }

    int apply(int pixel) {
        int r8 = (pixel >>> 16) & 255, g8 = (pixel >>> 8) & 255, b8 = pixel & 255;
        int max = Math.max(r8, Math.max(g8, b8)), min = Math.min(r8, Math.min(g8, b8));
        if (neutral || max == min) {
            return pixel;
        }
        // 与 NumPy 原型的舍入顺序一致：原型里 r、g、b、max、min 都是 0..255 的 float32，
        // 色相和色度用这些整数值的浮点做除法，不要先除 255。
        int span = max - min;
        float c = span / 255f;
        float hue = max == r8 ? 60f * (g8 - b8) / span
                : max == g8 ? 60f * (2f + (float) (b8 - r8) / span)
                : 60f * (4f + (float) (r8 - g8) / span);
        if (hue < 0) {
            hue += 360f;
        }
        float k = hue * (LUT_N / 360f);
        int ik = (int) k;                      // k ≥ 0，截断即 floor
        int i0 = ik % LUT_N, i1 = (i0 + 1) % LUT_N;
        float t = k - ik;
        float sinT = lutSin[i0] + t * (lutSin[i1] - lutSin[i0]);
        float cosT = lutCos[i0] + t * (lutCos[i1] - lutCos[i0]);
        float xS = lutXs[i0] + t * (lutXs[i1] - lutXs[i0]);
        float dY = lutDy[i0] + t * (lutDy[i1] - lutDy[i0]);

        float y = (77f * r8 + 150f * g8 + 29f * b8) / (256f * 255f);   // 分子 ≤ 65280，float 精确
        float cb = (b8 / 255f - y) / 1.772f;
        float cr = (r8 / 255f - y) / 1.402f;

        float pH = sstep((c - .012f) / .098f);
        float pS = sstep((c - .008f) / .072f);
        float pL = sstep((c - .008f) / .090f);

        float cbR = cosT * cb - sinT * cr;
        float crR = sinT * cb + cosT * cr;
        cb = cb + pH * (cbR - cb);
        cr = cr + pH * (crR - cr);

        float low = Math.max(0f, 1f - c / .30f);
        float gain = xS > 0 ? 1f + xS * pS * (1f + .60f * low * low) : 1f + xS * pS;
        cb *= gain;
        cr *= gain;

        float d = dY * pL;
        float hr = (d > 0 ? 1f - y : y) * .85f;
        float ratio = d / hr;
        y += d / (float) Math.sqrt(1f + ratio * ratio);

        float r2 = y + 1.402f * cr;
        float b2 = y + 1.772f * cb;
        float g2 = (256f * y - 77f * r2 - 29f * b2) / 150f;

        float m = Math.min(r2, Math.min(g2, b2));
        float big = Math.max(r2, Math.max(g2, b2));
        float lam = 1f;
        if (m < 0) {
            lam = Math.min(lam, y / Math.max(y - m, 1e-12f));
        }
        if (big > 1f) {
            lam = Math.min(lam, (1f - y) / Math.max(big - y, 1e-12f));
        }
        r2 = y + lam * (r2 - y);
        g2 = y + lam * (g2 - y);
        b2 = y + lam * (b2 - y);

        return (pixel & 0xff000000) | pack(r2) << 16 | pack(g2) << 8 | pack(b2);
    }
}
