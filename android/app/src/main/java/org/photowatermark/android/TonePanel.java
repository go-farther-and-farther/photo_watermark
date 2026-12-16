package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.Locale;
import java.util.function.IntConsumer;


// 面板通过代码创建，构造时绑定编辑状态。
@SuppressLint("ViewConstructor")
final class TonePanel extends LinearLayout {
    private final EditorAppearance.Palette colors;

    interface Listener {
        void changed(ToneControl control);
        void strengthChanged();
        void presetChanged();
        void developChanged();
        void resetRequested();
        void editStarted();
        void editFinished();
        void curveChanged();
        void undoRequested();
        void redoRequested();
        void expandToggled();
        void dragged(boolean up);
    }

    private enum ColorSection {
        BASIC("基本"), MIX("颜色混合"), GRADE("颜色分级");

        final String label;

        ColorSection(String label) { this.label = label; }
    }

    private record Slider(SeekBar bar, Button value) {}
    private record Tab(Button button, View underline) {}
    record Navigation(ToneControl.Group group, ColorSection section, ToneControl.Grade grade,
                      ToneCurves.Channel channel, int scrollY) {}

    private final ToneState state;
    private final Listener listener;
    private final EnumMap<ToneControl, Slider> sliders = new EnumMap<>(ToneControl.class);
    private final EnumMap<ToneControl.Group, LinearLayout> pages = new EnumMap<>(ToneControl.Group.class);
    private final EnumMap<ToneControl.Group, Tab> tabs = new EnumMap<>(ToneControl.Group.class);
    private final EnumMap<ColorSection, Button> sectionButtons = new EnumMap<>(ColorSection.class);
    private final EnumMap<ColorSection, LinearLayout> sections = new EnumMap<>(ColorSection.class);
    private final EnumMap<ToneControl.Band, Button> bandButtons = new EnumMap<>(ToneControl.Band.class);
    private final EnumMap<ToneControl.Band, LinearLayout> bandSliders = new EnumMap<>(ToneControl.Band.class);
    private final EnumMap<ToneControl.Grade, Button> gradeButtons = new EnumMap<>(ToneControl.Grade.class);
    private final EnumMap<ToneControl.Grade, LinearLayout> gradeSliders = new EnumMap<>(ToneControl.Grade.class);
    private final EnumMap<ColorAdjustments.Preset, Button> presetButtons = new EnumMap<>(ColorAdjustments.Preset.class);
    private final EnumMap<ColorAdjustments.Preset, ToneSample> samples = new EnumMap<>(ColorAdjustments.Preset.class);
    private final LinearLayout presetGrid;
    private final LinearLayout presetStrip;
    private final HorizontalScrollView presetScroller;
    private final ToneHistogram histogram;
    private Bitmap tile;
    private TonePanelMode mode;
    private boolean grid;
    private boolean expanded;
    private final ArrayList<View> editable = new ArrayList<>();
    private final FrameLayout handle;
    private final Button reset;
    private final Button undo;
    private final Button redo;
    private final Button expand;
    private final ScrollView scroll;
    private CheckBox highlight;
    private Slider strength;
    private TextView gradeLabel;
    private ColorWheelView wheel;
    private CurveEditorView curveEditor;
    private final EnumMap<ToneCurves.Channel, Button> channelButtons = new EnumMap<>(ToneCurves.Channel.class);
    private ToneCurves.Channel channel = ToneCurves.Channel.MASTER;
    private Button removePoint;
    private Button resetChannel;
    private TextView curvePoint;
    private ToneControl.Group group = ToneControl.Group.PRESET;
    private ColorSection section = ColorSection.BASIC;
    private ToneControl.Grade grade = ToneControl.Grade.SHADOW;
    private boolean editing = true;
    private boolean canUndo;
    private boolean canRedo;
    private float dragStart;

    // 拖动条的展开和收起操作也可以用旁边的按钮完成。
    @SuppressLint("ClickableViewAccessibility")
    TonePanel(Context context, EditorAppearance.Palette colors, ToneState state, Listener listener) {
        super(context);
        this.colors = colors;
        this.state = state;
        this.listener = listener;
        setOrientation(VERTICAL);
        setBackgroundColor(colors.surface);

        handle = new FrameLayout(context);
        View.OnTouchListener drag = (view, event) -> {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                dragStart = event.getRawY();
                getParent().requestDisallowInterceptTouchEvent(true);
            } else if (event.getActionMasked() == MotionEvent.ACTION_UP
                    || event.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                getParent().requestDisallowInterceptTouchEvent(false);
                if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                    float delta = event.getRawY() - dragStart;
                    if (Math.abs(delta) >= dp(24)) listener.dragged(delta < 0);
                    else view.performClick();
                }
            }
            return true;
        };
        handle.setOnTouchListener(drag);
        handle.setOnClickListener(v -> listener.expandToggled());
        handle.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        expand = action("", 14, listener::expandToggled);
        expand.setOnTouchListener(drag);
        expand.setPadding(0, 0, dp(51), 0);
        expand.setCompoundDrawables(null, null, EditorGlyph.icon(getContext(),
                R.drawable.ic_down, colors.muted, dp(18)), null);
        handle.addView(expand, new FrameLayout.LayoutParams(dp(120), -1, Gravity.CENTER));
        addView(handle, new LayoutParams(-1, dp(22)));

        LinearLayout categories = row();
        categories.setPadding(dp(12), 0, dp(12), 0);
        for (ToneControl.Group tab : ToneControl.Group.values()) {
            LinearLayout item = column();
            Button name = action(tab.label, 15, () -> {
                group = tab;
                showContent();
                requestSpace();
            });
            item.addView(name, new LayoutParams(-1, 0, 1));
            View underline = new View(context);
            item.setGravity(Gravity.CENTER_HORIZONTAL);
            item.addView(underline, new LayoutParams(dp(24), dp(2)));
            categories.addView(item, new LayoutParams(0, -1, 1));
            tabs.put(tab, new Tab(name, underline));
        }
        undo = toolAction("撤销调色", R.drawable.ic_undo, listener::undoRequested);
        redo = toolAction("重做调色", R.drawable.ic_redo, listener::redoRequested);
        reset = toolAction("重置调色", R.drawable.ic_restore, listener::resetRequested);
        for (Button action : new Button[]{undo, redo, reset}) {
            categories.addView(action, new LayoutParams(dp(44), -1));
        }
        addView(categories, new LayoutParams(-1, dp(46)));
        addDivider();

        scroll = new ScrollView(context);
        scroll.setClipToPadding(false);
        scroll.setPadding(dp(16), dp(6), dp(16), dp(6));
        LinearLayout content = column();
        scroll.addView(content, new ScrollView.LayoutParams(-1, -2));
        addView(scroll, new LayoutParams(-1, 0, 1));
        for (ToneControl.Group tab : ToneControl.Group.values()) {
            LinearLayout page = column();
            pages.put(tab, page);
            content.addView(page, new LayoutParams(-1, -2));
        }
        presetGrid = column();
        presetStrip = row();
        presetScroller = horizontal(presetStrip);
        histogram = new ToneHistogram(context, colors.dark);
        buildPresets();
        buildLight();
        buildColor();
        buildCurves();
        updateHistory(false, false);
        setMode(TonePanelMode.EXPANDABLE);
        setExpanded(false);
        showContent();
    }

    void setMode(TonePanelMode mode) {
        this.mode = mode;
        int expandable = mode == TonePanelMode.EXPANDABLE ? VISIBLE : GONE;
        handle.setVisibility(expandable);
        expand.setVisibility(expandable);
        reset.setVisibility(mode == TonePanelMode.FULLSCREEN ? GONE : VISIBLE);
        layoutPresets();
    }

    void setExpanded(boolean expanded) {
        this.expanded = expanded;
        layoutPresets();
        expand.setRotation(expanded ? 0 : 180);
        expand.setContentDescription(expanded ? "收起调色面板" : "展开调色面板");
    }

    void setEditingEnabled(boolean enabled) {
        editing = enabled;
        for (View view : editable) view.setEnabled(enabled);
        handle.setEnabled(enabled);
        updateHistory(canUndo, canRedo);
        refresh();
    }

    void updateHistory(boolean undoAvailable, boolean redoAvailable) {
        canUndo = undoAvailable;
        canRedo = redoAvailable;
        showAction(undo, canUndo);
        showAction(redo, canRedo);
    }

    private void showAction(Button button, boolean available) {
        button.setEnabled(editing && available);
        button.setAlpha(button.isEnabled() ? 1f : .5f);
    }

    void refresh() {
        presetButtons.forEach((preset, button) -> {
            boolean active = preset == state.preset();
            button.setSelected(active);
            button.setTextColor(active ? colors.accent : colors.muted);
            samples.get(preset).show(tile, active);
        });
        refreshStrength();
        if (highlight.isChecked() != state.highlightRecovery()) highlight.setChecked(state.highlightRecovery());
        sliders.forEach(this::updateSlider);
        refreshGrade();
        refreshCurve();
    }

    private void refreshStrength() {
        strength.bar().setProgress(state.strength());
        strength.bar().setEnabled(editing && state.preset() != ColorAdjustments.Preset.ORIGINAL);
        strength.value().setText(String.valueOf(state.strength()));
        strength.value().setContentDescription("色调强度 " + state.strength() + "，点按复位");
        strength.value().setEnabled(editing && state.strength() != ColorAdjustments.DEFAULT.strength());
    }

    private void refreshGrade() {
        updateSlider(grade.hue, sliders.get(grade.hue));
        updateSlider(grade.saturation, sliders.get(grade.saturation));
        gradeButtons.forEach((item, button) -> {
            segmentStyle(button, item == grade);
            GradientDrawable swatch = shape(gradeColor(item), colors.border, 2);
            swatch.setBounds(0, 0, dp(10), dp(10));
            button.setCompoundDrawables(swatch, null, null, null);
            button.setCompoundDrawablePadding(dp(2));
        });
        wheel.show(state.value(grade.hue), state.value(grade.saturation));
        gradeLabel.setText(getResources().getString(R.string.grade_values_short,
                state.value(grade.hue), state.value(grade.saturation)));
        gradeLabel.setContentDescription(getResources().getString(R.string.grade_values,
                state.value(grade.hue), state.value(grade.saturation)));
    }

    void setSample(Bitmap bitmap) {
        tile = bitmap;
        samples.forEach((preset, sample) -> sample.show(tile, preset == state.preset()));
    }

    void setHistogram(Bitmap image, Rect photoArea) {
        histogram.show(image, photoArea);
    }

    private void buildPresets() {
        LinearLayout presets = pages.get(ToneControl.Group.PRESET);
        for (ColorAdjustments.Preset preset : ColorAdjustments.Preset.values()) {
            Button button = action(preset.label, 13, () -> {
                state.preset(preset);
                refresh();
                listener.presetChanged();
            });
            ToneSample sample = new ToneSample(preset, colors.accent, getResources().getDisplayMetrics().density);
            samples.put(preset, sample);
            button.setCompoundDrawablePadding(dp(3));
            button.setGravity(Gravity.CENTER);
            button.setIncludeFontPadding(false);
            button.setStateListAnimator(null);
            presetButtons.put(preset, button);
        }
        presets.addView(presetGrid, new LayoutParams(-1, -2));
        presets.addView(presetScroller, new LayoutParams(-1, dp(106)));
        strength = addSlider(presets, "色调强度", 100, false, value -> {
            state.strength(value);
            refreshStrength();
            listener.strengthChanged();
        }, () -> {
            state.strength(ColorAdjustments.DEFAULT.strength());
            refreshStrength();
            listener.strengthChanged();
        });
    }

    private void layoutPresets() {
        boolean next = mode == TonePanelMode.FULLSCREEN || mode == TonePanelMode.EXPANDABLE && expanded;
        if (grid == next && presetButtons.get(ColorAdjustments.Preset.ORIGINAL).getParent() != null) return;
        grid = next;
        presetGrid.setVisibility(grid ? VISIBLE : GONE);
        presetScroller.setVisibility(grid ? GONE : VISIBLE);
        for (Button button : presetButtons.values()) {
            if (button.getParent() instanceof LinearLayout parent) parent.removeView(button);
        }
        presetGrid.removeAllViews();
        LinearLayout line = presetStrip;
        for (ColorAdjustments.Preset preset : ColorAdjustments.Preset.values()) {
            if (grid && preset.ordinal() % 4 == 0) {
                line = row();
                presetGrid.addView(line, new LayoutParams(-1, dp(96)));
            }
            line.addView(presetButtons.get(preset), grid ? new LayoutParams(0, -1, 1) : new LayoutParams(dp(86), -1));
        }
        if (!grid) presetScroller.post(() -> presetScroller.scrollTo(
                Math.max(0, presetButtons.get(state.preset()).getLeft() - dp(32)), 0));
    }

    @Override protected void onMeasure(int widthSpec, int heightSpec) {
        int width = MeasureSpec.getSize(widthSpec) - dp(32);
        boolean full = mode == TonePanelMode.FULLSCREEN;
        int available = MeasureSpec.getSize(heightSpec) - dp(59) - (handle.getVisibility() == VISIBLE ? dp(22) : 0);
        int rows = Math.max(1, presetGrid.getChildCount());
        int rowHeight = Math.max(dp(65), Math.min(dp(grid ? 130 : 116), (available - dp(48)) / rows));
        int imageWidth = grid ? Math.max(dp(40), width / 4 - dp(3)) : dp(82);
        int imageHeight = rowHeight - dp(30);
        if (grid) {
            for (int i = 0; i < rows; i++) presetGrid.getChildAt(i).getLayoutParams().height = rowHeight;
        } else presetScroller.getLayoutParams().height = rowHeight;
        samples.forEach((preset, sample) -> {
            if (sample.getBounds().width() != imageWidth || sample.getBounds().height() != imageHeight) {
                sample.setBounds(0, 0, imageWidth, imageHeight);
                presetButtons.get(preset).setCompoundDrawables(null, sample, null, null);
            }
        });
        LinearLayout light = pages.get(ToneControl.Group.LIGHT);
        int lightHeight = full ? Math.max(dp(39), Math.min(dp(52), available / light.getChildCount())) : dp(46);
        for (int i = 0; i < light.getChildCount(); i++) {
            light.getChildAt(i).getLayoutParams().height = lightHeight;
        }
        int curveHeight = Math.max(dp(166), available - dp(80));
        curveEditor.getLayoutParams().height = full ? Math.min(dp(370), curveHeight) : dp(174);
        int colorHeight = section == ColorSection.BASIC ? dp(223) : dp(219);
        boolean chart = full && section != ColorSection.GRADE && available >= colorHeight + dp(60);
        histogram.setVisibility(chart ? VISIBLE : GONE);
        histogram.getLayoutParams().height = Math.min(dp(190), Math.max(dp(60), available - colorHeight - dp(14)));
        super.onMeasure(widthSpec, heightSpec);
    }

    private void buildLight() {
        LinearLayout light = pages.get(ToneControl.Group.LIGHT);
        addControls(light, ToneControl.Group.LIGHT.controls());
        highlight = new CheckBox(getContext());
        highlight.setText(R.string.highlight_recovery);
        highlight.setTextColor(colors.ink);
        highlight.setButtonTintList(ColorStateList.valueOf(colors.accent));
        highlight.setChecked(state.highlightRecovery());
        highlight.setOnCheckedChangeListener((button, checked) -> {
            if (checked != state.highlightRecovery()) {
                state.highlightRecovery(checked);
                listener.developChanged();
            }
        });
        light.addView(highlight, new LayoutParams(-1, dp(48)));
        editable.add(highlight);
    }

    private void buildColor() {
        LinearLayout color = pages.get(ToneControl.Group.COLOR);
        LinearLayout picker = segmentRow(color);
        for (ColorSection item : ColorSection.values()) {
            Button button = action(item.label, 13, () -> {
                section = item;
                showContent();
                requestSpace();
            });
            picker.addView(button, new LayoutParams(0, -1, 1));
            sectionButtons.put(item, button);
            LinearLayout content = column();
            sections.put(item, content);
            color.addView(content, new LayoutParams(-1, -2));
        }
        LayoutParams distribution = new LayoutParams(-1, dp(100));
        distribution.setMargins(dp(4), dp(5), dp(4), dp(8));
        color.addView(histogram, distribution);
        addControls(sections.get(ColorSection.BASIC), ToneControl.Group.COLOR.controls());
        buildMix(sections.get(ColorSection.MIX));
        buildGrade(sections.get(ColorSection.GRADE));
    }

    private void buildMix(LinearLayout parent) {
        LinearLayout colors = row();
        colors.setGravity(Gravity.CENTER);
        for (ToneControl.Band band : ToneControl.Band.values()) {
            Button button = action("", 14, () -> {
                state.mixBand(band);
                showContent();
            });
            button.setContentDescription(band.label + "色带");
            LayoutParams params = new LayoutParams(dp(28), dp(28));
            if (band.ordinal() > 0) params.leftMargin = dp(10);
            colors.addView(button, params);
            bandButtons.put(band, button);
        }
        HorizontalScrollView strip = horizontal(colors);
        strip.setFillViewport(true);
        parent.addView(strip, new LayoutParams(-1, dp(42)));
        for (ToneControl.Band band : ToneControl.Band.values()) {
            LinearLayout controls = column();
            addControls(controls, band.controls());
            parent.addView(controls, new LayoutParams(-1, -2));
            bandSliders.put(band, controls);
        }
    }

    private void buildGrade(LinearLayout parent) {
        LinearLayout picker = segmentRow(parent);
        for (ToneControl.Grade item : ToneControl.Grade.values()) {
            Button button = action(item.label, 13, () -> {
                grade = item;
                showContent();
            });
            button.setPadding(dp(8), 0, dp(8), 0);
            picker.addView(button, new LayoutParams(0, -1, 1));
            gradeButtons.put(item, button);
        }
        wheel = new ColorWheelView(getContext(), new ColorWheelView.Listener() {
            @Override public void started() { listener.editStarted(); }

            @Override public void picked(int hue, int saturation) {
                if (state.value(grade.hue) != hue || state.value(grade.saturation) != saturation) {
                    state.set(grade.hue, hue);
                    state.set(grade.saturation, saturation);
                    refreshGrade();
                    listener.changed(grade.hue);
                }
            }

            @Override public void finished() { listener.editFinished(); }
        });
        editable.add(wheel);
        LinearLayout wheelRow = row();
        LinearLayout wheelColumn = column();
        wheelColumn.addView(wheel, new LayoutParams(-1, dp(128)));
        gradeLabel = new TextView(getContext());
        gradeLabel.setGravity(Gravity.CENTER);
        gradeLabel.setTextSize(12);
        gradeLabel.setTextColor(colors.muted);
        wheelColumn.addView(gradeLabel, new LayoutParams(-1, dp(22)));
        wheelRow.addView(wheelColumn, new LayoutParams(dp(128), -2));
        LinearLayout shared = column();
        LayoutParams sharedParams = new LayoutParams(0, -2, 1);
        sharedParams.leftMargin = dp(16);
        wheelRow.addView(shared, sharedParams);
        addControls(shared, ToneControl.GRADE_BLEND, ToneControl.GRADE_BALANCE);
        parent.addView(wheelRow, new LayoutParams(-1, -2));
        for (ToneControl.Grade item : ToneControl.Grade.values()) {
            LinearLayout controls = column();
            parent.addView(controls, new LayoutParams(-1, -2));
            addControls(controls, item.hue, item.saturation);
            gradeSliders.put(item, controls);
        }
    }

    private void buildCurves() {
        LinearLayout page = pages.get(ToneControl.Group.CURVE);
        LinearLayout picker = segmentRow(page);
        for (ToneCurves.Channel item : ToneCurves.Channel.values()) {
            Button button = action(item.label, 13, () -> {
                channel = item;
                refreshCurve();
            });
            channelButtons.put(item, button);
            picker.addView(button, new LayoutParams(0, -1, 1));
        }
        curveEditor = new CurveEditorView(getContext(), colors, new CurveEditorView.Listener() {
            @Override public void started() { listener.editStarted(); }
            @Override public void changed(ToneCurves.Curve curve) { setCurve(curve); }
            @Override public void selectionChanged() { refreshCurveActions(); }
            @Override public void finished() { listener.editFinished(); }
        });
        curveEditor.setBackground(shape(colors.canvas, colors.border, 10));
        editable.add(curveEditor);
        page.addView(curveEditor, new LayoutParams(-1, dp(174)));

        LinearLayout actions = row();
        curvePoint = new TextView(getContext());
        curvePoint.setSingleLine();
        curvePoint.setTextColor(colors.muted);
        curvePoint.setTextSize(12);
        actions.addView(curvePoint, new LayoutParams(0, -2, 1));
        removePoint = action("删点", 13, curveEditor::removeSelected);
        removePoint.setTextColor(colors.accent);
        removePoint.setContentDescription("删除选中的曲线点");
        actions.addView(removePoint, new LayoutParams(dp(48), -1));
        resetChannel = action("重置通道", 13, () -> setCurve(ToneCurves.Curve.IDENTITY));
        resetChannel.setTextColor(colors.accent);
        actions.addView(resetChannel, new LayoutParams(dp(78), -1));
        page.addView(actions, new LayoutParams(-1, dp(40)));
    }

    private void setCurve(ToneCurves.Curve curve) {
        state.curves(state.curves().with(channel, curve));
        refreshCurve();
        listener.curveChanged();
    }

    private void refreshCurve() {
        channelButtons.forEach((item, button) -> segmentStyle(button, item == channel));
        int color = switch (channel) {
            case MASTER -> colors.accent;
            case RED -> 0xffbb3c45;
            case GREEN -> 0xff167348;
            case BLUE -> 0xff285ab7;
        };
        curveEditor.show(state.curves().curve(channel), colors.readableTone(color));
        refreshCurveActions();
    }

    private void refreshCurveActions() {
        ToneCurves.Point point = curveEditor.selectedPoint();
        curvePoint.setText(point == null ? getResources().getString(R.string.curve_add_point)
                : getResources().getString(R.string.curve_point, point.x(), point.y()));
        showAction(removePoint, curveEditor.canRemove());
        showAction(resetChannel, !state.curves().curve(channel).equals(ToneCurves.Curve.IDENTITY));
    }

    private void requestSpace() {
        if (group == ToneControl.Group.CURVE || (group == ToneControl.Group.COLOR && section != ColorSection.BASIC)) {
            listener.dragged(true);
        }
    }

    private void showContent() {
        pages.forEach((item, page) -> page.setVisibility(item == group ? VISIBLE : GONE));
        tabs.forEach((item, tab) -> {
            tab.button().setSelected(item == group);
            tab.button().setTextColor(item == group ? colors.accent : colors.muted);
            tab.underline().setBackgroundColor(item == group ? colors.accent : Color.TRANSPARENT);
        });
        sections.forEach((item, page) -> page.setVisibility(item == section ? VISIBLE : GONE));
        sectionButtons.forEach((item, button) -> segmentStyle(button, item == section));
        bandSliders.forEach((item, page) -> page.setVisibility(item == state.mixBand() ? VISIBLE : GONE));
        bandButtons.forEach((item, button) -> {
            boolean selected = item == state.mixBand();
            button.setSelected(selected);
            GradientDrawable dot = shape(item.color, item.color, 14);
            if (selected) {
                LayerDrawable ring = new LayerDrawable(new android.graphics.drawable.Drawable[]{
                        shape(colors.surface, colors.ink, 14), dot});
                ring.setLayerInset(1, dp(4), dp(4), dp(4), dp(4));
                button.setBackground(ring);
            } else {
                button.setBackground(dot);
            }
        });
        gradeSliders.forEach((item, page) -> page.setVisibility(item == grade ? VISIBLE : GONE));
        scroll.scrollTo(0, 0);
        refresh();
    }

    Navigation navigation() {
        return new Navigation(group, section, grade, channel, scroll.getScrollY());
    }

    void restoreNavigation(Navigation saved) {
        group = saved.group();
        section = saved.section();
        grade = saved.grade();
        channel = saved.channel();
        showContent();
        scroll.post(() -> scroll.scrollTo(0, saved.scrollY()));
    }

    private void addControls(LinearLayout parent, ToneControl... controls) {
        for (ToneControl control : controls) {
            boolean besideWheel = control == ToneControl.GRADE_BLEND || control == ToneControl.GRADE_BALANCE;
            Slider slider = addSlider(parent, control.label, control.max - control.min, besideWheel,
                    value -> change(control, value + control.min),
                    () -> change(control, control.defaultValue));
            sliders.put(control, slider);
        }
    }

    private void change(ToneControl control, int value) {
        if (state.value(control) != value) {
            state.set(control, value);
            if (control == grade.hue || control == grade.saturation) {
                refreshGrade();
            } else {
                updateSlider(control, sliders.get(control));
            }
            listener.changed(control);
        }
    }

    private void updateSlider(ToneControl control, Slider slider) {
        int value = state.value(control);
        slider.bar().setProgress(value - control.min);
        String label;
        if (control == ToneControl.EXPOSURE) {
            label = String.format(Locale.ROOT, value == 0 ? "%.2f" : "%+.2f", value / 100.0);
        } else {
            label = value > 0 && control.min < 0 ? "+" + value : String.valueOf(value);
        }
        slider.value().setText(label);
        slider.value().setContentDescription(control.label + " " + label + "，点按复位");
        slider.value().setEnabled(editing && value != control.defaultValue);
        slider.value().setTextColor(value == control.defaultValue ? colors.ink : colors.accent);
    }

    private Slider addSlider(LinearLayout parent, String label, int max, boolean narrow,
                             IntConsumer changed, Runnable reset) {
        LinearLayout labels = row();
        TextView name = new TextView(getContext());
        name.setText(label);
        name.setTextColor(colors.ink);
        name.setTextSize(14);
        labels.addView(name, narrow ? new LayoutParams(0, -2, 1) : new LayoutParams(dp(72), -2));
        Button value = action("", 13, reset);
        value.setBackground(shape(colors.canvas, colors.canvas, 8));
        value.setTextColor(colors.ink);
        parent.addView(labels, new LayoutParams(-1, dp(narrow ? 32 : 46)));

        SeekBar slider = new SeekBar(getContext());
        slider.setMax(max);
        slider.setContentDescription(label);
        slider.setPadding(dp(8), 0, dp(8), 0);
        slider.setProgressTintList(ColorStateList.valueOf(colors.accent));
        slider.setThumbTintList(ColorStateList.valueOf(colors.accent));
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
                if (fromUser) changed.accept(progress);
            }
            @Override public void onStartTrackingTouch(SeekBar bar) { listener.editStarted(); }
            @Override public void onStopTrackingTouch(SeekBar bar) { listener.editFinished(); }
        });
        if (narrow) {
            parent.addView(slider, new LayoutParams(-1, dp(36)));
        } else {
            LayoutParams track = new LayoutParams(0, -1, 1);
            track.rightMargin = dp(8);
            labels.addView(slider, track);
        }
        labels.addView(value, new LayoutParams(dp(56), dp(32)));
        editable.add(slider);
        return new Slider(slider, value);
    }

    private LinearLayout segmentRow(LinearLayout parent) {
        LinearLayout row = row();
        row.setBackground(shape(colors.canvas, colors.canvas, 16));
        LayoutParams params = new LayoutParams(-1, dp(32));
        params.topMargin = dp(3);
        params.bottomMargin = dp(4);
        parent.addView(row, params);
        return row;
    }

    private void addDivider() {
        View rule = new View(getContext());
        rule.setBackgroundColor(colors.border);
        addView(rule, new LayoutParams(-1, dp(1)));
    }

    private int gradeColor(ToneControl.Grade item) {
        return Color.HSVToColor(new float[]{state.value(item.hue) % 360, state.value(item.saturation) / 100f, 1f});
    }

    private void segmentStyle(Button button, boolean selected) {
        button.setSelected(selected);
        button.setTextColor(selected ? colors.ink : colors.muted);
        button.setBackground(shape(selected ? colors.surface : colors.canvas, selected ? colors.border : colors.canvas, 16));
    }

    private Button toolAction(String label, int icon, Runnable onClick) {
        Button button = action("", 13, onClick);
        button.setContentDescription(label);
        button.setPadding(dp(12), 0, 0, 0);
        button.setCompoundDrawables(EditorGlyph.icon(getContext(), icon, colors.ink, dp(20)), null, null, null);
        return button;
    }

    private Button action(String label, int size, Runnable action) {
        Button button = new Button(getContext());
        button.setAllCaps(false);
        button.setSingleLine();
        button.setText(label);
        button.setTextSize(size);
        button.setTextColor(colors.muted);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setMinHeight(0);
        button.setMinimumHeight(0);
        button.setPadding(0, 0, 0, 0);
        button.setBackgroundColor(Color.TRANSPARENT);
        button.setOnClickListener(view -> action.run());
        editable.add(button);
        return button;
    }

    private HorizontalScrollView horizontal(LinearLayout children) {
        HorizontalScrollView strip = new HorizontalScrollView(getContext());
        strip.setHorizontalScrollBarEnabled(false);
        strip.addView(children, new HorizontalScrollView.LayoutParams(-2, -1));
        return strip;
    }

    private GradientDrawable shape(int fill, int stroke, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setStroke(dp(1), stroke);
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

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
