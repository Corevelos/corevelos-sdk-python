"""Self-Serve BYOC (Bring Your Own Cloud — Standard KVM, Non-PVM) surface (``/api/v1/byoc``) — sync and async.

Covers BYOC eligibility ($20+ lifetime paid credits), enrollment token minting,
node inspection and lifecycle (drain/disconnect/remove), flat-monthly USD
pricing previews and monthly invoices, and reverse-tunneled BYOC sandboxes.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, cast
from urllib.parse import quote

from ._client import AsyncCorevelosClient, CorevelosClient

_API = "/api/v1/byoc"


def _node_path(node_id: str, suffix: str = "") -> str:
    return f"{_API}/nodes/{quote(node_id, safe='')}{suffix}"


def _sandbox_path(sandbox_id: str, suffix: str = "") -> str:
    return f"{_API}/sandboxes/{quote(sandbox_id, safe='')}{suffix}"


def _build_token_body(
    *,
    cloud_provider: str = "aws",
    node_name: Optional[str] = None,
    region_label: Optional[str] = None,
    labels: Optional[Mapping[str, str]] = None,
    ttl_seconds: Optional[int] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"cloudProvider": cloud_provider}
    if node_name is not None:
        body["nodeName"] = node_name
    if region_label is not None:
        body["regionLabel"] = region_label
    if labels is not None:
        body["labels"] = dict(labels)
    if ttl_seconds is not None:
        body["ttlSeconds"] = ttl_seconds
    return body


def _build_node_update_body(
    *,
    name: Optional[str] = None,
    region_label: Optional[str] = None,
    labels: Optional[Mapping[str, str]] = None,
    draining: Optional[bool] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if region_label is not None:
        body["regionLabel"] = region_label
    if labels is not None:
        body["labels"] = dict(labels)
    if draining is not None:
        body["draining"] = draining
    if not body:
        raise ValueError("Provide at least one field to update")
    return body


def _build_sandbox_create_body(
    *,
    node_id: Optional[str] = None,
    template: str = "base",
    cpu: Optional[int] = None,
    memory: Optional[int] = None,
    rootfs_size: Optional[str] = None,
    timeout_seconds: int = 3600,
    exposure: str = "restricted",
    project_id: Optional[str] = None,
    envs: Optional[Mapping[str, str]] = None,
    metadata: Optional[Mapping[str, str]] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "template": template,
        "timeoutSeconds": timeout_seconds,
        "exposure": exposure,
    }
    if node_id is not None:
        body["nodeId"] = node_id
    if cpu is not None:
        body["cpu"] = cpu
    if memory is not None:
        body["memory"] = memory
    if rootfs_size is not None:
        body["rootfsSize"] = rootfs_size
    if project_id is not None:
        body["projectId"] = project_id
    if envs is not None:
        body["envs"] = dict(envs)
    if metadata is not None:
        body["metadata"] = dict(metadata)
    return body


def _build_command_body(
    command: str,
    *,
    cwd: Optional[str] = None,
    envs: Optional[Mapping[str, str]] = None,
    timeout_ms: int = 30_000,
) -> dict[str, Any]:
    body: dict[str, Any] = {"command": command, "timeoutMs": timeout_ms}
    if cwd is not None:
        body["cwd"] = cwd
    if envs is not None:
        body["envs"] = dict(envs)
    return body


class Byoc:
    """Synchronous Self-Serve BYOC client."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def summary(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._client.request(f"{_API}/summary", method="GET"))

    def pricing_preview(
        self,
        *,
        vcpu: int,
        ram_gib: float,
        connected_days: Optional[int] = None,
        days_in_month: Optional[int] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {"vcpu": vcpu, "ramGib": ram_gib}
        if connected_days is not None:
            query["connectedDays"] = connected_days
        if days_in_month is not None:
            query["daysInMonth"] = days_in_month
        return cast(
            dict[str, Any], self._client.request(f"{_API}/pricing", method="GET", query=query)
        )

    def get_billing_settings(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._client.request(f"{_API}/billing/settings", method="GET"))

    def list_nodes(self, *, include_removed: bool = False) -> dict[str, Any]:
        query = {"includeRemoved": "true"} if include_removed else None
        return cast(
            dict[str, Any], self._client.request(f"{_API}/nodes", method="GET", query=query)
        )

    def get_node(self, node_id: str, *, month: Optional[str] = None) -> dict[str, Any]:
        query = {"month": month} if month is not None else None
        return cast(
            dict[str, Any], self._client.request(_node_path(node_id), method="GET", query=query)
        )

    def update_node(
        self,
        node_id: str,
        *,
        name: Optional[str] = None,
        region_label: Optional[str] = None,
        labels: Optional[Mapping[str, str]] = None,
        draining: Optional[bool] = None,
    ) -> dict[str, Any]:
        body = _build_node_update_body(
            name=name, region_label=region_label, labels=labels, draining=draining
        )
        return cast(
            dict[str, Any], self._client.request(_node_path(node_id), method="PATCH", body=body)
        )

    def rotate_node_credential(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(_node_path(node_id, "/rotate-credential"), method="POST"),
        )

    def disconnect_node(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(_node_path(node_id, "/disconnect"), method="POST"),
        )

    def remove_node(self, node_id: str) -> dict[str, Any]:
        return cast(dict[str, Any], self._client.request(_node_path(node_id), method="DELETE"))

    def list_node_templates(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any], self._client.request(_node_path(node_id, "/templates"), method="GET")
        )

    def create_enrollment_token(
        self,
        *,
        cloud_provider: str = "aws",
        node_name: Optional[str] = None,
        region_label: Optional[str] = None,
        labels: Optional[Mapping[str, str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_token_body(
            cloud_provider=cloud_provider,
            node_name=node_name,
            region_label=region_label,
            labels=labels,
            ttl_seconds=ttl_seconds,
        )
        return cast(
            dict[str, Any],
            self._client.request(f"{_API}/enrollment-tokens", method="POST", body=body),
        )

    def list_enrollment_tokens(self) -> dict[str, Any]:
        return cast(
            dict[str, Any], self._client.request(f"{_API}/enrollment-tokens", method="GET")
        )

    def revoke_enrollment_token(self, token_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/enrollment-tokens/{quote(token_id, safe='')}", method="DELETE"
            ),
        )

    def list_invoices(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._client.request(f"{_API}/invoices", method="GET"))

    def get_invoice(self, month: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(f"{_API}/invoices/{quote(month, safe='')}", method="GET"),
        )

    def list_sandboxes(
        self, *, node_id: Optional[str] = None, include_terminated: bool = False
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if node_id is not None:
            query["nodeId"] = node_id
        if include_terminated:
            query["includeTerminated"] = "true"
        return cast(
            dict[str, Any],
            self._client.request(f"{_API}/sandboxes", method="GET", query=query or None),
        )

    def create_sandbox(
        self,
        *,
        node_id: Optional[str] = None,
        template: str = "base",
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        timeout_seconds: int = 3600,
        exposure: str = "restricted",
        project_id: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        metadata: Optional[Mapping[str, str]] = None,
    ) -> dict[str, Any]:
        body = _build_sandbox_create_body(
            node_id=node_id,
            template=template,
            cpu=cpu,
            memory=memory,
            rootfs_size=rootfs_size,
            timeout_seconds=timeout_seconds,
            exposure=exposure,
            project_id=project_id,
            envs=envs,
            metadata=metadata,
        )
        return cast(
            dict[str, Any], self._client.request(f"{_API}/sandboxes", method="POST", body=body)
        )

    def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(dict[str, Any], self._client.request(_sandbox_path(sandbox_id), method="GET"))

    def run_command(
        self,
        sandbox_id: str,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: int = 30_000,
    ) -> dict[str, Any]:
        body = _build_command_body(command, cwd=cwd, envs=envs, timeout_ms=timeout_ms)
        return cast(
            dict[str, Any],
            self._client.request(
                _sandbox_path(sandbox_id, "/commands/run"), method="POST", body=body
            ),
        )

    def read_file(self, sandbox_id: str, path: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(
                _sandbox_path(sandbox_id, "/files/read"), method="POST", body={"path": path}
            ),
        )

    def write_file(self, sandbox_id: str, path: str, content: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(
                _sandbox_path(sandbox_id, "/files/write"),
                method="POST",
                body={"path": path, "content": content},
            ),
        )

    def pause_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(_sandbox_path(sandbox_id, "/pause"), method="POST"),
        )

    def resume_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self._client.request(_sandbox_path(sandbox_id, "/resume"), method="POST"),
        )

    def kill_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any], self._client.request(_sandbox_path(sandbox_id), method="DELETE")
        )


class AsyncByoc:
    """Asynchronous Self-Serve BYOC client."""

    def __init__(self, client: AsyncCorevelosClient) -> None:
        self._client = client

    async def summary(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self._client.request(f"{_API}/summary", method="GET"))

    async def pricing_preview(
        self,
        *,
        vcpu: int,
        ram_gib: float,
        connected_days: Optional[int] = None,
        days_in_month: Optional[int] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {"vcpu": vcpu, "ramGib": ram_gib}
        if connected_days is not None:
            query["connectedDays"] = connected_days
        if days_in_month is not None:
            query["daysInMonth"] = days_in_month
        return cast(
            dict[str, Any],
            await self._client.request(f"{_API}/pricing", method="GET", query=query),
        )

    async def get_billing_settings(self) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._client.request(f"{_API}/billing/settings", method="GET")
        )

    async def list_nodes(self, *, include_removed: bool = False) -> dict[str, Any]:
        query = {"includeRemoved": "true"} if include_removed else None
        return cast(
            dict[str, Any], await self._client.request(f"{_API}/nodes", method="GET", query=query)
        )

    async def get_node(self, node_id: str, *, month: Optional[str] = None) -> dict[str, Any]:
        query = {"month": month} if month is not None else None
        return cast(
            dict[str, Any],
            await self._client.request(_node_path(node_id), method="GET", query=query),
        )

    async def update_node(
        self,
        node_id: str,
        *,
        name: Optional[str] = None,
        region_label: Optional[str] = None,
        labels: Optional[Mapping[str, str]] = None,
        draining: Optional[bool] = None,
    ) -> dict[str, Any]:
        body = _build_node_update_body(
            name=name, region_label=region_label, labels=labels, draining=draining
        )
        return cast(
            dict[str, Any],
            await self._client.request(_node_path(node_id), method="PATCH", body=body),
        )

    async def rotate_node_credential(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(_node_path(node_id, "/rotate-credential"), method="POST"),
        )

    async def disconnect_node(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(_node_path(node_id, "/disconnect"), method="POST"),
        )

    async def remove_node(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._client.request(_node_path(node_id), method="DELETE")
        )

    async def list_node_templates(self, node_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(_node_path(node_id, "/templates"), method="GET"),
        )

    async def create_enrollment_token(
        self,
        *,
        cloud_provider: str = "aws",
        node_name: Optional[str] = None,
        region_label: Optional[str] = None,
        labels: Optional[Mapping[str, str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_token_body(
            cloud_provider=cloud_provider,
            node_name=node_name,
            region_label=region_label,
            labels=labels,
            ttl_seconds=ttl_seconds,
        )
        return cast(
            dict[str, Any],
            await self._client.request(f"{_API}/enrollment-tokens", method="POST", body=body),
        )

    async def list_enrollment_tokens(self) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._client.request(f"{_API}/enrollment-tokens", method="GET")
        )

    async def revoke_enrollment_token(self, token_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(
                f"{_API}/enrollment-tokens/{quote(token_id, safe='')}", method="DELETE"
            ),
        )

    async def list_invoices(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self._client.request(f"{_API}/invoices", method="GET"))

    async def get_invoice(self, month: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(f"{_API}/invoices/{quote(month, safe='')}", method="GET"),
        )

    async def list_sandboxes(
        self, *, node_id: Optional[str] = None, include_terminated: bool = False
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if node_id is not None:
            query["nodeId"] = node_id
        if include_terminated:
            query["includeTerminated"] = "true"
        return cast(
            dict[str, Any],
            await self._client.request(f"{_API}/sandboxes", method="GET", query=query or None),
        )

    async def create_sandbox(
        self,
        *,
        node_id: Optional[str] = None,
        template: str = "base",
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        timeout_seconds: int = 3600,
        exposure: str = "restricted",
        project_id: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        metadata: Optional[Mapping[str, str]] = None,
    ) -> dict[str, Any]:
        body = _build_sandbox_create_body(
            node_id=node_id,
            template=template,
            cpu=cpu,
            memory=memory,
            rootfs_size=rootfs_size,
            timeout_seconds=timeout_seconds,
            exposure=exposure,
            project_id=project_id,
            envs=envs,
            metadata=metadata,
        )
        return cast(
            dict[str, Any],
            await self._client.request(f"{_API}/sandboxes", method="POST", body=body),
        )

    async def get_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._client.request(_sandbox_path(sandbox_id), method="GET")
        )

    async def run_command(
        self,
        sandbox_id: str,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: int = 30_000,
    ) -> dict[str, Any]:
        body = _build_command_body(command, cwd=cwd, envs=envs, timeout_ms=timeout_ms)
        return cast(
            dict[str, Any],
            await self._client.request(
                _sandbox_path(sandbox_id, "/commands/run"), method="POST", body=body
            ),
        )

    async def read_file(self, sandbox_id: str, path: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(
                _sandbox_path(sandbox_id, "/files/read"), method="POST", body={"path": path}
            ),
        )

    async def write_file(self, sandbox_id: str, path: str, content: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(
                _sandbox_path(sandbox_id, "/files/write"),
                method="POST",
                body={"path": path, "content": content},
            ),
        )

    async def pause_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(_sandbox_path(sandbox_id, "/pause"), method="POST"),
        )

    async def resume_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            await self._client.request(_sandbox_path(sandbox_id, "/resume"), method="POST"),
        )

    async def kill_sandbox(self, sandbox_id: str) -> dict[str, Any]:
        return cast(
            dict[str, Any], await self._client.request(_sandbox_path(sandbox_id), method="DELETE")
        )
