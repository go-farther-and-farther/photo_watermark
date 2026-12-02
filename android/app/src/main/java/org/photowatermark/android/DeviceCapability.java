package org.photowatermark.android;

// 纯逻辑：设备内存和核数档位，供自动开启最高画质判定。不 import android.*，便于单测。
record DeviceCapability(long totalBytes, int cores, String soc) {
    // 自动开启门槛：约 12 GB 档（10.5 GiB）内存、8 核。
    static final double MIN_RAM_GIB = 10.5;
    static final int MIN_CORES = 8;
    private static final long GIB = 1L << 30;
    private static final int[] STANDARD_GIB = {2, 3, 4, 6, 8, 10, 12, 16, 18, 24, 32};

    double ramGiB() {
        return totalBytes / (double) GIB;
    }

    boolean supportsMax() {
        return ramGiB() >= MIN_RAM_GIB && cores >= MIN_CORES;
    }

    // 取最接近的标准容量，距离相等取大的：15.9 → 16 GB、3.5 → 4 GB。
    String ramLabel() {
        int best = STANDARD_GIB[0];
        for (int size : STANDARD_GIB) {
            double gap = Math.abs(ramGiB() - size);
            double bestGap = Math.abs(ramGiB() - best);
            if (gap < bestGap || (gap == bestGap && size > best)) {
                best = size;
            }
        }
        return best + " GB";
    }

    String summary() {
        String summary = ramLabel() + " 内存 · " + cores + " 核";
        boolean hasSoc = soc != null && !soc.isEmpty() && !"unknown".equals(soc);
        return hasSoc ? summary + " · " + soc : summary;
    }
}
