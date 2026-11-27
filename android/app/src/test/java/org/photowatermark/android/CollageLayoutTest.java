package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class CollageLayoutTest {
    @Test
    public void customCropStaysInBoundsAndZoomsAroundSelectedSide() {
        var left = new CollageLayout.Crop(-1, 0, 2).source(1200, 800);
        var right = new CollageLayout.Crop(1, 0, 2).source(1200, 800);
        assertEquals(new CollageLayout.Box(0, 200, 400, 600), left);
        assertEquals(new CollageLayout.Box(800, 200, 1200, 600), right);
        assertEquals(CollageLayout.centerCrop(1200, 800), CollageLayout.Crop.DEFAULT.source(1200, 800));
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
        assertEquals(new CollageLayout.Box(1376, 0, 6880, 5504), CollageLayout.centerCrop(8256, 5504));
        assertEquals(new CollageLayout.Box(0, 1376, 5504, 6880), CollageLayout.centerCrop(5504, 8256));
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
                        assertTrue(tile.size() > 0);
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
        assertTrue(featured.tile(0).size() > featured.tile(1).size() * 2);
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
            assertTrue(left.tile(0).size() > left.tile(1).size());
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
