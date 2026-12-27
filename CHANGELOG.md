# Changelog

## 1.10.0 (2026-12-27)

### Added

- `Sandbox.get_ssh_audit()` and `AsyncSandbox.get_ssh_audit()` calling `GET /api/v1/sandboxes/{sandboxId}/ssh-audit` and validating the snapshot (username, active sessions, accepted/failed counts, recent auth events, log availability, alert threshold/triggered, checkedAt).
- Bundled `corevelos-ssh` Agent Skill (14 skills / 27 files).

### Changed

- SSH docstrings/README/tests aligned with direct-WebSocket-only access: no legacy gateway, API-provided username (`root` OSS / non-root `corevelos` managed cloud), account `.ssh/authorized_keys`, optional per-sandbox `hostKey`, session-terminating revocation, expiry-only-blocks-new-logins, and paused 409 semantics.
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.10.0`.

## 1.9.1 (2026-12-26)

### Added

- `create_ssh_token()` and `add_ssh_key()` responses now document the optional per-sandbox `hostKey` (SSH host public key returned on first grant; pin it in `known_hosts`).
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.9.1`.


## 1.9.0 (2026-12-26)

### Added

- Added `Sandbox.resize(cpu=..., memory=...)` and `AsyncSandbox.resize(cpu=..., memory=...)` for live CPU/memory scale-up on a running sandbox via `POST /api/v1/sandboxes/{sandboxId}/resize`. `cpu` is a whole-vCPU target in millicores (1000–64000, 1000-millicore steps) and `memory` is a MiB target (128–262144, 128-MiB steps); at least one is required, omitted dimensions are preserved, and responses are validated for `sandboxId`, `cpuCount`, and `memoryMB`. Empty calls raise `ValueError`; server 400/404/409/503 errors propagate as `CorevelosApiError`. Added sync/async mock-HTTP tests and a README example.

### Changed

- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.9.0`.

## 1.8.0 (2026-12-26)

- Updated `Sandbox` and `AsyncSandbox` SSH access methods for direct SSH over WebSocket to guest `sshd` through CubeProxy: `create_ssh_token` now returns a one-time OpenSSH `privateKey` plus `host`, `port`, `username`, `proxyCommand`, and `command` (no bearer `token`); `create_ssh_key` returns `proxyCommand` and `command`; list responses include optional `sshAccess` (`domain`, `wsPort`, `publicPort`, `username`, `proxyCommand`) alongside the legacy optional `gateway`. Revoking a grant removes the injected key from the guest's `/root/.ssh/authorized_keys`.
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.8.0`.
- Updated README SSH documentation and tests for the direct WebSocket SSH contract.

## 1.7.0 (2026-12-26)

- Added `Ci` (exported from `corevelos`) for the CI runner surface (`/api/v1/ci`): `overview`, `list_jobs`, `get_job`, `logs`, `get_public_repos`, `update_public_repos`, `connect_github`, and `disconnect_github`. Reads work with a `cv_` API key; `update_public_repos`, `connect_github`, and `disconnect_github` are session-only and raise `CorevelosApiError` with status 403 for API-key callers.
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.7.0`.
- Documented the `Ci` client in the README.

## 1.6.0 (2026-12-26)

- Added SSH gateway methods on `Sandbox` and `AsyncSandbox`: `create_ssh_token`, `list_ssh_tokens`, `revoke_ssh_token`, `revoke_all_ssh_tokens`, `create_ssh_key`, `list_ssh_keys`, `revoke_ssh_key`, and `revoke_all_ssh_keys`, with tests and README documentation.
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.6.0`.

## 1.5.0 (2026-12-21)

- Fixed `Hosting.suggest_github_port` request payload to wrap GitHub source fields inside `source: { kind: "github", ... }` and added `builder`, `dockerfile`, and `command` parameters (matching `HostedPortSuggestionRequestSchema`).
- Added `Hosting.previews`, `Hosting.bind`, `Hosting.unbind`, `Hosting.create_client`, `Hosting.revoke_client`, `Hosting.dns_connect`, `Hosting.github_connect`, and `Hosting.disconnect_github_installation`.
- Added `Sandbox.get_ai_gateway` and `Sandbox.set_ai_gateway` for desktop Auto Managed AI Gateway / BYOK toggling.
- Updated bundled Agent Skills to all 13 canonical skills (26 files), adding `corevelos-desktop`, `corevelos-byoc`, and the `corevelos-hosting` Deploy from GitHub runbook (`references/github-deploy-workflow.md`), and fixing the network policy `inject` schema docs.
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.5.0`.

## 1.4.0 (2026-12-19)

- Added `Byoc` and `AsyncByoc` clients covering the Self-Serve BYOC Nodes surface (`/api/v1/byoc`): workspace summary & eligibility, flat-monthly USD pricing previews, billing settings, one-time enrollment tokens, node inventory & lifecycle (`update_node`, `rotate_node_credential`, `disconnect_node`, `remove_node`, `list_node_templates`), monthly per-node USD invoices, and reverse-tunneled BYOC sandboxes (`list_sandboxes`, `create_sandbox`, `get_sandbox`, `run_command`, `read_file`, `write_file`, `pause_sandbox`, `resume_sandbox`, `kill_sandbox`).
- Bumped default `X-Corevelos-Client` / `User-Agent` header to `corevelos-sdk-py/1.4.0`.

## 1.3.1 (2026-12-16)

- Send `X-Corevelos-Client: corevelos-sdk-py/1.3.1` and `User-Agent` headers on all sync and async API requests with optional `client_tag` override on `CorevelosClient` and `AsyncCorevelosClient`.

## 1.3.0 (2026-12-14)

- Added `Databases` and `AsyncDatabases` clients covering all 26 Managed PostgreSQL 17 endpoints (lifecycle, credentials/rotation, auto-pause/archive, CoW & PITR branching, backups/restore, extensions, Database Studio SQL/tables/rows, metrics, and logs).
- Added `Hosting` client for hosted services, resize, OCI image resolution, App Catalog deploys, custom domains, env vars, releases, and container registries.
- Fixed `Schedules` sandbox option forwarding (`cpu`, `memory`, `rootfs_size`, `backend`, `idle_timeout_seconds`, `paused_ttl_seconds`, `project_id`, `restart_policy`, `liveness_probe`, `auto_pause_memory`) and added `job`, `runs`, and `run`.
- Added `get_limits`, `Billing.get_wallet` / `list_wallet_ledger` / `get_tiers` / `set_spend_cap`, `Keys.create` / `revoke` / `usage`, `Volumes.attach_volume`, `AsyncSandbox` parity helpers (`attach_volume`, `fork`, `set_network_policy`, `get_network_state`, `get_metrics`, `get_logs`), `WEBHOOK_EVENT_TYPES` (including database events), and `corevelos.e2b.Sandbox.create` compute/storage flags.
- Updated bundled Agent Skills to all 11 canonical skills (including `corevelos-databases`).

## 1.2.0 (2026-12-12)

- Added optional `rootfs_size` parameter to `Sandbox.create(...)` and `AsyncSandbox.create(...)` (serializes as `rootfsSize`, e.g. `"10Gi"`).
- Bundled the 10 canonical Corevelos Agent Skills (`agentskills.io`) inside `corevelos/skills/` for version-pinned skill extractors, alongside standalone (`npx skills add Corevelos/skills`), CLI (`corevelos skills install`), and MCP (`SEP-2640`) channels.

## 1.1.0 (2026-12-08)

- Added `AsyncCorevelosClient` and `AsyncSandbox` backed by pooled `httpx` (`max_connections=300`, `max_keepalive_connections=100`) with automatic jittered exponential backoff and `Retry-After` handling on transient `429`/`503` responses.
- Added automatic `Idempotency-Key` generation on sandbox creates, plus `bulk_kill`, `get_quota_summary`, `list_groups`, and 200-row paginated metadata filtering.
- Added multi-tenant sandbox primitives across both sync and async clients: `idle_timeout_seconds`, `paused_ttl_seconds`, `create_preview_token`, `get_preview_url(port, signed=True)`, `create_scoped_token`, `files.watch()` SSE streaming, and the `Tenants` resource client for per-tenant quotas and attribution.
- Added runtime v0.9.0 parameters: post-restore `cpu`/`memory`, `max_cpu`/`max_memory`, `lifecycle` hooks, `inject_guest_agent`, and snapshot `ttl_seconds`.

## 1.0.1 (2026-12-06)

- Expanded package README and PyPI metadata.

## 1.0.0 (2026-12-06)

- Initial release with Sandbox, E2B facade, Schedules, Webhooks, Templates, Volumes, Snapshots, Billing, and Keys surfaces.
