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

    int height(boolean expanded, int viewport, int available) {
        int preferred = switch (this) {
            case PINNED -> Math.min(232, viewport * 45 / 100);
            case EXPANDABLE -> expanded ? Math.min(376, viewport * 60 / 100)
                    : Math.min(216, viewport * 30 / 100);
            case FULLSCREEN -> 0;
        };
        return Math.max(0, Math.min(preferred, available));
    }
}
