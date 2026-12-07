"""Projected-review reentry must not reauthorize the old Accepted intent."""

import base64
import hashlib
import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_formal_qualification as formal_view
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy.scheduled_agent_action_model import next_action
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from tests.test_issue_comment_bridge import (
    _application_decision_comment,
    _event,
    _formal_frontier_comment,
    _frontier_lifecycle,
    _qualified_recovery_fixture,
)
from tests.test_scheduled_agent_application_bridge import _preflight

REPO = "owner/repo"
SOURCE = WorkerRequest(529, "reviewer", "review-openspec")
CHANGE = "current-change-review"
HEAD = "b" * 40
OLD = "c" * 40
NEW = "d" * 40
TREE = "e" * 40


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("first-formal-never-called", "ABORTED"),
        ("formal-durable-successor-never-called", "NONE"),
        ("formal-durable-readback-control", "RESUMABLE"),
        ("formal-durable-earlier-lead-revision", "NONE"),
        ("formal-durable-direct-review", "NONE"),
        ("head-moved-default-same", "ABORTED"),
        ("not-stale", "RESUMABLE"),
        ("route-moved", "INVALID"),
        ("default-get-unavailable", "RESUMABLE"),
        ("formal-write-outcome-unknown", "RESUMABLE"),
        ("prior-attempt-inventory-unknown", "RESUMABLE"),
    ],
)
def test_native_readonly_owner_ends_only_the_exact_stale_review_intent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str, expected: str
) -> None:
    evidence = (
        "Direct exact review with no integration projection."
        if case == "formal-durable-direct-review"
        else f"Default-Branch-Revision: {OLD} Integration-Tree: {TREE}"
    )
    raw = json.dumps(
        {
            "issue_number": SOURCE.issue_number,
            "role": SOURCE.role,
            "action": SOURCE.action,
            "change": CHANGE,
            "result_kind": "pass",
            "evidence_ref": f"https://github.com/{REPO}/commit/{HEAD}",
            "result_content": evidence,
            "requested_effects": [],
            "_semantic_intent_version": 2,
        }
    )
    attempt = OLD if case in {"not-stale", "head-moved-default-same"} else NEW
    formal_body = "\n".join(
        (
            "REVIEW_RESULT",
            f"Workflow: #{SOURCE.issue_number}",
            f"Change: {CHANGE}",
            f"Action: {SOURCE.action}",
            f"Role: {SOURCE.role}",
            "Result: PASS",
            f"Revision: {HEAD}",
            f"Default-Branch-Revision: {OLD}",
            f"Evidence: {evidence}",
            "Application-Correlation: "
            + app.formal_application_correlation(
                SOURCE,
                change=CHANGE,
                result_kind="pass",
                current_revision=OLD,
                request_comment_id=90,
            ),
            "Repository-derived successor: Executor / implement-change",
        )
    )
    formal = effects.StagedEffect(
        "issue-comment",
        json.dumps(
            {
                "issue_number": SOURCE.issue_number,
                "body": formal_body,
            }
        ),
    )
    batch = effects.parse_effect_batch(raw, SOURCE, authorized_change=CHANGE)
    assert batch.typed_result is not None
    successor = effects.derived_transition_effect(
        issue_number=SOURCE.issue_number,
        change=CHANGE,
        successor=next_action(batch.typed_result.action, batch.typed_result.result),
    )
    durable = case.startswith("formal-durable-")
    unknown = case == "formal-write-outcome-unknown"
    attempted = (formal, successor) if durable else (formal,)
    index = len(attempted) - 1

    def key(effect: effects.StagedEffect) -> str:
        return hashlib.sha256(effect.payload_json.encode()).hexdigest()

    failure = {
        "reason": "effect precondition became stale",
        "mutation_status": "unknown" if unknown else "not-complete",
        "unfinished_boundary": "effect-reconciliation" if unknown else "effect-precondition",
        "failed_effect_index": index,
        "failed_effect_kind": attempted[-1].kind,
        "failed_effect_sha256": key(attempted[-1]),
        "completed_effect_indexes": [0] if durable else [],
        "completed_effect_sha256": [key(formal)] if durable else [],
        "rejection": None if unknown else {"classification": "effect-precondition-unsatisfied"},
        "operation_stage": "AFTER-WRITE" if unknown else "BEFORE-WRITE",
        "write_call_entered": unknown,
        "attempt_revision": OLD,
        "attempted_effects": [
            {"kind": row.kind, "payload_json": row.payload_json, "derived": row.derived}
            for row in attempted
        ],
    }
    ingress_time = "2026-09-19T00:00:00Z"
    ingress = {
        "id": 90,
        "body": (
            f"EFFECT_REQUEST\nAuthorization-Revision: {OLD}\nWorker-Result-B64: "
            + base64.b64encode(raw.encode()).decode()
        ),
        "created_at": ingress_time,
        "updated_at": ingress_time,
        "issue_url": f"https://api.github.com/repos/{REPO}/issues/142",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    acceptance = _application_decision_comment(ingress, comment_id=91)
    acceptance.update(
        created_at="2026-09-19T00:01:00Z",
        updated_at="2026-09-19T00:01:00Z",
        issue_url=f"https://api.github.com/repos/{REPO}/issues/529",
    )
    record = dispatch.parse_application_decision(acceptance["body"])
    assert record is not None
    digest = hashlib.sha256(str(acceptance["body"]).encode()).hexdigest()
    recovery = replace(
        _qualified_recovery_fixture(continuation_eligible=True),
        request_comment_id=90,
        run_id=777,
        job_id=888,
        accepted_decision_sha256=digest,
        document={
            "prior_failure_evidence_sha256": [],
            "trigger_comment_id": 90,
            "failure_evidence": failure,
            "issue_number": SOURCE.issue_number,
            "role": SOURCE.role,
            "action": SOURCE.action,
            "authorization_revision": OLD,
        },
    )
    monkeypatch.setattr(app, "_accepted_worker_result_for_continuation", lambda **_: raw)
    monkeypatch.setattr(app, "_qualified_physical_original_accepted_effects", lambda **_: batch)
    monkeypatch.setattr(dispatch, "_qualified_carrier_for_application_run", lambda *_a, **_k: None)
    monkeypatch.setattr(dispatch, "read_application_recovery_artifact", lambda *_a, **_k: recovery)

    calls = 0
    formal_observed: list[int] = []
    witness_indexes: list[int] = []
    read_history = app._read_accepted_never_called_evidence

    def observe_history(**kwargs: object) -> app.AcceptedNeverCalledEvidence:
        witness = read_history(**kwargs)  # type: ignore[arg-type]
        if isinstance(witness, app.CompleteNeverCalledWitness):
            witness_indexes.append(witness.target_index)
        return witness

    monkeypatch.setattr(app, "_read_accepted_never_called_evidence", observe_history)
    next_ingress: list[dict[str, object]] = []
    next_acceptance: list[dict[str, object]] = []

    def runs(*_a: object, **_k: object) -> tuple[dict[str, object], ...] | None:
        nonlocal calls
        if _a[2] == 95:
            return ({"id": 779, "run_attempt": 1, "status": "in_progress", "head_sha": NEW},)
        calls += 1
        if case == "prior-attempt-inventory-unknown" and calls > 1:
            return None
        return ({"id": 777, "run_attempt": 1, "status": "completed", "head_sha": OLD},)

    monkeypatch.setattr(dispatch, "_application_runs", runs)
    monkeypatch.setattr(app, "_paged_github_list", lambda *_a: [{"number": 530}])
    monkeypatch.setattr(
        app,
        "qualify_change_carrier",
        lambda **_: ImplementationCarrierQualification(
            "QUALIFIED",
            "fixture",
            REPO,
            SOURCE.issue_number,
            CHANGE,
            SOURCE.action,
            530,
            f"agent/{CHANGE}",
            NEW if case == "head-moved-default-same" else HEAD,
            "main",
            attempt,
        ),
    )
    body = {
        "id": 702,
        "created_at": "2026-09-19T00:02:00Z",
        "updated_at": "2026-09-19T00:02:00Z",
        "body": formal_body,
        "issue_url": f"https://api.github.com/repos/{REPO}/issues/529",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }

    def read(_repository: str, _token: str, path: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET"
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}]}
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            if case == "default-get-unavailable":
                raise OSError("read failed")
            return {"object": {"type": "commit", "sha": attempt}}
        if path == "issues/529/comments?per_page=100&sort=created&direction=desc":
            return [body] if durable else []
        if path == "issues/comments/90":
            return ingress
        if path == "issues/comments/91":
            return acceptance
        if path == "issues/comments/702":
            formal_observed.append(702)
            return body
        if path == "issues/529":
            return {
                "number": 529,
                "state": "open",
                "title": "review",
                "created_at": "2026-09-17T00:00:00Z",
                "closed_at": None,
                "body": f"Change: {CHANGE}",
                "labels": [
                    {
                        "name": "action:implement-change"
                        if case == "route-moved"
                        else "action:review-openspec"
                    }
                ],
            }
        raise AssertionError(path)

    monkeypatch.setattr(effects, "_github_json", read)
    lead_revision = "f" * 40 if case == "formal-durable-earlier-lead-revision" else OLD
    proposal = _formal_frontier_comment(
        80,
        action="propose-change",
        role="lead",
        result="ready-for-openspec-review",
        successor="Reviewer / review-openspec",
        request_id=79,
        change=CHANGE,
        issue_number=529,
        revision=lead_revision,
    )
    timeline = _frontier_lifecycle([(80, "propose-change", "review-openspec")])
    if durable:
        timeline.append({"id": 702, "event": "commented", "created_at": body["created_at"]})
    shard_body = _event()
    shard, event_file, result_file = 142, tmp_path / "event.json", tmp_path / "result.json"
    event_file.write_text(json.dumps(shard_body), encoding="utf-8")
    event_comment = shard_body["comment"]
    assert isinstance(event_comment, dict)
    dispatch_comment = {**event_comment, "created_at": "2026-12-07T06:50:00Z"}

    # Existing closing step owns output. No request/review/label writes are mocked.
    def runtime_read(repository: str, token: str, path: str, **kwargs: object) -> object:
        if path.startswith(f"issues/{shard}/comments?"):
            return [dispatch_comment, ingress]
        if path.startswith("issues/529/comments?") and "direction=desc" not in path:
            return [proposal, acceptance, *([body] if durable else []), *next_acceptance]
        if path.startswith("issues/comments?"):
            return [ingress, acceptance, *next_ingress, *next_acceptance]
        if path.startswith("issues/529/timeline?"):
            return timeline
        if path in {f"compare/{OLD}...{NEW}", f"compare/{lead_revision}...{NEW}"}:
            return {"status": "ahead", "base_commit": {"sha": path.split("/")[1].split("...")[0]}}
        return read(repository, token, path, **kwargs)

    if durable:
        # Real formal/lifecycle contract: this historical payload is valid,
        # but the actual Reviewer label has not become its Executor successor.
        issue = read(REPO, "token", "issues/529")
        assert isinstance(issue, dict)
        receipt = dispatch.parse_formal_result(body, current_revision=attempt)
        assert receipt is not None and receipt.valid
        monkeypatch.setattr(
            dispatch,
            "_causal_application_runs",
            lambda *_args, **_kwargs: (
                {
                    "id": 777,
                    "run_attempt": 1,
                    "status": "completed",
                    "head_sha": OLD,
                    "display_title": dispatch.render_application_run_name(90),
                },
            ),
        )
        observed = dispatch._observe_stale_unrouted_review_effect(
            REPO,
            "token",
            event=receipt,
            comments=(proposal, acceptance, body),
            current_revision=attempt,
            read=runtime_read,
        )
        assert observed is not None
        assert observed.formal_comment_id == 702 and observed.accepted_decision_sha256 == digest
        assert observed.current_head == HEAD and observed.current_revision == attempt
        assert observed.successor_proof.obligation == "SUCCESSOR"
        assert observed.successor_proof.frontier_index == 1
        formal_observed.clear()
        witness_indexes.clear()
        frontier, qualified = dispatch._derive_frontier(
            repository=REPO,
            token=REPO,
            source=SOURCE,
            current_issue=issue,
            issue_comments=(proposal, acceptance, body),
            lifecycle_events=tuple(timeline),
            current_revision=attempt,
            read=runtime_read,
        )
        assert qualified and frontier is not None
        assert frontier.decision.historical_unrouted_openspec_review is not None
        monkeypatch.setattr(dispatch, "_github_json", runtime_read)
        observed_issue = runtime.normalize_github_issue(issue)
        assert observed_issue is not None
        runtime_result = runtime._qualify_current_observation(
            observed_issue,
            (proposal, acceptance, body),
            tuple(timeline),
            attempt,
            ((OLD, attempt),),
            repository=REPO,
            token=REPO,
        )
        assert runtime_result.current_state_provenance is dispatch.ObservationProvenance.QUALIFIED
        formal_observed.clear()
        witness_indexes.clear()
    if case in {"first-formal-never-called", "head-moved-default-same"}:
        issue = read(REPO, "token", "issues/529")
        assert isinstance(issue, dict)
        result = dispatch._derive_frontier(
            repository=REPO,
            token=REPO,
            source=SOURCE,
            current_issue=issue,
            issue_comments=(proposal, acceptance),
            lifecycle_events=tuple(timeline),
            current_revision=attempt,
            read=runtime_read,
        )
        assert result[1], result
    completion = dispatch.qualify_application_completion(
        REPO,
        "token",
        source=SOURCE,
        current_revision=attempt,
        read=runtime_read,
    )
    if durable:
        assert formal_observed and set(formal_observed) == {702}
        assert witness_indexes and set(witness_indexes) == {1}
        assert completion.state == "NONE", completion
        assert record.authorization_revision == OLD
        if case == "formal-durable-readback-control":
            assert observed is not None
            _check_shared_formal_view(
                proposal=proposal,
                acceptance=acceptance,
                receipt=body,
                timeline=timeline,
                proof=observed.successor_proof,
                accepted_digest=digest,
            )
            return
    assert (completion.state, record.authorization_revision) == (expected, OLD), completion
    if unknown or case == "prior-attempt-inventory-unknown":
        assert completion.reason == "application-completion-read-only-observing"
    if case not in {
        "first-formal-never-called",
        "formal-durable-successor-never-called",
        "formal-durable-earlier-lead-revision",
        "formal-durable-direct-review",
    }:
        return
    monkeypatch.setattr(dispatch, "_github_json", runtime_read)
    monkeypatch.setattr(
        dispatch,
        "acquire_current_github_preflight",
        lambda *_: _preflight(action=SOURCE.action, issue_number=529, change=CHANGE),
    )
    # The function default captured the real GitHub reader at import. The
    # public proof algorithm still runs against fixture GETs, not live GitHub.
    qualify = dispatch.qualify_application_completion
    monkeypatch.setattr(
        dispatch,
        "qualify_application_completion",
        lambda *a, **kw: qualify(*a, **kw, read=runtime_read),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", NEW)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "dispatch",
            "--event-path",
            str(event_file),
            "--revision",
            NEW,
            "--result-payload",
            str(result_file),
            "--github-output",
            str(tmp_path / "outputs"),
        ],
    )
    assert dispatch.main() == 0
    transport = json.loads(result_file.read_text(encoding="utf-8"))
    assert (transport["disposition"], transport["issue_number"], transport["action"]) == (
        "AUTHORIZE",
        529,
        "review-openspec",
    ), transport
    assert "application_continuation" not in transport

    # Once the separately authorized current Reviewer is accepted, the exact
    # old no-call observation no longer competes with the newer native ingress.
    fresh_at = "2026-09-20T00:00:00Z"
    new_raw = raw.replace(OLD, NEW)
    fresh_ingress = {
        **ingress,
        "id": 95,
        "body": f"EFFECT_REQUEST\nAuthorization-Revision: {NEW}\nWorker-Result-B64: "
        + base64.b64encode(new_raw.encode()).decode(),
        "created_at": fresh_at,
        "updated_at": fresh_at,
    }
    fresh_acceptance = _application_decision_comment(fresh_ingress, comment_id=96)
    fresh_acceptance.update(
        created_at="2026-09-20T00:01:00Z",
        updated_at="2026-09-20T00:01:00Z",
        issue_url=f"https://api.github.com/repos/{REPO}/issues/529",
    )
    next_ingress.append(fresh_ingress)
    next_acceptance.append(fresh_acceptance)
    next_completion = qualify(REPO, "token", source=SOURCE, current_revision=NEW, read=runtime_read)
    assert next_completion.state == "RESUMABLE", next_completion
    assert next_completion.reason == "application-completion-in-progress"
    assert next_completion.request_comment_id == 95

    if durable:
        _check_fresh_reviewer_effect(
            monkeypatch,
            read=runtime_read,
            old_receipt=body,
            fresh_acceptance=fresh_acceptance,
            proposal=proposal,
            old_acceptance=acceptance,
            timeline=timeline,
            successor=successor,
            formal_observed=formal_observed,
            witness_indexes=witness_indexes,
        )


def _check_fresh_reviewer_effect(
    monkeypatch: pytest.MonkeyPatch,
    *,
    read: Callable[..., object],
    old_receipt: dict[str, object],
    fresh_acceptance: dict[str, object],
    proposal: dict[str, object],
    old_acceptance: dict[str, object],
    timeline: list[dict[str, object]],
    successor: effects.StagedEffect,
    formal_observed: list[int],
    witness_indexes: list[int],
) -> None:
    fixture_credential = "fixture"
    issue = read(REPO, fixture_credential, "issues/529")
    assert isinstance(issue, dict)
    comments = [proposal, old_acceptance, old_receipt, fresh_acceptance]
    fresh_accept = dispatch.parse_application_decision(fresh_acceptance["body"])
    assert fresh_accept is not None and fresh_accept.authorization_revision == NEW
    names = ["action:review-openspec"]
    writes: list[tuple[str, str]] = []
    fresh_receipts: list[dict[str, object]] = []
    immutable_old_readback = True

    def fixture_api(repo: str, token: str, path: str, **kwargs: object) -> object:
        method = kwargs.get("method", "GET")
        if method != "GET":
            writes.append((str(method), path))
        if method == "POST" and path == "issues/529/comments":
            payload = kwargs["payload"]
            assert isinstance(payload, dict)
            stamp = "2026-09-20T00:02:00Z"
            stored = {
                **old_receipt,
                "id": 703,
                "body": payload["body"],
                "created_at": stamp,
                "updated_at": stamp,
            }
            fresh_receipts.append(stored)
            timeline.append({"id": 703, "event": "commented", "created_at": stamp})
            return stored
        if method == "PATCH" and path == "issues/529":
            payload = kwargs["payload"]
            assert payload == {"labels": ["action:implement-change"]}
            names[:] = ["action:implement-change"]
            for offset, (kind, label) in enumerate(
                (("unlabeled", "review-openspec"), ("labeled", "implement-change")),
                start=1,
            ):
                timeline.append(
                    {
                        "id": 3000 + offset,
                        "event": kind,
                        "created_at": f"2026-09-20T00:02:0{offset}Z",
                        "label": {"name": f"action:{label}"},
                    }
                )
            return {**issue, "labels": [{"name": name} for name in names]}
        assert method == "GET", (method, path)
        if path.startswith("issues/529/comments?"):
            return list(reversed(comments + fresh_receipts))
        if path == "issues/comments/702" and not immutable_old_readback:
            return {**old_receipt, "body": f"{old_receipt['body']}\nEdited fixture"}
        if path == "issues/comments/703":
            return fresh_receipts[0]
        if path == "issues/529":
            return {**issue, "labels": [{"name": name} for name in names]}
        return read(repo, token, path, **kwargs)

    monkeypatch.setattr(effects, "_github_json", fixture_api)
    new_review = effects.GitHubEffectAdapter(
        REPO,
        fixture_credential,
        SOURCE,
        authorized_change=CHANGE,
        current_revision=NEW,
        expected_result_kind="pass",
        request_comment_id=fresh_accept.request_comment_id,
        authorization_revision=NEW,
    )
    assert not new_review.guard(successor), "stale receipt cannot substitute for the new receipt"
    assert not writes

    old_body = str(old_receipt["body"])
    body_without_owned_fields = "\n".join(
        line
        for line in old_body.replace(OLD, NEW).splitlines()
        if not line.startswith(("Application-Correlation:", "Repository-derived successor:"))
    )
    new_formal = effects.StagedEffect(
        "issue-comment",
        json.dumps({"issue_number": SOURCE.issue_number, "body": body_without_owned_fields}),
    )
    assert new_review.guard(new_formal), new_review.effect_rejection()
    new_review.apply(new_formal)
    assert new_review.observe_issue_comment_source_ref(new_formal) == "issues/comments/703"
    (fresh,) = fresh_receipts
    receipt = dispatch.parse_formal_result(fresh, current_revision=NEW)
    assert receipt is not None and receipt.valid
    assert receipt.application_correlation == app.formal_application_correlation(
        SOURCE,
        change=CHANGE,
        result_kind="pass",
        current_revision=NEW,
        request_comment_id=fresh_accept.request_comment_id,
    )
    immutable_old_readback = False
    assert not new_review.guard(successor), "a changed old receipt defeats the no-call witness"
    rejection = new_review.effect_rejection()
    assert rejection is not None
    assert rejection.classification.value == "observation-unqualified"
    assert writes == [("POST", "issues/529/comments")]
    immutable_old_readback = True
    formal_observed.clear()
    witness_indexes.clear()
    assert new_review.guard(successor), new_review.effect_rejection()
    assert formal_observed and set(formal_observed) == {702}
    assert witness_indexes and set(witness_indexes) == {1}
    new_review.apply(successor)
    assert new_review.observe_postcondition(successor)
    assert writes == [("POST", "issues/529/comments"), ("PATCH", "issues/529")]

    # Read the new durable route through the real current frontier, not
    # through the in-process Effects adapter's local write receipt.
    current = fixture_api(REPO, fixture_credential, "issues/529")
    assert isinstance(current, dict)
    frontier, qualified = dispatch._derive_frontier(
        repository=REPO,
        token=fixture_credential,
        source=WorkerRequest(529, "executor", "implement-change"),
        current_issue=current,
        issue_comments=tuple(comments + fresh_receipts),
        lifecycle_events=tuple(timeline),
        current_revision=NEW,
        read=fixture_api,
    )
    assert qualified and frontier is not None
    assert frontier.decision.event is not None and frontier.decision.event.comment_id == 703


def _check_shared_formal_view(
    *,
    proposal: dict[str, object],
    acceptance: dict[str, object],
    receipt: dict[str, object],
    timeline: list[dict[str, object]],
    proof: app.RecoveryProofResult,
    accepted_digest: str,
) -> None:
    old_body = str(receipt["body"])
    correlation = app.formal_application_correlation(
        SOURCE,
        change=CHANGE,
        result_kind="pass",
        current_revision=OLD,
        request_comment_id=90,
    )
    observed = {
        "repository": REPO,
        "formal_comment_id": 702,
        "formal_body_sha256": hashlib.sha256(old_body.encode()).hexdigest(),
        "accepted_decision_sha256": accepted_digest,
        "application_correlation": correlation,
        "current_head": HEAD,
        "current_revision": NEW,
        "successor_proof": proof,
    }

    def qualify(
        changes: Mapping[str, object] | None = None,
        *,
        more_timeline: tuple[dict[str, object], ...] = (),
        actual_routing: tuple[str, str] = ("reviewer", "review-openspec"),
        later: tuple[dict[str, object], ...] = (),
        mode: Literal["current", "pending"] = "current",
        expected_correlation: str | None = None,
    ) -> tuple[formal_view.QualificationInput, formal_view.QualificationDecision]:
        witness: dict[str, Any] = {**observed, **(changes or {})}
        q = formal_view.build_qualification_input(
            issue_number=529,
            change=CHANGE,
            state="open",
            current_routing=actual_routing,
            comments=(proposal, acceptance, receipt, *later),
            current_revision=NEW,
            lifecycle_events=(*timeline, *more_timeline),
            authorization_ancestry=((OLD, NEW),),
            mode=mode,
            source_routing=("reviewer", "review-openspec") if mode == "pending" else None,
            expected_routing=("executor", "implement-change") if mode == "pending" else None,
            expected_result_kind="pass" if mode == "pending" else None,
            expected_application_correlation=expected_correlation,
            unrouted_openspec_review=formal_view.UnroutedOpenSpecReviewObservation(**witness),
        )
        return q, formal_view.qualify_current_formal_consequence(q)

    q, decision = qualify()
    assert decision.qualified and decision.event is not None and decision.event.comment_id == 80
    assert tuple(event.comment_id for event in q.events) == (80, 702)
    historical = decision.historical_unrouted_openspec_review
    assert historical is not None
    assert historical.formal_comment_id == 702
    assert historical.accepted_decision_sha256 == accepted_digest
    assert historical.successor_proof == proof
    current_frontier = formal_view.derive_current_frontier(q)
    assert current_frontier is not None
    assert current_frontier.decision.historical_unrouted_openspec_review == historical
    for changes in (
        {"accepted_decision_sha256": "0" * 64},
        {"formal_body_sha256": "0" * 64},
        {"application_correlation": correlation.replace(":90:", ":91:")},
        {"successor_proof": replace(proof, disposition="UNKNOWN")},
        {"successor_proof": replace(proof, frontier_index=0)},
        {"current_revision": OLD},
    ):
        _, denied = qualify(changes)
        assert not denied.qualified
    move = (
        {
            "id": 3001,
            "event": "unlabeled",
            "created_at": "2026-09-19T00:02:01Z",
            "label": {"name": "action:review-openspec"},
        },
        {
            "id": 3002,
            "event": "labeled",
            "created_at": "2026-09-19T00:02:02Z",
            "label": {"name": "action:implement-change"},
        },
    )
    _, legitimately_moved = qualify(
        more_timeline=move,
        actual_routing=("executor", "implement-change"),
    )
    assert legitimately_moved.qualified
    assert legitimately_moved.historical_unrouted_openspec_review is None
    assert legitimately_moved.event is not None and legitimately_moved.event.comment_id == 702
    _, contradictory_moved = qualify(more_timeline=move)
    assert not contradictory_moved.qualified
    aba = (
        *move,
        {
            "id": 3003,
            "event": "unlabeled",
            "created_at": "2026-09-19T00:02:03Z",
            "label": {"name": "action:implement-change"},
        },
        {
            "id": 3004,
            "event": "labeled",
            "created_at": "2026-09-19T00:02:04Z",
            "label": {"name": "action:review-openspec"},
        },
    )
    _, came_back = qualify(more_timeline=aba)
    assert not came_back.qualified
    _, cannot_route_old = qualify(mode="pending", expected_correlation=correlation)
    assert not cannot_route_old.qualified

    fresh_correlation = app.formal_application_correlation(
        SOURCE,
        change=CHANGE,
        result_kind="pass",
        current_revision=NEW,
        request_comment_id=91,
    )
    new_at = "2026-09-19T00:03:00Z"
    new = {
        **receipt,
        "id": 703,
        "created_at": new_at,
        "updated_at": new_at,
        "body": old_body.replace(OLD, NEW).replace(
            correlation.replace(OLD, NEW), fresh_correlation
        ),
    }
    new_timeline = ({"id": 703, "event": "commented", "created_at": new_at},)
    _, fresh_pending = qualify(
        mode="pending",
        expected_correlation=fresh_correlation,
        later=(new,),
        more_timeline=new_timeline,
    )
    assert fresh_pending.qualified
    assert fresh_pending.event is not None and fresh_pending.event.comment_id == 703
    bound_fresh_timeline = (
        *new_timeline,
        *(
            {**entry, "created_at": str(entry["created_at"]).replace("00:02:", "00:03:")}
            for entry in move
        ),
    )
    q, moved_by_fresh = qualify(
        later=(new,),
        more_timeline=bound_fresh_timeline,
        actual_routing=("executor", "implement-change"),
    )
    assert moved_by_fresh.qualified
    assert moved_by_fresh.event is not None and moved_by_fresh.event.comment_id == 703
    assert tuple(event.comment_id for event in q.events) == (80, 702, 703)
    _, conflict = qualify(
        mode="pending",
        expected_correlation=fresh_correlation,
        later=(new,),
        more_timeline=(*move, *new_timeline),
    )
    assert not conflict.qualified
