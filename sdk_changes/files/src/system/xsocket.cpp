/**
 ******************************************************************************
 * Xenia : Xbox 360 Emulator Research Project                                 *
 ******************************************************************************
 * Copyright 2013 Ben Vanik. All rights reserved.                             *
 * Released under the BSD license - see LICENSE in the root for more details. *
 ******************************************************************************
 *
 * @modified    Tom Clay, 2026 - Adapted for ReXGlue runtime
 * @modified    2026 - Real socket I/O for peer-to-peer play, based on the
 *              Xenia Canary netplay fork (AdrianCassar/xenia-canary)
 */

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <map>
#include <mutex>
#include <random>
#include <thread>
#include <vector>

#include <rex/cvar.h>

#include <rex/logging.h>
#include <rex/memory/utils.h>
#include <rex/platform.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xevent.h>
#include <rex/system/xsocket.h>
#include <rex/system/xthread.h>

#include <rex/net/socket.h>

#include "../loop6.h"

#if REX_PLATFORM_WIN32
#include <WinSock2.h>

#include <WS2tcpip.h>
#else
#include <arpa/inet.h>
#include <cerrno>
#include <netinet/in.h>
#include <netinet/ip.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

REXCVAR_DEFINE_INT32(net_debug_delay_ms, 0, "Network",
                     "Testing: hold every outgoing datagram (sendto) this long, as a slow link would");
REXCVAR_DEFINE_INT32(net_debug_jitter_ms, 0, "Network",
                     "Testing: hold every outgoing datagram a random 0..N ms longer (uneven arrival, reordering)");
REXCVAR_DEFINE_BOOL(net_dump_vdp, false, "Network",
                    "Debug: write every VDP datagram (game traffic between consoles) to net.log as hex");

namespace rex::kernel::xam::live {
void NetLogLine(const std::string& line);
}

namespace rex::system {

namespace loop6 = rex::net::loop6;

namespace {

// Preserve the full endpoint in the debug queue, including IPv6 ports.
struct Destination {
  sockaddr_storage addr{};
  socklen_t len{};

  template <typename T>
  void Set(const T& value) {
    static_assert(sizeof(value) <= sizeof(addr));
    std::memcpy(&addr, &value, sizeof(value));
    len = sizeof(value);
  }

  const sockaddr* get() const { return reinterpret_cast<const sockaddr*>(&addr); }
};

// net_debug_delay_ms / net_debug_jitter_ms: datagrams wait here for their time.
class DelayedSender {
 public:
  using clock = std::chrono::steady_clock;

  void Send(uint64_t native_handle, const uint8_t* buf, uint32_t len, int flags, const Destination& addr,
            int delay_ms) {
    std::lock_guard lock(mutex_);
    if (!started_) {
      started_ = true;
      std::thread([this] { Run(); }).detach();
    }
    queue_.emplace(clock::now() + std::chrono::milliseconds(delay_ms),
                   Packet{native_handle, std::vector<char>(buf, buf + len), flags, addr});
    wake_.notify_one();
  }

  int Delay() {
    int delay = std::max(REXCVAR_GET(net_debug_delay_ms), 0);
    int jitter = std::max(REXCVAR_GET(net_debug_jitter_ms), 0);
    if (jitter > 0) {
      std::lock_guard lock(mutex_);
      delay += int(random_() % uint32_t(jitter + 1));
    }
    return delay;
  }

 private:
  struct Packet {
    uint64_t native_handle;
    std::vector<char> data;
    int flags;
    Destination addr;
  };

  void Run() {
    std::unique_lock lock(mutex_);
    for (;;) {
      if (queue_.empty()) {
        wake_.wait(lock);
        continue;
      }
      auto due = queue_.begin()->first;
      if (clock::now() < due) {
        wake_.wait_until(lock, due);
        continue;
      }
      Packet packet = std::move(queue_.begin()->second);
      queue_.erase(queue_.begin());
      lock.unlock();
      sendto(packet.native_handle, packet.data.data(), int(packet.data.size()), packet.flags,
             packet.addr.get(), packet.addr.len);
      lock.lock();
    }
  }

  std::mutex mutex_;
  std::condition_variable wake_;
  std::multimap<clock::time_point, Packet> queue_;
  std::minstd_rand random_{12345};
  bool started_ = false;
};

DelayedSender g_delayed_sender;

constexpr uint32_t kWsaIoPending = 997;
constexpr uint32_t kWsaIoIncomplete = 996;
constexpr uint32_t kWsaOperationAborted = 995;
constexpr uint32_t kStatusPending = 0x00000103;

sockaddr_in ToHost(const XSOCKADDR_IN* in) {
  sockaddr_in out = {};
  out.sin_family = AF_INET;
  if (in) {
    out.sin_port = htons(in->sin_port);
    out.sin_addr.s_addr = in->sin_addr;
  }
  return out;
}

void ToGuest(const sockaddr_in& in, XSOCKADDR_IN* out) {
  if (!out) {
    return;
  }
  out->sin_family = static_cast<uint16_t>(in.sin_family);
  out->sin_port = ntohs(in.sin_port);
  out->sin_addr = in.sin_addr.s_addr;
  std::memset(out->x_sin_zero, 0, sizeof(out->x_sin_zero));
}

// Only these three guest service ports and one game port are mapped.
// Reject unknown destinations instead of falling back to IPv4 or arbitrary
// localhost services. Port 0 is accepted only for local implicit binding.
bool ServicePort(uint16_t port) {
  return port == 18480 || port == 18485 || port == 13505;
}

bool LoopDestination(const XSOCKADDR_IN* guest, bool tcp, Destination* target) {
  const auto& c = loop6::Settings();
  if (!guest || guest->sin_family != XSocket::X_AF_INET) return false;
  uint16_t port = guest->sin_port;
  if (tcp) {
    if (guest->sin_addr != loop6::Token(0) || !ServicePort(port)) return false;
    target->Set(loop6::Endpoint(c.service(port)));
  } else {
    if (guest->sin_addr != c.peer() || port != loop6::kGame) return false;
    target->Set(loop6::Endpoint(c.other_game()));
  }
  return true;
}

bool LoopName(uint64_t handle, bool tcp, bool peer, XSOCKADDR_IN* out) {
  const auto& c = loop6::Settings();
  sockaddr_in6 addr{};
  auto* p = reinterpret_cast<sockaddr*>(&addr);
  socklen_t len = sizeof(addr);
  if ((peer ? getpeername(handle, p, &len) : getsockname(handle, p, &len)) != 0) return false;
  auto port = ntohs(addr.sin6_port);
  XSOCKADDR_IN guest{};
  guest.sin_family = XSocket::X_AF_INET;
  if (!peer && !port && IN6_IS_ADDR_UNSPECIFIED(&addr.sin6_addr)) {
    if (out) *out = guest;
    return true;
  }
  if (len != sizeof(addr) || !loop6::Matches(addr, port) ||
      (!tcp && port != (peer ? c.other_game() : c.game())) ||
      (tcp && peer && !ServicePort(port - c.service(0)))) {
    loop6::Reject();
    return false;
  }
  guest.sin_addr = !peer ? c.local() : (tcp ? loop6::Token(0) : c.peer());
  guest.sin_port = tcp ? port - (peer ? c.service(0) : 0) : loop6::kGame;
  if (out) *out = guest;
  return true;
}

// Waits until the socket is readable. Returns >0 readable, 0 timeout, <0 error.
int WaitReadable(uint64_t handle, uint32_t timeout_ms) {
  fd_set readfds;
  FD_ZERO(&readfds);
#if REX_PLATFORM_WIN32
  FD_SET(static_cast<SOCKET>(handle), &readfds);
  int nfds = 0;
#else
  FD_SET(static_cast<int>(handle), &readfds);
  int nfds = static_cast<int>(handle) + 1;
#endif
  timeval tv = {};
  tv.tv_sec = timeout_ms / 1000;
  tv.tv_usec = (timeout_ms % 1000) * 1000;
  return select(nfds, &readfds, nullptr, nullptr, &tv);
}

void SignalEvent(KernelState* kernel_state, uint32_t handle) {
  if (!handle) {
    return;
  }
  auto ev = kernel_state->object_table()->LookupObject<XEvent>(handle);
  if (ev) {
    ev->Set(0, false);
  }
}

void ResetEvent(KernelState* kernel_state, uint32_t handle) {
  if (!handle) {
    return;
  }
  auto ev = kernel_state->object_table()->LookupObject<XEvent>(handle);
  if (ev) {
    ev->Reset();
  }
}

#if !REX_PLATFORM_WIN32
uint32_t ToWsaError(int error) {
  switch (error) {
    case 0:
      return 0;
    case EMFILE:
      return 10024;
    case EWOULDBLOCK:
      return 10035;  // WSAEWOULDBLOCK
    case EINPROGRESS:
      return 10036;
    case EALREADY:
      return 10037;
    case ENOTSOCK:
      return 10038;
    case EMSGSIZE:
      return 10040;
    case EADDRINUSE:
      return 10048;
    case EADDRNOTAVAIL:
      return 10049;
    case ENETUNREACH:
      return 10051;
    case ECONNABORTED:
      return 10053;
    case ECONNRESET:
      return 10054;
    case EISCONN:
      return 10056;
    case ENOTCONN:
      return 10057;
    case ETIMEDOUT:
      return 10060;
    case ECONNREFUSED:
      return 10061;
    case EHOSTUNREACH:
      return 10065;
    case EINVAL:
      return 10022;
    default:
      return 10022;
  }
}
#endif
}  // namespace

uint32_t XSocket::LastError() {
#if REX_PLATFORM_WIN32
  return static_cast<uint32_t>(WSAGetLastError());
#else
  return ToWsaError(errno);
#endif
}

XSocket::XSocket(KernelState* kernel_state) : XObject(kernel_state, kObjectType) {}

XSocket::XSocket(KernelState* kernel_state, uint64_t native_handle)
    : XObject(kernel_state, kObjectType), native_handle_(native_handle) {}

XSocket::~XSocket() {
  Close();
}

X_STATUS XSocket::Initialize(AddressFamily af, Type type, Protocol proto) {
  af_ = af;
  type_ = type;
  proto_ = proto;
  vdp_ = false;

  if (!type) {
    type_ = (proto == X_IPPROTO_TCP) ? X_SOCK_STREAM : X_SOCK_DGRAM;
  }
  if (!proto) {
    proto_ = (type_ == X_SOCK_STREAM) ? X_IPPROTO_TCP : X_IPPROTO_UDP;
  } else if (proto == X_IPPROTO_VDP) {
    // VDP is a layer on top of UDP.
    proto_ = X_IPPROTO_UDP;
    vdp_ = true;
  }

  if (loop6::Settings().enabled) {
    if (af != X_AF_INET || !((type_ == X_SOCK_DGRAM && proto_ == X_IPPROTO_UDP) ||
                            (type_ == X_SOCK_STREAM && proto_ == X_IPPROTO_TCP))) {
      loop6::Reject();
      return X_STATUS_UNSUCCESSFUL;
    }
    native_handle_ = loop6::Open(type_, proto_);
  } else {
    native_handle_ = socket(af, type_, proto_);
  }
  if (native_handle_ == uint64_t(-1)) {
    return X_STATUS_UNSUCCESSFUL;
  }

#if REX_PLATFORM_WIN32
  if (type_ == X_SOCK_DGRAM) {
    // Late ICMP errors from a departed peer must not abort a pending receive.
    constexpr DWORD kUdpConnReset = _WSAIOW(IOC_VENDOR, 12);
    BOOL report_icmp = FALSE;
    DWORD bytes = 0;
    WSAIoctl(native_handle_, kUdpConnReset, &report_icmp, sizeof(report_icmp), nullptr, 0,
             &bytes, nullptr, nullptr);
  }
#endif
  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::Close() {
  std::unique_lock lock(io_mutex_);
  closing_ = true;
  io_done_.wait(lock, [this] { return pending_receives_ == 0; });
  if (native_handle_ == uint64_t(-1)) {
    return X_STATUS_SUCCESS;
  }

  int ret = rex::net::socket_close(native_handle_);
  native_handle_ = uint64_t(-1);
  if (ret != 0) {
    return X_STATUS_UNSUCCESSFUL;
  }

  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::SetOption(uint32_t level, uint32_t optname, void* optval_ptr, uint32_t optlen) {
  // A guest may not turn off V6ONLY on the host socket.
  if (loop6::Settings().enabled && level == IPPROTO_IPV6) {
    loop6::Reject();
    return X_STATUS_UNSUCCESSFUL;
  }
  // Xbox-specific SOL_SOCKET options (encryption, VDP voice, etc.) have no
  // host equivalent. Accept them.
  if (level == 0xFFFF && optname >= 0x5801 && optname <= 0x5810) {
    return X_STATUS_SUCCESS;
  }

  // Guest integers are big-endian.
  uint8_t value[16] = {};
  optlen = std::min<uint32_t>(optlen, sizeof(value));
  std::memcpy(value, optval_ptr, optlen);
  if (optlen == 4) {
    uint32_t v;
    std::memcpy(&v, value, 4);
    v = rex::byte_swap(v);
    std::memcpy(value, &v, 4);
  } else if (optlen == 2) {
    uint16_t v;
    std::memcpy(&v, value, 2);
    v = rex::byte_swap(v);
    std::memcpy(value, &v, 2);
  }

  // Guest level/option numbers match WinSock. Translate for POSIX hosts.
  int host_level = static_cast<int>(level);
  int host_opt = static_cast<int>(optname);
#if !REX_PLATFORM_WIN32
  if (level == 0xFFFF) {
    host_level = SOL_SOCKET;
    switch (optname) {
      case 0x0004:
        host_opt = SO_REUSEADDR;
        break;
      case 0x0020:
        host_opt = SO_BROADCAST;
        break;
      case 0x1001:
        host_opt = SO_SNDBUF;
        break;
      case 0x1002:
        host_opt = SO_RCVBUF;
        break;
      case 0x0080:
        host_opt = SO_LINGER;
        break;
      default:
        break;
    }
  }
#endif

  int ret = setsockopt(native_handle_, host_level, host_opt, reinterpret_cast<char*>(value),
                       static_cast<socklen_t>(optlen));
  if (ret < 0) {
    REXKRNL_WARN("XSocket::SetOption({:X}, {:X}) failed: {}", level, optname, LastError());
    return X_STATUS_UNSUCCESSFUL;
  }

  // SO_BROADCAST
  if (level == 0xFFFF && optname == 0x0020) {
    broadcast_socket_ = true;
  }

  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::GetOption(uint32_t level, uint32_t optname, void* optval_ptr, uint32_t* optlen) {
  uint8_t value[16] = {};
  socklen_t len = static_cast<socklen_t>(std::min<uint32_t>(*optlen, sizeof(value)));
#if !REX_PLATFORM_WIN32
  // A nonblocking WinSock connect is completed by select and SO_ERROR.
  bool socket_error = level == 0xFFFF && optname == 0x1007;
  if (socket_error) {
    level = SOL_SOCKET;
    optname = SO_ERROR;
  }
#endif
  int ret = getsockopt(native_handle_, level, optname, reinterpret_cast<char*>(value), &len);
  if (ret < 0) {
    return X_STATUS_UNSUCCESSFUL;
  }
  if (len == 4) {
    uint32_t v;
    std::memcpy(&v, value, 4);
#if !REX_PLATFORM_WIN32
    if (socket_error) v = ToWsaError(static_cast<int>(v));
#endif
    v = rex::byte_swap(v);
    std::memcpy(value, &v, 4);
  } else if (len == 2) {
    uint16_t v;
    std::memcpy(&v, value, 2);
    v = rex::byte_swap(v);
    std::memcpy(value, &v, 2);
  }
  std::memcpy(optval_ptr, value, len);
  *optlen = static_cast<uint32_t>(len);
  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::IOControl(uint32_t cmd, uint8_t* arg_ptr) {
  // Guest passes WinSock ioctl numbers and a big-endian u_long.
#if !REX_PLATFORM_WIN32
  if (cmd == 0x8004667e) cmd = FIONBIO;
  if (cmd == 0x4004667f) cmd = FIONREAD;
#endif
  uint32_t arg;
  std::memcpy(&arg, arg_ptr, sizeof(arg));
  arg = rex::byte_swap(arg);
  int ret = rex::net::socket_ioctl(native_handle_, cmd, reinterpret_cast<uint8_t*>(&arg));
  if (ret < 0) {
    return X_STATUS_UNSUCCESSFUL;
  }
  arg = rex::byte_swap(arg);
  std::memcpy(arg_ptr, &arg, sizeof(arg));
  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::Connect(const XSOCKADDR_IN* name, int name_len) {
  Destination addr{};
  if (loop6::Settings().enabled) {
    if (name_len < int(sizeof(*name)) ||
        !LoopDestination(name, proto_ == X_IPPROTO_TCP, &addr)) {
      loop6::Reject();
      return X_STATUS_UNSUCCESSFUL;
    }
    if (!bound_) {
      XSOCKADDR_IN local{};
      local.sin_family = X_AF_INET;
      if (Bind(&local, sizeof(local)) != X_STATUS_SUCCESS) return X_STATUS_UNSUCCESSFUL;
    }
  } else {
    addr.Set(ToHost(name));
  }
  int ret = connect(native_handle_, addr.get(), addr.len);
  if (ret < 0) {
    return X_STATUS_UNSUCCESSFUL;
  }
  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::Bind(const XSOCKADDR_IN* name, int name_len) {
  const auto& config = loop6::Settings();
  if (config.enabled) {
    bool tcp = proto_ == X_IPPROTO_TCP;
    if (!name || name_len < int(sizeof(*name)) || name->sin_family != X_AF_INET ||
        (name->sin_addr && name->sin_addr != config.local()) ||
        (name->sin_port && (tcp || name->sin_port != loop6::kGame))) {
      loop6::Reject();
      return X_STATUS_UNSUCCESSFUL;
    }
    auto local = loop6::Endpoint(tcp ? 0 : config.game());
    if (bind(native_handle_, reinterpret_cast<sockaddr*>(&local), sizeof(local)) != 0)
      return X_STATUS_UNSUCCESSFUL;
    XSOCKADDR_IN actual{};
    if (!GetSockName(&actual)) return X_STATUS_UNSUCCESSFUL;
    bound_ = true;
    bound_port_ = actual.sin_port;
    return X_STATUS_SUCCESS;
  }
  sockaddr_in addr = ToHost(name);
  int ret = bind(native_handle_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr));
  if (ret < 0) {
    REXKRNL_WARN("XSocket::Bind({:08X}:{}) failed: {}", ntohl(addr.sin_addr.s_addr),
                 ntohs(addr.sin_port), LastError());
    return X_STATUS_UNSUCCESSFUL;
  }

  bound_ = true;
  XSOCKADDR_IN actual = {};
  if (GetSockName(&actual)) {
    bound_port_ = actual.sin_port;
  } else {
    bound_port_ = name->sin_port;
  }

  return X_STATUS_SUCCESS;
}

X_STATUS XSocket::Listen(int backlog) {
  if (loop6::Settings().enabled) {
    loop6::Reject();
    return X_STATUS_UNSUCCESSFUL;
  }
  int ret = listen(native_handle_, backlog);
  if (ret < 0) {
    return X_STATUS_UNSUCCESSFUL;
  }

  return X_STATUS_SUCCESS;
}

object_ref<XSocket> XSocket::Accept(XSOCKADDR_IN* name, uint32_t* name_len) {
  sockaddr_in addr = {};
  socklen_t addr_len = sizeof(addr);
  auto ret = accept(native_handle_, reinterpret_cast<sockaddr*>(&addr), &addr_len);
  if (static_cast<uint64_t>(ret) == uint64_t(-1)) {
    return nullptr;
  }

  if (name) {
    ToGuest(addr, name);
  }
  if (name_len) {
    *name_len = sizeof(XSOCKADDR_IN);
  }

  auto socket = object_ref<XSocket>(new XSocket(kernel_state_, static_cast<uint64_t>(ret)));
  socket->af_ = af_;
  socket->type_ = type_;
  socket->proto_ = proto_;
  socket->vdp_ = vdp_;
  socket->bound_ = true;
  socket->bound_port_ = bound_port_;

  return socket;
}

int XSocket::Shutdown(int how) {
  return shutdown(native_handle_, how);
}

bool XSocket::GetSockName(XSOCKADDR_IN* name) {
  if (loop6::Settings().enabled) return LoopName(native_handle_, proto_ == X_IPPROTO_TCP, false, name);
  sockaddr_in addr = {};
  socklen_t len = sizeof(addr);
  if (getsockname(native_handle_, reinterpret_cast<sockaddr*>(&addr), &len) != 0) {
    return false;
  }
  ToGuest(addr, name);
  return true;
}

bool XSocket::GetPeerName(XSOCKADDR_IN* name) {
  if (loop6::Settings().enabled) return LoopName(native_handle_, proto_ == X_IPPROTO_TCP, true, name);
  sockaddr_in addr = {};
  socklen_t len = sizeof(addr);
  if (getpeername(native_handle_, reinterpret_cast<sockaddr*>(&addr), &len) != 0) {
    return false;
  }
  ToGuest(addr, name);
  return true;
}

namespace {
// net_dump_vdp: "vdp > 127.0.0.2:1000 24 B: 00 14 ..." (first 160 bytes).
void DumpVdp(const char* dir, const sockaddr_in& peer, const uint8_t* buf, int len) {
  if (len < 0 || !REXCVAR_GET(net_dump_vdp)) return;
  char ip[INET_ADDRSTRLEN] = {};
  inet_ntop(AF_INET, &peer.sin_addr, ip, sizeof(ip));
  std::string line = fmt::format("vdp {} {}:{} {} B:", dir, ip, ntohs(peer.sin_port), len);
  for (int i = 0; i < std::min(len, 160); i++) line += fmt::format(" {:02X}", buf[i]);
  if (len > 160) line += " ...";
  rex::kernel::xam::live::NetLogLine(line);
}

void CountSend(XSocket::Traffic& t, int ret, const sockaddr_in* to) {
  if (ret < 0) {
    t.send_errors++;
    return;
  }
  t.sent_packets++;
  t.sent_bytes += static_cast<uint64_t>(ret);
  if (to) {
    t.last_to_ip = to->sin_addr.s_addr;
    t.last_to_port = ntohs(to->sin_port);
  }
}

void CountRecv(XSocket::Traffic& t, int ret, const sockaddr_in* from) {
  if (ret < 0) {
    // WSAEWOULDBLOCK on a non-blocking socket is not an error.
    if (XSocket::LastError() != 10035) t.recv_errors++;
    return;
  }
  t.recv_packets++;
  t.recv_bytes += static_cast<uint64_t>(ret);
  if (from) {
    t.last_from_ip = from->sin_addr.s_addr;
    t.last_from_port = ntohs(from->sin_port);
  }
}
}  // namespace

int XSocket::Recv(uint8_t* buf, uint32_t buf_len, uint32_t flags) {
  if (loop6::Settings().enabled && type_ == X_SOCK_DGRAM)
    return RecvFrom(buf, buf_len, flags, nullptr, nullptr);
  int ret = recv(native_handle_, reinterpret_cast<char*>(buf), buf_len, flags);
  CountRecv(traffic_, ret, nullptr);
  return ret;
}

int XSocket::Send(const uint8_t* buf, uint32_t buf_len, uint32_t flags) {
#ifdef MSG_NOSIGNAL
  // Report errors through the guest socket API after a service disconnect.
  if (loop6::Settings().enabled && proto_ == X_IPPROTO_TCP) flags |= MSG_NOSIGNAL;
#endif
  int ret = send(native_handle_, reinterpret_cast<const char*>(buf), buf_len, flags);
  CountSend(traffic_, ret, nullptr);
  return ret;
}

int XSocket::RecvFrom(uint8_t* buf, uint32_t buf_len, uint32_t flags, XSOCKADDR_IN* from,
                      uint32_t* from_len) {
  sockaddr_in addr = {};
  const auto& config = loop6::Settings();
  int ret;
  if (config.enabled) {
    if (proto_ == X_IPPROTO_TCP) {
      // Datagram callers sometimes use recvfrom on a connected stream.
      if (from && !GetPeerName(from)) return -1;
      ret = Recv(buf, buf_len, flags);
      if (ret >= 0 && from_len) *from_len = sizeof(XSOCKADDR_IN);
      return ret;
    }
    sockaddr_in6 src{};
    socklen_t len = sizeof(src);
#if REX_PLATFORM_WIN32
    // WinSock may reject recvfrom on a connected datagram socket. Its
    // connection already fixes the source, so use recv for that case.
    if (getpeername(native_handle_, reinterpret_cast<sockaddr*>(&src), &len) == 0) {
      ret = recv(native_handle_, reinterpret_cast<char*>(buf), buf_len, flags);
    } else {
      len = sizeof(src);
      ret = recvfrom(native_handle_, reinterpret_cast<char*>(buf), buf_len, flags,
                     reinterpret_cast<sockaddr*>(&src), &len);
    }
#else
    ret = recvfrom(native_handle_, reinterpret_cast<char*>(buf), buf_len, flags,
                   reinterpret_cast<sockaddr*>(&src), &len);
#endif
    if (ret >= 0) {
      if (len != sizeof(src) || !loop6::Matches(src, config.other_game()))
        ret = loop6::Reject();
      addr.sin_family = AF_INET;
      addr.sin_addr.s_addr = config.peer();
      addr.sin_port = htons(loop6::kGame);
    }
  } else {
    socklen_t addr_len = sizeof(addr);
    ret = recvfrom(native_handle_, reinterpret_cast<char*>(buf), buf_len, flags,
                   reinterpret_cast<sockaddr*>(&addr), &addr_len);
  }
  CountRecv(traffic_, ret, proto_ == X_IPPROTO_TCP ? nullptr : &addr);
  if (vdp_) DumpVdp("<", addr, buf, ret);
  if (ret >= 0) {
    if (proto_ == X_IPPROTO_TCP) {
      socklen_t peer_len = sizeof(addr);
      getpeername(native_handle_, reinterpret_cast<sockaddr*>(&addr), &peer_len);
    }
    ToGuest(addr, from);
    if (from_len) {
      *from_len = sizeof(XSOCKADDR_IN);
    }
  }
  return ret;
}

int XSocket::SendTo(const uint8_t* buf, uint32_t buf_len, uint32_t flags,
                    const XSOCKADDR_IN* to) {
  if (!to) {
    return Send(buf, buf_len, flags);
  }
  sockaddr_in addr = ToHost(to);
  Destination target{};
  if (loop6::Settings().enabled) {
    // TCP data uses the existing stream only. Never reinterpret a stream
    // send as a datagram to an arbitrary address.
    if (proto_ == X_IPPROTO_TCP || !bound_ || !LoopDestination(to, false, &target)) {
      CountSend(traffic_, -1, nullptr);
      return loop6::Reject();
    }
  } else {
    target.Set(addr);
  }
  if (vdp_) DumpVdp(">", addr, buf, int(buf_len));
  if (int delay = g_delayed_sender.Delay(); delay > 0) {
    g_delayed_sender.Send(uint64_t(native_handle_), buf, buf_len, int(flags), target, delay);
    CountSend(traffic_, int(buf_len), &addr);
    return int(buf_len);
  }
  int ret = sendto(native_handle_, reinterpret_cast<const char*>(buf), buf_len, flags,
                   target.get(), target.len);
  CountSend(traffic_, ret, &addr);
  return ret;
}

int XSocket::ReceiveInto(uint32_t buffers_ptr, uint32_t num_buffers, uint32_t from_ptr,
                         uint32_t fromlen_ptr) {
  auto memory = kernel_state_->memory();
  auto buffers = memory->TranslateVirtual<XWSABUF*>(buffers_ptr);

  uint32_t total = 0;
  for (uint32_t i = 0; i < num_buffers; i++) {
    total += buffers[i].len;
  }

  std::vector<uint8_t> temp(std::max<uint32_t>(total, 1));
  XSOCKADDR_IN from = {};
  int ret = RecvFrom(temp.data(), total, 0, &from, nullptr);
  if (ret < 0) {
    return ret;
  }

  uint32_t offset = 0;
  for (uint32_t i = 0; i < num_buffers && offset < static_cast<uint32_t>(ret); i++) {
    uint32_t chunk = std::min<uint32_t>(buffers[i].len, static_cast<uint32_t>(ret) - offset);
    std::memcpy(memory->TranslateVirtual(buffers[i].buf_ptr), temp.data() + offset, chunk);
    offset += chunk;
  }

  if (from_ptr) {
    *memory->TranslateVirtual<XSOCKADDR_IN*>(from_ptr) = from;
  }
  if (fromlen_ptr) {
    *memory->TranslateVirtual<rex::be<uint32_t>*>(fromlen_ptr) = sizeof(XSOCKADDR_IN);
  }
  return ret;
}

int XSocket::WSARecvFrom(uint32_t buffers_ptr, uint32_t num_buffers, uint32_t bytes_ptr,
                         uint32_t flags_ptr, uint32_t from_ptr, uint32_t fromlen_ptr,
                         uint32_t overlapped_ptr) {
  auto memory = kernel_state_->memory();
  auto overlapped =
      overlapped_ptr ? memory->TranslateVirtual<XWSAOVERLAPPED*>(overlapped_ptr) : nullptr;

  std::unique_lock lock(io_mutex_);
  if (closing_ || canceling_) {
    XThread::SetLastError(kWsaOperationAborted);
    return -1;
  }

  // Immediate completion when data is already waiting (or for blocking,
  // non-overlapped calls).
  if (!overlapped || WaitReadable(native_handle_, 0) > 0) {
    int ret = ReceiveInto(buffers_ptr, num_buffers, from_ptr, fromlen_ptr);
    if (ret < 0) {
      uint32_t error = LastError();
      XThread::SetLastError(error);
      if (overlapped) {
        overlapped->internal = error;
      }
      return -1;
    }
    if (bytes_ptr) {
      *memory->TranslateVirtual<rex::be<uint32_t>*>(bytes_ptr) = static_cast<uint32_t>(ret);
    }
    if (flags_ptr) {
      *memory->TranslateVirtual<rex::be<uint32_t>*>(flags_ptr) = 0;
    }
    if (overlapped) {
      overlapped->internal = 0;
      overlapped->internal_high = static_cast<uint32_t>(ret);
      overlapped->offset = 0;
      SignalEvent(kernel_state_, overlapped->event_handle);
    }
    return 0;
  }

  // Deferred completion.
  overlapped->internal = kStatusPending;
  overlapped->internal_high = 0;
  ResetEvent(kernel_state_, overlapped->event_handle);

  ++pending_receives_;
  Retain();
  std::thread(&XSocket::PendingReceiveWorker, this, buffers_ptr, num_buffers, from_ptr,
              fromlen_ptr, overlapped_ptr)
      .detach();

  XThread::SetLastError(kWsaIoPending);
  return -1;
}

void XSocket::PendingReceiveWorker(uint32_t buffers_ptr, uint32_t num_buffers, uint32_t from_ptr,
                                   uint32_t fromlen_ptr, uint32_t overlapped_ptr) {
  auto memory = kernel_state_->memory();
  auto overlapped = memory->TranslateVirtual<XWSAOVERLAPPED*>(overlapped_ptr);

  std::unique_lock lock(io_mutex_);
  while (true) {
    if (closing_ || canceling_) {
      overlapped->internal = kWsaOperationAborted;
      break;
    }
    if (WaitReadable(native_handle_, 0) > 0) {
      int ret = ReceiveInto(buffers_ptr, num_buffers, from_ptr, fromlen_ptr);
      if (ret >= 0) {
        overlapped->internal_high = static_cast<uint32_t>(ret);
        overlapped->offset = 0;
        overlapped->internal = 0;
        break;
      }
      uint32_t error = LastError();
      if (error != 10035) {
        overlapped->internal = error;
        break;
      }
    }
    lock.unlock();
    int ready = WaitReadable(native_handle_, 100);
    uint32_t error = ready < 0 ? LastError() : 0;
    lock.lock();
    if (error && !closing_ && !canceling_) {
      overlapped->internal = error;
      break;
    }
  }

  SignalEvent(kernel_state_, overlapped->event_handle);
  --pending_receives_;
  io_done_.notify_all();
  lock.unlock();
  Release();
}

bool XSocket::WSAGetOverlappedResult(uint32_t overlapped_ptr, uint32_t bytes_ptr, bool wait,
                                     uint32_t flags_ptr) {
  auto memory = kernel_state_->memory();
  auto overlapped = memory->TranslateVirtual<XWSAOVERLAPPED*>(overlapped_ptr);

  std::unique_lock lock(io_mutex_);
  if (wait) {
    io_done_.wait(lock, [&] { return overlapped->internal != kStatusPending; });
  }

  uint32_t status = overlapped->internal;
  if (status == kStatusPending) {
    XThread::SetLastError(kWsaIoIncomplete);
    return false;
  }
  if (bytes_ptr) {
    *memory->TranslateVirtual<rex::be<uint32_t>*>(bytes_ptr) =
        static_cast<uint32_t>(overlapped->internal_high);
  }
  if (flags_ptr) {
    *memory->TranslateVirtual<rex::be<uint32_t>*>(flags_ptr) =
        static_cast<uint32_t>(overlapped->offset);
  }
  if (status != 0) {
    XThread::SetLastError(status);
    return false;
  }
  return true;
}

void XSocket::CancelOverlapped() {
  std::unique_lock lock(io_mutex_);
  ++canceling_;
  io_done_.wait(lock, [this] { return pending_receives_ == 0; });
  --canceling_;
}

}  // namespace rex::system
