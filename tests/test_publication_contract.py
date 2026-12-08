"""Contract-shaped tests for publication-only delivery, independent of one Change."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Literal

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest

REPO = "owner/project"
CHANGE = "example-vertical-slice"
D, H, C, TREE, BLOB = (c * 40 for c in "abcde")
BRANCH = f"agent/{CHANGE}"
SOURCE = WorkerRequest(73, "executor", "implement-change")


def test_current_worker_receipt_census_is_independent_of_policy_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = []

    def observe(*_args: object, **kw: object) -> None:
        seen.append(kw["bound_to_source_time"])
        return None  # Trusted native receipt still required; no publication.

    def read(_repo: str, _token: str, path: str) -> dict[str, object]:
        assert not path.startswith("contents/openspec/"), path
        return {}

    monkeypatch.setattr(bridge, "qualify_development_dispatch_source", observe)
    assert (
        bridge.qualify_initial_implementation_delivery(
            REPO,
            "",
            source=SOURCE,
            change=CHANGE,
            revision=H,
            result_kind="ready",
            request_comment_id=117,
            current_revision=D,
            default_branch="main",
            read=read,
        )
        is None
    )
    assert seen == [True]


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("clean", True),
        ("conflict", False),
        ("moving-head", False),
        ("moving-default", False),
        ("unknown", False),
        ("wrong-task", False),
    ],
)
def test_publication_reuses_native_projection_without_granting_ref_writes(
    monkeypatch: pytest.MonkeyPatch, mode: str, expected: bool
) -> None:
    proj = []
    verdict: Literal["INDETERMINATE", "RECONCILIATION_REQUIRED"] = (
        "INDETERMINATE" if mode == "unknown" else "RECONCILIATION_REQUIRED"
    )
    decision = ImplementationCarrierQualification(
        verdict,
        "initial-carrier-requires-default-reconciliation",
        REPO,
        SOURCE.issue_number,
        CHANGE,
        SOURCE.action,
        74,
        branch=BRANCH,
        head_sha=H,
        default_branch="main",
        default_revision=D,
    )

    def read(_repo: str, _token: str, path: str, **kw: object) -> object:
        assert kw.get("method", "GET") == "GET"
        if path == "":
            return {"full_name": REPO, "default_branch": "main"}
        if path == "pulls/74":
            return {
                "number": 74,
                "state": "open",
                "merged": False,
                "draft": False,
                "title": "OpenSpec",
                "body": "Refs #73",
                "head": {"ref": BRANCH, "sha": H, "repo": {"full_name": REPO}},
                "base": {"ref": "main", "sha": D, "repo": {"full_name": REPO}},
            }
        if path.startswith("git/ref/heads/"):
            branch = path.removeprefix("git/ref/heads/")
            return {
                "object": {
                    "sha": C
                    if (mode, branch) in {("moving-head", BRANCH), ("moving-default", "main")}
                    else H
                    if branch == BRANCH
                    else D,
                    "type": "commit",
                }
            }
        raise AssertionError(path)

    def projection(
        _repo: str, _token: str, *, head: str, default: str
    ) -> tuple[str, SimpleNamespace]:
        proj.append((head, default))
        if mode == "conflict":
            raise RuntimeError("native Git conflict")
        return C, SimpleNamespace(tree=TREE)

    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(validation, "_github_json", read)
    monkeypatch.setattr(effects, "qualify_implementation_carrier", lambda **_: decision)
    monkeypatch.setattr(
        effects, "_content_sha_at", lambda *_a, **_k: C if mode == "wrong-task" else BLOB
    )
    monkeypatch.setattr(validation, "native_openspec_integration", projection)

    adapter = effects.GitHubEffectAdapter(
        REPO,
        "",
        SOURCE,
        authorized_change=CHANGE,
        current_revision=D,
        request_comment_id=117,
        expected_result_kind="ready",
    )
    adapter._qualified_delivery_evidence = {
        "revision": H,
        "branch": BRANCH,
        "marker_blob": BLOB,
        "pr_number": 74,
    }
    assert adapter._delivery_carrier_matches() is expected
    if expected:
        assert proj == [(H, D)]
    elif mode in {"unknown", "wrong-task"}:
        assert not proj
    assert not decision.qualified


@pytest.mark.parametrize("outcome", ["PASS", "FAIL", "CONFLICT", "INDETERMINATE"])
def test_formal_publication_rechecks_current_adverse_verdicts(
    monkeypatch: pytest.MonkeyPatch, outcome: Literal["PASS", "FAIL", "CONFLICT", "INDETERMINATE"]
) -> None:
    from hashlib import sha256

    accepted = "2026-10-04T06:00:02Z"
    url = f"https://api.github.com/repos/{REPO}/issues/{SOURCE.issue_number}"
    body = "adapter test: verified attempt-bound acceptance"
    comment = {
        "id": 81,
        "body": body,
        "created_at": accepted,
        "updated_at": accepted,
        "issue_url": url,
    }

    def read(_repo: str, _token: str, path: str) -> dict[str, object]:
        assert path == "issues/comments/81"
        return comment

    windows = []

    def plan(_repo: str, _token: str, **kwargs: object) -> bridge.NativeQualityObservation:
        assert kwargs["accepted_at"] == accepted
        assert kwargs["observe_only"] is True
        windows.append(kwargs.get("bounded_current_marker", False))
        # No historical cutoff here: a late exact FAIL must be seen.
        assert kwargs.get("verdict_before") is None
        return bridge.NativeQualityObservation(outcome)

    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(effects, "_paged_github_list", lambda *_: (comment,))
    monkeypatch.setattr(effects, "is_github_actions_comment", lambda _: True)
    monkeypatch.setattr(
        effects,
        "parse_application_decision",
        lambda _: SimpleNamespace(
            request_comment_id=82,
            disposition="ACCEPTED",
            issue_number=SOURCE.issue_number,
            action=SOURCE.action,
            role=SOURCE.role,
            change=CHANGE,
            result_kind="more-implementation-required",
        ),
    )
    monkeypatch.setattr(effects.GitHubEffectAdapter, "_default_branch", lambda _: "main")
    monkeypatch.setattr(bridge, "plan_native_quality_verification", plan)
    monkeypatch.setattr(bridge, "_native_strict_marker_evidence", lambda *_a, **_kw: [(1, 1, 1)])
    adapter = effects.GitHubEffectAdapter(
        REPO, "", SOURCE, authorized_change=CHANGE, current_revision=D, request_comment_id=117
    )
    adapter._qualified_delivery_evidence = {
        "revision": H,
        "branch": BRANCH,
        "quality": {
            "request_comment_id": 82,
            "accepted_decision_sha256": sha256(body.encode()).hexdigest(),
            "revision": H,
            "branch": BRANCH,
            "authorization_revision": D,
            "workflow_blob": BLOB,
            "obligation_id": "known gate",
        },
        "dispatch": {
            "dispatch_request_comment_id": 85,
            "run_id": 100,
            "run_attempt": 1,
            "authorization_revision": D,
        },
    }
    assert adapter._delivery_gates_are_current() is (outcome == "PASS")
    if outcome == "PASS":
        assert windows == [True]


@pytest.mark.parametrize(
    ("count", "rows", "expected"),
    [
        (0, (), True),
        (2, ({"id": 70}, {"id": 71}), True),
        (3, ({"id": 70}, {"id": 71}), False),
        (-1, (), False),
        (False, (), False),
        (True, ({"id": 70},), False),
        (2.0, ({"id": 70}, {"id": 71}), False),
        (2, ({"id": 70}, {"id": 70}), False),
        (1, ({"id": 0},), False),
        (1, ({"id": True},), False),
        (1, ({"id": 70.0},), False),
    ],
)
def test_scoped_ready_requires_complete_distinct_runtime_ingress_ids(
    count: object, rows: tuple[dict[str, object], ...], expected: bool
) -> None:
    runtime_issue = {"number": 500, "state": "open", "comments": count}
    assert bridge._issue_comment_census_matches(runtime_issue, rows) is expected


@pytest.mark.parametrize(
    ("number", "expected_number", "ok"),
    [(500, 500, True), (500.0, 500, False), (True, 1, False), (501, 500, False)],
)
def test_scoped_ready_requires_exact_positive_integer_runtime_number(
    number: object, expected_number: int, ok: bool
) -> None:
    assert (
        bridge._issue_comment_census_matches(
            {"number": number, "comments": 0}, (), expected_number=expected_number
        )
        is ok
    )


def test_current_review_interval_does_not_rewind_across_a_settled_physical_marker() -> None:
    from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent

    review = ("reviewer", "review-openspec", "pass")
    blocker = ("executor", "implement-change", "spec-blocker")
    lead = ("lead", "resolve-question", "ready-for-openspec-review")
    # Two older renewals must not absorb a later positively observed physical
    # save; subsequent validation-only re-reviews still share its one interval.
    events = tuple(
        FormalLifecycleEvent(
            comment_id=i * 10,
            issue_number=SOURCE.issue_number,
            change=CHANGE,
            role=role,
            action=action,
            result_kind=kind,
            revision=H,
            default_branch_revision=D,
            application_correlation=None,
            successor=None,
            terminal=False,
            valid=True,
        )
        for i, (role, action, kind) in enumerate((review, *(blocker, lead, review) * 4), start=1)
    )
    assert bridge._review_interval_anchor(events, len(events) - 1, 75) == 6
    assert bridge._review_interval_anchor(events, len(events) - 1, None) == 0
