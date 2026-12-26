"""Unit tests for Sandbox/AsyncSandbox live CPU/memory resize methods."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from typing import Any
from urllib.parse import unquote

import pytest

from corevelos import (
    AsyncCorevelosClient,
    AsyncSandbox,
    CorevelosApiError,
    CorevelosClient,
    CorevelosContractError,
    Sandbox,
)


def _start_resize_mock_server():
    recorded: list[tuple[str, str, dict[str, Any] | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else None
            recorded.append((self.command, self.path, body))
            suffix = "/resize"
            if not self.path.endswith(suffix):
                self._send_json(
                    404,
                    {"error": {"code": "not_found", "message": "Route not found."}},
                )
                return
            segment = self.path[len("/api/v1/sandboxes/") : -len(suffix)]
            sandbox_id = unquote(segment)
            if sandbox_id == "sbx-invalid":
                self._send_json(
                    400,
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Requested CPU exceeds the template ceiling.",
                        }
                    },
                )
            elif sandbox_id == "sbx-missing":
                self._send_json(
                    404,
                    {
                        "error": {
                            "code": "sandbox_not_found",
                            "message": "Sandbox not found.",
                        }
                    },
                )
            elif sandbox_id == "sbx-paused":
                self._send_json(
                    409,
                    {
                        "error": {
                            "code": "sandbox_paused",
                            "message": "Sandbox is paused and cannot be resized.",
                        }
                    },
                )
            elif sandbox_id == "sbx-unsupported":
                self._send_json(
                    503,
                    {
                        "error": {
                            "code": "resize_unsupported",
                            "message": "Runtime does not support live resize.",
                        }
                    },
                )
            elif sandbox_id == "sbx-drift":
                self._send_json(200, {"sandboxId": "sbx-drift", "cpuCount": 4})
            else:
                payload = body or {}
                cpu = payload.get("cpu")
                memory = payload.get("memory")
                self._send_json(
                    200,
                    {
                        "sandboxId": sandbox_id,
                        "cpuCount": 2 if cpu is None else cpu // 1000,
                        "memoryMB": 2048 if memory is None else memory,
                    },
                )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, recorded


def test_resize_serializes_targets_and_validates_response() -> None:
    server, thread, recorded = _start_resize_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1/resize"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            sandbox = Sandbox("sbx/1", client)

            full = sandbox.resize(cpu=4000, memory=8192)
            assert full == {"sandboxId": "sbx/1", "cpuCount": 4, "memoryMB": 8192}
            assert recorded[-1] == (
                "POST",
                base_path,
                {"cpu": 4000, "memory": 8192},
            )

            cpu_only = sandbox.resize(cpu=2000)
            assert cpu_only == {
                "sandboxId": "sbx/1",
                "cpuCount": 2,
                "memoryMB": 2048,
            }
            assert recorded[-1] == ("POST", base_path, {"cpu": 2000})

            memory_only = sandbox.resize(memory=16384)
            assert memory_only == {
                "sandboxId": "sbx/1",
                "cpuCount": 2,
                "memoryMB": 16384,
            }
            assert recorded[-1] == ("POST", base_path, {"memory": 16384})

            before = len(recorded)
            with pytest.raises(ValueError, match="at least one"):
                sandbox.resize()
            assert len(recorded) == before

            with pytest.raises(CorevelosApiError) as invalid:
                Sandbox("sbx-invalid", client).resize(cpu=64000)
            assert invalid.value.status == 400
            assert invalid.value.code == "validation_error"

            with pytest.raises(CorevelosApiError) as missing:
                Sandbox("sbx-missing", client).resize(cpu=2000)
            assert missing.value.status == 404
            assert missing.value.code == "sandbox_not_found"

            with pytest.raises(CorevelosApiError) as paused:
                Sandbox("sbx-paused", client).resize(cpu=2000)
            assert paused.value.status == 409
            assert paused.value.code == "sandbox_paused"

            with pytest.raises(CorevelosApiError) as unsupported:
                Sandbox("sbx-unsupported", client).resize(memory=4096)
            assert unsupported.value.status == 503
            assert unsupported.value.code == "resize_unsupported"

            with pytest.raises(CorevelosContractError) as drift:
                Sandbox("sbx-drift", client).resize(cpu=2000)
            assert "memoryMB" in drift.value.missing
            assert drift.value.path.endswith("/sbx-drift/resize")
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_async_resize_serializes_targets_and_propagates_errors() -> None:
    server, thread, recorded = _start_resize_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    base_path = "/api/v1/sandboxes/sbx%2F1/resize"

    async def run() -> None:
        async with AsyncCorevelosClient(base_url, "cv_test_token") as client:
            sandbox = AsyncSandbox("sbx/1", client)

            full = await sandbox.resize(cpu=4000, memory=8192)
            assert full == {"sandboxId": "sbx/1", "cpuCount": 4, "memoryMB": 8192}
            assert recorded[-1] == (
                "POST",
                base_path,
                {"cpu": 4000, "memory": 8192},
            )

            cpu_only = await sandbox.resize(cpu=2000)
            assert cpu_only == {
                "sandboxId": "sbx/1",
                "cpuCount": 2,
                "memoryMB": 2048,
            }
            assert recorded[-1] == ("POST", base_path, {"cpu": 2000})

            memory_only = await sandbox.resize(memory=16384)
            assert memory_only == {
                "sandboxId": "sbx/1",
                "cpuCount": 2,
                "memoryMB": 16384,
            }
            assert recorded[-1] == ("POST", base_path, {"memory": 16384})

            before = len(recorded)
            with pytest.raises(ValueError, match="at least one"):
                await sandbox.resize()
            assert len(recorded) == before

            with pytest.raises(CorevelosApiError) as paused:
                await AsyncSandbox("sbx-paused", client).resize(cpu=2000)
            assert paused.value.status == 409
            assert paused.value.code == "sandbox_paused"

            with pytest.raises(CorevelosApiError) as unsupported:
                await AsyncSandbox("sbx-unsupported", client).resize(memory=4096)
            assert unsupported.value.status == 503
            assert unsupported.value.code == "resize_unsupported"

            with pytest.raises(CorevelosContractError) as drift:
                await AsyncSandbox("sbx-drift", client).resize(cpu=2000)
            assert "memoryMB" in drift.value.missing

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=5)
