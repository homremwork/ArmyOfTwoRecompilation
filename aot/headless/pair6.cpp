// Long-lived process fixture. The test driver issues lifecycle events
// normally supplied by the title. No synthesized guest functions or data.
#ifdef _WIN32
#include <winsock2.h>
#endif
#include "coop_link.h"
#include "coop_profile.h"
#include "direct6.h"
#include <chrono>
#include <iostream>
#include <thread>

int main(int argc, char **argv) try
{
  if (argc != 3) return 2;
#ifdef _WIN32
  // The game normally initializes Winsock in ea::Start before admission.
  WSADATA data{};
  if (WSAStartup(MAKEWORD(2, 2), &data) != 0)
    throw std::runtime_error("Winsock startup failed");
  struct Cleanup { ~Cleanup() { WSACleanup(); } } cleanup;
#endif
  bool host = std::string_view(argv[1]) == "host";
  auto config = ao2::diagnostics::Resolve(argv[2], [&](auto &k) {
    return std::string(k.trace && std::string_view(argv[2]) == "trace" ? k.trace : k.play);
  });
  ao2::direct6::Admit(host, host ? 0x9000000001010ull : 0x9000000002020ull,
                      host ? "trial-host" : "trial-partner", config.bytes);
  namespace link = ao2::coop::link;
  // Each player's game thread normally services AO2L continuously.
  // Keep pumping during the partner's independent test commands, too.
  std::jthread pump([](std::stop_token stop) {
    while (!stop.stop_requested())
    {
      link::Pump();
      std::this_thread::sleep_for(std::chrono::milliseconds(4));
    }
  });
  std::cout << "ready" << std::endl;
  for (std::string action; std::getline(std::cin, action);)
  {
    if (action == "begin")
    {
      link::BeginSession();
      link::Pump();
    }
    else if (action == "end") link::EndSession(true);
    else if (action == "skip") link::SendSkipMovie();
    else if (action == "settings" || action == "skipped" || action == "bye")
    {
      auto until = std::chrono::steady_clock::now() + std::chrono::seconds(4);
      while (true)
      {
        link::Pump();
        link::SimSettings other;
        if (action == "settings" && link::PartnerSettings(&other) && other.decouple &&
            other.sim_hz == 30 && other.server != host && link::GamePeer()) break;
        if (action == "skipped" && link::TakeRemoteSkipMovie()) break;
        if (action == "bye" && link::PartnerSaidBye()) break;
        if (std::chrono::steady_clock::now() > until) throw std::runtime_error(action);
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
      }
    }
    else return 2;
    std::cout << action << std::endl;
  }
  return 0;
}
catch (const std::exception &error)
{
  std::cerr << error.what() << '\n';
  return 1;
}
