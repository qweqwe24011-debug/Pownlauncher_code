// Общий протокол между оверлеем и процессом-мостом CEF.
#pragma once

#include <cstdint>

struct CefFrameHeader {
    volatile uint32_t seq;    // нечётный - идёт запись, чётный - кадр готов
    volatile int32_t width;
    volatile int32_t height;
    volatile int32_t format;  // 0 = BGRA
};

static const int kCefMaxPixels = 4096 * 2160 * 4;

inline size_t cef_shm_size() {
    return sizeof(CefFrameHeader) + (size_t)kCefMaxPixels;
}
