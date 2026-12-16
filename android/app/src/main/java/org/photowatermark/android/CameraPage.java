package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.app.AlertDialog;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.text.TextUtils;
import android.text.format.Formatter;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.AbsListView;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.GridView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.concurrent.Future;
import java.util.function.Consumer;

import org.photowatermark.android.CameraCatalog.Filter;
import org.photowatermark.android.CameraCatalog.Photo;

/** 从相机挑选原片，或在前台接收新拍摄的照片。退出时只交回本地媒体库地址。 */
@SuppressLint({"ViewConstructor", "SetTextI18n"})
final class CameraPage extends LinearLayout implements CameraSession.Listener {
    private final EditorAppearance.Palette colors;
    private final int limit;
    private final Consumer<List<Uri>> exit;
    private final Runnable pickFolder;
    private final CameraConnector connector;
    private final Button refresh;
    private final LinearLayout body;
    private final FolderPreviewLoader large = new FolderPreviewLoader(1440);
    private final FolderPreviewLoader small = new FolderPreviewLoader();
    private final ArrayList<Photo> catalog = new ArrayList<>();
    private final ArrayList<Photo> added = new ArrayList<>();
    private final LinkedHashSet<Photo> selected = new LinkedHashSet<>();
    private final EnumMap<Filter, Button> filters = new EnumMap<>(Filter.class);
    private final ArrayList<Uri> originals = new ArrayList<>();
    private CameraSession session;
    private String camera;
    private Filter filter = Filter.ALL;
    private List<Photo> visible = List.of();
    private GridView grid;
    private TextView status;
    private TextView count;
    private TextView savePath;
    private TextView transferTitle;
    private Button primary;
    private Button latest;
    private Button newOnly;
    private LinearLayout empty;
    private TextView emptyHint;
    private Button showAll;
    private boolean onlyNew;
    private boolean hasPrevious;
    private boolean saveFailed;
    private Button toggle;
    private LinearLayout strip;
    private FolderPreviewLoader.Preview hero;
    private TextView filename;
    private int remaining;
    private int skipped;
    private boolean busy;
    private boolean live;
    private boolean stopping;
    private boolean editAfterStop;
    private Uri single;
    private boolean reviewing;
    private boolean paused;
    private boolean disconnected;
    private boolean folder;
    private boolean savedToDownloads;
    private AlertDialog dialog;

    CameraPage(Context context, EditorAppearance.Palette colors, int limit, Runnable pickFolder,
               Consumer<List<Uri>> exit) {
        super(context);
        this.colors = colors;
        this.limit = limit;
        this.exit = exit;
        this.pickFolder = pickFolder;
        setOrientation(VERTICAL);
        setBackgroundColor(colors.background);
        LinearLayout header = row();
        header.setPadding(dp(10), 0, dp(10), 0);
        Button back = button("‹", false, this::back);
        back.setTextSize(30);
        back.setContentDescription("返回编辑页");
        header.addView(back, dp(58), dp(46));
        TextView title = text("有线相机", 18, colors.ink);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        header.addView(title, flex());
        refresh = button("检测", false, this::refresh);
        header.addView(refresh, dp(58), dp(46));
        addView(header, -1, dp(54));
        body = column();
        body.setPadding(dp(10), 0, dp(10), 0);
        addView(body, fill());
        connector = new CameraConnector(context, message -> status.setText(message), this::connect, this::unplug);
        welcome("等待连接相机");
    }

    private void welcome(String message) {
        body.removeAllViews();
        refresh.setVisibility(VISIBLE);
        refresh.setText("检测");
        refresh.setEnabled(true);
        reviewing = false;
        grid = null;
        ScrollView scroll = new ScrollView(getContext());
        scroll.setFillViewport(true);
        LinearLayout steps = column();
        steps.setGravity(Gravity.CENTER);
        steps.setPadding(dp(10), dp(12), dp(10), dp(16));
        ImageView icon = new ImageView(getContext());
        icon.setImageResource(R.drawable.ic_camera);
        icon.setColorFilter(colors.accent);
        steps.addView(icon, dp(56), dp(56));
        status = text(message, 19, colors.ink);
        status.setTypeface(Typeface.DEFAULT_BOLD);
        steps.addView(status, space(-1, -2, 10));
        String[] hints = {"在手机设置中开启 OTG，装好相机存储卡", "用 USB 数据线直连手机，打开相机",
                "按下方提示选传输模式，允许 USB 访问"};
        for (int i = 0; i < hints.length; i++) {
            LinearLayout step = row();
            TextView index = text(String.valueOf(i + 1), 13, colors.accent);
            index.setBackground(shape(colors.selected, 0, 12));
            step.addView(index, dp(24), dp(24));
            TextView hint = text(hints[i], 13, colors.ink);
            hint.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            hint.setPadding(dp(12), 0, 0, 0);
            step.addView(hint, flex());
            steps.addView(step, space(-1, -2, i == 0 ? 20 : 12));
        }
        LinearLayout guide = column();
        guide.setBackground(shape(colors.surface, 0, 15));
        guide.setPadding(dp(14), dp(12), dp(14), dp(12));
        TextView title = text("相机 USB 模式", 14, colors.ink);
        title.setGravity(Gravity.START);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        guide.addView(title);
        for (CameraBrand brand : CameraBrand.values()) {
            LinearLayout line = row();
            TextView name = text(brand.label, 13, colors.accent);
            name.setGravity(Gravity.START);
            line.addView(name, dp(46), -2);
            TextView mode = text(brand.mode, 12, colors.ink);
            mode.setGravity(Gravity.START);
            line.addView(mode, flex());
            guide.addView(line, space(-1, -2, 8));
        }
        steps.addView(guide, space(-1, -2, 20));
        steps.addView(button("重新检测", true, this::refresh), space(dp(264), dp(46), 20));
        steps.addView(button("从 USB 存储导入", false, pickFolder), space(dp(264), dp(46), 10));
        steps.addView(text("已挂载成磁盘时，选择相机的 DCIM 文件夹", 12, colors.muted), space(-1, -2, 14));
        steps.addView(text("仅复制原片，不改动相机存储卡", 12, colors.muted), space(-1, -2, 5));
        scroll.addView(steps, -1, -2);
        body.addView(scroll, fill());
    }

    private void refresh() {
        if (busy) return;
        if (session != null && !disconnected) {
            browse();
        } else {
            welcome("正在检测 USB 相机…");
            connector.retry();
            if (session == null) postDelayed(() -> {
                if (session == null && status.getText().toString().startsWith("正在检测")) {
                    status.setText("未发现相机，请检查 OTG 和数据线");
                }
            }, 1100);
        }
    }

    void connect(CameraSource source) {
        if (session != null) session.close();
        folder = source.isFolder();
        if (folder) connector.pause(true);
        disconnected = false;
        filter = Filter.ALL;
        selected.clear();
        status.setText(folder ? "正在打开 USB 存储…" : "正在连接相机…");
        refresh.setEnabled(false);
        session = new CameraSession(getContext(), source, this);
        session.open();
    }

    @Override public void connected(String name) {
        camera = name;
        browse();
    }

    @Override public void failed(String message) {
        if (session != null) session.close();
        session = null;
        if (dialog != null) dialog.dismiss();
        welcome(message);
        if (folder) {
            folder = false;
            connector.pause(paused);
        }
    }

    private void unplug() {
        disconnected = true;
        if (busy) {
            connector.pause(true);
            stop(false);
        } else if (!reviewing) {
            failed("相机已断开，请重新连接");
        } else {
            status.setText("相机已断开，已收照片仍可编辑");
            toggle.setText("重新连接");
        }
    }

    private void deviceRow(String action, Runnable run) {
        LinearLayout row = row();
        row.setPadding(dp(6), 0, dp(6), 0);
        LinearLayout info = column();
        TextView model = text(camera, 18, colors.ink);
        model.setGravity(Gravity.START);
        model.setSingleLine();
        model.setEllipsize(TextUtils.TruncateAt.END);
        model.setTypeface(Typeface.DEFAULT_BOLD);
        info.addView(model);
        TextView connection = text(folder ? "已授权文件夹  ·  仅选片"
                : disconnected ? "USB 已断开" : "已连接  ·  USB", 12, colors.muted);
        connection.setGravity(Gravity.START);
        info.addView(connection);
        row.addView(info, flex());
        toggle = button(action, busy, run);
        row.addView(toggle, dp(112), dp(44));
        body.addView(row, 0, new LayoutParams(-1, dp(62)));
    }

    private void browse() {
        if (disconnected) {
            failed("相机已断开，请重新连接");
            connector.pause(paused);
            return;
        }
        reviewing = false;
        body.removeAllViews();
        refresh.setVisibility(VISIBLE);
        refresh.setText("刷新");
        refresh.setEnabled(true);
        if (folder) deviceRow("换文件夹", pickFolder);
        else deviceRow("边拍边收", this::chooseMode);
        LinearLayout choices = row();
        for (Filter type : Filter.values()) {
            Button item = button(type.label, false, () -> {
                filter = type;
                updateGallery();
                grid.setSelection(0);
            });
            filters.put(type, item);
            LayoutParams params = new LayoutParams(0, dp(38), 1);
            params.rightMargin = dp(5);
            choices.addView(item, params);
        }
        latest = button("选最新 10 张", false, this::selectRecent);
        choices.addView(latest, dp(110), dp(38));
        body.addView(choices, -1, dp(50));
        status = text("正在读取存储卡…", 12, colors.muted);
        status.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        status.setPadding(dp(6), 0, 0, 0);
        status.setMinHeight(dp(36));
        LinearLayout summary = row();
        summary.addView(status, flex());
        newOnly = button("只看新拍", false, () -> {
            onlyNew = !onlyNew;
            updateGallery();
            grid.setSelection(0);
        });
        summary.addView(newOnly, dp(110), dp(38));
        summary.setMinimumHeight(dp(50));
        body.addView(summary);
        catalog.clear();
        added.clear();
        hasPrevious = onlyNew = saveFailed = false;
        visible = List.of();
        grid = new GridView(getContext());
        grid.setNumColumns(FolderPhotos.columns(getResources().getConfiguration().screenWidthDp));
        grid.setVerticalSpacing(dp(6));
        grid.setHorizontalSpacing(dp(6));
        grid.setAdapter(new Tiles());
        grid.setOnItemClickListener((parent, view, position, id) -> pick(((Tile) view).bound));
        grid.setOnItemLongClickListener((parent, view, position, id) -> {
            inspect(((Tile) view).bound);
            return true;
        });
        body.addView(grid, fill());
        empty = column();
        empty.setGravity(Gravity.CENTER);
        emptyHint = text("", 15, colors.muted);
        empty.addView(emptyHint);
        showAll = button("查看全部", false, () -> {
            filter = Filter.ALL;
            onlyNew = false;
            updateGallery();
            grid.setSelection(0);
        });
        empty.addView(showAll, space(dp(165), dp(44), 14));
        body.addView(empty, fill());
        footer("导入并编辑", this::copySelection);
        remaining = -1;
        skipped = 0;
        updateGallery();
        session.scan();
        connector.pause(paused || folder);
    }

    @Override public void listed(CameraSession.Page page) {
        if (remaining == -1) {
            hasPrevious = page.hasPrevious();
            onlyNew = hasPrevious && selected.isEmpty();
        }
        catalog.addAll(page.photos());
        added.addAll(page.added());
        remaining = page.remaining();
        skipped = page.skipped();
        saveFailed = page.saveFailed();
        if (remaining == 0) selected.retainAll(new LinkedHashSet<>(catalog));
        updateGallery();
    }

    private void updateGallery() {
        visible = CameraCatalog.visible(onlyNew ? added : catalog, filter);
        filters.get(Filter.ALL).setText(onlyNew ? "全部格式" : Filter.ALL.label);
        filters.forEach((type, button) -> paint(button, type == filter));
        newOnly.setVisibility(hasPrevious ? VISIBLE : GONE);
        newOnly.setText(onlyNew ? "✓ 只看新拍" : "只看新拍");
        paint(newOnly, onlyNew);
        boolean noMatch = remaining == 0 && visible.isEmpty();
        grid.setVisibility(noMatch ? GONE : VISIBLE);
        empty.setVisibility(noMatch ? VISIBLE : GONE);
        if (noMatch) {
            emptyHint.setText(skipped != 0 ? "部分文件未读到，请刷新重试"
                    : onlyNew && added.isEmpty() ? "上次读卡后没有新照片"
                    : filter != Filter.ALL ? "没有符合条件的 " + filter.label + " 照片" : "没有找到可读的照片");
            showAll.setText("查看全部 " + catalog.size() + " 张");
            showAll.setVisibility(catalog.isEmpty() ? GONE : VISIBLE);
        }
        if (remaining != 0) {
            status.setText("已找到 " + visible.size() + " 张  ·  正在读卡…");
        } else {
            String info = (onlyNew ? "新拍 " : "") + visible.size() + " 张";
            if (skipped != 0) info += " · " + skipped + " 项未读，刷新重试";
            else if (saveFailed) info += " · 未能保存读卡记录";
            else if (!hasPrevious) info += " · 已记录，下次只看新拍";
            else info += onlyNew ? " · 共 " + catalog.size() + " 张" : " · 新拍 " + added.size() + " 张";
            status.setText(info);
        }
        updateSelection();
    }

    private void pick(Photo photo) {
        if (!selected.remove(photo)) {
            if (selected.size() >= limit) {
                Toast.makeText(getContext(), "本次最多选择 " + limit + " 张", Toast.LENGTH_SHORT).show();
                return;
            }
            selected.add(photo);
        }
        updateSelection();
    }

    private void selectRecent() {
        if (!selected.isEmpty()) selected.clear();
        else selected.addAll(visible.subList(0, Math.min(visible.size(), Math.min(10, limit))));
        updateSelection();
    }

    private void updateSelection() {
        ((Tiles) grid.getAdapter()).notifyDataSetChanged();
        int n = Math.min(10, limit);
        if (remaining == 0 && !visible.isEmpty()) n = Math.min(n, visible.size());
        latest.setText(!selected.isEmpty() ? "清空选择" : remaining == 0 && visible.isEmpty()
                ? "选最新照片" : "选最新 " + n + " 张");
        latest.setEnabled(!selected.isEmpty() || (remaining == 0 && !visible.isEmpty()));
        latest.setAlpha(latest.isEnabled() ? 1f : .5f);
        long size = 0;
        boolean images = false;
        boolean files = false;
        for (Photo photo : selected) {
            size += photo.size();
            if (CameraStore.FILE_DIRECTORY.equals(CameraStore.directory(photo))) files = true;
            else images = true;
        }
        savePath.setText(!files ? CameraStore.DIRECTORY : images
                ? "Pictures 和 Download 下的相机原片" : CameraStore.FILE_DIRECTORY);
        count.setText(selected.isEmpty() ? "已选 0 / " + limit + " 张" :
                "已选 " + selected.size() + " 张 · " + Formatter.formatShortFileSize(getContext(), size));
        enablePrimary(!selected.isEmpty());
    }

    private void inspect(Photo photo) {
        ImageView image = new ImageView(getContext());
        image.setMinimumHeight(dp(180));
        image.setAdjustViewBounds(true);
        String date = photo.time() > 0 ? android.text.format.DateFormat.format("yyyy-MM-dd HH:mm:ss", photo.time()) + "  ·  " : "";
        dialog = new AlertDialog.Builder(getContext()).setTitle(photo.name()).setMessage(date + photo.sizeText())
                .setView(image).setPositiveButton(selected.contains(photo) ? "取消选择" : "选中", (d, i) -> pick(photo))
                .setNegativeButton("返回", null).show();
        session.thumbnail(photo, bitmap -> {
            if (bitmap != null) image.setImageBitmap(bitmap);
            else image.setImageResource(R.drawable.ic_camera);
        });
    }

    private void chooseMode() {
        Filter[] types = {Filter.JPEG, Filter.RAW, Filter.ALL};
        dialog = new AlertDialog.Builder(getContext()).setTitle("只接收开启后新拍的原片")
                .setItems(new String[]{"仅 JPEG · 快速看图", "仅 RAW · 保留原片", "全部 · 包括 RAW + JPEG"},
                        (d, index) -> {
                            if (session == null || disconnected) return;
                            transfer(true, "正接收新拍的" + (types[index] == Filter.ALL ? "照片" : " " + types[index].label));
                            session.watch(types[index]);
                        }).setNegativeButton("取消", null).show();
    }

    private void copySelection() {
        if (selected.isEmpty() || busy) return;
        transfer(false, "正在导入原片");
        session.importSelected(List.copyOf(selected));
    }

    private void transfer(boolean auto, String title) {
        busy = true;
        live = auto;
        stopping = editAfterStop = false;
        single = null;
        originals.clear();
        savedToDownloads = false;
        setKeepScreenOn(true);
        grid = null;
        body.removeAllViews();
        refresh.setVisibility(INVISIBLE);
        deviceRow(auto ? "停止接收" : "取消导入", () -> stop(false));
        transferTitle = text(title, 16, colors.accent);
        body.addView(transferTitle, -1, dp(36));
        status = text(auto ? "正在核对已有照片，请稍候再拍" : "正在准备…", 13, colors.muted);
        status.setMinHeight(dp(38));
        body.addView(status);
        hero = large.new Preview(getContext());
        hero.setImageResource(R.drawable.ic_camera);
        body.addView(hero, fill());
        filename = text(auto ? "保持本页打开，用相机快门拍摄" : "请保持连接", 14, colors.ink);
        body.addView(filename, -1, dp(42));
        strip = row();
        body.addView(strip, -1, dp(68));
        footer("去编辑", () -> {
            if (busy) stop(true);
            else edit();
        });
        enablePrimary(false);
        count.setText("已收 0 张");
    }

    @Override public void progress(String message) {
        if (!stopping) status.setText(message);
    }

    @Override public void saved(Photo photo, Uri uri) {
        originals.add(uri);
        if (CameraStore.FILE_DIRECTORY.equals(CameraStore.directory(photo))) savedToDownloads = true;
        boolean raw = photo.kind() == FolderPhotos.Kind.RAW;
        Runnable view = () -> {
            hero.show(uri, raw);
            savePath.setText(CameraStore.directory(photo));
            filename.setText(photo.name() + "  ·  " + photo.sizeText() + (live ? "  ·  编辑此张" : ""));
            if (live) {
                hero.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
                hero.setContentDescription("单独编辑 " + photo.name());
                hero.setOnClickListener(v -> editOne(uri, photo));
                filename.setOnClickListener(v -> editOne(uri, photo));
            }
        };
        view.run();
        FolderPreviewLoader.Preview thumb = small.new Preview(getContext());
        thumb.setPadding(dp(2), dp(2), dp(2), dp(2));
        thumb.setContentDescription("查看 " + photo.name());
        thumb.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
        thumb.setScaleType(ImageView.ScaleType.CENTER_CROP);
        thumb.setOnClickListener(v -> view.run());
        strip.addView(thumb, 0, new LayoutParams(dp(60), dp(56)));
        if (strip.getChildCount() > 5) strip.removeViewAt(5);
        thumb.show(uri, raw);
        int total = originals.size();
        count.setText("已收 " + total + " 张" + (total > limit ? " · 编辑最近 " + limit + " 张" : ""));
        if (live && !stopping) enablePrimary(true);
    }

    private void editOne(Uri uri, Photo photo) {
        if (!busy) {
            exit.accept(List.of(uri));
            return;
        }
        if (stopping) return;
        dialog = new AlertDialog.Builder(getContext()).setTitle("停止接收并编辑这张？")
                .setMessage(photo.name() + "\n其他已收原片会保留在手机中。")
                .setPositiveButton("编辑此张", (d, i) -> {
                    single = uri;
                    if (busy) stop(true);
                    else edit();
                }).setNegativeButton("继续接收", null).show();
    }

    private void stop(boolean edit) {
        if (stopping) return;
        stopping = true;
        editAfterStop = edit;
        toggle.setEnabled(false);
        enablePrimary(false);
        status.setText("正在停止，等待当前文件传输结束…");
        session.stop();
    }

    @Override public void stopped(String error) {
        busy = false;
        reviewing = true;
        setKeepScreenOn(false);
        if (!originals.isEmpty() && (editAfterStop || (!live && !stopping && error.isEmpty()))) {
            edit();
            return;
        }
        if (disconnected) error = "相机已断开，手机中已保存的原片不受影响";
        if (originals.isEmpty() && error.isEmpty()) {
            browse();
            return;
        }
        connector.pause(true);
        body.removeViewAt(0);
        deviceRow(disconnected ? "重新连接" : "返回选片", this::browse);
        transferTitle.setText(live ? "已停止接收" : "导入已停止");
        status.setText(error.isEmpty() ? "原片已保存在手机" : error);
        if (originals.isEmpty()) filename.setText("尚未保存照片");
        enablePrimary(!originals.isEmpty());
    }

    private void edit() {
        if (savedToDownloads) {
            Toast.makeText(getContext(), "系统相册未识别的原片已存入 " + CameraStore.FILE_DIRECTORY,
                    Toast.LENGTH_LONG).show();
        }
        if (single != null) {
            exit.accept(List.of(single));
            return;
        }
        List<Uri> result = new ArrayList<>(originals.subList(Math.max(0, originals.size() - limit), originals.size()));
        if (live) java.util.Collections.reverse(result);
        exit.accept(result);
    }

    void back() {
        if (busy) stop(false);
        else if (reviewing) browse();
        else exit.accept(List.of());
    }

    void pause(boolean pause) {
        paused = pause;
        if (pause && busy) stop(false);
        connector.pause(paused || reviewing || folder || (busy && disconnected));
    }

    void close() {
        if (dialog != null) dialog.dismiss();
        connector.close();
        if (session != null) session.close();
        small.close();
        large.close();
    }

    private void footer(String action, Runnable run) {
        LinearLayout bottom = row();
        bottom.setPadding(dp(6), 0, dp(4), 0);
        LinearLayout summary = column();
        count = text("", 13, colors.ink);
        count.setGravity(Gravity.START);
        summary.addView(count);
        savePath = text(CameraStore.DIRECTORY, 12, colors.muted);
        savePath.setGravity(Gravity.START);
        summary.addView(savePath);
        bottom.addView(summary, flex());
        primary = button(action, true, run);
        bottom.addView(primary, dp(128), dp(46));
        body.addView(bottom, -1, dp(70));
    }

    private void enablePrimary(boolean enabled) {
        primary.setEnabled(enabled);
        primary.setAlpha(enabled ? 1f : .45f);
    }

    private final class Tiles extends BaseAdapter {
        @Override public int getCount() { return visible.size(); }
        @Override public Photo getItem(int position) { return visible.get(position); }
        @Override public long getItemId(int position) { return getItem(position).handle(); }

        @Override public View getView(int position, View recycled, ViewGroup parent) {
            Tile tile = recycled instanceof Tile old ? old : new Tile();
            tile.bind(getItem(position));
            return tile;
        }
    }

    private final class Tile extends LinearLayout {
        final ImageView cover = new ImageView(getContext());
        final TextView check = text("✓", 13, colors.onAccent);
        final TextView name = text("", 11, colors.ink);
        final TextView size = text("", 11, colors.muted);
        Photo bound;
        Future<?> request;

        Tile() {
            super(CameraPage.this.getContext());
            setLayoutParams(new AbsListView.LayoutParams(-1, dp(126)));
            setOrientation(VERTICAL);
            setPadding(dp(4), dp(4), dp(4), dp(4));
            FrameLayout image = new FrameLayout(getContext());
            image.addView(cover, -1, -1);
            check.setBackground(shape(colors.accent, 0, 12));
            image.addView(check, new FrameLayout.LayoutParams(dp(22), dp(22), Gravity.END | Gravity.TOP));
            addView(image, fill());
            name.setSingleLine();
            name.setEllipsize(TextUtils.TruncateAt.MIDDLE);
            addView(name, -1, dp(20));
            addView(size, -1, dp(18));
        }

        void bind(Photo photo) {
            boolean picked = selected.contains(photo);
            setBackground(shape(picked ? colors.selected : colors.surface, picked ? colors.accent : 0, 9));
            check.setVisibility(picked ? VISIBLE : GONE);
            setContentDescription(photo.name() + (picked ? "，已选" : "，未选"));
            if (photo.equals(bound)) return;
            if (request != null) request.cancel(false);
            bound = photo;
            name.setText(photo.name());
            size.setText(photo.sizeText());
            cover.setScaleType(ImageView.ScaleType.CENTER);
            cover.setImageResource(R.drawable.ic_camera);
            cover.setColorFilter(colors.muted);
            request = session.thumbnail(photo, bitmap -> {
                if (bitmap != null && photo.equals(bound)) {
                    cover.clearColorFilter();
                    cover.setScaleType(ImageView.ScaleType.CENTER_CROP);
                    cover.setImageBitmap(bitmap);
                }
            });
        }
    }

    private LinearLayout column() {
        LinearLayout view = new LinearLayout(getContext());
        view.setOrientation(VERTICAL);
        view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(getContext());
        row.setGravity(Gravity.CENTER_VERTICAL);
        return row;
    }

    private TextView text(String label, int sp, int color) {
        TextView view = new TextView(getContext());
        view.setText(label);
        view.setTextSize(sp);
        view.setGravity(Gravity.CENTER);
        view.setTextColor(color);
        return view;
    }

    private Button button(String label, boolean active, Runnable run) {
        Button button = new Button(getContext());
        button.setText(label);
        button.setAllCaps(false);
        button.setSingleLine();
        button.setTextSize(13);
        button.setPadding(0, 0, 0, 0);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setStateListAnimator(null);
        button.setOnClickListener(v -> run.run());
        paint(button, active);
        return button;
    }

    private void paint(Button button, boolean active) {
        button.setTextColor(active ? colors.onAccent : colors.ink);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple),
                shape(active ? colors.accent : colors.surface, 0, 23), null));
        button.setSelected(active);
    }

    private GradientDrawable shape(int color, int border, int radius) {
        GradientDrawable result = new GradientDrawable();
        result.setColor(color);
        result.setCornerRadius(dp(radius));
        if (border != 0) result.setStroke(dp(2), border);
        return result;
    }

    private LayoutParams flex() { return new LayoutParams(0, -2, 1); }
    private LayoutParams fill() { return new LayoutParams(-1, 0, 1); }
    private LayoutParams space(int width, int height, int top) {
        LayoutParams params = new LayoutParams(width, height);
        params.topMargin = dp(top);
        return params;
    }

    private int dp(int value) { return Math.round(getResources().getDisplayMetrics().density * value); }
}
