package org.photowatermark.android;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.EnumMap;
import java.util.HashMap;
import java.util.Map;

import static org.photowatermark.android.ToneControl.*;

final class ToneState {
    private final EnumMap<ToneControl, Integer> values = new EnumMap<>(ToneControl.class);
    private ColorAdjustments.Preset preset = ColorAdjustments.DEFAULT.preset();
    private int strength = ColorAdjustments.DEFAULT.strength();
    private Band mixBand = Band.RED;
    private boolean highlightRecovery = true;
    private ToneCurves curves = ToneCurves.NONE;

    record Snapshot(ColorAdjustments.Preset preset, int strength, boolean highlightRecovery,
                    Map<String, Integer> values, ToneCurves curves) {
        // 只随当前选图会话和用户命名的方案保存，不作为下一批的默认值。
        JSONObject toJson() {
            return new JSONObject(Map.of("preset", preset.name(), "strength", strength,
                    "highlight_recovery", highlightRecovery, "controls", values, "curves", curves.save()));
        }

        static Snapshot fromJson(JSONObject entry) throws JSONException {
            ToneState state = new ToneState();
            state.preset(ColorAdjustments.Preset.valueOf(entry.getString("preset")));
            state.strength(entry.getInt("strength"));
            state.highlightRecovery(entry.getBoolean("highlight_recovery"));
            JSONObject controls = entry.getJSONObject("controls");
            for (ToneControl control : ToneControl.values()) {
                if (controls.has(control.key)) state.set(control, controls.getInt(control.key));
            }
            state.curves(ToneCurves.fromSaved(entry.getString("curves")));
            return state.snapshot();
        }
    }

    boolean adjusted() {
        return (preset != ColorAdjustments.Preset.ORIGINAL && strength > 0)
                || !values.isEmpty() || !curves.isNone();
    }

    ColorAdjustments.Preset preset() { return preset; }
    void preset(ColorAdjustments.Preset value) { preset = value; }
    int strength() { return strength; }
    void strength(int value) { strength = Math.max(0, Math.min(100, value)); }
    Band mixBand() { return mixBand; }
    void mixBand(Band value) { mixBand = value; }
    boolean highlightRecovery() { return highlightRecovery; }
    void highlightRecovery(boolean value) { highlightRecovery = value; }
    ToneCurves curves() { return curves; }
    void curves(ToneCurves value) { curves = value; }

    int value(ToneControl control) {
        return values.getOrDefault(control, control.defaultValue);
    }

    void set(ToneControl control, int value) {
        int bounded = Math.max(control.min, Math.min(control.max, value));
        if (bounded == control.defaultValue) {
            values.remove(control);
        } else {
            values.put(control, bounded);
        }
    }

    void reset() {
        preset = ColorAdjustments.DEFAULT.preset();
        strength = ColorAdjustments.DEFAULT.strength();
        values.clear();
        curves = ToneCurves.NONE;
    }

    ColorAdjustments color() {
        Band[] bands = Band.values();
        HslAdjustments.Adjustment[] adjustments = new HslAdjustments.Adjustment[bands.length];
        for (Band band : bands) {
            ToneControl[] controls = band.controls();
            adjustments[band.ordinal()] = new HslAdjustments.Adjustment(
                    value(controls[0]), value(controls[1]), value(controls[2]));
        }
        ColorGrading grading = new ColorGrading(value(GRADE_SHADOW_HUE), value(GRADE_SHADOW_SAT),
                value(GRADE_MID_HUE), value(GRADE_MID_SAT), value(GRADE_HIGH_HUE), value(GRADE_HIGH_SAT),
                value(GRADE_BLEND), value(GRADE_BALANCE));
        return new ColorAdjustments(preset, strength, value(BRIGHTNESS), value(CONTRAST), value(SATURATION),
                value(EXPOSURE), value(HIGHLIGHTS), value(SHADOWS), value(TEMPERATURE), value(TINT),
                new HslAdjustments(adjustments), value(WHITES), value(BLACKS), value(VIBRANCE), grading, curves);
    }

    RawDevelop develop() {
        return new RawDevelop(value(EXPOSURE), value(TEMPERATURE), value(TINT), highlightRecovery);
    }

    Map<String, Integer> save() {
        Map<String, Integer> saved = new HashMap<>();
        values.forEach((control, value) -> saved.put(control.key, value));
        return saved;
    }

    void restore(Map<String, Integer> saved) {
        values.clear();
        for (ToneControl control : ToneControl.values()) {
            set(control, saved.getOrDefault(control.key, control.defaultValue));
        }
    }

    Snapshot snapshot() {
        return new Snapshot(preset, strength, highlightRecovery, Map.copyOf(save()), curves);
    }

    void restore(Snapshot snapshot) {
        preset = snapshot.preset();
        strength = snapshot.strength();
        highlightRecovery = snapshot.highlightRecovery();
        restore(snapshot.values());
        curves = snapshot.curves();
    }
}
