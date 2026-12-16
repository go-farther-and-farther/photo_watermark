package org.photowatermark.android;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.hardware.usb.UsbManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.SystemClock;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputFilter;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.text.format.Formatter;
import android.util.LruCache;
import android.util.Size;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.ViewConfiguration;
import android.view.View;
import android.view.WindowManager;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.IntConsumer;
import java.util.function.Supplier;

public final class MainActivity extends Activity {
    static final int PICK_PHOTOS = 1;
    private static final int REPLACE_PHOTO = 2;
    static final int APPEND_PHOTOS = 3;
    private static final int PICK_FOLDER_ROOT = 4;
    private static final int REQUEST_MEDIA_PERMISSION = 5;
    private static final int PICK_CAMERA_FOLDER = 6;
    private static final int MAX_SELECTION = 50;
    private static final int PREVIEW_EDGE = 1440;
    private static final String APPEARANCE_KEY = "editor_theme";
    private static final String APPEARANCE_BACKGROUND = "editor_theme_background";
    private static final String APPEARANCE_ACCENT = "editor_theme_accent";
    private static final String APPEARANCE_VIEWFINDER = "editor_theme_viewfinder";

    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(
            1, 1, 0, TimeUnit.SECONDS, new LinkedBlockingQueue<>());
    private final ArrayList<Uri> selected = new ArrayList<>();
    private final Map<Uri, CollageLayout.Crop> tileCrops = new HashMap<>();
    private final Map<Uri, PhotoWatermarkInfo> photoWatermarkEdits = new HashMap<>();
    private final CollageUndo<Uri> collageUndo = new CollageUndo<>();
    private final SignaturePlacement<Uri> signaturePlacement = new SignaturePlacement<>();
    private SignaturePlacement.Change<Uri> signatureUndo;
    private final Runnable hideSignatureUndo = this::clearSignatureUndo;
    private String replaceTile;
    private boolean originalPreview;
    private List<WatermarkRenderer.Style> homeStyles = HomeStyles.DEFAULTS;
    private Button moreStyles;
    private Button stampDate;
    private CheckBox dateOnly;
    private static final WatermarkRenderer.Style[] CARD_STYLES = {
            WatermarkRenderer.Style.PARAMETER_CARD, WatermarkRenderer.Style.LEICA_CARD};
    private static final WatermarkRenderer.Style[] OVERLAY_STYLES = {
            WatermarkRenderer.Style.TEXT, WatermarkRenderer.Style.WORDMARK, WatermarkRenderer.Style.NONE};
    private final EnumMap<ExportSizing.Frame, WatermarkFrame> watermarkFrames = new EnumMap<>(ExportSizing.Frame.class);
    private final Runnable startPreview = this::submitPreview;
    private final Runnable developTask = this::applyDevelop;
    private final EnumMap<EditorTool, LinearLayout> toolPanels = new EnumMap<>(EditorTool.class);
    private final EnumMap<EditorTool, Button> toolButtons = new EnumMap<>(EditorTool.class);
    private final EnumMap<CollageLayout.Template, TemplateCard> templateCards =
            new EnumMap<>(CollageLayout.Template.class);
    private final EnumMap<WatermarkRenderer.Style, Button> styleCards =
            new EnumMap<>(WatermarkRenderer.Style.class);

    private EditorAppearance appearance;
    private EditorAppearance.Palette colors;
    private WatermarkRenderer renderer;
    private WatermarkRenderer.Style style = WatermarkRenderer.Style.STRIP;
    private WatermarkRenderer.Style cardStyle = WatermarkRenderer.Style.PARAMETER_CARD;
    private WatermarkRenderer.Style overlayStyle = WatermarkRenderer.Style.TEXT;
    private boolean collageMode;
    private CollageLayout.Template collageTemplate = CollageLayout.Template.GRID;
    private CollageLayout.Aspect collageAspect = CollageLayout.Aspect.AUTO;
    private CollageLayout.Aspect groupAspect = CollageLayout.Aspect.AUTO;
    private CollageLayout.Spacing collageSpacing = CollageLayout.Spacing.NORMAL;
    private CollageLayout.Paper collagePaper = CollageLayout.Paper.LIGHT;
    private boolean fillTiles;
    private int textOpacity = 80;
    private int textScale = 100;
    private WatermarkText.Content textContent = WatermarkText.Content.DEFAULT;
    private WatermarkText.Font textFont = WatermarkText.Font.DEFAULT;
    private WatermarkText.Ink textInk = WatermarkText.Ink.AUTO;
    private boolean darkFrame;
    private final ToneState tone = new ToneState();
    private ToneHistory toneHistory;
    private TonePanelMode toneMode = TonePanelMode.EXPANDABLE;
    private boolean toneExpanded;
    private EditorTool lastNonToneTool;
    private CardOptions cardOptions = CardOptions.DEFAULT;
    private ExportOptions.Performance performance = ExportOptions.DEFAULT.performance();
    private ExportOptions.Resolution resolution = ExportOptions.DEFAULT.resolution();
    private ExportOptions.Format format = ExportOptions.DEFAULT.format();
    private int jpegQuality = ExportOptions.DEFAULT.jpegQuality();
    private boolean keepExif = ExportOptions.DEFAULT.keepExif();
    private DeviceCapability device;
    private boolean qualityAuto;
    private boolean developDirty;
    private EditorTool activeTool;
    private ExportBatch<Uri> lastBatch = new ExportBatch<>();
    private Button retryFailures;
    private Button appendPhotos;
    private Button removePhoto;
    private Button undoCollage;
    private ExportOptions.Format lastOutputFormat = ExportOptions.Format.JPEG;
    private int photoIndex;
    private volatile int previewRevision;
    private FutureTask<Void> previewTask;
    // 预览底图和 EXIF 由同一个后台线程持有，切换样式时直接复用。
    private Uri cachedUri;
    private PhotoLibrary.Photo cachedPhoto;
    // 按住「原图」时展示的未做显影调整的解码结果，同一张只解一次。
    private PhotoLibrary.Photo cachedOriginal;
    private Uri originalUri;
    private String cachedName;
    private final Map<Uri, CollageRenderer.DecodedTile> collagePreviewTiles = new HashMap<>();
    private AtomicBoolean exportCancellation;

    private PreviewImage preview;
    private TextView previewMessage;
    private FrameLayout emptyBackground;
    private LinearLayout emptyCanvas;
    private ImageView emptyIcon;
    private TextView emptyTitle;
    private TextView emptyHint;
    private TextView photoLabel;
    private Button addPhotos;
    private Button frameReset;
    private TextView frameTitle;
    private Button frameOverlay;
    private Bitmap styleTile;
    private Bitmap cachedStyleTile;
    private TextView positionName;
    private LinearLayout filmRow;
    private Button filmCount;
    private Button expandFilm;
    private boolean filmCollapsed;
    private OverlayPreviewImage largePreview;
    private String photoCaption = "";
    private String photoDetails = "";
    private PhotoWatermarkInfo readWatermarkInfo;
    private ThumbnailStrip thumbnailStrip;
    private TextView exportStatus;
    private LinearLayout navigation;
    private LinearLayout exportResultRow;
    private FrameLayout screen;
    private LinearLayout editorPage;
    private LinearLayout editorDock;
    private SettingsPage settingsPage;
    private AboutPage aboutPage;
    private FolderBrowserPage folderBrowser;
    private CameraPage cameraPage;
    private int cameraRequest;
    private int folderImportRequest;
    private boolean requestingMediaPermission;
    private LinearLayout fullscreenTonePage;
    private LinearLayout fullscreenToneHost;
    private FrameLayout toneViewfinder;
    private OverlayPreviewImage fullscreenTonePreview;
    private TextView fullscreenToneMessage;
    private Button fullscreenOriginal;
    private Button expandedOriginal;
    private Button fullscreenReset;
    private Button export;
    private ProgressBar progress;
    private EditText signature;
    private RadioGroup modePicker;
    private HorizontalScrollView styleStrip;
    private HorizontalScrollView templateStrip;
    private LinearLayout textOptions;
    private FrameLayout textPagesHost;
    private enum TextTab {
        POSITION("位置"), FONT("字体"), APPEARANCE("外观");

        private final String label;

        TextTab(String label) {
            this.label = label;
        }
    }
    private TextTab textTab = TextTab.POSITION;
    private final EnumMap<TextTab, Button> textTabs = new EnumMap<>(TextTab.class);
    private final EnumMap<TextTab, View> textPages = new EnumMap<>(TextTab.class);
    private final EnumMap<WatermarkText.Position, Button> textPositions = new EnumMap<>(WatermarkText.Position.class);
    private LinearLayout signatureScope;
    private Button followBatchPosition;
    private Button onlyPhotoPosition;
    private Button frameBottomPosition;
    private TextView signatureDragHint;
    private Button signaturePresets;
    private LinearLayout signatureUndoBar;
    private LinearLayout fontPicker;
    private TextView fontSample;
    private TextView fontName;
    private final EnumMap<WatermarkText.Font, TextView> fontPickerSamples = new EnumMap<>(WatermarkText.Font.class);
    private final EnumMap<WatermarkText.Font, TextView> fontPickerNames = new EnumMap<>(WatermarkText.Font.class);
    private final EnumMap<WatermarkText.Font, View> fontPickerDots = new EnumMap<>(WatermarkText.Font.class);
    private Button textContentPicker;
    private Button textInkPicker;
    private SeekBar opacitySlider;
    private SeekBar textSizeSlider;
    private CheckBox darkFrameOption;
    private SeekBar frameWidthSlider;
    private SeekBar footerHeightSlider;
    private Button cardVariant;
    private Button overlayVariant;
    private LinearLayout orderActions;
    private Button moveEarlier;
    private Button moveLater;
    private Button replacePhoto;
    private Button resetCrop;
    private Button cardTemplates;
    private Button originalButton;
    private RadioGroup fitPicker;
    private ChipStrip<CollageLayout.Aspect> aspectPicker;
    private ChipStrip<CollageLayout.Aspect> groupAspectPicker;
    private ChipStrip<CollageLayout.Spacing> spacingPicker;
    private ChipStrip<CollageLayout.Paper> paperPicker;
    private TonePanel tonePanel;
    private LinearLayout dockPanels;
    private ToolPanelScroll toolScroll;
    private LinearLayout toolBar;
    private Button shareOutputs;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        EditorAppearance.Custom defaults = EditorAppearance.DEFAULT_CUSTOM;
        appearance = EditorAppearance.restore(prefs.getString(APPEARANCE_KEY, ""),
                prefs.getInt(APPEARANCE_BACKGROUND, defaults.background()),
                prefs.getInt(APPEARANCE_ACCENT, defaults.accent()),
                prefs.getInt(APPEARANCE_VIEWFINDER, defaults.viewfinder()));
        updateAppearanceColors();
        renderer = new WatermarkRenderer(getAssets());
        String savedSignature = restorePreferences();
        if (saved != null) {
            ArrayList<Uri> restored = restoreSelection(saved);
            if (restored != null) {
                selected.addAll(restored);
            }
            if (!selected.isEmpty() && saved.containsKey("batch_tone")) {
                try {
                    tone.restore(ToneState.Snapshot.fromJson(new JSONObject(saved.getString("batch_tone", ""))));
                } catch (JSONException | IllegalArgumentException ignored) {
                    // 会话损坏时仍可按原色继续编辑。
                }
            }
            photoIndex = Math.min(saved.getInt("index"), Math.max(0, selected.size() - 1));
            Bundle watermarkEdits = saved.getBundle("photo_watermark_edits");
            if (watermarkEdits != null) {
                for (Uri uri : selected) {
                    String[] fields = watermarkEdits.getStringArray(uri.toString());
                    if (fields != null) photoWatermarkEdits.put(uri, PhotoWatermarkInfo.fromFields(fields));
                }
            }
            replaceTile = saved.getString("replace_tile");
            Bundle positions = saved.getBundle("photo_signature_positions");
            if (positions != null) {
                for (int i = 0; i < selected.size(); i++) {
                    Bundle entry = positions.getBundle(Integer.toString(i));
                    if (entry == null) continue;
                    Uri photo = selected.get(i);
                    signaturePlacement.onlyPhoto(photo);
                    signaturePlacement.set(photo, new SignaturePlacement.Location(
                            WatermarkText.Position.valueOf(entry.getString("position")),
                            entry.containsKey("x") ? new WatermarkText.Point(entry.getFloat("x"), entry.getFloat("y")) : null,
                            entry.getBoolean("on_photo_with_frame")));
                }
            }
            float[] crops = saved.getFloatArray("tile_crops");
            if (crops != null && crops.length == selected.size() * 4) {
                for (int i = 0; i < selected.size(); i++) {
                    int offset = i * 4;
                    if (crops[offset] != 0) {
                        tileCrops.put(selected.get(i), new CollageLayout.Crop(
                                crops[offset + 1], crops[offset + 2], crops[offset + 3]));
                    }
                }
            }
        }
        String importStatus = null;
        if (saved == null && isPhotoShare(getIntent())) {
            boolean limited = PhotoSelection.append(selected, sharedPhotos(getIntent()), MAX_SELECTION);
            collageMode = false;
            if (selected.isEmpty()) importStatus = "没有收到可读取的照片";
            if (limited) importStatus = "已选入前 50 张照片";
        }
        toneHistory = new ToneHistory(tone);
        buildScreen(savedSignature);
        updateSelectionControls();
        setExportStatus(importStatus != null ? importStatus : "");
        schedulePreview(true);
        if (saved != null) {
            int request = saved.getInt("folder_request");
            if (request == PICK_PHOTOS || request == APPEND_PHOTOS) {
                openFolderBrowser(request, saved.getBundle("folder_state"));
            } else if (saved.getInt("camera_request") != 0) {
                openCamera(saved.getInt("camera_request"));
            }
        } else if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(getIntent().getAction())) {
            openCamera(PICK_PHOTOS);
        }
    }

    private static boolean isPhotoShare(Intent intent) {
        return Intent.ACTION_SEND.equals(intent.getAction()) || Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(intent.getAction())) {
            // 插线时保留正在编辑的照片，不接管设置、导出或其他选片流程。
            if (editorPage.getVisibility() == View.VISIBLE) {
                openCamera(selected.isEmpty() ? PICK_PHOTOS : APPEND_PHOTOS);
            }
            return;
        }
        if (!isPhotoShare(intent)) return;
        LinkedHashSet<Uri> photos = sharedPhotos(intent);
        if (photos.isEmpty() || exportCancellation != null) {
            Toast.makeText(this, photos.isEmpty() ? "没有收到可读取的照片" : "正在保存，请稍后再分享照片",
                    Toast.LENGTH_SHORT).show();
            return;
        }
        // 分享方复用已有编辑页时，也按重新选图处理，避免仍显示上一次的照片和调色。
        setIntent(intent);
        if (cameraPage != null) closeCamera();
        if (folderImportRequest != 0) closeFolderBrowser();
        if (aboutPage.isShown()) closeAbout();
        if (settingsPage.isShown()) closeSettings();
        if (fullscreenToneOpen()) closeFullscreenTone();
        if (largePreview.isShown()) closeLargePreview();
        if (collageMode) modePicker.check(modePicker.getChildAt(0).getId());
        openTool(EditorTool.STYLE);
        importPhotos(PICK_PHOTOS, photos);
    }

    @SuppressWarnings("deprecation")
    static LinkedHashSet<Uri> sharedPhotos(Intent intent) {
        LinkedHashSet<Uri> photos = new LinkedHashSet<>();
        if (intent.getType() == null || !intent.getType().startsWith("image/")) return photos;
        Object streams = intent.getExtras() == null ? null : intent.getExtras().get(Intent.EXTRA_STREAM);
        if (streams instanceof List<?> list) {
            for (Object item : list) addSharedPhoto(photos, item);
        } else {
            addSharedPhoto(photos, streams);
        }
        ClipData clip = intent.getClipData();
        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i++) addSharedPhoto(photos, clip.getItemAt(i).getUri());
        }
        return photos;
    }

    private static void addSharedPhoto(LinkedHashSet<Uri> photos, Object item) {
        if (item instanceof Uri uri && "content".equals(uri.getScheme())) photos.add(uri);
    }

    @SuppressWarnings("deprecation")
    private static ArrayList<Uri> restoreSelection(Bundle saved) {
        if (Build.VERSION.SDK_INT >= 33) {
            return saved.getParcelableArrayList("selected", Uri.class);
        }
        return saved.getParcelableArrayList("selected");
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        out.putInt("camera_request", cameraRequest);
        out.putParcelableArrayList("selected", new ArrayList<>(selected));
        if (!selected.isEmpty()) out.putString("batch_tone", tone.snapshot().toJson().toString());
        Bundle watermarkEdits = new Bundle();
        for (Uri uri : selected) {
            PhotoWatermarkInfo info = photoWatermarkEdits.get(uri);
            if (info != null) watermarkEdits.putStringArray(uri.toString(), info.fields());
        }
        out.putBundle("photo_watermark_edits", watermarkEdits);
        out.putInt("index", photoIndex);
        out.putString("replace_tile", replaceTile);
        if (folderImportRequest != 0) {
            out.putInt("folder_request", folderImportRequest);
            out.putBundle("folder_state", folderBrowser.save());
        }
        float[] crops = new float[selected.size() * 4];
        for (int i = 0; i < selected.size(); i++) {
            CollageLayout.Crop crop = tileCrops.get(selected.get(i));
            if (crop != null) {
                int offset = i * 4;
                crops[offset] = 1;
                crops[offset + 1] = crop.x();
                crops[offset + 2] = crop.y();
                crops[offset + 3] = crop.zoom();
            }
        }
        out.putFloatArray("tile_crops", crops);
        Bundle positions = new Bundle();
        for (int i = 0; i < selected.size(); i++) {
            Uri photo = selected.get(i);
            if (!signaturePlacement.isLocal(photo)) continue;
            SignaturePlacement.Location location = signaturePlacement.forPhoto(photo);
            Bundle entry = new Bundle();
            entry.putString("position", location.position().name());
            entry.putBoolean("on_photo_with_frame", location.onPhotoWithFrame());
            if (location.point() != null) {
                entry.putFloat("x", location.point().x());
                entry.putFloat("y", location.point().y());
            }
            positions.putBundle(Integer.toString(i), entry);
        }
        out.putBundle("photo_signature_positions", positions);
        savePreferences();
        super.onSaveInstanceState(out);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (cameraPage != null) cameraPage.pause(false);
        if (folderBrowser != null && !requestingMediaPermission) folderBrowser.onMediaPermissionResult();
    }

    @Override
    protected void onStop() {
        if (cameraPage != null) cameraPage.pause(true);
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        if (originalPreview) {
            setOriginalPreview(false);
        }
        savePreferences();
        super.onStop();
    }

    private String restorePreferences() {
        SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        style = readChoice(prefs, "style", WatermarkRenderer.Style.values(), style);
        cardStyle = readChoice(prefs, "card_variant", CARD_STYLES, cardStyle);
        overlayStyle = readChoice(prefs, "overlay_variant", OVERLAY_STYLES, overlayStyle);
        homeStyles = HomeStyles.restore(prefs.getString("home_styles", ""));
        boolean upgradeFrames = !prefs.getBoolean("frame_defaults_112", false);
        for (ExportSizing.Frame frame : ExportSizing.Frame.values()) {
            if (frame == ExportSizing.Frame.OVERLAY) continue;
            WatermarkFrame defaults = WatermarkFrame.defaults(frame);
            WatermarkFrame saved = new WatermarkFrame(
                    prefs.getInt("frame_width_" + frame.name(), defaults.width()),
                    prefs.getInt("frame_footer_" + frame.name(), defaults.footer()));
            watermarkFrames.put(frame, upgradeFrames ? saved.upgrade(frame) : saved);
        }
        collageMode = prefs.getBoolean("collage", false);
        collageTemplate = readChoice(prefs, "template", CollageLayout.Template.values(), collageTemplate);
        collageAspect = readChoice(prefs, "aspect", CollageLayout.Aspect.values(), collageAspect);
        groupAspect = readChoice(prefs, "group_aspect", CollageLayout.Aspect.values(), groupAspect);
        collageSpacing = readChoice(prefs, "spacing", CollageLayout.Spacing.values(), collageSpacing);
        collagePaper = readChoice(prefs, "paper", CollageLayout.Paper.values(), collagePaper);
        fillTiles = prefs.getBoolean("fill", false);
        WatermarkText.Position textPosition = readChoice(prefs, "position", WatermarkText.Position.values(),
                signaturePlacement.shared().position());
        WatermarkText.Point customTextPoint = null;
        if (prefs.contains("custom_text_x") && prefs.contains("custom_text_y")) {
            customTextPoint = new WatermarkText.Point(
                    prefs.getFloat("custom_text_x", 1f), prefs.getFloat("custom_text_y", 1f));
        }
        signaturePlacement.set(null, new SignaturePlacement.Location(textPosition, customTextPoint,
                prefs.getBoolean("signature_frame_on_photo", false)));
        textOpacity = prefs.getInt("opacity", textOpacity);
        textScale = Math.max(50, Math.min(160, prefs.getInt("text_scale", textScale)));
        textContent = readChoice(prefs, "text_content", WatermarkText.Content.values(), textContent);
        textFont = WatermarkText.Font.fromSaved(prefs.getString("text_font", textFont.name()));
        // 把旧版独立的艺术字体和自定义文字合入无边框文字，并保留原有选择。
        if (style == WatermarkRenderer.Style.ART || style == WatermarkRenderer.Style.CUSTOM) {
            if (style == WatermarkRenderer.Style.ART && textFont == WatermarkText.Font.DEFAULT) {
                textFont = WatermarkText.Font.PLAYFAIR;
            }
            if (style == WatermarkRenderer.Style.CUSTOM && textContent == WatermarkText.Content.DEFAULT) {
                textContent = WatermarkText.Content.SIGNATURE;
            }
            style = WatermarkRenderer.Style.TEXT;
        }
        if (style.isParameterCard()) cardStyle = style;
        if (style.group() == WatermarkRenderer.Style.TEXT) overlayStyle = style;
        textInk = readChoice(prefs, "text_ink", WatermarkText.Ink.values(), textInk);
        if (!prefs.contains("signature_frame_on_photo") && textInk == WatermarkText.Ink.WHITE) {
            textInk = WatermarkText.Ink.AUTO;
        }
        darkFrame = prefs.getBoolean("dark_frame", false);
        // 旧版本写入的调色参数不再载入，只记住面板偏好。
        toneMode = TonePanelMode.fromSaved(prefs.getString("tone_panel_mode", ""));
        tone.mixBand(readChoice(prefs, "mix_band", ToneControl.Band.values(), tone.mixBand()));
        cardOptions = new CardOptions(prefs.getInt("card_fields", CardOptions.DEFAULT.fields()),
                prefs.getString("card_camera", ""),
                readChoice(prefs, "card_theme", CardOptions.Theme.values(), CardOptions.Theme.AUTO));
        if (device == null) {
            device = detectDevice();
        }
        performance = readChoice(prefs, "performance", ExportOptions.Performance.values(), performance);
        qualityAuto = prefs.getBoolean("quality_auto_on", false);
        ExportOptions.Performance chosen = ExportOptions.autoEnabled(performance,
                prefs.getBoolean("quality_auto_judged", false), device);
        if (chosen != performance) {
            // 首次判定且设备达标，自动开启最高画质；之后存档不再改动。
            performance = chosen;
            qualityAuto = true;
        }
        resolution = readChoice(prefs, "resolution", ExportOptions.Resolution.values(), resolution);
        format = readChoice(prefs, "format", ExportOptions.Format.values(), format);
        jpegQuality = Math.max(50, Math.min(100, prefs.getInt("jpeg_quality", jpegQuality)));
        keepExif = prefs.getBoolean("keep_exif", keepExif);
        return prefs.getString("signature", "");
    }

    private static <T extends Enum<T>> T readChoice(SharedPreferences prefs, String key, T[] values, T fallback) {
        String saved = prefs.getString(key, "");
        for (T value : values) {
            if (value.name().equals(saved)) {
                return value;
            }
        }
        return fallback;
    }

    private void savePreferences() {
        if (signature == null) {
            return;
        }
        SharedPreferences.Editor preferences = getPreferences(MODE_PRIVATE).edit()
                .putString("style", style.name()).putBoolean("collage", collageMode)
                .putString("card_variant", cardStyle.name()).putString("overlay_variant", overlayStyle.name())
                .putString("template", collageTemplate.name()).putString("aspect", collageAspect.name())
                .putString("group_aspect", groupAspect.name())
                .putString("spacing", collageSpacing.name()).putString("paper", collagePaper.name())
                .putBoolean("fill", fillTiles).putString("signature", signature.getText().toString())
                .putString("position", signaturePlacement.shared().position().name()).putInt("opacity", textOpacity)
                .putBoolean("signature_frame_on_photo", signaturePlacement.shared().onPhotoWithFrame())
                .putInt("text_scale", textScale).putString("text_content", textContent.name())
                .putString("text_font", textFont.name()).putString("text_ink", textInk.name())
                .putBoolean("dark_frame", darkFrame)
                .putInt("card_fields", cardOptions.fields()).putString("card_camera", cardOptions.manualCamera())
                .putString("card_theme", cardOptions.theme().name())
                .putString("tone_panel_mode", toneMode.name()).putString("mix_band", tone.mixBand().name())
                .putString("performance", performance.name()).putString("resolution", resolution.name())
                .putString("format", format.name()).putInt("jpeg_quality", jpegQuality)
                .putBoolean("keep_exif", keepExif)
                // 已判定过就不再重复自动开启；记录当前最高画质是否来自自动开启，供设置页提示。
                .putBoolean("quality_auto_judged", true).putBoolean("quality_auto_on", qualityAuto);
        preferences.putBoolean("frame_defaults_112", true);
        watermarkFrames.forEach((frame, dimensions) -> preferences
                .putInt("frame_width_" + frame.name(), dimensions.width())
                .putInt("frame_footer_" + frame.name(), dimensions.footer()));
        WatermarkText.Point customTextPoint = signaturePlacement.shared().point();
        if (customTextPoint != null) {
            preferences.putFloat("custom_text_x", customTextPoint.x()).putFloat("custom_text_y", customTextPoint.y());
        } else {
            preferences.remove("custom_text_x").remove("custom_text_y");
        }
        preferences.apply();
    }

    private void buildScreen(String savedSignature) {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(colors.background);
        page.setFocusableInTouchMode(true);
        editorPage = page;
        screen = new FrameLayout(this);
        screen.addView(editorPage, new FrameLayout.LayoutParams(-1, -1));
        setContentView(screen);
        tintSystemBars();

        LinearLayout header = row();
        header.setPadding(dp(8), 0, dp(12), 0);
        modePicker = new RadioGroup(this);
        modePicker.setOrientation(RadioGroup.HORIZONTAL);
        modePicker.setContentDescription("处理模式");
        RadioButton single = modeChoice("水印");
        RadioButton collage = modeChoice("拼图");
        modePicker.addOnLayoutChangeListener((view, l, t, right, b, ol, ot, or, ob) -> {
            int width = Math.min(dp(60), (right - l) / 2);
            if (width > 0 && single.getLayoutParams().width != width) {
                single.getLayoutParams().width = collage.getLayoutParams().width = width;
                view.requestLayout();
            }
        });
        modePicker.check(collageMode ? collage.getId() : single.getId());
        modePicker.setOnCheckedChangeListener((group, id) -> {
            lastBatch = new ExportBatch<>();
            collageMode = id == collage.getId();
            openTool(activeTool.inMode(collageMode));
            updateSelectionControls();
            setExportStatus("");
            schedulePreview(true);
        });
        header.addView(modePicker, new LinearLayout.LayoutParams(0, -1, 1));
        Button settings = iconButton("导出设置", 0);
        settings.setCompoundDrawables(new EditorGlyph(EditorTool.EXPORT, colors.ink, dp(23)), null, null, null);
        settings.setOnClickListener(v -> openSettings());
        toolButtons.put(EditorTool.EXPORT, settings);
        header.addView(settings, new LinearLayout.LayoutParams(dp(44), dp(48)));
        undoCollage = iconButton("撤销上一步拼图编辑", R.drawable.ic_undo);
        undoCollage.setOnClickListener(v -> undoCollageEdit());
        header.addView(undoCollage, new LinearLayout.LayoutParams(dp(42), dp(48)));
        addPhotos = iconButton("选图选项", R.drawable.ic_add);
        addPhotos.setOnClickListener(this::photoMenu);
        header.addView(addPhotos, new LinearLayout.LayoutParams(dp(44), dp(48)));
        export = button("保存", true, 14);
        export.setBackground(new android.graphics.drawable.InsetDrawable(
                ripple(colors.accent, colors.accent, 20), 0, dp(5), 0, dp(5)));
        export.setSingleLine();
        export.setPadding(dp(12), 0, dp(12), 0);
        export.setCompoundDrawablePadding(dp(5));
        export.setCompoundDrawables(icon(R.drawable.ic_save, colors.onAccent, 18), null, null, null);
        export.setOnClickListener(v -> {
            if (exportCancellation == null) {
                startExport();
            } else {
                exportCancellation.set(true);
                export.setEnabled(false);
                setExportStatus(collageMode ? "正在取消拼图…" : "正在取消，当前照片处理完后停止");
            }
        });
        LinearLayout.LayoutParams saveParams = new LinearLayout.LayoutParams(-2, dp(48));
        saveParams.leftMargin = dp(6);
        header.addView(export, saveParams);
        page.addView(header, spaced(dp(62), 0));

        FrameLayout previewPanel = new FrameLayout(this);
        previewPanel.setBackgroundColor(colors.viewfinder);
        emptyBackground = previewPanel;
        preview = new PreviewImage();
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setContentDescription("照片水印预览");
        preview.setOnClickListener(v -> { if (canPreview() && !collageMode) showPhotoDetails(); });
        previewPanel.addView(preview, new FrameLayout.LayoutParams(-1, -1));
        previewMessage = text("", 15, colors.onViewfinder);
        previewMessage.setGravity(Gravity.CENTER);
        previewMessage.setPadding(dp(12), 0, dp(12), 0);
        previewPanel.addView(previewMessage, new FrameLayout.LayoutParams(-1, -1));
        addEmptyCanvas(previewPanel);
        expandedOriginal = originalComparisonButton("原图");
        expandedOriginal.setVisibility(View.GONE);
        FrameLayout.LayoutParams expandedOriginalParams =
                new FrameLayout.LayoutParams(dp(60), dp(44), Gravity.BOTTOM | Gravity.END);
        expandedOriginalParams.setMargins(0, 0, dp(12), dp(12));
        previewPanel.addView(expandedOriginal, expandedOriginalParams);
        addSignatureUndoBar(previewPanel);
        LinearLayout.LayoutParams canvasParams = new LinearLayout.LayoutParams(-1, 0, 1);
        canvasParams.topMargin = dp(6);
        page.addView(previewPanel, canvasParams);

        navigation = row();
        navigation.setPadding(dp(18), 0, dp(8), 0);
        photoLabel = text("未选择照片", 14, colors.ink);
        photoLabel.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        photoLabel.setSingleLine();
        photoLabel.setEllipsize(TextUtils.TruncateAt.END);
        photoLabel.setCompoundDrawables(icon(R.drawable.ic_info, colors.ink, 19), null, null, null);
        photoLabel.setCompoundDrawablePadding(dp(8));
        photoLabel.setOnClickListener(v -> {
            if (!collageMode && (style == WatermarkRenderer.Style.STAMP || style == WatermarkRenderer.Style.CALENDAR)
                    && readWatermarkInfo != null) {
                editPhotoWatermarkInfo(currentPhotoUri(), readWatermarkInfo);
            } else showPhotoDetails();
        });
        photoLabel.setTooltipText("照片详情");
        navigation.addView(photoLabel, new LinearLayout.LayoutParams(0, dp(48), 1));
        expandFilm = filmButton(true);
        navigation.addView(expandFilm, new LinearLayout.LayoutParams(dp(88), dp(48)));
        originalButton = originalComparisonButton("原图");
        originalButton.setBackground(ripple(0, 0, 12));
        originalButton.setPadding(dp(7), 0, dp(7), 0);
        originalButton.setCompoundDrawablePadding(dp(6));
        originalButton.setCompoundDrawables(icon(R.drawable.ic_compare, colors.ink, 18), null, null, null);
        originalButton.setTextSize(13);
        navigation.addView(originalButton, new LinearLayout.LayoutParams(dp(72), dp(48)));
        View split = new View(this);
        split.setBackgroundColor(colors.border);
        navigation.addView(split, new LinearLayout.LayoutParams(dp(1), dp(16)));
        Button enlarge = iconButton("全屏预览", R.drawable.ic_expand);
        enlarge.setOnClickListener(v -> {
            if (preview.bitmap == null) return;
            dismissSignatureKeyboard();
            largePreview.show(preview.bitmap, preview.overlay);
            largePreview.setVisibility(View.VISIBLE);
            editorPage.setVisibility(View.INVISIBLE);
        });
        navigation.addView(enlarge, new LinearLayout.LayoutParams(dp(50), dp(48)));
        page.addView(navigation, spaced(dp(54), 0));

        filmRow = row();
        filmRow.setBackgroundColor(colors.canvas);
        thumbnailStrip = new ThumbnailStrip();
        filmRow.addView(thumbnailStrip, new LinearLayout.LayoutParams(0, dp(58), 1));
        filmCount = filmButton(false);
        filmRow.addView(filmCount, new LinearLayout.LayoutParams(dp(92), -1));
        page.addView(filmRow, spaced(dp(72), 0));

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setProgressTintList(ColorStateList.valueOf(colors.accent));
        progress.setVisibility(View.GONE);
        page.addView(progress, spaced(dp(3), 0));

        LinearLayout result = row();
        result.setPadding(dp(16), 0, dp(12), 0);
        exportStatus = text("", 12, colors.muted);
        exportStatus.setSingleLine();
        exportStatus.setEllipsize(TextUtils.TruncateAt.END);
        exportStatus.setOnClickListener(v -> showDetails("导出详情", exportStatus.getText()));
        exportStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        result.addView(exportStatus, new LinearLayout.LayoutParams(0, -2, 1));
        shareOutputs = button("分享", false, 14);
        shareOutputs.setContentDescription("分享成品");
        shareOutputs.setOnClickListener(v -> shareLastExport());
        result.addView(shareOutputs, new LinearLayout.LayoutParams(-2, dp(48)));
        retryFailures = button("失败明细", false, 13);
        retryFailures.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setTitle("导出失败的照片").setMessage(lastBatch.failureDetails())
                .setNegativeButton("关闭", null)
                .setPositiveButton("仅重试失败项", (dialog, which) -> startExport(lastBatch.retryInputs()))
                .show());
        result.addView(retryFailures, new LinearLayout.LayoutParams(-2, dp(48)));
        exportResultRow = result;
        page.addView(result, spaced(-2, 0));

        buildEditorDock(page, savedSignature);
        largePreview = new OverlayPreviewImage();
        largePreview.setBackgroundColor(colors.viewfinder);
        largePreview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        largePreview.setVisibility(View.GONE);
        largePreview.setContentDescription("轻触返回编辑");
        largePreview.setOnClickListener(v -> closeLargePreview());
        screen.addView(largePreview, new FrameLayout.LayoutParams(-1, -1));
        buildFontPicker();
        buildFullscreenTonePage();
        settingsPage = new SettingsPage(this, colors, toneMode,
                new ExportOptions(performance, resolution, format, jpegQuality, keepExif),
                device, qualityAuto, this::closeSettings, this::openAbout, this::changeToneMode,
                this::changeExportOptions, appearance, this::openAppearance, this::applyAppearance);
        settingsPage.setVisibility(View.GONE);
        screen.addView(settingsPage, new FrameLayout.LayoutParams(-1, -1));
        aboutPage = new AboutPage(this, colors, this::closeAbout);
        aboutPage.setVisibility(View.GONE);
        screen.addView(aboutPage, new FrameLayout.LayoutParams(-1, -1));
        folderBrowser = new FolderBrowserPage(this, colors, this::goBackInFolderBrowser,
                this::requestFolderRoot, this::requestMediaPermissionForBrowser,
                this::importFromFolderBrowser);
        folderBrowser.setVisibility(View.GONE);
        screen.addView(folderBrowser, new FrameLayout.LayoutParams(-1, -1));
        mountTonePanel();
        updateToneHistory();
        page.requestFocus();
    }

    private Drawable icon(int resource, int color, int size) {
        return EditorGlyph.icon(this, resource, color, dp(size));
    }

    private Button iconButton(String description, int resource) {
        Button button = chipButton("", 12);
        button.setPadding(0, 0, 0, 0);
        button.setBackground(ripple(0, 0, 20));
        button.setContentDescription(description);
        if (resource != 0) button.setCompoundDrawables(icon(resource, colors.ink, 22), null, null, null);
        button.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            int gap = Math.max(0, (r - l - dp(22)) / 2);
            if (v.getPaddingLeft() != gap) v.setPadding(gap, 0, 0, 0);
        });
        return button;
    }

    private Button filmButton(boolean expand) {
        Button button = chipButton("", 14);
        button.setBackground(ripple(0, 0, 10));
        button.setCompoundDrawables(null, null, icon(expand ? R.drawable.ic_up : R.drawable.ic_down,
                expand ? colors.accent : colors.muted, 16), null);
        button.setCompoundDrawablePadding(dp(3));
        button.setOnClickListener(v -> {
            filmCollapsed = !expand;
            updateToneLayout();
            if (expand) thumbnailStrip.revealSelected();
        });
        return button;
    }

    private RadioButton modeChoice(String title) {
        RadioButton choice = new RadioButton(this);
        choice.setId(View.generateViewId());
        choice.setButtonDrawable(null);
        choice.setText(title);
        choice.setTextSize(18);
        choice.setSingleLine();
        choice.setPadding(0, dp(6), 0, dp(7));
        choice.setGravity(Gravity.CENTER);
        choice.setTextColor(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{colors.ink, colors.muted}));
        choice.setBackground(ripple(0, 0, 12));
        choice.setOnCheckedChangeListener((button, checked) -> {
            button.setTypeface(checked ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
            button.setCompoundDrawablePadding(dp(4));
            GradientDrawable underline = shape(checked ? colors.accent : 0, 0, 2);
            underline.setBounds(0, 0, dp(20), dp(3));
            button.setCompoundDrawables(null, null, null, underline);
        });
        modePicker.addView(choice, new RadioGroup.LayoutParams(dp(60), -1));
        return choice;
    }

    private void closeLargePreview() {
        largePreview.setVisibility(View.GONE);
        largePreview.show(null, null);
        editorPage.setVisibility(View.VISIBLE);
    }

    private void updateAppearanceColors() {
        colors = appearance.palette();
        setTheme(colors.dark ? R.style.AppThemeDark : R.style.AppTheme);
    }

    @SuppressWarnings("deprecation")
    private void tintSystemBars() {
        getWindow().setStatusBarColor(colors.background);
        getWindow().setNavigationBarColor(colors.background);
        getWindow().setNavigationBarContrastEnforced(false);
        int mask = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility((decor.getSystemUiVisibility() & ~mask) | (colors.dark ? 0 : mask));
    }

    private void openAppearance() {
        new AppearanceDialog(this, appearance, preview.getDrawable(), this::applyAppearance);
    }

    private void applyAppearance(EditorAppearance next) {
        if (appearance.equals(next) || exportCancellation != null) return;
        String text = signature.getText().toString();
        String status = exportStatus.getText().toString();
        EditorTool tool = activeTool;
        EditorTool previousNonToneTool = lastNonToneTool;
        boolean expanded = toneExpanded;
        TonePanel.Navigation oldTonePage = tonePanel.navigation();
        Bitmap image = preview.bitmap;
        WatermarkRenderer.Overlay overlay = preview.overlay;
        CollageLayout layout = preview.layout;
        invalidatePreview();
        preview.removeCallbacks(developTask);
        thumbnailStrip.close();
        folderBrowser.close();

        appearance = next;
        EditorAppearance.Custom custom = next.custom();
        getPreferences(MODE_PRIVATE).edit().putString(APPEARANCE_KEY, next.preset().name())
                .putInt(APPEARANCE_BACKGROUND, custom.background()).putInt(APPEARANCE_ACCENT, custom.accent())
                .putInt(APPEARANCE_VIEWFINDER, custom.viewfinder()).apply();
        updateAppearanceColors();
        activeTool = null;
        toneExpanded = false;
        buildScreen(text);
        openTool(tool == EditorTool.FILTER && toneMode == TonePanelMode.FULLSCREEN ? previousNonToneTool : tool);
        lastNonToneTool = previousNonToneTool;
        tonePanel.restoreNavigation(oldTonePage);
        if (expanded) setToneExpanded(true);
        preview.show(image, overlay, layout);
        syncFullscreenPreview();
        updateSelectionControls();
        setExportStatus(status);
        schedulePreview(false, 0);
        if (developDirty) scheduleDevelop();
        editorPage.setVisibility(View.INVISIBLE);
        settingsPage.showFor(collageMode);
    }

    private void showDetails(String title, CharSequence details) {
        new AlertDialog.Builder(this).setTitle(title).setMessage(details)
                .setPositiveButton("关闭", null).show();
    }

    private void showPhotoDetails() {
        CharSequence details = photoCaption.isEmpty() ? photoLabel.getText()
                : photoDetails.isEmpty() ? photoCaption : photoCaption + "\n\n" + photoDetails;
        AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle("照片信息").setMessage(details)
                .setPositiveButton("关闭", null);
        PhotoWatermarkInfo read = readWatermarkInfo;
        if (!collageMode && read != null && !selected.isEmpty() && exportCancellation == null) {
            Uri uri = selected.get(photoIndex);
            dialog.setNeutralButton("编辑拍摄信息", (view, which) -> editPhotoWatermarkInfo(uri, read));
        }
        dialog.show();
    }

    private void editPhotoWatermarkInfo(Uri uri, PhotoWatermarkInfo read) {
        String[] labels = {"相机品牌", "相机型号", "焦距", "光圈", "快门", "ISO", "拍摄时间"};
        String[] hints = {"如 Nikon", "如 Z6 III", "如 100mm", "如 f/4", "如 1/125s", "如 ISO 100", "如 2008-05-01 14:30"};
        String[] original = read.fields();
        String[] values = photoWatermarkEdits.getOrDefault(uri, read).fields();
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(24), dp(8), dp(24), dp(8));
        form.setFocusableInTouchMode(true);
        form.addView(text("仅用于这张照片的水印文字", 13, colors.muted), spaced(-2, 0));
        EditText[] fields = new EditText[labels.length];
        for (int i = 0; i < labels.length; i++) {
            LinearLayout line = row();
            TextView label = text(labels[i], 14, colors.ink);
            label.setGravity(Gravity.CENTER_VERTICAL);
            line.addView(label, new LinearLayout.LayoutParams(dp(80), -1));
            EditText field = new EditText(this);
            field.setId(View.generateViewId());
            label.setLabelFor(field.getId());
            field.setSingleLine(true);
            field.setTextSize(16);
            field.setTextColor(colors.ink);
            field.setHintTextColor(colors.muted);
            field.setPadding(dp(10), 0, dp(10), 0);
            field.setBackground(shape(colors.surface, colors.border, 8));
            field.setHint(hints[i]);
            field.setText(values[i]);
            // 已读值按原样展示，长度限制只约束用户录入的水印文字。
            field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(Math.max(64, original[i].length()))});
            line.addView(field, new LinearLayout.LayoutParams(0, dp(44), 1));
            form.addView(line, spaced(-2, 6));
            fields[i] = field;
        }
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(colors.background);
        scroll.addView(form);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("编辑拍摄信息").setView(scroll)
                .setNeutralButton("恢复读取值", null)
                .setNegativeButton("取消", null)
                .setPositiveButton("应用", null).create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            for (int i = 0; i < fields.length; i++) values[i] = fields[i].getText().toString();
            PhotoWatermarkInfo edited = PhotoWatermarkInfo.fromFields(values);
            if (!values[6].isBlank() && edited.captured().isEmpty()) {
                fields[6].setError("请填写有效的日期，可带时分，如 2008-05-01 14:30");
                fields[6].requestFocus();
                return;
            }
            if (edited.equals(read)) photoWatermarkEdits.remove(uri);
            else photoWatermarkEdits.put(uri, edited);
            dialog.dismiss();
            schedulePreview(false, 0);
        }));
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                | WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        if (style == WatermarkRenderer.Style.STAMP || style == WatermarkRenderer.Style.CALENDAR) fields[6].requestFocus();
        else form.requestFocus();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(v -> {
            for (int i = 0; i < fields.length; i++) fields[i].setText(original[i]);
        });
    }

    private void addEmptyCanvas(FrameLayout previewPanel) {
        emptyCanvas = new LinearLayout(this);
        emptyCanvas.setOrientation(LinearLayout.VERTICAL);
        emptyCanvas.setGravity(Gravity.CENTER_HORIZONTAL);
        emptyIcon = new ImageView(this);
        emptyIcon.setImageResource(R.drawable.watermark_prints);
        emptyIcon.setScaleType(ImageView.ScaleType.FIT_CENTER);
        emptyIcon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        emptyCanvas.addView(emptyIcon, new LinearLayout.LayoutParams(-1, dp(350)));
        emptyTitle = text("", 25, colors.ink);
        emptyTitle.setTypeface(Typeface.DEFAULT_BOLD);
        emptyTitle.setGravity(Gravity.CENTER);
        emptyCanvas.addView(emptyTitle, spaced(-2, 22));
        emptyHint = text("", 14, colors.muted);
        emptyHint.setGravity(Gravity.CENTER);
        emptyCanvas.addView(emptyHint, spaced(-2, 9));

        Button gallery = button("从相册选择", true, 16);
        gallery.setContentDescription("从画布选择照片");
        gallery.setBackground(ripple(colors.accent, colors.accent, 28));
        gallery.setCompoundDrawables(icon(R.drawable.ic_add, colors.onAccent, 23), null, null, null);
        gallery.setCompoundDrawablePadding(dp(10));
        gallery.setPadding(dp(4), 0, dp(4), 0);
        gallery.setOnClickListener(v -> pickFromGallery(emptyRequest()));
        LinearLayout main = row();
        main.setGravity(Gravity.CENTER);
        main.setBackground(ripple(colors.accent, colors.accent, 28));
        main.setOnClickListener(v -> gallery.performClick());
        main.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        main.addView(gallery, new LinearLayout.LayoutParams(-2, -1));
        emptyCanvas.addView(main, spaced(dp(56), 66));

        LinearLayout sources = row();
        sources.setGravity(Gravity.CENTER);
        Button browse = sourceButton("照片浏览", R.drawable.ic_library);
        browse.setOnClickListener(v -> openFolderBrowser(emptyRequest(), null));
        sources.addView(browse, new LinearLayout.LayoutParams(0, -1, 1));
        View divider = new View(this);
        divider.setBackgroundColor(colors.border);
        sources.addView(divider, new LinearLayout.LayoutParams(dp(1), dp(18)));
        Button files = sourceButton("文件 / RAW", R.drawable.ic_folder);
        files.setOnClickListener(v -> pickFromFiles(true, emptyRequest()));
        sources.addView(files, new LinearLayout.LayoutParams(0, -1, 1.08f));
        View separator = new View(this);
        separator.setBackgroundColor(colors.border);
        sources.addView(separator, new LinearLayout.LayoutParams(dp(1), dp(18)));
        Button camera = sourceButton("有线相机", R.drawable.ic_camera);
        camera.setOnClickListener(v -> openCamera(emptyRequest()));
        sources.addView(camera, new LinearLayout.LayoutParams(0, -1, 1));
        emptyCanvas.addView(sources, spaced(dp(48), 22));
        previewPanel.addView(emptyCanvas, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER));
        previewPanel.addOnLayoutChangeListener((view, left, top, right, bottom, oldL, oldT, oldR, oldB) -> {
            if (right - left == oldR - oldL && bottom - top == oldB - oldT) return;
            int height = bottom - top;
            int inset = Math.max(dp(16), (right - left - dp(316)) / 2);
            main.setLayoutParams(insetParams(56, height < dp(505) ? 12 : 66, inset));
            int artHeight = Math.min(dp(350), height - dp(355));
            emptyIcon.setVisibility(artHeight < dp(110) ? View.GONE : View.VISIBLE);
            emptyIcon.getLayoutParams().height = Math.max(0, artHeight);
            emptyHint.setVisibility(height < dp(253) ? View.GONE : View.VISIBLE);
            emptyTitle.setVisibility(height < dp(210) ? View.GONE : View.VISIBLE);
            sources.setLayoutParams(insetParams(48, height < dp(240) ? 2 : 22,
                    Math.max(dp(4), (right - left - dp(360)) / 2)));
        });
    }

    private LinearLayout.LayoutParams insetParams(int height, int top, int inset) {
        LinearLayout.LayoutParams params = spaced(dp(height), top);
        params.leftMargin = params.rightMargin = inset;
        return params;
    }

    private Button sourceButton(String title, int drawable) {
        Button button = chipButton(title, 14);
        button.setBackground(ripple(0, 0, 12));
        button.setContentDescription(title);
        button.setCompoundDrawables(icon(drawable, colors.ink, 19), null, null, null);
        button.setCompoundDrawablePadding(dp(5));
        button.setPadding(dp(10), 0, dp(10), 0);
        button.setAutoSizeTextTypeUniformWithConfiguration(10, 14, 1, android.util.TypedValue.COMPLEX_UNIT_SP);
        return button;
    }

    private int emptyRequest() {
        return collageMode && selected.size() == 1 ? APPEND_PHOTOS : PICK_PHOTOS;
    }

    private void addSignature(LinearLayout panel, String savedSignature) {
        LinearLayout field = row();
        panel.addView(field, spaced(dp(42), 1));
        signature = new EditText(this);
        signature.setSingleLine();
        signature.setImeOptions(EditorInfo.IME_ACTION_DONE);
        signature.setTextSize(15);
        signature.setTextColor(colors.ink);
        signature.setHintTextColor(colors.muted);
        signature.setHint("签名（可选）");
        signature.setContentDescription("水印签名");
        signature.setFilters(new InputFilter[]{new InputFilter.LengthFilter(48)});
        signature.setPadding(dp(12), 0, dp(12), 0);
        signature.setBackground(shape(colors.canvas, colors.border, 10));
        signature.setCompoundDrawables(new EditorGlyph(EditorTool.TEXT, colors.muted, dp(16)), null, null, null);
        signature.setCompoundDrawablePadding(dp(8));
        signature.setText(savedSignature);
        signature.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                updateFontSamples();
                updateExportButton();
                schedulePreview(false);
            }
            @Override public void afterTextChanged(Editable text) {}
        });
        field.addView(signature, new LinearLayout.LayoutParams(0, -1, 1));
        signaturePresets = chipButton("签名款式  ›", 13);
        signaturePresets.setContentDescription("签名款式");
        signaturePresets.setOnClickListener(v -> {
            dismissSignatureKeyboard();
            clearSignatureUndo();
            SignaturePresets.open(this, colors, getPreferences(MODE_PRIVATE), currentSignaturePreset(),
                    style, this::applySignaturePreset);
        });
        LinearLayout.LayoutParams presetSize = new LinearLayout.LayoutParams(dp(88), -1);
        presetSize.leftMargin = dp(6);
        field.addView(signaturePresets, presetSize);
    }

    private void addSignatureUndoBar(FrameLayout panel) {
        signatureUndoBar = row();
        signatureUndoBar.setGravity(Gravity.CENTER_VERTICAL);
        signatureUndoBar.setPadding(dp(14), 0, dp(4), 0);
        signatureUndoBar.setBackground(shape(colors.surface, colors.border, 13));
        signatureUndoBar.setVisibility(View.GONE);
        TextView label = text("签名位置已调整", 13, colors.ink);
        label.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        signatureUndoBar.addView(label, new LinearLayout.LayoutParams(-2, -2));
        Button undo = chipButton("撤销", 13);
        undo.setTextColor(colors.accent);
        undo.setBackground(ripple(colors.selected, colors.border, 10));
        undo.setContentDescription("撤销签名拖动");
        undo.setOnClickListener(v -> {
            boolean restored = signatureUndo != null && signaturePlacement.undo(signatureUndo);
            clearSignatureUndo();
            if (restored) {
                refreshOverlayPosition();
                savePreferences();
            }
        });
        signatureUndoBar.addView(undo, new LinearLayout.LayoutParams(dp(58), dp(44)));
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(-2, dp(44),
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        params.bottomMargin = dp(8);
        panel.addView(signatureUndoBar, params);
    }

    private void offerSignatureUndo(SignaturePlacement.Change<Uri> change) {
        clearSignatureUndo();
        signatureUndo = change;
        signatureUndoBar.setVisibility(View.VISIBLE);
        AccessibilityManager manager = getSystemService(AccessibilityManager.class);
        int duration = manager.getRecommendedTimeoutMillis(4000,
                AccessibilityManager.FLAG_CONTENT_TEXT | AccessibilityManager.FLAG_CONTENT_CONTROLS);
        signatureUndoBar.postDelayed(hideSignatureUndo, duration);
    }

    private void clearSignatureUndo() {
        signatureUndo = null;
        signatureUndoBar.removeCallbacks(hideSignatureUndo);
        signatureUndoBar.setVisibility(View.GONE);
    }

    private SignaturePresets.Preset currentSignaturePreset() {
        return new SignaturePresets.Preset(signature.getText().toString(), currentSignatureLocation(),
                textScale, textOpacity, textContent, textFont, textInk);
    }

    private void openWatermarkPresets() {
        dismissSignatureKeyboard();
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        WatermarkPreset current = new WatermarkPreset(style, watermarkFrames.get(style.frame), darkFrame,
                dateOnly.isChecked(), cardOptions, currentSignaturePreset(), tone.snapshot());
        new WatermarkPresetDialog(this, colors, current, selected.size() > 1, this::applyWatermarkPreset);
    }

    private void applyWatermarkPreset(WatermarkPreset preset) {
        RawDevelop before = currentDevelop();
        tone.restore(preset.tone());
        toneHistory.record();
        updateToneHistory();
        if (!before.equals(currentDevelop())) invalidateDevelopCache();

        style = preset.style();
        if (preset.frame() != null) watermarkFrames.put(style.frame, preset.frame());
        if (style.isParameterCard()) {
            cardStyle = style;
            cardOptions = preset.card();
            updateTextOption(cardVariant, "版式", "参数卡版式", cardStyle.label);
        }
        if (style.group() == WatermarkRenderer.Style.TEXT) overlayStyle = style;
        if (style == WatermarkRenderer.Style.BORDER) darkFrameOption.setChecked(preset.darkFrame());
        if (style == WatermarkRenderer.Style.STAMP) dateOnly.setChecked(preset.dateOnly());
        // 组合方案改变整批的共同位置，逐张指定的例外继续生效。
        signaturePlacement.set(null, preset.text().location());
        restoreSignatureText(preset.text());
        updateSelectionControls();
        revealActiveCard();
        savePreferences();
        schedulePreview(false, 0);
    }

    private void applySignaturePreset(SignaturePresets.Preset preset) {
        signaturePlacement.set(currentPhotoUri(), preset.location());
        restoreSignatureText(preset);
        updateTextPositions();
        updateFontSamples();
        savePreferences();
        schedulePreview(false);
    }

    private void restoreSignatureText(SignaturePresets.Preset preset) {
        textFont = preset.font();
        textInk = preset.ink();
        textContent = preset.content();
        textScale = preset.scale();
        textOpacity = preset.opacity();
        textSizeSlider.setProgress(textScale - 50);
        opacitySlider.setProgress(textOpacity);
        updateTextOption(textInkPicker, "颜色", "文字颜色", textInk.label);
        updateTextOption(textContentPicker, "内容", "文字内容", textContent.label);
        signature.setText(preset.signature());
    }

    private void addTextOptions(LinearLayout panel) {
        textOptions = new LinearLayout(this);
        textOptions.setOrientation(LinearLayout.VERTICAL);
        panel.addView(textOptions, spaced(-2, 2));
        LinearLayout tabs = row();
        textPagesHost = new FrameLayout(this);
        textOptions.addView(tabs, spaced(dp(48), 6));
        View divider = new View(this);
        divider.setBackgroundColor(colors.border);
        textOptions.addView(divider, spaced(dp(1), 0));
        textOptions.addView(textPagesHost, spaced(-2, 8));
        for (TextTab tab : TextTab.values()) {
            Button button = chipButton(tab.label, 14);
            button.setBackground(ripple(colors.surface, colors.surface, 8));
            button.setOnClickListener(v -> {
                dismissSignatureKeyboard();
                showTextTab(tab);
                toolScroll.scrollTo(0, 0);
            });
            textTabs.put(tab, button);
            tabs.addView(button, new LinearLayout.LayoutParams(0, -1, 1));
            View page = switch (tab) {
                case POSITION -> textPositionPage();
                case FONT -> textFontPage();
                case APPEARANCE -> textAppearancePage();
            };
            textPages.put(tab, page);
            textPagesHost.addView(page, new FrameLayout.LayoutParams(-1, -2));
        }
        tabs.addView(overlayVariant, new LinearLayout.LayoutParams(dp(108), dp(40)));
        showTextTab(textTab);
        updateTextPositions();
    }

    private void showTextTab(TextTab tab) {
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        textTab = tab;
        textTabs.forEach((key, button) -> {
            button.setSelected(key == tab);
            GradientDrawable underline = new GradientDrawable();
            underline.setColor(key == tab ? colors.accent : colors.surface);
            underline.setCornerRadius(dp(1));
            underline.setBounds(0, 0, dp(26), dp(2));
            button.setCompoundDrawables(null, null, null, underline);
            button.setCompoundDrawablePadding(dp(4));
        });
        textPages.forEach((key, view) -> view.setVisibility(key == tab ? View.VISIBLE : View.GONE));
        if (tab == TextTab.FONT) updateFontSamples();
        toolScroll.requestLayout();
        preview.invalidate();
    }

    private View textPositionPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        signatureScope = row();
        followBatchPosition = signatureScopeButton("跟随整批", false);
        onlyPhotoPosition = signatureScopeButton("仅此照片", true);
        signatureScope.addView(followBatchPosition, new LinearLayout.LayoutParams(0, -1, 1));
        LinearLayout.LayoutParams onlySize = new LinearLayout.LayoutParams(0, -1, 1);
        onlySize.leftMargin = dp(4);
        signatureScope.addView(onlyPhotoPosition, onlySize);
        LinearLayout.LayoutParams scopeSize = spaced(dp(42), 0);
        scopeSize.bottomMargin = dp(6);
        page.addView(signatureScope, scopeSize);
        LinearLayout positions = row();
        positions.setGravity(Gravity.TOP);
        page.addView(positions, spaced(-2, 0));
        LinearLayout grid = new LinearLayout(this);
        grid.setLayoutDirection(View.LAYOUT_DIRECTION_LTR);
        grid.setOrientation(LinearLayout.VERTICAL);
        positions.addView(grid, new LinearLayout.LayoutParams(0, -2, 1));
        for (int y = 0; y < 3; y++) {
            LinearLayout line = row();
            grid.addView(line, spaced(dp(38), y == 0 ? 0 : 4));
            for (int x = 0; x < 3; x++) {
                WatermarkText.Position position = WatermarkText.Position.values()[y * 3 + x];
                Button button = textPositionButton(position, "━", 14);
                button.setIncludeFontPadding(false);
                button.setPadding(dp(7), dp(1), dp(7), dp(1));
                int horizontal = x == 0 ? Gravity.START : x == 1 ? Gravity.CENTER_HORIZONTAL : Gravity.END;
                int vertical = y == 0 ? Gravity.TOP : y == 1 ? Gravity.CENTER_VERTICAL : Gravity.BOTTOM;
                button.setGravity(horizontal | vertical);
                LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(0, -1, 1);
                size.rightMargin = x == 2 ? 0 : dp(4);
                line.addView(button, size);
            }
        }
        LinearLayout freeDrag = new LinearLayout(this);
        freeDrag.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams dragSize = new LinearLayout.LayoutParams(0, -2, 1.12f);
        dragSize.leftMargin = dp(16);
        positions.addView(freeDrag, dragSize);
        frameBottomPosition = chipButton("边框底部", 14);
        frameBottomPosition.setBackground(chipBackground(8, true));
        frameBottomPosition.setContentDescription("文字位置：边框底部");
        frameBottomPosition.setOnClickListener(v -> setSignatureLocation(currentSignatureLocation().inFooter()));
        LinearLayout.LayoutParams footerSize = spaced(dp(44), 0);
        footerSize.bottomMargin = dp(4);
        freeDrag.addView(frameBottomPosition, footerSize);
        positionName = text("", 14, colors.ink);
        positionName.setGravity(Gravity.CENTER);
        freeDrag.addView(positionName, spaced(dp(44), 0));
        freeDrag.addView(textPositionButton(WatermarkText.Position.CUSTOM, "自定义位置", 14), spaced(dp(44), 4));
        signatureDragHint = text("拖动照片上的签名", 13, colors.muted);
        signatureDragHint.setGravity(Gravity.CENTER);
        freeDrag.addView(signatureDragHint, spaced(-2, 10));
        return page;
    }

    private Button signatureScopeButton(String title, boolean local) {
        Button button = chipButton(title, 13);
        button.setBackground(chipBackground(10, true));
        button.setOnClickListener(v -> {
            Uri photo = currentPhotoUri();
            if (photo == null) return;
            dismissSignatureKeyboard();
            preview.cancelSignatureDrag();
            clearSignatureUndo();
            var previous = currentSignatureLocation();
            if (local) signaturePlacement.onlyPhoto(photo);
            else signaturePlacement.followBatch(photo);
            updateSignatureLocation(previous);
        });
        return button;
    }

    private Button textPositionButton(WatermarkText.Position position, String title, int size) {
        Button button = chipButton(title, size);
        button.setBackground(chipBackground(8, true));
        button.setContentDescription("文字位置：" + position.label);
        button.setOnClickListener(v -> {
            var location = currentSignatureLocation().at(position);
            setSignatureLocation(style.hasTextFooter() ? location.onPhoto() : location);
        });
        textPositions.put(position, button);
        return button;
    }

    private void setSignatureLocation(SignaturePlacement.Location location) {
        dismissSignatureKeyboard();
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        var previous = currentSignatureLocation();
        signaturePlacement.set(currentPhotoUri(), location);
        updateSignatureLocation(previous);
        savePreferences();
    }

    private void updateSignatureLocation(SignaturePlacement.Location previous) {
        updateTextPositions();
        refreshOverlayPosition();
        if (style.hasTextFooter() && previous.onPhotoWithFrame() != currentSignatureLocation().onPhotoWithFrame()) {
            schedulePreview(false, 0);
        }
    }

    private void updateTextPositions() {
        Uri photo = currentPhotoUri();
        boolean local = signaturePlacement.isLocal(photo);
        signatureScope.setVisibility(selected.size() > 1 || local ? View.VISIBLE : View.GONE);
        followBatchPosition.setSelected(!local);
        onlyPhotoPosition.setSelected(local);
        var location = signaturePlacement.forPhoto(photo);
        boolean framed = style.hasTextFooter();
        boolean footer = framed && !location.onPhotoWithFrame();
        String placement = style.framePosition();
        frameBottomPosition.setText(placement);
        frameBottomPosition.setContentDescription("文字位置：" + placement);
        frameBottomPosition.setVisibility(framed ? View.VISIBLE : View.GONE);
        frameBottomPosition.setSelected(footer);
        positionName.setVisibility(framed || location.position() == WatermarkText.Position.CUSTOM ? View.GONE : View.VISIBLE);
        positionName.setText(location.position().label);
        signatureDragHint.setVisibility(!footer && location.position() == WatermarkText.Position.CUSTOM ? View.VISIBLE : View.GONE);
        textPositions.forEach((position, button) -> button.setSelected(!footer && position == location.position()));
    }

    private View textFontPage() {
        LinearLayout entry = row();
        entry.setBackground(ripple(colors.surface, colors.surface, 10));
        entry.setPadding(dp(10), dp(5), dp(10), dp(5));
        entry.setContentDescription("选择字体");
        LinearLayout summary = new LinearLayout(this);
        summary.setOrientation(LinearLayout.VERTICAL);
        fontSample = text("", 19, colors.ink);
        fontSample.setSingleLine();
        fontSample.setEllipsize(TextUtils.TruncateAt.END);
        fontSample.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        summary.addView(fontSample, new LinearLayout.LayoutParams(-2, -2));
        fontName = text("", 11, colors.muted);
        fontName.setSingleLine();
        fontName.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        summary.addView(fontName, spaced(-2, 1));
        entry.addView(summary, new LinearLayout.LayoutParams(0, -2, 1));
        TextView more = text("全部字体 ›", 13, colors.muted);
        more.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams moreSize = new LinearLayout.LayoutParams(-2, -2);
        moreSize.leftMargin = dp(10);
        entry.addView(more, moreSize);
        entry.setOnClickListener(v -> openFontPicker());
        return entry;
    }

    /** 从底部弹出的字体选择面板：盖住取景器下半部到工具栏之间，底部工具栏保持可见。 */
    private void buildFontPicker() {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable background = new GradientDrawable();
        background.setColor(colors.surface);
        background.setCornerRadii(new float[]{dp(16), dp(16), dp(16), dp(16), 0, 0, 0, 0});
        panel.setBackground(background);
        View handle = new View(this);
        GradientDrawable bar = new GradientDrawable();
        bar.setColor(colors.border);
        bar.setCornerRadius(dp(2));
        handle.setBackground(bar);
        LinearLayout.LayoutParams handleSize = new LinearLayout.LayoutParams(dp(36), dp(4));
        handleSize.topMargin = dp(8);
        handleSize.gravity = Gravity.CENTER_HORIZONTAL;
        panel.addView(handle, handleSize);

        FrameLayout title = new FrameLayout(this);
        TextView back = text("‹", 22, colors.ink);
        back.setGravity(Gravity.CENTER);
        back.setBackground(ripple(colors.surface, colors.surface, 22));
        back.setContentDescription("返回");
        back.setOnClickListener(v -> closeFontPicker());
        title.addView(back, new FrameLayout.LayoutParams(dp(44), dp(44),
                Gravity.START | Gravity.CENTER_VERTICAL));
        TextView heading = text("选择字体", 17, colors.ink);
        heading.setTypeface(Typeface.DEFAULT_BOLD);
        heading.setGravity(Gravity.CENTER);
        heading.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        title.addView(heading, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));
        TextView count = text(WatermarkText.Font.picker().size() + " 款", 13, colors.muted);
        count.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        FrameLayout.LayoutParams countSize = new FrameLayout.LayoutParams(-2, -2,
                Gravity.END | Gravity.CENTER_VERTICAL);
        countSize.rightMargin = dp(16);
        title.addView(count, countSize);
        panel.addView(title, new LinearLayout.LayoutParams(-1, dp(48)));
        View divider = new View(this);
        divider.setBackgroundColor(colors.border);
        panel.addView(divider, new LinearLayout.LayoutParams(-1, dp(1)));

        ScrollView scroll = new ScrollView(this);
        scroll.setVerticalScrollBarEnabled(false);
        LinearLayout list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        list.setPadding(dp(16), dp(2), dp(16), dp(12));
        scroll.addView(list, new ScrollView.LayoutParams(-1, -2));
        WatermarkText.Font.Group group = null;
        for (WatermarkText.Font font : WatermarkText.Font.picker()) {
            if (font.group != group) {
                group = font.group;
                TextView header = text(group.label, 13, colors.muted);
                header.setTypeface(Typeface.DEFAULT_BOLD);
                list.addView(header, spaced(-2, 8));
            }
            list.addView(fontRow(font), spaced(dp(50), 4));
        }
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));

        fontPicker = panel;
        fontPicker.setVisibility(View.GONE);
        screen.addView(fontPicker, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));
        // 页面高度变化（比如键盘弹出）时，面板跟着重新对齐取景器和工具栏。
        editorPage.addOnLayoutChangeListener((view, left, top, right, bottom,
                oldLeft, oldTop, oldRight, oldBottom) -> layoutFontPicker());
    }

    private LinearLayout fontRow(WatermarkText.Font font) {
        LinearLayout fontRow = row();
        fontRow.setBackground(chipBackground(11, true));
        fontRow.setPadding(dp(12), 0, dp(10), 0);
        fontRow.setFocusable(true);
        fontRow.setContentDescription("字体：" + font.label);
        TextView sample = text("", 24, colors.ink);
        sample.setSingleLine();
        sample.setEllipsize(TextUtils.TruncateAt.END);
        sample.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        fontRow.addView(sample, new LinearLayout.LayoutParams(0, -2, 1));
        TextView label = text(font.label, 13, colors.muted);
        label.setSingleLine();
        label.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        fontRow.addView(label, new LinearLayout.LayoutParams(-2, -2));
        View dot = new View(this);
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setColor(colors.accent);
        dot.setBackground(circle);
        dot.setVisibility(View.GONE);
        LinearLayout.LayoutParams dotSize = new LinearLayout.LayoutParams(dp(7), dp(7));
        dotSize.leftMargin = dp(9);
        fontRow.addView(dot, dotSize);
        fontRow.setOnClickListener(v -> {
            textFont = font;
            closeFontPicker();
            updateFontSamples();
            schedulePreview(false, 0);
            savePreferences();
        });
        fontPickerSamples.put(font, sample);
        fontPickerNames.put(font, label);
        fontPickerDots.put(font, dot);
        return fontRow;
    }

    private void openFontPicker() {
        if (fontPickerOpen() || exportCancellation != null) return;
        dismissSignatureKeyboard();
        fontPicker.setVisibility(View.VISIBLE);
        layoutFontPicker();
    }

    private void closeFontPicker() {
        if (fontPicker != null && fontPicker.getVisibility() != View.GONE) {
            fontPicker.setVisibility(View.GONE);
        }
    }

    private boolean fontPickerOpen() {
        return fontPicker != null && fontPicker.getVisibility() == View.VISIBLE;
    }

    // 面板底边贴住工具栏上沿，顶边到取景器中线，高度和边距都按当前布局换算。
    private void layoutFontPicker() {
        if (!fontPickerOpen() || editorPage.getHeight() == 0) return;
        View canvas = (View) preview.getParent();
        int top = canvas.getTop() + canvas.getHeight() / 2;
        int dockTop = editorDock.getTop();
        FrameLayout.LayoutParams size = (FrameLayout.LayoutParams) fontPicker.getLayoutParams();
        int height = dockTop - top;
        int margin = editorPage.getHeight() - dockTop;
        if (size.height != height || size.bottomMargin != margin) {
            size.height = height;
            size.bottomMargin = margin;
            fontPicker.setLayoutParams(size);
        }
    }

    private void updateFontSamples() {
        if (textTab != TextTab.FONT || textOptions == null || textOptions.getVisibility() != View.VISIBLE) return;
        String sample = signature.getText().toString().trim();
        fontSample.setTypeface(renderer.textTypeface(textFont, style));
        fontSample.setText(sample.isEmpty() ? textFont.pickerSample(sample) : sample);
        fontName.setText(textFont.label);
        for (Map.Entry<WatermarkText.Font, TextView> entry : fontPickerSamples.entrySet()) {
            WatermarkText.Font font = entry.getKey();
            TextView view = entry.getValue();
            view.setTypeface(renderer.textTypeface(font, style));
            boolean selected = font == textFont;
            view.setText(font.pickerSample(sample));
            ((View) view.getParent()).setSelected(selected);
            fontPickerNames.get(font).setTextColor(selected ? colors.accent : colors.muted);
            fontPickerDots.get(font).setVisibility(selected ? View.VISIBLE : View.GONE);
        }
    }

    private View textAppearancePage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        LinearLayout choices = row();
        page.addView(choices, spaced(dp(38), 0));
        textInkPicker = textOption("颜色", "文字颜色", WatermarkText.Ink.values(),
                () -> textInk, option -> option.label, option -> textInk = option);
        textContentPicker = textOption("内容", "文字内容", WatermarkText.Content.values(),
                () -> textContent, option -> option.label, option -> textContent = option);
        choices.addView(textInkPicker, new LinearLayout.LayoutParams(0, -1, 1));
        LinearLayout.LayoutParams contentSize = new LinearLayout.LayoutParams(0, -1, 1);
        contentSize.leftMargin = dp(6);
        choices.addView(textContentPicker, contentSize);
        textSizeSlider = addTextSlider(page, "字号", "文字大小", 110, textScale - 50, 50, value -> textScale = value);
        opacitySlider = addTextSlider(page, "不透明度", "文字不透明度", 100, textOpacity, 0, value -> textOpacity = value);
        return page;
    }

    private <T extends Enum<T>> Button textOption(String label, String description, T[] values, Supplier<T> selected,
                                                  Function<T, String> labels, Consumer<T> onSelect) {
        Button button = chipButton("", 12);
        button.setBackground(chipBackground(8, true));
        button.setPadding(dp(6), 0, dp(6), 0);
        button.setEllipsize(TextUtils.TruncateAt.END);
        String[] titles = Arrays.stream(values).map(labels).toArray(String[]::new);
        updateTextOption(button, label, description, labels.apply(selected.get()));
        button.setOnClickListener(v -> {
            dismissSignatureKeyboard();
            new AlertDialog.Builder(this).setTitle(description)
                    .setSingleChoiceItems(titles, Arrays.asList(values).indexOf(selected.get()), (dialog, index) -> {
                        onSelect.accept(values[index]);
                        updateTextOption(button, label, description, titles[index]);
                        schedulePreview(false);
                        dialog.dismiss();
                    }).setNegativeButton("取消", null).show();
        });
        return button;
    }

    private void updateTextOption(Button button, String label, String description, String choice) {
        button.setText(getString(R.string.watermark_option_value, label, choice));
        button.setContentDescription(description + "：" + choice);
    }

    private SeekBar addTextSlider(LinearLayout parent, String label, String description, int max,
                                  int progress, int offset, IntConsumer onChange) {
        LinearLayout line = row();
        boolean frame = parent.getTag() == EditorTool.FRAME;
        parent.addView(line, spaced(dp(frame ? 51 : 44), 0));
        line.addView(text(label, 14, colors.ink), new LinearLayout.LayoutParams(dp(76), -2));
        TextView valueText = text(getString(R.string.watermark_percentage_value, progress + offset), 12, colors.muted);
        valueText.setGravity(Gravity.CENTER);
        valueText.setTextSize(14);
        valueText.setTextColor(colors.accent);
        valueText.setBackground(shape(colors.selected, colors.selected, 8));
        SeekBar slider = new SeekBar(this);
        slider.setContentDescription(description);
        slider.setMax(max);
        slider.setProgress(progress);
        slider.setProgressTintList(ColorStateList.valueOf(colors.accent));
        slider.setThumbTintList(ColorStateList.valueOf(colors.accent));
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar bar, int value, boolean fromUser) {
                valueText.setText(getString(R.string.watermark_percentage_value, value + offset));
                if (fromUser) {
                    onChange.accept(value + offset);
                    schedulePreview(false);
                }
            }
            @Override public void onStartTrackingTouch(SeekBar bar) {}
            @Override public void onStopTrackingTouch(SeekBar bar) {}
        });
        line.addView(slider, new LinearLayout.LayoutParams(0, -1, 1));
        line.addView(valueText, new LinearLayout.LayoutParams(dp(54), dp(32)));
        return slider;
    }

    private void buildEditorDock(LinearLayout page, String savedSignature) {
        toolScroll = new ToolPanelScroll();
        toolScroll.setClipToPadding(false);
        toolScroll.setBackgroundColor(colors.surface);
        LinearLayout panels = new LinearLayout(this);
        panels.setOrientation(LinearLayout.VERTICAL);
        dockPanels = panels;
        panels.setPadding(dp(16), dp(7), dp(16), dp(4));
        toolScroll.addView(panels, new ScrollView.LayoutParams(-1, -2));
        page.addView(toolScroll, spaced(-2, 0));
        page.addOnLayoutChangeListener((view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            int height = Math.round((bottom - top) / getResources().getDisplayMetrics().density);
            toolScroll.setViewportHeight(height);
        });

        addWatermarkOptions(panels, savedSignature);
        addCollageOptions(panels);
        addToneOptions(panels);

        LinearLayout dock = row();
        dock.setPadding(dp(4), dp(5), dp(4), dp(5));
        dock.setBackgroundColor(colors.background);
        HorizontalScrollView tools = horizontalStrip();
        tools.setFillViewport(true);
        toolBar = row();
        tools.addView(toolBar, new HorizontalScrollView.LayoutParams(-2, -1));
        dock.addView(tools, new LinearLayout.LayoutParams(0, -1, 1));
        for (EditorTool tool : EditorTool.values()) {
            if (tool == EditorTool.EXPORT) continue;
            Button tab = chipButton(tool.label, 13);
            tab.setContentDescription(tool.label + "工具");
            tab.setCompoundDrawablePadding(dp(4));
            tab.setBackground(ripple(0, 0, 12));
            tab.setTextColor(new ColorStateList(new int[][]{new int[]{android.R.attr.state_selected}, new int[]{}},
                    new int[]{colors.accent, colors.muted}));
            tab.setCompoundDrawables(null, new EditorGlyph(tool, colors.muted, dp(23)), null, null);
            if (tool == EditorTool.PRESETS) {
                tab.setContentDescription("组合方案");
                tab.setOnClickListener(v -> openWatermarkPresets());
            } else {
                tab.setOnClickListener(v -> openTool(tool));
            }
            toolButtons.put(tool, tab);
        }
        editorDock = dock;
        page.addView(editorDock, spaced(dp(70), 0));
        openTool(EditorTool.defaultFor(collageMode));
    }

    private LinearLayout toolPanel(LinearLayout panels, EditorTool tool) {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setTag(tool);
        panels.addView(panel, spaced(-2, 0));
        toolPanels.put(tool, panel);
        return panel;
    }

    private void openTool(EditorTool requested) {
        EditorTool tool = requested.inMode(collageMode);
        if (tool != EditorTool.TEXT && activeTool == EditorTool.TEXT) {
            preview.cancelSignatureDrag();
            clearSignatureUndo();
        }
        if (tool == EditorTool.FILTER && toneMode == TonePanelMode.FULLSCREEN) {

            openFullscreenTone();
            return;
        }
        boolean changed = activeTool != tool;
        if (changed && originalPreview) setOriginalPreview(false);
        if (changed) {
            if (activeTool == EditorTool.TEXT) dismissSignatureKeyboard();
            closeFontPicker();
            if (activeTool == EditorTool.FILTER) {
                toneExpanded = false;
                setOriginalPreview(false);
            }
            activeTool = tool;
            if (tool != EditorTool.FILTER) lastNonToneTool = tool;
            toolScroll.scrollTo(0, 0);
        }
        updateDock();
        updateToneLayout();
        preview.invalidate();
        if (changed) {
            revealActiveCard();
        }
    }

    private void updateDock() {
        boolean editing = exportCancellation == null;
        if (!Boolean.valueOf(collageMode).equals(toolBar.getTag())) {
            toolBar.removeAllViews();
            for (EditorTool tool : EditorTool.forMode(collageMode)) {
                if (tool != EditorTool.EXPORT) {
                    toolBar.addView(toolButtons.get(tool), new LinearLayout.LayoutParams(dp(48), -1, 1));
                }
            }
            toolBar.setTag(collageMode);
        }
        for (Map.Entry<EditorTool, Button> entry : toolButtons.entrySet()) {
            Button tab = entry.getValue();
            boolean selectedTool = entry.getKey() == activeTool;
            if (tab.isSelected() != selectedTool) {
                tab.setSelected(selectedTool);
                int ink = selectedTool ? colors.accent : colors.muted;
                tab.setCompoundDrawables(null, new EditorGlyph(entry.getKey(), ink, dp(23)), null, null);
            }
            tab.setEnabled(editing);
        }
        for (Map.Entry<EditorTool, LinearLayout> entry : toolPanels.entrySet()) {
            entry.getValue().setVisibility(entry.getKey() == activeTool ? View.VISIBLE : View.GONE);
        }
    }

    private void revealActiveCard() {
        boolean showingStyle = activeTool == EditorTool.STYLE;
        if (!showingStyle && activeTool != EditorTool.LAYOUT) {
            return;
        }
        HorizontalScrollView strip = showingStyle ? styleStrip : templateStrip;
        View card = showingStyle ? styleCards.getOrDefault(style.group(), moreStyles) : templateCards.get(collageTemplate);
        strip.post(() -> {
            if (!strip.isShown() || !card.isSelected() || strip.getWidth() == 0) {
                return;
            }
            int start = strip.getScrollX();
            if (card.getLeft() < start || card.getRight() > start + strip.getWidth()) {
                int centered = card.getLeft() + (card.getWidth() - strip.getWidth()) / 2;
                strip.smoothScrollTo(Math.max(0, centered), 0);
            }
        });
    }

    private Button styleButton(WatermarkRenderer.Style option, boolean library) {
        String label = option == null ? "更多" : option.shortLabel();
        Button card = chipButton(label, library ? 14 : 13);
        card.setPadding(dp(2), 0, dp(2), 0);
        card.setBackground(ripple(0, 0, 10));
        card.setTextColor(new ColorStateList(new int[][]{new int[]{android.R.attr.state_selected}, new int[]{}},
                new int[]{colors.accent, colors.muted}));
        int width = getResources().getConfiguration().screenWidthDp;
        int tile = library ? Math.min(122, (width - 30) / 3 - 4) : Math.min(72, (width - 20) / 5 - 4);
        WatermarkStyleGlyph glyph = new WatermarkStyleGlyph(colors.accent, dp(Math.max(50, tile)));
        card.setCompoundDrawables(null, glyph, null, null);
        card.setCompoundDrawablePadding(dp(5));
        if (option != null) {
            card.setContentDescription("水印样式：" + (option == WatermarkRenderer.Style.STRIP ? "底部参数条"
                    : option == WatermarkRenderer.Style.BORDER ? "纯色边框" : label));
            glyph.update(styleForGroup(option), darkFrame, style.group() == option, styleTile);
            card.setOnClickListener(v -> chooseStyle(option));
        }
        return card;
    }

    private void chooseStyle(WatermarkRenderer.Style option) {
        style = styleForGroup(option);
        updateSelectionControls();
        revealActiveCard();
        schedulePreview(false, 0);
    }

    private void buildStyleStrip() {
        styleStrip.removeAllViews();
        styleCards.clear();
        LinearLayout cards = row();
        for (WatermarkRenderer.Style option : homeStyles) {
            Button card = styleButton(option, false);
            cards.addView(card, new LinearLayout.LayoutParams(dp(56), dp(101), 1));
            styleCards.put(option, card);
        }
        moreStyles = styleButton(null, false);
        moreStyles.setContentDescription("更多水印样式");
        moreStyles.setOnClickListener(v -> new StyleLibrary(this, colors, homeStyles, style.group(),
                option -> styleButton(option, true), this::chooseStyle, saved -> {
                    homeStyles = saved;
                    getPreferences(MODE_PRIVATE).edit().putString("home_styles", HomeStyles.save(saved)).apply();
                    buildStyleStrip();
                    updateSelectionControls();
                }));
        cards.addView(moreStyles, new LinearLayout.LayoutParams(dp(56), dp(101), 1));
        styleStrip.addView(cards, new HorizontalScrollView.LayoutParams(-2, -1));
    }

    private void addWatermarkOptions(LinearLayout panels, String savedSignature) {
        LinearLayout stylePanel = toolPanel(panels, EditorTool.STYLE);
        styleStrip = horizontalStrip();
        styleStrip.setFillViewport(true);
        styleStrip.addOnLayoutChangeListener((v, l, t, r, b, oldL, oldT, oldR, oldB) -> revealActiveCard());
        buildStyleStrip();
        stylePanel.addView(styleStrip, spaced(dp(101), 0));

        LinearLayout framePanel = toolPanel(panels, EditorTool.FRAME);
        LinearLayout heading = row();
        frameTitle = text("", 16, colors.ink);
        frameTitle.setTypeface(Typeface.DEFAULT_BOLD);
        heading.addView(frameTitle, new LinearLayout.LayoutParams(0, -2, 1));
        frameReset = chipButton("重置", 13);
        frameReset.setCompoundDrawables(icon(R.drawable.ic_restore, colors.muted, 16), null, null, null);
        frameReset.setCompoundDrawablePadding(dp(5));
        frameReset.setContentDescription("重置当前边框尺寸");
        frameReset.setOnClickListener(v -> {
            watermarkFrames.put(style.frame, WatermarkFrame.defaults(style.frame));
            updateSelectionControls();
            schedulePreview(false, 0);
        });
        heading.addView(frameReset, new LinearLayout.LayoutParams(dp(64), -1));
        framePanel.addView(heading, spaced(dp(48), 0));
        View divider = new View(this);
        divider.setBackgroundColor(colors.border);
        framePanel.addView(divider, spaced(dp(1), 4));
        frameWidthSlider = addTextSlider(framePanel, "边框宽度", "边框宽度", WatermarkFrame.MAX_WIDTH, 0, 0,
                value -> changeFrame(value, null));
        footerHeightSlider = addTextSlider(framePanel, "底栏高度", "底栏高度",
                WatermarkFrame.MAX_FOOTER - WatermarkFrame.MIN_FOOTER, 0, WatermarkFrame.MIN_FOOTER,
                value -> changeFrame(null, value));
        LinearLayout cardActions = row();
        cardVariant = textOption("版式", "参数卡版式", CARD_STYLES, () -> cardStyle, option -> option.label,
                option -> {
                    style = cardStyle = option;
                    updateSelectionControls();
                });
        cardActions.addView(cardVariant, new LinearLayout.LayoutParams(0, -1, 1));
        cardTemplates = button("水印模板", false, 13);
        cardTemplates.setOnClickListener(v -> CardTemplateEditor.open(this, getPreferences(MODE_PRIVATE),
                cardOptions, signature.getText().toString(), (options, text) -> {
                    cardOptions = options;
                    signature.setText(text);
                    savePreferences();
                    schedulePreview(false, 0);
                }));
        LinearLayout.LayoutParams templateButtonSize = new LinearLayout.LayoutParams(0, -1, 1);
        templateButtonSize.setMarginStart(dp(6));
        cardActions.addView(cardTemplates, templateButtonSize);
        framePanel.addView(cardActions, spaced(dp(42), 4));

        LinearLayout textPanel = toolPanel(panels, EditorTool.TEXT);
        overlayVariant = textOption("无边框", "无边框水印", OVERLAY_STYLES, () -> overlayStyle,
                MainActivity::overlayLabel, option -> {
                    style = overlayStyle = option;
                    updateSelectionControls();
                });
        frameOverlay = textOption("水印", "照片内水印", OVERLAY_STYLES, () -> overlayStyle,
                MainActivity::overlayLabel, option -> {
                    style = overlayStyle = option;
                    updateSelectionControls();
                });
        framePanel.addView(frameOverlay, spaced(dp(48), 12));
        stampDate = button("编辑拍摄时间", false, 14);
        stampDate.setOnClickListener(v -> {
            if (readWatermarkInfo != null) editPhotoWatermarkInfo(currentPhotoUri(), readWatermarkInfo);
        });
        framePanel.addView(stampDate, spaced(dp(48), 12));
        dateOnly = new CheckBox(this);
        dateOnly.setText("只印日期，不显示时分");
        dateOnly.setTextColor(colors.ink);
        dateOnly.setButtonTintList(ColorStateList.valueOf(colors.accent));
        dateOnly.setChecked(getPreferences(MODE_PRIVATE).getBoolean("stamp_date_only", false));
        dateOnly.setOnCheckedChangeListener((v, checked) -> {
            getPreferences(MODE_PRIVATE).edit().putBoolean("stamp_date_only", checked).apply();
            schedulePreview(false, 0);
        });
        framePanel.addView(dateOnly, spaced(dp(48), 2));
        addSignature(textPanel, savedSignature);
        addTextOptions(textPanel);
        darkFrameOption = new CheckBox(this);
        darkFrameOption.setText("深色边框");
        darkFrameOption.setTextColor(colors.ink);
        darkFrameOption.setButtonTintList(ColorStateList.valueOf(colors.accent));
        darkFrameOption.setChecked(darkFrame);
        darkFrameOption.setOnCheckedChangeListener((button, checked) -> {
            darkFrame = checked;
            updateStyleGlyph(WatermarkRenderer.Style.BORDER);
            schedulePreview(false);
        });
        framePanel.addView(darkFrameOption, spaced(dp(42), 0));
    }

    private WatermarkRenderer.Style styleForGroup(WatermarkRenderer.Style group) {
        return switch (group) {
            case PARAMETER_CARD -> cardStyle;
            case TEXT -> overlayStyle;
            default -> group;
        };
    }

    private void updateStyleGlyph(WatermarkRenderer.Style group) {
        Button card = styleCards.getOrDefault(group, moreStyles);
        boolean active = style.group() == group;
        if (card == moreStyles && !active) return;
        WatermarkStyleGlyph glyph = (WatermarkStyleGlyph) card.getCompoundDrawables()[1];
        glyph.update(styleForGroup(group), darkFrame, active, styleTile);
    }

    private void updateStyleTiles() {
        for (WatermarkRenderer.Style group : homeStyles) updateStyleGlyph(group);
        boolean other = !styleCards.containsKey(style.group());
        moreStyles.setSelected(other);
        if (other) updateStyleGlyph(style.group());
        else ((WatermarkStyleGlyph) moreStyles.getCompoundDrawables()[1]).showGrid(colors.muted, colors.canvas);
        moreStyles.setText(other ? style.shortLabel() + "  ›" : "更多");
        moreStyles.setTooltipText(other ? "当前样式为" + style.shortLabel() + "，点按查看更多" : "全部样式与主页设置");
    }

    private void refreshStampDate() {
        boolean stamp = !collageMode && style == WatermarkRenderer.Style.STAMP;
        stampDate.setVisibility(stamp ? View.VISIBLE : View.GONE);
        dateOnly.setVisibility(stamp ? View.VISIBLE : View.GONE);
        dateOnly.setEnabled(exportCancellation == null);
        textContentPicker.setVisibility(stamp ? View.GONE : View.VISIBLE);
        stampDate.setEnabled(exportCancellation == null && readWatermarkInfo != null);
        if (!stamp) return;
        if (readWatermarkInfo == null) {
            stampDate.setText("编辑拍摄时间");
            return;
        }
        String date = photoWatermarkEdits.getOrDefault(currentPhotoUri(), readWatermarkInfo).captured();
        stampDate.setText(date.isEmpty() ? "补填拍摄时间" : "拍摄时间   " + date + "   ›");
    }

    private static String overlayLabel(WatermarkRenderer.Style option) {
        return option == WatermarkRenderer.Style.TEXT ? "照片文字" : option.label;
    }

    private void changeFrame(Integer width, Integer footer) {
        ExportSizing.Frame frame = style.frame;
        WatermarkFrame current = watermarkFrames.get(frame);
        watermarkFrames.put(frame, new WatermarkFrame(width == null ? current.width() : width,
                footer == null ? current.footer() : footer));
    }

    private void addCollageOptions(LinearLayout panels) {
        LinearLayout layoutPanel = toolPanel(panels, EditorTool.LAYOUT);
        templateStrip = horizontalStrip();
        templateStrip.addOnLayoutChangeListener((v, l, t, r, b, oldL, oldT, oldR, oldB) -> revealActiveCard());
        LinearLayout templates = row();
        for (CollageLayout.Template template : CollageLayout.Template.values()) {
            TemplateCard card = new TemplateCard(template);
            card.setOnClickListener(v -> {
                collageTemplate = template;
                updateSelectionControls();
                revealActiveCard();
                schedulePreview(false);
            });
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(dp(79), dp(83));
            params.rightMargin = dp(7);
            templates.addView(card, params);
            templateCards.put(template, card);
        }
        templateStrip.addView(templates, new HorizontalScrollView.LayoutParams(-2, -1));
        layoutPanel.addView(templateStrip, spaced(dp(83), 8));

        orderActions = row();
        moveEarlier = button("往前移一格", false, 13);
        moveEarlier.setOnClickListener(v -> movePhoto(-1));
        orderActions.addView(moveEarlier, new LinearLayout.LayoutParams(0, dp(48), 1));
        moveLater = button("往后移一格", false, 13);
        moveLater.setOnClickListener(v -> movePhoto(1));
        LinearLayout.LayoutParams moveParams = new LinearLayout.LayoutParams(0, dp(48), 1);
        moveParams.leftMargin = dp(5);
        orderActions.addView(moveLater, moveParams);
        layoutPanel.addView(orderActions, spaced(-2, 5));
        LinearLayout selectionActions = row();
        appendPhotos = button("追加照片", false, 13);
        appendPhotos.setOnClickListener(v -> pickPhotos(APPEND_PHOTOS));
        removePhoto = button("移除选中格", false, 13);
        removePhoto.setOnClickListener(v -> {
            CollageUndo.State<Uri> before = collageState();
            tileCrops.remove(selected.remove(photoIndex));
            photoIndex = Math.min(photoIndex, Math.max(0, selected.size() - 1));
            collageUndo.record(before, collageState());
            selectionChanged("");
        });
        selectionActions.addView(appendPhotos, new LinearLayout.LayoutParams(0, dp(48), 1));
        selectionActions.addView(removePhoto, new LinearLayout.LayoutParams(0, dp(48), 1));
        layoutPanel.addView(selectionActions, spaced(-2, 4));
        replacePhoto = button("替换选中格", false, 13);
        replacePhoto.setOnClickListener(v -> {
            if (collageMode && canPreview()) {
                replaceTile = selected.get(photoIndex).toString();
                pickFromFiles(true, REPLACE_PHOTO);
            }
        });
        resetCrop = button("重置构图", false, 13);
        resetCrop.setOnClickListener(v -> {
            if (collageMode && canPreview()) {
                CollageUndo.State<Uri> before = collageState();
                tileCrops.remove(selected.get(photoIndex));
                collageUndo.record(before, collageState());
                updateSelectionControls();
                schedulePreview(false, 0);
            }
        });
        LinearLayout cropActions = row();
        cropActions.addView(replacePhoto, new LinearLayout.LayoutParams(0, dp(48), 1));
        cropActions.addView(resetCrop, new LinearLayout.LayoutParams(0, dp(48), 1));
        layoutPanel.addView(cropActions, spaced(-2, 4));
        layoutPanel.addView(text("拖动选中格可移构图，双指可缩放", 12, colors.muted));

        LinearLayout borderPanel = toolPanel(panels, EditorTool.BORDER);
        spacingPicker = new ChipStrip<>(CollageLayout.Spacing.values(), collageSpacing,
                value -> value.label, value -> {
                    collageSpacing = value;
                    schedulePreview(false);
                });
        borderPanel.addView(spacingPicker, spaced(dp(48), 8));
        fitPicker = new RadioGroup(this);
        fitPicker.setOrientation(RadioGroup.HORIZONTAL);
        RadioButton fit = addChoice(fitPicker, "保留全图", false);
        RadioButton fill = addChoice(fitPicker, "铺满", true);
        fitPicker.check(fillTiles ? fill.getId() : fit.getId());
        fitPicker.setOnCheckedChangeListener((group, id) -> {
            fillTiles = id == fill.getId();
            schedulePreview(false);
        });
        layoutPanel.addView(fitPicker, spaced(-2, 8));

        LinearLayout aspectPanel = toolPanel(panels, EditorTool.ASPECT);
        aspectPanel.addView(text("照片组合", 13, colors.muted));
        groupAspectPicker = new ChipStrip<>(CollageLayout.Aspect.values(), groupAspect,
                value -> value == CollageLayout.Aspect.AUTO ? "随布局" : value.label, value -> {
                    groupAspect = value;
                    updateSelectionControls();
                    schedulePreview(false);
                });
        groupAspectPicker.setContentDescription("照片组合比例");
        aspectPanel.addView(groupAspectPicker, spaced(dp(44), 4));
        aspectPanel.addView(text("成品画布", 13, colors.muted), spaced(-2, 4));
        aspectPicker = new ChipStrip<>(CollageLayout.Aspect.values(), collageAspect,
                value -> value == CollageLayout.Aspect.AUTO ? "随组合" : value.label, value -> {
                    collageAspect = value;
                    schedulePreview(false);
                });
        aspectPicker.setContentDescription("成品画布比例");
        aspectPanel.addView(aspectPicker, spaced(dp(44), 4));
        LinearLayout backgroundPanel = toolPanel(panels, EditorTool.BACKGROUND);
        paperPicker = new ChipStrip<>(CollageLayout.Paper.values(), collagePaper,
                value -> value.label, value -> {
                    collagePaper = value;
                    schedulePreview(false);
                });
        backgroundPanel.addView(paperPicker, spaced(dp(48), 8));
    }

    private void addToneOptions(LinearLayout panels) {
        toolPanel(panels, EditorTool.FILTER);
        tonePanel = new TonePanel(this, colors, tone, new TonePanel.Listener() {
            @Override public void changed(ToneControl control) {
                toneChanged();
                if (control.affectsDevelop()) scheduleDevelop();
            }
            @Override public void strengthChanged() { toneChanged(); }
            @Override public void presetChanged() { toneChanged(); }
            @Override public void developChanged() {
                toneChanged();
                scheduleDevelop();
            }
            @Override public void resetRequested() { resetTone(); }
            @Override public void editStarted() { toneHistory.begin(); }
            @Override public void editFinished() {
                toneHistory.finish();
                updateToneHistory();
            }
            @Override public void curveChanged() { toneChanged(); }
            @Override public void undoRequested() { stepToneHistory(false); }
            @Override public void redoRequested() { stepToneHistory(true); }
            @Override public void expandToggled() { setToneExpanded(!toneExpanded); }
            @Override public void dragged(boolean up) { setToneExpanded(up); }
        });
    }

    private void toneChanged() {
        toneHistory.record();
        updateToneHistory();
        schedulePreview(false);
    }

    private void updateToneHistory() {
        tonePanel.updateHistory(toneHistory.canUndo(), toneHistory.canRedo());
        Button tab = toolButtons.get(EditorTool.FILTER);
        String label = tone.adjusted() ? "已调色" : EditorTool.FILTER.label;
        if (!label.contentEquals(tab.getText())) tab.setText(label);
    }

    private void resetTone() {
        RawDevelop before = currentDevelop();
        tone.reset();
        tonePanel.refresh();
        toneChanged();
        if (!before.equals(currentDevelop())) scheduleDevelop();
    }

    private void stepToneHistory(boolean forward) {
        RawDevelop before = currentDevelop();
        boolean moved = forward ? toneHistory.redo() : toneHistory.undo();
        updateToneHistory();
        if (moved) {
            tonePanel.refresh();
            schedulePreview(false);
            if (!before.equals(currentDevelop())) scheduleDevelop();
        }
    }

    private Button originalComparisonButton(String label) {
        Button button = new Button(this) {
            private boolean touching;

            @Override public boolean onTouchEvent(MotionEvent event) {
                if (!isEnabled()) return false;
                switch (event.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN -> {
                        touching = true;
                        setOriginalPreview(true);
                    }
                    case MotionEvent.ACTION_UP -> {
                        setOriginalPreview(false);
                        performClick();
                        touching = false;
                    }
                    case MotionEvent.ACTION_CANCEL -> {
                        touching = false;
                        setOriginalPreview(false);
                    }
                    default -> {}
                }
                return true;
            }

            @Override public boolean performClick() {
                // 键盘和读屏没有按住手势，允许点按切换对照。
                if (!touching && isEnabled()) setOriginalPreview(!originalPreview);
                super.performClick();
                return true;
            }
        };
        styleChip(button, label, 12);
        button.setContentDescription("按住查看原图");
        return button;
    }

    private void buildFullscreenTonePage() {
        fullscreenTonePage = new LinearLayout(this);
        fullscreenTonePage.setOrientation(LinearLayout.VERTICAL);
        fullscreenTonePage.setBackgroundColor(colors.surface);
        fullscreenTonePage.setVisibility(View.GONE);

        LinearLayout header = row();
        Button back = chipButton("‹", 23);
        back.setContentDescription("返回编辑页");
        back.setOnClickListener(v -> closeFullscreenTone());
        header.addView(back, new LinearLayout.LayoutParams(dp(60), -1));
        TextView title = text("调色", 16, colors.ink);
        title.setGravity(Gravity.CENTER);
        header.addView(title, new LinearLayout.LayoutParams(0, -1, 1));
        fullscreenReset = chipButton("重置", 14);
        fullscreenReset.setContentDescription("重置调色");
        fullscreenReset.setOnClickListener(v -> resetTone());
        header.addView(fullscreenReset, new LinearLayout.LayoutParams(dp(60), -1));
        fullscreenTonePage.addView(header, new LinearLayout.LayoutParams(-1, dp(52)));

        FrameLayout viewfinder = toneViewfinder = new FrameLayout(this);
        viewfinder.setBackgroundColor(colors.viewfinder);
        fullscreenTonePreview = new OverlayPreviewImage();
        fullscreenTonePreview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        fullscreenTonePreview.setContentDescription("调色预览");
        viewfinder.addView(fullscreenTonePreview, new FrameLayout.LayoutParams(-1, -1));
        fullscreenToneMessage = text("无法预览", 15, colors.onViewfinder);
        fullscreenToneMessage.setGravity(Gravity.CENTER);
        viewfinder.addView(fullscreenToneMessage, new FrameLayout.LayoutParams(-1, -1));
        fullscreenTonePage.addView(viewfinder, new LinearLayout.LayoutParams(-1, dp(284)));

        fullscreenToneHost = new LinearLayout(this);
        fullscreenToneHost.setOrientation(LinearLayout.VERTICAL);
        fullscreenTonePage.addView(fullscreenToneHost, new LinearLayout.LayoutParams(-1, 0, 1));

        LinearLayout footer = row();
        footer.setPadding(dp(12), 0, dp(12), 0);
        fullscreenOriginal = originalComparisonButton("按住看原图");
        footer.setGravity(Gravity.CENTER);
        fullscreenOriginal.setTextSize(14);
        fullscreenOriginal.setCompoundDrawables(icon(R.drawable.ic_compare, colors.ink, 18), null, null, null);
        fullscreenOriginal.setCompoundDrawablePadding(dp(8));
        fullscreenOriginal.setPadding(dp(16), 0, dp(16), 0);
        footer.addView(fullscreenOriginal, new LinearLayout.LayoutParams(-2, dp(44)));
        fullscreenTonePage.addView(footer, new LinearLayout.LayoutParams(-1, dp(48)));
        fullscreenTonePage.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) ->
                resizeTonePreview());
        screen.addView(fullscreenTonePage, new FrameLayout.LayoutParams(-1, -1));
    }

    private void resizeTonePreview() {
        Bitmap bitmap = fullscreenTonePreview.bitmap;
        if (originalPreview || bitmap == null || fullscreenTonePage.getHeight() == 0) return;
        float density = getResources().getDisplayMetrics().density;
        int height = dp(TonePanelMode.previewHeight(Math.round(fullscreenTonePage.getHeight() / density),
                Math.round(fullscreenTonePage.getWidth() / density), bitmap.getWidth(), bitmap.getHeight()));
        if (toneViewfinder.getLayoutParams().height != height) {
            toneViewfinder.getLayoutParams().height = height;
            toneViewfinder.requestLayout();
        }
    }

    private void mountTonePanel() {
        LinearLayout host = toneMode == TonePanelMode.FULLSCREEN
                ? fullscreenToneHost : toolPanels.get(EditorTool.FILTER);
        if (tonePanel.getParent() != host) {
            if (tonePanel.getParent() instanceof ViewGroup parent) parent.removeView(tonePanel);
            host.addView(tonePanel, new LinearLayout.LayoutParams(-1, -1));
        }
        tonePanel.setMode(toneMode);
    }

    private void changeToneMode(TonePanelMode mode) {
        if (mode == toneMode) return;
        toneMode = mode;
        toneExpanded = false;
        mountTonePanel();
        updateToneLayout();
        savePreferences();
    }

    private void setToneExpanded(boolean expanded) {
        if (activeTool != EditorTool.FILTER || toneMode != TonePanelMode.EXPANDABLE || toneExpanded == expanded) return;
        setOriginalPreview(false);
        toneExpanded = expanded;
        updateToneLayout();
    }

    private void updateToneLayout() {
        boolean inline = activeTool == EditorTool.FILTER;
        boolean expanded = inline && toneExpanded && canPreview();
        boolean hasPhoto = canPreview();
        boolean stylePage = activeTool == EditorTool.STYLE;
        int horizontal = inline ? 0 : dp(stylePage ? 10 : 18);
        dockPanels.setPadding(horizontal, inline ? 0 : dp(stylePage ? 11 : 12), horizontal, inline ? 0 : dp(activeTool == EditorTool.FRAME ? 16 : 6));
        tonePanel.setExpanded(expanded);
        boolean batch = selected.size() > 1 && hasPhoto && !expanded;
        filmRow.setVisibility(batch && !filmCollapsed ? View.VISIBLE : View.GONE);
        expandFilm.setVisibility(batch && filmCollapsed ? View.VISIBLE : View.GONE);
        if (batch) {
            Button counter = filmCollapsed ? expandFilm : filmCount;
            counter.setText(photoPosition());
            counter.setContentDescription((filmCollapsed ? "展开已选照片 " : "收起已选照片 ") + photoPosition());
        }
        exportResultRow.setVisibility(expanded ? View.GONE : View.VISIBLE);
        editorDock.setVisibility(expanded || !hasPhoto ? View.GONE : View.VISIBLE);
        toolScroll.setVisibility(hasPhoto ? View.VISIBLE : View.GONE);
        navigation.setVisibility(!expanded && hasPhoto ? View.VISIBLE : View.GONE);
        export.setVisibility(hasPhoto ? View.VISIBLE : View.GONE);
        addPhotos.setVisibility(selected.isEmpty() ? View.GONE : View.VISIBLE);
        undoCollage.setVisibility(collageMode && !selected.isEmpty() ? View.VISIBLE : View.GONE);
        expandedOriginal.setVisibility(expanded && hasPhoto ? View.VISIBLE : View.GONE);
        expandedOriginal.setEnabled(hasPhoto && exportCancellation == null);
        toolScroll.requestLayout();
    }

    private void dismissSignatureKeyboard() {
        if (signature.hasFocus()) {
            getSystemService(InputMethodManager.class).hideSoftInputFromWindow(signature.getWindowToken(), 0);
            signature.clearFocus();
        }
    }

    private boolean fullscreenToneOpen() {
        return fullscreenTonePage != null && fullscreenTonePage.getVisibility() == View.VISIBLE;
    }

    private void openFullscreenTone() {
        dismissSignatureKeyboard();
        closeFontPicker();
        editorPage.setVisibility(View.INVISIBLE);
        fullscreenTonePage.setVisibility(View.VISIBLE);
        fullscreenOriginal.setEnabled(canPreview() && exportCancellation == null);
        fullscreenReset.setEnabled(exportCancellation == null);
        syncFullscreenPreview();
    }

    private void closeFullscreenTone() {
        setOriginalPreview(false);
        fullscreenTonePage.setVisibility(View.GONE);
        fullscreenTonePreview.show(null, null);
        editorPage.setVisibility(View.VISIBLE);
        toolButtons.get(EditorTool.FILTER).requestFocus();
    }

    private void syncFullscreenPreview() {
        if (largePreview != null && largePreview.isShown()) largePreview.show(preview.bitmap, preview.overlay);
        if (!fullscreenToneOpen()) return;
        Bitmap bitmap = preview.getDrawable() instanceof BitmapDrawable drawable ? drawable.getBitmap() : null;
        fullscreenTonePreview.show(bitmap, preview.overlay);
        resizeTonePreview();
        fullscreenToneMessage.setVisibility(bitmap == null ? View.VISIBLE : View.GONE);
    }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() {
        if (cameraPage != null) {
            cameraPage.back();
        } else if (largePreview.isShown()) {
            closeLargePreview();
        } else if (folderImportRequest != 0) {
            goBackInFolderBrowser();
        } else if (aboutPage.getVisibility() == View.VISIBLE) {
            closeAbout();
        } else if (settingsPage.getVisibility() == View.VISIBLE) {
            closeSettings();
        } else if (fontPickerOpen()) {
            closeFontPicker();
        } else if (fullscreenToneOpen()) {
            closeFullscreenTone();
        } else if (toneExpanded) {
            setToneExpanded(false);
        } else {
            super.onBackPressed();
        }
    }

    private void openSettings() {
        if (exportCancellation != null) return;
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        dismissSignatureKeyboard();
        closeFontPicker();
        setOriginalPreview(false);
        editorPage.setVisibility(View.INVISIBLE);
        settingsPage.showFor(collageMode);
    }

    private void closeSettings() {
        settingsPage.setVisibility(View.GONE);
        if (activeTool == EditorTool.FILTER && toneMode == TonePanelMode.FULLSCREEN) {
            openTool(lastNonToneTool);
            openFullscreenTone();
        } else {
            editorPage.setVisibility(View.VISIBLE);
            toolButtons.get(EditorTool.EXPORT).requestFocus();
        }
    }

    // 打开关于页时收起设置页，返回时再恢复，保证返回键只在最上层页面之间走。
    private void openAbout() {
        settingsPage.setVisibility(View.GONE);
        aboutPage.show();
    }

    private void closeAbout() {
        aboutPage.setVisibility(View.GONE);
        settingsPage.showFor(collageMode);
    }

    private void changeExportOptions(ExportOptions options) {
        if (options.performance() != performance) {
            // 手动换了模式就不再视为自动开启。
            qualityAuto = false;
        }
        performance = options.performance();
        resolution = options.resolution();
        format = options.format();
        jpegQuality = options.jpegQuality();
        keepExif = options.keepExif();
        savePreferences();
    }
    private void scheduleDevelop() {
        preview.removeCallbacks(developTask);
        if (!collageMode && cachedPhoto != null && !cachedPhoto.raw()) {
            return;
        }
        preview.postDelayed(developTask, 250);
    }

    private void applyDevelop() {
        developDirty = true;
        schedulePreview(false, 0);
    }

    private void invalidateDevelopCache() {
        preview.removeCallbacks(developTask);
        developDirty = false;
        worker.execute(this::clearPreviewCaches);
    }

    private RawDevelop currentDevelop() {
        return tone.develop();
    }
    private RadioButton addChoice(RadioGroup group, String label, boolean spaced) {
        RadioButton choice = new RadioButton(this);
        choice.setId(View.generateViewId());
        choice.setText(label);
        choice.setTextSize(13);
        choice.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        choice.setButtonDrawable(null);
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_checked}, ripple(colors.selected, colors.selected, 16));
        states.addState(new int[]{}, ripple(colors.surface, colors.surface, 16));
        choice.setBackground(states);
        choice.setTextColor(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{colors.accent, colors.muted}));
        choice.setGravity(Gravity.CENTER);
        boolean vertical = group.getOrientation() == RadioGroup.VERTICAL;
        RadioGroup.LayoutParams params = vertical
                ? new RadioGroup.LayoutParams(-1, dp(44))
                : new RadioGroup.LayoutParams(0, dp(44), 1);
        if (spaced && vertical) {
            params.topMargin = dp(5);
        } else if (spaced) {
            params.leftMargin = dp(5);
        }
        group.addView(choice, params);
        return choice;
    }

    private void photoMenu(View anchor) {
        PopupMenu menu = new PopupMenu(this, anchor);
        menu.getMenu().add("追加照片").setEnabled(selected.size() < (collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION))
                .setOnMenuItemClickListener(item -> {
                    pickPhotos(APPEND_PHOTOS);
                    return true;
                });
        menu.getMenu().add("重新选图").setOnMenuItemClickListener(item -> {
            pickPhotos();
            return true;
        });
        menu.show();
    }

    private void pickPhotos() {
        pickPhotos(PICK_PHOTOS);
    }

    private void pickPhotos(int request) {
        new AlertDialog.Builder(this)
                .setTitle("选择照片")
                .setItems(new String[]{"照片浏览 · 文件夹 / RAW", "相册 · 系统选择器", "文件 · RAW / 图片", "有线相机 · USB"},
                        (dialog, item) -> {
                            switch (item) {
                                case 0 -> openFolderBrowser(request, null);
                                case 1 -> pickFromGallery(request);
                                case 3 -> openCamera(request);
                                default -> pickFromFiles(true, request);
                            }
                        })
                .show();
    }

    private void openCamera(int request) {
        if (exportCancellation != null || cameraPage != null) return;
        dismissSignatureKeyboard();
        closeFontPicker();
        setOriginalPreview(false);
        int limit = collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION;
        if (request == APPEND_PHOTOS) limit -= selected.size();
        if (limit <= 0) return;
        cameraRequest = request;
        cameraPage = new CameraPage(this, colors, limit, this::pickCameraFolder, photos -> {
            closeCamera();
            if (!photos.isEmpty()) importPhotos(request, photos);
        });
        editorPage.setVisibility(View.INVISIBLE);
        screen.addView(cameraPage, new FrameLayout.LayoutParams(-1, -1));
        cameraPage.pause(false);
    }

    private void closeCamera() {
        cameraPage.close();
        screen.removeView(cameraPage);
        cameraPage = null;
        cameraRequest = 0;
        editorPage.setVisibility(View.VISIBLE);
    }

    @SuppressWarnings("deprecation")
    private void pickCameraFolder() {
        try {
            startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION),
                    PICK_CAMERA_FOLDER);
        } catch (ActivityNotFoundException missing) {
            Toast.makeText(this, "系统没有可用的 USB 文件夹选择器", Toast.LENGTH_SHORT).show();
        }
    }

    private void openFolderBrowser(int request, Bundle state) {
        if (exportCancellation != null) return;
        dismissSignatureKeyboard();
        closeFontPicker();
        setOriginalPreview(false);
        int maxPhotos = collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION;
        boolean append = request == APPEND_PHOTOS;
        int limit = append ? Math.max(0, maxPhotos - selected.size()) : maxPhotos;
        String saved = getPreferences(MODE_PRIVATE).getString("photo_folder_tree", "");
        Uri tree = saved.isEmpty() ? null : Uri.parse(saved);
        folderImportRequest = request;
        editorPage.setVisibility(View.INVISIBLE);
        folderBrowser.open(tree, limit, append ? selected : List.of(), state);
    }

    private void goBackInFolderBrowser() {
        if (!folderBrowser.handleBack()) closeFolderBrowser();
    }

    /** 相册页需要读系统媒体库；弹窗结果由 onRequestPermissionsResult 交回页面。 */
    private void requestMediaPermissionForBrowser() {
        if (requestingMediaPermission) return;
        String[] permissions = FolderBrowserPage.mediaPermissions();
        SharedPreferences prefs = getPreferences(MODE_PRIVATE);
        boolean canAskAgain = false;
        for (String permission : permissions) canAskAgain |= shouldShowRequestPermissionRationale(permission);
        if (prefs.getBoolean(FolderBrowserPage.MEDIA_PERMISSION_REQUESTED, false) && !canAskAgain) {
            Intent settings = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", getPackageName(), null));
            try {
                startActivity(settings);
            } catch (ActivityNotFoundException missing) {
                Toast.makeText(this, "请在系统设置中允许访问照片", Toast.LENGTH_SHORT).show();
            }
            return;
        }
        prefs.edit().putBoolean(FolderBrowserPage.MEDIA_PERMISSION_REQUESTED, true).apply();
        requestingMediaPermission = true;
        requestPermissions(permissions, REQUEST_MEDIA_PERMISSION);
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request == REQUEST_MEDIA_PERMISSION) {
            requestingMediaPermission = false;
            folderBrowser.onMediaPermissionResult();
        }
    }

    private void closeFolderBrowser() {
        folderImportRequest = 0;
        folderBrowser.hide();
        editorPage.setVisibility(View.VISIBLE);
    }

    private void importFromFolderBrowser(List<Uri> photos) {
        int request = folderImportRequest;
        closeFolderBrowser();
        if (request != 0) importPhotos(request, photos);
    }

    @SuppressWarnings("deprecation")
    private void requestFolderRoot() {
        Intent request = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                        | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
        try {
            startActivityForResult(request, PICK_FOLDER_ROOT);
        } catch (ActivityNotFoundException missing) {
            Toast.makeText(this, "这台设备没有可用的文件夹选择器", Toast.LENGTH_SHORT).show();
        }
    }

    @SuppressWarnings("deprecation")
    private void pickFromGallery(int request) {
        if (Build.VERSION.SDK_INT >= 33) {
            Intent picker = new Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/*");
            int limit = collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION;
            if (request == APPEND_PHOTOS) limit -= selected.size();
            if (limit > 1) {
                picker.putExtra(MediaStore.EXTRA_PICK_IMAGES_MAX, Math.min(limit, MediaStore.getPickImagesMaxLimit()));
            }
            try {
                startActivityForResult(picker, request);
                return;
            } catch (ActivityNotFoundException ignored) {
                // 没有系统照片选择器时使用系统文件选择器。
            }
        }
        pickFromFiles(false, request);
    }

    @SuppressWarnings("deprecation")
    private void pickFromFiles(boolean includeRaw, int request) {
        // 部分文件提供方会把相机 RAW 标为 application/octet-stream。
        Intent documents = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType(includeRaw ? "*/*" : "image/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, request != REPLACE_PHOTO);
        try {
            startActivityForResult(documents, request);
        } catch (ActivityNotFoundException error) {
            replaceTile = null;
            setExportStatus("这台设备没有可用的系统文件选择器");
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_CAMERA_FOLDER) {
            Uri tree = data == null ? null : data.getData();
            if (cameraPage != null && result == RESULT_OK && tree != null
                    && "content".equals(tree.getScheme()) && DocumentsContract.isTreeUri(tree)) {
                cameraPage.connect(new CameraFolder(getContentResolver(), tree));
            }
            return;
        }
        if (request == PICK_FOLDER_ROOT) {
            if (folderImportRequest != 0 && result == RESULT_OK && data != null) {
                Uri tree = data.getData();
                if (tree != null && "content".equals(tree.getScheme()) && DocumentsContract.isTreeUri(tree)) {
                    try {
                        getContentResolver().takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        getPreferences(MODE_PRIVATE).edit().putString("photo_folder_tree", tree.toString()).apply();
                    } catch (SecurityException ignored) {
                        // 提供方可能只给临时授权，本次仍尝试打开。
                    }
                    folderBrowser.choose(tree);
                }
            }
            return;
        }
        if (request == REPLACE_PHOTO) {
            String target = replaceTile;
            replaceTile = null;
            if (result == RESULT_OK && data != null && target != null && data.getData() != null) {
                Uri before = Uri.parse(target);
                Uri after = data.getData();
                int index = selected.indexOf(before);
                if (index >= 0 && !before.equals(after)) {
                    if (selected.contains(after)) {
                        setExportStatus("这张照片已在拼图中");
                        return;
                    }
                    CollageUndo.State<Uri> snapshot = collageState();
                    selected.set(index, after);
                    tileCrops.remove(before);
                    photoIndex = index;
                    collageUndo.record(snapshot, collageState());
                    selectionChanged("");
                }
            }
            return;
        }
        if ((request != PICK_PHOTOS && request != APPEND_PHOTOS) || result != RESULT_OK || data == null) {
            return;
        }
        LinkedHashSet<Uri> photos = new LinkedHashSet<>();
        ClipData clip = data.getClipData();
        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i++) {
                Uri uri = clip.getItemAt(i).getUri();
                if (uri != null) {
                    photos.add(uri);
                }
            }
        } else if (data.getData() != null) {
            photos.add(data.getData());
        }
        importPhotos(request, photos);
    }

    private void importPhotos(int request, Collection<Uri> photos) {
        if (photos.isEmpty()) return;
        CollageUndo.State<Uri> snapshot = request == APPEND_PHOTOS ? collageState() : null;
        if (request == PICK_PHOTOS) {
            toneHistory.startBatch();
            updateToneHistory();
            // 即使重新选择同一张 RAW，也要在新预览前丢弃上次的显影结果。
            invalidateDevelopCache();
            collageUndo.clear();
            selected.clear();
            filmCollapsed = false;
            tileCrops.clear();
            photoWatermarkEdits.clear();
            signaturePlacement.clearOverrides();
            photoIndex = 0;
        }
        int limit = collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION;
        int before = selected.size();
        boolean limited = PhotoSelection.append(selected, photos, limit);
        if (request == APPEND_PHOTOS && before == selected.size()) {
            setExportStatus(PhotoSelection.unchangedMessage(collageMode, limited, limit));
            return;
        }
        if (snapshot != null) {
            collageUndo.record(snapshot, collageState());
        }
        selectionChanged(limited ? "已选入前 " + limit + " 张照片" : "");
    }

    private CollageUndo.State<Uri> collageState() {
        return new CollageUndo.State<>(selected, tileCrops, photoIndex);
    }

    private void undoCollageEdit() {
        CollageUndo.State<Uri> state = collageUndo.pop();
        if (state == null) {
            return;
        }
        selected.clear();
        selected.addAll(state.photos());
        tileCrops.clear();
        tileCrops.putAll(state.crops());
        photoIndex = state.index();
        selectionChanged("");
    }

    private void selectionChanged(String note) {
        preview.cancelSignatureDrag();
        clearSignatureUndo();
        lastBatch = new ExportBatch<>();
        updateSelectionControls();
        setExportStatus(note);
        schedulePreview(true);
    }

    private void selectPhoto(int target) {
        if (target >= 0 && target < selected.size()) {
            preview.cancelSignatureDrag();
            clearSignatureUndo();
            photoIndex = target;
            updateSelectionControls();
            if (!collageMode) {
                schedulePreview(true);
            }
        }
    }

    private void movePhoto(int direction) {
        int target = photoIndex + direction;
        if (collageMode && canPreview() && target >= 0 && target < selected.size()) {
            CollageUndo.State<Uri> before = collageState();
            Collections.swap(selected, photoIndex, target);
            photoIndex = target;
            collageUndo.record(before, collageState());
            updateSelectionControls();
            schedulePreview(true);
        }
    }

    private void updateSelectionControls() {
        boolean editing = exportCancellation == null;
        boolean canMove = editing && canPreview();
        int selectionLimit = collageMode ? CollageLayout.MAX_PHOTOS : MAX_SELECTION;
        thumbnailStrip.update(selected.size() > 1 ? selected : Collections.emptyList(), photoIndex, editing, selectionLimit);
        toolScroll.requestLayout();
        addPhotos.setEnabled(editing);
        undoCollage.setEnabled(editing && collageUndo.canUndo());
        updateToneLayout();
        orderActions.setVisibility(collageMode && canPreview() ? View.VISIBLE : View.GONE);
        appendPhotos.setEnabled(editing && selected.size() < CollageLayout.MAX_PHOTOS);
        removePhoto.setEnabled(editing && !selected.isEmpty());
        replacePhoto.setEnabled(collageMode && canMove);
        resetCrop.setEnabled(collageMode && canMove && tileCrops.containsKey(selected.get(photoIndex)));
        moveEarlier.setEnabled(canMove && photoIndex > 0);
        moveLater.setEnabled(canMove && photoIndex + 1 < selected.size());
        originalButton.setEnabled(canMove);
        for (Map.Entry<WatermarkRenderer.Style, Button> entry : styleCards.entrySet()) {
            entry.getValue().setEnabled(editing);
            entry.getValue().setSelected(entry.getKey() == style.group());
        }
        moreStyles.setEnabled(editing);
        updateStyleTiles();
        refreshStampDate();
        boolean customText = !collageMode && style.supportsTextOptions();
        textOptions.setVisibility(customText || !collageMode && style.group() == WatermarkRenderer.Style.TEXT
                ? View.VISIBLE : View.GONE);
        textTabs.values().forEach(tab -> tab.setVisibility(customText ? View.VISIBLE : View.GONE));
        textPagesHost.setVisibility(customText ? View.VISIBLE : View.GONE);
        signaturePresets.setVisibility(customText ? View.VISIBLE : View.GONE);
        signaturePresets.setEnabled(editing);
        if (!editing || !customText) {
            preview.cancelSignatureDrag();
            clearSignatureUndo();
            closeFontPicker();
        }
        ((View) cardTemplates.getParent()).setVisibility(!collageMode && style.isParameterCard() ? View.VISIBLE : View.GONE);
        cardTemplates.setEnabled(editing);
        cardVariant.setEnabled(editing);
        boolean overlay = !collageMode && style.group() == WatermarkRenderer.Style.TEXT;
        frameOverlay.setVisibility(overlay ? View.VISIBLE : View.GONE);
        frameOverlay.setEnabled(editing);
        updateTextOption(frameOverlay, "水印", "照片内水印", overlayLabel(overlayStyle));
        updateTextOption(overlayVariant, "", "无边框水印", overlayLabel(overlayStyle));
        overlayVariant.setVisibility(overlay ? View.VISIBLE : View.GONE);
        frameTitle.setText(overlay ? "无边框" : style == WatermarkRenderer.Style.STRIP ? "底部参数条" : style.label);
        frameReset.setVisibility(style.frame == ExportSizing.Frame.OVERLAY ? View.GONE : View.VISIBLE);
        frameReset.setEnabled(editing);
        overlayVariant.setEnabled(editing);
        WatermarkFrame dimensions = watermarkFrames.get(style.frame);
        boolean hasFrame = !collageMode && dimensions != null;
        ((View) frameWidthSlider.getParent()).setVisibility(hasFrame && !style.isParameterCard() ? View.VISIBLE : View.GONE);
        ((View) footerHeightSlider.getParent()).setVisibility(hasFrame ? View.VISIBLE : View.GONE);
        frameWidthSlider.setEnabled(editing);
        footerHeightSlider.setEnabled(editing);
        if (hasFrame) {
            String label = switch (style) {
                case SIDEBAR -> "侧栏宽度";
                case CINEMA -> "上下黑边";
                default -> "底栏高度";
            };
            ((TextView) ((LinearLayout) footerHeightSlider.getParent()).getChildAt(0)).setText(label);
            footerHeightSlider.setContentDescription(label);
            frameWidthSlider.setProgress(dimensions.width());
            footerHeightSlider.setProgress(dimensions.footer() - WatermarkFrame.MIN_FOOTER);
        }
        for (Button tab : textTabs.values()) tab.setEnabled(editing);
        for (Button position : textPositions.values()) position.setEnabled(editing);
        frameBottomPosition.setEnabled(editing);
        followBatchPosition.setEnabled(editing);
        onlyPhotoPosition.setEnabled(editing);
        updateTextPositions();
        textContentPicker.setEnabled(editing);
        textInkPicker.setEnabled(editing);
        textSizeSlider.setEnabled(editing);
        opacitySlider.setEnabled(editing);
        updateFontSamples();
        preview.invalidate();
        darkFrameOption.setVisibility(style == WatermarkRenderer.Style.BORDER ? View.VISIBLE : View.GONE);
        darkFrameOption.setEnabled(editing);
        signature.setHint(collageMode ? "拼图签名（可选）"
                : style == WatermarkRenderer.Style.CUSTOM ? "输入水印文字" : "签名（可选）");
        ((View) signature.getParent()).setVisibility(collageMode || style != WatermarkRenderer.Style.NONE ? View.VISIBLE : View.GONE);
        signature.setEnabled(editing);
        setChoicesEnabled(modePicker, editing);
        int count = CollageLayout.supportsCount(selected.size()) ? selected.size() : 4;
        for (Map.Entry<CollageLayout.Template, TemplateCard> entry : templateCards.entrySet()) {
            entry.getValue().update(count, entry.getKey() == collageTemplate, editing);
        }
        setChoicesEnabled(fitPicker, editing);
        aspectPicker.setChoicesEnabled(editing);
        groupAspectPicker.setChoicesEnabled(editing);
        spacingPicker.setChoicesEnabled(editing);
        paperPicker.setChoicesEnabled(editing);
        tonePanel.setEditingEnabled(editing);
        retryFailures.setVisibility(editing && lastBatch.hasFailures() ? View.VISIBLE : View.GONE);
        shareOutputs.setVisibility(editing && !lastBatch.outputs.isEmpty() ? View.VISIBLE : View.GONE);
        shareOutputs.setText(getString(R.string.share_batch_count, lastBatch.outputs.size()));
        shareOutputs.setContentDescription("分享本次成功的 " + lastBatch.outputs.size() + " 张成品");
        shareOutputs.setEnabled(editing);
        if (collageMode) {
            photoLabel.setText(canPreview()
                    ? getString(collageTemplate.hasMainPhoto() && photoIndex == 0
                            ? R.string.collage_feature_position : R.string.collage_position,
                            photoIndex + 1, selected.size())
                    : getString(R.string.collage_count, selected.size()));
        }
        preview.highlightTile(collageMode && canPreview() ? photoIndex : -1);
        updateDock();
        updateExportButton();
    }

    private static void setChoicesEnabled(RadioGroup group, boolean enabled) {
        for (int i = 0; i < group.getChildCount(); i++) {
            group.getChildAt(i).setEnabled(enabled);
        }
    }

    private void updateExportButton() {
        if (exportCancellation != null) {
            export.setText("取消");
            export.setContentDescription("取消导出");
            export.setEnabled(!exportCancellation.get());
        } else if (collageMode) {
            export.setText("保存");
            export.setContentDescription("保存拼图到相册");
            export.setEnabled(canPreview());
        } else {
            export.setText(selected.size() > 1 ? getString(R.string.save_batch_count, selected.size()) : "保存");
            export.setContentDescription(selected.size() > 1
                    ? "保存全部 " + selected.size() + " 张到相册" : "保存到相册");
            export.setEnabled(!selected.isEmpty());
        }
    }

    private boolean canPreview() {
        return collageMode ? CollageLayout.supportsCount(selected.size()) : !selected.isEmpty();
    }

    private void setExportStatus(String message) {
        exportStatus.setText(message);
        exportStatus.setVisibility(TextUtils.isEmpty(message) ? View.GONE : View.VISIBLE);
    }

    private long exportBudget(ExportOptions.Performance mode) {
        ActivityManager manager = getSystemService(ActivityManager.class);
        ActivityManager.MemoryInfo info = new ActivityManager.MemoryInfo();
        manager.getMemoryInfo(info);
        return ExportSizing.budgetBytes(manager.getMemoryClass(), info.availMem, info.threshold, mode);
    }

    // 设备档位只看物理内存和核数；SOC 型号仅用于提示文案。
    private DeviceCapability detectDevice() {
        ActivityManager manager = getSystemService(ActivityManager.class);
        ActivityManager.MemoryInfo info = new ActivityManager.MemoryInfo();
        manager.getMemoryInfo(info);
        String soc = Build.VERSION.SDK_INT >= 31 ? Build.SOC_MODEL : Build.HARDWARE;
        return new DeviceCapability(info.totalMem, Runtime.getRuntime().availableProcessors(), soc);
    }

    private void invalidatePreview() {
        previewRevision++;
        preview.removeCallbacks(startPreview);
        if (previewTask != null) {
            worker.remove(previewTask);
            previewTask = null;
        }
    }

    private void schedulePreview(boolean photoChanged) {
        schedulePreview(photoChanged, photoChanged ? 0 : 160);
    }

    private void setOriginalPreview(boolean enabled) {
        if (originalPreview != enabled && exportCancellation == null) {
            if (enabled) {
                preview.cancelSignatureDrag();
                clearSignatureUndo();
            }
            originalPreview = enabled;
            originalButton.setSelected(enabled);
            expandedOriginal.setSelected(enabled);
            fullscreenOriginal.setSelected(enabled);
            schedulePreview(false, 0);
        }
    }

    private void schedulePreview(boolean photoChanged, int delay) {
        if (exportCancellation != null) {
            return;
        }
        invalidatePreview();
        emptyBackground.setBackgroundColor(canPreview() ? colors.viewfinder : colors.background);
        if (photoChanged || !canPreview()) {
            photoDetails = "";
            photoCaption = "";
            readWatermarkInfo = null;
            styleTile = null;
            refreshStampDate();
            tonePanel.setSample(null);
            tonePanel.setHistogram(null, null);
            updateStyleTiles();
        }
        if (!canPreview()) {
            preview.show(null, null, null);
            syncFullscreenPreview();
            emptyTitle.setText(collageMode ? "开始拼图" : "给照片加水印");
            emptyHint.setText(collageMode ? (selected.isEmpty() ? "选择 2–9 张照片"
                    : getString(R.string.collage_count, selected.size())) : "一次最多选 50 张，支持相机 RAW");
            emptyCanvas.setVisibility(View.VISIBLE);
            previewMessage.setVisibility(View.GONE);
            if (!collageMode) {
                photoLabel.setText("未选择照片");
            }
            return;
        }
        emptyCanvas.setVisibility(View.GONE);
        if (photoChanged) {
            preview.show(null, null, null);
            syncFullscreenPreview();
            previewMessage.setText(collageMode ? "正在生成拼图预览…" : "正在读取照片…");
            previewMessage.setVisibility(View.VISIBLE);
            if (!collageMode) {
                photoLabel.setText(photoPosition());
            }
        }
        preview.postDelayed(startPreview, delay);
    }

    private void submitPreview() {
        int revision = previewRevision;
        boolean original = originalPreview;
        String userText = original ? "" : signature.getText().toString().trim();
        ColorAdjustments color = original ? ColorAdjustments.DEFAULT : currentColor();
        if (collageMode) {
            submitCollagePreview(revision, collageEdit(PREVIEW_EDGE, userText, color), new ArrayList<>(selected));
            return;
        }
        boolean redevelop = developDirty;
        developDirty = false;
        // 和 color 一样在界面线程取值，保证显影参数与这次预览的调色参数来自同一时刻。
        RawDevelop develop = currentDevelop();
        Uri uri = selected.get(photoIndex);
        PhotoWatermarkInfo watermarkInfo = photoWatermarkEdits.get(uri);
        String position = photoPosition();
        WatermarkRenderer.Style currentStyle = original ? WatermarkRenderer.Style.NONE : style;
        WatermarkRenderer.TextOptions text = currentTextOptions(signaturePlacement.forPhoto(uri));
        previewTask = new FutureTask<>(() -> {
            retainCollageTiles(Collections.emptyList());
            try {
                if (!uri.equals(cachedUri) || redevelop) {
                    clearCachedPhoto();
                    cachedPhoto = PhotoLibrary.read(getContentResolver(), uri, PREVIEW_EDGE, develop);
                    cachedName = PhotoLibrary.displayName(getContentResolver(), uri);
                    cachedUri = uri;
                }
                if (revision != previewRevision) {
                    return;
                }
                // 按住「原图」时展示未经显影调整的解码结果，同一张只解一次；详情仍取自已显影的照片。
                PhotoLibrary.Photo shownPhoto = cachedPhoto;
                if (original && !cachedPhoto.develop().equals(RawDevelop.NONE)) {
                    try {
                        if (cachedOriginal == null || !uri.equals(originalUri)) {
                            if (cachedOriginal != null) {
                                cachedOriginal.close();
                            }
                            cachedOriginal = PhotoLibrary.read(getContentResolver(), uri, PREVIEW_EDGE,
                                    RawDevelop.NONE);
                            originalUri = uri;
                        }
                        shownPhoto = cachedOriginal;
                    } catch (IOException | OutOfMemoryError ignored) {
                        // 原图解码失败时退回已显影的结果，正常预览不受影响。
                    }
                }
                WatermarkRenderer.Preview image = renderer.renderPreview(shownPhoto.withWatermarkInfo(watermarkInfo),
                        currentStyle, userText, color, text);
                PhotoLibrary.Metadata metadata = cachedPhoto.metadata();
                PhotoWatermarkInfo read = PhotoWatermarkInfo.fromReadValues(
                        metadata.make(), metadata.model(), metadata.parameters(), metadata.captured());
                String caption = getString(R.string.photo_label, position, cachedName);
                String summary = read.summary(cachedName);
                String details = PhotoExif.previewNote(cachedPhoto.metadata().model(), cachedPhoto.metadata().parameters());
                if (cachedPhoto.raw()) {
                    summary = cachedPhoto.decodeKind().label + " · " + cachedPhoto.decodedWidth() + " × "
                            + cachedPhoto.decodedHeight();
                    String rawInfo = summary + "\n解码耗时 " + cachedPhoto.decodeMs() + " ms";
                    details = details.isEmpty() ? rawInfo : rawInfo + "\n" + details;
                }
                if (cachedStyleTile == null) cachedStyleTile = WatermarkStyleGlyph.thumbnail(cachedPhoto.bitmap());
                publishPreview(revision, image, new PreviewDetails(caption, summary, details, read), null, cachedStyleTile);
            } catch (OutOfMemoryError error) {
                showPreviewError(revision, "可用内存不足，无法生成预览");
            } catch (PhotoLibrary.UnreadableRawException | IllegalArgumentException error) {
                showPreviewError(revision, error.getMessage());
            } catch (Exception error) {
                showPreviewError(revision, "无法读取照片，请尝试重新选择");
            }
        }, null);
        worker.execute(previewTask);
    }

    private CollageRenderer.Edit collageEdit(int edge, String userText, ColorAdjustments color) {
        CollageLayout layout = new CollageLayout(edge, selected.size(), collageTemplate,
                collageAspect, groupAspect, collageSpacing, !userText.isEmpty());
        return new CollageRenderer.Edit(layout, userText, fillTiles, color, collagePaper,
                Map.copyOf(tileCrops), currentDevelop());
    }

    private ColorAdjustments currentColor() {
        return tone.color();
    }

    private WatermarkRenderer.TextOptions currentTextOptions(SignaturePlacement.Location location) {
        return new WatermarkRenderer.TextOptions(location.position(), textOpacity, darkFrame, textScale,
                style == WatermarkRenderer.Style.STAMP ? WatermarkText.Content.DEFAULT : textContent,
                textFont, textInk, cardOptions, location.pointOrDefault(), location.onPhotoWithFrame(),
                frameSizeFor(style), dateOnly.isChecked());
    }

    private ExportSizing.FrameSize frameSizeFor(WatermarkRenderer.Style forStyle) {
        WatermarkFrame dimensions = watermarkFrames.get(forStyle.frame);
        return dimensions == null ? forStyle.frame.size : dimensions.size(forStyle.frame);
    }

    private Uri currentPhotoUri() {
        return selected.isEmpty() ? null : selected.get(photoIndex);
    }

    private SignaturePlacement.Location currentSignatureLocation() {
        return signaturePlacement.forPhoto(currentPhotoUri());
    }

    private void refreshOverlayPosition() {
        preview.invalidate();
        fullscreenTonePreview.invalidate();
    }
    private void submitCollagePreview(int revision, CollageRenderer.Edit edit, List<Uri> photos) {
        boolean redevelop = developDirty;
        developDirty = false;
        previewTask = new FutureTask<>(() -> {
            clearCachedPhoto();
            if (redevelop) {
                // 显影参数变了，丢弃全部格子缓存让它们按新参数重新解码。
                retainCollageTiles(Collections.emptyList());
            }
            retainCollageTiles(photos);
            try {
                Bitmap image = CollageRenderer.render(getContentResolver(), photos, edit, collagePreviewTiles,
                        () -> revision != previewRevision);
                Bitmap sample = WatermarkStyleGlyph.thumbnail(collagePreviewTiles.get(photos.get(0)).bitmap());
                Rect area = new Rect(0, 0, image.getWidth(), image.getHeight());
                publishPreview(revision, new WatermarkRenderer.Preview(image, null, area), null, edit.layout(), sample);
            } catch (CancellationException ignored) {
                // 用户已更换照片、签名、模式或顺序，等最新的预览任务。
            } catch (IOException error) {
                showPreviewError(revision, error.getMessage());
            } catch (OutOfMemoryError error) {
                showPreviewError(revision, "可用内存不足，无法生成拼图预览");
            } catch (RuntimeException error) {
                showPreviewError(revision, "无法生成拼图预览");
            }
        }, null);
        worker.execute(previewTask);
    }

    private record PreviewDetails(String caption, String summary, String details, PhotoWatermarkInfo readInfo) {}

    private void publishPreview(int revision, WatermarkRenderer.Preview image, PreviewDetails info,
                                CollageLayout collageLayout, Bitmap sample) {
        runOnUiThread(() -> {
            if (isDestroyed() || isFinishing() || revision != previewRevision) {
                image.bitmap().recycle();
                return;
            }
            preview.show(image.bitmap(), image.overlay(), collageLayout);
            syncFullscreenPreview();
            previewMessage.setVisibility(View.GONE);
            tonePanel.setSample(sample);
            tonePanel.setHistogram(image.bitmap(), image.photoArea());
            if (info != null) {
                photoCaption = info.caption();
                photoDetails = info.details();
                readWatermarkInfo = info.readInfo();
                refreshStampDate();
                boolean missingTime = (style == WatermarkRenderer.Style.STAMP
                        || style == WatermarkRenderer.Style.CALENDAR && !currentSignatureLocation().onPhotoWithFrame()
                        && textContent != WatermarkText.Content.HIDDEN && textContent != WatermarkText.Content.SIGNATURE)
                        && photoWatermarkEdits.getOrDefault(currentPhotoUri(), readWatermarkInfo).captured().isEmpty();
                photoLabel.setText(missingTime ? "缺拍摄时间 · 点此补填" : info.summary());
                if (styleTile != sample) {
                    styleTile = sample;
                    updateStyleTiles();
                }
            }
        });
    }

    private void showPreviewError(int revision, String message) {
        runOnUiThread(() -> {
            if (!isDestroyed() && !isFinishing() && revision == previewRevision) {
                preview.show(null, null, null);
                syncFullscreenPreview();
                photoDetails = "";
                readWatermarkInfo = null;
                refreshStampDate();
                tonePanel.setHistogram(null, null);
                previewMessage.setText(message);
                previewMessage.setVisibility(View.VISIBLE);
            }
        });
    }

    private void startExport() {
        startExport(selected);
    }

    private void startExport(List<Uri> inputs) {
        String userText = signature.getText().toString().trim();
        if (!canPreview()) {
            return;
        }
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(signature.getWindowToken(), 0);
        signature.clearFocus();
        closeFontPicker();
        setOriginalPreview(false);
        invalidatePreview();
        ArrayList<Uri> batch = new ArrayList<>(inputs);
        lastBatch = new ExportBatch<>();
        ColorAdjustments color = currentColor();
        ExportOptions options = new ExportOptions(performance, resolution, format, jpegQuality, keepExif);
        AtomicBoolean cancellation = new AtomicBoolean();
        exportCancellation = cancellation;
        updateSelectionControls();
        progress.setIndeterminate(collageMode);
        progress.setVisibility(View.VISIBLE);
        if (collageMode) {
            setExportStatus("正在生成拼图…");
            long budget = exportBudget(options.performance());
            int edge = options.collageEdge(budget);
            CollageRenderer.Edit edit = collageEdit(edge, userText, color);
            int fallbackEdge = options.collageFallbackEdge(budget);
            // 最高画质先按画布上限出图，内存不足才退回按预算反推的边长。
            CollageRenderer.Edit fallback = fallbackEdge < edge ? collageEdit(fallbackEdge, userText, color) : edit;
            worker.execute(() -> exportCollage(batch, edit, fallback, options, cancellation));
            return;
        }
        SignaturePlacement.Snapshot<Uri> positions = signaturePlacement.snapshot();
        PhotoEdit edit = new PhotoEdit(style, userText, color, currentTextOptions(positions.shared()),
                positions, currentDevelop(), Map.copyOf(photoWatermarkEdits));
        progress.setMax(batch.size());
        progress.setProgress(0);
        setExportStatus(getString(R.string.export_progress, 0, batch.size()));
        worker.execute(() -> exportPhotos(batch, edit, options, cancellation));
    }

    private void exportCollage(List<Uri> photos, CollageRenderer.Edit edit, CollageRenderer.Edit fallback,
                               ExportOptions options, AtomicBoolean cancellation) {
        clearPreviewCaches();
        Bitmap image;
        try {
            try {
                image = CollageRenderer.render(getContentResolver(), photos, edit, null, cancellation::get);
            } catch (OutOfMemoryError error) {
                if (fallback == edit) {
                    throw error;
                }
                // 内存不足才退回按预算反推的边长重试一次，成品可能被缩小。
                image = CollageRenderer.render(getContentResolver(), photos, fallback, null, cancellation::get);
            }
        } catch (CancellationException ignored) {
            finishExport(cancellation, "已取消拼图导出");
            return;
        } catch (IOException error) {
            finishExport(cancellation, error.getMessage());
            return;
        } catch (OutOfMemoryError error) {
            finishExport(cancellation, "设备剩余内存不足，无法生成拼图");
            return;
        } catch (RuntimeException error) {
            finishExport(cancellation, "无法生成拼图");
            return;
        }
        String summary;
        Uri saved = null;
        try {
            if (cancellation.get()) {
                summary = "已取消拼图导出";
            } else {
                saved = PhotoLibrary.saveImage(getContentResolver(), image, "拼图", options, Collections.emptyMap());
                summary = getString(R.string.saved_collage, image.getWidth(), image.getHeight()) + fileSizeLabel(saved)
                        + (photos.stream().anyMatch(uri -> PhotoLibrary.isRaw(getContentResolver(), uri,
                        PhotoLibrary.displayName(getContentResolver(), uri))) ? "\n" + PhotoLibrary.RAW_NOTE : "")
                        + "\n相册 · " + PhotoLibrary.ALBUM_NAME;
            }
        } catch (OutOfMemoryError error) {
            summary = "设备剩余内存不足，无法保存拼图";
        } catch (IOException | RuntimeException error) {
            summary = "拼图保存失败，请检查相册可用空间后重试";
        } finally {
            image.recycle();
        }
        ExportBatch<Uri> resultBatch = new ExportBatch<>();
        if (saved != null) resultBatch.outputs.add(saved);
        finishExport(cancellation, summary, resultBatch, options.format());
    }

    private void exportPhotos(List<Uri> batch, PhotoEdit edit, ExportOptions options, AtomicBoolean cancellation) {
        clearPreviewCaches();
        int completed = 0;
        int failed = 0;
        int downscaled = 0;
        double minReduction = 100.0;
        double maxReduction = 0.0;
        EnumSet<RawFormat.DecodeKind> rawKinds = EnumSet.noneOf(RawFormat.DecodeKind.class);
        long begin = SystemClock.elapsedRealtime();
        ExportBatch<Uri> resultBatch = new ExportBatch<>();
        String lastSize = "";
        for (Uri uri : batch) {
            if (cancellation.get()) {
                break;
            }
            String name = PhotoLibrary.displayName(getContentResolver(), uri);
            try (ExportImage output = renderForExport(uri, edit, options, exportBudget(options.performance()))) {
                Uri result = PhotoLibrary.saveImage(getContentResolver(), output.bitmap(), name, options, output.tags());
                resultBatch.outputs.add(result);
                completed++;
                if (output.decodeKind() != RawFormat.DecodeKind.NONE) {
                    rawKinds.add(output.decodeKind());
                }
                lastSize = getString(R.string.photo_size, output.bitmap().getWidth(), output.bitmap().getHeight());
                double reduction = output.pixelReductionPercent();
                if (reduction > 0) {
                    downscaled++;
                    minReduction = Math.min(minReduction, reduction);
                    maxReduction = Math.max(maxReduction, reduction);
                }
            } catch (Exception | OutOfMemoryError error) {
                failed++;
                String reason = error.getMessage();
                if (!"无法写入拍摄信息".equals(reason) && !(error instanceof PhotoLibrary.UnreadableRawException)) {
                    reason = error instanceof OutOfMemoryError ? "内存不足"
                            : error instanceof IllegalArgumentException ? "格式不支持" : "读取或保存失败";
                }
                resultBatch.fail(uri, name, reason);
            }
            int processed = completed + failed;
            runOnUiThread(() -> {
                if (!isDestroyed() && !isFinishing() && exportCancellation == cancellation) {
                    progress.setProgress(processed);
                    if (!cancellation.get()) {
                        setExportStatus(getString(R.string.export_progress, processed, batch.size()));
                    }
                }
            });
        }
        String reductionNote = "";
        boolean savedRaw = !rawKinds.isEmpty();
        if (downscaled > 0) {
            String min = formatPixelPercent(minReduction);
            String max = formatPixelPercent(maxReduction);
            String amount = min.equals(max) ? min : getString(R.string.pixel_percentage_range, min, max);
            if (completed > 1) {
                reductionNote = "\n" + getString(R.string.downscaled_count, downscaled);
            }
            reductionNote += "\n" + getString(savedRaw ? R.string.decoded_pixel_reduction
                    : R.string.photo_pixel_reduction, amount);
        } else if (completed == 1) {
            reductionNote = "\n" + getString(savedRaw ? R.string.decoded_pixels_unchanged
                    : R.string.photo_pixels_unchanged);
        }
        StringBuilder rawInfo = new StringBuilder();
        for (RawFormat.DecodeKind kind : rawKinds) {
            rawInfo.append('\n').append(kind.label);
        }
        if (savedRaw) {
            rawInfo.append("\n导出耗时 ").append(SystemClock.elapsedRealtime() - begin).append(" ms");
        }
        String summary = (cancellation.get() ? "已取消 · " : "")
                + "已保存 " + completed + " 张"
                + (rawKinds.contains(RawFormat.DecodeKind.JPEG_PREVIEW) ? " · 含内嵌 JPEG" : "")
                + (completed == 1 ? " · " + lastSize + fileSizeLabel(resultBatch.outputs.get(0)) : "")
                + (failed > 0 ? "，失败 " + failed + " 张" : "")
                + reductionNote
                + rawInfo
                + (completed > 0 ? "\n相册 · " + PhotoLibrary.ALBUM_NAME : "");
        finishExport(cancellation, summary, resultBatch, options.format());
    }

    private String fileSizeLabel(Uri uri) {
        long size = PhotoLibrary.fileSize(getContentResolver(), uri);
        return size > 0 ? " · " + Formatter.formatShortFileSize(this, size) : "";
    }

    private String formatPixelPercent(double percent) {
        if (percent < 0.1) {
            return getString(R.string.pixel_percentage_under_point_one);
        }
        if (percent > 99.9) {
            return getString(R.string.pixel_percentage_over_ninety_nine);
        }
        return getString(R.string.pixel_percentage, percent);
    }

    private record PhotoEdit(WatermarkRenderer.Style style, String signature, ColorAdjustments color,
                             WatermarkRenderer.TextOptions text, SignaturePlacement.Snapshot<Uri> positions,
                             RawDevelop develop, Map<Uri, PhotoWatermarkInfo> watermarkEdits) {}

    private ExportImage renderForExport(Uri uri, PhotoEdit edit, ExportOptions options, long budget) throws IOException {
        long firstPass = options.firstPassBudget(budget);
        if (firstPass != budget) {
            try {
                // 最高画质首试不按预算缩小，保持原分辨率；内存不足才退回真实预算（成品可能被缩小）。
                return renderExportImage(uri, edit, firstPass, options.photoEdge());
            } catch (OutOfMemoryError ignored) {
                // 落到下面的按真实预算重试。
            }
        }
        try {
            return renderExportImage(uri, edit, budget, options.photoEdge());
        } catch (OutOfMemoryError error) {
            long retryBudget = Math.max(ExportSizing.MIN_BUDGET, budget / 2);
            if (retryBudget >= budget) {
                throw error;
            }
            // 写入相册之前才允许按更小预算重试。
            return renderExportImage(uri, edit, retryBudget, options.photoEdge());
        }
    }

    private ExportImage renderExportImage(Uri uri, PhotoEdit edit, long budget, int edgeLimit) throws IOException {
        try (PhotoLibrary.Photo photo = PhotoLibrary.readForExport(getContentResolver(), uri,
                edit.text().frameSizeFor(edit.style()), budget, edgeLimit, edit.develop())) {
            WatermarkRenderer.TextOptions text = edit.text().at(edit.positions().forPhoto(uri));
            PhotoLibrary.Photo rendered = photo.withWatermarkInfo(edit.watermarkEdits().get(uri));
            Bitmap bitmap = renderer.render(rendered, edit.style(), edit.signature(), edit.color(), text, true);
            return new ExportImage(bitmap, photo.pixelReductionPercent(), photo.metadata().shootingTags(), photo.decodeKind());
        }
    }

    private record ExportImage(Bitmap bitmap, double pixelReductionPercent,
                               Map<String, String> tags, RawFormat.DecodeKind decodeKind) implements AutoCloseable {
        @Override
        public void close() {
            bitmap.recycle();
        }
    }

    private void finishExport(AtomicBoolean cancellation, String summary) {
        finishExport(cancellation, summary, new ExportBatch<>(), format);
    }

    private void finishExport(AtomicBoolean cancellation, String summary, ExportBatch<Uri> batch,
                              ExportOptions.Format exportFormat) {
        runOnUiThread(() -> {
            if (!isDestroyed() && !isFinishing() && exportCancellation == cancellation) {
                exportCancellation = null;
                progress.setVisibility(View.GONE);
                setExportStatus(summary);
                lastBatch = batch;
                lastOutputFormat = exportFormat;
                updateSelectionControls();
                schedulePreview(false);
            }
        });
    }

    private void shareLastExport() {
        List<Uri> lastOutputs = lastBatch.outputs;
        if (lastOutputs.isEmpty() || exportCancellation != null) {
            return;
        }
        boolean multiple = lastOutputs.size() > 1;
        Intent send = new Intent(multiple ? Intent.ACTION_SEND_MULTIPLE : Intent.ACTION_SEND)
                .setType(lastOutputFormat.mime)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        ClipData clip = ClipData.newUri(getContentResolver(), "照片水印", lastOutputs.get(0));
        if (multiple) {
            for (int i = 1; i < lastOutputs.size(); i++) {
                clip.addItem(new ClipData.Item(lastOutputs.get(i)));
            }
            send.putParcelableArrayListExtra(Intent.EXTRA_STREAM, new ArrayList<>(lastOutputs));
        } else {
            send.putExtra(Intent.EXTRA_STREAM, lastOutputs.get(0));
        }
        send.setClipData(clip);
        try {
            startActivity(Intent.createChooser(send, "分享成品"));
        } catch (ActivityNotFoundException error) {
            setExportStatus("这台设备没有可用的分享应用");
        }
    }

    private void clearPreviewCaches() {
        clearCachedPhoto();
        retainCollageTiles(Collections.emptyList());
    }

    private void retainCollageTiles(List<Uri> photos) {
        var entries = collagePreviewTiles.entrySet().iterator();
        while (entries.hasNext()) {
            var entry = entries.next();
            if (!photos.contains(entry.getKey())) {
                entry.getValue().bitmap().recycle();
                entries.remove();
            }
        }
    }

    private void clearCachedPhoto() {
        if (cachedPhoto != null) {
            cachedStyleTile = null;
            cachedPhoto.close();
            cachedPhoto = null;
            cachedUri = null;
            cachedName = null;
        }
        if (cachedOriginal != null) {
            cachedOriginal.close();
            cachedOriginal = null;
            originalUri = null;
        }
    }

    @Override
    protected void onDestroy() {
        if (cameraPage != null) closeCamera();
        invalidatePreview();
        clearSignatureUndo();
        preview.removeCallbacks(developTask);
        thumbnailStrip.close();
        folderBrowser.close();
        if (exportCancellation != null) {
            exportCancellation.set(true);
        }
        worker.execute(this::clearPreviewCaches);
        worker.shutdown();
        super.onDestroy();
    }

    private String photoPosition() {
        return getString(R.string.photo_position, photoIndex + 1, selected.size());
    }

    private class OverlayPreviewImage extends ImageView {
        protected final RectF photoBox = new RectF();
        protected WatermarkRenderer.Overlay overlay;
        protected Bitmap bitmap;

        OverlayPreviewImage() {
            super(MainActivity.this);
        }

        void show(Bitmap image, WatermarkRenderer.Overlay textOverlay) {
            overlay = textOverlay;
            bitmap = image;
            if (image == null) setImageDrawable(null);
            else setImageBitmap(image);
            invalidate();
        }

        boolean locatePhoto() {
            if (bitmap == null || getDrawable() == null || getWidth() == 0 || getHeight() == 0) return false;
            photoBox.set(getDrawable().getBounds());
            getImageMatrix().mapRect(photoBox);
            photoBox.offset(getPaddingLeft(), getPaddingTop());
            return !photoBox.isEmpty();
        }

        SignaturePlacement.Location signatureLocation() {
            return currentSignatureLocation();
        }

        @Override protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            if (overlay == null || originalPreview || collageMode || !style.supportsTextOptions()
                    || style.hasTextFooter() && !currentSignatureLocation().onPhotoWithFrame() || !locatePhoto()) {
                return;
            }
            canvas.save();
            canvas.clipRect(photoBox);
            canvas.translate(photoBox.left, photoBox.top);
            canvas.scale(photoBox.width() / bitmap.getWidth(), photoBox.height() / bitmap.getHeight());
            SignaturePlacement.Location location = signatureLocation();
            overlay.draw(canvas, location.position(), location.pointOrDefault());
            canvas.restore();
        }
    }

    private final class PreviewImage extends OverlayPreviewImage {
        private final Paint outline = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint dragOutline = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint dragGuide = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF dragBox = new RectF();
        private final RectF dragArea = new RectF();
        private int signaturePointer = -1;
        private float signatureLastX;
        private float signatureLastY;
        private boolean signatureMoved;
        private WatermarkText.Point signatureDragPoint;
        private final int touchSlop;
        private final ScaleGestureDetector pinch;
        private CollageLayout layout;
        private int tile = -1;
        private Uri gesturePhoto;
        private CollageUndo.State<Uri> beforeGesture;
        private float lastX;
        private float lastY;
        private boolean dragged;
        private long lastInteractiveFrame;

        PreviewImage() {
            outline.setStyle(Paint.Style.STROKE);
            outline.setStrokeWidth(dp(2.5f));
            outline.setColor(colors.accent);
            dragOutline.setStyle(Paint.Style.STROKE);
            dragOutline.setStrokeWidth(dp(1));
            dragOutline.setColor(colors.onViewfinder);
            dragOutline.setShadowLayer(dp(2), 0f, 0f, colors.viewfinder);
            dragOutline.setPathEffect(new DashPathEffect(new float[]{dp(4), dp(3)}, 0));
            dragGuide.setColor(colors.onViewfinder);
            dragGuide.setStrokeWidth(dp(1));
            dragGuide.setShadowLayer(dp(1.5f), 0f, 0f, colors.viewfinder);
            dragGuide.setPathEffect(new DashPathEffect(new float[]{dp(5), dp(4)}, 0));
            touchSlop = ViewConfiguration.get(MainActivity.this).getScaledTouchSlop();
            pinch = new ScaleGestureDetector(MainActivity.this, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
                @Override public boolean onScale(ScaleGestureDetector detector) {
                    if (gesturePhoto == null) {
                        return false;
                    }
                    CollageLayout.Crop old = tileCrops.getOrDefault(gesturePhoto, CollageLayout.Crop.DEFAULT);
                    saveCrop(new CollageLayout.Crop(old.x(), old.y(), old.zoom() * detector.getScaleFactor()));
                    return true;
                }
            });
            pinch.setQuickScaleEnabled(false);
        }

        void highlightTile(int index) {
            tile = index;
            invalidate();
        }

        void show(Bitmap bitmap, WatermarkRenderer.Overlay textOverlay, CollageLayout collageLayout) {
            cancelSignatureDrag();
            layout = collageLayout;
            super.show(bitmap, textOverlay);
        }

        @Override
        public boolean onTouchEvent(MotionEvent event) {
            if (handleSignatureDrag(event)) return true;
            if (!collageMode || exportCancellation != null || layout == null || getDrawable() == null) {
                return super.onTouchEvent(event);
            }
            int action = event.getActionMasked();
            if (action == MotionEvent.ACTION_DOWN) {
                float scale = layoutScale();
                float x = (event.getX() - (getWidth() - layout.width() * scale) / 2) / scale;
                float y = (event.getY() - (getHeight() - layout.height() * scale) / 2) / scale;
                int index = layout.tileAt(x, y);
                gesturePhoto = null;
                beforeGesture = null;
                if (index >= 0 && index < selected.size()) {
                    gesturePhoto = selected.get(index);
                    photoIndex = index;
                    beforeGesture = collageState();
                    updateSelectionControls();
                }
                lastX = event.getX();
                lastY = event.getY();
                dragged = false;
            }
            pinch.onTouchEvent(event);
            if (action == MotionEvent.ACTION_MOVE && gesturePhoto != null && event.getPointerCount() == 1) {
                float dx = event.getX() - lastX;
                float dy = event.getY() - lastY;
                if (dragged || Math.abs(dx) + Math.abs(dy) >= touchSlop) {
                    dragged = true;
                    CollageLayout.Crop old = tileCrops.getOrDefault(gesturePhoto, CollageLayout.Crop.DEFAULT);
                    CollageLayout.Box box = layout.tile(photoIndex);
                    float scale = layoutScale();
                    saveCrop(new CollageLayout.Crop(old.x() - 2 * dx / Math.max(1, box.width() * scale),
                            old.y() - 2 * dy / Math.max(1, box.height() * scale), old.zoom()));
                    lastX = event.getX();
                    lastY = event.getY();
                }
            } else if (action == MotionEvent.ACTION_POINTER_UP) {
                int remaining = event.getActionIndex() == 0 ? 1 : 0;
                lastX = event.getX(remaining);
                lastY = event.getY(remaining);
                dragged = true;
            } else if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
                if (action == MotionEvent.ACTION_UP && gesturePhoto != null && !dragged) {
                    performClick();
                }
                if (gesturePhoto != null && tileCrops.containsKey(gesturePhoto)) {
                    collageUndo.record(beforeGesture, collageState());
                    undoCollage.setEnabled(collageUndo.canUndo());
                    schedulePreview(false, 0);
                }
                gesturePhoto = null;
                beforeGesture = null;
            }
            return true;
        }

        private boolean canDragSignature() {
            return !collageMode && !originalPreview && exportCancellation == null && style.supportsTextOptions()
                    && (!style.hasTextFooter() || currentSignatureLocation().onPhotoWithFrame())
                    && activeTool == EditorTool.TEXT && textTab == TextTab.POSITION
                    && currentSignatureLocation().position() == WatermarkText.Position.CUSTOM
                    && overlay != null && locatePhoto();
        }

        @Override SignaturePlacement.Location signatureLocation() {
            return signatureDragPoint == null ? super.signatureLocation()
                    : new SignaturePlacement.Location(WatermarkText.Position.CUSTOM, signatureDragPoint,
                            currentSignatureLocation().onPhotoWithFrame());
        }

        private void locateSignature() {
            overlay.customBounds(dragBox, signatureLocation().pointOrDefault());
            overlay.photoBounds(dragArea);
            float xScale = photoBox.width() / bitmap.getWidth();
            float yScale = photoBox.height() / bitmap.getHeight();
            dragArea.set(photoBox.left + dragArea.left * xScale, photoBox.top + dragArea.top * yScale,
                    photoBox.left + dragArea.right * xScale, photoBox.top + dragArea.bottom * yScale);
            dragBox.set(dragArea.left + dragBox.left * xScale, dragArea.top + dragBox.top * yScale,
                    dragArea.left + dragBox.right * xScale, dragArea.top + dragBox.bottom * yScale);
        }

        private boolean handleSignatureDrag(MotionEvent event) {
            int action = event.getActionMasked();
            if (action == MotionEvent.ACTION_DOWN) {
                if (!canDragSignature()) return false;
                locateSignature();
                if (!dragArea.contains(event.getX(), event.getY())) return false;
                dragBox.inset(-Math.max(dp(8), (dp(48) - dragBox.width()) / 2),
                        -Math.max(dp(8), (dp(48) - dragBox.height()) / 2));
                if (!dragBox.contains(event.getX(), event.getY())) return false;
                clearSignatureUndo();
                signaturePointer = event.getPointerId(0);
                signatureLastX = event.getX();
                signatureLastY = event.getY();
                signatureMoved = false;
                signatureDragPoint = currentSignatureLocation().pointOrDefault();
                getParent().requestDisallowInterceptTouchEvent(true);
                dismissSignatureKeyboard();
                return true;
            }
            if (signaturePointer == -1) return false;
            int index = event.findPointerIndex(signaturePointer);
            if (!canDragSignature() || index < 0 || action == MotionEvent.ACTION_CANCEL
                    || action == MotionEvent.ACTION_POINTER_DOWN) {
                cancelSignatureDrag();
                return true;
            }
            if (action == MotionEvent.ACTION_MOVE || action == MotionEvent.ACTION_UP) {
                float x = event.getX(index);
                float y = event.getY(index);
                float dx = x - signatureLastX;
                float dy = y - signatureLastY;
                if (signatureMoved || Math.abs(dx) + Math.abs(dy) >= touchSlop) {
                    signatureDragPoint = overlay.travel().move(signatureDragPoint,
                            dx * bitmap.getWidth() / photoBox.width(),
                            dy * bitmap.getHeight() / photoBox.height());
                    signatureLastX = x;
                    signatureLastY = y;
                    signatureMoved = true;
                    invalidate();
                }
            }
            if (action == MotionEvent.ACTION_UP) {
                if (signatureMoved && !signatureDragPoint.equals(currentSignatureLocation().pointOrDefault())) {
                    var change = signaturePlacement.set(currentPhotoUri(), signatureLocation());
                    savePreferences();
                    offerSignatureUndo(change);
                    refreshOverlayPosition();
                }
                if (!signatureMoved) performClick();
                cancelSignatureDrag();
            }
            return true;
        }

        private void cancelSignatureDrag() {
            if (signaturePointer == -1) return;
            signaturePointer = -1;
            signatureDragPoint = null;
            if (getParent() != null) getParent().requestDisallowInterceptTouchEvent(false);
            invalidate();
        }

        private void saveCrop(CollageLayout.Crop crop) {
            tileCrops.put(gesturePhoto, crop);
            resetCrop.setEnabled(true);
            long now = SystemClock.uptimeMillis();
            if (now - lastInteractiveFrame >= 80) {
                lastInteractiveFrame = now;
                schedulePreview(false, 0);
            }
        }

        @Override
        public boolean performClick() {
            return super.performClick();
        }

        private float layoutScale() {
            return Math.min((float) getWidth() / layout.width(), (float) getHeight() / layout.height());
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            if (canDragSignature()) {
                locateSignature();
                dragBox.inset(-dp(3), -dp(3));
                canvas.save();
                canvas.clipRect(dragArea);
                if (signatureDragPoint != null && signatureMoved) drawSignatureGuides(canvas);
                canvas.drawRoundRect(dragBox, dp(3), dp(3), dragOutline);
                canvas.restore();
            }
            if (tile < 0 || layout == null || getDrawable() == null) {
                return;
            }
            float scale = layoutScale();
            float x = (getWidth() - layout.width() * scale) / 2;
            float y = (getHeight() - layout.height() * scale) / 2;
            CollageLayout.Box box = layout.tile(tile);
            canvas.drawRect(x + box.left() * scale, y + box.top() * scale,
                    x + box.right() * scale, y + box.bottom() * scale, outline);
        }

        private void drawSignatureGuides(Canvas canvas) {
            float centerX = dragArea.centerX();
            float centerY = dragArea.centerY();
            float tolerance = dp(6);
            canvas.save();
            canvas.clipOutRect(dragBox);
            if (WatermarkText.nearGuide(dragBox.centerX(), centerX, tolerance)) {
                canvas.drawLine(centerX, dragArea.top, centerX, dragArea.bottom, dragGuide);
            }
            if (WatermarkText.nearGuide(dragBox.centerY(), centerY, tolerance)) {
                canvas.drawLine(dragArea.left, centerY, dragArea.right, centerY, dragGuide);
            }
            canvas.restore();
        }
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        return row;
    }

    private HorizontalScrollView horizontalStrip() {
        HorizontalScrollView strip = new HorizontalScrollView(this);
        strip.setHorizontalScrollBarEnabled(false);
        return strip;
    }

    private final class ThumbnailStrip extends HorizontalScrollView {
        private final LinearLayout strip = row();
        private final Button add = chipButton("＋", 24);
        private final ArrayList<FrameLayout> tiles = new ArrayList<>();
        private final ExecutorService loader = Executors.newSingleThreadExecutor();
        private final LruCache<Uri, Bitmap> cache = new LruCache<>(60);
        private List<Uri> photos = List.of();
        private CancellationSignal loadSignal;
        private int activeIndex = -1;

        ThumbnailStrip() {
            super(MainActivity.this);
            setHorizontalScrollBarEnabled(false);
            setContentDescription("已选照片");
            setClipToPadding(false);
            setPadding(dp(12), 0, dp(12), 0);
            strip.setGravity(Gravity.CENTER_VERTICAL);
            add.setContentDescription("追加照片");
            add.setOnClickListener(v -> pickPhotos(APPEND_PHOTOS));
            addView(strip, new HorizontalScrollView.LayoutParams(-2, -1));
        }

        void update(List<Uri> selectedPhotos, int selectedIndex, boolean editing, int limit) {
            setVisibility(selectedPhotos.isEmpty() ? View.GONE : View.VISIBLE);
            if (!photos.equals(selectedPhotos)) {
                rebuild(selectedPhotos);
                activeIndex = -1;
            }
            for (int index = 0; index < tiles.size(); index++) {
                FrameLayout tile = tiles.get(index);
                boolean active = index == selectedIndex;
                tile.setSelected(active);
                tile.setEnabled(editing);
                tile.setBackground(shape(active ? colors.accent : colors.canvas, active ? colors.accent : colors.border, 9));
            }
            add.setVisibility(selectedPhotos.size() < limit ? View.VISIBLE : View.GONE);
            add.setEnabled(editing);
            if (selectedIndex != activeIndex && selectedIndex < tiles.size()) {
                activeIndex = selectedIndex;
                revealSelected();
            }
        }

        void revealSelected() {
            if (activeIndex >= 0 && activeIndex < tiles.size()) {
                FrameLayout tile = tiles.get(activeIndex);
                post(() -> {
                    if (tile.getParent() == strip) {
                        int start = getScrollX();
                        if (tile.getLeft() < start || tile.getRight() + dp(24) > start + getWidth()) {
                            smoothScrollTo(Math.max(0, tile.getLeft() - dp(6)), 0);
                        }
                    }
                });
            }
        }

        private void rebuild(List<Uri> selectedPhotos) {
            if (loadSignal != null) loadSignal.cancel();
            CancellationSignal signal = new CancellationSignal();
            loadSignal = signal;
            photos = List.copyOf(selectedPhotos);
            strip.removeAllViews();
            tiles.clear();
            for (int index = 0; index < photos.size(); index++) {
                int position = index;
                FrameLayout tile = new FrameLayout(MainActivity.this);
                tile.setPadding(dp(3), dp(3), dp(3), dp(3));
                tile.setFocusable(true);
                tile.setContentDescription("查看第 " + (index + 1) + " 张照片");
                tile.setOnClickListener(v -> selectPhoto(position));
                TextView fallback = text(Integer.toString(index + 1), 12, colors.muted);
                fallback.setGravity(Gravity.CENTER);
                tile.addView(fallback, new FrameLayout.LayoutParams(-1, -1));
                ImageView image = new ImageView(MainActivity.this);
                image.setScaleType(ImageView.ScaleType.CENTER_CROP);
                image.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                tile.addView(image, new FrameLayout.LayoutParams(-1, -1));
                Uri uri = photos.get(index);
                Bitmap cached = cache.get(uri);
                if (cached != null) {
                    image.setImageBitmap(cached);
                } else {
                    loader.execute(() -> loadThumbnail(uri, image, signal));
                }
                LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(dp(52), dp(48));
                params.rightMargin = dp(6);
                strip.addView(tile, params);
                tiles.add(tile);
            }
            strip.addView(add, new LinearLayout.LayoutParams(dp(48), dp(48)));
        }

        private void loadThumbnail(Uri uri, ImageView image, CancellationSignal signal) {
            if (signal.isCanceled()) return;
            try {
                Bitmap thumbnail = getContentResolver().loadThumbnail(uri, new Size(112, 112), signal);
                cache.put(uri, thumbnail);
                image.post(() -> {
                    if (!signal.isCanceled()) image.setImageBitmap(thumbnail);
                });
            } catch (IOException | RuntimeException ignored) {
                // 提供方没有缩略图时，继续用编号定位。
            }
        }

        void close() {
            if (loadSignal != null) loadSignal.cancel();
            loader.shutdownNow();
            cache.evictAll();
        }
    }

    private final class ToolPanelScroll extends ScrollView {
        private int viewportHeight = getResources().getConfiguration().screenHeightDp;

        ToolPanelScroll() {
            super(MainActivity.this);
        }

        void setViewportHeight(int height) {
            if (viewportHeight != height) {
                viewportHeight = height;
                requestLayout();
            }
        }

        @Override protected void onMeasure(int widthSpec, int heightSpec) {
            float density = getResources().getDisplayMetrics().density;
            int available = MeasureSpec.getMode(heightSpec) == MeasureSpec.UNSPECIFIED
                    ? Integer.MAX_VALUE : (int) (MeasureSpec.getSize(heightSpec) / density);
            int height = activeTool == EditorTool.TEXT && textPagesHost.getVisibility() == View.VISIBLE
                    ? EditorTool.textPanelHeight(viewportHeight, available,
                            textTab == TextTab.POSITION && signatureScope.getVisibility() == View.VISIBLE)
                    : EditorTool.panelHeight(activeTool, toneMode, toneExpanded, viewportHeight, available);
            int limit = dp(height);
            if (activeTool == EditorTool.FILTER) {
                toolPanels.get(EditorTool.FILTER).getLayoutParams().height = limit;
                super.onMeasure(widthSpec, MeasureSpec.makeMeasureSpec(limit, MeasureSpec.EXACTLY));
                return;
            }
            boolean compact = activeTool == EditorTool.FRAME
                    || activeTool == EditorTool.TEXT && (collageMode || !style.supportsTextOptions());
            int mode = canPreview() && !compact ? MeasureSpec.EXACTLY : MeasureSpec.AT_MOST;
            super.onMeasure(widthSpec, MeasureSpec.makeMeasureSpec(limit, mode));
        }
    }

    private final class ChipStrip<T extends Enum<T>> extends HorizontalScrollView {
        private final Button[] choices;

        ChipStrip(T[] values, T selected, Function<T, String> label, Consumer<T> onSelect) {
            super(MainActivity.this);
            setHorizontalScrollBarEnabled(false);
            LinearLayout buttons = row();
            choices = new Button[values.length];
            for (T value : values) {
                Button chip = chipButton(label.apply(value), 14);
                chip.setPadding(dp(13), 0, dp(13), 0);
                chip.setBackground(chipBackground(13, true));
                chip.setOnClickListener(v -> {
                    select(value);
                    onSelect.accept(value);
                });
                LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -1);
                params.rightMargin = dp(5);
                buttons.addView(chip, params);
                choices[value.ordinal()] = chip;
            }
            addView(buttons, new HorizontalScrollView.LayoutParams(-2, -1));
            select(selected);
        }

        void select(T value) {
            for (int index = 0; index < choices.length; index++) {
                choices[index].setSelected(index == value.ordinal());
            }
        }

        void setChoicesEnabled(boolean enabled) {
            for (Button choice : choices) {
                choice.setEnabled(enabled);
            }
        }
    }

    private final class TemplateCard extends LinearLayout {
        private final CollageLayout.Template template;
        private final View diagram;
        private final TextView label;
        private CollageLayout layout;
        private int count;
        private CollageLayout.Aspect shownGroupAspect;

        TemplateCard(CollageLayout.Template template) {
            super(MainActivity.this);
            this.template = template;
            setOrientation(VERTICAL);
            setGravity(Gravity.CENTER);
            setFocusable(true);
            setContentDescription("拼图模板：" + template.label);
            setBackground(chipBackground(13, true));
            diagram = new View(MainActivity.this) {
                private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

                @Override protected void onDraw(Canvas canvas) {
                    if (layout == null) {
                        return;
                    }
                    float scale = Math.min((float) getWidth() / layout.width(),
                            (float) getHeight() / layout.height());
                    float x = (getWidth() - scale * layout.width()) / 2;
                    float y = (getHeight() - scale * layout.height()) / 2;
                    float inset = dp(1.6f);
                    paint.setColor(TemplateCard.this.isSelected() ? colors.accent : colors.muted);
                    for (int i = 0; i < count; i++) {
                        CollageLayout.Box tile = layout.tile(i);
                        canvas.drawRoundRect(x + tile.left() * scale + inset, y + tile.top() * scale + inset,
                                x + tile.right() * scale - inset, y + tile.bottom() * scale - inset,
                                dp(2), dp(2), paint);
                    }
                }
            };
            diagram.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            addView(diagram, new LinearLayout.LayoutParams(dp(55), dp(46)));
            label = text(template.label, 12, colors.muted);
            label.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            addView(label, new LinearLayout.LayoutParams(-2, -2));
        }

        void update(int count, boolean selected, boolean enabled) {
            if (this.count != count || shownGroupAspect != groupAspect) {
                this.count = count;
                shownGroupAspect = groupAspect;
                layout = new CollageLayout(160, count, template, CollageLayout.Aspect.AUTO,
                        shownGroupAspect, CollageLayout.Spacing.TIGHT, false);
            }
            setEnabled(enabled);
            setSelected(selected);
            label.setTextColor(selected ? colors.accent : colors.muted);
            diagram.invalidate();
        }

        @Override public CharSequence getAccessibilityClassName() {
            return Button.class.getName();
        }
    }

    private TextView text(String value, int size, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        return view;
    }

    private Button button(String value, boolean primary, int size) {
        Button button = new Button(this);
        styleButton(button, value, primary, size);
        return button;
    }

    private void styleButton(Button button, String value, boolean primary, int size) {
        button.setText(value);
        button.setAllCaps(false);
        button.setTextSize(size);
        button.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        button.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},
                new int[]{}}, new int[]{colors.muted, primary ? colors.onAccent : colors.accent}));
        button.setStateListAnimator(null);
        button.setPadding(dp(4), 0, dp(4), 0);
        button.setMinWidth(0);
        button.setMinHeight(0);
        button.setMinimumWidth(0);
        button.setMinimumHeight(0);
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{-android.R.attr.state_enabled}, shape(colors.surface, colors.border, 12));
        states.addState(new int[]{}, ripple(primary ? colors.accent : colors.surface, primary ? colors.accent : colors.border,
                primary ? 16 : 12));
        button.setBackground(states);
    }

    private Button chipButton(String title, int size) {
        Button chip = new Button(this);
        styleChip(chip, title, size);
        return chip;
    }

    private void styleChip(Button chip, String title, int size) {
        styleButton(chip, title, false, size);
        chip.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},
                new int[]{android.R.attr.state_selected}, new int[]{}}, new int[]{colors.muted, colors.accent, colors.ink}));
        chip.setSingleLine();
        chip.setBackground(chipBackground(13, false));
    }

    private StateListDrawable chipBackground(int radius, boolean outlined) {
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_selected},
                ripple(colors.selected, outlined ? colors.accent : colors.selected, radius));
        states.addState(new int[]{}, ripple(outlined ? colors.canvas : colors.surface, outlined ? colors.border : colors.surface, radius));
        return states;
    }

    private RippleDrawable ripple(int fill, int border, int radius) {
        return new RippleDrawable(ColorStateList.valueOf(colors.ripple), shape(fill, border, radius), null);
    }

    private GradientDrawable shape(int fill, int border, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setCornerRadius(dp(radius));
        drawable.setStroke(dp(1), border);
        return drawable;
    }

    private LinearLayout.LayoutParams spaced(int height, int top) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, height);
        params.topMargin = dp(top);
        return params;
    }

    private int dp(float value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
