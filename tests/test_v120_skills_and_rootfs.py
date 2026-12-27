import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
import json
from threading import Thread

from corevelos import AsyncCorevelosClient, AsyncSandbox, CorevelosClient, Sandbox

EXPECTED_SKILLS = [
    "corevelos",
    "corevelos-account",
    "corevelos-automation",
    "corevelos-byoc",
    "corevelos-databases",
    "corevelos-desktop",
    "corevelos-evals-and-sdks",
    "corevelos-hosting",
    "corevelos-networking",
    "corevelos-runtime",
    "corevelos-self-hosting",
    "corevelos-ssh",
    "corevelos-state",
    "corevelos-templates",
]


def test_rootfs_size_serialized_for_sync_and_async():
    bodies: list[dict] = []
    now = "2026-12-12T00:00:00.000Z"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length).decode()) if length else {}
            bodies.append(body)
            payload = json.dumps(
                {
                    "sandboxId": f"sbx_{len(bodies)}",
                    "template": "default",
                    "state": "running",
                    "startedAt": now,
                }
            ).encode()
            self.send_response(201)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_DELETE(self):
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    async def run_async():
        async with AsyncCorevelosClient(base_url, "dummy-token") as client:
            sb = await AsyncSandbox.create(
                client=client,
                cpu=2000,
                memory=2048,
                rootfs_size="10Gi",
            )
            await sb.kill()

    try:
        with CorevelosClient(base_url, "dummy-token") as client:
            sb = Sandbox.create(
                client=client,
                cpu=2000,
                memory=2048,
                rootfs_size="10Gi",
            )
            sb.kill()
        asyncio.run(run_async())
    finally:
        server.shutdown()
        thread.join(timeout=5)

    assert len(bodies) == 2
    for body in bodies:
        assert body["cpu"] == 2000
        assert body["memory"] == 2048
        assert body["rootfsSize"] == "10Gi"


def test_canonical_agent_skills_bundled():
    skills_root = resources.files("corevelos").joinpath("skills")
    assert skills_root.is_dir()

    found = sorted(entry.name for entry in skills_root.iterdir() if entry.is_dir())
    assert found == EXPECTED_SKILLS

    for skill_name in EXPECTED_SKILLS:
        skill_md = skills_root.joinpath(skill_name, "SKILL.md")
        assert skill_md.is_file(), f"Missing SKILL.md for {skill_name}"
        content = skill_md.read_text(encoding="utf-8")
        assert f"name: {skill_name}\n" in content

    run_step = skills_root.joinpath("corevelos-templates", "scripts", "run-step.sh")
    assert run_step.is_file()
    assert "--help" in run_step.read_text(encoding="utf-8")
