"""Projected-review reentry must not reauthorize the old Accepted intent."""

import base64
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_effects as effects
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
        ("formal-durable-readback-control", "RESUMABLE"),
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
    raw = json.dumps(
        {
            "issue_number": SOURCE.issue_number,
            "role": SOURCE.role,
            "action": SOURCE.action,
            "change": CHANGE,
            "result_kind": "pass",
            "evidence_ref": f"https://github.com/{REPO}/commit/{HEAD}",
            "result_content": f"Default-Branch-Revision: {OLD} Integration-Tree: {TREE}",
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
            f"Evidence: Default-Branch-Revision: {OLD} Integration-Tree: {TREE}",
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
    proposal = _formal_frontier_comment(
        80,
        action="propose-change",
        role="lead",
        result="ready-for-openspec-review",
        successor="Reviewer / review-openspec",
        request_id=79,
        change=CHANGE,
        issue_number=529,
        revision=OLD,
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
            return (
                [proposal, acceptance, body]
                if durable
                else [proposal, acceptance, *next_acceptance]
            )
        if path.startswith("issues/comments?"):
            return [ingress, acceptance, *next_ingress, *next_acceptance]
        if path.startswith("issues/529/timeline?"):
            return timeline
        if path == f"compare/{OLD}...{NEW}":
            return {"status": "ahead", "base_commit": {"sha": OLD}}
        return read(repository, token, path, **kwargs)

    if durable:
        # Real formal/lifecycle contract: this historical payload is valid,
        # but the actual Reviewer label has not become its Executor successor.
        issue = read(REPO, "token", "issues/529")
        assert isinstance(issue, dict)
        receipt = dispatch.parse_formal_result(body, current_revision=attempt)
        assert receipt is not None and receipt.valid
        assert dispatch._derive_frontier(
            repository=REPO,
            token=REPO,
            source=SOURCE,
            current_issue=issue,
            issue_comments=(proposal, acceptance, body),
            lifecycle_events=tuple(timeline),
            current_revision=attempt,
            read=runtime_read,
        ) == (None, False)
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
        assert formal_observed == [702] and witness_indexes == [1]
        assert completion.reason == "application-completion-continuation-required"
    assert (completion.state, record.authorization_revision) == (expected, OLD), completion
    if unknown or case == "prior-attempt-inventory-unknown":
        assert completion.reason == "application-completion-read-only-observing"
    if case != "first-formal-never-called":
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
    new_raw = raw.replace(OLD, NEW).replace(HEAD, "f" * 40)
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
