package org.photowatermark.android;

/**
 * RAW 显影阶段生效的调整；NONE 表示这张照片没有做显影级调整。
 */
record RawDevelop(int exposure, int temperature, int tint, boolean recoverHighlights) {
    static final RawDevelop NONE = new RawDevelop(0, 0, 0, false);

    float exposureMultiplier() {
        return (float) Math.pow(2, Math.max(-200, Math.min(exposure, 200)) / 100.0);
    }

    /**
     * 在拍摄时的白平衡系数上按比例偏移色温和色偏；无效或无偏移时返回 null 表示沿用相机白平衡。
     */
    static float[] multipliers(float[] camera, int temperature, int tint) {
        if (camera == null || camera.length < 3) {
            return null;
        }
        int warmth = Math.max(-100, Math.min(temperature, 100));
        int shift = Math.max(-100, Math.min(tint, 100));
        if (warmth == 0 && shift == 0) {
            return null;
        }
        double greenGain = Math.pow(2, -shift * .0050);
        float[] mul = new float[4];
        mul[0] = (float) (camera[0] * Math.pow(2, warmth * .0070));
        mul[1] = (float) (camera[1] * greenGain);
        mul[2] = (float) (camera[2] * Math.pow(2, -warmth * .0070));
        // 松下等机型的第 4 个系数无效，用绿色通道的系数补齐。
        float secondGreen = camera.length > 3 && camera[3] > 0 ? camera[3] : camera[1];
        mul[3] = (float) (secondGreen * greenGain);
        return mul;
    }
}
