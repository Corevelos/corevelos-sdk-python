"""Unit tests for v1.5.0 Hosting, GitHub deploy, PR previews, and AI Gateway methods."""
from __future__ import annotations

from typing import Any

from corevelos.hosting import Hosting
from corevelos.sandbox import Sandbox


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        query: dict[str, Any] | None = None,
        body: Any = None,
        required: tuple[str, ...] = (),
        expect_empty: bool = False,
    ) -> Any:
        self.calls.append({"path": path, "method": method, "query": query, "body": body})
        if path.endswith("/binding") and method == "PUT":
            return {"gateway": "wss://connect.corevelos.test", "serviceId": "svc_1", "token": "tok_1", "port": 3000}
        if path.endswith("/client") and method == "POST":
            return {"gateway": "wss://connect.corevelos.test", "serviceId": "svc_1", "token": "tok_2", "port": 3000}
        if path.endswith("/dns-connect"):
            return {"url": "https://dns.example.test/connect"}
        if path == "/api/v1/hosting/github/connect":
            return {"url": "https://github.com/apps/corevelos/installations/new?state=gh_abc"}
        if path == "/api/v1/hosting/github/port-suggestion":
            return {"kind": "expose", "port": 4000, "detection": {"builder": "dockerfile", "envKeys": ["API_KEY"]}}
        if path == "/api/v1/hosting/services/svc_parent":
            return {"id": "svc_parent", "projectId": "proj_1", "name": "api", "mode": "https"}
        if path == "/api/v1/hosting/services":
            return {
                "services": [
                    {"id": "svc_parent", "projectId": "proj_1", "name": "api", "mode": "https", "previewOfServiceId": None},
                    {"id": "svc_pr_12", "projectId": "proj_1", "name": "api-pr-12", "mode": "https", "previewOfServiceId": "svc_parent", "pullRequestNumber": 12},
                    {"id": "svc_pr_3", "projectId": "proj_1", "name": "api-pr-3", "mode": "https", "previewOfServiceId": "svc_parent", "pullRequestNumber": 3},
                ]
            }
        if path.endswith("/ai-gateway") and method == "GET":
            return {"mode": "byok", "enabled": False}
        if path.endswith("/ai-gateway") and method == "POST":
            return {"mode": "auto", "enabled": True}
        return None


def test_suggest_github_port_wraps_source_and_defaults_ref() -> None:
    fake = _FakeClient()
    hosting = Hosting(fake)  # type: ignore[arg-type]
    res = hosting.suggest_github_port(
        project_id="proj_1",
        repository="acme-org/private-api",
        directory="apps/api",
        builder="auto",
        dockerfile="apps/api/Dockerfile",
        installation_id=4201,
        command=["node", "dist/server.js"],
    )
    assert res["port"] == 4000
    assert fake.calls[0]["body"] == {
        "projectId": "proj_1",
        "source": {
            "kind": "github",
            "repository": "acme-org/private-api",
            "ref": "main",
            "directory": "apps/api",
            "builder": "auto",
            "dockerfile": "apps/api/Dockerfile",
            "installationId": 4201,
        },
        "command": ["node", "dist/server.js"],
    }


def test_hosting_previews_binding_client_dns_and_github_methods() -> None:
    fake = _FakeClient()
    hosting = Hosting(fake)  # type: ignore[arg-type]
    previews = hosting.previews("svc_parent")
    assert [item["pullRequestNumber"] for item in previews["previews"]] == [3, 12]
    assert hosting.bind("svc_1", "sbx_1", start_connector=False, initial=True)["port"] == 3000
    hosting.unbind("svc_1")
    assert hosting.create_client("svc_1")["token"] == "tok_2"
    hosting.revoke_client("svc_1")
    assert hosting.dns_connect("svc_1", "app.example.com")["url"] == "https://dns.example.test/connect"
    assert hosting.github_connect(project_id="proj_1")["url"].startswith("https://github.com/")
    hosting.disconnect_github_installation(4201)


def test_sandbox_ai_gateway_methods() -> None:
    fake = _FakeClient()
    sb = Sandbox("sbx_1", fake)  # type: ignore[arg-type]
    assert sb.get_ai_gateway()["mode"] == "byok"
    assert sb.set_ai_gateway(enabled=True, model="gpt-4o", ttl_seconds=600)["enabled"] is True
    assert fake.calls[-1]["body"] == {"enabled": True, "model": "gpt-4o", "ttlSeconds": 600}
