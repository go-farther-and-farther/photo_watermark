package org.photowatermark.android;

import org.json.JSONException;
import org.json.JSONObject;

import org.photowatermark.android.WatermarkRenderer.Style;

/** 组合方案只保存当前样式和调色，不带照片、手填拍摄信息或导出选项。 */
record WatermarkPreset(Style style, WatermarkFrame frame, boolean darkFrame, boolean dateOnly,
                       CardOptions card, SignaturePresets.Preset text, ToneState.Snapshot tone) {
    String encode() throws JSONException {
        JSONObject entry = new JSONObject().put("style", style.name())
                .put("dark_frame", darkFrame).put("date_only", dateOnly)
                .put("card_fields", card.fields()).put("card_camera", card.manualCamera())
                .put("card_theme", card.theme().name())
                .put("text", SignaturePresets.toJson(text)).put("tone", tone.toJson());
        if (frame != null) entry.put("width", frame.width()).put("footer", frame.footer());
        return entry.toString();
    }

    static WatermarkPreset decode(String saved) throws JSONException {
        JSONObject entry = new JSONObject(saved);
        Style style = Style.valueOf(entry.getString("style"));
        WatermarkFrame frame = style.frame == ExportSizing.Frame.OVERLAY ? null
                : new WatermarkFrame(entry.getInt("width"), entry.getInt("footer"));
        CardOptions card = new CardOptions(entry.getInt("card_fields"), entry.getString("card_camera"),
                CardOptions.Theme.valueOf(entry.getString("card_theme")));
        return new WatermarkPreset(style, frame, entry.getBoolean("dark_frame"), entry.getBoolean("date_only"),
                card, SignaturePresets.fromJson(entry.getJSONObject("text")),
                ToneState.Snapshot.fromJson(entry.getJSONObject("tone")));
    }

    String summary() {
        boolean custom = !tone.values().isEmpty() || !tone.curves().isNone();
        String effect = tone.preset() == ColorAdjustments.Preset.ORIGINAL || tone.strength() == 0
                ? (custom ? "自定义调色" : "原色")
                : tone.preset().label + " " + tone.strength() + "%" + (custom ? " + 微调" : "");
        return style.shortLabel() + " · " + effect;
    }
}
