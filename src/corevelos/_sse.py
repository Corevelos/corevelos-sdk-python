"""Server-sent event parsing for the SDK's sync and async streamed surfaces."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Iterator, Mapping, Sequence

import httpx

from ._client import CorevelosContractError

#: Documented keys per log-stream event type.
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

#: Documented keys per file-watch event type.
FILE_WATCH_EVENT_KEYS: Mapping[str, Sequence[str]] = {
    "ready": ("path", "timestamp"),
    "change": ("event", "path", "timestamp"),
    "heartbeat": ("timestamp",),
    "error": ("message", "timestamp"),
}


def iter_sse_frames(response: httpx.Response) -> Iterator[tuple[str, str]]:
    """Yields ``(event, data)`` per frame from a streaming ``httpx.Response``."""
    event = ""
    data_lines: list[str] = []
    for raw in response.iter_lines():
        if raw is None:
            continue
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
    if data_lines:
        yield event, "\n".join(data_lines)


async def aiter_sse_frames(response: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    """Async counterpart to ``iter_sse_frames``."""
    event = ""
    data_lines: list[str] = []
    async for raw in response.aiter_lines():
        if raw is None:
            continue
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
    if data_lines:
        yield event, "\n".join(data_lines)


def _validate_sse_payload(
    event: str,
    data: str,
    *,
    path: str,
    required_by_type: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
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
    return payload


def iter_sse_events(
    response: httpx.Response,
    *,
    path: str,
    required_by_type: Mapping[str, Sequence[str]],
    terminal: Sequence[str],
) -> Iterator[dict[str, Any]]:
    for event, data in iter_sse_frames(response):
        payload = _validate_sse_payload(event, data, path=path, required_by_type=required_by_type)
        yield payload
        if payload["type"] in terminal:
            return


async def aiter_sse_events(
    response: httpx.Response,
    *,
    path: str,
    required_by_type: Mapping[str, Sequence[str]],
    terminal: Sequence[str],
) -> AsyncIterator[dict[str, Any]]:
    async for event, data in aiter_sse_frames(response):
        payload = _validate_sse_payload(event, data, path=path, required_by_type=required_by_type)
        yield payload
        if payload["type"] in terminal:
            return
