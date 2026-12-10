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

#include "imgui.h"
#include "imgui_impl_opengl3.h"
#include "overlay.h"

static int (*real_XNextEvent)(Display*, XEvent*) = nullptr;
static void (*real_glXSwapBuffers)(Display*, GLXDrawable) = nullptr;

static OverlayState g_overlay;
OverlayState& overlay() { return g_overlay; }

static bool g_imgui_ready = false;
static const char* g_glsl_version = "#version 150";

static double now_seconds() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void init_imgui() {
    IMGUI_CHECKVERSION();
    ImGui::CreateContext();
    ImGuiIO& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.LogFilename = nullptr;

    // Версия GL нужна только для выбора GLSL-диалекта шейдеров ImGui.
    void* gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (gl) {
        auto get_string = (const GLubyte* (*)(GLenum))dlsym(gl, "glGetString");
        if (get_string && get_string(GL_VERSION)) {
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
    }
    ImGui_ImplOpenGL3_Init(g_glsl_version);
    g_imgui_ready = true;
}

extern "C" void glXSwapBuffers(Display* dpy, GLXDrawable drawable) {
    if (!real_glXSwapBuffers)
        real_glXSwapBuffers =
            (decltype(real_glXSwapBuffers))dlsym(RTLD_NEXT, "glXSwapBuffers");
    if (!g_imgui_ready) init_imgui();

    if (g_imgui_ready && g_overlay.open) {
        XWindowAttributes wa;
        if (XGetWindowAttributes(dpy, (Window)drawable, &wa)) {
            g_overlay.display = dpy;
            g_overlay.window = (Window)drawable;
            g_overlay.width = wa.width;
            g_overlay.height = wa.height;

            static double last_frame = 0;
            double now = now_seconds();
            ImGuiIO& io = ImGui::GetIO();
            io.DisplaySize = ImVec2((float)wa.width, (float)wa.height);
            io.DeltaTime = last_frame ? (float)(now - last_frame) : 1.0f / 60.0f;
            last_frame = now;

            ImGui_ImplOpenGL3_NewFrame();
            ImGui::NewFrame();
            DrawOverlayUI();
            ImGui::Render();
            ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());

            static int frames = 0;
            if (std::getenv("POWN_OVERLAY_DEBUG") && (frames++ % 120) == 0)
                std::fprintf(stderr, "[pownoverlay] frame %dx%d\n",
                             wa.width, wa.height);
        }
    }
    real_glXSwapBuffers(dpy, drawable);
}

extern "C" int XNextEvent(Display* dpy, XEvent* ev) {
    if (!real_XNextEvent)
        real_XNextEvent = (decltype(real_XNextEvent))dlsym(RTLD_NEXT, "XNextEvent");
    int rc = real_XNextEvent(dpy, ev);
    g_overlay.display = dpy;
    if (overlay_handle_xevent(dpy, *ev)) {
        // Игре отдаём безобидное событие. Блокироваться в цикле нельзя:
        // этот же поток рисует оверлей, иначе он замрёт.
        Window w = ev->xany.window;
        std::memset(ev, 0, sizeof(*ev));
        ev->type = ClientMessage;
        ev->xclient.window = w;
        ev->xclient.message_type = XInternAtom(dpy, "_POWNLAUNCHER_IDLE", False);
        ev->xclient.format = 32;
    }
    return rc;
}

__attribute__((constructor)) static void overlay_ctor() {
    if (const char* op = std::getenv("POWN_OVERLAY_OPACITY"))
        g_overlay.opacity = (float)std::atof(op);
    if (std::getenv("POWN_OVERLAY_START_OPEN")) g_overlay.open = true;
    OverlayUI_Load();
}
