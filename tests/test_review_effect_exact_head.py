"""The qualified native projection must still be current at each write entry."""

import json
import sys
from pathlib import Path
from typing import cast

import pytest

from investment_strategy import scheduled_agent_application_bridge as application
from investment_strategy import scheduled_agent_merge_acceptance as effect_owner
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_action_model import ActionApplicationDecision
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
)
from investment_strategy.scheduled_agent_effects import ApplyResult, StagedEffect
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from tests.test_scheduled_agent_application_bridge import (
    _accepted_record,
    _effect_request,
    _event,
    _preflight,
)

REPO = "proof-owner/proof-repository"
CHANGE = "prove-current-review"
BRANCH = f"agent/{CHANGE}"
HEAD = "a" * 40
DEFAULT = "b" * 40
TREE = "c" * 40
MOVED = "d" * 40
PR = 530
SOURCE = WorkerRequest(529, "reviewer", "review-openspec")


@pytest.mark.parametrize(
    ("mode", "expected_writes"),
    [
        ("current", ("issue-comment", "routing-transition")),
        ("normal", ("issue-comment", "routing-transition")),
        ("normal-head-moved", ()),
        ("head-moved", ()),
        ("ref-only-moved", ()),
        ("read-unavailable", ()),
        ("already-durable", ()),
        ("default-moved", ()),
        ("missing-ref", ()),
        ("retargeted", ()),
        ("after-formal", ("issue-comment",)),
    ],
)
def test_projection_is_current_at_real_formal_and_routing_effect_entry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: str,
    expected_writes: tuple[str, ...],
) -> None:
    worker = {
        "issue_number": SOURCE.issue_number,
        "role": SOURCE.role,
        "action": SOURCE.action,
        "change": CHANGE,
        "result_kind": "pass",
        "evidence_ref": f"https://github.com/{REPO}/commit/{HEAD}",
        "result_content": (
            "Independently reviewed exact head"
            if mode.startswith("normal")
            else f"Default-Branch-Revision: {DEFAULT} Integration-Tree: {TREE}"
        ),
        "requested_effects": [],
    }
    worker["_semantic_intent_version"] = 2
    raw = json.dumps(worker, sort_keys=True, separators=(",", ":"))
    body = _effect_request(worker, revision=DEFAULT)
    event_path = tmp_path / "review-event.json"
    event_path.write_text(json.dumps(_event(body)), encoding="utf-8")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "application",
            "--event-path",
            str(event_path),
            "--revision",
            DEFAULT,
            "--default-branch",
            "main",
            "--run-attempt",
            "2" if mode == "already-durable" else "1",
        ],
    )
    monkeypatch.setattr(application, "_fresh_event_observation", lambda *_: False)
    if mode == "already-durable":
        record = _accepted_record(raw, body, source=SOURCE, change=CHANGE, result_kind="pass")
        monkeypatch.setattr(application, "_application_decision_for_request", lambda **_: record)
        monkeypatch.setattr(
            application, "_accepted_worker_result_for_continuation", lambda **_: raw
        )
    preflight = _preflight(action=SOURCE.action, issue_number=SOURCE.issue_number, change=CHANGE)
    for owner in (application, effect_owner):
        monkeypatch.setattr(owner, "acquire_current_github_preflight", lambda *_: preflight)
    monkeypatch.setattr(
        application,
        "plan_application",
        lambda **_: application.ApplicationPlan(True, SOURCE, raw, CHANGE, 102),
    )
    monkeypatch.setattr(application, "_paged_github_list", lambda *_: ({"number": PR},))
    monkeypatch.setattr(
        application,
        "qualify_change_carrier",
        lambda **_: ImplementationCarrierQualification(
            "QUALIFIED" if mode.startswith("normal") else "RECONCILIATION_REQUIRED",
            "carrier-qualified"
            if mode.startswith("normal")
            else "initial-carrier-requires-default-reconciliation",
            REPO,
            SOURCE.issue_number,
            CHANGE,
            SOURCE.action,
            PR,
            BRANCH,
            HEAD,
            "main",
            DEFAULT,
        ),
    )
    proofs: list[str] = []

    def prove(*_args: object, **_kwargs: object) -> validation.OpenSpecReviewProjection:
        proofs.append("planned")
        return validation.OpenSpecReviewProjection(
            REPO, PR, CHANGE, BRANCH, HEAD, "main", DEFAULT, "e" * 40, TREE
        )

    monkeypatch.setattr(application, "_prove_clean_diverged_openspec_target", prove)
    writes: list[StagedEffect] = []
    reads: list[str] = []
    accepted = mode == "already-durable"
    results: list[ApplyResult] = []
    monkeypatch.setattr(application, "_write_carrier_outputs", results.append)

    def read(_repo: str, _token: str, path: str, **_kwargs: object) -> object:
        assert mode != "already-durable", "an observed durable result is not replayed"
        assert accepted, "mutation-adjacent read must follow planning and acceptance"
        reads.append(path)
        moved_head = mode in {"head-moved", "normal-head-moved"} or (
            mode == "after-formal" and bool(writes)
        )
        head = MOVED if moved_head else HEAD
        default = MOVED if mode == "default-moved" else DEFAULT
        if path == "":
            return {"default_branch": "main"}
        if path == f"pulls/{PR}":
            return {
                "number": PR,
                "state": "open",
                "merged": False,
                "body": f"Refs #{SOURCE.issue_number}",
                "head": {"ref": BRANCH, "sha": head, "repo": {"full_name": REPO}},
                "base": {
                    "ref": "elsewhere" if mode == "retargeted" else "main",
                    "sha": default,
                    "repo": {"full_name": REPO},
                },
            }
        if path == f"git/ref/heads/{BRANCH}":
            if mode == "read-unavailable":
                raise OSError("fixture GitHub GET failed: request ID R101")
            if mode == "missing-ref":
                return None
            return {
                "object": {"type": "commit", "sha": MOVED if mode == "ref-only-moved" else head}
            }
        if path == "git/ref/heads/main":
            return {"object": {"type": "commit", "sha": default}}
        pytest.fail(f"unexpected proof read: {path}")

    for owner in (application, validation):
        monkeypatch.setattr(owner, "_github_json", read)

    class FixtureAdapter:
        """Stub only the GitHub-dependent effect side; use real batch ordering and hook."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def guard(self, effect: StagedEffect) -> bool:
            return True

        def apply(self, effect: StagedEffect) -> None:
            assert accepted
            writes.append(effect)

        def observe_postcondition(self, effect: StagedEffect) -> bool:
            return mode == "already-durable" or effect in writes

        def persist_application_decision(
            self, decision: ActionApplicationDecision, *, disposition: str, **_kwargs: object
        ) -> bool:
            nonlocal accepted
            assert not accepted and disposition == "ACCEPTED"
            accepted = True
            return accepted

    monkeypatch.setattr(effect_owner, "GitHubEffectAdapter", FixtureAdapter)
    outcome = application._main_unprotected(application.ApplicationExceptionContext())
    assert accepted
    assert tuple(effect.kind for effect in writes) == expected_writes
    assert outcome == (0 if mode in {"current", "normal", "already-durable"} else 1)
    if mode in {"after-formal", "read-unavailable"}:
        (result,) = results
        evidence = result.recovery_evidence
        assert evidence is not None
        assert evidence.operation_stage == "BEFORE-WRITE"
        assert evidence.write_call_entered is False
        assert evidence.completed_effect_indexes == ((0,) if mode == "after-formal" else ())
        if mode == "read-unavailable":
            assert evidence.raw_error == "fixture GitHub GET failed: request ID R101"
    assert len(proofs) == (0 if mode.startswith("normal") else 1)
    if mode in {"current", "normal"}:
        assert reads.count(f"pulls/{PR}") == 2
        assert reads.count("git/ref/heads/main") == 2
        formal = cast(str, json.loads(writes[0].payload_json)["body"])
        assert formal.startswith("REVIEW_RESULT\n")
        assert f"Revision: {HEAD}" in formal.splitlines()
