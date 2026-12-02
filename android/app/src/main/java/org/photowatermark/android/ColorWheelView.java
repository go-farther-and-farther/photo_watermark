package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.graphics.SweepGradient;
import android.view.MotionEvent;
import android.view.View;

// 色轮通过代码创建，构造时绑定颜色回调。
@SuppressLint("ViewConstructor")
final class ColorWheelView extends View {
    interface Listener {
        void started();
        void picked(int hue, int saturation);
        void finished();
    }

    private final Paint huePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint saturationPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint marker = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Listener listener;
    private float centerX;
    private float centerY;
    private float radius;
    private int hue;
    private int saturation;
    private int markerColor = Color.WHITE;

    ColorWheelView(Context context, Listener listener) {
        super(context);
        this.listener = listener;
        setContentDescription("颜色分级色轮");
    }

    void show(int hue, int saturation) {
        this.hue = hue;
        this.saturation = saturation;
        markerColor = Color.HSVToColor(new float[]{hue % 360, saturation / 100f, 1});
        invalidate();
    }

    @Override protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
        centerX = width / 2f;
        centerY = height / 2f;
        radius = Math.max(0, Math.min(centerX, centerY) - dp(7));
        if (radius == 0) return;
        huePaint.setShader(new SweepGradient(centerX, centerY,
                new int[]{Color.RED, Color.YELLOW, Color.GREEN, Color.CYAN, Color.BLUE, Color.MAGENTA, Color.RED},
                null));
        saturationPaint.setShader(new RadialGradient(centerX, centerY, radius,
                Color.WHITE, 0x00ffffff, Shader.TileMode.CLAMP));
    }

    @Override protected void onDraw(Canvas canvas) {
        if (radius == 0) return;
        canvas.drawCircle(centerX, centerY, radius, huePaint);
        canvas.drawCircle(centerX, centerY, radius, saturationPaint);
        double angle = Math.toRadians(hue);
        float distance = radius * saturation / 100f;
        float x = centerX + (float) Math.cos(angle) * distance;
        float y = centerY + (float) Math.sin(angle) * distance;
        marker.setColor(MainActivity.INK);
        canvas.drawCircle(x, y, dp(6), marker);
        marker.setColor(Color.WHITE);
        canvas.drawCircle(x, y, dp(4.5f), marker);
        marker.setColor(markerColor);
        canvas.drawCircle(x, y, dp(3), marker);
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        if (!isEnabled() || radius == 0) return false;
        float x = event.getX() - centerX;
        float y = event.getY() - centerY;
        double distance = Math.hypot(x, y);
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN -> {
                if (distance > radius + dp(7)) return false;
                getParent().requestDisallowInterceptTouchEvent(true);
                listener.started();
            }
            case MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL ->
                    getParent().requestDisallowInterceptTouchEvent(false);
            case MotionEvent.ACTION_MOVE -> {}
            default -> { return true; }
        }
        if (event.getActionMasked() != MotionEvent.ACTION_CANCEL) {
            int nextSaturation = Math.min(100, (int) Math.round(100 * distance / radius));
            int nextHue = nextSaturation == 0 ? hue
                    : Math.floorMod((int) Math.round(Math.toDegrees(Math.atan2(y, x))), 360);
            listener.picked(nextHue, nextSaturation);
        }
        if (event.getActionMasked() == MotionEvent.ACTION_UP) {
            listener.finished();
            performClick();
        } else if (event.getActionMasked() == MotionEvent.ACTION_CANCEL) {
            listener.finished();
        }
        return true;
    }

    @Override public boolean performClick() {
        return super.performClick();
    }

    private float dp(float value) {
        return value * getResources().getDisplayMetrics().density;
    }
}
