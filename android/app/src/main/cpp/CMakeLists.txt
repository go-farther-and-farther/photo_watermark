cmake_minimum_required(VERSION 3.22)
project(photo_watermark_raw LANGUAGES CXX)

include(FetchContent)
set(libraw_url "https://www.libraw.org/data/LibRaw-0.22.3.tar.gz")
if(EXISTS "${LIBRAW_ARCHIVE}")
    file(TO_CMAKE_PATH "${LIBRAW_ARCHIVE}" libraw_url)
endif()
FetchContent_Declare(libraw
    URL "${libraw_url}"
    URL_HASH SHA256=789f3c33466210a1a0907f747a97c715d21bbf4af712f257fcbbd90111b227e4)
FetchContent_MakeAvailable(libraw)

file(GLOB_RECURSE libraw_sources "${libraw_SOURCE_DIR}/src/*.cpp")
# 上游用于不编入后处理的空实现不参与显影构建。
list(FILTER libraw_sources EXCLUDE REGEX "_ph\\.cpp$")
add_library(photo_watermark_raw SHARED raw_decoder.cpp ${libraw_sources})
target_include_directories(photo_watermark_raw SYSTEM PRIVATE "${libraw_SOURCE_DIR}")
target_compile_features(photo_watermark_raw PRIVATE cxx_std_17)
target_compile_definitions(photo_watermark_raw PRIVATE LIBRAW_NOTHREADS USE_ZLIB)
target_compile_options(photo_watermark_raw PRIVATE -O2 -fvisibility=hidden)
target_link_libraries(photo_watermark_raw PRIVATE jnigraphics z)
