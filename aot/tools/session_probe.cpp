// Drive the SDK itself with dynamically allocated, synthetic ABI records.
// Run with session_pair.py (IPv4) or session_loop6.py (native IPv6).
// No game module or dispatch table is loaded.
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <array>
#include <charconv>
#include <rex/runtime.h>
#include <rex/system/xsocket.h>
#include <rex/logging.h>
#include "xlive_net.h"
#ifndef AO2_SESSION_ONLY
#include "session_ea.h"
#endif
#include <chrono>
#include <fstream>
#include <iostream>
#include <thread>

using namespace rex::kernel::xam::live;
using namespace std::chrono_literals;
namespace fs = std::filesystem;
constexpr uint64_t hostId = 0x0009000000001010ULL;
constexpr uint64_t partnerId = 0x0009000000002020ULL;

void require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}
void ready(const fs::path& file) {
  require(bool(std::ofstream(file) << "ok"), "write marker");
}
void awaitMarker(const fs::path& file) {
  auto until = std::chrono::steady_clock::now() + 15s;
  while (!fs::exists(file)) {
    require(std::chrono::steady_clock::now() < until, "peer timed out");
    std::this_thread::sleep_for(10ms);
  }
}

// Only the test supervisor can supply this inherited stream. It replaces
// filesystem coordination with phase, session and identity checks. Discovery
// results and VDP payloads never travel over this channel.
struct Control {
  int fd = -1;
  bool host = false;

  uint64_t sync(uint64_t phase, uint64_t session) const {
    std::array<uint64_t, 3> local{phase, session, host ? hostId : partnerId};
    std::array<uint64_t, 3> other{};
    require(send(fd, local.data(), sizeof(local), MSG_NOSIGNAL) == sizeof(local),
            "control send");
    pollfd input{fd, POLLIN, 0};
    require(poll(&input, 1, 15000) == 1 && (input.revents & POLLIN), "control timeout");
    require(recv(fd, other.data(), sizeof(other), MSG_WAITALL) == sizeof(other), "peer exited");
    require(other[0] == phase && other[1] == session && other[2] == (host ? partnerId : hostId),
            "unexpected phase, session or XUID");
    return other[2];
  }
};

#ifndef AO2_SESSION_ONLY
// The two XNKIDs below are a test-only payload. XSocket passes VDP bytes
// through over UDP, and WSARecvFrom scatters into SDK-allocated guest memory.
// This checks the transport, not the game's packet format.
void exchange(rex::Runtime& runtime, bool host, const fs::path& dir, uint64_t id,
              const Control& control) {
  using namespace rex::system;
  object_ref<XSocket> socket(new XSocket(runtime.kernel_state()));
  require(socket->Initialize(XSocket::X_AF_INET, XSocket::X_SOCK_DGRAM, XSocket::X_IPPROTO_VDP) == 0 &&
          socket->is_vdp(), "VDP socket");
  XSOCKADDR_IN local{}, remote{};
  local.sin_family = remote.sin_family = XSocket::X_AF_INET;
  bool loop = control.fd >= 0;
  local.sin_addr = LocalIp();
  remote.sin_addr = inet_addr(loop ? (host ? "192.0.2.2" : "192.0.2.1")
                                   : (host ? "127.0.0.2" : "127.0.0.1"));
  uint16_t port = loop ? 1000 : 0;
  local.sin_port = port;
  if (loop) {
    auto invalid = local;
    invalid.sin_addr = remote.sin_addr;
    require(socket->Bind(&invalid, sizeof(invalid)) != 0 && XSocket::LastError() == 10049,
            "wrong local token accepted");
  }
  require(socket->Bind(&local, sizeof(local)) == 0 && socket->bound_port() != 0, "VDP bind");
  if (loop) {
    XSOCKADDR_IN observed{};
    require(socket->GetSockName(&observed) && observed.sin_addr == local.sin_addr &&
            observed.sin_port == port && observed.sin_family == XSocket::X_AF_INET &&
            socket->bound_port() == port, "mapped game endpoint");
    auto invalid = remote;
    invalid.sin_port = 1001;
    uint8_t dummy = 0;
    require(socket->SendTo(&dummy, 1, 0, &invalid) < 0 && XSocket::LastError() == 10049,
            "wrong game port accepted");
    invalid.sin_port = port;
    invalid.sin_addr = inet_addr("192.0.2.3");
    require(socket->SendTo(&dummy, 1, 0, &invalid) < 0 && XSocket::LastError() == 10049,
            "unknown guest token accepted");
    rex::be<uint32_t> nonblocking = 1;
    auto* arg = reinterpret_cast<uint8_t*>(&nonblocking);
    require(socket->IOControl(0x8004667e, arg) == 0 && socket->Recv(&dummy, 1, 0) == -1 &&
            XSocket::LastError() == 10035, "guest FIONBIO and WSAEWOULDBLOCK");
    nonblocking = 0;
    require(socket->IOControl(0x8004667e, arg) == 0, "blocking mode");
    control.sync(4, id);
  } else {
    auto mine = dir / (host ? "port1" : "port2");
    auto peer = dir / (host ? "port2" : "port1");
    std::ofstream(mine) << socket->bound_port();
    ready(mine.string() + ".ready");
    awaitMarker(peer.string() + ".ready");
    require(bool(std::ifstream(peer) >> port) && port > 0, "VDP endpoint");
  }
  remote.sin_port = port;
  XNKID message[2]{};
  U64ToXnkid(id, &message[0]);
  U64ToXnkid(LocalXuid(0), &message[1]);
  require(socket->SendTo(reinterpret_cast<const uint8_t*>(message), sizeof(message), 0, &remote) ==
          int(sizeof(message)), "VDP send");
  pollfd fd{int(socket->native_handle()), POLLIN, 0};
  require(poll(&fd, 1, 5000) == 1 && (fd.revents & POLLIN), "VDP poll");

  if (loop) {
    rex::be<uint32_t> pending = 0;
    require(socket->IOControl(0x4004667f, reinterpret_cast<uint8_t*>(&pending)) == 0 &&
            pending == sizeof(message), "guest FIONREAD");
    rex::be<uint32_t> status = 1;
    uint32_t length = sizeof(status);
    require(socket->GetOption(0xffff, 0x1007, &status, &length) == 0 &&
            length == sizeof(status) && status == 0, "guest SO_ERROR");
  }
  struct Scatter {
    XWSABUF buffers[2];
    rex::be<uint32_t> bytes;
    XSOCKADDR_IN src;
    XNKID session;
    uint8_t gap[8];
    XNKID sender;
  };
  auto memory = runtime.memory();
  auto base = memory->SystemHeapAlloc(sizeof(Scatter));
  require(base != 0, "scatter allocation");
  auto data = memory->TranslateVirtual<Scatter*>(base);
  *data = {};
  data->buffers[0].len = data->buffers[1].len = sizeof(XNKID);
  data->buffers[0].buf_ptr = base + offsetof(Scatter, session);
  data->buffers[1].buf_ptr = base + offsetof(Scatter, sender);
  require(socket->WSARecvFrom(base, 2, base + offsetof(Scatter, bytes), 0,
                              base + offsetof(Scatter, src), 0, 0) == 0, "VDP scatter");
  require(data->bytes == sizeof(message) && XnkidToU64(data->session) == id &&
          XnkidToU64(data->sender) == (host ? partnerId : hostId) &&
          data->src.sin_addr == remote.sin_addr && data->src.sin_port == port &&
          socket->traffic().sent_packets == 1 && socket->traffic().recv_packets == 1,
          "VDP payload, source and counters");
  memory->SystemHeapFree(base);
  if (loop) {
    XSOCKADDR_IN observed{};
    require(socket->Connect(&remote, sizeof(remote)) == 0 && socket->GetPeerName(&observed) &&
            observed.sin_addr == remote.sin_addr && observed.sin_port == port,
            "mapped VDP peer");
    control.sync(5, id);
    require(socket->Send(reinterpret_cast<const uint8_t*>(message), sizeof(message), 0) ==
            int(sizeof(message)), "connected VDP send");
    XNKID received[2]{};
    require(poll(&fd, 1, 5000) == 1 && (fd.revents & POLLIN) &&
            socket->Recv(reinterpret_cast<uint8_t*>(received), sizeof(received), 0) ==
                int(sizeof(received)) &&
            XnkidToU64(received[0]) == id && XnkidToU64(received[1]) == (host ? partnerId : hostId)
            && socket->traffic().last_from_port == port && socket->traffic().last_to_port == port
            && socket->traffic().send_errors == 2, "connected VDP receive and guest counters");
    control.sync(6, id);
  }
  socket->Close();
  socket->ReleaseHandle();
}

// Exercise the guest-facing TCP API against the driver's optional local
// echo listeners. Full FESL/MSG/Theater semantics are a separate test.
void tcpEcho(rex::Runtime& runtime) {
  using namespace rex::system;
  for (uint16_t port : {18480, 18485, 13505}) {
    object_ref<XSocket> stream(new XSocket(runtime.kernel_state()));
    require(stream->Initialize(XSocket::X_AF_INET, XSocket::X_SOCK_STREAM, XSocket::X_IPPROTO_TCP)
            == 0, "TCP socket");
    XSOCKADDR_IN service{}, actual{};
    service.sin_family = XSocket::X_AF_INET;
    service.sin_addr = inet_addr("192.0.2.1");
    service.sin_port = 18481;
    require(stream->Connect(&service, sizeof(service)) != 0 && XSocket::LastError() == 10049,
            "unmapped TCP port accepted");
    service.sin_port = port;
    require(stream->Connect(&service, sizeof(service)) == 0 && stream->GetPeerName(&actual)
            && actual.sin_port == port && actual.sin_addr == service.sin_addr,
            "service address translation");
    require(stream->GetSockName(&actual) && actual.sin_addr == LocalIp() && actual.sin_port != 0,
            "service local endpoint");
    std::array<uint8_t, 2> data{uint8_t(port >> 8), uint8_t(port)}, echo{};
    pollfd event{int(stream->native_handle()), POLLIN, 0};
    require(stream->Send(data.data(), data.size(), 0) == 2 && poll(&event, 1, 5000) == 1 &&
            stream->Recv(echo.data(), echo.size(), MSG_WAITALL) == 2 && echo == data,
            "TCP echo");
    stream->Close();
    stream->ReleaseHandle();
  }
}

#endif

int main(int argc, char** argv) try {
  bool only = argc == 5 && std::string_view(argv[4]) == "--session-only";
  const bool bridge = argc >= 6 && std::string_view(argv[4]) == "--bridge";
  const bool loop = bridge || (argc >= 6 && std::string_view(argv[4]) == "--loop6");
  const bool echo = loop && argc == 7 && std::string_view(argv[6]) == "--tcp-echo";
  const bool ea = loop && argc == 7 && std::string_view(argv[6]) == "--ea";
  if (argc != 4 && !only && !(loop && (argc == 6 || echo || ea))) return 2;
#ifdef AO2_SESSION_ONLY
  if (loop) return 2;
#endif
  bool host = std::string_view(argv[1]) == "host";
  if (!host && std::string_view(argv[1]) != "partner") return 2;
  Control control{-1, host};
  if (loop) {
    auto end = argv[5] + std::strlen(argv[5]);
    auto parsed = std::from_chars(argv[5], end, control.fd);
    require(parsed.ec == std::errc{} && parsed.ptr == end && control.fd >= 3, "bad control fd");
    sockaddr_storage peer{};
    socklen_t len = sizeof(peer);
    require(getpeername(control.fd, reinterpret_cast<sockaddr*>(&peer), &len) == 0 &&
            peer.ss_family == AF_UNIX, "expected local supervisor socketpair");
  }
  fs::path dir(argv[2]);
  rex::InitLoggingEarly();
  auto set = [](const char* name, const char* value) {
    require(rex::cvar::SetFlagByName(name, value), name);
  };
  if (loop) {
    set("net_loop6_role", argv[1]);
    set("net_loop6_bridge", bridge ? "true" : "false");
  } else {
    set("net_bind_ip", host ? "127.0.0.1" : "127.0.0.2");
    set("net_host_ip", "127.0.0.1");
  }
  set("net_lan_discovery", "false");
  set("net_discovery_port", argv[3]);
  set("net_xuid", host ? "0009000000001010" : "0009000000002020");
  rex::Runtime runtime(dir, dir / argv[1]);
  rex::RuntimeConfig config;
  config.tool_mode = true;
  require(runtime.Setup(std::move(config)) == 0, "runtime setup");
  auto memory = runtime.memory();
  auto infoPtr = memory->SystemHeapAlloc(sizeof(XSESSION_INFO));
  auto peerPtr = memory->SystemHeapAlloc(sizeof(uint64_t));
  require(infoPtr && peerPtr, "SDK allocation");
  auto info = memory->TranslateVirtual<XSESSION_INFO*>(infoPtr);
  *info = {};
  require(LocalXuid(0) == (host ? hostId : partnerId), "local XUID");
  if (loop) {
    require(LocalIp() == inet_addr(host ? "192.0.2.1" : "192.0.2.2") && LocalIp() == BindIp(),
            "role token");
#ifndef AO2_SESSION_ONLY
    if (echo) {
      tcpEcho(runtime);
      std::cout << argv[1] << " SDK EA service TCP echo passed\n";
    }
#endif
  }
  rex::system::object_ref<XSession> session(new XSession(runtime.kernel_state()));
  require(session->Initialize() == 0, "session init");
  XGI_SESSION_CREATE create{};
  create.flags = kSessionPeerNetwork | (host ? kSessionHost : 0);
  create.num_slots_public = 2;
  create.session_info_ptr = infoPtr;
  uint64_t discoveredHost = 0;
  if (!host) {
    if (loop) {
      control.sync(1, 0);
      XNADDR peer{};
      require(QueryPeerIdentity(inet_addr("192.0.2.1"), &peer, 750) &&
              peer.ina == inet_addr("192.0.2.1"), "whois reply");
    } else {
      awaitMarker(dir / "host-ready");
    }
    auto results = SearchSessions(750);
    require(results.size() == 1, "expected one direct-IP session");
    auto& found = results.front();
    require(found.open_public == 1 && found.max_public == 2, "advertised slots");
    require(found.host_xuid == hostId && found.session_id != 0, "host identity");
    discoveredHost = found.host_xuid;
    if (loop) {
      uint32_t token = inet_addr("192.0.2.1");
      require(found.host.ina == token && found.host.inaOnline == token &&
              !std::memcmp(found.host.abOnline, &token, 4), "discovered XNADDR token");
    }
    auto refresh = QuerySessionById(found.session_id, 750);
    require(refresh && refresh->session_id == found.session_id, "filtered search");
    U64ToXnkid(found.session_id, &info->sessionID);
    info->keyExchangeKey = found.key;
    info->hostAddress = found.host;
  }
  require(session->Create(&create) == 0 && session->is_host() == host, "session create");
  require(session->session_id() == XnkidToU64(info->sessionID), "session ID");
  XGI_SESSION_MANAGE member{};
  member.array_count = 1;
  require(session->Join(&member) == 0 && session->Snapshot().open_public == 1, "local join");
  uint64_t remoteId = host ? partnerId : hostId;
  if (loop) {
    if (host) control.sync(1, 0);
    remoteId = control.sync(2, session->session_id());
  } else if (host) {
    ready(dir / "host-ready");
    awaitMarker(dir / "partner-ready");
  }
#ifndef AO2_SESSION_ONLY
  // Hold all three service streams open through the VDP exchange. This
  // driver supplies the title's membership call only after EA admission.
  std::optional<session_ea::Client> services;
  if (ea) {
    services.emplace(runtime, session->session_id());
    if (host) services->create();
    control.sync(20, session->session_id());
    if (host) {
      remoteId = services->accept(partnerId);
    } else {
      services->join(discoveredHost, info->hostAddress);
      remoteId = discoveredHost;
    }
    std::cout << argv[1] << " SDK EA create/list/join matched XAM session and XNADDR\n";
  }
#endif
  // Without --ea, both test roles explicitly simulate the remote join.
  *memory->TranslateVirtual<rex::be<uint64_t>*>(peerPtr) = remoteId;
  member.xuid_array_ptr = peerPtr;
  require(session->Join(&member) == 0 && session->Snapshot().open_public == 0, "remote join");
  require(session->Join(&member) == 0 && session->Snapshot().open_public == 0, "duplicate join");
  require(session->Start() == 0, "start");
  if (loop) {
    control.sync(3, session->session_id());
  } else if (host) {
    ready(dir / "host-full");
    awaitMarker(dir / "verified");
  } else {
    ready(dir / "partner-ready");
    awaitMarker(dir / "host-full");
  }
  if (!host) {
    auto updated = SearchSessions(500);
    require(updated.size() == 1 && updated[0].session_id == session->session_id() &&
            updated[0].open_public == 0, "host membership readback");
    if (!loop) ready(dir / "verified");
  }
#ifndef AO2_SESSION_ONLY
  if (!only) {
    exchange(runtime, host, dir, session->session_id(), control);
    std::cout << argv[1] << " synthetic VDP scatter passed\n";
  }
#endif
  require(session->End() == 0 && session->Leave(&member) == 0, "end and leave");
  require(session->Snapshot().open_public == 1 && session->Delete() == 0, "withdraw");
  session->ReleaseHandle();
  session.reset();
  memory->SystemHeapFree(peerPtr);
  memory->SystemHeapFree(infoPtr);
  std::cout << argv[1] << " SDK session lifecycle passed\n";
} catch (const std::exception& e) {
  std::cerr << "Session test failed: " << e.what() << '\n';
  return 1;
}
