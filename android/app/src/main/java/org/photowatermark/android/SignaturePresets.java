package org.photowatermark.android;

import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.drawable.GradientDrawable;
import android.text.InputFilter;
import android.view.Gravity;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Iterator;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Consumer;

final class SignaturePresets {
    private static final String KEY = "signature_presets";

    record Preset(String signature, SignaturePlacement.Location location, int scale, int opacity,
                  WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink) {}

    private SignaturePresets() {}

    static void save(SharedPreferences prefs, String title, Preset preset) throws JSONException {
        JSONObject stored = stored(prefs);
        JSONObject entry = new JSONObject()
                .put("signature", preset.signature()).put("position", preset.location().position().name())
                .put("on_photo_with_frame", preset.location().onPhotoWithFrame())
                .put("scale", preset.scale()).put("opacity", preset.opacity())
                .put("content", preset.content().name()).put("font", preset.font().name()).put("ink", preset.ink().name());
        WatermarkText.Point point = preset.location().point();
        if (point != null) entry.put("x", point.x()).put("y", point.y());
        stored.put(title, entry);
        prefs.edit().putString(KEY, stored.toString()).apply();
    }

    static Map<String, Preset> read(SharedPreferences prefs) {
        JSONObject stored = stored(prefs);
        Map<String, Preset> presets = new TreeMap<>();
        Iterator<String> titles = stored.keys();
        while (titles.hasNext()) {
            String title = titles.next();
            try {
                JSONObject entry = stored.getJSONObject(title);
                WatermarkText.Position position = WatermarkText.Position.valueOf(entry.getString("position"));
                WatermarkText.Point point = entry.has("x") && entry.has("y")
                        ? new WatermarkText.Point((float) entry.getDouble("x"), (float) entry.getDouble("y")) : null;
                presets.put(title, new Preset(entry.getString("signature"),
                        new SignaturePlacement.Location(position, point, entry.optBoolean("on_photo_with_frame")),
                        Math.max(50, Math.min(160, entry.getInt("scale"))),
                        Math.max(0, Math.min(100, entry.getInt("opacity"))),
                        WatermarkText.Content.valueOf(entry.getString("content")),
                        WatermarkText.Font.fromSaved(entry.getString("font")),
                        WatermarkText.Ink.valueOf(entry.getString("ink"))));
            } catch (JSONException | IllegalArgumentException ignored) {
                // 单条款式损坏时仍可套用其它款式。
            }
        }
        return presets;
    }

    private static JSONObject stored(SharedPreferences prefs) {
        try {
            return new JSONObject(prefs.getString(KEY, "{}"));
        } catch (JSONException ignored) {
            return new JSONObject();
        }
    }

    static void open(Context context, EditorAppearance.Palette colors, SharedPreferences prefs,
                     Preset current, boolean framed, Consumer<Preset> apply) {
        Map<String, Preset> presets = read(prefs);
        LinearLayout list = new LinearLayout(context);
        list.setOrientation(LinearLayout.VERTICAL);
        list.setPadding(dp(context, 20), dp(context, 8), dp(context, 20), dp(context, 8));
        if (presets.isEmpty()) {
            list.addView(label(context, "还没有已保存的签名款式", 14, colors.muted));
        }
        ScrollView scroll = new ScrollView(context);
        scroll.addView(list);
        AlertDialog dialog = new AlertDialog.Builder(context).setTitle("签名款式").setView(scroll)
                .setPositiveButton("保存当前款式", (d, which) -> namePreset(context, prefs, current))
                .setNegativeButton("关闭", null).create();
        presets.forEach((title, preset) -> {
            LinearLayout row = new LinearLayout(context);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(context, 12), dp(context, 4), dp(context, 4), dp(context, 4));
            GradientDrawable border = new GradientDrawable();
            border.setColor(colors.surface);
            border.setCornerRadius(dp(context, 9));
            border.setStroke(dp(context, 1), colors.border);
            row.setBackground(border);
            LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(-1, -2);
            size.bottomMargin = dp(context, 6);
            list.addView(row, size);

            LinearLayout copy = new LinearLayout(context);
            copy.setOrientation(LinearLayout.VERTICAL);
            copy.addView(label(context, title, 16, colors.ink));
            String position = framed && !preset.location().onPhotoWithFrame()
                    ? "边框底部" : preset.location().position().label;
            copy.addView(label(context, preset.font().label + " · " + preset.ink().label
                    + " · " + position, 12, colors.muted));
            row.addView(copy, new LinearLayout.LayoutParams(0, -2, 1));
            Button use = new Button(context, null, android.R.attr.borderlessButtonStyle);
            use.setText("套用");
            use.setTextColor(colors.accent);
            use.setContentDescription("套用签名款式：" + title);
            use.setOnClickListener(v -> {
                apply.accept(preset);
                dialog.dismiss();
            });
            row.addView(use, new LinearLayout.LayoutParams(dp(context, 64), dp(context, 48)));
        });
        dialog.show();
    }

    private static void namePreset(Context context, SharedPreferences prefs, Preset current) {
        EditText name = new EditText(context);
        name.setSingleLine();
        name.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        name.setHint("款式名称");
        LinearLayout field = new LinearLayout(context);
        field.setPadding(dp(context, 20), 0, dp(context, 20), 0);
        field.addView(name, new LinearLayout.LayoutParams(-1, -2));
        AlertDialog dialog = new AlertDialog.Builder(context).setTitle("保存签名款式").setView(field)
                .setNegativeButton("取消", null).setPositiveButton("保存", null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String title = name.getText().toString().trim();
            if (title.isEmpty()) {
                name.setError("请输入款式名称");
                return;
            }
            if (read(prefs).containsKey(title)) {
                new AlertDialog.Builder(context).setMessage("替换同名款式「" + title + "」？")
                        .setNegativeButton("取消", null)
                        .setPositiveButton("替换", (d, which) -> saveFromDialog(context, prefs, title, current, dialog))
                        .show();
                return;
            }
            saveFromDialog(context, prefs, title, current, dialog);
        });
    }

    private static void saveFromDialog(Context context, SharedPreferences prefs, String title,
                                       Preset current, AlertDialog dialog) {
        try {
            save(prefs, title, current);
            dialog.dismiss();
            Toast.makeText(context, "签名款式已保存", Toast.LENGTH_SHORT).show();
        } catch (JSONException ignored) {
            Toast.makeText(context, "签名款式保存失败", Toast.LENGTH_SHORT).show();
        }
    }

    private static int dp(Context context, int value) {
        return Math.round(context.getResources().getDisplayMetrics().density * value);
    }

    private static TextView label(Context context, String text, int size, int color) {
        TextView label = new TextView(context);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        return label;
    }
}
