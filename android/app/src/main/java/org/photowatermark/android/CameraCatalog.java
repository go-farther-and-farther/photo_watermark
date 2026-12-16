package org.photowatermark.android;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;

/** 卡内索引和接收规则。相机给出的句柄仅在本次 USB 会话内有效。 */
final class CameraCatalog {
    private CameraCatalog() {}

    enum Filter {
        ALL("全部"), JPEG("JPEG"), RAW("RAW");

        final String label;

        Filter(String label) { this.label = label; }

        boolean accepts(Photo photo) {
            return switch (this) {
                case ALL -> true;
                case JPEG -> photo.kind == FolderPhotos.Kind.JPEG;
                case RAW -> photo.kind == FolderPhotos.Kind.RAW;
            };
        }
    }

    record Photo(int handle, int storage, int parent, String name, long size, long time, FolderPhotos.Kind kind) {
        String extension() {
            return name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
        }

        String sizeText() {
            if (size < 100_000) return Math.max(1, Math.round(size / 1000d)) + " KB";
            return String.format(Locale.ROOT, "%.1f MB", size / 1_000_000d);
        }
    }

    // 部分机身把 NEF 报成 TIFF 或未知类型，以文件后缀识别，不能在枚举时只请求 JPEG。
    static Photo photo(int handle, int storage, int parent, String name, long size, long time) {
        if (name == null || name.startsWith(".") || name.indexOf('/') >= 0 || name.indexOf('\\') >= 0
                || name.length() > 200 || name.chars().anyMatch(Character::isISOControl)) return null;
        FolderPhotos.Kind kind = FolderPhotos.kind(name, null);
        return switch (kind) {
            case JPEG, RAW, TIFF, HEIF, PNG -> new Photo(handle, storage, parent, name, size, time, kind);
            default -> null;
        };
    }

    static List<Photo> visible(Collection<Photo> photos, Filter filter) {
        ArrayList<Photo> result = new ArrayList<>();
        for (Photo photo : photos) if (filter.accepts(photo)) result.add(photo);
        result.sort(Comparator.comparingLong(Photo::time).reversed()
                .thenComparing(Photo::name, String.CASE_INSENSITIVE_ORDER.reversed())
                .thenComparingInt(Photo::handle));
        return result;
    }

    /** 以整张卡的上次清单为准，不依赖相机时钟或跨会话不稳定的对象、目录句柄。 */
    static final class Scan {
        private final Set<UUID> previous;
        final Set<UUID> current = new HashSet<>();

        Scan(Set<UUID> previous) { this.previous = previous; }

        boolean hasPrevious() { return previous != null; }

        boolean add(Photo photo, boolean folder) {
            // 磁盘模式的目录标识由路径生成，可用于区分子目录内的同名文件。
            String identity = photo.storage + "/" + (folder ? photo.parent : 0) + "/"
                    + photo.name + "/" + photo.size + "/" + photo.time;
            UUID key = UUID.nameUUIDFromBytes(identity.getBytes(StandardCharsets.UTF_8));
            current.add(key);
            return hasPrevious() && !previous.contains(key);
        }
    }

    /** 开启接收时固定旧文件集合。只在文件落盘或明确不需要时确认，忙碌和短读留待重试。 */
    static final class Watch {
        final Filter filter;
        private final Set<Integer> seen = new HashSet<>();

        Watch(Filter filter, int[] existing) {
            this.filter = filter;
            for (int id : existing) seen.add(id);
        }

        List<Integer> pending(int[] handles) {
            List<Integer> result = new ArrayList<>();
            for (int id : handles) if (!seen.contains(id)) result.add(id);
            return result;
        }

        void done(int handle) { seen.add(handle); }
    }
}
