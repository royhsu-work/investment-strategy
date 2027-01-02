"""Read-only native GitHub identity and retry facts."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import Message
from email.utils import parsedate_to_datetime
from hashlib import sha1
from http.client import HTTPException, HTTPResponse
from io import BufferedReader, BytesIO
from math import isfinite
from typing import cast
from urllib.error import HTTPError

_GITHUB_GET_WAIT_BUDGET = 180.0


_GITHUB_ERROR_PREVIEW_BYTES = 4096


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


def github_exact_tree_blobs(payload: Mapping[str, object]) -> dict[str, str] | None:
    """Verify the actual complete recursive Git tree; return regular-file blob bindings.

    Do not infer native tree identity from a fixture path map or content URL.
    Reconstruct every directory's Git tree object including modes, names and IDs.
    """
    root, rows = payload.get("sha"), payload.get("tree")
    if (
        not isinstance(root, str)
        or re.fullmatch(r"[0-9a-f]{40}", root) is None
        or payload.get("truncated") is not False
        or not isinstance(rows, list)
    ):
        return None
    directories = {"": root}
    entries: dict[str, list[tuple[bytes, bytes, str]]] = {}
    blobs: dict[str, str] = {}
    seen: set[str] = set()
    for raw in rows:
        if not isinstance(raw, Mapping):
            return None
        path, mode, kind, oid = (raw.get(key) for key in ("path", "mode", "type", "sha"))
        if (
            not isinstance(path, str)
            or not path
            or path in seen
            or any(part in ("", ".", "..") for part in path.split("/"))
            or "\x00" in path
            or not isinstance(oid, str)
            or re.fullmatch(r"[0-9a-f]{40}", oid) is None
            or (kind, mode)
            not in (
                ("tree", "040000"),
                ("blob", "100644"),
                ("blob", "100755"),
                ("blob", "120000"),
                ("commit", "160000"),
            )
        ):
            return None
        seen.add(path)
        parent, _, name = path.rpartition("/")
        if kind == "tree":
            directories[path] = oid
        elif kind == "blob" and mode in ("100644", "100755"):
            blobs[path] = oid
        encoded = name.encode()
        order = encoded + (b"/" if kind == "tree" else b"")
        body = cast(str, mode).lstrip("0").encode() + b" " + encoded + b"\0" + bytes.fromhex(oid)
        entries.setdefault(parent, []).append((order, body, oid))
    if not set(entries) <= set(directories):
        return None
    for directory, oid in directories.items():
        body = b"".join(row[1] for row in sorted(entries.get(directory, ())))
        exact = sha1(f"tree {len(body)}\0".encode() + body, usedforsecurity=False).hexdigest()
        if exact != oid:
            return None
    return blobs


def github_current_workflow_run(
    observed: Mapping[str, object], *, head: str, branch: str
) -> tuple[int, int, str] | None:
    """Current exact run from a complete, distinct, filtered native inventory."""
    count, rows = observed.get("total_count"), observed.get("workflow_runs")
    if type(count) is not int or not isinstance(rows, list) or not 0 < count == len(rows) <= 100:
        return None
    identities: dict[int, tuple[int, str]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            return None
        run, attempt, event = row.get("id"), row.get("run_attempt"), row.get("event")
        if (
            type(run) is not int
            or run <= 0
            or run in identities
            or type(attempt) is not int
            or attempt <= 0
            or not isinstance(event, str)
            or event not in ("push", "pull_request")
            or row.get("head_sha") != head
            or row.get("head_branch") != branch
        ):
            return None
        identities[run] = (attempt, event)
    run = max(identities)
    return run, *identities[run]


@dataclass(frozen=True)
class _QualifiedJobsPage:
    total_count: int
    jobs: tuple[Mapping[str, object], ...]
    ids: frozenset[int]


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


def _native_mapping(value: object) -> Mapping[str, object] | None:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else None


def github_pr_has_nonclosing_issue_link(body: object, issue_number: int) -> bool:
    if not isinstance(body, str):
        return False
    return re.search(rf"(?mi)^\s*Refs\s+#{issue_number}\s*$", body) is not None


def github_pr_identity_is_coherent(
    pr: Mapping[str, object],
    *,
    repository: str,
    issue_number: int,
    default_branch: str,
) -> tuple[str, str] | None:
    head = _native_mapping(pr.get("head"))
    base = _native_mapping(pr.get("base"))
    head_repo = None if head is None else _native_mapping(head.get("repo"))
    base_repo = None if base is None else _native_mapping(base.get("repo"))
    branch = None if head is None else head.get("ref")
    head_sha = None if head is None else head.get("sha")
    if (
        head is None
        or base is None
        or head_repo is None
        or base_repo is None
        or head_repo.get("full_name") != repository
        or base_repo.get("full_name") != repository
        or not isinstance(branch, str)
        or not branch
        or not isinstance(head_sha, str)
        or re.fullmatch(r"[0-9a-f]{40}", head_sha) is None
        or base.get("ref") != default_branch
        or not github_pr_has_nonclosing_issue_link(pr.get("body"), issue_number)
    ):
        return None
    return branch, head_sha
