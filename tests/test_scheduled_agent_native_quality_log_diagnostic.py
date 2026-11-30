"""Read-only diagnostic coverage for escaped native job log errors."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from email.message import Message
from http.client import HTTPResponse
from io import BytesIO
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, Request, build_opener
from urllib.response import addinfourl

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_checkin import checkin_title

_REPO = "owner/repo"
_CREDENTIAL = "secret-authorization"
_BODY = b"secret-response-body"
_MESSAGE = "secret-exception-message"
_JOB = 750
_API = f"https://api.github.com/repos/{_REPO}/actions/jobs/{_JOB}/logs"
_REVISION = "a" * 40
_QUALITY = "b" * 40
_CREATED = "2026-09-03T03:45:00Z"


@pytest.mark.parametrize(
    "case,detail,bucket",
    [
        ("api", ("750", "403", "api-endpoint", "http-error"), "http-403"),
        ("first-party-redirect", ("750", "404", "redirect-download", "http-error"), "http-404"),
        ("signed-redirect", ("750", "451", "redirect-download", "http-error"), "http-other"),
        ("redirect-rejected", ("750", "302", "unknown", "http-error"), "http-other"),
        ("malformed-terminal-url", ("750", "451", "unknown", "http-error"), "http-other"),
        ("http-no-url", ("750", "429", "unknown", "http-error"), "http-429"),
        ("timeout", ("750", "na", "unknown", "timeout"), "timeout"),
        ("success", None, None),
    ],
)
def test_native_quality_read_detail_only_reports_escaping_job_log_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
    detail: tuple[str, str, str, str] | None,
    bucket: str | None,
) -> None:
    requests: list[Request] = []
    response = BytesIO(_BODY)
    headers = Message()
    headers["x-secret"] = "secret-response-header"
    expected_error: Exception | None = None
    if case == "timeout":
        expected_error = URLError(TimeoutError(_MESSAGE))
    elif case != "success":
        url, status = {
            "api": (_API, 403),
            "first-party-redirect": (
                "https://api.github.com/temporary?token=secret-signed-url",
                404,
            ),
            "signed-redirect": (
                "https://storage.example.invalid/raw?token=secret-signed-url",
                451,
            ),
            "redirect-rejected": (
                "https://storage.example.invalid/not-visited?token=secret-signed-url",
                302,
            ),
            "http-no-url": ("", 429),
            "malformed-terminal-url": ("https://[bad-host?secret-signed-url", 451),
        }[case]
        expected_error = HTTPError(url, status, _MESSAGE, headers, response)

    def urlopen(request: Request, *, timeout: int) -> BytesIO:
        assert timeout == 30
        requests.append(request)
        if expected_error is not None:
            raise expected_error
        return BytesIO(b"native_quality_plan=none\n")

    monkeypatch.setattr(bridge, "urlopen", urlopen)

    def comment(source: int) -> dict[str, object]:
        return {
            "id": source,
            "issue_url": f"https://api.github.com/repos/{_REPO}/issues/9",
            "body": bridge.render_dispatch_request(bridge.DispatchRequest(_CREATED)),
            "created_at": _CREATED,
            "updated_at": _CREATED,
            "user": {"login": "owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }

    def run(number: int, source: int, active: bool) -> dict[str, object]:
        return {
            "id": number,
            "run_attempt": 1,
            "head_sha": _REVISION,
            "head_branch": "main",
            "repository": {"full_name": _REPO},
            "head_repository": {"full_name": _REPO},
            "event": "issue_comment",
            "path": ".github/workflows/scheduled-agent-bridge.yml",
            "display_title": bridge.render_dispatch_run_name(source),
            "created_at": _CREATED,
            "status": "in_progress" if active else "completed",
            "conclusion": None if active else "success",
        }

    old, own = run(75, 90, False), run(77, 91, True)
    steps = [
        {"name": name, "number": index, "status": "completed", "conclusion": "success"}
        for index, name in enumerate(
            (
                "Check out authoritative default branch",
                "Record exact checked-out default-branch revision",
                "Plan exact correlated machine dispatch decision",
                "Upload exact run-scoped machine dispatch result",
            ),
            1,
        )
    ]

    def read(repository: str, token: str, path: str) -> object:
        assert (repository, token) == (_REPO, _CREDENTIAL)
        if path == "":
            return {"full_name": _REPO, "default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/9":
            return {"number": 9, "title": checkin_title(date(2026, 9, 3)), "labels": []}
        endpoints = {
            "issues/comments": [comment(90), comment(91)],
            "issues/comments/90": comment(90),
            "issues/comments/91": comment(91),
            "contents/.github/workflows/quality.yml": {
                "type": "file",
                "path": ".github/workflows/quality.yml",
                "sha": _QUALITY,
            },
            "actions/workflows/quality.yml/runs": {"total_count": 0, "workflow_runs": []},
            "actions/workflows/scheduled-agent-bridge.yml/runs": {
                "total_count": 2,
                "workflow_runs": [old, own],
            },
            "actions/runs/75/attempts/1": old,
            "actions/runs/77/attempts/1": own,
            "actions/runs/75/attempts/1/jobs": {
                "total_count": 1,
                "jobs": [
                    {
                        "id": _JOB,
                        "run_id": 75,
                        "run_attempt": 1,
                        "name": "bridge",
                        "head_sha": _REVISION,
                        "status": "completed",
                        "conclusion": "success",
                        "steps": steps,
                    }
                ],
            },
        }
        return endpoints[urlsplit(path).path]

    result = bridge.plan_native_quality_verification(
        _REPO,
        _CREDENTIAL,
        revision=_REVISION,
        branch="main",
        workflow_blob=_QUALITY,
        obligation_id="c" * 64,
        accepted_at="2026-09-03T03:44:00Z",
        current_revision=_REVISION,
        default_branch="main",
        request_comment_id=91,
        run_id=77,
        run_attempt=1,
        read=read,
        log_read=bridge._github_job_log,
    )
    assert len(requests) == 1
    request = requests[0]
    assert request.get_method() == "GET"
    assert request.full_url == _API
    assert dict(request.header_items()) == {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {_CREDENTIAL}",
        "X-github-api-version": "2022-11-28",
    }
    assert response.tell() == 0
    assert result.outcome == ("NO_VERDICT" if case == "success" else "INDETERMINATE")
    assert (result.call is not None) == (case == "success")
    assert result.read_context == (("job-log", "prior-attempts", bucket) if bucket else None)
    actual = getattr(result, "read_detail", None)
    emitted = repr(actual) + repr(result) + "\n".join(capsys.readouterr())
    assert "secret-" not in emitted
    assert actual == detail

    if expected_error is not None:
        with pytest.raises(type(expected_error)) as raised:
            bridge._github_job_log(_REPO, _CREDENTIAL, _JOB)
        assert raised.value is expected_error


@pytest.mark.parametrize(
    "terminal,hop",
    [
        (_API, "api-endpoint"),
        ("https://api.github.com/temporary?token=secret-first-party", "redirect-download"),
        ("https://storage.example.invalid/raw?token=secret-signed-url", "redirect-download"),
    ],
)
def test_native_quality_log_http_error_reports_terminal_url_without_altering_redirect(
    monkeypatch: pytest.MonkeyPatch, terminal: str, hop: str
) -> None:
    """Exercise actual urllib redirect/error handlers with only HTTP I/O modeled."""
    exchanges: list[str] = []
    open_requests: list[tuple[Request, int]] = []

    class MemoryHTTPS(HTTPSHandler):
        def https_open(self, request: Request) -> HTTPResponse:
            exchanges.append(request.full_url)
            headers = Message()
            if len(exchanges) == 1:
                assert request.full_url == _API
                headers["Location"] = terminal
                code, message = 302, "Found"
            else:
                assert request.full_url == terminal
                code, message = 451, _MESSAGE
            response = addinfourl(BytesIO(_BODY), headers, request.full_url, code)
            response.msg = message  # type: ignore[attr-defined]
            return cast(HTTPResponse, response)

    opener = build_opener(MemoryHTTPS())

    def urlopen(request: Request, *, timeout: int) -> object:
        open_requests.append((request, timeout))
        return opener.open(request, timeout=timeout)

    monkeypatch.setattr(bridge, "urlopen", urlopen)
    with pytest.raises(HTTPError) as raised:
        bridge._github_job_log(_REPO, _CREDENTIAL, _JOB)
    assert exchanges == [_API, terminal]
    assert len(open_requests) == 1
    request, timeout = open_requests[0]
    assert timeout == 30 and request.get_method() == "GET" and request.full_url == _API
    assert raised.value.url == terminal and raised.value.fp is not None
    detail = bridge._native_job_log_read_detail(_REPO, _JOB, raised.value, "http-other")
    assert detail == ("750", "451", hop, "http-error")
    assert "secret-" not in repr(detail)


@pytest.mark.parametrize("reuse_exception", [False, True])
def test_native_quality_log_detail_binds_only_the_escaping_exception_and_its_unique_job(
    monkeypatch: pytest.MonkeyPatch, reuse_exception: bool
) -> None:
    other_job = _JOB + 1
    swallowed = HTTPError(_API, 451, _MESSAGE, Message(), BytesIO(_BODY))
    escaping = (
        swallowed
        if reuse_exception
        else HTTPError(
            f"https://api.github.com/repos/{_REPO}/actions/jobs/{other_job}/logs",
            451,
            _MESSAGE,
            Message(),
            BytesIO(_BODY),
        )
    )

    def log_read(repository: str, credential: str, job_id: int) -> str:
        assert (repository, credential) == (_REPO, _CREDENTIAL)
        raise swallowed if job_id == _JOB else escaping

    def history(
        *_args: object, log_read: Callable[[str, str, int], str], **_kwargs: object
    ) -> None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(log_read, _REPO, _CREDENTIAL, _JOB)
            second = pool.submit(log_read, _REPO, _CREDENTIAL, other_job)
            with pytest.raises(HTTPError) as caught:
                first.result()
            assert caught.value is swallowed
            second.result()

    def read(repository: str, credential: str, path: str) -> object:
        assert (repository, credential) == (_REPO, _CREDENTIAL)
        if path == "":
            return {"full_name": _REPO, "default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        file = ".github/workflows/quality.yml"
        assert urlsplit(path).path == f"contents/{file}"
        return {"type": "file", "path": file, "sha": _QUALITY}

    monkeypatch.setattr(bridge, "read_native_quality_history", history)
    result = bridge.plan_native_quality_verification(
        _REPO,
        _CREDENTIAL,
        revision=_REVISION,
        branch="main",
        workflow_blob=_QUALITY,
        obligation_id="c" * 64,
        accepted_at="2026-09-03T03:44:00Z",
        current_revision=_REVISION,
        default_branch="main",
        request_comment_id=91,
        run_id=77,
        run_attempt=1,
        read=read,
        log_read=log_read,
    )
    assert result.outcome == "INDETERMINATE" and result.call is None
    assert result.read_context == ("job-log", "ordinary-initial", "http-other")
    assert result.read_detail == (
        None if reuse_exception else (str(other_job), "451", "api-endpoint", "http-error")
    )


@pytest.mark.parametrize(
    "case",
    [
        "direct",
        "direct-error",
        "signed-download",
        "same-origin-signed",
        "signed-error",
        "redirect-chain",
    ],
)
def test_job_log_sends_api_bearer_only_to_original_request(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """The short-lived download URL, not the REST bearer, authorizes the download."""
    signed = "https://storage.example.invalid/log?signature=fixture-signed-query"
    same_origin = "https://api.github.com/fixture-download?signature=fixture-signed-query"
    urls = {
        "direct": [_API],
        "direct-error": [_API],
        "signed-download": [_API, signed],
        "signed-error": [_API, signed],
        "same-origin-signed": [_API, same_origin],
        "redirect-chain": [_API, same_origin, signed],
    }[case]
    seen: list[Request] = []
    open_timeouts: list[int] = []
    expected_terminal_status = {"direct-error": 401, "signed-error": 403}.get(case, 200)
    plaintext = "native_quality_plan=none\n"

    class DeliveryHTTPS(HTTPSHandler):
        def https_open(self, request: Request) -> HTTPResponse:
            index = len(seen)
            seen.append(request)
            headers = Message()
            if index < len(urls) - 1:
                code, message = 302, "Found"
                headers["Location"] = urls[index + 1]
            elif index and request.has_header("Authorization"):
                # Model a signed download endpoint that rejects an API bearer.
                code, message = 401, "Unexpected upstream Authorization"
            else:
                code, message = expected_terminal_status, "Terminal response"
            response = addinfourl(BytesIO(plaintext.encode()), headers, request.full_url, code)
            response.msg = message  # type: ignore[attr-defined]
            return cast(HTTPResponse, response)

    opener = build_opener(DeliveryHTTPS())

    def urlopen(request: Request, *, timeout: int) -> object:
        open_timeouts.append(timeout)
        return opener.open(request, timeout=timeout)

    monkeypatch.setattr(bridge, "urlopen", urlopen)
    status = 200
    try:
        received = bridge._github_job_log(_REPO, _CREDENTIAL, _JOB)
    except HTTPError as error:
        status, received = error.code, None

    assert [request.full_url for request in seen] == urls
    assert [request.get_method() for request in seen] == ["GET"] * len(urls)
    assert open_timeouts == [30]
    assert seen[0].get_header("Accept") == "application/vnd.github+json"
    assert seen[0].get_header("X-github-api-version") == "2022-11-28"
    assert seen[0].get_header("Authorization") == f"Bearer {_CREDENTIAL}"
    assert not any(request.has_header("Authorization") for request in seen[1:])
    assert status == expected_terminal_status
    assert received == (plaintext if status == 200 else None)
