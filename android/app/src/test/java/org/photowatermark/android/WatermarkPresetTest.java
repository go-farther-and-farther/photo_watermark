package org.photowatermark.android;

import org.json.JSONObject;
import org.junit.Test;
import org.photowatermark.android.WatermarkRenderer.Style;

import static org.junit.Assert.*;

public class WatermarkPresetTest {
    private static final SignaturePresets.Preset TEXT = new SignaturePresets.Preset("秋日 · 晴",
            new SignaturePlacement.Location(WatermarkText.Position.CUSTOM,
                    new WatermarkText.Point(.23f, .77f), true),
            125, 64, WatermarkText.Content.SIGNATURE_WITH_EXIF,
            WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Ink.GOLD);

    @Test public void newFramePresetsAndOldSavedDimensionsRoundTripUnchanged() throws Exception {
        for (Style style : new Style[]{Style.SIDEBAR, Style.CALENDAR, Style.CINEMA, Style.BORDER,
                Style.TICKET, Style.BLUEPRINT, Style.REFLECTION}) {
            var preset = new WatermarkPreset(style, new WatermarkFrame(4, 10), false, false,
                    CardOptions.DEFAULT, TEXT, new ToneState().snapshot());
            assertEquals(preset, WatermarkPreset.decode(preset.encode()));
        }
    }

    @Test public void presetRetainsAllToneControlsAndCurrentStyleAcrossNewImports() throws Exception {
        ToneState tone = new ToneState();
        ToneHistory history = new ToneHistory(tone);
        for (ToneControl control : ToneControl.values()) {
            tone.set(control, control.defaultValue == control.min ? control.max : control.min);
        }
        tone.curves(ToneCurves.NONE.with(ToneCurves.Channel.MASTER, ToneCurves.Curve.IDENTITY.insert(10, 20))
                .with(ToneCurves.Channel.BLUE, ToneCurves.Curve.IDENTITY.insert(160, 100)));
        tone.highlightRecovery(false);
        tone.preset(ColorAdjustments.Preset.CINEMA);
        tone.strength(45);
        CardOptions card = new CardOptions(CardOptions.CAMERA | CardOptions.DATE, "备用机身", CardOptions.Theme.DARK);
        WatermarkPreset preset = new WatermarkPreset(Style.LEICA_CARD, new WatermarkFrame(0, 21),
                false, false, card, TEXT, tone.snapshot());
        String encoded = preset.encode();
        history.startBatch();
        assertFalse(tone.adjusted());
        WatermarkPreset restored = WatermarkPreset.decode(encoded);
        assertEquals(preset, restored);
        assertEquals("徕卡参数卡 · 电影冷调 45% + 微调", restored.summary());
        tone.restore(restored.tone());
        history.record();
        assertEquals(preset.tone(), tone.snapshot());
        assertTrue(history.undo());
        assertEquals(ColorAdjustments.DEFAULT, tone.color());
        assertTrue(history.redo());
        assertEquals(preset.tone(), tone.snapshot());
    }

    @Test public void newStyleDoesNotNeedAFrameAndNeutralPresetClearsManualEdits() throws Exception {
        ToneState tone = new ToneState();
        WatermarkPreset stamp = new WatermarkPreset(Style.STAMP, null, false, true, CardOptions.DEFAULT,
                TEXT, tone.snapshot());
        tone.set(ToneControl.TEMPERATURE, -33);
        assertTrue(tone.adjusted());
        WatermarkPreset loaded = WatermarkPreset.decode(stamp.encode());
        assertEquals(stamp, loaded);
        assertEquals("时间印 · 原色", loaded.summary());
        tone.restore(loaded.tone());
        assertFalse(tone.adjusted());
        assertEquals(ColorAdjustments.DEFAULT, tone.color());
    }

    @Test public void borderAndManualChangesDoNotAppearAsOriginalColor() throws Exception {
        ToneState tone = new ToneState();
        tone.set(ToneControl.TINT, -23);
        tone.set(ToneControl.VIBRANCE, -50);
        WatermarkPreset border = new WatermarkPreset(Style.BORDER, new WatermarkFrame(1, 10),
                true, false, CardOptions.DEFAULT, TEXT, tone.snapshot());
        assertEquals(border, WatermarkPreset.decode(border.encode()));
        assertEquals("留白框 · 自定义调色", border.summary());
    }

    @Test public void sessionRoundTripClampsInvalidValuesAndIgnoresUnknownKeys() throws Exception {
        ToneState state = new ToneState();
        state.set(ToneControl.TEMPERATURE, -33);
        JSONObject session = new JSONObject(state.snapshot().toJson().toString());
        assertEquals(state.snapshot(), ToneState.Snapshot.fromJson(session));
        session.put("strength", 999);
        session.getJSONObject("controls").put("vibrance", -500).put("future_control", 50);
        state.restore(ToneState.Snapshot.fromJson(session));
        assertEquals(100, state.strength());
        assertEquals(-100, state.value(ToneControl.VIBRANCE));
        assertEquals(2, state.save().size());
    }
}
