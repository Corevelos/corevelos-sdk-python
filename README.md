# Corevelos Python SDK

Official Python SDK for Corevelos — manage fast and secure VMs, commands, files, terminals, and more.

* **Website:** https://corevelos.com
* **Console:** https://app.corevelos.com
* **Documentation:** https://corevelos.com/docs/sdk-cli
* **Source:** https://github.com/Corevelos/corevelos-sdk-python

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

* **Lifecycle:** `sandbox.pause()`, `sandbox.resume()`, `sandbox.refresh()`, `sandbox.set_timeout(...)`, `sandbox.fork()`, `sandbox.kill()`
* **Snapshots:** `snap = sandbox.create_snapshot(name="checkpoint")`, `sandbox.rollback(snap["snapshotId"])`
* **Preview URLs:** `sandbox.get_preview_url(3000, path="/")` and `sandbox.get_preview_info()`
* **Observability & Cost:** `sandbox.get_metrics()`, `sandbox.get_logs()`, `sandbox.get_cost()`

## Platform & Account Surfaces

```python
from corevelos import (
    Billing,
    CorevelosClient,
    Keys,
    Schedules,
    Snapshots,
    Templates,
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

## E2B Migration Compatibility

For migrating existing `@e2b/code-interpreter` / `e2b` Python integrations, `corevelos.e2b` provides compatible `Sandbox`, `CodeInterpreter`, and `wait_for_timeout` wrappers backed by the Corevelos control plane.

## Related Packages

* **TypeScript SDK:** `npm install @corevelos/sdk`
* **CLI:** `npm install -g @corevelos/cli`
* **MCP Server:** `npx -y @corevelos/mcp-server`

---

> Sandbox creation consumes account resources. Always delete disposable sandboxes and snapshots when finished.

Apache-2.0. Community support is best effort. See [SECURITY.md](SECURITY.md) to report vulnerabilities privately.
