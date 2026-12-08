package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

public class EditorToolTest {
    @Test
    public void toolbarsExposeOnlyToolsThatApplyToTheMode() {
        assertArrayEquals(new EditorTool[]{EditorTool.LAYOUT, EditorTool.BORDER, EditorTool.BACKGROUND,
                EditorTool.ASPECT, EditorTool.TEXT, EditorTool.FILTER, EditorTool.EXPORT}, EditorTool.forMode(true));
        assertArrayEquals(new EditorTool[]{EditorTool.STYLE, EditorTool.TEXT, EditorTool.FILTER, EditorTool.EXPORT},
                EditorTool.forMode(false));
        assertEquals(EditorTool.LAYOUT, EditorTool.defaultFor(true));
        assertEquals(EditorTool.STYLE, EditorTool.defaultFor(false));
    }

    @Test
    public void switchingModeKeepsSharedToolsAndFallsBackForModeSpecificTools() {
        assertEquals(EditorTool.LAYOUT, EditorTool.STYLE.inMode(true));
        assertEquals(EditorTool.STYLE, EditorTool.BACKGROUND.inMode(false));
        assertEquals(EditorTool.TEXT, EditorTool.TEXT.inMode(true));
        assertEquals(EditorTool.FILTER, EditorTool.FILTER.inMode(false));
    }

    @Test
    public void toolPanelLeavesMostOfAShortScreenToTheCanvas() {
        assertEquals(144, EditorTool.panelHeight(840, 320));
        assertEquals(120, EditorTool.panelHeight(480, 260));
        assertEquals(76, EditorTool.panelHeight(304, 260));
        assertEquals(92, EditorTool.panelHeight(840, 92));
        assertEquals(0, EditorTool.panelHeight(840, 0));
    }

    @Test
    public void stylePanelMakesRoomForFrameControlsWithinViewport() {
        assertEquals(190, EditorTool.panelHeight(EditorTool.STYLE, TonePanelMode.EXPANDABLE, false, 840, 600));
        assertEquals(100, EditorTool.panelHeight(EditorTool.STYLE, TonePanelMode.EXPANDABLE, false, 300, 280));
        assertEquals(92, EditorTool.panelHeight(EditorTool.STYLE, TonePanelMode.EXPANDABLE, false, 840, 92));
    }

    @Test
    public void textToolsFitTheApprovedPhoneLayoutAndLeaveRoomOnShortScreens() {
        assertEquals(216, EditorTool.textPanelHeight(744, 320));
        assertEquals(120, EditorTool.textPanelHeight(360, 260));
        assertEquals(92, EditorTool.textPanelHeight(744, 92));
        assertEquals(264, EditorTool.textPanelHeight(744, 320, true));
        assertEquals(144, EditorTool.textPanelHeight(360, 260, true));
        assertEquals(92, EditorTool.textPanelHeight(744, 92, true));
    }
}
