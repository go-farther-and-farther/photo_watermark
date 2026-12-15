package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.ContentResolver;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.ImageDecoder;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.os.OperationCanceledException;
import android.util.LruCache;
import android.util.Size;
import android.widget.ImageView;

import java.io.IOException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

final class FolderPreviewLoader {
    private final int edge;
    FolderPreviewLoader() { this(384); }
    FolderPreviewLoader(int edge) { this.edge = edge; }
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(2, 2, 0, TimeUnit.SECONDS,
            new LinkedBlockingQueue<>());
    private final LruCache<Uri, Bitmap> cache = new LruCache<>(12 * 1024 * 1024) {
        @Override protected int sizeOf(Uri uri, Bitmap image) { return image.getAllocationByteCount(); }
    };

    // 复用网格单元格时取消旧任务，图片只绑定到当前的文档 URI。
    @SuppressLint("ViewConstructor")
    final class Preview extends ImageView {
        private Uri uri;
        private boolean raw;
        private boolean attempted;
        private CancellationSignal signal;
        private FutureTask<Void> task;

        Preview(Context context) {
            super(context);
            setScaleType(ScaleType.FIT_CENTER);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        void show(Uri next, boolean isRaw) {
            if (next == null || !next.equals(uri)) {
                cancel();
                uri = next;
                raw = isRaw;
                attempted = false;
                setImageDrawable(null);
            }
            if (isAttachedToWindow()) load();
        }

        @Override protected void onAttachedToWindow() {
            super.onAttachedToWindow();
            load();
        }

        @Override protected void onDetachedFromWindow() {
            cancel();
            attempted = getDrawable() != null;
            super.onDetachedFromWindow();
        }

        @Override public void onStartTemporaryDetach() {
            cancel();
            attempted = getDrawable() != null;
            super.onStartTemporaryDetach();
        }

        @Override public void onFinishTemporaryDetach() {
            super.onFinishTemporaryDetach();
            load();
        }

        private void load() {
            if (uri == null || attempted || worker.isShutdown()) return;
            attempted = true;
            Uri input = uri;
            Bitmap cached = cache.get(input);
            if (cached != null) {
                setImageBitmap(cached);
                return;
            }
            CancellationSignal request = new CancellationSignal();
            signal = request;
            boolean isRaw = raw;
            ContentResolver resolver = getContext().getContentResolver();
            task = new FutureTask<>(() -> {
                Bitmap result = read(resolver, input, isRaw, request, edge);
                if (result != null && !request.isCanceled()) {
                    cache.put(input, result);
                    main.post(() -> {
                        if (!request.isCanceled() && input.equals(uri)) setImageBitmap(result);
                    });
                }
                return null;
            });
            worker.execute(task);
        }

        private void cancel() {
            if (signal != null) signal.cancel();
            if (task != null) {
                task.cancel(false);
                worker.remove(task);
            }
            signal = null;
            task = null;
        }
    }

    static Bitmap read(ContentResolver resolver, Uri uri, boolean raw, CancellationSignal signal, int edge) {
        try {
            if (raw) {
                try {
                    Bitmap image = NativeRaw.thumbnail(resolver, uri, edge, signal);
                    if (image != null) return image;
                } catch (IOException ignored) {
                    // 没有可读取的内嵌预览时让文件提供方尝试生成缩略图。
                }
            }
            try {
                return resolver.loadThumbnail(uri, new Size(edge, edge), signal);
            } catch (IOException missing) {
                if (raw) return null;
                signal.throwIfCanceled();
                return ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, uri),
                        (decoder, info, source) -> {
                            int[] size = WatermarkRules.fitInside(info.getSize().getWidth(), info.getSize().getHeight(), edge);
                            decoder.setTargetSize(size[0], size[1]);
                        });
            }
        } catch (OperationCanceledException ignored) {
            return null;
        } catch (IOException | RuntimeException | OutOfMemoryError ignored) {
            // 相片仍可按名称选择，完整文件在导入后按原有管线解码。
            return null;
        }
    }

    void close() {
        worker.shutdownNow();
        cache.evictAll();
        main.removeCallbacksAndMessages(null);
    }
}
