# Stage a private Windows x64 runtime from Linux

This tool starts with **two completed, trusted builds** of the same Git tree. Each has its own output, build receipts, generated inventory and default settings/localization. Match the CPU policy, Clang major and normalized generated inventory. Target selection affects validation. It does not create a Windows executable or establish Windows compatibility.

## Linux build host

[The Linux build controller](../../../SINGLE_LINUX_BUILD.md) already seals, compares and exports both completed targets. Continue at **Windows recipient** after a successful game build. The following commands are for manual packaging.

From the repository root, seal each fresh output once. If already sealed, use the two verify commands alone. Substitute your actual Clang major and paths.

```bash
set -e
d=aot/tools/direct6
linux=../versions/r01
win=../windows-out/r01
transfer=../transfer/r01
python3 -B "$d/manifest.py" seal "$linux" --repo . --clang 23
python3 -B "$d/manifest.py" seal "$win" --repo . --clang 23 --platform windows
pair=$(python3 -B "$d/manifest.py" verify "$linux")
test "$pair" = "$(python3 -B "$d/manifest.py" verify "$win" --platform windows)"
python3 -I -B "$d/package_windows.py" export "$win" "$transfer" --repo . --pair-id "$pair"
```

Record the full pair ID, receipt SHA-256 and installer SHA-256 from the successful export. Communicate these three values independently over a trusted channel. Privately transfer only the new transfer directory to the other machine. Keep paths, file names and bytes intact. The pair ID covers the shared contract. The receipt additionally binds the particular Windows runtime, its settings and helper bytes. The digests depend on trusting the builder.

Export stages the PE32+ AMD64 executable and DLLs already covered by the seal, checked-in default resources, project license, selected helper scripts and pinned direct Python requirements. It checks PE headers without executing the files. It excludes the separate disc and update, generated guest sources, SDK, symbols, private build receipts, saves, identities, keys and logs. Keep matching PDBs and source privately on the builder. Keep the executable private too. Compiled PE files can include developer path metadata. LLVM-MinGW uses Windows 10 UCRT and the staged libc++.dll and libunwind.dll from the pinned toolchain. A separate MSVC build may require a matching Microsoft C++ redistributable.

## Windows recipient

Use Python 3.11+ and a trusted local copy of the exact matching disc contents with the update. Keep this content in a separate stable path. The destination must be new. No compiler, Git or source checkout is required on the recipient. In PowerShell, confirm each native command succeeded before continuing.

```powershell
$transfer = 'C:\AO2\transfer\r01'
$assets = 'D:\Private\EU-assets'
$versions = 'C:\AO2\versions'
$dest = Join-Path $versions 'r01'
$pair = Read-Host 'Trusted full pair ID'
$receipt = Read-Host 'Trusted transfer receipt SHA-256'
$expected = Read-Host 'Trusted installer SHA-256'
$installer = Join-Path $transfer 'tools\direct6\package_windows.py'
if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne $expected) { throw 'Wrong installer' }
py -3 -I -B $installer install $transfer $dest --assets $assets --pair-id $pair --receipt-sha256 $receipt
if ($LASTEXITCODE) { throw 'Install failed' }
py -3 -I -B $installer verify $dest --pair-id $pair --receipt-sha256 $receipt
if ($LASTEXITCODE) { throw 'Verification failed' }
$d = Join-Path $dest 'tools\direct6'
py -3 -B "$d\manifest.py" select $versions r01
if ($LASTEXITCODE) { throw 'Selection failed' }
```

The installer verifies the trusted receipt and every transferred payload hash before loading the manifest helper. It checks the separately supplied image, patch and complete content inventory, then publishes the staged directory by rename. Only the local manifest records the recipient's absolute asset path. The installer leaves the active selection and all player data alone. Use the local `manifest.py select` on each computer separately.

Use the installed `$d\requirements.txt` in a separate virtual environment. Follow [the field guide](README.md) for private credentials, preflight, play and recovery, using the installed `$d` and explicit versions, state and keys paths. Always run Python helpers with `-B` to avoid changing a sealed directory. Retain the prior version, trusted digests, helpers and each player's own compatible save backup for rollback.

## Verification scope

Run `python3 -B aot/tools/direct6/test_package_windows.py` with Clang and lld-link on PATH. The Linux tests build small, unrelated PE32+ AMD64 programs and use synthetic text fixtures for inventory checks. They substitute only the unavailable title input readers. They do not execute Windows code, generate title code, or validate a game release.
