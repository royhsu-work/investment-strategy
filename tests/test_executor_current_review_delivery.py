"""Hermetic Application tests for the existing Executor review handoff."""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_runtime as runtime

REPO = "royhsu-work/investment-strategy"
HEAD = "7c0118ec67b876e9e173376f3a9aae507510ce29"
DEFAULT = "208ca09e49adb0b6e5b1c13561ef5d47a1172f6f"
CHANGE = "verify-complete-test-only-forward-correction"
BRANCH = f"agent/{CHANGE}"
SOURCE = runtime.WorkerRequest(529, "executor", "implement-change")


@pytest.mark.parametrize(
    ("kind", "scenario", "expected"),
    [
        ("spec-blocker", "same", "formal-then-route"),
        ("spec-blocker", "moved-before-formal", "refused-at-effect"),
        ("spec-blocker", "moved-before-route", "formal-then-route"),
        ("spec-blocker", "wrong-head", "blocked"),
        ("spec-blocker", "wrong-default", "blocked"),
        ("spec-blocker", "missing-default-claim", "blocked"),
        ("spec-blocker", "moved-before-phase-a", "blocked"),
        ("spec-blocker", "ordinary", "ordinary-handoff"),
        ("spec-blocker", "unavailable-at-phase-a", "blocked"),
        ("spec-blocker", "no-receipt", "missing-receipt"),
        ("ready", "same", "blocked"),
        ("more-implementation-required", "code", "original-predecessor"),
        ("more-implementation-required", "marker", "original-predecessor"),
    ],
)
def test_phase_a_keeps_review_gap_out_of_material_delivery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str, scenario: str, expected: str
) -> None:
    from investment_strategy import scheduled_agent_application_bridge as app
    from investment_strategy.scheduled_agent_effects import EffectBatch, StagedEffect
    from investment_strategy.scheduled_agent_validation_resource import OpenSpecReviewTarget
    from tests.test_scheduled_agent_application_bridge import (
        _effect_request,
        _preflight,
        _worker_result,
    )
    from tests.test_scheduled_agent_application_bridge import (
        _event as app_event,
    )

    source = SOURCE
    worker = _worker_result(action=source.action, role=source.role, result_kind=kind)
    claimed_head = "b" * 40 if scenario == "wrong-head" else HEAD
    worker.update(
        issue_number=529,
        change=CHANGE,
        evidence_ref=f"https://github.com/{REPO}/commit/{claimed_head}",
    )
    if kind == "spec-blocker" and scenario not in {"missing-default-claim", "ordinary"}:
        claimed_default = "a" * 40 if scenario == "wrong-default" else DEFAULT
        worker["result_content"] = (
            f"Need current review. Default-Branch-Revision: {claimed_default}"
        )
    if scenario in {"marker", "code"}:
        payload = {
            "issue_number": 529,
            "operation": "application-materialize",
            "expected_change": CHANGE,
            "change": CHANGE,
            "branch": BRANCH,
            "base_sha": HEAD,
            "message": "candidate test change",
            "pr_number": 530,
            "files": [
                {
                    "path": f"openspec/changes/{CHANGE}/tasks.md"
                    if scenario == "marker"
                    else "tests/test_code.py",
                    "blob_sha": "a" * 40,
                    "expected_sha": "b" * 40,
                }
            ],
        }
        worker["requested_effects"] = [
            {"kind": "github-mutation", "payload_json": json.dumps(payload)}
        ]
    body = _effect_request(worker, revision=DEFAULT)
    event_file = tmp_path / "application-event.json"
    event_file.write_text(json.dumps(app_event(body)))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "app",
            "--event-path",
            str(event_file),
            "--default-branch",
            "main",
            "--revision",
            DEFAULT,
        ],
    )
    for key, value in {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_TOKEN": "local",
        "GITHUB_EVENT_NAME": "issue_comment",
        "GITHUB_WORKFLOW_SHA": DEFAULT,
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        app,
        "acquire_current_github_preflight",
        lambda *_a: _preflight(action=source.action, issue_number=529, change=CHANGE),
    )
    monkeypatch.setattr(
        app,
        "plan_application",
        lambda **_kw: app.ApplicationPlan(
            should_apply=True,
            source=source,
            raw_worker_result=json.dumps(worker),
            request_comment_id=102,
            change=CHANGE,
        ),
    )
    monkeypatch.setattr(app, "_fresh_event_observation", lambda *_a, **_k: None)
    monkeypatch.setattr(app, "_machine_result_revision", lambda *_a, **_k: DEFAULT)
    target = OpenSpecReviewTarget(REPO, 530, CHANGE, BRANCH, HEAD, "main", DEFAULT)
    marker_probes = []
    fresh_refs = []

    def observe(
        *_a: object,
        observe_review_gap: Callable[[OpenSpecReviewTarget], None],
        review_gap_only: bool,
        **_kw: object,
    ) -> bool:
        assert review_gap_only
        marker_probes.append("current-gap")
        if scenario in {"ordinary", "moved-before-phase-a"}:
            return False
        observe_review_gap(target)
        return scenario != "unavailable-at-phase-a"

    monkeypatch.setattr(bridge, "qualify_fresh_marker_preparation", observe)
    receipt = bridge.DevelopmentDispatchSource(101, 201, 1, 202, 203, "sha256:" + "f" * 64, DEFAULT)
    monkeypatch.setattr(
        bridge,
        "qualify_development_dispatch_source",
        lambda *_a, **_k: None if scenario == "no-receipt" else receipt,
    )
    monkeypatch.setattr(bridge, "qualify_fresh_marker_admission", lambda *_a, **_k: None)

    def predecessor(*_a: object, **_kw: object) -> bridge.ApplicationCompletion:
        marker_probes.append("original-readback")
        return bridge.ApplicationCompletion("INVALID", "unsettled physical predecessor")

    monkeypatch.setattr(bridge, "qualify_application_completion", predecessor)

    def current(projection: OpenSpecReviewTarget, **_kw: object) -> bool:
        assert projection == target
        fresh_refs.append("refs")
        return scenario != "moved-before-formal" and (
            scenario != "moved-before-route" or len(fresh_refs) == 1
        )

    monkeypatch.setattr(app, "openspec_review_projection_is_current", current)
    observed = []

    def guarded(raw: str, **kwargs: Any) -> tuple[EffectBatch, app.ApplyResult]:
        decoded = json.loads(raw)
        assert all(effect["kind"] != "github-mutation" for effect in decoded["requested_effects"])
        # Model the last owner interface. Real Effects invokes the same guard
        # immediately before attempting each write; no test writes anything.
        guard = kwargs.get("pre_apply_guard")
        if scenario == "ordinary":
            assert guard is None
            observed.append("ordinary-handoff")
            return EffectBatch(source, ()), app.ApplyResult(False, "offline-no-write")
        assert guard is not None
        if not guard(StagedEffect("issue-comment", "{}")):
            observed.append("refused-at-effect")
        elif not guard(StagedEffect("routing-transition", "{}", True)):
            observed.append("formal-only")
        else:
            observed.append("formal-then-route")
        return EffectBatch(source, ()), app.ApplyResult(False, "offline-no-write")

    monkeypatch.setattr(app, "run_guarded_effect_application", guarded)

    if expected in {"blocked", "missing-receipt", "original-predecessor"}:
        expected_message = {
            "blocked": "current review gap permits only the exact no-file handoff",
            "missing-receipt": "review handoff lacks current native dispatch authority",
            "original-predecessor": "development ingress has an unsettled or competing predecessor",
        }[expected]
        with pytest.raises(ValueError, match=expected_message):
            app.main()
        assert not observed
        if expected == "original-predecessor":
            assert marker_probes == ["original-readback"]
    else:
        assert app.main() == 1  # Mock last owner reports no write.
        assert observed == [expected]
