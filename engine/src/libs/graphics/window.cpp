/*
 * Copyright (c) 2020-2023 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#include "reone/graphics/window.h"

#include <algorithm>
#include <cmath>
#include <map>
#include <sstream>

#include "SDL3/SDL.h"

#include "reone/system/checkutil.h"
#include "reone/system/threadutil.h"

namespace reone {

namespace graphics {

namespace {

SDL_DisplayID activeDisplayId(SDL_Window *window) {
    SDL_DisplayID id = window ? SDL_GetDisplayForWindow(window) : 0;
    if (id == 0) {
        id = SDL_GetPrimaryDisplay();
    }
    return id;
}

} // namespace

void Window::init() {
    checkThat(!_inited, "Must not be initialized");
    checkMainThread();
    if (_options.dedicatedNoGpu) {
        _window = nullptr;
        _context = nullptr;
        _windowID = 0;
        _inFocus = true;
        _activeRefreshRate = 60;
        _inited = true;
        return;
    }

    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 4);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_CORE);
    // A 24-bit window depth buffer (SDL asks for 16), so ReShade-friendly
    // mode can hand the scene depth over at full precision.
    SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 24);
    int flags = SDL_WINDOW_OPENGL | SDL_WINDOW_HIGH_PIXEL_DENSITY | SDL_WINDOW_HIDDEN;
    _window = SDL_CreateWindow(
        "reone",
        std::max(1, _options.width * _options.winScale / 100),
        std::max(1, _options.height * _options.winScale / 100),
        flags);
    if (!_window) {
        throw std::runtime_error("SDL_CreateWindow failed: " + std::string(SDL_GetError()));
    }
    _windowID = SDL_GetWindowID(_window);
    _context = SDL_GL_CreateContext(_window);
    if (!_context) {
        throw std::runtime_error("SDL_GL_CreateContext failed: " + std::string(SDL_GetError()));
    }
    _inited = true;
    _revealed = false;
    applyDisplayMode(_options);
}

int Window::maxMonitorRefreshRate(int width, int height) const {
    if (_options.dedicatedNoGpu) {
        return 60;
    }
    SDL_DisplayID display = activeDisplayId(_window);
    int maxHz = 60;
    if (display != 0) {
        if (const SDL_DisplayMode *desktop = SDL_GetDesktopDisplayMode(display)) {
            if (desktop->refresh_rate > 0.0f) {
                maxHz = std::max(maxHz, static_cast<int>(std::lround(desktop->refresh_rate)));
            }
        }
        int count = 0;
        if (SDL_DisplayMode **modes = SDL_GetFullscreenDisplayModes(display, &count)) {
            int exactHz = 0;
            int overallHz = 0;
            for (int i = 0; i < count; ++i) {
                if (!modes[i]) {
                    continue;
                }
                int hz = static_cast<int>(std::lround(modes[i]->refresh_rate));
                if (hz > overallHz) {
                    overallHz = hz;
                }
                if (width > 0 && height > 0 && modes[i]->w == width && modes[i]->h == height && hz > exactHz) {
                    exactHz = hz;
                }
            }
            SDL_free(modes);
            if (exactHz > 0) {
                return exactHz;
            }
            if (overallHz > maxHz) {
                maxHz = overallHz;
            }
        }
    }
    return maxHz;
}

std::vector<DisplayModeInfo> Window::queryDisplayModes() const {
    if (_options.dedicatedNoGpu) {
        return {DisplayModeInfo {std::max(1, _options.width), std::max(1, _options.height), 60, false}};
    }
    SDL_DisplayID display = activeDisplayId(_window);
    std::map<std::pair<int, int>, int> bestHz;
    int desktopW = 0;
    int desktopH = 0;
    int desktopHz = 60;
    if (display != 0) {
        if (const SDL_DisplayMode *desktop = SDL_GetDesktopDisplayMode(display)) {
            desktopW = desktop->w;
            desktopH = desktop->h;
            desktopHz = std::max(60, static_cast<int>(std::lround(desktop->refresh_rate)));
            if (desktopW > 0 && desktopH > 0) {
                bestHz[{desktopW, desktopH}] = std::max(bestHz[{desktopW, desktopH}], desktopHz);
            }
        }
        int count = 0;
        if (SDL_DisplayMode **modes = SDL_GetFullscreenDisplayModes(display, &count)) {
            for (int i = 0; i < count; ++i) {
                if (!modes[i] || modes[i]->w < 800 || modes[i]->h < 600) {
                    continue;
                }
                int hz = std::max(60, static_cast<int>(std::lround(modes[i]->refresh_rate)));
                auto &cur = bestHz[{modes[i]->w, modes[i]->h}];
                cur = std::max(cur, hz);
            }
            SDL_free(modes);
        }
    }
    const std::pair<int, int> kModernPresets[] {
        {3840, 2160},
        {3440, 1440},
        {2560, 1440},
        {1920, 1080},
        {1600, 900},
        {1280, 720},
    };
    int fallbackHz = std::max(desktopHz, maxMonitorRefreshRate(0, 0));
    for (const auto &preset : kModernPresets) {
        auto it = bestHz.find(preset);
        if (it == bestHz.end()) {
            bestHz.emplace(preset, fallbackHz);
        }
    }
    std::vector<DisplayModeInfo> out;
    out.reserve(bestHz.size());
    for (const auto &[wh, hz] : bestHz) {
        DisplayModeInfo info;
        info.width = wh.first;
        info.height = wh.second;
        info.refreshRate = hz;
        info.nativeDesktop = (wh.first == desktopW && wh.second == desktopH);
        out.push_back(info);
    }
    std::sort(out.begin(), out.end(), [](const DisplayModeInfo &a, const DisplayModeInfo &b) {
        long long areaA = static_cast<long long>(a.width) * a.height;
        long long areaB = static_cast<long long>(b.width) * b.height;
        if (areaA != areaB) {
            return areaA > areaB;
        }
        return a.refreshRate > b.refreshRate;
    });
    return out;
}

glm::ivec2 Window::drawableSize() const {
    if (!_window) {
        return {_options.width, _options.height};
    }
    int w = 0;
    int h = 0;
    if (!SDL_GetWindowSizeInPixels(_window, &w, &h) || w <= 0 || h <= 0) {
        SDL_GetWindowSize(_window, &w, &h);
    }
    if (w <= 0 || h <= 0) {
        return {_options.width, _options.height};
    }
    return {w, h};
}

void Window::applyDisplayMode(const GraphicsOptions &opts) {
    if (!_window) {
        return;
    }
    checkMainThread();
    int targetHz = opts.refreshRate > 0 ? opts.refreshRate : maxMonitorRefreshRate(opts.width, opts.height);
    _activeRefreshRate = std::max(30, targetHz);

    if (!opts.headless && _revealed) {
        bool fullscreen = opts.fullscreen || opts.borderless;
        if (fullscreen) {
            SDL_DisplayMode mode;
            bool exclusive = !opts.borderless &&
                             SDL_GetClosestFullscreenDisplayMode(
                                 activeDisplayId(_window),
                                 opts.width,
                                 opts.height,
                                 static_cast<float>(_activeRefreshRate),
                                 true,
                                 &mode);
            SDL_SetWindowFullscreenMode(_window, exclusive ? &mode : nullptr);
            SDL_SetWindowFullscreen(_window, true);
            if (exclusive && mode.refresh_rate > 0.0f) {
                _activeRefreshRate = static_cast<int>(std::lround(mode.refresh_rate));
            }
        } else {
            SDL_SetWindowFullscreen(_window, false);
            int winW = std::max(640, opts.width * opts.winScale / 100);
            int winH = std::max(480, opts.height * opts.winScale / 100);
            SDL_SetWindowSize(_window, winW, winH);
            SDL_SetWindowPosition(_window, SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED);
        }
        SDL_SyncWindow(_window);
    }
    SDL_GL_SetSwapInterval(opts.vsync ? 1 : 0);
}

std::string Window::displayModesJson() const {
    auto modes = queryDisplayModes();
    auto draw = drawableSize();
    std::ostringstream ss;
    ss << "{\"activeWidth\":" << _options.width
       << ",\"activeHeight\":" << _options.height
       << ",\"drawableWidth\":" << draw.x
       << ",\"drawableHeight\":" << draw.y
       << ",\"activeRefreshRate\":" << _activeRefreshRate
       << ",\"requestedRefreshRate\":" << _options.refreshRate
       << ",\"modes\":[";
    for (size_t i = 0; i < modes.size(); ++i) {
        if (i > 0) {
            ss << ",";
        }
        ss << "{\"width\":" << modes[i].width
           << ",\"height\":" << modes[i].height
           << ",\"refreshRate\":" << modes[i].refreshRate
           << ",\"nativeDesktop\":" << (modes[i].nativeDesktop ? "true" : "false")
           << "}";
    }
    ss << "]}";
    return ss.str();
}

void Window::reveal() {
    if (!_window || _options.headless || _options.dedicatedNoGpu || _revealed) {
        return;
    }
    checkMainThread();
    _revealed = true;
    applyDisplayMode(_options);
    SDL_ShowWindow(_window);
    SDL_RaiseWindow(_window);
    SDL_SyncWindow(_window);
    _inFocus = true;
}

void Window::deinit() {
    if (!_inited) {
        return;
    }
    _revealed = false;
    if (_context) {
        SDL_GL_DestroyContext(_context);
        _context = nullptr;
    }
    if (_window) {
        SDL_DestroyWindow(_window);
        _window = nullptr;
    }
    _windowID = 0;
    _inited = false;
}

bool Window::isAssociatedWith(const SDL_Event &event) const {
    if (!_window) {
        return false;
    }
    if (event.type >= SDL_EVENT_WINDOW_FIRST && event.type <= SDL_EVENT_WINDOW_LAST) {
        return event.window.windowID == _windowID;
    }

    switch (event.type) {
    case SDL_EVENT_KEY_DOWN:
        return event.key.windowID == _windowID;
    case SDL_EVENT_KEY_UP:
        return event.key.windowID == _windowID;
    case SDL_EVENT_MOUSE_MOTION:
        return event.motion.windowID == _windowID;
    case SDL_EVENT_MOUSE_BUTTON_DOWN:
        return event.button.windowID == _windowID;
    case SDL_EVENT_MOUSE_BUTTON_UP:
        return event.button.windowID == _windowID;
    case SDL_EVENT_MOUSE_WHEEL:
        return event.wheel.windowID == _windowID;
    default:
        return false;
    }
}

bool Window::handle(const SDL_Event &event) {
    switch (event.type) {
    case SDL_EVENT_KEY_DOWN:
        if (handleKeyDownEvent(event.key)) {
            return true;
        }
        break;
    case SDL_EVENT_WINDOW_FOCUS_GAINED:
        _inFocus = true;
        return true;
    case SDL_EVENT_WINDOW_FOCUS_LOST:
        _inFocus = false;
        return true;
    case SDL_EVENT_WINDOW_CLOSE_REQUESTED:
        _closeRequested = true;
        return true;
    default:
        break;
    }
    return false;
}

bool Window::handleKeyDownEvent(const SDL_KeyboardEvent &event) {
    switch (event.scancode) {
    case SDL_SCANCODE_C:
        if (event.mod & SDL_KMOD_CTRL) {
            _closeRequested = true;
            return true;
        }
        break;
    default:
        break;
    }
    return false;
}

void Window::swap() {
    if (!_window) {
        return;
    }
    SDL_GL_SwapWindow(_window);
}

void Window::setRelativeMouseMode(bool isRelative) {
    if (!_window) {
        return;
    }
    SDL_SetWindowRelativeMouseMode(_window, isRelative);
}

} // namespace graphics

} // namespace reone
