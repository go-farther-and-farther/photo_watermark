package org.photowatermark.android;

record ExportOptions(Performance performance, Resolution resolution, Format format, int jpegQuality, boolean keepExif) {
    static final ExportOptions DEFAULT = new ExportOptions(Performance.AUTO, Resolution.NATIVE, Format.JPEG, 93, true);

    enum Performance {
        SAVER("省内存", 60, 5, 3840, 3200),
        AUTO("自动", 87.5, 3, 12000, 6400),
        QUALITY("高画质", 175, 2, 12000, 8192);

        final String label;
        final double appPercent;
        final int reserveDivisor;
        final int photoEdge;
        final int collageEdge;

        Performance(String label, double appPercent, int reserveDivisor, int photoEdge, int collageEdge) {
            this.label = label;
            this.appPercent = appPercent;
            this.reserveDivisor = reserveDivisor;
            this.photoEdge = photoEdge;
            this.collageEdge = collageEdge;
        }
    }

    enum Resolution {
        NATIVE("原图优先", 12000), UHD("4K 长边", 3840), SMALL("2K 长边", 2048);

        final String label;
        final int edge;

        Resolution(String label, int edge) {
            this.label = label;
            this.edge = edge;
        }
    }

    enum Format {
        JPEG("JPEG", "image/jpeg", ".jpg"), PNG("PNG", "image/png", ".png");

        final String label;
        final String mime;
        final String extension;

        Format(String label, String mime, String extension) {
            this.label = label;
            this.mime = mime;
            this.extension = extension;
        }
    }

    int photoEdge() {
        return Math.min(resolution.edge, performance.photoEdge);
    }

    int collageEdge(long budget) {
        return Math.min(resolution.edge, ExportSizing.collageEdge(budget, performance));
    }
}
