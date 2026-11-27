package org.photowatermark.android;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.ColorSpace;
import android.graphics.ImageDecoder;
import android.net.Uri;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.util.Log;

import androidx.exifinterface.media.ExifInterface;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Collections;
import java.util.Map;

final class PhotoLibrary {
    static final String ALBUM_NAME = "照片水印";
    private static final String TAG = "PhotoLibrary";

    private PhotoLibrary() {}

    record Metadata(String make, String model, String parameters, Map<String, String> shootingTags) {
        private static final Metadata EMPTY = new Metadata("", "", "", Collections.emptyMap());

        String camera() {
            return WatermarkRules.camera(make, model);
        }
    }

    static final String RAW_NOTE = "拼图中的 RAW 由系统解码";

    static final class UnreadableRawException extends IOException {
        UnreadableRawException(IOException cause) {
            super("系统无法读取这张 RAW，可先在电脑端显影再导入", cause);
        }
    }

    record Photo(Bitmap bitmap, Metadata metadata, long sourcePixels, RawFormat.DecodeKind decodeKind,
                 int decodedWidth, int decodedHeight, long decodeMs) implements AutoCloseable {
        Photo(Bitmap bitmap, Metadata metadata, long sourcePixels) {
            this(bitmap, metadata, sourcePixels, RawFormat.DecodeKind.NONE, bitmap.getWidth(), bitmap.getHeight(), 0);
        }

        boolean raw() {
            return decodeKind != RawFormat.DecodeKind.NONE;
        }

        double pixelReductionPercent() {
            return ExportSizing.pixelReductionPercent(sourcePixels, (long) bitmap.getWidth() * bitmap.getHeight());
        }

        @Override
        public void close() {
            bitmap.recycle();
        }
    }

    static Photo read(ContentResolver resolver, Uri uri, int maxEdge) throws IOException {
        return readPhoto(resolver, uri, (width, height) -> WatermarkRules.fitInside(width, height, maxEdge));
    }

    static Photo readForExport(ContentResolver resolver, Uri uri, ExportSizing.Frame frame,
                               long budget, int edgeLimit) throws IOException {
        return readPhoto(resolver, uri,
                (width, height) -> ExportSizing.fitPhoto(width, height, frame, budget, edgeLimit));
    }

    private static Photo readPhoto(ContentResolver resolver, Uri uri, SizeSelector selector) throws IOException {
        int[] dimensions = new int[2];
        RawFormat.DecodeKind[] kind = {RawFormat.DecodeKind.NONE};
        long begin = SystemClock.elapsedRealtime();
        boolean raw = isRaw(resolver, uri, displayName(resolver, uri));
        Bitmap bitmap = decodeBitmap(resolver, uri, raw, (width, height, mime) -> {
            dimensions[0] = width;
            dimensions[1] = height;
            kind[0] = raw ? RawFormat.decodeKind(mime) : RawFormat.DecodeKind.NONE;
            return selector.select(width, height);
        });
        long elapsed = SystemClock.elapsedRealtime() - begin;
        try {
            return new Photo(bitmap, readMetadata(resolver, uri), (long) dimensions[0] * dimensions[1], kind[0],
                    dimensions[0], dimensions[1], elapsed);
        } catch (RuntimeException | Error failure) {
            bitmap.recycle();
            throw failure;
        }
    }

    static Bitmap readBitmap(ContentResolver resolver, Uri uri, int maxEdge, int fillWidth, int fillHeight)
            throws IOException {
        return decodeBitmap(resolver, uri, isRaw(resolver, uri, displayName(resolver, uri)), (width, height, mime) -> {
            int limit = maxEdge;
            if (fillWidth > 0 && fillHeight > 0) {
                // 按格子的宽高估算裁切所需的解码尺寸。
                double scale = Math.max((double) fillWidth / width, (double) fillHeight / height);
                int needed = (int) Math.ceil(Math.max(width, height) * scale);
                limit = Math.min(maxEdge, needed);
            }
            return WatermarkRules.fitInside(width, height, limit);
        });
    }

    private interface SizeSelector {
        int[] select(int width, int height);
    }

    private interface DecodeSizeSelector {
        int[] select(int width, int height, String mime);
    }

    private static Bitmap decodeBitmap(ContentResolver resolver, Uri uri, boolean raw, DecodeSizeSelector selector)
            throws IOException {
        // ImageDecoder 已处理 EXIF 方向，预览和导出都直接使用转正后的像素。
        try {
            return ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, uri),
                    (decoder, info, source) -> {
                        String mime = info.getMimeType();
                        if (!raw && !"image/jpeg".equals(mime) && !"image/png".equals(mime)) {
                            throw new IllegalArgumentException("可导入 JPEG、PNG 或系统支持的 RAW");
                        }
                        int[] size = selector.select(info.getSize().getWidth(), info.getSize().getHeight(), mime);
                        decoder.setTargetSize(size[0], size[1]);
                        decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        decoder.setMutableRequired(true);
                        decoder.setTargetColorSpace(ColorSpace.get(ColorSpace.Named.SRGB));
                    });
        } catch (IOException error) {
            if (raw) {
                throw new UnreadableRawException(error);
            }
            throw error;
        }
    }

    static boolean isRaw(ContentResolver resolver, Uri uri, String name) {
        if (RawFormat.matches(name, null)) {
            return true;
        }
        try {
            return RawFormat.matches(name, resolver.getType(uri));
        } catch (RuntimeException error) {
            Log.d(TAG, "无法读取照片格式", error);
            return false;
        }
    }

    private static Metadata readMetadata(ContentResolver resolver, Uri uri) {
        try (InputStream stream = resolver.openInputStream(uri)) {
            if (stream == null) {
                return Metadata.EMPTY;
            }
            ExifInterface exif = new ExifInterface(stream);
            return new Metadata(value(exif, ExifInterface.TAG_MAKE), value(exif, ExifInterface.TAG_MODEL),
                    WatermarkRules.parameters(
                            exif.getAttributeDouble(ExifInterface.TAG_FOCAL_LENGTH, 0),
                            exif.getAttributeDouble(ExifInterface.TAG_F_NUMBER, 0),
                            exif.getAttributeDouble(ExifInterface.TAG_EXPOSURE_TIME, 0),
                            exif.getAttributeInt(ExifInterface.TAG_PHOTOGRAPHIC_SENSITIVITY, 0)),
                    PhotoExif.collect(exif::getAttribute));
        } catch (IOException | RuntimeException error) {
            Log.d(TAG, "照片元数据不可用", error);
            return Metadata.EMPTY;
        }
    }

    private static String value(ExifInterface exif, String tag) {
        String value = exif.getAttribute(tag);
        return value == null ? "" : value.replaceAll("\\s+", " ").trim();
    }

    static String displayName(ContentResolver resolver, Uri uri) {
        try (Cursor cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME},
                null, null, null)) {
            if (cursor != null && cursor.moveToFirst() && !cursor.isNull(0)) {
                String value = cursor.getString(0);
                if (!value.trim().isEmpty()) {
                    return value;
                }
            }
        } catch (RuntimeException error) {
            Log.d(TAG, "无法读取照片名称", error);
        }
        return "照片";
    }

    static Uri saveImage(ContentResolver resolver, Bitmap bitmap, String sourceName, ExportOptions options,
                         Map<String, String> shootingTags) throws IOException {
        ExportOptions.Format format = options.format();
        ContentValues values = new ContentValues();
        values.put(MediaStore.Images.Media.DISPLAY_NAME, outputName(sourceName, format.extension));
        values.put(MediaStore.Images.Media.MIME_TYPE, format.mime);
        values.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + ALBUM_NAME);
        values.put(MediaStore.Images.Media.IS_PENDING, 1);
        Uri entry = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
        if (entry == null) {
            throw new IOException("无法在相册中创建文件");
        }
        boolean published = false;
        try {
            try (OutputStream stream = resolver.openOutputStream(entry)) {
                Bitmap.CompressFormat encoder = format == ExportOptions.Format.PNG
                        ? Bitmap.CompressFormat.PNG : Bitmap.CompressFormat.JPEG;
                if (stream == null || !bitmap.compress(encoder, options.jpegQuality(), stream)) {
                    throw new IOException("图片编码失败");
                }
            }
            Map<String, String> attributes = PhotoExif.forOutput(shootingTags, bitmap.getWidth(),
                    bitmap.getHeight(), options.keepExif());
            if (!attributes.isEmpty()) {
                writeExif(resolver, entry, attributes);
            }
            values.clear();
            values.put(MediaStore.Images.Media.IS_PENDING, 0);
            if (resolver.update(entry, values, null, null) != 1) {
                throw new IOException("无法发布到相册");
            }
            published = true;
            return entry;
        } finally {
            if (!published) {
                try {
                    resolver.delete(entry, null, null);
                } catch (RuntimeException error) {
                    Log.w(TAG, "未能移除本次导出的未完成图片", error);
                }
            }
        }
    }

    private static void writeExif(ContentResolver resolver, Uri entry, Map<String, String> attributes)
            throws IOException {
        try (ParcelFileDescriptor file = resolver.openFileDescriptor(entry, "rw")) {
            if (file == null) {
                throw new IOException("无法写入拍摄信息");
            }
            ExifInterface exif = new ExifInterface(file.getFileDescriptor());
            for (Map.Entry<String, String> attribute : attributes.entrySet()) {
                exif.setAttribute(attribute.getKey(), attribute.getValue());
            }
            exif.saveAttributes();
        } catch (IOException error) {
            throw new IOException("无法写入拍摄信息", error);
        }
    }

    private static String outputName(String sourceName, String extension) {
        String name = sourceName.replaceFirst("\\.[^.]+$", "")
                .replaceAll("[\\p{Cntrl}/\\\\:*?\"<>|]", "_").trim();
        if (name.isEmpty() || name.startsWith(".")) {
            name = "照片" + name.replace('.', '_');
        }
        int end = name.offsetByCodePoints(0, Math.min(48, name.codePointCount(0, name.length())));
        return name.substring(0, end) + "_watermark" + extension;
    }
}
