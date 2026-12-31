#pragma once
#include <cstdint>
#include <string_view>

namespace ao2::direct6
{
  // Contact the local TLS/DTLS peer process, verify the paired manifest,
  // then prepare the IPv6-only game services before releasing either player.
  // One connection per process lifetime, before any guest threads run.
  void Stop();
  void Admit(bool host, uint64_t xuid, std::string_view name, std::string_view settings);
}
