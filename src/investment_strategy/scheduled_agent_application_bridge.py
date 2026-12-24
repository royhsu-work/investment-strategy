"""Fresh repository-authorized ingress for Scheduled Agent effect application."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import sys
import time
import traceback
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Never, TypedDict, cast
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    from investment_strategy.issue_comment_bridge import FreshMarkerAdmission


from investment_strategy.scheduled_agent_action_model import (
    Action as ModelAction,
)
from investment_strategy.scheduled_agent_action_model import (
    ApplicationRejection,
    ApplicationRejectionKind,
    BoundedActionResult,
    ResultKind,
    TypedResult,
    next_action,
    role_for,
)
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
    _historical_carriers,
    canonical_implementation_branch,
    current_reviewed_implementation_head,
    qualify_change_carrier,
    qualify_implementation_carrier,
    qualify_supersession_branch,
)
from investment_strategy.scheduled_agent_application_materialization import (
    MaterializationProof,
    MaterializationRequest,
    _materialize_implementation_target,
    find_materialization_payload,
    materialization_requires_validation,
    observe_materialization_target,
    prove_forward_correction_materialization,
    prove_materialization,
    prove_repaired_initial_test_save,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    CarrierRequired,
    GitHubWriteObservation,
    QualifiedCarrierPlan,
    SettledMergeCarrier,
    carrier_plan_document,
    carrier_pr_identity,
    exact_merge_commit_matches,
    github_comment_has_app_provenance,
    github_complete_job_inventory,
    github_complete_run_jobs,
    github_original_request_matches,
    github_paginated_mappings,
    github_read_bytes_with_retry,
    github_repository_api_url,
    github_run_artifact_identity,
    github_run_artifact_inventory,
    github_write_bytes,
    observe_github_writes,
    read_github_artifact_bytes,
)
from investment_strategy.scheduled_agent_checkin import (
    checkin_title,
    is_runtime_checkin_issue,
    parse_checkin_day,
    taipei_day,
)
from investment_strategy.scheduled_agent_effect_contract import (
    EvidenceTarget,
    consequence_spec_for,
)
from investment_strategy.scheduled_agent_effects import (
    GITHUB_MUTATION_KIND,
    ApplicationDecisionRecord,
    ApplyResult,
    EffectBatch,
    EffectRecoveryEvidence,
    GitHubEffectAdapter,
    StagedEffect,
    _archive_branch,
    _archive_ref,
    _implementation_development_save,
    _references_issue,
    _source_branch,
    archive_branch_matches_current_source,
    archive_branch_source_status,
    archive_pr_identity_matches,
    consequence_postconditions_complete,
    derived_transition_effect,
    formal_application_correlation,
    merged_pr_readiness_complete,
    parse_application_decision,
    parse_effect_batch,
    persist_native_application_evidence_comment,
)
from investment_strategy.scheduled_agent_formal_qualification import (
    build_qualification_input,
    qualify_current_formal_consequence,
)
from investment_strategy.scheduled_agent_formal_result import (
    FormalLifecycleEvent,
    archive_reviewed_tree_claim,
    parse_formal_result,
    reviewed_default_revision,
    reviewed_integration_tree,
)
from investment_strategy.scheduled_agent_forward_correction_human import (
    HistoricalCorrectionObservation,
    ReservedProspectiveApproval,
)
from investment_strategy.scheduled_agent_forward_correction_source import (
    AcceptedAudit,
    CurrentCorrectionTarget,
    valid_prospective_files,
)
from investment_strategy.scheduled_agent_merge_acceptance import (
    PreApplyGuard,
    archive_review_tree_matches,
    run_guarded_effect_application,
)
from investment_strategy.scheduled_agent_runtime import (
    WorkerRequest,
    acquire_current_github_preflight,
    is_github_actions_comment,
    normalize_github_issue,
)
from investment_strategy.scheduled_agent_validation_resource import (
    OpenSpecReviewTarget,
    ValidationResourceTarget,
    _prove_clean_diverged_openspec_target,
    openspec_review_needs_integration,
    openspec_review_projection_is_current,
    openspec_review_revision_applies,
)
from investment_strategy.scheduled_agent_wire import (
    APPLICATION_CONTINUATION_WIRE,
    EFFECT_REQUEST_WIRE,
    MACHINE_EFFECT_REQUEST_WIRE,
    RUNTIME_REPAIR_REQUEST_WIRE,
)
from investment_strategy.scheduled_agent_worker import (
    FindingScopeClarification,
    WorkerActionResult,
    parse_worker_result,
)
from investment_strategy.workflow_dispatch import (
    DispatchPreflight,
    ObservationProvenance,
    classify_dispatch,
)

APPLICATION_REQUEST_MARKER = "EFFECT_REQUEST"
APPLICATION_CONTINUATION_MARKER = "APPLICATION_CONTINUATION"
AUTHORIZATION_REVISION_PREFIX = "Authorization-Revision: "
DISPATCH_CORRELATION_PREFIX = "Dispatch-Correlation: "
WORKER_RESULT_B64_PREFIX = "Worker-Result-B64: "
ORIGINAL_REQUEST_COMMENT_PREFIX = "Original-Request-Comment: "
ACCEPTED_DECISION_SHA256_PREFIX = "Accepted-Decision-SHA256: "
PREDECESSOR_RUN_ID_PREFIX = "Predecessor-Run-ID: "
PREDECESSOR_RUN_ATTEMPT_PREFIX = "Predecessor-Run-Attempt: "
PREDECESSOR_JOB_ID_PREFIX = "Predecessor-Job-ID: "
PREDECESSOR_ARTIFACT_ID_PREFIX = "Predecessor-Artifact-ID: "
PREDECESSOR_ARTIFACT_DIGEST_PREFIX = "Predecessor-Artifact-Digest: "
FAILURE_EVIDENCE_SHA256_PREFIX = "Failure-Evidence-SHA256: "
RECOVERY_EPISODE_SHA256_PREFIX = "Recovery-Episode-SHA256: "
CONTINUATION_CORRELATION_PREFIX = "Continuation-Correlation: "
_CHATGPT_CONNECTOR_APP_SLUG = "chatgpt-codex-connector"
_SHA = re.compile(r"^[0-9a-f]{40}$")
_FORMAL_RESULT_MARKERS = frozenset({"ACTION_RESULT", "REVIEW_RESULT", "MERGE_RESULT"})
_CHANGE_LINE = re.compile(r"(?m)^Change:\s*([^\s]+)\s*$")
_ROUTING_LABEL_PREFIXES = ("agent:", "action:")
_FIRST_ACTIVATION_RESULT = "ready-for-openspec-review"
_ACTIVATION_OBSERVATION_ATTEMPTS = 5
_ACTIVATION_OBSERVATION_DELAY_SECONDS = 1.0
_RECOVERY_MARKER = "APPLICATION_RECOVERY"
_RECOVERY_REASON = "partial-first-activation"
_RECOVERY_SOURCE = ("lead", "propose-change")
_RECOVERY_TARGET = ("lead", "resolve-question")


@dataclass(frozen=True)
class ApplicationRequest:
    """One worker result bound only to the default-branch revision it observed."""

    authorization_revision: str
    raw_worker_result: str
    dispatch_correlation: str | None = None


@dataclass(frozen=True)
class ApplicationContinuationRequest:
    """A fresh transport trigger bound to one exact recovery transition."""

    issue_number: int
    original_request_comment_id: int
    accepted_decision_sha256: str
    predecessor_run_id: int
    predecessor_run_attempt: int
    predecessor_job_id: int
    predecessor_artifact_id: int
    predecessor_artifact_digest: str
    failure_evidence_sha256: str
    recovery_episode_sha256: str
    continuation_correlation: str


@dataclass(frozen=True)
class ApplicationRecoveryArtifact:
    """One exact run/job/artifact transition eligible for fresh continuation."""

    run_id: int
    run_attempt: int
    job_id: int
    artifact_id: int
    artifact_digest: str
    request_comment_id: int
    accepted_decision_sha256: str
    failure_evidence_sha256: str
    recovery_episode_sha256: str
    recovery_attempt: int
    continuation_eligible: bool
    document: Mapping[str, object]


@dataclass(frozen=True)
class ApplicationExceptionArtifact:
    """An actual failed-run exception, never a fabricated recovery checkpoint.

    This identity permits *only* a fresh, read-only accepted-intent proof to
    authorize a continuation. The exception message is not an effect outcome.
    """

    run_id: int
    run_attempt: int
    job_id: int
    artifact_id: int
    artifact_digest: str
    request_comment_id: int
    accepted_decision_sha256: str
    failure_evidence_sha256: str
    recovery_episode_sha256: str
    document: Mapping[str, object]


@dataclass
class ApplicationExceptionContext:
    """Invocation-local observations, never routing or continuation authority."""

    repository: str | None = None
    token: str | None = None
    revision: str | None = None
    source: WorkerRequest | None = None
    change: str | None = None
    request_comment_id: int | None = None
    trigger_comment_id: int | None = None
    run_attempt: int = 1
    evidence_path: str | None = None
    stage: str = "application-bootstrap"


_APPLICATION_RECOVERY_ARTIFACT = "application-recovery-evidence"
_APPLICATION_RECOVERY_SCHEMA = "scheduled-agent-application-recovery/v1"
_MAX_APPLICATION_RECOVERY_BYTES = 65_536
_APPLICATION_EXCEPTION_ARTIFACTS = frozenset(
    {"application-execution-exception", "application-execution-exception.json"}
)


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _strict_positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def application_continuation_correlation(
    repository: str,
    issue_number: int,
    original_request_comment_id: int,
    accepted_decision_sha256: str,
    predecessor_run_id: int,
    predecessor_run_attempt: int,
    predecessor_job_id: int,
    predecessor_artifact_id: int,
    predecessor_artifact_digest: str,
    failure_evidence_sha256: str,
    recovery_episode_sha256: str,
) -> str:
    """Content-address one qualified predecessor-to-recovery transition."""

    if (
        "/" not in repository
        or _positive_int(issue_number) is None
        or _positive_int(original_request_comment_id) is None
        or _positive_int(predecessor_run_id) is None
        or _positive_int(predecessor_run_attempt) is None
        or _positive_int(predecessor_job_id) is None
        or _positive_int(predecessor_artifact_id) is None
        or re.fullmatch(r"[0-9a-f]{64}", accepted_decision_sha256) is None
        or re.fullmatch(r"sha256:[0-9a-f]{64}", predecessor_artifact_digest) is None
        or re.fullmatch(r"[0-9a-f]{64}", failure_evidence_sha256) is None
        or re.fullmatch(r"[0-9a-f]{64}", recovery_episode_sha256) is None
    ):
        raise ValueError("application continuation identity is invalid")
    material = "\n".join(
        (
            repository,
            str(issue_number),
            str(original_request_comment_id),
            accepted_decision_sha256,
            str(predecessor_run_id),
            str(predecessor_run_attempt),
            str(predecessor_job_id),
            str(predecessor_artifact_id),
            predecessor_artifact_digest,
            failure_evidence_sha256,
            recovery_episode_sha256,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def render_application_continuation_request(
    *,
    repository: str,
    issue_number: int,
    original_request_comment_id: int,
    accepted_decision_sha256: str,
    predecessor_run_id: int,
    predecessor_run_attempt: int,
    predecessor_job_id: int,
    predecessor_artifact_id: int,
    predecessor_artifact_digest: str,
    failure_evidence_sha256: str,
    recovery_episode_sha256: str,
) -> str:
    correlation = application_continuation_correlation(
        repository,
        issue_number,
        original_request_comment_id,
        accepted_decision_sha256,
        predecessor_run_id,
        predecessor_run_attempt,
        predecessor_job_id,
        predecessor_artifact_id,
        predecessor_artifact_digest,
        failure_evidence_sha256,
        recovery_episode_sha256,
    )
    return APPLICATION_CONTINUATION_WIRE.render(
        {
            "Issue": str(issue_number),
            "Original-Request-Comment": str(original_request_comment_id),
            "Accepted-Decision-SHA256": accepted_decision_sha256,
            "Predecessor-Run-ID": str(predecessor_run_id),
            "Predecessor-Run-Attempt": str(predecessor_run_attempt),
            "Predecessor-Job-ID": str(predecessor_job_id),
            "Predecessor-Artifact-ID": str(predecessor_artifact_id),
            "Predecessor-Artifact-Digest": predecessor_artifact_digest,
            "Failure-Evidence-SHA256": failure_evidence_sha256,
            "Recovery-Episode-SHA256": recovery_episode_sha256,
            "Continuation-Correlation": correlation,
        }
    )


def parse_application_continuation_request(
    body: str,
) -> ApplicationContinuationRequest | None:
    """Parse a strict transport bound to one exact recovery evidence transition."""

    fields = APPLICATION_CONTINUATION_WIRE.parse(body)
    if fields is None:
        return None
    try:
        issue_number = int(fields["Issue"])
        original_request_comment_id = int(fields["Original-Request-Comment"])
        predecessor_run_id = int(fields["Predecessor-Run-ID"])
        predecessor_run_attempt = int(fields["Predecessor-Run-Attempt"])
        predecessor_job_id = int(fields["Predecessor-Job-ID"])
        predecessor_artifact_id = int(fields["Predecessor-Artifact-ID"])
    except ValueError:
        return None
    accepted_decision_sha256 = fields["Accepted-Decision-SHA256"]
    predecessor_artifact_digest = fields["Predecessor-Artifact-Digest"]
    failure_evidence_sha256 = fields["Failure-Evidence-SHA256"]
    recovery_episode_sha256 = fields["Recovery-Episode-SHA256"]
    continuation_correlation = fields["Continuation-Correlation"]
    integer_pairs = (
        (fields["Issue"], issue_number),
        (fields["Original-Request-Comment"], original_request_comment_id),
        (fields["Predecessor-Run-ID"], predecessor_run_id),
        (fields["Predecessor-Run-Attempt"], predecessor_run_attempt),
        (fields["Predecessor-Job-ID"], predecessor_job_id),
        (fields["Predecessor-Artifact-ID"], predecessor_artifact_id),
    )
    if any(_positive_int(value) is None or raw != str(value) for raw, value in integer_pairs):
        return None
    if (
        re.fullmatch(r"[0-9a-f]{64}", accepted_decision_sha256) is None
        or re.fullmatch(r"sha256:[0-9a-f]{64}", predecessor_artifact_digest) is None
        or re.fullmatch(r"[0-9a-f]{64}", failure_evidence_sha256) is None
        or re.fullmatch(r"[0-9a-f]{64}", recovery_episode_sha256) is None
        or re.fullmatch(r"[0-9a-f]{64}", continuation_correlation) is None
    ):
        return None
    return ApplicationContinuationRequest(
        issue_number=issue_number,
        original_request_comment_id=original_request_comment_id,
        accepted_decision_sha256=accepted_decision_sha256,
        predecessor_run_id=predecessor_run_id,
        predecessor_run_attempt=predecessor_run_attempt,
        predecessor_job_id=predecessor_job_id,
        predecessor_artifact_id=predecessor_artifact_id,
        predecessor_artifact_digest=predecessor_artifact_digest,
        failure_evidence_sha256=failure_evidence_sha256,
        recovery_episode_sha256=recovery_episode_sha256,
        continuation_correlation=continuation_correlation,
    )


@dataclass(frozen=True)
class ApplicationPlan:
    """Validated application input or an unrelated-comment no-op."""

    should_apply: bool
    source: WorkerRequest | None = None
    raw_worker_result: str | None = None
    change: str | None = None
    request_comment_id: int | None = None
    pending_continuation: bool = False
    pending_application_correlation: str | None = None


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _as_mapping(value: object) -> Mapping[str, object] | None:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else None


def _trusted_connector_comment(comment: Mapping[str, object], repository_owner: str) -> bool:
    return github_comment_has_app_provenance(
        comment, actor=repository_owner, app_slug=_CHATGPT_CONNECTOR_APP_SLUG
    )


def parse_application_request(body: str) -> ApplicationRequest | None:
    """Parse the bounded effect ingress and optional machine correlation."""

    if body.split("\n", 1)[0] != APPLICATION_REQUEST_MARKER:
        return None
    fields = MACHINE_EFFECT_REQUEST_WIRE.parse(body)
    if fields is None:
        fields = EFFECT_REQUEST_WIRE.parse(body)
    if fields is None:
        raise ValueError(
            "EFFECT_REQUEST must contain exactly three lines or the four-line machine form; "
            "fields, order, or framing are invalid"
        )
    authorization_revision = fields["Authorization-Revision"]
    dispatch_correlation = fields.get("Dispatch-Correlation")
    if dispatch_correlation is not None and not re.fullmatch(r"[0-9a-f]{64}", dispatch_correlation):
        raise ValueError("EFFECT_REQUEST dispatch correlation is invalid")
    encoded_result = fields["Worker-Result-B64"]
    if _SHA.fullmatch(authorization_revision) is None or not encoded_result:
        raise ValueError("EFFECT_REQUEST authorization identity is invalid")
    if encoded_result != encoded_result.strip():
        raise ValueError("EFFECT_REQUEST worker result must be trimmed")
    try:
        raw_worker_result = base64.b64decode(encoded_result.encode("ascii"), validate=True).decode(
            "utf-8"
        )
        decoded = json.loads(raw_worker_result)
    except (UnicodeEncodeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise ValueError("EFFECT_REQUEST worker result is not valid base64 JSON") from exc
    if not isinstance(decoded, Mapping):
        raise ValueError("EFFECT_REQUEST worker result must decode to a JSON object")
    return ApplicationRequest(
        authorization_revision=authorization_revision,
        raw_worker_result=raw_worker_result,
        dispatch_correlation=dispatch_correlation,
    )


def render_application_request(
    request: ApplicationRequest,
    *,
    source: WorkerRequest | None = None,
    authorized_change: str | None = None,
) -> str:
    """Preflight typed worker input and round-trip the canonical request wire.

    Production callers provide the machine-owned source/Change.  Legacy fully
    identified results can supply a syntactic fallback to validate the wire,
    never to grant repository authorization or accepted-intent authority.
    """

    if source is None:
        source = _claimed_source(request.raw_worker_result)
    if source is None:
        raise ValueError("application request source is required for typed preflight")
    if authorized_change is None:
        try:
            decoded = json.loads(request.raw_worker_result)
        except json.JSONDecodeError as exc:
            raise ValueError("application request worker result is invalid JSON") from exc
        if not isinstance(decoded, Mapping) or not isinstance(decoded.get("change"), str):
            raise ValueError("application request authorized Change is required")
        authorized_change = cast(str, decoded["change"])
    parse_worker_result(request.raw_worker_result, source, authorized_change=authorized_change)

    return _render_accepted_application_wire(request)


def canonicalize_raw_worker_result(
    *,
    body: str,
    source: WorkerRequest,
    authorized_change: str,
    repository: str,
    current_revision: str,
) -> ApplicationRequest:
    """Construct a typed internal envelope from one external raw comment.

    Caller must separately qualify the original immutable GitHub event, its
    actor and the complete current machine dispatch. The generated wire is
    never a second GitHub comment or an independently authorized request.
    """

    marker = "WORKER_RESULT\n"
    if not body.startswith(marker):
        raise ValueError("WORKER_RESULT marker or newline is invalid")
    raw = body[len(marker) :]
    if not raw.strip():
        raise ValueError("WORKER_RESULT JSON body is empty")

    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields: dict[str, object] = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("WORKER_RESULT contains duplicate JSON fields")
            fields[key] = value
        return fields

    try:
        decoder = json.JSONDecoder(object_pairs_hook=unique_fields)
        stripped = raw.lstrip()
        parsed, end = decoder.raw_decode(stripped)
    except json.JSONDecodeError as exc:
        raise ValueError("WORKER_RESULT body is invalid JSON") from exc
    suffix = stripped[end:]
    if (
        not isinstance(parsed, Mapping)
        or any(character not in " \t\r\n" for character in suffix)
        or suffix.count("\n") > 1
    ):
        raise ValueError("WORKER_RESULT must contain exactly one JSON object")
    allowed_fields = {
        "issue_number",
        "role",
        "action",
        "change",
        "result_kind",
        "evidence_ref",
        "result_content",
        "requested_effects",
        "reviewed_task_ids",
        "finding_scope_clarification",
    }
    if set(parsed) - allowed_fields:
        raise ValueError("WORKER_RESULT contains unknown JSON fields")
    raw = raw[:-1] if raw.endswith("\n") else raw
    if source.role == "reviewer":
        worker = parse_worker_result(raw, source, authorized_change=authorized_change)
        if _formal_result_body(worker, source=source) is not None:
            raise ValueError("WORKER_RESULT must not supply an application-owned review projection")
    request = ApplicationRequest(
        authorization_revision=current_revision,
        raw_worker_result=raw,
        dispatch_correlation=dispatch_correlation_for(repository, source, current_revision),
    )
    envelope = render_application_request(
        request,
        source=source,
        authorized_change=authorized_change,
    )
    parsed_request = parse_application_request(envelope)
    if parsed_request != request:
        raise ValueError("WORKER_RESULT application envelope round-trip failed")
    return parsed_request


def _render_accepted_application_wire(request: ApplicationRequest) -> str:
    """Only reconstruct already ACCEPTED immutable intent transport without preflight.

    Accepted semantic intent is not itself a fresh untrusted typed worker
    result; it is covered by its earlier qualified application decision. The
    initial emitter must always call the strict public renderer instead.
    """

    encoded = base64.b64encode(request.raw_worker_result.encode("utf-8")).decode("ascii")
    fields = {
        "Authorization-Revision": request.authorization_revision,
        "Worker-Result-B64": encoded,
    }
    if request.dispatch_correlation is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", request.dispatch_correlation):
            raise ValueError("application request dispatch correlation is invalid")
        fields["Dispatch-Correlation"] = request.dispatch_correlation
        contract = MACHINE_EFFECT_REQUEST_WIRE
    else:
        contract = EFFECT_REQUEST_WIRE
    body = contract.render(fields)
    if parse_application_request(body) != request:
        raise ValueError("application request renderer/parser contract mismatch")
    return body


def dispatch_correlation_for(
    repository: str,
    source: WorkerRequest,
    authorization_revision: str,
) -> str:
    """Derive the opaque carry-forward for one exact machine dispatch."""

    if "/" not in repository or _SHA.fullmatch(authorization_revision) is None:
        raise ValueError("dispatch correlation identity is invalid")
    canonical = "\x00".join(
        (
            repository,
            authorization_revision,
            str(source.issue_number),
            source.role,
            source.action,
        )
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _claimed_source(raw_worker_result: str) -> WorkerRequest | None:
    try:
        decoded = json.loads(raw_worker_result)
    except json.JSONDecodeError as exc:
        raise ValueError("EFFECT_REQUEST worker result is not valid JSON") from exc
    if not isinstance(decoded, Mapping):
        raise ValueError("EFFECT_REQUEST worker result must be a JSON object")
    identity = (decoded.get("issue_number"), decoded.get("role"), decoded.get("action"))
    if all(value is None for value in identity):
        return None
    issue_number, role, action = identity
    if (
        _positive_int(issue_number) is None
        or not isinstance(role, str)
        or not isinstance(action, str)
    ):
        raise ValueError("EFFECT_REQUEST worker source identity is invalid")
    return WorkerRequest(cast(int, issue_number), role, action)


def _preflight_change(preflight: DispatchPreflight, source: WorkerRequest) -> str | None:
    matching = tuple(
        issue for issue in preflight.issues if issue.issue_number == source.issue_number
    )
    if len(matching) != 1 or matching[0].routing != (source.role, source.action):
        return None
    return matching[0].change


def _without_application_correlation(body: str) -> str:
    """Normalize worker/formal bodies for exact replay identity."""

    return "\n".join(
        line for line in body.splitlines() if not line.startswith("Application-Correlation:")
    )


def _pending_application_correlation(
    *,
    raw_worker_result: str,
    source: WorkerRequest | None,
    preflight: DispatchPreflight,
    repository: str,
    token: str,
    current_revision: str,
) -> str | None:
    """Find one already-persisted formal result that can finish this application."""

    if source is None:
        return None

    enumeration = preflight.enumeration
    matching = tuple(
        issue for issue in preflight.issues if issue.issue_number == source.issue_number
    )
    decision = classify_dispatch(preflight)
    if (
        decision.disposition != "FAIL_CLOSED"
        or decision.reason != "observations-unqualified"
        or preflight.human_authorized is not True
        or enumeration.incomplete_results
        or not enumeration.exhausted
        or enumeration.source_total_count is None
        or enumeration.observed_count != enumeration.source_total_count
        or len({issue.issue_number for issue in preflight.issues}) != len(preflight.issues)
        or len(matching) != 1
        or matching[0].current_state_provenance is not ObservationProvenance.INDETERMINATE
        or matching[0].state != "open"
        or matching[0].routing != (source.role, source.action)
    ):
        return None
    if any(
        issue.current_state_provenance is not ObservationProvenance.QUALIFIED
        for issue in preflight.issues
        if issue.issue_number != source.issue_number
    ):
        return None

    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.state != "open"
        or observation.routing != (source.role, source.action)
    ):
        return None

    try:
        worker_result = parse_worker_result(
            raw_worker_result,
            source,
            authorized_change=matching[0].change,
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if worker_result.change in {"", "unset"}:
        return None
    formal_body = _formal_result_body(worker_result, source=source)
    if formal_body is None:
        return None
    worker_revision = _field(formal_body, "Revision")
    worker_default_revision = _field(formal_body, "Default-Branch-Revision")
    if (
        worker_revision is None
        or worker_default_revision is None
        or _SHA.fullmatch(worker_revision) is None
        or _SHA.fullmatch(worker_default_revision) is None
        # Result revision identifies the reviewed work product; the default-branch
        # revision identifies the authorization snapshot. They are independent
        # identities and must not be collapsed into one SHA.
    ):
        return None
    authorization_ancestry: tuple[tuple[str, str], ...] = ()
    if worker_default_revision != current_revision:
        if not _authorization_revision_is_ancestor(
            repository,
            token,
            worker_default_revision,
            current_revision,
        ):
            return None
        authorization_ancestry = ((worker_default_revision, current_revision),)
    # A formal result may already be durable while its derived successor
    # was not.  First-activation recovery still requires its exact validation
    # materialization; ordinary formal results can resume from the persisted
    # result itself and re-run the existing application-owned successor guard.
    materializations = _materialization_effects(
        raw_worker_result,
        source,
        change=matching[0].change,
    )
    if len(materializations) > 1:
        return None
    if materializations:
        materialization = find_materialization_payload(materializations[0], source)
        if (
            materialization is None
            or materialization.expected_change != worker_result.change
            or not materialization_requires_validation(materialization, source)
        ):
            return None

    typed = worker_result.typed_result
    expected_result_kind = typed.result.kind.value
    try:
        successor = next_action(typed.action, typed.result)
    except (TypeError, ValueError):
        return None
    expected_terminal = successor is None
    expected_routing = None if successor is None else (role_for(successor).value, successor.value)
    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created",
    )
    lifecycle = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/timeline",
    )
    worker_body = _without_application_correlation(formal_body)
    candidates: list[tuple[Mapping[str, object], FormalLifecycleEvent]] = []
    for comment in comments:
        event = parse_formal_result(comment, current_revision=current_revision)
        if (
            event is None
            or not event.valid
            or event.issue_number != source.issue_number
            or event.change != worker_result.change
            or event.role != source.role
            or event.action != source.action
            or event.result_kind != expected_result_kind
            or event.revision != worker_revision
            or event.default_branch_revision != worker_default_revision
            or event.successor != expected_routing
            or event.terminal != expected_terminal
            or event.application_correlation is None
            or _without_application_correlation(cast(str, comment.get("body", ""))) != worker_body
        ):
            continue
        candidates.append((comment, event))
    if len(candidates) != 1:
        return None
    _comment, candidate = candidates[0]
    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=worker_result.change,
        state=observation.state,
        current_routing=observation.routing,
        comments=comments,
        current_revision=current_revision,
        mode="pending",
        expected_routing=expected_routing,
        expected_terminal=expected_terminal,
        source_routing=(source.role, source.action),
        expected_result_kind=expected_result_kind,
        expected_application_correlation=candidate.application_correlation,
        lifecycle_events=lifecycle,
        authorization_ancestry=authorization_ancestry,
    )
    if current_revision is not None:
        ancestry = list(authorization_ancestry)
        for recovery in qualification.recovery_events:
            historical_revision = recovery.default_branch_revision
            if (
                not recovery.valid
                or historical_revision is None
                or historical_revision == current_revision
                or (historical_revision, current_revision) in ancestry
            ):
                continue
            if _authorization_revision_is_ancestor(
                repository,
                token,
                historical_revision,
                current_revision,
            ):
                ancestry.append((historical_revision, current_revision))
        if tuple(ancestry) != authorization_ancestry:
            qualification = replace(
                qualification,
                authorization_ancestry=tuple(ancestry),
            )
    if not qualify_current_formal_consequence(qualification).qualified:
        from investment_strategy.issue_comment_bridge import (
            observe_unrouted_openspec_review_for_qualification,
        )

        qualification = observe_unrouted_openspec_review_for_qualification(
            repository, token, qualification, comments=comments, read=_github_json
        )
        if not qualify_current_formal_consequence(qualification).qualified:
            return None
    return candidate.application_correlation


def plan_application(
    *,
    event: Mapping[str, object],
    request: ApplicationRequest,
    preflight: DispatchPreflight,
    repository: str,
    current_revision: str,
    token: str | None = None,
    allow_descendant_resume: bool = False,
    allow_accepted_request_mutation: bool = False,
    accepted_intent: ApplicationDecisionRecord | None = None,
    accepted_request_comment_id: int | None = None,
    allow_raw_result_transport: bool = False,
    raw_shard_qualified: bool = False,
) -> ApplicationPlan:
    """Freshly derive the only legal source Issue/Action/Role from the repository."""

    if "/" not in repository or _SHA.fullmatch(current_revision) is None:
        raise ValueError("repository and current revision are required")
    if request.authorization_revision != current_revision and (
        not allow_descendant_resume
        or not _authorization_revision_is_ancestor(
            repository,
            os.environ.get("GITHUB_TOKEN", "") if token is None else token,
            request.authorization_revision,
            current_revision,
        )
    ):
        raise ValueError("EFFECT_REQUEST authorization revision is stale")

    issue = _as_mapping(event.get("issue"))
    event_comment = _as_mapping(event.get("comment"))
    if event.get("action") != "created" or issue is None or event_comment is None:
        return ApplicationPlan(False)
    if "pull_request" in issue or not is_runtime_checkin_issue(issue):
        return ApplicationPlan(False)

    body = event_comment.get("body")
    raw_matches = (
        allow_raw_result_transport
        and isinstance(body, str)
        and body.startswith("WORKER_RESULT\n")
        and body[len("WORKER_RESULT\n") :].removesuffix("\n") == request.raw_worker_result
    )
    if raw_matches and not raw_shard_qualified:
        raise ValueError("new WORKER_RESULT has no verified current-shard source")
    if not isinstance(body, str) or (
        not allow_accepted_request_mutation
        and not raw_matches
        and parse_application_request(body) != request
    ):
        raise ValueError("EFFECT_REQUEST event body does not match parsed request")
    repository_owner = repository.split("/", 1)[0]
    if not _trusted_connector_comment(event_comment, repository_owner):
        raise ValueError("EFFECT_REQUEST must originate from the configured ChatGPT connector")
    event_comment_id = _positive_int(event_comment.get("id"))
    if event_comment_id is None:
        raise ValueError("EFFECT_REQUEST event comment id is invalid")
    request_comment_id = event_comment_id

    if accepted_intent is not None and accepted_intent.disposition == "ACCEPTED":
        # After ACCEPT, the immutable intent—not the current semantic
        # frontier—owns continuation.  The current frontier may already be
        # the derived successor and therefore has a different correlation.
        if accepted_request_comment_id is not None:
            if accepted_request_comment_id != accepted_intent.request_comment_id:
                raise ValueError("accepted application intent request identity is invalid")
            request_comment_id = accepted_request_comment_id
        if accepted_intent.request_comment_id != request_comment_id:
            raise ValueError("accepted application intent request identity is invalid")
        accepted_source = WorkerRequest(
            accepted_intent.issue_number,
            accepted_intent.role,
            accepted_intent.action,
        )
        claimed = _claimed_source(accepted_intent.raw_worker_result)
        if claimed is not None and claimed != accepted_source:
            raise ValueError("accepted application intent worker source is invalid")
        current_dispatch = classify_dispatch(preflight)
        return ApplicationPlan(
            should_apply=True,
            source=accepted_source,
            raw_worker_result=accepted_intent.raw_worker_result,
            change=accepted_intent.change,
            request_comment_id=request_comment_id,
            pending_continuation=(
                current_dispatch.disposition == "FAIL_CLOSED"
                and current_dispatch.reason == "observations-unqualified"
            ),
        )

    claimed = _claimed_source(request.raw_worker_result)
    decision = classify_dispatch(preflight)
    if (
        decision.disposition != "AUTHORIZE"
        or decision.selected_issue_id is None
        or decision.selected_routing is None
    ):
        continuation_source = claimed
        if continuation_source is None and accepted_intent is not None:
            continuation_source = WorkerRequest(
                accepted_intent.issue_number,
                accepted_intent.role,
                accepted_intent.action,
            )
        continuation_change = (
            accepted_intent.change
            if accepted_intent is not None and continuation_source is not None
            else None
        )
        pending_correlation = _pending_application_correlation(
            raw_worker_result=request.raw_worker_result,
            source=continuation_source,
            preflight=preflight,
            repository=repository,
            token=os.environ.get("GITHUB_TOKEN", "") if token is None else token,
            current_revision=current_revision,
        )
        if pending_correlation is None:
            raise ValueError("EFFECT_REQUEST has no current AUTHORIZE dispatch")
        if continuation_source is None:
            raise ValueError("EFFECT_REQUEST machine source is unavailable")
        if continuation_change is None:
            continuation_change = _preflight_change(preflight, continuation_source)
        if continuation_change is None:
            raise ValueError("EFFECT_REQUEST current Change is unavailable")
        return ApplicationPlan(
            should_apply=True,
            source=continuation_source,
            raw_worker_result=request.raw_worker_result,
            change=continuation_change,
            request_comment_id=request_comment_id,
            pending_continuation=True,
            pending_application_correlation=pending_correlation,
        )
    selected_role, selected_action = decision.selected_routing
    source = WorkerRequest(decision.selected_issue_id, selected_role, selected_action)
    if claimed is not None and claimed != source:
        raise ValueError("EFFECT_REQUEST worker source does not match fresh repository Action")
    change = _preflight_change(preflight, source)
    if change is None:
        raise ValueError("EFFECT_REQUEST current Change is unavailable")
    if request.dispatch_correlation is not None:
        expected_correlation = dispatch_correlation_for(
            repository,
            source,
            request.authorization_revision,
        )
        if request.dispatch_correlation != expected_correlation:
            raise ValueError(
                "EFFECT_REQUEST dispatch correlation does not match fresh repository Action"
            )
    if accepted_intent is not None and (
        accepted_intent.issue_number != source.issue_number
        or accepted_intent.role != source.role
        or accepted_intent.action != source.action
    ):
        raise ValueError("accepted application intent does not match fresh repository Action")
    return ApplicationPlan(
        should_apply=True,
        source=source,
        raw_worker_result=request.raw_worker_result,
        change=change,
        request_comment_id=request_comment_id,
    )


def _github_json(
    repository: str,
    token: str,
    api_path: str,
    *,
    method: str = "GET",
    payload: Mapping[str, object] | None = None,
    allow_not_found: bool = False,
) -> object:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        github_repository_api_url(repository, api_path),
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    # GET retries share one transport contract with the source Issue reader;
    # writes remain one-shot because a lost response makes outcome unknown.
    if method == "GET":
        try:
            raw = github_read_bytes_with_retry(
                request,
                open_request=urlopen,  # noqa: S310 - trusted GitHub API host
                wait=time.sleep,
            )
        except HTTPError as exc:
            if allow_not_found and exc.code == 404:
                return None
            raise
    else:
        raw = github_write_bytes(request, api_path=api_path, open_request=urlopen)
    return None if not raw else json.loads(raw.decode("utf-8"))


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


def _application_decision_for_request(
    *,
    repository: str,
    token: str,
    issue_number: int,
    request_comment_id: int,
    request_body: str,
) -> ApplicationDecisionRecord | None:
    """Return the one durable decision for an exact request identity.

    The request comment is mutable transport.  Its body hash is useful for
    diagnosing an edit, but it cannot be required to resume an already
    accepted intent: doing so would turn an interruption/edit boundary into a
    semantic replay opportunity.  The source Issue and request comment id are
    the durable lookup key; the accepted record's immutable worker payload is
    the only payload used for continuation.
    """

    matches = _application_decisions_for_request_id(
        repository=repository,
        token=token,
        issue_number=issue_number,
        request_comment_id=request_comment_id,
    )
    if len(matches) != 1:
        return None
    record = matches[0]
    if record.disposition not in {"ACCEPTED", "REJECTED"}:
        return None
    return record


def _find_application_decision_from_current_frontier(
    *,
    repository: str,
    token: str,
    request_comment_id: int,
    preflight: DispatchPreflight,
) -> ApplicationDecisionRecord | None:
    """Find one exact decision on the complete fresh workflow-Issue surface.

    The source Issue may be temporarily ``INDETERMINATE`` while an accepted
    formal result is already durable but its derived routing projection is not.
    That observation cannot authorize new semantic work, but it must not hide
    the immutable accepted owner from Phase-B recovery.  The preflight must
    still be a complete, duplicate-free enumeration; every source candidate is
    read by the exact request comment id and multiple matches fail closed.
    """

    enumeration = preflight.enumeration
    if (
        enumeration.incomplete_results
        or not enumeration.exhausted
        or enumeration.source_total_count is None
        or enumeration.observed_count != enumeration.source_total_count
    ):
        raise ValueError("application decision source enumeration is incomplete")
    if preflight.human_authorized is not True:
        raise ValueError("application decision source lacks Human authority")
    issue_numbers = tuple(issue.issue_number for issue in preflight.issues)
    if len(issue_numbers) != len(set(issue_numbers)):
        raise ValueError("application decision source enumeration is ambiguous")

    matches: list[ApplicationDecisionRecord] = []
    for issue_number in issue_numbers:
        matches.extend(
            _application_decisions_for_request_id(
                repository=repository,
                token=token,
                issue_number=issue_number,
                request_comment_id=request_comment_id,
            )
        )
    if len(matches) > 1:
        raise ValueError("application decision identity is ambiguous")
    return None if not matches else matches[0]


def _application_decisions_for_request_id(
    *,
    repository: str,
    token: str,
    issue_number: int,
    request_comment_id: int,
) -> tuple[ApplicationDecisionRecord, ...]:
    """Read immutable decisions by request id without trusting mutable ingress text."""

    comments = _paged_github_list(
        repository,
        token,
        f"issues/{issue_number}/comments?sort=created&direction=asc",
    )
    matches: list[ApplicationDecisionRecord] = []
    for comment in comments:
        if not is_github_actions_comment(comment):
            continue
        record = parse_application_decision(comment.get("body"))
        if record is not None and record.request_comment_id == request_comment_id:
            matches.append(record)
    if len(matches) > 1:
        raise ValueError("application decision identity is ambiguous")
    return () if not matches else (matches[0],)


def _application_decision_comment_for_request(
    *,
    repository: str,
    token: str,
    issue_number: int,
    request_comment_id: int,
) -> tuple[ApplicationDecisionRecord, str] | None:
    """Return one exact decision record together with its immutable body."""

    comments = _paged_github_list(
        repository,
        token,
        f"issues/{issue_number}/comments?sort=created&direction=asc",
    )
    matches: list[tuple[ApplicationDecisionRecord, str]] = []
    for comment in comments:
        if not is_github_actions_comment(comment):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        record = parse_application_decision(body)
        if record is not None and record.request_comment_id == request_comment_id:
            matches.append((record, body))
    if len(matches) > 1:
        raise ValueError("application decision identity is ambiguous")
    return None if not matches else matches[0]


def _worker_semantic_projection(
    raw_worker_result: str, source: WorkerRequest, *, change: str
) -> tuple[BoundedActionResult, str, tuple[str, ...] | None, FindingScopeClarification | None]:
    """Use the canonical typed parser, not optional wire-field presence, as identity."""

    worker = parse_worker_result(raw_worker_result, source, authorized_change=change)
    return (
        worker.typed_result,
        worker.result_content,
        worker.reviewed_task_ids,
        worker.finding_scope_clarification,
    )


def _read_accepted_original_request(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    read: Callable[[str, str, str], object] | None = None,
    require_dispatch_correlation: bool = False,
    require_legacy_dispatch_correlation: bool = False,
) -> ApplicationRequest | None:
    """Normalize an exact immutable original under its ACCEPTED authority.

    Native WORKER_RESULT and historical EFFECT_REQUEST are ingress formats,
    not distinct semantic owners. Reconstruct only after exact body digest,
    actor and accepted identity checks; never use a current dispatch to
    manufacture historical authority.

    Legacy-only correlation preserves strict historical carrier proof without
    treating a raw result's internal envelope as a persisted source witness.
    """

    if record.disposition != "ACCEPTED" or (record.issue_number, record.role, record.action) != (
        source.issue_number,
        source.role,
        source.action,
    ):
        return None
    reader = _github_json if read is None else read
    comment = _as_mapping(reader(repository, token, f"issues/comments/{record.request_comment_id}"))
    body = None if comment is None else comment.get("body")
    if (
        comment is None
        or not isinstance(body, str)
        or not github_original_request_matches(comment, record, repository)
    ):
        return None
    if body.startswith("WORKER_RESULT\n"):
        # The generated internal envelope is not an independently persisted
        # dispatch-correlation witness for the stricter terminal-carrier proof.
        if require_dispatch_correlation:
            return None
        return canonicalize_raw_worker_result(
            body=body,
            source=source,
            authorized_change=record.change,
            repository=repository,
            current_revision=record.authorization_revision,
        )
    original = parse_application_request(body)
    if original is None or original.authorization_revision != record.authorization_revision:
        return None
    if original.dispatch_correlation is None:
        if (
            require_dispatch_correlation
            or require_legacy_dispatch_correlation
            or _claimed_source(original.raw_worker_result) != source
        ):
            return None
    elif original.dispatch_correlation != dispatch_correlation_for(
        repository, source, original.authorization_revision
    ):
        return None
    return original


def _accepted_worker_result_for_continuation(
    *,
    accepted_intent: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    request_comment_id: int,
) -> str:
    """Recover one old mechanical manifest when an older decision stripped it."""

    try:
        existing = _materialization_effects(
            accepted_intent.raw_worker_result,
            source,
            change=accepted_intent.change,
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("accepted application intent is not parseable") from exc
    if existing:
        return accepted_intent.raw_worker_result
    if (
        source != WorkerRequest(source.issue_number, "lead", "propose-change")
        or accepted_intent.change != "unset"
        or accepted_intent.result_kind != _FIRST_ACTIVATION_RESULT
    ):
        return accepted_intent.raw_worker_result

    if request_comment_id != accepted_intent.request_comment_id:
        raise RuntimeError("accepted first activation request identity changed")
    original = _read_accepted_original_request(
        record=accepted_intent, source=source, repository=repository, token=token
    )
    if original is None:
        raise RuntimeError("accepted first activation mechanical request is unavailable")
    try:
        original_semantic = _worker_semantic_projection(
            original.raw_worker_result, source, change=accepted_intent.change
        )
        accepted_semantic = _worker_semantic_projection(
            accepted_intent.raw_worker_result, source, change=accepted_intent.change
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("accepted first activation worker result is invalid") from exc
    if (
        original_semantic[0].result.kind.value != _FIRST_ACTIVATION_RESULT
        or original_semantic != accepted_semantic
    ):
        raise RuntimeError("accepted first activation semantic intent does not match")
    materializations = _materialization_effects(
        original.raw_worker_result,
        source,
        change="unset",
    )
    if len(materializations) != 1:
        raise RuntimeError("accepted first activation mechanical manifest is unavailable")
    parsed = find_materialization_payload(materializations[0], source)
    if parsed is None or parsed.expected_change != "unset" or parsed.change in {"", "unset"}:
        raise RuntimeError("accepted first activation mechanical manifest is invalid")
    recovered = json.loads(accepted_intent.raw_worker_result)
    if not isinstance(recovered, dict):
        raise RuntimeError("accepted first activation semantic intent is invalid")
    recovered["requested_effects"] = [
        {
            "kind": GITHUB_MUTATION_KIND,
            "payload_json": json.dumps(dict(materializations[0]), sort_keys=True),
        }
    ]
    return json.dumps(recovered, sort_keys=True, separators=(",", ":"))


def _qualified_physical_original_accepted_effects(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    read: Callable[[str, str, str], object] | None = None,
    require_dispatch_correlation: bool = False,
) -> EffectBatch | None:
    """Read the immutable physical Original, not its mutable v2 projection.

    This is a read-only source-qualification owner. A non-unique or edited
    original is never evidence of zero writes or authority to replay.
    """

    original = _read_accepted_original_request(
        record=record,
        source=source,
        repository=repository,
        token=token,
        read=read,
        require_dispatch_correlation=require_dispatch_correlation,
    )
    if original is None:
        return None
    physical = parse_effect_batch(
        original.raw_worker_result, source, authorized_change=record.change
    )
    accepted = parse_effect_batch(record.raw_worker_result, source, authorized_change=record.change)
    if (
        physical.typed_result is None
        or accepted.typed_result is None
        or physical.typed_result.result.kind.value != record.result_kind
        or accepted.typed_result.result.kind.value != record.result_kind
        or _worker_semantic_projection(original.raw_worker_result, source, change=record.change)
        != _worker_semantic_projection(record.raw_worker_result, source, change=record.change)
    ):
        return None
    return physical


def _verified_zero_original_accepted_effects(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    read: Callable[[str, str, str], object] | None = None,
) -> bool:
    """Only a qualified physically empty Original proves zero Effects."""

    decoded = json.loads(record.raw_worker_result)
    if not isinstance(decoded, dict) or decoded.get("requested_effects") != []:
        return False
    physical = _qualified_physical_original_accepted_effects(
        record=record, source=source, repository=repository, token=token, read=read
    )
    return physical is not None and not physical.effects


def _github_timestamp(value: object) -> datetime:
    """Require a complete, timezone-aware GitHub creation timestamp."""

    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("new WORKER_RESULT source timestamp is unavailable")
    try:
        observed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("new WORKER_RESULT source timestamp is malformed") from exc
    if observed.tzinfo is None:
        raise ValueError("new WORKER_RESULT source timestamp has no timezone")
    return observed


def _shard_was_open_at_comment_creation(
    observed_issue: Mapping[str, object], created: datetime
) -> bool:
    """Permit rollover only when fresh closure evidence follows the source comment.

    The immutable issue_comment.created event proves the shard was OPEN when
    the comment was posted. A later GET/list can see CLOSED after rollover;
    requiring it to remain OPEN would strand a legitimate in-flight request.
    """

    state = observed_issue.get("state")
    if state == "open":
        return True
    if state != "closed":
        return False
    try:
        return _github_timestamp(observed_issue.get("closed_at")) > created
    except ValueError:
        return False


def _qualify_new_raw_result_shard(
    *,
    event_issue: Mapping[str, object],
    event_comment: Mapping[str, object],
    observed_comment: Mapping[str, object],
    observed_issue: Mapping[str, object],
    repository: str,
    token: str,
) -> None:
    """Authorize a *new* raw result only on its unique creation-day shard.

    Historical closed/open transport remains valid for an already ACCEPTED
    intent, which never calls this new-ingress qualifier on continuation.
    """

    created_at = observed_comment.get("created_at")
    if created_at != event_comment.get("created_at"):
        raise ValueError("new WORKER_RESULT creation timestamp changed")
    created = _github_timestamp(created_at)
    shard_created = _github_timestamp(observed_issue.get("created_at"))
    day = taipei_day(created)
    issue_number = _positive_int(observed_issue.get("number"))
    if (
        issue_number is None
        or shard_created > created
        or event_issue.get("state") != "open"
        or event_issue.get("number") != issue_number
        or event_issue.get("created_at") != observed_issue.get("created_at")
        or event_issue.get("title") != observed_issue.get("title")
        or not _shard_was_open_at_comment_creation(observed_issue, created)
        or observed_issue.get("title") != checkin_title(day)
    ):
        raise ValueError("new WORKER_RESULT was not created on its current-day shard")

    # This must be an all-state list. Open-only discovery would miss a duplicate
    # closed shard and could turn an ambiguous date into source authorization.
    issues = _paged_github_list(repository, token, "issues?state=all")
    day_shards = [issue for issue in issues if issue.get("title") == checkin_title(day)]
    matches = [issue for issue in issues if issue.get("number") == issue_number]
    if (
        len(day_shards) != 1
        or parse_checkin_day(day_shards[0]) != day
        or day_shards[0].get("number") != issue_number
        or len(matches) != 1
        or not _shard_was_open_at_comment_creation(matches[0], created)
        or matches[0].get("title") != observed_issue.get("title")
        or matches[0].get("created_at") != observed_issue.get("created_at")
    ):
        raise ValueError("new WORKER_RESULT creation-day shard is not uniquely qualified")


def _fresh_event_observation(
    event: Mapping[str, object],
    body: str,
    repository: str,
    token: str,
) -> bool:
    issue = _as_mapping(event.get("issue"))
    comment = _as_mapping(event.get("comment"))
    if event.get("action") != "created" or issue is None or comment is None:
        raise ValueError("application request event is invalid")
    if "pull_request" in issue or not is_runtime_checkin_issue(issue):
        raise ValueError("application request event is not a control shard comment")

    comment_id = _positive_int(comment.get("id"))
    issue_number = _positive_int(issue.get("number"))
    owner = repository.split("/", 1)[0] if "/" in repository else ""
    if (
        comment_id is None
        or issue_number is None
        or comment.get("body") != body
        or not _trusted_connector_comment(comment, owner)
    ):
        raise ValueError("application request event identity is invalid")

    observed_comment = _as_mapping(_github_json(repository, token, f"issues/comments/{comment_id}"))
    if (
        observed_comment is None
        or observed_comment.get("id") != comment_id
        or not _trusted_connector_comment(observed_comment, owner)
    ):
        raise ValueError("application request current comment observation is incomplete")
    body_mutated = observed_comment.get("body") != body
    observed_issue = _as_mapping(_github_json(repository, token, f"issues/{issue_number}"))
    if (
        observed_issue is None
        or observed_issue.get("number") != issue_number
        or not is_runtime_checkin_issue(observed_issue)
    ):
        raise ValueError("application request current shard observation is invalid")
    if body.startswith("WORKER_RESULT\n"):
        _qualify_new_raw_result_shard(
            event_issue=issue,
            event_comment=comment,
            observed_comment=observed_comment,
            observed_issue=observed_issue,
            repository=repository,
            token=token,
        )
    return body_mutated


def _load_json(path: str) -> object:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _materialization_effects(
    raw_worker_result: str,
    source: WorkerRequest,
    *,
    change: str | None = None,
) -> tuple[Mapping[str, object], ...]:
    result = parse_worker_result(raw_worker_result, source, authorized_change=change)
    effects: list[Mapping[str, object]] = []
    for requested in result.requested_effects:
        if requested.kind != "github-mutation":
            continue
        try:
            payload = json.loads(requested.payload_json)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, Mapping) and payload.get("operation") == "application-materialize":
            effects.append(cast(Mapping[str, object], payload))
    return tuple(effects)


def _fresh_branch_head(
    repository: str,
    token: str,
    branch: str,
) -> str | None:
    """Read one branch head as current evidence, never as worker authority."""

    try:
        payload = _github_json(
            repository,
            token,
            f"git/ref/heads/{quote(branch, safe='/')}",
            allow_not_found=True,
        )
    except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return None
    obj = payload.get("object") if isinstance(payload, Mapping) else None
    sha = obj.get("sha") if isinstance(obj, Mapping) else None
    return sha if _SHA.fullmatch(sha or "") is not None else None


CARRIER_REVIEW_EVIDENCE_ERROR = "review target evidence is invalid"


def _carrier_review_revision(repository: str, evidence: str | None) -> str | None:
    prefix = f"https://github.com/{repository}/commit/"
    if evidence is None or not evidence.startswith(prefix):
        return None
    reviewed = evidence.removeprefix(prefix)
    return reviewed if _SHA.fullmatch(reviewed) is not None else None


def raw_carrier_review_wire_error(
    *,
    body: str,
    source: WorkerRequest,
    change: str,
    repository: str,
    revision: str,
) -> str | None:
    """Re-evaluate only carrier-review wire syntax, never the live target."""

    request = canonicalize_raw_worker_result(
        body=body,
        source=source,
        authorized_change=change,
        repository=repository,
        current_revision=revision,
    )
    if source.role != "reviewer":
        return None
    worker = parse_worker_result(request.raw_worker_result, source, authorized_change=change)
    spec = consequence_spec_for(source.action, worker.typed_result.result.kind)
    if (
        spec.evidence_target
        in {EvidenceTarget.IMPLEMENTATION_PR_HEAD, EvidenceTarget.ARCHIVE_PR_HEAD}
        and not _materialization_effects(request.raw_worker_result, source, change=change)
        and _carrier_review_revision(repository, worker.typed_result.result.evidence_ref) is None
    ):
        return CARRIER_REVIEW_EVIDENCE_ERROR
    return None


def _machine_result_revision(
    raw_worker_result: str,
    source: WorkerRequest,
    *,
    change: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    on_review_projection: Callable[[OpenSpecReviewTarget], None] | None = None,
    on_merge_carrier: Callable[[Mapping[str, object]], None] | None = None,
) -> str:
    """Derive a work-product revision from fresh carrier evidence.

    A semantic worker may still carry a legacy ``Revision`` line in narrative
    evidence, but normal application never needs it.  For a materialization
    request the current PR head is the only acceptable pre-commit machine
    observation; the post-materialization validation target is rebound later.
    """

    try:
        worker = parse_worker_result(raw_worker_result, source, authorized_change=change)
    except (TypeError, ValueError, json.JSONDecodeError):
        worker = None
    try:
        decoded = json.loads(raw_worker_result)
    except json.JSONDecodeError:
        decoded = None
    if (
        worker is not None
        and isinstance(decoded, Mapping)
        and decoded.get("_semantic_intent_version") != 2
    ):
        # Historical envelopes carried a formal work-product revision.  It is
        # retained as migration evidence only; all repository controls still
        # pass through the fresh planner below.  New semantic intents never
        # enter this compatibility branch.
        legacy_body = _formal_result_body(worker, source=source)
        legacy_revision = None if legacy_body is None else _field(legacy_body, "Revision")
        if _SHA.fullmatch(legacy_revision or "") is not None:
            return cast(str, legacy_revision)

    materializations = _materialization_effects(raw_worker_result, source, change=change)
    if len(materializations) > 1:
        raise RuntimeError("EFFECT_REQUEST contains ambiguous materialization effects")
    if not materializations:
        if worker is None:
            return current_revision
        spec = consequence_spec_for(source.action, worker.typed_result.result.kind)
        if spec.evidence_target is EvidenceTarget.DEFAULT_BRANCH:
            return current_revision
        if spec.evidence_target is EvidenceTarget.ARCHIVE_PR_HEAD:
            branch = _archive_branch(change)
            branch_revision = (
                None if branch is None else _fresh_branch_head(repository, token, branch)
            )
            if source.role == "reviewer":
                if branch is None or branch_revision is None:
                    raise RuntimeError("review target archive carrier is unavailable")
                candidates = _fresh_pull_requests(
                    repository, token, branch=branch, default_branch=default_branch
                )
                if len(candidates) != 1 or not archive_pr_identity_matches(
                    candidates[0],
                    repository=repository,
                    issue_number=source.issue_number,
                    change=change,
                    branch=branch,
                    branch_sha=branch_revision,
                    default_branch=default_branch,
                ):
                    raise RuntimeError("review target archive PR identity is unqualified")
                if worker.typed_result.result.kind is ResultKind.PASS:
                    valid_claim, reviewed_tree = archive_reviewed_tree_claim(
                        _semantic_evidence(worker.result_content), default=current_revision
                    )
                    if not valid_claim or (
                        reviewed_tree is not None
                        and not archive_review_tree_matches(
                            candidates[0],
                            repository=repository,
                            token=token,
                            default=current_revision,
                            head=branch_revision,
                            tree=reviewed_tree,
                            read=_github_json,
                        )
                    ):
                        raise RuntimeError(
                            "archive review evidence does not identify the exact integration tree"
                        )
            # Archive creation can precede the existence of its branch. This
            # provisional value is not a reviewed work-product revision.
            target_revision = branch_revision or current_revision
        elif spec.evidence_target is EvidenceTarget.MERGED_PR_HEAD:
            merged_revision = _fresh_merged_carrier_revision(
                repository=repository,
                token=token,
                source=source,
                change=change,
                current_revision=current_revision,
                default_branch=default_branch,
                observe_carrier=on_merge_carrier,
            )
            return merged_revision or current_revision
        else:
            target_revision = _machine_carrier_head(
                repository=repository,
                token=token,
                source=source,
                change=change,
                default_branch=default_branch,
                current_revision=current_revision,
                allow_reconciliation_findings=(
                    source.action == "review-implementation"
                    and worker.typed_result.result.kind.value == "findings"
                ),
                review_evidence_target=(
                    _carrier_review_revision(repository, worker.typed_result.result.evidence_ref)
                    if (
                        source.action == "review-openspec"
                        and worker.typed_result.result.kind.value in {"pass", "findings"}
                    )
                    or (
                        source.action == "review-implementation"
                        and worker.typed_result.result.kind.value == "pass"
                    )
                    else None
                ),
                allow_openspec_conflict_findings=(
                    source.action == "review-openspec"
                    and worker.typed_result.result.kind.value == "findings"
                ),
                reviewed_tree=reviewed_integration_tree(_semantic_evidence(worker.result_content)),
                reviewed_default=reviewed_default_revision(
                    _semantic_evidence(worker.result_content)
                ),
                on_review_projection=on_review_projection,
            )
        # The typed evidence reference is an immutable observation, never
        # target authority. Semantic review has a different invalidation
        # boundary from exact-current-head implementation/archive review.
        if source.role != "reviewer":
            return target_revision
        reviewed = _carrier_review_revision(repository, worker.typed_result.result.evidence_ref)
        if reviewed is None:
            raise RuntimeError(CARRIER_REVIEW_EVIDENCE_ERROR)
        if reviewed == target_revision:
            return reviewed
        if source.action == "review-openspec" and openspec_review_revision_applies(
            repository,
            token,
            change=change,
            reviewed_revision=reviewed,
            head_revision=target_revision,
        ):
            return reviewed
        raise RuntimeError("review target evidence differs from the qualified carrier revision")
    parsed = find_materialization_payload(materializations[0], source)
    if parsed is None or parsed.change != change:
        raise RuntimeError("application materialization carrier identity is incomplete")
    if parsed.pr_number is None:
        if (
            parsed.base_sha == current_revision
            and source.role == "executor"
            and source.action == "implement-change"
            and qualify_supersession_branch(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                change=change,
                branch=parsed.branch,
                current_revision=current_revision,
            )
        ):
            return current_revision
        raise RuntimeError("application supersession materialization is unqualified")
    qualification = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=change,
        pr_number=parsed.pr_number,
        current_revision=current_revision,
    )
    if (
        not qualification.recognized
        or qualification.default_branch != default_branch
        or not isinstance(qualification.head_sha, str)
    ):
        raise RuntimeError(
            f"application work-product carrier is not freshly recognized: {qualification.reason}"
        )
    return qualification.head_sha


def _observe_accepted_executor_review_target(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    head: str,
    default_branch: str,
    default_revision: str,
) -> bool:
    """Resolve the immutable no-file claim only before an unobserved formal write."""
    from investment_strategy.scheduled_agent_application_carrier import _claimed_open_carriers

    try:
        rows = _claimed_open_carriers(
            repository,
            token,
            issue_number=source.issue_number,
            change=change,
            default_branch=default_branch,
            read=_github_json,
        )
        number = _positive_int(rows[0].get("number")) if len(rows) == 1 else None
        if number is None:
            return False
        carrier = qualify_change_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            pr_number=number,
            current_revision=default_revision,
            read=_github_json,
        )
        if (
            not carrier.recognized
            or carrier.branch is None
            or carrier.head_sha != head
            or carrier.default_branch != default_branch
            or carrier.default_revision != default_revision
        ):
            return False
        return openspec_review_projection_is_current(
            OpenSpecReviewTarget(
                repository, number, change, carrier.branch, head, default_branch, default_revision
            ),
            token=token,
            issue_number=source.issue_number,
        )
    except (OSError, TypeError, ValueError, RuntimeError, LookupError):
        return False


def _machine_carrier_head(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    default_branch: str,
    current_revision: str,
    allow_reconciliation_findings: bool = False,
    review_evidence_target: str | None = None,
    allow_openspec_conflict_findings: bool = False,
    reviewed_tree: str | None = None,
    reviewed_default: str | None = None,
    on_review_projection: Callable[[OpenSpecReviewTarget], None] | None = None,
) -> str:
    """Resolve the current implementation carrier using its governed lineage.

    Review follows the exact accepted READY occurrence, including when its
    implementation PR was merged before the delayed formal consequence.
    """

    if canonical_implementation_branch(change) is None:
        raise RuntimeError("application work-product carrier identity is incomplete")
    review_predecessor = (
        _review_predecessor_carrier(repository, token, source, change, current_revision)
        if source.action == "review-implementation"
        else None
    )
    heads: list[ImplementationCarrierQualification] = []
    if review_predecessor is not None and review_predecessor[0] is not None:
        # Accepted materialization fixes the exact READY PR; discovery must
        # never substitute a different carrier.
        qualification = qualify_implementation_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            pr_number=review_predecessor[0],
            current_revision=current_revision,
        )
        if qualification.default_branch != default_branch or qualification.head_sha is None:
            raise RuntimeError("application accepted implementation carrier is not qualified")
        if qualification.disposition == "HISTORICAL_MERGED":
            return qualification.head_sha
        if qualification.disposition == "QUALIFIED" or (
            qualification.disposition == "RECONCILIATION_REQUIRED"
            and qualification.head_sha == review_predecessor[1]
            and (allow_reconciliation_findings or review_evidence_target is not None)
        ):
            heads.append(qualification)
        else:
            raise RuntimeError("application accepted implementation carrier is not qualified")
    else:
        candidates = _paged_github_list(
            repository,
            token,
            f"pulls?{urlencode({'state': 'open', 'base': default_branch})}",
        )
        for summary in candidates:
            number = _positive_int(summary.get("number"))
            if number is None:
                continue
            qualification = qualify_change_carrier(
                repository=repository,
                token=token,
                source=source,
                change=change,
                pr_number=number,
                current_revision=current_revision,
            )
            if (
                not qualification.recognized
                or qualification.default_branch != default_branch
                or not isinstance(qualification.head_sha, str)
            ):
                continue
            if review_predecessor is None or qualification.head_sha == review_predecessor[1]:
                heads.append(qualification)
    if len(heads) > 1:
        raise RuntimeError("application carrier head is ambiguous")
    if heads:
        selected = heads[0]
        if review_evidence_target is None:
            return cast(str, selected.head_sha)

        def remember_current_target() -> None:
            if on_review_projection is None or review_evidence_target is None:
                return
            if (
                not isinstance(selected.branch, str)
                or not isinstance(selected.head_sha, str)
                or selected.default_revision != current_revision
            ):
                raise RuntimeError("review carrier identity is incomplete")
            on_review_projection(
                OpenSpecReviewTarget(
                    repository,
                    selected.pr_number,
                    change,
                    selected.branch,
                    selected.head_sha,
                    default_branch,
                    current_revision,
                )
            )

        # A proven live conflict has no integration tree to review. Keep
        # conflict findings on the existing exact carrier revision.
        if (
            allow_openspec_conflict_findings
            and selected.reason == "carrier-confirmed-git-merge-conflict"
        ):
            if review_evidence_target != selected.head_sha or reviewed_tree is not None:
                raise RuntimeError("conflict findings do not match the current carrier")
            remember_current_target()
            return cast(str, selected.head_sha)
        needs_integration = openspec_review_needs_integration(selected)
        if (
            review_evidence_target is not None
            and reviewed_tree is not None
            and not needs_integration
        ):
            raise RuntimeError("review projection no longer matches the carrier")
        if review_evidence_target is not None and needs_integration:
            if selected.head_sha != review_evidence_target or reviewed_default != current_revision:
                raise RuntimeError(
                    "review evidence does not identify the exact current head and default"
                )
            projection = _prove_clean_diverged_openspec_target(
                selected,
                repository=repository,
                token=token,
                default_branch=default_branch,
                expected_head=review_evidence_target,
                expected_default=current_revision,
            )
            if projection is None or reviewed_tree != projection.integrated_tree:
                raise RuntimeError("review evidence does not identify the exact integration tree")
            if on_review_projection is not None:
                on_review_projection(projection)
        elif source.action == "review-openspec":
            remember_current_target()
        return cast(str, selected.head_sha)

    # The same qualification owner already admits immutable merged carriers
    # for exact-head review.  An open-only discovery query must not make that
    # legal review state unreachable after a default-branch merge.  This is
    # review-only: a new implementation must never reuse an old merged head.
    if source.action == "review-implementation":
        history = _historical_carriers(
            repository,
            token,
            issue_number=source.issue_number,
            change=change,
            default_branch=default_branch,
            default_revision=current_revision,
            read=_github_json,
        )
        if history:
            number, _ = history[-1]
            qualification = qualify_implementation_carrier(
                repository=repository,
                token=token,
                source=source,
                change=change,
                pr_number=number,
                current_revision=current_revision,
            )
            if (
                qualification.disposition == "HISTORICAL_MERGED"
                and qualification.default_branch == default_branch
                and isinstance(qualification.head_sha, str)
                and review_predecessor is not None
                and qualification.head_sha == review_predecessor[1]
            ):
                return qualification.head_sha
    raise RuntimeError("application implementation carrier is not freshly recognized")


def _review_predecessor_carrier(
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    current_revision: str,
) -> tuple[int | None, str]:
    """Bind review to its immediately preceding accepted READY work product.

    A formal result is a state transition, not a new implementation event.
    When accepted materialization exists, its immutable PR identity is the
    stronger work-product evidence; a READY ``Revision`` is only its recorded
    projection and cannot authorize selecting a maintenance PR.  Without an
    accepted materialization, exact READY revision remains mandatory.
    """

    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != change
        or observation.routing != ("reviewer", "review-implementation")
    ):
        raise RuntimeError("application review predecessor current route is not qualified")
    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created&direction=asc",
    )
    events = tuple(
        event
        for comment in comments
        if (event := parse_formal_result(comment, current_revision=current_revision)) is not None
    )
    if not events:
        raise RuntimeError("application review predecessor formal result is absent")
    latest = None
    for event in reversed(events):
        if (
            not event.valid
            or event.issue_number != source.issue_number
            or event.change != change
            or not isinstance(event.revision, str)
        ):
            raise RuntimeError("application review predecessor formal identity is invalid")
        if (event.role, event.action, event.result_kind) == (
            "executor",
            "implement-change",
            "ready",
        ):
            latest = event
            break
        if (
            (event.role, event.action, event.result_kind)
            != ("reviewer", "review-implementation", "blocked")
            or event.successor != ("reviewer", "review-implementation")
            or event.revision != event.default_branch_revision
        ):
            raise RuntimeError("application review predecessor chain is not a legal self-loop")
        if (
            event.default_branch_revision != current_revision
            and not _authorization_revision_is_ancestor(
                repository,
                token,
                cast(str, event.default_branch_revision),
                current_revision,
            )
        ):
            raise RuntimeError("application review predecessor blocked evidence is stale")
    if latest is None or latest.successor != ("reviewer", "review-implementation"):
        raise RuntimeError("application review predecessor is not an accepted READY")
    correlation = latest.application_correlation
    parts = correlation.split(":") if isinstance(correlation, str) else []
    if (
        len(parts) != 8
        or parts[0] != "application"
        or not parts[1].isdigit()
        or parts[2:]
        != [
            str(source.issue_number),
            change,
            "executor",
            "implement-change",
            "ready",
            latest.default_branch_revision,
        ]
    ):
        raise RuntimeError("application review predecessor correlation is invalid")
    decisions = _application_decisions_for_request_id(
        repository=repository,
        token=token,
        issue_number=source.issue_number,
        request_comment_id=int(parts[1]),
    )
    if len(decisions) != 1:
        raise RuntimeError("application review predecessor accepted intent is unavailable")
    accepted = decisions[0]
    if (
        accepted.disposition != "ACCEPTED"
        or accepted.issue_number != source.issue_number
        or (accepted.role, accepted.action, accepted.change, accepted.result_kind)
        != ("executor", "implement-change", change, "ready")
    ):
        raise RuntimeError("application review predecessor accepted identity is invalid")
    ready_source = WorkerRequest(source.issue_number, "executor", "implement-change")
    materializations = _materialization_effects(
        accepted.raw_worker_result,
        ready_source,
        change=change,
    )
    if len(materializations) > 1:
        raise RuntimeError("application review predecessor materialization is ambiguous")
    if not materializations:
        return None, cast(str, latest.revision)
    materialization = find_materialization_payload(materializations[0], ready_source)
    if materialization is None or materialization.change != change:
        raise RuntimeError("application review predecessor PR identity is incomplete")
    if materialization.pr_number is None:
        if not qualify_supersession_branch(
            repository=repository,
            token=token,
            issue_number=source.issue_number,
            change=change,
            branch=materialization.branch,
            current_revision=current_revision,
        ):
            raise RuntimeError("accepted supersession lost formal retirement authority")
        owner = repository.split("/", 1)[0]
        candidates = _paged_github_list(
            repository,
            token,
            f"pulls?{urlencode({'state': 'all', 'head': f'{owner}:{materialization.branch}'})}",
        )
        if len(candidates) != 1:
            raise RuntimeError("accepted supersession PR identity is missing or ambiguous")
        candidate_number = _positive_int(candidates[0].get("number"))
        if candidate_number is None:
            raise RuntimeError("accepted supersession PR number is unavailable")
        qualification = qualify_implementation_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            pr_number=candidate_number,
            current_revision=current_revision,
        )
        if (
            qualification.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"}
            or qualification.branch != materialization.branch
            or qualification.head_sha != latest.revision
        ):
            raise RuntimeError("accepted supersession PR is not an exact READY successor")
        return candidate_number, cast(str, latest.revision)
    return materialization.pr_number, cast(str, latest.revision)


def _field_values(body: str, key: str) -> tuple[str, ...]:
    return tuple(
        value.strip().strip(chr(96))
        for value in re.findall(rf"(?m)^{re.escape(key)}:[ \t]*(.*)$", body)
    )


def _field(body: str, key: str) -> str | None:
    values = _field_values(body, key)
    if len(values) != 1 or not values[0]:
        return None
    return values[0]


def _semantic_evidence(content: str) -> str:
    return " ".join((_field(content, "Evidence") or content).split())


def _marker(body: str) -> str | None:
    first = body.splitlines()[:1]
    if not first:
        return None
    marker = first[0].strip()
    return marker[3:].strip() if marker.startswith("## ") else marker


def _formal_result_body(
    worker_result: WorkerActionResult,
    *,
    source: WorkerRequest,
) -> str | None:
    """Extract the one canonical formal body requested by this worker result."""

    bodies: list[str] = []
    for requested in worker_result.requested_effects:
        if requested.kind != "issue-comment":
            continue
        try:
            payload = json.loads(requested.payload_json)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, Mapping) or payload.get("issue_number") != source.issue_number:
            continue
        body = payload.get("body")
        if not isinstance(body, str) or _marker(body) not in _FORMAL_RESULT_MARKERS:
            continue
        bodies.append(body)
    return bodies[0] if len(bodies) == 1 else None


def _formal_body_for_worker(
    worker_result: WorkerActionResult,
    *,
    source: WorkerRequest,
) -> str | None:
    """Read a formal projection from effects or the rebuilt intent envelope."""

    body = _formal_result_body(worker_result, source=source)
    if body is not None:
        return body
    return (
        worker_result.result_content
        if _marker(worker_result.result_content) in _FORMAL_RESULT_MARKERS
        else None
    )


def _expected_formal_marker(source: WorkerRequest) -> str:
    if source.role == "reviewer":
        return "REVIEW_RESULT"
    if source.action.startswith("merge-"):
        return "MERGE_RESULT"
    return "ACTION_RESULT"


def _application_owned_worker_result(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    change: str | None = None,
    current_revision: str,
    result_revision: str | None = None,
    request_comment_id: int | None = None,
) -> str:
    """Bind worker effects and project a formal result only for formal delivery."""

    if change is None:
        # Compatibility-only path for callers that predate the machine-owned
        # envelope.  Production application planning always supplies a fresh
        # Change from the repository preflight.
        change = parse_worker_result(raw_worker_result, source).change
    worker_result = parse_worker_result(
        raw_worker_result,
        source,
        authorized_change=change,
    )
    decoded = json.loads(raw_worker_result)
    if not isinstance(decoded, dict):
        raise RuntimeError("worker result must be a JSON object")
    requested = decoded.get("requested_effects", [])
    if not isinstance(requested, list):
        raise RuntimeError("worker result requested effects are invalid")

    # Carry the exact machine envelope forward once, after fresh application
    # authorization.  These fields are never sourced from the semantic worker.
    decoded["issue_number"] = source.issue_number
    decoded["role"] = source.role
    decoded["action"] = source.action
    decoded["change"] = change
    decoded.pop("_native_development_dispatch", None)
    decoded.pop("_native_development_predecessor", None)
    if _implementation_development_save(
        parse_effect_batch(raw_worker_result, source, authorized_change=change)
    ):
        return json.dumps(decoded, sort_keys=True, separators=(",", ":"))

    # Formal headers, routing, revisions, and successor text are application
    # protocol, not semantic-worker output.  Preserve only bounded semantic
    # evidence and rebuild the canonical result from fresh machine identity.
    semantic_content = worker_result.result_content
    if result_revision is None:
        candidate_revision = _field(semantic_content, "Revision")
        # Compatibility-only callers that predate machine-owned result
        # revision derivation may still supply a legacy formal body. Normal
        # application passes an explicitly fresh-derived revision below.
        result_revision = (
            candidate_revision
            if _SHA.fullmatch(candidate_revision or "") is not None
            else current_revision
        )
    elif _SHA.fullmatch(result_revision) is None:
        raise ValueError("application result revision is invalid")
    evidence = _semantic_evidence(semantic_content)
    if not evidence:
        evidence = worker_result.typed_result.result.evidence_ref or "bounded typed result"
    expected_result = worker_result.typed_result.result.kind.value.upper().replace("-", "_")
    body_lines = [
        _expected_formal_marker(source),
        f"Workflow: #{source.issue_number}",
        f"Change: {change}",
        f"Role: {source.role}",
        f"Action: {source.action}",
        f"Result: {expected_result}",
        f"Revision: {result_revision}",
        f"Default-Branch-Revision: {current_revision}",
    ]
    first_activation = (
        source.role == "lead" and source.action == "propose-change" and change == "unset"
    )
    if request_comment_id is not None and not first_activation:
        body_lines.append(
            "Application-Correlation: "
            + formal_application_correlation(
                source,
                change=change,
                result_kind=worker_result.typed_result.result.kind.value,
                current_revision=current_revision,
                request_comment_id=request_comment_id,
            )
        )
    if not first_activation:
        try:
            successor = next_action(
                worker_result.typed_result.action,
                worker_result.typed_result.result,
            )
        except (TypeError, ValueError) as exc:
            raise RuntimeError("worker result transition is invalid") from exc
        successor_text = "terminal"
        if successor is not None:
            successor_text = f"{role_for(successor).value.capitalize()} / {successor.value}"
        body_lines.append(f"Repository-derived successor: {successor_text}")
    body_lines.append(f"Evidence: {evidence}")
    body = "\n".join(body_lines)

    ordered: list[object] = []
    for raw_effect in requested:
        if not isinstance(raw_effect, Mapping) or raw_effect.get("kind") != "issue-comment":
            ordered.append(raw_effect)
            continue
        payload_json = raw_effect.get("payload_json")
        if not isinstance(payload_json, str):
            ordered.append(raw_effect)
            continue
        try:
            payload = json.loads(payload_json)
        except json.JSONDecodeError:
            ordered.append(raw_effect)
            continue
        effect_body = payload.get("body") if isinstance(payload, Mapping) else None
        if isinstance(effect_body, str) and _marker(effect_body) in _FORMAL_RESULT_MARKERS:
            continue
        ordered.append(raw_effect)

    ordered.append(
        {
            "kind": "issue-comment",
            "payload_json": json.dumps(
                {"issue_number": source.issue_number, "body": body},
                sort_keys=True,
            ),
        }
    )
    decoded["result_content"] = body
    decoded["requested_effects"] = ordered
    return json.dumps(decoded, sort_keys=True, separators=(",", ":"))


def _effect_payload(effect: Mapping[str, object]) -> Mapping[str, object] | None:
    payload = effect.get("payload_json")
    if not isinstance(payload, str):
        return None
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return None
    return cast(Mapping[str, object], decoded) if isinstance(decoded, Mapping) else None


def _effect_document(kind: str, payload: Mapping[str, object]) -> dict[str, str]:
    return {
        "kind": kind,
        "payload_json": json.dumps(dict(payload), sort_keys=True),
    }


def _fresh_issue(repository: str, token: str, issue_number: int) -> Mapping[str, object]:
    issue = _github_json(repository, token, f"issues/{issue_number}")
    if not isinstance(issue, Mapping):
        raise RuntimeError("fresh application Issue observation is unavailable")
    return issue


def _fresh_default_branch(repository: str, token: str) -> str:
    payload = _github_json(repository, token, "")
    branch = payload.get("default_branch") if isinstance(payload, Mapping) else None
    if not isinstance(branch, str) or not branch:
        raise RuntimeError("fresh application default branch is unavailable")
    return branch


def _fresh_pull_requests(
    repository: str,
    token: str,
    *,
    branch: str,
    default_branch: str,
) -> tuple[Mapping[str, object], ...]:
    owner = repository.split("/", 1)[0]
    query = (
        "pulls?state=all&head="
        + quote(f"{owner}:{branch}", safe="")
        + "&base="
        + quote(default_branch, safe="")
        + "&per_page=100"
    )
    payload = _github_json(repository, token, query)
    if not isinstance(payload, list):
        raise RuntimeError("fresh application pull-request enumeration is unavailable")
    candidates: list[Mapping[str, object]] = []
    for item in payload:
        if not isinstance(item, Mapping):
            raise RuntimeError("fresh application pull-request enumeration is malformed")
        number = item.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            raise RuntimeError("fresh application pull-request identity is malformed")
        detail = _github_json(repository, token, f"pulls/{number}")
        if not isinstance(detail, Mapping) or detail.get("number") != number:
            raise RuntimeError("fresh application pull-request observation is unavailable")
        candidates.append(detail)
    if len(candidates) > 1:
        raise RuntimeError("fresh application pull-request carrier is ambiguous")
    return tuple(candidates)


def _merge_carrier_action(source: WorkerRequest) -> str:
    """Map a consequence owner to the exact carrier lifecycle it observes."""

    if source.action == "finalize-archive":
        return "merge-archive-pr"
    if source.action in {"merge-implementation-pr", "merge-archive-pr"}:
        return source.action
    raise RuntimeError("fresh merge consequence has no legal carrier action")


def _merge_carrier_branch(source: WorkerRequest, change: str) -> str:
    action = _merge_carrier_action(source)
    branch = _archive_branch(change) if action == "merge-archive-pr" else _source_branch(change)
    if branch is None:
        raise RuntimeError("fresh merge consequence branch identity is invalid")
    return branch


def _fresh_merge_carrier(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    current_revision: str,
    default_branch: str,
    requested_number: int | None = None,
) -> Mapping[str, object]:
    """Read the one exact merge carrier from current repository state."""

    branch = _merge_carrier_branch(source, change)
    reviewed = None
    if source.action == "merge-implementation-pr":
        reviewed = current_reviewed_implementation_head(
            repository,
            token,
            source=source,
            change=change,
            current_revision=current_revision,
            read=_github_json,
        )
        if reviewed is None:
            raise RuntimeError("fresh merge consequence has no qualified review predecessor")
    candidates: tuple[Mapping[str, object], ...]
    if source.action == "merge-implementation-pr" and requested_number is not None:
        detail = _github_json(repository, token, f"pulls/{requested_number}")
        detail_head = detail.get("head") if isinstance(detail, Mapping) else None
        candidates = (
            (cast(Mapping[str, object], detail),)
            if isinstance(detail_head, Mapping)
            and reviewed is not None
            and detail_head.get("sha") == reviewed.head_sha
            else ()
        )
    elif source.action == "merge-implementation-pr":
        # Continuation carriers use a deterministic branch derived from the
        # already merged implementation history.  That branch is repository
        # state, not an immutable worker plan, so qualify every current
        # implementation carrier and retain exactly one open candidate (or
        # one historical merged candidate during recovery).
        summaries = _paged_github_list(
            repository,
            token,
            "pulls?state=all&base=" + quote(default_branch, safe=""),
        )
        recognized_open: list[Mapping[str, object]] = []
        qualified_merged: list[Mapping[str, object]] = []
        carrier_source = WorkerRequest(source.issue_number, "executor", source.action)
        for summary in summaries:
            number = summary.get("number")
            if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
                continue
            # The independent PASS pins one immutable PR head.  List summaries
            # already expose that head; do not detail-fetch unrelated history.
            # A missing summary identity is indeterminate, never a reason to
            # skip a potentially relevant carrier.
            summary_head = summary.get("head")
            if (
                not isinstance(summary_head, Mapping)
                or not isinstance(summary_head.get("sha"), str)
                or _SHA.fullmatch(cast(str, summary_head["sha"])) is None
            ):
                raise RuntimeError("fresh implementation merge carrier summary is incomplete")
            if reviewed is None or summary_head["sha"] != reviewed.head_sha:
                continue
            detail = _github_json(repository, token, f"pulls/{number}")
            if not isinstance(detail, Mapping):
                raise RuntimeError("fresh implementation merge carrier is incomplete")
            detail_head = detail.get("head")
            if (
                not isinstance(detail_head, Mapping)
                or reviewed is None
                or detail_head.get("sha") != reviewed.head_sha
            ):
                continue
            decision = qualify_implementation_carrier(
                repository=repository,
                token=token,
                source=carrier_source,
                change=change,
                pr_number=number,
                current_revision=current_revision,
                read=_github_json,
            )
            if detail.get("state") == "open" and detail.get("merged") is not True:
                if decision.disposition in {"QUALIFIED", "RECONCILIATION_REQUIRED"}:
                    # PR identity is not a merge decision. The existing
                    # effect boundary owns current integration and authority.
                    recognized_open.append(detail)
            elif decision.disposition == "HISTORICAL_MERGED":
                qualified_merged.append(detail)
        if len(recognized_open) > 1 or (recognized_open and qualified_merged):
            raise RuntimeError("fresh implementation merge carrier is ambiguous")
        candidates = tuple(recognized_open or qualified_merged)
    else:
        candidates = _fresh_pull_requests(
            repository,
            token,
            branch=branch,
            default_branch=default_branch,
        )
    if len(candidates) != 1:
        raise RuntimeError("fresh merge consequence carrier is missing or ambiguous")
    current = candidates[0]
    if (
        reviewed is not None
        and reviewed.merged_sha is not None
        and current.get("merge_commit_sha") != reviewed.merged_sha
    ):
        raise RuntimeError("fresh MERGED result is not bound to reviewed carrier merge commit")
    if (
        reviewed is not None
        and current.get("state") == "closed"
        and getattr(reviewed, "integration_tree", None) is not None
    ):
        merged_sha = current.get("merge_commit_sha")
        if not isinstance(merged_sha, str) or _SHA.fullmatch(merged_sha) is None:
            raise RuntimeError("fresh merged carrier commit is unavailable")
        commit = _github_json(repository, token, f"git/commits/{merged_sha}")
        if not exact_merge_commit_matches(
            commit,
            revision=merged_sha,
            default=reviewed.default_revision,
            head=reviewed.head_sha,
            tree=reviewed.integration_tree,
        ):
            raise RuntimeError("fresh merged carrier differs from the reviewed integration")
    number = current.get("number")
    head = current.get("head")
    base = current.get("base")
    head_repo = head.get("repo") if isinstance(head, Mapping) else None
    base_repo = base.get("repo") if isinstance(base, Mapping) else None
    actual_branch = head.get("ref") if isinstance(head, Mapping) else None
    if (
        not isinstance(number, int)
        or isinstance(number, bool)
        or number <= 0
        or not isinstance(head, Mapping)
        or not isinstance(base, Mapping)
        or not isinstance(actual_branch, str)
        or (_merge_carrier_action(source) == "merge-archive-pr" and actual_branch != branch)
        or base.get("ref") != default_branch
        or not isinstance(head_repo, Mapping)
        or not isinstance(base_repo, Mapping)
        or head_repo.get("full_name") != repository
        or base_repo.get("full_name") != repository
        or not _references_issue(current.get("body"), source.issue_number)
    ):
        raise RuntimeError("fresh merge consequence carrier identity is invalid")
    if (
        _merge_carrier_action(source) == "merge-archive-pr"
        and current.get("title") != f"Archive OpenSpec change {change}"
    ):
        raise RuntimeError("fresh archive merge carrier title is invalid")
    return current


def _merged_carrier_is_in_current_default(
    repository: str,
    token: str,
    pull_request: Mapping[str, object],
    current_revision: str,
) -> bool:
    merge_commit = pull_request.get("merge_commit_sha")
    if not isinstance(merge_commit, str) or _SHA.fullmatch(merge_commit) is None:
        return False
    comparison = _github_json(
        repository,
        token,
        f"compare/{merge_commit}...{current_revision}",
    )
    base_commit = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
    return bool(
        isinstance(comparison, Mapping)
        and comparison.get("status") in {"ahead", "identical"}
        and comparison.get("behind_by") == 0
        and isinstance(base_commit, Mapping)
        and base_commit.get("sha") == merge_commit
    )


def _fresh_merged_carrier_revision(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    current_revision: str,
    default_branch: str,
    observe_carrier: Callable[[Mapping[str, object]], None] | None = None,
) -> str | None:
    """Return the fresh merge commit when the carrier has already merged."""

    try:
        current = _fresh_merge_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            current_revision=current_revision,
            default_branch=default_branch,
        )
    except RuntimeError:
        if observe_carrier is not None:
            # Do not bind the formal result to fallback D while the effect is
            # later projected from a different observation.
            raise
        return None
    if observe_carrier is not None:
        observe_carrier(current)
    if current.get("merged") is not True or current.get("state") != "closed":
        return None
    merged_at = current.get("merged_at")
    merge_commit = current.get("merge_commit_sha")
    if (
        not isinstance(merged_at, str)
        or not merged_at.strip()
        or not isinstance(merge_commit, str)
        or _SHA.fullmatch(merge_commit) is None
    ):
        if observe_carrier is not None:
            raise RuntimeError("fresh merged carrier observation is incomplete")
        return None
    return merge_commit


def _fresh_archive_state(
    repository: str,
    token: str,
    *,
    issue_number: int,
    change: str,
    current_revision: str,
    default_branch: str,
) -> tuple[str, str | None, str | None]:
    """Return the current Archive consequence, including stale-source evidence."""

    branch = _archive_branch(change)
    if branch is None:
        raise RuntimeError("archive consequence branch identity is invalid")
    branch_sha = _fresh_branch_head(repository, token, branch)
    if branch_sha is None:
        return "missing-branch", branch, None
    provenance = archive_branch_source_status(
        repository=repository,
        token=token,
        change=change,
        source_sha=current_revision,
        branch_sha=branch_sha,
    )
    if provenance == "INDETERMINATE":
        return "indeterminate-branch", branch, branch_sha
    if provenance == "STALE":
        return "stale-branch", branch, branch_sha
    candidates = _fresh_pull_requests(
        repository,
        token,
        branch=branch,
        default_branch=default_branch,
    )
    if not candidates:
        return "missing-pr", branch, branch_sha
    pull_request = candidates[0]
    ready = pull_request.get("draft") is False and archive_pr_identity_matches(
        pull_request,
        repository=repository,
        issue_number=issue_number,
        change=change,
        branch=branch,
        branch_sha=branch_sha,
        default_branch=default_branch,
    )
    return ("ready" if ready else "conflict"), branch, branch_sha


def _archive_pr_body(change: str, issue_number: int) -> str:
    return (
        f"Archive OpenSpec change `{change}`.\n\n"
        "This pull request is the repository-owned final archive snapshot. "
        "Its non-closing linkage preserves traceability while the coordination Issue remains open; "
        "independent Reviewer PASS, unchanged-head verification, current gates, and Lead terminal "
        "finalization remain required.\n\n"
        f"Refs #{issue_number}\n"
    )


def _archive_pr_create_payload(
    *,
    issue_number: int,
    change: str,
    branch: str,
    branch_sha: str,
    default_branch: str,
) -> dict[str, object]:
    return {
        "issue_number": issue_number,
        "operation": "pull-request-create",
        "title": f"Archive OpenSpec change {change}",
        "body": _archive_pr_body(change, issue_number),
        "head": branch,
        "base": default_branch,
        "draft": False,
        "expected_head_sha": branch_sha,
    }


def _fresh_workflow_dispatch_payload(
    *,
    issue_number: int,
    change: str,
    current_revision: str,
    default_branch: str,
) -> dict[str, object]:
    return {
        "issue_number": issue_number,
        "operation": "workflow-dispatch",
        "workflow_id": "openspec-archive.yml",
        "ref": default_branch,
        "inputs": {
            "change": change,
            "issue": str(issue_number),
            "revision": current_revision,
            "request_key": f"archive-{issue_number}-{current_revision}",
        },
    }


def _fresh_control_effect(
    *,
    raw_effect: Mapping[str, object],
    source: WorkerRequest,
    change: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> Mapping[str, object] | None:
    """Rebind one control operation to current repository identity/state."""

    payload = _effect_payload(raw_effect)
    if payload is None or payload.get("issue_number") != source.issue_number:
        raise RuntimeError("application control effect payload is invalid")
    operation = payload.get("operation")
    if not isinstance(operation, str):
        raise RuntimeError("application control effect operation is invalid")
    if operation == "workflow-dispatch":
        derived = _fresh_workflow_dispatch_payload(
            issue_number=source.issue_number,
            change=change,
            current_revision=current_revision,
            default_branch=default_branch,
        )
        adapter = GitHubEffectAdapter(
            repository,
            token,
            source,
            authorized_change=change,
            current_revision=current_revision,
            expected_result_kind=None,
        )
        return None if adapter._existing_workflow_dispatch(derived) is not None else derived
    if operation == "application-materialize":
        # Materialization content/files are immutable semantic inputs.  The
        # current effect guard still rechecks repository identity and base
        # revision before the mutation.
        return payload
    if operation == "issue-label-add":
        issue = _fresh_issue(repository, token, source.issue_number)
        labels = issue.get("labels")
        names = (
            {
                item.get("name")
                for item in labels
                if isinstance(item, Mapping) and isinstance(item.get("name"), str)
            }
            if isinstance(labels, list)
            else set()
        )
        return (
            None
            if payload.get("label") in names
            else {
                "issue_number": source.issue_number,
                "operation": operation,
                "label": payload.get("label"),
            }
        )
    if operation == "issue-update":
        issue = _fresh_issue(repository, token, source.issue_number)
        fields = payload.get("fields")
        if not isinstance(fields, Mapping):
            raise RuntimeError("application issue-update fields are invalid")
        if all(issue.get(key) == value for key, value in fields.items()):
            return None
        return {
            "issue_number": source.issue_number,
            "operation": operation,
            "expected": {key: issue.get(key) for key in fields},
            "fields": dict(fields),
        }
    if operation == "pull-request-create":
        requested_head = payload.get("head")
        archive = source.action == "finalize-change" and (
            requested_head == _archive_branch(change) or requested_head is None
        )
        branch = _archive_branch(change) if archive else _source_branch(change)
        if branch is None:
            raise RuntimeError("application pull-request branch identity is invalid")
        branch_sha = _fresh_branch_head(repository, token, branch)
        if branch_sha is None:
            return None
        existing = _fresh_pull_requests(
            repository,
            token,
            branch=branch,
            default_branch=default_branch,
        )
        if existing:
            current = existing[0]
            current_head = current.get("head")
            current_base = current.get("base")
            if (
                current.get("state") == "open"
                and current.get("merged") is not True
                and current.get("draft") is False
                and isinstance(current_head, Mapping)
                and isinstance(current_base, Mapping)
                and current_head.get("sha") == branch_sha
                and current_base.get("sha") == current_revision
            ):
                return None
            raise RuntimeError("existing pull-request carrier is a material conflict")
        if archive:
            if not archive_branch_matches_current_source(
                repository=repository,
                token=token,
                change=change,
                source_sha=current_revision,
                branch_sha=branch_sha,
            ):
                raise RuntimeError("archive branch is not derived from current Change")
            return _archive_pr_create_payload(
                issue_number=source.issue_number,
                change=change,
                branch=branch,
                branch_sha=branch_sha,
                default_branch=default_branch,
            )
        title = payload.get("title")
        body = payload.get("body", f"Refs #{source.issue_number}")
        if not isinstance(title, str) or not title.strip() or not isinstance(body, str):
            raise RuntimeError("application pull-request content is invalid")
        return {
            "issue_number": source.issue_number,
            "operation": operation,
            "title": title,
            "body": body,
            "head": branch,
            "base": default_branch,
            "draft": payload.get("draft", False),
        }
    if operation in {
        "pull-request-update",
        "pull-request-ready",
        "pull-request-merge",
        "ref-delete",
    }:
        branch = (
            _archive_branch(change)
            if source.action in {"review-archive", "merge-archive-pr"}
            else _source_branch(change)
        )
        if branch is None:
            raise RuntimeError("application carrier branch identity is invalid")
        candidates: tuple[Mapping[str, object], ...]
        requested_number = payload.get("number")
        if (
            operation != "ref-delete"
            and isinstance(requested_number, int)
            and not isinstance(requested_number, bool)
            and requested_number > 0
        ):
            detail = _github_json(repository, token, f"pulls/{requested_number}")
            candidates = (detail,) if isinstance(detail, Mapping) else ()
        else:
            candidates = _fresh_pull_requests(
                repository,
                token,
                branch=branch,
                default_branch=default_branch,
            )
        if operation == "ref-delete":
            ref = (
                _archive_ref(change)
                if source.action == "merge-archive-pr"
                else f"refs/heads/{branch}"
            )
            head_sha = _fresh_branch_head(repository, token, branch)
            return (
                None
                if head_sha is None
                else {
                    "issue_number": source.issue_number,
                    "operation": operation,
                    "ref": ref,
                    "expected_sha": head_sha,
                }
            )
        if len(candidates) != 1:
            raise RuntimeError("application carrier is missing or ambiguous")
        current = candidates[0]
        number = current.get("number")
        head = current.get("head")
        if not isinstance(number, int) or not isinstance(head, Mapping):
            raise RuntimeError("application carrier identity is incomplete")
        head_sha = head.get("sha")
        if not isinstance(head_sha, str) or _SHA.fullmatch(head_sha) is None:
            raise RuntimeError("application carrier head is incomplete")
        if operation == "pull-request-update":
            fields = payload.get("fields")
            if not isinstance(fields, Mapping):
                raise RuntimeError("application pull-request-update fields are invalid")
            if fields == {"state": "closed"} and payload.get("expected_head_sha") != head_sha:
                # A retirement is an irreversible effect, not a rebinding of
                # a stale request to whichever HEAD happens to exist now.
                raise RuntimeError("application retirement expected HEAD is stale")
            return {
                "issue_number": source.issue_number,
                "operation": operation,
                "number": number,
                "expected_head_sha": head_sha,
                "fields": dict(fields),
            }
        if operation == "pull-request-ready":
            if current.get("draft") is False:
                return None
            return {
                "issue_number": source.issue_number,
                "operation": operation,
                "number": number,
                "expected_head_sha": head_sha,
            }
        return {
            "issue_number": source.issue_number,
            "operation": operation,
            "number": number,
            "expected_head_sha": head_sha,
            "merge_method": payload.get("merge_method", "merge"),
            **(
                {
                    "commit_title": payload["commit_title"],
                    "commit_message": payload["commit_message"],
                }
                if "commit_title" in payload and "commit_message" in payload
                else {}
            ),
        }
    raise RuntimeError(f"unsupported application control operation: {operation}")


def _fresh_merge_consequence_effect(
    *,
    source: WorkerRequest,
    change: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    requested_number: int | None = None,
    observed_carrier: Mapping[str, object] | None = None,
    observe_closed_merge: Callable[[dict[str, str]], None] | None = None,
) -> dict[str, str] | None:
    """Derive the next missing merge consequence and its closed-PR readback."""

    current = (
        observed_carrier
        if observed_carrier is not None
        else _fresh_merge_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            current_revision=current_revision,
            default_branch=default_branch,
            requested_number=requested_number,
        )
    )
    head = current.get("head")
    expected_head_sha = head.get("sha") if isinstance(head, Mapping) else None
    if not isinstance(expected_head_sha, str) or _SHA.fullmatch(expected_head_sha) is None:
        raise RuntimeError("fresh merge consequence carrier head is invalid")

    if current.get("state") == "open" and current.get("merged") is not True:
        candidate = _effect_document(
            GITHUB_MUTATION_KIND,
            {
                "issue_number": source.issue_number,
                "operation": "pull-request-merge",
                "number": current["number"],
                "merge_method": "merge",
            },
        )
        fresh = _fresh_control_effect(
            raw_effect=candidate,
            source=source,
            change=change,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
        )
        if fresh is not None and fresh.get("expected_head_sha") != expected_head_sha:
            raise RuntimeError("merge carrier head changed before planning")
        return None if fresh is None else _effect_document(GITHUB_MUTATION_KIND, fresh)

    if current.get("state") != "closed" or current.get("merged") is not True:
        raise RuntimeError("fresh merge consequence carrier is closed without a merge")
    # A closed carrier must cross the same reviewed merge Effect boundary
    # before cleanup or a formal result, even for a semantic-only worker.
    # The adapter treats this projection as observation-only; it cannot
    # replace an unobserved merge with a Carrier write.
    if observe_closed_merge is not None:
        observe_closed_merge(
            _effect_document(
                GITHUB_MUTATION_KIND,
                {
                    "issue_number": source.issue_number,
                    "operation": "pull-request-merge",
                    "number": current["number"],
                    "expected_head_sha": expected_head_sha,
                    "merge_method": "merge",
                    "readback_only": True,
                },
            )
        )

    # A merged carrier's ref is a separate repository consequence.  Derive
    # only that cleanup when it is still present, after proving the merge
    # itself.  The carrier guard re-proves the same historical merge before
    # deleting the exact ref.
    actual_head = current.get("head")
    actual_branch = actual_head.get("ref") if isinstance(actual_head, Mapping) else None
    if not isinstance(actual_branch, str) or not actual_branch:
        raise RuntimeError("merged carrier branch identity is incomplete")
    branch = actual_branch
    branch_sha = _fresh_branch_head(repository, token, branch)
    if branch_sha is not None:
        if branch_sha != expected_head_sha:
            raise RuntimeError("merged carrier ref changed after merge")
        candidate = _effect_document(
            GITHUB_MUTATION_KIND,
            {
                "issue_number": source.issue_number,
                "operation": "ref-delete",
                "ref": f"refs/heads/{branch}",
            },
        )
        if source.action == "merge-implementation-pr" and branch != _source_branch(change):
            fresh = {
                "issue_number": source.issue_number,
                "operation": "ref-delete",
                "ref": f"refs/heads/{branch}",
                "expected_sha": branch_sha,
            }
        else:
            fresh = _fresh_control_effect(
                raw_effect=candidate,
                source=source,
                change=change,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
            )
        return None if fresh is None else _effect_document(GITHUB_MUTATION_KIND, fresh)
    return None


def _fresh_application_worker_result(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    change: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    request_comment_id: int,
    on_review_projection: Callable[[OpenSpecReviewTarget], None] | None = None,
) -> str:
    """Reconcile fresh repository consequences from immutable semantic input."""

    observed_merge: Mapping[str, object] | None = None

    def observe_merge_carrier(carrier: Mapping[str, object]) -> None:
        nonlocal observed_merge
        observed_merge = carrier

    try:
        result_revision = _machine_result_revision(
            raw_worker_result,
            source,
            change=change,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            on_review_projection=on_review_projection,
            on_merge_carrier=(
                observe_merge_carrier
                if source.action in {"merge-implementation-pr", "merge-archive-pr"}
                else None
            ),
        )
    except RuntimeError:
        # Materialization is an interruptible repository consequence.  Before
        # its exact validation target is observed, the formal result remains
        # pending and is not eligible for commit; keep the fresh default
        # revision as a temporary envelope binding.
        if not _materialization_effects(raw_worker_result, source, change=change):
            raise
        result_revision = current_revision
    semantic_worker = parse_worker_result(
        raw_worker_result,
        source,
        authorized_change=change,
    )
    application_raw = _application_owned_worker_result(
        raw_worker_result,
        source=source,
        change=change,
        current_revision=current_revision,
        result_revision=result_revision,
        request_comment_id=request_comment_id,
    )
    decoded = json.loads(application_raw)
    if not isinstance(decoded, dict):
        raise RuntimeError("application worker result is not an object")
    if _implementation_development_save(
        parse_effect_batch(application_raw, source, authorized_change=change)
    ):
        decoded["_semantic_intent_version"] = 2
        return json.dumps(decoded, sort_keys=True, separators=(",", ":"))
    worker = parse_worker_result(application_raw, source, authorized_change=change)
    semantic_effects: list[dict[str, str]] = []
    control_candidates = [
        {
            "kind": requested.kind,
            "payload_json": requested.payload_json,
        }
        for requested in worker.requested_effects
    ]
    legacy_merge_number: int | None = None
    for candidate in control_candidates:
        payload = _effect_payload(candidate)
        candidate_number = None if payload is None else payload.get("number")
        if (
            payload is not None
            and payload.get("operation") == "pull-request-merge"
            and isinstance(candidate_number, int)
            and not isinstance(candidate_number, bool)
            and candidate_number > 0
        ):
            legacy_merge_number = candidate_number
            break
    is_archive_completion = (
        source.action == "finalize-change"
        and worker.typed_result.result.kind.value == "archive-ready"
    )
    if is_archive_completion:
        state, branch, branch_sha = _fresh_archive_state(
            repository,
            token,
            issue_number=source.issue_number,
            change=change,
            current_revision=current_revision,
            default_branch=default_branch,
        )
        if state in {"missing-branch", "stale-branch"}:
            semantic_effects.append(
                _effect_document(
                    GITHUB_MUTATION_KIND,
                    _fresh_workflow_dispatch_payload(
                        issue_number=source.issue_number,
                        change=change,
                        current_revision=current_revision,
                        default_branch=default_branch,
                    ),
                )
            )
        elif state == "missing-pr":
            if branch is None or branch_sha is None:
                raise RuntimeError("archive consequence branch observation is incomplete")
            semantic_effects.append(
                _effect_document(
                    GITHUB_MUTATION_KIND,
                    _archive_pr_create_payload(
                        issue_number=source.issue_number,
                        change=change,
                        branch=branch,
                        branch_sha=branch_sha,
                        default_branch=default_branch,
                    ),
                )
            )
        elif state in {"conflict", "indeterminate-branch"}:
            raise RuntimeError("archive pull-request/source consequence is indeterminate")
        else:
            semantic_effects.extend(
                _fresh_non_control_effects(
                    control_candidates,
                    source=source,
                    change=change,
                    repository=repository,
                    token=token,
                    current_revision=current_revision,
                    default_branch=default_branch,
                    skip_operations={"workflow-dispatch", "pull-request-create"},
                )
            )
            formal = _formal_body_for_worker(
                worker,
                source=source,
            )
            if formal is None:
                raise RuntimeError("application formal result evidence is missing")
            semantic_effects.append(
                _effect_document(
                    "issue-comment",
                    {"issue_number": source.issue_number, "body": formal},
                )
            )
    elif (
        source.action in {"merge-implementation-pr", "merge-archive-pr"}
        and worker.typed_result.result.kind.value == "merged"
    ):
        semantic_effects.extend(
            _fresh_non_control_effects(
                control_candidates,
                source=source,
                change=change,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
                skip_operations={"pull-request-merge", "ref-delete"},
            )
        )
        closed_merge: list[dict[str, str]] = []
        merge_effect = _fresh_merge_consequence_effect(
            source=source,
            change=change,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            requested_number=legacy_merge_number,
            # Share one observation within this projection only. Explicit
            # legacy targets retain their own qualification; the existing
            # effect guard still freshly rechecks before use.
            observed_carrier=(observed_merge if legacy_merge_number is None else None),
            observe_closed_merge=closed_merge.append,
        )
        semantic_effects.extend(closed_merge)
        if merge_effect is not None:
            semantic_effects.append(merge_effect)
        if closed_merge or merge_effect is None:
            formal = _formal_body_for_worker(worker, source=source)
            if formal is None:
                raise RuntimeError("application formal result evidence is missing")
            semantic_effects.append(
                _effect_document(
                    "issue-comment",
                    {"issue_number": source.issue_number, "body": formal},
                )
            )
    else:
        semantic_effects.extend(
            _fresh_non_control_effects(
                control_candidates,
                source=source,
                change=change,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
                skip_operations=set(),
            )
        )
        if (
            source.action == "finalize-archive"
            and worker.typed_result.result.kind.value == "lifecycle-complete"
            and not merged_pr_readiness_complete(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                action=source.action,
                change=change,
                current_revision=current_revision,
            )
        ):
            raise RuntimeError("final archive consequence is not successor-ready")
        formal = _formal_body_for_worker(worker, source=source)
        if formal is None:
            raise RuntimeError("application formal result evidence is missing")
        semantic_effects.append(
            _effect_document("issue-comment", {"issue_number": source.issue_number, "body": formal})
        )
    decoded["requested_effects"] = semantic_effects
    # The accepted intent retains semantic evidence.  The formal body built
    # above is an invocation-local projection and is rebuilt on every wake.
    decoded["result_content"] = semantic_worker.result_content
    decoded["_semantic_intent_version"] = 2
    return json.dumps(decoded, sort_keys=True, separators=(",", ":"))


def _fresh_non_control_effects(
    candidates: Sequence[Mapping[str, object]],
    *,
    source: WorkerRequest,
    change: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    skip_operations: set[str],
) -> list[dict[str, str]]:
    effects: list[dict[str, str]] = []
    for candidate in candidates:
        kind = candidate.get("kind")
        if kind == "issue-comment":
            payload = _effect_payload(candidate)
            if payload is None:
                raise RuntimeError("application evidence comment payload is invalid")
            body = payload.get("body")
            if not isinstance(body, str):
                raise RuntimeError("application evidence comment body is invalid")
            marker = _marker(body)
            if marker in _FORMAL_RESULT_MARKERS:
                continue
            effects.append(_effect_document("issue-comment", payload))
            continue
        if kind != GITHUB_MUTATION_KIND:
            raise RuntimeError("application consequence effect kind is invalid")
        payload = _effect_payload(candidate)
        if payload is None:
            raise RuntimeError("application consequence control payload is invalid")
        operation = payload.get("operation")
        if operation in skip_operations:
            continue
        fresh = _fresh_control_effect(
            raw_effect=candidate,
            source=source,
            change=change,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
        )
        if fresh is not None:
            effects.append(_effect_document(GITHUB_MUTATION_KIND, fresh))
    return effects


def _rebind_application_result_revision(
    raw_worker_result: str, revision: str, *, rebind_checkpoint: bool = True
) -> str:
    """Bind deferred checkpoint/formal evidence to a proven materialized head."""

    if _SHA.fullmatch(revision) is None:
        raise ValueError("application result revision is invalid")
    decoded = json.loads(raw_worker_result)
    if not isinstance(decoded, dict):
        raise ValueError("application worker result must be a JSON object")
    requested = decoded.get("requested_effects", [])
    if not isinstance(requested, list):
        raise ValueError("application worker result requested effects are invalid")
    rebound = False
    updated_requested: list[object] = []
    for raw_effect in requested:
        if not isinstance(raw_effect, Mapping) or raw_effect.get("kind") != "issue-comment":
            updated_requested.append(raw_effect)
            continue
        payload_json = raw_effect.get("payload_json")
        if not isinstance(payload_json, str):
            updated_requested.append(raw_effect)
            continue
        try:
            payload = json.loads(payload_json)
        except json.JSONDecodeError:
            updated_requested.append(raw_effect)
            continue
        body = payload.get("body") if isinstance(payload, Mapping) else None
        if not isinstance(body, str) or _marker(body) not in (
            _FORMAL_RESULT_MARKERS | {"SLICE_CHECKPOINT"}
        ):
            updated_requested.append(raw_effect)
            continue
        if _marker(body) == "SLICE_CHECKPOINT" and not rebind_checkpoint:
            updated_requested.append(raw_effect)
            continue
        lines = body.splitlines()
        revision_indexes = [
            index for index, line in enumerate(lines) if line.startswith("Revision:")
        ]
        if len(revision_indexes) != 1:
            raise ValueError("application formal result revision is ambiguous")
        lines[revision_indexes[0]] = f"Revision: {revision}"
        updated_body = "\n".join(lines) + ("\n" if body.endswith("\n") else "")
        updated_payload = dict(payload)
        updated_payload["body"] = updated_body
        updated_effect = dict(raw_effect)
        updated_effect["payload_json"] = json.dumps(updated_payload, sort_keys=True)
        updated_requested.append(updated_effect)
        if _marker(body) in _FORMAL_RESULT_MARKERS:
            decoded["result_content"] = updated_body
        rebound = True
    if rebound:
        decoded["requested_effects"] = updated_requested
    return json.dumps(decoded, sort_keys=True, separators=(",", ":"))


def _qualified_committed_implementation_result(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    worker_result: WorkerActionResult,
    change: str,
    current_revision: str,
    request_comment_id: int,
) -> tuple[str, str, tuple[str, str]] | None:
    """Reuse the canonical formal frontier before treating ACCEPT as committed.

    ACCEPT alone cannot settle an implementation. Only its exact Actions
    ACTION_RESULT, still qualified as the current successor, ends the
    historical materialization write boundary. Return revision, correlation,
    and successor for the already committed consequence.
    """
    if source.role != "executor" or source.action != "implement-change":
        return None
    successor = next_action(worker_result.typed_result.action, worker_result.typed_result.result)
    if successor is None:
        return None
    successor_routing = (role_for(successor).value, successor.value)
    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.state != "open"
        or observation.change != change
        or observation.routing != successor_routing
    ):
        return None
    comments = _paged_github_list(
        repository, token, f"issues/{source.issue_number}/comments?sort=created"
    )
    lifecycle = _paged_github_list(repository, token, f"issues/{source.issue_number}/timeline")
    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=change,
        state=observation.state,
        current_routing=observation.routing,
        comments=comments,
        lifecycle_events=lifecycle,
        current_revision=current_revision,
        mode="current",
        expected_routing=successor_routing,
    )
    if not qualification.events:
        return None
    latest = qualification.events[-1]
    if latest.default_branch_revision is None:
        return None
    if latest.default_branch_revision != current_revision:
        if not _authorization_revision_is_ancestor(
            repository, token, latest.default_branch_revision, current_revision
        ):
            return None
        qualification = replace(
            qualification,
            authorization_ancestry=((latest.default_branch_revision, current_revision),),
        )
    from investment_strategy.issue_comment_bridge import bind_historical_archive_settlement

    qualification = bind_historical_archive_settlement(
        qualification,
        comments,
        repository=repository,
        token=token,
        read=_github_json,
    )
    decision = qualify_current_formal_consequence(qualification)
    event = decision.event
    if (
        not decision.qualified
        or not isinstance(event, FormalLifecycleEvent)
        or not event.valid
        or event.issue_number != source.issue_number
        or event.change != change
        or (event.role, event.action) != (source.role, source.action)
        or event.result_kind != worker_result.typed_result.result.kind.value
        or event.successor != successor_routing
        or event.revision is None
        or event.application_correlation is None
    ):
        return None
    original = [
        comment
        for comment in comments
        if comment.get("id") == event.comment_id
        and parse_formal_result(comment, current_revision=current_revision) == event
    ]
    if len(original) != 1:
        # A synthetic checkpoint frontier is not a committed ACTION_RESULT.
        return None
    expected_correlation = formal_application_correlation(
        source,
        change=change,
        result_kind=event.result_kind,
        current_revision=event.application_correlation.rsplit(":", 1)[-1],
        request_comment_id=request_comment_id,
    )
    if event.application_correlation != expected_correlation:
        return None
    return event.revision, event.application_correlation, successor_routing


def _accepted_checkpoint_already_durable(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    request_comment_id: int,
) -> bool:
    """Use the canonical trusted comment observer before altering a checkpoint.

    A partial accepted invocation may have written its old, exact checkpoint
    but lost the formal-result response. Rebinding that durable comment to a
    later carrier head would create a duplicate. The existing trusted comment
    is reconciled read-only; only a genuinely absent checkpoint may be bound
    to the newly proven head.
    """
    parsed = parse_worker_result(raw_worker_result, source)
    checkpoints = [
        StagedEffect(effect.kind, effect.payload_json)
        for effect in parsed.requested_effects
        if effect.kind == "issue-comment"
        and isinstance((payload := _effect_payload({"payload_json": effect.payload_json})), Mapping)
        and isinstance(payload.get("body"), str)
        and _marker(cast(str, payload["body"])) == "SLICE_CHECKPOINT"
    ]
    if not checkpoints:
        # A non-completion ACCEPTED result has no checkpoint obligation.
        # Its original Effect remains separately qualified and read-only.
        return False
    if len(checkpoints) != 1:
        raise RuntimeError("accepted implementation checkpoint identity is incomplete")
    adapter = GitHubEffectAdapter(
        repository,
        token,
        source,
        authorized_change=parsed.change,
        current_revision=current_revision,
        expected_result_kind=parsed.typed_result.result.kind.value,
        request_comment_id=request_comment_id,
        accepted_intent=True,
    )
    return adapter.observe_postcondition(checkpoints[0])


def _activation_result_body(
    worker_result: WorkerActionResult,
    *,
    source: WorkerRequest,
    change: str,
    result_revision: str,
    current_revision: str,
    request_comment_id: int,
) -> tuple[str, str, tuple[str, str]]:
    """Bind preactivation semantic output to application-owned formal identity."""

    if source != WorkerRequest(source.issue_number, "lead", "propose-change"):
        raise RuntimeError("first activation requires Lead / propose-change")
    if (
        worker_result.change != "unset"
        or worker_result.typed_result.result.kind.value != _FIRST_ACTIVATION_RESULT
    ):
        raise RuntimeError("first activation worker result is not activation-ready")
    successor = next_action(worker_result.typed_result.action, worker_result.typed_result.result)
    if successor is None:
        raise RuntimeError("first activation result has no formal successor")
    successor_routing = (role_for(successor).value, successor.value)
    if successor_routing != ("reviewer", "review-openspec"):
        raise RuntimeError("first activation successor is not review-openspec")

    body = worker_result.result_content
    expected_result = worker_result.typed_result.result.kind.value.upper().replace("-", "_")
    if (
        _marker(body) != "ACTION_RESULT"
        or _field(body, "Workflow") != f"#{source.issue_number}"
        or _field(body, "Change") != "unset"
        or _field(body, "Action") != source.action
        or _field(body, "Role") != source.role
        or _field(body, "Result") != expected_result
        or _field(body, "Default-Branch-Revision") != current_revision
        or _SHA.fullmatch(_field(body, "Revision") or "") is None
        or len(_field_values(body, "Application-Correlation")) > 0
        or len(_field_values(body, "Repository-derived successor")) > 0
    ):
        raise RuntimeError("first activation result_content is not a bounded canonical result")

    updated, count = _CHANGE_LINE.subn(f"Change: {change}", body, count=1)
    if count != 1:
        raise RuntimeError("first activation result Change binding is ambiguous")
    if _SHA.fullmatch(result_revision) is None:
        raise RuntimeError("first activation result revision is invalid")
    updated, count = re.subn(
        r"(?m)^Revision:\s*[0-9a-f]{40}\s*$",
        f"Revision: {result_revision}",
        updated,
        count=1,
    )
    if count != 1:
        raise RuntimeError("first activation result revision binding is ambiguous")
    correlation = formal_application_correlation(
        source,
        change=change,
        result_kind=worker_result.typed_result.result.kind.value,
        current_revision=current_revision,
        request_comment_id=request_comment_id,
    )
    lines = updated.splitlines()
    anchors = [
        index
        for index, line in enumerate(lines)
        if line.startswith(("Revision:", "Default-Branch-Revision:"))
    ]
    if not anchors:
        raise RuntimeError("first activation result has no revision anchor")
    insert_at = max(anchors) + 1
    lines[insert_at:insert_at] = [
        f"Application-Correlation: {correlation}",
        "Repository-derived successor: Reviewer / review-openspec",
    ]
    suffix = "\n" if body.endswith("\n") else ""
    return "\n".join(lines) + suffix, correlation, successor_routing


def _fresh_preactivation_source(
    repository: str,
    token: str,
    source: WorkerRequest,
) -> None:
    preflight = acquire_current_github_preflight(repository, token)
    decision = classify_dispatch(preflight)
    if (
        decision.disposition != "AUTHORIZE"
        or decision.selected_issue_id != source.issue_number
        or decision.selected_routing != (source.role, source.action)
    ):
        raise RuntimeError("first activation source is no longer current")
    matching = tuple(item for item in preflight.issues if item.issue_number == source.issue_number)
    if (
        len(matching) != 1
        or matching[0].state != "open"
        or matching[0].change != "unset"
        or matching[0].routing != (source.role, source.action)
    ):
        raise RuntimeError("first activation source identity is no longer preactivation")


def _persist_activation_result(
    body: str,
    *,
    repository: str,
    token: str,
    issue_number: int,
) -> int:
    return persist_native_application_evidence_comment(
        body=body,
        repository=repository,
        token=token,
        issue_number=issue_number,
        errors=(
            "first activation has duplicate application result evidence",
            "first activation result comment id is invalid",
            "first activation result postcondition was not observed",
            "first activation result fresh postcondition was not observed",
        ),
        read=_github_json,
        list_comments=_paged_github_list,
    )


def _formal_qualification(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    current_revision: str,
    expected_result_kind: str,
    expected_application_correlation: str,
    current_routing: tuple[str, str],
    expected_routing: tuple[str, str] | None,
    mode: Literal["current", "pending"],
) -> bool:
    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.state != "open"
        or observation.routing != current_routing
    ):
        return False
    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created",
    )
    lifecycle = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/timeline",
    )
    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=change,
        state=observation.state,
        current_routing=observation.routing,
        comments=comments,
        current_revision=current_revision,
        mode=mode,
        expected_routing=expected_routing,
        expected_terminal=False,
        source_routing=(source.role, source.action) if mode == "pending" else None,
        expected_result_kind=expected_result_kind if mode == "pending" else None,
        expected_application_correlation=(
            expected_application_correlation if mode == "pending" else None
        ),
        lifecycle_events=lifecycle,
    )
    from investment_strategy.issue_comment_bridge import bind_historical_archive_settlement

    qualification = bind_historical_archive_settlement(
        qualification,
        comments,
        repository=repository,
        token=token,
        read=_github_json,
    )
    return qualify_current_formal_consequence(qualification).qualified


def _issue_label_names(issue: Mapping[str, object]) -> list[str]:
    raw_labels = issue.get("labels")
    if not isinstance(raw_labels, list):
        raise RuntimeError("first activation Issue labels are incomplete")
    names: list[str] = []
    for item in raw_labels:
        if not isinstance(item, Mapping) or not isinstance(item.get("name"), str):
            raise RuntimeError("first activation Issue label identity is incomplete")
        names.append(cast(str, item["name"]))
    return names


def _existing_activation_correlation(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    result_revision: str,
    current_revision: str,
    result_kind: str,
    successor_routing: tuple[str, str],
) -> str | None:
    """Reuse one exact pending result instead of replaying semantic work."""

    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created",
    )
    matching: list[str] = []
    for comment in comments:
        event = parse_formal_result(comment, current_revision=current_revision)
        if (
            event is None
            or not event.valid
            or event.issue_number != source.issue_number
            or event.change != change
            or (event.role, event.action) != (source.role, source.action)
            or event.result_kind != result_kind
            or event.revision != result_revision
            or event.default_branch_revision != current_revision
            or event.successor != successor_routing
            or event.terminal
            or event.application_correlation is None
        ):
            continue
        matching.append(event.application_correlation)
    if len(matching) > 1:
        raise RuntimeError("first activation has ambiguous exact pending result evidence")
    if not matching:
        return None
    correlation = matching[0]
    if not _formal_qualification(
        repository=repository,
        token=token,
        source=source,
        change=change,
        current_revision=current_revision,
        expected_result_kind=result_kind,
        expected_application_correlation=correlation,
        current_routing=(source.role, source.action),
        expected_routing=successor_routing,
        mode="pending",
    ):
        raise RuntimeError(
            "existing first activation result is no longer a valid pending consequence"
        )
    return correlation


def _complete_first_activation(
    *,
    raw_worker_result: str,
    materialization: Mapping[str, object],
    target: ValidationResourceTarget,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    accepted_authorization_revision: str,
    default_branch: str,
    request_comment_id: int,
    allow_pending_continuation: bool = False,
) -> None:
    """Persist result first, then atomically promote Change and successor routing."""

    worker_result = parse_worker_result(raw_worker_result, source)
    body, proposed_correlation, successor_routing = _activation_result_body(
        worker_result,
        source=source,
        change=target.change,
        result_revision=target.revision,
        current_revision=current_revision,
        request_comment_id=request_comment_id,
    )
    _fresh_preactivation_source(repository, token, source)
    correlation = _existing_activation_correlation(
        repository=repository,
        token=token,
        source=source,
        change=target.change,
        result_revision=target.revision,
        current_revision=current_revision,
        result_kind=worker_result.typed_result.result.kind.value,
        successor_routing=successor_routing,
    )
    if correlation is None:
        _persist_activation_result(
            body,
            repository=repository,
            token=token,
            issue_number=source.issue_number,
        )
        correlation = proposed_correlation
    _fresh_preactivation_source(repository, token, source)

    if not _formal_qualification(
        repository=repository,
        token=token,
        source=source,
        change=target.change,
        current_revision=current_revision,
        expected_result_kind=worker_result.typed_result.result.kind.value,
        expected_application_correlation=correlation,
        current_routing=(source.role, source.action),
        expected_routing=successor_routing,
        mode="pending",
    ):
        raise RuntimeError("first activation pending formal consequence is not qualified")

    fresh_target = observe_materialization_target(
        materialization,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=accepted_authorization_revision,
        allow_pending_continuation=allow_pending_continuation,
    )
    if fresh_target != target:
        raise RuntimeError("first activation validation target changed before promotion")
    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    issue_body = None if issue is None else issue.get("body")
    if (
        issue is None
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != "unset"
        or observation.routing != (source.role, source.action)
        or not isinstance(issue_body, str)
        or _CHANGE_LINE.findall(issue_body) != ["unset"]
    ):
        raise RuntimeError("first activation source changed before atomic promotion")

    updated_body, count = _CHANGE_LINE.subn(
        f"Change: {target.change}",
        issue_body,
        count=1,
    )
    if count != 1:
        raise RuntimeError("first activation Change update is ambiguous")
    labels = [
        name for name in _issue_label_names(issue) if not name.startswith(_ROUTING_LABEL_PREFIXES)
    ]
    labels.append(f"action:{successor_routing[1]}")
    _github_json(
        repository,
        token,
        f"issues/{source.issue_number}",
        method="PATCH",
        payload={"body": updated_body, "labels": labels},
    )

    for attempt in range(_ACTIVATION_OBSERVATION_ATTEMPTS):
        final = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
        final_observation = None if final is None else normalize_github_issue(final)
        state_matches = bool(
            final_observation is not None
            and final_observation.authoritative
            and final_observation.state == "open"
            and final_observation.change == target.change
            and final_observation.routing == successor_routing
            and not final_observation.routing_debt
        )
        if state_matches and _formal_qualification(
            repository=repository,
            token=token,
            source=source,
            change=target.change,
            current_revision=current_revision,
            expected_result_kind=worker_result.typed_result.result.kind.value,
            expected_application_correlation=correlation,
            current_routing=successor_routing,
            expected_routing=None,
            mode="current",
        ):
            return
        if attempt + 1 < _ACTIVATION_OBSERVATION_ATTEMPTS:
            time.sleep(_ACTIVATION_OBSERVATION_DELAY_SECONDS)
    raise RuntimeError("first activation current formal postcondition was not qualified")


def _recovery_body(
    *,
    source: WorkerRequest,
    change: str,
    current_revision: str,
    failed_authorization_revision: str,
    request_comment_id: int,
) -> str:
    return "\n".join(
        (
            _RECOVERY_MARKER,
            f"Workflow: #{source.issue_number}",
            f"Change: {change}",
            "Source: Lead / propose-change",
            "Target: Lead / resolve-question",
            f"Default-Branch-Revision: {current_revision}",
            f"Failed-Authorization-Revision: {failed_authorization_revision}",
            f"Request-Comment-ID: {request_comment_id}",
            f"Reason: {_RECOVERY_REASON}",
        )
    )


def _authorization_revision_is_ancestor(
    repository: str,
    token: str,
    failed_revision: str,
    current_revision: str,
) -> bool:
    if failed_revision == current_revision:
        return False
    comparison = _as_mapping(
        _github_json(repository, token, f"compare/{failed_revision}...{current_revision}")
    )
    base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
    return bool(
        comparison is not None
        and comparison.get("status") == "ahead"
        and base_commit is not None
        and base_commit.get("sha") == failed_revision
    )


def _partial_activation_carrier_matches(
    materialization: Mapping[str, object],
    source: WorkerRequest,
    *,
    repository: str,
    token: str,
    failed_revision: str,
    default_branch: str,
) -> bool:
    request = find_materialization_payload(materialization, source)
    if (
        request is None
        or request.expected_change != "unset"
        or request.base_sha != failed_revision
        or request.change in {"", "unset"}
        or any(file.expected_sha is not None for file in request.files)
    ):
        return False
    ref = _as_mapping(
        _github_json(
            repository,
            token,
            f"git/ref/heads/{request.branch}",
        )
    )
    ref_object = None if ref is None else _as_mapping(ref.get("object"))
    head_sha = None if ref_object is None else ref_object.get("sha")
    if not isinstance(head_sha, str) or _SHA.fullmatch(head_sha) is None:
        return False

    commit = _as_mapping(_github_json(repository, token, f"git/commits/{head_sha}"))
    raw_parents = None if commit is None else commit.get("parents")
    if (
        commit is None
        or commit.get("message") != request.message
        or not isinstance(raw_parents, list)
        or len(raw_parents) != 1
    ):
        return False
    parent = _as_mapping(raw_parents[0])
    tree = _as_mapping(commit.get("tree"))
    tree_sha = None if tree is None else tree.get("sha")
    if parent is None or parent.get("sha") != failed_revision or not isinstance(tree_sha, str):
        return False

    tree_payload = _as_mapping(_github_json(repository, token, f"git/trees/{tree_sha}?recursive=1"))
    raw_entries = None if tree_payload is None else tree_payload.get("tree")
    if not isinstance(raw_entries, list):
        return False
    entries: dict[str, str] = {}
    for raw_entry in raw_entries:
        entry = _as_mapping(raw_entry)
        if entry is None:
            continue
        path = entry.get("path")
        sha = entry.get("sha")
        if isinstance(path, str) and isinstance(sha, str):
            entries[path] = sha
    if any(entries.get(file.path) != file.blob_sha for file in request.files):
        return False

    owner = repository.split("/", 1)[0]
    head_query = quote(f"{owner}:{request.branch}", safe="")
    base_query = quote(default_branch, safe="")
    pulls = _github_json(
        repository,
        token,
        f"pulls?state=all&head={head_query}&base={base_query}&per_page=100",
    )
    if not isinstance(pulls, list) or len(pulls) != 1:
        return False
    pr = _as_mapping(pulls[0])
    pr_head = None if pr is None else _as_mapping(pr.get("head"))
    pr_base = None if pr is None else _as_mapping(pr.get("base"))
    head_repo = None if pr_head is None else _as_mapping(pr_head.get("repo"))
    base_repo = None if pr_base is None else _as_mapping(pr_base.get("repo"))
    body = None if pr is None else pr.get("body")
    return bool(
        pr is not None
        and pr.get("state") == "open"
        and pr_head is not None
        and pr_head.get("ref") == request.branch
        and pr_head.get("sha") == head_sha
        and pr_base is not None
        and pr_base.get("ref") == default_branch
        and head_repo is not None
        and head_repo.get("full_name") == repository
        and base_repo is not None
        and base_repo.get("full_name") == repository
        and isinstance(body, str)
        and re.search(rf"(?mi)^\s*Refs\s+#{source.issue_number}\s*$", body) is not None
    )


def _persist_recovery_comment(
    body: str,
    *,
    repository: str,
    token: str,
    issue_number: int,
) -> int:
    return persist_native_application_evidence_comment(
        body=body,
        repository=repository,
        token=token,
        issue_number=issue_number,
        errors=(
            "partial activation recovery evidence is duplicated",
            "partial activation recovery comment id is invalid",
            "partial activation recovery comment postcondition was not observed",
            "partial activation recovery fresh comment was not observed",
        ),
        read=_github_json,
        list_comments=_paged_github_list,
    )


def _unbound_first_activation_result_matches(
    *,
    worker_result: WorkerActionResult,
    source: WorkerRequest,
    accepted_intent: ApplicationDecisionRecord,
    repository: str,
    token: str,
    current_revision: str,
    request_comment_id: int,
) -> bool:
    if (
        accepted_intent.disposition != "ACCEPTED"
        or accepted_intent.issue_number != source.issue_number
        or accepted_intent.role != source.role
        or accepted_intent.action != source.action
        or accepted_intent.change != "unset"
        or accepted_intent.result_kind != _FIRST_ACTIVATION_RESULT
        or accepted_intent.request_comment_id != request_comment_id
        or accepted_intent.worker_result_sha256
        != hashlib.sha256(accepted_intent.raw_worker_result.encode("utf-8")).hexdigest()
        or source != WorkerRequest(source.issue_number, "lead", "propose-change")
        or _SHA.fullmatch(accepted_intent.authorization_revision) is None
        or _SHA.fullmatch(current_revision) is None
    ):
        return False

    try:
        current_projection = _application_owned_worker_result(
            accepted_intent.raw_worker_result,
            source=source,
            change="unset",
            current_revision=current_revision,
            # Before the OpenSpec target has passed exact-head validation,
            # first-activation projection binds its temporary result revision
            # to the current default branch.  The durable malformed result is
            # checked independently below against the original authorization.
            result_revision=current_revision,
            request_comment_id=request_comment_id,
        )
        expected_current = parse_worker_result(
            current_projection,
            source,
            authorized_change="unset",
        )
        accepted_projection = _application_owned_worker_result(
            accepted_intent.raw_worker_result,
            source=source,
            change="unset",
            current_revision=accepted_intent.authorization_revision,
            result_revision=accepted_intent.authorization_revision,
            request_comment_id=request_comment_id,
        )
        accepted_result = parse_worker_result(
            accepted_projection,
            source,
            authorized_change="unset",
        )
    except (TypeError, ValueError, RuntimeError, json.JSONDecodeError):
        return False

    body = _formal_result_body(worker_result, source=source)
    if body is None:
        return False
    if (
        worker_result.issue_number != source.issue_number
        or worker_result.role != source.role
        or worker_result.action != source.action
        or worker_result.change != "unset"
        or worker_result.typed_result.result.kind.value != _FIRST_ACTIVATION_RESULT
        or body != expected_current.result_content
        or _marker(body) != "ACTION_RESULT"
        or _field(body, "Workflow") != f"#{source.issue_number}"
        or _field(body, "Change") != "unset"
        or _field(body, "Action") != source.action
        or _field(body, "Role") != source.role
        or _field(body, "Result") != _FIRST_ACTIVATION_RESULT.upper().replace("-", "_")
        or _field(body, "Revision") != current_revision
        or _field(body, "Default-Branch-Revision") != current_revision
        or _field(body, "Application-Correlation") is not None
        or _field(body, "Repository-derived successor") is not None
    ):
        return False
    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created",
    )
    matches = tuple(
        comment
        for comment in comments
        if is_github_actions_comment(comment)
        and comment.get("body") == accepted_result.result_content
    )
    return len(matches) == 1


def _repair_partial_first_activation_route(
    *,
    raw_worker_result: str,
    materialization: Mapping[str, object],
    accepted_intent: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    request_comment_id: int,
) -> bool:
    """Restore only the source route after an invalid pre-validation projection."""

    if (
        request_comment_id != accepted_intent.request_comment_id
        or source != WorkerRequest(source.issue_number, "lead", "propose-change")
        or accepted_intent.change != "unset"
    ):
        return False
    try:
        worker_result = parse_worker_result(
            raw_worker_result,
            source,
            authorized_change="unset",
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if (
        worker_result.change != "unset"
        or worker_result.typed_result.result.kind.value != _FIRST_ACTIVATION_RESULT
    ):
        return False
    parsed = find_materialization_payload(materialization, source)
    if (
        parsed is None
        or parsed.expected_change != "unset"
        or parsed.base_sha != accepted_intent.authorization_revision
        or parsed.change in {"", "unset"}
    ):
        return False
    if current_revision != accepted_intent.authorization_revision:
        if not _authorization_revision_is_ancestor(
            repository,
            token,
            accepted_intent.authorization_revision,
            current_revision,
        ):
            return False
        comparison = _as_mapping(
            _github_json(
                repository,
                token,
                f"compare/{accepted_intent.authorization_revision}...{current_revision}",
            )
        )
        raw_files = None if comparison is None else comparison.get("files")
        base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
        if (
            comparison is None
            or comparison.get("status") != "ahead"
            or base_commit is None
            or base_commit.get("sha") != accepted_intent.authorization_revision
            or not isinstance(raw_files, list)
        ):
            return False
        changed_paths = {
            filename
            for raw_file in raw_files
            for filename in ((raw_file.get("filename") if isinstance(raw_file, Mapping) else None),)
            if isinstance(filename, str)
        }
        if changed_paths.intersection(file.path for file in parsed.files):
            return False
    if _fresh_branch_head(repository, token, default_branch) != current_revision:
        return False
    if not _partial_activation_carrier_matches(
        materialization,
        source,
        repository=repository,
        token=token,
        failed_revision=accepted_intent.authorization_revision,
        default_branch=default_branch,
    ):
        return False
    if not _unbound_first_activation_result_matches(
        worker_result=worker_result,
        source=source,
        accepted_intent=accepted_intent,
        repository=repository,
        token=token,
        current_revision=current_revision,
        request_comment_id=request_comment_id,
    ):
        return False

    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        issue is None
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != "unset"
        or observation.routing != ("reviewer", "review-openspec")
        or not isinstance(issue.get("body"), str)
        or _CHANGE_LINE.findall(cast(str, issue["body"])) != ["unset"]
    ):
        return False
    unrelated_labels = [
        name for name in _issue_label_names(issue) if not name.startswith(_ROUTING_LABEL_PREFIXES)
    ]
    repaired_labels = [*unrelated_labels, f"action:{source.action}"]

    # Re-read the exact target immediately before this sole repair mutation.
    fresh_issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    fresh_observation = None if fresh_issue is None else normalize_github_issue(fresh_issue)
    if (
        fresh_issue is None
        or fresh_observation is None
        or not fresh_observation.authoritative
        or fresh_observation.state != "open"
        or fresh_observation.change != "unset"
        or fresh_observation.routing != ("reviewer", "review-openspec")
        or fresh_issue.get("body") != issue.get("body")
    ):
        raise RuntimeError("partial first activation repair target changed before mutation")
    _github_json(
        repository,
        token,
        f"issues/{source.issue_number}",
        method="PATCH",
        payload={"labels": repaired_labels},
    )
    final = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    final_observation = None if final is None else normalize_github_issue(final)
    final_labels = [] if final is None else _issue_label_names(final)
    if (
        final is None
        or final_observation is None
        or not final_observation.authoritative
        or final_observation.state != "open"
        or final_observation.change != "unset"
        or final_observation.routing != (source.role, source.action)
        or final.get("body") != issue.get("body")
        or sorted(name for name in final_labels if not name.startswith(_ROUTING_LABEL_PREFIXES))
        != sorted(unrelated_labels)
    ):
        raise RuntimeError("partial first activation repair postcondition was not observed")
    return True


def _recover_partial_first_activation(
    *,
    request: ApplicationRequest,
    event: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> bool:
    if request.authorization_revision == current_revision:
        return False
    source = _claimed_source(request.raw_worker_result)
    if source is None:
        return False
    if (source.role, source.action) != _RECOVERY_SOURCE:
        return False
    worker_result = parse_worker_result(request.raw_worker_result, source)
    if (
        worker_result.change != "unset"
        or worker_result.typed_result.result.kind.value != _FIRST_ACTIVATION_RESULT
    ):
        return False
    materializations = _materialization_effects(request.raw_worker_result, source)
    if len(materializations) != 1:
        return False
    materialization = materializations[0]
    parsed = find_materialization_payload(materialization, source)
    if parsed is None or parsed.expected_change != "unset" or parsed.change in {"", "unset"}:
        return False
    event_comment = _as_mapping(event.get("comment"))
    request_comment_id = None if event_comment is None else _positive_int(event_comment.get("id"))
    if request_comment_id is None:
        return False
    if not _authorization_revision_is_ancestor(
        repository,
        token,
        request.authorization_revision,
        current_revision,
    ):
        return False
    if not _partial_activation_carrier_matches(
        materialization,
        source,
        repository=repository,
        token=token,
        failed_revision=request.authorization_revision,
        default_branch=default_branch,
    ):
        return False

    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        issue is None
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != parsed.change
    ):
        return False
    comments = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created",
    )
    lifecycle = _paged_github_list(
        repository,
        token,
        f"issues/{source.issue_number}/timeline",
    )
    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=parsed.change,
        state=observation.state,
        current_routing=observation.routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle,
    )
    decision = qualify_current_formal_consequence(qualification)
    matching_recoveries = tuple(
        recovery
        for recovery in qualification.recovery_events
        if recovery.valid
        and recovery.request_comment_id == request_comment_id
        and recovery.failed_authorization_revision == request.authorization_revision
        and recovery.default_branch_revision == current_revision
        and recovery.change == parsed.change
    )
    recovery_matches_request = (
        len(qualification.recovery_events) == 1 and len(matching_recoveries) == 1
    )
    if (
        observation.routing == _RECOVERY_TARGET
        and decision.qualified
        and decision.reason == "current-administrative-recovery-route-qualified"
        and recovery_matches_request
    ):
        return True
    if (
        observation.routing != _RECOVERY_SOURCE
        or decision.qualified
        or (qualification.recovery_events and not recovery_matches_request)
        or any(event.change == parsed.change for event in qualification.events)
    ):
        return False

    if not recovery_matches_request:
        body = _recovery_body(
            source=source,
            change=parsed.change,
            current_revision=current_revision,
            failed_authorization_revision=request.authorization_revision,
            request_comment_id=request_comment_id,
        )
        _persist_recovery_comment(
            body,
            repository=repository,
            token=token,
            issue_number=source.issue_number,
        )

    fresh_issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    fresh_observation = None if fresh_issue is None else normalize_github_issue(fresh_issue)
    if (
        fresh_issue is None
        or fresh_observation is None
        or not fresh_observation.authoritative
        or fresh_observation.state != "open"
        or fresh_observation.change != parsed.change
        or fresh_observation.routing != _RECOVERY_SOURCE
    ):
        raise RuntimeError("partial activation changed before recovery routing repair")
    labels = [
        name
        for name in _issue_label_names(fresh_issue)
        if not name.startswith(_ROUTING_LABEL_PREFIXES)
    ]
    labels.append(f"action:{_RECOVERY_TARGET[1]}")
    _github_json(
        repository,
        token,
        f"issues/{source.issue_number}",
        method="PATCH",
        payload={"labels": labels},
    )

    recovery_source = WorkerRequest(source.issue_number, *_RECOVERY_TARGET)
    for attempt in range(_ACTIVATION_OBSERVATION_ATTEMPTS):
        if _formal_qualification(
            repository=repository,
            token=token,
            source=recovery_source,
            change=parsed.change,
            current_revision=current_revision,
            expected_result_kind="",
            expected_application_correlation="",
            current_routing=_RECOVERY_TARGET,
            expected_routing=None,
            mode="current",
        ):
            return True
        if attempt + 1 < _ACTIVATION_OBSERVATION_ATTEMPTS:
            time.sleep(_ACTIVATION_OBSERVATION_DELAY_SECONDS)
    raise RuntimeError("partial activation administrative recovery did not qualify")


def _resume_pending_accepted_merge_recovery(
    *,
    accepted: ApplicationDecisionRecord,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> bool:
    """Finish an interrupted recovery comment -> routing handoff, never MERGED."""

    if (
        accepted.disposition != "ACCEPTED"
        or accepted.result_kind != "merged"
        or accepted.role != "executor"
        or accepted.action not in {"merge-implementation-pr", "merge-archive-pr"}
    ):
        return False
    comments = _paged_github_list(
        repository, token, f"issues/{accepted.issue_number}/comments?sort=created"
    )
    recovery_candidates = [
        comment
        for comment in comments
        if is_github_actions_comment(comment)
        and isinstance(comment.get("body"), str)
        and cast(str, comment["body"]).startswith(_RECOVERY_MARKER + "\n")
        and _field(cast(str, comment["body"]), "Reason") == "accepted-merge-precondition-rejected"
        and _field(cast(str, comment["body"]), "Request-Comment-ID")
        == str(accepted.request_comment_id)
    ]
    if not recovery_candidates:
        return False
    if len(recovery_candidates) != 1:
        raise RuntimeError("accepted merge recovery evidence is duplicated")
    issue = _as_mapping(_github_json(repository, token, f"issues/{accepted.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        issue is None
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != accepted.change
    ):
        raise RuntimeError("accepted merge recovery current Issue is unavailable")
    timeline = _paged_github_list(repository, token, f"issues/{accepted.issue_number}/timeline")
    recovery_body = cast(str, recovery_candidates[0]["body"])
    recovery_revision = _field(recovery_body, "Default-Branch-Revision")
    revisions = {accepted.authorization_revision, recovery_revision}
    ancestry: list[tuple[str, str]] = []
    for revision in revisions:
        if revision == current_revision:
            continue
        if (
            revision is None
            or _SHA.fullmatch(revision) is None
            or not _authorization_revision_is_ancestor(
                repository, token, revision, current_revision
            )
        ):
            raise RuntimeError("accepted merge recovery ancestry is unqualified")
        ancestry.append((revision, current_revision))
    qualified = build_qualification_input(
        repository=repository,
        issue_number=accepted.issue_number,
        change=accepted.change,
        state=observation.state,
        current_routing=observation.routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=timeline,
        authorization_ancestry=tuple(ancestry),
    )
    matching = [
        event
        for event in qualified.recovery_events
        if event.valid
        and event.reason == "accepted-merge-precondition-rejected"
        and event.request_comment_id == accepted.request_comment_id
        and event.source == (accepted.role, accepted.action)
        and event.change == accepted.change
    ]
    if len(matching) != 1 or matching[0] != qualified.recovery_events[-1]:
        raise RuntimeError("accepted merge recovery provenance is not qualified")
    event = matching[0]
    target = event.target
    if target is None or event.pr_number is None or event.pr_head_sha is None:
        raise RuntimeError("accepted merge recovery target identity is incomplete")
    pr = _as_mapping(_github_json(repository, token, f"pulls/{event.pr_number}"))
    pr_head = None if pr is None else _as_mapping(pr.get("head"))
    if (
        pr is None
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or pr_head is None
        or pr_head.get("sha") != event.pr_head_sha
        or _fresh_branch_head(repository, token, default_branch) != current_revision
    ):
        raise RuntimeError("accepted merge recovery PR or main changed")

    if observation.routing == target:
        outcome = qualify_current_formal_consequence(qualified)
        if (
            not outcome.qualified
            or outcome.reason != "current-administrative-recovery-route-qualified"
        ):
            raise RuntimeError("accepted merge recovery current route is not qualified")
        fresh_dispatch = classify_dispatch(acquire_current_github_preflight(repository, token))
        if (
            fresh_dispatch.disposition != "AUTHORIZE"
            or fresh_dispatch.selected_issue_id != accepted.issue_number
            or fresh_dispatch.selected_routing != target
        ):
            raise RuntimeError("accepted merge recovery has no freshly dispatchable successor")
        return True
    if observation.routing != (accepted.role, accepted.action):
        raise RuntimeError("accepted merge recovery source routing changed")
    fresh = _as_mapping(_github_json(repository, token, f"issues/{accepted.issue_number}"))
    fresh_observation = None if fresh is None else normalize_github_issue(fresh)
    if (
        fresh is None
        or fresh_observation is None
        or not fresh_observation.authoritative
        or fresh_observation.routing != observation.routing
        or fresh.get("body") != issue.get("body")
        or _fresh_branch_head(repository, token, default_branch) != current_revision
    ):
        raise RuntimeError("accepted merge recovery route changed before write")
    fresh_pr = _as_mapping(_github_json(repository, token, f"pulls/{event.pr_number}"))
    fresh_pr_head = None if fresh_pr is None else _as_mapping(fresh_pr.get("head"))
    if (
        fresh_pr is None
        or fresh_pr.get("state") != "open"
        or fresh_pr.get("merged") is not False
        or fresh_pr_head is None
        or fresh_pr_head.get("sha") != event.pr_head_sha
    ):
        raise RuntimeError("accepted merge recovery PR changed before write")
    labels = [
        name for name in _issue_label_names(fresh) if not name.startswith(_ROUTING_LABEL_PREFIXES)
    ]
    labels.append(f"action:{target[1]}")
    _github_json(
        repository,
        token,
        f"issues/{accepted.issue_number}",
        method="PATCH",
        payload={"labels": labels},
    )
    after = _as_mapping(_github_json(repository, token, f"issues/{accepted.issue_number}"))
    after_observation = None if after is None else normalize_github_issue(after)
    if (
        after is None
        or after_observation is None
        or after_observation.routing != target
        or after_observation.change != accepted.change
        or after.get("body") != issue.get("body")
        or sorted(
            name
            for name in _issue_label_names(after)
            if not name.startswith(_ROUTING_LABEL_PREFIXES)
        )
        != sorted(
            name
            for name in _issue_label_names(issue)
            if not name.startswith(_ROUTING_LABEL_PREFIXES)
        )
    ):
        raise RuntimeError("accepted merge recovery routing postcondition is absent")
    fresh_dispatch = classify_dispatch(acquire_current_github_preflight(repository, token))
    if (
        fresh_dispatch.disposition != "AUTHORIZE"
        or fresh_dispatch.selected_issue_id != accepted.issue_number
        or fresh_dispatch.selected_routing != target
    ):
        raise RuntimeError("accepted merge recovery has no freshly dispatchable successor")
    return True


def _recover_deterministic_accepted_merge_failure(
    *,
    result: ApplyResult,
    batch: object,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    request_comment_id: int,
    original_no_call: bool = False,
) -> bool:
    """Dispose of a rejected accepted merge without replacing or replaying MERGED.

    This is an application-owned administrative recovery, not a semantic
    ACTION_RESULT or a second merge attempt. Only a proven zero-write,
    deterministic integration prerequisite may activate the existing model's
    lifecycle-violation successor. An unknown write or incomplete Git proof
    never qualifies.
    """

    from investment_strategy.scheduled_agent_effects import EffectBatch

    if (
        source.role != "executor"
        or source.action not in {"merge-implementation-pr", "merge-archive-pr"}
        or not isinstance(batch, EffectBatch)
        or batch.typed_result is None
        or batch.typed_result.result.kind.value != "merged"
    ):
        return False
    recovery = result.recovery_evidence
    rejection = None if recovery is None else recovery.rejection
    if (
        result.applied
        or recovery is None
        or recovery.mutation_status != "not-complete"
        or recovery.unfinished_boundary != "effect-precondition"
        or recovery.completed_effect_indexes
        or recovery.completed_effect_sha256
        or rejection is None
        or getattr(rejection.classification, "value", rejection.classification)
        != "effect-precondition-unsatisfied"
        or recovery.failed_effect_kind != GITHUB_MUTATION_KIND
        or recovery.failed_effect_index < 0
        or recovery.failed_effect_index >= len(batch.effects)
    ):
        return False
    effect = batch.effects[recovery.failed_effect_index]
    payload = _effect_payload({"payload_json": effect.payload_json})
    if (
        effect.kind != GITHUB_MUTATION_KIND
        or hashlib.sha256(effect.payload_json.encode("utf-8")).hexdigest()
        != recovery.failed_effect_sha256
        or payload is None
        or payload.get("operation") != "pull-request-merge"
        or not isinstance(payload.get("number"), int)
        or isinstance(payload.get("number"), bool)
        or _SHA.fullmatch(str(payload.get("expected_head_sha"))) is None
    ):
        return False

    decision = _application_decision_comment_for_request(
        repository=repository,
        token=token,
        issue_number=source.issue_number,
        request_comment_id=request_comment_id,
    )
    if decision is None:
        return False
    accepted, accepted_body = decision
    if (
        accepted.disposition != "ACCEPTED"
        or accepted.issue_number != source.issue_number
        or (accepted.role, accepted.action) != (source.role, source.action)
        or accepted.result_kind != "merged"
        or not isinstance(accepted.change, str)
        or accepted.change == "unset"
    ):
        return False

    # A newly observed PR conflict or fully qualified implementation-owned
    # reconciliation is actionable. Missing evidence, a pending mergeability
    # computation, or an unexplained mismatch is not deterministic.
    number = cast(int, payload["number"])
    head = cast(str, payload["expected_head_sha"])
    pr = _as_mapping(_github_json(repository, token, f"pulls/{number}"))
    pr_head = None if pr is None else _as_mapping(pr.get("head"))
    pr_base = None if pr is None else _as_mapping(pr.get("base"))
    if (
        pr is None
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or pr_head is None
        or pr_head.get("sha") != head
        or pr_base is None
        or pr_base.get("ref") != default_branch
        or _fresh_branch_head(repository, token, default_branch) != current_revision
    ):
        return False
    deterministic = pr.get("mergeable") is False
    if source.action == "merge-implementation-pr":
        carrier = qualify_implementation_carrier(
            repository=repository,
            token=token,
            source=source,
            change=accepted.change,
            pr_number=number,
            current_revision=current_revision,
        )
        deterministic = (
            carrier.disposition == "RECONCILIATION_REQUIRED"
            and carrier.head_sha == head
            and carrier.reason
            in {
                "carrier-confirmed-git-merge-conflict",
                "initial-carrier-requires-default-reconciliation",
                "carrier-pr-base-is-stale",
                "continuation-carrier-requires-default-reconciliation",
            }
        )
        if (
            not deterministic
            and original_no_call
            and recovery.operation_stage == "BEFORE-WRITE"
            and recovery.write_call_entered is False
            and payload.get("merge_method", "merge") == "merge"
            and carrier.disposition == "QUALIFIED"
            and carrier.head_sha == head
            and carrier.default_branch == default_branch
            and carrier.default_revision == current_revision
        ):
            # A current clean carrier does not make its prior exact integrated
            # tree current. Retire only a still-open merge whose original
            # pre-attempt boundary is already proven; qualification alone
            # is not proof about a split Carrier's outstanding outcome.
            reviewed = current_reviewed_implementation_head(
                repository,
                token,
                source=source,
                change=accepted.change,
                current_revision=current_revision,
                read=_github_json,
            )
            deterministic = (
                reviewed is not None
                and reviewed.head_sha == head
                and reviewed.merged_sha is None
                and reviewed.integration_tree is not None
                and reviewed.default_revision != current_revision
            )
    if not deterministic:
        return False

    return _persist_accepted_merge_correction(
        accepted=accepted,
        decision_sha=hashlib.sha256(accepted_body.encode("utf-8")).hexdigest(),
        failure_sha=_canonical_sha256(_recovery_failure_document(result)),
        source=source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        number=number,
        head=head,
    )


def _persist_accepted_merge_correction(
    *,
    accepted: ApplicationDecisionRecord,
    decision_sha: str,
    failure_sha: str,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    number: int,
    head: str,
    expected_pr: Mapping[str, object] | None = None,
) -> bool:
    """Record and read back the model's existing recovery successor, not MERGED."""
    successor = next_action(ModelAction(source.action), TypedResult(ResultKind.LIFECYCLE_VIOLATION))
    if successor is None:
        return False
    target = (role_for(successor).value, successor.value)
    issue = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    observation = None if issue is None else normalize_github_issue(issue)
    if (
        issue is None
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != accepted.change
        or observation.routing != (source.role, source.action)
    ):
        return False
    preflight = acquire_current_github_preflight(repository, token)
    dispatch = classify_dispatch(preflight)
    if (
        dispatch.disposition != "AUTHORIZE"
        or dispatch.selected_issue_id != source.issue_number
        or dispatch.selected_routing != (source.role, source.action)
    ):
        return False

    body = "\n".join(
        (
            _RECOVERY_MARKER,
            f"Workflow: #{source.issue_number}",
            f"Change: {accepted.change}",
            f"Source: {source.role.capitalize()} / {source.action}",
            f"Target: {target[0].capitalize()} / {target[1]}",
            f"Default-Branch-Revision: {current_revision}",
            f"Failed-Authorization-Revision: {accepted.authorization_revision}",
            f"Request-Comment-ID: {accepted.request_comment_id}",
            f"Accepted-Decision-SHA256: {decision_sha}",
            f"Failure-Evidence-SHA256: {failure_sha}",
            f"PR-Number: {number}",
            f"PR-Head-SHA: {head}",
            "Reason: accepted-merge-precondition-rejected",
        )
    )
    existing_comments = _paged_github_list(
        repository, token, f"issues/{source.issue_number}/comments?sort=created"
    )
    if any(
        is_github_actions_comment(comment)
        and isinstance(comment.get("body"), str)
        and cast(str, comment["body"]).startswith(_RECOVERY_MARKER + "\n")
        and _field(cast(str, comment["body"]), "Request-Comment-ID")
        == str(accepted.request_comment_id)
        and comment.get("body") != body
        for comment in existing_comments
    ):
        return False
    _persist_recovery_comment(
        body, repository=repository, token=token, issue_number=source.issue_number
    )

    # Reconstruct an exact, still-current route and PR before the only label
    # write. Retain unrelated labels and inspect the postcondition and the
    # machine dispatch independently, as with partial-activation recovery.
    fresh = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    fresh_observation = None if fresh is None else normalize_github_issue(fresh)
    if (
        fresh is None
        or fresh_observation is None
        or not fresh_observation.authoritative
        or fresh_observation.state != "open"
        or fresh_observation.change != accepted.change
        or fresh_observation.routing != (source.role, source.action)
        or fresh.get("body") != issue.get("body")
        or _fresh_branch_head(repository, token, default_branch) != current_revision
    ):
        raise RuntimeError("accepted merge recovery target changed before routing")
    fresh_pr = _as_mapping(_github_json(repository, token, f"pulls/{number}"))
    fresh_pr_head = None if fresh_pr is None else _as_mapping(fresh_pr.get("head"))
    if (
        fresh_pr is None
        or fresh_pr.get("state") != "open"
        or fresh_pr.get("merged") is not False
        or fresh_pr_head is None
        or fresh_pr_head.get("sha") != head
        or (
            expected_pr is not None
            and (
                (observed_pr := carrier_pr_identity(fresh_pr)).get("head")
                != expected_pr.get("head")
                or observed_pr.get("number") != expected_pr.get("number")
                or not isinstance(fresh_base := observed_pr.get("base"), Mapping)
                or fresh_base.get("repo") != repository
                or fresh_base.get("ref") != default_branch
            )
        )
    ):
        raise RuntimeError("accepted merge recovery PR changed before routing")
    labels = [
        name for name in _issue_label_names(fresh) if not name.startswith(_ROUTING_LABEL_PREFIXES)
    ]
    labels.append(f"action:{successor.value}")
    _github_json(
        repository,
        token,
        f"issues/{source.issue_number}",
        method="PATCH",
        payload={"labels": labels},
    )
    after = _as_mapping(_github_json(repository, token, f"issues/{source.issue_number}"))
    after_observation = None if after is None else normalize_github_issue(after)
    if (
        after is None
        or after_observation is None
        or not after_observation.authoritative
        or after_observation.state != "open"
        or after_observation.change != accepted.change
        or after_observation.routing != target
        or after.get("body") != issue.get("body")
        or sorted(
            name
            for name in _issue_label_names(after)
            if not name.startswith(_ROUTING_LABEL_PREFIXES)
        )
        != sorted(
            name
            for name in _issue_label_names(issue)
            if not name.startswith(_ROUTING_LABEL_PREFIXES)
        )
    ):
        raise RuntimeError("accepted merge recovery routing postcondition not observed")
    dispatched = classify_dispatch(acquire_current_github_preflight(repository, token))
    if (
        dispatched.disposition != "AUTHORIZE"
        or dispatched.selected_issue_id != source.issue_number
        or dispatched.selected_routing != target
    ):
        raise RuntimeError("accepted merge recovery fresh dispatch not qualified")
    return True


def _recover_refused_merge_carrier(
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    qualified: QualifiedCarrierPlan,
    observed_pr: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> bool:
    """A terminal no-call closes this Plan, never reopens the accepted Effect."""
    from investment_strategy.issue_comment_bridge import _exact_implementation_merge_plan

    plan = qualified.plan
    source = WorkerRequest(record.issue_number, record.role, record.action)
    # For semantic-only MERGED the native producer owns the physical Plan.
    # The bound Artifact identifies it; the ACCEPT identifies the typed
    # original intent, not an old worker-supplied mutation to replay.
    try:
        worker = parse_worker_result(
            record.raw_worker_result, source, authorized_change=record.change
        )
    except (TypeError, ValueError, RuntimeError):
        return False
    number = _strict_positive_int(plan.target.get("pull_request_number"))
    head = plan.requested.get("expected_head_sha")
    if (
        not _exact_implementation_merge_plan(plan)
        or worker.typed_result.result.kind is not ResultKind.MERGED
        or number is None
        or not isinstance(head, str)
    ):
        return False
    return _persist_accepted_merge_correction(
        accepted=record,
        decision_sha=recovery.accepted_decision_sha256,
        failure_sha=recovery.failure_evidence_sha256,
        source=source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        number=number,
        head=head,
        expected_pr=observed_pr,
    )


def _write_validation_outputs(target: ValidationResourceTarget | None) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    lines = [f"validation_required={'true' if target is not None else 'false'}"]
    if target is not None:
        lines.extend(
            (
                f"validation_target_repository={target.repository}",
                f"validation_target_revision={target.revision}",
                f"validation_correlation={target.correlation}",
                f"validation_pr_number={target.pr_number}",
                f"validation_change={target.change}",
            )
        )
    with Path(output_path).open("a", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def _rejected_merge_result_from_checkpoint(
    predecessor: ApplicationRecoveryArtifact,
) -> ApplyResult | None:
    """Rehydrate only a verified zero-write failure; never reconstruct a merge write."""

    failure = predecessor.document.get("failure_evidence")
    if not isinstance(failure, Mapping):
        return None
    rejection_doc = failure.get("rejection")
    if not isinstance(rejection_doc, Mapping):
        return None
    try:
        kind = ApplicationRejectionKind(cast(str, rejection_doc["classification"]))
    except (KeyError, TypeError, ValueError):
        return None
    if (
        kind is not ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED
        or failure.get("mutation_status") != "not-complete"
        or failure.get("unfinished_boundary") != "effect-precondition"
        or failure.get("completed_effect_indexes") != []
        or failure.get("completed_effect_sha256") != []
        or type(failure.get("failed_effect_index")) is not int
        or not isinstance(failure.get("failed_effect_kind"), str)
        or not isinstance(failure.get("failed_effect_sha256"), str)
        or not isinstance(rejection_doc.get("expected"), str)
        or not isinstance(rejection_doc.get("observed"), str)
    ):
        return None
    recovery = EffectRecoveryEvidence(
        failed_effect_index=cast(int, failure["failed_effect_index"]),
        failed_effect_kind=cast(str, failure["failed_effect_kind"]),
        failed_effect_sha256=cast(str, failure["failed_effect_sha256"]),
        completed_effect_indexes=(),
        completed_effect_sha256=(),
        mutation_status="not-complete",
        unfinished_boundary="effect-precondition",
        rejection=ApplicationRejection(
            kind,
            cast(str, rejection_doc["expected"]),
            cast(str, rejection_doc["observed"]),
        ),
        operation_stage=(
            "BEFORE-WRITE" if failure.get("operation_stage") == "BEFORE-WRITE" else None
        ),
        write_call_entered=False if failure.get("write_call_entered") is False else None,
    )
    reason = failure.get("reason")
    return ApplyResult(
        False,
        reason if isinstance(reason, str) else "effect precondition rejected",
        recovery_evidence=recovery,
    )


def _write_carrier_outputs(result: ApplyResult) -> None:
    """Expose an immutable carrier plan as run-scoped application evidence."""

    output_path = os.environ.get("GITHUB_OUTPUT")
    plan = result.carrier_plan
    if output_path is None:
        return
    lines = [f"carrier_required={'true' if plan is not None else 'false'}"]
    if plan is not None:
        document = carrier_plan_document(plan)
        encoded = base64.b64encode(
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        lines.extend((f"carrier_plan_id={plan.plan_id}", f"carrier_plan_b64={encoded}"))
    with Path(output_path).open("a", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def _read_verified_application_artifact(
    repository: str,
    token: str,
    *,
    metadata: Mapping[str, object],
    run_id: int,
    run_head_sha: str,
    download: Callable[[str, str, str], bytes],
) -> tuple[int, str, Mapping[str, object]] | None:
    """One exact metadata, bytes, digest and JSON reader for both native artifacts.

    The recovery and exception readers retain their separate run/stage/lineage
    contracts. This reader cannot admit a continuation or authorize a write.
    """

    identity = github_run_artifact_identity(metadata, run_id=run_id, run_head_sha=run_head_sha)
    if identity is None:
        return None
    artifact_id, digest = identity
    raw = download(repository, token, f"actions/artifacts/{artifact_id}/zip")
    if (
        not raw
        or len(raw) > _MAX_APPLICATION_RECOVERY_BYTES
        or f"sha256:{hashlib.sha256(raw).hexdigest()}" != digest
    ):
        return None
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(decoded, Mapping):
        return None
    return artifact_id, digest, cast(Mapping[str, object], decoded)


def read_application_recovery_artifact(
    repository: str,
    token: str,
    *,
    run_id: int,
    run_attempt: int,
    job_id: int,
    request_comment_id: int,
    accepted_decision_sha256: str,
    read: Callable[[str, str, str], object] | None = None,
    artifact_reader: Callable[[str, str, str], bytes] | None = None,
    strict_read: bool = False,
) -> ApplicationRecoveryArtifact | None:
    """Qualify structured recovery evidence against one completed Actions job."""

    def unavailable() -> ApplicationRecoveryArtifact | None:
        # A missing, contradictory, expired or unreadable current-protocol
        # artifact is NOT observed legacy absence.
        if strict_read:
            raise RuntimeError("application recovery evidence unavailable")
        return None

    api_read = _github_json if read is None else read
    download = read_github_artifact_bytes if artifact_reader is None else artifact_reader
    if (
        _strict_positive_int(run_id) is None
        or _strict_positive_int(run_attempt) is None
        or _strict_positive_int(job_id) is None
        or _strict_positive_int(request_comment_id) is None
        or re.fullmatch(r"[0-9a-f]{64}", accepted_decision_sha256) is None
    ):
        return unavailable()
    run = api_read(repository, token, f"actions/runs/{run_id}")
    if (
        not isinstance(run, Mapping)
        or run.get("id") != run_id
        or run.get("run_attempt") != run_attempt
        or run.get("status") != "completed"
        or not isinstance(run.get("head_sha"), str)
    ):
        return unavailable()
    inventory = github_complete_run_jobs(
        repository, token, run_id=run_id, run_attempt=run_attempt, read=api_read
    )
    if inventory is None:
        return unavailable()
    job = inventory.single_apply
    if job is None or job.id != job_id:
        return unavailable()
    if job.status != "completed" or job.conclusion not in {"success", "failure"}:
        return unavailable()
    steps = job.steps
    if steps is None:
        return unavailable()
    upload_stage = application_artifact_stage(steps)
    if upload_stage not in {"PRE_RECOVERY", "FINAL_RECOVERY"}:
        if upload_stage == "NONE" and not any(
            name
            in {
                "Upload exact application recovery evidence",
                "Upload final exact application recovery evidence",
            }
            for name, _ in steps
        ):
            # A completed legacy job with no writer step is distinct from a
            # missing artifact after a successful native upload.
            return None
        return unavailable()
    artifact_inventory = github_run_artifact_inventory(
        api_read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100")
    )
    if artifact_inventory is None:
        return unavailable()
    artifacts = [
        item for item in artifact_inventory if item.get("name") == _APPLICATION_RECOVERY_ARTIFACT
    ]
    if len(artifacts) != 1:
        return unavailable()
    artifact = artifacts[0]
    verified = _read_verified_application_artifact(
        repository,
        token,
        metadata=artifact,
        run_id=run_id,
        run_head_sha=cast(str, run["head_sha"]),
        download=download,
    )
    if verified is None:
        return unavailable()
    artifact_id, artifact_digest, document = verified
    expected_keys = {
        "schema",
        "repository",
        "issue_number",
        "role",
        "action",
        "request_comment_id",
        "accepted_decision_sha256",
        "trigger_comment_id",
        "run_id",
        "run_attempt",
        "current_revision",
        "authorization_revision",
        "recovery_attempt",
        "recovery_episode_sha256",
        "prior_failure_evidence_sha256",
        "predecessor",
        "failure_evidence",
        "failure_evidence_sha256",
        "continuation_eligible",
    }
    failure_evidence = document.get("failure_evidence")
    prior_failures = document.get("prior_failure_evidence_sha256")
    trigger_comment_id = _strict_positive_int(document.get("trigger_comment_id"))
    recovery_attempt = _strict_positive_int(document.get("recovery_attempt"))
    episode_sha256 = document.get("recovery_episode_sha256")
    evidence_sha256 = document.get("failure_evidence_sha256")
    issue_number = document.get("issue_number")
    authorization_revision = document.get("authorization_revision")
    if (
        set(document) != expected_keys
        or document.get("schema") != _APPLICATION_RECOVERY_SCHEMA
        or document.get("repository") != repository
        or isinstance(issue_number, bool)
        or not isinstance(issue_number, int)
        or issue_number <= 0
        or document.get("request_comment_id") != request_comment_id
        or document.get("accepted_decision_sha256") != accepted_decision_sha256
        or document.get("run_id") != run_id
        or document.get("run_attempt") != run_attempt
        or not isinstance(document.get("current_revision"), str)
        or _SHA.fullmatch(cast(str, document["current_revision"])) is None
        or not isinstance(document.get("role"), str)
        or not isinstance(document.get("action"), str)
        or not isinstance(authorization_revision, str)
        or _SHA.fullmatch(authorization_revision) is None
        or recovery_attempt is None
        or not isinstance(episode_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", episode_sha256) is None
        or not isinstance(evidence_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", evidence_sha256) is None
        or not isinstance(prior_failures, list)
        or len(prior_failures) != recovery_attempt - 1
        or any(
            not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
            for value in prior_failures
        )
        or len(set(prior_failures)) != len(prior_failures)
        or not isinstance(failure_evidence, Mapping)
        or evidence_sha256 != _canonical_sha256(failure_evidence)
        or not isinstance(document.get("continuation_eligible"), bool)
        or trigger_comment_id is None
        or run.get("display_title") != f"Scheduled Agent Application {trigger_comment_id}"
    ):
        return unavailable()
    if cast(bool, document["continuation_eligible"]) and (
        _accepted_recovery_boundary(cast(Mapping[str, object], failure_evidence)) == "NONE"
    ):
        return unavailable()
    predecessor = document.get("predecessor")
    if recovery_attempt == 1:
        if predecessor is not None or prior_failures:
            return unavailable()
    elif predecessor is None:
        if cast(bool, document.get("continuation_eligible")) or prior_failures:
            return unavailable()
    elif (
        not isinstance(predecessor, Mapping)
        or predecessor.get("recovery_attempt") != recovery_attempt - 1
        or predecessor.get("run_id") is None
        or predecessor.get("artifact_id") is None
        or predecessor.get("failure_evidence_sha256") not in prior_failures
    ):
        return unavailable()
    # A rerun retains the original workflow run's immutable head_sha even
    # though its explicit default-branch checkout is fresh. The uploaded
    # evidence records that checked-out revision, so accept a different SHA
    # only for an actual rerun with independently verified ancestry. Keep the
    # original exact equality for first attempts and fail closed on divergence.
    checked_out_revision = cast(str, document["current_revision"])
    original_run_head = cast(str, run["head_sha"])
    if checked_out_revision != original_run_head:
        if run_attempt <= 1 or _SHA.fullmatch(original_run_head) is None:
            return unavailable()
        comparison = _as_mapping(
            api_read(repository, token, f"compare/{original_run_head}...{checked_out_revision}")
        )
        base_commit = None if comparison is None else _as_mapping(comparison.get("base_commit"))
        merge_base = (
            None if comparison is None else _as_mapping(comparison.get("merge_base_commit"))
        )
        if (
            comparison is None
            or comparison.get("status") != "ahead"
            or comparison.get("behind_by") != 0
            or type(comparison.get("ahead_by")) is not int
            or cast(int, comparison["ahead_by"]) <= 0
            or base_commit is None
            or base_commit.get("sha") != original_run_head
            or merge_base is None
            or merge_base.get("sha") != original_run_head
        ):
            return unavailable()
    return ApplicationRecoveryArtifact(
        run_id=run_id,
        run_attempt=run_attempt,
        job_id=job_id,
        artifact_id=artifact_id,
        artifact_digest=artifact_digest,
        request_comment_id=request_comment_id,
        accepted_decision_sha256=accepted_decision_sha256,
        failure_evidence_sha256=evidence_sha256,
        recovery_episode_sha256=episode_sha256,
        recovery_attempt=recovery_attempt,
        continuation_eligible=cast(bool, document.get("continuation_eligible")),
        document=document,
    )


_EXCEPTION_APPLY_STEP_CONTRACT: dict[str, str] = {
    "Freshly authorize and apply repository-owned effects": "failure",
    "Upload exact application recovery evidence": "skipped",
    "Upload pre-ACCEPT or interrupted application exception evidence": "success",
    "Persist exact external carrier plan": "skipped",
    "Upload exact external carrier plan": "skipped",
    "Persist the derived successor after exact validation": "skipped",
    "Upload final exact application recovery evidence": "skipped",
}

_POST_VALIDATION_EXCEPTION_STEP_CONTRACT: dict[str, str] = {
    "Freshly authorize and apply repository-owned effects": "success",
    "Upload pre-ACCEPT or interrupted application exception evidence": "skipped",
    "Persist exact external carrier plan": "skipped",
    "Upload exact external carrier plan": "skipped",
    "Persist the derived successor after exact validation": "failure",
    "Upload final exact application recovery evidence": "skipped",
    "Upload post-validation application exception evidence": "success",
}


def application_artifact_stage(
    steps: Sequence[tuple[str | None, str | None]] | None,
) -> Literal[
    "PRE_EXCEPTION", "POST_EXCEPTION", "PRE_RECOVERY", "FINAL_RECOVERY", "INVALID", "NONE"
]:
    """Select one native output phase; a prior checkpoint is not a same-stage conflict."""

    if steps is None:
        return "NONE"
    names = [name for name, _ in steps]
    if any(not isinstance(name, str) for name in names) or len(names) != len(set(names)):
        return "INVALID"
    completed = {name for name, conclusion in steps if conclusion == "success"}
    pre_exception = "Upload pre-ACCEPT or interrupted application exception evidence" in completed
    post_exception = "Upload post-validation application exception evidence" in completed
    early_recovery = "Upload exact application recovery evidence" in completed
    final_recovery = "Upload final exact application recovery evidence" in completed
    if (pre_exception and (post_exception or early_recovery or final_recovery)) or (
        post_exception and final_recovery
    ):
        return "INVALID"
    if post_exception:
        return "POST_EXCEPTION"
    if pre_exception:
        return "PRE_EXCEPTION"
    if final_recovery:
        return "FINAL_RECOVERY"
    if early_recovery:
        return "PRE_RECOVERY"
    return "NONE"


_EXCEPTION_DOCUMENT_KEYS = frozenset(
    {
        "schema",
        "repository",
        "issue_number",
        "role",
        "action",
        "change",
        "revision",
        "request_comment_id",
        "trigger_comment_id",
        "run_id",
        "run_attempt",
        "attempted_operation",
        "exception_type",
        "raw_error",
        "raw_traceback",
        "mutation_status",
        "unfinished_boundary",
        "classification",
    }
)


def _matches_required_fields(
    observed: Mapping[str, object], required: Mapping[str, object]
) -> bool:
    """Check a named-field contract without an independently maintained guard tree."""

    return all(observed.get(key) == value for key, value in required.items())


def _qualified_exception_apply_run(
    repository: str,
    token: str,
    *,
    run_id: int,
    run_attempt: int,
    job_id: int,
    read: Callable[[str, str, str], object],
) -> tuple[Mapping[str, object], bool] | None:
    """Prove one failed native stage and its earlier-phase recovery writer."""

    run = _as_mapping(read(repository, token, f"actions/runs/{run_id}"))
    required_run = {
        "id": run_id,
        "run_attempt": run_attempt,
        "status": "completed",
        "conclusion": "failure",
    }
    if run is None or not _matches_required_fields(run, required_run):
        return None
    if (
        not isinstance(run.get("head_sha"), str)
        or _SHA.fullmatch(cast(str, run["head_sha"])) is None
    ):
        return None
    inventory = github_complete_run_jobs(
        repository, token, run_id=run_id, run_attempt=run_attempt, read=read
    )
    if inventory is None:
        return None
    job = inventory.single_apply
    if job is None:
        return None
    if job.id != job_id or job.status != "completed" or job.conclusion != "failure":
        return None
    steps = job.steps
    if steps is None:
        return None
    conclusions: dict[str, str] = {}
    for name, result in steps:
        if name is None or result is None or name in conclusions:
            return None
        conclusions[name] = result
    stage = application_artifact_stage(steps)
    pre_exception = stage == "PRE_EXCEPTION" and _matches_required_fields(
        conclusions, _EXCEPTION_APPLY_STEP_CONTRACT
    )
    post_exception = stage == "POST_EXCEPTION" and _matches_required_fields(
        conclusions, _POST_VALIDATION_EXCEPTION_STEP_CONTRACT
    )
    if post_exception and conclusions.get("Upload exact application recovery evidence") not in {
        "success",
        "skipped",
    }:
        return None
    if pre_exception == post_exception:
        return None
    return run, bool(
        post_exception
        and conclusions.get("Upload exact application recovery evidence") == "success"
    )


def _qualified_exception_artifact_metadata(
    inventory: object, *, run_id: int, run_head_sha: str, predecessor_recovery: bool
) -> Mapping[str, object] | None:
    """Qualify a later exception without discarding a prior-phase checkpoint."""

    artifacts = github_run_artifact_inventory(inventory)
    if artifacts is None or any(item.get("name") == "carrier-plan.json" for item in artifacts):
        return None
    prior = [item for item in artifacts if item.get("name") == _APPLICATION_RECOVERY_ARTIFACT]
    if len(prior) != (1 if predecessor_recovery else 0):
        return None
    if (
        prior
        and github_run_artifact_identity(prior[0], run_id=run_id, run_head_sha=run_head_sha) is None
    ):
        return None
    candidates = [
        item for item in artifacts if item.get("name") in _APPLICATION_EXCEPTION_ARTIFACTS
    ]
    if len(candidates) != 1:
        return None
    # The shared verified-bytes reader owns exact Artifact run/head identity.
    return candidates[0]


_CONTINUATION_OBSERVATION_STAGE = "application-continuation-predecessor-observation"


def _exception_accepted_identity(
    document: Mapping[str, object], record: ApplicationDecisionRecord
) -> dict[str, object]:
    identity: dict[str, object] = {
        "issue_number": record.issue_number,
        "role": record.role,
        "action": record.action,
        "change": record.change,
        "request_comment_id": record.request_comment_id,
    }
    # A pre-application observation may fail before it learns the accepted
    # identity. Preserve the raw envelope: only the qualified native trigger
    # and predecessor chain can subsequently bind it to an accepted intent.
    if (
        document.get("attempted_operation") == _CONTINUATION_OBSERVATION_STAGE
        and document.get("mutation_status") == "NO_APPLICATION_WRITE_ATTEMPTED"
        and _strict_positive_int(document.get("trigger_comment_id")) is not None
        and document.get("trigger_comment_id") != record.request_comment_id
        and all(key in document and document[key] is None for key in identity)
    ):
        return dict.fromkeys(identity)
    return identity


def _qualified_exception_document(
    document: object,
    *,
    repository: str,
    record: ApplicationDecisionRecord,
    run: Mapping[str, object],
    run_id: int,
    run_attempt: int,
) -> Mapping[str, object] | None:
    """Canonical typed identity; diagnostic strings never determine admission."""

    if not isinstance(document, Mapping):
        return None
    keys = set(document)
    if keys == _EXCEPTION_DOCUMENT_KEYS | {"write_calls", "write_responses", "git_write_calls"}:
        calls = document["write_calls"]
        responses = document["write_responses"]
        git_calls = document["git_write_calls"]
        if (
            not isinstance(calls, int)
            or isinstance(calls, bool)
            or not isinstance(responses, int)
            or isinstance(responses, bool)
            or not isinstance(git_calls, int)
            or isinstance(git_calls, bool)
            or not 0 <= git_calls <= calls
            or not 0 <= responses <= calls
            or (calls == 0) != (document["mutation_status"] == "NO_APPLICATION_WRITE_ATTEMPTED")
        ):
            return None
    elif keys != _EXCEPTION_DOCUMENT_KEYS:
        return None
    expected = {
        "schema": "scheduled-agent-execution-exception/v1",
        "repository": repository,
        "revision": run.get("head_sha"),
        "run_id": run_id,
        "run_attempt": run_attempt,
        "classification": "UNCLASSIFIED_EXECUTION_EXCEPTION",
        **_exception_accepted_identity(document, record),
    }
    if not _matches_required_fields(document, expected):
        return None
    trigger = _strict_positive_int(document.get("trigger_comment_id"))
    if trigger is None or run.get("display_title") != f"Scheduled Agent Application {trigger}":
        return None
    if document.get("mutation_status") not in {
        "UNKNOWN_REQUIRES_FRESH_RECONCILIATION",
        "NO_APPLICATION_WRITE_ATTEMPTED",
    }:
        return None
    if document.get("attempted_operation") != document.get("unfinished_boundary"):
        return None
    if any(
        not isinstance(document.get(key), str)
        for key in ("exception_type", "raw_error", "raw_traceback", "attempted_operation")
    ):
        return None
    return document


def read_application_exception_artifact(
    repository: str,
    token: str,
    *,
    run_id: int,
    run_attempt: int,
    job_id: int,
    record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    read: Callable[[str, str, str], object] | None = None,
    artifact_reader: Callable[[str, str, str], bytes] | None = None,
    strict_read: bool = False,
) -> ApplicationExceptionArtifact | None:
    """Qualify *actual* exception evidence without inferring an unwritten Effect.

    Only a terminal failed apply step with no downstream writer qualifies.
    This reader never turns an exception string into a recovery predicate.
    """

    def unavailable() -> ApplicationExceptionArtifact | None:
        if strict_read:
            raise RuntimeError("application exception evidence unavailable")
        return None

    api_read = _github_json if read is None else read
    download = read_github_artifact_bytes if artifact_reader is None else artifact_reader
    if (
        not all(_strict_positive_int(v) is not None for v in (run_id, run_attempt, job_id))
        or record.disposition != "ACCEPTED"
        or re.fullmatch(r"[0-9a-f]{64}", accepted_decision_sha256) is None
    ):
        return unavailable()
    qualified = _qualified_exception_apply_run(
        repository,
        token,
        run_id=run_id,
        run_attempt=run_attempt,
        job_id=job_id,
        read=api_read,
    )
    if qualified is None:
        return unavailable()
    run, predecessor_recovery = qualified
    artifact = _qualified_exception_artifact_metadata(
        api_read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100"),
        run_id=run_id,
        run_head_sha=cast(str, run["head_sha"]),
        predecessor_recovery=predecessor_recovery,
    )
    if artifact is None:
        return unavailable()
    verified = _read_verified_application_artifact(
        repository,
        token,
        metadata=artifact,
        run_id=run_id,
        run_head_sha=cast(str, run["head_sha"]),
        download=download,
    )
    if verified is None:
        return unavailable()
    artifact_id, digest, raw_document = verified
    document = _qualified_exception_document(
        raw_document,
        repository=repository,
        record=record,
        run=run,
        run_id=run_id,
        run_attempt=run_attempt,
    )
    if document is None:
        return unavailable()
    episode = _canonical_sha256(
        {
            "schema": "scheduled-agent-recovery-episode/v1",
            "repository": repository,
            "issue_number": record.issue_number,
            "request_comment_id": record.request_comment_id,
            "accepted_decision_sha256": accepted_decision_sha256,
        }
    )
    return ApplicationExceptionArtifact(
        run_id,
        run_attempt,
        job_id,
        artifact_id,
        digest,
        record.request_comment_id,
        accepted_decision_sha256,
        _canonical_sha256(document),
        episode,
        document,
    )


def _continuation_matches_accepted_decision(
    repository: str,
    continuation: ApplicationContinuationRequest,
    record: ApplicationDecisionRecord,
    decision_sha256: str,
) -> bool:
    return (
        record.disposition == "ACCEPTED"
        and continuation.issue_number == record.issue_number
        and continuation.original_request_comment_id == record.request_comment_id
        and continuation.accepted_decision_sha256 == decision_sha256
        and continuation.continuation_correlation
        == application_continuation_correlation(
            repository,
            record.issue_number,
            record.request_comment_id,
            decision_sha256,
            continuation.predecessor_run_id,
            continuation.predecessor_run_attempt,
            continuation.predecessor_job_id,
            continuation.predecessor_artifact_id,
            continuation.predecessor_artifact_digest,
            continuation.failure_evidence_sha256,
            continuation.recovery_episode_sha256,
        )
    )


def qualify_application_continuation_predecessor(
    repository: str,
    token: str,
    continuation: ApplicationContinuationRequest,
    *,
    current_comment_id: int,
    expected_record: ApplicationDecisionRecord | None = None,
    transport_issue_number: int,
    current_revision: str | None = None,
    default_branch: str | None = None,
    read: Callable[[str, str, str], object] | None = None,
    artifact_reader: Callable[[str, str, str], bytes] | None = None,
    on_lead_carrier_admission: Callable[[Mapping[str, object] | None], None] | None = None,
    on_merge_carrier_refusal: Callable[[QualifiedCarrierPlan, Mapping[str, object]], None]
    | None = None,
    on_merge_carrier_complete: Callable[[SettledMergeCarrier], None] | None = None,
) -> ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None:
    """Verify the exact prior artifact and reject duplicate continuation branches."""

    api_read = _github_json if read is None else read
    if _strict_positive_int(transport_issue_number) is None:
        return None
    # The accepted decision belongs to the formal Issue.  The continuation is
    # a bounded runtime-shard transport, never a formal Issue comment.
    decision_comments = _paged_github_list(
        repository,
        token,
        f"issues/{continuation.issue_number}/comments?sort=created&direction=asc",
    )
    transport_comments = _paged_github_list(
        repository,
        token,
        f"issues/{transport_issue_number}/comments?sort=created&direction=asc",
    )
    copies = []
    accepted_bodies = []
    for comment in decision_comments:
        if not isinstance(comment, Mapping):
            continue
        body = comment.get("body")
        if is_github_actions_comment(comment) and isinstance(body, str):
            record = parse_application_decision(body)
            if (
                record is not None
                and record.request_comment_id == continuation.original_request_comment_id
                and record.disposition == "ACCEPTED"
            ):
                accepted_bodies.append(body)
    trusted_current = False
    for comment in transport_comments:
        if not isinstance(comment, Mapping):
            continue
        body = comment.get("body")
        comment_id = _positive_int(comment.get("id"))
        parsed = parse_application_continuation_request(body) if isinstance(body, str) else None
        if (
            parsed is not None
            and parsed.continuation_correlation == continuation.continuation_correlation
            and comment_id is not None
        ):
            copies.append(comment_id)
            if comment_id == current_comment_id:
                trusted_current = (
                    _trusted_connector_comment(comment, repository.split("/", 1)[0])
                    and parsed == continuation
                )
    if (
        len(copies) != 1
        or copies[0] != current_comment_id
        or not trusted_current
        or len(accepted_bodies) != 1
    ):
        return None
    decision_sha256 = hashlib.sha256(accepted_bodies[0].encode("utf-8")).hexdigest()
    accepted_record = parse_application_decision(accepted_bodies[0])
    if accepted_record is None or not _continuation_matches_accepted_decision(
        repository, continuation, accepted_record, decision_sha256
    ):
        return None
    if expected_record is not None and accepted_record != expected_record:
        return None
    # Run, attempt jobs and Artifact inventory are one terminal producer
    # observation across both evidence readers. Current GitHub state and
    # Dispatch re-observations deliberately bypass this invocation-local cache.
    run_path = f"actions/runs/{continuation.predecessor_run_id}"
    terminal_paths = {
        run_path,
        f"{run_path}/attempts/{continuation.predecessor_run_attempt}/jobs",
        f"{run_path}/artifacts?per_page=100",
    }
    terminal_reads: dict[str, object] = {}

    def read_producer(repo: str, credential: str, path: str) -> object:
        if path not in terminal_paths:
            return api_read(repo, credential, path)
        if path not in terminal_reads:
            terminal_reads[path] = api_read(repo, credential, path)
        return terminal_reads[path]

    evidence = _read_bound_continuation_predecessor(
        repository,
        token,
        continuation,
        accepted_record,
        decision_sha256,
        read=read_producer,
        artifact_reader=artifact_reader,
    )
    if evidence is None:
        return None
    if isinstance(evidence, ApplicationRecoveryArtifact) and (
        accepted_record.role,
        accepted_record.action,
    ) == ("lead", "resolve-question"):
        from investment_strategy.issue_comment_bridge import qualify_lead_carrier_continuation

        if not qualify_lead_carrier_continuation(
            repository,
            token,
            record=accepted_record,
            recovery=evidence,
            current_revision=current_revision,
            default_branch=default_branch,
            transport_issue_number=transport_issue_number,
            issue_comments=decision_comments,
            runtime_comments=transport_comments,
            read=read_producer,
            artifact_reader=artifact_reader,
            on_admission=on_lead_carrier_admission,
        ):
            return None
    if (
        isinstance(evidence, ApplicationRecoveryArtifact)
        and accepted_record.role == "executor"
        and accepted_record.action in {"merge-implementation-pr", "merge-archive-pr"}
    ):
        from investment_strategy.issue_comment_bridge import qualify_merge_carrier_continuation

        if not qualify_merge_carrier_continuation(
            repository,
            token,
            record=accepted_record,
            recovery=evidence,
            current_revision=current_revision,
            default_branch=default_branch,
            continuation_correlation=continuation.continuation_correlation,
            current_comment_id=current_comment_id,
            runtime_comments=transport_comments,
            read=read_producer,
            artifact_reader=artifact_reader,
            on_refusal=on_merge_carrier_refusal,
            on_complete=on_merge_carrier_complete,
        ):
            return None
    proof = (
        classify_application_exception_recovery(
            record=accepted_record,
            artifact=evidence,
            repository=repository,
            token=token,
            current_comment_id=current_comment_id,
            expected_revision=current_revision,
        )
        if isinstance(evidence, ApplicationExceptionArtifact)
        else (
            classify_post_effect_result_recovery(
                record=accepted_record, artifact=evidence, repository=repository, token=token
            )
            if not evidence.continuation_eligible
            else None
        )
    )
    if proof is not None and proof.continuation != "CONTINUE":
        return None
    return evidence


def _read_bound_continuation_predecessor(
    repository: str,
    token: str,
    continuation: ApplicationContinuationRequest,
    accepted_record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    *,
    read: Callable[[str, str, str], object],
    artifact_reader: Callable[[str, str, str], bytes] | None = None,
) -> ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None:
    """Re-read one content-addressed lineage edge without interpreting its Effect."""
    evidence: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = (
        read_application_recovery_artifact(
            repository,
            token,
            run_id=continuation.predecessor_run_id,
            run_attempt=continuation.predecessor_run_attempt,
            job_id=continuation.predecessor_job_id,
            request_comment_id=continuation.original_request_comment_id,
            accepted_decision_sha256=accepted_decision_sha256,
            read=read,
            artifact_reader=artifact_reader,
        )
    )
    if evidence is None:
        evidence = read_application_exception_artifact(
            repository,
            token,
            run_id=continuation.predecessor_run_id,
            run_attempt=continuation.predecessor_run_attempt,
            job_id=continuation.predecessor_job_id,
            record=accepted_record,
            accepted_decision_sha256=accepted_decision_sha256,
            read=read,
            artifact_reader=artifact_reader,
        )
    if (
        evidence is None
        or evidence.artifact_id != continuation.predecessor_artifact_id
        or evidence.artifact_digest != continuation.predecessor_artifact_digest
        or evidence.failure_evidence_sha256 != continuation.failure_evidence_sha256
        or evidence.recovery_episode_sha256 != continuation.recovery_episode_sha256
        or (
            isinstance(evidence, ApplicationRecoveryArtifact)
            and evidence.failure_evidence_sha256
            in cast(list[str], evidence.document["prior_failure_evidence_sha256"])
        )
    ):
        return None
    return evidence


def _public_failure_diagnostics(result: ApplyResult) -> dict[str, object] | None:
    """Expose bounded effect failure identity in run logs, without raw payloads.

    Logs aid diagnosis if artifact persistence fails, but cannot serve as a
    qualified recovery artifact or authorize replay of a completed job.
    """
    evidence = result.recovery_evidence
    if result.applied or evidence is None:
        return None
    summary: dict[str, object] = {
        "failed_effect_index": evidence.failed_effect_index,
        "failed_effect_kind": evidence.failed_effect_kind,
        "failed_effect_sha256": evidence.failed_effect_sha256,
        "completed_effect_indexes": list(evidence.completed_effect_indexes),
        "completed_effect_sha256": list(evidence.completed_effect_sha256),
        "mutation_status": evidence.mutation_status,
        "unfinished_boundary": evidence.unfinished_boundary,
        "failure_evidence_sha256": _canonical_sha256(_recovery_failure_document(result)),
    }
    rejection = evidence.rejection
    if rejection is not None:
        summary["rejection_classification"] = str(
            getattr(rejection.classification, "value", rejection.classification)
        )
        try:
            expected = json.loads(rejection.expected)
            observed = json.loads(rejection.observed)
        except (TypeError, ValueError, json.JSONDecodeError):
            expected = observed = None
        # Both the exact internal proof envelope and a known reason must match:
        # a generic guard rejection carries untrusted effect.payload_json in
        # observed and must never be promoted to public diagnostic text.
        if (
            isinstance(expected, Mapping)
            and set(expected) == {"materialization_proof", "accepted_intent"}
            and expected.get("materialization_proof") == ["COMPLETE", "INCOMPLETE"]
            and isinstance(expected.get("accepted_intent"), bool)
            and isinstance(observed, Mapping)
            and set(observed) == {"disposition", "reason"}
            and observed.get("disposition") == "CONTRADICTORY"
            and observed.get("reason")
            in {
                "materialization missing work preimage is stale",
                "materialization missing work overlaps default advance",
            }
        ):
            summary["guard_reason"] = observed["reason"]
        # Merge acceptance itself constructs this bounded envelope. Expose only
        # known predicate names, never the PR/comment/payload or raw transport
        # response. It distinguishes a durable gate failure from API failure.
        merge_predicates = frozenset(
            {
                "complete",
                "current_carrier",
                "closed_carrier_readback",
                "exact_accepted_merge_readback",
                "exact_head",
                "exact_review",
                "required_checks",
                "non_closing_linkage",
                "native_closing_preflight",
                "no_contradiction",
                "human_freshness",
            }
        )
        if (
            isinstance(expected, Mapping)
            and set(expected) == {"issue", "change", "pr", "head", "failed_predicates"}
            and expected.get("failed_predicates") == []
            and isinstance(observed, Mapping)
            and set(observed) == {"failed_predicates", "snapshot"}
            and isinstance(observed.get("failed_predicates"), list)
            and bool(observed["failed_predicates"])
            and all(
                isinstance(item, str) and item in merge_predicates
                for item in observed["failed_predicates"]
            )
        ):
            summary["merge_failed_predicates"] = sorted(set(observed["failed_predicates"]))
    return summary


def _recovery_failure_document(result: ApplyResult) -> dict[str, object]:
    recovery = result.recovery_evidence
    if recovery is None:
        if result.carrier_plan is not None:
            return {
                "reason": result.reason,
                "mutation_status": "not-complete",
                "unfinished_boundary": "carrier-required",
                "carrier_plan_id": result.carrier_plan.plan_id,
                "completed_effect_indexes": [],
                "completed_effect_sha256": [],
            }
        return {
            "reason": result.reason,
            "mutation_status": "unknown",
            "unfinished_boundary": "application-result",
            "completed_effect_indexes": [],
            "completed_effect_sha256": [],
        }
    rejection_document = None
    if recovery.rejection is not None:
        classification = getattr(
            recovery.rejection.classification,
            "value",
            recovery.rejection.classification,
        )
        rejection_document = {
            "classification": str(classification),
            "expected": recovery.rejection.expected,
            "observed": recovery.rejection.observed,
        }
    failure: dict[str, object] = {
        "reason": result.reason,
        "failed_effect_index": recovery.failed_effect_index,
        "failed_effect_kind": recovery.failed_effect_kind,
        "failed_effect_sha256": recovery.failed_effect_sha256,
        "completed_effect_indexes": list(recovery.completed_effect_indexes),
        "completed_effect_sha256": list(recovery.completed_effect_sha256),
        "mutation_status": recovery.mutation_status,
        "unfinished_boundary": recovery.unfinished_boundary,
        "rejection": rejection_document,
    }
    # Capture only observed operational failure facts. This does not decide
    # whether the same accepted Effect was called in an earlier native run.
    if recovery.operation_stage is not None:
        failure["operation_stage"] = recovery.operation_stage
        failure["write_call_entered"] = recovery.write_call_entered
    if recovery.raw_error is not None:
        failure["raw_error"] = recovery.raw_error
    return failure


def _attempted_effect_checkpoint(
    batch: EffectBatch,
    recovery: EffectRecoveryEvidence,
) -> list[dict[str, object]] | None:
    """Snapshot the exact attempted prefix, never a later state-dependent projection.

    This is part of the existing content-addressed recovery artifact, not a
    separate registry. The hashes already emitted by the Effect engine must
    match the snapshot before it can qualify a read-only observation.
    """

    index = recovery.failed_effect_index
    if index < 0 or index > len(batch.effects) or batch.typed_result is None:
        return None
    attempted = list(batch.effects[: min(index + 1, len(batch.effects))])
    if index == len(batch.effects):
        attempted.append(
            derived_transition_effect(
                issue_number=batch.source.issue_number,
                change=batch.typed_result.change,
                successor=next_action(batch.typed_result.action, batch.typed_result.result),
            )
        )
    if (
        not attempted
        or attempted[-1].kind != recovery.failed_effect_kind
        or hashlib.sha256(attempted[-1].payload_json.encode()).hexdigest()
        != recovery.failed_effect_sha256
        or any(
            position >= len(batch.effects)
            or hashlib.sha256(batch.effects[position].payload_json.encode()).hexdigest() != digest
            for position, digest in zip(
                recovery.completed_effect_indexes,
                recovery.completed_effect_sha256,
                strict=True,
            )
        )
    ):
        return None
    return [
        {"kind": effect.kind, "payload_json": effect.payload_json, "derived": effect.derived}
        for effect in attempted
    ]


def _verified_attempted_effect_checkpoint(
    failure: Mapping[str, object],
    *,
    source: WorkerRequest,
) -> tuple[StagedEffect, ...] | None:
    """Validate stored write identity before invoking the shared observer."""

    snapshot = failure.get("attempted_effects")
    index = failure.get("failed_effect_index")
    completed = failure.get("completed_effect_indexes")
    hashes = failure.get("completed_effect_sha256")
    if (
        not isinstance(snapshot, list)
        or type(index) is not int
        or index < 0
        or len(snapshot) != index + 1
        or not isinstance(completed, list)
        or not isinstance(hashes, list)
        or len(completed) != len(hashes)
        or len(snapshot) > 256
    ):
        return None
    attempted: list[StagedEffect] = []
    for position, entry in enumerate(snapshot):
        if (
            not isinstance(entry, Mapping)
            or set(entry) != {"kind", "payload_json", "derived"}
            or not isinstance(entry.get("kind"), str)
            or not isinstance(entry.get("payload_json"), str)
            or not isinstance(entry.get("derived"), bool)
            or (position < index and entry["derived"])
        ):
            return None
        effect = StagedEffect(
            kind=cast(str, entry["kind"]),
            payload_json=cast(str, entry["payload_json"]),
            derived=cast(bool, entry["derived"]),
        )
        payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
        if payload is None or payload.get("issue_number") != source.issue_number:
            return None
        attempted.append(effect)
    if (
        attempted[-1].kind != failure.get("failed_effect_kind")
        or hashlib.sha256(attempted[-1].payload_json.encode()).hexdigest()
        != failure.get("failed_effect_sha256")
        or any(
            type(position) is not int
            or position < 0
            or position >= index
            or hashlib.sha256(attempted[position].payload_json.encode()).hexdigest() != digest
            for position, digest in zip(completed, hashes, strict=True)
        )
    ):
        return None
    return tuple(attempted)


def _attempted_formal_identity(
    attempted: Sequence[StagedEffect],
    *,
    source: WorkerRequest,
    change: str,
    result_kind: str,
    request_comment_id: int,
) -> tuple[StagedEffect, str, str] | None:
    """Read one exact original formal Effect, revision and body from its checkpoint.

    A later continuation's default-branch HEAD is not the revision of an
    already-committed formal comment. This identity must survive *subsequent*
    interrupted or zero-write-rejected successor attempts as well.
    """

    formals: list[tuple[StagedEffect, str]] = []
    for effect in attempted:
        body = _accepted_formal_effect_body(effect)
        if body is not None:
            formals.append((effect, body))
    if not formals:
        return None
    if len(formals) != 1:
        raise RuntimeError("accepted attempted prefix has ambiguous formal result")
    formal_effect, body = formals[0]
    revision = _field(body, "Default-Branch-Revision")
    if (
        not isinstance(revision, str)
        or _SHA.fullmatch(revision) is None
        or _marker(body) != _expected_formal_marker(source)
        or _field(body, "Workflow") != f"#{source.issue_number}"
        or _field(body, "Change") != change
        or _field(body, "Action") != source.action
        or _field(body, "Role") != source.role
        or _field(body, "Result") != result_kind.upper().replace("-", "_")
        or _field(body, "Application-Correlation")
        != formal_application_correlation(
            source,
            change=change,
            result_kind=result_kind,
            current_revision=revision,
            request_comment_id=request_comment_id,
        )
    ):
        raise RuntimeError("accepted attempted formal identity is invalid")
    return formal_effect, revision, body


def _retain_completed_accepted_formal_effect(
    raw_projection: str,
    *,
    failure: Mapping[str, object],
    source: WorkerRequest,
    change: str,
    result_kind: str,
    request_comment_id: int,
    settled_merge: SettledMergeCarrier | None = None,
) -> tuple[str, str] | None:
    """Reuse the *original* durable formal Effect, never synthesize a R2 copy.

    The fresh worker projection remains the source for new unattempted Effects
    and the Action model remains the sole successor authority. Only an exact
    formal comment from the verified attempted prefix may replace its newly
    rendered counterpart; other current consequences are not rewritten.
    """

    attempted = _verified_attempted_effect_checkpoint(failure, source=source)
    if attempted is None:
        return None
    formal_identity = _attempted_formal_identity(
        attempted,
        source=source,
        change=change,
        result_kind=result_kind,
        request_comment_id=request_comment_id,
    )
    if formal_identity is None:
        return None
    original, original_revision, original_body = formal_identity
    if failure.get("attempt_revision") != original_revision:
        raise RuntimeError("accepted attempted formal revision is inconsistent")
    original_correlation = formal_application_correlation(
        source,
        change=change,
        result_kind=result_kind,
        current_revision=original_revision,
        request_comment_id=request_comment_id,
    )
    decoded = json.loads(raw_projection)
    if not isinstance(decoded, dict):
        raise RuntimeError("current formal projection is unavailable")
    if settled_merge is not None:
        if (
            original != attempted[-1]
            or _field(original_body, "Revision") != settled_merge.merge_commit_sha
        ):
            raise RuntimeError("completed split merge formal does not match its readback")
        # Keep this original attempted prefix read-only; do not introduce new
        # cleanup (or replay a missing formal) from the refreshed projection.
        decoded["requested_effects"] = [
            {"kind": effect.kind, "payload_json": effect.payload_json} for effect in attempted
        ]
        decoded["result_content"] = original_body
        return json.dumps(decoded, sort_keys=True, separators=(",", ":")), original_correlation
    requested = decoded.get("requested_effects")
    if not isinstance(requested, list):
        raise RuntimeError("current requested effects are unavailable")
    formal_indexes: list[int] = []
    for index, raw_effect in enumerate(requested):
        if not isinstance(raw_effect, Mapping):
            raise RuntimeError("current projected effect is invalid")
        payload = _effect_payload(raw_effect)
        body = None if payload is None else payload.get("body")
        if (
            raw_effect.get("kind") == "issue-comment"
            and isinstance(body, str)
            and _marker(body) in _FORMAL_RESULT_MARKERS
        ):
            formal_indexes.append(index)
    if len(formal_indexes) != 1:
        # A previously committed formal result cannot authorize an unrelated
        # phase to be reopened or a new control write inserted ahead of it.
        raise RuntimeError("completed formal result has no unique current projection")
    if any(
        isinstance(effect, Mapping) and effect.get("kind") == GITHUB_MUTATION_KIND
        for effect in requested
    ):
        raise RuntimeError("completed formal result conflicts with a new control phase")
    updated = list(requested)
    updated[formal_indexes[0]] = {
        "kind": original.kind,
        "payload_json": original.payload_json,
    }
    decoded["requested_effects"] = updated
    decoded["result_content"] = original_body
    return json.dumps(decoded, sort_keys=True, separators=(",", ":")), original_correlation


def _accepted_recovery_boundary(
    evidence: Mapping[str, object],
) -> Literal["CARRIER", "ZERO_WRITE_REJECTION", "READ_ONLY", "POST_EFFECT_RESULT", "NONE"]:
    """One structural eligibility contract for producer and artifact reader.

    Eligibility starts a *read*, not a retry permission. Unknown attempted
    effects and known zero-write-rejected suffixes both require a proven
    original prefix before normal current guards may authorize later writes.
    Artifact prose never upgrades an unsupported boundary into permission.
    """

    if (
        evidence.get("unfinished_boundary") == "application-result"
        and evidence.get("mutation_status") == "unknown"
        and evidence.get("reason") == "applied"
        and evidence.get("completed_effect_indexes") == []
        and evidence.get("completed_effect_sha256") == []
        and set(evidence)
        == {
            "unfinished_boundary",
            "mutation_status",
            "reason",
            "completed_effect_indexes",
            "completed_effect_sha256",
        }
    ):
        # Legacy post-effect, pre-consequence interruption. This is only a
        # candidate for a fresh read-only proof of a single first-activation
        # materialization, never permission to replay its GitHub mutation.
        return "POST_EFFECT_RESULT"
    if (
        evidence.get("unfinished_boundary") == "carrier-required"
        and evidence.get("mutation_status") == "not-complete"
        and evidence.get("reason") in {"carrier_required", "carrier-required"}
        and isinstance(evidence.get("carrier_plan_id"), str)
        and bool(evidence["carrier_plan_id"])
        and evidence.get("completed_effect_indexes") == []
        and evidence.get("completed_effect_sha256") == []
    ):
        return "CARRIER"
    rejection = evidence.get("rejection")
    known_rejection = (
        evidence.get("unfinished_boundary") == "effect-precondition"
        and evidence.get("mutation_status") == "not-complete"
        and isinstance(rejection, Mapping)
        and rejection.get("classification") == "effect-precondition-unsatisfied"
    )
    indexes = evidence.get("completed_effect_indexes")
    hashes = evidence.get("completed_effect_sha256")
    exact_frontier = (
        isinstance(indexes, list)
        and isinstance(hashes, list)
        and len(indexes) == len(hashes)
        and all(type(index) is int and index >= 0 for index in indexes)
        and indexes == sorted(set(indexes))
        and all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes)
    )
    exact_failure = (
        type(evidence.get("failed_effect_index")) is int
        and cast(int, evidence["failed_effect_index"]) >= 0
        and isinstance(evidence.get("failed_effect_kind"), str)
        and bool(evidence["failed_effect_kind"])
        and isinstance(evidence.get("failed_effect_sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", cast(str, evidence["failed_effect_sha256"])) is not None
    )
    # A catchable guard/read exception proves this Effect was *not called*
    # by the sequential engine. It does not prove the preceding writes;
    # those still require fresh exact postconditions on every continuation.
    unattempted_exception = (
        evidence.get("unfinished_boundary") == "effect-precondition-exception"
        and evidence.get("mutation_status") == "not-complete"
        and evidence.get("rejection") is None
    )
    if known_rejection and exact_frontier and exact_failure and not indexes:
        if (
            evidence.get("failed_effect_kind") == "issue-comment"
            and evidence.get("operation_stage") == "BEFORE-WRITE"
            and evidence.get("write_call_entered") is False
        ):
            # A rejected publication needs the original no-call witness.
            # Never infer an intent-wide zero-write fact from this invocation.
            return "READ_ONLY"
        return "ZERO_WRITE_REJECTION"
    if exact_frontier and exact_failure:
        if unattempted_exception or (known_rejection and indexes):
            return "READ_ONLY"
        if evidence.get("mutation_status") == "unknown" and evidence.get("unfinished_boundary") in {
            "effect-postcondition",
            "derived-effect-postcondition",
            "effect-reconciliation",
        }:
            return "READ_ONLY"
    return "NONE"


def _accepted_predecessor_disposition(
    predecessor: ApplicationRecoveryArtifact | ApplicationExceptionArtifact,
) -> Literal["RECONCILE_EFFECTS", "ZERO_WRITE_REJECTION", "INDETERMINATE"]:
    """Preserve the original accepted intent and select only lawful next work."""

    if isinstance(predecessor, ApplicationExceptionArtifact):
        return "INDETERMINATE"
    evidence = predecessor.document.get("failure_evidence")
    if not isinstance(evidence, Mapping):
        return "INDETERMINATE"
    boundary = _accepted_recovery_boundary(evidence)
    if not predecessor.continuation_eligible and boundary != "POST_EFFECT_RESULT":
        return "INDETERMINATE"
    if boundary == "CARRIER":
        return "RECONCILE_EFFECTS"
    if boundary == "ZERO_WRITE_REJECTION":
        return "ZERO_WRITE_REJECTION"
    return "INDETERMINATE"


@dataclass(frozen=True)
class AcceptedActivationEffectIdentity:
    """Qualification of the *accepted* write, not a fresh Effect-array shape.

    The index is only an address in the current projection for the existing
    Effect engine.  It never identifies or authorizes the original write.
    """

    disposition: Literal["EXACT", "MISSING", "AMBIGUOUS", "UNSAFE"]
    effect: StagedEffect | None = None
    projected_index: int | None = None


# The one domain decision table; downstream owners may map a typed rejection
# to their own output protocol but must never change its recovery admission.
_POST_EFFECT_ADMISSION: dict[
    Literal["COMPLETE", "MISSING_PR", "NOT_APPLIED", "INDETERMINATE", "UNSAFE"],
    Literal["CONTINUE", "OBSERVE", "REJECT"],
] = {
    "COMPLETE": "CONTINUE",
    "MISSING_PR": "CONTINUE",
    "NOT_APPLIED": "REJECT",
    "INDETERMINATE": "OBSERVE",
    "UNSAFE": "REJECT",
}


RecoveryProofDisposition = Literal["SATISFIED", "NOT_APPLIED", "UNKNOWN", "CONFLICT"]
RecoveryObligation = Literal["ORIGINAL_EFFECT", "FORMAL_RESULT", "SUCCESSOR"]


@dataclass(frozen=True)
class CompleteNeverCalledWitness:
    """Exact accepted-intent-wide no-call chain, never a write authorization."""

    request_comment_id: int
    target_index: int
    accepted_decision_sha256: str
    artifact_chain: tuple[tuple[int, int, int], ...]


@dataclass(frozen=True)
class TypedEvidenceError:
    """Operational evidence Result.Err, not domain proof of non-application."""

    category: Literal["UNKNOWN", "CONFLICT"]
    stage: str
    detail: str
    request_comment_id: int
    artifact_id: int | None = None
    # Source-qualified uncertainty that cannot safely be resolved by merely
    # retrying the original write. Missing GET evidence stays re-observable.
    intervention_required: bool = False


AcceptedNeverCalledEvidence = CompleteNeverCalledWitness | TypedEvidenceError


@dataclass(frozen=True)
class RecoveryEvidenceNode:
    """Typed per-obligation IR fact, never an Action or write authorization.

    A later formal-result node can depend on shared original-Effect nodes,
    and a successor on formal-result proof. Evidence remains invocation-local.
    """

    obligation: RecoveryObligation
    effect: StagedEffect | None
    final_postcondition: bool | None
    never_called_evidence: AcceptedNeverCalledEvidence | None = None
    source_conflict: bool = False
    depends_on: tuple[RecoveryEvidenceNode, ...] = ()
    # A verified native GitHub object, not a standalone Boolean assertion.
    source_object_ref: str | None = None
    # Original native checkpoint fact; never a write or replay permission.
    write_call_entered: bool | None = None
    materialization_observation: MaterializationProof | None = None
    # Separate positive outcome; original physical Git history is unchanged.
    forward_correction_observation: MaterializationProof | None = None
    forward_correction_source_comment_id: int | None = None


@dataclass(frozen=True)
class RecoveryProofResult:
    """Proof-carrying pure DAG output, never write or routing authority.

    The witness is the already-observed positive fact, source-qualified
    never-called chain, or precise unresolved/contradictory evidence.
    """

    disposition: RecoveryProofDisposition
    obligation: RecoveryObligation
    witness: RecoveryEvidenceNode | CompleteNeverCalledWitness | TypedEvidenceError
    remaining_obligation: RecoveryObligation | None
    # Native source-owned Effect position, not a new policy or write authority.
    # Unknown until the accepted Effect sequence and checkpoint qualify it.
    frontier_index: int | None = None


def evaluate_recovery_evidence(
    node: RecoveryEvidenceNode, *, prior_native_refs: Collection[str] = ()
) -> RecoveryProofResult:
    """One pure DAG proof evaluator retaining evidence and unfinished obligations.

    Positive current state does not require attempt-history enumeration.
    A missing write is NOT_APPLIED only with a complete never-called witness;
    no domain proof can authorize an Effect, Action, successor, or retry.
    """

    memo: dict[int, RecoveryProofResult] = {}
    visiting: set[int] = set()
    proven_native_refs: set[str] = set()

    def evaluate(fact: RecoveryEvidenceNode) -> RecoveryProofResult:
        identity = id(fact)
        if identity in visiting:
            return RecoveryProofResult("CONFLICT", fact.obligation, fact, fact.obligation)
        if identity in memo:
            return memo[identity]
        visiting.add(identity)
        dependencies = tuple(evaluate(parent) for parent in fact.depends_on)
        visiting.remove(identity)
        conflicting = next((p for p in dependencies if p.disposition == "CONFLICT"), None)
        incomplete = next((p for p in dependencies if p.disposition != "SATISFIED"), None)
        native_ref = (
            fact.source_object_ref
            if fact.final_postcondition is True
            and fact.effect is not None
            and fact.effect.kind == "issue-comment"
            else None
        )
        duplicate_native_ref = native_ref is not None and (
            native_ref in prior_native_refs or native_ref in proven_native_refs
        )

        if fact.source_conflict or duplicate_native_ref:
            result = RecoveryProofResult("CONFLICT", fact.obligation, fact, fact.obligation)
        elif (
            isinstance(fact.never_called_evidence, TypedEvidenceError)
            and fact.never_called_evidence.category == "CONFLICT"
        ):
            result = RecoveryProofResult(
                "CONFLICT", fact.obligation, fact.never_called_evidence, fact.obligation
            )
        elif conflicting is not None:
            result = RecoveryProofResult(
                "CONFLICT", fact.obligation, conflicting.witness, conflicting.remaining_obligation
            )
        elif incomplete is not None:
            result = RecoveryProofResult(
                "UNKNOWN", fact.obligation, incomplete.witness, incomplete.remaining_obligation
            )
        elif (
            fact.final_postcondition is True
            and fact.effect is not None
            and fact.effect.kind == "issue-comment"
            and (
                fact.source_object_ref is None
                or re.fullmatch(r"issues/comments/[1-9][0-9]*", fact.source_object_ref) is None
            )
        ):
            # The adapter already checked the native source. An unqualified
            # bool (or malformed source identity) is not positive proof.
            result = RecoveryProofResult("UNKNOWN", fact.obligation, fact, fact.obligation)
        elif fact.final_postcondition is True:
            result = RecoveryProofResult("SATISFIED", fact.obligation, fact, None)
        elif fact.final_postcondition is False and isinstance(
            fact.never_called_evidence, CompleteNeverCalledWitness
        ):
            result = RecoveryProofResult(
                "NOT_APPLIED", fact.obligation, fact.never_called_evidence, fact.obligation
            )
        else:
            witness = (
                fact.never_called_evidence
                if isinstance(fact.never_called_evidence, TypedEvidenceError)
                else fact
            )
            result = RecoveryProofResult("UNKNOWN", fact.obligation, witness, fact.obligation)
        memo[identity] = result
        if result.disposition == "SATISFIED" and native_ref is not None:
            proven_native_refs.add(native_ref)
        return result

    return evaluate(node)


def _accepted_formal_effect_body(effect: StagedEffect) -> str | None:
    """Project an immutable Effect's formal marker without authorizing it."""

    if effect.kind != "issue-comment":
        return None
    payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
    body = None if payload is None else payload.get("body")
    return body if isinstance(body, str) and _marker(body) in _FORMAL_RESULT_MARKERS else None


def _recovery_obligation(effect: StagedEffect, source: WorkerRequest) -> RecoveryObligation:
    """Project an existing Effect identity into one typed DAG obligation."""

    if effect.derived:
        return "SUCCESSOR"
    body = _accepted_formal_effect_body(effect)
    return (
        "FORMAL_RESULT"
        if body is not None and _marker(body) == _expected_formal_marker(source)
        else "ORIGINAL_EFFECT"
    )


def _accepted_archive_dispatch_prefix(
    attempted: Sequence[StagedEffect],
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    default_branch: str,
) -> StagedEffect | None:
    """Identify the invocation-owned Archive control from the existing checkpoint.

    The semantic ACCEPT is unchanged. Only the exact deterministic dispatch
    for its original authorization revision can precede Formal/Successor.
    """
    if not attempted or (source.role, source.action, record.result_kind) != (
        "lead",
        "finalize-change",
        "archive-ready",
    ):
        return None
    payload = _fresh_workflow_dispatch_payload(
        issue_number=source.issue_number,
        change=record.change,
        current_revision=record.authorization_revision,
        default_branch=default_branch,
    )
    entry = _effect_document(GITHUB_MUTATION_KIND, payload)
    expected = StagedEffect(entry["kind"], entry["payload_json"])
    return expected if attempted[0] == expected else None


def _prepend_archive_dispatch(raw: str, effect: StagedEffect) -> str:
    """Retain the exact observed control as a read-only prefix on reentry."""
    document = json.loads(raw)
    requested = document["requested_effects"]
    entry = {"kind": effect.kind, "payload_json": effect.payload_json}
    if not requested or requested[0] != entry:
        requested.insert(0, entry)
    return json.dumps(document, sort_keys=True, separators=(",", ":"))


def _qualified_accepted_derived_suffix_identity(
    attempted: Sequence[StagedEffect],
    *,
    original_count: int,
    typed_original: BoundedActionResult,
    source: WorkerRequest,
    change: str,
    result_kind: str,
    request_comment_id: int,
    attempted_revision: object,
) -> tuple[StagedEffect, str, str] | None:
    """One immutable Formal/Successor ordinal identity proof for R9 and native history."""
    tail = attempted[original_count:]
    if not tail:
        return None
    # Application-owned control Effects have their own positive postcondition
    # owner. They are not Formal/Successor identities or historical no-call facts.
    if all(effect.kind == GITHUB_MUTATION_KIND and not effect.derived for effect in tail):
        return None
    if len(tail) > 2:
        raise ValueError("accepted derived suffix exceeds Formal and Successor")
    formal_identity = _attempted_formal_identity(
        attempted,
        source=source,
        change=change,
        result_kind=result_kind,
        request_comment_id=request_comment_id,
    )
    if (
        formal_identity is None
        or formal_identity[0] != tail[0]
        or formal_identity[1] != attempted_revision
    ):
        raise ValueError("accepted Formal Result ordinal/revision mismatch")
    if len(tail) == 2:
        expected_successor = derived_transition_effect(
            issue_number=source.issue_number,
            change=change,
            successor=next_action(typed_original.action, typed_original.result),
        )
        if tail[1] != expected_successor:
            raise ValueError("accepted Successor identity mismatch")
    return formal_identity


def _accepted_frontier_obligation(original_count: int, index: int) -> RecoveryObligation | None:
    """One source of truth for accepted ordinal Original/Formal/Successor slots."""
    if not 0 <= index < original_count + 2:
        return None
    if index < original_count:
        return "ORIGINAL_EFFECT"
    return "FORMAL_RESULT" if index == original_count else "SUCCESSOR"


def _observe_accepted_effect_fact(
    effect: StagedEffect,
    adapter: GitHubEffectAdapter,
    *,
    source: WorkerRequest,
) -> RecoveryEvidenceNode:
    """Project one canonical native observation into a source-qualified fact."""

    if effect.kind == "issue-comment":
        source_ref = adapter.observe_issue_comment_source_ref(effect)
        return RecoveryEvidenceNode(
            _recovery_obligation(effect, source),
            effect,
            final_postcondition=source_ref is not None,
            source_object_ref=source_ref,
        )
    payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
    if (
        effect.kind == GITHUB_MUTATION_KIND
        and payload is not None
        and payload.get("operation") == "application-materialize"
    ):
        materialization = adapter.observe_materialization_proof(payload)
        obligation = _recovery_obligation(effect, source)
        observation: MaterializationProof | None = materialization
        if materialization.disposition == "INCOMPLETE" and (
            materialization.application_request is None
            or materialization.application_request != find_materialization_payload(payload, source)
        ):
            # A compatibility projection may change a write preimage. It
            # cannot establish an exact missing frontier for this intent.
            observation = None
        historical_original = (
            adapter.accepted_intent
            and obligation == "ORIGINAL_EFFECT"
            and materialization.historical_witness is not None
        )
        correction_observer = getattr(adapter, "observe_accepted_correction", None)
        correction = (
            correction_observer(effect)
            if callable(correction_observer)
            and obligation == "ORIGINAL_EFFECT"
            and materialization.disposition != "COMPLETE"
            and not historical_original
            else None
        )
        corrected = correction is not None
        return RecoveryEvidenceNode(
            obligation,
            effect,
            final_postcondition=(
                materialization.disposition == "COMPLETE" or historical_original or corrected
            ),
            source_conflict=(
                materialization.disposition == "CONTRADICTORY"
                and not historical_original
                and not corrected
            ),
            materialization_observation=observation,
            forward_correction_observation=None if correction is None else correction[1],
            forward_correction_source_comment_id=None if correction is None else correction[0],
        )
    return RecoveryEvidenceNode(
        _recovery_obligation(effect, source),
        effect,
        final_postcondition=adapter.observe_postcondition(effect),
    )


def _observe_accepted_effect_prefix(
    effects: Sequence[StagedEffect],
    adapter: GitHubEffectAdapter,
    *,
    source: WorkerRequest,
) -> tuple[RecoveryEvidenceNode, ...] | RecoveryProofResult:
    """Return qualified leaves or the first incomplete typed DAG proof.

    No caller may reinterpret an absent prefix as a different proof outcome.
    """

    nodes: list[RecoveryEvidenceNode] = []
    seen_native_comments: set[str] = set()
    for index, effect in enumerate(effects):
        fact = _observe_accepted_effect_fact(effect, adapter, source=source)
        proof = evaluate_recovery_evidence(fact, prior_native_refs=seen_native_comments)
        if proof.disposition != "SATISFIED":
            return replace(proof, frontier_index=index)
        if fact.source_object_ref is not None:
            seen_native_comments.add(fact.source_object_ref)
        nodes.append(fact)
    return tuple(nodes)


@dataclass(frozen=True)
class AcceptedPostEffectProof:
    """Read-only recovery outcome from the canonical materialization owner."""

    disposition: Literal["COMPLETE", "MISSING_PR", "NOT_APPLIED", "INDETERMINATE", "UNSAFE"]
    reason: str
    carrier_plan: CarrierPlan | None = None
    # Positive Original witness remains separate from the actual pending
    # Original/Formal/Successor frontier. Both come from this Application DAG.
    original_effect_proof: RecoveryProofResult | None = None
    pending_frontier_proof: RecoveryProofResult | None = None
    initial_test_save: StagedEffect | None = None
    settled_merge: SettledMergeCarrier | None = None

    @classmethod
    def from_evidence_error(cls, error: TypedEvidenceError) -> AcceptedPostEffectProof:
        """One typed error-to-presentation projection; never replay authority."""
        return cls(
            "UNSAFE" if error.category == "CONFLICT" else "INDETERMINATE",
            error.detail,
        )

    def __post_init__(self) -> None:
        if (self.disposition == "MISSING_PR") != (self.carrier_plan is not None):
            raise ValueError("only an exact missing-PR recovery may carry a CarrierPlan")

    @property
    def continuation(self) -> Literal["CONTINUE", "OBSERVE", "REJECT"]:
        """One contract decision table for dispatch and continuation admission."""

        if (
            self.disposition == "NOT_APPLIED"
            and self.initial_test_save is not None
            and self.original_effect_proof is not None
            and self.original_effect_proof.disposition == "NOT_APPLIED"
            and isinstance(self.original_effect_proof.witness, CompleteNeverCalledWitness)
        ):
            return "CONTINUE"
        return _POST_EFFECT_ADMISSION[self.disposition]

    @property
    def runtime_repair_frontier(self) -> RecoveryProofResult | None:
        """Expose only an unresolved, typed obligation already qualified by Application.

        This is not write permission. An observation error or a naked UNKNOWN
        cannot prove an irreducible repair obligation; only the canonical
        witness of an entered write, an unprovable history boundary, an
        exact missing materialization, or a source conflict may be presented
        for Human maintenance.
        """

        # Original Effects must be settled before Formal Result / Successor.
        # A pending downstream proof cannot hide an unresolved earlier frontier.
        proof = self.original_effect_proof
        if proof is None or proof.disposition == "SATISFIED":
            proof = self.pending_frontier_proof
        if (
            self.disposition not in {"INDETERMINATE", "UNSAFE"}
            or proof is None
            or proof.disposition not in {"UNKNOWN", "CONFLICT"}
            or proof.remaining_obligation is None
            or type(proof.frontier_index) is not int
            or proof.frontier_index < 0
        ):
            return None
        if proof.disposition == "UNKNOWN":
            witness = proof.witness
            if isinstance(witness, TypedEvidenceError):
                return proof if witness.intervention_required else None
            if (
                isinstance(witness, RecoveryEvidenceNode)
                and witness.final_postcondition is False
                and witness.effect is not None
            ):
                materialization = witness.materialization_observation
                if witness.write_call_entered is True or (
                    materialization is not None
                    and materialization.disposition == "INCOMPLETE"
                    and materialization.carrier_plan is None
                ):
                    # A qualified read can prove the consequence is missing.
                    # It cannot prove the accepted intent was never called.
                    return proof
            return None
        return proof


def _accepted_activation_effect_identity(
    accepted_raw: str,
    *,
    source: WorkerRequest,
    change: str,
    projected_raw: str | None = None,
) -> AcceptedActivationEffectIdentity:
    """Bind the one uncertain materialization to immutable accepted intent.

    Every original Effect must be accounted for: an unknown historical write
    cannot be silently ignored.  The Application-owned formal comment is not
    in that immutable set and does not change its identity or cardinality.
    """

    accepted = parse_effect_batch(accepted_raw, source, authorized_change=change)
    originals: list[StagedEffect] = []
    for effect in accepted.effects:
        if effect.kind != GITHUB_MUTATION_KIND:
            return AcceptedActivationEffectIdentity("UNSAFE")
        payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
        if payload is None or payload.get("operation") != "application-materialize":
            return AcceptedActivationEffectIdentity("UNSAFE")
        if find_materialization_payload(payload, source) is None:
            return AcceptedActivationEffectIdentity("UNSAFE")
        originals.append(effect)

    if not originals:
        return AcceptedActivationEffectIdentity("MISSING")
    if len(originals) != 1:
        return AcceptedActivationEffectIdentity("AMBIGUOUS")
    original = originals[0]
    if projected_raw is None:
        return AcceptedActivationEffectIdentity("EXACT", original)

    projected = parse_effect_batch(projected_raw, source, authorized_change=change)
    original_payload = _effect_payload(
        {"kind": original.kind, "payload_json": original.payload_json}
    )
    matches: list[int] = []
    for index, effect in enumerate(projected.effects):
        if effect.kind != GITHUB_MUTATION_KIND:
            continue  # Application-derived formal result has its own owner.
        payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
        if payload != original_payload:
            return AcceptedActivationEffectIdentity("UNSAFE")
        matches.append(index)
    if not matches:
        return AcceptedActivationEffectIdentity("MISSING")
    if len(matches) != 1:
        return AcceptedActivationEffectIdentity("AMBIGUOUS")
    return AcceptedActivationEffectIdentity("EXACT", original, matches[0])


def _accepted_original_source_identity_error(
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
) -> TypedEvidenceError | None:
    """Exact immutable ACCEPTED identity fact, shared before any source read."""
    if record.disposition == "ACCEPTED" and (record.issue_number, record.role, record.action) == (
        source.issue_number,
        source.role,
        source.action,
    ):
        return None
    return TypedEvidenceError(
        "CONFLICT",
        "ORIGINAL_SOURCE",
        "accepted original source identity conflicts",
        record.request_comment_id,
    )


def _qualified_accepted_original_effects(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    raw_worker_result: str,
    repository: str,
    token: str,
) -> EffectBatch | TypedEvidenceError:
    """One source-identity reader shared by accepted original proof stages.

    Source qualification is evidence, not a mutation or Action decision.
    The caller preserves the native read-only or post-effect stage boundary.
    """
    source_error = _accepted_original_source_identity_error(record, source)
    if source_error is not None:
        return source_error
    try:
        batch = parse_effect_batch(raw_worker_result, source, authorized_change=record.change)
    except (TypeError, ValueError, json.JSONDecodeError):
        return TypedEvidenceError(
            "CONFLICT",
            "ORIGINAL_PARSE",
            "accepted original Effect identity invalid",
            record.request_comment_id,
        )
    if batch.typed_result is None or batch.typed_result.result.kind.value != record.result_kind:
        return TypedEvidenceError(
            "CONFLICT",
            "ORIGINAL_RESULT",
            "accepted original result identity invalid",
            record.request_comment_id,
        )
    if batch.effects:
        return batch
    # v2 may remove already-applied original Effects. Recover their exact
    # source identity for READ-ONLY proof only; never feed these Effects to
    # the execution planner or treat a source failure as NOT_APPLIED.
    projected = json.loads(raw_worker_result)
    if isinstance(projected, dict) and projected.get("_semantic_intent_version") == 2:
        try:
            physical = _qualified_physical_original_accepted_effects(
                record=record, source=source, repository=repository, token=token
            )
        except OSError:
            return TypedEvidenceError(
                "UNKNOWN",
                "ORIGINAL_SOURCE_GET",
                "immutable physical original source read unavailable",
                record.request_comment_id,
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            return TypedEvidenceError(
                "CONFLICT",
                "ORIGINAL_SOURCE",
                "immutable physical original cannot be qualified",
                record.request_comment_id,
            )
        # The v2 physical source is qualified exactly once in this invocation.
        # An unqualified source is UNKNOWN, not a second legacy zero-Effect read.
        if physical is None:
            return TypedEvidenceError(
                "UNKNOWN",
                "ORIGINAL_SOURCE",
                "immutable physical original source not qualified",
                record.request_comment_id,
            )
        return physical
    # Physical-zero truth is a source qualification, not a projection shape.
    # Only a positive native source witness returns an empty qualified batch.
    category: Literal["UNKNOWN", "CONFLICT"] = "UNKNOWN"
    stage = "ZERO_ORIGINAL"
    detail = "accepted zero-Effect source not proven"
    try:
        if _verified_zero_original_accepted_effects(
            record=record, source=source, repository=repository, token=token
        ):
            return batch
    except OSError:
        stage = "ZERO_ORIGINAL_GET"
    except (TypeError, ValueError):
        category = "CONFLICT"
        stage = "ZERO_ORIGINAL_IDENTITY"
        detail = "accepted zero-Effect source identity invalid"
    return TypedEvidenceError(category, stage, detail, record.request_comment_id)


@dataclass(frozen=True)
class ForwardCorrectionWitness:
    """A distinct Git consequence, not proof that an accepted Effect ran."""

    human_comment_id: int
    repair_pr: int
    repair_head: str
    materialization: MaterializationProof
    prospective: bool = False
    qualified_at: str | None = None


def _qualified_forward_correction_witness(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    original_payload: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    accepted_successor_routing: tuple[str, str] | None = None,
    prospective_only: bool = False,
    historical_correction: HistoricalCorrectionObservation | None = None,
) -> ForwardCorrectionWitness | None:
    """Requalify a Human source and its separate, exact Git witness.

    A positive result is *read-only correction evidence*. The normal
    Application still owns semantic adoption, Formal Result publication,
    successor authorization, and every eventual write. A R9 request alone
    grants none of those capabilities.
    """

    if prospective_only:
        # Only the supplemental Quality/readback consumer uses this distinct
        # source. Original R9 observation and accepted Effect settlement do not.
        return _read_prospective_forward_correction_witness(
            record=record,
            source=source,
            original_payload=original_payload,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            historical_correction=historical_correction,
        )

    if (
        record.disposition != "ACCEPTED"
        or (record.issue_number, record.role, record.action)
        != (source.issue_number, source.role, source.action)
        or not isinstance(repository, str)
        or "/" not in repository
    ):
        return None
    original_request = find_materialization_payload(original_payload, source)
    if original_request is None or original_request.pr_number is None:
        return None

    comments = _paged_github_list(
        repository, token, f"issues/{source.issue_number}/comments?sort=created&direction=asc"
    )
    decisions = [
        (comment, decision)
        for comment in comments
        if is_github_actions_comment(comment)
        and (decision := parse_application_decision(comment.get("body"))) is not None
        and decision.request_comment_id == record.request_comment_id
    ]
    if len(decisions) != 1 or decisions[0][1] != record:
        return None
    decision_comment = decisions[0][0]
    if not isinstance(decision_comment.get("body"), str):
        return None
    decision_digest = hashlib.sha256(cast(str, decision_comment["body"]).encode()).hexdigest()
    decision_time = decision_comment.get("created_at")
    owner = repository.split("/", 1)[0]
    pr = _as_mapping(_github_json(repository, token, f"pulls/{original_request.pr_number}"))
    head = None if pr is None else _as_mapping(pr.get("head"))
    base = None if pr is None else _as_mapping(pr.get("base"))
    head_repo = None if head is None else _as_mapping(head.get("repo"))
    base_repo = None if base is None else _as_mapping(base.get("repo"))
    current_head = None if head is None else head.get("sha")
    if (
        pr is None
        or pr.get("number") != original_request.pr_number
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or pr.get("draft") is True
        or head is None
        or not isinstance(current_head, str)
        or _SHA.fullmatch(current_head) is None
        or head.get("ref") != original_request.branch
        or head_repo is None
        or head_repo.get("full_name") != repository
        or base is None
        or base.get("ref") != default_branch
        or base_repo is None
        or base_repo.get("full_name") != repository
    ):
        return None
    candidates: list[tuple[int, int, str]] = []
    for comment in comments:
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(body)
        if fields is None:
            continue
        user = comment.get("user")
        comment_id = comment.get("id")
        if (
            not isinstance(user, Mapping)
            or user.get("login") != owner
            or user.get("type") != "User"
            or comment.get("performed_via_github_app") is not None
            or type(comment_id) is not int
            or comment_id <= 0
            or not isinstance(decision_time, str)
            or not isinstance(comment.get("created_at"), str)
            or cast(str, comment["created_at"]) <= decision_time
            or comment.get("updated_at") != comment.get("created_at")
            or fields.get("Issue") != str(source.issue_number)
            or fields.get("Change") != record.change
            or fields.get("Action") != source.action
            or fields.get("Accepted-Request-Comment") != str(record.request_comment_id)
            or fields.get("Accepted-Decision-SHA256") != decision_digest
            or fields.get("Repair-PR") != str(original_request.pr_number)
            or fields.get("Repair-HEAD") != current_head
        ):
            continue
        candidates.append((comment_id, original_request.pr_number, fields["Repair-HEAD"]))
    if len(candidates) != 1:
        # Multiple otherwise-qualified R9 sources are not an implicit
        # priority or timestamp-based authority selection.
        return None
    human_id, pr_number, head_sha = candidates[0]
    native = _as_mapping(_github_json(repository, token, f"issues/comments/{human_id}"))
    native_user = None if native is None else _as_mapping(native.get("user"))
    if (
        native is None
        or native.get("id") != human_id
        or native.get("issue_url")
        != f"https://api.github.com/repos/{repository}/issues/{source.issue_number}"
        or native.get("author_association") != "OWNER"
        or native.get("body")
        != next(
            (comment.get("body") for comment in comments if comment.get("id") == human_id),
            None,
        )
        or native.get("performed_via_github_app") is not None
        or native_user is None
        or native_user.get("login") != owner
        or native_user.get("type") != "User"
        or native.get("created_at") != native.get("updated_at")
        or head_sha != current_head
        or pr_number != original_request.pr_number
    ):
        return None
    # Reconcile the materialization here. Independent OpenSpec review
    # remains the native Action derived after the accepted result.
    commit = _as_mapping(_github_json(repository, token, f"git/commits/{head_sha}"))
    message = None if commit is None else commit.get("message")
    parents = None if commit is None else commit.get("parents")
    if (
        commit is None
        or commit.get("sha") != head_sha
        or not isinstance(message, str)
        or not message.strip()
        or message == original_request.message
        or not isinstance(parents, list)
        or len(parents) != 1
        or not isinstance(parent := _as_mapping(parents[0]), Mapping)
        or parent.get("sha") != original_request.base_sha
    ):
        return None
    # This correction only changes the commit identity on the same parent.
    # The canonical proof compares the accepted preimages against that parent.
    corrected_payload = {**original_payload, "message": message}
    correction = prove_materialization(
        corrected_payload,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=record.authorization_revision,
        allow_pending_continuation=True,
        accepted_successor_routing=accepted_successor_routing,
        accepted_intent=True,
    )
    if (
        correction.disposition != "COMPLETE"
        or correction.witness is None
        or correction.witness.revision != head_sha
        or correction.target is None
        or correction.target.revision != head_sha
    ):
        return None
    return ForwardCorrectionWitness(human_id, pr_number, head_sha, correction)


def _read_prospective_forward_correction_witness(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    original_payload: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    historical_correction: HistoricalCorrectionObservation | None = None,
) -> ForwardCorrectionWitness | None:
    """Reconstruct the exact native review and reserved Human approval, read only."""
    from investment_strategy.scheduled_agent_forward_correction_same_account_review import (
        read_native_observed_prospective_approval,
    )

    original = find_materialization_payload(original_payload, source)
    if (
        original is None
        or original.pr_number is None
        or not valid_prospective_files(original.files)
        or record.disposition != "ACCEPTED"
        or record.result_kind != "more-implementation-required"
        or (record.issue_number, record.role, record.action)
        != (source.issue_number, "executor", "implement-change")
        or (source.role, source.action) != (record.role, record.action)
        or _SHA.fullmatch(current_revision) is None
    ):
        return None
    try:
        receipt_rows = [
            comment
            for comment in _paged_github_list(
                repository,
                token,
                f"issues/{source.issue_number}/comments?sort=created&direction=asc",
            )
            if is_github_actions_comment(comment)
            and (parsed := parse_application_decision(comment.get("body"))) is not None
            and parsed.request_comment_id == record.request_comment_id
        ]
        if len(receipt_rows) != 1:
            return None
        receipt = receipt_rows[0]
        receipt_id = receipt.get("id")
        body = receipt.get("body")
        accepted_at = receipt.get("created_at")
        if (
            type(receipt_id) is not int
            or receipt_id <= 0
            or not isinstance(body, str)
            or parse_application_decision(body) != record
            or not isinstance(accepted_at, str)
            or receipt.get("updated_at") != accepted_at
            or receipt.get("issue_url")
            != github_repository_api_url(repository, f"issues/{source.issue_number}")
        ):
            return None
        fresh_receipt = _as_mapping(
            _github_json(repository, token, f"issues/comments/{receipt_id}")
        )
        if (
            fresh_receipt is None
            or not is_github_actions_comment(fresh_receipt)
            or any(
                fresh_receipt.get(field) != receipt.get(field)
                for field in ("id", "body", "issue_url", "created_at", "updated_at")
            )
        ):
            return None
        repo = _as_mapping(_github_json(repository, token, ""))
        owner = None if repo is None else _as_mapping(repo.get("owner"))
        if (
            repo is None
            or repo.get("full_name") != repository
            or repo.get("default_branch") != default_branch
            or owner is None
            or not isinstance(owner_login := owner.get("login"), str)
            or owner_login != repository.split("/", 1)[0]
            or type(owner_id := owner.get("id")) is not int
            or owner_id <= 0
            or owner.get("type") != "User"
        ):
            return None
        live_head = _fresh_branch_head(repository, token, original.branch)
        if live_head is None or live_head in (original.base_sha, current_revision):
            return None
        target = CurrentCorrectionTarget(
            repository,
            owner_login,
            owner_id,
            source.issue_number,
            record.change,
            source.role,
            source.action,
            original.pr_number,
            f"refs/heads/{original.branch}",
            original.base_sha,
            current_revision,
            default_branch,
        )
        audit = AcceptedAudit(
            record.request_comment_id,
            hashlib.sha256(body.encode()).hexdigest(),
            source.issue_number,
            record.change,
            accepted_at,
            source.role,
            source.action,
            original.message,
            original.files,
        )
        qualified = read_native_observed_prospective_approval(
            target=target,
            audit=audit,
            observed_carrier_sha=live_head,
            token=token,
            read=_github_json,
            historical_cutoff=None
            if historical_correction is None
            else historical_correction.cutoff,
            target_sha=None if historical_correction is None else historical_correction.revision,
        )
        if qualified is None or (
            historical_correction is not None
            and qualified.comment_id != historical_correction.forward_correction_comment_id
        ):
            return None
        return _qualified_nested_forward_correction_witness(
            record=record,
            source=source,
            original_payload=original_payload,
            approval=qualified,
            live_carrier_revision=live_head,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _qualified_prospective_original(
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    original_payload: Mapping[str, object],
    approval: ReservedProspectiveApproval,
) -> MaterializationRequest | None:
    audit, manifest = approval.subject.audit, approval.subject.review.manifest
    original = find_materialization_payload(original_payload, source)
    batch = parse_effect_batch(record.raw_worker_result, source, authorized_change=record.change)
    if (
        original is None
        or not _implementation_development_save(batch, include_task_markers=False)
        or len(batch.effects) != 1
        or _effect_payload(
            {"kind": batch.effects[0].kind, "payload_json": batch.effects[0].payload_json}
        )
        != original_payload
        or not valid_prospective_files(original.files)
        or frozenset(original.files) != frozenset(manifest.files)
        or original.base_sha != manifest.parent
        or original.pr_number != manifest.pull_request
        or f"refs/heads/{original.branch}" != manifest.ref
        or original.message != audit.original_git_message
        or manifest.message == original.message
        or manifest.message.splitlines()[0] == original.message.splitlines()[0]
    ):
        return None
    return original


def _qualified_nested_forward_correction_witness(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    original_payload: Mapping[str, object],
    approval: ReservedProspectiveApproval,
    live_carrier_revision: str,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> ForwardCorrectionWitness | None:
    """Observe a separately authorized physical correction without adopting old intent."""
    subject = approval.subject
    audit, review = subject.audit, subject.review
    intended_normalization, intended_authored = subject.normalization_sha, subject.target_sha
    manifest = review.manifest
    if (
        record.disposition != "ACCEPTED"
        or record.result_kind != "more-implementation-required"
        or (record.issue_number, record.role, record.action, record.change)
        != (source.issue_number, "executor", "implement-change", manifest.change)
        or (audit.issue, audit.role, audit.action, audit.change, audit.request_comment_id)
        != (
            record.issue_number,
            record.role,
            record.action,
            record.change,
            record.request_comment_id,
        )
        or (source.role, source.action) != ("executor", "implement-change")
        or manifest.repository != repository
        or manifest.issue != source.issue_number
    ):
        return None
    original = _qualified_prospective_original(record, source, original_payload, approval)
    if original is None:
        return None
    # The approval binds fixed N/T; live W is verified separately against T.
    normalization, authored = intended_normalization, intended_authored
    payload = {
        **original_payload,
        "base_sha": manifest.parent,
        "message": manifest.message,
        "files": [asdict(file) for file in manifest.files],
    }
    proof = prove_forward_correction_materialization(
        payload,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        normalization_revision=normalization,
        authored_revision=authored,
        reviewed_trees=(manifest.import_tree, manifest.target_tree),
        reviewed_default_revision=manifest.default_revision,
        live_carrier_revision=live_carrier_revision,
        prospective_approval=approval,
    )
    if proof.disposition != "COMPLETE" or proof.target is None or proof.witness is None:
        return None
    return ForwardCorrectionWitness(
        approval.comment_id,
        manifest.pull_request,
        authored,
        proof,
        prospective=True,
        qualified_at=approval.effective_at,
    )


def _accepted_forward_correction_target(
    *,
    record: ApplicationDecisionRecord | None,
    source: WorkerRequest,
    original_payload: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> ValidationResourceTarget | None:
    """Reuse a separately proven target; validation itself remains mandatory."""
    # The accepted effect and exact independent Git witness qualify this
    # target, not a hard-coded Role/Action. First activation retains its
    # separate authority because there is no existing Change carrier.
    if record is None or record.disposition != "ACCEPTED" or record.change == "unset":
        return None
    try:
        witness = _qualified_forward_correction_witness(
            record=record,
            source=source,
            original_payload=original_payload,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
        )
    except (OSError, RuntimeError, ValueError):
        # A missing R9 observation never substitutes the original target.
        # Only the positive corrected witness may change this validation
        # target; the original materialization gate remains authoritative.
        return None
    return None if witness is None else witness.materialization.target


def _accepted_correction_observer_for_batch(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    batch: EffectBatch,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    accepted_successor_routing: tuple[str, str] | None = None,
) -> Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None:
    """Only the exact original materialization may use a distinct correction."""

    # A correction can satisfy exactly one qualified materialization in an
    # accepted batch. Other effects keep their own postcondition obligations;
    # neither partial completion nor duplicate materializations are waived.
    materializations: list[tuple[StagedEffect, Mapping[str, object]]] = []
    for effect in batch.effects:
        payload = _effect_payload({"kind": effect.kind, "payload_json": effect.payload_json})
        if (
            effect.kind == GITHUB_MUTATION_KIND
            and payload is not None
            and payload.get("operation") == "application-materialize"
        ):
            materializations.append((effect, payload))
    if len(materializations) != 1 or record.disposition != "ACCEPTED":
        return None
    original, payload = materializations[0]

    def source_qualified(effect: StagedEffect) -> tuple[int, MaterializationProof] | None:
        if effect != original:
            return None
        witness = _qualified_forward_correction_witness(
            record=record,
            source=source,
            original_payload=payload,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_successor_routing=accepted_successor_routing,
        )
        if witness is None:
            return None
        return witness.human_comment_id, witness.materialization

    # A distinct correction must already be source-qualified to install this
    # observer. An ordinary accepted intent with no R9 remains on the
    # unchanged Application signature and original postcondition contract.
    try:
        return source_qualified if source_qualified(original) is not None else None
    except OSError:
        # Incomplete reads cannot establish an independent correction.
        return None


def _observe_accepted_post_effect_result(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> AcceptedPostEffectProof:
    """Reconcile original intent; do not treat an absent write as replayable.

    The existing materialization proof distinguishes COMPLETE, INCOMPLETE,
    UNKNOWN and CONTRADICTORY using fresh GitHub reads.  This adapter only
    translates those established outcomes into the recovery contract; it
    owns no independent state, effect registry or GitHub transport.
    """

    if (source, record.change, record.result_kind) != (
        WorkerRequest(record.issue_number, "lead", "propose-change"),
        "unset",
        _FIRST_ACTIVATION_RESULT,
    ):
        # Reuse the existing original Effect postcondition owner for every
        # other accepted Action, without classifying by the exception string.
        try:
            raw = _accepted_worker_result_for_continuation(
                accepted_intent=record,
                source=source,
                repository=repository,
                token=token,
                request_comment_id=record.request_comment_id,
            )
        except OSError:
            return AcceptedPostEffectProof(
                "INDETERMINATE", "accepted original Effect source proof unavailable"
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            return AcceptedPostEffectProof("UNSAFE", "accepted original Effect identity invalid")
        batch = _qualified_accepted_original_effects(
            record=record,
            source=source,
            raw_worker_result=raw,
            repository=repository,
            token=token,
        )
        if isinstance(batch, TypedEvidenceError):
            return AcceptedPostEffectProof.from_evidence_error(batch)
        # Physical-zero was positively qualified by the same original-source
        # reader above. The empty prefix is a valid shared proof input; do not
        # retain a competing completion decision for zero-original Effects.
        adapter = GitHubEffectAdapter(
            repository,
            token,
            source,
            authorized_change=record.change,
            current_revision=current_revision,
            expected_result_kind=record.result_kind,
            request_comment_id=record.request_comment_id,
            authorization_revision=record.authorization_revision,
            allow_pending_continuation=True,
            accepted_intent=True,
            physical_marker_save=record.result_kind == "more-implementation-required"
            and _implementation_development_save(batch)
            and not _implementation_development_save(batch, include_task_markers=False),
            accepted_correction_observer=_accepted_correction_observer_for_batch(
                record=record,
                source=source,
                batch=batch,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
            ),
        )
        observed_originals = _observe_accepted_effect_prefix(batch.effects, adapter, source=source)
        if isinstance(observed_originals, RecoveryProofResult):
            return AcceptedPostEffectProof(
                "UNSAFE" if observed_originals.disposition == "CONFLICT" else "INDETERMINATE",
                "accepted original Effect postconditions unproven",
                original_effect_proof=observed_originals,
            )
        return AcceptedPostEffectProof("COMPLETE", "accepted original obligation proven")
    accepted_raw = _accepted_worker_result_for_continuation(
        accepted_intent=record,
        source=source,
        repository=repository,
        token=token,
        request_comment_id=record.request_comment_id,
    )
    identity = _accepted_activation_effect_identity(
        accepted_raw, source=source, change=record.change
    )
    if identity.disposition != "EXACT" or identity.effect is None:
        return AcceptedPostEffectProof("UNSAFE", f"original identity: {identity.disposition}")
    payload = _effect_payload(
        {"kind": identity.effect.kind, "payload_json": identity.effect.payload_json}
    )
    if payload is None:
        return AcceptedPostEffectProof("UNSAFE", "original payload unavailable")
    materialization = find_materialization_payload(payload, source)
    if materialization is None:
        return AcceptedPostEffectProof("UNSAFE", "original materialization invalid")
    if (materialization.expected_change, materialization.base_sha) != (
        "unset",
        record.authorization_revision,
    ):
        return AcceptedPostEffectProof("UNSAFE", "accepted materialization contract mismatch")

    proof = prove_materialization(
        payload,
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=record.authorization_revision,
        allow_pending_continuation=True,
        accepted_intent=True,
    )
    if proof.carrier_plan is not None:
        return AcceptedPostEffectProof(
            "MISSING_PR", "accepted branch and content proven; only PR absent", proof.carrier_plan
        )
    # Canonical decision table. NOT_APPLIED is evidence of missing work, not
    # permission to replay an uncertain non-idempotent GitHub request.
    outcomes: dict[str, AcceptedPostEffectProof] = {
        "COMPLETE": AcceptedPostEffectProof("COMPLETE", "exact original effect observed"),
        "INCOMPLETE": AcceptedPostEffectProof("NOT_APPLIED", "original effect incomplete"),
        "UNKNOWN": AcceptedPostEffectProof(
            "INDETERMINATE", proof.reason or "GitHub proof unavailable"
        ),
        "CONTRADICTORY": AcceptedPostEffectProof(
            "UNSAFE", proof.reason or "original effect contradictory"
        ),
    }
    return outcomes[proof.disposition]


def _accepted_reconciliation_effect_projection(
    *,
    accepted_raw: str,
    projected_raw: str,
    source: WorkerRequest,
    change: str,
) -> tuple[str, int]:
    """Keep proven immutable originals ahead of fresh Application-owned formal work.

    The ordinary fresh planner may drop already-applied labels/updates. Its
    mutable list is not an immutable original Effect identity. This pure
    projection retains the original order; unexpected or reordered effects
    are never inferred to be a lawful successor.
    """

    original = parse_effect_batch(accepted_raw, source, authorized_change=change)
    projected = parse_effect_batch(projected_raw, source, authorized_change=change)
    if (
        original.typed_result is None
        or projected.typed_result is None
        or original.typed_result != projected.typed_result
    ):
        raise RuntimeError("accepted recovery semantic result has changed")
    originals = original.effects
    expected_index = 0
    suffix: list[StagedEffect] = []
    for candidate in projected.effects:
        if candidate in originals:
            # A fresh projection may skip satisfied originals, but must
            # retain each matching immutable ordinal in monotonic order.
            try:
                index = originals.index(candidate, expected_index)
            except ValueError as exc:
                raise RuntimeError("accepted recovery original Effect order has changed") from exc
            expected_index = index + 1
            if suffix:
                raise RuntimeError("accepted recovery Effect appears after a new suffix")
            continue
        payload = _effect_payload({"kind": candidate.kind, "payload_json": candidate.payload_json})
        body = None if payload is None else payload.get("body")
        if (
            candidate.kind != "issue-comment"
            or not isinstance(body, str)
            or _marker(body) not in _FORMAL_RESULT_MARKERS
            or suffix
        ):
            raise RuntimeError("accepted recovery has unqualified new Effect")
        suffix.append(candidate)
    if len(suffix) != 1:
        raise RuntimeError("accepted recovery formal consequence is not unique")
    # A semantic worker never owns a formal result. Its immutable Effects
    # are distinct from the single Application-derived consequence.
    if any(_accepted_formal_effect_body(effect) is not None for effect in originals):
        raise RuntimeError("accepted recovery includes a worker-owned formal result")

    decoded = json.loads(projected_raw)
    if not isinstance(decoded, dict):
        raise RuntimeError("accepted recovery projected result is not an object")
    decoded["requested_effects"] = [
        {"kind": effect.kind, "payload_json": effect.payload_json}
        for effect in (*originals, *suffix)
    ]
    return json.dumps(decoded, sort_keys=True, separators=(",", ":")), len(originals)


def _read_accepted_never_called_evidence(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    artifact: ApplicationRecoveryArtifact | None,
    failed_index: int,
    repository: str,
    token: str,
    default_branch: str | None = None,
) -> AcceptedNeverCalledEvidence:
    """Qualify historical facts; only the shared DAG decides NOT_APPLIED.

    Each predecessor is independently content-addressed and re-read. A
    run-local pre-call flag is never an accepted-intent-wide witness.
    This is a read adapter, not a policy, mutation guard, or retry permit.
    """

    def error(
        stage: str, detail: str, *, conflict: bool = False, intervention: bool = False
    ) -> TypedEvidenceError:
        return TypedEvidenceError(
            "CONFLICT" if conflict else "UNKNOWN",
            stage,
            detail,
            record.request_comment_id,
            None if artifact is None else artifact.artifact_id,
            intervention_required=intervention,
        )

    if artifact is None:
        return error("ARTIFACT", "qualified recovery artifact unavailable")
    if failed_index < 0:
        return error("FRONTIER", "invalid negative target index", conflict=True)
    try:
        original_raw = _accepted_worker_result_for_continuation(
            accepted_intent=record,
            source=source,
            repository=repository,
            token=token,
            request_comment_id=record.request_comment_id,
        )
    except (HTTPError, OSError):
        return error("SOURCE_GET", "original accepted source read unavailable")
    except (RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return error("SOURCE", "original accepted source unqualified")
    original = _qualified_accepted_original_effects(
        record=record,
        source=source,
        raw_worker_result=original_raw,
        repository=repository,
        token=token,
    )
    if isinstance(original, TypedEvidenceError):
        return original
    if (
        not original.effects
        and artifact is not None
        and (source.role, source.action, record.result_kind)
        == ("lead", "finalize-change", "archive-ready")
    ):
        failure = artifact.document.get("failure_evidence")
        attempted = (
            _verified_attempted_effect_checkpoint(failure, source=source)
            if isinstance(failure, Mapping)
            else None
        )
        if attempted and default_branch is not None:
            prefix = _accepted_archive_dispatch_prefix(
                attempted, record=record, source=source, default_branch=default_branch
            )
            if prefix is not None:
                original = replace(original, effects=(prefix,))
    if _accepted_frontier_obligation(len(original.effects), failed_index) is None:
        return error("SOURCE_IDENTITY", "immutable original result/frontier invalid", conflict=True)
    typed_original = cast(BoundedActionResult, original.typed_result)

    current = artifact
    seen: set[tuple[int, int, int]] = set()
    chain: list[tuple[int, int, int]] = []
    while True:
        identity = (current.run_id, current.run_attempt, current.artifact_id)
        document = current.document
        failure = document.get("failure_evidence")
        if identity in seen:
            return error("CHAIN", "repeated native attempt identity", conflict=True)
        if (
            current.request_comment_id != record.request_comment_id
            or document.get("issue_number") != record.issue_number
            or document.get("role") != record.role
            or document.get("action") != record.action
            or document.get("authorization_revision") != record.authorization_revision
            or not isinstance(failure, Mapping)
            or _accepted_recovery_boundary(failure) != "READ_ONLY"
        ):
            return error("CHAIN_IDENTITY", "accepted source/stage contradicts chain", conflict=True)
        seen.add(identity)
        chain.append(identity)
        attempted = _verified_attempted_effect_checkpoint(failure, source=source)
        index = failure.get("failed_effect_index")
        if attempted is None or type(index) is not int:
            return error("CHECKPOINT", "attempted Effect checkpoint invalid", conflict=True)
        if index > failed_index:
            return error(
                "ATTEMPTED",
                "a prior attempt crossed the claimed uncalled frontier",
                intervention=True,
            )
        if any(
            effect != original.effects[position]
            for position, effect in enumerate(attempted)
            if position < len(original.effects)
        ):
            return error("ORIGINAL_IDENTITY", "immutable original Effect mismatch", conflict=True)
        try:
            qualified_suffix = _qualified_accepted_derived_suffix_identity(
                attempted,
                original_count=len(original.effects),
                typed_original=typed_original,
                source=source,
                change=record.change,
                result_kind=record.result_kind,
                request_comment_id=record.request_comment_id,
                attempted_revision=failure.get("attempt_revision"),
            )
        except (RuntimeError, TypeError, ValueError):
            return error("FORMAL_IDENTITY", "Application-derived Effect mismatch", conflict=True)
        # An Application-owned control does not become a no-call witness
        # merely because its physical postcondition could be read elsewhere.
        if len(attempted) > len(original.effects) and qualified_suffix is None:
            return error("FORMAL_IDENTITY", "Application-derived Effect mismatch", conflict=True)
        if index == failed_index and not (
            failure.get("mutation_status") == "not-complete"
            and failure.get("unfinished_boundary")
            in {"effect-precondition", "effect-precondition-exception"}
            and failure.get("write_call_entered") is False
        ):
            return error(
                "CALL_ENTRY", "target Effect may already have been called", intervention=True
            )

        if current.recovery_attempt == 1:
            if (
                current.run_attempt != 1
                or document.get("predecessor") is not None
                or document.get("trigger_comment_id") != record.request_comment_id
                or document.get("prior_failure_evidence_sha256") != []
            ):
                return error("ROOT", "first native attempt identity invalid", conflict=True)
            from investment_strategy.issue_comment_bridge import _application_runs

            try:
                runs = _application_runs(
                    repository, token, record.request_comment_id, read=_github_json
                )
            except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
                return error("RUN_INVENTORY", "complete original run inventory unavailable")
            if not (
                runs is not None
                and len(runs) == 1
                and runs[0].get("id") == current.run_id
                and runs[0].get("run_attempt") == 1
            ):
                return error("RUN_INVENTORY", "other or incomplete native attempt history")
            return CompleteNeverCalledWitness(
                record.request_comment_id,
                failed_index,
                artifact.accepted_decision_sha256,
                tuple(chain),
            )

        predecessor = document.get("predecessor")
        previous_hashes = document.get("prior_failure_evidence_sha256")
        if not isinstance(predecessor, Mapping) or not isinstance(previous_hashes, list):
            return error("PREDECESSOR", "prior chain pointers are missing")
        try:
            previous = read_application_recovery_artifact(
                repository,
                token,
                run_id=cast(int, predecessor["run_id"]),
                run_attempt=cast(int, predecessor["run_attempt"]),
                job_id=cast(int, predecessor["job_id"]),
                request_comment_id=record.request_comment_id,
                accepted_decision_sha256=current.accepted_decision_sha256,
                strict_read=True,
            )
        except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            return error("PREDECESSOR_GET", "prior native Artifact unavailable")
        if previous is None:
            return error("PREDECESSOR_GET", "prior native Artifact missing")
        if (
            previous.recovery_attempt != current.recovery_attempt - 1
            or previous.artifact_id != predecessor.get("artifact_id")
            or previous.artifact_digest != predecessor.get("artifact_digest")
            or previous.failure_evidence_sha256 != predecessor.get("failure_evidence_sha256")
            or previous.recovery_episode_sha256 != current.recovery_episode_sha256
            or previous.accepted_decision_sha256 != current.accepted_decision_sha256
            or previous_hashes
            != [
                *cast(list[str], previous.document["prior_failure_evidence_sha256"]),
                previous.failure_evidence_sha256,
            ]
        ):
            return error("PREDECESSOR_IDENTITY", "prior hash/correlation mismatch", conflict=True)
        current = previous


def _observe_bound_continuation_trigger(
    *,
    repository: str,
    token: str,
    trigger: int,
    record: ApplicationDecisionRecord,
    episode_sha256: str,
    decision_sha256: str,
) -> tuple[ApplicationContinuationRequest, int] | AcceptedPostEffectProof:
    """Freshly bind one immutable prior trigger to its accepted Runtime shard."""
    comment = _as_mapping(_github_json(repository, token, f"issues/comments/{trigger}"))
    if comment is None:
        return AcceptedPostEffectProof("INDETERMINATE", "continuation trigger unavailable")
    created_at = comment.get("created_at")
    updated_at = comment.get("updated_at")
    if not isinstance(created_at, str) or not isinstance(updated_at, str):
        return AcceptedPostEffectProof("INDETERMINATE", "continuation trigger history unavailable")
    if created_at != updated_at:
        return AcceptedPostEffectProof("UNSAFE", "continuation trigger was edited")
    body = comment.get("body")
    continuation = parse_application_continuation_request(body) if isinstance(body, str) else None
    if (
        comment.get("id") != trigger
        or not _trusted_connector_comment(comment, repository.split("/", 1)[0])
        or continuation is None
        or continuation.recovery_episode_sha256 != episode_sha256
        or not _continuation_matches_accepted_decision(
            repository, continuation, record, decision_sha256
        )
    ):
        return AcceptedPostEffectProof("UNSAFE", "continuation trigger identity mismatch")
    issue_url = comment.get("issue_url")
    match = (
        re.fullmatch(
            rf"https://api.github.com/repos/{re.escape(repository)}/issues/([1-9][0-9]*)",
            issue_url,
        )
        if isinstance(issue_url, str)
        else None
    )
    if match is None:
        return AcceptedPostEffectProof("INDETERMINATE", "continuation shard identity unavailable")
    issue_number = int(match.group(1))
    shard = _as_mapping(_github_json(repository, token, f"issues/{issue_number}"))
    if shard is None:
        return AcceptedPostEffectProof("INDETERMINATE", "continuation shard unavailable")
    if shard.get("number") != issue_number or not is_runtime_checkin_issue(shard):
        return AcceptedPostEffectProof("UNSAFE", "continuation trigger is not on its runtime shard")
    return continuation, issue_number


def _observe_split_merge_formal_checkpoint(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    artifact: ApplicationRecoveryArtifact,
    attempted: tuple[StagedEffect, ...],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> AcceptedPostEffectProof:
    """Read the one CARRIER edge before a split merge's interrupted Formal Result."""
    failure = artifact.document.get("failure_evidence")
    expected_pointer = artifact.document.get("predecessor")
    trigger = _strict_positive_int(artifact.document.get("trigger_comment_id"))
    unavailable = AcceptedPostEffectProof("INDETERMINATE", "exact split merge readback unavailable")
    conflict = AcceptedPostEffectProof("UNSAFE", "split merge Formal Result lineage conflicts")
    if (
        artifact.recovery_attempt != 2
        or artifact.run_attempt != 1
        or trigger is None
        or trigger <= record.request_comment_id
        or not isinstance(expected_pointer, Mapping)
        or not isinstance(failure, Mapping)
        or failure.get("completed_effect_indexes") != list(range(len(attempted) - 1))
        or failure.get("write_call_entered") is not True
        or failure.get("unfinished_boundary") != "effect-postcondition"
    ):
        return conflict
    observed_trigger = _observe_bound_continuation_trigger(
        repository=repository,
        token=token,
        trigger=trigger,
        record=record,
        episode_sha256=artifact.recovery_episode_sha256,
        decision_sha256=artifact.accepted_decision_sha256,
    )
    if isinstance(observed_trigger, AcceptedPostEffectProof):
        return observed_trigger
    continuation, shard_number = observed_trigger
    if expected_pointer != {
        "run_id": continuation.predecessor_run_id,
        "run_attempt": continuation.predecessor_run_attempt,
        "job_id": continuation.predecessor_job_id,
        "artifact_id": continuation.predecessor_artifact_id,
        "artifact_digest": continuation.predecessor_artifact_digest,
        "failure_evidence_sha256": continuation.failure_evidence_sha256,
        "recovery_attempt": 1,
    } or artifact.document.get("prior_failure_evidence_sha256") != [
        continuation.failure_evidence_sha256
    ]:
        return conflict
    predecessor = _read_bound_continuation_predecessor(
        repository,
        token,
        continuation,
        record,
        artifact.accepted_decision_sha256,
        read=_github_json,
    )
    if predecessor is None:
        return unavailable
    if (
        not isinstance(predecessor, ApplicationRecoveryArtifact)
        or predecessor.recovery_attempt != 1
        or predecessor.run_id == artifact.run_id
        or predecessor.document.get("trigger_comment_id") != record.request_comment_id
    ):
        return conflict
    preceding_failure = predecessor.document.get("failure_evidence")
    if (
        not isinstance(preceding_failure, Mapping)
        or _accepted_recovery_boundary(preceding_failure) != "CARRIER"
    ):
        return conflict

    from investment_strategy.issue_comment_bridge import qualify_merge_carrier_continuation

    observed: list[SettledMergeCarrier] = []
    if (
        not qualify_merge_carrier_continuation(
            repository,
            token,
            record=record,
            recovery=predecessor,
            current_revision=current_revision,
            default_branch=default_branch,
            continuation_correlation=continuation.continuation_correlation,
            current_comment_id=trigger,
            runtime_comments=_paged_github_list(
                repository,
                token,
                f"issues/{shard_number}/comments?sort=created&direction=asc",
            ),
            read=_github_json,
            artifact_reader=None,
            on_refusal=None,
            on_complete=observed.append,
        )
        or len(observed) != 1
    ):
        return unavailable
    settled = observed[0]
    plan = settled.qualified.plan
    readback = _effect_payload(
        {"kind": attempted[0].kind, "payload_json": attempted[0].payload_json}
    )
    if readback != {
        "operation": "pull-request-merge",
        "issue_number": source.issue_number,
        "number": plan.target.get("pull_request_number"),
        "expected_head_sha": plan.requested.get("expected_head_sha"),
        "merge_method": "merge",
        "readback_only": True,
    }:
        return conflict
    if len(attempted) == 3:
        expected_pr = plan.expected.get("pull_request")
        expected_head = expected_pr.get("head") if isinstance(expected_pr, Mapping) else None
        branch = expected_head.get("ref") if isinstance(expected_head, Mapping) else None
        cleanup = _effect_payload(
            {"kind": attempted[1].kind, "payload_json": attempted[1].payload_json}
        )
        if (
            attempted[1].kind != GITHUB_MUTATION_KIND
            or not isinstance(branch, str)
            or cleanup
            != {
                "operation": "ref-delete",
                "issue_number": source.issue_number,
                "ref": f"refs/heads/{branch}",
                "expected_sha": plan.requested.get("expected_head_sha"),
            }
        ):
            return conflict
    try:
        formal_identity = _attempted_formal_identity(
            attempted,
            source=source,
            change=record.change,
            result_kind=record.result_kind,
            request_comment_id=record.request_comment_id,
        )
    except (RuntimeError, TypeError, ValueError):
        return conflict
    if (
        formal_identity is None
        or formal_identity[0] != attempted[-1]
        or formal_identity[1] != failure.get("attempt_revision")
        or _field(formal_identity[2], "Revision") != settled.merge_commit_sha
    ):
        return conflict
    adapter = GitHubEffectAdapter(
        repository,
        token,
        source,
        authorized_change=record.change,
        current_revision=current_revision,
        expected_result_kind=record.result_kind,
        request_comment_id=record.request_comment_id,
        authorization_revision=record.authorization_revision,
        allow_pending_continuation=True,
        accepted_intent=True,
        pending_application_correlation=_field(formal_identity[2], "Application-Correlation"),
    )
    adapter.bind_settled_merge(settled)
    proven = _observe_accepted_effect_prefix(attempted, adapter, source=source)
    if isinstance(proven, RecoveryProofResult):
        return AcceptedPostEffectProof(
            "UNSAFE" if proven.disposition == "CONFLICT" else "INDETERMINATE",
            "interrupted split merge Formal Result is not proven present",
            pending_frontier_proof=proven,
        )
    # The sequential Application exited in CARRIER, then failed at Formal.
    # This exact pair never entered the successor; it says nothing about
    # replay permission for the merge, cleanup, or the attempted Formal.
    history = CompleteNeverCalledWitness(
        record.request_comment_id,
        len(attempted),
        artifact.accepted_decision_sha256,
        tuple((row.run_id, row.run_attempt, row.artifact_id) for row in (artifact, predecessor)),
    )
    frontier = evaluate_recovery_evidence(
        RecoveryEvidenceNode(
            "SUCCESSOR",
            None,
            final_postcondition=False,
            never_called_evidence=history,
            depends_on=proven,
        )
    )
    if frontier.disposition != "NOT_APPLIED":
        return conflict
    return AcceptedPostEffectProof(
        "COMPLETE",
        "exact split merge and original Formal Result observed",
        pending_frontier_proof=replace(frontier, frontier_index=len(attempted)),
        settled_merge=settled,
    )


def classify_accepted_read_only_effects(
    *,
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
    recovery_evidence: Mapping[str, object],
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    recovery_artifact: ApplicationRecoveryArtifact | None = None,
) -> AcceptedPostEffectProof:
    """Classify accepted read-only evidence at the existing proof owner.

    A missing history read may be observed later. A contradictory immutable
    Effect identity is not an observation delay and must not be requeued as
    one. Neither outcome licenses a GitHub write or a synthetic Action.
    """

    source_error = _accepted_original_source_identity_error(record, source)
    if source_error is not None:
        return AcceptedPostEffectProof("UNSAFE", source_error.detail)
    boundary = _accepted_recovery_boundary(recovery_evidence)
    if boundary not in {"READ_ONLY", "POST_EFFECT_RESULT"}:
        return AcceptedPostEffectProof("UNSAFE", "read-only failure boundary is invalid")
    if _SHA.fullmatch(current_revision) is None or not default_branch:
        return AcceptedPostEffectProof("INDETERMINATE", "fresh revision evidence unavailable")
    try:
        if boundary == "POST_EFFECT_RESULT":
            return _observe_accepted_post_effect_result(
                record=record,
                source=source,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
            )
        if "attempted_effects" not in recovery_evidence:
            return AcceptedPostEffectProof(
                "INDETERMINATE", "immutable attempted Effect checkpoint unavailable"
            )
        attempted = _verified_attempted_effect_checkpoint(recovery_evidence, source=source)
        attempted_revision = recovery_evidence.get("attempt_revision")
        if (
            attempted is None
            or not isinstance(attempted_revision, str)
            or _SHA.fullmatch(attempted_revision) is None
        ):
            return AcceptedPostEffectProof(
                "UNSAFE", "immutable attempted Effect identity contradicts checkpoint"
            )
        if recovery_artifact is None:
            return AcceptedPostEffectProof(
                "INDETERMINATE", "qualified recovery artifact unavailable"
            )
        if recovery_artifact.document.get("failure_evidence") != recovery_evidence:
            return AcceptedPostEffectProof(
                "UNSAFE", "recovery artifact and attempted Effect checkpoint disagree"
            )
        index = recovery_evidence.get("failed_effect_index")
        if type(index) is not int:
            return AcceptedPostEffectProof("UNSAFE", "read-only Effect index is invalid")
        non_entry = recovery_evidence.get("write_call_entered") is False
        original = _qualified_accepted_original_effects(
            record=record,
            source=source,
            raw_worker_result=record.raw_worker_result,
            repository=repository,
            token=token,
        )
        if isinstance(original, TypedEvidenceError):
            return AcceptedPostEffectProof.from_evidence_error(original)
        if (
            (source.role, record.result_kind) == ("executor", "merged")
            and source.action in {"merge-implementation-pr", "merge-archive-pr"}
            and not original.effects
            and 2 <= len(attempted) <= 3
            and attempted[0].kind == GITHUB_MUTATION_KIND
            and attempted[-1].kind == "issue-comment"
            and not attempted[-1].derived
        ):
            return _observe_split_merge_formal_checkpoint(
                record=record,
                source=source,
                artifact=recovery_artifact,
                attempted=attempted,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
            )
        dispatch_prefix = None
        if not original.effects:
            dispatch_prefix = _accepted_archive_dispatch_prefix(
                attempted, record=record, source=source, default_branch=default_branch
            )
            if dispatch_prefix is not None:
                original = replace(original, effects=(dispatch_prefix,))
        # The qualified EffectBatch already excludes an absent typed result.
        typed_original = cast(BoundedActionResult, original.typed_result)
        # Positive postconditions cannot rehabilitate an immutable Effect
        # identity mismatch; physical zero was already source-qualified.
        prefix_length = min(len(original.effects), len(attempted))
        if attempted[:prefix_length] != original.effects[:prefix_length]:
            conflict = RecoveryEvidenceNode(
                "ORIGINAL_EFFECT", attempted[0], final_postcondition=None, source_conflict=True
            )
            return AcceptedPostEffectProof(
                "UNSAFE",
                "immutable accepted original Effect prefix contradicts checkpoint",
                original_effect_proof=evaluate_recovery_evidence(conflict),
            )
        try:
            formal_identity = _qualified_accepted_derived_suffix_identity(
                attempted,
                original_count=len(original.effects),
                typed_original=typed_original,
                source=source,
                change=record.change,
                result_kind=record.result_kind,
                request_comment_id=record.request_comment_id,
                attempted_revision=attempted_revision,
            )
        except (RuntimeError, TypeError, ValueError):
            return AcceptedPostEffectProof(
                "UNSAFE", "immutable accepted Formal/Successor Effect identity invalid"
            )
        adapter = GitHubEffectAdapter(
            repository,
            token,
            source,
            authorized_change=record.change,
            current_revision=current_revision,
            expected_result_kind=record.result_kind,
            request_comment_id=record.request_comment_id,
            authorization_revision=record.authorization_revision,
            allow_pending_continuation=True,
            accepted_intent=True,
            physical_marker_save=record.result_kind == "more-implementation-required"
            and _implementation_development_save(original)
            and not _implementation_development_save(original, include_task_markers=False),
            pending_application_correlation=formal_application_correlation(
                source,
                change=record.change,
                result_kind=record.result_kind,
                current_revision=attempted_revision,
                request_comment_id=record.request_comment_id,
            ),
        )
        # One proof table: a positively SATISFIED Effect does not have to
        # prove it was never called. Only an absent, invocation-local
        # never-called Effect requires the full historical NOT_APPLIED proof.
        proven_prefix = _observe_accepted_effect_prefix(attempted[:-1], adapter, source=source)
        if isinstance(proven_prefix, RecoveryProofResult):
            return AcceptedPostEffectProof(
                "UNSAFE" if proven_prefix.disposition == "CONFLICT" else "INDETERMINATE",
                "accepted historical prefix is not yet satisfied",
                original_effect_proof=(
                    proven_prefix
                    if proven_prefix.remaining_obligation == "ORIGINAL_EFFECT"
                    else None
                ),
                pending_frontier_proof=(
                    proven_prefix
                    if proven_prefix.remaining_obligation != "ORIGINAL_EFFECT"
                    else None
                ),
            )
        # A never-called derived Effect is not independently observed here:
        # its final state has a canonical consequence owner below. This
        # preserves the producer's no-write checkpoint observation boundary.
        attempted_fact = (
            RecoveryEvidenceNode(
                _recovery_obligation(attempted[-1], source),
                attempted[-1],
                final_postcondition=False,
                depends_on=tuple(proven_prefix),
            )
            if non_entry and attempted[-1].derived
            else replace(
                _observe_accepted_effect_fact(attempted[-1], adapter, source=source),
                depends_on=tuple(proven_prefix),
                write_call_entered=(
                    True if recovery_evidence.get("write_call_entered") is True else None
                ),
            )
        )
        attempted_proof = replace(evaluate_recovery_evidence(attempted_fact), frontier_index=index)
        historical_frontier = index + 1 if attempted_proof.disposition == "SATISFIED" else index
        # Original Effect proof is separate from *authorization of the next*
        # formal/result/successor write. Bind its leaf to the immutable
        # accepted source before attributing a positive postcondition.
        # This uses the already-accepted source, not optional historic Runs.
        original_effect_proof: RecoveryProofResult | None = None
        # The checked full-overlap prefix already proves this identity;
        # the exact checkpoint has len(attempted) == index + 1.
        if 0 <= index < len(original.effects):
            original_effect_proof = attempted_proof
        if attempted_proof.disposition == "CONFLICT" or (
            attempted_proof.disposition != "SATISFIED" and not non_entry
        ):
            return AcceptedPostEffectProof(
                "UNSAFE" if attempted_proof.disposition == "CONFLICT" else "INDETERMINATE",
                "attempted accepted Effect conflicts with the current source"
                if attempted_proof.disposition == "CONFLICT"
                else "attempted accepted Effect is not yet proven complete",
                original_effect_proof=original_effect_proof,
                pending_frontier_proof=(
                    attempted_proof if index >= len(original.effects) else None
                ),
            )
        if dispatch_prefix is not None:
            archive_state, _, _ = _fresh_archive_state(
                repository,
                token,
                issue_number=source.issue_number,
                change=record.change,
                current_revision=current_revision,
                default_branch=default_branch,
            )
            if archive_state not in {"ready", "missing-pr"}:
                return AcceptedPostEffectProof(
                    "INDETERMINATE",
                    "accepted Archive consequence not yet source-qualified",
                    original_effect_proof=original_effect_proof,
                )
        # R9: an unentered successor is independently re-observed only
        # when its exact Formal/Successor identity can qualify. No second DAG
        # evaluation is needed for a negative observation.
        observed_derived = (
            _observe_accepted_effect_fact(attempted[-1], adapter, source=source)
            if formal_identity is not None
            and attempted[-1].derived
            and non_entry
            and bool(original.effects)
            else None
        )
        qualified_derived = bool(
            observed_derived is not None
            and observed_derived.final_postcondition is True
            and evaluate_recovery_evidence(
                replace(observed_derived, depends_on=tuple(proven_prefix))
            ).disposition
            == "SATISFIED"
        )
        # A durable Formal Result alone does not prove final routing.
        if (
            formal_identity is not None
            and attempted[-1].derived
            # One qualified suffix owner has already proved the immutable
            # Formal/Successor identity, ordinal and historical revision.
            and (bool(original.effects) or not non_entry)
            and (attempted_proof.disposition == "SATISFIED" or qualified_derived)
            and consequence_postconditions_complete(
                record.raw_worker_result,
                source=source,
                repository=repository,
                token=token,
                current_revision=current_revision,
                authorized_change=record.change,
                request_comment_id=record.request_comment_id,
                accepted_intent=True,
                allow_accepted_successor=True,
                observed_application_correlation=formal_application_correlation(
                    source,
                    change=record.change,
                    result_kind=record.result_kind,
                    current_revision=formal_identity[1],
                    request_comment_id=record.request_comment_id,
                ),
                formal_result_observed=True,
            )
        ):
            return AcceptedPostEffectProof(
                "COMPLETE", "exact accepted formal and successor already observed"
            )
        # The accepted frontier and the source reader share one ordinal owner;
        # there is no not-called Effect after the unique derived successor.
        frontier_obligation = _accepted_frontier_obligation(
            len(original.effects), historical_frontier
        )
        if frontier_obligation is None:
            return AcceptedPostEffectProof(
                "INDETERMINATE",
                "accepted successor observed but final consequence not yet proven",
                original_effect_proof=original_effect_proof,
            )
        history = _read_accepted_never_called_evidence(
            record=record,
            source=source,
            artifact=recovery_artifact,
            failed_index=historical_frontier,
            repository=repository,
            token=token,
            default_branch=default_branch,
        )
        # Evidence Result is a leaf fact, never a caller-side Boolean decision.
        # No physical Effect object is invented for the future formal/successor
        # frontier; only the existing Application may reauthorize consequences.
        historical_proof = evaluate_recovery_evidence(
            RecoveryEvidenceNode(
                frontier_obligation,
                None,
                final_postcondition=False,
                never_called_evidence=history,
                depends_on=(
                    (*proven_prefix, attempted_fact)
                    if attempted_proof.disposition == "SATISFIED"
                    else tuple(proven_prefix)
                ),
            )
        )
        historical_proof = replace(historical_proof, frontier_index=historical_frontier)
        if historical_proof.disposition != "NOT_APPLIED":
            return AcceptedPostEffectProof(
                "UNSAFE" if historical_proof.disposition == "CONFLICT" else "INDETERMINATE",
                (
                    "accepted historical write frontier contradicts source"
                    if historical_proof.disposition == "CONFLICT"
                    else "accepted historical write frontier is not proven"
                ),
                original_effect_proof=original_effect_proof,
                pending_frontier_proof=historical_proof,
            )
        return AcceptedPostEffectProof(
            "COMPLETE",
            "accepted historical Effect satisfied"
            if attempted_proof.disposition == "SATISFIED"
            else "accepted unattempted suffix qualified",
            original_effect_proof=original_effect_proof,
            # Zero-Original first Formal is the no-effect witness. For
            # OpenSpec Review, also expose its second slot's no-call proof to
            # consumers: the verified Formal prefix is durable and the label
            # mutation wasn't entered. That is not a no-effect or routing grant.
            pending_frontier_proof=(
                historical_proof
                if not original.effects
                and (
                    historical_frontier == 0
                    or (
                        historical_frontier == 1
                        and (source.role, source.action) == ("reviewer", "review-openspec")
                    )
                )
                else None
            ),
        )
    except OSError:
        # Only an expected transport/read failure is re-observable. Invalid
        # proof data has explicit UNSAFE returns above; unexpected program
        # errors belong to the existing outer execution-exception capture.
        return AcceptedPostEffectProof("INDETERMINATE", "accepted GitHub observation unavailable")


def classify_post_effect_result_recovery(
    *,
    record: ApplicationDecisionRecord,
    artifact: ApplicationRecoveryArtifact,
    repository: str,
    token: str,
) -> AcceptedPostEffectProof:
    """Preserve the canonical proof taxonomy through the dispatch boundary.

    The artifact's signed `continuation_eligible=false` remains immutable.
    Each consumer must fresh-observe the original accepted effect, and the
    Application must independently prove it again before any formal write.
    """

    failure = artifact.document.get("failure_evidence")
    if not isinstance(failure, Mapping):
        return AcceptedPostEffectProof("UNSAFE", "recovery boundary is not structured")
    # Exact correlation is one named-field contract, not eight independently
    # maintained Boolean gates. Both sides must agree on the same immutable
    # source identity; no observation failure can be promoted to permission.
    observed = {
        "boundary": _accepted_recovery_boundary(failure),
        "continuation_eligible": artifact.continuation_eligible,
        "request_comment_id": artifact.request_comment_id,
        "issue_number": artifact.document.get("issue_number"),
        "role": artifact.document.get("role"),
        "action": artifact.document.get("action"),
        "authorization_revision": artifact.document.get("authorization_revision"),
        "decision": record.disposition,
    }
    required = {
        "boundary": "POST_EFFECT_RESULT",
        "continuation_eligible": False,
        "request_comment_id": record.request_comment_id,
        "issue_number": record.issue_number,
        "role": record.role,
        "action": record.action,
        "authorization_revision": record.authorization_revision,
        "decision": "ACCEPTED",
    }
    if observed != required:
        return AcceptedPostEffectProof("UNSAFE", "invalid immutable recovery correlation")
    return _fresh_accepted_activation_proof(record, repository=repository, token=token)


# One audited historical executable closure pinned by content. It covers
# the Actions definition/scripts, the complete imported Python package and
# the project's executable dependencies. This is not a commit/run/Issue
# allowlist: a historical revision must share these exact producer objects.
_INITIAL_TEST_SAVE_PRODUCER = {
    ".github": "0ba106eee8ceeabb5b517cef5feac9ffd6367306",
    "src": "c88b736b16de933114b2a461e8b6ead7d9ad4097",
    "pyproject.toml": "91efd3ad0a481068590b58603d677b4dae723699",
    "uv.lock": "006b0d07febb28a51fa5e5d63a4673ae9148ebdf",
}
# Explicit release-bound workflow definitions of this historical exception.
# The second is the same checkout/serialization/Carrier owner with only the
# bounded R9 finalize-change repair ingress added. The historical producer
# closure above is unchanged. Do not infer safety for arbitrary workflow
# changes from current-main identity; retire these pins with the exception.
_INITIAL_TEST_SAVE_WORKFLOW = "e5c49079c1ba21fa0cc39df1b3a82176dabe7bfb"
_INITIAL_TEST_SAVE_R9_WORKFLOW = "fc5394004b993471859fb2b4affdbfd7941b58c0"


def _initial_test_save_workflow_qualified(blob: str | None) -> bool:
    """Both audited definitions preserve the native Test First write boundary."""
    return blob in (_INITIAL_TEST_SAVE_WORKFLOW, _INITIAL_TEST_SAVE_R9_WORKFLOW)


_HISTORICAL_TEST_SAVE_MODULE = (
    "/src/investment_strategy/scheduled_agent_application_materialization.py"
)


def _initial_test_save_producer(
    artifact: ApplicationExceptionArtifact,
    revision: str,
    *,
    repository: str,
    token: str,
) -> bool:
    """Bind the native traceback location, not its exception-message prose."""
    traceback_text = artifact.document.get("raw_traceback")
    if (
        not isinstance(traceback_text, str)
        or artifact.document.get("exception_type") != "RuntimeError"
    ):
        return False
    lines = traceback_text.splitlines()
    if len(lines) < 4 or lines[0] != "Traceback (most recent call last):":
        return False
    # Standard single-exception stack only. The final exception prose may
    # contain arbitrary data; looking for frames beyond its header would let
    # message text masquerade as an interpreter-recorded source location.
    if not lines[-1].startswith("RuntimeError:"):
        return False
    frame_pattern = re.compile(r'  File "([^"\n]+)", line ([0-9]+), in (\w+)')
    frames = []
    for line in lines[1:-1]:
        frame = frame_pattern.fullmatch(line)
        if frame is not None:
            frames.append(frame.groups())
        elif not line.startswith("    "):
            return False
    if len(frames) < 2 or any(
        not path.endswith(_HISTORICAL_TEST_SAVE_MODULE) or (line, function) != location
        for (path, line, function), location in zip(
            frames[-2:],
            (("1526", "_materialize_implementation_target"), ("1168", "_reconciliation_overlay")),
            strict=True,
        )
    ):
        return False
    commit = _as_mapping(_github_json(repository, token, f"git/commits/{revision}"))
    tree_identity = None if commit is None else _as_mapping(commit.get("tree"))
    tree_sha = None if tree_identity is None else tree_identity.get("sha")
    if (
        commit is None
        or commit.get("sha") != revision
        or not isinstance(tree_sha, str)
        or _SHA.fullmatch(tree_sha) is None
    ):
        return False
    tree = _as_mapping(_github_json(repository, token, f"git/trees/{tree_sha}"))
    entries = None if tree is None else tree.get("tree")
    if (
        tree is None
        or tree.get("sha") != tree_sha
        or tree.get("truncated") is not False
        or not isinstance(entries, list)
    ):
        return False
    producer = {}
    for item in entries:
        if not isinstance(item, Mapping) or not isinstance(path := item.get("path"), str):
            return False
        if path not in _INITIAL_TEST_SAVE_PRODUCER:
            continue
        kind = "tree" if path in {".github", "src"} else "blob"
        mode = "040000" if kind == "tree" else "100644"
        if path in producer or item.get("type") != kind or item.get("mode") != mode:
            return False
        producer[path] = item.get("sha")
    return producer == _INITIAL_TEST_SAVE_PRODUCER


def _initial_test_save_receipt(
    record: ApplicationDecisionRecord,
    artifact: ApplicationExceptionArtifact,
    *,
    repository: str,
    token: str,
    start: datetime,
    finish: datetime,
    current_comment_id: int | None,
    application_runs: Sequence[Mapping[str, object]],
    history_not_after: datetime | None,
) -> bool:
    """Identify the one recorded write and rule out competing or consumed authority."""
    from investment_strategy.issue_comment_bridge import (
        _APPLICATION_WORKFLOW,
        _quality_content_blob,
        _quality_time,
        parse_application_run_name,
    )

    comments = _paged_github_list(
        repository,
        token,
        f"issues/{record.issue_number}/comments?sort=created&direction=asc",
    )
    decisions: list[tuple[Mapping[str, object], ApplicationDecisionRecord]] = []
    for comment in comments:
        body = comment.get("body")
        parsed = parse_application_decision(body) if is_github_actions_comment(comment) else None
        if parsed is not None and parsed.change == record.change:
            decisions.append((comment, parsed))
    matches = [comment for comment, parsed in decisions if parsed == record]
    if len(matches) != 1:
        return False
    receipt = matches[0]
    identity = _strict_positive_int(receipt.get("id"))
    stamp = receipt.get("created_at")
    accepted_at = _quality_time(stamp)
    body = receipt.get("body")
    if (
        identity is None
        or not isinstance(stamp, str)
        or accepted_at is None
        or not start <= accepted_at <= finish
        or receipt.get("updated_at") != stamp
        or not isinstance(body, str)
        or hashlib.sha256(body.encode()).hexdigest() != artifact.accepted_decision_sha256
        or any(
            item != receipt
            and (
                (created := _quality_time(item.get("created_at"))) is None
                or (
                    created >= accepted_at
                    and (history_not_after is None or created <= history_not_after)
                )
            )
            for item, _parsed in decisions
        )
    ):
        return False
    fresh = _as_mapping(_github_json(repository, token, f"issues/comments/{identity}"))
    if (
        fresh is None
        or not is_github_actions_comment(fresh)
        or not _matches_required_fields(
            fresh, {"id": identity, "body": body, "created_at": stamp, "updated_at": stamp}
        )
    ):
        return False

    query = urlencode({"sort": "created", "direction": "asc", "since": stamp})
    own_copies = 0
    transport = _paged_github_list(repository, token, f"issues/comments?{query}")
    for comment in transport:
        text = comment.get("body")
        if not isinstance(text, str):
            continue
        parsed_transport = parse_application_continuation_request(text)
        created = _quality_time(comment.get("created_at"))
        if created is not None and history_not_after is not None and created > history_not_after:
            continue
        if (
            comment.get("id") != record.request_comment_id
            and created is not None
            and created >= accepted_at
            and _trusted_connector_comment(comment, repository.split("/", 1)[0])
        ):
            worker_raw = None
            if text.startswith("WORKER_RESULT\n"):
                worker_raw = text.split("\n", 1)[1]
            elif text.startswith(APPLICATION_REQUEST_MARKER):
                envelope = parse_application_request(text)
                worker_raw = None if envelope is None else envelope.raw_worker_result
            if worker_raw is not None and _claimed_source(worker_raw) == WorkerRequest(
                record.issue_number, record.role, record.action
            ):
                worker = json.loads(worker_raw)
                if isinstance(worker, Mapping) and worker.get("change") == record.change:
                    return False
        if parsed_transport is None and text.startswith(APPLICATION_CONTINUATION_MARKER):
            identity_fields = {
                f"{ORIGINAL_REQUEST_COMMENT_PREFIX}{record.request_comment_id}",
                f"{ACCEPTED_DECISION_SHA256_PREFIX}{artifact.accepted_decision_sha256}",
                f"{RECOVERY_EPISODE_SHA256_PREFIX}{artifact.recovery_episode_sha256}",
            }
            if identity_fields.intersection(text.splitlines()):
                return False
        if parsed_transport is None or not (
            parsed_transport.original_request_comment_id == record.request_comment_id
            or parsed_transport.recovery_episode_sha256 == artifact.recovery_episode_sha256
        ):
            continue
        if (
            current_comment_id is None
            or comment.get("id") != current_comment_id
            or not _trusted_connector_comment(comment, repository.split("/", 1)[0])
            or _quality_time(comment.get("created_at")) is None
            or comment.get("created_at") != comment.get("updated_at")
            or not _continuation_matches_accepted_decision(
                repository, parsed_transport, record, artifact.accepted_decision_sha256
            )
            or (
                parsed_transport.predecessor_run_id,
                parsed_transport.predecessor_run_attempt,
                parsed_transport.predecessor_job_id,
                parsed_transport.predecessor_artifact_id,
                parsed_transport.predecessor_artifact_digest,
                parsed_transport.failure_evidence_sha256,
                parsed_transport.recovery_episode_sha256,
            )
            != (
                artifact.run_id,
                artifact.run_attempt,
                artifact.job_id,
                artifact.artifact_id,
                artifact.artifact_digest,
                artifact.failure_evidence_sha256,
                artifact.recovery_episode_sha256,
            )
        ):
            return False
        own_copies += 1
    if own_copies != (0 if current_comment_id is None else 1):
        return False

    # Comment scans alone cannot exclude a persisted native run whose
    # continuation trigger was edited or deleted after issuing a CarrierPlan.
    by_comment = {item.get("id"): item for item in transport if type(item.get("id")) is int}
    for run in application_runs:
        trigger_at = _quality_time(run.get("created_at"))
        if trigger_at is None:
            return False
        if (
            trigger_at < accepted_at
            or run.get("id") == artifact.run_id
            or (history_not_after is not None and trigger_at > history_not_after)
        ):
            continue
        title = run.get("display_title")
        trigger = parse_application_run_name(title) if isinstance(title, str) else None
        if trigger is None:
            return False
        if trigger == current_comment_id:
            continue  # validated exactly above; the actuator also qualifies its live A1
        origin = by_comment.get(trigger)
        if origin is None:
            origin = _as_mapping(_github_json(repository, token, f"issues/comments/{trigger}"))
        if (
            origin is None
            or origin.get("id") != trigger
            or not isinstance(origin.get("body"), str)
            or _quality_time(origin.get("created_at")) is None
            or origin.get("updated_at") != origin.get("created_at")
        ):
            run_id = _strict_positive_int(run.get("id"))
            definition = run.get("head_sha")
            workflow = f".github/workflows/{_APPLICATION_WORKFLOW}"
            if (
                run.get("status") != "completed"
                or run.get("run_attempt") != 1
                or run_id is None
                or run.get("path") != workflow
                or run.get("event") != "issue_comment"
                or not isinstance(definition, str)
                or _SHA.fullmatch(definition) is None
                or not _initial_test_save_workflow_qualified(
                    _quality_content_blob(
                        repository, token, definition, workflow, read=_github_json
                    )
                )
            ):
                # A skipped latest rerun cannot exclude a writer in its
                # unobserved A1. Do not infer a closed chain from that attempt.
                return False
            jobs = github_complete_run_jobs(
                repository, token, run_id=run_id, run_attempt=1, read=_github_json
            )
            apply_job = None if jobs is None else jobs.single_apply
            if (
                apply_job is None
                or apply_job.status != "completed"
                or apply_job.conclusion != "skipped"
            ):
                return False
    return True


def _initial_test_save_attempt(
    record: ApplicationDecisionRecord,
    artifact: ApplicationExceptionArtifact,
    *,
    repository: str,
    token: str,
    default_branch: str,
    current_revision: str,
    current_comment_id: int | None,
    history_not_after: datetime | None = None,
) -> bool:
    """Prove complete native identity of the preconstruction exception."""
    from investment_strategy.issue_comment_bridge import (
        _APPLICATION_WORKFLOW,
        _complete_workflow_runs,
        _quality_time,
        render_application_run_name,
    )

    revision = record.authorization_revision
    document = artifact.document
    if (
        artifact.run_attempt != 1
        or current_revision == revision
        or not _matches_required_fields(
            document,
            {
                "trigger_comment_id": record.request_comment_id,
                "revision": revision,
                "attempted_operation": "application-effect-and-postcondition",
                "mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION",
                "write_calls": 1,
                "write_responses": 1,
                "git_write_calls": 0,
            },
        )
    ):
        return False
    title = render_application_run_name(record.request_comment_id)
    inventory = _complete_workflow_runs(
        repository, token, _APPLICATION_WORKFLOW, read=_github_json, require_count=True
    )
    if inventory is None:
        return False
    roots = [item for item in inventory if item.get("display_title") == title]
    if len(roots) != 1:
        return False
    run = roots[0]
    identity: dict[str, object] = {
        "id": artifact.run_id,
        "run_attempt": 1,
        "event": "issue_comment",
        "head_branch": default_branch,
        "head_sha": revision,
        "display_title": title,
        "path": f".github/workflows/{_APPLICATION_WORKFLOW}",
        "status": "completed",
        "conclusion": "failure",
    }
    for item in (
        run,
        _as_mapping(_github_json(repository, token, f"actions/runs/{artifact.run_id}/attempts/1")),
    ):
        if item is None or not _matches_required_fields(item, identity):
            return False
        for key in ("repository", "head_repository"):
            repo = _as_mapping(item.get(key))
            if repo is None or repo.get("full_name") != repository:
                return False
    exact = read_application_exception_artifact(
        repository,
        token,
        run_id=artifact.run_id,
        run_attempt=1,
        job_id=artifact.job_id,
        record=record,
        accepted_decision_sha256=artifact.accepted_decision_sha256,
    )
    if exact != artifact:
        return False
    jobs = github_complete_job_inventory(
        repository, token, run_id=artifact.run_id, run_attempt=1, read=_github_json
    )
    job = next((item for item in jobs or () if item.get("id") == artifact.job_id), None)
    if job is None:
        return False
    steps = job.get("steps")
    if not isinstance(steps, list):
        return False
    observed_steps = {
        name: step.get("conclusion")
        for step in steps
        if isinstance(step, Mapping) and isinstance(name := step.get("name"), str)
    }
    if not _matches_required_fields(
        observed_steps,
        {
            **_EXCEPTION_APPLY_STEP_CONTRACT,
            "Check out authoritative default branch": "success",
            "Record exact checked-out default-branch revision": "success",
        },
    ):
        return False
    started = _quality_time(job.get("started_at"))
    ended = _quality_time(job.get("completed_at"))
    if (
        started is None
        or ended is None
        or (history_not_after is not None and history_not_after <= ended)
        or not _initial_test_save_receipt(
            record,
            artifact,
            repository=repository,
            token=token,
            start=started,
            finish=ended,
            current_comment_id=current_comment_id,
            application_runs=inventory,
            history_not_after=history_not_after,
        )
    ):
        return False
    return _initial_test_save_producer(artifact, revision, repository=repository, token=token)


def _initial_test_save_native_invocation(
    repository: str,
    token: str,
    *,
    comment_id: int,
    default_branch: str,
    revision: str,
) -> bool:
    """Check that the allowed ingress copy owns one live first native invocation."""
    from investment_strategy.issue_comment_bridge import (
        _APPLICATION_WORKFLOW,
        _complete_workflow_runs,
        _quality_content_blob,
        render_application_run_name,
    )

    raw_run = os.environ.get("GITHUB_RUN_ID", "")
    if not raw_run.isascii() or not raw_run.isdecimal():
        return False
    run_id = _strict_positive_int(int(raw_run))
    if run_id is None:
        return False
    title = render_application_run_name(comment_id)
    runs = _complete_workflow_runs(
        repository, token, _APPLICATION_WORKFLOW, read=_github_json, require_count=True
    )
    copies = [] if runs is None else [item for item in runs if item.get("display_title") == title]
    if len(copies) != 1:
        return False
    workflow = f".github/workflows/{_APPLICATION_WORKFLOW}"
    expected: dict[str, object] = {
        "id": run_id,
        "run_attempt": 1,
        "event": "issue_comment",
        "head_branch": default_branch,
        "head_sha": revision,
        "path": workflow,
        "status": "in_progress",
        "display_title": title,
    }
    direct = _as_mapping(_github_json(repository, token, f"actions/runs/{run_id}"))
    if direct is None:
        return False
    for item in (copies[0], direct):
        if not _matches_required_fields(item, expected):
            return False
        for key in ("repository", "head_repository"):
            origin = _as_mapping(item.get(key))
            if origin is None or origin.get("full_name") != repository:
                return False
    # An unrelated workflow revision cannot turn the invocation into a new
    # writer. The checkout, global serialized apply, and Carrier handoff stay.
    return _initial_test_save_workflow_qualified(
        _quality_content_blob(repository, token, revision, workflow, read=_github_json)
    )


def _prove_interrupted_initial_test_save(
    record: ApplicationDecisionRecord,
    artifact: ApplicationExceptionArtifact,
    observed: AcceptedPostEffectProof,
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
    current_comment_id: int | None,
) -> AcceptedPostEffectProof | None:
    from investment_strategy.issue_comment_bridge import qualify_development_dispatch_source

    proof = observed.original_effect_proof
    fact = None if proof is None else proof.witness
    if (
        proof is None
        or proof.frontier_index != 0
        or not isinstance(fact, RecoveryEvidenceNode)
        or fact.obligation != "ORIGINAL_EFFECT"
        or fact.effect is None
        or fact.final_postcondition is not False
        or fact.materialization_observation is None
        or fact.materialization_observation.disposition != "INCOMPLETE"
        or fact.materialization_observation.carrier_plan is not None
        or fact.materialization_observation.application_request is None
    ):
        return None
    source = WorkerRequest(record.issue_number, record.role, record.action)
    intent = json.loads(record.raw_worker_result)
    receipt = intent.get("_native_development_dispatch") if isinstance(intent, Mapping) else None
    if not isinstance(receipt, Mapping):
        return None
    accepted = parse_effect_batch(record.raw_worker_result, source, authorized_change=record.change)
    if accepted.effects != (fact.effect,) or not _implementation_development_save(
        accepted, include_task_markers=False
    ):
        return None
    request = fact.materialization_observation.application_request
    try:
        if not _initial_test_save_attempt(
            record,
            artifact,
            repository=repository,
            token=token,
            default_branch=default_branch,
            current_revision=current_revision,
            current_comment_id=current_comment_id,
        ):
            return None
        original = _read_accepted_original_request(
            record=record, source=source, repository=repository, token=token
        )
        if (
            original is None
            or parse_effect_batch(
                original.raw_worker_result, source, authorized_change=record.change
            ).effects
            != accepted.effects
        ):
            return None
        if (
            qualify_development_dispatch_source(
                repository,
                token,
                source=source,
                request_comment_id=record.request_comment_id,
                current_revision=record.authorization_revision,
                default_branch=default_branch,
                read=_github_json,
                expected_source=receipt,
            )
            is None
        ):
            return None
        if not prove_repaired_initial_test_save(
            request,
            source,
            repository=repository,
            token=token,
            historical_revision=record.authorization_revision,
            current_revision=current_revision,
        ):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    never_entered = CompleteNeverCalledWitness(
        record.request_comment_id,
        0,
        artifact.accepted_decision_sha256,
        ((artifact.run_id, artifact.run_attempt, artifact.artifact_id),),
    )
    proven = evaluate_recovery_evidence(replace(fact, never_called_evidence=never_entered))
    if proven.disposition != "NOT_APPLIED":
        return None
    return AcceptedPostEffectProof(
        "NOT_APPLIED",
        "exact initial test save never entered and its causal precondition is repaired",
        original_effect_proof=replace(proven, frontier_index=0),
        initial_test_save=fact.effect,
    )


def classify_application_exception_recovery(
    *,
    record: ApplicationDecisionRecord,
    artifact: ApplicationExceptionArtifact,
    repository: str,
    token: str,
    current_comment_id: int | None = None,
    expected_revision: str | None = None,
) -> AcceptedPostEffectProof:
    """An exception is admissible only after independently proving the original.

    This is not an exception-string classifier: no `raw_error`, traceback or
    claimed mutation status authorizes a second Effect invocation.
    """

    if (
        artifact.request_comment_id != record.request_comment_id
        or record.disposition != "ACCEPTED"
        or not _matches_required_fields(
            {"request_comment_id": artifact.request_comment_id, **artifact.document},
            _exception_accepted_identity(artifact.document, record),
        )
    ):
        return AcceptedPostEffectProof("UNSAFE", "exception accepted identity mismatch")
    # A bound invocation can fail before reading its predecessor. Reconstruct
    # that edge from its native trigger and exact artifact identity. The
    # failed read itself is neither positive Effect proof nor proof of absence.
    try:
        seen: set[tuple[int, int]] = set()
        predecessor: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = artifact
        while (
            isinstance(predecessor, ApplicationExceptionArtifact)
            and predecessor.document.get("attempted_operation") == _CONTINUATION_OBSERVATION_STAGE
        ):
            run_identity = (predecessor.run_id, predecessor.run_attempt)
            trigger = _strict_positive_int(predecessor.document.get("trigger_comment_id"))
            if (
                run_identity in seen
                or trigger is None
                or predecessor.document.get("mutation_status") != "NO_APPLICATION_WRITE_ATTEMPTED"
            ):
                return AcceptedPostEffectProof("UNSAFE", "invalid continuation observation lineage")
            seen.add(run_identity)
            observed_trigger = _observe_bound_continuation_trigger(
                repository=repository,
                token=token,
                trigger=trigger,
                record=record,
                episode_sha256=artifact.recovery_episode_sha256,
                decision_sha256=artifact.accepted_decision_sha256,
            )
            if isinstance(observed_trigger, AcceptedPostEffectProof):
                return observed_trigger
            continuation, _shard_number = observed_trigger
            predecessor = _read_bound_continuation_predecessor(
                repository,
                token,
                continuation,
                record,
                artifact.accepted_decision_sha256,
                read=_github_json,
            )
            if predecessor is None:
                return AcceptedPostEffectProof(
                    "INDETERMINATE", "exact continuation predecessor unavailable"
                )
    except (OSError, RuntimeError):
        return AcceptedPostEffectProof(
            "INDETERMINATE", "exact continuation predecessor unavailable"
        )
    if (
        isinstance(predecessor, ApplicationRecoveryArtifact)
        and not predecessor.continuation_eligible
    ):
        return classify_post_effect_result_recovery(
            record=record, artifact=predecessor, repository=repository, token=token
        )
    if (
        predecessor is not artifact
        or (record.role, record.action) != ("executor", "implement-change")
        or artifact.document.get("attempted_operation") != "application-effect-and-postcondition"
        or type(artifact.document.get("git_write_calls")) is not int
        or artifact.document.get("git_write_calls") != 0
    ):
        return _fresh_accepted_activation_proof(record, repository=repository, token=token)
    return _fresh_accepted_activation_proof(
        record,
        repository=repository,
        token=token,
        initial_exception=artifact,
        current_comment_id=current_comment_id,
        expected_revision=expected_revision,
    )


def _fresh_accepted_activation_proof(
    record: ApplicationDecisionRecord,
    *,
    repository: str,
    token: str,
    initial_exception: ApplicationExceptionArtifact | None = None,
    current_comment_id: int | None = None,
    expected_revision: str | None = None,
) -> AcceptedPostEffectProof:
    """One read-only owner for both standard and exception recovery admission."""

    try:
        repo = _as_mapping(_github_json(repository, token, ""))
        branch = None if repo is None else repo.get("default_branch")
        if not isinstance(branch, str) or not branch:
            return AcceptedPostEffectProof("INDETERMINATE", "default branch unavailable")
        revision = _fresh_branch_head(repository, token, branch)
        if revision is None or _SHA.fullmatch(revision) is None:
            return AcceptedPostEffectProof("INDETERMINATE", "default revision unavailable")
        observed = _observe_accepted_post_effect_result(
            record=record,
            source=WorkerRequest(record.issue_number, record.role, record.action),
            repository=repository,
            token=token,
            current_revision=revision,
            default_branch=branch,
        )
        if (
            initial_exception is not None
            and observed.disposition == "INDETERMINATE"
            and (expected_revision is None or revision == expected_revision)
        ):
            resumed = _prove_interrupted_initial_test_save(
                record,
                initial_exception,
                observed,
                repository=repository,
                token=token,
                current_revision=revision,
                default_branch=branch,
                current_comment_id=current_comment_id,
            )
            if resumed is not None:
                return resumed
        return observed
    except OSError:
        # The shared I/O boundary admits read failures only. A contract or
        # programming error must reach the existing outer exception owner,
        # not become an indefinite read-only observation.
        return AcceptedPostEffectProof("INDETERMINATE", "accepted GitHub proof unavailable")


def _write_application_recovery_evidence(
    path: str | None,
    *,
    result: ApplyResult,
    repository: str,
    token: str,
    source: WorkerRequest,
    request_comment_id: int,
    trigger_comment_id: int,
    authorization_revision: str,
    current_revision: str,
    run_attempt: int,
    continuation: ApplicationContinuationRequest | None,
    predecessor: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None,
    effect_batch: EffectBatch | None = None,
    preserve_predecessor_failure: bool = False,
) -> bool:
    """Persist a bounded, content-addressed application boundary for later reads."""

    if path is None:
        return False
    try:
        decision = _application_decision_comment_for_request(
            repository=repository,
            token=token,
            issue_number=source.issue_number,
            request_comment_id=request_comment_id,
        )
    except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return False
    if decision is None:
        return False
    accepted_record, accepted_body = decision
    if (
        accepted_record.disposition != "ACCEPTED"
        or accepted_record.issue_number != source.issue_number
        or accepted_record.role != source.role
        or accepted_record.action != source.action
    ):
        return False
    accepted_sha256 = hashlib.sha256(accepted_body.encode("utf-8")).hexdigest()
    if continuation is not None and continuation.accepted_decision_sha256 != accepted_sha256:
        return False
    try:
        run_id = int(os.environ.get("GITHUB_RUN_ID", ""))
    except ValueError:
        return False
    if _strict_positive_int(run_id) is None or _strict_positive_int(run_attempt) is None:
        return False

    if preserve_predecessor_failure:
        # This invocation only re-observed a fully qualified predecessor:
        # its write-call facts are immutable, not a new Effect attempt.
        if (
            result.applied
            or result.recovery_evidence is not None
            or result.carrier_plan is not None
            or not isinstance(predecessor, ApplicationRecoveryArtifact)
            or predecessor.request_comment_id != request_comment_id
            or predecessor.accepted_decision_sha256 != accepted_sha256
            or predecessor.document.get("issue_number") != source.issue_number
            or predecessor.document.get("role") != source.role
            or predecessor.document.get("action") != source.action
            or predecessor.document.get("authorization_revision") != authorization_revision
        ):
            return False
        original_failure = predecessor.document.get("failure_evidence")
        if (
            not isinstance(original_failure, Mapping)
            or _accepted_recovery_boundary(original_failure) != "READ_ONLY"
            or _canonical_sha256(original_failure) != predecessor.failure_evidence_sha256
        ):
            return False
        failure_evidence = dict(original_failure)
        failure_evidence["reason"] = result.reason
    else:
        failure_evidence = _recovery_failure_document(result)
    # Redact the raw cause once at the existing evidence producer, before
    # computing its content digest. Neither reader nor proof table uses the
    # error string to infer write eligibility.
    raw_error = failure_evidence.get("raw_error")
    if isinstance(raw_error, str):
        safe_error = raw_error.replace(token, "***") if token else raw_error
        safe_error = re.sub(r"https?://\S+", "[redacted-url]", safe_error)
        failure_evidence["raw_error"] = safe_error[:2048]
    recovery = result.recovery_evidence
    if recovery is not None and _accepted_recovery_boundary(failure_evidence) == "READ_ONLY":
        # Structural qualification already belongs to _accepted_recovery_boundary.
        # Capture incomplete prefixes; do not reimplement its admissibility
        # predicate or silently lose evidence when an earlier GET was absent.
        predecessor_failure = (
            predecessor.document.get("failure_evidence")
            if isinstance(predecessor, ApplicationRecoveryArtifact)
            else None
        )
        inherited = (
            _verified_attempted_effect_checkpoint(predecessor_failure, source=source)
            if isinstance(predecessor_failure, Mapping)
            and predecessor_failure.get("failed_effect_sha256") == recovery.failed_effect_sha256
            and predecessor_failure.get("failed_effect_kind") == recovery.failed_effect_kind
            and predecessor_failure.get("failed_effect_index") == recovery.failed_effect_index
            and "attempted_effects" in predecessor_failure
            else None
        )
        attempted = (
            [
                {
                    "kind": effect.kind,
                    "payload_json": effect.payload_json,
                    "derived": effect.derived,
                }
                for effect in inherited
            ]
            if inherited is not None
            else (
                None
                if effect_batch is None
                else _attempted_effect_checkpoint(effect_batch, recovery)
            )
        )
        if attempted is None:
            if effect_batch is not None or (
                isinstance(predecessor_failure, Mapping)
                and "attempted_effects" in predecessor_failure
            ):
                return False
        else:
            failure_evidence["attempted_effects"] = attempted
            try:
                formal_identity = _attempted_formal_identity(
                    tuple(
                        StagedEffect(
                            kind=cast(str, entry["kind"]),
                            payload_json=cast(str, entry["payload_json"]),
                            derived=cast(bool, entry["derived"]),
                        )
                        for entry in attempted
                    ),
                    source=source,
                    change=accepted_record.change,
                    result_kind=accepted_record.result_kind,
                    request_comment_id=request_comment_id,
                )
            except (KeyError, TypeError, RuntimeError):
                return False
            formal_revision = None if formal_identity is None else formal_identity[1]
            attempt_revision = (
                predecessor_failure.get("attempt_revision")
                if inherited is not None and isinstance(predecessor_failure, Mapping)
                else formal_revision or current_revision
            )
            if not isinstance(attempt_revision, str) or _SHA.fullmatch(attempt_revision) is None:
                return False
            if formal_revision is not None and attempt_revision != formal_revision:
                return False
            failure_evidence["attempt_revision"] = attempt_revision
    failure_evidence_sha256 = _canonical_sha256(failure_evidence)
    if predecessor is None:
        episode_sha256 = _canonical_sha256(
            {
                "schema": "scheduled-agent-recovery-episode/v1",
                "repository": repository,
                "issue_number": source.issue_number,
                "request_comment_id": request_comment_id,
                "accepted_decision_sha256": accepted_sha256,
            }
        )
        recovery_attempt = 1
        prior_failures: list[str] = []
        predecessor_document = None
    else:
        episode_sha256 = predecessor.recovery_episode_sha256
        recovery_attempt = (
            2
            if isinstance(predecessor, ApplicationExceptionArtifact)
            else predecessor.recovery_attempt + 1
        )
        prior_failures = (
            [predecessor.failure_evidence_sha256]
            if isinstance(predecessor, ApplicationExceptionArtifact)
            else list(cast(list[str], predecessor.document["prior_failure_evidence_sha256"]))
        )
        if isinstance(predecessor, ApplicationRecoveryArtifact):
            prior_failures.append(predecessor.failure_evidence_sha256)
        predecessor_document = {
            "run_id": predecessor.run_id,
            "run_attempt": predecessor.run_attempt,
            "job_id": predecessor.job_id,
            "artifact_id": predecessor.artifact_id,
            "artifact_digest": predecessor.artifact_digest,
            "failure_evidence_sha256": predecessor.failure_evidence_sha256,
            "recovery_attempt": (
                1
                if isinstance(predecessor, ApplicationExceptionArtifact)
                else predecessor.recovery_attempt
            ),
        }
    # The structural boundary is shared with the independent reader. READ_ONLY
    # means prove the immutable attempted/completed prefix before any new
    # mutation: UNKNOWN must prove its failed effect too, whereas a confirmed
    # zero-write rejection must *not* require its unattempted suffix to exist.
    # A post-effect application-result checkpoint is *always* recorded as
    # ineligible. Its immutable false flag can only be overcome by a fresh,
    # read-only proof of the exact accepted first-activation materialization
    # at every consumer; the producer cannot grant itself this proof.
    continuation_eligible = _accepted_recovery_boundary(failure_evidence) not in {
        "NONE",
        "POST_EFFECT_RESULT",
    }
    # An inconclusive read-only observation must not erase the legal ability
    # to observe later external truth. The dispatcher gates a *new* continuation
    # on a freshly proved COMPLETE result, rather than treating a repeated
    # observed index frontier as a permanent terminal failure.
    document = {
        "schema": _APPLICATION_RECOVERY_SCHEMA,
        "repository": repository,
        "issue_number": source.issue_number,
        "role": source.role,
        "action": source.action,
        "request_comment_id": request_comment_id,
        "accepted_decision_sha256": accepted_sha256,
        "trigger_comment_id": trigger_comment_id,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "current_revision": current_revision,
        "authorization_revision": authorization_revision,
        "recovery_attempt": recovery_attempt,
        "recovery_episode_sha256": episode_sha256,
        "prior_failure_evidence_sha256": prior_failures,
        "predecessor": predecessor_document,
        "failure_evidence": failure_evidence,
        "failure_evidence_sha256": failure_evidence_sha256,
        "continuation_eligible": continuation_eligible,
    }
    try:
        Path(path).write_text(
            json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return False
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as output:
            output.write(f"recovery_evidence_path={path}\n")
    return bool(output_path)


def _record_application_exception(
    context: ApplicationExceptionContext, exc: Exception, writes: GitHubWriteObservation
) -> None:
    """Retain a catchable failure without manufacturing ACCEPT or a route.

    A run-scoped artifact survives even when a separate GitHub comment write
    cannot be freshly qualified. The comment is audit evidence only, not a
    substitute decision, an Action result, or permission to replay an effect.
    """

    token = context.token or ""

    def redacted(value: str) -> str:
        return value.replace(token, "***") if token else value

    raw_run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_id = _positive_int(int(raw_run_id)) if raw_run_id.isdecimal() else None
    source = context.source
    raw_error = redacted(str(exc))
    correlation = (
        f"application:{run_id}:{context.run_attempt}:{context.request_comment_id}"
        if run_id is not None and context.request_comment_id is not None
        else None
    )
    mutation_status = (
        "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"
        if writes.calls
        else "NO_APPLICATION_WRITE_ATTEMPTED"
    )
    document: dict[str, object] = {
        "schema": "scheduled-agent-execution-exception/v1",
        "repository": context.repository,
        "issue_number": None if source is None else source.issue_number,
        "role": None if source is None else source.role,
        "action": None if source is None else source.action,
        "change": context.change,
        "revision": context.revision,
        "request_comment_id": context.request_comment_id,
        "trigger_comment_id": context.trigger_comment_id,
        "run_id": run_id,
        "run_attempt": context.run_attempt,
        "attempted_operation": context.stage,
        "exception_type": type(exc).__qualname__,
        "raw_error": raw_error,
        "raw_traceback": redacted("".join(traceback.format_exception(exc))),
        "mutation_status": mutation_status,
        "write_calls": writes.calls,
        "write_responses": writes.responses,
        "git_write_calls": writes.git_calls,
        "unfinished_boundary": context.stage,
        "classification": "UNCLASSIFIED_EXECUTION_EXCEPTION",
    }
    if context.evidence_path:
        try:
            Path(context.evidence_path).write_text(
                json.dumps(document, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            output_path = os.environ.get("GITHUB_OUTPUT")
            if output_path:
                with Path(output_path).open("a", encoding="utf-8") as output:
                    output.write(f"execution_exception_path={context.evidence_path}\n")
        except OSError as persistence_error:
            print(f"Execution exception artifact unavailable: {persistence_error}", file=sys.stderr)

    if (
        source is None
        or context.repository is None
        or not token
        or context.change is None
        or context.revision is None
        or context.request_comment_id is None
        or correlation is None
    ):
        return
    # Freshly qualify the exact issue before writing an audit comment. A
    # changed route or unreadable issue prohibits this optional write; the
    # independently emitted run artifact still captures the actual failure.
    current = _github_json(context.repository, token, f"issues/{source.issue_number}")
    current_issue = _as_mapping(current)
    if current_issue is None or current_issue.get("state") != "open":
        return
    current_labels = current_issue.get("labels")
    if not isinstance(current_labels, list) or not any(
        isinstance(label, Mapping) and label.get("name") == f"action:{source.action}"
        for label in current_labels
    ):
        return
    current_body = current_issue.get("body")
    if not isinstance(current_body, str) or _CHANGE_LINE.findall(current_body) != [context.change]:
        return
    lines = [
        "EXECUTION_EXCEPTION",
        f"Workflow: #{source.issue_number}",
        f"Change: {context.change}",
        f"Action: {source.action}",
        f"Role: {source.role}",
        "Result: execution-exception",
        f"Revision: {context.revision}",
        f"Request-Comment-ID: {context.request_comment_id}",
        f"Run-ID: {run_id}",
        f"Run-Attempt: {context.run_attempt}",
        f"Exception-Correlation: {correlation}",
        f"Attempted-Operation: {context.stage}",
        f"Raw-Error: {raw_error}",
        f"Mutation-Outcome: {mutation_status}",
        f"Unfinished-Work: {context.stage}",
        "Classification: UNCLASSIFIED_EXECUTION_EXCEPTION",
        "Disposition: fresh-reconcile-or-bounded-Lead-repair; no automatic routing",
    ]
    message = "\n".join(lines)
    endpoint = f"issues/{source.issue_number}/comments"

    def matching_comments() -> tuple[Mapping[str, object], ...]:
        return tuple(
            comment
            for comment in _paged_github_list(context.repository or "", token, endpoint)
            if isinstance(comment.get("body"), str)
            and f"Exception-Correlation: {correlation}" in cast(str, comment["body"]).splitlines()
        )

    existing = matching_comments()
    if len(existing) > 1 or (existing and existing[0].get("body") != message):
        return
    if not existing:
        _github_json(context.repository, token, endpoint, method="POST", payload={"body": message})
    verified = matching_comments()
    if len(verified) != 1 or verified[0].get("body") != message:
        raise RuntimeError("EXECUTION_EXCEPTION postcondition is not uniquely observable")


def main() -> int:
    """Apply an exact worker result and capture exceptions at its outer boundary."""

    context = ApplicationExceptionContext()
    with observe_github_writes() as writes:
        try:
            return _main_unprotected(context)
        except Exception as exc:
            try:
                # Snapshot the transport observations before any audit write.
                _record_application_exception(context, exc, writes)
            except Exception as capture_error:
                # A failed audit write must not hide the original exception.
                print(
                    f"Execution exception evidence persistence failed: {capture_error}",
                    file=sys.stderr,
                )
            raise


def _apply_native_reserved_forward_correction(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    default_branch: str,
) -> int:
    from investment_strategy.scheduled_agent_forward_correction_evidence import (
        read_native_correction_label_approval,
    )
    from investment_strategy.scheduled_agent_forward_correction_native_apply import (
        apply_approved_forward_correction,
    )
    from investment_strategy.scheduled_agent_forward_correction_same_account_review import (
        read_native_observed_prospective_approval,
    )

    def read_current() -> tuple[ReservedProspectiveApproval, ApplicationDecisionRecord] | None:
        return read_native_correction_label_approval(
            event,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            read=_github_json,
        )

    current = read_current()
    if current is None:
        print("NO_WRITE: reserved-prospective-human-approval-unqualified")
        return 1
    approval, record = current
    subject = approval.subject
    source = WorkerRequest(record.issue_number, record.role, record.action)
    payloads = _materialization_effects(record.raw_worker_result, source, change=record.change)
    if (
        len(payloads) != 1
        or _qualified_prospective_original(record, source, payloads[0], approval) is None
    ):
        print("NO_WRITE: prospective-original-audit-unqualified")
        return 1

    def requalify() -> ReservedProspectiveApproval | None:
        return approval if read_current() == current else None

    def observe() -> MaterializationProof | None:
        observed = read_native_observed_prospective_approval(
            target=subject.target,
            audit=subject.audit,
            normalization_sha=subject.normalization_sha,
            target_sha=subject.target_sha,
            token=token,
            read=_github_json,
        )
        if observed != approval:
            return None
        witness = _qualified_nested_forward_correction_witness(
            record=record,
            source=source,
            original_payload=payloads[0],
            approval=approval,
            live_carrier_revision=subject.target_sha,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
        )
        return None if witness is None else witness.materialization

    result = apply_approved_forward_correction(
        approval,
        token=token,
        read_repository=lambda repo: _github_json(repo, token, ""),
        requalify=requalify,
        observe=observe,
    )
    print(f"PROSPECTIVE_CORRECTION: {result}")
    return 0


def _qualify_marker_replacement(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    continuation: ApplicationContinuationRequest,
    trigger: int,
    predecessor: ApplicationRecoveryArtifact,
    materialization: MaterializationRequest,
    current_revision: str,
    default_branch: str,
) -> Callable[[], Never]:
    from investment_strategy.issue_comment_bridge import (
        ApplicationCompletion,
        _qualify_marker_save_scope,
        qualify_application_completion,
    )

    source = WorkerRequest(record.issue_number, record.role, record.action)

    def observe_supersession() -> ApplicationCompletion:
        result = qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=current_revision,
            read=_github_json,
            _marker_continuation=(record, trigger, continuation),
        )
        if (
            result.marker_transport is None
            or result.marker_transport.disposition != "PLAN_SUPERSEDED"
            or result.recovery_artifact != predecessor
            or result.request_comment_id != record.request_comment_id
            or result.qualified_carrier is not None
            or result.quality_obligation is not None
        ):
            raise RuntimeError("original marker supersession is not independently qualified")
        return result

    result = observe_supersession()
    if result.marker_transport is None:
        raise RuntimeError("missing superseded marker plan")
    original = result.marker_transport
    proof = prove_materialization(
        json.loads(
            parse_effect_batch(record.raw_worker_result, source, authorized_change=record.change)
            .effects[0]
            .payload_json
        ),
        source,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_authorization_revision=record.authorization_revision,
        accepted_intent=True,
        physical_marker_save=True,
        superseded_marker_plan=original.carrier.plan,
    )
    normalization = proof.marker_normalization
    if (
        proof.disposition != "INCOMPLETE"
        or proof.application_request != materialization
        or proof.native_implementation_save is None
        or normalization is None
        or not _qualify_marker_save_scope(
            repository,
            token,
            source=source,
            request=materialization,
            current_revision=current_revision,
            default_branch=default_branch,
            scope_renewal=result.scope_renewal,
            read=_github_json,
            marker_normalization=normalization,
            allow_marker_recovery=True,
        )
    ):
        raise RuntimeError("replacement marker normalization or original scope is unqualified")

    def construct() -> Never:
        try:
            _materialize_implementation_target(
                materialization,
                source,
                repository=repository,
                token=token,
                current_revision=current_revision,
                default_branch=default_branch,
                physical_marker_save=True,
                native_implementation_save=proof.native_implementation_save,
            )
        except CarrierRequired as exc:
            if observe_supersession().marker_transport != original:
                raise RuntimeError(
                    "original marker evidence changed during replacement construction"
                ) from exc
            raise
        raise RuntimeError("replacement marker did not stop at the existing Carrier boundary")

    return construct


def _apply_historical_archive_return(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    context: ApplicationExceptionContext,
) -> int:
    from investment_strategy.issue_comment_bridge import (
        _paged_list,
        historical_archive_result_state,
        qualify_runtime_repair_admission,
        refresh_historical_archive_settlement,
    )

    admission = qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=token,
        current_revision=current_revision,
        read=_github_json,
    )
    if (
        admission is None
        or admission.historical_archive is None
        or admission.archive_settlement is None
    ):
        print("NO_WRITE: runtime-repair-source-unqualified")
        return 1
    # Exact native event/run/attempt is the execution owner, while the
    # original accepted request remains the effect owner. A rerun keeps its
    # original run identity; no new marker or normal selector can replace it.
    run_text = os.environ.get("GITHUB_RUN_ID", "")
    run_id = int(run_text) if re.fullmatch(r"[1-9][0-9]*", run_text) else None
    run = (
        None
        if run_id is None
        else _as_mapping(_github_json(repository, token, f"actions/runs/{run_id}"))
    )
    run_head = None if run is None else run.get("head_sha")
    jobs = (
        None
        if run_id is None
        else github_complete_run_jobs(
            repository,
            token,
            run_id=run_id,
            run_attempt=context.run_attempt,
            read=_github_json,
        )
    )
    apply_job = None if jobs is None else jobs.single_apply
    if (
        os.environ.get("GITHUB_EVENT_NAME") != "issue_comment"
        or run is None
        or run.get("id") != run_id
        or run.get("run_attempt") != context.run_attempt
        or run.get("display_title") != f"Scheduled Agent Application {admission.trigger_comment_id}"
        or run.get("event") != "issue_comment"
        or run.get("path") != ".github/workflows/scheduled-agent-application.yml"
        or run.get("status") != "in_progress"
        or not isinstance(run_head, str)
        or (
            run_head != current_revision
            and not _authorization_revision_is_ancestor(
                repository, token, run_head, current_revision
            )
        )
        or apply_job is None
        or apply_job.status != "in_progress"
        or apply_job.conclusion is not None
    ):
        print("NO_WRITE: runtime-repair-native-run-unqualified")
        return 1
    pair = admission.historical_archive
    owner = (
        pair.earlier
        if admission.accepted_request_comment_id == pair.earlier.record.request_comment_id
        else pair.later
    )
    record, source = owner.record, admission.source
    context.source, context.change, context.request_comment_id = (
        source,
        record.change,
        record.request_comment_id,
    )
    settlement = admission.archive_settlement
    if settlement.archive_head is None:
        return 1

    def state() -> Literal["COMPLETE", "MISSING", "CONFLICT"]:
        head = settlement.archive_head
        if head is None:
            return "CONFLICT"
        comments = _paged_list(
            repository,
            token,
            f"issues/{source.issue_number}/comments?sort=created&direction=asc",
            read=_github_json,
        )
        return historical_archive_result_state(
            repository,
            token,
            record=record,
            comments=comments,
            current_revision=current_revision,
            archive_head=head,
            read=_github_json,
        )

    def adapter_for(proof: HistoricalArchiveSettlement) -> GitHubEffectAdapter:
        return GitHubEffectAdapter(
            repository,
            token,
            source,
            authorized_change=record.change,
            current_revision=current_revision,
            expected_result_kind=record.result_kind,
            request_comment_id=record.request_comment_id,
            authorization_revision=record.authorization_revision,
            accepted_intent=True,
            historical_archive_settlement=proof,
        )

    from investment_strategy.scheduled_agent_formal_qualification import HistoricalArchiveSettlement

    state_before = state()
    if state_before == "CONFLICT":
        return 1
    if state_before == "COMPLETE":
        return 0 if len(settlement.route_event_ids) == 2 else 1
    if not settlement.route_event_ids:
        if owner != pair.later:
            return 1
        refreshed = refresh_historical_archive_settlement(
            repository,
            token,
            admission=admission,
            read=_github_json,
        )
        if refreshed is None:
            return 1
        adapter = adapter_for(refreshed)
        route = owner.routing_effect
        if not adapter.observe_postcondition(route):
            if not adapter.guard(route):
                return 1
            context.stage = "runtime-repair-routing-effect"
            adapter.apply(route)
            if not adapter.observe_postcondition(route):
                raise RuntimeError("historical archive routing postcondition unavailable")
    refreshed = refresh_historical_archive_settlement(
        repository,
        token,
        admission=admission,
        read=_github_json,
    )
    if refreshed is None or len(refreshed.route_event_ids) != 2:
        print("NO_WRITE: runtime-repair-settlement-unqualified")
        return 1
    settlement = refreshed
    adapter = adapter_for(settlement)
    projected = _application_owned_worker_result(
        record.raw_worker_result,
        source=source,
        change=record.change,
        current_revision=current_revision,
        result_revision=settlement.archive_head,
        request_comment_id=record.request_comment_id,
    )
    worker = parse_worker_result(projected, source, authorized_change=record.change)
    body = _formal_body_for_worker(worker, source=source)
    if body is None:
        return 1
    effect_document = _effect_document(
        "issue-comment", {"issue_number": source.issue_number, "body": body}
    )
    effect = StagedEffect(effect_document["kind"], effect_document["payload_json"])
    if not adapter.guard(effect):
        return 1
    context.stage = "runtime-repair-formal-result"
    adapter.apply(effect)
    if state() != "COMPLETE":
        raise RuntimeError("historical archive formal result postcondition unavailable")
    return 0


def _main_unprotected(context: ApplicationExceptionContext) -> int:
    """Apply one worker result after fresh repository authorization."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--event-path", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--default-branch", required=True)
    parser.add_argument("--validation-passed", action="store_true")
    parser.add_argument("--validated-revision")
    parser.add_argument("--run-attempt", type=int, default=1)
    parser.add_argument("--recovery-evidence-path")
    parser.add_argument("--exception-evidence-path")
    args = parser.parse_args()
    context.revision = args.revision
    context.run_attempt = args.run_attempt
    context.evidence_path = args.exception_evidence_path
    if args.run_attempt <= 0:
        raise ValueError("run attempt must be positive")

    repository = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN")
    if not repository or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")
    context.repository = repository
    context.token = token

    event = _as_mapping(_load_json(args.event_path))
    if event is None:
        raise RuntimeError("GitHub event payload must be an object")
    if os.environ.get("GITHUB_EVENT_NAME") == "issues":
        from investment_strategy.human_authority import APPROVAL_LABEL

        label = _as_mapping(event.get("label"))
        if (
            event.get("action") != "labeled"
            or label is None
            or label.get("name") != APPROVAL_LABEL
            or args.validation_passed
            or os.environ.get("GITHUB_WORKFLOW_SHA") != args.revision
        ):
            print("NO_WRITE: reserved-prospective-label-event-unqualified")
            return 1
        context.stage = "prospective-forward-correction-human-approval"
        return _apply_native_reserved_forward_correction(
            event,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
        )
    event_comment = _as_mapping(event.get("comment"))
    body = None if event_comment is None else event_comment.get("body")
    if not isinstance(body, str):
        return 0
    event_comment_id = _positive_int(None if event_comment is None else event_comment.get("id"))
    context.trigger_comment_id = event_comment_id
    if body.splitlines()[:1] == [RUNTIME_REPAIR_REQUEST_WIRE.marker]:
        # The repair marker is not a worker result or a normal selection.
        fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(body)
        if fields is None:
            print("NO_WRITE: runtime-repair-marker-invalid")
            return 1
        if fields["Action"] != "finalize-change":
            return 0
        context.stage = "runtime-repair-source-admission"
        return _apply_historical_archive_return(
            event,
            repository=repository,
            token=token,
            current_revision=args.revision,
            context=context,
        )
    accepted_intent: ApplicationDecisionRecord | None = None
    accepted_raw_worker_result: str | None = None
    continuation: ApplicationContinuationRequest | None = None
    predecessor_evidence: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = None
    lead_carrier_admission: list[Mapping[str, object] | None] = []
    merge_carrier_refusal: list[tuple[QualifiedCarrierPlan, Mapping[str, object]]] = []
    settled_accepted_merges: list[SettledMergeCarrier] = []
    if isinstance(body, str):
        continuation = parse_application_continuation_request(body)
        if body.startswith(APPLICATION_CONTINUATION_MARKER) and continuation is None:
            raise ValueError("application continuation request is invalid")
    try:
        request = parse_application_request(body)
    except ValueError:
        request = None

    # A request can be re-entered as a fresh process even when its current
    # formal frontier is temporarily indeterminate.  If the parsed worker
    # payload carries a source identity, use that exact source Issue plus the
    # immutable request comment id before consulting frontier qualification.
    # Semantic-only payloads, edited envelopes, and deleted envelopes use the
    # complete fresh-Issue fallback below.
    preflight: DispatchPreflight | None = None
    if continuation is not None:
        if event_comment_id is None:
            raise ValueError("application continuation event comment id is invalid")
        context.stage = _CONTINUATION_OBSERVATION_STAGE
        if _fresh_event_observation(event, body, repository, token):
            raise ValueError("application continuation current comment was mutated")
        preflight = acquire_current_github_preflight(repository, token)
        accepted_intent = _find_application_decision_from_current_frontier(
            repository=repository,
            token=token,
            request_comment_id=continuation.original_request_comment_id,
            preflight=preflight,
        )
        if (
            accepted_intent is None
            or accepted_intent.disposition != "ACCEPTED"
            or accepted_intent.issue_number != continuation.issue_number
        ):
            raise ValueError("application continuation accepted intent is unavailable")
        event_issue = _as_mapping(event.get("issue"))
        transport_issue_number = (
            None if event_issue is None else _positive_int(event_issue.get("number"))
        )
        if transport_issue_number is None:
            raise ValueError("application continuation transport Issue is invalid")

        predecessor_evidence = qualify_application_continuation_predecessor(
            repository,
            token,
            continuation,
            current_comment_id=event_comment_id,
            expected_record=accepted_intent,
            transport_issue_number=transport_issue_number,
            current_revision=args.revision,
            default_branch=args.default_branch,
            on_lead_carrier_admission=lead_carrier_admission.append,
            on_merge_carrier_refusal=lambda carrier, pr: merge_carrier_refusal.append(
                (carrier, pr)
            ),
            on_merge_carrier_complete=settled_accepted_merges.append,
        )
        if predecessor_evidence is None:
            raise ValueError("application continuation predecessor evidence is invalid")

    if (
        continuation is None
        and event_comment_id is not None
        and request is not None
        and args.run_attempt > 1
    ):
        claimed_source = _claimed_source(request.raw_worker_result)
        if claimed_source is not None:
            accepted_intent = _application_decision_for_request(
                repository=repository,
                token=token,
                issue_number=claimed_source.issue_number,
                request_comment_id=event_comment_id,
                request_body=body,
            )
    raw_marker_scoped_lookup = False
    if (
        continuation is None
        and accepted_intent is None
        and event_comment_id is not None
        and request is None
        and args.run_attempt == 1
        and isinstance(body, str)
        and body.startswith("WORKER_RESULT\n")
    ):
        # A current, intact raw marker has its own authoritative source.
        # Use that one Issue for same-request idempotency; never have a
        # missing row on an unrelated Issue prevent a new current marker.
        raw = body.partition("\n")[2]
        try:
            marker_source = _claimed_source(raw)
            marker_batch = None if marker_source is None else parse_effect_batch(raw, marker_source)
        except (TypeError, ValueError, RuntimeError):
            marker_source, marker_batch = None, None
        if (
            marker_source is not None
            and marker_batch is not None
            and _implementation_development_save(marker_batch)
            and not _implementation_development_save(marker_batch, include_task_markers=False)
        ):
            preflight = acquire_current_github_preflight(repository, token)
            authority = classify_dispatch(preflight)
            if (
                authority.disposition == "AUTHORIZE"
                and authority.selected_issue_id == marker_source.issue_number
                and authority.selected_routing == (marker_source.role, marker_source.action)
            ):
                try:
                    intact = not _fresh_event_observation(event, body, repository, token)
                except (OSError, RuntimeError, ValueError):
                    # Inability to qualify this as a *new* ingress is not
                    # a reason to hide an existing accepted intent.
                    intact = False
                if intact:
                    accepted_intent = _application_decision_for_request(
                        repository=repository,
                        token=token,
                        issue_number=marker_source.issue_number,
                        request_comment_id=event_comment_id,
                        request_body=body,
                    )
                    raw_marker_scoped_lookup = True

    if (
        event_comment_id is not None
        and accepted_intent is None
        and not raw_marker_scoped_lookup
        and (request is None or args.run_attempt > 1)
    ):
        # A rerun is a Phase-B continuation boundary.  Resolve the immutable
        # decision before planning so a successor frontier cannot rebind the
        # old request to a new semantic Action/correlation.
        preflight = acquire_current_github_preflight(repository, token)
        accepted_intent = _find_application_decision_from_current_frontier(
            repository=repository,
            token=token,
            request_comment_id=event_comment_id,
            preflight=preflight,
        )
    if accepted_intent is not None and accepted_intent.disposition == "ACCEPTED":
        accepted_source = WorkerRequest(
            accepted_intent.issue_number,
            accepted_intent.role,
            accepted_intent.action,
        )
        accepted_raw_worker_result = _accepted_worker_result_for_continuation(
            accepted_intent=accepted_intent,
            source=accepted_source,
            repository=repository,
            token=token,
            request_comment_id=accepted_intent.request_comment_id,
        )
        request = ApplicationRequest(
            authorization_revision=accepted_intent.authorization_revision,
            raw_worker_result=accepted_raw_worker_result,
        )
        if _resume_pending_accepted_merge_recovery(
            accepted=accepted_intent,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
        ):
            _write_carrier_outputs(ApplyResult(True, "accepted-merge-recovery-already-durable"))
            _write_validation_outputs(None)
            print(
                json.dumps(
                    {
                        "applied": True,
                        "reason": "accepted-merge-recovery-already-durable",
                        "effects": 0,
                    },
                    sort_keys=True,
                )
            )
            return 0
    if merge_carrier_refusal:
        if (
            len(merge_carrier_refusal) != 1
            or accepted_intent is None
            or not isinstance(predecessor_evidence, ApplicationRecoveryArtifact)
            or not _recover_refused_merge_carrier(
                record=accepted_intent,
                recovery=predecessor_evidence,
                qualified=merge_carrier_refusal[0][0],
                observed_pr=merge_carrier_refusal[0][1],
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
            )
        ):
            raise RuntimeError("refused merge Carrier cannot establish a safe durable handoff")
        _write_carrier_outputs(ApplyResult(True, "accepted-merge-recovery-handoff"))
        _write_validation_outputs(None)
        return 0

    if accepted_intent is not None and accepted_intent.disposition == "REJECTED":
        _write_carrier_outputs(ApplyResult(False, "application-rejected"))
        _write_validation_outputs(None)
        return 0
    raw_transport = False
    fresh_raw_mutated = False
    if accepted_intent is None and body.startswith("WORKER_RESULT"):
        # The real issue_comment.created Actions entrypoint owns this
        # canonicalization, before Phase A. Its original event is retained as
        # the only durable request/comment identity.
        fresh_raw_mutated = not raw_marker_scoped_lookup and _fresh_event_observation(
            event, body, repository, token
        )
        if fresh_raw_mutated:
            raise ValueError("WORKER_RESULT current comment was mutated before ACCEPT")
        if preflight is None:
            preflight = acquire_current_github_preflight(repository, token)
        decision = classify_dispatch(preflight)
        if (
            decision.disposition != "AUTHORIZE"
            or decision.selected_issue_id is None
            or decision.selected_routing is None
        ):
            raise ValueError("WORKER_RESULT has no qualified current AUTHORIZE dispatch")
        selected_role, selected_action = decision.selected_routing
        source = WorkerRequest(decision.selected_issue_id, selected_role, selected_action)
        change = _preflight_change(preflight, source)
        if change is None:
            raise ValueError("WORKER_RESULT authoritative Change is unavailable")
        request = canonicalize_raw_worker_result(
            body=body,
            source=source,
            authorized_change=change,
            repository=repository,
            current_revision=args.revision,
        )
        raw_transport = True
    if request is None:
        if accepted_intent is None:
            return 0
        raise RuntimeError("accepted application intent could not reconstruct its request")

    # After ACCEPT the current comment is transport only.  Its fresh
    # observation is required for Phase A, but an immutable accepted intent
    # must survive an edit/delete boundary without consulting that transport.
    body_mutated = (
        False
        if accepted_intent is not None
        else fresh_raw_mutated
        if raw_transport
        else _fresh_event_observation(event, body, repository, token)
    )
    if preflight is None:
        preflight = acquire_current_github_preflight(repository, token)
    plan = plan_application(
        event=event,
        request=request,
        preflight=preflight,
        repository=repository,
        current_revision=args.revision,
        token=token,
        allow_descendant_resume=args.run_attempt > 1 or accepted_intent is not None,
        allow_accepted_request_mutation=accepted_intent is not None,
        accepted_intent=accepted_intent,
        accepted_request_comment_id=(
            None if continuation is None else continuation.original_request_comment_id
        ),
        allow_raw_result_transport=raw_transport,
        raw_shard_qualified=raw_transport and not fresh_raw_mutated,
    )
    if not plan.should_apply:
        _write_validation_outputs(None)
        return 0
    if plan.source is None or plan.raw_worker_result is None or plan.request_comment_id is None:
        raise RuntimeError("application plan is missing validated source/result/request identity")
    context.source = plan.source
    context.request_comment_id = plan.request_comment_id

    if accepted_intent is None and (body_mutated or args.run_attempt > 1 or args.validation_passed):
        accepted_intent = _application_decision_for_request(
            repository=repository,
            token=token,
            issue_number=plan.source.issue_number,
            request_comment_id=plan.request_comment_id,
            request_body=body,
        )
    if body_mutated and accepted_intent is None:
        raise ValueError("application request current comment was mutated before ACCEPT")
    effective_change = plan.change or (
        accepted_intent.change
        if accepted_intent is not None
        else _preflight_change(preflight, plan.source)
    )
    if effective_change is None:
        raise RuntimeError("application plan has no fresh machine-owned Change")
    context.change = effective_change
    context.stage = "pre-accept-worker-result-qualification"
    if accepted_intent is not None:
        if accepted_intent.disposition == "REJECTED":
            _write_carrier_outputs(ApplyResult(False, "application-rejected"))
            _write_validation_outputs(None)
            return 0
        if (
            accepted_intent.issue_number != plan.source.issue_number
            or accepted_intent.role != plan.source.role
            or accepted_intent.action != plan.source.action
            or accepted_intent.worker_result_sha256
            != hashlib.sha256(accepted_intent.raw_worker_result.encode("utf-8")).hexdigest()
        ):
            raise RuntimeError("accepted application intent identity is invalid")
        # Keep the validated continuation projection, including an exact manifest
        # rehydrated from the immutable original request after acceptance.
        semantic_worker_result = (
            accepted_raw_worker_result
            if accepted_raw_worker_result is not None
            else accepted_intent.raw_worker_result
        )
    else:
        semantic_worker_result = plan.raw_worker_result
    try:
        semantic_decoded = json.loads(semantic_worker_result)
    except json.JSONDecodeError:
        semantic_decoded = None
    legacy_empty_intent = (
        accepted_intent is not None
        and isinstance(semantic_decoded, Mapping)
        and semantic_decoded.get("_semantic_intent_version") != 2
        and semantic_decoded.get("requested_effects") == []
    )
    review_projections: list[OpenSpecReviewTarget] = []
    application_worker_result = (
        semantic_worker_result
        if legacy_empty_intent
        else _fresh_application_worker_result(
            semantic_worker_result,
            source=plan.source,
            change=effective_change,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
            request_comment_id=plan.request_comment_id,
            on_review_projection=review_projections.append,
        )
    )
    application_request_body = (
        body
        if accepted_intent is None
        else _render_accepted_application_wire(
            ApplicationRequest(
                authorization_revision=accepted_intent.authorization_revision,
                raw_worker_result=accepted_intent.raw_worker_result,
            ),
        )
    )
    worker_result = parse_worker_result(
        application_worker_result,
        plan.source,
        authorized_change=plan.change,
    )
    materializations = _materialization_effects(
        application_worker_result,
        plan.source,
        change=plan.change,
    )
    if len(materializations) > 1:
        raise RuntimeError("EFFECT_REQUEST contains ambiguous materialization effects")
    projected_batch = parse_effect_batch(
        application_worker_result, plan.source, authorized_change=plan.change
    )
    physical_only = _implementation_development_save(projected_batch)
    marker_only = physical_only and not _implementation_development_save(
        projected_batch, include_task_markers=False
    )
    materialization = None if not materializations else materializations[0]
    parsed_materialization = None
    first_activation = False
    target = None
    requires_validation = False
    if materialization is not None:
        parsed_materialization = find_materialization_payload(materialization, plan.source)
        if parsed_materialization is None:
            raise RuntimeError("EFFECT_REQUEST materialization payload is invalid")
        first_activation = parsed_materialization.expected_change == "unset"
        if first_activation and (
            plan.source != WorkerRequest(plan.source.issue_number, "lead", "propose-change")
            or worker_result.change != "unset"
            or worker_result.typed_result.result.kind.value != _FIRST_ACTIVATION_RESULT
        ):
            raise RuntimeError("EFFECT_REQUEST first materialization is not activation-ready")
        requires_validation = materialization_requires_validation(
            parsed_materialization, plan.source
        )

    marker_replacement = None
    if (
        marker_only
        and parsed_materialization is not None
        and accepted_intent is not None
        and continuation is not None
        and event_comment_id is not None
        and accepted_intent.authorization_revision != args.revision
        and isinstance(predecessor_evidence, ApplicationRecoveryArtifact)
        and isinstance(failure := predecessor_evidence.document.get("failure_evidence"), Mapping)
        and _accepted_recovery_boundary(failure) == "CARRIER"
        and predecessor_evidence.recovery_attempt == 1
        and predecessor_evidence.document.get("current_revision")
        == accepted_intent.authorization_revision
        # A completed physical effect never enters missing-effect construction.
        and _fresh_branch_head(repository, token, parsed_materialization.branch)
        == parsed_materialization.base_sha
    ):
        if (
            args.run_attempt != 1
            or args.validation_passed
            or os.environ.get("GITHUB_EVENT_NAME") != "issue_comment"
            or os.environ.get("GITHUB_WORKFLOW_SHA") != args.revision
            or not _initial_test_save_native_invocation(
                repository,
                token,
                comment_id=event_comment_id,
                default_branch=args.default_branch,
                revision=args.revision,
            )
        ):
            raise RuntimeError("marker replacement is not an exact native invocation")
        marker_replacement = _qualify_marker_replacement(
            repository,
            token,
            record=accepted_intent,
            continuation=continuation,
            trigger=event_comment_id,
            predecessor=predecessor_evidence,
            materialization=parsed_materialization,
            current_revision=args.revision,
            default_branch=args.default_branch,
        )

    # Re-observe the accepted carrier for both physical saves and historical
    # completion bundles. Only the latter can carry a formal result obligation.
    defer_accepted_checkpoint = False
    historical_formal_only = False
    if (
        marker_replacement is None
        and accepted_intent is not None
        and plan.source.role == "executor"
        and plan.source.action == "implement-change"
        and materialization is not None
        and not requires_validation
    ):
        committed_result = None
        if not physical_only:
            committed_result = _qualified_committed_implementation_result(
                repository=repository,
                token=token,
                source=plan.source,
                worker_result=worker_result,
                change=effective_change,
                current_revision=args.revision,
                request_comment_id=plan.request_comment_id,
            )
        checkpoint_proof = prove_materialization(
            materialization,
            plan.source,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
            accepted_authorization_revision=request.authorization_revision,
            allow_pending_continuation=plan.pending_continuation,
            accepted_intent=True,
            accepted_successor_routing=(None if committed_result is None else committed_result[2]),
            committed_formal_result=committed_result is not None,
            physical_marker_save=marker_only,
            allow_inactive_readback=physical_only,
        )
        if checkpoint_proof.disposition == "COMPLETE":
            target = checkpoint_proof.target
            if committed_result is not None:
                if (
                    checkpoint_proof.witness is None
                    or checkpoint_proof.witness.revision != committed_result[0]
                    or target is None
                    or target.revision != committed_result[0]
                ):
                    raise RuntimeError(
                        "committed implementation witness differs from formal result"
                    )
                if not consequence_postconditions_complete(
                    semantic_worker_result,
                    source=plan.source,
                    repository=repository,
                    token=token,
                    current_revision=args.revision,
                    authorized_change=effective_change,
                    request_comment_id=plan.request_comment_id,
                    allow_pending_continuation=plan.pending_continuation,
                    accepted_authorization_revision=request.authorization_revision,
                    allow_accepted_successor=True,
                    accepted_intent=True,
                    observed_application_correlation=committed_result[1],
                    formal_result_observed=True,
                ):
                    raise RuntimeError("committed implementation consequence is not complete")
                # The formal result and its derived successor are already
                # durable. No checkpoint, carrier, formal comment, or routing
                # effect may be reapplied by this historical accepted request.
                _write_carrier_outputs(ApplyResult(True, "already-formally-committed"))
                _write_validation_outputs(None)
                return 0
        elif (
            physical_only
            and isinstance(checkpoint_proof, MaterializationProof)
            and checkpoint_proof.historical_witness is not None
        ):
            # Recognize only an immutable Original already observed by
            # Materialization. No current target, successor, or write follows.
            reason = "accepted-physical-original-readback-only"
            _write_carrier_outputs(ApplyResult(False, reason))
            _write_validation_outputs(None)
            print(
                json.dumps(
                    {
                        "applied": False,
                        "reason": reason,
                        "effects": 0,
                        "observed_original_revision": checkpoint_proof.historical_witness.revision,
                    },
                    sort_keys=True,
                )
            )
            return 0
        elif (
            not physical_only
            and continuation is not None
            and checkpoint_proof.historical_witness is not None
            and consequence_spec_for(
                plan.source.action, worker_result.typed_result.result.kind
            ).evidence_target
            is EvidenceTarget.DEFAULT_BRANCH
        ):
            historical_formal_only = True
        elif checkpoint_proof.disposition == "INCOMPLETE" and committed_result is None:
            defer_accepted_checkpoint = not physical_only
        else:
            raise RuntimeError(
                checkpoint_proof.reason
                or "accepted implementation materialization proof is unavailable"
            )

    pending_continuation = plan.pending_continuation or historical_formal_only
    context.stage = "application-effect-preparation"
    if (
        first_activation
        and accepted_intent is not None
        and request.authorization_revision != args.revision
    ):
        pending_continuation = True
    if (
        first_activation
        and materialization is not None
        and accepted_intent is not None
        and _repair_partial_first_activation_route(
            raw_worker_result=application_worker_result,
            materialization=materialization,
            accepted_intent=accepted_intent,
            source=plan.source,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
            request_comment_id=plan.request_comment_id,
        )
    ):
        preflight = acquire_current_github_preflight(repository, token)
        dispatch = classify_dispatch(preflight)
        if (
            dispatch.disposition != "AUTHORIZE"
            or dispatch.selected_issue_id != plan.source.issue_number
            or dispatch.selected_routing != (plan.source.role, plan.source.action)
        ):
            raise RuntimeError("partial first activation source route was not reauthorized")
        pending_continuation = True

    if requires_validation and args.validation_passed:
        if materialization is None:
            raise RuntimeError("validation target is missing materialization")
        target = _accepted_forward_correction_target(
            record=accepted_intent,
            source=plan.source,
            original_payload=materialization,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
        )
        if target is None:
            target = observe_materialization_target(
                materialization,
                plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
                accepted_authorization_revision=request.authorization_revision,
                allow_pending_continuation=pending_continuation,
                accepted_intent=accepted_intent is not None,
            )
        if args.validated_revision is None or target.revision != args.validated_revision:
            raise RuntimeError("EFFECT_REQUEST validation proof is stale")
    elif not requires_validation and args.validation_passed:
        raise RuntimeError("EFFECT_REQUEST has no validation gate to complete")
    elif args.validation_passed:
        raise RuntimeError("EFFECT_REQUEST validation completion has no materialization")

    checkpoint_already_durable = False
    if target is not None and not physical_only:
        if (
            accepted_intent is not None
            and plan.source.role == "executor"
            and plan.source.action == "implement-change"
            and not requires_validation
        ):
            checkpoint_already_durable = _accepted_checkpoint_already_durable(
                application_worker_result,
                source=plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                request_comment_id=plan.request_comment_id,
            )
        application_worker_result = _rebind_application_result_revision(
            application_worker_result,
            target.revision,
            rebind_checkpoint=not checkpoint_already_durable,
        )
        worker_result = parse_worker_result(
            application_worker_result,
            plan.source,
            authorized_change=plan.change,
        )

    archive_dispatch_prefix: StagedEffect | None = None
    retained_formal_correlation = plan.pending_application_correlation
    predecessor_disposition = (
        None
        if predecessor_evidence is None
        else _accepted_predecessor_disposition(predecessor_evidence)
    )
    uncertain_effect_index = None
    original_effect_count: int | None = None
    missing_pr_only_plan: CarrierPlan | None = None
    if (
        continuation is not None
        and event_comment_id is not None
        and accepted_intent is not None
        and isinstance(predecessor_evidence, ApplicationExceptionArtifact)
        and _implementation_development_save(projected_batch, include_task_markers=False)
        and predecessor_evidence.document.get("trigger_comment_id") == plan.request_comment_id
    ):
        refreshed = classify_application_exception_recovery(
            record=accepted_intent,
            artifact=predecessor_evidence,
            repository=repository,
            token=token,
            current_comment_id=event_comment_id,
            expected_revision=args.revision,
        )
        if refreshed.initial_test_save is not None:
            if (
                refreshed.continuation != "CONTINUE"
                or projected_batch.effects != (refreshed.initial_test_save,)
                or args.run_attempt != 1
                or args.validation_passed
                or os.environ.get("GITHUB_EVENT_NAME") != "issue_comment"
                or os.environ.get("GITHUB_WORKFLOW_SHA") != args.revision
                or _fresh_branch_head(repository, token, args.default_branch) != args.revision
                or not _initial_test_save_native_invocation(
                    repository,
                    token,
                    comment_id=event_comment_id,
                    default_branch=args.default_branch,
                    revision=args.revision,
                )
            ):
                raise RuntimeError(
                    "initial test-save continuation is not an exact native invocation"
                )
            # The only executable frontier is the single proven never-entered
            # physical Effect. The guarded runner reconstructs the existing
            # CarrierPlan; it does not gain a branch writer or a derived Effect.
            predecessor_disposition = "RECONCILE_EFFECTS"
        elif refreshed.disposition == "COMPLETE" and target is not None:
            _write_carrier_outputs(ApplyResult(True, "accepted-test-save-already-durable"))
            _write_validation_outputs(None)
            return 0
        else:
            raise RuntimeError("initial test-save continuation is no longer qualified")
    if predecessor_disposition == "INDETERMINATE" and predecessor_evidence is not None:
        failure = (
            predecessor_evidence.document.get("failure_evidence")
            if isinstance(predecessor_evidence, ApplicationRecoveryArtifact)
            else None
        )
        if isinstance(predecessor_evidence, ApplicationExceptionArtifact) or (
            isinstance(failure, Mapping)
            and _accepted_recovery_boundary(failure) == "POST_EFFECT_RESULT"
        ):
            # Each contract stage has a distinct failure cause; a compound
            # boolean cannot diagnose which proof was missing.
            accepted_original = semantic_worker_result
            if accepted_intent is None:
                raise RuntimeError("post-effect recovery lost its immutable accepted intent")
            if marker_only:
                # Unlike formal delivery, the accepted physical marker has
                # no derived suffix. Keep its only original Effect read-only.
                original = _qualified_physical_original_accepted_effects(
                    record=accepted_intent,
                    source=plan.source,
                    repository=repository,
                    token=token,
                )
                if original is None or original.effects != projected_batch.effects:
                    raise RuntimeError("accepted marker original Effect is unavailable")
                uncertain_effect_index = 0
            elif requires_validation:
                # Keep the existing exact first-activation proof/validation gate.
                original_identity = _accepted_activation_effect_identity(
                    accepted_original,
                    source=plan.source,
                    change=effective_change,
                    projected_raw=application_worker_result,
                )
                if (
                    original_identity.disposition != "EXACT"
                    or original_identity.projected_index is None
                ):
                    raise RuntimeError(
                        "post-effect original activation identity is "
                        + original_identity.disposition.lower()
                    )
                uncertain_effect_index = original_identity.projected_index
            else:
                # Derive the old attempted prefix from immutable accepted
                # effects, not a Role, error class or new arbitrary cursor.
                application_worker_result, original_effect_count = (
                    _accepted_reconciliation_effect_projection(
                        accepted_raw=accepted_original,
                        projected_raw=application_worker_result,
                        source=plan.source,
                        change=effective_change,
                    )
                )
                uncertain_effect_index = original_effect_count - 1
            recovery_proof = _observe_accepted_post_effect_result(
                record=accepted_intent,
                source=plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
            )
            if recovery_proof.continuation == "REJECT":
                raise RuntimeError(
                    "accepted post-effect recovery is unsafe: " + recovery_proof.reason
                )
            if recovery_proof.continuation == "OBSERVE":
                # A temporary read failure cannot grant a write. The failed
                # native invocation will retain its own exact exception
                # artifact; the next fresh Dispatch may re-observe it.
                raise RuntimeError("accepted post-effect recovery observation unavailable")
            missing_pr_only_plan = recovery_proof.carrier_plan
        if isinstance(failure, Mapping) and _accepted_recovery_boundary(failure) == "READ_ONLY":
            candidate_index = failure.get("failed_effect_index")
            if type(candidate_index) is int:
                uncertain_effect_index = candidate_index
            if "attempted_effects" in failure:
                if accepted_intent is None:
                    raise RuntimeError("read-only continuation lost its accepted intent")
                exact_source = WorkerRequest(
                    accepted_intent.issue_number, accepted_intent.role, accepted_intent.action
                )
                proof = classify_accepted_read_only_effects(
                    record=accepted_intent,
                    source=exact_source,
                    recovery_evidence=failure,
                    repository=repository,
                    token=token,
                    current_revision=args.revision,
                    default_branch=args.default_branch,
                    recovery_artifact=(
                        predecessor_evidence
                        if isinstance(predecessor_evidence, ApplicationRecoveryArtifact)
                        else None
                    ),
                )
                if proof.continuation == "REJECT":
                    # Preserve the immutable accepted intent, but do not turn
                    # a contradiction into yet another observable UNKNOWN.
                    raise RuntimeError("accepted read-only recovery evidence conflict")
                if proof.continuation == "OBSERVE":
                    # A dispatch-time proof may disappear before Application
                    # reauthorization. Persist only a read-only boundary with
                    # the SAME attempted identity, and never apply a newly
                    # projected Effect on this invocation.
                    deferred = ApplyResult(
                        False, "accepted original effect not currently proven complete"
                    )
                    if not _write_application_recovery_evidence(
                        args.recovery_evidence_path,
                        result=deferred,
                        repository=repository,
                        token=token,
                        source=plan.source,
                        request_comment_id=plan.request_comment_id,
                        trigger_comment_id=event_comment_id or plan.request_comment_id,
                        authorization_revision=request.authorization_revision,
                        current_revision=args.revision,
                        run_attempt=args.run_attempt,
                        continuation=continuation,
                        predecessor=predecessor_evidence,
                        preserve_predecessor_failure=True,
                    ):
                        raise RuntimeError("read-only attempted-effect checkpoint was not durable")
                    _write_carrier_outputs(deferred)
                    _write_validation_outputs(None)
                    return 0
                # The exact historical write has been independently proven
                # complete. The next fresh projection is *new*, not the
                # originally uncertain Effect at its former array index.
                predecessor_disposition = "RECONCILE_EFFECTS"
                uncertain_effect_index = None
                restored_formal = _retain_completed_accepted_formal_effect(
                    application_worker_result,
                    failure=failure,
                    source=plan.source,
                    change=accepted_intent.change,
                    result_kind=accepted_intent.result_kind,
                    request_comment_id=plan.request_comment_id,
                    settled_merge=proof.settled_merge,
                )
                if proof.settled_merge is not None:
                    if restored_formal is None or type(candidate_index) is not int:
                        raise RuntimeError("settled split merge lost its attempted Formal Result")
                    settled_accepted_merges.append(proof.settled_merge)
                    predecessor_disposition = "INDETERMINATE"
                    uncertain_effect_index = candidate_index
                if restored_formal is not None:
                    application_worker_result, retained_formal_correlation = restored_formal
                    worker_result = parse_worker_result(
                        application_worker_result,
                        plan.source,
                        authorized_change=plan.change,
                    )
                attempted = _verified_attempted_effect_checkpoint(failure, source=plan.source)
                if attempted and accepted_intent is not None:
                    archive_dispatch_prefix = _accepted_archive_dispatch_prefix(
                        attempted,
                        record=accepted_intent,
                        source=plan.source,
                        default_branch=args.default_branch,
                    )
                    if archive_dispatch_prefix is not None:
                        application_worker_result = _prepend_archive_dispatch(
                            application_worker_result, archive_dispatch_prefix
                        )
    if continuation is not None and predecessor_disposition == "ZERO_WRITE_REJECTION":
        # Only a *proven* deterministic zero-write rejection takes the
        # administrative correction route. CarrierRequired (even for merge)
        # instead resumes normal fresh effect/postcondition reconciliation.
        # Neither path changes the original ACCEPTED result.
        if plan.source.action not in {"merge-implementation-pr", "merge-archive-pr"}:
            raise RuntimeError("accepted effect rejection has no governed correction handoff")
        if not isinstance(predecessor_evidence, ApplicationRecoveryArtifact):
            raise RuntimeError("accepted merge recovery predecessor is missing")
        reconstructed = _rejected_merge_result_from_checkpoint(predecessor_evidence)
        batch = parse_effect_batch(
            application_worker_result,
            plan.source,
            authorized_change=plan.change,
        )
        if reconstructed is None or not _recover_deterministic_accepted_merge_failure(
            result=reconstructed,
            batch=batch,
            source=plan.source,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
            request_comment_id=plan.request_comment_id,
            original_no_call=(
                predecessor_evidence.run_attempt == 1
                and predecessor_evidence.recovery_attempt == 1
                and predecessor_evidence.document.get("trigger_comment_id")
                == plan.request_comment_id
            ),
        ):
            raise RuntimeError("accepted merge recovery cannot establish a safe durable handoff")
        _write_carrier_outputs(ApplyResult(True, "accepted-merge-recovery-handoff"))
        _write_validation_outputs(None)
        print(
            json.dumps(
                {"applied": True, "reason": "accepted-merge-recovery-handoff", "effects": 0},
                sort_keys=True,
            )
        )
        return 0

    # Source-qualified corrections are invocation-local observations, never
    # rewrites of immutable accepted Effect identity. The existing runner
    # re-observes them before suppressing the original physical write.
    accepted_correction_observer = None
    if accepted_intent is not None and predecessor_disposition == "INDETERMINATE":
        accepted_source = WorkerRequest(
            accepted_intent.issue_number, accepted_intent.role, accepted_intent.action
        )
        accepted_originals = _qualified_accepted_original_effects(
            record=accepted_intent,
            source=accepted_source,
            raw_worker_result=accepted_intent.raw_worker_result,
            repository=repository,
            token=token,
        )
        if isinstance(accepted_originals, EffectBatch):
            accepted_correction_observer = _accepted_correction_observer_for_batch(
                record=accepted_intent,
                source=accepted_source,
                batch=accepted_originals,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
            )

    context.stage = "application-effect-and-postcondition"
    # A new raw comment cannot become an accepted intent from a source
    # that lost qualification while Phase A prepared its effects.
    if (
        raw_transport
        and accepted_intent is None
        and _fresh_event_observation(event, body, repository, token)
    ):
        raise ValueError("WORKER_RESULT comment changed before Phase-A ACCEPT")
    if accepted_intent is None and (plan.source.role, plan.source.action) == (
        "executor",
        "implement-change",
    ):
        from investment_strategy import issue_comment_bridge as development_dispatch

        spec_blocker = worker_result.typed_result.result.kind.value == "spec-blocker"
        review_handoff = spec_blocker and not materializations
        raw_worker = (
            parse_worker_result(
                semantic_worker_result, plan.source, authorized_change=effective_change
            )
            if spec_blocker
            else None
        )
        handoff_evidence = (
            "" if raw_worker is None else _semantic_evidence(raw_worker.result_content)
        )
        claims_review_gap = (
            re.search(r"(?<!\S)Default-Branch-Revision:", handoff_evidence) is not None
        )
        review_gaps: list[OpenSpecReviewTarget] = []
        review_gap_current = False
        # The normal physical path already retains predecessor and own
        # applicability gates. A distinct formal result must not use this
        # Action preparation as READY/publication or as a different handoff.
        if (
            not physical_only
            and os.environ.get("GITHUB_EVENT_NAME") == "issue_comment"
            and os.environ.get("GITHUB_WORKFLOW_SHA") == args.revision
        ):
            review_gap_current = (
                development_dispatch.qualify_fresh_marker_preparation(
                    repository,
                    token,
                    source=plan.source,
                    change=effective_change,
                    current_revision=args.revision,
                    read=_github_json,
                    review_gap_only=True,
                    observe_review_gap=review_gaps.append,
                )
                is True
            )
        if review_gaps or claims_review_gap:
            if not review_gap_current or len(review_gaps) != 1:
                raise ValueError("current review gap permits only the exact no-file handoff")
            (gap,) = review_gaps
            if (
                not review_handoff
                or raw_worker is None
                or raw_worker.requested_effects
                or reviewed_default_revision(handoff_evidence) != gap.default_revision
                or _carrier_review_revision(repository, raw_worker.typed_result.result.evidence_ref)
                != gap.head_sha
            ):
                raise ValueError("current review gap permits only the exact no-file handoff")
            # Reuse the current-target write-entry guard for the formal
            # comment and the derived route, separately from original save.
            review_projections.append(gap)
        if review_handoff:
            receipt = development_dispatch.qualify_development_dispatch_source(
                repository,
                token,
                source=plan.source,
                request_comment_id=plan.request_comment_id,
                current_revision=args.revision,
                default_branch=args.default_branch,
                read=_github_json,
                bound_to_source_time=True,
            )
            if receipt is None:
                raise ValueError("review handoff lacks current native dispatch authority")
    accepted_review_claim: tuple[str, str | None] | None = None
    if (
        accepted_intent is not None
        and (plan.source.role, plan.source.action) == ("executor", "implement-change")
        and worker_result.typed_result.result.kind.value == "spec-blocker"
    ):
        origin = parse_worker_result(
            accepted_intent.raw_worker_result, plan.source, authorized_change=effective_change
        )
        claim_default = reviewed_default_revision(_semantic_evidence(origin.result_content))
        if claim_default is not None:
            accepted_review_claim = (
                claim_default,
                _carrier_review_revision(repository, origin.typed_result.result.evidence_ref)
                if not origin.requested_effects
                else None,
            )
    settled_reconciliation_base = None
    fresh_marker_admission: FreshMarkerAdmission | None = None
    if physical_only and accepted_intent is None:
        from dataclasses import asdict

        from investment_strategy import issue_comment_bridge as development_dispatch

        ingress_issue = _as_mapping(event.get("issue"))
        ingress_shard = _positive_int(
            None if ingress_issue is None else ingress_issue.get("number")
        )
        if ingress_shard is None or plan.request_comment_id != event_comment_id:
            raise ValueError("development ingress identity is unavailable")
        document = json.loads(application_worker_result)
        if marker_only and parsed_materialization is not None:
            current_marker_git: list[MaterializationProof] = []
            bounded_quality_checked = False

            def mark_bounded_quality() -> None:
                nonlocal bounded_quality_checked
                bounded_quality_checked = True

            fresh_marker_admission = development_dispatch.qualify_fresh_marker_admission(
                repository,
                token,
                source=plan.source,
                request=parsed_materialization,
                request_comment_id=plan.request_comment_id,
                application_request_body=application_request_body,
                current_revision=args.revision,
                default_branch=args.default_branch,
                read=_github_json,
                observe_current_git=current_marker_git.append,
                observe_bounded_quality=mark_bounded_quality,
            )
            if bounded_quality_checked and fresh_marker_admission is None:
                raise ValueError("current marker has no qualified exact preimage Quality verdict")
            if current_marker_git:
                observed = current_marker_git[0]
                if observed.disposition in {"UNKNOWN", "CONTRADICTORY"}:
                    # A refusal of the affected current Git operation is not
                    # an ordinary ingress that can fall back to old histories.
                    # The normal accepted-intent path still owns any original
                    # already-written effect readback; new transport cannot
                    # replay it or assign it to a previous ACCEPT.
                    raise ValueError(
                        f"fresh marker current Git {observed.disposition}: {observed.reason}"
                    )
        if fresh_marker_admission is None:
            # Normal physical ingress retains the existing predecessor
            # predicate. A qualified fresh marker's receipt is instead sealed
            # by the one Effects owner, from its typed invocation witness.
            receipt = development_dispatch.qualify_development_dispatch_source(
                repository,
                token,
                source=plan.source,
                request_comment_id=plan.request_comment_id,
                current_revision=args.revision,
                default_branch=args.default_branch,
            )
            if receipt is None:
                raise ValueError("development ingress lacks exact native dispatch authority")
            frontier = development_dispatch.qualify_application_completion(
                repository,
                token,
                source=plan.source,
                current_revision=args.revision,
                current_dispatch_request_comment_id=receipt.dispatch_request_comment_id,
                current_dispatch_issue_number=ingress_shard,
                phase_a_request_comment_id=plan.request_comment_id,
            )
            if frontier.state not in ("NONE", "COMPLETE", "ABORTED", "REJECTED"):
                raise ValueError("development ingress has an unsettled or competing predecessor")
            if marker_only and (
                frontier.settled_quality_obligation is None
                or frontier.quality_observation is None
                or frontier.quality_observation.outcome != "PASS"
            ):
                raise ValueError("development ingress lacks exact native marker GREEN")
            document["_native_development_dispatch"] = asdict(receipt)
            if frontier.settled_quality_obligation is not None:
                predecessor = development_dispatch.development_predecessor_evidence(
                    frontier, args.revision
                )
                if (
                    predecessor is None
                    or parsed_materialization is None
                    or parsed_materialization.base_sha
                    != frontier.settled_quality_obligation.revision
                    or parsed_materialization.branch != frontier.settled_quality_obligation.branch
                ):
                    raise ValueError("development ingress lacks exact settled predecessor")
                document["_native_development_predecessor"] = predecessor
                if (
                    raw_transport
                    and not marker_only
                    and frontier.settled_quality_obligation.carrier_revision
                    == parsed_materialization.base_sha
                ):
                    settled_reconciliation_base = parsed_materialization.base_sha
        application_worker_result = json.dumps(document, sort_keys=True, separators=(",", ":"))

    try:
        if lead_carrier_admission and (expected_pr := lead_carrier_admission[0]) is not None:
            number = _strict_positive_int(expected_pr.get("number"))
            latest = _github_json(repository, token, f"pulls/{number}") if number else None
            if not isinstance(latest, Mapping) or carrier_pr_identity(latest) != expected_pr:
                raise RuntimeError("accepted Lead carrier changed before materialization")
        if missing_pr_only_plan is not None:
            # Native carrier actuator is the mutation boundary and rechecks
            # the accepted PR-only plan against fresh GitHub postconditions.
            raise CarrierRequired(missing_pr_only_plan)
        # One Application-owned Effect invocation. First activation and
        # ordinary recovery differ only in their existing governed gates;
        # source qualification, no-replay, and postconditions stay shared.
        activation_validated = first_activation and args.validation_passed

        class _ApplyOptions(TypedDict, total=False):
            accepted_intent: bool
            settled_accepted_merge: SettledMergeCarrier
            reconcile_only: bool
            proven_empty_original_effects: bool
            settled_reconciliation_base: str
            fresh_marker_admission: FreshMarkerAdmission
            pre_apply_guard: PreApplyGuard

        options: _ApplyOptions = {}
        if review_projections or accepted_review_claim is not None:
            projection = review_projections[0] if review_projections else None
            review_source = plan.source
            issue_number = review_source.issue_number
            executor_handoff = (review_source.role, review_source.action) == (
                "executor",
                "implement-change",
            )

            def review_effect_is_current(effect: StagedEffect) -> bool:
                # Once a no-file blocker is durably observed, its route only
                # sends the current work to Lead for fresh validation. It
                # does not attest H or grant any file write. Normal routing
                # and default authority guards still apply.
                if effect.kind != "issue-comment" and (not effect.derived or executor_handoff):
                    return True
                if accepted_review_claim is not None:
                    claim_default, claim_head = accepted_review_claim
                    if claim_head is None or claim_default != args.revision:
                        return False
                    return _observe_accepted_executor_review_target(
                        repository=repository,
                        token=token,
                        source=review_source,
                        change=effective_change,
                        head=claim_head,
                        default_branch=args.default_branch,
                        default_revision=claim_default,
                    )
                return projection is not None and openspec_review_projection_is_current(
                    projection, token=token, issue_number=issue_number
                )

            options["pre_apply_guard"] = review_effect_is_current
        if fresh_marker_admission is not None:
            options["fresh_marker_admission"] = fresh_marker_admission
        if accepted_intent is not None:
            options["accepted_intent"] = True
        if settled_accepted_merges:
            if len(settled_accepted_merges) != 1:
                raise RuntimeError("accepted Carrier merge settlement is ambiguous")
            options["settled_accepted_merge"] = settled_accepted_merges[0]
        if predecessor_disposition == "INDETERMINATE" or (
            accepted_intent is not None and marker_only
        ):
            options["reconcile_only"] = True
            if original_effect_count == 0:
                options["proven_empty_original_effects"] = True
        if archive_dispatch_prefix is not None:
            options["reconcile_only"] = True
            uncertain_effect_index = 0
        if settled_reconciliation_base is not None:
            options["settled_reconciliation_base"] = settled_reconciliation_base
        if marker_replacement is not None:
            marker_replacement()
        archive_control_only = (
            (plan.source.role, plan.source.action, worker_result.typed_result.result.kind.value)
            == ("lead", "finalize-change", "archive-ready")
            and len(projected_batch.effects) == 1
            and (
                _effect_payload(
                    {
                        "kind": projected_batch.effects[0].kind,
                        "payload_json": projected_batch.effects[0].payload_json,
                    }
                )
                or {}
            ).get("operation")
            == "workflow-dispatch"
        )
        batch, result = run_guarded_effect_application(
            application_worker_result,
            source=plan.source,
            repository=repository,
            token=token,
            current_revision=args.revision,
            apply_derived=(
                not physical_only
                and not archive_control_only
                and not activation_validated
                and (not requires_validation or args.validation_passed)
                and not defer_accepted_checkpoint
            ),
            materialization_promote_change=(args.validation_passed and not activation_validated),
            validated_materialization_revision=(
                None
                if target is None or (not activation_validated and checkpoint_already_durable)
                else target.revision
            ),
            request_comment_id=plan.request_comment_id,
            defer_issue_comments=(
                activation_validated
                or (requires_validation and not args.validation_passed)
                or defer_accepted_checkpoint
            ),
            allow_pending_continuation=pending_continuation,
            pending_application_correlation=retained_formal_correlation,
            application_request_body=application_request_body,
            authorization_revision=request.authorization_revision,
            authorized_change=plan.change,
            uncertain_effect_index=uncertain_effect_index,
            accepted_correction_observer=accepted_correction_observer,
            **options,
        )
        if archive_control_only and result.applied:
            # Native E0 completed (observed by existing postcondition owner).
            # Reproject its Formal revision from the now-current Archive PR.
            # Re-enter the same accepted lifecycle; never re-dispatch E0.
            control = batch.effects[0]
            refreshed_archive = _fresh_application_worker_result(
                semantic_worker_result,
                source=plan.source,
                change=effective_change,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
                request_comment_id=plan.request_comment_id,
            )
            refreshed_batch = parse_effect_batch(
                refreshed_archive, plan.source, authorized_change=plan.change
            )
            has_formal = any(
                _accepted_formal_effect_body(effect) for effect in refreshed_batch.effects
            )
            if not has_formal and (
                len(refreshed_batch.effects) != 1
                or (
                    _effect_payload(
                        {
                            "kind": refreshed_batch.effects[0].kind,
                            "payload_json": refreshed_batch.effects[0].payload_json,
                        }
                    )
                    or {}
                ).get("operation")
                != "pull-request-create"
            ):
                raise RuntimeError("Archive control complete but formal consequence unavailable")
            batch, result = run_guarded_effect_application(
                _prepend_archive_dispatch(refreshed_archive, control),
                source=plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                request_comment_id=plan.request_comment_id,
                authorized_change=plan.change,
                authorization_revision=request.authorization_revision,
                allow_pending_continuation=True,
                accepted_intent=True,
                apply_derived=has_formal,
                reconcile_only=True,
                uncertain_effect_index=0,
            )
        if activation_validated and result.applied:
            if materialization is None or target is None:
                raise RuntimeError("first activation validation target is unavailable")
            if accepted_intent is None:
                raise RuntimeError("first activation accepted application decision is missing")
            _complete_first_activation(
                raw_worker_result=application_worker_result,
                materialization=materialization,
                target=target,
                source=plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
                request_comment_id=plan.request_comment_id,
                accepted_authorization_revision=accepted_intent.authorization_revision,
                allow_pending_continuation=pending_continuation,
            )
    except CarrierRequired as exc:
        if lead_carrier_admission and (
            lead_carrier_admission[0] is None
            or exc.plan.expected.get("pull_request") != lead_carrier_admission[0]
        ):
            raise RuntimeError("accepted Lead carrier changed before replacement handoff") from exc
        # CarrierRequired is the hard invocation-exit boundary. Persist only
        # the exact application-authorized plan; a later fresh wake must
        # reconstruct repository truth before any missing effect or successor.
        carrier_result = ApplyResult(False, "carrier_required", carrier_plan=exc.plan)
        _write_carrier_outputs(carrier_result)
        _write_validation_outputs(None)
        if plan.source is not None and plan.request_comment_id is not None:
            _write_application_recovery_evidence(
                args.recovery_evidence_path,
                result=carrier_result,
                repository=repository,
                token=token,
                source=plan.source,
                request_comment_id=plan.request_comment_id,
                trigger_comment_id=event_comment_id or plan.request_comment_id,
                authorization_revision=request.authorization_revision,
                current_revision=args.revision,
                run_attempt=args.run_attempt,
                continuation=continuation,
                predecessor=predecessor_evidence,
            )
        print(
            json.dumps(
                {
                    "applied": False,
                    "reason": carrier_result.reason,
                    "effects": 0,
                    "validation_required": requires_validation,
                    "validation_completed": args.validation_passed,
                    "carrier_required": True,
                    "carrier_plan_id": exc.plan.plan_id,
                },
                sort_keys=True,
            )
        )
        return 0

    # A zero-write rejection may need an administrative comment and routing
    # write. Its recoverable predecessor artifact must be available to the
    # existing normal-dispatch APPLICATION_CONTINUATION channel *before*
    # either GitHub write, including if the process fails after the comment.
    recovery_evidence_written = False
    if (
        not result.applied
        and result.carrier_plan is None
        and plan.source.action in {"merge-implementation-pr", "merge-archive-pr"}
    ):
        recovery_evidence_written = _write_application_recovery_evidence(
            args.recovery_evidence_path,
            result=result,
            repository=repository,
            token=token,
            source=plan.source,
            request_comment_id=plan.request_comment_id,
            trigger_comment_id=event_comment_id or plan.request_comment_id,
            authorization_revision=request.authorization_revision,
            current_revision=args.revision,
            run_attempt=args.run_attempt,
            continuation=continuation,
            predecessor=predecessor_evidence,
            effect_batch=batch,
        )
    if recovery_evidence_written and _recover_deterministic_accepted_merge_failure(
        result=result,
        batch=batch,
        source=plan.source,
        repository=repository,
        token=token,
        current_revision=args.revision,
        default_branch=args.default_branch,
        request_comment_id=plan.request_comment_id,
        original_no_call=(
            accepted_intent is None
            and args.run_attempt == 1
            and continuation is None
            and event_comment_id == plan.request_comment_id
        ),
    ):
        _write_carrier_outputs(ApplyResult(True, "accepted-merge-recovery-handoff"))
        _write_validation_outputs(None)
        print(
            json.dumps(
                {
                    "applied": True,
                    "reason": "accepted-merge-recovery-handoff",
                    "effects": 0,
                    "replayed_merge": False,
                },
                sort_keys=True,
            )
        )
        return 0

    if result.applied and requires_validation and not args.validation_passed:
        if materialization is None:
            raise RuntimeError("validation gate has no materialization target")
        target = _accepted_forward_correction_target(
            record=accepted_intent,
            source=plan.source,
            original_payload=materialization,
            repository=repository,
            token=token,
            current_revision=args.revision,
            default_branch=args.default_branch,
        )
        if target is None:
            target = observe_materialization_target(
                materialization,
                plan.source,
                repository=repository,
                token=token,
                current_revision=args.revision,
                default_branch=args.default_branch,
                accepted_authorization_revision=request.authorization_revision,
                allow_pending_continuation=pending_continuation,
                accepted_intent=accepted_intent is not None,
            )
    else:
        target = None
    _write_carrier_outputs(result)
    _write_validation_outputs(target)
    if not recovery_evidence_written:
        _write_application_recovery_evidence(
            args.recovery_evidence_path,
            result=result,
            repository=repository,
            token=token,
            source=plan.source,
            request_comment_id=plan.request_comment_id,
            trigger_comment_id=event_comment_id or plan.request_comment_id,
            authorization_revision=request.authorization_revision,
            current_revision=args.revision,
            run_attempt=args.run_attempt,
            continuation=continuation,
            predecessor=predecessor_evidence,
            effect_batch=batch,
        )
    print(
        json.dumps(
            {
                "applied": result.applied,
                "reason": result.reason,
                "effects": len(batch.effects),
                "validation_required": requires_validation,
                "validation_completed": args.validation_passed,
                "carrier_required": result.carrier_plan is not None,
                "carrier_plan_id": None
                if result.carrier_plan is None
                else result.carrier_plan.plan_id,
                "failure_evidence": _public_failure_diagnostics(result),
            },
            sort_keys=True,
        )
    )
    return 0 if result.applied or result.carrier_plan is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
