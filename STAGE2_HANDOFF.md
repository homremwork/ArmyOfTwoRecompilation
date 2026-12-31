# Stage 2 handoff • Army of Two, variant-b

> **Current build path** · Use [the single Linux builder](SINGLE_LINUX_BUILD.md) on the current variant-b commit. Windows only needs the [player instructions](WINDOWS_PLAYER.md), the private ZIP and matching local game files.

**First milestone on Arch** — boot the EU TU2 campaign on the Arc A770, reach a real checkpoint using keyboard and mouse with audio, quit completely and reload it. Start here even if the Windows partner is unavailable. A menu screenshot alone leaves the most important parts of this milestone untested.

| Role | Machine | Initial configuration |
|---|---|---|
| Host and development machine | Ryzen 5 5600, Arch Linux x86-64, Intel Arc A770 | Native Linux, ReXGlue Xenos Vulkan plugin, ABI 1 |
| Partner | Core i5-7600, Windows 10 x64, GeForce GTX 1050 Ti | Native Windows, B's D3D12 renderer |
| Both | Same source tree, EU TU2, two independent identities and saves | 1280×720 windowed, scale 1, fixed 30 Hz, target 30 fps, original 50 ms input rule |

**Success** means finishing the original campaign together over native direct IPv6 with working controls, audio, retries, saves and next-day resume. Record each repair. A clean completion requires another run on one frozen pair without unexplained divergence, disconnects, duplicate travel or lost progress. Leave DLC, public matchmaking, Steam, higher frame rates and the alternative Vulkan renderer for later.

## Paste into Codex on the Arch machine

> Continue Stage 2 of homremwork/ArmyOfTwoRecompilation, variant-b. Read SINGLE_LINUX_BUILD.md first, then this handoff and STAGE1.md. Use the current variant-b checkout and build both targets on Arch. Keep Windows as a player-only PC. Send the private ZIP with its embedded runtime and launchers for native tests. Inspect the existing checkout and preserve local edits. Work through the Arch gates below using the actual machine, starting with toolchain, GPU and clean headless checks. Use only locally supplied legal EU disc and TU2 inputs. Never download missing game files, invent guest code or addresses, or publish private files. Build with the pinned overlaid SDK. Diagnose and fix the first reproducible failure, add a focused regression where possible, commit source fixes locally and retest. Keep both machines on the same source tree. Use native IPv6 with no virtual adapter, relay or IPv4 fallback for co-op. Keep PLAY lightweight and use paired TRACE for short reproductions. Do everything independent of the second PC first. Record the last passing gate, first failure, evidence paths and next exact command outside the repository. Distinguish tool tests, in-game results and untested assumptions.

## Where Stage 1 stopped

- [Current source](https://github.com/homremwork/ArmyOfTwoRecompilation/tree/variant-b) and [single-host build results](SINGLE_LINUX_BUILD.md). The earlier `d143e95` baseline predates cross-compilation and portable launchers. Record the current SHA and Git tree. Documentation commits change the pair ID too.
- [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk/tree/1406e1b7b424365d487184db734ac468b5d6d1b3) `0.10.0.8-dev.g1406e1b` plus 39 tracked files in `sdk_changes/files`. Apply the same overlay to generator and runtime. A clone without tags may show `0.10.0.0-dev.unknown`. Verify the SHA and overlay.
- [Cloud evidence](https://github.com/homremwork/ArmyOfTwoRecompilation/blob/d143e950aac6e273ef3bc36968fd2f2d24acd089/STAGE1.md) includes 17/17 Linux tests under each of GCC and Clang, 100 synthetic paired cycles, three TRACE cycles with 85 IPv6 sockets and zero IPv4 sockets, fault injection and plugin creation. The SDK used for those probes had reduced optimization.
- **No game ran in the cloud.** 70/71 host application files compiled. `main.cpp` needs `armyoftworecomp_init.h`. The partial link lacked `main` and 212 distinct guest references. Track all unresolved references after generation as real failures. Full optimized linking, presentation, game audio, Windows, cross-CPU determinism, the actual route and campaign play are open.

## 1. Set up a private workspace

Use a fresh private parent directory on Arch, short paths and ample space for two versions, symbols and caches. Inspect any existing work with `git status -sb`. The game build checks for a clean project tree. Use [the builder guide, section 1](SINGLE_LINUX_BUILD.md#1-prepare-the-linux-builder) for the checkout, pinned LLVM-MinGW distribution, local venv and offline Windows runtime cache. Keep that shell open. The Windows partner needs no checkout or development shell.

**Arch preflight.** Check AVX2, BMI and OS AVX support for x86-64-v3. Confirm X11-XCB, Wayland, SDL audio, OpenSSL and the Vulkan driver.

```bash
umask 077
export CC="$tc/bin/clang" CXX="$tc/bin/clang++"
unset VK_ICD_FILENAMES VK_DRIVER_FILES VK_ADD_DRIVER_FILES
uname -r
lscpu
free -h
df -h ..
"$CXX" --version
cmake --version
ninja --version
pkg-config --modversion x11-xcb wayland-client openssl
lspci -k | grep -EA3 'VGA|Display'
vulkaninfo --summary
```

Check the A770 and Intel driver, then run `vkcube` on that device from the real desktop and close it. Confirm the adapter again in the game. Remove inherited compiler, loader and `REX_*` overrides from the test shell. Record the kernel, Mesa, driver and compiler versions privately. If the device is missing, isolate the driver, session and permissions first. Headless checks can proceed independently.

## 2. Establish the Arch baseline

Follow [sections 2 through 4 of the builder guide](SINGLE_LINUX_BUILD.md#2-run-the-short-test-first). Run the short tests, prepare both SDKs, build and test the probes, then produce the self-contained Windows checks ZIP. Check the Windows results before relying on the partner for gameplay. Continue independent Arch work if the other PC is unavailable.

```bash
repo="$PWD"
d=aot/tools/direct6
out="$base/versions/$version"
```

**Pass** when all available CTests pass, any count below 17 is explained, the three paired lifecycles finish and the probes report success. Check CMake's SDL audio driver list. Inspect `research-build.json`, `build-clang.txt` and `compile_commands.json`. Preserve strict floating-point options, the Linux legacy log2f path and disabled PGO/LTO. Keep `-j 2` until memory consumption is known. See the [build guide](SINGLE_LINUX_BUILD.md) for additional probes.

## 3. Generate, link and boot privately

Keep the builder's own EU disc in `aot/assets/` and the partner's matching files in `C:\AO2\GameFiles` or another permanent local folder. Confirm title `4541084C`, media `7E3E9BEA`, original `default.xex` version `0.0.0.1`, sibling `default.xexp` from matching TU2 and populated `AO2Game/`. Preserve the exact case of relative paths and use real files. Keep the two content inventories identical. Do not copy the files into Git history, commit generated code or use an already patched image.

```bash
git status --porcelain
git check-ignore aot/assets/default.xex aot/assets/default.xexp
test -s aot/assets/default.xex && test -s aot/assets/default.xexp && test -d aot/assets/AO2Game
sha256sum aot/assets/default.xex aot/assets/default.xexp
"$py" -B "$pair" game --version "$version" "${opts[@]}"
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

**720p trap confirmed in the Linux SDK.** The shipped `hardware.toml` selects `1920x1080`. Its preset takes precedence over the window dimensions passed by `play.py`. In an isolated SDK check, the dimensions alone resolved to 1080p and `REX_RESOLUTION=1280x720` resolved to 720p. The current play.py passes the 720p preset explicitly. Check the actual guest mode, internal rendering and display on hardware.

## 4. Bring up the partner and direct IPv6

Give the partner only `windows-zips/r01.zip` and [the Windows player guide](WINDOWS_PLAYER.md). Verify startup and reload on the GTX 1050 Ti through **SOLO.cmd**. Keep the PDBs on Linux. Select the paired version on Arch while stopped.

```bash
"$py" -B "$d/manifest.py" select "$base/versions" "$version"
```

Use [the field guide](aot/tools/direct6/README.md) to create the Arch credentials, exchange the public certificates and verify both fingerprints. Windows runs **SETUP.cmd** once. Start the Linux preflight, then have the partner double-click **CHECK CONNECTION.cmd**. Require 300/300 replies in each direction and record the RTT. Linux hosts TCP 39470. Both peers use UDP 39470 and need ICMPv6. Keep the Xbox address labels internal. Start Linux PLAY with a fresh run ID. The Windows partner clicks **PLAY.cmd**. The verified Linux peer supplies the diagnostic labels automatically.

Require `ADMITTED` on both consoles with the same session tag. Save both helper outputs privately. Verify native IPv6 traffic on both PCs. Host opens **Campaign Mode → Search Co-op Game**, selects mission and difficulty and waits for the lobby. Partner then searches. Check both players before the host starts. Confirm the actual checkpoint independently of the run label. If the session is lost, restart both processes. Hot rejoin is unverified.

## 5. PLAY → TRACE → repaired PLAY

1. **Freeze the evidence.** Record the last good checkpoint and first symptom. Use `ao2_capture` if the SDK console is available. Allow four seconds of continued progress for the tail when safe. Stop both games. Use OPEN LOGS.cmd on Windows. Before any relaunch, preserve each player's own `../state/saves`, `identity.key` and `diagnostics/run-*` in separate new private backups. Keep the pre-failure save too. Never replace one player's state with the other's. Only three recorder runs are retained.
2. **Find the earliest difference.** PLAY uses a 4,096-sample RAM ring. A crash may lose it. On Arch retain the unstripped executable and matching libraries, inspect `coredumpctl info <PID>` and `coredumpctl debug <PID>` if available, then `thread apply all bt`. On Windows look in `%LOCALAPPDATA%\AO2-Coop\state` for crash or hang dumps and retain their matching EXE/DLL/PDBs. Keep raw dumps and logs private.
3. **Reproduce briefly.** Same optimized packages, each player's own backed-up checkpoint, new common run ID. Replace `play` with `trace` on **both**. Capture one level within 120 seconds. TRACE caps recorder output at 256 MiB per PC. Concatenate a rotated `sync_trace.log.1` before `sync_trace.log` as bytes. Preserve originals. Use a separate debugger build only if necessary.
4. **Fix one cause.** Add a regression, commit the source change locally and rebuild both targets on Arch with a new `r02` name. Select it on Linux. The Windows player extracts the new ZIP into a separate directory and starts PLAY there. Replay the incident twice, advance a checkpoint and verify resume. For rollback select `r01` on Arch and start the older extracted folder on Windows. Restore each player's own compatible save. Keep debug tooling on Linux.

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
