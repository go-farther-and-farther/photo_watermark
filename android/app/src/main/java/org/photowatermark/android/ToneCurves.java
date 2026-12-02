package org.photowatermark.android;

import java.util.ArrayList;
import java.util.List;
import java.util.StringJoiner;

record ToneCurves(Curve master, Curve red, Curve green, Curve blue) {
    static final ToneCurves NONE = new ToneCurves(Curve.IDENTITY, Curve.IDENTITY, Curve.IDENTITY, Curve.IDENTITY);

    enum Channel {
        MASTER("总曲线"), RED("红"), GREEN("绿"), BLUE("蓝");

        final String label;
        Channel(String label) { this.label = label; }
    }

    record Point(int x, int y) {}

    record Curve(List<Point> points) {
        private static final int MAX_POINTS = 16;
        static final Curve IDENTITY = new Curve(List.of(new Point(0, 0), new Point(255, 255)));

        Curve {
            points = List.copyOf(points);
            if (points.size() < 2 || points.size() > MAX_POINTS || points.get(0).x() != 0
                    || points.get(points.size() - 1).x() != 255) {
                throw new IllegalArgumentException("曲线端点或点数无效");
            }
            int previous = -1;
            for (Point point : points) {
                if (point.x() <= previous || point.y() < 0 || point.y() > 255) {
                    throw new IllegalArgumentException("曲线点超出范围或横坐标重复");
                }
                previous = point.x();
            }
        }

        Curve insert(int x, int y) {
            if (x <= 0 || x >= 255 || points.size() >= MAX_POINTS) return this;
            int index = 1;
            while (points.get(index).x() < x) index++;
            if (points.get(index).x() == x) return this;
            ArrayList<Point> edited = new ArrayList<>(points);
            edited.add(index, new Point(x, clamp(y, 0, 255)));
            return new Curve(edited);
        }

        Curve move(int index, int x, int y) {
            Point old = points.get(index);
            int last = points.size() - 1;
            int input = index == 0 || index == last ? old.x()
                    : clamp(x, points.get(index - 1).x() + 1, points.get(index + 1).x() - 1);
            Point next = new Point(input, clamp(y, 0, 255));
            if (old.equals(next)) return this;
            ArrayList<Point> edited = new ArrayList<>(points);
            edited.set(index, next);
            return new Curve(edited);
        }

        Curve remove(int index) {
            if (index <= 0 || index >= points.size() - 1) return this;
            ArrayList<Point> edited = new ArrayList<>(points);
            edited.remove(index);
            return new Curve(edited);
        }

        boolean isIdentity() {
            return points.stream().allMatch(point -> point.x() == point.y());
        }

        int[] lut() {
            int[] table = new int[256];
            for (int i = 1; i < points.size(); i++) {
                Point start = points.get(i - 1);
                Point end = points.get(i);
                int width = end.x() - start.x();
                for (int x = start.x(); x <= end.x(); x++) {
                    int offset = x - start.x();
                    // 按端点之间的距离加权，计算时保持整数并四舍五入。
                    table[x] = (start.y() * (width - offset) + end.y() * offset + width / 2) / width;
                }
            }
            return table;
        }

        private String save() {
            if (equals(IDENTITY)) return "";
            StringJoiner result = new StringJoiner(";");
            for (Point point : points) result.add(point.x() + "," + point.y());
            return result.toString();
        }

        private static Curve fromSaved(String text) {
            if (text.isEmpty() || text.length() > MAX_POINTS * 8) return IDENTITY;
            try {
                ArrayList<Point> restored = new ArrayList<>();
                for (String value : text.split(";", -1)) {
                    String[] xy = value.split(",", -1);
                    if (xy.length != 2) return IDENTITY;
                    restored.add(new Point(Integer.parseInt(xy[0]), Integer.parseInt(xy[1])));
                }
                return new Curve(restored);
            } catch (IllegalArgumentException invalid) {
                return IDENTITY;
            }
        }
    }

    Curve curve(Channel channel) {
        return switch (channel) {
            case MASTER -> master;
            case RED -> red;
            case GREEN -> green;
            case BLUE -> blue;
        };
    }

    ToneCurves with(Channel channel, Curve curve) {
        return switch (channel) {
            case MASTER -> new ToneCurves(curve, red, green, blue);
            case RED -> new ToneCurves(master, curve, green, blue);
            case GREEN -> new ToneCurves(master, red, curve, blue);
            case BLUE -> new ToneCurves(master, red, green, curve);
        };
    }

    boolean isNone() {
        return master.isIdentity() && red.isIdentity() && green.isIdentity() && blue.isIdentity();
    }

    int[][] luts(int[] light) {
        int[] base = master.lut();
        int[][] rgb = {red.lut(), green.lut(), blue.lut()};
        int[][] result = new int[3][256];
        for (int i = 0; i < 256; i++) {
            int toned = base[light == null ? i : light[i]];
            for (int channel = 0; channel < 3; channel++) result[channel][i] = rgb[channel][toned];
        }
        return result;
    }

    static int apply(int pixel, int[][] lookup) {
        return (pixel & 0xff000000) | lookup[0][(pixel >>> 16) & 255] << 16
                | lookup[1][(pixel >>> 8) & 255] << 8 | lookup[2][pixel & 255];
    }

    String save() {
        return String.join("|", master.save(), red.save(), green.save(), blue.save());
    }

    static ToneCurves fromSaved(String text) {
        if (text == null || text.length() > 515) return NONE;
        String[] values = text.split("\\|", -1);
        if (values.length != 4) return NONE;
        return new ToneCurves(Curve.fromSaved(values[0]), Curve.fromSaved(values[1]),
                Curve.fromSaved(values[2]), Curve.fromSaved(values[3]));
    }

    private static int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }
}
