import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

from corevelos import (
    AsyncCorevelosClient,
    AsyncDatabases,
    Billing,
    CorevelosClient,
    Databases,
    Hosting,
    Keys,
    Schedules,
    Volumes,
    WEBHOOK_EVENT_TYPES,
    get_limits,
)


def _start_mock_server():
    recorded: list[tuple[str, str, dict | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _handle(self, method: str):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else None
            recorded.append((method, self.path, body))

            if self.path == "/api/v1/limits":
                resp = {
                    "maxSandboxTimeoutSeconds": 86400,
                    "defaultSandboxTimeoutSeconds": 300,
                    "maxUploadBytes": 67108864,
                    "allowUnlimitedSandboxTimeout": True,
                }
            elif self.path == "/api/v1/databases" and method == "POST":
                resp = {"id": "db_123", "name": body["name"], "state": "running", "connection": {"host": "prod.db.corevelos.com"}}
            elif self.path.startswith("/api/v1/databases") and method == "GET" and self.path.split("?")[0] == "/api/v1/databases":
                resp = {"databases": [{"id": "db_123", "name": "prod"}]}
            elif self.path == "/api/v1/databases/db_123/studio/query":
                resp = {"command": "SELECT", "columns": [{"name": "ok", "dataTypeId": 23}], "rows": [{"ok": 1}], "rowCount": 1, "truncated": False, "durationMs": 2}
            elif self.path == "/api/v1/databases/db_123/branches":
                resp = {"id": "db_branch_1", "name": body["name"], "state": "running", "parentDatabaseId": "db_123", "connection": {"host": "b.db.corevelos.com"}}
            elif self.path == "/api/v1/databases/db_123/backups" and method == "POST":
                resp = {"id": "dbb_1", "databaseId": "db_123", "type": "full", "status": "completed"}
            elif self.path == "/api/v1/databases/db_123/restore":
                resp = {"id": "db_restored_1", "name": body["targetName"], "state": "running", "connection": {"host": "r.db.corevelos.com"}}
            elif self.path == "/api/v1/databases/db_123/connection-string":
                resp = {"host": "prod.db.corevelos.com", "poolerHost": "prod-pooler.db.corevelos.com", "port": 5432, "database": "app", "username": "corevelos_admin", "password": "secret"}
            elif self.path == "/api/v1/databases/db_123/extensions" and method == "GET":
                resp = {"extensions": [{"name": "vector", "installed": False}]}
            elif self.path == "/api/v1/databases/db_123/studio/tables":
                resp = {"schemas": ["public"], "tables": []}
            elif self.path == "/api/v1/databases/db_123/metrics":
                resp = {"databaseId": "db_123", "state": "running", "activeConnections": 1, "maxConnections": 100, "cpuPercent": 1.2}
            elif self.path.startswith("/api/v1/databases/db_123/logs"):
                resp = {"databaseId": "db_123", "lines": ["ready"]}
            elif self.path == "/api/v1/databases/db_123" and method == "DELETE":
                resp = {"databaseId": "db_123", "deleted": True}
            elif self.path.startswith("/api/v1/databases/db_123"):
                resp = {"id": "db_123", "state": "running", "connection": {"host": "prod.db.corevelos.com"}}
            elif self.path == "/api/v1/hosting/services" and method == "GET":
                resp = {"services": []}
            elif self.path == "/api/v1/hosting/services/svc_1/resize":
                resp = {"service": {"id": "svc_1", "cpu": body["cpu"], "memory": body["memory"]}, "serviceId": "svc_1", "cpu": body["cpu"], "memory": body["memory"]}
            elif self.path == "/api/v1/hosting/catalog":
                resp = {"apps": [], "items": []}
            elif self.path == "/api/v1/schedules" and method == "POST":
                resp = {"scheduleId": "sch_1", "cron": body["cron"], "sandbox": body["sandbox"]}
            elif self.path == "/api/v1/schedules/sch_1/runs":
                resp = {"runs": []}
            elif self.path == "/api/v1/billing/wallet":
                resp = {"tierId": "starter", "paidBalanceMicros": 5000000}
            elif self.path == "/api/v1/billing/tiers":
                resp = {"tiers": []}
            elif self.path == "/api/v1/keys" and method == "POST":
                resp = {"id": "key_1", "key": "cv_test_secret"}
            elif self.path == "/api/v1/volumes" and method == "POST":
                resp = {"volumeId": "vol_1"}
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

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, recorded


def test_v130_databases_hosting_schedules_and_account_parity():
    server, thread, recorded = _start_mock_server()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with CorevelosClient(base_url, "cv_test_token") as client:
            limits = get_limits(client)
            assert limits["allowUnlimitedSandboxTimeout"] is True

            dbs = Databases(client)
            created = dbs.create(
                name="prod",
                cpu_milli=1000,
                memory_mib=2048,
                storage_mib=5120,
                ip_allowlist=["10.0.0.0/24"],
            )
            assert created["id"] == "db_123"
            assert dbs.list()["databases"][0]["id"] == "db_123"
            assert dbs.run_query("db_123", "SELECT 1 AS ok", read_only=True)["rows"][0]["ok"] == 1
            assert dbs.branch("db_123", name="staging")["id"] == "db_branch_1"
            assert dbs.create_backup("db_123", backup_type="full")["id"] == "dbb_1"
            assert dbs.restore("db_123", target_name="restored", backup_id="dbb_1")["id"] == "db_restored_1"
            assert dbs.reveal_connection("db_123")["host"] == "prod.db.corevelos.com"
            assert dbs.list_extensions("db_123")["extensions"][0]["name"] == "vector"
            assert dbs.list_tables("db_123")["schemas"] == ["public"]
            assert dbs.get_metrics("db_123")["cpuPercent"] == 1.2
            assert dbs.get_logs("db_123", tail=10)["lines"] == ["ready"]
            assert dbs.delete("db_123")["deleted"] is True

            hosting = Hosting(client)
            assert hosting.list()["services"] == []
            assert hosting.resize("svc_1", cpu=2000, memory=2048, rootfs_size="20Gi")["cpu"] == 2000
            assert hosting.catalog()["apps"] == []

            schedules = Schedules(client)
            sch = schedules.create(
                cron="0 * * * *",
                sandbox={
                    "cpu": 2000,
                    "memory": 2048,
                    "rootfs_size": "15Gi",
                    "backend": "cubestor",
                    "idle_timeout_seconds": 300,
                    "paused_ttl_seconds": 3600,
                },
                job={"command": "echo hi"},
            )
            assert sch["sandbox"]["rootfsSize"] == "15Gi"
            assert sch["sandbox"]["backend"] == "cubestor"
            assert schedules.runs("sch_1")["runs"] == []

            assert Billing(client).get_wallet()["tierId"] == "starter"
            assert Billing(client).get_tiers()["tiers"] == []
            assert Keys(client).create(name="ci")["id"] == "key_1"
            assert Volumes(client).create(name="data", project_id="proj_1")["volumeId"] == "vol_1"
            assert "database.created" in WEBHOOK_EVENT_TYPES

        async def run_async():
            async with AsyncCorevelosClient(base_url, "cv_test_token") as ac:
                adbs = AsyncDatabases(ac)
                res = await adbs.run_query("db_123", "SELECT 1 AS ok", read_only=True)
                assert res["rows"][0]["ok"] == 1

        asyncio.run(run_async())

        # Verify request bodies preserved exact camelCase wire keys
        db_create_body = next(b for m, p, b in recorded if m == "POST" and p == "/api/v1/databases")
        assert db_create_body["cpuMilli"] == 1000
        assert db_create_body["memoryMib"] == 2048
        assert db_create_body["storageMib"] == 5120
        assert db_create_body["ipAllowlist"] == ["10.0.0.0/24"]

        resize_body = next(b for m, p, b in recorded if m == "POST" and p == "/api/v1/hosting/services/svc_1/resize")
        assert resize_body["rootfsSize"] == "20Gi"
    finally:
        server.shutdown()
        thread.join(timeout=5)
