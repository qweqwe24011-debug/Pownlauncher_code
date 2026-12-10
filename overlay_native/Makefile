# Сборка нативного оверлея Pownlauncher (Linux, LD_PRELOAD).
#
#   make SYSROOT=/path/to/sysroot
#
# SYSROOT нужен, если заголовки X11/GL не установлены в системе:
# там ожидаются usr/include и usr/lib/x86_64-linux-gnu (например,
# распакованные .deb из apt-get download).

CXX ?= g++
IMGUI_DIR ?= vendor/imgui
SYSROOT ?=

SRC = src/main.cpp src/input.cpp src/ui.cpp \
      $(IMGUI_DIR)/imgui.cpp $(IMGUI_DIR)/imgui_draw.cpp \
      $(IMGUI_DIR)/imgui_tables.cpp $(IMGUI_DIR)/imgui_widgets.cpp \
      $(IMGUI_DIR)/backends/imgui_impl_opengl3.cpp

TARGET = libpownoverlay.so

CXXFLAGS = -std=c++17 -O2 -fPIC -Wall -Wextra -Wno-unused-parameter \
           -I$(IMGUI_DIR) -I$(IMGUI_DIR)/backends -Isrc
LDFLAGS = -shared -lX11 -lGL -ldl

ifneq ($(SYSROOT),)
CXXFLAGS += -I$(SYSROOT)/usr/include
LDFLAGS := -L$(SYSROOT)/usr/lib/x86_64-linux-gnu $(LDFLAGS)
endif

all: $(TARGET)

$(TARGET): $(SRC) src/overlay.h
	$(CXX) $(CXXFLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -f $(TARGET)

.PHONY: all clean
