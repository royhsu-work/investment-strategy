"""Application-owned exact validation and content-addressed work-product helpers."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Literal, cast, overload
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from investment_strategy.scheduled_agent_action_model import TRANSITIONS
from investment_strategy.scheduled_agent_action_model import (
    Action as ModelAction,
)
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
    _pr_identity_is_coherent,
    canonical_implementation_branch,
    qualify_change_carrier,
    qualify_implementation_carrier,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    CarrierRequired,
    carrier_pr_identity,
    create_exact_git_commit,
    create_exact_git_tree,
    github_complete_job_inventory,
    github_read_bytes_with_retry,
    github_write_bytes,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_runtime import (
    WorkerRequest,
    acquire_current_github_preflight,
    normalize_github_issue,
)
from investment_strategy.workflow_dispatch import classify_dispatch


class IncompleteGitHubObservation(RuntimeError):
    """An authoritative GitHub source is structurally incomplete, not a conflict."""


_CHANGE_LINE = re.compile(r"(?m)^Change:\s*([^\s]+)\s*$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TASK_LINE = re.compile(r"^- \[(?P<state>[ x])\] (?P<id>\d+(?:\.\d+)+)\b")
_SLICE_HEADING = re.compile(
    r"^(?:## Slice [1-9][0-9]*(?:\s+—.*|\s*$)|"
    r"## [1-9][0-9]*\.\s+\S.*)$"
)
_ACCEPTED_CHECK_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
_OPEN_SPEC_AUTHORING_SOURCES = frozenset(
    {
        ("lead", "propose-change"),
        ("lead", "resolve-question"),
    }
)


@dataclass(frozen=True)
class ValidationResourcePlan:
    """Application-owned validation target bound to one fresh source action."""

    should_validate: bool
    source: WorkerRequest | None = None
    pr_number: int | None = None
    expected_change: str | None = None


@dataclass(frozen=True)
class ValidationResourceTarget:
    """Fresh exact PR-head target derived by repository application."""

    repository: str
    revision: str
    correlation: str
    pr_number: int
    change: str
    validation_required: bool = True
    branch: str | None = None
    review_projection: OpenSpecReviewProjection | None = None


@dataclass(frozen=True)
class OpenSpecReviewTarget:
    """Invocation-local PR and Git heads; never a carrier write plan."""

    repository: str
    pr_number: int
    change: str
    branch: str
    head_sha: str
    default_branch: str
    default_revision: str


@dataclass(frozen=True)
class OpenSpecReviewProjection(OpenSpecReviewTarget):
    """Native integration tree for a reviewer evaluating a diverged carrier."""

    common_revision: str
    integrated_tree: str


@dataclass(frozen=True)
class WorkProductFile:
    """One content-addressed file replacement in an M0 work-product manifest."""

    path: str
    blob_sha: str
    expected_sha: str | None


@dataclass(frozen=True)
class WorkProductManifest:
    """Untrusted semantic-worker work-product references; never repository authority."""

    branch: str
    base_sha: str
    message: str
    files: tuple[WorkProductFile, ...]


@dataclass(frozen=True)
class WorkProductPlan:
    """Application-owned work-product materialization plan."""

    should_apply: bool
    source: WorkerRequest | None = None
    pr_number: int | None = None
    expected_change: str | None = None
    manifest: WorkProductManifest | None = None


def _valid_change(value: str) -> bool:
    return (
        bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _valid_branch(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not value.startswith("refs/")
        and ".." not in value
        and "//" not in value
    )


def _source_branch(change: object) -> str | None:
    if not isinstance(change, str) or change in {"", "unset"}:
        return None
    branch = f"agent/{change}"
    return branch if _valid_branch(branch) else None


def _replacement_branch(change: str, historical_pr_number: int) -> str:
    """Derive one deterministic same-Change branch after a merged carrier."""

    return f"agent/{change}-continuation-{historical_pr_number}"


def _valid_repo_path(value: object) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and ".." not in path.parts and "." not in path.parts


def work_product_path_allowed(
    source: WorkerRequest,
    expected_change: str,
    path: str,
) -> bool:
    """Authorize a manifest path from the current Action's mutation capability."""

    if (
        not _valid_change(expected_change)
        or expected_change == "unset"
        or not _valid_repo_path(path)
    ):
        return False

    change_prefix = f"openspec/changes/{expected_change}/"
    source_identity = (source.role, source.action)
    if source_identity in _OPEN_SPEC_AUTHORING_SOURCES:
        return path.startswith(change_prefix) or path == "openspec/config.yaml"
    if source_identity == ("executor", "implement-change"):
        if path.startswith("openspec/changes/"):
            return path.startswith(change_prefix)
        return True
    return False


def _as_mapping(value: object) -> Mapping[str, object] | None:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else None


def _github_json(
    repository: str,
    token: str,
    api_path: str,
    *,
    method: str = "GET",
    payload: Mapping[str, object] | None = None,
    allow_not_found: bool = False,
) -> object | None:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    normalized_path = api_path.lstrip("/")
    api_url = f"https://api.github.com/repos/{repository}"
    if normalized_path:
        api_url = f"{api_url}/{normalized_path}"
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        api_url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        if method == "GET":
            raw = github_read_bytes_with_retry(request, open_request=urlopen, wait=time.sleep)
        else:
            raw = github_write_bytes(request, api_path=api_path, open_request=urlopen)
    except HTTPError as exc:
        if allow_not_found and exc.code == 404:
            return None
        raise
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def _current_authorized_request(repository: str, token: str) -> WorkerRequest | None:
    decision = classify_dispatch(acquire_current_github_preflight(repository, token))
    if (
        decision.disposition != "AUTHORIZE"
        or decision.selected_issue_id is None
        or decision.selected_routing is None
    ):
        return None
    role, action = decision.selected_routing
    return WorkerRequest(
        decision.selected_issue_id,
        role,
        action,
    )


def _read_source_issue(
    repository: str,
    token: str,
    issue_number: int,
    *,
    read: Callable[[str, str, str], object],
) -> Mapping[str, object]:
    issue = _as_mapping(read(repository, token, f"issues/{issue_number}"))
    if issue is not None:
        number = issue.get("number")
        if type(number) is int and number > 0 and issue.get("state") in ("open", "closed"):
            return issue
    raise IncompleteGitHubObservation(
        "source Issue identity or lifecycle observation is incomplete"
    )


def _pending_source_route(
    repository: str,
    token: str,
    source: WorkerRequest,
    expected_change: str,
) -> tuple[str, str] | None:
    issue = _read_source_issue(repository, token, source.issue_number, read=_github_json)
    if issue["number"] != source.issue_number or issue["state"] != "open":
        return None
    observation = normalize_github_issue(issue)
    if observation is None or not observation.authoritative:
        raise IncompleteGitHubObservation("source Issue routing observation is incomplete")
    return observation.routing if observation.change == expected_change else None


def _pending_source_is_current(
    repository: str,
    token: str,
    source: WorkerRequest,
    expected_change: str,
    *,
    accepted_successor_routing: tuple[str, str] | None = None,
) -> bool:
    current_routing = _pending_source_route(repository, token, source, expected_change)
    return current_routing is not None and current_routing in {
        (source.role, source.action),
        accepted_successor_routing,
    }


def _change_from_issue(payload: Mapping[str, object]) -> str | None:
    body = payload.get("body")
    if not isinstance(body, str):
        return None
    matches = _CHANGE_LINE.findall(body)
    return matches[0] if len(matches) == 1 else None


def _pr_has_nonclosing_issue_link(body: object, issue_number: int) -> bool:
    if not isinstance(body, str):
        return False
    pattern = re.compile(rf"(?mi)^\s*Refs\s+#{issue_number}\s*$")
    return pattern.search(body) is not None


def _current_default_branch(repository: str, token: str) -> str:
    payload = _as_mapping(cast(object, _github_json(repository, token, "")))
    branch = None if payload is None else payload.get("default_branch")
    if not _valid_branch(branch):
        raise IncompleteGitHubObservation(
            "validation resource repository default branch is incomplete"
        )
    return cast(str, branch)


def _implementation_carrier_decision(
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    expected_change: str,
    pr_number: int,
) -> ImplementationCarrierQualification:
    """Reuse the application owner for continuation-carrier semantics."""

    current_revision = _ref_head_sha(
        repository,
        token,
        default_branch,
        allow_not_found=True,
    )
    if current_revision is None:
        raise RuntimeError("validation resource default branch revision is unavailable")
    decision = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=expected_change,
        pr_number=pr_number,
        current_revision=current_revision,
        read=_github_json,
    )
    if not decision.recognized:
        raise RuntimeError(f"validation resource carrier is not eligible: {decision.reason}")
    return decision


def _change_carrier_decision(
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    expected_change: str,
    pr_number: int,
) -> ImplementationCarrierQualification:
    """Reuse the shared carrier owner for OpenSpec continuation semantics."""

    current_revision = _ref_head_sha(
        repository,
        token,
        default_branch,
        allow_not_found=True,
    )
    if current_revision is None:
        raise RuntimeError("validation resource default branch revision is unavailable")
    decision = qualify_change_carrier(
        repository=repository,
        token=token,
        source=source,
        change=expected_change,
        pr_number=pr_number,
        current_revision=current_revision,
        read=_github_json,
    )
    if not decision.recognized:
        raise RuntimeError(f"validation resource carrier is not eligible: {decision.reason}")
    return decision


def openspec_review_needs_integration(decision: ImplementationCarrierQualification) -> bool:
    """Disjoint divergence is admissible for review but still has an integrated tree."""
    return decision.disposition == "RECONCILIATION_REQUIRED" or (
        decision.disposition == "QUALIFIED"
        and decision.reason == "carrier-qualified-after-disjoint-mergeable-default-advance"
    )


def native_openspec_integration(
    repository: str, token: str, *, head: str, default: str
) -> tuple[str, _NativeIntegration]:
    """Reconstruct the exact native review projection without a GitHub write."""
    comparison = _as_mapping(_github_json(repository, token, f"compare/{head}...{default}"))
    base = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    common = None if merge_base is None else merge_base.get("sha")
    if comparison is None or base is None or not _valid_sha(common):
        raise IncompleteGitHubObservation("OpenSpec review merge base is unavailable")
    if (
        base.get("sha") != head
        or comparison.get("status") != "diverged"
        or common
        in {
            head,
            default,
        }
    ):
        raise RuntimeError("OpenSpec review target is not an exact diverged carrier")

    # Compare nominates M only. A native, no-tag exact object fetch must verify
    # the unique best M and build the complete conflict-free tree. Empty files
    # make this strictly a projection, not a reconciliation or write grant.
    common_revision = cast(str, common)
    return common_revision, _native_clean_integration_tree(
        repository,
        token,
        carrier=head,
        default=default,
        common=common_revision,
        files=(),
    )


def _observe_review_carrier_pr(
    repository: str,
    token: str,
    pr_number: int,
    issue_number: int,
    default_branch: str,
    branch: str,
    head: str,
) -> Mapping[str, object] | None:
    pr = _as_mapping(_github_json(repository, token, f"pulls/{pr_number}", allow_not_found=True))
    if pr is None:
        raise IncompleteGitHubObservation("OpenSpec review target PR is unavailable")
    base = _as_mapping(pr.get("base"))
    if base is None or not _valid_sha(base.get("sha")):
        raise IncompleteGitHubObservation("OpenSpec review target PR base is incomplete")
    if (
        pr.get("number") != pr_number
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or _pr_identity_is_coherent(
            pr, repository=repository, issue_number=issue_number, default_branch=default_branch
        )
        != (branch, head)
    ):
        return None
    return pr


def openspec_review_projection_is_current(
    projection: OpenSpecReviewTarget,
    *,
    token: str,
    issue_number: int,
) -> bool:
    """Reobserve the exact inputs, without recomputing or transferring review evidence."""
    repository = projection.repository
    try:
        return (
            _observe_review_carrier_pr(
                repository,
                token,
                projection.pr_number,
                issue_number,
                projection.default_branch,
                projection.branch,
                projection.head_sha,
            )
            is not None
            and _current_default_branch(repository, token) == projection.default_branch
            and _ref_head_sha(repository, token, projection.default_branch, allow_not_found=True)
            == projection.default_revision
            and _ref_head_sha(repository, token, projection.branch, allow_not_found=True)
            == projection.head_sha
        )
    except (IncompleteGitHubObservation, ValueError):
        return False


def _prove_clean_diverged_openspec_target(
    decision: ImplementationCarrierQualification,
    *,
    repository: str,
    token: str,
    default_branch: str,
    expected_head: str | None = None,
    expected_default: str | None = None,
    expected_pr_identity: Mapping[str, object] | None = None,
) -> OpenSpecReviewProjection | None:
    head, branch, default = decision.head_sha, decision.branch, decision.default_revision
    if (
        decision.default_branch != default_branch
        or head is None
        or branch is None
        or default is None
        or (expected_head is not None and head != expected_head)
        or (expected_default is not None and default != expected_default)
    ):
        raise RuntimeError("OpenSpec review target does not match the exact current inputs")
    if decision.disposition != "QUALIFIED" and (
        decision.disposition != "RECONCILIATION_REQUIRED"
        or decision.reason
        not in {
            "initial-carrier-requires-default-reconciliation",
            "continuation-carrier-requires-default-reconciliation",
            "carrier-pr-base-is-stale",
        }
    ):
        raise RuntimeError("validation resource OpenSpec carrier is not qualified for consumption")

    def observe_pr() -> dict[str, object]:
        pr = _observe_review_carrier_pr(
            repository,
            token,
            decision.pr_number,
            decision.issue_number,
            default_branch,
            branch,
            head,
        )
        if pr is None:
            raise RuntimeError("OpenSpec review target PR changed during qualification")
        return carrier_pr_identity(pr)

    needs_integration = openspec_review_needs_integration(decision)
    if not needs_integration and expected_pr_identity is None:
        return None
    observed_pr = observe_pr()
    if expected_pr_identity is not None and observed_pr != expected_pr_identity:
        raise RuntimeError("OpenSpec review target PR does not match the caller's observation")
    if not needs_integration:
        return None
    common, projection = native_openspec_integration(repository, token, head=head, default=default)
    if (
        observe_pr() != observed_pr
        or _current_default_branch(repository, token) != default_branch
        or _ref_head_sha(repository, token, branch) != head
        or _ref_head_sha(repository, token, default_branch) != default
    ):
        raise RuntimeError("OpenSpec review carrier or default moved during native proof")

    return OpenSpecReviewProjection(
        repository=repository,
        pr_number=decision.pr_number,
        change=decision.change,
        branch=branch,
        head_sha=head,
        default_branch=default_branch,
        default_revision=default,
        common_revision=common,
        integrated_tree=projection.tree,
    )


def prove_clean_diverged_openspec_target(
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    expected_change: str,
    pr_number: int,
    expected_head: str | None = None,
    expected_default: str | None = None,
    expected_pr_identity: Mapping[str, object] | None = None,
) -> OpenSpecReviewProjection | None:
    """Prove a fresh review-only projection, or return None for ordinary qualification.

    Callers own action authority and no-file effect scope. Failure is never
    represented by None, and the result is not semantic review or write evidence.
    """
    if (source.role, source.action) not in {
        ("lead", "resolve-question"),
        ("reviewer", "review-openspec"),
    }:
        raise RuntimeError("OpenSpec review projection is not permitted for this action")
    decision = _change_carrier_decision(
        source,
        repository=repository,
        token=token,
        default_branch=default_branch,
        expected_change=expected_change,
        pr_number=pr_number,
    )
    return _prove_clean_diverged_openspec_target(
        decision,
        repository=repository,
        token=token,
        default_branch=default_branch,
        expected_head=expected_head,
        expected_default=expected_default,
        expected_pr_identity=expected_pr_identity,
    )


def _is_historical_merged_carrier(payload: Mapping[str, object]) -> bool:
    merged_at = payload.get("merged_at")
    return (
        payload.get("state") == "closed"
        and payload.get("merged") is True
        and _valid_sha(payload.get("merge_commit_sha"))
        and isinstance(merged_at, str)
        and bool(merged_at.strip())
    )


def _open_pr_payload(
    *,
    repository: str,
    token: str,
    pr_number: int,
    source: WorkerRequest,
    expected_change: str,
    default_branch: str,
    allow_historical_merged_carrier: bool = False,
    expected_branch: str | None = None,
    carrier_decision: ImplementationCarrierQualification | None = None,
    allow_reconciliation: bool = False,
) -> Mapping[str, object]:
    if _current_default_branch(repository, token) != default_branch:
        raise RuntimeError("validation resource repository default branch changed")
    branch = _source_branch(expected_change) if expected_branch is None else expected_branch
    if branch is None:
        raise RuntimeError("validation resource Change branch is invalid")

    issue = _as_mapping(
        cast(object, _github_json(repository, token, f"issues/{source.issue_number}"))
    )
    if (
        issue is None
        or issue.get("state") != "open"
        or _change_from_issue(issue) != expected_change
    ):
        raise RuntimeError("validation resource source Issue/Change identity changed")

    pr = _as_mapping(cast(object, _github_json(repository, token, f"pulls/{pr_number}")))
    if pr is None:
        raise IncompleteGitHubObservation("validation resource target PR observation is incomplete")
    if not (
        (pr.get("state") == "open" and pr.get("merged") is not True)
        or (allow_historical_merged_carrier and _is_historical_merged_carrier(pr))
    ):
        raise RuntimeError("validation resource target PR is not an allowed current carrier")
    head = _as_mapping(pr.get("head"))
    base = _as_mapping(pr.get("base"))
    head_repo = None if head is None else _as_mapping(head.get("repo"))
    base_repo = None if base is None else _as_mapping(base.get("repo"))
    if (
        head is None
        or base is None
        or head_repo is None
        or base_repo is None
        or not _valid_sha(head.get("sha"))
        or not _valid_sha(base.get("sha"))
        or not isinstance(pr.get("body"), str)
    ):
        raise IncompleteGitHubObservation("validation resource target PR linkage is incomplete")
    if (
        pr.get("number") != pr_number
        or head_repo.get("full_name") != repository
        or base_repo.get("full_name") != repository
        or head.get("ref") != branch
        or base.get("ref") != default_branch
        or not _pr_has_nonclosing_issue_link(pr.get("body"), source.issue_number)
    ):
        raise RuntimeError("validation resource target PR linkage is invalid")

    shared_continuation = (
        expected_branch is not None
        and expected_branch != canonical_implementation_branch(expected_change)
    )
    if shared_continuation:
        decision = carrier_decision
        if decision is None:
            if source.action in {
                "implement-change",
                "review-implementation",
                "merge-implementation-pr",
            }:
                decision = _implementation_carrier_decision(
                    source,
                    repository=repository,
                    token=token,
                    default_branch=default_branch,
                    expected_change=expected_change,
                    pr_number=pr_number,
                )
            else:
                decision = _change_carrier_decision(
                    source,
                    repository=repository,
                    token=token,
                    default_branch=default_branch,
                    expected_change=expected_change,
                    pr_number=pr_number,
                )
        allowed = (
            decision.qualified
            or (allow_reconciliation and decision.disposition == "RECONCILIATION_REQUIRED")
            or (allow_historical_merged_carrier and decision.disposition == "HISTORICAL_MERGED")
        )
        if not allowed or decision.pr_number != pr_number or decision.branch != branch:
            raise RuntimeError("validation resource continuation carrier is not qualified")
        return pr

    files = _github_json(repository, token, f"pulls/{pr_number}/files?per_page=100")
    if not isinstance(files, list) or not files or len(files) >= 100:
        raise RuntimeError("validation resource target PR file evidence is incomplete")
    change_prefix = f"openspec/changes/{expected_change}/"
    active_change_names: set[str] = set()
    has_expected_change = False
    for raw_file in files:
        file_payload = _as_mapping(raw_file)
        filename = None if file_payload is None else file_payload.get("filename")
        if not isinstance(filename, str):
            raise RuntimeError("validation resource target PR file evidence is malformed")
        if filename.startswith(change_prefix):
            has_expected_change = True
        if filename.startswith("openspec/changes/"):
            remainder = filename.removeprefix("openspec/changes/")
            change_name = remainder.split("/", 1)[0]
            if change_name and change_name != "archive":
                active_change_names.add(change_name)
    if not has_expected_change or active_change_names != {expected_change}:
        raise RuntimeError(
            "validation resource target PR does not uniquely represent the source Change"
        )
    return pr


def _open_pr_target(
    *,
    repository: str,
    token: str,
    pr_number: int,
    source: WorkerRequest,
    expected_change: str,
    default_branch: str,
    expected_branch: str | None = None,
) -> str:
    pr = _open_pr_payload(
        repository=repository,
        token=token,
        pr_number=pr_number,
        source=source,
        expected_change=expected_change,
        default_branch=default_branch,
        expected_branch=expected_branch,
    )
    head = _as_mapping(pr.get("head"))
    revision = None if head is None else head.get("sha")
    if not _valid_sha(revision):
        raise RuntimeError("validation resource target PR head is incomplete")
    return cast(str, revision)


def _open_prs_for_branch(
    repository: str,
    token: str,
    *,
    branch: str,
    default_branch: str,
) -> tuple[Mapping[str, object], ...]:
    """Observe all open PRs for one exact repository branch/base pair."""

    owner = repository.split("/", 1)[0]
    query = urlencode(
        {
            "state": "open",
            "head": f"{owner}:{branch}",
            "base": default_branch,
            "per_page": 100,
        }
    )
    payload = _github_json(repository, token, f"pulls?{query}")
    if not isinstance(payload, list) or len(payload) >= 100:
        raise RuntimeError("validation resource replacement carrier discovery is incomplete")
    result: list[Mapping[str, object]] = []
    for raw in payload:
        item = _as_mapping(raw)
        if item is None:
            raise RuntimeError("validation resource replacement carrier discovery is malformed")
        result.append(item)
    return tuple(result)


def _review_openspec_required(source: WorkerRequest) -> bool:
    """Derive the OpenSpec review gate from the executable Action model."""

    try:
        action = ModelAction(source.action)
    except ValueError:
        return False
    successors = TRANSITIONS[action].values()
    return any(successor is ModelAction.REVIEW_OPENSPEC for successor in successors)


def _is_executor_task_bookkeeping(
    source: WorkerRequest,
    expected_change: str,
    files: tuple[WorkProductFile, ...],
) -> bool:
    """Allow only the approved non-semantic task-marker update from implementation."""

    return (
        source.role == "executor"
        and source.action == "implement-change"
        and len(files) == 1
        and files[0].path == f"openspec/changes/{expected_change}/tasks.md"
    )


def _is_executor_task_and_implementation_materialization(
    source: WorkerRequest,
    expected_change: str,
    files: tuple[WorkProductFile, ...],
) -> bool:
    """Allow one task checkpoint together with non-OpenSpec implementation files."""

    if source.role != "executor" or source.action != "implement-change":
        return False
    task_path = f"openspec/changes/{expected_change}/tasks.md"
    task_files = tuple(file for file in files if file.path == task_path)
    return len(task_files) == 1 and all(
        not file.path.startswith("openspec/") for file in files if file.path != task_path
    )


def _executor_task_file(
    source: WorkerRequest,
    expected_change: str,
    files: tuple[WorkProductFile, ...],
) -> WorkProductFile | None:
    """Return the one task file allowed in an implementation manifest."""

    if not _is_executor_task_bookkeeping(source, expected_change, files):
        return None
    task_path = f"openspec/changes/{expected_change}/tasks.md"
    return next(file for file in files if file.path == task_path)


def _is_executor_config_authoring(
    source: WorkerRequest,
    expected_change: str,
    files: tuple[WorkProductFile, ...],
) -> bool:
    """Allow only the canonical task-authoring owner after OpenSpec approval."""

    return (
        source.role == "executor"
        and source.action == "implement-change"
        and len(files) == 1
        and files[0].path == "openspec/config.yaml"
        and _valid_change(expected_change)
    )


@dataclass(frozen=True)
class _TaskMarkerDelta:
    checked: tuple[str, ...]
    cleared: tuple[str, ...]


def _task_marker_delta(current: str, candidate: str) -> _TaskMarkerDelta | None:
    """Compare the complete task file; only individual task status bytes may change."""
    current_lines = current.splitlines(keepends=True)
    candidate_lines = candidate.splitlines(keepends=True)
    if len(current_lines) != len(candidate_lines):
        return None

    seen_ids: set[str] = set()
    checked: list[str] = []
    cleared: list[str] = []
    for current_line, candidate_line in zip(current_lines, candidate_lines, strict=True):
        current_match = _TASK_LINE.match(current_line)
        if current_match is not None:
            task_id = current_match.group("id")
            if task_id in seen_ids:
                return None
            seen_ids.add(task_id)
        if current_line == candidate_line:
            continue
        candidate_match = _TASK_LINE.match(candidate_line)
        if (
            current_match is None
            or candidate_match is None
            or candidate_match.group("state") == current_match.group("state")
            or candidate_line != f"- [{candidate_match.group('state')}]" + current_line[5:]
        ):
            return None
        (cleared if candidate_match.group("state") == " " else checked).append(
            current_match.group("id")
        )
    return _TaskMarkerDelta(tuple(checked), tuple(cleared)) if checked or cleared else None


def _task_slices(content: str) -> tuple[tuple[tuple[str, bool], ...], ...] | None:
    """Parse non-empty, uniquely identified task slices in source order."""

    slices: list[list[tuple[str, bool]]] = []
    current_slice: list[tuple[str, bool]] | None = None
    seen_ids: set[str] = set()
    for line in content.splitlines():
        if _SLICE_HEADING.match(line) is not None:
            current_slice = []
            slices.append(current_slice)
            continue
        task = _TASK_LINE.match(line)
        if task is None:
            continue
        if current_slice is None:
            return None
        task_id = task.group("id")
        if task_id in seen_ids:
            return None
        seen_ids.add(task_id)
        current_slice.append((task_id, task.group("state") == "x"))

    if not slices or any(not task_slice for task_slice in slices):
        return None
    return tuple(tuple(task_slice) for task_slice in slices)


def _first_incomplete_slice_task_ids(content: str) -> tuple[str, ...] | None:
    """Return the complete unchecked task set of the first incomplete slice."""

    slices = _task_slices(content)
    if slices is None:
        return None
    for task_slice in slices:
        pending = tuple(task_id for task_id, checked in task_slice if not checked)
        if pending:
            return pending
    return ()


def _previous_completed_slice_task_ids(content: str) -> tuple[str, ...] | None:
    """Return the immediately preceding fully checked slice before the first incomplete one."""

    slices = _task_slices(content)
    if slices is None:
        return None
    for index, task_slice in enumerate(slices):
        if any(not checked for _task_id, checked in task_slice):
            if index == 0 or any(not checked for _task_id, checked in slices[index - 1]):
                return None
            return tuple(task_id for task_id, _checked in slices[index - 1])
    return tuple(task_id for task_id, _checked in slices[-1])


def _task_marker_update_is_checkbox_only(current: str, candidate: str) -> bool:
    """Accept only a non-empty update confined to task checkbox bytes."""

    return _task_marker_delta(current, candidate) is not None


def task_checkpoint_is_exact(
    repository: str,
    token: str,
    *,
    expected_change: str,
    base_sha: str,
    file: WorkProductFile,
    completed_task_ids: tuple[str, ...],
) -> bool:
    """Prove one task checkpoint completes exactly the first incomplete slice."""

    if (
        file.expected_sha is None
        or file.path != f"openspec/changes/{expected_change}/tasks.md"
        or _content_sha_at(
            repository,
            token,
            path=file.path,
            revision=base_sha,
        )
        != file.expected_sha
    ):
        return False
    try:
        current = _content_text_at(repository, token, path=file.path, revision=base_sha)
        candidate = _blob_text(repository, token, file.blob_sha)
    except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError):
        return False
    delta = _task_marker_delta(current, candidate)
    if delta is None:
        return (
            current == candidate
            and _previous_completed_slice_task_ids(current) == completed_task_ids
        )
    if delta.cleared:
        return False
    slices = _task_slices(current)
    if slices is None:
        return False
    for group in slices:
        pending = tuple(task_id for task_id, checked in group if not checked)
        if pending:
            return delta.checked == pending and completed_task_ids == tuple(
                task_id for task_id, _ in group
            )
    return False


def completed_task_bookkeeping_is_current(
    repository: str,
    token: str,
    *,
    change: str,
    revision: str,
    files: tuple[WorkProductFile, ...],
) -> bool:
    """Recognize only an unchanged, fully completed historical task checkpoint."""
    if len(files) != 1:
        return False
    file = files[0]
    if (
        file.path != f"openspec/changes/{change}/tasks.md"
        or file.expected_sha != file.blob_sha
        or _content_sha_at(repository, token, path=file.path, revision=revision) != file.blob_sha
    ):
        return False
    content = _content_text_at(repository, token, path=file.path, revision=revision)
    return (
        _first_incomplete_slice_task_ids(content) == ()
        and _previous_completed_slice_task_ids(content) is not None
    )


def resolve_validation_resource_target(
    plan: ValidationResourcePlan,
    *,
    repository: str,
    token: str,
    default_branch: str,
    allow_pending_continuation: bool = False,
) -> ValidationResourceTarget:
    """Fresh-reauthorize the source and derive exact R from the current PR."""

    if (
        not plan.should_validate
        or plan.source is None
        or plan.pr_number is None
        or plan.expected_change is None
    ):
        raise RuntimeError("validation resource plan is incomplete")
    if (
        not allow_pending_continuation
        and _current_authorized_request(repository, token) != plan.source
    ) or (
        allow_pending_continuation
        and not _pending_source_is_current(
            repository,
            token,
            plan.source,
            plan.expected_change,
        )
    ):
        raise RuntimeError("validation resource source dispatch is stale")
    if plan.source.role == "reviewer" and plan.source.action == "review-implementation":
        decision = _implementation_carrier_decision(
            plan.source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            expected_change=plan.expected_change,
            pr_number=plan.pr_number,
        )
        if (
            decision.disposition not in {"QUALIFIED", "HISTORICAL_MERGED"}
            or decision.head_sha is None
        ):
            raise RuntimeError(
                "validation resource implementation carrier is not qualified for consumption"
            )
        return ValidationResourceTarget(
            repository=repository,
            revision=decision.head_sha,
            correlation=f"effect-request-{plan.source.issue_number}",
            pr_number=plan.pr_number,
            change=plan.expected_change,
            branch=decision.branch,
        )

    if plan.source.role == "reviewer" and plan.source.action == "review-openspec":
        decision = _change_carrier_decision(
            plan.source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            expected_change=plan.expected_change,
            pr_number=plan.pr_number,
        )
        projection = None
        if decision.disposition != "QUALIFIED" or openspec_review_needs_integration(decision):
            projection = _prove_clean_diverged_openspec_target(
                decision,
                repository=repository,
                token=token,
                default_branch=default_branch,
            )
        if decision.head_sha is None:
            raise RuntimeError(
                "validation resource OpenSpec carrier is not qualified for consumption"
            )
        return ValidationResourceTarget(
            repository=repository,
            revision=decision.head_sha,
            correlation=f"effect-request-{plan.source.issue_number}",
            pr_number=plan.pr_number,
            change=plan.expected_change,
            branch=decision.branch,
            review_projection=projection,
        )

    if not _review_openspec_required(plan.source):
        raise RuntimeError("validation resource is not required by the current Action gate")

    revision = _open_pr_target(
        repository=repository,
        token=token,
        pr_number=plan.pr_number,
        source=plan.source,
        expected_change=plan.expected_change,
        default_branch=default_branch,
    )
    return ValidationResourceTarget(
        repository=repository,
        revision=revision,
        correlation=f"effect-request-{plan.source.issue_number}",
        pr_number=plan.pr_number,
        change=plan.expected_change,
        branch=_source_branch(plan.expected_change),
    )


def _content_sha_at(
    repository: str,
    token: str,
    *,
    path: str,
    revision: str,
) -> str | None:
    encoded_path = quote(path, safe="/")
    state = _github_json(
        repository,
        token,
        f"contents/{encoded_path}?{urlencode({'ref': revision})}",
        allow_not_found=True,
    )
    if state is None:
        return None
    payload = _as_mapping(state)
    sha = None if payload is None else payload.get("sha")
    if not _valid_sha(sha):
        raise IncompleteGitHubObservation("work-product current content identity is incomplete")
    return cast(str, sha)


def _content_text_at(
    repository: str,
    token: str,
    *,
    path: str,
    revision: str,
) -> str:
    encoded_path = quote(path, safe="/")
    state = _github_json(
        repository,
        token,
        f"contents/{encoded_path}?{urlencode({'ref': revision})}",
        allow_not_found=False,
    )
    payload = _as_mapping(state)
    content = None if payload is None else payload.get("content")
    encoding = None if payload is None else payload.get("encoding")
    if not isinstance(content, str) or encoding != "base64":
        raise RuntimeError("work-product current content text is incomplete")
    try:
        return base64.b64decode("".join(content.split()), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise RuntimeError("work-product current content is not valid UTF-8") from exc


def _blob_text(repository: str, token: str, blob_sha: str) -> str:
    payload = _as_mapping(cast(object, _github_json(repository, token, f"git/blobs/{blob_sha}")))
    observed_sha = None if payload is None else payload.get("sha")
    content = None if payload is None else payload.get("content")
    encoding = None if payload is None else payload.get("encoding")
    if observed_sha != blob_sha or not isinstance(content, str) or encoding != "base64":
        raise RuntimeError("work-product blob text is incomplete")
    try:
        return base64.b64decode("".join(content.split()), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise RuntimeError("work-product blob is not valid UTF-8") from exc


_NATIVE_QUALITY_SETUP_STEPS = (
    "Set up job",
    "Run actions/checkout@v4",
    "Prove exact quality checkout",
    "Run astral-sh/setup-uv@v6",
    "Run actions/setup-python@v5",
)
_NATIVE_QUALITY_STEPS = ("Ruff lint", "Ruff format check", "Mypy", "Run tests")
_NATIVE_QUALITY_CHECKOUT_LOG = "##[group]Run actual_sha=$(git rev-parse HEAD)"
_NATIVE_QUALITY_SETUP_LOG = "##[group]Run astral-sh/setup-uv@v6"
_ACTIONS_LOG_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\S+Z ")


def _native_quality_receipt(log: str, *, called: bool = False) -> list[str] | None:
    """Read the checkout witness only within the trusted pre-test step boundary."""

    lines = [_ACTIONS_LOG_TIMESTAMP.sub("", line) for line in log.splitlines()]
    if (
        lines.count(_NATIVE_QUALITY_CHECKOUT_LOG) != 1
        or lines.count(_NATIVE_QUALITY_SETUP_LOG) != 1
    ):
        return None
    start = lines.index(_NATIVE_QUALITY_CHECKOUT_LOG)
    end = lines.index(_NATIVE_QUALITY_SETUP_LOG)
    size = 9 if called else 7
    return lines[end - size : end] if end - size > start else None


def _native_quality_step_outcomes(job: Mapping[str, object]) -> tuple[str, ...] | None:
    """Return the complete, ordered native quality step conclusions."""
    required = _NATIVE_QUALITY_SETUP_STEPS + _NATIVE_QUALITY_STEPS
    raw_steps = job.get("steps")
    if not isinstance(raw_steps, list):
        return None
    steps: list[Mapping[str, object]] = []
    for raw in raw_steps:
        step = _as_mapping(raw)
        if step is None:
            return None
        if step.get("name") in required:
            steps.append(step)
    if tuple(step["name"] for step in steps) != required:
        return None
    numbers: list[int] = []
    for step in steps:
        number = step.get("number")
        if type(number) is not int or number <= 0 or step.get("status") != "completed":
            return None
        numbers.append(number)
    if numbers != sorted(set(numbers)):
        return None
    outcomes: list[str] = []
    for step in steps:
        conclusion = step.get("conclusion")
        if not isinstance(conclusion, str):
            return None
        outcomes.append(conclusion)
    return tuple(outcomes)


def native_quality_setup_failure_index(job: Mapping[str, object]) -> int | None:
    """Locate a positively observed fail-fast setup failure, not a verdict."""
    outcomes = _native_quality_step_outcomes(job)
    if job.get("conclusion") != "failure" or outcomes is None or "failure" not in outcomes:
        return None
    failed = outcomes.index("failure")
    skipped = ("skipped",) * (len(outcomes) - failed - 1)
    if (
        failed < len(_NATIVE_QUALITY_SETUP_STEPS)
        and outcomes == ("success",) * failed + ("failure",) + skipped
    ):
        return failed
    return None


def native_quality_witness_matches(
    log: str,
    *,
    repository: str,
    revision: str,
    definition_sha: str,
    run_id: int,
    run_attempt: int,
    source_comment_id: int | None = None,
    verification_correlation: str | None = None,
) -> bool:
    if (source_comment_id is None) != (verification_correlation is None):
        return False
    expected = [
        "##[endgroup]",
        f"quality_repository={repository}",
        f"quality_target_sha={revision}",
        f"quality_checkout_sha={revision}",
        f"quality_definition_sha={definition_sha}",
        f"quality_run_id={run_id}",
        f"quality_run_attempt={run_attempt}",
    ]
    if source_comment_id is not None:
        if (
            type(source_comment_id) is not int
            or source_comment_id <= 0
            or verification_correlation is None
            or re.fullmatch(r"[0-9a-f]{64}", verification_correlation) is None
        ):
            return False
        expected.extend(
            [
                f"quality_source_comment_id={source_comment_id}",
                f"quality_verification_correlation={verification_correlation}",
            ]
        )
    return _native_quality_receipt(log, called=source_comment_id is not None) == expected


def qualify_native_quality_job(
    job: Mapping[str, object],
    log: str,
    *,
    repository: str,
    revision: str,
    definition_sha: str,
    run_id: int,
    run_attempt: int,
    job_id: int,
    job_name: str,
    source_comment_id: int | None = None,
    verification_correlation: str | None = None,
) -> Literal["PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"] | None:
    """Interpret one exact job from a qualified producer and attempt.

    The caller must bind the job and complete job log to the native attempt
    inventory and independently qualify the producer. A pytest step failure
    supplies no claim about an intended assertion or a test-only revision.
    """
    identity = {"id": job_id, "run_id": run_id, "run_attempt": run_attempt}
    if (
        not repository
        or not job_name
        or not _valid_sha(revision)
        or not _valid_sha(definition_sha)
        or any(
            type(expected) is not int
            or expected <= 0
            or type(job.get(field)) is not int
            or job.get(field) != expected
            for field, expected in identity.items()
        )
        or job.get("name") != job_name
        or job.get("status") != "completed"
        or job.get("conclusion") not in ("success", "failure")
    ):
        return None

    step_outcomes = _native_quality_step_outcomes(job)
    if step_outcomes is None:
        return None
    setup_count = len(_NATIVE_QUALITY_SETUP_STEPS)
    if any(outcome != "success" for outcome in step_outcomes[:setup_count]):
        return None

    # Only consume the witness emitted between the checkout proof's command
    # group and the first tooling setup. Later candidate output cannot supply it.
    if not native_quality_witness_matches(
        log,
        repository=repository,
        revision=revision,
        definition_sha=definition_sha,
        run_id=run_id,
        run_attempt=run_attempt,
        source_comment_id=source_comment_id,
        verification_correlation=verification_correlation,
    ):
        return None

    outcomes = step_outcomes[setup_count:]
    if job["conclusion"] == "success":
        return "PASS" if outcomes == ("success",) * len(outcomes) else None
    if "failure" not in outcomes:
        return None
    failed = outcomes.index("failure")
    skipped = ("skipped",) * (len(outcomes) - failed - 1)
    if outcomes != ("success",) * failed + ("failure",) + skipped:
        return None
    return "PYTEST_STEP_FAILURE" if failed == len(outcomes) - 1 else "STATIC_STEP_FAILURE"


def read_native_quality_verdict(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    workflow_blob: str,
    run_id: int,
    run_attempt: int,
    event: str,
    read: Callable[[str, str, str], object],
    log_read: Callable[[str, str, int], str],
) -> Literal["PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"] | None:
    """Project a qualified attempt onto the existing mechanical verdict interface."""
    outcome = read_native_quality_attempt(
        repository,
        token,
        revision=revision,
        branch=branch,
        workflow_blob=workflow_blob,
        run_id=run_id,
        run_attempt=run_attempt,
        event=event,
        read=read,
        log_read=log_read,
    ).outcome
    if outcome == "PASS" or outcome == "STATIC_STEP_FAILURE" or outcome == "PYTEST_STEP_FAILURE":
        return outcome
    return None


def read_native_quality_attempt(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    workflow_blob: str,
    run_id: int,
    run_attempt: int,
    event: str,
    read: Callable[[str, str, str], object],
    log_read: Callable[[str, str, int], str],
    observe_terminal_job: Callable[[NativeQualityJobTiming], None] | None = None,
) -> NativeQualityAttempt:
    """Read an exact ordinary attempt without conflating no verdict and missing evidence.

    The producer blob is selected by the gate owner. Active or incomplete
    evidence cannot authorize another invocation; a terminal no-verdict
    requires positively observed native run/job evidence.
    """
    unknown = NativeQualityAttempt(run_id, run_attempt, "INDETERMINATE")
    pending = NativeQualityAttempt(run_id, run_attempt, "PENDING")
    no_verdict = NativeQualityAttempt(run_id, run_attempt, "NO_VERDICT")
    if (
        not repository
        or not _valid_sha(revision)
        or not _valid_branch(branch)
        or not _valid_sha(workflow_blob)
        or type(run_id) is not int
        or run_id <= 0
        or type(run_attempt) is not int
        or run_attempt <= 0
        or event not in ("push", "pull_request")
    ):
        return unknown
    workflow_path = ".github/workflows/quality.yml"
    try:
        run = _as_mapping(read(repository, token, f"actions/runs/{run_id}/attempts/{run_attempt}"))
        if run is None:
            return unknown
        run_repo = _as_mapping(run.get("repository"))
        head_repo = _as_mapping(run.get("head_repository"))
        if (
            type(run.get("id")) is not int
            or run.get("id") != run_id
            or type(run.get("run_attempt")) is not int
            or run.get("run_attempt") != run_attempt
            or run_repo is None
            or run_repo.get("full_name") != repository
            or head_repo is None
            or head_repo.get("full_name") != repository
            or run.get("path") != workflow_path
            or run.get("event") != event
            or run.get("head_sha") != revision
            or run.get("head_branch") != branch
        ):
            return unknown
        status, conclusion = run.get("status"), run.get("conclusion")
        if status in ("queued", "in_progress", "requested", "waiting", "pending"):
            return pending if conclusion is None else unknown
        no_verdict_conclusions = (
            "cancelled",
            "skipped",
            "timed_out",
            "action_required",
            "startup_failure",
            "stale",
            "neutral",
        )
        if status != "completed" or conclusion not in (
            "success",
            "failure",
            *no_verdict_conclusions,
        ):
            return unknown
        jobs = github_complete_job_inventory(
            repository, token, run_id=run_id, run_attempt=run_attempt, read=read
        )
        if jobs is None:
            return unknown
        if not jobs:
            return no_verdict if conclusion in no_verdict_conclusions else unknown
        if len(jobs) != 1:
            return unknown
        job = jobs[0]
        job_id = job.get("id")
        if (
            type(job_id) is not int
            or job_id <= 0
            or type(job.get("run_id")) is not int
            or job.get("run_id") != run_id
            or type(job.get("run_attempt")) is not int
            or job.get("run_attempt") != run_attempt
            or job.get("head_sha") != revision
            or job.get("name") != "quality"
            or job.get("status") != "completed"
            or job.get("conclusion") != conclusion
        ):
            return unknown
        if conclusion in no_verdict_conclusions:
            return no_verdict

        # A proved fail-fast setup failure is not a mechanical quality verdict.
        # Failed checkout proof is ambiguous; after a successful proof the
        # same exact producer/witness qualification remains necessary.
        failed = native_quality_setup_failure_index(job)
        if failed is not None:
            if failed < 2:
                return no_verdict
            if failed == 2:
                return unknown
        log = log_read(repository, token, job_id)
        receipt = _native_quality_receipt(log)
        if receipt is None or not receipt[4].startswith("quality_definition_sha="):
            return unknown
        definition_sha = receipt[4].removeprefix("quality_definition_sha=")
        verdict = qualify_native_quality_job(
            job,
            log,
            repository=repository,
            revision=revision,
            definition_sha=definition_sha,
            run_id=run_id,
            run_attempt=run_attempt,
            job_id=job_id,
            job_name="quality",
        )
        if verdict is None and not (
            failed is not None
            and failed > 2
            and _valid_sha(definition_sha)
            and native_quality_witness_matches(
                log,
                repository=repository,
                revision=revision,
                definition_sha=definition_sha,
                run_id=run_id,
                run_attempt=run_attempt,
            )
        ):
            return unknown

        if event == "push":
            if definition_sha != revision:
                return unknown
        else:
            if definition_sha == revision:
                return unknown
            commit = _as_mapping(read(repository, token, f"git/commits/{definition_sha}"))
            if commit is None or commit.get("sha") != definition_sha:
                return unknown
            parents = commit.get("parents")
            if not isinstance(parents, list) or len(parents) != 2:
                return unknown
            base, head = (_as_mapping(parent) for parent in parents)
            if (
                base is None
                or not _valid_sha(base.get("sha"))
                or base.get("sha") == revision
                or head is None
                or head.get("sha") != revision
            ):
                return unknown

        # Read immutable Git content at both the selected target and executed
        # definition. Never use the current PR's mutable merge ref as evidence.
        for source in dict.fromkeys((revision, definition_sha)):
            file = _as_mapping(
                read(repository, token, f"contents/{workflow_path}?{urlencode({'ref': source})}")
            )
            if (
                file is None
                or file.get("path") != workflow_path
                or file.get("type") != "file"
                or file.get("sha") != workflow_blob
            ):
                return unknown
        if verdict is None:
            return no_verdict
        result = NativeQualityAttempt(
            run_id,
            run_attempt,
            verdict,
            job_id=job_id,
            checkout_revision=revision,
            definition_revision=definition_sha,
        )
        if observe_terminal_job is not None:
            timing = native_quality_job_timing(result, job)
            if timing is not None:
                observe_terminal_job(timing)
        return result
    except (OSError, RuntimeError, TypeError, ValueError):
        return unknown


@dataclass(frozen=True)
class NativeQualityAttempt:
    """One attempt observation for an already selected exact quality gate."""

    run_id: int
    run_attempt: int
    outcome: Literal[
        "PASS",
        "STATIC_STEP_FAILURE",
        "PYTEST_STEP_FAILURE",
        "NO_VERDICT",
        "PENDING",
        "INDETERMINATE",
    ]
    job_id: int | None = None
    checkout_revision: str | None = None
    definition_revision: str | None = None
    source_comment_id: int | None = None


@dataclass(frozen=True)
class NativeQualityJobTiming:
    """One exact terminal job clock, local to its qualified observation."""

    attempt: NativeQualityAttempt
    started_at: str
    completed_at: str


def native_quality_job_timing(
    attempt: NativeQualityAttempt, job: Mapping[str, object]
) -> NativeQualityJobTiming | None:
    expected_head = (
        attempt.checkout_revision
        if attempt.source_comment_id is None
        else attempt.definition_revision
    )
    started, completed = job.get("started_at"), job.get("completed_at")
    if (
        attempt.outcome not in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
        or attempt.job_id is None
        or job.get("id") != attempt.job_id
        or job.get("run_id") != attempt.run_id
        or job.get("run_attempt") != attempt.run_attempt
        or job.get("head_sha") != expected_head
        or job.get("status") != "completed"
        or job.get("conclusion") != ("success" if attempt.outcome == "PASS" else "failure")
        or not isinstance(started, str)
        or not isinstance(completed, str)
    ):
        return None
    return NativeQualityJobTiming(attempt, started, completed)


def reduce_native_quality_attempts(
    attempts: tuple[NativeQualityAttempt, ...] | None,
) -> Literal["PASS", "FAIL", "CONFLICT", "NO_VERDICT", "PENDING", "INDETERMINATE"]:
    """Reduce every attempt for one exact gate without granting dispatch authority.

    The caller supplies a complete inventory or None. NO_VERDICT on an attempt
    requires positively observed terminal evidence, including a qualified absence
    of a usable job. Attempts used for historical settlement remain available
    independently of this current aggregate.
    """
    if attempts is None:
        return "INDETERMINATE"
    identities = {(item.run_id, item.run_attempt) for item in attempts}
    if len(identities) != len(attempts) or any(
        type(value) is not int or value <= 0 for identity in identities for value in identity
    ):
        return "INDETERMINATE"

    failures = {"STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"}
    outcomes = {item.outcome for item in attempts}
    if not outcomes <= {"PASS", "NO_VERDICT", "PENDING", *failures}:
        return "INDETERMINATE"
    if "PENDING" in outcomes:
        return "PENDING"
    if outcomes & failures:
        return "CONFLICT" if "PASS" in outcomes else "FAIL"
    return "PASS" if "PASS" in outcomes else "NO_VERDICT"


_IMPLEMENTATION_VERIFICATION_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("uv", "run", "pytest"),
    ("uv", "run", "ruff", "check", "."),
    ("uv", "run", "ruff", "format", "--check", "."),
    ("uv", "run", "mypy", "src", "tests"),
)
_VERIFICATION_SECRET_ENVIRONMENT_KEYS = frozenset(
    {
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_ID_TOKEN_REQUEST_URL",
        "ACTIONS_RUNTIME_TOKEN",
        "GH_TOKEN",
        "GITHUB_TOKEN",
        # Candidate pytest is untrusted checkout code. It must never inherit
        # the parent application step's runner command files: tests can write
        # fake recovery output paths without knowing any repository token.
        "GITHUB_OUTPUT",
        "GITHUB_ENV",
        "GITHUB_PATH",
        "GITHUB_STEP_SUMMARY",
        "GITHUB_STATE",
    }
)


def _candidate_subprocess_environment(token: str) -> dict[str, str]:
    """Give Git fetch credentials only to the checkout, never to candidate code."""

    authorization = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in _VERIFICATION_SECRET_ENVIRONMENT_KEYS
    }
    environment.update(
        {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {authorization}",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def _run_candidate_command(
    command: tuple[str, ...],
    *,
    cwd: Path,
    environment: Mapping[str, str],
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(  # noqa: S603 - fixed repository-owned commands
            command,
            cwd=cwd,
            env=dict(environment),
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _verify_git_blob_identity(oid: str, contents: bytes) -> None:
    calculated = hashlib.sha1(  # noqa: S324 - Git SHA-1 object identity
        f"blob {len(contents)}\0".encode() + contents, usedforsecurity=False
    ).hexdigest()
    if calculated != oid:
        raise RuntimeError("native integration Git blob identity contradicts")


def _read_exact_ingress_blob(repository: str, token: str, oid: str) -> bytes:
    try:
        payload = _as_mapping(_github_json(repository, token, f"git/blobs/{oid}"))
    except HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("native integration desired Git blob is absent") from exc
        raise
    if payload is None or not _valid_sha(payload.get("sha")):
        raise IncompleteGitHubObservation("native integration desired Git blob is unavailable")
    content, size = payload.get("content"), payload.get("size")
    if payload["sha"] != oid or payload.get("type", "blob") != "blob":
        raise RuntimeError("native integration desired Git blob identity or type contradicts")
    if (
        payload.get("encoding") != "base64"
        or not isinstance(content, str)
        or type(size) is not int
        or size < 0
    ):
        raise IncompleteGitHubObservation("native integration desired Git blob is incomplete")
    try:
        decoded = base64.b64decode("".join(content.split()), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise IncompleteGitHubObservation(
            "native integration desired Git blob is incomplete"
        ) from exc
    if len(decoded) != size:
        raise IncompleteGitHubObservation("native integration desired Git blob size is incomplete")
    return decoded


@dataclass(frozen=True)
class _NativeIntegration:
    tree: str
    authored_tree: str
    carrier_tree: str
    carrier: Mapping[str, tuple[str, str, str]]
    default: Mapping[str, tuple[str, str, str]]
    common: Mapping[str, tuple[str, str, str]]
    normalized: Mapping[str, tuple[str, str, str]]
    generated: Mapping[str, bytes]


def _native_clean_integration_tree(
    repository: str,
    token: str,
    *,
    carrier: str,
    default: str,
    common: str,
    files: tuple[WorkProductFile, ...],
    marker_only: bool = False,
) -> _NativeIntegration:
    """Fetch exact object identities and let Git determine the complete integration."""
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None or not all(
        _valid_sha(value) for value in (carrier, default, common)
    ):
        raise IncompleteGitHubObservation("native integration identities are incomplete")
    with TemporaryDirectory(prefix="scheduled-agent-git-proof-") as directory:
        checkout = Path(directory)
        fetch_environment = {
            key: value
            for key, value in _candidate_subprocess_environment(token).items()
            if not key.startswith("GIT_")
            or key
            in {"GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_TERMINAL_PROMPT"}
        }
        fetch_environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        local_environment = {
            key: value
            for key, value in fetch_environment.items()
            if key not in {"GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"}
        }

        def invoke(*args: str, fetch: bool = False) -> subprocess.CompletedProcess[str]:
            result = _run_candidate_command(
                ("git", *args),
                cwd=checkout,
                environment=fetch_environment if fetch else local_environment,
            )
            if result is None:
                raise IncompleteGitHubObservation("native integration command is unavailable")
            return result

        def git(*args: str, fetch: bool = False) -> str:
            result = invoke(*args, fetch=fetch)
            if result.returncode != 0:
                raise IncompleteGitHubObservation("native integration objects are unavailable")
            return result.stdout

        def native_blob(oid: str) -> bytes:
            try:
                raw = subprocess.run(  # noqa: S603 - fixed Git operation and verified object ID
                    ("git", "cat-file", "blob", oid),  # noqa: S607 - existing Git executable
                    cwd=checkout,
                    env=local_environment,
                    capture_output=True,
                    check=False,
                    timeout=900,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise IncompleteGitHubObservation(
                    "native integration Git blob is unavailable"
                ) from exc
            if raw.returncode != 0:
                raise IncompleteGitHubObservation("native integration Git blob is unavailable")
            return raw.stdout

        git("init", "--quiet", "--bare", "--template=")
        git(
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-recurse-submodules",
            f"https://github.com/{repository}.git",
            carrier,
            default,
            fetch=True,
        )
        if (
            git("rev-parse", "--verify", f"{carrier}^{{commit}}").strip() != carrier
            or git("rev-parse", "--verify", f"{default}^{{commit}}").strip() != default
            or git("merge-base", "--all", carrier, default).splitlines() != [common]
        ):
            raise RuntimeError("native integration commit or unique best merge base contradicts")
        result = invoke("merge-tree", "--write-tree", carrier, default)
        if result.returncode == 1:
            raise RuntimeError("native integration has a real Git conflict")
        tree = result.stdout.strip()
        if result.returncode != 0 or not _valid_sha(tree):
            raise IncompleteGitHubObservation("native integration tree is unavailable")

        def entries(revision: str) -> dict[str, tuple[str, str, str]]:
            entries: dict[str, tuple[str, str, str]] = {}
            records = git("ls-tree", "-rz", "--full-tree", revision).split("\0")
            if records[-1] != "":
                raise IncompleteGitHubObservation("native integration tree output was incomplete")
            for record in records[:-1]:
                fields, _, path = record.partition("\t")
                metadata = fields.split()
                if (
                    not _valid_repo_path(path)
                    or path in entries
                    or len(metadata) != 3
                    or not _valid_sha(metadata[2])
                    or (metadata[0], metadata[1])
                    not in {
                        ("100644", "blob"),
                        ("100755", "blob"),
                        ("120000", "blob"),
                        ("160000", "commit"),
                    }
                ):
                    raise IncompleteGitHubObservation(
                        "native integration tree entry was incomplete"
                    )
                entries[path] = (metadata[0], metadata[1], metadata[2])
            return entries

        before, deployed, ancestor, normalized = (
            entries(r) for r in (carrier, default, common, tree)
        )
        git("read-tree", tree)
        qualified_desired: set[str] = set()
        if marker_only and len(files) != 1:
            raise RuntimeError("native integration requires an exact marker-only manifest")
        for file in files:
            entry = normalized.get(file.path)
            if (
                entry is None
                or entry[:2] not in {("100644", "blob"), ("100755", "blob")}
                or entry[2] != file.expected_sha
            ):
                raise RuntimeError("native integration manifest preimage is stale or unsafe")
            if marker_only and before.get(file.path) != entry:
                raise RuntimeError("native marker integration changed the exact carrier preimage")
            if file.blob_sha not in qualified_desired:
                observed_kind = invoke("cat-file", "-t", file.blob_sha)
                if observed_kind.returncode == 0:
                    if observed_kind.stdout.strip() != "blob":
                        raise RuntimeError("native integration desired Git object is not a blob")
                    data = native_blob(file.blob_sha)
                else:
                    # The worker may have staged an unreferenced blob at the
                    # existing GitHub ingress. Try only the exact authorized OID.
                    data = _read_exact_ingress_blob(repository, token, file.blob_sha)
                _verify_git_blob_identity(file.blob_sha, data)
                if marker_only:
                    original = native_blob(entry[2])
                    if not _task_marker_update_is_checkbox_only(
                        original.decode("utf-8"), data.decode("utf-8")
                    ):
                        raise RuntimeError("native integration task update is not checkbox-only")
                qualified_desired.add(file.blob_sha)
            git("update-index", "--cacheinfo", entry[0], file.blob_sha, file.path)
        # The already proven blob may exist only on GitHub. Native Git still
        # computes the exact tree without copying that object into this repo.
        authored_tree = git("write-tree", "--missing-ok").strip()
        if not _valid_sha(authored_tree):
            raise IncompleteGitHubObservation("native integration authored tree is unavailable")
        existing = {
            oid
            for snapshot in (before, deployed, ancestor)
            for _, kind, oid in snapshot.values()
            if kind == "blob"
        }
        generated: dict[str, bytes] = {}
        for _, kind, oid in normalized.values():
            if kind != "blob" or oid in existing or oid in generated:
                continue
            contents = native_blob(oid)
            _verify_git_blob_identity(oid, contents)
            generated[oid] = contents
        carrier_tree = git("rev-parse", "--verify", f"{carrier}^{{tree}}").strip()
        if not _valid_sha(carrier_tree):
            raise IncompleteGitHubObservation("native integration carrier tree is unavailable")
        return _NativeIntegration(
            tree, authored_tree, carrier_tree, before, deployed, ancestor, normalized, generated
        )


def _report_candidate_verification_failure(
    stage: str,
    *,
    path: str | None = None,
    command: tuple[str, ...] | None = None,
    returncode: int | None = None,
) -> None:
    """Emit non-authoritative diagnostics for a fail-closed verifier result."""

    payload: dict[str, object] = {
        "implementation_candidate_verification": "failed",
        "stage": stage,
    }
    if path is not None:
        payload["path"] = path
    if command is not None:
        payload["command"] = list(command)
    if returncode is not None:
        payload["returncode"] = returncode
    print(json.dumps(payload, sort_keys=True), file=sys.stderr)


def _candidate_path(checkout: Path, path: str) -> Path | None:
    """Resolve one manifest path without following a carrier symlink."""

    if not _valid_repo_path(path):
        return None
    target = checkout.joinpath(*PurePosixPath(path).parts)
    try:
        relative = target.relative_to(checkout)
    except ValueError:
        return None
    current = checkout
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            return None
    return target


def verify_implementation_candidate(
    repository: str,
    token: str,
    *,
    base_sha: str,
    base_ref: str | None = None,
    current_revision: str,
    files: tuple[WorkProductFile, ...],
) -> bool:
    """Run repository quality against the exact candidate before ACCEPT.

    The candidate is reconstructed in an invocation-local checkout of its
    exact carrier base.  Only the referenced blobs are overlaid, so the
    commands observe the same bytes that the later content-addressed
    materialization will apply.  The checkout and all quality commands are
    ephemeral; they never create a repository ref or GitHub object.
    """

    if not files or all(file.path.startswith("openspec/") for file in files):
        return True
    if (
        not _valid_sha(base_sha)
        or not _valid_sha(current_revision)
        or (base_ref is not None and not _valid_branch(base_ref))
    ):
        return False

    blob_contents: dict[str, str] = {}
    for file in files:
        try:
            blob_contents[file.path] = _blob_text(repository, token, file.blob_sha)
        except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError):
            _report_candidate_verification_failure("blob", path=file.path)
            return False

    with TemporaryDirectory(prefix="scheduled-agent-candidate-") as temporary_directory:
        checkout = Path(temporary_directory)
        fetch_environment = _candidate_subprocess_environment(token)
        setup_commands: tuple[tuple[str, ...], ...] = (
            ("git", "init", "--quiet"),
            ("git", "remote", "add", "origin", f"https://github.com/{repository}.git"),
            (
                "git",
                "fetch",
                "--quiet",
                "--depth=1",
                "origin",
                base_sha if base_ref is None else f"refs/heads/{base_ref}",
            ),
            ("git", "checkout", "--quiet", "--detach", base_sha),
        )
        for setup_command in setup_commands:
            result = _run_candidate_command(
                setup_command,
                cwd=checkout,
                environment=fetch_environment,
            )
            if result is None or result.returncode != 0:
                _report_candidate_verification_failure(
                    "checkout",
                    command=setup_command,
                    returncode=None if result is None else result.returncode,
                )
                return False

        verification_environment = {
            key: value
            for key, value in fetch_environment.items()
            if not key.startswith("GIT_CONFIG_")
        }
        observed = _run_candidate_command(
            ("git", "rev-parse", "HEAD"),
            cwd=checkout,
            environment=verification_environment,
        )
        if observed is None or observed.returncode != 0 or observed.stdout.strip() != base_sha:
            _report_candidate_verification_failure(
                "head-identity",
                command=("git", "rev-parse", "HEAD"),
                returncode=None if observed is None else observed.returncode,
            )
            return False

        try:
            for path, content in blob_contents.items():
                target = _candidate_path(checkout, path)
                if target is None:
                    return False
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
        except (OSError, UnicodeError):
            _report_candidate_verification_failure("overlay")
            return False

        for command in _IMPLEMENTATION_VERIFICATION_COMMANDS:
            result = _run_candidate_command(
                command,
                cwd=checkout,
                environment=verification_environment,
            )
            if result is None or result.returncode != 0:
                _report_candidate_verification_failure(
                    "quality",
                    command=command,
                    returncode=None if result is None else result.returncode,
                )
                return False
    return True


@overload
def _ref_head_sha(
    repository: str,
    token: str,
    branch: str,
    *,
    allow_not_found: Literal[False] = False,
) -> str: ...


@overload
def _ref_head_sha(
    repository: str,
    token: str,
    branch: str,
    *,
    allow_not_found: Literal[True],
) -> str | None: ...


def _ref_head_sha(
    repository: str,
    token: str,
    branch: str,
    *,
    allow_not_found: bool = False,
) -> str | None:
    state = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"git/ref/heads/{quote(branch, safe='/')}",
                allow_not_found=allow_not_found,
            ),
        )
    )
    if state is None and allow_not_found:
        return None
    obj = None if state is None else _as_mapping(state.get("object"))
    sha = None if obj is None else obj.get("sha")
    if not _valid_sha(sha):
        raise IncompleteGitHubObservation("work-product ref observation is incomplete")
    return cast(str, sha)


def _revision_matches_manifest(
    repository: str,
    token: str,
    *,
    base_sha: str,
    revision: str,
    manifest: WorkProductManifest,
) -> bool:
    """Recognize an already-applied exact manifest without creating another commit."""

    comparison = _as_mapping(
        cast(object, _github_json(repository, token, f"compare/{base_sha}...{revision}"))
    )
    base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    files = None if comparison is None else comparison.get("files")
    commits = None if comparison is None else comparison.get("commits")
    ahead_by = None if comparison is None else comparison.get("ahead_by")
    behind_by = None if comparison is None else comparison.get("behind_by")
    if (
        comparison is None
        or comparison.get("status") != "ahead"
        or isinstance(ahead_by, bool)
        or not isinstance(ahead_by, int)
        or ahead_by != 1
        or isinstance(behind_by, bool)
        or not isinstance(behind_by, int)
        or behind_by != 0
        or comparison.get("too_large") is True
        or not _valid_sha(base_sha)
        or not _valid_sha(revision)
        or base_commit is None
        or base_commit.get("sha") != base_sha
        or not isinstance(commits, list)
        or len(commits) != 1
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        return False
    try:
        paths = _comparison_paths_from_file_entries(
            files,
            malformed_error="work-product manifest comparison paths are incomplete",
        )
    except RuntimeError:
        return False
    if paths != {file.path for file in manifest.files}:
        return False
    commit = _as_mapping(cast(object, _github_json(repository, token, f"git/commits/{revision}")))
    parents = None if commit is None else commit.get("parents")
    parent = None if not isinstance(parents, list) or len(parents) != 1 else _as_mapping(parents[0])
    if (
        commit is None
        or commit.get("sha") != revision
        or commit.get("message") != manifest.message
        or parent is None
        or parent.get("sha") != base_sha
    ):
        return False
    return all(
        _content_sha_at(repository, token, path=file.path, revision=revision) == file.blob_sha
        for file in manifest.files
    )


def _comparison_paths_from_file_entries(
    files: object,
    *,
    malformed_error: str,
    reject_duplicate_filenames: bool = True,
) -> set[str]:
    """Return complete changed-path evidence including both ends of renames."""

    if not isinstance(files, list):
        raise RuntimeError(malformed_error)
    paths: set[str] = set()
    filenames: set[str] = set()
    previous_filenames: set[str] = set()
    valid_statuses = {"added", "modified", "removed", "renamed"}
    for raw_file in files:
        file = _as_mapping(raw_file)
        filename = None if file is None else file.get("filename")
        status = None if file is None else file.get("status")
        previous_filename = None if file is None else file.get("previous_filename")
        if (
            not isinstance(filename, str)
            or not filename
            or not isinstance(status, str)
            or status not in valid_statuses
        ):
            raise RuntimeError(malformed_error)
        if filename in previous_filenames or (reject_duplicate_filenames and filename in filenames):
            raise RuntimeError(malformed_error)
        filenames.add(filename)
        paths.add(filename)
        if status == "renamed":
            if (
                not isinstance(previous_filename, str)
                or not previous_filename
                or previous_filename == filename
                or previous_filename in filenames
                or previous_filename in previous_filenames
            ):
                raise RuntimeError(malformed_error)
            previous_filenames.add(previous_filename)
            paths.add(previous_filename)
        elif previous_filename is not None:
            raise RuntimeError(malformed_error)
    return paths


def _comparison_file_paths(
    repository: str,
    token: str,
    *,
    base_sha: str,
    revision: str,
) -> set[str]:
    comparison = _as_mapping(
        cast(object, _github_json(repository, token, f"compare/{base_sha}...{revision}"))
    )
    files = None if comparison is None else comparison.get("files")
    if (
        comparison is None
        or comparison.get("too_large") is True
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        raise RuntimeError("work-product reconciliation file comparison is incomplete")
    return _comparison_paths_from_file_entries(
        files,
        malformed_error="work-product reconciliation file comparison is malformed",
    )


def _ancestor_comparison_paths(
    repository: str,
    token: str,
    *,
    base_sha: str,
    revision: str,
) -> set[str]:
    """Return complete changed-path evidence only when base is an exact ancestor."""

    comparison = _as_mapping(
        cast(object, _github_json(repository, token, f"compare/{base_sha}...{revision}"))
    )
    base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    ahead_by = None if comparison is None else comparison.get("ahead_by")
    behind_by = None if comparison is None else comparison.get("behind_by")
    files = None if comparison is None else comparison.get("files")
    status = None if comparison is None else comparison.get("status")
    if (
        comparison is None
        or status not in {"ahead", "identical"}
        or base_commit is None
        or base_commit.get("sha") != base_sha
        or not isinstance(ahead_by, int)
        or isinstance(ahead_by, bool)
        or ahead_by < 0
        or not isinstance(behind_by, int)
        or isinstance(behind_by, bool)
        or behind_by != 0
        or (status == "identical" and ahead_by != 0)
        or (status == "ahead" and ahead_by == 0)
        or comparison.get("too_large") is True
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        raise RuntimeError("work-product historical carrier ancestry evidence is incomplete")

    return _comparison_paths_from_file_entries(
        files,
        malformed_error="work-product historical carrier path evidence is malformed",
        reject_duplicate_filenames=True,
    )


def openspec_review_revision_applies(
    repository: str,
    token: str,
    *,
    change: str,
    reviewed_revision: str,
    head_revision: str,
) -> bool:
    """Reuse ancestry and exact checkbox-only proof for semantic review applicability."""

    if not _valid_sha(reviewed_revision) or not _valid_sha(head_revision):
        return False
    if reviewed_revision == head_revision:
        return True
    task_path = f"openspec/changes/{change}/tasks.md"
    try:
        paths = _ancestor_comparison_paths(
            repository, token, base_sha=reviewed_revision, revision=head_revision
        )
        semantic_paths = {path for path in paths if path.startswith("openspec/")}
        if not semantic_paths:
            return True
        if semantic_paths != {task_path}:
            return False
        reviewed = _content_text_at(repository, token, path=task_path, revision=reviewed_revision)
        current = _content_text_at(repository, token, path=task_path, revision=head_revision)
        return _task_marker_update_is_checkbox_only(reviewed, current)
    except (HTTPError, OSError, RuntimeError, ValueError):
        return False


def _safe_historical_carrier_reconciliation(
    repository: str,
    token: str,
    *,
    historical_base_sha: str,
    authorization_revision: str,
    carrier_revision: str,
    manifest: WorkProductManifest,
) -> None:
    """Prove a stale-base PR can be reconciled without losing concurrent work."""

    if (
        not _valid_sha(historical_base_sha)
        or historical_base_sha == authorization_revision
        or not _valid_sha(authorization_revision)
        or not _valid_sha(carrier_revision)
    ):
        raise RuntimeError("work-product historical carrier base identity is invalid")

    default_paths = _ancestor_comparison_paths(
        repository,
        token,
        base_sha=historical_base_sha,
        revision=authorization_revision,
    )
    carrier_paths = _ancestor_comparison_paths(
        repository,
        token,
        base_sha=historical_base_sha,
        revision=carrier_revision,
    )
    manifest_paths = {file.path for file in manifest.files}
    if default_paths.intersection(carrier_paths) or default_paths.intersection(manifest_paths):
        raise RuntimeError("work-product historical carrier overlaps default-branch changes")

    for file in manifest.files:
        observed_sha = _content_sha_at(
            repository,
            token,
            path=file.path,
            revision=carrier_revision,
        )
        allowed_shas: set[str | None] = {file.blob_sha}
        if file.expected_sha is not None:
            allowed_shas.add(file.expected_sha)
        else:
            allowed_shas.add(None)
        if observed_sha not in allowed_shas:
            raise RuntimeError("work-product expected content SHA is stale at historical PR head")


def _reconciliation_tree_elements(
    repository: str,
    token: str,
    *,
    default_revision: str,
    carrier_revision: str,
    manifest: WorkProductManifest,
) -> list[dict[str, object]]:
    """Build a safe overlay for a stale carrier on the current default branch.

    The branch tree remains the base so carrier-only work is preserved. Default
    changes are overlaid only when the carrier did not also change that path.
    An unresolved overlap remains fail-closed unless the worker supplied that
    path explicitly in the manifest.
    """

    comparison = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"compare/{default_revision}...{carrier_revision}",
            ),
        )
    )
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    merge_base_sha = None if merge_base is None else merge_base.get("sha")
    if not _valid_sha(merge_base_sha):
        raise RuntimeError("work-product reconciliation merge-base identity is incomplete")

    default_changed = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=default_revision,
    )
    carrier_changed = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=carrier_revision,
    )
    manifest_paths = {file.path for file in manifest.files}
    for path in sorted((default_changed & carrier_changed) - manifest_paths):
        default_sha = _content_sha_at(
            repository,
            token,
            path=path,
            revision=default_revision,
        )
        carrier_sha = _content_sha_at(
            repository,
            token,
            path=path,
            revision=carrier_revision,
        )
        if default_sha != carrier_sha:
            raise RuntimeError("work-product reconciliation has an unresolved overlapping change")

    tree_elements: list[dict[str, object]] = []
    for path in sorted((default_changed - carrier_changed) - manifest_paths):
        default_sha = _content_sha_at(repository, token, path=path, revision=default_revision)
        carrier_sha = _content_sha_at(repository, token, path=path, revision=carrier_revision)
        if default_sha == carrier_sha:
            continue
        if default_sha is None:
            if carrier_sha is not None:
                tree_elements.append(
                    {
                        "path": path,
                        "mode": "100644",
                        "type": "blob",
                        "sha": None,
                    }
                )
            continue
        tree_elements.append(
            {
                "path": path,
                "mode": "100644",
                "type": "blob",
                "sha": default_sha,
            }
        )

    tree_elements.extend(
        {
            "path": file.path,
            "mode": "100644",
            "type": "blob",
            "sha": file.blob_sha,
        }
        for file in manifest.files
    )
    return tree_elements


def _default_branch_is_ancestor(
    repository: str,
    token: str,
    *,
    default_revision: str,
    revision: str,
) -> bool:
    comparison = _as_mapping(
        cast(
            object,
            _github_json(repository, token, f"compare/{default_revision}...{revision}"),
        )
    )
    status = None if comparison is None else comparison.get("status")
    behind_by = None if comparison is None else comparison.get("behind_by")
    if (
        comparison is None
        or status not in {"ahead", "behind", "diverged", "identical"}
        or not isinstance(behind_by, int)
        or isinstance(behind_by, bool)
        or behind_by < 0
    ):
        raise RuntimeError("work-product default-branch ancestry observation is incomplete")
    return behind_by == 0


def _manifest_content_matches(
    repository: str,
    token: str,
    *,
    revision: str,
    manifest: WorkProductManifest,
) -> bool:
    return bool(manifest.files) and all(
        _content_sha_at(repository, token, path=file.path, revision=revision) == file.blob_sha
        for file in manifest.files
    )


def _reconciliation_message(change: str) -> str:
    return f"Reconcile default-branch ancestry for {change}"


def _is_reconciled_work_product_revision(
    repository: str,
    token: str,
    *,
    base_sha: str,
    revision: str,
    manifest: WorkProductManifest,
    expected_change: str,
    authorization_revision: str,
    seen: frozenset[str] = frozenset(),
) -> bool:
    """Recognize an application-built two-parent reconciliation commit."""

    if revision in seen:
        return False
    commit = _as_mapping(cast(object, _github_json(repository, token, f"git/commits/{revision}")))
    parents = None if commit is None else commit.get("parents")
    if (
        commit is None
        or not isinstance(parents, list)
        or len(parents) != 2
        or not _manifest_content_matches(
            repository,
            token,
            revision=revision,
            manifest=manifest,
        )
    ):
        return False
    parent_shas: list[str] = []
    for raw_parent in parents:
        parent = _as_mapping(raw_parent)
        parent_sha = None if parent is None else parent.get("sha")
        if not _valid_sha(parent_sha):
            return False
        parent_shas.append(cast(str, parent_sha))
    if not _default_branch_is_ancestor(
        repository,
        token,
        default_revision=parent_shas[1],
        revision=authorization_revision,
    ):
        return False
    if parent_shas[0] == base_sha:
        return commit.get("message") == manifest.message
    if commit.get("message") != _reconciliation_message(expected_change):
        return False
    try:
        reconciled_paths = _comparison_file_paths(
            repository,
            token,
            base_sha=authorization_revision,
            revision=revision,
        )
    except RuntimeError:
        reconciled_paths = set()
    if reconciled_paths == {file.path for file in manifest.files}:
        return True
    if _revision_matches_manifest(
        repository,
        token,
        base_sha=base_sha,
        revision=parent_shas[0],
        manifest=manifest,
    ):
        return True
    return _is_reconciled_work_product_revision(
        repository,
        token,
        base_sha=base_sha,
        revision=parent_shas[0],
        manifest=manifest,
        expected_change=expected_change,
        authorization_revision=authorization_revision,
        seen=seen | {revision},
    )


def _verify_default_only_content(
    repository: str,
    token: str,
    *,
    default_revision: str,
    branch_revision: str,
) -> None:
    """Ensure reconciliation does not discard default-only changes."""

    comparison = _as_mapping(
        cast(
            object,
            _github_json(repository, token, f"compare/{default_revision}...{branch_revision}"),
        )
    )
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    merge_base_sha = None if merge_base is None else merge_base.get("sha")
    if not _valid_sha(merge_base_sha):
        raise RuntimeError("work-product reconciliation merge-base identity is incomplete")

    default_paths = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=default_revision,
    )
    branch_paths = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=branch_revision,
    )
    for path in default_paths - branch_paths:
        if _content_sha_at(repository, token, path=path, revision=default_revision) != (
            _content_sha_at(repository, token, path=path, revision=branch_revision)
        ):
            raise RuntimeError("work-product reconciliation would discard default-branch content")


def _exact_head_checks_pass(repository: str, token: str, head_sha: str) -> bool:
    payload = _as_mapping(
        cast(
            object,
            _github_json(repository, token, f"commits/{head_sha}/check-runs?per_page=100"),
        )
    )
    total_count = None if payload is None else payload.get("total_count")
    raw_runs = None if payload is None else payload.get("check_runs")
    if (
        not isinstance(total_count, int)
        or isinstance(total_count, bool)
        or total_count <= 0
        or not isinstance(raw_runs, list)
        or total_count != len(raw_runs)
    ):
        return False
    return all(
        isinstance(run, Mapping)
        and run.get("status") == "completed"
        and run.get("conclusion") in _ACCEPTED_CHECK_CONCLUSIONS
        for run in raw_runs
    )


def _replacement_carrier_plan(
    *,
    repository: str,
    issue_number: int,
    change: str,
    action: str,
    authorization_revision: str,
    branch: str,
    revision: str,
    default_branch: str,
    historical_pr_number: int,
) -> CarrierPlan:
    """Build the existing pull-request carrier plan for merged-history continuation."""

    title = f"OpenSpec: {change} continuation"
    body = f"Continue OpenSpec change `{change}` after the merged carrier.\n\nRefs #{issue_number}"
    return make_carrier_plan(
        repository=repository,
        issue_number=issue_number,
        change=change,
        action=action,
        authorization_revision=authorization_revision,
        operation="pull-request-create",
        target={
            "head_ref": branch,
            "base_ref": default_branch,
            "repository": repository,
            "historical_pull_request": historical_pr_number,
        },
        expected={
            "head_ref": branch,
            "head_sha": revision,
            "base_ref": default_branch,
            "base_sha": authorization_revision,
            "existing_pr_count": 0,
            "historical_pull_request": historical_pr_number,
        },
        requested={
            "title": title,
            "body": body,
            "head": branch,
            "base": default_branch,
            "draft": False,
            "head_sha": revision,
        },
        expected_postcondition={
            "repository": repository,
            "issue_number": issue_number,
            "state": "open",
            "merged": False,
            "title": title,
            "body": body,
            "draft": False,
            "head_ref": branch,
            "head_sha": revision,
            "base_ref": default_branch,
            "base_sha": authorization_revision,
        },
    )


def _construct_work_product(
    plan: WorkProductPlan,
    *,
    repository: str,
    token: str,
    default_branch: str,
    authorization_revision: str,
    allow_pending_continuation: bool = False,
    before_write: Callable[[], None] | None = None,
) -> ValidationResourceTarget:
    """Construct one exact commit and hand open-PR head movement to a carrier."""

    if (
        not plan.should_apply
        or plan.source is None
        or plan.pr_number is None
        or plan.expected_change is None
        or plan.manifest is None
    ):
        raise RuntimeError("work-product plan is incomplete")
    if not _valid_sha(authorization_revision):
        raise RuntimeError("work-product authorization revision is incomplete")
    if _ref_head_sha(repository, token, default_branch) != authorization_revision:
        raise RuntimeError("work-product default-branch authorization is stale")
    if (
        not allow_pending_continuation
        and _current_authorized_request(repository, token) != plan.source
    ) or (
        allow_pending_continuation
        and not _pending_source_is_current(
            repository,
            token,
            plan.source,
            plan.expected_change,
        )
    ):
        raise RuntimeError("work-product source dispatch is stale")
    carrier_decision: ImplementationCarrierQualification | None = None
    expected_branch: str | None = None
    if plan.source.role == "executor" and plan.source.action == "implement-change":
        expected_branch = plan.manifest.branch
        canonical_branch = canonical_implementation_branch(plan.expected_change)
        if canonical_branch is None:
            raise RuntimeError("work-product source Change is invalid")
        if expected_branch != canonical_branch:
            carrier_decision = _implementation_carrier_decision(
                plan.source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                expected_change=plan.expected_change,
                pr_number=plan.pr_number,
            )
            expected_branch = carrier_decision.branch
    else:
        expected_branch = _source_branch(plan.expected_change)
        if expected_branch is not None and plan.manifest.branch != expected_branch:
            carrier_decision = _change_carrier_decision(
                plan.source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                expected_change=plan.expected_change,
                pr_number=plan.pr_number,
            )
            if carrier_decision.branch == plan.manifest.branch:
                expected_branch = carrier_decision.branch
    if expected_branch is None or plan.manifest.branch != expected_branch:
        if carrier_decision is not None:
            raise RuntimeError(
                f"work-product continuation carrier is not eligible: {carrier_decision.reason}"
            )
        raise RuntimeError("work-product branch is not bound to source Change")
    if not plan.manifest.files or not all(
        work_product_path_allowed(plan.source, plan.expected_change, file.path)
        for file in plan.manifest.files
    ):
        raise RuntimeError("work-product path is outside source Action capability")
    if any(file.path.startswith("openspec/") for file in plan.manifest.files) and not (
        _review_openspec_required(plan.source)
        or _is_executor_task_bookkeeping(
            plan.source,
            plan.expected_change,
            plan.manifest.files,
        )
        or _is_executor_config_authoring(
            plan.source,
            plan.expected_change,
            plan.manifest.files,
        )
    ):
        raise RuntimeError("work-product source has no required OpenSpec review gate")

    pr = _open_pr_payload(
        repository=repository,
        token=token,
        pr_number=plan.pr_number,
        source=plan.source,
        expected_change=plan.expected_change,
        default_branch=default_branch,
        allow_historical_merged_carrier=True,
        expected_branch=expected_branch,
        carrier_decision=carrier_decision,
        allow_reconciliation=(
            carrier_decision is not None
            and carrier_decision.disposition == "RECONCILIATION_REQUIRED"
        ),
    )
    head = _as_mapping(pr.get("head"))
    pr_head_sha = None if head is None else head.get("sha")
    current_branch = None if head is None else head.get("ref")
    if not _valid_sha(pr_head_sha):
        raise RuntimeError("work-product PR head identity is incomplete")
    if current_branch != expected_branch:
        raise RuntimeError("work-product PR branch identity is stale")
    base = _as_mapping(pr.get("base"))
    if base is None or base.get("ref") != default_branch:
        raise RuntimeError("work-product PR base identity is stale")
    historical_merged_carrier = _is_historical_merged_carrier(pr)
    replacement_branch: str | None = None
    replacement_ref_exists = False
    replacement_pr: Mapping[str, object] | None = None
    replacement_pr_number: int | None = None
    replacement_reconciliation_required = False
    replacement_base_requires_reconciliation = False
    safe_historical_reconciliation = False
    if historical_merged_carrier:
        merge_commit_sha = pr.get("merge_commit_sha")
        if not _valid_sha(merge_commit_sha) or not _default_branch_is_ancestor(
            repository,
            token,
            default_revision=cast(str, merge_commit_sha),
            revision=authorization_revision,
        ):
            raise RuntimeError("work-product historical carrier is not in current default history")
        if plan.manifest.base_sha != authorization_revision:
            try:
                default_advance_paths = _ancestor_comparison_paths(
                    repository,
                    token,
                    base_sha=plan.manifest.base_sha,
                    revision=authorization_revision,
                )
            except RuntimeError as exc:
                raise RuntimeError(
                    "replacement work-product base is not current default branch: "
                    "ancestry evidence is incomplete"
                ) from exc
            manifest_paths = {file.path for file in plan.manifest.files}
            if default_advance_paths.intersection(manifest_paths):
                raise RuntimeError(
                    "replacement work-product base is not current default branch: "
                    "requested paths overlap default-branch changes"
                )
            replacement_base_requires_reconciliation = True
            replacement_reconciliation_required = True
        replacement_branch = _replacement_branch(plan.expected_change, plan.pr_number)
        replacement_prs = _open_prs_for_branch(
            repository,
            token,
            branch=replacement_branch,
            default_branch=default_branch,
        )
        if len(replacement_prs) > 1:
            raise RuntimeError("work-product replacement carrier is ambiguous")
        if replacement_prs:
            replacement_pr = _open_pr_payload(
                repository=repository,
                token=token,
                pr_number=cast(int, replacement_prs[0]["number"]),
                source=plan.source,
                expected_change=plan.expected_change,
                default_branch=default_branch,
                expected_branch=replacement_branch,
                allow_reconciliation=True,
            )
            raw_replacement_number = replacement_pr.get("number")
            if (
                isinstance(raw_replacement_number, bool)
                or not isinstance(raw_replacement_number, int)
                or raw_replacement_number <= 0
            ):
                raise RuntimeError("work-product replacement carrier number is incomplete")
            replacement_pr_number = raw_replacement_number
            replacement_head = _as_mapping(replacement_pr.get("head"))
            replacement_revision = None if replacement_head is None else replacement_head.get("sha")
            if not _valid_sha(replacement_revision):
                raise RuntimeError("work-product replacement carrier head is incomplete")
            replacement_matches_manifest = _revision_matches_manifest(
                repository,
                token,
                base_sha=plan.manifest.base_sha,
                revision=cast(str, replacement_revision),
                manifest=plan.manifest,
            )
            replacement_is_reconciled = (
                replacement_base_requires_reconciliation
                and _is_reconciled_work_product_revision(
                    repository,
                    token,
                    base_sha=plan.manifest.base_sha,
                    revision=cast(str, replacement_revision),
                    manifest=plan.manifest,
                    expected_change=plan.expected_change,
                    authorization_revision=authorization_revision,
                )
            )
            if replacement_base_requires_reconciliation and not (
                replacement_matches_manifest or replacement_is_reconciled
            ):
                raise RuntimeError(
                    "replacement work-product base is not current default branch: "
                    "replacement head does not match accepted intent"
                )
            replacement_reconciliation_required = True
        replacement_ref_head = _ref_head_sha(
            repository,
            token,
            replacement_branch,
            allow_not_found=True,
        )
        replacement_ref_exists = replacement_ref_head is not None
        replacement_pr_head = _as_mapping(
            None if replacement_pr is None else replacement_pr.get("head")
        )
        replacement_pr_revision = (
            None if replacement_pr_head is None else replacement_pr_head.get("sha")
        )
        if (
            replacement_ref_exists
            and replacement_pr is not None
            and replacement_ref_head != replacement_pr_revision
        ):
            raise RuntimeError("work-product replacement PR/ref head identity is stale")
        if (
            replacement_ref_head is not None
            and not replacement_base_requires_reconciliation
            and _revision_matches_manifest(
                repository,
                token,
                base_sha=plan.manifest.base_sha,
                revision=replacement_ref_head,
                manifest=plan.manifest,
            )
        ):
            raise CarrierRequired(
                _replacement_carrier_plan(
                    repository=repository,
                    issue_number=plan.source.issue_number,
                    change=plan.expected_change,
                    action=plan.source.action,
                    authorization_revision=authorization_revision,
                    branch=replacement_branch,
                    revision=replacement_ref_head,
                    default_branch=default_branch,
                    historical_pr_number=plan.pr_number,
                )
            )
        current_ref_head = replacement_ref_head
        current_head = authorization_revision if current_ref_head is None else current_ref_head
        default_branch_is_ancestor = _default_branch_is_ancestor(
            repository,
            token,
            default_revision=authorization_revision,
            revision=current_head,
        )
    else:
        current_ref_head = _ref_head_sha(repository, token, expected_branch)
        if current_ref_head != pr_head_sha:
            raise RuntimeError("work-product PR/ref head identity is stale")
        current_head = current_ref_head
        default_branch_is_ancestor = _default_branch_is_ancestor(
            repository,
            token,
            default_revision=authorization_revision,
            revision=current_head,
        )
        if not default_branch_is_ancestor and plan.manifest.base_sha == authorization_revision:
            historical_base_sha = base.get("sha")
            if not _valid_sha(historical_base_sha):
                raise RuntimeError("work-product historical PR base identity is incomplete")
            historical_prs = _open_prs_for_branch(
                repository,
                token,
                branch=expected_branch,
                default_branch=default_branch,
            )
            if len(historical_prs) != 1 or historical_prs[0].get("number") != plan.pr_number:
                raise RuntimeError("work-product historical PR identity is ambiguous")
            _safe_historical_carrier_reconciliation(
                repository,
                token,
                historical_base_sha=cast(str, historical_base_sha),
                authorization_revision=authorization_revision,
                carrier_revision=current_head,
                manifest=plan.manifest,
            )
            safe_historical_reconciliation = True
    # COMPLETE is handled only by the public proof. This primitive plans
    # missing writes and checks expected content at its actual first parent.
    if current_head != plan.manifest.base_sha and not (
        replacement_branch is not None
        or safe_historical_reconciliation
        or plan.manifest.base_sha == authorization_revision
    ):
        advance_paths = _ancestor_comparison_paths(
            repository,
            token,
            base_sha=plan.manifest.base_sha,
            revision=current_head,
        )
        if advance_paths.intersection(file.path for file in plan.manifest.files):
            raise RuntimeError("work-product PR head/base identity is stale")
    # An exact-carrier-parent content write (B == P) preserves P's unrelated
    # tree. Historic correction plans declared on D while P diverged keep
    # their existing, separately qualified reconciliation and overlap guards.
    # The GitHub operation contract, not the worker role, chooses the boundary.
    needs_default_reconciliation = not default_branch_is_ancestor and (
        historical_merged_carrier or safe_historical_reconciliation
    )
    reconcile_replacement_from_default = (
        needs_default_reconciliation
        and replacement_reconciliation_required
        and replacement_branch is not None
        and replacement_ref_exists
    )
    reconciliation_tree_elements: list[dict[str, object]] | None = None
    if needs_default_reconciliation and not reconcile_replacement_from_default:
        reconciliation_tree_elements = _reconciliation_tree_elements(
            repository,
            token,
            default_revision=authorization_revision,
            carrier_revision=current_head,
            manifest=plan.manifest,
        )

    expected_content_revision = current_head
    for file in plan.manifest.files:
        current_sha = _content_sha_at(
            repository,
            token,
            path=file.path,
            revision=expected_content_revision,
        )
        if current_sha != file.expected_sha:
            raise RuntimeError("work-product expected content SHA is stale")
        task_file = _executor_task_file(
            plan.source,
            plan.expected_change,
            plan.manifest.files,
        )
        if task_file is not None and file.path == task_file.path:
            current = _content_text_at(
                repository,
                token,
                path=file.path,
                revision=expected_content_revision,
            )
            candidate = _blob_text(repository, token, file.blob_sha)
            if current != candidate and not _task_marker_update_is_checkbox_only(
                current, candidate
            ):
                raise RuntimeError("work-product task marker update must be checkbox-only")

    tree_base_revision = (
        authorization_revision if reconcile_replacement_from_default else current_head
    )
    base_commit = _as_mapping(
        cast(object, _github_json(repository, token, f"git/commits/{tree_base_revision}"))
    )
    base_tree = None if base_commit is None else _as_mapping(base_commit.get("tree"))
    base_tree_sha = None if base_tree is None else base_tree.get("sha")
    if not _valid_sha(base_tree_sha):
        raise RuntimeError("work-product base tree identity is incomplete")

    tree_sha = cast(str, base_tree_sha)
    tree_elements = (
        reconciliation_tree_elements
        if reconciliation_tree_elements is not None
        else [
            {
                "path": file.path,
                "mode": "100644",
                "type": "blob",
                "sha": file.blob_sha,
            }
            for file in plan.manifest.files
        ]
    )
    try:
        tree_sha = create_exact_git_tree(
            lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
            base_tree_sha=cast(str, base_tree_sha),
            elements=tree_elements,
            label="work-product",
        )
    except HTTPError as exc:
        if exc.code in {404, 422}:
            raise RuntimeError(
                "work-product referenced blob is unavailable to application tree construction"
            ) from exc
        raise

    observed_tree = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"git/trees/{tree_sha}?recursive=1",
            ),
        )
    )
    tree_entries = None if observed_tree is None else observed_tree.get("tree")
    if (
        observed_tree is None
        or observed_tree.get("sha") != tree_sha
        or observed_tree.get("truncated") is True
        or not isinstance(tree_entries, list)
    ):
        raise RuntimeError("work-product tree postcondition is incomplete")
    for file in plan.manifest.files:
        matches = [
            entry
            for raw_entry in tree_entries
            if (entry := _as_mapping(raw_entry)) is not None and entry.get("path") == file.path
        ]
        if (
            len(matches) != 1
            or matches[0].get("type") != "blob"
            or matches[0].get("sha") != file.blob_sha
        ):
            raise RuntimeError("work-product referenced blob was not resolved into exact tree path")

    materialization_branch = (
        plan.manifest.branch if replacement_branch is None else replacement_branch
    )
    if replacement_branch is None:
        observed_materialization_head: str | None = _ref_head_sha(
            repository,
            token,
            materialization_branch,
        )
        if observed_materialization_head != current_head:
            raise RuntimeError("work-product branch base changed before carrier handoff")
    else:
        observed_materialization_head = (
            _ref_head_sha(repository, token, materialization_branch)
            if replacement_ref_exists
            else _ref_head_sha(
                repository,
                token,
                materialization_branch,
                allow_not_found=True,
            )
        )
        if replacement_ref_exists and observed_materialization_head != current_head:
            raise RuntimeError(
                "replacement work-product branch base changed before carrier handoff"
            )
    if _ref_head_sha(repository, token, default_branch) != authorization_revision:
        raise RuntimeError("work-product default branch changed before carrier handoff")
    if (
        not allow_pending_continuation
        and _current_authorized_request(repository, token) != plan.source
    ) or (
        allow_pending_continuation
        and not _pending_source_is_current(
            repository,
            token,
            plan.source,
            plan.expected_change,
        )
    ):
        raise RuntimeError("work-product source dispatch changed before carrier handoff")

    if (
        _is_executor_task_bookkeeping(
            plan.source,
            plan.expected_change,
            plan.manifest.files,
        )
        and (
            task_file := _executor_task_file(
                plan.source,
                plan.expected_change,
                plan.manifest.files,
            )
        )
        is not None
        and task_file.expected_sha is not None
        and task_file.blob_sha == task_file.expected_sha
    ):
        raise RuntimeError("unchanged task bookkeeping must be consumed by canonical proof")

    commit_message = plan.manifest.message
    commit_parents = [current_head]
    if needs_default_reconciliation:
        commit_parents.append(authorization_revision)

    revision = create_exact_git_commit(
        lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
        message=commit_message,
        tree_sha=tree_sha,
        parents=commit_parents,
        label="work-product",
    )

    if replacement_branch is not None and not replacement_ref_exists:
        if before_write is not None:
            before_write()
        existing_ref = _as_mapping(
            _github_json(
                repository,
                token,
                f"git/ref/heads/{quote(replacement_branch, safe='')}",
                allow_not_found=True,
            )
        )
        if existing_ref is not None:
            existing_object = _as_mapping(existing_ref.get("object"))
            if existing_object is None or existing_object.get("sha") != revision:
                raise RuntimeError("replacement branch changed before ref creation")
            created_ref: Mapping[str, object] | None = existing_ref
        else:
            created_ref = _as_mapping(
                _github_json(
                    repository,
                    token,
                    "git/refs",
                    method="POST",
                    payload={"ref": f"refs/heads/{replacement_branch}", "sha": cast(str, revision)},
                )
            )
        created_object = None if created_ref is None else _as_mapping(created_ref.get("object"))
        if (
            created_object is None
            or created_object.get("sha") != revision
            or _ref_head_sha(repository, token, replacement_branch) != revision
        ):
            raise RuntimeError("replacement work-product branch postcondition was not observed")

    if replacement_branch is None:
        if _ref_head_sha(repository, token, plan.manifest.branch) != current_head:
            raise RuntimeError("work-product branch base changed before carrier handoff")
    elif (
        replacement_ref_exists
        and _ref_head_sha(repository, token, replacement_branch) != current_head
    ):
        raise RuntimeError("replacement work-product branch base changed before carrier handoff")
    if _ref_head_sha(repository, token, default_branch) != authorization_revision:
        raise RuntimeError("work-product default branch changed before carrier handoff")
    if replacement_branch is not None:
        observed_commit = _as_mapping(
            cast(object, _github_json(repository, token, f"git/commits/{revision}"))
        )
        observed_commit_tree = (
            None if observed_commit is None else _as_mapping(observed_commit.get("tree"))
        )
        parents = None if observed_commit is None else observed_commit.get("parents")
        replacement_parent_shas: list[str] = []
        if isinstance(parents, list):
            for raw_parent in parents:
                parent = _as_mapping(raw_parent)
                parent_sha = None if parent is None else parent.get("sha")
                if not _valid_sha(parent_sha):
                    raise RuntimeError("replacement work-product commit parent is incomplete")
                replacement_parent_shas.append(cast(str, parent_sha))
        if (
            observed_commit is None
            or observed_commit.get("sha") != revision
            or observed_commit.get("message") != commit_message
            or observed_commit_tree is None
            or observed_commit_tree.get("sha") != tree_sha
            or replacement_parent_shas != commit_parents
        ):
            raise RuntimeError("replacement work-product commit postcondition was not observed")
        for file in plan.manifest.files:
            if (
                _content_sha_at(
                    repository,
                    token,
                    path=file.path,
                    revision=cast(str, revision),
                )
                != file.blob_sha
            ):
                raise RuntimeError("replacement work-product file postcondition was not observed")
        if replacement_pr is None or replacement_pr_number is None:
            raise CarrierRequired(
                _replacement_carrier_plan(
                    repository=repository,
                    issue_number=plan.source.issue_number,
                    change=plan.expected_change,
                    action=plan.source.action,
                    authorization_revision=authorization_revision,
                    branch=replacement_branch,
                    revision=cast(str, revision),
                    default_branch=default_branch,
                    historical_pr_number=plan.pr_number,
                )
            )
        carrier_ref = f"refs/heads/{replacement_branch}"
        carrier_plan = make_carrier_plan(
            repository=repository,
            issue_number=plan.source.issue_number,
            change=plan.expected_change,
            action=plan.source.action,
            authorization_revision=authorization_revision,
            operation="pull-request-head-update",
            target={
                "repository": repository,
                "pull_request_number": replacement_pr_number,
                "ref": carrier_ref,
            },
            expected={
                "ref": carrier_ref,
                "ref_sha": current_head,
                "pull_request": carrier_pr_identity(replacement_pr),
                "commit_parents": commit_parents,
                "commit_tree_sha": cast(str, tree_sha),
                "commit_message": commit_message,
            },
            requested={
                "ref": carrier_ref,
                "sha": cast(str, revision),
                "force": False,
                "pull_request_number": replacement_pr_number,
                "expected_head_sha": current_head,
                "commit_parents": commit_parents,
                "commit_tree_sha": cast(str, tree_sha),
                "commit_message": commit_message,
            },
            expected_postcondition={
                "ref": carrier_ref,
                "ref_sha": cast(str, revision),
                "pull_request_number": replacement_pr_number,
                "pull_request_head_sha": cast(str, revision),
                "state": "open",
                "merged": False,
                "commit_sha": cast(str, revision),
                "commit_parents": commit_parents,
                "commit_tree_sha": cast(str, tree_sha),
                "commit_message": commit_message,
            },
        )
        raise CarrierRequired(carrier_plan)
    observed_pr: Mapping[str, object] | None = None
    observed_head: Mapping[str, object] | None = None
    for attempt in range(10):
        observed_pr = _open_pr_payload(
            repository=repository,
            token=token,
            pr_number=plan.pr_number,
            source=plan.source,
            expected_change=plan.expected_change,
            default_branch=default_branch,
            allow_historical_merged_carrier=True,
            expected_branch=expected_branch,
            carrier_decision=carrier_decision,
            allow_reconciliation=(
                carrier_decision is not None
                and carrier_decision.disposition == "RECONCILIATION_REQUIRED"
            ),
        )
        observed_head = _as_mapping(observed_pr.get("head"))
        if (
            observed_head is not None
            and observed_head.get("ref") == expected_branch
            and observed_head.get("sha") == current_head
            and carrier_pr_identity(observed_pr) == carrier_pr_identity(pr)
        ):
            break
        if attempt < 9:
            time.sleep(1)
    if (
        observed_pr is None
        or observed_head is None
        or observed_head.get("ref") != expected_branch
        or observed_head.get("sha") != current_head
        or carrier_pr_identity(observed_pr) != carrier_pr_identity(pr)
    ):
        raise RuntimeError("work-product PR-head postcondition was not observed")

    observed_commit = _as_mapping(
        cast(object, _github_json(repository, token, f"git/commits/{revision}"))
    )
    observed_tree = None if observed_commit is None else _as_mapping(observed_commit.get("tree"))
    parents = None if observed_commit is None else observed_commit.get("parents")
    observed_parent_shas: list[str] = []
    if isinstance(parents, list):
        for raw_parent in parents:
            parent = _as_mapping(raw_parent)
            parent_sha = None if parent is None else parent.get("sha")
            if not _valid_sha(parent_sha):
                raise RuntimeError("work-product commit parent identity is incomplete")
            observed_parent_shas.append(cast(str, parent_sha))
    if (
        observed_commit is None
        or observed_commit.get("sha") != revision
        or observed_commit.get("message") != commit_message
        or observed_tree is None
        or observed_tree.get("sha") != tree_sha
        or observed_parent_shas != commit_parents
    ):
        raise RuntimeError("work-product commit postcondition was not observed")
    for file in plan.manifest.files:
        if (
            _content_sha_at(
                repository,
                token,
                path=file.path,
                revision=cast(str, revision),
            )
            != file.blob_sha
        ):
            raise RuntimeError("work-product file postcondition was not observed")

    plan_id = make_carrier_plan(
        repository=repository,
        issue_number=plan.source.issue_number,
        change=plan.expected_change,
        action=plan.source.action,
        authorization_revision=authorization_revision,
        operation="pull-request-head-update",
        target={
            "repository": repository,
            "pull_request_number": plan.pr_number,
            "ref": f"refs/heads/{plan.manifest.branch}",
        },
        expected={
            "ref": f"refs/heads/{plan.manifest.branch}",
            "ref_sha": current_head,
            "pull_request": carrier_pr_identity(pr),
            "commit_parents": commit_parents,
            "commit_tree_sha": cast(str, tree_sha),
            "commit_message": commit_message,
        },
        requested={
            "ref": f"refs/heads/{plan.manifest.branch}",
            "sha": cast(str, revision),
            "force": False,
            "pull_request_number": plan.pr_number,
            "expected_head_sha": current_head,
            "commit_parents": commit_parents,
            "commit_tree_sha": cast(str, tree_sha),
            "commit_message": commit_message,
        },
        expected_postcondition={
            "ref": f"refs/heads/{plan.manifest.branch}",
            "ref_sha": cast(str, revision),
            "pull_request_number": plan.pr_number,
            "pull_request_head_sha": cast(str, revision),
            "state": "open",
            "merged": False,
            "commit_sha": cast(str, revision),
            "commit_parents": commit_parents,
            "commit_tree_sha": cast(str, tree_sha),
            "commit_message": commit_message,
        },
    )
    raise CarrierRequired(plan_id)


def apply_work_product(
    plan: WorkProductPlan,
    *,
    repository: str,
    token: str,
    default_branch: str,
    authorization_revision: str,
    accepted_authorization_revision: str | None = None,
    allow_pending_continuation: bool = False,
) -> ValidationResourceTarget:
    """Use the materialization proof owner for every public work-product apply."""
    from investment_strategy.scheduled_agent_application_materialization import (
        apply_materialization,
    )

    if (
        not plan.should_apply
        or plan.source is None
        or plan.manifest is None
        or plan.pr_number is None
        or plan.expected_change is None
    ):
        raise RuntimeError("work-product plan is incomplete")
    payload: dict[str, object] = {
        "operation": "application-materialize",
        "issue_number": plan.source.issue_number,
        "expected_change": plan.expected_change,
        "change": plan.expected_change,
        "branch": plan.manifest.branch,
        "base_sha": plan.manifest.base_sha,
        "message": plan.manifest.message,
        "pr_number": plan.pr_number,
        "files": [
            {"path": file.path, "blob_sha": file.blob_sha, "expected_sha": file.expected_sha}
            for file in plan.manifest.files
        ],
    }
    return apply_materialization(
        payload,
        plan.source,
        repository=repository,
        token=token,
        default_branch=default_branch,
        current_revision=authorization_revision,
        accepted_authorization_revision=accepted_authorization_revision,
        allow_pending_continuation=allow_pending_continuation,
    )
