package org.photowatermark.android;

enum EditorTool {
    STYLE("样式"), FRAME("版式"), LAYOUT("布局"), BORDER("边框"), BACKGROUND("背景"),
    ASPECT("比例"), TEXT("文字"), FILTER("调色"), PRESETS("方案"), EXPORT("导出设置");

    final String label;

    EditorTool(String label) {
        this.label = label;
    }

    static EditorTool[] forMode(boolean collage) {
        return collage ? new EditorTool[]{LAYOUT, BORDER, BACKGROUND, ASPECT, TEXT, FILTER}
                : new EditorTool[]{STYLE, FRAME, TEXT, FILTER, PRESETS};
    }

    static EditorTool defaultFor(boolean collage) {
        return collage ? LAYOUT : STYLE;
    }

    EditorTool inMode(boolean collage) {
        return switch (this) {
            case TEXT, FILTER, EXPORT -> this;
            case STYLE, FRAME, PRESETS -> collage ? LAYOUT : this;
            case LAYOUT, BORDER, BACKGROUND, ASPECT -> collage ? this : STYLE;
        };
    }

    static int panelHeight(int usableHeightDp, int availableHeightDp) {
        return Math.min(availableHeightDp, Math.min(144, usableHeightDp / 4));
    }

    static int textPanelHeight(int usableHeightDp, int availableHeightDp) {
        return Math.min(availableHeightDp, Math.min(264, usableHeightDp / 3));
    }

    static int textPanelHeight(int usableHeightDp, int availableHeightDp, boolean showScope) {
        if (!showScope) return textPanelHeight(usableHeightDp, availableHeightDp);
        return Math.min(availableHeightDp, Math.min(312, usableHeightDp * 2 / 5));
    }

    static int panelHeight(EditorTool tool, TonePanelMode mode, boolean expanded,
                           int usableHeightDp, int availableHeightDp) {
        if (tool == STYLE) {
            return Math.min(availableHeightDp, Math.min(122, usableHeightDp / 3));
        }
        if (tool == FRAME) {
            return Math.min(availableHeightDp, Math.min(222, usableHeightDp / 3));
        }
        // 拼图保留一整排调序按钮，避免第二行只露出半截。
        if (tool == LAYOUT && usableHeightDp >= 720) return Math.min(availableHeightDp, 158);
        return tool == FILTER ? mode.height(expanded, usableHeightDp, availableHeightDp)
                : panelHeight(usableHeightDp, availableHeightDp);
    }
}
