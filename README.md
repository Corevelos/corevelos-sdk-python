# Corevelos Python SDK

Official Python SDK for Corevelos — manage fast and secure VMs, commands, files, terminals, and more. Requires Python 3.10 or later.

Install from PyPI with `pip install corevelos` (or from a source checkout, run `python -m pip install ".[dev]"` and `python -m pytest`).

Set `COREVELOS_API_KEY` in your environment. The default API origin is `https://api.corevelos.com`.
Pass `api_base_url` or set `COREVELOS_API_URL` for another trusted deployment.

```python
from corevelos import Sandbox

sandbox = Sandbox.create()
try:
    result = sandbox.commands.run("echo hello")
    print(result["stdout"])
finally:
    sandbox.kill()
```

Sandbox creation consumes account resources. Delete disposable resources when finished.

Apache-2.0. Community support is best effort. See [SECURITY.md](SECURITY.md) to report vulnerabilities privately.
