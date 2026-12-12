// Общее состояние нативного оверлея Pownlauncher.
#pragma once

#include <X11/Xlib.h>

#include <string>

struct OverlayState {
    bool open = false;
    Display* display = nullptr;
    Window window = 0;
    int width = 0;
    int height = 0;
    float opacity = 0.35f;
    std::string state_path;   // где хранить настройки виджетов
    std::string cef_dir;      // дистрибутив CEF (Release/ + Resources/)
};

OverlayState& overlay();

// true, если событие обработано оверлеем и игре его отдавать не нужно.
bool overlay_handle_xevent(Display* dpy, XEvent& ev);

// Интерфейс (вызывается между ImGui::NewFrame и ImGui::Render).
void DrawOverlayUI();

// Настройка стиля ImGui (вызывается при инициализации).
void OverlayUI_SetupStyle();

// Прогрев всех вкладок (растеризация глифов до первого кадра).
void OverlayUI_Warmup();

// Активна ли вкладка браузера (нужно для маршрутизации ввода в CEF).
bool OverlayUI_BrowserActive();

// Сохранение/загрузка состояния виджетов (todo, заметки, таймер, будильник).
void OverlayUI_Load();
void OverlayUI_Save();
