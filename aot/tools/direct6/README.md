# Two-PC field guide for variant-b

[Stage 1 evidence](../../../STAGE1.md) · [Build both on Linux](../../../SINGLE_LINUX_BUILD.md) · [Windows installation](WINDOWS_TRANSFER.md) · [SDK routes and limits](../session_loop6.md) · [Capture and compare](../diagnostics/README.md) · [Trial ledger](campaign.csv)

**Research use between two trusted players.** First try the Ryzen 5 5600, Arch Linux and Arc A770 as host with Xenos Vulkan. Use the i5-7600, Windows 10 and GTX 1050 Ti as partner with native D3D12. Both binaries, their matching helpers and the two real network paths still need field validation. Keep builds, content, certificates, identities, IPs, logs and saves private.

## 1. Prepare the host and partner

Start with [the Linux builder](../../../SINGLE_LINUX_BUILD.md). All commands here run in Bash on the Linux host from the project root. The Windows partner follows [the player guide](../../../WINDOWS_PLAYER.md) with the private, extracted game ZIP. Use a private Windows account. Set both system clocks correctly.

```bash
py=../env/bin/python
d=aot/tools/direct6
"$py" -B "$d/check_peer.py" self-test
# Only once on a new host
"$py" -B "$d/credentials.py" ../keys
```

On Windows double-click **SETUP.cmd**. Each PC creates its own P-256 key and 90-day certificate. Exchange only the public `self.pem` files. Windows places the host's public certificate beside the launcher as `peer.pem`. On Linux save the partner's public certificate as `../keys/peer.pem`. Compare both SHA-256 fingerprints out of band before Windows enters `MATCH`. To display the two fingerprints on Arch, run the following. Omit colons when comparing. Refresh the Windows address here whenever it changes.

```bash
for public in ../keys/self.pem ../keys/peer.pem; do
    openssl x509 -in "$public" -noout -fingerprint -sha256
done
read -r -p "Arch IPv6 " arch_addr
read -r -p "Windows IPv6 " win_addr
```

Never exchange `key.pem` or `identity.key`. When certificates expire, verify the clocks. With both apps stopped, back up each player's existing setup privately. Move the old Linux keys directory aside. On Windows move `keys` and `player.json` out of `%LOCALAPPDATA%\AO2-Coop` and move aside the old public files in the release folder. Keep `state` in place. Generate new host credentials, start SETUP again and compare both new fingerprints.

Choose two assigned numeric IPv6 unicast addresses with routes to each other. Use stable global addresses across the Internet or a private routed IPv6 network. Omit brackets and scope IDs. The helpers reject link-local, multicast, unspecified and IPv4-mapped addresses. Only allow the other address through the host and router firewalls. The partner connects from an ephemeral TCP port to host TCP **39470**. Both peers send and receive UDP **39470** on that same port number. Allow ICMPv6 including Packet Too Big. Keep loopback services private. Remove temporary firewall rules after the test. Addresses may appear in process listings and errors.

Run the authenticated preflight before each session, host first and partner within 90 seconds. It opens no game services.

```bash
"$py" -B "$d/check_peer.py" host --keys ../keys --local "$arch_addr" --peer "$win_addr"
```

On Windows double-click **CHECK CONNECTION.cmd** within 90 seconds.

Both sides should see 300 requests and replies, a median and p95 round trip time, and exit 0. Check the exit status on both PCs. Each side sends about 30 probes/s over the same protected datagram implementation used by the game helper. Sizes range from 64 to 4,096 bytes before framing, exercising fragmentation. Repeat for a longer trial. Any loss warrants investigation before a campaign. The [optional raw path check](PATH.md) isolates network reachability. It uses a different, fixed TCP source port and no authentication. Run it separately.

## 2. Build privately and commit to a pair

The Linux build controller already seals and compares both builds. With both games closed, select the matching Linux version. On Windows open the new extracted folder. The launcher checks the local package and content and the two peers compare the full pair IDs automatically.

```bash
"$py" -B "$d/manifest.py" select ../versions r01
```

These local manifests detect accidental mismatches and presume trusted builds. They contain private paths. A pair ID covers the Git tree, SDK pin, CPU and compiler policy, title and patch bytes, content inventory and LF-normalized generated source inventory. Title, region and update labels encode the expected contract. The build separately requires a successful TU2 patch log. If IDs differ, compare contract fields locally. Platform-dependent generated names or source may require a generator audit. Keep admission strict until the reason is known.

Local executable, library, packaged settings and localization digests stay platform-specific. Startup rechecks installed files and scans the disc tree, which can take time. Avoid editing a sealed package or saving settings into it. If content or settings changed unexpectedly, investigate and rebuild. Keep the source, assets and tool versions used for each revision available for rollback. Use a clean runtime environment without stale `REX_*` overrides, including `net_bind_ip`, `net_xuid` and `ao2_coop_host`. Clear conflicting loader paths. Close any previous pair and leave the standard local ports free.

## 3. Run a trial

Use matching profiles and different short ASCII names. On Linux set a new run ID and the intended checkpoint label. The partner automatically receives both labels over a pinned TLS connection. Both helpers still verify the pair, settings, math, identities and trial independently in the admission handshake. Start both within the 110-second admission window. Confirm the actual checkpoint in game.

```bash
"$py" -B "$d/play.py" host play --versions ../versions --state ../state --keys ../keys --local "$arch_addr" --peer "$win_addr" --run trial01 --level start --name ArchHost
```

The Windows partner double-clicks **PLAY.cmd** for the same version. For a trace, change the Linux profile to `trace` and have the partner use **DEBUG TRACE.cmd**.

Both helpers must show `ADMITTED` and the same session tag. Both games must load the same patch. Try the host's **Campaign Mode → Search Co-op Game** first. Choose the map and difficulty and wait for the lobby. Then have the partner search. Confirm both players and start on the host. This is the intended menu path, still untested with TU2. The lobby is searchable inside this one pair. No account service, invitation, Steam, public listing, relay, VPN or virtual network adapter is used.

The launcher requests 1280×720 windowed, scale 1, 30 Hz fixed simulation, 30 fps target and the original 50 ms input rule. Check actual frame pacing, memory use, audio underruns, input delay and settings on both systems before increasing load. Avoid changing settings mid-run. Each machine needs its own saves. Use normal campaign checkpoints. No helper copies, merges or repairs saves.

## 4. Recover, trace and update

1. On a drop, divergence, stuck travel or settings warning, stop both games. Preserve each player's `diagnostics/run-*` and `saves` under `../state` on Arch and `%LOCALAPPDATA%\AO2-Coop\state` on Windows before another attempt. The partner can use **OPEN LOGS.cmd**. Record the session, exact pair, actions and checkpoint in a private copy of [campaign.csv](campaign.csv). The recorder retains only three managed runs. An abrupt crash can lose the in-memory history.
2. Compare `effective.toml`, `status.toml` and `flight.csv` using [the paired tools](../diagnostics/README.md). Restart from the same verified checkpoint with `trace` in place of `play` on both PCs and a new shared run ID. Reproduce in a single short attempt. TRACE adds detailed capture to the same optimized code and keeps the arithmetic path unchanged. Keep matching ELF symbols or PDBs for native debugging. The optional --debug-host build needs its own paired validation.
3. Diagnose the first differing input, RNG, simulation or transition. Make one fix, rebuild both versions on Arch and select the corrected version on Linux. Extract the matching Windows ZIP into its own folder. Retain the previous pair and compatible save backups for rollback.
4. Repeat the failure scene in PLAY twice, then advance one checkpoint. Continue only after a normal save, exit and resume. Exercise deaths and retries, partner actions, vehicles, cutscene skips, disrupted connections and next-day reloads. Count a repaired campaign separately from a full clean campaign on a frozen pair.
