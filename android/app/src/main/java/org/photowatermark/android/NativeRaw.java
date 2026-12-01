package org.photowatermark.android;

import android.content.ContentResolver;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;

final class NativeRaw {
    private static final long MAX_FILE_BYTES = 512L * 1024 * 1024;
    private static final boolean AVAILABLE = loadLibrary();

    private NativeRaw() {}

    interface TargetSize {
        int[] select(int width, int height);
    }

    private static boolean loadLibrary() {
        try {
            System.loadLibrary("photo_watermark_raw");
            return true;
        } catch (LinkageError error) {
            Log.w("NativeRaw", "本机 RAW 解码器不可用", error);
            return false;
        }
    }

    static Bitmap read(ContentResolver resolver, Uri uri, TargetSize selector) throws IOException {
        if (!AVAILABLE) return null;
        try (ParcelFileDescriptor descriptor = resolver.openFileDescriptor(uri, "r", new CancellationSignal())) {
            if (descriptor == null) throw new IOException("无法打开 RAW");
            if (descriptor.getStatSize() > 0) {
                return readDescriptor(descriptor, selector);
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
                return readDescriptor(descriptor, selector);
            }
        } finally {
            try {
                Files.deleteIfExists(cached.toPath());
            } catch (IOException error) {
                Log.w("NativeRaw", "无法清理 RAW 临时缓存", error);
            }
        }
    }

    private static Bitmap readDescriptor(ParcelFileDescriptor descriptor, TargetSize selector) throws IOException {
        int[] source = new int[2];
        long handle = open(descriptor.getFd(), source);
        if (handle == 0) throw new IOException("无法打开 RAW 传感器数据");
        try {
            int[] target = selector.select(source[0], source[1]);
            boolean half = RawFormat.useHalfSize(source[0], source[1], target[0], target[1]);
            try {
                return developOnce(handle, target, half);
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
            return developOnce(handle, target, true);
        } finally {
            close(handle);
        }
    }

    private static Bitmap developOnce(long handle, int[] target, boolean half) throws IOException {
        Bitmap bitmap = Bitmap.createBitmap(target[0], target[1], Bitmap.Config.ARGB_8888);
        try {
            develop(handle, bitmap, half);
            return bitmap;
        } catch (IOException | RuntimeException | Error failure) {
            bitmap.recycle();
            throw failure;
        }
    }

    private static native long open(int fd, int[] dimensions) throws IOException;
    private static native void develop(long handle, Bitmap output, boolean halfSize) throws IOException;
    private static native void close(long handle);
}
