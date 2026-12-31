#include "ea_server.h"
#include "lobby_router.h"
#include <arpa/inet.h>
#include <cstdio>
#include <string_view>

// Real listeners and router, synthetic game supplied by router_test.py.
int main(int argc, char **argv)
{
  if (argc != 2)
    return 1;
  using namespace ao2::router;
  const auto local = inet_addr("127.0.0.3"), host = inet_addr("127.0.0.2");
  using ao2::ea::LanListener;
  if (LanListener("127.0.0.2", local, {}) != host ||
      LanListener("127.0.0.3", local, {}) || LanListener("garbage", local, {}) ||
      LanListener("0.0.0.0", local, {}) || LanListener("239.0.0.1", local, {}) ||
      LanListener("", local, {{"192.0.2.1","public"}}) ||
      LanListener("", local, {{"10.0.0.5","lan"},{"172.16.0.4","vpn"}}) ||
      LanListener("", local, {{"192.168.1.5","lan"}}) != inet_addr("192.168.1.5"))
    return 3;
  const auto kind = std::string_view(argv[1]) == "direct" ? Kind::kDirect : Kind::kOwn;
  if (!ao2::ea::StartServer(false, true, host) || !Start(local, {kind, host}))
    return 2;
  std::puts("ready");
  std::fflush(stdout);
  std::getchar();
}
