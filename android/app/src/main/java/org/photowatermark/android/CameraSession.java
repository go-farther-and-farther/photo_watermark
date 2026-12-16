package org.photowatermark.android;

import android.content.Context;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.util.LruCache;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

import org.photowatermark.android.CameraCatalog.Photo;

/** 同一相机一次只发一条指令。按页读元数据，让可见缩略图和用户选中的原片能插队。 */
final class CameraSession {
    record Page(List<Photo> photos, List<Photo> added, boolean hasPrevious,
                int remaining, int skipped, boolean saveFailed) {}

    interface Listener {
        void connected(String camera);
        void failed(String message);
        void listed(Page page);
        void progress(String message);
        void saved(Photo photo, Uri uri);
        void stopped(String error);
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ScheduledExecutorService io = Executors.newSingleThreadScheduledExecutor();
    private final CameraSource source;
    private final CameraStore store;
    private final File historyRoot;
    private CameraReadHistory history;
    private final Listener listener;
    private final LruCache<Photo, Bitmap> thumbnails = new LruCache<>(8 * 1024 * 1024) {
        @Override protected int sizeOf(Photo key, Bitmap value) { return value.getAllocationByteCount(); }
    };
    private final Set<Photo> missing = new HashSet<>();
    private String camera;
    private volatile int generation;
    private volatile boolean closed;
    private volatile boolean stopRequested;
    private boolean transferring;

    CameraSession(Context context, CameraSource source, Listener listener) {
        this.source = source;
        this.listener = listener;
        store = new CameraStore(context.getApplicationContext());
        historyRoot = context.getNoBackupFilesDir();
    }

    private void post(int task, Runnable action) {
        main.post(() -> {
            if (!closed && generation == task) action.run();
        });
    }

    void open() {
        int task = ++generation;
        io.execute(() -> {
            try {
                camera = source.open();
                history = new CameraReadHistory(historyRoot, source.historyKey());
                post(task, () -> listener.connected(camera));
            } catch (IOException | RuntimeException error) {
                post(task, () -> listener.failed(reason(error)));
            }
        });
    }

    void scan() {
        int task = ++generation;
        io.execute(() -> {
            try {
                int[] handles = source.handles();
                readPage(task, handles, handles.length, 0, history.begin());
            } catch (IOException | RuntimeException error) {
                post(task, () -> listener.failed(reason(error)));
            }
        });
    }

    private void readPage(int task, int[] handles, int end, int skipped, CameraCatalog.Scan scan) {
        ArrayList<Photo> chunk = new ArrayList<>();
        ArrayList<Photo> added = new ArrayList<>();
        int start = Math.max(0, end - 40);
        for (int i = end - 1; i >= start; i--) {
            if (generation != task) return;
            try {
                Photo photo = source.photo(handles[i]);
                if (photo != null && photo.size() > 0) {
                    chunk.add(photo);
                    if (scan.add(photo, source.isFolder())) added.add(photo);
                } else if (photo != null) skipped++;
            } catch (IOException | RuntimeException busy) {
                skipped++;
            }
        }
        if (generation != task) return;
        // 相机忙、拔线、切到导入或未读完时不能用半份清单覆盖上次记录。
        boolean saveFailed = start == 0 && skipped == 0 && !history.save(scan);
        Page page = new Page(chunk, added, scan.hasPrevious(), start, skipped, saveFailed);
        post(task, () -> {
            listener.listed(page);
            if (start > 0 && generation == task) io.execute(() -> readPage(task, handles, start, page.skipped(), scan));
        });
    }

    Future<?> thumbnail(Photo photo, Consumer<Bitmap> show) {
        int task = generation;
        if (closed || transferring) return null;
        return io.submit(() -> {
            if (generation != task) return;
            Bitmap bitmap = thumbnails.get(photo);
            if (bitmap == null && !missing.contains(photo)) {
                try {
                    bitmap = source.thumbnail(photo.handle());
                } catch (RuntimeException | OutOfMemoryError ignored) {
                    // 无缩略图时仍可按文件名、大小和拍摄时间选片。
                }
                if (bitmap == null) missing.add(photo);
                else thumbnails.put(photo, bitmap);
            }
            Bitmap result = bitmap;
            post(task, () -> show.accept(result));
        });
    }

    void importSelected(List<Photo> chosen) {
        int task = begin();
        io.execute(() -> {
            int index = 0;
            for (Photo photo : chosen) {
                if (stopRequested) break;
                try {
                    receive(task, photo, (++index) + " / " + chosen.size() + "   ");
                } catch (IOException | RuntimeException failure) {
                    finish(task, photo.name() + " · " + reason(failure));
                    return;
                }
            }
            finish(task, "");
        });
    }

    void watch(CameraCatalog.Filter filter) {
        int task = begin();
        io.execute(() -> {
            try {
                CameraCatalog.Watch watch = new CameraCatalog.Watch(filter, source.handles());
                post(task, () -> listener.progress("已就绪，等待新拍的照片"));
                poll(task, watch, 0);
            } catch (IOException | RuntimeException error) {
                finish(task, reason(error));
            }
        });
    }

    private void poll(int task, CameraCatalog.Watch watch, int failures) {
        if (stopRequested || task != generation) return;
        try {
            IOException busy = null;
            for (int handle : watch.pending(source.handles())) {
                if (stopRequested) return;
                Photo photo;
                try {
                    photo = source.photo(handle);
                    if (photo != null && photo.size() <= 0) throw new IOException("相机还在写卡");
                } catch (IOException pending) {
                    // 连拍时先接收已经写好的文件，下一轮再读尚未就绪的文件。
                    busy = pending;
                    continue;
                }
                if (photo != null && watch.filter.accepts(photo)) {
                    receive(task, photo, "正在接收  ");
                    post(task, () -> listener.progress("已保存，等待下一张"));
                }
                watch.done(handle);
            }
            if (busy != null) throw busy;
            if (failures > 0) post(task, () -> listener.progress("连接已恢复，等待新照片"));
            failures = 0;
        } catch (IOException | RuntimeException error) {
            String message = reason(error);
            if (++failures >= 3) {
                finish(task, message + "，请刷新检查未收照片");
                return;
            }
            post(task, () -> listener.progress(message + "，正在重试"));
        }
        int retry = failures;
        if (!stopRequested) io.schedule(() -> poll(task, watch, retry), 2, TimeUnit.SECONDS);
    }

    private int begin() {
        stopRequested = false;
        transferring = true;
        return ++generation;
    }

    private void receive(int task, Photo photo, String prefix) throws IOException {
        post(task, () -> listener.progress(prefix + photo.name() + "  ·  " + photo.sizeText()));
        Uri original = store.save(source, camera, photo);
        post(task, () -> listener.saved(photo, original));
    }

    private void finish(int task, String error) {
        post(task, () -> {
            if (!transferring) return;
            transferring = false;
            listener.stopped(error);
        });
    }

    void stop() {
        if (!transferring || stopRequested) return;
        stopRequested = true;
        int task = generation;
        // 排到当前原片之后，确保最后一次成功回调先于“停止”到达界面。
        io.execute(() -> finish(task, ""));
    }

    void close() {
        closed = true;
        generation++;
        stopRequested = true;
        io.execute(source::close);
        io.shutdown();
    }

    private static String reason(Exception error) {
        Log.w("CameraSession", "相机读取异常", error);
        return error instanceof IOException && error.getMessage() != null ? error.getMessage()
                : "无法读取相机，请检查 USB 授权、数据线和手机空间";
    }
}
