# Linux co-op component build

From the repository root, use CMake 3.25+, a C++23 compiler, Ninja, pthreads,
OpenSSL development headers 3.0+ and Python 3. Java 17+ with the source
launcher, compiler module and SunEC adds the independent P-256 test.

```sh
cmake -S aot -B out/lan -G Ninja -DAO2_HEADLESS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build out/lan -j2
ctest --test-dir out/lan -V
```

This opt-in path exits before SDK discovery. CTest only uses loopback.
The router fixture needs free TCP 18480, 18485 and 13505 on 127.0.0.2
and 127.0.0.3. The server also binds UDP 18490 on 127.0.0.2. Do not start
the separate ao2_lobby_server alongside the tests. That executable retains
the original all-interface defaults and is unnecessary for the tests.

* **lan_router** uses real EA server and router code for a login, create,
  list and two entries with synthetic XUIDs. It tests both a TCP route and
  the in-process host route. The fixture starts the listeners directly.
  The SDK cvar path, UI visibility override and HTTP tunnel stay out.
* **udp_side_channel** binds the real co-op link to an ephemeral loopback
  port. A synthetic wire peer replaces VDP peer selection. It checks settings,
  RTT, delay proposals, packet size, ordering, concurrent pumping and rematch.
* **worker_wait** checks only the bounded poll with an atomic work flag.
* **identity_roundtrip** and **identity_interop** generate temporary Linux
  keys under private test directories. The latter exchanges signatures with
  SunEC, imports a synthetic Windows-format ECS2 key and verifies key reload.
  No Windows CNG execution or game sign-in is implied.

## Intended LAN configuration once the game target works

Set both games to `ao2_net_mode = "lan"`, `ao2_invites = false`,
`ao2_quick_play = false`, `ao2_friends = ""` and `net_bind_ip = ""`.
Use the same build and distinct identity files. Leave Steamworks out.
Use a trusted private network and numeric LAN IPv4 addresses.

In settings/online.toml set `ao2_coop_server = true` on the host,
`ao2_coop_host = ""` and `ao2_lan_listen_ip` to its actual NIC address.
On the client set `ao2_coop_server = false` and `ao2_coop_host` to that
same address. If the address is omitted, the Linux LAN host requires exactly one eligible RFC 1918 IPv4 address. A specific listener prevents the server's TCP
wildcard bind from blocking the local lobby router. Binding to one NIC
can exclude broadcast discovery, so enter the host address directly.
The server must be reachable on TCP 18480, 18485 and 13505. Plan for
UDP 1000 (VDP), 1002 (side channel) and 36020 (SDK discovery) in both
directions. Linux may reserve ports below 1024. The tests never require
privileges. Real deployments need a port policy or explicit remapping at
both ends. Avoid running the game as root.

No game target, guest code, VDP traffic, XSession, real save or rendering
is exercised by this suite. The LAN settings are a future integration test.

## Real SDK object check

After configuring the 1406e1b SDK with this repository's SDK overlay,
run the following from the repository root. Supply the initialized SDK source
tree and its configured build directory. This uses the real hook definitions
and cvar headers, including code excluded from the standalone build.

```sh
CXX=clang++-19 aot/headless/compile_sdk.sh "$SDK" "$SDK_BUILD" out/objects
```

These objects are for interface verification only. Use CMake's actual target
flags, required guest objects and a consistent SDK revision for a game link.
