package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.app.AlertDialog;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

import java.util.function.Consumer;
import java.util.function.Function;


// 设置页由编辑器创建，关闭时回到原来所在的工具。
@SuppressLint("ViewConstructor")
final class SettingsPage extends LinearLayout {
    private final EditorAppearance.Palette colors;

    private record Choice(TextView value, TextView hint) {}

    private final Consumer<TonePanelMode> modeChanged;
    private final Consumer<ExportOptions> exportChanged;
    private final DeviceCapability device;
    private boolean qualityAuto;
    private final Choice toneChoice;
    private final Choice performanceChoice;
    private final Choice resolutionChoice;
    private final Choice formatChoice;
    private final LinearLayout qualitySection;
    private final TextView qualityValue;
    private final LinearLayout exifSection;
    private final Button back;
    private TonePanelMode mode;
    private ExportOptions options;

    SettingsPage(Context context, EditorAppearance.Palette colors, TonePanelMode mode, ExportOptions options, DeviceCapability device,
                 boolean qualityAuto, Runnable onBack, Runnable onAbout, Consumer<TonePanelMode> modeChanged,
                 Consumer<ExportOptions> exportChanged, EditorAppearance theme, Runnable onAppearance,
                 Consumer<EditorAppearance> applyTheme) {
        super(context);
        this.colors = colors;
        this.mode = mode;
        this.options = options;
        this.device = device;
        this.qualityAuto = qualityAuto;
        this.modeChanged = modeChanged;
        this.exportChanged = exportChanged;
        setOrientation(VERTICAL);
        setBackgroundColor(colors.background);
        setAccessibilityPaneTitle("设置");

        LinearLayout header = row();
        header.setBackgroundColor(colors.surface);
        back = new Button(context);
        back.setText(R.string.settings_back_glyph);
        back.setTextSize(26);
        back.setTextColor(colors.ink);
        back.setBackgroundColor(colors.surface);
        back.setContentDescription("返回编辑页");
        back.setOnClickListener(view -> onBack.run());
        header.addView(back, new LayoutParams(dp(52), -1));
        TextView title = text("设置", 18, colors.ink);
        title.setTypeface(null, Typeface.BOLD);
        title.setGravity(Gravity.CENTER);
        header.addView(title, new LayoutParams(0, -1, 1));
        header.addView(new View(context), new LayoutParams(dp(52), 1));
        addView(header, new LayoutParams(-1, dp(52)));
        divider(this, 0);

        ScrollView scroll = new ScrollView(context);
        scroll.setFillViewport(true);
        addView(scroll, new LayoutParams(-1, 0, 1));
        LinearLayout content = column();
        content.setPadding(dp(16), dp(12), dp(16), dp(16));
        scroll.addView(content, new ScrollView.LayoutParams(-1, -2));

        heading(content, "外观", 0);
        LinearLayout appearance = card(content);
        choice(appearance, "界面配色", false, onAppearance).value().setText(theme.preset().label);
        LinearLayout swatches = row();
        swatches.setPadding(dp(10), 0, dp(10), dp(8));
        for (EditorAppearance.Preset preset : EditorAppearance.Preset.values()) {
            if (preset == EditorAppearance.Preset.CUSTOM) continue;
            EditorAppearance next = new EditorAppearance(preset, theme.custom());
            Button swatch = new Button(context);
            swatch.setMinWidth(0);
            swatch.setMinimumWidth(0);
            swatch.setPadding(0, 0, 0, 0);
            swatch.setContentDescription("切换到" + preset.label + "配色");
            swatch.setSelected(theme.preset() == preset);
            swatch.setTooltipText(preset.label);
            swatch.setBackgroundColor(0);
            int color = next.palette().dark ? preset.colors.accent() : preset.colors.background();
            GradientDrawable dot = shape(color, 14);
            dot.setStroke(dp(1), colors.border);
            GradientDrawable ring = shape(0, 18);
            if (swatch.isSelected()) ring.setStroke(dp(2), colors.accent);
            android.graphics.drawable.LayerDrawable sample = new android.graphics.drawable.LayerDrawable(
                    new android.graphics.drawable.Drawable[]{ring, dot});
            sample.setLayerInset(1, dp(4), dp(4), dp(4), dp(4));
            sample.setBounds(0, 0, dp(36), dp(36));
            swatch.setCompoundDrawables(null, sample, null, null);
            swatch.setOnClickListener(v -> applyTheme.accept(next));
            swatches.addView(swatch, new LayoutParams(0, dp(44), 1));
        }
        appearance.addView(swatches, new LayoutParams(-1, -2));

        heading(content, "编辑", 14);
        LinearLayout editing = card(content);
        toneChoice = choice(editing, "调色面板样式", false, this::chooseToneMode);

        heading(content, "导出", 16);
        LinearLayout export = card(content);
        performanceChoice = choice(export, "性能模式", true, this::choosePerformance);
        divider(export, 16);
        resolutionChoice = choice(export, "分辨率", false, () -> choose("分辨率",
                ExportOptions.Resolution.values(), this.options.resolution(), value -> value.label,
                value -> update(new ExportOptions(this.options.performance(), value, this.options.format(),
                        this.options.jpegQuality(), this.options.keepExif()))));
        divider(export, 16);
        formatChoice = choice(export, "文件格式", false, () -> choose("文件格式",
                ExportOptions.Format.values(), this.options.format(), value -> value.label,
                value -> update(new ExportOptions(this.options.performance(), this.options.resolution(), value,
                        this.options.jpegQuality(), this.options.keepExif()))));

        qualitySection = column();
        divider(qualitySection, 16);
        LinearLayout qualityTitle = row();
        qualityTitle.setPadding(dp(16), 0, dp(16), 0);
        qualityTitle.addView(text("JPEG 质量", 15, colors.ink), new LayoutParams(0, -2, 1));
        qualityValue = text("", 14, colors.muted);
        qualityTitle.addView(qualityValue, new LayoutParams(-2, -2));
        qualitySection.addView(qualityTitle, new LayoutParams(-1, dp(36)));
        SeekBar quality = new SeekBar(context);
        quality.setPadding(dp(16), 0, dp(16), 0);
        quality.setContentDescription("JPEG 质量");
        quality.setMax(50);
        quality.setProgress(Math.max(0, Math.min(50, options.jpegQuality() - 50)));
        quality.setThumbTintList(ColorStateList.valueOf(colors.accent));
        quality.setProgressTintList(ColorStateList.valueOf(colors.accent));
        quality.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
                if (fromUser) update(new ExportOptions(SettingsPage.this.options.performance(),
                        SettingsPage.this.options.resolution(), SettingsPage.this.options.format(),
                        progress + 50, SettingsPage.this.options.keepExif()));
            }
            @Override public void onStartTrackingTouch(SeekBar bar) {}
            @Override public void onStopTrackingTouch(SeekBar bar) {}
        });
        qualitySection.addView(quality, new LayoutParams(-1, dp(38)));
        export.addView(qualitySection, new LayoutParams(-1, -2));

        exifSection = column();
        divider(exifSection, 16);
        LinearLayout exifRow = row();
        exifRow.setPadding(dp(16), dp(12), dp(16), dp(12));
        LinearLayout exifLabels = column();
        exifLabels.addView(text("保留相机和曝光信息", 15, colors.ink));
        exifLabels.addView(text("导出照片时去掉定位信息", 12, colors.muted));
        exifRow.addView(exifLabels, new LayoutParams(0, -2, 1));
        Switch keepExif = new Switch(context);
        keepExif.setContentDescription("保留相机和曝光信息");
        keepExif.setThumbTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},
                new int[]{}}, new int[]{colors.accent, colors.muted}));
        keepExif.setTrackTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},
                new int[]{}}, new int[]{colors.selected, colors.border}));
        keepExif.setChecked(options.keepExif());
        keepExif.setOnCheckedChangeListener((button, checked) -> update(new ExportOptions(
                this.options.performance(), this.options.resolution(), this.options.format(),
                this.options.jpegQuality(), checked)));
        exifRow.setOnClickListener(view -> keepExif.toggle());
        exifRow.addView(keepExif, new LayoutParams(-2, dp(48)));
        exifSection.addView(exifRow, new LayoutParams(-1, -2));
        export.addView(exifSection, new LayoutParams(-1, -2));

        heading(content, "关于", 16);
        LinearLayout about = card(content);
        choice(about, "项目介绍", false, onAbout);

        TextView version = text(context.getString(R.string.app_version, BuildConfig.VERSION_NAME), 12, colors.muted);
        version.setPadding(dp(4), dp(18), 0, 0);
        content.addView(version);
        refresh();
    }

    void showFor(boolean collage) {
        exifSection.setVisibility(collage ? GONE : VISIBLE);
        setVisibility(VISIBLE);
        back.requestFocus();
    }

    private void update(ExportOptions changed) {
        options = changed;
        refresh();
        exportChanged.accept(changed);
    }

    private void refresh() {
        toneChoice.value().setText(mode.label);
        performanceChoice.value().setText(options.performance().label);
        ExportOptions.Performance perf = options.performance();
        String hint = perf.description;
        if (perf == ExportOptions.Performance.AUTO && !device.supportsMax()) {
            hint = "本机 " + device.summary() + "，未达自动开启门槛（12 GB 内存、8 核）；按可用内存尽量保留原尺寸";
        } else if (perf == ExportOptions.Performance.MAX && qualityAuto) {
            hint = "本机 " + device.summary() + "，已自动开启；内存不足时才回退缩小";
        }
        performanceChoice.hint().setText(hint);
        resolutionChoice.value().setText(options.resolution().label);
        formatChoice.value().setText(options.format().label);
        qualityValue.setText(getResources().getString(R.string.settings_quality_percent, options.jpegQuality()));
        qualitySection.setVisibility(options.format() == ExportOptions.Format.JPEG ? VISIBLE : GONE);
    }

    private void chooseToneMode() {
        Context context = getContext();
        ScrollView scroll = new ScrollView(context);
        LinearLayout choices = column();
        choices.setPadding(dp(12), dp(8), dp(12), dp(4));
        scroll.addView(choices, new ScrollView.LayoutParams(-1, -2));
        AlertDialog dialog = new AlertDialog.Builder(context).setTitle("调色面板样式")
                .setView(scroll).setNegativeButton("取消", null).create();
        for (TonePanelMode item : TonePanelMode.values()) {
            LinearLayout option = row();
            option.setPadding(dp(12), dp(6), dp(12), dp(6));
            option.setMinimumHeight(dp(58));
            option.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple),
                    shape(item == mode ? colors.selected : colors.surface, 10), null));
            option.setContentDescription(item.label);
            RadioButton check = new RadioButton(context);
            check.setChecked(item == mode);
            check.setClickable(false);
            check.setFocusable(false);
            check.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            option.addView(check, new LayoutParams(dp(36), -2));
            LinearLayout labels = column();
            labels.addView(text(item.label, 14, colors.ink));
            labels.addView(text(switch (item) {
                case PINNED -> "固定在照片下方，分类始终可见";
                case EXPANDABLE -> "平时收起，向上拖动或点箭头展开";
                case FULLSCREEN -> "点「调色」打开全屏页面";
            }, 12, colors.muted));
            option.addView(labels, new LayoutParams(0, -2, 1));
            option.setOnClickListener(view -> {
                mode = item;
                refresh();
                modeChanged.accept(item);
                dialog.dismiss();
            });
            choices.addView(option, new LayoutParams(-1, -2));
        }
        dialog.show();
    }

    // 和「调色面板样式」一样的带说明行单选列表。
    private void choosePerformance() {
        Context context = getContext();
        ScrollView scroll = new ScrollView(context);
        LinearLayout choices = column();
        choices.setPadding(dp(12), dp(8), dp(12), dp(4));
        scroll.addView(choices, new ScrollView.LayoutParams(-1, -2));
        AlertDialog dialog = new AlertDialog.Builder(context).setTitle("性能模式")
                .setView(scroll).setNegativeButton("取消", null).create();
        for (ExportOptions.Performance item : ExportOptions.Performance.values()) {
            LinearLayout option = row();
            option.setPadding(dp(12), dp(6), dp(12), dp(6));
            option.setMinimumHeight(dp(58));
            option.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple),
                    shape(item == options.performance() ? colors.selected : colors.surface, 10), null));
            option.setContentDescription(item.label);
            RadioButton check = new RadioButton(context);
            check.setChecked(item == options.performance());
            check.setClickable(false);
            check.setFocusable(false);
            check.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            option.addView(check, new LayoutParams(dp(36), -2));
            LinearLayout labels = column();
            labels.addView(text(item.label, 14, colors.ink));
            labels.addView(text(item.description, 12, colors.muted));
            option.addView(labels, new LayoutParams(0, -2, 1));
            option.setOnClickListener(view -> {
                qualityAuto = item == ExportOptions.Performance.MAX && qualityAuto;
                update(new ExportOptions(item, options.resolution(), options.format(),
                        options.jpegQuality(), options.keepExif()));
                dialog.dismiss();
            });
            choices.addView(option, new LayoutParams(-1, -2));
        }
        dialog.show();
    }

    private <T extends Enum<T>> void choose(String title, T[] choices, T current, Function<T, String> label,
                                             Consumer<T> picked) {
        String[] labels = new String[choices.length];
        for (int i = 0; i < choices.length; i++) labels[i] = label.apply(choices[i]);
        new AlertDialog.Builder(getContext()).setTitle(title)
                .setSingleChoiceItems(labels, current.ordinal(), (dialog, index) -> {
                    picked.accept(choices[index]);
                    dialog.dismiss();
                }).setNegativeButton("取消", null).show();
    }

    private Choice choice(LinearLayout parent, String label, boolean showHint, Runnable action) {
        LinearLayout choice = column();
        choice.setMinimumHeight(dp(56));
        choice.setPadding(dp(16), dp(4), dp(14), dp(4));
        choice.setGravity(Gravity.CENTER_VERTICAL);
        choice.setContentDescription(label);
        choice.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple), null,
                shape(colors.surface, 0)));
        choice.setOnClickListener(view -> action.run());
        LinearLayout summary = row();
        summary.addView(text(label, 15, colors.ink), new LayoutParams(0, dp(38), 1));
        TextView value = text("", 14, colors.muted);
        summary.addView(value, new LayoutParams(-2, -2));
        TextView arrow = text("›", 21, colors.muted);
        arrow.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        summary.addView(arrow, new LayoutParams(dp(24), -2));
        choice.addView(summary, new LayoutParams(-1, -2));
        TextView hint = text("", 12, colors.muted);
        hint.setVisibility(showHint ? VISIBLE : GONE);
        if (showHint) hint.setPadding(0, 0, 0, dp(5));
        choice.addView(hint, new LayoutParams(-1, -2));
        parent.addView(choice, new LayoutParams(-1, -2));
        return new Choice(value, hint);
    }

    private void heading(LinearLayout parent, String label, int top) {
        TextView view = text(label, 13, colors.muted);
        view.setTypeface(null, Typeface.BOLD);
        view.setPadding(dp(4), 0, 0, 0);
        LayoutParams params = new LayoutParams(-1, dp(28));
        params.topMargin = dp(top);
        parent.addView(view, params);
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout card = column();
        card.setBackground(shape(colors.surface, 16));
        card.setClipToOutline(true);
        parent.addView(card, new LayoutParams(-1, -2));
        return card;
    }

    private void divider(LinearLayout parent, int inset) {
        View line = new View(getContext());
        line.setBackgroundColor(colors.border);
        LayoutParams params = new LayoutParams(-1, dp(1));
        params.setMarginStart(dp(inset));
        params.setMarginEnd(dp(inset));
        parent.addView(line, params);
    }

    private GradientDrawable shape(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(getContext());
        row.setGravity(Gravity.CENTER_VERTICAL);
        return row;
    }

    private LinearLayout column() {
        LinearLayout column = new LinearLayout(getContext());
        column.setOrientation(VERTICAL);
        return column;
    }

    private TextView text(String value, int size, int color) {
        TextView view = new TextView(getContext());
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }

    private int dp(float value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
