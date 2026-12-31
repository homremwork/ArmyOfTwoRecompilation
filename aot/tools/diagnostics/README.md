# Managed campaign diagnostics

These opt-in profiles are for controlled paired trials. Use the same profile on both machines. Leave `ao2_profile` empty to keep the existing diagnostic path. The direct6 admission path requires an accepted profile. Use Python 3.11+ for the profile and CSV tools. The managed profile flag validates settings. It never silently changes defaults, loaded files or options.

## Run one trial

Set the same short, unique `AO2_RUN_ID` and `AO2_LEVEL` environment labels on both peers. Use 1–64 ASCII letters, digits, dots, underscores or hyphens. No label becomes a path. Labels are optional for capture and required for paired CSV comparison. Use separate working directories and one process per trial. Include the following arguments alongside the platform, local profile, role and networking arguments documented for the build.

Linux Bash from the repository root

```bash
export AO2_RUN_ID=trial-07 AO2_LEVEL=checkpoint-01
mapfile -t paired < <(python3 -B aot/tools/diagnostics/profile_flags.py play)
# Append "${paired[@]}" to the game command.
```

Windows PowerShell from the repository root

```powershell
$env:AO2_RUN_ID = 'trial-07'
$env:AO2_LEVEL = 'checkpoint-01'
$paired = @(py -3 -B aot/tools/diagnostics/profile_flags.py play)
# Append @paired to the game invocation.
```

Use `trace` instead of `play` for one short reproduction. The helper emits one argument per line. Avoid conflicting duplicate flags. Each mode requires exactly the 21 shared and 5 diagnostic fields listed in the adjacent TOML files. They include fixed simulation and render caps of 30, the guest's own 50 ms input margin, English voices, identical streaming fixes, and disabled state walks and raw dumps.

`OnPostSetup` calls `ao2::diagnostics::Start()` after the settings pass. It rejects missing, mistyped or mismatched values. `ao2::diagnostics::SharedSettings()` rechecks the resolved values for preflight. Pass its bytes unchanged to the peer helper. Empty means reject. These bytes are exactly `effective.toml`, ASCII in fixed key order, one `name = typed_literal` per line with LF including the last. The SDK's double getter string rounds to six decimals, so the scale is checked directly in storage. SDK setter callbacks flag later drift and invalidate future checks even after reversion. Stop and restart both clients if warned. A direct C++ write that bypasses the setter may evade the callbacks. This mechanism cannot halt an already running guest on both hosts or certify applied guest settings.

## Capture and compare

The current working directory receives `diagnostics/run-<clock-ns>/`. Archive failures before starting another trial. The local retention policy keeps up to three marked run directories' recorder files and leaves unrelated files untouched. Keep logs private. TRACE can include guest debug text and input details.

* **PLAY** writes startup metadata and the accepted settings, keeps 4,096 inline 64-byte samples in RAM and publishes one CSV plus status on freeze. No per-frame file writes. The CSV limit is below 2 MiB. Metadata fits within the remaining 4 MiB trial budget.
* **TRACE** adds two chunks each of up to 120 MiB for complete frame records and 4 MiB for events. The recorder therefore fits within 256 MiB per run. It stops accepting full records after 120 seconds from the first traced frame or when full. A dropped-record marker makes the comparison inconclusive. For a rotated file concatenate `.1` then the base file as bytes. Collect one level per run. Trigger files, optional tools, saves, shader caches and OS crash dumps are outside the recorder budget. Do not enable extra dumps or performance CSVs during these trials.
* Both modes sample once per new online record before full trace formatting. The first nonzero mismatch count, at least ten local waiting frames in the last observed second, SDK command `ao2_capture` or changed settings marks a trigger (flag bits 1, 2, 4 and 8). The first trigger survives 120 further new records. At 30 Hz a full buffer then includes 132.5 seconds before and four seconds after. Disconnect, ten seconds without progress after the first sample, or normal shutdown can freeze sooner. A background thread takes ownership before publishing `flight.csv` then `status.toml` via temporary files and rename. An abrupt crash can destroy an unexported ring, leave a partial trace or prevent durable writes. Only use completed files with matching metadata.
* The 50 ms guest path bypasses the port's adaptive delay. Its new observation counts waiting frames once, from the original return value, and reads the requested frame after the call. It leaves guest output and simulation policy intact. Verify the return convention and timing on real TU2. Debug `checkpoint` commands are blocked at send and replay in both profiles. The earlier synthetic test reproduced two peers choosing the same 1–99 sender tag, making both initiate travel. Regular campaign saves and restart logic remain unchanged.

From this folder compare locally archived peer folders and, for TRACE, complete single-session logs.

```bash
python3 -B check.py play linux/effective.toml windows/effective.toml
python3 -B flight_pair.py linux windows
python3 -B trace_pair.py --run trial-07 linux/sync_trace.log windows/sync_trace.log
```

The pair tools return 0 for equal inspected fields, 1 for differences or 2 for inconclusive coverage, invalid inputs or missing records. The CSV comparator reports CPU engine tick p95 and the first differences in +44, +46, shared RNG and input entry counts. Local timestamps are independent. Timing fields observe the previous completed engine tick, accumulated extra-draw time and most recent sync tick, all in microseconds. The first sample can include pre-level activity. Unknowns use 65535 for 16-bit quality fields and 4294967295 for unavailable 32-bit measurements including PLAY RNG call counts. Extra-draw time excludes GPU execution.

The trace comparator reads up to 256 MiB per side and 1 MiB per line, including the last complete frame. It checks F/R/I/S/P/V and optional K/L fields. Confirm pairing independently because full traces lack a session ID. Cosmetic and timing differences can be benign. Equality cannot prove synchronization. Investigate the earliest related input, RNG and actor differences before interpreting a later checksum warning. Make one fix, rebuild both installations and reproduce from the same backed-up checkpoint in PLAY before advancing.

## Reproduce the isolated tests

From the repository root, with the normal Linux game build already configured in `$BUILD` and the matching SDK runtime in `$RUNTIME` for the last command

```bash
cmake -S aot/tools/diagnostics -B /tmp/ao2-diag -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/ao2-diag -j1
ctest --test-dir /tmp/ao2-diag --output-on-failure
/tmp/ao2-diag/ao2_diag_bench
python3 -B aot/tools/diagnostics/test_sdk.py "$BUILD" "$RUNTIME"
```

Linux Clang 19.1.7 passed four CTest groups, including the fixed ring, watchdog/export/budget and wait-window checks, nine synthetic trace cases and four labeled flight comparisons. The SDK fixture linked the production adapter against the pinned Linux runtime and supplied synthetic game-only cvar registrations. Both modes matched all 26 typed fields byte for byte, rejected scale 2.0000001, and detected setter drift after reversion. The printed settings warnings in this negative test are expected. The benchmark measures synthetic ring insertion with volatile dispatch and tail verification. It excludes sampling, rendering and networking. Windows, actual title execution, exact guest field phases and end-to-end resource costs still need verification.
