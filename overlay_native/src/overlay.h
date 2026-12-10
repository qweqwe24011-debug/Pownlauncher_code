// Общее состояние нативного оверлея Pownlauncher.
#pragma once

#include <X11/Xlib.h>

struct OverlayState {
    bool open = false;
    Display* display = nullptr;
    Window window = 0;
    int width = 0;
    int height = 0;
    float opacity = 0.5f;
};

OverlayState& overlay();

// true, если событие обработано оверлеем и игре его отдавать не нужно.
bool overlay_handle_xevent(Display* dpy, XEvent& ev);

// Интерфейс (вызывается между ImGui::NewFrame и ImGui::Render).
void DrawOverlayUI();

// Сохранение/загрузка состояния виджетов (todo, заметки, таймер, будильник).
void OverlayUI_Load();
void OverlayUI_Save();
