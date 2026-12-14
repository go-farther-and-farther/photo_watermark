package org.photowatermark.android;

import org.junit.Test;

import java.util.Arrays;
import java.util.Map;

import static org.junit.Assert.*;

public class ToneStateTest {
    @Test public void restoresOldKeysAndKeepsGradeBlendDefault() {
        ToneState tone = new ToneState();
        tone.restore(Map.of("orange_sat", -200, "green_light", 42, "blue_hue", 31,
                "exposure", 250, "unknown", 100));
        assertEquals(-100, tone.color().hsl().orange().saturation());
        assertEquals(42, tone.color().hsl().green().lightness());
        assertEquals(31, tone.color().hsl().blue().hue());
        assertEquals(200, tone.develop().exposure());
        assertEquals(50, tone.color().grading().blend());
        assertEquals(4, tone.save().size());
    }

    @Test public void buildsAllEightBandsAndPreservesGradeOverRawDevelop() {
        ToneState tone = new ToneState();
        tone.restore(Map.of("grade_shadow_hue", 200, "grade_shadow_sat", 35, "grade_mid_hue", 80,
                "grade_mid_sat", 11, "grade_high_hue", 40, "grade_high_sat", 25, "grade_blend", 0,
                "grade_balance", -33, "temperature", 60));
        for (ToneControl.Band band : ToneControl.Band.values()) {
            ToneControl[] controls = band.controls();
            for (int i = 0; i < controls.length; i++) {
                tone.set(controls[i], 1 + band.ordinal() * 3 + i);
            }
        }
        ColorAdjustments color = tone.color().over(tone.develop());
        for (int i = 0; i < 8; i++) {
            assertEquals(new HslAdjustments.Adjustment(1 + 3 * i, 2 + 3 * i, 3 + 3 * i),
                    color.hsl().adjustment(i));
        }
        assertEquals(new ColorGrading(200, 35, 80, 11, 40, 25, 0, -33), color.grading());
        assertEquals(0, color.temperature());
        ToneState restored = new ToneState();
        restored.restore(tone.save());
        assertEquals(tone.color(), restored.color());
    }

    @Test public void resetKeepsBandAndHighlightRecovery() {
        ToneState tone = new ToneState();
        tone.mixBand(ToneControl.Band.BLUE);
        tone.highlightRecovery(false);
        tone.preset(ColorAdjustments.Preset.CINEMA);
        tone.strength(5);
        tone.set(ToneControl.GRADE_BLEND, 100);
        tone.reset();
        assertEquals(ColorAdjustments.DEFAULT, tone.color());
        assertEquals(ToneControl.Band.BLUE, tone.mixBand());
        assertFalse(tone.develop().recoverHighlights());
        assertTrue(tone.save().isEmpty());
    }

    @Test public void controlsHaveUniqueKeysAndValidDefaults() {
        ToneControl[] controls = ToneControl.values();
        assertEquals(controls.length, Arrays.stream(controls).map(c -> c.key).distinct().count());
        for (ToneControl control : controls) {
            assertTrue(control.min <= control.defaultValue && control.defaultValue <= control.max);
        }
        assertArrayEquals(new ToneControl[]{ToneControl.EXPOSURE, ToneControl.CONTRAST, ToneControl.HIGHLIGHTS,
                ToneControl.SHADOWS, ToneControl.WHITES, ToneControl.BLACKS, ToneControl.BRIGHTNESS},
                ToneControl.Group.LIGHT.controls());
    }

    @Test public void panelModesRespectViewportAndKeepOtherToolsUnchanged() {
        assertEquals(TonePanelMode.EXPANDABLE, TonePanelMode.fromSaved("unknown"));
        assertEquals(TonePanelMode.FULLSCREEN, TonePanelMode.fromSaved("FULLSCREEN"));
        assertEquals(232, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.PINNED, false, 840, 600));
        assertEquals(252, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.EXPANDABLE, false, 840, 600));
        assertEquals(264, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.EXPANDABLE, false, 885, 600));
        assertEquals(376, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.EXPANDABLE, true, 840, 600));
        assertEquals(0, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.FULLSCREEN, false, 840, 600));
        assertEquals(135, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.PINNED, false, 300, 280));
        assertEquals(90, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.EXPANDABLE, false, 300, 200));
        assertEquals(170, EditorTool.panelHeight(EditorTool.FILTER, TonePanelMode.EXPANDABLE, true, 300, 170));
        assertEquals(158, EditorTool.panelHeight(EditorTool.LAYOUT, TonePanelMode.PINNED, false, 840, 600));
    }
}
