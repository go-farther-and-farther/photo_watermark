package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;

// 曲线视图通过代码创建，构造时绑定编辑回调。
@SuppressLint("ViewConstructor")
final class CurveEditorView extends View {
    private final EditorAppearance.Palette colors;

    interface Listener {
        void started();
        void changed(ToneCurves.Curve curve);
        void selectionChanged();
        void finished();
    }

    private final Listener listener;
    private final RectF plot = new RectF();
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float touchSlop;
    private ToneCurves.Curve curve = ToneCurves.Curve.IDENTITY;
    private int color;
    private int selected = -1;
    private int pointer = MotionEvent.INVALID_POINTER_ID;
    private boolean moved;
    private float downX;
    private float downY;

    CurveEditorView(Context context, EditorAppearance.Palette colors, Listener listener) {
        super(context);
        this.colors = colors;
        color = colors.accent;
        this.listener = listener;
        touchSlop = ViewConfiguration.get(context).getScaledTouchSlop();
        setContentDescription("RGB 点曲线");
    }

    void show(ToneCurves.Curve value, int ink) {
        if (!value.equals(curve) || color != ink) selected = -1;
        curve = value;
        color = ink;
        invalidate();
    }

    ToneCurves.Point selectedPoint() {
        return selected < 0 ? null : curve.points().get(selected);
    }

    boolean canRemove() {
        return selected > 0 && selected < curve.points().size() - 1;
    }

    void removeSelected() {
        if (canRemove()) update(curve.remove(selected), -1);
    }

    @Override protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
        float margin = dp(10);
        plot.set(margin, margin, width - margin, height - margin);
    }

    @Override protected void onDraw(Canvas canvas) {
        if (plot.isEmpty()) return;
        paint.setColor(colors.border);
        paint.setStrokeWidth(dp(1));
        for (int i = 0; i <= 4; i++) {
            float x = plot.left + plot.width() * i / 4;
            float y = plot.top + plot.height() * i / 4;
            canvas.drawLine(x, plot.top, x, plot.bottom, paint);
            canvas.drawLine(plot.left, y, plot.right, y, paint);
        }
        paint.setColor(colors.muted);
        canvas.drawLine(plot.left, plot.bottom, plot.right, plot.top, paint);
        paint.setColor(color);
        paint.setStrokeWidth(dp(2));
        for (int i = 1; i < curve.points().size(); i++) {
            ToneCurves.Point a = curve.points().get(i - 1);
            ToneCurves.Point b = curve.points().get(i);
            canvas.drawLine(atX(a.x()), atY(a.y()), atX(b.x()), atY(b.y()), paint);
        }
        for (int i = 0; i < curve.points().size(); i++) {
            ToneCurves.Point point = curve.points().get(i);
            float x = atX(point.x()), y = atY(point.y());
            paint.setColor(color);
            canvas.drawCircle(x, y, dp(i == selected ? 6 : 4.5f), paint);
            paint.setColor(colors.surface);
            canvas.drawCircle(x, y, dp(i == selected ? 4.5f : 3), paint);
            if (i == selected) {
                paint.setColor(color);
                canvas.drawCircle(x, y, dp(3), paint);
            }
        }
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
            if (!isEnabled() || plot.isEmpty()) return false;
            pointer = event.getPointerId(0);
            moved = false;
            downX = event.getX();
            downY = event.getY();
            getParent().requestDisallowInterceptTouchEvent(true);
            listener.started();
            int nearest = pointAt(downX, downY);
            if (nearest >= 0) {
                update(curve, nearest);
            } else {
                int x = Math.max(1, Math.min(254, inputAt(downX)));
                ToneCurves.Curve next = curve.insert(x, outputAt(downY));
                int index = 1;
                while (index < next.points().size() - 1 && next.points().get(index).x() < x) index++;
                update(next, next.points().get(index).x() == x ? index : -1);
            }
            return true;
        }
        if (pointer == MotionEvent.INVALID_POINTER_ID) return false;
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_MOVE -> {
                int index = event.findPointerIndex(pointer);
                if (index >= 0 && selected >= 0) {
                    float x = event.getX(index), y = event.getY(index);
                    moved |= Math.hypot(x - downX, y - downY) > touchSlop;
                    if (moved) update(curve.move(selected, inputAt(x), outputAt(y)), selected);
                }
            }
            case MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                finish();
                if (event.getActionMasked() == MotionEvent.ACTION_UP && !moved) performClick();
            }
            case MotionEvent.ACTION_POINTER_UP -> {
                if (event.getPointerId(event.getActionIndex()) == pointer) finish();
            }
            default -> {}
        }
        return true;
    }

    @Override public boolean performClick() {
        return super.performClick();
    }

    private void finish() {
        pointer = MotionEvent.INVALID_POINTER_ID;
        getParent().requestDisallowInterceptTouchEvent(false);
        listener.finished();
    }

    private void update(ToneCurves.Curve value, int index) {
        boolean changed = !curve.equals(value);
        if (!changed && selected == index) return;
        curve = value;
        selected = index;
        if (changed) listener.changed(value);
        listener.selectionChanged();
        invalidate();
    }

    private int pointAt(float x, float y) {
        double best = dp(20);
        int index = -1;
        for (int i = 0; i < curve.points().size(); i++) {
            ToneCurves.Point point = curve.points().get(i);
            double distance = Math.hypot(atX(point.x()) - x, atY(point.y()) - y);
            if (distance < best) {
                best = distance;
                index = i;
            }
        }
        return index;
    }

    private float atX(int value) { return plot.left + plot.width() * value / 255f; }
    private float atY(int value) { return plot.bottom - plot.height() * value / 255f; }
    private int inputAt(float x) { return Math.round(255 * (x - plot.left) / plot.width()); }
    private int outputAt(float y) { return Math.round(255 * (plot.bottom - y) / plot.height()); }
    private float dp(float value) { return value * getResources().getDisplayMetrics().density; }
}
