"""GET-only native data supplier for the narrow prospective source verifier."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

from investment_strategy.native_closing_preflight import has_native_closing_reference
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
    qualify_implementation_carrier,
)
from investment_strategy.scheduled_agent_application_materialization import (
    MaterializationRequest,
    find_materialization_payload,
    prove_reviewed_forward_correction_objects,
)
from investment_strategy.scheduled_agent_carrier import github_paginated_mappings
from investment_strategy.scheduled_agent_effects import (
    StagedEffect,
    WorkerRequest,
    _implementation_development_save,
    parse_effect_batch,
)
from investment_strategy.scheduled_agent_forward_correction_source import (
    PROSPECTIVE_CORRECTION_APPROVAL_WIRE,
    AcceptedAudit,
    CurrentCorrectionTarget,
    IndependentManifestReview,
    ProspectiveCorrectionSource,
    valid_prospective_files,
    verify_prospective_source,
)
from investment_strategy.scheduled_agent_runtime import (
    is_github_actions_comment,
    normalize_github_issue,
)
from investment_strategy.scheduled_agent_wire import (
    ApplicationDecisionRecord,
    parse_application_decision,
)

if TYPE_CHECKING:
    from investment_strategy.issue_comment_bridge import ApplicationCompletion
    from investment_strategy.scheduled_agent_application_bridge import ApplicationExceptionArtifact
    from investment_strategy.scheduled_agent_forward_correction_human import (
        ReservedProspectiveApproval,
    )

GitHubGet = Callable[[str, str, str], object]
_SHA = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class HistoricalQualifier(Protocol):
    def __call__(
        self,
        repository: str,
        token: str,
        *,
        source: WorkerRequest,
        current_revision: str,
        read: GitHubGet,
    ) -> ApplicationCompletion: ...


class IndependentReviewQualifier(Protocol):
    """Approved exact-manifest review adapter, not a raw GitHub login check."""

    def __call__(
        self,
        repository: str,
        token: str,
        *,
        target: CurrentCorrectionTarget,
        review_id: int,
        reviewed_revision: str,
        manifest_sha256: str,
        read: GitHubGet,
    ) -> IndependentManifestReview | None: ...


class ImplementationCarrierQualifier(Protocol):
    def __call__(
        self,
        *,
        repository: str,
        token: str,
        source: WorkerRequest,
        change: str,
        pr_number: int,
        current_revision: str,
        read: GitHubGet,
    ) -> ImplementationCarrierQualification: ...


@dataclass(frozen=True, slots=True)
class ProspectiveEvidence:
    source: ProspectiveCorrectionSource
    target: CurrentCorrectionTarget
    historical_exception: ApplicationExceptionArtifact


@dataclass(frozen=True, slots=True)
class EvidenceObservation:
    reason: str
    evidence: ProspectiveEvidence | None = None


def _map(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else {}


def _positive(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _decimal(value: str) -> int | None:
    return int(value) if re.fullmatch(r"[1-9][0-9]{0,19}", value) else None


def _commit_at(value: object, exact_ref: str) -> object:
    row = _map(value)
    entry = _map(row.get("object"))
    return (
        entry.get("sha") if row.get("ref") == exact_ref and entry.get("type") == "commit" else None
    )


def _current_target(
    get: Callable[[str], object],
    *,
    repository: str,
    issue: int,
    pr_number: int,
    change: str,
    parent: str,
    default_revision: str,
) -> CurrentCorrectionTarget | None:
    from investment_strategy.scheduled_agent_merge_acceptance import _non_closing_linkage

    repo = _map(get(""))
    owner = _map(repo.get("owner"))
    owner_id = _positive(owner.get("id"))
    login = owner.get("login")
    branch = repo.get("default_branch")
    if (
        repo.get("full_name") != repository
        or not isinstance(login, str)
        or repository.partition("/")[0] != login
        or owner_id is None
        or owner.get("type") != "User"
        or not isinstance(branch, str)
        or not branch
    ):
        return None
    scope = normalize_github_issue(_map(get(f"issues/{issue}")))
    pr = _map(get(f"pulls/{pr_number}"))
    head, base = _map(pr.get("head")), _map(pr.get("base"))
    body = pr.get("body")
    head_ref = "agent/" + change
    exact_ref = f"refs/heads/{head_ref}"
    if (
        scope is None
        or not scope.authoritative
        or scope.state != "open"
        or scope.issue_number != issue
        or scope.change != change
        or scope.routing != ("executor", "implement-change")
        or _positive(pr.get("number")) != pr_number
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or pr.get("draft") is not False
        or not isinstance(body, str)
        or not _non_closing_linkage(body, issue)
        or has_native_closing_reference(
            body, repository_full_name=repository, coordination_issue=issue
        )
        or _map(head.get("repo")).get("full_name") != repository
        or _map(base.get("repo")).get("full_name") != repository
        or base.get("ref") != branch
        or head.get("ref") != head_ref
        or head.get("sha") != parent
        or _commit_at(get(f"git/ref/heads/{branch}"), f"refs/heads/{branch}") != default_revision
        or _commit_at(get(f"git/ref/heads/{head_ref}"), exact_ref) != parent
    ):
        return None
    return CurrentCorrectionTarget(
        repository,
        login,
        owner_id,
        issue,
        change,
        *scope.routing,
        pr_number,
        exact_ref,
        parent,
        default_revision,
        branch,
    )


def _qualified_old_exception(
    completion: ApplicationCompletion,
    *,
    target: CurrentCorrectionTarget,
    request: int,
    accepted_digest: str,
) -> tuple[ApplicationExceptionArtifact, MaterializationRequest] | None:
    from investment_strategy.scheduled_agent_application_bridge import (
        ApplicationExceptionArtifact,
        RecoveryEvidenceNode,
    )

    record = completion.accepted_record
    artifact = completion.recovery_artifact
    proof = completion.accepted_proof
    if (
        completion.state != "RESUMABLE"
        or completion.request_comment_id != request
        or completion.accepted_decision_sha256 != accepted_digest
        or completion.qualified_carrier is not None
        or record is None
        or record.disposition != "ACCEPTED"
        or record.result_kind != "more-implementation-required"
        or (
            record.request_comment_id,
            record.issue_number,
            record.change,
            record.role,
            record.action,
        )
        != (request, target.issue, target.change, target.role, target.route)
        or not isinstance(artifact, ApplicationExceptionArtifact)
        or (artifact.request_comment_id, artifact.accepted_decision_sha256)
        != (request, accepted_digest)
        or proof is None
        or proof.disposition != "INDETERMINATE"
    ):
        return None
    frontier = proof.runtime_repair_frontier
    if (
        frontier is None
        or frontier.frontier_index != 0
        or frontier.obligation != "ORIGINAL_EFFECT"
        or frontier.disposition != "UNKNOWN"
        or not isinstance(frontier.witness, RecoveryEvidenceNode)
    ):
        return None
    fact = frontier.witness
    if (
        fact.effect is None
        or fact.final_postcondition is not False
        or fact.materialization_observation is None
        or fact.materialization_observation.disposition != "INCOMPLETE"
        or fact.materialization_observation.carrier_plan is not None
    ):
        return None
    original = _original_physical_request(
        record,
        WorkerRequest(target.issue, target.role, target.route),
        target,
        expected_effect=fact.effect,
    )
    return None if original is None else (artifact, original)


def _original_physical_request(
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    target: CurrentCorrectionTarget,
    *,
    expected_effect: StagedEffect,
) -> MaterializationRequest | None:
    """Parse immutable accepted bytes and require the same native Original Effect."""
    try:
        batch = parse_effect_batch(
            record.raw_worker_result, source, authorized_change=record.change
        )
        if not _implementation_development_save(
            batch, include_task_markers=False
        ) or batch.effects != (expected_effect,):
            return None
        request = find_materialization_payload(
            _map(json.loads(expected_effect.payload_json)), source
        )
        if (
            request is None
            or not valid_prospective_files(request.files)
            or (
                request.issue_number,
                request.change,
                request.pr_number,
                f"refs/heads/{request.branch}",
                request.base_sha,
            )
            != (target.issue, target.change, target.pull_request, target.ref, target.parent)
        ):
            return None
        return request
    except (TypeError, ValueError):
        return None


def _read_prospective_accepted_audit(
    get: Callable[[str], object],
    inventory: tuple[Mapping[str, object], ...],
    completion: ApplicationCompletion,
    *,
    target: CurrentCorrectionTarget,
    request: int,
    accepted_digest: str,
) -> tuple[AcceptedAudit, ApplicationExceptionArtifact] | None:
    historical = _qualified_old_exception(
        completion,
        target=target,
        request=request,
        accepted_digest=accepted_digest,
    )
    if historical is None:
        return None
    exception, original = historical
    url = f"https://api.github.com/repos/{target.repository}/issues/{target.issue}"
    accepts = [
        row
        for row in inventory
        if is_github_actions_comment(row)
        and (record := parse_application_decision(row.get("body"))) is not None
        and record.disposition == "ACCEPTED"
        and record.request_comment_id == request
    ]
    if len(accepts) != 1:
        return None
    accept = accepts[0]
    accept_id = _positive(accept.get("id"))
    accept_body = accept.get("body")
    created_at = accept.get("created_at")
    if (
        accept_id is None
        or not isinstance(accept_body, str)
        or not isinstance(created_at, str)
        or accept.get("updated_at") != created_at
        or accept.get("issue_url") != url
        or hashlib.sha256(accept_body.encode("utf-8")).hexdigest() != accepted_digest
        or parse_application_decision(accept_body) != completion.accepted_record
    ):
        return None
    fresh_accept = _map(get(f"issues/comments/{accept_id}"))
    if not is_github_actions_comment(fresh_accept) or any(
        fresh_accept.get(key) != accept.get(key)
        for key in ("id", "issue_url", "body", "created_at", "updated_at")
    ):
        return None

    return AcceptedAudit(
        request,
        accepted_digest,
        target.issue,
        target.change,
        created_at,
        target.role,
        target.route,
        original.message,
        original.files,
    ), exception


def read_native_correction_label_approval(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    read: GitHubGet,
) -> tuple[ReservedProspectiveApproval, ApplicationDecisionRecord] | None:
    """Bind a native label to the same current carrier and canonical old UNKNOWN."""
    from investment_strategy.issue_comment_bridge import qualify_application_completion
    from investment_strategy.scheduled_agent_forward_correction_same_account_review import (
        parse_same_account_prospective_receipt,
        read_native_reserved_prospective_approval,
    )

    def get(path: str) -> object:
        return read(repository, token, path)

    issue = _positive(_map(event.get("issue")).get("number"))
    if issue is None:
        return None
    try:
        repo = _map(get(""))
        owner = _map(repo.get("owner"))
        owner_id = _positive(owner.get("id"))
        if (
            repo.get("full_name") != repository
            or repo.get("default_branch") != default_branch
            or owner.get("type") != "User"
            or owner.get("login") != repository.partition("/")[0]
            or owner_id is None
        ):
            return None
        inventory = github_paginated_mappings(
            repository,
            token,
            f"issues/{issue}/comments?sort=created&direction=asc",
            read=read,
            incomplete_error="prospective approval history incomplete",
            malformed_error="prospective approval history malformed",
        )
        candidates = [
            parsed
            for row in inventory
            if _map(row.get("user")).get("id") == owner_id
            and _map(row.get("user")).get("login") == owner.get("login")
            and _map(row.get("user")).get("type") == "User"
            and row.get("performed_via_github_app") is None
            and (parsed := parse_same_account_prospective_receipt(row.get("body"))) is not None
            and (parsed.issue_number, parsed.default_revision) == (issue, current_revision)
        ]
        if len(candidates) != 1:
            return None
        candidate = candidates[0]
        target = _current_target(
            get,
            repository=repository,
            issue=issue,
            pr_number=candidate.pull_request,
            change=candidate.change,
            parent=candidate.parent_sha,
            default_revision=current_revision,
        )
        if target is None:
            return None
        source = WorkerRequest(issue, target.role, target.route)
        carrier = qualify_implementation_carrier(
            repository=repository,
            token=token,
            read=read,
            source=source,
            change=target.change,
            pr_number=target.pull_request,
            current_revision=current_revision,
        )
        # Reconciliation-required proves identity, not write authority. The
        # independently approved subject must still pass exact native proof.
        if carrier.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"} or (
            carrier.repository,
            carrier.issue_number,
            carrier.change,
            carrier.action,
            carrier.pr_number,
            carrier.branch,
            carrier.head_sha,
            carrier.default_branch,
            carrier.default_revision,
        ) != (
            repository,
            issue,
            target.change,
            source.action,
            target.pull_request,
            target.ref.removeprefix("refs/heads/"),
            target.parent,
            default_branch,
            current_revision,
        ):
            return None
        completion = qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=current_revision,
            read=read,
        )
        history = _read_prospective_accepted_audit(
            get,
            inventory,
            completion,
            target=target,
            request=candidate.accepted_request_id,
            accepted_digest=candidate.accepted_digest,
        )
        if history is None or completion.accepted_record is None:
            return None
        audit, _exception = history
        approved = read_native_reserved_prospective_approval(
            event,
            target=target,
            audit=audit,
            token=token,
            read=read,
        )
        if approved is None or (
            approved.subject.normalization_sha,
            approved.subject.target_sha,
        ) != (candidate.normalization_sha, candidate.target_sha):
            return None
        if carrier.disposition == "RECONCILIATION_REQUIRED":
            prove_reviewed_forward_correction_objects(approved, token=token)
        return approved, completion.accepted_record
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def read_prospective_evidence(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    read: GitHubGet | None = None,
    qualify: HistoricalQualifier | None = None,
    independent_review: IndependentReviewQualifier | None = None,
    qualify_carrier: ImplementationCarrierQualifier = qualify_implementation_carrier,
) -> EvidenceObservation:
    """Build source types from the existing native endpoints and proof owner.

    Calling this never creates GitHub objects, applies or reclassifies the old
    operation, or implies independent review from a raw PR review state. The
    deployed baseline has no exact prospective-manifest review adapter.
    """
    from investment_strategy.issue_comment_bridge import (
        _github_json,
        qualify_application_completion,
    )

    api_get = _github_json if read is None else read
    canonical = qualify_application_completion if qualify is None else qualify
    raw_comment = _map(event.get("comment"))
    body = raw_comment.get("body")
    fields = PROSPECTIVE_CORRECTION_APPROVAL_WIRE.parse(body) if isinstance(body, str) else None
    comment_id = _positive(raw_comment.get("id"))
    if fields is None or comment_id is None or event.get("action") != "created":
        return EvidenceObservation("prospective-event-unqualified")
    issue, pr, request, review_id = (
        _decimal(fields[key])
        for key in ("Issue", "Repair-PR", "Accepted-Request-Comment", "Independent-Review-ID")
    )
    change, parent = fields["Change"], fields["Expected-Head"]
    reviewed_revision, manifest_digest = fields["Reviewed-Revision"], fields["Manifest-SHA256"]
    accepted_digest = fields["Accepted-Decision-SHA256"]
    if (
        issue is None
        or pr is None
        or request is None
        or review_id is None
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", change)
        or change == "unset"
        or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or not _SHA.fullmatch(parent)
        or not _SHA.fullmatch(current_revision)
        or fields["Default-Revision"] != current_revision
        or not _SHA.fullmatch(reviewed_revision)
        or not _DIGEST.fullmatch(manifest_digest)
        or not _DIGEST.fullmatch(accepted_digest)
    ):
        return EvidenceObservation("prospective-event-unqualified")

    def get(path: str) -> object:
        return api_get(repository, token, path)

    def current() -> CurrentCorrectionTarget | None:
        return _current_target(
            get,
            repository=repository,
            issue=issue,
            pr_number=pr,
            change=change,
            parent=parent,
            default_revision=current_revision,
        )

    def carrier_is_current(target: CurrentCorrectionTarget) -> bool:
        decision = qualify_carrier(
            repository=repository,
            token=token,
            read=api_get,
            source=WorkerRequest(issue, target.role, target.route),
            change=target.change,
            pr_number=pr,
            current_revision=current_revision,
        )
        return decision.qualified and (
            decision.repository,
            decision.issue_number,
            decision.change,
            decision.action,
            decision.pr_number,
            decision.branch,
            decision.head_sha,
            decision.default_branch,
            decision.default_revision,
        ) == (
            target.repository,
            target.issue,
            target.change,
            target.route,
            target.pull_request,
            target.ref.removeprefix("refs/heads/"),
            target.parent,
            target.default_branch,
            target.default_revision,
        )

    try:
        target = current()
        if target is None or not carrier_is_current(target):
            return EvidenceObservation("prospective-target-unqualified")
        native = _map(get(f"issues/comments/{comment_id}"))
        if not native:
            return EvidenceObservation("prospective-event-unqualified")
        inventory = github_paginated_mappings(
            repository,
            token,
            f"issues/{issue}/comments?sort=created&direction=asc",
            read=api_get,
            incomplete_error="prospective comments incomplete",
            malformed_error="prospective comments malformed",
        )
        completion = canonical(
            repository,
            token,
            source=WorkerRequest(issue, target.role, target.route),
            current_revision=current_revision,
            read=api_get,
        )
        history = _read_prospective_accepted_audit(
            get,
            inventory,
            completion,
            target=target,
            request=request,
            accepted_digest=accepted_digest,
        )
        if history is None:
            return EvidenceObservation("historical-accepted-ordinal-unqualified")
        audit, exception = history

        review = (
            None
            if independent_review is None
            else independent_review(
                repository,
                token,
                target=target,
                review_id=review_id,
                reviewed_revision=reviewed_revision,
                manifest_sha256=manifest_digest,
                read=api_get,
            )
        )
        if review is None:
            return EvidenceObservation("independent-manifest-review-unqualified")
        if current() != target or not carrier_is_current(target):
            return EvidenceObservation("prospective-target-unqualified")
        source = verify_prospective_source(
            event,
            native_comment=_map(get(f"issues/comments/{comment_id}")),
            issue_comment_inventory=inventory,
            audit=audit,
            review=review,
            target=target,
        )
        if source is None:
            return EvidenceObservation("prospective-source-unqualified")
        return EvidenceObservation(
            "qualified-prospective-source",
            ProspectiveEvidence(source, target, exception),
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return EvidenceObservation("prospective-source-read-unavailable")


def apply_verified_prospective_source(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    independent_review: IndependentReviewQualifier | None = None,
    apply: Callable[[ProspectiveEvidence], int] | None = None,
) -> int:
    """Handoff in the existing serialized Application, only from verified source."""
    observed = read_prospective_evidence(
        event,
        repository=repository,
        token=token,
        current_revision=current_revision,
        independent_review=independent_review,
    )
    if observed.evidence is None:
        print(f"NO_WRITE: {observed.reason}")
        return 1
    if apply is None:
        print("NO_WRITE: prospective-nested-writer-unavailable")
        return 1
    return apply(observed.evidence)
