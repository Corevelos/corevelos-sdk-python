"""Unit tests for Sandbox/AsyncSandbox direct SSH-over-WebSocket access methods."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from typing import Any

import pytest

from corevelos import (
    AsyncCorevelosClient,
    AsyncSandbox,
    CorevelosApiError,
    CorevelosClient,
    CorevelosContractError,
    Sandbox,
)

_NOW = "2026-12-26T00:00:00.000Z"
_PUBLIC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKey user@example.test"
_PRIVATE_KEY_PEM = (
    "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    "ZmFrZS10ZXN0LWtleS1tYXRlcmlhbA==\n"
    "-----END OPENSSH PRIVATE KEY-----\n"
)
_HOST = "8081-sbx-1.ssh.corevelos.test"
_USERNAME = "corevelos"
_HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestHostKey"
_PROXY_COMMAND = "corevelos sandbox ssh-proxy sbx/1"
_SSH_ACCESS = {
    "domain": "ssh.corevelos.test",
    "wsPort": 8081,
    "publicPort": 443,
    "username": _USERNAME,
    "proxyCommand": _PROXY_COMMAND,
}
_AUDIT: dict[str, Any] = {
    "sandboxId": "sbx/1",
    "username": _USERNAME,
    "activeSessions": 2,
    "accepted": 3,
    "failed": 6,
    "logAvailable": True,
    "recent": [
        {
            "event": "accepted",
            "user": _USERNAME,
            "fingerprint": "SHA256:testfingerprint",
            "source": "127.0.0.1",
            "reason": "publickey",
        },
        {
            "event": "failed",
            "user": "root",
            "fingerprint": None,
            "source": "127.0.0.1",
            "reason": "invalid-user-publickey",
        },
    ],
    "alert": {"threshold": 5, "triggered": True},
    "checkedAt": _NOW,
}


def _record(label: Any, ttl_seconds: Any, *, key: bool = False) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": "sshkey_1" if key else "sshtok_1",
        "sandboxId": "sbx/1",
        "label": label,
        "createdAt": _NOW,
        "expiresAt": _NOW if ttl_seconds is not None else None,
        "revokedAt": None,
        "lastUsedAt": None,
        "active": True,
    }
    if key:
        record["fingerprint"] = "SHA256:testfingerprint"
    return record


def _start_ssh_mock_server(
    *,
    audit_error: tuple[int, dict[str, Any]] | None = None,
    audit_payload: dict[str, Any] | None = None,
    grant_username: str = _USERNAME,
    include_host_key: bool = True,
):
    recorded: list[tuple[str, str, dict[str, Any] | None]] = []
    grant_fields: dict[str, Any] = {
        "host": _HOST,
        "port": 443,
        "username": grant_username,
    }
    if include_host_key:
        grant_fields["hostKey"] = _HOST_KEY

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _record(self) -> dict[str, Any] | None:
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else None
            recorded.append((self.command, self.path, body))
            return body

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _handle(self) -> None:
            body = self._record()
            path = self.path
            method = self.command

            if path.endswith("/ssh-tokens") and method == "POST":
                label = body.get("label") if body else None
                ttl_seconds = body.get("ttlSeconds") if body else None
                self._send_json(
                    201,
                    {
                        "record": _record(label, ttl_seconds),
                        "privateKey": _PRIVATE_KEY_PEM,
                        **grant_fields,
                        "proxyCommand": _PROXY_COMMAND,
                        "command": "corevelos sandbox ssh sbx/1",
                    },
                )
            elif path.endswith("/ssh-tokens") and method == "GET":
                self._send_json(
                    200,
                    {
                        "items": [
                            {
                                **_record("laptop", _NOW),
                                "lastUsedAt": _NOW,
                            }
                        ],
                        "sshAccess": _SSH_ACCESS,
                    },
                )
            elif "/ssh-tokens/" in path and method == "DELETE":
                self._send_json(200, {"revoked": True})
            elif path.endswith("/ssh-tokens") and method == "DELETE":
                self._send_json(200, {"revoked": 3})
            elif path.endswith("/ssh-keys") and method == "POST":
                label = body.get("label") if body else None
                ttl_seconds = body.get("ttlSeconds") if body else None
                self._send_json(
                    201,
                    {
                        "record": _record(label, ttl_seconds, key=True),
                        **grant_fields,
                        "proxyCommand": _PROXY_COMMAND,
                        "command": (
                            "ssh -i ~/.ssh/id_ed25519 -o "
                            f"ProxyCommand='{_PROXY_COMMAND}' {grant_username}@sbx/1"
                        ),
                    },
                )
            elif path.endswith("/ssh-keys") and method == "GET":
                self._send_json(
                    200,
                    {
                        "items": [
                            {
                                **_record("ci", None, key=True),
                                "lastUsedAt": _NOW,
                            }
                        ],
                        "sshAccess": _SSH_ACCESS,
                    },
                )
            elif "/ssh-keys/" in path and method == "DELETE":
                self._send_json(200, {"revoked": True})
            elif path.endswith("/ssh-keys") and method == "DELETE":
                self._send_json(200, {"revoked": 2})
            elif path.endswith("/ssh-audit") and method == "GET":
                if audit_error is not None:
                    self._send_json(audit_error[0], audit_error[1])
                elif audit_payload is not None:
                    self._send_json(200, audit_payload)
                else:
                    self._send_json(200, _AUDIT)
            else:
                self.send_response(404)
                self.end_headers()

        do_GET = _handle
        do_POST = _handle
        do_DELETE = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, recorded


def test_sync_sandbox_ssh_tokens_and_keys() -> None:
    server, thread, recorded = _start_ssh_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            minted = sandbox.create_ssh_token()
            assert minted["privateKey"] == _PRIVATE_KEY_PEM
            assert "token" not in minted
            assert minted["record"]["id"] == "sshtok_1"
            assert minted["record"]["active"] is True
            assert minted["host"] == _HOST
            assert minted["port"] == 443
            assert minted["username"] == _USERNAME
            assert minted["hostKey"] == _HOST_KEY
            assert minted["proxyCommand"] == _PROXY_COMMAND
            assert minted["command"] == "corevelos sandbox ssh sbx/1"
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-tokens",
                {"ttlSeconds": 3600},
            )

            sandbox.create_ssh_token(label="laptop", ttl_seconds=120)
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-tokens",
                {"label": "laptop", "ttlSeconds": 120},
            )

            listed = sandbox.list_ssh_tokens()
            assert listed["items"][0]["id"] == "sshtok_1"
            assert listed["sshAccess"] == _SSH_ACCESS
            assert recorded[-1] == ("GET", f"{base_path}/ssh-tokens", None)

            assert sandbox.revoke_ssh_token("tok/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens/tok%2F1", None)

            assert sandbox.revoke_all_ssh_tokens() == {"revoked": 3}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens", None)

            key = sandbox.create_ssh_key(_PUBLIC_KEY)
            assert key["record"]["fingerprint"] == "SHA256:testfingerprint"
            assert key["port"] == 443
            assert key["username"] == _USERNAME
            assert key["host"] == _HOST
            assert key["hostKey"] == _HOST_KEY
            assert key["proxyCommand"] == _PROXY_COMMAND
            assert key["command"].startswith("ssh -i ")
            assert f"ProxyCommand='{_PROXY_COMMAND}'" in key["command"]
            assert f"{_USERNAME}@sbx/1" in key["command"]
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-keys",
                {"publicKey": _PUBLIC_KEY},
            )

            sandbox.create_ssh_key(_PUBLIC_KEY, label="ci", ttl_seconds=600)
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-keys",
                {"publicKey": _PUBLIC_KEY, "label": "ci", "ttlSeconds": 600},
            )

            keys = sandbox.list_ssh_keys()
            assert keys["items"][0]["fingerprint"] == "SHA256:testfingerprint"
            assert keys["sshAccess"] == _SSH_ACCESS
            assert recorded[-1] == ("GET", f"{base_path}/ssh-keys", None)

            assert sandbox.revoke_ssh_key("key/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-keys/key%2F1", None)

            assert sandbox.revoke_all_ssh_keys() == {"revoked": 2}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-keys", None)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_async_sandbox_ssh_tokens_and_keys() -> None:
    server, thread, recorded = _start_ssh_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"

    async def run() -> None:
        async with AsyncCorevelosClient(base_url, "cv_test_token") as client:
            sandbox = AsyncSandbox("sbx/1", client)

            minted = await sandbox.create_ssh_token()
            assert minted["privateKey"] == _PRIVATE_KEY_PEM
            assert "token" not in minted
            assert minted["record"]["active"] is True
            assert minted["username"] == _USERNAME
            assert minted["hostKey"] == _HOST_KEY
            assert minted["proxyCommand"] == _PROXY_COMMAND
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-tokens",
                {"ttlSeconds": 3600},
            )

            await sandbox.create_ssh_token(label="laptop", ttl_seconds=120)
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-tokens",
                {"label": "laptop", "ttlSeconds": 120},
            )

            listed = await sandbox.list_ssh_tokens()
            assert listed["items"][0]["id"] == "sshtok_1"
            assert listed["sshAccess"] == _SSH_ACCESS
            assert recorded[-1] == ("GET", f"{base_path}/ssh-tokens", None)

            assert await sandbox.revoke_ssh_token("tok/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens/tok%2F1", None)

            assert await sandbox.revoke_all_ssh_tokens() == {"revoked": 3}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens", None)

            key = await sandbox.create_ssh_key(_PUBLIC_KEY)
            assert key["record"]["fingerprint"] == "SHA256:testfingerprint"
            assert key["username"] == _USERNAME
            assert key["hostKey"] == _HOST_KEY
            assert key["proxyCommand"] == _PROXY_COMMAND
            assert key["command"].startswith("ssh -i ")
            assert f"{_USERNAME}@sbx/1" in key["command"]
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-keys",
                {"publicKey": _PUBLIC_KEY},
            )

            await sandbox.create_ssh_key(_PUBLIC_KEY, label="ci", ttl_seconds=600)
            assert recorded[-1] == (
                "POST",
                f"{base_path}/ssh-keys",
                {"publicKey": _PUBLIC_KEY, "label": "ci", "ttlSeconds": 600},
            )

            keys = await sandbox.list_ssh_keys()
            assert keys["items"][0]["fingerprint"] == "SHA256:testfingerprint"
            assert keys["sshAccess"] == _SSH_ACCESS
            assert recorded[-1] == ("GET", f"{base_path}/ssh-keys", None)

            assert await sandbox.revoke_ssh_key("key/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-keys/key%2F1", None)

            assert await sandbox.revoke_all_ssh_keys() == {"revoked": 2}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-keys", None)

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_ssh_responses_require_direct_wss_contract_fields() -> None:
    """Legacy token-as-username response shapes fail the direct-WSS fields."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _handle(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            if length:
                self.rfile.read(length)
            if self.command == "POST" and self.path.endswith("/ssh-tokens"):
                payload: dict[str, Any] = {
                    "record": _record("laptop", 3600),
                    "token": "cvssh_legacy",
                    "host": "ssh.corevelos.test",
                    "port": 2222,
                    "username": "cvssh_legacy",
                    "command": "ssh -p 2222 cvssh_legacy@ssh.corevelos.test",
                }
            elif self.command == "POST" and self.path.endswith("/ssh-keys"):
                payload = {
                    "record": _record("laptop", None, key=True),
                    "host": "ssh.corevelos.test",
                    "port": 2222,
                    "username": "sbx/1",
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(payload).encode()
            self.send_response(201)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = _handle
        do_POST = _handle
        do_DELETE = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with CorevelosClient(f"http://127.0.0.1:{server.server_port}", "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)
            with pytest.raises(CorevelosContractError) as token_error:
                sandbox.create_ssh_token()
            assert "privateKey" in token_error.value.missing
            assert "proxyCommand" in token_error.value.missing

            with pytest.raises(CorevelosContractError) as key_error:
                sandbox.create_ssh_key(_PUBLIC_KEY)
            assert "proxyCommand" in key_error.value.missing
            assert "command" in key_error.value.missing
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_sync_sandbox_ssh_grant_without_host_key_uses_root_username() -> None:
    """Older APIs/templates may omit hostKey; OSS root mode reports username 'root'."""
    server, thread, recorded = _start_ssh_mock_server(
        grant_username="root",
        include_host_key=False,
    )
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            minted = sandbox.create_ssh_token()
            assert minted["username"] == "root"
            assert "hostKey" not in minted
            assert minted["proxyCommand"] == _PROXY_COMMAND
            assert recorded[-1][0:2] == ("POST", f"{base_path}/ssh-tokens")

            key = sandbox.create_ssh_key(_PUBLIC_KEY)
            assert key["username"] == "root"
            assert "hostKey" not in key
            assert "root@sbx/1" in key["command"]
            assert recorded[-1][0:2] == ("POST", f"{base_path}/ssh-keys")
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_sync_sandbox_ssh_audit() -> None:
    server, thread, recorded = _start_ssh_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            audit = sandbox.get_ssh_audit()
            assert audit == _AUDIT
            assert audit["activeSessions"] == 2
            assert audit["accepted"] == 3
            assert audit["failed"] == 6
            assert audit["logAvailable"] is True
            assert audit["recent"][0]["event"] == "accepted"
            assert audit["recent"][1]["event"] == "failed"
            assert audit["alert"] == {"threshold": 5, "triggered": True}
            assert audit["checkedAt"] == _NOW
            assert recorded[-1] == ("GET", f"{base_path}/ssh-audit", None)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_sync_sandbox_ssh_audit_error_propagation() -> None:
    server, thread, recorded = _start_ssh_mock_server(
        audit_error=(
            409,
            {
                "error": {
                    "code": "sandbox_paused",
                    "message": "Resume the sandbox before reading its SSH audit.",
                }
            },
        )
    )
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            with pytest.raises(CorevelosApiError) as paused:
                sandbox.get_ssh_audit()
            assert paused.value.status == 409
            assert paused.value.code == "sandbox_paused"
            assert recorded[-1] == ("GET", f"{base_path}/ssh-audit", None)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_async_sandbox_ssh_audit() -> None:
    server, thread, recorded = _start_ssh_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"

    async def run() -> None:
        async with AsyncCorevelosClient(base_url, "cv_test_token") as client:
            sandbox = AsyncSandbox("sbx/1", client)

            audit = await sandbox.get_ssh_audit()
            assert audit == _AUDIT
            assert audit["alert"] == {"threshold": 5, "triggered": True}
            assert audit["recent"][1] == {
                "event": "failed",
                "user": "root",
                "fingerprint": None,
                "source": "127.0.0.1",
                "reason": "invalid-user-publickey",
            }
            assert recorded[-1] == ("GET", f"{base_path}/ssh-audit", None)

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_async_sandbox_ssh_audit_error_propagation() -> None:
    server, thread, recorded = _start_ssh_mock_server(
        audit_error=(
            409,
            {
                "error": {
                    "code": "sandbox_paused",
                    "message": "Resume the sandbox before reading its SSH audit.",
                }
            },
        )
    )
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"

    async def run() -> None:
        async with AsyncCorevelosClient(base_url, "cv_test_token") as client:
            sandbox = AsyncSandbox("sbx/1", client)

            with pytest.raises(CorevelosApiError) as paused:
                await sandbox.get_ssh_audit()
            assert paused.value.status == 409
            assert paused.value.code == "sandbox_paused"
            assert recorded[-1] == ("GET", f"{base_path}/ssh-audit", None)

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_ssh_audit_requires_documented_fields() -> None:
    server, thread, recorded = _start_ssh_mock_server(
        audit_payload={"sandboxId": "sbx/1", "username": _USERNAME}
    )
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            with pytest.raises(CorevelosContractError) as drift:
                sandbox.get_ssh_audit()
            assert "alert" in drift.value.missing
            assert "checkedAt" in drift.value.missing
            assert "recent" in drift.value.missing
            assert recorded[-1] == ("GET", f"{base_path}/ssh-audit", None)
    finally:
        server.shutdown()
        thread.join(timeout=5)
