package org.photowatermark.android;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.function.Consumer;
import java.util.function.Function;

import org.photowatermark.android.WatermarkRenderer.Style;

/** 样式选择和主页编辑共用一个网格。退出时丢弃尚未保存的勾选。 */
final class StyleLibrary {
    private final Context context;
    private final EditorAppearance.Palette colors;
    private final Dialog dialog;
    private final TextView title;
    private final TextView hint;
    private final TextView edit;
    private final TextView close;
    private final TextView reset;
    private final List<Style> original;
    private final ArrayList<Style> draft;
    private final Style selected;
    private final EnumMap<Style, Button> tiles = new EnumMap<>(Style.class);
    private boolean editing;

    StyleLibrary(Context context, EditorAppearance.Palette colors, List<Style> home, Style selected,
                 Function<Style, Button> card, Consumer<Style> pick, Consumer<List<Style>> save) {
        this.context = context;
        this.colors = colors;
        this.selected = selected;
        original = home;
        draft = new ArrayList<>(home);
        dialog = new Dialog(context);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout sheet = column();
        GradientDrawable surface = new GradientDrawable();
        surface.setColor(colors.surface);
        float r = dp(20);
        surface.setCornerRadii(new float[]{r, r, r, r, 0, 0, 0, 0});
        sheet.setBackground(surface);
        sheet.setPadding(dp(14), dp(6), dp(14), dp(6));
        LinearLayout header = new LinearLayout(context);
        title = label(18, colors.ink);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        title.setPadding(dp(8), 0, 0, 0);
        header.addView(title, new LinearLayout.LayoutParams(0, -1, 1));
        edit = label(15, colors.accent);
        edit.setOnClickListener(v -> {
            if (editing) {
                save.accept(List.copyOf(draft));
                dialog.dismiss();
            } else {
                editing = true;
                refresh();
            }
        });
        header.addView(edit, new LinearLayout.LayoutParams(dp(82), -1));
        sheet.addView(header, new LinearLayout.LayoutParams(-1, dp(54)));
        hint = label(13, colors.muted);
        hint.setText("按点选顺序显示 1–4 款，点已选样式可移除");
        sheet.addView(hint, new LinearLayout.LayoutParams(-1, dp(34)));
        ScrollView scroll = new ScrollView(context);
        LinearLayout grid = column();
        LinearLayout row = null;
        int tileHeight = Math.min(156, (context.getResources().getConfiguration().screenWidthDp - 30) / 3 + 28);
        for (Style option : HomeStyles.ALL) {
            if (tiles.size() % 3 == 0) {
                row = new LinearLayout(context);
                grid.addView(row, new LinearLayout.LayoutParams(-1, dp(tileHeight)));
            }
            Button tile = card.apply(option);
            tile.setOnClickListener(v -> {
                if (!editing) {
                    dialog.dismiss();
                    pick.accept(option);
                    return;
                }
                if (!draft.remove(option)) {
                    if (draft.size() >= HomeStyles.LIMIT) {
                        Toast.makeText(context, "主页已满，先点一款已选样式移除", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    draft.add(option);
                }
                refresh();
            });
            tiles.put(option, tile);
            row.addView(tile, new LinearLayout.LayoutParams(0, -1, 1));
        }
        scroll.addView(grid);
        sheet.addView(scroll, new LinearLayout.LayoutParams(-1, -2, 1));
        LinearLayout actions = new LinearLayout(context);
        reset = label(14, colors.ink);
        reset.setText("恢复默认");
        reset.setOnClickListener(v -> {
            draft.clear();
            draft.addAll(HomeStyles.DEFAULTS);
            refresh();
        });
        actions.addView(reset, new LinearLayout.LayoutParams(0, -1, 1));
        close = label(15, colors.muted);
        close.setOnClickListener(v -> {
            if (!editing) {
                dialog.dismiss();
                return;
            }
            editing = false;
            draft.clear();
            draft.addAll(original);
            refresh();
        });
        actions.addView(close, new LinearLayout.LayoutParams(0, -1, 1));
        sheet.addView(actions, new LinearLayout.LayoutParams(-1, dp(52)));
        refresh();
        dialog.setContentView(sheet);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setGravity(Gravity.BOTTOM);
        window.setLayout(-1, -2);
        dialog.show();
    }

    private void refresh() {
        title.setText(editing ? "主页样式  " + draft.size() + " / " + HomeStyles.LIMIT : "全部样式");
        hint.setVisibility(editing ? View.VISIBLE : View.GONE);
        reset.setVisibility(editing ? View.VISIBLE : View.GONE);
        close.setText(editing ? "取消" : "关闭");
        edit.setText(editing ? "保存" : "编辑主页");
        edit.setEnabled(!editing || !draft.isEmpty());
        edit.setAlpha(edit.isEnabled() ? 1 : .4f);
        tiles.forEach((style, button) -> {
            int index = draft.indexOf(style);
            boolean checked = editing ? index >= 0 : selected == style;
            String label = (editing && checked ? (index + 1) + "  " : "") + style.shortLabel();
            button.setText(label);
            button.setContentDescription(editing ? "主页样式 " + label : style.shortLabel());
            button.setSelected(checked);
            WatermarkStyleGlyph glyph = (WatermarkStyleGlyph) button.getCompoundDrawables()[1];
            glyph.setSelected(checked);
        });
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(context);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private TextView label(int size, int color) {
        TextView text = new TextView(context);
        text.setGravity(Gravity.CENTER);
        text.setTextSize(size);
        text.setTextColor(color);
        return text;
    }

    private int dp(int value) {
        return Math.round(value * context.getResources().getDisplayMetrics().density);
    }
}
