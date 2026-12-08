"""Application-owned Change/work-product materialization for one effect ingress.

The semantic worker may request only content-addressed blob references. This
module turns those references into a repository-owned carrier or exact
validation target after fresh repository authorization. It deliberately has
no Issue-comment protocol and never consumes a dispatch Artifact.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import quote, urlencode

from investment_strategy.native_closing_preflight import has_native_closing_reference
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
    _claimed_open_carriers,
    _historical_carriers,
    qualify_implementation_carrier,
    qualify_supersession_branch,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    CarrierRequired,
    carrier_pr_identity,
    create_exact_git_commit,
    create_exact_git_tree,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_formal_qualification import _PROTECTED_AUTHORITY_PATHS
from investment_strategy.scheduled_agent_runtime import WorkerRequest, normalize_github_issue
from investment_strategy.scheduled_agent_validation_resource import (
    IncompleteGitHubObservation as _IncompleteGitHubObservation,
)
from investment_strategy.scheduled_agent_validation_resource import (
    ValidationResourcePlan,
    ValidationResourceTarget,
    WorkProductFile,
    WorkProductManifest,
    WorkProductPlan,
    _ancestor_comparison_paths,
    _as_mapping,
    _blob_text,
    _change_carrier_decision,
    _change_from_issue,
    _comparison_file_paths,
    _comparison_paths_from_file_entries,
    _construct_work_product,
    _content_sha_at,
    _content_text_at,
    _current_authorized_request,
    _current_default_branch,
    _github_json,
    _is_executor_config_authoring,
    _is_executor_task_and_implementation_materialization,
    _is_executor_task_bookkeeping,
    _is_historical_merged_carrier,
    _native_clean_integration_tree,
    _NativeIntegration,
    _open_pr_payload,
    _pending_source_is_current,
    _pending_source_route,
    _read_exact_ingress_blob,
    _read_source_issue,
    _reconciliation_message,
    _ref_head_sha,
    _replacement_branch,
    _review_openspec_required,
    _source_branch,
    _task_marker_update_is_checkbox_only,
    _valid_branch,
    _valid_repo_path,
    _valid_sha,
    _verify_git_blob_identity,
    completed_task_bookkeeping_is_current,
    prove_clean_diverged_openspec_target,
    resolve_validation_resource_target,
    work_product_path_allowed,
)

if TYPE_CHECKING:
    from investment_strategy.scheduled_agent_forward_correction_human import (
        ReservedProspectiveApproval,
    )

_CHANGE_LINE = re.compile(r"(?m)^Change:\s*([^\s]+)\s*$")
_ISSUE_LINK = re.compile(r"(?mi)^\s*Refs\s+#([0-9]+)\s*$")
_MATERIALIZATION_OPERATION = "application-materialize"
_IMPLEMENTATION_ACTION = "implement-change"


def materialization_message_is_safe(
    message: str,
    *,
    repository: str,
    issue_number: int,
) -> bool:
    """Return whether a producer commit message preserves the source Issue."""
    return not has_native_closing_reference(
        message,
        repository_full_name=repository,
        coordination_issue=issue_number,
    )


@dataclass(frozen=True)
class MaterializationRequest:
    """Untrusted content-addressed materialization input from a worker result."""

    issue_number: int
    expected_change: str
    change: str
    branch: str
    base_sha: str
    message: str
    files: tuple[WorkProductFile, ...]
    pr_number: int | None


@dataclass(frozen=True)
class MaterializationRevisions:
    """Authorization, declared base, actual write parent and fresh default differ."""

    accepted_authorization: str
    carrier_base: str
    mutation_preimage: str
    current_default: str
    authored_parent: str | None = None


@dataclass(frozen=True)
class MaterializationWitness:
    """Immutable accepted content, independent of the current validation target."""

    revision: str
    desired_blobs: tuple[tuple[str, str], ...]
    revisions: MaterializationRevisions
    observed_carrier_revision: str | None = None
    native_marker_normalized: bool = False
    # Derived from verified immutable Git objects, for this invocation only.
    marker_projection: tuple[str, str, str] | None = field(default=None, repr=False, compare=False)
    apply_definition_unchanged: bool = field(default=False, repr=False, compare=False)


@dataclass(frozen=True)
class NativeMarkerNormalization:
    """Exact read-only H/D integration facts; never an authorization or settled effect."""

    carrier_revision: str
    default_revision: str
    tree: str
    entries: Mapping[str, tuple[str, str, str]]
    generated_blobs: Mapping[str, bytes]


@dataclass(frozen=True)
class MaterializationProof:
    disposition: Literal["COMPLETE", "INCOMPLETE", "CONTRADICTORY", "UNKNOWN"]
    target: ValidationResourceTarget | None = None
    witness: MaterializationWitness | None = None
    reason: str | None = None
    application_request: MaterializationRequest | None = None
    carrier_plan: CarrierPlan | None = None
    historical_witness: MaterializationWitness | None = None
    native_implementation_save: _NativeImplementationSave | None = None

    @property
    def marker_normalization(self) -> NativeMarkerNormalization | None:
        save = self.native_implementation_save
        if save is None or not save.marker_only or self.application_request is None:
            return None
        return NativeMarkerNormalization(
            self.application_request.base_sha,
            save.default_revision,
            save.integration.tree,
            save.integration.normalized,
            save.integration.generated,
        )

    def __post_init__(self) -> None:
        if self.disposition == "COMPLETE":
            if self.target is None or self.witness is None or self.reason is not None:
                raise ValueError("complete materialization requires target and witness")
        elif self.target is not None or self.witness is not None:
            raise ValueError("unproved materialization cannot carry a target or witness")
        elif self.disposition in {"CONTRADICTORY", "UNKNOWN"} and not self.reason:
            raise ValueError("unproved materialization requires a reason")
        if self.native_implementation_save is not None and (
            self.disposition != "INCOMPLETE" or self.application_request is None
        ):
            raise ValueError("only proven incomplete work may carry native normalization")
        if self.carrier_plan is not None and (
            self.disposition != "INCOMPLETE" or self.application_request is None
        ):
            raise ValueError("only a proven incomplete carrier may require a PR")


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _valid_change(value: object, *, allow_unset: bool = False) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and (allow_unset or value != "unset")
        and not any(character.isspace() for character in value)
    )


def parse_materialization_payload(
    payload: Mapping[str, object],
    source: WorkerRequest,
) -> MaterializationRequest:
    """Validate the structural materialization envelope, not carrier semantics."""

    allowed = {
        "issue_number",
        "operation",
        "expected_change",
        "change",
        "branch",
        "base_sha",
        "message",
        "files",
        "pr_number",
    }
    if set(payload) - allowed or payload.get("operation") != _MATERIALIZATION_OPERATION:
        raise ValueError("application materialization payload shape is invalid")
    if payload.get("issue_number") != source.issue_number:
        raise ValueError("application materialization Issue identity is invalid")
    expected_change = payload.get("expected_change")
    change = payload.get("change")
    branch = payload.get("branch")
    base_sha = payload.get("base_sha")
    message = payload.get("message")
    raw_files = payload.get("files")
    pr_number = payload.get("pr_number")
    if (
        not _valid_change(expected_change, allow_unset=True)
        or not _valid_change(change)
        or not _valid_branch(branch)
        or not _valid_sha(base_sha)
        or not isinstance(message, str)
        or not message.strip()
        or not isinstance(raw_files, list)
        or (pr_number is not None and _positive_int(pr_number) is None)
    ):
        raise ValueError("application materialization identity is invalid")
    files: list[WorkProductFile] = []
    seen_paths: set[str] = set()
    for raw_file in raw_files:
        if not isinstance(raw_file, Mapping) or set(raw_file) != {
            "path",
            "blob_sha",
            "expected_sha",
        }:
            raise ValueError("application materialization file manifest is invalid")
        path = raw_file.get("path")
        blob_sha = raw_file.get("blob_sha")
        expected_sha = raw_file.get("expected_sha")
        if (
            not _valid_repo_path(path)
            or not _valid_sha(blob_sha)
            or (expected_sha is not None and not _valid_sha(expected_sha))
        ):
            raise ValueError("application materialization file identity is invalid")
        normalized_path = cast(str, path)
        if normalized_path in seen_paths:
            raise ValueError("application materialization contains duplicate paths")
        seen_paths.add(normalized_path)
        files.append(
            WorkProductFile(
                path=normalized_path,
                blob_sha=cast(str, blob_sha),
                expected_sha=cast(str | None, expected_sha),
            )
        )

    normalized_expected = cast(str, expected_change)
    normalized_pr = None if pr_number is None else cast(int, pr_number)
    if normalized_expected == "unset":
        # First-carrier creation remains intentionally strict. Continuation
        # qualification applies only after immutable Change identity exists.
        if branch != _source_branch(change):
            raise ValueError("first Change materialization branch is not bound to Change")
        if source != WorkerRequest(source.issue_number, "lead", "propose-change"):
            raise ValueError("first Change materialization is only legal for Lead / propose-change")
        if (
            normalized_pr is not None
            or not files
            or any(file.expected_sha is not None for file in files)
        ):
            raise ValueError("first Change materialization must create only new paths")
        prefix = f"openspec/changes/{cast(str, change)}/"
        if any(not file.path.startswith(prefix) for file in files):
            raise ValueError("first Change materialization path is outside the Change")
    else:
        # The formally retired carrier can be replaced by the mapped owner of
        # the next unfinished work: Lead first restores the approved OpenSpec
        # tasks, while Executor may subsequently implement the reviewed slice.
        supersession_owner = (source.role, source.action) in {
            ("lead", "resolve-question"),
            ("executor", _IMPLEMENTATION_ACTION),
        }
        supersession = bool(
            normalized_pr is None
            and supersession_owner
            and re.fullmatch(
                rf"agent/{re.escape(cast(str, change))}-supersedes-[1-9][0-9]*",
                cast(str, branch),
            )
            and files
        )
        if normalized_pr is None and not supersession:
            raise ValueError("existing Change materialization requires an exact PR")
        if normalized_expected != change:
            raise ValueError("existing Change materialization Change identity is inconsistent")
        # Branch identity is intentionally structural here. The application
        # carrier qualifier owns semantic initial/continuation eligibility.
        if files and not all(
            work_product_path_allowed(source, normalized_expected, file.path) for file in files
        ):
            raise ValueError("existing Change materialization path is outside Action capability")

    return MaterializationRequest(
        issue_number=source.issue_number,
        expected_change=normalized_expected,
        change=cast(str, change),
        branch=cast(str, branch),
        base_sha=cast(str, base_sha),
        message=message,
        files=tuple(files),
        pr_number=normalized_pr,
    )


def materialization_requires_validation(
    request: MaterializationRequest,
    source: WorkerRequest,
) -> bool:
    """Derive exact OpenSpec validation need from the requested capability."""

    if not request.files:
        return True
    return any(file.path.startswith("openspec/") for file in request.files) and (
        _review_openspec_required(source)
    )


def _branch_head(repository: str, token: str, branch: str) -> str | None:
    payload = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"git/ref/heads/{quote(branch, safe='/')}",
                allow_not_found=True,
            ),
        )
    )
    if payload is None:
        return None
    obj = _as_mapping(payload.get("object"))
    sha = None if obj is None else obj.get("sha")
    if not _valid_sha(sha):
        raise _IncompleteGitHubObservation(
            "application materialization branch observation is incomplete"
        )
    return cast(str, sha)


def _matching_prs(
    repository: str,
    token: str,
    branch: str,
) -> list[Mapping[str, object]]:
    owner = repository.split("/", 1)[0]
    query = urlencode({"state": "all", "head": f"{owner}:{branch}", "per_page": 100})
    raw = _github_json(repository, token, f"pulls?{query}")
    if not isinstance(raw, list) or len(raw) >= 100:
        raise _IncompleteGitHubObservation("application materialization PR discovery is incomplete")
    result: list[Mapping[str, object]] = []
    for item in raw:
        payload = _as_mapping(item)
        if payload is None:
            raise _IncompleteGitHubObservation(
                "application materialization PR discovery is malformed"
            )
        result.append(payload)
    return result


def _pr_matches(
    pr: Mapping[str, object],
    *,
    repository: str,
    branch: str,
    default_branch: str,
    revision: str,
    issue_number: int,
    change: str,
    base_revision: str | None = None,
    require_openspec_title: bool = True,
) -> bool:
    head = _as_mapping(pr.get("head"))
    base = _as_mapping(pr.get("base"))
    head_repo = None if head is None else _as_mapping(head.get("repo"))
    base_repo = None if base is None else _as_mapping(base.get("repo"))
    body = pr.get("body")
    title = pr.get("title")
    if not isinstance(body, str) or not isinstance(title, str):
        return False
    issue_link = _ISSUE_LINK.search(body)
    return bool(
        pr.get("state") == "open"
        and pr.get("merged") is not True
        and head is not None
        and base is not None
        and head_repo is not None
        and base_repo is not None
        and head_repo.get("full_name") == repository
        and base_repo.get("full_name") == repository
        and head.get("ref") == branch
        and head.get("sha") == revision
        and base.get("ref") == default_branch
        and (base_revision is None or base.get("sha") == base_revision)
        and (not require_openspec_title or f"OpenSpec: {change}" in title)
        and issue_link is not None
        and int(issue_link.group(1)) == issue_number
    )


def _verify_revision(
    repository: str,
    token: str,
    request: MaterializationRequest,
    revision: str,
) -> None:
    comparison = _as_mapping(
        cast(object, _github_json(repository, token, f"compare/{request.base_sha}...{revision}"))
    )
    base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    files = None if comparison is None else comparison.get("files")
    commits = None if comparison is None else comparison.get("commits")
    commit = _as_mapping(commits[0]) if isinstance(commits, list) and len(commits) == 1 else None
    parents = None if commit is None else commit.get("parents")
    parent = _as_mapping(parents[0]) if isinstance(parents, list) and len(parents) == 1 else None
    if (
        comparison is None
        or comparison.get("status") != "ahead"
        or _positive_int(comparison.get("ahead_by")) != 1
        or comparison.get("behind_by") != 0
        or comparison.get("too_large") is True
        or not _valid_sha(revision)
        or base_commit is None
        or base_commit.get("sha") != request.base_sha
        or commit is None
        or commit.get("sha") != revision
        or not isinstance(parents, list)
        or len(parents) != 1
        or parent is None
        or parent.get("sha") != request.base_sha
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        raise RuntimeError("application materialization revision is not one commit on the base")
    try:
        observed_paths = _comparison_paths_from_file_entries(
            files,
            malformed_error="application materialization revision file evidence is incomplete",
        )
    except RuntimeError as exc:
        raise RuntimeError(
            "application materialization revision file evidence is incomplete"
        ) from exc
    if observed_paths != {file.path for file in request.files}:
        raise RuntimeError("application materialization revision contains unrelated paths")
    for file in request.files:
        if _content_sha_at(repository, token, path=file.path, revision=revision) != file.blob_sha:
            raise RuntimeError(
                "application materialization revision does not resolve requested blobs"
            )


def _verify_existing_pr_revision_lineage(
    repository: str,
    token: str,
    request: MaterializationRequest,
    revision: str,
) -> None:
    """Verify an existing PR still descends from its exact accepted first commit.

    An open first-carrier PR may receive later commits that refine the same
    OpenSpec Change while review is pending. Reuse that carrier only when the
    immutable accepted manifest is the first exact commit, every descendant
    is linear and changes only manifest paths, and every current manifest path
    is present at the observed head. A branch without its exact PR remains
    subject to ``_verify_revision``'s single-commit rule.
    """

    expected_paths = {file.path for file in request.files}
    comparison = _as_mapping(
        cast(object, _github_json(repository, token, f"compare/{request.base_sha}...{revision}"))
    )
    base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    commits = None if comparison is None else comparison.get("commits")
    files = None if comparison is None else comparison.get("files")
    ahead_by = None if comparison is None else _positive_int(comparison.get("ahead_by"))
    if (
        comparison is None
        or comparison.get("status") != "ahead"
        or comparison.get("behind_by") != 0
        or base_commit is None
        or base_commit.get("sha") != request.base_sha
        or ahead_by is None
        or ahead_by > 32
        or not isinstance(commits, list)
        or len(commits) != ahead_by
        or ahead_by < 1
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        raise RuntimeError("application materialization PR lineage is incomplete")

    changed_paths = _comparison_paths_from_file_entries(
        files,
        malformed_error="application materialization PR path evidence is incomplete",
    )
    if changed_paths != expected_paths:
        raise RuntimeError("application materialization PR contains unrelated or missing paths")

    previous = request.base_sha
    observed_commits: set[str] = set()
    for index, raw_commit in enumerate(commits):
        commit = _as_mapping(raw_commit)
        sha = None if commit is None else commit.get("sha")
        parents = None if commit is None else commit.get("parents")
        parent = (
            _as_mapping(parents[0]) if isinstance(parents, list) and len(parents) == 1 else None
        )
        if (
            not _valid_sha(sha)
            or sha in observed_commits
            or not isinstance(parents, list)
            or len(parents) != 1
            or parent is None
            or parent.get("sha") != previous
        ):
            raise RuntimeError("application materialization PR ancestry is not linear")
        observed_commits.add(cast(str, sha))
        if index == 0:
            _verify_revision(repository, token, request, cast(str, sha))
        else:
            delta = _as_mapping(
                cast(object, _github_json(repository, token, f"compare/{previous}...{sha}"))
            )
            delta_base = None if delta is None else _as_mapping(delta.get("base_commit"))
            delta_commits = None if delta is None else delta.get("commits")
            delta_files = None if delta is None else delta.get("files")
            delta_commit = (
                _as_mapping(delta_commits[0])
                if isinstance(delta_commits, list) and len(delta_commits) == 1
                else None
            )
            delta_parents = None if delta_commit is None else delta_commit.get("parents")
            delta_parent = (
                _as_mapping(delta_parents[0])
                if isinstance(delta_parents, list) and len(delta_parents) == 1
                else None
            )
            if (
                delta is None
                or delta.get("status") != "ahead"
                or _positive_int(delta.get("ahead_by")) != 1
                or delta.get("behind_by") != 0
                or delta_base is None
                or delta_base.get("sha") != previous
                or not isinstance(delta_commits, list)
                or len(delta_commits) != 1
                or delta_commit is None
                or delta_commit.get("sha") != sha
                or not isinstance(delta_parents, list)
                or len(delta_parents) != 1
                or delta_parent is None
                or delta_parent.get("sha") != previous
                or not isinstance(delta_files, list)
                or not delta_files
                or len(delta_files) >= 300
                or delta.get("too_large") is True
            ):
                raise RuntimeError(
                    "application materialization PR descendant evidence is incomplete"
                )
            delta_paths = _comparison_paths_from_file_entries(
                delta_files,
                malformed_error="application materialization PR descendant paths are incomplete",
            )
            if not delta_paths.issubset(expected_paths):
                raise RuntimeError(
                    "application materialization PR descendant changes unrelated paths"
                )
        previous = cast(str, sha)

    if previous != revision:
        raise RuntimeError(
            "application materialization PR head is not the final accepted descendant"
        )
    for file in request.files:
        if not _valid_sha(_content_sha_at(repository, token, path=file.path, revision=revision)):
            raise RuntimeError("application materialization PR head is missing a manifest path")


def _create_revision(
    repository: str,
    token: str,
    request: MaterializationRequest,
    before_write: Callable[[], None] | None = None,
) -> str:
    commit = _as_mapping(
        cast(object, _github_json(repository, token, f"git/commits/{request.base_sha}"))
    )
    base_tree = None if commit is None else _as_mapping(commit.get("tree"))
    base_tree_sha = None if base_tree is None else base_tree.get("sha")
    if not _valid_sha(base_tree_sha):
        raise RuntimeError("application materialization base tree identity is incomplete")
    if before_write is not None:
        before_write()
    tree_sha = create_exact_git_tree(
        lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
        base_tree_sha=cast(str, base_tree_sha),
        elements=[
            {"path": f.path, "mode": "100644", "type": "blob", "sha": f.blob_sha}
            for f in request.files
        ],
        label="application materialization",
    )
    if before_write is not None:
        before_write()
    return create_exact_git_commit(
        lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
        message=request.message,
        tree_sha=tree_sha,
        parents=[request.base_sha],
        label="application materialization",
    )


def _verify_new_carrier_base_is_empty(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
) -> None:
    """Recheck that immutable first-carrier intent only adds new Change paths."""

    for file in request.files:
        if (
            _content_sha_at(
                repository,
                token,
                path=file.path,
                revision=request.base_sha,
            )
            is not None
        ):
            raise RuntimeError(
                "application materialization first-carrier path already exists at base"
            )
    existing_directory = _github_json(
        repository,
        token,
        f"contents/openspec/changes/{quote(request.change, safe='')}?"
        f"{urlencode({'ref': request.base_sha})}",
        allow_not_found=True,
    )
    if existing_directory is not None:
        raise RuntimeError("application materialization Change directory already exists at base")


def _new_carrier_pr_plan(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    default_branch: str,
    authorization_revision: str,
    revision: str,
) -> CarrierPlan:
    title = f"OpenSpec: {request.change}"
    body = f"Formalize OpenSpec change `{request.change}`.\n\nRefs #{source.issue_number}"
    return make_carrier_plan(
        repository=repository,
        issue_number=source.issue_number,
        change=request.change,
        action=source.action,
        authorization_revision=authorization_revision,
        operation="pull-request-create",
        target={
            "head_ref": request.branch,
            "base_ref": default_branch,
            "repository": repository,
        },
        expected={
            "head_ref": request.branch,
            "head_sha": revision,
            "base_ref": default_branch,
            "base_sha": authorization_revision,
            "existing_pr_count": 0,
        },
        requested={
            "title": title,
            "body": body,
            "head": request.branch,
            "base": default_branch,
            "draft": False,
            "head_sha": revision,
        },
        expected_postcondition={
            "repository": repository,
            "issue_number": source.issue_number,
            "state": "open",
            "merged": False,
            "title": title,
            "body": body,
            "draft": False,
            "head_ref": request.branch,
            "head_sha": revision,
            "base_ref": default_branch,
            "base_sha": authorization_revision,
        },
    )


def _ensure_new_carrier(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    authorization_revision: str,
    supersession: bool = False,
    before_write: Callable[[], None] | None = None,
) -> tuple[str, int]:
    if supersession:
        if not qualify_supersession_branch(
            repository=repository,
            token=token,
            issue_number=source.issue_number,
            change=request.change,
            branch=request.branch,
            current_revision=authorization_revision,
        ):
            raise RuntimeError("application supersession has no formal retirement authority")
        if any(file.path.startswith(".github/workflows/") for file in request.files):
            # The native GitHub Actions token cannot author workflow updates.
            # First establish a bounded non-workflow carrier; subsequent
            # implement-change slices use the existing PR-head actuator.
            raise RuntimeError("supersession first slice requires the non-workflow carrier")
    else:
        _verify_new_carrier_base_is_empty(request, repository=repository, token=token)
    revision = _branch_head(repository, token, request.branch)
    if revision is None:
        revision = _create_revision(repository, token, request, before_write=before_write)
        if before_write is not None:
            before_write()
        existing_head = _branch_head(repository, token, request.branch)
        if existing_head is not None and existing_head != revision:
            raise RuntimeError("application materialization branch changed before ref creation")
        if existing_head is None:
            _github_json(
                repository,
                token,
                "git/refs",
                method="POST",
                payload={"ref": f"refs/heads/{request.branch}", "sha": revision},
            )
        if _branch_head(repository, token, request.branch) != revision:
            raise RuntimeError("application materialization branch postcondition was not observed")
    _verify_revision(repository, token, request, revision)

    prs = _matching_prs(repository, token, request.branch)
    if len(prs) > 1:
        raise RuntimeError("application materialization found duplicate Change PR carriers")
    if not prs:
        raise CarrierRequired(
            _new_carrier_pr_plan(
                request,
                source,
                repository=repository,
                default_branch=default_branch,
                authorization_revision=authorization_revision,
                revision=revision,
            )
        )
    pr = prs[0]
    number = pr.get("number")
    if _positive_int(number) is None or not _pr_matches(
        pr,
        repository=repository,
        branch=request.branch,
        default_branch=default_branch,
        revision=revision,
        issue_number=source.issue_number,
        change=request.change,
        base_revision=authorization_revision,
    ):
        raise RuntimeError("application materialization Change PR identity is invalid")
    return revision, cast(int, number)


def _pending_new_carrier(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    before_write: Callable[[], None] | None = None,
) -> tuple[str, int]:
    """Reconcile an existing first carrier after a disjoint default-branch advance."""

    try:
        default_paths = _ancestor_comparison_paths(
            repository,
            token,
            base_sha=request.base_sha,
            revision=current_revision,
        )
    except RuntimeError as exc:
        raise RuntimeError(
            "application materialization first-carrier base is not an ancestor"
        ) from exc
    carrier_paths = {file.path for file in request.files}
    if default_paths.intersection(carrier_paths):
        raise RuntimeError(
            "application materialization first-carrier base overlaps default-branch changes"
        )

    _verify_new_carrier_base_is_empty(request, repository=repository, token=token)

    revision = _branch_head(repository, token, request.branch)
    if revision is None:
        return _ensure_new_carrier(
            request,
            source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            authorization_revision=current_revision,
            before_write=before_write,
        )
    prs = _matching_prs(repository, token, request.branch)
    if len(prs) > 1:
        raise RuntimeError("application materialization pending carrier count is ambiguous")
    if not prs:
        # Before PR creation the branch-ref interruption prefix remains exact:
        # only the one accepted content commit may be resumed.
        _verify_revision(repository, token, request, revision)
        raise CarrierRequired(
            _new_carrier_pr_plan(
                request,
                source,
                repository=repository,
                default_branch=default_branch,
                authorization_revision=current_revision,
                revision=revision,
            )
        )
    pr = prs[0]
    number = pr.get("number")
    base = _as_mapping(pr.get("base"))
    base_revision = None if base is None else base.get("sha")
    if (
        _positive_int(number) is None
        or not _pr_matches(
            pr,
            repository=repository,
            branch=request.branch,
            default_branch=default_branch,
            revision=revision,
            issue_number=source.issue_number,
            change=request.change,
        )
        or not _valid_sha(base_revision)
        or base_revision not in {request.base_sha, current_revision}
    ):
        raise RuntimeError("application materialization pending carrier identity is invalid")
    _verify_existing_pr_revision_lineage(repository, token, request, revision)
    return revision, cast(int, number)


def _persist_change(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
) -> None:
    issue = _as_mapping(
        cast(object, _github_json(repository, token, f"issues/{request.issue_number}"))
    )
    if issue is None or issue.get("state") != "open":
        raise RuntimeError("application materialization source Issue is not open")
    current = _change_from_issue(issue)
    if current == request.change:
        return
    if current != "unset":
        raise RuntimeError("application materialization source Change is no longer unset")
    body = issue.get("body")
    if not isinstance(body, str) or _CHANGE_LINE.findall(body) != ["unset"]:
        raise RuntimeError("application materialization source Change line is ambiguous")
    updated, count = _CHANGE_LINE.subn(f"Change: {request.change}", body, count=1)
    if count != 1:
        raise RuntimeError("application materialization Change update is ambiguous")
    _github_json(
        repository,
        token,
        f"issues/{request.issue_number}",
        method="PATCH",
        payload={"body": updated},
    )
    fresh = _as_mapping(
        cast(object, _github_json(repository, token, f"issues/{request.issue_number}"))
    )
    if fresh is None or _change_from_issue(fresh) != request.change:
        raise RuntimeError("application materialization Change postcondition was not observed")


def _target(
    request: MaterializationRequest,
    *,
    repository: str,
    revision: str,
    pr_number: int,
    validation_required: bool,
    branch: str | None = None,
) -> ValidationResourceTarget:
    return ValidationResourceTarget(
        repository=repository,
        revision=revision,
        correlation=f"effect-request-{request.issue_number}",
        pr_number=pr_number,
        change=request.change,
        validation_required=validation_required,
        branch=request.branch if branch is None else branch,
    )


def _implementation_manifest_capability_allowed(
    request: MaterializationRequest,
    source: WorkerRequest,
) -> bool:
    if not request.files:
        return True
    if not all(
        work_product_path_allowed(source, request.expected_change, file.path)
        for file in request.files
    ):
        return False
    if not any(file.path.startswith("openspec/") for file in request.files):
        return True
    return (
        _is_executor_task_bookkeeping(
            source,
            request.expected_change,
            request.files,
        )
        or _is_executor_task_and_implementation_materialization(
            source,
            request.expected_change,
            request.files,
        )
        or _is_executor_config_authoring(
            source,
            request.expected_change,
            request.files,
        )
    )


def _qualified_implementation_decision(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
) -> ImplementationCarrierQualification:
    if request.pr_number is None:
        raise RuntimeError("implementation materialization requires an exact PR")
    decision = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=request.expected_change,
        pr_number=request.pr_number,
        current_revision=current_revision,
    )
    if (
        decision.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED", "HISTORICAL_MERGED"}
        or decision.branch != request.branch
        or decision.head_sha is None
        or decision.pr_number != request.pr_number
    ):
        raise RuntimeError(f"implementation carrier is not eligible: {decision.reason}")
    if decision.disposition == "HISTORICAL_MERGED" and (
        request.base_sha != decision.head_sha
        or not completed_task_bookkeeping_is_current(
            repository,
            token,
            change=request.change,
            revision=decision.head_sha,
            files=request.files,
        )
    ):
        raise RuntimeError(
            "historical implementation only permits unchanged complete task observation"
        )
    return decision


def _revision_tree_snapshot(
    repository: str,
    token: str,
    revision: str,
    *,
    exact_commit: Mapping[str, object] | None = None,
) -> tuple[str, dict[str, Mapping[str, object]]]:
    commit = exact_commit
    if commit is None:
        commit = _as_mapping(
            cast(object, _github_json(repository, token, f"git/commits/{revision}"))
        )
    elif commit.get("sha") != revision:
        raise _IncompleteGitHubObservation("implementation exact tree commit is incomplete")
    tree = None if commit is None else _as_mapping(commit.get("tree"))
    tree_sha = None if tree is None else tree.get("sha")
    if not _valid_sha(tree_sha):
        raise _IncompleteGitHubObservation("implementation carrier tree identity is incomplete")
    payload = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"git/trees/{tree_sha}?recursive=1",
            ),
        )
    )
    raw_entries = None if payload is None else payload.get("tree")
    if (
        payload is None
        or payload.get("sha") != tree_sha
        or payload.get("truncated") is True
        or (exact_commit is not None and payload.get("truncated") is not False)
        or not isinstance(raw_entries, list)
    ):
        raise _IncompleteGitHubObservation("implementation carrier tree observation is incomplete")
    entries: dict[str, Mapping[str, object]] = {}
    for raw_entry in raw_entries:
        entry = _as_mapping(raw_entry)
        path = None if entry is None else entry.get("path")
        mode = None if entry is None else entry.get("mode")
        entry_type = None if entry is None else entry.get("type")
        sha = None if entry is None else entry.get("sha")
        if (
            not isinstance(path, str)
            or not isinstance(mode, str)
            or not isinstance(entry_type, str)
            or not isinstance(sha, str)
            or path in entries
        ):
            raise _IncompleteGitHubObservation("implementation carrier tree entry is malformed")
        entries[cast(str, path)] = cast(Mapping[str, object], entry)
    return cast(str, tree_sha), entries


def _tree_entry_identity(
    entry: Mapping[str, object] | None,
) -> tuple[object, object, object] | None:
    if entry is None:
        return None
    return entry.get("mode"), entry.get("type"), entry.get("sha")


def _fresh_implementation_write_authorization(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    expected_head: str,
    preserve_physical_test_save: bool = False,
) -> None:
    if _ref_head_sha(repository, token, default_branch) != current_revision:
        raise RuntimeError("implementation materialization default branch changed")
    if _current_authorized_request(repository, token) != source:
        raise RuntimeError("implementation materialization source dispatch changed")
    decision = _qualified_implementation_decision(
        request,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
    )
    if decision.head_sha != expected_head:
        raise RuntimeError("implementation carrier head changed before mutation")
    if preserve_physical_test_save and (
        decision.disposition != "RECONCILIATION_REQUIRED"
        or not _physical_test_reconciliation_scope(
            request, head=expected_head, reason=decision.reason
        )
    ):
        raise RuntimeError("physical test save reconciliation authority changed")


def _verify_implementation_manifest_freshness(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    carrier_head: str,
) -> None:
    if request.base_sha not in {current_revision, carrier_head}:
        comparison = _as_mapping(
            cast(
                object,
                _github_json(
                    repository,
                    token,
                    f"compare/{request.base_sha}...{carrier_head}",
                ),
            )
        )
        if (
            comparison is None
            or comparison.get("status") != "ahead"
            or comparison.get("behind_by") != 0
        ):
            raise RuntimeError("implementation manifest base is not an ancestor of carrier")
    for file in request.files:
        if _content_sha_at(repository, token, path=file.path, revision=carrier_head) != (
            file.expected_sha
        ):
            raise RuntimeError("implementation manifest expected content is stale")
        if file.path == f"openspec/changes/{request.change}/tasks.md" and (
            file.blob_sha != file.expected_sha
        ):
            current = _content_text_at(repository, token, path=file.path, revision=carrier_head)
            candidate = _blob_text(repository, token, file.blob_sha)
            if not _task_marker_update_is_checkbox_only(current, candidate):
                raise RuntimeError("implementation task update must be checkbox-only")


def _manifest_is_current(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    revision: str,
) -> bool:
    return all(
        _content_sha_at(repository, token, path=file.path, revision=revision) == file.blob_sha
        for file in request.files
    )


def _reconciliation_overlay(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    carrier_head: str,
    preserve_physical_test_save: bool = False,
    observe_default_history: Callable[[str, str], None] | None = None,
) -> tuple[str, list[dict[str, object]], bool]:
    comparison = _as_mapping(
        cast(
            object,
            _github_json(
                repository,
                token,
                f"compare/{current_revision}...{carrier_head}",
            ),
        )
    )
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    merge_base_sha = None if merge_base is None else merge_base.get("sha")
    if not _valid_sha(merge_base_sha):
        raise RuntimeError("implementation reconciliation merge-base is incomplete")

    default_changed = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=current_revision,
    )
    carrier_changed = _comparison_file_paths(
        repository,
        token,
        base_sha=cast(str, merge_base_sha),
        revision=carrier_head,
    )
    carrier_tree_sha, carrier_entries = _revision_tree_snapshot(repository, token, carrier_head)
    _default_tree_sha, default_entries = _revision_tree_snapshot(
        repository,
        token,
        current_revision,
    )
    manifest_paths = {file.path for file in request.files}
    unresolved = any(
        _tree_entry_identity(default_entries.get(path))
        != _tree_entry_identity(carrier_entries.get(path))
        for path in (default_changed & carrier_changed) - manifest_paths
    )
    if unresolved and not (
        preserve_physical_test_save and not default_changed.intersection(manifest_paths)
    ):
        raise RuntimeError("implementation reconciliation has an unresolved overlapping change")

    if observe_default_history is not None:
        observe_default_history(cast(str, merge_base_sha), _default_tree_sha)

    tree_elements: list[dict[str, object]] = []
    imported_paths = () if unresolved else sorted(default_changed - manifest_paths)
    for path in imported_paths:
        default_entry = default_entries.get(path)
        carrier_entry = carrier_entries.get(path)
        if _tree_entry_identity(default_entry) == _tree_entry_identity(carrier_entry):
            continue
        if default_entry is None:
            if carrier_entry is None:
                continue
            tree_elements.append(
                {
                    "path": path,
                    "mode": carrier_entry["mode"],
                    "type": carrier_entry["type"],
                    "sha": None,
                }
            )
            continue
        if default_entry.get("type") != "blob":
            raise RuntimeError("implementation reconciliation default change is not a blob")
        tree_elements.append(
            {
                "path": path,
                "mode": default_entry["mode"],
                "type": "blob",
                "sha": default_entry["sha"],
            }
        )

    for file in request.files:
        carrier_entry = carrier_entries.get(file.path)
        default_entry = default_entries.get(file.path)
        if unresolved and (
            carrier_entry is None
            or carrier_entry.get("type") != "blob"
            or carrier_entry.get("mode") not in {"100644", "100755"}
            or carrier_entry.get("sha") != file.expected_sha
        ):
            raise RuntimeError("physical test save has an unsafe carrier preimage")
        mode = "100644"
        if carrier_entry is not None and carrier_entry.get("type") == "blob":
            mode = cast(str, carrier_entry["mode"])
        elif default_entry is not None and default_entry.get("type") == "blob":
            mode = cast(str, default_entry["mode"])
        tree_elements.append(
            {
                "path": file.path,
                "mode": mode,
                "type": "blob",
                "sha": file.blob_sha,
            }
        )
    return carrier_tree_sha, tree_elements, not unresolved


def _physical_test_reconciliation_scope(
    request: MaterializationRequest, *, head: str, reason: str
) -> bool:
    return (
        request.base_sha == head
        and reason
        in {
            "initial-carrier-requires-default-reconciliation",
            "carrier-pr-base-is-stale",
            "continuation-carrier-requires-default-reconciliation",
        }
        and bool(request.files)
        and all(
            file.expected_sha is not None
            and PurePosixPath(file.path).parts[:1] == ("tests",)
            and PurePosixPath(file.path).suffix == ".py"
            for file in request.files
        )
    )


def _unchanged_default_manifest_history(
    repository: str,
    token: str,
    request: MaterializationRequest,
    boundaries: tuple[tuple[str, str, str], ...],
) -> bool:
    """Check the deployed first-parent path, including changes later reverted."""
    observations: dict[
        str, tuple[str, str | None, tuple[tuple[object, object, object] | None, ...]]
    ] = {}
    if len(boundaries) != 2:
        return False
    historical_revision = boundaries[0][1]
    manifest_paths = tuple(item.path for item in request.files)
    proper_prefixes = sorted(
        {
            str(parent)
            for path in manifest_paths
            for parent in PurePosixPath(path).parents
            if parent != PurePosixPath(".")
        }
    )
    expected_paths: tuple[tuple[object, object, object] | None, ...] | None = None
    for index, (merge_base, head, expected_tree) in enumerate(boundaries):
        targets = {merge_base}
        if index == 1:
            targets.add(historical_revision)
        seen: set[str] = set()
        revision = head
        while revision not in seen:
            seen.add(revision)
            if revision not in observations:
                commit = _as_mapping(_github_json(repository, token, f"git/commits/{revision}"))
                parents = None if commit is None else commit.get("parents")
                if commit is None or not isinstance(parents, list):
                    return False
                first = None if not parents else _as_mapping(parents[0])
                previous = None if first is None else first.get("sha")
                if parents and not _valid_sha(previous):
                    return False
                tree, entries = _revision_tree_snapshot(
                    repository, token, revision, exact_commit=commit
                )
                paths = tuple(
                    _tree_entry_identity(entries.get(item.path)) for item in request.files
                )
                if any(
                    item is not None
                    and (
                        item[0] not in {"100644", "100755"}
                        or item[1] != "blob"
                        or not _valid_sha(item[2])
                    )
                    for item in paths
                ):
                    return False
                blockers: list[tuple[object, object, object] | None] = []
                for prefix in proper_prefixes:
                    entry = _tree_entry_identity(entries.get(prefix))
                    if entry is None:
                        blockers.append(None)
                        continue
                    mode, kind, sha = entry
                    if not _valid_sha(sha) or (mode, kind) not in {
                        ("040000", "tree"),
                        ("100644", "blob"),
                        ("100755", "blob"),
                        ("120000", "blob"),
                        ("160000", "commit"),
                    }:
                        return False
                    # Missing and ordinary directories are equally transparent
                    # to the path. A changed blocking entry is not a sibling edit.
                    blockers.append(None if kind == "tree" else entry)
                observations[revision] = tree, cast(str | None, previous), (*paths, *blockers)
            tree, previous, paths = observations[revision]
            if revision == head and tree != expected_tree:
                return False
            if expected_paths is None:
                expected_paths = paths
            if paths != expected_paths:
                return False
            targets.discard(revision)
            if not targets:
                break
            if previous is None:
                return False
            revision = previous
        else:
            return False
    return True


def prove_repaired_initial_test_save(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    historical_revision: str,
    current_revision: str,
) -> bool:
    """Reconstruct both sides of the same outside-manifest causal guard, read only."""
    if historical_revision == current_revision:
        return False
    advanced = _proof_ancestry(repository, token, historical_revision, current_revision)
    if (
        "src/investment_strategy/scheduled_agent_application_materialization.py" not in advanced
        or advanced.intersection(file.path for file in request.files)
    ):
        return False
    decision = _qualified_implementation_decision(
        request, source, repository=repository, token=token, current_revision=current_revision
    )
    parent = decision.head_sha
    if (
        decision.disposition != "RECONCILIATION_REQUIRED"
        or parent is None
        or not _physical_test_reconciliation_scope(request, head=parent, reason=decision.reason)
    ):
        return False
    _verify_implementation_manifest_freshness(
        request,
        repository=repository,
        token=token,
        current_revision=current_revision,
        carrier_head=parent,
    )
    # Both snapshots must independently prove the same outside-only guard and
    # select an identical manifest-only projection on the accepted carrier.
    # Outside entries are not imported; their identities need not stay fixed.
    history: list[tuple[str, str, str]] = []
    historical = _reconciliation_overlay(
        request,
        repository=repository,
        token=token,
        current_revision=historical_revision,
        carrier_head=parent,
        preserve_physical_test_save=True,
        observe_default_history=lambda base, tree: history.append(
            (base, historical_revision, tree)
        ),
    )
    current = _reconciliation_overlay(
        request,
        repository=repository,
        token=token,
        current_revision=current_revision,
        carrier_head=parent,
        preserve_physical_test_save=True,
        observe_default_history=lambda base, tree: history.append((base, current_revision, tree)),
    )
    return (
        historical == current
        and not current[2]
        and _unchanged_default_manifest_history(repository, token, request, tuple(history))
    )


def _implementation_carrier_plan(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    current_head: str,
    revision: str,
    tree_sha: str,
    parents: list[str],
    message: str,
    expected_pr: Mapping[str, object] | None = None,
) -> CarrierPlan:
    if request.pr_number is None:
        raise RuntimeError("implementation carrier plan requires an exact PR")
    pr = _as_mapping(cast(object, _github_json(repository, token, f"pulls/{request.pr_number}")))
    if pr is None:
        raise RuntimeError("implementation carrier PR observation is unavailable")
    carrier_ref = f"refs/heads/{request.branch}"
    pr_identity = carrier_pr_identity(pr)
    if expected_pr is not None and pr_identity != expected_pr:
        raise RuntimeError("ordinary native integration PR identity changed before handoff")
    return make_carrier_plan(
        repository=repository,
        issue_number=source.issue_number,
        change=request.expected_change,
        action=source.action,
        authorization_revision=current_revision,
        operation="pull-request-head-update",
        target={
            "repository": repository,
            "pull_request_number": request.pr_number,
            "ref": carrier_ref,
        },
        expected={
            "ref": carrier_ref,
            "ref_sha": current_head,
            "pull_request": pr_identity,
            "commit_parents": parents,
            "commit_tree_sha": tree_sha,
            "commit_message": message,
        },
        requested={
            "ref": carrier_ref,
            "sha": revision,
            "force": False,
            "pull_request_number": request.pr_number,
            "expected_head_sha": current_head,
            "commit_parents": parents,
            "commit_tree_sha": tree_sha,
            "commit_message": message,
        },
        expected_postcondition={
            "ref": carrier_ref,
            "ref_sha": revision,
            "pull_request_number": request.pr_number,
            "pull_request_head_sha": revision,
            "state": "open",
            "merged": False,
            "commit_sha": revision,
            "commit_parents": parents,
            "commit_tree_sha": tree_sha,
            "commit_message": message,
            "base_ref": default_branch,
        },
    )


def _implementation_object_carrier_plan(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    current_head: str,
    base_tree_sha: str,
    tree_elements: list[dict[str, object]],
    parents: list[str],
    message: str,
) -> CarrierPlan:
    """Delegate Git object writes to the existing exact-head carrier actuator.

    The Actions token cannot author workflow-file trees.  This is the same
    pull-request-head-update capability, with the construction inputs fixed by
    the accepted manifest rather than an already-created commit SHA.  The
    actuator may construct only those objects and CAS this exact PR ref; the
    application independently proves the resulting Git history on continuation.
    """
    if request.pr_number is None:
        raise RuntimeError("implementation object carrier requires an exact PR")
    pr = _as_mapping(cast(object, _github_json(repository, token, f"pulls/{request.pr_number}")))
    if pr is None:
        raise RuntimeError("implementation object carrier PR observation is unavailable")
    carrier_ref = f"refs/heads/{request.branch}"
    file_preimages = [{"path": file.path, "sha": file.expected_sha} for file in request.files]
    file_postimages = [{"path": file.path, "sha": file.blob_sha} for file in request.files]
    return make_carrier_plan(
        repository=repository,
        issue_number=source.issue_number,
        change=request.expected_change,
        action=source.action,
        authorization_revision=current_revision,
        operation="pull-request-head-update",
        target={
            "repository": repository,
            "pull_request_number": request.pr_number,
            "ref": carrier_ref,
        },
        expected={
            "ref": carrier_ref,
            "ref_sha": current_head,
            "pull_request": carrier_pr_identity(pr),
            "default_branch": default_branch,
            "default_branch_sha": current_revision,
            "file_preimages": file_preimages,
        },
        requested={
            "ref": carrier_ref,
            "force": False,
            "pull_request_number": request.pr_number,
            "expected_head_sha": current_head,
            "base_tree_sha": base_tree_sha,
            "tree_elements": tree_elements,
            "commit_parents": parents,
            "commit_message": message,
        },
        expected_postcondition={
            "ref": carrier_ref,
            "pull_request_number": request.pr_number,
            "state": "open",
            "merged": False,
            "commit_parents": parents,
            "commit_message": message,
            "file_postimages": file_postimages,
        },
    )


def _import_only_implementation_overlay(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    carrier_head: str,
    current_revision: str,
    qualified_prospective_workflow_import: bool = False,
    path_evidence: tuple[frozenset[str], frozenset[str]] | None = None,
) -> tuple[str, list[dict[str, object]]]:
    default_paths, carrier_paths = (
        _divergent_path_evidence(
            repository, token, current_revision=current_revision, carrier_revision=carrier_head
        )
        if path_evidence is None
        else path_evidence
    )
    manifest_paths = {file.path for file in request.files}
    workflow_paths = frozenset(
        path for path in default_paths if path.startswith(".github/workflows/")
    )
    if (
        not default_paths
        or not default_paths.isdisjoint(carrier_paths | manifest_paths)
        or any(path.startswith(".github/workflows/") for path in manifest_paths)
        or (workflow_paths and not qualified_prospective_workflow_import)
    ):
        raise RuntimeError("implementation disjoint reconciliation is not safe")
    import_only = replace(request, files=())
    base_tree, overlay, _imports_default = _reconciliation_overlay(
        import_only,
        repository=repository,
        token=token,
        current_revision=current_revision,
        carrier_head=carrier_head,
    )
    if {item["path"] for item in overlay} != default_paths:
        raise RuntimeError("implementation disjoint reconciliation overlay is incomplete")
    if workflow_paths:
        _prove_default_owned_workflow_import(
            repository,
            token,
            parent=carrier_head,
            default=current_revision,
            paths=workflow_paths,
            overlay=overlay,
        )
    return base_tree, overlay


def _prove_default_owned_workflow_import(
    repository: str,
    token: str,
    *,
    parent: str,
    default: str,
    paths: frozenset[str],
    overlay: list[dict[str, object]],
) -> None:
    """Carry an existing unchanged-path Application workflow update from exact D."""
    path = ".github/workflows/scheduled-agent-application.yml"
    if paths != {path}:
        raise RuntimeError("forward correction workflow is not an exact default-owned import")
    compare, _commits, _paths = _proof_comparison(repository, token, default, parent)
    common = _as_mapping(compare.get("merge_base_commit"))
    fork = None if common is None else common.get("sha")
    if not isinstance(fork, str) or not _valid_sha(fork):
        raise _IncompleteGitHubObservation("forward correction workflow common ancestor missing")
    _ignored, fork_entries = _revision_tree_snapshot(repository, token, fork)
    _ignored, parent_entries = _revision_tree_snapshot(repository, token, parent)
    _ignored, default_entries = _revision_tree_snapshot(repository, token, default)
    elements = {item["path"]: item for item in overlay}
    existing = parent_entries.get(path)
    deployed = default_entries.get(path)
    if (
        existing is None
        or existing.get("type") != "blob"
        or existing.get("mode") != "100644"
        or not _valid_sha(existing.get("sha"))
        or _tree_entry_identity(existing) != _tree_entry_identity(fork_entries.get(path))
        or deployed is None
        or deployed.get("type") != "blob"
        or deployed.get("mode") != "100644"
        or not _valid_sha(deployed.get("sha"))
        or _tree_entry_identity(elements.get(path)) != _tree_entry_identity(deployed)
    ):
        raise RuntimeError("forward correction workflow is not an exact default-owned import")


@dataclass(frozen=True)
class _NativeImplementationSave:
    integration: _NativeIntegration
    authored: tuple[dict[str, object], ...]
    default_revision: str
    bound_pr: Mapping[str, object] | None = None
    marker_only: bool = False


def _ordinary_native_scope(request: MaterializationRequest, source: WorkerRequest) -> bool:
    """Narrow bootstrap for ordinary existing-file saves, not any other authority."""
    return (
        (source.role, source.action) == ("executor", _IMPLEMENTATION_ACTION)
        and request.pr_number is not None
        and request.expected_change == request.change != "unset"
        and any(not file.path.startswith("tests/") for file in request.files)
        and any(file.blob_sha != file.expected_sha for file in request.files)
        and all(
            file.expected_sha is not None
            and not file.path.startswith((".github/", "agents/", "openspec/"))
            for file in request.files
        )
    )


def _physical_marker_scope(request: MaterializationRequest, source: WorkerRequest) -> bool:
    return (
        request.pr_number is not None
        and request.expected_change == request.change != "unset"
        and _is_executor_task_bookkeeping(source, request.change, request.files)
        and request.files[0].expected_sha is not None
        and request.files[0].blob_sha != request.files[0].expected_sha
    )


def _physical_marker_entry(
    request: MaterializationRequest, repository: str, token: str, *, head: str
) -> dict[str, object]:
    """Prove the complete, exact task preimage and retain its regular file mode."""
    file = request.files[0]
    commit, _parents = _proof_commit(repository, token, head)
    _tree, entries = _revision_tree_snapshot(repository, token, head, exact_commit=commit)
    entry = entries.get(file.path)
    if (
        entry is None
        or entry["mode"] not in {"100644", "100755"}
        or entry["type"] != "blob"
        or entry["sha"] != file.expected_sha
        or file.expected_sha is None
    ):
        raise RuntimeError("physical marker save has an unsafe or stale task preimage")
    old = _read_exact_ingress_blob(repository, token, file.expected_sha)
    desired = _read_exact_ingress_blob(repository, token, file.blob_sha)
    _verify_git_blob_identity(file.expected_sha, old)
    _verify_git_blob_identity(file.blob_sha, desired)
    if not _task_marker_update_is_checkbox_only(old.decode("utf-8"), desired.decode("utf-8")):
        raise RuntimeError("physical marker save task update is not checkbox-only")
    return {"path": file.path, "mode": entry["mode"], "type": "blob", "sha": file.blob_sha}


def _native_normalization_message(change: str, *, marker_only: bool = False) -> str:
    qualifier = " for marker save" if marker_only else ""
    return f"Reconcile native default-branch ancestry for {change}{qualifier}"


def _native_integration_common(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    parent: str,
    default: str,
) -> str | None:
    if parent == default or parent != request.base_sha:
        return None
    common, default_paths, carrier_paths = _divergence_inputs(
        repository, token, current_revision=default, carrier_revision=parent
    )
    if default_paths.intersection(carrier_paths | {file.path for file in request.files}):
        return common
    return None


def _native_implementation_save(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    parent: str,
    default: str,
    marker_only: bool = False,
) -> _NativeImplementationSave | None:
    """Share native Git facts between missing-work proof, construction and readback."""
    common = _native_integration_common(
        request, repository=repository, token=token, parent=parent, default=default
    )
    if common is None:
        return None  # Preserve the existing disjoint path without a Git fetch.
    if request.message == _native_normalization_message(request.change, marker_only=marker_only):
        raise RuntimeError(
            "ordinary native integration message is reserved for its detached parent"
        )
    native = _native_clean_integration_tree(
        repository,
        token,
        carrier=parent,
        default=default,
        common=common,
        files=request.files,
        marker_only=marker_only,
    )

    for path in (
        native.carrier.keys()
        | native.default.keys()
        | native.common.keys()
        | native.normalized.keys()
    ):
        if not path.startswith((".github/", "agents/", "openspec/")):
            continue
        p = native.carrier.get(path)
        d = native.default.get(path)
        m = native.common.get(path)
        n = native.normalized.get(path)
        if (
            (p != m and d != m)
            or (n != p and (p != m or n != d))
            or (path.startswith(".github/workflows/") and n != p)
        ):
            raise RuntimeError("ordinary native integration overlaps protected content")

    authored: tuple[dict[str, object], ...] = tuple(
        {
            "path": file.path,
            "mode": native.normalized[file.path][0],
            "type": "blob",
            "sha": file.blob_sha,
        }
        for file in request.files
    )
    return _NativeImplementationSave(native, authored, default, marker_only=marker_only)


def _prove_current_normalized_marker_projection(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    revision: str,
    current_revision: str,
) -> None:
    """Read only: an already authored T is not a preimage for another write."""
    common, default_paths, carrier_paths = _divergence_inputs(
        repository, token, current_revision=current_revision, carrier_revision=revision
    )
    if default_paths.intersection(file.path for file in request.files):
        raise RuntimeError("materialization carrier overlaps requested default paths")
    native = _native_clean_integration_tree(
        repository,
        token,
        carrier=revision,
        default=current_revision,
        common=common,
        files=(),
    )
    # Keep the existing differing-overlap restriction for protected paths.
    # Unlike a new write, readback imports nothing and needs no authoring guard.
    for path in default_paths & carrier_paths:
        if path in _PROTECTED_AUTHORITY_PATHS or path.startswith(
            (".github/", "agents/", "openspec/")
        ):
            before, deployed = native.carrier.get(path), native.default.get(path)
            if (before and before[2]) != (deployed and deployed[2]):
                raise RuntimeError("materialization carrier overlaps protected default paths")
    for file in request.files:
        entry = native.carrier.get(file.path)
        if entry is None or entry[2] != file.blob_sha or native.normalized.get(file.path) != entry:
            raise RuntimeError("materialization projection changes the settled manifest")


def _prepare_native_implementation_parent(
    request: MaterializationRequest,
    save: _NativeImplementationSave,
    *,
    repository: str,
    token: str,
    current_head: str,
    current_revision: str,
    recheck: Callable[[], None],
) -> tuple[str, str]:
    """Create only exact detached Git objects; the existing Carrier owns the ref."""
    native = save.integration
    elements: list[dict[str, object]] = []
    for path in sorted(native.carrier.keys() | native.normalized.keys()):
        previous = native.carrier.get(path)
        desired = native.normalized.get(path)
        if previous == desired:
            continue
        if desired is None and previous is not None:
            elements.append({"path": path, "mode": previous[0], "type": previous[1], "sha": None})
        elif desired is not None:
            elements.append(
                {"path": path, "mode": desired[0], "type": desired[1], "sha": desired[2]}
            )

    recheck()
    for sha, contents in native.generated.items():
        created = _as_mapping(
            _github_json(
                repository,
                token,
                "git/blobs",
                method="POST",
                payload={
                    "encoding": "base64",
                    "content": base64.b64encode(contents).decode("ascii"),
                },
            )
        )
        if created is None or created.get("sha") != sha:
            raise RuntimeError("ordinary native integration generated blob was not observed")
    recheck()
    tree = create_exact_git_tree(
        lambda path, **kwargs: _github_json(repository, token, path, **kwargs),
        base_tree_sha=native.carrier_tree,
        elements=elements,
        label="ordinary native integration",
    )
    if tree != native.tree:
        raise RuntimeError("ordinary native integration normalization tree contradicts")
    recheck()
    message = _native_normalization_message(request.change, marker_only=save.marker_only)
    normalization = create_exact_git_commit(
        lambda path, **kwargs: _github_json(repository, token, path, **kwargs),
        message=message,
        tree_sha=tree,
        parents=[current_head, current_revision],
        label="ordinary native integration",
    )
    commit, parents = _proof_commit(repository, token, normalization)
    if parents != (current_head, current_revision) or commit.get("message") != message:
        raise RuntimeError("ordinary native integration normalization lineage contradicts")
    observed_tree, observed = _revision_tree_snapshot(
        repository, token, normalization, exact_commit=commit
    )
    if (
        observed_tree != native.tree
        or {
            path: _tree_entry_identity(entry)
            for path, entry in observed.items()
            if entry["type"] != "tree"
        }
        != native.normalized
    ):
        raise RuntimeError("ordinary native integration normalization readback contradicts")
    return normalization, tree


def _marker_plan_objects(
    repository: str,
    request: MaterializationRequest,
    source: WorkerRequest,
    plan: CarrierPlan,
    *,
    allow_direct: bool = False,
) -> tuple[str, str, str] | None:
    """Bind an exact marker plan to H, its qualified authored parent, and T."""
    ref = f"refs/heads/{request.branch}"
    target, parents, tree = (
        plan.requested.get("sha"),
        plan.requested.get("commit_parents"),
        plan.requested.get("commit_tree_sha"),
    )
    if (
        plan.operation != "pull-request-head-update"
        or plan.repository != repository
        or plan.issue_number != source.issue_number
        or plan.change != request.change
        or plan.action != source.action
        or plan.force
        or plan.requested.get("force") is not False
        or plan.target.get("repository") != repository
        or plan.target.get("pull_request_number") != request.pr_number
        or plan.target.get("ref") != ref
        or plan.requested.get("ref") != ref
        or plan.expected.get("ref_sha") != request.base_sha
        or plan.requested.get("expected_head_sha") != request.base_sha
        or plan.requested.get("commit_message") != request.message
        or not isinstance(target, str)
        or not _valid_sha(target)
        or target == request.base_sha
        or not isinstance(parents, list)
        or len(parents) != 1
        or not isinstance(parent := parents[0], str)
        or not _valid_sha(parent)
        or (parent == request.base_sha and not allow_direct)
        or not isinstance(tree, str)
        or not _valid_sha(tree)
        or plan.expected_postcondition.get("ref") != ref
        or plan.expected_postcondition.get("ref_sha") != target
        or plan.expected_postcondition.get("pull_request_number") != request.pr_number
        or plan.expected_postcondition.get("pull_request_head_sha") != target
        or plan.expected_postcondition.get("commit_tree_sha") != tree
    ):
        return None
    return parent, target, tree


def _proof_native_implementation_witness(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    authored: str,
    normalization: str,
    accepted_revision: str,
    marker_only: bool = False,
) -> tuple[str, str] | None:
    """Verify the specifically bound native N→T witness, not a legacy merge."""
    commit, parents = _proof_commit(repository, token, normalization)
    if commit.get("message") != _native_normalization_message(
        request.change, marker_only=marker_only
    ):
        return None
    if parents != (request.base_sha, accepted_revision):
        raise RuntimeError("ordinary native integration witness parent identities contradict")
    proof = _native_implementation_save(
        request,
        repository=repository,
        token=token,
        parent=request.base_sha,
        default=accepted_revision,
        marker_only=marker_only,
    )
    if proof is None:
        raise RuntimeError("ordinary native integration witness has no matching scope")
    tree, entries = _revision_tree_snapshot(repository, token, normalization, exact_commit=commit)
    if (
        tree != proof.integration.tree
        or {
            path: _tree_entry_identity(entry)
            for path, entry in entries.items()
            if entry["type"] != "tree"
        }
        != proof.integration.normalized
    ):
        raise RuntimeError("ordinary native integration witness has wrong normalization tree")
    authored_commit, authored_parents = _proof_commit(repository, token, authored)
    authored_tree = _as_mapping(authored_commit.get("tree"))
    if (
        authored_parents != (normalization,)
        or authored_tree is None
        or authored_tree.get("sha") != proof.integration.authored_tree
    ):
        raise RuntimeError("ordinary native integration witness has wrong authored tree")
    _proof_tree_overlay(
        repository, token, parent=normalization, revision=authored, elements=list(proof.authored)
    )
    return tree, proof.integration.authored_tree


def _prepare_import_only_implementation_parent(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    carrier_head: str,
    current_revision: str,
    recheck: Callable[[], None],
) -> tuple[str, str]:
    """Construct a detached, pure overlay; only the existing carrier may move the ref."""
    base_tree, overlay = _import_only_implementation_overlay(
        request,
        repository=repository,
        token=token,
        carrier_head=carrier_head,
        current_revision=current_revision,
    )
    import_only = replace(request, files=())
    recheck()
    tree = create_exact_git_tree(
        lambda path, **kwargs: _github_json(repository, token, path, **kwargs),
        base_tree_sha=base_tree,
        elements=overlay,
        label="implementation disjoint reconciliation",
    )
    recheck()
    message = _reconciliation_message(request.change)
    revision = create_exact_git_commit(
        lambda path, **kwargs: _github_json(repository, token, path, **kwargs),
        message=message,
        tree_sha=tree,
        parents=[carrier_head, current_revision],
        label="implementation disjoint reconciliation",
    )
    observed, parents = _proof_commit(repository, token, revision)
    observed_tree = _as_mapping(observed.get("tree"))
    if (
        parents != (carrier_head, current_revision)
        or observed.get("message") != message
        or observed_tree is None
        or observed_tree.get("sha") != tree
    ):
        raise RuntimeError("implementation disjoint reconciliation commit is not exact")
    _proof_overlay(
        import_only,
        repository=repository,
        token=token,
        parents=parents,
        revision=revision,
        current_revision=current_revision,
    )
    return revision, tree


def _materialize_implementation_target(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    settled_reconciliation_base: str | None = None,
    physical_development_save: bool = False,
    before_write: Callable[[], None] | None = None,
    native_implementation_save: _NativeImplementationSave | None = None,
    physical_marker_save: bool = False,
) -> ValidationResourceTarget:
    if source.action != _IMPLEMENTATION_ACTION or source.role != "executor":
        raise RuntimeError("implementation carrier materialization source is invalid")
    if not _implementation_manifest_capability_allowed(request, source):
        raise RuntimeError("work-product source has no required OpenSpec review gate")
    decision = _qualified_implementation_decision(
        request,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
    )
    current_head = cast(str, decision.head_sha)
    marker_entry = None
    if physical_marker_save and native_implementation_save is None:
        if not _physical_marker_scope(request, source) or request.base_sha != current_head:
            raise RuntimeError("physical marker save current carrier is stale")
        marker_entry = _physical_marker_entry(request, repository, token, head=current_head)
    elif native_implementation_save is None:
        _verify_implementation_manifest_freshness(
            request,
            repository=repository,
            token=token,
            current_revision=current_revision,
            carrier_head=current_head,
        )
    normalized_parent = None
    preserves_carrier_tree = False
    expected_pr = (
        native_implementation_save.bound_pr if native_implementation_save is not None else None
    )

    def recheck_pr() -> None:
        if expected_pr is not None:
            latest = _as_mapping(_github_json(repository, token, f"pulls/{request.pr_number}"))
            if latest is None or carrier_pr_identity(latest) != expected_pr:
                raise RuntimeError(
                    "ordinary native integration PR identity changed during construction"
                )

    if native_implementation_save is not None:
        if (
            not (
                _physical_marker_scope(request, source)
                if native_implementation_save.marker_only
                else _ordinary_native_scope(request, source)
            )
            or native_implementation_save.bound_pr is None
            or request.base_sha != current_head
            or decision.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"}
        ):
            raise RuntimeError("ordinary native integration current carrier is stale")

        def recheck_normalization() -> None:
            _fresh_implementation_write_authorization(
                request,
                source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                current_revision=current_revision,
                expected_head=current_head,
            )
            recheck_pr()

        normalized_parent, base_tree_sha = _prepare_native_implementation_parent(
            request,
            native_implementation_save,
            repository=repository,
            token=token,
            current_head=current_head,
            current_revision=current_revision,
            recheck=recheck_normalization,
        )
        tree_elements = list(native_implementation_save.authored)
        parents = [normalized_parent]
        message = request.message
    elif decision.disposition == "RECONCILIATION_REQUIRED" and current_head != current_revision:
        base_tree_sha, tree_elements, imports_default = _reconciliation_overlay(
            request,
            repository=repository,
            token=token,
            current_revision=current_revision,
            carrier_head=current_head,
            preserve_physical_test_save=physical_development_save
            and _physical_test_reconciliation_scope(
                request, head=current_head, reason=decision.reason
            ),
        )
        parents = [current_head, current_revision] if imports_default else [current_head]
        preserves_carrier_tree = not imports_default
        message = request.message
    elif (
        settled_reconciliation_base is not None
        and decision.reason == "carrier-qualified-after-disjoint-mergeable-default-advance"
        and _effective_materialization_paths(request)
        and not any(file.path.startswith(".github/workflows/") for file in request.files)
    ):
        if (
            before_write is None
            or request.base_sha != current_head
            or (settled_reconciliation_base != current_head)
        ):
            raise RuntimeError("implementation disjoint reconciliation source is stale")

        proof_check = before_write

        def recheck() -> None:
            proof_check()
            _fresh_implementation_write_authorization(
                request,
                source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                current_revision=current_revision,
                expected_head=current_head,
            )

        normalized, base_tree_sha = _prepare_import_only_implementation_parent(
            request,
            repository=repository,
            token=token,
            carrier_head=current_head,
            current_revision=current_revision,
            recheck=recheck,
        )
        # Only the requested work is authored on the import-only parent.
        # The live ref remains at current_head until the single carrier CAS.
        _normal_tree, normalized_entries = _revision_tree_snapshot(repository, token, normalized)
        tree_elements = []
        for file in request.files:
            entry = normalized_entries.get(file.path)
            if entry is not None and (
                entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}
            ):
                raise RuntimeError("implementation disjoint reconciliation file mode is unsafe")
            if (None if entry is None else entry.get("sha")) != file.expected_sha:
                raise RuntimeError("implementation disjoint reconciliation lost the preimage")
            tree_elements.append(
                {
                    "path": file.path,
                    "mode": "100644" if entry is None else entry["mode"],
                    "type": "blob",
                    "sha": file.blob_sha,
                }
            )
        normalized_parent = normalized
        parents = [normalized]
        message = request.message
    else:
        base_tree_sha, _carrier_entries = _revision_tree_snapshot(
            repository,
            token,
            current_head,
        )
        tree_elements = [
            {
                "path": file.path,
                "mode": "100644",
                "type": "blob",
                "sha": file.blob_sha,
            }
            for file in request.files
        ]
        parents = [current_head]
        message = request.message

    if marker_entry is not None:
        # An entitled disjoint save still uses the existing construction path,
        # but must not alter the task file's mode or import a reserved workflow.
        if normalized_parent is not None and marker_entry != _physical_marker_entry(
            request, repository, token, head=normalized_parent
        ):
            raise RuntimeError("physical marker save normalization changed the task entry")
        if any(
            cast(str, entry["path"]).startswith(".github/workflows/") for entry in tree_elements
        ):
            raise RuntimeError("physical marker save cannot import workflow changes")
        tree_elements = [
            marker_entry if entry["path"] == marker_entry["path"] else entry
            for entry in tree_elements
        ]

    def recheck_auth() -> None:
        if (
            normalized_parent is not None
            and native_implementation_save is None
            and before_write is not None
        ):
            before_write()
        _fresh_implementation_write_authorization(
            request,
            source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            current_revision=current_revision,
            expected_head=current_head,
            preserve_physical_test_save=preserves_carrier_tree,
        )
        recheck_pr()

    tree_sha = base_tree_sha
    if any(file.path.startswith(".github/workflows/") for file in request.files):
        # Keep the repository-owned authorization/meaning decision inside the
        # application. GitHub's scoped Actions token cannot construct a tree
        # containing workflow changes, whereas the existing replaceable carrier
        # has an already-configured GitHub connector for exact Git writes.
        recheck_auth()
        raise CarrierRequired(
            _implementation_object_carrier_plan(
                request,
                source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                current_revision=current_revision,
                current_head=current_head,
                base_tree_sha=base_tree_sha,
                tree_elements=tree_elements,
                parents=parents,
                message=message,
            )
        )
    if tree_elements:
        recheck_auth()
        tree_sha = create_exact_git_tree(
            lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
            base_tree_sha=base_tree_sha,
            elements=tree_elements,
            label="implementation materialization",
        )

    if (
        native_implementation_save is not None
        and tree_sha != native_implementation_save.integration.authored_tree
    ):
        raise RuntimeError("ordinary native integration authored tree contradicts")
    recheck_auth()
    revision = create_exact_git_commit(
        lambda api_path, **kwargs: _github_json(repository, token, api_path, **kwargs),
        message=message,
        tree_sha=tree_sha,
        parents=parents,
        label="implementation materialization",
    )

    observed = _as_mapping(cast(object, _github_json(repository, token, f"git/commits/{revision}")))
    observed_tree = None if observed is None else _as_mapping(observed.get("tree"))
    raw_parents = None if observed is None else observed.get("parents")
    observed_parents: list[str] = []
    if isinstance(raw_parents, list):
        for raw_parent in raw_parents:
            parent = _as_mapping(raw_parent)
            parent_sha = None if parent is None else parent.get("sha")
            if not _valid_sha(parent_sha):
                raise RuntimeError("implementation materialization commit parent is incomplete")
            observed_parents.append(cast(str, parent_sha))
    if (
        observed is None
        or observed.get("sha") != revision
        or observed.get("message") != message
        or observed_tree is None
        or observed_tree.get("sha") != tree_sha
        or observed_parents != parents
        or not _manifest_is_current(
            request,
            repository=repository,
            token=token,
            revision=revision,
        )
    ):
        raise RuntimeError("implementation materialization commit postcondition was not observed")
    if normalized_parent is not None:
        _proof_tree_overlay(
            repository, token, parent=normalized_parent, revision=revision, elements=tree_elements
        )
        recheck_auth()
    elif preserves_carrier_tree or physical_marker_save:
        _proof_tree_overlay(
            repository, token, parent=current_head, revision=revision, elements=tree_elements
        )
        recheck_auth()
    if _ref_head_sha(repository, token, request.branch) != current_head:
        raise RuntimeError("implementation carrier moved before carrier handoff")
    if _ref_head_sha(repository, token, default_branch) != current_revision:
        raise RuntimeError("implementation default branch moved before carrier handoff")

    raise CarrierRequired(
        _implementation_carrier_plan(
            request,
            source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            current_revision=current_revision,
            current_head=current_head,
            revision=revision,
            tree_sha=tree_sha,
            parents=parents,
            message=message,
            expected_pr=expected_pr,
        )
    )


def _existing_target(
    request: MaterializationRequest,
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    default_branch: str,
    authorization_revision: str,
    allow_pending_continuation: bool = False,
    before_write: Callable[[], None] | None = None,
    settled_reconciliation_base: str | None = None,
    physical_development_save: bool = False,
    native_implementation_save: _NativeImplementationSave | None = None,
    physical_marker_save: bool = False,
) -> ValidationResourceTarget:
    if request.pr_number is None:
        raise RuntimeError("existing Change materialization requires an exact PR")
    if source.role == "executor" and source.action == _IMPLEMENTATION_ACTION:
        return _materialize_implementation_target(
            request,
            source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            current_revision=authorization_revision,
            before_write=before_write,
            settled_reconciliation_base=settled_reconciliation_base,
            physical_development_save=physical_development_save,
            native_implementation_save=native_implementation_save,
            physical_marker_save=physical_marker_save,
        )
    plan = WorkProductPlan(
        True,
        source=source,
        pr_number=request.pr_number,
        expected_change=request.expected_change,
        manifest=WorkProductManifest(
            branch=request.branch,
            base_sha=request.base_sha,
            message=request.message,
            files=request.files,
        ),
    )
    if request.files:
        target = _construct_work_product(
            plan,
            repository=repository,
            token=token,
            default_branch=default_branch,
            authorization_revision=authorization_revision,
            allow_pending_continuation=allow_pending_continuation,
            before_write=before_write,
        )
    else:
        target = resolve_validation_resource_target(
            ValidationResourcePlan(
                True,
                source=source,
                pr_number=request.pr_number,
                expected_change=request.expected_change,
            ),
            repository=repository,
            token=token,
            default_branch=default_branch,
            allow_pending_continuation=allow_pending_continuation,
        )
    return ValidationResourceTarget(
        repository=target.repository,
        revision=target.revision,
        correlation=f"effect-request-{request.issue_number}",
        pr_number=target.pr_number,
        change=target.change,
        validation_required=materialization_requires_validation(request, source),
        branch=target.branch,
    )


def _construct_materialization(
    request: MaterializationRequest | Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    promote_change: bool = False,
    validated_revision: str | None = None,
    allow_pending_continuation: bool = False,
    before_write: Callable[[], None] | None = None,
    settled_reconciliation_base: str | None = None,
    physical_development_save: bool = False,
    native_implementation_save: _NativeImplementationSave | None = None,
    physical_marker_save: bool = False,
) -> ValidationResourceTarget:
    """Freshly authorize and apply one generic carrier/materialization effect."""

    if isinstance(request, Mapping):
        request = parse_materialization_payload(request, source)
    if not materialization_message_is_safe(
        request.message,
        repository=repository,
        issue_number=source.issue_number,
    ):
        raise RuntimeError("application materialization commit message is not non-closing")
    if (
        not allow_pending_continuation and _current_authorized_request(repository, token) != source
    ) or (
        allow_pending_continuation
        and not _pending_source_is_current(
            repository,
            token,
            source,
            request.expected_change,
        )
    ):
        raise RuntimeError("application materialization source dispatch is stale")
    if _current_default_branch(repository, token) != default_branch:
        raise RuntimeError("application materialization default branch changed")
    if _ref_head_sha(repository, token, default_branch) != current_revision:
        raise RuntimeError("application materialization default-branch revision is stale")

    issue = _as_mapping(
        cast(object, _github_json(repository, token, f"issues/{source.issue_number}"))
    )
    if (
        issue is None
        or issue.get("state") != "open"
        or _change_from_issue(issue) != request.expected_change
    ):
        raise RuntimeError("application materialization Issue/Change identity changed")

    if request.expected_change == "unset":
        if request.base_sha != current_revision:
            if not allow_pending_continuation:
                raise RuntimeError("application materialization first-carrier base is stale")
            revision, pr_number = _pending_new_carrier(
                request,
                source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                current_revision=current_revision,
                before_write=before_write,
            )
        else:
            revision, pr_number = _ensure_new_carrier(
                request,
                source,
                repository=repository,
                token=token,
                default_branch=default_branch,
                authorization_revision=current_revision,
                before_write=before_write,
            )
        target = _target(
            request,
            repository=repository,
            revision=revision,
            pr_number=pr_number,
            validation_required=True,
        )
        if promote_change:
            if validated_revision != target.revision:
                raise RuntimeError("application materialization validation revision is stale")
            _persist_change(request, repository=repository, token=token)
        return target

    if request.pr_number is None:
        if request.base_sha != current_revision:
            if not allow_pending_continuation:
                raise RuntimeError("supersession branch must start at fresh default revision")
            # The accepted first commit may already exist when a PR actuator
            # was interrupted. Do not author a second commit from the stale
            # base: only finish the missing PR for the proven existing ref.
            advance = _proof_ancestry(repository, token, request.base_sha, current_revision)
            if advance.intersection(file.path for file in request.files):
                raise RuntimeError("supersession pending branch overlaps default advance")
            if not qualify_supersession_branch(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                change=request.change,
                branch=request.branch,
                current_revision=current_revision,
            ):
                raise RuntimeError("supersession pending branch lost formal retirement")
            orphan_revision = _branch_head(repository, token, request.branch)
            if orphan_revision is None:
                raise RuntimeError("supersession pending branch is absent after default advance")
            _verify_revision(repository, token, request, orphan_revision)
            if _matching_prs(repository, token, request.branch):
                raise RuntimeError("supersession pending branch already has a PR")
            raise CarrierRequired(
                _new_carrier_pr_plan(
                    request,
                    source,
                    repository=repository,
                    default_branch=default_branch,
                    authorization_revision=current_revision,
                    revision=orphan_revision,
                )
            )
        revision, pr_number = _ensure_new_carrier(
            request,
            source,
            repository=repository,
            token=token,
            default_branch=default_branch,
            authorization_revision=current_revision,
            supersession=True,
            before_write=before_write,
        )
        return _target(
            request,
            repository=repository,
            revision=revision,
            pr_number=pr_number,
            validation_required=True,
        )

    return _existing_target(
        request,
        source,
        repository=repository,
        token=token,
        default_branch=default_branch,
        authorization_revision=current_revision,
        allow_pending_continuation=allow_pending_continuation,
        before_write=before_write,
        settled_reconciliation_base=settled_reconciliation_base,
        physical_development_save=physical_development_save,
        native_implementation_save=native_implementation_save,
        physical_marker_save=physical_marker_save,
    )


def apply_materialization(
    payload: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    accepted_authorization_revision: str | None = None,
    promote_change: bool = False,
    validated_revision: str | None = None,
    allow_pending_continuation: bool = False,
    accepted_intent: bool = False,
    physical_marker_save: bool = False,
    expected_marker_normalization: NativeMarkerNormalization | None = None,
    settled_reconciliation_base: str | None = None,
    physical_development_save: bool = False,
) -> ValidationResourceTarget:
    """Only proven missing work reaches the constructor; fresh proof owns its result.

    ``physical_marker_save`` is caller policy from the typed, qualified physical
    intent, not a field of the Manifest or an approval issued here. If Phase A
    qualified a native marker projection, the live proof cannot fall back to
    disjoint construction.
    """
    if expected_marker_normalization is not None and not physical_marker_save:
        raise RuntimeError("native marker normalization has no physical marker scope")
    if physical_marker_save and (not accepted_intent or accepted_authorization_revision is None):
        raise RuntimeError("physical marker construction requires its original acceptance")
    proof = prove_materialization(
        payload,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=accepted_authorization_revision,
        allow_pending_continuation=allow_pending_continuation,
        accepted_intent=accepted_intent,
        physical_marker_save=physical_marker_save,
    )
    if proof.disposition in {"CONTRADICTORY", "UNKNOWN"}:
        raise RuntimeError(proof.reason)

    def check_marker_binding(observation: MaterializationProof) -> None:
        if expected_marker_normalization is None:
            if observation.marker_normalization is not None:
                raise RuntimeError("qualified native marker normalization is required")
            return
        if observation.disposition == "COMPLETE" and observation.witness is not None:
            revisions = observation.witness.revisions
            if (
                revisions.authored_parent is not None
                and revisions.mutation_preimage == expected_marker_normalization.carrier_revision
                and revisions.accepted_authorization
                == expected_marker_normalization.default_revision
            ):
                # COMPLETE independently proved the native / authored trees.
                # Bind the exact N from that readback to Phase A's projection.
                normalization, _parents = _proof_commit(
                    repository, token, revisions.authored_parent
                )
                tree = _as_mapping(normalization["tree"])
                if tree is not None and tree["sha"] == expected_marker_normalization.tree:
                    return
        if observation.marker_normalization != expected_marker_normalization:
            raise RuntimeError("qualified native marker normalization changed")

    def before_write() -> None:
        fresh = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=accepted_authorization_revision,
            allow_pending_continuation=allow_pending_continuation,
            accepted_intent=accepted_intent,
            physical_marker_save=physical_marker_save,
        )
        if fresh.disposition != "INCOMPLETE":
            raise RuntimeError(fresh.reason or "materialization no longer requires mutation")
        check_marker_binding(fresh)

    if proof.disposition == "INCOMPLETE":
        check_marker_binding(proof)
        request = proof.application_request or parse_materialization_payload(payload, source)
        _construct_materialization(
            request,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            promote_change=False,
            validated_revision=validated_revision,
            allow_pending_continuation=allow_pending_continuation,
            before_write=before_write,
            settled_reconciliation_base=settled_reconciliation_base,
            physical_development_save=physical_development_save,
            native_implementation_save=proof.native_implementation_save,
            physical_marker_save=physical_marker_save,
        )
        # A successful API/constructor result is never completion authority.
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=accepted_authorization_revision,
            allow_pending_continuation=allow_pending_continuation,
            accepted_intent=accepted_intent,
            physical_marker_save=physical_marker_save,
        )
    if proof.disposition != "COMPLETE" or proof.target is None:
        raise RuntimeError(
            proof.reason or "materialization constructor postcondition is incomplete"
        )
    check_marker_binding(proof)
    request = proof.application_request or parse_materialization_payload(payload, source)
    if promote_change and request.expected_change == "unset":
        # Promotion is a separate validated Issue consequence, not replay of
        # the completed tree/ref/PR. The bridge owns atomic formal activation.
        if validated_revision != proof.target.revision:
            raise RuntimeError("application materialization validation revision is stale")
        _persist_change(request, repository=repository, token=token)
    return proof.target


def _proof_comparison(
    repository: str,
    token: str,
    base_revision: str,
    revision: str,
) -> tuple[Mapping[str, object], tuple[str, ...], frozenset[str]]:
    """Read a complete graph/path observation; missing evidence never means missing work."""
    comparison = _as_mapping(
        _github_json(repository, token, f"compare/{base_revision}...{revision}")
    )
    base = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    raw_commits = None if comparison is None else comparison.get("commits")
    raw_files = None if comparison is None else comparison.get("files")
    ahead = None if comparison is None else comparison.get("ahead_by")
    behind = None if comparison is None else comparison.get("behind_by")

    # The unpaginated GitHub compare response has a 250-commit cap.  Its
    # graph metadata and first-page file diff may still be complete; reconstruct
    # the exact ordered commit sequence rather than treating a known transport
    # page boundary as a permanently unknowable graph.
    if (
        comparison is not None
        and isinstance(ahead, int)
        and not isinstance(ahead, bool)
        and ahead > 250
        and isinstance(raw_commits, list)
        and len(raw_commits) == 250
        and isinstance(raw_files, list)
    ):
        paged_commits: list[object] = []
        for page_number in range(1, (ahead + 99) // 100 + 1):
            page = _as_mapping(
                _github_json(
                    repository,
                    token,
                    f"compare/{base_revision}...{revision}?per_page=100&page={page_number}",
                )
            )
            page_base = None if page is None else _as_mapping(page.get("base_commit"))
            page_fork = None if page is None else _as_mapping(page.get("merge_base_commit"))
            page_items = None if page is None else page.get("commits")
            page_size = min(100, ahead - (page_number - 1) * 100)
            if (
                page is None
                or page_base is None
                or page_base.get("sha") != base_revision
                or page_fork is None
                or merge_base is None
                or page_fork.get("sha") != merge_base.get("sha")
                or page.get("status") != comparison.get("status")
                or page.get("ahead_by") != ahead
                or page.get("behind_by") != behind
                or page.get("total_commits") != ahead
                or page.get("too_large") is True
                or not isinstance(page_items, list)
                or len(page_items) != page_size
                or (page_number == 1 and page.get("files") != raw_files)
            ):
                raise _IncompleteGitHubObservation("materialization paginated graph is incomplete")
            paged_commits.extend(page_items)
        # GitHub's unpaginated compare returns the MOST RECENT 250 commits.
        # Check its suffix against complete chronological pages (confirmed
        # against a real 307-commit GitHub comparison); never assume a prefix.
        if [
            None if (item := _as_mapping(raw)) is None else item.get("sha")
            for raw in paged_commits[-250:]
        ] != [
            None if (item := _as_mapping(raw)) is None else item.get("sha") for raw in raw_commits
        ]:
            raise _IncompleteGitHubObservation(
                "materialization paginated graph contradicts original commit suffix"
            )
        raw_commits = paged_commits

    if (
        comparison is None
        or base is None
        or base.get("sha") != base_revision
        or merge_base is None
        or not _valid_sha(merge_base.get("sha"))
        or comparison.get("too_large") is True
        or not isinstance(ahead, int)
        or isinstance(ahead, bool)
        or ahead < 0
        or not isinstance(behind, int)
        or isinstance(behind, bool)
        or behind < 0
        or not isinstance(raw_commits, list)
        or len(raw_commits) != ahead
        or comparison.get("total_commits") != ahead
        or not isinstance(raw_files, list)
        or len(raw_files) >= 300
    ):
        raise _IncompleteGitHubObservation("materialization graph observation is incomplete")
    expected_status = (
        "diverged"
        if ahead and behind
        else "ahead"
        if ahead
        else "behind"
        if behind
        else "identical"
    )
    if comparison.get("status") not in {"diverged", "ahead", "behind", "identical"}:
        raise _IncompleteGitHubObservation("materialization graph status is incomplete")
    if comparison.get("status") != expected_status:
        raise RuntimeError("materialization graph observations contradict")
    commits: list[str] = []
    for raw in raw_commits:
        commit = _as_mapping(raw)
        sha = None if commit is None else commit.get("sha")
        if not _valid_sha(sha) or sha in commits:
            raise _IncompleteGitHubObservation(
                "materialization graph commit enumeration is incomplete"
            )
        commits.append(cast(str, sha))
    if commits and commits[-1] != revision:
        raise RuntimeError("materialization graph terminal revision contradicts target")
    if not ahead and not behind and base_revision != revision:
        raise RuntimeError("materialization identical graph revisions contradict")
    try:
        paths = _comparison_paths_from_file_entries(
            raw_files, malformed_error="materialization graph paths are incomplete"
        )
    except RuntimeError as error:
        if str(error) != "materialization graph paths are incomplete":
            raise
        raise _IncompleteGitHubObservation(str(error)) from error
    return comparison, tuple(commits), frozenset(paths)


def _proof_ancestry(repository: str, token: str, ancestor: str, revision: str) -> frozenset[str]:
    """Prove ancestry and changed paths without enumerating every intervening commit.

    GitHub compare reports the graph relation and the complete diff separately
    from its capped commit list.  A merged carrier may be hundreds of commits
    behind current main; that cap cannot invalidate an otherwise complete
    ancestry/path observation.  Witness proof still uses _proof_comparison and
    requires the entire commit enumeration.
    """
    comparison = _as_mapping(_github_json(repository, token, f"compare/{ancestor}...{revision}"))
    base = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    merge_base = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    ahead = None if comparison is None else comparison.get("ahead_by")
    behind = None if comparison is None else comparison.get("behind_by")
    raw_files = None if comparison is None else comparison.get("files")
    if (
        comparison is None
        or base is None
        or base.get("sha") != ancestor
        or merge_base is None
        or not _valid_sha(merge_base.get("sha"))
        or comparison.get("too_large") is True
        or not isinstance(ahead, int)
        or isinstance(ahead, bool)
        or ahead < 0
        or not isinstance(behind, int)
        or isinstance(behind, bool)
        or behind < 0
        or comparison.get("total_commits") != ahead
        or not isinstance(raw_files, list)
        or len(raw_files) >= 300
        or comparison.get("status") not in {"ahead", "identical", "behind", "diverged"}
    ):
        raise _IncompleteGitHubObservation("materialization ancestry observation is incomplete")
    if behind != 0 or merge_base.get("sha") != ancestor:
        raise RuntimeError("materialization required ancestry is broken")
    if comparison.get("status") != ("ahead" if ahead else "identical"):
        raise RuntimeError("materialization ancestry observations contradict")
    if not ahead and ancestor != revision:
        raise RuntimeError("materialization identical graph revisions contradict")
    try:
        paths = _comparison_paths_from_file_entries(
            raw_files, malformed_error="materialization graph paths are incomplete"
        )
    except RuntimeError as error:
        if str(error) != "materialization graph paths are incomplete":
            raise
        raise _IncompleteGitHubObservation(str(error)) from error
    return frozenset(paths)


def _divergence_inputs(
    repository: str,
    token: str,
    *,
    current_revision: str,
    carrier_revision: str,
) -> tuple[str, frozenset[str], frozenset[str]]:
    """Qualify merge-base and both exact path diffs without a capped commit list."""
    comparison = _as_mapping(
        _github_json(repository, token, f"compare/{current_revision}...{carrier_revision}")
    )
    base = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    fork = None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
    ahead = None if comparison is None else comparison.get("ahead_by")
    behind = None if comparison is None else comparison.get("behind_by")
    files = None if comparison is None else comparison.get("files")
    if (
        comparison is None
        or base is None
        or base.get("sha") != current_revision
        or fork is None
        or not _valid_sha(fork.get("sha"))
        or comparison.get("too_large") is True
        or not isinstance(ahead, int)
        or isinstance(ahead, bool)
        or ahead < 0
        or not isinstance(behind, int)
        or isinstance(behind, bool)
        or behind < 0
        or comparison.get("total_commits") != ahead
        or not isinstance(files, list)
        or len(files) >= 300
    ):
        raise _IncompleteGitHubObservation("materialization divergent path evidence is incomplete")
    status = (
        "diverged"
        if ahead and behind
        else "ahead"
        if ahead
        else "behind"
        if behind
        else "identical"
    )
    if comparison.get("status") != status:
        raise RuntimeError("materialization divergent graph observations contradict")
    common = cast(str, fork["sha"])
    default_paths = _proof_ancestry(repository, token, common, current_revision)
    carrier_paths = _proof_ancestry(repository, token, common, carrier_revision)
    return common, default_paths, carrier_paths


def _divergent_path_evidence(
    repository: str,
    token: str,
    *,
    current_revision: str,
    carrier_revision: str,
) -> tuple[frozenset[str], frozenset[str]]:
    _, default_paths, carrier_paths = _divergence_inputs(
        repository,
        token,
        current_revision=current_revision,
        carrier_revision=carrier_revision,
    )
    return default_paths, carrier_paths


def _requested_path_default_overlap(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    carrier_revision: str,
) -> bool:
    """Check the accepted path set, not whole-branch integration conflicts."""
    default_paths, _carrier_paths = _divergent_path_evidence(
        repository, token, current_revision=current_revision, carrier_revision=carrier_revision
    )
    return bool(default_paths.intersection(file.path for file in request.files))


def _proof_commit(
    repository: str, token: str, revision: str
) -> tuple[Mapping[str, object], tuple[str, ...]]:
    commit = _as_mapping(_github_json(repository, token, f"git/commits/{revision}"))
    tree = None if commit is None else _as_mapping(commit.get("tree"))
    raw_parents = None if commit is None else commit.get("parents")
    if (
        commit is None
        or commit.get("sha") != revision
        or tree is None
        or not _valid_sha(tree.get("sha"))
        or not isinstance(raw_parents, list)
        or not raw_parents
        or not isinstance(commit.get("message"), str)
    ):
        raise _IncompleteGitHubObservation("materialization commit observation is incomplete")
    parents: list[str] = []
    for raw in raw_parents:
        parent = _as_mapping(raw)
        sha = None if parent is None else parent.get("sha")
        if not _valid_sha(sha) or sha in parents:
            raise _IncompleteGitHubObservation(
                "materialization commit parent observation is incomplete"
            )
        parents.append(cast(str, sha))
    return commit, tuple(parents)


def _proof_overlay(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    parents: tuple[str, ...],
    revision: str,
    current_revision: str,
    preserve_carrier_content: bool = False,
) -> None:
    """Verify application construction without replaying a historical accepted blob."""
    if len(parents) != 2:
        raise RuntimeError("materialization reconciliation parent identity contradicts")
    _proof_ancestry(repository, token, parents[1], current_revision)
    comparison, _commits, _paths = _proof_comparison(repository, token, parents[1], parents[0])
    merge_base = cast(Mapping[str, object], comparison["merge_base_commit"])
    _proof_ancestry(repository, token, cast(str, merge_base["sha"]), parents[0])
    _proof_ancestry(repository, token, cast(str, merge_base["sha"]), parents[1])
    overlay_request = request
    if preserve_carrier_content:
        current_files: list[WorkProductFile] = []
        for file in request.files:
            sha = _content_sha_at(repository, token, path=file.path, revision=parents[0])
            if sha is None:
                raise RuntimeError("materialization descendant removes an accepted Change path")
            current_files.append(WorkProductFile(file.path, sha, file.expected_sha))
        overlay_request = MaterializationRequest(
            request.issue_number,
            request.expected_change,
            request.change,
            request.branch,
            request.base_sha,
            request.message,
            tuple(current_files),
            request.pr_number,
        )
    _tree, elements, _imports_default = _reconciliation_overlay(
        overlay_request,
        repository=repository,
        token=token,
        current_revision=parents[1],
        carrier_head=parents[0],
    )
    _proof_tree_overlay(repository, token, parent=parents[0], revision=revision, elements=elements)


def _proof_tree_overlay(
    repository: str,
    token: str,
    *,
    parent: str,
    revision: str,
    elements: list[dict[str, object]],
) -> None:
    _old_tree, expected = _revision_tree_snapshot(repository, token, parent)
    expected = {path: entry for path, entry in expected.items() if entry.get("type") != "tree"}
    for element in elements:
        path = cast(str, element["path"])
        if element["sha"] is None:
            expected.pop(path, None)
        else:
            expected[path] = element
    _actual_tree, actual = _revision_tree_snapshot(repository, token, revision)
    actual = {path: entry for path, entry in actual.items() if entry.get("type") != "tree"}
    if expected.keys() != actual.keys() or any(
        _tree_entry_identity(expected[path]) != _tree_entry_identity(actual[path])
        for path in expected
    ):
        raise RuntimeError("materialization reconciliation overwrites unrelated content")


def _effective_materialization_paths(request: MaterializationRequest) -> frozenset[str]:
    """Paths that the accepted manifest actually requires Git to change.

    An entry whose desired blob already equals its proven preimage remains
    part of the immutable content contract, but it cannot appear in a Git diff.
    """

    return frozenset(file.path for file in request.files if file.blob_sha != file.expected_sha)


def _proof_witness(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    revision: str,
    current_revision: str,
    native_authorization_revision: str | None = None,
    native_witness: Callable[[str, tuple[str, str]], None] | None = None,
    physical_marker_save: bool = False,
) -> str | None:
    """Find accepted content in the complete carrier graph, never in a local API result."""
    comparison, commits, _paths = _proof_comparison(repository, token, request.base_sha, revision)
    if comparison.get("behind_by") != 0:
        return None
    desired_paths = frozenset(file.path for file in request.files)
    witness: str | None = None
    if (
        request.files
        and all(file.blob_sha == file.expected_sha for file in request.files)
        and _manifest_is_current(
            request, repository=repository, token=token, revision=request.base_sha
        )
    ):
        witness = request.base_sha
    for sha in commits:
        commit, parents = _proof_commit(repository, token, sha)
        if witness is None:
            # Snapshot equality alone does not prove the accepted mutation. Its exact
            # message, write parent, changed paths, and desired objects must agree.
            if commit.get("message") != request.message:
                continue
            if (
                native_authorization_revision is not None
                and len(parents) == 1
                and parents[0] != request.base_sha
                and (
                    tree_pair := _proof_native_implementation_witness(
                        request,
                        repository=repository,
                        token=token,
                        authored=sha,
                        normalization=parents[0],
                        accepted_revision=native_authorization_revision,
                        marker_only=physical_marker_save,
                    )
                )
            ):
                if native_witness is not None:
                    native_witness(parents[0], tree_pair)
                witness = sha
                continue
            if physical_marker_save:
                if native_authorization_revision is None:
                    raise RuntimeError("physical marker witness has no accepted default")
                if (
                    _native_integration_common(
                        request,
                        repository=repository,
                        token=token,
                        parent=request.base_sha,
                        default=native_authorization_revision,
                    )
                    is not None
                ):
                    raise RuntimeError(
                        "physical marker witness lacks required native normalization"
                    )
                if len(parents) == 1 and parents[0] != request.base_sha:
                    # A legacy disjoint constructor has a separate, exact
                    # import-only witness. Never classify arbitrary parent
                    # history or an ordinary normalization as this marker save.
                    detached, detached_parents = _proof_commit(repository, token, parents[0])
                    if detached_parents != (
                        request.base_sha,
                        native_authorization_revision,
                    ) or detached.get("message") != _reconciliation_message(request.change):
                        raise RuntimeError("physical marker witness has an unexpected write parent")
                    _tree, imports = _import_only_implementation_overlay(
                        request,
                        repository=repository,
                        token=token,
                        carrier_head=request.base_sha,
                        current_revision=native_authorization_revision,
                    )
                    _proof_tree_overlay(
                        repository,
                        token,
                        parent=request.base_sha,
                        revision=parents[0],
                        elements=imports,
                    )
                elif len(parents) > 1 and parents != (
                    request.base_sha,
                    native_authorization_revision,
                ):
                    raise RuntimeError("physical marker witness has unexpected write parents")
            if (
                not physical_marker_save
                and len(parents) == 1
                and parents[0] != request.base_sha
                and len(request.files) == 1
                and request.files[0].path == f"openspec/changes/{request.change}/tasks.md"
            ):
                parent_commit, _parent_parents = _proof_commit(repository, token, parents[0])
                if parent_commit.get("message") == _native_normalization_message(
                    request.change, marker_only=True
                ):
                    raise RuntimeError("native marker witness has no physical marker scope")
            if parents[0] != request.base_sha:
                parent_relation, _commits, parent_paths = _proof_comparison(
                    repository, token, request.base_sha, parents[0]
                )
                if parent_relation.get("behind_by") == 0:
                    if parent_paths.intersection(desired_paths):
                        raise RuntimeError(
                            "materialization write parent overlaps accepted preimage"
                        )
                elif len(parents) != 2:
                    continue
                else:
                    _proof_ancestry(repository, token, request.base_sha, parents[1])
            for file in request.files:
                if (
                    _content_sha_at(repository, token, path=file.path, revision=parents[0])
                    != file.expected_sha
                ):
                    raise RuntimeError("materialization write parent has stale content")
            if not _manifest_is_current(request, repository=repository, token=token, revision=sha):
                raise RuntimeError("materialization accepted commit has wrong desired blobs")
            if physical_marker_save:
                entry = _physical_marker_entry(request, repository, token, head=request.base_sha)
                if parents[0] != request.base_sha and entry != _physical_marker_entry(
                    request, repository, token, head=parents[0]
                ):
                    raise RuntimeError("physical marker witness changed task preimage mode")
                _tree, entries = _revision_tree_snapshot(
                    repository, token, sha, exact_commit=commit
                )
                if _tree_entry_identity(entries.get(cast(str, entry["path"]))) != (
                    _tree_entry_identity(entry)
                ):
                    raise RuntimeError("physical marker witness changed task postimage mode")
                if len(parents) == 1:
                    _proof_tree_overlay(
                        repository, token, parent=parents[0], revision=sha, elements=[entry]
                    )
                else:
                    delta = _proof_ancestry(repository, token, parents[0], sha)
                    if any(path.startswith(".github/workflows/") for path in delta):
                        raise RuntimeError("physical marker witness imports workflow changes")
            if len(parents) == 1:
                delta = _proof_ancestry(repository, token, parents[0], sha)
                if delta != _effective_materialization_paths(request):
                    raise RuntimeError("materialization accepted mutation changes unrelated paths")
            else:
                _proof_overlay(
                    request,
                    repository=repository,
                    token=token,
                    parents=parents,
                    revision=sha,
                    current_revision=current_revision,
                )
            witness = sha
    if witness is not None:
        _proof_ancestry(repository, token, witness, revision)
    return witness


def prove_materialization(
    payload: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    accepted_authorization_revision: str | None = None,
    allow_pending_continuation: bool = False,
    accepted_successor_routing: tuple[str, str] | None = None,
    accepted_intent: bool = False,
    committed_formal_result: bool = False,
    physical_marker_save: bool = False,
    settled_marker_readback: bool = False,
    original_development_witness: bool = False,
    allow_inactive_readback: bool = False,
    marker_producer_plan: CarrierPlan | None = None,
    superseded_marker_plan: CarrierPlan | None = None,
) -> MaterializationProof:
    """The sole read-only owner of materialized durable consequence completion.

    Carrier qualification supplies identity, topology supplies graph/witness
    facts. Neither can independently manufacture a positive completion result.
    Only fully observed missing work returns INCOMPLETE; read failures and
    unreadable authoritative sources return UNKNOWN, distinct from proven conflicts.
    A physical-marker opt-in must come from the qualified typed intent, including
    when reconstructing an already accepted effect. The Binder may read an
    attributed non-marker physical Original at its immutable W, with separate
    live carrier observation. This does not qualify post-W work or authorize
    any effect.
    """
    try:
        if committed_formal_result and (
            source.action != _IMPLEMENTATION_ACTION
            or not accepted_intent
            or accepted_successor_routing is None
        ):
            raise RuntimeError("materialization committed result is not source-qualified")
        request = parse_materialization_payload(payload, source)
        allow_inactive_readback = allow_inactive_readback and request.pr_number is not None
        if allow_inactive_readback and (
            not accepted_intent
            or accepted_authorization_revision is None
            or committed_formal_result
            or accepted_successor_routing is not None
            or superseded_marker_plan is not None
        ):
            raise RuntimeError("materialization readback needs original exact accepted scope")
        if original_development_witness and (
            (source.role, source.action) != ("executor", _IMPLEMENTATION_ACTION)
            or not accepted_intent
            or accepted_authorization_revision is None
            or request.pr_number is None
            or request.change != request.expected_change
            or request.change == "unset"
            or not request.files
            or any(file.path.startswith("openspec/") for file in request.files)
            or physical_marker_save
            or committed_formal_result
            or accepted_successor_routing is not None
        ):
            raise RuntimeError("original development witness has no qualified physical scope")
        if settled_marker_readback and (
            not physical_marker_save
            or not accepted_intent
            or accepted_authorization_revision is None
        ):
            raise RuntimeError("settled marker readback has no exact accepted scope")
        if physical_marker_save and (
            not _physical_marker_scope(request, source) or committed_formal_result
        ):
            raise RuntimeError("physical marker save has no exact marker-only scope")
        if (
            source.role == "executor"
            and source.action == _IMPLEMENTATION_ACTION
            and not (_implementation_manifest_capability_allowed(request, source))
        ):
            raise RuntimeError("work-product source has no required OpenSpec review gate")
        accepted_revision = accepted_authorization_revision or current_revision
        marker_basis = accepted_revision
        observed_marker = None
        marker_plan = marker_producer_plan or superseded_marker_plan
        if marker_plan is not None:
            observed_marker = _marker_plan_objects(repository, request, source, marker_plan)
            if (
                observed_marker is None
                or not physical_marker_save
                or not accepted_intent
                or accepted_authorization_revision is None
                or (marker_producer_plan is not None and superseded_marker_plan is not None)
                or (marker_plan.authorization_revision == accepted_revision)
                != (superseded_marker_plan is not None)
                or (superseded_marker_plan is not None and accepted_revision == current_revision)
            ):
                raise RuntimeError("accepted marker plan is not source-qualified")
            if marker_producer_plan is not None:
                marker_basis = marker_plan.authorization_revision
                _proof_ancestry(repository, token, accepted_revision, marker_basis)
                _proof_ancestry(repository, token, marker_basis, current_revision)
        if not all(
            _valid_sha(value)
            for value in (
                accepted_revision,
                request.base_sha,
                current_revision,
            )
        ):
            raise RuntimeError("materialization revision identities are incomplete")
        if not materialization_message_is_safe(
            request.message, repository=repository, issue_number=source.issue_number
        ):
            raise RuntimeError("materialization accepted message is closing")
        if _current_default_branch(repository, token) != default_branch:
            raise RuntimeError("materialization default branch identity changed")
        if _ref_head_sha(repository, token, default_branch) != current_revision:
            raise RuntimeError("materialization current default revision changed")
        issue = _read_source_issue(repository, token, source.issue_number, read=_github_json)
        if issue["number"] != source.issue_number or issue["state"] != "open":
            raise RuntimeError("materialization source Issue identity changed")
        if not isinstance(issue.get("body"), str):
            raise _IncompleteGitHubObservation("materialization source Issue body is incomplete")
        actual_change = _change_from_issue(issue)
        legal_changes = {request.expected_change}
        if request.expected_change == "unset":
            legal_changes.add(request.change)
        if actual_change not in legal_changes:
            raise RuntimeError("materialization immutable Change identity changed")
        if allow_inactive_readback:
            observed_route = _pending_source_route(
                repository, token, source, cast(str, actual_change)
            )
            if observed_route is None:
                raise RuntimeError("materialization source Issue identity changed")
            source_current = (
                observed_route in {(source.role, source.action), accepted_successor_routing}
                if allow_pending_continuation
                else _current_authorized_request(repository, token) == source
            )
        elif allow_pending_continuation:
            source_current = _pending_source_is_current(
                repository,
                token,
                source,
                cast(str, actual_change),
                accepted_successor_routing=accepted_successor_routing,
            )
        else:
            source_current = _current_authorized_request(repository, token) == source
        if not source_current and not allow_inactive_readback:
            raise RuntimeError("materialization source dispatch is stale")
        if (
            source.role == "executor"
            and source.action == _IMPLEMENTATION_ACTION
            and request.pr_number is not None
        ):
            _qualified_implementation_decision(
                request,
                source,
                repository=repository,
                token=token,
                current_revision=current_revision,
            )
        elif request.pr_number is None and request.expected_change != "unset":
            if any(file.path.startswith(".github/workflows/") for file in request.files):
                raise RuntimeError("supersession first slice must defer workflow changes")
            if not qualify_supersession_branch(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                change=request.change,
                branch=request.branch,
                current_revision=current_revision,
            ):
                raise RuntimeError("supersession requires formal retirement")
            if request.base_sha != current_revision:
                advance = _proof_ancestry(repository, token, request.base_sha, current_revision)
                if not (committed_formal_result and accepted_intent):
                    if not allow_pending_continuation or not accepted_intent:
                        raise RuntimeError("supersession has no fresh-main precommit authorization")
                    if advance.intersection(file.path for file in request.files):
                        raise RuntimeError("supersession pending branch overlaps default advance")
                    orphan_head = _branch_head(repository, token, request.branch)
                    if (
                        orphan_head is None
                        or _proof_witness(
                            request,
                            repository=repository,
                            token=token,
                            revision=orphan_head,
                            current_revision=current_revision,
                        )
                        != orphan_head
                    ):
                        raise RuntimeError("supersession pending branch lacks exact commit witness")
        default_advance = _proof_ancestry(repository, token, accepted_revision, current_revision)
        if request.expected_change == "unset":
            _tree, preimage_entries = _revision_tree_snapshot(repository, token, request.base_sha)
            prefix = f"openspec/changes/{request.change}/"
            if any(path.startswith(prefix) for path in preimage_entries):
                raise RuntimeError("materialization first Change already exists at preimage")
        if request.expected_change == "unset" and request.base_sha != accepted_revision:
            raise RuntimeError("materialization first-carrier authorization identity contradicts")
        branch = request.branch
        number = request.pr_number
        missing_replacement = False
        try:
            claimed = _claimed_open_carriers(
                repository,
                token,
                issue_number=source.issue_number,
                change=request.change,
                default_branch=default_branch,
                read=_github_json,
            )
        except RuntimeError as error:
            # The shared carrier source enumerator signals incomplete pages
            # as RuntimeError. Translate only its explicit observation errors.
            if str(error) not in {
                "implementation carrier evidence list is incomplete",
                "implementation carrier evidence list is malformed",
            }:
                raise
            raise _IncompleteGitHubObservation(str(error)) from error
        if len(claimed) > 1:
            raise RuntimeError("materialization competing Change carriers are ambiguous")
        head = _branch_head(repository, token, branch)
        prs = _matching_prs(repository, token, branch)
        if len(prs) > 1:
            raise RuntimeError("materialization carrier identity is ambiguous")
        if number is None:
            if not prs:
                if claimed:
                    raise RuntimeError(
                        "materialization missing intended carrier has competing identity"
                    )
                if default_advance.intersection(file.path for file in request.files):
                    raise RuntimeError("materialization missing carrier overlaps default advance")
                carrier_plan = None
                if head is not None:
                    witness = _proof_witness(
                        request,
                        repository=repository,
                        token=token,
                        revision=head,
                        current_revision=current_revision,
                    )
                    if witness is None or witness != head:
                        raise RuntimeError(
                            "materialization orphan branch contradicts accepted intent"
                        )
                    # This owner already proved the original accepted commit,
                    # fresh main, Change, ref, complete PR absence and disjoint
                    # ancestry. Only its existing PR constructor may express
                    # the missing consequence. No write-capable mode flags.
                    if (
                        accepted_intent
                        and request.expected_change == "unset"
                        and actual_change == "unset"
                        and source == WorkerRequest(source.issue_number, "lead", "propose-change")
                    ):
                        _verify_revision(repository, token, request, head)
                        carrier_plan = _new_carrier_pr_plan(
                            request,
                            source,
                            repository=repository,
                            default_branch=default_branch,
                            authorization_revision=current_revision,
                            revision=head,
                        )
                return MaterializationProof(
                    "INCOMPLETE", application_request=request, carrier_plan=carrier_plan
                )
            number = _positive_int(prs[0].get("number"))
            if number is None:
                raise _IncompleteGitHubObservation("materialization carrier number is incomplete")
            pr = prs[0]
        else:
            if len(prs) != 1 or prs[0].get("number") != number:
                raise RuntimeError("materialization intended PR identity contradicts discovery")
            pr = _open_pr_payload(
                repository=repository,
                token=token,
                pr_number=number,
                source=source,
                expected_change=request.expected_change,
                default_branch=default_branch,
                expected_branch=branch,
                allow_historical_merged_carrier=True,
                allow_reconciliation=True,
            )
        pr_head = _as_mapping(pr.get("head"))
        pr_base = _as_mapping(pr.get("base"))
        revision = None if pr_head is None else pr_head.get("sha")
        base_revision = None if pr_base is None else pr_base.get("sha")
        merged = _is_historical_merged_carrier(pr)
        if (not merged and pr.get("state") != "open") or pr.get("draft") is True:
            raise RuntimeError("materialization carrier lifecycle is not qualified")
        identity_pr = dict(pr)
        identity_pr.update(state="open", merged=False)
        if (
            not _valid_sha(revision)
            or not _valid_sha(base_revision)
            or not _pr_matches(
                identity_pr,
                repository=repository,
                branch=branch,
                default_branch=default_branch,
                revision=cast(str, revision),
                issue_number=source.issue_number,
                change=request.change,
                require_openspec_title=request.expected_change == "unset",
            )
        ):
            raise RuntimeError("materialization carrier linkage is invalid")
        _proof_ancestry(repository, token, cast(str, base_revision), current_revision)
        if not merged and head != revision:
            raise RuntimeError("materialization PR/ref head identity contradicts")
        if merged:
            merge_revision = pr.get("merge_commit_sha")
            if not _valid_sha(merge_revision):
                raise _IncompleteGitHubObservation("materialization merge identity is incomplete")
            _proof_ancestry(repository, token, cast(str, merge_revision), current_revision)
            _proof_ancestry(repository, token, cast(str, revision), cast(str, merge_revision))
            replacement = _replacement_branch(request.change, number)
            replacements = _matching_prs(repository, token, replacement)
            if len(replacements) > 1:
                raise RuntimeError("materialization replacement carrier is ambiguous")
            if replacements:
                replacement_number = _positive_int(replacements[0].get("number"))
                if replacement_number is None:
                    raise _IncompleteGitHubObservation(
                        "materialization replacement identity is incomplete"
                    )
                decision = _change_carrier_decision(
                    source,
                    repository=repository,
                    token=token,
                    default_branch=default_branch,
                    expected_change=request.change,
                    pr_number=replacement_number,
                )
                if decision.disposition not in {
                    "QUALIFIED",
                    "RECONCILIATION_REQUIRED",
                    "HISTORICAL_MERGED",
                } or (
                    decision.pr_number != replacement_number
                    or decision.branch != replacement
                    or not _valid_sha(decision.head_sha)
                ):
                    raise RuntimeError("materialization replacement carrier is not qualified")
                if decision.disposition == "HISTORICAL_MERGED":
                    replacement_pr = _as_mapping(
                        _github_json(repository, token, f"pulls/{replacement_number}")
                    )
                    replacement_merge = (
                        None if replacement_pr is None else replacement_pr.get("merge_commit_sha")
                    )
                    if not _valid_sha(replacement_merge):
                        raise RuntimeError(
                            "materialization replacement merge identity is incomplete"
                        )
                    _proof_ancestry(
                        repository,
                        token,
                        cast(str, decision.head_sha),
                        cast(str, replacement_merge),
                    )
                    _proof_ancestry(
                        repository, token, cast(str, replacement_merge), current_revision
                    )
                    branch, number, revision = replacement, replacement_number, current_revision
                    merged = True
                else:
                    if _branch_head(repository, token, replacement) != decision.head_sha:
                        raise RuntimeError(
                            "materialization replacement PR/ref identity contradicts"
                        )
                    branch, number, revision = replacement, replacement_number, decision.head_sha
                    merged = False
            else:
                # A merged descendant is a current consumer target. The accepted
                # witness may be in the original carrier or a qualified successor.
                revision = current_revision
                missing_replacement = True
                orphan = _branch_head(repository, token, replacement)
                if orphan is not None:
                    orphan_witness = _proof_witness(
                        request,
                        repository=repository,
                        token=token,
                        revision=orphan,
                        current_revision=current_revision,
                    )
                    if orphan_witness is None or orphan_witness != orphan:
                        raise RuntimeError(
                            "materialization orphan replacement contradicts accepted intent"
                        )
                    _proof_ancestry(repository, token, current_revision, orphan)
        if (
            not merged
            and any(
                _content_sha_at(repository, token, path=file.path, revision=cast(str, revision))
                is None
                for file in request.files
            )
            and revision != request.base_sha
        ):
            raise RuntimeError("materialization current carrier is missing an accepted path")
        if not merged and (len(claimed) != 1 or claimed[0].get("number") != number):
            raise RuntimeError("materialization current carrier cardinality contradicts")
        if merged and claimed:
            raise RuntimeError("materialization merged target has a competing active carrier")
        revision = cast(str, revision)
        lead_live_validation = False
        if (source.role, source.action) == ("lead", "resolve-question") and not request.files:
            if (
                merged
                or request.pr_number != number
                or request.branch != branch
                or request.base_sha != revision
            ):
                raise RuntimeError(
                    "Lead validation-only request no longer identifies the live head"
                )
            lead_live_validation = accepted_revision == current_revision
            if not lead_live_validation:
                # Read back the legacy consequence at the same H only after
                # its actual successor took over. Do not validate at a new D.
                observed_issue = normalize_github_issue(issue)
                if not (
                    allow_pending_continuation
                    and accepted_intent
                    and accepted_successor_routing == ("reviewer", "review-openspec")
                    and observed_issue is not None
                    and observed_issue.authoritative
                    and observed_issue.routing == accepted_successor_routing
                ):
                    raise RuntimeError(
                        "Lead validation-only request no longer identifies exact default"
                    )
        native_scope = (
            (physical_marker_save or _ordinary_native_scope(request, source))
            and actual_change == request.change
            and request.pr_number == number
            and branch == request.branch
        )

        if original_development_witness and (
            merged or request.pr_number != number or request.branch != branch
        ):
            raise RuntimeError("original development witness requires its exact open carrier")
        observed_revision = revision
        observed_pr_identity = (
            carrier_pr_identity(pr) if native_scope or original_development_witness else None
        )
        effect_default = (
            marker_basis
            if settled_marker_readback
            else accepted_revision
            if original_development_witness
            else current_revision
        )

        def recheck_native_carrier() -> None:
            latest = _as_mapping(_github_json(repository, token, f"pulls/{number}"))
            if latest is None:
                raise _IncompleteGitHubObservation(
                    "ordinary native integration PR readback unavailable"
                )
            if (
                carrier_pr_identity(latest) != observed_pr_identity
                or _ref_head_sha(repository, token, branch) != observed_revision
                or _ref_head_sha(repository, token, default_branch) != current_revision
            ):
                raise RuntimeError(
                    "ordinary native integration carrier or default moved during proof"
                )

        authored_parent: str | None = None
        marker_projection: tuple[str, str, str] | None = None

        def note_native_witness(normalization: str, tree_pair: tuple[str, str]) -> None:
            nonlocal authored_parent, marker_projection
            authored_parent = normalization
            if physical_marker_save:
                marker_projection = marker_basis, *tree_pair

        witness_revision: str | None
        if not request.files:
            witness_revision = revision
        else:
            witness_revision = _proof_witness(
                request,
                repository=repository,
                token=token,
                revision=revision,
                current_revision=effect_default,
                native_authorization_revision=marker_basis if native_scope else None,
                native_witness=note_native_witness,
                physical_marker_save=physical_marker_save,
            )
        if marker_producer_plan is not None and (
            witness_revision is None
            or authored_parent is None
            or observed_marker
            != (
                authored_parent,
                witness_revision,
                _revision_tree_snapshot(repository, token, witness_revision)[0],
            )
        ):
            raise RuntimeError("replacement marker readback differs from the exact producer")
        if settled_marker_readback and witness_revision is None:
            raise RuntimeError("settled marker has no exact live witness")
        if witness_revision is None:
            if not source_current:
                return MaterializationProof(
                    "CONTRADICTORY",
                    reason="materialization source dispatch is stale; no exact live witness",
                )
            if original_development_witness:
                raise RuntimeError("original development has no qualified write witness")
            if request.expected_change == "unset":
                raise RuntimeError("materialization existing first carrier has no accepted witness")
            if (
                not merged
                and native_scope
                and (accepted_revision == current_revision or superseded_marker_plan is not None)
                and revision == request.base_sha
            ):
                normalization = _native_implementation_save(
                    request,
                    repository=repository,
                    token=token,
                    parent=revision,
                    default=current_revision,
                    marker_only=physical_marker_save,
                )
                if normalization is not None:
                    recheck_native_carrier()
                    return MaterializationProof(
                        "INCOMPLETE",
                        application_request=request,
                        native_implementation_save=replace(
                            normalization, bound_pr=observed_pr_identity
                        ),
                    )
            if not merged:
                if physical_marker_save and (
                    revision != request.base_sha or accepted_revision != current_revision
                ):
                    raise RuntimeError("physical marker save current carrier or default is stale")
                if revision != request.base_sha:
                    if request.base_sha != accepted_revision:
                        # Qualify B -> actual P before relying on the preimage at P.
                        advanced_paths = _proof_ancestry(
                            repository, token, request.base_sha, revision
                        )
                        if advanced_paths.intersection(file.path for file in request.files):
                            raise RuntimeError(
                                "materialization missing work overlaps declared carrier base"
                            )
                    else:
                        # Historical default-base reconciliation is a distinct
                        # two-parent operation; retain its whole-tree conflict guard.
                        main_paths, branch_paths = _divergent_path_evidence(
                            repository,
                            token,
                            current_revision=current_revision,
                            carrier_revision=revision,
                        )
                        if main_paths.intersection(file.path for file in request.files):
                            raise RuntimeError(
                                "materialization missing work overlaps default advance"
                            )
                        for path in main_paths & branch_paths:
                            if _content_sha_at(
                                repository, token, path=path, revision=current_revision
                            ) != (_content_sha_at(repository, token, path=path, revision=revision)):
                                raise RuntimeError(
                                    "materialization missing work has conflicting histories"
                                )
                elif default_advance.intersection(file.path for file in request.files):
                    raise RuntimeError("materialization missing work overlaps default advance")
                if request.base_sha != accepted_revision and _requested_path_default_overlap(
                    request,
                    repository=repository,
                    token=token,
                    current_revision=current_revision,
                    carrier_revision=revision,
                ):
                    raise RuntimeError("materialization missing work overlaps default branch")
                if physical_marker_save:
                    _physical_marker_entry(request, repository, token, head=revision)
                for file in request.files:
                    if _content_sha_at(repository, token, path=file.path, revision=revision) != (
                        file.expected_sha
                    ):
                        raise RuntimeError("materialization missing work preimage is stale")
                return MaterializationProof("INCOMPLETE", application_request=request)
            if missing_replacement:
                advance = _proof_ancestry(repository, token, request.base_sha, current_revision)
                if advance.intersection(file.path for file in request.files):
                    raise RuntimeError(
                        "materialization missing replacement overlaps default advance"
                    )
                for file in request.files:
                    if _content_sha_at(
                        repository, token, path=file.path, revision=current_revision
                    ) != (file.expected_sha):
                        raise RuntimeError("materialization missing replacement preimage is stale")
                return MaterializationProof("INCOMPLETE", application_request=request)
            raise RuntimeError("materialization accepted consequence has no qualified witness")
        if physical_marker_save and (
            not accepted_intent or accepted_authorization_revision is None
        ):
            raise RuntimeError("physical marker settlement requires its original acceptance")
        if merged:
            history = _historical_carriers(
                repository,
                token,
                issue_number=source.issue_number,
                change=request.change,
                default_branch=default_branch,
                default_revision=current_revision,
                read=_github_json,
            )
            if history is None:
                raise RuntimeError("materialization merged carrier history is ambiguous")
            witness_carriers: list[int] = []
            for historical_number, historical_pr in history:
                historical_head = _as_mapping(historical_pr.get("head"))
                historical_revision = (
                    None if historical_head is None else historical_head.get("sha")
                )
                if not _valid_sha(historical_revision):
                    raise RuntimeError("materialization historical carrier head is incomplete")
                relation, _commits, _paths = _proof_comparison(
                    repository, token, witness_revision, cast(str, historical_revision)
                )
                if relation.get("behind_by") == 0:
                    historical_merge = historical_pr.get("merge_commit_sha")
                    if not _valid_sha(historical_merge):
                        raise RuntimeError(
                            "materialization historical merge identity is incomplete"
                        )
                    _proof_ancestry(
                        repository,
                        token,
                        cast(str, historical_revision),
                        cast(str, historical_merge),
                    )
                    _proof_ancestry(
                        repository, token, cast(str, historical_merge), current_revision
                    )
                    witness_carriers.append(historical_number)
            if not witness_carriers:
                raise RuntimeError("materialization witness has no qualified same-Change carrier")
        # The exact original marker has already been located in the live ancestry.
        # Do not qualify today's unrelated authored history as part of W. Return
        # only W and the observed live tip separately; the current delivery
        # owner must qualify that tip. Never take this shortcut for a mutation.
        original_effect_only = original_development_witness or settled_marker_readback
        if original_effect_only:
            revision = witness_revision
        else:
            _proof_ancestry(repository, token, witness_revision, revision)
        # A reconciliation after the accepted mutation must preserve the exact
        # application overlay, even when its final desired blobs were later changed.
        _lineage, descendants, _paths = (
            ({}, (), frozenset())
            if original_effect_only
            else _proof_comparison(repository, token, witness_revision, revision)
        )
        default_members: frozenset[str] = frozenset()
        default_parents: dict[str, tuple[str, ...]] = {}
        type_default_identity = tuple[
            object, object, object, object, tuple[str, ...], frozenset[str]
        ]
        default_observation: type_default_identity | None = None
        default_confirmation: type_default_identity | None = None
        check_default_members = (
            accepted_intent
            and not merged
            and source.role == "executor"
            and source.action == _IMPLEMENTATION_ACTION
            and request.pr_number is not None
            and request.pr_number == number
            and request.expected_change == request.change != "unset"
            and accepted_authorization_revision is not None
            and accepted_authorization_revision != current_revision
            and witness_revision != request.base_sha
            and current_revision in descendants
        )

        def comparison_identity(
            relation: Mapping[str, object], commits: tuple[str, ...], paths: frozenset[str]
        ) -> type_default_identity:
            fork = cast(Mapping[str, object], relation["merge_base_commit"])
            return (
                relation["status"],
                relation["ahead_by"],
                relation["behind_by"],
                fork["sha"],
                commits,
                paths,
            )

        if check_default_members:
            lineage_fork = cast(Mapping[str, object], _lineage["merge_base_commit"])
            if (
                _lineage["status"] != "ahead"
                or lineage_fork["sha"] != witness_revision
                or witness_revision in descendants
            ):
                raise RuntimeError("materialization carrier graph observations contradict")
        for descendant in descendants:
            commit, parents = _proof_commit(repository, token, descendant)
            if check_default_members or default_members:
                default_parents[descendant] = parents
            if len(parents) == 2 and commit.get("message") == (
                f"Reconcile default-branch ancestry for {request.change}"
            ):
                _proof_overlay(
                    request,
                    repository=repository,
                    token=token,
                    parents=parents,
                    revision=descendant,
                    current_revision=current_revision,
                    preserve_carrier_content=True,
                )
                continue
            if check_default_members:
                # The exact open carrier already contains D. Acquire one
                # optional complete diverged W...D after the direct checks.
                check_default_members = False
                try:
                    default_relation, default_commits, default_paths = _proof_comparison(
                        repository, token, witness_revision, current_revision
                    )
                except (OSError, _IncompleteGitHubObservation, UnicodeError, json.JSONDecodeError):
                    # Unavailability may fall back; a proof contradiction may not.
                    pass
                else:
                    default_observation = comparison_identity(
                        default_relation, default_commits, default_paths
                    )
                    if default_observation[0] == "diverged":
                        default_members = frozenset(default_commits)
                        if (
                            default_observation[3] in (witness_revision, current_revision)
                            or current_revision not in default_members
                            or not default_members.issubset(descendants)
                        ):
                            raise RuntimeError(
                                "materialization default graph observations contradict"
                            )
            if descendant != current_revision and descendant in default_members:
                # Compare enumerates git log W..D. This member is an ancestor
                # of D, so it cannot descend from W: W itself is not an
                # ancestor of D. Neither old call's path output is used here.
                continue
            relation, compared_commits, compared_paths = _proof_comparison(
                repository, token, witness_revision, descendant
            )
            if default_observation is not None and descendant == current_revision:
                default_confirmation = comparison_identity(
                    relation, compared_commits, compared_paths
                )
            if relation.get("behind_by") != 0 or merged:
                # A second-parent/default-history commit is admitted only by
                # its observed ancestry to the fresh default branch.
                _proof_ancestry(repository, token, descendant, current_revision)
                continue
            if len(parents) != 1:
                raise RuntimeError("materialization descendant merge is not application-built")
            delta = _proof_ancestry(repository, token, parents[0], descendant)
            if any(not work_product_path_allowed(source, request.change, path) for path in delta):
                raise RuntimeError("materialization descendant changes unrelated paths")
        # The ordinary D row independently confirms its comparison. A
        # canonical-overlay D row instead uses its existing overlay proof.
        if default_confirmation is not None and default_confirmation != default_observation:
            raise RuntimeError("materialization default graph observations contradict")
        if default_members:
            # Close the admitted set over the already-read raw parents from D.
            # A parent in W..K must also be in W..D; W itself cannot be reached.
            visited: set[str] = set()
            pending = [current_revision]
            while pending:
                ancestor = pending.pop()
                if ancestor in visited:
                    continue
                visited.add(ancestor)
                for parent in default_parents[ancestor]:
                    if parent == witness_revision or (
                        parent in default_parents and parent not in default_members
                    ):
                        raise RuntimeError("materialization default parent lineage contradicts")
                    if parent in default_members:
                        pending.append(parent)
            if visited != default_members:
                raise RuntimeError("materialization default parent lineage contradicts")
        target = _target(
            request,
            repository=repository,
            revision=revision,
            pr_number=number,
            branch=branch,
            validation_required=materialization_requires_validation(request, source),
        )
        mutation_preimage = request.base_sha
        if witness_revision != request.base_sha and authored_parent is None:
            _commit, witness_parents = _proof_commit(repository, token, witness_revision)
            mutation_preimage = witness_parents[0]
        revisions = MaterializationRevisions(
            accepted_revision,
            request.base_sha,
            mutation_preimage,
            current_revision,
            authored_parent,
        )
        immutable_witness = MaterializationWitness(
            witness_revision,
            tuple((file.path, file.blob_sha) for file in request.files),
            revisions,
            observed_carrier_revision=observed_revision if original_effect_only else None,
            native_marker_normalized=physical_marker_save and authored_parent is not None,
            marker_projection=marker_projection,
            apply_definition_unchanged=(
                ".github/workflows/scheduled-agent-application.yml" not in default_advance
            ),
        )
        # The exact single-parent manifest witness preserves P's unrelated tree.
        # Divergent default-branch paths are an integration concern, not a
        # content-write conflict. A reconciliation/merge witness still requires
        # the canonical overlap and graph checks below.
        _witness_commit, witness_parents = _proof_commit(repository, token, witness_revision)
        content_only_witness = False
        if (
            authored_parent is None
            and request.pr_number is not None
            and request.expected_change != "unset"
            and witness_revision != request.base_sha
            and len(witness_parents) == 1
            and request.base_sha != accepted_revision
        ):
            advanced_paths = _proof_ancestry(
                repository, token, request.base_sha, witness_parents[0]
            )
            content_only_witness = not advanced_paths.intersection(
                file.path for file in request.files
            )
        # Requested-path default changes remain a canonical non-conflict gate.
        # Only divergences entirely outside the accepted Manifest are deferred
        # to the independent native Git integration boundary.
        try:
            if (
                content_only_witness
                and not committed_formal_result
                and _requested_path_default_overlap(
                    request,
                    repository=repository,
                    token=token,
                    current_revision=effect_default,
                    carrier_revision=revision,
                )
            ):
                raise RuntimeError("materialization carrier overlaps requested default paths")
            if (
                not committed_formal_result
                and not (original_development_witness or settled_marker_readback)
                and default_advance.intersection(file.path for file in request.files)
            ):
                _proof_ancestry(repository, token, witness_revision, current_revision)
            if (
                immutable_witness.native_marker_normalized
                and native_scope
                and not merged
                and revision == witness_revision
            ):
                if marker_basis != effect_default:
                    _prove_current_normalized_marker_projection(
                        request,
                        repository=repository,
                        token=token,
                        revision=revision,
                        current_revision=effect_default,
                    )
            elif (
                not committed_formal_result
                and not content_only_witness
                and not (authored_parent is not None and accepted_revision == effect_default)
            ):
                # Compare current default against carrier history without confusing
                # the mutation preimage with a historical default-branch base.
                default_paths, carrier_paths = _divergent_path_evidence(
                    repository,
                    token,
                    current_revision=effect_default,
                    carrier_revision=revision,
                )
                for path in default_paths & carrier_paths:
                    if _content_sha_at(repository, token, path=path, revision=effect_default) != (
                        _content_sha_at(repository, token, path=path, revision=revision)
                    ):
                        if not lead_live_validation:
                            raise RuntimeError(
                                "materialization carrier overlaps default-branch changes"
                            )
                        # Replace the path-overlap veto only for the exact
                        # attributed open, live H/D no-file validation. The
                        # full Git projection re-observes H, PR and D; its
                        # integrated tree never becomes a target or write grant.
                        projection = prove_clean_diverged_openspec_target(
                            source,
                            repository=repository,
                            token=token,
                            default_branch=default_branch,
                            expected_change=request.change,
                            pr_number=number,
                            expected_head=revision,
                            expected_default=current_revision,
                            expected_pr_identity=carrier_pr_identity(pr),
                        )
                        if projection is None or not _pending_source_is_current(
                            repository,
                            token,
                            source,
                            request.change,
                            accepted_successor_routing=(
                                accepted_successor_routing if allow_pending_continuation else None
                            ),
                        ):
                            raise RuntimeError("Lead validation-only source or overlap changed")
                        break  # The projection covers the entire tree, not just this path.
        except (
            OSError,
            json.JSONDecodeError,
            UnicodeDecodeError,
            _IncompleteGitHubObservation,
        ) as error:
            return MaterializationProof(
                "UNKNOWN", reason=str(error), historical_witness=immutable_witness
            )
        except (RuntimeError, ValueError, TypeError) as error:
            return MaterializationProof(
                "CONTRADICTORY", reason=str(error), historical_witness=immutable_witness
            )
        if (authored_parent is not None or original_effect_only) and not merged:
            recheck_native_carrier()
        if not source_current:
            # The Git witness is independent of route selection. An inactive
            # occurrence may record a fact, but cannot return a current
            # validation target or a plan to write or persist a successor.
            return MaterializationProof(
                "UNKNOWN",
                reason="original action is no longer current",
                historical_witness=immutable_witness,
            )
        return MaterializationProof(
            "COMPLETE",
            target=target,
            witness=immutable_witness,
            application_request=request,
        )
    except (
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        _IncompleteGitHubObservation,
    ) as error:
        # Unreadable or structurally incomplete source is not a proven effect.
        return MaterializationProof("UNKNOWN", reason=str(error) or "GitHub read unavailable")
    except (RuntimeError, ValueError, TypeError) as error:
        return MaterializationProof("CONTRADICTORY", reason=str(error))


def _proof_forward_correction_objects(
    request: MaterializationRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    normalization_revision: str,
    authored_revision: str,
    reviewed_trees: tuple[str, str] | None = None,
    prospective_approval: ReservedProspectiveApproval | None = None,
    require_native_overlap: bool = False,
) -> None:
    """Prove immutable detached N and T; this neither inspects nor updates any ref."""
    normalization, parents = _proof_commit(repository, token, normalization_revision)
    if parents != (request.base_sha, current_revision) or normalization.get(
        "message"
    ) != _reconciliation_message(request.change):
        raise RuntimeError("forward correction normalization identity contradicts")
    workflow_import = False
    if prospective_approval is not None:
        # The only callers with this source are the existing authorized
        # prospective Application owner and its separate readback. Binding
        # again here prevents this proof option being an ordinary escape hatch.
        subject = prospective_approval.subject
        target, manifest = subject.target, subject.review.manifest
        workflow_import = (
            (target.repository, target.issue, target.change, target.pull_request, target.ref)
            == (
                repository,
                request.issue_number,
                request.change,
                request.pr_number,
                f"refs/heads/{request.branch}",
            )
            and (target.role, target.route) == ("executor", _IMPLEMENTATION_ACTION)
            and (
                target.parent,
                target.default_revision,
                subject.normalization_sha,
                subject.target_sha,
            )
            == (request.base_sha, current_revision, normalization_revision, authored_revision)
            and reviewed_trees == (manifest.import_tree, manifest.target_tree)
            and request.expected_change == request.change
            and request.message == manifest.message
            and request.files == manifest.files
        )
        if not workflow_import:
            raise RuntimeError("forward correction workflow-import source scope contradicts")
    authored, parents = _proof_commit(repository, token, authored_revision)
    if parents != (normalization_revision,) or authored.get("message") != request.message:
        raise RuntimeError("forward correction authored identity contradicts")
    normal_tree = _as_mapping(normalization.get("tree"))
    authored_tree = _as_mapping(authored.get("tree"))
    if reviewed_trees is not None and (
        normal_tree is None
        or authored_tree is None
        or (normal_tree.get("sha"), authored_tree.get("sha")) != reviewed_trees
    ):
        raise RuntimeError("forward correction reviewed tree identity contradicts")
    path_evidence: tuple[frozenset[str], frozenset[str]] | None = None
    if workflow_import:
        common, default_paths, carrier_paths = _divergence_inputs(
            repository, token, current_revision=current_revision, carrier_revision=request.base_sha
        )
        path_evidence = default_paths, carrier_paths
        overlap = default_paths & carrier_paths
        if overlap:
            if default_paths.intersection(file.path for file in request.files) or any(
                path.startswith(".github/workflows/") for path in overlap
            ):
                raise RuntimeError(
                    "forward correction integration overlaps a manifest or protected workflow"
                )
            native = _native_clean_integration_tree(
                repository,
                token,
                carrier=request.base_sha,
                default=current_revision,
                common=common,
                files=request.files,
            )
            if (
                normal_tree is None
                or authored_tree is None
                or (native.tree, native.authored_tree)
                != (normal_tree.get("sha"), authored_tree.get("sha"))
            ):
                raise RuntimeError(
                    "forward correction native integration differs from reviewed N/T"
                )
            if any(
                native.normalized[file.path] != native.carrier.get(file.path)
                for file in request.files
            ):
                raise RuntimeError(
                    "forward correction native integration changed a manifest preimage"
                )
            workflows = frozenset(
                path for path in default_paths if path.startswith(".github/workflows/")
            )
            if workflows:
                _, normalized = _revision_tree_snapshot(repository, token, normalization_revision)
                _prove_default_owned_workflow_import(
                    repository,
                    token,
                    parent=request.base_sha,
                    default=current_revision,
                    paths=workflows,
                    overlay=[dict(normalized[path]) for path in workflows if path in normalized],
                )
            return
    if require_native_overlap:
        raise RuntimeError("forward correction lacks qualified native overlap")
    _base_tree, overlay = _import_only_implementation_overlay(
        request,
        repository=repository,
        token=token,
        carrier_head=request.base_sha,
        current_revision=current_revision,
        qualified_prospective_workflow_import=workflow_import,
        path_evidence=path_evidence,
    )
    _proof_tree_overlay(
        repository,
        token,
        parent=request.base_sha,
        revision=normalization_revision,
        elements=overlay,
    )
    _tree, entries = _revision_tree_snapshot(repository, token, normalization_revision)
    elements: list[dict[str, object]] = []
    for file in request.files:
        entry = entries.get(file.path)
        if (None if entry is None else entry.get("sha")) != file.expected_sha or (
            entry is not None
            and (entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"})
        ):
            raise RuntimeError("forward correction prospective preimage contradicts")
        elements.append(
            {
                "path": file.path,
                "mode": "100644" if entry is None else entry["mode"],
                "type": "blob",
                "sha": file.blob_sha,
            }
        )
    _proof_tree_overlay(
        repository,
        token,
        parent=normalization_revision,
        revision=authored_revision,
        elements=elements,
    )


def prove_reviewed_forward_correction_objects(
    approval: ReservedProspectiveApproval,
    *,
    token: str,
) -> None:
    """Use the same physical proof for a qualified prospective source before admission."""
    subject = approval.subject
    manifest = subject.review.manifest
    source = WorkerRequest(manifest.issue, "executor", _IMPLEMENTATION_ACTION)
    request = parse_materialization_payload(
        {
            "operation": _MATERIALIZATION_OPERATION,
            "issue_number": manifest.issue,
            "change": manifest.change,
            "expected_change": manifest.change,
            "pr_number": manifest.pull_request,
            "branch": manifest.ref.removeprefix("refs/heads/"),
            "base_sha": manifest.parent,
            "message": manifest.message,
            "files": [
                {"path": item.path, "blob_sha": item.blob_sha, "expected_sha": item.expected_sha}
                for item in manifest.files
            ],
        },
        source,
    )
    _proof_forward_correction_objects(
        request,
        repository=manifest.repository,
        token=token,
        current_revision=manifest.default_revision,
        normalization_revision=subject.normalization_sha,
        authored_revision=subject.target_sha,
        reviewed_trees=(manifest.import_tree, manifest.target_tree),
        prospective_approval=approval,
        require_native_overlap=True,
    )


def prove_forward_correction_materialization(
    payload: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    normalization_revision: str,
    authored_revision: str,
    reviewed_trees: tuple[str, str] | None = None,
    reviewed_default_revision: str | None = None,
    live_carrier_revision: str | None = None,
    prospective_approval: ReservedProspectiveApproval | None = None,
) -> MaterializationProof:
    """Verify only the physical consequence of a separately reviewed operation.

    The input is the prospective manifest, not a rewritten legacy payload.
    An independent authority owner must qualify the operation and the two
    reviewed commit identities. This readback neither qualifies a Human source
    nor grants write, old-plan completion, or continuation authority.
    """
    try:
        request = parse_materialization_payload(payload, source)
        reviewed_default = reviewed_default_revision or current_revision
        observed_carrier = live_carrier_revision or authored_revision
        if (
            source.role != "executor"
            or source.action != _IMPLEMENTATION_ACTION
            or request.expected_change == "unset"
            or request.pr_number is None
            or not _effective_materialization_paths(request)
            or request.message == _reconciliation_message(request.change)
            or not all(
                _valid_sha(revision)
                for revision in (
                    request.base_sha,
                    reviewed_default,
                    current_revision,
                    observed_carrier,
                    normalization_revision,
                    authored_revision,
                )
            )
            or len({request.base_sha, reviewed_default, normalization_revision, authored_revision})
            != 4
        ):
            raise RuntimeError("forward correction lacks a distinct reviewed nested intent")
        if reviewed_trees is not None and not all(_valid_sha(tree) for tree in reviewed_trees):
            raise RuntimeError("forward correction reviewed trees are unavailable")
        # Same immutable correction, even if the current qualified PR has
        # already delivered a later save. No write may rely on this history.
        _proof_ancestry(repository, token, reviewed_default, current_revision)
        _proof_ancestry(repository, token, authored_revision, observed_carrier)
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            # The interested owner already authenticated an independent
            # prospective source. This only rechecks the present Issue route;
            # the enclosing operation is a read, never an accepted replay.
            allow_pending_continuation=reviewed_trees is not None,
        )
        if proof.disposition != "COMPLETE":
            # Never export a historical witness or a continuation plan from
            # the ordinary reader as evidence for this separate operation.
            return MaterializationProof(proof.disposition, reason=proof.reason)
        if (
            proof.target is None
            or proof.witness is None
            or proof.target.revision != observed_carrier
            or proof.witness.revision != authored_revision
            or proof.witness.revisions.mutation_preimage != normalization_revision
            or proof.target.pr_number != request.pr_number
            or proof.target.branch != request.branch
        ):
            raise RuntimeError("forward correction target or witness differs from reviewed intent")
        _proof_forward_correction_objects(
            request,
            repository=repository,
            token=token,
            current_revision=reviewed_default,
            normalization_revision=normalization_revision,
            authored_revision=authored_revision,
            reviewed_trees=reviewed_trees,
            prospective_approval=prospective_approval,
        )
        pr = _as_mapping(_github_json(repository, token, f"pulls/{request.pr_number}"))
        base = None if pr is None else _as_mapping(pr.get("base"))
        observed_base = None if base is None else base.get("sha")
        if pr is None or not _valid_sha(observed_base):
            raise _IncompleteGitHubObservation("forward correction carrier readback is unavailable")
        # A PR may report an earlier base commit than the live ref. The
        # exact live D is qualified separately; the projected PR base must
        # be on its lineage, just as in the ordinary materialization proof.
        _proof_ancestry(repository, token, cast(str, observed_base), current_revision)
        if (
            pr.get("number") != request.pr_number
            or pr.get("merged") is not False
            or pr.get("draft") is not False
            or not _pr_matches(
                pr,
                repository=repository,
                branch=request.branch,
                default_branch=default_branch,
                revision=observed_carrier,
                issue_number=source.issue_number,
                change=request.change,
                require_openspec_title=False,
            )
            or _ref_head_sha(repository, token, request.branch) != observed_carrier
            or _ref_head_sha(repository, token, default_branch) != current_revision
        ):
            raise RuntimeError("forward correction carrier or default moved during readback")
        return proof
    except (
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        _IncompleteGitHubObservation,
    ) as error:
        return MaterializationProof("UNKNOWN", reason=str(error) or "GitHub read unavailable")
    except (RuntimeError, ValueError, TypeError) as error:
        return MaterializationProof("CONTRADICTORY", reason=str(error))


def materialization_postcondition(
    payload: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    target: ValidationResourceTarget | None = None,
    accepted_authorization_revision: str | None = None,
    allow_pending_continuation: bool = False,
    accepted_intent: bool = False,
) -> bool:
    """The invocation target is a validation hint; fresh proof owns completion."""
    return (
        prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=accepted_authorization_revision,
            allow_pending_continuation=allow_pending_continuation,
            accepted_intent=accepted_intent,
        ).disposition
        == "COMPLETE"
    )


def observe_materialization_target(
    payload: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    accepted_authorization_revision: str | None = None,
    allow_pending_continuation: bool = False,
    accepted_successor_routing: tuple[str, str] | None = None,
    accepted_intent: bool = False,
    committed_formal_result: bool = False,
) -> ValidationResourceTarget:
    """Reconstruct the current qualified target using the canonical proof."""
    proof = prove_materialization(
        payload,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=accepted_authorization_revision,
        allow_pending_continuation=allow_pending_continuation,
        accepted_successor_routing=accepted_successor_routing,
        accepted_intent=accepted_intent,
        committed_formal_result=committed_formal_result,
    )
    if proof.disposition != "COMPLETE" or proof.target is None:
        raise RuntimeError(proof.reason or "application materialization is incomplete")
    return proof.target


def find_materialization_payload(
    payload: Mapping[str, object],
    source: WorkerRequest,
) -> MaterializationRequest | None:
    """Return a structurally validated materialization request, if applicable."""

    if payload.get("operation") != _MATERIALIZATION_OPERATION:
        return None
    return parse_materialization_payload(payload, source)


__all__ = [
    "MaterializationRequest",
    "NativeMarkerNormalization",
    "apply_materialization",
    "find_materialization_payload",
    "materialization_postcondition",
    "materialization_requires_validation",
    "observe_materialization_target",
    "parse_materialization_payload",
]
