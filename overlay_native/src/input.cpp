// Преобразование X11-событий в ввод ImGui.
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/keysym.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unistd.h>

#include "imgui.h"
#include "browser.h"
#include "overlay.h"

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

// X11-keysym -> Unicode для раскладок, которые XLookupString не отдаёт
// (кириллица и т.п.). Таблица собрана из /usr/include/X11/keysymdef.h.
// Без XIM: внутри Java-процесса свой метод ввода ненадёжен.
static unsigned keysym_to_unicode(KeySym ks) {
    if (ks >= 0x01000100 && ks <= 0x0110ffff)
        return (unsigned)(ks & 0x00ffffff);
    switch (ks) {
        case 0x06a1: return 0x0452;
        case 0x06a2: return 0x0453;
        case 0x06a3: return 0x0451;
        case 0x06a4: return 0x0454;
        case 0x06a5: return 0x0455;
        case 0x06a6: return 0x0456;
        case 0x06a7: return 0x0457;
        case 0x06a8: return 0x0458;
        case 0x06a9: return 0x0459;
        case 0x06aa: return 0x045a;
        case 0x06ab: return 0x045b;
        case 0x06ac: return 0x045c;
        case 0x06ad: return 0x0491;
        case 0x06ae: return 0x045e;
        case 0x06af: return 0x045f;
        case 0x06b0: return 0x2116;
        case 0x06b1: return 0x0402;
        case 0x06b2: return 0x0403;
        case 0x06b3: return 0x0401;
        case 0x06b4: return 0x0404;
        case 0x06b5: return 0x0405;
        case 0x06b6: return 0x0406;
        case 0x06b7: return 0x0407;
        case 0x06b8: return 0x0408;
        case 0x06b9: return 0x0409;
        case 0x06ba: return 0x040a;
        case 0x06bb: return 0x040b;
        case 0x06bc: return 0x040c;
        case 0x06bd: return 0x0490;
        case 0x06be: return 0x040e;
        case 0x06bf: return 0x040f;
        case 0x06c0: return 0x044e;
        case 0x06c1: return 0x0430;
        case 0x06c2: return 0x0431;
        case 0x06c3: return 0x0446;
        case 0x06c4: return 0x0434;
        case 0x06c5: return 0x0435;
        case 0x06c6: return 0x0444;
        case 0x06c7: return 0x0433;
        case 0x06c8: return 0x0445;
        case 0x06c9: return 0x0438;
        case 0x06ca: return 0x0439;
        case 0x06cb: return 0x043a;
        case 0x06cc: return 0x043b;
        case 0x06cd: return 0x043c;
        case 0x06ce: return 0x043d;
        case 0x06cf: return 0x043e;
        case 0x06d0: return 0x043f;
        case 0x06d1: return 0x044f;
        case 0x06d2: return 0x0440;
        case 0x06d3: return 0x0441;
        case 0x06d4: return 0x0442;
        case 0x06d5: return 0x0443;
        case 0x06d6: return 0x0436;
        case 0x06d7: return 0x0432;
        case 0x06d8: return 0x044c;
        case 0x06d9: return 0x044b;
        case 0x06da: return 0x0437;
        case 0x06db: return 0x0448;
        case 0x06dc: return 0x044d;
        case 0x06dd: return 0x0449;
        case 0x06de: return 0x0447;
        case 0x06df: return 0x044a;
        case 0x06e0: return 0x042e;
        case 0x06e1: return 0x0410;
        case 0x06e2: return 0x0411;
        case 0x06e3: return 0x0426;
        case 0x06e4: return 0x0414;
        case 0x06e5: return 0x0415;
        case 0x06e6: return 0x0424;
        case 0x06e7: return 0x0413;
        case 0x06e8: return 0x0425;
        case 0x06e9: return 0x0418;
        case 0x06ea: return 0x0419;
        case 0x06eb: return 0x041a;
        case 0x06ec: return 0x041b;
        case 0x06ed: return 0x041c;
        case 0x06ee: return 0x041d;
        case 0x06ef: return 0x041e;
        case 0x06f0: return 0x041f;
        case 0x06f1: return 0x042f;
        case 0x06f2: return 0x0420;
        case 0x06f3: return 0x0421;
        case 0x06f4: return 0x0422;
        case 0x06f5: return 0x0423;
        case 0x06f6: return 0x0416;
        case 0x06f7: return 0x0412;
        case 0x06f8: return 0x042c;
        case 0x06f9: return 0x042b;
        case 0x06fa: return 0x0417;
        case 0x06fb: return 0x0428;
        case 0x06fc: return 0x042d;
        case 0x06fd: return 0x0429;
        case 0x06fe: return 0x0427;
        case 0x06ff: return 0x042a;
        default: return 0;
    }
}

static void feed_text(XKeyEvent& ke) {
    char buf[16];
    KeySym ks = 0;
    int n = XLookupString(&ke, buf, sizeof(buf) - 1, &ks, nullptr);
    if (n > 0) {
        buf[n] = 0;
        ImGui::GetIO().AddInputCharactersUTF8(buf);
        return;
    }
    unsigned cp = keysym_to_unicode(ks);
    if (!cp) return;
    char utf8[5];
    int len = 0;
    if (cp < 0x80) {
        utf8[len++] = (char)cp;
    } else if (cp < 0x800) {
        utf8[len++] = (char)(0xC0 | (cp >> 6));
        utf8[len++] = (char)(0x80 | (cp & 0x3F));
    } else {
        utf8[len++] = (char)(0xE0 | (cp >> 12));
        utf8[len++] = (char)(0x80 | ((cp >> 6) & 0x3F));
        utf8[len++] = (char)(0x80 | (cp & 0x3F));
    }
    utf8[len] = 0;
    ImGui::GetIO().AddInputCharactersUTF8(utf8);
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
    (void)dpy;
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
            feed_text(ev.xkey);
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
