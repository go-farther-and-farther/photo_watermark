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
    public void tenFontsEachBelongToExactlyOneOfTheFourGroups() {
        assertEquals(10, WatermarkText.Font.values().length);
        Set<WatermarkText.Font.Group> used = new HashSet<>();
        for (WatermarkText.Font font : WatermarkText.Font.values()) {
            assertTrue(font.label, font.group != null);
            used.add(font.group);
        }
        assertEquals(4, used.size());
    }

    @Test
    public void pickerShowsGroupsAndMembersInTheFixedOrder() {
        assertEquals(List.of(
                WatermarkText.Font.LONG_CANG, WatermarkText.Font.ZCOOL_KUAI_LE,
                WatermarkText.Font.MA_SHAN_ZHENG, WatermarkText.Font.LXGW_WEN_KAI,
                WatermarkText.Font.DEYI_HEI, WatermarkText.Font.NOTO_SERIF_SC,
                WatermarkText.Font.SANS, WatermarkText.Font.DEFAULT,
                WatermarkText.Font.PLAYFAIR, WatermarkText.Font.MONTSERRAT),
                WatermarkText.Font.picker());
    }

    @Test
    public void groupHeadersAppearOnceInOrderAndStayDistinct() {
        List<WatermarkText.Font.Group> order = new ArrayList<>();
        for (WatermarkText.Font font : WatermarkText.Font.picker()) {
            if (order.isEmpty() || order.get(order.size() - 1) != font.group) order.add(font.group);
        }
        assertEquals(List.of(WatermarkText.Font.Group.HANDWRITING, WatermarkText.Font.Group.CALLIGRAPHY,
                WatermarkText.Font.Group.MODERN, WatermarkText.Font.Group.WESTERN), order);
        Set<String> labels = new HashSet<>();
        for (WatermarkText.Font.Group group : WatermarkText.Font.Group.values()) {
            assertTrue(group.label, labels.add(group.label));
        }
        assertEquals(4, labels.size());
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
            assertSame(font, WatermarkText.Font.valueOf(font.name()));
        }
    }
}
