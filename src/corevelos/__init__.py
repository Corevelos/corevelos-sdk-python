"""The Corevelos SDK's public surface.

One env var, one class: ``COREVELOS_API_KEY`` in the environment (or
``api_key`` on the client) and ``Sandbox`` does the rest. The key is minted
from the console's API keys page; usage each key creates is billed to its
account and attributed to it, key by key.
"""
from ._client import AsyncCorevelosClient, CorevelosApiError, CorevelosClient, CorevelosContractError
from .account import Billing, Keys, Snapshots, Templates, Tenants, Volumes, get_health, get_limits
from ._modules import Commands, Files, Pty
from .async_sandbox import AsyncCommands, AsyncFiles, AsyncSandbox
from .byoc import AsyncByoc, Byoc
from .ci import Ci
from .databases import AsyncDatabases, Databases
from .hosting import Hosting
from .sandbox import NEVER_TIMEOUT, Sandbox
from .schedules import Schedules
from .webhooks import (
    WEBHOOK_DELIVERY_HEADER,
    WEBHOOK_EVENT_HEADER,
    WEBHOOK_EVENT_TYPES,
    WEBHOOK_SIGNATURE_HEADER,
    WEBHOOK_SIGNATURE_TOLERANCE_SECONDS,
    WEBHOOK_TIMESTAMP_HEADER,
    Webhooks,
    verify_webhook_signature,
)

__all__ = [
    "AsyncByoc",
    "AsyncCorevelosClient",
    "AsyncDatabases",
    "AsyncSandbox",
    "AsyncCommands",
    "AsyncFiles",
    "Byoc",
    "Ci",
    "CorevelosApiError",
    "CorevelosClient",
    "CorevelosContractError",
    "Databases",
    "Hosting",
    "Sandbox",
    "NEVER_TIMEOUT",
    "Commands",
    "Files",
    "Pty",
    "Templates",
    "Volumes",
    "Snapshots",
    "Billing",
    "Keys",
    "Tenants",
    "Schedules",
    "Webhooks",
    "verify_webhook_signature",
    "WEBHOOK_EVENT_TYPES",
    "WEBHOOK_SIGNATURE_HEADER",
    "WEBHOOK_EVENT_HEADER",
    "WEBHOOK_DELIVERY_HEADER",
    "WEBHOOK_TIMESTAMP_HEADER",
    "WEBHOOK_SIGNATURE_TOLERANCE_SECONDS",
    "get_health",
    "get_limits",
]
