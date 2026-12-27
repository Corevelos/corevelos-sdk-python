"""First-class async ``AsyncSandbox`` for high-concurrency evals and RL rollouts."""
from __future__ import annotations

from typing import Any, AsyncIterator, Mapping, Optional, Sequence
from urllib.parse import quote
import uuid

from ._client import AsyncCorevelosClient, CorevelosApiError, CorevelosContractError
from ._sse import FILE_WATCH_EVENT_KEYS, aiter_sse_events

_API = "/api/v1/sandboxes"


def _sandbox_path(sandbox_id: str, suffix: str = "") -> str:
    return f"{_API}/{quote(sandbox_id, safe='')}{suffix}"


def _serialize_metadata_filter(
    metadata: Optional[Mapping[str, str]] = None,
    label: Optional[str] = None,
) -> Optional[str]:
    parts: list[str] = []
    if label:
        parts.append(label)
    if metadata:
        for k, v in metadata.items():
            parts.append(f"{k}={v}")
    return ",".join(parts) if parts else None


class AsyncCommands:
    """Async command execution and background process control."""

    def __init__(self, client: AsyncCorevelosClient, sandbox_id: str) -> None:
        self._client = client
        self._sandbox_id = sandbox_id

    async def run(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"command": command, "background": False}
        if cwd is not None:
            body["cwd"] = cwd
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        return await self._client.request(
            _sandbox_path(self._sandbox_id, "/commands"),
            required=("stdout", "stderr", "exitCode"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def start(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
        stdin: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"command": command, "background": True, "stdin": stdin}
        if cwd is not None:
            body["cwd"] = cwd
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        return await self._client.request(
            _sandbox_path(self._sandbox_id, "/commands"),
            required=("pid",),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def list(self) -> list[dict[str, Any]]:
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, "/processes"), required=("processes",)
        )
        return result["processes"]  # type: ignore[index]

    async def get_output(self, pid: int) -> dict[str, Any]:
        return await self._client.request(
            _sandbox_path(self._sandbox_id, f"/processes/{pid}/output"),
            required=("pid", "running", "stdout", "stderr"),
        )  # type: ignore[return-value]

    async def send_stdin(self, pid: int, data: str = "", *, eof: bool = False) -> dict[str, Any]:
        return await self._client.request(
            _sandbox_path(self._sandbox_id, f"/processes/{pid}/stdin"),
            required=("pid", "bytesWritten"),
            method="POST",
            body={"data": data, "eof": eof},
        )  # type: ignore[return-value]

    async def kill(self, pid: int) -> bool:
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, f"/processes/{pid}"),
            required=("killed",),
            method="DELETE",
        )
        return bool(result["killed"])  # type: ignore[index]


class AsyncFiles:
    """Async guest filesystem operations."""

    def __init__(self, client: AsyncCorevelosClient, sandbox_id: str) -> None:
        self._client = client
        self._sandbox_id = sandbox_id

    async def read(self, path: str) -> str:
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, "/files"),
            required=("content",),
            query={"path": path},
        )
        return result["content"]  # type: ignore[index]

    async def read_bytes(self, path: str, *, max_bytes: Optional[int] = None) -> bytes:
        return await self._client.request_bytes(
            _sandbox_path(self._sandbox_id, "/files/download"),
            query={"path": path},
            max_bytes=max_bytes,
        )

    async def write(self, path: str, content: str) -> dict[str, Any]:
        return await self._client.request(
            _sandbox_path(self._sandbox_id, "/files"),
            required=("path",),
            method="POST",
            body={"path": path, "content": content},
        )  # type: ignore[return-value]

    async def write_bytes(self, path: str, data: bytes) -> None:
        await self._client.upload_bytes(
            _sandbox_path(self._sandbox_id, "/files/upload"),
            query={"path": path},
            data=data,
        )

    async def list(self, path: str = "/", *, depth: Optional[int] = None) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"path": path}
        if depth is not None:
            query["depth"] = depth
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, "/files/list"),
            required=("entries",),
            query=query,
        )
        return result["entries"]  # type: ignore[index]

    async def get_info(self, path: str) -> dict[str, Any]:
        return await self._client.request(
            _sandbox_path(self._sandbox_id, "/files/info"),
            required=("name", "type", "path"),
            query={"path": path},
        )  # type: ignore[return-value]

    async def exists(self, path: str) -> bool:
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, "/files/exists"),
            required=("exists",),
            query={"path": path},
        )
        return bool(result["exists"])  # type: ignore[index]

    async def make_dir(self, path: str) -> bool:
        result = await self._client.request(
            _sandbox_path(self._sandbox_id, "/files/mkdir"),
            required=("created",),
            method="POST",
            body={"path": path},
        )
        return bool(result["created"])  # type: ignore[index]

    async def rename(self, from_path: str, to_path: str) -> dict[str, Any]:
        return await self._client.request(
            _sandbox_path(self._sandbox_id, "/files/move"),
            required=("from", "to"),
            method="POST",
            body={"from": from_path, "to": to_path},
        )  # type: ignore[return-value]

    async def remove(self, path: str) -> None:
        await self._client.request(
            _sandbox_path(self._sandbox_id, "/files"),
            method="DELETE",
            query={"path": path},
            expect_empty=True,
        )

    async def watch(
        self,
        path: str,
        *,
        recursive: bool = False,
        poll_interval_ms: int = 1000,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream filesystem change events (``ready``, ``change``, ``heartbeat``, ``error``) via SSE."""
        url_path = _sandbox_path(self._sandbox_id, "/files/watch")
        response = await self._client.stream(
            url_path,
            query={
                "path": path,
                "recursive": "true" if recursive else "false",
                "pollIntervalMs": poll_interval_ms,
            },
        )
        try:
            async for event in aiter_sse_events(
                response,
                path=url_path,
                required_by_type=FILE_WATCH_EVENT_KEYS,
                terminal=("error",),
            ):
                yield event
        finally:
            await response.aclose()


class AsyncSandbox:
    """Async handle to one Corevelos MicroVM sandbox.

    Supports ``async with await AsyncSandbox.create(...) as sb:`` (automatically
    kills on exit) as well as shared ``AsyncCorevelosClient`` connection pools
    across 50–250+ concurrent tasks.
    """

    def __init__(
        self,
        sandbox_id: str,
        client: AsyncCorevelosClient,
        *,
        traffic_access_token: Optional[str] = None,
        domain: Optional[str] = None,
        auto_pause: Optional[bool] = None,
        forked_from: Optional[dict[str, Any]] = None,
        owns_client: bool = False,
    ) -> None:
        self.sandbox_id = sandbox_id
        self.client = client
        self.traffic_access_token = traffic_access_token
        self.domain = domain
        self.auto_pause = auto_pause
        self.forked_from = forked_from
        self._owns_client = owns_client
        self.commands = AsyncCommands(client, sandbox_id)
        self.files = AsyncFiles(client, sandbox_id)

    async def __aenter__(self) -> "AsyncSandbox":
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        try:
            await self.kill()
        finally:
            if self._owns_client:
                await self.client.aclose()

    @staticmethod
    async def create(
        *,
        client: Optional[AsyncCorevelosClient] = None,
        template: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        metadata: Optional[Mapping[str, str]] = None,
        project_id: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        network: Optional[Mapping[str, Any]] = None,
        volume_mounts: Optional[list[Mapping[str, Any]]] = None,
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        backend: Optional[str] = None,
        restart_policy: Optional[str] = None,
        restart_backoff: Optional[Mapping[str, Any]] = None,
        liveness_probe: Optional[Mapping[str, Any]] = None,
        auto_pause_memory: Optional[bool] = None,
        auto_pause: Optional[bool] = None,
        auto_resume: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        paused_ttl_seconds: Optional[int] = None,
        exposure: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        **client_options: Any,
    ) -> "AsyncSandbox":
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        body: dict[str, Any] = {}
        if template is not None:
            body["template"] = template
        if timeout_seconds is not None:
            body["timeoutSeconds"] = timeout_seconds
        if metadata is not None:
            body["metadata"] = dict(metadata)
        if project_id is not None:
            body["projectId"] = project_id
        if envs is not None:
            body["envs"] = dict(envs)
        if network is not None:
            body["network"] = dict(network)
        if volume_mounts is not None:
            body["volumeMounts"] = list(volume_mounts)
        if cpu is not None:
            body["cpu"] = cpu
        if memory is not None:
            body["memory"] = memory
        if rootfs_size is not None:
            body["rootfsSize"] = rootfs_size
        for field, value in {
            "backend": backend,
            "restartPolicy": restart_policy,
            "restartBackoff": restart_backoff,
            "livenessProbe": liveness_probe,
            "autoPauseMemory": auto_pause_memory,
        }.items():
            if value is not None:
                body[field] = value
        if auto_pause is not None:
            body["autoPause"] = auto_pause
        if auto_resume is not None:
            body["autoResume"] = auto_resume
        if idle_timeout_seconds is not None:
            body["idleTimeoutSeconds"] = idle_timeout_seconds
        if paused_ttl_seconds is not None:
            body["pausedTtlSeconds"] = paused_ttl_seconds
        if exposure is not None:
            body["exposure"] = exposure
        # Auto-generate an Idempotency-Key when omitted so automatic 429/503 retries
        # during high-concurrency bursts never double-boot a MicroVM.
        idem = idempotency_key if idempotency_key is not None else f"cv-py-{uuid.uuid4()}"
        try:
            sandbox = await connection.request(
                _API,
                required=("sandboxId",),
                method="POST",
                body=body,
                extra_headers={"Idempotency-Key": idem},
            )
        except Exception:
            if owns_client:
                await connection.aclose()
            raise
        assert sandbox is not None
        return AsyncSandbox(
            sandbox["sandboxId"],
            connection,
            traffic_access_token=sandbox.get("trafficAccessToken"),
            domain=sandbox.get("domain"),
            auto_pause=sandbox.get("autoPause"),
            owns_client=owns_client,
        )

    @staticmethod
    def connect(
        sandbox_id: str,
        *,
        client: Optional[AsyncCorevelosClient] = None,
        **client_options: Any,
    ) -> "AsyncSandbox":
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        return AsyncSandbox(sandbox_id, connection, owns_client=owns_client)

    @staticmethod
    async def list(
        *,
        client: Optional[AsyncCorevelosClient] = None,
        project_id: Optional[str] = None,
        limit: Optional[int] = None,
        state: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        label: Optional[str] = None,
        next_token: Optional[str] = None,
        **client_options: Any,
    ) -> dict[str, Any]:
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        query: dict[str, Any] = {}
        if project_id is not None:
            query["projectId"] = project_id
        if limit is not None:
            query["limit"] = limit
        if state is not None:
            query["state"] = state
        meta_expr = _serialize_metadata_filter(metadata, label)
        if meta_expr is not None:
            query["metadata"] = meta_expr
        if next_token is not None:
            query["nextToken"] = next_token
        try:
            result = await connection.request(_API, required=("sandboxes",), query=query)
            assert result is not None
            return result
        finally:
            if owns_client:
                await connection.aclose()

    @staticmethod
    async def bulk_kill(
        *,
        metadata: Mapping[str, str],
        client: Optional[AsyncCorevelosClient] = None,
        project_id: Optional[str] = None,
        state: Optional[str] = None,
        dry_run: bool = False,
        limit: int = 500,
        **client_options: Any,
    ) -> dict[str, Any]:
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        body: dict[str, Any] = {
            "metadata": dict(metadata),
            "dryRun": dry_run,
            "limit": limit,
        }
        if project_id is not None:
            body["projectId"] = project_id
        if state is not None:
            body["state"] = state
        try:
            result = await connection.request(
                f"{_API}/bulk-kill",
                required=("matched", "killed", "sandboxIds", "failed", "dryRun"),
                method="POST",
                body=body,
                retryable=True,
            )
            assert result is not None
            return result
        finally:
            if owns_client:
                await connection.aclose()

    @staticmethod
    async def get_quota_summary(
        *,
        client: Optional[AsyncCorevelosClient] = None,
        **client_options: Any,
    ) -> dict[str, Any]:
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        try:
            result = await connection.request(
                f"{_API}/summary",
                required=("running", "paused", "maxActiveMachines", "burnRateMicrosPerHour"),
            )
            assert result is not None
            return result
        finally:
            if owns_client:
                await connection.aclose()

    @staticmethod
    async def list_groups(
        *,
        group_by: str = "run_id",
        client: Optional[AsyncCorevelosClient] = None,
        project_id: Optional[str] = None,
        state: Optional[str] = None,
        limit: int = 50,
        **client_options: Any,
    ) -> dict[str, Any]:
        owns_client = client is None
        connection = client if client is not None else AsyncCorevelosClient(**client_options)
        query: dict[str, Any] = {"groupBy": group_by, "limit": limit}
        if project_id is not None:
            query["projectId"] = project_id
        if state is not None:
            query["state"] = state
        try:
            result = await connection.request(
                f"{_API}/groups",
                required=("groupBy", "groups", "availableKeys", "totalSandboxes"),
                query=query,
            )
            assert result is not None
            return result
        finally:
            if owns_client:
                await connection.aclose()

    async def get_info(self) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id), required=("sandboxId", "state")
        )
        assert result is not None
        return result

    async def is_running(self) -> bool:
        try:
            return (await self.get_info())["state"] == "running"
        except CorevelosApiError as error:
            if error.status == 404:
                return False
            raise

    async def set_timeout(self, seconds: int) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/timeout"),
            required=("sandboxId",),
            method="POST",
            body={"timeoutSeconds": seconds},
        )
        assert result is not None
        return result

    async def refresh(self, *, extend_by_seconds: Optional[int] = None) -> dict[str, Any]:
        body = {} if extend_by_seconds is None else {"extendBySeconds": extend_by_seconds}
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/refresh"),
            required=("sandboxId",),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def resize(
        self, *, cpu: Optional[int] = None, memory: Optional[int] = None
    ) -> dict[str, Any]:
        """Scale a running sandbox's CPU and/or memory up in place.

        ``cpu`` is a whole-vCPU target in millicores (1000–64000, 1000-millicore
        steps); ``memory`` is a MiB target (128–262144, 128-MiB steps). At least
        one target is required and an omitted dimension keeps its current
        allocation. Scale-up only: paused, busy, over-ceiling or
        capacity-exhausted targets raise ``CorevelosApiError`` (409/400); a
        runtime without live resize raises 503.
        """
        if cpu is None and memory is None:
            raise ValueError("resize requires at least one of cpu or memory")
        body: dict[str, Any] = {}
        if cpu is not None:
            body["cpu"] = cpu
        if memory is not None:
            body["memory"] = memory
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/resize"),
            required=("sandboxId", "cpuCount", "memoryMB"),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def pause(self) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/pause"),
            required=("status", "sandboxId"),
            method="POST",
            body={},
        )
        assert result is not None
        return result

    async def resume(
        self,
        *,
        timeout_seconds: Optional[int] = None,
        auto_pause: Optional[bool] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if timeout_seconds is not None:
            body["timeoutSeconds"] = timeout_seconds
        if auto_pause is not None:
            body["autoPause"] = auto_pause
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/resume"),
            required=("status", "sandboxId"),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def kill(self) -> None:
        try:
            await self.client.request(
                _sandbox_path(self.sandbox_id), method="DELETE", expect_empty=True
            )
        except CorevelosApiError as error:
            if error.status == 404:
                return
            raise

    async def run_code(
        self,
        code: str,
        *,
        language: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"code": code}
        if language is not None:
            body["language"] = language
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        result = await self.client.request(
            _sandbox_path(self._sandbox_id if hasattr(self, "_sandbox_id") else self.sandbox_id, "/code"),
            required=("results", "logs"),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def attach_volume(
        self,
        volume_id: str,
        path: str,
        *,
        read_only: bool = False,
    ) -> None:
        await self.client.request(
            _sandbox_path(self.sandbox_id, "/volumes"),
            method="POST",
            body={"volumeId": volume_id, "path": path, "readOnly": read_only},
            expect_empty=True,
        )

    async def create_snapshot(
        self,
        *,
        name: Optional[str] = None,
        mode: Optional[str] = None,
        backend: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if mode is not None:
            body["mode"] = mode
        if backend is not None:
            body["backend"] = backend
        if ttl_seconds is not None:
            body["ttlSeconds"] = ttl_seconds
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/snapshots"),
            required=("snapshotId",),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def fork(
        self,
        *,
        timeout_seconds: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        network: Optional[Mapping[str, Any]] = None,
        snapshot_mode: Optional[str] = None,
        snapshot_name: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
    ) -> "AsyncSandbox":
        body: dict[str, Any] = {}
        if timeout_seconds is not None:
            body["timeoutSeconds"] = timeout_seconds
        if snapshot_mode is not None:
            body["snapshotMode"] = snapshot_mode
        if snapshot_name is not None:
            body["snapshotName"] = snapshot_name
        if metadata is not None:
            body["metadata"] = dict(metadata)
        if network is not None:
            body["network"] = dict(network)
        child = await self.client.request(
            _sandbox_path(self.sandbox_id, "/fork"),
            required=("sandboxId",),
            method="POST",
            body=body,
            extra_headers=None if idempotency_key is None else {"Idempotency-Key": idempotency_key},
        )
        assert child is not None
        return AsyncSandbox(
            child["sandboxId"],
            self.client,
            traffic_access_token=child.get("trafficAccessToken"),
            domain=child.get("domain"),
            auto_pause=child.get("autoPause"),
            forked_from=child.get("forkedFrom"),
            owns_client=False,
        )

    async def rollback(self, snapshot_id: str) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/rollback"),
            method="POST",
            body={"snapshotId": snapshot_id},
        )
        assert result is not None
        return result

    async def get_exposed_port(self, port: int) -> dict[str, Any]:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be 1–65535")
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, f"/exposed-ports/{port}"),
            required=("endpoint",),
        )
        assert result is not None
        return result

    async def get_metrics(self, *, source: Optional[str] = None) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/metrics"),
            query={} if source is None else {"source": source},
        )
        assert result is not None
        return result

    async def get_logs(self, *, limit: Optional[int] = None) -> dict[str, Any]:
        query = {} if limit is None else {"limit": limit}
        result = await self.client.request(_sandbox_path(self.sandbox_id, "/logs"), query=query)
        assert result is not None
        return result

    async def get_network_policy(self) -> dict[str, Any]:
        result = await self.client.request(_sandbox_path(self.sandbox_id, "/network"))
        assert result is not None
        return result

    async def set_network_policy(self, policy: Mapping[str, Any]) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/network"), method="PUT", body=dict(policy)
        )
        assert result is not None
        return result

    async def get_cost(self) -> dict[str, Any]:
        result = await self.client.request(
            f"/api/v1/billing/usage/by-resource/{self.sandbox_id}",
            required=("resourceId", "subtotalMicros", "provisional"),
        )
        assert result is not None
        return result

    async def get_preview_info(self) -> dict[str, Any]:
        info = await self.client.request(
            _sandbox_path(self.sandbox_id, "/preview-urls"),
            required=("sandboxId", "domain", "exposure"),
        )
        assert info is not None
        self.domain = info["domain"]
        if "trafficAccessToken" in info:
            self.traffic_access_token = info["trafficAccessToken"]
        return info

    async def get_host(self, port: int) -> str:
        if not isinstance(port, int) or port < 1 or port > 65535:
            raise ValueError("port must be an integer between 1 and 65535")
        domain = self.domain or (await self.get_preview_info())["domain"]
        return f"{port}-{self.sandbox_id}.{domain}"

    async def create_preview_token(
        self, port: int, *, ttl_seconds: int = 900
    ) -> dict[str, Any]:
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/preview-token"),
            required=("sandboxId", "port", "token", "url", "expiresAt"),
            method="POST",
            body={"port": port, "ttlSeconds": ttl_seconds},
        )
        assert result is not None
        return result

    async def create_scoped_token(
        self,
        *,
        scopes: Sequence[str],
        ttl_seconds: int = 900,
        allowed_ports: Optional[Sequence[int]] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"scopes": list(scopes), "ttlSeconds": ttl_seconds}
        if allowed_ports is not None:
            body["allowedPorts"] = list(allowed_ports)
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/tokens"),
            required=("sandboxId", "token", "scopes", "expiresAt"),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    # ── SSH access (direct SSH over WebSocket only) ───────────────────────────

    async def create_ssh_token(
        self,
        *,
        label: Optional[str] = None,
        ttl_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Mint a short-lived SSH key grant for direct SSH to this sandbox.

        Direct SSH-over-WebSocket through CubeProxy is the only SSH access
        path: there is no SSH gateway, no public port 2222, and no
        token-as-username login. The returned ``privateKey`` is a one-time
        OpenSSH private key (PEM) whose public half is written to the guest
        account's ``.ssh/authorized_keys`` with an ``expiry-time`` option and a
        per-grant marker; save it locally with ``0o600`` permissions because it
        is never returned again.

        The login account is the ``username`` returned by the API: ``root`` on
        self-hosted/OSS deployments, or a non-root account (``corevelos`` on
        the managed cloud) provisioned in the guest on the first grant with
        passwordless sudo. Root key login is disabled in non-root mode, so
        always connect as the returned ``username``. The response also carries
        ``host`` (``8081-<sandboxId>.<domain>``), ``port`` (443), optional
        ``hostKey`` (the per-sandbox SSH host public key, rotated on the first
        grant; pin it in ``known_hosts``), ``proxyCommand``, and a ready-to-run
        ``command`` (``corevelos sandbox ssh <sandboxId>``) for direct SSH over
        WebSocket through CubeProxy.

        ``ttl_seconds`` defaults to 3600 (max 86400). Grant expiry only blocks
        new logins; it does not terminate an already-open session. Creation
        requires a running sandbox: a paused sandbox without auto-resume
        raises ``CorevelosApiError`` with status 409 (``sandbox_not_running``),
        and a deployment without SSH access raises 503
        (``ssh_access_unavailable``).
        """
        body: dict[str, Any] = {"ttlSeconds": ttl_seconds}
        if label is not None:
            body["label"] = label
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-tokens"),
            required=(
                "record",
                "privateKey",
                "host",
                "port",
                "username",
                "proxyCommand",
                "command",
            ),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def list_ssh_tokens(self) -> dict[str, Any]:
        """List SSH token grants for this sandbox (metadata only).

        Returns ``items`` plus optional ``sshAccess`` (``domain``, ``wsPort``,
        ``publicPort``, ``username``, ``proxyCommand``) when direct SSH access
        is enabled on the deployment. Private keys are never listed.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-tokens"),
            required=("items",),
        )
        assert result is not None
        return result

    async def revoke_ssh_token(self, token_id: str) -> dict[str, Any]:
        """Revoke one SSH token grant by id.

        Revocation removes this grant's marked public key from the guest
        account's ``.ssh/authorized_keys`` and terminates the sandbox's active
        guest ``sshd`` session processes (the listener stays up), so both new
        logins and open sessions end. A paused sandbox returns
        ``CorevelosApiError`` with status 409 (``sandbox_paused``) until it is
        resumed; a gone sandbox is marked revoked without guest cleanup.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, f"/ssh-tokens/{quote(token_id, safe='')}"),
            required=("revoked",),
            method="DELETE",
        )
        assert result is not None
        return result

    async def revoke_all_ssh_tokens(self) -> dict[str, Any]:
        """Revoke every SSH token grant for this sandbox.

        Removes all token-grant key markers from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` sessions. A paused sandbox returns ``CorevelosApiError`` with
        status 409 (``sandbox_paused``) until it is resumed.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-tokens"),
            required=("revoked",),
            method="DELETE",
        )
        assert result is not None
        return result

    async def create_ssh_key(
        self,
        public_key: str,
        *,
        label: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        """Authorize a customer-owned OpenSSH public key for direct SSH to this sandbox.

        The public key is written to the guest account's
        ``.ssh/authorized_keys`` as a marked line; the matching private key
        never leaves your machine. Connect as the returned ``username``
        (``root`` on self-hosted/OSS deployments, or the non-root managed-cloud
        account such as ``corevelos``, provisioned on first grant with
        passwordless sudo; root key login is disabled in non-root mode) to
        ``host`` (``8081-<sandboxId>.<domain>``) on ``port`` (443), using the
        returned ``proxyCommand`` and ``command`` over WebSocket through
        CubeProxy. When present, ``hostKey`` is the sandbox's per-sandbox SSH
        host public key (rotated on the first grant); pin it in ``known_hosts``.
        Returns ``record``, ``host``, ``port``, ``username``, optional
        ``hostKey``, ``proxyCommand``, and ``command``.

        ``ttl_seconds`` is optional (60–86400); expiry only blocks new logins
        and never terminates an open session. Creation requires a running
        sandbox (409 ``sandbox_not_running`` when paused without
        auto-resume); a deployment without SSH access raises 503
        (``ssh_access_unavailable``).
        """
        body: dict[str, Any] = {"publicKey": public_key}
        if label is not None:
            body["label"] = label
        if ttl_seconds is not None:
            body["ttlSeconds"] = ttl_seconds
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("record", "host", "port", "username", "proxyCommand", "command"),
            method="POST",
            body=body,
        )
        assert result is not None
        return result

    async def list_ssh_keys(self) -> dict[str, Any]:
        """List authorized OpenSSH public key grants for this sandbox (metadata only).

        Returns ``items`` plus optional ``sshAccess`` (``domain``, ``wsPort``,
        ``publicPort``, ``username``, ``proxyCommand``) when direct SSH access
        is enabled on the deployment. Private keys are never listed.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("items",),
        )
        assert result is not None
        return result

    async def revoke_ssh_key(self, key_id: str) -> dict[str, Any]:
        """Revoke one authorized OpenSSH public key by id.

        Removes this key grant's marker from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` session processes (the listener stays up), so both new logins
        and open sessions end. A paused sandbox returns ``CorevelosApiError``
        with status 409 (``sandbox_paused``) until it is resumed; a gone
        sandbox is marked revoked without guest cleanup.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, f"/ssh-keys/{quote(key_id, safe='')}"),
            required=("revoked",),
            method="DELETE",
        )
        assert result is not None
        return result

    async def revoke_all_ssh_keys(self) -> dict[str, Any]:
        """Revoke every authorized OpenSSH public key for this sandbox.

        Removes all key-grant markers from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` sessions. A paused sandbox returns ``CorevelosApiError`` with
        status 409 (``sandbox_paused``) until it is resumed.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("revoked",),
            method="DELETE",
        )
        assert result is not None
        return result

    async def get_ssh_audit(self) -> dict[str, Any]:
        """Read the SSH session and authentication audit snapshot for this sandbox.

        Calls ``GET /api/v1/sandboxes/{sandboxId}/ssh-audit``. The snapshot is
        read-only and requires direct SSH access (503
        ``ssh_access_unavailable`` when disabled) and a running sandbox: a
        paused sandbox raises ``CorevelosApiError`` with status 409
        (``sandbox_paused``) until resumed.

        Returns the parsed snapshot exactly as the API sends it: ``sandboxId``;
        ``username`` (the guest login account); ``activeSessions`` (active
        guest ``sshd`` session processes); ``accepted`` and ``failed`` (login
        counts from the guest ``sshd`` auth log tail); ``logAvailable``
        (whether that log was readable); ``recent`` (up to 20 recent events,
        each with ``event`` = ``accepted``/``failed``, ``user``,
        ``fingerprint``, ``source``, and ``reason``); ``alert`` (``threshold``
        — default 5 failed logins, configured by
        ``SSH_ACCESS_AUTH_FAILURE_ALERT_THRESHOLD`` — and ``triggered`` when
        ``failed >= threshold``); and ``checkedAt`` (ISO-8601 timestamp).

        ``source`` is the address observed by the guest ``sshd`` (the guest
        loopback bridge in the direct-WSS topology). The audit exposes only
        session/auth metadata, never SSH payloads or private keys.
        """
        result = await self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-audit"),
            required=(
                "sandboxId",
                "username",
                "activeSessions",
                "accepted",
                "failed",
                "logAvailable",
                "recent",
                "alert",
                "checkedAt",
            ),
        )
        assert result is not None
        return result

    async def get_preview_url(
        self,
        port: int,
        *,
        path: Optional[str] = None,
        scheme: str = "https",
        signed: bool = False,
        ttl_seconds: int = 900,
    ) -> str:
        if signed:
            minted = await self.create_preview_token(port, ttl_seconds=ttl_seconds)
            url = str(minted["url"])
            if not path or path == "/":
                return url
            base, sep, query = url.partition("?")
            extra = path if path.startswith("/") else f"/{path}"
            return f"{base.rstrip('/')}{extra}?{query}" if sep else f"{base.rstrip('/')}{extra}"
        host = await self.get_host(port)
        if not path:
            return f"{scheme}://{host}"
        normalized = path if path.startswith("/") else f"/{path}"
        return f"{scheme}://{host}{normalized}"
