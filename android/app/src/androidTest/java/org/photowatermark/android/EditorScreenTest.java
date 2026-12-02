package org.photowatermark.android;

import android.app.Instrumentation;
import android.content.Context;
import android.content.ContentResolver;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.provider.MediaStore;
import android.os.SystemClock;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.ArrayList;
import java.util.List;
import android.content.Intent;
import android.content.ClipData;
import android.net.Uri;
import android.view.View;
import android.view.ViewGroup;
import android.widget.RadioButton;
import android.widget.Button;
import android.widget.Spinner;

import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

public class EditorScreenTest {
    @Test
    public void tonePanelMovesBetweenModesAndReturnsToPreviousTool() {
        Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
        Context context = instrumentation.getTargetContext();
        SharedPreferences prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);
        String previous = prefs.getString("tone_panel_mode", null);
        prefs.edit().remove("tone_panel_mode").commit();
        Intent intent = new Intent(context, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            View root = editor.findViewById(android.R.id.content);
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "调色工具").performClick());
                assertOnlyPanel(root, EditorTool.FILTER);
                View expand = control(root, "展开调色面板");
                assertTrue(expand.performClick());
                assertTrue(control(root, "收起调色面板").isShown());
                assertTrue(control(root, "导出设置").performClick());
                ((Spinner) control(root, "调色面板样式")).setSelection(TonePanelMode.PINNED.ordinal());
            });
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "导出设置").performClick());
                assertOnlyPanel(root, EditorTool.FILTER);
                assertFalse(control(root, "展开调色面板").isShown());
                assertTrue(control(root, "导出设置").performClick());
                ((Spinner) control(root, "调色面板样式")).setSelection(TonePanelMode.FULLSCREEN.ordinal());
            });
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                assertTrue(control(root, "导出设置").performClick());
                assertTrue(control(root, "调色预览").isShown());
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
                View secondThumbnail = control(root, "查看第 2 张照片");
                assertTrue(secondThumbnail.isShown());
                assertTrue(secondThumbnail.performClick());
                assertTrue(secondThumbnail.isSelected());
                assertTrue(control(root, "选图选项").isShown());
                assertTrue(control(root, "查看第 1 张照片").performClick());
                mode(root, "拼图").performClick();
                View undo = option(root, "撤销");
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
        Intent intent = new Intent(instrumentation.getTargetContext(), MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        MainActivity editor = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                View root = editor.findViewById(android.R.id.content);
                assertTrue(mode(root, "拼图").performClick());
                View canvas = control(root, "照片水印预览");
                View save = control(root, "保存拼图到相册");
                View settings = control(root, "导出设置");
                View collageChoice = mode(root, "拼图");
                assertSame(collageChoice.getParent().getParent(), save.getParent());
                int[] canvasPosition = new int[2];
                int[] settingsPosition = new int[2];
                canvas.getLocationOnScreen(canvasPosition);
                settings.getLocationOnScreen(settingsPosition);
                assertTrue(settingsPosition[1] >= canvasPosition[1] + canvas.getHeight());
                assertTrue(canvas.isShown());
                assertTrue(canvas.getHeight() > 0);
                assertTrue(save.isShown());
                assertOnlyPanel(root, EditorTool.LAYOUT);
                assertTrue(control(root, "从画布选择照片").isShown());
                assertTrue(find(root, view -> "查看第 1 张照片".contentEquals(
                        view.getContentDescription() == null ? "" : view.getContentDescription())) == null);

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
                assertOnlyPanel(root, EditorTool.EXPORT);
                assertTrue(save.isShown());
                assertTrue(control(root, "导出设置").performClick());
                assertOnlyPanel(root, EditorTool.BACKGROUND);

                assertTrue(mode(root, "水印").performClick());
                assertOnlyPanel(root, EditorTool.STYLE);
                View art = control(root, "水印样式：艺术字体");
                assertTrue(art.performClick());
                assertTrue(art.isSelected());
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
                assertFalse(control(root, "保存到相册").isEnabled());
            });
        } finally {
            instrumentation.runOnMainSync(editor::finish);
        }
    }

    private static void assertOnlyPanel(View root, EditorTool active) {
        for (EditorTool tool : EditorTool.values()) {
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
