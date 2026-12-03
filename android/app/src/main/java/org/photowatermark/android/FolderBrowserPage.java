package org.photowatermark.android;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.ContentResolver;
import android.content.Context;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.text.TextUtils;
import android.text.format.Formatter;
import android.util.Log;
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
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;


// 照片浏览页：相册（系统媒体库）与文件夹（授权目录）两个标签页。
// 相册 tab 两级：先列相册，点进平铺；文件夹 tab 沿用授权目录逐层浏览。
// 导入时把 URI 交回编辑器，media URI 与 SAF URI 走同一条解码管线。
@SuppressLint("ViewConstructor")
final class FolderBrowserPage extends LinearLayout {
    private final EditorAppearance.Palette colors;

    // 与 Activity.getPreferences 同一个文件，记住上次停留的标签页。
    private static final String PREFS = "MainActivity";
    static final String MEDIA_PERMISSION_REQUESTED = "album_permission_requested";
    private record Folder(String id, String label) {}
    private enum Mode { ALBUM, FOLDER }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final FolderPreviewLoader previews = new FolderPreviewLoader();
    private final ArrayList<Folder> trail = new ArrayList<>();
    private final EnumMap<FolderPhotos.Filter, Button> filters = new EnumMap<>(FolderPhotos.Filter.class);
    private final Runnable requestMediaPermission;
    private final LinearLayout welcome;
    private final ScrollView permissionCard;
    private final FrameLayout albumWrap;
    private final GridView albumGrid;
    private final AlbumAdapter albumAdapter = new AlbumAdapter();
    private final TextView albumMessage;
    private final ProgressBar albumLoading;
    private final LinearLayout contents;
    private final TextView path;
    private final Button change;
    private final Button sort;
    private final GridView grid;
    private final GridAdapter adapter = new GridAdapter();
    private final TextView message;
    private final ProgressBar loading;
    private final TextView count;
    private final Button importButton;
    private final Button albumTab;
    private final Button folderTab;
    private List<FolderPhotos.Entry> entries = List.of();
    private List<FolderPhotos.Entry> displayed = List.of();
    private List<AlbumPhotos.Album> albums = List.of();
    private FolderPhotos.Selection<Uri> selection;
    private FolderPhotos.Filter filter = FolderPhotos.Filter.ALL;
    private FolderPhotos.Order order = FolderPhotos.Order.NEWEST;
    private Mode mode = Mode.ALBUM;
    private boolean inAlbum;
    private String albumId;
    private String albumName = "";
    private Uri tree;
    private CancellationSignal listing;
    private int tileHeightDp = 132;
    private int selectionLimit;

    FolderBrowserPage(Context context, EditorAppearance.Palette colors, Runnable back, Runnable chooseFolder,
                      Runnable requestMediaPermission, Consumer<List<Uri>> imported) {
        super(context);
        this.colors = colors;
        this.requestMediaPermission = requestMediaPermission;
        setOrientation(VERTICAL);
        setBackgroundColor(colors.canvas);
        setAccessibilityPaneTitle("照片浏览");
        LinearLayout header = row();
        header.setBackgroundColor(colors.surface);
        Button backButton = button("‹", 26, colors.ink, back);
        backButton.setContentDescription("返回上一级");
        header.addView(backButton, new LayoutParams(dp(52), -1));
        TextView title = text("照片浏览", 18, colors.ink);
        title.setGravity(Gravity.CENTER);
        title.setTypeface(null, Typeface.BOLD);
        header.addView(title, new LayoutParams(0, -1, 1));
        header.addView(new View(context), new LayoutParams(dp(52), 1));
        addView(header, new LayoutParams(-1, dp(52)));
        addRule(this);

        // 相册/文件夹 切换胶囊，样式沿用筛选 chip。
        LinearLayout tabs = row();
        tabs.setPadding(dp(16), 0, dp(16), 0);
        albumTab = pill("相册", () -> switchTab(Mode.ALBUM));
        folderTab = pill("文件夹", () -> switchTab(Mode.FOLDER));
        tabs.addView(albumTab, new LayoutParams(dp(84), dp(36)));
        LayoutParams folderTabParams = new LayoutParams(dp(84), dp(36));
        folderTabParams.leftMargin = dp(8);
        tabs.addView(folderTab, folderTabParams);
        addView(tabs, new LayoutParams(-1, -2));

        FrameLayout body = new FrameLayout(context);

        welcome = column();
        welcome.setGravity(Gravity.CENTER);
        welcome.setPadding(dp(16), 0, dp(16), 0);
        FolderIcon icon = new FolderIcon(context, colors.accent);
        icon.setBackground(shape(colors.surface, colors.border, 16));
        welcome.addView(icon, new LayoutParams(dp(70), dp(70)));
        TextView prompt = text("选择照片文件夹", 19, colors.ink);
        prompt.setGravity(Gravity.CENTER);
        prompt.setTypeface(null, Typeface.BOLD);
        welcome.addView(prompt, spaced(dp(40), 10));
        TextView hint = text("授权后可以浏览这个目录及其子目录", 13, colors.muted);
        hint.setGravity(Gravity.CENTER);
        welcome.addView(hint, new LayoutParams(-1, -2));
        Button choose = button("选择文件夹", 14, colors.onAccent, chooseFolder);
        choose.setContentDescription("选择文件夹");
        choose.setBackground(shape(colors.accent, colors.accent, 22));
        LayoutParams chooseParams = new LayoutParams(dp(144), dp(48));
        chooseParams.topMargin = dp(16);
        welcome.addView(choose, chooseParams);
        body.addView(welcome, matchParent());

        // 相册页无权限时的引导卡片，文件夹页不受影响。
        permissionCard = new ScrollView(context);
        permissionCard.setFillViewport(true);
        LinearLayout permissionContent = column();
        permissionContent.setGravity(Gravity.CENTER);
        permissionContent.setPadding(dp(24), dp(12), dp(24), dp(12));
        PhotoIcon photoIcon = new PhotoIcon(context, colors.accent);
        permissionContent.addView(photoIcon, new LayoutParams(dp(88), dp(88)));
        TextView deniedTitle = text("无法读取系统相册", 19, colors.ink);
        deniedTitle.setGravity(Gravity.CENTER);
        deniedTitle.setTypeface(null, Typeface.BOLD);
        permissionContent.addView(deniedTitle, spaced(-2, 24));
        TextView deniedHint = text("需要「照片和视频」权限，才能在这里看到手机里的全部照片。\n也可以切到「文件夹」页浏览已授权目录。", 13, colors.muted);
        deniedHint.setGravity(Gravity.CENTER);
        permissionContent.addView(deniedHint, spaced(-2, 12));
        Button grant = button("去授权", 14, colors.onAccent, requestMediaPermission);
        grant.setContentDescription("去授权");
        grant.setBackground(shape(colors.accent, colors.accent, 22));
        LayoutParams grantParams = new LayoutParams(dp(144), dp(48));
        grantParams.topMargin = dp(20);
        permissionContent.addView(grant, grantParams);
        permissionCard.addView(permissionContent, new ScrollView.LayoutParams(-1, -2));
        body.addView(permissionCard, matchParent());

        // 相册一级：相册卡片列表（封面 + 名称 + 张数）。
        albumWrap = new FrameLayout(context);
        albumGrid = new GridView(context);
        albumGrid.setNumColumns(2);
        albumGrid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        albumGrid.setHorizontalSpacing(dp(8));
        albumGrid.setVerticalSpacing(dp(8));
        albumGrid.setPadding(dp(16), dp(10), dp(16), dp(8));
        albumGrid.setClipToPadding(false);
        albumGrid.setContentDescription("相册列表");
        albumGrid.setAdapter(albumAdapter);
        albumGrid.setOnItemClickListener((parent, view, position, id) ->
                openAlbum(albumAdapter.getItem(position)));
        albumWrap.addView(albumGrid, new FrameLayout.LayoutParams(-1, -1));
        albumMessage = text("", 14, colors.muted);
        albumMessage.setGravity(Gravity.CENTER);
        albumMessage.setPadding(dp(16), dp(12), dp(16), dp(12));
        albumWrap.addView(albumMessage, new FrameLayout.LayoutParams(-1, -1));
        albumLoading = new ProgressBar(context);
        albumLoading.setContentDescription("正在读取相册");
        albumWrap.addView(albumLoading, new FrameLayout.LayoutParams(dp(32), dp(32), Gravity.CENTER));
        body.addView(albumWrap, matchParent());

        // 共用列表区：文件夹逐层浏览和相册二级平铺都用这一套网格与筛选行。
        contents = column();
        LinearLayout location = row();
        location.setBackground(shape(colors.surface, colors.border, 13));
        location.setPadding(dp(12), 0, dp(4), 0);
        path = text("", 15, colors.ink);
        path.setTypeface(null, Typeface.BOLD);
        path.setSingleLine();
        path.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        location.addView(path, new LayoutParams(0, -1, 1));
        change = button("换文件夹", 13, colors.accent, () -> {
            if (mode == Mode.ALBUM) showAlbumList();
            else chooseFolder.run();
        });
        location.addView(change, new LayoutParams(dp(88), dp(48)));
        contents.addView(location, inset(dp(52), 10));

        // 筛选 chip 的回调会用到 grid，先于工具行创建。
        grid = new GridView(context);
        grid.setNumColumns(3);
        grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        grid.setHorizontalSpacing(dp(8));
        grid.setVerticalSpacing(dp(8));
        grid.setPadding(dp(16), dp(4), dp(16), dp(8));
        grid.setClipToPadding(false);
        grid.setContentDescription("照片和文件夹");
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((parent, view, position, id) -> select(adapter.getItem(position)));

        LinearLayout tools = row();
        for (FolderPhotos.Filter value : FolderPhotos.Filter.values()) {
            Button chip = button(value.label, 12, colors.ink, () -> {
                filter = value;
                refresh();
                grid.setSelection(0);
            });
            filters.put(value, chip);
            LayoutParams params = new LayoutParams(0, dp(36), value == FolderPhotos.Filter.IMAGES ? 1.6f : 1f);
            params.rightMargin = dp(5);
            tools.addView(chip, params);
        }
        sort = button(order.label, 13, colors.muted, this::pickOrder);
        sort.setContentDescription("照片排序");
        tools.addView(sort, new LayoutParams(dp(68), dp(44)));
        contents.addView(tools, inset(dp(44), 8));

        FrameLayout listingFrame = new FrameLayout(context);
        listingFrame.addView(grid, new FrameLayout.LayoutParams(-1, -1));
        message = text("", 14, colors.muted);
        message.setGravity(Gravity.CENTER);
        message.setPadding(dp(16), dp(12), dp(16), dp(12));
        listingFrame.addView(message, new FrameLayout.LayoutParams(-1, -1));
        loading = new ProgressBar(context);
        loading.setContentDescription("正在读取文件夹");
        listingFrame.addView(loading, new FrameLayout.LayoutParams(dp(32), dp(32), Gravity.CENTER));
        contents.addView(listingFrame, new LayoutParams(-1, 0, 1));
        body.addView(contents, matchParent());

        addView(body, new LayoutParams(-1, 0, 1));
        addRule(this);

        // 底部已选/导入栏提到页面级，两个标签页共用一套已选照片。
        LinearLayout footer = row();
        footer.setBackgroundColor(colors.surface);
        footer.setPadding(dp(16), 0, dp(16), 0);
        count = text("", 14, colors.ink);
        count.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        footer.addView(count, new LayoutParams(0, -1, 1));
        importButton = button("导入", 14, colors.onAccent, () -> {
            if (selection.size() > 0) imported.accept(selection.picked());
        });
        footer.addView(importButton, new LayoutParams(dp(112), dp(44)));
        addView(footer, new LayoutParams(-1, dp(60)));
    }

    void open(Uri defaultTree, int limit, List<Uri> exclude, Bundle saved) {
        selectionLimit = limit;
        selection = new FolderPhotos.Selection<>(limit, exclude);
        filter = FolderPhotos.Filter.ALL;
        order = FolderPhotos.Order.NEWEST;
        tree = defaultTree;
        trail.clear();
        albums = List.of();
        if (saved != null) restore(saved);
        else {
            String last = getContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("browser_tab", "album");
            mode = "folder".equals(last) ? Mode.FOLDER : Mode.ALBUM;
            inAlbum = false;
            albumId = null;
            albumName = "";
        }
        setVisibility(VISIBLE);
        updateFooter();
        showCurrent();
        requestFirstAlbumAccess();
    }

    void choose(Uri uri) {
        mode = Mode.FOLDER;
        inAlbum = false;
        tree = uri;
        trail.clear();
        filter = FolderPhotos.Filter.ALL;
        saveLastTab();
        showCurrent();
    }

    void hide() {
        cancelListing();
        displayed = List.of();
        entries = List.of();
        albums = List.of();
        adapter.notifyDataSetChanged();
        albumAdapter.notifyDataSetChanged();
        setVisibility(GONE);
    }

    /** 逐级回退：相册二级→列表；文件夹子目录→上级；已到顶层返回 false 由页面退出。 */
    boolean handleBack() {
        if (mode == Mode.ALBUM) {
            if (!inAlbum) return false;
            showAlbumList();
            return true;
        }
        if (trail.size() <= 1) return false;
        trail.remove(trail.size() - 1);
        showFolder();
        return true;
    }

    Bundle save() {
        Bundle state = new Bundle();
        if (tree != null) state.putString("tree", tree.toString());
        state.putInt("filter", filter.ordinal());
        state.putInt("order", order.ordinal());
        state.putString("mode", mode == Mode.FOLDER ? "folder" : "album");
        state.putBoolean("in_album", inAlbum);
        state.putString("album_id", albumId);
        state.putString("album_name", albumName);
        ArrayList<String> ids = new ArrayList<>();
        ArrayList<String> labels = new ArrayList<>();
        for (Folder folder : trail) {
            ids.add(folder.id());
            labels.add(folder.label());
        }
        state.putStringArrayList("ids", ids);
        state.putStringArrayList("labels", labels);
        state.putParcelableArrayList("picked", new ArrayList<>(selection.picked()));
        return state;
    }

    @SuppressWarnings("deprecation")
    private void restore(Bundle saved) {
        String savedTree = saved.getString("tree");
        if (savedTree != null) {
            tree = Uri.parse(savedTree);
            ArrayList<String> ids = saved.getStringArrayList("ids");
            ArrayList<String> labels = saved.getStringArrayList("labels");
            if (ids != null && labels != null && ids.size() == labels.size()) {
                for (int i = 0; i < ids.size(); i++) trail.add(new Folder(ids.get(i), labels.get(i)));
            }
        }
        filter = FolderPhotos.Filter.values()[saved.getInt("filter")];
        order = FolderPhotos.Order.values()[saved.getInt("order")];
        mode = "folder".equals(saved.getString("mode")) ? Mode.FOLDER : Mode.ALBUM;
        albumId = saved.getString("album_id");
        albumName = saved.getString("album_name") == null ? "" : saved.getString("album_name");
        inAlbum = saved.getBoolean("in_album") && albumId != null;
        ArrayList<Uri> picked = saved.getParcelableArrayList("picked");
        if (picked != null) for (Uri item : picked) selection.toggle(item);
    }

    /** 权限申请或从系统设置回来后重新评估相册页。 */
    void onMediaPermissionResult() {
        if (getVisibility() == VISIBLE && mode == Mode.ALBUM) showCurrent();
    }

    private void requestFirstAlbumAccess() {
        if (mode == Mode.ALBUM && !mediaGranted() && !getContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(MEDIA_PERMISSION_REQUESTED, false)) {
            requestMediaPermission.run();
        }
    }

    /** 按系统版本给出要申请的权限；34+ 带上部分授权（用户只选部分照片）。 */
    static String[] mediaPermissions() {
        if (Build.VERSION.SDK_INT >= 34) {
            return new String[]{Manifest.permission.READ_MEDIA_IMAGES,
                    Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED};
        }
        if (Build.VERSION.SDK_INT >= 33) return new String[]{Manifest.permission.READ_MEDIA_IMAGES};
        return new String[]{Manifest.permission.READ_EXTERNAL_STORAGE};
    }

    /** 完整或部分授权都算可读；部分授权时查询只返回被选中的照片。 */
    private boolean mediaGranted() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (granted(Manifest.permission.READ_MEDIA_IMAGES)) return true;
            return Build.VERSION.SDK_INT >= 34
                    && granted(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED);
        }
        return granted(Manifest.permission.READ_EXTERNAL_STORAGE);
    }

    private boolean granted(String permission) {
        return getContext().checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private void showCurrent() {
        cancelListing();
        updateTabs();
        if (mode == Mode.ALBUM) {
            if (!mediaGranted()) {
                showPermissionCard();
                return;
            }
            if (inAlbum) listAlbumPhotos();
            else showAlbumList();
        } else {
            showFolder();
        }
    }

    private void showPermissionCard() {
        welcome.setVisibility(GONE);
        albumWrap.setVisibility(GONE);
        contents.setVisibility(GONE);
        permissionCard.setVisibility(VISIBLE);
        albumLoading.setVisibility(GONE);
        loading.setVisibility(GONE);
    }

    private void showAlbumList() {
        inAlbum = false;
        welcome.setVisibility(GONE);
        permissionCard.setVisibility(GONE);
        contents.setVisibility(GONE);
        albumWrap.setVisibility(VISIBLE);
        albumLoading.setVisibility(VISIBLE);
        albumMessage.setVisibility(GONE);
        albumGrid.setSelection(0);
        updateLocationBar();
        ContentResolver resolver = getContext().getContentResolver();
        CancellationSignal pending = new CancellationSignal();
        listing = pending;
        worker.execute(() -> {
            try {
                List<AlbumPhotos.Album> found = AlbumPhotos.albums(
                        AlbumMediaSource.photos(resolver, null, pending));
                main.post(() -> {
                    if (listing != pending) return;
                    albums = found;
                    albumLoading.setVisibility(GONE);
                    albumMessage.setText(found.isEmpty() ? "系统相册还没有照片" : "");
                    albumMessage.setVisibility(found.isEmpty() ? VISIBLE : GONE);
                    albumAdapter.notifyDataSetChanged();
                });
            } catch (IOException | RuntimeException error) {
                if (pending.isCanceled()) return;
                Log.w("FolderBrowserPage", "无法查询相册列表", error);
                main.post(() -> {
                    if (listing != pending) return;
                    albumLoading.setVisibility(GONE);
                    if (error instanceof SecurityException && !mediaGranted()) {
                        showPermissionCard();
                    } else {
                        albumMessage.setText("无法读取系统相册，可稍后重试");
                        albumMessage.setVisibility(VISIBLE);
                    }
                });
            }
        });
    }

    private void openAlbum(AlbumPhotos.Album album) {
        inAlbum = true;
        albumId = album.bucketId();
        albumName = album.name();
        listAlbumPhotos();
    }

    private void listAlbumPhotos() {
        welcome.setVisibility(GONE);
        permissionCard.setVisibility(GONE);
        albumWrap.setVisibility(GONE);
        contents.setVisibility(VISIBLE);
        updateLocationBar();
        entries = List.of();
        displayed = List.of();
        adapter.notifyDataSetChanged();
        message.setText("");
        loading.setVisibility(VISIBLE);
        refresh();
        String bucket = albumId == null || albumId.isEmpty() ? null : albumId;
        ContentResolver resolver = getContext().getContentResolver();
        CancellationSignal pending = new CancellationSignal();
        listing = pending;
        worker.execute(() -> {
            try {
                List<AlbumPhotos.Row> rows = AlbumMediaSource.photos(resolver, bucket, pending);
                ArrayList<FolderPhotos.Entry> found = new ArrayList<>();
                for (AlbumPhotos.Row item : rows) found.add(AlbumPhotos.entry(item));
                main.post(() -> {
                    if (listing != pending) return;
                    entries = found;
                    loading.setVisibility(GONE);
                    message.setText(found.isEmpty() ? "这个相册没有照片" : "");
                    refresh();
                });
            } catch (IOException | RuntimeException error) {
                if (pending.isCanceled()) return;
                Log.w("FolderBrowserPage", "无法查询相册内的照片", error);
                main.post(() -> {
                    if (listing != pending) return;
                    loading.setVisibility(GONE);
                    if (error instanceof SecurityException && !mediaGranted()) {
                        showPermissionCard();
                    } else {
                        message.setText("无法读取这个相册");
                        refresh();
                    }
                });
            }
        });
    }

    private void showFolder() {
        cancelListing();
        entries = List.of();
        message.setText("");
        boolean authorized = tree != null && DocumentsContract.isTreeUri(tree);
        welcome.setVisibility(authorized ? GONE : VISIBLE);
        contents.setVisibility(authorized ? VISIBLE : GONE);
        permissionCard.setVisibility(GONE);
        albumWrap.setVisibility(GONE);
        if (!authorized) return;
        if (trail.isEmpty()) trail.add(new Folder(DocumentsContract.getTreeDocumentId(tree), "已授权文件夹"));
        updateLocationBar();
        loading.setVisibility(VISIBLE);
        refresh();
        grid.setSelection(0);

        Uri root = tree;
        Folder current = trail.get(trail.size() - 1);
        boolean isRoot = trail.size() == 1;
        ContentResolver resolver = getContext().getContentResolver();
        CancellationSignal pending = new CancellationSignal();
        listing = pending;
        worker.execute(() -> {
            try {
                List<FolderPhotos.Entry> listed = FolderPhotoSource.children(resolver, root, current.id(), pending);
                String name = isRoot ? FolderPhotoSource.name(resolver, root, current.id(), pending) : null;
                main.post(() -> {
                    if (listing != pending) return;
                    entries = listed;
                    if (name != null) {
                        trail.set(0, new Folder(current.id(), name));
                        updateLocationBar();
                    }
                    loading.setVisibility(GONE);
                    message.setText(listed.isEmpty() ? "这个文件夹没有可导入的照片" : "");
                    refresh();
                });
            } catch (IOException | RuntimeException error) {
                main.post(() -> {
                    if (listing != pending) return;
                    loading.setVisibility(GONE);
                    message.setText("无法读取此文件夹，可重新选择");
                    refresh();
                });
            }
        });
    }

    private void updateLocationBar() {
        if (mode == Mode.ALBUM) {
            path.setText(albumName);
            change.setText("换相册");
            return;
        }
        ArrayList<String> names = new ArrayList<>();
        for (Folder folder : trail) names.add(folder.label());
        path.setText(String.join(" / ", names));
        change.setText("换文件夹");
    }

    private void updateTabs() {
        styleTab(albumTab, mode == Mode.ALBUM);
        styleTab(folderTab, mode == Mode.FOLDER);
    }

    private void styleTab(Button tab, boolean selected) {
        tab.setTextColor(selected ? colors.accent : colors.ink);
        tab.setBackground(shape(selected ? colors.selected : colors.canvas, selected ? colors.accent : colors.border, 13));
    }

    private void switchTab(Mode next) {
        if (mode == next) return;
        cancelListing();
        mode = next;
        inAlbum = false;
        saveLastTab();
        showCurrent();
        requestFirstAlbumAccess();
    }

    private void saveLastTab() {
        getContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("browser_tab", mode == Mode.FOLDER ? "folder" : "album").apply();
    }

    private void cancelListing() {
        if (listing != null) listing.cancel();
        listing = null;
    }

    private void pickOrder() {
        PopupMenu menu = new PopupMenu(getContext(), sort);
        for (FolderPhotos.Order value : FolderPhotos.Order.values()) {
            menu.getMenu().add(value.label).setOnMenuItemClickListener(item -> {
                order = value;
                refresh();
                grid.setSelection(0);
                return true;
            });
        }
        menu.show();
    }

    private void select(FolderPhotos.Entry item) {
        if (item.kind() == FolderPhotos.Kind.DIRECTORY) {
            trail.add(new Folder(item.id(), item.name()));
            showFolder();
            return;
        }
        Uri uri = uriFor(item);
        switch (selection.toggle(uri)) {
            case LIMIT -> Toast.makeText(getContext(), getResources().getString(R.string.browser_limit,
                    selectionLimit), Toast.LENGTH_SHORT).show();
            case ALREADY_IMPORTED -> Toast.makeText(getContext(), "这张照片已选入", Toast.LENGTH_SHORT).show();
            case ADDED, REMOVED -> {
                updateFooter();
                adapter.notifyDataSetChanged();
            }
        }
    }

    /** 文件夹页用 SAF 文档 URI，相册页用媒体库 URI。 */
    private Uri uriFor(FolderPhotos.Entry entry) {
        return mode == Mode.FOLDER
                ? DocumentsContract.buildDocumentUriUsingTree(tree, entry.id())
                : AlbumMediaSource.photoUri(Long.parseLong(entry.id()));
    }

    private void refresh() {
        displayed = FolderPhotos.visible(entries, filter,
                mode == Mode.FOLDER ? order : FolderPhotos.Order.NEWEST);
        adapter.notifyDataSetChanged();
        filters.forEach((item, button) -> {
            boolean selected = item == filter;
            button.setSelected(selected);
            button.setTextColor(selected ? colors.accent : colors.ink);
            button.setBackground(shape(selected ? colors.selected : colors.canvas, selected ? colors.accent : colors.border, 13));
        });
        // 相册页固定按时间降序，只有文件夹页提供排序菜单。
        boolean folderMode = mode == Mode.FOLDER;
        sort.setText(folderMode ? order.label : "时间 ↓");
        sort.setEnabled(folderMode);
        sort.setAlpha(folderMode ? 1f : 0.4f);
        updateFooter();
        if (displayed.isEmpty() && !entries.isEmpty()) {
            message.setText("当前筛选没有匹配的照片");
        } else if (!displayed.isEmpty()) {
            message.setText("");
        }
        message.setVisibility(displayed.isEmpty() && message.length() > 0 ? VISIBLE : GONE);
    }

    private void updateFooter() {
        int selected = selection.size();
        count.setText(getResources().getString(R.string.browser_selected, selected));
        importButton.setEnabled(selected > 0);
        importButton.setTextColor(selected > 0 ? colors.onAccent : colors.muted);
        importButton.setText(selected > 0 ? getResources().getString(R.string.browser_import, selected) : "导入");
        importButton.setBackground(shape(selected > 0 ? colors.accent : colors.canvas, selected > 0 ? colors.accent : colors.border, 22));
    }

    @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        super.onSizeChanged(w, h, oldw, oldh);
        if (w == oldw) return;
        int widthDp = Math.round(w / getResources().getDisplayMetrics().density);
        int cols = FolderPhotos.columns(widthDp);
        int height = Math.max(132, Math.min(208, (widthDp - 32 - (cols - 1) * 8) / cols + 28));
        grid.setNumColumns(cols);
        if (height != tileHeightDp) {
            tileHeightDp = height;
            grid.post(adapter::notifyDataSetChanged);
        }
    }

    void close() {
        cancelListing();
        worker.shutdownNow();
        previews.close();
        main.removeCallbacksAndMessages(null);
    }

    private final class GridAdapter extends BaseAdapter {
        @Override public int getCount() { return displayed.size(); }
        @Override public FolderPhotos.Entry getItem(int position) { return displayed.get(position); }
        @Override public long getItemId(int position) { return position; }

        @Override public View getView(int position, View recycled, ViewGroup parent) {
            Tile tile = recycled instanceof Tile existing ? existing : new Tile();
            FolderPhotos.Entry entry = getItem(position);
            tile.bind(entry);
            return tile;
        }
    }

    private final class AlbumAdapter extends BaseAdapter {
        @Override public int getCount() { return albums.size(); }
        @Override public AlbumPhotos.Album getItem(int position) { return albums.get(position); }
        @Override public long getItemId(int position) { return position; }

        @Override public View getView(int position, View recycled, ViewGroup parent) {
            AlbumCell cell = recycled instanceof AlbumCell existing ? existing : new AlbumCell();
            cell.bind(getItem(position));
            return cell;
        }
    }

    private final class Tile extends LinearLayout {
        private final FolderPreviewLoader.Preview image;
        private final FolderIcon folder;
        private final TextView filename;
        private final TextView detail;
        private final TextView mark;

        Tile() {
            super(FolderBrowserPage.this.getContext());
            setOrientation(VERTICAL);
            setPadding(dp(4), dp(4), dp(4), dp(4));
            FrameLayout preview = new FrameLayout(getContext());
            image = previews.new Preview(getContext());
            preview.addView(image, new FrameLayout.LayoutParams(-1, -1));
            folder = new FolderIcon(getContext(), colors.muted);
            preview.addView(folder, new FrameLayout.LayoutParams(dp(56), dp(56), Gravity.CENTER));
            mark = text("✓", 14, colors.onAccent);
            mark.setGravity(Gravity.CENTER);
            mark.setBackground(shape(colors.accent, colors.onAccent, 12));
            FrameLayout.LayoutParams markParams = new FrameLayout.LayoutParams(dp(22), dp(22), Gravity.END | Gravity.TOP);
            markParams.setMargins(dp(3), dp(3), dp(3), dp(3));
            preview.addView(mark, markParams);
            addView(preview, new LayoutParams(-1, 0, 1));
            filename = text("", 12, colors.ink);
            filename.setSingleLine();
            filename.setEllipsize(TextUtils.TruncateAt.MIDDLE);
            filename.setPadding(dp(4), 0, dp(4), 0);
            addView(filename, new LayoutParams(-1, dp(23)));
            detail = text("", 10, colors.muted);
            detail.setSingleLine();
            detail.setPadding(dp(4), 0, dp(4), 0);
            addView(detail, new LayoutParams(-1, dp(17)));
            mark.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        void bind(FolderPhotos.Entry entry) {
            int height = dp(tileHeightDp);
            if (getLayoutParams() == null || getLayoutParams().height != height) {
                setLayoutParams(new AbsListView.LayoutParams(-1, height));
            }
            boolean directory = entry.kind() == FolderPhotos.Kind.DIRECTORY;
            Uri uri = uriFor(entry);
            boolean checked = !directory && selection.contains(uri);
            setSelected(checked);
            setBackground(shape(checked ? colors.selected : colors.surface, checked ? colors.accent : colors.border, 12));
            folder.setVisibility(directory ? VISIBLE : GONE);
            mark.setVisibility(checked ? VISIBLE : GONE);
            image.show(directory ? null : uri, entry.kind() == FolderPhotos.Kind.RAW);
            filename.setText(entry.name());
            filename.setGravity(directory ? Gravity.CENTER : Gravity.CENTER_VERTICAL);
            detail.setVisibility(directory ? INVISIBLE : VISIBLE);
            detail.setText(entry.size() > 0 ? getResources().getString(R.string.browser_file_detail,
                    entry.kind().label, Formatter.formatShortFileSize(getContext(), entry.size())) : entry.kind().label);
        }
    }

    /** 相册卡片：封面居中裁切 + 相册名 + 张数。 */
    private final class AlbumCell extends LinearLayout {
        private final FolderPreviewLoader.Preview cover;
        private final TextView name;
        private final TextView count;

        AlbumCell() {
            super(FolderBrowserPage.this.getContext());
            setOrientation(VERTICAL);
            setPadding(dp(4), dp(4), dp(4), dp(4));
            setBackground(shape(colors.surface, colors.border, 12));
            FrameLayout preview = new FrameLayout(getContext());
            cover = previews.new Preview(getContext());
            cover.setScaleType(ImageView.ScaleType.CENTER_CROP);
            preview.addView(cover, new FrameLayout.LayoutParams(-1, -1));
            addView(preview, new LayoutParams(-1, dp(140)));
            name = text("", 12, colors.ink);
            name.setGravity(Gravity.CENTER);
            name.setSingleLine();
            name.setEllipsize(TextUtils.TruncateAt.MIDDLE);
            addView(name, new LayoutParams(-1, dp(24)));
            count = text("", 10, colors.muted);
            count.setGravity(Gravity.CENTER);
            addView(count, new LayoutParams(-1, dp(17)));
        }

        void bind(AlbumPhotos.Album album) {
            int height = dp(190);
            if (getLayoutParams() == null || getLayoutParams().height != height) {
                setLayoutParams(new AbsListView.LayoutParams(-1, height));
            }
            cover.show(AlbumMediaSource.photoUri(album.coverId()), false);
            name.setText(album.name());
            count.setText(getResources().getString(R.string.browser_album_count, album.count()));
        }
    }

    @SuppressLint("ViewConstructor")
    private final class FolderIcon extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path outline = new Path();

        FolderIcon(Context context, int color) {
            super(context);
            paint.setColor(color);
            paint.setStrokeWidth(dp(2));
            paint.setStrokeJoin(Paint.Join.ROUND);
            paint.setStyle(Paint.Style.STROKE);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
            float x = (w - dp(36)) / 2f, y = (h - dp(29)) / 2f;
            outline.reset();
            outline.moveTo(x, y + dp(29));
            outline.lineTo(x, y + dp(1));
            outline.lineTo(x + dp(13), y + dp(1));
            outline.lineTo(x + dp(18), y + dp(7));
            outline.lineTo(x + dp(36), y + dp(7));
            outline.lineTo(x + dp(36), y + dp(29));
            outline.close();
            outline.moveTo(x, y + dp(7));
            outline.lineTo(x + dp(18), y + dp(7));
        }

        @Override protected void onDraw(Canvas canvas) {
            canvas.drawPath(outline, paint);
        }
    }

    /** 无权限引导卡片的照片图标：外框 + 太阳 + 山。 */
    private final class PhotoIcon extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path outline = new Path();

        PhotoIcon(Context context, int color) {
            super(context);
            paint.setColor(color);
            paint.setStrokeWidth(dp(2));
            paint.setStrokeJoin(Paint.Join.ROUND);
            paint.setStyle(Paint.Style.STROKE);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
            float x = (w - dp(56)) / 2f, y = (h - dp(42)) / 2f;
            outline.reset();
            outline.addRoundRect(new RectF(x, y, x + dp(56), y + dp(42)), dp(6), dp(6), Path.Direction.CW);
            outline.addCircle(x + dp(16), y + dp(13), dp(4), Path.Direction.CW);
            outline.moveTo(x + dp(8), y + dp(33));
            outline.lineTo(x + dp(20), y + dp(20));
            outline.lineTo(x + dp(28), y + dp(27));
            outline.lineTo(x + dp(38), y + dp(16));
            outline.lineTo(x + dp(48), y + dp(33));
        }

        @Override protected void onDraw(Canvas canvas) {
            canvas.drawPath(outline, paint);
        }
    }

    private void addRule(LinearLayout parent) {
        View line = new View(getContext());
        line.setBackgroundColor(colors.border);
        parent.addView(line, new LayoutParams(-1, dp(1)));
    }

    private TextView text(String value, int size, int color) {
        TextView view = new TextView(getContext());
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }

    private Button button(String label, int size, int color, Runnable click) {
        Button button = new Button(getContext());
        button.setAllCaps(false);
        button.setSingleLine();
        button.setText(label);
        button.setTextSize(size);
        button.setTextColor(color);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setMinHeight(0);
        button.setMinimumHeight(0);
        button.setPadding(0, 0, 0, 0);
        button.setStateListAnimator(null);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(colors.ripple), null,
                shape(colors.surface, colors.surface, 8)));
        button.setOnClickListener(v -> click.run());
        return button;
    }

    private Button pill(String label, Runnable click) {
        Button pill = new Button(getContext());
        pill.setAllCaps(false);
        pill.setSingleLine();
        pill.setText(label);
        pill.setTextSize(12);
        pill.setTextColor(colors.ink);
        pill.setMinWidth(0);
        pill.setMinimumWidth(0);
        pill.setMinHeight(0);
        pill.setMinimumHeight(0);
        pill.setPadding(0, 0, 0, 0);
        pill.setStateListAnimator(null);
        pill.setBackground(shape(colors.canvas, colors.border, 13));
        pill.setOnClickListener(v -> click.run());
        return pill;
    }

    private GradientDrawable shape(int fill, int border, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setStroke(dp(1), border);
        drawable.setCornerRadius(dp(radius));
        return drawable;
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

    private FrameLayout.LayoutParams matchParent() {
        return new FrameLayout.LayoutParams(-1, -1);
    }

    private LayoutParams inset(int height, int top) {
        LayoutParams params = spaced(height, top);
        params.setMarginStart(dp(16));
        params.setMarginEnd(dp(16));
        return params;
    }

    private LayoutParams spaced(int height, int top) {
        LayoutParams params = new LayoutParams(-1, height);
        params.topMargin = dp(top);
        return params;
    }

    private int dp(float value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
