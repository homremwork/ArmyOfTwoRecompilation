# Repack a completed Windows build on Linux

The [one-machine build controller](../../../SINGLE_LINUX_BUILD.md) creates `windows-zips/r01.zip` automatically. Windows receives **only that ZIP**. Use [the Windows player guide](../../../WINDOWS_PLAYER.md) for unpacking, pairing, play and recovery.

## Linux operator recovery

If the two builds were sealed and the transfer folder was created but ZIP packaging failed, keep those outputs. Fix the builder's missing dependency or offline cache first. Use the same clean Git revision and the pair ID and receipt SHA-256 printed by the trusted build. Never copy a receipt from an unverified download.

Run these in the builder shell from `src`. Use a fresh ZIP destination. The cache fetch is needed only if the cache is missing. Remove an invalid cached download from the cache before retrying.

```bash
base=$(realpath ..)
py="$base/env/bin/python"
cache="$base/windows-runtime-cache"
version=r01
"$py" -B aot/tools/portable_runtime.py fetch --cache "$cache"
read -r -p "Trusted pair ID " pair_id
read -r -p "Trusted transfer receipt SHA-256 " receipt
"$py" -B aot/tools/windows_portable.py --cache "$cache" --sdk "$base/sdk-windows" \
    --toolchain "$base/llvm-mingw" --out "$base/windows-zips/$version-repacked.zip" \
    game --transfer "$base/transfer/$version" --version "$version" \
    --pair-id "$pair_id" --receipt-sha256 "$receipt"
```

If the raw transfer was never produced, rerun the documented `game` command for that version. It rechecks valid existing seals against the current tree. Use a new version for partial unsealed generation.

## Trust and contents

Only use a trusted private delivery channel. Record the ZIP's SHA-256 separately. The application files and the embedded runtime are unsigned research builds. Local inventories detect corruption or mixed revisions. A person able to replace the entire ZIP could also change its checks.

The private ZIP contains the paired Windows executable, selected DLLs, settings, localization, helpers, embedded interpreter, launchers and notices. No disc contents, title update, generated C++ sources, PDBs, build logs, saves, identities, IP addresses or private keys are packaged by the exporter. Compiled PE metadata may contain build paths. Never publish the ZIP.

Keep the exact executable, DLLs and matching PDBs privately on Linux. On Windows the first launch binds the player’s matching local content. The extracted directory gains a local path record and public certificates. Never send that working directory to another player. Retain the original archive for recovery.
