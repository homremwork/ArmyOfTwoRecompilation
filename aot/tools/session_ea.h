#pragma once
// Test-only EA client for the SDK probe. It exercises the existing messages
// from headless/router_test.py with the SDK's own XUID, XNADDR and session.
#include <arpa/inet.h>
#include <poll.h>
#include <rex/runtime.h>
#include <rex/system/xsocket.h>
#include "xlive_net.h"
#include <array>
#include <cstring>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>

namespace session_ea {
using namespace rex::kernel::xam::live;
using rex::system::XSocket;
using rex::system::XSOCKADDR_IN;
using Fields = std::map<std::string, std::string>;

inline void check(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}

// XNADDR is always 36 bytes, so all groups are complete (no padding).
inline std::string encode(const XNADDR& addr) {
  constexpr char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  static_assert(sizeof(addr) == 36);
  const auto* p = reinterpret_cast<const uint8_t*>(&addr);
  std::string result;
  for (size_t i = 0; i < sizeof(addr); i += 3) {
    uint32_t v = uint32_t(p[i]) << 16 | uint32_t(p[i + 1]) << 8 | p[i + 2];
    for (int shift : {18, 12, 6, 0}) result += alphabet[(v >> shift) & 63];
  }
  return result;
}

class Channel {
 public:
  Channel(rex::Runtime& runtime, uint16_t port)
      : socket_(new XSocket(runtime.kernel_state())) {
    bool ok = socket_->Initialize(XSocket::X_AF_INET, XSocket::X_SOCK_STREAM, XSocket::X_IPPROTO_TCP) == 0;
    XSOCKADDR_IN service{}, actual{};
    service.sin_family = XSocket::X_AF_INET;
    service.sin_addr = inet_addr("192.0.2.1");
    service.sin_port = port;
    if (!ok || socket_->Connect(&service, sizeof(service)) != 0 ||
        !socket_->GetPeerName(&actual) || actual.sin_port != port ||
        actual.sin_addr != service.sin_addr || !socket_->GetSockName(&actual) ||
        actual.sin_addr != LocalIp() || !actual.sin_port) {
      socket_->ReleaseHandle();
      throw std::runtime_error("SDK EA connection failed on guest port " + std::to_string(port));
    }
  }
  Channel(const Channel&) = delete;
  ~Channel() {
    socket_->Close();
    socket_->ReleaseHandle();
  }

  Fields receive(const std::string& tag) {
    std::array<uint32_t, 3> header{};
    transfer(header.data(), sizeof(header), false);
    auto length = ntohl(header[2]);
    check(tag.size() == 4 && !std::memcmp(header.data(), tag.data(), 4) &&
          (tag[0] >= 'a' || header[1] == 0) && length > sizeof(header) && length <= 65536,
          "unexpected EA header");
    std::string body(length - sizeof(header), '\0');
    transfer(body.data(), body.size(), false);
    check(body.back() == '\0', "EA packet terminator");
    body.pop_back();
    std::istringstream input(body);
    Fields fields;
    for (std::string line; std::getline(input, line);) {
      size_t split = line.find('=');
      check(split != std::string::npos, "bad EA field");
      fields[line.substr(0, split)] = line.substr(split + 1);
    }
    return fields;
  }

  Fields call(const std::string& tag, std::string body) {
    check(tag.size() == 4, "bad EA tag");
    body += '\n';
    body += '\0';
    std::array<uint32_t, 3> header{};
    std::memcpy(header.data(), tag.data(), 4);
    header[1] = htonl(tag[0] >= 'a' ? 0xC0000001u : 0x40000000u);
    header[2] = htonl(static_cast<uint32_t>(sizeof(header) + body.size()));
    transfer(header.data(), sizeof(header), true);
    transfer(body.data(), body.size(), true);
    return receive(tag);
  }

 private:
  void transfer(void* data, size_t remaining, bool send) {
    auto* p = static_cast<uint8_t*>(data);
    while (remaining) {
      pollfd fd{int(socket_->native_handle()), short(send ? POLLOUT : POLLIN), 0};
      check(poll(&fd, 1, 6000) == 1, "EA timeout");
      int n = send ? socket_->Send(p, remaining, MSG_NOSIGNAL) : socket_->Recv(p, remaining, 0);
      check(n > 0, "EA stream closed");
      remaining -= n;
      p += n;
    }
  }
  rex::system::object_ref<XSocket> socket_;
};

class Client {
 public:
  Client(rex::Runtime& runtime, uint64_t session)
      : fesl_(runtime, 18480), messenger_(runtime, 13505), theater_(runtime, 18485),
        session_(std::to_string(session)) {
    XNADDR local{};
    FillLocalXnAddr(&local);
    local_ = encode(local);
    auto hello = fesl_.call("fsys", "TXN=Hello");
    check(hello.at("theaterIp") == "192.0.2.1" && hello.at("messengerIp") == "192.0.2.1" &&
          hello.at("theaterPort") == "18485" && hello.at("messengerPort") == "13505" &&
          fesl_.receive("fsys").at("TXN") == "MemCheck", "EA service advertisement");
    auto xuid = LocalXuid(0);
    auto uid = std::to_string(xuid & 0x7fffffffu);
    std::string name = "probe-" + uid;
    auto login = fesl_.call("acct", "TXN=XBL360Login\ngamertag=" + name +
                                   "\nxuid=" + std::to_string(xuid));
    check(login.at("userId") == uid, "FESL UID");
    check(messenger_.call("AUTH", "ID=" + uid).at("ID") == uid, "Messenger identity");
    theater_.call("CONN", "TID=1\nPROT=2");
    check(theater_.call("USER", "TID=2\nLKEY=" + login.at("lkey")).at("NAME") == name,
          "Theater identity");
  }

  void create() {
    gid_ = theater_.call("CGAM", "PORT=1000\nXB360SESS=" + session_ +
                         "\nTYPE=G\nB-U-Mode=0\nB-U-Private=0\nMAX-PLAYERS=2").at("GID");
    enter();
    auto pid = approve(LocalXuid(0), "192.0.2.1", local_);
    check(joined(local_, LocalXuid(0)) == pid, "host PID");
  }

  uint64_t accept(uint64_t expected) {
    XNADDR peer{};
    check(LookupPeer(inet_addr("192.0.2.2"), &peer), "XAM did not register the partner");
    approve(expected, "192.0.2.2", encode(peer));
    return admitted_;
  }

  void join(uint64_t host, const XNADDR& address) {
    auto list = theater_.call("GLST", "TYPE=G\nFILTER-NOT-PRIVATE=1\nFILTER-ATTR-U-Mode=0");
    check(list.at("NUM-GAMES") == "1", "EA game listing");
    auto game = theater_.receive("GDAT");
    check(game.at("XB360SESS") == session_, "EA listing differs from XAM session");
    gid_ = game.at("GID");
    enter();
    joined(encode(address), host);
  }

 private:
  void enter() {
    auto reply = theater_.call("EGAM", "GID=" + gid_ + "\nPORT=1000\nR-XNADDR=" + local_);
    check(reply.at("GID") == gid_, "wrong EA game");
  }

  std::string approve(uint64_t xuid, const std::string& address, const std::string& xnaddr) {
    auto req = theater_.receive("EGRQ");
    check(req.at("UID") == std::to_string(xuid & 0x7fffffffu) &&
          req.at("XUID") == std::to_string(xuid) && req.at("GID") == gid_ &&
          req.at("IP") == address && req.at("INT-IP") == address && req.at("PORT") == "1000" &&
          req.at("R-XNADDR") == xnaddr, "EA admission differs from XAM identity");
    admitted_ = std::stoull(req.at("XUID"));
    theater_.call("EGRS", "GID=" + gid_ + "\nPID=" + req.at("PID") + "\nALLOWED=1\nREASON=0");
    return req.at("PID");
  }

  std::string joined(const std::string& hostAddr, uint64_t host) {
    auto reply = theater_.receive("EGEG");
    check(reply.at("GID") == gid_ && reply.at("XB360SESS") == session_ &&
          reply.at("HUID") == std::to_string(host & 0x7fffffffu) &&
          reply.at("I") == "192.0.2.1" && reply.at("INT-IP") == "192.0.2.1" &&
          reply.at("P") == "1000" && reply.at("XNADDR") == hostAddr,
          "EA host differs from XAM advertisement");
    return reply.at("PID");
  }

  Channel fesl_, messenger_, theater_;
  std::string session_, gid_, local_;
  uint64_t admitted_ = 0;
};
}  // namespace session_ea
