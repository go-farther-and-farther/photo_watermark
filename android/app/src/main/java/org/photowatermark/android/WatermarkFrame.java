package org.photowatermark.android;

record WatermarkFrame(int width, int footer) {
    static final int MAX_WIDTH = 12;
    static final int MIN_FOOTER = 4;
    static final int MAX_FOOTER = 26;

    WatermarkFrame {
        width = Math.max(0, Math.min(MAX_WIDTH, width));
        footer = Math.max(MIN_FOOTER, Math.min(MAX_FOOTER, footer));
    }

    static WatermarkFrame defaults(ExportSizing.Frame frame) {
        return switch (frame) {
            case STRIP -> new WatermarkFrame(3, 7);
            case BORDER -> new WatermarkFrame(4, 10);
            case BLUR -> new WatermarkFrame(8, 15);
            case PARAMETER_CARD -> new WatermarkFrame(0, 15);
            case FILM -> new WatermarkFrame(7, 12);
            case PALETTE -> new WatermarkFrame(3, 11);
            case INSTANT -> new WatermarkFrame(6, 19);
            case OVERLAY -> throw new IllegalArgumentException("无边框样式没有边框设置");
        };
    }

    ExportSizing.FrameSize size(ExportSizing.Frame frame) {
        return new ExportSizing.FrameSize(frame == ExportSizing.Frame.PARAMETER_CARD ? 0 : width / 100f,
                footer / 100f);
    }
}
