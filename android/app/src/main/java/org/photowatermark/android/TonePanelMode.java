package org.photowatermark.android;

enum TonePanelMode {
    PINNED("钉住加高"), EXPANDABLE("上拉展开"), FULLSCREEN("全屏调色页");

    final String label;

    TonePanelMode(String label) {
        this.label = label;
    }

    static TonePanelMode fromSaved(String name) {
        for (TonePanelMode mode : values()) {
            if (mode.name().equals(name)) return mode;
        }
        return EXPANDABLE;
    }

    // 全屏保留至少一组完整工具的空间，竖图用掉余量，横图尽量按原比例贴合。
    static int previewHeight(int viewport, int width, int imageWidth, int imageHeight) {
        int min = Math.max(viewport * 32 / 100, viewport - 560);
        int max = Math.max(min, Math.min(viewport * 51 / 100, viewport - 475));
        int natural = imageWidth > 0 ? Math.round((float) width * imageHeight / imageWidth) : min;
        return Math.min(max, Math.max(min, natural));
    }

    int height(boolean expanded, int viewport, int available) {
        int preferred = switch (this) {
            case PINNED -> Math.min(232, viewport * 45 / 100);
            case EXPANDABLE -> expanded ? Math.min(376, viewport * 60 / 100)
                    : Math.min(264, viewport * 30 / 100);
            case FULLSCREEN -> 0;
        };
        return Math.max(0, Math.min(preferred, available));
    }
}
