# Native research builds

For the one-machine workflow, follow [Build both targets on Linux](../../SINGLE_LINUX_BUILD.md). The native Windows developer shell in this older procedure applies only to the MSVC route.

Run [research_build.py](research_build.py) from a trusted checkout of this branch. It uses local sources, keeps game inputs out of the output bundle, and never invokes the SDK download script. Use a separate, writable SDK clone per machine and build configuration. ReXGlue writes libraries to its own `out/<platform>` even with out-of-source CMake.

## Inputs

* Use Python 3.11+, Git, CMake 3.25+, Ninja and the same LLVM Clang major (19 or newer) on both systems. Start without custom compiler or linker flags. Prefer LF checkouts and short ASCII working paths.
* Arch Linux needs a C++23 toolchain, binutils, pkg-config, OpenSSL 3 development files, iconv, Vulkan and SDL's desktop and audio build dependencies. Install the Intel Vulkan driver for the A770 before hardware trials. Java 17+ with the compiler and SunEC modules enables an extra identity test.
* On Windows 10 use an x64 Visual Studio developer shell with the Windows SDK and LLVM's `clang` and `clang++` on PATH. Use the MSVC target and native Windows paths. The Windows route uses D3D12.
* SDK and game commands expect a local ReXGlue checkout at **`1406e1b7b424365d487184db734ac468b5d6d1b3`** with its pinned submodules. Keep Git tags for the version label `0.10.0.8-dev.g1406e1b`. A shallow clone can report `0.10.0.0-dev.unknown` despite a correct commit. SIMDe's nested `test/munit` may be absent with SDK tests off.

Use `--prepare` **once** on a pristine SDK clone. It checks the base commit and recursive submodule pins, refuses an already edited SDK and copies `sdk_changes/files` into that clone. Each SDK invocation compares every overlaid byte and rejects unrelated Git changes. For an updated overlay, start with a new clean SDK and output directory. Never run two builds against the same SDK simultaneously.

## Linux without the title

Use `--configure-only` on any command to stop after CMake generation and the applicable audits. It still applies `--prepare` when requested. All builds default to two jobs.

```bash
export CC=clang CXX=clang++
tool=aot/tools/research_build.py
sdk=../sdk-linux
out=../linux-v3
python3 "$tool" headless --out ../linux-headless
python3 "$tool" sdk --prepare --sdk "$sdk" --out "$out"
python3 "$tool" probes --sdk "$sdk" --out "$out"
```

`headless` builds and runs CTest independently of the SDK. To include the direct IPv6 tests, use a Python environment with [these dependencies](direct6/requirements.txt) already installed and a separate output directory.

```bash
python3 "$tool" headless --out ../linux-headless6 --direct6-python ../env/bin/python
```

`sdk` builds the generator, runtime and Xenos plugin. `probes` adds five Linux executables. Run them locally on a trusted host. The last command below compiles the game host objects separately using CMake's actual flags, with the missing title header expected. See [the SDK session probe](session_loop6.md) for what the paired processes exercise.

```bash
"$out/ao2_input_probe"
"$out/ao2_unicode_probe"
"$out/ao2_host_controls_test"
"$out/ao2_vulkan_factory" xenos
python3 aot/tools/session_loop6.py "$out/ao2_session_probe" --tcp-echo
python3 aot/tools/session_pair.py "$out/ao2_session_probe"
python3 aot/tools/host_objects.py "$out" ../linux-objects --without-title --audit "$sdk/out/linux-amd64"
```

## Building the EU game privately

Use a clean project checkout and an output path outside it. Each owner must supply their own complete [disc contents](../assets/README.md) under `aot/assets`, including `AO2Game/`, an unchanged `default.xex` and sibling `default.xexp`. Verify EU title **4541084C**, media **7E3E9BEA** and the matching [Title Update 2](../docs/tu2.md) before generation. The helper checks file presence and requires the generator to log successful patching from 0.0.0.1 to 0.0.2.1. That version check alone cannot establish region or content integrity. Confirm the same update is applied again at launch.

On Linux, follow the SDK steps above. Reuse that output once if it has no generated guest tree.

```bash
python3 "$tool" game --sdk "$sdk" --out "$out" -j 2
```

On Windows use PowerShell in the developer environment. The first command works without game files.

```powershell
$tool = "aot/tools/research_build.py"
py -3 $tool sdk --prepare --sdk ../sdk-windows --out ../windows-v3
py -3 $tool game --sdk ../sdk-windows --out ../windows-v3 -j 2
```

The helper writes an isolated manifest, runs the patched generator, checks `codegen.log` and `generated/default`, then configures again to read `sources.cmake` before linking. Choose a fresh output after any attempt that generated sources. A successful Linux link must have a literal `$ORIGIN` runtime search path, with `librexruntime.so` and `librexgpu-xenos.so` next to the executable. Verify the actual loaded libraries in a clean environment. Keep the unstripped ELF files or matching Windows PE/PDB files, `compile_commands.json`, `research-build.json`, `build-clang.txt` and `game-source-tree.txt` together privately. The last file records the clean Git tree ID only after successful linking. Never share original files, generated code, build products, private credentials, saves or logs.

## Matched build and diagnostic settings

The default game baseline is `x86-64-v3` for the Ryzen 5600 and i5-7600. Verify AVX2 and OS support on both PCs. If necessary use `--arch x86-64-v2` on **every** SDK, probe and game command with fresh SDK clones and outputs for both PCs. Both profiles run one optimized Release binary per platform with line tables. Use [the direct launcher](direct6/play.py) to select `play` or `trace` at runtime. Inspect the flags via `python3 aot/tools/diagnostics/profile_flags.py play` or substitute `trace`.

The driver requests `-O2 -gline-tables-only -fno-fast-math -ffp-contract=off`, disables project PGO and CMake IPO, and enables the pinned Linux legacy log2f route. The SDK appends `-O3 -ffp-model=strict` to its own code. This revision ignores `REXGLUE_LTO`. The driver checks emitted host, SDK and generated C++ commands for the required floating-point flags and common conflicting options. Keep inspecting actual flag order and floating-point test results across both systems. Static flag checks cannot demonstrate lockstep.

The Linux helper has been tested through clean SDK preparation, headless and SDK/probe configuration, flag inspection and rejection of missing game inputs. Windows, actual EU generation, game linking, GPU output and campaign co-op remain hardware and title validation steps.
