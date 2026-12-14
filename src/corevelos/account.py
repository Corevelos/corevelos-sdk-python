"""Account-scoped surfaces: the resources a credential owns *outside* any one
sandbox — templates, volumes, snapshots, billing — plus the platform health
probe.

E2B's SDK exposes templates and volumes as first-class nouns, so these keep
its vocabulary where the concept exists. Billing has no E2B counterpart at
all: it is Corevelos' differentiator, spelled in Corevelos' own names, and a
credential reading its own metered usage is the Phase 25/26 story in customer
hands.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Optional
from urllib.parse import quote

import httpx

from ._client import DEFAULT_BASE_URL, CorevelosClient, CorevelosContractError, _api_error

# `cv_<10>_<43>` — the shape-first routing the auth plugin uses. Python has no
# need for the contract's full regex; this is enough to recognize a key
# credential and pull out its public lookup handle.
_API_KEY_SHAPE = re.compile(r"^cv_[A-Za-z0-9]{10}_[A-Za-z0-9]{43}$")


def _key_id_of(client: CorevelosClient) -> str:
    token = client.bearer_token
    if token is None or _API_KEY_SHAPE.match(token) is None:
        raise RuntimeError(
            "This surface needs a Corevelos API key (cv_…). A session token cannot read key usage."
        )
    return token.split("_")[1]


class Templates:
    """The build lifecycle: list the catalog, create a build, poll it, alias it, delete it."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(
        self,
        *,
        kind: str = "template",
        source: Optional[str] = None,
        instance_type: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict[str, Any]:
        """List the catalog. Use the response's ``nextOffset`` for the next page."""
        query: dict[str, Any] = {"kind": kind}
        if source is not None:
            query["source"] = source
        if instance_type is not None:
            query["instanceType"] = instance_type
        if limit is not None:
            query["limit"] = limit
        if offset is not None:
            query["offset"] = offset
        return self._client.request("/api/v1/templates", required=("templates",), query=query)

    def get(self, template_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/templates/{template_id}")

    def build_capabilities(self) -> dict[str, Any]:
        """Inspect supported build paths before allocating a source VM."""
        return self._client.request("/api/v1/templates/capabilities")

    def prepare_docker(self, sandbox_id: str, build_id: str, spec: Mapping[str, Any]) -> dict[str, Any]:
        """Prepare uploaded Docker input chunks in a funded disposable MicroVM.

        Upload chunks to /var/lib/corevelos-image-inputs/BUILD_ID/FILE-CHUNK
        first. A prepared image is captured separately with from_sandbox.
        """
        from urllib.parse import quote
        return self._client.request(
            f"/api/v1/templates/docker/{quote(sandbox_id, safe='')}/{quote(build_id, safe='')}",
            method="POST", body=dict(spec),
        )

    def docker_preparation(self, sandbox_id: str, build_id: str) -> dict[str, Any]:
        """Read durable image preparation state and bounded build logs."""
        from urllib.parse import quote
        return self._client.request(
            f"/api/v1/templates/docker/{quote(sandbox_id, safe='')}/{quote(build_id, safe='')}",
        )

    def create(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        """Queue a template build from a spec (the contract's ``CreateTemplateBody``)."""
        return self._client.request(
            "/api/v1/templates", method="POST", body=dict(spec)
        )

    def rebuild(self, template_id: str) -> dict[str, Any]:
        """Rebuild a template from its own spec — a new build job for an existing id."""
        return self._client.request(
            f"/api/v1/templates/{template_id}/rebuild", method="POST", body={}
        )

    def from_sandbox(self, sandbox_id: str, *, prepared: bool, idempotency_key: str, name: Optional[str] = None, docker_build_id: Optional[str] = None) -> dict[str, Any]:
        """Capture a clean dedicated build VM; retain it until the build is ready."""
        if prepared is not True or not 8 <= len(idempotency_key) <= 255:
            raise ValueError("prepared=True and an 8-255 character idempotency_key are required")
        body: dict[str, Any] = {"sandboxId": sandbox_id, "prepared": True}
        if name is not None:
            body["name"] = name
        if docker_build_id is not None:
            body["dockerBuildId"] = docker_build_id
        return self._client.request(
            "/api/v1/templates/from-sandbox", method="POST", body=body,
            extra_headers={"Idempotency-Key": idempotency_key},
        )

    def build_status(self, template_id: str, build_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/templates/{template_id}/builds/{build_id}/status"
        )

    def build_logs(self, template_id: str, build_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/templates/{template_id}/builds/{build_id}/logs"
        )

    def set_alias(self, template_id: str, alias: Optional[str]) -> dict[str, Any]:
        """Set — or, with ``None``, clear — a template's human-readable alias."""
        return self._client.request(
            f"/api/v1/templates/{template_id}/alias",
            method="PUT",
            body={"alias": alias},
        )

    def delete(self, template_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/templates/{template_id}", method="DELETE")


class Volumes:
    """Persistent storage that outlives sandboxes, mounted into them at creation."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        return self._client.request("/api/v1/volumes", required=("volumes",))

    def create(
        self,
        *,
        name: Optional[str] = None,
        driver: Optional[str] = None,
        private_data: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Create a volume. ``name`` is the id — a duplicate is a 409, not a
        second volume. Omit it for a generated one."""
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if driver is not None:
            body["driver"] = driver
        if private_data is not None:
            body["privateData"] = private_data
        if project_id is not None:
            body["projectId"] = project_id
        return self._client.request(
            "/api/v1/volumes", required=("volumeId",), method="POST", body=body
        )

    def get(self, volume_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/volumes/{volume_id}")

    def delete(self, volume_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/volumes/{volume_id}", method="DELETE")


class Snapshots:
    """Dirty-page MicroVM snapshots — the account-level list and delete. Per-
    sandbox create/rollback live on ``Sandbox`` itself."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(
        self,
        *,
        sandbox_id: Optional[str] = None,
        name: Optional[str] = None,
        backend: Optional[str] = None,
        limit: Optional[int] = None,
        next_token: Optional[str] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if sandbox_id is not None:
            query["sandboxId"] = sandbox_id
        if name is not None:
            query["name"] = name
        if backend is not None:
            query["backend"] = backend
        if limit is not None:
            query["limit"] = limit
        if next_token is not None:
            query["nextToken"] = next_token
        return self._client.request("/api/v1/snapshots", required=("snapshots",), query=query)

    def delete(self, snapshot_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/snapshots/{snapshot_id}", method="DELETE")


class Billing:
    """The metered-usage surfaces: account, rate card, usage, intervals,
    estimate."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def get_account(self) -> dict[str, Any]:
        return self._client.request("/api/v1/billing/account")

    def set_spend_cap(self, spend_cap_micros: Optional[int]) -> dict[str, Any]:
        """Set or clear (``None``) the monthly spend cap in micro-dollars."""
        return self._client.request(
            "/api/v1/billing/account/spend-cap",
            method="PUT",
            body={"spendCapMicros": spend_cap_micros},
        )

    def get_wallet(self) -> dict[str, Any]:
        """The caller's prepaid credit wallet, pending accrued usage, and active tier entitlements."""
        return self._client.request("/api/v1/billing/wallet")

    def list_wallet_ledger(self, *, limit: Optional[int] = None) -> dict[str, Any]:
        query = {} if limit is None else {"limit": limit}
        return self._client.request("/api/v1/billing/wallet/ledger", query=query)

    def get_tiers(self) -> dict[str, Any]:
        """Available prepaid tiers, entitlements, and configured credit packs."""
        return self._client.request("/api/v1/billing/tiers")

    def list_orders(self, *, limit: Optional[int] = None) -> dict[str, Any]:
        query = {} if limit is None else {"limit": limit}
        return self._client.request("/api/v1/billing/orders", query=query)

    def get_rate_card(self) -> dict[str, Any]:
        return self._client.request("/api/v1/billing/rate-card")

    def get_usage(
        self, *, period_from: Optional[str] = None, period_to: Optional[str] = None
    ) -> dict[str, Any]:
        """Rated usage for a period. ``period_from``/``period_to`` are RFC 3339
        timestamps; both are optional."""
        query: dict[str, Any] = {}
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        return self._client.request("/api/v1/billing/usage", query=query)

    def get_usage_breakdown(
        self, *, period_from: Optional[str] = None, period_to: Optional[str] = None
    ) -> dict[str, Any]:
        """A period grouped by credential and by resource, in one request.

        Every group is rated **gross of the allowance** — the free tier is
        per-account, so group subtotals are shares of the gross bill and the
        net figure is :meth:`get_usage`. The ``null`` ``keyId`` group is
        session-opened and reconciler-discovered usage: on the bill, but
        attributable to no credential.
        """
        query: dict[str, Any] = {}
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        return self._client.request(
            "/api/v1/billing/usage/breakdown",
            required=("byKey", "byResource"),
            query=query,
        )

    def list_intervals(
        self,
        *,
        opened_by_key_id: Optional[str] = None,
        period_from: Optional[str] = None,
        period_to: Optional[str] = None,
        meter: Optional[str] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        """The raw intervals behind ``get_usage``, page by cursor."""
        query: dict[str, Any] = {}
        if opened_by_key_id is not None:
            query["openedByKeyId"] = opened_by_key_id
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        if meter is not None:
            query["meter"] = meter
        if resource_type is not None:
            query["resourceType"] = resource_type
        if resource_id is not None:
            query["resourceId"] = resource_id
        if status is not None:
            query["status"] = status
        if limit is not None:
            query["limit"] = limit
        if cursor is not None:
            query["cursor"] = cursor
        return self._client.request("/api/v1/billing/usage/intervals", query=query)

    def get_estimate(self) -> dict[str, Any]:
        """The one-call live picture a dashboard header needs: account, plan,
        usage, gate."""
        return self._client.request("/api/v1/billing/estimate")


class Keys:
    """API key management and per-key self-usage inspection."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        return self._client.request("/api/v1/keys", required=("keys",))

    def get(self, key_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/keys/{quote(key_id, safe='')}")

    def create(
        self,
        *,
        name: str,
        project_id: Optional[str] = None,
        expires_at: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name}
        if project_id is not None:
            body["projectId"] = project_id
        if expires_at is not None:
            body["expiresAt"] = expires_at
        return self._client.request("/api/v1/keys", method="POST", body=body, required=("key",))

    def revoke(self, key_id: str) -> dict[str, Any]:
        return self._client.request(f"/api/v1/keys/{quote(key_id, safe='')}", method="DELETE")

    def usage(
        self,
        key_id: str,
        *,
        period_from: Optional[str] = None,
        period_to: Optional[str] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        return self._client.request(f"/api/v1/keys/{quote(key_id, safe='')}/usage", query=query)

    def self_usage(
        self, *, period_from: Optional[str] = None, period_to: Optional[str] = None
    ) -> dict[str, Any]:
        """Rated usage of the intervals this key's requests opened. A key can
        read its own usage and no other key's — the service enforces it; the
        SDK only aims the request."""
        query: dict[str, Any] = {}
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        return self._client.request(
            f"/api/v1/keys/{_key_id_of(self._client)}/usage", query=query
        )

    def self_usage_intervals(
        self,
        *,
        period_from: Optional[str] = None,
        period_to: Optional[str] = None,
        meter: Optional[str] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        """The raw intervals behind ``self_usage``, page by cursor."""
        query: dict[str, Any] = {}
        if period_from is not None:
            query["from"] = period_from
        if period_to is not None:
            query["to"] = period_to
        if meter is not None:
            query["meter"] = meter
        if resource_type is not None:
            query["resourceType"] = resource_type
        if resource_id is not None:
            query["resourceId"] = resource_id
        if status is not None:
            query["status"] = status
        if limit is not None:
            query["limit"] = limit
        if cursor is not None:
            query["cursor"] = cursor
        return self._client.request(
            f"/api/v1/keys/{_key_id_of(self._client)}/usage/intervals", query=query
        )


def get_limits(client: CorevelosClient) -> dict[str, Any]:
    """Read deployment execution, payload, and caller-scoped VM lifetime ceilings
    (including ``allowUnlimitedSandboxTimeout`` and ``hardMaxSandboxLifetimeSeconds``)."""
    return client.request(
        "/api/v1/limits",
        required=("maxSandboxTimeoutSeconds", "defaultSandboxTimeoutSeconds", "maxUploadBytes"),
    )  # type: ignore[return-value]


def get_health(api_base_url: Optional[str] = None) -> dict[str, Any]:
    """Liveness, readiness and the canary leg — unauthenticated, no key needed.

    Deliberately does not go through ``CorevelosClient``: that type reads
    ``COREVELOS_API_KEY`` from the environment, and a health probe must not
    imply a credential is involved. The base URL still honors the env var.
    """
    import os

    base = (api_base_url or os.environ.get("COREVELOS_API_URL") or DEFAULT_BASE_URL).rstrip("/")
    with CorevelosClient(base) as client:
        return client.request("/health", required=("status",)) or {}


class Tenants:
    """Lightweight per-tenant (``metadata.tenant_id``) quotas and metered attribution under one project."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(self, project_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/projects/{quote(project_id, safe='')}/tenants",
            required=("projectId", "tenants"),
        )

    def upsert_quota(
        self,
        project_id: str,
        tenant_id: str,
        *,
        max_running_sandboxes: Optional[int] = ...,  # type: ignore[assignment]
        max_paused_sandboxes: Optional[int] = ...,  # type: ignore[assignment]
        spend_cap_micros: Optional[int] = ...,  # type: ignore[assignment]
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if max_running_sandboxes is not ...:
            body["maxRunningSandboxes"] = max_running_sandboxes
        if max_paused_sandboxes is not ...:
            body["maxPausedSandboxes"] = max_paused_sandboxes
        if spend_cap_micros is not ...:
            body["spendCapMicros"] = spend_cap_micros
        return self._client.request(
            f"/api/v1/projects/{quote(project_id, safe='')}/tenants/{quote(tenant_id, safe='')}/quota",
            required=("projectId", "tenantId", "status"),
            method="PUT",
            body=body,
        )

    def get_usage(self, project_id: str, tenant_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/projects/{quote(project_id, safe='')}/tenants/{quote(tenant_id, safe='')}/usage",
            required=("projectId", "tenantId", "status", "spendMicros"),
        )

    def unpause(self, project_id: str, tenant_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/projects/{quote(project_id, safe='')}/tenants/{quote(tenant_id, safe='')}/unpause",
            required=("projectId", "tenantId", "status"),
            method="POST",
        )

    def delete_quota(self, project_id: str, tenant_id: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/projects/{quote(project_id, safe='')}/tenants/{quote(tenant_id, safe='')}/quota",
            required=("deleted",),
            method="DELETE",
        )
