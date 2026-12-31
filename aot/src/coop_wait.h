#pragma once

#include <chrono>
#include <cstdint>
#include <thread>
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

namespace ao2::coop
{
  // Preserve the original 256-spin cadence and bound waits on work that
  // needs the game thread. The caller supplies the guest completion check.
  template <typename Pending>
  bool WaitForWork(Pending pending, std::chrono::steady_clock::time_point deadline)
  {
    uint32_t spins = 0;
    while (pending())
    {
      if ((++spins & 0xFF) == 0)
      {
        if (std::chrono::steady_clock::now() >= deadline)
          return false;
        std::this_thread::yield();
      }
#if defined(__x86_64__) || defined(_M_X64)
      else
        _mm_pause();
#endif
    }
    return true;
  }
}
