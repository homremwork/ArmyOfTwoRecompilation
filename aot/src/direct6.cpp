// Local endpoint for the authenticated IPv6 peer. Never expose the EA
// protocol to an external interface. Keep consent ahead of the first tick.
#include "direct6.h"
#include "coop_link.h"
#include "det_math.h"
#include "coop_diagnostics.h"
#include <thread>
#include <algorithm>
#include "ea_server.h"

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include <bit>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <stdexcept>
#include <string>
#if defined(__x86_64__) || defined(_M_X64)
#include <xmmintrin.h>
#endif

bool Ao2DirectMathEnabled() noexcept;
float Ao2DetLog2Canary(float) noexcept;

namespace
{
  struct Control
  {
#ifdef _WIN32
    SOCKET fd = INVALID_SOCKET;
    ~Control() { if (fd != INVALID_SOCKET) closesocket(fd); }
#else
    int fd = -1;
    ~Control() { if (fd >= 0) close(fd); }
#endif
    void Write(std::string_view bytes)
    {
      while (!bytes.empty())
      {
#ifdef _WIN32
        constexpr int flags = 0;
#else
        constexpr int flags = MSG_NOSIGNAL;
#endif
        int n = int(send(fd, bytes.data(), int(bytes.size()), flags));
        if (n <= 0) throw std::runtime_error("direct6 local control send failed");
        bytes.remove_prefix(size_t(n));
      }
    }

    std::string Read(int count)
    {
      std::string out(count, '\0');
      for (int i = 0; i < count;)
      {
        int n = int(recv(fd, out.data() + i, count - i, 0));
        if (n <= 0) throw std::runtime_error("direct6 refused or timed out. Check both peer logs");
        i += n;
      }
      return out;
    }
  };

  Control control;
  std::jthread monitor;

  // Compare exact finite words rather than decimal floats. Send the mode
  // separately so a differing rounding/flush policy cannot pass by accident.
  std::string Canaries()
  {
    std::string result;
    auto word = [&](uint32_t x) {
      char buf[10];
      std::snprintf(buf, sizeof(buf), "%08X", x);
      result += buf;
    };
    auto value = [&](float x) { word(std::bit_cast<uint32_t>(x)); };
#if defined(__x86_64__) || defined(_M_X64)
    word(_mm_getcsr() & 0xE040u);
#else
    throw std::runtime_error("direct6 research profile requires x86-64");
#endif
    uint32_t rng = 1;
    for (uint32_t bits : {0u, 0x80000000u, 1u, 0x00800000u, 0x3f800000u, 0x3fc00000u,
                          0x3f7fffffu, 0x40000001u, 0x40490fdbu, 0x42c80000u})
    {
      float x = std::bit_cast<float>(bits);
      value(ao2::det::Sin(x));
      value(ao2::det::Cos(x));
      value(ao2::det::Atan2(x, 0.5f));
      value(ao2::det::Hypot(x, 0.5f));
      value(std::fma(x, std::nextafter(1.0f, 2.0f), -x));
      value(1.0f / (1.0f + x));
      value(Ao2DetLog2Canary(x + 0.25f));
      word(uint32_t(x * 524288.0f));
      rng = 214013u * rng + 2531011u;
      word(rng);
    }
    return result;
  }
}

void ao2::direct6::Admit(bool host, uint64_t xuid, std::string_view name, std::string_view settings)
{
#ifndef AO2_STANDALONE_SERVER
  if (!Ao2DirectMathEnabled())
    throw std::runtime_error("direct6 requires the legacy deterministic log2f path");
#endif
  auto allowed = [](char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '-' || c == '_';
  };
  if (name.empty() || name.size() > 15 || !std::all_of(name.begin(), name.end(), allowed) ||
      !xuid || !(xuid & 0x7fffffffu) ||
      settings.empty() || settings.size() > 4096)
    throw std::runtime_error("direct6 requires a unique player, identity and verified play or trace profile");

  if (control.fd != decltype(control.fd)(-1))
    throw std::runtime_error("direct6 already initialized");
  control.fd = socket(AF_INET6, SOCK_STREAM, IPPROTO_TCP);
  int on = 1;
#ifdef _WIN32
  DWORD timeout = 120000;
#else
  timeval timeout{120, 0};
#endif
  sockaddr_in6 addr{};
  addr.sin6_family = AF_INET6;
  addr.sin6_addr = in6addr_loopback;
  addr.sin6_port = htons(host ? 36300 : 36301);
  if (setsockopt(control.fd, IPPROTO_IPV6, IPV6_V6ONLY, reinterpret_cast<const char *>(&on), sizeof(on)) ||
      setsockopt(control.fd, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char *>(&timeout), sizeof(timeout)) ||
      setsockopt(control.fd, SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char *>(&timeout), sizeof(timeout)) ||
      connect(control.fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)))
    throw std::runtime_error("start the direct6 peer helper before the game");

  auto math = Canaries();
  control.Write(std::string(host ? "AO26 host " : "AO26 partner ") + std::to_string(xuid) + " " +
                std::to_string(name.size()) + " " + std::to_string(settings.size()) + " " +
                std::to_string(math.size()) + "\n");
  control.Write(name);
  control.Write(settings);
  control.Write(math);
  auto reply = control.Read(16);
  uint64_t peer = 0;
  auto end = reply.data() + reply.size();
  auto result = std::from_chars(reply.data(), end, peer, 16);
  if (result.ec != std::errc{} || result.ptr != end || !(peer & 0x7fffffffu) || !((peer ^ xuid) & 0x7fffffffu))
    throw std::runtime_error("direct6 player identity conflict");
  if (!coop::link::ConfigureDirect6(host) || (host && !ea::StartDirect6(xuid, peer)))
    throw std::runtime_error("direct6 local ports busy");
  coop::link::SetLocalSettings({true, 30, host});
  control.Write("R");
  if (control.Read(1) != "G") throw std::runtime_error("direct6 peer is not ready");
#ifndef AO2_STANDALONE_SERVER
  monitor = std::jthread([](std::stop_token stop) {
    while (!stop.stop_requested())
    {
      fd_set inputs;
      FD_ZERO(&inputs);
#ifndef _WIN32
      if (control.fd >= FD_SETSIZE) break;
#endif
      FD_SET(control.fd, &inputs);
      timeval timeout{1, 0};
      if (select(int(control.fd) + 1, &inputs, nullptr, nullptr, &timeout) != 0) break;
    }
    if (!stop.stop_requested())
    {
      diagnostics::Disconnect();
      std::fputs("Direct IPv6 transport ended. Preserve diagnostics and restart both peers.\n", stderr);
    }
  });
#endif
}

void ao2::direct6::Stop()
{
  if (monitor.joinable())
  {
    monitor.request_stop();
    monitor.join();
  }
}
