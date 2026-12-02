package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.photowatermark.android.WatermarkText.Position.BOTTOM_RIGHT;
import static org.photowatermark.android.WatermarkText.Position.CENTER;
import static org.photowatermark.android.WatermarkText.Position.CUSTOM;
import static org.photowatermark.android.WatermarkText.Position.TOP_LEFT;

public class SignaturePlacementTest {
    @Test
    public void framePlacementDefaultsToFooterAndCanSwitchAreasWithoutLosingThePoint() {
        var point = new WatermarkText.Point(.3f, .7f);
        var old = new SignaturePlacement.Location(CUSTOM, point);
        assertFalse(old.onPhotoWithFrame());
        var photo = old.at(TOP_LEFT).at(CUSTOM).onPhoto();
        assertTrue(photo.onPhotoWithFrame());
        assertEquals(point, photo.point());
        assertEquals(old, photo.inFooter());
    }
    @Test
    public void eachPhotoFollowsBatchUntilItHasItsOwnPosition() {
        var placements = new SignaturePlacement<String>();
        placements.onlyPhoto("横图");
        var topLeft = new SignaturePlacement.Location(TOP_LEFT, null);
        var center = new SignaturePlacement.Location(CENTER, null);
        placements.set("横图", topLeft);
        placements.set("竖图", center);

        assertEquals(topLeft, placements.forPhoto("横图"));
        assertEquals(center, placements.forPhoto("竖图"));
        assertEquals(center, placements.shared());
        placements.followBatch("横图");
        assertEquals(center, placements.forPhoto("横图"));
        assertFalse(placements.isLocal("横图"));
    }

    @Test
    public void exportCanKeepThePositionsFromTheMomentItStarted() {
        var placements = new SignaturePlacement<String>();
        placements.onlyPhoto("横图");
        var local = new SignaturePlacement.Location(CUSTOM, new WatermarkText.Point(.2f, .3f));
        placements.set("横图", local);
        var exported = placements.snapshot();
        placements.clearOverrides();
        placements.set("竖图", new SignaturePlacement.Location(CENTER, null));

        assertEquals(local, exported.forPhoto("横图"));
        assertEquals(BOTTOM_RIGHT, exported.forPhoto("竖图").position());
    }

    @Test
    public void undoRestoresOnlyThePositionThatWasDragged() {
        var placements = new SignaturePlacement<String>();
        placements.onlyPhoto("横图");
        var original = new SignaturePlacement.Location(CUSTOM, new WatermarkText.Point(.5f, .5f));
        var moved = new SignaturePlacement.Location(CUSTOM, new WatermarkText.Point(.7f, .3f));
        placements.set("横图", original);
        var change = placements.set("横图", moved);
        assertTrue(placements.undo(change));
        assertEquals(original, placements.forPhoto("横图"));
        assertEquals(BOTTOM_RIGHT, placements.shared().position());
        assertTrue(placements.isLocal("横图"));
    }

    @Test
    public void aStaleUndoCannotOverwriteAnotherPosition() {
        var placements = new SignaturePlacement<String>();
        var change = placements.set("横图", new SignaturePlacement.Location(CENTER, null));
        placements.set("横图", new SignaturePlacement.Location(TOP_LEFT, null));
        assertFalse(placements.undo(change));
        assertEquals(TOP_LEFT, placements.shared().position());
    }

    @Test
    public void firstFreeDragStartsFromTheCurrentGridPosition() {
        var fromGrid = new SignaturePlacement.Location(CENTER, null);
        assertEquals(new WatermarkText.Point(.5f, .5f), fromGrid.at(CUSTOM).point());
        var moved = new SignaturePlacement.Location(CUSTOM, new WatermarkText.Point(.8f, .3f));
        assertEquals(moved, moved.at(TOP_LEFT).at(CUSTOM));
    }

    @Test
    public void guidesAreIndependentAndOnlyAppearNearThePhotoCenter() {
        assertTrue(WatermarkText.nearGuide(125, 120, 6));
        assertFalse(WatermarkText.nearGuide(128, 120, 6));
        assertTrue(WatermarkText.nearGuide(114, 120, 6));
    }
}
