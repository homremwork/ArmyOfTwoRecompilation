#pragma once

#include <cstdint>

namespace rex::ui
{
  class Window;
  class WindowListener;
  class WindowInputListener;
}

namespace ao2::host
{
  // Register and detach on the UI thread. The game thread must not query
  // SDL window state or read the platform's native window handle.
  void Observe(rex::ui::Window &window);
  void Detach();
  rex::ui::WindowListener &WindowEvents();
  rex::ui::WindowInputListener &InputEvents();

  struct Pointer
  {
    int32_t x = 0, y = 0;
    uint32_t width = 0, height = 0;
    bool valid = false;
  };

  Pointer Cursor();
  bool Focused();
  bool Down(int key);
}
