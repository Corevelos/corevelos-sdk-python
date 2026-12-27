"""The ``Sandbox`` class — the E2B vocabulary over Corevelos routes.

What "E2B-compatible" buys and what it deliberately does not: a developer who
knows ``@e2b/code-interpreter`` can write the same shapes here —
``Sandbox.create()``, ``sandbox.commands.run()``, ``sandbox.files.read()`` —
against a deployment whose wire, auth, and semantics are Corevelos' own. The
methods E2B has that this platform does not offer (secrets, git, IAM tokens,
template builders, filesystem watch) are absent rather than stubbed: an SDK
that fabricates a result is worse than one that never claims the surface.

Method names are Python's (``get_info``, ``run_code``); the wire keys stay the
service's (``sandboxId``, ``exitCode``), so a response dict is exactly what
the REST API returned.
"""
from __future__ import annotations

from typing import Any, Callable, Iterator, Mapping, Optional
from urllib.parse import quote
import uuid

from ._client import CorevelosApiError, CorevelosClient, CorevelosContractError
from ._modules import Commands, Files, Pty
from ._sse import LOG_EVENT_KEYS, iter_sse_events

_API = "/api/v1/sandboxes"
NEVER_TIMEOUT = -1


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


class Sandbox:
    """One connected sandbox handle.

    Cheap to construct and safe to construct twice: it holds an id and a
    client, nothing else, so reconnecting is making another one. Nothing here
    caches state the control plane owns — every read goes to the source of
    truth.
    """

    def __init__(
        self,
        sandbox_id: str,
        client: CorevelosClient,
        *,
        traffic_access_token: Optional[str] = None,
        domain: Optional[str] = None,
        auto_pause: Optional[bool] = None,
        forked_from: Optional[dict[str, Any]] = None,
    ) -> None:
        self.sandbox_id = sandbox_id
        #: The connection this handle speaks through. Public because it is the
        #: constructor argument for the account-scoped modules
        #: (``Templates(client)``): a sandbox is the one object a customer
        #: already holds a live client in.
        self.client = client
        #: The sandbox's traffic token, as delivered by the create (or fork)
        #: that produced this handle. Present only for restricted sandboxes —
        #: and only on a handle born from that create: the control plane
        #: delivers it exactly once, so a ``connect()`` handle has none until
        #: ``get_preview_info()`` fetches it. Treat it as a credential.
        self.traffic_access_token: Optional[str] = traffic_access_token
        #: The domain preview URLs are built on, when the create response
        #: carried it. ``get_host`` prefers this to avoid a round trip;
        #: ``get_preview_info`` refreshes it.
        self.domain: Optional[str] = domain
        #: The timeout disposition the create response carried — the platform
        #: default (pause) when the caller said nothing. Absent on a
        #: ``connect()`` handle: it knows nothing until it asks.
        self.auto_pause: Optional[bool] = auto_pause
        #: Parent sandbox and backing snapshot returned when this handle was forked.
        self.forked_from = forked_from
        self.commands = Commands(client, sandbox_id)
        self.files = Files(client, sandbox_id)
        self.pty = Pty(client, sandbox_id)

    # ── factories ────────────────────────────────────────────────────────────

    @staticmethod
    def create(
        *,
        client: Optional[CorevelosClient] = None,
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
    ) -> "Sandbox":
        """Create a sandbox and return a connected handle. Resolves when the
        control plane says it exists — the same moment E2B's create does.

        Pass ``client=CorevelosClient(...)`` or the client options directly
        (``api_base_url=…``, ``api_key=…``, ``timeout_s=…``).

        ``exposure`` is ``'restricted'`` (the deployment default when omitted
        here too — every port token-gated) or ``'public'`` (anyone with the URL
        can connect). Create-time only: the proxy writes its access metadata
        once, at creation.

        ``idempotency_key`` makes the create retry-safe: a retry with the same
        key and the same options replays the first response — traffic token
        included, no second MicroVM — instead of double-booting. Generate one
        per *operation*, not per process: the same key with different options
        answers 409.
        """
        connection = client if client is not None else CorevelosClient(**client_options)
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
        for field, value in {"backend": backend, "restartPolicy": restart_policy, "restartBackoff": restart_backoff,
                             "livenessProbe": liveness_probe, "autoPauseMemory": auto_pause_memory}.items():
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
        idem = idempotency_key if idempotency_key is not None else f"cv-py-{uuid.uuid4()}"
        sandbox = connection.request(
            _API,
            required=("sandboxId",),
            method="POST",
            body=body,
            extra_headers={"Idempotency-Key": idem},
        )
        return Sandbox(
            sandbox["sandboxId"],
            connection,
            traffic_access_token=sandbox.get("trafficAccessToken"),
            domain=sandbox.get("domain"),
            auto_pause=sandbox.get("autoPause"),
        )

    @staticmethod
    def connect(
        sandbox_id: str,
        *,
        client: Optional[CorevelosClient] = None,
        **client_options: Any,
    ) -> "Sandbox":
        """A handle to an existing sandbox. Nothing is verified until the first call."""
        return Sandbox(sandbox_id, client if client is not None else CorevelosClient(**client_options))

    @staticmethod
    def list(
        *,
        client: Optional[CorevelosClient] = None,
        project_id: Optional[str] = None,
        limit: Optional[int] = None,
        state: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        label: Optional[str] = None,
        next_token: Optional[str] = None,
        **client_options: Any,
    ) -> dict[str, Any]:
        """List this credential's sandboxes, as a page: ``{"sandboxes": [...],
        "nextToken": ...}``. Pass ``metadata={"run_id": "..."}`` or a ``label``
        expression (``key=value,key=value``)."""
        connection = client if client is not None else CorevelosClient(**client_options)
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
        return connection.request(_API, required=("sandboxes",), query=query)

    @staticmethod
    def bulk_kill(
        *,
        metadata: Mapping[str, str],
        client: Optional[CorevelosClient] = None,
        project_id: Optional[str] = None,
        state: Optional[str] = None,
        dry_run: bool = False,
        limit: int = 500,
        **client_options: Any,
    ) -> dict[str, Any]:
        """Bulk-terminate all accessible non-hosted sandboxes matching ALL metadata key-value pairs."""
        connection = client if client is not None else CorevelosClient(**client_options)
        body: dict[str, Any] = {
            "metadata": dict(metadata),
            "dryRun": dry_run,
            "limit": limit,
        }
        if project_id is not None:
            body["projectId"] = project_id
        if state is not None:
            body["state"] = state
        return connection.request(
            f"{_API}/bulk-kill",
            required=("matched", "killed", "sandboxIds", "failed", "dryRun"),
            method="POST",
            body=body,
            retryable=True,
        )

    @staticmethod
    def get_quota_summary(
        *,
        client: Optional[CorevelosClient] = None,
        **client_options: Any,
    ) -> dict[str, Any]:
        """Live workspace concurrency counts, tier ceilings, and estimated hourly burn rate."""
        connection = client if client is not None else CorevelosClient(**client_options)
        return connection.request(
            f"{_API}/summary",
            required=("running", "paused", "maxActiveMachines", "burnRateMicrosPerHour"),
        )

    @staticmethod
    def list_groups(
        *,
        group_by: str = "run_id",
        client: Optional[CorevelosClient] = None,
        project_id: Optional[str] = None,
        state: Optional[str] = None,
        limit: int = 50,
        **client_options: Any,
    ) -> dict[str, Any]:
        """Group accessible sandboxes by a neutral metadata key (default ``run_id``)."""
        connection = client if client is not None else CorevelosClient(**client_options)
        query: dict[str, Any] = {"groupBy": group_by, "limit": limit}
        if project_id is not None:
            query["projectId"] = project_id
        if state is not None:
            query["state"] = state
        return connection.request(
            f"{_API}/groups",
            required=("groupBy", "groups", "availableKeys", "totalSandboxes"),
            query=query,
        )

    # ── reads ────────────────────────────────────────────────────────────────

    def get_info(self) -> dict[str, Any]:
        """The control plane's own view of this sandbox, enriched beyond a list row."""
        return self.client.request(
            _sandbox_path(self.sandbox_id), required=("sandboxId", "state")
        )

    def is_running(self) -> bool:
        """True only while running; paused, exited and absent sandboxes return False."""
        try:
            return self.get_info()["state"] == "running"
        except CorevelosApiError as error:
            if error.status == 404:
                return False
            raise

    # ── lifetime ─────────────────────────────────────────────────────────────

    def set_timeout(self, seconds: int) -> dict[str, Any]:
        """Set seconds from now, or NEVER_TIMEOUT (-1) for unlimited while funded."""
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/timeout"),
            method="POST",
            body={"timeoutSeconds": seconds},
        )

    def refresh(self, extend_by_seconds: Optional[int] = None) -> dict[str, Any]:
        """Add finite seconds, or omit to renew the last lifetime (including unlimited)."""
        body: dict[str, Any] = {}
        if extend_by_seconds is not None:
            body["extendBySeconds"] = extend_by_seconds
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/refresh"), method="POST", body=body
        )

    def resize(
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
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/resize"),
            required=("sandboxId", "cpuCount", "memoryMB"),
            method="POST",
            body=body,
        )

    def fork(
        self,
        *,
        timeout_seconds: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        network: Optional[dict[str, Any]] = None,
        snapshot_mode: Optional[str] = None,
        snapshot_name: Optional[str] = None,
        metadata: Optional[dict[str, str]] = None,
    ) -> "Sandbox":
        """Fork the running VM. Full mode preserves memory, processes and tmpfs.
        Use ``snapshot_mode="fs-only"`` to cold-boot from its disk state. Kill the
        child before deleting the backing snapshot in ``child.forked_from``.

        ``idempotency_key`` carries the same retry-safety contract as on
        create: a retry with the same key and options replays the first child
        instead of snapshotting the parent a second time."""
        body: dict[str, Any] = {}
        if timeout_seconds is not None:
            body["timeoutSeconds"] = timeout_seconds
        if snapshot_mode is not None:
            body["snapshotMode"] = snapshot_mode
        if snapshot_name is not None:
            body["snapshotName"] = snapshot_name
        if metadata is not None:
            body["metadata"] = metadata
        if network is not None:
            body["network"] = network
        child = self.client.request(
            _sandbox_path(self.sandbox_id, "/fork"),
            required=("sandboxId",),
            method="POST",
            body=body,
            extra_headers=None if idempotency_key is None else {"Idempotency-Key": idempotency_key},
        )
        return Sandbox(
            child["sandboxId"],
            self.client,
            traffic_access_token=child.get("trafficAccessToken"),
            domain=child.get("domain"),
            auto_pause=child.get("autoPause"),
            forked_from=child.get("forkedFrom"),
        )

    def pause(self) -> dict[str, Any]:
        """Freeze the MicroVM. A paused sandbox answers reads but cannot run anything."""
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/pause"),
            required=("sandboxId",),
            method="POST",
        )

    def resume(
        self, *, timeout_seconds: Optional[int] = None, auto_pause: Optional[bool] = None
    ) -> dict[str, Any]:
        """Thaw the VM. An omitted timeout preserves unlimited; finite timeouts use the default."""
        body: dict[str, Any] = {}
        if timeout_seconds is not None:
            body["timeoutSeconds"] = timeout_seconds
        if auto_pause is not None:
            body["autoPause"] = auto_pause
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/resume"),
            required=("sandboxId",),
            method="POST",
            body=body,
        )

    def kill(self) -> None:
        """Delete the sandbox and everything in it. Idempotent: a missing
        sandbox is success."""
        try:
            self.client.request(_sandbox_path(self.sandbox_id), method="DELETE", expect_empty=True)
        except CorevelosApiError as error:
            if error.status == 404:
                return
            raise

    # ── the code kernel ──────────────────────────────────────────────────────

    def run_code(
        self,
        code: str,
        *,
        language: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
        on_stdout: Optional[Callable[[dict[str, Any]], None]] = None,
        on_stderr: Optional[Callable[[dict[str, Any]], None]] = None,
        on_result: Optional[Callable[[dict[str, Any]], None]] = None,
        on_error: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> dict[str, Any]:
        """Evaluate source in the sandbox's stateful kernel: variables and
        imports persist from one call to the next. A kernel that raises still
        answers 200 — check ``error`` on the result, it is a result, not an
        exception."""
        if any(callback is not None for callback in (on_stdout, on_stderr, on_result, on_error)):
            feed = self.stream_code(code, language=language, envs=envs, timeout_ms=timeout_ms)
            callbacks = {"stdout": on_stdout, "stderr": on_stderr, "result": on_result, "execution_error": on_error}
            try:
                for event in feed:
                    kind = event["type"]
                    if kind == "complete":
                        return event["execution"]
                    callback = callbacks.get(kind)
                    if callback is not None:
                        callback({"line": event["line"], "timestamp": event["timestamp"]}
                                 if kind in ("stdout", "stderr") else event["result" if kind == "result" else "error"])
            finally:
                feed.close()
            raise CorevelosContractError("Code stream ended without completion", "/code/stream")
        body: dict[str, Any] = {"code": code}
        if language is not None:
            body["language"] = language
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/code"),
            required=("results", "logs"),
            method="POST",
            body=body,
        )

    def stream_code(self, code: str, *, language: Optional[str] = None,
                    envs: Optional[Mapping[str, str]] = None,
                    timeout_ms: Optional[int] = None) -> Iterator[dict[str, Any]]:
        """Yield live code events. Close the iterator to cancel its request.

        A complete event is required for success. Never reconnect/retry an
        interrupted execution automatically: its writes may already exist.
        Use contextlib.closing() if stopping iteration early.
        """
        path = _sandbox_path(self.sandbox_id, "/code/stream")
        body: dict[str, Any] = {"code": code}
        if language is not None: body["language"] = language
        if envs is not None: body["envs"] = dict(envs)
        if timeout_ms is not None: body["timeoutMs"] = timeout_ms
        response = self.client.stream(path, method="POST", body=body)
        terminal = False
        try:
            for event in iter_sse_events(response, path=path, required_by_type={
                "stdout": ("line", "timestamp"), "stderr": ("line", "timestamp"),
                "result": ("result",), "execution_error": ("error",),
                "complete": ("execution",), "failure": ("error",),
            }, terminal=("complete", "failure")):
                kind = event["type"]
                if kind in ("stdout", "stderr") and (not isinstance(event["line"], str) or
                        not isinstance(event["timestamp"], (int, float))):
                    raise CorevelosContractError("Malformed code output event", path)
                if kind in ("result", "execution_error"):
                    item = event["result" if kind == "result" else "error"]
                    if not isinstance(item, dict) or (kind == "execution_error" and
                            not all(isinstance(item.get(key), str) for key in ("name", "value", "traceback"))):
                        raise CorevelosContractError("Malformed code result/error event", path)
                if kind == "failure":
                    error = event["error"]
                    if not isinstance(error, dict) or not isinstance(error.get("code"), str) or not isinstance(error.get("message"), str):
                        raise CorevelosContractError("Malformed code stream failure", path)
                    raise CorevelosApiError(error.get("status", 502), error["code"], error["message"])
                if kind == "complete":
                    execution = event["execution"]
                    if (not isinstance(execution, dict) or not isinstance(execution.get("results"), list) or
                            not isinstance(execution.get("logs"), dict) or
                            not all(isinstance(execution["logs"].get(key), list) and
                                    all(isinstance(line, str) for line in execution["logs"][key]) for key in ("stdout", "stderr"))):
                        raise CorevelosContractError("Malformed code stream completion", path)
                    terminal = True
                yield event
            if not terminal:
                raise CorevelosContractError("Code stream ended without completion; execution may have run", path)
        finally:
            response.close()

    # ── snapshots ────────────────────────────────────────────────────────────

    def get_exposed_port(self, port: int) -> dict[str, Any]:
        """Direct TCP mapping for an explicitly public sandbox."""
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be 1–65535")
        return self.client.request(_sandbox_path(self.sandbox_id, f"/exposed-ports/{port}"), required=("endpoint",))

    def attach_volume(self, volume_id: str, path: str, *, read_only: bool = False) -> None:
        """Hot-attach an owned persistent volume to this running sandbox over virtiofs."""
        self.client.request(
            _sandbox_path(self.sandbox_id, "/volumes"),
            method="POST",
            body={"volumeId": volume_id, "path": path, "readOnly": read_only},
            expect_empty=True,
        )

    def create_snapshot(
        self,
        *,
        name: Optional[str] = None,
        mode: Optional[str] = None,
        backend: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        """Snapshot the whole MicroVM — memory, processes, tmpfs, disk — in
        place. The snapshot outlives this sandbox and this SDK: delete it
        through ``Snapshots`` once nothing references it, or it keeps occupying
        storage (and metering)."""
        body: dict[str, Any] = {} if name is None else {"name": name}
        if mode is not None:
            body["mode"] = mode
        if backend is not None:
            body["backend"] = backend
        if ttl_seconds is not None:
            body["ttlSeconds"] = ttl_seconds
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/snapshots"),
            required=("snapshotId",),
            method="POST",
            body=body,
        )

    def rollback(self, snapshot_id: str) -> dict[str, Any]:
        """Roll this sandbox back to a snapshot, in place. The running state is
        replaced wholesale — the envd session is invalidated too, so any cached
        handle is stale after this resolves, including this SDK's own modules
        (they recover: every call goes to the control plane, which re-opens)."""
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/rollback"),
            method="POST",
            body={"snapshotId": snapshot_id},
        )

    # ── observability ────────────────────────────────────────────────────────

    def get_metrics(self, *, source: Optional[str] = None) -> dict[str, Any]:
        """One resource-usage sample, measured inside the guest. A sample, not
        a series — poll and keep the points yourself. Note it runs a command
        in the guest, which wakes a paused sandbox: check ``state`` first if
        you rely on ``auto_pause``."""
        return self.client.request(_sandbox_path(self.sandbox_id, "/metrics"), query={} if source is None else {"source": source})

    def get_logs(self, *, limit: Optional[int] = None) -> dict[str, Any]:
        """The MicroVM's own lifecycle record (boot, snapshot restore, agent
        readiness, pause, shutdown) — not guest output. Read it after
        something went wrong; it does not wake a paused sandbox, and it dies
        with the sandbox."""
        query: dict[str, Any] = {}
        if limit is not None:
            query["limit"] = limit
        return self.client.request(_sandbox_path(self.sandbox_id, "/logs"), query=query)

    def stream_logs(self, *, limit: Optional[int] = None) -> Iterator[dict[str, Any]]:
        """The lifecycle record as it grows — ``get_logs`` as a generator.

        Yields event dicts with a ``type`` key: a ``snapshot`` (the same
        window ``get_logs(limit=...)`` would return), then one ``log`` event
        per new line, then ``gone`` when the sandbox dies. ``break`` (or
        closing the generator) closes the connection with it.

        There is no push upstream: the control plane re-reads on a short
        interval and diffs, so a line arrives within roughly that interval of
        being written. A failed open raises the usual ``CorevelosApiError``;
        a drifted frame ``CorevelosContractError``.
        """
        path = _sandbox_path(self.sandbox_id, "/logs/stream")
        query: dict[str, Any] = {}
        if limit is not None:
            query["limit"] = limit
        response = self.client.stream(path, query=query or None)
        try:
            yield from iter_sse_events(
                response,
                path=path,
                required_by_type=LOG_EVENT_KEYS,
                terminal=("gone",),
            )
        finally:
            response.close()

    def get_network_policy(self) -> dict[str, Any]:
        """The egress/ingress policy this control plane last applied — which is
        not the same as the sandbox's policy: ``known: False`` means nothing
        has been applied through this control plane since it started, and
        saying otherwise would be inventing an answer."""
        return self.client.request(_sandbox_path(self.sandbox_id, "/network"))

    def set_network_policy(self, policy: Mapping[str, Any]) -> dict[str, Any]:
        """Replace the sandbox's egress/ingress policy. Replace, not merge:
        what you send is what holds. The shape is the contract's
        ``SandboxNetworkPolicy`` (``allowOut``/``denyOut`` + ordered ``rules``)."""
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/network"),
            method="PUT",
            body=dict(policy),
        )

    # ── run cost ──────────────────────────────────────────────────────────────

    def get_cost(self) -> dict[str, Any]:
        """What this run has cost, from the billing ledger rather than the
        sandbox record — which is why it still answers after ``kill()``: the
        question is usually asked once the run is over.

        The amount is gross of the free-tier allowance (the service's rule
        for any per-resource figure — the allowance is per-account), and
        ``provisional`` is true while any meter is still open. The path is a
        billing route, but the method lives here because the run *is* the
        sandbox: a ``connect()`` handle works for it too."""
        return self.client.request(
            f"/api/v1/billing/usage/by-resource/{self.sandbox_id}",
            required=("resourceId", "subtotalMicros", "provisional"),
        )

    # ── preview URLs ─────────────────────────────────────────────────────────

    def get_host(self, port: int = 49983) -> str:
        """The hostname a port of this sandbox is reachable on:
        ``{port}-{sandboxId}.{domain}``.

        E2B's vocabulary (its ``getHost`` does the same); the name is
        load-bearing, not cosmetic — the proxy routes by it and a header or
        bare address cannot replace it. Uses the domain the create response
        carried when there is one, else asks the control plane, because a
        ``connect()`` handle knows only the id.
        """
        if self.domain is None:
            self.get_preview_info()
        assert self.domain is not None  # refreshed by get_preview_info
        return f"{port}-{self.sandbox_id}.{self.domain}"

    def get_ai_gateway(self) -> dict[str, Any]:
        """Read Auto Managed AI Gateway vs BYOK status for a desktop sandbox."""
        return self.client.request(_sandbox_path(self.sandbox_id, "/ai-gateway"))

    def set_ai_gateway(
        self,
        *,
        enabled: bool,
        model: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        open_settings_on_disable: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Enable Auto Managed AI Gateway or switch back to BYOK on a desktop sandbox."""
        body: dict[str, Any] = {"enabled": enabled}
        if model is not None:
            body["model"] = model
        if ttl_seconds is not None:
            body["ttlSeconds"] = ttl_seconds
        if open_settings_on_disable is not None:
            body["openSettingsOnDisable"] = open_settings_on_disable
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ai-gateway"),
            method="POST",
            body=body,
        )

    def create_preview_token(
        self, port: int, *, ttl_seconds: int = 900
    ) -> dict[str, Any]:
        """Mint a short-lived signed preview token bound strictly to ``(sandboxId, port)``."""
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/preview-token"),
            required=("sandboxId", "port", "token", "url", "expiresAt"),
            method="POST",
            body={"port": port, "ttlSeconds": ttl_seconds},
        )

    def create_scoped_token(
        self,
        *,
        scopes: list[str],
        ttl_seconds: int = 900,
        allowed_ports: Optional[list[int]] = None,
    ) -> dict[str, Any]:
        """Mint a short-lived single-sandbox scoped browser token (``cvs_...``)."""
        body: dict[str, Any] = {"scopes": list(scopes), "ttlSeconds": ttl_seconds}
        if allowed_ports is not None:
            body["allowedPorts"] = list(allowed_ports)
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/tokens"),
            required=("sandboxId", "token", "scopes", "expiresAt"),
            method="POST",
            body=body,
        )

    # ── SSH access (direct SSH over WebSocket only) ───────────────────────────

    def create_ssh_token(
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
        return self.client.request(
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

    def list_ssh_tokens(self) -> dict[str, Any]:
        """List SSH token grants for this sandbox (metadata only).

        Returns ``items`` plus optional ``sshAccess`` (``domain``, ``wsPort``,
        ``publicPort``, ``username``, ``proxyCommand``) when direct SSH access
        is enabled on the deployment. Private keys are never listed.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-tokens"),
            required=("items",),
        )

    def revoke_ssh_token(self, token_id: str) -> dict[str, Any]:
        """Revoke one SSH token grant by id.

        Revocation removes this grant's marked public key from the guest
        account's ``.ssh/authorized_keys`` and terminates the sandbox's active
        guest ``sshd`` session processes (the listener stays up), so both new
        logins and open sessions end. A paused sandbox returns
        ``CorevelosApiError`` with status 409 (``sandbox_paused``) until it is
        resumed; a gone sandbox is marked revoked without guest cleanup.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, f"/ssh-tokens/{quote(token_id, safe='')}"),
            required=("revoked",),
            method="DELETE",
        )

    def revoke_all_ssh_tokens(self) -> dict[str, Any]:
        """Revoke every SSH token grant for this sandbox.

        Removes all token-grant key markers from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` sessions. A paused sandbox returns ``CorevelosApiError`` with
        status 409 (``sandbox_paused``) until it is resumed.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-tokens"),
            required=("revoked",),
            method="DELETE",
        )

    def create_ssh_key(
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
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("record", "host", "port", "username", "proxyCommand", "command"),
            method="POST",
            body=body,
        )

    def list_ssh_keys(self) -> dict[str, Any]:
        """List authorized OpenSSH public key grants for this sandbox (metadata only).

        Returns ``items`` plus optional ``sshAccess`` (``domain``, ``wsPort``,
        ``publicPort``, ``username``, ``proxyCommand``) when direct SSH access
        is enabled on the deployment. Private keys are never listed.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("items",),
        )

    def revoke_ssh_key(self, key_id: str) -> dict[str, Any]:
        """Revoke one authorized OpenSSH public key by id.

        Removes this key grant's marker from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` session processes (the listener stays up), so both new logins
        and open sessions end. A paused sandbox returns ``CorevelosApiError``
        with status 409 (``sandbox_paused``) until it is resumed; a gone
        sandbox is marked revoked without guest cleanup.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, f"/ssh-keys/{quote(key_id, safe='')}"),
            required=("revoked",),
            method="DELETE",
        )

    def revoke_all_ssh_keys(self) -> dict[str, Any]:
        """Revoke every authorized OpenSSH public key for this sandbox.

        Removes all key-grant markers from the guest account's
        ``.ssh/authorized_keys`` and terminates the sandbox's active guest
        ``sshd`` sessions. A paused sandbox returns ``CorevelosApiError`` with
        status 409 (``sandbox_paused``) until it is resumed.
        """
        return self.client.request(
            _sandbox_path(self.sandbox_id, "/ssh-keys"),
            required=("revoked",),
            method="DELETE",
        )

    def get_ssh_audit(self) -> dict[str, Any]:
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
        return self.client.request(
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

    def get_preview_url(
        self,
        port: int,
        *,
        path: Optional[str] = None,
        scheme: str = "https",
        signed: bool = False,
        ttl_seconds: int = 900,
    ) -> str:
        """One preview URL for ``port``.

        Pass ``signed=True`` to mint a short-lived private per-port preview URL
        supporting transparent wake-on-HTTP and WebSocket/HMR.
        """
        if signed:
            minted = self.create_preview_token(port, ttl_seconds=ttl_seconds)
            url = str(minted["url"])
            if not path or path == "/":
                return url
            base, sep, query = url.partition("?")
            extra = path if path.startswith("/") else f"/{path}"
            return f"{base.rstrip('/')}{extra}?{query}" if sep else f"{base.rstrip('/')}{extra}"
        host = self.get_host(port)
        return f"{scheme}://{host}{path or ''}"

    def get_preview_info(self) -> dict[str, Any]:
        """Everything preview URLs need, from the one route that can still say
        it: the domain, the exposure, and — for a restricted sandbox — the
        traffic token. The authoritative retrieval after the create's single
        delivery, and the only one a ``connect()`` handle ever gets."""
        info = self.client.request(
            _sandbox_path(self.sandbox_id, "/preview-urls"),
            required=("sandboxId", "domain", "exposure"),
        )
        if info.get("domain"):
            self.domain = info["domain"]
        return info
