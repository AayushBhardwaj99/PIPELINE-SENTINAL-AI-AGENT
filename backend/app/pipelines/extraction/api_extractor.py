"""Single-page GET for backend-owned endpoints. The caller supplies only an alias."""

import re
import socket
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.models.data_source import SourceType

from .base import Batch, Extractor
from .errors import (
    ExternalAPIAuthenticationError,
    ExternalAPIError,
    ExternalAPIRateLimitError,
    ExternalAPITimeoutError,
    ExtractionLimitError,
    InvalidSourceFormatError,
)
from .json_extractor import parse_records


class APIEndpoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    url: str = Field(repr=False)
    params: dict[str, str | int | bool] = Field(default_factory=dict, repr=False)
    authorization: SecretStr | None = Field(default=None, repr=False, exclude=True)
    records_path: str | None = None


def _destination(endpoint: APIEndpoint, *, allow_loopback: bool, mock: bool) -> httpx.URL:
    if any(c.isspace() or ord(c) < 32 for c in endpoint.url) or any(
        c in endpoint.url for c in ("\\", "@", "#", "?")
    ):
        raise ExternalAPIError("Invalid endpoint URL")
    url = httpx.URL(endpoint.url)
    if not url.host or url.userinfo or "%" in url.host:
        raise ExternalAPIError("Invalid endpoint host")
    for name in endpoint.params:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) or re.search(
            r"token|secret|password|auth|key|credential|signature", name, re.I
        ):
            raise ExternalAPIError("Expected non-sensitive query parameters")

    if allow_loopback and url.host in {"localhost", "127.0.0.1", "::1"}:
        if url.scheme not in {"http", "https"}:
            raise ExternalAPIError("Invalid local endpoint scheme")
        return url.copy_with(host="127.0.0.1") if url.host == "localhost" else url
    if url.scheme != "https" or url.port not in (None, 443):
        raise ExternalAPIError("A trusted HTTPS endpoint on port 443 is required")
    if url.host == "localhost" or url.host.endswith(".localhost"):
        raise ExternalAPIError("Local endpoints are disabled")
    if mock and url.host.endswith(".test"):
        return url  # Reserved names only go to an in-process HTTPX mock.

    # Validate every answer and connect to one numeric address. No second DNS lookup.
    answers = socket.getaddrinfo(url.raw_host, 443, type=socket.SOCK_STREAM)
    if not answers:
        raise ExternalAPIError("Endpoint lookup failed")
    for answer in answers:
        address = ip_address(answer[4][0])
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise ExternalAPIError("Destination is not a public address")
    return url.copy_with(host=answers[0][4][0])


def _response_data(response: httpx.Response, limit: int) -> bytes:
    status = response.status_code
    if status in (401, 403):
        raise ExternalAPIAuthenticationError("Access denied by upstream API", status_code=status)
    if status == 429:
        raise ExternalAPIRateLimitError("Upstream API rate limit reached", status_code=status)
    if status == 404:
        raise ExternalAPIError("Upstream resource not found", status_code=status)
    if status != 200:
        raise ExternalAPIError("Expected HTTP 200 from upstream API", status_code=status)
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise InvalidSourceFormatError("Compressed API responses are unsupported")
    length = response.headers.get("content-length")
    if length is not None:
        if not re.fullmatch(r"[0-9]+", length):
            raise ExternalAPIError("Invalid API response length")
        if int(length) > limit:
            raise ExtractionLimitError("API response byte limit exceeded")
    body = bytearray()
    for chunk in response.iter_bytes():
        if len(body) + len(chunk) > limit:
            raise ExtractionLimitError("API response byte limit exceeded")
        body.extend(chunk)
    return bytes(body)


@dataclass(frozen=True, kw_only=True)
class APIExtractor(Extractor):
    source_type = SourceType.REST_API
    endpoints: Mapping[str, APIEndpoint] = field(default_factory=dict, repr=False)
    allow_loopback: bool = False
    transport: httpx.MockTransport | None = field(default=None, repr=False)

    def _read(self, source: str | Path, batch: Batch) -> str:
        if not isinstance(source, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source):
            raise ExternalAPIError("Expected a trusted endpoint alias")
        endpoint = self.endpoints.get(source)
        if endpoint is None:
            raise ExternalAPIError("Unknown endpoint alias")
        if self.transport is not None and not isinstance(self.transport, httpx.MockTransport):
            raise ExternalAPIError("Only an HTTPX mock may replace the verified transport")
        try:
            data = self._get(endpoint)
        except (httpx.TimeoutException, TimeoutError):
            raise ExternalAPITimeoutError("Upstream API request timed out") from None
        except (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL):
            raise ExternalAPIError("Upstream API request failed") from None

        batch.metadata.update(http_status=200, response_bytes=len(data))
        parse_records(data, batch, endpoint.records_path)
        return source

    def _get(self, endpoint: APIEndpoint) -> bytes:
        destination = _destination(
            endpoint, allow_loopback=self.allow_loopback, mock=self.transport is not None
        )
        original = httpx.URL(endpoint.url)
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Host": original.netloc.decode("ascii"),
        }
        if endpoint.authorization is not None:
            token = endpoint.authorization.get_secret_value()
            if not token.isprintable() or not token.isascii() or not token.strip():
                raise ExternalAPIError("Invalid authorization configuration")
            headers["Authorization"] = token
        request = httpx.Request(
            "GET",
            destination,
            params=endpoint.params,
            headers=headers,
            extensions={
                "sni_hostname": original.raw_host.decode("ascii"),
                "timeout": httpx.Timeout(self.limits.timeout_seconds).as_dict(),
            },
        )
        # A single transport call has no redirect loop, cookie jar or client URL logging.
        transport = self.transport or httpx.HTTPTransport(verify=True, trust_env=False, retries=0)
        with transport, closing(transport.handle_request(request)) as response:
            return _response_data(response, self.limits.max_response_bytes)
