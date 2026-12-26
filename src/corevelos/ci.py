"""CI runners surface (``/api/v1/ci``) — sync.

Covers the Corevelos CI GitHub App overview/installations, job list/detail/log
reads, public-repository safety settings, and the session-only connect/
disconnect/public-update actions. Reads and jobs work with a normal project-
bound ``cv_`` API key; connect/disconnect and public-setting updates require
an interactive workspace owner/administrator session (API keys receive 403).
"""
from __future__ import annotations

from typing import Any, Optional, Sequence, cast
from urllib.parse import quote

from ._client import CorevelosClient

_API = "/api/v1/ci"


def _job_path(job_id: str, suffix: str = "") -> str:
    value = str(job_id).strip()
    if not value:
        raise ValueError("job_id must not be empty")
    return f"{_API}/jobs/{quote(value, safe='')}{suffix}"


class Ci:
    """Synchronous CI runner client (GitHub Actions jobs on microVMs)."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def overview(self) -> dict[str, Any]:
        """Read CI runner setup, installations, public-repo safety, stats and recent jobs."""
        return cast(
            dict[str, Any],
            self._client.request(
                _API,
                required=("configured", "installations", "runner", "publicRepos", "stats"),
            ),
        )

    def list_jobs(
        self,
        *,
        status: Optional[str] = None,
        repository: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict[str, Any]:
        """List CI jobs newest first, optionally filtered by status or repository."""
        query: dict[str, Any] = {}
        if status is not None:
            query["status"] = status
        if repository is not None:
            query["repository"] = repository
        if limit is not None:
            query["limit"] = limit
        if offset is not None:
            query["offset"] = offset
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/jobs",
                required=("jobs", "total"),
                query=query or None,
            ),
        )

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Read one CI job with its event timeline."""
        return cast(
            dict[str, Any],
            self._client.request(_job_path(job_id), required=("jobId", "status")),
        )

    def logs(self, job_id: str) -> dict[str, Any]:
        """Read bounded GitHub logs for a CI job; ``available=False`` carries a reason."""
        return cast(
            dict[str, Any],
            self._client.request(
                _job_path(job_id, "/logs"),
                required=("jobId", "available", "logs"),
            ),
        )

    def get_public_repos(self) -> dict[str, Any]:
        """Read public-repository safety settings and whether this actor may edit them."""
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/public",
                required=("settings", "canManage"),
            ),
        )

    def update_public_repos(
        self,
        *,
        allow_public_repos: Optional[bool] = None,
        allow_anyone_public_repos: Optional[bool] = None,
        public_repo_users: Optional[Sequence[str]] = None,
    ) -> dict[str, Any]:
        """Update public-repository safety settings (interactive owner/admin session only)."""
        body: dict[str, Any] = {}
        if allow_public_repos is not None:
            body["allowPublicRepos"] = allow_public_repos
        if allow_anyone_public_repos is not None:
            body["allowAnyonePublicRepos"] = allow_anyone_public_repos
        if public_repo_users is not None:
            body["publicRepoUsers"] = list(public_repo_users)
        if not body:
            raise ValueError("Provide at least one public-repository setting to update")
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/public",
                required=("settings", "canManage"),
                method="PUT",
                body=body,
            ),
        )

    def connect_github(self) -> dict[str, Any]:
        """Generate the Corevelos CI GitHub App installation URL (session only)."""
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/github/connect",
                required=("url",),
                method="POST",
            ),
        )

    def disconnect_github(self, installation_id: int) -> dict[str, Any]:
        """Disconnect a CI GitHub App installation from this workspace (session only)."""
        if isinstance(installation_id, bool) or not isinstance(installation_id, int) or installation_id < 1:
            raise ValueError("installation_id must be a positive integer")
        return cast(
            dict[str, Any],
            self._client.request(
                f"{_API}/github/installations/{installation_id}",
                required=("disconnected",),
                method="DELETE",
            ),
        )
