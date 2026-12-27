# Corevelos Python SDK

Official Python SDK for Corevelos — sync (`Sandbox`) and high-concurrency async (`AsyncSandbox`) clients backed by pooled `httpx` for fast, hardware-isolated MicroVM sandboxes, parallel AI agent evals, RL rollouts, and multi-tenant workspaces.

* **Website:** https://corevelos.com
* **Console:** https://app.corevelos.com
* **Documentation:** https://corevelos.com/docs/sdk-cli
* **Source:** https://github.com/Corevelos/corevelos-sdk-python
* **Control Plane:** https://github.com/Corevelos/Corevelos
* **MicroVM Runtime:** https://github.com/Corevelos/Corevelos-runtime

## Installation

Requires Python **3.10** or later.

```bash
pip install corevelos
```

From a local source checkout:

```bash
python -m pip install ".[dev]"
python -m pytest
```

## Authentication

Create an API key in the [Corevelos Console](https://app.corevelos.com) and export it in your environment:

```bash
export COREVELOS_API_KEY="cv_your_project_key"
```

By default, the SDK connects to `https://api.corevelos.com`. For another trusted deployment, set `COREVELOS_API_URL` or pass `api_base_url` / `api_key` directly to `CorevelosClient` or `Sandbox.create`.

## Quickstart

```python
from corevelos import Sandbox

sandbox = Sandbox.create(template="corevelos-base", timeout_seconds=300)
try:
    result = sandbox.commands.run("python3 --version")
    print(result["exitCode"], result["stdout"])
finally:
    sandbox.kill()
```

## Parallel Evals & RL Rollouts (`AsyncSandbox`)

`AsyncCorevelosClient` uses a high-concurrency `httpx.AsyncClient` pool (`max_connections=300`, `max_keepalive_connections=100`), automatically sends `Idempotency-Key` headers on sandbox creates, and retries transient `429`/`503` responses with jittered `Retry-After` backoff:

```python
import asyncio
from corevelos import AsyncCorevelosClient, AsyncSandbox

async def main():
    sem = asyncio.Semaphore(50)
    run_id = "eval-2026-01"
    async with AsyncCorevelosClient(max_connections=300, max_retries=5) as client:
        async def eval_task(task_id: str):
            async with sem:
                async with await AsyncSandbox.create(
                    client=client,
                    metadata={"run_id": run_id, "task_id": task_id},
                    timeout_seconds=300,
                    auto_pause=False,
                ) as sb:
                    res = await sb.commands.run("pytest -q")
                    return task_id, res["exitCode"]

        try:
            results = await asyncio.gather(
                *(eval_task(f"t-{i}") for i in range(100)),
                return_exceptions=True,
            )
            print("Completed:", len(results))
        finally:
            await AsyncSandbox.bulk_kill(client=client, metadata={"run_id": run_id})

asyncio.run(main())
```

## Multi-Tenant Workspaces (Auto-Pause/Wake, Signed Previews, Scoped Tokens & Tenant Caps)

```python
from corevelos import CorevelosClient, Sandbox, Tenants

client = CorevelosClient()
Tenants(client).upsert_quota(
    project_id,
    "usr_alice",
    max_running_sandboxes=2,
    spend_cap_micros=5_000_000,  # $5.00/mo hard cap
)

sb = Sandbox.create(
    client=client,
    project_id=project_id,
    exposure="restricted",
    auto_pause=True,
    auto_resume=True,
    idle_timeout_seconds=600,
    paused_ttl_seconds=7 * 86_400,
    metadata={"tenant_id": "usr_alice"},
)
preview_url = sb.get_preview_url(3000, signed=True, ttl_seconds=900)
browser_token = sb.create_scoped_token(
    scopes=["exec", "pty", "files", "ports"],
    allowed_ports=[3000],
    ttl_seconds=900,
)
```

## Working with Files & Code

```python
from corevelos import Sandbox

sandbox = Sandbox.create()
try:
    # Text and binary file I/O
    sandbox.files.write("/workspace/hello.txt", "hello corevelos\n")
    print(sandbox.files.read("/workspace/hello.txt"))

    sandbox.files.write_bytes("/workspace/data.bin", b"\x00\x01\x02")
    raw = sandbox.files.read_bytes("/workspace/data.bin")
    entries = sandbox.files.list("/workspace")

    # Stateful code execution kernel
    execution = sandbox.run_code("x = 21 * 2\nx")
    print(execution["results"])
finally:
    sandbox.kill()
```

## Background Processes & Terminals (PTY)

```python
pid = sandbox.commands.run_in_background("echo starting && sleep 1 && echo done")
for event in sandbox.commands.stream_output(pid):
    print(event["type"], event)

session = sandbox.pty.connect(
    on_data=lambda chunk: print(chunk.decode(errors="replace"), end=""),
    cols=80,
    rows=24,
)
session.ready.wait(timeout=10)
session.input(b"ls -la\n")
session.close()
```

## Lifecycle, Snapshots & Preview URLs

* **Lifecycle:** `sandbox.pause()`, `sandbox.resume()`, `sandbox.refresh()`, `sandbox.resize(cpu=..., memory=...)`, `sandbox.set_timeout(...)`, `sandbox.fork()`, `sandbox.kill()`, `Sandbox.bulk_kill(...)`, `Sandbox.get_quota_summary()`, `Sandbox.list_groups()`
* **Snapshots:** `snap = sandbox.create_snapshot(name="checkpoint", ttl_seconds=86400)`, `sandbox.rollback(snap["snapshotId"])`
* **Preview URLs & Browser Tokens:** `sandbox.get_preview_url(3000, signed=True)`, `sandbox.create_preview_token(3000)`, `sandbox.create_scoped_token(scopes=[...])`, `sandbox.files.watch("/workspace")`
* **SSH access (direct SSH over WebSocket):** `sandbox.create_ssh_token(...)`, `sandbox.list_ssh_tokens()`, `sandbox.revoke_ssh_token(token_id)`, `sandbox.revoke_all_ssh_tokens()`, `sandbox.create_ssh_key(public_key, label="ci")`, `sandbox.list_ssh_keys()`, `sandbox.revoke_ssh_key(key_id)`, `sandbox.revoke_all_ssh_keys()`, `sandbox.get_ssh_audit()` (also on `AsyncSandbox`; see below)
* **Observability & Cost:** `sandbox.get_metrics()`, `sandbox.get_logs()`, `sandbox.get_cost()`

### Live CPU & memory resize

`Sandbox.resize` (and `AsyncSandbox.resize`) scales a running sandbox's CPU
and/or memory up in place. `cpu` is a whole-vCPU target in millicores
(1000–64000, 1000-millicore steps); `memory` is a MiB target (128–262144,
128-MiB steps). At least one target is required and an omitted dimension keeps
its current allocation. Scale-up only: a paused, busy or capacity-exhausted
sandbox raises `CorevelosApiError` with status `409`, over-ceiling targets raise
`400`, and a runtime without live resize raises `503`.

```python
from corevelos import Sandbox

sandbox = Sandbox.create(template="corevelos-base")
try:
    resized = sandbox.resize(cpu=4000, memory=8192)
    print(resized["cpuCount"], resized["memoryMB"])  # 4 8192

    # Partial resize keeps the other dimension unchanged.
    bigger_memory = sandbox.resize(memory=16384)
    print(bigger_memory["cpuCount"], bigger_memory["memoryMB"])
finally:
    sandbox.kill()
```

The same method is available on `AsyncSandbox` as
`await sandbox.resize(cpu=..., memory=...)`.

## SSH access (direct SSH over WebSocket)

SSH connects straight to the guest's `sshd` over WebSocket through CubeProxy at
`wss://<wsPort>-<sandboxId>.<domain>` (default `wsPort` 8081, public port 443).
There is no SSH gateway in the API, no public port 2222, and no
token-as-username login. Requires an SSH-ready template with the SSH overlay
(first-party `corevelos-base`, `corevelos-docker`, `corevelos-opencode`,
`corevelos-codex-cli`, `corevelos-swe-bench`, `corevelos-rlvr-code`,
`corevelos-desktop-cua`, `corevelos-postgres-17`, or
`corevelos-hosted-builder`).

### Login account

Use the `username` returned by the grant response — the guest account comes
from the API. Self-hosted/OSS deployments use `root` by default; the managed
cloud uses the non-root `corevelos` account, provisioned in the guest on the
first SSH grant with passwordless sudo. In non-root mode root key login is
disabled (`PermitRootLogin no`), so always connect as the returned `username`
rather than hard-coding `root`.

`create_ssh_token` returns a one-time `privateKey` (OpenSSH PEM) only once;
save it with mode `0600`. Its public half is written to the guest account's
`.ssh/authorized_keys` (`/root/.ssh/authorized_keys` for `root`,
`/home/<username>/.ssh/authorized_keys` for a non-root account) with an
`expiry-time` option and a per-grant marker. `create_ssh_key` writes a
customer-owned public key to that same file; the matching private key never
leaves your machine. List responses return grant metadata only and never
private keys.

### Example

```python
from pathlib import Path

sandbox = Sandbox.create(template="corevelos-docker")

token = sandbox.create_ssh_token(label="laptop", ttl_seconds=3600)
key_path = Path("/tmp/corevelos-docker-key")
key_path.write_text(token["privateKey"])
key_path.chmod(0o600)
print(token["command"])  # corevelos sandbox ssh <sandboxId>
print(token["host"], token["port"], token["username"])  # 8081-<sandboxId>.<domain> 443 <username>
print(token.get("hostKey"))  # ssh-ed25519 ... — pin in known_hosts when present
print(token["proxyCommand"])  # corevelos sandbox ssh-proxy <sandboxId>

key = sandbox.create_ssh_key(
    Path("~/.ssh/id_ed25519.pub").expanduser().read_text().strip(),
    label="laptop",
)
print(key["command"])  # ssh -i <your-private-key> -o ProxyCommand='corevelos sandbox ssh-proxy <sandboxId>' <username>@<sandboxId>

listing = sandbox.list_ssh_keys()
items = listing["items"]  # metadata only; private keys are never listed
ssh_access = listing.get("sshAccess")  # domain, wsPort, publicPort, username, proxyCommand
sandbox.revoke_ssh_token(token["record"]["id"])
```

### Host key pinning

Grant responses include an optional `hostKey` (`ssh-ed25519 ...`): the
sandbox's per-sandbox SSH host public key, rotated on the first SSH grant and
kept across pause/resume. Pin it in `known_hosts` with
`StrictHostKeyChecking=yes` (the `corevelos sandbox ssh` command does this
automatically with a temporary `known_hosts`):

```python
host_key = token.get("hostKey")
if host_key:
    with (Path.home() / ".ssh" / "known_hosts").open("a") as known_hosts:
        known_hosts.write(f"{sandbox.sandbox_id} {host_key}\n")
```

Older templates/APIs may omit `hostKey` (rotation is best-effort); then fall
back to `StrictHostKeyChecking=accept-new` with a persistent `known_hosts`, as
the CLI does, so later key changes are still rejected.

### Expiry, revocation, and pause

- **TTL/expiry:** `ttl_seconds` defaults to 3600 and is capped at 86400 (24 h);
  `create_ssh_key`'s `ttl_seconds` is optional. Expiry adds an `expiry-time`
  authorized_keys option and only blocks **new** logins; an already-open
  session is not terminated.
- **Revocation:** revoking a token or key removes its marked line from the
  guest account's `.ssh/authorized_keys` and terminates the sandbox's active
  guest `sshd` session processes (the listener stays up). Both new logins and
  open sessions end.
- **Pause/resume:** grant creation requires a running sandbox (`409
  sandbox_not_running` when paused; a sandbox created with `auto_resume=True`
  wakes first). Revoking while paused returns `409 sandbox_paused` until the
  sandbox is resumed, so revocation never reports success while a usable key
  remains on disk.

### Audit snapshot

`sandbox.get_ssh_audit()` (`await` on `AsyncSandbox`) reads
`GET /api/v1/sandboxes/{sandboxId}/ssh-audit`. It is read-only, requires direct
SSH access and a running sandbox (`409 sandbox_paused` while paused), and
returns:

| Field | Meaning |
| --- | --- |
| `sandboxId`, `username` | Sandbox id and guest login account |
| `activeSessions` | Active guest `sshd` session processes |
| `accepted`, `failed` | Accepted/failed SSH logins parsed from the guest `sshd` auth log tail |
| `logAvailable` | Whether the guest auth log could be read |
| `recent` | Up to 20 recent auth events (`event`, `user`, `fingerprint`, `source`, `reason`) |
| `alert` | `threshold` (default 5 failed logins, `SSH_ACCESS_AUTH_FAILURE_ALERT_THRESHOLD`) and `triggered` when `failed >= threshold` |
| `checkedAt` | ISO-8601 snapshot timestamp |

```python
audit = sandbox.get_ssh_audit()
print(audit["username"], audit["activeSessions"], audit["failed"])
if audit["alert"]["triggered"]:
    print(f"failed logins >= {audit['alert']['threshold']}")
sandbox.revoke_all_ssh_keys()  # also terminates active guest sshd sessions
```

`recent[].source` is the source address observed by the guest `sshd` (the
guest loopback bridge in the direct-WSS topology). The audit exposes only
session/auth metadata, never SSH session contents or private keys.

## Platform & Account Surfaces

```python
from corevelos import (
    Billing,
    CorevelosClient,
    Keys,
    Schedules,
    Snapshots,
    Templates,
    Tenants,
    Volumes,
    Webhooks,
    get_health,
)

print(get_health())  # unauthenticated health check

client = CorevelosClient()  # uses COREVELOS_API_KEY and COREVELOS_API_URL
templates = Templates(client).list()
volumes = Volumes(client).list()
snapshots = Snapshots(client).list()
usage = Billing(client).get_estimate()
```

`corevelos` also exports `verify_webhook_signature(...)` for verifying `x-corevelos-signature` webhook deliveries.

## Error Handling

```python
from corevelos import CorevelosApiError, CorevelosContractError, Sandbox

try:
    sandbox = Sandbox.create()
except CorevelosApiError as err:
    print(err.status, err.code, str(err))
except CorevelosContractError as err:
    print(err.path, err.missing)
```

## Self-Serve BYOC Nodes

Connect your own standard-KVM Linux servers (AWS, GCP, Azure, Hetzner, DigitalOcean, OCI, or bare metal) and drive sandboxes on them over outbound TLS reverse tunnels:

```python
from corevelos import Byoc, CorevelosClient

with CorevelosClient() as client:
    byoc = Byoc(client)
    summary = byoc.summary()
    preview = byoc.pricing_preview(vcpu=8, ram_gib=32)
    nodes = byoc.list_nodes()

    sb = byoc.create_sandbox(node_id=nodes["items"][0]["id"], template="base")
    out = byoc.run_command(sb["sandboxId"], "uname -a")
    byoc.write_file(sb["sandboxId"], "/workspace/hello.txt", "hello byoc\n")
    print(byoc.read_file(sb["sandboxId"], "/workspace/hello.txt")["content"])
    byoc.kill_sandbox(sb["sandboxId"])
```

`AsyncByoc` mirrors the full `Byoc` surface for `AsyncCorevelosClient`.

## CI runners (GitHub Actions jobs)

`Ci` covers the CI runner surface (`/api/v1/ci`) on deployments with the
Corevelos CI GitHub App configured:

```python
from corevelos import Ci, CorevelosClient

with CorevelosClient() as client:
    ci = Ci(client)
    overview = ci.overview()  # configured, installations, runner sizes/limits, stats, recentJobs
    jobs = ci.list_jobs(status="active", repository="acme/app", limit=10)
    job = ci.get_job(jobs["jobs"][0]["jobId"])  # includes the event timeline
    logs = ci.logs(job["jobId"])  # bounded GitHub logs; available=False carries a reason
    public = ci.get_public_repos()  # allowPublicRepos, allowAnyonePublicRepos, publicRepoUsers
```

`overview`, `list_jobs`, `get_job`, `logs`, and `get_public_repos` work with a
normal project-bound `cv_` API key. `update_public_repos`, `connect_github`, and
`disconnect_github` are session-only mutations for workspace owner/administrator
interactive sessions; calls authenticated with an API key raise
`CorevelosApiError` with status 403 (use the console or CLI for those actions).

## Managed PostgreSQL 17 & App Hosting

```python
from corevelos import CorevelosClient, Databases, Hosting, get_limits

with CorevelosClient() as client:
    limits = get_limits(client)
    dbs = Databases(client)
    db = dbs.create(name="app-prod", cpu_milli=1000, memory_mib=2048, storage_mib=5120)
    result = dbs.run_query(db["id"], "SELECT 1 AS ok", read_only=True)
    branch = dbs.branch(db["id"], name="staging")

    hosting = Hosting(client)
    services = hosting.list()
```

## E2B Migration Compatibility

For migrating existing `@e2b/code-interpreter` / `e2b` Python integrations, `corevelos.e2b` provides compatible `Sandbox`, `CodeInterpreter`, and `wait_for_timeout` wrappers backed by the Corevelos control plane.

## Agent Skills

Install the official Corevelos [Agent Skills](https://agentskills.io) for coding agents (Claude Code, Cursor, Codex, OpenCode, Windsurf, etc.):

```bash
npx skills add Corevelos/skills
```

Or install offline via the CLI (`corevelos skills install`) or connect to Hosted MCP (`https://api.corevelos.com/mcp`, supporting `SEP-2640` `skills/list` + `list_skills`/`get_skill` fallback). The 11 canonical skills (including `corevelos-databases`) are also bundled under `corevelos/skills/` in this package for version-pinned skill extractors.

## Related Packages & Ecosystem

* **Control Plane & Web Console:** [`Corevelos/Corevelos`](https://github.com/Corevelos/Corevelos) (self-hostable Apache-2.0)
* **MicroVM Runtime:** [`Corevelos/Corevelos-runtime`](https://github.com/Corevelos/Corevelos-runtime) (Linux KVM / PVM)
* **TypeScript SDK:** `npm install corevelos` ([`Corevelos/corevelos-sdk-typescript`](https://github.com/Corevelos/corevelos-sdk-typescript))
* **CLI:** `npm install -g @corevelos/cli` ([`Corevelos/corevelos-cli`](https://github.com/Corevelos/corevelos-cli))
* **MCP Server:** `npx -y @corevelos/mcp-server` ([`Corevelos/corevelos-mcp`](https://github.com/Corevelos/corevelos-mcp))
* **Agent Skills:** `npx skills add Corevelos/skills` ([`Corevelos/skills`](https://github.com/Corevelos/skills))

---

> Sandbox creation consumes account resources. Always delete disposable sandboxes and snapshots when finished.

Apache-2.0. Community support is best effort. See [SECURITY.md](SECURITY.md) to report vulnerabilities privately.
