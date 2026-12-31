#pragma once

#include <atomic>

namespace ao2::coop
{
  // A network co-op session is on: from the moment EA's game manager starts
  // (lobby) until the game is destroyed - unlike OnlineLockstep this
  // includes the level start (intro movie) before the lockstep runs.
  // Set from the DirtySock debug output hooks (coop_debug.cpp).
  inline std::atomic<bool> network_session{false};
} // namespace ao2::coop
