package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.ContentResolver;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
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
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

import static org.photowatermark.android.MainActivity.ACCENT;
import static org.photowatermark.android.MainActivity.BORDER;
import static org.photowatermark.android.MainActivity.CANVAS;
import static org.photowatermark.android.MainActivity.INK;
import static org.photowatermark.android.MainActivity.MUTED;
import static org.photowatermark.android.MainActivity.SURFACE;

// 文件浏览页只列出用户授权目录中的文档。导入时把 URI 交回编辑器。
@SuppressLint("ViewConstructor")
final class FolderBrowserPage extends LinearLayout {
    private static final int SELECTED = 0xffebe6fb;
    private static final int WHITE = 0xffffffff;
    private record Folder(String id, String label) {}

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final FolderPreviewLoader previews = new FolderPreviewLoader();
    private final ArrayList<Folder> trail = new ArrayList<>();
    private final EnumMap<FolderPhotos.Filter, Button> filters = new EnumMap<>(FolderPhotos.Filter.class);
    private final LinearLayout welcome;
    private final LinearLayout contents;
    private final TextView path;
    private final Button sort;
    private final GridView grid;
    private final GridAdapter adapter = new GridAdapter();
    private final TextView message;
    private final ProgressBar loading;
    private final TextView count;
    private final Button importButton;
    private List<FolderPhotos.Entry> entries = List.of();
    private List<FolderPhotos.Entry> displayed = List.of();
    private FolderPhotos.Selection<Uri> selection;
    private FolderPhotos.Filter filter = FolderPhotos.Filter.ALL;
    private FolderPhotos.Order order = FolderPhotos.Order.NEWEST;
    private Uri tree;
    private CancellationSignal listing;
    private int tileHeightDp = 132;
    private int selectionLimit;

    FolderBrowserPage(Context context, Runnable back, Runnable chooseFolder, Consumer<List<Uri>> imported) {
        super(context);
        setOrientation(VERTICAL);
        setBackgroundColor(CANVAS);
        setAccessibilityPaneTitle("照片浏览");
        LinearLayout header = row();
        header.setBackgroundColor(SURFACE);
        Button backButton = button("‹", 26, INK, back);
        backButton.setContentDescription("返回上一级");
        header.addView(backButton, new LayoutParams(dp(52), -1));
        TextView title = text("照片浏览", 18, INK);
        title.setGravity(Gravity.CENTER);
        title.setTypeface(null, Typeface.BOLD);
        header.addView(title, new LayoutParams(0, -1, 1));
        header.addView(new View(context), new LayoutParams(dp(52), 1));
        addView(header, new LayoutParams(-1, dp(52)));
        addRule(this);

        welcome = column();
        welcome.setGravity(Gravity.CENTER);
        welcome.setPadding(dp(16), 0, dp(16), 0);
        FolderIcon icon = new FolderIcon(context, ACCENT);
        icon.setBackground(shape(SURFACE, BORDER, 16));
        welcome.addView(icon, new LayoutParams(dp(70), dp(70)));
        TextView prompt = text("选择照片文件夹", 19, INK);
        prompt.setGravity(Gravity.CENTER);
        prompt.setTypeface(null, Typeface.BOLD);
        welcome.addView(prompt, spaced(dp(40), 10));
        TextView hint = text("授权后可以浏览这个目录及其子目录", 13, MUTED);
        hint.setGravity(Gravity.CENTER);
        welcome.addView(hint, new LayoutParams(-1, -2));
        Button choose = button("选择文件夹", 14, WHITE, chooseFolder);
        choose.setContentDescription("选择文件夹");
        choose.setBackground(shape(ACCENT, ACCENT, 22));
        LayoutParams chooseParams = new LayoutParams(dp(144), dp(48));
        chooseParams.topMargin = dp(16);
        welcome.addView(choose, chooseParams);
        addView(welcome, new LayoutParams(-1, 0, 1));

        contents = column();
        addView(contents, new LayoutParams(-1, 0, 1));
        LinearLayout location = row();
        location.setBackground(shape(SURFACE, BORDER, 13));
        location.setPadding(dp(12), 0, dp(4), 0);
        path = text("", 15, INK);
        path.setTypeface(null, Typeface.BOLD);
        path.setSingleLine();
        path.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        location.addView(path, new LayoutParams(0, -1, 1));
        Button change = button("换文件夹", 13, ACCENT, chooseFolder);
        location.addView(change, new LayoutParams(dp(88), dp(48)));
        contents.addView(location, inset(dp(52), 10));

        grid = new GridView(context);
        LinearLayout tools = row();
        for (FolderPhotos.Filter value : FolderPhotos.Filter.values()) {
            Button chip = button(value.label, 12, INK, () -> {
                filter = value;
                refresh();
                grid.setSelection(0);
            });
            filters.put(value, chip);
            LayoutParams params = new LayoutParams(0, dp(36), value == FolderPhotos.Filter.IMAGES ? 1.6f : 1f);
            params.rightMargin = dp(5);
            tools.addView(chip, params);
        }
        sort = button(order.label, 13, MUTED, this::pickOrder);
        sort.setContentDescription("照片排序");
        tools.addView(sort, new LayoutParams(dp(68), dp(44)));
        contents.addView(tools, inset(dp(44), 8));

        FrameLayout listingFrame = new FrameLayout(context);
        grid.setNumColumns(3);
        grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        grid.setHorizontalSpacing(dp(8));
        grid.setVerticalSpacing(dp(8));
        grid.setPadding(dp(16), dp(4), dp(16), dp(8));
        grid.setClipToPadding(false);
        grid.setContentDescription("照片和文件夹");
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((parent, view, position, id) -> select(adapter.getItem(position)));
        listingFrame.addView(grid, new FrameLayout.LayoutParams(-1, -1));
        message = text("", 14, MUTED);
        message.setGravity(Gravity.CENTER);
        message.setPadding(dp(16), dp(12), dp(16), dp(12));
        listingFrame.addView(message, new FrameLayout.LayoutParams(-1, -1));
        loading = new ProgressBar(context);
        loading.setContentDescription("正在读取文件夹");
        listingFrame.addView(loading, new FrameLayout.LayoutParams(dp(32), dp(32), Gravity.CENTER));
        contents.addView(listingFrame, new LayoutParams(-1, 0, 1));

        addRule(contents);
        LinearLayout footer = row();
        footer.setBackgroundColor(SURFACE);
        footer.setPadding(dp(16), 0, dp(16), 0);
        count = text("", 14, INK);
        count.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        footer.addView(count, new LayoutParams(0, -1, 1));
        importButton = button("导入", 14, WHITE, () -> {
            if (selection.size() > 0) imported.accept(selection.picked());
        });
        footer.addView(importButton, new LayoutParams(dp(112), dp(44)));
        contents.addView(footer, new LayoutParams(-1, dp(60)));
    }

    void open(Uri defaultTree, int limit, List<Uri> exclude, Bundle saved) {
        selectionLimit = limit;
        selection = new FolderPhotos.Selection<>(limit, exclude);
        filter = FolderPhotos.Filter.ALL;
        order = FolderPhotos.Order.NEWEST;
        tree = defaultTree;
        trail.clear();
        if (saved != null) restore(saved);
        setVisibility(VISIBLE);
        showDirectory();
    }

    void choose(Uri uri) {
        tree = uri;
        trail.clear();
        filter = FolderPhotos.Filter.ALL;
        showDirectory();
    }

    void hide() {
        cancelListing();
        displayed = List.of();
        entries = List.of();
        adapter.notifyDataSetChanged();
        setVisibility(GONE);
    }

    boolean goUp() {
        if (trail.size() <= 1) return false;
        trail.remove(trail.size() - 1);
        showDirectory();
        return true;
    }

    Bundle save() {
        Bundle state = new Bundle();
        if (tree != null) state.putString("tree", tree.toString());
        state.putInt("filter", filter.ordinal());
        state.putInt("order", order.ordinal());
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
        ArrayList<Uri> picked = saved.getParcelableArrayList("picked");
        if (picked != null) for (Uri item : picked) selection.toggle(item);
    }

    private void showDirectory() {
        cancelListing();
        entries = List.of();
        message.setText("");
        boolean authorized = tree != null && DocumentsContract.isTreeUri(tree);
        welcome.setVisibility(authorized ? GONE : VISIBLE);
        contents.setVisibility(authorized ? VISIBLE : GONE);
        if (authorized) {
            if (trail.isEmpty()) trail.add(new Folder(DocumentsContract.getTreeDocumentId(tree), "已授权文件夹"));
            updatePath();
        }
        loading.setVisibility(authorized ? VISIBLE : GONE);
        refresh();
        grid.setSelection(0);
        if (!authorized) return;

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
                        updatePath();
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

    private void updatePath() {
        ArrayList<String> names = new ArrayList<>();
        for (Folder folder : trail) names.add(folder.label());
        path.setText(String.join(" / ", names));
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
            showDirectory();
            return;
        }
        Uri uri = DocumentsContract.buildDocumentUriUsingTree(tree, item.id());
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

    private void refresh() {
        displayed = FolderPhotos.visible(entries, filter, order);
        adapter.notifyDataSetChanged();
        filters.forEach((item, button) -> {
            boolean selected = item == filter;
            button.setSelected(selected);
            button.setTextColor(selected ? ACCENT : INK);
            button.setBackground(shape(selected ? SELECTED : CANVAS, selected ? ACCENT : BORDER, 13));
        });
        sort.setText(order.label);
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
        importButton.setTextColor(selected > 0 ? WHITE : MUTED);
        importButton.setText(selected > 0 ? getResources().getString(R.string.browser_import, selected) : "导入");
        importButton.setBackground(shape(selected > 0 ? ACCENT : CANVAS, selected > 0 ? ACCENT : BORDER, 22));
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
            folder = new FolderIcon(getContext(), MUTED);
            preview.addView(folder, new FrameLayout.LayoutParams(dp(56), dp(56), Gravity.CENTER));
            mark = text("✓", 14, WHITE);
            mark.setGravity(Gravity.CENTER);
            mark.setBackground(shape(ACCENT, WHITE, 12));
            FrameLayout.LayoutParams markParams = new FrameLayout.LayoutParams(dp(22), dp(22), Gravity.END | Gravity.TOP);
            markParams.setMargins(dp(3), dp(3), dp(3), dp(3));
            preview.addView(mark, markParams);
            addView(preview, new LayoutParams(-1, 0, 1));
            filename = text("", 12, INK);
            filename.setSingleLine();
            filename.setEllipsize(TextUtils.TruncateAt.MIDDLE);
            filename.setPadding(dp(4), 0, dp(4), 0);
            addView(filename, new LayoutParams(-1, dp(23)));
            detail = text("", 10, MUTED);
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
            Uri uri = DocumentsContract.buildDocumentUriUsingTree(tree, entry.id());
            boolean checked = !directory && selection.contains(uri);
            setSelected(checked);
            setBackground(shape(checked ? SELECTED : SURFACE, checked ? ACCENT : BORDER, 12));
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

    private void addRule(LinearLayout parent) {
        View line = new View(getContext());
        line.setBackgroundColor(BORDER);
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
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x235345ba), null,
                shape(SURFACE, SURFACE, 8)));
        button.setOnClickListener(v -> click.run());
        return button;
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
