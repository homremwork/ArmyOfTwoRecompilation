# Cross-compiling Windows host tools on Linux

**Player delivery** · Use the [self-contained Windows ZIP](../../../SINGLE_LINUX_BUILD.md#4-check-windows-before-bringing-over-the-game). The standalone commands below describe individual component tests for maintainers. The player runs RUN CHECKS.cmd with no installed Python.

This build uses LLVM-MinGW UCRT and the existing B sources. It requires no Xbox files, ReXGlue compilation, GPU, MSVC installation or Wine. No executable, third-party library or private key is checked in.

## Build and inspect

Run from the repository root on x86-64 Linux. The build uses a separate output directory. These commands pin the official [LLVM-MinGW 20261215 release](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215) and its SHA-256 digest.

```bash
set -eu
work=$(mktemp -d)
archive=llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64.tar.xz
curl -fLsS "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/$archive" -o "$work/$archive"
echo "7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be  $work/$archive" | sha256sum --check
mkdir "$work/toolchain"
tar -xf "$work/$archive" --strip-components=1 --no-same-owner -C "$work/toolchain"
python3 -B aot/tools/cross_lite/build.py --toolchain "$work/toolchain" --out "$work/windows"
(cd "$work/windows" && sha256sum --check SHA256SUMS)
echo "$work/windows"
```

The Python builder invokes Clang 23.1.8 for `x86_64-w64-windows-gnu` with C++23, `-march=x86-64-v3`, strict contraction settings and static compiler runtimes. UCRT and Windows system DLLs remain dynamic. `llvm-readobj` checks the machine, PE32+ header, console subsystem, ASLR, NX, DLL dependencies and selected API imports. A reproducible link uses `--no-insert-timestamp`. The output checksums identify local builds. They do not authenticate a downloaded package.

| Tool | Purpose |
|---|---|
| `ao2_lobby_server.exe` | Original standalone IPv4 LAN server compiled from `lobby_server_main.cpp` and `ea_server.cpp`. This listens on multiple interfaces if run. The smoke tests never launch it. |
| `ao2_pair6.exe` | Linux fixture source compiled with Windows Winsock startup, the real EA, AO2L and admission handlers and deterministic math. For local IPv6 use only with the controlled pair driver. |
| `ao2_identity_check.exe` | Real Windows CNG key generation, persistence and signing. Run through the smoke driver in a temporary working directory. |
| `ao2_seh_check.exe` | Software exception with a Windows SEH filter, a separate C++ throw/catch, and 4,096 comparisons of the redirected UCRT log2f import with B's deterministic implementation. A separate `--page-read` mode tests a real access violation. |
| `ao2_diag_check.exe`, `ao2_diag_trial.exe`, `ao2_diag_bench.exe` | Original diagnostic ring checks, capture and watchdog trials, and an optional standalone microbenchmark. |

## Run on a native Windows x64 test machine

Use Windows 10 or later with an x86-64-v3 CPU. Copy the output directory and use a Python 3.11+ environment with the direct6 dependencies. Run these commands from the same source revision. The first test uses no networking. The optional pair tests open IPv6 loopback sockets on the test PC only.

```powershell
python -m pip install -r aot/tools/direct6/requirements.txt
python -B aot/tools/cross_lite/smoke.py C:\work\windows
python -B aot/tools/direct6/test_pair.py C:\work\windows\ao2_pair6.exe --repeat 3
python -B aot/tools/direct6/test_pair.py C:\work\windows\ao2_pair6.exe --reject
```

`smoke.py` runs the two diagnostic tests, the Windows exception and log2f check, and creates a throwaway identity in a temporary directory. It reloads the same public key in a second process, checks the SHA-256 player ID and verifies both signatures with Python cryptography. No identity bytes are printed. The pair fixture uses synthetic XUIDs. Standalone admission deliberately omits the game's math hook requirement. Run the separate SEH check to test the actual patch.

## Hardware exception check

The Windows smoke driver launches `--page-read` in its own process with a ten-second timeout. The test reads a normal control byte, then one byte from a private page allocated with `PAGE_NOACCESS`. The filter accepts only a read access violation at the exact scratch address. It releases the page on return. The probe suppresses fault dialogs, installs a last-resort process exit handler, and never requests a dump. Run outside a debugger, which may intercept first-chance exceptions. No game or external process memory is involved.

To rebuild only this executable on Linux, use the same toolchain as above.

```bash
python3 -B aot/tools/cross_lite/build.py --seh-only --toolchain "$work/toolchain" --out "$work/seh"
(cd "$work/seh" && sha256sum --check SHA256SUMS)
```

Run both modes on Windows 10 x64 from the copied output folder.

```powershell
& .\ao2_seh_check.exe
if ($LASTEXITCODE -ne 0) { throw "Software SEH, C++ or log2f failed ($LASTEXITCODE)" }
& .\ao2_seh_check.exe --page-read
if ($LASTEXITCODE -ne 0) { throw "Hardware SEH failed ($LASTEXITCODE)" }
```

For `--page-read`, exits 4 and 5 indicate allocation or release failure, 6 indicates a wrong control or fault result, and 8 means an exception reached the last-resort handler. Any nonzero exit or timeout fails the test.

The Linux builder checks the linked x64 PE against its temporary linker map. It verifies the caller's unwind entry, imported `__C_specific_handler`, filter and recovery targets, and a protected range covering both the call and its return address. The separate leaf must contain the expected one-byte load and return. These checks are specific to the pinned compiler and linker. Review changed machine code before updating the checks.

With LLVM-MinGW 23.1.8 at `-O2`, the call and return RVAs were `0x133a` and `0x133f` in the protected range `[0x133a, 0x1340)`. The checker also rejected incorrect guard, leaf and filter map entries individually. In a compile-only control, replacing `ao2_page_read(ptr)` with a direct volatile load in the same function produced a load and unconditional false return. The guard disappeared from `llvm-readobj --unwind`. Keep the read in its own translation unit without LTO. This result gives no assurance for inlined memory accesses or arbitrary SDK exception sites. Windows must still exercise the actual fault and recovery.

## Evidence and limits

Linux cross-compilation and PE inspection cover the host tools only. Native Linux controls passed the ring, capture and identity checks using the OpenSSL implementation of `identity.cpp`. They can be reproduced with GCC, OpenSSL 3 development files and Python cryptography.

```bash
native=$(mktemp -d)
for part in check trial; do
  g++ -std=c++23 -O1 -UNDEBUG -pthread -Iaot/src "aot/tools/diagnostics/$part.cpp" -o "$native/ao2_diag_$part"
done
g++ -std=c++23 -O1 -pthread -DAO2_HEADLESS -DAO2_STANDALONE_SERVER -Iaot/src \
  aot/tools/cross_lite/identity_check.cpp aot/src/identity.cpp aot/src/identity_openssl.cpp \
  -lcrypto -o "$native/ao2_identity_check"
python3 -B aot/tools/cross_lite/smoke.py "$native"
```

The Windows executable checks still require native execution. The Linux tests cannot establish Windows CNG, exception dispatch, import redirection or Winsock behavior. In particular, the GNU-target Clang driver warned that `-fasync-exceptions` was unused. Forcing it through the internal frontend option crashed Clang 23.1.8 in SimplifyCFG under `-O2`. The builder uses `-fms-extensions` on the SEH probe and leaves the target's default unwind model intact. Successful SEH compilation covers the specific host sample. The separate [SDK cross-build](../../../SINGLE_LINUX_BUILD.md) includes an inline hardware exception probe. Translated code, D3D12, Vulkan gameplay and mixed-OS connectivity still need hardware testing.
