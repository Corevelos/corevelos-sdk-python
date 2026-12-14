"""The facade's ``Sandbox`` — E2B's signatures over the Corevelos core.

Every method here does exactly one thing: translate. Where E2B's signature
matches the core's, the method is a plain delegate (and says so); where it
differs, the difference and its reason are named at the method — so an E2B
customer can read this file as the migration guide it doubles as.
"""
from __future__ import annotations

from typing import Any, Optional, Union

from .._client import CorevelosClient
from ..sandbox import Sandbox as CorevelosSandbox


class Sandbox(CorevelosSandbox):
    """E2B's call shapes: ``create``, ``run_code``, ``beta_pause``, ``close``."""

    def beta_pause(self) -> dict[str, Any]:
        """E2B's ``betaPause`` — their beta-gated name for a plain pause.
        Corevelos' pause is first-class and stable, so the facade simply
        exposes both spellings of one operation."""
        return self.pause()

    def read_file(self, path: str, *, format: str = "text") -> Union[str, bytes]:
        """E2B's ``files.read(path, format)``: the format flag, re-joined."""
        if format == "bytes":
            return self.files.read_bytes(path)
        return self.files.read(path)

    def write_file(
        self, path: str, data: Union[str, bytes], *, format: str = "text"
    ) -> None:
        """E2B's ``files.write(path, data, format)``: the format flag, re-joined."""
        if isinstance(data, str) and format == "bytes":
            self.files.write_bytes(path, data.encode("utf-8"))
        elif isinstance(data, str):
            self.files.write(path, data)
        else:
            self.files.write_bytes(path, data)

    def get_host(self, port: int = 49983) -> str:
        """E2B's ``getHost(port)`` builds the per-sandbox hostname direct
        traffic uses.

        The core's ``get_host`` is the same idea and the same hostname — the
        proxy routes by it, so the name is not cosmetic. E2B's returns a plain
        string with no I/O; this one may ask the control plane for the domain
        when the handle did not come from a create (a ``connect``), which is
        the one honest deviation: fabricating a domain the handle never
        learned would be worse than the round trip.
        """
        return super().get_host(port)

    def get_sandbox_url(self, port: int = 49983) -> str:
        """E2B's browser-facing URL builder, mapped to the platform's preview
        URL: the same hostname ``get_host`` returns, with a scheme and no
        path. Default port 49983 matches E2B (envd's own port); pass the port
        your guest serves."""
        return self.get_preview_url(port)

    def close(self) -> None:
        """E2B's name for teardown; the core's ``kill`` is the same operation."""
        self.kill()

    def fork(self, **options: Any) -> "Sandbox":
        """Fork the sandbox and keep the facade's methods and snapshot provenance."""
        return self._from_core(super().fork(**options))

    @classmethod
    def create(
        cls,
        *,
        client: Optional[CorevelosClient] = None,
        template: Optional[str] = None,
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        rootfs_size: Optional[str] = None,
        backend: Optional[str] = None,
        volume_mounts: Optional[list[dict[str, Any]]] = None,
        timeout_seconds: Optional[int] = None,
        auto_pause: Optional[bool] = None,
        auto_resume: Optional[bool] = None,
        metadata: Optional[dict[str, str]] = None,
        envs: Optional[dict[str, str]] = None,
        exposure: Optional[str] = None,
        **connection: Any,
    ) -> "Sandbox":
        """E2B's factory. The core's ``create`` already takes the same options;
        this re-wraps the result so the facade's own methods (notably
        ``close``) are on it, and drops E2B's ``domain`` from a copied-over
        connection config — the control-plane transport cannot use it. The
        create's single-delivery traffic token rides along, so a restricted
        sandbox's handle keeps its credential."""
        core = CorevelosSandbox.create(
            client=client,
            template=template,
            cpu=cpu,
            memory=memory,
            rootfs_size=rootfs_size,
            backend=backend,
            volume_mounts=volume_mounts,
            timeout_seconds=timeout_seconds,
            auto_pause=auto_pause,
            auto_resume=auto_resume,
            metadata=metadata,
            envs=envs,
            exposure=exposure,
            **_strip_domain(connection),
        )
        return cls._from_core(core)

    @classmethod
    def _from_core(cls, core: CorevelosSandbox) -> "Sandbox":
        return cls(
            core.sandbox_id,
            core.client,
            traffic_access_token=core.traffic_access_token,
            domain=core.domain,
            auto_pause=core.auto_pause,
            forked_from=core.forked_from,
        )

    @classmethod
    def connect(cls, sandbox_id: str, **connection: Any) -> "Sandbox":
        """E2B's ``connect`` — same options, re-wrapped to the facade class."""
        core = CorevelosSandbox.connect(sandbox_id, **_strip_domain(connection))
        return cls(core.sandbox_id, core.client)

    # `list` is deliberately NOT overridden. E2B's ``Sandbox.list`` resolves to
    # a plain array; the core resolves to the page (``{"sandboxes": [...],
    # "nextToken": ...}``), and an override changing that return shape would be
    # a silent break for anyone holding the core's behavior. Read
    # ``["sandboxes"]`` on the page — the one deviation from E2B's shape this
    # facade documents rather than hides.


def _strip_domain(connection: dict[str, Any]) -> dict[str, Any]:
    """Drops E2B's ``domain`` field, which the control-plane transport cannot use."""
    return {key: value for key, value in connection.items() if key != "domain"}
