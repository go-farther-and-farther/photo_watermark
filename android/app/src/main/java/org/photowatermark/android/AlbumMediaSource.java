package org.photowatermark.android;

import android.content.ContentResolver;
import android.content.ContentUris;
import android.database.Cursor;
import android.net.Uri;
import android.os.CancellationSignal;
import android.provider.MediaStore;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * 相册页数据源：查询系统媒体库图片表（MediaStore.Images）。
 * 只覆盖系统索引过的图片（JPEG/HEIC/PNG/DNG 等），NEF 这类未索引 RAW 仍走文件夹页。
 * 需要 READ_MEDIA_IMAGES（或部分授权）运行时权限，权限被撤时查询抛 SecurityException。
 */
final class AlbumMediaSource {
    private static final Uri COLLECTION = MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
    private static final String[] COLUMNS = {
            MediaStore.Images.Media._ID, MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.MIME_TYPE, MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.DATE_TAKEN, MediaStore.Images.Media.DATE_MODIFIED,
            MediaStore.Images.Media.BUCKET_ID, MediaStore.Images.Media.BUCKET_DISPLAY_NAME
    };
    // 拍摄时间缺失时回落到修改时间；两者单位不同（毫秒/秒），统一除成秒再比。
    private static final String SORT = "CASE WHEN " + MediaStore.Images.Media.DATE_TAKEN
            + ">0 THEN " + MediaStore.Images.Media.DATE_TAKEN + "/1000 ELSE "
            + MediaStore.Images.Media.DATE_MODIFIED + " END DESC, "
            + MediaStore.Images.Media._ID + " DESC";

    private AlbumMediaSource() {}

    /** bucketId 传 null 查全部照片（相册页「全部照片」）。 */
    static List<AlbumPhotos.Row> photos(ContentResolver resolver, String bucketId,
                                        CancellationSignal signal) throws IOException {
        String selection = bucketId == null ? null : MediaStore.Images.Media.BUCKET_ID + "=?";
        String[] args = bucketId == null ? null : new String[]{bucketId};
        ArrayList<AlbumPhotos.Row> rows = new ArrayList<>();
        try (Cursor cursor = resolver.query(COLLECTION, COLUMNS, selection, args, SORT, signal)) {
            if (cursor == null) throw new IOException("媒体库不可用");
            int id = cursor.getColumnIndexOrThrow(MediaStore.Images.Media._ID);
            int name = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.DISPLAY_NAME);
            int mime = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.MIME_TYPE);
            int size = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.SIZE);
            int taken = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.DATE_TAKEN);
            int modified = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.DATE_MODIFIED);
            int bucket = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.BUCKET_ID);
            int bucketName = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.BUCKET_DISPLAY_NAME);
            while (cursor.moveToNext()) {
                signal.throwIfCanceled();
                String bucketKey = cursor.getString(bucket);
                if (bucketKey == null) bucketKey = "";
                rows.add(new AlbumPhotos.Row(cursor.getLong(id), text(cursor, name),
                        text(cursor, mime), Math.max(0, cursor.getLong(size)),
                        Math.max(0, cursor.getLong(taken)), Math.max(0, cursor.getLong(modified)),
                        bucketKey, text(cursor, bucketName)));
            }
        }
        return rows;
    }

    /** 照片的媒体库 URI，浏览与导入统一用它。 */
    static Uri photoUri(long id) {
        return ContentUris.withAppendedId(COLLECTION, id);
    }

    private static String text(Cursor cursor, int column) {
        String value = cursor.getString(column);
        return value == null ? "" : value;
    }
}
