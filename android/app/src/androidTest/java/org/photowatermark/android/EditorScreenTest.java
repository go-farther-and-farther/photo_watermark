package org.photowatermark.android;

import android.app.Instrumentation;
import android.content.Intent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.RadioButton;
import android.widget.Button;

import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

public class EditorScreenTest {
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
                assertTrue(canvas.isShown());
                assertTrue(canvas.getHeight() > 0);
                assertTrue(save.isShown());
                assertOnlyPanel(root, EditorTool.LAYOUT);
                assertTrue(control(root, "从画布选择照片").isShown());
                assertFalse(control(root, "选中前一格").isShown());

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

                assertTrue(mode(root, "逐张水印").performClick());
                assertOnlyPanel(root, EditorTool.STYLE);
                View art = control(root, "水印样式：艺术字体");
                assertTrue(art.performClick());
                assertTrue(art.isSelected());
                assertTrue(control(root, "调色工具").performClick());
                assertOnlyPanel(root, EditorTool.FILTER);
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
