#include <jni.h>
#include <android/bitmap.h>
#include <sys/mman.h>
#include <sys/stat.h>

#include <algorithm>
#include <cerrno>
#include <cstdint>
#include <memory>
#include <new>

#include "libraw/libraw.h"

namespace {
constexpr int64_t max_file_bytes = 512LL * 1024 * 1024;
constexpr int64_t max_sensor_pixels = 110'000'000;

struct Mapping {
    void* bytes = MAP_FAILED;
    size_t size = 0;
    ~Mapping() {
        if (bytes != MAP_FAILED) munmap(bytes, size);
    }
};

struct RawFile {
    Mapping mapping;
    LibRaw raw;
};

void fail(JNIEnv* env, const char* type, const char* message) {
    jclass exception = env->FindClass(type);
    if (exception != nullptr) env->ThrowNew(exception, message);
}

void rawFailure(JNIEnv* env, int code) {
    fail(env, code == LIBRAW_UNSUFFICIENT_MEMORY || code == ENOMEM ? "java/lang/OutOfMemoryError" : "java/io/IOException",
         libraw_strerror(code));
}

// 直接写入 Android 位图，缩小输出时避免再分配一张全尺寸的 Java 位图。
void copyRgb(const libraw_processed_image_t& image, const AndroidBitmapInfo& bitmap, void* pixels) {
    for (uint32_t y = 0; y < bitmap.height; ++y) {
        const double source_y = std::clamp((y + .5) * image.height / bitmap.height - .5,
                                           0.0, image.height - 1.0);
        const auto top = static_cast<uint32_t>(source_y);
        const auto bottom = std::min(top + 1, static_cast<uint32_t>(image.height - 1));
        const double fy = source_y - top;
        auto* dest = static_cast<uint8_t*>(pixels) + y * bitmap.stride;
        const uint8_t* row_top = image.data + static_cast<size_t>(top) * image.width * 3;
        const uint8_t* row_bottom = image.data + static_cast<size_t>(bottom) * image.width * 3;
        for (uint32_t x = 0; x < bitmap.width; ++x, dest += 4) {
            if (bitmap.width == image.width && bitmap.height == image.height) {
                dest[0] = row_top[x * 3];
                dest[1] = row_top[x * 3 + 1];
                dest[2] = row_top[x * 3 + 2];
            } else {
                const double source_x = std::clamp((x + .5) * image.width / bitmap.width - .5,
                                                    0.0, image.width - 1.0);
                const auto left = static_cast<uint32_t>(source_x);
                const auto right = std::min(left + 1, static_cast<uint32_t>(image.width - 1));
                const double fx = source_x - left;
                for (int channel = 0; channel < 3; ++channel) {
                    const auto a = row_top[left * 3 + channel] * (1 - fx) + row_top[right * 3 + channel] * fx;
                    const auto b = row_bottom[left * 3 + channel] * (1 - fx) + row_bottom[right * 3 + channel] * fx;
                    dest[channel] = static_cast<uint8_t>(a * (1 - fy) + b * fy + .5);
                }
            }
            dest[3] = 255;
        }
    }
}
}

extern "C" JNIEXPORT jlong JNICALL
Java_org_photowatermark_android_NativeRaw_open(JNIEnv* env, jclass, jint fd, jintArray dimensions) {
    try {
        struct stat file{};
        if (fstat(fd, &file) != 0 || file.st_size < 1 || file.st_size > max_file_bytes) {
            fail(env, "java/io/IOException", "RAW 文件大小不可用或超过上限");
            return 0;
        }
        auto instance = std::make_unique<RawFile>();
        instance->mapping.size = static_cast<size_t>(file.st_size);
        instance->mapping.bytes = mmap(nullptr, instance->mapping.size, PROT_READ, MAP_PRIVATE, fd, 0);
        if (instance->mapping.bytes == MAP_FAILED) {
            fail(env, "java/io/IOException", "无法读取 RAW 文件");
            return 0;
        }
        auto& raw = instance->raw;
        raw.imgdata.rawparams.max_raw_memory_mb = 768;
        const int result = raw.open_buffer(instance->mapping.bytes, instance->mapping.size);
        if (result != LIBRAW_SUCCESS) {
            rawFailure(env, result);
            return 0;
        }
        const auto& sizes = raw.imgdata.sizes;
        if (!sizes.width || !sizes.height ||
                static_cast<int64_t>(sizes.raw_width) * sizes.raw_height > max_sensor_pixels) {
            fail(env, "java/io/IOException", "RAW 的传感器尺寸超出显影范围");
            return 0;
        }
        int width, height, colors, bits;
        raw.get_mem_image_format(&width, &height, &colors, &bits);
        jint size[] = {width, height};
        env->SetIntArrayRegion(dimensions, 0, 2, size);
        if (env->ExceptionCheck()) return 0;
        return reinterpret_cast<jlong>(instance.release());
    } catch (const std::bad_alloc&) {
        fail(env, "java/lang/OutOfMemoryError", "RAW 显影内存不足");
        return 0;
    } catch (...) {
        fail(env, "java/io/IOException", "无法打开 RAW 传感器数据");
        return 0;
    }
}

extern "C" JNIEXPORT void JNICALL
Java_org_photowatermark_android_NativeRaw_develop(JNIEnv* env, jclass, jlong handle, jobject bitmap,
                                                jboolean half_size, jfloat exposure, jfloatArray user_mul,
                                                jboolean recover) {
    try {
        auto& raw = reinterpret_cast<RawFile*>(handle)->raw;
        auto& params = raw.imgdata.params;
        params.no_auto_bright = 1;
        params.output_color = 1;
        params.output_bps = 8;
        params.half_size = half_size;
        params.user_qual = 3;
        params.gamm[0] = 1 / 2.4;
        params.gamm[1] = 12.92;
        params.use_camera_wb = user_mul == nullptr;
        params.highlight = recover ? 3 : 0;
        if (!recover) {
            // 现状管线：高光直接削顶、不重建，曝光走 dcraw 的偏移参数。
            params.exp_correc = exposure != 1.0f;
            params.exp_shift = exposure;
        }
        if (user_mul != nullptr) {
            env->GetFloatArrayRegion(user_mul, 0, 4, params.user_mul);
            if (env->ExceptionCheck()) return;
        }

        int result = raw.unpack();
        if (result == LIBRAW_SUCCESS) result = raw.dcraw_process();
        if (result != LIBRAW_SUCCESS) {
            rawFailure(env, result);
            return;
        }
        if (recover) {
            // highlight=3 不削顶但整图变暗；dcraw_process 后 pre_mul 已按最大值归一化，
            // 用最小通道系数补偿回原亮度，再乘上曝光倍数。
            float lowest = raw.imgdata.color.pre_mul[0];
            float highest = lowest;
            for (int channel = 1; channel < raw.imgdata.idata.colors; ++channel) {
                lowest = std::min(lowest, raw.imgdata.color.pre_mul[channel]);
                highest = std::max(highest, raw.imgdata.color.pre_mul[channel]);
            }
            params.bright = highest > 0.999f && highest < 1.001f && lowest > 0.f
                    ? (1.f / lowest) * exposure : exposure;
        }
        std::unique_ptr<libraw_processed_image_t, decltype(&LibRaw::dcraw_clear_mem)>
                image(raw.dcraw_make_mem_image(&result), &LibRaw::dcraw_clear_mem);
        if (!image) {
            rawFailure(env, result);
            return;
        }
        AndroidBitmapInfo info{};
        void* pixels = nullptr;
        if (image->type != LIBRAW_IMAGE_BITMAP || image->colors != 3 || image->bits != 8
                || !image->width || !image->height
                || AndroidBitmap_getInfo(env, bitmap, &info) != ANDROID_BITMAP_RESULT_SUCCESS
                || info.format != ANDROID_BITMAP_FORMAT_RGBA_8888
                || AndroidBitmap_lockPixels(env, bitmap, &pixels) != ANDROID_BITMAP_RESULT_SUCCESS) {
            fail(env, "java/io/IOException", "无法生成 RGB 像素");
            return;
        }
        copyRgb(*image, info, pixels);
        AndroidBitmap_unlockPixels(env, bitmap);
    } catch (const std::bad_alloc&) {
        fail(env, "java/lang/OutOfMemoryError", "RAW 显影内存不足");
    } catch (...) {
        fail(env, "java/io/IOException", "无法显影 RAW 传感器数据");
    }
}

extern "C" JNIEXPORT jboolean JNICALL
Java_org_photowatermark_android_NativeRaw_multipliers(JNIEnv* env, jclass, jlong handle, jfloatArray out) {
    const auto& mul = reinterpret_cast<RawFile*>(handle)->raw.imgdata.color.cam_mul;
    bool valid = mul[0] > 0.00001f && mul[1] > 0.00001f && mul[2] > 0.00001f;
    if (valid) env->SetFloatArrayRegion(out, 0, 4, mul);
    return valid;
}

extern "C" JNIEXPORT void JNICALL
Java_org_photowatermark_android_NativeRaw_close(JNIEnv*, jclass, jlong handle) {
    delete reinterpret_cast<RawFile*>(handle);
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_org_photowatermark_android_NativeRaw_embeddedJpeg(JNIEnv* env, jclass, jlong handle) {
    try {
        auto& raw = reinterpret_cast<RawFile*>(handle)->raw;
        if (raw.unpack_thumb() != LIBRAW_SUCCESS) return nullptr;
        int result = LIBRAW_SUCCESS;
        std::unique_ptr<libraw_processed_image_t, decltype(&LibRaw::dcraw_clear_mem)>
                image(raw.dcraw_make_mem_thumb(&result), &LibRaw::dcraw_clear_mem);
        // 缩略图只取相机内嵌的 JPEG，不启动传感器解包与显影。
        if (result != LIBRAW_SUCCESS || !image || image->type != LIBRAW_IMAGE_JPEG
                || image->data_size == 0 || image->data_size > 16U * 1024 * 1024) return nullptr;
        const auto length = static_cast<jsize>(image->data_size);
        jbyteArray jpeg = env->NewByteArray(length);
        if (jpeg != nullptr) {
            env->SetByteArrayRegion(jpeg, 0, length, reinterpret_cast<const jbyte*>(image->data));
        }
        return jpeg;
    } catch (const std::bad_alloc&) {
        return nullptr;
    } catch (...) {
        fail(env, "java/io/IOException", "无法读取 RAW 内嵌预览");
        return nullptr;
    }
}
