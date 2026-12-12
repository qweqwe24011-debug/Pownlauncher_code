// Встроенный браузер оверлея на CEF (offscreen rendering в GL-текстуру).
#include "browser.h"

#include <X11/Xutil.h>
#include <X11/keysym.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unistd.h>
#include <vector>

#ifdef WITH_CEF

#include "include/cef_app.h"
#include "include/cef_browser.h"
#include "include/cef_client.h"
#include "include/cef_life_span_handler.h"
#include "include/cef_render_handler.h"

#include <dlfcn.h>

static bool g_ready = false;
static CefRefPtr<CefBrowser> g_browser;
static std::vector<unsigned char> g_pixels;
static int g_tex_w = 0, g_tex_h = 0;
static unsigned int g_texture = 0;
static bool g_dirty = false;
static int g_view_x = 0, g_view_y = 0, g_view_w = 800, g_view_h = 500;
static std::string g_url = "https://duckduckgo.com";
static std::string g_cef_dir, g_data_dir;
static bool g_creating = false;

static int vk_from_keysym(KeySym ks);

static bool inside_view(int x, int y) {
    return x >= g_view_x && x < g_view_x + g_view_w &&
           y >= g_view_y && y < g_view_y + g_view_h;
}

static void* gl_sym(const char* name) {
    static void* gl = nullptr;
    if (!gl) gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_GLOBAL);
    return gl ? dlsym(gl, name) : nullptr;
}

// ---------------------------------------------------------------- обработчики

class RenderHandler : public CefRenderHandler {
public:
    void GetViewRect(CefRefPtr<CefBrowser> browser, CefRect& rect) override {
        rect = CefRect(0, 0, g_view_w > 0 ? g_view_w : 800,
                       g_view_h > 0 ? g_view_h : 500);
    }

    void OnPaint(CefRefPtr<CefBrowser> browser, PaintElementType type,
                 const RectList& dirtyRects, const void* buffer,
                 int width, int height) override {
        if (type != PET_VIEW || !buffer || width <= 0 || height <= 0) return;
        g_tex_w = width;
        g_tex_h = height;
        g_pixels.resize((size_t)width * height * 4);
        const unsigned char* src = (const unsigned char*)buffer;
        unsigned char* dst = g_pixels.data();
        for (size_t i = 0, n = (size_t)width * height; i < n; ++i) {
            dst[i * 4 + 0] = src[i * 4 + 2];
            dst[i * 4 + 1] = src[i * 4 + 1];
            dst[i * 4 + 2] = src[i * 4 + 0];
            dst[i * 4 + 3] = 255;
        }
        g_dirty = true;
        static bool logged = false;
        if (!logged && std::getenv("POWN_OVERLAY_DEBUG")) {
            logged = true;
            std::fprintf(stderr, "[pownoverlay] cef paint %dx%d\n", width, height);
        }
    }

    IMPLEMENT_REFCOUNTING(RenderHandler);
};

class Client : public CefClient, public CefLifeSpanHandler {
public:
    CefRefPtr<RenderHandler> render = new RenderHandler();

    CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }
    CefRefPtr<CefRenderHandler> GetRenderHandler() override { return render; }

    void OnAfterCreated(CefRefPtr<CefBrowser> browser) override {
        g_browser = browser;
        // Без этого OSR-браузер считается скрытым и не присылает кадры.
        browser->GetHost()->WasHidden(false);
        browser->GetHost()->WasResized();
        browser->GetHost()->SetFocus(true);
    }
    void OnBeforeClose(CefRefPtr<CefBrowser> browser) override {
        g_browser = nullptr;
    }

    IMPLEMENT_REFCOUNTING(Client);
};

class OverlayApp : public CefApp, public CefBrowserProcessHandler {
public:
    CefRefPtr<CefBrowserProcessHandler> GetBrowserProcessHandler() override {
        return this;
    }

    void OnBeforeCommandLineProcessing(const CefString& process_type,
                                       CefRefPtr<CefCommandLine> command_line) override {
        command_line->AppendSwitch("disable-gpu");
        command_line->AppendSwitch("disable-gpu-compositing");
        command_line->AppendSwitch("disable-dev-shm-usage");
    }

    void OnContextInitialized() override {
        if (g_creating) return;
        g_creating = true;
        CefWindowInfo info;
        info.SetAsWindowless(0);
        CefBrowserSettings bsettings;
        CefRefPtr<Client> client = new Client();
        CefBrowserHost::CreateBrowser(info, client, g_url, bsettings,
                                      nullptr, nullptr);
    }

    IMPLEMENT_REFCOUNTING(OverlayApp);
};

// ------------------------------------------------------------------- текстура

static void upload_texture() {
    if (!g_dirty || g_pixels.empty() || g_tex_w <= 0 || g_tex_h <= 0) return;
    g_dirty = false;
    auto gen = (void (*)(int, unsigned int*))gl_sym("glGenTextures");
    auto bind = (void (*)(unsigned int, unsigned int))gl_sym("glBindTexture");
    auto tex2d = (void (*)(unsigned int, int, int, int, int, int, unsigned int,
                          unsigned int, const void*))gl_sym("glTexImage2D");
    auto param = (void (*)(unsigned int, unsigned int, int))gl_sym("glTexParameteri");
    if (!gen || !bind || !tex2d || !param) return;
    // Снять возможный PBO и выставить unpack-состояние по умолчанию.
    auto bind_buf = (void (*)(unsigned, unsigned))gl_sym("glBindBuffer");
    auto pixel_store = (void (*)(unsigned, int))gl_sym("glPixelStorei");
    auto get_int = (void (*)(unsigned, int*))gl_sym("glGetIntegerv");
    int last_pbo = 0;
    if (get_int) get_int(0x88EF /*GL_PIXEL_UNPACK_BUFFER_BINDING*/, &last_pbo);
    if (bind_buf && last_pbo) bind_buf(0x88E0 /*GL_PIXEL_UNPACK_BUFFER*/, 0);
    if (pixel_store) {
        pixel_store(0x0CF5 /*GL_UNPACK_ALIGNMENT*/, 4);
        pixel_store(0x0D05 /*GL_UNPACK_ROW_LENGTH*/, 0);
    }

    if (!g_texture) gen(1, &g_texture);
    bind(0x0DE1 /*GL_TEXTURE_2D*/, g_texture);
    param(0x0DE1, 0x2801 /*MIN_FILTER*/, 0x2601 /*LINEAR*/);
    param(0x0DE1, 0x2800 /*MAG_FILTER*/, 0x2601);
    param(0x0DE1, 0x2802 /*WRAP_S*/, 0x812F /*CLAMP_TO_EDGE*/);
    param(0x0DE1, 0x2803 /*WRAP_T*/, 0x812F);
    static int last_w = 0, last_h = 0;
    if (std::getenv("POWN_OVERLAY_DEBUG"))
        std::fprintf(stderr, "[pownoverlay] upload %dx%d first=%02x%02x%02x%02x new=%d\n",
                     g_tex_w, g_tex_h, g_pixels[0], g_pixels[1], g_pixels[2],
                     g_pixels[3], (int)(g_tex_w != last_w || g_tex_h != last_h));
    static int uploads = 0;
    if (++uploads == 10) {
        FILE* f = std::fopen("/tmp/opencode/cef_upload.ppm", "wb");
        if (f) {
            std::fprintf(f, "P6\n%d %d\n255\n", g_tex_w, g_tex_h);
            for (int i = 0; i < g_tex_w * g_tex_h; ++i) {
                std::fputc(g_pixels[i * 4 + 0], f);
                std::fputc(g_pixels[i * 4 + 1], f);
                std::fputc(g_pixels[i * 4 + 2], f);
            }
            std::fclose(f);
            std::fprintf(stderr, "[pownoverlay] dumped upload #10\n");
        }
    }
    // Всегда полная загрузка: частичный glTexSubImage2D давал
    // GL_INVALID_VALUE и мусор на экране (720x216 ~ 0.6 МБ на кадр - дёшево).
    last_w = g_tex_w;
    last_h = g_tex_h;
    if (tex2d)
        tex2d(0x0DE1, 0, 0x8058 /*RGBA8*/, g_tex_w, g_tex_h, 0, 0x1908 /*RGBA*/,
              0x1401 /*UNSIGNED_BYTE*/, g_pixels.data());
    if (uploads == 10 && std::getenv("POWN_OVERLAY_DEBUG")) {
        auto get_error = (unsigned (*)())gl_sym("glGetError");
        auto get_tex = (void (*)(unsigned, int, unsigned, unsigned, void*))
            gl_sym("glGetTexImage");
        if (get_error)
            std::fprintf(stderr, "[pownoverlay] gl error after upload: 0x%x\n", get_error());
        if (get_tex) {
            static unsigned char back[1024 * 1024 * 4];
            get_tex(0x0DE1, 0, 0x1908, 0x1401, back);
            int nz = 0;
            for (int i = 0; i < g_tex_w * g_tex_h * 4; ++i)
                if (back[i]) ++nz;
            std::fprintf(stderr,
                         "[pownoverlay] readback first=%02x%02x%02x%02x nonzero=%d (cpu first=%02x%02x%02x%02x)\\n",
                         back[0], back[1], back[2], back[3], nz,
                         g_pixels[0], g_pixels[1], g_pixels[2], g_pixels[3]);
        }
    }
    bind(0x0DE1, 0);
    if (bind_buf && last_pbo) bind_buf(0x88E0, (unsigned)last_pbo);
}

// ----------------------------------------------------------------------- API

bool Browser_EnsureInit(const char* cef_dir, const char* data_dir) {
    if (g_ready) return true;
    g_cef_dir = cef_dir ? cef_dir : "";
    g_data_dir = data_dir ? data_dir : ".";
    if (const char* u = std::getenv("POWN_CEF_URL")) g_url = u;
    if (g_cef_dir.empty()) return false;

    int argc = 1;
    char arg0[] = "pownlauncher";
    char* argv[] = {arg0, nullptr};
    CefMainArgs main_args(argc, argv);

    CefSettings settings;
    settings.no_sandbox = true;
    settings.windowless_rendering_enabled = true;
    settings.external_message_pump = true;
    settings.log_severity = LOGSEVERITY_WARNING;
    CefString(&settings.resources_dir_path) = g_cef_dir + "/Resources";
    CefString(&settings.locales_dir_path) = g_cef_dir + "/Resources/locales";
    CefString(&settings.root_cache_path) = g_data_dir + "/cef_root";
    CefString(&settings.cache_path) = g_data_dir + "/cef_root/cache";
    std::string helper = g_cef_dir + "/powncef_helper";
    if (access(helper.c_str(), X_OK) == 0)
        CefString(&settings.browser_subprocess_path) = helper;

    CefRefPtr<OverlayApp> app = new OverlayApp();
    if (!CefInitialize(main_args, settings, app, nullptr)) {
        std::fprintf(stderr, "[pownoverlay] CefInitialize failed\n");
        return false;
    }
    g_ready = true;
    return true;
}

bool Browser_IsReady() { return g_ready; }

void Browser_Shutdown() {
    if (!g_ready) return;
    if (g_browser) {
        g_browser->GetHost()->CloseBrowser(true);
        g_browser = nullptr;
    }
    CefShutdown();
    g_ready = false;
}

void Browser_Tick() {
    if (!g_ready) return;
    CefDoMessageLoopWork();
    if (g_dirty) upload_texture();
}

bool Browser_GetTexture(unsigned int* tex, int* w, int* h) {
    if (!g_texture) return false;
    if (tex) *tex = g_texture;
    if (w) *w = g_tex_w;
    if (h) *h = g_tex_h;
    return true;
}

void Browser_SetViewRect(int x, int y, int w, int h) {
    g_view_x = x;
    g_view_y = y;
    g_view_w = w > 0 ? w : 1;
    g_view_h = h > 0 ? h : 1;
}

void Browser_Resize(int w, int h) {
    if (w <= 0 || h <= 0 || (w == g_view_w && h == g_view_h)) return;
    g_view_w = w;
    g_view_h = h;
    if (g_browser) g_browser->GetHost()->WasResized();
}

void Browser_Navigate(const char* url) {
    if (!g_browser || !url || !*url) return;
    std::string u = url;
    if (u.find("://") == std::string::npos) {
        if (u.find(' ') == std::string::npos && u.find('.') != std::string::npos)
            u = "https://" + u;
        else
            u = "https://duckduckgo.com/?q=" + u;
    }
    g_url = u;
    g_browser->GetMainFrame()->LoadURL(u);
}

void Browser_Back() { if (g_browser) g_browser->GoBack(); }
void Browser_Forward() { if (g_browser) g_browser->GoForward(); }
void Browser_Reload() { if (g_browser) g_browser->Reload(); }

const char* Browser_Url() {
    if (g_browser && g_browser->GetMainFrame()) {
        static std::string u;
        u = g_browser->GetMainFrame()->GetURL().ToString();
        if (!u.empty()) g_url = u;
    }
    return g_url.c_str();
}

void Browser_HandleXEvent(XEvent& ev) {
    if (!g_ready || !g_browser) return;
    CefRefPtr<CefBrowserHost> host = g_browser->GetHost();
    int mods = 0;
    if (ev.xkey.state & ShiftMask) mods |= 1 << 1;    // EVENTFLAG_SHIFT_DOWN
    if (ev.xkey.state & ControlMask) mods |= 1 << 2;  // EVENTFLAG_CONTROL_DOWN
    if (ev.xkey.state & Mod1Mask) mods |= 1 << 3;     // EVENTFLAG_ALT_DOWN

    switch (ev.type) {
        case MotionNotify: {
            CefMouseEvent me;
            me.x = ev.xmotion.x - g_view_x;
            me.y = ev.xmotion.y - g_view_y;
            me.modifiers = mods;
            host->SendMouseMoveEvent(me, false);
            break;
        }
        case ButtonPress:
        case ButtonRelease: {
            if (!inside_view(ev.xbutton.x, ev.xbutton.y)) break;
            bool up = ev.type == ButtonRelease;
            CefMouseEvent me;
            me.x = ev.xbutton.x - g_view_x;
            me.y = ev.xbutton.y - g_view_y;
            me.modifiers = mods;
            if (ev.xbutton.button == Button1)
                host->SendMouseClickEvent(me, MBT_LEFT, up, 1);
            else if (ev.xbutton.button == Button3)
                host->SendMouseClickEvent(me, MBT_RIGHT, up, 1);
            else if (ev.xbutton.button == Button2)
                host->SendMouseClickEvent(me, MBT_MIDDLE, up, 1);
            else if (ev.xbutton.button == Button4 && !up)
                host->SendMouseWheelEvent(me, 0, 53);
            else if (ev.xbutton.button == Button5 && !up)
                host->SendMouseWheelEvent(me, 0, -53);
            break;
        }
        case KeyPress:
        case KeyRelease: {
            bool down = ev.type == KeyPress;
            KeySym ks = XLookupKeysym(&ev.xkey, 0);
            CefKeyEvent ke;
            ke.type = down ? KEYEVENT_RAWKEYDOWN : KEYEVENT_KEYUP;
            ke.modifiers = mods;
            ke.windows_key_code = vk_from_keysym(ks);
            ke.native_key_code = ev.xkey.keycode;
            if (down) {
                char buf[8] = {0};
                KeySym dummy;
                int n = XLookupString(&ev.xkey, buf, sizeof(buf) - 1, &dummy, nullptr);
                if (n > 0 && (unsigned char)buf[0] >= 32) {
                    ke.type = KEYEVENT_CHAR;
                    ke.character = buf[0] & 0xFF;
                    ke.unmodified_character = ke.character;
                }
            }
            host->SendKeyEvent(ke);
            break;
        }
        default:
            break;
    }
}

int vk_from_keysym(KeySym ks) {
    if (ks >= XK_a && ks <= XK_z) return 'A' + (ks - XK_a);
    if (ks >= XK_A && ks <= XK_Z) return (int)ks;
    if (ks >= XK_0 && ks <= XK_9) return (int)ks;
    switch (ks) {
        case XK_Return: case XK_KP_Enter: return 0x0D;
        case XK_BackSpace: return 0x08;
        case XK_Tab: return 0x09;
        case XK_Escape: return 0x1B;
        case XK_space: return 0x20;
        case XK_Left: return 0x25;
        case XK_Up: return 0x26;
        case XK_Right: return 0x27;
        case XK_Down: return 0x28;
        case XK_Delete: return 0x2E;
        case XK_Home: return 0x24;
        case XK_End: return 0x23;
        case XK_Prior: return 0x21;
        case XK_Next: return 0x22;
        case XK_Shift_L: case XK_Shift_R: return 0x10;
        case XK_Control_L: case XK_Control_R: return 0x11;
        case XK_Alt_L: case XK_Alt_R: return 0x12;
        default:
            if (ks >= XK_F1 && ks <= XK_F12) return 0x70 + (int)(ks - XK_F1);
            return 0;
    }
}

#else  // без CEF

bool Browser_EnsureInit(const char*, const char*) { return false; }
bool Browser_IsReady() { return false; }
void Browser_Shutdown() {}
void Browser_Tick() {}
bool Browser_GetTexture(unsigned int*, int*, int*) { return false; }
void Browser_SetViewRect(int, int, int, int) {}
void Browser_Resize(int, int) {}
void Browser_Navigate(const char*) {}
void Browser_Back() {}
void Browser_Forward() {}
void Browser_Reload() {}
const char* Browser_Url() { return ""; }
void Browser_HandleXEvent(XEvent&) {}

#endif
