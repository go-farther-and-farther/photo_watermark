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
        if (frame == ExportSizing.Frame.OVERLAY) throw new IllegalArgumentException("无边框样式没有边框设置");
        return new WatermarkFrame(frame.side(100), frame.bottom(100));
    }

    WatermarkFrame upgrade(ExportSizing.Frame frame) {
        // 旧版自动保存过所有样式的默认值，只迁移与旧默认完全一致的两组尺寸。
        if (frame == ExportSizing.Frame.STRIP && width == 3 && footer == 7
                || frame == ExportSizing.Frame.BORDER && width == 4 && footer == 10) return defaults(frame);
        return this;
    }

    ExportSizing.FrameSize size(ExportSizing.Frame frame) {
        return new ExportSizing.FrameSize(frame, frame == ExportSizing.Frame.PARAMETER_CARD ? 0 : width / 100f,
                footer / 100f);
    }
}
