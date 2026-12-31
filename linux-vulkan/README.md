# Linux Vulkan experiments

## Native shader check

This independent test takes only SDK source, CMake 3.25+, C++20 with
Vulkan-Hpp, a Vulkan loader and ICD, Python 3, glslangValidator and spirv-val.
Use the fork at 515f1be405ca96198fc403a7db956b9e022d6c3e.
Run from the repository root with SDK pointing to the fork checkout.

```sh
cmake -S linux-vulkan -B out/compute -G Ninja -DREXSDK_DIR="$SDK"
cmake --build out/compute
ctest --test-dir out/compute -V
```

Set VK_DRIVER_FILES to the absolute path of the Lavapipe ICD manifest to
force CPU execution. With a validation layer installed, also set
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation. Examine the output for layer
diagnostics as well as the process exit code.

The build extracts the exact GLSL literals used by the fork for composite,
object motion (both fragment variants), scene and frame operations. It
compiles and validates seven modules. An isolated compute pipeline dispatches
kFrameShader with constant depth and motion, checks all 64 output pixels,
and exercises the border path. It skips WSI, presentation, guest draws,
game data and the title shader cache. The test selects the first Vulkan
device and needs a compute queue, device-local image memory, and coherent
host-visible readback memory.

## Application route and factory check

Build the SDK and the plugin from the same source tree. With SDK pointing
to 1406e1b plus sdk_changes/files this offers Xenos Vulkan only. With the
fork it offers native and Xenos. The fork lacks the full multiplayer overlay.
The example uses a Clang toolchain, initialized SDK submodules, and separate
build directories per SDK. The factory has no dependency on title codegen.

```sh
CC=clang CXX=clang++ cmake -S aot -B out/factory -G Ninja \
  -DAO2_LINUX_VULKAN=ON -DREXSDK_DIR="$SDK" -DCMAKE_BUILD_TYPE=Release \
  -DREXGLUE_ENABLE_TRACY=OFF -DREXGLUE_LTO=OFF
cmake --build out/factory --target ao2_vulkan_factory
out/factory/ao2_vulkan_factory xenos
# Only with the native-capable fork
out/factory/ao2_vulkan_factory native
```

The factory and OnPreSetup share the selection and loader. The factory
creates the graphics system without SetupGuestGpu or a window. On Linux
the opt-in route filters the in-tree D3D12 sources, skips the Windows-only
occlusion wait override and window management, and requests Vulkan explicitly.
Set gpu_plugin = "native" to use the native plugin when built. All other
settings select Xenos on this route. Keep the option off for Windows.

This is an experimental host configuration. The title still has Windows-only
callers of the old renderer and services, as well as generated dependencies.
Do not mix ABI 1 and 2, substitute retail hooks, or use these probes as
evidence that the title can launch.
