// Встроенный браузер оверлея на CEF (offscreen rendering).
#pragma once

#include <X11/Xlib.h>

// Инициализация (лениво, из UI-потока). cef_dir - папка дистрибутива CEF
// (с Release/ и Resources/), data_dir - куда писать кэш и профиль.
bool Browser_EnsureInit(const char* cef_dir, const char* data_dir);
bool Browser_IsReady();
void Browser_Shutdown();

void Browser_Tick();                       // каждый кадр: message loop + текстура
bool Browser_GetTexture(unsigned int* tex, int* w, int* h);
void Browser_SetViewRect(int x, int y, int w, int h);
void Browser_Resize(int w, int h);

void Browser_Navigate(const char* url);
void Browser_Back();
void Browser_Forward();
void Browser_Reload();
const char* Browser_Url();

// Ввод из X11-событий (input.cpp), когда браузер активен.
void Browser_HandleXEvent(XEvent& ev);
