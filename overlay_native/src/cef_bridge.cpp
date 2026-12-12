// cef_bridge: отдельный процесс с CEF (offscreen rendering).
// Оверлей в Java-процессе общается с ним по Unix-сокету, кадры идут через
// разделяемую память. Так CEF не внедряется в JVM.
#include <fcntl.h>
#include <poll.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "include/cef_app.h"
#include "include/cef_browser.h"
#include "include/cef_client.h"
#include "include/cef_life_span_handler.h"
#include "include/cef_render_handler.h"

#include "cef_bridge.h"

static CefFrameHeader* g_hdr = nullptr;
static unsigned char* g_px = nullptr;
static int g_view_w = 800;
static int g_view_h = 600;
static CefRefPtr<CefBrowser> g_browser;
static std::string g_url = "https://duckduckgo.com/";

// ------------------------------------------------------------------ обработчики

class RenderHandler : public CefRenderHandler {
public:
    void GetViewRect(CefRefPtr<CefBrowser>, CefRect& rect) override {
        rect = CefRect(0, 0, g_view_w > 0 ? g_view_w : 1, g_view_h > 0 ? g_view_h : 1);
    }

    void OnPaint(CefRefPtr<CefBrowser>, PaintElementType type, const RectList&,
                 const void* buffer, int width, int height) override {
        if (type != PET_VIEW || !g_hdr || !buffer || width <= 0 || height <= 0) return;
        if ((size_t)width * height * 4 > (size_t)kCefMaxPixels) return;
        g_hdr->seq |= 1;  // идёт запись
        g_hdr->width = width;
        g_hdr->height = height;
        std::memcpy(g_px, buffer, (size_t)width * height * 4);
        g_hdr->seq += 1;  // кадр готов (чётный)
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
        browser->GetHost()->WasHidden(false);
        browser->GetHost()->SetFocus(true);
    }

    IMPLEMENT_REFCOUNTING(Client);
};

class BridgeApp : public CefApp, public CefBrowserProcessHandler {
public:
    CefRefPtr<CefBrowserProcessHandler> GetBrowserProcessHandler() override {
        return this;
    }

    void OnBeforeCommandLineProcessing(const CefString&,
                                       CefRefPtr<CefCommandLine> command_line) override {
        command_line->AppendSwitch("disable-gpu");
        command_line->AppendSwitch("disable-gpu-compositing");
        command_line->AppendSwitch("disable-dev-shm-usage");
    }

    void OnContextInitialized() override {
        CefWindowInfo info;
        info.SetAsWindowless(0);
        CefBrowserSettings bsettings;
        CefBrowserHost::CreateBrowser(info, new Client(), g_url, bsettings,
                                      nullptr, nullptr);
    }

    IMPLEMENT_REFCOUNTING(BridgeApp);
};

// -------------------------------------------------------------------- команды

static int vk_from_keysym(unsigned long ks) {
    if (ks >= 0x61 && ks <= 0x7a) return 'A' + (int)(ks - 0x61);   // a..z
    if (ks >= 0x41 && ks <= 0x5a) return (int)ks;                  // A..Z
    if (ks >= 0x30 && ks <= 0x39) return (int)ks;                  // 0..9
    switch (ks) {
        case 0xff0d: return 0x0D;  // Return
        case 0xff08: return 0x08;  // BackSpace
        case 0xff09: return 0x09;  // Tab
        case 0xff1b: return 0x1B;  // Escape
        case 0x20: return 0x20;    // space
        case 0xff51: return 0x25;  // Left
        case 0xff52: return 0x26;  // Up
        case 0xff53: return 0x27;  // Right
        case 0xff54: return 0x28;  // Down
        case 0xffff: return 0x2E;  // Delete
        case 0xff50: return 0x24;  // Home
        case 0xff57: return 0x23;  // End
        case 0xffe1: case 0xffe2: return 0x10;  // Shift
        case 0xffe3: case 0xffe4: return 0x11;  // Control
        case 0xffe9: case 0xffea: return 0x12;  // Alt
        default: return 0;
    }
}

static void handle_line(const char* line) {
    if (!g_browser) return;
    CefRefPtr<CefBrowserHost> host = g_browser->GetHost();
    char cmd[32] = {0};
    if (std::sscanf(line, "%31s", cmd) != 1) return;

    if (!std::strcmp(cmd, "resize")) {
        int w = 0, h = 0;
        if (std::sscanf(line, "%*s %d %d", &w, &h) == 2 && w > 0 && h > 0) {
            g_view_w = w;
            g_view_h = h;
            host->WasResized();
        }
    } else if (!std::strcmp(cmd, "navigate")) {
        const char* url = line + 8;
        while (*url == ' ') ++url;
        if (*url) g_browser->GetMainFrame()->LoadURL(url);
    } else if (!std::strcmp(cmd, "back")) {
        g_browser->GoBack();
    } else if (!std::strcmp(cmd, "forward")) {
        g_browser->GoForward();
    } else if (!std::strcmp(cmd, "reload")) {
        g_browser->Reload();
    } else if (!std::strcmp(cmd, "mm")) {
        int x = 0, y = 0;
        if (std::sscanf(line, "%*s %d %d", &x, &y) == 2) {
            CefMouseEvent me;
            me.x = x;
            me.y = y;
            host->SendMouseMoveEvent(me, false);
        }
    } else if (!std::strcmp(cmd, "mb")) {
        int x = 0, y = 0, btn = 1, down = 1;
        if (std::sscanf(line, "%*s %d %d %d %d", &x, &y, &btn, &down) == 4) {
            CefMouseEvent me;
            me.x = x;
            me.y = y;
            cef_mouse_button_type_t mb =
                btn == 1 ? MBT_LEFT : (btn == 3 ? MBT_RIGHT : MBT_MIDDLE);
            host->SendMouseClickEvent(me, mb, down ? false : true, 1);
        }
    } else if (!std::strcmp(cmd, "mw")) {
        int x = 0, y = 0, delta = 0;
        if (std::sscanf(line, "%*s %d %d %d", &x, &y, &delta) == 3) {
            CefMouseEvent me;
            me.x = x;
            me.y = y;
            host->SendMouseWheelEvent(me, 0, delta);
        }
    } else if (!std::strcmp(cmd, "key")) {
        unsigned long ks = 0;
        int down = 1;
        if (std::sscanf(line, "%*s %lu %d", &ks, &down) == 2) {
            CefKeyEvent ke;
            ke.type = down ? KEYEVENT_RAWKEYDOWN : KEYEVENT_KEYUP;
            ke.windows_key_code = vk_from_keysym(ks);
            if (!ke.windows_key_code) return;
            if (down && ks > 0x20 && ks < 0x7f) {
                ke.type = KEYEVENT_CHAR;
                ke.character = (char)ks;
                ke.unmodified_character = (char)ks;
            }
            host->SendKeyEvent(ke);
        }
    }
}

// ------------------------------------------------------------------------ main

int main(int argc, char** argv) {
    std::string socket_path, shm_name;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--socket") && i + 1 < argc) socket_path = argv[++i];
        else if (!std::strcmp(argv[i], "--shm") && i + 1 < argc) shm_name = argv[++i];
        else if (!std::strcmp(argv[i], "--url") && i + 1 < argc) g_url = argv[++i];
        else if (!std::strcmp(argv[i], "--width") && i + 1 < argc) g_view_w = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--height") && i + 1 < argc) g_view_h = std::atoi(argv[++i]);
    }

    CefMainArgs main_args(argc, argv);
    int exit_code = CefExecuteProcess(main_args, nullptr, nullptr);
    if (exit_code >= 0) return exit_code;

    if (socket_path.empty() || shm_name.empty()) {
        std::fprintf(stderr, "usage: cef_bridge --socket PATH --shm NAME [--url URL]\\n");
        return 1;
    }

    int shm_fd = shm_open(shm_name.c_str(), O_CREAT | O_RDWR, 0600);
    if (shm_fd < 0) {
        std::perror("shm_open");
        return 1;
    }
    if (ftruncate(shm_fd, (off_t)cef_shm_size()) != 0) {
        std::perror("ftruncate");
        return 1;
    }
    void* mem = mmap(nullptr, cef_shm_size(), PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
    if (mem == MAP_FAILED) {
        std::perror("mmap");
        return 1;
    }
    g_hdr = (CefFrameHeader*)mem;
    g_px = (unsigned char*)mem + sizeof(CefFrameHeader);
    g_hdr->seq = 0;

    int srv = socket(AF_UNIX, SOCK_STREAM, 0);
    sockaddr_un addr;
    std::memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    std::strncpy(addr.sun_path, socket_path.c_str(), sizeof(addr.sun_path) - 1);
    unlink(socket_path.c_str());
    if (bind(srv, (sockaddr*)&addr, sizeof(addr)) != 0 || listen(srv, 1) != 0) {
        std::perror("bind/listen");
        return 1;
    }
    fcntl(srv, F_SETFL, O_NONBLOCK);

    CefSettings settings;
    settings.no_sandbox = true;
    settings.windowless_rendering_enabled = true;
    settings.external_message_pump = true;
    settings.log_severity = LOGSEVERITY_WARNING;
    const char* cef_dir = std::getenv("POWN_CEF_DIR");
    if (cef_dir && *cef_dir) {
        CefString(&settings.resources_dir_path) = std::string(cef_dir) + "/Resources";
        CefString(&settings.locales_dir_path) = std::string(cef_dir) + "/Resources/locales";
    }
    const char* home = std::getenv("HOME");
    std::string cache = std::string(home ? home : ".") + "/.local/share/pownlauncher/cef_bridge";
    CefString(&settings.root_cache_path) = cache;
    CefString(&settings.cache_path) = cache + "/cache";

    CefRefPtr<BridgeApp> app = new BridgeApp();
    if (!CefInitialize(main_args, settings, app, nullptr)) {
        std::fprintf(stderr, "cef_bridge: CefInitialize failed\\n");
        return 1;
    }

    int client = -1;
    std::string pending;
    bool running = true;
    while (running) {
        CefDoMessageLoopWork();

        if (client < 0) {
            client = accept(srv, nullptr, nullptr);
            if (client >= 0) fcntl(client, F_SETFL, O_NONBLOCK);
        } else {
            char buf[4096];
            ssize_t n = read(client, buf, sizeof(buf));
            if (n > 0) {
                pending.append(buf, (size_t)n);
                size_t pos;
                while ((pos = pending.find('\\n')) != std::string::npos) {
                    std::string line = pending.substr(0, pos);
                    pending.erase(0, pos + 1);
                    handle_line(line.c_str());
                }
            } else if (n == 0) {
                running = false;  // оверлей закрылся
            }
        }
        usleep(2000);
    }

    if (g_browser) {
        g_browser->GetHost()->CloseBrowser(true);
        g_browser = nullptr;
    }
    CefShutdown();
    if (client >= 0) close(client);
    close(srv);
    unlink(socket_path.c_str());
    shm_unlink(shm_name.c_str());
    return 0;
}
