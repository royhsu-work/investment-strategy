"""Actual Phase B entry: immutable physical marker readback after route change."""

# ruff: noqa: S101
from __future__ import annotations

import base64
import json
import socket
import subprocess
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import NoReturn
from urllib.parse import urlsplit

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_action_model import (
    Action,
    ActionObservation,
    ActionSource,
    ObservationProvenance,
    plan_action_application,
)
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_worker import parse_worker_result
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository


@pytest.mark.parametrize(
    "effect_present", [True, False], ids=["original-present", "original-absent"]
)
def test_phase_b_preserves_only_inactive_physical_witness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    effect_present: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git = _ProofGitRepository(tmp_path / "physical")
    original = runtime.WorkerRequest(322, "executor", "implement-change")
    current = runtime.WorkerRequest(322, "lead", "resolve-question")
    git.source = original
    git.routing = current.action
    git.path = f"openspec/changes/{git.issue_change}/tasks.md"
    before = "## 1. Delivery\n\n- [ ] 1.1 Verify the approved behavior.\n"
    after = before.replace("[ ]", "[x]")
    base = git.commit({git.path: before}, "Original marker preimage", (git.base,))
    git.base = git.main = git.authorization = base
    git.git("update-ref", "refs/heads/main", base)
    pr_base = git.prs[0]["base"]
    assert isinstance(pr_base, dict)
    pr_base["sha"] = base
    git.prs[0].update(mergeable=True, draft=False)
    marked = git.commit({git.path: after}, git.message, (base,))
    git.desired = git.blob(after)
    git.set_head(marked if effect_present else base)

    raw = json.dumps(
        {
            "_semantic_intent_version": 2,
            "issue_number": original.issue_number,
            "role": original.role,
            "action": original.action,
            "change": git.issue_change,
            "result_kind": "more-implementation-required",
            "evidence_ref": base,
            "result_content": "Persist just the accepted verification marker.",
            "requested_effects": [
                {"kind": "github-mutation", "payload_json": json.dumps(git.payload())}
            ],
        }
    )
    original_body = app.render_application_request(
        app.ApplicationRequest(base, raw), source=original, authorized_change=git.issue_change
    )
    typed = parse_worker_result(raw, original, authorized_change=git.issue_change)
    decision = plan_action_application(
        ActionSource(
            issue_number=322,
            change=git.issue_change,
            action=Action.IMPLEMENT_CHANGE,
            authorization_revision=base,
        ),
        typed.typed_result,
        ActionObservation(
            issue_number=322,
            change=git.issue_change,
            action=Action.IMPLEMENT_CHANGE,
            revision=base,
            provenance=ObservationProvenance.QUALIFIED,
            human_authorized=True,
        ),
    )
    assert decision.accepted
    accepted_body = effects.render_application_decision_body(
        request_comment_id=201,
        request_body=original_body,
        authorization_revision=base,
        decision=decision,
        disposition="ACCEPTED",
        raw_worker_result=raw,
        reason="application accepted",
    )
    accepted = {
        "id": 202,
        "body": accepted_body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    record = dispatch.parse_application_decision(accepted_body)
    assert record is not None and dispatch._accepted_marker_request(record) is not None
    current_issue = git.api(git.repository, "offline", "issues/322")
    assert isinstance(current_issue, dict)
    current_observation = runtime.normalize_github_issue(current_issue)
    assert current_observation is not None and current_observation.routing == (
        current.role,
        current.action,
    )
    preflight = runtime.acquire_dispatch_preflight(
        observations=(current_observation,),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
    )
    read_paths: list[str] = []

    def read(repository: str, token: str, path: str, **kwargs: object) -> object:
        read_paths.append(path)
        if urlsplit(path).path == "issues/322/comments":
            assert kwargs.get("method", "GET") == "GET"
            return [accepted]
        if path.startswith("git/blobs/"):
            oid = path.removeprefix("git/blobs/")
            data = subprocess.check_output(  # noqa: S603 - exact local fixture object
                ["git", "-C", str(git.directory), "cat-file", "blob", oid]  # noqa: S607
            )
            return {
                "sha": oid,
                "encoding": "base64",
                "size": len(data),
                "content": base64.b64encode(data).decode(),
            }
        return git.api(repository, token, path, **kwargs)

    for module in (app, carrier, materialization, validation):
        monkeypatch.setattr(module, "_github_json", read)
    # Replace only unrelated inventory/route acquisition. All effect, Git
    # lineage and repository-vs-old-route preconditions run normally.
    monkeypatch.setattr(app, "acquire_current_github_preflight", lambda *_: preflight)
    monkeypatch.setattr(materialization, "_current_authorized_request", lambda *_: current)

    def block(*_args: object, **_kwargs: object) -> NoReturn:
        pytest.fail("physical readback must not attempt network or enter effect application")

    monkeypatch.setattr(socket, "create_connection", block)
    monkeypatch.setattr(socket, "getaddrinfo", block)
    monkeypatch.setattr(app, "run_guarded_effect_application", block)
    checkpoint_observations: list[materialization.MaterializationProof] = []
    prove: Callable[..., materialization.MaterializationProof] = app.prove_materialization

    def observe(*args: object, **kwargs: object) -> materialization.MaterializationProof:
        result = prove(*args, **kwargs)
        checkpoint_observations.append(result)
        return result

    monkeypatch.setattr(app, "prove_materialization", observe)
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "action": "created",
                "issue": {
                    "number": 200,
                    "title": checkin_title(date(2026, 12, 5)),
                    "state": "open",
                    "labels": [{"name": "runtime:checkin"}],
                },
                "comment": {
                    "id": 201,
                    "body": original_body,
                    "user": {"login": "proof-owner"},
                    "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
                },
            }
        )
    )
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_REPOSITORY", git.repository)
    monkeypatch.setenv("GITHUB_TOKEN", "offline")
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "application",
            "--event-path",
            str(event),
            "--revision",
            base,
            "--default-branch",
            "main",
            "--run-attempt",
            "2",
        ],
    )
    if effect_present:
        assert app.main() == 0
        [checkpoint] = checkpoint_observations
        assert checkpoint.historical_witness is not None
        assert checkpoint.historical_witness.revision == marked
        assert checkpoint.disposition != "COMPLETE"
        assert checkpoint.target is None and checkpoint.carrier_plan is None
        assert output.read_text().splitlines() == [
            "carrier_required=false",
            "validation_required=false",
        ]
        assert json.loads(capsys.readouterr().out) == {
            "applied": False,
            "effects": 0,
            "observed_original_revision": marked,
            "reason": "accepted-physical-original-readback-only",
        }
    else:
        with pytest.raises(RuntimeError, match="no exact live witness"):
            app.main()
        [checkpoint] = checkpoint_observations
        assert checkpoint.historical_witness is None
        assert checkpoint.target is None and checkpoint.carrier_plan is None
        assert not output.exists()
    assert "pulls/324" in read_paths
    assert git.mutations == []
    assert git.head == (marked if effect_present else base)
