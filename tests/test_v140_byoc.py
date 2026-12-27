import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

from corevelos import AsyncByoc, AsyncCorevelosClient, Byoc, CorevelosClient


def _start_byoc_mock_server():
    recorded: list[tuple[str, str, dict | None, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _handle(self, method: str):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else None
            recorded.append((method, self.path, body, self.headers.get("x-corevelos-client")))

            if self.path == "/api/v1/byoc/summary" and method == "GET":
                resp = {
                    "subjectId": "org_1",
                    "enabled": True,
                    "eligibility": {"eligible": True, "reason": "eligible", "minLifetimePaidMicros": 20_000_000},
                    "counts": {"totalNodes": 1, "onlineNodes": 1, "activeSandboxes": 1},
                }
            elif self.path.startswith("/api/v1/byoc/pricing") and method == "GET":
                resp = {
                    "classification": {"band": "medium", "bandLabel": "Medium", "monthlyMicros": 30_000_000},
                    "proratedMicros": 15_000_000,
                }
            elif self.path == "/api/v1/byoc/billing/settings" and method == "GET":
                resp = {"subjectId": "org_1", "cardOnFile": True, "freeSlotAvailable": False, "freeSlotNodeId": "node_1"}
            elif self.path == "/api/v1/byoc/enrollment-tokens" and method == "POST":
                resp = {
                    "enrollment": {"id": "tok_1", "cloudProvider": body["cloudProvider"], "nodeName": body.get("nodeName")},
                    "bootstrapToken": "cvbyoc_tok_1234567890",
                    "installCommand": "curl -fsSL https://api.corevelos.com/api/v1/byoc/agent/install.sh | sudo sh",
                }
            elif self.path == "/api/v1/byoc/enrollment-tokens" and method == "GET":
                resp = {"items": [{"id": "tok_1", "cloudProvider": "aws"}]}
            elif self.path == "/api/v1/byoc/enrollment-tokens/tok_1" and method == "DELETE":
                resp = {"id": "tok_1", "revokedAt": "2026-12-19T00:00:00Z"}
            elif self.path.startswith("/api/v1/byoc/nodes") and method == "GET" and self.path.split("?")[0] == "/api/v1/byoc/nodes":
                resp = {"items": [{"id": "node_1", "name": "aws-1", "status": "online"}]}
            elif self.path.startswith("/api/v1/byoc/nodes/node_1/templates") and method == "GET":
                resp = {"nodeId": "node_1", "items": [{"templateId": "base", "alias": "base"}]}
            elif self.path == "/api/v1/byoc/nodes/node_1/rotate-credential" and method == "POST":
                resp = {"nodeId": "node_1", "nodeCredential": "cvnode_rotated_123", "pushedLive": True}
            elif self.path == "/api/v1/byoc/nodes/node_1/disconnect" and method == "POST":
                resp = {"id": "node_1", "status": "disconnected"}
            elif self.path.startswith("/api/v1/byoc/nodes/node_1") and method == "GET":
                resp = {"node": {"id": "node_1", "status": "online"}, "dailyActivity": [], "events": [], "sandboxes": []}
            elif self.path == "/api/v1/byoc/nodes/node_1" and method == "PATCH":
                resp = {"id": "node_1", "draining": body.get("draining", False), "name": body.get("name", "aws-1")}
            elif self.path == "/api/v1/byoc/nodes/node_1" and method == "DELETE":
                resp = {"id": "node_1", "status": "removed"}
            elif self.path == "/api/v1/byoc/invoices" and method == "GET":
                resp = {"items": [{"id": "inv_1", "billingMonth": "2026-12", "netMicros": 0}]}
            elif self.path == "/api/v1/byoc/invoices/2026-12" and method == "GET":
                resp = {"id": "inv_1", "billingMonth": "2026-12", "netMicros": 0, "lines": []}
            elif self.path == "/api/v1/byoc/sandboxes" and method == "POST":
                resp = {"sandboxId": "sbx_byoc_1", "nodeId": body.get("nodeId", "node_1"), "state": "running"}
            elif self.path.startswith("/api/v1/byoc/sandboxes") and method == "GET" and self.path.split("?")[0] == "/api/v1/byoc/sandboxes":
                resp = {"items": [{"sandboxId": "sbx_byoc_1", "nodeId": "node_1", "state": "running"}]}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1" and method == "GET":
                resp = {"sandboxId": "sbx_byoc_1", "nodeId": "node_1", "state": "running"}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1/commands/run" and method == "POST":
                resp = {"exitCode": 0, "stdout": f"ran:{body['command']}\n", "stderr": "", "durationMs": 5}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1/files/write" and method == "POST":
                resp = {"path": body["path"], "bytesWritten": len(body["content"].encode())}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1/files/read" and method == "POST":
                resp = {"path": body["path"], "content": "hello-byoc"}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1/pause" and method == "POST":
                resp = {"sandboxId": "sbx_byoc_1", "state": "paused"}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1/resume" and method == "POST":
                resp = {"sandboxId": "sbx_byoc_1", "state": "running"}
            elif self.path == "/api/v1/byoc/sandboxes/sbx_byoc_1" and method == "DELETE":
                resp = {"sandboxId": "sbx_byoc_1", "killed": True}
            else:
                resp = {"ok": True}

            payload = json.dumps(resp).encode()
            self.send_response(201 if method == "POST" else 200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PATCH(self):
            self._handle("PATCH")

        def do_DELETE(self):
            self._handle("DELETE")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, recorded


def test_v140_byoc_sync_and_async_surface():
    server, thread, recorded = _start_byoc_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            byoc = Byoc(client)
            assert byoc.summary()["eligibility"]["eligible"] is True
            preview = byoc.pricing_preview(vcpu=9, ram_gib=32, connected_days=15, days_in_month=30)
            assert preview["classification"]["band"] == "medium"
            assert byoc.get_billing_settings()["cardOnFile"] is True

            tok = byoc.create_enrollment_token(cloud_provider="hetzner", node_name="eu-1", region_label="fsn1", ttl_seconds=900)
            assert tok["enrollment"]["id"] == "tok_1"
            assert byoc.list_enrollment_tokens()["items"][0]["id"] == "tok_1"
            assert byoc.revoke_enrollment_token("tok_1")["revokedAt"]

            assert byoc.list_nodes(include_removed=True)["items"][0]["id"] == "node_1"
            assert byoc.get_node("node_1", month="2026-12")["node"]["id"] == "node_1"
            assert byoc.update_node("node_1", draining=True)["draining"] is True
            with pytest.raises(ValueError, match="at least one field"):
                byoc.update_node("node_1")
            assert byoc.list_node_templates("node_1")["items"][0]["templateId"] == "base"
            assert byoc.rotate_node_credential("node_1")["pushedLive"] is True
            assert byoc.disconnect_node("node_1")["status"] == "disconnected"
            assert byoc.remove_node("node_1")["status"] == "removed"

            assert byoc.list_invoices()["items"][0]["billingMonth"] == "2026-12"
            assert byoc.get_invoice("2026-12")["billingMonth"] == "2026-12"

            sb = byoc.create_sandbox(node_id="node_1", template="base", cpu=2000, memory=1024, rootfs_size="10Gi")
            assert sb["sandboxId"] == "sbx_byoc_1"
            assert byoc.list_sandboxes(node_id="node_1", include_terminated=True)["items"][0]["sandboxId"] == "sbx_byoc_1"
            assert byoc.get_sandbox("sbx_byoc_1")["state"] == "running"
            assert byoc.run_command("sbx_byoc_1", "uname -a", cwd="/workspace")["stdout"] == "ran:uname -a\n"
            assert byoc.write_file("sbx_byoc_1", "/workspace/a.txt", "hello-byoc")["bytesWritten"] == 10
            assert byoc.read_file("sbx_byoc_1", "/workspace/a.txt")["content"] == "hello-byoc"
            assert byoc.pause_sandbox("sbx_byoc_1")["state"] == "paused"
            assert byoc.resume_sandbox("sbx_byoc_1")["state"] == "running"
            assert byoc.kill_sandbox("sbx_byoc_1")["killed"] is True

        async def run_async():
            async with AsyncCorevelosClient(base_url, "cv_test_token") as ac:
                abyoc = AsyncByoc(ac)
                assert (await abyoc.summary())["counts"]["onlineNodes"] == 1
                assert (await abyoc.pricing_preview(vcpu=9, ram_gib=32))["classification"]["band"] == "medium"
                assert (await abyoc.create_sandbox(node_id="node_1"))["sandboxId"] == "sbx_byoc_1"
                assert (await abyoc.run_command("sbx_byoc_1", "id"))["exitCode"] == 0
                assert (await abyoc.kill_sandbox("sbx_byoc_1"))["killed"] is True

        asyncio.run(run_async())

        # Verify client version header and camelCase wire payloads
        assert all(tag == "corevelos-sdk-py/1.10.0" for _, _, _, tag in recorded)
        pricing_path = next(p for m, p, _, _ in recorded if m == "GET" and p.startswith("/api/v1/byoc/pricing"))
        assert "ramGib=32" in pricing_path
        assert "connectedDays=15" in pricing_path
        sb_create_body = next(b for m, p, b, _ in recorded if m == "POST" and p == "/api/v1/byoc/sandboxes")
        assert sb_create_body["nodeId"] == "node_1"
        assert sb_create_body["rootfsSize"] == "10Gi"
    finally:
        server.shutdown()
        thread.join(timeout=5)
