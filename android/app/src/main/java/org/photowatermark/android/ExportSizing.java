package org.photowatermark.android;

final class ExportSizing {
    private static final long MIB = 1_048_576;
    private static final long WORKSPACE_BYTES = 8 * MIB;
    static final long MIN_BUDGET = 12 * MIB;
    private static final long MAX_BUDGET = 768 * MIB;

    enum Frame {
        STRIP(0, .07f), OVERLAY(0, 0), BLUR(.08f, .15f), BORDER(.08f, .16f), PARAMETER_CARD(0, .15f),
        FILM(.07f, .12f), PALETTE(.03f, .11f), INSTANT(.06f, .19f),
        SIDEBAR(.03f, .12f), CALENDAR(.03f, .18f), CINEMA(0, .11f),
        TICKET(.03f, .16f), BLUEPRINT(.06f, .13f), REFLECTION(0, .20f);

        final FrameSize size;

        Frame(float sideRatio, float footerRatio) {
            size = new FrameSize(this, sideRatio, footerRatio);
        }

        int side(int shortSide) {
            return size.side(shortSide);
        }

        int bottom(int shortSide) {
            return size.bottom(shortSide);
        }
    }

    record Margins(int left, int top, int right, int bottom) {}

    record FrameSize(Frame frame, float sideRatio, float footerRatio) {
        // 预览、文字拖动和导出内存估算共用同一套边距。侧题签把文字栏放在右侧。
        Margins margins(int shortSide) {
            int edge = side(shortSide);
            int caption = bottom(shortSide);
            return switch (frame) {
                case SIDEBAR -> new Margins(edge, edge, caption, edge);
                case CINEMA -> new Margins(edge, caption, edge, caption);
                default -> new Margins(edge, edge, edge, caption);
            };
        }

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
        Margins margins = frame.margins(shortSide);
        long source = (long) width * height * 4;
        long output = (width + (long) margins.left + margins.right)
                * (height + (long) margins.top + margins.bottom) * 4;
        // 原图、输出画布，以及解码与编码缓冲的余量。
        return source + output + source / 8 + WORKSPACE_BYTES;
    }
}
