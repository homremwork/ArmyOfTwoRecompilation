# Stage 2 handoff • Army of Two, variant-b

> **Current build path** · Use [the single Linux builder](SINGLE_LINUX_BUILD.md) on the latest variant-b commit for both binaries. Skip the old checkout pin, separate Windows compilation and manual sealing below. Run the new Windows test kit on the i5, then use the installed helpers with explicit paths. The original two-compiler instructions below reproduce the earlier baseline.

**First milestone on Arch** — boot the EU TU2 campaign on the Arc A770, reach a real checkpoint using keyboard and mouse with audio, quit completely and reload it. Start here even if the Windows partner is unavailable. A menu screenshot alone leaves the most important parts of this milestone untested.

| Role | Machine | Initial configuration |
|---|---|---|
| Host and development machine | Ryzen 5 5600, Arch Linux x86-64, Intel Arc A770 | Native Linux, ReXGlue Xenos Vulkan plugin, ABI 1 |
| Partner | Core i5-7600, Windows 10 x64, GeForce GTX 1050 Ti | Native Windows, B's D3D12 renderer |
| Both | Same source tree, EU TU2, two independent identities and saves | 1280×720 windowed, scale 1, fixed 30 Hz, target 30 fps, original 50 ms input rule |

**Success** means finishing the original campaign together over native direct IPv6 with working controls, audio, retries, saves and next-day resume. Record each repair. A clean completion requires another run on one frozen pair without unexplained divergence, disconnects, duplicate travel or lost progress. Leave DLC, public matchmaking, Steam, higher frame rates and the alternative Vulkan renderer for later.

## Paste into Codex on the Arch machine

> Continue Stage 2 of homremwork/ArmyOfTwoRecompilation, variant-b. Read SINGLE_LINUX_BUILD.md first, then this handoff and STAGE1.md. Use the current variant-b checkout and build both targets on Arch. Keep the Windows PC for native tests. Inspect the existing checkout and preserve local edits. Work through the Arch gates below using the actual machine, starting with toolchain, GPU and clean headless checks. Use only locally supplied legal EU disc and TU2 inputs. Never download missing game files, invent guest code or addresses, or publish private files. Build with the pinned overlaid SDK. Diagnose and fix the first reproducible failure, add a focused regression where possible, commit source fixes locally and retest. Keep both machines on the same source tree. Use native IPv6 with no virtual adapter, relay or IPv4 fallback for co-op. Keep PLAY lightweight and use paired TRACE for short reproductions. Do everything independent of the second PC first. Record the last passing gate, first failure, evidence paths and next exact command outside the repository. Distinguish tool tests, in-game results and untested assumptions.

## Where Stage 1 stopped

- [Public source baseline](https://github.com/homremwork/ArmyOfTwoRecompilation/tree/d143e950aac6e273ef3bc36968fd2f2d24acd089) on [variant-b](https://github.com/homremwork/ArmyOfTwoRecompilation/tree/variant-b). This handoff pins the tested code for `r01`. Later documentation commits also change the tree used in pair IDs.
- [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk/tree/1406e1b7b424365d487184db734ac468b5d6d1b3) `0.10.0.8-dev.g1406e1b` plus 39 tracked files in `sdk_changes/files`. Apply the same overlay to generator and runtime. A clone without tags may show `0.10.0.0-dev.unknown`. Verify the SHA and overlay.
- [Cloud evidence](https://github.com/homremwork/ArmyOfTwoRecompilation/blob/d143e950aac6e273ef3bc36968fd2f2d24acd089/STAGE1.md) includes 17/17 Linux tests under each of GCC and Clang, 100 synthetic paired cycles, three TRACE cycles with 85 IPv6 sockets and zero IPv4 sockets, fault injection and plugin creation. The SDK used for those probes had reduced optimization.
- **No game ran in the cloud.** 70/71 host application files compiled. `main.cpp` needs `armyoftworecomp_init.h`. The partial link lacked `main` and 212 distinct guest references. Track all unresolved references after generation as real failures. Full optimized linking, presentation, game audio, Windows, cross-CPU determinism, the actual route and campaign play are open.

## 1. Set up a private workspace

Use a fresh private parent directory on each system. **Save a copy of this handoff beside the checkout** before switching to `r01`. The pinned commit predates this file. The game build checks for a clean Git tree, including untracked files. Use LF checkouts, short paths and ample space for two versions, symbols and caches. If a checkout already contains work, inspect `git status -sb` and `git log -1` first. Use a separate clone for the pinned baseline.

Run the following Git commands from the parent on **each** PC. Stop on any failed command. The source checkout remains the working directory for subsequent blocks.

```text
git clone -c core.autocrlf=false --branch variant-b https://github.com/homremwork/ArmyOfTwoRecompilation.git src
cd src
git switch -c stage2-r01 d143e950aac6e273ef3bc36968fd2f2d24acd089
git rev-parse "HEAD^{tree}"
git clone -c core.autocrlf=false https://github.com/rexglue/rexglue-sdk.git ../sdk-r01
git -C ../sdk-r01 switch --detach 1406e1b7b424365d487184db734ac468b5d6d1b3
git -C ../sdk-r01 -c core.autocrlf=false submodule update --init --recursive --jobs 4
git -C ../sdk-r01 submodule status --recursive
```

Expected project tree for `r01` is `4e4672ebea6c27650decfc87d15a7402e61e9781`. Resolve missing or mismatched submodules. The helper tolerates the absent SIMDe test-only `test/munit` gitlink at its pinned revision. Keep a separate pristine SDK clone per machine and configuration. It writes libraries under its own `out`. Never prepare over local SDK edits.

**Arch preflight.** Use a clean Bash session. Check C++23, Clang 19 or newer with the same major on Windows, CMake ≥3.25, Ninja, GNU binutils, pkgconf, OpenSSL 3, Python ≥3.11 with venv and TLS 1.3, Vulkan loader/tools and Intel Mesa Vulkan support. Both X11-XCB and Wayland development headers are required. Include SDL desktop and audio dependencies. A JDK 17+ with compiler and SunEC enables the Java identity test. Verify x86-64-v3 including OS AVX support on both PCs. If unavailable, use `--arch x86-64-v2` on **every** SDK, probe and game command for both fresh builds.

```bash
umask 077
export CC=clang CXX=clang++
unset VK_ICD_FILENAMES VK_DRIVER_FILES VK_ADD_DRIVER_FILES
uname -r
lscpu
free -h
df -h ..
clang++ --version
cmake --version
ninja --version
pkg-config --modversion x11-xcb wayland-client openssl
lspci -k | grep -EA3 'VGA|Display'
vulkaninfo --summary
```

Check the A770 and Intel driver, then run `vkcube` on that device from the real desktop and close it. Confirm the adapter again in the game. Remove inherited compiler, loader and `REX_*` overrides from the test shell. Record the kernel, Mesa, driver and compiler versions privately. If the device is missing, isolate the driver, session and permissions first. Headless checks can proceed independently.

## 2. Establish the Arch baseline

Run in Bash from `src`. Keep these variables for the later blocks. `--prepare` applies the overlay **once**. If configuration fails after that copy, inspect the cause and retry without `--prepare` on the same verified SDK. Use a fresh clone/output for a changed overlay or build policy.

```bash
repo="$PWD"
py="$repo/../env/bin/python"
tool=aot/tools/research_build.py
d=aot/tools/direct6
sdk=../sdk-r01
out=../versions/r01
headless=../headless-r01
python3 -m venv ../env
"$py" -m pip install -r "$d/requirements.txt"
"$py" -B "$d/check_peer.py" self-test
"$py" -B "$tool" headless --out "$headless" --direct6-python "$py" -j 2
"$py" -B "$tool" sdk --prepare --sdk "$sdk" --out "$out" -j 2
"$py" -B "$tool" probes --sdk "$sdk" --out "$out" -j 2
"$out/ao2_input_probe"
"$out/ao2_unicode_probe"
"$out/ao2_host_controls_test"
"$out/ao2_vulkan_factory" xenos
"$py" -B "$d/test_pair.py" "$headless/headless/ao2_pair6" --sdk "$out/ao2_session_probe" --ea --repeat 3
```

**Pass** when all available CTests pass, any count below 17 is explained, the three paired lifecycles finish and the probes report success. Check CMake's SDL audio driver list. Inspect `research-build.json`, `build-clang.txt` and `compile_commands.json`. Preserve strict floating-point options, the Linux legacy log2f path and disabled PGO/LTO. Keep `-j 2` until memory consumption is known. See the [build guide](https://github.com/homremwork/ArmyOfTwoRecompilation/blob/d143e950aac6e273ef3bc36968fd2f2d24acd089/aot/tools/research_build.md) for additional probes.

## 3. Generate, link and boot privately

Each owner supplies their own complete EU disc contents under `aot/assets/`. Confirm title `4541084C`, media `7E3E9BEA`, original `default.xex` version `0.0.0.1`, sibling `default.xexp` from matching TU2 and populated `AO2Game/`. Preserve the exact case of relative paths and use real files. Keep the two content inventories identical. Do not copy the files into Git history, commit generated code or use an already patched image.

```bash
git status --porcelain
git check-ignore aot/assets/default.xex aot/assets/default.xexp
test -s aot/assets/default.xex && test -s aot/assets/default.xexp && test -d aot/assets/AO2Game
sha256sum aot/assets/default.xex aot/assets/default.xexp
"$py" -B "$tool" game --sdk "$sdk" --out "$out" -j 2
grep -F 'XEX patch applied successfully' "$out/codegen.log"
readelf -d "$out/armyoftworecomp" | grep -E 'NEEDED|RPATH|RUNPATH'
ldd "$out/armyoftworecomp" | grep -E 'rexruntime|not found'
```

Require clean status, ignored private inputs, a successful `0.0.0.1 → 0.0.2.1` patch log, emitted `generated/default/{armyoftworecomp_init.h,sources.cmake}` and a successful link. The helper reconfigures CMake after generation. Check literal `$ORIGIN` and local `librexruntime.so` and `librexgpu-xenos.so`. Verify the dynamically loaded plugin using logs or `/proc/<pid>/maps` during play. Preserve the complete output including symbols, `game-source-tree.txt` and build receipts. If generation left files behind, preserve the failed output and use a new output directory for another attempt.

**Solo boot on Arch.** This proposed command starts the executable directly. The LAN option binds local services to loopback with discovery off. Select single-player. Keep external access restricted. The managed pair launcher waits for a second player. Use a fresh private working directory and check the runtime TU2 log independently of codegen.

```bash
solo=$(mktemp -d "$repo/../solo-r01.XXXXXX")
exe=$(realpath "$out/armyoftworecomp")
(
  cd "$solo" || exit 1
  "$exe" --game_data_root="$repo/aot/assets" --user_data_root="$solo/saves" \
    --cache_root="$solo/cache" --ao2_identity_file=./identity.key \
    --ao2_net_mode=lan --ao2_coop_server=false --ao2_steam=false \
    --ao2_quick_play=false --net_bind_ip=127.1.0.1 --net_lan_discovery=false \
    --gpu_plugin=xenos --graphics_backend=vulkan --resolution=1280x720 \
    --window_width=1280 --window_height=720 --fullscreen=false --resolution_scale=1 --vsync=false \
    --ao2_fps_unlock=true --ao2_fps_unlock_mode=2 --ao2_fps_target=30 \
    --ao2_decouple=true --ao2_sim_hz=30 --log_level=info \
    --log_to_files=false --log_file="$solo/bootstrap.log"
)
grep -iE 'patch applied|0\.0\.2\.1|vulkan|adapter' "$solo/bootstrap.log"
```

Keep the same `solo` path for the reload and archive the first bootstrap log before relaunching. Test cold and warm starts, intro and dialogue, first firefight, aim, focus loss and recapture, save, full exit and resume. Avoid saving settings into a package. A managed PLAY or TRACE launch rejects an explicit `log_file`.

**720p trap confirmed in the Linux SDK.** The shipped `hardware.toml` selects `1920x1080`. Its preset takes precedence over the window dimensions passed by `play.py`. In an isolated SDK check, the dimensions alone resolved to 1080p and `REX_RESOLUTION=1280x720` resolved to 720p. The current play.py passes the 720p preset explicitly. Keep the environment override below when reproducing the old baseline. Check the actual guest mode, internal rendering and display on hardware.

## 4. Bring up the partner and direct IPv6

**Windows** — run from its `src` in an x64 Visual Studio developer PowerShell with Windows SDK, Ninja, LLVM `clang` and `clang++` targeting MSVC. Use the same Git steps, compiler major, CPU baseline and independently verified inputs. Check native command exit codes with `$LASTEXITCODE` before continuing.

```powershell
py -3 -m venv ../env
$python = "../env/Scripts/python.exe"
$d = "aot/tools/direct6"
$tool = "aot/tools/research_build.py"
& $python -m pip install -r "$d/requirements.txt"
& $python -B "$d/check_peer.py" self-test
& $python -B $tool sdk --prepare --sdk ../sdk-r01 --out ../versions/r01 -j 2
& $python -B $tool game --sdk ../sdk-r01 --out ../versions/r01 -j 2
```

Check the local EXE, `rexruntime.dll` and matching PDBs. Repeat the solo test using absolute Windows paths and a private working directory. Replace the two Linux backend flags with `--ao2_native_gpu=on --ao2_native_gpu_resolution_scale=1 --ao2_native_gpu_vsync=false --ao2_invites=false`. Confirm D3D12 uses the GTX 1050 Ti. Inspect the actual log2f import patch and selected arithmetic on both CPUs if admission fails.

**Transport can be tested before building the game.** Follow [the two-PC field guide, section 1](https://github.com/homremwork/ArmyOfTwoRecompilation/blob/d143e950aac6e273ef3bc36968fd2f2d24acd089/aot/tools/direct6/README.md#1-prepare-each-machine-without-game-files). Reuse the venv. Generate keys once per PC. Exchange only `self.pem` as `peer.pem` and verify fingerprints privately. Never exchange `key.pem` or `identity.key`. Use stable numeric IPv6 addresses. Allow only the peer to host TCP 39470 and bidirectional UDP 39470. The partner uses an ephemeral TCP source port. Preserve ICMPv6. Keep local services private.

Create the two credential directories with `"$py" -B "$d/credentials.py" ../keys` on Arch and `& $python -B "$d/credentials.py" ../keys` on Windows. Complete the certificate exchange before running these commands. Enter the same two addresses without brackets on both computers. Start the host first.

```bash
read -r -p "Arch IPv6 " arch_addr
read -r -p "Windows IPv6 " win_addr
"$py" -B "$d/check_peer.py" host --keys ../keys --local "$arch_addr" --peer "$win_addr"
```

```powershell
$ArchAddr = Read-Host "Arch IPv6"
$WinAddr = Read-Host "Windows IPv6"
& $python -B "$d/check_peer.py" partner --keys ../keys --local $WinAddr --peer $ArchAddr
```

Require 300/300 requests and replies on both sides, exit 0 and recorded median/p95 RTT. Repeat with `--count 18000` on both for a sustained check. Close the probes before playing. If routing fails, continue solo work. The native IPv6 path uses a Python TLS/DTLS helper on each PC. The Xbox address labels `192.0.2.1` and `192.0.2.2` remain internal.

**Seal and select.** With both games closed, use the venv Python on each PC. Replace `python` below with `"$py"` in Bash or `& $python` in PowerShell. Seal once per new package, replacing `19` with that machine's recorded Clang major. Compare the full pair IDs privately before selecting.

```text
python -B aot/tools/direct6/manifest.py seal ../versions/r01 --repo . --clang 19
python -B aot/tools/direct6/manifest.py verify ../versions/r01
python -B aot/tools/direct6/manifest.py select ../versions r01
```

If the IDs differ, compare contract fields locally in `direct6-manifest.json`. Check the entire Git tree, build policy, image, patch, relative content names and LF-normalized generated source inventory. Inspect platform-specific differences before changing any check. Each manifest also verifies its own native files and packaged settings. Keep the source assets at their recorded paths.

**Launch.** Reuse the preflight address variables. A fresh run ID and matching level label are required for every attempt. Keep the same pair of distinct names. Start both within the 110-second admission window.

```bash
export REX_RESOLUTION=1280x720
"$py" -B "$d/play.py" host play --versions ../versions --state ../state --keys ../keys \
  --local "$arch_addr" --peer "$win_addr" --run trial01 --level start --name ArchHost
```

```powershell
$env:REX_RESOLUTION = "1280x720"
& $python -B "$d/play.py" partner play --versions ../versions --state ../state --keys ../keys --local $WinAddr --peer $ArchAddr --run trial01 --level start --name WinPartner
```

Require `ADMITTED` on both consoles with the same session tag. Save both helper outputs privately. Verify native IPv6 traffic on both PCs. Host opens **Campaign Mode → Search Co-op Game**, selects mission and difficulty and waits for the lobby. Partner then searches. Check both players before the host starts. Confirm the actual checkpoint independently of the run label. If the session is lost, restart both processes. Hot rejoin is unverified.

## 5. PLAY → TRACE → repaired PLAY

1. **Freeze the evidence.** Record the last good checkpoint and first symptom. Use `ao2_capture` if the SDK console is available. Allow four seconds of continued progress for the tail when safe. Stop both games. Before any relaunch, preserve each player's own `../state/saves`, `identity.key` and `diagnostics/run-*` in separate new private backups. Keep the pre-failure save too. Never replace one player's state with the other's. Only three recorder runs are retained.
2. **Find the earliest difference.** PLAY uses a 4,096-sample RAM ring. A crash may lose it. On Arch retain the unstripped executable and matching libraries, inspect `coredumpctl info <PID>` and `coredumpctl debug <PID>` if available, then `thread apply all bt`. On Windows look in `../state` for crash or hang dumps and retain their matching EXE/DLL/PDBs. Keep raw dumps and logs private.
3. **Reproduce briefly.** Same optimized packages, each player's own backed-up checkpoint, new common run ID. Replace `play` with `trace` on **both**. Capture one level within 120 seconds. TRACE caps recorder output at 256 MiB per PC. Concatenate a rotated `sync_trace.log.1` before `sync_trace.log` as bytes. Preserve originals. Use a separate debugger build only if necessary.
4. **Fix one cause.** Add a regression, commit the source change locally and rebuild both machines from the same corrected tree in fresh `r02` directories. Seal and verify both. Select `r02` on both while stopped. Replay the incident twice in PLAY, try swapped roles, then advance a checkpoint and verify resume. To roll back, select `r01` on both, restore its corresponding source/helper and each player's own compatible save. Selection alone changes only `active.txt`.

For private comparison on Arch, use archived run folders named `arch` and `win` under `../incident`. Use the first two commands for the same PLAY trial. Use the last for one matching TRACE trial with complete logs and its actual run ID.

```bash
diag=aot/tools/diagnostics
"$py" -B "$diag/check.py" play ../incident/arch/effective.toml ../incident/win/effective.toml
"$py" -B "$diag/flight_pair.py" ../incident/arch ../incident/win
"$py" -B "$diag/trace_pair.py" --run trial02 ../incident/arch.log ../incident/win.log
```

Exit 0 means the inspected fields agree, 1 indicates differences and 2 means inconclusive evidence. Read [the recorder guide](https://github.com/homremwork/ArmyOfTwoRecompilation/blob/d143e950aac6e273ef3bc36968fd2f2d24acd089/aot/tools/diagnostics/README.md) for coverage and unknown values. Keep checksum enforcement, agreement checks and normal campaign travel intact.

| First failure | Start investigating here |
|---|---|
| Patch, generated include or missing hooks | `codegen.log`, case-sensitive paths, `aot/generated/rexglue.cmake`, TU2 manifest and patched SDK generator. Verify the emitted inventory before editing hooks. |
| Black frame, no presentation or long stalls | A770 selection, plugin provenance, surface and swapchain, shader compilation, `host_controls.cpp` and render fences. Separate cold-cache stalls from network waits. |
| Helper rejection or lobby missing | Certificates and route → manifest and typed settings → math and identity → `ea_server.cpp` → SDK `xlive_net.cpp` → `xsocket.cpp`. Check the real title’s socket count, ports, deferred I/O and packet sizes. The prototype assumes one bound VDP socket per role. |
| Controls diverge, then checksums | Compare the earliest input records, player slots and mouse replay in `mouse_aim.cpp`. For +44 inspect RNG callers, seed, visibility and streaming. For +46 inspect pawn motion, physics workers, FP modes and LOD. Check earlier frames too. |
| Stalls with matching samples | Check the helper, CPU load on the i5, VDP flush, `coop_net_pump.cpp`, frame pacing and GPU stalls. An equal subset of samples cannot establish lockstep. |

## 6. Acceptance and next session

- [ ] Ten create/join/leave attempts, then 15 minutes in Somalia. Exercise independent cameras, aiming, cover, aggro, revives, death/retry and cutscene skip from either side. Require one travel per restart and two stable identities.
- [ ] Save, close both clients, inspect each profile's `default_checkpoint.sav` and `default_checkpoint_tu2.sav` where present, and verify actual progression after cold reload. Record host-only behavior if observed. Test a deliberate disconnect and recovery from backup.
- [ ] Exercise Iraq crowds and ragdolls, China hovercraft, vehicles, turrets, split routes, cold shader caches and a 90-minute soak. Measure CPU, p95 frame time, waits and storage writes separately for game, helper and diagnostics. Verify PLAY has no continuous diagnostic writes. Keep 30 Hz until both machines have headroom.
- [ ] Complete the campaign including an overnight resume. Track every run in a private copy of `aot/tools/direct6/campaign.csv`. Record repaired and frozen-pair completions separately.

At every stop update `../NEXT.md` outside Git. Keep private details local.

```text
Last passing gate and next exact command
Source SHA / tree / SDK / Clang / package ID on both PCs
Machine, role, driver, actual renderer and resolution
Profile, run, session tag, mission, checkpoint, backup labels
First failure, earliest frame, exact error, shortest reproduction
Private evidence paths, attempted fixes and regression results
What still requires the other PC or physical access
```
