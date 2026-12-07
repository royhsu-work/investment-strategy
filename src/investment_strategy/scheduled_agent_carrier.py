"""Bounded immutable plans for identity-sensitive external GitHub carriers."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from email.message import Message
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPResponse, IncompleteRead
from io import BufferedReader, BytesIO
from math import isfinite
from typing import Any, Literal, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from investment_strategy.scheduled_agent_wire import ApplicationDecisionRecord, LineWireContract

_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ARTIFACT_REDIRECT_HOST = re.compile(
    r"^(?:[a-z0-9-]+\.actions\.githubusercontent\.com|productionresultssa[0-9]+\.blob\.core\.windows\.net)$"
)
_MAX_CARRIER_ARTIFACT_BYTES = 65_536


def github_repository_api_url(repository: str, api_path: str) -> str:
    """Use the canonical repository root for empty and nonempty API paths."""

    root = f"https://api.github.com/repos/{repository}"
    relative = api_path.lstrip("/")
    return root if not relative else f"{root}/{relative}"


def create_exact_git_tree(
    write: Callable[..., object],
    *,
    base_tree_sha: str,
    elements: Sequence[Mapping[str, object]],
    label: str,
) -> str:
    """Create a Git tree with exact supplied entries; do not authorize any effect.

    All callers retain their own source, parent, blob and ref qualifications.
    A returned object SHA is not the materialization postcondition.
    """
    result = write(
        "git/trees",
        method="POST",
        payload={"base_tree": base_tree_sha, "tree": elements},
    )
    tree = result if isinstance(result, Mapping) else None
    sha = None if tree is None else tree.get("sha")
    if not isinstance(sha, str) or re.fullmatch(r"[0-9a-f]{40}", sha) is None:
        raise RuntimeError(f"{label} tree creation returned no SHA")
    return sha


def create_exact_git_commit(
    write: Callable[..., object],
    *,
    message: str,
    tree_sha: str,
    parents: list[str],
    label: str,
) -> str:
    """Construct one exact-parent commit; ref CAS and proof remain with Application."""
    result = write(
        "git/commits",
        method="POST",
        payload={"message": message, "tree": tree_sha, "parents": parents},
    )
    commit = result if isinstance(result, Mapping) else None
    sha = None if commit is None else commit.get("sha")
    if not isinstance(sha, str) or re.fullmatch(r"[0-9a-f]{40}", sha) is None:
        raise RuntimeError(f"{label} commit creation returned no SHA")
    return sha


@dataclass
class GitHubWriteObservation:
    """Counts for a single invocation. Responses do not prove postconditions."""

    calls: int = 0
    responses: int = 0
    git_calls: int = 0


_github_writes: ContextVar[GitHubWriteObservation | None] = ContextVar(
    "github_writes", default=None
)


@contextmanager
def observe_github_writes() -> Iterator[GitHubWriteObservation]:
    observation = GitHubWriteObservation()
    token = _github_writes.set(observation)
    try:
        yield observation
    finally:
        _github_writes.reset(token)


def github_write_bytes(
    request: Request,
    *,
    api_path: str,
    open_request: Callable[..., Any],
    git_mutation: bool = False,
) -> bytes:
    """Enter one write call without retrying, even if the response is lost."""
    observation = _github_writes.get()
    if observation is not None:
        observation.calls += 1
        if git_mutation or api_path.lstrip("/").startswith("git/"):
            observation.git_calls += 1
    try:
        response = open_request(request, timeout=30)
    except HTTPError:
        if observation is not None:
            observation.responses += 1
        raise
    if observation is not None:
        observation.responses += 1
    with response as body:
        return cast(bytes, body.read())


_GITHUB_GET_WAIT_BUDGET = 180.0
_GITHUB_ERROR_PREVIEW_BYTES = 4096
_GITHUB_REQUEST_ID = re.compile(r"[0-9A-F]{4}(?::[0-9A-F]{1,12}){2,4}")


def _github_rest_request_path(url: str | None) -> str | None:
    try:
        parsed = urlsplit(url or "")
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() not in (
        "api.github.com",
        "api.github.com:443",
    ):
        return None
    return parsed.path


def _github_error_header(error: HTTPError, key: str) -> str | None:
    headers = error.headers
    if isinstance(headers, Message):
        values = headers.get_all(key, [])
    elif isinstance(headers, Mapping):
        values = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == key.lower()]
    else:
        return None
    if not values:
        return None
    # An ambiguous advertised constraint is not grounds for an earlier retry.
    return values[0].strip() if len(values) == 1 and isinstance(values[0], str) else ""


def _github_integer_header(value: str | None) -> int | None:
    return int(value) if value is not None and re.fullmatch(r"[0-9]{1,10}", value) else None


def _github_retry_after(value: str | None, now: float) -> float | None:
    delta = _github_integer_header(value)
    if delta is not None:
        return float(delta)
    if value is None or len(value) > 64:
        return None
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is not None and isfinite(now):
            return max(0.0, deadline.timestamp() - now)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _github_error_message(error: HTTPError) -> str | None:
    """Recognize an empty or complete bounded body without consuming the original fp."""
    try:
        body = error.fp
        if isinstance(body, BytesIO):
            with body.getbuffer() as view:
                start = body.tell()
                if not 0 <= len(view) - start <= _GITHUB_ERROR_PREVIEW_BYTES:
                    return None
                raw = bytes(view[start:])
        elif isinstance(body, (HTTPResponse, BufferedReader)):
            length = _github_integer_header(_github_error_header(error, "Content-Length"))
            if (
                length is None
                or length > _GITHUB_ERROR_PREVIEW_BYTES
                or (isinstance(body, HTTPResponse) and body.length != length)
            ):
                return None
            if length == 0:
                return ""
            # peek is not required to fill its requested size. If even one byte
            # is unavailable, the observed prefix cannot rule out a denial.
            raw = body.peek(length)[:length]
            if len(raw) != length:
                return None
        else:
            return None
        if not raw:
            return ""
        document = json.loads(raw)
    except (OSError, ValueError, HTTPException, RecursionError):
        return None
    if not isinstance(document, Mapping):
        return None
    message = document.get("message", "")
    return message.casefold() if isinstance(message, str) else None


def _github_rate_delay(
    error: HTTPError, rate_retries: int
) -> tuple[str, float | None, int | None, int | None]:
    remaining_value = _github_error_header(error, "X-RateLimit-Remaining")
    remaining = _github_integer_header(remaining_value)
    reset = _github_integer_header(_github_error_header(error, "X-RateLimit-Reset"))
    message = _github_error_message(error) if error.code == 403 else ""
    if message is None:
        return "unknown", None, remaining, reset
    if message.startswith(("resource not accessible by", "must have admin rights")):
        return "access", None, remaining, reset
    if message.startswith(("branch protection", "protected branch", "repository rule violation")):
        return "policy", None, remaining, reset
    if remaining == 0:
        kind = "primary-limit"
    elif message.startswith("you have exceeded a secondary rate limit"):
        kind = "secondary-limit"
    elif error.code == 429:
        kind = "rate-limit"
    else:
        return "unknown", None, remaining, reset

    now = time.time()
    retry_value = _github_error_header(error, "Retry-After")
    retry = _github_retry_after(retry_value, now)
    if (retry_value is not None and retry is None) or (
        remaining_value is not None and remaining is None
    ):
        return kind, None, remaining, reset
    reset_wait = (
        reset - now
        if remaining == 0 and reset is not None and isfinite(now) and reset > now
        else None
    )
    if remaining == 0 and reset_wait is None:
        # Retry-After alone cannot establish the unknown primary reset floor.
        return kind, None, remaining, reset
    if retry is not None or reset_wait is not None:
        return kind, max(retry or 0.0, reset_wait or 0.0), remaining, reset
    return kind, 60.0 * (2**rate_retries), remaining, reset


def _log_github_get_rejection(
    error: HTTPError,
    request_path: str,
    *,
    kind: str,
    delay: float | None,
    retry: bool,
    remaining: int | None,
    reset: int | None,
) -> None:
    parts = request_path.strip("/").split("/")
    family = "other"
    if len(parts) >= 3 and parts[0] == "repos":
        family = (
            "repository"
            if len(parts) == 3
            else {
                "actions": "actions",
                "compare": "compare",
                "contents": "contents",
                "git": "git",
                "issues": "issues",
                "pulls": "pulls",
            }.get(parts[3], "other")
        )
    request_id = _github_error_header(error, "X-GitHub-Request-Id")
    safe_id = request_id if request_id and _GITHUB_REQUEST_ID.fullmatch(request_id) else "na"
    retry_after = _github_integer_header(_github_error_header(error, "Retry-After"))
    deferred = kind in ("primary-limit", "secondary-limit", "rate-limit")
    disposition = "retry" if retry else "defer" if deferred else "deny"
    with suppress(OSError, ValueError):
        print(
            f"github_get_http={error.code} family={family} kind={kind} disposition={disposition} "
            f"request_id={safe_id} remaining={remaining} reset={reset} "
            f"retry_after={retry_after} required_wait={delay}",
            file=sys.stderr,
        )


def github_read_bytes_with_retry(
    request: Request,
    *,
    open_request: Callable[..., Any],
    wait: Callable[[float], None],
) -> bytes:
    """Retry bounded transient GitHub GET reads, never an unknown write.

    This transport operation cannot authorize a repository effect or a
    successor Action. Each consumer still qualifies the fresh response.
    """

    if request.get_method() != "GET":
        raise ValueError("GitHub transient retry only supports GET")
    waited = 0.0
    rate_retries = 0
    delay: float | None
    for attempt in range(3):
        try:
            with open_request(request, timeout=30) as response:
                try:
                    return cast(bytes, response.read())
                except IncompleteRead:
                    # Retire the truncated response before asking for a whole
                    # response from the same repository REST resource.
                    parts = (_github_rest_request_path(request.full_url) or "").split("/", 4)
                    status = getattr(response, "status", None)
                    if (
                        len(parts) < 4
                        or parts[1] != "repos"
                        or _REPOSITORY.fullmatch("/".join(parts[2:4])) is None
                        or getattr(response, "url", None) != request.full_url
                        or not isinstance(status, int)
                        or not 200 <= status < 300
                    ):
                        raise
                    delay = 0.25 * (2**attempt)
                    retry = attempt < 2 and delay <= _GITHUB_GET_WAIT_BUDGET - waited
                    disposition = "retry" if retry else "exhausted"
                    with suppress(OSError, ValueError):
                        print(
                            f"github_get_body=incomplete disposition={disposition} "
                            f"attempt={attempt + 1}",
                            file=sys.stderr,
                        )
                    if not retry:
                        raise
        except HTTPError as exc:
            if exc.code in {500, 502, 503, 504}:
                delay = 0.25 * (2**attempt)
                retry = attempt < 2 and delay <= _GITHUB_GET_WAIT_BUDGET - waited
            elif (
                type(exc.code) is int
                and exc.code in (403, 429)
                and (
                    (request_path := _github_rest_request_path(request.full_url)) is not None
                    and _github_rest_request_path(exc.geturl()) is not None
                )
            ):
                kind, delay, remaining, reset = _github_rate_delay(exc, rate_retries)
                retry = (
                    attempt < 2 and delay is not None and delay <= _GITHUB_GET_WAIT_BUDGET - waited
                )
                _log_github_get_rejection(
                    exc,
                    request_path,
                    kind=kind,
                    delay=delay,
                    retry=retry,
                    remaining=remaining,
                    reset=reset,
                )
                rate_retries += 1
            else:
                raise
            if not retry or delay is None:
                # Terminal errors and their body remain the consumer's to read/close.
                raise
            with suppress(OSError, ValueError):
                exc.close()
        wait(delay)
        waited += delay
    raise RuntimeError("GitHub GET retry exhausted without a response")


def github_comment_has_app_provenance(
    comment: Mapping[str, object], *, actor: str, app_slug: str
) -> bool:
    """Qualify GitHub App authorship alone, not Human or workflow authority."""

    user = comment.get("user")
    app = comment.get("performed_via_github_app")
    return (
        isinstance(user, Mapping)
        and user.get("login") == actor
        and isinstance(app, Mapping)
        and app.get("slug") == app_slug
    )


def github_original_request_matches(
    comment: Mapping[str, object],
    record: ApplicationDecisionRecord,
    repository: str,
) -> bool:
    """Verify immutable request bytes and exact connector provenance, not authority."""

    body = comment.get("body")
    return (
        comment.get("id") == record.request_comment_id
        and isinstance(body, str)
        and github_comment_has_app_provenance(
            comment, actor=repository.split("/", 1)[0], app_slug="chatgpt-codex-connector"
        )
        and hashlib.sha256(body.encode()).hexdigest() == record.request_body_sha256
    )


def github_paginated_mappings(
    repository: str,
    token: str,
    api_path: str,
    *,
    read: Callable[[str, str, str], object],
    incomplete_error: str,
    malformed_error: str,
) -> tuple[Mapping[str, object], ...]:
    """Read all mapping pages; an invalid page never yields partial evidence.

    The caller owns the endpoint, credentials and meaning of the returned
    observations. Page traversal is a reusable transport/shape operation.
    """

    items: list[Mapping[str, object]] = []
    page = 1
    separator = "&" if "?" in api_path else "?"
    while True:
        decoded = read(
            repository,
            token,
            f"{api_path}{separator}per_page=100&page={page}",
        )
        if not isinstance(decoded, list):
            raise RuntimeError(incomplete_error)
        current: list[Mapping[str, object]] = []
        for item in decoded:
            if not isinstance(item, Mapping):
                raise RuntimeError(malformed_error)
            current.append(cast(Mapping[str, object], item))
        items.extend(current)
        if len(current) < 100:
            return tuple(items)
        page += 1


@dataclass(frozen=True)
class _QualifiedJobsPage:
    total_count: int
    jobs: tuple[Mapping[str, object], ...]
    ids: frozenset[int]


@dataclass(frozen=True)
class QualifiedApplicationJob:
    """Immutable fields used to prove one attempt's Application job effects."""

    id: int
    status: str | None
    conclusion: str | None
    steps: tuple[tuple[str | None, str | None], ...] | None


@dataclass(frozen=True)
class QualifiedApplicationJobs:
    """Exhaustive inventory and canonical apply cardinality, not a run verdict."""

    total_count: int
    apply_jobs: tuple[QualifiedApplicationJob, ...]

    @property
    def single_apply(self) -> QualifiedApplicationJob | None:
        return self.apply_jobs[0] if len(self.apply_jobs) == 1 else None


def _valid_job_identity(job: Mapping[str, object], *, run_id: int, run_attempt: int) -> bool:
    """Admit only a positive, named job on the requested run and attempt."""

    job_id, name = job.get("id"), job.get("name")
    if type(job_id) is not int or job_id <= 0 or not isinstance(name, str) or not name:
        return False
    attempt, parent_run = job.get("run_attempt", run_attempt), job.get("run_id", run_id)
    return (
        type(attempt) is int
        and attempt == run_attempt
        and type(parent_run) is int
        and parent_run == run_id
    )


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _application_jobs_contract(jobs: tuple[Mapping[str, object], ...]) -> QualifiedApplicationJobs:
    """Pure projection after exhaustive identity-qualified GETs; never a write license."""

    apply_jobs: list[QualifiedApplicationJob] = []
    for job in jobs:
        if job["name"] != "apply":
            continue
        raw_steps = job.get("steps")
        steps: tuple[tuple[str | None, str | None], ...] | None = None
        if isinstance(raw_steps, list) and all(isinstance(step, Mapping) for step in raw_steps):
            steps = tuple(
                (_optional_text(step.get("name")), _optional_text(step.get("conclusion")))
                for step in raw_steps
            )
        apply_jobs.append(
            QualifiedApplicationJob(
                id=cast(int, job["id"]),
                status=_optional_text(job.get("status")),
                conclusion=_optional_text(job.get("conclusion")),
                steps=steps,
            )
        )
    return QualifiedApplicationJobs(len(jobs), tuple(sorted(apply_jobs, key=lambda job: job.id)))


def _qualified_jobs_page(
    observed: object, *, run_id: int, run_attempt: int
) -> _QualifiedJobsPage | None:
    """Pure page contract; no partial or cross-attempt job qualifies."""

    if not isinstance(observed, Mapping):
        return None
    count, raw_jobs = observed.get("total_count"), observed.get("jobs")
    if type(count) is not int or count < 0 or not isinstance(raw_jobs, list):
        return None
    if len(raw_jobs) > 100 or any(not isinstance(job, Mapping) for job in raw_jobs):
        return None
    jobs = tuple(cast(Mapping[str, object], job) for job in raw_jobs)
    if any(not _valid_job_identity(job, run_id=run_id, run_attempt=run_attempt) for job in jobs):
        return None
    unique_ids = frozenset(cast(int, job["id"]) for job in jobs)
    return _QualifiedJobsPage(count, jobs, unique_ids) if len(unique_ids) == len(jobs) else None


def github_complete_job_inventory(
    repository: str,
    token: str,
    *,
    run_id: int,
    run_attempt: int,
    read: Callable[[str, str, str], object],
) -> tuple[Mapping[str, object], ...] | None:
    """Read one exhaustive Actions job inventory without dropping job evidence.

    A short page cannot prove the absence of another job. Every page
    must carry the same authoritative total_count. An attempt-specific endpoint
    binds the job inventory to the exact attempt even when GitHub omits the
    optional per-job run_attempt; IDs must be unique across pages.
    """

    if type(run_id) is not int or run_id <= 0 or type(run_attempt) is not int or run_attempt <= 0:
        return None
    jobs: list[Mapping[str, object]] = []
    seen_ids: set[int] = set()
    total: int | None = None
    page = 0
    attempt_path = f"actions/runs/{run_id}/attempts/{run_attempt}/jobs"
    while True:
        try:
            response = read(
                repository,
                token,
                (attempt_path if page == 0 else f"{attempt_path}?per_page=100&page={page}"),
            )
        except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            return None
        qualified = _qualified_jobs_page(response, run_id=run_id, run_attempt=run_attempt)
        if qualified is None:
            return None
        if total is None:
            total = qualified.total_count
        if (
            qualified.total_count != total
            or len(jobs) + len(qualified.jobs) > total
            or not seen_ids.isdisjoint(qualified.ids)
        ):
            return None
        seen_ids.update(qualified.ids)
        # Each job is already bound to this attempt by the endpoint and page checks.
        # Carry that identity to consumers even when the job omits the optional field.
        jobs.extend({**job, "run_attempt": run_attempt} for job in qualified.jobs)
        if len(jobs) == total:
            return tuple(jobs)
        if page == 0:
            # The default 30-item response was incomplete. Restart from an
            # explicit 100-item first page, never treating it as page 1 of a
            # different page size.
            jobs.clear()
            seen_ids.clear()
            page = 1
            continue
        if len(qualified.jobs) != 100:
            return None
        page += 1


def github_complete_run_jobs(
    repository: str,
    token: str,
    *,
    run_id: int,
    run_attempt: int,
    read: Callable[[str, str, str], object],
) -> QualifiedApplicationJobs | None:
    """Project the complete attempt inventory onto the existing Application contract."""

    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=run_attempt, read=read
    )
    return None if jobs is None else _application_jobs_contract(jobs)


def github_run_artifact_inventory(
    payload: object,
) -> tuple[Mapping[str, object], ...] | None:
    """Return a complete native Artifact listing, including verified emptiness."""

    if not isinstance(payload, Mapping):
        return None
    artifacts = payload.get("artifacts")
    total_count = payload.get("total_count")
    if (
        not isinstance(artifacts, list)
        or type(total_count) is not int
        or total_count != len(artifacts)
        or any(
            not isinstance(artifact, Mapping) or not isinstance(artifact.get("name"), str)
            for artifact in artifacts
        )
    ):
        return None
    return tuple(artifacts)


def github_run_artifact_identity(
    metadata: Mapping[str, object], *, run_id: int, run_head_sha: object
) -> tuple[int, str] | None:
    """Qualify unexpired, content-addressed metadata for an exact native run."""

    artifact_id = metadata.get("id")
    digest = metadata.get("digest")
    artifact_run = metadata.get("workflow_run")
    if (
        type(artifact_id) is not int
        or artifact_id <= 0
        or metadata.get("expired") is not False
        or not isinstance(digest, str)
        or not digest.startswith("sha256:")
        or _SHA256.fullmatch(digest.removeprefix("sha256:")) is None
        or not isinstance(artifact_run, Mapping)
        or type(artifact_run.get("id")) is not int
        or artifact_run.get("id") != run_id
        or not isinstance(run_head_sha, str)
        or artifact_run.get("head_sha") != run_head_sha
    ):
        return None
    return artifact_id, digest


class _NoRedirect(HTTPRedirectHandler):
    """Expose a signed GitHub artifact redirect without forwarding the API bearer token."""

    def http_error_302(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
    ) -> None:
        raise HTTPError(req.full_url, code, msg, headers, fp)


def read_github_artifact_bytes(repository: str, token: str, api_path: str) -> bytes:
    """Read one GitHub Actions artifact without leaking the API bearer across redirects."""

    if _REPOSITORY.fullmatch(repository) is None or not token:
        raise RuntimeError("repository/token identity is invalid")
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        github_repository_api_url(repository, api_path),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with build_opener(_NoRedirect).open(request, timeout=30) as response:
            raw = response.read(_MAX_CARRIER_ARTIFACT_BYTES + 1)
    except HTTPError as exc:
        if exc.code != 302:
            raise RuntimeError("exact GitHub artifact read failed") from exc
        location = exc.headers.get("Location")
        if not isinstance(location, str):
            raise RuntimeError("exact GitHub artifact redirect is not trusted") from exc
        parsed = urlsplit(location)
        host = parsed.hostname.lower() if parsed.hostname is not None else None
        if (
            parsed.scheme != "https"
            or host is None
            or _ARTIFACT_REDIRECT_HOST.fullmatch(host) is None
        ):
            raise RuntimeError("exact GitHub artifact redirect is not trusted") from exc
        redirected = Request(  # noqa: S310 - validated GitHub Actions host
            location,
            headers={"Accept": "application/octet-stream"},
        )
        try:
            with build_opener().open(redirected, timeout=30) as response:
                raw = response.read(_MAX_CARRIER_ARTIFACT_BYTES + 1)
        except (HTTPError, URLError, TimeoutError) as redirect_exc:
            raise RuntimeError("exact GitHub artifact response is invalid") from redirect_exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("exact GitHub artifact response is invalid") from exc
    if not raw or len(raw) > _MAX_CARRIER_ARTIFACT_BYTES:
        raise RuntimeError("exact GitHub artifact size is invalid")
    return raw


@dataclass(frozen=True)
class CarrierPlan:
    """Exact application-authorized mutation plan for one replaceable carrier."""

    plan_id: str
    correlation: str
    repository: str
    issue_number: int
    change: str
    action: str
    authorization_revision: str
    operation: str
    target: Mapping[str, object]
    expected: Mapping[str, object]
    requested: Mapping[str, object]
    force: bool
    expected_postcondition: Mapping[str, object]


@dataclass(frozen=True)
class QualifiedCarrierPlan:
    """Run-bound proof that one immutable carrier plan is the pending application effect."""

    request_comment_id: int
    run_id: int
    run_attempt: int
    artifact_id: int
    artifact_digest: str
    plan: CarrierPlan


@dataclass(frozen=True)
class SettledMergeCarrier:
    """Invocation-local qualified original Plan and the exact observed merge object."""

    qualified: QualifiedCarrierPlan
    merge_commit_sha: str
    merge_tree_sha: str


CarrierOutcomeKind = Literal["COMPLETE", "REFUSED", "ERROR", "UNKNOWN"]
CarrierMutationStatus = Literal["NO_WRITE", "COMPLETED", "UNKNOWN"]
CarrierPrecondition = Literal["MATCH", "MISMATCH", "UNKNOWN", "NOT_REQUIRED"]
CarrierPostcondition = Literal["COMPLETE", "INCOMPLETE", "UNKNOWN"]
CarrierUnfinishedBoundary = Literal[
    "none",
    "precondition-read",
    "carrier-operation",
    "postcondition-read",
]

_CARRIER_OUTCOME_SCHEMA = "application-carrier-outcome/v1"
_CARRIER_OUTCOME_MARKER = "APPLICATION_CARRIER_OUTCOME"
_CARRIER_OUTCOME_OPERATIONS = frozenset(
    {
        "pull-request-create",
        "pull-request-update",
        "pull-request-ready",
        "pull-request-merge",
        "pull-request-head-update",
    }
)
_CARRIER_OUTCOME_FAILURE_CODES = frozenset(
    {
        "none",
        "precondition-mismatch",
        "connector-unavailable",
        "connector-refused",
        "write-outcome-unknown",
        "postcondition-mismatch",
        "postcondition-unavailable",
    }
)
_CARRIER_OUTCOME_FIELDS = (
    ("Schema", "schema"),
    ("Repository", "repository"),
    ("Issue", "issue_number"),
    ("Request-Comment", "request_comment_id"),
    ("Accepted-Decision-SHA256", "accepted_decision_sha256"),
    ("Continuation-Correlation", "continuation_correlation"),
    ("Predecessor-Run-ID", "predecessor_run_id"),
    ("Predecessor-Run-Attempt", "predecessor_run_attempt"),
    ("Predecessor-Job-ID", "predecessor_job_id"),
    ("Recovery-Artifact-ID", "recovery_artifact_id"),
    ("Recovery-Artifact-Digest", "recovery_artifact_digest"),
    ("Failure-Evidence-SHA256", "failure_evidence_sha256"),
    ("Recovery-Episode-SHA256", "recovery_episode_sha256"),
    ("Carrier-Artifact-ID", "carrier_artifact_id"),
    ("Carrier-Artifact-Digest", "carrier_artifact_digest"),
    ("Plan-ID", "plan_id"),
    ("Operation", "operation"),
    ("Outcome", "outcome"),
    ("Mutation-Status", "mutation_status"),
    ("Precondition", "precondition"),
    ("Observed-Precondition-JSON-B64", "observed_precondition_json_b64"),
    ("Postcondition", "postcondition"),
    ("Unfinished-Boundary", "unfinished_boundary"),
    ("Failure-Code", "failure_code"),
    ("Failure-Summary", "failure_summary"),
)
_CARRIER_OUTCOME_WIRE = LineWireContract(
    _CARRIER_OUTCOME_MARKER, tuple(header for header, _ in _CARRIER_OUTCOME_FIELDS)
)


@dataclass(frozen=True)
class CarrierOutcomeReport:
    """Durable, non-authorizing result of one exact external carrier handoff."""

    repository: str
    issue_number: int
    request_comment_id: int
    accepted_decision_sha256: str
    continuation_correlation: str
    predecessor_run_id: int
    predecessor_run_attempt: int
    predecessor_job_id: int
    recovery_artifact_id: int
    recovery_artifact_digest: str
    failure_evidence_sha256: str
    recovery_episode_sha256: str
    carrier_artifact_id: int
    carrier_artifact_digest: str
    plan_id: str
    operation: str
    outcome: CarrierOutcomeKind
    mutation_status: CarrierMutationStatus
    precondition: CarrierPrecondition
    observed_precondition_json: str | None
    postcondition: CarrierPostcondition
    unfinished_boundary: CarrierUnfinishedBoundary
    failure_code: str
    failure_summary: str


def render_carrier_outcome_report(report: CarrierOutcomeReport) -> str:
    """Render the exact transport evidence schema consumed by the dispatcher."""

    observed_precondition_b64 = (
        "none"
        if report.observed_precondition_json is None
        else base64.urlsafe_b64encode(report.observed_precondition_json.encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    body = _CARRIER_OUTCOME_WIRE.render(
        {
            header: (
                _CARRIER_OUTCOME_SCHEMA
                if field == "schema"
                else observed_precondition_b64
                if field == "observed_precondition_json_b64"
                else str(getattr(report, field))
            )
            for header, field in _CARRIER_OUTCOME_FIELDS
        }
    )
    if parse_carrier_outcome_report(body) != report:
        raise ValueError("carrier outcome report identity or status is invalid")
    return body


def parse_carrier_outcome_report(body: object) -> CarrierOutcomeReport | None:
    """Parse one exact, bounded carrier result without granting it authority."""

    if not isinstance(body, str) or "\r" in body:
        return None
    # Carrier outcome evidence historically disallowed even one terminal LF.
    # Keep that stricter parser while sharing producer order and field names.
    lines = body.split("\n")
    if len(lines) != len(_CARRIER_OUTCOME_FIELDS) + 1 or lines[0] != _CARRIER_OUTCOME_MARKER:
        return None
    values: dict[str, str] = {}
    for line, (header, field) in zip(lines[1:], _CARRIER_OUTCOME_FIELDS, strict=True):
        prefix = f"{header}: "
        if not line.startswith(prefix):
            return None
        value = line[len(prefix) :]
        if not value or value.strip() != value:
            return None
        values[field] = value
    if values.get("schema") != _CARRIER_OUTCOME_SCHEMA:
        return None
    repository = values["repository"]
    if _REPOSITORY.fullmatch(repository) is None:
        return None
    decimal_fields = (
        "issue_number",
        "request_comment_id",
        "predecessor_run_id",
        "predecessor_run_attempt",
        "predecessor_job_id",
        "recovery_artifact_id",
        "carrier_artifact_id",
    )
    parsed_ids: dict[str, int] = {}
    for field in decimal_fields:
        raw = values[field]
        if re.fullmatch(r"[1-9][0-9]*", raw) is None:
            return None
        parsed_ids[field] = int(raw)
    for field in (
        "accepted_decision_sha256",
        "continuation_correlation",
        "failure_evidence_sha256",
        "recovery_episode_sha256",
    ):
        if _SHA256.fullmatch(values[field]) is None:
            return None
    for field in ("recovery_artifact_digest", "carrier_artifact_digest"):
        if re.fullmatch(r"sha256:[0-9a-f]{64}", values[field]) is None:
            return None
    plan_id = values["plan_id"]
    if (
        not plan_id.startswith("carrier-plan-")
        or _SHA256.fullmatch(plan_id.removeprefix("carrier-plan-")) is None
    ):
        return None
    operation = values["operation"]
    if operation not in _CARRIER_OUTCOME_OPERATIONS:
        return None
    outcome = values["outcome"]
    mutation_status = values["mutation_status"]
    precondition = values["precondition"]
    observed_encoded = values["observed_precondition_json_b64"]
    postcondition = values["postcondition"]
    unfinished_boundary = values["unfinished_boundary"]
    failure_code = values["failure_code"]
    failure_summary = values["failure_summary"]
    if precondition not in {"MATCH", "MISMATCH", "UNKNOWN", "NOT_REQUIRED"}:
        return None
    if unfinished_boundary not in {
        "none",
        "precondition-read",
        "carrier-operation",
        "postcondition-read",
    }:
        return None
    observed_precondition_json = None
    if observed_encoded != "none":
        if (
            len(observed_encoded) > 21846
            or re.fullmatch(r"[A-Za-z0-9_-]+", observed_encoded) is None
        ):
            return None
        try:
            observed_raw = base64.urlsafe_b64decode(
                observed_encoded + "=" * (-len(observed_encoded) % 4)
            )
            canonical_observed_encoded = (
                base64.urlsafe_b64encode(observed_raw).decode("ascii").rstrip("=")
            )
            if observed_encoded != canonical_observed_encoded:
                return None
            observed_value = json.loads(observed_raw)
        except (UnicodeError, ValueError, json.JSONDecodeError):
            return None
        if (
            len(observed_raw) > 16_384
            or not isinstance(observed_value, dict)
            or any(not isinstance(key, str) for key in observed_value)
        ):
            return None
        observed_precondition_json = json.dumps(
            observed_value, sort_keys=True, separators=(",", ":")
        )
        if observed_raw.decode("utf-8") != observed_precondition_json:
            return None
    if (precondition in {"MATCH", "MISMATCH"}) != (observed_precondition_json is not None) or (
        outcome != "COMPLETE" and unfinished_boundary == "none"
    ):
        return None
    if (
        outcome not in {"COMPLETE", "REFUSED", "ERROR", "UNKNOWN"}
        or mutation_status not in {"NO_WRITE", "COMPLETED", "UNKNOWN"}
        or postcondition not in {"COMPLETE", "INCOMPLETE", "UNKNOWN"}
        or failure_code not in _CARRIER_OUTCOME_FAILURE_CODES
        or re.fullmatch(r"(?:none|[A-Za-z0-9][A-Za-z0-9 .,;:/_-]{0,159})", failure_summary) is None
        or re.search(r"(?i)(?:bearer\s|token[:=]|authorization[:=]|https?://)", failure_summary)
        is not None
    ):
        return None
    if outcome == "COMPLETE":
        if (
            mutation_status not in {"NO_WRITE", "COMPLETED"}
            or postcondition != "COMPLETE"
            or failure_code != "none"
            or failure_summary != "none"
            or unfinished_boundary != "none"
            or precondition not in {"MATCH", "NOT_REQUIRED"}
            or (mutation_status == "COMPLETED" and precondition != "MATCH")
        ):
            return None
    elif (
        failure_code == "none"
        or failure_summary == "none"
        or postcondition == "COMPLETE"
        or (
            outcome == "REFUSED"
            and (mutation_status != "NO_WRITE" or postcondition not in {"INCOMPLETE", "UNKNOWN"})
        )
        or (precondition in {"MISMATCH", "UNKNOWN"} and mutation_status != "NO_WRITE")
        or (
            precondition == "NOT_REQUIRED"
            and (
                outcome != "COMPLETE"
                or mutation_status != "NO_WRITE"
                or postcondition != "COMPLETE"
            )
        )
        or (outcome == "ERROR" and mutation_status == "COMPLETED")
        or (outcome == "UNKNOWN" and (mutation_status != "UNKNOWN" or postcondition != "UNKNOWN"))
    ):
        return None
    return CarrierOutcomeReport(
        repository=repository,
        issue_number=parsed_ids["issue_number"],
        request_comment_id=parsed_ids["request_comment_id"],
        accepted_decision_sha256=values["accepted_decision_sha256"],
        continuation_correlation=values["continuation_correlation"],
        predecessor_run_id=parsed_ids["predecessor_run_id"],
        predecessor_run_attempt=parsed_ids["predecessor_run_attempt"],
        predecessor_job_id=parsed_ids["predecessor_job_id"],
        recovery_artifact_id=parsed_ids["recovery_artifact_id"],
        recovery_artifact_digest=values["recovery_artifact_digest"],
        failure_evidence_sha256=values["failure_evidence_sha256"],
        recovery_episode_sha256=values["recovery_episode_sha256"],
        carrier_artifact_id=parsed_ids["carrier_artifact_id"],
        carrier_artifact_digest=values["carrier_artifact_digest"],
        plan_id=plan_id,
        operation=operation,
        outcome=cast(CarrierOutcomeKind, outcome),
        mutation_status=cast(CarrierMutationStatus, mutation_status),
        precondition=cast(CarrierPrecondition, precondition),
        observed_precondition_json=observed_precondition_json,
        postcondition=cast(CarrierPostcondition, postcondition),
        unfinished_boundary=cast(CarrierUnfinishedBoundary, unfinished_boundary),
        failure_code=failure_code,
        failure_summary=failure_summary,
    )


CarrierQualification = Literal["COMPLETE", "ELIGIBLE", "BLOCKED", "UNKNOWN"]
CarrierConsumeResult = Literal["already-complete", "executed-complete", "reconciled-complete"]


class CarrierRequired(RuntimeError):
    """The application authorized a mutation but an external carrier must execute it."""

    def __init__(self, plan: CarrierPlan) -> None:
        super().__init__(f"carrier required: {plan.plan_id}")
        self.plan = plan


def make_carrier_plan(
    *,
    repository: str,
    issue_number: int,
    change: str,
    action: str,
    authorization_revision: str,
    operation: str,
    target: Mapping[str, object],
    expected: Mapping[str, object],
    requested: Mapping[str, object],
    expected_postcondition: Mapping[str, object],
) -> CarrierPlan:
    """Construct a content-addressed plan with no carrier or successor authority."""

    if len(authorization_revision) != 40 or any(
        character not in "0123456789abcdef" for character in authorization_revision
    ):
        raise ValueError("carrier plan authorization revision is invalid")
    material = {
        "repository": repository,
        "issue_number": issue_number,
        "change": change,
        "action": action,
        "authorization_revision": authorization_revision,
        "operation": operation,
        "target": dict(target),
        "expected": dict(expected),
        "requested": dict(requested),
        "force": False,
        "expected_postcondition": dict(expected_postcondition),
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    plan_id = f"carrier-plan-{hashlib.sha256(encoded).hexdigest()}"
    return CarrierPlan(
        plan_id=plan_id,
        correlation=f"{plan_id}:effect-request-{issue_number}",
        repository=repository,
        issue_number=issue_number,
        change=change,
        action=action,
        authorization_revision=authorization_revision,
        operation=operation,
        target=dict(target),
        expected=dict(expected),
        requested=dict(requested),
        force=False,
        expected_postcondition=dict(expected_postcondition),
    )


def carrier_plan_document(plan: CarrierPlan) -> dict[str, object]:
    """Return the serialized plan surface used by workflow artifacts and carriers."""

    return {
        "plan_id": plan.plan_id,
        "correlation": plan.correlation,
        "repository": plan.repository,
        "issue_number": plan.issue_number,
        "change": plan.change,
        "action": plan.action,
        "authorization_revision": plan.authorization_revision,
        "operation": plan.operation,
        "target": dict(plan.target),
        "expected": dict(plan.expected),
        "requested": dict(plan.requested),
        "force": plan.force,
        "expected_postcondition": dict(plan.expected_postcondition),
    }


def parse_carrier_plan_document(document: object) -> CarrierPlan:
    """Strictly recover a content-addressed plan from durable JSON evidence."""

    if not isinstance(document, Mapping):
        raise ValueError("carrier plan document must be a JSON object")
    payload = cast(Mapping[str, object], document)
    expected_keys = {
        "plan_id",
        "correlation",
        "repository",
        "issue_number",
        "change",
        "action",
        "authorization_revision",
        "operation",
        "target",
        "expected",
        "requested",
        "force",
        "expected_postcondition",
    }
    if set(payload) != expected_keys:
        raise ValueError("carrier plan document schema is invalid")

    issue_number = payload.get("issue_number")
    if isinstance(issue_number, bool) or not isinstance(issue_number, int) or issue_number <= 0:
        raise ValueError("carrier plan Issue identity is invalid")
    repository = payload.get("repository")
    plan_id = payload.get("plan_id")
    correlation = payload.get("correlation")
    change = payload.get("change")
    action = payload.get("action")
    authorization_revision = payload.get("authorization_revision")
    operation = payload.get("operation")
    if (
        not isinstance(repository, str)
        or _REPOSITORY.fullmatch(repository) is None
        or not isinstance(plan_id, str)
        or not plan_id.startswith("carrier-plan-")
        or _SHA256.fullmatch(plan_id.removeprefix("carrier-plan-")) is None
        or not isinstance(correlation, str)
        or not isinstance(change, str)
        or not change
        or not isinstance(action, str)
        or not action
        or not isinstance(authorization_revision, str)
        or not isinstance(operation, str)
        or not operation
        or payload.get("force") is not False
    ):
        raise ValueError("carrier plan identity is invalid")
    mappings: dict[str, Mapping[str, object]] = {}
    for key in ("target", "expected", "requested", "expected_postcondition"):
        value = payload.get(key)
        if not isinstance(value, Mapping):
            raise ValueError(f"carrier plan {key} is invalid")
        mappings[key] = cast(Mapping[str, object], value)

    rebuilt = make_carrier_plan(
        repository=repository,
        issue_number=issue_number,
        change=change,
        action=action,
        authorization_revision=authorization_revision,
        operation=operation,
        target=mappings["target"],
        expected=mappings["expected"],
        requested=mappings["requested"],
        expected_postcondition=mappings["expected_postcondition"],
    )
    if (
        plan_id != rebuilt.plan_id
        or correlation != rebuilt.correlation
        or dict(payload) != carrier_plan_document(rebuilt)
    ):
        raise ValueError("carrier plan content address is invalid")
    return rebuilt


def qualified_carrier_document(qualified: QualifiedCarrierPlan) -> dict[str, object]:
    """Serialize exact run/attempt/artifact identity with its immutable plan."""

    return {
        "request_comment_id": qualified.request_comment_id,
        "run_id": qualified.run_id,
        "run_attempt": qualified.run_attempt,
        "artifact_id": qualified.artifact_id,
        "artifact_digest": qualified.artifact_digest,
        "plan": carrier_plan_document(qualified.plan),
    }


def parse_qualified_carrier_document(document: object) -> QualifiedCarrierPlan:
    """Strictly parse one run-bound carrier descriptor from a dispatch Artifact."""

    if not isinstance(document, Mapping):
        raise ValueError("qualified carrier descriptor must be a JSON object")
    payload = cast(Mapping[str, object], document)
    if set(payload) != {
        "request_comment_id",
        "run_id",
        "run_attempt",
        "artifact_id",
        "artifact_digest",
        "plan",
    }:
        raise ValueError("qualified carrier descriptor schema is invalid")
    values = tuple(
        payload.get(key) for key in ("request_comment_id", "run_id", "run_attempt", "artifact_id")
    )
    if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in values):
        raise ValueError("qualified carrier descriptor identity is invalid")
    digest = payload.get("artifact_digest")
    if (
        not isinstance(digest, str)
        or not digest.startswith("sha256:")
        or _SHA256.fullmatch(digest.removeprefix("sha256:")) is None
    ):
        raise ValueError("qualified carrier artifact digest is invalid")
    return QualifiedCarrierPlan(
        request_comment_id=cast(int, values[0]),
        run_id=cast(int, values[1]),
        run_attempt=cast(int, values[2]),
        artifact_id=cast(int, values[3]),
        artifact_digest=digest,
        plan=parse_carrier_plan_document(payload.get("plan")),
    )


def consume_qualified_carrier(
    qualified: QualifiedCarrierPlan,
    *,
    qualify: Callable[[QualifiedCarrierPlan], CarrierQualification],
    connector: Callable[[CarrierPlan], None],
) -> CarrierConsumeResult:
    """Execute once after a fresh guard, reconciling an unknown write outcome read-only."""

    return _consume_carrier_once(lambda: qualify(qualified), lambda: connector(qualified.plan))


def _consume_carrier_once(
    qualify: Callable[[], CarrierQualification],
    connector: Callable[[], None],
) -> CarrierConsumeResult:
    before = qualify()
    if before == "COMPLETE":
        return "already-complete"
    if before != "ELIGIBLE":
        raise RuntimeError(f"qualified carrier is not executable: {before}")
    try:
        connector()
    except Exception:
        if qualify() == "COMPLETE":
            return "reconciled-complete"
        raise
    if qualify() != "COMPLETE":
        raise RuntimeError("carrier connector result is not durably complete")
    return "executed-complete"


class _NoCarrierCASRedirect(HTTPRedirectHandler):
    """A mutation must never follow even a same-origin redirect."""

    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def consume_qualified_ref_cas(
    qualified: QualifiedCarrierPlan,
    *,
    qualify: Callable[[QualifiedCarrierPlan], CarrierQualification],
    read_repository: Callable[[str], object],
    token: str,
) -> CarrierConsumeResult:
    """Supply the existing qualified Carrier with one exact GitHub CAS.

    The caller must own authentication of this existing plan and its fresh
    effect/ancestry/PR guards. This adapter has no ingress or authority/
    retry policy. After an unresolved return, callers may only invoke their
    canonical readback, not submit this write again.
    """
    plan = parse_qualified_carrier_document(qualified_carrier_document(qualified)).plan
    connector = _exact_carrier_ref_connector(plan, read_repository=read_repository, token=token)
    return consume_qualified_carrier(
        qualified, qualify=qualify, connector=lambda _plan: connector()
    )


def _exact_carrier_ref_connector(
    plan: CarrierPlan,
    *,
    read_repository: Callable[[str], object],
    token: str,
) -> Callable[[], None]:
    ref = plan.target.get("ref")
    pr = plan.target.get("pull_request_number")
    before = plan.expected.get("ref_sha")
    after = plan.requested.get("sha")
    branch = plan.expected_postcondition.get("base_ref")
    if (
        plan.operation != "pull-request-head-update"
        or plan.target.get("repository") != plan.repository
        or type(pr) is not int
        or pr <= 0
        or not isinstance(ref, str)
        or re.fullmatch(r"refs/heads/[A-Za-z0-9._/-]+", ref) is None
        or not isinstance(branch, str)
        or not branch
        or ref == f"refs/heads/{branch}"
        or not isinstance(before, str)
        or not isinstance(after, str)
        or not re.fullmatch(r"[0-9a-f]{40}", before)
        or not re.fullmatch(r"[0-9a-f]{40}", after)
        or "0" * 40 in (before, after)
        or before == after
        or plan.expected.get("ref") != ref
        or plan.requested.get("force") is not False
        or plan.requested.get("ref") != ref
        or plan.requested.get("pull_request_number") != pr
        or plan.requested.get("expected_head_sha") != before
        or plan.expected_postcondition.get("ref") != ref
        or plan.expected_postcondition.get("ref_sha") != after
        or plan.expected_postcondition.get("pull_request_number") != pr
        or plan.expected_postcondition.get("pull_request_head_sha") != after
        or plan.expected_postcondition.get("state") != "open"
        or plan.expected_postcondition.get("merged") is not False
        or not token
    ):
        raise ValueError("exact CAS plan shape is invalid")
    repository = read_repository(plan.repository)
    repository_id = repository.get("node_id") if isinstance(repository, Mapping) else None
    if (
        not isinstance(repository, Mapping)
        or repository.get("full_name") != plan.repository
        or repository.get("default_branch") != branch
        or not isinstance(repository_id, str)
        or not repository_id
        or repository_id.strip() != repository_id
    ):
        raise RuntimeError("exact CAS repository identity is unavailable")
    encoded = json.dumps(
        {
            "query": (
                "mutation ExactCarrierRef($input: UpdateRefsInput!) {"
                " updateRefs(input: $input) { clientMutationId } }"
            ),
            "variables": {
                "input": {
                    "repositoryId": repository_id,
                    "clientMutationId": plan.plan_id,
                    "refUpdates": [
                        {"name": ref, "beforeOid": before, "afterOid": after, "force": False}
                    ],
                },
            },
        },
        separators=(",", ":"),
    ).encode()

    def connector() -> None:
        request = Request(  # noqa: S310 - fixed GitHub API origin
            "https://api.github.com/graphql",
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        request.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            raw = github_write_bytes(
                request,
                api_path="graphql",
                open_request=build_opener(_NoCarrierCASRedirect).open,
                git_mutation=True,
            )
            response = json.loads(raw)
        except (OSError, UnicodeDecodeError, ValueError):
            raise RuntimeError("exact CAS response is unqualified; observe only") from None
        data = response.get("data") if isinstance(response, Mapping) else None
        receipt = data.get("updateRefs") if isinstance(data, Mapping) else None
        if (
            not isinstance(response, Mapping)
            or "errors" in response
            or not isinstance(receipt, Mapping)
            or receipt.get("clientMutationId") != plan.plan_id
        ):
            raise RuntimeError("exact CAS response is unqualified; observe only")

    return connector


def exact_merge_commit_matches(
    commit: object, *, revision: object, default: object, head: object, tree: object
) -> bool:
    """One native merge-commit readback for the existing exact H/D/tree claim."""
    if not all(
        isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)
        for sha in (revision, default, head, tree)
    ):
        return False
    if not isinstance(commit, Mapping) or commit.get("sha") != revision:
        return False
    observed_tree, parents = commit.get("tree"), commit.get("parents")
    return (
        isinstance(observed_tree, Mapping)
        and observed_tree.get("sha") == tree
        and isinstance(parents, list)
        and len(parents) == 2
        and [parent.get("sha") for parent in parents if isinstance(parent, Mapping)]
        == [default, head]
    )


def carrier_pr_identity(payload: Mapping[str, object]) -> dict[str, object]:
    """Capture only the immutable PR/ref identity relevant to a carrier plan."""

    head = payload.get("head")
    base = payload.get("base")
    head_mapping = head if isinstance(head, Mapping) else {}
    base_mapping = base if isinstance(base, Mapping) else {}
    head_repo = head_mapping.get("repo")
    base_repo = base_mapping.get("repo")
    head_repo_mapping = head_repo if isinstance(head_repo, Mapping) else {}
    base_repo_mapping = base_repo if isinstance(base_repo, Mapping) else {}
    return {
        "number": payload.get("number"),
        "state": payload.get("state"),
        "merged": payload.get("merged"),
        "draft": payload.get("draft"),
        "title": payload.get("title"),
        "body": payload.get("body"),
        "head": {
            "ref": head_mapping.get("ref"),
            "sha": head_mapping.get("sha"),
            "repo": head_repo_mapping.get("full_name"),
        },
        "base": {
            "ref": base_mapping.get("ref"),
            "sha": base_mapping.get("sha"),
            "repo": base_repo_mapping.get("full_name"),
        },
    }


__all__ = [
    "CarrierConsumeResult",
    "CarrierOutcomeKind",
    "CarrierOutcomeReport",
    "CarrierPrecondition",
    "CarrierUnfinishedBoundary",
    "CarrierMutationStatus",
    "CarrierPostcondition",
    "CarrierPlan",
    "CarrierQualification",
    "CarrierRequired",
    "QualifiedCarrierPlan",
    "carrier_plan_document",
    "carrier_pr_identity",
    "consume_qualified_carrier",
    "make_carrier_plan",
    "parse_carrier_plan_document",
    "parse_qualified_carrier_document",
    "qualified_carrier_document",
    "read_github_artifact_bytes",
]
