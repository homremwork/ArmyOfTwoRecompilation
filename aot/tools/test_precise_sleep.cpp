// Linux host test of the limiter's adaptive wait. No game or display required.
#include "../src/precise_sleep.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>

int main()
{
  using Clock = std::chrono::steady_clock;
  static_assert(Clock::is_steady);
  ao2::PreciseSleeper sleeper;
  if (sleeper.LatenessS() != 0.0)
    return 1;

  // Check elapsed time against the requested sleep, without assuming any
  // upper bound on scheduler latency in a shared build environment.
  constexpr double epsilon = 0.000002;
  for (const double minimum : {0.0006, 0.0, 0.005, 0.0006})
  {
    constexpr double period = 0.010;
    const double previous = sleeper.LatenessS();
    const double request = period - std::clamp(previous + 0.0002, minimum, 0.006);
    const auto start = Clock::now();
    sleeper.Sleep(period, minimum);
    const double elapsed = std::chrono::duration<double>(Clock::now() - start).count();
    const double late = sleeper.LatenessS();
    std::printf("request=%.3f ms elapsed=%.3f ms tracked_lateness=%.3f ms\n",
                request * 1000, elapsed * 1000, late * 1000);
    if (!std::isfinite(late) || elapsed + epsilon < request || late < previous * 0.99 ||
        late > std::max(elapsed - request, previous * 0.99) + epsilon)
      return 2;

    // Inside the spin margin the caller owns the remaining time. No wait
    // should run or update the adaptive estimate.
    sleeper.Sleep(0.0004, 0.0006);
    sleeper.Sleep(-0.001, 0.0);
    if (sleeper.LatenessS() != late)
      return 3;
  }
  std::puts("PASS monotonic waits, adaptive lateness bounds and spin-margin returns");
}
