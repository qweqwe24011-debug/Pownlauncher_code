// Вспомогательный процесс CEF для оверлея внутри Java-хоста.
// Java-процесс не умеет обрабатывать CEF-подпроцессы, поэтому CEF запускает
// этот бинарник (settings.browser_subprocess_path).
#include "include/cef_app.h"

int main(int argc, char** argv) {
    CefMainArgs main_args(argc, argv);
    return CefExecuteProcess(main_args, nullptr, nullptr);
}
