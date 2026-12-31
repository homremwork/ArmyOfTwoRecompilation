#pragma once
#include <cstdint>
#include <string>
#include <string_view>

namespace ao2::diagnostics
{
  // Start after settings, before workers. Managed runs fail closed on invalid settings.
  void Start();
  void Stop();
  // Call with settings stable before preflight. Empty means reject this session.
  std::string SharedSettings();
  bool Managed();
  bool Recording();
  bool Tracing();
  void Trace(std::string_view frame);
  void Event(std::string_view line);
  void SyncTick(double tick_ms, uint32_t bad);
  void EngineTime(double ms, bool extra_draw);
  void Sample(uint32_t frame, uint16_t plus44, uint16_t plus46, uint32_t bad,
              uint32_t rng, uint32_t thread_rng, uint32_t secondary, uint32_t inputs,
              uint32_t calls, int32_t lead, int32_t waits, int32_t peer_waits, int32_t rtt, uint32_t session);
  void Disconnect();
} // namespace ao2::diagnostics
