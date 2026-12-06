from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

from corevelos import Billing, CorevelosApiError, CorevelosClient, Sandbox


def test_fixture_contract_and_transport():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            calls.append((self.path, self.headers.get("Authorization")))
            if self.path == "/api/v1/sandboxes":
                self.send_response(201)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"sandboxId": "fixture-vm"}).encode())
            else:
                self.send_response(307)
                self.send_header("Location", "/never-follow")
                self.end_headers()

        def do_DELETE(self):
            calls.append((self.path, self.headers.get("Authorization")))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = CorevelosClient(f"http://127.0.0.1:{server.server_port}", "dummy-token")
            sandbox = Sandbox.create(client=client)
            assert sandbox.sandbox_id == "fixture-vm"
            sandbox.kill()
            with pytest.raises(CorevelosApiError) as error:
                client.request("/redirect", method="POST", body={"probe": True})
            assert error.value.status == 307
            with pytest.raises(ValueError, match="relative"):
                client.request("/%2e%2e/private")
            with pytest.raises(ValueError, match="HTTPS"):
                CorevelosClient("http://example.test")
            assert [entry[0] for entry in calls] == ["/api/v1/sandboxes", "/api/v1/sandboxes/fixture-vm", "/redirect"]
            assert all(entry[1] == "Bearer dummy-token" for entry in calls)
            assert not hasattr(Billing, "list_payments")
        finally:
            server.shutdown()
            thread.join(timeout=5)
