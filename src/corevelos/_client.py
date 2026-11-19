"""The one HTTP seam every SDK surface goes through.

A deliberately plain ``requests`` wrapper rather than a generated client:
the contract's schemas already describe every response, and the TS SDK
validates with those same schemas. Python has no zod, so the equivalent
guarantee here is lighter and honest about it: each call names the
documented top-level keys it needs, and a response missing one raises
``CorevelosContractError`` instead of handing the caller a half-parsed
dict. Wire drift is still loud; it is just checked at the points of use
rather than against a schema copy that could itself drift.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import unquote, urlencode, urlsplit

import requests

DEFAULT_BASE_URL = "https://api.corevelos.com"
DEFAULT_TIMEOUT_S = 60.0


class CorevelosApiError(Exception):
    """A control-plane failure, mapped rather than stringified.

    ``code`` is the service's own vocabulary (the same codes the REST errors
    and the PTY close codes carry), so a caller branches on ``error.code``
    the way they would on the HTTP API — ``quota_exceeded`` means "kill a
    sandbox first", not "try again".
    """

    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.name = "CorevelosApiError"
        self.status = status
        self.code = code
        self.details = details


class CorevelosContractError(Exception):
    """A response body that did not carry the documented shape."""

    def __init__(self, message: str, path: str, missing: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.name = "CorevelosContractError"
        self.path = path
        self.missing = tuple(missing)


class CorevelosClient:
    """One connection to the control plane: a base URL, a credential, a timeout."""

    def __init__(
        self,
        api_base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_s: Optional[float] = None,
    ) -> None:
        self.api_base_url = (
            api_base_url or os.environ.get("COREVELOS_API_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        base = urlsplit(self.api_base_url)
        loopback = base.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not base.hostname or base.username is not None or base.password is not None
                or base.query or base.fragment or "\\" in self.api_base_url
                or not (base.scheme == "https" or (loopback and base.scheme == "http"))):
            raise ValueError("Use an HTTPS Corevelos API URL. HTTP is allowed on loopback for development.")
        self._api_key = api_key if api_key is not None else os.environ.get("COREVELOS_API_KEY")
        self.timeout_s = DEFAULT_TIMEOUT_S if timeout_s is None else timeout_s
        if self._api_key is not None and len(self._api_key) == 0:
            raise ValueError(
                "Corevelos API key is set to an empty string. Pass a real key or unset it."
            )

    @property
    def bearer_token(self) -> Optional[str]:
        """The credential the PTY transport offers as a subprotocol (it cannot set headers)."""
        return self._api_key

    # ── internals ────────────────────────────────────────────────────────────

    def _url(self, path: str, query: Optional[Mapping[str, Any]]) -> str:
        if (not path.startswith("/") or path.startswith("//")
                or any(char in path for char in ("\\", "?", "#"))
                or any(ord(char) < 32 or ord(char) == 127 for char in path)
                or any(part in {".", ".."} for part in unquote(path).split("/"))):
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
        headers: dict[str, str] = {}
        if has_body:
            headers["content-type"] = "application/json"
        if self._api_key is not None:
            headers["authorization"] = f"Bearer {self._api_key}"
        if extra:
            headers.update(extra)
        return headers

    def _timeout(self) -> Optional[float]:
        # ``None`` is requests' "no timeout" — the Python spelling of Infinity.
        return None if self.timeout_s == math.inf else self.timeout_s

    # ── the three request shapes ─────────────────────────────────────────────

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
    ) -> Optional[dict[str, Any]]:
        """One JSON round trip. ``required`` names the documented top-level keys
        that must be present — the light contract check this SDK makes loud.
        ``extra_headers`` is merged over the client's own; it exists for
        ``Idempotency-Key``, which is a control-plane retry token and belongs
        in a header, not in the body the key is bound to."""
        response = requests.request(
            method,
            self._url(path, query),
            headers=self._headers(body is not None, extra_headers),
            data=None if body is None else json.dumps(body),
            timeout=self._timeout(),
            allow_redirects=False,
        )
        if expect_empty:
            if not 200 <= response.status_code < 300:
                raise _api_error(response, path)
            return None

        text = response.text
        if not 200 <= response.status_code < 300:
            raise _api_error(response, path)
        try:
            parsed: Any = json.loads(text) if text else None
        except ValueError:
            raise CorevelosContractError(f"Expected JSON from {path}", path) from None
        if not isinstance(parsed, dict):
            raise CorevelosContractError(f"Expected a JSON body from {path}, got none", path)
        missing = [key for key in required if key not in parsed]
        if missing:
            raise CorevelosContractError(
                f"Response from {path} is missing documented key(s): {', '.join(missing)}",
                path,
                missing,
            )
        return parsed

    def request_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, max_bytes: Optional[int] = None,
    ) -> bytes:
        """Binary GET (file download) — the one route whose body is not JSON."""
        if max_bytes is not None and (not isinstance(max_bytes, int) or max_bytes < 0):
            raise ValueError('max_bytes must be a nonnegative integer')
        response = requests.get(
            self._url(path, query), headers=self._headers(False), timeout=self._timeout(), stream=max_bytes is not None,
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300:
            raise _api_error(response, path)
        if max_bytes is None:
            return response.content
        try:
            chunks = []
            total = 0
            for chunk in response.iter_content(64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise CorevelosApiError(413, 'payload_too_large', 'File exceeds the client download byte budget')
                chunks.append(chunk)
            return b''.join(chunks)
        finally:
            response.close()

    def stream(self, path: str, *, query: Optional[Mapping[str, Any]] = None,
               method: str = "GET", body: Any = None) -> requests.Response:
        """Opens a server-sent event stream: the authenticated raw response,
        body unread. No timeout is applied — a stream's lifetime is the
        caller's, not a per-request budget, and a keepalive-disciplined feed
        can legitimately outlive any default. A non-2xx answer raises the
        usual ``CorevelosApiError`` before any frames exist. Close the
        response when done (the generator helpers in ``_sse`` do)."""
        response = requests.request(
            method,
            self._url(path, query),
            headers={**self._headers(body is not None), "accept": "text/event-stream"},
            data=None if body is None else json.dumps(body),
            stream=True,
            timeout=(self._timeout(), None),
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300:
            raise _api_error(response, path)
        return response

    def upload_bytes(
        self, path: str, *, query: Optional[Mapping[str, Any]] = None, data: bytes = b""
    ) -> None:
        """Binary POST (file upload) — ``application/octet-stream``; the route's
        own ceiling enforces the size."""
        response = requests.post(
            self._url(path, query),
            headers={**self._headers(False), "content-type": "application/octet-stream"},
            data=data,
            timeout=self._timeout(),
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300:
            raise _api_error(response, path)


def _api_error(response: requests.Response, path: str, parsed: Any = None) -> CorevelosApiError:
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
        )
    # An error body that is not the error shape (a proxy's HTML, an empty 502)
    # is still an error; it just cannot be branched on by code.
    return CorevelosApiError(
        response.status_code,
        "unknown_error",
        f"Control plane answered {response.status_code} with an unrecognized body.",
    )
