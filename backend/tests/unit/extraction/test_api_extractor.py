"""Single-page HTTP extraction using only in-process mock transports."""

import logging
import socket

import httpx
import pytest

from app.pipelines.extraction import APIEndpoint, ExtractionLimits, get_extractor
from app.pipelines.extraction.errors import (
    ExternalAPIAuthenticationError,
    ExternalAPIError,
    ExternalAPIRateLimitError,
    ExternalAPITimeoutError,
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)


@pytest.fixture(autouse=True)
def no_external_dns(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected DNS lookup")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def api(handler, *, url="https://billing.test/invoices", limits=None, local=False, **settings):
    endpoint = APIEndpoint(url=url, **settings)
    return get_extractor(
        "REST_API",
        endpoints={"billing": endpoint},
        transport=httpx.MockTransport(handler),
        limits=limits or ExtractionLimits(),
        allow_loopback=local,
    )


def no_request(request):
    pytest.fail("Blocked destination reached the transport")


def test_single_page_configured_request_and_exact_values():
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            200, content=b'{"data":{"invoices":[{"amt":1.00010}]},"next":"ignored"}'
        )

    extractor = api(
        respond,
        records_path="data.invoices",
        params={"page": 2, "vendor": "A & B"},
        authorization="Bearer example-only",
        limits=ExtractionLimits(timeout_seconds=2.5),
    )
    result = extractor.extract("billing")
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "GET"
    assert dict(request.url.params) == {"page": "2", "vendor": "A & B"}
    assert request.headers["Authorization"] == "Bearer example-only"
    assert request.headers["Accept-Encoding"] == "identity"
    assert request.extensions["timeout"]["read"] == 2.5
    assert result.metadata["http_status"] == 200
    assert result.records[0].raw_data == {"amt": "1.00010"}
    assert "example-only" not in repr(result) + repr(extractor)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, ExternalAPIAuthenticationError),
        (403, ExternalAPIAuthenticationError),
        (404, ExternalAPIError),
        (429, ExternalAPIRateLimitError),
        (500, ExternalAPIError),
        (503, ExternalAPIError),
        (204, ExternalAPIError),
        (206, ExternalAPIError),
        (302, ExternalAPIError),
        (307, ExternalAPIError),
    ],
)
def test_statuses_no_retries_or_redirects_and_no_secret_disclosure(status, error, caplog):
    caplog.set_level(logging.DEBUG)
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            status, content=b"private-body", headers={"Location": "https://next.test"}
        )

    extractor = api(respond, authorization="Bearer example-only")
    with pytest.raises(error) as exc:
        extractor.extract("billing")
    assert exc.value.status_code == status
    assert exc.value.code == error.code
    assert len(seen) == 1
    output = caplog.text + str(exc.value) + repr(extractor.endpoints["billing"])
    assert all(value not in output for value in ("example-only", "private-body", "billing.test"))


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (httpx.ConnectTimeout, ExternalAPITimeoutError),
        (httpx.ReadTimeout, ExternalAPITimeoutError),
        (httpx.ConnectError, ExternalAPIError),
        (httpx.ReadError, ExternalAPIError),
    ],
)
def test_transport_failures_have_safe_messages(failure, error):
    def fail(request):
        raise failure("private-message")

    with pytest.raises(error) as exc:
        api(fail).extract("billing")
    assert "private-message" not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.mark.parametrize(
    ("file", "error"),
    [
        ("invalid.json", InvalidSourceFormatError),
        ("unexpected_api.json", InvalidSourceStructureError),
    ],
)
def test_json_parser_errors(samples, file, error):
    with pytest.raises(error):
        api(
            lambda _: httpx.Response(200, content=(samples / file).read_bytes()),
            records_path="data.invoices",
        ).extract("billing")


@pytest.mark.parametrize(
    ("body", "limits"),
    [
        (b"[{},{}]", ExtractionLimits(max_records=1)),
        (b'[{"a":[]}]', ExtractionLimits(max_depth=2)),
        (b"[{}]", ExtractionLimits(max_response_bytes=3)),
    ],
)
def test_response_limits(body, limits):
    with pytest.raises(ExtractionLimitError):
        api(lambda _: httpx.Response(200, content=body), limits=limits).extract("billing")


def test_unknown_length_stream_stops_on_first_excess_chunk_and_closes():
    def chunks():
        yield b"["
        yield b"{}"
        pytest.fail("Extractor continued beyond the byte limit")

    response = httpx.Response(200, content=chunks())
    with pytest.raises(ExtractionLimitError):
        api(lambda _: response, limits=ExtractionLimits(max_response_bytes=2)).extract("billing")
    assert response.is_closed


def test_compression_is_refused_before_reading():
    response = httpx.Response(
        200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"")
    )
    with pytest.raises(InvalidSourceFormatError):
        api(lambda _: response).extract("billing")


@pytest.mark.parametrize(
    "url",
    [
        "http://billing.test",
        "https://billing.test:8080",
        "https://localhost",
        "https://user:private@billing.test",
        "https://billing.test#part",
        "https://billing.test?token=private",
        "file:///example",
        "https://billing.test/\n",
    ],
)
def test_invalid_destinations(url):
    with pytest.raises(ExternalAPIError) as exc:
        api(no_request, url=url).extract("billing")
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("alias", ["https://billing.test", "unknown", "../billing"])
def test_only_configured_aliases(alias):
    with pytest.raises(ExternalAPIError):
        api(no_request).extract(alias)


@pytest.mark.parametrize(
    "options",
    [
        {"params": {"access_token": "private"}},
        {"params": {"api-key": "private"}},
        {"authorization": "private\r\nHeader: injected"},
    ],
)
def test_credentials_only_in_a_valid_authorization_header(options):
    with pytest.raises(ExternalAPIError) as exc:
        api(no_request, **options).extract("billing")
    assert "private" not in str(exc.value)


def test_loopback_needs_explicit_development_option():
    def respond(request):
        assert request.url.host == "127.0.0.1"
        assert request.headers["Host"] == "localhost:8011"
        return httpx.Response(200, json=[])

    assert (
        api(respond, url="http://localhost:8011", local=True).extract("billing").record_count == 0
    )


def dns_answer(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "169.254.169.254", "10.1.2.3", "::1", "fc00::1", "::ffff:127.0.0.1", "224.0.0.1"],
)
def test_even_one_non_public_dns_answer_blocks_request(monkeypatch, ip):
    def mixed(*args, **kwargs):
        return [dns_answer("93.184.216.34"), dns_answer(ip)]

    monkeypatch.setattr(socket, "getaddrinfo", mixed)
    with pytest.raises(ExternalAPIError, match="public address"):
        api(no_request, url="https://billing.example").extract("billing")


def test_pin_address_keep_tls_and_host_names(monkeypatch):
    lookups = []

    def resolve(host, *args, **kwargs):
        lookups.append(host)
        return [dns_answer("93.184.216.34")]

    def respond(request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["Host"] == "billing.example"
        assert request.extensions["sni_hostname"] == "billing.example"
        return httpx.Response(200, content=b"[{}]")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    result = api(respond, url="https://billing.example").extract("billing")
    assert result.record_count == 1
    assert lookups == [b"billing.example"]
