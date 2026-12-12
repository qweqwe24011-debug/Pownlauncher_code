// Встроенный браузер оверлея. CEF живёт в отдельном процессе-мосте
// (cef_bridge), кадры приходят через разделяемую память, ввод - по сокету.
#include "browser.h"

#include <X11/Xutil.h>
#include <X11/keysym.h>

#include <csignal>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unistd.h>

#ifdef WITH_CEF

#include <dlfcn.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>

#include "cef_bridge.h"

static int g_sock = -1;
static CefFrameHeader* g_hdr = nullptr;
static unsigned char* g_map = nullptr;
static std::string g_shm_name;
static std::string g_sock_path;
static pid_t g_bridge_pid = 0;
static unsigned g_last_seq = 0;
static unsigned int g_texture = 0;
static int g_tex_w = 0, g_tex_h = 0;
static int g_view_x = 0, g_view_y = 0, g_view_w = 800, g_view_h = 500;
static std::string g_url = "https://duckduckgo.com/";
static bool g_ready = false;

static void* gl_sym(const char* name) {
    static void* gl = nullptr;
    if (!gl) gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_GLOBAL);
    return gl ? dlsym(gl, name) : nullptr;
}

static void send_cmd(const char* fmt, ...) {
    if (g_sock < 0) return;
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = std::vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n > 0) {
        ssize_t ignored = write(g_sock, buf, (size_t)n);
        (void)ignored;
    }
}

static std::string find_bridge() {
    if (const char* p = std::getenv("POWN_CEF_BRIDGE")) return p;
    Dl_info info;
    if (dladdr((void*)&Browser_EnsureInit, &info) && info.dli_fname) {
        std::string dir = info.dli_fname;
        size_t slash = dir.find_last_of('/');
        if (slash != std::string::npos) {
            std::string p = dir.substr(0, slash) + "/cef_bridge";
            if (access(p.c_str(), X_OK) == 0) return p;
        }
    }
    if (const char* cef = std::getenv("POWN_CEF_DIR")) {
        std::string p = std::string(cef) + "/cef_bridge";
        if (access(p.c_str(), X_OK) == 0) return p;
    }
    return "";
}

bool Browser_EnsureInit(const char* cef_dir, const char* data_dir) {
    (void)cef_dir;
    (void)data_dir;
    if (g_ready) return true;
    std::string bridge = find_bridge();
    if (bridge.empty()) {
        std::fprintf(stderr, "[pownoverlay] cef_bridge не найден\\n");
        return false;
    }

    char sock[128], shm[128];
    std::snprintf(sock, sizeof(sock), "/tmp/pown-cef-%d.sock", (int)getpid());
    std::snprintf(shm, sizeof(shm), "/pown-cef-%d", (int)getpid());
    g_sock_path = sock;
    g_shm_name = shm;

    pid_t pid = fork();
    if (pid == 0) {
        // Мост не должен получить наш LD_PRELOAD (хуки X/GL).
        unsetenv("LD_PRELOAD");
        char wbuf[16], hbuf[16];
        std::snprintf(wbuf, sizeof(wbuf), "%d", g_view_w);
        std::snprintf(hbuf, sizeof(hbuf), "%d", g_view_h);
        execl(bridge.c_str(), bridge.c_str(), "--socket", sock, "--shm", shm,
              "--url", g_url.c_str(), "--width", wbuf, "--height", hbuf,
              (char*)nullptr);
        _exit(127);
    }
    if (pid < 0) return false;
    g_bridge_pid = pid;

    // ждём, пока мост поднимется (сокет + разделяемая память)
    for (int i = 0; i < 800 && g_sock < 0; ++i) {
        int fd = socket(AF_UNIX, SOCK_STREAM, 0);
        sockaddr_un addr;
        std::memset(&addr, 0, sizeof(addr));
        addr.sun_family = AF_UNIX;
        std::strncpy(addr.sun_path, sock, sizeof(addr.sun_path) - 1);
        if (connect(fd, (sockaddr*)&addr, sizeof(addr)) == 0) {
            g_sock = fd;
        } else {
            close(fd);
            usleep(10000);
        }
    }
    if (g_sock < 0) {
        std::fprintf(stderr, "[pownoverlay] cef_bridge не отвечает\\n");
        return false;
    }

    int shm_fd = -1;
    for (int i = 0; i < 400 && shm_fd < 0; ++i) {
        shm_fd = shm_open(shm, O_RDWR, 0600);
        if (shm_fd < 0) usleep(10000);
    }
    if (shm_fd < 0) return false;
    void* mem = mmap(nullptr, cef_shm_size(), PROT_READ, MAP_SHARED, shm_fd, 0);
    close(shm_fd);
    if (mem == MAP_FAILED) return false;
    g_map = (unsigned char*)mem;
    g_hdr = (CefFrameHeader*)g_map;
    g_ready = true;
    send_cmd("resize %d %d\n", g_view_w, g_view_h);
    return true;
}

bool Browser_IsReady() { return g_ready; }

void Browser_Tick() {
    if (!g_ready || !g_hdr) return;
    uint32_t seq = g_hdr->seq;
    if (seq == g_last_seq || (seq & 1)) return;
    int w = g_hdr->width;
    int h = g_hdr->height;
    if (w <= 0 || h <= 0 || (size_t)w * h * 4 > (size_t)kCefMaxPixels) return;
    g_last_seq = seq;

    const unsigned char* px = g_map + sizeof(CefFrameHeader);
    auto gen = (void (*)(int, unsigned int*))gl_sym("glGenTextures");
    auto bind = (void (*)(unsigned int, unsigned int))gl_sym("glBindTexture");
    auto tex2d = (void (*)(unsigned int, int, int, int, int, int, unsigned int,
                          unsigned int, const void*))gl_sym("glTexImage2D");
    auto param = (void (*)(unsigned int, unsigned int, int))gl_sym("glTexParameteri");
    if (!gen || !bind || !tex2d || !param) return;
    if (!g_texture) gen(1, &g_texture);
    bind(0x0DE1 /*GL_TEXTURE_2D*/, g_texture);
    param(0x0DE1, 0x2801 /*MIN_FILTER*/, 0x2601 /*LINEAR*/);
    param(0x0DE1, 0x2800 /*MAG_FILTER*/, 0x2601);
    param(0x0DE1, 0x2802 /*WRAP_S*/, 0x812F /*CLAMP_TO_EDGE*/);
    param(0x0DE1, 0x2803 /*WRAP_T*/, 0x812F);
    g_tex_w = w;
    g_tex_h = h;
    // CEF отдаёт BGRA - грузим как есть, без копирования.
    tex2d(0x0DE1, 0, 0x8058 /*RGBA8*/, w, h, 0, 0x80E1 /*GL_BGRA*/,
          0x1401 /*UNSIGNED_BYTE*/, px);
    bind(0x0DE1, 0);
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
    send_cmd("resize %d %d\n", w, h);
}

void Browser_Navigate(const char* url) {
    if (!url || !*url) return;
    std::string u = url;
    if (u.find("://") == std::string::npos) {
        if (u.find(' ') == std::string::npos && u.find('.') != std::string::npos)
            u = "https://" + u;
        else
            u = "https://duckduckgo.com/?q=" + u;
    }
    g_url = u;
    send_cmd("navigate %s\n", u.c_str());
}

void Browser_Back() { send_cmd("back\n"); }
void Browser_Forward() { send_cmd("forward\n"); }
void Browser_Reload() { send_cmd("reload\n"); }
const char* Browser_Url() { return g_url.c_str(); }

void Browser_HandleXEvent(XEvent& ev) {
    if (!g_ready) return;
    switch (ev.type) {
        case MotionNotify:
            send_cmd("mm %d %d\n", ev.xmotion.x - g_view_x, ev.xmotion.y - g_view_y);
            break;
        case ButtonPress:
        case ButtonRelease: {
            int x = ev.xbutton.x - g_view_x;
            int y = ev.xbutton.y - g_view_y;
            if (x < 0 || y < 0 || x >= g_view_w || y >= g_view_h) break;
            bool down = ev.type == ButtonPress;
            if (ev.xbutton.button >= 1 && ev.xbutton.button <= 3)
                send_cmd("mb %d %d %d %d\n", x, y, (int)ev.xbutton.button, down ? 1 : 0);
            else if (ev.xbutton.button == Button4 && down)
                send_cmd("mw %d %d %d\n", x, y, 53);
            else if (ev.xbutton.button == Button5 && down)
                send_cmd("mw %d %d %d\n", x, y, -53);
            break;
        }
        case KeyPress:
        case KeyRelease: {
            KeySym ks = XLookupKeysym(&ev.xkey, 0);
            send_cmd("key %lu %d\n", (unsigned long)ks,
                     ev.type == KeyPress ? 1 : 0);
            break;
        }
        default:
            break;
    }
}

static void bridge_cleanup() {
    if (g_sock >= 0) {
        close(g_sock);  // мост завершится сам
        g_sock = -1;
    }
    if (g_bridge_pid > 0) {
        for (int i = 0; i < 100; ++i) {
            if (waitpid(g_bridge_pid, nullptr, WNOHANG) == g_bridge_pid) {
                g_bridge_pid = 0;
                break;
            }
            usleep(10000);
        }
        if (g_bridge_pid > 0) kill(g_bridge_pid, SIGKILL);
        g_bridge_pid = 0;
    }
    if (g_map) {
        munmap(g_map, cef_shm_size());
        g_map = nullptr;
        g_hdr = nullptr;
    }
    if (!g_shm_name.empty()) shm_unlink(g_shm_name.c_str());
    if (!g_sock_path.empty()) unlink(g_sock_path.c_str());
    g_ready = false;
}

__attribute__((destructor)) static void browser_dtor() { bridge_cleanup(); }

#else  // без CEF

bool Browser_EnsureInit(const char*, const char*) { return false; }
bool Browser_IsReady() { return false; }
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
