"""HTTP transport layer for both sync (``CorevelosClient``) and async
(``AsyncCorevelosClient``) Corevelos SDK clients.

Built on ``httpx`` with high-concurrency connection pooling
(``max_connections=300``, ``max_keepalive_connections=100`` by default) and
automatic jittered exponential backoff on transient ``429`` / ``503`` responses
that respects the server's ``Retry-After`` header.
"""
from __future__ import annotations

import asyncio
from email.utils import parsedate_to_datetime
import json
import math
import os
import random
import time
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import unquote, urlencode, urlsplit

import httpx

DEFAULT_BASE_URL = "https://api.corevelos.com"
DEFAULT_TIMEOUT_S = 60.0
DEFAULT_MAX_CONNECTIONS = 300
DEFAULT_MAX_KEEPALIVE_CONNECTIONS = 100
DEFAULT_MAX_RETRIES = 4
DEFAULT_RETRY_BASE_DELAY_S = 0.25
DEFAULT_RETRY_MAX_DELAY_S = 15.0
DEFAULT_SDK_CLIENT_TAG = "corevelos-sdk-py/1.10.0"

_SAFE_RETRY_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "DELETE"})


def parse_retry_after_ms(header: Optional[str]) -> Optional[int]:
    """Parses an HTTP ``Retry-After`` header (seconds or HTTP-date) into milliseconds."""
    if not header:
        return None
    raw = header.strip()
    if not raw:
        return None
    if raw.isdigit():
        return max(0, int(raw) * 1000)
    try:
        secs = float(raw)
        if math.isfinite(secs) and secs >= 0:
            return int(secs * 1000)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        delta_ms = int((dt.timestamp() - time.time()) * 1000)
        return max(0, delta_ms)
    except (TypeError, ValueError):
        return None


class CorevelosApiError(Exception):
    """A control-plane failure, mapped rather than stringified.

    ``code`` is the service's own vocabulary (the same codes the REST errors
    and the PTY close codes carry), so a caller branches on ``error.code``
    the way they would on the HTTP API.
    """

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Any = None,
        retry_after_ms: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.name = "CorevelosApiError"
        self.status = status
        self.code = code
        self.details = details
        self.retry_after_ms = retry_after_ms


class CorevelosContractError(Exception):
    """A response body that did not carry the documented shape."""

    def __init__(self, message: str, path: str, missing: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.name = "CorevelosContractError"
        self.path = path
        self.missing = tuple(missing)


def _is_retryable_api_error(error: CorevelosApiError) -> bool:
    if error.status == 503:
        if isinstance(error.details, dict) and error.details.get("retryable") is False:
            return False
        return True
    if error.status == 429:
        if error.code == "quota_exceeded":
            return isinstance(error.details, dict) and error.details.get("retryable") is True
        return True
    return False


def _compute_retry_delay_s(
    attempt: int,
    retry_after_ms: Optional[int],
    base_delay_s: float,
    max_delay_s: float,
) -> float:
    if retry_after_ms is not None and retry_after_ms > 0:
        return min(max_delay_s, (retry_after_ms / 1000.0) + random.uniform(0.0, 0.2))
    exp = base_delay_s * (2 ** attempt)
    jitter = random.uniform(0.0, max(0.05, exp * 0.25))
    return min(max_delay_s, exp + jitter)


def _has_idempotency_key(headers: Optional[Mapping[str, str]]) -> bool:
    if not headers:
        return False
    return any(k.lower() == "idempotency-key" for k in headers)


class _ClientBase:
    def __init__(
        self,
        api_base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_s: Optional[float] = None,
        *,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        max_keepalive_connections: int = DEFAULT_MAX_KEEPALIVE_CONNECTIONS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
        retry_max_delay_s: float = DEFAULT_RETRY_MAX_DELAY_S,
        client_tag: Optional[str] = None,
    ) -> None:
        self.api_base_url = (
            api_base_url or os.environ.get("COREVELOS_API_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        base = urlsplit(self.api_base_url)
        loopback = base.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not base.hostname
            or base.username is not None
            or base.password is not None
            or base.query
            or base.fragment
            or "\\" in self.api_base_url
            or not (base.scheme == "https" or (loopback and base.scheme == "http"))
        ):
            raise ValueError(
                "Use an HTTPS Corevelos API URL. HTTP is allowed on loopback for development."
            )
        self._api_key = api_key if api_key is not None else os.environ.get("COREVELOS_API_KEY")
        self.timeout_s = DEFAULT_TIMEOUT_S if timeout_s is None else timeout_s
        self.max_connections = max(1, int(max_connections))
        self.max_keepalive_connections = max(1, min(int(max_keepalive_connections), self.max_connections))
        self.max_retries = max(0, int(max_retries))
        self.retry_base_delay_s = max(0.01, float(retry_base_delay_s))
        self.retry_max_delay_s = max(self.retry_base_delay_s, float(retry_max_delay_s))
        self.client_tag = (client_tag or "").strip() or DEFAULT_SDK_CLIENT_TAG
        if self._api_key is not None and len(self._api_key) == 0:
            raise ValueError(
                "Corevelos API key is set to an empty string. Pass a real key or unset it."
            )

    @property
    def bearer_token(self) -> Optional[str]:
        """The credential the PTY transport offers as a subprotocol (it cannot set headers)."""
        return self._api_key

    def _url(self, path: str, query: Optional[Mapping[str, Any]]) -> str:
        if (
            not path.startswith("/")
            or path.startswith("//")
            or any(char in path for char in ("\\", "?", "#"))
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
            or any(part in {".", ".."} for part in unquote(path).split("/"))
        ):
            raise ValueError("Expected a relative Corevelos API path.")
        url = f"{self.api_base_url}{path}"
        if query:
            pairs = [(k, str(v)) for k, v in query.items() if v is not None]
            if pairs:
                url = f"{url}?{urlencode(pairs)}"
        return url

    def _headers(
        self, has_body: bool, extra: Optional[Mapping[str, str]] = None
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            "x-corevelos-client": self.client_tag,
            "user-agent": self.client_tag,
        }
        if has_body:
            headers["content-type"] = "application/json"
        if self._api_key is not None:
            headers["authorization"] = f"Bearer {self._api_key}"
        if extra:
            headers.update(extra)
        return headers

    def _timeout(self) -> Optional[float]:
        return None if self.timeout_s == math.inf else self.timeout_s

    def _limits(self) -> httpx.Limits:
        return httpx.Limits(
            max_connections=self.max_connections,
            max_keepalive_connections=self.max_keepalive_connections,
            keepalive_expiry=30.0,
        )


class CorevelosClient(_ClientBase):
    """Pooled synchronous connection to the Corevelos control plane."""

    def __init__(
        self,
        api_base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_s: Optional[float] = None,
        *,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        max_keepalive_connections: int = DEFAULT_MAX_KEEPALIVE_CONNECTIONS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
        retry_max_delay_s: float = DEFAULT_RETRY_MAX_DELAY_S,
        client_tag: Optional[str] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        super().__init__(
            api_base_url=api_base_url,
            api_key=api_key,
            timeout_s=timeout_s,
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
            max_retries=max_retries,
            retry_base_delay_s=retry_base_delay_s,
            retry_max_delay_s=retry_max_delay_s,
            client_tag=client_tag,
        )
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(
            limits=self._limits(),
            timeout=self._timeout(),
            follow_redirects=False,
        )

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "CorevelosClient":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def request(
        self,
        path: str,
        required: Sequence[str] = (),
        *,
        method: str = "GET",
        query: Optional[Mapping[str, Any]] = None,
        body: Any = None,
        expect_empty: bool = False,
        extra_headers: Optional[Mapping[str, str]] = None,
        retryable: Optional[bool] = None,
    ) -> Optional[dict[str, Any]]:
        """One JSON round trip with automatic Retry-After backoff on 429/503."""
        upper = method.upper()
        can_retry = (
            retryable
            if retryable is not None
            else (upper in _SAFE_RETRY_METHODS or _has_idempotency_key(extra_headers))
        )
        max_attempts = self.max_retries + 1 if can_retry else 1
        url = self._url(path, query)
        headers = self._headers(body is not None, extra_headers)
        content = None if body is None else json.dumps(body).encode("utf-8")

        for attempt in range(max_attempts):
            response = self._http.request(
                upper,
                url,
                headers=headers,
                content=content,
                timeout=self._timeout(),
            )
            if expect_empty:
                if not response.is_success:
                    err = _api_error(response, path)
                    if attempt + 1 < max_attempts and _is_retryable_api_error(err):
                        time.sleep(
                            _compute_retry_delay_s(
                                attempt, err.retry_after_ms, self.retry_base_delay_s, self.retry_max_delay_s
                            )
                        )
                        continue
                    raise err
                return None

            text = response.text
            parsed: Any
            try:
                parsed = json.loads(text) if text else None
            except ValueError:
                parsed = None
            if not response.is_success:
                err = _api_error(response, path, parsed)
                if attempt + 1 < max_attempts and _is_retryable_api_error(err):
                    time.sleep(
                        _compute_retry_delay_s(
                            attempt, err.retry_after_ms, self.retry_base_delay_s, self.retry_max_delay_s
                        )
                    )
                    continue
                raise err
            if parsed is None:
                raise CorevelosContractError(f"Expected a JSON body from {path}, got none", path)
            missing = [key for key in required if key not in parsed]
            if missing:
                raise CorevelosContractError(
                    f"Response from {path} is missing documented key(s): {', '.join(missing)}",
                    path,
                    missing,
                )
            return parsed
        raise RuntimeError(f"Exhausted retries for {path}")

    def request_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, max_bytes: Optional[int] = None,
    ) -> bytes:
        """Binary GET (file download) — the one route whose body is not JSON."""
        if max_bytes is not None and (not isinstance(max_bytes, int) or max_bytes < 0):
            raise ValueError("max_bytes must be a nonnegative integer")
        url = self._url(path, query)
        headers = self._headers(False)
        if max_bytes is None:
            response = self._http.get(url, headers=headers, timeout=self._timeout())
            if not response.is_success:
                raise _api_error(response, path)
            return response.content
        with self._http.stream("GET", url, headers=headers, timeout=self._timeout()) as response:
            if not response.is_success:
                response.read()
                raise _api_error(response, path)
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes(64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise CorevelosApiError(413, "payload_too_large", "File exceeds the client download byte budget")
                chunks.append(chunk)
            return b"".join(chunks)

    def stream(
        self,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        method: str = "GET",
        body: Any = None,
    ) -> httpx.Response:
        """Opens a server-sent event stream: the authenticated raw httpx.Response."""
        req = self._http.build_request(
            method.upper(),
            self._url(path, query),
            headers={**self._headers(body is not None), "accept": "text/event-stream"},
            content=None if body is None else json.dumps(body).encode("utf-8"),
            timeout=httpx.Timeout(connect=self._timeout(), read=None, write=self._timeout(), pool=self._timeout()),
        )
        response = self._http.send(req, stream=True)
        if not response.is_success:
            response.read()
            response.close()
            raise _api_error(response, path)
        return response

    def upload_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, data: bytes = b""
    ) -> None:
        """Binary POST (file upload) — ``application/octet-stream``."""
        response = self._http.post(
            self._url(path, query),
            headers={**self._headers(False), "content-type": "application/octet-stream"},
            content=data,
            timeout=self._timeout(),
        )
        if not response.is_success:
            raise _api_error(response, path)


class AsyncCorevelosClient(_ClientBase):
    """High-concurrency async connection to the Corevelos control plane.

    Defaults to ``max_connections=300``, ``max_keepalive_connections=100``, and
    automatic ``429``/``503`` retries with ``Retry-After`` + jittered backoff
    for parallel evals and RL rollouts.
    """

    def __init__(
        self,
        api_base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_s: Optional[float] = None,
        *,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        max_keepalive_connections: int = DEFAULT_MAX_KEEPALIVE_CONNECTIONS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
        retry_max_delay_s: float = DEFAULT_RETRY_MAX_DELAY_S,
        client_tag: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        super().__init__(
            api_base_url=api_base_url,
            api_key=api_key,
            timeout_s=timeout_s,
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
            max_retries=max_retries,
            retry_base_delay_s=retry_base_delay_s,
            retry_max_delay_s=retry_max_delay_s,
            client_tag=client_tag,
        )
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            limits=self._limits(),
            timeout=self._timeout(),
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> "AsyncCorevelosClient":
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        await self.aclose()

    async def request(
        self,
        path: str,
        required: Sequence[str] = (),
        *,
        method: str = "GET",
        query: Optional[Mapping[str, Any]] = None,
        body: Any = None,
        expect_empty: bool = False,
        extra_headers: Optional[Mapping[str, str]] = None,
        retryable: Optional[bool] = None,
    ) -> Optional[dict[str, Any]]:
        """One async JSON round trip with automatic Retry-After backoff on 429/503."""
        upper = method.upper()
        can_retry = (
            retryable
            if retryable is not None
            else (upper in _SAFE_RETRY_METHODS or _has_idempotency_key(extra_headers))
        )
        max_attempts = self.max_retries + 1 if can_retry else 1
        url = self._url(path, query)
        headers = self._headers(body is not None, extra_headers)
        content = None if body is None else json.dumps(body).encode("utf-8")

        for attempt in range(max_attempts):
            response = await self._http.request(
                upper,
                url,
                headers=headers,
                content=content,
                timeout=self._timeout(),
            )
            if expect_empty:
                if not response.is_success:
                    err = _api_error(response, path)
                    if attempt + 1 < max_attempts and _is_retryable_api_error(err):
                        await asyncio.sleep(
                            _compute_retry_delay_s(
                                attempt, err.retry_after_ms, self.retry_base_delay_s, self.retry_max_delay_s
                            )
                        )
                        continue
                    raise err
                return None

            text = response.text
            parsed: Any
            try:
                parsed = json.loads(text) if text else None
            except ValueError:
                parsed = None
            if not response.is_success:
                err = _api_error(response, path, parsed)
                if attempt + 1 < max_attempts and _is_retryable_api_error(err):
                    await asyncio.sleep(
                        _compute_retry_delay_s(
                            attempt, err.retry_after_ms, self.retry_base_delay_s, self.retry_max_delay_s
                        )
                    )
                    continue
                raise err
            if parsed is None:
                raise CorevelosContractError(f"Expected a JSON body from {path}, got none", path)
            missing = [key for key in required if key not in parsed]
            if missing:
                raise CorevelosContractError(
                    f"Response from {path} is missing documented key(s): {', '.join(missing)}",
                    path,
                    missing,
                )
            return parsed
        raise RuntimeError(f"Exhausted retries for {path}")

    async def request_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, max_bytes: Optional[int] = None
    ) -> bytes:
        if max_bytes is not None and (not isinstance(max_bytes, int) or max_bytes < 0):
            raise ValueError("max_bytes must be a nonnegative integer")
        url = self._url(path, query)
        headers = self._headers(False)
        if max_bytes is None:
            response = await self._http.get(url, headers=headers, timeout=self._timeout())
            if not response.is_success:
                raise _api_error(response, path)
            return response.content
        async with self._http.stream("GET", url, headers=headers, timeout=self._timeout()) as response:
            if not response.is_success:
                await response.aread()
                raise _api_error(response, path)
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes(64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise CorevelosApiError(413, "payload_too_large", "File exceeds the client download byte budget")
                chunks.append(chunk)
            return b"".join(chunks)

    async def stream(
        self,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        method: str = "GET",
        body: Any = None,
    ) -> httpx.Response:
        req = self._http.build_request(
            method.upper(),
            self._url(path, query),
            headers={**self._headers(body is not None), "accept": "text/event-stream"},
            content=None if body is None else json.dumps(body).encode("utf-8"),
            timeout=httpx.Timeout(connect=self._timeout(), read=None, write=self._timeout(), pool=self._timeout()),
        )
        response = await self._http.send(req, stream=True)
        if not response.is_success:
            await response.aread()
            await response.aclose()
            raise _api_error(response, path)
        return response

    async def upload_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, data: bytes = b""
    ) -> None:
        response = await self._http.post(
            self._url(path, query),
            headers={**self._headers(False), "content-type": "application/octet-stream"},
            content=data,
            timeout=self._timeout(),
        )
        if not response.is_success:
            raise _api_error(response, path)


def _api_error(response: httpx.Response, path: str, parsed: Any = None) -> CorevelosApiError:
    retry_after_ms = parse_retry_after_ms(response.headers.get("retry-after"))
    if parsed is None:
        text = response.text
        try:
            parsed = json.loads(text) if text else None
        except ValueError:
            parsed = None
    envelope = parsed if isinstance(parsed, dict) else None
    error = envelope.get("error") if envelope else None
    if isinstance(error, dict) and "code" in error and "message" in error:
        return CorevelosApiError(
            response.status_code,
            str(error["code"]),
            str(error["message"]),
            error.get("details"),
            retry_after_ms=retry_after_ms,
        )
    return CorevelosApiError(
        response.status_code,
        "unknown_error",
        f"Control plane answered {response.status_code} with an unrecognized body.",
        retry_after_ms=retry_after_ms,
    )
