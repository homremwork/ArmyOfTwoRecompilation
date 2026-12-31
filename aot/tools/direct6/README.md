# Two-PC field guide for variant-b

[Stage 1 evidence](../../../STAGE1.md) · [Build both on Linux](../../../SINGLE_LINUX_BUILD.md) · [Windows installation](WINDOWS_TRANSFER.md) · [SDK routes and limits](../session_loop6.md) · [Capture and compare](../diagnostics/README.md) · [Trial ledger](campaign.csv)

**Research use between two trusted players.** First try the Ryzen 5 5600, Arch Linux and Arc A770 as host with Xenos Vulkan. Use the i5-7600, Windows 10 and GTX 1050 Ti as partner with native D3D12. Both binaries, their matching helpers and the two real network paths still need field validation. Keep builds, content, certificates, identities, IPs, logs and saves private.

## 1. Prepare each machine without game files

When using the Linux builder, run Windows commands with the installed helpers and an external venv. Skip the native build and manual seal steps. For independent builds, use one checkout of the same Git commit per PC with LF line endings and short local paths. Start at the repository root in each shell. Use Python 3.11+ with TLS 1.3. Keep the environment, two private directories and version folders outside the checkout. Use a private user account and restrict the directories to that user, especially on Windows. Set both system clocks correctly.

On Arch in Bash

```bash
python3 -m venv ../env
py=../env/bin/python
d=aot/tools/direct6
"$py" -m pip install -r "$d/requirements.txt"
"$py" -B "$d/check_peer.py" self-test
"$py" -B "$d/credentials.py" ../keys
read -r -p "Arch IPv6 " arch_addr
read -r -p "Windows IPv6 " win_addr
```

On Windows in PowerShell

```powershell
py -3 -m venv ../env
$python = "../env/Scripts/python.exe"
$d = "aot/tools/direct6"
& $python -m pip install -r "$d/requirements.txt"
& $python -B "$d/check_peer.py" self-test
& $python -B "$d/credentials.py" ../keys
$ArchAddr = Read-Host "Arch IPv6"
$WinAddr = Read-Host "Windows IPv6"
```

Run `credentials.py` once per PC. Each generates a different P-256 key and a 90-day certificate. Exchange **only** `self.pem` with each other over a trusted channel. Store the other computer's certificate as `../keys/peer.pem` on each PC. Confirm its DER SHA-256 with the fingerprint displayed by the other person. With OpenSSL, run `openssl x509 -in ../keys/peer.pem -noout -fingerprint -sha256` and ignore the separators and letter case. Use a fresh directory and exchange certificates again when they expire. Keep `key.pem` private. The game has its own persistent identity in `../state/identity.key`. Never clone one player's state onto the other PC.

Choose two assigned numeric IPv6 unicast addresses with routes to each other. Use stable global addresses across the Internet or a private routed IPv6 network. Omit brackets and scope IDs. The helpers reject link-local, multicast, unspecified and IPv4-mapped addresses. Only allow the other address through the host and router firewalls. The partner connects from an ephemeral TCP port to host TCP **39470**. Both peers send and receive UDP **39470** on that same port number. Allow ICMPv6 including Packet Too Big. Keep loopback services private. Remove temporary firewall rules after the test. Addresses may appear in process listings and errors.

Run the authenticated preflight before each session, host first and partner within 90 seconds. It opens no game services.

```bash
"$py" -B "$d/check_peer.py" host --keys ../keys --local "$arch_addr" --peer "$win_addr"
```

```powershell
& $python -B "$d/check_peer.py" partner --keys ../keys --local $WinAddr --peer $ArchAddr
```

Both sides should see 300 requests and replies, a median and p95 round trip time, and exit 0. Check the exit status on both PCs. Each side sends about 30 probes/s over the same protected datagram implementation used by the game helper. Sizes range from 64 to 4,096 bytes before framing, exercising fragmentation. For a longer trial pass `--count 18000` on both sides. Any loss warrants investigation before a campaign. The [optional raw path check](PATH.md) isolates network reachability. It uses a different, fixed TCP source port and no authentication. Run it separately.

## 2. Build privately and commit to a pair

Follow the [build guide](../research_build.md) on each PC. Use `--out ../versions/r01` for **all** SDK, probe and game commands on that PC and a separate output for headless tests. Use fresh SDK clones with the same overlay. Verify both CPUs and operating systems support the selected ISA. The initial target is x86-64-v3, Clang 19, EU TU2 and no DLC. Check the actual title, media ID, applied patch, generated hook coverage and loaded libraries on each system. Independently test offline boot, gamepad, mouse, audio, graphics, save and reload first. Back up profiles with the game closed.

After a successful build, run these from the same commit, using each PC's venv Python. Substitute the recorded Clang major if needed. The commands work in either shell when the venv is active.

```text
python -B aot/tools/direct6/manifest.py seal ../versions/r01 --repo . --clang 19
python -B aot/tools/direct6/manifest.py verify ../versions/r01
python -B aot/tools/direct6/manifest.py select ../versions r01
```

Compare the **full pair IDs** privately. These local manifests detect accidental mismatches and presume trusted builds. They contain private paths. A pair ID covers the Git tree, SDK pin, CPU and compiler policy, title and patch bytes, content inventory and LF-normalized generated source inventory. Title, region and update labels encode the expected contract. The build separately requires a successful TU2 patch log. If IDs differ, compare contract fields locally. Platform-dependent generated names or source may require a generator audit. Keep admission strict until the reason is known.

Local executable, library, packaged settings and localization digests stay platform-specific. Startup rechecks installed files and scans the disc tree, which can take time. Avoid editing a sealed package or saving settings into it. If content or settings changed unexpectedly, investigate and rebuild. Keep the source, assets and tool versions used for each revision available for rollback. Use a clean runtime environment without stale `REX_*` overrides, including `net_bind_ip`, `net_xuid` and `ao2_coop_host`. Clear conflicting loader paths. Close any previous pair and leave the standard local ports free.

## 3. Run a trial

Use the same profile, run and level label and different short ASCII names. Use one fresh run ID per attempt. Start both commands close together. The helper allows 110 seconds from local readiness to the two-sided admission barrier, including game startup. The run and level are operator labels. Confirm the actual checkpoint in the game.

```bash
"$py" -B "$d/play.py" host play --versions ../versions --state ../state --keys ../keys --local "$arch_addr" --peer "$win_addr" --run trial01 --level start --name ArchHost
```

```powershell
& $python -B "$d/play.py" partner play --versions ../versions --state ../state --keys ../keys --local $WinAddr --peer $ArchAddr --run trial01 --level start --name WinPartner
```

Both helpers must show `ADMITTED` and the same session tag. Both games must load the same patch. Try the host's **Campaign Mode → Search Co-op Game** first. Choose the map and difficulty and wait for the lobby. Then have the partner search. Confirm both players and start on the host. This is the intended menu path, still untested with TU2. The lobby is searchable inside this one pair. No account service, invitation, Steam, public listing, relay, VPN or virtual network adapter is used.

The launcher requests 1280×720 windowed, scale 1, 30 Hz fixed simulation, 30 fps target and the original 50 ms input rule. Check actual frame pacing, memory use, audio underruns, input delay and settings on both systems before increasing load. Avoid changing settings mid-run. Each machine needs its own saves. Use normal campaign checkpoints. No helper copies, merges or repairs saves.

## 4. Recover, trace and update

1. On a drop, divergence, stuck travel or settings warning, stop both games. Preserve both `../state/diagnostics/run-*` folders and back up each player's `../state/saves` separately before another attempt. Record the session, exact pair, actions and checkpoint in a private copy of [campaign.csv](campaign.csv). The recorder retains only three managed runs. An abrupt crash can lose the in-memory history.
2. Compare `effective.toml`, `status.toml` and `flight.csv` using [the paired tools](../diagnostics/README.md). Restart from the same verified checkpoint with `trace` in place of `play` on both PCs and a new shared run ID. Reproduce in a single short attempt. TRACE adds detailed capture to the same optimized code and keeps the arithmetic path unchanged. Keep matching ELF symbols or PDBs for native debugging. An unoptimized debugger build needs its own paired validation.
3. Diagnose the first differing input, RNG, simulation or transition. Make one fix, rebuild and seal both versions in new `r02` folders. With the games closed, verify both IDs, then run `manifest.py select ../versions r02` on both. Retain the previous pair and each player's old saves. Roll back by selecting `r01` and using its original sources, helper and compatible save backups. The selection is atomic on each PC separately. Peer agreement catches a half-updated pair.
4. Repeat the failure scene in PLAY twice, then repeat with roles swapped. Continue only after a normal save, exit and resume. Exercise deaths and retries, partner actions, vehicles, cutscene skips, disrupted connections and next-day reloads. Count a repaired campaign separately from a full clean campaign on a frozen pair.
