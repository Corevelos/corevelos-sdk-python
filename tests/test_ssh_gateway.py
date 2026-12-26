"""Unit tests for the Sandbox/AsyncSandbox SSH gateway credential methods."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from typing import Any

from corevelos import AsyncCorevelosClient, AsyncSandbox, CorevelosClient, Sandbox

_NOW = "2026-12-26T00:00:00.000Z"
_PUBLIC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKey user@example.test"


def _start_ssh_mock_server():
    recorded: list[tuple[str, str, dict[str, Any] | None]] = []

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
                        "record": {
                            "id": "sshtok_1",
                            "sandboxId": "sbx/1",
                            "label": label,
                            "createdAt": _NOW,
                            "expiresAt": _NOW if ttl_seconds is not None else None,
                            "revokedAt": None,
                            "lastUsedAt": None,
                            "active": True,
                        },
                        "token": "cvssh_onetime_secret",
                        "host": "ssh.corevelos.test",
                        "port": 2222,
                        "username": "sbx/1",
                        "command": "ssh -p 2222 sbx/1@ssh.corevelos.test",
                    },
                )
            elif path.endswith("/ssh-tokens") and method == "GET":
                self._send_json(
                    200,
                    {
                        "items": [
                            {
                                "id": "sshtok_1",
                                "sandboxId": "sbx/1",
                                "label": "laptop",
                                "createdAt": _NOW,
                                "expiresAt": _NOW,
                                "revokedAt": None,
                                "lastUsedAt": None,
                                "active": True,
                            }
                        ],
                        "gateway": {"host": "ssh.corevelos.test", "port": 2222},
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
                        "record": {
                            "id": "sshkey_1",
                            "sandboxId": "sbx/1",
                            "label": label,
                            "fingerprint": "SHA256:testfingerprint",
                            "createdAt": _NOW,
                            "expiresAt": _NOW if ttl_seconds is not None else None,
                            "revokedAt": None,
                            "lastUsedAt": None,
                            "active": True,
                        },
                        "host": "ssh.corevelos.test",
                        "port": 2222,
                        "username": "sbx/1",
                    },
                )
            elif path.endswith("/ssh-keys") and method == "GET":
                self._send_json(
                    200,
                    {
                        "items": [
                            {
                                "id": "sshkey_1",
                                "sandboxId": "sbx/1",
                                "label": "ci",
                                "fingerprint": "SHA256:testfingerprint",
                                "createdAt": _NOW,
                                "expiresAt": None,
                                "revokedAt": None,
                                "lastUsedAt": None,
                                "active": True,
                            }
                        ],
                        "gateway": {"host": "ssh.corevelos.test", "port": 2222},
                    },
                )
            elif "/ssh-keys/" in path and method == "DELETE":
                self._send_json(200, {"revoked": True})
            elif path.endswith("/ssh-keys") and method == "DELETE":
                self._send_json(200, {"revoked": 2})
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
            assert minted["token"] == "cvssh_onetime_secret"
            assert minted["token"].startswith("cvssh_")
            assert minted["record"]["id"] == "sshtok_1"
            assert minted["record"]["active"] is True
            assert minted["command"].startswith("ssh ")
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
            assert listed["gateway"] == {"host": "ssh.corevelos.test", "port": 2222}
            assert recorded[-1] == ("GET", f"{base_path}/ssh-tokens", None)

            assert sandbox.revoke_ssh_token("tok/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens/tok%2F1", None)

            assert sandbox.revoke_all_ssh_tokens() == {"revoked": 3}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens", None)

            key = sandbox.create_ssh_key(_PUBLIC_KEY)
            assert key["record"]["fingerprint"] == "SHA256:testfingerprint"
            assert key["port"] == 2222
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
            assert keys["gateway"] == {"host": "ssh.corevelos.test", "port": 2222}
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
            assert minted["token"] == "cvssh_onetime_secret"
            assert minted["record"]["active"] is True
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
            assert listed["gateway"] == {"host": "ssh.corevelos.test", "port": 2222}
            assert recorded[-1] == ("GET", f"{base_path}/ssh-tokens", None)

            assert await sandbox.revoke_ssh_token("tok/1") == {"revoked": True}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens/tok%2F1", None)

            assert await sandbox.revoke_all_ssh_tokens() == {"revoked": 3}
            assert recorded[-1] == ("DELETE", f"{base_path}/ssh-tokens", None)

            key = await sandbox.create_ssh_key(_PUBLIC_KEY)
            assert key["record"]["fingerprint"] == "SHA256:testfingerprint"
            assert key["username"] == "sbx/1"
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
            assert keys["gateway"] == {"host": "ssh.corevelos.test", "port": 2222}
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
