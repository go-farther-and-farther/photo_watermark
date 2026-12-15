package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.*;
import static org.photowatermark.android.ToneControl.*;

public class ToneHistoryTest {
    @Test public void newBatchRemovesOldColorAndBothHistoryBranches() {
        ToneState tone = new ToneState();
        ToneHistory history = new ToneHistory(tone);
        tone.set(TEMPERATURE, -33);
        tone.set(TINT, -23);
        tone.set(VIBRANCE, -50);
        tone.set(GRADE_SHADOW_HUE, 230);
        tone.set(GRADE_SHADOW_SAT, 80);
        tone.set(BLUE_LIGHT, -60);
        tone.curves(ToneCurves.NONE.with(ToneCurves.Channel.BLUE, ToneCurves.Curve.IDENTITY.insert(60, 171)));
        tone.highlightRecovery(false);
        tone.preset(ColorAdjustments.Preset.CINEMA);
        tone.strength(95);
        history.record();
        tone.set(EXPOSURE, -150);
        history.record();
        assertTrue(history.undo());
        assertTrue(history.canRedo());
        assertTrue(tone.adjusted());
        history.begin();
        tone.set(EXPOSURE, -200);

        history.startBatch();
        assertEquals(ColorAdjustments.DEFAULT, tone.color());
        assertNull(tone.color().matrix());
        assertNull(tone.color().toneCurve());
        assertEquals(new ToneState().develop(), tone.develop());
        assertFalse(tone.adjusted());
        assertFalse(history.undo());
        assertFalse(history.redo());
        tone.set(TEMPERATURE, 12);
        history.record();
        assertTrue(history.undo());
        assertEquals(ColorAdjustments.DEFAULT, tone.color());
    }

    @Test public void oneDragMakesOneUndoStep() {
        ToneState state = new ToneState();
        ToneHistory history = new ToneHistory(state);
        history.begin();
        for (int value = 10; value <= 50; value += 10) {
            state.set(EXPOSURE, value);
            history.record();
        }
        assertFalse(history.canUndo());
        history.finish();
        assertTrue(history.undo());
        assertEquals(0, state.develop().exposure());
        assertFalse(history.canUndo());
        assertTrue(history.redo());
        assertEquals(50, state.develop().exposure());
    }

    @Test public void undoRestoresCurvesAndRawSettingsWithoutChangingSelectedBand() {
        ToneState state = new ToneState();
        state.set(TEMPERATURE, 30);
        state.highlightRecovery(false);
        state.curves(ToneCurves.NONE.with(ToneCurves.Channel.MASTER,
                ToneCurves.Curve.IDENTITY.insert(128, 90)));
        ToneHistory history = new ToneHistory(state);
        state.reset();
        state.highlightRecovery(true);
        state.mixBand(Band.BLUE);
        history.record();
        assertTrue(history.undo());
        assertEquals(30, state.develop().temperature());
        assertFalse(state.develop().recoverHighlights());
        assertFalse(state.curves().isNone());
        assertEquals(state.curves(), state.color().over(state.develop()).curves());
        assertEquals(Band.BLUE, state.mixBand());
    }

    @Test public void newEditsAfterUndoReplaceRedoBranch() {
        ToneState state = new ToneState();
        ToneHistory history = new ToneHistory(state);
        state.set(CONTRAST, 1);
        history.record();
        assertTrue(history.undo());
        history.begin();
        history.finish();
        assertTrue(history.canRedo());
        state.set(CONTRAST, 2);
        history.record();
        assertFalse(history.canRedo());
        assertTrue(history.undo());
        assertEquals(0, state.value(CONTRAST));
    }

    @Test public void keepsMostRecentFiftyEdits() {
        ToneState state = new ToneState();
        ToneHistory history = new ToneHistory(state);
        for (int value = 1; value <= 55; value++) {
            state.set(CONTRAST, value);
            history.record();
        }
        for (int i = 0; i < 50; i++) assertTrue(history.undo());
        assertFalse(history.undo());
        assertEquals(5, state.value(CONTRAST));
    }
}
