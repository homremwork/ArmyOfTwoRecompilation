// A synthetic UDP peer with its own wire encoder, no guest memory or XNet.
#include "coop_link.h"
#include "coop_session.h"

#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

using namespace std::chrono_literals;
namespace channel = ao2::coop::link;
#define CHECK(test) do { if (!(test)) throw std::runtime_error(#test); } while (false)

int main()
{
  constexpr uint32_t magic = 0x414f324c;
  int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, IPPROTO_UDP);
  CHECK(fd >= 0);
  timeval timeout{2, 0};
  CHECK(setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) == 0);
  sockaddr_in peer{}, host{};
  peer.sin_family = AF_INET;
  peer.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  CHECK(bind(fd, reinterpret_cast<sockaddr *>(&peer), sizeof(peer)) == 0);
  socklen_t len = sizeof(peer);
  CHECK(getsockname(fd, reinterpret_cast<sockaddr *>(&peer), &len) == 0);
  auto receive = [&] {
    std::vector<uint32_t> words(32);
    socklen_t n = sizeof(host);
    auto count = recvfrom(fd, words.data(), words.size() * 4, 0, reinterpret_cast<sockaddr *>(&host), &n);
    CHECK(count >= 16 && count % 4 == 0);
    words.resize(count / 4);
    for (auto &word : words)
      word = ntohl(word);
    CHECK(words[0] == magic);
    return words;
  };
  auto send = [&](std::vector<uint32_t> words) {
    for (auto &word : words)
      word = htonl(word);
    ssize_t n = words.size() * 4;
    CHECK(sendto(fd, words.data(), n, 0, reinterpret_cast<sockaddr *>(&host), sizeof(host)) == n);
  };

  channel::BeginSession();
  auto session = channel::SessionId();
  channel::BeginSession();
  CHECK(ao2::coop::network_session && session == channel::SessionId());
  channel::NoteGamePeer(peer.sin_addr.s_addr, ntohs(peer.sin_port));
  const channel::SimSettings local{true, 60, true};
  channel::SetLocalSettings(local);
  channel::ProposeExtraMs(18, 123);
  channel::SetLocalWaits(5);
  channel::Pump();
  const auto q = receive(), hello = receive(), config = receive();
  CHECK(q.size() == 10 && q[2] == 3 && q[4] && q[7] == 18 && q[8] == 123 && q[9] == 5);
  CHECK(hello.size() == 4 && hello[2] == 0 && hello[1] == q[1]);
  CHECK(config.size() == 6 && config[2] == 2 && config[4] == 3 && config[5] == 60);
  const uint32_t remote = q[1] ^ 0x100;
  send({magic, remote, 2});                 // truncated settings
  send({magic, remote, 2, 0, 0, 19});      // invalid simulation rate
  send({magic, q[1], 2, 0, 0, 60});        // our own sender ID
  send({magic, remote, 3, 0, 50, 0, 0, 0, 0, 7, 42}); // oversized Quality
  channel::Pump();
  channel::SimSettings partner;
  CHECK(!channel::PartnerSettings(&partner) && channel::PartnerSilentMs() == -1);

  std::this_thread::sleep_for(3ms); // stamps may have been rounded up by 1 ms
  send({magic, remote, 2, 0, 0, 30});
  send({magic, remote, 3, 0, 32, q[4], 0, 25, 130, 9});
  send({magic, remote, 3, 0, 31, 0, 0, 5, 120, 6}); // reordered
  send({magic, remote, 3, 0, 32, 0, 0, 7, 129, 8}); // duplicate
  send({magic, remote, 1, 1});
  send({magic, remote, 1, 1});
  {
    std::jthread a(channel::Pump);
    std::jthread b(channel::Pump);
  }
  CHECK(channel::PartnerSettings(&partner) && partner.sim_hz == 30 && partner.sender_id == remote);
  CHECK(channel::SettingsAreMine(local, partner));
  CHECK(!channel::SettingsAreMine(partner, local));
  CHECK(channel::PartnerWaits() == 9 && channel::PartnerSilentMs() >= 0 && channel::PingMs() >= 0);
  int32_t extra;
  uint32_t frame;
  CHECK(channel::PartnerExtraMs(&extra, &frame) && extra == 25 && frame == 130);
  CHECK(channel::TakeRemoteSkipMovie() && !channel::TakeRemoteSkipMovie());

  send({magic, remote, 4, 0});
  channel::Pump();
  CHECK(channel::PartnerSaidBye());
  channel::EndSession(true);
  CHECK(!ao2::coop::network_session);
  // A slow CI run may send fresh quality or hello packets before the three byes.
  for (int byes = 0; byes < 3; )
    byes += receive()[2] == 4;
  send({magic, remote, 1, 2}); // stale packet waiting at rematch
  channel::BeginSession();
  CHECK(channel::SessionId() == session + 1 && !channel::GamePeer());
  channel::NoteGamePeer(peer.sin_addr.s_addr, ntohs(peer.sin_port));
  channel::Pump();
  CHECK(!channel::PartnerSaidBye() && !channel::PartnerSettings(&partner));
  CHECK(!channel::TakeRemoteSkipMovie() && !channel::PartnerExtraMs(&extra, &frame));
  channel::EndSession(false);
  close(fd);
  std::cout << "AO2L wire sizes, settings, quality/RTT, concurrent Pump, skip, bye and rematch passed\n";
}
