package org.photowatermark.android;

enum EditorTool {
    STYLE("样式"), LAYOUT("布局"), BORDER("边框"), BACKGROUND("背景"),
    ASPECT("比例"), TEXT("文字"), FILTER("调色"), EXPORT("导出设置");

    final String label;

    EditorTool(String label) {
        this.label = label;
    }

    static EditorTool[] forMode(boolean collage) {
        return collage ? new EditorTool[]{LAYOUT, BORDER, BACKGROUND, ASPECT, TEXT, FILTER, EXPORT}
                : new EditorTool[]{STYLE, TEXT, FILTER, EXPORT};
    }

    static EditorTool defaultFor(boolean collage) {
        return collage ? LAYOUT : STYLE;
    }

    EditorTool inMode(boolean collage) {
        return switch (this) {
            case TEXT, FILTER, EXPORT -> this;
            case STYLE -> collage ? LAYOUT : STYLE;
            case LAYOUT, BORDER, BACKGROUND, ASPECT -> collage ? this : STYLE;
        };
    }

    static int panelHeight(int usableHeightDp, int availableHeightDp) {
        return Math.min(availableHeightDp, Math.min(144, usableHeightDp / 4));
    }

    static int textPanelHeight(int usableHeightDp, int availableHeightDp) {
        return Math.min(availableHeightDp, Math.min(216, usableHeightDp / 3));
    }

    static int textPanelHeight(int usableHeightDp, int availableHeightDp, boolean showScope) {
        if (!showScope) return textPanelHeight(usableHeightDp, availableHeightDp);
        return Math.min(availableHeightDp, Math.min(264, usableHeightDp * 2 / 5));
    }

    static int panelHeight(EditorTool tool, TonePanelMode mode, boolean expanded,
                           int usableHeightDp, int availableHeightDp) {
        if (tool == STYLE) {
            return Math.min(availableHeightDp, Math.min(190, usableHeightDp / 3));
        }
        return tool == FILTER ? mode.height(expanded, usableHeightDp, availableHeightDp)
                : panelHeight(usableHeightDp, availableHeightDp);
    }
}
