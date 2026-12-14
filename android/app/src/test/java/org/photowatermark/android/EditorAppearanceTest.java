package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.*;

public class EditorAppearanceTest {
    @Test
    public void allPresetsKeepControlsAndPreviewLegible() {
        for (EditorAppearance.Preset preset : EditorAppearance.Preset.values()) {
            EditorAppearance.Palette palette = new EditorAppearance(preset, EditorAppearance.DEFAULT_CUSTOM).palette();
            assertTrue(preset.label, EditorAppearance.contrast(palette.ink, palette.surface) >= 4.5);
            assertTrue(preset.label, EditorAppearance.contrast(palette.accent, palette.surface) >= 4.5);
            assertTrue(preset.label, EditorAppearance.contrast(palette.accent, palette.selected) >= 4.5);
            assertTrue(preset.label, EditorAppearance.contrast(palette.onAccent, palette.accent) >= 4.5);
            assertTrue(preset.label, EditorAppearance.contrast(palette.onViewfinder, palette.viewfinder) >= 4.5);
        }
    }

    @Test
    public void customColorsRoundTripAndRemainReadableWhenNearlyIdentical() {
        EditorAppearance.Custom colors = new EditorAppearance.Custom(0xff787878, 0xff7c7c7c, 0xfffefefe);
        EditorAppearance setting = EditorAppearance.restore("CUSTOM", colors.background(), colors.accent(),
                colors.viewfinder());
        assertEquals(colors, setting.custom());
        assertEquals(EditorAppearance.Preset.CUSTOM, setting.preset());
        assertEquals(0xfffefefe, setting.palette().viewfinder);
        assertTrue(EditorAppearance.contrast(setting.palette().onViewfinder, colors.viewfinder()) >= 4.5);
        assertTrue(EditorAppearance.contrast(setting.palette().accent, setting.palette().surface) >= 4.5);
        assertTrue(EditorAppearance.contrast(setting.palette().accent, setting.palette().selected) >= 4.5);
    }

    @Test
    public void invalidThemeAndHexUseSafeDefaults() {
        assertEquals(EditorAppearance.Preset.GRAPHITE, EditorAppearance.restore("removed", 0, 0, 0).preset());
        var defaults = EditorAppearance.restore("", 0, 0, 0);
        assertEquals(EditorAppearance.Preset.GRAPHITE, defaults.preset());
        assertEquals(0xff0b0c0e, defaults.palette().background);
        assertEquals(0xffffbd69, defaults.palette().accent);
        assertEquals(EditorAppearance.Preset.MIST, EditorAppearance.restore("MIST", 0, 0, 0).preset());
        assertEquals(Integer.valueOf(0xff123abc), EditorAppearance.parseHex(" #123AbC "));
        assertNull(EditorAppearance.parseHex("#1234"));
        assertNull(EditorAppearance.parseHex("#zxy321"));
        assertEquals("#123ABC", EditorAppearance.hex(0xff123abc));
    }
}
