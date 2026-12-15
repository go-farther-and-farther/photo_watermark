package org.photowatermark.android;

import android.app.AlertDialog;
import android.app.Dialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.Window;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONException;

import java.util.TreeSet;
import java.util.function.Consumer;

final class WatermarkPresetDialog {
    private final Context context;
    private final EditorAppearance.Palette colors;
    private final SharedPreferences presets;
    private final Consumer<WatermarkPreset> apply;
    private final Dialog dialog;
    private final LinearLayout list;

    WatermarkPresetDialog(Context context, EditorAppearance.Palette colors, WatermarkPreset current,
                          boolean batch, Consumer<WatermarkPreset> apply) {
        this.context = context;
        this.colors = colors;
        this.apply = apply;
        // 独立存放，每个名称只读写自己的一条记录。
        presets = context.getSharedPreferences("watermark_presets", Context.MODE_PRIVATE);
        dialog = new Dialog(context);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout sheet = column();
        GradientDrawable surface = new GradientDrawable();
        surface.setColor(colors.surface);
        float r = dp(20);
        surface.setCornerRadii(new float[]{r, r, r, r, 0, 0, 0, 0});
        sheet.setBackground(surface);
        sheet.setPadding(dp(16), dp(4), dp(16), dp(18));

        LinearLayout header = new LinearLayout(context);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = label("组合方案", 18, colors.ink);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        Button close = action("关闭", colors.muted);
        close.setOnClickListener(v -> dialog.dismiss());
        header.addView(close, new LinearLayout.LayoutParams(dp(60), dp(52)));
        sheet.addView(header);
        TextView hint = label("重新选图会重置调色，保留水印。"
                + (batch ? "\n方案套用到整批，保留单张指定的签名位置。" : ""), 13, colors.muted);
        hint.setPadding(dp(4), 0, 0, dp(14));
        sheet.addView(hint);

        ScrollView scroll = new ScrollView(context);
        list = column();
        scroll.addView(list);
        sheet.addView(scroll, new LinearLayout.LayoutParams(-1, -2, 1));
        Button save = action("保存当前调色和水印", colors.onAccent);
        GradientDrawable fill = new GradientDrawable();
        fill.setCornerRadius(dp(16));
        fill.setColor(colors.accent);
        save.setBackground(fill);
        save.setTextSize(15);
        save.setOnClickListener(v -> PresetNameDialog.open(context, "组合方案", presets::contains, name -> {
            presets.edit().putString(name, current.encode()).apply();
            refresh();
            scroll.scrollTo(0, 0);
        }));
        LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(-1, dp(48));
        size.topMargin = dp(10);
        sheet.addView(save, size);
        refresh();
        dialog.setContentView(sheet);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setGravity(Gravity.BOTTOM);
        window.setLayout(-1, -2);
        dialog.show();
    }

    private void refresh() {
        list.removeAllViews();
        for (String name : new TreeSet<>(presets.getAll().keySet())) {
            try {
                addRow(name, WatermarkPreset.decode(presets.getString(name, "")));
            } catch (JSONException | IllegalArgumentException | ClassCastException ignored) {
                // 保留损坏的记录，仍允许用户单独替换或删除。
                addRow(name, null);
            }
        }
        if (list.getChildCount() == 0) {
            TextView empty = label("还没有保存的方案", 14, colors.muted);
            empty.setGravity(Gravity.CENTER);
            list.addView(empty, new LinearLayout.LayoutParams(-1, dp(44)));
        }
    }

    private void addRow(String name, WatermarkPreset preset) {
        LinearLayout row = new LinearLayout(context);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(10), dp(8), dp(4), dp(8));
        GradientDrawable background = new GradientDrawable();
        background.setColor(colors.background);
        background.setCornerRadius(dp(12));
        background.setStroke(dp(1), colors.border);
        row.setBackground(background);
        LinearLayout copy = column();
        TextView title = label(name, 15, colors.ink);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        copy.addView(title);
        copy.addView(label(preset == null ? "无法读取方案" : preset.summary(), 12, colors.muted));
        row.addView(copy, new LinearLayout.LayoutParams(0, -2, 1));
        Button use = action("套用", colors.accent);
        use.setContentDescription("套用组合方案：" + name);
        use.setEnabled(preset != null);
        use.setAlpha(preset != null ? 1f : .4f);
        use.setOnClickListener(v -> {
            dialog.dismiss();
            apply.accept(preset);
        });
        row.addView(use, new LinearLayout.LayoutParams(dp(60), dp(48)));
        Button delete = action("删除", colors.muted);
        delete.setContentDescription("删除组合方案：" + name);
        delete.setOnClickListener(v -> new AlertDialog.Builder(context)
                .setMessage("删除组合方案「" + name + "」？").setNegativeButton("取消", null)
                .setPositiveButton("删除", (d, which) -> {
                    presets.edit().remove(name).apply();
                    refresh();
                }).show());
        row.addView(delete, new LinearLayout.LayoutParams(dp(56), dp(48)));
        LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(-1, -2);
        size.bottomMargin = dp(8);
        list.addView(row, size);
    }

    private LinearLayout column() {
        LinearLayout view = new LinearLayout(context);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }

    private TextView label(String text, int size, int color) {
        TextView label = new TextView(context);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        label.setPadding(dp(4), 0, 0, 0);
        return label;
    }

    private Button action(String text, int color) {
        Button button = new Button(context, null, android.R.attr.borderlessButtonStyle);
        button.setText(text);
        button.setTextSize(14);
        button.setTextColor(color);
        button.setPadding(0, 0, 0, 0);
        return button;
    }

    private int dp(int value) {
        return Math.round(context.getResources().getDisplayMetrics().density * value);
    }
}
