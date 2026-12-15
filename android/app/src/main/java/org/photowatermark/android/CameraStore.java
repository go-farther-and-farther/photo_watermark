package org.photowatermark.android;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.os.StatFs;
import android.provider.MediaStore;
import android.util.Log;
import android.webkit.MimeTypeMap;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/** 在手机相册中发布未经重编码的原片，与编辑器导出的成片分开。 */
final class CameraStore {
    static final String DIRECTORY = Environment.DIRECTORY_PICTURES + "/相机原片";
    static final String FILE_DIRECTORY = Environment.DIRECTORY_DOWNLOADS + "/相机原片";
    private final ContentResolver resolver;
    private final SharedPreferences history;

    CameraStore(Context context) {
        resolver = context.getContentResolver();
        history = context.getSharedPreferences("camera_imports", Context.MODE_PRIVATE);
    }

    Uri save(CameraSource source, String camera, CameraCatalog.Photo photo) throws IOException {
        if (!photo.equals(source.photo(photo.handle())) || photo.size() <= 0) {
            throw new IOException("照片信息已改变，请刷新后再试");
        }
        // 断线后对象句柄可能变化。时间缺失时不跨会话复用，避免同名文件误判。
        String identity = camera + "/" + photo.storage() + "/" + photo.parent() + "/" + photo.name()
                + "/" + photo.size() + "/" + photo.time();
        String key = UUID.nameUUIDFromBytes(identity.getBytes(StandardCharsets.UTF_8)).toString();
        if (photo.time() > 0) {
            Uri previous = previous(key, photo);
            if (previous != null) return previous;
        }
        long free = new StatFs(Environment.getExternalStorageDirectory().getAbsolutePath()).getAvailableBytes();
        if (free < photo.size() + 32L * 1024 * 1024) throw new IOException("手机剩余空间不足");

        ContentValues values = new ContentValues();
        values.put(MediaStore.Images.Media.DISPLAY_NAME, photo.name());
        values.put(MediaStore.Images.Media.MIME_TYPE, mime(photo));
        String directory = directory(photo);
        values.put(MediaStore.Images.Media.RELATIVE_PATH, directory);
        values.put(MediaStore.Images.Media.IS_PENDING, 1);
        Uri collection = DIRECTORY.equals(directory)
                ? MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                : MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        Uri entry = resolver.insert(collection, values);
        if (entry == null) throw new IOException("无法在手机创建原片");
        boolean published = false;
        try {
            try (ParcelFileDescriptor file = resolver.openFileDescriptor(entry, "rw")) {
                if (file == null || !source.copy(photo.handle(), file) || file.getStatSize() != photo.size()) {
                    throw new IOException("原片传输不完整，请检查数据线或手机空间");
                }
            }
            values.clear();
            values.put(MediaStore.Images.Media.IS_PENDING, 0);
            if (resolver.update(entry, values, null, null) != 1) throw new IOException("原片保存失败");
            published = true;
            if (photo.time() > 0) {
                // 相机编号循环后可能重名，记住系统为新原片实际分配的名称。
                history.edit().putString(key, entry.toString())
                        .putString(key + ".name", PhotoLibrary.displayName(resolver, entry)).apply();
            }
            return entry;
        } finally {
            if (!published) {
                // 仅清理由本次插入、尚未发布的手机端临时项。
                try {
                    resolver.delete(entry, null, null);
                } catch (RuntimeException failure) {
                    Log.w("CameraStore", "未完成的传输等待系统回收", failure);
                }
            }
        }
    }

    private Uri previous(String key, CameraCatalog.Photo photo) {
        String value = history.getString(key, null);
        if (value == null) return null;
        Uri uri = Uri.parse(value);
        String[] columns = {MediaStore.Images.Media.SIZE, MediaStore.Images.Media.RELATIVE_PATH,
                MediaStore.Images.Media.DISPLAY_NAME, MediaStore.Images.Media.IS_PENDING};
        try (Cursor row = resolver.query(uri, columns, null, null, null)) {
            if (row != null && row.moveToFirst() && row.getLong(0) == photo.size()
                    && (directory(photo) + "/").equals(row.getString(1))
                    && history.getString(key + ".name", photo.name()).equalsIgnoreCase(row.getString(2))
                    && row.getInt(3) == 0) return uri;
        } catch (RuntimeException ignored) {
            // 手机原片已被移走或不再可读，重新复制。
        }
        return null;
    }

    // 部分系统不认识 CR3 等后缀，图片集合会拒绝写入。下载集合允许保留相机的原始扩展名。
    static String directory(CameraCatalog.Photo photo) {
        String type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(photo.extension());
        return type != null && type.startsWith("image/") ? DIRECTORY : FILE_DIRECTORY;
    }

    private static String mime(CameraCatalog.Photo photo) {
        String type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(photo.extension());
        if (type != null && type.startsWith("image/")) return type;
        return switch (photo.extension()) {
            case "nef" -> "image/x-nikon-nef";
            case "nrw" -> "image/x-nikon-nrw";
            case "arw" -> "image/x-sony-arw";
            case "cr2" -> "image/x-canon-cr2";
            case "cr3" -> "image/x-canon-cr3";
            case "raf" -> "image/x-fuji-raf";
            case "rw2" -> "image/x-panasonic-rw2";
            case "hif", "heif" -> "image/heif";
            case "dng" -> "image/x-adobe-dng";
            case "tif", "tiff" -> "image/tiff";
            default -> "image/x-raw";
        };
    }
}
