package org.photowatermark.android;

import org.junit.Test;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

public class FontGroupTest {
    @Test
    public void sixFontChoicesBelongToExactlyOneOfTheThreeGroups() {
        assertEquals(6, WatermarkText.Font.values().length);
        Set<WatermarkText.Font.Group> used = new HashSet<>();
        for (WatermarkText.Font font : WatermarkText.Font.values()) {
            assertTrue(font.label, font.group != null);
            used.add(font.group);
        }
        assertEquals(3, used.size());
    }

    @Test
    public void pickerShowsGroupsAndMembersInTheFixedOrder() {
        assertEquals(List.of(
                WatermarkText.Font.DEFAULT, WatermarkText.Font.SANS,
                WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Font.NOTO_SERIF_SC,
                WatermarkText.Font.PLAYFAIR, WatermarkText.Font.MONTSERRAT),
                WatermarkText.Font.picker());
    }

    @Test
    public void groupHeadersAppearOnceInOrderAndStayDistinct() {
        List<WatermarkText.Font.Group> order = new ArrayList<>();
        for (WatermarkText.Font font : WatermarkText.Font.picker()) {
            if (order.isEmpty() || order.get(order.size() - 1) != font.group) order.add(font.group);
        }
        assertEquals(List.of(WatermarkText.Font.Group.BASIC, WatermarkText.Font.Group.CHINESE,
                WatermarkText.Font.Group.WESTERN), order);
        Set<String> labels = new HashSet<>();
        for (WatermarkText.Font.Group group : WatermarkText.Font.Group.values()) {
            assertTrue(group.label, labels.add(group.label));
        }
        assertEquals(3, labels.size());
    }

    @Test
    public void assetsUseFlatFontFileNames() {
        for (WatermarkText.Font font : WatermarkText.Font.values()) {
            if (font.asset != null) {
                assertFalse(font.asset, font.asset.contains("/"));
            }
        }
    }

    @Test
    public void fontsRoundTripThroughTheirSavedName() {
        for (WatermarkText.Font font : WatermarkText.Font.values()) {
            assertSame(font, WatermarkText.Font.fromSaved(font.name()));
        }
    }

    @Test
    public void removedFontsUseAReplacementAndExistingPresetsStayReadable() {
        assertSame(WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Font.fromSaved("MA_SHAN_ZHENG"));
        assertSame(WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Font.fromSaved("LONG_CANG"));
        assertSame(WatermarkText.Font.SANS, WatermarkText.Font.fromSaved("DEYI_HEI"));
        assertSame(WatermarkText.Font.SANS, WatermarkText.Font.fromSaved("ZCOOL_KUAI_LE"));
        assertSame(WatermarkText.Font.DEFAULT, WatermarkText.Font.fromSaved("UNKNOWN"));
    }

    @Test
    public void westernRowsShowLatinGlyphsEvenWithAChineseSignature() {
        assertEquals("风景如画", WatermarkText.Font.LXGW_WEN_KAI.pickerSample("风景如画"));
        assertEquals("Light & Lens", WatermarkText.Font.PLAYFAIR.pickerSample("风景如画"));
        assertEquals("风景 Chen", WatermarkText.Font.MONTSERRAT.pickerSample("风景 Chen"));
    }
}
