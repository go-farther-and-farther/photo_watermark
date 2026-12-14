package org.photowatermark.android;

final class ExportSizing {
    private static final long MIB = 1_048_576;
    private static final long WORKSPACE_BYTES = 8 * MIB;
    static final long MIN_BUDGET = 12 * MIB;
    private static final long MAX_BUDGET = 768 * MIB;

    enum Frame {
        STRIP(0, .092f), OVERLAY(0, 0), BLUR(.08f, .15f), BORDER(.042f, .10f), PARAMETER_CARD(0, .15f),
        FILM(.07f, .12f), PALETTE(.03f, .11f), INSTANT(.06f, .19f);

        final FrameSize size;

        Frame(float sideRatio, float footerRatio) {
            size = new FrameSize(sideRatio, footerRatio);
        }

        int side(int shortSide) {
            return size.side(shortSide);
        }

        int bottom(int shortSide) {
            return size.bottom(shortSide);
        }
    }

    record FrameSize(float sideRatio, float footerRatio) {
        int side(int shortSide) {
            return scaled(shortSide, sideRatio);
        }

        int bottom(int shortSide) {
            return scaled(shortSide, footerRatio);
        }

        private static int scaled(int shortSide, float ratio) {
            return ratio == 0 ? 0 : Math.max(1, Math.round(shortSide * ratio));
        }
    }

    private ExportSizing() {}

    static long budgetBytes(int appMemoryMib, long availableBytes, long lowMemoryThreshold,
                            ExportOptions.Performance performance) {
        // 位图像素存放在原生内存中。高画质可使用更多，但仍受系统余量限制。
        long appLimit = (long) (appMemoryMib * MIB * performance.appPercent / 100);
        long systemLimit = Math.max(0, availableBytes - lowMemoryThreshold) / performance.reserveDivisor;
        return Math.max(MIN_BUDGET, Math.min(MAX_BUDGET, Math.min(appLimit, systemLimit)));
    }

    static int[] fitPhoto(int width, int height, Frame frame, long budget, int edgeLimit) {
        return fitPhoto(width, height, frame.size, budget, edgeLimit);
    }

    static int[] fitPhoto(int width, int height, FrameSize frame, long budget, int edgeLimit) {
        int largest = Math.min(edgeLimit, Math.max(width, height));
        int[] target = WatermarkRules.fitInside(width, height, largest);
        if (estimateBytes(target[0], target[1], frame) <= budget) {
            return target;
        }
        int low = 1;
        int high = largest - 1;
        while (low < high) {
            int middle = (low + high + 1) / 2;
            target = WatermarkRules.fitInside(width, height, middle);
            if (estimateBytes(target[0], target[1], frame) <= budget) {
                low = middle;
            } else {
                high = middle - 1;
            }
        }
        return WatermarkRules.fitInside(width, height, low);
    }

    static int collageEdge(long budget, ExportOptions.Performance performance) {
        // 上限按同时持有方形画布和一张同尺寸格子来估算。
        return Math.max(128, Math.min(performance.collageEdge, (int) Math.sqrt((budget - WORKSPACE_BYTES) / 8.5)));
    }

    static double pixelReductionPercent(long sourcePixels, long photoPixels) {
        return photoPixels >= sourcePixels ? 0.0 : (sourcePixels - photoPixels) * 100.0 / sourcePixels;
    }

    static long estimateBytes(int width, int height, Frame frame) {
        return estimateBytes(width, height, frame.size);
    }

    static long estimateBytes(int width, int height, FrameSize frame) {
        int shortSide = Math.min(width, height);
        int side = frame.side(shortSide);
        int bottom = frame.bottom(shortSide);
        long source = (long) width * height * 4;
        long output = (width + 2L * side) * (height + (long) side + bottom) * 4;
        // 原图、输出画布，以及解码与编码缓冲的余量。
        return source + output + source / 8 + WORKSPACE_BYTES;
    }
}
