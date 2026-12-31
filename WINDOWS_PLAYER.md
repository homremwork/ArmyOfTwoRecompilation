# Windows player instructions

Use Windows 10 x64 on the i5-7600 with the GTX 1050 Ti. The Linux player builds and sends the private ZIP. The ZIP includes the runtime. **You only need File Explorer, your own game files and a working IPv6 connection for co-op.** Use a trusted copy from the host. No source checkout, Python installation, terminal commands or administrator install is needed.

## If you received the checks ZIP

Use **Extract All** into a new local folder and double-click **RUN CHECKS.cmd**. Leave the window open until the checks finish. This optional kit has no game. It runs local tests, including two controlled Windows exception tests. If it stops, send the host the first error and exit code. Keep personal paths private.

## If you received a game ZIP

1. Put your extracted European disc contents and matching Title Update 2 in `C:\AO2\GameFiles`. It should contain `default.xex`, `default.xexp`, `AO2Game` and the rest of the disc files. You can also keep them elsewhere and paste the folder path when prompted.
2. Use **Extract All** into a new folder such as `C:\AO2\r01`. Open the extracted folder. Avoid running directly inside the ZIP.
3. Double-click **SOLO.cmd** to try startup, controls, sound, saving and reloading. Solo progress is stored separately from your co-op saves.
4. For first-time co-op, double-click **SETUP.cmd**. Use a short player name different from the host's. Enter the host's IPv6 address and confirm your suggested local address. Tell the host your current IPv6 address.
5. Send the host **only** the public `self.pem` file beside SETUP. Save their public certificate as `peer.pem` beside it. Check both complete fingerprints together on a trusted call. Type `MATCH` only after they agree. Never share `key.pem`, `identity.key` or your private player folder.
6. When the host starts a connection check, double-click **CHECK CONNECTION.cmd**. The target is 300/300 replies in both directions. If your IPv6 address changes, tell the host. A firewall rule may be needed for inbound UDP 39470 from that specific host. Keep IPv6 enabled.
7. Once the host starts the same build in PLAY, double-click **PLAY.cmd**. Leave the console open. Startup checks the game files, which can take a minute. Look for **ADMITTED** on both PCs and compare the session tag. Let the host start the co-op search first, then search and join.

## If a session fails

- Close both games. Preserve your own save backup and tell the host when the problem occurred. **OPEN LOGS.cmd** opens the local diagnostics folder. Only three recorder runs are retained. Review files before sharing privately.
- To reproduce a failure, wait for the host to start TRACE. Double-click **DEBUG TRACE.cmd** and reproduce it briefly. Switch back to PLAY for normal sessions.
- For an update, extract the new ZIP into its own folder, for example `C:\AO2\r02`. Start the new folder's launcher. The same Windows account reuses your setup and co-op progress. Keep the old build and compatible save backup until you have tested the replacement. Both players must switch together.

Your private player folder is `%LOCALAPPDATA%\AO2-Coop`. The co-op saves are in `state\saves`, the solo saves in `solo\saves`. Leave this folder in place when replacing builds. Use SETUP again if your connection details change.
