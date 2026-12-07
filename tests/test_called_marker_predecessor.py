"""A called PASS can be reused only from the exact sealed prior marker save."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy.scheduled_agent_validation_resource import WorkProductFile


@pytest.mark.parametrize("case", ("exact", "wrong-job", "late-job", "stale-h"))
def test_sealed_remark_reobserves_the_exact_called_native_verdict(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    repository, token = "owner/project", "fixture-only"
    source = dispatch.WorkerRequest(81, "executor", "implement-change")
    definition, head, old_head, blob = (letter * 40 for letter in "abcd")
    change, branch = "recheck", "agent/recheck"
    task_path = f"openspec/changes/{change}/tasks.md"
    previous = dispatch.MaterializationRequest(
        81,
        change,
        change,
        branch,
        old_head,
        "Reopen",
        (WorkProductFile(task_path, head, blob),),
        27,
    )
    next_marker = dispatch.MaterializationRequest(
        81, change, change, branch, head, "Re-mark", (WorkProductFile(task_path, blob, head),), 27
    )

    def decision(number: int) -> dispatch.ApplicationDecisionRecord:
        return dispatch.ApplicationDecisionRecord(
            number,
            "1" * 64,
            definition,
            81,
            "executor",
            "implement-change",
            change,
            "more-implementation-required",
            "ACCEPTED",
            "2" * 64,
            "{}",
            "fixture",
        )

    candidate, old = decision(60), decision(40)
    current_source = dispatch.DevelopmentDispatchSource(50, 102, 1, 103, 104, "digest", definition)
    digest = "3" * 64
    gate = dispatch._development_quality_gate_id(repository, old, digest, head, branch, blob)
    accepted = "2026-12-07T02:00:00Z"
    request_at = "2026-12-07T02:10:00Z"
    start = "2026-12-07T02:10:03Z"
    end = "2026-12-07T02:10:05Z"
    boundary = datetime.fromisoformat("2026-12-07T02:15:00+00:00")
    ingress = datetime.fromisoformat("2026-12-07T02:16:00+00:00")
    verdict = dispatch.NativeQualityAttempt(101, 1, "PASS", 103, head, definition, 48)
    evidence: dict[str, object] = {
        "request_comment_id": 40,
        "accepted_decision_sha256": digest,
        "revision": head,
        "branch": branch,
        "workflow_blob": blob,
        "obligation_id": gate,
        "authorization_revision": definition,
        "attempts": [{**asdict(verdict), "job_id": 105 if case == "wrong-job" else 103}],
    }
    prior = dispatch.NativeQualityObligation(
        old_head if case == "stale-h" else head,
        branch,
        blob,
        gate,
        accepted,
        "main",
        head,
        old_head,
        marker_effect_revision=head,
    )
    monkeypatch.setattr(
        dispatch, "_fresh_marker_request", lambda item: previous if item == old else None
    )
    monkeypatch.setattr(
        dispatch, "_read_marker_delta", lambda *_: dispatch._TaskMarkerDelta((), ("1.1",))
    )

    def source_basis(*_: object, **kwargs: Any) -> object:
        # The prior ACCEPT's own immutable source only, not a scan of every
        # unrelated decision or Application run on the Issue.
        assert _[2] == old
        return digest, accepted, datetime.fromisoformat(accepted), datetime.fromisoformat(accepted)

    monkeypatch.setattr(dispatch, "_observed_accepted_ingress", source_basis)
    monkeypatch.setattr(dispatch, "_development_planning_boundary", lambda *_, **__: boundary)
    monkeypatch.setattr(
        dispatch,
        "_observe_bound_marker_application",
        lambda *_, **__: (
            dispatch.ApplicationCompletion(
                "RESUMABLE", "exact-source-fixture", quality_obligation=prior
            ),
            (),
        ),
    )
    monkeypatch.setattr(dispatch, "_quality_workflow_blob", lambda *_, **__: blob)
    monkeypatch.setattr(dispatch, "_authorization_ancestry", lambda *_, **__: frozenset())

    def read(_repo: str, _token: str, endpoint: str) -> object:
        if endpoint == "actions/runs/101/attempts/1":
            return {
                "id": 101,
                "run_attempt": 1,
                "repository": {"full_name": repository},
                "head_repository": {"full_name": repository},
                "head_sha": definition,
                "event": "issue_comment",
                "path": ".github/workflows/scheduled-agent-bridge.yml",
                "head_branch": "main",
                "display_title": dispatch.render_dispatch_run_name(48),
                "status": "completed",
                "conclusion": "success",
                "created_at": start,
            }
        if endpoint == "issues/comments/48":
            return {
                "id": 48,
                "body": f"DISPATCH_REQUEST\nRequested-At: {request_at}\n",
                "created_at": request_at,
                "updated_at": request_at,
                "user": {"login": "owner"},
                "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
            }
        pytest.fail(f"unrelated native history read: {endpoint}")

    def native_attempt(*_: object, **kwargs: Any) -> dispatch.NativeQualityAttempt:
        assert (kwargs["source"], kwargs["revision"], kwargs["obligation_id"]) == (48, head, gate)
        kwargs["observe_terminal_job"](
            dispatch.NativeQualityJobTiming(
                verdict, start, "2026-12-07T02:15:00Z" if case == "late-job" else end
            )
        )
        return verdict

    monkeypatch.setattr(dispatch, "_quality_bridge_attempt", native_attempt)

    def history(_since: str) -> tuple[()]:
        pytest.fail("unbound history query")

    assert dispatch._requalify_marker_called_predecessor(
        repository,
        token,
        source=source,
        record=candidate,
        marker=next_marker,
        receipt=current_source,
        evidence=evidence,
        decisions=(decision(39), old, candidate),
        issue_comments=(),
        current_revision=definition,
        default_branch="main",
        ingress_at=ingress,
        read=read,
        read_recent=history,
    ) is (case == "exact")
