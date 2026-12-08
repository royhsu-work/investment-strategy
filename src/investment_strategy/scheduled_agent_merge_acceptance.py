"""Application-time merge acceptance for the machine-gated Scheduled Agent runtime."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast
from urllib.parse import quote
from urllib.request import Request, urlopen

from investment_strategy.human_authority import HUMAN_ACTOR
from investment_strategy.native_closing_merge_application import (
    acquire_native_closing_merge_result,
)
from investment_strategy.native_closing_preflight import (
    MergeStrategy,
    NativeClosingDisposition,
    explicit_merge_presentation,
)
from investment_strategy.scheduled_agent_action_model import (
    ActionApplicationDecision,
    ApplicationRejection,
    ApplicationRejectionKind,
)
from investment_strategy.scheduled_agent_application_materialization import MaterializationProof
from investment_strategy.scheduled_agent_carrier import (
    SettledMergeCarrier,
    exact_merge_commit_matches,
    github_paginated_mappings,
    github_read_bytes_with_retry,
)
from investment_strategy.scheduled_agent_effect_contract import GITHUB_MUTATION_KIND
from investment_strategy.scheduled_agent_effects import (
    ApplyResult,
    EffectBatch,
    GitHubEffectAdapter,
    StagedEffect,
    _implementation_development_save,
    _source_from_environment,
    _write_github_outputs,
    apply_effect_batch,
    parse_effect_batch,
)
from investment_strategy.scheduled_agent_formal_result import (
    _CORRELATION,
    _field_values,
    _normalize_action,
    archive_reviewed_tree_claim,
    parse_formal_result,
)
from investment_strategy.scheduled_agent_runtime import (
    WorkerRequest,
    _change_from_body,
    acquire_current_github_preflight,
)
from investment_strategy.scheduled_agent_validation_resource import native_openspec_integration

_MERGE_REVIEW_ACTION = {
    "merge-implementation-pr": "review-implementation",
    "merge-archive-pr": "review-archive",
}
_ACCEPTED_CHECK_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
_SHA = re.compile(r"^[0-9a-f]{40}$")


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


PreApplyGuard = Callable[[StagedEffect], bool]


@dataclass(frozen=True)
class MergeAcceptanceSnapshot:
    """Fresh structural evidence required immediately before a merge effect."""

    pr_open: bool
    current_head_sha: str | None
    expected_head_sha: str
    reviewer_pass_head_sha: str | None
    required_checks_pass: bool
    non_closing_linkage: bool
    native_closing_preflight_allowed: bool
    contradictory_evidence: bool
    human_input_fresh: bool
    complete: bool
    historical_merged_carrier_allowed: bool = False
    exact_accepted_merge_observed: bool = False


def _failed_merge_predicates(snapshot: MergeAcceptanceSnapshot) -> tuple[str, ...]:
    predicates = {
        "complete": snapshot.complete,
        "current_carrier": snapshot.pr_open or snapshot.historical_merged_carrier_allowed,
        "exact_head": snapshot.current_head_sha == snapshot.expected_head_sha,
        "exact_review": snapshot.reviewer_pass_head_sha == snapshot.expected_head_sha,
        # Merely observing a closed PR does not waive the fresh Action's
        # checks. Only readback of its exact previously accepted effect does.
        "required_checks": snapshot.required_checks_pass or snapshot.exact_accepted_merge_observed,
        "non_closing_linkage": snapshot.non_closing_linkage,
        "native_closing_preflight": snapshot.native_closing_preflight_allowed,
        "no_contradiction": not snapshot.contradictory_evidence,
        "human_freshness": snapshot.human_input_fresh,
    }
    return tuple(name for name, allowed in predicates.items() if not allowed)


def merge_acceptance_allows(snapshot: MergeAcceptanceSnapshot) -> bool:
    """Return whether all fresh merge-acceptance predicates hold together."""
    return not _failed_merge_predicates(snapshot)


def _github_json(repository: str, token: str, api_path: str) -> object:
    normalized_path = api_path.lstrip("/")
    api_url = f"https://api.github.com/repos/{repository}"
    if normalized_path:
        api_url = f"{api_url}/{normalized_path}"
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    raw = github_read_bytes_with_retry(request, open_request=urlopen, wait=time.sleep)
    return json.loads(raw.decode("utf-8"))


def _paged_github_list(
    repository: str,
    token: str,
    api_path: str,
) -> tuple[Mapping[str, object], ...]:
    return github_paginated_mappings(
        repository,
        token,
        api_path,
        read=_github_json,
        incomplete_error="GitHub paginated evidence endpoint returned a non-list response",
        malformed_error="GitHub paginated evidence endpoint returned a malformed item",
    )


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _pull_request_head_sha(payload: Mapping[str, object]) -> str | None:
    head = payload.get("head")
    if not isinstance(head, Mapping):
        return None
    sha = head.get("sha")
    return sha if isinstance(sha, str) else None


def _merge_payload(effect: StagedEffect) -> Mapping[str, object] | None:
    if effect.kind != GITHUB_MUTATION_KIND:
        return None
    try:
        payload = json.loads(effect.payload_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, Mapping) or payload.get("operation") != "pull-request-merge":
        return None
    return cast(Mapping[str, object], payload)


def _latest_matching_pass(
    comments: tuple[Mapping[str, object], ...],
    expected_head_sha: str,
    *,
    required_review_action: str,
    issue_number: int,
    change: str,
    archive_default: str | None = None,
) -> tuple[str | None, str | None, datetime | None, bool, bool, str | None, str | None]:
    records: list[tuple[datetime, int, str, str, str, str | None, str | None]] = []
    malformed_archive_passes: list[tuple[datetime, int]] = []
    archive_occurrences: dict[str, list[bool]] = {}
    archive = required_review_action == "review-archive"
    complete = True
    for comment in comments:
        body = comment.get("body")
        if not isinstance(body, str):
            complete = False
            continue
        # Applicability precedes provenance: unrelated historical evidence is
        # not an acquisition failure, but an invalid applicable candidate is.
        actions = {_normalize_action(value)[1] for value in _field_values(body, "Action")}
        revisions = _field_values(body, "Revision")
        applies = expected_head_sha in revisions
        if required_review_action not in actions or (not applies and not archive):
            continue
        event = parse_formal_result(comment, current_revision=None)
        if (
            archive
            and event is not None
            and event.valid
            and (event.issue_number, event.change, event.action)
            == (issue_number, change, required_review_action)
            and (correlation := _CORRELATION.fullmatch(event.application_correlation or ""))
        ):
            # The source request ID, not the correlation's default/result
            # suffix or the publication row ID, identifies the occurrence.
            archive_occurrences.setdefault(correlation[1], []).append(applies)
        if not applies:
            continue
        created_at = _timestamp(comment.get("created_at"))
        updated_at = _timestamp(comment.get("updated_at", comment.get("created_at")))
        if (
            event is None
            or not event.valid
            or event.issue_number != issue_number
            or event.change != change
            or created_at is None
            or updated_at != created_at
            or event.comment_id is None
            or event.result_kind is None
            or event.action is None
            or event.revision is None
        ):
            complete = False
            continue
        # Archive non-PASS results are chronological findings, not tree proofs.
        tree = None if archive else event.integration_tree
        if archive and event.result_kind == "pass":
            valid_claim, tree = archive_reviewed_tree_claim(
                body, default=event.default_branch_revision, formal_receipt=True
            )
            if not valid_claim:
                if comment.get("updated_at") == comment.get("created_at"):
                    malformed_archive_passes.append((created_at, event.comment_id))
                else:
                    complete = False
                continue
        elif (
            not archive
            and tree is None
            and any(
                re.search(r"(?<!\S)Integration-Tree:", evidence)
                for evidence in _field_values(body, "Evidence")
            )
        ):
            complete = False
            continue
        records.append(
            (
                created_at,
                event.comment_id,
                event.action,
                event.result_kind.upper().replace("-", "_"),
                event.revision,
                event.default_branch_revision,
                tree,
            )
        )

    complete = complete and not any(
        len(rows) > 1 and any(rows) for rows in archive_occurrences.values()
    )
    matching = [record for record in records if record[4] == expected_head_sha]
    passes = [
        record for record in matching if record[3] == "PASS" and record[2] == required_review_action
    ]
    if not passes:
        return None, None, None, False, complete and not malformed_archive_passes, None, None

    latest_pass = max(passes, key=lambda item: (item[0], item[1]))
    # Only a distinct later exact PASS in the authoritative default scope
    # can supersede an attributable, unusable PASS; its old baseline may differ.
    complete = complete and (
        not malformed_archive_passes
        or (
            latest_pass[5] == archive_default
            and all(
                (at, comment_id) < latest_pass[:2] and comment_id != latest_pass[1]
                for at, comment_id in malformed_archive_passes
            )
        )
    )
    later_contradiction = any(
        (record[0], record[1]) > (latest_pass[0], latest_pass[1])
        and record[2] == latest_pass[2]
        and record[3] != "PASS"
        for record in records
    )
    return (
        latest_pass[4],
        latest_pass[2],
        latest_pass[0],
        later_contradiction,
        complete,
        latest_pass[5],
        latest_pass[6],
    )


def _non_closing_linkage(body: object, issue_number: int) -> bool:
    if not isinstance(body, str):
        return False
    return re.search(rf"(?im)^\s*Refs\s+#{issue_number}\b", body) is not None


def _required_checks_pass(repository: str, token: str, head_sha: str) -> tuple[bool, bool]:
    decoded = _github_json(repository, token, f"commits/{head_sha}/check-runs?per_page=100")
    if not isinstance(decoded, Mapping):
        return False, False
    total_count = decoded.get("total_count")
    raw_runs = decoded.get("check_runs")
    if (
        not isinstance(total_count, int)
        or not isinstance(raw_runs, list)
        or total_count != len(raw_runs)
    ):
        return False, False
    if total_count == 0:
        return False, False
    for raw in raw_runs:
        if not isinstance(raw, Mapping):
            return False, False
        status = raw.get("status")
        conclusion = raw.get("conclusion")
        if status != "completed" or conclusion not in _ACCEPTED_CHECK_CONCLUSIONS:
            return False, True
    return True, True


def _human_input_fresh(
    comments: tuple[Mapping[str, object], ...],
    relied_upon_at: datetime | None,
) -> tuple[bool, bool]:
    if relied_upon_at is None:
        return False, False
    for comment in comments:
        created_at = _timestamp(comment.get("created_at"))
        if created_at is None:
            return False, False
        if created_at <= relied_upon_at:
            continue
        user = comment.get("user")
        if not isinstance(user, Mapping) or not isinstance(user.get("login"), str):
            return False, False
        if user.get("login") != HUMAN_ACTOR:
            continue
        if "performed_via_github_app" not in comment:
            return False, False
        if comment.get("performed_via_github_app") is None:
            # The mutation adapter does not make semantic materiality judgments.
            # A newer direct-Human comment therefore requires a later accepted
            # review before merge rather than being inferred non-blocking here.
            return False, True
    return True, True


def _is_historical_merged_carrier(payload: Mapping[str, object]) -> bool:
    return (
        payload.get("state") == "closed"
        and payload.get("merged") is True
        and _valid_sha(payload.get("merge_commit_sha"))
        and _pull_request_head_sha(payload) is not None
        and _timestamp(payload.get("merged_at")) is not None
    )


def _repository_default_branch_sha(
    repository: str,
    token: str,
) -> tuple[str | None, str | None]:
    try:
        payload = _github_json(repository, token, "")
        if not isinstance(payload, Mapping):
            return None, None
        default_branch = payload.get("default_branch")
        if not isinstance(default_branch, str) or not default_branch.strip():
            return None, None
        ref = _github_json(
            repository,
            token,
            f"git/ref/heads/{quote(default_branch, safe='/')}",
        )
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return None, None
    if not isinstance(ref, Mapping):
        return default_branch, None
    obj = ref.get("object")
    if not isinstance(obj, Mapping):
        return default_branch, None
    sha = obj.get("sha")
    return default_branch, sha if _valid_sha(sha) else None


def _default_branch_contains_commit(
    repository: str,
    token: str,
    *,
    merge_commit_sha: str,
    default_branch: str,
) -> bool:
    try:
        comparison = _github_json(
            repository,
            token,
            f"compare/{merge_commit_sha}...{quote(default_branch, safe='/')}",
        )
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return False
    if not isinstance(comparison, Mapping):
        return False
    return comparison.get("status") in {"ahead", "identical"} and comparison.get("behind_by") == 0


def _file_paths(value: object) -> frozenset[str] | None:
    if not isinstance(value, Mapping):
        return None
    filename = value.get("filename")
    if not isinstance(filename, str) or not filename:
        return None
    paths = {filename}
    if "previous_filename" in value:
        previous_filename = value.get("previous_filename")
        if previous_filename is not None:
            if not isinstance(previous_filename, str) or not previous_filename:
                return None
            paths.add(previous_filename)
    return frozenset(paths)


def _changed_paths(
    repository: str,
    token: str,
    *,
    ancestor: str,
    descendant: str,
) -> frozenset[str] | None:
    try:
        comparison = _github_json(
            repository,
            token,
            f"compare/{ancestor}...{descendant}",
        )
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(comparison, Mapping):
        return None
    if comparison.get("status") not in {"ahead", "identical"} or comparison.get("behind_by") != 0:
        return None
    raw_files = comparison.get("files")
    if not isinstance(raw_files, list) or len(raw_files) >= 300:
        return None
    paths: set[str] = set()
    for raw_file in raw_files:
        file_paths = _file_paths(raw_file)
        if file_paths is None:
            return None
        paths.update(file_paths)
    return frozenset(paths)


def _first_parent_sha(
    repository: str,
    token: str,
    *,
    merge_commit_sha: str,
) -> str | None:
    try:
        payload = _github_json(repository, token, f"commits/{merge_commit_sha}")
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, Mapping):
        return None
    parents = payload.get("parents")
    if not isinstance(parents, list) or not parents:
        return None
    first_parent = parents[0]
    if not isinstance(first_parent, Mapping):
        return None
    sha = first_parent.get("sha")
    return sha if _valid_sha(sha) else None


def _pr_changed_paths(
    repository: str,
    token: str,
    *,
    pr_number: int,
) -> frozenset[str] | None:
    if pr_number <= 0:
        return None
    try:
        files = _paged_github_list(repository, token, f"pulls/{pr_number}/files")
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return None
    if not files:
        return None
    paths: set[str] = set()
    for file in files:
        file_paths = _file_paths(file)
        if file_paths is None:
            return None
        paths.update(file_paths)
    return frozenset(paths)


def _historical_review_baseline_is_compatible(
    payload: Mapping[str, object],
    *,
    repository: str,
    token: str,
    reviewer_pass_default_branch_revision: str | None,
    current_revision: str,
    merge_commit_sha: str,
) -> bool:
    if not _valid_sha(reviewer_pass_default_branch_revision):
        return False
    if reviewer_pass_default_branch_revision == current_revision:
        return True
    pr_number = payload.get("number")
    if not isinstance(pr_number, int) or isinstance(pr_number, bool) or pr_number <= 0:
        return False
    parent_sha = _first_parent_sha(
        repository,
        token,
        merge_commit_sha=merge_commit_sha,
    )
    if parent_sha is None:
        return False
    default_paths = _changed_paths(
        repository,
        token,
        ancestor=cast(str, reviewer_pass_default_branch_revision),
        descendant=parent_sha,
    )
    if default_paths is None:
        return False
    carrier_paths = _pr_changed_paths(
        repository,
        token,
        pr_number=pr_number,
    )
    return carrier_paths is not None and default_paths.isdisjoint(carrier_paths)


def _historical_merged_carrier_allowed(
    payload: Mapping[str, object],
    *,
    repository: str,
    token: str,
    expected_head_sha: str,
    current_revision: str | None,
    expected_branch: str | None,
    reviewer_pass_default_branch_revision: str | None = None,
    reviewer_pass_integration_tree: str | None = None,
    expected_accepted_merge_commit: str | None = None,
    accepted_merge_message: str | None = None,
) -> bool:
    if (
        not _is_historical_merged_carrier(payload)
        or _pull_request_head_sha(payload) != expected_head_sha
        or not _valid_sha(current_revision)
    ):
        return False
    head = payload.get("head")
    base = payload.get("base")
    if not isinstance(head, Mapping) or not isinstance(base, Mapping):
        return False
    head_repo = head.get("repo")
    base_repo = base.get("repo")
    if (
        not isinstance(head_repo, Mapping)
        or not isinstance(base_repo, Mapping)
        or head_repo.get("full_name") != repository
        or base_repo.get("full_name") != repository
        or (expected_branch is not None and head.get("ref") != expected_branch)
    ):
        return False
    default_branch, current_default_sha = _repository_default_branch_sha(repository, token)
    if (
        default_branch is None
        or current_default_sha != current_revision
        or base.get("ref") != default_branch
    ):
        return False
    merge_commit_sha = payload.get("merge_commit_sha")
    if (
        not _valid_sha(merge_commit_sha)
        or (
            expected_accepted_merge_commit is not None
            and merge_commit_sha != expected_accepted_merge_commit
        )
        or not _default_branch_contains_commit(
            repository,
            token,
            merge_commit_sha=cast(str, merge_commit_sha),
            default_branch=default_branch,
        )
    ):
        return False
    if reviewer_pass_integration_tree is not None:
        # Read the occurrence's immutable Git objects. This is evidence of
        # the settled effect, not authority to reuse PASS for a new merge.
        if not _valid_sha(reviewer_pass_default_branch_revision):
            return False
        try:
            commit = _github_json(repository, token, f"git/commits/{merge_commit_sha}")
        except (OSError, RuntimeError, ValueError):
            return False
        return exact_merge_commit_matches(
            commit,
            revision=merge_commit_sha,
            default=reviewer_pass_default_branch_revision,
            head=expected_head_sha,
            tree=reviewer_pass_integration_tree,
        ) and (
            accepted_merge_message is None
            or (isinstance(commit, Mapping) and commit.get("message") == accepted_merge_message)
        )
    return _historical_review_baseline_is_compatible(
        payload,
        repository=repository,
        token=token,
        reviewer_pass_default_branch_revision=reviewer_pass_default_branch_revision,
        current_revision=cast(str, current_revision),
        merge_commit_sha=cast(str, merge_commit_sha),
    )


def observe_ordinary_merge_tree(
    repository: str, token: str, *, default: str, head: str, read: Callable[[str, str, str], object]
) -> str | None:
    """Recover exact normal Git geometry, never infer who performed the merge."""
    comparison = read(repository, token, f"compare/{default}...{head}")
    if not isinstance(comparison, Mapping):
        return None
    base = comparison.get("base_commit")
    common = comparison.get("merge_base_commit")
    if not isinstance(base, Mapping) or base.get("sha") != default:
        return None
    if (
        comparison.get("status") == "ahead"
        and comparison.get("behind_by") == 0
        and isinstance(common, Mapping)
        and common.get("sha") == default
    ):
        # The merged result of an ancestor and its exact descendant has the
        # descendant's tree, even when Git records a two-parent --no-ff merge.
        commit = read(repository, token, f"git/commits/{head}")
        tree = (
            commit.get("tree")
            if isinstance(commit, Mapping) and commit.get("sha") == head
            else None
        )
        sha = tree.get("sha") if isinstance(tree, Mapping) else None
        return sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None
    if comparison.get("status") == "diverged":
        # Reuse the existing read-only exact object fetch and native merge-tree.
        _, projection = native_openspec_integration(repository, token, head=head, default=default)
        return projection.tree
    return None


def archive_review_tree_matches(
    pr: Mapping[str, object],
    *,
    repository: str,
    token: str,
    default: str | None,
    head: str,
    tree: str,
    read: Callable[[str, str, str], object],
) -> bool:
    """Verify a supplied claim against canonical current native Git evidence."""
    if not _valid_sha(default):
        return False
    preview_sha = pr.get("merge_commit_sha")
    if _valid_sha(preview_sha):
        try:
            commit = read(repository, token, f"git/commits/{preview_sha}")
        except (OSError, RuntimeError, ValueError):
            commit = None
        observed = commit.get("tree") if isinstance(commit, Mapping) else None
        observed_tree = observed.get("sha") if isinstance(observed, Mapping) else None
        if exact_merge_commit_matches(
            commit, revision=preview_sha, default=default, head=head, tree=observed_tree
        ):
            return observed_tree == tree
    try:
        return (
            observe_ordinary_merge_tree(
                repository, token, default=cast(str, default), head=head, read=read
            )
            == tree
        )
    except (OSError, RuntimeError, ValueError):
        return False


def _lifecycle_context(review_action: str | None) -> str:
    if review_action == "review-implementation":
        return "implementation"
    if review_action == "review-archive":
        return "archive"
    return ""


def acquire_merge_acceptance_snapshot(
    *,
    repository: str,
    token: str,
    issue_number: int,
    pr_number: int,
    expected_head_sha: str,
    merge_strategy: MergeStrategy,
    required_review_action: str,
    current_revision: str | None = None,
    expected_branch: str | None = None,
    commit_title: str | None = None,
    commit_message: str | None = None,
    settled_accepted_merge: SettledMergeCarrier | None = None,
) -> MergeAcceptanceSnapshot:
    """Acquire current GitHub evidence for one staged merge immediately before application."""

    try:
        pr = _github_json(repository, token, f"pulls/{pr_number}")
        issue = _github_json(repository, token, f"issues/{issue_number}")
        comments = _paged_github_list(repository, token, f"issues/{issue_number}/comments")
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return MergeAcceptanceSnapshot(
            False, None, expected_head_sha, None, False, False, False, True, False, False
        )
    if not isinstance(pr, Mapping) or not isinstance(issue, Mapping):
        return MergeAcceptanceSnapshot(
            False, None, expected_head_sha, None, False, False, False, True, False, False
        )

    change, change_valid = _change_from_body(issue.get("body"))
    identity_complete = change_valid and change != "unset" and issue.get("number") == issue_number
    (
        reviewer_pass_head,
        review_action,
        pass_time,
        contradiction,
        review_complete,
        reviewer_pass_default_branch_revision,
        reviewer_pass_integration_tree,
    ) = _latest_matching_pass(
        comments,
        expected_head_sha,
        required_review_action=required_review_action,
        issue_number=issue_number,
        change=change,
        archive_default=(
            current_revision
            if settled_accepted_merge is None
            else settled_accepted_merge.qualified.plan.authorization_revision
        ),
    )
    try:
        checks_pass, checks_complete = _required_checks_pass(repository, token, expected_head_sha)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        checks_pass, checks_complete = False, False
    human_fresh, human_complete = _human_input_fresh(comments, pass_time)
    native_result = acquire_native_closing_merge_result(
        repository=repository,
        token=token,
        coordination_issue=issue_number,
        pr_number=pr_number,
        expected_head_sha=expected_head_sha,
        lifecycle_context=_lifecycle_context(review_action),
        merge_strategy=merge_strategy,
        commit_title=commit_title,
        commit_message=commit_message,
    )
    native_complete = native_result.disposition is not NativeClosingDisposition.FAIL_CLOSED
    historical_merged_carrier_allowed = False
    accepted_projection_matches = False
    if pr.get("state") != "open":
        plan = None if settled_accepted_merge is None else settled_accepted_merge.qualified.plan
        accepted_pr = None if plan is None else plan.expected.get("pull_request")
        accepted_head = accepted_pr.get("head") if isinstance(accepted_pr, Mapping) else None
        accepted_branch = accepted_head.get("ref") if isinstance(accepted_head, Mapping) else None
        accepted_post = None if plan is None else plan.expected_postcondition
        required_action = next(
            (
                action
                for action, reviewer in _MERGE_REVIEW_ACTION.items()
                if reviewer == required_review_action
            ),
            None,
        )
        accepted_projection_matches = (
            plan is not None
            and settled_accepted_merge is not None
            and _valid_sha(settled_accepted_merge.merge_commit_sha)
            and _valid_sha(settled_accepted_merge.merge_tree_sha)
            and required_action is not None
            and (plan.repository, plan.issue_number, plan.change, plan.action, plan.operation)
            == (repository, issue_number, change, required_action, "pull-request-merge")
            and merge_strategy is MergeStrategy.MERGE
            and plan.target.get("pull_request_number") == pr_number == pr.get("number")
            and isinstance(accepted_branch, str)
            and (expected_branch is None or accepted_branch == expected_branch)
            and plan.requested.get("expected_head_sha") == expected_head_sha
            and plan.requested.get("merge_method") == "merge"
            and plan.authorization_revision == reviewer_pass_default_branch_revision
            and accepted_post is not None
            and (
                (
                    required_action == "merge-implementation-pr"
                    and _valid_sha(reviewer_pass_integration_tree)
                    and accepted_post.get("merged_tree_sha")
                    == reviewer_pass_integration_tree
                    == settled_accepted_merge.merge_tree_sha
                    and accepted_post.get("merged_parents")
                    == [reviewer_pass_default_branch_revision, expected_head_sha]
                )
                or (
                    (
                        reviewer_pass_integration_tree is None
                        or (
                            required_action == "merge-archive-pr"
                            and reviewer_pass_integration_tree
                            == settled_accepted_merge.merge_tree_sha
                        )
                    )
                    and "merged_tree_sha" not in accepted_post
                    and "merged_parents" not in accepted_post
                    and accepted_post.get("pr") == pr_number
                    and accepted_post.get("head_sha") == expected_head_sha
                    and accepted_post.get("state") == "closed"
                    and accepted_post.get("merged") is True
                )
            )
        )
        if accepted_projection_matches or reviewer_pass_default_branch_revision == current_revision:
            historical_merged_carrier_allowed = _historical_merged_carrier_allowed(
                pr,
                repository=repository,
                token=token,
                expected_head_sha=expected_head_sha,
                current_revision=current_revision,
                expected_branch=(
                    cast(str, accepted_branch) if accepted_projection_matches else expected_branch
                ),
                reviewer_pass_default_branch_revision=reviewer_pass_default_branch_revision,
                reviewer_pass_integration_tree=(
                    settled_accepted_merge.merge_tree_sha
                    if accepted_projection_matches and settled_accepted_merge is not None
                    else reviewer_pass_integration_tree
                ),
                expected_accepted_merge_commit=(
                    settled_accepted_merge.merge_commit_sha
                    if accepted_projection_matches and settled_accepted_merge is not None
                    else None
                ),
                accepted_merge_message=(
                    cast(str | None, accepted_post.get("merge_commit_message"))
                    if accepted_projection_matches and accepted_post is not None
                    else None
                ),
            )
    complete = (
        identity_complete
        and review_complete
        and (checks_complete or (accepted_projection_matches and historical_merged_carrier_allowed))
        and human_complete
        and native_complete
        and (
            reviewer_pass_integration_tree is None
            or pr.get("state") != "open"
            or (
                reviewer_pass_default_branch_revision == current_revision
                and merge_strategy is MergeStrategy.MERGE
                and (
                    required_review_action != "review-archive"
                    or archive_review_tree_matches(
                        pr,
                        repository=repository,
                        token=token,
                        default=current_revision,
                        head=expected_head_sha,
                        tree=reviewer_pass_integration_tree,
                        read=_github_json,
                    )
                )
            )
        )
    )

    return MergeAcceptanceSnapshot(
        pr_open=pr.get("state") == "open",
        current_head_sha=_pull_request_head_sha(pr),
        expected_head_sha=expected_head_sha,
        reviewer_pass_head_sha=reviewer_pass_head,
        required_checks_pass=checks_pass,
        non_closing_linkage=_non_closing_linkage(pr.get("body"), issue_number),
        native_closing_preflight_allowed=native_result.allowed,
        contradictory_evidence=contradiction,
        human_input_fresh=human_fresh,
        complete=complete,
        historical_merged_carrier_allowed=historical_merged_carrier_allowed,
        exact_accepted_merge_observed=(
            accepted_projection_matches and historical_merged_carrier_allowed
        ),
    )


def _merge_effect_allows(
    effect: StagedEffect,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str | None = None,
    expected_change: str | None = None,
    settled_accepted_merge: SettledMergeCarrier | None = None,
    on_rejection: Callable[[ApplicationRejection], None] | None = None,
) -> bool:
    """Freshly re-evaluate one merge effect at the mutation-adjacent boundary."""

    payload = _merge_payload(effect)
    if payload is None:
        return True
    number = payload.get("number")
    expected_head_sha = payload.get("expected_head_sha")
    merge_method = payload.get("merge_method", "merge")
    required_review_action = _MERGE_REVIEW_ACTION.get(source.action)
    if required_review_action is None:
        return False
    if (
        not isinstance(number, int)
        or not isinstance(expected_head_sha, str)
        or not isinstance(merge_method, str)
    ):
        return False
    try:
        merge_strategy = MergeStrategy(merge_method)
    except ValueError:
        return False
    if not isinstance(expected_change, str) or not expected_change.strip():
        return False
    presentation_keys = {"commit_title", "commit_message"} & set(payload)
    if presentation_keys:
        if presentation_keys != {"commit_title", "commit_message"} or (
            merge_strategy is MergeStrategy.REBASE
        ):
            return False
        _, presentation_complete = explicit_merge_presentation(
            cast(str | None, payload.get("commit_title")),
            cast(str | None, payload.get("commit_message")),
        )
        if not presentation_complete:
            return False
    # Implementation carrier identity is already freshly qualified by the shared
    # GitHubEffectAdapter immediately before this mutation-adjacent guard. Keep
    # branch ownership there; merge acceptance owns review/check/linkage/freshness.
    expected_branch = (
        f"agent/archive-{expected_change}" if source.action == "merge-archive-pr" else None
    )
    snapshot = acquire_merge_acceptance_snapshot(
        repository=repository,
        token=token,
        issue_number=source.issue_number,
        pr_number=number,
        expected_head_sha=expected_head_sha,
        merge_strategy=merge_strategy,
        required_review_action=required_review_action,
        current_revision=current_revision,
        expected_branch=expected_branch,
        settled_accepted_merge=settled_accepted_merge,
        commit_title=cast(str | None, payload.get("commit_title"))
        if "commit_title" in payload
        else None,
        commit_message=cast(str | None, payload.get("commit_message"))
        if "commit_message" in payload
        else None,
    )
    failed = _failed_merge_predicates(snapshot)
    if payload.get("readback_only") is True and snapshot.pr_open:
        failed = (*failed, "closed_carrier_readback")
    if settled_accepted_merge is not None and not snapshot.exact_accepted_merge_observed:
        failed = (*failed, "exact_accepted_merge_readback")
    if failed and on_rejection is not None:
        on_rejection(
            ApplicationRejection(
                ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED,
                json.dumps(
                    {
                        "issue": source.issue_number,
                        "change": expected_change,
                        "pr": number,
                        "head": expected_head_sha,
                        "failed_predicates": [],
                    },
                    sort_keys=True,
                ),
                json.dumps(
                    {"failed_predicates": failed, "snapshot": asdict(snapshot)}, sort_keys=True
                ),
            )
        )
    return not failed


if TYPE_CHECKING:
    from investment_strategy.issue_comment_bridge import FreshMarkerAdmission


class _FreshMarkerEffectOptions(TypedDict, total=False):
    fresh_marker_admission: FreshMarkerAdmission


def run_effect_application(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    pre_apply_guard: PreApplyGuard | None = None,
    current_revision: str | None = None,
    apply_derived: bool = True,
    materialization_promote_change: bool = False,
    validated_materialization_revision: str | None = None,
    request_comment_id: int | None = None,
    defer_issue_comments: bool = False,
    allow_pending_continuation: bool = False,
    pending_application_correlation: str | None = None,
    application_request_body: str | None = None,
    authorization_revision: str | None = None,
    authorized_change: str | None = None,
    accepted_intent: bool = False,
    settled_accepted_merge: SettledMergeCarrier | None = None,
    reconcile_only: bool = False,
    uncertain_effect_index: int | None = None,
    proven_empty_original_effects: bool = False,
    original_322_recovery: bool = False,
    settled_reconciliation_base: str | None = None,
    fresh_marker_admission: FreshMarkerAdmission | None = None,
    accepted_correction_observer: (
        Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None
    ) = None,
) -> tuple[EffectBatch, ApplyResult]:
    """Apply through shared effect guards plus an optional mutation-adjacent guard."""

    batch = parse_effect_batch(
        raw_worker_result,
        source,
        authorized_change=authorized_change,
    )
    if batch.typed_result is None:
        return batch, ApplyResult(False, "typed application rejected:result-missing")
    physical_development_save = _implementation_development_save(batch, include_task_markers=False)
    adapter = GitHubEffectAdapter(
        repository,
        token,
        source,
        authorized_change=batch.typed_result.change,
        current_revision=current_revision,
        expected_result_kind=batch.typed_result.result.kind.value,
        request_comment_id=request_comment_id,
        physical_marker_save=_implementation_development_save(batch)
        and not physical_development_save,
        physical_development_save=physical_development_save,
        materialization_promote_change=materialization_promote_change,
        validated_materialization_revision=validated_materialization_revision,
        allow_pending_continuation=allow_pending_continuation,
        pending_application_correlation=pending_application_correlation,
        authorization_revision=authorization_revision,
        accepted_intent=accepted_intent,
        settled_reconciliation_base=(
            settled_reconciliation_base
            if not accepted_intent and not allow_pending_continuation and physical_development_save
            else None
        ),
        accepted_correction_observer=accepted_correction_observer,
    )

    if settled_accepted_merge is not None:
        adapter.bind_settled_merge(settled_accepted_merge)
    if fresh_marker_admission is not None:
        adapter.bind_fresh_marker_admission(
            fresh_marker_admission,
            application_request_body=application_request_body,
        )

    carrier_plan_provider = getattr(adapter, "carrier_plan_if_required", None)
    if not callable(carrier_plan_provider):
        carrier_plan_provider = None
    effect_rejection_provider = getattr(adapter, "effect_rejection", None)
    if not callable(effect_rejection_provider):
        effect_rejection_provider = None
    application_decision_persister = None
    if (
        request_comment_id is not None
        and application_request_body is not None
        and authorization_revision is not None
    ):

        def application_decision_persister(
            decision: ActionApplicationDecision,
            disposition: str,
            reason: str,
        ) -> bool:
            return adapter.persist_application_decision(
                decision,
                disposition=disposition,
                reason=reason,
                request_body=application_request_body,
                authorization_revision=authorization_revision,
                raw_worker_result=raw_worker_result,
            )

    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: acquire_current_github_preflight(repository, token),
        effect_guard=adapter.guard,
        apply_effect=adapter.apply,
        pre_apply_guard=pre_apply_guard,
        observe_postcondition=adapter.observe_postcondition,
        current_revision=current_revision,
        validate_implementation_delivery=getattr(adapter, "validate_implementation_delivery", None),
        validate_implementation_finding=getattr(adapter, "validate_implementation_finding", None),
        apply_derived=apply_derived,
        defer_issue_comments=defer_issue_comments,
        allow_pending_continuation=allow_pending_continuation,
        carrier_plan_for_effect=carrier_plan_provider,
        effect_rejection=effect_rejection_provider,
        accepted_intent=accepted_intent,
        reconcile_only=reconcile_only,
        uncertain_effect_index=uncertain_effect_index,
        proven_empty_original_effects=proven_empty_original_effects,
        durable_checkpoint_revision=(
            validated_materialization_revision if accepted_intent else None
        ),
        persist_application_decision=application_decision_persister,
        original_322_recovery=original_322_recovery,
    )
    return batch, result


def run_guarded_effect_application(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str | None = None,
    pre_apply_guard: PreApplyGuard | None = None,
    apply_derived: bool = True,
    materialization_promote_change: bool = False,
    validated_materialization_revision: str | None = None,
    request_comment_id: int | None = None,
    defer_issue_comments: bool = False,
    allow_pending_continuation: bool = False,
    pending_application_correlation: str | None = None,
    application_request_body: str | None = None,
    authorization_revision: str | None = None,
    authorized_change: str | None = None,
    accepted_intent: bool = False,
    settled_accepted_merge: SettledMergeCarrier | None = None,
    reconcile_only: bool = False,
    uncertain_effect_index: int | None = None,
    proven_empty_original_effects: bool = False,
    original_322_recovery: bool = False,
    settled_reconciliation_base: str | None = None,
    fresh_marker_admission: FreshMarkerAdmission | None = None,
    accepted_correction_observer: (
        Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None
    ) = None,
) -> tuple[EffectBatch, ApplyResult]:
    """Reject stale merge acceptance before and immediately adjacent to merge application."""

    batch = parse_effect_batch(
        raw_worker_result,
        source,
        authorized_change=authorized_change,
    )
    expected_change = None if batch.typed_result is None else batch.typed_result.change
    if settled_accepted_merge is not None and (
        not accepted_intent
        or settled_accepted_merge.qualified.request_comment_id != request_comment_id
    ):
        return batch, ApplyResult(False, "settled merge is not bound to the accepted request")

    rejections: list[ApplicationRejection] = []
    for effect in batch.effects:
        if _merge_payload(effect) is None:
            continue
        if not _merge_effect_allows(
            effect,
            source=source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            expected_change=expected_change,
            on_rejection=rejections.append,
            settled_accepted_merge=settled_accepted_merge,
        ):
            return batch, ApplyResult(
                False,
                "fresh merge acceptance rejected",
                rejection=rejections[-1] if rejections else None,
            )

    def fresh_guard(effect: StagedEffect) -> bool:
        return _merge_effect_allows(
            effect,
            source=source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            expected_change=expected_change,
            on_rejection=rejections.append,
            settled_accepted_merge=settled_accepted_merge,
        ) and (pre_apply_guard is None or pre_apply_guard(effect))

    marker_options: _FreshMarkerEffectOptions = {}
    if fresh_marker_admission is not None:
        marker_options["fresh_marker_admission"] = fresh_marker_admission
    applied_batch, result = run_effect_application(
        raw_worker_result,
        source=source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        apply_derived=apply_derived,
        materialization_promote_change=materialization_promote_change,
        validated_materialization_revision=validated_materialization_revision,
        request_comment_id=request_comment_id,
        defer_issue_comments=defer_issue_comments,
        allow_pending_continuation=allow_pending_continuation,
        pending_application_correlation=pending_application_correlation,
        application_request_body=application_request_body,
        authorization_revision=authorization_revision,
        authorized_change=authorized_change,
        accepted_intent=accepted_intent,
        settled_accepted_merge=settled_accepted_merge,
        reconcile_only=reconcile_only,
        uncertain_effect_index=uncertain_effect_index,
        proven_empty_original_effects=proven_empty_original_effects,
        original_322_recovery=original_322_recovery,
        settled_reconciliation_base=settled_reconciliation_base,
        accepted_correction_observer=accepted_correction_observer,
        pre_apply_guard=fresh_guard,
        **marker_options,
    )
    if not result.applied and rejections:
        evidence = result.recovery_evidence
        if (
            not accepted_intent
            and evidence is not None
            and evidence.unfinished_boundary == "effect-precondition"
            and evidence.write_call_entered is False
        ):
            # The shared engine recorded the exact before-write boundary
            # for this original invocation. Preserve the adjacent merge
            # rejection without upgrading an accepted retry's local non-call
            # into a historical zero-write claim.
            evidence = replace(evidence, rejection=rejections[-1])
        result = replace(result, rejection=rejections[-1], recovery_evidence=evidence)
    return applied_batch, result


def main() -> int:
    """Apply one result through merge acceptance plus effect reauthorization."""

    if len(sys.argv) != 2:
        raise RuntimeError("worker result path argument is required")
    repository = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN")
    if not repository or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")

    source = _source_from_environment()
    raw_worker_result = Path(sys.argv[1]).read_text(encoding="utf-8")
    batch, result = run_guarded_effect_application(
        raw_worker_result,
        source=source,
        repository=repository,
        token=token,
    )
    _write_github_outputs(result)
    print(
        json.dumps(
            {
                "applied": result.applied,
                "reason": result.reason,
                "effects": len(batch.effects),
            },
            sort_keys=True,
        )
    )
    return 0 if result.applied else 1


if __name__ == "__main__":
    raise SystemExit(main())
