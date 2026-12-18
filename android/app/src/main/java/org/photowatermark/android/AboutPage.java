package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.AbsoluteSizeSpan;
import android.text.style.StyleSpan;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;


// 关于页由设置页入口打开，展示项目介绍、主页地址、更新记录和开源许可。
@SuppressLint("ViewConstructor")
final class AboutPage extends LinearLayout {
    private final EditorAppearance.Palette colors;

    // 项目主页地址：点按用浏览器打开，长按复制。
    private static final String QQ_GROUP = "960527149";
    private static final String PROJECT_URL = "https://github.com/go-farther-and-farther/photo_watermark";
    private static final String PROJECT_INTRO = "开源的照片加水印工具：批量加水印、相机 RAW 显影、调色和拼图。成品保存在系统相册的「照片水印」相册。";
    // 主要功能：名称与说明。
    private static final String[][] FEATURES = {
            {"水印样式", HomeStyles.ALL.size() + " 组，可自选主页常用样式"},
            {"有线相机", "选片、只看新拍、边拍边收"},
            {"RAW 显影", "内置 LibRaw，可按原尺寸导出"},
            {"调色", "光线、颜色混合、颜色分级、曲线"},
            {"拼图", "2–9 张，多种布局与画布比例"},
            {"签名", "可拖动定位，内置中文艺术字体"},
    };
    // 更新记录：版本与说明，由新到旧。
    private static final String[][] CHANGELOG = {
            {"1.13.0", "新增票根、蓝图和倒影三款相框，可设为主页常用样式，也能和调色一起保存为方案。"},
            {"1.12.0", "有线相机记住上次读卡结果，再次连接可只看新拍。参数条改为贴边，留白框加宽。新增侧题签、日历卡和银幕。"},
            {"1.11.0", "有线相机增加索尼、佳能、富士和松下，支持从 USB 存储选片。"},
            {"1.10.0", "支持尼康 Z7 有线选片和边拍边收。"},
            {"1.9.0", "重新选图时自动重置调色，保留水印。水印页可保存和套用调色与水印的组合方案，底栏会提示已调色。"},
            {"1.8.0", "新增胶片、时间印、取色条和拍立得，主页可自选常用样式。全屏调色提供照片预设网格，设置里可快速换色。更新图标，加入 QQ 交流群。"},
            {"1.7.0", "放大单张预览，样式用当前照片展示。新增独立版式工具和全屏看图，批量保存显示张数。文字九宫格和调色滑杆更紧凑。"},
            {"1.6.0", "默认使用石墨暗房配色，预览画布通栏。参数条和纯色边框调整字号与留白，参数卡改用双栏，并按相机匹配字标。"},
            {"1.5.5", "模糊边框保留更多背景轮廓，加入柔和投影，默认按机型匹配品牌字标。"},
            {"1.5.4", "按边框整理水印样式，可调边框宽度和底栏高度。在文字面板选字体、内容和字号。"},
            {"1.5.3", "可在照片详情里修改水印显示的机型和拍摄参数，可恢复读取值。调小默认参数条的字号。"},
            {"1.5.2", "机型用独立的标题字样。参数和签名按各自的字号、字体排版，常见品牌统一大小写。"},
            {"1.5.1", "精简签名字体。保留文楷、思源宋体、两款西文斜体及两种基础选项。西文字体用西文显示预览。"},
            {"1.5.0", "更新编辑器外观。可预览和保存五套主题，也可自定义界面底色、强调色与照片画布。"},
            {"1.4.0", "字体增加到十款，新增得意黑、站酷快乐体、文楷 GB2312 和思源宋体；字体选择改为全屏分组列表"},
            {"1.3.0", "按内存和 CPU 自动开启最高画质，分辨率不降低；设置里新增项目介绍和更新记录"},
            {"1.2.2", "边框和文字可以独立设置。模糊边框同时显示机身型号和拍摄参数，文字可以放在边框底部、移到照片上或隐藏"},
            {"1.2.1", "签名拖动支持撤销和中线提示。批量选图时可以单独调整某张照片的签名，也可以保存常用款式"},
            {"1.2.0", "签名支持自由拖动，新增马善政楷书和龙藏手写两款中文艺术字体"},
            {"1.1.1", "修复系统相册授权入口和部分图片导入问题"},
            {"1.1.0", "照片浏览新增相册页，扩充文件夹浏览支持的图片格式"},
            {"1.0.1", "新增文件夹照片浏览器，支持在授权目录中浏览和多选"},
            {"1.0.0", "新增独立设置页、RGB 曲线，以及调色撤销和重做"},
            {"0.9.0", "新增三种调色面板布局、八色混合和颜色分级"},
            {"0.8.0", "RAW 曝光和白平衡改在显影阶段处理，新增高光恢复"},
    };
    // 开源许可：本项目许可之外使用的第三方组件。
    private static final String[] LICENSE_LINES = {
            "LibRaw 0.22.3（CDDL 1.0）",
            "文楷 GB2312（霞鹜文楷的子集）、思源宋体（SIL OFL 1.1）",
            "Playfair Display、Montserrat（SIL OFL 1.1）",
    };

    private final Button back;

    AboutPage(Context context, EditorAppearance.Palette colors, Runnable onBack) {
        super(context);
        this.colors = colors;
        setOrientation(VERTICAL);
        setBackgroundColor(colors.canvas);
        setAccessibilityPaneTitle("关于");

        LinearLayout header = row();
        header.setBackgroundColor(colors.surface);
        back = new Button(context);
        back.setText(R.string.settings_back_glyph);
        back.setTextSize(26);
        back.setTextColor(colors.ink);
        back.setBackgroundColor(colors.surface);
        back.setContentDescription("返回设置页");
        back.setOnClickListener(view -> onBack.run());
        header.addView(back, new LayoutParams(dp(52), -1));
        TextView title = text("关于", 18, colors.ink);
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

        heading(content, "应用", 0);
        LinearLayout app = card(content);
        app.setPadding(dp(16), dp(12), dp(16), dp(2));
        LinearLayout brand = row();
        ImageView icon = new ImageView(context);
        icon.setImageResource(R.mipmap.ic_launcher);
        brand.addView(icon, new LayoutParams(dp(50), dp(50)));
        LinearLayout titleBlock = column();
        titleBlock.setPadding(dp(12), 0, 0, 0);
        brand.addView(titleBlock, new LayoutParams(0, -2, 1));
        app.addView(brand);
        TextView name = text("照片水印", 20, colors.ink);
        name.setTypeface(null, Typeface.BOLD);
        titleBlock.addView(name, new LayoutParams(-1, -2));
        TextView edition = text("安卓版 " + BuildConfig.VERSION_NAME + " · 支持 Android 10 及以上", 13, colors.muted);
        edition.setPadding(0, dp(3), 0, 0);
        titleBlock.addView(edition, new LayoutParams(-1, -2));
        TextView intro = text(PROJECT_INTRO, 14, colors.ink);
        intro.setPadding(0, dp(10), 0, dp(14));
        app.addView(intro, new LayoutParams(-1, -2));

        divider(app, 0);
        LinearLayout group = row();
        group.addView(text("QQ 交流群", 15, colors.ink), new LayoutParams(0, -2, 1));
        group.addView(text(QQ_GROUP, 15, colors.ink));
        TextView copy = text("复制", 14, colors.accent);
        copy.setGravity(Gravity.CENTER);
        group.addView(copy, new LayoutParams(dp(58), -1));
        group.setContentDescription("复制 QQ 群号 " + QQ_GROUP);
        group.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple), null, shape(colors.surface, 8)));
        group.setOnClickListener(view -> copyText("QQ 群号", QQ_GROUP));
        app.addView(group, new LayoutParams(-1, dp(48)));

        heading(content, "主要功能", 16);
        LinearLayout features = card(content);
        features.setPadding(dp(16), dp(12), dp(16), dp(6));
        for (String[] item : FEATURES) features.addView(featureRow(item[0], item[1]));

        heading(content, "项目主页", 16);
        LinearLayout home = card(content);
        home.setPadding(dp(6), dp(6), dp(6), dp(10));
        TextView link = text(PROJECT_URL, 14, colors.accent);
        link.setPadding(dp(10), dp(8), dp(10), dp(8));
        link.setContentDescription("打开项目主页 " + PROJECT_URL);
        link.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple), null, shape(colors.surface, 0)));
        link.setOnClickListener(view -> openProjectHome());
        link.setOnLongClickListener(view -> {
            copyAddress();
            return true;
        });
        home.addView(link, new LayoutParams(-1, -2));
        TextView linkHint = text("点按打开项目主页，长按复制地址", 12, colors.muted);
        linkHint.setPadding(dp(10), 0, dp(10), 0);
        home.addView(linkHint, new LayoutParams(-1, -2));

        heading(content, "更新记录", 16);
        LinearLayout history = card(content);
        history.setPadding(dp(16), dp(12), dp(16), dp(4));
        for (String[] entry : CHANGELOG) {
            TextView version = text(entry[0], 13, colors.ink);
            version.setTypeface(null, Typeface.BOLD);
            version.setPadding(0, dp(6), 0, 0);
            history.addView(version, new LayoutParams(-1, -2));
            TextView note = text(entry[1], 13, colors.ink);
            note.setPadding(0, dp(1), 0, 0);
            history.addView(note, new LayoutParams(-1, -2));
        }
        TextView more = text("更早版本见项目主页", 12, colors.muted);
        more.setPadding(0, dp(8), 0, 0);
        history.addView(more, new LayoutParams(-1, -2));

        heading(content, "开源许可", 16);
        LinearLayout licenses = card(content);
        licenses.setPadding(dp(16), dp(12), dp(16), dp(12));
        licenses.addView(text("本项目采用 MIT 许可", 13, colors.ink), new LayoutParams(-1, -2));
        TextView thirdParty = text("第三方组件", 13, colors.ink);
        thirdParty.setTypeface(null, Typeface.BOLD);
        thirdParty.setPadding(0, dp(10), 0, 0);
        licenses.addView(thirdParty, new LayoutParams(-1, -2));
        for (String line : LICENSE_LINES) {
            TextView item = text(line, 13, colors.muted);
            item.setPadding(0, dp(3), 0, 0);
            licenses.addView(item, new LayoutParams(-1, -2));
        }
    }

    // 由外部在回到本页时调用，和设置页一样把焦点移到返回按钮。
    void show() {
        setVisibility(VISIBLE);
        back.requestFocus();
    }

    // 点按地址用浏览器打开；没有可处理的应用时退回复制地址。
    private void openProjectHome() {
        try {
            getContext().startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(PROJECT_URL)));
        } catch (ActivityNotFoundException error) {
            copyAddress();
        }
    }

    // 复制地址到剪贴板并提示，不需要任何权限。
    private void copyAddress() {
        copyText("项目主页", PROJECT_URL);
    }

    private void copyText(String label, String value) {
        ClipboardManager clipboard = (ClipboardManager) getContext().getSystemService(Context.CLIPBOARD_SERVICE);
        if (clipboard == null) return;
        clipboard.setPrimaryClip(ClipData.newPlainText(label, value));
        if (android.os.Build.VERSION.SDK_INT < 33) {
            Toast.makeText(getContext(), "已复制" + label, Toast.LENGTH_SHORT).show();
        }
    }

    // 主要功能一行：名称加粗稍大，说明跟随其后，放不下自动折行。
    private TextView featureRow(String name, String detail) {
        SpannableStringBuilder builder = new SpannableStringBuilder(name);
        builder.setSpan(new StyleSpan(Typeface.BOLD), 0, name.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        builder.setSpan(new AbsoluteSizeSpan(14, true), 0, name.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        builder.append(" · ").append(detail);
        TextView view = text(builder, 13, colors.ink);
        view.setPadding(0, dp(6), 0, 0);
        return view;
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
        card.setBackground(shape(colors.surface, 14));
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

    private TextView text(CharSequence value, int size, int color) {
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
