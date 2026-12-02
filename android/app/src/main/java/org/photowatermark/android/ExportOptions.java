package org.photowatermark.android;

record ExportOptions(Performance performance, Resolution resolution, Format format, int jpegQuality, boolean keepExif) {
    static final ExportOptions DEFAULT = new ExportOptions(Performance.AUTO, Resolution.NATIVE, Format.JPEG, 93, true);

    enum Performance {
        SAVER("省内存", "减少位图占用，适合内存紧张或大批量导出", 60, 5, 3840, 3200, false),
        AUTO("自动", "按设备档位和当前可用内存尽量保留原尺寸", 87.5, 3, 12000, 6400, false),
        QUALITY("高画质", "给大图分配更多可用内存，适合高像素照片", 175, 2, 12000, 8192, false),
        // 最高画质和高画质一样给足预算，但首试不按预算缩小；OOM 后才退回按本档参数算出的预算。
        MAX("最高画质", "不降低分辨率，内存不足时才回退缩小", 175, 2, 12000, 8192, true);

        final String label;
        final String description;
        final double appPercent;
        final int reserveDivisor;
        final int photoEdge;
        final int collageEdge;
        // 最高画质首试相当于预算无限，只受边长上限约束。
        final boolean fullResolution;

        Performance(String label, String description, double appPercent, int reserveDivisor,
                    int photoEdge, int collageEdge, boolean fullResolution) {
            this.label = label;
            this.description = description;
            this.appPercent = appPercent;
            this.reserveDivisor = reserveDivisor;
            this.photoEdge = photoEdge;
            this.collageEdge = collageEdge;
            this.fullResolution = fullResolution;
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

    // 首次判定且当前是「自动」时，达标设备自动升到最高画质；用户手动选过的不再干预。
    static Performance autoEnabled(Performance saved, boolean judgedBefore, DeviceCapability device) {
        return !judgedBefore && saved == Performance.AUTO && device.supportsMax() ? Performance.MAX : saved;
    }

    int photoEdge() {
        return Math.min(resolution.edge, performance.photoEdge);
    }

    // 最高画质首试相当于预算无限，只受边长上限约束。MAX_VALUE 只用于比较，不参与乘减，避免溢出。
    long firstPassBudget(long budget) {
        return performance.fullResolution ? Long.MAX_VALUE : budget;
    }

    int collageEdge(long budget) {
        return Math.min(resolution.edge, ExportSizing.collageEdge(firstPassBudget(budget), performance));
    }

    // 拼图 OOM 后按真实预算反推的边长；不比首试小（非最高画质）说明无从回退。
    int collageFallbackEdge(long budget) {
        return Math.min(resolution.edge, ExportSizing.collageEdge(budget, performance));
    }
}
