package org.photowatermark.android;

import android.app.Instrumentation;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.res.XmlResourceParser;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.view.View;
import android.view.inspector.WindowInspector;
import android.widget.GridView;
import android.widget.ImageView;
import android.widget.ListView;
import android.widget.TextView;

import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.After;
import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Predicate;
import org.xmlpull.v1.XmlPullParser;

import static org.junit.Assert.*;
import static org.photowatermark.android.EditorScreenTest.find;

/** 只替换 USB 端，用合成照片走真实的选片页面、媒体库和编辑器。 */
public class CameraImportTest {
    private final Instrumentation runner = InstrumentationRegistry.getInstrumentation();
    private final Context context = runner.getTargetContext();
    private final ContentResolver resolver = context.getContentResolver();
    private final String prefix = "T" + UUID.randomUUID().toString().substring(0, 12);
    private final FakeCamera fake = new FakeCamera();
    private MainActivity activity;
    private View root;

    private final class FakeCamera implements CameraSource {
        final byte[] jpeg = picture();
        final List<Integer> copied = new CopyOnWriteArrayList<>();
        volatile int count = 12;
        volatile boolean truncate;
        volatile int busy;
        volatile int failCopy;
        long offset;
        String rawSuffix = ".NEF";
        int rawBlocks = 48;

        @Override public String open() { return "Nikon Z7（模拟）"; }
        @Override public String historyKey() { return "test/" + prefix; }

        @Override public int[] handles() {
            int[] ids = new int[count];
            for (int i = 0; i < ids.length; i++) ids[i] = i + 1;
            return ids;
        }

        @Override public CameraCatalog.Photo photo(int id) throws IOException {
            if (busy == id) {
                busy = 0;
                throw new IOException("模拟相机写卡");
            }
            boolean raw = id % 2 == 0;
            return CameraCatalog.photo(id, 0x10001, 8, prefix + (id + 1) / 2 + (raw ? rawSuffix : ".JPG"),
                    raw ? rawBlocks * 1024L * 1024 : jpeg.length, 1720000000000L + id * 1000L + offset);
        }

        @Override public Bitmap thumbnail(int id) { return BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length); }

        @Override public boolean copy(int id, ParcelFileDescriptor destination) throws IOException {
            copied.add(id);
            if (failCopy == id) throw new IOException("模拟拔线");
            try (FileOutputStream stream = new ParcelFileDescriptor.AutoCloseOutputStream(destination.dup())) {
                if (id % 2 == 0) {
                    byte[] block = new byte[1024 * 1024];
                    for (int i = 0; i < rawBlocks; i++) stream.write(block);
                } else {
                    stream.write(jpeg, 0, jpeg.length - (truncate ? 1 : 0));
                }
            }
            return true;
        }

        @Override public void close() {}
    }

    private static byte[] picture() {
        Bitmap bitmap = Bitmap.createBitmap(1200, 800, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(bitmap);
        canvas.drawColor(0xff315169);
        Paint brush = new Paint();
        brush.setColor(0xffedc270);
        canvas.drawCircle(790, 310, 180, brush);
        brush.setColor(0xff182735);
        canvas.drawCircle(300, 1800, 1450, brush);
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        bitmap.compress(Bitmap.CompressFormat.JPEG, 95, output);
        bitmap.recycle();
        return output.toByteArray();
    }

    private List<Uri> testFiles() {
        List<Uri> uris = new ArrayList<>();
        Uri images = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        try (Cursor cursor = resolver.query(images, new String[]{"_id"},
                "_display_name LIKE ? AND relative_path IN (?, ?)", new String[]{prefix + "%",
                        CameraStore.DIRECTORY + "/", CameraStore.FILE_DIRECTORY + "/"}, null)) {
            while (cursor.moveToNext()) uris.add(Uri.withAppendedPath(images, cursor.getString(0)));
        }
        return uris;
    }

    @After public void clean() {
        if (activity != null) runner.runOnMainSync(activity::finish);
        runner.waitForIdleSync();
        for (Uri uri : testFiles()) resolver.delete(uri, null, null);
        CameraReadHistory.path(context.getNoBackupFilesDir(), fake.historyKey()).delete();
    }

    @Test public void largeNefPreservesSuffixSizeAndReusesCompletedCopy() throws IOException {
        CameraStore store = new CameraStore(context);
        Uri raw = store.save(fake, fake.open(), fake.photo(2));
        assertTrue(PhotoLibrary.displayName(resolver, raw).endsWith(".NEF"));
        assertEquals(48L * 1024 * 1024, PhotoLibrary.fileSize(resolver, raw));
        assertEquals(raw, store.save(fake, fake.open(), fake.photo(2)));
        assertEquals(List.of(2), fake.copied);
        resolver.delete(raw, null, null);
        store.save(fake, fake.open(), fake.photo(2));
        assertEquals(List.of(2, 2), fake.copied);
    }

    @Test public void usbLaunchFiltersMatchAllBrandsAndKeepZ7Shortcut() throws Exception {
        EnumSet<CameraBrand> supported = EnumSet.noneOf(CameraBrand.class);
        boolean z7 = false;
        try (XmlResourceParser xml = context.getResources().getXml(R.xml.usb_cameras)) {
            while (xml.next() != XmlPullParser.END_DOCUMENT) {
                if (xml.getEventType() != XmlPullParser.START_TAG || !"usb-device".equals(xml.getName())) continue;
                int vendor = Integer.parseInt(xml.getAttributeValue(null, "vendor-id"));
                if (vendor == 0x04b0 && "1090".equals(xml.getAttributeValue(null, "product-id"))) {
                    z7 = true;
                    continue;
                }
                assertEquals("6", xml.getAttributeValue(null, "class"));
                assertEquals("1", xml.getAttributeValue(null, "subclass"));
                assertEquals("1", xml.getAttributeValue(null, "protocol"));
                supported.add(CameraBrand.find(vendor));
            }
        }
        assertTrue(z7);
        assertEquals(EnumSet.allOf(CameraBrand.class), supported);
    }

    @Test public void allFourBrandsPreserveRawNamesAndBytesOnPhone() throws IOException {
        CameraStore store = new CameraStore(context);
        fake.rawBlocks = 1;
        for (String suffix : List.of(".ARW", ".CR2", ".CR3", ".RAF", ".RW2")) {
            fake.rawSuffix = suffix;
            CameraCatalog.Photo photo = fake.photo(2);
            Uri uri = store.save(fake, "模拟相机", photo);
            assertEquals(photo.name(), PhotoLibrary.displayName(resolver, uri));
            assertTrue(PhotoLibrary.isRaw(resolver, uri, photo.name()));
            assertEquals(photo.size(), PhotoLibrary.fileSize(resolver, uri));
            assertEquals(uri, store.save(fake, "模拟相机", photo));
        }
        assertEquals(5, fake.copied.size());
    }

    @Test public void cameraNumberRolloverDoesNotOverwriteOrRepeatedlyCopy() throws IOException {
        CameraStore store = new CameraStore(context);
        Uri old = store.save(fake, fake.open(), fake.photo(1));
        fake.offset = 86400000;
        Uri next = store.save(fake, fake.open(), fake.photo(1));
        assertNotEquals(old, next);
        assertEquals(next, store.save(fake, fake.open(), fake.photo(1)));
        assertEquals(2, testFiles().size());
        assertEquals(List.of(1, 1), fake.copied);
    }

    @Test public void shortReadDoesNotPublishAndCanRetry() throws IOException {
        CameraStore store = new CameraStore(context);
        fake.truncate = true;
        assertThrows(IOException.class, () -> store.save(fake, fake.open(), fake.photo(1)));
        assertTrue(testFiles().isEmpty());
        fake.truncate = false;
        Uri jpeg = store.save(fake, fake.open(), fake.photo(1));
        try (InputStream stream = resolver.openInputStream(jpeg)) {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            byte[] buffer = new byte[4096];
            int length;
            while ((length = stream.read(buffer)) > 0) bytes.write(buffer, 0, length);
            assertArrayEquals(fake.jpeg, bytes.toByteArray());
        }
    }

    private View await(Predicate<View> predicate) {
        long deadline = SystemClock.uptimeMillis() + 12000;
        AtomicReference<View> result = new AtomicReference<>();
        while (SystemClock.uptimeMillis() < deadline) {
            runner.runOnMainSync(() -> result.set(find(root, v -> v.isShown() && predicate.test(v))));
            if (result.get() != null) return result.get();
            SystemClock.sleep(50);
        }
        throw new AssertionError("未等到预期的相机页面状态");
    }

    private View label(String value) {
        return await(v -> v instanceof TextView text && value.contentEquals(text.getText()));
    }

    private void click(String value) {
        View option = label(value);
        runner.runOnMainSync(() -> assertTrue(option.performClick()));
    }

    private void open() {
        activity = (MainActivity) runner.startActivitySync(new Intent(context, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        root = activity.findViewById(android.R.id.content);
        click("有线相机");
        CameraPage page = (CameraPage) await(v -> v instanceof CameraPage);
        runner.runOnMainSync(() -> page.connect(fake));
        await(v -> v instanceof GridView grid && grid.getCount() == 12);
    }

    @Test public void cameraRecordsAreSourceSpecificAndTruncatedHistoryFallsBackToAll() throws IOException {
        var root = context.getNoBackupFilesDir();
        var first = new CameraReadHistory(root, fake.historyKey());
        var scan = first.begin();
        assertFalse(scan.hasPrevious());
        scan.add(fake.photo(1), false);
        assertTrue(first.save(scan));
        assertFalse(new CameraReadHistory(root, fake.historyKey()).begin().add(fake.photo(1), false));
        assertFalse(new CameraReadHistory(root, fake.historyKey() + "/other").begin().hasPrevious());
        try (var stream = new FileOutputStream(CameraReadHistory.path(root, fake.historyKey()))) {
            stream.write(1);
        }
        assertFalse(first.begin().hasPrevious());
    }

    @Test public void reconnectOnlyListsAdditionsAndRefreshCanRevealTheFullCard() {
        open();
        label("12 张 · 已记录，下次只看新拍");
        CameraPage page = (CameraPage) await(v -> v instanceof CameraPage);
        fake.count = 18;
        runner.runOnMainSync(() -> page.connect(fake));
        label("新拍 6 张 · 共 18 张");
        capture("new-only");
        click("RAW");
        label("新拍 3 张 · 共 18 张");
        click("选最新 3 张");
        click("清空选择");
        click("✓ 只看新拍");
        await(v -> v instanceof GridView grid && grid.getCount() == 9);
        click("刷新");
        label("上次读卡后没有新照片");
        capture("new-empty");
        click("查看全部 18 张");
        await(v -> v instanceof GridView grid && grid.getCount() == 18);
        assertTrue(fake.copied.isEmpty());
    }

    @Test public void incompleteSecondScanPreservesPreviousRecordAcrossMultiplePages() {
        open();
        fake.count = 51;
        fake.busy = 50;
        click("刷新");
        label("新拍 38 张 · 1 项未读，刷新重试");
        click("刷新");
        label("新拍 39 张 · 共 51 张");
        click("JPEG");
        label("新拍 20 张 · 共 51 张");
        assertTrue(fake.copied.isEmpty());
    }

    @Test public void galleryReadsOnlyThumbnailsUntilConfirmed() {
        open();
        click("JPEG");
        GridView grid = (GridView) await(v -> v instanceof GridView g && g.getCount() == 6 && g.getChildCount() > 0);
        runner.runOnMainSync(() -> grid.performItemClick(grid.getChildAt(0), 0, 11));
        assertTrue(fake.copied.isEmpty());
        capture("gallery");
        click("导入并编辑");
        await(v -> v instanceof ImageView image && "照片水印预览".contentEquals(
                v.getContentDescription() == null ? "" : v.getContentDescription()) && image.getDrawable() != null);
        assertEquals(List.of(11), fake.copied);
        assertEquals(1, testFiles().size());
    }

    @Test public void watchSkipsExistingAndRawRetriesBusyThenHandsOffToEditor() {
        open();
        click("边拍边收");
        capture("choice");
        chooseJpeg();
        label("已就绪，等待新拍的照片");
        fake.busy = 15;
        fake.count = 16;
        label("已收 2 张");
        capture("receive");
        click("停止接收");
        label("已停止接收");
        fake.count = 18;
        click("去编辑");
        await(v -> "查看第 1 张照片".equals(v.getContentDescription()));
        assertEquals(List.of(13, 15), fake.copied);
        assertEquals(2, testFiles().size());
    }

    @Test public void failedSecondCopyKeepsFirstFileEditable() {
        open();
        click("JPEG");
        click("选最新 6 张");
        fake.failCopy = 9;
        click("导入并编辑");
        label("导入已停止");
        assertEquals(List.of(11, 9), fake.copied);
        assertEquals(1, testFiles().size());
        click("去编辑");
        await(v -> "照片水印预览".equals(v.getContentDescription()));
    }

    @Test public void reviewCanEditOneOfTheReceivedFrames() {
        open();
        click("边拍边收");
        chooseJpeg();
        label("已就绪，等待新拍的照片");
        fake.count = 16;
        label("已收 2 张");
        click("停止接收");
        label("已停止接收");
        View first = await(v -> ("查看 " + prefix + "7.JPG").equals(v.getContentDescription()));
        runner.runOnMainSync(first::performClick);
        View hero = await(v -> ("单独编辑 " + prefix + "7.JPG").equals(v.getContentDescription()));
        runner.runOnMainSync(hero::performClick);
        await(v -> "照片水印预览".equals(v.getContentDescription()));
        runner.runOnMainSync(() -> assertNull(find(root, v -> v.isShown() && "已选照片".equals(v.getContentDescription()))));
        assertEquals(2, testFiles().size());
    }

    private void chooseJpeg() {
        runner.waitForIdleSync();
        runner.runOnMainSync(() -> {
            for (View window : WindowInspector.getGlobalWindowViews()) {
                ListView choices = (ListView) find(window, v -> v instanceof ListView list && list.isShown()
                        && list.getCount() == 3 && list.getItemAtPosition(0).toString().startsWith("仅 JPEG"));
                if (choices != null) {
                    assertTrue(choices.performItemClick(choices.getChildAt(0), 0, 0));
                    return;
                }
            }
            fail("没有找到接收格式选项");
        });
    }

    private void capture(String name) {
        if (!"true".equals(InstrumentationRegistry.getArguments().getString("cameraScreens"))) return;
        SystemClock.sleep(600);
        Bitmap shot = runner.getUiAutomation().takeScreenshot();
        try (FileOutputStream file = context.openFileOutput(name + ".png", Context.MODE_PRIVATE)) {
            shot.compress(Bitmap.CompressFormat.PNG, 100, file);
        } catch (IOException e) {
            throw new AssertionError(e);
        } finally {
            shot.recycle();
        }
    }
}
