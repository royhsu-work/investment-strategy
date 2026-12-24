"""Fresh reauthorization and durable-effect boundary for Scheduled Agent work."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal, cast
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from investment_strategy.native_closing_preflight import explicit_merge_presentation
from investment_strategy.scheduled_agent_action_model import Action as ModelAction
from investment_strategy.scheduled_agent_action_model import (
    ActionApplicationDecision,
    ActionObservation,
    ActionSource,
    ApplicationRejection,
    ApplicationRejectionKind,
    BoundedActionResult,
    ResultKind,
    TypedResult,
    next_action,
    plan_action_application,
    role_for,
)
from investment_strategy.scheduled_agent_action_model import (
    ObservationProvenance as ModelObservationProvenance,
)
from investment_strategy.scheduled_agent_application_carrier import (
    _pr_identity_is_coherent,
    current_reviewed_implementation_head,
    qualify_change_carrier,
    qualify_implementation_carrier,
    qualify_supersession_branch,
)
from investment_strategy.scheduled_agent_application_materialization import (
    MaterializationProof,
    MaterializationRequest,
    apply_materialization,
    find_materialization_payload,
    observe_materialization_target,
    prove_materialization,
)
from investment_strategy.scheduled_agent_archive_freshness import (
    archive_active_change_matches,
    archive_canonical_changes_after_merge,
    archive_owned_requirements_still_present,
    archive_tree_blobs,
    archive_tree_evidence_complete,
    archive_tree_matches_change,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    CarrierRequired,
    SettledMergeCarrier,
    carrier_pr_identity,
    exact_merge_commit_matches,
    github_paginated_mappings,
    github_read_bytes_with_retry,
    github_write_bytes,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_effect_contract import (
    GITHUB_MUTATION_KIND,
    EvidenceTarget,
    allowed_github_mutation_operations,
    consequence_spec_for,
)
from investment_strategy.scheduled_agent_formal_qualification import (
    HistoricalArchiveSettlement,
    build_qualification_input,
    qualify_current_formal_consequence,
)
from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    WorkerRequest,
    acquire_current_github_preflight,
    is_github_actions_comment,
    normalize_github_issue,
)
from investment_strategy.scheduled_agent_validation_resource import (
    OpenSpecReviewProjection,
    ValidationResourceTarget,
    _blob_text,
    _content_sha_at,
    native_openspec_integration,
    work_product_path_allowed,
)
from investment_strategy.scheduled_agent_wire import (
    APPLICATION_DECISION_DISPOSITIONS as _APPLICATION_DECISION_DISPOSITIONS,
)
from investment_strategy.scheduled_agent_wire import (
    APPLICATION_DECISION_MARKER,
)
from investment_strategy.scheduled_agent_wire import (
    APPLICATION_DECISION_WIRE as _APPLICATION_DECISION_WIRE,
)
from investment_strategy.scheduled_agent_wire import (
    ApplicationDecisionRecord as ApplicationDecisionRecord,
)
from investment_strategy.scheduled_agent_wire import (
    parse_application_decision as parse_application_decision,
)
from investment_strategy.scheduled_agent_worker import (
    FindingScopeClarification,
    parse_worker_result,
)
from investment_strategy.workflow_dispatch import (
    DispatchPreflight,
    ObservationProvenance,
    classify_dispatch,
    pending_continuation_candidate,
)

if TYPE_CHECKING:
    from investment_strategy.issue_comment_bridge import FreshMarkerAdmission


_FORMAL_RESULT_MARKERS = frozenset({"ACTION_RESULT", "REVIEW_RESULT", "MERGE_RESULT"})
_FORMAL_CHECKPOINT_MARKER = "SLICE_CHECKPOINT"


def formal_application_correlation(
    source: WorkerRequest,
    *,
    change: str,
    result_kind: str,
    current_revision: str,
    request_comment_id: int,
) -> str:
    """Derive the durable identity from the exact bridge-verified request."""

    if (
        isinstance(request_comment_id, bool)
        or not isinstance(request_comment_id, int)
        or request_comment_id <= 0
    ):
        raise ValueError("request_comment_id must be a positive integer")
    return (
        f"application:{request_comment_id}:{source.issue_number}:{change}:{source.role}:"
        f"{source.action}:{result_kind}:{current_revision}"
    )


@dataclass(frozen=True)
class StagedEffect:
    """One invocation-local requested durable effect."""

    kind: str
    payload_json: str
    derived: bool = False


@dataclass(frozen=True)
class EffectBatch:
    """Worker output bound to its original machine-authorized source."""

    source: WorkerRequest
    effects: tuple[StagedEffect, ...]
    typed_result: BoundedActionResult | None = None
    reviewed_task_ids: tuple[str, ...] | None = None
    finding_scope_clarification: FindingScopeClarification | None = None


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SEMANTIC_INTENT_VERSION = 2


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def semantic_intent_payload(raw_worker_result: str) -> str:
    """Strip invocation-local repository controls from a new accepted intent."""

    try:
        decoded = json.loads(raw_worker_result)
    except json.JSONDecodeError:
        return raw_worker_result
    if (
        not isinstance(decoded, dict)
        or decoded.get("_semantic_intent_version") != _SEMANTIC_INTENT_VERSION
    ):
        return raw_worker_result
    retained_effects: list[dict[str, str]] = []
    requested_effects = decoded.get("requested_effects")
    if isinstance(requested_effects, list):
        # Retain the immutable materialization and its verified semantic slice
        # evidence. Formal result/routing projections are rebuilt from fresh truth.
        for effect in requested_effects:
            if not isinstance(effect, Mapping):
                continue
            payload_json = effect.get("payload_json")
            if not isinstance(payload_json, str):
                continue
            try:
                payload = json.loads(payload_json)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, Mapping):
                continue
            kind = effect.get("kind")
            materialization = (
                kind == GITHUB_MUTATION_KIND
                and payload.get("operation") == "application-materialize"
            )
            retirement = (
                kind == GITHUB_MUTATION_KIND
                and decoded.get("role") == "lead"
                and decoded.get("action") == "resolve-question"
                and decoded.get("result_kind") == "ready"
                and payload.get("operation") == "pull-request-update"
                and payload.get("fields") == {"state": "closed"}
            )
            checkpoint = (
                kind == "issue-comment"
                and decoded.get("role") == "executor"
                and decoded.get("action") == "implement-change"
                and isinstance(payload.get("body"), str)
                and cast(str, payload["body"]).splitlines()[:1] == ["SLICE_CHECKPOINT"]
            )
            if materialization or retirement or checkpoint:
                retained_effects.append({"kind": cast(str, kind), "payload_json": payload_json})
    decoded["requested_effects"] = retained_effects
    return json.dumps(decoded, sort_keys=True, separators=(",", ":"))


def _positive_comment_id(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def render_application_decision_body(
    *,
    request_comment_id: int,
    request_body: str,
    authorization_revision: str,
    decision: ActionApplicationDecision,
    disposition: str,
    raw_worker_result: str,
    reason: str,
) -> str:
    """Render one immutable application decision before consequential effects."""

    if (
        isinstance(request_comment_id, bool)
        or not isinstance(request_comment_id, int)
        or request_comment_id <= 0
        or not isinstance(request_body, str)
        or not isinstance(authorization_revision, str)
        or not re.fullmatch(r"[0-9a-f]{40}", authorization_revision)
        or disposition not in _APPLICATION_DECISION_DISPOSITIONS
        or not isinstance(raw_worker_result, str)
    ):
        raise ValueError("application decision identity is invalid")
    normalized_reason = " ".join(reason.split())
    if not normalized_reason:
        normalized_reason = "unspecified"
    if len(normalized_reason) > 240:
        normalized_reason = normalized_reason[:240].rstrip()
    encoded_intent = base64.b64encode(raw_worker_result.encode("utf-8")).decode("ascii")
    source = decision.source
    return _APPLICATION_DECISION_WIRE.render(
        {
            "Request-Comment": str(request_comment_id),
            "Request-Body-SHA256": _sha256_text(request_body),
            "Authorization-Revision": authorization_revision,
            "Issue": str(source.issue_number),
            "Role": role_for(source.action).value,
            "Action": source.action.value,
            "Change": source.change,
            "Result-Kind": decision.result.result.kind.value,
            "Disposition": disposition,
            "Worker-Result-SHA256": _sha256_text(raw_worker_result),
            "Application-Intent-B64": encoded_intent,
            "Reason": normalized_reason,
        }
    )


@dataclass(frozen=True)
class EffectRecoveryEvidence:
    """Exact known boundary when one staged effect cannot be completed."""

    failed_effect_index: int
    failed_effect_kind: str
    failed_effect_sha256: str
    completed_effect_indexes: tuple[int, ...]
    completed_effect_sha256: tuple[str, ...]
    mutation_status: str
    unfinished_boundary: str
    rejection: ApplicationRejection | None = None
    operation_stage: str | None = None
    write_call_entered: bool | None = None
    raw_error: str | None = None


@dataclass(frozen=True)
class ApplyResult:
    """Application outcome for one wake; successors are persisted, never executed here."""

    applied: bool
    reason: str
    rejection: ApplicationRejection | None = None
    carrier_plan: CarrierPlan | None = None
    recovery_evidence: EffectRecoveryEvidence | None = None


FreshPreflight = Callable[[], DispatchPreflight]
EffectGuard = Callable[[StagedEffect], bool]
EffectRejectionProvider = Callable[[], ApplicationRejection | None]
EffectApplier = Callable[[StagedEffect], None]
PostconditionObserver = Callable[[StagedEffect], bool]
CarrierPlanProvider = Callable[[StagedEffect], CarrierPlan | None]


def parse_effect_batch(
    raw: str,
    source: WorkerRequest,
    *,
    authorized_change: str | None = None,
) -> EffectBatch:
    """Parse one structured worker result and bind its requested effects."""

    result = parse_worker_result(raw, source, authorized_change=authorized_change)
    return EffectBatch(
        source=source,
        effects=tuple(
            StagedEffect(kind=effect.kind, payload_json=effect.payload_json)
            for effect in result.requested_effects
        ),
        typed_result=result.typed_result,
        reviewed_task_ids=result.reviewed_task_ids,
        finding_scope_clarification=result.finding_scope_clarification,
    )


def _effect_payload(effect: StagedEffect) -> dict[str, object] | None:
    try:
        decoded = json.loads(effect.payload_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(decoded, dict) or not all(isinstance(key, str) for key in decoded):
        return None
    return cast(dict[str, object], decoded)


def _typed_successor_effect_matches(
    effect: StagedEffect,
    decision: ActionApplicationDecision,
) -> bool:
    if not effect.derived or decision.successor is None:
        return False
    return _effect_payload(effect) == {
        "issue_number": decision.source.issue_number,
        "action": decision.successor.value,
    }


def _typed_terminal_effect_matches(
    effect: StagedEffect,
    decision: ActionApplicationDecision,
) -> bool:
    if not effect.derived or decision.successor is not None:
        return False
    return _effect_payload(effect) == {
        "issue_number": decision.source.issue_number,
        "expected_change": decision.source.change,
    }


_IMPLEMENTATION_COMPLETION_RESULTS = frozenset(
    {ResultKind.MORE_IMPLEMENTATION_REQUIRED, ResultKind.READY}
)


def _slice_checkpoint_completed_task_ids(
    body: str,
    *,
    source: WorkerRequest,
    change: str,
    request: MaterializationRequest,
    expected_checkpoint_revision: str | None = None,
) -> tuple[str, ...] | None:
    """Parse the bounded checkpoint envelope and return its task IDs."""

    lines = body.splitlines()
    if len(lines) != 10 or lines[0] != "SLICE_CHECKPOINT":
        return None
    values: dict[str, str] = {}
    for line in lines[1:]:
        key, separator, value = line.partition(": ")
        if not separator or key in values or not value or value != value.strip():
            return None
        values[key] = value
    expected_keys = {
        "Workflow",
        "Change",
        "Action",
        "Role",
        "Completed-Tasks",
        "Revision",
        "Application-Correlation",
        "Gate-Evidence",
        "Remaining-Approved-Boundary",
    }
    if set(values) != expected_keys:
        return None
    if (
        values["Workflow"] != f"#{source.issue_number}"
        or values["Change"] != change
        or values["Action"] != source.action
        or values["Role"] != source.role
    ):
        return None
    task_ids = tuple(task_id.strip() for task_id in values["Completed-Tasks"].split(","))
    if (
        not task_ids
        or len(task_ids) != len(set(task_ids))
        or any(not re.fullmatch(r"\d+(?:\.\d+)+", task_id) for task_id in task_ids)
    ):
        return None
    revision = values["Revision"]
    expected_revision = (
        request.base_sha if expected_checkpoint_revision is None else expected_checkpoint_revision
    )
    if (
        not re.fullmatch(r"[0-9a-f]{40}", expected_revision)
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or revision != expected_revision
    ):
        return None
    if not values["Gate-Evidence"] or not values["Remaining-Approved-Boundary"]:
        return None
    return task_ids


def _slice_checkpoint_body_is_bounded(
    body: str,
    *,
    source: WorkerRequest,
    change: str,
    request: MaterializationRequest,
) -> bool:
    """Validate the canonical bounded checkpoint evidence envelope."""

    return (
        _slice_checkpoint_completed_task_ids(
            body,
            source=source,
            change=change,
            request=request,
        )
        is not None
    )


def _formal_action_result_body_is_bounded(
    body: str,
    *,
    source: WorkerRequest,
    decision: ActionApplicationDecision,
) -> bool:
    """Require the canonical structural envelope for an implementation result."""

    lines = body.splitlines()
    if not lines or lines[0] != "ACTION_RESULT":
        return False
    values: dict[str, str] = {}
    for line in lines[1:]:
        key, separator, value = line.partition(": ")
        if not separator or key in values or not value or value != value.strip():
            return False
        values[key] = value
    expected_result = decision.result.result.kind.value.upper().replace("-", "_")
    return (
        values.get("Workflow") == f"#{source.issue_number}"
        and values.get("Change") == decision.source.change
        and values.get("Action") == source.action
        and values.get("Role") == source.role
        and values.get("Result") == expected_result
        and _valid_sha(values.get("Revision"))
        and _valid_sha(values.get("Default-Branch-Revision"))
        and _is_nonempty_string(values.get("Application-Correlation"))
    )


def _implementation_development_save(
    batch: EffectBatch, *, include_task_markers: bool = True
) -> bool:
    """Recognize physical-only save shape, independently of write authority."""
    typed_result = batch.typed_result
    if (
        (batch.source.role, batch.source.action) != ("executor", "implement-change")
        or typed_result is None
        or typed_result.result.kind is not ResultKind.MORE_IMPLEMENTATION_REQUIRED
        or len(batch.effects) != 1
    ):
        return False
    effect = batch.effects[0]
    if effect.kind != GITHUB_MUTATION_KIND or effect.derived:
        return False
    payload = _effect_payload(effect)
    if payload is None:
        return False
    try:
        request = find_materialization_payload(payload, batch.source)
    except ValueError:
        return False
    return (
        request is not None
        and request.expected_change == typed_result.change
        and request.change == typed_result.change
        and bool(request.files)
        and (
            all(PurePosixPath(file.path).parts[:1] != ("openspec",) for file in request.files)
            or (
                include_task_markers
                and len(request.files) == 1
                and request.files[0].path == f"openspec/changes/{request.change}/tasks.md"
                and request.files[0].expected_sha is not None
                and request.files[0].blob_sha != request.files[0].expected_sha
            )
        )
    )


def _implementation_checkpoint_effects_complete(
    batch: EffectBatch,
    decision: ActionApplicationDecision,
    accepted_intent: bool,
    durable_checkpoint_revision: str | None = None,
    defer_issue_comments: bool = False,
    observe_postcondition: PostconditionObserver | None = None,
    original_322_recovery: bool = False,
) -> bool:
    """Reconcile an immutable historical completion bundle, never admit a new one."""

    if (
        batch.source.role != "executor"
        or batch.source.action != "implement-change"
        or decision.result.result.kind not in _IMPLEMENTATION_COMPLETION_RESULTS
    ):
        return True
    if not accepted_intent:
        return False
    if original_322_recovery:
        # The #322 caller has qualified the accepted authority, current
        # consequence and effect-relevant I/R/M/S/F pre-formal predicates.
        # Only a new formal comment (or no effect when reconciling that exact
        # comment) is allowed. Historical review/checkpoint/materialization
        # effects cannot be replayed through this waiver.
        return bool(
            accepted_intent
            and batch.source.issue_number == 322
            and decision.source.change == "restore-no-work-idle-discovery"
            and decision.result.result.kind == ResultKind.READY
            and len(batch.effects) <= 1
            and all(
                effect.kind == "issue-comment"
                and isinstance((_effect_payload(effect) or {}).get("body"), str)
                and cast(str, (_effect_payload(effect) or {})["body"]).startswith("ACTION_RESULT\n")
                for effect in batch.effects
            )
        )
    if durable_checkpoint_revision is not None and (
        not accepted_intent or not _valid_sha(durable_checkpoint_revision)
    ):
        return False
    materializations: list[tuple[int, MaterializationRequest]] = []
    issue_comment_indexes: list[int] = []
    checkpoint_indexes: list[int] = []
    checkpoint_bodies: list[str] = []
    formal_result_indexes: list[int] = []
    for index, effect in enumerate(batch.effects):
        if effect.kind == GITHUB_MUTATION_KIND:
            payload = _effect_payload(effect)
            if payload is None or payload.get("operation") != "application-materialize":
                continue
            try:
                request = find_materialization_payload(payload, batch.source)
            except ValueError:
                return False
            if request is None:
                return False
            materializations.append((index, request))
            continue
        if effect.kind != "issue-comment":
            continue
        payload = _effect_payload(effect)
        if payload is None:
            return False
        body = payload.get("body")
        if not isinstance(body, str):
            return False
        issue_comment_indexes.append(index)
        marker = body.splitlines()[:1]
        if marker == ["SLICE_CHECKPOINT"]:
            checkpoint_indexes.append(index)
            checkpoint_bodies.append(body)
        elif marker == ["ACTION_RESULT"]:
            if not _formal_action_result_body_is_bounded(
                body,
                source=batch.source,
                decision=decision,
            ):
                return False
            formal_result_indexes.append(index)

    if (
        len(materializations) != 1
        or len(issue_comment_indexes) != 2
        or len(checkpoint_indexes) != 1
        or len(formal_result_indexes) != 1
    ):
        return False
    task_index, request = materializations[0]
    task_files = tuple(
        file
        for file in request.files
        if file.path == f"openspec/changes/{decision.source.change}/tasks.md"
    )
    completed_task_ids = _slice_checkpoint_completed_task_ids(
        checkpoint_bodies[0],
        source=batch.source,
        change=decision.source.change,
        request=request,
        expected_checkpoint_revision=durable_checkpoint_revision,
    )
    if (
        request.expected_change != decision.source.change
        or request.change != decision.source.change
        or len(task_files) != 1
        or task_files[0].expected_sha is None
        or completed_task_ids is None
        or task_index >= checkpoint_indexes[0]
        or checkpoint_indexes[0] >= formal_result_indexes[0]
    ):
        return False
    # On lost response, completed materialization and checkpoint effects
    # may be proven by fresh reads without replaying their physical plan.
    return (
        defer_issue_comments
        or durable_checkpoint_revision is not None
        or (
            observe_postcondition is not None
            and observe_postcondition(batch.effects[task_index])
            and observe_postcondition(batch.effects[checkpoint_indexes[0]])
        )
    )


def _pending_continuation_is_eligible(
    preflight: DispatchPreflight,
    source: WorkerRequest,
    expected_change: str,
) -> bool:
    """Accept only the current source while formal evidence awaits its successor."""

    candidate = pending_continuation_candidate(preflight)
    return (
        candidate is not None
        and candidate.issue_number == source.issue_number
        and candidate.change == expected_change
        and candidate.routing == _routing_identity(source)
    )


def derived_transition_effect(
    *, issue_number: int, change: str, successor: ModelAction | None
) -> StagedEffect:
    """One Action-model-derived routing/terminal effect identity."""

    if successor is not None:
        return StagedEffect(
            kind="routing-transition",
            payload_json=json.dumps(
                {"issue_number": issue_number, "action": successor.value},
                sort_keys=True,
            ),
            derived=True,
        )
    return StagedEffect(
        kind="terminal-transition",
        payload_json=json.dumps(
            {"issue_number": issue_number, "expected_change": change},
            sort_keys=True,
        ),
        derived=True,
    )


def _typed_application_plan(
    batch: EffectBatch,
    preflight: DispatchPreflight,
    current_revision: str | None,
    allow_pending_continuation: bool,
    accepted_intent: bool,
    durable_checkpoint_revision: str | None = None,
    defer_issue_comments: bool = False,
    observe_postcondition: PostconditionObserver | None = None,
    original_322_recovery: bool = False,
    validate_implementation_delivery: Callable[[StagedEffect], bool] | None = None,
    validate_implementation_finding: Callable[[EffectBatch], bool] | None = None,
) -> tuple[ActionApplicationDecision | None, StagedEffect | None, ApplyResult | None]:
    typed_result = batch.typed_result
    if typed_result is None:
        return None, None, ApplyResult(False, "typed application rejected:result-missing")
    transition_kinds = {"routing-transition", "terminal-transition"}
    if any(effect.kind in transition_kinds for effect in batch.effects):
        return None, None, ApplyResult(False, "typed application rejected:worker-transition-effect")
    if current_revision is None or not re.fullmatch(r"[0-9a-f]{40}", current_revision):
        return None, None, ApplyResult(False, "typed application rejected:revision-unavailable")

    try:
        action = ModelAction(batch.source.action)
        source = ActionSource(
            issue_number=batch.source.issue_number,
            change=typed_result.change,
            action=action,
            authorization_revision=current_revision,
        )
    except ValueError:
        return None, None, ApplyResult(False, "typed application rejected:source-action-invalid")

    selected = classify_dispatch(preflight)
    pending_source = allow_pending_continuation and _pending_continuation_is_eligible(
        preflight,
        batch.source,
        typed_result.change,
    )
    selected_source = (
        selected.disposition == "AUTHORIZE"
        and selected.selected_issue_id == source.issue_number
        and selected.selected_routing is not None
        and selected.selected_routing[1] == source.action.value
    )
    if original_322_recovery:
        selected_source = (
            accepted_intent
            and batch.source == WorkerRequest(322, "executor", "implement-change")
            and typed_result.change == "restore-no-work-idle-discovery"
            and typed_result.result.kind == ResultKind.READY
        )
    try:
        derived_successor = next_action(action, typed_result.result)
    except ValueError:
        derived_successor = None
    accepted_successor_frontier = (
        accepted_intent
        and derived_successor is not None
        and selected.disposition == "AUTHORIZE"
        and selected.selected_issue_id == source.issue_number
        and selected.selected_routing
        == (role_for(derived_successor).value, derived_successor.value)
    )
    if not selected_source and not pending_source and not accepted_successor_frontier:
        return None, None, ApplyResult(False, "typed application rejected:model-selection")

    matching_issues = tuple(
        issue for issue in preflight.issues if issue.issue_number == source.issue_number
    )
    if len(matching_issues) != 1:
        return None, None, ApplyResult(False, "typed application rejected:current-issue")
    issue = matching_issues[0]
    current_action = None if issue.routing is None else issue.routing[1]
    current = ActionObservation(
        issue_number=issue.issue_number,
        change=issue.change,
        action=current_action,
        revision=current_revision,
        provenance=(
            ModelObservationProvenance.QUALIFIED
            if (
                pending_source
                or accepted_successor_frontier
                or original_322_recovery
                or issue.current_state_provenance is ObservationProvenance.QUALIFIED
            )
            else ModelObservationProvenance.INDETERMINATE
        ),
        human_authorized=preflight.human_authorized or original_322_recovery,
        state=issue.state,
    )
    decision = plan_action_application(
        source,
        typed_result,
        current,
        allow_successor_frontier=accepted_successor_frontier,
    )
    if not decision.accepted:
        rejection = decision.rejection
        classification = "unknown"
        if rejection is not None:
            classification = rejection.classification.value
        return (
            decision,
            None,
            ApplyResult(
                False,
                f"typed application rejected:{classification}",
                rejection=rejection,
            ),
        )

    if (
        not accepted_intent
        and action == ModelAction.REVIEW_IMPLEMENTATION
        and typed_result.result.kind == ResultKind.FINDINGS
        and (validate_implementation_finding is None or not validate_implementation_finding(batch))
    ):
        return (
            decision,
            None,
            ApplyResult(False, "typed application rejected:implementation-finding-scope"),
        )

    if (
        not accepted_intent
        and action == ModelAction.RESOLVE_QUESTION
        and typed_result.result.kind == ResultKind.READY
        and (
            validate_implementation_finding is not None
            or batch.finding_scope_clarification is not None
        )
        and (validate_implementation_finding is None or not validate_implementation_finding(batch))
    ):
        return (
            decision,
            None,
            ApplyResult(False, "typed application rejected:finding-scope-clarification"),
        )

    qualified_delivery = False
    if (
        not original_322_recovery
        and (batch.source.role, batch.source.action) == ("executor", "implement-change")
        and typed_result.result.kind in _IMPLEMENTATION_COMPLETION_RESULTS
        and len(batch.effects) == 1
        and batch.effects[0].kind == "issue-comment"
        and not batch.effects[0].derived
        and validate_implementation_delivery is not None
    ):
        effect = batch.effects[0]
        payload = _effect_payload(effect)
        body = payload.get("body") if payload is not None else None
        qualified_delivery = (
            isinstance(body, str)
            and _formal_action_result_body_is_bounded(body, source=batch.source, decision=decision)
            and validate_implementation_delivery(effect)
        )

    if (
        not _implementation_development_save(batch)
        and not qualified_delivery
        and not _implementation_checkpoint_effects_complete(
            batch,
            decision,
            accepted_intent,
            durable_checkpoint_revision,
            defer_issue_comments,
            observe_postcondition,
            original_322_recovery,
        )
    ):
        return (
            decision,
            None,
            ApplyResult(
                False,
                "typed application rejected:implementation-checkpoint-incomplete",
            ),
        )

    return (
        decision,
        derived_transition_effect(
            issue_number=source.issue_number,
            change=source.change,
            successor=decision.successor,
        ),
        None,
    )


_ALLOWED_ISSUE_FIELDS = frozenset({"title", "body"})
_ALLOWED_PR_FIELDS = frozenset({"title", "body", "base", "state"})
_ALLOWED_MERGE_METHODS = frozenset({"merge", "squash", "rebase"})
_SHA = re.compile(r"^[0-9a-f]{40}$")
_CHANGE_LINE = re.compile(r"(?m)^Change:\s*([^\s]+)\s*$")
_ARCHIVE_WORKFLOW_ID = "openspec-archive.yml"
_ARCHIVE_WORKFLOW_PATH = ".github/workflows/openspec-archive.yml"
_WORKFLOW_DISPATCH_INPUTS = frozenset({"change", "issue", "revision", "request_key"})
_WORKFLOW_DISPATCH_OBSERVATION_ATTEMPTS = 30
_WORKFLOW_DISPATCH_OBSERVATION_DELAY_SECONDS = 1.0
_IMPLEMENTATION_ACTIONS = frozenset({"implement-change", "merge-implementation-pr"})


def _is_nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _valid_positive_decimal(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value) is not None


def _valid_repo_path(value: object) -> bool:
    if not _is_nonempty_string(value):
        return False
    path = PurePosixPath(cast(str, value))
    return not path.is_absolute() and ".." not in path.parts and "." not in path.parts


def _valid_branch(value: object) -> bool:
    return (
        _is_nonempty_string(value)
        and not cast(str, value).startswith("refs/")
        and ".." not in cast(str, value)
        and "//" not in cast(str, value)
    )


def _body_change(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    matches = _CHANGE_LINE.findall(value)
    if len(matches) > 1:
        return None
    return matches[0] if matches else "unset"


def _source_branch(change: object) -> str | None:
    if not isinstance(change, str) or change in {"", "unset"}:
        return None
    branch = f"agent/{change}"
    return branch if _valid_branch(branch) else None


def _archive_branch(change: object) -> str | None:
    if not isinstance(change, str) or change in {"", "unset"}:
        return None
    branch = f"agent/archive-{change}"
    return branch if _valid_branch(branch) else None


def _source_ref(change: object) -> str | None:
    branch = _source_branch(change)
    return None if branch is None else f"refs/heads/{branch}"


def _archive_ref(change: object) -> str | None:
    branch = _archive_branch(change)
    return None if branch is None else f"refs/heads/{branch}"


def _references_issue(body: object, issue_number: int) -> bool:
    return (
        isinstance(body, str)
        and re.search(rf"(?mi)^\s*Refs\s+#{issue_number}\s*$", body) is not None
    )


def _references_issue_nonclosing(body: object, issue_number: int) -> bool:
    if not isinstance(body, str) or not _references_issue(body, issue_number):
        return False
    closing_reference = re.compile(
        rf"(?mi)(?<![\w-])(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)(?:\s+issues?)?"
        rf"(?:\s*:\s*|\s+)(?:[\w.-]+/[\w.-]+)?#{issue_number}\b"
    )
    return closing_reference.search(body) is None


def archive_branch_source_status(
    *, repository: str, token: str, change: str, source_sha: str, branch_sha: str
) -> Literal["FRESH", "STALE", "INDETERMINATE"]:
    """Prove source ancestry and exact active-Change bytes, even without a PR.

    Reject an obsolete archive branch independently of its PR state.  Each
    source/branch tree is a content-addressed, complete GitHub observation;
    compare must prove the source is an ancestor, not merely a merge base.
    """

    if not _valid_sha(source_sha) or not _valid_sha(branch_sha):
        return "INDETERMINATE"
    try:
        comparison = _github_json(repository, token, f"compare/{source_sha}...{branch_sha}")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INDETERMINATE"
    base = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
    if (
        not isinstance(comparison, Mapping)
        or comparison.get("status") not in {"ahead", "behind", "diverged", "identical"}
        or not isinstance(comparison.get("behind_by"), int)
        or not isinstance(comparison.get("ahead_by"), int)
        or cast(int, comparison["ahead_by"]) < 0
        or cast(int, comparison["behind_by"]) < 0
        or not isinstance(base, Mapping)
        or not _valid_sha(base.get("sha"))
        or comparison.get("too_large") is True
    ):
        return "INDETERMINATE"
    if (
        comparison.get("status") != "ahead"
        or comparison.get("behind_by") != 0
        or cast(int, comparison["ahead_by"]) < 1
        or base.get("sha") != source_sha
    ):
        return "STALE"
    try:
        source_commit = _github_json(repository, token, f"git/commits/{source_sha}")
        archive_commit = _github_json(repository, token, f"git/commits/{branch_sha}")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INDETERMINATE"
    source_tree_ref = source_commit.get("tree") if isinstance(source_commit, Mapping) else None
    archive_tree_ref = archive_commit.get("tree") if isinstance(archive_commit, Mapping) else None
    source_tree_sha = source_tree_ref.get("sha") if isinstance(source_tree_ref, Mapping) else None
    archive_tree_sha = (
        archive_tree_ref.get("sha") if isinstance(archive_tree_ref, Mapping) else None
    )
    if not _valid_sha(source_tree_sha) or not _valid_sha(archive_tree_sha):
        return "INDETERMINATE"
    try:
        source_tree = _github_json(repository, token, f"git/trees/{source_tree_sha}?recursive=1")
        archive_tree = _github_json(repository, token, f"git/trees/{archive_tree_sha}?recursive=1")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return "INDETERMINATE"
    if not archive_tree_evidence_complete(source_tree) or not archive_tree_evidence_complete(
        archive_tree
    ):
        return "INDETERMINATE"
    source_entries = source_tree.get("tree") if isinstance(source_tree, Mapping) else None
    if not isinstance(source_entries, list) or not any(
        isinstance(entry, Mapping)
        and entry.get("path") == f"openspec/changes/{change}/tasks.md"
        and entry.get("type") == "blob"
        for entry in source_entries
    ):
        # An archived or missing current Change cannot authorize producing a
        # replacement Archive branch, even if the old branch is still present.
        return "INDETERMINATE"
    return "FRESH" if archive_tree_matches_change(source_tree, archive_tree, change) else "STALE"


def archive_branch_matches_current_source(
    *, repository: str, token: str, change: str, source_sha: str, branch_sha: str
) -> bool:
    """Boolean guard used only where UNKNOWN and STALE both forbid writes."""

    return (
        archive_branch_source_status(
            repository=repository,
            token=token,
            change=change,
            source_sha=source_sha,
            branch_sha=branch_sha,
        )
        == "FRESH"
    )


def archive_pr_readiness_complete(
    *,
    repository: str,
    token: str,
    issue_number: int,
    change: str,
    current_revision: str,
) -> bool:
    """Prove an exact Archive carrier and, after default advance, its integration.

    ``current_revision`` is the source revision bound to the accepted action.
    A later default advance is admissible only when the exact current PR head
    is a complete, conflict-free merge of that source's Archive head and the
    observed default, preserving the Archive operation and non-closing link.
    """

    if (
        not _valid_sha(current_revision)
        or not isinstance(change, str)
        or change in {"", "unset"}
        or not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number <= 0
    ):
        return False
    try:
        repository_payload = _github_json(repository, token, "")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return False
    default_branch = (
        repository_payload.get("default_branch")
        if isinstance(repository_payload, Mapping)
        else None
    )
    if not _valid_branch(default_branch):
        return False
    try:
        default_ref = _github_json(
            repository,
            token,
            _ref_api_path(f"refs/heads/{default_branch}"),
            allow_not_found=True,
        )
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return False
    default_object = default_ref.get("object") if isinstance(default_ref, Mapping) else None
    default_sha = default_object.get("sha") if isinstance(default_object, Mapping) else None
    if not _valid_sha(default_sha):
        return False
    branch = _archive_branch(change)
    if branch is None:
        return False
    try:
        branch_ref = _github_json(
            repository,
            token,
            _ref_api_path(f"refs/heads/{branch}"),
            allow_not_found=True,
        )
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return False
    branch_object = branch_ref.get("object") if isinstance(branch_ref, Mapping) else None
    branch_sha = branch_object.get("sha") if isinstance(branch_object, Mapping) else None
    if not _valid_sha(branch_sha):
        return False
    owner = repository.split("/", 1)[0] if "/" in repository else ""
    query = (
        "pulls?state=all&head="
        + quote(f"{owner}:{branch}", safe="")
        + "&base="
        + quote(cast(str, default_branch), safe="")
        + "&per_page=100"
    )
    candidates = _github_json(repository, token, query)
    if not isinstance(candidates, list) or len(candidates) != 1:
        return False
    summary = candidates[0]
    if not isinstance(summary, Mapping):
        return False
    number = summary.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        return False
    try:
        pull_request = _github_json(repository, token, f"pulls/{number}")
    except (HTTPError, OSError, ValueError, json.JSONDecodeError):
        return False
    if (
        not isinstance(pull_request, Mapping)
        or pull_request.get("number") != number
        or pull_request.get("draft") is not False
        or pull_request.get("merged") is not False
        or not archive_pr_identity_matches(
            pull_request,
            repository=repository,
            issue_number=issue_number,
            change=change,
            branch=branch,
            branch_sha=cast(str, branch_sha),
            default_branch=cast(str, default_branch),
        )
    ):
        return False
    if cast(str, default_sha) == current_revision:
        return archive_branch_matches_current_source(
            repository=repository,
            token=token,
            change=change,
            source_sha=current_revision,
            branch_sha=cast(str, branch_sha),
        )
    return _archive_pr_readiness_after_default_advance(
        repository=repository,
        token=token,
        issue_number=issue_number,
        change=change,
        current_revision=current_revision,
        default_branch=cast(str, default_branch),
        default_sha=cast(str, default_sha),
        branch=branch,
        branch_sha=cast(str, branch_sha),
        pr_number=number,
        pull_request=pull_request,
    )


def _archive_pr_readiness_after_default_advance(
    *,
    repository: str,
    token: str,
    issue_number: int,
    change: str,
    current_revision: str,
    default_branch: str,
    default_sha: str,
    branch: str,
    branch_sha: str,
    pr_number: int,
    pull_request: Mapping[str, object],
) -> bool:
    """Qualify an unchanged retained Archive head against the current default."""

    try:
        default_comparison = _github_json(
            repository,
            token,
            f"compare/{current_revision}...{default_sha}",
        )
        default_base = (
            default_comparison.get("base_commit")
            if isinstance(default_comparison, Mapping)
            else None
        )
        default_merge_base = (
            default_comparison.get("merge_base_commit")
            if isinstance(default_comparison, Mapping)
            else None
        )
        if not (
            isinstance(default_comparison, Mapping)
            and default_comparison.get("status") == "ahead"
            and type(default_comparison.get("ahead_by")) is int
            and cast(int, default_comparison["ahead_by"]) > 0
            and type(default_comparison.get("behind_by")) is int
            and default_comparison.get("behind_by") == 0
            and isinstance(default_base, Mapping)
            and default_base.get("sha") == current_revision
            and isinstance(default_merge_base, Mapping)
            and default_merge_base.get("sha") == current_revision
            and default_comparison.get("too_large") is not True
        ):
            return False

        head_commit = _github_json(repository, token, f"git/commits/{branch_sha}")
        tree_ref = head_commit.get("tree") if isinstance(head_commit, Mapping) else None
        parents = head_commit.get("parents") if isinstance(head_commit, Mapping) else None
        if (
            not isinstance(head_commit, Mapping)
            or head_commit.get("sha") != branch_sha
            or not isinstance(tree_ref, Mapping)
            or not _valid_sha(tree_ref.get("sha"))
            or not isinstance(parents, list)
            or len(parents) != 2
            or not all(isinstance(parent, Mapping) for parent in parents)
        ):
            return False
        integrated_default_parent = parents[0].get("sha")
        archive_parent = parents[1].get("sha")
        if not _valid_sha(integrated_default_parent) or not _valid_sha(archive_parent):
            return False

        original_common_revision, original_integration = native_openspec_integration(
            repository,
            token,
            head=cast(str, archive_parent),
            default=cast(str, integrated_default_parent),
        )
        base = pull_request.get("base")
        base_sha = base.get("sha") if isinstance(base, Mapping) else None
        if base_sha != original_common_revision or tree_ref.get("sha") != original_integration.tree:
            return False

        if integrated_default_parent == default_sha:
            common_revision = original_common_revision
            integration = original_integration
        else:
            retained_default_comparison = _github_json(
                repository,
                token,
                f"compare/{integrated_default_parent}...{default_sha}",
            )
            retained_base = (
                retained_default_comparison.get("base_commit")
                if isinstance(retained_default_comparison, Mapping)
                else None
            )
            retained_merge_base = (
                retained_default_comparison.get("merge_base_commit")
                if isinstance(retained_default_comparison, Mapping)
                else None
            )
            if not (
                isinstance(retained_default_comparison, Mapping)
                and retained_default_comparison.get("status") == "ahead"
                and type(retained_default_comparison.get("ahead_by")) is int
                and cast(int, retained_default_comparison["ahead_by"]) > 0
                and type(retained_default_comparison.get("behind_by")) is int
                and retained_default_comparison.get("behind_by") == 0
                and isinstance(retained_base, Mapping)
                and retained_base.get("sha") == integrated_default_parent
                and isinstance(retained_merge_base, Mapping)
                and retained_merge_base.get("sha") == integrated_default_parent
                and retained_default_comparison.get("too_large") is not True
            ):
                return False
            common_revision, integration = native_openspec_integration(
                repository,
                token,
                head=cast(str, archive_parent),
                default=default_sha,
            )
            if common_revision != original_common_revision:
                return False

        source_comparison = _github_json(
            repository,
            token,
            f"compare/{common_revision}...{current_revision}",
        )
        source_base = (
            source_comparison.get("base_commit") if isinstance(source_comparison, Mapping) else None
        )
        source_merge_base = (
            source_comparison.get("merge_base_commit")
            if isinstance(source_comparison, Mapping)
            else None
        )
        source_status = (
            source_comparison.get("status") if isinstance(source_comparison, Mapping) else None
        )
        source_ahead_by = (
            source_comparison.get("ahead_by") if isinstance(source_comparison, Mapping) else None
        )
        source_progress = (
            source_status == "ahead"
            and type(source_ahead_by) is int
            and cast(int, source_ahead_by) > 0
        ) or (
            source_status == "identical"
            and type(source_ahead_by) is int
            and cast(int, source_ahead_by) == 0
        )
        if not (
            isinstance(source_comparison, Mapping)
            and source_progress
            and type(source_comparison.get("behind_by")) is int
            and source_comparison.get("behind_by") == 0
            and isinstance(source_base, Mapping)
            and source_base.get("sha") == common_revision
            and isinstance(source_merge_base, Mapping)
            and source_merge_base.get("sha") == common_revision
            and source_comparison.get("too_large") is not True
        ):
            return False

        if (
            archive_branch_source_status(
                repository=repository,
                token=token,
                change=change,
                source_sha=common_revision,
                branch_sha=cast(str, archive_parent),
            )
            != "FRESH"
        ):
            return False

        def tree_at(revision: str) -> Mapping[str, object] | None:
            commit = _github_json(repository, token, f"git/commits/{revision}")
            tree = commit.get("tree") if isinstance(commit, Mapping) else None
            tree_sha = tree.get("sha") if isinstance(tree, Mapping) else None
            if (
                not isinstance(commit, Mapping)
                or commit.get("sha") != revision
                or not _valid_sha(tree_sha)
            ):
                return None
            payload = _github_json(repository, token, f"git/trees/{tree_sha}?recursive=1")
            return (
                payload
                if isinstance(payload, Mapping) and archive_tree_evidence_complete(payload)
                else None
            )

        source_tree = tree_at(common_revision)
        current_source_tree = tree_at(current_revision)
        archive_tree = tree_at(cast(str, archive_parent))
        integration_tree: dict[str, object] = {
            "truncated": False,
            "tree": [
                {"path": path, "type": kind, "sha": sha}
                for path, (_mode, kind, sha) in integration.normalized.items()
                if kind == "blob"
            ],
        }
        if (
            source_tree is None
            or current_source_tree is None
            or archive_tree is None
            or not archive_tree_matches_change(source_tree, archive_tree, change)
            or not archive_active_change_matches(source_tree, current_source_tree, change)
        ):
            return False
        affected = archive_canonical_changes_after_merge(archive_tree, integration_tree, change)
        if affected is None:
            return False
        if affected:
            source_files = archive_tree_blobs(source_tree)
            archive_files = archive_tree_blobs(archive_tree)
            integration_files = archive_tree_blobs(integration_tree)
            if source_files is None or archive_files is None or integration_files is None:
                return False

            def text_at(blob_sha: str | None) -> str | None:
                return None if blob_sha is None else _blob_text(repository, token, blob_sha)

            if not all(
                archive_owned_requirements_still_present(
                    text_at(source_files.get(path)),
                    text_at(archived_blob),
                    text_at(integration_files.get(path)),
                )
                for path, (archived_blob, _live_blob) in affected.items()
            ):
                return False

        # The proof is useful only while the observed refs and PR identity stay exact.
        latest_repository = _github_json(repository, token, "")
        latest_default_ref = _github_json(
            repository,
            token,
            _ref_api_path(f"refs/heads/{default_branch}"),
            allow_not_found=True,
        )
        latest_branch_ref = _github_json(
            repository,
            token,
            _ref_api_path(f"refs/heads/{branch}"),
            allow_not_found=True,
        )
        latest_candidates = _github_json(
            repository,
            token,
            "pulls?state=all&head="
            + quote(f"{repository.split('/', 1)[0]}:{branch}", safe="")
            + "&base="
            + quote(default_branch, safe="")
            + "&per_page=100",
        )
        latest_pr = _github_json(repository, token, f"pulls/{pr_number}")
        latest_default_object = (
            latest_default_ref.get("object") if isinstance(latest_default_ref, Mapping) else None
        )
        latest_branch_object = (
            latest_branch_ref.get("object") if isinstance(latest_branch_ref, Mapping) else None
        )
        latest_base = latest_pr.get("base") if isinstance(latest_pr, Mapping) else None
        latest_base_sha = latest_base.get("sha") if isinstance(latest_base, Mapping) else None
        return (
            isinstance(latest_repository, Mapping)
            and latest_repository.get("default_branch") == default_branch
            and isinstance(latest_default_object, Mapping)
            and latest_default_object.get("sha") == default_sha
            and isinstance(latest_branch_object, Mapping)
            and latest_branch_object.get("sha") == branch_sha
            and isinstance(latest_candidates, list)
            and len(latest_candidates) == 1
            and isinstance(latest_candidates[0], Mapping)
            and latest_candidates[0].get("number") == pr_number
            and isinstance(latest_pr, Mapping)
            and latest_pr.get("number") == pr_number
            and latest_pr.get("draft") is False
            and latest_pr.get("merged") is False
            and latest_base_sha == base_sha
            and archive_pr_identity_matches(
                latest_pr,
                repository=repository,
                issue_number=issue_number,
                change=change,
                branch=branch,
                branch_sha=branch_sha,
                default_branch=default_branch,
            )
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return False


def archive_pr_identity_matches(
    pull_request: Mapping[str, object],
    *,
    repository: str,
    issue_number: int,
    change: str,
    branch: str,
    branch_sha: str,
    default_branch: str,
) -> bool:
    """Qualify the Archive carrier identity independently of source readiness."""

    head = pull_request.get("head")
    base = pull_request.get("base")
    if not isinstance(head, Mapping) or not isinstance(base, Mapping):
        return False
    return (
        pull_request.get("state") == "open"
        and pull_request.get("merged") is not True
        and pull_request.get("title") == f"Archive OpenSpec change {change}"
        and _references_issue_nonclosing(pull_request.get("body"), issue_number)
        and head.get("ref") == branch
        and head.get("sha") == branch_sha
        and base.get("ref") == default_branch
        and _valid_sha(base.get("sha"))
        and _repository_full_name(head.get("repo")) == repository
        and _repository_full_name(base.get("repo")) == repository
    )


def _repository_full_name(value: object) -> str | None:
    if not isinstance(value, Mapping):
        return None
    full_name = value.get("full_name")
    return full_name if isinstance(full_name, str) else None


def _valid_ref(value: object) -> bool:
    if not _is_nonempty_string(value):
        return False
    ref = cast(str, value)
    return ref.startswith("refs/heads/") and ".." not in ref and ref.count("//") == 0


def _valid_fields(value: object, allowed: frozenset[str]) -> bool:
    return (
        isinstance(value, Mapping)
        and bool(value)
        and all(isinstance(key, str) and key in allowed for key in value)
    )


_ROUTING_LABEL_PREFIXES = tuple(f"{name}:" for name in ("agent", "action"))
_RESERVED_ISSUE_LABEL_PREFIXES = _ROUTING_LABEL_PREFIXES + ("human:", "intake:")


def _routing_label(value: object) -> bool:
    return isinstance(value, str) and not value.startswith(_RESERVED_ISSUE_LABEL_PREFIXES)


def _github_mutation_structurally_valid(
    source: WorkerRequest,
    payload: Mapping[str, object],
) -> bool:
    if payload.get("issue_number") != source.issue_number:
        return False
    operation = payload.get("operation")
    if not isinstance(operation, str):
        return False
    if operation not in allowed_github_mutation_operations(source.role, source.action):
        return False

    if operation == "application-materialize":
        try:
            find_materialization_payload(payload, source)
        except ValueError:
            return False
        return True

    if operation == "issue-update":
        fields = payload.get("fields")
        expected = payload.get("expected")
        return (
            _valid_fields(fields, _ALLOWED_ISSUE_FIELDS)
            and isinstance(expected, Mapping)
            and _valid_fields(expected, _ALLOWED_ISSUE_FIELDS)
        )
    if operation == "issue-label-add":
        return _is_nonempty_string(payload.get("label")) and _routing_label(payload.get("label"))
    if operation == "workflow-dispatch":
        inputs = payload.get("inputs")
        if (
            payload.get("workflow_id") != _ARCHIVE_WORKFLOW_ID
            or not _valid_branch(payload.get("ref"))
            or not isinstance(inputs, Mapping)
            or set(inputs) != _WORKFLOW_DISPATCH_INPUTS
            or not _is_nonempty_string(inputs.get("change"))
            or not _valid_positive_decimal(inputs.get("issue"))
            or not _valid_sha(inputs.get("revision"))
            or not isinstance(inputs.get("request_key"), str)
        ):
            return False
        issue = cast(str, inputs["issue"])
        revision = cast(str, inputs["revision"])
        return inputs["request_key"] == f"archive-{issue}-{revision}"
    if operation == "ref-delete":
        return _valid_ref(payload.get("ref")) and _valid_sha(payload.get("expected_sha"))
    if operation == "pull-request-create":
        head = payload.get("head")
        if (
            not _is_nonempty_string(payload.get("title"))
            or not isinstance(payload.get("body", ""), str)
            or not _valid_branch(head)
            or not _valid_branch(payload.get("base"))
            or not isinstance(payload.get("draft", False), bool)
        ):
            return False
        if isinstance(head, str) and head.startswith("agent/archive-"):
            return _valid_sha(payload.get("expected_head_sha"))
        return "expected_head_sha" not in payload
    if operation == "pull-request-update":
        number = payload.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            return False
        return _valid_sha(payload.get("expected_head_sha")) and _valid_fields(
            payload.get("fields"), _ALLOWED_PR_FIELDS
        )
    if operation == "pull-request-ready":
        number = payload.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            return False
        return _valid_sha(payload.get("expected_head_sha"))
    if operation == "pull-request-merge":
        number = payload.get("number")
        method = payload.get("merge_method", "merge")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            return False
        if (
            not _valid_sha(payload.get("expected_head_sha"))
            or not isinstance(method, str)
            or method not in _ALLOWED_MERGE_METHODS
            or ("readback_only" in payload and payload["readback_only"] is not True)
        ):
            return False
        presentation_keys = {"commit_title", "commit_message"} & set(payload)
        if not presentation_keys:
            return True
        if presentation_keys != {"commit_title", "commit_message"} or method == "rebase":
            return False
        _, presentation_complete = explicit_merge_presentation(
            cast(str | None, payload.get("commit_title")),
            cast(str | None, payload.get("commit_message")),
        )
        return presentation_complete
    return False


def _terminal_transition_structurally_valid(
    source: WorkerRequest,
    payload: Mapping[str, object],
    *,
    derived: bool,
) -> bool:
    return (
        derived
        and set(payload) == {"issue_number", "expected_change"}
        and payload.get("issue_number") == source.issue_number
        and _is_nonempty_string(payload.get("expected_change"))
    )


def _routing_transition_structurally_valid(
    source: WorkerRequest,
    payload: Mapping[str, object],
    *,
    derived: bool,
) -> bool:
    if not derived or set(payload) != {"issue_number", "action"}:
        return False
    if payload.get("issue_number") != source.issue_number:
        return False
    action = payload.get("action")
    if not isinstance(action, str):
        return False
    try:
        ModelAction(action)
    except ValueError:
        return False
    return True


def supported_effect_guard(source: WorkerRequest, effect: StagedEffect) -> bool:
    """Validate the bounded structural effect surface used by mapped Skills."""

    payload = _effect_payload(effect)
    if payload is None or payload.get("issue_number") != source.issue_number:
        return False

    if effect.kind == "issue-comment":
        return (
            set(payload) == {"issue_number", "body"}
            and isinstance(payload.get("body"), str)
            and bool(cast(str, payload["body"]).strip())
        )
    if effect.kind == "routing-transition":
        return _routing_transition_structurally_valid(
            source,
            payload,
            derived=effect.derived,
        )
    if effect.kind == "terminal-transition":
        return _terminal_transition_structurally_valid(
            source,
            payload,
            derived=effect.derived,
        )
    if effect.kind == GITHUB_MUTATION_KIND:
        return _github_mutation_structurally_valid(source, payload)
    return False


def _routing_identity(request: WorkerRequest) -> tuple[str, str]:
    return request.role, request.action


def _issue_label_names(payload: Mapping[str, object]) -> tuple[str, ...] | None:
    raw = payload.get("labels")
    if not isinstance(raw, list):
        return None
    names: list[str] = []
    for item in raw:
        if not isinstance(item, Mapping) or not isinstance(item.get("name"), str):
            return None
        names.append(cast(str, item["name"]))
    return tuple(names)


def _transition_labels(
    payload: Mapping[str, object],
    target_action: str | None,
) -> list[str] | None:
    names = _issue_label_names(payload)
    if names is None:
        return None
    labels = [name for name in names if not name.startswith(_ROUTING_LABEL_PREFIXES)]
    if target_action is not None:
        labels.append(f"action:{target_action}")
    return labels


def apply_effect_batch(
    batch: EffectBatch,
    *,
    fresh_preflight: FreshPreflight,
    effect_guard: EffectGuard,
    apply_effect: EffectApplier,
    observe_postcondition: PostconditionObserver,
    current_revision: str | None = None,
    pre_apply_guard: EffectGuard | None = None,
    apply_derived: bool = True,
    defer_issue_comments: bool = False,
    allow_pending_continuation: bool = False,
    carrier_plan_for_effect: CarrierPlanProvider | None = None,
    effect_rejection: EffectRejectionProvider | None = None,
    accepted_intent: bool = False,
    reconcile_only: bool = False,
    uncertain_effect_index: int | None = None,
    proven_empty_original_effects: bool = False,
    durable_checkpoint_revision: str | None = None,
    persist_application_decision: (
        Callable[[ActionApplicationDecision, str, str], bool] | None
    ) = None,
    original_322_recovery: bool = False,
    validate_implementation_delivery: Callable[[StagedEffect], bool] | None = None,
    validate_implementation_finding: Callable[[EffectBatch], bool] | None = None,
) -> ApplyResult:
    """Apply one typed batch after fresh source reauthorization."""

    current_preflight = fresh_preflight()
    typed_decision, derived_effect, typed_rejection = _typed_application_plan(
        batch,
        current_preflight,
        current_revision,
        allow_pending_continuation,
        accepted_intent,
        durable_checkpoint_revision,
        defer_issue_comments,
        observe_postcondition,
        original_322_recovery,
        validate_implementation_delivery,
        validate_implementation_finding,
    )
    if typed_rejection is not None:
        if (
            not accepted_intent
            and typed_decision is not None
            and persist_application_decision is not None
        ):
            reason = typed_rejection.reason
            if not persist_application_decision(typed_decision, "REJECTED", reason):
                return ApplyResult(False, "application decision postcondition not observed")
        return typed_rejection
    if typed_decision is None or derived_effect is None:
        return ApplyResult(False, "typed application rejected:plan-missing")

    # A development save has no formal consequence or derived routing write.
    apply_derived = apply_derived and not _implementation_development_save(batch)

    # A Lead retirement is one exact, irreversible carrier effect.  Do not
    # normalize away additional requested writes and then claim that only the
    # closure was accepted. The Application's one derived formal ACTION_RESULT
    # is not another semantic request. Enforce this on accepted-intent recovery.
    if (
        batch.typed_result is not None
        and (batch.source.role, batch.source.action) == ("lead", "resolve-question")
        and batch.typed_result.result.kind is ResultKind.READY
        and any(
            effect.kind == GITHUB_MUTATION_KIND
            and (_effect_payload(effect) or {}).get("operation") == "pull-request-update"
            and (_effect_payload(effect) or {}).get("fields") == {"state": "closed"}
            for effect in batch.effects
        )
        and (
            len(batch.effects) not in {1, 2}
            or batch.effects[0].kind != GITHUB_MUTATION_KIND
            or (
                len(batch.effects) == 2
                and not (
                    batch.effects[1].kind == "issue-comment"
                    and isinstance((_effect_payload(batch.effects[1]) or {}).get("body"), str)
                    and cast(str, (_effect_payload(batch.effects[1]) or {})["body"]).splitlines()[
                        :1
                    ]
                    == ["ACTION_RESULT"]
                )
            )
        )
    ):
        return ApplyResult(False, "typed application rejected:retirement-effect-cardinality")

    if apply_derived:
        if derived_effect.kind == "routing-transition" and not _typed_successor_effect_matches(
            derived_effect,
            typed_decision,
        ):
            return ApplyResult(False, "typed application rejected:successor-effect")
        if derived_effect.kind == "terminal-transition" and not _typed_terminal_effect_matches(
            derived_effect,
            typed_decision,
        ):
            return ApplyResult(False, "typed application rejected:terminal-effect")

    # Recovery indexes address the immutable accepted effect batch, even when
    # comments are held back until exact materialization validation completes.
    # The filtered execution order is never a second durable effect identity.
    indexed_effects_to_apply = tuple(
        (index, effect)
        for index, effect in enumerate(batch.effects)
        if not (defer_issue_comments and effect.kind == "issue-comment")
    )
    effects_to_apply = tuple(effect for _, effect in indexed_effects_to_apply)

    def rejected(
        reason: str,
        effect_index: int,
        *,
        completed_indexes: tuple[int, ...] = (),
        unfinished_boundary: str = "effect-precondition",
        mutation_status: str = "not-complete",
        operation_stage: str | None = None,
        write_call_entered: bool | None = None,
        raw_error: str | None = None,
    ) -> ApplyResult:
        failed_effect = (
            effects_to_apply[effect_index]
            if effect_index < len(effects_to_apply)
            else derived_effect
        )
        rejection = None if effect_rejection is None else effect_rejection()
        evidence = EffectRecoveryEvidence(
            failed_effect_index=(
                indexed_effects_to_apply[effect_index][0]
                if effect_index < len(indexed_effects_to_apply)
                else len(batch.effects)
            ),
            failed_effect_kind=failed_effect.kind,
            failed_effect_sha256=hashlib.sha256(
                failed_effect.payload_json.encode("utf-8")
            ).hexdigest(),
            completed_effect_indexes=tuple(
                indexed_effects_to_apply[index][0] for index in completed_indexes
            ),
            completed_effect_sha256=tuple(
                hashlib.sha256(effects_to_apply[index].payload_json.encode("utf-8")).hexdigest()
                for index in completed_indexes
            ),
            mutation_status=mutation_status,
            unfinished_boundary=unfinished_boundary,
            rejection=rejection,
            operation_stage=operation_stage,
            write_call_entered=write_call_entered,
            raw_error=raw_error,
        )
        return ApplyResult(False, reason, rejection=rejection, recovery_evidence=evidence)

    def interrupted_before_write(
        effect_index: int,
        completed: tuple[int, ...],
        exc: OSError,
        *,
        operation_stage: str = "BEFORE-WRITE",
    ) -> ApplyResult:
        # These are *invocation-local* facts, never historical NOT_APPLIED proof.
        return rejected(
            f"effect observation raised before write: {type(exc).__qualname__}",
            effect_index,
            completed_indexes=completed,
            unfinished_boundary="effect-precondition-exception",
            mutation_status="not-complete",
            operation_stage=operation_stage,
            write_call_entered=False,
            raw_error=str(exc),
        )

    # ACCEPT is the immutable linearization point.  A new process may enter
    # after any GitHub write (including a write whose HTTP response was lost).
    # Its exact postcondition is checked *before* any mutation precondition:
    # the latter normally describes the pre-write state and can no longer
    # hold once the effect is durable.  Never infer completion from a failed
    # guard, and never apply this shortcut to an unaccepted worker request.
    completed_before: set[int] = set()
    if accepted_intent:
        for index, effect in enumerate(effects_to_apply):
            try:
                if observe_postcondition(effect):
                    completed_before.add(index)
            except OSError as exc:
                # The first observation is also an I/O boundary. Preserve
                # the exact observed prefix instead of escaping without a
                # recovery checkpoint or inferring historical non-attempt.
                return interrupted_before_write(
                    index, tuple(sorted(completed_before)), exc, operation_stage="READ"
                )

    def unproven_effect(missing: int | None) -> ApplyResult:
        failed_effect = effects_to_apply[missing] if missing is not None else derived_effect
        failed_index = (
            indexed_effects_to_apply[missing][0] if missing is not None else len(batch.effects)
        )
        observed_complete = tuple(sorted(completed_before))
        recovery = EffectRecoveryEvidence(
            failed_effect_index=failed_index,
            failed_effect_kind=failed_effect.kind,
            failed_effect_sha256=hashlib.sha256(failed_effect.payload_json.encode()).hexdigest(),
            completed_effect_indexes=tuple(
                indexed_effects_to_apply[index][0] for index in observed_complete
            ),
            completed_effect_sha256=tuple(
                hashlib.sha256(effects_to_apply[index].payload_json.encode()).hexdigest()
                for index in observed_complete
            ),
            mutation_status="unknown",
            unfinished_boundary="effect-reconciliation",
            rejection=None,
        )
        return ApplyResult(
            False,
            "indeterminate accepted effects require reconciliation",
            recovery_evidence=recovery,
        )

    # A recorded unknown write establishes an exact *attempted* boundary.
    # Only effects at/before it must be proved complete without a new write.
    # A strictly later effect was never attempted by the sequential engine;
    # after the uncertain prefix is proved complete its ordinary fresh guard
    # may apply it (notably the original formal result and legal successor).
    # An absent boundary retains the older, more restrictive read-only mode.
    if reconcile_only:
        valid_index = uncertain_effect_index is None or (
            type(uncertain_effect_index) is int
            and (uncertain_effect_index >= 0 or proven_empty_original_effects)
            and uncertain_effect_index <= len(batch.effects)
        )
        if (
            not accepted_intent
            or not valid_index
            or (proven_empty_original_effects and uncertain_effect_index != -1)
        ):
            return ApplyResult(False, "indeterminate accepted effects require reconciliation")
        if proven_empty_original_effects:
            # The caller has already proven an exact empty immutable source.
            # Only the Application-owned formal result may follow that empty
            # attempted frontier; no untrusted/new control write can enter.
            expected_marker = (
                "REVIEW_RESULT"
                if batch.source.role == "reviewer"
                else "MERGE_RESULT"
                if batch.source.action.startswith("merge-")
                else "ACTION_RESULT"
            )
            if len(batch.effects) != 1 or batch.effects[0].kind != "issue-comment":
                return ApplyResult(False, "empty accepted original has unexpected Effects")
            payload = _effect_payload(batch.effects[0])
            if (
                not isinstance(payload, Mapping)
                or not isinstance(payload.get("body"), str)
                or not cast(str, payload["body"]).startswith(expected_marker + "\n")
            ):
                return ApplyResult(False, "empty accepted original has no bounded formal result")
        observed_through = (
            len(batch.effects) if uncertain_effect_index is None else uncertain_effect_index
        )
        missing = next(
            (
                index
                for index, (original_index, _effect) in enumerate(indexed_effects_to_apply)
                if original_index <= observed_through and index not in completed_before
            ),
            None,
        )
        if missing is not None:
            return unproven_effect(missing)
        if (
            apply_derived
            and uncertain_effect_index == len(batch.effects)
            and not observe_postcondition(derived_effect)
        ):
            # An ambiguous derived routing/terminal write is no safer to
            # replay than an ambiguous worker-requested effect.
            return unproven_effect(None)
    for index, effect in enumerate(effects_to_apply):
        if index in completed_before:
            continue
        try:
            guard_ok = effect_guard(effect)
        except OSError as exc:
            # The preflight guard pass has issued *no* Effects yet. Point
            # the checkpoint at the earliest unobserved Effect, not the
            # later guard whose GET failed.
            first_pending = next(
                (position for position in range(index + 1) if position not in completed_before),
                index,
            )
            proven_prefix = tuple(
                sorted(position for position in completed_before if position < first_pending)
            )
            return interrupted_before_write(first_pending, proven_prefix, exc)
        if not guard_ok:
            # Evidence describes the exact completed prefix at this boundary.
            # Later completed Effects are not a sequential write certificate.
            return rejected(
                "effect precondition rejected",
                index,
                completed_indexes=tuple(
                    sorted(position for position in completed_before if position < index)
                ),
                operation_stage="BEFORE-WRITE",
                write_call_entered=False,
            )

    if (
        not accepted_intent
        and persist_application_decision is not None
        and not persist_application_decision(
            typed_decision,
            "ACCEPTED",
            "application accepted",
        )
    ):
        return ApplyResult(False, "application decision postcondition not observed")

    # Execute original and Application-derived Effects through the same
    # guard/write/postcondition boundary. Derived Effects remain last, after
    # the original frontier is fully observed or durably applied.
    completed_indexes: list[int] = []
    execution_order = (*effects_to_apply, derived_effect) if apply_derived else effects_to_apply
    for index, effect in enumerate(execution_order):
        is_derived = index == len(effects_to_apply)
        try:
            observed = index in completed_before or (
                accepted_intent and observe_postcondition(effect)
            )
        except OSError as exc:
            return interrupted_before_write(
                index, tuple(completed_indexes), exc, operation_stage="READ"
            )
        if observed:
            if is_derived:
                return ApplyResult(True, "already-durable")
            completed_indexes.append(index)
            continue
        try:
            guard_ok = effect_guard(effect)
        except OSError as exc:
            return interrupted_before_write(index, tuple(completed_indexes), exc)
        if not guard_ok:
            return rejected(
                "effect precondition rejected",
                index,
                completed_indexes=tuple(completed_indexes),
                operation_stage="BEFORE-WRITE",
                write_call_entered=False,
            )

        # The extra evidence belongs only to this as-yet unattempted Effect.
        # Classify its failed GET or predicate before entering the mutator, and
        # retain the completed prefix if a later derived Effect is blocked.
        if pre_apply_guard is not None:
            try:
                adjacent_ok = pre_apply_guard(effect)
            except OSError as exc:
                return interrupted_before_write(index, tuple(completed_indexes), exc)
            if not adjacent_ok:
                return rejected(
                    "effect precondition became stale",
                    index,
                    completed_indexes=tuple(completed_indexes),
                    operation_stage="BEFORE-WRITE",
                    write_call_entered=False,
                )

        boundary = "derived-effect-postcondition" if is_derived else "effect-postcondition"
        try:
            apply_effect(effect)
        except CarrierRequired:
            raise
        except OSError as exc:
            operation = "derived" if is_derived else "effect"
            return rejected(
                f"{operation} write outcome unavailable: {type(exc).__qualname__}",
                index,
                completed_indexes=tuple(completed_indexes),
                unfinished_boundary=boundary,
                mutation_status="unknown",
                operation_stage="WRITE",
                write_call_entered=True,
                raw_error=str(exc),
            )
        try:
            observed_after = observe_postcondition(effect)
        except OSError as exc:
            return rejected(
                (
                    "derived postcondition observation unavailable"
                    if is_derived
                    else "durable postcondition observation unavailable"
                ),
                index,
                completed_indexes=tuple(completed_indexes),
                unfinished_boundary=boundary,
                mutation_status="unknown",
                operation_stage="AFTER-WRITE",
                write_call_entered=True,
                raw_error=str(exc),
            )
        if not observed_after:
            return rejected(
                "durable postcondition not observed",
                index,
                completed_indexes=tuple(completed_indexes),
                unfinished_boundary=boundary,
                mutation_status="unknown",
                operation_stage="AFTER-WRITE",
                write_call_entered=True,
            )
        if not is_derived:
            completed_indexes.append(index)

    return ApplyResult(True, "applied")


def _as_mapping(value: object) -> Mapping[str, object] | None:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else None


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
        incomplete_error="application evidence comment list is incomplete",
        malformed_error="application evidence comment list is malformed",
    )


class _ApplicationDecisionAlreadyObserved(RuntimeError):
    """A fresh marker must not claim an existing ACCEPT as this invocation's write."""


def persist_native_application_evidence_comment(
    *,
    repository: str,
    token: str,
    issue_number: int,
    body: str,
    errors: tuple[str, str, str, str],
    read: Callable[..., object | None],
    list_comments: Callable[[str, str, str], tuple[Mapping[str, object], ...]],
    fresh_decision_request_id: int | None = None,
) -> int:
    """Single native comment lookup/write/fresh-proof owner for Application evidence.

    The callers retain distinct accepted/activation/recovery authorization and
    error contracts. Only durable GitHub Actions provenance can satisfy a write.
    """
    comments = list_comments(repository, token, f"issues/{issue_number}/comments?sort=created")
    if fresh_decision_request_id is not None and any(
        is_github_actions_comment(item)
        and (record := parse_application_decision(item.get("body"))) is not None
        and record.request_comment_id == fresh_decision_request_id
        for item in comments
    ):
        # This is the mutation-adjacent list. A different body for the
        # same request is just as ineligible as an identical prior ACCEPT.
        raise _ApplicationDecisionAlreadyObserved("application marker decision already observed")
    matches = [
        item for item in comments if is_github_actions_comment(item) and item.get("body") == body
    ]
    if len(matches) > 1:
        raise RuntimeError(errors[0])
    if matches:
        existing_id = _positive_comment_id(matches[0].get("id"))
        if existing_id is None:
            raise RuntimeError(errors[1])
        return existing_id
    response = read(
        repository,
        token,
        f"issues/{issue_number}/comments",
        method="POST",
        payload={"body": body},
    )
    comment_id = (
        None if not isinstance(response, Mapping) else _positive_comment_id(response.get("id"))
    )
    if (
        not isinstance(response, Mapping)
        or comment_id is None
        or response.get("body") != body
        or not is_github_actions_comment(response)
    ):
        raise RuntimeError(errors[2])
    observed = read(repository, token, f"issues/comments/{comment_id}")
    if (
        not isinstance(observed, Mapping)
        or observed.get("id") != comment_id
        or observed.get("body") != body
        or not is_github_actions_comment(observed)
    ):
        raise RuntimeError(errors[3])
    return comment_id


def _github_json(
    repository: str,
    token: str,
    api_path: str,
    *,
    method: str = "GET",
    payload: Mapping[str, object] | None = None,
    allow_not_found: bool = False,
) -> object | None:
    repository_url = f"https://api.github.com/repos/{repository}"
    url = repository_url if not api_path else f"{repository_url}/{api_path.lstrip('/')}"
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(  # noqa: S310 - fixed trusted GitHub API host
        url,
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
            raw = github_read_bytes_with_retry(
                request,
                open_request=urlopen,  # noqa: S310 - trusted GitHub API host
                wait=time.sleep,
            )
        else:
            # Unknown write outcome: never replay this request at transport.
            raw = github_write_bytes(request, api_path=api_path, open_request=urlopen)
    except HTTPError as exc:
        if allow_not_found and exc.code == 404:
            return None
        raise
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def _shallow_matches(actual: Mapping[str, object], expected: Mapping[str, object]) -> bool:
    return all(actual.get(key) == value for key, value in expected.items())


def _pull_request_head_sha(payload: Mapping[str, object]) -> str | None:
    head = payload.get("head")
    if not isinstance(head, Mapping):
        return None
    sha = head.get("sha")
    return sha if isinstance(sha, str) else None


def _ref_api_path(ref: str) -> str:
    return f"git/ref/{quote(ref.removeprefix('refs/'), safe='/')}"


def _ref_mutation_path(ref: str) -> str:
    return f"git/refs/{quote(ref.removeprefix('refs/'), safe='/')}"


def _revision_is_ancestor(
    repository: str,
    token: str,
    ancestor: str,
    descendant: str,
) -> bool:
    if ancestor == descendant:
        return True
    try:
        comparison = _github_json(
            repository,
            token,
            f"compare/{ancestor}...{descendant}",
        )
    except (HTTPError, OSError, TypeError, ValueError):
        return False
    base_commit = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
    return bool(
        isinstance(comparison, Mapping)
        and comparison.get("status") == "ahead"
        and isinstance(base_commit, Mapping)
        and base_commit.get("sha") == ancestor
    )


def _workflow_run_head_matches_request(
    repository: str,
    token: str,
    *,
    run_head_sha: object,
    request_revision: str,
    current_revision: str | None,
) -> bool:
    if not _valid_sha(run_head_sha) or not _valid_sha(request_revision):
        return False
    if run_head_sha == request_revision:
        return True
    if not _valid_sha(current_revision):
        return False
    run_head = cast(str, run_head_sha)
    current = cast(str, current_revision)
    return _revision_is_ancestor(
        repository,
        token,
        request_revision,
        run_head,
    ) and _revision_is_ancestor(repository, token, run_head, current)


class GitHubEffectAdapter:
    """Production adapter for bounded durable effects requested by mapped workers."""

    def __init__(
        self,
        repository: str,
        token: str,
        source: WorkerRequest,
        *,
        authorized_change: str,
        current_revision: str | None = None,
        expected_result_kind: str | None = None,
        request_comment_id: int | None = None,
        materialization_promote_change: bool = False,
        validated_materialization_revision: str | None = None,
        allow_pending_continuation: bool = False,
        pending_application_correlation: str | None = None,
        authorization_revision: str | None = None,
        accepted_intent: bool = False,
        physical_marker_save: bool = False,
        settled_reconciliation_base: str | None = None,
        physical_development_save: bool = False,
        accepted_correction_observer: (
            Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None
        ) = None,
        historical_archive_settlement: HistoricalArchiveSettlement | None = None,
    ) -> None:
        self.repository = repository
        self.token = token
        self.source = source
        self.authorized_change = authorized_change
        self.current_revision = current_revision
        self.expected_result_kind = expected_result_kind
        self.request_comment_id = request_comment_id
        self.materialization_promote_change = materialization_promote_change
        self.validated_materialization_revision = validated_materialization_revision
        self.allow_pending_continuation = allow_pending_continuation
        self.pending_application_correlation = pending_application_correlation
        self.authorization_revision = authorization_revision
        self.accepted_intent = accepted_intent
        self._physical_marker_save = physical_marker_save
        self._settled_reconciliation_base = settled_reconciliation_base
        self._physical_development_save = physical_development_save
        self._qualified_marker_proof: MaterializationProof | None = None
        self._fresh_marker_admission: FreshMarkerAdmission | None = None
        self._marker_acceptance_observed = False
        self._qualified_delivery_evidence: dict[str, object] | None = None
        self._accepted_correction_observer = (
            accepted_correction_observer if accepted_intent else None
        )
        self._historical_archive_settlement = (
            historical_archive_settlement
            if accepted_intent
            and historical_archive_settlement is not None
            and historical_archive_settlement.issue_number == source.issue_number
            and historical_archive_settlement.change == authorized_change
            and historical_archive_settlement.current_revision == current_revision
            and historical_archive_settlement.owner_request_id == request_comment_id
            and historical_archive_settlement.owner_authorization_revision == authorization_revision
            and historical_archive_settlement.archive_head is not None
            and (source.role, source.action, expected_result_kind)
            == ("lead", "finalize-change", "archive-ready")
            else None
        )
        self._last_rejection: ApplicationRejection | None = None
        self._comment_ids: dict[StagedEffect, int] = {}
        self._routing_targets: dict[StagedEffect, str] = {}
        self._created_pr_numbers: dict[StagedEffect, int] = {}
        self._terminal_transitions: set[StagedEffect] = set()
        self._idempotent_merges: set[StagedEffect] = set()
        self._merge_metadata: dict[str, tuple[str, str]] = {}
        self._merge_projections: dict[int, OpenSpecReviewProjection] = {}
        self._settled_merge: SettledMergeCarrier | None = None
        self._materialization_targets: dict[StagedEffect, ValidationResourceTarget] = {}

    def bind_settled_merge(self, settled: SettledMergeCarrier) -> None:
        """Pin adapter reconciliation to the already-qualified immutable native object."""
        binding = settled.qualified
        plan = binding.plan
        if (
            self._settled_merge is not None
            or not self.accepted_intent
            or self.request_comment_id != binding.request_comment_id
            or (plan.repository, plan.issue_number, plan.change, plan.action, plan.operation)
            != (
                self.repository,
                self.source.issue_number,
                self.authorized_change,
                self.source.action,
                "pull-request-merge",
            )
        ):
            raise RuntimeError("settled merge is not the adapter's original accepted effect")
        self._settled_merge = settled

    def bind_fresh_marker_admission(
        self,
        qualification: FreshMarkerAdmission,
        *,
        application_request_body: str | None,
    ) -> None:
        """Attach the Application-owned proof, never a worker evidence field."""
        materialization = qualification.materialization
        request = materialization.application_request
        if (
            self._fresh_marker_admission is not None
            or not self._physical_marker_save
            or self.accepted_intent
            or self.allow_pending_continuation
            or self.request_comment_id is None
            or qualification.repository != self.repository
            or qualification.source != self.source
            or qualification.request_comment_id != self.request_comment_id
            or qualification.dispatch.authorization_revision != self.current_revision
            or qualification.dispatch.authorization_revision != self.authorization_revision
            or application_request_body is None
            or qualification.request_body_sha256 != _sha256_text(application_request_body)
            or (
                (qualification.quality is None or qualification.quality.outcome != "PASS")
                and not (
                    qualification.quality is None
                    and qualification.delta is not None
                    and qualification.delta.cleared
                    and not qualification.delta.checked
                )
            )
            or materialization.disposition != "INCOMPLETE"
            or materialization.carrier_plan is not None
            or (
                materialization.marker_normalization is not None
                and materialization.marker_normalization.default_revision != self.current_revision
            )
            or request is None
            or request.pr_number is None
            or request.issue_number != self.source.issue_number
            or request.change != self.authorized_change
        ):
            raise RuntimeError("fresh marker proof does not bind this Application invocation")
        self._fresh_marker_admission = qualification

    def _delivery_carrier_matches(self) -> bool:
        evidence = self._qualified_delivery_evidence
        current_revision = self.current_revision
        if evidence is None or current_revision is None:
            return False
        revision = evidence.get("revision")
        branch = evidence.get("branch")
        marker_blob = evidence.get("marker_blob")
        current_task_blob = evidence.get("current_task_blob", marker_blob)
        pr_number = evidence.get("pr_number")
        if (
            not isinstance(revision, str)
            or not _valid_sha(revision)
            or not isinstance(branch, str)
            or not _valid_sha(marker_blob)
            or not _valid_sha(current_task_blob)
            or not isinstance(pr_number, int)
            or isinstance(pr_number, bool)
            or pr_number <= 0
        ):
            return False
        carrier = qualify_implementation_carrier(
            repository=self.repository,
            token=self.token,
            source=self.source,
            change=self.authorized_change,
            current_revision=current_revision,
            pr_number=pr_number,
            read=_github_json,
        )
        if (
            carrier.branch != branch
            or carrier.head_sha != revision
            or _content_sha_at(
                self.repository,
                self.token,
                path=f"openspec/changes/{self.authorized_change}/tasks.md",
                revision=revision,
            )
            != current_task_blob
        ):
            return False
        if carrier.disposition == "QUALIFIED":
            return True
        # Formal delivery observes the exact live carrier; it does not write
        # its ref. Apply the existing read-only projection for true divergence.
        from investment_strategy.scheduled_agent_validation_resource import (
            _prove_clean_diverged_openspec_target,
        )

        try:
            if (
                carrier.disposition == "RECONCILIATION_REQUIRED"
                and carrier.reason
                in {
                    "initial-carrier-requires-default-reconciliation",
                    "continuation-carrier-requires-default-reconciliation",
                    "carrier-pr-base-is-stale",
                }
                and carrier.default_is_ancestor
            ):
                return self._default_branch_still_current()
            return (
                _prove_clean_diverged_openspec_target(
                    carrier,
                    repository=self.repository,
                    token=self.token,
                    default_branch=self._default_branch() or "",
                    expected_head=revision,
                    expected_default=current_revision,
                )
                is not None
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def _delivery_gates_are_current(self) -> bool:
        """Re-observe the same qualified native gates before a new formal write."""
        from investment_strategy.issue_comment_bridge import (
            _native_strict_marker_evidence,
            _ordinary_delivery_quality,
            plan_native_quality_verification,
        )

        evidence = self._qualified_delivery_evidence
        current_revision = self.current_revision
        if evidence is None or current_revision is None:
            return False
        revision = evidence.get("revision")
        branch = evidence.get("branch")
        quality = _as_mapping(evidence.get("quality"))
        dispatch = _as_mapping(evidence.get("dispatch"))
        if (
            not isinstance(revision, str)
            or not isinstance(branch, str)
            or quality is None
            or dispatch is None
            or quality.get("revision") != revision
            or quality.get("branch") != branch
            or quality.get("authorization_revision") != current_revision
            or dispatch.get("authorization_revision") != current_revision
        ):
            return False
        request_id = _positive_comment_id(quality.get("request_comment_id"))
        dispatch_id = _positive_comment_id(dispatch.get("dispatch_request_comment_id"))
        run_id = _positive_comment_id(dispatch.get("run_id"))
        run_attempt = _positive_comment_id(dispatch.get("run_attempt"))
        workflow_blob = quality.get("workflow_blob")
        obligation_id = quality.get("obligation_id")
        if (
            dispatch_id is None
            or run_id is None
            or run_attempt is None
            or not isinstance(workflow_blob, str)
        ):
            return False
        try:
            default_branch = self._default_branch()
            if default_branch is None:
                return False
            if request_id is None and "request_comment_id" not in quality:
                pr_number = _positive_comment_id(evidence.get("pr_number"))
                attempts, strict = quality.get("attempts"), evidence.get("strict")
                if (
                    pr_number is None
                    or not isinstance(attempts, list)
                    or not attempts
                    or not isinstance(strict, list)
                    or not strict
                    or any(
                        not isinstance(item, list)
                        or len(item) != 3
                        or any(_positive_comment_id(value) is None for value in item)
                        for item in strict
                    )
                    or "obligation_id" in quality
                    or "accepted_decision_sha256" in quality
                ):
                    return False
                current_quality = _ordinary_delivery_quality(
                    self.repository,
                    self.token,
                    revision=revision,
                    branch=branch,
                    pr_number=pr_number,
                    issue_number=self.source.issue_number,
                    change=self.authorized_change,
                    authorization_revision=current_revision,
                    default_branch=default_branch,
                    read=_github_json,
                    citation=quality,
                )
                cited = frozenset((item[0], item[1], item[2]) for item in strict)
                return (
                    current_quality == quality
                    and len(cited) == len(strict)
                    and cited.issubset(
                        _native_strict_marker_evidence(
                            self.repository,
                            self.token,
                            revision=revision,
                            branch=branch,
                            current_revision=current_revision,
                            read=_github_json,
                            verify_pinned_toolchain=True,
                        )
                    )
                )
            if request_id is None or not isinstance(obligation_id, str):
                return False
            comments = _paged_github_list(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}/comments?sort=created",
            )
            matches = [
                (item, record)
                for item in comments
                if is_github_actions_comment(item)
                for record in (parse_application_decision(item.get("body")),)
                if record is not None and record.request_comment_id == request_id
            ]
            if len(matches) != 1:
                return False
            item, record = matches[0]
            comment_id = _positive_comment_id(item.get("id"))
            body = item.get("body")
            accepted_at = item.get("created_at")
            issue_url = (
                f"https://api.github.com/repos/{self.repository}/issues/{self.source.issue_number}"
            )
            if (
                comment_id is None
                or not isinstance(body, str)
                or _sha256_text(body) != quality.get("accepted_decision_sha256")
                or not isinstance(accepted_at, str)
                or item.get("updated_at") != accepted_at
                or item.get("issue_url") != issue_url
                or record.disposition != "ACCEPTED"
                or record.issue_number != self.source.issue_number
                or record.role != self.source.role
                or record.action != self.source.action
                or record.change != self.authorized_change
                or record.result_kind != "more-implementation-required"
            ):
                return False
            observed = _github_json(self.repository, self.token, f"issues/comments/{comment_id}")
            if (
                not isinstance(observed, Mapping)
                or not is_github_actions_comment(observed)
                or any(
                    observed.get(key) != item.get(key)
                    for key in ("id", "body", "created_at", "updated_at", "issue_url")
                )
            ):
                return False
            observation = plan_native_quality_verification(
                self.repository,
                self.token,
                revision=revision,
                branch=branch,
                workflow_blob=workflow_blob,
                obligation_id=obligation_id,
                accepted_at=accepted_at,
                current_revision=current_revision,
                default_branch=default_branch,
                request_comment_id=dispatch_id,
                run_id=run_id,
                run_attempt=run_attempt,
                read=_github_json,
                observe_only=True,
                bounded_current_marker=True,
            )
            return observation.outcome == "PASS" and bool(
                _native_strict_marker_evidence(
                    self.repository,
                    self.token,
                    revision=revision,
                    branch=branch,
                    current_revision=current_revision,
                    read=_github_json,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def validate_implementation_finding(self, batch: EffectBatch) -> bool:
        """Qualify native finding scope and its clarification before ACCEPT."""
        from investment_strategy.issue_comment_bridge import (
            qualify_initial_finding_scope_clarification,
            qualify_initial_implementation_finding,
        )

        typed = batch.typed_result
        revision = self.current_revision
        if typed is None or revision is None or not _valid_sha(revision):
            return False
        publication_only = (
            len(batch.effects) == 1
            and batch.effects[0].kind == "issue-comment"
            and not batch.effects[0].derived
        )
        if (self.source.role, self.source.action) == ("lead", "resolve-question"):
            try:
                return self._default_branch_still_current() and (
                    qualify_initial_finding_scope_clarification(
                        self.repository,
                        self.token,
                        source=self.source,
                        change=self.authorized_change,
                        clarification=batch.finding_scope_clarification,
                        publication_only=publication_only,
                        current_revision=revision,
                        read=_github_json,
                    )
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                return False
        if not publication_only:
            return False
        payload = _effect_payload(batch.effects[0])
        body = payload.get("body") if payload is not None else None
        if not isinstance(body, str):
            return False
        try:
            if not self._default_branch_still_current():
                return False
            return qualify_initial_implementation_finding(
                self.repository,
                self.token,
                source=self.source,
                change=self.authorized_change,
                evidence_ref=typed.result.evidence_ref,
                reviewed_task_ids=batch.reviewed_task_ids,
                formal_body=body,
                current_revision=revision,
                read=_github_json,
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def validate_implementation_delivery(self, effect: StagedEffect) -> bool:
        """Qualify publication independently of legacy checkpoint materialization."""
        from investment_strategy.issue_comment_bridge import (
            qualify_initial_implementation_delivery,
            qualify_retained_implementation_delivery,
        )

        current_revision = self.current_revision
        result_kind = self.expected_result_kind
        request_id = self.request_comment_id
        payload = _effect_payload(effect)
        body = payload.get("body") if payload is not None else None
        if (
            current_revision is None
            or not _valid_sha(current_revision)
            or request_id is None
            or result_kind is None
            or not isinstance(body, str)
        ):
            return False
        values = dict(line.split(": ", 1) for line in body.splitlines()[1:])
        revision = values.get("Revision")
        if revision is None or not _valid_sha(revision):
            return False
        try:
            default_branch = self._default_branch()
            if default_branch is None or not self._default_branch_still_current():
                return False
            if self.accepted_intent:
                comments = _paged_github_list(
                    self.repository,
                    self.token,
                    f"issues/{self.source.issue_number}/comments?sort=created",
                )
                matches = [
                    (item, record)
                    for item in comments
                    if is_github_actions_comment(item)
                    for record in (parse_application_decision(item.get("body")),)
                    if record is not None and record.request_comment_id == request_id
                ]
                if len(matches) != 1:
                    return False
                item, record = matches[0]
                comment_id = _positive_comment_id(item.get("id"))
                if (
                    comment_id is None
                    or record.disposition != "ACCEPTED"
                    or record.issue_number != self.source.issue_number
                    or record.role != self.source.role
                    or record.action != self.source.action
                    or record.change != self.authorized_change
                    or record.result_kind != result_kind
                    or record.authorization_revision != self.authorization_revision
                ):
                    return False
                observed = _github_json(
                    self.repository, self.token, f"issues/comments/{comment_id}"
                )
                if (
                    not isinstance(observed, Mapping)
                    or not is_github_actions_comment(observed)
                    or observed.get("id") != comment_id
                    or observed.get("body") != item.get("body")
                ):
                    return False
                raw = json.loads(record.raw_worker_result)
                evidence = (
                    raw.get("_native_implementation_delivery") if isinstance(raw, dict) else None
                )
                if (
                    not isinstance(evidence, dict)
                    or evidence.get("revision") != revision
                    or evidence.get("result_kind") != result_kind
                ):
                    return False
                finding_fields = {
                    "finding_application_correlation",
                    "finding_accepted_decision_sha256",
                    "finding_revision",
                }
                if not finding_fields.intersection(evidence):
                    retained = qualify_retained_implementation_delivery(
                        self.repository,
                        self.token,
                        source=self.source,
                        record=record,
                        current_revision=current_revision,
                        default_branch=default_branch,
                        read=_github_json,
                    )
                    if retained != evidence:
                        return False
                elif not finding_fields.issubset(evidence):
                    return False
                self._qualified_delivery_evidence = evidence
                return self._delivery_carrier_matches() or (
                    self._existing_issue_comment(self._application_bound_comment_body(body))
                    is not None
                )
            evidence = qualify_initial_implementation_delivery(
                self.repository,
                self.token,
                source=self.source,
                change=self.authorized_change,
                revision=revision,
                result_kind=result_kind,
                request_comment_id=request_id,
                current_revision=current_revision,
                default_branch=default_branch,
            )
            if evidence is None:
                return False
            self._qualified_delivery_evidence = evidence
            return self._delivery_carrier_matches()
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def effect_rejection(self) -> ApplicationRejection | None:
        return self._last_rejection

    def _current_issue(self) -> Mapping[str, object] | None:
        payload = _github_json(
            self.repository,
            self.token,
            f"issues/{self.source.issue_number}",
        )
        return payload if isinstance(payload, Mapping) else None

    def _authorized_issue_observation(
        self,
        current: Mapping[str, object] | None = None,
    ) -> GitHubIssueObservation | None:
        payload = self._current_issue() if current is None else current
        if payload is None:
            return None
        observation = normalize_github_issue(payload)
        if (
            observation is None
            or not observation.authoritative
            or observation.issue_number != self.source.issue_number
            or observation.state != "open"
            or not self._routing_is_current_or_accepted_successor(observation.routing)
            or observation.change != self.authorized_change
        ):
            return None
        return observation

    def _accepted_successor_routing(self) -> tuple[str, str] | None:
        """Derive the only frontier an immutable accepted intent may resume on."""

        if not self.accepted_intent or not isinstance(self.expected_result_kind, str):
            return None
        try:
            successor = next_action(
                ModelAction(self.source.action),
                TypedResult(ResultKind(self.expected_result_kind)),
            )
        except (TypeError, ValueError):
            return None
        return None if successor is None else (role_for(successor).value, successor.value)

    def _routing_is_current_or_accepted_successor(
        self,
        routing: tuple[str, str] | None,
    ) -> bool:
        return routing == _routing_identity(self.source) or (
            self.accepted_intent and routing == self._accepted_successor_routing()
        )

    def _source_still_current(self) -> bool:
        return self._authorized_issue_observation() is not None

    def _default_branch_still_current(self) -> bool:
        if self.current_revision is None:
            return True
        branch = self._default_branch()
        return branch is not None and self._default_branch_revision(branch) == self.current_revision

    def _default_branch(self) -> str | None:
        payload = _github_json(self.repository, self.token, "")
        if not isinstance(payload, Mapping):
            return None
        branch = payload.get("default_branch")
        return branch if _valid_branch(branch) else None

    def _default_branch_revision(self, branch: str) -> str | None:
        payload = _github_json(
            self.repository,
            self.token,
            _ref_api_path(f"refs/heads/{branch}"),
            allow_not_found=True,
        )
        if not isinstance(payload, Mapping):
            return None
        obj = payload.get("object")
        if not isinstance(obj, Mapping):
            return None
        sha = obj.get("sha")
        return sha if _valid_sha(sha) else None

    def _formal_correlation(self) -> str | None:
        if (
            self.authorized_change == "unset"
            or self.current_revision is None
            or self.expected_result_kind is None
            or self.request_comment_id is None
        ):
            return None
        return formal_application_correlation(
            self.source,
            change=self.authorized_change,
            result_kind=self.expected_result_kind,
            current_revision=self.current_revision,
            request_comment_id=self.request_comment_id,
        )

    def _expected_formal_correlation(self) -> str | None:
        return self.pending_application_correlation or self._formal_correlation()

    def _formal_consequence_ready(self) -> bool:
        """Require successor-ready repository evidence before formal commit."""

        if self.authorized_change == "unset" or self.expected_result_kind is None:
            return True
        try:
            spec = consequence_spec_for(self.source.action, self.expected_result_kind)
        except ValueError:
            return False
        if spec.evidence_target is EvidenceTarget.MERGED_PR_HEAD and not self.accepted_intent:
            # Legacy raw-result callers may still carry a historical formal
            # projection.  Normal semantic intents never reach this branch:
            # the fresh planner withholds MERGE_RESULT until the merged
            # carrier predicate below is proven.  Keep this bounded reader
            # compatibility while migration envelopes drain.
            return True
        if spec.completion_predicate == "archive-pr-successor-ready":
            if self._historical_archive_settlement is not None:
                return True
            return archive_pr_readiness_complete(
                repository=self.repository,
                token=self.token,
                issue_number=self.source.issue_number,
                change=self.authorized_change,
                current_revision=cast(str, self.current_revision),
            )
        if spec.evidence_target is EvidenceTarget.MERGED_PR_HEAD:
            return merged_pr_readiness_complete(
                repository=self.repository,
                token=self.token,
                issue_number=self.source.issue_number,
                action=self.source.action,
                change=self.authorized_change,
                current_revision=cast(str, self.current_revision),
            )
        return True

    def _pull_request_matches_source(
        self,
        payload: Mapping[str, object],
        number: int,
        observation: GitHubIssueObservation,
        default_branch: str,
        *,
        allow_reconciliation: bool = False,
        require_settled_review: bool = False,
    ) -> bool:
        if self._settled_merge is not None and (
            self._settled_merge.qualified.plan.target.get("pull_request_number") != number
            or self._settled_merge.merge_commit_sha != payload.get("merge_commit_sha")
            or payload.get("state") != "closed"
            or payload.get("merged") is not True
        ):
            return False
        head = payload.get("head")
        base = payload.get("base")
        if not isinstance(head, Mapping) or not isinstance(base, Mapping):
            return False
        if self.source.action in _IMPLEMENTATION_ACTIONS:
            latest_default = self._default_branch_revision(default_branch)
            if latest_default is None:
                return False
            decision = qualify_implementation_carrier(
                repository=self.repository,
                token=self.token,
                source=self.source,
                change=observation.change,
                pr_number=number,
                current_revision=latest_default,
                read=_github_json,
            )
            projected = False
            if self.source.action == "merge-implementation-pr":
                from investment_strategy.scheduled_agent_validation_resource import (
                    _prove_clean_diverged_openspec_target,
                    openspec_review_needs_integration,
                )

                open_diverged = payload.get(
                    "state"
                ) == "open" and openspec_review_needs_integration(decision)
                settled = (
                    decision.disposition == "HISTORICAL_MERGED"
                    and payload.get("state") == "closed"
                    and payload.get("merged") is True
                )
                # Carrier discovery can find a closed PR without qualifying the
                # merge consequence. Only the effect path consumes the review
                # predecessor before accepting that occurrence as readback.
                if open_diverged or (settled and require_settled_review):
                    reviewed = current_reviewed_implementation_head(
                        self.repository,
                        self.token,
                        source=self.source,
                        change=observation.change,
                        current_revision=latest_default,
                        read=_github_json,
                    )
                    if reviewed is not None and reviewed.integration_tree is not None:
                        if reviewed.head_sha != decision.head_sha:
                            return False
                        if settled:
                            # Rebuild from the formal predecessor even after
                            # split Carrier or a lost response, not from the
                            # open PR proof kept in a previous process.
                            merged_sha = payload.get("merge_commit_sha")
                            if not _valid_sha(merged_sha) or (
                                reviewed.merged_sha is not None
                                and reviewed.merged_sha != merged_sha
                            ):
                                return False
                            commit = _github_json(
                                self.repository, self.token, f"git/commits/{merged_sha}"
                            )
                            if not exact_merge_commit_matches(
                                commit,
                                revision=merged_sha,
                                default=reviewed.default_revision,
                                head=reviewed.head_sha,
                                tree=reviewed.integration_tree,
                            ):
                                return False
                        else:
                            if (
                                reviewed.merged_sha is not None
                                or reviewed.default_revision != latest_default
                                or payload.get("draft") is not False
                            ):
                                return False
                            proof = self._merge_projections.get(number)
                            if proof is None or (
                                proof.head_sha,
                                proof.default_revision,
                                proof.integrated_tree,
                            ) != (reviewed.head_sha, latest_default, reviewed.integration_tree):
                                try:
                                    proof = _prove_clean_diverged_openspec_target(
                                        decision,
                                        repository=self.repository,
                                        token=self.token,
                                        default_branch=default_branch,
                                        expected_head=reviewed.head_sha,
                                        expected_default=latest_default,
                                        expected_pr_identity=carrier_pr_identity(payload),
                                    )
                                except (OSError, RuntimeError, ValueError):
                                    return False
                            if proof is None or proof.integrated_tree != reviewed.integration_tree:
                                return False
                            self._merge_projections[number] = proof
                            projected = True
                    elif decision.disposition == "RECONCILIATION_REQUIRED" or (
                        settled and reviewed is None
                    ):
                        return False
            return bool(
                (
                    decision.qualified
                    or projected
                    or (
                        self.source.action == "merge-implementation-pr"
                        and decision.disposition == "HISTORICAL_MERGED"
                        and payload.get("state") == "closed"
                        and payload.get("merged") is True
                    )
                    or (allow_reconciliation and decision.disposition == "RECONCILIATION_REQUIRED")
                )
                and decision.branch == head.get("ref")
                and decision.head_sha == head.get("sha")
                and base.get("ref") == default_branch
                and _repository_full_name(head.get("repo")) == self.repository
                and _repository_full_name(base.get("repo")) == self.repository
            )
        expected_branch = (
            _archive_branch(observation.change)
            if self.source.action == "merge-archive-pr"
            else _source_branch(observation.change)
        )
        return (
            payload.get("number") == number
            and _references_issue(payload.get("body"), self.source.issue_number)
            and expected_branch is not None
            and head.get("ref") == expected_branch
            and base.get("ref") == default_branch
            and _repository_full_name(head.get("repo")) == self.repository
            and _repository_full_name(base.get("repo")) == self.repository
        )

    def _implementation_ref_matches_source(
        self,
        ref: str,
        expected_sha: str,
        observation: GitHubIssueObservation,
        default_branch: str,
        *,
        require_merged: bool = False,
    ) -> bool:
        branch = ref.removeprefix("refs/heads/")
        if ref != f"refs/heads/{branch}" or not _valid_branch(branch):
            return False
        latest_default = self._default_branch_revision(default_branch)
        if latest_default is None:
            return False
        owner = self.repository.split("/", 1)[0]
        head = quote(f"{owner}:{branch}", safe="")
        base = quote(default_branch, safe="")
        try:
            candidates = _paged_github_list(
                self.repository,
                self.token,
                f"pulls?state=all&head={head}&base={base}",
            )
        except RuntimeError:
            return False
        matches = 0
        for item in candidates:
            number = item.get("number")
            if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
                continue
            decision = qualify_implementation_carrier(
                repository=self.repository,
                token=self.token,
                source=self.source,
                change=observation.change,
                pr_number=number,
                current_revision=latest_default,
                read=_github_json,
            )
            decision_matches = (
                decision.disposition == "HISTORICAL_MERGED"
                if require_merged
                else decision.qualified or decision.disposition == "HISTORICAL_MERGED"
            )
            if decision_matches and decision.branch == branch and decision.head_sha == expected_sha:
                matches += 1
        return matches == 1

    def _merge_commit_is_in_current_default(
        self,
        merge_commit_sha: str,
        default_revision: str,
    ) -> bool:
        comparison = _github_json(
            self.repository,
            self.token,
            f"compare/{merge_commit_sha}...{default_revision}",
        )
        base_commit = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
        return (
            isinstance(comparison, Mapping)
            and comparison.get("status") in {"ahead", "identical"}
            and comparison.get("behind_by") == 0
            and isinstance(base_commit, Mapping)
            and base_commit.get("sha") == merge_commit_sha
        )

    def _archive_ref_matches_merged_source(
        self,
        ref: str,
        expected_sha: str,
        observation: GitHubIssueObservation,
        default_branch: str,
    ) -> bool:
        if ref != _archive_ref(observation.change):
            return False
        latest_default = self._default_branch_revision(default_branch)
        if latest_default is None:
            return False
        owner = self.repository.split("/", 1)[0]
        branch = ref.removeprefix("refs/heads/")
        head = quote(f"{owner}:{branch}", safe="")
        base = quote(default_branch, safe="")
        try:
            candidates = _paged_github_list(
                self.repository,
                self.token,
                f"pulls?state=all&head={head}&base={base}",
            )
        except RuntimeError:
            return False
        matches = 0
        for item in candidates:
            number = item.get("number")
            if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
                continue
            pr = _github_json(self.repository, self.token, f"pulls/{number}")
            if not isinstance(pr, Mapping):
                continue
            merge_sha = pr.get("merge_commit_sha")
            if (
                not self._pull_request_matches_source(
                    pr,
                    number,
                    observation,
                    default_branch,
                )
                or not self._historical_merged_pr(pr, expected_sha)
                or not _valid_sha(merge_sha)
                or not self._merge_commit_is_in_current_default(
                    cast(str, merge_sha),
                    latest_default,
                )
            ):
                continue
            matches += 1
        return matches == 1

    def _merged_ref_delete_is_proven(
        self,
        ref: str,
        expected_sha: str,
        observation: GitHubIssueObservation,
        default_branch: str,
    ) -> bool:
        if self.source.action == "merge-implementation-pr":
            return self._implementation_ref_matches_source(
                ref,
                expected_sha,
                observation,
                default_branch,
                require_merged=True,
            )
        if self.source.action == "merge-archive-pr":
            return self._archive_ref_matches_merged_source(
                ref,
                expected_sha,
                observation,
                default_branch,
            )
        return False

    def _pull_request_matches_create(
        self,
        current: Mapping[str, object],
        number: int,
        request: Mapping[str, object],
    ) -> bool:
        default_branch = self._default_branch()
        head = current.get("head")
        base = current.get("base")
        if (
            default_branch is None
            or not isinstance(head, Mapping)
            or not isinstance(base, Mapping)
            or current.get("number") != number
            or current.get("state") != "open"
            or current.get("merged") is True
            or current.get("title") != request.get("title")
            or current.get("body", "") != request.get("body", "")
            or current.get("draft") != request.get("draft", False)
            or request.get("base") != default_branch
            or head.get("ref") != request.get("head")
            or base.get("ref") != request.get("base")
            or _repository_full_name(head.get("repo")) != self.repository
            or _repository_full_name(base.get("repo")) != self.repository
        ):
            return False
        expected_head_sha = request.get("expected_head_sha")
        if expected_head_sha is not None and head.get("sha") != expected_head_sha:
            return False
        return _valid_sha(self.current_revision) and base.get("sha") == self.current_revision

    def _source_pull_request(
        self,
        number: int,
        *,
        require_open: bool,
        allow_reconciliation: bool = False,
        require_settled_review: bool = False,
    ) -> Mapping[str, object] | None:
        observation = self._authorized_issue_observation()
        default_branch = self._default_branch()
        if observation is None or default_branch is None:
            return None
        payload = _github_json(self.repository, self.token, f"pulls/{number}")
        if not isinstance(payload, Mapping) or not self._pull_request_matches_source(
            payload,
            number,
            observation,
            default_branch,
            allow_reconciliation=allow_reconciliation,
            require_settled_review=require_settled_review,
        ):
            return None
        if require_open and (payload.get("state") != "open" or payload.get("merged") is True):
            return None
        return payload

    def _lead_retirement_target(
        self,
        number: int,
        expected_head_sha: str,
        *,
        require_open: bool,
    ) -> Mapping[str, object] | None:
        """Reuse the carrier owner for a Human-resolved exact-head PR retirement.

        A retirement is not a merge and need not be mergeable.  It must still
        be the unique recognized implementation carrier.  After an accepted
        closure, only its same immutable closed/unmerged postcondition counts.
        """

        if (
            (self.source.role, self.source.action) != ("lead", "resolve-question")
            or self.expected_result_kind != "ready"
            or not _valid_sha(expected_head_sha)
        ):
            return None
        observation = self._authorized_issue_observation()
        default_branch = self._default_branch()
        current_revision = self.current_revision
        if (
            observation is None
            or default_branch is None
            or not _valid_sha(current_revision)
            or self._default_branch_revision(default_branch) != current_revision
        ):
            return None
        pr = _github_json(self.repository, self.token, f"pulls/{number}")
        if not isinstance(pr, Mapping) or pr.get("number") != number:
            return None
        identity = _pr_identity_is_coherent(
            pr,
            repository=self.repository,
            issue_number=self.source.issue_number,
            default_branch=default_branch,
        )
        if identity is None or identity[1] != expected_head_sha or pr.get("draft") is not False:
            return None
        if not require_open:
            return (
                pr
                if pr.get("state") == "closed"
                and pr.get("merged") is False
                and pr.get("merged_at") is None
                and isinstance(pr.get("closed_at"), str)
                else None
            )
        if pr.get("state") != "open" or pr.get("merged") is not False:
            return None
        qualified = qualify_change_carrier(
            repository=self.repository,
            token=self.token,
            source=self.source,
            change=observation.change,
            pr_number=number,
            current_revision=cast(str, current_revision),
            read=_github_json,
            # Lead remains the authorized Action owner; this query only
            # classifies the PR as an implementation carrier for retirement.
            implementation_retirement=True,
        )
        return (
            pr
            if qualified.disposition in {"QUALIFIED", "RECONCILIATION_REQUIRED"}
            and (qualified.branch, qualified.head_sha) == identity
            else None
        )

    def _no_existing_source_pull_request(self, branch: str, base: str) -> bool:
        owner = self.repository.split("/", 1)[0]
        head = f"{owner}:{branch}"
        query = "pulls?state=all"
        query += f"&head={quote(head, safe='')}"
        query += f"&base={quote(base, safe='')}"
        query += "&per_page=100"
        payload = _github_json(self.repository, self.token, query)
        return isinstance(payload, list) and not payload

    def _existing_pull_request_for_create(
        self,
        payload: Mapping[str, object],
    ) -> Mapping[str, object] | None:
        branch = payload.get("head")
        base = payload.get("base")
        if not isinstance(branch, str) or not isinstance(base, str):
            raise RuntimeError("carrier PR discovery request is incomplete")
        owner = self.repository.split("/", 1)[0]
        head = f"{owner}:{branch}"
        query = "pulls?state=all"
        query += f"&head={quote(head, safe='')}"
        query += "&per_page=100"
        response = _github_json(self.repository, self.token, query)
        if not isinstance(response, list) or len(response) >= 100:
            raise RuntimeError("carrier PR discovery is incomplete")

        matches: list[Mapping[str, object]] = []
        for item in response:
            if not isinstance(item, Mapping):
                raise RuntimeError("carrier PR discovery is malformed")
            number = item.get("number")
            item_head = item.get("head")
            if (
                isinstance(number, bool)
                or not isinstance(number, int)
                or number <= 0
                or not isinstance(item_head, Mapping)
                or item_head.get("ref") != branch
                or _repository_full_name(item_head.get("repo")) != self.repository
                or not _valid_sha(item_head.get("sha"))
            ):
                raise RuntimeError("carrier PR discovery is malformed")
            if not self._pull_request_matches_create(item, number, payload):
                raise RuntimeError("carrier PR discovery found a competing or stale carrier")
            matches.append(item)
        if len(matches) > 1:
            raise RuntimeError("carrier PR target is ambiguous: duplicate matching PRs")
        return None if not matches else matches[0]

    def _existing_workflow_dispatch(
        self,
        payload: Mapping[str, object],
    ) -> Mapping[str, object] | None:
        workflow_id = cast(str, payload["workflow_id"])
        ref = cast(str, payload["ref"])
        inputs = cast(Mapping[str, object], payload["inputs"])
        revision = cast(str, inputs["revision"])
        request_key = cast(str, inputs["request_key"])
        query = (
            f"actions/workflows/{quote(workflow_id, safe='')}/runs"
            f"?event=workflow_dispatch&branch={quote(ref, safe='')}&per_page=100"
        )
        response = _github_json(self.repository, self.token, query)
        runs = response.get("workflow_runs") if isinstance(response, Mapping) else None
        if not isinstance(runs, list):
            return None
        expected_title = f"OpenSpec Archive {request_key}"
        for run in runs:
            if not isinstance(run, Mapping):
                continue
            run_id = run.get("id")
            if (
                isinstance(run_id, int)
                and not isinstance(run_id, bool)
                and run_id > 0
                and run.get("display_title") == expected_title
                and run.get("event") == "workflow_dispatch"
                and run.get("path") == _ARCHIVE_WORKFLOW_PATH
                and run.get("head_branch") == ref
                and _workflow_run_head_matches_request(
                    self.repository,
                    self.token,
                    run_head_sha=run.get("head_sha"),
                    request_revision=revision,
                    current_revision=self.current_revision,
                )
                and run.get("status") == "completed"
                and run.get("conclusion") == "success"
            ):
                return run
        return None

    def _wait_for_workflow_dispatch(self, payload: Mapping[str, object]) -> bool:
        for attempt in range(_WORKFLOW_DISPATCH_OBSERVATION_ATTEMPTS):
            if self._existing_workflow_dispatch(payload) is not None:
                return True
            if attempt + 1 < _WORKFLOW_DISPATCH_OBSERVATION_ATTEMPTS:
                time.sleep(_WORKFLOW_DISPATCH_OBSERVATION_DELAY_SECONDS)
        return False

    def _historical_merged_pr(
        self,
        payload: Mapping[str, object],
        expected_head_sha: str,
    ) -> bool:
        merged_at = payload.get("merged_at")
        return (
            payload.get("state") == "closed"
            and payload.get("merged") is True
            and _valid_sha(payload.get("merge_commit_sha"))
            and isinstance(merged_at, str)
            and bool(merged_at.strip())
            and _pull_request_head_sha(payload) == expected_head_sha
        )

    def _carrier_plan(
        self,
        *,
        operation: str,
        target: Mapping[str, object],
        expected: Mapping[str, object],
        requested: Mapping[str, object],
        expected_postcondition: Mapping[str, object],
    ) -> CarrierPlan:
        if not _valid_sha(self.current_revision):
            raise RuntimeError("carrier plan authorization revision is unavailable")
        return make_carrier_plan(
            repository=self.repository,
            issue_number=self.source.issue_number,
            change=self.authorized_change,
            action=self.source.action,
            authorization_revision=cast(str, self.current_revision),
            operation=operation,
            target=target,
            expected=expected,
            requested=requested,
            expected_postcondition=expected_postcondition,
        )

    def _carrier_plan_for_github_mutation(
        self,
        payload: Mapping[str, object],
    ) -> CarrierPlan:
        operation = cast(str, payload["operation"])
        number = payload.get("number")
        if operation == "pull-request-create":
            default_branch = self._default_branch()
            branch = payload.get("head")
            if default_branch is None or not isinstance(branch, str):
                raise RuntimeError("carrier create plan target is unavailable")
            head_ref = _github_json(
                self.repository,
                self.token,
                _ref_api_path(f"refs/heads/{branch}"),
                allow_not_found=True,
            )
            base_ref = _github_json(
                self.repository,
                self.token,
                _ref_api_path(f"refs/heads/{default_branch}"),
                allow_not_found=True,
            )
            head_object = head_ref.get("object") if isinstance(head_ref, Mapping) else None
            base_object = base_ref.get("object") if isinstance(base_ref, Mapping) else None
            head_sha = head_object.get("sha") if isinstance(head_object, Mapping) else None
            base_sha = base_object.get("sha") if isinstance(base_object, Mapping) else None
            if not _valid_sha(head_sha) or not _valid_sha(base_sha):
                raise RuntimeError("carrier create plan ref identity is unavailable")
            create_requested = {
                "title": payload.get("title"),
                "body": payload.get("body", ""),
                "head": branch,
                "base": default_branch,
                "draft": payload.get("draft", False),
                "head_sha": head_sha,
            }
            create_expected = {
                "head_ref": branch,
                "head_sha": head_sha,
                "base_ref": default_branch,
                "base_sha": base_sha,
                "existing_pr_count": 0,
            }
            return self._carrier_plan(
                operation=operation,
                target={"head_ref": branch, "base_ref": default_branch},
                expected=create_expected,
                requested=create_requested,
                expected_postcondition={
                    "state": "open",
                    "merged": False,
                    "title": payload.get("title"),
                    "body": payload.get("body", ""),
                    "draft": payload.get("draft", False),
                    "head_ref": branch,
                    "head_sha": head_sha,
                    "base_ref": default_branch,
                    "base_sha": base_sha,
                    "repository": self.repository,
                },
            )

        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            raise RuntimeError("carrier plan PR identity is invalid")
        retirement = operation == "pull-request-update" and payload.get("fields") == {
            "state": "closed"
        }
        current = (
            self._lead_retirement_target(
                number, cast(str, payload.get("expected_head_sha")), require_open=True
            )
            if retirement
            else self._source_pull_request(
                number,
                require_open=operation != "pull-request-merge",
                require_settled_review=operation == "pull-request-merge",
                allow_reconciliation=operation == "pull-request-update",
            )
        )
        if current is None:
            raise RuntimeError("carrier plan PR observation is unavailable")
        identity = carrier_pr_identity(current)
        requested: dict[str, object]
        expected_postcondition: dict[str, object]
        if operation == "pull-request-update":
            fields = payload.get("fields")
            if not isinstance(fields, Mapping):
                raise RuntimeError("carrier update plan fields are invalid")
            requested = {
                "fields": dict(fields),
                "expected_head_sha": payload.get("expected_head_sha"),
            }
            expected_postcondition = {
                "pr": number,
                "head_sha": payload.get("expected_head_sha"),
                "fields": dict(fields),
            }
        elif operation == "pull-request-ready":
            requested = {"expected_head_sha": payload.get("expected_head_sha"), "draft": False}
            expected_postcondition = {
                "pr": number,
                "state": "open",
                "merged": False,
                "draft": False,
                "head_sha": payload.get("expected_head_sha"),
            }
        elif operation == "pull-request-merge":
            requested = {
                "expected_head_sha": payload.get("expected_head_sha"),
                "merge_method": payload.get("merge_method", "merge"),
            }
            effective_message, presentation_complete = explicit_merge_presentation(
                cast(str | None, payload.get("commit_title"))
                if "commit_title" in payload
                else None,
                cast(str | None, payload.get("commit_message"))
                if "commit_message" in payload
                else None,
            )
            if not presentation_complete:
                raise RuntimeError("carrier merge presentation is invalid")
            if effective_message is not None:
                requested.update(
                    {
                        "commit_title": payload.get("commit_title"),
                        "commit_message": payload.get("commit_message"),
                    }
                )
            expected_postcondition = {
                "pr": number,
                "state": "closed",
                "merged": True,
                "head_sha": payload.get("expected_head_sha"),
            }
            if projection := self._merge_projections.get(number):
                expected_postcondition["merged_tree_sha"] = projection.integrated_tree
                expected_postcondition["merged_parents"] = [
                    projection.default_revision,
                    projection.head_sha,
                ]
            if effective_message is not None:
                expected_postcondition["merge_commit_message"] = effective_message
        else:
            raise RuntimeError(f"unsupported carrier plan operation: {operation}")
        return self._carrier_plan(
            operation=operation,
            target={"pull_request_number": number},
            expected={"pull_request": identity},
            requested=requested,
            expected_postcondition=expected_postcondition,
        )

    def carrier_plan_if_required(self, effect: StagedEffect) -> CarrierPlan | None:
        if effect.kind != GITHUB_MUTATION_KIND:
            return None
        payload = _effect_payload(effect)
        if payload is None:
            return None
        operation = payload.get("operation")
        if operation == "pull-request-merge" and (
            payload.get("readback_only") is True or self._settled_merge is not None
        ):
            return None
        if operation not in {
            "pull-request-create",
            "pull-request-update",
            "pull-request-ready",
            "pull-request-merge",
        }:
            return None
        if not self._guard_github_mutation(payload):
            return None
        if operation == "pull-request-create":
            return (
                None
                if self._existing_pull_request_for_create(payload) is not None
                else self._carrier_plan_for_github_mutation(payload)
            )
        number = payload.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            return None
        retirement = operation == "pull-request-update" and payload.get("fields") == {
            "state": "closed"
        }
        current = (
            self._lead_retirement_target(
                number, cast(str, payload.get("expected_head_sha")), require_open=False
            )
            if retirement
            else self._source_pull_request(
                number,
                require_open=operation != "pull-request-merge",
                require_settled_review=operation == "pull-request-merge",
                allow_reconciliation=operation == "pull-request-update",
            )
        )
        if current is None:
            if retirement:
                return self._carrier_plan_for_github_mutation(payload)
            return None
        if operation == "pull-request-update":
            fields = payload.get("fields")
            if (
                isinstance(fields, Mapping)
                and all(
                    (
                        (
                            key == "base"
                            and isinstance(current_base := current.get("base"), Mapping)
                            and current_base.get("ref") == value
                        )
                        or (key != "base" and current.get(key) == value)
                    )
                    for key, value in fields.items()
                )
                and _pull_request_head_sha(current) == payload.get("expected_head_sha")
            ):
                return None
        elif operation == "pull-request-ready":
            if current.get("draft") is False and _pull_request_head_sha(current) == payload.get(
                "expected_head_sha"
            ):
                return None
        elif operation == "pull-request-merge":
            if self._historical_merged_pr(current, cast(str, payload["expected_head_sha"])):
                return None
        return self._carrier_plan_for_github_mutation(payload)

    def _workflow_revision_is_authorized(self, revision: str) -> bool:
        if not _valid_sha(self.current_revision):
            return False
        current = cast(str, self.current_revision)
        if revision == current:
            return True
        return bool(
            self.accepted_intent
            and self.authorization_revision == revision
            and _valid_sha(self.authorization_revision)
            and _revision_is_ancestor(self.repository, self.token, revision, current)
        )

    def _guard_github_mutation(self, payload: Mapping[str, object]) -> bool:
        observation = self._authorized_issue_observation()
        if observation is None:
            return False
        operation = cast(str, payload["operation"])
        if operation == "application-materialize":
            request = find_materialization_payload(payload, self.source)
            if request is None:
                return False
            default_branch = self._default_branch()
            current_revision = self.current_revision
            if not (
                request.expected_change == self.authorized_change
                and default_branch is not None
                and current_revision is not None
                and _valid_sha(current_revision)
                and self._default_branch_revision(default_branch) == current_revision
            ):
                return False
            if self._physical_marker_save and self.accepted_intent:
                # The accepted marker's original effect is observed before
                # mutation guards. A missing postcondition is not a new grant.
                return False
            if self._fresh_marker_admission is not None and not self._marker_acceptance_observed:
                # Phase A already qualified source, scope, exact Quality and
                # the full Git projection. Before ACCEPT, only recheck its
                # live PR/ref identities; the same guard after ACCEPT
                # re-proves the mechanical target and compares it below.
                proof = self._fresh_marker_admission.materialization
                if proof.application_request != request or request.pr_number is None:
                    return False
                save = proof.native_implementation_save
                if save is None:
                    # The existing direct path repeats its complete live
                    # preimage proof before ACCEPT; no normalization is expected.
                    self._qualified_marker_proof = proof
                else:
                    pr = _github_json(self.repository, self.token, f"pulls/{request.pr_number}")
                    raw_ref = _github_json(
                        self.repository, self.token, _ref_api_path(f"refs/heads/{request.branch}")
                    )
                    referent = raw_ref.get("object") if isinstance(raw_ref, Mapping) else None
                    if (
                        save.bound_pr is None
                        or not isinstance(pr, Mapping)
                        or carrier_pr_identity(pr) != save.bound_pr
                        or not isinstance(referent, Mapping)
                        or referent.get("sha") != request.base_sha
                    ):
                        return False
                    self._qualified_marker_proof = proof
                    return True
            proof = prove_materialization(
                payload,
                self.source,
                repository=self.repository,
                token=self.token,
                current_revision=current_revision,
                default_branch=default_branch,
                accepted_authorization_revision=self.authorization_revision,
                allow_pending_continuation=self.allow_pending_continuation,
                accepted_intent=self.accepted_intent,
                physical_marker_save=self._physical_marker_save,
            )
            if proof.disposition in {"CONTRADICTORY", "UNKNOWN"}:
                # Unavailable source evidence is not an observed failed
                # precondition; it must not authorize a fresh continuation.
                classification = (
                    ApplicationRejectionKind.OBSERVATION_UNQUALIFIED
                    if proof.disposition == "UNKNOWN"
                    else ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED
                )
                self._last_rejection = ApplicationRejection(
                    classification,
                    expected=json.dumps(
                        {
                            "materialization_proof": ["COMPLETE", "INCOMPLETE"],
                            "accepted_intent": self.accepted_intent,
                        },
                        sort_keys=True,
                    ),
                    observed=json.dumps(
                        {"disposition": proof.disposition, "reason": proof.reason},
                        sort_keys=True,
                    ),
                )
                return False
            if self._physical_marker_save:
                if proof.disposition != "INCOMPLETE" or proof.application_request != request:
                    return False
                if self._qualified_marker_proof is not None:
                    # After our own ACCEPT, repeat the mechanical proof, not
                    # the ingress decision. A changed projection is not the
                    # normalization or scope accepted in this invocation.
                    return proof == self._qualified_marker_proof

                from investment_strategy.issue_comment_bridge import (
                    qualify_initial_marker_save,
                )

                if self.request_comment_id is None or not qualify_initial_marker_save(
                    self.repository,
                    self.token,
                    request=request,
                    source=self.source,
                    request_comment_id=self.request_comment_id,
                    current_revision=current_revision,
                    default_branch=default_branch,
                    read=_github_json,
                    marker_normalization=proof.marker_normalization,
                ):
                    return False
                self._qualified_marker_proof = proof
            return proof.disposition in {"COMPLETE", "INCOMPLETE"}
        if operation == "issue-label-add":
            return True
        if operation == "workflow-dispatch":
            default_branch = self._default_branch()
            inputs = cast(Mapping[str, object], payload["inputs"])
            issue = cast(str, inputs["issue"])
            revision = cast(str, inputs["revision"])
            request_key = cast(str, inputs["request_key"])
            return (
                default_branch is not None
                and payload.get("ref") == default_branch
                and self.current_revision is not None
                and _valid_sha(self.current_revision)
                and self._default_branch_revision(default_branch) == self.current_revision
                and inputs.get("change") == self.authorized_change
                and issue == str(self.source.issue_number)
                and self._workflow_revision_is_authorized(revision)
                and request_key == f"archive-{issue}-{revision}"
            )
        if operation == "issue-update":
            current_issue = self._current_issue()
            current_observation = self._authorized_issue_observation(current_issue)
            expected = payload.get("expected")
            fields = payload.get("fields")
            return (
                current_issue is not None
                and current_observation is not None
                and isinstance(expected, Mapping)
                and isinstance(fields, Mapping)
                and _shallow_matches(current_issue, expected)
                and ("body" not in fields or _body_change(fields["body"]) == self.authorized_change)
            )
        expected_ref = (
            _archive_ref(observation.change)
            if self.source.action == "merge-archive-pr"
            else _source_ref(observation.change)
        )
        if operation == "ref-delete":
            ref = payload.get("ref")
            expected_sha = payload.get("expected_sha")
            if not isinstance(ref, str) or not isinstance(expected_sha, str):
                return False
            default_branch = self._default_branch()
            if default_branch is None:
                return False
            if self.source.action == "merge-implementation-pr":
                if not self._implementation_ref_matches_source(
                    ref,
                    expected_sha,
                    observation,
                    default_branch,
                ):
                    return False
            elif self.source.action == "merge-archive-pr":
                if expected_ref is None or ref != expected_ref:
                    return False
            else:
                return False
            ref_state = _github_json(
                self.repository,
                self.token,
                _ref_api_path(ref),
                allow_not_found=True,
            )
            if ref_state is None:
                return self._merged_ref_delete_is_proven(
                    ref,
                    expected_sha,
                    observation,
                    default_branch,
                )
            if not isinstance(ref_state, Mapping):
                return False
            obj = ref_state.get("object")
            return isinstance(obj, Mapping) and obj.get("sha") == expected_sha
        if operation == "pull-request-create":
            default_branch = self._default_branch()
            source_branch = _source_branch(observation.change)
            archive_branch = _archive_branch(observation.change)
            requested_branch = payload.get("head")
            if (
                default_branch is None
                or not isinstance(requested_branch, str)
                or payload.get("base") != default_branch
                or not _references_issue(payload.get("body"), self.source.issue_number)
            ):
                return False
            if requested_branch == archive_branch:
                if self.source.action != "finalize-change":
                    return False
                expected_head_sha = payload.get("expected_head_sha")
                if not _valid_sha(expected_head_sha):
                    return False
                expected_branch = archive_branch
            elif requested_branch == source_branch:
                if "expected_head_sha" in payload:
                    return False
                expected_branch = source_branch
            elif (
                (self.source.role, self.source.action)
                in {("executor", "implement-change"), ("lead", "resolve-question")}
                and "expected_head_sha" not in payload
                and _valid_sha(self.current_revision)
                and qualify_supersession_branch(
                    repository=self.repository,
                    token=self.token,
                    issue_number=self.source.issue_number,
                    change=observation.change,
                    branch=requested_branch,
                    current_revision=cast(str, self.current_revision),
                    read=_github_json,
                )
            ):
                expected_branch = requested_branch
            else:
                return False
            if expected_branch is None:
                return False
            head_ref = _github_json(
                self.repository,
                self.token,
                _ref_api_path(f"refs/heads/{expected_branch}"),
                allow_not_found=True,
            )
            base_ref = _github_json(
                self.repository,
                self.token,
                _ref_api_path(f"refs/heads/{default_branch}"),
                allow_not_found=True,
            )
            if not isinstance(head_ref, Mapping) or not isinstance(base_ref, Mapping):
                return False
            head_object = head_ref.get("object")
            base_object = base_ref.get("object")
            if not isinstance(head_object, Mapping) or not isinstance(base_object, Mapping):
                return False
            if requested_branch == archive_branch and not archive_branch_matches_current_source(
                repository=self.repository,
                token=self.token,
                change=observation.change,
                source_sha=cast(str, self.current_revision),
                branch_sha=cast(str, head_object.get("sha")),
            ):
                return False
            if expected_branch not in {source_branch, archive_branch}:
                head_sha = head_object.get("sha")
                if not _valid_sha(head_sha) or not _valid_sha(self.current_revision):
                    return False
                comparison = _github_json(
                    self.repository,
                    self.token,
                    f"compare/{self.current_revision}...{head_sha}",
                )
                base_commit = (
                    comparison.get("base_commit") if isinstance(comparison, Mapping) else None
                )
                changed = comparison.get("files") if isinstance(comparison, Mapping) else None
                if (
                    not isinstance(comparison, Mapping)
                    or comparison.get("status") != "ahead"
                    or comparison.get("behind_by") != 0
                    or not isinstance(comparison.get("ahead_by"), int)
                    or cast(int, comparison["ahead_by"]) < 1
                    or not isinstance(base_commit, Mapping)
                    or base_commit.get("sha") != self.current_revision
                    or not isinstance(changed, list)
                    or not changed
                    or len(changed) >= 300
                    or comparison.get("too_large") is True
                    or any(
                        not isinstance(file, Mapping)
                        or not isinstance(file.get("filename"), str)
                        or not work_product_path_allowed(
                            self.source, observation.change, cast(str, file["filename"])
                        )
                        for file in changed
                    )
                ):
                    return False
            if requested_branch == archive_branch and not (
                head_object.get("sha") == payload.get("expected_head_sha")
                and _valid_sha(self.current_revision)
                and base_object.get("sha") == self.current_revision
            ):
                return False
            if self._existing_pull_request_for_create(payload) is not None:
                return True
            return self._no_existing_source_pull_request(expected_branch, default_branch)
        if operation == "pull-request-merge":
            number = cast(int, payload["number"])
            expected_head_sha = cast(str, payload["expected_head_sha"])
            pr_state = self._source_pull_request(
                number, require_open=False, require_settled_review=True
            )
            if pr_state is None or _pull_request_head_sha(pr_state) != expected_head_sha:
                return False
            if self._historical_merged_pr(pr_state, expected_head_sha):
                metadata = (
                    cast(str, pr_state["merge_commit_sha"]),
                    cast(str, pr_state["merged_at"]),
                )
                key = json.dumps(payload, sort_keys=True)
                previous = self._merge_metadata.get(key)
                if previous is not None and previous != metadata:
                    return False
                self._merge_metadata[key] = metadata
                return True
            return (
                payload.get("readback_only") is not True
                and self._settled_merge is None
                and pr_state.get("state") == "open"
                and pr_state.get("merged") is not True
            )
        if operation in {"pull-request-update", "pull-request-ready"}:
            number = cast(int, payload["number"])
            fields = payload.get("fields")
            if operation == "pull-request-update" and (
                isinstance(fields, Mapping) and "state" in fields
            ):
                if fields != {"state": "closed"}:
                    return False
                target_head = cast(str, payload.get("expected_head_sha"))
                return self._lead_retirement_target(
                    number, target_head, require_open=True
                ) is not None or (
                    self.accepted_intent
                    and self._lead_retirement_target(number, target_head, require_open=False)
                    is not None
                )
            pr_state = self._source_pull_request(
                number,
                require_open=True,
                allow_reconciliation=operation == "pull-request-update",
            )
            if pr_state is None or _pull_request_head_sha(pr_state) != payload.get(
                "expected_head_sha"
            ):
                return False
            if operation == "pull-request-update":
                fields = payload.get("fields")
                default_branch = self._default_branch()
                if not isinstance(fields, Mapping) or default_branch is None:
                    return False
                if "base" in fields and fields["base"] != default_branch:
                    return False
                if "body" in fields and not _references_issue(
                    fields["body"], self.source.issue_number
                ):
                    return False
            return True
        return False

    def _formal_comments(
        self, *, require_complete: bool = False
    ) -> tuple[Mapping[str, object], ...]:
        comments: list[Mapping[str, object]] = []
        page = 1
        while True:
            suffix = "" if page == 1 else f"&page={page}"
            payload = _github_json(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}/comments?per_page=100&sort=created"
                f"&direction=desc{suffix}",
            )
            if not isinstance(payload, list):
                return ()
            for item in payload:
                if isinstance(item, Mapping):
                    comments.append(cast(Mapping[str, object], item))
                elif require_complete:
                    return ()
            if len(payload) < 100:
                return tuple(comments)
            page += 1

    def _formal_lifecycle_events(
        self, *, require_complete: bool = False
    ) -> tuple[Mapping[str, object], ...]:
        """Read the durable Issue mutation history for ordering and ABA proof."""

        events: list[Mapping[str, object]] = []
        page = 1
        while True:
            payload = _github_json(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}/timeline?per_page=100&page={page}",
            )
            if not isinstance(payload, list):
                return ()
            for item in payload:
                if isinstance(item, Mapping):
                    events.append(cast(Mapping[str, object], item))
                elif require_complete:
                    return ()
            if len(payload) < 100:
                return tuple(events)
            page += 1

    def _formal_transition_is_qualified(
        self, effect: StagedEffect, *, terminal_postcondition: bool = False
    ) -> bool:
        if self.authorized_change == "unset":
            return not terminal_postcondition
        payload = _effect_payload(effect)
        current = self._current_issue()
        observation = None if current is None else normalize_github_issue(current)
        if (
            payload is None
            or observation is None
            or not observation.authoritative
            or observation.issue_number != self.source.issue_number
            or observation.state != ("closed" if terminal_postcondition else "open")
            or observation.change != self.authorized_change
            or self.current_revision is None
        ):
            return False
        expected_terminal = effect.kind == "terminal-transition"
        expected_routing: tuple[str, str] | None = None
        if not expected_terminal:
            target_action = payload.get("action")
            if not isinstance(target_action, str):
                return False
            try:
                target = ModelAction(target_action)
            except ValueError:
                return False
            expected_routing = (role_for(target).value, target.value)
        at_source_frontier = observation.routing == (self.source.role, self.source.action)
        at_accepted_successor_frontier = (
            self.accepted_intent
            and expected_routing is not None
            and observation.routing == expected_routing
            and expected_routing == self._accepted_successor_routing()
        )
        if terminal_postcondition:
            if not self.accepted_intent or not expected_terminal or observation.routing is not None:
                return False
        elif not at_source_frontier and not at_accepted_successor_frontier:
            return False
        formal_comments = self._formal_comments(require_complete=True)
        lifecycle_events = (
            self._formal_lifecycle_events(require_complete=True) if formal_comments else ()
        )
        qualification_input = build_qualification_input(
            repository=self.repository,
            issue_number=self.source.issue_number,
            change=self.authorized_change,
            state=observation.state,
            current_routing=observation.routing,
            comments=formal_comments,
            current_revision=self.current_revision,
            mode="current" if terminal_postcondition else "pending",
            expected_routing=expected_routing,
            expected_terminal=expected_terminal,
            source_routing=(self.source.role, self.source.action),
            expected_result_kind=self.expected_result_kind,
            expected_application_correlation=self._expected_formal_correlation(),
            lifecycle_events=lifecycle_events,
            allow_successor_frontier=at_accepted_successor_frontier,
        )
        current_revision = self.current_revision
        if current_revision is not None:
            # Current and pending continuations share the same historical-proof
            # boundary. A valid formal result or recovery may have been emitted
            # before main advanced; qualification must reconstruct its recorded
            # authorization revision before evaluating the derived postcondition.
            historical_revisions: list[str] = []
            for event in qualification_input.events:
                historical_revision = event.default_branch_revision
                if (
                    not event.valid
                    or event.issue_number != self.source.issue_number
                    or event.change != self.authorized_change
                    or historical_revision is None
                    or historical_revision == current_revision
                ):
                    continue
                historical_revisions.append(historical_revision)
            for recovery in qualification_input.recovery_events:
                historical_revision = recovery.default_branch_revision
                if (
                    not recovery.valid
                    or recovery.issue_number != self.source.issue_number
                    or recovery.change != self.authorized_change
                    or historical_revision is None
                    or historical_revision == current_revision
                ):
                    continue
                historical_revisions.append(historical_revision)
            ancestry: list[tuple[str, str]] = list(qualification_input.authorization_ancestry)
            for historical_revision in dict.fromkeys(historical_revisions):
                if (historical_revision, current_revision) in ancestry:
                    continue
                comparison = _github_json(
                    self.repository,
                    self.token,
                    f"compare/{historical_revision}...{current_revision}",
                )
                base_commit = (
                    comparison.get("base_commit") if isinstance(comparison, Mapping) else None
                )
                if (
                    isinstance(comparison, Mapping)
                    and comparison.get("status") == "ahead"
                    and isinstance(base_commit, Mapping)
                    and base_commit.get("sha") == historical_revision
                ):
                    ancestry.append((historical_revision, current_revision))
            if tuple(ancestry) != qualification_input.authorization_ancestry:
                qualification_input = replace(
                    qualification_input,
                    authorization_ancestry=tuple(ancestry),
                )
        qualified = qualify_current_formal_consequence(qualification_input)
        if not qualified.qualified and not terminal_postcondition:
            from investment_strategy.issue_comment_bridge import (
                observe_unrouted_openspec_review_for_qualification,
            )

            qualification_input = observe_unrouted_openspec_review_for_qualification(
                self.repository,
                self.token,
                qualification_input,
                comments=formal_comments,
                read=_github_json,
            )
            qualified = qualify_current_formal_consequence(qualification_input)
        from investment_strategy.issue_comment_bridge import bind_historical_archive_settlement

        qualification_input = bind_historical_archive_settlement(
            qualification_input,
            formal_comments,
            repository=self.repository,
            token=self.token,
            read=_github_json,
        )
        qualified = qualify_current_formal_consequence(qualification_input)
        if not terminal_postcondition:
            return qualified.qualified
        # A closed Issue is attributable to this accepted request only when
        # the exact formal result and terminal lifecycle are also qualified.
        formal = qualified.event
        return bool(
            qualified.qualified
            and isinstance(formal, FormalLifecycleEvent)
            and (formal.role, formal.action) == (self.source.role, self.source.action)
            and formal.result_kind == self.expected_result_kind
            and formal.application_correlation == self._expected_formal_correlation()
        )

    def guard(self, effect: StagedEffect) -> bool:
        self._last_rejection = None
        payload = _effect_payload(effect)
        post_merge_ref_delete = bool(
            effect.kind == GITHUB_MUTATION_KIND
            and payload is not None
            and payload.get("operation") == "ref-delete"
            and self.source.action in {"merge-implementation-pr", "merge-archive-pr"}
        )
        if (
            not supported_effect_guard(self.source, effect)
            or not self._source_still_current()
            or (not post_merge_ref_delete and not self._default_branch_still_current())
        ):
            self._last_rejection = ApplicationRejection(
                ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED,
                expected=json.dumps(
                    {
                        "source": {
                            "issue_number": self.source.issue_number,
                            "role": self.source.role,
                            "action": self.source.action,
                        },
                        "default_branch_revision": self.current_revision,
                    },
                    sort_keys=True,
                ),
                observed=effect.payload_json,
            )
            return False
        if effect.kind in {"routing-transition", "terminal-transition"}:
            if (
                self._historical_archive_settlement is not None
                and effect.kind == "routing-transition"
                and payload is not None
                and payload.get("action") == "review-archive"
                and effect.derived
            ):
                qualified = self._formal_consequence_ready()
            else:
                qualified = self._formal_transition_is_qualified(effect)
            if not qualified:
                self._last_rejection = ApplicationRejection(
                    ApplicationRejectionKind.OBSERVATION_UNQUALIFIED,
                    expected=json.dumps(
                        {
                            "application_correlation": self._expected_formal_correlation(),
                            "repository_owned_formal_postcondition": True,
                        },
                        sort_keys=True,
                    ),
                    observed=effect.payload_json,
                )
            return qualified
        if effect.kind == "issue-comment":
            if (
                self._historical_archive_settlement is not None
                and len(self._historical_archive_settlement.route_event_ids) != 2
            ):
                return False
            qualified = self._qualified_delivery_evidence is None or (
                self._delivery_carrier_matches() and self._delivery_gates_are_current()
            )
            if not qualified:
                self._last_rejection = ApplicationRejection(
                    ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED,
                    expected="fresh native implementation delivery gates",
                    observed=effect.payload_json,
                )
            return qualified
        guarded = payload is not None and self._guard_github_mutation(payload)
        if not guarded and self._last_rejection is None:
            self._last_rejection = ApplicationRejection(
                ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED,
                expected="fresh application-owned effect postcondition",
                observed=effect.payload_json,
            )
        return guarded

    def _apply_terminal_transition(
        self,
        effect: StagedEffect,
        payload: Mapping[str, object],
    ) -> None:
        if not _terminal_transition_structurally_valid(
            self.source,
            payload,
            derived=effect.derived,
        ):
            raise RuntimeError("terminal transition identity is invalid")
        current = self._current_issue()
        observation = self._authorized_issue_observation(current)
        labels = None if current is None else _transition_labels(current, None)
        if (
            observation is None
            or labels is None
            or observation.change != payload.get("expected_change")
        ):
            raise RuntimeError("terminal transition source is stale")
        _github_json(
            self.repository,
            self.token,
            f"issues/{self.source.issue_number}",
            method="PATCH",
            payload={"state": "closed", "labels": labels},
        )
        final = self._current_issue()
        final_observation = None if final is None else normalize_github_issue(final)
        if (
            final_observation is None
            or not final_observation.authoritative
            or final_observation.state != "closed"
            or final_observation.change != payload.get("expected_change")
            or final_observation.routing is not None
            or final_observation.routing_debt
        ):
            raise RuntimeError("terminal transition postcondition not observed")
        self._terminal_transitions.add(effect)

    def _apply_github_mutation(self, effect: StagedEffect, payload: Mapping[str, object]) -> None:
        operation = cast(str, payload["operation"])
        if operation == "application-materialize":
            default_branch = self._default_branch()
            if default_branch is None or self.current_revision is None:
                raise RuntimeError("application materialization default branch is unavailable")
            marker_proof = self._qualified_marker_proof
            if self._physical_marker_save and (
                self.accepted_intent
                or marker_proof is None
                or marker_proof.application_request
                != find_materialization_payload(payload, self.source)
            ):
                raise RuntimeError("physical marker save has no fresh Phase-A proof")
            marker_normalization = (
                None if marker_proof is None else marker_proof.marker_normalization
            )
            if self._physical_marker_save and not self._marker_acceptance_observed:
                raise RuntimeError("physical marker save lacks observed ACCEPT")
            target = apply_materialization(
                payload,
                self.source,
                repository=self.repository,
                token=self.token,
                current_revision=self.current_revision,
                default_branch=default_branch,
                accepted_authorization_revision=self.authorization_revision,
                promote_change=self.materialization_promote_change,
                validated_revision=self.validated_materialization_revision,
                allow_pending_continuation=self.allow_pending_continuation,
                accepted_intent=self.accepted_intent or self._marker_acceptance_observed,
                settled_reconciliation_base=self._settled_reconciliation_base,
                physical_development_save=self._physical_development_save,
                physical_marker_save=self._physical_marker_save,
                expected_marker_normalization=marker_normalization,
            )
            self._materialization_targets[effect] = target
            if self.materialization_promote_change:
                self.authorized_change = target.change
            return
        if operation == "issue-update":
            _github_json(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}",
                method="PATCH",
                payload=cast(Mapping[str, object], payload["fields"]),
            )
            return
        if operation == "issue-label-add":
            _github_json(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}/labels",
                method="POST",
                payload={"labels": [cast(str, payload["label"])]},
            )
            return
        if operation == "ref-delete":
            ref = cast(str, payload["ref"])
            expected_sha = cast(str, payload["expected_sha"])
            ref_state = _github_json(
                self.repository,
                self.token,
                _ref_api_path(ref),
                allow_not_found=True,
            )
            if ref_state is None:
                observation = self._authorized_issue_observation()
                default_branch = self._default_branch()
                if (
                    observation is None
                    or default_branch is None
                    or not self._merged_ref_delete_is_proven(
                        ref,
                        expected_sha,
                        observation,
                        default_branch,
                    )
                ):
                    raise RuntimeError("ref-delete absence is not proven as merged cleanup")
                return
            obj = ref_state.get("object") if isinstance(ref_state, Mapping) else None
            if not isinstance(obj, Mapping) or obj.get("sha") != expected_sha:
                raise RuntimeError("ref-delete target changed before mutation")
            _github_json(
                self.repository,
                self.token,
                _ref_mutation_path(ref),
                method="DELETE",
            )
            return
        if operation == "workflow-dispatch":
            if self._existing_workflow_dispatch(payload) is not None:
                return
            inputs = cast(Mapping[str, object], payload["inputs"])
            _github_json(
                self.repository,
                self.token,
                f"actions/workflows/{quote(cast(str, payload['workflow_id']), safe='')}/dispatches",
                method="POST",
                payload={
                    "ref": cast(str, payload["ref"]),
                    "inputs": {key: cast(str, value) for key, value in inputs.items()},
                },
            )
            self._wait_for_workflow_dispatch(payload)
            return
        if operation == "pull-request-create":
            existing = self._existing_pull_request_for_create(payload)
            if existing is not None:
                number = existing.get("number")
                if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
                    raise RuntimeError("existing pull request number is invalid")
                self._created_pr_numbers[effect] = number
                return
            raise CarrierRequired(self._carrier_plan_for_github_mutation(payload))
        if operation == "pull-request-update":
            fields = payload.get("fields")
            retirement = fields == {"state": "closed"}
            current = (
                self._lead_retirement_target(
                    cast(int, payload["number"]),
                    cast(str, payload.get("expected_head_sha")),
                    require_open=False,
                )
                if retirement
                else self._source_pull_request(
                    cast(int, payload["number"]),
                    require_open=True,
                    allow_reconciliation=True,
                )
            )
            if retirement and current is None:
                if (
                    self._lead_retirement_target(
                        cast(int, payload["number"]),
                        cast(str, payload.get("expected_head_sha")),
                        require_open=True,
                    )
                    is None
                ):
                    raise RuntimeError("pull request retirement source became stale")
                raise CarrierRequired(self._carrier_plan_for_github_mutation(payload))
            if current is None or not isinstance(fields, Mapping):
                raise RuntimeError("pull request update source became stale")
            if all(
                (
                    (
                        key == "base"
                        and isinstance(current_base := current.get("base"), Mapping)
                        and current_base.get("ref") == value
                    )
                    or (key != "base" and current.get(key) == value)
                )
                for key, value in fields.items()
            ) and _pull_request_head_sha(current) == payload.get("expected_head_sha"):
                return
            raise CarrierRequired(self._carrier_plan_for_github_mutation(payload))
        if operation == "pull-request-ready":
            number = cast(int, payload["number"])
            ready_current = self._source_pull_request(number, require_open=True)
            if ready_current is None:
                raise RuntimeError("pull request ready source became stale")
            if ready_current.get("draft") is False and _pull_request_head_sha(
                ready_current
            ) == payload.get("expected_head_sha"):
                return
            raise CarrierRequired(self._carrier_plan_for_github_mutation(payload))
        if operation == "pull-request-merge":
            number = cast(int, payload["number"])
            expected_head_sha = cast(str, payload["expected_head_sha"])
            current = self._source_pull_request(
                number, require_open=False, require_settled_review=True
            )
            if current is None or _pull_request_head_sha(current) != expected_head_sha:
                raise RuntimeError("pull request merge source became stale")
            if self._historical_merged_pr(current, expected_head_sha):
                key = json.dumps(payload, sort_keys=True)
                self._merge_metadata.setdefault(
                    key,
                    (cast(str, current["merge_commit_sha"]), cast(str, current["merged_at"])),
                )
                self._idempotent_merges.add(effect)
                return
            if payload.get("readback_only") is True or self._settled_merge is not None:
                raise RuntimeError("merged pull request readback is no longer observed")
            if current.get("state") != "open" or current.get("merged") is True:
                raise RuntimeError("pull request merge source is not open")
            raise CarrierRequired(self._carrier_plan_for_github_mutation(payload))
        raise RuntimeError(f"unsupported GitHub mutation operation: {operation}")

    def _application_bound_comment_body(self, body: str) -> str:
        correlation = self._expected_formal_correlation()
        if correlation is None:
            return body
        lines = body.splitlines()
        if not lines:
            return body
        marker = lines[0].strip()
        if marker.startswith("## "):
            marker = marker[3:].strip()
        if marker not in _FORMAL_RESULT_MARKERS | {_FORMAL_CHECKPOINT_MARKER}:
            return body

        correlation_indexes = [
            index for index, line in enumerate(lines) if line.startswith("Application-Correlation:")
        ]
        if len(correlation_indexes) > 1:
            raise RuntimeError("formal result has duplicate Application-Correlation fields")
        if correlation_indexes:
            lines[correlation_indexes[0]] = f"Application-Correlation: {correlation}"
        else:
            anchors = [
                index
                for index, line in enumerate(lines)
                if line.startswith(("Revision:", "Default-Branch-Revision:"))
            ]
            insert_at = max(anchors) + 1 if anchors else min(1, len(lines))
            lines.insert(insert_at, f"Application-Correlation: {correlation}")

        if marker in _FORMAL_RESULT_MARKERS:
            if self.expected_result_kind is None:
                raise RuntimeError("formal result has no application-owned result kind")
            try:
                action = ModelAction(self.source.action)
                result = TypedResult(ResultKind(self.expected_result_kind))
                successor = next_action(action, result)
            except ValueError as exc:
                raise RuntimeError("formal result transition is invalid") from exc
            successor_text = "terminal"
            if successor is not None:
                role_name = {
                    "lead": "Lead",
                    "reviewer": "Reviewer",
                    "executor": "Executor",
                }[role_for(successor).value]
                successor_text = f"{role_name} / {successor.value}"
            successor_indexes = [
                index
                for index, line in enumerate(lines)
                if line.startswith("Repository-derived successor:")
            ]
            if len(successor_indexes) > 1:
                raise RuntimeError("formal result has duplicate successor fields")
            if successor_indexes:
                lines[successor_indexes[0]] = f"Repository-derived successor: {successor_text}"
            else:
                correlation_index = next(
                    index
                    for index, line in enumerate(lines)
                    if line.startswith("Application-Correlation:")
                )
                lines.insert(
                    correlation_index + 1,
                    f"Repository-derived successor: {successor_text}",
                )

            if self._qualified_delivery_evidence is not None:
                evidence_hash = _sha256_text(
                    json.dumps(
                        self._qualified_delivery_evidence, sort_keys=True, separators=(",", ":")
                    )
                )
                lines = [line for line in lines if not line.startswith("Evidence:")]
                lines.append(f"Evidence: native-delivery:{evidence_hash}")

            # A materialization is an application effect, not merely an input
            # to the effect batch.  Once its exact target has been freshly
            # observed, the following canonical formal result must carry that
            # work-product postcondition.  This is especially important after
            # CarrierRequired: the immutable accepted intent still contains
            # the pre-carrier revision, while the resumed application must
            # record the exact carrier head it reconciled.
            targets = tuple(self._materialization_targets.values())
            if targets:
                if len(targets) != 1:
                    raise RuntimeError("formal result materialization target is ambiguous")
                revision_indexes = [
                    index for index, line in enumerate(lines) if line.startswith("Revision:")
                ]
                if len(revision_indexes) != 1:
                    raise RuntimeError("formal result revision is ambiguous")
                lines[revision_indexes[0]] = f"Revision: {targets[0].revision}"
        suffix = "\n" if body.endswith("\n") else ""
        return "\n".join(lines) + suffix

    def _existing_issue_comment(self, body: str) -> int | None:
        # Offset pagination is not a snapshot.  Compare two exhaustive
        # enumerations before treating absence/uniqueness as durable evidence.
        # The application write job is serialized with sibling applications;
        # without that boundary a successful read alone cannot authorize POST.
        def snapshot() -> tuple[tuple[tuple[int, str, bool], ...], int | None]:
            page = 1
            matching_id: int | None = None
            seen_ids: set[int] = set()
            observed: list[tuple[int, str, bool]] = []
            while True:
                page_suffix = "" if page == 1 else f"&page={page}"
                payload = _github_json(
                    self.repository,
                    self.token,
                    "issues/"
                    f"{self.source.issue_number}/comments?per_page=100&sort=created"
                    f"&direction=desc{page_suffix}",
                )
                if not isinstance(payload, list):
                    raise RuntimeError("issue-comment recovery listing is incomplete")
                for item in payload:
                    if not isinstance(item, Mapping):
                        raise RuntimeError("issue-comment recovery listing is malformed")
                    comment_id = _positive_comment_id(item.get("id"))
                    if comment_id is None:
                        raise RuntimeError("issue-comment recovery listing identity is invalid")
                    if comment_id in seen_ids:
                        raise RuntimeError("issue-comment recovery listing identity is duplicated")
                    seen_ids.add(comment_id)
                    comment_body = item.get("body")
                    if not isinstance(comment_body, str):
                        raise RuntimeError("issue-comment recovery listing body is invalid")
                    trusted = is_github_actions_comment(item)
                    observed.append((comment_id, comment_body, trusted))
                    if comment_body != body or not trusted:
                        continue
                    if matching_id is not None:
                        raise RuntimeError("issue-comment recovery evidence is duplicated")
                    matching_id = comment_id
                if len(payload) < 100:
                    return tuple(observed), matching_id
                page += 1

        first, match = snapshot()
        second, second_match = snapshot()
        if first != second or match != second_match:
            raise RuntimeError("issue-comment recovery listing changed during read")
        return match

    def _persist_application_evidence_comment(
        self,
        *,
        body: str,
        marker: str,
        fresh_decision_request_id: int | None = None,
    ) -> bool:
        """Reuse the same native comment owner as activation/recovery evidence."""
        try:
            persist_native_application_evidence_comment(
                repository=self.repository,
                token=self.token,
                issue_number=self.source.issue_number,
                body=body,
                errors=(
                    f"{marker} evidence is duplicated",
                    f"{marker} evidence postcondition was not observed",
                    f"{marker} evidence postcondition was not observed",
                    f"{marker} evidence fresh postcondition was not observed",
                ),
                read=_github_json,
                list_comments=_paged_github_list,
                fresh_decision_request_id=fresh_decision_request_id,
            )
        except _ApplicationDecisionAlreadyObserved:
            return False
        return True

    def persist_application_decision(
        self,
        decision: ActionApplicationDecision,
        *,
        disposition: str,
        reason: str,
        request_body: str,
        authorization_revision: str,
        raw_worker_result: str,
    ) -> bool:
        """Persist and fresh-verify the application acceptance linearization point."""

        if self.request_comment_id is None:
            return False
        stored_worker_result = semantic_intent_payload(raw_worker_result)
        decoded = json.loads(stored_worker_result)
        if isinstance(decoded, dict) and (
            self._qualified_delivery_evidence is not None
            or "_native_implementation_delivery" in decoded
        ):
            decoded.pop("_native_implementation_delivery", None)
            if disposition == "ACCEPTED" and self._qualified_delivery_evidence is not None:
                decoded["_native_implementation_delivery"] = self._qualified_delivery_evidence
            stored_worker_result = json.dumps(decoded, sort_keys=True, separators=(",", ":"))
        if isinstance(decoded, dict) and self._fresh_marker_admission is not None:
            # Preserve the existing immutable ACCEPT envelope, but source its
            # receipt only from this invocation's bound native witness. The
            # correction cannot carry an unrelated predecessor attribution.
            decoded.pop("_native_development_dispatch", None)
            decoded.pop("_native_development_predecessor", None)
            if disposition == "ACCEPTED":
                if self._qualified_marker_proof != self._fresh_marker_admission.materialization:
                    return False
                decoded["_native_development_dispatch"] = asdict(
                    self._fresh_marker_admission.dispatch
                )
                if self._fresh_marker_admission.predecessor is not None:
                    decoded["_native_development_predecessor"] = (
                        self._fresh_marker_admission.predecessor
                    )
            stored_worker_result = json.dumps(decoded, sort_keys=True, separators=(",", ":"))
        body = render_application_decision_body(
            request_comment_id=self.request_comment_id,
            request_body=request_body,
            authorization_revision=authorization_revision,
            decision=decision,
            disposition=disposition,
            raw_worker_result=stored_worker_result,
            reason=reason,
        )
        comments = _paged_github_list(
            self.repository,
            self.token,
            f"issues/{self.source.issue_number}/comments?sort=created&direction=asc",
        )
        existing_decisions = [
            record
            for item in comments
            if is_github_actions_comment(item)
            for record in (parse_application_decision(item.get("body")),)
            if record is not None and record.request_comment_id == self.request_comment_id
        ]
        if len(existing_decisions) > 1:
            raise RuntimeError("application decision identity is ambiguous")
        if existing_decisions:
            existing = existing_decisions[0]
            expected_source = decision.source
            expected_result_kind = decision.result.result.kind.value
            if (
                existing.disposition != disposition
                or existing.authorization_revision != authorization_revision
                or existing.issue_number != expected_source.issue_number
                or existing.role != role_for(expected_source.action).value
                or existing.action != expected_source.action.value
                or existing.change != expected_source.change
                or existing.result_kind != expected_result_kind
                or existing.worker_result_sha256
                not in {_sha256_text(raw_worker_result), _sha256_text(stored_worker_result)}
            ):
                raise RuntimeError("application decision identity changed")

            # The accepted decision is the durable linearization point.  The
            # ingress comment is only transport and may be reconstructed from
            # the immutable accepted intent after a carrier interruption (or
            # may have been edited after ACCEPT).  Its original body hash is
            # retained as evidence in the decision record, but it must not be
            # replayed as an authority check or the accepted intent becomes
            # unable to resume once the original transport envelope is gone.
            # A competing or earlier ACCEPT is not proof that this
            # invocation owns the physical marker's still-missing write.
            return self._qualified_marker_proof is None
        observed = self._persist_application_evidence_comment(
            body=body,
            marker=APPLICATION_DECISION_MARKER,
            fresh_decision_request_id=(
                self.request_comment_id if self._qualified_marker_proof is not None else None
            ),
        )
        if observed and disposition == "ACCEPTED" and self._qualified_marker_proof is not None:
            self._marker_acceptance_observed = True
        return observed

    def apply(self, effect: StagedEffect) -> None:
        payload = _effect_payload(effect)
        if payload is None:
            raise RuntimeError("validated effect payload became unavailable")

        if effect.kind == "issue-comment":
            body = cast(str, payload["body"])
            marker = body.splitlines()[0].removeprefix("## ").strip() if body else ""
            if marker in _FORMAL_RESULT_MARKERS and not self._formal_consequence_ready():
                raise RuntimeError("formal result consequence is not successor-ready")
            body = self._application_bound_comment_body(body)
            existing = self._existing_issue_comment(body)
            if existing is not None:
                self._comment_ids[effect] = existing
                return
            response = _github_json(
                self.repository,
                self.token,
                f"issues/{self.source.issue_number}/comments",
                method="POST",
                payload={"body": body},
            )
            if not isinstance(response, Mapping) or not isinstance(response.get("id"), int):
                raise RuntimeError("GitHub comment mutation returned no comment id")
            self._comment_ids[effect] = cast(int, response["id"])
            return

        if effect.kind == "routing-transition":
            if not self._formal_consequence_ready():
                raise RuntimeError("formal consequence is not successor-ready")
            if not _routing_transition_structurally_valid(
                self.source,
                payload,
                derived=effect.derived,
            ):
                raise RuntimeError("routing transition identity is invalid")
            target_action = cast(str, payload["action"])
            current = self._current_issue()
            observation = self._authorized_issue_observation(current)
            labels = None if current is None else _transition_labels(current, target_action)
            if observation is None or labels is None:
                raise RuntimeError("routing transition source is stale")
            try:
                target_role = role_for(ModelAction(target_action)).value
            except ValueError as exc:
                raise RuntimeError("routing transition target is invalid") from exc
            if observation.routing != (target_role, target_action):
                _github_json(
                    self.repository,
                    self.token,
                    f"issues/{self.source.issue_number}",
                    method="PATCH",
                    payload={"labels": labels},
                )
            self._routing_targets[effect] = target_action
            return

        if effect.kind == "terminal-transition":
            self._apply_terminal_transition(effect, payload)
            return

        if effect.kind == GITHUB_MUTATION_KIND:
            self._apply_github_mutation(effect, payload)
            return

        raise RuntimeError(f"unsupported effect kind: {effect.kind}")

    def observe_materialization_proof(self, payload: Mapping[str, object]) -> MaterializationProof:
        """Observe materialization through the same proof used by ordinary Effects."""
        default_branch = self._default_branch()
        if default_branch is None or self.current_revision is None:
            return MaterializationProof("UNKNOWN", reason="current default branch unavailable")
        return prove_materialization(
            payload,
            self.source,
            repository=self.repository,
            token=self.token,
            current_revision=self.current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=self.authorization_revision,
            allow_pending_continuation=self.allow_pending_continuation,
            accepted_intent=self.accepted_intent,
            allow_inactive_readback=self.accepted_intent,
            physical_marker_save=self._physical_marker_save,
        )

    def _observe_github_mutation(
        self,
        effect: StagedEffect,
        payload: Mapping[str, object],
    ) -> bool:
        operation = cast(str, payload["operation"])
        if operation == "application-materialize":
            proof = self.observe_materialization_proof(payload)
            return proof.disposition == "COMPLETE" or (
                self.accepted_intent
                and self.allow_pending_continuation
                and self.expected_result_kind is not None
                and consequence_spec_for(
                    self.source.action, self.expected_result_kind
                ).evidence_target
                is EvidenceTarget.DEFAULT_BRANCH
                and proof.historical_witness is not None
            )
        if operation == "issue-update":
            current = self._current_issue()
            fields = payload.get("fields")
            return (
                current is not None
                and isinstance(fields, Mapping)
                and _shallow_matches(current, fields)
            )
        if operation == "issue-label-add":
            current = self._current_issue()
            if current is None:
                return False
            labels = current.get("labels")
            if not isinstance(labels, list):
                return False
            names = {
                item.get("name")
                for item in labels
                if isinstance(item, Mapping) and isinstance(item.get("name"), str)
            }
            return payload.get("label") in names
        if operation == "ref-delete":
            return (
                _github_json(
                    self.repository,
                    self.token,
                    _ref_api_path(cast(str, payload["ref"])),
                    allow_not_found=True,
                )
                is None
            )
        if operation == "workflow-dispatch":
            return self._existing_workflow_dispatch(payload) is not None
        if operation == "pull-request-create":
            number = self._created_pr_numbers.get(effect)
            if number is None:
                existing = self._existing_pull_request_for_create(payload)
                if existing is None:
                    return False
                candidate_number = existing.get("number")
                if (
                    not isinstance(candidate_number, int)
                    or isinstance(candidate_number, bool)
                    or candidate_number <= 0
                ):
                    return False
                number = candidate_number
            current_pr = _github_json(self.repository, self.token, f"pulls/{number}")
            return isinstance(current_pr, Mapping) and self._pull_request_matches_create(
                current_pr, number, payload
            )
        if operation == "pull-request-update":
            fields = payload.get("fields")
            current = (
                self._lead_retirement_target(
                    cast(int, payload["number"]),
                    cast(str, payload.get("expected_head_sha")),
                    require_open=False,
                )
                if fields == {"state": "closed"}
                else self._source_pull_request(
                    cast(int, payload["number"]),
                    require_open=True,
                    allow_reconciliation=True,
                )
            )
            if current is None or not isinstance(fields, Mapping):
                return False
            for key, value in fields.items():
                if key == "base":
                    base = current.get("base")
                    if not isinstance(base, Mapping) or base.get("ref") != value:
                        return False
                elif current.get(key) != value:
                    return False
            return _pull_request_head_sha(current) == payload.get("expected_head_sha")
        if operation == "pull-request-ready":
            current = self._source_pull_request(cast(int, payload["number"]), require_open=True)
            return (
                current is not None
                and current.get("draft") is False
                and _pull_request_head_sha(current) == payload.get("expected_head_sha")
            )
        if operation == "pull-request-merge":
            current = self._source_pull_request(
                cast(int, payload["number"]), require_open=False, require_settled_review=True
            )
            if current is None or not self._historical_merged_pr(
                current,
                cast(str, payload["expected_head_sha"]),
            ):
                return False
            metadata = (
                cast(str, current["merge_commit_sha"]),
                cast(str, current["merged_at"]),
            )
            expected_metadata = self._merge_metadata.get(json.dumps(payload, sort_keys=True))
            if expected_metadata is not None and expected_metadata != metadata:
                return False
            expected_message, presentation_complete = explicit_merge_presentation(
                cast(str | None, payload.get("commit_title"))
                if "commit_title" in payload
                else None,
                cast(str | None, payload.get("commit_message"))
                if "commit_message" in payload
                else None,
            )
            if not presentation_complete:
                return False
            if expected_message is None:
                return True
            merge_commit = _github_json(
                self.repository,
                self.token,
                f"git/commits/{cast(str, current['merge_commit_sha'])}",
            )
            return (
                isinstance(merge_commit, Mapping)
                and merge_commit.get("message") == expected_message
            )
        return False

    def observe_issue_comment_source_ref(self, effect: StagedEffect) -> str | None:
        """Return the native object ref only after full postcondition qualification."""
        if effect.kind != "issue-comment":
            return None
        payload = _effect_payload(effect)
        if payload is None:
            return None
        bound_body = self._application_bound_comment_body(cast(str, payload["body"]))
        comment_id = self._comment_ids.get(effect)
        if comment_id is None:
            # A later invocation has no process-local write receipt.
            comment_id = self._existing_issue_comment(bound_body)
        if comment_id is None:
            return None
        response = _github_json(
            self.repository,
            self.token,
            f"issues/comments/{comment_id}",
        )
        if (
            isinstance(response, Mapping)
            and response.get("body") == bound_body
            and response.get("id") == comment_id
            and is_github_actions_comment(response)
        ):
            return f"issues/comments/{comment_id}"
        return None

    def observe_accepted_correction(
        self, effect: StagedEffect
    ) -> tuple[int, MaterializationProof] | None:
        """Observe a separate current obligation witness, never original execution."""
        if not self.accepted_intent or self._accepted_correction_observer is None:
            return None
        payload = _effect_payload(effect)
        if (
            effect.kind != GITHUB_MUTATION_KIND
            or payload is None
            or payload.get("operation") != "application-materialize"
        ):
            return None
        qualified = self._accepted_correction_observer(effect)
        if qualified is None:
            return None
        human_id, proof = qualified
        if (
            type(human_id) is not int
            or human_id <= 0
            or proof.disposition != "COMPLETE"
            or proof.witness is None
        ):
            return None
        return qualified

    def observe_postcondition(self, effect: StagedEffect) -> bool:
        if effect.kind == "issue-comment":
            return self.observe_issue_comment_source_ref(effect) is not None

        if effect.kind == "routing-transition":
            # A successor route can be committed just before interruption.
            # Fresh-process reconciliation does not have the old invocation's
            # _routing_targets receipt; use only the application-derived,
            # structurally valid target and a qualified formal consequence.
            payload = _effect_payload(effect)
            target_action = self._routing_targets.get(effect)
            if (
                target_action is None
                and self.accepted_intent
                and payload is not None
                and _routing_transition_structurally_valid(
                    self.source, payload, derived=effect.derived
                )
            ):
                target_action = cast(str, payload["action"])
            current = self._current_issue()
            observation = None if current is None else normalize_github_issue(current)
            try:
                target_role = (
                    None if target_action is None else role_for(ModelAction(target_action)).value
                )
            except ValueError:
                target_role = None
            return bool(
                target_action is not None
                and target_role is not None
                and self._formal_consequence_ready()
                and observation is not None
                and observation.authoritative
                and observation.state == "open"
                and not observation.routing_debt
                and observation.routing == (target_role, target_action)
            )

        if effect.kind == "terminal-transition":
            payload = _effect_payload(effect)
            current = self._current_issue()
            observation = None if current is None else normalize_github_issue(current)
            return bool(
                (
                    effect in self._terminal_transitions
                    or (
                        self.accepted_intent
                        and self._formal_transition_is_qualified(
                            effect, terminal_postcondition=True
                        )
                    )
                )
                and payload is not None
                and observation is not None
                and observation.authoritative
                and observation.state == "closed"
                and observation.change == payload.get("expected_change")
                and observation.routing is None
                and not observation.routing_debt
            )

        if effect.kind == GITHUB_MUTATION_KIND:
            payload = _effect_payload(effect)
            if payload is None:
                return False
            if self._observe_github_mutation(effect, payload):
                return True
            # The original write remains historically UNKNOWN. A distinct,
            # freshly proven correction can satisfy only this logical
            # obligation and suppress replay in an accepted continuation.
            return self.observe_accepted_correction(effect) is not None

        return False


def merged_pr_readiness_complete(
    *,
    repository: str,
    token: str,
    issue_number: int,
    action: str,
    change: str,
    current_revision: str,
) -> bool:
    """Prove one exact merged carrier and its current-main consequence."""

    if (
        not _valid_sha(current_revision)
        or not isinstance(change, str)
        or change in {"", "unset"}
        or not isinstance(issue_number, int)
        or isinstance(issue_number, bool)
        or issue_number <= 0
    ):
        return False
    merge_action = "merge-archive-pr" if action == "finalize-archive" else action
    if merge_action not in {"merge-implementation-pr", "merge-archive-pr"}:
        return False
    branch = (
        _archive_branch(change) if merge_action == "merge-archive-pr" else _source_branch(change)
    )
    if branch is None:
        return False
    repository_payload = _github_json(repository, token, "")
    default_branch = (
        repository_payload.get("default_branch")
        if isinstance(repository_payload, Mapping)
        else None
    )
    if not _valid_branch(default_branch):
        return False
    reviewed = None
    if merge_action == "merge-implementation-pr":
        reviewed = current_reviewed_implementation_head(
            repository,
            token,
            source=WorkerRequest(issue_number, "executor", "merge-implementation-pr"),
            change=change,
            current_revision=current_revision,
            read=_github_json,
        )
        if reviewed is None:
            return False
        candidates = tuple(
            item
            for item in _paged_github_list(
                repository,
                token,
                "pulls?state=all&base=" + quote(cast(str, default_branch), safe=""),
            )
            if isinstance(item.get("head"), Mapping)
            and cast(Mapping[str, object], item["head"]).get("sha") == reviewed.head_sha
        )
    else:
        owner = repository.split("/", 1)[0] if "/" in repository else ""
        raw_candidates = _github_json(
            repository,
            token,
            "pulls?state=all&head="
            + quote(f"{owner}:{branch}", safe="")
            + "&base="
            + quote(cast(str, default_branch), safe="")
            + "&per_page=100",
        )
        candidates = tuple(raw_candidates) if isinstance(raw_candidates, list) else ()
    if len(candidates) != 1:
        return False
    summary = candidates[0]
    number = summary.get("number") if isinstance(summary, Mapping) else None
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        return False
    pull_request = _github_json(repository, token, f"pulls/{number}")
    if not isinstance(pull_request, Mapping):
        return False
    if (
        reviewed is not None
        and reviewed.merged_sha is not None
        and pull_request.get("merge_commit_sha") != reviewed.merged_sha
    ):
        return False
    head = pull_request.get("head")
    base = pull_request.get("base")
    head_repo = head.get("repo") if isinstance(head, Mapping) else None
    base_repo = base.get("repo") if isinstance(base, Mapping) else None
    if (
        pull_request.get("number") != number
        or not isinstance(head, Mapping)
        or not isinstance(base, Mapping)
        or (merge_action == "merge-archive-pr" and head.get("ref") != branch)
        or base.get("ref") != default_branch
        or not isinstance(head_repo, Mapping)
        or not isinstance(base_repo, Mapping)
        or head_repo.get("full_name") != repository
        or base_repo.get("full_name") != repository
        or pull_request.get("state") != "closed"
        or pull_request.get("merged") is not True
        or not isinstance(pull_request.get("merged_at"), str)
        or not cast(str, pull_request["merged_at"]).strip()
        or not _valid_sha(pull_request.get("merge_commit_sha"))
        or not _valid_sha(head.get("sha"))
    ):
        return False
    if merge_action == "merge-archive-pr":
        if (
            pull_request.get("title") != f"Archive OpenSpec change {change}"
            or not _references_issue(pull_request.get("body"), issue_number)
            or re.search(
                rf"(?mi)^\s*(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\s+#{issue_number}\s*$",
                cast(str, pull_request.get("body", "")),
            )
            is not None
        ):
            return False
    else:
        decision = qualify_implementation_carrier(
            repository=repository,
            token=token,
            source=WorkerRequest(issue_number, "executor", "merge-implementation-pr"),
            change=change,
            pr_number=number,
            current_revision=current_revision,
            read=_github_json,
        )
        if decision.disposition != "HISTORICAL_MERGED":
            return False
    comparison = _github_json(
        repository,
        token,
        f"compare/{cast(str, pull_request['merge_commit_sha'])}...{current_revision}",
    )
    base_commit = comparison.get("base_commit") if isinstance(comparison, Mapping) else None
    if not (
        isinstance(comparison, Mapping)
        and comparison.get("status") in {"ahead", "identical"}
        and comparison.get("behind_by") == 0
        and isinstance(base_commit, Mapping)
        and base_commit.get("sha") == pull_request.get("merge_commit_sha")
    ):
        return False
    if action != "finalize-archive":
        return True

    # An observed merge is permanent evidence even when reverted. Completion
    # consumes the still-present archive, not only that historical occurrence.
    def tree_at(commit: object) -> object:
        tree = commit.get("tree") if isinstance(commit, Mapping) else None
        tree_sha = tree.get("sha") if isinstance(tree, Mapping) else None
        if not _valid_sha(tree_sha):
            return None
        return _github_json(repository, token, f"git/trees/{tree_sha}?recursive=1")

    merged_revision = cast(str, pull_request["merge_commit_sha"])
    try:
        merge_commit = _github_json(repository, token, f"git/commits/{merged_revision}")
        merged_tree = tree_at(merge_commit)
        current_tree = (
            merged_tree
            if current_revision == merged_revision
            else tree_at(_github_json(repository, token, f"git/commits/{current_revision}"))
        )
        affected = archive_canonical_changes_after_merge(merged_tree, current_tree, change)
        if affected is None:
            return False
        if not affected:
            return True
        parents = merge_commit.get("parents") if isinstance(merge_commit, Mapping) else None
        if not isinstance(parents, list) or not parents or not isinstance(parents[0], Mapping):
            return False
        parent = parents[0].get("sha")
        if not _valid_sha(parent):
            return False
        parent_tree = archive_tree_blobs(
            tree_at(_github_json(repository, token, f"git/commits/{parent}"))
        )
        if parent_tree is None:
            return False

        def text_at(blob: str | None) -> str | None:
            return None if blob is None else _blob_text(repository, token, blob)

        return all(
            archive_owned_requirements_still_present(
                text_at(parent_tree.get(path)), text_at(archived), text_at(live)
            )
            for path, (archived, live) in affected.items()
        )
    except (OSError, RuntimeError, ValueError):
        return False


def _fresh_materialization_target(
    payload: Mapping[str, object],
    *,
    adapter: GitHubEffectAdapter,
    source: WorkerRequest,
    current_revision: str,
    allow_pending_continuation: bool,
    accepted_successor_routing: tuple[str, str] | None = None,
    committed_formal_result: bool = False,
) -> ValidationResourceTarget | None:
    """Reconstruct one exact current materialization target from GitHub truth."""

    request = find_materialization_payload(payload, source)
    default_branch = adapter._default_branch()
    if request is None or default_branch is None:
        return None
    try:
        target = observe_materialization_target(
            payload,
            source,
            repository=adapter.repository,
            token=adapter.token,
            current_revision=current_revision,
            default_branch=default_branch,
            accepted_authorization_revision=adapter.authorization_revision,
            allow_pending_continuation=allow_pending_continuation,
            accepted_successor_routing=accepted_successor_routing,
            accepted_intent=adapter.accepted_intent,
            committed_formal_result=(
                committed_formal_result and accepted_successor_routing is not None
            ),
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        target.repository != adapter.repository
        or target.change != request.change
        or target.correlation != f"effect-request-{source.issue_number}"
    ):
        return None
    return target


def _bound_checkpoint_postcondition(
    effect: StagedEffect,
    *,
    adapter: GitHubEffectAdapter,
    materialized_revision: str | None,
) -> bool:
    """Require the proven-head checkpoint without accepting stale/duplicate proof.

    An immutable accepted intent carries the pre-carrier revision. Application
    legally binds its deferred checkpoint to the independently proven carrier
    head; the completion reader must observe that same durable effect without
    rewriting or reposting the accepted comment. A predecessor-only checkpoint
    cannot prove the new target after a carrier update.
    """
    original_complete = adapter.observe_postcondition(effect)
    if materialized_revision is None:
        return original_complete
    if not _valid_sha(materialized_revision):
        return False
    payload = _effect_payload(effect)
    if payload is None:
        return False
    body = payload.get("body")
    if not isinstance(body, str):
        return False
    lines = body.splitlines()
    indexes = [index for index, line in enumerate(lines) if line.startswith("Revision: ")]
    if len(indexes) != 1:
        return False
    if lines[indexes[0]] == f"Revision: {materialized_revision}":
        return original_complete
    lines[indexes[0]] = f"Revision: {materialized_revision}"
    rebound_payload = dict(payload)
    rebound_payload["body"] = "\n".join(lines) + ("\n" if body.endswith("\n") else "")
    rebound = StagedEffect(
        effect.kind,
        json.dumps(rebound_payload, sort_keys=True),
        derived=effect.derived,
    )
    rebound_complete = adapter.observe_postcondition(rebound)
    return rebound_complete and not original_complete


def consequence_postconditions_complete(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str,
    authorized_change: str | None = None,
    request_comment_id: int | None = None,
    allow_pending_continuation: bool = False,
    accepted_authorization_revision: str | None = None,
    allow_accepted_successor: bool = False,
    accepted_intent: bool = False,
    observed_application_correlation: str | None = None,
    formal_result_observed: bool = False,
    accepted_correction_observer: (
        Callable[[StagedEffect], tuple[int, MaterializationProof] | None] | None
    ) = None,
) -> bool:
    """Prove the affirmative consequence contract from fresh repository state.

    The accepted worker envelope is only the immutable semantic input. A
    caller may set ``formal_result_observed`` only after qualifying the exact
    durable result and correlation. That post-commit observation still proves
    the current consequence, but does not replay a non-idempotent checkpoint
    that the producer already settled at the formal commit boundary. Normal
    pre-commit effect application leaves this flag false and retains the full
    checkpoint postcondition.
    """

    try:
        batch = parse_effect_batch(
            raw_worker_result,
            source,
            authorized_change=authorized_change,
        )
        if batch.typed_result is None:
            return False
        accepted_successor_routing: tuple[str, str] | None = None
        if allow_accepted_successor:
            try:
                successor = next_action(batch.typed_result.action, batch.typed_result.result)
            except (TypeError, ValueError):
                successor = None
            if successor is not None:
                accepted_successor_routing = (role_for(successor).value, successor.value)
        spec = consequence_spec_for(
            batch.typed_result.action,
            batch.typed_result.result.kind,
        )
        change = batch.typed_result.change
        if formal_result_observed:
            correlation_fields = (
                ()
                if observed_application_correlation is None
                else tuple(observed_application_correlation.split(":"))
            )
            expected_correlation_prefix = (
                "application",
                str(request_comment_id),
                str(source.issue_number),
                change,
                source.role,
                source.action,
                batch.typed_result.result.kind.value,
            )
            if (
                not accepted_intent
                or _positive_comment_id(request_comment_id) is None
                or len(correlation_fields) != 8
                or correlation_fields[:7] != expected_correlation_prefix
                or not _valid_sha(correlation_fields[7])
            ):
                return False
        if spec.completion_predicate == "archive-pr-successor-ready":
            return archive_pr_readiness_complete(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                change=change,
                current_revision=current_revision,
            )
        if spec.evidence_target is EvidenceTarget.DEFAULT_BRANCH:
            # The canonical formal-result observer and derived routing are
            # separate callers.  Once the formal event is qualified, the
            # default branch itself is the affirmative evidence target.
            return _valid_sha(current_revision)
        if spec.evidence_target is EvidenceTarget.MERGED_PR_HEAD:
            return merged_pr_readiness_complete(
                repository=repository,
                token=token,
                issue_number=source.issue_number,
                action=source.action,
                change=change,
                current_revision=current_revision,
            )

        # Both materialization evidence targets consume the same immutable
        # effect identities; each retains its own canonical postcondition.
        materializations = tuple(
            effect
            for effect in batch.effects
            if effect.kind == GITHUB_MUTATION_KIND
            and (_effect_payload(effect) or {}).get("operation") == "application-materialize"
        )
        if len(materializations) > 1 or (
            spec.evidence_target is EvidenceTarget.MATERIALIZED_REVISION and not materializations
        ):
            return False
        checkpoints = tuple(
            effect
            for effect in batch.effects
            if effect.kind == "issue-comment"
            and isinstance((_effect_payload(effect) or {}).get("body"), str)
            and cast(str, (_effect_payload(effect) or {})["body"]).splitlines()[:1]
            == ["SLICE_CHECKPOINT"]
        )
        if len(checkpoints) > 1:
            return False

        if spec.evidence_target is EvidenceTarget.MATERIALIZED_REVISION:
            adapter = GitHubEffectAdapter(
                repository,
                token,
                source,
                authorized_change=change,
                current_revision=current_revision,
                authorization_revision=accepted_authorization_revision,
                expected_result_kind=batch.typed_result.result.kind.value,
                request_comment_id=request_comment_id,
                accepted_intent=accepted_intent,
                accepted_correction_observer=accepted_correction_observer,
            )
            payload = _effect_payload(materializations[0])
            if payload is None:
                return False
            original_target = _fresh_materialization_target(
                payload,
                adapter=adapter,
                source=source,
                current_revision=current_revision,
                allow_pending_continuation=allow_pending_continuation,
                accepted_successor_routing=accepted_successor_routing,
            )
            if (
                original_target is None
                and adapter.observe_accepted_correction(materializations[0]) is None
            ):
                return False
            # Materialization and the non-idempotent SLICE_CHECKPOINT are
            # distinct obligations of one immutable accepted result. The
            # carrier's positive witness alone must not complete a checkpoint
            # whose exact trusted Issue comment has not been observed.
            return all(adapter.observe_postcondition(effect) for effect in checkpoints)

        # Implementation carrier qualification stays with its existing owner,
        # even when a new process must reconstruct a materialization effect.
        adapter = GitHubEffectAdapter(
            repository,
            token,
            source,
            authorized_change=change,
            current_revision=current_revision,
            authorization_revision=accepted_authorization_revision,
            expected_result_kind=batch.typed_result.result.kind.value,
            request_comment_id=request_comment_id,
            accepted_intent=accepted_intent,
            pending_application_correlation=observed_application_correlation,
        )
        materialized_revision: str | None = None
        if spec.evidence_target is EvidenceTarget.IMPLEMENTATION_PR_HEAD and materializations:
            payload = _effect_payload(materializations[0])
            target = (
                None
                if payload is None
                else _fresh_materialization_target(
                    payload,
                    adapter=adapter,
                    source=source,
                    current_revision=current_revision,
                    allow_pending_continuation=allow_pending_continuation,
                    accepted_successor_routing=accepted_successor_routing,
                    committed_formal_result=(
                        formal_result_observed
                        and batch.typed_result.action == ModelAction.IMPLEMENT_CHANGE
                    ),
                )
            )
            if target is None:
                return False
            materialized_revision = target.revision
        for effect in batch.effects:
            payload = _effect_payload(effect)
            if effect.kind == GITHUB_MUTATION_KIND and payload is not None:
                if payload.get("operation") == "application-materialize":
                    continue
                if payload.get("operation") in {
                    "pull-request-create",
                    "pull-request-update",
                    "pull-request-ready",
                    "pull-request-merge",
                } and not adapter._observe_github_mutation(effect, payload):
                    return False
        # READY and MORE_IMPLEMENTATION_REQUIRED use IMPLEMENTATION_PR_HEAD,
        # not MATERIALIZED_REVISION. Before formal commit, the PR witness
        # cannot silently satisfy the separately accepted checkpoint effect.
        if formal_result_observed and batch.typed_result.action == ModelAction.IMPLEMENT_CHANGE:
            if checkpoints:
                if len(materializations) != 1:
                    return False
                materialization_payload = _effect_payload(materializations[0])
                checkpoint_payload = _effect_payload(checkpoints[0])
                if materialization_payload is None or checkpoint_payload is None:
                    return False
                try:
                    materialization_request = find_materialization_payload(
                        materialization_payload,
                        source,
                    )
                except ValueError:
                    return False
                checkpoint_body = checkpoint_payload.get("body")
                if (
                    materialization_request is None
                    or not isinstance(checkpoint_body, str)
                    or _slice_checkpoint_completed_task_ids(
                        checkpoint_body,
                        source=source,
                        change=change,
                        request=materialization_request,
                    )
                    is None
                ):
                    return False
            # The already-qualified formal result is the commit boundary for
            # this immutable intent. If it contains a checkpoint effect, the
            # formal result settles that history once; a later process must
            # not replay its non-idempotent comment. Intents without a
            # checkpoint have no such obligation. Current carrier and
            # materialization checks above still run first.
            return batch.typed_result.result.kind in {
                ResultKind.READY,
                ResultKind.MORE_IMPLEMENTATION_REQUIRED,
            }
        return all(
            _bound_checkpoint_postcondition(
                effect,
                adapter=adapter,
                materialized_revision=materialized_revision,
            )
            for effect in checkpoints
        )
    except (HTTPError, OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
        return False


def run_effect_application(
    raw_worker_result: str,
    *,
    source: WorkerRequest,
    repository: str,
    token: str,
    current_revision: str | None = None,
    apply_derived: bool = True,
    materialization_promote_change: bool = False,
    validated_materialization_revision: str | None = None,
    defer_issue_comments: bool = False,
    allow_pending_continuation: bool = False,
    pending_application_correlation: str | None = None,
    authorized_change: str | None = None,
    authorization_revision: str | None = None,
    request_comment_id: int | None = None,
    accepted_intent: bool = False,
    reconcile_only: bool = False,
    original_322_recovery: bool = False,
) -> tuple[EffectBatch, ApplyResult]:
    """Freshly reauthorize and apply one typed invocation-local effect batch."""

    batch = parse_effect_batch(
        raw_worker_result,
        source,
        authorized_change=authorized_change,
    )
    if batch.typed_result is None:
        return batch, ApplyResult(False, "typed application rejected:result-missing")
    adapter = GitHubEffectAdapter(
        repository,
        token,
        source,
        authorized_change=batch.typed_result.change,
        current_revision=current_revision,
        expected_result_kind=batch.typed_result.result.kind.value,
        request_comment_id=request_comment_id,
        physical_marker_save=_implementation_development_save(batch)
        and not _implementation_development_save(batch, include_task_markers=False),
        materialization_promote_change=materialization_promote_change,
        validated_materialization_revision=validated_materialization_revision,
        allow_pending_continuation=allow_pending_continuation,
        pending_application_correlation=pending_application_correlation,
        authorization_revision=authorization_revision,
        accepted_intent=accepted_intent,
    )
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: acquire_current_github_preflight(repository, token),
        effect_guard=adapter.guard,
        apply_effect=adapter.apply,
        observe_postcondition=adapter.observe_postcondition,
        current_revision=current_revision,
        validate_implementation_delivery=getattr(adapter, "validate_implementation_delivery", None),
        validate_implementation_finding=getattr(adapter, "validate_implementation_finding", None),
        apply_derived=apply_derived,
        defer_issue_comments=defer_issue_comments,
        allow_pending_continuation=allow_pending_continuation,
        carrier_plan_for_effect=adapter.carrier_plan_if_required,
        effect_rejection=adapter.effect_rejection,
        accepted_intent=accepted_intent,
        reconcile_only=reconcile_only,
        durable_checkpoint_revision=(
            validated_materialization_revision if accepted_intent else None
        ),
        original_322_recovery=original_322_recovery,
    )
    return batch, result


def _source_from_environment() -> WorkerRequest:
    issue = os.environ.get("AUTHORIZED_ISSUE")
    role = os.environ.get("AUTHORIZED_ROLE")
    action = os.environ.get("AUTHORIZED_ACTION")
    if not issue or not role or not action:
        raise RuntimeError("machine-authorized Issue/role/action environment is required")
    try:
        issue_number = int(issue)
    except ValueError as exc:
        raise RuntimeError("AUTHORIZED_ISSUE must be an integer") from exc
    return WorkerRequest(
        issue_number=issue_number,
        role=role,
        action=action,
    )


def _write_github_outputs(result: ApplyResult) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with Path(output_path).open("a", encoding="utf-8") as output:
        output.write(f"applied={'true' if result.applied else 'false'}\n")


def main() -> int:
    """Apply one typed result through the write-authorized boundary."""

    if len(sys.argv) != 2:
        raise RuntimeError("worker result path argument is required")
    repository = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN")
    if not repository or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")

    source = _source_from_environment()
    raw_worker_result = Path(sys.argv[1]).read_text(encoding="utf-8")
    batch, result = run_effect_application(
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
