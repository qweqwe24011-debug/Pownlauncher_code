// Интерфейс нативного оверлея на ImGui.
#include <X11/Xlib.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <string>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "imgui.h"
#include "browser.h"
#include "overlay.h"

static int g_tab = 0;

static void big_text(const char* text, float scale, ImU32 color);

static void center_x(float item_w) {
    // Считаем от начала контента окна, а не от текущего курсора:
    // GetContentRegionAvail() зависит от курсора и копил сдвиг.
    float start = ImGui::GetCursorStartPos().x;
    float cur = ImGui::GetCursorPosX();
    float avail = ImGui::GetContentRegionAvail().x + (cur - start);
    if (std::getenv("POWN_OVERLAY_DEBUG"))
        std::fprintf(stderr, "[pownoverlay] cx start=%.0f cur=%.0f avail=%.0f w=%.0f\n",
                     (double)start, (double)cur, (double)avail, (double)item_w);
    if (item_w < avail)
        ImGui::SetCursorPosX(start + (avail - item_w) * 0.5f);
}

static const char* kTabs[] = {"Браузер", "Калькулятор", "Todo", "Таймер",
                             "Заметки", "Часы", "Будильник", "Секундомер"};

// Material Icons (Private Use Area) для нижней панели.
static const unsigned kPageIcons[] = {0xE80B, 0xEA5F, 0xE153, 0xE425,
                                      0xE745, 0xE8B5, 0xE855, 0xE9E4};

static const char* icon_utf8(unsigned cp) {
    static char buf[4][5];
    static int idx = 0;
    char* b = buf[idx++ & 3];
    int n = 0;
    if (cp < 0x800) {
        b[n++] = (char)(0xC0 | (cp >> 6));
        b[n++] = (char)(0x80 | (cp & 0x3F));
    } else {
        b[n++] = (char)(0xE0 | (cp >> 12));
        b[n++] = (char)(0x80 | ((cp >> 6) & 0x3F));
        b[n++] = (char)(0x80 | (cp & 0x3F));
    }
    b[n] = 0;
    return b;
}

// ---------------------------------------------------------------- калькулятор

static char g_calc_expr[192] = "";
static double g_calc_value = 0;
static bool g_calc_error = false;
static char g_calc_hist[8][256];
static int g_calc_hist_count = 0;

struct ExprParser {
    const char* s;
    bool ok = true;

    void ws() { while (*s == ' ') ++s; }

    double expr() {
        double v = term();
        for (;;) {
            ws();
            if (*s == '+') { ++s; v += term(); }
            else if (*s == '-') { ++s; v -= term(); }
            else return v;
        }
    }

    double term() {
        double v = unary();
        for (;;) {
            ws();
            if (*s == '*') { ++s; v *= unary(); }
            else if (*s == '/') {
                ++s;
                double d = unary();
                if (d == 0) { ok = false; return 0; }
                v /= d;
            } else if (*s == '%') {
                ++s;
                double d = unary();
                if (d == 0) { ok = false; return 0; }
                v = std::fmod(v, d);
            } else return v;
        }
    }

    double unary() {
        ws();
        if (*s == '-') { ++s; return -unary(); }
        if (*s == '+') { ++s; return unary(); }
        return power();
    }

    double power() {
        double v = primary();
        ws();
        if (*s == '^') { ++s; v = std::pow(v, unary()); }
        return v;
    }

    double primary() {
        ws();
        if (*s == '(') {
            ++s;
            double v = expr();
            ws();
            if (*s == ')') ++s; else ok = false;
            return v;
        }
        if ((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z')) {
            char name[16];
            int n = 0;
            while (((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z')) && n < 15)
                name[n++] = *s++;
            name[n] = 0;
            ws();
            if (*s == '(') {
                ++s;
                double a = expr();
                ws();
                if (*s == ')') ++s; else ok = false;
                if (!std::strcmp(name, "sqrt")) return std::sqrt(a);
                if (!std::strcmp(name, "sin")) return std::sin(a);
                if (!std::strcmp(name, "cos")) return std::cos(a);
                if (!std::strcmp(name, "tan")) return std::tan(a);
                if (!std::strcmp(name, "abs")) return std::fabs(a);
                if (!std::strcmp(name, "log")) return std::log(a);
                if (!std::strcmp(name, "floor")) return std::floor(a);
                if (!std::strcmp(name, "ceil")) return std::ceil(a);
                ok = false;
                return 0;
            }
            if (!std::strcmp(name, "pi")) return M_PI;
            if (!std::strcmp(name, "e")) return M_E;
            ok = false;
            return 0;
        }
        char* end = nullptr;
        double v = std::strtod(s, &end);
        if (end == s) { ok = false; return 0; }
        s = end;
        return v;
    }
};

static void calc_eval() {
    ExprParser p{g_calc_expr, true};
    double v = p.expr();
    p.ws();
    if (p.ok && *p.s == 0 && std::isfinite(v)) {
        g_calc_value = v;
        g_calc_error = false;
        if (g_calc_hist_count < 8) ++g_calc_hist_count;
        for (int i = g_calc_hist_count - 1; i > 0; --i)
            std::snprintf(g_calc_hist[i], sizeof(g_calc_hist[i]), "%s", g_calc_hist[i - 1]);
        std::snprintf(g_calc_hist[0], sizeof(g_calc_hist[0]), "%s = %.10g",
                      g_calc_expr, v);
    } else {
        g_calc_error = true;
    }
}

static void DrawCalculator() {
    ImGui::SetNextItemWidth(420);
    if (ImGui::InputText("##expr", g_calc_expr, sizeof(g_calc_expr),
                         ImGuiInputTextFlags_EnterReturnsTrue))
        calc_eval();
    if (g_calc_error)
        ImGui::TextColored(ImVec4(1, 0.23f, 0.23f, 1), "ошибка в выражении");
    else
        ImGui::TextColored(ImVec4(0.62f, 0.8f, 0.2f, 1), "= %.10g", g_calc_value);

    static const char* keys[] = {"7", "8", "9", "/", "4", "5", "6", "*",
                                 "1", "2", "3", "-", "0", ".", "+", "="};
    float gap = ImGui::GetStyle().ItemSpacing.x;
    float kw = (ImGui::GetContentRegionAvail().x - gap * 3) / 4.0f;
    for (int i = 0; i < 16; ++i) {
        if (i % 4) ImGui::SameLine();
        if (ImGui::Button(keys[i], ImVec2(kw, ImGui::GetFontSize() * 1.9f))) {
            if (!std::strcmp(keys[i], "=")) {
                calc_eval();
            } else {
                size_t n = std::strlen(g_calc_expr);
                if (n + 2 < sizeof(g_calc_expr)) {
                    g_calc_expr[n] = keys[i][0];
                    g_calc_expr[n + 1] = 0;
                }
            }
        }
    }
    ImGui::Separator();
    for (int i = 0; i < g_calc_hist_count; ++i)
        ImGui::TextDisabled("%s", g_calc_hist[i]);
}

// ----------------------------------------------------------------------- todo

struct TodoItem {
    char text[128];
    bool done;
};

static TodoItem g_todos[64];
static int g_todo_count = 0;
static char g_todo_input[128] = "";

static void todo_add() {
    if (!g_todo_input[0] || g_todo_count >= 64) return;
    std::snprintf(g_todos[g_todo_count].text, sizeof(g_todos[0].text), "%s",
                  g_todo_input);
    g_todos[g_todo_count].done = false;
    ++g_todo_count;
    g_todo_input[0] = 0;
}

static void DrawTodo() {
    ImGui::SetNextItemWidth(360);
    if (ImGui::InputText("##new", g_todo_input, sizeof(g_todo_input),
                         ImGuiInputTextFlags_EnterReturnsTrue))
        todo_add();
    ImGui::SameLine();
    if (ImGui::Button("Добавить")) todo_add();

    int remove = -1;
    for (int i = 0; i < g_todo_count; ++i) {
        ImGui::PushID(i);
        ImGui::Checkbox("##done", &g_todos[i].done);
        ImGui::SameLine();
        if (g_todos[i].done)
            ImGui::TextDisabled("%s", g_todos[i].text);
        else
            ImGui::TextUnformatted(g_todos[i].text);
        ImGui::SameLine();
        if (ImGui::SmallButton("x")) remove = i;
        ImGui::PopID();
    }
    if (remove >= 0) {
        for (int j = remove; j < g_todo_count - 1; ++j) g_todos[j] = g_todos[j + 1];
        --g_todo_count;
    }
}

// --------------------------------------------------------------------- таймер

static int g_timer_min = 5;
static float g_timer_left = 0;
static bool g_timer_running = false;

static void play_bell_sound() {
    // Короткий WAV генерируем один раз и играем системным плеером.
    static const char* path = "/tmp/pownlauncher_bell.wav";
    static bool made = false;
    if (!made) {
        made = true;
        FILE* f = std::fopen(path, "wb");
        if (f) {
            const int rate = 44100, samples = rate * 3 / 2;
            const unsigned data = (unsigned)samples * 2;
            auto u32 = [f](unsigned v) { std::fwrite(&v, 4, 1, f); };
            auto u16 = [f](unsigned short v) { std::fwrite(&v, 2, 1, f); };
            std::fwrite("RIFF", 1, 4, f); u32(36 + data);
            std::fwrite("WAVEfmt ", 1, 8, f); u32(16); u16(1); u16(1);
            u32(rate); u32(rate * 2); u16(2); u16(16);
            std::fwrite("data", 1, 4, f); u32(data);
            for (int i = 0; i < samples; ++i) {
                double t = (double)i / rate;
                double env = (1.0 - t / 1.5);
                double v = std::sin(2 * M_PI * 880 * t) + 0.5 * std::sin(2 * M_PI * 1320 * t);
                short sv = (short)(v * env * 9000);
                std::fwrite(&sv, 2, 1, f);
            }
            std::fclose(f);
        }
    }
    const char* players[] = {"paplay", "pw-play", "aplay", nullptr};
    for (int i = 0; players[i]; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            execlp(players[i], players[i], path, (char*)nullptr);
            _exit(127);
        }
        if (pid > 0) return;
    }
}

static void bell() {
    if (overlay().display) XBell(overlay().display, 100);
    play_bell_sound();
}

static void DrawTimer() {
    center_x(260);
    ImGui::BeginGroup();
    int s_left = (int)g_timer_left;
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%02d:%02d", s_left / 60, s_left % 60);
    ImGui::TextColored(ImVec4(0.62f, 0.8f, 0.2f, 1), "%s", buf);
    if (ImGui::Button("-##min", ImVec2(30, 30))) g_timer_min = g_timer_min > 0 ? g_timer_min - 1 : 0;
    ImGui::SameLine();
    ImGui::Text("%02d", g_timer_min);
    ImGui::SameLine();
    if (ImGui::Button("+##min", ImVec2(30, 30))) g_timer_min = g_timer_min < 999 ? g_timer_min + 1 : 999;
    ImGui::SameLine();
    ImGui::TextUnformatted("Минуты");
    if (ImGui::Button("Старт")) {
        if (g_timer_left <= 0) g_timer_left = (float)g_timer_min * 60.0f;
        g_timer_running = true;
    }
    ImGui::SameLine();
    if (ImGui::Button("Пауза")) g_timer_running = false;
    ImGui::SameLine();
    if (ImGui::Button("Сброс")) { g_timer_running = false; g_timer_left = 0; }
    ImGui::EndGroup();
}



// ----------------------------------------------------------------- секундомер

static double g_stopwatch = 0;
static bool g_stopwatch_run = false;

static void DrawStopwatch() {
    int total = (int)g_stopwatch;
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%02d:%02d.%02d", total / 60, total % 60,
                  (int)((g_stopwatch - total) * 100));
    big_text(buf, 2.2f, IM_COL32(229, 224, 208, 255));
    center_x(190);
    ImGui::BeginGroup();
    if (ImGui::Button("Старт")) g_stopwatch_run = true;
    ImGui::SameLine();
    if (ImGui::Button("Стоп")) g_stopwatch_run = false;
    ImGui::SameLine();
    if (ImGui::Button("Сброс")) { g_stopwatch_run = false; g_stopwatch = 0; }
    ImGui::EndGroup();
}

// -------------------------------------------------------------------- заметки

static char g_notes[8192] = "";

static void DrawNotes() {
    ImGui::InputTextMultiline("##notes", g_notes, sizeof(g_notes),
                              ImVec2(-1, 320));
    static char last_saved[sizeof(g_notes)] = "";
    static double last_save_time = 0;
    double now = ImGui::GetTime();
    if (std::strcmp(last_saved, g_notes) != 0 && now - last_save_time > 2.0) {
        last_save_time = now;
        std::snprintf(last_saved, sizeof(last_saved), "%s", g_notes);
        OverlayUI_Save();
    }
}

// ----------------------------------------------------------------------- часы

static void big_text(const char* text, float scale, ImU32 color) {
    // Только один размер шрифта на весь оверлей: динамический бейк других
    // размеров в ImGui 1.93 портит глифы в атласе (глюки с цифрами).
    (void)scale;
    float w = ImGui::CalcTextSize(text).x;
    center_x(w);
    ImGui::PushStyleColor(ImGuiCol_Text, color);
    ImGui::TextUnformatted(text);
    ImGui::PopStyleColor();
    ImGui::Spacing();
}

static void DrawClock() {
    time_t t = time(nullptr);
    struct tm tm;
    localtime_r(&t, &tm);
    char time_buf[32], date_buf[64];
    std::strftime(time_buf, sizeof(time_buf), "%H:%M:%S", &tm);
    std::strftime(date_buf, sizeof(date_buf), "%d.%m.%Y", &tm);
    ImGui::Dummy(ImVec2(0, ImGui::GetContentRegionAvail().y * 0.32f));
    big_text(time_buf, 2.4f, IM_COL32(229, 224, 208, 255));
    float w = ImGui::CalcTextSize(date_buf).x;
    center_x(w);
    ImGui::TextDisabled("%s", date_buf);
}

// ------------------------------------------------------------------ будильник

static bool g_alarm_on = false;
static int g_alarm_h = 7;
static int g_alarm_m = 30;
static bool g_alarm_fired = false;

static void DrawAlarm() {
    center_x(210);
    ImGui::BeginGroup();
    if (ImGui::Button("-##h", ImVec2(30, 30))) g_alarm_h = (g_alarm_h + 23) % 24;
    ImGui::SameLine();
    ImGui::Text("%02d", g_alarm_h);
    ImGui::SameLine();
    if (ImGui::Button("+##h", ImVec2(30, 30))) g_alarm_h = (g_alarm_h + 1) % 24;
    ImGui::SameLine();
    ImGui::TextUnformatted("Часы");
    if (ImGui::Button("-##m", ImVec2(30, 30))) g_alarm_m = (g_alarm_m + 59) % 60;
    ImGui::SameLine();
    ImGui::Text("%02d", g_alarm_m);
    ImGui::SameLine();
    if (ImGui::Button("+##m", ImVec2(30, 30))) g_alarm_m = (g_alarm_m + 1) % 60;
    ImGui::SameLine();
    ImGui::TextUnformatted("Минуты");
    ImGui::Checkbox("Включить", &g_alarm_on);

    time_t t = time(nullptr);
    struct tm tm;
    localtime_r(&t, &tm);
    char now_buf[48];
    std::snprintf(now_buf, sizeof(now_buf), "Сейчас %02d:%02d", tm.tm_hour, tm.tm_min);
    ImGui::TextDisabled("%s", now_buf);
    if (g_alarm_fired)
        ImGui::TextColored(ImVec4(1, 0.85f, 0.2f, 1), "Пора!");
    ImGui::EndGroup();
}



// ------------------------------------------------------------- браузер (CEF)

static char g_addr[512] = "";
static bool g_addr_ready = false;
static bool g_cef_init_tried = false;
static bool g_warming = false;

bool OverlayUI_BrowserActive() { return g_tab == 0; }

static void DrawBrowser() {
    if (!g_warming && !g_cef_init_tried) {
        g_cef_init_tried = true;
        std::string data_dir;
        size_t slash = overlay().state_path.find_last_of('/');
        if (slash != std::string::npos)
            data_dir = overlay().state_path.substr(0, slash);
        else if (const char* home = std::getenv("HOME"))
            data_dir = std::string(home) + "/.local/share/pownlauncher";
        else
            data_dir = ".";
        Browser_EnsureInit(overlay().cef_dir.c_str(), data_dir.c_str());
    }
    if (std::getenv("POWN_OVERLAY_DEBUG")) {
        static bool logged = false;
        unsigned int t = 0; int tw = 0, th = 0;
        bool has = Browser_GetTexture(&t, &tw, &th);
        if (!logged) {
            logged = true;
            std::fprintf(stderr, "[pownoverlay] drawbrowser ready=%d tex=%d %dx%d\n",
                         (int)Browser_IsReady(), (int)has, tw, th);
        }
    }
    if (!Browser_IsReady()) {
        ImGui::TextWrapped("Браузер (CEF) не подключён.");
        ImGui::TextDisabled("Нужна сборка с CEF и переменная POWN_CEF_DIR.");
        return;
    }

    float full_w = ImGui::GetContentRegionAvail().x;  // до тулбара
    if (ImGui::Button("Назад")) Browser_Back();
    ImGui::SameLine();
    if (ImGui::Button("Вперёд")) Browser_Forward();
    ImGui::SameLine();
    if (ImGui::Button("Обновить")) Browser_Reload();
    ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    bool addr_entered = ImGui::InputText("##addr", g_addr, sizeof(g_addr),
                                        ImGuiInputTextFlags_EnterReturnsTrue);
    bool addr_active = ImGui::IsItemActive();
    if (!g_addr_ready) {
        std::snprintf(g_addr, sizeof(g_addr), "%s", Browser_Url());
        g_addr_ready = true;
    }
    if (addr_entered) Browser_Navigate(g_addr);

    ImVec2 avail = ImGui::GetContentRegionAvail();
    int vw = (int)full_w;
    int vh = (int)avail.y;
    if (vw < 64 || vh < 64) return;
    ImVec2 pos = ImGui::GetCursorScreenPos();
    Browser_SetViewRect((int)pos.x, (int)pos.y, vw, vh);
    Browser_Resize(vw, vh);
    if (std::getenv("POWN_OVERLAY_DEBUG")) {
        static int last_vw = 0, last_vh = 0;
        if (vw != last_vw || vh != last_vh) {
            last_vw = vw;
            last_vh = vh;
            std::fprintf(stderr, "[pownoverlay] browser area %dx%d\n", vw, vh);
        }
    }
    unsigned int tex = 0;
    int tw = 0, th = 0;
    if (Browser_GetTexture(&tex, &tw, &th)) {
        ImGui::Image((ImTextureID)tex, avail);
    } else {
        ImGui::Dummy(avail);
        ImGui::GetWindowDrawList()->AddText(
            ImVec2(pos.x + avail.x / 2 - 30, pos.y + avail.y / 2),
            IM_COL32(160, 160, 160, 255), "Загрузка...");
    }
    if (!addr_active) {
        const char* u = Browser_Url();
        if (u && *u) std::snprintf(g_addr, sizeof(g_addr), "%s", u);
    }
}

// ------------------------------------------------------------ состояние

static std::string state_path() {
    if (!overlay().state_path.empty()) return overlay().state_path;
    const char* home = std::getenv("HOME");
    if (!home) return "";
    return std::string(home) + "/.local/share/pownlauncher/overlay_native.txt";
}

static void mkdirs(const std::string& path) {
    std::string dir = path.substr(0, path.find_last_of('/'));
    for (size_t pos = 1; pos != std::string::npos; pos = dir.find('/', pos + 1)) {
        std::string sub = dir.substr(0, pos);
        if (!sub.empty()) mkdir(sub.c_str(), 0755);
    }
    mkdir(dir.c_str(), 0755);
}

void OverlayUI_Save() {
    std::string p = state_path();
    if (p.empty()) return;
    mkdirs(p);
    FILE* f = std::fopen(p.c_str(), "w");
    if (!f) return;
    std::fputs("notes=", f);
    for (const char* c = g_notes; *c; ++c) {
        if (*c == '\\') std::fputs("\\\\", f);
        else if (*c == '\n') std::fputs("\\n", f);
        else if (*c == '\r') continue;
        else std::fputc(*c, f);
    }
    std::fputc('\n', f);
    for (int i = 0; i < g_todo_count; ++i)
        std::fprintf(f, "todo=%d|%s\n", g_todos[i].done ? 1 : 0, g_todos[i].text);
    std::fprintf(f, "timer=%d\n", g_timer_min);
    std::fprintf(f, "tab=%d\n", g_tab);
    std::fprintf(f, "alarm=%d|%d|%d\n", g_alarm_on ? 1 : 0, g_alarm_h, g_alarm_m);
    std::fclose(f);
}

void OverlayUI_Load() {
    std::string p = state_path();
    if (p.empty()) return;
    FILE* f = std::fopen(p.c_str(), "r");
    if (!f) return;
    char line[9216];
    while (std::fgets(line, sizeof(line), f)) {
        size_t n = std::strlen(line);
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = 0;
        if (!std::strncmp(line, "notes=", 6)) {
            size_t j = 0;
            for (const char* c = line + 6; *c && j + 1 < sizeof(g_notes); ++c) {
                if (c[0] == '\\' && c[1] == 'n') { g_notes[j++] = '\n'; ++c; }
                else if (c[0] == '\\' && c[1] == '\\') { g_notes[j++] = '\\'; ++c; }
                else g_notes[j++] = *c;
            }
            g_notes[j] = 0;
        } else if (!std::strncmp(line, "todo=", 5) && g_todo_count < 64) {
            g_todos[g_todo_count].done = line[5] == '1';
            std::snprintf(g_todos[g_todo_count].text, sizeof(g_todos[0].text),
                          "%.127s", line + 7);
            ++g_todo_count;
        } else if (!std::strncmp(line, "timer=", 6)) {
            g_timer_min = std::atoi(line + 6);
        } else if (!std::strncmp(line, "tab=", 4)) {
            g_tab = std::atoi(line + 4);
            if (g_tab < 0 || g_tab >= IM_ARRAYSIZE(kTabs)) g_tab = 0;
        } else if (!std::strncmp(line, "alarm=", 6)) {
            int on = 0, h = 7, m = 30;
            if (std::sscanf(line + 6, "%d|%d|%d", &on, &h, &m) == 3) {
                g_alarm_on = on != 0;
                g_alarm_h = h;
                g_alarm_m = m;
            }
        }
    }
    std::fclose(f);
}

// ------------------------------------------------------------------- отрисовка

void OverlayUI_SetupStyle() {
    ImGuiStyle& s = ImGui::GetStyle();
    s.WindowRounding = 16.0f;
    s.ChildRounding = 12.0f;
    s.FrameRounding = 8.0f;
    s.PopupRounding = 10.0f;
    s.ScrollbarRounding = 8.0f;
    s.GrabRounding = 8.0f;
    s.TabRounding = 8.0f;
    s.WindowPadding = ImVec2(18.0f, 16.0f);
    s.FramePadding = ImVec2(12.0f, 8.0f);
    s.ItemSpacing = ImVec2(10.0f, 9.0f);
    s.ItemInnerSpacing = ImVec2(8.0f, 6.0f);
    s.ScrollbarSize = 12.0f;
    s.WindowBorderSize = 0.0f;
    s.ChildBorderSize = 1.0f;
    s.FrameBorderSize = 0.0f;

    ImVec4* c = s.Colors;
    c[ImGuiCol_Text] = ImVec4(0.92f, 0.91f, 0.87f, 1.00f);
    c[ImGuiCol_TextDisabled] = ImVec4(0.48f, 0.48f, 0.46f, 1.00f);
    c[ImGuiCol_WindowBg] = ImVec4(0.06f, 0.065f, 0.08f, 0.94f);
    c[ImGuiCol_ChildBg] = ImVec4(0.00f, 0.00f, 0.00f, 0.18f);
    c[ImGuiCol_PopupBg] = ImVec4(0.08f, 0.085f, 0.10f, 0.98f);
    c[ImGuiCol_Border] = ImVec4(1.00f, 1.00f, 1.00f, 0.08f);
    c[ImGuiCol_FrameBg] = ImVec4(1.00f, 1.00f, 1.00f, 0.06f);
    c[ImGuiCol_FrameBgHovered] = ImVec4(1.00f, 1.00f, 1.00f, 0.10f);
    c[ImGuiCol_FrameBgActive] = ImVec4(1.00f, 1.00f, 1.00f, 0.14f);
    c[ImGuiCol_TitleBg] = ImVec4(0.06f, 0.065f, 0.08f, 1.00f);
    c[ImGuiCol_TitleBgActive] = ImVec4(0.06f, 0.065f, 0.08f, 1.00f);
    c[ImGuiCol_Button] = ImVec4(1.00f, 1.00f, 1.00f, 0.08f);
    c[ImGuiCol_ButtonHovered] = ImVec4(1.00f, 1.00f, 1.00f, 0.16f);
    c[ImGuiCol_ButtonActive] = ImVec4(0.45f, 0.56f, 0.14f, 1.00f);
    c[ImGuiCol_Header] = ImVec4(0.45f, 0.56f, 0.14f, 0.55f);
    c[ImGuiCol_HeaderHovered] = ImVec4(0.45f, 0.56f, 0.14f, 0.70f);
    c[ImGuiCol_HeaderActive] = ImVec4(0.45f, 0.56f, 0.14f, 1.00f);
    c[ImGuiCol_Separator] = ImVec4(1.00f, 1.00f, 1.00f, 0.10f);
    c[ImGuiCol_CheckMark] = ImVec4(0.65f, 0.80f, 0.22f, 1.00f);
    c[ImGuiCol_SliderGrab] = ImVec4(0.55f, 0.70f, 0.18f, 1.00f);
    c[ImGuiCol_SliderGrabActive] = ImVec4(0.65f, 0.80f, 0.22f, 1.00f);
    c[ImGuiCol_Tab] = ImVec4(1.00f, 1.00f, 1.00f, 0.07f);
    c[ImGuiCol_TabHovered] = ImVec4(1.00f, 1.00f, 1.00f, 0.15f);
    c[ImGuiCol_TabSelected] = ImVec4(0.45f, 0.56f, 0.14f, 1.00f);
    c[ImGuiCol_ScrollbarBg] = ImVec4(0.00f, 0.00f, 0.00f, 0.20f);
    c[ImGuiCol_ScrollbarGrab] = ImVec4(1.00f, 1.00f, 1.00f, 0.20f);
    c[ImGuiCol_ScrollbarGrabHovered] = ImVec4(1.00f, 1.00f, 1.00f, 0.30f);
    c[ImGuiCol_ScrollbarGrabActive] = ImVec4(1.00f, 1.00f, 1.00f, 0.40f);
}

// Время должно идти независимо от открытой вкладки.
static void tick_time_based() {
    ImGuiIO& io = ImGui::GetIO();
    if (g_timer_running) {
        g_timer_left -= io.DeltaTime;
        if (g_timer_left <= 0) { g_timer_left = 0; g_timer_running = false; bell(); }
    }
    if (g_stopwatch_run) g_stopwatch += (double)io.DeltaTime;
    if (g_alarm_on) {
        time_t t = time(nullptr);
        struct tm tm;
        localtime_r(&t, &tm);
        if (tm.tm_hour == g_alarm_h && tm.tm_min == g_alarm_m) {
            if (!g_alarm_fired) { g_alarm_fired = true; bell(); }
        } else {
            g_alarm_fired = false;
        }
    }
}

void OverlayUI_Warmup() {
    // Прогреть все вкладки: к первому кадру все нужные глифы уже в атласе.
    int saved = g_tab;
    g_warming = true;
    for (int pass = 0; pass < 2; ++pass)
        for (int i = 0; i < IM_ARRAYSIZE(kTabs); ++i) {
            g_tab = i;
            DrawOverlayUI();
        }
    g_warming = false;
    g_tab = saved;

    // Плюс весь печатный набор (латиница, кириллица, цифры, знаки) за кадром:
    // иначе атлас шрифта растёт при наборе текста и глифы портятся.
    std::string all;
    for (int c = 0x20; c <= 0x7E; ++c) all += (char)c;
    for (unsigned cp = 0x400; cp <= 0x45F; ++cp) {
        char u[3] = {(char)(0xC0 | (cp >> 6)), (char)(0x80 | (cp & 0x3F)), 0};
        all += u;
    }
    all += "Ёё№";
    ImGui::GetBackgroundDrawList()->AddText(
        ImVec2(-10000, -10000), IM_COL32_WHITE, all.c_str());
}

void DrawOverlayUI() {
    if (!g_warming) tick_time_based();
    OverlayState& o = overlay();
    ImGuiIO& io = ImGui::GetIO();
    io.MouseDrawCursor = true;

    ImGui::GetBackgroundDrawList()->AddRectFilled(
        ImVec2(0, 0), io.DisplaySize,
        IM_COL32(8, 8, 10, (int)(o.opacity * 255.0f)));

    // Панель по центру экрана, а не на весь экран.
    float pw = std::fmin(io.DisplaySize.x * 0.74f, 1150.0f);
    float ph = std::fmin(io.DisplaySize.y * 0.66f, 700.0f);
    if (pw < 640.0f) pw = std::fmin(io.DisplaySize.x, 640.0f);
    if (ph < 420.0f) ph = std::fmin(io.DisplaySize.y, 420.0f);
    ImGui::SetNextWindowPos(ImVec2((io.DisplaySize.x - pw) * 0.5f,
                                  (io.DisplaySize.y - ph) * 0.5f));
    ImGui::SetNextWindowSize(ImVec2(pw, ph));
    ImGui::PushStyleColor(ImGuiCol_WindowBg, IM_COL32(18, 20, 24, 178));
    ImGui::PushStyleColor(ImGuiCol_Border, IM_COL32(255, 255, 255, 30));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowBorderSize, 1.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowRounding, 14.0f);
    ImGui::Begin("##overlay", nullptr,
                 ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoResize |
                 ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoScrollbar |
                 ImGuiWindowFlags_NoSavedSettings |
                 ImGuiWindowFlags_NoBringToFrontOnFocus);

    ImGui::TextColored(ImVec4(0.55f, 0.72f, 0.18f, 1.0f), "Pownlauncher");
    ImGui::SameLine(0, 16);
    ImGui::TextUnformatted(kTabs[g_tab]);
    ImGui::SameLine();
    ImGui::TextDisabled("· Ctrl+Shift+O / Esc");
    ImGui::Spacing();
    ImGui::Separator();
    ImGui::Spacing();

    // Контент по центру, а не прижат к левому краю.
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 14));
    ImGui::PushStyleColor(ImGuiCol_ChildBg, IM_COL32(0, 0, 0, 0));
    float avail_w = ImGui::GetContentRegionAvail().x;
    float content_w = avail_w - 32.0f;
    if (content_w < 320.0f) content_w = avail_w;
    ImGui::Indent((avail_w - content_w) * 0.5f);
    ImGui::BeginChild("##content", ImVec2(content_w, -86));
    switch (g_tab) {
        case 0: DrawBrowser(); break;
        case 1: DrawCalculator(); break;
        case 2: DrawTodo(); break;
        case 3: DrawTimer(); break;
        case 4: DrawNotes(); break;
        case 5: DrawClock(); break;
        case 6: DrawAlarm(); break;
        case 7: DrawStopwatch(); break;
        default: break;
    }
    ImGui::EndChild();
    ImGui::Unindent((avail_w - content_w) * 0.5f);
    ImGui::PopStyleColor();
    ImGui::PopStyleVar();

    // Нижняя панель вкладок, как в Steam.
    ImGui::Spacing();
    ImGui::Separator();
    ImGui::Spacing();
    ImGui::PushStyleVar(ImGuiStyleVar_FrameRounding, 12.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 0));
    const float btn = 42.0f, gap = 8.0f;
    float total = IM_ARRAYSIZE(kTabs) * btn + (IM_ARRAYSIZE(kTabs) - 1) * gap;
    float bar_avail = ImGui::GetContentRegionAvail().x;
    if (total < bar_avail)
        ImGui::SetCursorPosX(ImGui::GetCursorPosX() + (bar_avail - total) * 0.5f);
    for (int i = 0; i < IM_ARRAYSIZE(kTabs); ++i) {
        if (i) ImGui::SameLine(0, gap);
        bool active = g_tab == i;
        if (active)
            ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.45f, 0.56f, 0.14f, 1.0f));
        ImGui::PushFont(nullptr, ImGui::GetStyle().FontSizeBase * 1.25f);
        if (ImGui::Button(icon_utf8(kPageIcons[i]), ImVec2(btn, btn))) g_tab = i;
        ImGui::PopFont();
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", kTabs[i]);
        if (active) ImGui::PopStyleColor();
    }
    ImGui::PopStyleVar(2);
    ImGui::Dummy(ImVec2(0, 10));

    ImGui::End();
    ImGui::PopStyleVar(2);
    ImGui::PopStyleColor(2);
}
