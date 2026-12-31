#pragma once
#include <chrono>
#include <cstdint>
#include <optional>

namespace ao2::diagnostics
{
  struct WaitWindow
  {
    using Clock = std::chrono::steady_clock;
    Clock::time_point start{};
    std::optional<uint32_t> last;
    std::optional<uint32_t> session;
    int32_t waits = 0;

    // Count each waiting frame once, including a wait spanning two windows.
    std::optional<int32_t> Observe(uint32_t id, uint32_t frame, bool waiting, Clock::time_point now)
    {
      std::optional<int32_t> report;
      if (session != id || now - start >= std::chrono::seconds(1))
      {
        if (session != id) last.reset();
        report = session == id ? waits : 0;
        session = id;
        waits = 0;
        start = now;
      }
      if (waiting && last != frame)
      {
        ++waits;
        last = frame;
      }
      return report;
    }
  };
}
