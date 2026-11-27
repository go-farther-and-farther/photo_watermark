package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class CollageLayoutTest {
    @Test
    public void groupRatioChangesTilesInsideTheSameCanvas() {
        int edge = 1200;
        var wide = new CollageLayout(edge, 4, CollageLayout.Template.GRID,
                CollageLayout.Aspect.SQUARE, CollageLayout.Aspect.LANDSCAPE, CollageLayout.Spacing.TIGHT, false);
        var tall = new CollageLayout(edge, 4, CollageLayout.Template.GRID,
                CollageLayout.Aspect.SQUARE, CollageLayout.Aspect.PORTRAIT, CollageLayout.Spacing.TIGHT, false);
        assertEquals(edge, wide.width());
        assertEquals(edge, wide.height());
        assertEquals(wide.width(), tall.width());
        assertEquals(wide.height(), tall.height());
        assertEquals(1.5, (double) (wide.tile(3).right() - wide.tile(0).left())
                / (wide.tile(3).bottom() - wide.tile(0).top()), .003);
        assertEquals(.8, (double) (tall.tile(3).right() - tall.tile(0).left())
                / (tall.tile(3).bottom() - tall.tile(0).top()), .003);
        assertTrue(wide.tile(0).width() > wide.tile(0).height());
        assertTrue(tall.tile(0).width() < tall.tile(0).height());
    }

    @Test
    public void rectangularTileFitsAndCropsWithoutDistortingPhoto() {
        var collage = new CollageLayout(1200, 4, CollageLayout.Template.GRID,
                CollageLayout.Aspect.AUTO, CollageLayout.Aspect.LANDSCAPE, CollageLayout.Spacing.TIGHT, false);
        var fitted = collage.photoBounds(0, 800, 800);
        assertEquals(400, fitted.width());
        assertEquals(400, fitted.height());
        var cropped = CollageLayout.Crop.DEFAULT.source(900, 900, collage.tile(0));
        assertEquals(new CollageLayout.Box(0, 150, 900, 750), cropped);
        var custom = new CollageLayout.Crop(1, -1, 2).source(900, 900, collage.tile(0));
        assertEquals(new CollageLayout.Box(450, 0, 900, 300), custom);
    }

    @Test
    public void groupRatiosKeepAllTemplatesInsideTheirFrameAndClearOfTheSignature() {
        for (var template : CollageLayout.Template.values()) {
            for (var group : CollageLayout.Aspect.values()) {
                if (group == CollageLayout.Aspect.AUTO) {
                    continue;
                }
                for (var canvas : CollageLayout.Aspect.values()) {
                    for (int count = 2; count <= 9; count++) {
                        var layout = new CollageLayout(600, count, template, canvas, group,
                                CollageLayout.Spacing.WIDE, true);
                        int left = layout.width();
                        int top = layout.height();
                        int right = 0;
                        int bottom = 0;
                        for (int i = 0; i < count; i++) {
                            var tile = layout.tile(i);
                            assertTrue(tile.width() > 0 && tile.height() > 0);
                            assertTrue(tile.left() >= 0 && tile.top() >= 0);
                            assertTrue(tile.right() <= layout.width() && tile.bottom() <= layout.signatureTop());
                            left = Math.min(left, tile.left());
                            top = Math.min(top, tile.top());
                            right = Math.max(right, tile.right());
                            bottom = Math.max(bottom, tile.bottom());
                            for (int j = 0; j < i; j++) {
                                var other = layout.tile(j);
                                assertTrue(tile.right() <= other.left() || tile.left() >= other.right()
                                        || tile.bottom() <= other.top() || tile.top() >= other.bottom());
                            }
                        }
                        assertTrue(Math.abs((right - left) * group.height - (bottom - top) * group.width)
                                <= Math.max(group.width, group.height));
                    }
                }
            }
        }
    }

    @Test
    public void customCropStaysInBoundsAndZoomsAroundSelectedSide() {
        var square = new CollageLayout.Box(0, 0, 1, 1);
        var left = new CollageLayout.Crop(-1, 0, 2).source(1200, 800, square);
        var right = new CollageLayout.Crop(1, 0, 2).source(1200, 800, square);
        assertEquals(new CollageLayout.Box(0, 200, 400, 600), left);
        assertEquals(new CollageLayout.Box(800, 200, 1200, 600), right);
        assertEquals(new CollageLayout.Box(200, 0, 1000, 800), CollageLayout.Crop.DEFAULT.source(1200, 800, square));
    }

    @Test
    public void inputOrderRunsLeftToRightThenTopToBottomWithOneSignatureBand() {
        CollageLayout layout = new CollageLayout(1000, 4, CollageLayout.Template.GRID, true);

        assertEquals(new CollageLayout.Box(22, 22, 451, 451), layout.tile(0));
        assertEquals(new CollageLayout.Box(463, 22, 892, 451), layout.tile(1));
        assertEquals(new CollageLayout.Box(22, 463, 451, 892), layout.tile(2));
        assertEquals(new CollageLayout.Box(463, 463, 892, 892), layout.tile(3));
        assertEquals(914, layout.signatureTop());
    }

    @Test
    public void landscapeAndPortraitFitWholeImageInsideTheirSquares() {
        CollageLayout layout = new CollageLayout(1000, 4, CollageLayout.Template.GRID, true);

        assertEquals(new CollageLayout.Box(22, 93, 451, 379), layout.photoBounds(0, 8256, 5504));
        assertEquals(new CollageLayout.Box(534, 22, 820, 451), layout.photoBounds(1, 5504, 8256));
        assertEquals(new CollageLayout.Box(1376, 0, 6880, 5504),
                CollageLayout.Crop.DEFAULT.source(8256, 5504, layout.tile(0)));
        assertEquals(new CollageLayout.Box(0, 1376, 5504, 6880),
                CollageLayout.Crop.DEFAULT.source(5504, 8256, layout.tile(0)));
    }

    @Test
    public void sizeBudgetIsForTheWholeCollageNotEachInput() {
        for (int edge : new int[]{1440, 1800, 2400, 3200}) {
            for (CollageLayout.Template template : CollageLayout.Template.values()) {
                for (int count = 2; count <= 9; count++) {
                    CollageLayout layout = new CollageLayout(edge, count, template, true);
                    assertTrue(layout.width() <= edge);
                    assertTrue(layout.height() <= edge);
                    assertTrue(layout.signatureTop() < layout.height());
                    for (int idx = 0; idx < count; idx++) {
                        CollageLayout.Box tile = layout.tile(idx);
                        assertTrue(tile.width() > 0 && tile.height() > 0);
                        assertTrue(tile.right() <= layout.width());
                        assertTrue(tile.bottom() < layout.signatureTop());
                        for (int other = 0; other < idx; other++) {
                            CollageLayout.Box prior = layout.tile(other);
                            assertTrue(prior.right() <= tile.left() || tile.right() <= prior.left()
                                    || prior.bottom() <= tile.top() || tile.bottom() <= prior.top());
                        }
                    }
                }
            }
        }
    }

    @Test
    public void templatesChangeShapeAndEmphasis() {
        CollageLayout row = new CollageLayout(1000, 3, CollageLayout.Template.ROW, false);
        CollageLayout column = new CollageLayout(1000, 3, CollageLayout.Template.COLUMN, false);
        CollageLayout featured = new CollageLayout(1000, 6, CollageLayout.Template.FEATURE, false);
        assertTrue(row.width() > row.height());
        assertTrue(column.height() > column.width());
        assertTrue(featured.tile(0).width() > featured.tile(1).width() * 2);
        assertEquals(row.height(), row.signatureTop());
        CollageLayout grid = new CollageLayout(1000, 5, CollageLayout.Template.GRID, false);
        assertTrue(grid.tile(3).left() > grid.tile(0).left());
        assertEquals(grid.width() / 2, (grid.tile(3).left() + grid.tile(4).right()) / 2);
    }

    @Test
    public void selectionAcceptsTwoThroughNinePhotos() {
        assertFalse(CollageLayout.supportsCount(1));
        assertFalse(CollageLayout.supportsCount(10));
        assertTrue(CollageLayout.supportsCount(2));
        assertTrue(CollageLayout.supportsCount(9));
    }

    @Test
    public void sideFeatureTemplatesMirrorTheLargePhotoAndKeepTheFooterBelow() {
        for (int count = 2; count <= 9; count++) {
            CollageLayout left = new CollageLayout(1600, count, CollageLayout.Template.FEATURE_LEFT,
                    CollageLayout.Aspect.LANDSCAPE, CollageLayout.Spacing.NORMAL, true);
            CollageLayout right = new CollageLayout(1600, count, CollageLayout.Template.FEATURE_RIGHT,
                    CollageLayout.Aspect.LANDSCAPE, CollageLayout.Spacing.NORMAL, true);
            assertTrue(left.tile(0).right() <= left.tile(1).left());
            assertTrue(right.tile(0).left() >= right.tile(1).right());
            assertTrue(left.tile(0).width() > left.tile(1).width());
            for (int index = 0; index < count; index++) {
                CollageLayout.Box tile = left.tile(index);
                assertEquals(new CollageLayout.Box(left.width() - tile.right(), tile.top(),
                        left.width() - tile.left(), tile.bottom()), right.tile(index));
                assertTrue(tile.bottom() < left.signatureTop());
                assertEquals(index, right.tileAt(right.tile(index).left() + .5f, tile.top() + .5f));
            }
        }
    }
}
