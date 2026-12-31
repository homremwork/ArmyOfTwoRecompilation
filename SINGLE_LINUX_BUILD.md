# Build both x86-64 targets on one Linux machine

Use the **current variant-b checkout**. The Linux operator builds and packages both platforms. Give the Windows partner the new version ZIP and [these player instructions](WINDOWS_PLAYER.md). See [the Stage 2 handoff](STAGE2_HANDOFF.md) for hardware gates.

**Status** · Linux can produce native ELF tools, a Windows AMD64 ReXGlue DLL and Windows EXEs from source. The private final game build path requires genuine EU TU2 inputs. No game executable, title code, disc content, update, user credentials or compiled binaries are stored in Git. Neither a full game link nor mixed-OS campaign play has been verified here.

| Task | Arch Linux, Ryzen 5 5600 and Arc A770 | Windows 10, i5-7600 and GTX 1050 Ti |
|---|---|---|
| Compile | Both targets, one Linux-hosted Clang distribution, separate SDK clones and CMake trees | No Python installation, pip, compiler, Windows SDK or Git required |
| Generate title C++ | Run the native Linux generator once, verify the TU2 log, keep the output private | No generator runs on this machine |
| Render | ReXGlue Xenos Vulkan | Existing in-process D3D12 backend |
| Test | Run Linux tools, inspect PE files, compare package IDs | Run the native Windows checks, then test the private Windows package |
| Play | Start as host, test both roles later | Partner over real IPv6 sockets, no relay or virtual adapter |

## 1. Prepare the Linux builder

Use Bash in a short private path outside other repositories. Start without custom compiler or linker flags. Install Python 3.11+, venv, Git, curl, xz, CMake 3.25+, Ninja, binutils, pkgconf, a native C++23 standard library and development headers, OpenSSL 3, Vulkan and SDL's desktop/audio dependencies including X11-XCB and Wayland. A full JDK 17+ enables the Java identity test. Install the Intel Vulkan driver for the hardware trials. The Windows target uses LLVM-MinGW UCRT. The **unprefixed** Clang drivers in this Linux archive use the host GNU toolchain and standard library. The **prefixed** wrappers select the Windows target. Preserve their file names and symlinks.

```bash
set -euo pipefail
umask 077
git clone -c core.autocrlf=false --branch variant-b https://github.com/homremwork/ArmyOfTwoRecompilation.git src
cd src
git rev-parse HEAD 'HEAD^{tree}'
base=$(realpath ..)
tc="$base/llvm-mingw"
archive=llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64.tar.xz
curl -fLsS "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/$archive" -o "$base/$archive"
echo "7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be  $base/$archive" | sha256sum --check
mkdir "$tc"
tar -xf "$base/$archive" --strip-components=1 --no-same-owner -C "$tc"
"$tc/bin/clang++" --version
"$tc/bin/x86_64-w64-mingw32-clang++" --version
python3 -m venv "$base/env"
py="$base/env/bin/python"
"$py" -m pip install -r aot/tools/direct6/requirements.txt packaging==26.3
cache="$base/windows-runtime-cache"
"$py" -B aot/tools/portable_runtime.py fetch --cache "$cache"
"$py" -B aot/tools/direct6/check_peer.py self-test
pair=aot/tools/build_pair.py
```

Record the exact Git tree and check for Clang 23.1.8 on `x86_64-unknown-linux-gnu` and `x86_64-w64-windows-gnu`. The tested [LLVM-MinGW archive](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215) reports LLVM revision `8bd1f7f0e77138b8a5a310dd1d74e74510aa32a3`. Keep a working native linker and C++ headers on Arch. Do not set global MinGW include paths. No Wine, Proton or Windows emulator is used.

The explicit fetch downloads only the Windows x64 CPython 3.14.11 embeddable distribution and four pinned Windows wheels from their official hosts. [The lockfile](aot/tools/portable_runtime.lock.json) records URLs, sizes and SHA-256. Keep the cache for every build. Staging is offline, checks the complete dependency set and PE imports, and isolates the bundled interpreter from installed Python, the working directory and user site packages.

## 2. Run the short test first

From `src` in the same shell, use a fresh name for every smoke run. This route needs neither SDK nor title files. It builds and runs Linux tests and cross-compiles seven standalone Windows executables. The latter use x86-64-v3. Verify AVX2, BMI and OS AVX support on both PCs before running them.

```bash
"$py" -B "$pair" smoke --toolchain "$tc" --out "$base/checks" --version try01 \
    --direct6-python "$py" -j 2
smoke="$base/checks/windows-out/try01"
(cd "$smoke" && sha256sum --check SHA256SUMS)
```

The controller runs [its regression suite](aot/tools/test_windows_cross.py), CTest and the [standalone PE checks](aot/tools/cross_lite/README.md). CTest includes Linux loopback and rejection tests with the venv. The small private-transfer fixtures also need `clang` and `lld-link` on PATH, optionally with a version suffix. Check for skipped tests on a different host.

## 3. Build the two SDKs and probes

Clone twice because the SDK writes into its source tree. Use the same [ReXGlue revision](https://github.com/rexglue/rexglue-sdk/tree/1406e1b7b424365d487184db734ac468b5d6d1b3), nominally `0.10.0.8-dev.g1406e1b`. A clone lacking tags can display `0.10.0.0-dev.unknown`. Keep all submodules pinned. The unused SIMDe `test/munit` fixture may be absent. Save these shell variables for the final build.

```bash
pin=1406e1b7b424365d487184db734ac468b5d6d1b3
for sdk in "$base/sdk-linux" "$base/sdk-windows"; do
    git clone -c core.autocrlf=false https://github.com/rexglue/rexglue-sdk.git "$sdk"
    git -C "$sdk" switch --detach "$pin"
    git -C "$sdk" -c core.autocrlf=false submodule update --init --recursive --jobs 4
done
opts=(--toolchain "$tc" --out "$base" --linux-sdk "$base/sdk-linux"
      --windows-sdk "$base/sdk-windows" --arch x86-64-v3 -j 2)
version=r01
"$py" -B "$pair" configure --prepare --version "$version" "${opts[@]}"
"$py" -B "$pair" probes --version "$version" "${opts[@]}"
linux="$base/versions/$version"
win="$base/windows-out/$version"
"$linux/ao2_input_probe"
"$linux/ao2_unicode_probe"
"$linux/ao2_host_controls_test"
"$linux/ao2_vulkan_factory" xenos
"$py" -B aot/tools/session_loop6.py "$linux/ao2_session_probe" --tcp-echo
"$py" -B aot/tools/direct6/test_pair.py "$base/checks/versions/try01/headless/ao2_pair6" \
    --sdk "$linux/ao2_session_probe" --ea --repeat 3
```

Use `--prepare` once per pristine pair of clones. It checks the Git revisions and overlays 39 shared files. The Windows copy also receives three source adaptations for libc++ clocks, MinGW UUID spelling and XInput function pointers. The [toolchain file](aot/cmake/llvm-mingw.cmake) and narrow case-correct include shims preserve the original host installation. The existing Windows D3D12 renderer needs no Xenos D3D12 plugin. Optional D3DKMT temperature telemetry is unavailable with these headers. Private dependencies include `rexruntime.dll`, `libc++.dll` and `libunwind.dll`. Keep the PDBs with the corresponding EXE and DLL on Linux.

After preparation, reuse the **same configuration** without `--prepare`. If only one SDK was prepared before an interruption, prepare the remaining pristine clone individually with [research_build.py](aot/tools/research_build.py) `probes --configure-only --prepare --sdk ... --out ...`. For Windows add `--llvm-mingw "$tc"`. For Linux set `CC="$tc/bin/clang" CXX="$tc/bin/clang++"`. Use the same CPU setting and output paths as the controller. A changed SDK overlay or compiler warrants fresh clones and build directories. Run one build at a time per SDK. Use fewer jobs if memory is tight.

For the optional application audit before title generation, use the commands below. The fast Windows pass uses forced headers and `-O0` on application files. Omit `--pch --smoke-o0` for slower Release coverage. The audit deliberately leaves the missing title symbols unresolved and checks the remaining errors. It cannot certify a game link.

```bash
"$py" -B aot/tools/windows_host_objects.py --build "$win" --out "$base/obj-win" --pch --smoke-o0 --audit
"$py" -B aot/tools/host_objects.py "$linux" "$base/obj-linux" --without-title --audit "$base/sdk-linux/out/linux-amd64"
```

## 4. Check Windows before bringing over the game

Use fresh, trusted outputs. Build this independent kit on Linux.

```bash
"$py" -B aot/tools/windows_portable.py --cache "$cache" --sdk "$base/sdk-windows" \
    --toolchain "$tc" --out "$base/AO2-Windows-Checks.zip" checks \
    --smoke "$smoke" --probes "$win"
```

Send only that ZIP privately. The Windows partner chooses **Extract All** and double-clicks **RUN CHECKS.cmd**. No separate installation, scripting or game inputs are required. The kit includes nine selected test programs, three application DLLs, the private interpreter, its dependencies and their notices. The optional shader dump checker and standalone lobby server stay on Linux. Keep loopback ports 39470 and 39471 free.

Checks cover CNG identity, software and hardware exception handling, the log2f hook, Unicode file paths, texture conversion, the diagnostic profiles, automatic run labels and protected IPv6 loopback. Two isolated tests intentionally read their own protected memory. An unhandled exception, missing DLL, diagnostic mismatch or failed admission is a real failure. Save the first failing command and exit code privately.

## 5. Generate once and build the private pair

Only after [checking your own EU disc and matching TU2](aot/assets/README.md), place `default.xex`, `default.xexp`, `AO2Game/` and the rest of the extracted contents in `src/aot/assets`. Verify title `4541084C`, media `7E3E9BEA` and update `0.0.2.1`. Each player needs their own matching content. Keep a clean Git tree. Use the same output as `probes` if it contains no previous generated directory.

```bash
git status -sb
"$py" -B "$pair" game --version "$version" "${opts[@]}"
"$py" -B aot/tools/direct6/manifest.py verify "$linux"
"$py" -B aot/tools/direct6/manifest.py verify "$win" --platform windows
```

The controller first runs the native generator and looks for the patch transition `0.0.0.1` → `0.0.2.1`. It builds and seals Linux, verifies the content and source contract, and copies only the generated C++ inputs and CMake fragments into the Windows build. The Windows graph has no target generator invocation. Both use `-O2`, line tables, no LTO or PGO, no fast math and no floating point contraction. The CPU policy applies to the host and generated code. The Windows SDK uses an x86-64-v2 baseline. The Linux deterministic log2f redirect and Windows import hook differ. Test actual arithmetic and checkpoint progression on both CPUs.

A successful build writes `windows-zips/r01.zip` and prints its SHA-256 and the shared pair ID. The default cache is `$base/windows-runtime-cache`. If you relocated it, pass `--runtime-cache "$cache"`. Transfer **only the new ZIP** privately using a trusted channel. Keep `transfer/r01`, generated sources, private receipts, PDBs, the SDK and build logs on the Linux machine. If packaging alone fails, see [Repack a completed build](aot/tools/direct6/WINDOWS_TRANSFER.md). The Windows player uses **Extract All** into a new local folder and follows [the Windows guide](WINDOWS_PLAYER.md).

With both games stopped, select the version **on Linux only**.

```bash
"$py" -B aot/tools/direct6/manifest.py select "$base/versions" "$version"
```

Use the solo test in [the handoff](STAGE2_HANDOFF.md) on Arch and **SOLO.cmd** on Windows. Complete **SETUP.cmd** and the one-time exchange of public certificates before launching the Linux host. See [the two-PC field guide](aot/tools/direct6/README.md). Run PLAY first. The Linux host supplies fresh diagnostic labels to its pinned partner. Use a short TRACE on both systems for a failure. The Windows partner clicks **DEBUG TRACE.cmd** in the same folder. This preserves the optimized simulation and requires no separate debug installation.

### Additional debug information and updates

If the recorder does not identify a fault, build a **separate matched pair** with `--debug-host` on Linux. The host applications use `-Og -g`, with the Release ABI, `NDEBUG` and strict arithmetic. The SDK and generated code stay optimized. Keep symbols and debugging tools on Linux. The Windows ZIP has the same launchers and a different pair ID. Both machines need the same build policy. Use a new version and separate SDK clones for parallel builds. Sequential builds with an unchanged SDK and compiler can reuse the prepared clones.

```bash
version=r01-debug
"$py" -B "$pair" game --debug-host --version "$version" "${opts[@]}"
"$py" -B aot/tools/direct6/manifest.py select "$base/versions" "$version"
```

For a repair, commit the source change locally, set `version=r02` and rerun `game` **without** `--debug-host` using the same `opts`. Refresh `linux` and `win` paths before verification. Select the matching version on Linux and have the partner extract the new ZIP separately. Run PLAY from the new folder. Keep the previous pair and compatible save backups for rollback. An already sealed build can be rechecked after an interruption. If generation left an unsealed partial tree, preserve the logs and choose a new version.

## Portable Windows follow-up

The portable route supersedes the older two-machine build and Python-dependent test ZIP. Linux tests passed for 15 player setup cases, six portable packaging and launch cases, five pinned-runtime checks, ten controller checks, two Windows IPv6 address and Unicode credential checks and 16 protocol/transfer tests. The 17 Linux CTests also passed and include some of the same coverage. With the new label handoff the Linux SDK completed three PLAY and two TRACE sessions on IPv6 loopback and detected mismatched profiles. The separate checks ZIP passed CRC, helper inventory and PE verification. Its extracted helper scripts ran three synthetic sessions and a rejection using a Linux test executable.

Both debug configurations passed the flag audit. Five Linux objects and four Windows objects compiled with debug sections. The title-free checks use real cross-built Windows test binaries. The private game ZIP tests use generic PE fixtures and synthetic text. Native Windows execution, actual title generation, the final game pair, hardware rendering and campaign play are still pending.

## Stage 1 evidence and limits

The build host was Debian 13 x86-64 with CMake 4.5.2, Ninja 1.13.2.git.kitware.jobserver-pipe-1 and Python 3.12.14. Arch Linux remains a hardware-stage check. These results use [the implementation through aa0c6d4](https://github.com/homremwork/ArmyOfTwoRecompilation/tree/aa0c6d42c445a80fd954d1aa6f59cc8ee368149b). For actual game packages always use a single clean, current tree on the builder. Documentation commits change the tree ID too.

- The earlier combined smoke run passed nine controller tests and 17 Linux CTests. Seven Windows standalone EXEs passed static PE checks. Linux also passed 15 individual protocol and transfer tests, including eight private transfer cases using unrelated PE fixtures. These overlap CTest.
- Linux Release completed the native generator, runtime, Xenos plugin and five probe links with the pinned compiler. The local SDK clone lacked tags and reported `0.10.0.0-dev.unknown`. Git revision and overlay checks passed. Input ownership, Unicode paths, host controls and Xenos Vulkan factory creation passed. The latter creates a plugin without guest setup or rendering. PLAY and TRACE each passed the 26-key SDK diagnostic fixture.
- Two Linux processes passed the SDK TCP service and session probes. Protected IPv6 loopback with the real local EA handlers and SDK completed three PLAY and two TRACE cycles. The Windows ZIP passed CRC and content checks. Its extracted Python helpers drove three Linux fixture cycles and refused mismatched profiles. These tests used no public services or Windows execution.
- The combined controller configured both trees with the same Clang 23.1.8 distribution. The full Linux build used the native driver and the Windows targets were built directly with CMake and Ninja. The Windows build linked `rexruntime.dll`, its import archive and PDB plus six EXEs including the SDK exception probe. In a separate controller configuration, all 847 compilation commands and seven selected links matched the Windows build after normalizing paths. Static inspection resolved 40 unique named imports from ReXGlue, 240 from libc++ and nine from libunwind. System DLL availability needs native Windows validation.
- Windows compiled 89 application units with the accelerated audit settings. The app header, two SDK entry units and icon brought the link audit to 93 inputs. The expected negative link reported 436 missing guest symbols and the application creator from `main.cpp`, with zero other link errors. The game command stopped on the missing original `default.xex`. Invoking the Windows codegen target alone also failed with the expected missing-native-generation message.
- In an isolated SDK test, optimized GNU-target Clang discarded the handler for an inline load with `-fms-extensions` alone. The driver ignored `-fasync-exceptions`. The frontend pair `-Xclang -fasync-exceptions` retained `__C_specific_handler` and the ReXGlue filter on the SDK probe. Using those options broadly caused a compiler crash on a different C++ exception fixture. The cross builder therefore scans emitted units for `SEH_TRY` or `__try`, selects only those units and includes their headers textually under matching flags. The default pinned configuration does not request SEH wrappers. Inspect `async-seh.txt` and any optimizer failures after actual generation. Neither hardware fault delivery nor generated-code behavior has run on Windows.
- No physical GPU or original game inputs were available. Native-Windows testing, actual TU2 generation, full links, loading, graphics, audio, saves, deterministic cross-CPU simulation, two-machine direct IPv6 and a full campaign remain open. No result here demonstrates those milestones.
