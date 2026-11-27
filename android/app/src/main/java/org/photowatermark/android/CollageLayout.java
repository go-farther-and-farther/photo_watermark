package org.photowatermark.android;

final class CollageLayout {
    static final int MIN_PHOTOS = 2;
    static final int MAX_PHOTOS = 9;

    enum Template {
        GRID("网格"), ROW("横排"), COLUMN("竖排"), FEATURE("主图在上"),
        FEATURE_LEFT("主图在左"), FEATURE_RIGHT("主图在右");

        final String label;

        Template(String label) {
            this.label = label;
        }

        boolean hasMainPhoto() {
            return this == FEATURE || isSideways();
        }

        boolean isSideways() {
            return this == FEATURE_LEFT || this == FEATURE_RIGHT;
        }
    }

    enum Aspect {
        AUTO("自适应", 0, 0), SQUARE("1:1", 1, 1), PORTRAIT("4:5", 4, 5),
        STORY("9:16", 9, 16), WIDE("16:9", 16, 9),
        LANDSCAPE("3:2", 3, 2), CLASSIC_PORTRAIT("2:3", 2, 3);

        final String label;
        final int width;
        final int height;

        Aspect(String label, int width, int height) {
            this.label = label;
            this.width = width;
            this.height = height;
        }
    }

    enum Spacing {
        TIGHT("无间距", 0, 0), NORMAL("适中", .022f, .012f), WIDE("宽留白", .042f, .028f);

        final String label;
        final float padding;
        final float gap;

        Spacing(String label, float padding, float gap) {
            this.label = label;
            this.padding = padding;
            this.gap = gap;
        }
    }

    enum Paper {
        LIGHT("浅色", 0xffffffff, 0xffedf1f4, 0xff172734),
        DARK("深色", 0xff18222c, 0xff263541, 0xfff1f6fb),
        CREAM("奶油色", 0xfff6efe2, 0xffe9ddcb, 0xff352b20);

        final String label;
        final int surface;
        final int tile;
        final int text;

        Paper(String label, int surface, int tile, int text) {
            this.label = label;
            this.surface = surface;
            this.tile = tile;
            this.text = text;
        }
    }

    record Box(int left, int top, int right, int bottom) {
        int size() {
            return right - left;
        }
    }

    private final Box[] tiles;
    private final int width;
    private final int height;
    private final int signatureTop;

    CollageLayout(int edge, int count, Template template, boolean hasSignature) {
        this(edge, count, template, Aspect.AUTO, Spacing.NORMAL, hasSignature);
    }

    CollageLayout(int edge, int count, Template template, Aspect aspect, Spacing spacing, boolean hasSignature) {
        if (edge < 16 || !supportsCount(count)) {
            throw new IllegalArgumentException("拼图需要 2–9 张照片和有效的画布尺寸");
        }
        int columns = switch (template) {
            case GRID -> count <= 4 ? 2 : 3;
            case ROW -> count;
            case COLUMN -> 1;
            case FEATURE, FEATURE_LEFT, FEATURE_RIGHT -> Math.max(2, Math.min(3, count - 1));
        };
        int featuredRows = template.hasMainPhoto() ? columns : 0;
        int firstSmall = featuredRows == 0 ? 0 : 1;
        int rows = (count - firstSmall + columns - 1) / columns;
        int limitW = edge;
        int limitH = edge;
        if (aspect != Aspect.AUTO) {
            int longest = Math.max(aspect.width, aspect.height);
            limitW = Math.round((float) edge * aspect.width / longest);
            limitH = Math.round((float) edge * aspect.height / longest);
        }
        int shortSide = Math.min(limitW, limitH);
        int padding = Math.round(shortSide * spacing.padding);
        int gap = Math.round(shortSide * spacing.gap);
        int footer = hasSignature ? Math.max(1, Math.round(edge * .085f)) : 0;
        boolean sideways = template.isSideways();
        // 左右主图沿另一轴排版，签名预留在最终画布底部。
        int layoutLimitW = sideways ? limitH - footer : limitW;
        int layoutLimitH = sideways ? limitW : limitH - footer;
        int fixedWidth = 2 * padding + (columns - 1) * gap;
        int fixedHeight = 2 * padding + (rows + featuredRows - 1) * gap;
        int size = Math.min((layoutLimitW - fixedWidth) / columns,
                (layoutLimitH - fixedHeight) / (rows + featuredRows));
        if (size < 1) {
            throw new IllegalArgumentException("拼图画布太小");
        }
        int gridHeight = (rows + featuredRows) * size + fixedHeight;
        int layoutW = aspect == Aspect.AUTO ? columns * size + fixedWidth : layoutLimitW;
        int layoutH = aspect == Aspect.AUTO ? gridHeight : layoutLimitH;
        width = sideways ? layoutH : layoutW;
        signatureTop = sideways ? layoutW : layoutH;
        height = signatureTop + footer;
        tiles = new Box[count];

        int step = size + gap;
        int y = padding + (layoutH - gridHeight) / 2;
        if (firstSmall == 1) {
            int large = featuredRows * step - gap;
            int x = (layoutW - large) / 2;
            tiles[0] = new Box(x, y, x + large, y + large);
            y += featuredRows * step;
        }
        for (int index = firstSmall; index < count; index++) {
            int offset = index - firstSmall;
            int rowOffset = (offset / columns) * columns;
            int rowCount = Math.min(columns, count - firstSmall - rowOffset);
            // 最后一行不足一整行时居中排列。
            int x = (layoutW - (rowCount * step - gap)) / 2 + (offset % columns) * step;
            int top = y + (offset / columns) * step;
            tiles[index] = new Box(x, top, x + size, top + size);
        }
        if (sideways) {
            for (int index = 0; index < count; index++) {
                Box tile = tiles[index];
                tiles[index] = template == Template.FEATURE_LEFT
                        ? new Box(tile.top(), tile.left(), tile.bottom(), tile.right())
                        : new Box(width - tile.bottom(), tile.left(), width - tile.top(), tile.right());
            }
        }
    }

    static boolean supportsCount(int count) {
        return count >= MIN_PHOTOS && count <= MAX_PHOTOS;
    }

    int width() {
        return width;
    }

    int height() {
        return height;
    }

    int signatureTop() {
        return signatureTop;
    }

    Box tile(int index) {
        return tiles[index];
    }

    int tileAt(float x, float y) {
        for (int index = 0; index < tiles.length; index++) {
            Box tile = tiles[index];
            if (x >= tile.left() && x < tile.right() && y >= tile.top() && y < tile.bottom()) {
                return index;
            }
        }
        return -1;
    }

    Box photoBounds(int index, int width, int height) {
        Box tile = tile(index);
        double scale = (double) tile.size() / Math.max(width, height);
        int fittedWidth = Math.max(1, (int) Math.round(width * scale));
        int fittedHeight = Math.max(1, (int) Math.round(height * scale));
        int x = tile.left() + (tile.size() - fittedWidth) / 2;
        int y = tile.top() + (tile.size() - fittedHeight) / 2;
        return new Box(x, y, x + fittedWidth, y + fittedHeight);
    }

    record Crop(float x, float y, float zoom) {
        static final Crop DEFAULT = new Crop(0, 0, 1);

        Crop {
            x = bounded(x, -1, 1, 0);
            y = bounded(y, -1, 1, 0);
            zoom = bounded(zoom, 1, 4, 1);
        }

        Box source(int width, int height) {
            int edge = Math.max(1, Math.round(Math.min(width, height) / zoom));
            int left = (int) ((width - edge) * (x + 1) / 2);
            int top = (int) ((height - edge) * (y + 1) / 2);
            return new Box(left, top, left + edge, top + edge);
        }

        private static float bounded(float value, float min, float max, float fallback) {
            return Float.isFinite(value) ? Math.max(min, Math.min(max, value)) : fallback;
        }
    }

    static Box centerCrop(int width, int height) {
        int size = Math.min(width, height);
        int left = (width - size) / 2;
        int top = (height - size) / 2;
        return new Box(left, top, left + size, top + size);
    }
}
