#!/usr/bin/env bash
# Run the existing audio guard fixture on Linux without building a title.
# Use the patched B SDK configured as a standalone Release Ninja tree.
# Prerequisites in that tree, if not already built:
# cmake --build "$SDK_BUILD" -j1 --target fmt spdlog \
#   src/core/CMakeFiles/rexcore.dir/cvar.cpp.o \
#   src/core/CMakeFiles/rexcore.dir/logging.cpp.o
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 SDK_SOURCE SDK_BUILD TEST_BUILD" >&2
    exit 2
fi
sdk=$(realpath "$1")
build=$(realpath "$2")
tools=$(cd "$(dirname "$0")" && pwd)
core="$build/src/core/CMakeFiles/rexcore.dir"
lib="${SDK_LIBDIR:-$sdk/out/linux-amd64}"
cxx="${CXX:-clang++}"
for artifact in "$core"/{cvar,logging}.cpp.o "$lib"/lib{fmt,spdlog}.a; do
    if [[ ! -s "$artifact" ]]; then
        echo "Missing $artifact. Build the SDK targets listed in this script first." >&2
        exit 1
    fi
done
mkdir -p "$3"
cd "$3"
includes=(-I"$sdk/include" -I"$build/include" -I"$sdk")
for dir in cli11/include fmt/include simde simde/simde spdlog/include disruptorplus/include \
           utfcpp/source xxHash tomlplusplus/include; do
    includes+=(-I"$sdk/thirdparty/$dir")
done
# Restrict linkage to the real SDK code needed for cvars, logging and page
# checks. Build one translation unit at a time and discard unused sections.
"$cxx" --version | head -1
objects=()
for file in "$sdk"/src/core/{memory_posix,filesystem_posix,platform/env_posix}.cpp \
            "$tools"/../src/{audio_listener_guard,audio_startup_guard}.cpp \
            "$tools/test_audio_guards.cpp"; do
    echo "Compile $file"
    obj="$(basename "$file").o"
    "$cxx" -std=c++23 -march=x86-64-v2 -fno-char8_t -ffp-model=strict -ffp-contract=off \
        -DREX_PLATFORM_LINUX=1 -DREX_HAS_VULKAN=1 -DSPDLOG_COMPILED_LIB -DSPDLOG_FMT_EXTERNAL \
        -DNDEBUG -ffunction-sections -fdata-sections "${includes[@]}" -c "$file" -o "$obj"
    objects+=("$obj")
done
"$cxx" -Wl,--gc-sections "${objects[@]}" "$core"/{cvar,logging}.cpp.o \
    "$lib"/lib{spdlog,fmt}.a -pthread -ldl -o test_audio_guards
./test_audio_guards
