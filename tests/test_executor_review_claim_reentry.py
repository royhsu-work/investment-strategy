import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy.scheduled_agent_validation_resource import OpenSpecReviewTarget
from tests.test_executor_current_review_delivery import CHANGE, DEFAULT, HEAD, REPO, SOURCE
from tests.test_scheduled_agent_application_bridge import (
    _accepted_record,
    _effect_request,
    _event,
    _preflight,
    _worker_result,
)


@pytest.mark.parametrize(
    "attempt,durable_formal,when_moved,expected",
    [
        (1, False, "before-formal", ["ACCEPTED"]),
        (1, False, "before-route", ["ACCEPTED", "issue-comment", "routing-transition"]),
        (2, False, "before-formal", []),
        (2, False, "current", ["issue-comment", "routing-transition"]),
        (2, True, "before-route", ["routing-transition"]),
        (2, True, "all-durable", []),
    ],
)
def test_review_handoff_head_move(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    attempt: int,
    durable_formal: bool,
    when_moved: str,
    expected: list[str],
) -> None:
    worker = _worker_result(action=SOURCE.action, role=SOURCE.role, result_kind="spec-blocker")
    worker.update(
        issue_number=529,
        change=CHANGE,
        evidence_ref=f"https://github.com/{REPO}/commit/{HEAD}",
        result_content=f"Need current review. Default-Branch-Revision: {DEFAULT}",
        _semantic_intent_version=2,
    )
    body = _effect_request(worker, revision=DEFAULT)
    event = _event(body, comment_id=102)
    record = dataclasses.replace(
        _accepted_record(
            json.dumps(worker), body, source=SOURCE, change=CHANGE, result_kind="spec-blocker"
        ),
        authorization_revision=DEFAULT,
    )
    p = tmp_path / "event.json"
    p.write_text(json.dumps(event))
    fixture_credential = "offline"
    for k, v in dict(
        GITHUB_EVENT_NAME="issue_comment",
        GITHUB_REPOSITORY=REPO,
        GITHUB_TOKEN=fixture_credential,
        GITHUB_WORKFLOW_SHA=DEFAULT,
        GITHUB_OUTPUT=str(tmp_path / "out"),
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "app",
            "--event-path",
            str(p),
            "--default-branch",
            "main",
            "--revision",
            DEFAULT,
            "--run-attempt",
            str(attempt),
        ],
    )
    monkeypatch.setattr(
        app, "_application_decision_for_request", lambda **kw: record if attempt == 2 else None
    )
    monkeypatch.setattr(app, "_fresh_event_observation", lambda *_a: False)
    preflight = _preflight(action=SOURCE.action, issue_number=529, change=CHANGE)
    monkeypatch.setattr(app, "acquire_current_github_preflight", lambda *_: preflight)
    monkeypatch.setattr(
        app,
        "_github_json",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("unexpected network boundary")),
    )
    checks = []
    target = OpenSpecReviewTarget(REPO, 530, CHANGE, f"agent/{CHANGE}", HEAD, "main", DEFAULT)

    def gap(*_a: Any, **kw: Any) -> bool:
        checks.append("gap")
        kw["observe_review_gap"](target)
        return True

    monkeypatch.setattr(dispatch, "qualify_fresh_marker_preparation", gap)
    monkeypatch.setattr(
        dispatch, "qualify_development_dispatch_source", lambda *_a, **_kw: object()
    )

    def reference(*_a: Any, **_kw: Any) -> bool:
        checks.append("ref")
        return when_moved == "before-route" and checks.count("ref") == 1

    monkeypatch.setattr(app, "openspec_review_projection_is_current", reference)

    def accepted_reference(**kw: Any) -> bool:
        assert kw["head"] == HEAD and kw["default_revision"] == DEFAULT
        checks.append("accepted-ref")
        return when_moved == "current"

    monkeypatch.setattr(app, "_observe_accepted_executor_review_target", accepted_reference)

    entered: list[str] = []

    def persist(_decision: object, disposition: str, _reason: str) -> bool:
        entered.append(disposition)
        return True

    def guarded(raw: str, **kwargs: Any) -> tuple[effects.EffectBatch, effects.ApplyResult]:
        assert kwargs.get("accepted_intent", False) == (attempt == 2)
        assert kwargs["apply_derived"]
        assert "pre_apply_guard" in kwargs
        batch = effects.parse_effect_batch(raw, SOURCE, authorized_change=CHANGE)
        assert len(batch.effects) == 1
        assert HEAD in raw
        result = effects.apply_effect_batch(
            batch,
            fresh_preflight=lambda: preflight,
            current_revision=DEFAULT,
            accepted_intent=(attempt == 2),
            effect_guard=lambda effect: True,
            apply_effect=lambda effect: entered.append(effect.kind),
            observe_postcondition=lambda effect: (
                effect.kind in entered
                or (durable_formal and effect.kind == "issue-comment")
                or when_moved == "all-durable"
            ),
            persist_application_decision=persist,
            pre_apply_guard=kwargs.get("pre_apply_guard"),
        )
        return batch, result

    monkeypatch.setattr(app, "run_guarded_effect_application", guarded)
    assert app.main() == (1 if when_moved == "before-formal" else 0)
    assert ("gap" in checks) == (attempt == 1)
    assert ("accepted-ref" in checks) == (attempt == 2 and not durable_formal)
    assert entered == expected
