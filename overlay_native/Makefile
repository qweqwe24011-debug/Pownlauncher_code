# Сборка нативного оверлея Pownlauncher (Linux, LD_PRELOAD).
#
#   make SYSROOT=/path/to/sysroot
#   make SYSROOT=... WITH_CEF=1 CEF_DIR=/path/to/cef_binary_...
#
# SYSROOT нужен, если заголовки X11/GL не установлены в системе:
# там ожидаются usr/include и usr/lib/x86_64-linux-gnu (например,
# распакованные .deb из apt-get download).
#
# CEF (для вкладки-браузера) не входит в репозиторий: скачайте дистрибутив
# с https://cef-builds.spotifycdn.com/index.html и укажите CEF_DIR.

CXX ?= g++
IMGUI_DIR ?= vendor/imgui
SYSROOT ?=
WITH_CEF ?= 0
CEF_DIR ?= /home/pownkd/cef/cef_binary_156.0.34+g69a489b+chromium-156.0.8078.129_linux64_minimal

SRC = src/main.cpp src/input.cpp src/ui.cpp src/browser.cpp \
      $(IMGUI_DIR)/imgui.cpp $(IMGUI_DIR)/imgui_draw.cpp \
      $(IMGUI_DIR)/imgui_tables.cpp $(IMGUI_DIR)/imgui_widgets.cpp \
      $(IMGUI_DIR)/backends/imgui_impl_opengl3.cpp

TARGET = libpownoverlay.so
FONT_HDR = src/font_regular.h src/font_icons.h
HELPER =

CXXFLAGS = -std=c++17 -O2 -fPIC -Wall -Wextra -Wno-unused-parameter \
           -I$(IMGUI_DIR) -I$(IMGUI_DIR)/backends -Isrc
LDFLAGS = -shared -lX11 -ldl

CXXFLAGS += $(EXTRA_CXXFLAGS)
LDFLAGS += $(EXTRA_LDFLAGS)

ifneq ($(SYSROOT),)
CXXFLAGS += -I$(SYSROOT)/usr/include
LDFLAGS := -L$(SYSROOT)/usr/lib/x86_64-linux-gnu $(LDFLAGS)
endif

ifeq ($(WITH_CEF),1)
CXXFLAGS += -DWITH_CEF -std=c++20 -I$(CEF_DIR)
LDFLAGS := -L$(CEF_DIR)/Release $(LDFLAGS) -lGL \
           $(CEF_DIR)/build/libcef_dll_wrapper/libcef_dll_wrapper.a \
           -lcef -Wl,-rpath,$(CEF_DIR)/Release -lpthread
HELPER = cef_bridge
endif

all: $(TARGET) $(HELPER)

src/font_regular.h: vendor/fonts/NotoSans-Regular.ttf tools/embed_font.py
	python3 tools/embed_font.py $< kFontRegular > $@

src/font_icons.h: vendor/fonts/MaterialIcons-Regular.ttf tools/embed_font.py
	python3 tools/embed_font.py $< kIconFont > $@

$(TARGET): $(SRC) src/overlay.h src/browser.h $(FONT_HDR)
	$(CXX) $(CXXFLAGS) -o $@ $(SRC) $(LDFLAGS)

cef_bridge: src/cef_bridge.cpp src/cef_bridge.h
	$(CXX) $(CXXFLAGS) -o $@ $< \
	    $(CEF_DIR)/build/libcef_dll_wrapper/libcef_dll_wrapper.a \
	    -L$(CEF_DIR)/Release -lcef -Wl,-rpath,$(CEF_DIR)/Release \
	    -lpthread -lrt

clean:
	rm -f $(TARGET) $(FONT_HDR) cef_bridge powncef_helper

.PHONY: all clean
