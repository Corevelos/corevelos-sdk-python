"""The three per-sandbox modules: ``commands``, ``files``, ``pty``.

Same shape as E2B's ``sandbox.commands`` / ``sandbox.files`` / ``sandbox.pty``,
different transport: E2B reaches ``envd`` inside the sandbox over WebSocket RPC;
these go through the Corevelos control plane, so every call is authenticated,
rate-limited, and attributed to the credential that made it. That attribution
is the reason to prefer these routes even where a direct path exists.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Callable, Iterator, Mapping, Optional
from urllib.parse import urlencode

from websocket import ABNF, WebSocketApp

from ._client import CorevelosClient, CorevelosContractError
from ._sse import FILE_WATCH_EVENT_KEYS, PROCESS_OUTPUT_EVENT_KEYS, iter_sse_events

# The contract's PTY constants (packages/contract/src/pty.ts).
PTY_SUBPROTOCOL = "corevelos.pty.v1"
PTY_BEARER_SUBPROTOCOL_PREFIX = "corevelos.bearer."

_API = "/api/v1/sandboxes"


def _sandbox_path(sandbox_id: str, suffix: str = "") -> str:
    return f"{_API}/{sandbox_id}{suffix}"


# ── Commands ───────────────────────────────────────────────────────────────


class Commands:
    """Command execution: foreground runs, background starts, stdin, kills, listing.

    Only processes this credential started have retained output — envd streams
    to the caller and keeps nothing, so ``list()`` shows the guest's other
    processes but their ``output()`` answers as uncaptured rather than as empty
    text.
    """

    def __init__(self, client: CorevelosClient, sandbox_id: str) -> None:
        self._client = client
        self.sandbox_id = sandbox_id

    def run(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        """Run a command to completion. A non-zero exit is a result, not an exception."""
        body: dict[str, Any] = {"command": command}
        if cwd is not None:
            body["cwd"] = cwd
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        return self._client.request(
            _sandbox_path(self.sandbox_id, "/commands"),
            required=("stdout", "stderr", "exitCode"),
            method="POST",
            body=body,
        )

    def run_in_background(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        envs: Optional[Mapping[str, str]] = None,
        timeout_ms: Optional[int] = None,
        stdin: bool = False,
    ) -> int:
        """Start a command detached; returns its pid immediately. ``timeout_ms``
        bounds the guest-side lifetime of the process, not a gateway lane. Pass
        ``stdin=True`` to keep stdin open for ``send_stdin``."""
        body: dict[str, Any] = {"command": command, "background": True}
        if cwd is not None:
            body["cwd"] = cwd
        if envs is not None:
            body["envs"] = dict(envs)
        if timeout_ms is not None:
            body["timeoutMs"] = timeout_ms
        if stdin:
            body["stdin"] = True
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/commands"),
            required=("pid",),
            method="POST",
            body=body,
        )
        return int(response["pid"])

    def output(self, pid: int) -> dict[str, Any]:
        """Read a background process's retained output tail. Poll while ``running``."""
        return self._client.request(_sandbox_path(self.sandbox_id, f"/processes/{pid}/output"))

    def stream_output(self, pid: int) -> Iterator[dict[str, Any]]:
        """The retained tail as it grows — ``output`` as a generator.

        Yields event dicts with a ``type`` key: a ``snapshot`` (what
        ``output()`` would return), then ``append`` chunks and ``dropped``
        gap markers, then ``exit`` with the code or error. ``break`` (or
        closing the generator) closes the connection with it. Only processes
        started through this credential have retained output; an untracked
        pid ends the stream immediately with ``exit``.
        """
        path = _sandbox_path(self.sandbox_id, f"/processes/{pid}/output/stream")
        response = self._client.stream(path)
        try:
            yield from iter_sse_events(
                response,
                path=path,
                required_by_type=PROCESS_OUTPUT_EVENT_KEYS,
                terminal=("exit",),
            )
        finally:
            response.close()

    def send_stdin(self, pid: int, data: str, *, eof: bool = False) -> None:
        """Write to a process started with ``stdin=True``. Append ``"\\n"`` for line readers."""
        self._client.request(
            _sandbox_path(self.sandbox_id, f"/processes/{pid}/stdin"),
            method="POST",
            body={"data": data, "eof": eof},
        )

    def kill(self, pid: int) -> None:
        """Kill a background process. Already-gone is success."""
        self._client.request(
            _sandbox_path(self.sandbox_id, f"/processes/{pid}"),
            method="DELETE",
            expect_empty=True,
        )

    def list(self) -> list[dict[str, Any]]:
        """Every process the guest is running, with which ones have retained output."""
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/processes"), required=("processes",)
        )
        return response["processes"]


# ── Files ──────────────────────────────────────────────────────────────────


class Files:
    """The guest filesystem, through the control plane's file routes.

    Binary-safe end to end: ``read_bytes`` returns the bytes the guest produced
    and ``write_bytes`` sends the bytes you give it, both as
    ``application/octet-stream``, so an archive or an image survives intact.
    The string-returning ``read`` of E2B's API is split here into ``read``
    (text) and ``read_bytes`` (binary) rather than overloading on a ``format``
    flag — Python callers know which they want.
    """

    def __init__(self, client: CorevelosClient, sandbox_id: str) -> None:
        self._client = client
        self.sandbox_id = sandbox_id

    def read(self, path: str) -> str:
        """Read a file as text. Binary data should use ``read_bytes``."""
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/files"),
            required=("content",),
            query={"path": path},
        )
        return response["content"]

    def read_bytes(self, path: str, *, max_bytes: Optional[int] = None) -> bytes:
        """Read a file's bytes, verbatim — the binary-safe read."""
        return self._client.request_bytes(
            _sandbox_path(self.sandbox_id, "/files/download"), query={"path": path}, max_bytes=max_bytes,
        )

    def write(self, path: str, content: str) -> None:
        """Write a text file (UTF-8). Binary data should use ``write_bytes``."""
        self._client.request(
            _sandbox_path(self.sandbox_id, "/files"), method="POST", body={"path": path, "content": content}
        )

    def write_bytes(self, path: str, data: bytes) -> None:
        """Write bytes, verbatim — the binary-safe write."""
        self._client.upload_bytes(
            _sandbox_path(self.sandbox_id, "/files/upload"), query={"path": path}, data=data
        )

    def list(self, path: str, *, depth: Optional[int] = None) -> list[dict[str, Any]]:
        """List a directory's entries. ``depth`` is recursion depth, 1–5."""
        query: dict[str, Any] = {"path": path}
        if depth is not None:
            query["depth"] = depth
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/files/list"),
            required=("entries",),
            query=query,
        )
        return response["entries"]

    def get_info(self, path: str) -> dict[str, Any]:
        """Stat one path. A missing path raises ``not_found`` — see ``exists`` for probing."""
        return self._client.request(
            _sandbox_path(self.sandbox_id, "/files/info"), query={"path": path}
        )

    def exists(self, path: str) -> bool:
        """Does the path exist? A probe, not an error."""
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/files/exists"),
            required=("exists",),
            query={"path": path},
        )
        return bool(response["exists"])

    def make_dir(self, path: str) -> bool:
        """Create a directory (with parents). ``False`` means it already existed."""
        response = self._client.request(
            _sandbox_path(self.sandbox_id, "/files/mkdir"),
            required=("created",),
            method="POST",
            body={"path": path},
        )
        return bool(response["created"])

    def rename(self, old_path: str, new_path: str) -> None:
        """Rename or move. Refuses to overwrite: the destination must not exist."""
        self._client.request(
            _sandbox_path(self.sandbox_id, "/files/move"),
            method="POST",
            body={"from": old_path, "to": new_path},
        )

    def remove(self, path: str) -> None:
        """Remove a file or directory (recursively)."""
        self._client.request(
            _sandbox_path(self.sandbox_id, "/files"),
            method="DELETE",
            query={"path": path},
            expect_empty=True,
        )

    def watch(
        self,
        path: str,
        *,
        recursive: bool = False,
        poll_interval_ms: int = 1000,
    ) -> Iterator[dict[str, Any]]:
        """Stream filesystem change events (``ready``, ``change``, ``heartbeat``, ``error``) via SSE."""
        url_path = _sandbox_path(self.sandbox_id, "/files/watch")
        response = self._client.stream(
            url_path,
            query={
                "path": path,
                "recursive": "true" if recursive else "false",
                "pollIntervalMs": poll_interval_ms,
            },
        )
        try:
            yield from iter_sse_events(
                response,
                path=url_path,
                required_by_type=FILE_WATCH_EVENT_KEYS,
                terminal=("error",),
            )
        finally:
            response.close()


# ── PTY ────────────────────────────────────────────────────────────────────


class PtySession:
    """One live terminal socket plus its reader thread.

    Framing is the contract's, not invented here: binary frames are terminal
    bytes in both directions — never decoded, because a tty stream is not
    always valid UTF-8 mid-chunk — and text frames are JSON control messages.
    """

    def __init__(self, socket: WebSocketApp) -> None:
        self._socket = socket
        #: Set when the gateway's ``ready`` frame lands; ``pid`` is populated then.
        self.ready = threading.Event()
        self.pid: Optional[int] = None

    def input(self, data: bytes) -> None:
        """Send terminal bytes. Binary-framed verbatim."""
        if self._socket.sock is None or not self._socket.sock.connected:
            return
        self._socket.sock.send(data, ABNF.OPCODE_BINARY)

    def resize(self, cols: int, rows: int) -> None:
        self._send({"type": "resize", "cols": cols, "rows": rows})

    def kill(self) -> None:
        """Ask the gateway to kill the tty process."""
        self._send({"type": "kill"})

    def close(self) -> None:
        """Orderly close. The gateway kills the tty with the socket either way."""
        self._socket.close()

    def _send(self, message: Mapping[str, Any]) -> None:
        if self._socket.sock is None or not self._socket.sock.connected:
            return
        self._socket.sock.send(json.dumps(message), ABNF.OPCODE_TEXT)


class Pty:
    """An interactive terminal: a real pseudo-terminal over the control plane's
    WebSocket gateway.

    The credential rides as a subprotocol offer (``corevelos.bearer.<token>``),
    the same trick the console and the TS SDK use, because a WebSocket client
    that could set headers would still be a token in the access log. The server
    authenticates from it and selects the *other* protocol, so the credential
    is never echoed back.

    A reconnect is a new shell: the gateway kills the tty when its socket
    closes.
    """

    def __init__(self, client: CorevelosClient, sandbox_id: str) -> None:
        self._client = client
        self.sandbox_id = sandbox_id

    def connect(
        self,
        *,
        on_data: Callable[[bytes], None],
        on_ready: Optional[Callable[[Mapping[str, Any]], None]] = None,
        on_exit: Optional[Callable[[Mapping[str, Any]], None]] = None,
        on_close: Optional[Callable[[int, str], None]] = None,
        cols: Optional[int] = None,
        rows: Optional[int] = None,
        pid: Optional[int] = None,
        cwd: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> PtySession:
        """Open a session; returns immediately with a live socket handle. The
        session ends with ``on_exit`` or ``on_close`` and cannot be reused —
        open another. ``session.ready`` (a ``threading.Event``) is set when the
        gateway says ``ready``."""
        token = self._client.bearer_token
        if token is None:
            raise RuntimeError(
                "A PTY needs a credential. Pass api_key or set COREVELOS_API_KEY."
            )

        query: dict[str, Any] = {}
        if cols is not None:
            query["cols"] = cols
        if rows is not None:
            query["rows"] = rows
        if pid is not None:
            query["pid"] = pid
        if cwd is not None:
            query["cwd"] = cwd
        if timeout_ms is not None:
            query["timeoutMs"] = timeout_ms
        url = f"{self._client.api_base_url}{_sandbox_path(self.sandbox_id, '/pty')}"
        if query:
            url = f"{url}?{urlencode(query)}"
        url = url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)

        # websocket-client hands on_data the raw frame with its opcode, which is
        # the only unambiguous binary-vs-text split — text frames may or may not
        # be decoded to str depending on version and validation settings.
        def handle_data(_ws: WebSocketApp, data: Any, opcode: int, _fin: bool) -> None:
            if opcode == ABNF.OPCODE_BINARY:
                on_data(bytes(data))
                return
            try:
                message = json.loads(data)
            except (TypeError, ValueError):
                return
            kind = message.get("type")
            if kind == "ready":
                session.pid = message.get("pid")
                session.ready.set()
                if on_ready is not None:
                    on_ready(message)
            elif kind == "exit" and on_exit is not None:
                on_exit(message)
            # 'error' and 'pong' need no caller surface: the first is rare and
            # the socket's own error path covers it, the second is liveness
            # bookkeeping.

        def handle_close(_ws: WebSocketApp, code: int, reason: Any) -> None:
            session.ready.set()  # a socket that died never becomes ready
            if on_close is not None:
                on_close(code, reason.decode() if isinstance(reason, bytes) else str(reason))

        socket = WebSocketApp(
            url,
            subprotocols=[PTY_SUBPROTOCOL, f"{PTY_BEARER_SUBPROTOCOL_PREFIX}{token}"],
            on_data=handle_data,
            on_close=handle_close,
        )
        session = PtySession(socket)
        # The reader thread is a daemon: an unreaped session must not keep a
        # customer's process alive, and close() is the explicit way to stop one.
        threading.Thread(target=socket.run_forever, daemon=True).start()
        return session
