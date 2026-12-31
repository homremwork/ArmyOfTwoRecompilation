# SDK loopback session probe

Apply the SDK overlay including `src/loop6.h` and configure the native Linux build. With the runtime, probe and their dependencies on the normal build paths, run from the project root

```bash
cmake --build ../b-xenos --target ao2_session_probe
python3 aot/tools/session_loop6.py ../b-xenos/ao2_session_probe --tcp-echo
python3 aot/tools/session_pair.py ../b-xenos/ao2_session_probe
```

The first command after the build runs the native IPv6 pair including six TCP echo checks. Omit `--tcp-echo` to test only discovery, synthetic membership and VDP. The last line checks the original IPv4 path. Use `--repeat 3` on the IPv6 driver for repeated runs.

With the paired direct6 helpers and the corresponding EA server already running, use

```bash
python3 aot/tools/session_loop6.py ../b-xenos/ao2_session_probe --bridge --ea
```

Do not run the echo listeners alongside the EA server. Both use the same local ports. Each probe receives one end of an inherited Unix stream socketpair. The stream compares phase, session ID and XUID, allowing each Linux process to use an independent temporary working directory. XAM search results, game addresses, EA messages and synthetic game packets all use IPv6. No game module is loaded.

## SDK contract

Set `net_loop6_role` to `host` (slot 0) or `partner` (slot 1) before first use of XAM networking or XSocket. Empty role and `net_loop6_bridge=false` preserve IPv4. Settings are frozen on first use. Incorrect role or port configurations fail closed. The SDK opens IPv6-only sockets and uses `::1` exclusively in either loop mode. Only a local helper talks to another machine. The loopback sockets themselves have no authentication. Run on a trusted host.

The 16-byte guest sockaddr and 36-byte XNADDR remain unchanged. Guest network-order addresses `192.0.2.1` and `192.0.2.2` identify host and partner. They are never used as OS endpoints. The role supplies the local bind token and opposite direct-search target. LAN broadcast stays off.

| Function | Host local port | Partner local port | Destination |
|---|---:|---:|---|
| UDP XAM responder | 36020 | 36021 | Peer query socket |
| UDP query socket | 36110 | 36111 | Peer responder |
| UDP game or VDP, guest 1000 | 36100 | 36101 | Peer game socket |
| Guest EA TCP clients | Ephemeral | Ephemeral | Host service token, ports 18480, 18485 and 13505 with 100 added for partner connections |

Raw loopback discovery allows a different nonprivileged `net_discovery_port` base. Avoid collisions with the reserved test ports. In helper mode, set `net_loop6_bridge=true` and use the default 36020. Both local XAM sockets then send to and accept from UDP 36200 + slot. VDP uses 36210 + slot. TCP service mapping stays the same. The helper supplies the partner's local TCP listeners. Neither the SDK nor the control driver opens a public listener.

## Assertions and limits

Both roles create a real SDK tool-mode runtime. The partner sends WHOIS and a direct session search, checks the host XNADDR, makes a filtered query, and re-reads occupied slots after both roles join. A filtered query may return a cached entry. The second full search checks live state. Each role verifies duplicate remote join, start, end, leave and withdrawal. The supervisor supplies coordination, while the probe explicitly issues the calls normally made by the title.

With `--ea`, the SDK TCP sockets carry FESL login, Messenger ID echo, Theater login, CGAM, GLST/GDAT and EGAM/EGRQ/EGRS/EGEG. Both roles compare the EA and XAM sessions. The host checks the partner XUID and XNADDR from discovery before allowing entry, then uses the admitted XUID for remote membership. The partner verifies the host address and session before its own remote join. Without this option, the driver simulates the remote join directly.

The VDP checks cover two synthetic 16-byte payloads in each direction, guest scatter buffers, connected UDP, endpoint reporting and counters. Invalid local addresses, unknown peers and unexpected guest ports must fail. The probe checks WinSock FIONBIO, FIONREAD, WSAEWOULDBLOCK and SO_ERROR mappings on Linux.

The design currently supports one bound game datagram socket per role, one fixed peer, serialized discovery requests per process and only the three outbound TCP services. It does not test the original executable, deferred guest I/O callbacks, a Windows build, two physical hosts, gameplay synchronization or performance. The control socketpair is a local Linux test facility.
