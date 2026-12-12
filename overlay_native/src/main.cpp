// Нативный оверлей Pownlauncher: живёт внутри процесса Minecraft.
//
// Подключается через LD_PRELOAD и перехватывает:
//   glXSwapBuffers - чтобы нарисовать интерфейс поверх кадра игры;
//   XNextEvent     - чтобы получать ввод, не отбирая фокус у игры.
// Отдельного окна нет, поэтому игра не теряет фокус и не сворачивается.

#include <X11/Xlib.h>
#include <GL/gl.h>
#include <GL/glx.h>
#include <dlfcn.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <unistd.h>

#include "imgui.h"
#include "imgui_impl_opengl3.h"
#include "browser.h"
#include "overlay.h"
#include "font_icons.h"
#include "font_regular.h"

static int (*real_XNextEvent)(Display*, XEvent*) = nullptr;
static void (*real_glXSwapBuffers)(Display*, GLXDrawable) = nullptr;

extern "C" void glXSwapBuffers(Display*, GLXDrawable);
extern "C" int XNextEvent(Display*, XEvent*);

// Диагностика: каким путём игра меняет буферы.
static unsigned int (*real_eglSwapBuffers)(void*, void*) = nullptr;
extern "C" unsigned int eglSwapBuffers(void* dpy, void* surf) {
    if (!real_eglSwapBuffers)
        real_eglSwapBuffers = (decltype(real_eglSwapBuffers))dlsym(RTLD_NEXT, "eglSwapBuffers");
    static int n = 0;
    if (std::getenv("POWN_OVERLAY_DEBUG") && (n++ % 300) == 0)
        std::fprintf(stderr, "[pownoverlay] eglSwapBuffers %d\n", n);
    return real_eglSwapBuffers ? real_eglSwapBuffers(dpy, surf) : 0;
}

static void (*real_glfwSwapBuffers)(void*) = nullptr;
static void* (*real_glfwGetCurrentContext)() = nullptr;
static unsigned long (*real_glfwGetX11Window)(void*) = nullptr;
static void* (*real_glfwGetX11Display)() = nullptr;

static void* (*g_real_dlsym)(void*, const char*) = nullptr;
static void* g_glfw_handle = nullptr;

template <typename T>
static T glfw_sym(const char* name) {
    if (!g_glfw_handle || !g_real_dlsym) return (T) nullptr;
    return (T)g_real_dlsym(g_glfw_handle, name);
}

static OverlayState g_overlay;
static void* g_gl_ctx = nullptr;

// Отключаем многопоточную оптимизацию драйвера NVIDIA: его рабочий поток
// падает при отрисовке ImGui внутри чужого GL-контекста. Должно случиться
// до создания контекста, поэтому в конструкторе, а не в overlay().
__attribute__((constructor)) static void overlay_env_ctor() {
    if (!std::getenv("__GL_THREADED_OPTIMIZATIONS"))
        setenv("__GL_THREADED_OPTIMIZATIONS", "0", 1);
}

static void* real_sym_global(const char* lib, const char* name);

// Прямые вызовы GLX-функций в Java-процессе не резолвятся
// (LWJGL грузит libGL локально), поэтому ищем их через dlsym.
static GLXContext (*p_glXGetCurrentContext)() = nullptr;
static void (*p_glXQueryDrawable)(Display*, GLXDrawable, int, unsigned int*) = nullptr;

static GLXContext glx_current_context() {
    if (!p_glXGetCurrentContext)
        p_glXGetCurrentContext = (GLXContext (*)())
            real_sym_global("libGL.so.1", "glXGetCurrentContext");
    return p_glXGetCurrentContext ? p_glXGetCurrentContext() : nullptr;
}

static void glx_query_size(Display* dpy, GLXDrawable d, int* w, int* h) {
    if (!p_glXQueryDrawable)
        p_glXQueryDrawable = (decltype(p_glXQueryDrawable))
            real_sym_global("libGL.so.1", "glXQueryDrawable");
    unsigned int dw = 0, dh = 0;
    if (p_glXQueryDrawable) {
        p_glXQueryDrawable(dpy, d, GLX_WIDTH, &dw);
        p_glXQueryDrawable(dpy, d, GLX_HEIGHT, &dh);
    }
    *w = (int)dw;
    *h = (int)dh;
}

extern "C" unsigned long glfwGetX11Window(void* win);
extern "C" void* glfwGetX11Display();

static void ensure_imgui(void* ctx, int height);
static void render_frame(Display* dpy, Window win, int width, int height);

extern "C" void glfwSwapBuffers(void* win) {
    if (!real_glfwSwapBuffers) return;
    static int n = 0;
    ++n;
    bool dbg = std::getenv("POWN_OVERLAY_DEBUG") && (n == 1 || n % 300 == 0);
    GLXContext glctx = glx_current_context();
    Display* dpy = dbg || g_overlay.open ? (Display*)glfwGetX11Display() : nullptr;
    Window w = win ? (Window)glfwGetX11Window(win) : 0;
    if (dbg)
        std::fprintf(stderr,
                     "[pownoverlay] gswap pid=%d n=%d open=%d imgui=%d glctx=%p win=%p dpy=%p\n",
                     (int)getpid(), n, (int)g_overlay.open, (int)(g_gl_ctx != nullptr),
                     (void*)glctx, (void*)w, (void*)dpy);
    if (g_overlay.open && g_gl_ctx && win && glctx && dpy && w) {
        XWindowAttributes wa;
        if (XGetWindowAttributes(dpy, w, &wa))
            render_frame(dpy, w, wa.width, wa.height);
    }
    real_glfwSwapBuffers(win);
}

extern "C" void* glfwGetCurrentContext() {
    if (!real_glfwGetCurrentContext)
        real_glfwGetCurrentContext = glfw_sym<void* (*)()>("glfwGetCurrentContext");
    return real_glfwGetCurrentContext ? real_glfwGetCurrentContext() : nullptr;
}

extern "C" unsigned long glfwGetX11Window(void* win) {
    if (!real_glfwGetX11Window)
        real_glfwGetX11Window = glfw_sym<unsigned long (*)(void*)>("glfwGetX11Window");
    return real_glfwGetX11Window ? real_glfwGetX11Window(win) : 0;
}

extern "C" void* glfwGetX11Display() {
    if (!real_glfwGetX11Display)
        real_glfwGetX11Display = glfw_sym<void* (*)()>("glfwGetX11Display");
    return real_glfwGetX11Display ? real_glfwGetX11Display() : nullptr;
}

// LWJGL/GLFW грузят libGL и libX11 через dlopen + dlsym, поэтому одной
// подмены символов мало: подменяем нужные имена в dlsym.
extern "C" void* dlsym(void* handle, const char* name) {
    if (!g_real_dlsym) {
        g_real_dlsym = (decltype(g_real_dlsym))dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.34");
        if (!g_real_dlsym)
            g_real_dlsym = (decltype(g_real_dlsym))dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.2.5");
    }
    void* result = g_real_dlsym ? g_real_dlsym(handle, name) : nullptr;
    if (name && handle != RTLD_NEXT && handle != RTLD_DEFAULT) {
        if (!std::strncmp(name, "glfw", 4) && !g_glfw_handle) g_glfw_handle = handle;
        if (!std::strcmp(name, "glXSwapBuffers")) {
            if (result) real_glXSwapBuffers = (decltype(real_glXSwapBuffers))result;
            if (std::getenv("POWN_OVERLAY_DEBUG"))
                std::fprintf(stderr, "[pownoverlay] dlsym glXSwapBuffers handle=%p real=%p\n",
                             handle, result);
            return (void*)&glXSwapBuffers;
        }
        if (!std::strcmp(name, "XNextEvent")) {
            if (result) real_XNextEvent = (decltype(real_XNextEvent))result;
            return (void*)&XNextEvent;
        }
        if (!std::strcmp(name, "eglSwapBuffers")) return (void*)&eglSwapBuffers;
        if (!std::strcmp(name, "glfwSwapBuffers")) {
            real_glfwSwapBuffers = (void (*)(void*))result;
            return (void*)&glfwSwapBuffers;
        }
        if (!std::strcmp(name, "glfwGetCurrentContext")) {
            real_glfwGetCurrentContext = (void* (*)())result;
            return (void*)&glfwGetCurrentContext;
        }
        if (!std::strcmp(name, "glfwGetX11Window")) {
            real_glfwGetX11Window = (unsigned long (*)(void*))result;
            return (void*)&glfwGetX11Window;
        }
        if (!std::strcmp(name, "glfwGetX11Display")) {
            real_glfwGetX11Display = (void* (*)())result;
            return (void*)&glfwGetX11Display;
        }
    }
    return result;
}

static void* real_sym_global(const char* lib, const char* name) {
    void* h = dlopen(lib, RTLD_NOW | RTLD_NOLOAD);
    if (!h) return nullptr;
    return g_real_dlsym ? g_real_dlsym(h, name) : nullptr;
}

OverlayState& overlay() {
    // Ленивая инициализация: OverlayState содержит std::string, поэтому его
    // конструктор выполняется уже после __attribute__((constructor)) и
    // обнулил бы флаги. Здесь всё уже сконструировано.
    static bool inited = false;
    if (!inited) {
        inited = true;
        if (const char* op = std::getenv("POWN_OVERLAY_OPACITY"))
            g_overlay.opacity = (float)std::atof(op);
        const char* start = std::getenv("POWN_OVERLAY_START_OPEN");
        if (start && *start && std::strcmp(start, "0")) g_overlay.open = true;
        if (const char* st = std::getenv("POWN_OVERLAY_STATE"))
            g_overlay.state_path = st;
        if (const char* cd = std::getenv("POWN_CEF_DIR"))
            g_overlay.cef_dir = cd;
        OverlayUI_Load();
        if (std::getenv("POWN_OVERLAY_DEBUG"))
            std::fprintf(stderr, "[pownoverlay] init pid=%d open=%d\n",
                         (int)getpid(), (int)g_overlay.open);
    }
    return g_overlay;
}

static bool g_imgui_ctx = false;
static const char* g_glsl_version = "#version 150";

static double now_seconds() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void detect_glsl() {
    // Версия GL нужна только для выбора GLSL-диалекта шейдеров ImGui.
    void* gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (!gl) return;
    auto get_string = (const GLubyte* (*)(GLenum))dlsym(gl, "glGetString");
    if (!get_string || !get_string(GL_VERSION)) return;
    const char* v = (const char*)get_string(GL_VERSION);
    int major = 0, minor = 0;
    if (v) std::sscanf(v, "%d.%d", &major, &minor);
    if (major >= 3 && (major > 3 || minor >= 2))
        g_glsl_version = "#version 150";   // core profile
    else if (major >= 3)
        g_glsl_version = "#version 130";
    else if (major == 2)
        g_glsl_version = "#version 120";
}

// ImGui инициализируется только в настоящем контексте игры: в раннем
// временном контексте созданные GL-объекты потом невалидны (краш драйвера).
static void ensure_imgui(void* ctx, int height) {
    if (!ctx) return;
    if (!g_imgui_ctx) {
        IMGUI_CHECKVERSION();
        ImGui::CreateContext();
        ImGuiIO& io = ImGui::GetIO();
        io.IniFilename = nullptr;
        io.LogFilename = nullptr;
        // Крупнее шрифт через базовый размер: FontGlobalScale у ImGui 1.93
        // роняет драйвер NVIDIA при отрисовке внутри игры.
        float scale = height > 0
            ? std::fmax(1.0f, std::fmin(2.5f, height / 420.0f)) : 1.0f;
        if (const char* fs = std::getenv("POWN_OVERLAY_FONT_SCALE"))
            scale = (float)std::atof(fs);
        ImFontConfig fcfg;
        fcfg.FontDataOwnedByAtlas = false;
        fcfg.OversampleH = 2;
        fcfg.OversampleV = 1;
        static const ImWchar ranges[] = {0x0020, 0x00FF, 0x0400, 0x045F, 0};
        io.Fonts->AddFontFromMemoryTTF((void*)kFontRegular, (int)kFontRegularLen,
                                       13.0f, &fcfg, ranges);
        // Иконки (Material Icons) сливаем в тот же шрифт.
        ImFontConfig mcfg;
        mcfg.MergeMode = true;
        mcfg.FontDataOwnedByAtlas = false;
        static const ImWchar icon_ranges[] = {0xE000, 0xF8FF, 0};
        io.Fonts->AddFontFromMemoryTTF((void*)kIconFont, (int)kIconFontLen,
                                       13.0f, &mcfg, icon_ranges);
        ImGui::GetStyle().FontSizeBase = 13.0f * scale;
        OverlayUI_SetupStyle();
        g_imgui_ctx = true;
    }
    if (ctx != g_gl_ctx) {
        if (g_gl_ctx) ImGui_ImplOpenGL3_Shutdown();
        detect_glsl();
        ImGui_ImplOpenGL3_Init(g_glsl_version);
        // Шейдеры и буферы создаём сразу: компиляция в момент первой отрисовки
        // посреди игры может зависнуть в драйвере.
        ImGui_ImplOpenGL3_CreateDeviceObjects();
        // Прогреваем и шрифтовый атлас с его текстурой.
        ImGuiIO& io2 = ImGui::GetIO();
        ImVec2 saved = io2.DisplaySize;
        io2.DisplaySize = ImVec2(1280, 720);
        io2.DeltaTime = 1.0f / 60.0f;
        ImGui_ImplOpenGL3_NewFrame();
        ImGui::NewFrame();
        // Прогреваем все вкладки: к первому реальному кадру все глифы
        // уже растеризованы и текстура шрифта загружена.
        OverlayUI_Warmup();
        ImGui::Render();
        ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
        io2.DisplaySize = saved;
        g_gl_ctx = ctx;
    }
}


extern "C" void glXSwapBuffers(Display* dpy, GLXDrawable drawable) {
    if (!real_glXSwapBuffers) {
        real_glXSwapBuffers =
            (decltype(real_glXSwapBuffers))dlsym(RTLD_NEXT, "glXSwapBuffers");
        if (!real_glXSwapBuffers)
            real_glXSwapBuffers = (decltype(real_glXSwapBuffers))
                real_sym_global("libGL.so.1", "glXSwapBuffers");
        if (!real_glXSwapBuffers)
            real_glXSwapBuffers = (decltype(real_glXSwapBuffers))
                real_sym_global("libGLX.so.0", "glXSwapBuffers");
        // libGL может быть ещё не загружен (glfwCreateWindow зовёт swap
        // до готовности контекста) - тогда ничего не делаем.
        if (!real_glXSwapBuffers) return;
    }

    static long swaps = 0;
    ++swaps;

    // Контекст, текущий в этом потоке: надёжнее, чем glfwGetCurrentContext
    // (в ранних вызовах GLFW его ещё нет).
    GLXContext glctx = glx_current_context();
    if (!glctx) {
        real_glXSwapBuffers(dpy, drawable);
        return;
    }

    // Настоящее X11-окно игры (drawable в glXSwapBuffers может быть GLXWindow).
    Display* real_dpy = (Display*)glfwGetX11Display();
    if (!real_dpy) real_dpy = dpy;
    void* glfw_ctx = glfwGetCurrentContext();
    Window game_win = glfw_ctx ? (Window)glfwGetX11Window(glfw_ctx) : 0;

    XWindowAttributes wa;
    std::memset(&wa, 0, sizeof(wa));
    int wa_ok = 0;
    if (game_win) wa_ok = XGetWindowAttributes(real_dpy, game_win, &wa);
    if (!wa_ok) {
        int dw = 0, dh = 0;
        glx_query_size(dpy, drawable, &dw, &dh);
        if (dw && dh) {
            wa.width = dw;
            wa.height = dh;
            wa_ok = 1;
        }
    }

    ensure_imgui((void*)glctx, wa_ok ? wa.height : 0);

    if (std::getenv("POWN_OVERLAY_DEBUG") && (swaps == 1 || swaps % 60 == 0))
        std::fprintf(stderr,
                     "[pownoverlay] swap pid=%d %ld open=%d wa=%d %dx%d win=%lu\n",
                     (int)getpid(), swaps, (int)g_overlay.open, wa_ok,
                     wa_ok ? wa.width : 0, wa_ok ? wa.height : 0, game_win);

    if (g_gl_ctx && g_overlay.open && wa_ok) {
        g_overlay.display = real_dpy;
        g_overlay.window = game_win ? game_win : (Window)drawable;
        g_overlay.width = wa.width;
        g_overlay.height = wa.height;

        render_frame(real_dpy, game_win ? game_win : (Window)drawable,
                     wa.width, wa.height);
    }
    real_glXSwapBuffers(dpy, drawable);
}

// Общая отрисовка кадра оверлея (из glXSwapBuffers или glfwSwapBuffers).
static void render_frame(Display* dpy, Window win, int width, int height) {
    if (!g_gl_ctx || !g_overlay.open || width <= 0 || height <= 0) return;
    if (std::getenv("POWN_OVERLAY_NO_RENDER")) return;  // контрольный режим
    g_overlay.display = dpy;
    g_overlay.window = win;
    g_overlay.width = width;
    g_overlay.height = height;

    static double last_frame = 0;
    double now = now_seconds();
    ImGuiIO& io = ImGui::GetIO();
    io.DisplaySize = ImVec2((float)width, (float)height);
    io.DeltaTime = last_frame ? (float)(now - last_frame) : 1.0f / 60.0f;
    last_frame = now;

    Browser_Tick();
    ImGui_ImplOpenGL3_NewFrame();
    ImGui::NewFrame();
    DrawOverlayUI();
    ImGui::Render();
    ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());

    static int frames = 0;
    if (std::getenv("POWN_OVERLAY_DEBUG") && (frames++ % 100) == 0) {
        ImTextureData* td = ImGui::GetIO().Fonts->TexData;
        std::fprintf(stderr, "[pownoverlay] frame %dx%d fonttex=%dx%d status=%d id=%lld\n",
                     width, height, td ? td->Width : 0, td ? td->Height : 0,
                     td ? (int)td->Status : -1,
                     td ? (long long)td->GetTexID() : -1);
    }

    static int dbg_frames = 0;
    if (std::getenv("POWN_OVERLAY_DEBUG") && dbg_frames < 4) {
        ++dbg_frames;
        if (dbg_frames == 3) {
            ImGuiIO& dio = ImGui::GetIO();
            ImFont* f = ImGui::GetFont();
            std::fprintf(stderr,
                "[pownoverlay] fonts=%d current=%s size=%.1f A=%d CYR=%d ICON=%d tex=%d\n",
                dio.Fonts->Fonts.Size, f ? f->GetDebugName() : "?",
                ImGui::GetFontSize(),
                f ? (int)f->IsGlyphInFont('A') : -1,
                f ? (int)f->IsGlyphInFont(0x0411) : -1,
                f ? (int)f->IsGlyphInFont(0xE80B) : -1,
                dio.Fonts->TexData ? (int)dio.Fonts->TexData->Status : -1);

            if (dio.Fonts->TexData) {
                ImTextureData* td = dio.Fonts->TexData;
                auto bind_tex = (void (*)(unsigned, unsigned))
                    real_sym_global("libGL.so.1", "glBindTexture");
                auto get_tex = (void (*)(unsigned, int, unsigned, unsigned, void*))
                    real_sym_global("libGL.so.1", "glGetTexImage");
                std::fprintf(stderr, "[pownoverlay] fonttex %dx%d id=%lld fmt=%d\n",
                             td->Width, td->Height, (long long)td->GetTexID(),
                             (int)td->Format);
                if (bind_tex && get_tex && td->GetTexID()) {
                    static unsigned char px[1024 * 1024 * 4];
                    bind_tex(0x0DE1, (unsigned)(size_t)td->GetTexID());
                    get_tex(0x0DE1, 0, 0x1908, 0x1401, px);
                    int nonzero = 0, total = td->Width * td->Height;
                    for (int i = 3; i < total * 4; i += 4)
                        if (px[i]) ++nonzero;
                    std::fprintf(stderr, "[pownoverlay] fonttex nonzero=%d/%d\n",
                                 nonzero, total);
                }
            }
        }
    }
}

extern "C" int XNextEvent(Display* dpy, XEvent* ev) {
    if (!real_XNextEvent) {
        real_XNextEvent = (decltype(real_XNextEvent))dlsym(RTLD_NEXT, "XNextEvent");
        if (!real_XNextEvent)
            real_XNextEvent = (decltype(real_XNextEvent))
                real_sym_global("libX11.so.6", "XNextEvent");
        if (!real_XNextEvent) return 0;
    }
    if (std::getenv("POWN_OVERLAY_DEBUG") && XPending(dpy) == 0)
        std::fprintf(stderr, "[pownoverlay] XNextEvent without pending (open=%d)\n",
                     (int)g_overlay.open);
    int rc = real_XNextEvent(dpy, ev);
    g_overlay.display = dpy;
    if (overlay_handle_xevent(dpy, *ev)) {
        // Игре отдаём безобидное событие. Блокироваться в цикле нельзя:
        // этот же поток рисует оверлей, иначе он замрёт.
        Display* ev_dpy = ev->xany.display;
        Window w = ev->xany.window;
        std::memset(ev, 0, sizeof(*ev));
        ev->type = ClientMessage;
        ev->xclient.display = ev_dpy;
        ev->xclient.window = w;
        ev->xclient.message_type = XInternAtom(dpy, "_POWNLAUNCHER_IDLE", False);
        ev->xclient.format = 32;
    }
    return rc;
}

