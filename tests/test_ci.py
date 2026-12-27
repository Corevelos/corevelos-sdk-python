"""Tests for the Python CI runner client (`Ci`): fake transport, HTTP round trips and 403 session-only errors."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import pytest

import corevelos
from corevelos import Ci, CorevelosApiError, CorevelosClient
from corevelos.ci import _job_path


class _FakeClient:
    def __init__(self, responses: dict[tuple[str, str], Any] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.responses = responses or {}

    def request(
        self,
        path: str,
        required: tuple[str, ...] = (),
        *,
        method: str = "GET",
        query: dict[str, Any] | None = None,
        body: Any = None,
        expect_empty: bool = False,
    ) -> Any:
        self.calls.append(
            {
                "path": path,
                "required": tuple(required),
                "method": method,
                "query": query,
                "body": body,
                "expect_empty": expect_empty,
            }
        )
        return self.responses.get((method, path), {"ok": True})


def test_ci_is_exported() -> None:
    assert "Ci" in corevelos.__all__
    assert corevelos.Ci is Ci


def test_overview_and_public_reads() -> None:
    fake = _FakeClient(
        {
            ("GET", "/api/v1/ci"): {
                "configured": False,
                "installations": [],
                "runner": {"templateReference": "corevelos/ci-base"},
                "publicRepos": {"settings": {}, "canManage": True},
                "stats": {"active": 0},
                "recentJobs": [],
            },
            ("GET", "/api/v1/ci/public"): {
                "settings": {"allowPublicRepos": False, "allowAnyonePublicRepos": False, "publicRepoUsers": []},
                "canManage": True,
            },
        }
    )
    ci = Ci(fake)  # type: ignore[arg-type]

    overview = ci.overview()
    assert overview["configured"] is False
    call = fake.calls[0]
    assert call["method"] == "GET"
    assert call["path"] == "/api/v1/ci"
    assert {"configured", "installations", "runner", "publicRepos", "stats"} <= set(call["required"])

    public = ci.get_public_repos()
    assert public["canManage"] is True
    call = fake.calls[1]
    assert call["method"] == "GET"
    assert call["path"] == "/api/v1/ci/public"
    assert {"settings", "canManage"} <= set(call["required"])


def test_list_jobs_serializes_filters_and_omits_unset() -> None:
    fake = _FakeClient({("GET", "/api/v1/ci/jobs"): {"jobs": [], "total": 0, "limit": 50, "offset": 0}})
    ci = Ci(fake)  # type: ignore[arg-type]

    ci.list_jobs(status="active", repository="acme/app", limit=10, offset=5)
    call = fake.calls[0]
    assert call["method"] == "GET"
    assert call["path"] == "/api/v1/ci/jobs"
    assert call["query"] == {"status": "active", "repository": "acme/app", "limit": 10, "offset": 5}
    assert {"jobs", "total"} <= set(call["required"])

    fake2 = _FakeClient({("GET", "/api/v1/ci/jobs"): {"jobs": [], "total": 0}})
    Ci(fake2).list_jobs()  # type: ignore[arg-type]
    assert fake2.calls[0]["query"] is None

    fake3 = _FakeClient({("GET", "/api/v1/ci/jobs"): {"jobs": [], "total": 0}})
    Ci(fake3).list_jobs(status="refused", limit=1, offset=0)  # type: ignore[arg-type]
    assert fake3.calls[0]["query"] == {"status": "refused", "limit": 1, "offset": 0}


def test_job_and_log_paths_validate_and_encode() -> None:
    fake = _FakeClient(
        {
            ("GET", "/api/v1/ci/jobs/1234567890123456789"): {"jobId": "1234567890123456789", "status": "queued"},
            ("GET", "/api/v1/ci/jobs/42/logs"): {
                "jobId": "42",
                "available": False,
                "logs": "",
                "reason": "logs not available yet",
            },
        }
    )
    ci = Ci(fake)  # type: ignore[arg-type]

    job = ci.get_job("1234567890123456789")
    assert job["status"] == "queued"
    assert fake.calls[0]["path"] == "/api/v1/ci/jobs/1234567890123456789"
    assert {"jobId", "status"} <= set(fake.calls[0]["required"])

    logs = ci.logs("42")
    assert logs["available"] is False
    assert fake.calls[1]["path"] == "/api/v1/ci/jobs/42/logs"
    assert {"jobId", "available", "logs"} <= set(fake.calls[1]["required"])

    assert _job_path("a/b c") == "/api/v1/ci/jobs/a%2Fb%20c"
    with pytest.raises(ValueError):
        ci.get_job("")
    with pytest.raises(ValueError):
        ci.logs("   ")


def test_update_public_repos_body_and_validation() -> None:
    fake = _FakeClient(
        {("PUT", "/api/v1/ci/public"): {"settings": {"allowPublicRepos": True}, "canManage": True}}
    )
    ci = Ci(fake)  # type: ignore[arg-type]

    res = ci.update_public_repos(
        allow_public_repos=True,
        allow_anyone_public_repos=False,
        public_repo_users=("octocat", "hubot"),
    )
    assert res["canManage"] is True
    call = fake.calls[0]
    assert call["method"] == "PUT"
    assert call["path"] == "/api/v1/ci/public"
    assert call["body"] == {
        "allowPublicRepos": True,
        "allowAnyonePublicRepos": False,
        "publicRepoUsers": ["octocat", "hubot"],
    }
    assert {"settings", "canManage"} <= set(call["required"])

    with pytest.raises(ValueError, match="at least one"):
        ci.update_public_repos()
    assert len(fake.calls) == 1

    fake2 = _FakeClient({("PUT", "/api/v1/ci/public"): {"ok": True}})
    Ci(fake2).update_public_repos(public_repo_users=[])  # type: ignore[arg-type]
    assert fake2.calls[0]["body"] == {"publicRepoUsers": []}


def test_connect_and_disconnect_validate_installation_id() -> None:
    fake = _FakeClient(
        {
            ("POST", "/api/v1/ci/github/connect"): {"url": "https://github.com/apps/corevelos-ci/installations/new"},
            ("DELETE", "/api/v1/ci/github/installations/4201"): {"disconnected": True},
        }
    )
    ci = Ci(fake)  # type: ignore[arg-type]

    connected = ci.connect_github()
    assert connected["url"].endswith("/installations/new")
    call = fake.calls[0]
    assert call["method"] == "POST"
    assert call["path"] == "/api/v1/ci/github/connect"
    assert call["body"] is None
    assert "url" in call["required"]

    disconnected = ci.disconnect_github(4201)
    assert disconnected["disconnected"] is True
    call = fake.calls[1]
    assert call["method"] == "DELETE"
    assert call["path"] == "/api/v1/ci/github/installations/4201"
    assert "disconnected" in call["required"]

    for invalid in (0, -1, True, "4201", 1.5):
        with pytest.raises(ValueError, match="positive integer"):
            ci.disconnect_github(invalid)  # type: ignore[arg-type]
    assert len(fake.calls) == 2


def test_ci_http_round_trips_and_session_only_403() -> None:
    recorded: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _handle(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else None
            recorded.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "body": body,
                    "x_client": self.headers.get("x-corevelos-client"),
                    "user_agent": self.headers.get("user-agent"),
                }
            )
            path = self.path.split("?", 1)[0]
            method = self.command
            if path == "/api/v1/ci" and method == "GET":
                self._send(
                    200,
                    {
                        "configured": False,
                        "githubAppSlug": None,
                        "installations": [],
                        "runner": {"templateReference": "corevelos/ci-base"},
                        "publicRepos": {"settings": {"allowPublicRepos": False, "allowAnyonePublicRepos": False, "publicRepoUsers": []}, "canManage": False},
                        "canManage": False,
                        "stats": {"active": 0},
                        "recentJobs": [],
                    },
                )
            elif path == "/api/v1/ci/jobs" and method == "GET":
                self._send(200, {"jobs": [], "total": 0, "limit": 5, "offset": 2})
            elif path == "/api/v1/ci/jobs/42" and method == "GET":
                self._send(200, {"jobId": "42", "status": "queued", "events": []})
            elif path == "/api/v1/ci/jobs/42/logs" and method == "GET":
                self._send(200, {"jobId": "42", "available": False, "logs": "", "reason": "Logs are available after the job completes."})
            elif path == "/api/v1/ci/public" and method == "GET":
                self._send(200, {"settings": {"allowPublicRepos": False, "allowAnyonePublicRepos": False, "publicRepoUsers": []}, "canManage": False})
            elif path == "/api/v1/ci/public" and method == "PUT":
                if self.headers.get("authorization") == "Bearer cv_test_key":
                    self._send(403, {"error": {"code": "forbidden", "message": "Session required"}})
                else:
                    self._send(200, {"settings": {"allowPublicRepos": False, "allowAnyonePublicRepos": False, "publicRepoUsers": ["octocat"]}, "canManage": True})
            elif path == "/api/v1/ci/github/connect" and method == "POST":
                self._send(403, {"error": {"code": "forbidden", "message": "Sign in with a browser session"}})
            elif path == "/api/v1/ci/github/installations/4201" and method == "DELETE":
                self._send(200, {"disconnected": True})
            else:
                self._send(404, {"error": {"code": "not_found", "message": "not found"}})

        do_GET = do_PUT = do_POST = do_DELETE = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with CorevelosClient(base, "cv_test_key") as client:
            ci = Ci(client)
            assert ci.overview()["configured"] is False
            assert ci.list_jobs(status="active", repository="acme/app", limit=5, offset=2)["total"] == 0
            assert ci.get_job("42")["status"] == "queued"
            assert ci.logs("42")["available"] is False
            assert ci.get_public_repos()["canManage"] is False

            with pytest.raises(CorevelosApiError) as public_err:
                ci.update_public_repos(allow_public_repos=True)
            assert public_err.value.status == 403
            assert public_err.value.code == "forbidden"

            with pytest.raises(CorevelosApiError) as connect_err:
                ci.connect_github()
            assert connect_err.value.status == 403
            assert connect_err.value.code == "forbidden"

            assert ci.disconnect_github(4201)["disconnected"] is True
    finally:
        server.shutdown()
        thread.join(timeout=5)

    assert recorded
    assert all(r["x_client"] == "corevelos-sdk-py/1.10.0" for r in recorded)
    assert all(r["user_agent"] == "corevelos-sdk-py/1.10.0" for r in recorded)
    jobs_call = next(r for r in recorded if r["method"] == "GET" and r["path"].startswith("/api/v1/ci/jobs?"))
    assert "status=active" in jobs_call["path"]
    assert "repository=acme%2Fapp" in jobs_call["path"]
    assert "limit=5" in jobs_call["path"]
    assert "offset=2" in jobs_call["path"]
    put_call = next(r for r in recorded if r["method"] == "PUT")
    assert put_call["path"] == "/api/v1/ci/public"
    assert put_call["body"] == {"allowPublicRepos": True}
    delete_call = next(r for r in recorded if r["method"] == "DELETE")
    assert delete_call["path"] == "/api/v1/ci/github/installations/4201"
