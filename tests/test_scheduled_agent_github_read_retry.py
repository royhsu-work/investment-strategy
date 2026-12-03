"""GitHub REST retry requires positive rate-limit evidence, never write replay."""

from __future__ import annotations

import time
from collections.abc import Mapping
from contextlib import ExitStack
from email.message import Message
from http.client import HTTPResponse, IncompleteRead
from io import BytesIO
from socket import SHUT_WR, socketpair
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from investment_strategy import scheduled_agent_carrier as carrier

_NOW = 1_800_000_000
_URL = "https://api.github.com/repos/example/repo/issues?secret=query-private"
_PRIMARY_HINTS = {"X-RateLimit-Remaining": "0", "Retry-After": "7"}
_SECONDARY = b'{"message":"You have exceeded a secondary rate limit."}'


def _error(
    status: int, fields: Mapping[str, str | tuple[str, ...]], body: bytes = b"{}"
) -> HTTPError:
    headers = Message()
    for name, value in fields.items():
        for item in (value,) if isinstance(value, str) else value:
            headers[name] = item
    return HTTPError(_URL, status, "Forbidden", headers, BytesIO(body))


class _Transport:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, *errors: HTTPError) -> None:
        self.errors = errors
        self.delays: list[float] = []
        self.calls: list[tuple[str, float]] = []
        self.elapsed = 0.0
        monkeypatch.setattr(time, "time", lambda: _NOW + self.elapsed)
        monkeypatch.setattr(time, "monotonic", lambda: self.elapsed)

    def open(self, request: Request, *, timeout: float) -> BytesIO:
        assert 0 < timeout <= 30
        index = len(self.calls)
        self.calls.append((request.get_method(), self.elapsed))
        if index < len(self.errors):
            raise self.errors[index]
        return BytesIO(b'{"observed":"fresh"}')

    def wait(self, seconds: float) -> None:
        self.delays.append(seconds)
        self.elapsed += seconds

    def read(self) -> bytes:
        request = Request(_URL, headers={"Authorization": "Bearer request-private"})
        return carrier.github_read_bytes_with_retry(request, open_request=self.open, wait=self.wait)


@pytest.mark.parametrize(
    ("status", "headers", "body", "minimum_delays"),
    [
        pytest.param(
            403,
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(_NOW + 14)},
            b"{}",
            (14,),
            id="primary-reset",
        ),
        pytest.param(
            429,
            {"Retry-After": "7", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(_NOW + 14)},
            b"{}",
            (14,),
            id="both-primary-later",
        ),
        pytest.param(
            403,
            {
                "Retry-After": "19",
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(_NOW + 14),
            },
            b"{}",
            (19,),
            id="both-retry-after-later",
        ),
        pytest.param(403, {}, _SECONDARY, (60, 120), id="secondary-in-message"),
        pytest.param(429, {}, b"{}", (60, 120), id="bare-429"),
    ],
)
def test_recoverable_github_read_waits_for_server_and_returns_fresh_bytes(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    headers: dict[str, str],
    body: bytes,
    minimum_delays: tuple[int, ...],
) -> None:
    transport = _Transport(monkeypatch, *(_error(status, headers, body) for _ in minimum_delays))

    assert transport.read() == b'{"observed":"fresh"}'
    assert [method for method, _ in transport.calls] == ["GET"] * (len(minimum_delays) + 1)
    assert len(transport.delays) == len(minimum_delays)
    assert all(
        delay >= minimum for delay, minimum in zip(transport.delays, minimum_delays, strict=True)
    )


@pytest.mark.parametrize(
    ("status", "hints", "message"),
    [
        (403, {}, "unknown forbidden"),
        (403, {"X-RateLimit-Remaining": "42"}, "Resource not accessible by integration"),
        (403, {"X-RateLimit-Reset": str(_NOW + 14)}, "Branch protection rule"),
        (
            403,
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "invalid"},
            "API rate limit exceeded",
        ),
        pytest.param(
            403,
            {**_PRIMARY_HINTS, "X-RateLimit-Reset": str(_NOW + 14)},
            "Resource not accessible by integration",
            id="permission-despite-rate-headers",
        ),
        pytest.param(
            403,
            {**_PRIMARY_HINTS, "X-RateLimit-Reset": str(_NOW + 14)},
            "Branch protection rule",
            id="policy-despite-rate-headers",
        ),
        pytest.param(
            403, _PRIMARY_HINTS, "API rate limit exceeded", id="missing-reset-with-retry-after"
        ),
        pytest.param(
            403,
            {**_PRIMARY_HINTS, "X-RateLimit-Reset": "invalid"},
            "API rate limit exceeded",
            id="malformed-reset-with-retry-after",
        ),
        pytest.param(
            403,
            {**_PRIMARY_HINTS, "X-RateLimit-Reset": str(_NOW - 1)},
            "API rate limit exceeded",
            id="stale-reset-with-retry-after",
        ),
        pytest.param(
            403,
            {**_PRIMARY_HINTS, "X-RateLimit-Reset": (str(_NOW + 14), str(_NOW + 25))},
            "API rate limit exceeded",
            id="duplicate-reset-with-retry-after",
        ),
        (429, {"Retry-After": "3600"}, "You have exceeded a secondary rate limit."),
    ],
)
def test_github_read_never_retries_ambiguous_or_out_of_budget_and_preserves_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    status: int,
    hints: dict[str, str | tuple[str, ...]],
    message: str,
) -> None:
    headers = {"X-GitHub-Request-Id": "B127:0000:00AF", "Set-Cookie": "header-private", **hints}
    body = ('{"message":"' + message + '","other":"body-private"}').encode()
    original = _error(status, headers, body)
    transport = _Transport(monkeypatch, original)

    with pytest.raises(HTTPError) as failure:
        transport.read()

    assert failure.value is original
    assert failure.value.code == status
    assert failure.value.read() == body
    for name, value in headers.items():
        assert failure.value.headers.get_all(name) == (
            [value] if isinstance(value, str) else list(value)
        )
    assert transport.calls == [("GET", 0)]
    assert transport.delays == []
    output = capsys.readouterr()
    for secret in ("query-private", "request-private", "header-private", "body-private"):
        assert secret not in output.out + output.err + caplog.text


def test_github_read_bounds_rate_limited_attempts_and_total_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    errors = tuple(_error(429, {}, _SECONDARY) for _ in range(4))
    transport = _Transport(monkeypatch, *errors)

    with pytest.raises(HTTPError) as failure:
        transport.read()

    assert failure.value is errors[2]
    assert transport.calls == [("GET", 0), ("GET", 60), ("GET", 180)]
    assert transport.delays == [60, 120]


def test_github_rate_limit_wait_budget_is_not_reset_on_second_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = (_error(429, {"Retry-After": "100"}) for _ in range(2))
    transport = _Transport(monkeypatch, first, second)

    with pytest.raises(HTTPError) as failure:
        transport.read()

    assert failure.value is second
    assert transport.calls == [("GET", 0), ("GET", 100)]
    assert transport.delays == [100]


@pytest.mark.parametrize(
    "fragmented", [True, False], ids=["fragmented-permission", "complete-rate"]
)
def test_github_read_checks_complete_native_403_body_before_retry(
    monkeypatch: pytest.MonkeyPatch, fragmented: bool
) -> None:
    body = b'{"message":"Resource not accessible by integration"}' if fragmented else b"{}"
    split = 15 if fragmented else len(body)
    client, server = socketpair()
    with client, server:
        client.settimeout(1)
        server.sendall(
            b"HTTP/1.1 403 Forbidden\r\n"
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"X-RateLimit-Remaining: 0\r\n"
            + f"X-RateLimit-Reset: {_NOW + 14}\r\n\r\n".encode()
            + body[:split]
        )
        response = HTTPResponse(client)
        response.begin()
        original = HTTPError(_URL, 403, response.reason, response.headers, response)
        transport = _Transport(monkeypatch, original)

        if fragmented:
            with pytest.raises(HTTPError) as failure:
                transport.read()
            assert failure.value is original
            assert transport.calls == [("GET", 0)] and not transport.delays
            server.sendall(body[split:])
            assert failure.value.read() == body
        else:
            assert transport.read() == b'{"observed":"fresh"}'
            assert transport.calls == [("GET", 0), ("GET", 14)]
            assert transport.delays == [14]


class _ObservedResponse(HTTPResponse):
    # urllib.request sets url on the actual HTTPResponse it returns.
    url: str
    failure: IncompleteRead | None = None

    def read(self, amt: int | None = None, /) -> bytes:
        try:
            return super().read(amt)
        except IncompleteRead as exc:
            self.failure = exc
            raise


def _framed_response(
    stack: ExitStack, body: bytes, *, missing: int = 0, url: str = _URL, status: int = 200
) -> _ObservedResponse:
    client, server = socketpair()
    stack.enter_context(client)
    stack.enter_context(server)
    client.settimeout(1)
    server.sendall(
        f"HTTP/1.1 {status} Fixture\r\nContent-Length: {len(body) + missing}\r\n\r\n".encode()
        + body
    )
    server.shutdown(SHUT_WR)
    response = _ObservedResponse(client)
    stack.callback(response.close)
    response.begin()
    response.url = url
    return response


def test_github_read_retries_incomplete_success_bodies_and_returns_only_fresh_bytes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    partial = b"partial-body-private"
    whole = b'{"observed":"whole fresh response"}'
    request = Request(_URL, headers={"Authorization": "Bearer request-private"})
    calls: list[tuple[str, str]] = []
    delays: list[float] = []
    with ExitStack() as stack:
        responses = [
            _framed_response(stack, partial, missing=7),
            _framed_response(stack, partial, missing=6),
            _framed_response(stack, whole),
        ]

        def open_get(actual: Request, *, timeout: float) -> HTTPResponse:
            assert timeout == 30
            offset = len(calls)
            assert all(response.closed for response in responses[:offset])
            calls.append((actual.get_method(), actual.full_url))
            return responses[offset]

        assert (
            carrier.github_read_bytes_with_retry(request, open_request=open_get, wait=delays.append)
            == whole
        )
        assert all(response.closed for response in responses)
        assert responses[0].failure is not None and responses[0].failure.partial == partial
        assert responses[1].failure is not None and responses[1].failure.partial == partial

    assert calls == [("GET", _URL)] * 3
    assert delays == [0.25, 0.5]
    diagnostics = capsys.readouterr().err
    assert not any(
        secret in diagnostics
        for secret in ("partial-body-private", "query-private", "request-private")
    )


@pytest.mark.parametrize(
    ("request_url", "response_url", "status", "rate_wait", "attempts", "expected_delays"),
    [
        pytest.param(_URL, _URL, 200, False, 3, [0.25, 0.5], id="three-attempt-ceiling"),
        pytest.param(_URL, _URL, 200, True, 2, [180], id="remaining-budget-exhausted"),
        pytest.param(
            _URL,
            "https://api.github.com/repos/other/repo/issues",
            200,
            False,
            1,
            [],
            id="effective-url-changed",
        ),
        pytest.param(
            "https://api.github.com/rate_limit",
            "https://api.github.com/rate_limit",
            200,
            False,
            1,
            [],
            id="outside-repository-rest",
        ),
        pytest.param(_URL, _URL, 404, False, 1, [], id="not-a-success-response"),
    ],
)
def test_github_read_preserves_terminal_incomplete_read_and_does_not_expand_scope(
    request_url: str,
    response_url: str,
    status: int,
    rate_wait: bool,
    attempts: int,
    expected_delays: list[float],
) -> None:
    request = Request(request_url, method="GET")  # noqa: S310 - socketpair-only fixture
    calls: list[tuple[str, str]] = []
    delays: list[float] = []
    with ExitStack() as stack:
        responses = [
            _framed_response(stack, b"partial", missing=3, url=response_url, status=status)
            for _ in range(3)
        ]
        rate_error = _error(429, {"Retry-After": "180"})

        def open_get(actual: Request, *, timeout: float) -> HTTPResponse:
            assert timeout == 30
            offset = len(calls)
            calls.append((actual.get_method(), actual.full_url))
            if rate_wait and offset == 0:
                raise rate_error
            return responses[offset - int(rate_wait)]

        with pytest.raises(IncompleteRead) as failure:
            carrier.github_read_bytes_with_retry(request, open_request=open_get, wait=delays.append)

        assert failure.value is responses[attempts - 1 - int(rate_wait)].failure
        assert failure.value.partial == b"partial"
        assert failure.value.expected == 3

    assert calls == [("GET", request_url)] * attempts
    assert delays == expected_delays


def test_github_read_does_not_retry_incomplete_read_from_opener() -> None:
    failure = IncompleteRead(b"partial", 3)
    attempts: list[str] = []
    delays: list[float] = []

    def fail_before_response(actual: Request, *, timeout: float) -> HTTPResponse:
        assert timeout == 30
        attempts.append(actual.get_method())
        raise failure

    with pytest.raises(IncompleteRead) as observed:
        carrier.github_read_bytes_with_retry(
            Request(_URL), open_request=fail_before_response, wait=delays.append
        )

    assert observed.value is failure
    assert attempts == ["GET"] and not delays
