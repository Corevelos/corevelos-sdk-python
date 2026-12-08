import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

from corevelos import (
    AsyncCorevelosClient,
    AsyncSandbox,
    CorevelosApiError,
    CorevelosClient,
    Sandbox,
    Tenants,
)


def _start_mock_server():
    state = {"create_calls": 0, "idempotency_keys": [], "bytes": {}}
    now = "2026-12-08T00:00:00.000Z"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _json_body(self):
            length = int(self.headers.get("content-length") or 0)
            return json.loads(self.rfile.read(length).decode()) if length else {}

        def _send_json(self, status, payload, extra_headers=None):
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            if self.path == "/api/v1/sandboxes":
                body = self._json_body()
                state["create_calls"] += 1
                state["idempotency_keys"].append(self.headers.get("idempotency-key"))
                if state["create_calls"] == 1:
                    self._send_json(
                        429,
                        {"error": {"code": "rate_limited", "message": "Try again"}},
                        {"Retry-After": "0"},
                    )
                    return
                self._send_json(
                    201,
                    {
                        "sandboxId": f"sbx_{state['create_calls']}",
                        "template": "default",
                        "state": "running",
                        "metadata": body.get("metadata", {}),
                        "startedAt": now,
                        "exposure": body.get("exposure", "restricted"),
                        "domain": "sbx.example.test",
                    },
                )
            elif self.path == "/api/v1/sandboxes/bulk-kill":
                self._send_json(
                    200,
                    {
                        "matched": 2,
                        "killed": 2,
                        "sandboxIds": ["sbx_2", "sbx_3"],
                        "failed": [],
                        "dryRun": False,
                    },
                )
            elif self.path.endswith("/commands"):
                self._send_json(200, {"stdout": "ok\n", "stderr": "", "exitCode": 0, "durationMs": 5})
            elif self.path.endswith("/preview-token"):
                self._send_json(
                    201,
                    {
                        "sandboxId": "sbx_2",
                        "port": 3000,
                        "token": "cvp_tok",
                        "url": "https://api.corevelos.com/api/v1/preview/sbx_2/3000/?cv_token=cvp_tok",
                        "expiresAt": now,
                        "exposure": "restricted",
                    },
                )
            elif self.path.endswith("/tokens"):
                self._send_json(
                    201,
                    {
                        "sandboxId": "sbx_2",
                        "token": "cvs_tok",
                        "scopes": ["files", "ports"],
                        "allowedPorts": [3000],
                        "expiresAt": now,
                    },
                )
            elif "/files/upload" in self.path:
                length = int(self.headers.get("content-length") or 0)
                state["bytes"]["last"] = self.rfile.read(length)
                self.send_response(204)
                self.end_headers()
            elif self.path == "/redirect":
                self.send_response(307)
                self.send_header("Location", "/never-follow")
                self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()

        def do_PUT(self):
            if self.path == "/api/v1/projects/proj_1/tenants/usr_42/quota":
                self._send_json(
                    200,
                    {
                        "projectId": "proj_1",
                        "tenantId": "usr_42",
                        "maxRunningSandboxes": 2,
                        "maxPausedSandboxes": 5,
                        "spendCapMicros": 5000000,
                        "status": "active",
                        "pausedReason": None,
                        "createdAt": now,
                        "updatedAt": now,
                    },
                )
            else:
                self.send_response(404)
                self.end_headers()

        def do_GET(self):
            if self.path == "/api/v1/sandboxes/summary":
                self._send_json(
                    200,
                    {
                        "observedAt": now,
                        "running": 2,
                        "paused": 0,
                        "pausing": 0,
                        "maxActiveMachines": 50,
                        "allocatedCpuMilli": 4000,
                        "allocatedMemoryMib": 4096,
                        "burnRateMicrosPerHour": 120000,
                    },
                )
            elif self.path.startswith("/api/v1/sandboxes/groups"):
                self._send_json(
                    200,
                    {
                        "groupBy": "run_id",
                        "observedAt": now,
                        "availableKeys": ["run_id"],
                        "groups": [{"groupKey": "run_id", "groupValue": "eval-1", "total": 2, "running": 2}],
                        "totalSandboxes": 2,
                    },
                )
            elif "/files/download" in self.path:
                raw = state["bytes"].get("last", b"")
                self.send_response(200)
                self.send_header("content-type", "application/octet-stream")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif "/files/watch" in self.path:
                payload = (
                    f"data: {json.dumps({'type': 'ready', 'path': '/workspace', 'timestamp': now})}\n\n"
                    f"data: {json.dumps({'type': 'change', 'event': 'write', 'path': '/workspace/a.py', 'timestamp': now})}\n\n"
                ).encode()
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path == "/api/v1/projects/proj_1/tenants":
                self._send_json(
                    200,
                    {
                        "projectId": "proj_1",
                        "tenants": [{"projectId": "proj_1", "tenantId": "usr_42", "status": "active", "spendMicros": 100}],
                    },
                )
            else:
                self.send_response(404)
                self.end_headers()

        def do_DELETE(self):
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, state


def test_async_and_sync_v110_primitives_and_security():
    server, thread, state = _start_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"

    async def run_async():
        with pytest.raises(ValueError, match="HTTPS"):
            AsyncCorevelosClient("http://example.test")

        async with AsyncCorevelosClient(
            base_url,
            "dummy-token",
            retry_base_delay_s=0.01,
            retry_max_delay_s=0.05,
        ) as client:
            with pytest.raises(ValueError, match="relative"):
                await client.request("/%2e%2e/private")
            with pytest.raises(CorevelosApiError) as redirect_err:
                await client.request("/redirect", method="POST", body={"probe": True})
            assert redirect_err.value.status == 307

            sb = await AsyncSandbox.create(
                client=client,
                metadata={"run_id": "eval-1", "tenant_id": "usr_42"},
                idle_timeout_seconds=300,
                paused_ttl_seconds=604800,
            )
            assert state["create_calls"] == 2  # retried 429 automatically
            assert state["idempotency_keys"][0] and state["idempotency_keys"][0] == state["idempotency_keys"][1]
            assert (await sb.commands.run("echo ok"))["exitCode"] == 0

            await sb.files.write_bytes("/workspace/bin.dat", b"\x00corevelos\xff")
            assert await sb.files.read_bytes("/workspace/bin.dat") == b"\x00corevelos\xff"
            await sb.files.remove("/workspace/bin.dat")

            watched = [ev async for ev in sb.files.watch("/workspace")]
            assert len(watched) == 2 and watched[1]["type"] == "change"

            signed = await sb.get_preview_url(3000, signed=True)
            assert "cv_token=cvp_tok" in signed
            scoped = await sb.create_scoped_token(scopes=["files", "ports"], allowed_ports=[3000])
            assert scoped["token"] == "cvs_tok"

            summary = await AsyncSandbox.get_quota_summary(client=client)
            assert summary["maxActiveMachines"] == 50
            groups = await AsyncSandbox.list_groups(client=client, group_by="run_id")
            assert groups["groups"][0]["groupValue"] == "eval-1"
            killed = await AsyncSandbox.bulk_kill(client=client, metadata={"run_id": "eval-1"})
            assert killed["killed"] == 2

    try:
        asyncio.run(run_async())

        with CorevelosClient(base_url, "dummy-token") as sync_client:
            sb = Sandbox.create(client=sync_client, metadata={"run_id": "eval-1"})
            assert "cv_token=cvp_tok" in sb.get_preview_url(3000, signed=True)
            assert sb.create_scoped_token(scopes=["files"])["token"] == "cvs_tok"
            sync_watched = list(sb.files.watch("/workspace"))
            assert len(sync_watched) == 2
            assert Sandbox.bulk_kill(client=sync_client, metadata={"run_id": "eval-1"})["killed"] == 2
            tenants = Tenants(sync_client)
            quota = tenants.upsert_quota("proj_1", "usr_42", max_running_sandboxes=2, spend_cap_micros=5_000_000)
            assert quota["maxRunningSandboxes"] == 2
            assert tenants.list("proj_1")["tenants"][0]["tenantId"] == "usr_42"
    finally:
        server.shutdown()
        thread.join(timeout=5)
