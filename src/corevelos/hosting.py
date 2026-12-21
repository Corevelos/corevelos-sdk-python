"""App Hosting surface (``/api/v1/hosting``).

Covers durable hosted services, releases, compute & root disk (``rootfsSize``)
resizing, OCI tag-to-digest resolution, encrypted environment revisions,
1-click app catalog deploys, custom domains, private registries, and GitHub
repository discovery.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional
from urllib.parse import quote
import uuid

from ._client import CorevelosClient

_SERVICES = "/api/v1/hosting/services"


def _service_path(service_id: str, suffix: str = "") -> str:
    return f"{_SERVICES}/{quote(service_id, safe='')}{suffix}"


def _release_path(service_id: str, release_id: str, suffix: str = "") -> str:
    return f"{_service_path(service_id)}/releases/{quote(release_id, safe='')}{suffix}"


class Hosting:
    """Synchronous App Hosting client."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(self, *, project_id: Optional[str] = None) -> dict[str, Any]:
        query = {} if project_id is None else {"projectId": project_id}
        return self._client.request(_SERVICES, required=("services",), query=query)  # type: ignore[return-value]

    def previews(self, service_id: str) -> dict[str, Any]:
        """List active pull request preview services linked to a parent hosted service."""
        parent = self.get(service_id)
        listing = self.list(project_id=parent["projectId"])
        items = [
            svc
            for svc in listing.get("services", [])
            if svc.get("previewOfServiceId") == parent["id"]
        ]
        items.sort(key=lambda svc: svc.get("pullRequestNumber") or 0)
        return {"parentServiceId": parent["id"], "previews": items}

    def get(self, service_id: str) -> dict[str, Any]:
        return self._client.request(_service_path(service_id), required=("id", "name", "mode"))  # type: ignore[return-value]

    def create(
        self,
        *,
        project_id: str,
        name: str,
        mode: str,
        port: Optional[int] = None,
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        require_new: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"projectId": project_id, "name": name, "mode": mode}
        if port is not None:
            body["port"] = port
        if cpu is not None:
            body["cpu"] = cpu
        if memory is not None:
            body["memory"] = memory
        if rootfs_size is not None:
            body["rootfsSize"] = rootfs_size
        query = {"requireNew": "true"} if require_new else None
        return self._client.request(
            _SERVICES, required=("id", "name", "mode"), method="POST", query=query, body=body
        )  # type: ignore[return-value]

    def delete(self, service_id: str) -> None:
        self._client.request(_service_path(service_id), method="DELETE", expect_empty=True)

    def deploy(
        self,
        service_id: str,
        spec: Mapping[str, Any],
        *,
        request_id: Optional[str] = None,
        auto_deploy: Optional[bool] = None,
        pr_previews: Optional[bool] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "requestId": request_id or str(uuid.uuid4()),
            "spec": dict(spec),
        }
        if auto_deploy is not None:
            body["autoDeploy"] = auto_deploy
        if pr_previews is not None:
            body["prPreviews"] = pr_previews
        return self._client.request(
            _service_path(service_id, "/releases"),
            required=("id", "serviceId", "status"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def resize(
        self,
        service_id: str,
        *,
        cpu: Optional[int],
        memory: Optional[int],
        rootfs_size: Any = ...,
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "requestId": request_id or str(uuid.uuid4()),
            "cpu": cpu,
            "memory": memory,
        }
        if rootfs_size is not ...:
            body["rootfsSize"] = rootfs_size
        return self._client.request(
            _service_path(service_id, "/resize"),
            required=("service",),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def releases(self, service_id: str, *, before: Optional[str] = None) -> dict[str, Any]:
        query = {} if before is None else {"before": before}
        return self._client.request(
            _service_path(service_id, "/releases"), required=("releases",), query=query
        )  # type: ignore[return-value]

    def release(self, service_id: str, release_id: str) -> dict[str, Any]:
        return self._client.request(
            _release_path(service_id, release_id), required=("id", "serviceId", "status")
        )  # type: ignore[return-value]

    def logs(self, service_id: str, release_id: str) -> dict[str, Any]:
        return self._client.request(
            _release_path(service_id, release_id, "/logs"), required=("output",)
        )  # type: ignore[return-value]

    def build_logs(self, service_id: str, release_id: str) -> dict[str, Any]:
        return self._client.request(
            _release_path(service_id, release_id, "/build-logs"), required=("output",)
        )  # type: ignore[return-value]

    def retry_runtime(
        self,
        service_id: str,
        release_id: str,
        *,
        target_port: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"requestId": request_id or str(uuid.uuid4())}
        if target_port is not None:
            body["targetPort"] = target_port
        return self._client.request(
            _release_path(service_id, release_id, "/retry"),
            required=("id", "serviceId", "status"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def rollback(
        self,
        service_id: str,
        release_id: str,
        *,
        request_id: Optional[str] = None,
        use_current_environment: bool = False,
    ) -> dict[str, Any]:
        return self._client.request(
            _release_path(service_id, release_id, "/rollback"),
            required=("id", "serviceId", "status"),
            method="POST",
            body={
                "requestId": request_id or str(uuid.uuid4()),
                "useCurrentEnvironment": use_current_environment,
            },
        )  # type: ignore[return-value]

    def cancel(self, service_id: str, release_id: str) -> dict[str, Any]:
        return self._client.request(
            _release_path(service_id, release_id), required=("id", "status"), method="DELETE"
        )  # type: ignore[return-value]

    def stop(self, service_id: str) -> None:
        self._client.request(_service_path(service_id, "/binding"), method="DELETE", expect_empty=True)

    def bind(
        self,
        service_id: str,
        sandbox_id: str,
        *,
        start_connector: Optional[bool] = None,
        initial: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"sandboxId": sandbox_id}
        if start_connector is not None:
            body["startConnector"] = start_connector
        query = {"initial": "true"} if initial else None
        return self._client.request(
            _service_path(service_id, "/binding"),
            required=("gateway", "serviceId", "token", "port"),
            method="PUT",
            query=query,
            body=body,
        )  # type: ignore[return-value]

    def unbind(self, service_id: str) -> None:
        self.stop(service_id)

    def create_client(self, service_id: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/client"),
            required=("gateway", "serviceId", "token", "port"),
            method="POST",
        )  # type: ignore[return-value]

    def revoke_client(self, service_id: str) -> None:
        self._client.request(_service_path(service_id, "/client"), method="DELETE", expect_empty=True)

    def redeploy(self, service_id: str, *, request_id: Optional[str] = None) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/redeploy"),
            required=("id", "serviceId", "status"),
            method="POST",
            body={"requestId": request_id or str(uuid.uuid4())},
        )  # type: ignore[return-value]

    def environment(self, service_id: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/environment"), required=("entries",)
        )  # type: ignore[return-value]

    def patch_environment(
        self, service_id: str, *, base_revision: Optional[str], changes: list[Mapping[str, Any]]
    ) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/environment"),
            required=("entries",),
            method="PATCH",
            body={"baseRevision": base_revision, "changes": [dict(c) for c in changes]},
        )  # type: ignore[return-value]

    def import_environment(
        self,
        service_id: str,
        *,
        base_revision: Optional[str],
        dotenv: str,
        kind: str = "secret",
    ) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/environment/import"),
            required=("entries",),
            method="POST",
            body={"baseRevision": base_revision, "dotenv": dotenv, "kind": kind},
        )  # type: ignore[return-value]

    def environment_revisions(
        self, service_id: str, *, before: Optional[str] = None
    ) -> dict[str, Any]:
        query = {} if before is None else {"before": before}
        return self._client.request(
            _service_path(service_id, "/environment/revisions"),
            required=("revisions",),
            query=query,
        )  # type: ignore[return-value]

    def revoke_environment(self, service_id: str, revision_id: str) -> None:
        self._client.request(
            _service_path(service_id, f"/environment/revisions/{quote(revision_id, safe='')}"),
            method="DELETE",
            expect_empty=True,
        )

    def revoke_older_environment(self, service_id: str, keep_revision: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/environment/revisions/revoke-older"),
            required=("revoked",),
            method="POST",
            body={"keepRevision": keep_revision},
        )  # type: ignore[return-value]

    def set_source(self, service_id: str, source: Mapping[str, Any]) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, "/source"), method="PUT", body=dict(source)
        )  # type: ignore[return-value]

    def delete_source(self, service_id: str) -> None:
        self._client.request(_service_path(service_id, "/source"), method="DELETE", expect_empty=True)

    def resolve_image(
        self,
        *,
        project_id: str,
        image: str,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Resolve an OCI image tag to a pinned ``@sha256:...`` reference."""
        body: dict[str, Any] = {"projectId": project_id, "image": image}
        if username is not None:
            body["username"] = username
        if password is not None:
            body["password"] = password
        return self._client.request(
            "/api/v1/hosting/images/resolve",
            required=("image", "registry", "repository", "digest", "alreadyPinned"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def inspect_public_github_repo(self, project_id: str, repository: str) -> dict[str, Any]:
        return self._client.request(
            "/api/v1/hosting/github/public-repo",
            required=("repository", "defaultBranch"),
            query={"projectId": project_id, "repository": repository},
        )  # type: ignore[return-value]

    def catalog(self) -> list[dict[str, Any]]:
        return self._client.request("/api/v1/hosting/catalog")  # type: ignore[return-value]

    def deploy_catalog_app(
        self,
        app_id: str,
        *,
        project_id: str,
        name: str,
        admin_password: str,
        admin_username: Optional[str] = None,
        volume_id: Optional[str] = None,
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        request_id: Optional[str] = None,
        model_provider: Optional[str] = None,
        provider_api_key: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "projectId": project_id,
            "name": name,
            "adminPassword": admin_password,
            "requestId": request_id or str(uuid.uuid4()),
        }
        if admin_username is not None:
            body["adminUsername"] = admin_username
        if volume_id is not None:
            body["volumeId"] = volume_id
        if cpu is not None:
            body["cpu"] = cpu
        if memory is not None:
            body["memory"] = memory
        if rootfs_size is not None:
            body["rootfsSize"] = rootfs_size
        if model_provider is not None:
            body["modelProvider"] = model_provider
        if provider_api_key is not None:
            body["providerApiKey"] = provider_api_key
        return self._client.request(
            f"/api/v1/hosting/catalog/{quote(app_id, safe='')}/deploy",
            required=("service", "release"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def registries(self, service_id: str) -> list[dict[str, Any]]:
        return self._client.request(_service_path(service_id, "/registries"))  # type: ignore[return-value]

    def put_registry(
        self, service_id: str, registry: str, *, username: str, password: str
    ) -> None:
        self._client.request(
            _service_path(service_id, f"/registries/{quote(registry, safe='')}"),
            method="PUT",
            body={"username": username, "password": password},
            expect_empty=True,
        )

    def delete_registry(self, service_id: str, registry: str) -> None:
        self._client.request(
            _service_path(service_id, f"/registries/{quote(registry, safe='')}"),
            method="DELETE",
            expect_empty=True,
        )

    def domains(self, service_id: str) -> list[dict[str, Any]]:
        return self._client.request(_service_path(service_id, "/domains"))  # type: ignore[return-value]

    def put_domain(self, service_id: str, hostname: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, f"/domains/{quote(hostname, safe='')}"),
            required=("hostname",),
            method="PUT",
        )  # type: ignore[return-value]

    def check_domain(self, service_id: str, hostname: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, f"/domains/{quote(hostname, safe='')}/check"),
            required=("hostname",),
            method="POST",
        )  # type: ignore[return-value]

    def dns_connect(self, service_id: str, hostname: str) -> dict[str, Any]:
        return self._client.request(
            _service_path(service_id, f"/domains/{quote(hostname, safe='')}/dns-connect"),
            method="POST",
        )  # type: ignore[return-value]

    def delete_domain(self, service_id: str, hostname: str) -> None:
        self._client.request(
            _service_path(service_id, f"/domains/{quote(hostname, safe='')}"),
            method="DELETE",
            expect_empty=True,
        )

    def suggest_github_port(
        self,
        *,
        project_id: str,
        repository: str,
        ref: Optional[str] = None,
        directory: Optional[str] = None,
        builder: Optional[str] = None,
        dockerfile: Optional[str] = None,
        installation_id: Optional[int] = None,
        command: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        source: dict[str, Any] = {
            "kind": "github",
            "repository": repository,
            "ref": ref if ref is not None else "main",
        }
        if directory is not None:
            source["directory"] = directory
        if builder is not None:
            source["builder"] = builder
        if dockerfile is not None:
            source["dockerfile"] = dockerfile
        if installation_id is not None:
            source["installationId"] = installation_id
        body: dict[str, Any] = {"projectId": project_id, "source": source}
        if command is not None:
            body["command"] = command
        return self._client.request(
            "/api/v1/hosting/github/port-suggestion",
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def github_connect(
        self,
        *,
        project_id: Optional[str] = None,
        service_id: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if project_id is not None:
            body["projectId"] = project_id
        if service_id is not None:
            body["serviceId"] = service_id
        return self._client.request(
            "/api/v1/hosting/github/connect",
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def disconnect_github_installation(self, installation_id: int) -> None:
        self._client.request(
            f"/api/v1/hosting/github/installations/{installation_id}",
            method="DELETE",
            expect_empty=True,
        )

    def github_installations(self) -> list[dict[str, Any]]:
        return self._client.request("/api/v1/hosting/github/installations")  # type: ignore[return-value]

    def github_repositories(
        self,
        installation_id: int,
        *,
        page: Optional[int] = None,
        query: Optional[str] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if page is not None:
            params["page"] = page
        if query is not None:
            params["q"] = query
        return self._client.request(
            f"/api/v1/hosting/github/installations/{installation_id}/repositories",
            query=params,
        )  # type: ignore[return-value]

    def github_branches(self, installation_id: int, owner: str, repo: str) -> dict[str, Any]:
        return self._client.request(
            f"/api/v1/hosting/github/installations/{installation_id}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/branches",
        )  # type: ignore[return-value]
