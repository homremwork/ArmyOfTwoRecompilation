#include "coop_wait.h"

#include <atomic>
#include <chrono>
#include <iostream>

using namespace std::chrono_literals;
int main()
{
  using Clock = std::chrono::steady_clock;
  using ao2::coop::WaitForWork;
  if (!WaitForWork([] { return false; }, Clock::now()))
    return 1;
  std::atomic<bool> pending{true};
  std::jthread worker([&] {
    std::this_thread::sleep_for(3ms);
    pending.store(false, std::memory_order_release);
  });
  if (!WaitForWork([&] { return pending.load(std::memory_order_acquire); }, Clock::now() + 2s))
    return 2;
  size_t count = 0;
  auto deadline = Clock::now() + 2ms;
  if (WaitForWork([&] { ++count; return true; }, deadline) || Clock::now() < deadline || count % 256)
    return 3;
  std::cout << "Immediate completion, asynchronous completion and bounded 256-spin timeout passed\n";
}
