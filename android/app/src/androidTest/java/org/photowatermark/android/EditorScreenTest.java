package org.photowatermark.android;

import android.app.Instrumentation;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.ContentResolver;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.os.Bundle;
import android.provider.MediaStore;
import android.os.SystemClock;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.ArrayList;
import java.util.List;
import android.content.Intent;
import android.content.ClipData;
import android.net.Uri;
import android.view.View;
import android.view.ViewGroup;
import android.view.MotionEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.RadioButton;
import android.widget.Button;
import android.widget.ImageView;

import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

public class EditorScreenTest {
    @Test
    public void singlePhotoKeepsCanvasStableAndFullPreviewReturnsToTheSameTool() throws Exception {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        ContentResolver resolver = context.getContentResolver();
        Bitmap input = Bitmap.createBitmap(480, 720, Bitmap.Config.ARGB_8888);
        Uri source = PhotoLibrary.saveImage(resolver, input, "自动测试_画布_" + UUID.randomUUID(),
                ExportOptions.DEFAULT, Map.of());
        input.recycle();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String previousHome = prefs.getString("home_styles", null);
        prefs.edit().remove("home_styles").commit();
        String previousStyle = prefs.getString("style", null);
        boolean previousMode = prefs.getBoolean("collage", false);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(editingIntent(context)
                .putExtra(Intent.EXTRA_STREAM, source));
        try {
            View root = editor.findViewById(android.R.id.content);
            ImageView canvas = (ImageView) control(root, "照片水印预览");
            instrumentation.waitForIdleSync();
            int height = canvas.getHeight();
            assertTrue(height > 0);
            assertFalse(control(root, "已选照片").isShown());
            for (String label : List.of("底部参数条", "纯色边框", "参数卡", "无边框")) {
                instrumentation.runOnMainSync(() -> control(root, "水印样式：" + label).performClick());
                instrumentation.waitForIdleSync();
                assertEquals(label, height, canvas.getHeight());
            }
            instrumentation.runOnMainSync(() -> control(root, "更多水印样式").performClick());
            chooseDialogItem(instrumentation, "柔焦框");
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "更多水印样式").isSelected());
                assertEquals(height, canvas.getHeight());
                control(root, "水印样式：无边框").performClick();
            });
            long deadline = SystemClock.uptimeMillis() + 5000;
            while (canvas.getDrawable() == null && SystemClock.uptimeMillis() < deadline) SystemClock.sleep(50);
            instrumentation.runOnMainSync(() -> {
                assertNotNull(canvas.getDrawable());
                control(root, "全屏预览").performClick();
                assertTrue(control(root, "轻触返回编辑").isShown());
                assertFalse(control(root, "样式工具").isShown());
                editor.onBackPressed();
                assertOnlyPanel(root, EditorTool.STYLE);
                assertTrue(control(root, "水印样式：无边框").isSelected());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            prefs.edit().putString("home_styles", previousHome).putString("style", previousStyle)
                    .putBoolean("collage", previousMode).commit();
            resolver.delete(source, null, null);
        }
    }

    @Test
    public void draggingSignatureSavesRelativePositionAcrossToolChanges() throws Exception {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        Map<String, ?> previous = prefs.getAll();
        prefs.edit().putBoolean("collage", false).putString("style", "CUSTOM")
                .putString("signature", "风景如画").putString("text_content", "SIGNATURE")
                .putString("position", "CENTER").remove("custom_text_x").remove("custom_text_y").commit();
        ContentResolver resolver = context.getContentResolver();
        Bitmap input = Bitmap.createBitmap(640, 480, Bitmap.Config.ARGB_8888);
        Uri source = PhotoLibrary.saveImage(resolver, input, "自动测试_签名_" + UUID.randomUUID(),
                ExportOptions.DEFAULT, Map.of());
        input.recycle();
        Bitmap portrait = Bitmap.createBitmap(480, 640, Bitmap.Config.ARGB_8888);
        Uri second = PhotoLibrary.saveImage(resolver, portrait, "自动测试_签名竖图_" + UUID.randomUUID(),
                ExportOptions.DEFAULT, Map.of());
        portrait.recycle();
        Intent intent = new Intent(Intent.ACTION_SEND_MULTIPLE).setClass(context, MainActivity.class)
                .setType("image/jpeg").putParcelableArrayListExtra(Intent.EXTRA_STREAM,
                        new ArrayList<>(List.of(source, second))).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            View root = editor.findViewById(android.R.id.content);
            ImageView canvas = (ImageView) control(root, "照片水印预览");
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "文字工具").performClick());
                assertTrue(control(root, "文字位置：自定义").performClick());
            });
            long deadline = SystemClock.uptimeMillis() + 10000;
            AtomicBoolean ready = new AtomicBoolean();
            while (!ready.get() && SystemClock.uptimeMillis() < deadline) {
                instrumentation.runOnMainSync(() -> ready.set(canvas.getDrawable() != null));
                if (!ready.get()) SystemClock.sleep(25);
            }
            assertTrue("照片预览应已解码", ready.get());

            instrumentation.runOnMainSync(() -> {
                float x = canvas.getWidth() * .5f;
                float y = canvas.getHeight() * .5f;
                long time = SystemClock.uptimeMillis();
                signatureTouch(canvas, time, MotionEvent.ACTION_DOWN, x, y);
                signatureTouch(canvas, time, MotionEvent.ACTION_MOVE, x * 1.3f, y * .8f);
                signatureTouch(canvas, time, MotionEvent.ACTION_CANCEL, x * 1.3f, y * .8f);
                assertEquals(.5f, prefs.getFloat("custom_text_x", -1f), 0f);
                assertEquals(.5f, prefs.getFloat("custom_text_y", -1f), 0f);
                assertFalse(control(root, "撤销签名拖动").isShown());

                signatureTouch(canvas, time, MotionEvent.ACTION_DOWN, x, y);
                signatureTouch(canvas, time, MotionEvent.ACTION_MOVE, x * 1.3f, y * .8f);
                signatureTouch(canvas, time, MotionEvent.ACTION_UP, x * 1.3f, y * .8f);
                View undo = control(root, "撤销签名拖动");
                assertTrue(undo.isShown());
                assertTrue(undo.performClick());
                assertEquals(.5f, prefs.getFloat("custom_text_x", -1f), 0f);
                assertEquals(.5f, prefs.getFloat("custom_text_y", -1f), 0f);

                signatureTouch(canvas, time, MotionEvent.ACTION_DOWN, x, y);
                signatureTouch(canvas, time, MotionEvent.ACTION_MOVE, x * 1.3f, y * .8f);
                signatureTouch(canvas, time, MotionEvent.ACTION_UP, x * 1.3f, y * .8f);
                float savedX = prefs.getFloat("custom_text_x", -1f);
                float savedY = prefs.getFloat("custom_text_y", -1f);
                assertTrue(savedX > .5f && savedX <= 1f);
                assertTrue(savedY >= 0f && savedY < .5f);
                assertTrue(control(root, "文字位置：右下").performClick());
                assertTrue(option(root, "字体").performClick());
                assertTrue(control(root, "选择字体").performClick());
                assertTrue(control(root, "字体：文楷 GB2312").isShown());
                assertTrue(control(root, "返回").performClick());
                assertFalse(control(root, "字体：文楷 GB2312").isShown());
                assertTrue(option(root, "位置").performClick());
                assertTrue(control(root, "文字位置：自定义").performClick());
                assertEquals("CUSTOM", prefs.getString("position", ""));
                assertEquals(savedX, prefs.getFloat("custom_text_x", -1f), 0f);
                assertEquals(savedY, prefs.getFloat("custom_text_y", -1f), 0f);

                assertTrue(option(root, "仅此照片").performClick());
                assertTrue(control(root, "文字位置：左上").performClick());
                assertTrue(control(root, "文字位置：左上").isSelected());
                assertEquals("CUSTOM", prefs.getString("position", ""));
                assertTrue(control(root, "查看第 2 张照片").performClick());
                assertTrue(option(root, "跟随整批").isSelected());
                assertTrue(control(root, "文字位置：自定义").isSelected());
                assertTrue(control(root, "查看第 1 张照片").performClick());
                assertTrue(option(root, "仅此照片").isSelected());
                assertTrue(control(root, "文字位置：左上").isSelected());
                assertTrue(option(root, "跟随整批").performClick());
                assertTrue(control(root, "文字位置：自定义").isSelected());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            SharedPreferences.Editor restore = prefs.edit();
            for (String key : new String[]{"style", "signature", "text_content", "position"}) {
                restore.putString(key, (String) previous.get(key));
            }
            for (String key : new String[]{"custom_text_x", "custom_text_y"}) {
                if (previous.get(key) instanceof Float value) restore.putFloat(key, value);
                else restore.remove(key);
            }
            if (previous.get("collage") instanceof Boolean collage) restore.putBoolean("collage", collage);
            else restore.remove("collage");
            restore.commit();
            resolver.delete(source, null, null);
            resolver.delete(second, null, null);
        }
    }

    @Test
    public void savedSignaturePresetRestoresAllSettingsIncludingTheFreePosition() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        String key = "签名款式测试_" + UUID.randomUUID();
        SharedPreferences prefs = context.getSharedPreferences(key, Context.MODE_PRIVATE);
        try {
            var location = new SignaturePlacement.Location(WatermarkText.Position.CUSTOM,
                    new WatermarkText.Point(.23f, .77f));
            var preset = new SignaturePresets.Preset("风景如画", location, 125, 64,
                    WatermarkText.Content.SIGNATURE, WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Ink.GOLD);
            SignaturePresets.save(prefs, "日落", preset);
            assertEquals(Map.of("日落", preset), SignaturePresets.read(prefs));
        } finally {
            context.deleteSharedPreferences(key);
        }
    }

    @Test
    public void applyingThemeKeepsCurrentPhotoAndEditingTool() throws Exception {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String theme = prefs.getString("editor_theme", null);
        String style = prefs.getString("style", null);
        boolean hadCollage = prefs.contains("collage");
        boolean previousCollage = prefs.getBoolean("collage", false);
        prefs.edit().putString("editor_theme", "MIST").putString("style", "CUSTOM").putBoolean("collage", false).commit();
        ContentResolver resolver = context.getContentResolver();
        Bitmap input = Bitmap.createBitmap(640, 480, Bitmap.Config.ARGB_8888);
        Uri source = PhotoLibrary.saveImage(resolver, input, "自动测试_配色_" + UUID.randomUUID(),
                ExportOptions.DEFAULT, Map.of());
        input.recycle();
        Intent intent = new Intent(Intent.ACTION_SEND).setClass(context, MainActivity.class)
                .setType("image/jpeg").putExtra(Intent.EXTRA_STREAM, source).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "文字工具").performClick());
                assertTrue(control(root, "导出设置").performClick());
                assertTrue(control(root, "界面配色").performClick());
            });
            chooseDialogItem(instrumentation, "夜蓝");
            assertEquals("MIST", prefs.getString("editor_theme", ""));
            chooseDialogItem(instrumentation, "应用");
            instrumentation.runOnMainSync(() -> {
                assertEquals("NIGHT", prefs.getString("editor_theme", ""));
                assertEquals(0xff101522, editor.getWindow().getStatusBarColor());
                editor.onBackPressed();
                assertFalse(control(root, "已选照片").isShown());
                assertTrue(control(root, "全屏预览").isShown());
                assertOnlyPanel(root, EditorTool.TEXT);
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            SharedPreferences.Editor restore = prefs.edit().putString("editor_theme", theme).putString("style", style);
            if (hadCollage) restore.putBoolean("collage", previousCollage);
            else restore.remove("collage");
            restore.commit();
            resolver.delete(source, null, null);
        }
    }

    private static void signatureTouch(ImageView canvas, long time, int action, float x, float y) {
        MotionEvent event = MotionEvent.obtain(time, time, action, x, y, 0);
        try {
            assertTrue(canvas.dispatchTouchEvent(event));
        } finally {
            event.recycle();
        }
    }

    // 使用合成的分享请求进入编辑态，界面测试不需要真实的相册授权。
    private static Intent editingIntent(Context context) {
        return new Intent(context, MainActivity.class).setAction(Intent.ACTION_SEND)
                .setType("image/jpeg").putExtra(Intent.EXTRA_STREAM, Uri.parse("content://example.invalid/photo"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    }

    @Test
    public void oldPreferencesAndPreviousEditsNeverTintNewSelections() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        Map<String, ?> old = prefs.getAll();
        prefs.edit().putString("preset", "CINEMA").putInt("temperature", -33).putInt("tint", -23)
                .putInt("vibrance", -50).putString("tone_panel_mode", "EXPANDABLE")
                .putString("style", "BORDER").putString("home_styles", "STRIP,BORDER").commit();
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(editingIntent(context));
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                Button tone = (Button) control(root, "调色工具");
                assertEquals("调色", tone.getText().toString());
                assertTrue(control(root, "组合方案").isShown());
                assertTrue(tone.performClick());
                assertTrue(option(root, "原色").isSelected());
                assertTrue(option(root, "冷色").performClick());
                assertEquals("已调色", tone.getText().toString());
                Intent photo = new Intent().setData(Uri.parse("content://example.invalid/second"));
                editor.onActivityResult(MainActivity.PICK_PHOTOS, MainActivity.RESULT_CANCELED, null);
                editor.onActivityResult(MainActivity.APPEND_PHOTOS, MainActivity.RESULT_OK, photo);
                assertTrue(option(root, "冷色").isSelected());
                assertTrue(control(root, "撤销调色").isEnabled());
                editor.onActivityResult(MainActivity.PICK_PHOTOS, MainActivity.RESULT_OK, photo);
                assertTrue(option(root, "原色").isSelected());
                assertEquals("调色", tone.getText().toString());
                assertFalse(control(root, "撤销调色").isEnabled());
                assertFalse(control(root, "重做调色").isEnabled());
                assertTrue(control(root, "水印样式：纯色边框").isSelected());
                assertTrue(option(root, "冷色").performClick());
                editor.onNewIntent(new Intent(Intent.ACTION_MAIN));
                assertEquals("已调色", tone.getText().toString());
                editor.onNewIntent(editingIntent(context));
                assertEquals("调色", tone.getText().toString());
                assertTrue(control(root, "水印样式：纯色边框").isShown());
                assertFalse(control(root, "撤销调色").isEnabled());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            SharedPreferences.Editor restore = prefs.edit();
            for (String key : List.of("preset", "tone_panel_mode", "style", "home_styles")) {
                restore.putString(key, (String) old.get(key));
            }
            for (String key : List.of("temperature", "tint", "vibrance")) {
                if (old.get(key) instanceof Integer value) restore.putInt(key, value);
                else restore.remove(key);
            }
            if (old.get("collage") instanceof Boolean value) restore.putBoolean("collage", value);
            else restore.remove("collage");
            restore.commit();
        }
    }

    @Test
    public void tonePanelMovesBetweenModesAndReturnsToPreviousTool() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String previous = prefs.getString("tone_panel_mode", null);
        prefs.edit().remove("tone_panel_mode").commit();
        Intent intent = editingIntent(context);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "调色工具").performClick());
                assertOnlyPanel(root, EditorTool.FILTER);
                View expand = control(root, "展开调色面板");
                assertTrue(expand.performClick());
                assertTrue(control(root, "收起调色面板").isShown());
                assertFalse(control(root, "样式工具").isShown());
                assertTrue(control(root, "导出设置").isShown());
                editor.onBackPressed();
                assertTrue(control(root, "导出设置").isShown());
                assertTrue(option(root, "颜色").performClick());
                assertTrue(option(root, "颜色混合").performClick());
                assertTrue(control(root, "收起调色面板").isShown());
                editor.onBackPressed();
                assertTrue(control(root, "导出设置").performClick());
                assertFalse(control(root, "照片水印预览").isShown());
                assertTrue(control(root, "调色面板样式").performClick());
            });
            chooseDialogItem(instrumentation, "钉住加高");
            instrumentation.runOnMainSync(() -> {
                editor.onBackPressed();
                assertOnlyPanel(root, EditorTool.FILTER);
                assertFalse(control(root, "展开调色面板").isShown());
                assertTrue(control(root, "导出设置").performClick());
                assertTrue(control(root, "调色面板样式").performClick());
            });
            chooseDialogItem(instrumentation, "全屏调色页");
            instrumentation.runOnMainSync(() -> {
                editor.onBackPressed();
                assertTrue(control(root, "调色预览").isShown());
                option(root, "预设").performClick();
                assertTrue(option(root, "清透").isShown());
                assertTrue(option(root, "清透").performClick());
                assertTrue(option(root, "清透").isSelected());
                control(root, "撤销调色").performClick();
                editor.onBackPressed();
                assertFalse(control(root, "调色预览").isShown());
                assertTrue(control(root, "照片水印预览").isShown());
                assertEquals(TonePanelMode.FULLSCREEN.name(), prefs.getString("tone_panel_mode", ""));
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            prefs.edit().putString("tone_panel_mode", previous).commit();
        }
    }

    private static void chooseDialogItem(Instrumentation instrumentation, String label) {
        instrumentation.waitForIdleSync();
        // 窗口切换时，主线程空闲可能早于无障碍树就绪。
        long deadline = SystemClock.uptimeMillis() + 4000;
        while (SystemClock.uptimeMillis() < deadline) {
            AccessibilityNodeInfo root = instrumentation.getUiAutomation().getRootInActiveWindow();
            if (root != null && clickDialogItem(root, label)) {
                instrumentation.waitForIdleSync();
                return;
            }
            SystemClock.sleep(50);
        }
        throw new AssertionError(label);
    }

    private static boolean clickDialogItem(AccessibilityNodeInfo root, String label) {
        for (AccessibilityNodeInfo node : root.findAccessibilityNodeInfosByText(label)) {
            AccessibilityNodeInfo option = node.isClickable() ? node : node.getParent();
            if (option != null && option.isClickable() && option.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                return true;
            }
        }
        return false;
    }

    @Test
    public void addingCurvePointExpandsDockAndCanBeUndone() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String previousMode = prefs.getString("tone_panel_mode", null);
        String previousCurves = prefs.getString("tone_curves", null);
        prefs.edit().putString("tone_panel_mode", "EXPANDABLE").remove("tone_curves").commit();
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(editingIntent(context));
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "调色工具").performClick());
                assertTrue(option(root, "曲线").performClick());
                assertTrue(control(root, "收起调色面板").isShown());
                assertFalse(control(root, "撤销调色").isEnabled());
            });
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                View plot = control(root, "RGB 点曲线");
                assertTrue(plot.getWidth() > 0);
                long time = SystemClock.uptimeMillis();
                for (int action : new int[]{MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP}) {
                    MotionEvent event = MotionEvent.obtain(time, time, action,
                            plot.getWidth() * .5f, plot.getHeight() * .6f, 0);
                    try {
                        assertTrue(plot.dispatchTouchEvent(event));
                    } finally {
                        event.recycle();
                    }
                }
                View undo = control(root, "撤销调色");
                assertTrue(undo.isEnabled());
                assertTrue(undo.performClick());
                assertFalse(undo.isEnabled());
                assertTrue(control(root, "重做调色").isEnabled());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            prefs.edit().putString("tone_panel_mode", previousMode).putString("tone_curves", previousCurves).commit();
        }
    }

    @Test
    public void bitmapToneUsesCurveWithoutModifyingCachedPreview() {
        Bitmap source = Bitmap.createBitmap(new int[]{0xff606060}, 1, 1, Bitmap.Config.ARGB_8888);
        Bitmap output = null;
        try {
            assertSame(source, WatermarkRenderer.applyTone(source, ColorAdjustments.DEFAULT, false));
            var red = ToneCurves.Curve.IDENTITY.insert(128, 192);
            ToneState tone = new ToneState();
            tone.curves(ToneCurves.NONE.with(ToneCurves.Channel.RED, red));
            output = WatermarkRenderer.applyTone(source, tone.color(), false);
            assertEquals(0xff906060, output.getPixel(0, 0));
            assertEquals(0xff606060, source.getPixel(0, 0));
        } finally {
            if (output != null && output != source) output.recycle();
            source.recycle();
        }
    }

    @Test
    public void photoBrowserWithoutGrantShowsFolderPromptAndReturnsToEditor() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String previous = prefs.getString("photo_folder_tree", null);
        String previousTab = prefs.getString("browser_tab", null);
        prefs.edit().remove("photo_folder_tree").putString("browser_tab", "folder").commit();
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(new Intent(context, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "从画布选择照片").isShown());
                assertFalse(control(root, "样式工具").isShown());
                assertFalse(control(root, "已选照片").isShown());
                assertTrue(control(root, "照片浏览").performClick());
            });
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "选择文件夹").isShown());
                assertFalse(control(root, "照片水印预览").isShown());
                editor.onBackPressed();
                assertTrue(control(root, "照片水印预览").isShown());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
            instrumentation.waitForIdleSync();
            prefs.edit().putString("photo_folder_tree", previous).putString("browser_tab", previousTab).commit();
        }
    }

    @Test
    public void firstAlbumVisitRequestsPermissionAndLeavesGrantButtonAboveImportBar() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = new ContextWrapper(instrumentation.getTargetContext()) {
            @Override public int checkSelfPermission(String permission) {
                return PackageManager.PERMISSION_DENIED;
            }
        };
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        boolean hadRequestKey = prefs.contains("album_permission_requested");
        boolean previousRequest = prefs.getBoolean("album_permission_requested", false);
        prefs.edit().remove("album_permission_requested").commit();
        try {
            instrumentation.runOnMainSync(() -> {
                AtomicInteger requests = new AtomicInteger();
                EditorAppearance.Palette colors = new EditorAppearance(EditorAppearance.Preset.MIST,
                        EditorAppearance.DEFAULT_CUSTOM).palette();
                FolderBrowserPage browser = new FolderBrowserPage(context, colors, () -> {}, () -> {},
                        requests::incrementAndGet, uris -> {});
                try {
                    browser.open(null, 50, List.of(), new Bundle());
                    assertEquals(1, requests.get());
                    prefs.edit().putBoolean("album_permission_requested", true).apply();
                    browser.onMediaPermissionResult();
                    assertEquals(1, requests.get());

                    float density = context.getResources().getDisplayMetrics().density;
                    int width = Math.round(360 * density);
                    int height = Math.round(745 * density);
                    browser.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                            View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY));
                    browser.layout(0, 0, width, height);
                    View grant = control(browser, "去授权");
                    View importButton = option(browser, "导入");
                    Rect grantBounds = new Rect();
                    grant.getDrawingRect(grantBounds);
                    browser.offsetDescendantRectToMyCoords(grant, grantBounds);
                    Rect importBounds = new Rect();
                    importButton.getDrawingRect(importBounds);
                    browser.offsetDescendantRectToMyCoords(importButton, importBounds);
                    assertTrue(grantBounds.top > 0);
                    assertTrue(grantBounds.bottom < importBounds.top);
                    assertFalse(importButton.isEnabled());
                } finally {
                    browser.close();
                }
            });
        } finally {
            if (hadRequestKey) prefs.edit().putBoolean("album_permission_requested", previousRequest).commit();
            else prefs.edit().remove("album_permission_requested").commit();
        }
    }

    @Test
    public void failedExportAfterSuccessHidesPreviousShare() throws Exception {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        ContentResolver resolver = context.getContentResolver();
        String name = "pw" + UUID.randomUUID().toString().replace("-", "");
        Bitmap bitmap = Bitmap.createBitmap(320, 240,
                Bitmap.Config.ARGB_8888);
        Uri source;
        try {
            source = PhotoLibrary.saveImage(resolver, bitmap, name, ExportOptions.DEFAULT, Map.of());
        } finally {
            bitmap.recycle();
        }
        MainActivity editor = null;
        boolean sourceRemoved = false;
        try {
            Intent intent = new Intent(context, MainActivity.class).setAction(Intent.ACTION_SEND)
                    .setType("image/jpeg").putExtra(Intent.EXTRA_STREAM, source)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            editor = (MainActivity) instrumentation.startActivitySync(intent);
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> control(root, "保存到相册").performClick());
            awaitShown(instrumentation, root, "分享 1 张");
            assertEquals(1, resolver.delete(source, null, null));
            sourceRemoved = true;
            instrumentation.runOnMainSync(() -> control(root, "保存到相册").performClick());
            awaitShown(instrumentation, root, "失败明细");
            instrumentation.runOnMainSync(() -> assertFalse(option(root, "分享 0 张").isShown()));
        } finally {
            if (editor != null) instrumentation.runOnMainSync(editor::finish);
            if (!sourceRemoved) resolver.delete(source, null, null);
            // 只清理本用例唯一命名的合成成品，兼容设备已选的两种导出格式。
            Uri images = MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
            resolver.delete(images, "_display_name IN (?,?)", new String[]{
                    name + "_watermark_watermark.jpg", name + "_watermark_watermark.png"});
        }
    }

    private static void awaitShown(Instrumentation instrumentation, View root, String label) {
        long limit = SystemClock.uptimeMillis() + 15000;
        AtomicBoolean visible = new AtomicBoolean();
        while (!visible.get() && SystemClock.uptimeMillis() < limit) {
            instrumentation.runOnMainSync(() -> visible.set(find(root, v -> v instanceof Button button
                    && label.contentEquals(button.getText()) && button.isShown()) != null));
            if (!visible.get()) SystemClock.sleep(50);
        }
        assertTrue(label, visible.get());
    }

    @Test
    public void sharedSelectionCanRemoveAndAppendWithoutReplacingOtherTiles() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Uri first = Uri.parse("content://example.invalid/a");
        Uri second = Uri.parse("content://example.invalid/b");
        Intent intent = new Intent(Intent.ACTION_SEND_MULTIPLE)
                .setPackage(instrumentation.getTargetContext().getPackageName())
                .setType("image/jpeg").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        intent.putParcelableArrayListExtra(Intent.EXTRA_STREAM,
                new ArrayList<>(List.of(first, second, first)));
        assertNotNull(intent.resolveActivity(instrumentation.getTargetContext().getPackageManager()));
        // 此处无需访问相册，模拟分享方通过不同字段重复传入同一 URI。
        ClipData clip = ClipData.newRawUri("照片", first);
        clip.addItem(new ClipData.Item(Uri.parse("file:///ignored")));
        intent.setClipData(clip);
        assertEquals(List.of(first, second), new ArrayList<>(MainActivity.sharedPhotos(intent)));
        intent.setClipData(null);
        intent.setClass(instrumentation.getTargetContext(), MainActivity.class);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            instrumentation.runOnMainSync(() -> {
                View root = editor.findViewById(android.R.id.content);
                assertTrue(control(root, "保存全部 2 张到相册").isEnabled());
                assertTrue(option(root, "保存 2 张").isShown());
                assertTrue(control(root, "收起已选照片 1 / 2").performClick());
                assertFalse(control(root, "已选照片").isShown());
                assertTrue(control(root, "展开已选照片 1 / 2").performClick());
                View secondThumbnail = control(root, "查看第 2 张照片");
                assertTrue(secondThumbnail.isShown());
                assertTrue(secondThumbnail.performClick());
                assertTrue(secondThumbnail.isSelected());
                assertTrue(control(root, "选图选项").isShown());
                assertTrue(control(root, "查看第 1 张照片").performClick());
                mode(root, "拼图").performClick();
                View undo = control(root, "撤销上一步拼图编辑");
                assertFalse(undo.isEnabled());
                option(root, "移除选中格").performClick();
                assertFalse(control(root, "保存拼图到相册").isEnabled());
                assertTrue(option(root, "追加照片").isEnabled());
                assertTrue(undo.performClick());
                assertTrue(control(root, "保存拼图到相册").isEnabled());
                assertFalse(undo.isEnabled());
                option(root, "移除选中格").performClick();
                editor.onActivityResult(MainActivity.APPEND_PHOTOS, android.app.Activity.RESULT_OK,
                        new Intent().setData(first));
                assertTrue(control(root, "保存拼图到相册").isEnabled());
                assertTrue(undo.performClick());
                assertFalse(control(root, "保存拼图到相册").isEnabled());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
        }
    }

    @Test
    public void collageTemplatesAndToolsKeepTheCanvasAndSaveVisible() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Intent intent = editingIntent(instrumentation.getTargetContext());
        intent.setAction(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM,
                new ArrayList<>(List.of(Uri.parse("content://example.invalid/one"),
                        Uri.parse("content://example.invalid/two"))));
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                View root = editor.findViewById(android.R.id.content);
                mode(root, "拼图").performClick();
                assertTrue(((RadioButton) mode(root, "拼图")).isChecked());
                View canvas = control(root, "照片水印预览");
                View save = control(root, "保存拼图到相册");
                View settings = control(root, "导出设置");
                View collageChoice = mode(root, "拼图");
                assertSame(collageChoice.getParent().getParent(), save.getParent());
                int[] canvasPosition = new int[2];
                int[] settingsPosition = new int[2];
                canvas.getLocationOnScreen(canvasPosition);
                settings.getLocationOnScreen(settingsPosition);
                assertTrue(settingsPosition[1] < canvasPosition[1]);
                assertEquals(root.getWidth(), canvas.getWidth());
                assertTrue(canvas.isShown());
                assertTrue(canvas.getHeight() > 0);
                assertTrue(save.isShown());
                assertOnlyPanel(root, EditorTool.LAYOUT);
                assertFalse(control(root, "从画布选择照片").isShown());
                assertTrue(control(root, "查看第 1 张照片").isShown());

                View template = control(root, "拼图模板：主图在右");
                assertTrue(template.performClick());
                assertTrue(template.isSelected());

                assertTrue(control(root, "比例工具").performClick());
                assertOnlyPanel(root, EditorTool.ASPECT);
                View square = option(control(root, "成品画布比例"), "1:1");
                View landscape = option(control(root, "照片组合比例"), "3:2");
                assertTrue(square.performClick());
                assertTrue(landscape.performClick());
                assertTrue(square.isSelected());
                assertTrue(landscape.isSelected());

                assertTrue(control(root, "背景工具").performClick());
                assertOnlyPanel(root, EditorTool.BACKGROUND);
                assertSame(canvas, control(root, "照片水印预览"));
                assertTrue(canvas.isShown());

                assertTrue(control(root, "导出设置").performClick());
                assertTrue(control(root, "调色面板样式").isShown());
                assertFalse(save.isShown());
                editor.onBackPressed();
                assertOnlyPanel(root, EditorTool.BACKGROUND);

                mode(root, "水印").performClick();
                assertTrue(((RadioButton) mode(root, "水印")).isChecked());
                assertOnlyPanel(root, EditorTool.STYLE);
                View border = control(root, "水印样式：纯色边框");
                assertTrue(border.performClick());
                assertTrue(border.isSelected());
                assertFalse(control(root, "边框宽度").isShown());
                assertTrue(control(root, "版式工具").performClick());
                assertOnlyPanel(root, EditorTool.FRAME);
                assertTrue(control(root, "边框宽度").isShown());
                assertTrue(control(root, "重置当前边框尺寸").performClick());
                assertTrue(control(root, "样式工具").performClick());
                assertTrue(control(root, "调色工具").performClick());
                if (TonePanelMode.fromSaved(editor.getPreferences(Context.MODE_PRIVATE)
                        .getString("tone_panel_mode", "")) == TonePanelMode.FULLSCREEN) {
                    assertTrue(control(root, "调色预览").isShown());
                    editor.onBackPressed();
                    assertOnlyPanel(root, EditorTool.STYLE);
                } else {
                    assertOnlyPanel(root, EditorTool.FILTER);
                }
                assertTrue(canvas.isShown());
                assertTrue(control(root, "保存全部 2 张到相册").isEnabled());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
        }
    }

    private static void assertOnlyPanel(View root, EditorTool active) {
        for (EditorTool tool : EditorTool.values()) {
            if (tool == EditorTool.EXPORT || tool == EditorTool.PRESETS) continue;
            View panel = root.findViewWithTag(tool);
            assertNotNull(tool.label, panel);
            assertEquals(tool.label, active == tool ? View.VISIBLE : View.GONE, panel.getVisibility());
        }
    }

    private static View control(View root, String label) {
        View control = find(root, view -> label.contentEquals(
                view.getContentDescription() == null ? "" : view.getContentDescription()));
        assertNotNull(label, control);
        return control;
    }

    private static View mode(View root, String label) {
        View choice = find(root, view -> view instanceof RadioButton button && label.contentEquals(button.getText()));
        assertNotNull(label, choice);
        return choice;
    }

    private static View option(View root, String label) {
        View choice = find(root, view -> view instanceof Button button && label.contentEquals(button.getText()));
        assertNotNull(label, choice);
        return choice;
    }

    private static View find(View view, java.util.function.Predicate<View> matches) {
        if (matches.test(view)) {
            return view;
        }
        if (view instanceof ViewGroup group) {
            for (int index = 0; index < group.getChildCount(); index++) {
                View match = find(group.getChildAt(index), matches);
                if (match != null) {
                    return match;
                }
            }
        }
        return null;
    }
}
