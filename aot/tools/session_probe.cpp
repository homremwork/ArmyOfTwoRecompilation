// Drive the SDK itself with dynamically allocated, synthetic ABI records.
// Run with session_pair.py; no game module or dispatch table is loaded.
#include <arpa/inet.h>
#include <poll.h>
#include <rex/runtime.h>
#include <rex/system/xsocket.h>
#include <rex/logging.h>
#include "xlive_net.h"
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

#ifndef AO2_SESSION_ONLY
// The two XNKIDs below are a test-only payload. XSocket passes VDP bytes
// through over UDP, and WSARecvFrom scatters into SDK-allocated guest memory.
// This checks the transport, not the game's packet format.
void exchange(rex::Runtime& runtime, bool host, const fs::path& dir, uint64_t id) {
  using namespace rex::system;
  object_ref<XSocket> socket(new XSocket(runtime.kernel_state()));
  require(socket->Initialize(XSocket::X_AF_INET, XSocket::X_SOCK_DGRAM, XSocket::X_IPPROTO_VDP) == 0 &&
          socket->is_vdp(), "VDP socket");
  XSOCKADDR_IN local{}, remote{};
  local.sin_family = remote.sin_family = XSocket::X_AF_INET;
  local.sin_addr = inet_addr(host ? "127.0.0.1" : "127.0.0.2");
  remote.sin_addr = inet_addr(host ? "127.0.0.2" : "127.0.0.1");
  require(socket->Bind(&local, sizeof(local)) == 0 && socket->bound_port() != 0, "VDP bind");
  auto mine = dir / (host ? "port1" : "port2");
  auto peer = dir / (host ? "port2" : "port1");
  std::ofstream(mine) << socket->bound_port();
  ready(mine.string() + ".ready");
  awaitMarker(peer.string() + ".ready");
  uint16_t port = 0;
  require(bool(std::ifstream(peer) >> port) && port > 0, "VDP endpoint");
  remote.sin_port = port;
  XNKID message[2]{};
  U64ToXnkid(id, &message[0]);
  U64ToXnkid(LocalXuid(0), &message[1]);
  require(socket->SendTo(reinterpret_cast<const uint8_t*>(message), sizeof(message), 0, &remote) ==
          int(sizeof(message)), "VDP send");
  pollfd fd{int(socket->native_handle()), POLLIN, 0};
  require(poll(&fd, 1, 5000) == 1 && (fd.revents & POLLIN), "VDP poll");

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
  socket->Close();
  socket->ReleaseHandle();
}

#endif

int main(int argc, char** argv) try {
  bool only = argc == 5 && std::string_view(argv[4]) == "--session-only";
  if (argc != 4 && !only) return 2;
  bool host = std::string_view(argv[1]) == "host";
  fs::path dir(argv[2]);
  rex::InitLoggingEarly();
  auto set = [](const char* name, const char* value) {
    require(rex::cvar::SetFlagByName(name, value), name);
  };
  set("net_bind_ip", host ? "127.0.0.1" : "127.0.0.2");
  set("net_host_ip", "127.0.0.1");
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
  rex::system::object_ref<XSession> session(new XSession(runtime.kernel_state()));
  require(session->Initialize() == 0, "session init");
  XGI_SESSION_CREATE create{};
  create.flags = kSessionPeerNetwork | (host ? kSessionHost : 0);
  create.num_slots_public = 2;
  create.session_info_ptr = infoPtr;
  if (!host) {
    awaitMarker(dir / "host-ready");
    auto results = SearchSessions(750);
    require(results.size() == 1, "expected one direct-IP session");
    auto& found = results.front();
    require(found.open_public == 1 && found.max_public == 2, "advertised slots");
    require(found.host_xuid == hostId && found.session_id != 0, "host identity");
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
  if (host) {
    ready(dir / "host-ready");
    awaitMarker(dir / "partner-ready");
  }
  // The game normally issues remote membership calls. The test driver
  // explicitly supplies this event on each peer after discovery.
  *memory->TranslateVirtual<rex::be<uint64_t>*>(peerPtr) = host ? partnerId : hostId;
  member.xuid_array_ptr = peerPtr;
  require(session->Join(&member) == 0 && session->Snapshot().open_public == 0, "remote join");
  require(session->Join(&member) == 0 && session->Snapshot().open_public == 0, "duplicate join");
  require(session->Start() == 0, "start");
  if (host) {
    ready(dir / "host-full");
    awaitMarker(dir / "verified");
  } else {
    ready(dir / "partner-ready");
    awaitMarker(dir / "host-full");
    auto updated = SearchSessions(500);
    require(updated.size() == 1 && updated[0].session_id == session->session_id() &&
            updated[0].open_public == 0, "host membership readback");
    ready(dir / "verified");
  }
#ifndef AO2_SESSION_ONLY
  if (!only) {
    exchange(runtime, host, dir, session->session_id());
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
