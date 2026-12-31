#!/usr/bin/env bash
# Compile real non-headless objects with the configured, patched B SDK.
# A header-level compatibility check only. No generated game code or linking.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 SDK_SOURCE SDK_BUILD OBJECT_DIRECTORY" >&2
    exit 2
fi
sdk=$(realpath "$1")
build=$(realpath "$2")
src=$(realpath "$(dirname "$0")/../src")
mkdir -p "$3"
includes=(-I"$sdk/include" -I"$build/include" -I"$sdk/thirdparty")
for directory in simde simde/simde fmt/include spdlog/include sdl3/include tomlplusplus/include; do
    includes+=(-I"$sdk/thirdparty/$directory")
done
for file in coop_link identity identity_openssl coop_task_pool mouse_aim coop_input_delay coop_cmd \
            lobby_router ea_server coop_net_pump coop_sync_trace coop_state_hash ue3_reflect audio_listener_guard; do
    echo "Compile $file"
    "${CXX:-clang++}" -std=c++23 -DREX_PLATFORM_LINUX=1 -DREX_HAS_VULKAN=1 \
        -DSPDLOG_COMPILED_LIB -DSPDLOG_FMT_EXTERNAL "${includes[@]}" \
        -ffp-model=strict -ffp-contract=off -fno-char8_t -march=x86-64-v2 \
        -c "$src/$file.cpp" -o "$3/$file.sdk.o"
done
