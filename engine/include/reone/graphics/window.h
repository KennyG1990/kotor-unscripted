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

#pragma once

#include <string>
#include <vector>

#include "options.h"
#include "types.h"

namespace reone {

namespace graphics {

struct DisplayModeInfo {
    int width {0};
    int height {0};
    int refreshRate {60};
    bool nativeDesktop {false};
};

class Cursor;

class Window : boost::noncopyable {
public:
    Window(GraphicsOptions &options) :
        _options(options) {
    }

    ~Window() {
        deinit();
    }

    void init();
    void deinit();
    void reveal();
    bool isRevealed() const { return _revealed; }

    void applyDisplayMode(const GraphicsOptions &options);
    std::vector<DisplayModeInfo> queryDisplayModes() const;
    int maxMonitorRefreshRate(int width = 0, int height = 0) const;
    int activeRefreshRate() const { return _activeRefreshRate; }
    glm::ivec2 drawableSize() const;
    std::string displayModesJson() const;

    bool isAssociatedWith(const SDL_Event &event) const;
    bool handle(const SDL_Event &event);

    void swap();

    bool isInFocus() const {
        return _inFocus;
    }

    bool isCloseRequested() const {
        return _closeRequested;
    }

    void setRelativeMouseMode(bool relative);

    SDL_Window *sdlWindow() { return _window; };
    SDL_GLContext sdlContext() { return _context; };

private:
    GraphicsOptions &_options;

    bool _inited {false};
    bool _revealed {false};

    SDL_Window *_window {nullptr};
    SDL_GLContext _context {nullptr};

    uint32_t _windowID {0};

    bool _inFocus {true};
    bool _closeRequested {false};
    int _activeRefreshRate {60};

    bool handleKeyDownEvent(const SDL_KeyboardEvent &event);
};

} // namespace graphics

} // namespace reone
