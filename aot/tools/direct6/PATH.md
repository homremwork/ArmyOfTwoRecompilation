# Two-peer IPv6 path check

Run this before testing the game. It uses Python 3.9+ and the standard library. The only required file on each computer is `path6.py`. Use a trusted peer. The test contacts only the numeric address and port you enter. It has no discovery, relay or credential mechanism.

## Arch Linux host and Windows 10 partner

1. Privately exchange the two IPv6 addresses. On Arch inspect `ip -6 addr show scope global`. On Windows use `Get-NetIPAddress -AddressFamily IPv6 -AddressState Preferred`. Select a currently assigned, stable address with a route to the other computer. Across the Internet use globally routable unicast addresses. A routed private IPv6 network also works. Do not enter brackets, DNS names, zone IDs, link-local addresses or IPv4-mapped addresses.
2. Check both host firewalls and any router IPv6 filters. Only permit the other computer's address to the selected local address on TCP and UDP port 39470 for the duration of the test. The partner initiates TCP. Both peers initiate UDP. If outbound policy is restrictive, permit this same peer and port pair. Remove temporary exceptions afterwards. No router discovery, IPv4 forwarding or firewall shutdown is needed.
3. Put each terminal in the folder containing the script. Prepare the address variables on both computers first. The prompts keep literal addresses out of the command history. Addresses remain visible on screen, in process arguments and potentially in OS logs. Avoid sharing these details.

On Arch Linux in Bash run

```bash
read -r -p "Arch IPv6 " arch_addr
read -r -p "Windows IPv6 " win_addr
```

On Windows 10 in PowerShell run

```powershell
$ArchAddr = Read-Host "Arch IPv6"
$WinAddr = Read-Host "Windows IPv6"
```

Start the host on Arch

```bash
python3 path6.py host --local "$arch_addr" --peer "$win_addr" --timeout 60
```

When the host prints `READY`, start the Windows partner

```powershell
py -3 .\path6.py join --local $WinAddr --peer $ArchAddr --timeout 60
```

Repeat with the roles swapped to check TCP initiation in both directions. Keep the local and peer variables unchanged on each machine. If TCP is still in TIME_WAIT, wait or add `--port 39471` on both machines and adjust the temporary firewall rules. Both protocols use the same local port. `--peer-port` defaults to the local port. For asymmetric tests specify the other endpoint's port explicitly on each side.

## What passes

Both processes must print `TCP handshake passed`, show three replies for each UDP size, report zero losses out of **24** combined replies and exit 0. Both print the same combined count. A nonzero result calls for checking current addresses, routes, port availability, firewall rules and measured UDP loss before integrating the game. Exit 1 indicates a probe failure or missed reply. Exit 2 indicates invalid arguments. A single failure does not locate the fault.

The sockets use `AF_INET6` and `IPV6_V6ONLY` with explicit binds. The host checks both the accepted TCP address and source port. Both peers connect their UDP socket to the single configured endpoint. Each short-lived run exchanges a fresh TCP tag and tries three UDP requests per direction at **64, 512, 1200 and 1232 bytes**. These sizes include the probe header and exclude UDP and IP headers. The receiver generates one equal-sized response for each exact expected request in its current phase. It ignores duplicates. The tag separates runs and provides no peer authentication or encryption.

Each UDP request has a 300 ms response deadline. Late packets count as lost. The output shows the median round-trip time of successful requests at each size as observed by the sender. The default `--timeout 15` bounds TCP setup and then separately bounds the entire exchange in seconds. Choose a value from above zero through 120. Three samples per size show immediate reachability only. The test cannot establish sustained quality, path MTU, game packet compatibility, simulation agreement or campaign playability. The eventual transport must budget space for any extra encapsulation.

## Local reproduction

```bash
python3 local_pair.py
python3 -B test_path6.py
```

The pair runner starts two processes using distinct temporary ports and the address `::1`. On Windows replace `python3` with `py -3`. Both test scripts require the adjacent `path6.py`. The rejection tests check invalid addresses, an unexpected TCP source port, deadline expiry, unexpected UDP sources, malformed packets, duplicate suppression and one deliberately omitted echo. An unrelated UDP sender may receive an OS refusal or time out.
