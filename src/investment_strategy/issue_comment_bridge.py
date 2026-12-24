"""Run-scoped machine dispatch transport."""

from __future__ import annotations

import argparse
import base64
import binascii
import dataclasses
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import chain
from pathlib import Path
from threading import Lock
from types import MappingProxyType
from typing import Literal, TypeVar, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from investment_strategy.human_authority import (
    decision_comment_from_raw,
    is_human_decision_approved,
    label_event_from_raw,
    parse_decision_ref,
)
from investment_strategy.scheduled_agent_action_model import Action as ModelAction
from investment_strategy.scheduled_agent_action_model import next_action, role_for
from investment_strategy.scheduled_agent_application_bridge import (
    CARRIER_REVIEW_EVIDENCE_ERROR,
    AcceptedPostEffectProof,
    ApplicationContinuationRequest,
    ApplicationExceptionArtifact,
    ApplicationRecoveryArtifact,
    ApplicationRequest,
    CompleteNeverCalledWitness,
    RecoveryEvidenceNode,
    RecoveryProofResult,
    TypedEvidenceError,
    _accepted_correction_observer_for_batch,
    _accepted_recovery_boundary,
    _application_owned_worker_result,
    _carrier_review_revision,
    _claimed_source,
    _continuation_matches_accepted_decision,
    _initial_test_save_attempt,
    _initial_test_save_workflow_qualified,
    _machine_carrier_head,
    _materialization_effects,
    _qualified_accepted_original_effects,
    _qualified_forward_correction_witness,
    _qualified_physical_original_accepted_effects,
    _read_bound_continuation_predecessor,
    _semantic_evidence,
    application_artifact_stage,
    application_continuation_correlation,
    classify_accepted_read_only_effects,
    classify_application_exception_recovery,
    classify_post_effect_result_recovery,
    dispatch_correlation_for,
    parse_application_continuation_request,
    parse_application_request,
    raw_carrier_review_wire_error,
    read_application_exception_artifact,
    read_application_recovery_artifact,
    render_application_continuation_request,
)
from investment_strategy.scheduled_agent_application_bridge import (
    _github_json as _application_github_json,
)
from investment_strategy.scheduled_agent_application_carrier import (
    _claimed_open_carriers,
    qualify_implementation_carrier,
)
from investment_strategy.scheduled_agent_application_materialization import (
    MaterializationProof,
    MaterializationRequest,
    NativeMarkerNormalization,
    _marker_plan_objects,
    _proof_ancestry,
    _proof_commit,
    _proof_native_implementation_witness,
    _proof_witness,
    _revision_tree_snapshot,
    _tree_entry_identity,
    find_materialization_payload,
    prove_materialization,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierOutcomeReport,
    CarrierPlan,
    QualifiedApplicationJob,
    QualifiedCarrierPlan,
    SettledMergeCarrier,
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
    parse_carrier_outcome_report,
    parse_carrier_plan_document,
    parse_qualified_carrier_document,
    qualified_carrier_document,
    read_github_artifact_bytes,
)
from investment_strategy.scheduled_agent_checkin import (
    _looks_like_runtime_issue,
    is_runtime_checkin_issue,
)
from investment_strategy.scheduled_agent_effect_contract import EvidenceTarget, consequence_spec_for
from investment_strategy.scheduled_agent_effects import (
    ApplicationDecisionRecord,
    ApplyResult,
    EffectBatch,
    StagedEffect,
    _implementation_development_save,
    _slice_checkpoint_completed_task_ids,
    consequence_postconditions_complete,
    merged_pr_readiness_complete,
    parse_application_decision,
    parse_effect_batch,
)
from investment_strategy.scheduled_agent_formal_qualification import (
    _MARKER_REQUIREMENT,
    _MARKER_SPEC_PATH,
    _PROTECTED_AUTHORITY_PATHS,
    CurrentFrontier,
    HistoricalArchiveSettlement,
    MarkerContextTree,
    QualificationDecision,
    QualificationInput,
    UnroutedOpenSpecReviewObservation,
    _canonical_sections,
    _exact_fresh_marker_correction_context,
    _exact_marker_recovery_addition,
    _has_exact_marker_rule,
    bind_initial_source_admission,
    bind_unrouted_openspec_review,
    build_qualification_input,
    derive_current_frontier,
    marker_default_context_applies,
    qualify_current_formal_consequence,
)
from investment_strategy.scheduled_agent_formal_result import (
    FormalLifecycleEvent,
    parse_formal_result,
    reviewed_default_revision,
    reviewed_integration_tree,
)
from investment_strategy.scheduled_agent_forward_correction_human import (
    HistoricalCorrectionObservation,
)
from investment_strategy.scheduled_agent_merge_acceptance import (
    observe_ordinary_merge_tree,
    run_guarded_effect_application,
)
from investment_strategy.scheduled_agent_runtime import (
    WorkerRequest,
    acquire_current_github_preflight,
    is_github_actions_comment,
    normalize_github_issue,
)
from investment_strategy.scheduled_agent_validation_resource import (
    NativeQualityAttempt,
    NativeQualityJobTiming,
    OpenSpecReviewTarget,
    _ancestor_comparison_paths,
    _content_sha_at,
    _content_text_at,
    _read_exact_ingress_blob,
    _task_marker_delta,
    _task_marker_update_is_checkbox_only,
    _task_slices,
    _TaskMarkerDelta,
    _verify_git_blob_identity,
    native_openspec_integration,
    native_quality_job_timing,
    native_quality_setup_failure_index,
    native_quality_witness_matches,
    openspec_review_needs_integration,
    openspec_review_projection_is_current,
    openspec_review_revision_applies,
    qualify_native_quality_job,
    read_native_quality_attempt,
    reduce_native_quality_attempts,
    task_checkpoint_is_exact,
)
from investment_strategy.scheduled_agent_wire import RUNTIME_REPAIR_REQUEST_WIRE
from investment_strategy.scheduled_agent_worker import (
    FindingScopeClarification,
    WorkerActionResult,
    parse_worker_result,
)
from investment_strategy.workflow_dispatch import (
    DispatchDecision,
    DispatchPreflight,
    ObservationProvenance,
    classify_dispatch,
    pending_continuation_candidate,
)

REQUEST_MARKER = "DISPATCH_REQUEST"
REQUESTED_AT_PREFIX = "Requested-At: "
RUN_NAME_PREFIX = "Scheduled Agent Dispatch "
APPLICATION_RUN_NAME_PREFIX = "Scheduled Agent Application "
DISPATCH_RESULT_SCHEMA = "scheduled-agent-dispatch-result/v1"
_APPLICATION_WORKFLOW = "scheduled-agent-application.yml"
_DISPATCH_WORKFLOW = "scheduled-agent-bridge.yml"
_QUALITY_WORKFLOW = "quality.yml"
_APPLICATION_DECISION_PROTOCOL_REVISION = "e874b4bdfc866649c0e7e61c151991d124d5c0c6"
_CHATGPT_CONNECTOR_APP_SLUG = "chatgpt-codex-connector"
_FORMAL_RESULT_MARKERS = frozenset({"ACTION_RESULT", "REVIEW_RESULT", "MERGE_RESULT"})
_DECISION_DISPOSITIONS = {"AUTHORIZE", "NO_WORK", "FAIL_CLOSED"}
_TERMINAL_NO_ACCEPT_CONCLUSIONS = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale", "skipped"}
)
_MAX_REASON_LENGTH = 240
_MAX_RESULT_BYTES = 16_384
_LEGACY_SOURCE_B64_PREFIX_CHARS = 8_192
_SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class DispatchRequest:
    requested_at: str


@dataclass(frozen=True)
class MachineDispatchDecision:
    request_comment_id: int
    default_branch_revision: str
    disposition: str
    issue_number: int | None = None
    role: str | None = None
    action: str | None = None
    reason: str | None = None
    application_continuation: str | None = None
    qualified_carrier: QualifiedCarrierPlan | None = None


@dataclass(frozen=True)
class BridgePlan:
    should_emit: bool
    issue_number: int | None = None
    request_comment_id: int | None = None
    result_body: str | None = None
    quality_call: dict[str, str] | None = None


@dataclass(frozen=True)
class DevelopmentDispatchSource:
    """One native authorization bound to its actual ingress boundary."""

    dispatch_request_comment_id: int
    run_id: int
    run_attempt: int
    job_id: int
    artifact_id: int
    artifact_digest: str
    authorization_revision: str


@dataclass(frozen=True)
class NativeQualityObligation:
    """Exact saved-work gate; never a new durable lifecycle state."""

    revision: str
    branch: str
    workflow_blob: str
    obligation_id: str
    accepted_at: str
    default_branch: str
    carrier_revision: str
    carrier_base: str
    forward_correction_comment_id: int | None = None
    quality_not_before: str | None = None
    marker_normalized: bool = False
    marker_effect_revision: str | None = None
    marker_projection: tuple[str, str, str] | None = dataclasses.field(
        default=None, repr=False, compare=False
    )
    apply_definition_unchanged: bool = dataclasses.field(default=False, repr=False, compare=False)

    @property
    def quality_boundary(self) -> str:
        """Native Quality may have a later source than the accepted save order."""
        return self.accepted_at if self.quality_not_before is None else self.quality_not_before


@dataclass(frozen=True)
class MarkerCarrierEvidence:
    """Invocation-local fact about one normalized marker plan, not a wire grant."""

    disposition: Literal["PENDING", "COMPLETE", "PLAN_SUPERSEDED"]
    carrier: QualifiedCarrierPlan


@dataclass(frozen=True)
class ApplicationCompletion:
    state: Literal["NONE", "REJECTED", "RESUMABLE", "COMPLETE", "ABORTED", "INVALID", "AMBIGUOUS"]
    reason: str
    request_comment_id: int | None = None
    job_id: int | None = None
    qualified_carrier: QualifiedCarrierPlan | None = None
    recovery_artifact: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = None
    marker_transport: MarkerCarrierEvidence | None = dataclasses.field(
        default=None, repr=False, compare=False
    )
    marker_continuation_body: str | None = dataclasses.field(
        default=None, repr=False, compare=False
    )
    # Only the Application's actual accepted proof can propose an R9 intake.
    accepted_proof: AcceptedPostEffectProof | None = None
    fresh_marker_source: DevelopmentDispatchSource | None = None
    # Application-owned exact accepted-source proof, not Bridge-local history.
    accepted_record: ApplicationDecisionRecord | None = None
    accepted_decision_sha256: str | None = None
    quality_obligation: NativeQualityObligation | None = None
    quality_observation: NativeQualityObservation | None = None
    settled_quality_obligation: NativeQualityObligation | None = None
    settled_development_records: tuple[ApplicationDecisionRecord, ...] = ()
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None = None
    qualified_delivery_evidence: Mapping[str, object] | None = None
    review_ready_at: datetime | None = None
    # Invocation-local provenance reconstructed by the existing causal fold.
    normalized_marker_repair_origin: (
        tuple[ApplicationDecisionRecord, NativeQualityObligation] | None
    ) = None


# The canonical proof owns permission. This Bridge-only table preserves the
# existing reason vocabulary without inventing a second recovery decision.
_ACCEPTED_PROOF_FAILURE_REASONS = {
    "EXCEPTION": {
        "INDETERMINATE": "application-completion-exception-observing",
        "NOT_APPLIED": "application-completion-exception-unsafe",
        "UNSAFE": "application-completion-exception-unsafe",
    },
    "POST_EFFECT": {
        "INDETERMINATE": "application-completion-post-effect-observing",
        "NOT_APPLIED": "application-completion-original-effect-incomplete",
        "UNSAFE": "application-completion-original-effect-unsafe",
    },
    "READ_ONLY": {
        "INDETERMINATE": "application-completion-read-only-observing",
        "NOT_APPLIED": "application-completion-read-only-proof-conflict",
        "UNSAFE": "application-completion-read-only-proof-conflict",
    },
}


def _unresolved_accepted_proof_completion(
    proof: AcceptedPostEffectProof,
    *,
    origin: Literal["EXCEPTION", "POST_EFFECT", "READ_ONLY"],
    request_comment_id: int,
    recovery_artifact: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None,
    accepted_record: ApplicationDecisionRecord | None = None,
    accepted_decision_sha256: str | None = None,
) -> ApplicationCompletion | None:
    """Project one accepted-source Application proof into non-authorizing evidence."""

    if proof.continuation == "CONTINUE":
        return None
    return ApplicationCompletion(
        "RESUMABLE" if proof.continuation == "OBSERVE" else "INVALID",
        _ACCEPTED_PROOF_FAILURE_REASONS[origin][proof.disposition],
        request_comment_id=request_comment_id,
        recovery_artifact=recovery_artifact,
        accepted_proof=proof,
        accepted_record=accepted_record,
        accepted_decision_sha256=accepted_decision_sha256,
    )


RecoveryPredicate = Literal["COMPLETE", "INCOMPLETE", "UNKNOWN", "CONFLICT"]


@dataclass(frozen=True)
class RecoveryReviewAdoption:
    """A source-qualified semantic review; never a synthetic REVIEW_RESULT."""

    disposition: RecoveryPredicate
    reason: str
    review_id: str | None = None
    revision: str | None = None


@dataclass(frozen=True)
class RecoveryPreFormalQualification:
    """Fixed predicate results for an accepted #322 READY, before formal persistence."""

    disposition: RecoveryPredicate
    predicates: tuple[tuple[str, RecoveryPredicate], ...]

    @property
    def blocking_predicates(self) -> tuple[str, ...]:
        return tuple(name for name, status in self.predicates if status != "COMPLETE")


def _recovery_predicate_result(
    predicates: Mapping[str, RecoveryPredicate],
) -> RecoveryPreFormalQualification:
    """Qualify only evidence relevant to the pending formal-result effect."""

    if set(predicates) != {"I", "R", "M", "S", "F"}:
        raise ValueError("recovery predicate set is incomplete")
    ordered = tuple((name, predicates[name]) for name in ("I", "R", "M", "S", "F"))
    for disposition in ("CONFLICT", "UNKNOWN", "INCOMPLETE", "COMPLETE"):
        if disposition in predicates.values():
            return RecoveryPreFormalQualification(cast(RecoveryPredicate, disposition), ordered)
    raise ValueError("recovery predicate state is invalid")


def _recovery_task_disposition(raw_tasks: object) -> RecoveryPredicate:
    """Classify task progress only; a checked marker is never effect proof."""

    if not isinstance(raw_tasks, str):
        return "UNKNOWN"
    if "## 0G. Forward Recovery" not in raw_tasks or "0.42 **RED:**" not in raw_tasks:
        return "CONFLICT"
    if re.search(r"(?m)^\s*- \[ \] \d+(?:\.\d+)?\s", raw_tasks):
        return "INCOMPLETE"
    if not all(f"- [x] {task}" in raw_tasks for task in ("0.42", "0.43", "0.44")):
        return "INCOMPLETE"
    return "COMPLETE"


_RECOVERY_NECESSARY_EXECUTABLE_FILES = frozenset(
    {
        "src/investment_strategy/issue_comment_bridge.py",
        "src/investment_strategy/scheduled_agent_effects.py",
        "tests/test_issue_comment_bridge.py",
        "tests/test_scheduled_agent_effects.py",
    }
)


_RECOVERY_REVIEW_MARKER = "RECOVERY_OPENSPEC_REVIEW"
_RECOVERY_REVIEW_FIELDS = (
    "Repository",
    "Issue",
    "Change",
    "PR",
    "Revision",
    "Baseline",
    "Human-Decision-Comment",
    "Validator-Run",
    "Disposition",
)
_RECOVERY_NORMATIVE_PREFIXES = (
    "openspec/config.yaml",
    "openspec/specs/",
    "openspec/changes/restore-no-work-idle-discovery/proposal.md",
    "openspec/changes/restore-no-work-idle-discovery/design.md",
    "openspec/changes/restore-no-work-idle-discovery/specs/",
    "agents/AGENTS.md",
    "agents/workflow.md",
    "agents/roles/",
    "agents/skills/",
)


def _recovery_review_receipt(body: object) -> dict[str, str] | None:
    """Parse only the spec's ordered receipt, never prose semantic equivalence."""

    if not isinstance(body, str):
        return None
    lines = body.splitlines()
    if len(lines) < 10 or lines[0] != _RECOVERY_REVIEW_MARKER:
        return None
    fields: dict[str, str] = {}
    for field, line in zip(_RECOVERY_REVIEW_FIELDS, lines[1:10], strict=True):
        prefix = f"{field}: "
        if not line.startswith(prefix):
            return None
        value = line[len(prefix) :]
        if not value or value != value.strip():
            return None
        fields[field] = value
    if len(lines) > 10 and lines[10] not in {"", "---"}:
        return None
    if (
        _SHA.fullmatch(fields["Revision"]) is None
        or _SHA.fullmatch(fields["Baseline"]) is None
        or _positive_int_string(fields["Issue"]) is None
        or _positive_int_string(fields["PR"]) is None
        or _positive_int_string(fields["Human-Decision-Comment"]) is None
        or _positive_int_string(fields["Validator-Run"]) is None
        or fields["Disposition"] not in {"PASS", "FINDINGS"}
    ):
        return None
    return fields


def _recovery_review_log_proves_checkout(
    log: str, repository: str, revision: str, *, target_field: str = "validation_target_sha"
) -> bool:
    """Require executed checkout identity and successful strict validation output."""

    def exact_output(field: str, value: str) -> bool:
        found = re.findall(
            rf"(?m)^(?:\d{{4}}-\d\d-\d\dT\S+Z )?{re.escape(field)}=([^\s\r\n]+)$",
            log,
        )
        return bool(found) and all(item == value for item in found)

    return (
        exact_output("validation_target_repository", repository)
        and exact_output(target_field, revision)
        and exact_output("validator_checkout_head", revision)
        and "Run openspec validate --all --strict --json --no-interactive" in log
        and re.search(r'"totals"\s*:\s*\{', log) is not None
        and re.search(r'"passed"\s*:\s*[1-9]\d*', log) is not None
        and re.search(r'"failed"\s*:\s*0\b', log) is not None
    )


def _latest_recovery_review(
    reviews: object,
    *,
    repository: str,
    issue_number: int,
    change: str,
    pr_number: int,
) -> tuple[Mapping[str, object], dict[str, str]] | RecoveryReviewAdoption:
    """Select the latest exact-R receipt without erasing earlier review history.

    Corrected FINDINGS on a *different earlier revision* remain historical.
    Same-R duplicate or contradictory verdicts never become a unique PASS.
    """
    unknown = RecoveryReviewAdoption("UNKNOWN", "recovery-review-source-incomplete")
    conflict = RecoveryReviewAdoption("CONFLICT", "recovery-review-source-conflict")
    if not isinstance(reviews, (list, tuple)):
        return unknown
    candidates: list[tuple[datetime, Mapping[str, object], dict[str, str]]] = []
    seen_revisions: set[str] = set()
    for review in reviews:
        if not isinstance(review, Mapping) or not isinstance(review.get("body"), str):
            return unknown
        body = cast(str, review["body"])
        if not body.startswith(_RECOVERY_REVIEW_MARKER):
            continue
        receipt = _recovery_review_receipt(body)
        if receipt is None:
            return conflict
        if (
            receipt["Repository"] != repository
            or receipt["Issue"] != str(issue_number)
            or receipt["Change"] != change
            or receipt["PR"] != str(pr_number)
            or review.get("commit_id") != receipt["Revision"]
        ):
            return conflict
        if receipt["Revision"] in seen_revisions:
            return conflict
        seen_revisions.add(receipt["Revision"])
        submitted_at = review.get("submitted_at")
        if not isinstance(submitted_at, str):
            return unknown
        try:
            stamp = datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
        except ValueError:
            return unknown
        if stamp.utcoffset() is None:
            return unknown
        candidates.append((stamp, review, receipt))
    if not candidates:
        return unknown
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and candidates[-1][0] == candidates[-2][0]:
        return conflict
    _stamp, review, receipt = candidates[-1]
    if receipt["Disposition"] != "PASS":
        return conflict
    return review, receipt


def qualify_recovery_openspec_review(
    *,
    repository: str,
    issue_number: int,
    change: str,
    pr_number: int,
    head_sha: str,
    approval_label_present: bool,
    reviews: object,
    commit: object,
    original_human_comment: object,
    issue_comments: object,
    events: object,
    validator: object,
    validator_job: object,
    validator_log: object,
    comparison: object,
    baseline_comparison: object,
    reviewed_blobs: object,
    current_blobs: object,
    threads: object,
) -> RecoveryReviewAdoption:
    """Adopt one independent exact-R semantic PR review as evidence for V only.

    Callers must supply complete freshly paginated GitHub source collections and
    the actual validator job log. No model decision or formal result is consumed.
    """

    unknown = RecoveryReviewAdoption("UNKNOWN", "recovery-review-source-incomplete")
    conflict = RecoveryReviewAdoption("CONFLICT", "recovery-review-source-conflict")
    if (
        repository != "royhsu-work/investment-strategy"
        or issue_number != 322
        or change != "restore-no-work-idle-discovery"
        or pr_number != 340
        or _SHA.fullmatch(head_sha) is None
    ):
        return conflict
    if (
        not isinstance(reviews, (list, tuple))
        or not isinstance(commit, Mapping)
        or not isinstance(original_human_comment, Mapping)
        or not isinstance(issue_comments, (list, tuple))
        or not isinstance(events, (list, tuple))
        or not isinstance(validator, Mapping)
        or not isinstance(validator_job, Mapping)
        or not isinstance(validator_log, str)
        or not isinstance(comparison, Mapping)
        or not isinstance(baseline_comparison, Mapping)
        or not isinstance(reviewed_blobs, Mapping)
        or not isinstance(current_blobs, Mapping)
        or not isinstance(threads, (list, tuple))
    ):
        return unknown
    selected = _latest_recovery_review(
        reviews,
        repository=repository,
        issue_number=issue_number,
        change=change,
        pr_number=pr_number,
    )
    if isinstance(selected, RecoveryReviewAdoption):
        return selected
    review, receipt = selected
    revision = receipt["Revision"]
    review_id = review.get("node_id")
    user = review.get("user")
    author = commit.get("author")
    submitted_at = review.get("submitted_at")
    if (
        not isinstance(review_id, str)
        or not review_id.startswith("PRR_")
        or not isinstance(user, Mapping)
        or not isinstance(author, Mapping)
        or not isinstance(user.get("login"), str)
        or not isinstance(author.get("login"), str)
        or not isinstance(submitted_at, str)
    ):
        return unknown
    if (
        receipt["Disposition"] != "PASS"
        or review.get("commit_id") != revision
        or review.get("state") not in {"COMMENTED", "APPROVED"}
        or receipt["Human-Decision-Comment"] != "6313995887"
        or validator.get("id") != int(receipt["Validator-Run"])
        or validator.get("conclusion") != "success"
        or validator_job.get("name") != "validate"
        or validator_job.get("conclusion") != "success"
        or not _recovery_review_log_proves_checkout(validator_log, repository, revision)
    ):
        return conflict
    if (
        baseline_comparison.get("status") != "ahead"
        or not isinstance(baseline_comparison.get("base_commit"), Mapping)
        or baseline_comparison["base_commit"].get("sha") != receipt["Baseline"]
    ):
        return conflict
    try:
        original_human = decision_comment_from_raw(original_human_comment)
        reviewed_time = datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return unknown
    if (
        original_human.id != 6313995887
        or original_human.author != "royhsu-work"
        or not original_human.provenance_available
        or original_human.updated_at != original_human.created_at
        or original_human.created_at >= reviewed_time
        or "Marker: HUMAN_APPROVED_FORWARD_RECOVERY_CONVERGENCE_20261021"
        not in original_human.body.splitlines()
    ):
        return unknown
    # The pinned original decision is a scope/reference witness, not the
    # reserved Human approval. Its historical connector provenance is real;
    # only the separately bound independence attestation and approval event
    # must be Human-only (checked below).
    if revision == head_sha:
        if comparison.get("status") != "identical":
            return conflict
    elif (
        comparison.get("status") != "ahead"
        or not isinstance(comparison.get("base_commit"), Mapping)
        or comparison["base_commit"].get("sha") != revision
    ):
        return conflict

    # Compare the complete normative tree, not only files named in the PR diff.
    # Checked task markers are execution bookkeeping, not normative semantics;
    # this exact subset excludes tasks.md while preserving reviewed design/specs.
    def normative(path: object) -> bool:
        return isinstance(path, str) and path.startswith(_RECOVERY_NORMATIVE_PREFIXES)

    old = {key: value for key, value in reviewed_blobs.items() if normative(key)}
    current = {key: value for key, value in current_blobs.items() if normative(key)}
    if not old or not current:
        return unknown
    if any(
        not isinstance(value, str) or _SHA.fullmatch(value) is None
        for value in (*old.values(), *current.values())
    ):
        return unknown
    if old != current:
        return conflict
    for thread in threads:
        if not isinstance(thread, Mapping) or not isinstance(thread.get("comments"), list):
            return unknown
        for comment in cast(list[object], thread["comments"]):
            if not isinstance(comment, Mapping) or not isinstance(comment.get("body"), str):
                return unknown
            if (
                "RECOVERY_OPENSPEC_FINDING" in cast(str, comment["body"])
                and not thread.get("is_resolved")
                and not thread.get("is_outdated")
            ):
                return conflict
    if user["login"] == author["login"]:
        expected_ref = f"issue:322:recovery-openspec-review:{revision}:{review_id}"
        try:
            comments = tuple(
                decision_comment_from_raw(cast(Mapping[str, object], item))
                for item in issue_comments
            )
            label_events = tuple(
                label_event_from_raw(cast(Mapping[str, object], item))
                for item in events
                if isinstance(item, Mapping) and item.get("event") == "labeled"
            )
        except (TypeError, ValueError):
            return unknown
        bound = tuple(c for c in comments if parse_decision_ref(c.body) == expected_ref)
        if len(bound) > 1:
            return conflict
        if len(bound) != 1:
            return unknown
        attestation = bound[0]
        if (
            attestation.created_at <= reviewed_time
            or attestation.updated_at != attestation.created_at
            or attestation.body.splitlines().count(
                "Recovery-Review-Independence: separately-reviewed"
            )
            != 1
            or not is_human_decision_approved(
                expected_ref=expected_ref,
                approval_label_present=approval_label_present,
                comments=comments,
                label_events=label_events,
            )
        ):
            return unknown
        bound_events = tuple(
            event
            for event in label_events
            if event.actor == "royhsu-work"
            and event.label == "human:approved"
            and event.provenance_available
            and event.performed_via_github_app is None
            and event.created_at > attestation.created_at
        )
        if len(bound_events) != 1:
            return conflict if len(bound_events) > 1 else unknown
    return RecoveryReviewAdoption("COMPLETE", "recovery-review-adopted", review_id, revision)


def _github_job_log(repository: str, token: str, job_id: int) -> str:
    """Read the executed validator log; its run HEAD alone is not checkout proof."""

    request = Request(  # noqa: S310 - fixed GitHub REST host
        f"https://api.github.com/repos/{repository}/actions/jobs/{job_id}/logs",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    # The API authenticates this GET; the short-lived download URL authenticates itself.
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=30) as response:  # noqa: S310 - fixed GitHub API redirect
        return response.read().decode("utf-8")


def _github_review_threads(repository: str, token: str, pr_number: int) -> list[dict[str, object]]:
    """Exhaustive GraphQL review threads, including resolution and comment pagination."""

    owner, name = repository.split("/", 1)
    query = """
    query($owner: String!, $name: String!, $number: Int!, $after: String) {
      repository(owner: $owner, name: $name) {
        pullRequest(number: $number) {
          reviewThreads(first: 100, after: $after) {
            nodes {
              isResolved
              isOutdated
              comments(first: 100) {
                nodes { body }
                pageInfo { hasNextPage }
              }
            }
            pageInfo { hasNextPage endCursor }
          }
        }
      }
    }
    """
    cursor: str | None = None
    threads: list[dict[str, object]] = []
    while True:
        payload = json.dumps(
            {
                "query": query,
                "variables": {"owner": owner, "name": name, "number": pr_number, "after": cursor},
            }
        ).encode("utf-8")
        request = Request(  # noqa: S310 - fixed GitHub GraphQL host
            "https://api.github.com/graphql",
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        with urlopen(request, timeout=30) as response:  # noqa: S310 - fixed host
            result = json.loads(response.read().decode("utf-8"))
        if not isinstance(result, Mapping) or result.get("errors"):
            raise RuntimeError("review thread observation incomplete")
        data = result.get("data")
        repo = data.get("repository") if isinstance(data, Mapping) else None
        pr = repo.get("pullRequest") if isinstance(repo, Mapping) else None
        connection = pr.get("reviewThreads") if isinstance(pr, Mapping) else None
        nodes = connection.get("nodes") if isinstance(connection, Mapping) else None
        page = connection.get("pageInfo") if isinstance(connection, Mapping) else None
        if not isinstance(nodes, list) or not isinstance(page, Mapping):
            raise RuntimeError("review thread pagination incomplete")
        for node in nodes:
            if not isinstance(node, Mapping):
                raise RuntimeError("review thread identity incomplete")
            comment_connection = node.get("comments")
            if not isinstance(comment_connection, Mapping):
                raise RuntimeError("review thread comments incomplete")
            comment_page = comment_connection.get("pageInfo")
            comments = comment_connection.get("nodes")
            if (
                not isinstance(comment_page, Mapping)
                or comment_page.get("hasNextPage") is not False
                or not isinstance(comments, list)
            ):
                raise RuntimeError("review thread comment pagination incomplete")
            threads.append(
                {
                    "is_resolved": node.get("isResolved"),
                    "is_outdated": node.get("isOutdated"),
                    "comments": comments,
                }
            )
        if page.get("hasNextPage") is False:
            return threads
        cursor = page.get("endCursor") if isinstance(page.get("endCursor"), str) else None
        if not cursor:
            raise RuntimeError("review thread cursor missing")


def _recovery_normative_blobs(
    repository: str,
    token: str,
    revision: str,
    *,
    read: GitHubReader,
) -> dict[str, str]:
    commit = read(repository, token, f"git/commits/{revision}")
    tree = commit.get("tree") if isinstance(commit, Mapping) else None
    tree_sha = tree.get("sha") if isinstance(tree, Mapping) else None
    if not isinstance(tree_sha, str) or _SHA.fullmatch(tree_sha) is None:
        raise RuntimeError("normative commit tree identity unavailable")
    listing = read(repository, token, f"git/trees/{tree_sha}?recursive=1")
    if (
        not isinstance(listing, Mapping)
        or listing.get("truncated") is not False
        or not isinstance(listing.get("tree"), list)
    ):
        raise RuntimeError("normative tree enumeration incomplete")
    blobs: dict[str, str] = {}
    for item in cast(list[object], listing["tree"]):
        if not isinstance(item, Mapping):
            raise RuntimeError("normative tree entry malformed")
        path = item.get("path")
        sha = item.get("sha")
        if not isinstance(path, str) or not isinstance(sha, str):
            raise RuntimeError("normative tree entry unavailable")
        if item.get("type") == "blob" and path.startswith(_RECOVERY_NORMATIVE_PREFIXES):
            if path in blobs or _SHA.fullmatch(sha) is None:
                raise RuntimeError("normative tree identity ambiguous")
            blobs[path] = sha
    return blobs


def read_recovery_openspec_review(
    repository: str,
    token: str,
    *,
    head_sha: str,
    approval_label_present: bool,
    issue_comments: tuple[Mapping[str, object], ...],
    read: GitHubReader | None = None,
    log_read: Callable[[str, str, int], str] = _github_job_log,
    thread_read: Callable[[str, str, int], list[dict[str, object]]] = _github_review_threads,
) -> RecoveryReviewAdoption:
    """Existing bridge's fresh source-reader for the bounded #322 review gate."""

    unknown = RecoveryReviewAdoption("UNKNOWN", "recovery-review-source-unavailable")
    source_read = _github_json if read is None else read
    try:
        reviews = _paged_list(repository, token, "pulls/340/reviews", read=source_read)
        selected = _latest_recovery_review(
            reviews,
            repository=repository,
            issue_number=322,
            change="restore-no-work-idle-discovery",
            pr_number=340,
        )
        if isinstance(selected, RecoveryReviewAdoption):
            return selected
        _, receipt = selected
        revision = receipt["Revision"]
        run_id = int(receipt["Validator-Run"])
        commit = source_read(repository, token, f"commits/{revision}")
        human = source_read(repository, token, "issues/comments/6313995887")
        events = _paged_list(repository, token, "issues/322/timeline", read=source_read)
        validator = source_read(repository, token, f"actions/runs/{run_id}")
        jobs = source_read(repository, token, f"actions/runs/{run_id}/jobs?per_page=100")
        if (
            not isinstance(jobs, Mapping)
            or not isinstance(jobs.get("jobs"), list)
            or jobs.get("total_count") != len(jobs["jobs"])
        ):
            return unknown
        validate_jobs = [
            item
            for item in jobs["jobs"]
            if isinstance(item, Mapping) and item.get("name") == "validate"
        ]
        if len(validate_jobs) != 1:
            return unknown
        job = validate_jobs[0]
        job_id = _positive_int(job.get("id"))
        if job_id is None:
            return unknown
        log = log_read(repository, token, job_id)
        comparison = (
            {"status": "identical"}
            if revision == head_sha
            else source_read(repository, token, f"compare/{revision}...{head_sha}")
        )
        baseline_comparison = source_read(
            repository, token, f"compare/{receipt['Baseline']}...{revision}"
        )
        reviewed_blobs = _recovery_normative_blobs(repository, token, revision, read=source_read)
        current_blobs = (
            reviewed_blobs
            if revision == head_sha
            else _recovery_normative_blobs(repository, token, head_sha, read=source_read)
        )
        threads = thread_read(repository, token, 340)
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return unknown
    return qualify_recovery_openspec_review(
        repository=repository,
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=head_sha,
        approval_label_present=approval_label_present,
        reviews=reviews,
        commit=commit,
        original_human_comment=human,
        issue_comments=issue_comments,
        events=events,
        validator=validator,
        validator_job=job,
        validator_log=log,
        comparison=comparison,
        baseline_comparison=baseline_comparison,
        reviewed_blobs=reviewed_blobs,
        current_blobs=current_blobs,
        threads=threads,
    )


_ORIGINAL_322_REQUEST = 6019133874
_ORIGINAL_322_DECISION_DIGEST = "9c545558249285ec6d4fa632970dfa7157774d75bf2b6e46889e240a175cbd54"
_EXCEPTION_322_REQUEST = 6568245475
_EXCEPTION_322_DECISION_DIGEST = "2422cfdd6724d29db124b3e9770912c0d1ad3a3a1a6493f2f07ddd9c87f4fb50"
_EXCEPTION_322_HEAD = "ddd6b3f5a19b879e427aee313334aeab6a43a241"
_EXCEPTION_322_BRANCH = "agent/restore-no-work-idle-discovery-continuation-398"


def qualify_original_322_pre_formal(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    current_issue: Mapping[str, object],
    current_revision: str,
    read: GitHubReader,
    expected_request_id: int = _ORIGINAL_322_REQUEST,
    expected_decision_digest: str = _ORIGINAL_322_DECISION_DIGEST,
    expected_pr_number: int = 340,
    expected_pr_branch: str = "agent/report-materialization-postcondition-failure",
) -> RecoveryPreFormalQualification:
    """Qualify one formal-result-only correction from current GitHub facts.

    This is a read-only source gate, not a write authorization by itself.
    GitHubEffectAdapter still owns fresh CAS, deduplication and postconditions
    for each eventual effect. Historical checkpoint/materialization uncertainty
    and prior semantic-review-to-correction comparisons do not enter the
    predicate set of a *new*, formal-result-only operation. They remain
    historical facts; the current implementation review remains a separate
    successor Action and is not preemptively marked PASS here.
    """

    predicates: dict[str, RecoveryPredicate] = dict.fromkeys(("I", "R", "M", "S", "F"), "UNKNOWN")
    if (
        repository != "royhsu-work/investment-strategy"
        or source != WorkerRequest(322, "executor", "implement-change")
        or record.request_comment_id != expected_request_id
        or record.issue_number != 322
        or record.change != "restore-no-work-idle-discovery"
        or record.disposition != "ACCEPTED"
        or record.result_kind != "ready"
    ):
        predicates["I"] = "CONFLICT"
        return _recovery_predicate_result(predicates)
    matched = [
        item
        for item in issue_comments
        if is_github_actions_comment(item)
        and parse_application_decision(item.get("body")) == record
    ]
    # Past completed Action occurrences are history, not competing owners.
    # Only a new accepted write *after* this original acceptance would be a
    # competing unresolved application at its current frontier.
    original_time = _comment_time(matched[0]) if len(matched) == 1 else None
    other_accepted = [
        item
        for item in issue_comments
        if (decision := parse_application_decision(item.get("body"))) is not None
        and decision.disposition == "ACCEPTED"
        and decision.issue_number == 322
        and decision.request_comment_id != expected_request_id
        and original_time is not None
        and ((later_time := _comment_time(item)) is None or later_time >= original_time)
    ]
    if (
        len(matched) != 1
        or other_accepted
        or (
            _accepted_decision_sha256(record, issue_comments) != expected_decision_digest
            or _application_worker_for_record(record, source) is None
        )
    ):
        predicates["I"] = "CONFLICT"
    else:
        predicates["I"] = "COMPLETE"

    observation = normalize_github_issue(current_issue)
    labels = current_issue.get("labels")
    approval_present = isinstance(labels, list) and any(
        isinstance(item, Mapping) and item.get("name") == "human:approved" for item in labels
    )
    if observation is None or not observation.authoritative:
        predicates["R"] = "UNKNOWN"
    elif (
        observation.issue_number != 322
        or observation.change != record.change
        or observation.state != "open"
        or not approval_present
        or observation.routing
        not in {("executor", "implement-change"), ("reviewer", "review-implementation")}
    ):
        predicates["R"] = "CONFLICT"
    else:
        try:
            worker = _application_worker_for_record(record, source)
            successor = (
                None
                if worker is None
                else next_action(worker.typed_result.action, worker.typed_result.result)
            )
            predicates["R"] = (
                "COMPLETE" if successor == ModelAction.REVIEW_IMPLEMENTATION else "CONFLICT"
            )
        except (TypeError, ValueError):
            predicates["R"] = "CONFLICT"

    pr = read(repository, token, f"pulls/{expected_pr_number}")
    head_sha: str | None = None
    if not isinstance(pr, Mapping):
        predicates["M"] = "UNKNOWN"
    else:
        head = pr.get("head")
        base = pr.get("base")
        head_repo = head.get("repo") if isinstance(head, Mapping) else None
        base_repo = base.get("repo") if isinstance(base, Mapping) else None
        head_sha = head.get("sha") if isinstance(head, Mapping) else None
        head_ref = head.get("ref") if isinstance(head, Mapping) else None
        open_carrier = pr.get("state") == "open" and pr.get("merged") is not True
        merged_carrier = pr.get("state") == "closed" and pr.get("merged") is True
        if (
            pr.get("number") != expected_pr_number
            or not (open_carrier or merged_carrier)
            or pr.get("draft") is not False
            or not isinstance(head_sha, str)
            or _SHA.fullmatch(head_sha) is None
            or head_ref != expected_pr_branch
            or not isinstance(head_repo, Mapping)
            or head_repo.get("full_name") != repository
            or not isinstance(base_repo, Mapping)
            or base_repo.get("full_name") != repository
            or (base.get("ref") if isinstance(base, Mapping) else None) != "main"
        ):
            predicates["M"] = "CONFLICT"
        else:
            carrier_qualified = False
            if open_carrier:
                live_ref = read(repository, token, f"git/ref/heads/{head_ref}")
                ref_object = live_ref.get("object") if isinstance(live_ref, Mapping) else None
                if not isinstance(ref_object, Mapping):
                    predicates["M"] = "UNKNOWN"
                elif ref_object.get("sha") != head_sha:
                    predicates["M"] = "CONFLICT"
                else:
                    carrier_qualified = True
            else:
                merge_sha = pr.get("merge_commit_sha")
                merged_at = pr.get("merged_at")
                if (
                    not isinstance(merge_sha, str)
                    or _SHA.fullmatch(merge_sha) is None
                    or not isinstance(merged_at, str)
                    or not merged_at.strip()
                ):
                    predicates["M"] = "UNKNOWN"
                else:
                    merged_commit = read(repository, token, f"git/commits/{merge_sha}")
                    lineage = read(repository, token, f"compare/{merge_sha}...{current_revision}")
                    parents = (
                        merged_commit.get("parents") if isinstance(merged_commit, Mapping) else None
                    )
                    comparison_base = (
                        lineage.get("base_commit") if isinstance(lineage, Mapping) else None
                    )
                    if (
                        not isinstance(merged_commit, Mapping)
                        or not isinstance(parents, list)
                        or not isinstance(lineage, Mapping)
                    ):
                        predicates["M"] = "UNKNOWN"
                    elif (
                        merged_commit.get("sha") != merge_sha
                        or len(parents) != 2
                        or not all(isinstance(parent, Mapping) for parent in parents)
                        or not isinstance(parents[0].get("sha"), str)
                        or _SHA.fullmatch(parents[0]["sha"]) is None
                        or parents[0]["sha"] == head_sha
                        or parents[1].get("sha") != head_sha
                        or lineage.get("status") not in {"identical", "ahead"}
                        or lineage.get("behind_by") != 0
                        or not isinstance(comparison_base, Mapping)
                        or comparison_base.get("sha") != merge_sha
                    ):
                        predicates["M"] = "CONFLICT"
                    else:
                        carrier_qualified = True
            task_path = f"openspec/changes/{record.change}/tasks.md"
            task_content = (
                read(repository, token, f"contents/{task_path}?ref={head_sha}")
                if carrier_qualified
                else None
            )
            if (
                not isinstance(task_content, Mapping)
                or task_content.get("encoding") != "base64"
                or not isinstance(task_content.get("content"), str)
                or not isinstance(task_content.get("sha"), str)
                or _SHA.fullmatch(task_content["sha"]) is None
            ):
                if predicates["M"] != "CONFLICT":
                    predicates["M"] = "UNKNOWN"
            else:
                try:
                    tasks = base64.b64decode(
                        task_content["content"].encode("ascii"), validate=False
                    ).decode("utf-8")
                except (UnicodeError, binascii.Error, ValueError):
                    predicates["M"] = "UNKNOWN"
                else:
                    predicates["M"] = _recovery_task_disposition(tasks)
                    if predicates["M"] == "COMPLETE":
                        # Current PR-head content is relevant to READY. The
                        # historical reviewed-R -> H diff is not: this new
                        # operation writes only a formal result and routing.
                        head_commit = read(repository, token, f"git/commits/{head_sha}")
                        head_tree = (
                            head_commit.get("tree") if isinstance(head_commit, Mapping) else None
                        )
                        tree_sha = head_tree.get("sha") if isinstance(head_tree, Mapping) else None
                        if not isinstance(tree_sha, str) or _SHA.fullmatch(tree_sha) is None:
                            predicates["M"] = "UNKNOWN"
                        else:
                            listing = read(repository, token, f"git/trees/{tree_sha}?recursive=1")
                            if (
                                not isinstance(listing, Mapping)
                                or listing.get("truncated") is not False
                                or not isinstance(listing.get("tree"), list)
                            ):
                                predicates["M"] = "UNKNOWN"
                            else:
                                blobs: dict[str, str] = {}
                                for item in listing["tree"]:
                                    if not isinstance(item, Mapping):
                                        predicates["M"] = "UNKNOWN"
                                        break
                                    path, sha = item.get("path"), item.get("sha")
                                    if item.get("type") == "blob" and isinstance(path, str):
                                        if (
                                            path in blobs
                                            or not isinstance(sha, str)
                                            or _SHA.fullmatch(sha) is None
                                        ):
                                            predicates["M"] = "CONFLICT"
                                            break
                                        blobs[path] = sha
                                if predicates["M"] == "COMPLETE":
                                    if blobs.get(task_path) != task_content["sha"]:
                                        predicates["M"] = "CONFLICT"
                                    elif not _RECOVERY_NECESSARY_EXECUTABLE_FILES.issubset(blobs):
                                        predicates["M"] = "INCOMPLETE"

    # The original two-effect envelope is never replayed by this entry. Its
    # unobserved historical checkpoint does not classify a proposed new
    # *formal-result-only* write. A competing accepted owner remains unsafe.
    predicates["S"] = "CONFLICT" if other_accepted else "COMPLETE"

    formal = [
        item
        for item in issue_comments
        if is_github_actions_comment(item)
        and isinstance(item.get("body"), str)
        and cast(str, item["body"]).splitlines()[:1] == ["ACTION_RESULT"]
        and ((f"application:{expected_request_id}:322:") in cast(str, item["body"]))
    ]
    # Zero is the lawful pre-write state. A previously persisted record must
    # be qualified through the ordinary _formal_consequence owner, not
    # blindly counted as a successful recovery write.
    if len(formal) > 1:
        predicates["F"] = "CONFLICT"
    elif not formal:
        predicates["F"] = "COMPLETE"
    else:
        event = parse_formal_result(formal[0], current_revision=current_revision)
        predicates["F"] = (
            "COMPLETE"
            if event is not None
            and event.valid
            and event.issue_number == 322
            and event.role == "executor"
            and event.action == "implement-change"
            and event.change == record.change
            and event.result_kind == "ready"
            and isinstance(event.application_correlation, str)
            and event.application_correlation.startswith(
                f"application:{expected_request_id}:322:{record.change}:"
                "executor:implement-change:ready:"
            )
            else "CONFLICT"
        )
    if (
        observation is not None
        and observation.routing == ("reviewer", "review-implementation")
        and (len(formal) != 1 or predicates["F"] != "COMPLETE")
    ):
        predicates["R"] = "CONFLICT"
    return _recovery_predicate_result(predicates)


def apply_original_322_recovery_exit(
    repository: str,
    token: str,
    *,
    current_revision: str,
    read: GitHubReader | None = None,
    effect_apply: Callable[..., tuple[object, ApplyResult]] = run_guarded_effect_application,
    request_id: int = _ORIGINAL_322_REQUEST,
    decision_digest: str = _ORIGINAL_322_DECISION_DIGEST,
    carrier_pr: int = 340,
    carrier_branch: str = "agent/report-materialization-postcondition-failure",
    prequalified_accepted_head: str | None = None,
) -> ApplicationCompletion:
    """One existing application-owned correction, never a second semantic Action.

    The only new effects are the canonical formal projection and the
    Action-model-derived successor. The obsolete six-file materialization and
    checkpoint are retained as historical UNKNOWN and are never replayed.
    """

    source_read = _github_json if read is None else read
    source = WorkerRequest(322, "executor", "implement-change")
    try:
        first = _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        )
        second = _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        )
        if first != second:
            raise RuntimeError("recovery comment enumeration changed")
        issue = source_read(repository, token, "issues/322")
        if not isinstance(issue, Mapping):
            raise RuntimeError("recovery current Issue unavailable")
        decisions = [
            record
            for item in second
            if is_github_actions_comment(item)
            and (record := parse_application_decision(item.get("body"))) is not None
            and record.request_comment_id == request_id
            and record.disposition == "ACCEPTED"
        ]
        if len(decisions) != 1:
            raise RuntimeError("original accepted application identity is not unique")
        record = decisions[0]
        if (
            _authorization_ancestry(
                repository,
                token,
                authorization_revision=record.authorization_revision,
                current_revision=current_revision,
                read=source_read,
            )
            is None
        ):
            raise RuntimeError("original authorization ancestry unavailable")
        evidence = qualify_original_322_pre_formal(
            repository=repository,
            token=token,
            source=source,
            record=record,
            issue_comments=second,
            current_issue=issue,
            current_revision=current_revision,
            read=source_read,
            expected_request_id=request_id,
            expected_decision_digest=decision_digest,
            expected_pr_number=carrier_pr,
            expected_pr_branch=carrier_branch,
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return ApplicationCompletion(
            "INVALID", "recovery-exit-authoritative-source-unavailable", request_id
        )
    if evidence.disposition != "COMPLETE":
        return ApplicationCompletion(
            "INVALID",
            f"recovery-exit-{evidence.disposition.lower()}-"
            + ",".join(evidence.blocking_predicates),
            request_id,
        )
    current_observation = normalize_github_issue(issue)
    if current_observation is None:
        return ApplicationCompletion("INVALID", "recovery-exit-frontier-unknown")
    if current_observation.routing == ("reviewer", "review-implementation"):
        # Only the already-proven formal result and successor may be observed;
        # this path performs zero writes after an ambiguous/lost response.
        return ApplicationCompletion(
            "COMPLETE", "recovery-exit-existing-formal-successor", request_id
        )
    if current_observation.routing != ("executor", "implement-change"):
        return ApplicationCompletion("INVALID", "recovery-exit-frontier-conflict")

    already_formal = any(
        isinstance(item.get("body"), str)
        and cast(str, item["body"]).splitlines()[:1] == ["ACTION_RESULT"]
        and f"application:{request_id}:322:" in cast(str, item["body"])
        for item in second
    )
    prior_formal_correlation = None
    if already_formal:
        events = [
            event
            for item in second
            if (event := parse_formal_result(item, current_revision=current_revision)) is not None
            and event.valid
            and isinstance(event.application_correlation, str)
            and event.application_correlation.startswith(
                f"application:{request_id}:322:{record.change}:executor:implement-change:ready:"
            )
        ]
        if len(events) != 1:
            return ApplicationCompletion("INVALID", "recovery-exit-formal-correlation-conflict")
        prior_formal_correlation = events[0].application_correlation

    # The review gate for the maintenance repair is distinct from the
    # immutable implementation materialization of the accepted request.
    # Its PR HEAD must never become the READY work-product revision.
    try:
        materializations = _materialization_effects(
            record.raw_worker_result, source, change=record.change
        )
        if len(materializations) != 1:
            raise RuntimeError("accepted implementation materialization is not unique")
        materialization = find_materialization_payload(materializations[0], source)
        if (
            materialization is None
            or materialization.change != record.change
            or materialization.pr_number is None
        ):
            raise RuntimeError("accepted implementation PR is incomplete")
        if prequalified_accepted_head is not None:
            # #322's immutable accepted commit is proven by the caller's
            # seven-file Git witness. A later unrelated main advance is NOT
            # a reason to rewrite PR #408 before emitting READY: freshness
            # reconciliation belongs to the subsequent review/merge Action.
            if (
                request_id != _EXCEPTION_322_REQUEST
                or carrier_pr != 408
                or carrier_branch != _EXCEPTION_322_BRANCH
                or prequalified_accepted_head != _EXCEPTION_322_HEAD
                or materialization.pr_number != 408
                or materialization.branch != _EXCEPTION_322_BRANCH
            ):
                raise RuntimeError("accepted exception identity mismatch")
            pr = source_read(repository, token, "pulls/408")
            head = pr.get("head") if isinstance(pr, Mapping) else None
            ref = source_read(repository, token, f"git/ref/heads/{_EXCEPTION_322_BRANCH}")
            ref_obj = ref.get("object") if isinstance(ref, Mapping) else None
            if (
                not isinstance(pr, Mapping)
                or pr.get("state") != "open"
                or pr.get("merged") is True
                or not isinstance(head, Mapping)
                or head.get("sha") != _EXCEPTION_322_HEAD
                or not isinstance(ref_obj, Mapping)
                or ref_obj.get("sha") != _EXCEPTION_322_HEAD
            ):
                raise RuntimeError("accepted exception carrier changed")
            head_sha = _EXCEPTION_322_HEAD
        else:
            carrier = qualify_implementation_carrier(
                repository=repository,
                token=token,
                source=source,
                change=record.change,
                pr_number=materialization.pr_number,
                current_revision=current_revision,
                read=source_read,
            )
            if carrier.disposition not in {"QUALIFIED", "HISTORICAL_MERGED"} or not isinstance(
                carrier.head_sha, str
            ):
                raise RuntimeError("accepted implementation PR is not qualified")
            head_sha = carrier.head_sha
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return ApplicationCompletion("INVALID", "recovery-exit-accepted-implementation-unavailable")
    try:
        worker = _application_worker_for_record(record, source)
        decoded = json.loads(record.raw_worker_result)
        if worker is None or not isinstance(decoded, dict):
            raise RuntimeError("original accepted worker unavailable")
        # Strip only obsolete physical effects from the application-owned
        # projection; the immutable accepted result and decision remain intact.
        decoded["requested_effects"] = []
        bounded_raw = json.dumps(decoded, sort_keys=True, separators=(",", ":"))
        application_raw = _application_owned_worker_result(
            bounded_raw,
            source=source,
            change=record.change,
            current_revision=current_revision,
            result_revision=head_sha,
            request_comment_id=record.request_comment_id,
        )
        if already_formal:
            # Formal POST may have succeeded before the route PATCH failed or
            # its response was lost. Reuse the already-qualified record and
            # ask the existing effect owner to apply *only* derived routing.
            # Never construct another comment with a new observation SHA.
            projected_formal = json.loads(application_raw)
            if not isinstance(projected_formal, dict):
                raise RuntimeError("formal-only recovery payload malformed")
            projected_formal["requested_effects"] = []
            application_raw = json.dumps(projected_formal, sort_keys=True, separators=(",", ":"))
        projected = parse_worker_result(application_raw, source, authorized_change=record.change)
        if (
            projected.typed_result.result.kind.value != "ready"
            or len(projected.requested_effects) != (0 if already_formal else 1)
            or (not already_formal and projected.requested_effects[0].kind != "issue-comment")
        ):
            raise RuntimeError("recovery correction projected non-formal effects")
        _, result = effect_apply(
            application_raw,
            source=source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            request_comment_id=record.request_comment_id,
            authorization_revision=record.authorization_revision,
            authorized_change=record.change,
            accepted_intent=True,
            original_322_recovery=True,
            pending_application_correlation=prior_formal_correlation,
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        # The GitHub effect adapter's idempotent read-before-write semantics
        # are still required on the next fresh recovery invocation.
        return ApplicationCompletion("INVALID", "recovery-exit-effect-unverified")
    if not result.applied:
        return ApplicationCompletion("INVALID", "recovery-exit-effect-not-applied")
    try:
        final_issue = source_read(repository, token, "issues/322")
        final_comments = _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        )
        if not isinstance(final_issue, Mapping):
            raise RuntimeError("recovery exit Issue postcondition unavailable")
        post = qualify_original_322_pre_formal(
            repository=repository,
            token=token,
            source=source,
            record=record,
            issue_comments=final_comments,
            current_issue=final_issue,
            current_revision=current_revision,
            read=source_read,
            expected_request_id=request_id,
            expected_decision_digest=decision_digest,
            expected_pr_number=carrier_pr,
            expected_pr_branch=carrier_branch,
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return ApplicationCompletion("INVALID", "recovery-exit-postcondition-unavailable")
    if post.disposition != "COMPLETE":
        return ApplicationCompletion("INVALID", "recovery-exit-postcondition-unqualified")
    observation = normalize_github_issue(final_issue)
    if observation is None or observation.routing != ("reviewer", "review-implementation"):
        return ApplicationCompletion("INVALID", "recovery-exit-successor-not-observed")
    return ApplicationCompletion("COMPLETE", "recovery-exit-formal-successor-observed")


def apply_one_time_322_exception(
    repository: str,
    token: str,
    *,
    current_revision: str,
    read: GitHubReader | None = None,
    write: Callable[..., object] | None = None,
    effect_apply: Callable[..., tuple[object, ApplyResult]] = run_guarded_effect_application,
) -> ApplicationCompletion:
    """Repair the exact Human-handoff interval, then reuse the shipped owner.

    The only permitted mutations are a fresh, bounded label correction and
    the original Application's real formal result plus derived successor.
    The accepted PR, materialization and task checkpoint are read-only.
    """

    source_read = _github_json if read is None else read
    source_write = _application_github_json if write is None else write

    def fail(reason: str) -> ApplicationCompletion:
        return ApplicationCompletion("INVALID", f"exception-322-{reason}", _EXCEPTION_322_REQUEST)

    source = WorkerRequest(322, "executor", "implement-change")
    try:
        comments = _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        )
        if comments != _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        ):
            return fail("comment-snapshot-changed")
        issue = source_read(repository, token, "issues/322")
        observation = normalize_github_issue(issue) if isinstance(issue, Mapping) else None
        labels = issue.get("labels") if isinstance(issue, Mapping) else None
        names = (
            [item.get("name") for item in labels if isinstance(item, Mapping)]
            if isinstance(labels, list)
            else []
        )
        if (
            repository != "royhsu-work/investment-strategy"
            or observation is None
            or not observation.authoritative
            or observation.issue_number != 322
            or observation.change != "restore-no-work-idle-discovery"
            or observation.state != "open"
            or observation.routing
            not in {
                ("lead", "resolve-question"),
                ("executor", "implement-change"),
                ("reviewer", "review-implementation"),
            }
            or "human:approved" not in names
        ):
            return fail("source-not-qualified")
        accepted = [
            (index, record)
            for index, item in enumerate(comments)
            if is_github_actions_comment(item)
            and (record := parse_application_decision(item.get("body"))) is not None
            and record.disposition == "ACCEPTED"
            and record.issue_number == 322
        ]
        exact = [
            (index, record)
            for index, record in accepted
            if record.request_comment_id == _EXCEPTION_322_REQUEST
        ]
        if len(exact) != 1 or any(index > exact[0][0] for index, _ in accepted):
            return fail("accepted-owner-not-unique")
        record = exact[0][1]
        if (
            _accepted_decision_sha256(record, comments) != _EXCEPTION_322_DECISION_DIGEST
            or _application_worker_for_record(record, source) is None
            or _authorization_ancestry(
                repository,
                token,
                authorization_revision=record.authorization_revision,
                current_revision=current_revision,
                read=source_read,
            )
            is None
        ):
            return fail("accepted-intent-unqualified")
        handoff = [item for item in comments if item.get("id") == 6569195457]
        if (
            len(handoff) != 1
            or not isinstance(handoff[0].get("user"), Mapping)
            or cast(Mapping[str, object], handoff[0]["user"]).get("login") != "royhsu-work"
            or not isinstance(handoff[0].get("body"), str)
            or "一次性 Lead 接管紀錄" not in cast(str, handoff[0]["body"])
        ):
            return fail("human-handoff-unqualified")
        predecessor = [item for item in comments if item.get("id") == 6567424875]
        predecessor_event = (
            parse_formal_result(predecessor[0], current_revision=current_revision)
            if len(predecessor) == 1 and is_github_actions_comment(predecessor[0])
            else None
        )
        if (
            predecessor_event is None
            or not predecessor_event.valid
            or (predecessor_event.role, predecessor_event.action, predecessor_event.result_kind)
            != ("reviewer", "review-implementation", "findings")
            or predecessor_event.successor != ("executor", "implement-change")
            or any(
                item.get("id") != 6567424875
                and isinstance(item.get("id"), int)
                and cast(int, item["id"]) > 6567424875
                and is_github_actions_comment(item)
                and (event := parse_formal_result(item, current_revision=current_revision))
                is not None
                and event.valid
                and not (
                    event.application_correlation is not None
                    and event.application_correlation.startswith(
                        f"application:{_EXCEPTION_322_REQUEST}:322:{record.change}:executor:implement-change:ready:"
                    )
                )
                for item in comments
            )
        ):
            return fail("formal-predecessor-conflict")
        effects = _materialization_effects(record.raw_worker_result, source, change=record.change)
        materialization = (
            find_materialization_payload(effects[0], source) if len(effects) == 1 else None
        )
        if (
            materialization is None
            or materialization.pr_number != 408
            or materialization.branch != _EXCEPTION_322_BRANCH
            or len(materialization.files) != 7
        ):
            return fail("accepted-manifest-unqualified")
        pr = source_read(repository, token, "pulls/408")
        head = pr.get("head") if isinstance(pr, Mapping) else None
        base = pr.get("base") if isinstance(pr, Mapping) else None
        ref = source_read(repository, token, f"git/ref/heads/{_EXCEPTION_322_BRANCH}")
        obj = ref.get("object") if isinstance(ref, Mapping) else None
        if (
            not isinstance(pr, Mapping)
            or pr.get("number") != 408
            or pr.get("state") != "open"
            or pr.get("draft") is not False
            or pr.get("merged") is True
            or not isinstance(head, Mapping)
            or head.get("sha") != _EXCEPTION_322_HEAD
            or head.get("ref") != _EXCEPTION_322_BRANCH
            or not isinstance(head.get("repo"), Mapping)
            or head["repo"].get("full_name") != repository
            or not isinstance(base, Mapping)
            or base.get("ref") != "main"
            or not isinstance(obj, Mapping)
            or obj.get("sha") != _EXCEPTION_322_HEAD
            or _proof_witness(
                materialization,
                repository=repository,
                token=token,
                revision=_EXCEPTION_322_HEAD,
                current_revision=current_revision,
            )
            != _EXCEPTION_322_HEAD
        ):
            return fail("accepted-git-witness-unqualified")
        if observation.routing == ("lead", "resolve-question"):
            if source_read(repository, token, "issues/322") != issue:
                return fail("source-changed-before-label")
            corrected = [
                name for name in names if isinstance(name, str) and not name.startswith("action:")
            ]
            source_write(
                repository,
                token,
                "issues/322",
                method="PATCH",
                payload={"labels": [*corrected, "action:implement-change"]},
            )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return fail("authoritative-proof-unavailable")

    result = apply_original_322_recovery_exit(
        repository,
        token,
        current_revision=current_revision,
        read=source_read,
        effect_apply=effect_apply,
        request_id=_EXCEPTION_322_REQUEST,
        decision_digest=_EXCEPTION_322_DECISION_DIGEST,
        carrier_pr=408,
        carrier_branch=_EXCEPTION_322_BRANCH,
        prequalified_accepted_head=_EXCEPTION_322_HEAD,
    )
    if result.state != "COMPLETE":
        return result
    try:
        final_issue = source_read(repository, token, "issues/322")
        final_comments = _paged_list(
            repository, token, "issues/322/comments?sort=created&direction=asc", read=source_read
        )
        timeline = _paged_list(repository, token, "issues/322/timeline", read=source_read)
        frontier, qualified = _derive_frontier(
            repository=repository,
            token=token,
            source=WorkerRequest(322, "reviewer", "review-implementation"),
            current_issue=cast(Mapping[str, object], final_issue),
            issue_comments=final_comments,
            lifecycle_events=timeline,
            current_revision=current_revision,
            read=source_read,
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return fail("frontier-proof-unavailable")
    if (
        not qualified
        or frontier is None
        or not isinstance(frontier.event, FormalLifecycleEvent)
        or not isinstance(frontier.event.application_correlation, str)
        or not frontier.event.application_correlation.startswith(
            f"application:{_EXCEPTION_322_REQUEST}:322:restore-no-work-idle-discovery:executor:implement-change:ready:"
        )
    ):
        return fail("reviewer-frontier-not-qualified")
    return ApplicationCompletion(
        "COMPLETE", "exception-322-formal-reviewer-qualified", _EXCEPTION_322_REQUEST
    )


PreacceptClassification = Literal[
    "ACCEPTED",
    "LIVE_PREACCEPT",
    "TERMINAL_NO_ACCEPT",
    "NEEDS_REPAIR",
    "REJECTED",
    "INVALID",
    "UNKNOWN",
]


@dataclass(frozen=True)
class _IngressCandidate:
    request_comment_id: int
    body: str | None
    created_at: str | None
    authorization_revision: str | None
    request: ApplicationRequest | None


GitHubReader = Callable[[str, str, str], object | None]


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _positive_int_string(value: str) -> int | None:
    if not value.isdigit() or value.startswith("0"):
        return None
    parsed = int(value)
    return parsed if parsed > 0 else None


def _valid_reason(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and "\n" not in value
        and len(value) <= _MAX_REASON_LENGTH
    )


def parse_dispatch_request(body: str) -> DispatchRequest | None:
    from investment_strategy.scheduled_agent_wire import DISPATCH_REQUEST_WIRE

    fields = DISPATCH_REQUEST_WIRE.parse(body)
    return None if fields is None else DispatchRequest(requested_at=fields["Requested-At"])


def render_dispatch_request(request: DispatchRequest) -> str:
    """Emit the two-field dispatch wire accepted by its production parser."""

    from investment_strategy.scheduled_agent_wire import DISPATCH_REQUEST_WIRE

    body = DISPATCH_REQUEST_WIRE.render({"Requested-At": request.requested_at})
    if parse_dispatch_request(body) != request:
        raise ValueError("dispatch request renderer/parser contract mismatch")
    return body


def render_dispatch_run_name(request_comment_id: int) -> str:
    if request_comment_id <= 0:
        raise ValueError("request_comment_id must be positive")
    return f"{RUN_NAME_PREFIX}{request_comment_id}"


def parse_dispatch_run_name(run_name: str) -> int | None:
    if not run_name.startswith(RUN_NAME_PREFIX):
        return None
    raw = run_name[len(RUN_NAME_PREFIX) :]
    try:
        parsed = int(raw)
    except ValueError:
        return None
    return parsed if parsed > 0 and str(parsed) == raw else None


def render_application_run_name(request_comment_id: int) -> str:
    if request_comment_id <= 0:
        raise ValueError("request_comment_id must be positive")
    return f"{APPLICATION_RUN_NAME_PREFIX}{request_comment_id}"


def parse_application_run_name(run_name: str) -> int | None:
    if not run_name.startswith(APPLICATION_RUN_NAME_PREFIX):
        return None
    raw = run_name[len(APPLICATION_RUN_NAME_PREFIX) :]
    try:
        parsed = int(raw)
    except ValueError:
        return None
    return parsed if parsed > 0 and str(parsed) == raw else None


def _github_json(
    repository: str, token: str, api_path: str, *, allow_not_found: bool = False
) -> object | None:
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        github_repository_api_url(repository, api_path),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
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
    return None if not raw else json.loads(raw.decode("utf-8"))


def _paged_list(
    repository: str,
    token: str,
    api_path: str,
    *,
    read: GitHubReader,
) -> tuple[Mapping[str, object], ...]:
    return github_paginated_mappings(
        repository,
        token,
        api_path,
        read=read,
        incomplete_error="application completion evidence list is incomplete",
        malformed_error="application completion evidence list is malformed",
    )


def _issue_comment_census_matches(
    issue: Mapping[str, object],
    comments: tuple[Mapping[str, object], ...],
    *,
    expected_number: int | None = None,
) -> bool:
    """Match the authoritative Issue's exact complete comment identity census."""
    count = issue.get("comments")
    ids = {_positive_int(comment.get("id")) for comment in comments}
    return (
        type(count) is int
        and count == len(comments) == len(ids)
        and None not in ids
        and (expected_number is None or _positive_int(issue.get("number")) == expected_number)
    )


def _runtime_shard_comments(
    repository: str,
    token: str,
    *,
    runtime_shard_issue_number: int,
    source_issue_number: int,
    source_issue_comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
) -> tuple[Mapping[str, object], ...]:
    """Read complete dispatch evidence from the current runtime shard."""

    if _positive_int(runtime_shard_issue_number) is None:
        raise ValueError("runtime shard issue number is invalid")
    if runtime_shard_issue_number == source_issue_number:
        return source_issue_comments
    return _paged_list(
        repository,
        token,
        f"issues/{runtime_shard_issue_number}/comments?sort=created&direction=asc",
        read=read,
    )


def _comment_time(comment: Mapping[str, object]) -> str | None:
    value = comment.get("created_at")
    return value if isinstance(value, str) and value else None


def _trusted_connector_comment(comment: Mapping[str, object], owner: str) -> bool:
    return github_comment_has_app_provenance(
        comment, actor=owner, app_slug=_CHATGPT_CONNECTOR_APP_SLUG
    )


def _completion_source(
    preflight: DispatchPreflight,
    decision: DispatchDecision,
) -> WorkerRequest | None:
    if (
        decision.disposition == "AUTHORIZE"
        and decision.selected_issue_id is not None
        and decision.selected_routing is not None
    ):
        role, action = decision.selected_routing
        return WorkerRequest(decision.selected_issue_id, role, action)
    candidate = pending_continuation_candidate(preflight)
    if candidate is None or candidate.routing is None:
        return None
    role, action = candidate.routing
    return WorkerRequest(candidate.issue_number, role, action)


def _formal_result_records(
    comments: tuple[Mapping[str, object], ...],
) -> tuple[tuple[str, str], ...]:
    records: list[tuple[str, str]] = []
    for comment in comments:
        if not is_github_actions_comment(comment):
            continue
        body = comment.get("body")
        created_at = _comment_time(comment)
        if not isinstance(body, str) or created_at is None:
            continue
        marker = body.splitlines()[:1]
        if not marker or marker[0].removeprefix("## ").strip() not in _FORMAL_RESULT_MARKERS:
            continue
        records.append((created_at, body))
    return tuple(records)


def _carrier_change_matches_accepted_intent(
    record: ApplicationDecisionRecord, plan: CarrierPlan
) -> bool:
    """Bind a first Change carrier to the immutable materialization, not source `unset`."""

    if record.change != "unset":
        return plan.change == record.change
    if (
        record.role != "lead"
        or record.action != "propose-change"
        or plan.operation != "pull-request-create"
    ):
        return False

    source = WorkerRequest(record.issue_number, record.role, record.action)
    try:
        effects = _materialization_effects(record.raw_worker_result, source, change=record.change)
        if len(effects) != 1:
            return False
        materialization = find_materialization_payload(effects[0], source)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return (
        materialization is not None
        and materialization.expected_change == record.change
        and materialization.change == plan.change
        and plan.target.get("head_ref") == materialization.branch
        and plan.expected.get("head_ref") == materialization.branch
        and plan.requested.get("head") == materialization.branch
        and plan.expected_postcondition.get("head_ref") == materialization.branch
    )


def _single_run_artifact(payload: object, *, name: str) -> Mapping[str, object] | None:
    """Qualify a complete run inventory and at most one named Artifact."""

    inventory = github_run_artifact_inventory(payload)
    if inventory is None:
        raise ValueError("incomplete")
    matches = [item for item in inventory if item.get("name") == name]
    if len(matches) > 1:
        raise LookupError("multiple matching run artifacts")
    return matches[0] if matches else None


def _qualified_carrier_for_application_run(
    repository: str,
    token: str,
    request_comment_id: int,
    *,
    run: Mapping[str, object],
    run_id: int,
    run_attempt: int,
    job: QualifiedApplicationJob,
    record: ApplicationDecisionRecord,
    read: GitHubReader,
    upload_window: tuple[datetime, datetime] | None = None,
    artifact_reader: Callable[[str, str, str], bytes] | None = None,
) -> QualifiedCarrierPlan | None:
    """Recover one current-attempt carrier Artifact without replaying its producer."""

    artifacts_payload = read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100")
    try:
        artifact = _single_run_artifact(artifacts_payload, name="carrier-plan.json")
    except LookupError as exc:
        raise RuntimeError("application carrier artifact identity is ambiguous") from exc
    except ValueError as exc:
        raise RuntimeError("application carrier artifact listing is incomplete") from exc
    if artifact is None:
        return None

    if upload_window is not None:
        uploaded = _quality_time(artifact.get("created_at"))
        if uploaded is None or not upload_window[0] <= uploaded <= upload_window[1]:
            raise RuntimeError("application carrier Artifact is outside its native upload")
    steps = job.steps
    if steps is None:
        raise RuntimeError("application carrier job steps are incomplete")
    upload_steps = [
        conclusion for name, conclusion in steps if name == "Upload exact external carrier plan"
    ]
    if len(upload_steps) != 1:
        raise RuntimeError("application carrier upload step identity is ambiguous")
    upload_conclusion = upload_steps[0]
    if upload_conclusion == "skipped" and run_attempt > 1:
        return None
    if upload_conclusion != "success":
        raise RuntimeError("application carrier Artifact is not current-attempt evidence")

    identity = github_run_artifact_identity(
        artifact, run_id=run_id, run_head_sha=run.get("head_sha")
    )
    if identity is None:
        raise RuntimeError("application carrier Artifact identity is invalid")
    artifact_id, digest = identity

    download = read_github_artifact_bytes if artifact_reader is None else artifact_reader
    raw = download(repository, token, f"actions/artifacts/{artifact_id}/zip")
    if f"sha256:{hashlib.sha256(raw).hexdigest()}" != digest:
        raise RuntimeError("application carrier Artifact digest is invalid")
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("application carrier Artifact content is invalid") from exc
    try:
        plan = parse_carrier_plan_document(document)
    except ValueError as exc:
        raise RuntimeError("application carrier plan is invalid") from exc
    if (
        plan.repository != repository
        or plan.issue_number != record.issue_number
        or not _carrier_change_matches_accepted_intent(record, plan)
        or plan.action != record.action
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=record.authorization_revision,
            current_revision=plan.authorization_revision,
            read=read,
        )
        is None
    ):
        raise RuntimeError("application carrier plan does not match accepted intent")
    return QualifiedCarrierPlan(
        request_comment_id=request_comment_id,
        run_id=run_id,
        run_attempt=run_attempt,
        artifact_id=artifact_id,
        artifact_digest=digest,
        plan=plan,
    )


def _carrier_outcome_field(body: str, field: str) -> str | None:
    prefix = f"{field}: "
    for line in body.split("\n")[1:]:
        if line.startswith(prefix):
            return line[len(prefix) :]
    return None


def _carrier_precondition_shape_matches(expected: object, observed: object) -> bool:
    """Require the observation to carry exactly the plan's precondition fields."""

    if isinstance(expected, Mapping):
        if not isinstance(observed, Mapping) or set(expected) != set(observed):
            return False
        return all(
            _carrier_precondition_shape_matches(expected[key], observed[key]) for key in expected
        )
    if isinstance(expected, list):
        return (
            isinstance(observed, list)
            and len(expected) == len(observed)
            and all(
                _carrier_precondition_shape_matches(left, right)
                for left, right in zip(expected, observed, strict=True)
            )
        )
    return type(expected) is type(observed)


@dataclass(frozen=True)
class _CarrierTerminalReceipt:
    """An immutable report bound to the original Dispatch grant."""

    report: CarrierOutcomeReport
    created_at: datetime
    issue_url: str


@dataclass(frozen=True)
class _CarrierBaseRefusal(_CarrierTerminalReceipt):
    """One immutable exact observation, never authority to retry the old Plan."""

    observed_pr: Mapping[str, object]


def _carrier_outcome_status(
    *,
    recent_comments: tuple[Mapping[str, object], ...],
    owner: str,
    repository: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    recovery_artifact: ApplicationRecoveryArtifact,
    qualified_carrier: QualifiedCarrierPlan,
    on_base_refusal: Callable[[_CarrierBaseRefusal], None] | None = None,
    on_complete: Callable[[_CarrierTerminalReceipt], None] | None = None,
) -> tuple[Literal["NONE", "COMPLETE", "BLOCKED", "BASE_REFUSED"], str | None]:
    """Bind trusted carrier reports to the exact accepted and artifact lineage."""

    if (
        qualified_carrier.run_id != recovery_artifact.run_id
        or qualified_carrier.run_attempt != recovery_artifact.run_attempt
        or recovery_artifact.request_comment_id != record.request_comment_id
        or recovery_artifact.accepted_decision_sha256 != accepted_decision_sha256
    ):
        return "BLOCKED", "application-completion-carrier-outcome-invalid"
    try:
        expected_correlation = application_continuation_correlation(
            repository,
            source.issue_number,
            record.request_comment_id,
            accepted_decision_sha256,
            recovery_artifact.run_id,
            recovery_artifact.run_attempt,
            recovery_artifact.job_id,
            recovery_artifact.artifact_id,
            recovery_artifact.artifact_digest,
            recovery_artifact.failure_evidence_sha256,
            recovery_artifact.recovery_episode_sha256,
        )
    except ValueError:
        return "BLOCKED", "application-completion-carrier-outcome-invalid"

    expected_lineage_fields = {
        "Repository": repository,
        "Issue": str(source.issue_number),
        "Request-Comment": str(record.request_comment_id),
        "Accepted-Decision-SHA256": accepted_decision_sha256,
        "Continuation-Correlation": expected_correlation,
        "Predecessor-Run-ID": str(recovery_artifact.run_id),
        "Predecessor-Run-Attempt": str(recovery_artifact.run_attempt),
        "Predecessor-Job-ID": str(recovery_artifact.job_id),
        "Recovery-Artifact-ID": str(recovery_artifact.artifact_id),
        "Recovery-Artifact-Digest": recovery_artifact.artifact_digest,
        "Failure-Evidence-SHA256": recovery_artifact.failure_evidence_sha256,
        "Recovery-Episode-SHA256": recovery_artifact.recovery_episode_sha256,
        "Carrier-Artifact-ID": str(qualified_carrier.artifact_id),
        "Carrier-Artifact-Digest": qualified_carrier.artifact_digest,
    }
    matching: list[tuple[CarrierOutcomeReport, Mapping[str, object]]] = []
    for comment in recent_comments:
        if not _trusted_connector_comment(comment, owner):
            continue
        body = comment.get("body")
        if not isinstance(body, str) or body.split("\n", 1)[0] != "APPLICATION_CARRIER_OUTCOME":
            continue
        report = parse_carrier_outcome_report(body)
        raw_lineage_matches = all(
            _carrier_outcome_field(body, field) == expected
            for field, expected in expected_lineage_fields.items()
        )
        if report is None:
            if raw_lineage_matches:
                return "BLOCKED", "application-completion-carrier-outcome-invalid"
            continue
        exact_lineage = (
            report.repository == repository
            and report.issue_number == source.issue_number
            and report.request_comment_id == record.request_comment_id
            and report.accepted_decision_sha256 == accepted_decision_sha256
            and report.continuation_correlation == expected_correlation
            and report.predecessor_run_id == recovery_artifact.run_id
            and report.predecessor_run_attempt == recovery_artifact.run_attempt
            and report.predecessor_job_id == recovery_artifact.job_id
            and report.recovery_artifact_id == recovery_artifact.artifact_id
            and report.recovery_artifact_digest == recovery_artifact.artifact_digest
            and report.failure_evidence_sha256 == recovery_artifact.failure_evidence_sha256
            and report.recovery_episode_sha256 == recovery_artifact.recovery_episode_sha256
            and report.carrier_artifact_id == qualified_carrier.artifact_id
            and report.carrier_artifact_digest == qualified_carrier.artifact_digest
        )
        if not exact_lineage:
            continue
        if (
            report.plan_id != qualified_carrier.plan.plan_id
            or report.operation != qualified_carrier.plan.operation
        ):
            return "BLOCKED", "application-completion-carrier-outcome-plan-reused"
        expected_precondition_json = json.dumps(
            dict(qualified_carrier.plan.expected), sort_keys=True, separators=(",", ":")
        )
        observed_precondition = (
            None
            if report.observed_precondition_json is None
            else json.loads(report.observed_precondition_json)
        )
        observation_matches_status = (
            (
                report.precondition == "MATCH"
                and report.observed_precondition_json == expected_precondition_json
                and _carrier_precondition_shape_matches(
                    dict(qualified_carrier.plan.expected), observed_precondition
                )
            )
            or (
                report.precondition == "MISMATCH"
                and report.observed_precondition_json != expected_precondition_json
                and _carrier_precondition_shape_matches(
                    dict(qualified_carrier.plan.expected), observed_precondition
                )
            )
            or (
                report.precondition in {"UNKNOWN", "NOT_REQUIRED"}
                and report.observed_precondition_json is None
            )
        )
        if not observation_matches_status:
            return "BLOCKED", "application-completion-carrier-outcome-invalid"
        matching.append((report, comment))
    if not matching:
        return "NONE", None
    if len(matching) != 1:
        return "BLOCKED", "application-completion-carrier-outcome-ambiguous"
    report, comment = matching[0]
    if (
        on_base_refusal is not None
        and report.operation == "pull-request-merge"
        and (
            _quality_time(comment.get("created_at")) is None
            or comment.get("updated_at") != comment.get("created_at")
            or _positive_int(comment.get("id")) is None
        )
    ):
        return "BLOCKED", "application-completion-carrier-outcome-invalid"
    if (
        on_base_refusal is not None
        and report.operation in {"pull-request-head-update", "pull-request-merge"}
        and report.outcome == "REFUSED"
        and report.mutation_status == "NO_WRITE"
        and report.unfinished_boundary == "precondition-read"
        and report.observed_precondition_json is not None
        and (created_at := _quality_time(comment.get("created_at"))) is not None
        and comment.get("updated_at") == comment.get("created_at")
        and _positive_int(comment.get("id")) is not None
        and isinstance(issue_url := comment.get("issue_url"), str)
    ):
        expected = qualified_carrier.plan.expected
        observed = json.loads(report.observed_precondition_json)
        old_pr, new_pr = expected.get("pull_request"), observed.get("pull_request")
        if isinstance(old_pr, Mapping) and isinstance(new_pr, Mapping):
            old_base, new_base = old_pr.get("base"), new_pr.get("base")
            # For merge, the separately pinned integrated parent may have
            # advanced even when GitHub's cached PR base SHA is unchanged.
            matched_merge_refusal = (
                report.operation == "pull-request-merge"
                and report.postcondition == "INCOMPLETE"
                and (report.precondition, report.failure_code) == ("MATCH", "connector-refused")
                and observed == expected
            )
            base_only_mismatch = (
                (report.precondition, report.failure_code) == ("MISMATCH", "precondition-mismatch")
                and (
                    report.operation != "pull-request-merge" or report.postcondition == "INCOMPLETE"
                )
                and isinstance(old_base, Mapping)
                and isinstance(new_base, Mapping)
                and isinstance(sha := new_base.get("sha"), str)
                and _SHA.fullmatch(sha)
                and sha != old_base.get("sha")
                and observed
                == {**expected, "pull_request": {**old_pr, "base": {**old_base, "sha": sha}}}
            )
            if matched_merge_refusal or base_only_mismatch:
                on_base_refusal(_CarrierBaseRefusal(report, created_at, issue_url, new_pr))
                return "BASE_REFUSED", "application-completion-carrier-outcome-incomplete"
    if report.outcome != "COMPLETE" or report.postcondition != "COMPLETE":
        if (
            on_base_refusal is not None
            and report.operation == "pull-request-merge"
            and (report.mutation_status == "NO_WRITE")
        ):
            return "BLOCKED", "application-completion-carrier-outcome-no-write"
        return "BLOCKED", "application-completion-carrier-outcome-incomplete"
    if on_complete is not None:
        completed_at = _quality_time(comment.get("created_at"))
        runtime_url = comment.get("issue_url")
        if (
            completed_at is None
            or comment.get("updated_at") != comment.get("created_at")
            or _positive_int(comment.get("id")) is None
            or not isinstance(runtime_url, str)
        ):
            return "BLOCKED", "application-completion-carrier-outcome-invalid"
        on_complete(_CarrierTerminalReceipt(report, completed_at, runtime_url))
    return "COMPLETE", None


def _normal_merge_plan(plan: CarrierPlan) -> bool:
    return (
        plan.action in {"merge-implementation-pr", "merge-archive-pr"}
        and plan.operation == "pull-request-merge"
        and plan.requested.get("merge_method") == "merge"
    )


def _exact_implementation_merge_plan(plan: CarrierPlan) -> bool:
    return (
        _normal_merge_plan(plan)
        and plan.action == "merge-implementation-pr"
        and "merged_tree_sha" in plan.expected_postcondition
    )


def _merge_carrier_live_admission(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    qualified: QualifiedCarrierPlan,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str | None,
    default_branch: object,
    producer_completed_at: datetime | None,
    dispatch_boundary: int | None,
    read: GitHubReader,
    on_complete: Callable[[SettledMergeCarrier], None] | None = None,
) -> tuple[Literal["PENDING", "COMPLETE", "BASE_REFUSED", "BLOCKED"], _CarrierBaseRefusal | None]:
    """Settle an exact split merge before consuming the accepted intent again."""
    plan = qualified.plan
    number = _positive_int(plan.target.get("pull_request_number"))
    old_pr = plan.expected.get("pull_request")
    old_head = old_pr.get("head") if isinstance(old_pr, Mapping) else None
    old_base = old_pr.get("base") if isinstance(old_pr, Mapping) else None
    head = plan.requested.get("expected_head_sha")
    old_default = plan.authorization_revision
    post = plan.expected_postcondition
    reviewed_tree = post.get("merged_tree_sha")
    exact_tree = _exact_implementation_merge_plan(plan)
    evidence = recovery.document.get("failure_evidence")
    if (
        not _normal_merge_plan(plan)
        or (record.disposition, record.role, record.action, record.result_kind)
        != ("ACCEPTED", "executor", plan.action, "merged")
        or (plan.repository, plan.issue_number, plan.change)
        != (repository, record.issue_number, record.change)
        or qualified.request_comment_id != record.request_comment_id
        or not isinstance(evidence, Mapping)
        or _accepted_recovery_boundary(evidence) != "CARRIER"
        or evidence.get("carrier_plan_id") != plan.plan_id
        or number is None
        or not isinstance(old_pr, Mapping)
        or old_pr.get("number") != number
        or old_pr.get("state") != "open"
        or old_pr.get("merged") is not False
        or old_pr.get("draft") is not False
        or not isinstance(old_head, Mapping)
        or old_head.get("sha") != head
        or old_head.get("repo") != repository
        or not isinstance(old_base, Mapping)
        or old_base.get("repo") != repository
        or old_base.get("ref") != default_branch
        or not all(
            isinstance(value, str) and _SHA.fullmatch(value)
            for value in (head, old_default, current_revision)
        )
        or not isinstance(current_revision, str)
        or not isinstance(default_branch, str)
        or not default_branch
        or post.get("pr") != number
        or post.get("state") != "closed"
        or post.get("merged") is not True
        or post.get("head_sha") != head
        or (
            exact_tree
            and (
                not isinstance(reviewed_tree, str)
                or not _SHA.fullmatch(reviewed_tree)
                or post.get("merged_parents") != [old_default, head]
            )
        )
        or (not exact_tree and ("merged_tree_sha" in post or "merged_parents" in post))
    ):
        return "BLOCKED", None

    refusals: list[_CarrierBaseRefusal] = []
    completions: list[_CarrierTerminalReceipt] = []
    outcome, reason = _carrier_outcome_status(
        recent_comments=comments,
        owner=repository.split("/", 1)[0],
        repository=repository,
        source=WorkerRequest(record.issue_number, record.role, record.action),
        record=record,
        accepted_decision_sha256=recovery.accepted_decision_sha256,
        recovery_artifact=recovery,
        qualified_carrier=qualified,
        on_base_refusal=refusals.append,
        on_complete=completions.append,
    )
    if outcome == "BLOCKED" and reason != "application-completion-carrier-outcome-incomplete":
        return "BLOCKED", None

    try:
        ref = read(repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}")
        referent = ref.get("object") if isinstance(ref, Mapping) else None
        if (
            not isinstance(ref, Mapping)
            or ref.get("ref") != f"refs/heads/{default_branch}"
            or not isinstance(referent, Mapping)
            or referent.get("type") != "commit"
            or referent.get("sha") != current_revision
        ):
            return "BLOCKED", None
        pr = read(repository, token, f"pulls/{number}")
        if not isinstance(pr, Mapping):
            return "BLOCKED", None
        live = carrier_pr_identity(pr)
        if live == old_pr and current_revision == old_default and outcome == "NONE":
            return "PENDING", None
        if (
            outcome != "BASE_REFUSED"
            and live.get("number") == number
            and live.get("head") == old_head
            and live.get("state") == "closed"
            and live.get("merged") is True
            and isinstance(live_base := live.get("base"), Mapping)
            and live_base.get("repo") == repository
            and live_base.get("ref") == default_branch
            and _quality_time(pr.get("merged_at")) is not None
            and isinstance(merged := pr.get("merge_commit_sha"), str)
            and _SHA.fullmatch(merged)
        ):
            commit = read(repository, token, f"git/commits/{merged}")
            # An older Plan has no reviewed full tree. In that case an
            # authenticated COMPLETE or independently reconstructed native
            # geometry proves the original consequence, not a fresh grant.
            if exact_tree:
                tree = reviewed_tree
            elif outcome == "COMPLETE":
                actual_tree = commit.get("tree") if isinstance(commit, Mapping) else None
                tree = actual_tree.get("sha") if isinstance(actual_tree, Mapping) else None
            else:
                tree = observe_ordinary_merge_tree(
                    repository,
                    token,
                    default=cast(str, old_default),
                    head=cast(str, head),
                    read=read,
                )
            if (
                exact_merge_commit_matches(
                    commit,
                    revision=merged,
                    default=old_default,
                    head=head,
                    tree=tree,
                )
                and (
                    "merge_commit_message" not in post
                    or (
                        isinstance(commit, Mapping)
                        and commit.get("message") == post["merge_commit_message"]
                    )
                )
                and _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=merged,
                    current_revision=current_revision,
                    read=read,
                )
                is not None
            ):
                if (
                    completions
                    and _merge_terminal_handoff_reason(
                        repository,
                        token,
                        recovery=recovery,
                        qualified=qualified,
                        receipt=completions[0],
                        runtime_comments=comments,
                        dispatch_boundary=dispatch_boundary,
                        default_branch=default_branch,
                        read=read,
                    )
                    is not None
                ):
                    return "BLOCKED", None
                if on_complete is not None:
                    # Preserve exact same M across the later effect guard;
                    # no reconstructed tree or receipt becomes a wire claim.
                    on_complete(SettledMergeCarrier(qualified, merged, cast(str, tree)))
                return "COMPLETE", None
            return "BLOCKED", None
        refusal = refusals[0] if refusals else None
        if (
            exact_tree
            and outcome == "BASE_REFUSED"
            and refusal is not None
            and producer_completed_at is not None
            and producer_completed_at < refusal.created_at
            and isinstance(live_base := live.get("base"), Mapping)
            and live == {**old_pr, "base": {**old_base, "sha": live_base.get("sha")}}
            and current_revision != old_default
            and _authorization_ancestry(
                repository,
                token,
                authorization_revision=old_default,
                current_revision=current_revision,
                read=read,
            )
            is not None
        ):
            return "BASE_REFUSED", refusal
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return "BLOCKED", None
    return "BLOCKED", None


def _dispatch_runs_for_request(
    repository: str,
    token: str,
    request_comment_id: int,
    *,
    read: GitHubReader,
) -> tuple[Mapping[str, object], ...] | None:
    """Read all bridge runs for one earlier transport comment."""

    runs = _complete_workflow_runs(repository, token, _DISPATCH_WORKFLOW, read=read)
    if runs is None:
        return None
    title = render_dispatch_run_name(request_comment_id)
    return tuple(run for run in runs if run.get("display_title") == title)


def _complete_workflow_runs(
    repository: str,
    token: str,
    workflow: str,
    *,
    read: GitHubReader,
    event: str = "issue_comment",
    head_sha: str | None = None,
    require_count: bool = False,
    verify_event_count: bool = False,
    on_refusal: Callable[[str], None] | None = None,
) -> tuple[Mapping[str, object], ...] | None:
    """Read one complete workflow-run history with a single counted-page proof.

    Exact-head searches require counted pages and confirmed event and head
    metadata. At the search cap, use the unfiltered history (which is not
    capped) and reapply the filters. Preserve the legacy issue-comment reader
    contract when no exact head is requested. Event-count verification also
    requires counted pages and reconciles the fallback with the filtered count.
    """

    def refuse(reason: str) -> None:
        if on_refusal is not None:
            on_refusal(reason)

    counted = require_count or verify_event_count
    path = f"actions/workflows/{quote(workflow, safe='')}/runs"

    def page(number: int, *, filtered: bool) -> Mapping[str, object] | None:
        params: dict[str, str | int] = {"per_page": 100, "page": number}
        if filtered:
            params = {"event": event, **params}
            if head_sha is not None:
                params["head_sha"] = head_sha
        payload = read(repository, token, f"{path}?{urlencode(params)}")
        if not isinstance(payload, Mapping) or not isinstance(payload.get("workflow_runs"), list):
            return None
        return payload

    first = page(1, filtered=True)
    if first is None:
        refuse("filtered-first-page-invalid")
        return None
    total_count = first.get("total_count")
    if total_count is not None and (type(total_count) is not int or total_count < 0):
        refuse("filtered-count-invalid")
        return None

    if type(total_count) is int:
        reported_count = total_count
        filtered = total_count < 1000 or (head_sha is None and not counted and total_count == 1000)
        if not filtered:
            unfiltered_first = page(1, filtered=False)
            if unfiltered_first is None:
                refuse("fallback-first-page-invalid")
                return None
            unfiltered_count = unfiltered_first.get("total_count")
            if type(unfiltered_count) is not int or unfiltered_count < total_count:
                refuse("fallback-count-invalid")
                return None
            first = unfiltered_first
            total_count = unfiltered_count

        # Both counted modes use the same complete-page, stable-count and
        # unique-run-ID qualification. The event proof differs only when the
        # GitHub search cap forces an unfiltered history.
        pages = max(1, (total_count + 99) // 100)

        def observations() -> Iterator[Mapping[str, object] | None]:
            with ThreadPoolExecutor(max_workers=min(8, pages)) as pool:
                if not verify_event_count:
                    # Preserve the other callers' existing acquisition behavior.
                    remaining = tuple(
                        pool.map(lambda n: page(n, filtered=filtered), range(2, pages + 1))
                    )
                    yield first
                    yield from remaining
                    return
                yield first
                # An invalid first page or batch is conclusive for this fold.
                # Don't issue later batches after that proof has already failed.
                for start in range(2, pages + 1, 8):
                    batch = range(start, min(start + 8, pages + 1))
                    yield from pool.map(lambda n: page(n, filtered=filtered), batch)

        runs: list[Mapping[str, object]] = []
        for index, payload in enumerate(observations()):
            if payload is None:
                refuse("page-invalid")
                return None
            page_count = payload.get("total_count")
            if page_count != total_count or (verify_event_count and type(page_count) is not int):
                refuse("page-count-mismatch")
                return None
            rows = payload.get("workflow_runs")
            if not isinstance(rows, list) or len(rows) != min(100, total_count - index * 100):
                refuse("page-size-mismatch")
                return None
            for run in rows:
                if (
                    not isinstance(run, Mapping)
                    or type(run.get("id")) is not int
                    or (not filtered and not isinstance(run.get("event"), str))
                    or (verify_event_count and filtered and run.get("event") != event)
                ):
                    refuse("run-row-invalid")
                    return None
                if head_sha is not None:
                    revision = run.get("head_sha")
                    if (
                        not isinstance(revision, str)
                        or _SHA.fullmatch(revision) is None
                        or (filtered and (revision != head_sha or run.get("event") != event))
                    ):
                        refuse("run-head-invalid")
                        return None
                runs.append(cast(Mapping[str, object], run))
        ids = [cast(int, run["id"]) for run in runs]
        if len(ids) != len(set(ids)):
            refuse("duplicate-run-id")
            return None
        if filtered:
            return tuple(runs)
        matching = tuple(
            run
            for run in runs
            if run.get("event") == event and (head_sha is None or run.get("head_sha") == head_sha)
        )
        if (head_sha is not None or verify_event_count) and (
            len(matching) < reported_count
            or (reported_count > 1000 and len(matching) != reported_count)
        ):
            refuse("event-count-mismatch")
            return None
        return matching

    if head_sha is not None or counted:
        refuse("filtered-count-missing")
        return None
    # Historical injected readers without total_count retain a bounded
    # short-page terminator; do not trust a filtered 1,000-result cap.
    legacy_runs: list[Mapping[str, object]] = []
    current = first
    number = 1
    while True:
        raw_runs = current["workflow_runs"]
        if not isinstance(raw_runs, list) or current.get("total_count") is not None:
            return None
        if any(not isinstance(run, Mapping) for run in raw_runs):
            return None
        legacy_runs.extend(cast(list[Mapping[str, object]], raw_runs))
        if len(raw_runs) < 100:
            return tuple(legacy_runs)
        if len(legacy_runs) >= 1000:
            return None
        number += 1
        next_page = page(number, filtered=True)
        if next_page is None:
            return None
        current = next_page


def read_native_quality_runs(
    repository: str,
    token: str,
    revision: str,
    *,
    read: GitHubReader = _github_json,
) -> tuple[Mapping[str, object], ...] | None:
    """Read push/PR candidates for one exact head before qualifying their jobs."""
    if _SHA.fullmatch(revision) is None:
        return None

    eligible: list[Mapping[str, object]] = []
    seen: set[int] = set()
    for event in ("push", "pull_request"):
        try:
            runs = _complete_workflow_runs(
                repository, token, _QUALITY_WORKFLOW, read=read, event=event, head_sha=revision
            )
        except (OSError, RuntimeError, ValueError):
            return None
        if runs is None:
            return None
        for run in runs:
            run_id = _positive_int(run.get("id"))
            run_repo = run.get("repository")
            head_repo = run.get("head_repository")
            origin = head_repo.get("full_name") if isinstance(head_repo, Mapping) else None
            if (
                run_id is None
                or run_id in seen
                or _positive_int(run.get("run_attempt")) is None
                or run.get("path") != f".github/workflows/{_QUALITY_WORKFLOW}"
                or not isinstance(run_repo, Mapping)
                or run_repo.get("full_name") != repository
                or not isinstance(origin, str)
                or not origin
            ):
                return None
            seen.add(run_id)
            if origin == repository:
                eligible.append(run)
    return tuple(eligible)


def read_native_quality_history(
    repository: str,
    token: str,
    revision: str,
    *,
    branch: str,
    workflow_blob: str,
    read: GitHubReader = _github_json,
    log_read: Callable[[str, str, int], str] = _github_job_log,
    verdict_before: datetime | None = None,
) -> tuple[NativeQualityAttempt, ...] | None:
    """Reconstruct all ordinary quality attempts for one qualified gate.

    Reruns cannot erase historical verdicts. Compare two complete inventories
    around the exact attempt reads; an intervening run or rerun requires fresh
    observation. An empty ordinary history alone does not authorize a call,
    since the existing bridge-call history must also be qualified.
    """
    if (
        not branch
        or branch != branch.strip()
        or _SHA.fullmatch(revision) is None
        or _SHA.fullmatch(workflow_blob) is None
    ):
        return None

    def snapshot() -> tuple[tuple[int, int, str, str, str | None], ...] | None:
        runs = read_native_quality_runs(repository, token, revision, read=read)
        if runs is None:
            return None
        rows: list[tuple[int, int, str, str, str | None]] = []
        for run in runs:
            observed_branch = run.get("head_branch")
            if not isinstance(observed_branch, str) or not observed_branch:
                return None
            if observed_branch != branch:
                continue
            run_id = _positive_int(run.get("id"))
            latest = _positive_int(run.get("run_attempt"))
            event = run.get("event")
            status, conclusion = run.get("status"), run.get("conclusion")
            if (
                run_id is None
                or latest is None
                or not isinstance(event, str)
                or event not in ("push", "pull_request")
                or not isinstance(status, str)
                or (conclusion is not None and not isinstance(conclusion, str))
            ):
                return None
            rows.append((run_id, latest, event, status, conclusion))
        return tuple(sorted(rows, key=lambda row: row[0]))

    def qualify(
        row: tuple[int, int, str, str, str | None], number: int
    ) -> NativeQualityAttempt | Literal[False] | None:
        run_id, latest, event, status, conclusion = row
        endpoint = f"actions/runs/{run_id}/attempts/{number}"
        try:
            observed = read(repository, token, endpoint)
        except (OSError, RuntimeError, TypeError, ValueError):
            observed = None
        if (
            number == latest
            and isinstance(observed, Mapping)
            and (observed.get("status"), observed.get("conclusion")) != (status, conclusion)
        ):
            return None

        began = ended = None
        timings: list[NativeQualityJobTiming] = []
        if verdict_before is not None:
            if not isinstance(observed, Mapping):
                return None
            began = _quality_attempt_started_at(observed, number)
            if began is None or began == verdict_before:
                return None
            if began > verdict_before:
                # This attempt was not yet present, not a later verdict
                # attributed to the acceptance being reconstructed.
                return False
            ended = _quality_time(observed.get("updated_at"))
            if (
                observed.get("status") != "completed"
                or ended is None
                or not began <= ended < verdict_before
            ):
                return None

        def exact_read(repo: str, credential: str, path: str) -> object:
            # Bind the classifier to the same exact source used for comparison,
            # not a second potentially different read of that attempt.
            if path == endpoint:
                return observed
            return read(repo, credential, path)

        attempt = read_native_quality_attempt(
            repository,
            token,
            revision=revision,
            branch=branch,
            workflow_blob=workflow_blob,
            run_id=run_id,
            run_attempt=number,
            event=event,
            read=exact_read,
            log_read=log_read,
            observe_terminal_job=timings.append if verdict_before is not None else None,
        )
        if verdict_before is not None and attempt.outcome != "NO_VERDICT":
            if len(timings) != 1 or began is None or ended is None:
                return None
            job_start = _quality_time(timings[0].started_at)
            job_end = _quality_time(timings[0].completed_at)
            if job_start is None or job_end is None or not began <= job_start <= job_end <= ended:
                return None
        if number < latest and attempt.outcome == "PENDING":
            return None
        return attempt

    first = snapshot()
    if first is None:
        return None
    attempts: list[NativeQualityAttempt] = []
    for row in first:
        for number in range(1, row[1] + 1):
            attempt = qualify(row, number)
            if attempt is None:
                return None
            if attempt is not False:
                attempts.append(attempt)
    return tuple(attempts) if snapshot() == first else None


_EvidenceReadValue = TypeVar("_EvidenceReadValue")


_QualityOutcome = Literal["PASS", "FAIL", "CONFLICT", "NO_VERDICT", "PENDING", "INDETERMINATE"]


@dataclass(frozen=True)
class NativeQualityObservation:
    """Invocation-local verification evidence; never semantic dispatch authority."""

    outcome: _QualityOutcome
    attempts: tuple[NativeQualityAttempt, ...] | None = None
    call: dict[str, str] | None = None
    # Static, log-only diagnostics; excluded from programmatic evidence equality.
    diagnostic: str | None = dataclasses.field(default=None, compare=False, repr=False)
    read_context: tuple[str, str, str] | None = dataclasses.field(
        default=None, compare=False, repr=False
    )
    read_detail: tuple[str, str, str, str] | None = dataclasses.field(
        default=None, compare=False, repr=False
    )


def _native_job_log_read_detail(
    repository: str, job_id: int, error: Exception, bucket: str
) -> tuple[str, str, str, str]:
    """Summarize only a known log read and its terminal HTTP response, if attributable."""
    if not isinstance(error, HTTPError):
        return str(job_id), "na", "unknown", bucket
    # Inspect only the actual fields of the existing exception. Never use
    # redirect headers or read or print the URL, body or exception text.
    fields = vars(error)
    code, url = fields.get("code"), fields.get("url")
    status = str(code) if type(code) is int and 100 <= code <= 599 else "na"
    hop = "unknown"
    if type(code) is int and 400 <= code <= 599 and type(url) is str:
        endpoint = github_repository_api_url(repository, f"actions/jobs/{job_id}/logs")
        if url == endpoint:
            hop = "api-endpoint"
        elif not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
            try:
                parts = urlsplit(url)
                if (
                    parts.scheme in ("http", "https")
                    and parts.hostname
                    and parts.port != 0
                    and parts.username is None
                    and parts.password is None
                    and not parts.fragment
                ):
                    hop = "redirect-download"
            except ValueError:
                pass
    return str(job_id), status, hop, "http-error"


def _quality_call_fields(
    repository: str,
    revision: str,
    definition: str,
    obligation: str,
    source_id: int,
    run_id: int,
    attempt: int,
) -> dict[str, str]:
    correlation = hashlib.sha256(
        f"{obligation}:{definition}:{source_id}:{run_id}:{attempt}".encode()
    ).hexdigest()
    return {
        "quality_obligation": obligation,
        "quality_target_repository": repository,
        "quality_target_revision": revision,
        "quality_definition_revision": definition,
        "quality_verification_correlation": correlation,
        "quality_source_comment_id": str(source_id),
        "quality_run_id": str(run_id),
        "quality_run_attempt": str(attempt),
        "quality_call": "true",
        "quality_result": "verification-obligation-pending",
    }


def _quality_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _quality_content_blob(
    repository: str, token: str, revision: str, path: str, *, read: GitHubReader
) -> str | None:
    file = read(repository, token, f"contents/{path}?{urlencode({'ref': revision})}")
    if not isinstance(file, Mapping) or file.get("type") != "file" or file.get("path") != path:
        return None
    sha = file.get("sha")
    return sha if isinstance(sha, str) and _SHA.fullmatch(sha) is not None else None


def _quality_workflow_blob(
    repository: str, token: str, revision: str, *, read: GitHubReader
) -> str | None:
    return _quality_content_blob(
        repository, token, revision, f".github/workflows/{_QUALITY_WORKFLOW}", read=read
    )


def _quality_dispatch_requests(
    repository: str, token: str, accepted_at: str, *, read: GitHubReader
) -> dict[int, str] | None:
    boundary = _quality_time(accepted_at)
    if boundary is None:
        return None
    query = urlencode({"sort": "created", "direction": "asc", "since": accepted_at})
    rows = _paged_list(repository, token, f"issues/comments?{query}", read=read)
    requests: dict[int, str] = {}
    for comment in rows:
        body = comment.get("body")
        if (
            not isinstance(body, str)
            or body.splitlines()[:1] != [REQUEST_MARKER]
            or not _trusted_connector_comment(comment, repository.split("/", 1)[0])
        ):
            continue
        stamp = _quality_time(comment.get("created_at"))
        if stamp is None or stamp == boundary:
            return None
        if stamp < boundary:
            continue
        source_id = _positive_int(comment.get("id"))
        issue_url = comment.get("issue_url")
        prefix = github_repository_api_url(repository, "issues/")
        if (
            source_id is None
            or source_id in requests
            or not isinstance(issue_url, str)
            or not issue_url.startswith(prefix)
            or comment.get("updated_at") != comment.get("created_at")
            or parse_dispatch_request(body) is None
        ):
            return None
        issue_id = _positive_int_string(issue_url.removeprefix(prefix))
        if issue_id is None:
            return None
        observed = read(repository, token, f"issues/comments/{source_id}")
        if (
            not isinstance(observed, Mapping)
            or not _trusted_connector_comment(observed, repository.split("/", 1)[0])
            or any(
                observed.get(key) != comment.get(key)
                for key in ("id", "body", "issue_url", "created_at", "updated_at")
            )
        ):
            return None
        issue = read(repository, token, f"issues/{issue_id}")
        if (
            not isinstance(issue, Mapping)
            or issue.get("number") != issue_id
            or not is_runtime_checkin_issue(issue)
        ):
            return None
        requests[source_id] = cast(str, comment["created_at"])
    return requests


def _quality_bridge_run(
    run: Mapping[str, object], repository: str, default_branch: str, source: int
) -> tuple[int, int, str, str, str | None] | None:
    run_id, attempt = _positive_int(run.get("id")), _positive_int(run.get("run_attempt"))
    repo, head = run.get("repository"), run.get("head_repository")
    definition, status, conclusion = run.get("head_sha"), run.get("status"), run.get("conclusion")
    if (
        run_id is None
        or attempt is None
        or not isinstance(repo, Mapping)
        or repo.get("full_name") != repository
        or not isinstance(head, Mapping)
        or head.get("full_name") != repository
        or run.get("event") != "issue_comment"
        or run.get("path") != f".github/workflows/{_DISPATCH_WORKFLOW}"
        or run.get("head_branch") != default_branch
        or run.get("display_title") != render_dispatch_run_name(source)
        or not isinstance(definition, str)
        or _SHA.fullmatch(definition) is None
        or not isinstance(status, str)
        or (conclusion is not None and not isinstance(conclusion, str))
    ):
        return None
    return run_id, attempt, definition, status, conclusion


# This exact audited workflow owns the native call for this occurrence.
# Its terminal skipped call and uploads, empty artifact inventory, and
# checked-out revision and no-plan log prove non-emission independently
# of which planner blob ran. They are not a Quality verdict.
_NO_EMISSION_WORKFLOW_BLOB = "f7f0cee6e03cfc14fb8f0c64c35bf2559d1e6252"
_NO_EMISSION_STEPS = {
    "Check out authoritative default branch": (2, "success"),
    "Record exact checked-out default-branch revision": (5, "success"),
    "Plan exact correlated machine dispatch decision": (6, "success"),
    "Upload qualified non-writing Runtime repair admission": (7, "skipped"),
    "Upload exact run-scoped machine dispatch result": (8, "skipped"),
}


def _quality_non_emission_log(log: str, definition: str) -> bool:
    lines = [re.sub(r"^\d{4}-\d\d-\d\dT\S+Z ", "", line) for line in log.splitlines()]
    checkout = [
        index
        for index, line in enumerate(lines)
        if line == "[command]/usr/bin/git log -1 --format=%H"
    ]
    handler = [
        index
        for index, line in enumerate(lines)
        if line.startswith(
            "##[group]Run uv run python -m investment_strategy.issue_comment_bridge "
        )
    ]
    revision = [
        (index, line.strip())
        for index, line in enumerate(lines)
        if line.strip().startswith("DEFAULT_BRANCH_REVISION:")
    ]
    plan = [
        (index, line) for index, line in enumerate(lines) if line.startswith("native_quality_plan=")
    ]
    return (
        len(checkout) == len(handler) == len(revision) == len(plan) == 1
        and lines[checkout[0] + 1 : checkout[0] + 2] == [definition]
        and checkout[0] + 1 < handler[0] < revision[0][0] < plan[0][0]
        and revision[0][1] == f"DEFAULT_BRANCH_REVISION: {definition}"
        and plan[0][1] == "native_quality_plan=none"
    )


def _quality_edited_non_emission(
    repository: str,
    token: str,
    *,
    source: int,
    comment: Mapping[str, object],
    issue_number: int,
    run: Mapping[str, object],
    row: tuple[int, int, str, str, str | None],
    current_revision: str,
    default_branch: str,
    verdict_before: datetime | None,
    read: GitHubReader,
    log_read: Callable[[str, str, int], str],
    allow_runtime_non_request: bool = False,
) -> str | None:
    """Qualify a stable native non-emission witness, never a Quality verdict."""
    run_id, attempt, definition, status, conclusion = row
    if attempt != 1 or (status, conclusion) != ("completed", "success"):
        return None
    times = ("created_at", "run_started_at", "updated_at")
    created, started, completed = (_quality_time(run.get(key)) for key in times)
    if (
        created is None
        or started is None
        or completed is None
        or not created <= started < completed
        or (verdict_before is not None and completed >= verdict_before)
    ):
        return None
    # Current Runtime identity is a veto, not historical source proof. The
    # physical producer's non-emission establishes what this occurrence did.
    issue = read(repository, token, f"issues/{issue_number}")
    if (
        not isinstance(issue, Mapping)
        or _positive_int(issue.get("number")) != issue_number
        or not isinstance(issue.get("title"), str)
        or not isinstance(issue.get("labels"), list)
        or (_looks_like_runtime_issue(issue) and not allow_runtime_non_request)
    ):
        return None
    raw = read(repository, token, f"actions/runs/{run_id}/attempts/1")
    if (
        not isinstance(raw, Mapping)
        or _quality_bridge_run(raw, repository, default_branch, source) != row
        or any(raw.get(key) != run.get(key) for key in (*times, "workflow_id"))
        or _positive_int(raw.get("workflow_id")) is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=definition,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return None
    if (
        _quality_content_blob(
            repository, token, definition, f".github/workflows/{_DISPATCH_WORKFLOW}", read=read
        )
        != _NO_EMISSION_WORKFLOW_BLOB
    ):
        return None
    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=attempt, read=read
    )
    if jobs is None or len(jobs) != 2:
        return None
    by_name = {job.get("name"): job for job in jobs if isinstance(job.get("name"), str)}
    if set(by_name) != {"bridge", "verify_quality"} or any(
        job.get("head_sha") != definition or job.get("status") != "completed" for job in jobs
    ):
        return None
    bridge, quality = by_name["bridge"], by_name["verify_quality"]
    steps = bridge.get("steps")
    if (
        bridge.get("conclusion") != "success"
        or quality.get("conclusion") != "skipped"
        or quality.get("steps") != []
        or not isinstance(steps, list)
        or any(not isinstance(step, Mapping) for step in steps)
    ):
        return None
    numbers = [_positive_int(step.get("number")) for step in steps]
    if None in numbers or len(set(numbers)) != len(steps):
        return None
    ordered = [
        step
        for step in steps
        if isinstance(step.get("name"), str) and step.get("name") in _NO_EMISSION_STEPS
    ]
    if [
        (step.get("name"), (step.get("number"), step.get("conclusion")), step.get("status"))
        for step in ordered
    ] != [(name, expected, "completed") for name, expected in _NO_EMISSION_STEPS.items()]:
        return None
    job_start, job_end = (_quality_time(bridge.get(key)) for key in ("started_at", "completed_at"))
    if job_start is None or job_end is None or not started <= job_start <= job_end <= completed:
        return None
    previous = job_start
    for step in ordered:
        if step.get("conclusion") == "skipped":
            continue
        step_start, step_end = (
            _quality_time(step.get(key)) for key in ("started_at", "completed_at")
        )
        if (
            step_start is None
            or step_end is None
            or not previous <= step_start <= step_end <= job_end
        ):
            return None
        previous = step_end
    inventory = github_run_artifact_inventory(
        read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100")
    )
    if inventory != ():
        return None
    log = log_read(repository, token, cast(int, bridge["id"]))
    if not _quality_non_emission_log(log, definition):
        return None
    evidence = (
        row,
        raw.get("workflow_id"),
        tuple(raw.get(key) for key in times),
        tuple(comment.get(key) for key in ("id", "body", "issue_url", "created_at", "updated_at")),
        (issue.get("title"), issue.get("labels"), "pull_request" in issue),
        tuple(sorted(jobs, key=lambda job: cast(int, job["id"]))),
        hashlib.sha256(log.encode()).hexdigest(),
    )
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def _quality_attempt_started_at(run: Mapping[str, object], attempt: int) -> datetime | None:
    # A rerun retains the original run creation time, not the attempt start.
    return _quality_time(run.get("created_at" if attempt == 1 else "run_started_at"))


_QUALITY_ACTIVE = ("queued", "in_progress", "requested", "waiting", "pending")
_QUALITY_NO_VERDICT = (
    "cancelled",
    "skipped",
    "timed_out",
    "action_required",
    "startup_failure",
    "stale",
    "neutral",
)


def _quality_bridge_attempt(
    repository: str,
    token: str,
    *,
    source: int,
    row: tuple[int, int, str, str, str | None],
    obligation_id: str | None,
    revision: str | None,
    workflow_blob: str,
    read: GitHubReader,
    log_read: Callable[[str, str, int], str],
    audit_result_sha256: str | None = None,
    observe_terminal_job: Callable[[NativeQualityJobTiming], None] | None = None,
) -> NativeQualityAttempt:
    run_id, attempt, definition, status, conclusion = row
    unknown = NativeQualityAttempt(run_id, attempt, "INDETERMINATE")
    absent = NativeQualityAttempt(run_id, attempt, "NO_VERDICT")
    if obligation_id is None:
        if (
            revision is not None
            or audit_result_sha256 is None
            or re.fullmatch(r"[0-9a-f]{64}", audit_result_sha256) is None
        ):
            return unknown
    elif revision is None or audit_result_sha256 is not None:
        return unknown
    if status in _QUALITY_ACTIVE:
        return NativeQualityAttempt(run_id, attempt, "PENDING") if conclusion is None else unknown
    if status != "completed" or conclusion not in ("success", "failure", *_QUALITY_NO_VERDICT):
        return unknown
    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=attempt, read=read
    )
    if jobs is None:
        return unknown
    by_name: dict[str, Mapping[str, object]] = {}
    for job in jobs:
        name = job.get("name")
        if (
            not isinstance(name, str)
            or name not in ("bridge", "verify_quality / quality", "verify_quality")
            or name in by_name
            or job.get("run_id") != run_id
            or job.get("run_attempt") != attempt
            or job.get("head_sha") != definition
            or job.get("status") != "completed"
            or _positive_int(job.get("id")) is None
        ):
            return unknown
        by_name[name] = job
    planner = by_name.pop("bridge", None)
    if len(by_name) > 1:
        return unknown
    quality = next(iter(by_name.values()), None)
    not_called = quality is None or quality.get("conclusion") == "skipped"
    if planner is None or planner.get("conclusion") != "success":
        # An unsuccessful/missing planner cannot authorize a dependent job.
        return absent if not_called and conclusion != "success" else unknown
    planner_steps = planner.get("steps")
    if not isinstance(planner_steps, list):
        return unknown
    required = (
        "Check out authoritative default branch",
        "Record exact checked-out default-branch revision",
        "Plan exact correlated machine dispatch decision",
        "Upload exact run-scoped machine dispatch result",
    )
    observed = [
        step for step in planner_steps if isinstance(step, Mapping) and step.get("name") in required
    ]
    if tuple(step.get("name") for step in observed) != required or any(
        step.get("status") != "completed" or step.get("conclusion") != "success"
        for step in observed
    ):
        return unknown
    lines = [
        re.sub(r"^\d{4}-\d\d-\d\dT\S+Z ", "", raw)
        for raw in log_read(repository, token, cast(int, planner["id"])).splitlines()
    ]
    if audit_result_sha256 is not None:
        result_prefix = "native_quality_result_sha256="
        result_receipts = [
            line.removeprefix(result_prefix) for line in lines if line.startswith(result_prefix)
        ]
        if result_receipts != [audit_result_sha256]:
            return unknown
    prefix = "native_quality_plan="
    receipts = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
    if len(receipts) != 1:
        return unknown
    if receipts[0] == "none":
        return absent if not_called and conclusion in ("success", *_QUALITY_NO_VERDICT) else unknown
    plan = json.loads(receipts[0])
    if not isinstance(plan, dict):
        return unknown
    gate, target = plan.get("quality_obligation"), plan.get("quality_target_revision")
    if (
        not isinstance(gate, str)
        or re.fullmatch(r"[0-9a-f]{64}", gate) is None
        or not isinstance(target, str)
        or _SHA.fullmatch(target) is None
        or plan
        != _quality_call_fields(repository, target, definition, gate, source, run_id, attempt)
        or (gate == obligation_id and target != revision)
    ):
        return unknown
    blob = _quality_workflow_blob(repository, token, definition, read=read)
    if blob is None or ((obligation_id is None or gate == obligation_id) and blob != workflow_blob):
        return unknown
    if quality is None or quality.get("conclusion") == "skipped":
        # A recorded plan may be skipped by the native dependency/identity guard.
        return absent if conclusion in ("success", *_QUALITY_NO_VERDICT) else unknown
    job_conclusion = quality.get("conclusion")
    if job_conclusion in _QUALITY_NO_VERDICT:
        return absent if conclusion == job_conclusion else unknown
    if job_conclusion not in ("success", "failure") or conclusion != job_conclusion:
        return unknown
    if quality.get("name") != "verify_quality / quality":
        return unknown
    failed = native_quality_setup_failure_index(quality)
    if failed is not None and failed < 2:
        return absent
    log = log_read(repository, token, cast(int, quality["id"]))
    if failed is not None:
        if failed > 2 and native_quality_witness_matches(
            log,
            repository=repository,
            revision=target,
            definition_sha=definition,
            run_id=run_id,
            run_attempt=attempt,
            source_comment_id=source,
            verification_correlation=plan["quality_verification_correlation"],
        ):
            return absent
        return unknown
    verdict = qualify_native_quality_job(
        quality,
        log,
        repository=repository,
        revision=target,
        definition_sha=definition,
        run_id=run_id,
        run_attempt=attempt,
        job_id=cast(int, quality["id"]),
        job_name="verify_quality / quality",
        source_comment_id=source,
        verification_correlation=plan["quality_verification_correlation"],
    )
    if verdict is None:
        return unknown
    if obligation_id is None or gate == obligation_id:
        result = NativeQualityAttempt(
            run_id,
            attempt,
            verdict,
            job_id=cast(int, quality["id"]),
            checkout_revision=target,
            definition_revision=definition,
            source_comment_id=source,
        )
        if observe_terminal_job is not None:
            timing = native_quality_job_timing(result, quality)
            if timing is not None:
                observe_terminal_job(timing)
        return result
    return absent


def qualify_failed_native_quality_audit(
    repository: str,
    token: str,
    *,
    run: Mapping[str, object],
    request_comment_id: int,
    current_revision: str,
    artifact_sha256: str,
    read: GitHubReader,
    log_read: Callable[[str, str, int], str],
) -> bool:
    """Read-only failed-caller audit; never establish an accepted work gate."""
    try:
        repo = read(repository, token, "")
        default_branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
        if (
            not isinstance(repo, Mapping)
            or repo.get("full_name") != repository
            or not isinstance(default_branch, str)
            or not default_branch
        ):
            return False

        def main_is_current() -> bool:
            ref = read(repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}")
            obj = ref.get("object") if isinstance(ref, Mapping) else None
            return isinstance(obj, Mapping) and obj.get("sha") == current_revision

        row = _quality_bridge_run(run, repository, default_branch, request_comment_id)
        if row is None or row[2:] != (current_revision, "completed", "failure"):
            return False
        if not main_is_current():
            return False
        run_id, attempt = row[:2]
        source_path = f"issues/comments/{request_comment_id}"
        comment = read(repository, token, source_path)
        if not isinstance(comment, Mapping):
            return False
        body, issue_url = comment.get("body"), comment.get("issue_url")
        prefix = github_repository_api_url(repository, "issues/")
        created = _quality_time(comment.get("created_at"))
        started = _quality_time(run.get("created_at"))
        if (
            _positive_int(comment.get("id")) != request_comment_id
            or not _trusted_connector_comment(comment, repository.split("/", 1)[0])
            or not isinstance(body, str)
            or parse_dispatch_request(body) is None
            or not isinstance(issue_url, str)
            or not issue_url.startswith(prefix)
            or comment.get("updated_at") != comment.get("created_at")
            or created is None
            or started is None
            or started < created
        ):
            return False
        issue_id = _positive_int_string(issue_url.removeprefix(prefix))
        if issue_id is None:
            return False
        issue = read(repository, token, f"issues/{issue_id}")
        if (
            not isinstance(issue, Mapping)
            or issue.get("number") != issue_id
            or not is_runtime_checkin_issue(issue)
        ):
            return False
        raw_attempt = read(repository, token, f"actions/runs/{run_id}/attempts/{attempt}")
        if (
            not isinstance(raw_attempt, Mapping)
            or _quality_bridge_run(raw_attempt, repository, default_branch, request_comment_id)
            != row
        ):
            return False
        blob = _quality_workflow_blob(repository, token, current_revision, read=read)
        if blob is None:
            return False
        evidence = _quality_bridge_attempt(
            repository,
            token,
            source=request_comment_id,
            row=row,
            obligation_id=None,
            revision=None,
            workflow_blob=blob,
            read=read,
            log_read=log_read,
            audit_result_sha256=artifact_sha256,
        )
        latest = read(repository, token, f"actions/runs/{run_id}")
        return (
            evidence.outcome in ("STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
            and isinstance(latest, Mapping)
            and _quality_bridge_run(latest, repository, default_branch, request_comment_id) == row
            and read(repository, token, source_path) == comment
            and main_is_current()
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _quality_verdicts_precede(
    repository: str,
    token: str,
    *,
    attempts: tuple[NativeQualityAttempt, ...],
    boundary: datetime,
    accepted_at: str,
    read: GitHubReader,
    observed_timings: tuple[NativeQualityJobTiming, ...] | None = None,
) -> bool:
    """Qualify the actual job event, not a later observation of its verdict."""
    accepted = _quality_time(accepted_at)
    if accepted is None or accepted >= boundary:
        return False
    terminal = tuple(
        attempt
        for attempt in attempts
        if attempt.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
    )

    def precedes(timing: NativeQualityJobTiming) -> bool:
        started = _quality_time(timing.started_at)
        completed = _quality_time(timing.completed_at)
        return (
            started is not None
            and completed is not None
            and accepted < started <= completed < boundary
        )

    if observed_timings is not None:
        return tuple(timing.attempt for timing in observed_timings) == terminal and all(
            precedes(timing) for timing in observed_timings
        )

    for attempt in terminal:
        if attempt.job_id is None:
            return False
        # Bind timing evidence to the same complete, exact-attempt inventory
        # used to qualify the verdict, not an optional field on a detail GET.
        jobs = github_complete_job_inventory(
            repository,
            token,
            run_id=attempt.run_id,
            run_attempt=attempt.run_attempt,
            read=read,
        )
        if jobs is None:
            return False
        matches = [job for job in jobs if job.get("id") == attempt.job_id]
        if len(matches) != 1:
            return False
        timing = native_quality_job_timing(attempt, matches[0])
        if timing is None or not precedes(timing):
            return False
    return True


def plan_native_quality_verification(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    workflow_blob: str,
    obligation_id: str,
    accepted_at: str,
    current_revision: str,
    default_branch: str,
    request_comment_id: int,
    run_id: int,
    run_attempt: int,
    read: GitHubReader = _github_json,
    log_read: Callable[[str, str, int], str] = _github_job_log,
    observe_only: bool = False,
    verdict_before: datetime | None = None,
    historical: bool = False,
    observation_revision: str | None = None,
    bounded_current_marker: bool = False,
) -> NativeQualityObservation:
    """Observe both native producers before admitting one read-only local call.

    The Application supplies the exact outstanding gate and its immutable
    acceptance boundary. A fresh dispatch is not an execution retry token.
    Observe-only mode requires the exact successful completed dispatcher and
    cannot issue a verification call; its consumer still qualifies authority.
    """

    def indeterminate(diagnostic: str) -> NativeQualityObservation:
        return NativeQualityObservation("INDETERMINATE", diagnostic=diagnostic)

    observed_revision = observation_revision or current_revision
    phase = "main-preflight"
    errors: dict[int, tuple[Exception, str, str, int | None]] = {}
    error_lock = Lock()
    json_reader, log_reader = read, log_read

    def read_family(path: str) -> str:
        endpoint = path.split("?", 1)[0]
        if not endpoint:
            return "repository"
        if endpoint.startswith("git/ref/"):
            return "default-reference"
        if endpoint.startswith("contents/"):
            return "workflow-definition"
        if endpoint.startswith("compare/"):
            return "revision-ancestry"
        if endpoint == "issues/comments":
            return "repository-comments"
        if endpoint.startswith("issues/comments/"):
            return "source-comment"
        if endpoint.startswith("issues/"):
            return "runtime-shard"
        if endpoint == f"actions/workflows/{_DISPATCH_WORKFLOW}/runs":
            return "dispatch-runs"
        if endpoint == f"actions/workflows/{_QUALITY_WORKFLOW}/runs":
            return "quality-runs"
        if endpoint.startswith("actions/jobs/"):
            return "job-log" if endpoint.endswith("/logs") else "job-detail"
        if endpoint.startswith("actions/runs/") and endpoint.endswith("/jobs"):
            return "attempt-jobs"
        if endpoint.startswith("actions/runs/"):
            return "run-attempt"
        return "other-json"

    def observe(
        operation: Callable[[], _EvidenceReadValue],
        family: Callable[[], str],
        *,
        job_id: int | None = None,
    ) -> _EvidenceReadValue:
        observed_phase = phase
        try:
            return operation()
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            source = family()
            with error_lock:
                prior = errors.get(id(error))
                if prior is None:
                    errors[id(error)] = (error, source, observed_phase, job_id)
                elif prior[1:3] != (source, observed_phase):
                    errors[id(error)] = (error, "planner-local", "ambiguous", None)
                elif prior[3] != job_id:
                    errors[id(error)] = (error, source, observed_phase, None)
            raise

    def observed_read(repo: str, credential: str, path: str) -> object:
        return observe(lambda: json_reader(repo, credential, path), lambda: read_family(path))

    def observed_log_read(repo: str, credential: str, job_id: int) -> str:
        return observe(
            lambda: log_reader(repo, credential, job_id),
            lambda: "job-log",
            job_id=job_id if type(job_id) is int and job_id > 0 else None,
        )

    def read_failure(error: Exception) -> NativeQualityObservation:
        label, bucket = "planner-evidence-read-failed", "value-error"
        if isinstance(error, HTTPError):
            if error.code == 403:
                label, bucket = "planner-evidence-http-403", "http-403"
            elif error.code == 429:
                label, bucket = "planner-evidence-http-429", "http-429"
            elif error.code == 404:
                bucket = "http-404"
            elif type(error.code) is int and 500 <= error.code < 600:
                bucket = "http-5xx"
            else:
                bucket = "http-other"
        elif isinstance(error, TimeoutError) or (
            isinstance(error, URLError) and isinstance(error.reason, TimeoutError)
        ):
            bucket = "timeout"
        elif isinstance(error, (UnicodeError, json.JSONDecodeError)):
            bucket = "decode"
        elif isinstance(error, URLError):
            bucket = "url-error"
        elif isinstance(error, OSError):
            bucket = "io-error"
        elif isinstance(error, RuntimeError):
            bucket = "runtime-error"
        elif isinstance(error, TypeError):
            bucket = "type-error"
        # A child may catch a read failure and keep going. Use metadata only
        # from the same exception that actually reached this boundary.
        with error_lock:
            marked = errors.get(id(error))
        family, observed_phase = ("planner-local", phase) if marked is None else marked[1:3]
        job_id = marked[3] if marked is not None and family == "job-log" else None
        return NativeQualityObservation(
            "INDETERMINATE",
            diagnostic=label,
            read_context=(family, observed_phase, bucket),
            read_detail=(
                _native_job_log_read_detail(repository, job_id, error, bucket)
                if job_id is not None
                else None
            ),
        )

    if (
        (historical and (not observe_only or verdict_before is None))
        or (not historical and observation_revision is not None)
        or _SHA.fullmatch(observed_revision) is None
        or _SHA.fullmatch(revision) is None
        or _SHA.fullmatch(current_revision) is None
        or _SHA.fullmatch(workflow_blob) is None
        or re.fullmatch(r"[0-9a-f]{64}", obligation_id) is None
        or any(_positive_int(n) is None for n in (request_comment_id, run_id, run_attempt))
        or not default_branch
        or not branch
    ):
        return indeterminate("planner-input-shape")

    read, log_read = observed_read, observed_log_read

    def main_is_current() -> bool:
        repo = read(repository, token, "")
        ref = read(repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}")
        obj = ref.get("object") if isinstance(ref, Mapping) else None
        return (
            isinstance(repo, Mapping)
            and repo.get("full_name") == repository
            and repo.get("default_branch") == default_branch
            and isinstance(obj, Mapping)
            and obj.get("sha") == observed_revision
        )

    def snapshot() -> (
        tuple[dict[int, tuple[int, int, str, str, str | None]], dict[int, str]] | None
    ):
        boundary = _quality_time(accepted_at)
        requests = _quality_dispatch_requests(repository, token, accepted_at, read=read)
        if boundary is None or requests is None or request_comment_id not in requests:
            return None
        runs = (
            _causal_application_runs(
                repository,
                token,
                boundary,
                titles={render_dispatch_run_name(key): key for key in requests},
                read=read,
                refuse=lambda gate: None,
                workflow=_DISPATCH_WORKFLOW,
            )
            if bounded_current_marker
            else _complete_workflow_runs(
                repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
            )
        )
        if runs is None:
            return None
        later_requests: dict[int, str] = {}
        if historical and verdict_before is not None:
            for request, value in requests.items():
                stamp = _quality_time(value)
                if stamp is None or stamp == verdict_before:
                    return None
                if stamp > verdict_before:
                    later_requests[request] = value
            requests = {key: value for key, value in requests.items() if key not in later_requests}
            if request_comment_id not in requests:
                return None
        found: dict[int, tuple[int, int, str, str, str | None]] = {}
        excluded: dict[int, str] = {}
        matched_sources: set[int] = set()
        for run in runs:
            title = run.get("display_title")
            source = parse_dispatch_run_name(title) if isinstance(title, str) else None
            if source is None:
                continue
            row = _quality_bridge_run(run, repository, default_branch, source)
            created = _quality_time(run.get("created_at"))
            if source in later_requests:
                later = _quality_time(later_requests[source])
                if row is None or created is None or later is None or created < later:
                    return None
                continue
            if source in excluded:
                return None
            if source not in requests:
                if row is None or created is None:
                    return None
                if created < boundary:
                    # Not current caller evidence, but it still competes
                    # with an edited source's claimed unique occurrence.
                    matched_sources.add(source)
                    continue
                # A run that outlived its source must not disappear from the
                # inventory merely because the current request list omits it.
                comment = read(repository, token, f"issues/comments/{source}")
                if not isinstance(comment, Mapping):
                    return None
                requested = _quality_time(comment.get("created_at"))
                body, issue_url = comment.get("body"), comment.get("issue_url")
                prefix = github_repository_api_url(repository, "issues/")
                if (
                    _positive_int(comment.get("id")) != source
                    or requested is None
                    or requested > created
                    or not isinstance(issue_url, str)
                    or not issue_url.startswith(prefix)
                    or not isinstance(body, str)
                ):
                    return None
                issue_number = _positive_int_string(issue_url.removeprefix(prefix))
                if issue_number is None:
                    return None
                if comment.get("updated_at") != comment.get("created_at"):
                    updated = _quality_time(comment.get("updated_at"))
                    if (
                        source in matched_sources
                        or updated is None
                        or updated <= requested
                        or requested <= boundary
                        or body.splitlines()[:1]
                        in ([REQUEST_MARKER], [RUNTIME_REPAIR_REQUEST_WIRE.marker])
                    ):
                        return None
                    proof = _quality_edited_non_emission(
                        repository,
                        token,
                        source=source,
                        comment=comment,
                        issue_number=issue_number,
                        run=run,
                        row=row,
                        current_revision=current_revision,
                        default_branch=default_branch,
                        verdict_before=verdict_before if historical else None,
                        read=read,
                        log_read=log_read,
                    )
                    if proof is None:
                        return None
                    excluded[source] = proof
                    continue
                matched_sources.add(source)
                if requested < boundary:
                    continue
                if requested == boundary or body.splitlines()[:1] == [REQUEST_MARKER]:
                    return None
                continue
            requested = _quality_time(requests[source])
            if row is None or source in found or created is None or requested is None:
                return None
            if created < requested or (
                historical and verdict_before is not None and created >= verdict_before
            ):
                return None
            found[source] = row
        return (found, excluded) if set(found) == set(requests) else None

    def ordinary_history(blob: str) -> tuple[NativeQualityAttempt, ...] | None:
        return read_native_quality_history(
            repository,
            token,
            revision,
            branch=branch,
            workflow_blob=blob,
            read=read,
            log_read=log_read,
        )

    def historical_attempts(
        attempts: tuple[NativeQualityAttempt, ...],
    ) -> tuple[NativeQualityAttempt, ...] | None:
        """Project terminal attempt evidence onto the earlier planning boundary."""
        if not historical or verdict_before is None:
            return attempts
        selected: list[NativeQualityAttempt] = []
        for attempt in attempts:
            raw = read(
                repository,
                token,
                f"actions/runs/{attempt.run_id}/attempts/{attempt.run_attempt}",
            )
            if (
                not isinstance(raw, Mapping)
                or raw.get("id") != attempt.run_id
                or raw.get("run_attempt") != attempt.run_attempt
            ):
                return None
            started = _quality_attempt_started_at(raw, attempt.run_attempt)
            if started is None or started == verdict_before:
                return None
            if started > verdict_before:
                continue
            if attempt.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"):
                if not _quality_verdicts_precede(
                    repository,
                    token,
                    attempts=(attempt,),
                    boundary=verdict_before,
                    accepted_at=accepted_at,
                    read=read,
                ):
                    return None
            elif attempt.outcome == "NO_VERDICT":
                completed = _quality_time(raw.get("updated_at"))
                if raw.get("status") != "completed" or completed is None:
                    return None
                if completed >= verdict_before:
                    return None
            else:
                return None
            selected.append(attempt)
        return tuple(selected)

    try:
        if not main_is_current():
            return indeterminate("planner-default-revision")
        if (
            historical
            and _authorization_ancestry(
                repository,
                token,
                authorization_revision=current_revision,
                current_revision=observed_revision,
                read=read,
            )
            is None
        ):
            return indeterminate("planner-observed-ancestry")
        phase = "workflow-definition"
        if _quality_workflow_blob(repository, token, current_revision, read=read) != workflow_blob:
            return indeterminate("planner-definition-workflow-blob")
        target_blob = _quality_workflow_blob(repository, token, revision, read=read)
        if target_blob is None:
            return indeterminate("planner-target-workflow-blob")
        phase = "ordinary-initial"
        ordinary = ordinary_history(target_blob)
        phase = "dispatch-initial"
        first = snapshot()
        if ordinary is None:
            return indeterminate("planner-ordinary-history-unqualified")
        if first is None:
            return indeterminate("planner-dispatch-history-unqualified")
        requests, _ = first
        own = requests[request_comment_id]
        if historical:
            # The current inventory is a completeness/stability observation,
            # not the identity of the historical planning attempt.
            if own[0] != run_id or own[2] != current_revision or run_attempt > own[1]:
                return indeterminate("planner-historical-own-run-identity")
        else:
            own_state_qualified = (
                own[3:] == ("completed", "success")
                if observe_only
                else own[3] in _QUALITY_ACTIVE and own[4] is None
            )
            if own[:3] != (run_id, run_attempt, current_revision) or not own_state_qualified:
                return indeterminate("planner-active-own-run-identity")
        phase = "prior-attempts"
        called: list[NativeQualityAttempt] = []
        for source, latest in requests.items():
            observed_run, last, definition, _, _ = latest
            ancestry = _authorization_ancestry(
                repository,
                token,
                authorization_revision=definition,
                current_revision=current_revision,
                read=read,
            )
            if ancestry is None:
                return indeterminate("planner-history-definition-ancestry")
            for attempt in range(1, last + 1):
                raw = read(repository, token, f"actions/runs/{observed_run}/attempts/{attempt}")
                if not isinstance(raw, Mapping):
                    return indeterminate("planner-history-attempt-unreadable")
                row = _quality_bridge_run(raw, repository, default_branch, source)
                if (
                    row is None
                    or row[:3] != (observed_run, attempt, definition)
                    or (attempt == last and row != latest)
                ):
                    return indeterminate("planner-history-attempt-identity")
                if historical and verdict_before is not None:
                    began = _quality_attempt_started_at(raw, attempt)
                    if began is None or began == verdict_before:
                        return indeterminate("planner-history-attempt-start")
                    if source == request_comment_id and attempt == run_attempt:
                        if began > verdict_before or row[3:] != ("completed", "success"):
                            return indeterminate("planner-history-own-attempt-boundary")
                    elif began > verdict_before:
                        # A later attempt cannot supply or erase the evidence
                        # available at this historical planning boundary.
                        # Current verification still observes every attempt.
                        continue
                if source == request_comment_id and attempt == run_attempt:
                    continue
                result = _quality_bridge_attempt(
                    repository,
                    token,
                    source=source,
                    row=row,
                    obligation_id=obligation_id,
                    revision=revision,
                    workflow_blob=workflow_blob,
                    read=read,
                    log_read=log_read,
                )
                if attempt < last and result.outcome == "PENDING":
                    return indeterminate("planner-history-superseded-attempt-pending")
                called.append(result)
        phase = "dispatch-recheck"
        if snapshot() != first:
            return indeterminate("planner-dispatch-history-changed")
        phase = "ordinary-recheck"
        if ordinary_history(target_blob) != ordinary:
            return indeterminate("planner-ordinary-history-changed")
        phase = "main-recheck"
        if not main_is_current():
            return indeterminate("planner-default-revision-changed")
        phase = "historical-projection"
        historical_ordinary = historical_attempts(ordinary)
        historical_called = historical_attempts(tuple(called))
        if historical_ordinary is None or historical_called is None:
            return indeterminate("planner-historical-quality-projection")
        ordinary, called = historical_ordinary, list(historical_called)
        phase = "causal-verdict"
        if verdict_before is not None and not _quality_verdicts_precede(
            repository,
            token,
            attempts=(*ordinary, *called),
            boundary=verdict_before,
            accepted_at=accepted_at,
            read=read,
        ):
            return indeterminate("planner-causal-verdict-time")
        phase = "reduce"
        if target_blob == workflow_blob:
            history = (*ordinary, *called)
            outcome = reduce_native_quality_attempts(history)
        else:
            # A B-owned call cannot establish candidate-producer correctness.
            candidate = reduce_native_quality_attempts(ordinary)
            history = (*ordinary, *called)
            outcome = reduce_native_quality_attempts(tuple(called))
            if candidate in ("FAIL", "CONFLICT", "PENDING", "INDETERMINATE"):
                return NativeQualityObservation(candidate, ordinary)
            if outcome == "PASS" and candidate != "PASS":
                return indeterminate("planner-candidate-definition-unproven")
        call = (
            _quality_call_fields(
                repository,
                revision,
                current_revision,
                obligation_id,
                request_comment_id,
                run_id,
                run_attempt,
            )
            if outcome == "NO_VERDICT" and not observe_only
            else None
        )
        return NativeQualityObservation(outcome, history, call)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        return read_failure(error)


def _qualified_dispatch_planner_job(
    repository: str,
    token: str,
    *,
    run_id: int,
    attempt: int,
    current_revision: str,
    created: datetime,
    completed: datetime,
    read: GitHubReader,
) -> tuple[int, datetime, datetime] | None:
    """Bind the shared native planner and completed result-upload boundary."""
    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=attempt, read=read
    )
    if jobs is None:
        return None
    planners = [item for item in jobs if item.get("name") == "bridge"]
    if len(planners) != 1:
        return None
    job = planners[0]
    job_id = _positive_int(job.get("id"))
    started = _quality_time(job.get("started_at"))
    finished = _quality_time(job.get("completed_at"))
    if (
        job_id is None
        or job.get("run_id") != run_id
        or job.get("run_attempt") != attempt
        or job.get("head_sha") != current_revision
        or job.get("status") != "completed"
        or job.get("conclusion") != "success"
        or started is None
        or finished is None
        or not created <= started <= finished <= completed
    ):
        return None
    steps = job.get("steps")
    required = (
        "Check out authoritative default branch",
        "Record exact checked-out default-branch revision",
        "Plan exact correlated machine dispatch decision",
        "Upload exact run-scoped machine dispatch result",
    )
    if not isinstance(steps, list):
        return None
    witnessed = [
        step for step in steps if isinstance(step, Mapping) and step.get("name") in required
    ]
    if tuple(step.get("name") for step in witnessed) != required or any(
        step.get("status") != "completed" or step.get("conclusion") != "success"
        for step in witnessed
    ):
        return None
    return job_id, started, finished


def qualify_development_dispatch_source(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    request_comment_id: int,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
    expected_source: Mapping[str, object] | None = None,
    historical_runs: Callable[[], tuple[Mapping[str, object], ...] | None] | None = None,
    review_handoff: bool = False,
    bound_to_source_time: bool = False,
) -> DevelopmentDispatchSource | None:
    """Qualify the original native dispatch for one physical development ingress.

    Comment IDs are identities, not timestamps. A second ingress cannot reuse
    the same dispatch. The original shard can be closed after its ingress.
    """
    owner = repository.split("/", 1)[0]
    prefix = github_repository_api_url(repository, "issues/")
    if (
        _positive_int(request_comment_id) is None
        or _SHA.fullmatch(current_revision) is None
        or not default_branch
        or (
            (source.role, source.action) != ("executor", "implement-change")
            and not (
                review_handoff
                and (source.role, source.action)
                in {("lead", "resolve-question"), ("reviewer", "review-openspec")}
            )
        )
    ):
        return None

    def same_comment(left: Mapping[str, object], right: Mapping[str, object]) -> bool:
        return _trusted_connector_comment(right, owner) and all(
            left.get(key) == right.get(key)
            for key in ("id", "body", "issue_url", "created_at", "updated_at")
        )

    try:
        ingress = read(repository, token, f"issues/comments/{request_comment_id}")
        if (
            not isinstance(ingress, Mapping)
            or ingress.get("id") != request_comment_id
            or not _trusted_connector_comment(ingress, owner)
            or ingress.get("updated_at") != ingress.get("created_at")
        ):
            return None
        body, issue_url = ingress.get("body"), ingress.get("issue_url")
        ingress_at = _quality_time(ingress.get("created_at"))
        if (
            ingress_at is None
            or not isinstance(body, str)
            or body.splitlines()[:1] not in (["WORKER_RESULT"], ["EFFECT_REQUEST"])
            or not isinstance(issue_url, str)
            or not issue_url.startswith(prefix)
        ):
            return None
        shard = _positive_int_string(issue_url.removeprefix(prefix))
        if shard is None:
            return None
        issue = read(repository, token, f"issues/{shard}")
        if (
            not isinstance(issue, Mapping)
            or issue.get("number") != shard
            or not is_runtime_checkin_issue(issue)
        ):
            return None
        comments = _paged_list(
            repository,
            token,
            f"issues/{shard}/comments?sort=created&direction=asc",
            read=read,
        )
        own = [item for item in comments if item.get("id") == request_comment_id]
        if len(own) != 1 or not same_comment(ingress, own[0]):
            return None
        prior: list[tuple[datetime, Mapping[str, object]]] = []
        for item in comments:
            candidate_body = item.get("body")
            if (
                item.get("id") == request_comment_id
                or not _trusted_connector_comment(item, owner)
                or not isinstance(candidate_body, str)
                or candidate_body.splitlines()[:1]
                not in ([REQUEST_MARKER], ["WORKER_RESULT"], ["EFFECT_REQUEST"])
            ):
                continue
            stamp = _quality_time(item.get("created_at"))
            if stamp is None or stamp == ingress_at:
                return None
            if stamp < ingress_at:
                prior.append((stamp, item))
        if not prior:
            return None
        requested_at = max(stamp for stamp, _ in prior)
        latest = [item for stamp, item in prior if stamp == requested_at]
        if len(latest) != 1:
            return None
        dispatch = latest[0]
        dispatch_id = _positive_int(dispatch.get("id"))
        dispatch_body = dispatch.get("body")
        if (
            dispatch_id is None
            or dispatch.get("issue_url") != issue_url
            or dispatch.get("updated_at") != dispatch.get("created_at")
            or not isinstance(dispatch_body, str)
            or parse_dispatch_request(dispatch_body) is None
        ):
            return None
        observed = read(repository, token, f"issues/comments/{dispatch_id}")
        if not isinstance(observed, Mapping) or not same_comment(dispatch, observed):
            return None
        if historical_runs is not None:
            runs = historical_runs()
        elif bound_to_source_time:
            runs = _causal_application_runs(
                repository,
                token,
                requested_at,
                titles={render_dispatch_run_name(dispatch_id): dispatch_id},
                read=read,
                refuse=lambda gate: None,
                workflow=_DISPATCH_WORKFLOW,
            )
        else:
            runs = _complete_workflow_runs(
                repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
            )
        if runs is None:
            return None
        matching = [
            item
            for item in runs
            if item.get("display_title") == render_dispatch_run_name(dispatch_id)
        ]
        if len(matching) != 1:
            return None
        run = matching[0]
        latest_row = _quality_bridge_run(run, repository, default_branch, dispatch_id)
        if latest_row is None or latest_row[2] != current_revision:
            return None
        run_id, latest_attempt = latest_row[:2]
        attempt = latest_attempt
        if expected_source is not None:
            expected_attempt = _positive_int(expected_source.get("run_attempt"))
            if (
                expected_source.get("run_id") != run_id
                or expected_attempt is None
                or expected_attempt > latest_attempt
            ):
                return None
            attempt = expected_attempt
        elif latest_attempt > 1:
            # Without a stored receipt, reconstruct the exact attempt at the
            # immutable ingress boundary, not the latest attempt today.
            selected: int | None = None
            prior_completed: datetime | None = None
            for number in range(1, latest_attempt + 1):
                candidate = read(repository, token, f"actions/runs/{run_id}/attempts/{number}")
                if not isinstance(candidate, Mapping):
                    return None
                observed_row = _quality_bridge_run(
                    candidate, repository, default_branch, dispatch_id
                )
                began = _quality_attempt_started_at(candidate, number)
                if (
                    observed_row is None
                    or observed_row[:3] != (run_id, number, current_revision)
                    or (number == latest_attempt and observed_row != latest_row)
                    or began is None
                    or began < requested_at
                    or began == ingress_at
                    or (prior_completed is not None and began <= prior_completed)
                ):
                    return None
                if number < latest_attempt:
                    ended = _quality_time(candidate.get("updated_at"))
                    if observed_row[3] != "completed" or ended is None or ended < began:
                        return None
                    prior_completed = ended
                if began < ingress_at:
                    selected = number
            if selected is None:
                return None
            attempt = selected
        row = (run_id, attempt, current_revision, "completed", "success")
        attempt_run = read(repository, token, f"actions/runs/{run_id}/attempts/{attempt}")
        if (
            not isinstance(attempt_run, Mapping)
            or _quality_bridge_run(attempt_run, repository, default_branch, dispatch_id) != row
            or (
                attempt == latest_attempt
                and (latest_row != row or attempt_run.get("created_at") != run.get("created_at"))
            )
        ):
            return None
        created = _quality_attempt_started_at(attempt_run, attempt)
        completed = _quality_time(attempt_run.get("updated_at"))
        if (
            created is None
            or completed is None
            or not requested_at <= created < completed < ingress_at
        ):
            return None
        if attempt == latest_attempt:
            # The run and exact attempt are distinct API views. Their mutable
            # update clocks need not match, but both must contain the job
            # before the immutable ingress. Do not project a later run here.
            run_created = _quality_attempt_started_at(run, attempt)
            run_updated = _quality_time(run.get("updated_at"))
            if (
                run_created is None
                or run_updated is None
                or not requested_at <= run_created < run_updated < ingress_at
            ):
                return None
            created, completed = max(created, run_created), min(completed, run_updated)
        planner = _qualified_dispatch_planner_job(
            repository,
            token,
            run_id=run_id,
            attempt=attempt,
            current_revision=current_revision,
            created=created,
            completed=completed,
            read=read,
        )
        if planner is None:
            return None
        job_id, started, finished = planner
        if expected_source is None:
            artifact = _single_run_artifact(
                read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100"),
                name="dispatch-result.json",
            )
        else:
            expected_artifact = _positive_int(expected_source.get("artifact_id"))
            if expected_artifact is None:
                return None
            observed_artifact = read(repository, token, f"actions/artifacts/{expected_artifact}")
            artifact = (
                observed_artifact
                if isinstance(observed_artifact, Mapping)
                and observed_artifact.get("name") == "dispatch-result.json"
                else None
            )
        if artifact is None:
            return None
        identity = github_run_artifact_identity(
            artifact, run_id=run_id, run_head_sha=current_revision
        )
        uploaded = _quality_time(artifact.get("created_at"))
        if identity is None or uploaded is None or not started <= uploaded <= finished:
            return None
        artifact_id, digest = identity
        raw = read_github_artifact_bytes(repository, token, f"actions/artifacts/{artifact_id}/zip")
        if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            return None
        result = parse_dispatch_result_document(raw)
        if (
            result.request_comment_id != dispatch_id
            or result.default_branch_revision != current_revision
            or result.disposition != "AUTHORIZE"
            or (result.issue_number, result.role, result.action)
            != (source.issue_number, source.role, source.action)
        ):
            return None
        current_run = read(repository, token, f"actions/runs/{run_id}")
        if (
            not isinstance(current_run, Mapping)
            or _quality_bridge_run(current_run, repository, default_branch, dispatch_id)
            != latest_row
            or any(
                current_run.get(key) != run.get(key)
                for key in ("created_at", "run_started_at", "updated_at")
            )
        ):
            return None
        qualified = DevelopmentDispatchSource(
            dispatch_id, run_id, attempt, job_id, artifact_id, digest, current_revision
        )
        if expected_source is not None and asdict(qualified) != expected_source:
            return None
        return qualified
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return None


@dataclass(frozen=True)
class _CarrierCausalHistory:
    """Invocation-local proof inputs; absence always retains history."""

    default_branch: str
    accepted_revision: str
    first_possible_emission: datetime | None


def _accepted_marker_request(record: ApplicationDecisionRecord) -> MaterializationRequest | None:
    if (record.role, record.action, record.disposition) != (
        "executor",
        "implement-change",
        "ACCEPTED",
    ):
        return None
    try:
        source = WorkerRequest(record.issue_number, record.role, record.action)
        batch = parse_effect_batch(
            record.raw_worker_result, source, authorized_change=record.change
        )
        if not _implementation_development_save(batch) or _implementation_development_save(
            batch, include_task_markers=False
        ):
            return None
        request = find_materialization_payload(json.loads(batch.effects[0].payload_json), source)
        return request if request is not None and request.pr_number is not None else None
    except (TypeError, ValueError, RuntimeError):
        return None


def _marker_plan_default_disposition(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    request: MaterializationRequest,
    plan: CarrierPlan,
    current_revision: str,
    default_branch: str,
    read: GitHubReader,
    completed: bool = False,
    allow_direct: bool = False,
    refused_pr: Mapping[str, object] | None = None,
) -> Literal["UNCHANGED", "PLAN_SUPERSEDED", "BLOCKED"]:
    """Observe the exact original or replacement; never infer absence from a report."""
    objects = _marker_plan_objects(
        repository,
        request,
        WorkerRequest(record.issue_number, record.role, record.action),
        plan,
        allow_direct=allow_direct,
    )
    if objects is None:
        return "BLOCKED"
    n, t, tree = objects
    basis = plan.authorization_revision
    observed_head = t if completed else request.base_sha
    try:
        for branch, revision in (
            (default_branch, current_revision),
            (request.branch, observed_head),
        ):
            ref = read(repository, token, f"git/ref/heads/{quote(branch, safe='/')}")
            referent = ref.get("object") if isinstance(ref, Mapping) else None
            if not isinstance(referent, Mapping) or referent.get("sha") != revision:
                return "BLOCKED"
        pr = read(repository, token, f"pulls/{request.pr_number}")
        expected = plan.expected.get("pull_request")
        if not isinstance(pr, Mapping) or not isinstance(expected, Mapping):
            return "BLOCKED"
        live = carrier_pr_identity(pr)
        prior_base, live_base, expected_head = (
            expected.get("base"),
            live.get("base"),
            expected.get("head"),
        )
        if (
            not isinstance(expected_head, Mapping)
            or not isinstance(prior_base, Mapping)
            or not isinstance(live_base, Mapping)
            or live
            != {**expected, "base": live_base, "head": {**expected_head, "sha": observed_head}}
        ):
            return "BLOCKED"
        # GitHub's PR base and the authoritative default ref are separate.
        if live_base != prior_base:
            before, after = prior_base.get("sha"), live_base.get("sha")
            if (
                live_base != {**prior_base, "sha": after}
                or not isinstance(before, str)
                or not isinstance(after, str)
                or _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=before,
                    current_revision=after,
                    read=read,
                )
                is None
            ):
                return "BLOCKED"
        actual_t, actual_parents = _proof_commit(repository, token, t)
        actual_tree = actual_t.get("tree")
        if (
            actual_parents != (n,)
            or actual_t.get("message") != request.message
            or not isinstance(actual_tree, Mapping)
            or actual_tree.get("sha") != tree
            or not (
                _proof_witness(
                    request,
                    repository=repository,
                    token=token,
                    revision=t,
                    current_revision=current_revision,
                    native_authorization_revision=basis,
                    physical_marker_save=True,
                )
                == t
                if n == request.base_sha
                else _proof_native_implementation_witness(
                    request,
                    repository=repository,
                    token=token,
                    authored=t,
                    normalization=n,
                    accepted_revision=basis,
                    marker_only=True,
                )
            )
        ):
            return "BLOCKED"
        if refused_pr is not None:
            refused_base = refused_pr.get("base")
            refused_sha = refused_base.get("sha") if isinstance(refused_base, Mapping) else None
            # The exact refusal is a past fact. An independently observed
            # base-only advance does not resurrect the already spent grant.
            return (
                "PLAN_SUPERSEDED"
                if isinstance(refused_sha, str)
                and refused_pr == {**live, "base": {**live_base, "sha": refused_sha}}
                and live_base != prior_base
                and live_base.get("sha") == current_revision
                and _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=refused_sha,
                    current_revision=current_revision,
                    read=read,
                )
                is not None
                else "BLOCKED"
            )
        if completed or current_revision == basis:
            return "UNCHANGED" if completed or live_base == prior_base else "BLOCKED"
        if basis != record.authorization_revision:
            return "BLOCKED"  # Never replace a replacement.
        default_paths = _ancestor_comparison_paths(
            repository, token, base_sha=basis, revision=current_revision
        )
        target_paths = _ancestor_comparison_paths(repository, token, base_sha=basis, revision=t)
        manifest = {entry.path for entry in request.files}
        if default_paths & manifest:
            return "BLOCKED"
        if not ((default_paths & target_paths) - manifest):
            return "UNCHANGED" if live_base == prior_base else "BLOCKED"
        if n == request.base_sha:
            return "BLOCKED"  # Only the existing normalized producer can be replaced.
        # File overlap is sufficient for the existing exact-use gate only
        # when it is relative to the actual merge base of detached T and D′.
        # A live PR's mergeability describes H, not this detached candidate.
        comparison = read(repository, token, f"compare/{t}...{current_revision}")
        merge_base = (
            comparison.get("merge_base_commit") if isinstance(comparison, Mapping) else None
        )
        return (
            "PLAN_SUPERSEDED"
            if isinstance(comparison, Mapping)
            and comparison.get("status") == "diverged"
            and isinstance(merge_base, Mapping)
            and merge_base.get("sha") == basis
            else "BLOCKED"
        )
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return "BLOCKED"


def _same_marker_carrier_grant_denial(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    carrier: QualifiedCarrierPlan,
    recovery: ApplicationRecoveryArtifact,
    comments: tuple[Mapping[str, object], ...],
    current_request: int | None,
    read: GitHubReader,
    accepted_comments: tuple[Mapping[str, object], ...],
    default_branch: str,
    current_revision: str,
    continuation: tuple[int, ApplicationContinuationRequest, str] | None = None,
    refusal: _CarrierBaseRefusal | None = None,
    initial_dispatch_runs: Callable[[], tuple[Mapping[str, object], ...] | None] | None = None,
) -> str | None:
    # Before the unique immutable ACCEPT, no Dispatch could issue this grant.
    # The counted native inventory still checks for late runs against early sources.
    accepted_times = [
        _quality_time(row.get("created_at"))
        for row in accepted_comments
        if is_github_actions_comment(row)
        and isinstance(body := row.get("body"), str)
        and parse_application_decision(body) == record
        and hashlib.sha256(body.encode()).hexdigest() == recovery.accepted_decision_sha256
        and row.get("updated_at") == row.get("created_at")
        and row.get("issue_url")
        == github_repository_api_url(repository, f"issues/{record.issue_number}")
    ]
    if len(accepted_times) != 1 or accepted_times[0] is None:
        return "application-completion-carrier-supersession-history-unavailable"
    remaining = tuple(row for row in comments if row.get("id") != current_request)
    return _prior_dispatch_handoff_reason(
        repository,
        token,
        recent_comments=remaining,
        owner=repository.split("/", 1)[0],
        current_dispatch_request_comment_id=max(
            (_positive_int(row.get("id")) or 0 for row in remaining), default=0
        )
        + 1,
        plan_id=carrier.plan.plan_id,
        read=read,
        superseding_accept=recovery,
        causal_history=_CarrierCausalHistory(
            default_branch, record.authorization_revision, accepted_times[0]
        ),
        marker_grant=(record.request_comment_id, carrier.plan, current_request, current_revision),
        required_marker_continuation=continuation,
        settled_grant=(carrier, refusal) if refusal is not None else None,
        initial_dispatch_runs=initial_dispatch_runs,
    )


def _lead_carrier_materialization(
    record: ApplicationDecisionRecord,
) -> MaterializationRequest | None:
    if (record.role, record.action, record.result_kind, record.disposition) != (
        "lead",
        "resolve-question",
        "ready-for-openspec-review",
        "ACCEPTED",
    ):
        return None
    source = WorkerRequest(record.issue_number, record.role, record.action)
    try:
        batch = parse_effect_batch(
            record.raw_worker_result, source, authorized_change=record.change
        )
        if len(batch.effects) != 1 or batch.effects[0].kind != "github-mutation":
            return None
        payload = json.loads(batch.effects[0].payload_json)
        return find_materialization_payload(payload, source)
    except (TypeError, ValueError, RuntimeError):
        return None


def _lead_carrier_history(
    record: ApplicationDecisionRecord,
    plan: CarrierPlan,
    *,
    accepted_digest: str,
    recovery_failure: object,
    application_run: Mapping[str, object],
    current_revision: str | None,
    issue_comments: tuple[Mapping[str, object], ...],
) -> _CarrierCausalHistory | None:
    """Scope the projection and derive a lower bound only from non-equivalent history."""
    default_branch = application_run.get("head_branch")
    manifest = _lead_carrier_materialization(record)
    if (
        not isinstance(default_branch, str)
        or not default_branch
        or not isinstance(current_revision, str)
        or not _SHA.fullmatch(current_revision)
        or not _SHA.fullmatch(record.authorization_revision)
        or manifest is None
        or manifest.pr_number is None
        or manifest.expected_change != record.change
        or manifest.change != record.change
        or not manifest.files
        or not isinstance(recovery_failure, Mapping)
        or _accepted_recovery_boundary(recovery_failure) != "CARRIER"
        or recovery_failure.get("carrier_plan_id") != plan.plan_id
        or plan.operation != "pull-request-head-update"
        or plan.target.get("repository") != plan.repository
        or plan.target.get("pull_request_number") != manifest.pr_number
        or plan.target.get("ref") != f"refs/heads/{manifest.branch}"
    ):
        return None
    no_cutoff = _CarrierCausalHistory(default_branch, record.authorization_revision, None)
    authored_message = plan.requested.get("commit_message")
    if authored_message != manifest.message:
        return no_cutoff

    url = github_repository_api_url(plan.repository, f"issues/{record.issue_number}")
    matches: list[datetime] = []
    other: list[tuple[ApplicationDecisionRecord, datetime]] = []
    seen_requests: set[int] = set()
    for comment in issue_comments:
        body = comment.get("body")
        if (
            not is_github_actions_comment(comment)
            or not isinstance(body, str)
            or body.split("\n", 1)[0] != "APPLICATION_DECISION"
        ):
            continue
        observed = parse_application_decision(body)
        if observed is None:
            return no_cutoff
        if observed.disposition != "ACCEPTED" or (
            observed.issue_number,
            observed.action,
            observed.change,
        ) != (record.issue_number, record.action, record.change):
            continue
        stamp = _quality_time(comment.get("created_at"))
        if (
            stamp is None
            or comment.get("updated_at") != comment.get("created_at")
            or comment.get("issue_url") != url
            or _positive_int(comment.get("id")) is None
            or observed.request_comment_id in seen_requests
        ):
            return no_cutoff
        seen_requests.add(observed.request_comment_id)
        if observed.request_comment_id == record.request_comment_id:
            if observed != record or hashlib.sha256(body.encode()).hexdigest() != accepted_digest:
                return no_cutoff
            matches.append(stamp)
        else:
            other.append((observed, stamp))
    if len(matches) != 1:
        return no_cutoff
    cutoff = matches[0]
    for previous, stamp in other:
        if stamp > cutoff:
            continue
        # The exact commit message is part of the Carrier Plan. A different
        # authenticated authored message cannot give the same plan; the same
        # message or incomplete physical intent is not a proof of difference.
        earlier = _lead_carrier_materialization(previous)
        if earlier is None or earlier.message == authored_message:
            return no_cutoff
    return _CarrierCausalHistory(default_branch, record.authorization_revision, cutoff)


def _carrier_dispatch_a1_end(
    run: Mapping[str, object],
    *,
    repository: str,
    branch: str,
    comment: Mapping[str, object],
) -> datetime | None:
    source = _positive_int(comment.get("id"))
    if source is None:
        return None
    row = _quality_bridge_run(run, repository, branch, source)
    issued = _quality_time(comment.get("created_at"))
    created, started, ended = (
        _quality_time(run.get(key)) for key in ("created_at", "run_started_at", "updated_at")
    )
    if (
        row is None
        or row[1] != 1
        or row[3] != "completed"
        or row[4] not in {"success", "failure", "cancelled", "timed_out"}
        or issued is None
        or comment.get("updated_at") != comment.get("created_at")
        or created is None
        or started is None
        or ended is None
        or not issued <= created <= started < ended
        or _positive_int(run.get("workflow_id")) is None
    ):
        return None
    return ended


def _prior_dispatch_handoff_reason(
    repository: str,
    token: str,
    *,
    recent_comments: tuple[Mapping[str, object], ...],
    owner: str,
    current_dispatch_request_comment_id: int | None,
    plan_id: str,
    read: GitHubReader,
    causal_history: _CarrierCausalHistory | None = None,
    superseding_accept: ApplicationRecoveryArtifact | None = None,
    settled_grant: tuple[QualifiedCarrierPlan, _CarrierTerminalReceipt] | None = None,
    marker_grant: tuple[int, CarrierPlan, int | None, str] | None = None,
    required_marker_continuation: tuple[int, ApplicationContinuationRequest, str] | None = None,
    initial_dispatch_runs: Callable[[], tuple[Mapping[str, object], ...] | None] | None = None,
) -> str | None:
    """Do not repeat an old plan, or replace it while any possible grant is unresolved."""

    if current_dispatch_request_comment_id is None:
        return None
    prior_sources: dict[int, Mapping[str, object]] = {}
    for comment in recent_comments:
        comment_id = _positive_int(comment.get("id"))
        body = comment.get("body")
        if (
            comment_id is not None
            and comment_id < current_dispatch_request_comment_id
            and _trusted_connector_comment(comment, owner)
            and isinstance(body, str)
            and body.split("\n", 1)[0] == "DISPATCH_REQUEST"
        ):
            # A malformed transport request is an orphaned historical
            # boundary, not evidence that no earlier plan was handed off.
            # Do not let a later valid or FAIL_CLOSED dispatch mask it.
            if parse_dispatch_request(body) is None:
                return "application-completion-carrier-prior-dispatch-incomplete"
            if comment_id in prior_sources:
                return "application-completion-carrier-prior-dispatch-ambiguous"
            prior_sources[comment_id] = comment
    if not prior_sources:
        return (
            None
            if settled_grant is None and marker_grant is None
            else "application-completion-carrier-grant-unproven"
        )
    # One read-only history observation for this handoff classification.
    # Never re-fetch the same full workflow history once per prior request;
    # the indexed snapshot is not shared across a later mutation boundary.
    all_runs = (
        initial_dispatch_runs()
        if initial_dispatch_runs is not None
        else _complete_workflow_runs(
            repository,
            token,
            _DISPATCH_WORKFLOW,
            read=read,
            require_count=causal_history is not None or superseding_accept is not None,
        )
    )
    if all_runs is None:
        return "application-completion-carrier-prior-dispatch-unavailable"
    # A row without a native title could represent an otherwise-hidden attempt.
    if any(
        not isinstance(run.get("display_title"), str) or not run["display_title"]
        for run in all_runs
    ):
        if superseding_accept is not None:
            return "application-completion-carrier-prior-dispatch-unavailable"
        causal_history = None

    qualified_non_requests: dict[int, Mapping[str, object]] = {}

    def marker_runs_are_bound(runs: tuple[Mapping[str, object], ...]) -> bool:
        if marker_grant is None or causal_history is None:
            return True
        boundary = causal_history.first_possible_emission
        own = [
            run
            for run in runs
            if marker_grant[2] is not None
            and run.get("display_title") == render_dispatch_run_name(marker_grant[2])
        ]
        if len(own) > 1 or (own and own[0].get("run_attempt") != 1):
            return False
        for run in runs:
            title = run.get("display_title")
            source_id = parse_dispatch_run_name(title) if isinstance(title, str) else None
            if source_id is not None and (
                source_id in prior_sources or source_id == marker_grant[2]
            ):
                continue
            end = _quality_time(run.get("updated_at"))
            if (
                boundary is not None
                and end is not None
                and end < boundary
                and run.get("status") == "completed"
            ):
                continue
            if source_id is None:
                return False
            if source_id in qualified_non_requests:
                if run != qualified_non_requests[source_id]:
                    return False
                continue
            sources = [row for row in recent_comments if row.get("id") == source_id]
            if len(sources) != 1:
                return False
            comment = sources[0]
            body, url = comment.get("body"), comment.get("issue_url")
            prefix = github_repository_api_url(repository, "issues/")
            issue_number = (
                _positive_int_string(url.removeprefix(prefix))
                if isinstance(url, str) and url.startswith(prefix)
                else None
            )
            row = _quality_bridge_run(run, repository, causal_history.default_branch, source_id)
            if (
                not isinstance(body, str)
                or not body
                or body.splitlines()[:1] == [REQUEST_MARKER]
                or comment.get("updated_at") != comment.get("created_at")
                or issue_number is None
                or row is None
                or _carrier_dispatch_a1_end(
                    run,
                    repository=repository,
                    branch=causal_history.default_branch,
                    comment=comment,
                )
                is None
            ):
                return False
            observed = read(repository, token, f"issues/comments/{source_id}")
            if (
                not isinstance(observed, Mapping)
                or any(
                    observed.get(key) != comment.get(key)
                    for key in ("id", "body", "issue_url", "created_at", "updated_at")
                )
                or _quality_edited_non_emission(
                    repository,
                    token,
                    source=source_id,
                    comment=comment,
                    issue_number=issue_number,
                    run=run,
                    row=row,
                    current_revision=marker_grant[3],
                    default_branch=causal_history.default_branch,
                    verdict_before=None,
                    read=read,
                    log_read=_github_job_log,
                    allow_runtime_non_request=True,
                )
                is None
            ):
                return False
            qualified_non_requests[source_id] = run
        return True

    if not marker_runs_are_bound(all_runs):
        return "application-completion-carrier-prior-dispatch-incomplete"
    by_title: dict[str, list[Mapping[str, object]]] = {}
    for run in all_runs:
        title = run.get("display_title")
        if isinstance(title, str):
            by_title.setdefault(title, []).append(run)
    examined: dict[int, tuple[Mapping[str, object], Mapping[str, object]]] = {}
    excluded: set[int] = set()
    settled_run_id = None
    exact_continuations = 0
    for prior_comment_id in sorted(prior_sources, reverse=True):
        runs = by_title.get(render_dispatch_run_name(prior_comment_id), [])
        if not runs:
            return "application-completion-carrier-prior-dispatch-incomplete"
        if len(runs) != 1:
            return "application-completion-carrier-prior-dispatch-ambiguous"
        run = runs[0]
        run_id = _positive_int(run.get("id"))
        if run_id is None or run.get("status") != "completed":
            return "application-completion-carrier-prior-dispatch-incomplete"
        source = prior_sources[prior_comment_id]
        terminal_end = (
            None
            if causal_history is None
            else _carrier_dispatch_a1_end(
                run, repository=repository, branch=causal_history.default_branch, comment=source
            )
        )
        if marker_grant is not None and terminal_end is None:
            return "application-completion-carrier-prior-dispatch-incomplete"
        examined[run_id] = (run, source)
        if (
            causal_history is not None
            and causal_history.first_possible_emission is not None
            and (
                marker_grant is not None or run.get("head_sha") == causal_history.accepted_revision
            )
            and terminal_end is not None
            and terminal_end < causal_history.first_possible_emission
        ):
            excluded.add(run_id)
            continue
        artifacts_payload = read(
            repository,
            token,
            f"actions/runs/{run_id}/artifacts?per_page=100",
        )
        try:
            artifact = _single_run_artifact(artifacts_payload, name="dispatch-result.json")
        except (ValueError, LookupError):
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        if artifact is None:
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        identity = github_run_artifact_identity(
            artifact, run_id=run_id, run_head_sha=run.get("head_sha")
        )
        if identity is None:
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        artifact_id, digest = identity
        if marker_grant is not None:
            revision = run.get("head_sha")
            created = _quality_time(run.get("created_at"))
            uploaded = _quality_time(artifact.get("created_at"))
            if (
                run.get("conclusion") != "success"
                or not isinstance(revision, str)
                or created is None
                or terminal_end is None
                or uploaded is None
                or (
                    planner := _qualified_dispatch_planner_job(
                        repository,
                        token,
                        run_id=run_id,
                        attempt=1,
                        current_revision=revision,
                        created=created,
                        completed=terminal_end,
                        read=read,
                    )
                )
                is None
                or not planner[1] <= uploaded <= planner[2]
            ):
                return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        try:
            raw = read_github_artifact_bytes(
                repository,
                token,
                f"actions/artifacts/{artifact_id}/zip",
            )
        except (HTTPError, OSError, RuntimeError, ValueError):
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        if f"sha256:{hashlib.sha256(raw).hexdigest()}" != digest:
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        try:
            prior_result = parse_dispatch_result_document(raw)
        except (RuntimeError, ValueError, json.JSONDecodeError):
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        if prior_result.request_comment_id != prior_comment_id or (
            marker_grant is not None and prior_result.default_branch_revision != run.get("head_sha")
        ):
            return "application-completion-carrier-prior-dispatch-artifact-unavailable"
        prior_carrier = prior_result.qualified_carrier
        marker_wire = (
            parse_application_continuation_request(prior_result.application_continuation)
            if marker_grant is not None and prior_result.application_continuation is not None
            else None
        )
        if (
            required_marker_continuation is None
            and prior_carrier is None
            and marker_grant is not None
            and causal_history is not None
            and marker_grant[1].authorization_revision == causal_history.accepted_revision
            and superseding_accept is not None
            and marker_wire is not None
            and marker_wire.original_request_comment_id == marker_grant[0]
            and marker_wire.accepted_decision_sha256 == superseding_accept.accepted_decision_sha256
        ):
            # An already-produced same-ACCEPT continuation reserves this boundary.
            # A default rewind/revert must not resurrect the superseded old plan.
            return "application-completion-marker-continuation-already-issued"
        if required_marker_continuation is not None:
            trigger_id, required_wire, current_revision = required_marker_continuation
            if marker_wire == required_wire:
                triggers = [row for row in recent_comments if row.get("id") == trigger_id]
                if len(triggers) != 1:
                    return "application-completion-marker-continuation-unqualified"
                trigger = triggers[0]
                branch = run.get("head_branch")
                ended = (
                    _carrier_dispatch_a1_end(
                        run, repository=repository, branch=branch, comment=source
                    )
                    if isinstance(branch, str)
                    else None
                )
                stamp = _quality_time(trigger.get("created_at"))
                if (
                    prior_carrier is not None
                    or source.get("issue_url") != trigger.get("issue_url")
                    or prior_result.default_branch_revision != current_revision
                    or prior_result.disposition != "FAIL_CLOSED"
                    or prior_result.reason != "application-completion-continuation-required"
                    or run.get("head_sha") != current_revision
                    or run.get("conclusion") != "success"
                    or ended is None
                    or stamp is None
                    or ended > stamp
                ):
                    return "application-completion-marker-continuation-unqualified"
                exact_continuations += 1
        if prior_carrier is None:
            continue
        if (
            marker_grant is not None
            and (settled_grant is None or prior_carrier != settled_grant[0])
            and (
                prior_carrier.request_comment_id == marker_grant[0]
                or (
                    prior_carrier.plan.repository == marker_grant[1].repository
                    and prior_carrier.plan.target.get("ref") == marker_grant[1].target.get("ref")
                    and prior_carrier.plan.expected.get("ref_sha")
                    == marker_grant[1].expected.get("ref_sha")
                )
            )
        ):
            return "application-completion-carrier-outcome-missing"
        if superseding_accept is None:
            if prior_carrier.plan.plan_id == plan_id:
                return "application-completion-carrier-outcome-missing"
            continue
        prior_continuation = (
            parse_application_continuation_request(prior_result.application_continuation)
            if prior_result.application_continuation is not None
            else None
        )
        if prior_carrier.plan.plan_id != plan_id:
            if (
                superseding_accept is not None
                and prior_continuation is not None
                and (
                    prior_continuation.original_request_comment_id,
                    prior_continuation.accepted_decision_sha256,
                )
                == (
                    superseding_accept.request_comment_id,
                    superseding_accept.accepted_decision_sha256,
                )
            ):
                return "application-completion-carrier-grant-conflict"
            continue
        if settled_grant is None:
            return "application-completion-carrier-outcome-missing"
        granted, receipt = settled_grant
        branch = causal_history.default_branch if causal_history is not None else None
        ended = (
            _carrier_dispatch_a1_end(run, repository=repository, branch=branch, comment=source)
            if branch is not None
            else None
        )
        if (
            settled_run_id is not None
            or prior_carrier != granted
            or prior_continuation is None
            or prior_continuation.continuation_correlation
            != receipt.report.continuation_correlation
            or prior_result.default_branch_revision != run.get("head_sha")
            or run.get("conclusion") != "success"
            or ended is None
            or ended >= receipt.created_at
            or source.get("issue_url") != receipt.issue_url
        ):
            return "application-completion-carrier-grant-unproven"
        settled_run_id = run_id
    if required_marker_continuation is not None and exact_continuations != 1:
        return "application-completion-marker-continuation-unqualified"
    if settled_grant is not None and settled_run_id is None:
        return "application-completion-carrier-grant-unproven"
    if (excluded or superseding_accept is not None) and examined:
        try:
            # Re-observe counted discovery as well as latest attempt. An
            # exact run GET alone cannot exclude a newly visible duplicate.
            # Check artifact-consuming rows too: a later attempt could emit
            # the same Plan after their earlier result was read.
            fresh_runs = _complete_workflow_runs(
                repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
            )
            if fresh_runs is None or any(
                not isinstance(run.get("display_title"), str) or not run["display_title"]
                for run in fresh_runs
            ):
                return "application-completion-carrier-prior-dispatch-unavailable"
            if not marker_runs_are_bound(fresh_runs):
                return "application-completion-carrier-prior-dispatch-incomplete"
            for checked_id, (original, source) in examined.items():
                observed = [
                    row
                    for row in fresh_runs
                    if isinstance(row, Mapping)
                    and (
                        row.get("id") == checked_id
                        or row.get("display_title") == original.get("display_title")
                    )
                ]
                if len(observed) != 1:
                    return "application-completion-carrier-prior-dispatch-incomplete"
                [fresh] = observed
                if (
                    checked_id in excluded
                    and causal_history is not None
                    and _carrier_dispatch_a1_end(
                        fresh,
                        repository=repository,
                        branch=causal_history.default_branch,
                        comment=source,
                    )
                    is None
                ):
                    return "application-completion-carrier-prior-dispatch-incomplete"
                if any(
                    fresh.get(field) != original.get(field)
                    for field in (
                        "id",
                        "display_title",
                        "workflow_id",
                        "event",
                        "path",
                        "head_branch",
                        "head_sha",
                        "run_attempt",
                        "status",
                        "conclusion",
                        "created_at",
                        "run_started_at",
                        "updated_at",
                    )
                ):
                    return "application-completion-carrier-prior-dispatch-incomplete"
        except (HTTPError, OSError, RuntimeError, TypeError, ValueError):
            return "application-completion-carrier-prior-dispatch-unavailable"
    return None


def _lead_carrier_live_disposition(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    plan: CarrierPlan,
    current_revision: str | None,
    default_branch: object,
    runtime_url: object,
    read: GitHubReader,
    observe_pr: Callable[[Mapping[str, object]], None] | None = None,
) -> Literal["OUTSIDE_SCOPE", "UNCHANGED", "COMPLETE", "PLAN_SUPERSEDED", "BLOCKED"]:
    """Observe the one accepted physical effect before granting a different Plan."""
    manifest = _lead_carrier_materialization(record)
    evidence = recovery.document.get("failure_evidence")
    old_pr = plan.expected.get("pull_request")
    if (
        manifest is None
        or manifest.pr_number is None
        or manifest.change != record.change
        or manifest.expected_change != record.change
        or not manifest.files
        or plan.operation != "pull-request-head-update"
        or plan.force is not False
        or plan.target.get("repository") != repository
        or plan.target.get("pull_request_number") != manifest.pr_number
        or plan.target.get("ref") != f"refs/heads/{manifest.branch}"
        or not isinstance(evidence, Mapping)
        or _accepted_recovery_boundary(evidence) != "CARRIER"
        or evidence.get("carrier_plan_id") != plan.plan_id
        or not isinstance(old_pr, Mapping)
    ):
        return "OUTSIDE_SCOPE"
    if not isinstance(default_branch, str) or current_revision is None:
        return "BLOCKED"
    try:
        live = read(repository, token, f"pulls/{manifest.pr_number}")
        if not isinstance(live, Mapping):
            return "BLOCKED"
        live_pr = carrier_pr_identity(live)
        if live_pr == old_pr:
            return "UNCHANGED"
        payloads = _materialization_effects(
            record.raw_worker_result,
            WorkerRequest(record.issue_number, record.role, record.action),
            change=record.change,
        )
        if len(payloads) != 1:
            return "BLOCKED"
        source = WorkerRequest(record.issue_number, record.role, record.action)
        original_path = f"issues/comments/{record.request_comment_id}"
        origin = read(repository, token, original_path)

        def original_read(repo: str, credential: str, path: str) -> object:
            return origin if path == original_path else read(repo, credential, path)

        original = _qualified_physical_original_accepted_effects(
            record=record, source=source, repository=repository, token=token, read=original_read
        )
        if (
            original is None
            or len(original.effects) != 1
            or original.effects[0].kind != "github-mutation"
            or json.loads(original.effects[0].payload_json) != payloads[0]
        ):
            return "BLOCKED"
        proof = prove_materialization(
            payloads[0],
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=record.authorization_revision,
            allow_pending_continuation=True,
            accepted_intent=True,
        )
        if proof.disposition == "COMPLETE":
            return "COMPLETE"
        previous_base, live_base, previous_head = (
            old_pr.get("base"),
            live_pr.get("base"),
            old_pr.get("head"),
        )
        if (
            not isinstance(origin, Mapping)
            or not isinstance(runtime_url, str)
            or origin.get("issue_url") != runtime_url
            or proof.disposition != "INCOMPLETE"
            or proof.carrier_plan is not None
            or not isinstance(previous_base, Mapping)
            or not isinstance(live_base, Mapping)
            or not isinstance(previous_head, Mapping)
            or plan.expected.get("ref_sha") != previous_head.get("sha")
            or plan.requested.get("expected_head_sha") != previous_head.get("sha")
            or not isinstance(old_base := previous_base.get("sha"), str)
            or not isinstance(new_base := live_base.get("sha"), str)
            or not _SHA.fullmatch(old_base)
            or not _SHA.fullmatch(new_base)
            or old_base == new_base
            or live_pr != {**old_pr, "base": {**previous_base, "sha": new_base}}
            or _authorization_ancestry(
                repository,
                token,
                authorization_revision=old_base,
                current_revision=new_base,
                read=read,
            )
            is None
        ):
            return "BLOCKED"
        if observe_pr is not None:
            observe_pr(live_pr)
        return "PLAN_SUPERSEDED"
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return "BLOCKED"


def _supersession_history_bound(
    record: ApplicationDecisionRecord,
    history: _CarrierCausalHistory | None,
    issue_comments: tuple[Mapping[str, object], ...],
) -> bool:
    """Do not treat a same-shard snapshot as proof about an older equivalent ACCEPT."""
    if history is not None and history.first_possible_emission is not None:
        return True
    # A historical plan may not embed its exact authored message. Only a
    # single exact ACCEPT can then establish the same source horizon.
    matches: list[ApplicationDecisionRecord] = []
    for comment in issue_comments:
        raw = comment.get("body")
        if (
            not is_github_actions_comment(comment)
            or not isinstance(raw, str)
            or raw.split("\n", 1)[0] != "APPLICATION_DECISION"
        ):
            continue
        prior = parse_application_decision(raw)
        if prior is None:
            return False
        if prior.disposition == "ACCEPTED" and (
            prior.issue_number,
            prior.role,
            prior.action,
            prior.change,
        ) == (record.issue_number, record.role, record.action, record.change):
            if _quality_time(comment.get("created_at")) is None or comment.get(
                "updated_at"
            ) != comment.get("created_at"):
                return False
            matches.append(prior)
    return matches == [record]


def _merge_terminal_handoff_reason(
    repository: str,
    token: str,
    *,
    recovery: ApplicationRecoveryArtifact,
    qualified: QualifiedCarrierPlan,
    receipt: _CarrierTerminalReceipt,
    runtime_comments: tuple[Mapping[str, object], ...],
    dispatch_boundary: int | None,
    default_branch: str,
    read: GitHubReader,
) -> str | None:
    if dispatch_boundary is None:
        return "application-completion-carrier-grant-unproven"
    return _prior_dispatch_handoff_reason(
        repository,
        token,
        recent_comments=tuple(
            row for row in runtime_comments if row.get("issue_url") == receipt.issue_url
        ),
        owner=repository.split("/", 1)[0],
        current_dispatch_request_comment_id=dispatch_boundary,
        plan_id=qualified.plan.plan_id,
        read=read,
        causal_history=_CarrierCausalHistory(
            default_branch, qualified.plan.authorization_revision, None
        ),
        superseding_accept=recovery,
        settled_grant=(qualified, receipt),
    )


def _continuation_carrier_producer(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    expected_plan_id: object,
    default_branch: str | None,
    read: GitHubReader,
    artifact_reader: Callable[[str, str, str], bytes] | None,
) -> tuple[Mapping[str, object], QualifiedCarrierPlan] | None:
    """Reuse one producer/source contract for scoped split Carrier continuations."""
    run = read(repository, token, f"actions/runs/{recovery.run_id}")
    origin = run.get("repository") if isinstance(run, Mapping) else None
    head = run.get("head_repository") if isinstance(run, Mapping) else None
    trigger = _positive_int(recovery.document.get("trigger_comment_id"))
    if (
        not isinstance(run, Mapping)
        or run.get("id") != recovery.run_id
        or run.get("run_attempt") != recovery.run_attempt
        or run.get("status") != "completed"
        or run.get("event") != "issue_comment"
        or run.get("path") != f".github/workflows/{_APPLICATION_WORKFLOW}"
        or run.get("head_branch") != default_branch
        or trigger is None
        or run.get("display_title") != render_application_run_name(trigger)
        or not isinstance(origin, Mapping)
        or origin.get("full_name") != repository
        or not isinstance(head, Mapping)
        or head.get("full_name") != repository
    ):
        return None
    jobs = github_complete_run_jobs(
        repository,
        token,
        run_id=recovery.run_id,
        run_attempt=recovery.run_attempt,
        read=read,
    )
    job = None if jobs is None else jobs.single_apply
    if job is None or job.id != recovery.job_id or job.status != "completed":
        return None
    carrier = _qualified_carrier_for_application_run(
        repository,
        token,
        record.request_comment_id,
        run=run,
        run_id=recovery.run_id,
        run_attempt=recovery.run_attempt,
        job=job,
        record=record,
        read=read,
        artifact_reader=artifact_reader,
    )
    if carrier is None or carrier.plan.plan_id != expected_plan_id:
        return None
    return run, carrier


def qualify_merge_carrier_continuation(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    current_revision: str | None,
    default_branch: str | None,
    current_comment_id: int,
    continuation_correlation: str,
    runtime_comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
    artifact_reader: Callable[[str, str, str], bytes] | None,
    on_refusal: Callable[[QualifiedCarrierPlan, Mapping[str, object]], None] | None,
    on_complete: Callable[[SettledMergeCarrier], None] | None = None,
) -> bool:
    """Re-read the exact producer and terminal result at Application ingress."""
    evidence = recovery.document.get("failure_evidence")
    if not isinstance(evidence, Mapping) or _accepted_recovery_boundary(evidence) != "CARRIER":
        return True
    try:
        producer = _continuation_carrier_producer(
            repository,
            token,
            record=record,
            recovery=recovery,
            expected_plan_id=evidence.get("carrier_plan_id"),
            default_branch=default_branch,
            read=read,
            artifact_reader=artifact_reader,
        )
        if producer is None:
            return False
        run, qualified = producer
        if not _normal_merge_plan(qualified.plan):
            # Other historical presentations get no settled-merge waiver.
            return True

        # The outcome must already be present on this continuation's shard;
        # a later report cannot retroactively authorize an earlier ingress.
        earlier = tuple(
            row
            for row in runtime_comments
            if (row_id := _positive_int(row.get("id"))) is not None and row_id < current_comment_id
        )

        def observe(
            rows: tuple[Mapping[str, object], ...],
        ) -> tuple[
            Literal["PENDING", "COMPLETE", "BASE_REFUSED", "BLOCKED"], _CarrierBaseRefusal | None
        ]:
            return _merge_carrier_live_admission(
                repository,
                token,
                record=record,
                recovery=recovery,
                qualified=qualified,
                comments=rows,
                current_revision=current_revision,
                default_branch=default_branch,
                producer_completed_at=_quality_time(run.get("updated_at")),
                dispatch_boundary=current_comment_id,
                read=read,
                on_complete=on_complete,
            )

        if (
            not any(
                isinstance(body := row.get("body"), str)
                and _carrier_outcome_field(body, "Continuation-Correlation")
                == continuation_correlation
                for row in earlier
            )
            and (created := _quality_time(run.get("created_at"))) is not None
        ):
            # A current Runtime shard need not be the original Grant shard.
            # Recover the exact report along the producer horizon only when
            # it was not present locally. Its issue_url must match its Grant
            # below, never the new continuation's transport Issue.
            since = created.isoformat(timespec="seconds").replace("+00:00", "Z")
            query = urlencode({"sort": "created", "direction": "asc", "since": since})
            observed = _paged_list(
                repository,
                token,
                f"issues/comments?{query}",
                read=read,
            )
            earlier = tuple(
                row
                for row in observed
                if (row_id := _positive_int(row.get("id"))) is not None
                and row_id < current_comment_id
            )
        state, refusal = observe(earlier)
        if state == "COMPLETE":
            return True
        if (
            state != "BASE_REFUSED"
            or refusal is None
            or default_branch is None
            or on_refusal is None
            or _merge_terminal_handoff_reason(
                repository,
                token,
                recovery=recovery,
                qualified=qualified,
                receipt=refusal,
                runtime_comments=earlier,
                dispatch_boundary=current_comment_id,
                default_branch=default_branch,
                read=read,
            )
            is not None
        ):
            return False
        on_refusal(qualified, refusal.observed_pr)
        return True
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return False


def qualify_lead_carrier_continuation(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    recovery: ApplicationRecoveryArtifact,
    current_revision: str | None,
    default_branch: str | None,
    transport_issue_number: int,
    issue_comments: tuple[Mapping[str, object], ...],
    runtime_comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
    artifact_reader: Callable[[str, str, str], bytes] | None,
    on_admission: Callable[[Mapping[str, object] | None], None] | None = None,
) -> bool:
    """Independently requalify a scoped Lead continuation before any writes."""
    manifest = _lead_carrier_materialization(record)
    if manifest is None or manifest.pr_number is None:
        return True
    evidence = recovery.document.get("failure_evidence")
    if not isinstance(evidence, Mapping) or _accepted_recovery_boundary(evidence) != "CARRIER":
        return True
    if current_revision is None or default_branch is None:
        return False
    try:
        producer = _continuation_carrier_producer(
            repository,
            token,
            record=record,
            recovery=recovery,
            expected_plan_id=evidence.get("carrier_plan_id"),
            default_branch=default_branch,
            read=read,
            artifact_reader=artifact_reader,
        )
        if producer is None:
            return False
        run, carrier = producer
        if carrier.plan.operation != "pull-request-head-update":
            return True
        owner = repository.split("/", 1)[0]
        refusals: list[_CarrierBaseRefusal] = []
        outcome, _reason = _carrier_outcome_status(
            recent_comments=runtime_comments,
            owner=owner,
            repository=repository,
            source=WorkerRequest(record.issue_number, record.role, record.action),
            record=record,
            accepted_decision_sha256=recovery.accepted_decision_sha256,
            recovery_artifact=recovery,
            qualified_carrier=carrier,
            on_base_refusal=refusals.append,
        )
        if outcome == "BLOCKED":
            return False
        observed_pr: list[Mapping[str, object]] = []
        live = _lead_carrier_live_disposition(
            repository,
            token,
            record=record,
            recovery=recovery,
            plan=carrier.plan,
            current_revision=current_revision,
            default_branch=default_branch,
            runtime_url=github_repository_api_url(repository, f"issues/{transport_issue_number}"),
            read=read,
            observe_pr=observed_pr.append,
        )
        if live == "COMPLETE":
            if on_admission is not None:
                on_admission(None)
            return True
        if outcome not in {"NONE", "BASE_REFUSED"} or live != "PLAN_SUPERSEDED":
            return False
        refusal = refusals[0] if refusals else None
        if refusal is not None and refusal.observed_pr != observed_pr[0]:
            return False
        history = _lead_carrier_history(
            record,
            carrier.plan,
            accepted_digest=recovery.accepted_decision_sha256,
            recovery_failure=evidence,
            application_run=run,
            current_revision=current_revision,
            issue_comments=issue_comments,
        )
        admissible = _supersession_history_bound(record, history, issue_comments) and (
            _prior_dispatch_handoff_reason(
                repository,
                token,
                recent_comments=runtime_comments,
                owner=owner,
                current_dispatch_request_comment_id=max(
                    (_positive_int(comment.get("id")) or 0 for comment in runtime_comments),
                    default=0,
                )
                + 1,
                plan_id=carrier.plan.plan_id,
                read=read,
                causal_history=history,
                superseding_accept=recovery,
                settled_grant=None if refusal is None else (carrier, refusal),
            )
            is None
        )
        if admissible and on_admission is not None:
            on_admission(observed_pr[0])
        return admissible
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        return False


def _qualified_unapplied_terminal_carrier_effect(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    run: Mapping[str, object],
    job: QualifiedApplicationJob,
    run_id: int,
    run_attempt: int,
    read: GitHubReader,
) -> bool:
    """Reconcile a terminal Application against immutable effects, not errors.

    Carrier-only PR mutations are *never* written by the Application job.  A
    complete, current-attempt artifact inventory and skipped carrier/successor
    steps prove that this invocation handed no writer an executable plan.
    ABORTED additionally needs a *monotonic* negative postcondition: an
    already-created PR cannot disappear and a merged PR cannot reopen. For
    mutable update/ready effects the current mismatch does not prove an
    earlier idempotent success never reached the formal/derived writers;
    these cases remain UNKNOWN. HTTP status, exception content and traceback
    are deliberately irrelevant.
    """

    steps = job.steps
    if (
        record.disposition != "ACCEPTED"
        or record.role != "executor"
        or run_attempt != 1
        or run.get("status") != "completed"
        or run.get("conclusion") not in {"failure", "cancelled", "timed_out"}
        or job.status != "completed"
        or job.conclusion not in {"failure", "cancelled", "timed_out"}
        or steps is None
    ):
        return False
    conclusions: dict[str, str] = {}
    for name, conclusion in steps:
        if name is None or conclusion is None or name in conclusions:
            return False
        conclusions[name] = conclusion
    if (
        conclusions.get("Freshly authorize and apply repository-owned effects")
        not in {"failure", "cancelled", "timed_out"}
        or conclusions.get("Upload exact application recovery evidence") != "skipped"
        or any(
            conclusions.get(name) != "skipped"
            for name in (
                "Persist exact external carrier plan",
                "Upload exact external carrier plan",
                "Persist the derived successor after exact validation",
                "Upload final exact application recovery evidence",
            )
        )
    ):
        return False

    # The failed *first* apply step can itself write ACTION_RESULT and derived
    # routing after an idempotently satisfied PR effect. Re-read *after* the
    # terminal run/job and skipped-writer proof: a comment tuple captured by
    # the outer completion classifier before the writer terminated is stale
    # evidence for absence. Both reads must succeed and be authoritative.
    terminal_comments = _paged_list(
        repository,
        token,
        f"issues/{record.issue_number}/comments?sort=created&direction=asc",
        read=read,
    )
    terminal_issue = read(repository, token, f"issues/{record.issue_number}")
    observation = (
        normalize_github_issue(terminal_issue) if isinstance(terminal_issue, Mapping) else None
    )
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != record.issue_number
        or observation.state != "open"
        or observation.routing != (record.role, record.action)
        or observation.change not in {record.change, "unset"}
    ):
        return False
    correlation_prefix = (
        f"Application-Correlation: application:{record.request_comment_id}:{record.issue_number}:"
    )
    if any(
        not isinstance(comment.get("body"), str) or correlation_prefix in cast(str, comment["body"])
        for comment in terminal_comments
    ):
        return False

    # Terminal writes keep the stricter original dispatch correlation
    # requirement, but use the same immutable-source proof as read-only
    # Application recovery. This is evidence, never Effect permission.
    try:
        original = _qualified_physical_original_accepted_effects(
            record=record,
            source=WorkerRequest(record.issue_number, record.role, record.action),
            repository=repository,
            token=token,
            read=read,
            require_dispatch_correlation=True,
        )
    except (ValueError, TypeError, RuntimeError, json.JSONDecodeError):
        return False
    if original is None or len(original.effects) != 1:
        return False
    effect = original.effects[0]
    if effect.kind != "github-mutation":
        return False
    try:
        payload = json.loads(effect.payload_json)
    except ValueError:
        return False
    if not isinstance(payload, Mapping):
        return False
    operation = payload.get("operation")
    if (
        operation not in {"pull-request-create", "pull-request-merge"}
        or payload.get("issue_number") != record.issue_number
        or (operation == "pull-request-merge" and record.result_kind != "merged")
    ):
        return False

    artifacts = github_run_artifact_inventory(
        read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100")
    )
    if artifacts is None:
        return False
    if any(_positive_int(artifact.get("id")) is None for artifact in artifacts):
        return False
    if any(
        artifact["name"] in {"carrier-plan.json", "application-recovery-evidence"}
        for artifact in artifacts
    ):
        return False

    # Only immutable creation/merge consequences have a monotonic negative
    # witness. A mutable PR field/draft state can change *after* the first
    # apply step has already persisted a formal result. Neither the missing
    # carrier plan nor a now-different field proves no prior partial write.
    # Nothing is replayed: a new dispatch must requalify the full source.
    if operation == "pull-request-create":
        branch = payload.get("head")
        base_ref = payload.get("base")
        if (
            not isinstance(branch, str)
            or not branch
            or not isinstance(base_ref, str)
            or not base_ref
        ):
            return False
        owner = repository.split("/", 1)[0]
        query = f"pulls?state=all&head={quote(f'{owner}:{branch}', safe='')}&per_page=100"
        candidates = read(repository, token, query)
        # PR base is mutable: a successful creation can later be retargeted.
        # Search every PR on this head, regardless of current base, matching
        # the real PR-create writer's identity boundary. A full first page
        # is not proven complete and never supplies a negative witness.
        return isinstance(candidates, list) and len(candidates) == 0

    number = _positive_int(payload.get("number"))
    expected_head = payload.get("expected_head_sha")
    if (
        number is None
        or not isinstance(expected_head, str)
        or _SHA.fullmatch(expected_head) is None
    ):
        return False
    pr = read(repository, token, f"pulls/{number}")
    if not isinstance(pr, Mapping):
        return False
    head = pr.get("head")
    base = pr.get("base")
    if not isinstance(head, Mapping) or not isinstance(base, Mapping):
        return False
    head_repo = head.get("repo")
    base_repo = base.get("repo")
    identity_matches = (
        pr.get("number") == number
        and pr.get("state") == "open"
        and pr.get("merged") is False
        and isinstance(head_repo, Mapping)
        and head_repo.get("full_name") == repository
        and isinstance(base_repo, Mapping)
        and base_repo.get("full_name") == repository
        and isinstance(base.get("ref"), str)
    )
    if not identity_matches:
        return False
    # This final observation is monotonic; historical merges cannot hide.
    return identity_matches


def _development_quality_gate_id(
    repository: str,
    record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    revision: str,
    branch: str,
    workflow_blob: str,
    *,
    forward_correction_comment_id: int | None = None,
) -> str:
    """Derive the exact gate identity from an immutable save and its applicable producer."""
    identity = json.dumps(
        [
            repository,
            record.issue_number,
            record.change,
            record.request_comment_id,
            accepted_decision_sha256,
            revision,
            branch,
            workflow_blob,
            *(
                ["forward-correction", forward_correction_comment_id]
                if forward_correction_comment_id is not None
                else []
            ),
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode()).hexdigest()


def _resumed_test_save_revision(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    run: Mapping[str, object],
    job: QualifiedApplicationJob,
    read: GitHubReader,
    carrier: QualifiedCarrierPlan | None = None,
    recovery: ApplicationRecoveryArtifact | None = None,
) -> str | None:
    """Bind a terminal resumed save to its one initial exception and unchanged ACCEPT."""
    rev = run.get("head_sha")
    branch = run.get("head_branch")
    title = run.get("display_title")
    trigger = parse_application_run_name(title) if isinstance(title, str) else None
    if (
        run.get("run_attempt") != 1
        or run.get("conclusion") != "success"
        or job.conclusion != "success"
        or job.steps is None
        or not isinstance(rev, str)
        or rev == record.authorization_revision
        or _SHA.fullmatch(rev) is None
        or not isinstance(branch, str)
        or not branch
        or trigger is None
        or trigger == record.request_comment_id
    ):
        return None
    workflow = f".github/workflows/{_APPLICATION_WORKFLOW}"
    if not _initial_test_save_workflow_qualified(
        _quality_content_blob(repository, token, rev, workflow, read=read)
    ):
        return None
    steps = dict(job.steps)
    if steps.get("Freshly authorize and apply repository-owned effects") != "success" or steps.get(
        "Upload exact external carrier plan"
    ) != ("skipped" if carrier is None else "success"):
        return None
    event = read(repository, token, f"issues/comments/{trigger}")
    if not isinstance(event, Mapping):
        return None
    stamp = _quality_time(event.get("created_at"))
    started = _quality_time(run.get("created_at"))
    if (
        event.get("id") != trigger
        or not _trusted_connector_comment(event, repository.split("/", 1)[0])
        or event.get("updated_at") != event.get("created_at")
        or stamp is None
        or started is None
        or stamp > started
    ):
        return None
    body = event.get("body")
    continuation = parse_application_continuation_request(body) if isinstance(body, str) else None
    if (
        continuation is None
        or continuation.issue_number != record.issue_number
        or continuation.original_request_comment_id != record.request_comment_id
        or continuation.accepted_decision_sha256 != accepted_decision_sha256
    ):
        return None
    if carrier is not None:
        if recovery is None or carrier.plan.authorization_revision != rev:
            return None
        document = recovery.document
        failure = document.get("failure_evidence")
        predecessor = document.get("predecessor")
        if (
            document.get("trigger_comment_id") != trigger
            or document.get("current_revision") != rev
            or not isinstance(failure, Mapping)
            or _accepted_recovery_boundary(failure) != "CARRIER"
            or failure.get("carrier_plan_id") != carrier.plan.plan_id
            or not isinstance(predecessor, Mapping)
            or predecessor.get("run_id") != continuation.predecessor_run_id
            or predecessor.get("run_attempt") != continuation.predecessor_run_attempt
            or predecessor.get("job_id") != continuation.predecessor_job_id
            or predecessor.get("artifact_id") != continuation.predecessor_artifact_id
            or predecessor.get("artifact_digest") != continuation.predecessor_artifact_digest
            or predecessor.get("failure_evidence_sha256") != continuation.failure_evidence_sha256
            or recovery.recovery_episode_sha256 != continuation.recovery_episode_sha256
        ):
            return None
    elif steps.get("Upload exact application recovery evidence") != "skipped":
        return None
    run_id = _positive_int(run.get("id"))
    if run_id is None:
        return None
    inventory = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=1, read=read
    )
    matching = (
        [] if inventory is None else [entry for entry in inventory if entry.get("id") == job.id]
    )
    if len(matching) != 1:
        return None
    terminal = matching[0]
    finished = _quality_time(terminal.get("completed_at"))
    run_end = _quality_time(run.get("updated_at"))
    if (
        terminal.get("name") != "apply"
        or terminal.get("status") != "completed"
        or terminal.get("conclusion") != "success"
        or finished is None
        or run_end is None
        or not started <= finished <= run_end
    ):
        return None
    exact = _read_bound_continuation_predecessor(
        repository,
        token,
        continuation,
        record,
        accepted_decision_sha256,
        read=read,
        artifact_reader=read_github_artifact_bytes,
    )
    if not isinstance(exact, ApplicationExceptionArtifact) or not _initial_test_save_attempt(
        record,
        exact,
        repository=repository,
        token=token,
        default_branch=branch,
        current_revision=rev,
        current_comment_id=trigger,
        history_not_after=finished,
    ):
        return None
    return rev


@dataclass(frozen=True)
class _MarkerCarrierProducer:
    carrier: QualifiedCarrierPlan
    run: Mapping[str, object]
    job: QualifiedApplicationJob
    upload_window: tuple[datetime, datetime] | None


def _continued_marker_carrier_producer(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    digest: str,
    run: Mapping[str, object],
    job: QualifiedApplicationJob,
    carrier: QualifiedCarrierPlan | None,
    recovery: ApplicationRecoveryArtifact | None,
    read: GitHubReader,
    original_origin: tuple[datetime, datetime] | None = None,
) -> _MarkerCarrierProducer | None:
    """Bind the one continuation to its actual Carrier producer and immutable ACCEPT."""
    request = _accepted_marker_request(record)
    if (
        recovery is None
        or request is None
        or recovery.run_id != run.get("id")
        or recovery.run_attempt != run.get("run_attempt")
        or recovery.job_id != job.id
        or recovery.request_comment_id != record.request_comment_id
        or recovery.accepted_decision_sha256 != digest
        or recovery.recovery_attempt != 2
        or recovery.recovery_episode_sha256 == ""
        or recovery.document.get("current_revision") != run.get("head_sha")
    ):
        return None
    title = run.get("display_title")
    trigger = parse_application_run_name(title) if isinstance(title, str) else None
    if (
        trigger is None
        or trigger == record.request_comment_id
        or recovery.document.get("trigger_comment_id") != trigger
    ):
        return None
    failure = recovery.document.get("failure_evidence")
    predecessor = recovery.document.get("predecessor")
    event = read(repository, token, f"issues/comments/{trigger}")
    stamp = _quality_time(_comment_time(event)) if isinstance(event, Mapping) else None
    started = _quality_time(run.get("created_at"))
    if (
        not isinstance(failure, Mapping)
        or not isinstance(predecessor, Mapping)
        or not isinstance(event, Mapping)
        or event.get("id") != trigger
        or not _trusted_connector_comment(event, repository.split("/", 1)[0])
        or event.get("updated_at") != event.get("created_at")
        or stamp is None
        or started is None
        or stamp > started
    ):
        return None
    if carrier is None:
        # A skipped upload is not proof of settlement. Only the existing
        # terminal post-effect artifact can lead to readback of the old Plan.
        if (
            run.get("conclusion") != "success"
            or job.conclusion != "success"
            or job.steps is None
            or ("Freshly authorize and apply repository-owned effects", "success") not in job.steps
            or [
                outcome
                for name, outcome in job.steps
                if name == "Upload exact external carrier plan"
            ]
            != ["skipped"]
            or any(
                recovery.document.get(key) != value
                for key, value in (
                    ("issue_number", record.issue_number),
                    ("role", record.role),
                    ("action", record.action),
                    ("authorization_revision", record.authorization_revision),
                )
            )
            or recovery.continuation_eligible
            or _accepted_recovery_boundary(failure) != "POST_EFFECT_RESULT"
        ):
            return None
    elif (
        carrier.request_comment_id != record.request_comment_id
        or carrier.run_id != recovery.run_id
        or carrier.run_attempt != recovery.run_attempt
        or carrier.plan.authorization_revision == record.authorization_revision
        or carrier.plan.authorization_revision != run.get("head_sha")
        or _accepted_recovery_boundary(failure) != "CARRIER"
        or failure.get("carrier_plan_id") != carrier.plan.plan_id
        or _marker_plan_objects(
            repository,
            request,
            WorkerRequest(record.issue_number, record.role, record.action),
            carrier.plan,
        )
        is None
    ):
        return None
    body = event.get("body")
    wire = parse_application_continuation_request(body) if isinstance(body, str) else None
    if (
        wire is None
        or not _continuation_matches_accepted_decision(repository, wire, record, digest)
        or wire.recovery_episode_sha256 != recovery.recovery_episode_sha256
        or wire.predecessor_run_id == recovery.run_id
        or any(
            predecessor.get(field) != value
            for field, value in (
                ("run_id", wire.predecessor_run_id),
                ("run_attempt", wire.predecessor_run_attempt),
                ("job_id", wire.predecessor_job_id),
                ("artifact_id", wire.predecessor_artifact_id),
                ("artifact_digest", wire.predecessor_artifact_digest),
                ("failure_evidence_sha256", wire.failure_evidence_sha256),
            )
        )
    ):
        return None
    # The same exact old native snapshot supplies both artifacts. No persisted
    # data or earlier invocation authorizes this resumed producer.
    original_reads: dict[str, object] = {}

    def read_original(repo: str, credential: str, path: str) -> object:
        if path not in original_reads:
            original_reads[path] = read(repo, credential, path)
        return original_reads[path]

    original = _read_bound_continuation_predecessor(
        repository,
        token,
        wire,
        record,
        digest,
        read=read_original,
        artifact_reader=read_github_artifact_bytes,
    )
    if not isinstance(original, ApplicationRecoveryArtifact) or (
        original.recovery_attempt != 1
        or original.run_attempt != 1
        or original.document.get("current_revision") != record.authorization_revision
        or original.document.get("trigger_comment_id") != record.request_comment_id
    ):
        return None
    recovered_run = read_original(repository, token, f"actions/runs/{original.run_id}")
    branch = run.get("head_branch")
    if (
        not isinstance(recovered_run, Mapping)
        or not isinstance(branch, str)
        or any(
            recovered_run.get(key) != value
            for key, value in {
                "id": original.run_id,
                "run_attempt": original.run_attempt,
                "head_sha": record.authorization_revision,
                "head_branch": branch,
                "path": f".github/workflows/{_APPLICATION_WORKFLOW}",
                "event": "issue_comment",
                "status": "completed",
                "conclusion": "success",
                "display_title": render_application_run_name(record.request_comment_id),
            }.items()
        )
        or any(
            not isinstance(origin := recovered_run.get(key), Mapping)
            or origin.get("full_name") != repository
            for key in ("repository", "head_repository")
        )
    ):
        return None
    jobs = github_complete_run_jobs(
        repository,
        token,
        run_id=original.run_id,
        run_attempt=original.run_attempt,
        read=read_original,
    )
    original_job = None if jobs is None else jobs.single_apply
    if original_job is None or original_job.id != original.job_id:
        return None
    upload_window = None
    if carrier is None:
        if original_origin is None:
            return None
        ingress_at, accepted_at = original_origin
        original_created = _quality_time(recovered_run.get("created_at"))
        original_finished = _quality_time(recovered_run.get("updated_at"))
        if (
            original_created is None
            or original_finished is None
            or not ingress_at <= original_created <= accepted_at <= original_finished <= stamp
            or not original.continuation_eligible
            or any(
                original.document.get(key) != recovery.document.get(key)
                for key in ("issue_number", "role", "action", "authorization_revision")
            )
        ):
            return None
        upload_window = _marker_carrier_upload_window(
            read_original(repository, token, f"actions/jobs/{original_job.id}"),
            run=recovered_run,
            job=original_job,
            source_at=accepted_at,
        )
        if upload_window is None:
            return None
    old = _qualified_carrier_for_application_run(
        repository,
        token,
        record.request_comment_id,
        run=recovered_run,
        run_id=original.run_id,
        run_attempt=original.run_attempt,
        job=original_job,
        record=record,
        read=read_original,
        upload_window=upload_window,
    )
    old_failure = original.document.get("failure_evidence")
    if (
        old is None
        or old.plan.authorization_revision != record.authorization_revision
        or not isinstance(old_failure, Mapping)
        or _accepted_recovery_boundary(old_failure) != "CARRIER"
        or old_failure.get("carrier_plan_id") != old.plan.plan_id
        or _marker_plan_objects(
            repository,
            request,
            WorkerRequest(record.issue_number, record.role, record.action),
            old.plan,
        )
        is None
    ):
        return None
    if carrier is not None:
        return _MarkerCarrierProducer(carrier, run, job, None)
    return _MarkerCarrierProducer(old, recovered_run, original_job, upload_window)


def _saved_development_quality_obligation(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    accepted_decision_sha256: str,
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    run: Mapping[str, object],
    job: QualifiedApplicationJob,
    read: GitHubReader,
    prospective_only: bool = False,
    historical_correction: HistoricalCorrectionObservation | None = None,
    marker_producer: CarrierPlan | None = None,
    resumed_carrier: QualifiedCarrierPlan | None = None,
    resumed_recovery: ApplicationRecoveryArtifact | None = None,
    settled_marker_readback: bool = False,
    observed_successor: tuple[str, str] | None = None,
) -> NativeQualityObligation | None:
    """Use the existing physical Original and canonical materialization witness."""
    source = WorkerRequest(record.issue_number, record.role, record.action)
    if (
        job.status != "completed"
        or job.conclusion not in ("success", "failure", *_QUALITY_NO_VERDICT)
        or run.get("status") != "completed"
        or run.get("conclusion") != job.conclusion
        or run.get("path") != f".github/workflows/{_APPLICATION_WORKFLOW}"
        or run.get("event") != "issue_comment"
    ):
        return None
    repo = read(repository, token, "")
    origin, head = run.get("repository"), run.get("head_repository")
    default_branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
    if (
        not isinstance(repo, Mapping)
        or repo.get("full_name") != repository
        or not isinstance(default_branch, str)
        or not default_branch
        or run.get("head_branch") != default_branch
        or not isinstance(origin, Mapping)
        or origin.get("full_name") != repository
        or not isinstance(head, Mapping)
        or head.get("full_name") != repository
    ):
        return None
    matches = [
        comment
        for comment in issue_comments
        if is_github_actions_comment(comment)
        and isinstance(comment.get("body"), str)
        and parse_application_decision(cast(str, comment["body"])) == record
    ]
    if len(matches) != 1:
        return None
    comment = matches[0]
    accepted_at = comment.get("created_at")
    comment_id = _positive_int(comment.get("id"))
    if (
        not isinstance(accepted_at, str)
        or _quality_time(accepted_at) is None
        or comment.get("updated_at") != accepted_at
        or comment_id is None
        or comment.get("issue_url")
        != github_repository_api_url(repository, f"issues/{record.issue_number}")
    ):
        return None
    observed = read(repository, token, f"issues/comments/{comment_id}")
    if (
        not isinstance(observed, Mapping)
        or not is_github_actions_comment(observed)
        or any(
            observed.get(key) != comment.get(key)
            for key in ("id", "body", "issue_url", "created_at", "updated_at")
        )
        or hashlib.sha256(cast(str, comment["body"]).encode()).hexdigest()
        != accepted_decision_sha256
    ):
        return None
    resumed = run.get("head_sha") != record.authorization_revision
    original = _qualified_physical_original_accepted_effects(
        record=record, source=source, repository=repository, token=token, read=read
    )
    if original is None or not _implementation_development_save(
        original, include_task_markers=not resumed or marker_producer is not None
    ):
        return None
    payload = json.loads(original.effects[0].payload_json)
    physical_marker = not _implementation_development_save(original, include_task_markers=False)

    correction_id = None
    quality_not_before = None
    if prospective_only:
        # The existing Application owns complete independent Source/PR/readback
        # qualification. Its proof is not a substitute for the old Effect.
        correction = _qualified_forward_correction_witness(
            record=record,
            source=source,
            original_payload=payload,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            prospective_only=True,
            historical_correction=historical_correction,
        )
        if correction is None or getattr(correction, "prospective", False) is not True:
            return None
        original_request = find_materialization_payload(payload, source)
        proof = correction.materialization
        target, witness = proof.target, proof.witness
        correction_id = _positive_int(correction.human_comment_id)
        qualified_at = getattr(correction, "qualified_at", None)
        corrected_time, original_time = _quality_time(qualified_at), _quality_time(accepted_at)
        if (
            correction_id is None
            or correction_id in {record.request_comment_id, comment_id}
            or not isinstance(qualified_at, str)
            or corrected_time is None
            or original_time is None
            or corrected_time <= original_time
            or original_request is None
            or original_request.pr_number != correction.repair_pr
            or target is None
            or witness is None
            or target.pr_number != correction.repair_pr
            or target.branch != original_request.branch
            or witness.revision != correction.repair_head
            or sorted(witness.desired_blobs)
            != sorted((file.path, file.blob_sha) for file in original_request.files)
            or witness.revisions.current_default != current_revision
            or witness.revisions.carrier_base != original_request.base_sha
            or len(
                {
                    original_request.base_sha,
                    current_revision,
                    witness.revisions.mutation_preimage,
                    correction.repair_head,
                }
            )
            != 4
        ):
            return None
        quality_not_before = qualified_at
    else:
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=record.authorization_revision,
            accepted_intent=True,
            allow_pending_continuation=observed_successor is not None,
            accepted_successor_routing=observed_successor,
            physical_marker_save=physical_marker,
            settled_marker_readback=settled_marker_readback and physical_marker,
            original_development_witness=not physical_marker and not resumed,
            marker_producer_plan=marker_producer,
        )
    target, witness = proof.target, proof.witness
    if (
        proof.disposition != "COMPLETE"
        or target is None
        or witness is None
        or target.repository != repository
        or target.change != record.change
        or target.branch is None
    ):
        return None
    if resumed_carrier is not None:
        plan = resumed_carrier.plan
        if (
            plan.operation != "pull-request-head-update"
            or plan.force
            or plan.requested.get("force") is not False
            or plan.target.get("pull_request_number") != target.pr_number
            or plan.target.get("ref") != f"refs/heads/{target.branch}"
            or plan.expected.get("ref_sha") != witness.revisions.mutation_preimage
            or plan.requested.get("sha") != witness.revision
            or plan.requested.get("commit_parents")
            != [witness.revisions.authored_parent or witness.revisions.mutation_preimage]
        ):
            return None
    # Only an observed durable W can consume a bounded historic handoff.
    # Later work does not become authority here; the existing settled-prefix
    # owner independently qualifies its dispatch and the exact W gates.
    if (
        resumed
        and marker_producer is None
        and (
            prospective_only
            or _resumed_test_save_revision(
                repository,
                token,
                record=record,
                accepted_decision_sha256=accepted_decision_sha256,
                run=run,
                job=job,
                read=read,
                carrier=resumed_carrier,
                recovery=resumed_recovery,
            )
            is None
        )
    ):
        return None
    blob = _quality_workflow_blob(repository, token, current_revision, read=read)
    if blob is None:
        return None
    return NativeQualityObligation(
        witness.revision,
        target.branch,
        blob,
        _development_quality_gate_id(
            repository,
            record,
            accepted_decision_sha256,
            witness.revision,
            target.branch,
            blob,
            forward_correction_comment_id=correction_id,
        ),
        accepted_at,
        default_branch,
        witness.observed_carrier_revision or target.revision,
        witness.revisions.carrier_base,
        forward_correction_comment_id=correction_id,
        quality_not_before=quality_not_before,
        marker_normalized=witness.native_marker_normalized,
        marker_effect_revision=witness.revision if physical_marker else None,
        marker_projection=witness.marker_projection,
        apply_definition_unchanged=witness.apply_definition_unchanged,
    )


def _original_marker_obligation_matches_plan(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    obligation: NativeQualityObligation,
    carrier: QualifiedCarrierPlan,
) -> bool:
    """Join the original native plan to the exact canonical Materialization witness."""
    marker = _accepted_marker_request(record)
    if (
        marker is None
        or obligation.marker_effect_revision != obligation.revision
        or carrier.plan.authorization_revision != record.authorization_revision
        or (
            objects := _marker_plan_objects(
                repository,
                marker,
                WorkerRequest(record.issue_number, record.role, record.action),
                carrier.plan,
                allow_direct=not obligation.marker_normalized,
            )
        )
        is None
    ):
        return False
    parent, target, tree = objects
    commit, parents = _proof_commit(repository, token, target)
    actual_tree = commit.get("tree")
    return (
        target == obligation.revision
        and (parent != marker.base_sha) == obligation.marker_normalized
        and parents == (parent,)
        and isinstance(actual_tree, Mapping)
        and actual_tree.get("sha") == tree
    )


def _marker_carrier_upload_window(
    exact_job: object,
    *,
    run: Mapping[str, object],
    job: QualifiedApplicationJob,
    source_at: datetime,
    continued: bool = False,
) -> tuple[datetime, datetime] | None:
    if (
        not isinstance(exact_job, Mapping)
        or any(
            exact_job.get(key) != expected
            for key, expected in (
                ("id", job.id),
                ("run_id", run.get("id")),
                ("run_attempt", 1),
                ("head_sha", run.get("head_sha")),
                ("name", "apply"),
                ("status", "completed"),
                ("conclusion", "success"),
            )
        )
        or (job.status, job.conclusion, run.get("conclusion"))
        != ("completed", "success", "success")
    ):
        return None
    started, finished = (
        _quality_time(exact_job.get(key)) for key in ("started_at", "completed_at")
    )
    run_started = _quality_time(run.get("run_started_at"))
    run_finished = _quality_time(run.get("updated_at"))
    steps = exact_job.get("steps")
    if (
        started is None
        or finished is None
        or run_started is None
        or run_finished is None
        or not isinstance(steps, list)
    ):
        return None
    if not run_started <= started <= finished <= run_finished:
        return None
    if continued and not source_at <= run_started:
        return None
    if not continued and not started <= source_at <= finished:
        return None
    uploads = [
        step
        for step in steps
        if isinstance(step, Mapping) and step.get("name") == "Upload exact external carrier plan"
    ]
    if len(uploads) != 1 or uploads[0].get("conclusion") != "success":
        return None
    began, ended = (_quality_time(uploads[0].get(key)) for key in ("started_at", "completed_at"))
    if began is None or ended is None or not max(source_at, started) <= began <= ended <= finished:
        return None
    return began, ended


def _application_job(
    repository: str,
    token: str,
    request_comment_id: int,
    *,
    read: GitHubReader,
    record: ApplicationDecisionRecord | None = None,
    transport_comment_ids: tuple[int, ...] = (),
    accepted_decision_sha256: str | None = None,
    recent_comments: tuple[Mapping[str, object], ...] = (),
    current_dispatch_request_comment_id: int | None = None,
    current_revision: str | None = None,
    issue_comments: tuple[Mapping[str, object], ...] = (),
    historical_correction: HistoricalCorrectionObservation | None = None,
    marker_continuation: tuple[int, ApplicationContinuationRequest, str] | None = None,
    marker_origin: tuple[datetime, datetime, str] | None = None,
    marker_readback_only: bool = False,
    marker_observed_successor: tuple[str, str] | None = None,
    marker_original_origin: tuple[datetime, datetime] | None = None,
    own_ingress_at: datetime | None = None,
    initial_dispatch_runs: Callable[[], tuple[Mapping[str, object], ...] | None] | None = None,
    observed_marker_runs: tuple[Mapping[str, object], ...] | None = None,
) -> ApplicationCompletion:
    """Locate one exact application run and prefer its durable carrier handoff."""

    if marker_origin is not None:
        own_ingress_at = marker_origin[0]
    if own_ingress_at is None:
        runs = _application_runs(
            repository,
            token,
            request_comment_id,
            read=read,
            transport_comment_ids=transport_comment_ids,
        )
    else:
        titles = {
            render_application_run_name(comment_id): comment_id
            for comment_id in transport_comment_ids or (request_comment_id,)
        }
        observed_runs = (
            observed_marker_runs
            if observed_marker_runs is not None
            else _causal_application_runs(
                repository,
                token,
                own_ingress_at,
                titles=titles,
                read=read,
                refuse=lambda _: None,
                latest=marker_origin[1]
                if marker_origin is not None and not transport_comment_ids
                else None,
            )
        )
        runs = (
            None
            if observed_runs is None
            else tuple(row for row in observed_runs if row.get("display_title") in titles)
        )
    if runs is None or not runs:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-unavailable",
            request_comment_id=request_comment_id,
        )
    if len(runs) > 1:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-identity-ambiguous",
            request_comment_id=request_comment_id,
        )
    run = runs[0]

    run_id = _positive_int(run.get("id"))
    run_attempt = _positive_int(run.get("run_attempt"))
    if run_id is None or run_attempt is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-identity-incomplete",
            request_comment_id=request_comment_id,
        )
    if marker_origin is not None:
        owner = run.get("repository")
        head_owner = run.get("head_repository")
        created = _quality_time(run.get("created_at"))
        producer_revision = run.get("head_sha")
        if (
            created is None
            or created < marker_origin[0]
            or (not transport_comment_ids and created > marker_origin[1])
            or run_attempt != 1
            or run.get("head_branch") != marker_origin[2]
            or run.get("event") != "issue_comment"
            or run.get("path") != f".github/workflows/{_APPLICATION_WORKFLOW}"
            or record is None
            or not isinstance(producer_revision, str)
            or _SHA.fullmatch(producer_revision) is None
            or (not transport_comment_ids and producer_revision != record.authorization_revision)
            or not isinstance(owner, Mapping)
            or owner.get("full_name") != repository
            or not isinstance(head_owner, Mapping)
            or head_owner.get("full_name") != repository
        ):
            return ApplicationCompletion(
                "INVALID", "application-completion-run-identity-incomplete", request_comment_id
            )
        if (
            transport_comment_ids
            and producer_revision != current_revision
            and (
                not marker_readback_only
                or not isinstance(current_revision, str)
                or _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=producer_revision,
                    current_revision=current_revision,
                    read=read,
                )
                is None
            )
        ):
            return ApplicationCompletion(
                "INVALID", "application-completion-run-identity-incomplete", request_comment_id
            )
    if run.get("status") != "completed":
        return ApplicationCompletion(
            "RESUMABLE",
            "application-completion-in-progress",
            request_comment_id=request_comment_id,
        )
    inventory = github_complete_run_jobs(
        repository, token, run_id=run_id, run_attempt=run_attempt, read=read
    )
    if inventory is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-job-list-incomplete",
            request_comment_id=request_comment_id,
        )
    job = inventory.single_apply
    if job is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-job-identity-ambiguous",
            request_comment_id=request_comment_id,
        )
    job_id = job.id
    upload_window = None
    if marker_origin is not None and (
        job.steps is not None and ("Upload exact external carrier plan", "success") in job.steps
    ):
        exact_job = read(repository, token, f"actions/jobs/{job_id}")
        upload_window = _marker_carrier_upload_window(
            exact_job,
            run=run,
            job=job,
            source_at=marker_origin[1],
            continued=bool(transport_comment_ids),
        )
        if upload_window is None:
            return ApplicationCompletion(
                "INVALID", "application-completion-carrier-evidence-invalid", request_comment_id
            )

    if marker_readback_only and transport_comment_ids:
        # An observer that emits no new Plan reads the original producer's
        # effect. A continuation that emits a replacement binds its own Plan.
        saved = None
        producer_window = upload_window
        if record is not None and accepted_decision_sha256 is not None and current_revision:
            actions_reads: dict[str, object] = {}

            def read_actions_once(repo: str, credential: str, path: str) -> object:
                if path not in actions_reads:
                    actions_reads[path] = read(repo, credential, path)
                return actions_reads[path]

            try:
                carrier = _qualified_carrier_for_application_run(
                    repository,
                    token,
                    request_comment_id,
                    run=run,
                    run_id=run_id,
                    run_attempt=run_attempt,
                    job=job,
                    record=record,
                    read=read_actions_once,
                    upload_window=upload_window,
                )
                recovery = read_application_recovery_artifact(
                    repository,
                    token,
                    run_id=run_id,
                    run_attempt=run_attempt,
                    job_id=job_id,
                    request_comment_id=request_comment_id,
                    accepted_decision_sha256=accepted_decision_sha256,
                    read=read_actions_once,
                    artifact_reader=read_github_artifact_bytes,
                    strict_read=True,
                )
                producer = _continued_marker_carrier_producer(
                    repository,
                    token,
                    record=record,
                    digest=accepted_decision_sha256,
                    run=run,
                    job=job,
                    carrier=carrier,
                    recovery=recovery,
                    read=read_actions_once,
                    original_origin=marker_original_origin,
                )
                if producer is not None:
                    saved = _saved_development_quality_obligation(
                        repository,
                        token,
                        record=record,
                        accepted_decision_sha256=accepted_decision_sha256,
                        issue_comments=issue_comments,
                        current_revision=current_revision,
                        run=producer.run,
                        job=producer.job,
                        read=read,
                        marker_producer=None if carrier is None else producer.carrier.plan,
                        resumed_carrier=carrier,
                        resumed_recovery=recovery,
                        settled_marker_readback=marker_readback_only,
                        observed_successor=marker_observed_successor,
                    )
                    if carrier is None:
                        producer_window = producer.upload_window
                        if saved is not None and not _original_marker_obligation_matches_plan(
                            repository,
                            token,
                            record=record,
                            obligation=saved,
                            carrier=producer.carrier,
                        ):
                            saved = None
            except (OSError, RuntimeError, TypeError, ValueError):
                saved = None
        if (
            saved is None
            or producer_window is None
            or not saved.marker_normalized
            or saved.marker_effect_revision != saved.revision
        ):
            return ApplicationCompletion(
                "INVALID", "development-current-marker-readback-unqualified"
            )
        # A later carrier head is not attributed to this immutable effect.
        # The settled prefix independently qualifies any later accepted save.
        return ApplicationCompletion(
            "RESUMABLE",
            (
                "verification-obligation-pending"
                if saved.carrier_revision == saved.revision
                else "application-completion-historical-save-unsettled"
            ),
            request_comment_id=request_comment_id,
            job_id=job_id,
            quality_obligation=replace(
                saved, quality_not_before=producer_window[0].isoformat().replace("+00:00", "Z")
            ),
        )

    # A physical-only accepted save has no formal consequence to replay.
    # Only a terminal native Application plus the canonical write witness can
    # expose its outstanding verification gate; unknown writes stay in the
    # existing recovery path.
    if record is not None and accepted_decision_sha256 is not None and current_revision:
        try:
            source = WorkerRequest(record.issue_number, record.role, record.action)
            batch = parse_effect_batch(
                record.raw_worker_result, source, authorized_change=record.change
            )
            if _implementation_development_save(batch):
                obligation = _saved_development_quality_obligation(
                    repository,
                    token,
                    record=record,
                    accepted_decision_sha256=accepted_decision_sha256,
                    issue_comments=issue_comments,
                    current_revision=current_revision,
                    run=run,
                    job=job,
                    read=read,
                    settled_marker_readback=marker_readback_only,
                    observed_successor=marker_observed_successor,
                )
                if obligation is not None and marker_origin is not None:
                    # Read the original producer's exact plan, not the plans
                    # for historical intents. The Materialization witness above
                    # already re-read H/N/T, full tree, PR and live refs.
                    marker = _accepted_marker_request(record)
                    plan = (
                        None
                        if marker is None or upload_window is None
                        else _qualified_carrier_for_application_run(
                            repository,
                            token,
                            request_comment_id,
                            run=run,
                            run_id=run_id,
                            run_attempt=run_attempt,
                            job=job,
                            record=record,
                            read=read,
                            upload_window=upload_window,
                        )
                    )
                    if plan is None or not _original_marker_obligation_matches_plan(
                        repository, token, record=record, obligation=obligation, carrier=plan
                    ):
                        obligation = None
                if obligation is not None:
                    return ApplicationCompletion(
                        "RESUMABLE",
                        (
                            "verification-obligation-pending"
                            if obligation.carrier_revision == obligation.revision
                            else "application-completion-historical-save-unsettled"
                        ),
                        request_comment_id=request_comment_id,
                        job_id=job_id,
                        quality_obligation=obligation,
                    )
        except (HTTPError, OSError, RuntimeError, TypeError, ValueError):
            # Failure to prove the saved work is never a verification target.
            pass

    if marker_readback_only:
        return ApplicationCompletion("INVALID", "development-current-marker-readback-unqualified")

    # Reconcile the final durable Effect for a terminal no-carrier run before
    # considering optional recovery/diagnostic artifacts. Error text is not a
    # completion predicate: only immutable intent, exhausted writer paths and
    # a monotonic negative postcondition can prove ABORTED.
    if record is not None and accepted_decision_sha256 is not None:
        try:
            if _qualified_unapplied_terminal_carrier_effect(
                repository,
                token,
                record=record,
                run=run,
                job=job,
                run_id=run_id,
                run_attempt=run_attempt,
                read=read,
            ):
                return ApplicationCompletion(
                    "ABORTED",
                    "application-completion-terminal-effect-not-applied",
                    request_comment_id=request_comment_id,
                )
        except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            return ApplicationCompletion(
                "INVALID",
                "application-completion-effect-evidence-unavailable",
                request_comment_id=request_comment_id,
            )

    recovery_artifact: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = None
    if (
        record is not None
        and accepted_decision_sha256 is not None
        and isinstance(run.get("head_sha"), str)
    ):
        try:
            steps = job.steps
            # Both native Application stages can fail after ACCEPT. The
            # complete attempt-scoped job inventory selects the evidence type,
            # not the Role, error message or the historical request shape.
            stage = application_artifact_stage(steps)
            if stage == "INVALID":
                return ApplicationCompletion(
                    "INVALID",
                    "application-completion-artifact-writers-ambiguous",
                    request_comment_id=request_comment_id,
                )
            has_exception = stage in {"PRE_EXCEPTION", "POST_EXCEPTION"}
            accepted_effects: object = None
            try:
                accepted_document = json.loads(record.raw_worker_result)
                if isinstance(accepted_document, Mapping):
                    accepted_effects = accepted_document.get("requested_effects")
            except json.JSONDecodeError:
                pass
            # A v2 semantic projection may elide the physical Original.
            # Only the shared Application source qualifier can establish it.
            # Carrier-owned PR writes retain the distinct terminal negative
            # postcondition path above; the native upload step alone cannot
            # reclassify a merge as an Application-owned Effect.
            has_original_effect = isinstance(accepted_effects, list) and bool(accepted_effects)
            legacy_activation = (record.role, record.action, record.change) == (
                "lead",
                "propose-change",
                "unset",
            )
            physical_exception_source = False
            if has_exception and accepted_effects == [] and not legacy_activation:
                try:
                    original = _qualified_physical_original_accepted_effects(
                        record=record,
                        source=WorkerRequest(record.issue_number, record.role, record.action),
                        repository=repository,
                        token=token,
                        read=read,
                    )
                    if original is not None:
                        physical_exception_source = not original.effects
                        if (
                            len(original.effects) == 1
                            and original.effects[0].kind == "github-mutation"
                        ):
                            payload = json.loads(original.effects[0].payload_json)
                            physical_exception_source = (
                                isinstance(payload, Mapping)
                                and payload.get("operation") == "application-materialize"
                            )
                except (HTTPError, OSError, RuntimeError, TypeError, ValueError):
                    # Unqualified source never licenses a different artifact
                    # or converts uncertainty into absence/no-write proof.
                    physical_exception_source = False
            if has_exception and (
                has_original_effect or legacy_activation or physical_exception_source
            ):
                recovery_artifact = read_application_exception_artifact(
                    repository,
                    token,
                    run_id=run_id,
                    run_attempt=run_attempt,
                    job_id=job_id,
                    record=record,
                    accepted_decision_sha256=accepted_decision_sha256,
                    read=read,
                    artifact_reader=read_github_artifact_bytes,
                    strict_read=True,
                )
            else:
                recovery_artifact = read_application_recovery_artifact(
                    repository,
                    token,
                    run_id=run_id,
                    run_attempt=run_attempt,
                    job_id=job_id,
                    request_comment_id=record.request_comment_id,
                    accepted_decision_sha256=accepted_decision_sha256,
                    read=read,
                    artifact_reader=read_github_artifact_bytes,
                    strict_read=True,
                )
        except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            # A failed/incomplete evidence read is not an observed absent
            # legacy artifact. Never reclassify source failure as NO_WRITE.
            return ApplicationCompletion(
                "INVALID",
                "application-completion-recovery-evidence-unavailable",
                request_comment_id=request_comment_id,
            )

    if recovery_artifact is None or accepted_decision_sha256 is None:
        # The pre-recovery-protocol job can be identified from its *actual*
        # completed Actions step list.  This is missing historical evidence,
        # never a proof of zero writes or permission to rerun the old job.
        steps = job.steps
        legacy_no_upload_step = (
            record is not None
            and accepted_decision_sha256 is not None
            and job.status == "completed"
            and job.conclusion == "failure"
            and steps is not None
            and ("Freshly authorize and apply repository-owned effects", "failure") in steps
            and not any(
                name
                in {
                    "Upload exact application recovery evidence",
                    "Upload final exact application recovery evidence",
                }
                for name, _conclusion in steps
            )
            and any(name == "Complete job" for name, _conclusion in steps)
        )
        return ApplicationCompletion(
            "INVALID",
            (
                "application-completion-legacy-recovery-upload-unavailable"
                if legacy_no_upload_step
                else "application-completion-recovery-evidence-missing"
            ),
            request_comment_id=request_comment_id,
            job_id=job_id if legacy_no_upload_step else None,
        )
    if isinstance(recovery_artifact, ApplicationExceptionArtifact):
        if record is None:
            return ApplicationCompletion("INVALID", "application-exception-acceptance-missing")
        proof = classify_application_exception_recovery(
            record=record,
            artifact=recovery_artifact,
            repository=repository,
            token=token,
            expected_revision=current_revision,
        )
        unresolved = _unresolved_accepted_proof_completion(
            proof,
            origin="EXCEPTION",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
            accepted_record=record,
            accepted_decision_sha256=accepted_decision_sha256,
        )
        if unresolved is not None:
            if (
                current_revision
                and recovery_artifact.document.get("mutation_status")
                == "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"
                and (record.role, record.action, record.result_kind)
                == ("executor", "implement-change", "more-implementation-required")
            ):
                try:
                    correction_obligation = _saved_development_quality_obligation(
                        repository,
                        token,
                        record=record,
                        accepted_decision_sha256=accepted_decision_sha256,
                        issue_comments=issue_comments,
                        current_revision=current_revision,
                        run=run,
                        job=job,
                        read=read,
                        prospective_only=True,
                        historical_correction=historical_correction,
                    )
                except (HTTPError, OSError, RuntimeError, TypeError, ValueError):
                    correction_obligation = None
                if correction_obligation is not None:
                    return replace(unresolved, quality_obligation=correction_obligation)
            return unresolved
        return ApplicationCompletion(
            "RESUMABLE",
            "application-completion-continuation-required",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
        )

    prior_failures = cast(
        list[str],
        recovery_artifact.document["prior_failure_evidence_sha256"],
    )
    if recovery_artifact.failure_evidence_sha256 in prior_failures:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-recovery-evidence-repeated",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
        )

    recovery_failure = recovery_artifact.document.get("failure_evidence")
    post_effect_candidate = bool(
        not recovery_artifact.continuation_eligible
        and isinstance(recovery_failure, Mapping)
        and _accepted_recovery_boundary(recovery_failure) == "POST_EFFECT_RESULT"
    )
    post_effect_proof = (
        classify_post_effect_result_recovery(
            record=record,
            artifact=recovery_artifact,
            repository=repository,
            token=token,
        )
        if post_effect_candidate and record is not None
        else None
    )
    post_effect_proven = bool(
        post_effect_proof is not None and post_effect_proof.continuation == "CONTINUE"
    )
    if post_effect_candidate:
        if post_effect_proof is None:
            return ApplicationCompletion(
                "INVALID",
                "application-completion-recovery-proof-missing",
                request_comment_id=request_comment_id,
                recovery_artifact=recovery_artifact,
            )
        unresolved = _unresolved_accepted_proof_completion(
            post_effect_proof,
            origin="POST_EFFECT",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
            accepted_record=record,
            accepted_decision_sha256=accepted_decision_sha256,
        )
        if unresolved is not None:
            return unresolved

    if record is not None:
        try:
            qualified_carrier = _qualified_carrier_for_application_run(
                repository,
                token,
                request_comment_id,
                run=run,
                run_id=run_id,
                run_attempt=run_attempt,
                job=job,
                record=record,
                read=read,
                upload_window=upload_window,
            )
        except (OSError, RuntimeError, ValueError):
            return ApplicationCompletion(
                "INVALID",
                "application-completion-carrier-evidence-invalid",
                request_comment_id=request_comment_id,
                recovery_artifact=recovery_artifact,
            )
        if qualified_carrier is not None:
            if not recovery_artifact.continuation_eligible and not post_effect_proven:
                return ApplicationCompletion(
                    "INVALID",
                    "application-completion-carrier-recovery-evidence-incomplete",
                    request_comment_id=request_comment_id,
                    qualified_carrier=qualified_carrier,
                    recovery_artifact=recovery_artifact,
                )
            if _normal_merge_plan(qualified_carrier.plan):
                branch = run.get("head_branch")
                merge_state, merge_refusal = _merge_carrier_live_admission(
                    repository,
                    token,
                    record=record,
                    recovery=recovery_artifact,
                    qualified=qualified_carrier,
                    comments=recent_comments,
                    current_revision=current_revision,
                    default_branch=branch,
                    producer_completed_at=_quality_time(run.get("updated_at")),
                    dispatch_boundary=current_dispatch_request_comment_id,
                    read=read,
                )
                if merge_state == "COMPLETE":
                    return ApplicationCompletion(
                        "RESUMABLE",
                        "application-completion-continuation-required",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
                if (
                    merge_state == "BASE_REFUSED"
                    and merge_refusal is not None
                    and isinstance(branch, str)
                ):
                    denial = _merge_terminal_handoff_reason(
                        repository,
                        token,
                        recovery=recovery_artifact,
                        qualified=qualified_carrier,
                        receipt=merge_refusal,
                        runtime_comments=recent_comments,
                        dispatch_boundary=current_dispatch_request_comment_id,
                        default_branch=branch,
                        read=read,
                    )
                    return ApplicationCompletion(
                        "RESUMABLE" if denial is None else "INVALID",
                        denial or "application-completion-continuation-required",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
                if merge_state != "PENDING":
                    return ApplicationCompletion(
                        "INVALID",
                        "application-completion-carrier-outcome-incomplete",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
            outcome_source = WorkerRequest(
                record.issue_number,
                record.role,
                record.action,
            )
            manifest = _lead_carrier_materialization(record)
            scoped = (
                manifest is not None
                and manifest.pr_number is not None
                and qualified_carrier.plan.operation == "pull-request-head-update"
            )
            marker = _accepted_marker_request(record)
            scoped_marker = marker_origin is not None and marker is not None
            refusals: list[_CarrierBaseRefusal] = []
            outcome_state, outcome_reason = _carrier_outcome_status(
                recent_comments=recent_comments,
                owner=repository.split("/", 1)[0],
                repository=repository,
                source=outcome_source,
                record=record,
                accepted_decision_sha256=accepted_decision_sha256,
                recovery_artifact=recovery_artifact,
                qualified_carrier=qualified_carrier,
                on_base_refusal=refusals.append if scoped or scoped_marker else None,
            )
            if outcome_state == "BLOCKED":
                return ApplicationCompletion(
                    "INVALID",
                    outcome_reason or "application-completion-carrier-outcome-invalid",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )

            if (
                marker_origin is None
                and marker is not None
                and qualified_carrier.plan.requested.get("commit_parents") == [marker.base_sha]
            ):
                marker = None  # Existing direct-marker carrier is not a normalized plan.
            replacement = None
            if (
                marker is not None
                and qualified_carrier.plan.authorization_revision != record.authorization_revision
            ):
                try:
                    producer = (
                        None
                        if accepted_decision_sha256 is None
                        else _continued_marker_carrier_producer(
                            repository,
                            token,
                            record=record,
                            digest=accepted_decision_sha256,
                            run=run,
                            job=job,
                            carrier=qualified_carrier,
                            recovery=recovery_artifact,
                            read=read,
                        )
                    )
                    replacement = None if producer is None else producer.carrier.plan
                except (OSError, RuntimeError, TypeError, ValueError):
                    replacement = None
                if replacement is None:
                    return ApplicationCompletion(
                        "INVALID",
                        "application-completion-replacement-marker-source-unqualified",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
            if marker_origin is not None and transport_comment_ids and replacement is None:
                return ApplicationCompletion(
                    "INVALID",
                    "application-completion-replacement-marker-source-unqualified",
                    request_comment_id=request_comment_id,
                )
            if (
                accepted_decision_sha256 is not None
                and current_revision
                and (
                    run.get("head_sha") != record.authorization_revision
                    and qualified_carrier.plan.operation == "pull-request-head-update"
                )
            ):
                try:
                    saved = _saved_development_quality_obligation(
                        repository,
                        token,
                        record=record,
                        accepted_decision_sha256=accepted_decision_sha256,
                        issue_comments=issue_comments,
                        current_revision=current_revision,
                        run=run,
                        job=job,
                        read=read,
                        marker_producer=replacement,
                        resumed_carrier=qualified_carrier,
                        resumed_recovery=recovery_artifact,
                    )
                except (OSError, RuntimeError, TypeError, ValueError):
                    saved = None
                if saved is not None:
                    return ApplicationCompletion(
                        "RESUMABLE",
                        "verification-obligation-pending"
                        if saved.carrier_revision == saved.revision
                        else "application-completion-historical-save-unsettled",
                        request_comment_id=request_comment_id,
                        job_id=job_id,
                        quality_obligation=saved,
                    )
            if marker is not None:
                branch = run.get("head_branch")
                marker_refusal = (
                    refusals[0] if scoped_marker and outcome_state == "BASE_REFUSED" else None
                )
                marker_live = (
                    _marker_plan_default_disposition(
                        repository,
                        token,
                        record=record,
                        request=marker,
                        plan=qualified_carrier.plan,
                        current_revision=current_revision,
                        default_branch=branch,
                        read=read,
                        completed=outcome_state == "COMPLETE",
                        allow_direct=marker_origin is not None,
                        refused_pr=None if marker_refusal is None else marker_refusal.observed_pr,
                    )
                    if current_revision is not None and isinstance(branch, str)
                    else "BLOCKED"
                )
                if (
                    marker_live == "BLOCKED"
                    or not isinstance(branch, str)
                    or current_revision is None
                ):
                    return ApplicationCompletion(
                        "INVALID",
                        "application-completion-carrier-supersession-unqualified",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
                if outcome_state != "COMPLETE":
                    if outcome_state not in {"NONE", "BASE_REFUSED"} or (
                        current_dispatch_request_comment_id is None and marker_continuation is None
                    ):
                        return ApplicationCompletion(
                            "INVALID",
                            "application-completion-carrier-supersession-history-unavailable",
                            request_comment_id=request_comment_id,
                            recovery_artifact=recovery_artifact,
                        )
                    denial = _same_marker_carrier_grant_denial(
                        repository,
                        token,
                        record=record,
                        carrier=qualified_carrier,
                        recovery=recovery_artifact,
                        comments=recent_comments,
                        current_request=current_dispatch_request_comment_id,
                        read=read,
                        accepted_comments=issue_comments,
                        default_branch=branch,
                        current_revision=current_revision,
                        continuation=marker_continuation,
                        refusal=marker_refusal,
                        initial_dispatch_runs=initial_dispatch_runs,
                    )
                    if marker_refusal is not None and denial is None:
                        # This grant is definitively spent without a write.
                        # It does not authorize a replacement of its ACCEPT.
                        return ApplicationCompletion(
                            "ABORTED",
                            "application-completion-terminal-effect-not-applied",
                            request_comment_id=request_comment_id,
                            job_id=job_id,
                        )
                    superseded = marker_live == "PLAN_SUPERSEDED"
                    return ApplicationCompletion(
                        "RESUMABLE" if denial is None else "INVALID",
                        denial
                        or (
                            "application-completion-continuation-required"
                            if superseded
                            else "application-completion-carrier-required"
                        ),
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                        qualified_carrier=qualified_carrier
                        if denial is None and not superseded
                        else None,
                        marker_transport=(
                            MarkerCarrierEvidence(
                                "PLAN_SUPERSEDED" if superseded else "PENDING", qualified_carrier
                            )
                            if denial is None
                            else None
                        ),
                    )
            if outcome_state == "COMPLETE":
                return ApplicationCompletion(
                    "RESUMABLE",
                    "application-completion-continuation-required",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                    marker_transport=(
                        MarkerCarrierEvidence("COMPLETE", qualified_carrier)
                        if marker is not None
                        else None
                    ),
                )
            history = _lead_carrier_history(
                record,
                qualified_carrier.plan,
                accepted_digest=accepted_decision_sha256,
                recovery_failure=recovery_failure,
                application_run=run,
                current_revision=current_revision,
                issue_comments=issue_comments,
            )
            observed_pr: list[Mapping[str, object]] = []
            live_disposition = _lead_carrier_live_disposition(
                repository,
                token,
                record=record,
                recovery=recovery_artifact,
                plan=qualified_carrier.plan,
                current_revision=current_revision,
                default_branch=run.get("head_branch"),
                runtime_url=next(
                    (
                        row.get("issue_url")
                        for row in recent_comments
                        if row.get("id") == current_dispatch_request_comment_id
                    ),
                    None,
                ),
                read=read,
                observe_pr=observed_pr.append,
            )
            if live_disposition == "COMPLETE":
                return ApplicationCompletion(
                    "RESUMABLE",
                    "application-completion-continuation-required",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )
            refusal = refusals[0] if refusals else None
            if refusal is not None and (
                live_disposition != "PLAN_SUPERSEDED" or refusal.observed_pr != observed_pr[0]
            ):
                return ApplicationCompletion(
                    "INVALID",
                    outcome_reason or "application-completion-carrier-outcome-incomplete",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )
            if live_disposition == "BLOCKED":
                return ApplicationCompletion(
                    "INVALID",
                    "application-completion-carrier-supersession-unqualified",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )
            history_comments = recent_comments
            dispatch_boundary = current_dispatch_request_comment_id
            if live_disposition == "PLAN_SUPERSEDED":
                if dispatch_boundary is None or not _supersession_history_bound(
                    record, history, issue_comments
                ):
                    return ApplicationCompletion(
                        "INVALID",
                        "application-completion-carrier-supersession-history-unavailable",
                        request_comment_id=request_comment_id,
                        recovery_artifact=recovery_artifact,
                    )
                history_comments = tuple(
                    comment for comment in recent_comments if comment.get("id") != dispatch_boundary
                )
                dispatch_boundary = (
                    max(
                        [_positive_int(comment.get("id")) or 0 for comment in history_comments],
                        default=dispatch_boundary,
                    )
                    + 1
                )
            prior_handoff_reason = _prior_dispatch_handoff_reason(
                repository,
                token,
                recent_comments=history_comments,
                owner=repository.split("/", 1)[0],
                current_dispatch_request_comment_id=dispatch_boundary,
                plan_id=qualified_carrier.plan.plan_id,
                read=read,
                causal_history=history,
                superseding_accept=(
                    recovery_artifact if live_disposition == "PLAN_SUPERSEDED" else None
                ),
                settled_grant=None if refusal is None else (qualified_carrier, refusal),
            )
            if prior_handoff_reason is not None:
                return ApplicationCompletion(
                    "INVALID",
                    prior_handoff_reason,
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )
            if live_disposition == "PLAN_SUPERSEDED":
                return ApplicationCompletion(
                    "RESUMABLE",
                    "application-completion-continuation-required",
                    request_comment_id=request_comment_id,
                    recovery_artifact=recovery_artifact,
                )
            return ApplicationCompletion(
                "RESUMABLE",
                "application-completion-carrier-required",
                request_comment_id=request_comment_id,
                qualified_carrier=qualified_carrier,
                recovery_artifact=recovery_artifact,
            )

    if not recovery_artifact.continuation_eligible and not post_effect_proven:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-recovery-boundary-unsafe",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
        )
    failure_evidence = recovery_artifact.document.get("failure_evidence")
    archive_control_observation = False
    if (
        record is not None
        and isinstance(failure_evidence, Mapping)
        and failure_evidence.get("unfinished_boundary") == "effect-postcondition"
        and failure_evidence.get("failed_effect_kind") == "github-mutation"
    ):
        # The existing consequence contract identifies the Archive control.
        # Observe its immutable native outcome before issuing continuation.
        with suppress(ValueError):
            archive_control_observation = (
                consequence_spec_for(record.action, record.result_kind).missing_effect
                == "archive-pr-create-or-reuse"
            )
    if (
        isinstance(failure_evidence, Mapping)
        and _accepted_recovery_boundary(failure_evidence) == "READ_ONLY"
        and (
            failure_evidence.get("unfinished_boundary")
            in {
                "effect-reconciliation",
                "effect-precondition",
                "effect-precondition-exception",
            }
            or archive_control_observation
            or (
                record is not None
                and (record.role, record.result_kind) == ("executor", "merged")
                and record.action in {"merge-implementation-pr", "merge-archive-pr"}
                and failure_evidence.get("unfinished_boundary") == "effect-postcondition"
                and failure_evidence.get("failed_effect_kind") == "issue-comment"
            )
        )
    ):
        # The previous read-only invocation obtained no sufficient proof.
        # Re-observe the *same* immutable accepted effects in each fresh
        # dispatcher wake, but issue no additional Application continuation
        # while they remain unproven. This is observation, never a write retry.
        if record is None or current_revision is None:
            return ApplicationCompletion(
                "INVALID",
                "application-completion-read-only-observation-context-missing",
                request_comment_id=request_comment_id,
                recovery_artifact=recovery_artifact,
            )
        try:
            repo = read(repository, token, "")
        except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
            repo = None
        branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
        if not isinstance(branch, str) or not branch:
            return ApplicationCompletion(
                "INVALID",
                "application-completion-read-only-default-branch-unavailable",
                request_comment_id=request_comment_id,
                recovery_artifact=recovery_artifact,
            )
        source = WorkerRequest(record.issue_number, record.role, record.action)
        proof = classify_accepted_read_only_effects(
            record=record,
            source=source,
            recovery_evidence=failure_evidence,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=branch,
            recovery_artifact=(
                recovery_artifact
                if isinstance(recovery_artifact, ApplicationRecoveryArtifact)
                else None
            ),
        )
        unresolved = _unresolved_accepted_proof_completion(
            proof,
            origin="READ_ONLY",
            request_comment_id=request_comment_id,
            recovery_artifact=recovery_artifact,
            accepted_record=record,
            accepted_decision_sha256=accepted_decision_sha256,
        )
        if unresolved is not None:
            return unresolved
        if proof.pending_frontier_proof is not None:
            return ApplicationCompletion(
                "RESUMABLE",
                "application-completion-continuation-required",
                request_comment_id=request_comment_id,
                recovery_artifact=recovery_artifact,
                accepted_proof=proof,
                accepted_record=record,
                accepted_decision_sha256=accepted_decision_sha256,
            )
    return ApplicationCompletion(
        "RESUMABLE",
        "application-completion-continuation-required",
        request_comment_id=request_comment_id,
        recovery_artifact=recovery_artifact,
    )


def _application_runs(
    repository: str,
    token: str,
    request_comment_id: int,
    *,
    read: GitHubReader,
    transport_comment_ids: tuple[int, ...] = (),
    require_count: bool = False,
) -> tuple[Mapping[str, object], ...] | None:
    """Read every transport run bound to an exact request, if observable."""

    transport_ids = transport_comment_ids or (request_comment_id,)
    titles = {render_application_run_name(comment_id) for comment_id in transport_ids}
    runs = _complete_workflow_runs(
        repository, token, _APPLICATION_WORKFLOW, read=read, require_count=require_count
    )
    if runs is None:
        return None
    return tuple(run for run in runs if run.get("display_title") in titles)


def _preaccept_application_state(
    repository: str,
    token: str,
    request_comment_id: int,
    *,
    read: GitHubReader,
    title_matches: tuple[Mapping[str, object], ...] | None = None,
) -> ApplicationCompletion | None:
    """Classify one ingress from fresh run/job terminal evidence.

    A request comment without an observable application run is not a terminal
    rejection: GitHub event and workflow-run visibility are asynchronous.  A
    completed run is terminal-no-accept only when its exact ``apply`` job also
    has a known non-success terminal conclusion, which is the repository-owned
    pre-ACCEPT non-mutation boundary.
    """

    runs = title_matches
    if runs is None:
        runs = _application_runs(repository, token, request_comment_id, read=read)
    if runs is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-observation-incomplete",
            request_comment_id=request_comment_id,
        )
    if len(runs) > 1:
        return ApplicationCompletion(
            "AMBIGUOUS",
            "application-completion-run-identity-ambiguous",
            request_comment_id=request_comment_id,
        )
    if not runs:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-not-yet-observable",
            request_comment_id=request_comment_id,
        )
    run = runs[0]
    status = run.get("status")
    if status != "completed":
        return ApplicationCompletion(
            "RESUMABLE",
            "application-completion-preaccept-in-progress",
            request_comment_id=request_comment_id,
        )
    conclusion = run.get("conclusion")
    if conclusion not in _TERMINAL_NO_ACCEPT_CONCLUSIONS:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-terminal-evidence-unknown",
            request_comment_id=request_comment_id,
        )
    run_id = _positive_int(run.get("id"))
    if run_id is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-run-identity-incomplete",
            request_comment_id=request_comment_id,
        )
    run_attempt = _positive_int(run.get("run_attempt"))
    inventory = (
        github_complete_run_jobs(
            repository, token, run_id=run_id, run_attempt=run_attempt, read=read
        )
        if run_attempt is not None
        else None
    )
    if inventory is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-terminal-job-evidence-incomplete",
            request_comment_id=request_comment_id,
        )
    # Capacity cancellation can finish before GitHub creates an apply job.
    # Only a complete first-attempt inventory proves zero apply executions.
    if (
        not inventory.apply_jobs
        and conclusion in {"cancelled", "timed_out", "skipped"}
        and run_attempt == 1
    ):
        return ApplicationCompletion(
            "REJECTED",
            "application-completion-preaccept-terminal-no-accept",
            request_comment_id=request_comment_id,
        )
    apply_job = inventory.single_apply
    if apply_job is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-terminal-job-identity-ambiguous",
            request_comment_id=request_comment_id,
        )
    if (
        apply_job.status != "completed"
        or apply_job.conclusion not in _TERMINAL_NO_ACCEPT_CONCLUSIONS
    ):
        return ApplicationCompletion(
            "INVALID",
            "application-completion-terminal-job-evidence-contradictory",
            request_comment_id=request_comment_id,
        )
    return ApplicationCompletion(
        "REJECTED",
        "application-completion-preaccept-terminal-no-accept",
        request_comment_id=request_comment_id,
    )


_UNBOUND_RUN_FIELDS = (
    "id",
    "display_title",
    "event",
    "head_sha",
    "run_attempt",
    "status",
    "conclusion",
)


def _github_created_second(value: object) -> datetime | None:
    """Use GitHub's canonical UTC second; never round an unproved boundary."""
    parsed = _quality_time(value)
    if parsed is not None and parsed.isoformat(timespec="seconds").replace("+00:00", "Z") == value:
        return parsed
    return None


def _unbound_ingress_seconds(
    repository: str,
    owner: str,
    request_ids: set[int],
    comments: Iterator[Mapping[str, object]],
) -> dict[int, datetime] | None:
    """Qualify the same immutable time from every observed copy of each ingress."""
    qualified: dict[int, tuple[datetime, str, str]] = {}
    issue_prefix = github_repository_api_url(repository, "issues/")
    for comment in comments:
        request_id = _positive_int(comment.get("id"))
        if request_id is None or request_id not in request_ids:
            continue
        raw_time = comment.get("created_at")
        created = _github_created_second(raw_time)
        issue_url = comment.get("issue_url")
        body = comment.get("body")
        if (
            not _trusted_connector_comment(comment, owner)
            or created is None
            or raw_time != comment.get("updated_at")
            or not isinstance(issue_url, str)
            or not issue_url.startswith(issue_prefix)
            or re.fullmatch(r"[1-9][0-9]*", issue_url[len(issue_prefix) :]) is None
            or not isinstance(body, str)
        ):
            return None
        evidence = (created, issue_url, body)
        if qualified.setdefault(request_id, evidence) != evidence:
            return None
    if qualified.keys() != request_ids:
        return None
    return {request_id: item[0] for request_id, item in qualified.items()}


def _causal_application_runs(
    repository: str,
    token: str,
    earliest: datetime,
    *,
    titles: Mapping[str, int],
    read: GitHubReader,
    refuse: Callable[[str], None],
    workflow: str = _APPLICATION_WORKFLOW,
    latest: datetime | None = None,
) -> tuple[Mapping[str, object], ...] | None:
    """Prove the visible issue_comment census in its causal time window.

    The created-only Application trigger and exact title make an earlier
    creation second impossible. When an already source-bound ACCEPT seals
    original execution, use its upper bound; unresolved tails remain open.
    GitHub's 1,000-result cap is not an end marker; split saturated ranges.
    """
    path = f"actions/workflows/{quote(workflow, safe='')}/runs"
    second = timedelta(seconds=1)

    def wire(at: datetime) -> str:
        return at.isoformat(timespec="seconds").replace("+00:00", "Z")

    def scan(
        lower: datetime, upper: datetime | None
    ) -> dict[int, tuple[datetime, Mapping[str, object]]] | None:
        created = f">={wire(lower)}" if upper is None else f"{wire(lower)}..{wire(upper)}"
        observed: dict[int, tuple[datetime, Mapping[str, object]]] = {}
        count: int | None = None
        page = 1
        while True:
            params = urlencode(
                {"event": "issue_comment", "created": created, "per_page": 100, "page": page}
            )
            payload = read(repository, token, f"{path}?{params}")
            if not isinstance(payload, Mapping):
                refuse("causal-page-invalid")
                return None
            total = payload.get("total_count")
            if type(total) is not int or total < 0 or (count is not None and total != count):
                refuse("causal-page-count-invalid")
                return None
            count = total
            rows = payload.get("workflow_runs")
            if not isinstance(rows, list) or len(rows) != min(100, count - (page - 1) * 100):
                refuse("causal-page-size-mismatch")
                return None
            for row in rows:
                if not isinstance(row, Mapping):
                    refuse("causal-run-row-invalid")
                    return None
                run_id = _positive_int(row.get("id"))
                at = _github_created_second(row.get("created_at"))
                if (
                    run_id is None
                    or run_id in observed
                    or at is None
                    or at < lower
                    or (upper is not None and at > upper)
                    or row.get("event") != "issue_comment"
                ):
                    refuse("causal-run-row-invalid")
                    return None
                title = row.get("display_title")
                if not isinstance(title, str) or not title:
                    refuse("causal-run-title-invalid")
                    return None
                observed[run_id] = (at, row)
            if count >= 1000:
                break
            if len(observed) == count:
                return observed
            page += 1

        # A capped first page is only a probe and cannot own a terminal
        # decision. Preserve the known ID/time rows and count as lower-bound
        # controls across the replacement ranges. The live tail stays open.
        if upper == lower:
            refuse("causal-second-saturated")
            return None
        mid = (
            max(at for at, _ in observed.values())
            if upper is None
            else lower + (((upper - lower) // second) // 2) * second
        )
        if mid == datetime.max.replace(tzinfo=UTC, microsecond=0):
            refuse("causal-time-range-invalid")
            return None
        left = scan(lower, mid)
        if left is None:
            return None
        right = scan(mid + second, upper)
        if right is None:
            return None
        if left.keys() & right.keys():
            refuse("causal-cross-window-duplicate")
            return None
        left.update(right)
        if len(left) < count:
            refuse("causal-partition-coverage-mismatch")
            return None
        for run_id, (at, probe_row) in observed.items():
            leaf = left.get(run_id)
            if leaf is None or leaf[0] != at:
                refuse("causal-partition-coverage-mismatch")
                return None
            leaf_row = leaf[1]
            # A relevant capped-probe observation cannot silently disappear or
            # become terminal in its leaf read. A change in an unrelated run
            # still does not own the current application proof.
            if (
                cast(str, probe_row["display_title"]) in titles
                or cast(str, leaf_row["display_title"]) in titles
            ) and (
                _positive_int(probe_row.get("run_attempt")) is None
                or _positive_int(leaf_row.get("run_attempt")) is None
                or any(probe_row.get(key) != leaf_row.get(key) for key in _UNBOUND_RUN_FIELDS)
            ):
                refuse("causal-probe-relevant-run-changed")
                return None
        return left

    if latest is not None and latest < earliest:
        refuse("causal-time-range-invalid")
        return None
    inventory = scan(earliest, latest)
    return None if inventory is None else tuple(row for _, row in inventory.values())


def _unbound_applications_are_terminal(
    repository: str,
    token: str,
    request_ids: set[int],
    *,
    ingress_seconds: Mapping[int, datetime] | None,
    read: GitHubReader,
) -> bool:
    """Reuse discovery only; each ingress still needs its own exact-attempt evidence."""

    def refuse(phase: str, reason: str) -> None:
        # Only static classification codes. No payloads, credentials or extra reads.
        with suppress(OSError, ValueError):
            print(f"unbound_application_refusal={phase}:{reason}", file=sys.stderr)

    def terminal(request_id: int, runs: tuple[Mapping[str, object], ...] | None = None) -> bool:
        state = _preaccept_application_state(
            repository, token, request_id, read=read, title_matches=runs
        )
        if state is None or state.state != "REJECTED":
            refuse("terminal", "classification-unavailable" if state is None else state.reason)
            return False
        return True

    # The small-candidate path is unchanged. For the bulk proof, an
    # unauthenticated bound retains the existing complete-history inventory.
    # Never fall back after a causal census itself returns incomplete evidence.
    if len(request_ids) <= 2:
        return all(terminal(request_id) for request_id in request_ids)

    titles = {render_application_run_name(request_id): request_id for request_id in request_ids}

    def discover(phase: str) -> dict[int, tuple[Mapping[str, object], ...]] | None:
        def on_refusal(reason: str) -> None:
            refuse(phase, reason)

        inventory = (
            _complete_workflow_runs(
                repository,
                token,
                _APPLICATION_WORKFLOW,
                read=read,
                verify_event_count=True,
                on_refusal=on_refusal,
            )
            if ingress_seconds is None
            else _causal_application_runs(
                repository,
                token,
                min(ingress_seconds.values()),
                titles=titles,
                read=read,
                refuse=on_refusal,
            )
        )
        if inventory is None:
            return None
        matched: dict[int, list[Mapping[str, object]]] = {
            request_id: [] for request_id in request_ids
        }
        for run in inventory:
            title = run.get("display_title")
            if not isinstance(title, str) or not title:
                refuse(phase, "run-title-invalid")
                return None
            request_id = titles.get(title)
            if request_id is not None:
                if (
                    run.get("event") != "issue_comment"
                    or _positive_int(run.get("run_attempt")) is None
                ):
                    refuse(phase, "candidate-event-or-attempt-invalid")
                    return None
                projection = {key: run.get(key) for key in _UNBOUND_RUN_FIELDS}
                if ingress_seconds is not None:
                    at = _github_created_second(run.get("created_at"))
                    if at is None or at < ingress_seconds[request_id]:
                        refuse(phase, "candidate-precedes-ingress")
                        return None
                    projection["created_at"] = at
                matched[request_id].append(MappingProxyType(projection))
        return {request_id: tuple(runs) for request_id, runs in matched.items()}

    initial = discover("initial")
    if initial is None or not all(
        terminal(request_id, rows) for request_id, rows in initial.items()
    ):
        return False
    # Only a new complete discovery excludes a newly visible duplicate. A
    # direct lookup of the first ID cannot. Reconfirm the attempt/status used
    # for each job observation, without making unrelated rows own this source.
    rechecked = discover("recheck")
    if rechecked is None:
        return False
    if rechecked != initial:
        refuse("recheck", "relevant-runs-changed")
        return False
    return True


def _accepted_decision_sha256(
    record: ApplicationDecisionRecord,
    comments: tuple[Mapping[str, object], ...],
) -> str | None:
    """Return the digest of the one exact accepted decision already observed."""

    bodies = [
        cast(str, comment.get("body"))
        for comment in comments
        if is_github_actions_comment(comment)
        and isinstance(comment.get("body"), str)
        and parse_application_decision(comment.get("body")) == record
    ]
    if len(bodies) != 1:
        return None
    return hashlib.sha256(bodies[0].encode("utf-8")).hexdigest()


def _application_decisions(
    comments: tuple[Mapping[str, object], ...],
) -> tuple[ApplicationDecisionRecord, ...]:
    return tuple(
        record
        for comment in comments
        if is_github_actions_comment(comment)
        for record in (parse_application_decision(comment.get("body")),)
        if record is not None
    )


def _proven_aborted_predecessors(
    repository: str,
    token: str,
    *,
    records: list[ApplicationDecisionRecord],
    ingress_times: Mapping[int, str | None],
    decision_times: Mapping[int, str | None],
    issue_comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
    observe_accepted_review: Callable[[ApplicationDecisionRecord], ApplicationCompletion]
    | None = None,
) -> set[int]:
    """Retire only an earlier, provably no-write ACCEPTED occurrence.

    A new EFFECT_REQUEST cannot compete indefinitely with the earlier failed
    ACCEPT. An independently qualified ingress after the old ACCEPTED decision
    (not a later decision or higher numeric ID), plus a fresh exact abort proof,
    is mandatory before the old occurrence becomes history.
    """

    def source_timestamp(value: str | None) -> datetime | None:
        if value is None:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None

    # A contradictory or missing Actions decision timestamp for any competing
    # ACCEPTED occurrence makes ordering indeterminate for the whole set.
    if any(
        record.disposition == "ACCEPTED"
        and source_timestamp(decision_times.get(record.request_comment_id)) is None
        for record in records
    ):
        return set()

    retired: set[int] = set()
    for record in records:
        if record.disposition != "ACCEPTED":
            continue
        old_time = source_timestamp(decision_times.get(record.request_comment_id))
        if old_time is None or not any(
            request_id != record.request_comment_id
            and (ingress_time := source_timestamp(created_at)) is not None
            and ingress_time > old_time
            for request_id, created_at in ingress_times.items()
        ):
            continue
        digest = _accepted_decision_sha256(record, issue_comments)
        if digest is None:
            continue
        try:
            consequence = (
                observe_accepted_review(record)
                if observe_accepted_review is not None and _review_reentry_intent(record)
                else _application_job(
                    repository,
                    token,
                    record.request_comment_id,
                    read=read,
                    record=record,
                    accepted_decision_sha256=digest,
                )
            )
        except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            continue
        if consequence.state == "ABORTED":
            retired.add(record.request_comment_id)
    return retired


def _application_worker_for_record(
    record: ApplicationDecisionRecord,
    source: WorkerRequest,
) -> WorkerActionResult | None:
    """Validate the immutable intent payload against its decision metadata."""

    if (
        record.issue_number != source.issue_number
        or record.role != source.role
        or record.action != source.action
        or record.disposition not in {"ACCEPTED", "REJECTED"}
    ):
        return None
    try:
        worker = parse_worker_result(
            record.raw_worker_result,
            source,
            authorized_change=record.change,
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        record.worker_result_sha256
        != hashlib.sha256(record.raw_worker_result.encode("utf-8")).hexdigest()
        or worker.change != record.change
        or worker.typed_result.result.kind.value != record.result_kind
        or worker.typed_result.action.value != source.action
    ):
        return None
    return worker


def _authorization_ancestry(
    repository: str,
    token: str,
    *,
    authorization_revision: str,
    current_revision: str,
    read: GitHubReader,
) -> tuple[tuple[str, str], ...] | None:
    if authorization_revision == current_revision:
        return ()
    comparison = read(
        repository,
        token,
        f"compare/{authorization_revision}...{current_revision}",
    )
    base_commit = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
    if (
        not isinstance(comparison, Mapping)
        or comparison.get("status") != "ahead"
        or not isinstance(base_commit, Mapping)
        or base_commit.get("sha") != authorization_revision
    ):
        return None
    return ((authorization_revision, current_revision),)


def _observe_initial_source_admission(
    qualification: QualificationInput,
    comments: tuple[Mapping[str, object], ...],
    *,
    repository: str,
    token: str,
    read: GitHubReader,
) -> QualificationInput:
    """Acquire only evidence required by the initial-occurrence predicate."""

    if (
        qualification.change != "unset"
        or not qualification.events
        or qualification.initial_source_admission is not None
        or qualification.current_revision is None
    ):
        return qualification
    correlation = _application_correlation_fields(
        qualification.events[0].application_correlation or ""
    )
    if correlation is None:
        return qualification
    records = [
        record
        for record in _application_decisions(comments)
        if record.request_comment_id == _positive_int_string(correlation[1])
        and record.disposition == "ACCEPTED"
    ]
    if len(records) != 1:
        return qualification
    record = records[0]
    ancestry = qualification.authorization_ancestry
    for before, after in (
        (record.authorization_revision, correlation[7]),
        (correlation[7], qualification.current_revision),
    ):
        if before == after or (before, after) in ancestry:
            continue
        observed = _authorization_ancestry(
            repository, token, authorization_revision=before, current_revision=after, read=read
        )
        if observed is None:
            return qualification
        ancestry = (*ancestry, *observed)
    qualification = replace(qualification, authorization_ancestry=ancestry)
    qualification = bind_initial_source_admission(
        qualification, comments, original_request=None, repository=repository
    )
    if qualification.initial_source_admission is not None:
        return qualification
    try:
        original = read(repository, token, f"issues/comments/{record.request_comment_id}")
    except (HTTPError, OSError, ValueError):
        return qualification
    return bind_initial_source_admission(
        qualification,
        comments,
        original_request=original if isinstance(original, Mapping) else None,
        repository=repository,
    )


def _fresh_completion_postconditions(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    accepted_authorization_revision: str,
    authorized_change: str,
    request_comment_id: int,
    observed_application_correlation: str | None = None,
    accepted_record: ApplicationDecisionRecord | None = None,
    read: GitHubReader = _github_json,
) -> bool:
    """Reobserve the existing consequence first, before correction admission."""

    def qualified(
        correction_observer: (
            Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None
        ) = None,
    ) -> bool:
        return consequence_postconditions_complete(
            raw_worker_result,
            source=source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            accepted_authorization_revision=accepted_authorization_revision,
            authorized_change=authorized_change,
            request_comment_id=request_comment_id,
            allow_pending_continuation=True,
            allow_accepted_successor=True,
            accepted_intent=True,
            observed_application_correlation=observed_application_correlation,
            formal_result_observed=True,
            **(
                {"accepted_correction_observer": correction_observer}
                if correction_observer is not None
                else {}
            ),
        )

    # A previously completed original result needs no R9 lookup, extra GET,
    # or new callback; unchanged recovery paths retain their original owner.
    if qualified():
        return True
    if (
        accepted_record is None
        or accepted_record.disposition != "ACCEPTED"
        or "application-materialize" not in accepted_record.raw_worker_result
    ):
        return False
    original = _qualified_accepted_original_effects(
        record=accepted_record,
        source=source,
        raw_worker_result=accepted_record.raw_worker_result,
        repository=repository,
        token=token,
    )
    # A correction qualifies only the materialization it witnesses. Each
    # remaining accepted Effect must still pass its own postcondition via the
    # shared consequence owner; partial completion is not batch completion.
    if not isinstance(original, EffectBatch) or original.typed_result is None:
        return False
    repository_info = read(repository, token, "")
    default_branch = (
        repository_info.get("default_branch") if isinstance(repository_info, Mapping) else None
    )
    if not isinstance(default_branch, str) or not default_branch:
        return False
    successor = next_action(original.typed_result.action, original.typed_result.result)
    successor_routing = None if successor is None else (role_for(successor).value, successor.value)
    correction_observer = _accepted_correction_observer_for_batch(
        record=accepted_record,
        source=source,
        batch=original,
        repository=repository,
        token=token,
        current_revision=current_revision,
        default_branch=default_branch,
        accepted_successor_routing=successor_routing,
    )
    return correction_observer is not None and qualified(correction_observer)


def _formal_consequence(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    worker: WorkerActionResult,
    issue_comments: tuple[Mapping[str, object], ...],
    lifecycle_events: tuple[Mapping[str, object], ...],
    current_issue: Mapping[str, object],
    current_revision: str,
    read: GitHubReader,
    mode: Literal["current", "pending"],
    authorization_ancestry: tuple[tuple[str, str], ...],
    original_322_recovery_qualified: bool = False,
    historical_archive: HistoricalArchiveSettlement | None = None,
) -> bool:
    observation = normalize_github_issue(current_issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.state not in {"open", "closed"}
        or observation.change == ""
    ):
        return False
    try:
        successor = next_action(worker.typed_result.action, worker.typed_result.result)
    except (TypeError, ValueError):
        return False
    expected_terminal = successor is None
    expected_routing = None if successor is None else (role_for(successor).value, successor.value)
    effective_change: str | None = record.change
    if effective_change == "unset" and observation.change != "unset":
        effective_change = observation.change
    prefix = f"application:{record.request_comment_id}:{source.issue_number}:"
    matching_comments: list[Mapping[str, object]] = []
    matching_events = []
    for comment in issue_comments:
        event = parse_formal_result(comment, current_revision=current_revision)
        if (
            event is not None
            and event.valid
            and event.issue_number == source.issue_number
            and event.role == source.role
            and event.action == source.action
            and event.result_kind == record.result_kind
            and (
                (effective_change is None or effective_change == "unset")
                and event.change not in {"", "unset"}
                or event.change == effective_change
            )
            and event.application_correlation is not None
            and event.application_correlation.startswith(prefix)
        ):
            matching_comments.append(comment)
            matching_events.append(event)
    if not matching_comments:
        return False
    # One accepted request is one immutable intent.  A recovery run may
    # re-emit the same canonical consequence after the default branch moves;
    # those transport-level duplicates are not competing application owners.
    canonical_event = max(
        matching_events,
        key=lambda event: -1 if event.comment_id is None else event.comment_id,
    )
    if effective_change in {None, "unset"}:
        effective_change = canonical_event.change
    if effective_change is None:
        return False
    # The formal result carries two different revisions:
    # Default-Branch-Revision is the worker/formal evidence revision, while
    # the final correlation field is the exact application observation
    # revision used to bind repository effects.  Both must be safe ancestors
    # of this fresh wake, but postcondition observation must use the latter.
    formal_evidence_revision = canonical_event.default_branch_revision
    correlation_fields = _application_correlation_fields(
        canonical_event.application_correlation or ""
    )
    if (
        formal_evidence_revision is None
        or correlation_fields is None
        or _SHA.fullmatch(correlation_fields[7]) is None
    ):
        return False
    application_observation_revision = correlation_fields[7]
    formal_authorization_ancestry = authorization_ancestry
    for evidence_revision in (
        formal_evidence_revision,
        application_observation_revision,
    ):
        if evidence_revision == current_revision:
            continue
        descendant_ancestry = _authorization_ancestry(
            repository,
            token,
            authorization_revision=evidence_revision,
            current_revision=current_revision,
            read=read,
        )
        if descendant_ancestry is None:
            return False
        formal_authorization_ancestry = (
            *formal_authorization_ancestry,
            *descendant_ancestry,
        )

    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=effective_change,
        state=observation.state,
        current_routing=observation.routing,
        # The formal qualifier owns the complete causal suffix.  Supplying
        # only the candidate result makes a historical same-Action occurrence
        # look like the current frontier and breaks A -> A / A -> B -> A.
        comments=issue_comments,
        current_revision=current_revision,
        mode=mode,
        expected_routing=expected_routing,
        expected_terminal=expected_terminal,
        source_routing=(source.role, source.action),
        expected_result_kind=record.result_kind,
        expected_application_correlation=(
            canonical_event.application_correlation if mode == "pending" else None
        ),
        lifecycle_events=lifecycle_events,
        authorization_ancestry=formal_authorization_ancestry,
    )
    qualification = _observe_initial_source_admission(
        qualification, issue_comments, repository=repository, token=token, read=read
    )
    qualification = bind_historical_archive_settlement(
        replace(qualification, historical_archive=historical_archive),
        issue_comments,
        repository=repository,
        token=token,
        read=read,
    )
    historical_archive = qualification.historical_archive
    decision = qualify_current_formal_consequence(qualification)
    if not decision.qualified:
        qualification = observe_unrouted_openspec_review_for_qualification(
            repository, token, qualification, comments=issue_comments, read=read
        )
        decision = qualify_current_formal_consequence(qualification)
    if not decision.qualified or decision.event is None:
        return False
    candidate = canonical_event
    if (
        mode == "current"
        and historical_archive is not None
        and canonical_event.comment_id in historical_archive.result_comment_ids
        and canonical_event.revision == historical_archive.archive_head
    ):
        return True
    if (
        mode == "current"
        and not original_322_recovery_qualified
        and not _fresh_completion_postconditions(
            record.raw_worker_result,
            source=source,
            repository=repository,
            token=token,
            # Formal correlation remains bound to the accepted observation, but
            # successor-readiness is a fresh repository predicate.  In
            # particular an Archive PR must target the current default branch,
            # not merely the historical application revision.
            current_revision=current_revision,
            authorized_change=record.change,
            request_comment_id=record.request_comment_id,
            accepted_authorization_revision=record.authorization_revision,
            observed_application_correlation=canonical_event.application_correlation,
            accepted_record=record,
            read=read,
        )
    ):
        return False
    return (
        getattr(decision.event, "comment_id", None) == candidate.comment_id
        and getattr(decision.event, "application_correlation", None)
        == candidate.application_correlation
    )


def _successor_consequence_supersedes(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    worker: WorkerActionResult,
    current_issue: Mapping[str, object],
    change: str,
    current_revision: str,
) -> bool:
    """Recognize a committed predecessor consumed by a merged successor."""

    try:
        successor = next_action(worker.typed_result.action, worker.typed_result.result)
    except (TypeError, ValueError):
        return False
    observation = normalize_github_issue(current_issue)
    if (
        successor not in {ModelAction.MERGE_ARCHIVE_PR, ModelAction.MERGE_IMPLEMENTATION_PR}
        or observation is None
        or observation.routing != (role_for(successor).value, successor.value)
    ):
        return False
    return merged_pr_readiness_complete(
        repository=repository,
        token=token,
        issue_number=source.issue_number,
        action=successor.value,
        change=change,
        current_revision=current_revision,
    )


def _accepted_application_state(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    lifecycle_events: tuple[Mapping[str, object], ...],
    current_issue: Mapping[str, object],
    current_revision: str,
    read: GitHubReader,
    continuation_transport_comment_ids: (
        tuple[int, ...] | Callable[[], tuple[int, ...] | None] | None
    ) = (),
    recent_comments: tuple[Mapping[str, object], ...] = (),
    current_dispatch_request_comment_id: int | None = None,
    historical_correction: HistoricalCorrectionObservation | None = None,
    marker_continuation: tuple[int, ApplicationContinuationRequest, str] | None = None,
    own_ingress_at: datetime | None = None,
    historical_archive: HistoricalArchiveSettlement | None = None,
) -> ApplicationCompletion:
    worker = _application_worker_for_record(record, source)
    if worker is None or record.disposition != "ACCEPTED":
        return ApplicationCompletion(
            "INVALID",
            "application-completion-accepted-intent-invalid",
            request_comment_id=record.request_comment_id,
        )
    accepted_decision_sha256 = _accepted_decision_sha256(record, issue_comments)
    ancestry = _authorization_ancestry(
        repository,
        token,
        authorization_revision=record.authorization_revision,
        current_revision=current_revision,
        read=read,
    )
    if ancestry is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-stale",
            request_comment_id=record.request_comment_id,
        )
    try:
        decoded_intent = json.loads(record.raw_worker_result)
    except json.JSONDecodeError:
        decoded_intent = None
    semantic_intent = (
        isinstance(decoded_intent, Mapping) and decoded_intent.get("_semantic_intent_version") == 2
    )
    # Only the original, Human-authorized #322 correction can substitute a
    # freshly qualified I/R/M/V/S/F proof for its obsolete six-file envelope.
    # This is deliberately *after* a formal event is observed, so the normal
    # absence-of-result path never calls a result-dependent predicate.
    original_322_formal_seen = (
        source == WorkerRequest(322, "executor", "implement-change")
        and record.request_comment_id == _ORIGINAL_322_REQUEST
        and any(
            isinstance(item.get("body"), str)
            and cast(str, item["body"]).startswith("ACTION_RESULT\n")
            and f"application:{_ORIGINAL_322_REQUEST}:322:" in cast(str, item["body"])
            for item in issue_comments
        )
    )
    if original_322_formal_seen:
        try:
            recovery = qualify_original_322_pre_formal(
                repository=repository,
                token=token,
                source=source,
                record=record,
                issue_comments=issue_comments,
                current_issue=current_issue,
                current_revision=current_revision,
                read=read,
            )
        except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
            recovery = None
        if (
            recovery is not None
            and recovery.disposition == "COMPLETE"
            and _formal_consequence(
                repository=repository,
                token=token,
                source=source,
                record=record,
                worker=worker,
                issue_comments=issue_comments,
                lifecycle_events=lifecycle_events,
                current_issue=current_issue,
                current_revision=current_revision,
                read=read,
                mode="current",
                authorization_ancestry=ancestry,
                original_322_recovery_qualified=True,
            )
        ):
            return ApplicationCompletion(
                "COMPLETE",
                "application-completion-original-322-recovered",
                record.request_comment_id,
            )
    if _formal_consequence(
        repository=repository,
        token=token,
        source=source,
        record=record,
        worker=worker,
        issue_comments=issue_comments,
        lifecycle_events=lifecycle_events,
        current_issue=current_issue,
        current_revision=current_revision,
        read=read,
        mode="current",
        authorization_ancestry=ancestry,
        historical_archive=historical_archive,
    ):
        return ApplicationCompletion(
            "COMPLETE",
            "application-completion-complete",
            request_comment_id=record.request_comment_id,
        )
    # A predecessor's open-carrier predicate is intentionally monotonic at
    # the causal boundary: once its successor merge consequence is observed
    # in the current default branch, the predecessor must not be resumed as
    # though its former open carrier were still missing.  This is derived
    # from the same successor consequence owner; it does not accept a formal
    # result without a prior commit-time readiness proof, and it does not
    # apply to a missing archive carrier on the review route.
    if _successor_consequence_supersedes(
        repository=repository,
        token=token,
        source=source,
        worker=worker,
        current_issue=current_issue,
        change=record.change,
        current_revision=current_revision,
    ):
        return ApplicationCompletion(
            "COMPLETE",
            "application-completion-successor-advanced",
            request_comment_id=record.request_comment_id,
        )
    transport_ids = (
        continuation_transport_comment_ids()
        if callable(continuation_transport_comment_ids)
        else continuation_transport_comment_ids
    )
    if transport_ids is None:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-continuation-chain-incomplete",
            request_comment_id=record.request_comment_id,
        )
    if len(transport_ids) > 1:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-continuation-chain-ambiguous",
            request_comment_id=record.request_comment_id,
        )

    # One native Application observation per accepted frontier. Later
    # formal/successor proof checks must not replace its read-only witness.
    def observe_application_job() -> ApplicationCompletion:
        return _application_job(
            repository,
            token,
            record.request_comment_id,
            read=read,
            record=record,
            transport_comment_ids=transport_ids,
            accepted_decision_sha256=accepted_decision_sha256,
            recent_comments=recent_comments,
            current_dispatch_request_comment_id=current_dispatch_request_comment_id,
            current_revision=current_revision,
            issue_comments=issue_comments,
            historical_correction=historical_correction,
            marker_continuation=marker_continuation,
            own_ingress_at=own_ingress_at,
        )

    # New semantic envelopes resume Phase B even with zero worker Effects.
    # Historical raw envelopes retain their existing formal-only path.
    resumed: ApplicationCompletion | None = None
    if worker.requested_effects or semantic_intent:
        resumed = observe_application_job()
        if resumed.state == "RESUMABLE":
            return resumed
    if (
        not worker.requested_effects
        and not semantic_intent
        and source.action == "finalize-change"
        and record.result_kind == "archive-ready"
    ):
        return ApplicationCompletion(
            "NONE",
            "application-completion-none",
        )
    if _formal_consequence(
        repository=repository,
        token=token,
        source=source,
        record=record,
        worker=worker,
        issue_comments=issue_comments,
        lifecycle_events=lifecycle_events,
        current_issue=current_issue,
        current_revision=current_revision,
        read=read,
        mode="pending",
        authorization_ancestry=ancestry,
    ):
        return ApplicationCompletion(
            "RESUMABLE",
            "application-completion-formal-result-pending",
            request_comment_id=record.request_comment_id,
        )
    observation = normalize_github_issue(current_issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.change not in {record.change, "unset"}
        or observation.state not in {"open", "closed"}
    ):
        return ApplicationCompletion(
            "INVALID",
            "application-completion-current-issue-invalid",
            request_comment_id=record.request_comment_id,
        )
    try:
        successor = next_action(worker.typed_result.action, worker.typed_result.result)
    except (TypeError, ValueError):
        return ApplicationCompletion(
            "INVALID",
            "application-completion-result-transition-invalid",
            request_comment_id=record.request_comment_id,
        )
    expected_routing = None if successor is None else (role_for(successor).value, successor.value)
    if observation.state == "closed":
        return ApplicationCompletion(
            "INVALID",
            "application-completion-routing-without-formal",
            request_comment_id=record.request_comment_id,
        )
    if observation.routing == (source.role, source.action):
        return resumed if resumed is not None else observe_application_job()
    if successor is not None and observation.routing == expected_routing:
        return ApplicationCompletion(
            "RESUMABLE",
            "application-completion-successor-pending",
            request_comment_id=record.request_comment_id,
        )
    return ApplicationCompletion(
        "INVALID",
        "application-completion-current-routing-invalid",
        request_comment_id=record.request_comment_id,
    )


def _effect_request_source_hint(body: str) -> WorkerRequest | None:
    """Recover only source identity from current or legacy EFFECT_REQUEST shapes."""

    lines = body.splitlines()
    if lines[:1] != ["EFFECT_REQUEST"]:
        return None
    encoded = [
        line.removeprefix("Worker-Result-B64: ")
        for line in lines[1:]
        if line.startswith("Worker-Result-B64: ")
    ]
    if len(encoded) != 1 or not encoded[0] or encoded[0] != encoded[0].strip():
        return None
    try:
        raw = base64.b64decode(encoded[0].encode("ascii"), validate=True).decode("utf-8")
        decoded = json.loads(raw)
    except (UnicodeEncodeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
        return None
    if not isinstance(decoded, Mapping):
        return None
    issue_number = decoded.get("issue_number")
    role = decoded.get("role")
    action = decoded.get("action")
    if (
        isinstance(issue_number, bool)
        or not isinstance(issue_number, int)
        or issue_number <= 0
        or not isinstance(role, str)
        or not isinstance(action, str)
    ):
        return None
    try:
        return WorkerRequest(issue_number, role, action)
    except (TypeError, ValueError):
        return None


def _legacy_encoded_source_identity(body: str) -> tuple[int, str] | None:
    """Recover bounded source identity from an older encoded worker envelope.

    Some pre-protocol envelopes contain a valid source prefix but an invalid
    or obsolete worker payload later in the JSON document.  They cannot be
    accepted as application requests, but their explicit encoded Issue and
    Action are still sufficient to prove that they belong to another source
    and must not poison the current one.  Role is deliberately ignored and
    remains derived from Action everywhere it is executable.
    """

    lines = body.splitlines()
    if lines[:1] != ["EFFECT_REQUEST"]:
        return None
    encoded = [
        line.removeprefix("Worker-Result-B64: ")
        for line in lines[1:]
        if line.startswith("Worker-Result-B64: ")
    ]
    if len(encoded) != 1 or not encoded[0]:
        return None
    # Older connector transports can be truncated after the source prefix,
    # and a rendered copy may contain whitespace or a non-base64 ellipsis at
    # the cut.  Only recover a bounded valid base64 prefix; this helper is a
    # source filter for historical transport, never an application parser.
    normalized = "".join(encoded[0].split())[:_LEGACY_SOURCE_B64_PREFIX_CHARS]
    match = re.match(r"[A-Za-z0-9+/=]+", normalized)
    if match is None:
        return None
    usable = match.group(0)
    usable = usable[: len(usable) - (len(usable) % 4)]
    if not usable:
        return None
    try:
        raw = base64.b64decode(usable.encode("ascii"), validate=True).decode("utf-8", "ignore")
    except (UnicodeEncodeError, UnicodeDecodeError, binascii.Error):
        return None

    # Legacy worker results put their source fields before requested effects.
    # Restrict extraction to that prefix so nested effect payloads cannot
    # become a second source of authority.  Duplicate or absent fields fail
    # closed instead of being guessed.
    boundaries = [
        index
        for marker in ('"result_content"', '"requested_effects"')
        if (index := raw.find(marker)) >= 0
    ]
    prefix = raw[: min(boundaries)] if boundaries else raw

    def unique_match(pattern: str) -> str | None:
        matches = re.findall(pattern, prefix)
        return matches[0] if len(matches) == 1 else None

    issue_text = unique_match(r'(?:^|[,{])\s*"issue_n(?:umber|uber)"\s*:\s*([1-9][0-9]*)')
    action = unique_match(r'(?:^|[,{])\s*"action"\s*:\s*"([^"\\]+)"')
    if issue_text is None or action is None:
        return None
    return int(issue_text), action


def _legacy_raw_source_hint(body: str) -> WorkerRequest | None:
    """Recover source identity from the explicit legacy raw envelope.

    Older EFFECT_REQUEST comments may not contain a parseable modern worker
    envelope, but an explicit ``Workflow: #N`` plus ``Action: X`` still binds
    the transport to one source.  Role is derived from the executable Action
    model; it is never accepted from untrusted prose.
    """

    lines = body.splitlines()
    if lines[:1] != ["EFFECT_REQUEST"]:
        return None
    workflow = next(
        (line.removeprefix("Workflow: #") for line in lines if line.startswith("Workflow: #")),
        None,
    )
    action = next(
        (line.removeprefix("Action: ") for line in lines if line.startswith("Action: ")),
        None,
    )
    if workflow is None or action is None or not workflow.isdigit() or workflow.startswith("0"):
        return None
    try:
        parsed_action = ModelAction(action)
        role = role_for(parsed_action).value
        return WorkerRequest(int(workflow), role, parsed_action.value)
    except (TypeError, ValueError):
        return None


def _effect_request_matches_source(
    *,
    repository: str,
    source: WorkerRequest,
    body: str,
    request: ApplicationRequest | None,
) -> bool:
    """Resolve legacy identity or the one opaque machine correlation."""

    claimed = _effect_request_source_hint(body)
    if claimed is not None:
        return claimed == source
    if request is None or request.dispatch_correlation is None:
        return False
    return request.dispatch_correlation == dispatch_correlation_for(
        repository,
        source,
        request.authorization_revision,
    )


def _raw_preaccept_review_wire_error(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    change: str,
    revision: str,
    candidate: _IngressCandidate,
    run: Mapping[str, object],
    latest_attempt: int,
    exceptions: list[Mapping[str, object]],
    read: GitHubReader,
) -> str | None:
    """Bind a syntax error to the actual immutable raw ingress, not an envelope."""

    body = candidate.body
    run_id = _positive_int(run.get("id"))
    created = _github_created_second(candidate.created_at)
    run_created = _github_created_second(run.get("created_at"))
    issue_url = github_repository_api_url(repository, f"issues/{source.issue_number}")
    if (
        source.role != "reviewer"
        or body is None
        or not body.startswith("WORKER_RESULT\n")
        or run_id is None
        or run.get("event") != "issue_comment"
        or created is None
        or run_created is None
        or created > run_created
        or any(
            comment.get("issue_url") != issue_url
            or comment.get("created_at") != comment.get("updated_at")
            or (reported := _github_created_second(comment.get("created_at"))) is None
            or reported < run_created
            for comment in exceptions
        )
    ):
        return None
    try:
        raw = read(repository, token, f"issues/comments/{candidate.request_comment_id}")
    except (HTTPError, OSError, ValueError):
        return None
    if (
        not isinstance(raw, Mapping)
        or raw.get("id") != candidate.request_comment_id
        or raw.get("body") != body
        or raw.get("created_at") != candidate.created_at
        or raw.get("updated_at") != candidate.created_at
        or not _trusted_connector_comment(raw, repository.split("/", 1)[0])
    ):
        return None
    shard_prefix = github_repository_api_url(repository, "issues/")
    shard_url = raw.get("issue_url")
    if (
        not isinstance(shard_url, str)
        or not shard_url.startswith(shard_prefix)
        or _positive_int_string(shard_url.removeprefix(shard_prefix)) is None
        or shard_url == issue_url
    ):
        return None

    try:
        error = raw_carrier_review_wire_error(
            body=body, source=source, change=change, repository=repository, revision=revision
        )
    except ValueError:
        # Another invalid input is not the cause observed at this native stage.
        return None
    if error is None:
        return None

    for number in range(1, latest_attempt + 1):
        jobs = github_complete_run_jobs(
            repository, token, run_id=run_id, run_attempt=number, read=read
        )
        apply = None if jobs is None else jobs.single_apply
        if (
            apply is None
            or apply.status != "completed"
            or apply.conclusion not in _TERMINAL_NO_ACCEPT_CONCLUSIONS
        ):
            return None
    # A rerun can start after the listing or while reading the exact jobs.
    try:
        current_run = read(repository, token, f"actions/runs/{run_id}")
    except (HTTPError, OSError, ValueError):
        return None
    if (
        not isinstance(current_run, Mapping)
        or _positive_int(current_run.get("id")) != run_id
        or _positive_int(current_run.get("run_attempt")) != latest_attempt
        or any(
            current_run.get(field) != run.get(field)
            for field in (
                "event",
                "display_title",
                "head_sha",
                "created_at",
                "status",
                "conclusion",
            )
        )
    ):
        return None
    return error


def _preaccept_exception_repair_status(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    request_comment_id: int,
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
    candidate: _IngressCandidate | None = None,
    current_issue: Mapping[str, object] | None = None,
) -> Literal["NONE", "BLOCKED", "REPAIRED", "TERMINAL_INVALID_INPUT", "INVALID"]:
    """Bound an observed execution defect to a material application-code advance.

    This consumes the existing EXECUTION_EXCEPTION evidence surface, not a
    retry counter or routing state. A source change permits fresh normal
    reauthorization, but never accepts an old pre-ACCEPT request or replays a
    write. Missing/contradictory provenance cannot release a failed effect.
    """

    def one(body: str, field: str) -> str | None:
        matches = [line[len(field) :] for line in body.splitlines() if line.startswith(field)]
        return matches[0] if len(matches) == 1 and matches[0] else None

    matches: list[Mapping[str, object]] = []
    for comment in issue_comments:
        if not is_github_actions_comment(comment):
            continue
        body = comment.get("body")
        if not isinstance(body, str) or not body.startswith("EXECUTION_EXCEPTION\n"):
            continue
        if one(body, "Request-Comment-ID: ") == str(request_comment_id):
            matches.append(comment)
    if not matches:
        return "NONE"
    # One GitHub run can have several completed attempts. Every attempt has
    # its own immutable exception correlation. Older attempts are historical,
    # not competing current-frontier ingresses or an application retry count.
    attempts: dict[int, tuple[int, str]] = {}
    for comment in matches:
        body = cast(str, comment["body"])
        run_id = one(body, "Run-ID: ")
        run_attempt = one(body, "Run-Attempt: ")
        original_revision = one(body, "Revision: ")
        if (
            one(body, "Workflow: ") != f"#{source.issue_number}"
            or one(body, "Role: ") != source.role
            or one(body, "Action: ") != source.action
            or one(body, "Mutation-Outcome: ") != "NO_APPLICATION_WRITE_ATTEMPTED"
            or one(body, "Classification: ") != "UNCLASSIFIED_EXECUTION_EXCEPTION"
            or not isinstance(original_revision, str)
            or _SHA.fullmatch(original_revision) is None
            or not isinstance(run_id, str)
            or not run_id.isdecimal()
            or int(run_id) <= 0
            or not isinstance(run_attempt, str)
            or not run_attempt.isdecimal()
            or int(run_attempt) <= 0
            or one(body, "Exception-Correlation: ")
            != f"application:{run_id}:{run_attempt}:{request_comment_id}"
        ):
            return "INVALID"
        attempt_number = int(run_attempt)
        if attempt_number in attempts:
            # A duplicate in the same attempt cannot be dismissed as a rerun.
            return "INVALID"
        attempts[attempt_number] = (int(run_id), original_revision)
    runs = _application_runs(repository, token, request_comment_id, read=read)
    if runs is None or len(runs) != 1:
        return "INVALID"
    run = runs[0]
    latest_attempt = _positive_int(run.get("run_attempt"))
    if (
        latest_attempt is None
        or max(attempts) > latest_attempt
        or any(run.get("id") != recorded_run_id for recorded_run_id, _ in attempts.values())
        or run.get("status") != "completed"
        or run.get("conclusion") not in _TERMINAL_NO_ACCEPT_CONCLUSIONS
    ):
        return "INVALID"
    _recorded_run_id, original_revision = attempts[max(attempts)]

    reported_errors = tuple(one(cast(str, comment["body"]), "Raw-Error: ") for comment in matches)
    raw_review_wire_claim = (
        candidate is not None
        and candidate.request is None
        and candidate.body is not None
        and candidate.body.startswith("WORKER_RESULT\n")
        and source.role == "reviewer"
        and CARRIER_REVIEW_EVIDENCE_ERROR in reported_errors
    )

    # A deterministic typed-input rejection is terminal even on unchanged
    # application code.  This is narrower than repairing a valid worker result:
    # it needs the original immutable request, the current authoritative source,
    # every native attempt's pre-ACCEPT/zero-write evidence and the same parser
    # that rejected the payload.  The caller has already ruled out ACCEPTED.
    if candidate is not None and current_issue is not None:
        request = candidate.request
        body = candidate.body
        observed = normalize_github_issue(current_issue)
        if (
            body is not None
            and candidate.request_comment_id == request_comment_id
            and run.get("head_sha") == original_revision
            and observed is not None
            and observed.authoritative
            and observed.state == "open"
            and observed.issue_number == source.issue_number
            and observed.routing == (source.role, source.action)
            and isinstance(observed.change, str)
            and observed.change not in {"", "unset"}
            and set(attempts) == set(range(1, latest_attempt + 1))
            and all(
                one(cast(str, comment["body"]), "Revision: ") == original_revision
                and one(cast(str, comment["body"]), "Result: ") == "execution-exception"
                and one(cast(str, comment["body"]), "Change: ") == observed.change
                and one(cast(str, comment["body"]), "Attempted-Operation: ")
                == "pre-accept-worker-result-qualification"
                and one(cast(str, comment["body"]), "Unfinished-Work: ")
                == "pre-accept-worker-result-qualification"
                for comment in matches
            )
        ):
            observed_error = None
            if request is None:
                if raw_review_wire_claim and all(
                    error == CARRIER_REVIEW_EVIDENCE_ERROR for error in reported_errors
                ):
                    observed_error = _raw_preaccept_review_wire_error(
                        repository=repository,
                        token=token,
                        source=source,
                        change=observed.change,
                        revision=original_revision,
                        candidate=candidate,
                        run=run,
                        latest_attempt=latest_attempt,
                        exceptions=matches,
                        read=read,
                    )
            elif (
                request.authorization_revision == original_revision
                and request.dispatch_correlation
                == dispatch_correlation_for(repository, source, original_revision)
            ):
                try:
                    original_request = parse_application_request(body)
                except ValueError:
                    original_request = None
                if original_request == request:
                    try:
                        parse_worker_result(
                            request.raw_worker_result, source, authorized_change=observed.change
                        )
                    except ValueError as exc:
                        observed_error = str(exc)
            if observed_error is not None and all(
                error == observed_error for error in reported_errors
            ):
                return "TERMINAL_INVALID_INPUT"

    # A code diff cannot prove that this already-reported raw qualification
    # failure is terminal when its required native evidence is inconclusive.
    if raw_review_wire_claim:
        return "BLOCKED"

    if original_revision == current_revision:
        return "BLOCKED"
    try:
        comparison = read(repository, token, f"compare/{original_revision}...{current_revision}")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INVALID"
    if not isinstance(comparison, Mapping):
        return "INVALID"
    base = comparison.get("base_commit")
    files = comparison.get("files")
    if (
        comparison.get("status") != "ahead"
        or not isinstance(base, Mapping)
        or base.get("sha") != original_revision
        or not isinstance(files, list)
        or len(files) >= 300
        or any(not isinstance(item, Mapping) for item in files)
    ):
        return "INVALID"
    relevant = any(
        isinstance(item.get("filename"), str)
        and (
            cast(str, item["filename"]).startswith("src/investment_strategy/scheduled_agent_")
            or item["filename"]
            in {
                "src/investment_strategy/issue_comment_bridge.py",
                "src/investment_strategy/workflow_dispatch.py",
                ".github/workflows/scheduled-agent-application.yml",
            }
        )
        for item in files
        if isinstance(item, Mapping)
    )
    return "REPAIRED" if relevant else "BLOCKED"


def _classify_ingress_candidate(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    candidate: _IngressCandidate,
    decisions_by_request: Mapping[int, tuple[ApplicationDecisionRecord, ...]],
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
    current_issue: Mapping[str, object] | None = None,
) -> PreacceptClassification:
    """Classify one current-frontier ingress before reducing the set."""

    decisions = decisions_by_request.get(candidate.request_comment_id, ())
    if len(decisions) > 1:
        return "INVALID"
    if decisions:
        disposition = decisions[0].disposition
        if disposition == "ACCEPTED":
            return "ACCEPTED"
        if disposition == "REJECTED":
            return "REJECTED"
        return "INVALID"

    state = _preaccept_application_state(
        repository,
        token,
        candidate.request_comment_id,
        read=read,
    )
    if state is None:
        return "UNKNOWN"
    if state.state == "RESUMABLE":
        return "LIVE_PREACCEPT"
    if state.state != "REJECTED":
        return "UNKNOWN" if "not-yet-observable" in state.reason else "INVALID"

    exception_status = _preaccept_exception_repair_status(
        repository=repository,
        token=token,
        source=source,
        request_comment_id=candidate.request_comment_id,
        issue_comments=issue_comments,
        current_revision=current_revision,
        read=read,
        candidate=candidate,
        current_issue=current_issue,
    )
    if exception_status == "INVALID":
        return "INVALID"
    if exception_status == "BLOCKED":
        return "NEEDS_REPAIR"
    if exception_status == "TERMINAL_INVALID_INPUT":
        return "TERMINAL_NO_ACCEPT"

    # Historical pre-protocol requests require an independent inertness proof;
    # current protocol terminal failures already carry the application-owned
    # no-mutation boundary from the failed apply job.
    request = candidate.request
    if request is not None:
        relation = _application_protocol_relation(
            repository,
            token,
            authorization_revision=request.authorization_revision,
            read=read,
        )
        if relation == "PRE_PROTOCOL":
            if candidate.body is None or not _legacy_unaccepted_request_is_inert(
                repository,
                token,
                source=source,
                request_comment_id=candidate.request_comment_id,
                request_body=candidate.body,
                issue_comments=issue_comments,
                current_revision=current_revision,
                read=read,
            ):
                return "INVALID"
            return "REJECTED"
        if relation == "INDETERMINATE":
            # The exact completed application run already supplies the
            # authoritative terminal/no-accept boundary.  Historical
            # protocol lineage is compatibility evidence only; an old
            # authorization SHA may legitimately have disappeared from the
            # current commit graph and must not crash dispatch or become a
            # second competing classifier.
            return "TERMINAL_NO_ACCEPT"
    return "TERMINAL_NO_ACCEPT"


def _application_protocol_relation(
    repository: str,
    token: str,
    *,
    authorization_revision: str,
    read: GitHubReader,
) -> Literal["PRE_PROTOCOL", "PROTOCOL", "INDETERMINATE"]:
    """Classify an exact request revision against the durable protocol activation."""

    if authorization_revision == _APPLICATION_DECISION_PROTOCOL_REVISION:
        return "PROTOCOL"
    try:
        before = read(
            repository,
            token,
            f"compare/{authorization_revision}...{_APPLICATION_DECISION_PROTOCOL_REVISION}",
        )
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INDETERMINATE"
    if isinstance(before, Mapping):
        base = before.get("base_commit")
        if (
            before.get("status") == "ahead"
            and isinstance(base, Mapping)
            and base.get("sha") == authorization_revision
        ):
            return "PRE_PROTOCOL"
    try:
        after = read(
            repository,
            token,
            f"compare/{_APPLICATION_DECISION_PROTOCOL_REVISION}...{authorization_revision}",
        )
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INDETERMINATE"
    if isinstance(after, Mapping):
        base = after.get("base_commit")
        if (
            after.get("status") in {"ahead", "identical"}
            and isinstance(base, Mapping)
            and base.get("sha") == _APPLICATION_DECISION_PROTOCOL_REVISION
        ):
            return "PROTOCOL"
    return "INDETERMINATE"


def _legacy_unaccepted_request_is_inert(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    request_comment_id: int,
    request_body: str,
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
) -> bool:
    """Prove a pre-protocol request left no request-owned durable consequence."""

    try:
        request = parse_application_request(request_body)
        if request is None:
            return False
        worker = parse_worker_result(request.raw_worker_result, source)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if worker.requested_effects:
        return False

    issue = read(repository, token, f"issues/{source.issue_number}")
    observation = normalize_github_issue(issue) if isinstance(issue, Mapping) else None
    if (
        observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.routing != (source.role, source.action)
        or observation.change != worker.change
    ):
        return False

    expected_kind = worker.typed_result.result.kind.value
    for comment in issue_comments:
        event = parse_formal_result(comment, current_revision=current_revision)
        correlation_fields = (
            None
            if event is None or not isinstance(event.application_correlation, str)
            else _application_correlation_fields(event.application_correlation)
        )
        if (
            event is not None
            and event.issue_number == source.issue_number
            and event.change == worker.change
            and event.role == source.role
            and event.action == source.action
            and event.result_kind == expected_kind
            and correlation_fields is not None
            and correlation_fields[1] == str(request_comment_id)
        ):
            return False

    # The request id is part of the proof boundary even though a pre-protocol
    # request has no APPLICATION_DECISION record to bind it.
    return request_comment_id > 0


def _derive_frontier(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    current_issue: Mapping[str, object],
    issue_comments: tuple[Mapping[str, object], ...],
    lifecycle_events: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
    historical_archive: HistoricalArchiveSettlement | None = None,
) -> tuple[CurrentFrontier | None, bool]:
    """Read the current frontier through the canonical formal qualifier."""

    observation = normalize_github_issue(current_issue)
    if (
        observation is None
        or not observation.authoritative
        or observation.issue_number != source.issue_number
        or observation.state not in {"open", "closed"}
        or observation.routing != (source.role, source.action)
        or observation.change == ""
    ):
        return None, False
    qualification = build_qualification_input(
        repository=repository,
        issue_number=source.issue_number,
        change=observation.change,
        state=observation.state,
        current_routing=observation.routing,
        comments=issue_comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle_events,
    )
    if qualification.events:
        latest_revision = qualification.events[-1].default_branch_revision
        if latest_revision is None:
            return None, False
        ancestry = _authorization_ancestry(
            repository,
            token,
            authorization_revision=latest_revision,
            current_revision=current_revision,
            read=read,
        )
        if ancestry is None:
            return None, False
        qualification = replace(qualification, authorization_ancestry=ancestry)
    qualification = _observe_initial_source_admission(
        qualification, issue_comments, repository=repository, token=token, read=read
    )
    qualification = bind_historical_archive_settlement(
        replace(qualification, historical_archive=historical_archive),
        issue_comments,
        repository=repository,
        token=token,
        read=read,
    )
    frontier = derive_current_frontier(qualification)
    if frontier is None:
        qualification = observe_unrouted_openspec_review_for_qualification(
            repository, token, qualification, comments=issue_comments, read=read
        )
        frontier = derive_current_frontier(qualification)
    return frontier, frontier is not None


def _frontier_comment_id(frontier: CurrentFrontier | None) -> int | None:
    if frontier is None or frontier.event is None:
        return None
    comment_id = getattr(frontier.event, "comment_id", None)
    return _positive_int(comment_id)


def derive_unanswered_human_wait(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    current_revision: str,
    read: GitHubReader = _github_json,
) -> bool:
    """Prove an unchanged same-action Human question from current GitHub truth.

    This is deliberately a narrow no-op qualification, not a cached BLOCKED
    result. Any fresh Issue event, comment, or changed main revision resumes
    ordinary semantics; missing evidence never qualifies a suppressing wait.
    """

    if (source.role, source.action) != ("lead", "resolve-question"):
        return False
    try:
        issue = read(repository, token, f"issues/{source.issue_number}")
        if not isinstance(issue, Mapping):
            return False
        comments = _paged_list(
            repository,
            token,
            f"issues/{source.issue_number}/comments?sort=created&direction=asc",
            read=read,
        )
        lifecycle = _paged_list(
            repository, token, f"issues/{source.issue_number}/timeline", read=read
        )
        frontier, qualified = _derive_frontier(
            repository=repository,
            token=token,
            source=source,
            current_issue=cast(Mapping[str, object], issue),
            issue_comments=comments,
            lifecycle_events=lifecycle,
            current_revision=current_revision,
            read=read,
        )
    except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return False
    if not qualified or frontier is None or not isinstance(frontier.event, FormalLifecycleEvent):
        return False
    event = frontier.event
    if (
        not event.valid
        or event.comment_id is None
        or event.action != "resolve-question"
        or event.result_kind != "human-decision-required"
        or event.successor != ("lead", "resolve-question")
        or event.default_branch_revision != current_revision
        or frontier.current_routing != ("lead", "resolve-question")
    ):
        return False
    anchor = [item for item in comments if item.get("id") == event.comment_id]
    if len(anchor) != 1:
        return False
    since = _comment_time(anchor[0])
    if (
        since is None
        or anchor[0].get("updated_at") != since
        or not isinstance(issue.get("updated_at"), str)
        or cast(str, issue["updated_at"]) > since
    ):
        return False
    # A newer comment may be a qualifying Human answer, or new material
    # source evidence. Neither may be silenced merely by unchanged routing.
    if any(
        item.get("id") != event.comment_id
        and (not isinstance(item.get("created_at"), str) or cast(str, item["created_at"]) >= since)
        for item in comments
    ):
        return False
    # Issue mutations are also source evidence. Same-second event order is
    # not inferred; in doubt, resume rather than suppress.
    return not any(
        item.get("event") != "commented"
        or item.get("id") != event.comment_id
        or item.get("created_at") != since
        for item in lifecycle
        if not isinstance(item.get("created_at"), str) or cast(str, item["created_at"]) >= since
    )


def apply_derived_human_wait(
    decision: DispatchDecision,
    *,
    repository: str,
    token: str,
    current_revision: str,
    read: GitHubReader = _github_json,
) -> DispatchDecision:
    """Keep the Action-only selector intact and prevent repeated ingress."""

    if (
        decision.disposition != "AUTHORIZE"
        or decision.selected_routing != ("lead", "resolve-question")
        or decision.selected_issue_id is None
    ):
        return decision
    if not derive_unanswered_human_wait(
        repository,
        token,
        source=WorkerRequest(decision.selected_issue_id, "lead", "resolve-question"),
        current_revision=current_revision,
        read=read,
    ):
        return decision
    return replace(
        decision,
        selected_issue_id=None,
        selected_routing=None,
        disposition="FAIL_CLOSED",
        reason="human-question-awaiting-new-evidence",
    )


def _belongs_to_current_frontier(
    request_comment_id: int,
    frontier: CurrentFrontier | None,
    *,
    occurrence_created_at: str | None = None,
) -> bool:
    """Retain evidence not proven historical relative to the current frontier.

    Formal routes use the latest qualified consequence comment as their causal
    boundary.  A first pre-activation route has no such consequence, so it
    uses the active Issue-timeline routing admission.  This is a candidate
    filter, not proof of current-occurrence authority.
    """

    boundary = _frontier_comment_id(frontier)
    if boundary is not None:
        return request_comment_id > boundary
    if frontier is None or frontier.occurrence_anchor is None:
        return False
    anchor_time = frontier.occurrence_anchor.created_at
    if anchor_time is None:
        return False
    # Cross-Issue timestamps have second precision. Only strictly earlier
    # evidence is historical here. Retain ties and missing timestamps for
    # the existing ingress/decision classifier, without inferring causality.
    return occurrence_created_at is None or occurrence_created_at >= anchor_time


def _accepted_intent_owns_frontier(
    record: ApplicationDecisionRecord,
    frontier: CurrentFrontier | None,
    *,
    source: WorkerRequest,
) -> bool:
    """Allow a same-Action result to bind its own recurrence frontier.

    For ``A -> A`` the accepted request necessarily precedes its formal result,
    while the repository route remains ``A``.  The existing
    ``Application-Correlation`` is the causal binding that distinguishes this
    current occurrence from an earlier accepted request; it is not a new
    persisted generation or epoch.
    """

    if frontier is None or frontier.event is None:
        return False
    correlation = getattr(frontier.event, "application_correlation", None)
    if not isinstance(correlation, str):
        return False
    fields = _application_correlation_fields(correlation)
    if fields is None:
        return False
    return (
        fields[1] == str(record.request_comment_id)
        and fields[2] == str(source.issue_number)
        and fields[4] == source.role
        and fields[5] == source.action
        and fields[6] == record.result_kind.lower().replace("_", "-")
    )


def _frontier_application_decisions(
    decisions: tuple[ApplicationDecisionRecord, ...],
    frontier: CurrentFrontier | None,
) -> tuple[ApplicationDecisionRecord, ...]:
    """Resolve the ACCEPTED intent that owns the qualified formal frontier."""

    if frontier is None or frontier.event is None:
        return ()
    correlation = getattr(frontier.event, "application_correlation", None)
    if not isinstance(correlation, str):
        return ()
    fields = _application_correlation_fields(correlation)
    if fields is None:
        return ()
    request_comment_id = _positive_int_string(fields[1])
    if request_comment_id is None:
        return ()
    return tuple(
        record
        for record in decisions
        if record.request_comment_id == request_comment_id
        and record.issue_number == frontier.issue_number
        and record.change == frontier.change
        and record.role == fields[4]
        and record.action == fields[5]
        and record.result_kind == fields[6]
    )


def _continuation_transport_comment_ids(
    *,
    repository: str,
    owner: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    recent_comments: tuple[Mapping[str, object], ...],
    token: str,
    read: GitHubReader,
    discover_runs: Callable[[tuple[int, ...]], tuple[Mapping[str, object], ...] | None]
    | None = None,
) -> tuple[int, ...] | None:
    """Find fresh transport comments for one immutable accepted intent.

    A continuation comment is deliberately not an application intent.  It is
    only a new issue-comment workflow boundary, content-addressed to the one
    accepted decision body.  Runs started by that boundary have a different
    GitHub comment id in their run name, so the recovery reducer must bind
    exactly those runs while ignoring the exhausted predecessor run.
    """

    decision_bodies = []
    for comment in issue_comments:
        if not is_github_actions_comment(comment):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        parsed = parse_application_decision(body)
        if (
            parsed is not None
            and parsed.request_comment_id == record.request_comment_id
            and parsed.disposition == "ACCEPTED"
            and parsed.issue_number == source.issue_number
            and parsed.role == source.role
            and parsed.action == source.action
        ):
            decision_bodies.append(body)
    if len(decision_bodies) != 1:
        return ()
    decision_sha256 = hashlib.sha256(decision_bodies[0].encode("utf-8")).hexdigest()
    matches: dict[int, ApplicationContinuationRequest] = {}
    for comment in recent_comments:
        if not _trusted_connector_comment(comment, owner):
            continue
        body = comment.get("body")
        comment_id = _positive_int(comment.get("id"))
        if not isinstance(body, str) or comment_id is None:
            continue
        continuation = parse_application_continuation_request(body)
        if continuation is None:
            continue
        try:
            expected_correlation = application_continuation_correlation(
                repository,
                source.issue_number,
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
        except ValueError:
            continue
        if (
            continuation.issue_number == source.issue_number
            and continuation.original_request_comment_id == record.request_comment_id
            and continuation.accepted_decision_sha256 == decision_sha256
            and continuation.continuation_correlation == expected_correlation
        ):
            matches[comment_id] = continuation
    if not matches:
        return ()
    discovered_ids = (record.request_comment_id, *sorted(matches))
    workflow_runs = (
        discover_runs(discovered_ids)
        if discover_runs is not None
        else _application_runs(
            repository,
            token,
            record.request_comment_id,
            read=read,
            transport_comment_ids=discovered_ids,
        )
    )
    return _continuation_leaf_comment_ids(
        request_comment_id=record.request_comment_id,
        continuation_predecessors={
            comment_id: (
                continuation.predecessor_run_id,
                continuation.predecessor_run_attempt,
            )
            for comment_id, continuation in matches.items()
        },
        workflow_runs=workflow_runs,
    )


def _continuation_leaf_comment_ids(
    *,
    request_comment_id: int,
    continuation_predecessors: Mapping[int, tuple[int, int]],
    workflow_runs: tuple[Mapping[str, object], ...] | None,
) -> tuple[int, ...] | None:
    """Reduce trusted continuation comments to the leaf of their observed run chain.

    None means the Actions run lineage is incomplete or ambiguous, so the
    caller must fail closed. Multiple leaf ids preserve a real branch for an
    explicit ambiguity result.
    """

    if not continuation_predecessors:
        return ()
    if workflow_runs is None:
        return None
    transport_ids = set(continuation_predecessors)
    if request_comment_id in transport_ids:
        return None
    transport_ids.add(request_comment_id)
    run_by_comment: dict[int, tuple[int, int]] = {}
    for run in workflow_runs:
        title = run.get("display_title")
        if not isinstance(title, str):
            continue
        comment_id = parse_application_run_name(title)
        if comment_id is None or comment_id not in transport_ids:
            continue
        run_id = _positive_int(run.get("id"))
        run_attempt = _positive_int(run.get("run_attempt"))
        if run_id is None or run_attempt is None:
            return None
        identity = (run_id, run_attempt)
        previous = run_by_comment.get(comment_id)
        if previous is not None and previous != identity:
            return None
        run_by_comment[comment_id] = identity
    if set(run_by_comment) != transport_ids:
        return None

    comment_by_run: dict[int, int] = {}
    for comment_id, (run_id, _latest_attempt) in run_by_comment.items():
        if run_id in comment_by_run:
            return None
        comment_by_run[run_id] = comment_id

    children: dict[int, list[int]] = {comment_id: [] for comment_id in transport_ids}
    for child_id, predecessor_identity in continuation_predecessors.items():
        predecessor_run_id, predecessor_run_attempt = predecessor_identity
        parent_id = comment_by_run.get(predecessor_run_id)
        if parent_id is None:
            return None
        latest_attempt = run_by_comment[parent_id][1]
        if predecessor_run_attempt > latest_attempt:
            return None
        children[parent_id].append(child_id)

    leaves: set[int] = set()
    visited: set[int] = set()
    active: set[int] = set()

    def visit(comment_id: int) -> bool:
        if comment_id in active or comment_id in visited:
            return False
        active.add(comment_id)
        visited.add(comment_id)
        descendants = children[comment_id]
        if not descendants and comment_id != request_comment_id:
            leaves.add(comment_id)
        for child_id in descendants:
            if not visit(child_id):
                return False
        active.remove(comment_id)
        return True

    if not visit(request_comment_id) or visited != transport_ids:
        return None
    return tuple(sorted(leaves))


def _application_continuation_body(
    *,
    repository: str,
    token: str,
    source: WorkerRequest,
    request_comment_id: int,
    predecessor_evidence: ApplicationRecoveryArtifact | ApplicationExceptionArtifact | None = None,
    read: GitHubReader = _github_json,
    current_revision: str | None = None,
    observed_comments: tuple[tuple[Mapping[str, object], ...], tuple[Mapping[str, object], ...]]
    | None = None,
) -> str | None:
    """Render one exact continuation transport for a qualified predecessor."""

    if predecessor_evidence is None:
        return None
    if isinstance(predecessor_evidence, ApplicationRecoveryArtifact) and (
        predecessor_evidence.failure_evidence_sha256
        in cast(list[str], predecessor_evidence.document["prior_failure_evidence_sha256"])
    ):
        return None
    issue_comments = (
        observed_comments[0]
        if observed_comments is not None
        else _paged_list(
            repository,
            token,
            f"issues/{source.issue_number}/comments?sort=created&direction=asc",
            read=read,
        )
    )
    matches: list[tuple[str, str]] = []
    for comment in issue_comments:
        if not is_github_actions_comment(comment):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        record = parse_application_decision(body)
        if (
            record is not None
            and record.request_comment_id == request_comment_id
            and record.disposition == "ACCEPTED"
            and record.issue_number == source.issue_number
            and record.role == source.role
            and record.action == source.action
        ):
            created_at = _comment_time(comment)
            if created_at is None:
                return None
            matches.append((body, created_at))
    if len(matches) != 1:
        return None
    decision_sha256 = hashlib.sha256(matches[0][0].encode("utf-8")).hexdigest()
    if predecessor_evidence.accepted_decision_sha256 != decision_sha256:
        return None
    if isinstance(predecessor_evidence, ApplicationExceptionArtifact):
        accepted_record = parse_application_decision(matches[0][0])
        if (
            accepted_record is None
            or classify_application_exception_recovery(
                record=accepted_record,
                artifact=predecessor_evidence,
                repository=repository,
                token=token,
                expected_revision=current_revision,
            ).continuation
            != "CONTINUE"
        ):
            return None
    elif not predecessor_evidence.continuation_eligible:
        accepted_record = parse_application_decision(matches[0][0])
        if (
            accepted_record is None
            or classify_post_effect_result_recovery(
                record=accepted_record,
                artifact=predecessor_evidence,
                repository=repository,
                token=token,
            ).continuation
            != "CONTINUE"
        ):
            return None
    body = render_application_continuation_request(
        repository=repository,
        issue_number=source.issue_number,
        original_request_comment_id=request_comment_id,
        accepted_decision_sha256=decision_sha256,
        predecessor_run_id=predecessor_evidence.run_id,
        predecessor_run_attempt=predecessor_evidence.run_attempt,
        predecessor_job_id=predecessor_evidence.job_id,
        predecessor_artifact_id=predecessor_evidence.artifact_id,
        predecessor_artifact_digest=predecessor_evidence.artifact_digest,
        failure_evidence_sha256=predecessor_evidence.failure_evidence_sha256,
        recovery_episode_sha256=predecessor_evidence.recovery_episode_sha256,
    )
    parsed_body = parse_application_continuation_request(body)
    if parsed_body is None:
        raise RuntimeError("rendered application continuation is not parseable")
    # Continuations are carried on Runtime shards, never on the source Issue.
    # Observe the complete repository-wide lineage since the immutable ACCEPT;
    # the current-day shard alone cannot prove that a predecessor is unused.
    history_query = urlencode({"sort": "created", "direction": "asc", "since": matches[0][1]})
    comments = (
        observed_comments[1]
        if observed_comments is not None
        else _paged_list(
            repository,
            token,
            f"issues/comments?{history_query}",
            read=read,
        )
    )
    existing_correlations = {
        comment_id
        for item in comments
        if isinstance(item, Mapping)
        and isinstance(item.get("body"), str)
        and (comment_id := _positive_int(item.get("id"))) is not None
        and (existing := parse_application_continuation_request(cast(str, item.get("body"))))
        is not None
        and _trusted_connector_comment(item, repository.split("/", 1)[0])
        and existing.continuation_correlation == parsed_body.continuation_correlation
    }
    if existing_correlations:
        return None
    return body


def _development_acceptance_source(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    default_branch: str,
    read: GitHubReader,
    historical_runs: Callable[[], tuple[Mapping[str, object], ...] | None] | None = None,
    bound_to_source_time: bool = False,
) -> DevelopmentDispatchSource | None:
    document = json.loads(record.raw_worker_result)
    stored = document.get("_native_development_dispatch") if isinstance(document, dict) else None
    if stored is None and isinstance(document, Mapping):
        delivery = document.get("_native_implementation_delivery")
        if isinstance(delivery, Mapping):
            stored = delivery.get("dispatch")
    if not isinstance(stored, Mapping):
        return None
    qualified = qualify_development_dispatch_source(
        repository,
        token,
        source=source,
        request_comment_id=record.request_comment_id,
        current_revision=record.authorization_revision,
        default_branch=default_branch,
        read=read,
        expected_source=stored,
        historical_runs=historical_runs,
        bound_to_source_time=bound_to_source_time,
    )
    return qualified if qualified is not None and asdict(qualified) == stored else None


def _development_planning_boundary(
    repository: str,
    token: str,
    *,
    receipt: DevelopmentDispatchSource,
    read: GitHubReader,
) -> datetime | None:
    jobs = github_complete_job_inventory(
        repository, token, run_id=receipt.run_id, run_attempt=receipt.run_attempt, read=read
    )
    if jobs is None:
        return None
    planners = [job for job in jobs if job.get("name") == "bridge"]
    if len(planners) != 1:
        return None
    planner = planners[0]
    steps = planner.get("steps")
    if (
        planner.get("id") != receipt.job_id
        or planner.get("run_id") != receipt.run_id
        or planner.get("run_attempt") != receipt.run_attempt
        or planner.get("head_sha") != receipt.authorization_revision
        or planner.get("status") != "completed"
        or planner.get("conclusion") != "success"
        or not isinstance(steps, list)
    ):
        return None
    planning = [
        step
        for step in steps
        if isinstance(step, Mapping)
        and step.get("name") == "Plan exact correlated machine dispatch decision"
    ]
    if len(planning) != 1:
        return None
    started = _quality_time(planner.get("started_at"))
    boundary = _quality_time(planning[0].get("started_at"))
    completed = _quality_time(planner.get("completed_at"))
    if (
        started is None
        or boundary is None
        or completed is None
        or not started <= boundary <= completed
    ):
        return None
    return boundary


def development_predecessor_evidence(
    completion: ApplicationCompletion, authorization_revision: str
) -> dict[str, object] | None:
    """Project the shared settled proof into the existing immutable ACCEPT intent."""
    obligation = completion.settled_quality_obligation
    observation = completion.quality_observation
    record = completion.accepted_record
    digest = completion.accepted_decision_sha256
    if (
        completion.state != "COMPLETE"
        or obligation is None
        or observation is None
        or record is None
        or digest is None
        or observation.outcome not in ("PASS", "FAIL", "CONFLICT")
        or observation.attempts is None
    ):
        return None
    attempts = [
        asdict(attempt)
        for attempt in observation.attempts
        if attempt.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
    ]
    if not attempts:
        return None
    return {
        "request_comment_id": record.request_comment_id,
        "accepted_decision_sha256": digest,
        "revision": obligation.revision,
        "branch": obligation.branch,
        "workflow_blob": obligation.workflow_blob,
        "obligation_id": obligation.obligation_id,
        "authorization_revision": authorization_revision,
        "attempts": attempts,
        **(
            {"forward_correction_comment_id": obligation.forward_correction_comment_id}
            if obligation.forward_correction_comment_id is not None
            else {}
        ),
    }


def _native_strict_marker_evidence(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    current_revision: str,
    read: GitHubReader,
    accepted_boundary: tuple[datetime, frozenset[tuple[int, int, int]]] | None = None,
    verify_pinned_toolchain: bool = False,
) -> tuple[tuple[int, int, int], ...]:
    """Qualify an ordinary native strict PASS, including the executed checkout."""
    path = ".github/workflows/openspec-validate.yml"
    definitions = [
        read(repository, token, f"contents/{path}?{urlencode({'ref': ref})}")
        for ref in (current_revision, revision)
    ]
    if any(
        not isinstance(item, Mapping)
        or item.get("type") != "file"
        or item.get("path") != path
        or not isinstance(item.get("sha"), str)
        or _SHA.fullmatch(item["sha"]) is None
        for item in definitions
    ):
        return ()
    if (
        cast(Mapping[str, object], definitions[0])["sha"]
        != cast(Mapping[str, object], definitions[1])["sha"]
    ):
        return ()
    if verify_pinned_toolchain:
        # Strict uses the pin, compatibility script, and its archive helper
        # from the actual H checkout, not just the workflow YAML.
        for tool_input in (
            ".github/openspec-version",
            ".github/scripts/openspec_compatibility.py",
            ".github/scripts/openspec_archive.py",
        ):
            pinned = _quality_content_blob(
                repository, token, current_revision, tool_input, read=read
            )
            if (
                pinned is None
                or _quality_content_blob(repository, token, revision, tool_input, read=read)
                != pinned
            ):
                return ()
    required_steps = (
        "Checkout validation target",
        "Verify exact checkout revision",
        "Run actions/setup-node@v4",
        "Install qualified OpenSpec baseline",
        "Show OpenSpec version",
        "Qualify executable compatibility",
        "Show active changes",
        "Validate all OpenSpec artifacts",
    )
    action_events = ("push", "pull_request")
    targets: list[tuple[str | None, int, int, int | None]] = []
    if accepted_boundary is not None:
        # The exact re-read of each cited attempt binds repository, workflow,
        # trigger, branch, checkout and unique job. An uncited later run or
        # retry neither changes membership nor reopens an immutable verdict.
        targets.extend((None, *identity) for identity in sorted(accepted_boundary[1]))
    else:
        for event in action_events:
            runs = _complete_workflow_runs(
                repository,
                token,
                "openspec-validate.yml",
                read=read,
                event=event,
                head_sha=revision,
                require_count=True,
            )
            if runs is None:
                return ()
            for run in runs:
                if run.get("head_branch") != branch:
                    continue
                run_id = _positive_int(run.get("id"))
                attempt = _positive_int(run.get("run_attempt"))
                if run_id is None or attempt is None:
                    return ()
                targets.extend((event, run_id, number, None) for number in range(1, attempt + 1))

    observed: list[tuple[int, int, int]] = []
    for expected_event, run_id, number, cited_job in targets:
        row = read(repository, token, f"actions/runs/{run_id}/attempts/{number}")
        if not isinstance(row, Mapping):
            return ()
        repo = row.get("repository")
        head_repo = row.get("head_repository")
        if (
            row.get("id") != run_id
            or row.get("run_attempt") != number
            or row.get("path") != path
            or row.get("event") not in action_events
            or (expected_event is not None and row.get("event") != expected_event)
            or row.get("head_sha") != revision
            or row.get("head_branch") != branch
            or not isinstance(repo, Mapping)
            or repo.get("full_name") != repository
            or not isinstance(head_repo, Mapping)
            or head_repo.get("full_name") != repository
            or row.get("status") != "completed"
            or row.get("conclusion") != "success"
        ):
            return ()
        jobs = github_complete_job_inventory(
            repository, token, run_id=run_id, run_attempt=number, read=read
        )
        if jobs is None or len(jobs) != 1:
            return ()
        job = jobs[0]
        job_id = _positive_int(job.get("id"))
        steps = job.get("steps")
        if (
            job_id is None
            or (cited_job is not None and job_id != cited_job)
            or job.get("name") != "validate"
            or job.get("run_id") != run_id
            or job.get("run_attempt") != number
            or job.get("head_sha") != revision
            or job.get("status") != "completed"
            or job.get("conclusion") != "success"
            or not isinstance(steps, list)
        ):
            return ()
        executed = tuple(
            step
            for step in steps
            if isinstance(step, Mapping)
            and step.get("name") in required_steps
            and step.get("status") == "completed"
            and step.get("conclusion") == "success"
        )
        if tuple(step.get("name") for step in executed) != required_steps:
            return ()
        identity = run_id, number, job_id
        if accepted_boundary is not None:
            # A successful attempt today cannot backdate the accepted
            # publication's original native validation verdict.
            cutoff = accepted_boundary[0]
            job_start = _quality_time(job.get("started_at"))
            job_end = _quality_time(job.get("completed_at"))
            strict_start = _quality_time(executed[-1].get("started_at"))
            strict_end = _quality_time(executed[-1].get("completed_at"))
            if (
                job_start is None
                or job_end is None
                or strict_start is None
                or strict_end is None
                or not job_start <= strict_start <= strict_end <= job_end
                or strict_end >= cutoff
            ):
                return ()
        if not _recovery_review_log_proves_checkout(
            _github_job_log(repository, token, job_id), repository, revision
        ):
            return ()
        observed.append(identity)
    return tuple(observed)


def _bound_legacy_delivery_scope(
    repository: str,
    token: str,
    *,
    original: EffectBatch,
    record: ApplicationDecisionRecord,
    event: FormalLifecycleEvent,
    review: FormalLifecycleEvent,
    formal_comment: Mapping[str, object],
    scope: tuple[str, ...],
    comments: tuple[Mapping[str, object], ...],
    branch: str,
    pr_number: int,
) -> bool:
    """Read a completed legacy bundle; never authorize or replay its effects."""
    if (
        event.revision is None
        or event.application_correlation is None
        or review.revision is None
        or len(original.effects) != 2
        or original.effects[0].kind != "github-mutation"
        or original.effects[1].kind != "issue-comment"
    ):
        return False
    request = find_materialization_payload(
        json.loads(original.effects[0].payload_json), original.source
    )
    checkpoint = json.loads(original.effects[1].payload_json)
    if (
        request is None
        or request.expected_change != record.change
        or request.change != record.change
        or request.branch != branch
        or request.pr_number != pr_number
        or not isinstance(checkpoint, dict)
        or checkpoint.get("issue_number") != record.issue_number
        or not isinstance(checkpoint.get("body"), str)
    ):
        return False
    body = cast(str, checkpoint["body"])
    if (
        _slice_checkpoint_completed_task_ids(
            body, source=original.source, change=record.change, request=request
        )
        != scope
    ):
        return False
    lines = body.splitlines()
    correlation_line = next(line for line in lines if line.startswith("Application-Correlation: "))
    if correlation_line not in (
        "Application-Correlation: pending-application-binding",
        f"Application-Correlation: {event.application_correlation}",
    ):
        return False
    expected = "\n".join(
        f"Revision: {event.revision}"
        if line.startswith("Revision: ")
        else f"Application-Correlation: {event.application_correlation}"
        if line == correlation_line
        else line
        for line in lines
    ) + ("\n" if body.endswith("\n") else "")
    checkpoint_comments = [
        comment
        for comment in comments
        if is_github_actions_comment(comment)
        and isinstance(comment.get("body"), str)
        and cast(str, comment["body"]).startswith("SLICE_CHECKPOINT\n")
        and f"Application-Correlation: {event.application_correlation}"
        in cast(str, comment["body"]).splitlines()
    ]
    accepted_comments = [
        comment
        for comment in comments
        if is_github_actions_comment(comment)
        and parse_application_decision(comment.get("body")) == record
    ]
    if (
        len(checkpoint_comments) != 1
        or checkpoint_comments[0].get("body") != expected
        or len(accepted_comments) != 1
    ):
        return False
    ordered = (accepted_comments[0], checkpoint_comments[0], formal_comment)
    stamps = tuple(_quality_time(comment.get("created_at")) for comment in ordered)
    if (
        any(
            comment.get("created_at") != comment.get("updated_at")
            or _positive_int(comment.get("id")) is None
            for comment in ordered
        )
        or stamps[0] is None
        or stamps[1] is None
        or stamps[2] is None
        or not stamps[0] < stamps[1] < stamps[2]
    ):
        return False
    files = tuple(
        file for file in request.files if file.path == f"openspec/changes/{record.change}/tasks.md"
    )
    return (
        len(files) == 1
        and all(
            _content_sha_at(repository, token, path=file.path, revision=event.revision)
            == file.blob_sha
            for file in request.files
        )
        and openspec_review_revision_applies(
            repository,
            token,
            change=record.change,
            reviewed_revision=review.revision,
            head_revision=event.revision,
        )
        and task_checkpoint_is_exact(
            repository,
            token,
            expected_change=record.change,
            base_sha=request.base_sha,
            file=files[0],
            completed_task_ids=scope,
        )
    )


def _native_delivery_formal_matches(evidence: Mapping[str, object], body: object) -> bool:
    if not isinstance(body, str):
        return False
    digest = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return [line for line in body.splitlines() if line.startswith("Evidence:")] == [
        f"Evidence: native-delivery:{digest}"
    ]


def _bound_native_delivery_scope(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    event: FormalLifecycleEvent,
    review: FormalLifecycleEvent,
    scope: tuple[str, ...],
    comments: tuple[Mapping[str, object], ...],
    branch: str,
    pr_number: int,
    revision: str,
    current_revision: str,
    read: GitHubReader,
) -> bool:
    """Bind one historical formal delivery to its immutable accepted evidence."""
    decisions = _application_decisions(comments)
    owners = _frontier_application_decisions(decisions, replace(frontier, event=event))
    if len(owners) != 1 or owners[0].disposition != "ACCEPTED":
        return False
    record = owners[0]
    if (
        sum(item.request_comment_id == record.request_comment_id for item in decisions) != 1
        or _accepted_decision_sha256(record, comments) is None
        or event.revision is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=record.authorization_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=event.revision,
            current_revision=revision,
            read=read,
        )
        is None
    ):
        return False
    original = _qualified_physical_original_accepted_effects(
        record=record, source=source, repository=repository, token=token, read=read
    )
    raw = json.loads(record.raw_worker_result)
    evidence = raw.get("_native_implementation_delivery") if isinstance(raw, dict) else None
    formal = [
        comment
        for comment in comments
        if comment.get("id") == event.comment_id
        and parse_formal_result(comment, current_revision=current_revision) == event
    ]
    if original is None or len(formal) != 1 or not isinstance(formal[0].get("body"), str):
        return False
    if evidence is None and original.effects:
        return _bound_legacy_delivery_scope(
            repository,
            token,
            original=original,
            record=record,
            event=event,
            review=review,
            formal_comment=formal[0],
            scope=scope,
            comments=comments,
            branch=branch,
            pr_number=pr_number,
        )
    if (
        original.effects
        or not isinstance(evidence, Mapping)
        or evidence.get("scope_task_ids") != list(scope)
        or evidence.get("revision") != event.revision
        or evidence.get("result_kind") != event.result_kind
        or evidence.get("branch") != branch
        or evidence.get("pr_number") != pr_number
        or evidence.get("reviewed_revision") != review.revision
        or evidence.get("review_comment_id") != review.comment_id
    ):
        return False
    if not _native_delivery_formal_matches(evidence, formal[0].get("body")):
        return False
    marker_id = _positive_int(evidence.get("marker_request_comment_id"))
    marker_records = [item for item in decisions if item.request_comment_id == marker_id]
    marker_revision = evidence.get("marker_revision")
    marker_blob = evidence.get("marker_blob")
    current_task_blob = evidence.get("current_task_blob", marker_blob)
    if (
        marker_id is None
        or len(marker_records) != 1
        or not isinstance(marker_revision, str)
        or _SHA.fullmatch(marker_revision) is None
        or not isinstance(marker_blob, str)
        or _SHA.fullmatch(marker_blob) is None
        or not isinstance(current_task_blob, str)
        or _SHA.fullmatch(current_task_blob) is None
    ):
        return False
    marker = marker_records[0]
    if (
        marker.disposition != "ACCEPTED"
        or marker.change != record.change
        or _accepted_decision_sha256(marker, comments)
        != evidence.get("marker_accepted_decision_sha256")
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=marker_revision,
            current_revision=event.revision,
            read=read,
        )
        is None
    ):
        return False
    physical = _qualified_physical_original_accepted_effects(
        record=marker, source=source, repository=repository, token=token, read=read
    )
    if physical is None or not _implementation_development_save(physical):
        return False
    if _implementation_development_save(physical, include_task_markers=False):
        return False
    request = find_materialization_payload(json.loads(physical.effects[0].payload_json), source)
    if request is None or request.branch != branch or request.pr_number != pr_number:
        return False
    file = request.files[0]
    quality = evidence.get("quality")
    strict = evidence.get("strict")
    if (
        not isinstance(quality, Mapping)
        or quality.get("revision") != event.revision
        or quality.get("branch") != branch
        or not isinstance(strict, list)
        or not strict
    ):
        return False
    attempts = quality.get("attempts")
    if (
        not isinstance(attempts, list)
        or not attempts
        or any(
            not isinstance(attempt, Mapping)
            or attempt.get("outcome") != "PASS"
            or attempt.get("checkout_revision") != event.revision
            for attempt in attempts
        )
        or any(
            not isinstance(reference, list)
            or len(reference) != 3
            or any(_positive_int(value) is None for value in reference)
            for reference in strict
        )
    ):
        return False
    if "request_comment_id" not in quality:
        accepted_rows = [
            row
            for row in comments
            if is_github_actions_comment(row)
            and parse_application_decision(row.get("body")) == record
        ]
        if (
            len(accepted_rows) != 1
            or accepted_rows[0].get("updated_at") != accepted_rows[0].get("created_at")
            or (boundary := _quality_time(accepted_rows[0].get("created_at"))) is None
        ):
            return False
        repository_info = read(repository, token, "")
        default_branch = (
            repository_info.get("default_branch") if isinstance(repository_info, Mapping) else None
        )
        if not isinstance(default_branch, str):
            return False
        if (
            _ordinary_delivery_quality(
                repository,
                token,
                revision=event.revision,
                branch=branch,
                pr_number=pr_number,
                issue_number=source.issue_number,
                change=frontier.change,
                default_branch=default_branch,
                authorization_revision=record.authorization_revision,
                citation=quality,
                before=boundary,
                read=read,
            )
            is None
        ):
            return False
        cited = frozenset((item[0], item[1], item[2]) for item in strict)
        if len(cited) != len(strict) or cited != frozenset(
            _native_strict_marker_evidence(
                repository,
                token,
                revision=event.revision,
                branch=branch,
                current_revision=record.authorization_revision,
                accepted_boundary=(boundary, cited),
                verify_pinned_toolchain=True,
                read=read,
            )
        ):
            return False
    else:
        quality_id = _positive_int(quality.get("request_comment_id"))
        quality_records = [item for item in decisions if item.request_comment_id == quality_id]
        if (
            quality_id is None
            or len(quality_records) != 1
            or quality_records[0].disposition != "ACCEPTED"
            or (quality_records[0].issue_number, quality_records[0].role, quality_records[0].action)
            != (source.issue_number, source.role, source.action)
            or quality_records[0].change != record.change
            or _accepted_decision_sha256(quality_records[0], comments)
            != quality.get("accepted_decision_sha256")
        ):
            return False
    return (
        file.blob_sha == marker_blob
        and _content_sha_at(repository, token, path=file.path, revision=marker_revision)
        == marker_blob
        and _content_sha_at(repository, token, path=file.path, revision=event.revision)
        == current_task_blob
        and task_checkpoint_is_exact(
            repository,
            token,
            expected_change=record.change,
            base_sha=request.base_sha,
            file=file,
            completed_task_ids=scope,
        )
    )


_OPENSPEC_PASS = ("reviewer", "review-openspec", "pass")
_SCOPE_REVIEW_HANDOFF = (
    ("executor", "implement-change", "spec-blocker"),
    ("lead", "resolve-question", "ready-for-openspec-review"),
    _OPENSPEC_PASS,
)


def _review_interval_anchor(
    events: tuple[FormalLifecycleEvent, ...], progress: int | None, settled_request_id: int | None
) -> int:
    """Do not rewind a current renewal across its attributed physical save."""
    index = progress if progress is not None else -1
    while (
        index >= 3
        and (settled_request_id is None or (events[index].comment_id or 0) > settled_request_id)
        and tuple(
            (item.role, item.action, item.result_kind) for item in events[index - 2 : index + 1]
        )
        == _SCOPE_REVIEW_HANDOFF
    ):
        index -= 3
    return index


def _scope_review_origin(
    repository: str,
    token: str,
    *,
    change: str,
    events: tuple[FormalLifecycleEvent, ...],
    latest_review_index: int,
) -> FormalLifecycleEvent:
    """Retain already delivered groups across prior no-scope-change review cycles."""
    index = latest_review_index
    if not any(
        (item.role, item.action, item.result_kind)
        == ("executor", "implement-change", "more-implementation-required")
        for item in events[:index]
    ):
        return events[index]
    while (
        index >= 3
        and tuple(
            (item.role, item.action, item.result_kind) for item in events[index - 2 : index + 1]
        )
        == _SCOPE_REVIEW_HANDOFF
    ):
        prior_review_index = next(
            (
                number
                for number in range(index - 3, -1, -1)
                if (events[number].role, events[number].action, events[number].result_kind)
                == _OPENSPEC_PASS
            ),
            None,
        )
        if prior_review_index is None:
            break
        renewed = events[index]
        if (
            renewed.default_branch_revision is None
            or _review_renewal_scope(
                repository,
                token,
                change=change,
                original=events[prior_review_index],
                renewed=renewed,
                current_revision=renewed.default_branch_revision,
                allow_additive_marker=False,
            )
            != "PRESERVED"
        ):
            break
        index = prior_review_index
    return events[index]


def _ordinary_implementation_scope(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[Mapping[str, object], ...],
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    branch: str,
    pr_number: int,
    revision: str,
    current_revision: str,
    read: GitHubReader,
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None = None,
    semantic_context: Callable[[FormalLifecycleEvent, tuple[str, ...]], bool] | None = None,
) -> tuple[FormalLifecycleEvent, int] | None:
    """Derive the first undelivered slice from the qualified formal history."""
    event = frontier.event
    if not isinstance(event, FormalLifecycleEvent) or not event.valid:
        return None
    qualification = build_qualification_input(
        issue_number=source.issue_number,
        change=frontier.change,
        state="open",
        current_routing=frontier.current_routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle,
    )
    if not qualification.events or qualification.events[-1] != event:
        return None
    deliveries: list[tuple[FormalLifecycleEvent, FormalLifecycleEvent]] = []
    events = qualification.events
    if scope_renewal is None:
        previous_delivery: list[FormalLifecycleEvent] = []
        review = None
        for item in reversed(events):
            if (
                not item.valid
                or item.issue_number != source.issue_number
                or item.change != frontier.change
            ):
                return None
            identity = item.role, item.action, item.result_kind
            if identity == ("reviewer", "review-openspec", "pass"):
                review = item
                break
            if identity == ("executor", "implement-change", "more-implementation-required"):
                previous_delivery.append(item)
                continue
            iteration_routes = {("executor", "implement-change"), ("lead", "resolve-question")}
            if (item.role, item.action) in iteration_routes and item.successor in iteration_routes:
                continue
            return None
        if review is not None:
            deliveries = [(item, review) for item in reversed(previous_delivery)]
            prior_scope_review = _scope_review_origin(
                repository,
                token,
                change=frontier.change,
                events=events,
                latest_review_index=events.index(review),
            )
            if prior_scope_review != review:
                scope_renewal = prior_scope_review, review
    if scope_renewal is not None:
        deliveries = []
        original, latest = scope_renewal
        if events.count(original) != 1 or events.count(latest) != 1:
            return None
        review = original
        for item in events[events.index(original) + 1 :]:
            if (
                not item.valid
                or item.issue_number != source.issue_number
                or item.change != frontier.change
            ):
                return None
            identity = item.role, item.action, item.result_kind
            if identity == ("reviewer", "review-openspec", "pass"):
                review = item
            elif identity == ("executor", "implement-change", "more-implementation-required"):
                deliveries.append((item, review))
        if review != latest:
            return None

    if review is None or len(deliveries) >= len(slices):
        return None
    applicable = review if scope_renewal is None else scope_renewal[1]
    if applicable.revision is None or not (
        semantic_context(applicable, tuple(task_id for task_id, _ in slices[len(deliveries)]))
        if semantic_context is not None
        else openspec_review_revision_applies(
            repository,
            token,
            change=frontier.change,
            reviewed_revision=applicable.revision,
            head_revision=revision,
        )
    ):
        return None
    for group, (delivery, owner_review) in zip(slices, deliveries, strict=False):
        if not all(checked for _, checked in group) or not _bound_native_delivery_scope(
            repository,
            token,
            source=source,
            frontier=frontier,
            event=delivery,
            review=owner_review,
            scope=tuple(task_id for task_id, _ in group),
            comments=comments,
            branch=branch,
            pr_number=pr_number,
            revision=revision,
            current_revision=current_revision,
            read=read,
        ):
            return None
    return applicable, len(deliveries)


def _reviewed_task_group_indices(
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    task_ids: tuple[str, ...] | None,
) -> set[int] | None:
    """Map every affected task exactly once; distinct groups are not ambiguity."""
    if not task_ids or len(set(task_ids)) != len(task_ids):
        return None
    indices: set[int] = set()
    for task_id in task_ids:
        matches = [
            index
            for index, group in enumerate(slices)
            for approved_id, _ in group
            if approved_id == task_id
        ]
        if len(matches) != 1:
            return None
        indices.add(matches[0])
    return indices


def _qualified_finding_origin(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    finding: FormalLifecycleEvent,
    comments: tuple[Mapping[str, object], ...],
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    revision: str,
    current_revision: str,
    read: GitHubReader,
) -> tuple[dict[str, object], tuple[int, ...] | None] | None:
    """Bind the immutable accepted finding to its exact reviewed plan and scope."""
    if (
        not finding.valid
        or (finding.role, finding.action, finding.result_kind)
        != ("reviewer", "review-implementation", "findings")
        or finding.revision is None
        or finding.default_branch_revision is None
    ):
        return None
    decisions = _application_decisions(comments)
    finding_owners = _frontier_application_decisions(decisions, replace(frontier, event=finding))
    if len(finding_owners) != 1:
        return None
    finding_record = finding_owners[0]
    reviewer = WorkerRequest(source.issue_number, "reviewer", "review-implementation")
    finding_digest = _accepted_decision_sha256(finding_record, comments)
    if (
        finding_record.disposition != "ACCEPTED"
        or sum(item.request_comment_id == finding_record.request_comment_id for item in decisions)
        != 1
        or finding_digest is None
        or finding.application_correlation is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=finding_record.authorization_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return None
    original = _qualified_physical_original_accepted_effects(
        record=finding_record, source=reviewer, repository=repository, token=token, read=read
    )
    if original is None or original.effects:
        return None
    projection = json.loads(
        _application_owned_worker_result(
            finding_record.raw_worker_result,
            source=reviewer,
            change=frontier.change,
            current_revision=finding.default_branch_revision,
            result_revision=finding.revision,
            request_comment_id=finding_record.request_comment_id,
        )
    )
    formal = [
        comment
        for comment in comments
        if comment.get("id") == finding.comment_id
        and parse_formal_result(comment, current_revision=current_revision) == finding
    ]
    if len(formal) != 1 or not isinstance(formal[0].get("body"), str):
        return None
    expected_body = projection.get("result_content")
    if not isinstance(expected_body, str):
        return None
    expected_evidence = [
        line for line in expected_body.splitlines() if line.startswith("Evidence:")
    ]
    observed_evidence = [
        line for line in cast(str, formal[0]["body"]).splitlines() if line.startswith("Evidence:")
    ]
    if len(expected_evidence) != 1 or observed_evidence != expected_evidence:
        return None
    # The immutable accepted finding, already matched to its original
    # request, owns the structured scope. Prose is evidence, never selection.
    finding_worker = _application_worker_for_record(finding_record, reviewer)
    if finding_worker is None:
        return None
    affected_indices = _reviewed_task_group_indices(slices, finding_worker.reviewed_task_ids)
    if finding_worker.reviewed_task_ids is not None and not affected_indices:
        return None
    finding_binding: dict[str, object] = {
        "finding_application_correlation": finding.application_correlation,
        "finding_accepted_decision_sha256": finding_digest,
        "finding_revision": finding.revision,
    }
    # The reviewed task plan and all later markers must survive correction.
    path = f"openspec/changes/{frontier.change}/tasks.md"
    current_blob = _content_sha_at(repository, token, path=path, revision=revision)
    if current_blob is None or current_blob != _content_sha_at(
        repository, token, path=path, revision=finding.revision
    ):
        return None
    return finding_binding, tuple(sorted(affected_indices)) if affected_indices else None


def _qualified_scope_coordination_worker(
    repository: str,
    token: str,
    *,
    frontier: CurrentFrontier,
    event: FormalLifecycleEvent,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
) -> WorkerActionResult | None:
    """Requalify the exact zero-physical-effect coordination consequence."""
    if not event.valid or event.issue_number is None or event.role is None or event.action is None:
        return None
    source = WorkerRequest(event.issue_number, event.role, event.action)
    decisions = _application_decisions(comments)
    owners = _frontier_application_decisions(decisions, replace(frontier, event=event))
    if len(owners) != 1:
        return None
    record = owners[0]
    if (
        record.disposition != "ACCEPTED"
        or event.application_correlation is None
        or sum(item.request_comment_id == record.request_comment_id for item in decisions) != 1
        or _accepted_decision_sha256(record, comments) is None
        or event.revision != event.default_branch_revision
        or event.default_branch_revision != record.authorization_revision
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=record.authorization_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return None
    original = _qualified_physical_original_accepted_effects(
        record=record, source=source, repository=repository, token=token, read=read
    )
    if original is None or original.effects:
        return None
    projection = json.loads(
        _application_owned_worker_result(
            record.raw_worker_result,
            source=source,
            change=frontier.change,
            current_revision=record.authorization_revision,
            result_revision=record.authorization_revision,
            request_comment_id=record.request_comment_id,
        )
    )
    formal = [
        comment
        for comment in comments
        if comment.get("id") == event.comment_id
        and parse_formal_result(comment, current_revision=current_revision) == event
    ]
    if len(formal) != 1 or not isinstance(formal[0].get("body"), str):
        return None
    expected_body = projection.get("result_content")
    if not isinstance(expected_body, str):
        return None
    expected = [line for line in expected_body.splitlines() if line.startswith("Evidence:")]
    observed = [
        line for line in cast(str, formal[0]["body"]).splitlines() if line.startswith("Evidence:")
    ]
    if len(expected) != 1 or observed != expected:
        return None
    return _application_worker_for_record(record, source)


def _renewal_native_application(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    default_branch: str,
    formal_at: datetime,
    ingress_at: datetime,
    accepted_at: datetime,
    validation_revision: str | None,
    read: GitHubReader,
    runs: tuple[Mapping[str, object], ...] | None,
) -> datetime | None:
    """Require a uniquely attributed, zero-ref-write native apply attempt."""
    matching = tuple(
        run
        for run in runs or ()
        if run.get("display_title") == render_application_run_name(record.request_comment_id)
    )
    if len(matching) != 1:
        return None
    run = matching[0]
    run_id = _positive_int(run.get("id"))
    attempt = _positive_int(run.get("run_attempt"))
    if run_id is None or attempt != 1:
        # A previous attempt would need its own terminal effect proof.
        return None
    exact = read(repository, token, f"actions/runs/{run_id}/attempts/{attempt}")
    if not isinstance(exact, Mapping) or any(
        exact.get(key) != value
        for key, value in (
            ("id", run_id),
            ("run_attempt", attempt),
            ("path", f".github/workflows/{_APPLICATION_WORKFLOW}"),
            ("display_title", render_application_run_name(record.request_comment_id)),
            ("event", "issue_comment"),
            ("head_branch", default_branch),
            ("head_sha", record.authorization_revision),
            ("status", "completed"),
            ("conclusion", "success"),
        )
    ):
        return None
    for key in ("repository", "head_repository"):
        origin = exact.get(key)
        if not isinstance(origin, Mapping) or origin.get("full_name") != repository:
            return None
    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=attempt, read=read
    )
    if jobs is None:
        return None
    apply = [item for item in jobs if item.get("name") == "apply"]
    if len(apply) != 1:
        return None
    job = apply[0]
    job_id = _positive_int(job.get("id"))
    started_at = _quality_time(job.get("started_at"))
    completed_at = _quality_time(job.get("completed_at"))
    if (
        job_id is None
        or job.get("run_id") != run_id
        or job.get("run_attempt") != attempt
        or job.get("head_sha") != record.authorization_revision
        or job.get("status") != "completed"
        or job.get("conclusion") != "success"
        or started_at is None
        or completed_at is None
        or not ingress_at <= started_at <= accepted_at < formal_at <= completed_at
        or not isinstance(job.get("steps"), list)
    ):
        return None
    steps = cast(list[object], job["steps"])
    # The ordinary recovery upload is also emitted by successful no-ref
    # Application stages; it is neither a Carrier plan nor a write witness.
    regular_uploads = (
        ("Upload exact application recovery evidence", ("success", "skipped")),
        (
            "Upload final exact application recovery evidence",
            ("success", "skipped") if validation_revision is not None else ("skipped",),
        ),
    )
    for name, allowed in regular_uploads:
        upload = [step for step in steps if isinstance(step, Mapping) and step.get("name") == name]
        if len(upload) != 1 or upload[0].get("conclusion") not in allowed:
            return None
    required_times: dict[str, tuple[datetime, datetime]] = {}
    for name, conclusion in (
        ("Record exact checked-out default-branch revision", "success"),
        ("Freshly authorize and apply repository-owned effects", "success"),
        ("Persist exact external carrier plan", "skipped"),
        ("Upload exact external carrier plan", "skipped"),
        ("End invocation at CarrierRequired boundary", "skipped"),
        ("Upload pre-ACCEPT or interrupted application exception evidence", "skipped"),
        ("Upload post-validation application exception evidence", "skipped"),
        *(
            (name, "success" if validation_revision is not None else "skipped")
            for name in (
                "Select the exact application-owned validation target",
                "Checkout exact validation target",
                "Verify exact validation checkout revision",
                "Validate exact OpenSpec target strictly",
                "Persist the derived successor after exact validation",
            )
        ),
    ):
        steps_named = [
            item for item in steps if isinstance(item, Mapping) and item.get("name") == name
        ]
        if len(steps_named) != 1 or steps_named[0].get("conclusion") != conclusion:
            return None
        if conclusion == "success":
            row = steps_named[0]
            began = _quality_time(row.get("started_at"))
            ended = _quality_time(row.get("completed_at"))
            if (
                row.get("status") != "completed"
                or began is None
                or ended is None
                or not started_at <= began <= ended <= completed_at
            ):
                return None
            required_times[name] = began, ended
    apply_start, apply_end = required_times["Freshly authorize and apply repository-owned effects"]
    if not apply_start <= accepted_at <= apply_end:
        return None
    if validation_revision is None:
        return apply_end if apply_start <= formal_at <= apply_end else None
    target_order = tuple(
        required_times[name]
        for name in (
            "Select the exact application-owned validation target",
            "Checkout exact validation target",
            "Verify exact validation checkout revision",
            "Validate exact OpenSpec target strictly",
            "Persist the derived successor after exact validation",
        )
    )
    persisted_start, persisted_end = target_order[-1]
    if (
        apply_end > target_order[0][0]
        or any(
            previous[1] > following[0]
            for previous, following in zip(target_order[:-1], target_order[1:], strict=True)
        )
        or not persisted_start <= formal_at <= persisted_end
        or not _recovery_review_log_proves_checkout(
            _github_job_log(repository, token, job_id),
            repository,
            validation_revision,
            target_field="validation_target_revision",
        )
    ):
        return None
    return persisted_end


def _marker_governed_path_scope(
    repository: str,
    token: str,
    *,
    before: str,
    after: str,
    task_path: str | None,
    allow_additive_marker: bool,
    allow_marker_recovery: bool = False,
    fresh_marker_correction: bool = False,
) -> Literal["PRESERVED", "ADDITIVE_MARKER", "MARKER_RECOVERY", "FRESH_MARKER_CORRECTION"] | None:
    """Distinguish preserved meaning from exact, scope-limited marker changes."""
    if fresh_marker_correction and (allow_marker_recovery or allow_additive_marker):
        return None
    scope: Literal["PRESERVED", "ADDITIVE_MARKER", "MARKER_RECOVERY", "FRESH_MARKER_CORRECTION"] = (
        "PRESERVED"
    )

    def body(path: str, sha: str) -> bytes:
        return (
            _content_text_at(repository, token, path=path, revision=sha)
            .replace("\r\n", "\n")
            .encode()
        )

    if fresh_marker_correction:
        current_marker_body = body(_MARKER_SPEC_PATH, after)
        current_marker = _canonical_sections(current_marker_body)
        if current_marker is None or not _exact_fresh_marker_correction_context(
            current_marker, current_marker
        ):
            return None
    if before == after:
        return "PRESERVED"

    for path in _ancestor_comparison_paths(repository, token, base_sha=before, revision=after):
        if path.startswith("openspec/specs/") and path.endswith("/spec.md"):
            previous = body(path, before)
            current = (
                current_marker_body
                if fresh_marker_correction and path == _MARKER_SPEC_PATH
                else body(path, after)
            )
            if previous.rstrip(b"\n") == current.rstrip(b"\n"):
                continue
            prior, observed = _canonical_sections(previous), _canonical_sections(current)
            if prior is not None and observed is not None:
                if prior == observed:
                    continue
                if (
                    fresh_marker_correction
                    and path == _MARKER_SPEC_PATH
                    and _exact_fresh_marker_correction_context(prior, observed)
                ):
                    scope = "FRESH_MARKER_CORRECTION"
                    continue
                if (
                    allow_marker_recovery
                    and path == _MARKER_SPEC_PATH
                    and _exact_marker_recovery_addition(prior, observed)
                ):
                    scope = "MARKER_RECOVERY"
                    continue
                if (
                    allow_additive_marker
                    and path == _MARKER_SPEC_PATH
                    and _MARKER_REQUIREMENT not in prior[1]
                    and _has_exact_marker_rule(observed[1])
                    and prior[0] == observed[0]
                    and prior[1]
                    == {
                        name: block
                        for name, block in observed[1].items()
                        if name != _MARKER_REQUIREMENT
                    }
                ):
                    scope = "ADDITIVE_MARKER"
                    continue
        elif (
            path == task_path
            and _task_marker_update_is_checkbox_only(
                _content_text_at(repository, token, path=path, revision=before),
                _content_text_at(repository, token, path=path, revision=after),
            )
            or (
                not path.startswith(("openspec/", "agents/", ".github/"))
                and path not in _PROTECTED_AUTHORITY_PATHS
            )
        ):
            continue
        return None
    return scope


def _marker_governed_paths_preserved(
    repository: str,
    token: str,
    *,
    before: str,
    after: str,
    task_path: str | None = None,
    unused_marker_rule: bool = False,
    fresh_marker_correction: bool = False,
) -> bool:
    """Exact complete governed body applicability for physical marker delivery."""
    return (
        _marker_governed_path_scope(
            repository,
            token,
            before=before,
            after=after,
            task_path=task_path,
            allow_additive_marker=unused_marker_rule,
            fresh_marker_correction=fresh_marker_correction,
        )
        is not None
    )


def _review_change_scope_preserved(
    repository: str, token: str, *, change: str, original: str, renewed: str
) -> bool:
    """Keep the approved active Change distinct from the applicability of a PASS."""
    if original == renewed:
        return True
    task_path = f"openspec/changes/{change}/tasks.md"
    paths = _ancestor_comparison_paths(repository, token, base_sha=original, revision=renewed)
    active = {path for path in paths if path.startswith(f"openspec/changes/{change}/")}
    return not (
        active
        and (
            active != {task_path}
            or not _task_marker_update_is_checkbox_only(
                _content_text_at(repository, token, path=task_path, revision=original),
                _content_text_at(repository, token, path=task_path, revision=renewed),
            )
        )
    )


def _review_renewal_scope(
    repository: str,
    token: str,
    *,
    change: str,
    original: FormalLifecycleEvent,
    renewed: FormalLifecycleEvent,
    current_revision: str,
    allow_additive_marker: bool,
    allow_marker_recovery: bool = False,
    fresh_marker_correction: bool = False,
) -> Literal["PRESERVED", "ADDITIVE_MARKER", "MARKER_RECOVERY", "FRESH_MARKER_CORRECTION"] | None:
    """Review renewal may not redefine the already-approved change or authority."""
    if (
        original.revision is None
        or renewed.revision is None
        or renewed.default_branch_revision is None
    ):
        return None
    if not _review_change_scope_preserved(
        repository, token, change=change, original=original.revision, renewed=renewed.revision
    ):
        return None
    return _marker_governed_path_scope(
        repository,
        token,
        before=renewed.default_branch_revision,
        after=current_revision,
        task_path=None,
        allow_additive_marker=allow_additive_marker,
        allow_marker_recovery=allow_marker_recovery,
        fresh_marker_correction=fresh_marker_correction,
    )


def _clarified_finding_indices(
    repository: str,
    token: str,
    *,
    clarification: FindingScopeClarification | None,
    finding_binding: Mapping[str, object],
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    original: list[Mapping[str, object] | None],
    path: str,
    round_revision: str,
    revision: str,
) -> list[int] | None:
    """One scope qualification shared by new ingress and accepted history."""
    if (
        clarification is None
        or clarification.finding_application_correlation
        != finding_binding["finding_application_correlation"]
        or clarification.finding_accepted_decision_sha256
        != finding_binding["finding_accepted_decision_sha256"]
        or clarification.finding_revision != finding_binding["finding_revision"]
        or clarification.task_plan_blob
        != _content_sha_at(repository, token, path=path, revision=round_revision)
        or clarification.task_plan_blob
        != _content_sha_at(repository, token, path=path, revision=revision)
    ):
        return None
    mapped = _reviewed_task_group_indices(slices, clarification.reviewed_task_ids)
    if not mapped or any(original[index] is None for index in mapped):
        return None
    return sorted(mapped)


def _scope_non_delivery_recurrence(event: FormalLifecycleEvent) -> bool:
    """Recognize a model-defined coordination recurrence, not delivery progress."""
    if (
        not event.valid
        or event.role is None
        or event.action is None
        or event.result_kind is None
        or event.successor != (event.role, event.action)
    ):
        return False
    return (
        consequence_spec_for(event.action, event.result_kind).evidence_target
        is EvidenceTarget.DEFAULT_BRANCH
    )


def _last_scope_progress_index(events: tuple[FormalLifecycleEvent, ...]) -> int | None:
    """Locate a candidate only; the history fold qualifies every recurrence."""
    for index in range(len(events) - 1, -1, -1):
        event = events[index]
        if not event.valid:
            return None
        if not _scope_non_delivery_recurrence(event):
            return index
    return None


def _review_implementation_ready_index(events: tuple[FormalLifecycleEvent, ...]) -> int | None:
    """Locate the delivered READY behind a qualified same-Action review interval."""
    ready_index = _last_scope_progress_index(events)
    if ready_index is None or ready_index < 1:
        return None
    ready = events[ready_index]
    if (
        (ready.role, ready.action, ready.result_kind) != ("executor", "implement-change", "ready")
        or ready.successor != ("reviewer", "review-implementation")
        or ready.revision is None
    ):
        return None
    return ready_index


def _qualified_review_delivery_history(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    review: FormalLifecycleEvent,
    events: tuple[FormalLifecycleEvent, ...],
    comments: tuple[Mapping[str, object], ...],
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    branch: str,
    pr_number: int,
    revision: str,
    current_revision: str,
    read: GitHubReader,
    proposed_clarification: FindingScopeClarification | None = None,
    allow_open_progress: bool = False,
) -> (
    tuple[
        list[Mapping[str, object] | None],
        Mapping[str, object],
        Mapping[str, object],
        tuple[int, ...],
    ]
    | None
):
    """Fold original deliveries and each independently qualified review round."""
    decisions = _application_decisions(comments)
    relevant = events[events.index(review) + 1 :]
    deliveries = [
        event
        for event in relevant
        if (event.role, event.action) == ("executor", "implement-change")
        and event.result_kind in ("ready", "more-implementation-required")
    ]
    if not slices or len(deliveries) < len(slices):
        return None

    def evidence_for(event: FormalLifecycleEvent) -> Mapping[str, object] | None:
        owners = _frontier_application_decisions(decisions, replace(frontier, event=event))
        if len(owners) != 1:
            return None
        document = json.loads(owners[0].raw_worker_result)
        evidence = (
            document.get("_native_implementation_delivery") if isinstance(document, dict) else None
        )
        return evidence if isinstance(evidence, Mapping) else None

    def bound(event: FormalLifecycleEvent, index: int) -> bool:
        return _bound_native_delivery_scope(
            repository,
            token,
            source=source,
            frontier=frontier,
            event=event,
            review=review,
            scope=tuple(task_id for task_id, _ in slices[index]),
            comments=comments,
            branch=branch,
            pr_number=pr_number,
            revision=revision,
            current_revision=current_revision,
            read=read,
        )

    original: list[Mapping[str, object] | None] = []
    for index, event in enumerate(deliveries[: len(slices)]):
        expected_kind = "ready" if index == len(slices) - 1 else "more-implementation-required"
        if event.result_kind != expected_kind or not bound(event, index):
            return None
        original.append(evidence_for(event))
    latest_event = deliveries[len(slices) - 1]
    latest_delivery = original[-1]
    if latest_delivery is None:
        return None
    finding_binding: Mapping[str, object] | None = None
    remaining: list[int] | None = None
    round_revision: str | None = None
    awaiting_clarification = False
    expected_route = latest_event.successor
    for event in relevant[relevant.index(latest_event) + 1 :]:
        if (
            not event.valid
            or event.issue_number != source.issue_number
            or event.change != frontier.change
            or (event.role, event.action) != expected_route
        ):
            return None
        expected_route = event.successor
        identity = (event.role, event.action, event.result_kind)
        if _scope_non_delivery_recurrence(event):
            if (
                _qualified_scope_coordination_worker(
                    repository,
                    token,
                    frontier=frontier,
                    event=event,
                    comments=comments,
                    current_revision=current_revision,
                    read=read,
                )
                is None
            ):
                return None
            continue
        if identity == ("reviewer", "review-implementation", "findings"):
            if (
                finding_binding is not None
                or latest_event.result_kind != "ready"
                or event.revision is None
                or latest_event.revision != event.revision
            ):
                return None
            origin = _qualified_finding_origin(
                repository,
                token,
                source=source,
                frontier=frontier,
                finding=event,
                comments=comments,
                slices=slices,
                revision=event.revision if allow_open_progress else revision,
                current_revision=current_revision,
                read=read,
            )
            if origin is None:
                return None
            finding_binding, indices = origin
            remaining = list(indices) if indices is not None else None
            if remaining is not None and any(original[index] is None for index in remaining):
                return None
            round_revision = event.revision
            awaiting_clarification = False
            continue
        if identity == ("executor", "implement-change", "spec-blocker"):
            if (
                finding_binding is None
                or remaining is not None
                or awaiting_clarification
                or event.successor != ("lead", "resolve-question")
                or _qualified_scope_coordination_worker(
                    repository,
                    token,
                    frontier=frontier,
                    event=event,
                    comments=comments,
                    current_revision=current_revision,
                    read=read,
                )
                is None
            ):
                return None
            awaiting_clarification = True
            continue
        if identity == ("lead", "resolve-question", "ready"):
            if (
                finding_binding is None
                or remaining is not None
                or not awaiting_clarification
                or event.successor != ("executor", "implement-change")
                or round_revision is None
            ):
                return None
            worker = _qualified_scope_coordination_worker(
                repository,
                token,
                frontier=frontier,
                event=event,
                comments=comments,
                current_revision=current_revision,
                read=read,
            )
            clarification = worker.finding_scope_clarification if worker is not None else None
            remaining = _clarified_finding_indices(
                repository,
                token,
                clarification=clarification,
                finding_binding=finding_binding,
                slices=slices,
                original=original,
                path=f"openspec/changes/{frontier.change}/tasks.md",
                round_revision=round_revision,
                revision=round_revision if allow_open_progress else revision,
            )
            if remaining is None:
                return None
            awaiting_clarification = False
            continue
        if (
            finding_binding is None
            or awaiting_clarification
            or (event.role, event.action) != ("executor", "implement-change")
            or event.result_kind not in ("ready", "more-implementation-required")
            or round_revision is None
            or event.revision is None
            or _authorization_ancestry(
                repository,
                token,
                authorization_revision=round_revision,
                current_revision=event.revision,
                read=read,
            )
            is None
        ):
            return None
        occurrence = evidence_for(event)
        if occurrence is None:
            return None
        matching = [
            index
            for index, group in enumerate(slices)
            if [task_id for task_id, _ in group] == occurrence.get("scope_task_ids")
        ]
        if len(matching) != 1:
            return None
        index = matching[0]
        original_scope = original[index]
        if original_scope is None:
            return None
        original_marker_retained = all(
            occurrence.get(key) == original_scope.get(key)
            for key in (
                "marker_request_comment_id",
                "marker_accepted_decision_sha256",
                "marker_revision",
                "marker_blob",
            )
        )
        if not original_marker_retained:
            marker_revision = occurrence.get("marker_revision")
            if (
                not isinstance(marker_revision, str)
                or _SHA.fullmatch(marker_revision) is None
                or marker_revision == round_revision
                or _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=round_revision,
                    current_revision=marker_revision,
                    read=read,
                )
                is None
                or not remaining
                or index != remaining[0]
                or any(occurrence.get(key) != value for key, value in finding_binding.items())
            ):
                return None
        if any(key in occurrence for key in finding_binding):
            if (
                not remaining
                or index != remaining[0]
                or any(occurrence.get(key) != value for key, value in finding_binding.items())
            ):
                return None
            expected_kind = "ready" if len(remaining) == 1 else "more-implementation-required"
            remaining.pop(0)
        else:
            # An already completed legacy single-scope correction remains
            # historical; missing binding cannot qualify a new partial round.
            if remaining is not None and remaining != [index]:
                return None
            expected_kind = "ready"
            remaining = []
        if event.result_kind != expected_kind or not bound(event, index):
            return None
        latest_event = event
        latest_delivery = occurrence
        round_revision = event.revision
        if expected_kind == "ready":
            finding_binding = None
            remaining = None
            round_revision = None
    if proposed_clarification is not None:
        if (
            not awaiting_clarification
            or finding_binding is None
            or remaining is not None
            or round_revision is None
        ):
            return None
        remaining = _clarified_finding_indices(
            repository,
            token,
            clarification=proposed_clarification,
            finding_binding=finding_binding,
            slices=slices,
            original=original,
            path=f"openspec/changes/{frontier.change}/tasks.md",
            round_revision=round_revision,
            revision=revision,
        )
    if finding_binding is not None and not remaining:
        return None
    return original, latest_delivery, finding_binding or {}, tuple(remaining or ())


def qualify_initial_finding_scope_clarification(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    change: str,
    clarification: FindingScopeClarification | None,
    publication_only: bool,
    current_revision: str,
    read: GitHubReader = _github_json,
) -> bool:
    """Qualify the missing historical scope on the current Lead frontier."""
    if (source.role, source.action) != ("lead", "resolve-question"):
        return False
    issue = read(repository, token, f"issues/{source.issue_number}")
    if not isinstance(issue, Mapping) or issue.get("state") != "open":
        return False
    comments = _paged_list(repository, token, f"issues/{source.issue_number}/comments", read=read)
    lifecycle = _paged_list(repository, token, f"issues/{source.issue_number}/timeline", read=read)
    frontier, qualified = _derive_frontier(
        repository=repository,
        token=token,
        source=source,
        current_issue=issue,
        issue_comments=comments,
        lifecycle_events=lifecycle,
        current_revision=current_revision,
        read=read,
    )
    if not qualified or frontier is None or frontier.change != change:
        return False
    qualification = build_qualification_input(
        issue_number=source.issue_number,
        change=change,
        state="open",
        current_routing=frontier.current_routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle,
    )
    events = qualification.events
    if not events or events[-1] != frontier.event:
        return False
    blocker_index = _last_scope_progress_index(events)
    if blocker_index is None:
        return False
    blocker = events[blocker_index]
    if (blocker.role, blocker.action, blocker.result_kind) != (
        "executor",
        "implement-change",
        "spec-blocker",
    ):
        return clarification is None
    finding_index = _last_scope_progress_index(events[:blocker_index])
    if finding_index is None:
        return False
    finding = events[finding_index]
    if (finding.role, finding.action, finding.result_kind) != (
        "reviewer",
        "review-implementation",
        "findings",
    ):
        return clarification is None
    delivered_index = _review_implementation_ready_index(events[:finding_index])
    if delivered_index is None or finding.revision is None:
        return False
    delivered = events[delivered_index]
    if delivered.revision != finding.revision:
        return False
    executor = WorkerRequest(source.issue_number, "executor", "implement-change")
    decisions = _application_decisions(comments)
    owners = _frontier_application_decisions(decisions, replace(frontier, event=delivered))
    if len(owners) != 1:
        return False
    owner = owners[0]
    document = json.loads(owner.raw_worker_result)
    evidence = (
        document.get("_native_implementation_delivery") if isinstance(document, dict) else None
    )
    if evidence is None:
        # Existing legacy materialization keeps its own coordination contract.
        original = _qualified_physical_original_accepted_effects(
            record=owner, source=executor, repository=repository, token=token, read=read
        )
        return (
            clarification is None
            and original is not None
            and any(
                effect.kind == "github-mutation"
                and find_materialization_payload(json.loads(effect.payload_json), executor)
                is not None
                for effect in original.effects
            )
        )
    if not isinstance(evidence, Mapping):
        return False
    pr_number = _positive_int(evidence.get("pr_number"))
    branch = evidence.get("branch")
    if (
        pr_number is None
        or not isinstance(branch, str)
        or evidence.get("revision") != finding.revision
    ):
        return False
    carrier = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=executor,
        change=change,
        pr_number=pr_number,
        current_revision=current_revision,
        read=read,
    )
    revision = carrier.head_sha
    if (
        carrier.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"}
        or carrier.branch != branch
        or revision is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=finding.revision,
            current_revision=revision,
            read=read,
        )
        is None
    ):
        return False
    review = next(
        (
            event
            for event in reversed(events[:delivered_index])
            if (event.role, event.action, event.result_kind)
            == ("reviewer", "review-openspec", "pass")
        ),
        None,
    )
    if (
        review is None
        or not review.valid
        or review.revision is None
        or not openspec_review_revision_applies(
            repository,
            token,
            change=change,
            reviewed_revision=review.revision,
            head_revision=revision,
        )
    ):
        return False
    path = f"openspec/changes/{change}/tasks.md"
    slices = _task_slices(_content_text_at(repository, token, path=path, revision=revision))
    if not slices or not all(checked for group in slices for _, checked in group):
        return False
    origin = _qualified_finding_origin(
        repository,
        token,
        source=executor,
        frontier=frontier,
        finding=finding,
        comments=comments,
        slices=slices,
        revision=revision,
        current_revision=current_revision,
        read=read,
    )
    if origin is None:
        return False
    if origin[1] is not None:
        # A structured finding needs no historical scope clarification.
        return clarification is None
    if clarification is None or not publication_only:
        return False
    history = _qualified_review_delivery_history(
        repository,
        token,
        source=executor,
        frontier=frontier,
        review=review,
        events=events,
        comments=comments,
        slices=slices,
        branch=branch,
        pr_number=pr_number,
        revision=revision,
        current_revision=current_revision,
        read=read,
        proposed_clarification=clarification,
    )
    return history is not None and bool(history[2]) and bool(history[3])


def qualify_initial_implementation_finding(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    change: str,
    evidence_ref: str | None,
    reviewed_task_ids: tuple[str, ...] | None,
    formal_body: str,
    current_revision: str,
    read: GitHubReader = _github_json,
) -> bool:
    """Qualify a fresh native finding on its exact accepted READY carrier."""
    if (source.role, source.action) != ("reviewer", "review-implementation"):
        return False
    issue = read(repository, token, f"issues/{source.issue_number}")
    if not isinstance(issue, Mapping) or issue.get("state") != "open":
        return False
    comments = _paged_list(repository, token, f"issues/{source.issue_number}/comments", read=read)
    lifecycle = _paged_list(repository, token, f"issues/{source.issue_number}/timeline", read=read)
    frontier, qualified = _derive_frontier(
        repository=repository,
        token=token,
        source=source,
        current_issue=issue,
        issue_comments=comments,
        lifecycle_events=lifecycle,
        current_revision=current_revision,
        read=read,
    )
    if not qualified or frontier is None or frontier.change != change:
        return False
    qualification = build_qualification_input(
        issue_number=source.issue_number,
        change=change,
        state="open",
        current_routing=frontier.current_routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle,
    )
    if not qualification.events or qualification.events[-1] != frontier.event:
        return False
    events = qualification.events
    ready_index = _review_implementation_ready_index(events)
    if ready_index is None:
        return False
    ready = events[ready_index]
    if ready.revision is None:
        return False
    executor = WorkerRequest(source.issue_number, "executor", "implement-change")
    decisions = _application_decisions(comments)
    owners = _frontier_application_decisions(decisions, replace(frontier, event=ready))
    if len(owners) != 1:
        return False
    owner = owners[0]
    original = _qualified_physical_original_accepted_effects(
        record=owner, source=executor, repository=repository, token=token, read=read
    )
    if (
        owner.disposition != "ACCEPTED"
        or original is None
        or _accepted_decision_sha256(owner, comments) is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=owner.authorization_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return False
    document = json.loads(owner.raw_worker_result)
    evidence = (
        document.get("_native_implementation_delivery") if isinstance(document, dict) else None
    )
    if evidence is None:
        # An independently proven original legacy materialization remains on its
        # existing reconciliation path. Missing native evidence is not legacy.
        return any(
            effect.kind == "github-mutation"
            and find_materialization_payload(json.loads(effect.payload_json), executor) is not None
            for effect in original.effects
        )
    if not isinstance(evidence, Mapping) or original.effects:
        return False
    pr_number = _positive_int(evidence.get("pr_number"))
    branch = evidence.get("branch")
    revision = ready.revision
    if (
        pr_number is None
        or not isinstance(branch, str)
        or evidence.get("revision") != revision
        or evidence_ref != f"https://github.com/{repository}/commit/{revision}"
        or [line for line in formal_body.splitlines() if line.startswith("Revision: ")]
        != [f"Revision: {revision}"]
    ):
        return False
    carrier = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=change,
        pr_number=pr_number,
        current_revision=current_revision,
        read=read,
    )
    if carrier.branch != branch or carrier.head_sha != revision:
        return False
    if carrier.disposition == "HISTORICAL_MERGED":
        return True
    if carrier.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"}:
        return False
    path = f"openspec/changes/{change}/tasks.md"
    task_blob = _content_sha_at(repository, token, path=path, revision=revision)
    if task_blob is None or task_blob != evidence.get(
        "current_task_blob", evidence.get("marker_blob")
    ):
        return False
    content = _content_text_at(repository, token, path=path, revision=revision)
    slices = _task_slices(content)
    if not slices or not all(checked for group in slices for _, checked in group):
        return False
    affected = _reviewed_task_group_indices(slices, reviewed_task_ids)
    if affected is None:
        return False
    review = next(
        (
            event
            for event in reversed(events[:ready_index])
            if (event.role, event.action, event.result_kind)
            == ("reviewer", "review-openspec", "pass")
        ),
        None,
    )
    if (
        review is None
        or not review.valid
        or review.revision is None
        or not openspec_review_revision_applies(
            repository,
            token,
            change=change,
            reviewed_revision=review.revision,
            head_revision=revision,
        )
    ):
        return False
    history = _qualified_review_delivery_history(
        repository,
        token,
        source=executor,
        frontier=frontier,
        review=review,
        events=events,
        comments=comments,
        slices=slices,
        branch=branch,
        pr_number=pr_number,
        revision=revision,
        current_revision=current_revision,
        read=read,
    )
    if history is None:
        return False
    original_evidence, _, binding, remaining = history
    return not (binding or remaining or any(original_evidence[index] is None for index in affected))


def _reviewed_correction_marker(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[Mapping[str, object], ...],
    slices: tuple[tuple[tuple[str, bool], ...], ...],
    branch: str | None,
    revision: str,
    current_revision: str,
    read: GitHubReader,
    allow_open_progress: bool = False,
) -> (
    tuple[
        FormalLifecycleEvent,
        ApplicationDecisionRecord,
        MaterializationRequest,
        dict[str, object],
        Mapping[str, object],
        Mapping[str, object],
        str,
        Mapping[str, object],
    ]
    | None
):
    """Reuse the next affected approved group's delivered marker."""
    if (
        not slices
        or (
            not allow_open_progress and not all(checked for group in slices for _, checked in group)
        )
        or not isinstance(frontier.event, FormalLifecycleEvent)
        or not frontier.event.valid
    ):
        return None
    qualification = build_qualification_input(
        issue_number=source.issue_number,
        change=frontier.change,
        state="open",
        current_routing=frontier.current_routing,
        comments=comments,
        current_revision=current_revision,
        lifecycle_events=lifecycle,
    )
    events = qualification.events
    if len(events) < 3 or events[-1] != frontier.event:
        return None
    # The last finding is a candidate, not an authorization to skip history.
    # The shared fold must qualify its entire round and remaining delivery scope.
    finding_index = next(
        (
            index
            for index in range(len(events) - 1, 1, -1)
            if (events[index].role, events[index].action, events[index].result_kind)
            == ("reviewer", "review-implementation", "findings")
        ),
        None,
    )
    if finding_index is None:
        return None
    finding = events[finding_index]
    if not finding.valid or finding.revision is None or finding.default_branch_revision is None:
        return None
    delivered_index = _review_implementation_ready_index(events[:finding_index])
    if delivered_index is None:
        return None
    delivered = events[delivered_index]
    if delivered.revision != finding.revision:
        return None
    review = next(
        (
            event
            for event in reversed(events[:delivered_index])
            if (event.role, event.action, event.result_kind)
            == ("reviewer", "review-openspec", "pass")
        ),
        None,
    )
    if (
        review is None
        or not review.valid
        or review.revision is None
        or not openspec_review_revision_applies(
            repository,
            token,
            change=frontier.change,
            reviewed_revision=review.revision,
            head_revision=revision,
        )
    ):
        return None
    decisions = _application_decisions(comments)
    owners = _frontier_application_decisions(decisions, replace(frontier, event=delivered))
    if len(owners) != 1:
        return None
    document = json.loads(owners[0].raw_worker_result)
    evidence = (
        document.get("_native_implementation_delivery") if isinstance(document, dict) else None
    )
    if not isinstance(evidence, Mapping):
        return None
    latest_delivery = evidence
    pr_number = _positive_int(evidence.get("pr_number"))
    delivery_branch = evidence.get("branch")
    if not isinstance(delivery_branch, str) or (branch is not None and branch != delivery_branch):
        return None
    branch = delivery_branch
    if pr_number is None:
        return None
    history = _qualified_review_delivery_history(
        repository,
        token,
        source=source,
        frontier=frontier,
        review=review,
        events=events,
        comments=comments,
        slices=slices,
        branch=branch,
        pr_number=pr_number,
        revision=revision,
        current_revision=current_revision,
        read=read,
        allow_open_progress=allow_open_progress,
    )
    if history is None:
        return None
    original_evidence, latest_delivery, finding_binding, remaining_indices = history
    if not remaining_indices or not finding_binding:
        return None
    if allow_open_progress:
        path = f"openspec/changes/{frontier.change}/tasks.md"
        at_finding = _content_text_at(repository, token, path=path, revision=finding.revision)
        current = _content_text_at(repository, token, path=path, revision=revision)
        if at_finding != current:
            delta = _task_marker_delta(at_finding, current)
            scope = {task_id for task_id, _ in slices[remaining_indices[0]]}
            if delta is None or not set(delta.checked + delta.cleared).issubset(scope):
                return None
    correction_kind = "more-implementation-required" if len(remaining_indices) > 1 else "ready"
    evidence = original_evidence[remaining_indices[0]]
    if evidence is None:
        return None
    marker_id = _positive_int(evidence.get("marker_request_comment_id"))
    markers = [item for item in decisions if item.request_comment_id == marker_id]
    if len(markers) != 1:
        return None
    marker = markers[0]
    physical = _qualified_physical_original_accepted_effects(
        record=marker, source=source, repository=repository, token=token, read=read
    )
    if physical is None or not _implementation_development_save(physical):
        return None
    payload = json.loads(physical.effects[0].payload_json)
    request = find_materialization_payload(payload, source)
    if request is None:
        return None
    return (
        review,
        marker,
        request,
        payload,
        evidence,
        latest_delivery,
        correction_kind,
        finding_binding,
    )


def _current_review_tree_receipt(
    review: FormalLifecycleEvent,
    comments: tuple[Mapping[str, object], ...],
    *,
    allow_legacy_without_projection: bool = False,
) -> tuple[bool, str | None]:
    """Return whether an existing receipt may supply optional exact-tree evidence."""
    receipts = [row for row in comments if row.get("id") == review.comment_id]
    if not receipts or (
        allow_legacy_without_projection
        and not any(
            isinstance(body := row.get("body"), str) and "Integration-Tree:" in body
            for row in receipts
        )
    ):
        return True, None
    if len(receipts) != 1:
        return False, None
    receipt = receipts[0]
    body = receipt.get("body")
    if (
        not review.valid
        or not is_github_actions_comment(receipt)
        or _quality_time(receipt.get("created_at")) is None
        or receipt.get("updated_at") != receipt.get("created_at")
        or not isinstance(body, str)
    ):
        return False, None
    tree = reviewed_integration_tree(body, formal_receipt=True)
    return tree is not None or "Integration-Tree:" not in body, tree


def _current_semantic_projection(
    repository: str,
    token: str,
    *,
    head: str,
    default: str,
    read: GitHubReader,
    preserve_delivery_inputs: bool = False,
) -> NativeMarkerNormalization:
    """Use the complete live tree, including an already integrated default ancestor."""

    def leaves(entries: Mapping[str, Mapping[str, object]]) -> dict[str, tuple[str, str, str]]:
        # Snapshot validates mode/type/SHA strings and exact completeness.
        return {
            path: cast(tuple[str, str, str], _tree_entry_identity(entry))
            for path, entry in entries.items()
            if entry.get("type") != "tree"
        }

    if (
        _authorization_ancestry(
            repository, token, authorization_revision=default, current_revision=head, read=read
        )
        is not None
    ):
        commit, _ = _proof_commit(repository, token, head)
        tree, head_entries = _revision_tree_snapshot(repository, token, head, exact_commit=commit)
        entries: Mapping[str, tuple[str, str, str]] = leaves(head_entries)
        generated: Mapping[str, bytes] = {}
        deployed: Mapping[str, tuple[str, str, str]] = (
            leaves(_revision_tree_snapshot(repository, token, default)[1])
            if preserve_delivery_inputs
            else {}
        )
    else:
        _, projected = native_openspec_integration(repository, token, head=head, default=default)
        tree, entries, generated, deployed = (
            projected.tree,
            projected.normalized,
            projected.generated,
            projected.default if preserve_delivery_inputs else {},
        )

    if preserve_delivery_inputs and any(
        entries.get(path) != deployed.get(path)
        for path in entries.keys() | deployed.keys()
        if path in _PROTECTED_AUTHORITY_PATHS
        or path == "openspec/config.yaml"
        or path.startswith(("agents/", ".github/workflows/"))
    ):
        raise ValueError("current delivery changes protected inputs")
    return NativeMarkerNormalization(head, default, tree, entries, generated)


def _same_projected_review_scope(
    repository: str,
    token: str,
    *,
    change: str,
    head: str,
    reviewed_default: str,
    reviewed_tree: str,
    current: NativeMarkerNormalization,
    reviewed_head: str | None = None,
) -> bool:
    if current.carrier_revision != head:
        return False
    prior_head = reviewed_head or head
    if reviewed_default == current.default_revision and prior_head == head:
        return reviewed_tree == current.tree
    _, reviewed = native_openspec_integration(
        repository, token, head=prior_head, default=reviewed_default
    )
    if reviewed.tree != reviewed_tree:
        return False

    def governed(
        entries: Mapping[str, tuple[str, str, str]],
    ) -> dict[str, tuple[str, str, str]]:
        return {
            path: value
            for path, value in entries.items()
            if path in _PROTECTED_AUTHORITY_PATHS
            or path == "openspec/config.yaml"
            or path.startswith(
                ("agents/", ".github/workflows/", "openspec/specs/", f"openspec/changes/{change}/")
            )
        }

    before, after = governed(reviewed.normalized), governed(current.entries)
    if prior_head != head:
        task_path = f"openspec/changes/{change}/tasks.md"
        old_task, new_task = before.get(task_path), after.get(task_path)
        if old_task != new_task and (
            old_task
            == (
                "100644",
                "blob",
                _content_sha_at(repository, token, path=task_path, revision=prior_head),
            )
            and new_task
            == ("100644", "blob", _content_sha_at(repository, token, path=task_path, revision=head))
            and _task_marker_update_is_checkbox_only(
                _content_text_at(repository, token, path=task_path, revision=prior_head),
                _content_text_at(repository, token, path=task_path, revision=head),
            )
        ):
            before.pop(task_path)
            after.pop(task_path)
    return before == after


def _normalized_marker_review_context(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    review: FormalLifecycleEvent,
    scope: tuple[str, ...],
    normalization: NativeMarkerNormalization,
    default_branch: str,
    comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
    allow_marker_recovery: bool = False,
    fresh_marker_correction: bool = False,
) -> bool:
    """Observe exact prior scope and deployed canonical default, not release approval."""
    revision, historical = review.revision, review.default_branch_revision
    head, default = normalization.carrier_revision, normalization.default_revision
    if revision is None or historical is None:
        return False

    if fresh_marker_correction:
        eligible, tree = _current_review_tree_receipt(review, comments)
        if not eligible:
            return False
        if tree is not None:
            return _same_projected_review_scope(
                repository,
                token,
                change=frontier.change,
                head=revision,
                reviewed_default=historical,
                reviewed_tree=tree,
                current=normalization,
            )
    if historical == default:
        _, head_commit_entries = _revision_tree_snapshot(repository, token, head)
        head_governed = {
            path: _tree_entry_identity(entry)
            for path, entry in head_commit_entries.items()
            if entry.get("type") != "tree" and path.startswith("openspec/")
        }
        normalized_governed = {
            path: identity
            for path, identity in normalization.entries.items()
            if path.startswith("openspec/")
        }
        return head_governed == normalized_governed and openspec_review_revision_applies(
            repository,
            token,
            change=frontier.change,
            reviewed_revision=revision,
            head_revision=head,
        )

    decisions = _application_decisions(comments)
    owner = _frontier_application_decisions(decisions, replace(frontier, event=review))
    if len(owner) != 1:
        return False
    record = owner[0]
    if (
        (record.role, record.action, record.result_kind, record.disposition)
        != ("reviewer", "review-openspec", "pass", "ACCEPTED")
        or sum(item.request_comment_id == record.request_comment_id for item in decisions) != 1
        or record.authorization_revision != historical
        or _accepted_decision_sha256(record, comments) is None
        or review.application_correlation
        != (
            f"application:{record.request_comment_id}:{source.issue_number}:"
            f"{record.change}:{record.role}:{record.action}:pass:{historical}"
        )
    ):
        return False
    reviewer = WorkerRequest(source.issue_number, "reviewer", "review-openspec")
    original = _qualified_physical_original_accepted_effects(
        record=record, source=reviewer, repository=repository, token=token, read=read
    )
    if (
        original is None
        or original.effects
        or original.typed_result is None
        or original.typed_result.result.evidence_ref
        != f"https://github.com/{repository}/commit/{revision}"
    ):
        return False

    formal = [row for row in comments if row.get("id") == review.comment_id]
    accepted = [
        row
        for row in comments
        if is_github_actions_comment(row) and parse_application_decision(row.get("body")) == record
    ]
    ingress = read(repository, token, f"issues/comments/{record.request_comment_id}")
    formal_at = _quality_time(_comment_time(formal[0])) if len(formal) == 1 else None
    accepted_at = _quality_time(_comment_time(accepted[0])) if len(accepted) == 1 else None
    ingress_at = _quality_time(_comment_time(ingress)) if isinstance(ingress, Mapping) else None
    if (
        formal_at is None
        or accepted_at is None
        or ingress_at is None
        or not ingress_at < accepted_at < formal_at
        or any(row.get("updated_at") != row.get("created_at") for row in (formal[0], accepted[0]))
        or not _renewal_native_application(
            repository,
            token,
            record=record,
            default_branch=default_branch,
            formal_at=formal_at,
            ingress_at=ingress_at,
            accepted_at=accepted_at,
            validation_revision=None,
            read=read,
            runs=_application_runs(
                repository, token, record.request_comment_id, read=read, require_count=True
            ),
        )
    ):
        return False
    ref = read(repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}")
    referent = ref.get("object") if isinstance(ref, Mapping) else None
    if (
        not isinstance(ref, Mapping)
        or ref.get("ref") != f"refs/heads/{default_branch}"
        or not isinstance(referent, Mapping)
        or referent.get("type") != "commit"
        or referent.get("sha") != default
    ):
        return False

    _proof_ancestry(repository, token, historical, default)
    bodies_by_blob: dict[str, bytes] = dict(normalization.generated_blobs)
    snapshots_by_revision: dict[str, MarkerContextTree] = {}

    def snapshot(
        sha: str, *, projected: NativeMarkerNormalization | None = None
    ) -> MarkerContextTree:
        cached = snapshots_by_revision.get(sha)
        if cached is not None:
            return cached
        if projected is None:
            commit, _ = _proof_commit(repository, token, sha)
            tree, entries = _revision_tree_snapshot(repository, token, sha, exact_commit=commit)
            leaves = {
                name: (cast(str, entry["mode"]), cast(str, entry["type"]), cast(str, entry["sha"]))
                for name, entry in entries.items()
                if entry.get("type") != "tree"
            }
        else:
            tree, leaves = projected.tree, dict(projected.entries)
        prefix = f"openspec/changes/{frontier.change}/"
        bodies = {}
        for path, (_, kind, oid) in leaves.items():
            if not (
                path.startswith("openspec/specs/")
                and path.endswith("/spec.md")
                or path == prefix + "tasks.md"
                or path.startswith(prefix + "specs/")
                and path.endswith("/spec.md")
            ):
                continue
            if kind != "blob":
                raise ValueError("marker semantic body is not an exact blob")
            if oid not in bodies_by_blob:
                row = read(repository, token, f"git/blobs/{oid}")
                content = row.get("content") if isinstance(row, Mapping) else None
                if (
                    not isinstance(row, Mapping)
                    or row.get("sha") != oid
                    or row.get("encoding") != "base64"
                    or not isinstance(content, str)
                ):
                    raise ValueError("marker semantic body has no complete observation")
                bodies_by_blob[oid] = base64.b64decode("".join(content.split()), validate=True)
            bodies[path] = bodies_by_blob[oid]
        result = MarkerContextTree(sha, tree, leaves, bodies)
        snapshots_by_revision[sha] = result
        return result

    return marker_default_context_applies(
        change=frontier.change,
        approved_scope=scope,
        historical_default=snapshot(historical),
        actual_default=snapshot(default),
        reviewed=snapshot(revision),
        head=snapshot(head),
        normalized=snapshot(normalization.tree, projected=normalization),
        historical_default_is_ancestor=True,
        allow_marker_recovery=allow_marker_recovery,
        fresh_marker_correction=fresh_marker_correction,
    )


def observe_fresh_marker_ordinary_quality(
    repository: str,
    token: str,
    *,
    request: MaterializationRequest,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
    expected_workflow_blob: str | None = None,
    log_read: Callable[[str, str, int], str] = _github_job_log,
) -> NativeQualityObservation:
    """Observe exact ordinary H verdict without borrowing historical ACCEPT authority.

    This proof concerns the live PR and ordinary GitHub Quality producers only.
    In particular, it does not authorize a marker, resolve an older effect, or
    discharge a separate current Quality obligation with a conflicting verdict.
    """

    def live_pr() -> Mapping[str, object] | None:
        pr = read(repository, token, f"pulls/{request.pr_number}")
        if not isinstance(pr, Mapping):
            return None
        identity = carrier_pr_identity(pr)
        base = identity["base"]
        if (
            identity["number"] != request.pr_number
            or identity["state"] != "open"
            or identity["merged"] is not False
            or identity["head"]
            != {"repo": repository, "ref": request.branch, "sha": request.base_sha}
            or not isinstance(base, Mapping)
            or base.get("repo") != repository
            or base.get("ref") != default_branch
            or not isinstance(reported_base := base.get("sha"), str)
            or _SHA.fullmatch(reported_base) is None
        ):
            return None
        for branch, revision in (
            (request.branch, request.base_sha),
            (default_branch, current_revision),
        ):
            ref = read(repository, token, f"git/ref/heads/{quote(branch, safe='/')}")
            obj = ref.get("object") if isinstance(ref, Mapping) else None
            if not isinstance(obj, Mapping) or obj.get("sha") != revision:
                return None
        return identity

    if (
        request.pr_number is None
        or request.branch == default_branch
        or _SHA.fullmatch(request.base_sha) is None
        or _SHA.fullmatch(current_revision) is None
    ):
        return NativeQualityObservation("INDETERMINATE", diagnostic="fresh-marker-quality-input")
    try:
        repo = read(repository, token, "")
        if (
            not isinstance(repo, Mapping)
            or repo.get("full_name") != repository
            or repo.get("default_branch") != default_branch
        ):
            return NativeQualityObservation(
                "INDETERMINATE", diagnostic="fresh-marker-quality-repository"
            )
        initial = live_pr()
        if initial is None:
            return NativeQualityObservation(
                "INDETERMINATE", diagnostic="fresh-marker-quality-initial-head"
            )
        blob = _quality_workflow_blob(repository, token, current_revision, read=read)
        if (
            blob is None
            or (expected_workflow_blob is not None and blob != expected_workflow_blob)
            or _quality_workflow_blob(repository, token, request.base_sha, read=read) != blob
        ):
            return NativeQualityObservation(
                "INDETERMINATE", diagnostic="fresh-marker-quality-workflow"
            )
        attempts = read_native_quality_history(
            repository,
            token,
            request.base_sha,
            branch=request.branch,
            workflow_blob=blob,
            read=read,
            log_read=log_read,
        )
        # The ordinary history reader already brackets its exact attempt reads
        # with complete inventories. Here bracket that history with PR/ref truth.
        if live_pr() != initial:
            return NativeQualityObservation(
                "INDETERMINATE", diagnostic="fresh-marker-quality-head-changed"
            )
        return NativeQualityObservation(reduce_native_quality_attempts(attempts), attempts)
    except (OSError, RuntimeError, ValueError, TypeError):
        return NativeQualityObservation("INDETERMINATE", diagnostic="fresh-marker-quality-read")


def _observe_cited_ordinary_quality_attempt(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    workflow_blob: str,
    run_id: int,
    run_attempt: int,
    native_run: Mapping[str, object],
    read: GitHubReader,
    observe_terminal_job: Callable[[NativeQualityJobTiming], None],
) -> NativeQualityAttempt | None:
    event = native_run.get("event")
    if not isinstance(event, str) or event not in ("push", "pull_request"):
        return None
    endpoint = f"actions/runs/{run_id}/attempts/{run_attempt}"

    def exact_read(repo: str, credential: str, path: str) -> object:
        if (repo, credential, path) == (repository, token, endpoint):
            return native_run
        return read(repo, credential, path)

    return read_native_quality_attempt(
        repository,
        token,
        revision=revision,
        branch=branch,
        workflow_blob=workflow_blob,
        run_id=run_id,
        run_attempt=run_attempt,
        event=event,
        read=exact_read,
        log_read=_github_job_log,
        observe_terminal_job=observe_terminal_job,
    )


def _ordinary_delivery_quality(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    pr_number: int,
    issue_number: int,
    change: str,
    authorization_revision: str,
    default_branch: str,
    read: GitHubReader,
    citation: Mapping[str, object] | None = None,
    before: datetime | None = None,
) -> dict[str, object] | None:
    """Bind the existing ordinary native proof to a publication, not its saver."""
    workflow = _quality_workflow_blob(repository, token, authorization_revision, read=read)
    if workflow is None:
        return None
    if before is None:
        observation = observe_fresh_marker_ordinary_quality(
            repository,
            token,
            request=MaterializationRequest(
                issue_number, change, change, branch, revision, "", (), pr_number
            ),
            current_revision=authorization_revision,
            default_branch=default_branch,
            expected_workflow_blob=workflow,
            read=read,
            log_read=_github_job_log,
        )
        if observation.outcome != "PASS":
            return None
        attempts = observation.attempts
    else:
        if (
            _quality_workflow_blob(repository, token, revision, read=read) != workflow
            or citation is None
        ):
            return None
        references = citation.get("attempts")
        if not isinstance(references, list) or not references:
            return None
        observed: list[NativeQualityAttempt] = []
        seen: set[tuple[int, int]] = set()
        for reference in references:
            if not isinstance(reference, Mapping):
                return None
            run = _positive_int(reference.get("run_id"))
            number = _positive_int(reference.get("run_attempt"))
            if run is None or number is None or (run, number) in seen:
                return None
            seen.add((run, number))
            route = f"actions/runs/{run}/attempts/{number}"
            attempt_row = read(repository, token, route)
            if not isinstance(attempt_row, Mapping):
                return None
            start = _quality_attempt_started_at(attempt_row, number)
            end = _quality_time(attempt_row.get("updated_at"))
            if start is None or end is None or not start <= end < before:
                return None
            timings: list[NativeQualityJobTiming] = []
            attempt = _observe_cited_ordinary_quality_attempt(
                repository,
                token,
                revision=revision,
                branch=branch,
                workflow_blob=workflow,
                run_id=run,
                run_attempt=number,
                native_run=attempt_row,
                read=read,
                observe_terminal_job=timings.append,
            )
            if attempt is None or len(timings) != 1:
                return None
            job_start = _quality_time(timings[0].started_at)
            job_end = _quality_time(timings[0].completed_at)
            if job_start is None or job_end is None or not start <= job_start <= job_end <= end:
                return None
            observed.append(attempt)
        attempts = tuple(observed)
    passed = [
        asdict(row)
        for row in attempts or ()
        if row.outcome == "PASS"
        and row.checkout_revision == revision
        and row.source_comment_id is None
        and row.job_id is not None
    ]
    if not passed:
        return None
    result: dict[str, object] = {
        "revision": revision,
        "branch": branch,
        "authorization_revision": authorization_revision,
        "workflow_blob": workflow,
        "attempts": passed,
    }
    if citation is not None:
        wanted = citation.get("attempts")
        if (
            dict(citation) != {**result, "attempts": wanted}
            or not isinstance(wanted, list)
            or not wanted
            or any(row not in passed for row in wanted)
        ):
            return None
        result["attempts"] = wanted
    return result


@dataclass(frozen=True)
class FreshMarkerAdmission:
    """Invocation-local proof for an independently authorized task marker."""

    repository: str
    source: WorkerRequest
    request_comment_id: int
    request_body_sha256: str
    dispatch: DevelopmentDispatchSource
    materialization: MaterializationProof
    quality: NativeQualityObservation | None
    delta: _TaskMarkerDelta | None = None
    predecessor: dict[str, object] | None = None


def _read_marker_delta(
    repository: str, token: str, request: MaterializationRequest
) -> _TaskMarkerDelta | None:
    """Read the immutable preimage and desired task blob, not a worker's direction claim."""
    (file,) = request.files
    if file.expected_sha is None:
        return None
    old = _read_exact_ingress_blob(repository, token, file.expected_sha)
    desired = _read_exact_ingress_blob(repository, token, file.blob_sha)
    _verify_git_blob_identity(file.expected_sha, old)
    _verify_git_blob_identity(file.blob_sha, desired)
    return _task_marker_delta(old.decode("utf-8"), desired.decode("utf-8"))


def qualify_fresh_marker_admission(
    repository: str,
    token: str,
    *,
    request: MaterializationRequest,
    source: WorkerRequest,
    request_comment_id: int,
    application_request_body: str,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
    log_read: Callable[[str, str, int], str] = _github_job_log,
    observe_current_git: Callable[[MaterializationProof], None] | None = None,
    observe_bounded_quality: Callable[[], None] | None = None,
) -> FreshMarkerAdmission | None:
    """Read one marker and its current scope; never settle old history.

    A consumer still has to attribute a new ACCEPT and exact Carrier/Quality
    obligations to this invocation. This proof neither changes the ref nor
    converts an unknown previous decision into a terminal one.
    """
    if (
        (source.role, source.action) != ("executor", "implement-change")
        or _positive_int(request_comment_id) is None
        or request.issue_number != source.issue_number
        or request.change != request.expected_change
        or request.pr_number is None
        or len(request.files) != 1
        or (file := request.files[0]).path != f"openspec/changes/{request.change}/tasks.md"
        or file.expected_sha is None
        or file.expected_sha == file.blob_sha
    ):
        return None

    endpoint = f"issues/comments/{request_comment_id}"

    def matching_ingress() -> Mapping[object, object] | None:
        observed = read(repository, token, endpoint)
        if (
            not isinstance(observed, Mapping)
            or observed.get("id") != request_comment_id
            or observed.get("body") != application_request_body
        ):
            return None
        return observed

    try:
        ingress = matching_ingress()
        if ingress is None:
            return None
        if not application_request_body.startswith("WORKER_RESULT\n"):
            wire = parse_application_request(application_request_body)
            if wire is None or wire.authorization_revision != current_revision:
                return None
        batch = _development_phase_a_batch(ingress, source, request.change)
        if not _implementation_development_save(batch) or _implementation_development_save(
            batch, include_task_markers=False
        ):
            return None
        payload = json.loads(batch.effects[0].payload_json)
        if find_materialization_payload(payload, source) != request:
            return None

        # Use the same exact comment for body and receipt binding; a fresh
        # readback below checks that it did not change during observation.
        def read_receipt(repo: str, credential: str, path: str) -> object:
            if path == endpoint:
                return ingress
            return read(repo, credential, path)

        receipt = qualify_development_dispatch_source(
            repository,
            token,
            source=source,
            request_comment_id=request_comment_id,
            current_revision=current_revision,
            default_branch=default_branch,
            read=read_receipt,
        )
        if receipt is None:
            return None
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=current_revision,
            physical_marker_save=True,
        )
        if observe_current_git is not None:
            observe_current_git(proof)
        normalization = proof.marker_normalization
        if normalization is None:
            canonical = _canonical_sections(
                _content_text_at(
                    repository, token, path=_MARKER_SPEC_PATH, revision=current_revision
                ).encode()
            )
            if canonical is None:
                return None
        if (
            proof.disposition != "INCOMPLETE"
            or proof.application_request != request
            or proof.carrier_plan is not None
        ):
            return None
        delta = _read_marker_delta(repository, token, request)
        if delta is None or not _qualify_marker_save_scope(
            repository,
            token,
            request=request,
            source=source,
            current_revision=current_revision,
            default_branch=default_branch,
            scope_renewal=None,
            read=read,
            marker_normalization=normalization,
            fresh_marker_correction=True,
            delta=delta,
        ):
            return None
        quality = None
        predecessor = None
        if delta.checked:
            quality = observe_fresh_marker_ordinary_quality(
                repository,
                token,
                request=request,
                current_revision=current_revision,
                default_branch=default_branch,
                read=read,
                log_read=log_read,
            )
            if quality.outcome == "NO_VERDICT":
                # No push/PR verdict does not mean no exact current PASS.
                # Use the bounded existing current-marker owner only, never
                # the generic historical fallback for this admission.
                issue_url = ingress.get("issue_url")
                prefix = github_repository_api_url(repository, "issues/")
                if not isinstance(issue_url, str) or not issue_url.startswith(prefix):
                    return None
                shard = _positive_int_string(issue_url.removeprefix(prefix))
                if shard is None:
                    return None

                def observe_requested_head(revision: str, branch: str) -> None:
                    if observe_bounded_quality is not None and (revision, branch) == (
                        request.base_sha,
                        request.branch,
                    ):
                        observe_bounded_quality()

                qualified = qualify_application_completion(
                    repository,
                    token,
                    source=source,
                    current_revision=current_revision,
                    read=read,
                    current_dispatch_request_comment_id=receipt.dispatch_request_comment_id,
                    current_dispatch_issue_number=shard,
                    phase_a_request_comment_id=request_comment_id,
                    _require_current_marker=True,
                    _observe_current_marker=observe_requested_head,
                )
                obligation = qualified.settled_quality_obligation
                quality = qualified.quality_observation
                if (
                    obligation is None
                    or (obligation.revision, obligation.carrier_revision)
                    != (request.base_sha, request.base_sha)
                    or (obligation.branch, obligation.default_branch)
                    != (request.branch, default_branch)
                    or qualified.fresh_marker_source is None
                    or quality is None
                    or quality.outcome != "PASS"
                    or not any(
                        row.outcome == "PASS"
                        and row.checkout_revision == request.base_sha
                        and row.source_comment_id is not None
                        and row.job_id is not None
                        for row in quality.attempts or ()
                    )
                    or (
                        predecessor := development_predecessor_evidence(qualified, current_revision)
                    )
                    is None
                ):
                    return None
            elif quality.outcome != "PASS" or not any(
                row.outcome == "PASS"
                and row.checkout_revision == request.base_sha
                and row.source_comment_id is None
                and row.job_id is not None
                for row in quality.attempts or ()
            ):
                return None
        if matching_ingress() != ingress:
            return None
        current_issue = read(repository, token, f"issues/{source.issue_number}")
        current = (
            normalize_github_issue(current_issue) if isinstance(current_issue, Mapping) else None
        )
        if (
            current is None
            or not current.authoritative
            or current.issue_number != request.issue_number
            or current.change != request.change
            or current.state != "open"
            or current.routing != (source.role, source.action)
        ):
            return None
        return FreshMarkerAdmission(
            repository,
            source,
            request_comment_id,
            hashlib.sha256(application_request_body.encode()).hexdigest(),
            receipt,
            proof,
            quality,
            delta,
            predecessor,
        )
    except (OSError, RuntimeError, ValueError, TypeError):
        return None


def qualify_initial_marker_save(
    repository: str,
    token: str,
    *,
    request: MaterializationRequest,
    source: WorkerRequest,
    request_comment_id: int,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
    marker_normalization: NativeMarkerNormalization | None = None,
) -> bool:
    """Qualify the first undelivered scope without a checkpoint publication."""
    if (
        request.pr_number is None
        or len(request.files) != 1
        or request.files[0].path != f"openspec/changes/{request.change}/tasks.md"
        or request.files[0].expected_sha is None
        or request.files[0].expected_sha == request.files[0].blob_sha
    ):
        return False
    try:
        receipt = qualify_development_dispatch_source(
            repository,
            token,
            source=source,
            request_comment_id=request_comment_id,
            current_revision=current_revision,
            default_branch=default_branch,
            read=read,
        )
        ingress = read(repository, token, f"issues/comments/{request_comment_id}")
        prefix = github_repository_api_url(repository, "issues/")
        url = ingress.get("issue_url") if isinstance(ingress, Mapping) else None
        if receipt is None or not isinstance(url, str) or not url.startswith(prefix):
            return False
        shard = _positive_int_string(url.removeprefix(prefix))
        if shard is None:
            return False
        completion = qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=current_revision,
            read=read,
            current_dispatch_request_comment_id=receipt.dispatch_request_comment_id,
            current_dispatch_issue_number=shard,
            phase_a_request_comment_id=request_comment_id,
        )
        obligation = completion.settled_quality_obligation
        if (
            obligation is None
            or obligation.revision != request.base_sha
            or obligation.carrier_revision != request.base_sha
            or obligation.branch != request.branch
            or obligation.default_branch != default_branch
            or completion.quality_observation is None
            or completion.quality_observation.outcome != "PASS"
            or development_predecessor_evidence(completion, current_revision) is None
        ):
            return False
        return _qualify_marker_save_scope(
            repository,
            token,
            request=request,
            source=source,
            current_revision=current_revision,
            default_branch=default_branch,
            scope_renewal=completion.scope_renewal,
            read=read,
            marker_normalization=marker_normalization,
        )
    except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError):
        return False


def _qualify_marker_save_scope(
    repository: str,
    token: str,
    *,
    request: MaterializationRequest,
    source: WorkerRequest,
    current_revision: str,
    default_branch: str,
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None,
    read: GitHubReader,
    marker_normalization: NativeMarkerNormalization | None,
    allow_marker_recovery: bool = False,
    fresh_marker_correction: bool = False,
    delta: _TaskMarkerDelta | None = None,
) -> bool:
    if request.pr_number is None or (fresh_marker_correction and allow_marker_recovery):
        return False
    carrier = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=request.change,
        pr_number=request.pr_number,
        current_revision=current_revision,
        read=read,
    )
    if (
        carrier.disposition
        not in (
            ("QUALIFIED",)
            if marker_normalization is None
            else ("QUALIFIED", "RECONCILIATION_REQUIRED")
        )
        or carrier.branch != request.branch
        or carrier.head_sha != request.base_sha
    ):
        return False
    issue = read(repository, token, f"issues/{source.issue_number}")
    if not isinstance(issue, Mapping):
        return False
    comments = _paged_list(repository, token, f"issues/{source.issue_number}/comments", read=read)
    lifecycle = _paged_list(repository, token, f"issues/{source.issue_number}/timeline", read=read)
    frontier, qualified = _derive_frontier(
        repository=repository,
        token=token,
        source=source,
        current_issue=issue,
        issue_comments=comments,
        lifecycle_events=lifecycle,
        current_revision=current_revision,
        read=read,
    )
    if not qualified or frontier is None or frontier.change != request.change:
        return False
    normalization = marker_normalization
    semantic_context: Callable[[FormalLifecycleEvent, tuple[str, ...]], bool] | None = None
    if normalization is not None:
        if (normalization.carrier_revision, normalization.default_revision) != (
            request.base_sha,
            current_revision,
        ):
            return False

        def context(review: FormalLifecycleEvent, scope: tuple[str, ...]) -> bool:
            return _normalized_marker_review_context(
                repository,
                token,
                source=source,
                frontier=frontier,
                review=review,
                scope=scope,
                normalization=normalization,
                default_branch=default_branch,
                comments=comments,
                read=read,
                allow_marker_recovery=allow_marker_recovery,
                fresh_marker_correction=fresh_marker_correction,
            )

        semantic_context = context
    elif fresh_marker_correction:

        def direct_context(review: FormalLifecycleEvent, _scope: tuple[str, ...]) -> bool:
            return (
                review.revision is not None
                and review.default_branch_revision is not None
                and openspec_review_revision_applies(
                    repository,
                    token,
                    change=request.change,
                    reviewed_revision=review.revision,
                    head_revision=request.base_sha,
                )
                and _marker_governed_path_scope(
                    repository,
                    token,
                    before=review.default_branch_revision,
                    after=current_revision,
                    task_path=None,
                    allow_additive_marker=False,
                    fresh_marker_correction=True,
                )
                is not None
            )

        semantic_context = direct_context
    file = request.files[0]
    content = _content_text_at(repository, token, path=file.path, revision=request.base_sha)
    slices = _task_slices(content)
    if slices is None:
        return False
    scoped = _ordinary_implementation_scope(
        repository,
        token,
        source=source,
        frontier=frontier,
        comments=comments,
        lifecycle=lifecycle,
        slices=slices,
        branch=request.branch,
        pr_number=request.pr_number,
        revision=request.base_sha,
        current_revision=current_revision,
        read=read,
        scope_renewal=scope_renewal,
        semantic_context=semantic_context,
    )
    correcting = scoped is None
    if scoped is None:
        # An independently authorized implementation-review correction owns
        # only the next affected group, never arbitrary historical tasks.
        if not fresh_marker_correction or delta is None:
            return False
        reviewed = _reviewed_correction_marker(
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=slices,
            branch=request.branch,
            revision=request.base_sha,
            current_revision=current_revision,
            read=read,
            allow_open_progress=True,
        )
        if reviewed is None or reviewed[2].pr_number != request.pr_number:
            return False
        review, _, _, _, prior_scope, _, _, _ = reviewed
        scope = prior_scope.get("scope_task_ids")
        if not isinstance(scope, list) or not all(isinstance(item, str) for item in scope):
            return False
        indices = _reviewed_task_group_indices(slices, tuple(scope))
        if indices is None or len(indices) != 1:
            return False
        if semantic_context is None or not semantic_context(review, tuple(scope)):
            return False
        index = next(iter(indices))
    else:
        _, index = scoped
    scope_ids = tuple(task_id for task_id, _ in slices[index])
    if (
        not correcting
        and (delta is None or delta.checked)
        and any(checked for group in slices[index + 1 :] for _, checked in group)
    ):
        return False
    if delta is not None and delta.cleared:
        if not fresh_marker_correction or not set(delta.checked + delta.cleared).issubset(
            scope_ids
        ):
            return False
        if not delta.checked:
            return True
        # Exactly the positive delta a normal first-incomplete-slice mark
        # could make. The clear keeps the resulting slice open.
        pending = tuple(task_id for task_id, checked in slices[index] if not checked)
        first_incomplete = next(
            (number for number, group in enumerate(slices) if not all(done for _, done in group)),
            None,
        )
        if first_incomplete != index or delta.checked != pending:
            return False
    else:
        if not task_checkpoint_is_exact(
            repository,
            token,
            expected_change=request.change,
            base_sha=request.base_sha,
            file=file,
            completed_task_ids=scope_ids,
        ):
            return False
    return bool(
        _native_strict_marker_evidence(
            repository,
            token,
            revision=request.base_sha,
            branch=request.branch,
            current_revision=current_revision,
            read=read,
        )
    )


def _observe_same_head_correction_quality(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    comments: tuple[Mapping[str, object], ...],
    historical_delivery: Mapping[str, object],
    marker: MaterializationRequest,
    revision: str,
    current_revision: str,
    default_branch: str,
    receipt: DevelopmentDispatchSource,
    read: GitHubReader,
) -> ApplicationCompletion | None:
    """Reobserve the original physical witness, not a new current-occurrence write."""
    finding = frontier.event
    if not isinstance(finding, FormalLifecycleEvent):
        return None
    coordination = finding.revision == finding.default_branch_revision and (
        _scope_non_delivery_recurrence(finding)
        or (finding.role, finding.action, finding.result_kind)
        == ("lead", "resolve-question", "ready")
    )
    if (
        (finding.revision != revision and not coordination)
        or historical_delivery.get("revision") != revision
        or marker.pr_number is None
    ):
        return None
    carrier = qualify_implementation_carrier(
        repository=repository,
        token=token,
        source=source,
        change=frontier.change,
        pr_number=marker.pr_number,
        current_revision=current_revision,
        read=read,
    )
    if (
        carrier.disposition != "QUALIFIED"
        or carrier.branch != marker.branch
        or carrier.head_sha != revision
    ):
        return None
    historical_quality = historical_delivery.get("quality")
    if not isinstance(historical_quality, Mapping):
        return None
    quality_id = _positive_int(historical_quality.get("request_comment_id"))
    records = [
        record
        for record in _application_decisions(comments)
        if record.request_comment_id == quality_id
    ]
    if len(records) != 1:
        return None
    record = records[0]
    digest = _accepted_decision_sha256(record, comments)
    if digest is None or digest != historical_quality.get("accepted_decision_sha256"):
        return None
    observed = _application_job(
        repository,
        token,
        record.request_comment_id,
        read=read,
        record=record,
        accepted_decision_sha256=digest,
        current_revision=current_revision,
        issue_comments=comments,
    )
    obligation = observed.quality_obligation
    if (
        observed.state != "RESUMABLE"
        or obligation is None
        or obligation.revision != revision
        or obligation.carrier_revision != revision
        or obligation.branch != marker.branch
        or obligation.default_branch != default_branch
    ):
        return None
    return _current_development_completion(
        repository,
        token,
        source=source,
        record=record,
        completion=observed,
        current_revision=current_revision,
        dispatch_request_id=receipt.dispatch_request_comment_id,
        phase_a=True,
        accepted_decision_sha256=digest,
        read=read,
    )


def _ordinary_marker_publication_binding(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    frontier: CurrentFrontier,
    record: ApplicationDecisionRecord,
    obligation: NativeQualityObligation,
    result_kind: str,
    comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[Mapping[str, object], ...],
    current_revision: str,
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None,
    read: GitHubReader,
    marker_obligation: NativeQualityObligation | None = None,
    accepted_strict: object = None,
    accepted_strict_before: datetime | None = None,
    fresh_marker_correction: bool = False,
    ordinary_candidate: str | None = None,
) -> dict[str, object] | None:
    """Bind the actual settled marker to the same approved scope for either publication path."""
    revision = ordinary_candidate or obligation.revision
    if obligation.carrier_revision != revision or record.change != frontier.change:
        return None
    original = parse_effect_batch(
        record.raw_worker_result, source, authorized_change=frontier.change
    )
    if not _implementation_development_save(original) or _implementation_development_save(
        original, include_task_markers=False
    ):
        return None
    marker = find_materialization_payload(json.loads(original.effects[0].payload_json), source)
    if marker is None or marker.pr_number is None or marker.branch != obligation.branch:
        return None
    marker_witness = marker_obligation or obligation
    if marker_obligation is not None and (
        marker_witness.carrier_revision != revision
        or marker_witness.branch != marker.branch
        or marker_witness.default_branch != obligation.default_branch
        or marker_witness.marker_effect_revision != marker_witness.revision
    ):
        return None
    path = f"openspec/changes/{frontier.change}/tasks.md"
    marker_effect_revision = marker_witness.marker_effect_revision
    marker_normalized = marker_witness.marker_normalized
    slices = _task_slices(_content_text_at(repository, token, path=path, revision=revision))
    if slices is None:
        return None

    current_projection: NativeMarkerNormalization | None = None
    if ordinary_candidate is not None:
        current_projection = _current_semantic_projection(
            repository,
            token,
            head=revision,
            default=current_revision,
            read=read,
            preserve_delivery_inputs=True,
        )
        if current_projection.entries.get(path) != ("100644", "blob", marker.files[0].blob_sha):
            return None

    def applicable(review: FormalLifecycleEvent, _: tuple[str, ...]) -> bool:
        if review.revision is None or review.default_branch_revision is None:
            return False
        eligible, tree = _current_review_tree_receipt(
            review, comments, allow_legacy_without_projection=not fresh_marker_correction
        )
        if not eligible:
            return False
        if tree is not None:
            if ordinary_candidate is not None:
                rows = [item for item in comments if item.get("id") == review.comment_id]
                if (
                    len(rows) != 1
                    or reviewed_default_revision(str(rows[0].get("body")), formal_receipt=True)
                    != review.default_branch_revision
                ):
                    return False
            exact_checked = marker_witness.marker_projection
            if (
                exact_checked is not None
                and marker_effect_revision == revision
                and review.default_branch_revision == current_revision == exact_checked[0]
                and review.revision in (marker.base_sha, revision)
            ):
                # The original Native Git witness already read and verified
                # the entire normalized V and authored T trees. Their only
                # difference is the exact entitled checkbox overlay.
                return (
                    current_projection is None or current_projection.tree == exact_checked[2]
                ) and (tree == exact_checked[1 if review.revision == marker.base_sha else 2])
            if not _review_change_scope_preserved(
                repository,
                token,
                change=frontier.change,
                original=review.revision,
                renewed=revision,
            ):
                return False
            try:
                projected = current_projection or _current_semantic_projection(
                    repository, token, head=revision, default=current_revision, read=read
                )
                return _same_projected_review_scope(
                    repository,
                    token,
                    change=frontier.change,
                    head=revision,
                    reviewed_head=review.revision,
                    reviewed_default=review.default_branch_revision,
                    reviewed_tree=tree,
                    current=projected,
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                return False
        # If this witness required native normalization through the new
        # marker rule, a review predating it cannot cover that use. A genuinely
        # disjoint marker did not rely on the new rule at all.
        if ordinary_candidate is not None and (
            review.default_branch_revision != current_revision
            or _authorization_ancestry(
                repository,
                token,
                authorization_revision=current_revision,
                current_revision=revision,
                read=read,
            )
            is None
        ):
            return False
        unused_marker_rule = not marker_normalized and not fresh_marker_correction
        return _marker_governed_paths_preserved(
            repository,
            token,
            before=review.default_branch_revision,
            after=current_revision,
            unused_marker_rule=unused_marker_rule,
            fresh_marker_correction=fresh_marker_correction,
        ) and (
            openspec_review_revision_applies(
                repository,
                token,
                change=frontier.change,
                reviewed_revision=review.revision,
                head_revision=revision,
            )
            or _marker_governed_paths_preserved(
                repository,
                token,
                before=review.revision,
                after=revision,
                task_path=path,
                unused_marker_rule=unused_marker_rule,
                fresh_marker_correction=fresh_marker_correction,
            )
        )

    scoped = _ordinary_implementation_scope(
        repository,
        token,
        source=source,
        frontier=frontier,
        comments=comments,
        lifecycle=lifecycle,
        slices=slices,
        branch=marker.branch,
        pr_number=marker.pr_number,
        revision=revision,
        current_revision=current_revision,
        read=read,
        scope_renewal=scope_renewal,
        semantic_context=applicable,
    )
    finding_binding: Mapping[str, object] = {}
    if scoped is None:
        if not fresh_marker_correction:
            return None
        correction = _reviewed_correction_marker(
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=slices,
            branch=marker.branch,
            revision=revision,
            current_revision=current_revision,
            read=read,
        )
        if correction is None or correction[2].pr_number != marker.pr_number:
            return None
        review, _, _, _, original_scope, _, expected_kind, finding_binding = correction
        wanted_scope = original_scope.get("scope_task_ids")
        matching = [group for group in slices if [task_id for task_id, _ in group] == wanted_scope]
        if len(matching) != 1 or not applicable(review, ()):
            return None
        group = matching[0]
    else:
        review, index = scoped
        if any(checked for group in slices[index + 1 :] for _, checked in group):
            return None
        expected_kind = "ready" if index == len(slices) - 1 else "more-implementation-required"
        group = slices[index]
    if not all(checked for _, checked in group) or result_kind != expected_kind:
        return None
    scope = tuple(task_id for task_id, _ in group)
    file = marker.files[0]
    digest = _accepted_decision_sha256(record, comments)
    if (
        digest is None
        or _content_sha_at(repository, token, path=path, revision=revision) != file.blob_sha
        or not task_checkpoint_is_exact(
            repository,
            token,
            expected_change=frontier.change,
            base_sha=marker.base_sha,
            file=file,
            completed_task_ids=scope,
        )
    ):
        return None
    if marker_effect_revision is None:
        # Older correction bindings retain an earlier physical marker
        # witness, distinct from the currently verified carrier/Quality target.
        payload = json.loads(original.effects[0].payload_json)
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=obligation.default_branch,
            accepted_authorization_revision=record.authorization_revision,
            accepted_intent=True,
        )
        if (
            proof.disposition != "COMPLETE"
            or proof.target is None
            or proof.witness is None
            or (proof.target.revision, proof.target.branch) != (revision, marker.branch)
            or proof.witness.desired_blobs != ((path, file.blob_sha),)
        ):
            return None
        marker_effect_revision = proof.witness.revision
    accepted_boundary = None
    if accepted_strict_before is not None or accepted_strict is not None:
        if (
            accepted_strict_before is None
            or not isinstance(accepted_strict, list)
            or not accepted_strict
            or any(
                not isinstance(attempt, list)
                or len(attempt) != 3
                or any(_positive_int(item) is None for item in attempt)
                for attempt in accepted_strict
            )
        ):
            return None
        cited = frozenset((attempt[0], attempt[1], attempt[2]) for attempt in accepted_strict)
        if len(cited) != len(accepted_strict):
            return None
        accepted_boundary = accepted_strict_before, cited
    strict = _native_strict_marker_evidence(
        repository,
        token,
        revision=revision,
        branch=marker.branch,
        current_revision=current_revision,
        read=read,
        accepted_boundary=accepted_boundary,
        verify_pinned_toolchain=ordinary_candidate is not None,
    )
    if not strict or accepted_boundary is not None and not accepted_boundary[1].issubset(strict):
        return None
    strict_binding = (
        [list(attempt) for attempt in strict] if accepted_boundary is None else accepted_strict
    )
    return {
        **finding_binding,
        "scope_task_ids": list(scope),
        "revision": revision,
        "pr_number": marker.pr_number,
        "branch": marker.branch,
        "reviewed_revision": review.revision,
        "review_comment_id": review.comment_id,
        "marker_request_comment_id": record.request_comment_id,
        "marker_accepted_decision_sha256": digest,
        "marker_revision": marker_effect_revision,
        "marker_blob": file.blob_sha,
        "strict": strict_binding,
        "result_kind": result_kind,
    }


def _bind_ordinary_publication(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    marker: ApplicationDecisionRecord,
    marker_gate: NativeQualityObligation,
    frontier: CurrentFrontier,
    comments: tuple[Mapping[str, object], ...],
    all_comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[Mapping[str, object], ...],
    current_revision: str,
    revision: str,
    ordinary_publication: tuple[str, str, DevelopmentDispatchSource] | None,
    retained: ApplicationDecisionRecord | None,
    expected_issue: Mapping[str, object],
    observe_accepted_effect: Callable[
        [ApplicationDecisionRecord, WorkerRequest], ApplicationCompletion
    ],
    already_published: bool,
    read: GitHubReader,
) -> dict[str, object] | None:
    request = _fresh_marker_request(marker)
    if request is None or request.pr_number is None:
        return None
    authorization = current_revision
    boundary = None
    citation: Mapping[str, object] | None = None
    claimed: Mapping[str, object] | None = None
    if retained is None and ordinary_publication is not None:
        _, result_kind, receipt = ordinary_publication
    elif retained is not None:
        data = json.loads(retained.raw_worker_result)
        raw_binding = (
            data.get("_native_implementation_delivery") if isinstance(data, Mapping) else None
        )
        if not isinstance(raw_binding, Mapping):
            return None
        claimed = raw_binding
        value = claimed.get("quality")
        if not isinstance(value, Mapping) or "request_comment_id" in value:
            return None
        citation = value
        basis = _observed_accepted_ingress(repository, token, retained, all_comments, read=read)
        retained_receipt = _development_acceptance_source(
            repository,
            token,
            source=source,
            record=retained,
            default_branch=marker_gate.default_branch,
            read=read,
            bound_to_source_time=True,
        )
        if basis is None or retained_receipt is None:
            return None
        receipt = retained_receipt
        boundary = basis[3]
        authorization = retained.authorization_revision
        result_kind = retained.result_kind
    else:
        return None
    if receipt.authorization_revision != authorization:
        return None
    if not already_published:
        # Only an unresolved ACCEPT capable of writing the live preimage
        # matters to the current publication. The normal accepted-effect
        # reducer, not the presence of an old Manifest, proves settlement.
        for record in _application_decisions(all_comments):
            if (
                record in (marker, retained)
                or record.change != frontier.change
                or record.disposition != "ACCEPTED"
            ):
                continue
            actor = WorkerRequest(record.issue_number, record.role, record.action)
            worker = _application_worker_for_record(record, actor)
            if worker is None:
                continue  # The existing interpreter cannot execute invalid intent.
            for effect in worker.requested_effects:
                if effect.kind != "github-mutation":
                    continue
                other = find_materialization_payload(json.loads(effect.payload_json), actor)
                if other is not None and (other.pr_number, other.branch, other.base_sha) == (
                    request.pr_number,
                    request.branch,
                    revision,
                ):
                    observed = observe_accepted_effect(record, actor)
                    if observed.state not in ("COMPLETE", "ABORTED"):
                        return None
                    break
    # The original readback proves T's attribution and ancestry into H,
    # not who made H or how many authorized corrections led to it. Current
    # Git, reviewed scope, marker bytes and native verification own H.
    binding = _ordinary_marker_publication_binding(
        repository,
        token,
        source=source,
        frontier=frontier,
        record=marker,
        obligation=marker_gate,
        result_kind=result_kind,
        comments=comments,
        lifecycle=lifecycle,
        current_revision=authorization,
        scope_renewal=None,
        ordinary_candidate=revision,
        fresh_marker_correction=True,
        accepted_strict=claimed.get("strict") if claimed is not None else None,
        accepted_strict_before=boundary,
        read=read,
    )
    if binding is None:
        return None
    quality = _ordinary_delivery_quality(
        repository,
        token,
        revision=revision,
        branch=request.branch,
        pr_number=request.pr_number,
        issue_number=source.issue_number,
        change=frontier.change,
        authorization_revision=authorization,
        default_branch=marker_gate.default_branch,
        citation=citation,
        before=boundary,
        read=read,
    )
    if (
        quality is None
        or read(repository, token, f"issues/{source.issue_number}") != expected_issue
    ):
        return None
    derived = {**binding, "quality": quality, "dispatch": asdict(receipt)}
    return derived if retained is None or derived == claimed else None


def qualify_initial_implementation_delivery(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    change: str,
    revision: str,
    result_kind: str,
    request_comment_id: int,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
) -> dict[str, object] | None:
    """Derive ordinary delivery from the qualified scope and exact native gates."""
    try:
        receipt = qualify_development_dispatch_source(
            repository,
            token,
            source=source,
            request_comment_id=request_comment_id,
            current_revision=current_revision,
            default_branch=default_branch,
            read=read,
            bound_to_source_time=True,
        )
        ingress = read(repository, token, f"issues/comments/{request_comment_id}")
        prefix = github_repository_api_url(repository, "issues/")
        url = ingress.get("issue_url") if isinstance(ingress, Mapping) else None
        if receipt is None or not isinstance(url, str) or not url.startswith(prefix):
            return None
        shard = _positive_int_string(url.removeprefix(prefix))
        if shard is None:
            return None
        completion = qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=current_revision,
            read=read,
            current_dispatch_request_comment_id=receipt.dispatch_request_comment_id,
            current_dispatch_issue_number=shard,
            phase_a_request_comment_id=request_comment_id,
            _ordinary_publication=(revision, result_kind, receipt),
        )
        if completion.qualified_delivery_evidence is not None:
            return dict(completion.qualified_delivery_evidence)
        obligation = completion.settled_quality_obligation
        completed_predecessor = (
            completion.state == "COMPLETE"
            and obligation is None
            and not completion.settled_development_records
        )
        evidence_only = completion.state in ("NONE", "REJECTED") or completed_predecessor
        if evidence_only:
            if (
                completion.accepted_record is not None
                or completion.quality_obligation is not None
                or obligation is not None
                or completion.settled_development_records
            ):
                return None
        elif obligation is None or not completion.settled_development_records:
            return None
        issue = read(repository, token, f"issues/{source.issue_number}")
        if not isinstance(issue, Mapping):
            return None
        comments = _paged_list(
            repository, token, f"issues/{source.issue_number}/comments", read=read
        )
        lifecycle = _paged_list(
            repository, token, f"issues/{source.issue_number}/timeline", read=read
        )
        frontier, qualified = _derive_frontier(
            repository=repository,
            token=token,
            source=source,
            current_issue=issue,
            issue_comments=comments,
            lifecycle_events=lifecycle,
            current_revision=current_revision,
            read=read,
        )
        if not qualified or frontier is None or frontier.change != change:
            return None
        if completed_predecessor:
            owners = _frontier_application_decisions(_application_decisions(comments), frontier)
            if (
                len(owners) != 1
                or owners[0].disposition != "ACCEPTED"
                or owners[0].request_comment_id != completion.request_comment_id
                or (owners[0].role, owners[0].action) != (source.role, source.action)
                or (
                    owners[0].result_kind != "more-implementation-required"
                    and (
                        not isinstance(frontier.event, FormalLifecycleEvent)
                        or not _scope_non_delivery_recurrence(frontier.event)
                    )
                )
            ):
                return None
        markers: list[tuple[ApplicationDecisionRecord, MaterializationRequest, dict[str, object]]]
        markers = []
        for record in completion.settled_development_records:
            if record.change != change:
                return None
            batch = parse_effect_batch(record.raw_worker_result, source, authorized_change=change)
            if not _implementation_development_save(batch):
                return None
            if _implementation_development_save(batch, include_task_markers=False):
                continue
            payload = json.loads(batch.effects[0].payload_json)
            request = find_materialization_payload(payload, source)
            if request is None:
                return None
            markers.append((record, request, payload))
        if len(markers) == 1:
            record, _, _ = markers[0]
            origin = completion.normalized_marker_repair_origin
            if origin is not None and origin[0] != record:
                return None
            quality = development_predecessor_evidence(completion, current_revision)
            if (
                obligation is None
                or obligation.revision != revision
                or obligation.default_branch != default_branch
                or completion.quality_observation is None
                or completion.quality_observation.outcome != "PASS"
                or quality is None
            ):
                return None
            binding = _ordinary_marker_publication_binding(
                repository,
                token,
                source=source,
                frontier=frontier,
                record=record,
                obligation=obligation,
                result_kind=result_kind,
                comments=comments,
                lifecycle=lifecycle,
                current_revision=current_revision,
                scope_renewal=completion.scope_renewal,
                read=read,
                marker_obligation=None if origin is None else origin[1],
                fresh_marker_correction=completion.fresh_marker_source is not None,
            )
            if binding is None:
                return None
            return {**binding, "quality": quality, "dispatch": asdict(receipt)}
        if markers:
            return None
        path = f"openspec/changes/{change}/tasks.md"
        content = _content_text_at(repository, token, path=path, revision=revision)
        slices = _task_slices(content)
        if slices is None:
            return None
        correction = _reviewed_correction_marker(
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=slices,
            branch=obligation.branch if obligation is not None else None,
            revision=revision,
            current_revision=current_revision,
            read=read,
        )
        if correction is None:
            return None
        (
            event,
            record,
            marker,
            payload,
            historical,
            latest_delivery,
            expected_kind,
            finding_binding,
        ) = correction
        if evidence_only:
            observed = _observe_same_head_correction_quality(
                repository,
                token,
                source=source,
                frontier=frontier,
                comments=comments,
                historical_delivery=latest_delivery,
                marker=marker,
                revision=revision,
                current_revision=current_revision,
                default_branch=default_branch,
                receipt=receipt,
                read=read,
            )
            if observed is None:
                return None
            completion = observed
            obligation = completion.settled_quality_obligation
        matching_indices = [
            i
            for i, group in enumerate(slices)
            if [task_id for task_id, _ in group] == historical.get("scope_task_ids")
        ]
        if len(matching_indices) != 1:
            return None
        index = matching_indices[0]
        quality = development_predecessor_evidence(completion, current_revision)
        if (
            obligation is None
            or obligation.revision != revision
            or obligation.carrier_revision != revision
            or obligation.default_branch != default_branch
            or completion.quality_observation is None
            or completion.quality_observation.outcome != "PASS"
            or quality is None
            or marker.pr_number is None
            or marker.branch != obligation.branch
        ):
            return None
        if not all(checked for _, checked in slices[index]) or result_kind != expected_kind:
            return None
        scope = tuple(task_id for task_id, _ in slices[index])
        file = marker.files[0]
        digest = _accepted_decision_sha256(record, comments)
        current_task_blob = _content_sha_at(repository, token, path=path, revision=revision)
        if (
            digest is None
            or file.expected_sha == file.blob_sha
            or current_task_blob is None
            or not task_checkpoint_is_exact(
                repository,
                token,
                expected_change=change,
                base_sha=marker.base_sha,
                file=file,
                completed_task_ids=scope,
            )
        ):
            return None
        proof = prove_materialization(
            payload,
            source,
            repository=repository,
            token=token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=record.authorization_revision,
            accepted_intent=True,
        )
        if (
            proof.disposition != "COMPLETE"
            or proof.target is None
            or proof.witness is None
            or proof.target.revision != revision
            or proof.target.branch != marker.branch
            or proof.witness.desired_blobs != ((path, file.blob_sha),)
        ):
            return None
        strict = _native_strict_marker_evidence(
            repository,
            token,
            revision=revision,
            branch=marker.branch,
            current_revision=current_revision,
            read=read,
        )
        if not strict:
            return None
        return {
            **finding_binding,
            "scope_task_ids": list(scope),
            "revision": revision,
            "pr_number": marker.pr_number,
            "branch": marker.branch,
            "reviewed_revision": event.revision,
            "review_comment_id": event.comment_id,
            "marker_request_comment_id": record.request_comment_id,
            "marker_accepted_decision_sha256": digest,
            "marker_revision": proof.witness.revision,
            "marker_blob": file.blob_sha,
            **(
                {"current_task_blob": current_task_blob}
                if current_task_blob != file.blob_sha
                else {}
            ),
            "quality": quality,
            "strict": [list(attempt) for attempt in strict],
            "dispatch": asdict(receipt),
            "result_kind": result_kind,
        }
    except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _historical_development_verdict(
    repository: str,
    token: str,
    *,
    obligation: NativeQualityObligation,
    evidence: Mapping[str, object],
    boundary: datetime,
    read: GitHubReader,
) -> bool:
    """Requalify the exact terminal attempts actually used, not the latest verdict."""
    references = evidence.get("attempts")
    blob = evidence.get("workflow_blob")
    gate = evidence.get("obligation_id")
    authorization = evidence.get("authorization_revision")
    if (
        not isinstance(references, list)
        or not references
        or not isinstance(blob, str)
        or not isinstance(gate, str)
        or not isinstance(authorization, str)
    ):
        return False
    target_blob = _quality_workflow_blob(repository, token, obligation.revision, read=read)
    if target_blob is None:
        return False
    attempts: list[NativeQualityAttempt] = []
    observed_timings: list[NativeQualityJobTiming] = []
    ordinary: list[NativeQualityAttempt] = []
    called: list[NativeQualityAttempt] = []
    for reference in references:
        if not isinstance(reference, Mapping):
            return False
        run_id = _positive_int(reference.get("run_id"))
        number = _positive_int(reference.get("run_attempt"))
        if (
            run_id is None
            or number is None
            or reference.get("checkout_revision") != obligation.revision
        ):
            return False
        endpoint = f"actions/runs/{run_id}/attempts/{number}"
        run = read(repository, token, endpoint)
        if not isinstance(run, Mapping):
            return False
        source_id = reference.get("source_comment_id")
        if source_id is None:
            attempt = _observe_cited_ordinary_quality_attempt(
                repository,
                token,
                revision=obligation.revision,
                branch=obligation.branch,
                workflow_blob=target_blob,
                run_id=run_id,
                run_attempt=number,
                native_run=run,
                read=read,
                observe_terminal_job=observed_timings.append,
            )
            if attempt is None:
                return False
            ordinary.append(attempt)
        else:
            source_number = _positive_int(source_id)
            if source_number is None:
                return False
            row = _quality_bridge_run(run, repository, obligation.default_branch, source_number)
            comment = read(repository, token, f"issues/comments/{source_number}")
            requested = _quality_time(
                comment.get("created_at") if isinstance(comment, Mapping) else None
            )
            created = _quality_time(run.get("created_at"))
            accepted = _quality_time(obligation.quality_boundary)
            if (
                row is None
                or row[:2] != (run_id, number)
                or not isinstance(comment, Mapping)
                or comment.get("id") != source_number
                or not _trusted_connector_comment(comment, repository.split("/", 1)[0])
                or comment.get("updated_at") != comment.get("created_at")
                or not isinstance(comment.get("body"), str)
                or parse_dispatch_request(cast(str, comment["body"])) is None
                or requested is None
                or created is None
                or accepted is None
                or not accepted < requested <= created
                or _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=row[2],
                    current_revision=authorization,
                    read=read,
                )
                is None
            ):
                return False
            attempt = _quality_bridge_attempt(
                repository,
                token,
                source=source_number,
                row=row,
                obligation_id=gate,
                revision=obligation.revision,
                workflow_blob=blob,
                read=read,
                log_read=_github_job_log,
                observe_terminal_job=observed_timings.append,
            )
            called.append(attempt)
        if asdict(attempt) != reference or attempt.outcome not in (
            "PASS",
            "STATIC_STEP_FAILURE",
            "PYTEST_STEP_FAILURE",
        ):
            return False
        attempts.append(attempt)
    combined = tuple(attempts)
    outcome = reduce_native_quality_attempts(combined)
    if outcome not in ("PASS", "FAIL", "CONFLICT"):
        return False
    if outcome == "PASS" and target_blob != blob and (not ordinary or not called):
        return False
    return _quality_verdicts_precede(
        repository,
        token,
        attempts=combined,
        boundary=boundary,
        accepted_at=obligation.quality_boundary,
        read=read,
        observed_timings=tuple(observed_timings),
    )


def _native_delivery_never_called(
    record: ApplicationDecisionRecord,
    completion: ApplicationCompletion,
    digest: str,
) -> bool:
    """Qualify the existing first-Formal no-call proof, not a gate verdict."""
    proof = completion.accepted_proof
    artifact = completion.recovery_artifact
    if (
        completion.state != "RESUMABLE"
        or completion.accepted_record != record
        or completion.accepted_decision_sha256 != digest
        or proof is None
        or proof.disposition != "COMPLETE"
        or not isinstance(artifact, ApplicationRecoveryArtifact)
        or artifact.request_comment_id != record.request_comment_id
        or artifact.accepted_decision_sha256 != digest
    ):
        return False
    frontier = proof.pending_frontier_proof
    failure = artifact.document.get("failure_evidence")
    rejection = failure.get("rejection") if isinstance(failure, Mapping) else None
    if (
        frontier is None
        or frontier.disposition != "NOT_APPLIED"
        or frontier.obligation != "FORMAL_RESULT"
        or frontier.remaining_obligation != "FORMAL_RESULT"
        or frontier.frontier_index != 0
        or not isinstance(frontier.witness, CompleteNeverCalledWitness)
        or not isinstance(failure, Mapping)
        or _accepted_recovery_boundary(failure) != "READ_ONLY"
        or failure.get("unfinished_boundary") != "effect-precondition"
        or failure.get("failed_effect_index") != 0
        or not isinstance(rejection, Mapping)
        or rejection.get("expected") != "fresh native implementation delivery gates"
    ):
        return False
    witness = frontier.witness
    return (
        witness.request_comment_id == record.request_comment_id
        and witness.target_index == 0
        and witness.accepted_decision_sha256 == digest
        and bool(witness.artifact_chain)
        and witness.artifact_chain[0]
        == (artifact.run_id, artifact.run_attempt, artifact.artifact_id)
    )


def _historical_correction_before_successor(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    successor: ApplicationDecisionRecord,
    ingress_time: str | None,
    accepted_at: datetime,
    successor_at: datetime,
    scope_started_at: datetime | None,
    issue_comments: tuple[Mapping[str, object], ...],
    digest: str,
    read: GitHubReader,
) -> tuple[HistoricalCorrectionObservation, DevelopmentDispatchSource] | None:
    """Choose a cutoff from sealed later native ingress, not today's grant."""
    if record.change != successor.change or (
        successor.issue_number,
        successor.role,
        successor.action,
        successor.result_kind,
    ) != (source.issue_number, source.role, source.action, "more-implementation-required"):
        return None
    document = json.loads(successor.raw_worker_result)
    if not isinstance(document, Mapping) or "_native_implementation_delivery" in document:
        return None
    raw = document.get("_native_development_predecessor")
    if not isinstance(raw, Mapping) or (
        raw.get("request_comment_id") != record.request_comment_id
        or raw.get("accepted_decision_sha256") != digest
        or raw.get("authorization_revision") != successor.authorization_revision
    ):
        return None
    correction = _positive_int(raw.get("forward_correction_comment_id"))
    target = raw.get("revision")
    attempts = raw.get("attempts")
    if (
        correction is None
        or not isinstance(target, str)
        or _SHA.fullmatch(target) is None
        or not isinstance(attempts, list)
        or not attempts
    ):
        return None
    matches = [
        row
        for row in issue_comments
        if is_github_actions_comment(row)
        and parse_application_decision(row.get("body")) == successor
    ]
    if len(matches) != 1:
        return None
    row = matches[0]
    comment_id = _positive_int(row.get("id"))
    if (
        comment_id is None
        or row.get("issue_url")
        != github_repository_api_url(repository, f"issues/{source.issue_number}")
        or row.get("created_at") != row.get("updated_at")
        or _quality_time(row.get("created_at")) != successor_at
    ):
        return None
    observed = read(repository, token, f"issues/comments/{comment_id}")
    if (
        not isinstance(observed, Mapping)
        or not is_github_actions_comment(observed)
        or any(
            observed.get(field) != row.get(field)
            for field in ("id", "body", "issue_url", "created_at", "updated_at")
        )
    ):
        return None
    repo = read(repository, token, "")
    default_branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
    if (
        not isinstance(repo, Mapping)
        or repo.get("full_name") != repository
        or not isinstance(default_branch, str)
        or not default_branch
    ):
        return None
    receipt = _development_acceptance_source(
        repository, token, source=source, record=successor, default_branch=default_branch, read=read
    )
    if receipt is None:
        return None
    cutoff = _development_planning_boundary(repository, token, receipt=receipt, read=read)
    ingress = _quality_time(ingress_time)
    if (
        cutoff is None
        or ingress is None
        or not accepted_at < cutoff < ingress < successor_at
        or (scope_started_at is not None and cutoff <= scope_started_at)
    ):
        return None
    # This is not a proof of settlement. The caller still has to verify the
    # exact original T and the successor's complete cited native Quality.
    return HistoricalCorrectionObservation(cutoff, correction, target), receipt


def _ordinary_failure_references(references: object, revision: str) -> bool:
    """A causal set of already qualified ordinary failures, not a conflict."""
    return (
        isinstance(references, (list, tuple))
        and bool(references)
        and all(
            isinstance(row, Mapping)
            and row.get("outcome") in ("STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
            and row.get("checkout_revision") == revision
            and _positive_int(row.get("job_id")) is not None
            for row in references
        )
    )


def _settled_development_prefix(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    accepted: list[ApplicationDecisionRecord],
    decision_times: Mapping[int, str | None],
    ingress_times: Mapping[int, str | None],
    issue_comments: tuple[Mapping[str, object], ...],
    accepted_state: Callable[[ApplicationDecisionRecord, WorkerRequest], ApplicationCompletion],
    current_revision: str,
    dispatch_request_id: int | None,
    phase_a: bool,
    current_issue: Mapping[str, object],
    lifecycle_events: tuple[Mapping[str, object], ...],
    read: GitHubReader,
    coordination: Mapping[int, FormalLifecycleEvent] | None = None,
    scope_started_at: datetime | None = None,
    publication_frontier: CurrentFrontier | None = None,
    publication_comments: tuple[Mapping[str, object], ...] | None = None,
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None = None,
    fresh_marker: _FreshMarkerSettlement | None = None,
    historical_accepted_state: Callable[
        [ApplicationDecisionRecord, WorkerRequest, HistoricalCorrectionObservation],
        ApplicationCompletion,
    ]
    | None = None,
) -> tuple[ApplicationDecisionRecord, ApplicationCompletion] | None:
    """Fold physical saves independently of completed coordination ownership."""
    ordinal = 0
    read_gate = "prefix-proof-read"
    historical_inventory: tuple[Mapping[str, object], ...] | None = None

    def read_historical_runs() -> tuple[Mapping[str, object], ...] | None:
        # This fold shares only the counted inventory, never per-source proof.
        nonlocal historical_inventory
        if historical_inventory is None:
            historical_inventory = _complete_workflow_runs(
                repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
            )
        return historical_inventory

    # Review/validation Application owners share only one counted native
    # inventory for this causal interval, never one another's run proof.
    handoff_ids = tuple(
        request_id
        for request_id, event in (coordination or {}).items()
        if (event.role, event.action)
        in {("lead", "resolve-question"), ("reviewer", "review-openspec")}
    )
    handoff_runs: tuple[Mapping[str, object], ...] | None = None

    def reject(gate: str) -> None:
        # Statically assigned gate and sorted ordinal only, never source data.
        if sys.stderr is not None:
            with suppress(OSError, ValueError):
                print(f"development-prefix-rejected gate={gate} ordinal={ordinal}", file=sys.stderr)

    if (source.role, source.action) != ("executor", "implement-change"):
        reject("source-scope")
        return None
    ordered: list[tuple[datetime, ApplicationDecisionRecord]] = []
    for record in accepted:
        stamp = _quality_time(decision_times.get(record.request_comment_id))
        if stamp is None:
            reject("decision-time")
            return None
        ordered.append((stamp, record))
    if len({stamp for stamp, _ in ordered}) != len(ordered):
        reject("decision-time-collision")
        return None
    ordered.sort(key=lambda item: item[0])
    prior: tuple[ApplicationDecisionRecord, NativeQualityObligation, str, datetime] | None = None
    prior_completion: ApplicationCompletion | None = None
    settled_records: list[ApplicationDecisionRecord] = []
    normalized_marker_repair_origin: (
        tuple[ApplicationDecisionRecord, NativeQualityObligation] | None
    ) = None
    retired_publication: tuple[datetime, ApplicationRecoveryArtifact, str] | None = None
    seen_dispatch: set[int] = set()
    seen_revisions: set[str] = set()
    historical_receipts: dict[int, tuple[DevelopmentDispatchSource, datetime]] = {}
    try:
        for index, (stamp, record) in enumerate(ordered):
            ordinal = index + 1
            read_gate = "prefix-proof-read"
            ingress = _quality_time(ingress_times.get(record.request_comment_id))
            if ingress is None or ingress >= stamp:
                reject("ingress-time")
                return None
            if scope_started_at is not None and scope_started_at >= ingress:
                reject("ingress-scope-time")
                return None
            event = None if coordination is None else coordination.get(record.request_comment_id)
            if event is not None:
                # A completed formal recurrence owns no saved-work effect.
                # Its own native planning boundary must follow the previous
                # exact settlement; a later verdict cannot repair that history.
                formal = [item for item in issue_comments if item.get("id") == event.comment_id]
                formal_at = _quality_time(_comment_time(formal[0])) if len(formal) == 1 else None
                if formal_at is None or stamp >= formal_at or retired_publication is not None:
                    reject("coordination-formal-time")
                    return None
                if (event.role, event.action) in {
                    ("lead", "resolve-question"),
                    ("reviewer", "review-openspec"),
                }:
                    read_gate = "coordination-review-continuity"
                    if prior is None or scope_renewal is None:
                        reject(read_gate)
                        return None
                    previous, old, _, previous_stamp = prior
                    if (
                        old.forward_correction_comment_id is not None
                        or event.revision != old.revision
                        or event.default_branch_revision != record.authorization_revision
                        or not previous_stamp < ingress
                        or event.issue_number != source.issue_number
                        or event.change != previous.change
                        or event.application_correlation
                        != (
                            f"application:{record.request_comment_id}:{source.issue_number}:"
                            f"{record.change}:{record.role}:{record.action}:{record.result_kind}:"
                            f"{record.authorization_revision}"
                        )
                    ):
                        reject(read_gate)
                        return None
                    actor = WorkerRequest(record.issue_number, record.role, record.action)
                    physical = _qualified_physical_original_accepted_effects(
                        record=record, source=actor, repository=repository, token=token, read=read
                    )
                    if physical is None or physical.typed_result is None:
                        reject(read_gate)
                        return None
                    validation_revision = None
                    if actor.role == "lead":
                        prior_batch = parse_effect_batch(
                            previous.raw_worker_result, source, authorized_change=previous.change
                        )
                        request = (
                            find_materialization_payload(
                                json.loads(prior_batch.effects[0].payload_json), source
                            )
                            if _implementation_development_save(prior_batch)
                            else None
                        )
                        validation = (
                            find_materialization_payload(
                                json.loads(physical.effects[0].payload_json), actor
                            )
                            if len(physical.effects) == 1
                            and physical.effects[0].kind == "github-mutation"
                            else None
                        )
                        if (
                            request is None
                            or request.pr_number is None
                            or validation is None
                            or validation.files
                            or (validation.pr_number, validation.branch)
                            != (request.pr_number, old.branch)
                            or validation.base_sha != old.revision
                            or validation.expected_change != previous.change
                            or validation.change != previous.change
                        ):
                            reject(read_gate)
                            return None
                        validation_revision = old.revision
                    elif physical.effects or physical.typed_result.result.evidence_ref != (
                        f"https://github.com/{repository}/commit/{old.revision}"
                    ):
                        reject(read_gate)
                        return None
                    if handoff_runs is None:
                        handoff_runs = _application_runs(
                            repository,
                            token,
                            record.request_comment_id,
                            read=read,
                            transport_comment_ids=handoff_ids,
                            require_count=True,
                        )
                    route_ready = _renewal_native_application(
                        repository,
                        token,
                        record=record,
                        default_branch=old.default_branch,
                        formal_at=formal_at,
                        ingress_at=ingress,
                        accepted_at=stamp,
                        validation_revision=validation_revision,
                        read=read,
                        runs=handoff_runs,
                    )
                    handoff_source = qualify_development_dispatch_source(
                        repository,
                        token,
                        source=actor,
                        request_comment_id=record.request_comment_id,
                        current_revision=record.authorization_revision,
                        default_branch=old.default_branch,
                        read=read,
                        historical_runs=read_historical_runs,
                        review_handoff=True,
                    )
                    boundary = (
                        _development_planning_boundary(
                            repository, token, receipt=handoff_source, read=read
                        )
                        if handoff_source is not None
                        else None
                    )
                    if (
                        route_ready is None
                        or handoff_source is None
                        or boundary is None
                        or handoff_source.dispatch_request_comment_id in seen_dispatch
                        or scope_started_at is None
                        or not scope_started_at < boundary < ingress
                    ):
                        reject(read_gate)
                        return None
                    seen_dispatch.add(handoff_source.dispatch_request_comment_id)
                    scope_started_at = route_ready
                    continue
                if prior is not None:
                    read_gate = "coordination-dispatch-source"
                    previous, old, previous_digest, previous_stamp = prior
                    receipt = qualify_development_dispatch_source(
                        repository,
                        token,
                        source=source,
                        request_comment_id=record.request_comment_id,
                        current_revision=record.authorization_revision,
                        default_branch=old.default_branch,
                        read=read,
                        historical_runs=read_historical_runs,
                    )
                    if receipt is None or receipt.dispatch_request_comment_id in seen_dispatch:
                        reject("coordination-dispatch-source")
                        return None
                    read_gate = "coordination-planning-time"
                    boundary = _development_planning_boundary(
                        repository, token, receipt=receipt, read=read
                    )
                    if (
                        boundary is None
                        or not previous_stamp < boundary < ingress
                        or (scope_started_at is not None and scope_started_at >= boundary)
                    ):
                        reject("coordination-planning-time")
                        return None
                    read_gate = "coordination-quality-definition"
                    blob = _quality_workflow_blob(
                        repository, token, record.authorization_revision, read=read
                    )
                    if blob is None:
                        reject("coordination-quality-definition")
                        return None
                    gate = (
                        old.obligation_id
                        if blob == old.workflow_blob
                        else _development_quality_gate_id(
                            repository,
                            previous,
                            previous_digest,
                            old.revision,
                            old.branch,
                            blob,
                            forward_correction_comment_id=old.forward_correction_comment_id,
                        )
                    )
                    read_gate = "coordination-quality-proof"
                    historical_observation = plan_native_quality_verification(
                        repository,
                        token,
                        revision=old.revision,
                        branch=old.branch,
                        workflow_blob=blob,
                        obligation_id=gate,
                        accepted_at=old.quality_boundary,
                        current_revision=record.authorization_revision,
                        default_branch=old.default_branch,
                        request_comment_id=receipt.dispatch_request_comment_id,
                        run_id=receipt.run_id,
                        run_attempt=receipt.run_attempt,
                        read=read,
                        observe_only=True,
                        verdict_before=boundary,
                        historical=True,
                        observation_revision=current_revision,
                    )
                    if (
                        historical_observation.outcome
                        not in (
                            ("PASS",) if scope_renewal is not None else ("PASS", "FAIL", "CONFLICT")
                        )
                        or historical_observation.attempts is None
                        or not _quality_verdicts_precede(
                            repository,
                            token,
                            attempts=historical_observation.attempts,
                            boundary=boundary,
                            accepted_at=old.quality_boundary,
                            read=read,
                        )
                    ):
                        reject("coordination-quality-proof")
                        return None
                    seen_dispatch.add(receipt.dispatch_request_comment_id)
                scope_started_at = formal_at
                continue
            read_gate = "accepted-owner-read"
            completion = accepted_state(record, source)
            obligation = completion.quality_obligation
            publication: Mapping[str, object] | None = None
            marker_row = obligation is not None and obligation.marker_effect_revision is not None
            digest = _accepted_decision_sha256(record, issue_comments)
            if digest is None or completion.request_comment_id != record.request_comment_id:
                reject("accepted-owner-binding")
                return None
            if (
                obligation is None
                and historical_accepted_state is not None
                and index + 1 < len(ordered)
                and completion.state in ("RESUMABLE", "INVALID")
            ):
                later_at, later = ordered[index + 1]
                if coordination is None or later.request_comment_id not in coordination:
                    candidate = _historical_correction_before_successor(
                        repository,
                        token,
                        source=source,
                        record=record,
                        successor=later,
                        ingress_time=ingress_times.get(later.request_comment_id),
                        accepted_at=stamp,
                        successor_at=later_at,
                        scope_started_at=scope_started_at,
                        issue_comments=issue_comments,
                        digest=digest,
                        read=read,
                    )
                    if candidate is not None:
                        hint, later_receipt = candidate
                        historical_completion = historical_accepted_state(record, source, hint)
                        previous_witness = historical_completion.quality_obligation
                        if (
                            previous_witness is not None
                            and historical_completion.request_comment_id
                            == record.request_comment_id
                            and previous_witness.revision == hint.revision
                            and previous_witness.forward_correction_comment_id
                            == hint.forward_correction_comment_id
                        ):
                            completion, obligation = historical_completion, previous_witness
                            historical_receipts[later.request_comment_id] = (
                                later_receipt,
                                hint.cutoff,
                            )
            if obligation is None:
                # The final accepted owner may still have an incomplete or
                # unknown effect. Qualify its exact Original and intended
                # carrier preimage, not an invented completed write.
                if prior is None or completion.state not in ("RESUMABLE", "INVALID"):
                    reject("accepted-owner-no-obligation")
                    return None
                read_gate = "accepted-original-source"
                original = _qualified_physical_original_accepted_effects(
                    record=record, source=source, repository=repository, token=token, read=read
                )
                if original is None:
                    reject("accepted-original-source")
                    return None
                default_branch = prior[1].default_branch
                if not original.effects:
                    # A publication-only ACCEPT owns its formal Effect even
                    # while pending or unknown; this is not write permission.
                    document = json.loads(record.raw_worker_result)
                    delivery = document.get("_native_implementation_delivery")
                    if (
                        not isinstance(delivery, Mapping)
                        or delivery.get("revision") != prior[1].revision
                        or delivery.get("branch") != prior[1].branch
                        or delivery.get("result_kind") != record.result_kind
                        or record.result_kind not in ("ready", "more-implementation-required")
                    ):
                        reject("publication-delivery-binding")
                        return None
                    marker_id = _positive_int(delivery.get("marker_request_comment_id"))
                    if (
                        fresh_marker is not None
                        and marker_id != fresh_marker.record.request_comment_id
                    ):
                        reject("publication-current-marker-identity")
                        return None
                    markers = [
                        item for item in settled_records if item.request_comment_id == marker_id
                    ]
                    if not markers:
                        # A reviewed correction may bind a previously delivered
                        # marker without writing it again in this occurrence.
                        read_gate = "publication-finding-frontier"
                        frontier, qualified = _derive_frontier(
                            repository=repository,
                            token=token,
                            source=source,
                            current_issue=current_issue,
                            issue_comments=issue_comments,
                            lifecycle_events=lifecycle_events,
                            current_revision=current_revision,
                            read=read,
                        )
                        if not qualified or frontier is None or frontier.change != record.change:
                            reject("publication-finding-frontier")
                            return None
                        read_gate = "publication-task-slices"
                        path = f"openspec/changes/{record.change}/tasks.md"
                        content = _content_text_at(
                            repository, token, path=path, revision=prior[1].revision
                        )
                        slices = _task_slices(content)
                        if slices is None:
                            reject("publication-task-slices")
                            return None
                        read_gate = "publication-review-marker"
                        correction = _reviewed_correction_marker(
                            repository,
                            token,
                            source=source,
                            frontier=frontier,
                            comments=issue_comments,
                            lifecycle=lifecycle_events,
                            slices=slices,
                            branch=prior[1].branch,
                            revision=prior[1].revision,
                            current_revision=current_revision,
                            read=read,
                        )
                        if correction is None:
                            reject("publication-review-marker")
                            return None
                        (
                            _,
                            historical_marker,
                            _,
                            _,
                            historical,
                            _,
                            expected_kind,
                            finding_binding,
                        ) = correction
                        if record.result_kind != expected_kind:
                            reject("publication-result-kind")
                            return None
                        # A historical single-group READY may predate the binding.
                        # A partial correction always belongs to the original finding.
                        has_binding = any(key in delivery for key in finding_binding)
                        if (has_binding or expected_kind != "ready") and any(
                            delivery.get(key) != value for key, value in finding_binding.items()
                        ):
                            reject("publication-finding-binding")
                            return None
                        if any(
                            delivery.get(key) != historical.get(key)
                            for key in (
                                "scope_task_ids",
                                "pr_number",
                                "branch",
                                "reviewed_revision",
                                "review_comment_id",
                                "marker_request_comment_id",
                                "marker_accepted_decision_sha256",
                                "marker_revision",
                                "marker_blob",
                            )
                        ):
                            reject("publication-marker-binding")
                            return None
                        read_gate = "publication-task-blob"
                        if delivery.get("current_task_blob", delivery.get("marker_blob")) != (
                            _content_sha_at(
                                repository, token, path=path, revision=prior[1].revision
                            )
                        ):
                            reject("publication-task-blob")
                            return None
                        markers = [historical_marker]
                    if len(markers) != 1 or _accepted_decision_sha256(
                        markers[0], issue_comments
                    ) != delivery.get("marker_accepted_decision_sha256"):
                        reject("publication-marker-identity")
                        return None
                    publication = delivery
                    carrier_branch = prior[1].branch
                    carrier_base = prior[1].revision
                else:
                    if index != len(ordered) - 1 or not _implementation_development_save(original):
                        reject("original-save-not-final")
                        return None
                    materialization = find_materialization_payload(
                        json.loads(original.effects[0].payload_json), source
                    )
                    if materialization is None:
                        reject("original-save-materialization")
                        return None
                    marker_row = not _implementation_development_save(
                        original, include_task_markers=False
                    )
                    carrier_branch = materialization.branch
                    carrier_base = materialization.base_sha
            else:
                # A separately qualified physical correction may have a
                # verdict while the different old operation still conflicts.
                # Never promote the old Application proof or state here.
                correction_from_unresolved = (
                    completion.state == "INVALID"
                    and obligation.forward_correction_comment_id is not None
                    and isinstance(completion.recovery_artifact, ApplicationExceptionArtifact)
                    and completion.recovery_artifact.document.get("mutation_status")
                    == "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"
                    and completion.accepted_proof is not None
                    and completion.accepted_proof.continuation == "REJECT"
                    and completion.accepted_record == record
                    and completion.accepted_decision_sha256 == digest
                )
                if (
                    (completion.state != "RESUMABLE" and not correction_from_unresolved)
                    or _quality_time(obligation.accepted_at) != stamp
                    or obligation.revision in seen_revisions
                ):
                    reject("accepted-obligation-state")
                    return None
                carrier_branch = obligation.branch
                carrier_base = obligation.carrier_base
                default_branch = obligation.default_branch
            read_gate = "accepted-dispatch-source"
            receipt = (
                fresh_marker.dispatch
                if fresh_marker is not None and record == fresh_marker.record
                else _development_acceptance_source(
                    repository,
                    token,
                    source=source,
                    record=record,
                    default_branch=default_branch,
                    read=read,
                    historical_runs=read_historical_runs if fresh_marker is None else None,
                    bound_to_source_time=fresh_marker is not None,
                )
            )
            if receipt is None or receipt.dispatch_request_comment_id in seen_dispatch:
                reject("accepted-dispatch-source")
                return None
            planned: datetime | None = None
            if scope_started_at is not None:
                read_gate = "dispatch-scope-time"
                planned = _development_planning_boundary(
                    repository, token, receipt=receipt, read=read
                )
                if planned is None or not scope_started_at < planned < ingress:
                    reject("dispatch-scope-time")
                    return None
            if prior is not None:
                previous, old, previous_digest, previous_stamp = prior
                if (
                    previous.change != record.change
                    or old.branch != carrier_branch
                    or old.default_branch != default_branch
                    or (
                        obligation is not None
                        and old.carrier_revision != obligation.carrier_revision
                    )
                    or carrier_base != old.revision
                ):
                    reject("predecessor-carrier-binding")
                    return None
                read_gate = "predecessor-planning-time"
                # The same qualified receipt already supplied this row's boundary.
                boundary = planned
                if boundary is None:
                    boundary = _development_planning_boundary(
                        repository, token, receipt=receipt, read=read
                    )
                if boundary is None or not previous_stamp < boundary < ingress:
                    reject("predecessor-planning-time")
                    return None
                earlier_read = historical_receipts.get(record.request_comment_id)
                if earlier_read is not None and earlier_read != (receipt, boundary):
                    reject("predecessor-planning-time")
                    return None
                read_gate = "predecessor-quality-binding"
                document = json.loads(record.raw_worker_result)
                evidence = (
                    publication.get("quality")
                    if publication is not None
                    else document.get("_native_development_predecessor")
                )
                if not isinstance(evidence, Mapping):
                    reject("predecessor-quality-binding")
                    return None
                if publication is not None or marker_row:
                    attempts = evidence.get("attempts")
                    if (
                        not isinstance(attempts, list)
                        or not attempts
                        or any(
                            not isinstance(attempt, Mapping) or attempt.get("outcome") != "PASS"
                            for attempt in attempts
                        )
                    ):
                        reject("publication-quality-verdict")
                        return None
                read_gate = "predecessor-definition-ancestry"
                blob = _quality_workflow_blob(
                    repository, token, record.authorization_revision, read=read
                )
                if (
                    blob is None
                    or _authorization_ancestry(
                        repository,
                        token,
                        authorization_revision=record.authorization_revision,
                        current_revision=current_revision,
                        read=read,
                    )
                    is None
                ):
                    reject("predecessor-definition-ancestry")
                    return None
                # The historical producer, not a later main's producer,
                # determines the gate actually used for successor admission.
                gate = old.obligation_id
                if blob != old.workflow_blob:
                    gate = _development_quality_gate_id(
                        repository,
                        previous,
                        previous_digest,
                        old.revision,
                        old.branch,
                        blob,
                        forward_correction_comment_id=old.forward_correction_comment_id,
                    )
                expected = {
                    "request_comment_id": previous.request_comment_id,
                    "accepted_decision_sha256": previous_digest,
                    "revision": old.revision,
                    "branch": old.branch,
                    "workflow_blob": blob,
                    "obligation_id": gate,
                    "authorization_revision": record.authorization_revision,
                    "attempts": evidence.get("attempts"),
                    **(
                        {"forward_correction_comment_id": old.forward_correction_comment_id}
                        if old.forward_correction_comment_id is not None
                        else {}
                    ),
                }
                read_gate = "predecessor-quality-proof"
                if evidence != expected or not _historical_development_verdict(
                    repository,
                    token,
                    obligation=old,
                    evidence=evidence,
                    boundary=boundary,
                    read=read,
                ):
                    reject("predecessor-quality-proof")
                    return None
                if publication is None:
                    if (
                        obligation is not None
                        and not marker_row
                        and _ordinary_failure_references(evidence.get("attempts"), old.revision)
                    ):
                        if old.marker_effect_revision == old.revision and (
                            old.marker_normalized
                            or (fresh_marker is not None and previous == fresh_marker.record)
                        ):
                            normalized_marker_repair_origin = previous, old
                    else:
                        normalized_marker_repair_origin = None
                read_gate = "retired-publication-verdict"
                if retired_publication is not None:
                    # A later accepted correction must independently prove the
                    # negative verdict at its own planning boundary. A fresh
                    # verdict today cannot authorize an old successor.
                    retired_at, artifact, retired_authority = retired_publication
                    attempts = evidence.get("attempts")
                    stale_successor = (
                        retired_authority != record.authorization_revision
                        and _authorization_ancestry(
                            repository,
                            token,
                            authorization_revision=retired_authority,
                            current_revision=record.authorization_revision,
                            read=read,
                        )
                        is not None
                    )
                    job = read(repository, token, f"actions/jobs/{artifact.job_id}")
                    completed = (
                        _quality_time(job.get("completed_at")) if isinstance(job, Mapping) else None
                    )
                    if (
                        not isinstance(attempts, list)
                        or (publication is not None and not stale_successor)
                        or (
                            not stale_successor
                            and not any(
                                isinstance(attempt, Mapping)
                                and attempt.get("outcome")
                                in ("STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
                                for attempt in attempts
                            )
                        )
                        or not isinstance(job, Mapping)
                        or job.get("id") != artifact.job_id
                        or job.get("run_id") != artifact.run_id
                        or job.get("run_attempt") != artifact.run_attempt
                        or job.get("status") != "completed"
                        or job.get("conclusion") != "failure"
                        or completed is None
                        or not retired_at < completed < boundary
                    ):
                        reject("retired-publication-verdict")
                        return None
                    retired_publication = None
                if publication is not None and index != len(ordered) - 1:
                    candidate_artifact = completion.recovery_artifact
                    if not (
                        isinstance(candidate_artifact, ApplicationRecoveryArtifact)
                        and _native_delivery_never_called(record, completion, digest)
                    ):
                        reject("retired-publication-no-call")
                        return None
                    # Preserve the immutable ACCEPT as history, without
                    # attributing either a save or a formal consequence to it.
                    retired_publication = stamp, candidate_artifact, record.authorization_revision
                    seen_dispatch.add(receipt.dispatch_request_comment_id)
                    continue
                if (
                    publication is not None
                    and prior_completion is not None
                    and _native_delivery_never_called(record, completion, digest)
                ):
                    read_gate = "retired-publication-verdict"
                    settled = _current_development_completion(
                        repository,
                        token,
                        source=source,
                        record=previous,
                        completion=replace(
                            prior_completion,
                            settled_development_records=tuple(settled_records),
                        ),
                        current_revision=current_revision,
                        dispatch_request_id=dispatch_request_id,
                        phase_a=phase_a,
                        accepted_decision_sha256=previous_digest,
                        read=read,
                    )
                    observation = settled.quality_observation
                    stale_authority = record.authorization_revision != current_revision
                    if (
                        settled.state == "COMPLETE"
                        and observation is not None
                        and (
                            observation.outcome in ("FAIL", "CONFLICT")
                            or (stale_authority and observation.outcome == "PASS")
                        )
                    ):
                        pr_number = _positive_int(publication.get("pr_number"))
                        if pr_number is None:
                            reject("retired-publication-carrier")
                            return None
                        read_gate = "retired-publication-carrier"
                        carrier = qualify_implementation_carrier(
                            repository=repository,
                            token=token,
                            source=source,
                            change=record.change,
                            pr_number=pr_number,
                            current_revision=current_revision,
                            read=read,
                        )
                        ref = read(
                            repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}"
                        )
                        obj = ref.get("object") if isinstance(ref, Mapping) else None
                        if (
                            isinstance(obj, Mapping)
                            and obj.get("sha") == current_revision
                            and carrier.disposition == "QUALIFIED"
                            and carrier.branch == old.branch
                            and carrier.head_sha == old.revision
                            and read(repository, token, f"issues/{source.issue_number}")
                            == current_issue
                            and _paged_list(
                                repository,
                                token,
                                f"issues/{source.issue_number}/comments?sort=created&direction=asc",
                                read=read,
                            )
                            == issue_comments
                            and _paged_list(
                                repository,
                                token,
                                f"issues/{source.issue_number}/timeline",
                                read=read,
                            )
                            == lifecycle_events
                        ):
                            return previous, settled
                    if (
                        settled.state != "COMPLETE"
                        or observation is None
                        or observation.outcome != "PASS"
                        or stale_authority
                    ):
                        return record, replace(
                            completion, reason="application-completion-read-only-observing"
                        )
            if publication is not None and publication_frontier is not None:
                if prior is None:
                    reject("publication-physical-marker-predecessor")
                    return None
                marker_record, marker_obligation = normalized_marker_repair_origin or prior[:2]
                if (
                    _positive_int(publication.get("marker_request_comment_id"))
                    != marker_record.request_comment_id
                ):
                    reject("publication-physical-marker-predecessor")
                    return None
                accepted_rows = [
                    comment
                    for comment in issue_comments
                    if is_github_actions_comment(comment)
                    and parse_application_decision(comment.get("body")) == record
                ]
                if (
                    len(accepted_rows) != 1
                    or _quality_time(accepted_rows[0].get("created_at")) != stamp
                    or accepted_rows[0].get("created_at") != accepted_rows[0].get("updated_at")
                    or accepted_rows[0].get("issue_url")
                    != github_repository_api_url(repository, f"issues/{source.issue_number}")
                ):
                    reject("publication-acceptance-boundary")
                    return None
                binding = _ordinary_marker_publication_binding(
                    repository,
                    token,
                    source=source,
                    frontier=publication_frontier,
                    record=marker_record,
                    obligation=prior[1],
                    result_kind=record.result_kind,
                    comments=publication_comments
                    if publication_comments is not None
                    else issue_comments,
                    lifecycle=lifecycle_events,
                    current_revision=current_revision,
                    scope_renewal=scope_renewal,
                    accepted_strict=publication.get("strict"),
                    accepted_strict_before=stamp,
                    read=read,
                    fresh_marker_correction=fresh_marker is not None,
                    marker_obligation=marker_obligation
                    if normalized_marker_repair_origin is not None
                    else None,
                )
                if binding is None:
                    reject("publication-semantic-and-physical-binding")
                    return None
                derived = {
                    **binding,
                    "quality": publication.get("quality"),
                    "dispatch": asdict(receipt),
                }
                if publication != derived:
                    reject("publication-exact-delivery-evidence")
                    return None
                completion = replace(completion, qualified_delivery_evidence=derived)
            if obligation is None:
                return record, completion
            seen_dispatch.add(receipt.dispatch_request_comment_id)
            seen_revisions.add(obligation.revision)
            prior = record, obligation, digest, stamp
            prior_completion = completion
            settled_records.append(record)
        if (
            retired_publication is not None
            or prior is None
            or prior_completion is None
            or prior[1].revision != prior[1].carrier_revision
        ):
            reject("final-prefix-carrier")
            return None
        return prior[0], replace(
            prior_completion,
            settled_development_records=tuple(settled_records),
            scope_renewal=scope_renewal,
            review_ready_at=scope_started_at if scope_renewal is not None else None,
            normalized_marker_repair_origin=normalized_marker_repair_origin,
        )
    except (OSError, RuntimeError, TypeError, ValueError, LookupError):
        reject(read_gate)
        return None


def _current_development_completion(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    completion: ApplicationCompletion,
    current_revision: str,
    dispatch_request_id: int | None,
    phase_a: bool,
    accepted_decision_sha256: str | None,
    read: GitHubReader,
    fresh_marker_source: DevelopmentDispatchSource | None = None,
    bounded_marker_scope: bool = False,
) -> ApplicationCompletion:
    """Re-observe a saved W's own verdict at the shared authorization boundary."""
    obligation = completion.quality_obligation
    if (
        obligation is None
        or obligation.carrier_revision != obligation.revision
        or dispatch_request_id is None
    ):
        return completion

    def indeterminate(diagnostic: str) -> ApplicationCompletion:
        return replace(
            completion,
            quality_observation=NativeQualityObservation("INDETERMINATE", diagnostic=diagnostic),
        )

    try:
        original_source = fresh_marker_source or _development_acceptance_source(
            repository,
            token,
            source=source,
            record=record,
            default_branch=obligation.default_branch,
            read=read,
            bound_to_source_time=bounded_marker_scope,
        )
        if (
            original_source is None
            or original_source.dispatch_request_comment_id == dispatch_request_id
            or accepted_decision_sha256 is None
        ):
            return replace(
                indeterminate("completion-accepted-source-invalid"),
                state="INVALID",
                reason="application-completion-development-source-invalid",
            )
        runs = (
            _causal_dispatch_runs(repository, token, dispatch_request_id, read=read)
            if bounded_marker_scope
            else _complete_workflow_runs(
                repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
            )
        )
        if runs is None:
            return indeterminate("completion-dispatch-history-unqualified")
        matching = [
            run
            for run in runs
            if run.get("display_title") == render_dispatch_run_name(dispatch_request_id)
        ]
        if len(matching) != 1:
            return indeterminate("completion-dispatch-run-cardinality")
        run = matching[0]
        row = _quality_bridge_run(run, repository, obligation.default_branch, dispatch_request_id)
        if row is None or row[2] != current_revision:
            return indeterminate("completion-dispatch-run-identity")
        run_id, attempt, _, status, conclusion = row
        if phase_a:
            if (status, conclusion) != ("completed", "success"):
                return indeterminate("completion-dispatch-run-not-successful")
        elif status not in _QUALITY_ACTIVE or conclusion is not None:
            return indeterminate("completion-dispatch-run-not-active")
        jobs = github_complete_job_inventory(
            repository, token, run_id=run_id, run_attempt=attempt, read=read
        )
        if jobs is None:
            return indeterminate("completion-planner-inventory-unqualified")
        planners = [job for job in jobs if job.get("name") == "bridge"]
        if len(planners) != 1:
            return indeterminate("completion-planner-job-cardinality")
        planner = planners[0]
        steps = planner.get("steps")
        if (
            planner.get("run_id") != run_id
            or planner.get("run_attempt") != attempt
            or planner.get("head_sha") != current_revision
            or not isinstance(steps, list)
        ):
            return indeterminate("completion-planner-job-identity")
        planning = [
            step
            for step in steps
            if isinstance(step, Mapping)
            and step.get("name") == "Plan exact correlated machine dispatch decision"
        ]
        if len(planning) != 1:
            return indeterminate("completion-planner-step-cardinality")
        boundary = _quality_time(planning[0].get("started_at"))
        started = _quality_time(planner.get("started_at"))
        if boundary is None or started is None or boundary < started:
            return indeterminate("completion-planner-step-time")
        if completion.review_ready_at is not None and boundary <= completion.review_ready_at:
            return indeterminate("completion-review-successor-not-yet-qualified")
        observation = plan_native_quality_verification(
            repository,
            token,
            revision=obligation.revision,
            branch=obligation.branch,
            workflow_blob=obligation.workflow_blob,
            obligation_id=obligation.obligation_id,
            accepted_at=obligation.quality_boundary,
            current_revision=current_revision,
            default_branch=obligation.default_branch,
            request_comment_id=dispatch_request_id,
            run_id=run_id,
            run_attempt=attempt,
            read=read,
            observe_only=phase_a,
            verdict_before=boundary,
            bounded_current_marker=bounded_marker_scope,
        )
        if observation.outcome not in (
            ("PASS", "FAIL")
            if obligation.forward_correction_comment_id is not None
            else ("PASS", "FAIL", "CONFLICT")
        ):
            return replace(completion, quality_observation=observation)
        if observation.attempts is None:
            return indeterminate("completion-verdict-attempts-unavailable")
        if not any(
            item.checkout_revision == obligation.revision
            and item.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
            for item in observation.attempts
        ):
            return indeterminate("completion-saved-head-verdict-missing")
        if not _quality_verdicts_precede(
            repository,
            token,
            attempts=observation.attempts,
            boundary=boundary,
            accepted_at=obligation.quality_boundary,
            read=read,
        ):
            return indeterminate("completion-causal-verdict-time")
        return replace(
            completion,
            state="COMPLETE",
            reason=(
                "application-completion-forward-correction-verdict-settled"
                if obligation.forward_correction_comment_id is not None
                else "application-completion-development-verdict-settled"
            ),
            quality_obligation=None,
            quality_observation=observation,
            settled_quality_obligation=obligation,
            settled_development_records=completion.settled_development_records or (record,),
            accepted_record=record,
            fresh_marker_source=fresh_marker_source,
            accepted_decision_sha256=accepted_decision_sha256,
        )
    except HTTPError as error:
        if error.code == 403:
            return indeterminate("completion-evidence-http-403")
        if error.code == 429:
            return indeterminate("completion-evidence-http-429")
        return indeterminate("completion-evidence-read-failed")
    except (OSError, RuntimeError, TypeError, ValueError):
        return indeterminate("completion-evidence-read-failed")


def _application_correlation_fields(correlation: str) -> tuple[str, ...] | None:
    fields = tuple(correlation.split(":"))
    return fields if len(fields) == 8 and fields[0] == "application" else None


def qualify_retained_implementation_delivery(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    current_revision: str,
    default_branch: str,
    read: GitHubReader = _github_json,
) -> Mapping[str, object] | None:
    """Reobserve the original accepted publication against the same causal Binder."""
    if (source.issue_number, source.role, source.action) != (
        record.issue_number,
        record.role,
        record.action,
    ) or record.disposition != "ACCEPTED":
        return None
    try:
        ingress = read(repository, token, f"issues/comments/{record.request_comment_id}")
        prefix = github_repository_api_url(repository, "issues/")
        url = ingress.get("issue_url") if isinstance(ingress, Mapping) else None
        if not isinstance(url, str) or not url.startswith(prefix):
            return None
        shard = _positive_int_string(url.removeprefix(prefix))
        document = json.loads(record.raw_worker_result)
        evidence = (
            document.get("_native_implementation_delivery") if isinstance(document, dict) else None
        )
        claimed_dispatch = evidence.get("dispatch") if isinstance(evidence, Mapping) else None
        dispatch = (
            _positive_int(claimed_dispatch.get("dispatch_request_comment_id"))
            if isinstance(claimed_dispatch, Mapping)
            else None
        )
        repository_info = read(repository, token, "")
        if (
            shard is None
            or dispatch is None
            or not isinstance(repository_info, Mapping)
            or repository_info.get("full_name") != repository
            or repository_info.get("default_branch") != default_branch
        ):
            return None
        completion = qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=current_revision,
            read=read,
            current_dispatch_request_comment_id=dispatch,
            current_dispatch_issue_number=shard,
            _publication_probe=record,
        )
        if completion.request_comment_id != record.request_comment_id:
            return None
        return completion.qualified_delivery_evidence
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _development_phase_a_batch(
    own: Mapping[object, object], source: WorkerRequest, change: str
) -> EffectBatch:
    body = own.get("body")
    if not isinstance(body, str):
        raise ValueError("current ingress missing")
    if body.startswith("WORKER_RESULT\n"):
        return parse_effect_batch(body.partition("\n")[2], source, authorized_change=change)
    request = parse_application_request(body)
    if request is None:
        raise ValueError("current candidate not source-bound")
    return parse_effect_batch(request.raw_worker_result, source, authorized_change=change)


def _retain_current_marker_carrier(
    repository: str,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    result: ApplicationCompletion,
    accepted_digest: str | None,
    *,
    allow_direct: bool = False,
) -> bool:
    """Retain one already-qualified marker transport, not an Application retry."""
    if (
        result.state != "RESUMABLE"
        or result.request_comment_id != record.request_comment_id
        or result.accepted_proof is not None
        or result.qualified_delivery_evidence is not None
    ):
        return False
    observation = result.marker_transport
    if observation is None:
        return False
    carrier = observation.carrier
    if result.qualified_carrier != (carrier if observation.disposition == "PENDING" else None):
        return False
    recovery = result.recovery_artifact
    if (
        not isinstance(recovery, ApplicationRecoveryArtifact)
        or not recovery.continuation_eligible
        or accepted_digest is None
        or recovery.accepted_decision_sha256 != accepted_digest
        or recovery.request_comment_id != record.request_comment_id
        or carrier.request_comment_id != record.request_comment_id
        or (carrier.run_id, carrier.run_attempt) != (recovery.run_id, recovery.run_attempt)
    ):
        return False
    plan = carrier.plan
    evidence = recovery.document.get("failure_evidence")
    if (
        not isinstance(evidence, Mapping)
        or _accepted_recovery_boundary(evidence) != "CARRIER"
        or evidence.get("carrier_plan_id") != plan.plan_id
    ):
        return False
    marker = _accepted_marker_request(record)
    return (
        marker is not None
        and _marker_plan_objects(repository, marker, source, plan, allow_direct=allow_direct)
        is not None
    )


def _observe_current_marker_owner(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    result: ApplicationCompletion,
    current_revision: str,
    own: object,
    accepted_marker_delta: _TaskMarkerDelta | None = None,
) -> ApplicationCompletion | None:
    """Keep an exact relied-on marker or its causally qualified ordinary repair."""
    obligation = result.settled_quality_obligation or result.quality_obligation
    if (
        obligation is None
        or obligation.carrier_revision != obligation.revision
        or result.request_comment_id != record.request_comment_id
        or (
            result.fresh_marker_source is None
            and (
                len(result.settled_development_records) < 2
                or result.settled_development_records[-1] != record
            )
        )
        or (
            result.fresh_marker_source is not None
            and result.settled_development_records != (record,)
        )
        or result.qualified_carrier is not None
        or result.accepted_proof is not None
        or result.recovery_artifact is not None
        or result.qualified_delivery_evidence is not None
    ):
        return None
    marker = obligation.marker_effect_revision == obligation.revision and (
        obligation.marker_normalized or result.fresh_marker_source is not None
    )
    origin = result.normalized_marker_repair_origin
    correction = (
        origin is not None
        and origin[1].revision != obligation.revision
        and obligation.marker_effect_revision is None
    )
    if not (marker or correction):
        return None
    try:
        original = parse_effect_batch(
            record.raw_worker_result, source, authorized_change=record.change
        )
        if not _implementation_development_save(original, include_task_markers=marker) or (
            marker and _implementation_development_save(original, include_task_markers=False)
        ):
            return None
        if result.state == "RESUMABLE":
            # Only Dispatch may observe/call the existing exact-head obligation.
            return result if own is None and result.settled_quality_obligation is None else None

        quality = result.quality_observation
        if (
            result.state != "COMPLETE"
            or result.quality_obligation is not None
            or result.accepted_record != record
            or result.accepted_decision_sha256 is None
            or quality is None
        ):
            return None
        attempts = quality.attempts or ()
        decisive = development_predecessor_evidence(result, current_revision)
        failure = (
            quality.outcome == "FAIL"
            and decisive is not None
            and _ordinary_failure_references(decisive.get("attempts"), obligation.revision)
        )
        passed = quality.outcome == "PASS" and any(
            row.outcome == "PASS"
            and row.checkout_revision == obligation.revision
            and row.job_id is not None
            for row in attempts
        )
        if not (failure or passed):
            return None
        if own is None:
            return result
        if not isinstance(own, Mapping):
            return None
        candidate = _development_phase_a_batch(own, source, record.change)
        old_request = find_materialization_payload(
            json.loads(original.effects[0].payload_json), source
        )
        reopened = False
        if marker and result.fresh_marker_source is not None and passed:
            if old_request is None:
                return None
            delta = (
                _read_marker_delta(repository, token, old_request)
                if accepted_marker_delta is None
                else accepted_marker_delta
            )
            if delta is None:
                return None
            reopened = bool(delta.cleared)
            if not reopened:
                typed = candidate.typed_result
                if (
                    decisive is None
                    or candidate.effects
                    or typed is None
                    or typed.result.kind.value not in ("ready", "more-implementation-required")
                    or typed.result.evidence_ref
                    not in (
                        obligation.revision,
                        f"https://github.com/{repository}/commit/{obligation.revision}",
                    )
                ):
                    return None
                return replace(result, request_comment_id=None, job_id=None)
        if not (failure or reopened):
            return None
        # Re-marking remains a separately authorized save. The current
        # settled owner only supplies exact predecessor Quality at H.
        if not _implementation_development_save(candidate, include_task_markers=reopened):
            return None
        request = find_materialization_payload(
            json.loads(candidate.effects[0].payload_json), source
        )
        if (
            old_request is None
            or request is None
            or request.pr_number is None
            or request.pr_number != old_request.pr_number
            or (request.branch, request.base_sha) != (obligation.branch, obligation.revision)
        ):
            return None
        return replace(result, request_comment_id=None, job_id=None)
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class _FreshMarkerSettlement:
    """Source-bound, read-only observation of an existing native H→T effect."""

    record: ApplicationDecisionRecord
    dispatch: DevelopmentDispatchSource
    result: ApplicationCompletion
    ingress_at: str
    delta: _TaskMarkerDelta


def _causal_dispatch_runs(
    repository: str, token: str, request_id: int, *, read: GitHubReader
) -> tuple[Mapping[str, object], ...] | None:
    row = read(repository, token, f"issues/comments/{request_id}")
    if (
        not isinstance(row, Mapping)
        or row.get("id") != request_id
        or row.get("created_at") != row.get("updated_at")
        or (at := _github_created_second(row.get("created_at"))) is None
        or not isinstance(body := row.get("body"), str)
        or parse_dispatch_request(body) is None
        or not _trusted_connector_comment(row, repository.split("/", 1)[0])
    ):
        return None
    return _causal_application_runs(
        repository,
        token,
        at,
        titles={render_dispatch_run_name(request_id): request_id},
        read=read,
        refuse=lambda _: None,
        workflow=_DISPATCH_WORKFLOW,
    )


def _marker_called_predecessor(document: Mapping[object, object]) -> Mapping[str, object] | None:
    """Select the existing predecessor receipt for a called-native marker gate."""
    evidence = document.get("_native_development_predecessor")
    attempts = evidence.get("attempts") if isinstance(evidence, Mapping) else None
    if not isinstance(attempts, list) or not any(
        isinstance(row, Mapping) and _positive_int(row.get("source_comment_id")) is not None
        for row in attempts
    ):
        return None
    return cast(Mapping[str, object], evidence)


def _fresh_marker_request(record: ApplicationDecisionRecord) -> MaterializationRequest | None:
    request = _accepted_marker_request(record)
    if request is None:
        return None
    raw = json.loads(record.raw_worker_result)
    return (
        request
        if isinstance(raw, Mapping)
        and (
            "_native_development_predecessor" not in raw
            or _marker_called_predecessor(raw) is not None
        )
        and isinstance(receipt := raw.get("_native_development_dispatch"), Mapping)
        and receipt.get("authorization_revision") == record.authorization_revision
        else None
    )


def _observed_accepted_ingress(
    repository: str,
    token: str,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    *,
    read: GitHubReader,
    refresh_acceptance: bool = False,
) -> tuple[str, str, datetime, datetime] | None:
    """Read one immutable Application ingress and ACCEPT, not historical effect status."""
    rows = [
        row
        for row in issue_comments
        if is_github_actions_comment(row)
        and isinstance(row.get("body"), str)
        and parse_application_decision(row.get("body")) == record
    ]
    if len(rows) != 1:
        return None
    accepted = rows[0]
    accepted_id = _positive_int(accepted.get("id"))
    accepted_at = _quality_time(accepted.get("created_at"))
    if (
        accepted_id is None
        or accepted_at is None
        or accepted.get("updated_at") != accepted.get("created_at")
        or accepted.get("issue_url")
        != github_repository_api_url(repository, f"issues/{record.issue_number}")
    ):
        return None
    if refresh_acceptance:
        observed = read(repository, token, f"issues/comments/{accepted_id}")
        if (
            not isinstance(observed, Mapping)
            or not is_github_actions_comment(observed)
            or any(
                observed.get(key) != accepted.get(key)
                for key in ("id", "body", "issue_url", "created_at", "updated_at")
            )
        ):
            return None
    ingress = read(repository, token, f"issues/comments/{record.request_comment_id}")
    if (
        not isinstance(ingress, Mapping)
        or not github_original_request_matches(ingress, record, repository)
        or ingress.get("updated_at") != ingress.get("created_at")
        or not isinstance(stamp := ingress.get("created_at"), str)
        or (ingress_at := _github_created_second(stamp)) is None
        or ingress_at >= accepted_at
    ):
        return None
    digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
    return digest, stamp, ingress_at, accepted_at


def _bound_marker_application_origin(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    recent_comments: tuple[Mapping[str, object], ...],
    earliest: datetime,
    accepted_time: datetime,
    read: GitHubReader,
) -> tuple[datetime, datetime, tuple[int, ...], tuple[Mapping[str, object], ...] | None] | None:
    """Resolve one original marker or its exact continuation leaf, without a write."""
    observed_marker_runs = None

    def discover_marker_runs(
        identifiers: tuple[int, ...],
    ) -> tuple[Mapping[str, object], ...] | None:
        nonlocal observed_marker_runs
        observed_marker_runs = _causal_application_runs(
            repository,
            token,
            earliest,
            titles={render_application_run_name(item): item for item in identifiers},
            read=read,
            refuse=lambda _: None,
        )
        return observed_marker_runs

    transports = _continuation_transport_comment_ids(
        repository=repository,
        owner=repository.split("/", 1)[0],
        token=token,
        read=read,
        source=source,
        record=record,
        issue_comments=issue_comments,
        recent_comments=recent_comments,
        discover_runs=discover_marker_runs,
    )
    if transports is None or len(transports) > 1:
        return None
    producer_at, producer_source_at = earliest, accepted_time
    if transports:
        leaf = [item for item in recent_comments if item.get("id") == transports[0]]
        if len(leaf) != 1 or leaf[0].get("created_at") != leaf[0].get("updated_at"):
            return None
        leaf_stamp = _github_created_second(leaf[0].get("created_at"))
        if leaf_stamp is None or leaf_stamp <= accepted_time:
            return None
        producer_at = producer_source_at = leaf_stamp
    return producer_at, producer_source_at, transports, observed_marker_runs


def _observe_bound_marker_application(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    default_branch: str,
    basis: tuple[str, str, datetime, datetime],
    read: GitHubReader,
    read_recent: Callable[[str], tuple[Mapping[str, object], ...]],
    prefer_observed_original: bool = False,
    observed_successor: tuple[str, str] | None = None,
) -> tuple[ApplicationCompletion, tuple[int, ...]] | None:
    digest, ingress_stamp, ingress_at, accepted_at = basis
    if prefer_observed_original:
        # A continuation that uploaded nothing need not prove a second
        # mutation. The original producer owns its exact live Git effect.
        original = _application_job(
            repository,
            token,
            record.request_comment_id,
            record=record,
            read=read,
            accepted_decision_sha256=digest,
            issue_comments=issue_comments,
            current_revision=current_revision,
            marker_origin=(ingress_at, accepted_at, default_branch),
            marker_readback_only=True,
            marker_observed_successor=observed_successor,
        )
        effect = original.quality_obligation
        if effect is not None and effect.marker_effect_revision == effect.revision:
            return original, ()
    origin = _bound_marker_application_origin(
        repository,
        token,
        source=source,
        record=record,
        issue_comments=issue_comments,
        recent_comments=read_recent(ingress_stamp),
        earliest=ingress_at,
        accepted_time=accepted_at,
        read=read,
    )
    if origin is None:
        return None
    producer_at, producer_source_at, transports, observed_marker_runs = origin
    result = _application_job(
        repository,
        token,
        record.request_comment_id,
        record=record,
        read=read,
        accepted_decision_sha256=digest,
        issue_comments=issue_comments,
        current_revision=current_revision,
        marker_origin=(producer_at, producer_source_at, default_branch),
        marker_readback_only=True,
        marker_observed_successor=observed_successor,
        marker_original_origin=(ingress_at, accepted_at),
        observed_marker_runs=observed_marker_runs,
        transport_comment_ids=transports,
    )
    return result, transports


def _requalify_marker_called_predecessor(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    marker: MaterializationRequest,
    receipt: DevelopmentDispatchSource,
    evidence: Mapping[str, object],
    decisions: tuple[ApplicationDecisionRecord, ...],
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    default_branch: str,
    ingress_at: datetime,
    read: GitHubReader,
    read_recent: Callable[[str], tuple[Mapping[str, object], ...]],
) -> bool:
    """Reobserve the one sealed prior H and its original native Quality gate."""
    attempt_refs = evidence.get("attempts")
    predecessors = [
        item
        for item in decisions
        if item.request_comment_id == _positive_int(evidence.get("request_comment_id"))
    ]
    if (
        len(predecessors) != 1
        or not isinstance(attempt_refs, list)
        or not attempt_refs
        or any(
            not isinstance(row, Mapping)
            or row.get("outcome") != "PASS"
            or row.get("checkout_revision") != marker.base_sha
            or _positive_int(row.get("job_id")) is None
            for row in attempt_refs
        )
    ):
        return False
    predecessor = predecessors[0]
    previous = _fresh_marker_request(predecessor)
    if (
        previous is None
        or predecessor.request_comment_id >= record.request_comment_id
        or (predecessor.issue_number, predecessor.change) != (record.issue_number, record.change)
        or (previous.pr_number, previous.branch) != (marker.pr_number, marker.branch)
    ):
        return False
    previous_delta = _read_marker_delta(repository, token, previous)
    if previous_delta is None or not previous_delta.cleared:
        return False
    basis = _observed_accepted_ingress(repository, token, predecessor, issue_comments, read=read)
    if basis is None:
        return False
    digest, _, _, accepted_at = basis
    boundary = _development_planning_boundary(repository, token, receipt=receipt, read=read)
    if boundary is None or not accepted_at < boundary < ingress_at:
        return False
    prior_application = _observe_bound_marker_application(
        repository,
        token,
        source=source,
        record=predecessor,
        issue_comments=issue_comments,
        current_revision=current_revision,
        default_branch=default_branch,
        basis=basis,
        read=read,
        read_recent=read_recent,
    )
    if prior_application is None:
        return False
    saved, _ = prior_application
    obligation = saved.quality_obligation
    if (
        obligation is None
        or (obligation.revision, obligation.marker_effect_revision)
        != (marker.base_sha, marker.base_sha)
        or (obligation.branch, obligation.default_branch) != (marker.branch, default_branch)
        or obligation.forward_correction_comment_id is not None
    ):
        return False
    # Use the definition applicable to the original successor's authorization,
    # not an unrelated workflow that may be deployed now.
    blob = _quality_workflow_blob(repository, token, receipt.authorization_revision, read=read)
    if blob is None:
        return False
    gate = _development_quality_gate_id(
        repository, predecessor, digest, obligation.revision, obligation.branch, blob
    )
    expected = {
        "request_comment_id": predecessor.request_comment_id,
        "accepted_decision_sha256": digest,
        "revision": obligation.revision,
        "branch": obligation.branch,
        "workflow_blob": blob,
        "obligation_id": gate,
        "authorization_revision": receipt.authorization_revision,
        "attempts": attempt_refs,
    }
    return evidence == expected and _historical_development_verdict(
        repository,
        token,
        obligation=obligation,
        evidence=evidence,
        boundary=boundary,
        read=read,
    )


def _fresh_marker_settlement(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    decisions: tuple[ApplicationDecisionRecord, ...],
    issue_comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    observe_frontier: Callable[[], tuple[CurrentFrontier | None, bool]],
    publication_probe: ApplicationDecisionRecord | None,
    observed_successor: tuple[str, str] | None = None,
    read: GitHubReader,
    read_recent: Callable[[str], tuple[Mapping[str, object], ...]],
    publication_revision: str | None = None,
) -> _FreshMarkerSettlement | ApplicationCompletion | None:
    """Join immutable admission and exact current Git evidence before old transport reads."""
    candidates = [
        (record, marker)
        for record in decisions
        if record.issue_number == source.issue_number
        and (marker := _fresh_marker_request(record)) is not None
    ]
    if not candidates:
        return None
    try:
        frontier, qualified = observe_frontier()
        # The existing retained-publication probe below independently qualifies
        # the pre-publication frontier when its exact formal result already exists.
        if publication_probe is None:
            if not qualified or not isinstance(frontier, CurrentFrontier):
                return None
            candidates = [
                (record, marker)
                for record, marker in candidates
                if record.change == frontier.change
            ]
            in_frontier = [
                (record, marker)
                for record, marker in candidates
                if _belongs_to_current_frontier(record.request_comment_id, frontier)
            ]
            if in_frontier:
                candidates = in_frontier
        if not candidates:
            return None
        record, marker = max(candidates, key=lambda pair: pair[0].request_comment_id)
        if publication_probe is not None and (
            record.change != publication_probe.change
            or record.request_comment_id >= publication_probe.request_comment_id
        ):
            return None
        historical = isinstance(frontier, CurrentFrontier) and not _belongs_to_current_frontier(
            record.request_comment_id, frontier
        )
        basis = _observed_accepted_ingress(repository, token, record, issue_comments, read=read)
        if basis is None:
            return None
        _, ingress_stamp, ingress_at, accepted_at = basis
        repo = read(repository, token, "")
        default_branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
        if not isinstance(default_branch, str):
            return None
        application = _observe_bound_marker_application(
            repository,
            token,
            source=source,
            record=record,
            issue_comments=issue_comments,
            current_revision=current_revision,
            default_branch=default_branch,
            basis=basis,
            read=read,
            read_recent=read_recent,
            prefer_observed_original=historical or observed_successor is not None,
            observed_successor=observed_successor,
        )
        if application is None:
            return (
                None
                if historical
                else ApplicationCompletion(
                    "INVALID", "development-current-marker-readback-unqualified"
                )
            )
        result, transports = application
        obligation = result.quality_obligation
        if historical and (
            obligation is None
            or obligation.marker_effect_revision != obligation.revision
            or obligation.carrier_revision != (publication_revision or obligation.revision)
        ):
            return None  # Old uncertainty is not live physical evidence.
        if obligation is None:
            return result if transports else None
        receipt = _development_acceptance_source(
            repository,
            token,
            source=source,
            record=record,
            default_branch=obligation.default_branch,
            read=read,
            bound_to_source_time=True,
        )
        if receipt is None:
            return None
        delta = _read_marker_delta(repository, token, marker)
        if delta is None:
            return None
        document = json.loads(record.raw_worker_result)
        predecessor = _marker_called_predecessor(document)
        if predecessor is not None and (
            not delta.checked
            or not _requalify_marker_called_predecessor(
                repository,
                token,
                source=source,
                record=record,
                marker=marker,
                receipt=receipt,
                evidence=predecessor,
                decisions=decisions,
                issue_comments=issue_comments,
                current_revision=current_revision,
                default_branch=default_branch,
                ingress_at=ingress_at,
                read=read,
                read_recent=read_recent,
            )
        ):
            return ApplicationCompletion(
                "INVALID", "development-current-marker-predecessor-unqualified"
            )
        if delta.checked and predecessor is None:
            blob = _quality_workflow_blob(
                repository, token, receipt.authorization_revision, read=read
            )
            if (
                blob is None
                or _quality_workflow_blob(repository, token, marker.base_sha, read=read) != blob
            ):
                return None
            history = read_native_quality_history(
                repository,
                token,
                marker.base_sha,
                branch=marker.branch,
                workflow_blob=blob,
                verdict_before=accepted_at,
                read=read,
                log_read=_github_job_log,
            )
            if reduce_native_quality_attempts(history) != "PASS":
                return None
        # T owns its own obligation. Preserve earlier ACCEPTs as historical
        # records, not write grants or a claim that their effects settled.
        prior = [
            item
            for item in decisions
            if item != record
            and item.issue_number == source.issue_number
            and (item.role, item.action) == (source.role, source.action)
            and item.disposition == "ACCEPTED"
            and item.request_comment_id < record.request_comment_id
        ]
        for other in prior:
            if frontier is not None and not _belongs_to_current_frontier(
                other.request_comment_id, frontier
            ):
                continue
            if other.change != record.change:
                return None
            original = parse_effect_batch(
                other.raw_worker_result, source, authorized_change=other.change
            )
            if not _implementation_development_save(original):
                return None
            older = find_materialization_payload(
                json.loads(original.effects[0].payload_json), source
            )
            if older is None or (older.pr_number, older.branch) != (
                marker.pr_number,
                marker.branch,
            ):
                return None
            if older.base_sha == marker.base_sha:
                if _implementation_development_save(original, include_task_markers=False):
                    return None  # A different same-H owner is still a contender.
            elif older.base_sha in (obligation.revision, obligation.carrier_revision):
                return None  # Keep an earlier intent targeting today's head as a contender.
            # An older intent for a different immutable preimage cannot claim
            # this already verified non-force write. Retain its own history
            # without requiring its run, effect, or older Git evidence.
            comments = [
                row
                for row in issue_comments
                if is_github_actions_comment(row)
                and parse_application_decision(row.get("body")) == other
            ]
            if (
                len(comments) != 1
                or (stamp := _quality_time(comments[0].get("created_at"))) is None
                or stamp >= ingress_at
            ):
                return None
        return _FreshMarkerSettlement(record, receipt, result, ingress_stamp, delta)
    except (OSError, RuntimeError, ValueError, TypeError, LookupError):
        return None


def _review_reentry_intent(record: ApplicationDecisionRecord) -> bool:
    return (record.role, record.action) == ("reviewer", "review-openspec") or (
        record.role,
        record.action,
        record.result_kind,
    ) == ("executor", "implement-change", "spec-blocker")


def _bound_review_no_call_frontier(
    *,
    record: ApplicationDecisionRecord,
    proof: AcceptedPostEffectProof,
    artifact: ApplicationRecoveryArtifact,
    digest: str,
    obligation: Literal["FORMAL_RESULT", "SUCCESSOR"],
    ordinal: int,
) -> RecoveryProofResult | None:
    """Consume Application's positive typed no-call evidence for one effect."""
    if (record.role, record.action) != ("reviewer", "review-openspec") and not (
        (record.role, record.action, record.result_kind)
        == ("executor", "implement-change", "spec-blocker")
        and (obligation, ordinal) == ("FORMAL_RESULT", 0)
    ):
        return None
    frontier = proof.pending_frontier_proof
    witness = None if frontier is None else frontier.witness
    if (
        proof.disposition != "COMPLETE"
        or frontier is None
        or frontier.disposition != "NOT_APPLIED"
        or frontier.obligation != obligation
        or frontier.frontier_index != ordinal
        or not isinstance(witness, CompleteNeverCalledWitness)
        or witness.request_comment_id != record.request_comment_id
        or witness.target_index != ordinal
        or witness.accepted_decision_sha256 != digest
        or not witness.artifact_chain
        or witness.artifact_chain[0]
        != (artifact.run_id, artifact.run_attempt, artifact.artifact_id)
    ):
        return None
    return frontier


def _stale_review_never_published(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    proof: AcceptedPostEffectProof,
    artifact: ApplicationRecoveryArtifact,
    digest: str,
    current_revision: str,
    read: GitHubReader,
) -> bool:
    """Retire only an exact review whose first possible effect was never called.

    The accepted-effect DAG supplied the positive no-call witness. Reobserve
    that the exact current Reviewer still owns the Issue and that an exact
    input changed; unknown or a different route can't retire the occurrence.
    """
    if (
        _bound_review_no_call_frontier(
            record=record,
            proof=proof,
            artifact=artifact,
            digest=digest,
            obligation="FORMAL_RESULT",
            ordinal=0,
        )
        is None
    ):
        return False
    return _review_occurrence_is_stale(
        repository, token, record=record, current_revision=current_revision, read=read
    )


def _review_occurrence_is_stale(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    current_revision: str,
    read: GitHubReader,
    require_current_source: bool = True,
) -> bool:
    """Observe the exact old review inputs and actual current source route."""
    executor_handoff = (record.role, record.action, record.result_kind) == (
        "executor",
        "implement-change",
        "spec-blocker",
    )
    if (record.role, record.action) != ("reviewer", "review-openspec") and not executor_handoff:
        return False
    source = WorkerRequest(record.issue_number, record.role, record.action)
    worker = _application_worker_for_record(record, source)
    if worker is None:
        return False
    content = _semantic_evidence(worker.result_content)
    reviewed_default = reviewed_default_revision(content)
    reviewed_head = _carrier_review_revision(repository, worker.typed_result.result.evidence_ref)
    if (
        reviewed_head is None
        or reviewed_default not in (None, record.authorization_revision)
        or (executor_handoff and (reviewed_default is None or worker.requested_effects))
        or (reviewed_integration_tree(content) is not None and reviewed_default is None)
    ):
        return False
    # Direct reviews already bind D through the accepted exact revision;
    # a projected review must agree with the same D, not substitute a new one.
    reviewed_default = record.authorization_revision
    try:
        repo = read(repository, token, "")
        default_branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
        if not isinstance(default_branch, str) or not default_branch:
            return False
        ref = read(repository, token, f"git/ref/heads/{quote(default_branch, safe='/')}")
        target = ref.get("object") if isinstance(ref, Mapping) else None
        if (
            not isinstance(target, Mapping)
            or target.get("type") != "commit"
            or target.get("sha") != current_revision
        ):
            return False
        if reviewed_default == current_revision:
            # Same D alone doesn't pin H. Reuse the current Change carrier's
            # canonical, unique PR/ref qualification; a missing/ambiguous PR
            # is not affirmative head drift.
            current_head = _machine_carrier_head(
                repository=repository,
                token=token,
                source=source,
                change=record.change,
                default_branch=default_branch,
                current_revision=current_revision,
            )
            if current_head == reviewed_head:
                return False
        issue = read(repository, token, f"issues/{source.issue_number}")
        current = normalize_github_issue(issue) if isinstance(issue, Mapping) else None
        return (
            current is not None
            and current.authoritative
            and current.issue_number == source.issue_number
            and current.state == "open"
            and current.change == record.change
            and (not require_current_source or current.routing == (source.role, source.action))
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _review_application_occurrence(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
) -> tuple[str, ApplicationCompletion] | None:
    """Read only the causal native attempt of this exact accepted occurrence."""
    try:
        basis = _observed_accepted_ingress(
            repository,
            token,
            record,
            comments,
            read=read,
            refresh_acceptance=True,
        )
        if basis is None:
            return None
        digest, stamp, ingress_at, _accepted_at = basis
        recent = _paged_list(
            repository,
            token,
            "issues/comments?" + urlencode({"sort": "created", "direction": "asc", "since": stamp}),
            read=read,
        )
        transport_runs: list[tuple[Mapping[str, object], ...] | None] = []

        def discover(ids: tuple[int, ...]) -> tuple[Mapping[str, object], ...] | None:
            runs = _causal_application_runs(
                repository,
                token,
                ingress_at,
                titles={render_application_run_name(number): number for number in ids},
                read=read,
                refuse=lambda _: None,
            )
            transport_runs.append(runs)
            return runs

        transports = _continuation_transport_comment_ids(
            repository=repository,
            owner=repository.split("/", 1)[0],
            token=token,
            read=read,
            source=source,
            record=record,
            issue_comments=comments,
            recent_comments=recent,
            discover_runs=discover,
        )
        if transports is None or len(transports) > 1:
            return None
        outcome = _application_job(
            repository,
            token,
            record.request_comment_id,
            read=read,
            record=record,
            transport_comment_ids=transports,
            accepted_decision_sha256=digest,
            recent_comments=recent,
            current_revision=current_revision,
            issue_comments=comments,
            own_ingress_at=ingress_at,
            observed_marker_runs=transport_runs[0] if transport_runs else None,
        )
        return digest, outcome
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _observe_stale_unrouted_review_effect(
    repository: str,
    token: str,
    *,
    event: FormalLifecycleEvent,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
) -> UnroutedOpenSpecReviewObservation | None:
    """Observe one actual stale comment and its exact unentered successor."""
    if (
        not event.valid
        or event.comment_id is None
        or event.issue_number is None
        or event.change is None
        or (event.role, event.action) != ("reviewer", "review-openspec")
        or event.result_kind not in {"pass", "findings"}
    ):
        return None
    receipts = [row for row in comments if row.get("id") == event.comment_id]
    if len(receipts) != 1 or receipts[0].get("created_at") != receipts[0].get("updated_at"):
        return None
    receipt = receipts[0]
    body = receipt.get("body")
    if (
        not isinstance(body, str)
        or reviewed_default_revision(body, formal_receipt=True)
        not in (None, event.default_branch_revision)
        or (
            reviewed_integration_tree(body, formal_receipt=True) is not None
            and reviewed_default_revision(body, formal_receipt=True) is None
        )
        or receipt.get("issue_url")
        != github_repository_api_url(repository, f"issues/{event.issue_number}")
    ):
        return None
    source = WorkerRequest(event.issue_number, "reviewer", "review-openspec")
    records = [
        item
        for item in _application_decisions(comments)
        if (
            item.issue_number == event.issue_number
            and item.change == event.change
            and (item.role, item.action) == ("reviewer", "review-openspec")
            and item.result_kind == event.result_kind
            and item.disposition == "ACCEPTED"
            and item.authorization_revision == event.default_branch_revision
            and event.application_correlation
            == (
                f"application:{item.request_comment_id}:{item.issue_number}:"
                f"{item.change}:reviewer:review-openspec:{item.result_kind}:{item.authorization_revision}"
            )
        )
    ]
    if len(records) != 1:
        return None
    record = records[0]
    try:
        if not _review_occurrence_is_stale(
            repository,
            token,
            record=record,
            current_revision=current_revision,
            read=read,
            require_current_source=False,
        ):
            return None
        accepted = _review_application_occurrence(
            repository,
            token,
            source=source,
            record=record,
            comments=comments,
            current_revision=current_revision,
            read=read,
        )
        if accepted is None:
            return None
        digest, outcome = accepted
        if outcome.accepted_proof is None or not isinstance(
            outcome.recovery_artifact, ApplicationRecoveryArtifact
        ):
            return None
        frontier = _bound_review_no_call_frontier(
            record=record,
            proof=outcome.accepted_proof,
            artifact=outcome.recovery_artifact,
            digest=digest,
            obligation="SUCCESSOR",
            ordinal=1,
        )
        if frontier is None:
            return None
        current_receipt = read(repository, token, f"issues/comments/{event.comment_id}")
        if not isinstance(current_receipt, Mapping) or any(
            current_receipt.get(key) != receipt.get(key)
            for key in ("id", "body", "created_at", "updated_at", "issue_url")
        ):
            return None
        repo = read(repository, token, "")
        branch = repo.get("default_branch") if isinstance(repo, Mapping) else None
        if not isinstance(branch, str) or event.application_correlation is None:
            return None
        head = _machine_carrier_head(
            repository=repository,
            token=token,
            source=source,
            change=record.change,
            default_branch=branch,
            current_revision=current_revision,
        )
        return UnroutedOpenSpecReviewObservation(
            repository=repository,
            formal_comment_id=event.comment_id,
            formal_body_sha256=hashlib.sha256(body.encode()).hexdigest(),
            accepted_decision_sha256=digest,
            application_correlation=event.application_correlation,
            current_head=head,
            current_revision=current_revision,
            successor_proof=frontier,
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def observe_unrouted_openspec_review_for_qualification(
    repository: str,
    token: str,
    qualification: QualificationInput,
    *,
    comments: tuple[Mapping[str, object], ...],
    read: GitHubReader,
) -> QualificationInput:
    """Retry a nonqualified formal view using one exact Application-owned occurrence."""
    current = qualification.current_revision
    if (
        current is None
        or qualification.state != "open"
        or qualify_current_formal_consequence(qualification).qualified
    ):
        return qualification
    # Only the immediately adjacent Reviewers in the current formal suffix
    # can be a displaced occurrence. Don't search other transport history.
    reviews: list[FormalLifecycleEvent] = []
    for event in reversed(qualification.events):
        if not (
            event.valid
            and event.issue_number == qualification.issue_number
            and event.change == qualification.change
            and (event.role, event.action) == ("reviewer", "review-openspec")
            and event.result_kind in {"pass", "findings"}
        ):
            if reviews:
                break
            continue
        reviews.append(event)
    qualified = qualification
    observed_ids: set[int | None] = set()
    for event in reversed(reviews):
        if event.application_correlation == qualification.expected_application_correlation:
            continue
        observed = _observe_stale_unrouted_review_effect(
            repository, token, event=event, comments=comments, current_revision=current, read=read
        )
        if observed is None:
            continue
        with_review = bind_unrouted_openspec_review(qualified, observed, comments)
        if with_review is qualified:
            continue
        qualified = with_review
        observed_ids.add(event.comment_id)
        # The route may have exposed an older original Lead result; prove
        # only that newly relevant ancestry and retain it across observations.
        remaining = next(
            (
                item
                for item in reversed(qualification.events)
                if item.comment_id not in observed_ids
            ),
            None,
        )
        predecessor = None if remaining is None else remaining.default_branch_revision
        if (
            predecessor is not None
            and predecessor != current
            and (predecessor, current) not in qualified.authorization_ancestry
        ):
            ancestry = _authorization_ancestry(
                repository,
                token,
                authorization_revision=predecessor,
                current_revision=current,
                read=read,
            )
            if ancestry is not None:
                qualified = replace(
                    qualified, authorization_ancestry=(*qualified.authorization_ancestry, *ancestry)
                )
        if qualify_current_formal_consequence(qualified).qualified:
            return qualified
    return qualification


def _has_current_read_only_openspec_review(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    current_revision: str,
    read: GitHubReader,
) -> bool:
    """Admit reading the current review target, not persisting or settling an effect."""

    try:
        issue = read(repository, token, f"issues/{source.issue_number}")
        if not isinstance(issue, Mapping) or issue.get("state") != "open":
            return False
        comments = _paged_list(
            repository, token, f"issues/{source.issue_number}/comments", read=read
        )
        frontier, _ = _derive_frontier(
            repository=repository,
            token=token,
            source=source,
            current_issue=issue,
            issue_comments=comments,
            lifecycle_events=_paged_list(
                repository, token, f"issues/{source.issue_number}/timeline", read=read
            ),
            current_revision=current_revision,
            read=read,
        )
        return frontier is not None and not any(
            record.issue_number == source.issue_number
            and (record.role, record.action) == (source.role, source.action)
            and record.disposition == "ACCEPTED"
            and (
                _belongs_to_current_frontier(record.request_comment_id, frontier)
                or _accepted_intent_owns_frontier(record, frontier, source=source)
            )
            for record in _application_decisions(comments)
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def qualify_application_completion(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    current_revision: str,
    read: GitHubReader = _github_json,
    current_dispatch_request_comment_id: int | None = None,
    current_dispatch_issue_number: int | None = None,
    phase_a_request_comment_id: int | None = None,
    now: datetime | None = None,
    _publication_probe: ApplicationDecisionRecord | None = None,
    _ordinary_publication: tuple[str, str, DevelopmentDispatchSource] | None = None,
    _marker_continuation: tuple[ApplicationDecisionRecord, int, ApplicationContinuationRequest]
    | None = None,
    _require_current_marker: bool = False,
    _observe_current_marker: Callable[[str, str], None] | None = None,
) -> ApplicationCompletion:
    """Return one exhaustive consequence disposition from durable evidence."""

    current_time = datetime.now(UTC) if now is None else now.astimezone(UTC)
    owner = repository.split("/", 1)[0]
    since = (current_time - timedelta(days=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
    issue_comments = _paged_list(
        repository,
        token,
        f"issues/{source.issue_number}/comments?sort=created&direction=asc",
        read=read,
    )
    decisions = _application_decisions(issue_comments)
    issue = None
    lifecycle = None
    fresh_marker = None
    frontier_observation: tuple[CurrentFrontier | None, bool] | None = None
    observations: dict[str, tuple[Mapping[str, object], ...]] = {}

    def observe_frontier() -> tuple[CurrentFrontier | None, bool]:
        # Marker settlement and native completion use the same captured
        # Issue/comments/timeline/default, not a new publication observation.
        nonlocal frontier_observation
        if frontier_observation is None:
            frontier_observation = _derive_frontier(
                repository=repository,
                token=token,
                source=source,
                current_issue=cast(Mapping[str, object], issue),
                issue_comments=issue_comments,
                lifecycle_events=cast(tuple[Mapping[str, object], ...], lifecycle),
                current_revision=current_revision,
                read=read,
            )
        return frontier_observation

    def read_recent(boundary: str) -> tuple[Mapping[str, object], ...]:
        if boundary not in observations:
            query = urlencode({"sort": "created", "direction": "asc", "since": boundary})
            observations[boundary] = _paged_list(
                repository,
                token,
                f"issues/comments?{query}",
                read=read,
            )
        return observations[boundary]

    if _publication_probe is not None and (
        decisions.count(_publication_probe) != 1
        or _publication_probe.disposition != "ACCEPTED"
        or _accepted_decision_sha256(_publication_probe, issue_comments) is None
    ):
        return ApplicationCompletion("INVALID", "development-publication-owner-unqualified")
    publication_comments = issue_comments
    publication_cutoff: int | None = None
    publication_cutoff_at: datetime | None = None
    retained_successor: tuple[str, str] | None = None
    if _publication_probe is not None:
        issue = read(repository, token, f"issues/{source.issue_number}")
        if not isinstance(issue, Mapping):
            return ApplicationCompletion("INVALID", "development-publication-owner-unqualified")
        lifecycle = _paged_list(
            repository,
            token,
            f"issues/{source.issue_number}/timeline",
            read=read,
        )
        issue_state = normalize_github_issue(issue)
        route = None if issue_state is None else issue_state.routing
        projection = json.loads(_publication_probe.raw_worker_result)
        delivery = (
            projection.get("_native_implementation_delivery")
            if isinstance(projection, dict)
            else None
        )
        if route is None or not isinstance(delivery, Mapping):
            return ApplicationCompletion("INVALID", "development-publication-owner-unqualified")
        expected = (
            f"application:{_publication_probe.request_comment_id}:{source.issue_number}:"
            f"{_publication_probe.change}:{source.role}:{source.action}:"
            f"{_publication_probe.result_kind}:"
        )
        formal_results = [
            event
            for item in issue_comments
            if (event := parse_formal_result(item, current_revision=current_revision)) is not None
            and isinstance(event.application_correlation, str)
            and event.application_correlation.startswith(expected)
        ]
        if formal_results:
            if (
                len(formal_results) != 1
                or not formal_results[0].valid
                or formal_results[0].revision != delivery.get("revision")
            ):
                return ApplicationCompletion(
                    "INVALID", "development-publication-formal-unqualified"
                )
            observed_result = formal_results[0]
            known = [
                item for item in issue_comments if item.get("id") == observed_result.comment_id
            ]
            if (
                len(known) != 1
                or known[0].get("created_at") != known[0].get("updated_at")
                or not _native_delivery_formal_matches(delivery, known[0].get("body"))
            ):
                return ApplicationCompletion(
                    "INVALID", "development-publication-formal-unqualified"
                )
            actual_frontier, actual_qualified = _derive_frontier(
                repository=repository,
                token=token,
                source=WorkerRequest(source.issue_number, *route),
                current_issue=issue,
                issue_comments=issue_comments,
                lifecycle_events=lifecycle,
                current_revision=current_revision,
                read=read,
            )
            worker = _application_worker_for_record(_publication_probe, source)
            ancestry = _authorization_ancestry(
                repository,
                token,
                authorization_revision=_publication_probe.authorization_revision,
                current_revision=current_revision,
                read=read,
            )
            already_observed = (
                actual_qualified
                and actual_frontier is not None
                and (actual_frontier.event == observed_result)
            )
            pending = (
                not already_observed
                and route == (source.role, source.action)
                and worker is not None
                and ancestry is not None
                and _formal_consequence(
                    repository=repository,
                    token=token,
                    source=source,
                    record=_publication_probe,
                    worker=worker,
                    issue_comments=issue_comments,
                    lifecycle_events=lifecycle,
                    current_issue=issue,
                    current_revision=current_revision,
                    read=read,
                    mode="pending",
                    authorization_ancestry=ancestry,
                )
            )
            qualifier = build_qualification_input(
                issue_number=source.issue_number,
                change=_publication_probe.change,
                state="open",
                current_routing=route,
                comments=issue_comments,
                current_revision=current_revision,
                lifecycle_events=lifecycle,
            )
            if (
                not (already_observed or pending)
                or len(qualifier.events) < 2
                or qualifier.events[-1] != observed_result
                or observed_result.comment_id is None
            ):
                return ApplicationCompletion(
                    "INVALID", "development-publication-formal-unqualified"
                )
            # Observe the exact previously accepted interval before the
            # canonical formal result. This view does not supply fresh authority.
            predecessor = qualifier.events[-2]
            if not predecessor.valid or predecessor.successor != (source.role, source.action):
                return ApplicationCompletion(
                    "INVALID", "development-publication-formal-unqualified"
                )
            if actual_frontier is None:
                retained_frontier = CurrentFrontier(
                    source.issue_number,
                    _publication_probe.change,
                    (source.role, source.action),
                    predecessor,
                    QualificationDecision(
                        ObservationProvenance.QUALIFIED,
                        "already-observed-accepted-publication-predecessor",
                        predecessor,
                    ),
                )
            else:
                retained_frontier = replace(
                    actual_frontier, event=predecessor, current_routing=(source.role, source.action)
                )
            frontier_observation = (retained_frontier, True)
            retained_successor = route if already_observed else None
            publication_cutoff = observed_result.comment_id
            publication_cutoff_at = _quality_time(_comment_time(known[0]))
            publication_comments = tuple(
                item for item in issue_comments if item.get("id") != observed_result.comment_id
            )

    publication_revision = None if _ordinary_publication is None else _ordinary_publication[0]
    if _publication_probe is not None:
        document = json.loads(_publication_probe.raw_worker_result)
        claimed = (
            document.get("_native_implementation_delivery")
            if isinstance(document, Mapping)
            else None
        )
        claimed_quality = claimed.get("quality") if isinstance(claimed, Mapping) else None
        if isinstance(claimed_quality, Mapping) and "request_comment_id" not in claimed_quality:
            publication_revision = (
                cast(str, claimed.get("revision")) if isinstance(claimed, Mapping) else None
            )

    if (
        (source.role, source.action) == ("executor", "implement-change")
        and _marker_continuation is None
        and any(
            record.issue_number == source.issue_number and _fresh_marker_request(record) is not None
            for record in decisions
        )
    ):
        if issue is None:
            issue = read(repository, token, f"issues/{source.issue_number}")
        if isinstance(issue, Mapping):
            if lifecycle is None:
                lifecycle = _paged_list(
                    repository,
                    token,
                    f"issues/{source.issue_number}/timeline",
                    read=read,
                )
            fresh_marker = _fresh_marker_settlement(
                repository,
                token,
                source=source,
                decisions=decisions,
                issue_comments=issue_comments,
                current_revision=current_revision,
                observe_frontier=observe_frontier,
                publication_probe=_publication_probe,
                observed_successor=retained_successor,
                publication_revision=publication_revision,
                read=read,
                read_recent=read_recent,
            )
    if isinstance(fresh_marker, _FreshMarkerSettlement) and _observe_current_marker is not None:
        observed_gate = fresh_marker.result.quality_obligation
        if observed_gate is not None and observed_gate.revision == observed_gate.carrier_revision:
            _observe_current_marker(observed_gate.revision, observed_gate.branch)
    if isinstance(fresh_marker, ApplicationCompletion):
        return fresh_marker
    if _require_current_marker and fresh_marker is None:
        return ApplicationCompletion("INVALID", "development-current-marker-readback-unqualified")
    historical_marker = (
        fresh_marker is not None
        and (current_frontier := observe_frontier()[0]) is not None
        and not _belongs_to_current_frontier(
            fresh_marker.record.request_comment_id, current_frontier
        )
    )
    ordinary_marker = (
        fresh_marker
        if historical_marker
        and publication_revision is not None
        and fresh_marker is not None
        and _positive_int(fresh_marker.result.job_id) is not None
        else None
    )
    if fresh_marker is not None:
        since = fresh_marker.ingress_at
    # Recovery lineage can cross midnight and Runtime shards. Keep the global
    # observation window open from the current ACCEPTED intent, even when the
    # intent is older than the ordinary 30-day ingress lookback.
    earliest_acceptance: str | None = None
    for comment in issue_comments if fresh_marker is None or historical_marker else ():
        if not is_github_actions_comment(comment):
            continue
        record = parse_application_decision(comment.get("body"))
        if (
            record is not None
            and record.disposition == "ACCEPTED"
            and (record.issue_number, record.role, record.action)
            == (source.issue_number, source.role, source.action)
        ):
            observed_at = _comment_time(comment)
            if observed_at is not None:
                since = min(since, observed_at)
                earliest_acceptance = min(earliest_acceptance or observed_at, observed_at)
    if earliest_acceptance is not None and (source.role, source.action) == (
        "executor",
        "implement-change",
    ):
        # If an exact review anchors the accepted interval, the global
        # ingress sample must include events between that review and ACCEPT.
        # Use the nearest preceding attributed PASS, not a new fixed horizon.
        boundary = max(
            (
                stamp
                for comment in issue_comments
                if (stamp := _comment_time(comment)) is not None
                and stamp < earliest_acceptance
                and (event := parse_formal_result(comment, current_revision=current_revision))
                is not None
                and event.valid
                and event.issue_number == source.issue_number
                and (event.role, event.action, event.result_kind)
                == ("reviewer", "review-openspec", "pass")
            ),
            default=earliest_acceptance,
        )
        since = min(since, boundary)
    runtime_comments: tuple[Mapping[str, object], ...] = ()
    if current_dispatch_request_comment_id is not None:
        runtime_issue_number = _positive_int(current_dispatch_issue_number)
        current_request_id = _positive_int(current_dispatch_request_comment_id)
        if runtime_issue_number is None or current_request_id is None:
            return ApplicationCompletion(
                "INVALID",
                "application-completion-carrier-history-unavailable",
            )
        try:
            runtime_comments = _runtime_shard_comments(
                repository,
                token,
                runtime_shard_issue_number=runtime_issue_number,
                source_issue_number=source.issue_number,
                source_issue_comments=issue_comments,
                read=read,
            )
        except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            return ApplicationCompletion(
                "INVALID",
                "application-completion-carrier-history-unavailable",
            )
        current_request_comments = []
        for comment in runtime_comments:
            body = comment.get("body")
            if (
                _positive_int(comment.get("id")) == current_request_id
                and isinstance(body, str)
                and parse_dispatch_request(body) is not None
            ):
                current_request_comments.append(comment)
        if len(current_request_comments) != 1:
            return ApplicationCompletion(
                "INVALID",
                "application-completion-carrier-history-incomplete",
            )
    # A settled prior effect cannot create another owner. The complete live
    # shard retains current contenders; the Issue ledger identifies older
    # Apply sources in the fold. A queued older ingress cannot write before
    # the serialized Apply job, and an external Carrier requires an ACCEPT
    # on that same Issue. This does not infer any other writer exclusion.
    if (
        historical_marker
        and fresh_marker is not None
        and current_dispatch_request_comment_id is not None
        and current_dispatch_issue_number is not None
        and (marker_gate := fresh_marker.result.quality_obligation) is not None
        and marker_gate.apply_definition_unchanged
    ):
        if not isinstance(issue, Mapping) or not _issue_comment_census_matches(
            issue, issue_comments
        ):
            return ApplicationCompletion(
                "INVALID", "application-completion-current-issue-unavailable"
            )
        runtime_issue = (
            issue
            if current_dispatch_issue_number == source.issue_number
            else read(repository, token, f"issues/{current_dispatch_issue_number}")
        )
        if not isinstance(runtime_issue, Mapping) or not _issue_comment_census_matches(
            runtime_issue, runtime_comments, expected_number=current_dispatch_issue_number
        ):
            return ApplicationCompletion(
                "INVALID", "application-completion-carrier-history-incomplete"
            )
        linked_ids = {_positive_int(row.get("id")) for row in runtime_comments}
        linked: list[Mapping[str, object]] = []
        for record in decisions:
            identifier = record.request_comment_id
            if (
                record.issue_number != source.issue_number
                or record.change != fresh_marker.record.change
                or identifier < fresh_marker.record.request_comment_id
                or identifier in linked_ids
            ):
                continue
            ingress = read(repository, token, f"issues/comments/{identifier}")
            if (
                not isinstance(ingress, Mapping)
                or not github_original_request_matches(ingress, record, repository)
                or ingress.get("created_at") != ingress.get("updated_at")
            ):
                return ApplicationCompletion(
                    "INVALID", "application-completion-carrier-history-incomplete"
                )
            linked_ids.add(identifier)
            linked.append(ingress)
        recent = (*runtime_comments, *linked)
        observations[since] = recent
    else:
        recent = read_recent(since)
    if current_dispatch_request_comment_id is None:
        runtime_comments = recent
    if ordinary_marker is not None:
        # Keep neither the old ACCEPT nor its pre-publication route as an input
        # to current eligibility. The exact physical observation is still retained.
        fresh_marker = None
    relevant_decisions = [
        record
        for record in decisions
        if record.issue_number == source.issue_number
        and record.role == source.role
        and record.action == source.action
        and (
            fresh_marker is None
            or record.request_comment_id >= fresh_marker.record.request_comment_id
        )
    ]
    candidates: dict[int, _IngressCandidate] = {}
    other_role_candidates: dict[int, tuple[WorkerRequest, _IngressCandidate]] = {}
    invalid_request_ids: set[int] = set()
    ingress_created_at: dict[int, str | None] = {}
    unbound_request_ids: set[int] = set()
    # The raw wire deliberately permits omission of the source identity.
    # A machine decision on its actual Issue can identify such a transport as
    # historical/foreign, but only the complete local decision read owns
    # current-source acceptance. Do not recreate an authorization envelope.
    observed_decisions: dict[int, list[tuple[ApplicationDecisionRecord, bool]]] = {}
    conflicting_decision_ids: set[int] = set()
    for comment in recent:
        if not is_github_actions_comment(comment):
            continue
        record = parse_application_decision(comment.get("body"))
        if record is not None:
            observed_decisions.setdefault(record.request_comment_id, []).append(
                (
                    record,
                    _positive_int(comment.get("id")) is not None
                    and comment.get("issue_url")
                    == github_repository_api_url(repository, f"issues/{record.issue_number}"),
                )
            )
    # Phase A has independently qualified its native dispatch source. Exclude
    # only that in-flight ingress, not other live or unqualified transports.
    own: object = None
    if phase_a_request_comment_id is not None:
        own_id = _positive_int(phase_a_request_comment_id)
        shard_id = _positive_int(current_dispatch_issue_number)
        own_shard = [item for item in runtime_comments if item.get("id") == own_id]
        own_global = [item for item in recent if item.get("id") == own_id]
        if (
            own_id is None
            or shard_id is None
            or current_dispatch_request_comment_id is None
            or own_id == current_dispatch_request_comment_id
            or len(own_shard) != 1
            or len(own_global) != 1
            or own_id in observed_decisions
            or any(record.request_comment_id == own_id for record in decisions)
        ):
            return ApplicationCompletion("INVALID", "application-completion-phase-a-source-invalid")
        own = read(repository, token, f"issues/comments/{own_id}")
        if (
            not isinstance(own, Mapping)
            or own.get("id") != own_id
            or own.get("issue_url") != github_repository_api_url(repository, f"issues/{shard_id}")
            or own.get("updated_at") != own.get("created_at")
            or _quality_time(own.get("created_at")) is None
            or not isinstance(own.get("body"), str)
            or cast(str, own["body"]).splitlines()[:1]
            not in (["WORKER_RESULT"], ["EFFECT_REQUEST"])
            or not _trusted_connector_comment(own, owner)
            or any(
                not _trusted_connector_comment(item, owner)
                or any(
                    item.get(key) != own.get(key)
                    for key in ("id", "body", "issue_url", "created_at", "updated_at")
                )
                for item in (*own_shard, *own_global)
            )
        ):
            return ApplicationCompletion("INVALID", "application-completion-phase-a-source-invalid")

    for comment in (*recent, *issue_comments):
        if fresh_marker is not None and (
            (stamp := _comment_time(comment)) is not None and stamp < since
        ):
            continue
        if (
            phase_a_request_comment_id is not None
            and comment.get("id") == phase_a_request_comment_id
        ):
            continue
        if not _trusted_connector_comment(comment, owner):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        marker = body.splitlines()[:1]
        if marker not in (["EFFECT_REQUEST"], ["WORKER_RESULT"]):
            continue
        comment_id = _positive_int(comment.get("id"))
        if comment_id is None:
            invalid_request_ids.add(-1)
            continue
        ingress_created_at[comment_id] = _comment_time(comment)

        # Normalize physical ingress into the same source filter and reducer.
        # Native raw claims are hints only; the persisted decision (if any)
        # owns source authority. An unbound live transport cannot prove NONE.
        if marker == ["WORKER_RESULT"]:
            request = None
            legacy_source_hint = None
            encoded_source_identity = None
            observed = observed_decisions.get(comment_id, [])
            local = [record for record in decisions if record.request_comment_id == comment_id]
            if observed and (
                len(observed) != 1
                or not observed[0][1]
                or (
                    (local or observed[0][0].issue_number == source.issue_number)
                    and local != [observed[0][0]]
                )
            ):
                invalid_request_ids.add(comment_id)
                if local:
                    conflicting_decision_ids.add(comment_id)
                continue
            if len(local) > 1:
                invalid_request_ids.add(comment_id)
                conflicting_decision_ids.add(comment_id)
                continue
            record = local[0] if local else observed[0][0] if observed else None
            try:
                source_hint = (
                    WorkerRequest(record.issue_number, record.role, record.action)
                    if record is not None
                    else _claimed_source(body.partition("\n")[2])
                )
            except ValueError:
                source_hint = None
            if source_hint != source:
                if record is None:
                    # A worker's claimed foreign source cannot exclude a live
                    # or not-yet-visible Application from observation.
                    source_hint = None
                elif not github_original_request_matches(comment, record, repository):
                    invalid_request_ids.add(comment_id)
                    continue
        else:
            source_hint = _effect_request_source_hint(body)
            legacy_source_hint = _legacy_raw_source_hint(body)
            encoded_source_identity = _legacy_encoded_source_identity(body)
            try:
                request = parse_application_request(body)
            except ValueError:
                request = None
        # Explicitly attributed legacy transports for another role on the
        # same Issue are not unbound. Keep their identity so a qualified
        # cross-role review interval can reuse the same reducer for them.
        hinted = source_hint or legacy_source_hint
        if hinted is not None and hinted != source and hinted.issue_number == source.issue_number:
            foreign = (
                hinted,
                _IngressCandidate(
                    request_comment_id=comment_id,
                    body=body,
                    created_at=_comment_time(comment),
                    authorization_revision=None
                    if request is None
                    else request.authorization_revision,
                    request=request,
                ),
            )
            observed_foreign = other_role_candidates.get(comment_id)
            if observed_foreign is not None and observed_foreign != foreign:
                invalid_request_ids.add(comment_id)
                other_role_candidates.pop(comment_id, None)
            elif comment_id not in invalid_request_ids:
                other_role_candidates[comment_id] = foreign
            continue
        source_bound = False
        if source_hint is not None:
            if source_hint != source:
                continue
            source_bound = True
        elif legacy_source_hint is not None:
            if legacy_source_hint != source:
                continue
            source_bound = True
        elif request is not None and request.dispatch_correlation is not None:
            if not _effect_request_matches_source(
                repository=repository,
                source=source,
                body=body,
                request=request,
            ):
                continue
            source_bound = True
        elif request is not None:
            # A semantic-only payload is safe only when the machine-owned
            # envelope carries the one opaque dispatch correlation.  Without
            # that binding, the application cannot prove which exact ingress
            # selected the current frontier and must not guess.
            invalid_request_ids.add(comment_id)
            continue
        elif encoded_source_identity is not None:
            # This is only a historical source filter.  It never authorizes
            # an effect: an exact current-source identity remains subject to
            # the normal application-run/ACCEPT classifier below.
            if encoded_source_identity != (source.issue_number, source.action):
                continue
            source_bound = True
        elif not source_bound:
            # No source identity is established.  Keep the transport separate
            # from current-source evidence so terminal historical noise can
            # retire naturally, while a live/unknown exact Application run
            # still prevents semantic redispatch below.
            unbound_request_ids.add(comment_id)
            continue
        try:
            authorization_revision = None if request is None else request.authorization_revision
        except AttributeError:
            authorization_revision = None
        previous = candidates.get(comment_id)
        candidate = _IngressCandidate(
            request_comment_id=comment_id,
            body=body,
            created_at=_comment_time(comment),
            authorization_revision=authorization_revision,
            request=request,
        )
        if previous is not None and previous != candidate:
            invalid_request_ids.add(comment_id)
            candidates.pop(comment_id, None)
        elif comment_id not in invalid_request_ids:
            candidates[comment_id] = candidate

    if issue is None:
        issue = read(repository, token, f"issues/{source.issue_number}")
    if not isinstance(issue, Mapping):
        return ApplicationCompletion("INVALID", "application-completion-current-issue-unavailable")
    if lifecycle is None:
        lifecycle = _paged_list(
            repository,
            token,
            f"issues/{source.issue_number}/timeline",
            read=read,
        )

    historical_archive = None
    historical_observation = normalize_github_issue(cast(Mapping[str, object], issue))
    if historical_observation is not None and historical_observation.change != "unset":
        historical_archive = qualify_historical_archive_successor(
            repository,
            token,
            issue_number=source.issue_number,
            change=historical_observation.change,
            comments=issue_comments,
            current_revision=current_revision,
            read=read,
            current_routing=historical_observation.routing,
        )

    # One accepted-source proof owner for unqualified, predecessor and
    # current frontiers. Reconstruct the continuation transport from this
    # invocation's fresh sources; never memoize an earlier wake's proof.
    def accepted_state(
        accepted_record: ApplicationDecisionRecord,
        accepted_source: WorkerRequest,
        historical_correction: HistoricalCorrectionObservation | None = None,
    ) -> ApplicationCompletion:
        if accepted_record == _publication_probe:
            # This read-only proof is requested by the original Application.
            # It observes historical dependencies of its own Effect, not its
            # executing job or permission to apply a missing Effect.
            return ApplicationCompletion(
                "RESUMABLE",
                "development-publication-observation",
                request_comment_id=accepted_record.request_comment_id,
            )
        if fresh_marker is not None and accepted_record == fresh_marker.record:
            return fresh_marker.result

        ingress_at = (
            None
            if fresh_marker is None
            else _github_created_second(ingress_created_at.get(accepted_record.request_comment_id))
        )

        def observe_continuations() -> tuple[int, ...] | None:
            # An incomplete live transport matters only if formal effects have
            # not already settled the owner. Use the existing chain verdict.
            if fresh_marker is not None and ingress_at is None:
                return None
            return _continuation_transport_comment_ids(
                repository=repository,
                owner=owner,
                token=token,
                read=read,
                source=accepted_source,
                record=accepted_record,
                issue_comments=issue_comments,
                recent_comments=recent,
            )

        marker_continuation = None
        if _marker_continuation is not None and accepted_record == _marker_continuation[0]:
            _, trigger, wire = _marker_continuation
            if (
                _accepted_marker_request(accepted_record) is None
                or observe_continuations() != (trigger,)
                or not _continuation_matches_accepted_decision(
                    repository,
                    wire,
                    accepted_record,
                    _accepted_decision_sha256(accepted_record, issue_comments) or "",
                )
            ):
                return ApplicationCompletion(
                    "INVALID", "application-completion-marker-continuation-unqualified"
                )
            # Observe the immutable predecessor, never the executing continuation job.
            transports: tuple[int, ...] | Callable[[], tuple[int, ...] | None] | None = ()
            marker_continuation = (trigger, wire, current_revision)
        else:
            transports = (
                observe_continuations if fresh_marker is not None else observe_continuations()
            )
        carrier_comments = runtime_comments
        if _accepted_marker_request(accepted_record) is not None:
            carrier_comments = recent
        elif (accepted_source.role, accepted_source.action) == (
            "executor",
            "merge-implementation-pr",
        ):
            digest = _accepted_decision_sha256(accepted_record, issue_comments)
            # Reuse this occurrence's global read; add only the shard(s)
            # that carry an exact report for the immutable ACCEPT. The
            # handoff below checks its exact Plan and original Grant.
            report_shards = {
                row.get("issue_url")
                for row in recent
                if _trusted_connector_comment(row, owner)
                and (report := parse_carrier_outcome_report(row.get("body"))) is not None
                and (
                    report.repository,
                    report.issue_number,
                    report.request_comment_id,
                    report.accepted_decision_sha256,
                )
                == (
                    repository,
                    accepted_record.issue_number,
                    accepted_record.request_comment_id,
                    digest,
                )
                and isinstance(row.get("issue_url"), str)
            }
            if report_shards:
                carrier_comments = tuple(
                    row
                    for row in recent
                    if isinstance(url := row.get("issue_url"), str) and url in report_shards
                )
        return _accepted_application_state(
            repository=repository,
            token=token,
            source=accepted_source,
            record=accepted_record,
            issue_comments=issue_comments,
            lifecycle_events=lifecycle,
            current_issue=cast(Mapping[str, object], issue),
            current_revision=current_revision,
            read=read,
            recent_comments=carrier_comments,
            current_dispatch_request_comment_id=current_dispatch_request_comment_id,
            historical_correction=historical_correction,
            historical_archive=historical_archive,
            continuation_transport_comment_ids=transports,
            marker_continuation=marker_continuation,
            own_ingress_at=ingress_at,
        )

    frontier, frontier_qualified = observe_frontier()

    if fresh_marker is not None and (
        not frontier_qualified or frontier is None or fresh_marker.record.change != frontier.change
    ):
        return ApplicationCompletion("INVALID", "development-current-marker-frontier-unqualified")

    if not frontier_qualified:
        # A durable ACCEPTED intent is the source of truth for its immutable
        # application job.  A legacy/unqualified ACTION_RESULT may leave the
        # current Issue route unchanged while making the formal frontier
        # temporarily unqualifiable.  In that narrow case, resume only one
        # accepted intent whose exact source and Change still match the fresh
        # open Issue.  The existing accepted-intent owner performs ancestry,
        # durable consequence, and exact application-run checks; ambiguity or
        # missing evidence still fails closed.
        observation = normalize_github_issue(cast(Mapping[str, object], issue))
        current_accepted = tuple(
            record
            for record in _application_decisions(issue_comments)
            if record.disposition == "ACCEPTED"
            and observation is not None
            and (record.issue_number, record.role, record.action, record.change)
            == (source.issue_number, source.role, source.action, observation.change)
        )
        if (
            observation is not None
            and observation.authoritative
            and observation.state == "open"
            and observation.issue_number == source.issue_number
            and observation.routing == (source.role, source.action)
            and len(current_accepted) == 1
            and current_accepted[0].request_comment_id not in conflicting_decision_ids
        ):
            resumed = accepted_state(current_accepted[0], source)
            if resumed.state != "NONE":
                return resumed
        elif len(current_accepted) > 1:
            return ApplicationCompletion(
                "AMBIGUOUS",
                "application-completion-invalid-frontier-accepted-intents-ambiguous",
            )
        return ApplicationCompletion("INVALID", "application-completion-current-frontier-invalid")

    def observe_accepted_review(review: ApplicationDecisionRecord) -> ApplicationCompletion:
        # accepted_state has selected the latest trusted continuation leaf
        # (if any) and qualified its exact application occurrence. A bare
        # initial run does not prove there is no competing/successor attempt.
        completion = accepted_state(review, source)
        proof = completion.accepted_proof
        artifact = completion.recovery_artifact
        digest = completion.accepted_decision_sha256
        if (
            (review.issue_number, review.role, review.action)
            == (source.issue_number, source.role, source.action)
            and completion.accepted_record == review
            and proof is not None
            and isinstance(artifact, ApplicationRecoveryArtifact)
            and digest is not None
            and _stale_review_never_published(
                repository,
                token,
                record=review,
                proof=proof,
                artifact=artifact,
                digest=digest,
                current_revision=current_revision,
                read=read,
            )
        ):
            return ApplicationCompletion(
                "ABORTED",
                "application-completion-stale-review-never-published",
                request_comment_id=review.request_comment_id,
            )
        return completion

    qualified_decision_events: dict[int, list[tuple[ApplicationDecisionRecord, str | None]]] = {}
    for comment in issue_comments:
        if not is_github_actions_comment(comment):
            continue
        record = parse_application_decision(comment.get("body"))
        if record is None:
            continue
        qualified_decision_events.setdefault(record.request_comment_id, []).append(
            (record, _comment_time(comment))
        )
    decisions_by_request = {
        request_id: tuple(record for record, _ in events)
        for request_id, events in qualified_decision_events.items()
    }
    # An ordering timestamp belongs to exactly one provenance-qualified Actions
    # decision event. Copies from other actors, duplicate/contradictory Actions
    # decisions, and missing timestamps cannot authorize predecessor retirement.
    decision_created_at = {
        request_id: events[0][1] if len(events) == 1 else None
        for request_id, events in qualified_decision_events.items()
    }

    # An unbound transport cannot own this source, but it is not safe to erase
    # it from observation.  A terminal exact application run with no ACCEPT is
    # inert history; a live, missing, or contradictory run remains unresolved
    # and blocks redispatch without becoming current-source authority.
    accepted_request_ids = {
        request_id
        for request_id, records in decisions_by_request.items()
        if any(record.disposition == "ACCEPTED" for record in records)
    }
    unbound_request_ids.difference_update(accepted_request_ids)
    if not _unbound_applications_are_terminal(
        repository,
        token,
        unbound_request_ids,
        ingress_seconds=(
            _unbound_ingress_seconds(
                repository, owner, unbound_request_ids, chain(recent, issue_comments)
            )
            if len(unbound_request_ids) > 2
            else None
        ),
        read=read,
    ):
        return ApplicationCompletion(
            "INVALID",
            "application-completion-unbound-transport-unresolved",
        )

    # A successor wake observes the frontier's canonical correlation, not the
    # predecessor's old Role/Action labels. Reconcile that exact accepted
    # intent before admitting a new effect. An already observed publication
    # borrows this earlier frontier only for read-only evidence; its old
    # owner cannot be required to be current at the actual successor route.
    frontier_owner_decisions = _frontier_application_decisions(decisions, frontier)
    if len(frontier_owner_decisions) > 1:
        return ApplicationCompletion(
            "AMBIGUOUS",
            "application-completion-frontier-owner-ambiguous",
        )
    if frontier_owner_decisions:
        frontier_owner = frontier_owner_decisions[0]
        if frontier_owner.request_comment_id in conflicting_decision_ids:
            return ApplicationCompletion(
                "INVALID", "application-completion-preaccept-evidence-unknown"
            )
        if frontier_owner.disposition != "ACCEPTED":
            return ApplicationCompletion(
                "INVALID",
                "application-completion-consequence-without-acceptance",
                request_comment_id=frontier_owner.request_comment_id,
            )
        try:
            frontier_source = WorkerRequest(
                frontier_owner.issue_number,
                frontier_owner.role,
                frontier_owner.action,
            )
        except (TypeError, ValueError):
            return ApplicationCompletion(
                "INVALID",
                "application-completion-frontier-owner-invalid",
                request_comment_id=frontier_owner.request_comment_id,
            )
        historical_coordination = (
            retained_successor is not None
            and frontier is not None
            and isinstance(frontier.event, FormalLifecycleEvent)
            and _qualified_scope_coordination_worker(
                repository,
                token,
                frontier=frontier,
                event=frontier.event,
                comments=publication_comments,
                current_revision=current_revision,
                read=read,
            )
            is not None
        )
        if not historical_coordination:
            frontier_completion = accepted_state(frontier_owner, frontier_source)
            if frontier_completion.state != "COMPLETE":
                return frontier_completion

    # Formal effect ownership ends at the latest consequence. The evidence
    # interval for a not-yet-delivered development scope may start earlier.
    evidence_frontier = frontier
    coordination: dict[int, FormalLifecycleEvent] = {}
    scope_started_at: datetime | None = None
    scope_renewal: tuple[FormalLifecycleEvent, FormalLifecycleEvent] | None = None
    marker_scope_only = False
    recovery_scope_only = False
    if (
        (source.role, source.action) == ("executor", "implement-change")
        and frontier is not None
        and isinstance(frontier.event, FormalLifecycleEvent)
        and _scope_non_delivery_recurrence(frontier.event)
    ):
        qualification = build_qualification_input(
            issue_number=source.issue_number,
            change=frontier.change,
            state="open",
            current_routing=frontier.current_routing,
            comments=publication_comments,
            current_revision=current_revision,
            lifecycle_events=lifecycle,
        )
        progress = _last_scope_progress_index(qualification.events)
        if progress is not None and qualification.events[-1] == frontier.event:
            anchor = qualification.events[progress]
            earlier = replace(frontier, event=anchor)
            recurrences = qualification.events[progress + 1 :]
            owners_by_event = [
                (item, _frontier_application_decisions(decisions, replace(frontier, event=item)))
                for item in recurrences
            ]
            owner_ids = {
                owner.request_comment_id for _, owners in owners_by_event for owner in owners
            }
            prior_records = [
                record
                for record in relevant_decisions
                if record.disposition == "ACCEPTED"
                and record.request_comment_id not in owner_ids
                and _belongs_to_current_frontier(record.request_comment_id, earlier)
                and not _belongs_to_current_frontier(record.request_comment_id, frontier)
            ]
            if prior_records:
                anchor_comments = [
                    item for item in issue_comments if item.get("id") == anchor.comment_id
                ]
                if len(anchor_comments) == 1:
                    scope_started_at = _quality_time(_comment_time(anchor_comments[0]))
                if (
                    scope_started_at is None
                    or anchor.successor != (source.role, source.action)
                    or current_dispatch_request_comment_id is None
                ):
                    return ApplicationCompletion("INVALID", "development-history-unqualified")
                for item, owners in owners_by_event:
                    if (
                        not isinstance(item, FormalLifecycleEvent)
                        or not _scope_non_delivery_recurrence(item)
                        or len(owners) != 1
                        or owners[0].request_comment_id in conflicting_decision_ids
                        or (item.role, item.action) != (source.role, source.action)
                        or _qualified_scope_coordination_worker(
                            repository,
                            token,
                            frontier=frontier,
                            event=item,
                            comments=issue_comments,
                            current_revision=current_revision,
                            read=read,
                        )
                        is None
                    ):
                        return ApplicationCompletion("INVALID", "development-history-unqualified")
                    coordination[owners[0].request_comment_id] = item
                evidence_frontier = earlier

    if (
        (source.role, source.action) == ("executor", "implement-change")
        and frontier is not None
        and isinstance(frontier.event, FormalLifecycleEvent)
        and (
            (frontier.event.role, frontier.event.action, frontier.event.result_kind)
            == ("reviewer", "review-openspec", "pass")
            or _scope_non_delivery_recurrence(frontier.event)
        )
    ):
        qualification = build_qualification_input(
            issue_number=source.issue_number,
            change=frontier.change,
            state="open",
            current_routing=frontier.current_routing,
            comments=publication_comments,
            current_revision=current_revision,
            lifecycle_events=lifecycle,
        )
        events = qualification.events
        progress = _last_scope_progress_index(events)
        index = (
            progress
            if ordinary_marker is not None
            else _review_interval_anchor(
                events,
                progress,
                None if fresh_marker is None else fresh_marker.record.request_comment_id,
            )
        )
        if (
            progress is not None
            and index is not None
            and 0 <= index < progress
            and events[-1] == frontier.event
        ):
            anchor = events[index]
            latest = events[progress]
            chain_events = events[index + 1 :]
            first_review = next(
                (
                    number
                    for number in range(index, -1, -1)
                    if (events[number].role, events[number].action, events[number].result_kind)
                    == _OPENSPEC_PASS
                ),
                None,
            )
            original = None if first_review is None else events[first_review]
            anchor_id = _positive_int(anchor.comment_id)
            end_id = _positive_int(frontier.event.comment_id)
            first_blocker = _positive_int(chain_events[0].comment_id)
            if (
                original is not None
                and anchor_id is not None
                and end_id is not None
                and first_blocker is not None
                and any(
                    record.disposition == "ACCEPTED"
                    and record.result_kind == "more-implementation-required"
                    and anchor_id < record.request_comment_id < first_blocker
                    for record in relevant_decisions
                )
            ):
                try:
                    if first_review is None:
                        raise ValueError("missing reviewed implementation scope")
                    original = _scope_review_origin(
                        repository,
                        token,
                        change=frontier.change,
                        events=events,
                        latest_review_index=first_review,
                    )
                    chain_owners: dict[int, FormalLifecycleEvent] = {}
                    previous_formal_at: datetime | None = None
                    previous_formal_id = 0
                    for event in (anchor, *chain_events):
                        formal = [
                            item for item in issue_comments if item.get("id") == event.comment_id
                        ]
                        formal_at = (
                            _quality_time(_comment_time(formal[0])) if len(formal) == 1 else None
                        )
                        formal_id = _positive_int(event.comment_id)
                        if (
                            not event.valid
                            or event.issue_number != source.issue_number
                            or event.change != frontier.change
                            or formal_at is None
                            or formal_id is None
                            or formal[0].get("created_at") != formal[0].get("updated_at")
                            or formal_id <= previous_formal_id
                        ):
                            raise ValueError("invalid formal continuity")
                        if event == anchor:
                            observed_since = _quality_time(since)
                            if observed_since is None or observed_since > formal_at:
                                raise ValueError("incomplete scope evidence observation")
                            scope_started_at = formal_at
                        else:
                            owners = _frontier_application_decisions(
                                decisions, replace(frontier, event=event)
                            )
                            if len(owners) != 1:
                                raise ValueError("ambiguous formal continuity owner")
                            owner_record = owners[0]
                            request_id = owner_record.request_comment_id
                            ingress_at = _quality_time(ingress_created_at.get(request_id))
                            accepted_at = _quality_time(decision_created_at.get(request_id))
                            if (
                                owner_record.disposition != "ACCEPTED"
                                or request_id in conflicting_decision_ids
                                or request_id in chain_owners
                                or _accepted_decision_sha256(owner_record, issue_comments) is None
                                or not previous_formal_id < request_id < formal_id
                                or previous_formal_at is None
                                or ingress_at is None
                                or accepted_at is None
                                or not previous_formal_at < ingress_at < accepted_at < formal_at
                                or (
                                    _authorization_ancestry(
                                        repository,
                                        token,
                                        authorization_revision=owner_record.authorization_revision,
                                        current_revision=current_revision,
                                        read=read,
                                    )
                                    is None
                                )
                            ):
                                raise ValueError("invalid formal owner order")
                            if (
                                event.role == "executor"
                                and _qualified_scope_coordination_worker(
                                    repository,
                                    token,
                                    frontier=frontier,
                                    event=event,
                                    comments=issue_comments,
                                    current_revision=current_revision,
                                    read=read,
                                )
                                is None
                            ):
                                raise ValueError("invalid scope coordination effect")
                            chain_owners[request_id] = event
                        previous_formal_at, previous_formal_id = formal_at, formal_id
                    for lifecycle_row in lifecycle:
                        kind = lifecycle_row.get("event")
                        label = lifecycle_row.get("label")
                        name = label.get("name") if isinstance(label, Mapping) else None
                        if (
                            kind
                            in (
                                "closed",
                                "reopened",
                                "transferred",
                                "blocked_by",
                                "unblocked_by",
                                "blocking",
                                "unblocking",
                            )
                            or isinstance(name, str)
                            and name.startswith(("human:", "change:"))
                        ):
                            at = _quality_time(lifecycle_row.get("created_at"))
                            if (
                                at is None
                                or scope_started_at is None
                                or (
                                    at >= scope_started_at
                                    and (
                                        publication_cutoff_at is None or at <= publication_cutoff_at
                                    )
                                )
                            ):
                                raise ValueError("intervening authority or scope change")
                    if any(
                        record.disposition == "ACCEPTED"
                        and anchor_id < record.request_comment_id
                        and (
                            publication_cutoff is None
                            or record.request_comment_id < publication_cutoff
                        )
                        and record.request_comment_id not in chain_owners
                        and (record.role, record.action) != (source.role, source.action)
                        for record in decisions
                    ):
                        raise ValueError("expanded or conflicting review scope")
                    renewed_scope = _review_renewal_scope(
                        repository,
                        token,
                        change=frontier.change,
                        original=original,
                        renewed=latest,
                        current_revision=current_revision,
                        allow_additive_marker=(
                            current_dispatch_request_comment_id is not None
                            and _publication_probe is None
                        ),
                        allow_marker_recovery=(
                            (
                                current_dispatch_request_comment_id is not None
                                or _marker_continuation is not None
                            )
                            and _publication_probe is None
                        ),
                    )
                    if renewed_scope is None:
                        raise ValueError("expanded or conflicting review scope")
                    marker_scope_only = renewed_scope in ("ADDITIVE_MARKER", "MARKER_RECOVERY")
                    recovery_scope_only = renewed_scope == "MARKER_RECOVERY"
                    for foreign_id, (actor, candidate_other) in other_role_candidates.items():
                        if (
                            foreign_id > anchor_id
                            and (publication_cutoff is None or foreign_id < publication_cutoff)
                            and foreign_id not in chain_owners
                            and _classify_ingress_candidate(
                                repository=repository,
                                token=token,
                                source=actor,
                                candidate=candidate_other,
                                decisions_by_request=decisions_by_request,
                                issue_comments=issue_comments,
                                current_revision=current_revision,
                                read=read,
                                current_issue=issue,
                            )
                            not in {"REJECTED", "TERMINAL_NO_ACCEPT"}
                        ):
                            raise ValueError("unsettled scope contender")
                except (OSError, RuntimeError, TypeError, ValueError, LookupError):
                    return ApplicationCompletion(
                        "INVALID", "development-review-continuity-unqualified"
                    )
                coordination = chain_owners
                evidence_frontier = replace(frontier, event=anchor)
                scope_renewal = original, latest
                relevant_decisions.extend(
                    record
                    for record in decisions
                    if record.request_comment_id in coordination
                    and (record.role, record.action) != (source.role, source.action)
                )

    if (
        fresh_marker is not None
        and not _belongs_to_current_frontier(fresh_marker.record.request_comment_id, frontier)
        and (
            scope_renewal is None
            or not _belongs_to_current_frontier(
                fresh_marker.record.request_comment_id, evidence_frontier
            )
        )
    ):
        return ApplicationCompletion("INVALID", "development-current-marker-frontier-unqualified")

    # Reconstruct all accepted and unresolved requests in the evidence interval.
    # The completed coordination owners are consumed by the causal prefix fold,
    # not returned as new mutation authority.
    current_request_ids = {
        request_id
        for request_id in candidates
        if _belongs_to_current_frontier(
            request_id,
            evidence_frontier,
            occurrence_created_at=candidates[request_id].created_at,
        )
    }
    current_invalid_request_ids = {
        request_id
        for request_id in invalid_request_ids
        if request_id < 0
        or _belongs_to_current_frontier(
            request_id,
            evidence_frontier,
            occurrence_created_at=ingress_created_at.get(request_id),
        )
    }
    current_frontier_decisions = [
        record
        for record in relevant_decisions
        if _belongs_to_current_frontier(
            record.request_comment_id,
            evidence_frontier,
            occurrence_created_at=decision_created_at.get(record.request_comment_id),
        )
    ]
    predecessor_decisions = [
        record
        for record in relevant_decisions
        if _accepted_intent_owns_frontier(record, frontier, source=source)
    ]
    # A predecessor accepted intent is a recovery fallback only while there is
    # no later ingress or decision for this frontier.  Once a new occurrence
    # is observable, the completed predecessor is historical and must not
    # compete with the new current-frontier reducer input.  This is the
    # causal boundary for A -> A as well as A -> B -> A; it is not a request
    # count, retry, or generation mechanism.
    relevant_decisions = (
        current_frontier_decisions
        if current_request_ids or current_invalid_request_ids or current_frontier_decisions
        else predecessor_decisions
    )
    # The shared view kept the old actual REVIEW_RESULT as history and
    # authenticated only its unentered successor. It is no longer a current
    # routing contender, not an aborted/never-executed original intent.
    historical_reviews = (
        frontier.decision.historical_unrouted_openspec_reviews
        if frontier is not None and (source.role, source.action) == ("reviewer", "review-openspec")
        else ()
    )
    historical_digests = {
        witness.request_comment_id: review.accepted_decision_sha256
        for review in historical_reviews
        if isinstance(witness := review.successor_proof.witness, CompleteNeverCalledWitness)
    }
    if historical_digests:
        historical_requests = {
            item.request_comment_id
            for item in relevant_decisions
            if item.request_comment_id in historical_digests
            and _accepted_decision_sha256(item, issue_comments)
            == historical_digests[item.request_comment_id]
        }
        relevant_decisions = [
            item
            for item in relevant_decisions
            if item.request_comment_id not in historical_requests
        ]
        current_request_ids.difference_update(historical_requests)
    # Proven pre-write failures can be terminal without a formal ACTION_RESULT:
    # no repository effect occurred to warrant a semantic successor. When a
    # genuinely newer ingress is observed, retire that one no-effect ACCEPT
    # instead of allowing two immutable accepts to create a permanent loop.
    if (
        fresh_marker is None
        and relevant_decisions
        and (current_request_ids or len(relevant_decisions) > 1)
    ):
        aborted_ids = _proven_aborted_predecessors(
            repository,
            token,
            records=relevant_decisions,
            ingress_times={
                request_id: ingress_created_at.get(request_id) for request_id in current_request_ids
            },
            decision_times={
                record.request_comment_id: decision_created_at.get(record.request_comment_id)
                for record in relevant_decisions
            },
            issue_comments=issue_comments,
            read=read,
            observe_accepted_review=observe_accepted_review,
        )
        relevant_decisions = [
            record for record in relevant_decisions if record.request_comment_id not in aborted_ids
        ]
        current_request_ids.difference_update(aborted_ids)
    accepted = [record for record in relevant_decisions if record.disposition == "ACCEPTED"]
    accepted_request_ids = {record.request_comment_id for record in accepted}
    if conflicting_decision_ids.intersection(
        record.request_comment_id for record in relevant_decisions
    ):
        return ApplicationCompletion("INVALID", "application-completion-preaccept-evidence-unknown")
    frontier_correlation = (
        None
        if frontier is None or frontier.event is None
        else getattr(frontier.event, "application_correlation", None)
    )
    frontier_correlation_fields = (
        None
        if not isinstance(frontier_correlation, str)
        else _application_correlation_fields(frontier_correlation)
    )
    frontier_request_id = (
        None
        if frontier_correlation_fields is None
        else _positive_int_string(frontier_correlation_fields[1])
    )
    current_ingress_ids = set(candidates) | {
        request_id for request_id in invalid_request_ids if request_id > 0
    }
    if (
        not accepted
        and not frontier_owner_decisions
        and frontier_request_id is not None
        and frontier_request_id in current_ingress_ids
    ):
        # A formal consequence tied to this ingress without Phase-A ACCEPT is
        # contradictory evidence, not proof that source ownership is free.
        # The exact frontier owner above has already been reconciled COMPLETE;
        # retiring it from this occurrence does not erase its acceptance.
        return ApplicationCompletion(
            "INVALID",
            "application-completion-consequence-without-acceptance",
            request_comment_id=frontier_request_id,
        )

    def fold_development() -> tuple[ApplicationDecisionRecord, ApplicationCompletion] | None:
        return _settled_development_prefix(
            repository,
            token,
            source=source,
            accepted=accepted,
            decision_times=decision_created_at,
            ingress_times=ingress_created_at,
            issue_comments=issue_comments,
            accepted_state=accepted_state,
            current_revision=current_revision,
            dispatch_request_id=current_dispatch_request_comment_id,
            phase_a=phase_a_request_comment_id is not None,
            current_issue=cast(Mapping[str, object], issue),
            lifecycle_events=lifecycle,
            read=read,
            coordination=coordination,
            scope_started_at=scope_started_at,
            scope_renewal=scope_renewal,
            publication_frontier=frontier
            if _publication_probe is not None or scope_renewal is not None
            else None,
            publication_comments=publication_comments,
            fresh_marker=fresh_marker,
            historical_accepted_state=accepted_state if fresh_marker is None else None,
        )

    settled_prefix: tuple[ApplicationDecisionRecord, ApplicationCompletion] | None = None
    if scope_renewal is None and (len(accepted) > 1 or coordination):
        settled_prefix = fold_development()
        if settled_prefix is None:
            return ApplicationCompletion("AMBIGUOUS", "application-completion-accepted-ambiguous")
        accepted = [settled_prefix[0]]
    classifications: dict[int, PreacceptClassification] = {}
    for request_id in current_request_ids - accepted_request_ids:
        candidate = candidates[request_id]
        classifications[request_id] = _classify_ingress_candidate(
            repository=repository,
            token=token,
            source=source,
            candidate=candidate,
            decisions_by_request=decisions_by_request,
            issue_comments=issue_comments,
            current_revision=current_revision,
            read=read,
            current_issue=cast(Mapping[str, object], issue),
        )
    for request_id in current_invalid_request_ids:
        if request_id > 0 and request_id not in accepted_request_ids:
            classifications[request_id] = "INVALID"

    if (
        any(state in {"INVALID", "UNKNOWN"} for state in classifications.values())
        or -1 in current_invalid_request_ids
    ):
        return ApplicationCompletion(
            "INVALID",
            "application-completion-preaccept-evidence-unknown",
        )

    needs_repair = [
        request_id for request_id, state in classifications.items() if state == "NEEDS_REPAIR"
    ]
    if needs_repair:
        return ApplicationCompletion(
            "INVALID",
            "application-completion-execution-exception-requires-lead",
            request_comment_id=needs_repair[0] if len(needs_repair) == 1 else None,
        )

    live_request_ids = {
        request_id for request_id, state in classifications.items() if state == "LIVE_PREACCEPT"
    }
    terminal_request_ids = {
        request_id for request_id, state in classifications.items() if state == "TERMINAL_NO_ACCEPT"
    }
    rejected_request_ids = {
        request_id for request_id, state in classifications.items() if state == "REJECTED"
    }
    rejected_request_ids.update(
        record.request_comment_id
        for record in relevant_decisions
        if record.disposition == "REJECTED"
    )

    if scope_renewal is not None and live_request_ids:
        return ApplicationCompletion(
            "AMBIGUOUS", "application-completion-request-binding-ambiguous"
        )
    if scope_renewal is not None and (len(accepted) > 1 or coordination):
        settled_prefix = fold_development()
        if settled_prefix is None:
            return ApplicationCompletion("AMBIGUOUS", "application-completion-accepted-ambiguous")
        accepted = [settled_prefix[0]]
    ordinary_slot_free = not accepted
    if (
        ordinary_marker is not None
        and not live_request_ids
        and _ordinary_publication is not None
        and accepted
        and tuple(accepted) == frontier_owner_decisions
        and phase_a_request_comment_id is not None
        and _belongs_to_current_frontier(phase_a_request_comment_id, frontier)
    ):
        # A new ingress alone does not supersede the COMPLETE predecessor:
        # its exact native planner must have observed a later causal interval.
        frontier_id = _frontier_comment_id(frontier)
        frontier_rows = [row for row in issue_comments if row.get("id") == frontier_id]
        frontier_at = (
            _quality_time(_comment_time(frontier_rows[0]))
            if len(frontier_rows) == 1
            and frontier_rows[0].get("updated_at") == frontier_rows[0].get("created_at")
            else None
        )
        bound = _development_planning_boundary(
            repository, token, receipt=_ordinary_publication[2], read=read
        )
        if frontier_at is None or bound is None or frontier_at >= bound:
            return ApplicationCompletion("INVALID", "development-publication-owner-unqualified")
        ordinary_slot_free = True
    if (
        ordinary_marker is not None
        and not live_request_ids
        and (
            (_ordinary_publication is not None and ordinary_slot_free)
            or (_publication_probe is not None and accepted == [_publication_probe])
        )
    ):
        if frontier is None or publication_revision is None:
            return ApplicationCompletion("INVALID", "development-publication-owner-unqualified")
        marker_gate = ordinary_marker.result.quality_obligation
        if marker_gate is None:
            return ApplicationCompletion("INVALID", "development-publication-marker-unqualified")
        ordinary_delivery = _bind_ordinary_publication(
            repository,
            token,
            source=source,
            marker=ordinary_marker.record,
            marker_gate=marker_gate,
            frontier=frontier,
            comments=publication_comments,
            all_comments=issue_comments,
            lifecycle=lifecycle,
            current_revision=current_revision,
            revision=publication_revision,
            ordinary_publication=_ordinary_publication,
            retained=_publication_probe,
            expected_issue=issue,
            observe_accepted_effect=accepted_state,
            already_published=retained_successor is not None,
            read=read,
        )
        return ApplicationCompletion(
            "COMPLETE" if ordinary_delivery is not None else "INVALID",
            "development-publication-ordinary-proof"
            if ordinary_delivery is not None
            else "development-publication-ordinary-proof-unqualified",
            request_comment_id=None
            if _publication_probe is None
            else _publication_probe.request_comment_id,
            qualified_delivery_evidence=ordinary_delivery,
        )
    if not accepted:
        if marker_scope_only:
            return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
        if len(live_request_ids) > 1:
            return ApplicationCompletion(
                "AMBIGUOUS",
                "application-completion-live-preaccept-ambiguous",
            )
        if len(live_request_ids) == 1:
            request_comment_id = next(iter(live_request_ids))
            return ApplicationCompletion(
                "RESUMABLE",
                "application-completion-preaccept-in-progress",
                request_comment_id=request_comment_id,
            )
        if terminal_request_ids or rejected_request_ids:
            terminal_comment_id = (
                next(iter(terminal_request_ids or rejected_request_ids))
                if len(terminal_request_ids) + len(rejected_request_ids) == 1
                else None
            )
            return ApplicationCompletion(
                "REJECTED",
                "application-completion-terminal-no-accept"
                if terminal_request_ids
                else "application-completion-rejected",
                request_comment_id=terminal_comment_id,
            )
        return ApplicationCompletion("NONE", "application-completion-none")

    record = accepted[0]
    competing_live = any(request_id != record.request_comment_id for request_id in live_request_ids)
    competing_unknown = any(
        request_id != record.request_comment_id
        and classifications.get(request_id) in {"INVALID", "UNKNOWN"}
        for request_id in classifications
    )
    if competing_live or competing_unknown:
        return ApplicationCompletion(
            "AMBIGUOUS",
            "application-completion-request-binding-ambiguous",
        )
    # An accepted decision is immutable intent.  If the ingress comment was
    # edited or deleted after ACCEPT, do not parse its new text and do not
    # replay worker semantics; the exact accepted record remains the only
    # resumable payload.
    completion = (
        settled_prefix[1]
        if settled_prefix is not None
        else observe_accepted_review(record)
        if _review_reentry_intent(record)
        else accepted_state(record, source)
    )
    accepted_digest = _accepted_decision_sha256(record, issue_comments)
    result = _current_development_completion(
        repository,
        token,
        source=source,
        record=record,
        completion=completion,
        current_revision=current_revision,
        dispatch_request_id=current_dispatch_request_comment_id,
        phase_a=phase_a_request_comment_id is not None,
        accepted_decision_sha256=accepted_digest,
        read=read,
        fresh_marker_source=(
            fresh_marker.dispatch
            if fresh_marker is not None and record == fresh_marker.record
            else None
        ),
        bounded_marker_scope=fresh_marker is not None,
    )
    if fresh_marker is not None and record == fresh_marker.record:
        result = replace(
            result, settled_development_records=(record,), fresh_marker_source=fresh_marker.dispatch
        )
        observed_marker = _observe_current_marker_owner(
            repository,
            token,
            source=source,
            record=record,
            result=result,
            current_revision=current_revision,
            own=own,
            accepted_marker_delta=fresh_marker.delta,
        )
        return observed_marker or ApplicationCompletion(
            "INVALID", "development-current-marker-successor-unqualified"
        )
    if (
        fresh_marker is not None
        and result.normalized_marker_repair_origin is not None
        and result.normalized_marker_repair_origin[0] == fresh_marker.record
    ):
        result = replace(result, fresh_marker_source=fresh_marker.dispatch)
    current_owner = _belongs_to_current_frontier(record.request_comment_id, frontier)
    if recovery_scope_only and not current_owner:
        return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
    if marker_scope_only and current_owner:
        if (
            own is None
            and settled_prefix is not None
            and result.quality_obligation is None
            and result.settled_quality_obligation is None
            and _retain_current_marker_carrier(repository, source, record, result, accepted_digest)
        ):
            return replace(result, scope_renewal=scope_renewal)
        # The exact marker and any causally bound repair own their own
        # read-only Quality, not publication, another marker, or replay.
        observed_marker = _observe_current_marker_owner(
            repository,
            token,
            source=source,
            record=record,
            result=result,
            current_revision=current_revision,
            own=own,
        )
        if observed_marker is None:
            return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
        return observed_marker
    if marker_scope_only:
        settled = result.settled_quality_obligation
        historical_quality = result.quality_observation
        # Historical proof only: do not start recovery, re-verify old work, or
        # admit an already consumed marker/publication under the old review.
        if (
            result.state != "COMPLETE"
            or settled is None
            or settled.marker_effect_revision is not None
            or result.quality_obligation is not None
            or result.qualified_carrier is not None
            or result.recovery_artifact is not None
            or result.accepted_proof is not None
            or result.qualified_delivery_evidence is not None
            or result.accepted_record != record
            or result.settled_development_records[-1:] != (record,)
            or historical_quality is None
            or historical_quality.outcome != "PASS"
            or not any(
                row.outcome == "PASS"
                and row.checkout_revision == settled.revision
                and row.job_id is not None
                for row in historical_quality.attempts or ()
            )
            or development_predecessor_evidence(result, current_revision) is None
        ):
            return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
    if scope_renewal is None or current_owner:
        return result
    obligation = result.settled_quality_obligation or result.quality_obligation
    if obligation is None or obligation.revision != obligation.carrier_revision:
        return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
    if isinstance(own, Mapping):
        try:
            new_batch = _development_phase_a_batch(own, source, record.change)
            if _implementation_development_save(new_batch):
                new_materialization = find_materialization_payload(
                    json.loads(new_batch.effects[0].payload_json), source
                )
                if marker_scope_only:
                    prior_batch = parse_effect_batch(
                        record.raw_worker_result, source, authorized_change=record.change
                    )
                    if _implementation_development_save(
                        new_batch, include_task_markers=False
                    ) or not _implementation_development_save(
                        prior_batch, include_task_markers=False
                    ):
                        raise ValueError("only the marker can consume the original save")
                    prior_materialization = find_materialization_payload(
                        json.loads(prior_batch.effects[0].payload_json), source
                    )
                    if (
                        prior_materialization is None
                        or new_materialization is None
                        or new_materialization.pr_number is None
                        or new_materialization.pr_number != prior_materialization.pr_number
                    ):
                        raise ValueError("historical scope belongs to a different carrier PR")
                if new_materialization is None or (
                    new_materialization.branch,
                    new_materialization.base_sha,
                ) != (
                    obligation.branch,
                    obligation.revision,
                ):
                    raise ValueError("current candidate does not match the observed carrier")
            elif (
                marker_scope_only
                or new_batch.effects
                or new_batch.typed_result is None
                or new_batch.typed_result.result.kind.value
                not in ("ready", "more-implementation-required")
                or new_batch.typed_result.result.evidence_ref
                not in (
                    obligation.revision,
                    f"https://github.com/{repository}/commit/{obligation.revision}",
                )
            ):
                raise ValueError("current ingress does not qualify for settled evidence")
        except (OSError, TypeError, ValueError):
            return ApplicationCompletion("INVALID", "development-review-continuity-unqualified")
    return replace(
        result,
        request_comment_id=None,
        job_id=None,
        qualified_carrier=None,
        recovery_artifact=None,
        accepted_proof=None,
    )


def render_dispatch_result_document(
    *,
    request_comment_id: int,
    default_branch_revision: str,
    decision: DispatchDecision,
    application_continuation: str | None = None,
    qualified_carrier: QualifiedCarrierPlan | None = None,
) -> str:
    """Render the one canonical plaintext JSON result owned by an exact bridge run."""

    if request_comment_id <= 0 or _SHA.fullmatch(default_branch_revision) is None:
        raise ValueError("dispatch result identity is invalid")
    if decision.disposition not in _DECISION_DISPOSITIONS:
        raise ValueError("unsupported dispatch disposition")

    payload: dict[str, object] = {
        "schema": DISPATCH_RESULT_SCHEMA,
        "request_comment_id": request_comment_id,
        "default_branch_revision": default_branch_revision,
        "disposition": decision.disposition,
    }
    if decision.disposition == "AUTHORIZE":
        if application_continuation is not None or qualified_carrier is not None:
            raise ValueError("AUTHORIZE cannot carry application completion transport")
        issue_number = decision.selected_issue_id
        if (
            isinstance(issue_number, bool)
            or not isinstance(issue_number, int)
            or issue_number <= 0
            or decision.selected_routing is None
        ):
            raise ValueError("AUTHORIZE requires one Issue and Action")
        role, action = decision.selected_routing
        try:
            parsed_action = ModelAction(action)
        except ValueError as exc:
            raise ValueError("dispatch Action is invalid") from exc
        if role_for(parsed_action).value != role:
            raise ValueError("dispatch role is not derived from Action")
        payload.update({"issue_number": issue_number, "action": action})
    else:
        if decision.selected_issue_id is not None or decision.selected_routing is not None:
            raise ValueError("non-authorizing result carries selected work")
        if not _valid_reason(decision.reason):
            raise ValueError("dispatch reason is invalid")
        payload["reason"] = decision.reason
        if qualified_carrier is not None:
            if (
                decision.disposition != "FAIL_CLOSED"
                or decision.reason != "application-completion-carrier-required"
            ):
                raise ValueError("qualified carrier is only valid for carrier-required")
            payload["qualified_carrier"] = qualified_carrier_document(qualified_carrier)
        if application_continuation is not None:
            if decision.disposition != "FAIL_CLOSED" or decision.reason not in {
                "application-completion-rerun-limit",
                "application-completion-continuation-required",
                "application-completion-carrier-required",
            }:
                raise ValueError(
                    "application continuation is only valid for application completion"
                )
            if parse_application_continuation_request(application_continuation) is None:
                raise ValueError("application continuation is invalid")
            payload["application_continuation"] = application_continuation
        if decision.reason == "application-completion-carrier-required" and (
            qualified_carrier is None or application_continuation is None
        ):
            raise ValueError("carrier-required result is missing exact handoff evidence")

    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def parse_dispatch_result_document(raw: bytes | str) -> MachineDispatchDecision:
    """Strictly parse the canonical plaintext JSON dispatch-result contract."""

    if isinstance(raw, bytes):
        if not raw or len(raw) > _MAX_RESULT_BYTES:
            raise RuntimeError("exact dispatch result artifact size is invalid")
        try:
            document = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeError("exact dispatch result artifact is not UTF-8 JSON") from exc
    else:
        encoded = raw.encode("utf-8")
        if not encoded or len(encoded) > _MAX_RESULT_BYTES:
            raise RuntimeError("exact dispatch result artifact size is invalid")
        document = raw

    try:
        decoded = json.loads(document)
    except json.JSONDecodeError as exc:
        raise RuntimeError("exact dispatch result artifact is not UTF-8 JSON") from exc
    if not isinstance(decoded, Mapping):
        raise RuntimeError("exact dispatch result artifact must be a JSON object")
    payload = cast(Mapping[str, object], decoded)

    disposition = payload.get("disposition")
    if disposition not in _DECISION_DISPOSITIONS:
        raise RuntimeError("exact dispatch result disposition is invalid")
    common_keys = {
        "schema",
        "request_comment_id",
        "default_branch_revision",
        "disposition",
    }
    if disposition == "AUTHORIZE":
        expected_keys = common_keys | {"issue_number", "action"}
        valid_keys = set(expected_keys)
        payload_keys_valid = set(payload) == valid_keys
    else:
        expected_keys = common_keys | {"reason"}
        valid_keys = set(expected_keys)
        payload_keys_valid = set(payload) == valid_keys
        if disposition == "FAIL_CLOSED":
            optional_keys = set(payload) - valid_keys
            payload_keys_valid = optional_keys in (
                set(),
                {"application_continuation"},
                {"application_continuation", "qualified_carrier"},
            )
    if not payload_keys_valid or payload.get("schema") != DISPATCH_RESULT_SCHEMA:
        raise RuntimeError("exact dispatch result schema is invalid")

    request_comment_id = _positive_int(payload.get("request_comment_id"))
    revision = payload.get("default_branch_revision")
    if (
        request_comment_id is None
        or not isinstance(revision, str)
        or _SHA.fullmatch(revision) is None
    ):
        raise RuntimeError("exact dispatch result identity is invalid")

    if disposition == "AUTHORIZE":
        issue_number = _positive_int(payload.get("issue_number"))
        action = payload.get("action")
        if issue_number is None or not isinstance(action, str):
            raise RuntimeError("AUTHORIZE dispatch result is incomplete")
        try:
            parsed_action = ModelAction(action)
        except ValueError as exc:
            raise RuntimeError("AUTHORIZE dispatch Action is invalid") from exc
        return MachineDispatchDecision(
            request_comment_id=request_comment_id,
            default_branch_revision=revision,
            disposition=disposition,
            issue_number=issue_number,
            role=role_for(parsed_action).value,
            action=action,
        )

    reason = payload.get("reason")
    if not _valid_reason(reason):
        raise RuntimeError("non-authorizing dispatch reason is invalid")
    application_continuation = payload.get("application_continuation")
    if application_continuation is not None:
        if disposition != "FAIL_CLOSED" or not isinstance(application_continuation, str):
            raise RuntimeError("exact application continuation is invalid")
        if parse_application_continuation_request(application_continuation) is None:
            raise RuntimeError("exact application continuation is invalid")
    qualified_carrier_raw = payload.get("qualified_carrier")
    qualified_carrier = None
    if qualified_carrier_raw is not None:
        if (
            disposition != "FAIL_CLOSED"
            or reason != "application-completion-carrier-required"
            or application_continuation is None
        ):
            raise RuntimeError("exact qualified carrier is invalid")
        try:
            qualified_carrier = parse_qualified_carrier_document(qualified_carrier_raw)
        except ValueError as exc:
            raise RuntimeError("exact qualified carrier is invalid") from exc
    if reason == "application-completion-carrier-required" and (
        application_continuation is None or qualified_carrier is None
    ):
        raise RuntimeError("carrier-required dispatch result is incomplete")
    return MachineDispatchDecision(
        request_comment_id=request_comment_id,
        default_branch_revision=revision,
        disposition=disposition,
        reason=cast(str, reason),
        application_continuation=application_continuation,
        qualified_carrier=qualified_carrier,
    )


def _request_identity(event: Mapping[str, object]) -> tuple[int, int] | None:
    if event.get("action") != "created":
        return None
    issue = event.get("issue")
    comment = event.get("comment")
    if not isinstance(issue, Mapping) or not isinstance(comment, Mapping):
        return None
    if "pull_request" in issue or not is_runtime_checkin_issue(cast(Mapping[str, object], issue)):
        return None
    issue_number = issue.get("number")
    comment_id = comment.get("id")
    body = comment.get("body")
    if (
        not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number <= 0
        or not isinstance(comment_id, int)
        or isinstance(comment_id, bool)
        or comment_id <= 0
        or not isinstance(body, str)
        or parse_dispatch_request(body) is None
    ):
        return None
    return issue_number, comment_id


def _current_prewrite_marker_completion(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    default_branch: str,
    current_revision: str,
    issue_comments: tuple[Mapping[str, object], ...],
    dispatch_identity: tuple[int, int],
    read: GitHubReader,
) -> ApplicationCompletion:
    """Observe the new marker's source, then use the existing Carrier handoff."""
    runtime_issue, request_id = dispatch_identity
    blocked = ApplicationCompletion(
        "INVALID", "application-completion-carrier-history-unavailable", record.request_comment_id
    )
    try:
        if (
            _authorization_ancestry(
                repository,
                token,
                authorization_revision=record.authorization_revision,
                current_revision=current_revision,
                read=read,
            )
            is None
        ):
            return blocked
        basis = _observed_accepted_ingress(
            repository, token, record, issue_comments, read=read, refresh_acceptance=True
        )
        if basis is None or _application_worker_for_record(record, source) is None:
            return blocked
        digest, _, earliest, accepted_time = basis

        # Both checks start from the same authoritative native read. The
        # existing no-prior-grant reducer still independently rechecks.
        dispatch_inventory = _complete_workflow_runs(
            repository, token, _DISPATCH_WORKFLOW, read=read, require_count=True
        )
        if dispatch_inventory is None:
            return blocked

        def initial_dispatch_runs() -> tuple[Mapping[str, object], ...]:
            return dispatch_inventory

        receipt = _development_acceptance_source(
            repository,
            token,
            source=source,
            record=record,
            default_branch=default_branch,
            read=read,
            historical_runs=initial_dispatch_runs,
        )
        if receipt is None:
            return blocked
        original_request = read(
            repository, token, f"issues/comments/{receipt.dispatch_request_comment_id}"
        )
        since = _comment_time(original_request) if isinstance(original_request, Mapping) else None
        if since is None:
            return blocked
        # Reuse the one fresh continuation/dispatch comment window. Retain
        # counted native run exclusion below: an older-run trigger can still
        # finish after this acceptance, even on a different checkout origin.
        history_query = urlencode({"sort": "created", "direction": "asc", "since": since})
        history = _paged_list(
            repository,
            token,
            f"issues/comments?{history_query}",
            read=read,
        )
        if not isinstance(original_request, Mapping):
            return blocked
        if not any(item.get("id") == receipt.dispatch_request_comment_id for item in history):
            history = (original_request, *history)
        # Match today's actual runtime request; an earlier unrelated shard is
        # neither a current handoff nor an inventory boundary.
        runtime_comments = _runtime_shard_comments(
            repository,
            token,
            runtime_shard_issue_number=runtime_issue,
            source_issue_number=source.issue_number,
            source_issue_comments=issue_comments,
            read=read,
        )
        current = [item for item in runtime_comments if item.get("id") == request_id]
        if (
            len(current) != 1
            or not _trusted_connector_comment(current[0], repository.split("/", 1)[0])
            or not isinstance(body := current[0].get("body"), str)
            or parse_dispatch_request(body) is None
        ):
            return blocked
        origin = _bound_marker_application_origin(
            repository,
            token,
            source=source,
            record=record,
            issue_comments=issue_comments,
            recent_comments=history,
            earliest=earliest,
            accepted_time=accepted_time,
            read=read,
        )
        if origin is None:
            return blocked
        producer_at, producer_source_at, transports, observed_marker_runs = origin
        result = _application_job(
            repository,
            token,
            record.request_comment_id,
            read=read,
            record=record,
            accepted_decision_sha256=digest,
            current_revision=current_revision,
            current_dispatch_request_comment_id=request_id,
            issue_comments=issue_comments,
            recent_comments=history,
            marker_origin=(producer_at, producer_source_at, default_branch),
            initial_dispatch_runs=initial_dispatch_runs,
            transport_comment_ids=transports,
            observed_marker_runs=observed_marker_runs,
        )
        if _retain_current_marker_carrier(
            repository, source, record, result, digest, allow_direct=True
        ):
            body = _application_continuation_body(
                repository=repository,
                token=token,
                source=source,
                request_comment_id=record.request_comment_id,
                predecessor_evidence=result.recovery_artifact,
                current_revision=current_revision,
                read=read,
                observed_comments=(issue_comments, history),
            )
            return blocked if body is None else replace(result, marker_continuation_body=body)
        # Do not use an unrelated recovery/exception as current marker authority.
        if result.reason == "application-completion-carrier-required":
            return blocked  # The wire requires both a qualified Plan and continuation.
        return replace(result, qualified_carrier=None, recovery_artifact=None)
    except (OSError, RuntimeError, TypeError, ValueError, LookupError, StopIteration):
        return blocked


def _executor_formal_slot_clear(
    source: WorkerRequest,
    frontier: CurrentFrontier,
    comments: tuple[Mapping[str, object], ...],
    *,
    observe_retirement: Callable[[ApplicationDecisionRecord], bool] | None = None,
) -> bool:
    """Inspect current formal ownership, not physical outcome or historical Runs."""
    decisions = _application_decisions(comments)
    for record in decisions:
        if (
            record.disposition != "ACCEPTED"
            or record.issue_number != source.issue_number
            or record.change != frontier.change
            or (record.role, record.action) != (source.role, source.action)
            or not (
                _belongs_to_current_frontier(record.request_comment_id, frontier)
                or _accepted_intent_owns_frontier(record, frontier, source=source)
            )
        ):
            continue
        if (
            sum(row.request_comment_id == record.request_comment_id for row in decisions) != 1
            or _accepted_decision_sha256(record, comments) is None
            or hashlib.sha256(record.raw_worker_result.encode()).hexdigest()
            != record.worker_result_sha256
        ):
            return False
        batch = parse_effect_batch(
            record.raw_worker_result, source, authorized_change=frontier.change
        )
        if _implementation_development_save(batch):
            continue
        if not (
            observe_retirement is not None
            and _review_reentry_intent(record)
            and not batch.effects
            and observe_retirement(record)
        ):
            return False
    return True


def _legacy_executor_review_gap(
    repository: str,
    token: str,
    *,
    head: str,
    reviewed_default: str,
    current_default: str,
    current_canonical: tuple[bytes, dict[bytes, bytes]],
    read: GitHubReader,
    on_unavailable_target: Callable[[], None],
) -> bool:
    """Compare the legacy reviewed checkout to the viable live H/D projection."""
    if reviewed_default == current_default:
        return False
    old_blob = _content_sha_at(repository, token, path=_MARKER_SPEC_PATH, revision=reviewed_default)
    new_blob = _content_sha_at(repository, token, path=_MARKER_SPEC_PATH, revision=current_default)
    if old_blob is None or new_blob is None or old_blob == new_blob:
        return False
    old = _canonical_sections(
        _content_text_at(
            repository, token, path=_MARKER_SPEC_PATH, revision=reviewed_default
        ).encode()
    )
    if old is None or old == current_canonical:
        return False
    if (
        _authorization_ancestry(
            repository,
            token,
            authorization_revision=reviewed_default,
            current_revision=head,
            read=read,
        )
        is None
        or _content_sha_at(repository, token, path=_MARKER_SPEC_PATH, revision=head) != old_blob
    ):
        return False
    try:
        _, current = native_openspec_integration(
            repository, token, head=head, default=current_default
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        on_unavailable_target()
        raise
    return current.normalized.get(_MARKER_SPEC_PATH) == ("100644", "blob", new_blob)


def qualify_fresh_marker_preparation(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    change: str,
    current_revision: str,
    read: GitHubReader,
    current_dispatch_identity: tuple[int, int] | None = None,
    observe_review_gap: Callable[[OpenSpecReviewTarget], None] | None = None,
    review_gap_only: bool = False,
) -> bool | ApplicationCompletion:
    """Read current task-marker preparation; not a plan, receipt, or mutation."""
    if (
        (source.role, source.action) != ("executor", "implement-change")
        or not change
        or change == "unset"
        or _SHA.fullmatch(current_revision) is None
    ):
        return False
    try:
        root = read(repository, token, "")
        if not isinstance(root, Mapping) or root.get("full_name") != repository:
            return False
        default_branch = root.get("default_branch")
        if not isinstance(default_branch, str) or not default_branch:
            return False
        canonical = _canonical_sections(
            _content_text_at(
                repository, token, path=_MARKER_SPEC_PATH, revision=current_revision
            ).encode()
        )
        if canonical is None:
            return False

        issue = read(repository, token, f"issues/{source.issue_number}")
        if not isinstance(issue, Mapping) or issue.get("state") != "open":
            return False
        comments = _paged_list(
            repository, token, f"issues/{source.issue_number}/comments", read=read
        )
        lifecycle = _paged_list(
            repository, token, f"issues/{source.issue_number}/timeline", read=read
        )
        frontier, qualified = _derive_frontier(
            repository=repository,
            token=token,
            source=source,
            current_issue=issue,
            issue_comments=comments,
            lifecycle_events=lifecycle,
            current_revision=current_revision,
            read=read,
        )
        if not qualified or frontier is None or frontier.change != change:
            return False
        if review_gap_only and (
            not isinstance(frontier.event, FormalLifecycleEvent)
            or (frontier.event.role, frontier.event.action, frontier.event.result_kind)
            != ("reviewer", "review-openspec", "pass")
            or frontier.event.default_branch_revision == current_revision
        ):
            return False
        prs = _claimed_open_carriers(
            repository,
            token,
            issue_number=source.issue_number,
            change=change,
            default_branch=default_branch,
            read=read,
        )
        pr = _positive_int(prs[0].get("number")) if len(prs) == 1 else None
        if pr is None:
            return False
        carrier = qualify_implementation_carrier(
            repository=repository,
            token=token,
            source=source,
            change=change,
            pr_number=pr,
            current_revision=current_revision,
            read=read,
        )
        branch, head = carrier.branch, carrier.head_sha
        if (
            carrier.disposition not in {"QUALIFIED", "RECONCILIATION_REQUIRED"}
            or carrier.reason == "carrier-confirmed-git-merge-conflict"
            or branch is None
            or head is None
            or carrier.default_branch != default_branch
            or carrier.default_revision != current_revision
        ):
            return False

        path = f"openspec/changes/{change}/tasks.md"
        slices = _task_slices(_content_text_at(repository, token, path=path, revision=head))
        if slices is None:
            return False

        review_gap = False
        target = OpenSpecReviewTarget(
            repository, pr, change, branch, head, default_branch, current_revision
        )

        def report_review_gap() -> None:
            if observe_review_gap is not None:
                observe_review_gap(target)

        def context(event: FormalLifecycleEvent, _task_ids: tuple[str, ...]) -> bool:
            nonlocal review_gap
            reviewed, historical = event.revision, event.default_branch_revision
            eligible, reviewed_tree = _current_review_tree_receipt(event, comments)
            if not eligible:
                return False
            if reviewed_tree is not None:
                if reviewed is None or historical is None:
                    return False
                if reviewed != head and not _review_change_scope_preserved(
                    repository, token, change=change, original=reviewed, renewed=head
                ):
                    return False
                current_projection = _current_semantic_projection(
                    repository, token, head=head, default=current_revision, read=read
                )
                try:
                    applies = _same_projected_review_scope(
                        repository,
                        token,
                        change=change,
                        head=head,
                        reviewed_head=reviewed,
                        reviewed_default=historical,
                        reviewed_tree=reviewed_tree,
                        current=current_projection,
                    )
                except (OSError, RuntimeError, TypeError, ValueError):
                    # An unavailable historical projection cannot qualify an old
                    # PASS, but the exact live projection can still be reviewed.
                    applies = False
                if applies:
                    return not review_gap_only
                if event == frontier.event:
                    report_review_gap()
                    review_gap = True
                    return True  # Scope only; no old PASS or authority is inferred.
                return False
            if (
                reviewed is None
                or historical is None
                or not openspec_review_revision_applies(
                    repository, token, change=change, reviewed_revision=reviewed, head_revision=head
                )
            ):
                return False
            if (
                event == frontier.event
                and sum(row.get("id") == event.comment_id for row in comments) == 1
                and reviewed == head
                and openspec_review_needs_integration(carrier)
                and _legacy_executor_review_gap(
                    repository,
                    token,
                    head=head,
                    reviewed_default=historical,
                    current_default=current_revision,
                    current_canonical=canonical,
                    read=read,
                    on_unavailable_target=report_review_gap,
                )
            ):
                report_review_gap()
                # Scope derivation may finish, but this is never review applicability.
                review_gap = True
                return True
            return not review_gap_only and (
                historical == current_revision
                or _marker_governed_path_scope(
                    repository,
                    token,
                    before=historical,
                    after=current_revision,
                    task_path=None,
                    allow_additive_marker=False,
                    fresh_marker_correction=True,
                )
                is not None
            )

        scoped = _ordinary_implementation_scope(
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=slices,
            branch=branch,
            pr_number=pr,
            revision=head,
            current_revision=current_revision,
            read=read,
            semantic_context=context,
        )
        if scoped is None:
            if review_gap_only or review_gap:
                return False
            correction = _reviewed_correction_marker(
                repository,
                token,
                source=source,
                frontier=frontier,
                comments=comments,
                lifecycle=lifecycle,
                slices=slices,
                branch=branch,
                revision=head,
                current_revision=current_revision,
                read=read,
                allow_open_progress=True,
            )
            if correction is None or correction[2].pr_number != pr:
                return False
            review, _, _, _, original_scope, _, _, _ = correction
            matching = [
                group
                for group in slices
                if [task_id for task_id, _ in group] == original_scope.get("scope_task_ids")
            ]
            if len(matching) != 1 or not context(review, ()):
                return False
            group = matching[0]
        else:
            _, index = scoped
            group = slices[index]
            if not any(checked for _, checked in group) and any(
                checked for later in slices[index + 1 :] for _, checked in later
            ):
                return False
        if review_gap:

            def retired_unentered_formal(record: ApplicationDecisionRecord) -> bool:
                accepted = _review_application_occurrence(
                    repository,
                    token,
                    source=source,
                    record=record,
                    comments=comments,
                    current_revision=current_revision,
                    read=read,
                )
                if accepted is None:
                    return False
                digest, outcome = accepted
                return (
                    outcome.accepted_proof is not None
                    and isinstance(outcome.recovery_artifact, ApplicationRecoveryArtifact)
                    and _stale_review_never_published(
                        repository,
                        token,
                        record=record,
                        proof=outcome.accepted_proof,
                        artifact=outcome.recovery_artifact,
                        digest=digest,
                        current_revision=current_revision,
                        read=read,
                    )
                )

            # Keep only ordinary Action preparation. No Effect/Plan is implied.
            return (
                _issue_comment_census_matches(issue, comments)
                and _executor_formal_slot_clear(
                    source, frontier, comments, observe_retirement=retired_unentered_formal
                )
                and openspec_review_projection_is_current(
                    target, token=token, issue_number=source.issue_number
                )
                and read(repository, token, f"issues/{source.issue_number}") == issue
            )
        if review_gap_only:
            return False
        # An exact already-ACCEPTED marker is the current owner, not fresh
        # preparation. Use its declared materialization only to locate it;
        # all transport authority still comes from the native source proof.
        matches = []
        possible_current_markers: list[
            tuple[ApplicationDecisionRecord, MaterializationRequest]
        ] = []
        for record in _application_decisions(comments):
            if (
                record.issue_number != source.issue_number
                or record.change != change
                or (marker := _fresh_marker_request(record)) is None
                or (marker.pr_number, marker.branch) != (pr, branch)
            ):
                continue
            if record.authorization_revision != current_revision:
                committed = _canonical_sections(
                    _content_text_at(
                        repository,
                        token,
                        path=_MARKER_SPEC_PATH,
                        revision=record.authorization_revision,
                    ).encode()
                )
                if committed is None or not _exact_fresh_marker_correction_context(
                    committed, committed
                ):
                    continue  # Same H is not the same deployed authority.
            if marker.base_sha != head:
                # This can be the already-written current marker, not a
                # pending write from H. Leave its exact readback and Quality
                # obligation with the existing Dispatch completion owner.
                if marker.files and _belongs_to_current_frontier(
                    record.request_comment_id, frontier
                ):
                    possible_current_markers.append((record, marker))
                continue
            matches.append(record)
        if matches:
            if current_dispatch_identity is None:
                return ApplicationCompletion(
                    "AMBIGUOUS", "application-completion-request-binding-ambiguous"
                )
            owners = [
                result
                for record in matches
                if (
                    result := _current_prewrite_marker_completion(
                        repository,
                        token,
                        source=source,
                        record=record,
                        default_branch=default_branch,
                        current_revision=current_revision,
                        issue_comments=comments,
                        dispatch_identity=current_dispatch_identity,
                        read=read,
                    )
                ).state
                != "ABORTED"
            ]
            if read(repository, token, f"issues/{source.issue_number}") != issue:
                return ApplicationCompletion(
                    "INVALID", "application-completion-current-issue-unavailable"
                )
            if len(owners) > 1:
                return ApplicationCompletion(
                    "AMBIGUOUS", "application-completion-request-binding-ambiguous"
                )
            if owners:
                return owners[0]
        # A checked task may need to reopen verification even on a RED H.
        # This gives the current role its ordinary dispatch opportunity only;
        # Phase A alone admits the actual exact checkbox-only mutation.
        if any(checked for _, checked in group):
            if possible_current_markers:
                live_blob = _content_sha_at(repository, token, path=path, revision=head)
                possible_current_markers = [
                    (candidate, marker)
                    for candidate, marker in possible_current_markers
                    if marker.files[0].blob_sha == live_blob
                ]
            if possible_current_markers:
                commit, parents = _proof_commit(repository, token, head)
                marker_matches_at_head = [
                    (candidate, marker)
                    for candidate, marker in possible_current_markers
                    if commit.get("message") == marker.message
                ]
                # Check the head's own authored delta before consulting any
                # earlier base; marker-only bytes carried by later code are
                # not an authored marker at this exact revision.
                if marker_matches_at_head and (
                    len(parents) != 1
                    or _proof_ancestry(repository, token, parents[0], head) != {path}
                ):
                    marker_matches_at_head = []
                for historical_record, historical_manifest in marker_matches_at_head:
                    if (
                        _proof_witness(
                            historical_manifest,
                            repository=repository,
                            token=token,
                            revision=head,
                            current_revision=historical_record.authorization_revision,
                            native_authorization_revision=historical_record.authorization_revision,
                            physical_marker_save=True,
                        )
                        == head
                    ):
                        # Only the exact written T owns its existing obligation.
                        # The same checkbox bytes in a later code save do not
                        # force it back through historical marker transport.
                        return False
            return read(repository, token, f"issues/{source.issue_number}") == issue
        # Reuse exact ordinary GREEN as a readiness signal, not as a write
        # gate or for the eventual authored result. Pending/RED H retains its
        # original Dispatch path. The observer brackets Quality with PR/refs.
        request = MaterializationRequest(
            source.issue_number, change, change, branch, head, "", (), pr
        )
        quality = observe_fresh_marker_ordinary_quality(
            repository,
            token,
            request=request,
            current_revision=current_revision,
            default_branch=default_branch,
            read=read,
        )
        return (
            quality.outcome == "PASS"
            and any(
                row.outcome == "PASS"
                and row.checkout_revision == head
                and row.source_comment_id is None
                and row.job_id is not None
                for row in quality.attempts or ()
            )
            and read(repository, token, f"issues/{source.issue_number}") == issue
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def plan_dispatch_decision(
    *,
    event: Mapping[str, object],
    default_branch_revision: str,
    decision: DispatchDecision,
    application_continuation: str | None = None,
    qualified_carrier: QualifiedCarrierPlan | None = None,
    quality_call: dict[str, str] | None = None,
) -> BridgePlan:
    identity = _request_identity(event)
    if identity is None:
        return BridgePlan(False)
    issue_number, request_comment_id = identity
    if quality_call is not None and (
        decision.disposition != "NO_WORK"
        or decision.reason != "verification-obligation-pending"
        or quality_call.get("quality_source_comment_id") != str(request_comment_id)
        or quality_call.get("quality_definition_revision") != default_branch_revision
        or application_continuation is not None
        or qualified_carrier is not None
    ):
        raise ValueError("quality call is not bound to the non-authorizing dispatch")
    return BridgePlan(
        should_emit=True,
        issue_number=issue_number,
        request_comment_id=request_comment_id,
        result_body=render_dispatch_result_document(
            request_comment_id=request_comment_id,
            default_branch_revision=default_branch_revision,
            decision=decision,
            application_continuation=application_continuation,
            qualified_carrier=qualified_carrier,
        ),
        quality_call=quality_call,
    )


def acquire_production_dispatch_decision(repository: str, token: str) -> DispatchDecision:
    return classify_dispatch(acquire_current_github_preflight(repository, token))


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _require_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a JSON object")
    return cast(Mapping[str, object], value)


def _write_outputs(path: Path, plan: BridgePlan, *, repair_admission: bool = False) -> None:
    lines = [f"should_emit={'true' if plan.should_emit else 'false'}"]
    if repair_admission:
        lines.append("repair_admission=true")
    if plan.issue_number is not None:
        lines.append(f"issue_number={plan.issue_number}")
    if plan.request_comment_id is not None:
        lines.append(f"request_comment_id={plan.request_comment_id}")
    if plan.quality_call is not None:
        lines.extend(
            f"{key}={value}"
            for key, value in plan.quality_call.items()
            if key != "quality_obligation"
        )
        print("native_quality_plan=" + json.dumps(plan.quality_call, sort_keys=True))
    else:
        print("native_quality_plan=none")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_result_payload(path: Path, plan: BridgePlan) -> None:
    if plan.should_emit and plan.result_body is not None:
        payload = (plan.result_body + "\n").encode("utf-8")
        path.write_bytes(payload)
        if plan.quality_call is not None:
            print("native_quality_result_sha256=" + hashlib.sha256(payload).hexdigest())


@dataclass(frozen=True)
class HistoricalArchiveOwner:
    """One exact accepted occurrence, not the equal participant's payload."""

    record: ApplicationDecisionRecord
    decision_sha256: str
    artifact: ApplicationRecoveryArtifact
    archive_effect: StagedEffect
    routing_effect: StagedEffect


@dataclass(frozen=True)
class HistoricalArchivePair:
    earlier: HistoricalArchiveOwner
    later: HistoricalArchiveOwner


def _historical_archive_owner(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    record: ApplicationDecisionRecord,
    comments: tuple[Mapping[str, object], ...],
    application_runs: tuple[Mapping[str, object], ...],
    read: GitHubReader,
) -> HistoricalArchiveOwner | None:
    """Recover the exact legacy archive/route projection, not a new effect plan."""
    digest = _accepted_decision_sha256(record, comments)
    if digest is None or record.result_kind != "archive-ready":
        return None
    physical = _qualified_physical_original_accepted_effects(
        record=record, source=source, repository=repository, token=token, read=read
    )
    if physical is None or physical.typed_result is None:
        return None
    runs = tuple(
        run
        for run in application_runs
        if run.get("display_title") == render_application_run_name(record.request_comment_id)
    )
    if len(runs) != 1:
        return None
    run = runs[0]
    run_id = _positive_int(run.get("id"))
    if (
        run_id is None
        or run.get("run_attempt") != 1
        or run.get("head_sha") != record.authorization_revision
        or run.get("status") != "completed"
        or run.get("conclusion") != "failure"
    ):
        return None
    jobs = github_complete_run_jobs(repository, token, run_id=run_id, run_attempt=1, read=read)
    job = None if jobs is None else jobs.single_apply
    if job is None:
        return None
    artifact = read_application_recovery_artifact(
        repository,
        token,
        run_id=run_id,
        run_attempt=1,
        job_id=job.id,
        request_comment_id=record.request_comment_id,
        accepted_decision_sha256=digest,
        read=read,
        artifact_reader=read_github_artifact_bytes,
        strict_read=True,
    )
    if artifact is None:
        return None
    from investment_strategy.scheduled_agent_application_bridge import (
        _effect_document,
        _fresh_workflow_dispatch_payload,
    )
    from investment_strategy.scheduled_agent_effects import derived_transition_effect

    document = artifact.document
    failure = document.get("failure_evidence")
    archive = _effect_document(
        "github-mutation",
        _fresh_workflow_dispatch_payload(
            issue_number=source.issue_number,
            change=record.change,
            current_revision=record.authorization_revision,
            default_branch="main",
        ),
    )
    e0 = StagedEffect(archive["kind"], archive["payload_json"])
    # The old raw worker proposed an archive marker and dispatch; the
    # Application's semantic projection stripped both and derived exactly
    # E0. Verify the original bounded proposed controls, not a fictitious
    # physically empty worker result.
    expected_marker = (
        f"ARCHIVE_REQUEST\nWorkflow: #{source.issue_number}\nChange: {record.change}"
        f"\nAction: finalize-change\nRevision: {record.authorization_revision}"
    )
    if (
        len(physical.effects) != 2
        or physical.effects[0].kind != "issue-comment"
        or json.loads(physical.effects[0].payload_json)
        != {"issue_number": source.issue_number, "body": expected_marker}
        or physical.effects[1].kind != e0.kind
        or json.loads(physical.effects[1].payload_json) != json.loads(e0.payload_json)
    ):
        return None
    e1 = derived_transition_effect(
        issue_number=source.issue_number,
        change=record.change,
        successor=next_action(physical.typed_result.action, physical.typed_result.result),
    )
    if (
        not isinstance(failure, Mapping)
        or artifact.recovery_attempt != 1
        or artifact.continuation_eligible
        or document.get("authorization_revision") != record.authorization_revision
        or document.get("current_revision") != record.authorization_revision
        or document.get("trigger_comment_id") != record.request_comment_id
        or document.get("issue_number") != record.issue_number
        or document.get("action") != record.action
        or document.get("role") != record.role
        or document.get("predecessor") is not None
        or document.get("prior_failure_evidence_sha256") != []
        or failure.get("completed_effect_indexes") != [0]
        or failure.get("completed_effect_sha256")
        != [hashlib.sha256(e0.payload_json.encode()).hexdigest()]
        or type(failure.get("failed_effect_index")) is not int
        or failure.get("failed_effect_index") != 1
        or failure.get("failed_effect_kind") != e1.kind
        or failure.get("failed_effect_sha256")
        != hashlib.sha256(e1.payload_json.encode()).hexdigest()
        or failure.get("mutation_status") != "not-complete"
        or failure.get("operation_stage") != "BEFORE-WRITE"
        or failure.get("unfinished_boundary") != "effect-precondition"
        or failure.get("write_call_entered") is not False
    ):
        return None
    return HistoricalArchiveOwner(record, digest, artifact, e0, e1)


def _archive_owner_result(
    record: ApplicationDecisionRecord,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
) -> FormalLifecycleEvent | None:
    from investment_strategy.scheduled_agent_effects import formal_application_correlation

    results = []
    for comment in comments:
        event = parse_formal_result(comment, current_revision=current_revision)
        if (
            event is not None
            and event.valid
            and is_github_actions_comment(comment)
            and event.issue_number == record.issue_number
            and event.change == record.change
            and (event.role, event.action, event.result_kind)
            == (record.role, record.action, record.result_kind)
            and event.successor == ("reviewer", "review-archive")
            and event.default_branch_revision is not None
            and event.application_correlation
            == formal_application_correlation(
                WorkerRequest(record.issue_number, record.role, record.action),
                change=record.change,
                result_kind=record.result_kind,
                current_revision=event.default_branch_revision,
                request_comment_id=record.request_comment_id,
            )
        ):
            results.append(event)
    return results[0] if len(results) == 1 else None


def _historical_archive_pair(
    repository: str,
    token: str,
    *,
    source: WorkerRequest,
    change: str,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    application_runs: tuple[Mapping[str, object], ...],
    read: GitHubReader,
) -> HistoricalArchivePair | None:
    rows = []
    for comment in comments:
        record = parse_application_decision(comment.get("body"))
        if (
            record is None
            or record.disposition != "ACCEPTED"
            or (record.issue_number, record.role, record.action, record.change)
            != (source.issue_number, source.role, source.action, change)
        ):
            continue
        stamp = _quality_time(_comment_time(comment))
        if not is_github_actions_comment(comment) or stamp is None:
            return None
        rows.append((stamp, record))
    if (
        len(rows) < 2
        or len({stamp for stamp, _ in rows}) != len(rows)
        or len({record.request_comment_id for _, record in rows}) != len(rows)
    ):
        return None
    rows.sort(key=lambda row: row[0])
    earlier, later = rows[-2:]
    if earlier[1].authorization_revision == later[1].authorization_revision:
        return None
    for stamp, before in rows[:-2]:
        if (
            _qualified_physical_original_accepted_effects(
                record=before,
                source=source,
                repository=repository,
                token=token,
                read=read,
            )
            is None
        ):
            return None
        formal = _archive_owner_result(before, comments, current_revision)
        matching = [
            row for row in comments if formal is not None and row.get("id") == formal.comment_id
        ]
        formal_time = _quality_time(_comment_time(matching[0])) if len(matching) == 1 else None
        if (
            formal is None
            or formal.revision is None
            or formal_time is None
            or not stamp < formal_time < earlier[0]
            or historical_archive_result_state(
                repository,
                token,
                record=before,
                comments=comments,
                current_revision=current_revision,
                archive_head=formal.revision,
                read=read,
            )
            != "COMPLETE"
        ):
            return None
        timeline = _paged_list(
            repository, token, f"issues/{source.issue_number}/timeline", read=read
        )
        routes = [
            row
            for row in timeline
            if row.get("event") == "labeled"
            and isinstance(row.get("label"), Mapping)
            and cast(Mapping[str, object], row["label"]).get("name") == "action:review-archive"
            and (route_time := _quality_time(row.get("created_at"))) is not None
            and formal_time < route_time < earlier[0]
        ]
        if len(routes) != 1:
            return None
        route_at = _quality_time(routes[0].get("created_at"))
        actor = routes[0].get("actor")
        if (
            route_at is None
            or not isinstance(actor, Mapping)
            or actor.get("login") != "github-actions[bot]"
        ):
            return None
        historical_comments = tuple(
            row
            for row in comments
            if (t := _quality_time(_comment_time(row))) is not None and t <= route_at
        )
        historical_timeline = tuple(
            row
            for row in timeline
            if (t := _quality_time(row.get("created_at"))) is not None and t <= route_at
        )
        qualification = build_qualification_input(
            issue_number=source.issue_number,
            change=change,
            state="open",
            current_routing=("reviewer", "review-archive"),
            comments=historical_comments,
            current_revision=before.authorization_revision,
            lifecycle_events=historical_timeline,
        )
        qualified = qualify_current_formal_consequence(qualification)
        if not qualified.qualified or qualified.event != formal:
            return None
    owners = [
        _historical_archive_owner(
            repository,
            token,
            source=source,
            record=record,
            comments=comments,
            application_runs=application_runs,
            read=read,
        )
        for _, record in (earlier, later)
    ]
    a, b = owners
    if a is None or b is None:
        return None
    if a.archive_effect == b.archive_effect or a.routing_effect != b.routing_effect:
        return None
    if (
        _authorization_ancestry(
            repository,
            token,
            authorization_revision=a.record.authorization_revision,
            current_revision=b.record.authorization_revision,
            read=read,
        )
        is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=b.record.authorization_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return None
    return HistoricalArchivePair(a, b)


def _archive_output_head(
    repository: str, token: str, *, owner: HistoricalArchiveOwner, read: GitHubReader
) -> str | None:
    revision = owner.record.authorization_revision
    source = owner.record
    runs = _complete_workflow_runs(
        repository,
        token,
        "openspec-archive.yml",
        read=read,
        event="workflow_dispatch",
        head_sha=revision,
        require_count=True,
    )
    expected = f"OpenSpec Archive archive-{source.issue_number}-{revision}"
    if runs is None:
        return None
    matching = [run for run in runs if run.get("display_title") == expected]
    if len(matching) != 1:
        return None
    run = matching[0]
    run_id = _positive_int(run.get("id"))
    attempt = _positive_int(run.get("run_attempt"))
    if (
        run_id is None
        or attempt != 1
        or run.get("head_branch") != "main"
        or run.get("path") != ".github/workflows/openspec-archive.yml"
        or run.get("event") != "workflow_dispatch"
        or run.get("head_sha") != revision
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        return None
    jobs = github_complete_job_inventory(
        repository, token, run_id=run_id, run_attempt=attempt, read=read
    )
    matches = [] if jobs is None else [job for job in jobs if job.get("name") == "archive"]
    if len(matches) != 1:
        return None
    job = matches[0]
    steps = job.get("steps")
    job_id = _positive_int(job.get("id"))
    if (
        job_id is None
        or job.get("status") != "completed"
        or job.get("conclusion") != "success"
        or not isinstance(steps, list)
    ):
        return None
    required = {
        "Verify exact archive request revision",
        "Verify archive request source Issue",
        "Verify change before archive",
        "Prepare or reuse archive branch",
        "Archive change with OpenSpec CLI",
        "Verify archive result",
        "Commit and push archive branch",
        "Prepare non-closing Archive PR linkage",
        "Emit exact Archive carrier handoff",
    }
    if any(
        len(
            [
                step
                for step in steps
                if isinstance(step, Mapping)
                and step.get("name") == name
                and step.get("conclusion") == "success"
            ]
        )
        != 1
        for name in required
    ):
        return None
    log = _github_job_log(repository, token, job_id)
    outputs: dict[str, list[str]] = {}
    for line in log.splitlines():
        match = re.fullmatch(
            r"\S+ (archive_(?:change|issue|branch|head_sha|carrier_mode))=(\S+)", line
        )
        if match:
            outputs.setdefault(match[1], []).append(match[2])
    branch = f"agent/archive-{source.change}"
    heads = outputs.get("archive_head_sha", [])
    if (
        outputs.get("archive_change") != [source.change]
        or outputs.get("archive_issue") != [str(source.issue_number)]
        or outputs.get("archive_branch") != [branch]
        or outputs.get("archive_carrier_mode") != ["reuse-open"]
        or len(heads) != 1
        or _SHA.fullmatch(heads[0]) is None
    ):
        return None
    return heads[0]


def _historical_archive_tree(
    repository: str, token: str, revision: str, *, read: GitHubReader
) -> Mapping[str, object] | None:
    from investment_strategy.scheduled_agent_archive_freshness import archive_tree_evidence_complete

    commit = read(repository, token, f"git/commits/{revision}")
    tree = commit.get("tree") if isinstance(commit, Mapping) else None
    sha = tree.get("sha") if isinstance(tree, Mapping) else None
    if not isinstance(sha, str) or _SHA.fullmatch(sha) is None:
        return None
    value = read(repository, token, f"git/trees/{sha}?recursive=1")
    return cast(Mapping[str, object], value) if archive_tree_evidence_complete(value) else None


def historical_archive_settlement(
    repository: str,
    token: str,
    *,
    pair: HistoricalArchivePair,
    owner: HistoricalArchiveOwner,
    current_revision: str,
    read: GitHubReader,
    settled_observation: bool = False,
) -> str | None:
    """One original accepted postcondition proof for result and successor consumers.

    Does not establish ordinary current archive readiness or merge authority.
    """
    from investment_strategy.scheduled_agent_archive_freshness import (
        archive_active_change_matches,
        archive_owned_requirements_still_present,
        archive_snapshot_namespace_matches,
        archive_tree_matches_change,
    )

    a, b = pair.earlier, pair.later
    # Each original dispatch must have its own exact native output; a shared
    # current branch or the later run can never stand in for A's effect.
    if owner not in (a, b):
        return None
    b_head = _archive_output_head(repository, token, owner=b, read=read)
    if b_head is None:
        return None
    original_pairs = [(b, b_head)]
    if owner == a:
        a_head = _archive_output_head(repository, token, owner=a, read=read)
        if (
            a_head is None
            or a_head == b_head
            or _authorization_ancestry(
                repository, token, authorization_revision=a_head, current_revision=b_head, read=read
            )
            is None
        ):
            return None
        original_pairs.insert(0, (a, a_head))
    trees: dict[str, Mapping[str, object]] = {}
    revisions = [current_revision]
    for original_owner, head in original_pairs:
        revisions.extend((original_owner.record.authorization_revision, head))
    for revision in dict.fromkeys(revisions):
        tree = _historical_archive_tree(repository, token, revision, read=read)
        if tree is None:
            return None
        trees[revision] = tree
    for original_owner, head in original_pairs:
        original = original_owner.record.authorization_revision
        if _authorization_ancestry(
            repository, token, authorization_revision=original, current_revision=head, read=read
        ) is None or not archive_tree_matches_change(
            trees[original], trees[head], original_owner.record.change
        ):
            return None

    def blobs(tree: Mapping[str, object]) -> dict[str, str]:
        return {
            cast(str, row["path"]): cast(str, row["sha"])
            for row in cast(list[Mapping[str, object]], tree["tree"])
            if row.get("type") == "blob"
        }

    original_blobs, archived, current = map(
        blobs, (trees[b.record.authorization_revision], trees[b_head], trees[current_revision])
    )
    archive_changes = {
        path
        for path in original_blobs.keys() | archived.keys()
        if original_blobs.get(path) != archived.get(path)
    }
    main_changes = {
        path
        for path in original_blobs.keys() | current.keys()
        if original_blobs.get(path) != current.get(path)
    }
    # Retained historical E0 is independent of current Archive merge
    # readiness. The active Change and Archive procedure must remain exact;
    # unrelated OpenSpec edits are not inputs of this accepted operation.
    if not (
        archive_active_change_matches(
            trees[b.record.authorization_revision], trees[current_revision], b.record.change
        )
        and archive_snapshot_namespace_matches(
            trees[b.record.authorization_revision], trees[current_revision], b.record.change
        )
    ):
        return None

    def exact_blob_text(blob: str | None) -> str | None:
        if blob is None:  # Only the complete Git tree proves absence.
            return None
        raw = _read_exact_ingress_blob(repository, token, blob)
        _verify_git_blob_identity(blob, raw)
        return raw.decode("utf-8")

    for path in main_changes:
        if (
            path.startswith(".github/scripts/openspec_archive")
            or path in {".github/workflows/openspec-archive.yml", ".github/openspec-version"}
            or (
                path.startswith("openspec/")
                and not path.startswith(("openspec/changes/", "openspec/specs/"))
            )
        ):
            return None
        if path in archive_changes and re.fullmatch(r"openspec/specs/[^/]+/spec\.md", path):
            # Compare the Archive-owned requirements' original preimage to
            # the live spec. The same canonical owner validates postimages
            # after ordinary merge; reversing source/archive here validates
            # only the preimage of the changes made by the historical E0.
            try:
                if not archive_owned_requirements_still_present(
                    exact_blob_text(archived.get(path)),
                    exact_blob_text(original_blobs.get(path)),
                    exact_blob_text(current.get(path)),
                ):
                    return None
            except (HTTPError, OSError, RuntimeError, ValueError):
                return None
            continue
        if any(
            path == other or path.startswith(other + "/") or other.startswith(path + "/")
            for other in archive_changes
        ):
            return None
    # Before any missing effect, prove the actual live target. A consumed
    # historical pair is instead bound to its immutable native original
    # outputs and exact formal results at the settlement revision; the same
    # live Archive can legitimately be refreshed by a later ordinary owner.
    if not settled_observation and not _historical_archive_target_matches(
        repository,
        token,
        record=b.record,
        archive_head=b_head,
        read=read,
    ):
        return None
    return b_head


def _historical_archive_target_matches(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    archive_head: str,
    read: GitHubReader,
) -> bool:
    from investment_strategy.scheduled_agent_effects import archive_pr_identity_matches

    branch = f"agent/archive-{record.change}"
    ref = read(repository, token, f"git/ref/heads/{branch}")
    ref_object = ref.get("object") if isinstance(ref, Mapping) else None
    if not isinstance(ref_object, Mapping) or ref_object.get("sha") != archive_head:
        return False
    repo_owner = repository.split("/", 1)[0]
    prs = _paged_list(
        repository,
        token,
        f"pulls?state=all&head={quote(f'{repo_owner}:{branch}', safe='')}&base=main",
        read=read,
    )
    number = _positive_int(prs[0].get("number")) if len(prs) == 1 else None
    pr = None if number is None else read(repository, token, f"pulls/{number}")
    return not (
        not isinstance(pr, Mapping)
        or pr.get("number") != number
        or pr.get("draft") is not False
        or not archive_pr_identity_matches(
            pr,
            repository=repository,
            issue_number=record.issue_number,
            change=record.change,
            branch=branch,
            branch_sha=archive_head,
            default_branch="main",
        )
    )


def _archive_repair_scope_is_deployed(
    repository: str,
    token: str,
    *,
    pr: Mapping[str, object],
    repair_head: str,
    current_revision: str,
    read: GitHubReader,
) -> bool:
    merge = pr.get("merge_commit_sha")
    number = _positive_int(pr.get("number"))
    if (
        number is None
        or pr.get("state") != "closed"
        or pr.get("merged") is not True
        or pr.get("draft") is not False
        or not isinstance(merge, str)
        or _SHA.fullmatch(merge) is None
        or _authorization_ancestry(
            repository, token, authorization_revision=repair_head, current_revision=merge, read=read
        )
        is None
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=merge,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return False
    files = _paged_list(repository, token, f"pulls/{number}/files", read=read)
    required = {
        "src/investment_strategy/issue_comment_bridge.py",
        "src/investment_strategy/scheduled_agent_application_bridge.py",
        "src/investment_strategy/scheduled_agent_effects.py",
        ".github/workflows/scheduled-agent-application.yml",
    }
    paths = [entry.get("filename") for entry in files]
    if (
        not required.issubset(paths)
        or any(not isinstance(path, str) for path in paths)
        or len(set(paths)) != len(paths)
        or any(
            str(path).startswith("openspec/changes/repair-native-workflow-occurrence-continuation/")
            for path in paths
        )
    ):
        return False
    for path in sorted(required):
        at_repair = read(repository, token, f"contents/{path}?ref={repair_head}")
        at_current = read(repository, token, f"contents/{path}?ref={current_revision}")
        if (
            not isinstance(at_repair, Mapping)
            or not isinstance(at_current, Mapping)
            or not isinstance(at_repair.get("sha"), str)
            or _SHA.fullmatch(cast(str, at_repair["sha"])) is None
            or at_repair.get("sha") != at_current.get("sha")
        ):
            return False
    return True


def _historical_marker_no_admission(
    repository: str,
    token: str,
    *,
    marker_id: int,
    dispatch_runs: tuple[Mapping[str, object], ...],
    application_runs: tuple[Mapping[str, object], ...],
    read: GitHubReader,
) -> bool:
    """Retire only a proven native pre-effect rejection, never a missing run."""

    def job_for(
        runs: tuple[Mapping[str, object], ...],
        *,
        title: str,
        name: str,
        path: str,
    ) -> Mapping[str, object] | None:
        matching = [run for run in runs if run.get("display_title") == title]
        if len(matching) != 1:
            return None
        run = matching[0]
        run_id = _positive_int(run.get("id"))
        if (
            run_id is None
            or run.get("run_attempt") != 1
            or run.get("status") != "completed"
            or run.get("event") != "issue_comment"
            or run.get("path") != path
            or run.get("head_branch") != "main"
        ):
            return None
        jobs = github_complete_job_inventory(
            repository, token, run_id=run_id, run_attempt=1, read=read
        )
        selected = [] if jobs is None else [job for job in jobs if job.get("name") == name]
        if len(selected) != 1 or selected[0].get("status") != "completed":
            return None
        artifacts = github_run_artifact_inventory(
            read(repository, token, f"actions/runs/{run_id}/artifacts?per_page=100")
        )
        return selected[0] if artifacts == () else None

    def step_conclusions(job: Mapping[str, object]) -> dict[object, object]:
        steps = job.get("steps")
        return (
            {
                step.get("name"): step.get("conclusion")
                for step in steps
                if isinstance(step, Mapping)
            }
            if isinstance(steps, list)
            else {}
        )

    def logged(job: Mapping[str, object], messages: set[str]) -> bool:
        job_id = _positive_int(job.get("id"))
        if job_id is None:
            return False
        return any(
            line in messages
            or any(
                re.fullmatch(r"\S+ " + re.escape(message), line) is not None for message in messages
            )
            for line in _github_job_log(repository, token, job_id).splitlines()
        )

    application = job_for(
        application_runs,
        title=render_application_run_name(marker_id),
        name="apply",
        path=".github/workflows/scheduled-agent-application.yml",
    )
    if application is None:
        return False
    if application.get("conclusion") == "failure":
        # The new Application itself owns the marker, so its own exact
        # pre-effect diagnostic and skipped evidence writers are sufficient.
        steps = step_conclusions(application)
        return (
            steps.get("Freshly authorize and apply repository-owned effects") == "failure"
            and steps.get("Upload exact application recovery evidence") == "skipped"
            and steps.get("Upload pre-ACCEPT or interrupted application exception evidence")
            == "skipped"
            and logged(
                application,
                {
                    "NO_WRITE: runtime-repair-marker-invalid",
                    "NO_WRITE: runtime-repair-source-unqualified",
                    "NO_WRITE: runtime-repair-native-run-unqualified",
                },
            )
        )
    if application.get("conclusion") != "skipped":
        return False
    # The old Application job was skipped. Independently prove its original
    # Bridge marker rejected intake before emitting any evidence/result.
    bridge = job_for(
        dispatch_runs,
        title=render_dispatch_run_name(marker_id),
        name="bridge",
        path=".github/workflows/scheduled-agent-bridge.yml",
    )
    if bridge is None:
        return False
    steps = step_conclusions(bridge)
    if (
        steps.get("Upload qualified non-writing Runtime repair admission") != "skipped"
        or steps.get("Upload exact run-scoped machine dispatch result") != "skipped"
    ):
        return False
    if bridge.get("conclusion") == "failure":
        return steps.get("Plan exact correlated machine dispatch decision") == "failure" and logged(
            bridge, {"Native R9 repair intake is not source-qualified; no work emitted."}
        )
    return (
        bridge.get("conclusion") == "success"
        and steps.get("Plan exact correlated machine dispatch decision") == "success"
        and logged(bridge, {"NO_WRITE: runtime-repair-application-owned"})
    )


@dataclass(frozen=True)
class RuntimeRepairAdmission:
    """A native-Human-qualified, non-writing maintenance handoff only."""

    source: WorkerRequest
    change: str
    authorization_revision: str
    trigger_comment_id: int
    accepted_request_comment_id: int
    accepted_decision_sha256: str
    accepted_worker_sha256: str
    repair_pr: int
    repair_head: str
    result_state: str
    reason: str
    frontier_proof: RecoveryProofResult
    # Existing Application-validated native Run/Job/Artifact identity; this
    # handoff cannot be upgraded from a bare status or a synthetic DAG proof.
    source_artifact: ApplicationRecoveryArtifact | ApplicationExceptionArtifact
    historical_archive: HistoricalArchivePair | None = None
    archive_settlement: HistoricalArchiveSettlement | None = None
    historical_comments: tuple[Mapping[str, object], ...] = ()


def qualify_runtime_repair_admission(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    read: GitHubReader = _github_json,
    qualify: Callable[..., ApplicationCompletion] = qualify_application_completion,
    settled_observation: bool = False,
) -> RuntimeRepairAdmission | None:
    """Consume a native Human issue_comment without emitting any repository Effect.

    The existing Application remains the one accepted-intent/evidence owner.
    This qualified intake is not approval to patch a PR or replay an Effect.
    The external Human maintenance interaction must fresh-reauthorize writes.
    """

    comment = event.get("comment")
    event_issue = event.get("issue")
    sender = event.get("sender")
    event_repo = event.get("repository")
    if (
        repository != "royhsu-work/investment-strategy"
        or _SHA.fullmatch(current_revision) is None
        or event.get("action") != "created"
        or not isinstance(comment, Mapping)
        or not isinstance(event_issue, Mapping)
        or "pull_request" in event_issue
        or not isinstance(sender, Mapping)
        or not isinstance(event_repo, Mapping)
        or event_repo.get("full_name") != repository
        or event_repo.get("default_branch") != "main"
    ):
        return None
    raw_body = comment.get("body")
    if not isinstance(raw_body, str):
        return None
    fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(raw_body)
    if fields is None:
        return None
    issue_number = _positive_int_string(fields["Issue"])
    request_comment_id = _positive_int_string(fields["Accepted-Request-Comment"])
    repair_pr = _positive_int_string(fields["Repair-PR"])
    trigger_comment_id = _positive_int(comment.get("id"))
    actor = comment.get("user")
    native_actor = actor.get("login") if isinstance(actor, Mapping) else None
    owner = repository.split("/", 1)[0]
    if (
        issue_number is None
        or request_comment_id is None
        or repair_pr is None
        or trigger_comment_id is None
        or issue_number != event_issue.get("number")
        or not isinstance(actor, Mapping)
        or native_actor != owner
        or actor.get("type") != "User"
        or sender.get("login") != owner
        or sender.get("id") != actor.get("id")
        or _positive_int(actor.get("id")) is None
        or comment.get("performed_via_github_app") is not None
        or _SHA.fullmatch(fields["Repair-HEAD"]) is None
        or re.fullmatch(r"[0-9a-f]{64}", fields["Accepted-Decision-SHA256"]) is None
    ):
        return None
    try:
        role = role_for(ModelAction(fields["Action"])).value
    except ValueError:
        return None
    source = WorkerRequest(issue_number, role, fields["Action"])
    historical_archive = (source.role, source.action) == ("lead", "finalize-change")
    native = read(repository, token, f"issues/comments/{trigger_comment_id}")
    main_ref = read(repository, token, "git/ref/heads/main")
    current_issue = read(repository, token, f"issues/{issue_number}")
    pr = read(repository, token, f"pulls/{repair_pr}")
    if not all(isinstance(value, Mapping) for value in (native, main_ref, current_issue, pr)):
        return None
    native = cast(Mapping[str, object], native)
    main_ref = cast(Mapping[str, object], main_ref)
    current_issue = cast(Mapping[str, object], current_issue)
    pr = cast(Mapping[str, object], pr)
    native_user = native.get("user")
    main_object = main_ref.get("object")
    pr_head = pr.get("head")
    pr_base = pr.get("base")
    head_repo = pr_head.get("repo") if isinstance(pr_head, Mapping) else None
    base_repo = pr_base.get("repo") if isinstance(pr_base, Mapping) else None
    if (
        native.get("id") != trigger_comment_id
        or native.get("body") != comment.get("body")
        or native.get("issue_url")
        != f"https://api.github.com/repos/{repository}/issues/{issue_number}"
        or not isinstance(native_user, Mapping)
        or native_user.get("login") != owner
        or native_user.get("id") != actor.get("id")
        or native.get("performed_via_github_app") is not None
        or not isinstance(main_object, Mapping)
        or main_object.get("sha") != current_revision
        or pr.get("number") != repair_pr
        or (not historical_archive and (pr.get("state") != "open" or pr.get("merged") is not False))
        or not isinstance(pr_head, Mapping)
        or pr_head.get("sha") != fields["Repair-HEAD"]
        or not isinstance(head_repo, Mapping)
        or head_repo.get("full_name") != repository
        or not isinstance(pr_base, Mapping)
        or pr_base.get("ref") != "main"
        or not isinstance(base_repo, Mapping)
        or base_repo.get("full_name") != repository
    ):
        return None
    observation = normalize_github_issue(current_issue)
    if (
        observation is None
        or not observation.authoritative
        or (not settled_observation and observation.state != "open")
        or observation.change != fields["Change"]
        or (
            observation.routing != (source.role, source.action)
            and not (
                historical_archive
                and (settled_observation or observation.routing == ("reviewer", "review-archive"))
            )
        )
    ):
        return None
    if historical_archive:
        if (
            native.get("author_association") != "OWNER"
            or native_user.get("type") != "User"
            or "performed_via_github_app" not in comment
            or "performed_via_github_app" not in native
            or native.get("created_at") != comment.get("created_at")
            or native.get("updated_at") != comment.get("updated_at")
            or native.get("created_at") != native.get("updated_at")
            or _quality_time(native.get("created_at")) is None
            or (
                not settled_observation
                and not _archive_repair_scope_is_deployed(
                    repository,
                    token,
                    pr=pr,
                    repair_head=fields["Repair-HEAD"],
                    current_revision=current_revision,
                    read=read,
                )
            )
        ):
            return None
        comments = _paged_list(
            repository,
            token,
            f"issues/{issue_number}/comments?sort=created&direction=asc",
            read=read,
        )
        applications = _complete_workflow_runs(
            repository,
            token,
            _APPLICATION_WORKFLOW,
            read=read,
            require_count=True,
        )
        dispatches = _complete_workflow_runs(
            repository,
            token,
            _DISPATCH_WORKFLOW,
            read=read,
            require_count=True,
        )
        if applications is None or dispatches is None:
            return None
        marker_scope_time = _quality_time(native.get("created_at"))
        source_comments = (
            tuple(
                row
                for row in comments
                if (t := _quality_time(_comment_time(row))) is not None
                and marker_scope_time is not None
                and t <= marker_scope_time
            )
            if settled_observation
            else comments
        )
        pair = _historical_archive_pair(
            repository,
            token,
            source=source,
            change=fields["Change"],
            comments=source_comments,
            current_revision=current_revision,
            application_runs=applications,
            read=read,
        )
        if pair is None:
            return None
        owners = (pair.earlier, pair.later)
        selected = [item for item in owners if item.record.request_comment_id == request_comment_id]
        if len(selected) != 1 or selected[0].decision_sha256 != fields["Accepted-Decision-SHA256"]:
            return None
        item = selected[0]
        marker_time = _quality_time(native.get("created_at"))
        decision_rows = [
            row
            for row in comments
            if parse_application_decision(row.get("body")) == item.record
            and is_github_actions_comment(row)
        ]
        decision_time = (
            _quality_time(_comment_time(decision_rows[0])) if len(decision_rows) == 1 else None
        )
        if (
            marker_time is None
            or decision_time is None
            or marker_time <= decision_time
            or len(
                [
                    row
                    for row in comments
                    if row.get("id") == trigger_comment_id
                    and row.get("body") == native.get("body")
                    and row.get("created_at") == native.get("created_at")
                    and row.get("updated_at") == native.get("updated_at")
                ]
            )
            != 1
        ):
            return None
        later_result = _archive_owner_result(pair.later.record, comments, current_revision)
        b_marker_time = marker_time if item == pair.later else None
        settled_later_markers = 0
        later_result_time = None
        if later_result is not None:
            result_rows = [row for row in comments if row.get("id") == later_result.comment_id]
            later_result_time = (
                _quality_time(_comment_time(result_rows[0])) if len(result_rows) == 1 else None
            )
        earlier_result = _archive_owner_result(pair.earlier.record, comments, current_revision)
        earlier_rows = [
            row
            for row in comments
            if earlier_result is not None and row.get("id") == earlier_result.comment_id
        ]
        earlier_result_time = (
            _quality_time(_comment_time(earlier_rows[0])) if len(earlier_rows) == 1 else None
        )
        settlement_revision = current_revision
        if settled_observation:
            # No new authority from the marker: only prove the completed
            # consumption under the applicable default at each actual formal
            # publication, then establish ancestry to the fresh default.
            if (
                item != pair.earlier
                or earlier_result_time is None
                or earlier_result is None
                or later_result is None
                or earlier_result.default_branch_revision is None
                or later_result.default_branch_revision is None
                or _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=later_result.default_branch_revision,
                    current_revision=earlier_result.default_branch_revision,
                    read=read,
                )
                is None
            ):
                return None
            for revision in dict.fromkeys(
                (later_result.default_branch_revision, earlier_result.default_branch_revision)
            ):
                if _authorization_ancestry(
                    repository,
                    token,
                    authorization_revision=revision,
                    current_revision=current_revision,
                    read=read,
                ) is None or not _archive_repair_scope_is_deployed(
                    repository,
                    token,
                    pr=pr,
                    repair_head=fields["Repair-HEAD"],
                    current_revision=revision,
                    read=read,
                ):
                    return None
            settlement_revision = earlier_result.default_branch_revision
        if item == pair.earlier and (
            later_result_time is None
            or (not settled_observation and observation.routing != ("reviewer", "review-archive"))
            or marker_time <= later_result_time
        ):
            return None
        # A completed B marker has a unique native source and precedes its
        # own exact result. An extra matching marker is not a second owner.
        for row in comments:
            marker_body = row.get("body")
            marker_id = _positive_int(row.get("id"))
            if (
                not isinstance(marker_body, str)
                or marker_body.splitlines()[:1] != [RUNTIME_REPAIR_REQUEST_WIRE.marker]
                or marker_id == trigger_comment_id
            ):
                continue
            old_fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(marker_body)
            stamp = _quality_time(row.get("created_at"))
            if (
                item == pair.earlier
                and later_result_time is not None
                and stamp is not None
                and stamp < later_result_time
                and old_fields is not None
                and old_fields["Issue"] == str(issue_number)
                and old_fields["Change"] == fields["Change"]
                and old_fields["Action"] == source.action
                and old_fields["Accepted-Request-Comment"]
                == str(pair.later.record.request_comment_id)
                and old_fields["Accepted-Decision-SHA256"] == pair.later.decision_sha256
                and old_fields["Repair-PR"] == fields["Repair-PR"]
                and old_fields["Repair-HEAD"] == fields["Repair-HEAD"]
            ):
                observed = read(repository, token, f"issues/comments/{marker_id}")
                actor = observed.get("user") if isinstance(observed, Mapping) else None
                if (
                    not isinstance(observed, Mapping)
                    or not isinstance(actor, Mapping)
                    or actor.get("login") != owner
                    or actor.get("type") != "User"
                    or observed.get("author_association") != "OWNER"
                    or "performed_via_github_app" not in observed
                    or observed["performed_via_github_app"] is not None
                    or observed.get("id") != marker_id
                    or observed.get("issue_url")
                    != f"https://api.github.com/repos/{repository}/issues/{issue_number}"
                    or observed.get("body") != marker_body
                    or observed.get("created_at") != row.get("created_at")
                    or observed.get("updated_at") != row.get("created_at")
                ):
                    return None
                settled_later_markers += 1
                b_marker_time = stamp
                continue
            if marker_id is None or not _historical_marker_no_admission(
                repository,
                token,
                marker_id=marker_id,
                dispatch_runs=dispatches,
                application_runs=applications,
                read=read,
            ):
                return None
        if b_marker_time is None or (item == pair.earlier and settled_later_markers != 1):
            return None
        routes = _historical_archive_route_events(
            repository,
            token,
            issue_number=issue_number,
            marker_at=b_marker_time,
            read=read,
            through=earlier_result_time if settled_observation else None,
        )
        if (
            routes is None
            or (settled_observation and len(routes) != 2)
            or (
                not settled_observation
                and bool(routes) != (observation.routing == ("reviewer", "review-archive"))
            )
        ):
            return None
        archive_head = historical_archive_settlement(
            repository,
            token,
            pair=pair,
            owner=item,
            current_revision=settlement_revision,
            read=read,
            settled_observation=settled_observation,
        )
        if archive_head is None:
            return None
        result_ids = []
        for settled_owner in (pair.later, pair.earlier):
            state = historical_archive_result_state(
                repository,
                token,
                record=settled_owner.record,
                comments=comments,
                current_revision=current_revision,
                archive_head=archive_head,
                read=read,
            )
            if state == "CONFLICT" or (state == "COMPLETE" and not routes):
                return None
            if state == "COMPLETE":
                formal_event = _archive_owner_result(
                    settled_owner.record, comments, current_revision
                )
                if formal_event is None or formal_event.comment_id is None:
                    return None
                result_ids.append(formal_event.comment_id)
            elif settled_owner == pair.later and item == pair.earlier:
                return None
        settlement = HistoricalArchiveSettlement(
            issue_number,
            fields["Change"],
            current_revision,
            item.record.request_comment_id,
            item.record.authorization_revision,
            archive_head,
            routes,
            tuple(result_ids),
            b_marker_time.isoformat(),
        )
        # The original checkpoint holds routing before write. Return its own
        # typed remaining obligation, not a status-derived write permission.
        historical_frontier = RecoveryProofResult(
            "UNKNOWN",
            "SUCCESSOR",
            RecoveryEvidenceNode("SUCCESSOR", item.routing_effect, None, write_call_entered=False),
            "SUCCESSOR",
            frontier_index=1,
        )
        return RuntimeRepairAdmission(
            source,
            item.record.change,
            item.record.authorization_revision,
            trigger_comment_id,
            item.record.request_comment_id,
            item.decision_sha256,
            item.record.worker_result_sha256,
            repair_pr,
            fields["Repair-HEAD"],
            "INVALID",
            "historical-archive-owner-qualified",
            historical_frontier,
            item.artifact,
            pair,
            settlement,
            comments,
        )
    # Application owns the unique native accepted-decision inventory and SHA.
    # Bridge consumes that result; a second GET is neither atomic nor authority.
    completion = qualify(
        repository,
        token,
        source=source,
        current_revision=current_revision,
        read=read,
    )
    accepted = completion.accepted_record
    if (
        accepted is None
        or completion.accepted_decision_sha256 != fields["Accepted-Decision-SHA256"]
        or accepted.disposition != "ACCEPTED"
        or accepted.request_comment_id != request_comment_id
        or (accepted.issue_number, accepted.change, accepted.role, accepted.action)
        != (issue_number, fields["Change"], source.role, source.action)
    ):
        return None
    # Eligibility comes from the Application-owned typed proof, not a
    # Bridge status/reason allowlist. A missing or mismatched accepted source
    # cannot become a positive repair admission just because it is INVALID.
    proof = completion.accepted_proof
    if proof is None:
        return None
    repair_frontier = proof.runtime_repair_frontier
    artifact = completion.recovery_artifact
    # Both Application artifact readers independently qualify the native
    # Run/Job/Artifact, but their documents use distinct stage schemas:
    # recovery carries authorization_revision; exception carries change.
    # Compare the common accepted identity once, then its typed schema field.
    if repair_frontier is None or not isinstance(
        artifact, (ApplicationRecoveryArtifact, ApplicationExceptionArtifact)
    ):
        return None
    if (
        artifact.request_comment_id != request_comment_id
        or artifact.accepted_decision_sha256 != fields["Accepted-Decision-SHA256"]
        or (
            artifact.document.get("issue_number"),
            artifact.document.get("role"),
            artifact.document.get("action"),
        )
        != (accepted.issue_number, accepted.role, accepted.action)
        or (
            artifact.document.get("authorization_revision")
            if isinstance(artifact, ApplicationRecoveryArtifact)
            else artifact.document.get("change")
        )
        != (
            accepted.authorization_revision
            if isinstance(artifact, ApplicationRecoveryArtifact)
            else accepted.change
        )
        or completion.request_comment_id != request_comment_id
        or completion.state != ("RESUMABLE" if proof.continuation == "OBSERVE" else "INVALID")
    ):
        return None
    return RuntimeRepairAdmission(
        source=source,
        change=accepted.change,
        authorization_revision=accepted.authorization_revision,
        trigger_comment_id=trigger_comment_id,
        accepted_request_comment_id=request_comment_id,
        accepted_decision_sha256=fields["Accepted-Decision-SHA256"],
        accepted_worker_sha256=accepted.worker_result_sha256,
        repair_pr=repair_pr,
        repair_head=fields["Repair-HEAD"],
        result_state=completion.state,
        reason=completion.reason,
        frontier_proof=repair_frontier,
        source_artifact=artifact,
    )


def _historical_archive_route_events(
    repository: str,
    token: str,
    *,
    issue_number: int,
    marker_at: datetime,
    read: GitHubReader,
    through: datetime | None = None,
) -> tuple[int, ...] | None:
    """Only the exact single E1 transition after the native B marker is usable."""
    timeline = _paged_list(repository, token, f"issues/{issue_number}/timeline", read=read)
    routes = []
    for row in timeline:
        kind = row.get("event")
        label = row.get("label")
        label_name = label.get("name") if isinstance(label, Mapping) else None
        if kind not in {"labeled", "unlabeled", "closed", "reopened"} or (
            kind in {"labeled", "unlabeled"}
            and isinstance(label_name, str)
            and not label_name.startswith("action:")
        ):
            continue
        stamp = _quality_time(row.get("created_at"))
        if stamp is None:
            return None
        if stamp <= marker_at or (through is not None and stamp > through):
            continue
        actor = row.get("actor")
        event_id = _positive_int(row.get("id"))
        if (
            event_id is None
            or not isinstance(actor, Mapping)
            or actor.get("login") != "github-actions[bot]"
        ):
            return None
        routes.append((stamp, event_id, kind, label_name))
    if not routes:
        return ()
    routes.sort(key=lambda row: (row[0], row[1]))
    if (
        len(routes) != 2
        or routes[0][1] == routes[1][1]
        or tuple((row[2], row[3]) for row in routes)
        != (("unlabeled", "action:finalize-change"), ("labeled", "action:review-archive"))
    ):
        return None
    return (routes[0][1], routes[1][1])


def refresh_historical_archive_settlement(
    repository: str,
    token: str,
    *,
    admission: RuntimeRepairAdmission,
    read: GitHubReader,
) -> HistoricalArchiveSettlement | None:
    """Re-observe mutable scope; exact immutable Git/native evidence stays reusable."""
    settlement = admission.archive_settlement
    pair = admission.historical_archive
    if settlement is None or pair is None or settlement.archive_head is None:
        return None
    marker_at = settlement.routing_marker_created_at
    if marker_at is None:
        return None
    ref = read(repository, token, "git/ref/heads/main")
    obj = ref.get("object") if isinstance(ref, Mapping) else None
    if not isinstance(obj, Mapping) or obj.get("sha") != settlement.current_revision:
        return None
    issue = read(repository, token, f"issues/{settlement.issue_number}")
    observation = normalize_github_issue(issue) if isinstance(issue, Mapping) else None
    if (
        observation is None
        or not observation.authoritative
        or observation.state != "open"
        or observation.change != settlement.change
        or observation.routing not in {("lead", "finalize-change"), ("reviewer", "review-archive")}
    ):
        return None
    comments = _paged_list(
        repository,
        token,
        f"issues/{settlement.issue_number}/comments?sort=created&direction=asc",
        read=read,
    )
    # Any new/edited comment, ACCEPT or marker may change current authority.
    # The exact original comment inventory is immutable for this boundary.
    if comments != admission.historical_comments:
        return None
    routes = _historical_archive_route_events(
        repository,
        token,
        issue_number=settlement.issue_number,
        marker_at=datetime.fromisoformat(marker_at),
        read=read,
    )
    if (
        routes is None
        or bool(routes) != (observation.routing == ("reviewer", "review-archive"))
        or not _historical_archive_target_matches(
            repository,
            token,
            record=pair.later.record,
            archive_head=settlement.archive_head,
            read=read,
        )
    ):
        return None
    if settlement.route_event_ids and settlement.route_event_ids != routes:
        return None
    return replace(settlement, route_event_ids=routes)


def historical_archive_result_state(
    repository: str,
    token: str,
    *,
    record: ApplicationDecisionRecord,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    archive_head: str,
    read: GitHubReader,
) -> Literal["COMPLETE", "MISSING", "CONFLICT"]:
    """The same formal result/postcondition reader serves recovery and fresh selection."""
    prefix = f"Application-Correlation: application:{record.request_comment_id}:"
    candidates = [
        row
        for row in comments
        if isinstance(row.get("body"), str)
        and any(line.startswith(prefix) for line in cast(str, row["body"]).splitlines())
    ]
    if not candidates:
        return "MISSING"
    if len(candidates) != 1:
        return "CONFLICT"
    event = _archive_owner_result(record, comments, current_revision)
    if (
        event is None
        or event.default_branch_revision is None
        or event.revision != archive_head
        or _authorization_ancestry(
            repository,
            token,
            authorization_revision=event.default_branch_revision,
            current_revision=current_revision,
            read=read,
        )
        is None
    ):
        return "CONFLICT"
    native = read(repository, token, f"issues/comments/{event.comment_id}")
    if (
        not isinstance(native, Mapping)
        or not is_github_actions_comment(native)
        or native.get("id") != event.comment_id
        or native.get("body") != candidates[0].get("body")
        or native.get("issue_url")
        != f"https://api.github.com/repos/{repository}/issues/{record.issue_number}"
        or native.get("created_at") != native.get("updated_at")
    ):
        return "CONFLICT"
    return "COMPLETE"


def qualify_historical_archive_successor(
    repository: str,
    token: str,
    *,
    issue_number: int,
    change: str,
    comments: tuple[Mapping[str, object], ...],
    current_revision: str,
    read: GitHubReader,
    current_routing: tuple[str, str] | None = ("reviewer", "review-archive"),
) -> HistoricalArchiveSettlement | None:
    """Fresh normal caller only: pending exact owners cannot be hidden by routing."""
    source = WorkerRequest(issue_number, "lead", "finalize-change")
    pending = HistoricalArchiveSettlement(issue_number, change, current_revision)
    candidates = []
    for row in comments:
        record = parse_application_decision(row.get("body"))
        if (
            record is not None
            and record.disposition == "ACCEPTED"
            and (record.issue_number, record.change, record.role, record.action, record.result_kind)
            == (issue_number, change, source.role, source.action, "archive-ready")
            and is_github_actions_comment(row)
        ):
            stamp = _quality_time(_comment_time(row))
            if stamp is None:
                return pending
            candidates.append((stamp, record))
    if len(candidates) < 2:
        return None
    if len({stamp for stamp, _ in candidates}) != len(candidates):
        return pending
    candidates.sort(key=lambda row: row[0])

    def result_time(event: FormalLifecycleEvent) -> datetime | None:
        rows = [row for row in comments if row.get("id") == event.comment_id]
        return _quality_time(_comment_time(rows[0])) if len(rows) == 1 else None

    reversed_pairs = []
    for (_, earlier), (_, later) in zip(candidates, candidates[1:], strict=False):
        first = _archive_owner_result(earlier, comments, current_revision)
        second = _archive_owner_result(later, comments, current_revision)
        first_at = None if first is None else result_time(first)
        second_at = None if second is None else result_time(second)
        if first_at is not None and second_at is not None and first_at > second_at:
            reversed_pairs.append((earlier, later))
    if len(reversed_pairs) > 1:
        return pending
    if not reversed_pairs:
        a, b = candidates[-2][1], candidates[-1][1]
        if current_routing == ("reviewer", "review-archive") and (
            _archive_owner_result(a, comments, current_revision) is None
            or _archive_owner_result(b, comments, current_revision) is None
        ):
            return pending
        return None
    a, b = reversed_pairs[0]
    # Reversed result publication is only admissible via exact original
    # historical marker source and the same accepted-owner proof.
    markers = []
    for row in comments:
        body = row.get("body")
        fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(body) if isinstance(body, str) else None
        if (
            fields is not None
            and fields["Accepted-Request-Comment"] == str(a.request_comment_id)
            and fields["Accepted-Decision-SHA256"] == _accepted_decision_sha256(a, comments)
        ):
            markers.append(row)
    if len(markers) != 1:
        return pending
    marker = markers[0]
    actor = marker.get("user")
    if not isinstance(actor, Mapping):
        return pending
    event: dict[str, object] = {
        "action": "created",
        "repository": {"full_name": repository, "default_branch": "main"},
        "issue": {"number": issue_number},
        "sender": actor,
        "comment": marker,
    }
    admission = qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=token,
        current_revision=current_revision,
        read=read,
        settled_observation=True,
    )
    pair = None if admission is None else admission.historical_archive
    if pair is None or pair.earlier.record != a or pair.later.record != b:
        return pending
    settlement = None if admission is None else admission.archive_settlement
    if (
        settlement is None
        or settlement.archive_head is None
        or len(settlement.result_comment_ids) != 2
        or len(settlement.route_event_ids) != 2
    ):
        return pending
    return settlement


def bind_historical_archive_settlement(
    qualification: QualificationInput,
    comments: tuple[Mapping[str, object], ...],
    *,
    repository: str,
    token: str,
    read: GitHubReader,
) -> QualificationInput:
    """The existing qualification input is the sole consumer binding."""
    if qualification.current_revision is None or qualification.change == "unset":
        return qualification
    if qualification.historical_archive is not None:
        return qualification
    proof = qualify_historical_archive_successor(
        repository,
        token,
        issue_number=qualification.issue_number,
        change=qualification.change,
        comments=comments,
        current_revision=qualification.current_revision,
        read=read,
        current_routing=qualification.current_routing,
    )
    return qualification if proof is None else replace(qualification, historical_archive=proof)


def _runtime_repair_admission_document(
    admission: RuntimeRepairAdmission, *, repository: str
) -> dict[str, object]:
    """One canonical snapshot for emission and fresh Human/Runtime consumption.

    This is a description of evidence, not an Effect or repair authorization.
    """
    evidence_kind = (
        "recovery"
        if isinstance(admission.source_artifact, ApplicationRecoveryArtifact)
        else "exception"
    )
    proof = admission.frontier_proof
    witness = proof.witness
    stage = witness.stage if isinstance(witness, TypedEvidenceError) else None
    if (
        isinstance(witness, RecoveryEvidenceNode)
        and witness.materialization_observation is not None
    ):
        stage = f"MATERIALIZATION_{witness.materialization_observation.disposition}"
    document: dict[str, object] = {
        "schema": "scheduled-agent-runtime-repair-admission/v1",
        "source": {
            "repository": repository,
            "issue_number": admission.source.issue_number,
            "role": admission.source.role,
            "action": admission.source.action,
            "change": admission.change,
            "authorization_revision": admission.authorization_revision,
            "human_comment_id": admission.trigger_comment_id,
            "accepted_request_comment_id": admission.accepted_request_comment_id,
            "accepted_decision_sha256": admission.accepted_decision_sha256,
            "accepted_worker_sha256": admission.accepted_worker_sha256,
        },
        "repair_target": {"pr_number": admission.repair_pr, "head_sha": admission.repair_head},
        "native_application": {
            "run_id": admission.source_artifact.run_id,
            "run_attempt": admission.source_artifact.run_attempt,
            "job_id": admission.source_artifact.job_id,
            "artifact_id": admission.source_artifact.artifact_id,
            "artifact_digest": admission.source_artifact.artifact_digest,
            "recovery_episode_sha256": admission.source_artifact.recovery_episode_sha256,
            "kind": evidence_kind,
        },
        "frontier": {
            "obligation": proof.remaining_obligation,
            "disposition": proof.disposition,
            "ordinal": proof.frontier_index,
            "witness_kind": type(witness).__name__,
            "evidence_stage": stage,
        },
        "completion": {"state": admission.result_state, "reason": admission.reason},
        "effect_authority": "NONE",
    }
    return document


def _present_runtime_repair_admission(
    admission: RuntimeRepairAdmission, *, repository: str, evidence_path: Path | None = None
) -> None:
    """Present the canonical non-writing Artifact without a second evidence projection."""

    document = _runtime_repair_admission_document(admission, repository=repository)
    source = cast(Mapping[str, object], document["source"])
    repair = cast(Mapping[str, object], document["repair_target"])
    native = cast(Mapping[str, object], document["native_application"])
    frontier = cast(Mapping[str, object], document["frontier"])
    completion = cast(Mapping[str, object], document["completion"])
    evidence_stage = frontier["evidence_stage"]
    body = "\n".join(
        (
            "## Non-writing R9 Human/Runtime repair intake",
            "",
            f"- Exact source: {repository} Issue #{source['issue_number']}",
            f"- Original Action: {source['role']}/{source['action']}",
            f"- Immutable Change: {source['change']}",
            f"- Accepted authorization revision: {source['authorization_revision']}",
            f"- Native Human trigger: issuecomment-{source['human_comment_id']}",
            f"- Immutable accepted request: issuecomment-{source['accepted_request_comment_id']}",
            f"- Accepted decision SHA256: {source['accepted_decision_sha256']}",
            f"- Accepted worker SHA256: {source['accepted_worker_sha256']}",
            f"- Existing maintenance PR: #{repair['pr_number']}",
            f"- Exact PR HEAD: {repair['head_sha']}",
            f"- Native Application run: {native['run_id']} / attempt {native['run_attempt']}",
            f"- Native Application job: {native['job_id']}",
            f"- Native evidence kind: {native['kind']}",
            f"- Evidence Artifact ID: {native['artifact_id']}",
            f"- Evidence Artifact digest: {native['artifact_digest']}",
            f"- Recovery episode SHA256: {native['recovery_episode_sha256']}",
            f"- Read-only proof: {completion['state']}/{completion['reason']}",
            f"- Pending original/formal/successor frontier: "
            f"{frontier['obligation']}:{frontier['disposition']}",
            f"- Verified Effect ordinal: {frontier['ordinal']}",
            f"- Typed witness: {frontier['witness_kind']}",
            f"- Evidence error stage: "
            f"{evidence_stage if evidence_stage is not None else 'not-an-operational-error'}",
            "",
            "This native event was consumed by the existing Bridge. It authorizes NO "
            "Effect, Action, routing, merge, direct workflow run, or PR mutation. "
            "A separately authorized Human/Runtime maintainer must fresh-qualify "
            "the exact source, target and gates before any repair; only a later "
            "ordinary fresh wake may re-observe the accepted obligation.",
            "",
        )
    )
    # One document owns both machine Artifact and Human summary field values.
    if evidence_path is not None:
        evidence_path.write_text(
            json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    print(body)
    destination = os.environ.get("GITHUB_STEP_SUMMARY")
    if destination:
        with Path(destination).open("a", encoding="utf-8") as output:
            output.write(body)


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan one run-scoped dispatch result")
    parser.add_argument("--event-path", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--result-payload", type=Path)
    parser.add_argument("--repair-admission-payload", type=Path)
    parser.add_argument("--recovery-exit-request-comment-id", type=int)
    args = parser.parse_args()

    if args.recovery_exit_request_comment_id is not None:
        if (
            args.recovery_exit_request_comment_id
            not in {_ORIGINAL_322_REQUEST, _EXCEPTION_322_REQUEST}
            or args.event_path is not None
            or args.github_output is not None
            or args.result_payload is not None
            or _SHA.fullmatch(args.revision) is None
        ):
            parser.error("only the exact historical #322 recovery request is permitted")
        repository = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        if repository != "royhsu-work/investment-strategy" or not token:
            raise RuntimeError("recovery requires the exact repository and GitHub token")
        if args.recovery_exit_request_comment_id == _EXCEPTION_322_REQUEST:
            if os.environ.get("GITHUB_EVENT_NAME") != "issue_comment":
                raise RuntimeError("one-time exception requires native issue_comment ingress")
            event_path = os.environ.get("GITHUB_EVENT_PATH")
            if not event_path:
                raise RuntimeError("exception event unavailable")
            event = _require_mapping(_load_json(Path(event_path)), "exception event")
            issue = event.get("issue")
            comment = event.get("comment")
            actor = comment.get("user") if isinstance(comment, Mapping) else None
            event_repository = event.get("repository")
            if not (
                event.get("action") == "created"
                and isinstance(issue, Mapping)
                and issue.get("number") == 322
                and isinstance(comment, Mapping)
                and comment.get("body") == f"RECOVERY_EXIT_REQUEST {_EXCEPTION_322_REQUEST}"
                and isinstance(actor, Mapping)
                and actor.get("login") == "royhsu-work"
                and isinstance(event_repository, Mapping)
                and event_repository.get("full_name") == repository
            ):
                raise RuntimeError("one-time exception event is not Human-authorized")
            completion = apply_one_time_322_exception(
                repository, token, current_revision=args.revision
            )
        else:
            completion = apply_original_322_recovery_exit(
                repository, token, current_revision=args.revision
            )
        print(f"recovery_exit={completion.state}; reason={completion.reason}")
        return 0 if completion.state == "COMPLETE" else 1

    if args.event_path is None or args.github_output is None or args.result_payload is None:
        parser.error("dispatch requires --event-path, --github-output and --result-payload")

    event = _require_mapping(json.loads(args.event_path.read_text(encoding="utf-8")), "event")
    event_comment = event.get("comment")
    event_body = event_comment.get("body") if isinstance(event_comment, Mapping) else None
    if isinstance(event_body, str) and event_body.splitlines()[:1] == [
        RUNTIME_REPAIR_REQUEST_WIRE.marker
    ]:
        repository = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        if not repository or not token or os.environ.get("GITHUB_EVENT_NAME") != "issue_comment":
            return 1
        fields = RUNTIME_REPAIR_REQUEST_WIRE.parse(event_body)
        if fields is not None and fields["Action"] == "finalize-change":
            # This is only transport classification, not effect authority.
            # The existing Application apply job owns the exact historical
            # accepted-pair qualification and all mutation. Do not read that
            # complete history a second time or emit a competing admission.
            print("NO_WRITE: runtime-repair-application-owned")
            _write_outputs(args.github_output, BridgePlan(False))
            return 0
        try:
            admission = qualify_runtime_repair_admission(
                event,
                repository=repository,
                token=token,
                current_revision=args.revision,
            )
        except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
            admission = None
        if admission is None:
            print(
                "Native R9 repair intake is not source-qualified; no work emitted.",
                file=sys.stderr,
            )
            return 1
        if args.repair_admission_payload is None:
            print("Native R9 repair intake has no evidence Artifact destination.", file=sys.stderr)
            return 1
        _present_runtime_repair_admission(
            admission, repository=repository, evidence_path=args.repair_admission_payload
        )
        _write_outputs(args.github_output, BridgePlan(False), repair_admission=True)
        return 0
    identity = _request_identity(event)
    if identity is None:
        plan = BridgePlan(False)
    else:
        repository = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        if not repository or not token:
            raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")
        preflight = acquire_current_github_preflight(repository, token)
        decision = classify_dispatch(preflight)
        source = _completion_source(preflight, decision)
        marker_preparation: bool | ApplicationCompletion = False
        if (
            decision.disposition == "AUTHORIZE"
            and decision.selected_routing == ("executor", "implement-change")
            and source is not None
            and isinstance(preflight, DispatchPreflight)
            and os.environ.get("GITHUB_EVENT_NAME") == "issue_comment"
            and os.environ.get("GITHUB_WORKFLOW_SHA") == args.revision
        ):
            change = next(
                (row.change for row in preflight.issues if row.issue_number == source.issue_number),
                None,
            )
            marker_preparation = change is not None and qualify_fresh_marker_preparation(
                repository,
                token,
                source=source,
                change=change,
                current_revision=args.revision,
                read=_github_json,
                current_dispatch_identity=identity,
            )
        # The same wait/decision/output tail still owns preparation. Only
        # the legacy historical observation is unnecessary with fresh proof.
        observed_completion = (
            marker_preparation if isinstance(marker_preparation, ApplicationCompletion) else None
        )
        if (
            source is not None
            and marker_preparation is False
            and not (
                decision.disposition == "AUTHORIZE"
                and decision.selected_routing == ("reviewer", "review-openspec")
                and os.environ.get("GITHUB_EVENT_NAME") == "issue_comment"
                and os.environ.get("GITHUB_WORKFLOW_SHA") == args.revision
                and _has_current_read_only_openspec_review(
                    repository,
                    token,
                    source=source,
                    current_revision=args.revision,
                    read=_github_json,
                )
            )
        ):
            try:
                observed_completion = qualify_application_completion(
                    repository,
                    token,
                    source=source,
                    current_revision=args.revision,
                    current_dispatch_request_comment_id=identity[1],
                    current_dispatch_issue_number=identity[0],
                )
            except Exception as exc:
                # The run-scoped dispatch result is the existing durable
                # pre-dispatch repair entry. Preserve exact source identity
                # without exposing exception text, replaying accepted effects,
                # or manufacturing a repository-dispatched successor Action.
                print(
                    "Pre-dispatch accepted-completion proof exception: "
                    f"issue={source.issue_number} action={source.action} "
                    f"type={type(exc).__qualname__}",
                    file=sys.stderr,
                )
                observed_completion = ApplicationCompletion(
                    "INVALID",
                    "application-completion-proof-exception:"
                    f"issue-{source.issue_number}:{source.action}",
                )
        continuation_body = None
        quality_call = None
        if (
            observed_completion is not None
            and observed_completion.quality_obligation is not None
            and (
                observed_completion.state == "RESUMABLE"
                or (
                    observed_completion.state == "INVALID"
                    and observed_completion.quality_obligation.forward_correction_comment_id
                    is not None
                )
            )
            and observed_completion.quality_obligation.carrier_revision
            == observed_completion.quality_obligation.revision
        ):
            obligation = observed_completion.quality_obligation
            decision = replace(
                decision,
                selected_issue_id=None,
                selected_routing=None,
                disposition="NO_WORK",
                reason="verification-obligation-pending",
            )
            run_id = _positive_int_string(os.environ.get("GITHUB_RUN_ID", ""))
            run_attempt = _positive_int_string(os.environ.get("GITHUB_RUN_ATTEMPT", ""))
            event_name = os.environ.get("GITHUB_EVENT_NAME")
            workflow_revision = os.environ.get("GITHUB_WORKFLOW_SHA")
            if (
                event_name == "issue_comment"
                and workflow_revision == args.revision
                and run_id is not None
                and run_attempt is not None
            ):
                observation = observed_completion.quality_observation
                if observation is None:
                    observation = plan_native_quality_verification(
                        repository,
                        token,
                        revision=obligation.revision,
                        branch=obligation.branch,
                        workflow_blob=obligation.workflow_blob,
                        obligation_id=obligation.obligation_id,
                        accepted_at=obligation.quality_boundary,
                        current_revision=args.revision,
                        default_branch=obligation.default_branch,
                        request_comment_id=identity[1],
                        run_id=run_id,
                        run_attempt=run_attempt,
                        read=_github_json,
                        log_read=_github_job_log,
                    )
                if (
                    observation.outcome == "NO_VERDICT"
                    and observation.call is not None
                    and observation.call.get("quality_run_id") == str(run_id)
                    and observation.call.get("quality_run_attempt") == str(run_attempt)
                ):
                    quality_call = observation.call
                elif observation.diagnostic is not None:
                    print("native_quality_refusal=" + observation.diagnostic, file=sys.stderr)
                    if observation.read_context is not None:
                        print(
                            "native_quality_read_context=" + "/".join(observation.read_context),
                            file=sys.stderr,
                        )
                    if observation.read_detail is not None:
                        print(
                            "native_quality_read_detail=" + "/".join(observation.read_detail),
                            file=sys.stderr,
                        )
                elif observation.outcome == "NO_VERDICT" and observation.call is not None:
                    print("native_quality_refusal=observation-call-run-binding", file=sys.stderr)
                else:
                    observation_refusals = {
                        "PASS": "observation-pass-without-qualified-continuation",
                        "FAIL": "observation-fail-without-qualified-continuation",
                        "CONFLICT": "observation-conflict",
                        "PENDING": "observation-pending",
                        "INDETERMINATE": "observation-indeterminate",
                        "NO_VERDICT": "observation-no-admissible-call",
                    }
                    print(
                        "native_quality_refusal="
                        + observation_refusals.get(observation.outcome, "observation-unclassified"),
                        file=sys.stderr,
                    )

            else:
                if event_name != "issue_comment":
                    diagnostic = "native-event-kind"
                elif workflow_revision != args.revision:
                    diagnostic = "native-workflow-revision"
                else:
                    diagnostic = "native-run-identity"
                print("native_quality_refusal=" + diagnostic, file=sys.stderr)
        elif observed_completion is not None and observed_completion.state in {
            "RESUMABLE",
            "INVALID",
            "AMBIGUOUS",
        }:
            if (
                observed_completion.reason
                in {
                    "application-completion-rerun-limit",
                    "application-completion-continuation-required",
                    "application-completion-carrier-required",
                }
                and source is not None
                and observed_completion.request_comment_id is not None
            ):
                try:
                    continuation_body = (
                        observed_completion.marker_continuation_body
                        or _application_continuation_body(
                            repository=repository,
                            token=token,
                            source=source,
                            request_comment_id=observed_completion.request_comment_id,
                            predecessor_evidence=observed_completion.recovery_artifact,
                            current_revision=args.revision,
                        )
                    )
                except (HTTPError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
                    # The accepted-decision evidence is not uniquely readable;
                    # retain the fail-closed result and emit no transport.
                    continuation_body = None
            decision = replace(
                decision,
                selected_issue_id=None,
                selected_routing=None,
                disposition="FAIL_CLOSED",
                reason=observed_completion.reason,
            )
        decision = apply_derived_human_wait(
            decision,
            repository=repository,
            token=token,
            current_revision=args.revision,
        )
        plan = plan_dispatch_decision(
            event=event,
            default_branch_revision=args.revision,
            decision=decision,
            application_continuation=continuation_body,
            qualified_carrier=None
            if observed_completion is None
            else observed_completion.qualified_carrier,
            quality_call=quality_call,
        )
    _write_outputs(args.github_output, plan)
    _write_result_payload(args.result_payload, plan)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
