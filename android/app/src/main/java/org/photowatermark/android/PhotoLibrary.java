package org.photowatermark.android;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.ColorSpace;
import android.graphics.ImageDecoder;
import android.graphics.Matrix;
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

    record Metadata(String make, String model, String parameters, Map<String, String> shootingTags, String captured) {
        Metadata(String make, String model, String parameters, Map<String, String> shootingTags) {
            this(make, model, parameters, shootingTags, CaptureStamp.read(shootingTags));
        }

        private static final Metadata EMPTY = new Metadata("", "", "", Collections.emptyMap());

        String camera() {
            return WatermarkRules.camera(make, model);
        }
    }

    static final String RAW_NOTE = "拼图包含 RAW · 可在逐张模式查看像素来源";

    static final class UnreadableRawException extends IOException {
        UnreadableRawException(IOException cause) {
            super("无法显影或读取这张 RAW，可先在电脑端转成 JPEG 再导入", cause);
        }
    }

    record Photo(Bitmap bitmap, Metadata metadata, long sourcePixels, RawFormat.DecodeKind decodeKind,
                 int decodedWidth, int decodedHeight, long decodeMs, RawDevelop develop) implements AutoCloseable {
        Photo(Bitmap bitmap, Metadata metadata, long sourcePixels) {
            this(bitmap, metadata, sourcePixels, RawFormat.DecodeKind.NONE, bitmap.getWidth(), bitmap.getHeight(),
                    0, RawDevelop.NONE);
        }

        boolean raw() {
            return decodeKind != RawFormat.DecodeKind.NONE;
        }

        Photo withWatermarkInfo(PhotoWatermarkInfo info) {
            if (info == null) return this;
            // 水印使用手填文字，导出仍可沿用原照片的 EXIF。
            Metadata display = new Metadata(info.make(), info.model(), info.parameters(), metadata.shootingTags(), info.captured());
            return new Photo(bitmap, display, sourcePixels, decodeKind, decodedWidth, decodedHeight, decodeMs, develop);
        }

        double pixelReductionPercent() {
            return ExportSizing.pixelReductionPercent(sourcePixels, (long) bitmap.getWidth() * bitmap.getHeight());
        }

        @Override
        public void close() {
            bitmap.recycle();
        }
    }

    static Photo read(ContentResolver resolver, Uri uri, int maxEdge, RawDevelop develop) throws IOException {
        return readPhoto(resolver, uri, (width, height) -> WatermarkRules.fitInside(width, height, maxEdge), develop);
    }

    static Photo readForExport(ContentResolver resolver, Uri uri, ExportSizing.Frame frame,
                               long budget, int edgeLimit, RawDevelop develop) throws IOException {
        return readForExport(resolver, uri, frame.size, budget, edgeLimit, develop);
    }

    static Photo readForExport(ContentResolver resolver, Uri uri, ExportSizing.FrameSize frame,
                               long budget, int edgeLimit, RawDevelop develop) throws IOException {
        return readPhoto(resolver, uri,
                (width, height) -> ExportSizing.fitPhoto(width, height, frame, budget, edgeLimit), develop);
    }

    private static Photo readPhoto(ContentResolver resolver, Uri uri, SizeSelector selector,
                                   RawDevelop develop) throws IOException {
        int[] dimensions = new int[2];
        RawFormat.DecodeKind[] kind = {RawFormat.DecodeKind.NONE};
        long begin = SystemClock.elapsedRealtime();
        boolean raw = isRaw(resolver, uri, displayName(resolver, uri));
        ExifInterface exif = raw ? readExif(resolver, uri) : null;
        NativeRaw.Developed decoded = decodeBitmap(resolver, uri, raw, exif, develop, (width, height, mime) -> {
            dimensions[0] = width;
            dimensions[1] = height;
            kind[0] = raw ? RawFormat.decodeKind(mime) : RawFormat.DecodeKind.NONE;
            return selector.select(width, height);
        });
        Bitmap bitmap = decoded.bitmap();
        long elapsed = SystemClock.elapsedRealtime() - begin;
        try {
            Metadata metadata = readMetadata(raw ? exif : readExif(resolver, uri));
            // applied 记的是显影阶段真正生效的参数；其余解码路径一律是 NONE。
            return new Photo(bitmap, metadata, (long) dimensions[0] * dimensions[1], kind[0],
                    dimensions[0], dimensions[1], elapsed, decoded.applied());
        } catch (RuntimeException | Error failure) {
            bitmap.recycle();
            throw failure;
        }
    }

    // 返回结果里的 develop 是这张图解码时真正生效的显影参数，调用方据此决定哪些调整留给 8 位引擎。
    static NativeRaw.Developed readBitmap(ContentResolver resolver, Uri uri, int maxEdge, int fillWidth, int fillHeight,
                                          RawDevelop develop) throws IOException {
        boolean raw = isRaw(resolver, uri, displayName(resolver, uri));
        ExifInterface exif = raw ? readExif(resolver, uri) : null;
        return decodeBitmap(resolver, uri, raw, exif, develop, (width, height, mime) -> {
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

    private static NativeRaw.Developed decodeBitmap(ContentResolver resolver, Uri uri, boolean raw,
                                                     ExifInterface rawExif, RawDevelop develop,
                                                     DecodeSizeSelector selector) throws IOException {
        if (raw) {
            try {
                NativeRaw.Developed developed = NativeRaw.read(resolver, uri,
                        (width, height) -> selector.select(width, height, RawFormat.DEVELOPED_MIME), develop);
                if (developed != null) return developed;
            } catch (IOException | OutOfMemoryError failure) {
                Log.i(TAG, "RAW 显影失败，尝试系统兼容解码", failure);
            }
        }
        int orientation = attributeInt(rawExif, ExifInterface.TAG_ORIENTATION);
        int rawWidth = attributeInt(rawExif, ExifInterface.TAG_IMAGE_WIDTH);
        int rawHeight = attributeInt(rawExif, ExifInterface.TAG_IMAGE_LENGTH);
        boolean[] swapAxes = {false};
        try {
            Bitmap bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, uri),
                    (decoder, info, source) -> {
                        String mime = info.getMimeType();
                        int width = info.getSize().getWidth();
                        int height = info.getSize().getHeight();
                        // 系统解出的内嵌 JPEG 可能没有继承 RAW 容器的方向。
                        boolean swap = raw && RawFormat.needsPreviewAxisSwap(mime, orientation,
                                rawWidth, rawHeight, width, height);
                        swapAxes[0] = swap;
                        int[] size = swap ? selector.select(height, width, mime)
                                : selector.select(width, height, mime);
                        if (swap) {
                            decoder.setTargetSize(size[1], size[0]);
                        } else {
                            decoder.setTargetSize(size[0], size[1]);
                        }
                        decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        decoder.setMutableRequired(true);
                        decoder.setTargetColorSpace(ColorSpace.get(ColorSpace.Named.SRGB));
                    });
            return new NativeRaw.Developed(swapAxes[0] ? orientRawPreview(bitmap, orientation) : bitmap,
                    RawDevelop.NONE);
        } catch (IOException error) {
            if (raw) {
                throw new UnreadableRawException(error);
            }
            throw error;
        }
    }

    static Bitmap orientRawPreview(Bitmap bitmap, int orientation) {
        Matrix transform = new Matrix();
        switch (orientation) {
            case ExifInterface.ORIENTATION_ROTATE_90, ExifInterface.ORIENTATION_TRANSPOSE -> transform.setRotate(90);
            case ExifInterface.ORIENTATION_ROTATE_270, ExifInterface.ORIENTATION_TRANSVERSE -> transform.setRotate(-90);
            default -> { return bitmap; }
        }
        if (orientation == ExifInterface.ORIENTATION_TRANSPOSE || orientation == ExifInterface.ORIENTATION_TRANSVERSE) {
            transform.postScale(-1, 1);
        }
        try {
            return Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), transform, false);
        } finally {
            bitmap.recycle();
        }
    }

    private static int attributeInt(ExifInterface exif, String tag) {
        return exif == null ? 0 : exif.getAttributeInt(tag, 0);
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

    private static ExifInterface readExif(ContentResolver resolver, Uri uri) {
        try (InputStream stream = resolver.openInputStream(uri)) {
            return stream == null ? null : new ExifInterface(stream);
        } catch (IOException | RuntimeException error) {
            Log.d(TAG, "照片元数据不可用", error);
            return null;
        }
    }

    private static Metadata readMetadata(ExifInterface exif) {
        if (exif == null) {
            return Metadata.EMPTY;
        }
        return new Metadata(value(exif, ExifInterface.TAG_MAKE), value(exif, ExifInterface.TAG_MODEL),
                WatermarkRules.parameters(
                        exif.getAttributeDouble(ExifInterface.TAG_FOCAL_LENGTH, 0),
                        exif.getAttributeDouble(ExifInterface.TAG_F_NUMBER, 0),
                        exif.getAttributeDouble(ExifInterface.TAG_EXPOSURE_TIME, 0),
                        exif.getAttributeInt(ExifInterface.TAG_PHOTOGRAPHIC_SENSITIVITY, 0)),
                PhotoExif.collect(exif::getAttribute));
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

    static long fileSize(ContentResolver resolver, Uri uri) {
        try (Cursor cursor = resolver.query(uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            return cursor != null && cursor.moveToFirst() && !cursor.isNull(0) ? cursor.getLong(0) : 0;
        } catch (RuntimeException failure) {
            return 0;
        }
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
