package org.photowatermark.android;

import android.content.ContentResolver;
import android.graphics.Bitmap;
import android.graphics.ImageDecoder;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.file.Files;

final class NativeRaw {
    private static final long MAX_FILE_BYTES = 512L * 1024 * 1024;
    private static final boolean AVAILABLE = loadLibrary();

    private NativeRaw() {}

    interface TargetSize {
        int[] select(int width, int height);
    }

    // 显影结果和真正生效的显影参数；相机白平衡无效时色温色偏没有生效，留给 8 位引擎。
    record Developed(Bitmap bitmap, RawDevelop applied) {}

    private static boolean loadLibrary() {
        try {
            System.loadLibrary("photo_watermark_raw");
            return true;
        } catch (LinkageError error) {
            Log.w("NativeRaw", "本机 RAW 解码器不可用", error);
            return false;
        }
    }

    static Developed read(ContentResolver resolver, Uri uri, TargetSize selector,
                          RawDevelop develop) throws IOException {
        if (!AVAILABLE) return null;
        try (ParcelFileDescriptor descriptor = resolver.openFileDescriptor(uri, "r", new CancellationSignal())) {
            if (descriptor == null) throw new IOException("无法打开 RAW");
            if (descriptor.getStatSize() > 0) {
                return readDescriptor(descriptor, selector, develop);
            }
        }

        // 云盘等提供方可能给出不可定位的管道，临时存到应用缓存再显影。
        File cached = File.createTempFile("raw_import_", ".raw");
        try {
            try (InputStream stream = resolver.openInputStream(uri);
                 FileOutputStream local = new FileOutputStream(cached)) {
                if (stream == null) throw new IOException("无法读取 RAW");
                byte[] buffer = new byte[64 * 1024];
                long total = 0;
                for (int count; (count = stream.read(buffer)) > 0; ) {
                    total += count;
                    if (total > MAX_FILE_BYTES) throw new IOException("RAW 文件超过显影大小上限");
                    local.write(buffer, 0, count);
                }
            }
            try (ParcelFileDescriptor descriptor = ParcelFileDescriptor.open(cached,
                    ParcelFileDescriptor.MODE_READ_ONLY)) {
                return readDescriptor(descriptor, selector, develop);
            }
        } finally {
            try {
                Files.deleteIfExists(cached.toPath());
            } catch (IOException error) {
                Log.w("NativeRaw", "无法清理 RAW 临时缓存", error);
            }
        }
    }

    static Bitmap thumbnail(ContentResolver resolver, Uri uri, int edge, CancellationSignal signal)
            throws IOException {
        if (!AVAILABLE) return null;
        byte[] jpeg;
        try (ParcelFileDescriptor descriptor = resolver.openFileDescriptor(uri, "r", signal)) {
            if (descriptor == null || descriptor.getStatSize() <= 0) return null;
            long handle = open(descriptor.getFd(), new int[2]);
            if (handle == 0) return null;
            try {
                signal.throwIfCanceled();
                jpeg = embeddedJpeg(handle);
            } finally {
                close(handle);
            }
        }
        if (jpeg == null) return null;
        signal.throwIfCanceled();
        return ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(jpeg)),
                (decoder, info, source) -> {
                    int[] size = WatermarkRules.fitInside(info.getSize().getWidth(), info.getSize().getHeight(), edge);
                    decoder.setTargetSize(size[0], size[1]);
                });
    }

    private static Developed readDescriptor(ParcelFileDescriptor descriptor, TargetSize selector,
                                            RawDevelop develop) throws IOException {
        int[] source = new int[2];
        long handle = open(descriptor.getFd(), source);
        if (handle == 0) throw new IOException("无法打开 RAW 传感器数据");
        float[] camera = new float[4];
        boolean hasCamera = multipliers(handle, camera);
        int temperature = hasCamera ? develop.temperature() : 0;
        int tint = hasCamera ? develop.tint() : 0;
        RawDevelop applied = new RawDevelop(develop.exposure(), temperature, tint, develop.recoverHighlights());
        float[] userMul = hasCamera ? RawDevelop.multipliers(camera, temperature, tint) : null;
        try {
            int[] target = selector.select(source[0], source[1]);
            boolean half = RawFormat.useHalfSize(source[0], source[1], target[0], target[1]);
            try {
                return developOnce(handle, target, half, applied, userMul);
            } catch (OutOfMemoryError failure) {
                // 半尺寸仍不足（预览大多是这种情况），重试同样会失败，直接抛出。
                if (half) throw failure;
                Log.i("NativeRaw", "RAW 全尺寸显影内存不足，改用半尺寸重试", failure);
            }
        } finally {
            close(handle);
        }
        // LibRaw 失败后内部已回收，必须对同一个 fd 重新 open 再试。
        handle = open(descriptor.getFd(), source);
        if (handle == 0) throw new IOException("无法打开 RAW 传感器数据");
        try {
            int[] target = RawFormat.developTarget(source[0], source[1], selector.select(source[0], source[1]), true);
            return developOnce(handle, target, true, applied, userMul);
        } finally {
            close(handle);
        }
    }

    private static Developed developOnce(long handle, int[] target, boolean half, RawDevelop applied,
                                         float[] userMul) throws IOException {
        Bitmap bitmap = Bitmap.createBitmap(target[0], target[1], Bitmap.Config.ARGB_8888);
        try {
            develop(handle, bitmap, half, applied.exposureMultiplier(), userMul, applied.recoverHighlights());
            return new Developed(bitmap, applied);
        } catch (IOException | RuntimeException | Error failure) {
            bitmap.recycle();
            throw failure;
        }
    }

    private static native long open(int fd, int[] dimensions) throws IOException;
    private static native byte[] embeddedJpeg(long handle) throws IOException;
    private static native boolean multipliers(long handle, float[] out);
    private static native void develop(long handle, Bitmap output, boolean halfSize, float exposure,
                                       float[] userMul, boolean recoverHighlights) throws IOException;
    private static native void close(long handle);
}
