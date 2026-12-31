// Synthetic UI events and register values only. No window, title module,
// dispatch table, hooks into generated functions or physical device needed.
#include "game_cvars.h"
#include "host_controls.h"
#include "host_time.h"
#include "midasm_hooks.h"

#include <rex/ui/window_listener.h>

#include <chrono>
#include <iostream>
#include <stdexcept>
#include <thread>

namespace
{
  void Check(bool ok, const char *what)
  {
    if (!ok)
      throw std::runtime_error(what);
  }

  void Input()
  {
    using namespace ao2::host;
    using namespace rex::ui;
    auto &keys = InputEvents();
    auto &window = WindowEvents();
    UISetupEvent focus;
    KeyEvent press(nullptr, VirtualKey::kReturn, 1, false, false, true, false, false);
    KeyEvent release(nullptr, VirtualKey::kReturn, 1, false, false, false, false, false);
    MouseEvent left(nullptr, MouseEvent::Button::kLeft, 23, 45);
    keys.OnKeyDown(press);
    Check(!Focused() && !Down(int(VirtualKey::kReturn)), "background input");
    window.OnGotFocus(focus);
    keys.OnKeyDown(press);
    Check(Focused() && Down(int(VirtualKey::kReturn)) && Down(int(VirtualKey::kControl)),
          "enter and modifier");
    keys.OnKeyUp(release);
    Check(!Down(int(VirtualKey::kReturn)) && !Down(int(VirtualKey::kControl)), "key release");
    keys.OnMouseDown(left);
    auto point = Cursor();
    Check(point.valid && point.x == 23 && point.y == 45 && Down(int(VirtualKey::kLButton)),
          "left mouse and coordinates");
    keys.OnMouseUp(left);
    Check(!Down(int(VirtualKey::kLButton)), "mouse release");
    keys.OnKeyDown(press);
    keys.OnMouseDown(left);
    window.OnLostFocus(focus);
    Check(!Focused() && !Cursor().valid && !Down(int(VirtualKey::kReturn)), "focus loss");
    window.OnGotFocus(focus);
    Check(!Down(int(VirtualKey::kReturn)) && !Down(int(VirtualKey::kLButton)), "held after focus");
    Check(!press.is_handled() && !left.is_handled(), "observer consumed input");
    Check(!Down(-1) && !Down(256), "out of range key");
    Detach();
    Check(!Focused() && !Cursor().valid, "detach");
  }

  void Timing()
  {
    using namespace ao2::host;
    const auto start = NowMs();
    const auto ticks = Ticks64();
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
    Check(NowMs() > start && Ticks64() > ticks, "monotonic progress");
    auto t = LogTime();
    Check(t.hour < 24 && t.minute < 60 && t.second <= 60 && t.millisecond < 1000, "wall time");

    auto set = [](const char *key, const char *value) {
      Check(rex::cvar::SetFlagByName(key, value), key);
    };
    set("ao2_fps_unlock", "true");
    set("ao2_fps_target", "30");
    set("ao2_present_interval", "-1");
    set("video_mode_refresh_rate", "60");
    PPCRegister f0{}, f1{}, f30{}, r10{};
    f1.f64 = 120.0;
    AO2FrameLimiterHook(f0, f1, f30);
    Check(f0.f64 == 4.0, "30 Hz frame limiter");
    for (auto [rate, interval] : {std::pair{"30", 2u}, {"60", 1u}, {"120", 0u}})
    {
      set("ao2_fps_target", rate);
      AO2PresentIntervalHook(r10);
      Check(r10.u64 == interval, "Vulkan 60 Hz interval");
    }
    set("video_mode_refresh_rate", "120");
    AO2PresentIntervalHook(r10);
    Check(r10.u64 == 1, "Vulkan 120 Hz interval");
    set("ao2_fps_unlock", "false");
    r10.u64 = 7;
    AO2PresentIntervalHook(r10);
    Check(r10.u64 == 7, "locked timing changed");
  }
}

int main() try
{
  Input();
  Timing();
  std::cout << "SDK keyboard, mouse, focus reset, timers and limiter/interval hooks passed\n";
}
catch (const std::exception &error)
{
  std::cerr << "Host controls failed: " << error.what() << '\n';
  return 1;
}
