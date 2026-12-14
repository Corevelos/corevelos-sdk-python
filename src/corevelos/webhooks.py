"""Webhooks — lifecycle events, delivered to the customer's own endpoints.

Two halves, deliberately in one module. The ``Webhooks`` class manages
registrations through the control plane like every other account module.
``verify_webhook_signature`` runs on the *receiving* side, inside the
customer's own HTTP handler, and so never talks to the API at all — it is
the counterpart of the HMAC the delivery worker computes, shipped in the SDK
because a customer should not have to reimplement their own integrity check
from a doc.

The secret follows the platform's single-delivery rule: ``create`` and
``rotate`` return it exactly once, and no SDK call can ever fetch it again.
If it is lost, rotate.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import time
from typing import Any, Mapping, Optional, Sequence

from ._client import CorevelosClient

#: Every event type the control plane can deliver.
WEBHOOK_EVENT_TYPES: tuple[str, ...] = (
    "sandbox.created",
    "sandbox.paused",
    "sandbox.resumed",
    "sandbox.killed",
    "sandbox.timed_out",
    "snapshot.created",
    "schedule.fired",
    "schedule.failed",
    "database.created",
    "database.paused",
    "database.resumed",
    "database.archived",
    "database.branched",
    "database.backup_completed",
    "database.deleted",
)

#: The header names every delivery carries, spelled once.
WEBHOOK_SIGNATURE_HEADER = "x-corevelos-signature"
WEBHOOK_EVENT_HEADER = "x-corevelos-event"
WEBHOOK_DELIVERY_HEADER = "x-corevelos-delivery"
WEBHOOK_TIMESTAMP_HEADER = "x-corevelos-timestamp"

#: Matches the API's tolerance: five minutes, then a timestamp is stale.
WEBHOOK_SIGNATURE_TOLERANCE_SECONDS = 300


def verify_webhook_signature(
    *,
    secret: str,
    timestamp_seconds: int,
    body: str,
    signature: str,
    tolerance_seconds: int = WEBHOOK_SIGNATURE_TOLERANCE_SECONDS,
) -> bool:
    """Verify a delivery's HMAC signature: ``sha256=<hex>`` over
    ``<timestampSeconds>.<rawBody>``, keyed by the endpoint's secret.

    ``body`` must be the raw request body string — re-serialized JSON will
    not match, because the signature is over the exact bytes sent, not over
    a shape. Verify *before* trusting anything in the payload.
    """
    if not math.isfinite(timestamp_seconds):
        return False

    digest = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp_seconds}.{body}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    expected = f"sha256={digest}"
    if not hmac.compare_digest(signature, expected):
        return False

    age = abs(int(time.time()) - int(timestamp_seconds))
    return age <= tolerance_seconds


class Webhooks:
    """Endpoint registration and delivery history.

    A webhook belongs to the credential's billing subject — the organization
    when there is one — so an org's automation can register with a key minted
    by any member. Deliveries themselves arrive at the registered URL; this
    class is the management and audit surface.
    """

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def create(
        self,
        *,
        url: str,
        events: Sequence[str],
        description: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Register an endpoint. Returns the signing secret — the one and only
        time it is readable. Store it now; a lost secret is recovered by
        ``rotate``."""
        body: dict[str, Any] = {"url": url, "events": list(events)}
        if description is not None:
            body["description"] = description
        if project_id is not None:
            body["projectId"] = project_id
        return self._client.request(
            "/api/v1/webhooks", method="POST", body=body, required=("secret",)
        )

    def list(self) -> dict[str, Any]:
        """Every endpoint this subject registered, newest last. Never secrets."""
        return self._client.request("/api/v1/webhooks")

    def get(self, webhook_id: str) -> dict[str, Any]:
        """One endpoint by id. Another subject's id reads as ``not_found``."""
        return self._client.request(f"/api/v1/webhooks/{webhook_id}")

    def update(
        self,
        webhook_id: str,
        *,
        url: Optional[str] = None,
        events: Optional[Sequence[str]] = None,
        description: Optional[str] = None,
        clear_description: bool = False,
    ) -> dict[str, Any]:
        """Change the URL, the subscription, or the description. Applies to
        future events only — deliveries already queued keep what they were
        queued with.

        An absent keyword leaves that field unchanged. ``description=None``
        also leaves it alone; to *clear* a label, pass
        ``clear_description=True`` — the keyword pair exists so no accidental
        ``None`` ever erases one.
        """
        body: dict[str, Any] = {}
        if url is not None:
            body["url"] = url
        if events is not None:
            body["events"] = list(events)
        if clear_description:
            body["description"] = None
        elif description is not None:
            body["description"] = description
        return self._client.request(
            f"/api/v1/webhooks/{webhook_id}", method="PATCH", body=body
        )

    def rotate(self, webhook_id: str) -> dict[str, Any]:
        """Mint a fresh signing secret. Returned exactly once; the previous
        secret stops signing immediately. Rotation is also the recovery path
        for a lost secret — there is no fetch-it-again call, by design."""
        return self._client.request(
            f"/api/v1/webhooks/{webhook_id}/rotate", method="POST", required=("secret",)
        )

    def delete(self, webhook_id: str) -> None:
        """Delete an endpoint and its delivery history. Idempotent."""
        self._client.request(f"/api/v1/webhooks/{webhook_id}", method="DELETE", expect_empty=True)

    def list_deliveries(
        self,
        webhook_id: str,
        *,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict[str, Any]:
        """Delivery attempts for one endpoint, newest first, cursor-paged."""
        query: dict[str, Any] = {}
        if status is not None:
            query["status"] = status
        if limit is not None:
            query["limit"] = limit
        if cursor is not None:
            query["cursor"] = cursor
        return self._client.request(f"/api/v1/webhooks/{webhook_id}/deliveries", query=query)

    def redeliver(self, webhook_id: str, delivery_id: str) -> dict[str, Any]:
        """Queue a fresh delivery of a past event's exact payload bytes — a
        new delivery id, so the original's attempt history is never rewritten.
        Returns as soon as the delivery is queued, not when it lands."""
        return self._client.request(
            f"/api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
            method="POST",
        )
