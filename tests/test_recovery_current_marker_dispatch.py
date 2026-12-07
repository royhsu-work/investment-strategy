"""Existing Dispatch emits only current authoring scope with a positive marker proof."""

import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
from investment_strategy.scheduled_agent_validation_resource import WorkProductFile
from investment_strategy.workflow_dispatch import ObservationProvenance, Routing

D = "a" * 40
MARKER_ACTION: Routing = ("executor", "implement-change")
REVIEW_ACTION: Routing = ("reviewer", "review-openspec")
CHANGE = "restore-current-marker"


@pytest.mark.parametrize("derived_hold", [False, True], ids=["normal-tail", "derived-hold"])
@pytest.mark.parametrize(
    ("state", "reason", "proof", "action", "qualified", "expected"),
    [
        ("INVALID", "historical-inventory-unavailable", True, MARKER_ACTION, True, "AUTHORIZE"),
        ("INVALID", "arbitrary-historical-failure", False, MARKER_ACTION, True, "FAIL_CLOSED"),
        (
            "RESUMABLE",
            "application-completion-in-progress",
            False,
            MARKER_ACTION,
            True,
            "FAIL_CLOSED",
        ),
        (
            "INVALID",
            "application-completion-carrier-grant-conflict",
            False,
            MARKER_ACTION,
            True,
            "FAIL_CLOSED",
        ),
        (
            "AMBIGUOUS",
            "application-completion-frontier-owner-ambiguous",
            False,
            MARKER_ACTION,
            True,
            "FAIL_CLOSED",
        ),
        ("INVALID", "historical-inventory-unavailable", True, REVIEW_ACTION, True, "FAIL_CLOSED"),
        ("INVALID", "historical-inventory-unavailable", True, MARKER_ACTION, False, "FAIL_CLOSED"),
        ("NONE", "application-completion-none", False, MARKER_ACTION, True, "AUTHORIZE"),
    ],
)
def test_native_dispatch_marker_preparation_has_no_new_wire(
    state: Literal["NONE", "INVALID", "AMBIGUOUS", "RESUMABLE"],
    reason: str,
    proof: bool,
    action: Routing,
    qualified: bool,
    expected: str,
    derived_hold: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "action": "created",
                "issue": {
                    "number": 500,
                    "title": checkin_title(date(2026, 12, 6)),
                    "labels": [{"name": "runtime:checkin"}],
                },
                "comment": {
                    "id": 21,
                    "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-06T03:45:00Z",
                },
            }
        )
    )
    payload = tmp_path / "result.json"
    output = tmp_path / "output"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bridge",
            "--event-path",
            str(event),
            "--revision",
            D,
            "--github-output",
            str(output),
            "--result-payload",
            str(payload),
        ],
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "local")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", D)
    monkeypatch.setattr(
        bridge,
        "acquire_current_github_preflight",
        lambda *_: acquire_dispatch_preflight(
            observations=(
                GitHubIssueObservation(
                    issue_number=529,
                    change=CHANGE,
                    routing=action,
                    state="open",
                    created_order=1,
                    authoritative=True,
                    current_state_provenance=ObservationProvenance.QUALIFIED
                    if qualified
                    else ObservationProvenance.INDETERMINATE,
                ),
            ),
            source_total_count=1,
            incomplete_results=False,
            exhausted=True,
        ),
    )
    completion = bridge.ApplicationCompletion(state, reason)
    historical_reads: list[bool] = []

    def historical(*_: object, **__: object) -> bridge.ApplicationCompletion:
        historical_reads.append(True)
        if proof and qualified and action == MARKER_ACTION:
            pytest.fail("the read-only current proof must not require old transport history")
        return completion

    monkeypatch.setattr(bridge, "qualify_application_completion", historical)
    calls: list[dict[str, Any]] = []

    def prepare(*_: object, **kwargs: Any) -> bool:
        calls.append(kwargs)
        assert kwargs["source"] == bridge.WorkerRequest(529, *MARKER_ACTION)
        assert kwargs["change"] == CHANGE and kwargs["current_revision"] == D
        return proof

    monkeypatch.setattr(bridge, "qualify_fresh_marker_preparation", prepare, raising=False)
    real_wait = bridge.apply_derived_human_wait
    wait_invocations: list[str] = []

    def wait(decision: bridge.DispatchDecision, **kwargs: Any) -> bridge.DispatchDecision:
        wait_invocations.append(decision.disposition)
        if derived_hold and decision.disposition == "AUTHORIZE":
            # The current real wait applies only to resolve-question. An
            # injected hold proves this candidate still uses the common gate.
            return replace(
                decision,
                selected_issue_id=None,
                selected_routing=None,
                disposition="FAIL_CLOSED",
                reason="human-question-awaiting-new-evidence",
            )
        return real_wait(decision, **kwargs)

    monkeypatch.setattr(bridge, "apply_derived_human_wait", wait)
    assert bridge.main() == 0
    assert wait_invocations == [expected]
    if expected == "AUTHORIZE" and derived_hold:
        expected, reason = "FAIL_CLOSED", "human-question-awaiting-new-evidence"
    wire = json.loads(payload.read_text())
    assert wire["disposition"] == expected
    if expected == "AUTHORIZE":
        assert set(wire) == {
            "schema",
            "issue_number",
            "action",
            "request_comment_id",
            "default_branch_revision",
            "disposition",
        }
        assert wire["issue_number"] == 529 and wire["action"] == MARKER_ACTION[1]
        assert wire["default_branch_revision"] == D
    else:
        assert "issue_number" not in wire and "action" not in wire
        assert wire["reason"] == reason
    if action != MARKER_ACTION or not qualified:
        assert not calls
    if proof and action == MARKER_ACTION and qualified:
        assert not historical_reads
    else:
        assert historical_reads == [True]


@pytest.mark.parametrize(
    "case",
    (
        "ready",
        "current-marker-owner",
        "historical-same-h",
        "unreadable-current-canonical",
        "duplicate-pr",
        "real-conflict",
        "already-marked",
        "already-marked-code-successor",
        "already-marked-exact-native",
        "already-marked-same-message-code",
        "review-not-applicable",
        "quality-pending",
        "wrong-quality-checkout",
        "issue-rerouted",
    ),
)
def test_preparation_only_asks_about_the_exact_current_slice(
    case: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = "owner/repo"
    source = bridge.WorkerRequest(529, *MARKER_ACTION)
    head = "b" * 40
    reviewed_default = "c" * 40
    branch = f"agent/{CHANGE}"
    issue = {"number": 529, "state": "open"}
    authorization_revision = "d" * 40 if case == "historical-same-h" else D
    old_marker_with_same_blob = case in {
        "already-marked-code-successor",
        "already-marked-exact-native",
        "already-marked-same-message-code",
    }
    marker = bridge.MaterializationRequest(
        529,
        CHANGE,
        CHANGE,
        branch,
        "a" * 40 if old_marker_with_same_blob else head,
        "Marker",
        (WorkProductFile(f"openspec/changes/{CHANGE}/tasks.md", "9" * 40, "8" * 40),)
        if old_marker_with_same_blob
        else (),
        530,
    )
    record = SimpleNamespace(
        issue_number=529,
        role="executor",
        action="implement-change",
        change=CHANGE,
        disposition="ACCEPTED",
        authorization_revision=authorization_revision,
        request_comment_id=40,
        raw_worker_result=json.dumps(
            {"_native_development_dispatch": {"authorization_revision": authorization_revision}}
        ),
    )
    retained = bridge.ApplicationCompletion(
        "RESUMABLE", "application-completion-in-progress", request_comment_id=40
    )
    quality_requested = False
    read_paths: list[str] = []

    def read(repo: str, _token: str, endpoint: str) -> object:
        assert repo == repository
        read_paths.append(endpoint)
        if endpoint == "":
            return {"full_name": repo, "default_branch": "main"}
        if endpoint == "issues/529":
            if case == "issue-rerouted" and quality_requested:
                return {**issue, "state": "closed"}
            return issue
        if endpoint.startswith(("issues/529/timeline", "issues/529/comments")):
            return []
        pytest.fail(f"Unexpected historical or write endpoint: {endpoint}")

    def content(*_: object, path: str, revision: str) -> str:
        if path.startswith("openspec/specs/"):
            assert revision in (D, authorization_revision)
            return "candidate normative body" if revision == D else "legacy normative body"
        assert path == f"openspec/changes/{CHANGE}/tasks.md" and revision == head
        checked = "x" if case.startswith("already-marked") else " "
        return f"## 1. Implementation\n\n- [{checked}] 1.1 Restore the current marker\n"

    frontier = SimpleNamespace(change=CHANGE, event=None)
    carrier = SimpleNamespace(
        disposition="RECONCILIATION_REQUIRED",
        reason=(
            "carrier-confirmed-git-merge-conflict"
            if case == "real-conflict"
            else "initial-carrier-requires-default-reconciliation"
        ),
        branch=branch,
        head_sha=head,
        default_branch="main",
        default_revision=D,
    )

    def scope(*_: object, **kwargs: Any) -> tuple[SimpleNamespace, int] | None:
        assert kwargs["frontier"] == frontier
        assert kwargs["revision"] == head and kwargs["current_revision"] == D
        assert kwargs["pr_number"] == 530
        assert kwargs["slices"] in (((("1.1", True),),), ((("1.1", False),),))
        review = SimpleNamespace(default_branch_revision=reviewed_default, revision=head)
        return (review, 0) if kwargs["semantic_context"](review, ("1.1",)) else None

    def context(*_: object, **kwargs: Any) -> str | None:
        assert kwargs["fresh_marker_correction"] is True
        assert (kwargs["before"], kwargs["after"]) == (reviewed_default, D)
        return None if case == "review-not-applicable" else "FRESH_MARKER_CORRECTION"

    def quality(*_: object, **kwargs: Any) -> bridge.NativeQualityObservation:
        nonlocal quality_requested
        quality_requested = True
        req = kwargs["request"]
        assert (req.issue_number, req.change, req.pr_number, req.branch, req.base_sha) == (
            529,
            CHANGE,
            530,
            branch,
            head,
        )
        assert not req.files
        if case == "quality-pending":
            return bridge.NativeQualityObservation("PENDING")
        checkout = D if case == "wrong-quality-checkout" else head
        return bridge.NativeQualityObservation(
            "PASS",
            (bridge.NativeQualityAttempt(80, 1, "PASS", 81, checkout, head),),
        )

    if old_marker_with_same_blob:
        monkeypatch.setattr(bridge, "_belongs_to_current_frontier", lambda *_: True)
        monkeypatch.setattr(bridge, "_content_sha_at", lambda *_, **__: "9" * 40)
        monkeypatch.setattr(
            bridge,
            "_proof_commit",
            lambda *_: (
                {"message": "Next code save" if case.endswith("-successor") else "Marker"},
                ("a" * 40,),
            ),
        )

        def authored_delta(*_: object) -> frozenset[str]:
            if case == "already-marked-same-message-code":
                return frozenset(("src/ordinary.py",))
            return frozenset((f"openspec/changes/{CHANGE}/tasks.md",))

        monkeypatch.setattr(bridge, "_proof_ancestry", authored_delta)

        def witness(*_: object, **kwargs: Any) -> str:
            assert case == "already-marked-exact-native", "older marker proof must not be read"
            assert kwargs["physical_marker_save"] and kwargs["revision"] == head
            return head

        monkeypatch.setattr(bridge, "_proof_witness", witness)
    monkeypatch.setattr(bridge, "_content_text_at", content)
    monkeypatch.setattr(
        bridge,
        "_canonical_sections",
        lambda body: None if case == "unreadable-current-canonical" else body,
    )
    monkeypatch.setattr(
        bridge,
        "_exact_fresh_marker_correction_context",
        lambda actual, _: actual == b"candidate normative body",
    )
    monkeypatch.setattr(bridge, "_derive_frontier", lambda **_: (frontier, True))
    monkeypatch.setattr(
        bridge,
        "_claimed_open_carriers",
        lambda *_, **__: ({"number": 530},) * (2 if case == "duplicate-pr" else 1),
    )
    monkeypatch.setattr(bridge, "qualify_implementation_carrier", lambda **_: carrier)
    monkeypatch.setattr(bridge, "openspec_review_revision_applies", lambda *_, **__: True)
    monkeypatch.setattr(bridge, "_marker_governed_path_scope", context)
    monkeypatch.setattr(bridge, "_ordinary_implementation_scope", scope)
    monkeypatch.setattr(bridge, "observe_fresh_marker_ordinary_quality", quality)
    monkeypatch.setattr(
        bridge,
        "_application_decisions",
        lambda _: (
            (record,)
            if old_marker_with_same_blob or case in {"current-marker-owner", "historical-same-h"}
            else ()
        ),
    )
    monkeypatch.setattr(
        bridge, "_accepted_marker_request", lambda value: marker if value == record else None
    )
    monkeypatch.setattr(
        bridge, "_current_prewrite_marker_completion", lambda *_, **__: retained, raising=False
    )
    result = bridge.qualify_fresh_marker_preparation(
        repository,
        "local",
        source=source,
        change=CHANGE,
        current_revision=D,
        read=read,
        **({"current_dispatch_identity": (500, 22)} if case == "current-marker-owner" else {}),
    )
    assert result is (
        retained
        if case == "current-marker-owner"
        else case
        in {
            "ready",
            "historical-same-h",
            "already-marked",
            "already-marked-code-successor",
            "already-marked-same-message-code",
        }
    )
    assert quality_requested is (
        case
        in {
            "ready",
            "historical-same-h",
            "quality-pending",
            "wrong-quality-checkout",
            "issue-rerouted",
        }
    )
    assert read_paths
