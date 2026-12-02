package org.photowatermark.android;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 相册页纯逻辑：把媒体库查询行分组成相册、映射成可筛选的照片条目。
 * 不依赖媒体提供方的返回顺序。
 */
final class AlbumPhotos {
    private AlbumPhotos() {}

    /** 「全部照片」的虚拟桶 ID；真实 bucket_id 是非空数字串，不会冲突。 */
    static final String ALL_BUCKET = "";

    /** 媒体库一行照片，字段由 AlbumMediaSource 从游标读出。 */
    record Row(long id, String name, String mime, long size, long taken, long modified,
               String bucketId, String bucketName) {}

    record Album(String bucketId, String name, long count, long coverId, long coverTime) {}

    /** 拍摄时间缺省时回落到修改时间（秒），统一毫秒比较。 */
    static long photoTime(Row row) {
        return row.taken() > 0 ? row.taken() : row.modified() * 1000;
    }

    /** 第一项为「全部照片」，其余相册按各自的最新封面排序。 */
    static List<Album> albums(List<Row> rows) {
        Map<String, Album> buckets = new HashMap<>();
        Row newest = null;
        for (Row row : rows) {
            long time = photoTime(row);
            if (newest == null || isNewer(time, row.id(), photoTime(newest), newest.id())) newest = row;
            // 没有桶 ID 的照片仍进「全部照片」，避免生成另一个跳到全部照片的入口。
            if (row.bucketId() == null || row.bucketId().isEmpty()) continue;
            Album current = buckets.get(row.bucketId());
            if (current == null) {
                buckets.put(row.bucketId(), new Album(row.bucketId(), albumName(row), 1, row.id(), time));
            } else {
                boolean newCover = isNewer(time, row.id(), current.coverTime(), current.coverId());
                buckets.put(row.bucketId(), new Album(current.bucketId(), newCover ? albumName(row) : current.name(),
                        current.count() + 1, newCover ? row.id() : current.coverId(),
                        newCover ? time : current.coverTime()));
            }
        }
        ArrayList<Album> result = new ArrayList<>(buckets.values());
        result.sort(Comparator.comparingLong(Album::coverTime).thenComparingLong(Album::coverId).reversed());
        if (newest != null) {
            result.add(0, new Album(ALL_BUCKET, "全部照片", rows.size(), newest.id(), photoTime(newest)));
        }
        return result;
    }

    private static boolean isNewer(long time, long id, long otherTime, long otherId) {
        return time > otherTime || (time == otherTime && id > otherId);
    }

    /** 相册名缺失或空白时显示占位名。 */
    static String albumName(Row row) {
        String name = row.bucketName();
        return name == null || name.trim().isEmpty() ? "未命名相册" : name.trim();
    }

    /** 一行 → 照片条目；时间用拍摄时间（供时间排序）。 */
    static FolderPhotos.Entry entry(Row row) {
        FolderPhotos.Kind kind = FolderPhotos.kind(row.name(), row.mime());
        return new FolderPhotos.Entry(String.valueOf(row.id()), row.name(), kind, row.size(), photoTime(row));
    }

    /** 相册内照片条目，套用与文件夹页一致的筛选规则。 */
    static List<FolderPhotos.Entry> photos(List<Row> rows, FolderPhotos.Filter filter) {
        ArrayList<FolderPhotos.Entry> entries = new ArrayList<>();
        for (Row row : rows) entries.add(entry(row));
        return FolderPhotos.visible(entries, filter, FolderPhotos.Order.NEWEST);
    }
}
