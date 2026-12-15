package org.photowatermark.android;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

final class FolderPhotos {
    private FolderPhotos() {}

    enum Kind {
        DIRECTORY("文件夹"), RAW("RAW"), JPEG("JPEG"), PNG("PNG"), HEIF("HEIC"),
        WEBP("WEBP"), GIF("GIF"), BMP("BMP"), AVIF("AVIF"), TIFF("TIFF"),
        IMAGE("图片"), OTHER("");

        final String label;
        Kind(String label) { this.label = label; }
    }

    enum Filter {
        ALL("全部"), RAW("RAW"), IMAGES("图片");

        final String label;
        Filter(String label) { this.label = label; }
    }

    enum Order {
        NEWEST("时间 ↓"), NAME("名称 ↑"), LARGEST("大小 ↓");

        final String label;
        Order(String label) { this.label = label; }
    }

    record Entry(String id, String name, Kind kind, long size, long modified) {}

    enum Toggle { ADDED, REMOVED, LIMIT, ALREADY_IMPORTED }

    /** 扩展名和 mime 双通道判断；未认识的 image/* 兜底成 IMAGE，避免再漏掉常见图片格式。 */
    static Kind kind(String name, String type) {
        String mime = type == null ? "" : type.toLowerCase(Locale.ROOT);
        if ("vnd.android.document/directory".equals(mime)) return Kind.DIRECTORY;
        if (RawFormat.matches(name, mime)) return Kind.RAW;
        String filename = name.toLowerCase(Locale.ROOT);
        if ("image/png".equals(mime) || filename.endsWith(".png")) return Kind.PNG;
        if ("image/jpeg".equals(mime) || filename.endsWith(".jpeg") || filename.endsWith(".jpg")
                || filename.endsWith(".jpe") || filename.endsWith(".jfif")) return Kind.JPEG;
        if ("image/heic".equals(mime) || "image/heif".equals(mime)
                || filename.endsWith(".heic") || filename.endsWith(".heif") || filename.endsWith(".hif")) return Kind.HEIF;
        if ("image/webp".equals(mime) || filename.endsWith(".webp")) return Kind.WEBP;
        if ("image/gif".equals(mime) || filename.endsWith(".gif")) return Kind.GIF;
        if ("image/bmp".equals(mime) || "image/x-ms-bmp".equals(mime) || filename.endsWith(".bmp")) return Kind.BMP;
        if ("image/avif".equals(mime) || filename.endsWith(".avif")) return Kind.AVIF;
        if ("image/tiff".equals(mime) || filename.endsWith(".tif") || filename.endsWith(".tiff")) return Kind.TIFF;
        if (mime.startsWith("image/")) return Kind.IMAGE;
        return Kind.OTHER;
    }

    static List<Entry> visible(List<Entry> entries, Filter filter, Order order) {
        Comparator<Entry> byName = Comparator.comparing(Entry::name, String.CASE_INSENSITIVE_ORDER)
                .thenComparing(Entry::name).thenComparing(Entry::id);
        Comparator<Entry> byPhoto = switch (order) {
            case NEWEST -> Comparator.comparingLong(Entry::modified).reversed().thenComparing(byName);
            case NAME -> byName;
            case LARGEST -> Comparator.comparingLong(Entry::size).reversed().thenComparing(byName);
        };
        ArrayList<Entry> folders = new ArrayList<>();
        ArrayList<Entry> photos = new ArrayList<>();
        for (Entry entry : entries) {
            switch (entry.kind()) {
                case DIRECTORY -> folders.add(entry);
                case RAW -> {
                    if (filter != Filter.IMAGES) photos.add(entry);
                }
                case JPEG, PNG, HEIF, WEBP, GIF, BMP, AVIF, TIFF, IMAGE -> {
                    if (filter != Filter.RAW) photos.add(entry);
                }
                case OTHER -> {}
            }
        }
        folders.sort(byName);
        photos.sort(byPhoto);
        folders.addAll(photos);
        return folders;
    }

    static int columns(int availableDp) {
        if (availableDp >= 840) return 5;
        if (availableDp >= 600) return 4;
        return 3;
    }

    static final class Selection<T> {
        private final int limit;
        private final Set<T> excluded;
        private final LinkedHashSet<T> picked = new LinkedHashSet<>();

        Selection(int limit, Collection<T> excluded) {
            this.limit = limit;
            this.excluded = Set.copyOf(excluded);
        }

        Toggle toggle(T item) {
            if (excluded.contains(item)) return Toggle.ALREADY_IMPORTED;
            if (picked.remove(item)) return Toggle.REMOVED;
            if (picked.size() >= limit) return Toggle.LIMIT;
            picked.add(item);
            return Toggle.ADDED;
        }

        boolean contains(T item) { return picked.contains(item); }
        int size() { return picked.size(); }
        List<T> picked() { return List.copyOf(picked); }
    }
}
