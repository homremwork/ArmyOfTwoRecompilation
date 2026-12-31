#pragma once

#include <chrono>
#include <ctime>
#include <cstdint>

namespace ao2::host
{
  // Use one monotonic time base for pacing and elapsed-time diagnostics.
  inline double NowMs()
  {
    return std::chrono::duration<double, std::milli>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
  }

  // Keep the 32-bit menu deadlines in a process-relative time domain.
  inline uint64_t Ticks64()
  {
    using namespace std::chrono;
    static const auto start = steady_clock::now();
    return 1 + duration_cast<milliseconds>(steady_clock::now() - start).count();
  }

  inline uint32_t Ticks() { return static_cast<uint32_t>(Ticks64()); }

  struct LocalTime
  {
    unsigned hour, minute, second, millisecond;
  };

  // Wall clock is for log prefixes only. Sample once across second boundaries.
  inline LocalTime LogTime()
  {
    using namespace std::chrono;
    auto now = system_clock::now();
    auto whole = floor<seconds>(now);
    auto raw = system_clock::to_time_t(whole);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &raw);
#else
    localtime_r(&raw, &local);
#endif
    return {unsigned(local.tm_hour), unsigned(local.tm_min), unsigned(local.tm_sec),
            unsigned(duration_cast<milliseconds>(now - whole).count())};
  }
}
