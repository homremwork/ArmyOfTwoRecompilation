#pragma once
// Internal two-process transport. The console ABI still uses IPv4-shaped
// labels in network order. The only possible native endpoint is [::1].
#include <cstdint>
#include <rex/platform.h>

#if REX_PLATFORM_WIN32
#include <WinSock2.h>
#include <WS2tcpip.h>
#else
#include <arpa/inet.h>
#include <cerrno>
#include <netinet/in.h>
#include <sys/socket.h>
#endif

namespace rex::net::loop6 {

constexpr uint16_t kGame = 1000;
constexpr uint16_t kGameBase = 36100;
constexpr uint16_t kQueryBase = 36110;
constexpr uint16_t kDiscoveryBridge = 36200;
constexpr uint16_t kGameBridge = 36210;

inline uint32_t Token(unsigned slot) { return htonl(0xC0000201u + slot); }

struct Config {
  bool enabled = false;
  bool valid = false;
  bool bridge = false;
  uint16_t slot = 0;
  uint16_t discovery = 0;
  uint32_t local() const { return Token(slot); }
  uint32_t peer() const { return Token(1 - slot); }
  uint16_t game() const { return kGameBase + slot; }
  uint16_t other_game() const { return bridge ? kGameBridge + slot : kGameBase + 1 - slot; }
  uint16_t service(uint16_t port) const { return port + 100 * slot; }
  uint16_t listen(bool query_client) const {
    return (query_client ? kQueryBase : discovery) + slot;
  }
  uint16_t target(bool query_client) const {
    if (bridge) return kDiscoveryBridge + slot;
    return (query_client ? discovery : kQueryBase) + 1 - slot;
  }
};

// Immutable after the first XAM network or XSocket operation. Do not mix
// address families if a user edits the settings during a session.
const Config& Settings();
uint64_t Open(int type, int protocol);

inline sockaddr_in6 Endpoint(uint16_t port) {
  sockaddr_in6 addr{};
  addr.sin6_family = AF_INET6;
  addr.sin6_addr = in6addr_loopback;
  addr.sin6_port = htons(port);
  return addr;
}

inline bool Matches(const sockaddr_in6& addr, uint16_t port) {
  return addr.sin6_family == AF_INET6 && IN6_IS_ADDR_LOOPBACK(&addr.sin6_addr) &&
         ntohs(addr.sin6_port) == port;
}

inline int Reject() {
#if REX_PLATFORM_WIN32
  WSASetLastError(WSAEADDRNOTAVAIL);
#else
  errno = EADDRNOTAVAIL;
#endif
  return -1;
}

}  // namespace rex::net::loop6
