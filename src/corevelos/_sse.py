"""Server-sent event parsing for the SDK's streamed surfaces.

The streams are read with ``requests`` rather than an ``EventSource``
library because the credential rides the ``Authorization`` header and the
point is to stay on the same one-dependency seam as everything else; that
makes the framing ours to parse. The rules handled here are the ones the
wire actually exercises:

- a frame is everything up to a blank line (``\\n\\n`` or ``\\r\\n\\r\\n`` —
  a proxy may rewrite line endings, and the SSE spec allows both);
- ``data:`` lines carry the JSON payload; several of them join with ``\\n``;
- ``:``-prefixed lines are comments — the server's keepalives — and never
  become frames.

Validation is the light contract check this SDK makes everywhere: each event
type names the documented keys it must carry, and a frame that is not JSON,
has no ``type``, or names an unknown type raises ``CorevelosContractError``
instead of yielding a half-parsed dict. Iteration stops after the feed's
terminal event (``gone`` for logs, ``exit`` for process output) — the server
closes the stream with it, and pretending there might be more is how a
consumer ends up blocking on a dead connection.
"""
from __future__ import annotations

import json
import codecs
from typing import Any, Iterator, Mapping, Sequence

import requests

from ._client import CorevelosContractError

#: Documented keys per log-stream event type. An event type not in here is a
#: wire the SDK does not know — loud, not guessed at.
LOG_EVENT_KEYS: Mapping[str, Sequence[str]] = {
    "snapshot": ("logs", "total", "truncated"),
    "log": ("entry",),
    "gone": (),
}

#: Documented keys per process-output event type.
PROCESS_OUTPUT_EVENT_KEYS: Mapping[str, Sequence[str]] = {
    "snapshot": ("output",),
    "append": ("stream", "chunk"),
    "dropped": ("chars",),
    "exit": (),
}


def iter_sse_frames(response: requests.Response) -> Iterator[tuple[str, str]]:
    """Yields ``(event, data)`` per frame. The response must be ``stream=True``."""
    event = ""
    data_lines: list[str] = []
    def lines():
        read1 = getattr(getattr(response, "raw", None), "read1", None)
        if not callable(read1):
            # Older urllib3 transports: do not wait for a 512-byte buffer fill.
            yield from response.iter_lines(chunk_size=1, decode_unicode=True)
            return
        decoder = codecs.getincrementaldecoder("utf-8")()
        pending = ""
        while True:
            chunk = read1(64 * 1024, decode_content=True)
            if not chunk:
                pending += decoder.decode(b"", final=True)
                if pending: yield pending
                return
            pending += decoder.decode(chunk)
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                yield line
    for raw in lines():
        if raw is None:
            continue
        # ``iter_lines`` splits on ``\\n``; a ``\\r`` from CRLF endings survives
        # the split and is part of neither field nor value.
        line = raw[:-1] if raw.endswith("\r") else raw
        if line == "":
            if data_lines:
                yield event, "\n".join(data_lines)
            event, data_lines = "", []
            continue
        if line.startswith(":"):
            continue
        field, sep, value = line.partition(":")
        if sep and value.startswith(" "):
            value = value[1:]
        if field == "event":
            event = value
        elif field == "data":
            data_lines.append(value)
        # ``retry:`` and unknown fields are advisory; ignoring them is the
        # spec's rule.
    # A server that closed without a final blank line may have left one frame
    # buffered; it is worth yielding, not dropping.
    if data_lines:
        yield event, "\n".join(data_lines)


def iter_sse_events(
    response: requests.Response,
    *,
    path: str,
    required_by_type: Mapping[str, Sequence[str]],
    terminal: Sequence[str],
) -> Iterator[dict[str, Any]]:
    """Frames → validated event dicts, stopping after a terminal event.

    The caller owns the response and closes it (the generator helpers on the
    SDK classes do, in a ``finally`` that runs on ``break`` too).
    """
    for event, data in iter_sse_frames(response):
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as error:
            raise CorevelosContractError(
                f"Stream {path} sent a frame that is not JSON", path
            ) from error
        if not isinstance(payload, dict) or "type" not in payload:
            raise CorevelosContractError(
                f"Stream {path} sent a frame without a 'type'", path
            )
        kind = payload["type"]
        if event and event != kind:
            raise CorevelosContractError(f"Stream {path} event name disagrees with its payload", path)
        if not isinstance(kind, str) or kind not in required_by_type:
            raise CorevelosContractError(
                f"Stream {path} sent an unknown event type {kind!r}", path
            )
        missing = [key for key in required_by_type[kind] if key not in payload]
        if missing:
            raise CorevelosContractError(
                f"Stream {path} {kind} event is missing documented key(s): "
                f"{', '.join(missing)}",
                path,
                missing,
            )
        yield payload
        if kind in terminal:
            return
