# Gryphon deployment and recovery

This service-local record is subordinate to the coordinated
[Part 11 deployment profile](https://github.com/psewdon1m-exocortex/general/blob/main/PART_11_INITIAL_MULTI_SERVICE_DEPLOYMENT.md)
and the shared-agent contracts in
[Part 09](https://github.com/psewdon1m-exocortex/general/blob/main/PART_09_SERVICE_AGENTS_DEPLOYMENT_AND_LIFECYCLE.md) and
[Part 10](https://github.com/psewdon1m-exocortex/general/blob/main/PART_10_SERVICE_AGENTS_UI_AND_OPERATOR_WORKFLOWS.md).

Gryphon is installed once per host and connected to Chronos, Saturn and Mastermind through separate scoped clients. Its systemd unit preserves the runtime socket directories across restarts; Servitor installs that verified unit and repairs stale legacy container mounts. The signed release bundles its Node runtime. Bounded native HTTP transport supports the production jitless sandbox without the WebAssembly parser required by built-in fetch. The public proxy exposes only Telegram webhook POST routes; administration and service control use separate Unix sockets. Servitor TUI installs and updates Gryphon and registers/pairs adapters without selecting a consumer; each service installer provisions only its own client. Gryphon owns adapter provider tokens and identity bindings; ordinary infrastructure secrets remain in Volt. Current webhook and service command endpoint addresses are discovered through Kernel. Persistent queues and deduplication history have size/count limits, completed payloads are cleared and capacity exhaustion applies backpressure.

## Trust and operator prerequisites

The shared deployment profile includes Kernel, Volt, Saturn, Servitor and Gryphon. Servitor provides the Linux backup worker. Per-host agents are reused when healthy; attaching a service does not silently downgrade or reinstall them. On the host, `sudo servitor tui` owns Gryphon release and adapter operations; each consuming service's Settings selects a paired adapter and manages only its scoped connection. Jobs retain their identifiers across page reloads and must reach a verified terminal result.

Release manifests use detached RSA-PSS-SHA256 signatures with a per-project RSA key of at least 3072 bits. Keep Gryphon's private key only in GitHub Secrets and expose it only to the protected release-signing job. CI derives the public counterpart. Gryphon trust is pinned from inside the installer verified by Servitor's exact-version bootstrap. Servitor creates `/etc/exocortex/release-trust/gryphon.pem` before any Gryphon download and never replaces an existing mismatching key automatically. No `scp`, manual release-key fingerprint or public key downloaded beside a helper manifest is part of this trust path. Saturn also retains its Ed25519 installer signature. Use the Servitor version and bootstrap digest selected by [.release](.release/README.md).

Populate actual Kernel/Volt coordinates, service tokens and the exact server-Nginx webhook proxy hop. The Gryphon installer and Servitor host recovery create `/etc/gryphon/gryphon.env` as `0640 root:gryphon-clients`. Use it for settings and credential file paths. Store secrets in their protected credential files. The installer preserves existing operator files and their permissions. Its Telegram webhook is public but authenticated by the Telegram transport contract; operator control remains on local authenticated sockets, so `OPERATOR_CIDR` is not an authentication mechanism. Gryphon runs no embedded Nginx and uses no coturn. Secrets must not appear in links, responses, browser persistence or logs. Crawler directives supplement authenticated access; they do not hide public data from an uncooperative crawler. Resolve service data and generated link origins through Kernel; bootstrap trust and local loopback helper endpoints are explicit exceptions.

## Recovery boundaries

Keep the Access Key and helper-recovery passphrase separately from their archives. Main-service recovery retains user settings and application data while preserving or requiring re-enrollment of external host trust. Use Gryphon recovery in Servitor to capture its local database, bot bindings and protected credential state. Retain the separate recovery key. Use the installed, trusted Gryphon and Servitor builds to rehearse restore on an isolated host. Verify the service socket and an authorized consumer after restoration.

## Acceptance evidence

The seven-area policy in .github/pre-push-gate.json is required after native CI verification. Public indexing is intentionally not applicable. For an uncommitted local review run the gate with --worktree after the native checks. Gate PASS checks policy/evidence/verification linkage; it is not a substitute for executing the integration scenarios.

Qualify the connected system with real HTTP Kernel→Volt authentication, clean archives/restores, PostgreSQL and pinned SFTP, independent Volt mirror, Windows folder synchronization, network interruption/replay, signed artifact rejection, private-edge negative cases and helper installation/reuse. Record PASS, FAIL and NOT_RUN separately. Production credentials, signed publication and actual deployment remain operator provisioning operations.

See [README](README.md) for service commands.
