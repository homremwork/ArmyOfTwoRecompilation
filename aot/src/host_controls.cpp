// Snapshot the SDK's translated keyboard and mouse events on the UI thread.
// The observer never consumes an event. The existing input driver still
// delivers gameplay controls, including relative motion and device assignment.
#include "host_controls.h"

#include <array>
#include <atomic>
#include <mutex>

#include <rex/ui/window.h>
#include <rex/ui/window_listener.h>

namespace ao2::host
{
  namespace
  {
    using namespace rex::ui;

    class Controls final : public WindowListener, public WindowInputListener
    {
    public:
      Window *window = nullptr; // UI thread only
      std::atomic<bool> focused{false};
      std::array<std::atomic<bool>, 256> keys{};
      std::mutex mutex;
      Pointer pointer;

      void Resize()
      {
        std::lock_guard lock(mutex);
        pointer.width = window ? window->GetActualPhysicalWidth() : 0;
        pointer.height = window ? window->GetActualPhysicalHeight() : 0;
        pointer.valid = false;
      }

      void Reset()
      {
        focused = false;
        for (auto &k : keys)
          k = false;
        std::lock_guard lock(mutex);
        pointer.valid = false;
      }

      void OnResize(UISetupEvent &) override { Resize(); }
      void OnDpiChanged(UISetupEvent &) override { Resize(); }
      void OnGotFocus(UISetupEvent &) override { focused = true; }
      void OnLostFocus(UISetupEvent &) override { Reset(); }
      void OnClosing(UIEvent &) override { Reset(); }

      void Key(KeyEvent &event, bool down)
      {
        const auto key = static_cast<uint16_t>(event.virtual_key());
        if (!focused || key >= keys.size())
          return;
        keys[key] = down;
        keys[int(VirtualKey::kShift)] = event.is_shift_pressed();
        keys[int(VirtualKey::kControl)] = event.is_ctrl_pressed();
        keys[int(VirtualKey::kMenu)] = event.is_alt_pressed();
      }
      void OnKeyDown(KeyEvent &event) override { Key(event, true); }
      void OnKeyUp(KeyEvent &event) override { Key(event, false); }

      void OnMouseMove(MouseEvent &event) override
      {
        if (!focused)
          return;
        std::lock_guard lock(mutex);
        pointer.x = event.x();
        pointer.y = event.y();
        pointer.valid = true;
      }

      void Button(MouseEvent &event, bool down)
      {
        if (!focused)
          return;
        OnMouseMove(event);
        using Button = MouseEvent::Button;
        switch (event.button())
        {
        case Button::kLeft: keys[int(VirtualKey::kLButton)] = down; break;
        case Button::kRight: keys[int(VirtualKey::kRButton)] = down; break;
        case Button::kMiddle: keys[int(VirtualKey::kMButton)] = down; break;
        case Button::kX1: keys[int(VirtualKey::kXButton1)] = down; break;
        case Button::kX2: keys[int(VirtualKey::kXButton2)] = down; break;
        default: break;
        }
      }
      void OnMouseDown(MouseEvent &event) override { Button(event, true); }
      void OnMouseUp(MouseEvent &event) override { Button(event, false); }
    } observer;
  }

  rex::ui::WindowListener &WindowEvents() { return observer; }
  rex::ui::WindowInputListener &InputEvents() { return observer; }

  void Observe(rex::ui::Window &window)
  {
    Detach();
    observer.window = &window;
    observer.Resize();
    observer.focused = window.HasFocus();
    window.AddListener(&WindowEvents());
    window.AddInputListener(&InputEvents(), 200); // Above the menu and ImGui.
  }

  void Detach()
  {
    if (auto *window = observer.window)
    {
      window->RemoveInputListener(&InputEvents());
      window->RemoveListener(&WindowEvents());
      observer.window = nullptr;
    }
    observer.Reset();
    observer.Resize();
  }

  Pointer Cursor()
  {
    std::lock_guard lock(observer.mutex);
    return observer.pointer;
  }

  bool Focused() { return observer.focused.load(); }
  bool Down(int key)
  {
    return key >= 0 && unsigned(key) < observer.keys.size() && observer.focused && observer.keys[key];
  }
}
