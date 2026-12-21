"""Focused tests for typed Action-result application and exact effect guards."""

from __future__ import annotations

import hashlib
import inspect
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request

import pytest

import investment_strategy.scheduled_agent_effects as effects
from investment_strategy.scheduled_agent_action_model import (
    Action,
    ActionApplicationDecision,
    ActionSource,
    ApplicationDisposition,
    BoundedActionResult,
    ResultKind,
    TypedResult,
    role_for,
)
from investment_strategy.scheduled_agent_application_materialization import MaterializationProof
from investment_strategy.scheduled_agent_carrier import (
    CarrierRequired,
    QualifiedCarrierPlan,
    SettledMergeCarrier,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_effect_contract import (
    allowed_github_mutation_operations,
    candidate_withdrawal_permitted,
    legal_transition_keys,
)
from investment_strategy.scheduled_agent_effects import (
    EffectBatch,
    GitHubEffectAdapter,
    StagedEffect,
    apply_effect_batch,
    formal_application_correlation,
    parse_effect_batch,
    supported_effect_guard,
)
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    WorkerRequest,
    acquire_dispatch_preflight,
)
from investment_strategy.scheduled_agent_validation_resource import ValidationResourceTarget
from investment_strategy.workflow_dispatch import (
    Action as WorkflowAction,
)
from investment_strategy.workflow_dispatch import (
    DispatchPreflight,
    Role,
)

_REVISION = "a" * 40
_TEST_TOKEN = "test-token"  # noqa: S105
_CHANGE = "simplify-scheduled-agent-control-plane"
_REQUEST_COMMENT_ID = 1003


def test_merged_readiness_uses_reviewed_continuation_not_first_merged_carrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three historical merged PRs must not make the oldest one's merge sufficient."""

    reviewed_head = "3" * 40
    merge_sha = "7" * 40
    repository = "royhsu-work/investment-strategy"
    pr = {
        "number": 353,
        "state": "closed",
        "merged": True,
        "merged_at": "2026-10-20T00:00:00Z",
        "merge_commit_sha": merge_sha,
        "head": {
            "ref": "agent/restore-no-work-idle-discovery-continuation-347",
            "sha": reviewed_head,
            "repo": {"full_name": repository},
        },
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }

    def github(_repository: str, _token: str, path: str) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "pulls/353":
            return pr
        if path == f"compare/{merge_sha}...{_REVISION}":
            return {
                "status": "ahead",
                "behind_by": 0,
                "base_commit": {"sha": merge_sha},
            }
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", github)
    monkeypatch.setattr(
        effects,
        "_paged_github_list",
        lambda *_args: (
            {"number": 324, "head": {"sha": "1" * 40}},
            {"number": 347, "head": {"sha": "2" * 40}},
            {"number": 353, "head": {"sha": reviewed_head}},
        ),
    )
    monkeypatch.setattr(
        effects,
        "current_reviewed_implementation_head",
        lambda *_args, **_kwargs: SimpleNamespace(head_sha=reviewed_head, merged_sha=None),
    )
    monkeypatch.setattr(
        effects,
        "qualify_implementation_carrier",
        lambda **_kwargs: SimpleNamespace(disposition="HISTORICAL_MERGED"),
    )
    assert effects.merged_pr_readiness_complete(
        repository=repository,
        token=_TEST_TOKEN,
        issue_number=322,
        action="merge-implementation-pr",
        change="restore-no-work-idle-discovery",
        current_revision=_REVISION,
    )


@pytest.mark.parametrize("routed", [False, True])
def test_merged_readiness_survives_formal_post_and_successor_route(
    monkeypatch: pytest.MonkeyPatch, routed: bool
) -> None:
    """No second merge Action is needed after the formal MERGED commit is durable."""

    from investment_strategy import scheduled_agent_application_carrier as carrier

    repo = "royhsu-work/investment-strategy"
    head_sha, merge_sha = "3" * 40, "7" * 40
    change = "restore-no-work-idle-discovery"
    pr = {
        "number": 353,
        "state": "closed",
        "merged": True,
        "merged_at": "2026-10-08T16:39:42Z",
        "merge_commit_sha": merge_sha,
        "head": {
            "sha": head_sha,
            "ref": "agent/restore-no-work-idle-discovery-continuation-347",
            "repo": {"full_name": repo},
        },
        "base": {"ref": "main", "repo": {"full_name": repo}},
    }
    events = (
        SimpleNamespace(
            valid=True,
            issue_number=322,
            change=change,
            role="reviewer",
            action="review-implementation",
            result_kind="pass",
            successor=("executor", "merge-implementation-pr"),
            revision=head_sha,
            integration_tree=None,
            default_branch_revision=_REVISION,
        ),
        SimpleNamespace(
            valid=True,
            issue_number=322,
            change=change,
            role="executor",
            action="merge-implementation-pr",
            result_kind="merged",
            successor=("lead", "finalize-change"),
            revision=merge_sha,
            integration_tree=None,
            default_branch_revision=_REVISION,
        ),
    )

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "issues/322":
            return {"number": 322}
        if path.startswith("issues/322/comments?"):
            return [{"id": 1}, {"id": 2}]
        if path == "pulls/353":
            return pr
        if path == f"compare/{merge_sha}...{_REVISION}":
            return {"status": "ahead", "behind_by": 0, "base_commit": {"sha": merge_sha}}
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(
        effects, "_paged_github_list", lambda *_args: ({"number": 353, "head": {"sha": head_sha}},)
    )
    monkeypatch.setattr(
        effects,
        "qualify_implementation_carrier",
        lambda **_kwargs: SimpleNamespace(disposition="HISTORICAL_MERGED"),
    )
    monkeypatch.setattr(
        carrier,
        "normalize_github_issue",
        lambda *_args: SimpleNamespace(
            authoritative=True,
            state="open",
            change=change,
            routing=("lead", "finalize-change")
            if routed
            else ("executor", "merge-implementation-pr"),
        ),
    )
    monkeypatch.setattr(
        carrier, "parse_formal_result", lambda raw, **_kwargs: events[raw["id"] - 1]
    )
    assert effects.merged_pr_readiness_complete(
        repository=repo,
        token=_TEST_TOKEN,
        issue_number=322,
        action="merge-implementation-pr",
        change=change,
        current_revision=_REVISION,
    )
    events[1].revision = "9" * 40
    assert not effects.merged_pr_readiness_complete(
        repository=repo,
        token=_TEST_TOKEN,
        issue_number=322,
        action="merge-implementation-pr",
        change=change,
        current_revision=_REVISION,
    )


def _preflight(
    *,
    issue_number: int = 138,
    action: WorkflowAction = "implement-change",
    change: str = _CHANGE,
    human_authorized: bool = True,
) -> DispatchPreflight:
    role: Role = "executor" if action.startswith(("implement", "merge")) else "lead"
    if action.startswith("review-"):
        role = "reviewer"
    return acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=issue_number,
                change=change,
                routing=(role, action),
                state="open",
                created_order=1,
                authoritative=True,
            ),
        ),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
        human_authorized=human_authorized,
    )


def _raw(
    *,
    issue_number: int = 138,
    action: str = "implement-change",
    role: str = "executor",
    change: str = _CHANGE,
    result_kind: str = "spec-blocker",
    requested_effects: list[dict[str, str]] | None = None,
) -> str:
    return json.dumps(
        {
            "issue_number": issue_number,
            "role": role,
            "action": action,
            "change": change,
            "result_kind": result_kind,
            "evidence_ref": "issuecomment-typed-result",
            "result_content": "bounded result",
            "requested_effects": requested_effects or [],
        }
    )


@pytest.mark.parametrize("formal_already_persisted", [False, True])
def test_original_322_recovery_projects_only_qualified_formal_and_successor(
    formal_already_persisted: bool,
) -> None:
    """Actual effect planner: normal dispatch/checkpoint gates remain intact."""
    source = WorkerRequest(322, "executor", "implement-change")
    change = "restore-no-work-idle-discovery"
    formal = {
        "kind": "issue-comment",
        "payload_json": json.dumps(
            {
                "issue_number": 322,
                "body": (
                    "ACTION_RESULT\nWorkflow: #322\n"
                    f"Change: {change}\nRole: executor\nAction: implement-change\n"
                    f"Result: READY\nRevision: {_REVISION}\n"
                    f"Default-Branch-Revision: {_REVISION}\n"
                    "Application-Correlation: "
                    f"application:6019133874:322:{change}:executor:implement-change:ready:{_REVISION}\n"
                    "Repository-derived successor: Reviewer / review-implementation\n"
                    "Evidence: bounded regression"
                ),
            }
        ),
    }
    raw = _raw(
        issue_number=322,
        action="implement-change",
        role="executor",
        change=change,
        result_kind="ready",
        requested_effects=[] if formal_already_persisted else [formal],
    )
    current = _preflight(issue_number=322, change=change, human_authorized=False)
    applied: list[str] = []

    def run(*, recovery: bool) -> effects.ApplyResult:
        return apply_effect_batch(
            parse_effect_batch(raw, source, authorized_change=change),
            fresh_preflight=lambda: current,
            effect_guard=lambda _effect: True,
            apply_effect=lambda effect: applied.append(effect.kind),
            observe_postcondition=lambda _effect: True,
            current_revision=_REVISION,
            accepted_intent=True,
            original_322_recovery=recovery,
        )

    assert not run(recovery=False).applied
    assert applied == []
    assert run(recovery=True).applied
    # This observer reports every effect already durable. An accepted intent
    # must not invoke the old apply side effect simply to re-confirm it.
    assert applied == []


@pytest.mark.parametrize(
    (
        "formal_result_observed",
        "materialization_proven",
        "checkpoint_count",
        "correlation_matches_intent",
        "expected",
        "expected_checkpoint_observations",
        "checkpoint_identity_matches",
    ),
    (
        (False, True, 1, True, False, 1, True),
        (True, True, 1, True, True, 0, True),
        (True, False, 1, True, False, 0, True),
        (True, True, 2, True, False, 0, True),
        (True, True, 1, False, False, 0, True),
        (True, True, 0, True, True, 0, True),
        (True, True, 1, True, False, 0, False),
    ),
)
def test_committed_implementation_result_settles_checkpoint_once(
    monkeypatch: pytest.MonkeyPatch,
    formal_result_observed: bool,
    materialization_proven: bool,
    checkpoint_count: int,
    correlation_matches_intent: bool,
    expected: bool,
    expected_checkpoint_observations: int,
    checkpoint_identity_matches: bool,
) -> None:
    """A committed result does not replay checkpoint history or bypass current carrier proof."""
    source = WorkerRequest(322, "executor", "implement-change")
    change = "restore-no-work-idle-discovery"
    materialize = {
        "issue_number": 322,
        "operation": "application-materialize",
        "expected_change": change,
        "change": change,
        "branch": "agent/restore-no-work-idle-discovery-continuation-398",
        "base_sha": _REVISION,
        "message": "Continue the approved verified slice",
        "pr_number": 408,
        "files": [
            {
                "path": "openspec/changes/restore-no-work-idle-discovery/tasks.md",
                "blob_sha": "b" * 40,
                "expected_sha": "a" * 40,
            }
        ],
    }
    checkpoint = "\n".join(
        (
            "SLICE_CHECKPOINT",
            f"Workflow: #{322 if checkpoint_identity_matches else 321}",
            f"Change: {change}",
            "Action: implement-change",
            "Role: executor",
            "Completed-Tasks: 6.1,6.2,6.3,6.4",
            f"Revision: {_REVISION}",
            "Application-Correlation: pending-application-binding",
            "Gate-Evidence: exact-head checks passed",
            "Remaining-Approved-Boundary: implementation review and merge",
        )
    )
    requested_effects = [
        {
            "kind": effects.GITHUB_MUTATION_KIND,
            "payload_json": json.dumps(materialize, sort_keys=True),
        },
        *[
            {
                "kind": "issue-comment",
                "payload_json": json.dumps(
                    {"issue_number": 322, "body": checkpoint}, sort_keys=True
                ),
            }
            for _ in range(checkpoint_count)
        ],
    ]
    raw = _raw(
        issue_number=322,
        action="implement-change",
        role="executor",
        change=change,
        result_kind="ready",
        requested_effects=requested_effects,
    )
    target = (
        ValidationResourceTarget(
            repository="royhsu-work/investment-strategy",
            revision="c" * 40,
            correlation="effect-request-322",
            pr_number=408,
            change=change,
            branch="agent/restore-no-work-idle-discovery-continuation-398",
            validation_required=True,
        )
        if materialization_proven
        else None
    )
    monkeypatch.setattr(
        effects,
        "_fresh_materialization_target",
        lambda *_args, **_kwargs: target,
    )
    observed: list[StagedEffect] = []

    def observe_checkpoint(
        effect: StagedEffect,
        *,
        adapter: GitHubEffectAdapter,
        materialized_revision: str | None,
    ) -> bool:
        del adapter, materialized_revision
        observed.append(effect)
        return False

    monkeypatch.setattr(effects, "_bound_checkpoint_postcondition", observe_checkpoint)
    correlation = effects.formal_application_correlation(
        source,
        change=change,
        result_kind="ready",
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
    )
    if not correlation_matches_intent:
        correlation = effects.formal_application_correlation(
            source,
            change=change,
            result_kind="ready",
            current_revision=_REVISION,
            request_comment_id=_REQUEST_COMMENT_ID + 1,
        )

    complete = effects.consequence_postconditions_complete(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        authorized_change=change,
        request_comment_id=_REQUEST_COMMENT_ID,
        accepted_authorization_revision=_REVISION,
        accepted_intent=True,
        allow_accepted_successor=True,
        observed_application_correlation=correlation,
        formal_result_observed=formal_result_observed,
    )

    assert complete is expected
    assert len(observed) == expected_checkpoint_observations


def _protocol_decision() -> ActionApplicationDecision:
    source = ActionSource(138, _CHANGE, Action.IMPLEMENT_CHANGE, _REVISION)
    result = BoundedActionResult(
        138,
        _CHANGE,
        Action.IMPLEMENT_CHANGE,
        TypedResult(ResultKind.SPEC_BLOCKER, "issuecomment-typed-result"),
    )
    successor = Action.RESOLVE_QUESTION
    return ActionApplicationDecision(
        ApplicationDisposition.ACCEPT,
        source,
        result,
        successor,
        role_for(successor),
    )


def test_semantic_intent_retains_only_application_materialization() -> None:
    materialization = {
        "issue_number": 138,
        "operation": "application-materialize",
        "expected_change": "unset",
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "OpenSpec materialization",
        "files": [],
        "pr_number": None,
    }
    raw = json.dumps(
        {
            **json.loads(_raw()),
            "_semantic_intent_version": 2,
            "requested_effects": [
                {
                    "kind": "github-mutation",
                    "payload_json": json.dumps(materialization, sort_keys=True),
                },
                {
                    "kind": "issue-comment",
                    "payload_json": json.dumps(
                        {"issue_number": 138, "body": "invocation-local formal result"}
                    ),
                },
            ],
        },
        sort_keys=True,
    )

    retained = json.loads(effects.semantic_intent_payload(raw))

    assert len(retained["requested_effects"]) == 1
    assert retained["requested_effects"][0]["kind"] == "github-mutation"
    assert json.loads(retained["requested_effects"][0]["payload_json"]) == materialization


def test_materialization_preimage_proof_rejects_before_acceptance_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import investment_strategy.scheduled_agent_application_materialization as materialization

    source = WorkerRequest(322, "lead", "resolve-question")
    payload = {
        "issue_number": source.issue_number,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "Materialize accepted content",
        "files": [
            {
                "path": f"openspec/changes/{_CHANGE}/proposal.md",
                "blob_sha": "b" * 40,
                "expected_sha": "f" * 40,
            }
        ],
        "pr_number": 324,
    }
    effect = StagedEffect("github-mutation", json.dumps(payload, sort_keys=True))
    batch = EffectBatch(
        source,
        (effect,),
        BoundedActionResult(
            source.issue_number,
            _CHANGE,
            Action.RESOLVE_QUESTION,
            TypedResult(ResultKind.READY_FOR_OPENSPEC_REVIEW, "issuecomment-result"),
        ),
    )
    adapter = GitHubEffectAdapter(
        "owner/repo",
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        authorization_revision=_REVISION,
    )
    monkeypatch.setattr(adapter, "_source_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_default_branch_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_authorized_issue_observation", lambda *_args: object())
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    monkeypatch.setattr(adapter, "_default_branch_revision", lambda _branch: _REVISION)
    proof_calls: list[dict[str, object]] = []

    def stale_proof(*_args: object, **kwargs: object) -> materialization.MaterializationProof:
        proof_calls.append(kwargs)
        return materialization.MaterializationProof(
            "CONTRADICTORY",
            reason="materialization missing work preimage is stale",
        )

    monkeypatch.setattr(effects, "prove_materialization", stale_proof)
    persisted: list[tuple[object, ...]] = []
    applied: list[StagedEffect] = []

    def persist_application_decision(*args: object) -> bool:
        persisted.append(args)
        return True

    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(
            issue_number=source.issue_number,
            action="resolve-question",
            change=_CHANGE,
        ),
        effect_guard=adapter.guard,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        effect_rejection=adapter.effect_rejection,
        persist_application_decision=persist_application_decision,
    )

    assert not result.applied
    assert result.reason == "effect precondition rejected"
    assert proof_calls and proof_calls[0]["accepted_intent"] is False
    assert persisted == []
    assert applied == []
    assert result.rejection is not None
    assert "materialization missing work preimage is stale" in result.rejection.observed


def test_application_decision_is_exactly_bound() -> None:
    request_body = "EFFECT_REQUEST\nAuthorization-Revision: " + _REVISION
    raw = _raw()
    decision = _protocol_decision()
    rendered = effects.render_application_decision_body(
        request_comment_id=_REQUEST_COMMENT_ID,
        request_body=request_body,
        authorization_revision=_REVISION,
        decision=decision,
        disposition="ACCEPTED",
        raw_worker_result=raw,
        reason="accepted",
    )
    parsed = effects.parse_application_decision(rendered)
    assert parsed is not None
    assert parsed.request_comment_id == _REQUEST_COMMENT_ID
    assert parsed.raw_worker_result == raw
    assert parsed.disposition == "ACCEPTED"


def test_accepted_decision_resumes_when_transport_envelope_is_reconstructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    decision = _protocol_decision()
    raw = _raw()
    original_body = "EFFECT_REQUEST\nAuthorization-Revision: " + _REVISION
    persisted_body = effects.render_application_decision_body(
        request_comment_id=_REQUEST_COMMENT_ID,
        request_body=original_body,
        authorization_revision=_REVISION,
        decision=decision,
        disposition="ACCEPTED",
        raw_worker_result=raw,
        reason="accepted",
    )

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        **_kwargs: object,
    ) -> object:
        if path == "issues/138/comments?sort=created&direction=asc&per_page=100&page=1":
            return [
                {
                    "id": 2001,
                    "body": persisted_body,
                    "user": {"login": "github-actions[bot]"},
                    "performed_via_github_app": {"slug": "github-actions"},
                }
            ]
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )

    reconstructed_body = original_body + "\nDispatch-Correlation: reconstructed"
    assert adapter.persist_application_decision(
        decision,
        disposition="ACCEPTED",
        reason="application accepted",
        request_body=reconstructed_body,
        authorization_revision=_REVISION,
        raw_worker_result=raw,
    )


def test_application_acceptance_precedes_outcome_and_derived_successor() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(_raw(), source)
    events: list[str] = []
    applied: list[StagedEffect] = []

    def apply(effect: StagedEffect) -> None:
        events.append("derived" if effect.derived else "effect")
        applied.append(effect)

    def persist_decision(_decision: object, _disposition: str, _reason: str) -> bool:
        events.append("accepted")
        return True

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=apply,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        persist_application_decision=persist_decision,
    )

    assert result.applied
    assert events == ["accepted", "derived"]
    assert applied[-1].derived  # New, not-yet-accepted requests still apply the successor.


def test_accepted_intent_does_not_reverify_candidate_during_phase_b() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=_implementation_checkpoint_effects(),
        ),
        source,
    )
    applied: list[StagedEffect] = []

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        accepted_intent=True,
        durable_checkpoint_revision=_REVISION,
    )

    assert result.applied
    assert applied == []  # The accepted successor was already observed.


def test_accepted_intent_reconciles_after_derived_successor_frontier() -> None:
    source = WorkerRequest(138, "lead", "finalize-change")
    batch = parse_effect_batch(
        _raw(
            action="finalize-change",
            role="lead",
            result_kind="archive-ready",
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(action="review-archive"),
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        accepted_intent=True,
    )
    assert result.applied
    assert applied == []  # Already-routed successor is read-only reconciliation.


def test_accepted_intent_never_persists_a_rejection_downgrade() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(_raw(), source)
    dispositions: list[str] = []

    def persist_decision(_decision: object, disposition: str, _reason: str) -> bool:
        dispositions.append(disposition)
        return True

    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(change="different-current-change"),
        effect_guard=lambda _effect: pytest.fail("rejected intent reached effect guard"),
        apply_effect=lambda _effect: pytest.fail("rejected intent reached mutation"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        accepted_intent=True,
        persist_application_decision=persist_decision,
    )

    assert not result.applied
    assert dispositions == []


class _InterruptedWake(RuntimeError):
    pass


@pytest.mark.parametrize("terminal", [False, True])
def test_durable_prefix_recovery_matches_uninterrupted_consequence(terminal: bool) -> None:
    """Every durable prefix is recoverable by a fresh invocation.

    The dictionary is the emulated remote repository.  Each ``wake`` creates
    new callbacks, so no process-local receipt or cache can make the recovery
    pass.  The accepted-intent bit and each effect key are the only durable
    facts retained between wakes.
    """

    action = Action.FINALIZE_CHANGE if terminal else Action.IMPLEMENT_CHANGE
    role = role_for(action)
    result_kind = ResultKind.NO_GO if terminal else ResultKind.SPEC_BLOCKER
    source = WorkerRequest(138, role.value, action.value)
    derived_key = "terminal" if terminal else "routing"
    requested_kinds = (
        "blob/tree/commit",
        "branch/ref",
        "PR/carrier",
        "carrier-execution",
        "validation",
        "checkpoint/formal-result",
    )
    batch = EffectBatch(
        source=source,
        effects=tuple(StagedEffect(kind=kind, payload_json="{}") for kind in requested_kinds),
        typed_result=BoundedActionResult(
            138,
            _CHANGE,
            action,
            TypedResult(result_kind),
        ),
    )

    def run_wake(state: dict[str, object], stop_after: str | None) -> None:
        def persist_decision(_decision: object, _disposition: str, _reason: str) -> bool:
            if not state["accepted"]:
                state["accepted"] = True
                accepted_writes = cast(int, state["accepted_writes"])
                state["accepted_writes"] = accepted_writes + 1
            if stop_after == "after-accept":
                raise _InterruptedWake
            return True

        def apply_effect(effect: StagedEffect) -> None:
            key = derived_key if effect.derived else effect.kind
            applied = cast(set[str], state["effects"])
            applied.add(key)
            if stop_after == f"after-{key}":
                raise _InterruptedWake

        def observe_postcondition(effect: StagedEffect) -> bool:
            key = derived_key if effect.derived else effect.kind
            if stop_after == f"after-{key}-postcondition":
                raise _InterruptedWake
            return True

        apply_effect_batch(
            batch,
            fresh_preflight=lambda: _preflight(
                action=cast(WorkflowAction, action.value),
                change=_CHANGE,
            ),
            effect_guard=lambda _effect: True,
            apply_effect=apply_effect,
            observe_postcondition=observe_postcondition,
            current_revision=_REVISION,
            persist_application_decision=persist_decision,
        )

    def fresh_state() -> dict[str, object]:
        return {"accepted": False, "accepted_writes": 0, "effects": set()}

    expected = fresh_state()
    run_wake(expected, None)

    prefixes = ["before-accept", "after-accept"]
    prefixes.extend(
        stage
        for kind in requested_kinds
        for stage in (f"after-{kind}", f"after-{kind}-postcondition")
    )
    prefixes.extend((f"after-{derived_key}", f"after-{derived_key}-postcondition"))

    for prefix in prefixes:
        recovered = fresh_state()
        if prefix == "before-accept":
            with pytest.raises(_InterruptedWake):
                raise _InterruptedWake
        else:
            with pytest.raises(_InterruptedWake):
                run_wake(recovered, prefix)
        run_wake(recovered, None)
        assert recovered == expected
        assert recovered["accepted_writes"] == 1


def test_parse_effect_batch_binds_typed_result_and_effects() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(_raw(), source)
    assert batch.source == source
    assert batch.typed_result is not None
    assert batch.typed_result.result.kind is ResultKind.SPEC_BLOCKER
    assert batch.effects == ()


def test_typed_application_derives_one_successor_without_continuation() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(_raw(), source)
    applied: list[StagedEffect] = []

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )

    assert result.applied
    assert not hasattr(result, "continuation")
    assert len(applied) == 1
    assert applied[0].derived
    assert json.loads(applied[0].payload_json) == {
        "issue_number": 138,
        "action": "resolve-question",
    }


def test_validation_gate_defers_formal_comments_until_validation() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            requested_effects=[
                {
                    "kind": "issue-comment",
                    "payload_json": json.dumps({"issue_number": 138, "body": "ACTION_RESULT"}),
                }
            ]
        ),
        source,
    )
    applied: list[StagedEffect] = []

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        apply_derived=False,
        defer_issue_comments=True,
    )

    assert result.applied
    assert applied == []


def test_carrier_required_is_a_hard_invocation_exit_before_successor_effects() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    carrier_plan = make_carrier_plan(
        repository="owner/repo",
        issue_number=138,
        change=_CHANGE,
        action="implement-change",
        authorization_revision=_REVISION,
        operation="pull-request-ready",
        target={"pull_request_number": 178},
        expected={"head_sha": _REVISION},
        requested={"head_sha": _REVISION, "draft": False},
        expected_postcondition={"draft": False},
    )
    batch = parse_effect_batch(
        _raw(
            result_kind="spec-blocker",
            requested_effects=[
                {
                    "kind": "github-mutation",
                    "payload_json": json.dumps(
                        {
                            "issue_number": 138,
                            "operation": "ref-delete",
                            "ref": "heads/agent/temporary",
                            "expected_sha": _REVISION,
                        }
                    ),
                },
                {
                    "kind": "issue-comment",
                    "payload_json": json.dumps(
                        {"issue_number": 138, "body": "must not run after carrier"}
                    ),
                },
            ],
        ),
        source,
    )
    applied: list[StagedEffect] = []
    observed: list[StagedEffect] = []

    def apply(effect: StagedEffect) -> None:
        applied.append(effect)
        raise CarrierRequired(carrier_plan)

    def observe(effect: StagedEffect) -> bool:
        observed.append(effect)
        return True

    with pytest.raises(CarrierRequired) as raised:
        apply_effect_batch(
            batch,
            fresh_preflight=_preflight,
            effect_guard=lambda _effect: True,
            apply_effect=apply,
            observe_postcondition=observe,
            current_revision=_REVISION,
        )

    assert raised.value.plan == carrier_plan
    assert len(applied) == 1
    assert observed == []


def _implementation_checkpoint_effects(
    result_kind: str = "more-implementation-required",
) -> list[dict[str, str]]:
    task_payload = {
        "issue_number": 138,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "checkpoint verified task markers",
        "files": [
            {
                "path": f"openspec/changes/{_CHANGE}/tasks.md",
                "blob_sha": "b" * 40,
                "expected_sha": "c" * 40,
            }
        ],
        "pr_number": 178,
    }
    checkpoint_payload = {
        "issue_number": 138,
        "body": (
            "SLICE_CHECKPOINT\n"
            "Workflow: #138\n"
            f"Change: {_CHANGE}\n"
            "Action: implement-change\n"
            "Role: executor\n"
            "Completed-Tasks: 2.1, 2.2\n"
            f"Revision: {_REVISION}\n"
            "Application-Correlation: checkpoint-correlation\n"
            "Gate-Evidence: exact-head VERIFY\n"
            "Remaining-Approved-Boundary: continue with Slice 3"
        ),
    }
    successor = (
        "Executor / implement-change"
        if result_kind == "more-implementation-required"
        else "Reviewer / review-implementation"
    )
    action_result_payload = {
        "issue_number": 138,
        "body": (
            "ACTION_RESULT\n"
            "Workflow: #138\n"
            f"Change: {_CHANGE}\n"
            "Action: implement-change\n"
            "Role: executor\n"
            f"Result: {result_kind.upper().replace('-', '_')}\n"
            f"Revision: {_REVISION}\n"
            f"Default-Branch-Revision: {_REVISION}\n"
            "Application-Correlation: pending-application-binding\n"
            f"Repository-derived successor: {successor}"
        ),
    }
    return [
        {
            "kind": "github-mutation",
            "payload_json": json.dumps(task_payload),
        },
        {
            "kind": "issue-comment",
            "payload_json": json.dumps(checkpoint_payload),
        },
        {
            "kind": "issue-comment",
            "payload_json": json.dumps(action_result_payload),
        },
    ]


def test_partial_implementation_save_does_not_publish_completion() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    payload = {
        "issue_number": 138,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "save test-only candidate",
        "files": [
            {
                "path": "tests/test_scheduled_agent_effects.py",
                "blob_sha": "b" * 40,
                "expected_sha": "c" * 40,
            }
        ],
        "pr_number": 178,
    }
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=[{"kind": "github-mutation", "payload_json": json.dumps(payload)}],
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda effect: supported_effect_guard(source, effect),
        apply_effect=applied.append,
        observe_postcondition=lambda effect: effect in applied,
        current_revision=_REVISION,
    )

    assert result.applied, result.reason
    assert applied == list(batch.effects)


@pytest.mark.parametrize("wrapper", ["standard", "guarded"])
def test_marker_only_save_uses_shared_guard_without_formal_delivery(
    monkeypatch: pytest.MonkeyPatch, wrapper: str
) -> None:
    from investment_strategy import scheduled_agent_merge_acceptance as merge_acceptance

    source = WorkerRequest(138, "executor", "implement-change")
    raw = _raw(
        result_kind="more-implementation-required",
        requested_effects=_implementation_checkpoint_effects()[:1],
    )
    applied: list[StagedEffect] = []
    guarded: list[StagedEffect] = []

    def guard(_adapter: GitHubEffectAdapter, effect: StagedEffect) -> bool:
        guarded.append(effect)
        return supported_effect_guard(source, effect)

    def apply(_adapter: GitHubEffectAdapter, effect: StagedEffect) -> None:
        applied.append(effect)

    def observe(_adapter: GitHubEffectAdapter, effect: StagedEffect) -> bool:
        return effect in applied

    def forbidden(*_args: object, **_kwargs: object) -> bool:
        pytest.fail("physical marker save must not consume the legacy checkpoint validator")

    monkeypatch.setattr(effects, "acquire_current_github_preflight", lambda *_args: _preflight())
    monkeypatch.setattr(
        merge_acceptance, "acquire_current_github_preflight", lambda *_args: _preflight()
    )
    monkeypatch.setattr(GitHubEffectAdapter, "guard", guard)
    monkeypatch.setattr(GitHubEffectAdapter, "apply", apply)
    monkeypatch.setattr(GitHubEffectAdapter, "observe_postcondition", observe)
    monkeypatch.setattr(
        GitHubEffectAdapter, "validate_implementation_checkpoint", forbidden, raising=False
    )
    runner = (
        effects.run_effect_application
        if wrapper == "standard"
        else merge_acceptance.run_guarded_effect_application
    )
    batch, result = runner(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
    )

    assert result.applied, result.reason
    assert applied == list(batch.effects)
    assert len(applied) == 1
    assert guarded == [applied[0], applied[0]]


@pytest.mark.parametrize(
    "case",
    [
        "qualified",
        "disjoint",
        "scope-rejected",
        "accept-unobserved",
        "changed-after-accept",
        "accepted-unobserved",
    ],
)
def test_phase_a_marker_uses_the_same_projection_at_accept_and_carrier_handoff(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Exercise the real guarded runner; stub the existing proof owners at their boundary."""

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy import scheduled_agent_merge_acceptance as merge_acceptance

    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "executor", "implement-change")
    raw = _raw(
        result_kind="more-implementation-required",
        requested_effects=_implementation_checkpoint_effects()[:1],
    )
    branch = f"agent/{_CHANGE}"
    target = "9" * 40
    preread = None if case == "disjoint" else SimpleNamespace(tree="1" * 40)
    changed = SimpleNamespace(tree="2" * 40)
    carrier = make_carrier_plan(
        repository=repository,
        issue_number=138,
        change=_CHANGE,
        action=source.action,
        authorization_revision=_REVISION,
        operation="pull-request-head-update",
        target={"pull_request_number": 178, "ref": f"refs/heads/{branch}"},
        expected={"ref_sha": _REVISION},
        requested={"sha": target, "expected_head_sha": _REVISION, "force": False},
        expected_postcondition={"ref_sha": target},
    )
    seen: list[str] = []

    def prove(
        payload: Mapping[str, object], request_source: WorkerRequest, **kwargs: object
    ) -> object:
        assert request_source == source
        if kwargs.get("physical_marker_save") is not True:
            return MaterializationProof("CONTRADICTORY", reason="native marker proof not supplied")
        previous = "accept" in seen
        seen.append("prove")
        return SimpleNamespace(
            disposition="INCOMPLETE",
            application_request=effects.find_materialization_payload(payload, source),
            marker_normalization=changed
            if previous and case == "changed-after-accept"
            else preread,
        )

    def qualify(*_args: object, **kwargs: object) -> bool:
        assert kwargs["marker_normalization"] is preread
        assert kwargs["source"] == source
        assert kwargs["request_comment_id"] == _REQUEST_COMMENT_ID
        assert kwargs["current_revision"] == _REVISION
        seen.append("qualify")
        return case != "scope-rejected"

    def persist(
        _adapter: GitHubEffectAdapter,
        *,
        body: str,
        marker: str,
        fresh_decision_request_id: int | None,
    ) -> bool:
        assert fresh_decision_request_id == _REQUEST_COMMENT_ID
        record = effects.parse_application_decision(body)
        assert marker == "APPLICATION_DECISION"
        assert record is not None and record.disposition == "ACCEPTED"
        assert record.request_comment_id == _REQUEST_COMMENT_ID
        seen.append("accept")
        return case != "accept-unobserved"

    def apply(_payload: object, _source: object, **kwargs: object) -> object:
        assert kwargs["physical_marker_save"] is True
        assert kwargs["expected_marker_normalization"] is preread
        assert kwargs["accepted_intent"] is True
        assert kwargs["accepted_authorization_revision"] == _REVISION
        assert seen == ["prove", "qualify", "accept", "prove"]
        seen.append("carrier")
        raise CarrierRequired(carrier)

    def github(_repository: str, _token: str, path: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET"
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            return {
                "number": 138,
                "state": "open",
                "created_at": "2026-09-03T00:00:00Z",
                "body": f"Change: {_CHANGE}",
                "labels": [{"name": "action:implement-change"}],
            }
        raise AssertionError(path)

    monkeypatch.setattr(
        merge_acceptance, "acquire_current_github_preflight", lambda *_args: _preflight()
    )
    monkeypatch.setattr(effects, "_github_json", github)
    monkeypatch.setattr(effects, "prove_materialization", prove)
    monkeypatch.setattr(effects, "apply_materialization", apply)
    monkeypatch.setattr(dispatch, "qualify_initial_marker_save", qualify)
    monkeypatch.setattr(effects, "_paged_github_list", lambda *_args: ())
    monkeypatch.setattr(GitHubEffectAdapter, "_persist_application_evidence_comment", persist)
    accepted = case == "accepted-unobserved"

    def run() -> tuple[EffectBatch, effects.ApplyResult]:
        return merge_acceptance.run_guarded_effect_application(
            raw,
            source=source,
            repository=repository,
            token=_TEST_TOKEN,
            current_revision=_REVISION,
            request_comment_id=_REQUEST_COMMENT_ID,
            application_request_body="fixture worker result",
            authorization_revision=_REVISION,
            accepted_intent=accepted,
            reconcile_only=accepted,
        )

    if case in {"qualified", "disjoint"}:
        with pytest.raises(CarrierRequired) as raised:
            run()
        assert raised.value.plan == carrier
        assert seen == ["prove", "qualify", "accept", "prove", "carrier"]
    else:
        _, result = run()
        assert not result.applied
        assert (
            seen
            == {
                "scope-rejected": ["prove", "qualify"],
                "accept-unobserved": ["prove", "qualify", "accept"],
                "changed-after-accept": ["prove", "qualify", "accept", "prove"],
                "accepted-unobserved": ["prove"],
            }[case]
        )


@pytest.mark.parametrize(
    "case", ["ordinary-dedup", "marker-duplicate", "marker-other-decision", "marker-posted"]
)
def test_marker_accept_persistence_does_not_claim_an_intervening_decision(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Stub transport only; an exact existing receipt is not this marker's new write."""

    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "executor", "implement-change")
    raw = _raw(
        result_kind="more-implementation-required",
        requested_effects=_implementation_checkpoint_effects()[:1],
    )
    decision = _protocol_decision()
    decision = replace(
        decision,
        result=replace(
            decision.result, result=TypedResult(ResultKind.MORE_IMPLEMENTATION_REQUIRED)
        ),
        successor=Action.IMPLEMENT_CHANGE,
        successor_role=role_for(Action.IMPLEMENT_CHANGE),
    )
    request_body = "fixture WORKER_RESULT"
    reason = "application accepted"
    exact_body = effects.render_application_decision_body(
        request_comment_id=_REQUEST_COMMENT_ID,
        request_body=request_body,
        authorization_revision=_REVISION,
        decision=decision,
        disposition="ACCEPTED",
        raw_worker_result=effects.semantic_intent_payload(raw),
        reason=reason,
    )
    native = {
        "id": 1240,
        "body": (
            exact_body.replace("Reason: application accepted", "Reason: earlier invocation")
            if case == "marker-other-decision"
            else exact_body
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    transport: list[str] = []

    def comments(_repository: str, _token: str, path: str) -> tuple[Mapping[str, object], ...]:
        if path.endswith("sort=created&direction=asc"):
            transport.append("first-list")
            return ()
        assert path.endswith("sort=created")
        transport.append("adjacent-list")
        return () if case == "marker-posted" else (native,)

    def github(_repository: str, _token: str, path: str, **kwargs: object) -> object:
        assert case == "marker-posted", "an intervening ACCEPT must block another POST"
        if kwargs.get("method") == "POST":
            assert path == "issues/138/comments"
            assert kwargs.get("payload") == {"body": exact_body}
            transport.append("post")
            return native
        assert path == "issues/comments/1240"
        transport.append("readback")
        return native

    monkeypatch.setattr(effects, "_paged_github_list", comments)
    monkeypatch.setattr(effects, "_github_json", github)
    marker = case != "ordinary-dedup"
    adapter = GitHubEffectAdapter(
        repository,
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="more-implementation-required",
        authorization_revision=_REVISION,
        physical_marker_save=marker,
    )
    if marker:
        monkeypatch.setattr(
            adapter, "_qualified_marker_proof", MaterializationProof("INCOMPLETE"), raising=False
        )
    assert adapter.persist_application_decision(
        decision,
        disposition="ACCEPTED",
        reason=reason,
        request_body=request_body,
        authorization_revision=_REVISION,
        raw_worker_result=raw,
    ) is (case in {"ordinary-dedup", "marker-posted"})
    assert transport == (
        ["first-list", "adjacent-list", "post", "readback"]
        if case == "marker-posted"
        else ["first-list", "adjacent-list"]
    )


@pytest.mark.parametrize(
    "case",
    [
        "retained",
        "missing",
        "changed",
        "observed-without-continuity",
        "observed-with-continuity",
    ],
)
def test_accepted_marker_publication_still_requires_the_shared_binder(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from investment_strategy import issue_comment_bridge as dispatch

    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "executor", "implement-change")
    marker_head = "b" * 40
    evidence = {
        "revision": marker_head,
        "result_kind": "ready",
        "marker_request_comment_id": 789,
        "review_comment_id": 456,
    }
    document = json.loads(_raw(result_kind="ready"))
    document["_native_implementation_delivery"] = evidence
    decision = _protocol_decision()
    decision = replace(
        decision,
        result=replace(decision.result, result=TypedResult(ResultKind.READY, "verified-delivery")),
        successor=Action.REVIEW_IMPLEMENTATION,
        successor_role=role_for(Action.REVIEW_IMPLEMENTATION),
    )
    persisted = effects.render_application_decision_body(
        request_comment_id=_REQUEST_COMMENT_ID,
        request_body="fixture READY ingress",
        authorization_revision=_REVISION,
        decision=decision,
        disposition="ACCEPTED",
        raw_worker_result=json.dumps(document),
        reason="application accepted",
    )
    native = {
        "id": 1240,
        "body": persisted,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    observations: list[str] = []

    def github(_repository: str, _token: str, path: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET"
        if path == "issues/comments/1240":
            return native
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        raise AssertionError(path)

    def bind(_repository: str, _token: str, **kwargs: object) -> dict[str, object] | None:
        record = kwargs["record"]
        assert record == effects.parse_application_decision(persisted)
        assert kwargs["source"] == source
        assert kwargs["current_revision"] == _REVISION
        observations.append("binder")
        if case in {"missing", "observed-without-continuity"}:
            return None
        return {**evidence, "review_comment_id": 999} if case == "changed" else evidence

    monkeypatch.setattr(effects, "_github_json", github)
    monkeypatch.setattr(effects, "_paged_github_list", lambda *_args: (native,))
    monkeypatch.setattr(dispatch, "qualify_retained_implementation_delivery", bind, raising=False)
    adapter = GitHubEffectAdapter(
        repository,
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="ready",
        authorization_revision=_REVISION,
        accepted_intent=True,
    )
    observed = case.startswith("observed-")
    monkeypatch.setattr(adapter, "_delivery_carrier_matches", lambda: not observed)
    monkeypatch.setattr(adapter, "_existing_issue_comment", lambda _body: 999 if observed else None)
    publication = StagedEffect(
        "issue-comment",
        json.dumps({"issue_number": 138, "body": f"ACTION_RESULT\nRevision: {marker_head}"}),
    )

    assert adapter.validate_implementation_delivery(publication) is (
        case in {"retained", "observed-with-continuity"}
    )
    assert observations == ["binder"]


@pytest.mark.parametrize("wrapper", ["standard", "guarded"])
@pytest.mark.parametrize("result_kind", ["more-implementation-required", "ready"])
def test_verified_publication_only_uses_native_delivery_guard(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, result_kind: str
) -> None:
    from investment_strategy import scheduled_agent_merge_acceptance as merge_acceptance

    source = WorkerRequest(138, "executor", "implement-change")
    raw = _raw(
        result_kind=result_kind,
        requested_effects=_implementation_checkpoint_effects(result_kind)[2:],
    )
    applied: list[StagedEffect] = []
    qualified: list[StagedEffect] = []

    def validate(_adapter: GitHubEffectAdapter, effect: StagedEffect) -> bool:
        qualified.append(effect)
        return True

    def forbidden(*_args: object, **_kwargs: object) -> bool:
        pytest.fail("publication must not use the obsolete checkpoint/overlay predicate")

    monkeypatch.setattr(effects, "acquire_current_github_preflight", lambda *_args: _preflight())
    monkeypatch.setattr(
        merge_acceptance, "acquire_current_github_preflight", lambda *_args: _preflight()
    )
    monkeypatch.setattr(GitHubEffectAdapter, "guard", lambda _adapter, _effect: True)
    monkeypatch.setattr(
        GitHubEffectAdapter, "apply", lambda _adapter, effect: applied.append(effect)
    )
    monkeypatch.setattr(
        GitHubEffectAdapter, "observe_postcondition", lambda _adapter, effect: effect in applied
    )
    monkeypatch.setattr(
        GitHubEffectAdapter, "validate_implementation_checkpoint", forbidden, raising=False
    )
    monkeypatch.setattr(
        GitHubEffectAdapter, "validate_implementation_delivery", validate, raising=False
    )
    runner = (
        effects.run_effect_application
        if wrapper == "standard"
        else merge_acceptance.run_guarded_effect_application
    )
    batch, result = runner(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
    )

    assert result.applied, result.reason
    assert qualified == [batch.effects[0]]
    assert applied[0] == batch.effects[0]
    assert len(applied) == 2 and applied[1].kind == "routing-transition"


@pytest.mark.parametrize("wrapper", ["standard", "guarded"])
@pytest.mark.parametrize("result_kind", ["more-implementation-required", "ready"])
def test_fresh_delivery_rejects_legacy_bundled_checkpoint(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, result_kind: str
) -> None:
    from investment_strategy import scheduled_agent_merge_acceptance as merge_acceptance

    source = WorkerRequest(138, "executor", "implement-change")
    raw = _raw(
        result_kind=result_kind,
        requested_effects=_implementation_checkpoint_effects(result_kind),
    )
    applied: list[StagedEffect] = []
    overlay_calls: list[object] = []

    def legacy_overlay(*args: object) -> bool:
        overlay_calls.append(args)
        return True

    monkeypatch.setattr(effects, "acquire_current_github_preflight", lambda *_args: _preflight())
    monkeypatch.setattr(
        merge_acceptance, "acquire_current_github_preflight", lambda *_args: _preflight()
    )
    monkeypatch.setattr(GitHubEffectAdapter, "guard", lambda _adapter, _effect: True)
    monkeypatch.setattr(
        GitHubEffectAdapter, "apply", lambda _adapter, effect: applied.append(effect)
    )
    monkeypatch.setattr(
        GitHubEffectAdapter, "observe_postcondition", lambda _adapter, effect: effect in applied
    )
    monkeypatch.setattr(
        GitHubEffectAdapter, "validate_implementation_checkpoint", legacy_overlay, raising=False
    )
    runner = (
        effects.run_effect_application
        if wrapper == "standard"
        else merge_acceptance.run_guarded_effect_application
    )
    _, result = runner(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
    )

    assert not result.applied
    assert applied == []
    assert overlay_calls == []


def test_marker_only_save_without_qualified_guard_is_rejected() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=_implementation_checkpoint_effects()[:1],
        ),
        source,
    )
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: False,
        apply_effect=lambda _effect: pytest.fail("unqualified marker save was applied"),
        observe_postcondition=lambda _effect: False,
        current_revision=_REVISION,
    )

    assert not result.applied
    assert result.reason == "effect precondition rejected"


@pytest.mark.parametrize(
    "result_kind,requested_effects",
    (
        ("more-implementation-required", []),
        ("ready", []),
        ("ready", _implementation_checkpoint_effects()[:1]),
        ("ready", _implementation_checkpoint_effects()[1:]),
    ),
)
def test_implement_completion_rejects_incomplete_checkpoint_effects(
    result_kind: str,
    requested_effects: list[dict[str, str]],
) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(result_kind=result_kind, requested_effects=requested_effects),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: pytest.fail("incomplete implementation advanced"),
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )

    assert not result.applied
    assert "implementation-checkpoint-incomplete" in result.reason
    assert applied == []


@pytest.mark.parametrize(
    "result_kind,successor",
    (
        ("more-implementation-required", "implement-change"),
        ("ready", "review-implementation"),
    ),
)
def test_historical_completion_derives_successor_after_durable_task_and_checkpoint(
    result_kind: str,
    successor: str,
) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            result_kind=result_kind,
            requested_effects=_implementation_checkpoint_effects(result_kind=result_kind),
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda effect: effect in batch.effects[:2] or effect in applied,
        current_revision=_REVISION,
        accepted_intent=True,
        durable_checkpoint_revision=_REVISION,
    )

    assert result.applied
    assert [effect.kind for effect in applied] == ["issue-comment", "routing-transition"]
    assert applied[-1].derived
    assert json.loads(applied[-1].payload_json) == {
        "issue_number": 138,
        "action": successor,
    }


def test_historical_mixed_manifest_preserves_already_durable_materialization() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    requested_effects = _implementation_checkpoint_effects()
    materialization = json.loads(requested_effects[0]["payload_json"])
    files = materialization["files"]
    assert isinstance(files, list)
    files.append(
        {
            "path": "src/investment_strategy/stage_one.py",
            "blob_sha": "d" * 40,
            "expected_sha": "e" * 40,
        }
    )
    requested_effects[0] = {
        "kind": "github-mutation",
        "payload_json": json.dumps(materialization),
    }
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=requested_effects,
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda effect: effect in batch.effects[:2] or effect in applied,
        current_revision=_REVISION,
        accepted_intent=True,
        durable_checkpoint_revision=_REVISION,
    )

    assert result.applied
    assert [effect.kind for effect in applied] == ["issue-comment", "routing-transition"]


def test_implement_completion_rejects_reordered_or_duplicate_checkpoint_effects() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    effects = _implementation_checkpoint_effects()
    reordered = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=list(reversed(effects)),
        ),
        source,
    )
    duplicated = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=effects + [effects[1]],
        ),
        source,
    )

    for batch in (reordered, duplicated):
        applied: list[StagedEffect] = []
        result = apply_effect_batch(
            batch,
            fresh_preflight=_preflight,
            effect_guard=lambda _effect: pytest.fail("invalid checkpoint advanced"),
            apply_effect=applied.append,
            observe_postcondition=lambda _effect: True,
            current_revision=_REVISION,
            accepted_intent=True,
            durable_checkpoint_revision=_REVISION,
        )
        assert not result.applied
        assert "implementation-checkpoint-incomplete" in result.reason
        assert applied == []


def _complete_checkpoint_body() -> str:
    return "\n".join(
        (
            "SLICE_CHECKPOINT",
            "Workflow: #138",
            f"Change: {_CHANGE}",
            "Action: implement-change",
            "Role: executor",
            "Completed-Tasks: 2.1, 2.2",
            f"Revision: {_REVISION}",
            "Application-Correlation: checkpoint-correlation",
            "Gate-Evidence: exact-head VERIFY",
            "Remaining-Approved-Boundary: continue with Slice 3",
        )
    )


def _checkpoint_effects_with_body(body: str) -> list[dict[str, str]]:
    effects = _implementation_checkpoint_effects()
    effects[1] = {
        "kind": "issue-comment",
        "payload_json": json.dumps({"issue_number": 138, "body": body}),
    }
    return effects


def _apply_completion_effects(
    requested_effects: list[dict[str, str]],
    *,
    accepted_intent: bool = False,
) -> tuple[effects.ApplyResult, list[StagedEffect]]:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(result_kind="more-implementation-required", requested_effects=requested_effects),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        accepted_intent=accepted_intent,
        durable_checkpoint_revision=_REVISION if accepted_intent else None,
    )
    return result, applied


def _invalid_checkpoint_bodies() -> tuple[str, ...]:
    valid = _complete_checkpoint_body()
    return (
        valid.replace("Workflow: #138", "Workflow: #139"),
        valid.replace("Change: simplify-scheduled-agent-control-plane", "Change: other-change"),
        valid.replace("Action: implement-change", "Action: review-implementation"),
        valid.replace(
            "Completed-Tasks: 2.1, 2.2",
            "Completed-Tasks: 2.1, 2.1",
        ),
        valid.replace(
            f"Revision: {_REVISION}",
            f"Revision: {_REVISION}\nRevision: {_REVISION}",
        ),
        valid.replace("Gate-Evidence: exact-head VERIFY", "Gate-Evidence: "),
        valid.replace(
            "Remaining-Approved-Boundary: continue with Slice 3",
            "Remaining-Approved-Boundary: ",
        ),
        valid + "\nUnexpected: value",
    )


@pytest.mark.parametrize("body", _invalid_checkpoint_bodies())
def test_implement_completion_rejects_ambiguous_checkpoint_body(body: str) -> None:
    result, applied = _apply_completion_effects(
        _checkpoint_effects_with_body(body), accepted_intent=True
    )

    assert not result.applied
    assert "implementation-checkpoint-incomplete" in result.reason
    assert applied == []


def test_fresh_implementation_completion_rejects_old_bundle() -> None:
    result, applied = _apply_completion_effects(_implementation_checkpoint_effects())

    assert not result.applied
    assert "implementation-checkpoint-incomplete" in result.reason
    assert applied == []


def test_fresh_implementation_rejects_legacy_multiple_slice_bundle() -> None:
    body = _complete_checkpoint_body().replace(
        "Completed-Tasks: 2.1, 2.2",
        "Completed-Tasks: 2.1, 2.2, 3.1",
    )
    result, applied = _apply_completion_effects(
        _checkpoint_effects_with_body(body),
    )

    assert not result.applied
    assert "implementation-checkpoint-incomplete" in result.reason
    assert applied == []


def test_durable_task_markers_without_checkpoint_do_not_advance() -> None:
    result, applied = _apply_completion_effects(_implementation_checkpoint_effects()[:1])

    assert result.applied
    assert len(applied) == 1
    assert applied[0].kind == "github-mutation"
    assert not applied[0].derived


def test_checkpoint_before_task_does_not_advance() -> None:
    result, applied = _apply_completion_effects(
        list(reversed(_checkpoint_effects_with_body(_complete_checkpoint_body()))),
        accepted_intent=True,
    )

    assert not result.applied
    assert "implementation-checkpoint-incomplete" in result.reason
    assert applied == []


def test_historical_carrier_recovery_preserves_original_checkpoint_effects() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    requested_effects = _implementation_checkpoint_effects()
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=requested_effects,
        ),
        source,
    )
    carrier_plan = make_carrier_plan(
        repository="owner/repo",
        issue_number=138,
        change=_CHANGE,
        action="implement-change",
        authorization_revision=_REVISION,
        operation="pull-request-ready",
        target={"pull_request_number": 178},
        expected={"head_sha": _REVISION},
        requested={"head_sha": _REVISION, "draft": False},
        expected_postcondition={"draft": False},
    )
    first_applied: list[StagedEffect] = []
    first_observed: list[StagedEffect] = []

    def first_apply(effect: StagedEffect) -> None:
        first_applied.append(effect)
        raise CarrierRequired(carrier_plan)

    def first_observe(effect: StagedEffect) -> bool:
        first_observed.append(effect)
        return False

    with pytest.raises(CarrierRequired):
        apply_effect_batch(
            batch,
            fresh_preflight=_preflight,
            effect_guard=lambda _effect: True,
            apply_effect=first_apply,
            observe_postcondition=first_observe,
            current_revision=_REVISION,
            accepted_intent=True,
            defer_issue_comments=True,
        )

    assert [effect.kind for effect in first_applied] == ["github-mutation"]
    assert first_observed and all(effect == batch.effects[0] for effect in first_observed)

    second_applied: list[StagedEffect] = []

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=second_applied.append,
        observe_postcondition=lambda effect: effect == batch.effects[0] or effect in second_applied,
        current_revision=_REVISION,
        accepted_intent=True,
        durable_checkpoint_revision=_REVISION,
    )

    assert result.applied
    assert [effect.kind for effect in second_applied] == [
        "issue-comment",
        "issue-comment",
        "routing-transition",
    ]


def test_historical_checkpoint_already_durable_is_not_replayed() -> None:
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=_checkpoint_effects_with_body(_complete_checkpoint_body()),
        ),
        WorkerRequest(138, "executor", "implement-change"),
    )
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: pytest.fail("durable historical effect guarded again"),
        apply_effect=lambda _effect: pytest.fail("durable historical effect replayed"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        accepted_intent=True,
        durable_checkpoint_revision=_REVISION,
    )

    assert result.applied
    assert result.reason == "already-durable"


def test_terminal_result_derives_closed_terminal_effect() -> None:
    source = WorkerRequest(138, "lead", "finalize-archive")
    batch = parse_effect_batch(
        _raw(
            action="finalize-archive",
            role="lead",
            result_kind="lifecycle-complete",
            change=_CHANGE,
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(action="finalize-archive"),
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )

    assert result.applied
    assert len(applied) == 1
    assert applied[0].kind == "terminal-transition"
    assert json.loads(applied[0].payload_json) == {
        "issue_number": 138,
        "expected_change": _CHANGE,
    }


def test_worker_cannot_submit_transition_authority() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    worker_route = {
        "kind": "routing-transition",
        "payload_json": json.dumps({"issue_number": 138, "action": "finalize-archive"}),
    }
    batch = parse_effect_batch(
        _raw(requested_effects=[worker_route]),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: pytest.fail("worker transition reached effect guard"),
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )
    assert not result.applied
    assert "worker-transition-effect" in result.reason
    assert applied == []


def test_active_formal_route_rejects_connector_authored_direct_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", "implement-change")
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    connector_comment = {
        "id": 1001,
        "body": (
            "ACTION_RESULT\n"
            "Workflow: #138\n"
            f"Change: {_CHANGE}\n"
            "Action: implement-change\n"
            "Role: executor\n"
            "Result: SPEC_BLOCKER\n"
        ),
        "user": {"login": "royhsu-work"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        if path == "issues/138":
            return issue
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [connector_comment]
        raise AssertionError(f"unexpected GitHub call: {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps({"issue_number": 138, "action": "resolve-question"}),
        derived=True,
    )

    assert not adapter.guard(effect)


def test_active_terminal_rejects_connector_authored_premature_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "lead", "finalize-archive")
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:lead"},
            {"name": "action:finalize-archive"},
        ],
    }
    connector_comment = {
        "id": 1002,
        "body": (
            "ACTION_RESULT\n"
            "Workflow: #138\n"
            f"Change: {_CHANGE}\n"
            "Action: finalize-archive\n"
            "Role: lead\n"
            "Result: LIFECYCLE_COMPLETE\n"
        ),
        "user": {"login": "royhsu-work"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        if path == "issues/138":
            return issue
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [connector_comment]
        raise AssertionError(f"unexpected GitHub call: {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="terminal-transition",
        payload_json=json.dumps({"issue_number": 138, "expected_change": _CHANGE}),
        derived=True,
    )

    assert not adapter.guard(effect)


def test_repository_actions_formal_transition_is_qualified_after_comment_postcondition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", "implement-change")
    issue: dict[str, object] = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="spec-blocker",
        request_comment_id=_REQUEST_COMMENT_ID,
        current_revision=_REVISION,
    )
    body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: SPEC_BLOCKER\n"
        f"Revision: {_REVISION}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        f"Application-Correlation: {correlation}\n"
        "Repository-derived successor: Lead / resolve-question\n"
        "Evidence: application postcondition\n"
    )
    actions_comment = {
        "id": 1003,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    patches: list[dict[str, object]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            if method == "PATCH":
                assert isinstance(payload, dict)
                patches.append(payload)
                labels = payload.get("labels")
                assert isinstance(labels, list)
                issue["labels"] = [{"name": label} for label in labels]
            return json.loads(json.dumps(issue))
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [actions_comment]
        if path == "issues/138/timeline?per_page=100&page=1":
            return [{"id": 1003, "event": "commented", "created_at": "2026-09-08T01:00:00Z"}]
        if path == "issues/138/comments" and method == "POST":
            return actions_comment
        if path == "issues/comments/1003":
            return actions_comment
        raise AssertionError(f"unexpected GitHub call: {method} {path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    requested = {
        "kind": "issue-comment",
        "payload_json": json.dumps({"issue_number": 138, "body": body}),
    }
    batch = parse_effect_batch(
        _raw(result_kind="spec-blocker", requested_effects=[requested]),
        source,
    )

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=adapter.guard,
        apply_effect=adapter.apply,
        observe_postcondition=adapter.observe_postcondition,
        current_revision=_REVISION,
    )

    assert result.applied
    assert patches == [{"labels": ["action:resolve-question"]}]


def test_fresh_adapter_reconstructs_durable_formal_binding_without_local_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", "implement-change")
    issue: dict[str, object] = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="spec-blocker",
        request_comment_id=_REQUEST_COMMENT_ID,
        current_revision=_REVISION,
    )
    body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: SPEC_BLOCKER\n"
        f"Revision: {_REVISION}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        f"Application-Correlation: {correlation}\n"
        "Repository-derived successor: Lead / resolve-question\n"
        "Evidence: exact durable postcondition\n"
    )
    durable_comments: list[dict[str, object]] = []
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((path, method))
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            if method == "PATCH":
                assert isinstance(payload, dict)
                labels = payload.get("labels")
                assert isinstance(labels, list)
                issue["labels"] = [{"name": label} for label in labels]
            return json.loads(json.dumps(issue))
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return durable_comments
        if path == "issues/138/timeline?per_page=100&page=1":
            return [{"id": 1003, "event": "commented", "created_at": "2026-09-08T01:00:00Z"}]
        if path == "issues/138/comments" and method == "POST":
            comment = {
                "id": 1003,
                "body": body,
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
            }
            durable_comments.append(comment)
            return comment
        if path == "issues/comments/1003":
            return durable_comments[0]
        raise AssertionError(f"unexpected GitHub call: {method} {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    first_adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    batch = parse_effect_batch(
        _raw(
            result_kind="spec-blocker",
            requested_effects=[
                {
                    "kind": "issue-comment",
                    "payload_json": json.dumps({"issue_number": 138, "body": body}),
                }
            ],
        ),
        source,
    )
    first_result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=first_adapter.guard,
        apply_effect=first_adapter.apply,
        observe_postcondition=first_adapter.observe_postcondition,
        current_revision=_REVISION,
    )
    assert first_result.applied
    assert len(durable_comments) == 1
    assert not hasattr(first_adapter, "_formal_evidence_observed")

    issue["labels"] = [
        {"name": "agent:executor"},
        {"name": "action:implement-change"},
    ]
    fresh_adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    derived = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps(
            {"issue_number": 138, "action": "resolve-question"},
            sort_keys=True,
        ),
        derived=True,
    )

    assert fresh_adapter.guard(derived)
    assert calls.count(("issues/138/comments?per_page=100&sort=created&direction=desc", "GET")) >= 2
    assert calls.count(("issues/138/comments", "POST")) == 1


def test_application_bindings_are_collision_resistant_and_do_not_alias_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", "implement-change")
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    first_id = _REQUEST_COMMENT_ID
    second_id = first_id + 1
    first_correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="spec-blocker",
        current_revision=_REVISION,
        request_comment_id=first_id,
    )
    second_correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="spec-blocker",
        current_revision=_REVISION,
        request_comment_id=second_id,
    )
    assert first_correlation != second_correlation
    body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: SPEC_BLOCKER\n"
        f"Revision: {_REVISION}\n"
        f"Application-Correlation: {first_correlation}\n"
        "Evidence-Ref: issuecomment-first\n"
    )
    actions_comment = {
        "id": 1005,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        **_kwargs: object,
    ) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            return issue
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [actions_comment]
        if path == "issues/138/timeline?per_page=100&page=1":
            return [{"id": 1005, "event": "commented", "created_at": "2026-09-08T01:00:00Z"}]
        raise AssertionError(f"unexpected GitHub call: {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="spec-blocker",
        request_comment_id=second_id,
    )
    effect = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps(
            {"issue_number": 138, "action": "resolve-question"},
            sort_keys=True,
        ),
        derived=True,
    )

    assert not adapter.guard(effect)
    actions_comment["body"] = body.replace(
        f"Application-Correlation: {first_correlation}\n",
        f"Evidence-Ref: {second_correlation}\n",
    )
    assert not adapter.guard(effect)


def test_known_effect_guard_rejection_exposes_same_evaluation_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        **_kwargs: object,
    ) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            return issue
        if path == "pulls/178":
            return {}
        raise AssertionError(f"unexpected GitHub call: {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-ready",
                "number": 178,
                "expected_head_sha": "b" * 40,
            }
        ),
    )
    batch = parse_effect_batch(
        _raw(
            result_kind="spec-blocker",
            requested_effects=[{"kind": effect.kind, "payload_json": effect.payload_json}],
        ),
        source,
    )
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=adapter.guard,
        apply_effect=lambda _effect: pytest.fail("rejected effect mutated"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        effect_rejection=adapter.effect_rejection,
    )

    assert not result.applied
    assert result.rejection is not None
    assert result.rejection.classification.value == "effect-precondition-unsatisfied"
    assert result.rejection.observed == effect.payload_json


def test_change_unset_preactivation_route_remains_compatible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issue = {
        "number": 138,
        "state": "open",
        "body": "Change: unset\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:lead"},
            {"name": "action:propose-change"},
        ],
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        if path == "issues/138":
            return issue
        raise AssertionError(f"unexpected GitHub call: {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        WorkerRequest(138, "lead", "propose-change"),
        authorized_change="unset",
    )
    effect = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps({"issue_number": 138, "action": "explore-change"}),
        derived=True,
    )

    assert adapter.guard(effect)


def test_stale_or_unqualified_source_fails_closed() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(_raw(), source)
    stale = _preflight(action="review-implementation")
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: stale,
        effect_guard=lambda _effect: True,
        apply_effect=lambda _effect: pytest.fail("stale source mutated"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )
    assert not result.applied

    unqualified = _preflight(human_authorized=False)
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: unqualified,
        effect_guard=lambda _effect: True,
        apply_effect=lambda _effect: pytest.fail("unqualified source mutated"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )
    assert not result.applied


def test_effect_contract_has_explicit_merge_actions_and_no_content_mutation() -> None:
    merge_ops = allowed_github_mutation_operations("executor", "merge-implementation-pr")
    archive_ops = allowed_github_mutation_operations("executor", "merge-archive-pr")
    assert merge_ops == frozenset({"pull-request-merge", "ref-delete"})
    assert archive_ops == merge_ops
    assert all(not operation.startswith("contents-") for operation in merge_ops)
    with pytest.raises(ValueError):
        allowed_github_mutation_operations("executor", "merge-pr")


def test_supported_effect_guard_rejects_content_and_routing_label_mutation() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    content = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "contents-upsert",
                "path": "README.md",
            }
        ),
    )
    assert not supported_effect_guard(source, content)

    label = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "issue-label-add",
                "label": "action:merge-archive-pr",
            }
        ),
    )
    assert not supported_effect_guard(source, label)


@pytest.mark.parametrize("label", ("human:approved", "intake:approved"))
def test_worker_cannot_mutate_reserved_authority_labels(label: str) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "issue-label-add",
                "label": label,
            }
        ),
    )

    assert not supported_effect_guard(source, effect)


@pytest.mark.parametrize("readback_only", [False, True])
def test_merged_carrier_merge_is_idempotent_without_put(
    monkeypatch: pytest.MonkeyPatch,
    readback_only: bool,
) -> None:
    change = "prevent-native-closing-bypass"
    source = WorkerRequest(159, "executor", "merge-implementation-pr")
    expected_head = "b" * 40
    pr = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "body": "Implementation\n\nRefs #159\n",
        "head": {
            "ref": f"agent/{change}",
            "sha": expected_head,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "main",
            "repo": {"full_name": "owner/repo"},
        },
        "merge_commit_sha": "c" * 40,
        "merged_at": "2026-08-27T06:00:00Z",
    }
    issue = {
        "number": 159,
        "state": "open",
        "body": f"Change: {change}",
        "labels": [{"name": "action:merge-implementation-pr"}],
        "created_at": "2026-08-27T05:00:00Z",
        "closed_at": None,
    }
    calls: list[tuple[str, str]] = []
    correlation = formal_application_correlation(
        source,
        change=change,
        result_kind="merged",
        request_comment_id=_REQUEST_COMMENT_ID,
        current_revision=_REVISION,
    )
    formal_body = (
        "MERGE_RESULT\n"
        "Workflow: #159\n"
        f"Change: {change}\n"
        "Action: merge-implementation-pr\n"
        "Role: executor\n"
        "Result: MERGED\n"
        f"Revision: {expected_head}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        f"Application-Correlation: {correlation}\n"
        "Repository-derived successor: Lead / finalize-change\n"
        "Evidence: carrier recovery formal transition qualification"
    )
    actions_comment = {
        "id": 992,
        "body": formal_body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((path, method))
        if path == "issues/159/comments?per_page=100&sort=created&direction=desc":
            return [actions_comment]
        if path == "issues/159/timeline?per_page=100&page=1":
            return [{"id": 992, "event": "commented", "created_at": "2026-08-27T05:30:00Z"}]
        if path == "issues/159/comments" and method == "POST":
            return actions_comment
        if path == "issues/comments/992":
            return actions_comment
        if path == "issues/159" and method == "PATCH":
            labels = payload["labels"] if isinstance(payload, dict) else []
            issue["labels"] = [{"name": name} for name in labels]
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        return issue

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=change,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="merged",
    )
    monkeypatch.setattr(adapter, "_source_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_current_issue", lambda: issue)
    monkeypatch.setattr(
        adapter,
        "_source_pull_request",
        lambda _number, *, require_open, require_settled_review: pr,
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 159,
                "operation": "pull-request-merge",
                "number": 167,
                "expected_head_sha": expected_head,
                "merge_method": "merge",
                **({"readback_only": True} if readback_only else {}),
            }
        ),
    )
    formal_effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 159, "body": formal_body}),
    )
    raw = json.dumps(
        {
            "issue_number": 159,
            "role": "executor",
            "action": "merge-implementation-pr",
            "change": change,
            "result_kind": "merged",
            "result_content": "MERGE_RESULT",
            "requested_effects": [
                {"kind": effect.kind, "payload_json": effect.payload_json},
                {"kind": formal_effect.kind, "payload_json": formal_effect.payload_json},
            ],
        }
    )
    batch = parse_effect_batch(raw, source)
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(
            issue_number=159,
            action="merge-implementation-pr",
            change=change,
        ),
        effect_guard=adapter.guard,
        apply_effect=adapter.apply,
        observe_postcondition=adapter.observe_postcondition,
        current_revision=_REVISION,
    )
    assert result.applied
    assert not any(path.endswith("/merge") and method == "PUT" for path, method in calls)


def test_issue_comment_reuses_existing_bot_comment_without_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    body = (
        "ARCHIVE_REQUEST\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: finalize-change\n"
        f"Revision: {_REVISION}"
    )
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "labels": [{"name": "action:finalize-change"}],
    }
    existing = {
        "id": 991,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((api_path, method))
        if api_path == "issues/138":
            return issue
        if api_path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [existing]
        if api_path == "issues/comments/991":
            return existing
        if method == "POST":
            raise AssertionError("replayed issue comment must not be created")
        raise AssertionError(f"unexpected GitHub call: {method} {api_path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 138, "body": body}),
    )

    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)

    assert calls == [
        ("issues/138/comments?per_page=100&sort=created&direction=desc", "GET"),
        ("issues/138/comments?per_page=100&sort=created&direction=desc", "GET"),
        ("issues/comments/991", "GET"),
    ]


def test_issue_comment_does_not_reuse_connector_authored_formal_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    body = "ACTION_RESULT\nResult: ARCHIVE_READY"
    connector_comment = {
        "id": 991,
        "body": body,
        "user": {"login": "royhsu-work"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    actions_comment = {
        "id": 992,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del payload
        calls.append((api_path, method))
        if api_path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [connector_comment]
        if api_path == "issues/138/comments" and method == "POST":
            return actions_comment
        if api_path == "issues/comments/992":
            return actions_comment
        raise AssertionError(f"unexpected GitHub call: {method} {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 138, "body": body}),
    )

    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)

    assert calls == [
        ("issues/138/comments?per_page=100&sort=created&direction=desc", "GET"),
        ("issues/138/comments?per_page=100&sort=created&direction=desc", "GET"),
        ("issues/138/comments", "POST"),
        ("issues/comments/992", "GET"),
    ]


def test_empty_github_api_path_uses_repository_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    urls: list[str] = []

    class FakeResponse:
        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"default_branch":"main"}'

    def fake_urlopen(request: object, timeout: int) -> FakeResponse:
        assert timeout == 30
        url = getattr(request, "full_url", None)
        assert isinstance(url, str)
        urls.append(url)
        return FakeResponse()

    monkeypatch.setattr(effects, "urlopen", fake_urlopen)

    assert effects._github_json("owner/repo", "token", "") == {"default_branch": "main"}
    assert urls == ["https://api.github.com/repos/owner/repo"]


def test_transient_504_retries_only_idempotent_github_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[str] = []
    delays: list[float] = []

    def urlopen(request: Request, *, timeout: int) -> BytesIO:
        assert timeout == 30
        assert request.get_method() == "GET"
        attempts.append(request.full_url)
        if len(attempts) < 3:
            raise HTTPError(attempts[-1], 504, "Gateway Timeout", Message(), None)
        return BytesIO(b'{"state":"open"}')

    monkeypatch.setattr(effects, "urlopen", urlopen)
    monkeypatch.setattr(effects.time, "sleep", delays.append)

    assert effects._github_json("owner/repo", "token", "pulls/418") == {"state": "open"}
    assert attempts == ["https://api.github.com/repos/owner/repo/pulls/418"] * 3
    assert delays == [0.25, 0.5]


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_github_write_http_504_is_never_retried(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    attempts: list[str] = []

    def urlopen(request: Request, *, timeout: int) -> BytesIO:
        assert timeout == 30
        attempts.append(request.get_method())
        raise HTTPError("github-api", 504, "Gateway Timeout", Message(), None)

    monkeypatch.setattr(effects, "urlopen", urlopen)
    monkeypatch.setattr(
        effects.time, "sleep", lambda *_args: pytest.fail("mutation must not retry")
    )

    with pytest.raises(HTTPError, match="504"):
        effects._github_json("owner/repo", "token", "issues/322", method=method)
    assert attempts == [method]


@pytest.mark.parametrize("status", [404, 403, 504])
def test_github_get_http_failure_remains_fail_closed(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    calls = 0

    def urlopen(_request: object, *, timeout: int) -> BytesIO:
        nonlocal calls
        assert timeout == 30
        calls += 1
        raise HTTPError("github-api", status, "service failure", Message(), None)

    monkeypatch.setattr(effects, "urlopen", urlopen)
    monkeypatch.setattr(effects.time, "sleep", lambda *_args: None)

    with pytest.raises(HTTPError):
        effects._github_json("owner/repo", "token", "issues/322/timeline")
    assert calls == (3 if status == 504 else 1)


def test_transition_validator_is_not_a_runtime_dependency() -> None:
    source = inspect.getsource(apply_effect_batch)
    assert "topology" not in source
    assert "workflow_text" not in source


def test_routing_transition_replaces_all_routing_labels_atomically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "executor", "implement-change")
    issue: dict[str, object] = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
            {"name": "human:notified"},
            {"name": "priority"},
        ],
    }
    patches: list[dict[str, object]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: dict[str, object] | None = None,
        **_kwargs: object,
    ) -> object:
        if api_path == "issues/138" and method == "GET":
            return json.loads(json.dumps(issue))
        if api_path == "issues/138" and method == "PATCH":
            assert payload is not None
            labels = payload.get("labels")
            assert isinstance(labels, list)
            patches.append(payload)
            issue["labels"] = [{"name": name} for name in labels]
            return json.loads(json.dumps(issue))
        raise AssertionError(f"unexpected GitHub call: {method} {api_path} {payload!r}")

    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_effects._github_json",
        fake_github_json,
    )
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps({"issue_number": 138, "action": "resolve-question"}),
        derived=True,
    )

    adapter.apply(effect)

    assert patches == [
        {
            "labels": ["human:notified", "priority", "action:resolve-question"],
        }
    ]
    assert adapter.observe_postcondition(effect)


def test_terminal_transition_closes_and_clears_routing_atomically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-archive")
    issue: dict[str, object] = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:lead"},
            {"name": "action:finalize-archive"},
            {"name": "human:notified"},
        ],
    }
    patches: list[dict[str, object]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: dict[str, object] | None = None,
        **_kwargs: object,
    ) -> object:
        if api_path == "issues/138" and method == "GET":
            return json.loads(json.dumps(issue))
        if api_path == "issues/138" and method == "PATCH":
            assert payload is not None
            state = payload.get("state")
            labels = payload.get("labels")
            assert state == "closed"
            assert isinstance(labels, list)
            patches.append(payload)
            issue["state"] = state
            issue["labels"] = [{"name": name} for name in labels]
            return json.loads(json.dumps(issue))
        raise AssertionError(f"unexpected GitHub call: {method} {api_path} {payload!r}")

    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_effects._github_json",
        fake_github_json,
    )
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="terminal-transition",
        payload_json=json.dumps({"issue_number": 138, "expected_change": _CHANGE}),
        derived=True,
    )

    adapter.apply(effect)

    assert patches == [{"state": "closed", "labels": ["human:notified"]}]
    assert adapter.observe_postcondition(effect)


@pytest.mark.parametrize(
    ("formal_case", "expected"),
    [
        ("qualified", True),
        ("close-first", True),
        ("close-first-same-second", True),
        ("remove-first-same-second", True),
        ("result-close-same-second", False),
        ("result-removal-same-second", False),
        ("close-before-result", False),
        ("removal-before-result", False),
        ("close-only", True),
        ("empty-timeline-event", False),
        ("missing-timeline-event", False),
        ("null-timeline-event", False),
        ("unrelated-timeline-event", True),
        ("malformed-timeline-page", False),
        ("malformed-comments-page", False),
        ("missing-close", False),
        ("duplicate-close", False),
        ("reopened", False),
        ("relabeled", False),
        ("residual-role-route", False),
        ("wrong-change", False),
        ("wrong-provenance", False),
        ("missing", False),
        ("wrong-request", False),
        ("wrong-removal", False),
        ("duplicate-removal", False),
    ],
)
def test_accepted_terminal_postcondition_reobserves_after_process_restart(
    monkeypatch: pytest.MonkeyPatch,
    formal_case: str,
    expected: bool,
) -> None:
    """RED: a durable accepted terminal needs source proof, not a local receipt.

    A fresh adapter has no _terminal_transitions cache. Terminal recovery
    must use native formal/timeline evidence, and an unrelated closure or
    wrong accepted correlation must not be attributed to this request.
    """
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-archive")
    correct_correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="lifecycle-complete",
        request_comment_id=_REQUEST_COMMENT_ID,
        current_revision=_REVISION,
    )
    observed_correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="lifecycle-complete",
        request_comment_id=(
            _REQUEST_COMMENT_ID + 1 if formal_case == "wrong-request" else _REQUEST_COMMENT_ID
        ),
        current_revision=_REVISION,
    )
    formal_comment = {
        "id": 992,
        "body": (
            "ACTION_RESULT\n"
            "Workflow: #138\n"
            f"Change: {_CHANGE}\n"
            "Action: finalize-archive\n"
            "Role: lead\n"
            "Result: LIFECYCLE_COMPLETE\n"
            f"Revision: {_REVISION}\n"
            f"Default-Branch-Revision: {_REVISION}\n"
            f"Application-Correlation: {observed_correlation}\n"
            "Repository-derived successor: terminal\n"
            "Evidence: qualified final archive result"
        ),
        "created_at": "2026-09-03T01:00:00Z",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    issue: dict[str, object] = {
        "number": 138,
        "state": "closed",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": "2026-09-03T01:03:00Z",
        "labels": [{"name": "human:notified"}],
    }
    timeline: list[dict[str, object]] = [
        {"id": 992, "event": "commented", "created_at": "2026-09-03T01:00:00Z"},
        {
            "id": 993,
            "event": "unlabeled",
            "label": {"name": "action:finalize-archive"},
            "created_at": "2026-09-03T01:01:00Z",
        },
        {"id": 994, "event": "closed", "created_at": "2026-09-03T01:03:00Z"},
    ]
    if formal_case == "close-first":
        timeline[1]["created_at"] = "2026-09-03T01:04:00Z"
    elif formal_case == "close-first-same-second":
        timeline[1]["created_at"] = timeline[2]["created_at"]
        timeline[1]["id"] = 995
    elif formal_case == "remove-first-same-second":
        timeline[1]["created_at"] = timeline[2]["created_at"]
    elif formal_case == "result-close-same-second":
        timeline[2]["created_at"] = timeline[0]["created_at"]
    elif formal_case == "result-removal-same-second":
        timeline[1]["created_at"] = timeline[0]["created_at"]
    elif formal_case == "close-before-result":
        timeline[2]["created_at"] = "2026-09-03T00:59:59Z"
    elif formal_case == "removal-before-result":
        timeline[1]["created_at"] = "2026-09-03T00:59:59Z"
    elif formal_case == "wrong-removal":
        timeline[1]["label"] = {"name": "action:implement-change"}
    elif formal_case == "duplicate-removal":
        timeline.append({**timeline[1], "id": 995})
    elif formal_case == "close-only":
        del timeline[1]
    elif formal_case == "empty-timeline-event":
        timeline[1] = {}
    elif formal_case in {"missing-timeline-event", "null-timeline-event"}:
        timeline[1]["label"] = {"name": "action:implement-change"}
        if formal_case == "missing-timeline-event":
            del timeline[1]["event"]
        else:
            timeline[1]["event"] = None
    elif formal_case == "unrelated-timeline-event":
        timeline[1] = {**timeline[1], "event": "assigned"}
        del timeline[1]["label"]
    elif formal_case == "missing-close":
        timeline.pop()
    elif formal_case == "duplicate-close":
        timeline.append({**timeline[2], "id": 995})
    elif formal_case == "reopened":
        timeline.append({"id": 995, "event": "reopened", "created_at": "2026-09-03T01:04:00Z"})
    elif formal_case == "relabeled":
        timeline.append({**timeline[1], "id": 995, "event": "labeled"})
    elif formal_case == "residual-role-route":
        issue["labels"] = [{"name": "agent:lead"}]
    elif formal_case == "wrong-change":
        issue["body"] = "Change: unrelated-change\n"
    elif formal_case == "wrong-provenance":
        formal_comment["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    observed_reads: list[str] = []

    def read(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        **_kwargs: object,
    ) -> object:
        assert method == "GET", "read-only recovery must not retry terminal PATCH"
        observed_reads.append(api_path)
        if api_path == "issues/138":
            return issue
        if api_path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            if formal_case == "malformed-comments-page":
                return [formal_comment, None]
            return [] if formal_case == "missing" else [formal_comment]
        if api_path == "issues/138/timeline?per_page=100&page=1":
            if formal_case == "malformed-timeline-page":
                return [timeline[0], timeline[2], None]
            return timeline
        raise AssertionError(f"unexpected recovery read: {api_path}")

    monkeypatch.setattr(effects, "_github_json", read)
    fresh = GitHubEffectAdapter(
        repository,
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="lifecycle-complete",
        request_comment_id=_REQUEST_COMMENT_ID,
        accepted_intent=True,
    )
    effect = StagedEffect(
        "terminal-transition",
        json.dumps({"issue_number": 138, "expected_change": _CHANGE}),
        derived=True,
    )
    assert (observed_correlation == correct_correlation) is (formal_case != "wrong-request")
    assert fresh.observe_postcondition(effect) is expected
    assert observed_reads


def test_github_adapter_binds_pr_and_ref_targets_to_authorized_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "executor", "implement-change")
    head_sha = "b" * 40
    default_sha = "a" * 40
    canonical_branch = f"agent/{_CHANGE}"
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": None,
        "labels": [{"name": "agent:executor"}, {"name": "action:implement-change"}],
    }

    def pull_request(number: int, branch: str) -> dict[str, object]:
        return {
            "number": number,
            "state": "open",
            "merged": False,
            "body": "Implementation\n\nRefs #138\n",
            "head": {
                "ref": branch,
                "sha": head_sha,
                "repo": {"full_name": repository},
            },
            "base": {
                "ref": "main",
                "sha": default_sha,
                "repo": {"full_name": repository},
            },
        }

    correct_pr_payload = pull_request(178, canonical_branch)
    foreign_pr_payload = pull_request(167, "agent/other-change")

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        if api_path == "issues/138":
            return issue
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": default_sha}}
        if api_path == "pulls/178":
            return correct_pr_payload
        if api_path == "pulls/167":
            return foreign_pr_payload
        if api_path.startswith("pulls?state=closed&"):
            return []
        if api_path.startswith("pulls?state=open&"):
            return [correct_pr_payload]
        if api_path.startswith("pulls?state=all&head="):
            return [foreign_pr_payload] if "other-change" in api_path else [correct_pr_payload]
        if api_path.startswith("pulls/178/files?"):
            return [{"filename": f"openspec/changes/{_CHANGE}/tasks.md"}]
        if api_path.startswith("pulls/167/files?"):
            return [{"filename": "openspec/changes/other-change/tasks.md"}]
        if api_path == f"git/ref/heads/{canonical_branch}":
            return {"object": {"sha": head_sha}}
        if api_path.startswith(f"compare/{default_sha}...{head_sha}"):
            return {"status": "ahead", "behind_by": 0}
        raise AssertionError(f"unexpected GitHub read: {api_path}")

    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_effects._github_json",
        fake_github_json,
    )
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    correct_pr = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 178,
                "expected_head_sha": head_sha,
                "fields": {"title": "updated"},
            }
        ),
    )
    foreign_pr = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 167,
                "expected_head_sha": head_sha,
                "fields": {"title": "updated"},
            }
        ),
    )
    assert adapter.guard(correct_pr)
    assert not adapter.guard(foreign_pr)

    issue["labels"] = [
        {"name": "agent:executor"},
        {"name": "action:merge-implementation-pr"},
    ]
    merge_source = WorkerRequest(138, "executor", "merge-implementation-pr")
    ref_adapter = GitHubEffectAdapter(
        repository,
        "token",
        merge_source,
        authorized_change=_CHANGE,
    )
    correct_ref = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "ref-delete",
                "ref": "refs/heads/agent/simplify-scheduled-agent-control-plane",
                "expected_sha": head_sha,
            }
        ),
    )
    foreign_ref = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "ref-delete",
                "ref": "refs/heads/agent/other-change",
                "expected_sha": head_sha,
            }
        ),
    )

    assert ref_adapter.guard(correct_ref)
    assert not ref_adapter.guard(foreign_ref)


@pytest.mark.parametrize("action", ["merge-implementation-pr", "merge-archive-pr"])
@pytest.mark.parametrize(
    ("inventory", "expected"),
    [
        ("single", True),
        ("duplicate", False),
        ("malformed", False),
        ("incomplete-page", False),
        ("second-page", True),
    ],
)
def test_ref_delete_pr_inventory_uses_one_complete_page_reader(
    monkeypatch: pytest.MonkeyPatch, action: str, inventory: str, expected: bool
) -> None:
    """Distinct merge proofs share complete bounded PR discovery, never partial evidence."""

    branch = (
        f"agent/{_CHANGE}" if action == "merge-implementation-pr" else f"agent/archive-{_CHANGE}"
    )
    ref = f"refs/heads/{branch}"
    reads: list[str] = []

    def native_read(_repository: str, _token: str, path: str) -> object:
        reads.append(path)
        if path.startswith("pulls?state=all&head="):
            assert "&base=main&per_page=100&page=" in path
            assert inventory in {
                "single",
                "duplicate",
                "malformed",
                "incomplete-page",
                "second-page",
            }
            if path.endswith("page=1"):
                if inventory == "single":
                    return [{"number": 7}]
                if inventory == "duplicate":
                    return [{"number": 7}, {"number": 7}]
                if inventory == "malformed":
                    return [{"number": 7}, None]
                return [{"number": 0} for _ in range(100)]
            assert path.endswith("page=2")
            if inventory == "second-page":
                return [{"number": 7}]
            assert inventory == "incomplete-page"
            return None
        if path == "pulls/7":
            return {"merge_commit_sha": _REVISION}
        raise AssertionError(f"unexpected GitHub read: {path}")

    monkeypatch.setattr(effects, "_github_json", native_read)
    monkeypatch.setattr(
        effects,
        "qualify_implementation_carrier",
        lambda **_kwargs: SimpleNamespace(
            qualified=True,
            disposition="HISTORICAL_MERGED",
            branch=branch,
            head_sha=_REVISION,
        ),
    )
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        WorkerRequest(138, "executor", action),
        authorized_change=_CHANGE,
        current_revision=_REVISION,
    )
    monkeypatch.setattr(adapter, "_default_branch_revision", lambda _branch: _REVISION)
    monkeypatch.setattr(adapter, "_pull_request_matches_source", lambda *_a, **_k: True)
    monkeypatch.setattr(adapter, "_historical_merged_pr", lambda *_a: True)
    monkeypatch.setattr(adapter, "_merge_commit_is_in_current_default", lambda *_a: True)
    observation = cast(GitHubIssueObservation, SimpleNamespace(change=_CHANGE))

    if action == "merge-implementation-pr":
        proven = adapter._implementation_ref_matches_source(
            ref, _REVISION, observation, "main", require_merged=True
        )
    else:
        proven = adapter._archive_ref_matches_merged_source(ref, _REVISION, observation, "main")
    assert proven is expected
    assert any(path.endswith("page=2") for path in reads) is (
        inventory in {"incomplete-page", "second-page"}
    )


@pytest.mark.parametrize(
    ("action", "ref", "proof_method"),
    (
        (
            "merge-implementation-pr",
            f"refs/heads/agent/{_CHANGE}",
            "_implementation_ref_matches_source",
        ),
        (
            "merge-archive-pr",
            f"refs/heads/agent/archive-{_CHANGE}",
            "_archive_ref_matches_merged_source",
        ),
    ),
)
def test_ref_delete_accepts_proven_auto_deleted_merge_carrier(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    ref: str,
    proof_method: str,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", action)
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": f"action:{action}"},
        ],
    }
    expected_sha = "b" * 40
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "ref-delete",
                "ref": ref,
                "expected_sha": expected_sha,
            }
        ),
    )
    proof_calls: list[bool] = []

    def merged_ref_proof(*_args: object, **kwargs: object) -> bool:
        proof_calls.append(bool(kwargs.get("require_merged", False)))
        return True

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        if api_path == f"issues/{source.issue_number}":
            return issue
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if api_path == ref:
            return None
        if api_path == f"git/ref/heads/{ref.removeprefix('refs/heads/')}":
            return None
        raise AssertionError(f"unexpected GitHub read: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
    )
    monkeypatch.setattr(adapter, proof_method, merged_ref_proof)

    assert adapter.guard(effect)
    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)
    assert proof_calls
    if action == "merge-implementation-pr":
        assert True in proof_calls


def test_ref_delete_keeps_unproven_absent_carrier_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = WorkerRequest(138, "executor", "merge-implementation-pr")
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-03T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:merge-implementation-pr"},
        ],
    }
    expected_sha = "b" * 40
    ref = f"refs/heads/agent/{_CHANGE}"
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "ref-delete",
                "ref": ref,
                "expected_sha": expected_sha,
            }
        ),
    )

    def implementation_ref_proof(*_args: object, **kwargs: object) -> bool:
        return not bool(kwargs.get("require_merged", False))

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        if api_path == f"issues/{source.issue_number}":
            return issue
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if api_path == f"git/ref/heads/agent/{_CHANGE}":
            return None
        raise AssertionError(f"unexpected GitHub read: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
    )
    monkeypatch.setattr(
        adapter,
        "_implementation_ref_matches_source",
        implementation_ref_proof,
    )

    assert not adapter.guard(effect)


def test_stale_continuation_base_is_only_admissible_to_update_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    issue_number = 229
    change = "qualify-active-formal-consequences"
    source = WorkerRequest(issue_number, "executor", "implement-change")
    default_sha = "a" * 40
    stale_base_sha = "b" * 40
    head_sha = "c" * 40
    historical_head = "d" * 40
    merge_sha = "e" * 40
    branch = f"agent/{change}-continuation-232"
    canonical = f"agent/{change}"
    issue = {
        "number": issue_number,
        "state": "open",
        "body": f"Change: {change}\n",
        "created_at": "2026-09-10T00:00:00Z",
        "closed_at": None,
        "labels": [{"name": "agent:executor"}, {"name": "action:implement-change"}],
    }
    current_pr = {
        "number": 236,
        "state": "open",
        "merged": False,
        "body": f"Continuation\n\nRefs #{issue_number}\n",
        "head": {"ref": branch, "sha": head_sha, "repo": {"full_name": repository}},
        "base": {"ref": "main", "sha": stale_base_sha, "repo": {"full_name": repository}},
    }
    historical_pr = {
        "number": 232,
        "state": "closed",
        "merged": True,
        "merged_at": "2026-09-11T00:00:00Z",
        "merge_commit_sha": merge_sha,
        "body": f"Stage 1\n\nRefs #{issue_number}\n",
        "head": {"ref": canonical, "sha": historical_head, "repo": {"full_name": repository}},
        "base": {"ref": "main", "sha": stale_base_sha, "repo": {"full_name": repository}},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": default_sha}}
        if api_path == f"issues/{issue_number}":
            return issue
        if api_path == "pulls/236":
            return current_pr
        if api_path == "pulls/232":
            return historical_pr
        if api_path.startswith("pulls?state=closed"):
            return [{"number": 232}]
        if api_path.startswith("pulls?state=open"):
            return [current_pr]
        if api_path.startswith("pulls/232/files?"):
            return [{"filename": f"openspec/changes/{change}/proposal.md"}]
        if api_path.startswith("pulls/236/files?"):
            return [{"filename": "src/investment_strategy/example.py"}]
        if api_path == f"compare/{merge_sha}...{default_sha}":
            return {"status": "ahead", "behind_by": 0}
        if api_path == f"compare/{default_sha}...{head_sha}":
            return {"status": "diverged", "behind_by": 1}
        if api_path == f"compare/{head_sha}...{default_sha}":
            return {"status": "diverged", "behind_by": 1}
        if api_path == f"git/ref/heads/{branch}":
            return {"object": {"sha": head_sha}}
        raise AssertionError(f"unexpected GitHub read: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=change,
    )

    # The observed divergence has neither current mergeability nor complete
    # merge-base proof. It is INDETERMINATE, not a proven correction target.
    assert (
        adapter._source_pull_request(
            236,
            require_open=True,
            allow_reconciliation=True,
        )
        is None
    )
    assert adapter._source_pull_request(236, require_open=True) is None


def test_application_archive_workflow_dispatch_is_exact_revision_and_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    revision = "d" * 40
    request_key = f"archive-138-{revision}"
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-04T00:00:00Z",
        "closed_at": None,
        "labels": [{"name": "agent:lead"}, {"name": "action:finalize-change"}],
    }
    runs: list[dict[str, object]] = []
    dispatches: list[object] = []
    dispatch_visibility_reads = 0

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        if api_path == "issues/138":
            return issue
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": revision}}
        if api_path == (
            "actions/workflows/openspec-archive.yml/runs"
            "?event=workflow_dispatch&branch=main&per_page=100"
        ):
            nonlocal dispatch_visibility_reads
            dispatch_visibility_reads += 1
            if dispatch_visibility_reads < 3:
                return {"workflow_runs": []}
            return {"workflow_runs": list(runs)}
        if api_path == "actions/workflows/openspec-archive.yml/dispatches" and method == "POST":
            assert isinstance(payload, dict)
            dispatches.append(payload)
            inputs = payload["inputs"]
            assert isinstance(inputs, dict)
            runs.append(
                {
                    "id": 1201,
                    "display_title": f"OpenSpec Archive {inputs['request_key']}",
                    "event": "workflow_dispatch",
                    "path": ".github/workflows/openspec-archive.yml",
                    "head_branch": "main",
                    "head_sha": revision,
                    "status": "completed",
                    "conclusion": "success",
                }
            )
            return None
        raise AssertionError(f"unexpected GitHub call: {method} {api_path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    monkeypatch.setattr(effects.time, "sleep", lambda _seconds: None)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=revision,
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "workflow-dispatch",
                "workflow_id": "openspec-archive.yml",
                "ref": "main",
                "inputs": {
                    "change": _CHANGE,
                    "issue": "138",
                    "revision": revision,
                    "request_key": request_key,
                },
            }
        ),
    )

    assert adapter.guard(effect)
    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)
    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)
    assert dispatches == [
        {
            "ref": "main",
            "inputs": {
                "change": _CHANGE,
                "issue": "138",
                "revision": revision,
                "request_key": request_key,
            },
        }
    ]


def test_failed_archive_workflow_run_is_not_dispatch_postcondition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    revision = "d" * 40
    request_key = f"archive-138-{revision}"
    failed_run = {
        "id": 1201,
        "display_title": f"OpenSpec Archive {request_key}",
        "event": "workflow_dispatch",
        "path": ".github/workflows/openspec-archive.yml",
        "head_branch": "main",
        "head_sha": revision,
        "status": "completed",
        "conclusion": "failure",
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        if api_path == (
            "actions/workflows/openspec-archive.yml/runs"
            "?event=workflow_dispatch&branch=main&per_page=100"
        ):
            return {"workflow_runs": [failed_run]}
        raise AssertionError(f"unexpected GitHub call: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=revision,
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "workflow-dispatch",
                "workflow_id": "openspec-archive.yml",
                "ref": "main",
                "inputs": {
                    "change": _CHANGE,
                    "issue": "138",
                    "revision": revision,
                    "request_key": request_key,
                },
            }
        ),
    )

    assert not adapter.observe_postcondition(effect)


def test_accepted_archive_dispatch_reconciles_after_safe_main_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    authorization_revision = "d" * 40
    current_revision = "e" * 40
    request_key = f"archive-138-{authorization_revision}"
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-04T00:00:00Z",
        "closed_at": None,
        "labels": [{"name": "agent:lead"}, {"name": "action:finalize-change"}],
    }
    success_run = {
        "id": 1202,
        "display_title": f"OpenSpec Archive {request_key}",
        "event": "workflow_dispatch",
        "path": ".github/workflows/openspec-archive.yml",
        "head_branch": "main",
        "head_sha": current_revision,
        "status": "completed",
        "conclusion": "success",
    }
    calls: list[str] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        calls.append(api_path)
        if api_path == "issues/138":
            return issue
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": current_revision}}
        if api_path == f"compare/{authorization_revision}...{current_revision}":
            return {"status": "ahead", "base_commit": {"sha": authorization_revision}}
        if api_path == (
            "actions/workflows/openspec-archive.yml/runs"
            "?event=workflow_dispatch&branch=main&per_page=100"
        ):
            return {"workflow_runs": [success_run]}
        raise AssertionError(f"unexpected GitHub call: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=current_revision,
        authorization_revision=authorization_revision,
        accepted_intent=True,
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "workflow-dispatch",
                "workflow_id": "openspec-archive.yml",
                "ref": "main",
                "inputs": {
                    "change": _CHANGE,
                    "issue": "138",
                    "revision": authorization_revision,
                    "request_key": request_key,
                },
            }
        ),
    )

    assert adapter.guard(effect)
    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)
    assert "actions/workflows/openspec-archive.yml/dispatches" not in calls


def test_issue_comment_reuses_existing_bot_comment_on_later_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "finalize-change")
    body = (
        "ARCHIVE_REQUEST\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: finalize-change\n"
        f"Revision: {_REVISION}"
    )
    existing = {
        "id": 992,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    first_page = [
        {
            "id": index + 1,
            "body": f"unrelated-{index}",
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        }
        for index in range(100)
    ]
    calls: list[str] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del method, payload
        calls.append(api_path)
        if api_path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return first_page
        if api_path == ("issues/138/comments?per_page=100&sort=created&direction=desc&page=2"):
            return [existing]
        if api_path == "issues/comments/992":
            return existing
        raise AssertionError(f"unexpected GitHub call: {api_path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        source,
        authorized_change=_CHANGE,
    )
    effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 138, "body": body}),
    )

    adapter.apply(effect)
    assert calls == [
        "issues/138/comments?per_page=100&sort=created&direction=desc",
        "issues/138/comments?per_page=100&sort=created&direction=desc&page=2",
        "issues/138/comments?per_page=100&sort=created&direction=desc",
        "issues/138/comments?per_page=100&sort=created&direction=desc&page=2",
    ]
    assert adapter.observe_postcondition(effect)


def test_issue_comment_recovery_rejects_duplicate_bot_matches_across_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = "SLICE_CHECKPOINT\\nWorkflow: #322\\nChange: restore-no-work-idle-discovery"
    bot = {"login": "github-actions[bot]"}
    via_app = {"slug": "github-actions"}
    first = [{"id": 991, "body": body, "user": bot, "performed_via_github_app": via_app}]
    first.extend({"id": n + 1000, "body": "unrelated"} for n in range(99))
    second = [{"id": 992, "body": body, "user": bot, "performed_via_github_app": via_app}]

    def read(_repo: str, _token: str, api_path: str, **_kwargs: object) -> object:
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc":
            return first
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc&page=2":
            return second
        raise AssertionError(f"unexpected request: {api_path}")

    monkeypatch.setattr(effects, "_github_json", read)
    adapter = GitHubEffectAdapter(
        "royhsu-work/investment-strategy",
        "token",
        WorkerRequest(322, "executor", "implement-change"),
        authorized_change="restore-no-work-idle-discovery",
    )
    with pytest.raises(RuntimeError, match="duplicated"):
        adapter._existing_issue_comment(body)


@pytest.mark.parametrize("incomplete_on_second_page", [False, True])
def test_issue_comment_recovery_fails_closed_when_listing_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
    incomplete_on_second_page: bool,
) -> None:
    body = "SLICE_CHECKPOINT\\nWorkflow: #322"
    page_one = [{"id": n + 100, "body": f"other-{n}"} for n in range(100)]

    def read(_repo: str, _token: str, api_path: str, **_kwargs: object) -> object:
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc":
            return page_one if incomplete_on_second_page else None
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc&page=2":
            return None
        raise AssertionError(f"unexpected request: {api_path}")

    monkeypatch.setattr(effects, "_github_json", read)
    adapter = GitHubEffectAdapter(
        "royhsu-work/investment-strategy",
        "token",
        WorkerRequest(322, "executor", "implement-change"),
        authorized_change="restore-no-work-idle-discovery",
    )
    with pytest.raises(RuntimeError, match="incomplete"):
        adapter._existing_issue_comment(body)


@pytest.mark.parametrize("invalid", ["missing_id", "duplicate_id"])
def test_issue_comment_recovery_rejects_unrelated_malformed_page_identities(
    monkeypatch: pytest.MonkeyPatch,
    invalid: str,
) -> None:
    body = "SLICE_CHECKPOINT\\nWorkflow: #322"
    page_one = [{"id": n + 100, "body": f"unrelated-{n}"} for n in range(100)]
    page_two = [{"body": "other"} if invalid == "missing_id" else {"id": 100, "body": "other"}]

    def read(_repo: str, _token: str, api_path: str, **_kwargs: object) -> object:
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc":
            return page_one
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc&page=2":
            return page_two
        raise AssertionError(f"unexpected request: {api_path}")

    monkeypatch.setattr(effects, "_github_json", read)
    adapter = GitHubEffectAdapter(
        "royhsu-work/investment-strategy",
        "token",
        WorkerRequest(322, "executor", "implement-change"),
        authorized_change="restore-no-work-idle-discovery",
    )
    with pytest.raises(RuntimeError, match="identity|duplicated"):
        adapter._existing_issue_comment(body)


def test_archive_pull_request_create_binds_exact_branch_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(effects, "archive_branch_matches_current_source", lambda **_kwargs: True)
    repository = "owner/repo"
    source = WorkerRequest(138, "lead", "finalize-change")
    base_revision = "c" * 40
    archive_revision = "b" * 40
    branch = f"agent/archive-{_CHANGE}"
    body = (
        "Archive OpenSpec change `simplify-scheduled-agent-control-plane`.\n\n"
        "This pull request is the repository-owned final archive snapshot. "
        "Its non-closing linkage preserves traceability while the coordination Issue "
        "remains open; independent Reviewer PASS, unchanged-head verification, "
        "current gates, and Lead terminal finalization remain required.\n\n"
        "Refs #138"
    )
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "labels": [{"name": "action:finalize-change"}],
        "created_at": "2026-09-04T00:00:00Z",
        "closed_at": None,
    }
    pull_request = {
        "number": 200,
        "state": "open",
        "merged": False,
        "title": "Archive OpenSpec change simplify-scheduled-agent-control-plane",
        "body": body,
        "draft": False,
        "head": {
            "ref": branch,
            "sha": archive_revision,
            "repo": {"full_name": repository},
        },
        "base": {
            "ref": "main",
            "sha": base_revision,
            "repo": {"full_name": repository},
        },
    }
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((path, method))
        if path == "issues/138":
            return issue
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": base_revision}}
        if path == f"git/ref/heads/{branch}":
            return {"object": {"sha": archive_revision}}
        if path.startswith("pulls?state=all"):
            return []
        if path == "pulls" and method == "POST":
            return {"number": 200}
        if path == "pulls/200":
            return pull_request
        raise AssertionError(f"unexpected GitHub call: {method} {path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        archive_revision,
        source,
        authorized_change=_CHANGE,
        current_revision=base_revision,
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-create",
                "title": "Archive OpenSpec change simplify-scheduled-agent-control-plane",
                "body": body,
                "head": branch,
                "base": "main",
                "draft": False,
                "expected_head_sha": archive_revision,
            }
        ),
    )

    assert adapter.guard(effect)
    with pytest.raises(CarrierRequired) as raised:
        adapter.apply(effect)
    plan = raised.value.plan
    assert plan.operation == "pull-request-create"
    assert plan.requested["head_sha"] == archive_revision
    assert plan.force is False
    assert ("pulls", "POST") not in calls


def test_archive_pull_request_create_reuses_exact_existing_carrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(effects, "archive_branch_matches_current_source", lambda **_kwargs: True)
    repository = "owner/repo"
    source = WorkerRequest(138, "lead", "finalize-change")
    base_revision = "c" * 40
    archive_revision = "b" * 40
    branch = f"agent/archive-{_CHANGE}"
    title = "Archive exact carrier"
    body = "Refs #138"
    existing = {
        "number": 200,
        "state": "open",
        "merged": False,
        "title": title,
        "body": body,
        "draft": False,
        "head": {
            "ref": branch,
            "sha": archive_revision,
            "repo": {"full_name": repository},
        },
        "base": {
            "ref": "main",
            "sha": base_revision,
            "repo": {"full_name": repository},
        },
    }
    observation = GitHubIssueObservation(
        issue_number=138,
        change=_CHANGE,
        routing=("lead", "finalize-change"),
        state="open",
        created_order=1,
        authoritative=True,
    )
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        del payload
        calls.append((path, method))
        if path == f"git/ref/heads/{branch}":
            return {"object": {"sha": archive_revision}}
        if path == "git/ref/heads/main":
            return {"object": {"sha": base_revision}}
        if path.startswith("pulls?state=all"):
            return [existing]
        if path == "pulls/200":
            return existing
        if method == "POST":
            raise AssertionError("exact existing archive PR must be reused")
        raise AssertionError(f"unexpected GitHub call: {method} {path}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        archive_revision,
        source,
        authorized_change=_CHANGE,
        current_revision=base_revision,
    )
    monkeypatch.setattr(adapter, "_source_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_authorized_issue_observation", lambda _current=None: observation)
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-create",
                "title": title,
                "body": body,
                "head": branch,
                "base": "main",
                "draft": False,
                "expected_head_sha": archive_revision,
            }
        ),
    )

    assert adapter.guard(effect)
    adapter.apply(effect)
    assert adapter.observe_postcondition(effect)
    assert ("pulls", "POST") not in calls


def test_non_merge_carrier_recovery_observes_current_postcondition_without_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    head_sha = "b" * 40
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    pull_request = {
        "number": 178,
        "state": "open",
        "merged": False,
        "draft": True,
        "body": "Implementation\n\nRefs #138\n",
        "head": {
            "ref": f"agent/{_CHANGE}",
            "sha": head_sha,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "main",
            "sha": _REVISION,
            "repo": {"full_name": "owner/repo"},
        },
    }
    calls: list[tuple[str, str]] = []
    correlation = formal_application_correlation(
        source,
        change=_CHANGE,
        result_kind="spec-blocker",
        request_comment_id=_REQUEST_COMMENT_ID,
        current_revision=_REVISION,
    )
    formal_body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: SPEC_BLOCKER\n"
        f"Revision: {_REVISION}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        f"Application-Correlation: {correlation}\n"
        "Repository-derived successor: Lead / resolve-question\n"
        "Evidence: carrier recovery formal transition qualification"
    )
    actions_comment = {
        "id": 992,
        "body": formal_body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((path, method))
        if path == "issues/138/comments?per_page=100&sort=created&direction=desc":
            return [actions_comment]
        if path == "issues/138/timeline?per_page=100&page=1":
            return [{"id": 992, "event": "commented", "created_at": "2026-09-08T01:00:00Z"}]
        if path == "issues/138/comments" and method == "POST":
            return actions_comment
        if path == "issues/comments/992":
            return actions_comment
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == "issues/138":
            if method == "PATCH" and isinstance(payload, dict):
                labels = payload.get("labels")
                if isinstance(labels, list):
                    issue["labels"] = [
                        {"name": label} for label in labels if isinstance(label, str)
                    ]
            return issue
        if path == "pulls/178":
            return pull_request
        if path.startswith("pulls?state=closed&"):
            return []
        if path.startswith("pulls?state=open&"):
            return [pull_request]
        if path.startswith("pulls/178/files?"):
            return [{"filename": f"openspec/changes/{_CHANGE}/tasks.md"}]
        if path == f"git/ref/heads/agent/{_CHANGE}":
            return {"object": {"sha": head_sha}}
        if path.startswith(f"compare/{_REVISION}...{head_sha}"):
            return {"status": "ahead", "behind_by": 0}
        raise AssertionError(f"unexpected GitHub call: {method} {path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-ready",
                "number": 178,
                "expected_head_sha": head_sha,
            }
        ),
    )
    first_adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
    )

    with pytest.raises(CarrierRequired) as raised:
        first_adapter.apply(effect)

    assert raised.value.plan.operation == "pull-request-ready"
    assert raised.value.plan.requested["draft"] is False

    pull_request["draft"] = False
    calls.clear()
    second_adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    formal_effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 138, "body": formal_body}),
    )
    batch = parse_effect_batch(
        _raw(
            result_kind="spec-blocker",
            requested_effects=[
                {
                    "kind": effect.kind,
                    "payload_json": effect.payload_json,
                },
                {
                    "kind": formal_effect.kind,
                    "payload_json": formal_effect.payload_json,
                },
            ],
        ),
        source,
    )

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=second_adapter.guard,
        apply_effect=second_adapter.apply,
        observe_postcondition=second_adapter.observe_postcondition,
        current_revision=_REVISION,
    )

    assert result.applied
    assert calls.count(("issues/138", "PATCH")) == 1
    assert all(path != "pulls/178" or method == "GET" for path, method in calls)
    assert issue["labels"] == [
        {"name": "action:resolve-question"},
    ]


def test_merge_carrier_recovery_rejects_old_authorization_after_main_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(159, "executor", "merge-implementation-pr")
    change = "prevent-native-closing-bypass"
    old_revision = "a" * 40
    new_revision = "c" * 40
    current_main_revision = old_revision
    expected_head = "b" * 40
    issue = {
        "number": 159,
        "state": "open",
        "body": f"Change: {change}\n",
        "created_at": "2026-09-08T00:00:00Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:merge-implementation-pr"},
        ],
    }
    pull_request = {
        "number": 167,
        "state": "open",
        "merged": False,
        "body": "Implementation\n\nRefs #159\n",
        "head": {
            "ref": f"agent/{change}",
            "sha": expected_head,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "main",
            "sha": current_main_revision,
            "repo": {"full_name": "owner/repo"},
        },
    }
    calls: list[tuple[str, str]] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        *,
        method: str = "GET",
        payload: object = None,
        **_kwargs: object,
    ) -> object:
        calls.append((path, method))
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_main_revision}}
        if path == "issues/159":
            return issue
        if path == "pulls/167":
            return pull_request
        if path.startswith("pulls?state=closed&"):
            return []
        if path.startswith("pulls?state=open&"):
            return [pull_request]
        if path.startswith("pulls/167/files?"):
            return [{"filename": f"openspec/changes/{change}/tasks.md"}]
        if path == f"git/ref/heads/agent/{change}":
            return {"object": {"sha": expected_head}}
        if path.startswith(f"compare/{old_revision}...{expected_head}"):
            return {"status": "ahead", "behind_by": 0}
        raise AssertionError(f"unexpected GitHub call: {method} {path} {payload!r}")

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 159,
                "operation": "pull-request-merge",
                "number": 167,
                "expected_head_sha": expected_head,
                "merge_method": "merge",
            }
        ),
    )
    first_adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=change,
        current_revision=old_revision,
    )

    with pytest.raises(CarrierRequired):
        first_adapter.apply(effect)

    current_main_revision = new_revision
    calls.clear()
    fresh_adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=change,
        current_revision=old_revision,
    )
    raw = json.dumps(
        {
            "issue_number": 159,
            "role": "executor",
            "action": "merge-implementation-pr",
            "change": change,
            "result_kind": "merged",
            "result_content": "MERGE_RESULT",
            "requested_effects": [
                {
                    "kind": effect.kind,
                    "payload_json": effect.payload_json,
                }
            ],
        }
    )
    batch = parse_effect_batch(raw, source)
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(
            issue_number=159,
            action="merge-implementation-pr",
            change=change,
        ),
        effect_guard=fresh_adapter.guard,
        apply_effect=fresh_adapter.apply,
        observe_postcondition=fresh_adapter.observe_postcondition,
        current_revision=old_revision,
    )

    assert not result.applied
    assert result.reason == "effect precondition rejected"
    assert not any(method != "GET" for _path, method in calls)


@pytest.mark.parametrize("descendant", (True, False))
def test_formal_transition_reconstructs_recovery_ancestry_on_current_path(
    monkeypatch: pytest.MonkeyPatch,
    descendant: bool,
) -> None:
    """A current transition uses the same descendant proof as pending recovery."""
    repository = "owner/repo"
    issue_number = 233
    change = "operationalize-review-openspec-semantic-proof"
    historical_revision = "b" * 40
    current_revision = "a" * 40
    request_comment_id = 900

    def formal_comment(
        comment_id: int,
        source: WorkerRequest,
        marker: str,
        result_kind: str,
        revision: str,
        default_revision: str,
        successor: str,
        request_id: int,
    ) -> dict[str, object]:
        action = source.action
        if source.action == "review-openspec":
            action = "Reviewer / review-openspec"
        result_name = result_kind.replace("-", "_").upper()
        correlation = formal_application_correlation(
            source,
            change=change,
            result_kind=result_kind,
            current_revision=default_revision,
            request_comment_id=request_id,
        )
        body = "\n".join(
            (
                marker,
                f"Workflow: #{issue_number}",
                f"Change: {change}",
                f"Action: {action}",
                f"Role: {source.role}",
                f"Result: {result_name}",
                f"Revision: {revision}",
                f"Default-Branch-Revision: {default_revision}",
                f"Application-Correlation: {correlation}",
                f"Repository-derived successor: {successor}",
            )
        )
        return {
            "id": comment_id,
            "body": body,
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        }

    recovery = {
        "id": 1,
        "body": "\n".join(
            (
                "APPLICATION_RECOVERY",
                f"Workflow: #{issue_number}",
                f"Change: {change}",
                "Source: Lead / propose-change",
                "Target: Lead / resolve-question",
                f"Default-Branch-Revision: {historical_revision}",
                f"Failed-Authorization-Revision: {'c' * 40}",
                "Request-Comment-ID: 899",
                "Reason: partial-first-activation",
            )
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    resolve = formal_comment(
        4,
        WorkerRequest(issue_number, "lead", "resolve-question"),
        "ACTION_RESULT",
        "ready-for-openspec-review",
        historical_revision,
        historical_revision,
        "Reviewer / review-openspec",
        901,
    )
    review = formal_comment(
        7,
        WorkerRequest(issue_number, "reviewer", "review-openspec"),
        "REVIEW_RESULT",
        "pass",
        historical_revision,
        historical_revision,
        "Executor / implement-change",
        902,
    )
    implement = formal_comment(
        10,
        WorkerRequest(issue_number, "executor", "implement-change"),
        "ACTION_RESULT",
        "blocked",
        historical_revision,
        current_revision,
        "Executor / implement-change",
        request_comment_id,
    )
    comments = (recovery, resolve, review, implement)
    lifecycle = (
        {"id": 1, "event": "commented", "created_at": "2026-09-17T01:00:01Z"},
        {
            "id": 2,
            "event": "unlabeled",
            "created_at": "2026-09-17T01:00:02Z",
            "label": {"name": "action:propose-change"},
        },
        {
            "id": 3,
            "event": "labeled",
            "created_at": "2026-09-17T01:00:02Z",
            "label": {"name": "action:resolve-question"},
        },
        {"id": 4, "event": "commented", "created_at": "2026-09-17T01:00:03Z"},
        {
            "id": 5,
            "event": "unlabeled",
            "created_at": "2026-09-17T01:00:04Z",
            "label": {"name": "action:resolve-question"},
        },
        {
            "id": 6,
            "event": "labeled",
            "created_at": "2026-09-17T01:00:04Z",
            "label": {"name": "action:review-openspec"},
        },
        {"id": 7, "event": "commented", "created_at": "2026-09-17T01:00:05Z"},
        {
            "id": 8,
            "event": "unlabeled",
            "created_at": "2026-09-17T01:00:06Z",
            "label": {"name": "action:review-openspec"},
        },
        {
            "id": 9,
            "event": "labeled",
            "created_at": "2026-09-17T01:00:06Z",
            "label": {"name": "action:implement-change"},
        },
        {"id": 10, "event": "commented", "created_at": "2026-09-17T01:00:07Z"},
    )
    issue = {
        "number": issue_number,
        "state": "open",
        "body": f"Change: {change}\n",
        "created_at": "2026-09-09T07:28:08Z",
        "closed_at": None,
        "labels": [
            {"name": "agent:executor"},
            {"name": "action:implement-change"},
        ],
    }
    compare_calls: list[str] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        path: str,
        **_kwargs: object,
    ) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_revision}}
        if path == f"issues/{issue_number}":
            return issue
        if path == f"issues/{issue_number}/comments?per_page=100&sort=created&direction=desc":
            return list(comments)
        if path == f"issues/{issue_number}/timeline?per_page=100&page=1":
            return list(lifecycle)
        if path == f"compare/{historical_revision}...{current_revision}":
            compare_calls.append(path)
            if descendant:
                return {
                    "status": "ahead",
                    "base_commit": {"sha": historical_revision},
                }
            return {
                "status": "behind",
                "base_commit": {"sha": current_revision},
            }
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", fake_github_json)
    adapter = GitHubEffectAdapter(
        repository,
        "token",
        WorkerRequest(issue_number, "executor", "implement-change"),
        authorized_change=change,
        current_revision=current_revision,
        expected_result_kind="blocked",
        request_comment_id=request_comment_id,
    )
    effect = StagedEffect(
        kind="routing-transition",
        payload_json=json.dumps(
            {"issue_number": issue_number, "action": "implement-change"},
            sort_keys=True,
        ),
        derived=True,
    )

    assert adapter.guard(effect) is descendant
    assert compare_calls == [f"compare/{historical_revision}...{current_revision}"]


def test_application_injects_repository_derived_successor_into_formal_result() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="spec-blocker",
    )
    body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: SPEC_BLOCKER\n"
        f"Revision: {_REVISION}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        "Evidence: exact application result\n"
    )

    bound = adapter._application_bound_comment_body(body)

    assert "Repository-derived successor: Lead / resolve-question" in bound
    assert f"Application-Correlation: application:{_REQUEST_COMMENT_ID}:" in bound


def test_application_binds_formal_revision_to_materialization_postcondition() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "token",
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        request_comment_id=_REQUEST_COMMENT_ID,
        expected_result_kind="more-implementation-required",
    )
    materialization = StagedEffect(
        kind=effects.GITHUB_MUTATION_KIND,
        payload_json=json.dumps(
            {"issue_number": 138, "operation": "application-materialize"},
            sort_keys=True,
        ),
    )
    target_revision = "b" * 40
    adapter._materialization_targets[materialization] = ValidationResourceTarget(
        repository="owner/repo",
        revision=target_revision,
        correlation="materialization",
        pr_number=271,
        change=_CHANGE,
        validation_required=False,
    )
    body = (
        "ACTION_RESULT\n"
        "Workflow: #138\n"
        f"Change: {_CHANGE}\n"
        "Action: implement-change\n"
        "Role: executor\n"
        "Result: MORE_IMPLEMENTATION_REQUIRED\n"
        f"Revision: {_REVISION}\n"
        f"Default-Branch-Revision: {_REVISION}\n"
        "Evidence: exact application result\n"
    )

    bound = adapter._application_bound_comment_body(body)

    assert f"Revision: {target_revision}" in bound
    assert f"Default-Branch-Revision: {_REVISION}" in bound


def test_fresh_process_implementation_consumer_delegates_to_canonical_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import investment_strategy.scheduled_agent_application_materialization as materialization

    source = WorkerRequest(138, "executor", "implement-change")
    branch = f"agent/{_CHANGE}"
    carrier_head = "b" * 40
    blob_sha = "c" * 40
    path = f"openspec/changes/{_CHANGE}/tasks.md"
    payload = {
        "issue_number": source.issue_number,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": branch,
        "base_sha": _REVISION,
        "message": "Checkpoint an implementation task",
        "files": [
            {
                "path": path,
                "blob_sha": blob_sha,
                "expected_sha": "d" * 40,
            }
        ],
        "pr_number": 178,
    }
    raw = _raw(
        result_kind="more-implementation-required",
        requested_effects=[
            {
                "kind": effects.GITHUB_MUTATION_KIND,
                "payload_json": json.dumps(payload, sort_keys=True),
            }
        ],
    )
    qualification_calls: list[Mapping[str, object]] = []

    def prove(
        observed_payload: Mapping[str, object], observed_source: WorkerRequest, **_kwargs: object
    ) -> materialization.MaterializationProof:
        assert observed_source == source
        qualification_calls.append(observed_payload)
        return materialization.MaterializationProof(
            "COMPLETE",
            target=ValidationResourceTarget(
                repository="owner/repo",
                revision=carrier_head,
                correlation="effect-request-138",
                pr_number=178,
                change=_CHANGE,
                branch=branch,
                validation_required=False,
            ),
            witness=materialization.MaterializationWitness(
                carrier_head,
                ((path, blob_sha),),
                materialization.MaterializationRevisions(
                    _REVISION, _REVISION, _REVISION, _REVISION
                ),
            ),
        )

    monkeypatch.setattr(materialization, "prove_materialization", prove)

    adapters: list[GitHubEffectAdapter] = []
    real_adapter = effects.GitHubEffectAdapter

    def capture_adapter(
        repository: str,
        token: str,
        adapter_source: WorkerRequest,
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
    ) -> GitHubEffectAdapter:
        adapter = real_adapter(
            repository,
            token,
            adapter_source,
            authorized_change=authorized_change,
            current_revision=current_revision,
            expected_result_kind=expected_result_kind,
            request_comment_id=request_comment_id,
            materialization_promote_change=materialization_promote_change,
            validated_materialization_revision=validated_materialization_revision,
            allow_pending_continuation=allow_pending_continuation,
            pending_application_correlation=pending_application_correlation,
            authorization_revision=authorization_revision,
            accepted_intent=accepted_intent,
        )
        adapters.append(adapter)
        return adapter

    monkeypatch.setattr(effects, "GitHubEffectAdapter", capture_adapter)
    monkeypatch.setattr(
        effects,
        "_github_json",
        lambda _repository, _token, api_path, **_kwargs: (
            {"default_branch": "main"}
            if api_path == ""
            else {"object": {"sha": _REVISION}}
            if api_path == "git/ref/heads/main"
            else None
        ),
    )

    complete = effects.consequence_postconditions_complete(
        raw,
        source=source,
        repository="owner/repo",
        token=_REVISION,
        current_revision=_REVISION,
        authorized_change=_CHANGE,
        request_comment_id=_REQUEST_COMMENT_ID,
    )
    assert len(adapters) == 1
    assert adapters[0]._materialization_targets == {}
    assert complete
    assert len(qualification_calls) == 1
    assert qualification_calls[0] == payload


def test_fresh_process_reconstructs_lead_materialization_from_canonical_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(322, "lead", "resolve-question")
    payload = {
        "issue_number": source.issue_number,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "Resolve the OpenSpec review findings",
        "files": [
            {
                "path": f"openspec/changes/{_CHANGE}/proposal.md",
                "blob_sha": "b" * 40,
                "expected_sha": "c" * 40,
            }
        ],
        "pr_number": 324,
    }
    raw = _raw(
        issue_number=source.issue_number,
        action=source.action,
        role=source.role,
        change=_CHANGE,
        result_kind="ready-for-openspec-review",
        requested_effects=[
            {
                "kind": effects.GITHUB_MUTATION_KIND,
                "payload_json": json.dumps(payload, sort_keys=True),
            }
        ],
    )
    target = ValidationResourceTarget(
        repository="owner/repo",
        revision="d" * 40,
        correlation=f"effect-request-{source.issue_number}",
        pr_number=324,
        change=_CHANGE,
        validation_required=True,
        branch=f"agent/{_CHANGE}",
    )
    observed: list[tuple[Mapping[str, object], WorkerRequest, str, str, bool]] = []

    def observe(
        observed_payload: Mapping[str, object],
        observed_source: WorkerRequest,
        *,
        repository: str,
        token: str,
        current_revision: str,
        default_branch: str,
        allow_pending_continuation: bool = False,
        accepted_authorization_revision: str | None = None,
        accepted_successor_routing: tuple[str, str] | None = None,
        accepted_intent: bool = False,
        committed_formal_result: bool = False,
    ) -> ValidationResourceTarget:
        assert accepted_successor_routing is None
        assert not committed_formal_result
        assert not allow_pending_continuation
        assert default_branch == "main"
        observed.append(
            (observed_payload, observed_source, repository, current_revision, accepted_intent)
        )
        assert token == _TEST_TOKEN
        return target

    monkeypatch.setattr(
        effects,
        "_github_json",
        lambda *_args, **_kwargs: {"default_branch": "main"},
    )
    monkeypatch.setattr(effects, "observe_materialization_target", observe)

    complete = effects.consequence_postconditions_complete(
        raw,
        source=source,
        repository="owner/repo",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        authorized_change=_CHANGE,
        request_comment_id=_REQUEST_COMMENT_ID,
        accepted_intent=True,
    )

    assert complete
    assert len(observed) == 1
    assert observed[0] == (payload, source, "owner/repo", _REVISION, True)


def test_accepted_materialization_reconciles_after_successor_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(322, "lead", "resolve-question")
    payload = {
        "issue_number": source.issue_number,
        "operation": "application-materialize",
        "expected_change": _CHANGE,
        "change": _CHANGE,
        "branch": f"agent/{_CHANGE}",
        "base_sha": _REVISION,
        "message": "Resolve the OpenSpec review findings",
        "files": [
            {
                "path": f"openspec/changes/{_CHANGE}/proposal.md",
                "blob_sha": "b" * 40,
                "expected_sha": "c" * 40,
            }
        ],
        "pr_number": 324,
    }
    raw = _raw(
        issue_number=source.issue_number,
        action=source.action,
        role=source.role,
        result_kind="ready-for-openspec-review",
        requested_effects=[
            {
                "kind": effects.GITHUB_MUTATION_KIND,
                "payload_json": json.dumps(payload, sort_keys=True),
            }
        ],
    )
    target = ValidationResourceTarget(
        repository="owner/repo",
        revision="d" * 40,
        correlation=f"effect-request-{source.issue_number}",
        pr_number=324,
        change=_CHANGE,
        validation_required=True,
        branch=f"agent/{_CHANGE}",
    )
    observed: list[tuple[bool, tuple[str, str] | None]] = []

    def observe(
        _payload: Mapping[str, object],
        _source: WorkerRequest,
        *,
        repository: str,
        token: str,
        current_revision: str,
        default_branch: str,
        allow_pending_continuation: bool = False,
        accepted_authorization_revision: str | None = None,
        accepted_successor_routing: tuple[str, str] | None = None,
        accepted_intent: bool = False,
        committed_formal_result: bool = False,
    ) -> ValidationResourceTarget:
        assert not committed_formal_result
        assert (repository, token, current_revision, default_branch) == (
            "owner/repo",
            _TEST_TOKEN,
            _REVISION,
            "main",
        )
        observed.append((allow_pending_continuation, accepted_successor_routing))
        return target

    monkeypatch.setattr(
        effects,
        "_github_json",
        lambda _repository, _token, api_path, **_kwargs: (
            {"default_branch": "main"} if api_path == "" else None
        ),
    )
    monkeypatch.setattr(effects, "observe_materialization_target", observe)

    assert effects.consequence_postconditions_complete(
        raw,
        source=source,
        repository="owner/repo",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        authorized_change=_CHANGE,
        request_comment_id=_REQUEST_COMMENT_ID,
        allow_pending_continuation=True,
        allow_accepted_successor=True,
        accepted_intent=True,
    )
    assert observed == [(True, ("reviewer", "review-openspec"))]


@pytest.mark.parametrize(
    "response",
    (None, {"message": "partial response"}, [{}], [{}] * 100),
    ids=("missing", "wrong-shape", "malformed-item", "pagination-cap"),
)
def test_pull_request_create_discovery_fails_closed_on_incomplete_response(
    monkeypatch: pytest.MonkeyPatch,
    response: object,
) -> None:
    source = WorkerRequest(138, "lead", "finalize-change")
    adapter = GitHubEffectAdapter(
        "owner/repo",
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="archive-ready",
    )
    payload = {
        "head": f"agent/{_CHANGE}",
        "base": "main",
        "title": "Archive exact change",
        "body": "Archive\n\nRefs #138",
        "draft": False,
        "expected_head_sha": _REVISION,
    }
    reads: list[str] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        reads.append(api_path)
        return response

    monkeypatch.setattr(effects, "_github_json", fake_github_json)

    with pytest.raises(RuntimeError, match="discovery|incomplete|malformed"):
        adapter._existing_pull_request_for_create(payload)

    assert len(reads) == 1


def test_pull_request_create_discovery_rejects_same_head_competing_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    branch = f"agent/{_CHANGE}-new-carrier"
    source = WorkerRequest(138, "lead", "finalize-change")
    adapter = GitHubEffectAdapter(
        "owner/repo",
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="archive-ready",
    )
    payload = {
        "head": branch,
        "base": "main",
        "title": "Archive exact change",
        "body": "Archive\n\nRefs #138",
        "draft": False,
        "expected_head_sha": _REVISION,
    }
    competing = {
        "number": 278,
        "state": "open",
        "merged": False,
        "title": payload["title"],
        "body": payload["body"],
        "draft": False,
        "head": {
            "ref": branch,
            "sha": _REVISION,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "release",
            "sha": _REVISION,
            "repo": {"full_name": "owner/repo"},
        },
    }
    reads: list[str] = []

    def fake_github_json(
        _repository: str,
        _token: str,
        api_path: str,
        **_kwargs: object,
    ) -> object:
        reads.append(api_path)
        if api_path == "":
            return {"default_branch": "main"}
        if api_path.startswith("pulls?state=all") and "&base=" not in api_path:
            return [competing]
        if api_path.startswith("pulls?state=all") and "&base=" in api_path:
            return []
        raise AssertionError(api_path)

    monkeypatch.setattr(effects, "_github_json", fake_github_json)

    with pytest.raises(RuntimeError):
        adapter._existing_pull_request_for_create(payload)

    assert any(path.startswith("pulls?state=all") for path in reads)
    assert all("&base=" not in path for path in reads if path.startswith("pulls?state=all"))


@pytest.mark.parametrize(
    ("formal_supersession", "fresh_main_parent", "allowed"),
    [(True, True, True), (False, True, False), (True, False, False)],
)
@pytest.mark.parametrize(
    ("role", "action"),
    [("executor", "implement-change"), ("lead", "resolve-question")],
)
@pytest.mark.parametrize("out_of_capability", [False, True])
def test_mapped_owner_create_replacement_pr_requires_formal_retirement_and_fresh_main_ancestry(
    monkeypatch: pytest.MonkeyPatch,
    formal_supersession: bool,
    fresh_main_parent: bool,
    allowed: bool,
    role: str,
    action: str,
    out_of_capability: bool,
) -> None:
    """An existing Change's retired carrier cannot authorize an arbitrary PR."""

    branch = f"agent/{_CHANGE}-supersedes-408"
    branch_head = "b" * 40
    issue = {
        "number": 138,
        "state": "open",
        "body": f"Change: {_CHANGE}\n",
        "labels": [{"name": f"action:{action}"}],
        "created_at": "2026-11-03T00:00:00Z",
        "closed_at": None,
    }

    def read(_repository: str, _token: str, path: str, **_kwargs: object) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "issues/138":
            return issue
        if path == "git/ref/heads/main":
            return {"object": {"sha": _REVISION}}
        if path == f"git/ref/heads/{branch}":
            return {"object": {"sha": branch_head}}
        if path == f"compare/{_REVISION}...{branch_head}":
            return {
                "status": "ahead" if fresh_main_parent else "diverged",
                "base_commit": {"sha": _REVISION},
                "ahead_by": 1,
                "behind_by": 0 if fresh_main_parent else 1,
                "files": [
                    {
                        "filename": (
                            "src/investment_strategy/example.py"
                            if out_of_capability
                            else f"openspec/changes/{_CHANGE}/tasks.md"
                        )
                    }
                ],
            }
        if path.startswith("pulls?state=all"):
            return []
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(
        effects,
        "qualify_supersession_branch",
        lambda **_kwargs: formal_supersession,
    )
    adapter = GitHubEffectAdapter(
        "owner/repo",
        _TEST_TOKEN,
        WorkerRequest(138, role, action),
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="more-implementation-required",
    )
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-create",
                "title": "Rebuild approved implementation from current main",
                "body": "Approved implementation supersession.\n\nRefs #138",
                "head": branch,
                "base": "main",
                "draft": False,
            }
        ),
    )
    assert adapter.guard(effect) is (allowed and (role == "executor" or not out_of_capability))


def test_pending_accepted_continuation_cannot_bypass_selected_runnable_work() -> None:
    from investment_strategy.workflow_dispatch import ObservationProvenance, classify_dispatch

    source = WorkerRequest(138, "lead", "resolve-question")
    observations = (
        GitHubIssueObservation(
            issue_number=138,
            change=_CHANGE,
            routing=("lead", "resolve-question"),
            state="open",
            created_order=3,
            authoritative=True,
            current_state_provenance=ObservationProvenance.INDETERMINATE,
        ),
        GitHubIssueObservation(
            issue_number=999,
            change="another-active-change",
            routing=("executor", "implement-change"),
            state="open",
            created_order=1,
            authoritative=True,
            current_state_provenance=ObservationProvenance.QUALIFIED,
        ),
    )
    preflight = acquire_dispatch_preflight(
        observations=observations,
        source_total_count=2,
        incomplete_results=False,
        exhausted=True,
        human_authorized=True,
    )
    assert classify_dispatch(preflight).reason == "observations-unqualified"
    assert not effects._pending_continuation_is_eligible(preflight, source, _CHANGE)
    suspended_competitor = acquire_dispatch_preflight(
        observations=observations,
        source_total_count=2,
        incomplete_results=False,
        exhausted=True,
        dependencies=((999, (None,)),),
    )
    assert effects._pending_continuation_is_eligible(suspended_competitor, source, _CHANGE)
    incomplete_source = acquire_dispatch_preflight(
        observations=(replace(observations[0], authoritative=False), observations[1]),
        source_total_count=2,
        incomplete_results=False,
        exhausted=True,
        dependencies=((999, (None,)),),
    )
    assert not effects._pending_continuation_is_eligible(incomplete_source, source, _CHANGE)
    suspended_source = acquire_dispatch_preflight(
        observations=observations,
        source_total_count=2,
        incomplete_results=False,
        exhausted=True,
        dependencies=((138, (999,)),),
    )
    assert not effects._pending_continuation_is_eligible(suspended_source, source, _CHANGE)
    batch = parse_effect_batch(
        _raw(role="lead", action="resolve-question", result_kind="blocked"), source
    )
    writes: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: preflight,
        apply_effect=writes.append,
        effect_guard=lambda _effect: True,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        allow_pending_continuation=True,
        accepted_intent=True,
    )
    assert not result.applied
    assert result.reason == "typed application rejected:model-selection"
    assert writes == []


def test_accepted_implementation_retains_checkpoint_but_not_formal_projection() -> None:
    checkpoint = {
        "kind": "issue-comment",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "body": "SLICE_CHECKPOINT\nWorkflow: #138\nCompleted-Tasks: 1.1",
            }
        ),
    }
    formal = {
        "kind": "issue-comment",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "body": "ACTION_RESULT\nWorkflow: #138",
            }
        ),
    }
    raw = json.loads(_raw(requested_effects=[checkpoint, formal]))
    raw["_semantic_intent_version"] = 2
    retained = json.loads(effects.semantic_intent_payload(json.dumps(raw)))
    assert retained["requested_effects"] == [checkpoint]


@pytest.mark.parametrize(
    ("role", "action"),
    [
        ("lead", "resolve-question"),
        ("reviewer", "review-implementation"),
        ("executor", "merge-implementation-pr"),
    ],
)
def test_other_actions_do_not_retain_implementation_checkpoint(role: str, action: str) -> None:
    checkpoint = {
        "kind": "issue-comment",
        "payload_json": json.dumps({"issue_number": 138, "body": "SLICE_CHECKPOINT\n"}),
    }
    raw = json.loads(_raw(role=role, action=action, requested_effects=[checkpoint]))
    raw["_semantic_intent_version"] = 2
    retained = json.loads(effects.semantic_intent_payload(json.dumps(raw)))
    assert retained["requested_effects"] == []


def test_candidate_withdrawal_capability_has_exact_finite_action_result_boundary() -> None:
    expected = {
        ("explore-change", "proposal-ready"),
        ("explore-change", "research-required"),
        ("explore-change", "human-decision-required"),
        ("explore-change", "blocked"),
        ("propose-change", "research-required"),
        ("propose-change", "human-decision-required"),
        ("propose-change", "blocked"),
        ("resolve-question", "research-required"),
        ("resolve-question", "human-decision-required"),
        ("resolve-question", "blocked"),
        ("resolve-question", "ready"),
    }
    admitted = {
        (action.value, result.value)
        for action, result in legal_transition_keys()
        if candidate_withdrawal_permitted(role_for(action).value, action, result)
    }

    assert admitted == expected


@pytest.mark.parametrize(
    ("role", "action", "result_kind"),
    [
        ("lead", "resolve-question", None),
        ("lead", "unknown-action", "research-required"),
        ("lead", "resolve-question", "unknown-result"),
        ("executor", "resolve-question", "research-required"),
        ("lead", "explore-change", "ready"),
        (None, "resolve-question", "research-required"),
        ("lead", None, "research-required"),
        ("lead", True, "research-required"),
        ("lead", "resolve-question", True),
    ],
)
def test_candidate_withdrawal_capability_rejects_malformed_or_incoherent_source(
    role: object, action: object, result_kind: object
) -> None:
    assert not candidate_withdrawal_permitted(
        cast(str, role), cast(str, action), cast(str | None, result_kind)
    )


@pytest.mark.parametrize(
    ("role", "action", "result_kind", "expected"),
    [
        ("lead", "resolve-question", "ready", True),
        ("lead", "resolve-question", "research-required", True),
        ("lead", "resolve-question", "blocked", True),
        ("lead", "resolve-question", "lifecycle-ready", False),
        ("executor", "implement-change", "ready", False),
        ("reviewer", "review-implementation", "pass", False),
    ],
)
def test_exact_lead_retirement_survives_accepted_intent_normalization(
    role: str, action: str, result_kind: str, expected: bool
) -> None:
    """Projection retains eligible close intent; raw cardinality is checked separately."""

    close = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 418,
                "expected_head_sha": "e" * 40,
                "fields": {"state": "closed"},
            }
        ),
    }
    ordinary_update = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 418,
                "expected_head_sha": "e" * 40,
                "fields": {"title": "changed"},
            }
        ),
    }
    raw = json.loads(
        _raw(
            role=role,
            action=action,
            result_kind=result_kind,
            requested_effects=[ordinary_update, close],
        )
    )
    raw["_semantic_intent_version"] = 2
    retained = json.loads(effects.semantic_intent_payload(json.dumps(raw)))
    assert retained["requested_effects"] == ([close] if expected else [])


@pytest.mark.parametrize("result_kind", ["ready", "research-required"])
def test_raw_candidate_withdrawal_retains_exact_accepted_close(
    monkeypatch: pytest.MonkeyPatch, result_kind: str
) -> None:
    import investment_strategy.scheduled_agent_application_bridge as bridge

    repository = "royhsu-work/investment-strategy"
    source = WorkerRequest(138, "lead", "resolve-question")
    payload = {
        "issue_number": 138,
        "operation": "pull-request-update",
        "number": 418,
        "expected_head_sha": "e" * 40,
        "fields": {"state": "closed"},
    }
    close = {"kind": "github-mutation", "payload_json": json.dumps(payload, sort_keys=True)}
    raw = _raw(
        role="lead",
        action="resolve-question",
        result_kind=result_kind,
        requested_effects=[close],
    )
    request = bridge.canonicalize_raw_worker_result(
        body=f"WORKER_RESULT\n{raw}\n",
        source=source,
        authorized_change=_CHANGE,
        repository=repository,
        current_revision=_REVISION,
    )
    assert json.loads(request.raw_worker_result)["requested_effects"] == [close]

    def read(observed_repository: str, token: str, path: str) -> object:
        assert observed_repository == repository
        assert token == _TEST_TOKEN
        assert path == "pulls/418"
        return {
            "number": 418,
            "state": "open",
            "merged": False,
            "draft": False,
            "head": {"sha": "e" * 40},
        }

    monkeypatch.setattr(bridge, "_github_json", read)
    projected = bridge._fresh_application_worker_result(
        request.raw_worker_result,
        source=source,
        change=_CHANGE,
        repository=repository,
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        default_branch="main",
        request_comment_id=_REQUEST_COMMENT_ID,
    )
    retained = json.loads(effects.semantic_intent_payload(projected))
    assert retained["requested_effects"] == [close]
    assert retained["result_kind"] == result_kind
    assert retained["result_content"] == "bounded result"


def test_empty_accepted_candidate_intent_does_not_acquire_withdrawal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The immutable empty payload does not assert a historical original or ACCEPT."""

    import investment_strategy.scheduled_agent_application_bridge as bridge

    source = WorkerRequest(138, "lead", "resolve-question")
    semantic = json.loads(_raw(role="lead", action="resolve-question", result_kind="blocked"))
    semantic["_semantic_intent_version"] = 2

    def read(_repository: str, _token: str, path: str) -> object:
        raise AssertionError(f"zero-effect coordination must not acquire a PR obligation: {path}")

    monkeypatch.setattr(bridge, "_github_json", read)
    projected = bridge._fresh_application_worker_result(
        json.dumps(semantic),
        source=source,
        change=_CHANGE,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        default_branch="main",
        request_comment_id=_REQUEST_COMMENT_ID,
    )
    assert json.loads(effects.semantic_intent_payload(projected)) == semantic


@pytest.mark.parametrize("result_kind", ["ready", "research-required"])
@pytest.mark.parametrize("extra_kind", ["issue-update", "duplicate-close", "issue-comment"])
def test_lead_retirement_with_extra_effects_cannot_commit_formal_success(
    result_kind: str, extra_kind: str
) -> None:
    source = WorkerRequest(138, "lead", "resolve-question")
    close = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 418,
                "expected_head_sha": "b" * 40,
                "fields": {"state": "closed"},
            }
        ),
    }
    update = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "issue-update",
                "fields": {"title": "unexpected"},
                "expected": {"title": "original"},
            }
        ),
    }
    extra = {
        "issue-update": update,
        "duplicate-close": close,
        "issue-comment": {
            "kind": "issue-comment",
            "payload_json": json.dumps({"issue_number": 138, "body": "Extra semantic request"}),
        },
    }[extra_kind]
    # Apply the unnormalized raw batch so projection cannot erase an extra request.
    batch = parse_effect_batch(
        _raw(
            role="lead",
            action="resolve-question",
            result_kind=result_kind,
            requested_effects=[close, extra],
        ),
        source,
    )
    writes: list[StagedEffect] = []
    dispositions: list[str] = []

    def persist_decision(
        _decision: ActionApplicationDecision, disposition: str, _reason: str
    ) -> bool:
        dispositions.append(disposition)
        return True

    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(action="resolve-question"),
        effect_guard=lambda _effect: True,
        apply_effect=writes.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        persist_application_decision=persist_decision,
    )
    assert not result.applied
    assert result.reason == "typed application rejected:retirement-effect-cardinality"
    assert writes == []
    assert "ACCEPTED" not in dispositions


@pytest.mark.parametrize("result_kind", ["ready", "research-required"])
def test_lead_retirement_applies_before_application_owned_formal_result(result_kind: str) -> None:
    from investment_strategy.scheduled_agent_application_bridge import (
        _application_owned_worker_result,
    )

    source = WorkerRequest(138, "lead", "resolve-question")
    close = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-update",
                "number": 418,
                "expected_head_sha": "b" * 40,
                "fields": {"state": "closed"},
            }
        ),
    }
    raw = _raw(
        role="lead",
        action="resolve-question",
        result_kind=result_kind,
        requested_effects=[close],
    )
    application_owned = _application_owned_worker_result(
        raw, source=source, change=_CHANGE, current_revision=_REVISION
    )
    batch = parse_effect_batch(application_owned, source)
    writes: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=lambda: _preflight(action="resolve-question"),
        effect_guard=lambda _effect: True,
        apply_effect=writes.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
    )
    assert result.applied, result.reason
    assert [effect.kind for effect in writes] == [
        "github-mutation",
        "issue-comment",
        "routing-transition",
    ]
    assert json.loads(writes[1].payload_json)["body"].startswith("ACTION_RESULT\n")


def test_effect_precondition_rejection_records_recovery_boundary() -> None:
    source = WorkerRequest(138, "executor", "implement-change")
    effect = StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-ready",
                "number": 178,
                "expected_head_sha": "b" * 40,
            },
            sort_keys=True,
        ),
    )
    batch = parse_effect_batch(
        _raw(
            result_kind="spec-blocker",
            requested_effects=[{"kind": effect.kind, "payload_json": effect.payload_json}],
        ),
        source,
    )
    rejection = effects.ApplicationRejection(
        effects.ApplicationRejectionKind.EFFECT_PRECONDITION_UNSATISFIED,
        expected='{"default_branch_revision":"expected"}',
        observed='{"disposition":"CONTRADICTORY","reason":"same-path overlap"}',
    )

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: False,
        apply_effect=lambda _effect: pytest.fail("rejected effect mutated"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        effect_rejection=lambda: rejection,
    )

    assert not result.applied
    evidence = getattr(result, "recovery_evidence", None)
    assert evidence is not None
    assert getattr(evidence, "failed_effect_index", None) == 0
    assert getattr(evidence, "completed_effect_indexes", None) == ()
    assert getattr(evidence, "mutation_status", None) == "not-complete"
    assert getattr(evidence, "unfinished_boundary", None) == "effect-precondition"
    assert getattr(evidence, "rejection", None) == rejection


def test_deferred_comment_keeps_original_accepted_effect_index_on_rejection() -> None:
    """Recovery evidence addresses the immutable batch, not the filtered apply list."""
    source = WorkerRequest(138, "executor", "implement-change")
    comment = {
        "kind": "issue-comment",
        "payload_json": json.dumps({"issue_number": 138, "body": "diagnostic checkpoint"}),
    }
    mutation = {
        "kind": "github-mutation",
        "payload_json": json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-ready",
                "number": 178,
                "expected_head_sha": "b" * 40,
            },
            sort_keys=True,
        ),
    }
    batch = parse_effect_batch(
        _raw(result_kind="spec-blocker", requested_effects=[comment, mutation]),
        source,
    )
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: False,
        apply_effect=lambda _effect: pytest.fail("failed guard performed a write"),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        defer_issue_comments=True,
    )

    assert result.reason == "effect precondition rejected"
    assert result.recovery_evidence is not None
    assert result.recovery_evidence.failed_effect_index == 1
    assert result.recovery_evidence.failed_effect_kind == "github-mutation"
    assert result.recovery_evidence.completed_effect_indexes == ()


def test_deferred_comment_preserves_original_completed_effect_ordinals() -> None:
    """A partial prefix uses accepted-batch indexes across both guard passes."""
    source = WorkerRequest(138, "executor", "implement-change")
    requested = [
        {
            "kind": "issue-comment",
            "payload_json": json.dumps({"issue_number": 138, "body": "checkpoint"}),
        }
    ]
    requested.extend(
        {
            "kind": "github-mutation",
            "payload_json": json.dumps(
                {
                    "issue_number": 138,
                    "operation": "pull-request-ready",
                    "number": number,
                    "expected_head_sha": "b" * 40,
                },
                sort_keys=True,
            ),
        }
        for number in (178, 179)
    )
    batch = parse_effect_batch(
        _raw(result_kind="spec-blocker", requested_effects=requested), source
    )
    guard_calls = 0
    applied: list[str] = []

    def guard(_effect: StagedEffect) -> bool:
        nonlocal guard_calls
        guard_calls += 1
        return guard_calls != 4

    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=guard,
        apply_effect=lambda effect: applied.append(effect.payload_json),
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        defer_issue_comments=True,
        apply_derived=False,
    )

    assert result.reason == "effect precondition rejected"
    assert len(applied) == 1
    assert result.recovery_evidence is not None
    evidence = result.recovery_evidence
    assert evidence.failed_effect_index == 2
    assert evidence.completed_effect_indexes == (1,)
    assert evidence.completed_effect_sha256 == (
        effects.hashlib.sha256(requested[1]["payload_json"].encode("utf-8")).hexdigest(),
    )


@pytest.mark.parametrize(
    ("checkpoint_revision", "expected_applied"),
    [("d" * 40, True), (_REVISION, False)],
)
def test_accepted_implementation_checkpoint_uses_verified_materialized_revision(
    checkpoint_revision: str, expected_applied: bool
) -> None:
    """Phase B binds checkpoint to proven target, not its obsolete accepted base."""
    materialized = "d" * 40
    requested = _implementation_checkpoint_effects()
    checkpoint = json.loads(requested[1]["payload_json"])
    checkpoint["body"] = checkpoint["body"].replace(
        f"Revision: {_REVISION}", f"Revision: {checkpoint_revision}"
    )
    requested[1]["payload_json"] = json.dumps(checkpoint)
    batch = parse_effect_batch(
        _raw(result_kind="more-implementation-required", requested_effects=requested),
        WorkerRequest(138, "executor", "implement-change"),
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        apply_derived=False,
        accepted_intent=True,
        durable_checkpoint_revision=materialized,
    )
    assert result.applied is expected_applied, result
    if expected_applied:
        assert applied == []  # The mocked postconditions are already complete.
    else:
        assert result.reason == "typed application rejected:implementation-checkpoint-incomplete"
        assert applied == []


def test_accepted_checkpoint_requires_proven_revision_before_comment_application() -> None:
    """A resumed accepted batch must not commit an obsolete-base checkpoint."""
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=_implementation_checkpoint_effects(),
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda effect: effect.kind != "issue-comment",
        current_revision=_REVISION,
        apply_derived=False,
        accepted_intent=True,
    )
    assert not result.applied
    assert result.reason == "typed application rejected:implementation-checkpoint-incomplete"
    assert applied == []


def test_accepted_checkpoint_can_defer_comments_until_target_is_proven() -> None:
    """Phase-A materialization can proceed without issuing its future checkpoint."""
    source = WorkerRequest(138, "executor", "implement-change")
    batch = parse_effect_batch(
        _raw(
            result_kind="more-implementation-required",
            requested_effects=_implementation_checkpoint_effects(),
        ),
        source,
    )
    applied: list[StagedEffect] = []
    result = apply_effect_batch(
        batch,
        fresh_preflight=_preflight,
        effect_guard=lambda _effect: True,
        apply_effect=applied.append,
        observe_postcondition=lambda _effect: True,
        current_revision=_REVISION,
        apply_derived=False,
        defer_issue_comments=True,
        accepted_intent=True,
    )
    assert result.applied, result
    assert applied == []  # An accepted and observed carrier must not replay.


def test_issue_comment_recovery_refuses_shifted_history_before_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A deletion between offset pages must not hide an older exact comment."""
    body = "SLICE_CHECKPOINT\\nWorkflow: #322\\nChange: restore-no-work-idle-discovery"
    existing = {
        "id": 999,
        "body": body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    original_first_page = [{"id": n + 1000, "body": "unrelated"} for n in range(100)]
    shifted_first_page = original_first_page[1:] + [existing]
    first_page_reads = 0
    requests: list[tuple[str, str]] = []

    def read(
        _repo: str,
        _token: str,
        api_path: str,
        *,
        method: str = "GET",
        **_kwargs: object,
    ) -> object:
        nonlocal first_page_reads
        requests.append((api_path, method))
        if method != "GET":
            pytest.fail("changing page boundary must not permit duplicate comment POST")
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc":
            first_page_reads += 1
            return original_first_page if first_page_reads == 1 else shifted_first_page
        if api_path == "issues/322/comments?per_page=100&sort=created&direction=desc&page=2":
            return []
        raise AssertionError(f"unexpected request: {method} {api_path}")

    monkeypatch.setattr(effects, "_github_json", read)
    adapter = GitHubEffectAdapter(
        "royhsu-work/investment-strategy",
        "token",
        WorkerRequest(322, "executor", "implement-change"),
        authorized_change="restore-no-work-idle-discovery",
    )
    effect = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 322, "body": body}),
    )
    with pytest.raises(RuntimeError, match="changed"):
        adapter.apply(effect)
    assert first_page_reads >= 2
    assert not any(method == "POST" for _, method in requests)


def test_unknown_materialization_guard_preserves_unqualified_source_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing authoritative read must never become retryable missing work."""
    source = WorkerRequest(138, "executor", "implement-change")
    adapter = GitHubEffectAdapter(
        "royhsu-work/investment-strategy",
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        accepted_intent=True,
    )
    observation = GitHubIssueObservation(
        issue_number=138,
        change=_CHANGE,
        routing=("executor", "implement-change"),
        state="open",
        created_order=1,
        authoritative=True,
    )
    monkeypatch.setattr(adapter, "_authorized_issue_observation", lambda: observation)
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    monkeypatch.setattr(adapter, "_default_branch_revision", lambda _name: _REVISION)
    monkeypatch.setattr(
        effects,
        "find_materialization_payload",
        lambda *_args: effects.MaterializationRequest(
            138,
            _CHANGE,
            _CHANGE,
            f"agent/{_CHANGE}",
            _REVISION,
            "Immutable accepted intent",
            (),
            353,
        ),
    )
    monkeypatch.setattr(
        effects,
        "prove_materialization",
        lambda *_args, **_kwargs: MaterializationProof(
            "UNKNOWN", reason="authoritative GitHub read unavailable"
        ),
    )

    assert not adapter._guard_github_mutation({"operation": "application-materialize"})
    rejection = adapter.effect_rejection()
    assert rejection is not None
    assert rejection.classification == effects.ApplicationRejectionKind.OBSERVATION_UNQUALIFIED
    assert json.loads(rejection.observed)["disposition"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("materialization_proven", "checkpoint_proven"),
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_legacy_322_completed_materialization_does_not_launder_unknown_checkpoint(
    monkeypatch: pytest.MonkeyPatch,
    materialization_proven: bool,
    checkpoint_proven: bool,
) -> None:
    """Only independent positive proofs discharge each of the two original obligations."""

    source = WorkerRequest(322, "executor", "implement-change")
    change = "restore-no-work-idle-discovery"
    base = "82d5fc44d3ce2838c2dedd77b2440d5bce3ee5dc"
    materialize = {
        "issue_number": 322,
        "operation": "application-materialize",
        "expected_change": change,
        "change": change,
        "branch": "agent/restore-no-work-idle-discovery-continuation-347",
        "base_sha": base,
        "message": "Bind slice checkpoints to materialized revision",
        "files": [
            {
                "path": "openspec/changes/restore-no-work-idle-discovery/tasks.md",
                "blob_sha": "2594608f200ebc1789ed6cccd5b56d4824aeaa7f",
                "expected_sha": "2594608f200ebc1789ed6cccd5b56d4824aeaa7f",
            },
            {
                "path": "src/investment_strategy/scheduled_agent_application_bridge.py",
                "blob_sha": "881225c59e1567b86722d2cb7ef28b62afc8e668",
                "expected_sha": "dbc17a3e0f7c55a677432d2d53e377fa86ac4435",
            },
            {
                "path": "src/investment_strategy/scheduled_agent_effects.py",
                "blob_sha": "111aa2e1ac595c6fc14d685ad6d92fafcbc56a66",
                "expected_sha": "f54065ad27c4a9da17a0c61a5b2d332ba18f73a2",
            },
            {
                "path": "src/investment_strategy/scheduled_agent_merge_acceptance.py",
                "blob_sha": "ef87c30b0788411d9e3f53d7ae61584657b49f39",
                "expected_sha": "4d3f943a2654b3ee55f63c12eea4feca4545c422",
            },
            {
                "path": "tests/test_scheduled_agent_application_bridge.py",
                "blob_sha": "0aec9fcd9513c7779a40430e39a299a849972a17",
                "expected_sha": "1dcb0527e9e6b2807050636dafaea777c78455ba",
            },
            {
                "path": "tests/test_scheduled_agent_effects.py",
                "blob_sha": "06a50d199f655af8fa082cd9352bf6c883dad35e",
                "expected_sha": "a84065b222bb18b8adb56113b866484743f0e1a2",
            },
        ],
        "pr_number": 353,
    }
    checkpoint = "\n".join(
        (
            "SLICE_CHECKPOINT",
            "Workflow: #322",
            f"Change: {change}",
            "Action: implement-change",
            "Role: executor",
            "Completed-Tasks: 0.23, 0.24, 0.25, 0.26",
            f"Revision: {base}",
            "Application-Correlation: pending-application-binding",
            "Gate-Evidence: Exact-head reproduction isolated stale checkpoint binding; "
            "exact-blob Ruff check and format now pass after correcting three formatter diffs; "
            "patched behavioral checks, compileall, and diff check pass; exact pytest "
            "and Mypy must pass before acceptance",
            "Remaining-Approved-Boundary: Independent exact-head implementation review "
            "and merge remain; 0D tasks 0.27-0.30, advisory 2.6, Human wait 2.7, "
            "parent finalize/archive, genuine native Scheduled Task acceptance, "
            "and post-terminal NO_WORK acceptance remain",
        )
    )
    raw = _raw(
        issue_number=322,
        change=change,
        result_kind="ready",
        requested_effects=[
            {
                "kind": effects.GITHUB_MUTATION_KIND,
                "payload_json": json.dumps(materialize, sort_keys=True),
            },
            {
                "kind": "issue-comment",
                "payload_json": json.dumps({"issue_number": 322, "body": checkpoint}),
            },
        ],
    )
    observed: list[str] = []
    formal_correlation = effects.formal_application_correlation(
        source,
        change=change,
        result_kind="ready",
        current_revision="f" * 40,
        request_comment_id=6019133874,
    )

    # The historical source remains UNKNOWN. A positive old target here is
    # hypothetical proof-isolation coverage, never a claim that #322 has one.
    target = (
        ValidationResourceTarget(
            repository="royhsu-work/investment-strategy",
            revision="b" * 40,
            correlation="effect-request-322",
            pr_number=353,
            change=change,
            branch="agent/restore-no-work-idle-discovery-continuation-347",
            validation_required=True,
        )
        if materialization_proven
        else None
    )
    monkeypatch.setattr(
        effects,
        "_fresh_materialization_target",
        lambda *_args, **_kwargs: target,
    )

    def observe_checkpoint(self: GitHubEffectAdapter, effect: StagedEffect) -> bool:
        assert self.pending_application_correlation == formal_correlation
        observed.append(effect.kind)
        payload = effects._effect_payload(effect)
        assert payload is not None
        body = cast(str, payload["body"])
        # The durable Application checkpoint is bound to its proven carrier
        # head, not the obsolete revision in the accepted worker template.
        return checkpoint_proven and f"Revision: {'b' * 40}" in body

    monkeypatch.setattr(GitHubEffectAdapter, "observe_postcondition", observe_checkpoint)
    complete = effects.consequence_postconditions_complete(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        authorized_change=change,
        request_comment_id=6019133874,
        accepted_authorization_revision="ac7aebd7c2ac81b3227986350544307cadb221cc",
        accepted_intent=True,
        observed_application_correlation=formal_correlation,
    )
    assert complete is (materialization_proven and checkpoint_proven)
    assert observed == (["issue-comment", "issue-comment"] if materialization_proven else [])


@pytest.mark.parametrize(
    ("original_durable", "rebound_durable", "expected"),
    [(False, False, False), (True, False, False), (False, True, True), (True, True, False)],
)
def test_read_only_checkpoint_completion_accepts_one_exact_revision_binding(
    monkeypatch: pytest.MonkeyPatch,
    original_durable: bool,
    rebound_durable: bool,
    expected: bool,
) -> None:
    """A prior durable checkpoint and a head-rebound one must never both pass."""
    source = WorkerRequest(322, "executor", "implement-change")
    original, materialized = "3" * 40, "4" * 40
    effect = StagedEffect(
        "issue-comment",
        json.dumps(
            {
                "issue_number": 322,
                "body": "SLICE_CHECKPOINT\nWorkflow: #322\n"
                f"Revision: {original}\nApplication-Correlation: pending",
            },
            sort_keys=True,
        ),
    )
    adapter = GitHubEffectAdapter(
        "owner/repo",
        _TEST_TOKEN,
        source,
        authorized_change=_CHANGE,
        current_revision=_REVISION,
        expected_result_kind="ready",
        request_comment_id=902,
        accepted_intent=True,
    )
    observed: list[str] = []

    def observe(_self: GitHubEffectAdapter, candidate: StagedEffect) -> bool:
        payload = effects._effect_payload(candidate)
        assert payload is not None
        body = cast(str, payload["body"])
        observed.append(body)
        return (original_durable and f"Revision: {original}" in body) or (
            rebound_durable and f"Revision: {materialized}" in body
        )

    monkeypatch.setattr(GitHubEffectAdapter, "observe_postcondition", observe)
    assert (
        effects._bound_checkpoint_postcondition(
            effect,
            adapter=adapter,
            materialized_revision=materialized,
        )
        is expected
    )
    assert len(observed) == 2
    assert f"Revision: {original}" in observed[0]
    assert f"Revision: {materialized}" in observed[1]


@pytest.mark.xfail(
    strict=True,
    raises=TypeError,
    reason="G2 RED: canonical forward correction satisfaction interface is not yet implemented",
)
def test_legacy_322_untrusted_forward_mapping_cannot_release_original_effects() -> None:
    """RED: the canonical consumer has no independently verified correction seam.

    A new materialization witness must not be mistaken for the old physical
    witness, nor can it discharge the separately accepted SLICE_CHECKPOINT.
    This is a pre-review contract test, not a fabricated live correction.
    """
    source = WorkerRequest(322, "executor", "implement-change")
    change = "restore-no-work-idle-discovery"
    materialize = StagedEffect(
        kind=effects.GITHUB_MUTATION_KIND,
        payload_json=json.dumps(
            {"issue_number": 322, "operation": "application-materialize"},
            sort_keys=True,
        ),
    )
    checkpoint = StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps(
            {"issue_number": 322, "body": "SLICE_CHECKPOINT\nWorkflow: #322"},
            sort_keys=True,
        ),
    )
    raw = _raw(
        issue_number=322,
        change=change,
        result_kind="ready",
        requested_effects=[
            {"kind": effect.kind, "payload_json": effect.payload_json}
            for effect in (materialize, checkpoint)
        ],
    )
    # In production this input must be independently reconstructed from
    # current reviewed GitHub sources, never accepted on its own assertion.
    accepted_decision_sha256 = "9c545558249285ec6d4fa632970dfa7157774d75bf2b6e46889e240a175cbd54"
    correction_mapping = {
        "original_request_comment_id": 6019133874,
        "accepted_decision_sha256": accepted_decision_sha256,
        "human_decision_comment_id": 6313995887,
        "change": change,
        "bindings": [
            {
                "ordinal": index,
                "original_payload_sha256": hashlib.sha256(
                    effect.payload_json.encode("utf-8")
                ).hexdigest(),
                "obligation": obligation,
            }
            for index, (effect, obligation) in enumerate(
                ((materialize, "materialization"), (checkpoint, "slice-checkpoint"))
            )
        ],
    }
    canonical_postconditions = cast(
        Callable[..., bool], effects.consequence_postconditions_complete
    )
    assert not canonical_postconditions(
        raw,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=_TEST_TOKEN,
        current_revision=_REVISION,
        authorized_change=change,
        request_comment_id=6019133874,
        accepted_authorization_revision="ac7aebd7c2ac81b3227986350544307cadb221cc",
        accepted_intent=True,
        forward_correction_satisfaction=correction_mapping,
    )


@pytest.mark.parametrize("case", ["exact", "wrong-tree", "stale-default", "no-proof"])
def test_open_overlap_merge_consumes_exact_independent_review_projection(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from investment_strategy import scheduled_agent_validation_resource as validation

    repository, issue, number = "royhsu-work/investment-strategy", 138, 353
    change = _CHANGE
    head = "a" * 40
    tree = "b" * 40
    source = WorkerRequest(issue, "executor", "merge-implementation-pr")
    adapter = GitHubEffectAdapter(
        repository, "", source, authorized_change=change, current_revision=_REVISION
    )
    pr = {
        "number": number,
        "state": "open",
        "merged": False,
        "body": f"Refs #{issue}",
        "draft": False,
        "head": {"sha": head, "ref": f"agent/{change}", "repo": {"full_name": repository}},
        "base": {"ref": "main", "sha": _REVISION, "repo": {"full_name": repository}},
    }
    decision = SimpleNamespace(
        disposition="RECONCILIATION_REQUIRED",
        qualified=False,
        head_sha=head,
        reason="initial-carrier-requires-default-reconciliation",
        branch=f"agent/{change}",
        default_branch="main",
        default_revision=_REVISION,
    )
    monkeypatch.setattr(adapter, "_default_branch_revision", lambda *_: _REVISION)
    monkeypatch.setattr(effects, "qualify_implementation_carrier", lambda **_: decision)
    monkeypatch.setattr(
        effects,
        "current_reviewed_implementation_head",
        lambda *_, **__: (
            SimpleNamespace(
                head_sha=head,
                merged_sha=None,
                default_revision=_REVISION if case != "stale-default" else "f" * 40,
                integration_tree=tree if case != "wrong-tree" else "f" * 40,
            )
            if case != "no-proof"
            else None
        ),
    )

    def projection(candidate: object, **kwargs: object) -> object:
        assert candidate is decision
        assert kwargs["expected_head"] == head
        assert kwargs["expected_default"] == _REVISION
        return validation.OpenSpecReviewProjection(
            repository,
            number,
            change,
            f"agent/{change}",
            head,
            "main",
            _REVISION,
            "c" * 40,
            tree,
        )

    monkeypatch.setattr(validation, "_prove_clean_diverged_openspec_target", projection)
    observation = SimpleNamespace(change=change, routing=("executor", "merge-implementation-pr"))
    assert adapter._pull_request_matches_source(
        pr, number, cast(GitHubIssueObservation, observation), "main"
    ) is (case == "exact")


@pytest.mark.parametrize("wrong", [None, "parent", "tree", "absent-review"])
def test_fresh_effect_adapter_reads_back_projected_merge_without_old_process(
    monkeypatch: pytest.MonkeyPatch, wrong: str | None
) -> None:
    repository = "royhsu-work/investment-strategy"
    head, tree, merged = "a" * 40, "b" * 40, "c" * 40
    source = WorkerRequest(138, "executor", "merge-implementation-pr")
    adapter = GitHubEffectAdapter(
        repository,
        "",
        source,
        authorized_change=_CHANGE,
        current_revision=merged,
        accepted_intent=True,
    )
    branch = f"agent/{_CHANGE}"
    pr = {
        "number": 353,
        "state": "closed",
        "merged": True,
        "draft": False,
        "merged_at": "2026-12-07T13:15:00Z",
        "merge_commit_sha": merged,
        "head": {"sha": head, "ref": branch, "repo": {"full_name": repository}},
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }
    point = SimpleNamespace(change=_CHANGE, routing=(source.role, source.action))
    monkeypatch.setattr(adapter, "_authorized_issue_observation", lambda *_: point)
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    monkeypatch.setattr(adapter, "_default_branch_revision", lambda *_: merged)
    monkeypatch.setattr(
        effects,
        "qualify_implementation_carrier",
        lambda **_: SimpleNamespace(
            disposition="HISTORICAL_MERGED",
            qualified=False,
            head_sha=head,
            branch=branch,
        ),
    )
    monkeypatch.setattr(
        effects,
        "current_reviewed_implementation_head",
        lambda *_, **__: (
            None
            if wrong == "absent-review"
            else SimpleNamespace(
                head_sha=head,
                merged_sha=None,
                default_revision=_REVISION,
                integration_tree=tree,
            )
        ),
    )
    reads = []

    def read(_repo: str, _token: str, path: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET"
        reads.append(path)
        if path == "pulls/353":
            return pr
        if path == f"git/commits/{merged}":
            return {
                "sha": merged,
                "tree": {"sha": tree if wrong != "tree" else "f" * 40},
                "parents": [{"sha": _REVISION if wrong != "parent" else "f" * 40}, {"sha": head}],
            }
        pytest.fail(f"unexpected read {path}")

    monkeypatch.setattr(effects, "_github_json", read)
    payload = {"operation": "pull-request-merge", "number": 353, "expected_head_sha": head}
    staged = StagedEffect("github-mutation", json.dumps(payload))
    assert not adapter._merge_projections
    assert adapter._observe_github_mutation(staged, payload) is (wrong is None)
    assert reads == ["pulls/353"] + ([] if wrong == "absent-review" else [f"git/commits/{merged}"])


def test_closed_merge_readback_cannot_offer_carrier_if_reobservation_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(159, "executor", "merge-implementation-pr")
    head = "b" * 40
    adapter = GitHubEffectAdapter(
        "owner/repo",
        "",
        source,
        authorized_change="prevent-native-closing-bypass",
        current_revision=_REVISION,
    )
    payload = {
        "issue_number": 159,
        "operation": "pull-request-merge",
        "number": 167,
        "expected_head_sha": head,
        "merge_method": "merge",
        "readback_only": True,
    }
    effect = StagedEffect("github-mutation", json.dumps(payload))
    monkeypatch.setattr(
        adapter,
        "_authorized_issue_observation",
        lambda: SimpleNamespace(change="prevent-native-closing-bypass"),
    )
    monkeypatch.setattr(
        adapter,
        "_source_pull_request",
        lambda *_a, **_kw: {"state": "open", "merged": False, "head": {"sha": head}},
    )
    monkeypatch.setattr(
        adapter,
        "_carrier_plan_for_github_mutation",
        lambda *_: pytest.fail("readback tried to authorize a Carrier"),
    )
    monkeypatch.setattr(
        effects,
        "_github_json",
        lambda *_a, **_kw: pytest.fail("unexpected GitHub operation"),
    )
    assert not adapter._guard_github_mutation(payload)
    assert adapter.carrier_plan_if_required(effect) is None
    assert not adapter._observe_github_mutation(effect, payload)
    with pytest.raises(RuntimeError, match="merge.*readback"):
        adapter._apply_github_mutation(effect, payload)


def test_closed_merge_adapter_keeps_early_accepted_native_object_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = "owner/repo"
    change = "prevent-native-closing-bypass"
    source = WorkerRequest(159, "executor", "merge-archive-pr")
    branch = f"agent/archive-{change}"
    head = "b" * 40
    settled = "c" * 40
    competing = "d" * 40
    plan = make_carrier_plan(
        repository=repo,
        issue_number=159,
        change=change,
        action=source.action,
        authorization_revision=_REVISION,
        operation="pull-request-merge",
        target={"pull_request_number": 167},
        expected={},
        requested={"expected_head_sha": head, "merge_method": "merge"},
        expected_postcondition={},
    )
    adapter = GitHubEffectAdapter(
        repo,
        "",
        source,
        authorized_change=change,
        current_revision=competing,
        request_comment_id=900,
        accepted_intent=True,
    )
    adapter.bind_settled_merge(
        SettledMergeCarrier(
            QualifiedCarrierPlan(900, 901, 1, 902, "0" * 64, plan), settled, "e" * 40
        )
    )
    observation = SimpleNamespace(change=change)
    pr = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "body": "Refs #159",
        "merge_commit_sha": settled,
        "merged_at": "2026-08-27T06:00:00Z",
        "head": {"ref": branch, "sha": head, "repo": {"full_name": repo}},
        "base": {"ref": "main", "repo": {"full_name": repo}},
    }
    monkeypatch.setattr(adapter, "_authorized_issue_observation", lambda: observation)
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    monkeypatch.setattr(effects, "_github_json", lambda *_a, **_kw: pr)
    payload = {
        "issue_number": 159,
        "operation": "pull-request-merge",
        "number": 167,
        "expected_head_sha": head,
        "merge_method": "merge",
    }
    effect = StagedEffect("github-mutation", json.dumps(payload))
    assert adapter._observe_github_mutation(effect, payload)
    pr["merge_commit_sha"] = competing
    assert not adapter._observe_github_mutation(effect, payload)
    assert adapter.carrier_plan_if_required(effect) is None
    with pytest.raises(RuntimeError, match="merge source became stale"):
        adapter._apply_github_mutation(effect, payload)
