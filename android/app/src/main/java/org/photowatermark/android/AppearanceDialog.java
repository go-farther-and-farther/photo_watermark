package org.photowatermark.android;

import android.app.AlertDialog;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.EnumMap;
import java.util.function.Consumer;

/** 先在弹窗预览主题，只有应用后才写入设置。 */
final class AppearanceDialog {
    private final Context context;
    private final EditorAppearance.Palette chrome;
    private final EnumMap<EditorAppearance.Preset, View> cards = new EnumMap<>(EditorAppearance.Preset.class);
    private final EditText[] fields = new EditText[3];
    private final View[] chips = new View[3];
    private final LinearLayout sample;
    private final LinearLayout customPanel;
    private final TextView sampleMode;
    private final TextView sampleSave;
    private final ImageView samplePhoto;
    private final boolean hasPhoto;
    private EditorAppearance.Preset selected;
    private EditorAppearance.Custom custom;
    private AlertDialog dialog;

    AppearanceDialog(Context context, EditorAppearance current, Drawable photo,
                     Consumer<EditorAppearance> applied) {
        this.context = context;
        chrome = current.palette();
        selected = current.preset();
        custom = current.custom();

        ScrollView scroll = new ScrollView(context);
        scroll.setBackgroundColor(chrome.surface);
        LinearLayout content = column();
        content.setPadding(dp(16), dp(4), dp(16), dp(10));
        scroll.addView(content);

        sample = column();
        sample.setPadding(dp(10), dp(8), dp(10), dp(10));
        sample.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        LinearLayout sampleHeader = row();
        sampleMode = text("照片预览", 13);
        sampleMode.setTypeface(null, Typeface.BOLD);
        sampleHeader.addView(sampleMode, new LinearLayout.LayoutParams(0, dp(32), 1));
        sampleSave = text("保存", 12);
        sampleSave.setGravity(Gravity.CENTER);
        sampleHeader.addView(sampleSave, new LinearLayout.LayoutParams(dp(48), dp(28)));
        sample.addView(sampleHeader);
        samplePhoto = new ImageView(context);
        samplePhoto.setScaleType(ImageView.ScaleType.FIT_CENTER);
        samplePhoto.setPadding(dp(4), dp(4), dp(4), dp(4));
        Drawable.ConstantState photoState = photo == null ? null : photo.getConstantState();
        hasPhoto = photoState != null;
        if (hasPhoto) samplePhoto.setImageDrawable(photoState.newDrawable().mutate());
        sample.addView(samplePhoto, params(dp(90), 4));
        content.addView(sample, params(-2, 0));

        LinearLayout options = null;
        EditorAppearance.Preset[] presets = EditorAppearance.Preset.values();
        for (int i = 0; i < presets.length; i++) {
            if (i % 2 == 0) {
                options = row();
                content.addView(options, params(-2, i == 0 ? 12 : 6));
            }
            EditorAppearance.Preset preset = presets[i];
            LinearLayout card = choice(preset, current.custom());
            LinearLayout.LayoutParams place = new LinearLayout.LayoutParams(0, dp(52), 1);
            if (i % 2 == 1) place.setMarginStart(dp(8));
            options.addView(card, place);
            cards.put(preset, card);
        }

        customPanel = column();
        content.addView(customPanel, params(-2, 12));
        addField(0, "界面底色", custom.background());
        addField(1, "强调色", custom.accent());
        addField(2, "照片画布", custom.viewfinder());

        dialog = new AlertDialog.Builder(context).setTitle("界面配色").setView(scroll)
                .setNegativeButton("取消", null).setPositiveButton("应用", null).create();
        dialog.setOnShowListener(ignored -> {
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setTextColor(chrome.accent);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setTextColor(new ColorStateList(
                    new int[][]{new int[]{-android.R.attr.state_enabled}, new int[]{}},
                    new int[]{chrome.muted, chrome.accent}));
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
                if (selected == EditorAppearance.Preset.CUSTOM && !readFields()) return;
                dialog.dismiss();
                applied.accept(new EditorAppearance(selected, custom));
            });
        });
        dialog.getWindow().setSoftInputMode(android.view.WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        refresh();
        dialog.show();
    }

    private LinearLayout choice(EditorAppearance.Preset preset, EditorAppearance.Custom defaults) {
        EditorAppearance.Palette theme = new EditorAppearance(preset, defaults).palette();
        LinearLayout card = row();
        card.setPadding(dp(8), 0, dp(6), 0);
        LinearLayout swatches = row();
        for (int color : new int[]{theme.background, theme.accent, theme.viewfinder}) {
            View dot = new View(context);
            dot.setBackground(shape(color, chrome.border, 7));
            LinearLayout.LayoutParams place = new LinearLayout.LayoutParams(dp(14), dp(14));
            place.setMarginEnd(dp(2));
            swatches.addView(dot, place);
        }
        card.addView(swatches);
        TextView name = text(preset.label, 13);
        name.setGravity(Gravity.CENTER);
        name.setTypeface(null, Typeface.BOLD);
        card.addView(name, new LinearLayout.LayoutParams(0, -1, 1));
        card.setContentDescription(preset.label);
        card.setFocusable(true);
        card.setOnClickListener(view -> {
            selected = preset;
            if (selected == EditorAppearance.Preset.CUSTOM) readFields();
            refresh();
        });
        return card;
    }

    private void addField(int index, String label, int color) {
        LinearLayout row = row();
        row.addView(text(label, 14), new LinearLayout.LayoutParams(0, dp(48), 1));
        View chip = chips[index] = new View(context);
        LinearLayout.LayoutParams swatch = new LinearLayout.LayoutParams(dp(36), dp(36));
        swatch.setMarginEnd(dp(8));
        chip.setContentDescription("选取" + label);
        chip.setOnClickListener(view -> pickColor(index, label));
        row.addView(chip, swatch);
        EditText field = fields[index] = new EditText(context);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        field.setSingleLine(true);
        field.setImeOptions(EditorInfo.IME_ACTION_DONE);
        field.setTextSize(14);
        field.setTextColor(chrome.ink);
        field.setTypeface(Typeface.MONOSPACE);
        field.setPadding(dp(8), 0, dp(8), 0);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(7)});
        field.setContentDescription(label + "色值");
        field.setHint("#RRGGBB");
        field.setHintTextColor(chrome.muted);
        field.setBackground(shape(chrome.canvas, chrome.border, 9));
        field.setText(EditorAppearance.hex(color));
        field.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                readFields();
                refresh();
            }
            @Override public void afterTextChanged(Editable value) {}
        });
        row.addView(field, new LinearLayout.LayoutParams(dp(106), dp(44)));
        customPanel.addView(row, params(-2, 4));
    }

    private void pickColor(int index, String label) {
        LinearLayout choices = column();
        choices.setPadding(dp(14), 0, dp(14), 0);
        AlertDialog picker = new AlertDialog.Builder(context).setTitle(label)
                .setView(choices).setNegativeButton("取消", null).create();
        for (EditorAppearance.Preset preset : EditorAppearance.Preset.values()) {
            if (preset == EditorAppearance.Preset.CUSTOM) continue;
            int value = switch (index) {
                case 0 -> preset.colors.background();
                case 1 -> preset.colors.accent();
                default -> preset.colors.viewfinder();
            };
            LinearLayout option = row();
            option.setPadding(dp(8), 0, dp(8), 0);
            option.setBackground(new RippleDrawable(ColorStateList.valueOf(chrome.ripple),
                    shape(chrome.surface, chrome.border, 9), null));
            option.setContentDescription(preset.label + " " + EditorAppearance.hex(value));
            View dot = new View(context);
            dot.setBackground(shape(value, chrome.border, 8));
            option.addView(dot, new LinearLayout.LayoutParams(dp(30), dp(30)));
            TextView name = text(preset.label, 14);
            name.setPadding(dp(9), 0, 0, 0);
            option.addView(name, new LinearLayout.LayoutParams(0, -1, 1));
            option.addView(text(EditorAppearance.hex(value), 12));
            option.setOnClickListener(view -> {
                fields[index].setText(EditorAppearance.hex(value));
                picker.dismiss();
            });
            choices.addView(option, params(dp(46), 4));
        }
        picker.show();
        picker.getButton(AlertDialog.BUTTON_NEGATIVE).setTextColor(chrome.accent);
    }

    private boolean readFields() {
        int[] values = new int[fields.length];
        for (int i = 0; i < fields.length; i++) {
            Integer value = EditorAppearance.parseHex(fields[i].getText().toString());
            if (value == null) return false;
            values[i] = value;
        }
        custom = new EditorAppearance.Custom(values[0], values[1], values[2]);
        return true;
    }

    private void refresh() {
        EditorAppearance.Palette p = new EditorAppearance(selected, custom).palette();
        sample.setBackground(shape(p.background, p.border, 14));
        sampleMode.setTextColor(p.ink);
        sampleSave.setTextColor(p.onAccent);
        sampleSave.setBackground(shape(p.accent, p.accent, 10));
        samplePhoto.setBackground(shape(p.viewfinder, p.viewfinder, 10));
        if (!hasPhoto) {
            samplePhoto.setScaleType(ImageView.ScaleType.CENTER);
            samplePhoto.setImageDrawable(new EditorGlyph(EditorTool.STYLE, p.onViewfinder, dp(30)));
        }
        for (var entry : cards.entrySet()) {
            boolean active = entry.getKey() == selected;
            View card = entry.getValue();
            card.setSelected(active);
            card.setBackground(new RippleDrawable(ColorStateList.valueOf(chrome.ripple),
                    shape(active ? chrome.selected : chrome.surface, active ? chrome.accent : chrome.border, 11), null));
        }
        customPanel.setVisibility(selected == EditorAppearance.Preset.CUSTOM ? View.VISIBLE : View.GONE);
        int[] samples = {custom.background(), custom.accent(), custom.viewfinder()};
        for (int i = 0; i < chips.length; i++) {
            chips[i].setBackground(shape(samples[i], chrome.border, 8));
        }
        if (dialog != null && dialog.isShowing()) {
            boolean valid = selected != EditorAppearance.Preset.CUSTOM || readFields();
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(valid);
        }
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(context);
        row.setGravity(Gravity.CENTER_VERTICAL);
        return row;
    }

    private LinearLayout column() {
        LinearLayout column = new LinearLayout(context);
        column.setOrientation(LinearLayout.VERTICAL);
        return column;
    }

    private TextView text(String label, int size) {
        TextView text = new TextView(context);
        text.setText(label);
        text.setTextSize(size);
        text.setTextColor(chrome.ink);
        text.setGravity(Gravity.CENTER_VERTICAL);
        return text;
    }

    private GradientDrawable shape(int fill, int border, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(radius));
        shape.setStroke(dp(1), border);
        return shape;
    }

    private LinearLayout.LayoutParams params(int height, int margin) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, height);
        params.topMargin = dp(margin);
        return params;
    }

    private int dp(float value) { return Math.round(context.getResources().getDisplayMetrics().density * value); }
}
