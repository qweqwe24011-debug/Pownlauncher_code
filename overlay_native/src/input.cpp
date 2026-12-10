// Преобразование X11-событий в ввод ImGui.
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/keysym.h>

#include <cstdio>
#include <cstdlib>
#include <unistd.h>

#include "imgui.h"
#include "browser.h"
#include "overlay.h"

static XIM g_xim = nullptr;
static XIC g_xic = nullptr;
static Window g_ic_window = 0;

static ImGuiKey key_from_keysym(KeySym ks) {
    if (ks >= XK_a && ks <= XK_z) return (ImGuiKey)(ImGuiKey_A + (ks - XK_a));
    if (ks >= XK_A && ks <= XK_Z) return (ImGuiKey)(ImGuiKey_A + (ks - XK_A));
    if (ks >= XK_0 && ks <= XK_9) return (ImGuiKey)(ImGuiKey_0 + (ks - XK_0));
    switch (ks) {
        case XK_Return: case XK_KP_Enter: return ImGuiKey_Enter;
        case XK_Escape: return ImGuiKey_Escape;
        case XK_BackSpace: return ImGuiKey_Backspace;
        case XK_Tab: case XK_ISO_Left_Tab: return ImGuiKey_Tab;
        case XK_space: return ImGuiKey_Space;
        case XK_Left: return ImGuiKey_LeftArrow;
        case XK_Right: return ImGuiKey_RightArrow;
        case XK_Up: return ImGuiKey_UpArrow;
        case XK_Down: return ImGuiKey_DownArrow;
        case XK_Home: return ImGuiKey_Home;
        case XK_End: return ImGuiKey_End;
        case XK_Page_Up: return ImGuiKey_PageUp;
        case XK_Page_Down: return ImGuiKey_PageDown;
        case XK_Delete: return ImGuiKey_Delete;
        case XK_Insert: return ImGuiKey_Insert;
        case XK_Control_L: return ImGuiKey_LeftCtrl;
        case XK_Control_R: return ImGuiKey_RightCtrl;
        case XK_Shift_L: return ImGuiKey_LeftShift;
        case XK_Shift_R: return ImGuiKey_RightShift;
        case XK_Alt_L: return ImGuiKey_LeftAlt;
        case XK_Alt_R: return ImGuiKey_RightAlt;
        case XK_Super_L: return ImGuiKey_LeftSuper;
        case XK_Super_R: return ImGuiKey_RightSuper;
        case XK_Menu: return ImGuiKey_Menu;
        case XK_grave: return ImGuiKey_GraveAccent;
        case XK_minus: return ImGuiKey_Minus;
        case XK_equal: return ImGuiKey_Equal;
        case XK_bracketleft: return ImGuiKey_LeftBracket;
        case XK_bracketright: return ImGuiKey_RightBracket;
        case XK_backslash: return ImGuiKey_Backslash;
        case XK_semicolon: return ImGuiKey_Semicolon;
        case XK_apostrophe: return ImGuiKey_Apostrophe;
        case XK_comma: return ImGuiKey_Comma;
        case XK_period: return ImGuiKey_Period;
        case XK_slash: return ImGuiKey_Slash;
        default:
            if (ks >= XK_F1 && ks <= XK_F12)
                return (ImGuiKey)(ImGuiKey_F1 + (ks - XK_F1));
            return ImGuiKey_None;
    }
}

static void feed_text(Display* dpy, XKeyEvent& ke) {
    if (!g_xim) g_xim = XOpenIM(dpy, nullptr, nullptr, nullptr);
    if (!g_xim) return;
    if (!g_xic || g_ic_window != ke.window) {
        if (g_xic) XDestroyIC(g_xic);
        g_ic_window = ke.window;
        g_xic = XCreateIC(g_xim,
                          XNInputStyle, XIMPreeditNothing | XIMStatusNothing,
                          XNClientWindow, ke.window,
                          XNFocusWindow, ke.window,
                          nullptr);
    }
    if (!g_xic) {
        if (std::getenv("POWN_OVERLAY_DEBUG"))
            std::fprintf(stderr, "[pownoverlay] XIC create failed (xim=%p)\n", (void*)g_xim);
        return;
    }
    char buf[64];
    KeySym ks = 0;
    int st = 0;
    int n = Xutf8LookupString(g_xic, &ke, buf, sizeof(buf) - 1, &ks, &st);
    if (n <= 0) {
        // XIM не дал текст - пробуем обычный Latin-1-путь.
        n = XLookupString(&ke, buf, sizeof(buf) - 1, &ks, nullptr);
        st = XLookupChars;
    }
    if (n > 0 && (st == XLookupChars || st == XLookupBoth)) {
        buf[n] = 0;
        ImGui::GetIO().AddInputCharactersUTF8(buf);
        if (std::getenv("POWN_OVERLAY_DEBUG"))
            std::fprintf(stderr, "[pownoverlay] text: %s\n", buf);
    } else if (std::getenv("POWN_OVERLAY_DEBUG")) {
        std::fprintf(stderr, "[pownoverlay] no text (n=%d st=%d ks=0x%lx)\n",
                     n, (int)st, (unsigned long)ks);
    }
}

static void toggle() {
    OverlayState& o = overlay();
    o.open = !o.open;
    if (std::getenv("POWN_OVERLAY_DEBUG"))
        std::fprintf(stderr, "[pownoverlay] toggle pid=%d open=%d\n",
                     (int)getpid(), (int)o.open);
    if (!o.open) OverlayUI_Save();
    if (ImGui::GetCurrentContext()) ImGui::GetIO().ClearInputKeys();
}

bool overlay_handle_xevent(Display* dpy, XEvent& ev) {
    if (ev.type == KeyPress) {
        KeySym ks = XLookupKeysym(&ev.xkey, 0);
        bool ctrl = (ev.xkey.state & ControlMask) != 0;
        bool shift = (ev.xkey.state & ShiftMask) != 0;
        if ((ks == XK_o || ks == XK_O) && ctrl && shift) {
            toggle();
            return true;
        }
        if (overlay().open && ks == XK_Escape) {
            toggle();
            return true;
        }
    }
    if (!overlay().open) return false;
    if (ImGui::GetCurrentContext() == nullptr) return false;

    ImGuiIO& io = ImGui::GetIO();
    switch (ev.type) {
        case KeyPress: {
            ImGuiKey k = key_from_keysym(XLookupKeysym(&ev.xkey, 0));
            if (k != ImGuiKey_None) io.AddKeyEvent(k, true);
            feed_text(dpy, ev.xkey);
            if (OverlayUI_BrowserActive() && !io.WantTextInput)
                Browser_HandleXEvent(ev);
            return true;
        }
        case KeyRelease: {
            ImGuiKey k = key_from_keysym(XLookupKeysym(&ev.xkey, 0));
            if (k != ImGuiKey_None) io.AddKeyEvent(k, false);
            if (OverlayUI_BrowserActive() && !io.WantTextInput)
                Browser_HandleXEvent(ev);
            return true;
        }
        case ButtonPress:
        case ButtonRelease: {
            bool down = ev.type == ButtonPress;
            // Позицию сообщаем ДО кнопки: иначе клик уходит по старой точке.
            io.AddMousePosEvent((float)ev.xbutton.x, (float)ev.xbutton.y);
            switch (ev.xbutton.button) {
                case Button1: io.AddMouseButtonEvent(0, down); break;
                case Button2: io.AddMouseButtonEvent(2, down); break;
                case Button3: io.AddMouseButtonEvent(1, down); break;
                case Button4: if (down) io.AddMouseWheelEvent(0, 1); break;
                case Button5: if (down) io.AddMouseWheelEvent(0, -1); break;
                default: break;
            }
            if (OverlayUI_BrowserActive())
                Browser_HandleXEvent(ev);
            return true;
        }
        case MotionNotify:
            io.AddMousePosEvent((float)ev.xmotion.x, (float)ev.xmotion.y);
            if (OverlayUI_BrowserActive())
                Browser_HandleXEvent(ev);
            return true;
        default:
            return false;
    }
}
