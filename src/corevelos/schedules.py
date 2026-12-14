"""Schedules — cron-driven sandbox creates.

A schedule is a stored create body plus a cron expression: when the
expression comes due, the control plane performs the same create the owner
would — the same quota, spend and template gates, the same per-key billing
attribution — and tells the subject's webhook endpoints (``schedule.fired``
with the new sandbox's id, or ``schedule.failed`` with the refusal's reason).
What runs *inside* the sandbox is the customer's automation responding to
that webhook; a schedule never runs anything itself.

The cron dialect is deliberately small: five fields (minute hour
day-of-month month day-of-week), UTC only, digits only — no names, no
macros, no seconds. An expression with no occurrence inside the five-year
horizon (a February 31st) is refused at create.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote

from ._client import CorevelosClient

#: The ``sandbox`` block takes the same keys ``Sandbox.create`` takes, in the
#: same snake_case spelling — translated here to the wire's camelCase. Unknown
#: keys pass through untouched so the service's strict body schema is the one
#: that refuses them, loudly, rather than this map silently dropping a typo.
_SANDBOX_KEY_MAP = {
    "template": "template",
    "timeout_seconds": "timeoutSeconds",
    "metadata": "metadata",
    "project_id": "projectId",
    "envs": "envs",
    "network": "network",
    "volume_mounts": "volumeMounts",
    "cpu": "cpu",
    "memory": "memory",
    "rootfs_size": "rootfsSize",
    "backend": "backend",
    "restart_policy": "restartPolicy",
    "restart_backoff": "restartBackoff",
    "liveness_probe": "livenessProbe",
    "auto_pause_memory": "autoPauseMemory",
    "auto_pause": "autoPause",
    "auto_resume": "autoResume",
    "idle_timeout_seconds": "idleTimeoutSeconds",
    "paused_ttl_seconds": "pausedTtlSeconds",
    "exposure": "exposure",
}


def _sandbox_body(sandbox: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """One ``sandbox`` block: snake_case in, the create body's wire keys out.

    Containers are copied shallowly — what the caller holds never becomes the
    stored body by reference.
    """
    if sandbox is None:
        return {}
    body: dict[str, Any] = {}
    for key, value in sandbox.items():
        wire_key = _SANDBOX_KEY_MAP.get(key, key)
        body[wire_key] = dict(value) if isinstance(value, Mapping) else value
    return body


class Schedules:
    """Schedule management. The tick itself lives in the control plane; nothing
    here waits on a clock. Creating one requires at least one registered
    webhook endpoint for the credential's subject — a fire that fails silently
    is the one outcome the platform refuses to allow."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def create(
        self,
        *,
        cron: str,
        sandbox: Optional[Mapping[str, Any]] = None,
        name: Optional[str] = None,
        enabled: Optional[bool] = None,
        job: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        """Register a schedule. ``cron`` is five UTC fields; ``sandbox`` takes
        the same keys ``Sandbox.create`` takes (minus the per-call concerns —
        a fire is the control plane acting on a stored body, not this client
        retrying, so there is no ``idempotency_key`` here). Returns the stored
        schedule, next fire included."""
        body: dict[str, Any] = {"cron": cron, "sandbox": _sandbox_body(sandbox)}
        if name is not None:
            body["name"] = name
        if enabled is not None:
            body["enabled"] = enabled
        if job is not None:
            body["job"] = dict(job)
        return self._client.request(
            "/api/v1/schedules", method="POST", body=body, required=("scheduleId",)
        )

    def list(self) -> dict[str, Any]:
        """Every schedule the credential's subject holds, newest first."""
        return self._client.request("/api/v1/schedules")

    def get(self, schedule_id: str) -> dict[str, Any]:
        """One schedule by id. Another subject's id reads as ``not_found``."""
        return self._client.request(f"/api/v1/schedules/{schedule_id}")

    def update(
        self,
        schedule_id: str,
        *,
        name: Optional[str] = None,
        cron: Optional[str] = None,
        enabled: Optional[bool] = None,
        sandbox: Optional[Mapping[str, Any]] = None,
        job: Any = ...,
    ) -> dict[str, Any]:
        """Change the label, the cron expression, the stored create body, or
        the enabled flag. A new cron is validated like a new schedule's;
        re-enabling schedules from that moment — never the backlog of runs
        missed while disabled. ``sandbox`` replaces the stored body wholesale.

        An absent keyword leaves that field unchanged. Pass ``job=None`` to
        clear a scheduled job and return to webhook-driven allocation.
        """
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if cron is not None:
            body["cron"] = cron
        if enabled is not None:
            body["enabled"] = enabled
        if sandbox is not None:
            body["sandbox"] = _sandbox_body(sandbox)
        if job is not ...:
            body["job"] = None if job is None else dict(job)
        return self._client.request(
            f"/api/v1/schedules/{schedule_id}", method="PATCH", body=body
        )

    def runs(self, schedule_id: str, *, before: Optional[str] = None) -> dict[str, Any]:
        """List recent job run history for a scheduled command job."""
        query = {} if before is None else {"before": before}
        return self._client.request(
            f"/api/v1/schedules/{quote(schedule_id, safe='')}/runs", query=query
        )

    def run(self, schedule_id: str, run_at: str) -> dict[str, Any]:
        """Read one scheduled job run record by its ``runAt`` timestamp."""
        return self._client.request(
            f"/api/v1/schedules/{quote(schedule_id, safe='')}/runs/{quote(run_at, safe='')}"
        )

    def delete(self, schedule_id: str) -> None:
        """Delete a schedule. Idempotent. Sandboxes a past fire created are
        unaffected — killing those is what the webhook's ``sandboxId`` is for."""
        self._client.request(f"/api/v1/schedules/{schedule_id}", method="DELETE", expect_empty=True)
