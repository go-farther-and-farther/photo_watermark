package org.photowatermark.android;

import org.junit.Test;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class CollageUndoTest {
    @Test
    public void multipleCropUpdatesRestoreTheStateBeforeTheGestureInOneStep() {
        CollageUndo<String> history = new CollageUndo<>();
        List<String> photos = List.of("A", "B");
        CollageLayout.Crop original = new CollageLayout.Crop(.2f, 0, 2);
        Map<String, CollageLayout.Crop> crops = new HashMap<>(Map.of("B", original));
        var before = new CollageUndo.State<>(photos, crops, 1);
        crops.put("B", new CollageLayout.Crop(.3f, 0, 2));
        crops.put("B", new CollageLayout.Crop(.4f, 0, 3));
        history.record(before, new CollageUndo.State<>(photos, crops, 1));

        assertEquals(before, history.pop());
        assertEquals(Map.of("B", original), before.crops());
        assertFalse(history.canUndo());
    }

    @Test
    public void removingATileCanRestoreItsOriginalPositionAndCrop() {
        CollageUndo<String> history = new CollageUndo<>();
        List<String> photos = new ArrayList<>(List.of("A", "B", "C"));
        CollageLayout.Crop crop = new CollageLayout.Crop(.5f, -.5f, 2);
        var before = new CollageUndo.State<>(photos, Map.of("C", crop), 2);
        photos.remove("C");
        history.record(before, new CollageUndo.State<>(photos, Map.of(), 1));

        var restored = history.pop();
        assertEquals(List.of("A", "B", "C"), restored.photos());
        assertEquals(Map.of("C", crop), restored.crops());
        assertEquals(2, restored.index());
    }

    @Test
    public void changingOnlyTheSelectedTileDoesNotUseAnUndoStep() {
        CollageUndo<String> history = new CollageUndo<>();
        List<String> photos = List.of("A", "B");
        history.record(new CollageUndo.State<>(photos, Map.of(), 0),
                new CollageUndo.State<>(photos, Map.of(), 1));
        assertFalse(history.canUndo());
    }

    @Test
    public void retainsTwentyMostRecentChangesAndCanStartFresh() {
        CollageUndo<String> history = new CollageUndo<>();
        for (int i = 0; i < 22; i++) {
            history.record(new CollageUndo.State<>(List.of(i + ""), Map.of(), 0),
                    new CollageUndo.State<>(List.of((i + 1) + ""), Map.of(), 0));
        }
        for (int i = 21; i >= 2; i--) {
            assertEquals(List.of(i + ""), history.pop().photos());
        }
        assertFalse(history.canUndo());
        history.record(new CollageUndo.State<>(List.of("A"), Map.of(), 0),
                new CollageUndo.State<>(List.of("B"), Map.of(), 0));
        assertTrue(history.canUndo());
        history.clear();
        assertFalse(history.canUndo());
    }
}
