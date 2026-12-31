# Stage 1 • Linux host and native IPv6 campaign research

> **Follow-up** · [One Linux builder for Linux and Windows](SINGLE_LINUX_BUILD.md) covers the LLVM-MinGW route, Windows runtime and probe links, private transfer and remaining tests. The baseline below predates this work.

**This is a source prototype.** Linux now compiles all 70 application source files that can be built without the TU2-generated image. Paired Linux processes complete synthetic sessions over protected IPv6 through the SDK and the game's own service handlers. A playable Linux title, Windows interoperability and a campaign run remain unverified.

[Reproduce the builds](aot/tools/research_build.md) · [Test the two computers](aot/tools/direct6/README.md) · [Inspect network coverage](aot/tools/session_loop6.md) · [Recover after a failure](aot/tools/diagnostics/README.md)

## Architecture

Start from [variant-b at 2de0730](https://github.com/homremwork/ArmyOfTwoRecompilation/tree/2de0730e30921733e63e206090b86327fa24563c). Retain the OpenPortroid TU2 model on both platforms. Use [ReXGlue 1406e1b](https://github.com/rexglue/rexglue-sdk/tree/1406e1b7b424365d487184db734ac468b5d6d1b3), nominally `0.10.0.8-dev.g1406e1b`, with all **39 files** from [the overlay](sdk_changes/files). Pin the commit and submodules even when a clone lacks tags and reports `0.10.0.0-dev.unknown`. Rebuild both generator and runtime. Use the same source revision, compiler major and simulation policy on both PCs.

| Area | Stage 1 change | Limit to investigate on hardware |
|---|---|---|
| Graphics | Linux selects the pinned Xenos Vulkan plugin, ABI 1. Windows keeps B's native D3D12 backend. The Linux path avoids the Windows native-renderer hooks. | No surface, presentation, shader coverage, image correctness or frame budget measurement. No ABI 2 plugin port. |
| Linux host | SDK window events, mouse/focus handling, menus, split assignment, timing, worker waits, render fences, audio guards, language and achievement paths compile. | Windows-specific GDI overlays, D3D telemetry, crash handling, invites and public services are excluded on Linux. Check actual controls, audio, input replay and saves. |
| Transport | Native C++ SDK and host handlers use IPv6-only loopback. A Python 3.11+ process on each computer owns its external IPv6 sockets. Each pair uses TLS 1.3 control and EA service streams plus DTLS 1.2 datagrams with pinned peer certificates. | The helper is an additional runtime dependency. Measure CPU, queueing, loss and tail latency on the i5. Windows event loop and Winsock remain untested. |
| Agreement | Both sides compare build/content pair, role, trial labels, player IDs, 26 effective settings, MXCSR controls and deterministic arithmetic samples. Admission requires a bound datagram association and a two-sided ready exchange. | Labels do not prove the actual mission. Worker FP modes, Windows import patch, generated operations, physics and gameplay checksums need real traces. |
| Recovery | Same optimized executable for PLAY and TRACE. Version selection uses atomic local file replacement. Saves and identities stay outside packages. | No automatic repair, remote save synchronization or hot rejoin. Operators must retain each player's compatible checkpoint and build. |

### Packet path and trust boundary

Use `play.py` with one explicitly configured peer. External packets travel directly between the two native IPv6 endpoints. Both machines require ordinary routed IPv6. No relay, adapter, public discovery or fallback is part of this mode. The classic LAN mode has separate regression coverage.

* The host accepts TCP on 39470. The partner uses ephemeral source ports. Each side binds UDP 39470. The TLS control stream compares fresh nonces and admission fields, then verifies a DTLS exporter bound to that run. Further TLS streams select one of three EA services and carry the session tag. The control monitor signals a lost transport to the recorder.
* Each computer's trusted local boundary includes its game, helper and loopback ports. Local services have no separate account authentication. Use private machines. Restrict the remote port to the intended IPv6 address. This is a research protocol without an independent security audit.
* Guest XNADDR and sockaddr sizes remain unchanged. The SDK maps `192.0.2.1` and `192.0.2.2` as in-memory role tokens. Those labels never serve as transport endpoints in the direct pair. See [SDK mapping](aot/tools/session_loop6.md). EA host listeners use 18480, 18485 and 13505. The partner helper uses each port plus 100 and remote ingress on the host uses plus 200. Game control uses `::1` TCP 36300 plus slot, with host slot zero.
* XAM queries, responses, VDP and AO2L use four fixed datagram lanes. Local SDK discovery and game sockets use 36020, 36110 and 36100 plus slot. AO2L uses 36120 plus slot. Their helpers use 36200, 36210 and 36220 plus slot. Discovery checks the admitted peer XUID and title. AO2L adds a rematch generation only in this mode. Restart both processes after an asymmetric aborted lobby.
* DTLS records have a 1,200-byte UDP payload budget. Application messages up to 16 KiB use fragments of at most 1,080 bytes. Reassembly keeps up to 32 partial messages and expires them after 500 ms when processing traffic. Incomplete messages are discarded. The sender does not retry application datagrams. The SDK currently supports a single bound VDP socket per role, serialized discovery requests and three TCP services. Verify deferred I/O, guest ports, actual packet sizes and peak queue behavior with TU2.

## Evidence from the Linux environment

Tested on Linux x86-64 using Clang 19.1.7, GCC 14.2.0, CMake 4.5.2, Ninja, Python 3.12.14, pyOpenSSL 25.3.0 and cryptography 46.0.7. No physical GPU, external game peer, Windows runtime, disc or update was available. All network trials here ran locally. No guest code or guest assets were substituted.

| Test | Result and scope |
|---|---|
| Source SDK | Fresh recursive SDK and overlay check, Linux SDK and probe configuration passed. Audited 73 host and 287 SDK C++ records including probe targets. Rejected missing title inputs, wrong SDK, overlay drift and unsafe flags. The optimized full SDK configuration was inspected. The runtime, plugin and probes used for testing came from the existing lower-cost Clang build with `-O0 -DNDEBUG` Release flags and SDK-specific overrides. |
| Application compile and link | **70/71** application sources compiled. `main.cpp` stops at missing `armyoftworecomp_init.h`. Compiled the actual application header separately with the main flags, combined host objects using `ld -r` and tried an executable link against the real SDK. GNU ld reported only `main` and 212 distinct guest references. No completed game executable. |
| Host components | Real Linux SDK probes passed keyboard ownership and split reassignment, mouse/focus events, limiter and timer hooks, Unicode config, and Xenos plugin creation. Audio guard tests passed null, ready, stale and protected-page cases. No playback test. |
| Linux headless | **17/17 passed under GCC and 17/17 under Clang** in Release mode. The suites exercise LAN routing, AO2L, identity including Java interoperability, worker waits, precise sleep, protocol and path rejection, the protected pair, profile rejection and diagnostic comparison. The first rematch stress test exposed a timing issue. The fixture now pumps continuously and AO2L checks a direct-mode generation. |
| Combined pair | Two C++ hosts, two peer helpers and two SDK tool runtimes. **100 consecutive PLAY cycles** with the same helper pair and fresh SDK processes, plus a separate three-cycle TRACE run. Both sides exercised EA login, listing, admission, search, join, VDP scatter, settings, skip, departure and rematch. A mixed GCC host and Clang partner passed another three cycles per profile on the same Linux CPU. The Linux supervisor uses a local Unix socketpair for test phases. SDK calls and player actions are driven by fixtures. |
| Socket audit | Across three combined TRACE cycles, `strace` observed 85 IPv6 socket creations, 85 V6-only enables and zero IPv4 socket creations. The classic IPv4 probe was run separately. No externally routed trial. |
| Faults | Dropped the first DTLS client flight, duplicated and reordered encrypted packets, lost one fragment, recovered a full 16 KiB message and resumed after silence. Rejected an untrusted certificate and conflicting profiles. Unit tests cover invalid identities, role, pair, trial, math and size checks. No prolonged WAN soak or congestion test. |
| Diagnostics | SDK adapter accepted both 26-key profiles, detected a sub-decimal scale mismatch and post-start drift, and exported the bounded capture. Tests cover synthetic divergence and incomplete evidence. PLAY keeps 4,096 × 64 bytes in memory and freezes once. TRACE adds up to 120 seconds of detailed records with a 256 MiB recorder budget. These ceilings exclude saves, caches and any independent logging. |
| Instrumentation | GCC ASan + UBSan passed five host checks and two combined SDK/EA cycles with an instrumented C++ host fixture. SDK and Python dependencies were outside sanitizer coverage. Leak detection was off for the combined run. Atomic selection and rollback used mocked verification and arbitrary temporary text files. Packaged resources were staged separately from 53 tracked files. Actual game sealing is still blocked. |

## Repeat the headless work

First follow [the pinned build guide](aot/tools/research_build.md) for the venv, SDK and probes. Run the following in Bash from the repository root. Use an isolated local host with IPv6 loopback, Java 17+ with the compiler and SunEC, and the indicated ports free. The helper keeps game code generation out of these commands.

```bash
set -e
py=../env/bin/python
sdk=../sdk-linux
build=../linux-v3
headless=../linux-headless6
"$py" -B aot/tools/research_build.py headless --out "$headless" --direct6-python "$py"
python3 -B aot/tools/host_objects.py "$build" ../objects --without-title --audit "$sdk/out/linux-amd64"
bash aot/tools/audio_linux.sh "$sdk" "$build/rexglue-sdk" ../audio-test
python3 -B aot/tools/diagnostics/test_sdk.py "$build" "$sdk/out/linux-amd64/librexruntime.so"
pair=("$py" -B aot/tools/direct6/test_pair.py "$headless/headless/ao2_pair6" --sdk "$build/ao2_session_probe" --ea)
"${pair[@]}" --repeat 100
strace -f -qq -e trace=socket,bind,setsockopt,connect -o ../pair.trace "${pair[@]}" --profile trace --repeat 3
grep -c 'socket(AF_INET6,' ../pair.trace
grep -c 'IPV6_V6ONLY, \[1\]' ../pair.trace
if grep -q 'socket(AF_INET,' ../pair.trace; then exit 1; fi
```

For the optional sanitizer build use GCC and a new output directory. Reserve separate runs for the SDK's fixed-address memory mapping.

```bash
cmake -S aot -B ../san -G Ninja -DAO2_HEADLESS=ON -DCMAKE_BUILD_TYPE=Debug \
  -DCMAKE_CXX_COMPILER=g++ -DCMAKE_CXX_FLAGS_DEBUG="-O0 -g1 -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie" \
  -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=address,undefined -no-pie"
cmake --build ../san -j2
ctest --test-dir ../san -R '^(lan_router|udp_side_channel|worker_wait|diagnostic_ring|diagnostic_capture)$' --output-on-failure
ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=halt_on_error=1 "$py" -B aot/tools/direct6/test_pair.py \
  ../san/headless/ao2_pair6 --sdk "$build/ao2_session_probe" --ea --repeat 2
```

## Stage 2 gates in order

1. Run [the authenticated two-PC preflight](aot/tools/direct6/README.md) before introducing the title. Measure both directions under sustained traffic. Try clean and impaired paths and a deliberate disconnect.
2. On each system verify EU disc and TU2, private generation logs, guest hook coverage, link, plugin and library provenance. Compare the package contracts. Check on the actual CPUs that the log2f path and arithmetic agree, including worker modes after thread and guest transitions.
3. Prove offline boot, rendering, controls, audio, checkpoint persistence and performance at 720p on each GPU. Resolve startup and rendering issues independently of co-op. Verify Windows code paths under Clang with the Windows SDK.
4. Start two approved PLAY builds. Validate lobby flow, actual XAM, EA and VDP API usage, input replay, synchronization, death/retry and next-day resume. Measure helper CPU cost, p95 frame time, disk writes and memory on both PCs. Verify that only intended native IPv6 traffic leaves each machine.
5. Exercise the [PLAY → TRACE → repaired PLAY loop](aot/tools/direct6/README.md#4-recover-trace-and-update). Require repeatable checkpoint recovery and a final uninterrupted original campaign on one frozen build pair with no unexplained divergence.
