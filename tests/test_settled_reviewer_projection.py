import base64
import hashlib
import json
from typing import Any

import pytest

from investment_strategy.scheduled_agent_action_model import (
    Action,
    ResultKind,
    TypedResult,
    next_action,
    role_for,
)
from investment_strategy.scheduled_agent_application_bridge import (
    CompleteNeverCalledWitness,
    RecoveryProofResult,
)
from investment_strategy.scheduled_agent_formal_qualification import (
    QualificationDecision,
    UnroutedOpenSpecReviewObservation,
    bind_unrouted_openspec_review,
    build_qualification_input,
    qualify_current_formal_consequence,
)
from investment_strategy.scheduled_agent_wire import APPLICATION_DECISION_WIRE

REPO = "owner/repo"
ISSUE_URL = f"https://api.github.com/repos/{REPO}/issues/529"
CHANGE = "bind-review-evidence"
REVIEW = ("reviewer", "review-openspec")
EXECUTOR = ("executor", "implement-change")
REVIEW_IMPLEMENTATION = ("reviewer", "review-implementation")
A_HEAD, A_DEFAULT, B_HEAD, B_DEFAULT, LIVE_DEFAULT = (val * 40 for val in "abcde")
TREE = "f" * 40


def stamp(second: int) -> str:
    return f"2026-12-07T10:05:{second:02}Z"


def row(comment_id: int, second: int, body: str) -> dict[str, object]:
    return {
        "id": comment_id,
        "created_at": stamp(second),
        "updated_at": stamp(second),
        "issue_url": ISSUE_URL,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "body": body,
    }


def route(event_id: int, second: int, kind: str, action: str | None = None) -> dict[str, object]:
    entry: dict[str, object] = {"id": event_id, "created_at": stamp(second), "event": kind}
    if action is not None:
        entry["label"] = {"name": f"action:{action}"}
        entry["actor"] = {"login": "github-actions[bot]"}
    return entry


def formal(
    request: int,
    comment: int,
    second: int,
    action: str,
    result: str,
    head: str,
    default: str,
    evidence: str = "qualified native evidence",
) -> dict[str, object]:
    model_action = Action(action)
    role = role_for(model_action).value
    successor = next_action(model_action, TypedResult(ResultKind(result)))
    successor_text = (
        "terminal"
        if successor is None
        else f"{role_for(successor).value.capitalize()} / {successor.value}"
    )
    marker = (
        "REVIEW_RESULT"
        if role == "reviewer"
        else "MERGE_RESULT"
        if action.startswith("merge-")
        else "ACTION_RESULT"
    )
    return row(
        comment,
        second,
        "\n".join(
            (
                marker,
                "Workflow: #529",
                f"Change: {CHANGE}",
                f"Role: {role}",
                f"Action: {action}",
                f"Result: {result}",
                f"Revision: {head}",
                f"Default-Branch-Revision: {default}",
                f"Application-Correlation: application:{request}:529:{CHANGE}:"
                f"{role}:{action}:{result}:{default}",
                f"Repository-derived successor: {successor_text}",
                f"Evidence: {evidence}",
            )
        ),
    )


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def acceptance(
    request: int,
    comment: int,
    second: int,
    head: str,
    default: str,
    kind: str,
    evidence: str,
    **overrides: object,
) -> dict[str, object]:
    intent = json.dumps(
        {
            "issue_number": 529,
            "change": CHANGE,
            "role": "reviewer",
            "action": "review-openspec",
            "result_kind": kind,
            "evidence_ref": f"https://github.com/{REPO}/commit/{head}",
            "result_content": evidence,
            "requested_effects": [],
            "_semantic_intent_version": 2,
            **overrides,
        }
    )
    body = APPLICATION_DECISION_WIRE.render(
        {
            "Request-Comment": str(request),
            "Request-Body-SHA256": sha(f"native request {request}"),
            "Authorization-Revision": default,
            "Issue": "529",
            "Role": "reviewer",
            "Action": "review-openspec",
            "Change": CHANGE,
            "Result-Kind": kind,
            "Disposition": "ACCEPTED",
            "Worker-Result-SHA256": sha(intent),
            "Application-Intent-B64": base64.b64encode(intent.encode()).decode(),
            "Reason": "native application qualified",
        }
    )
    return row(comment, second, body)


def snapshots(
    *,
    kind_a: str = "pass",
    kind_b: str = "pass",
    direct: bool = False,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    a_evidence = (
        "Direct review A."
        if direct
        else f"Default-Branch-Revision: {A_DEFAULT} Integration-Tree: {TREE}"
    )
    b_evidence = (
        "Direct review B."
        if direct
        else f"Default-Branch-Revision: {B_DEFAULT} Integration-Tree: {TREE}"
    )
    comments = [
        formal(98, 100, 1, "propose-change", "ready-for-openspec-review", A_HEAD, A_DEFAULT),
        acceptance(102, 103, 4, A_HEAD, A_DEFAULT, kind_a, a_evidence),
        formal(102, 104, 5, "review-openspec", kind_a, A_HEAD, A_DEFAULT, a_evidence),
        acceptance(106, 107, 7, B_HEAD, B_DEFAULT, kind_b, b_evidence),
        formal(106, 108, 8, "review-openspec", kind_b, B_HEAD, B_DEFAULT, b_evidence),
    ]
    action = "implement-change" if kind_b == "pass" else "resolve-question"
    timeline = [
        route(1002, 2, "unlabeled", "propose-change"),
        route(1003, 2, "labeled", "review-openspec"),
        route(1011, 10, "unlabeled", "review-openspec"),
        route(1012, 10, "labeled", action),
    ]
    return comments, timeline


def observe(
    comments: list[dict[str, object]],
    timeline: list[dict[str, object]],
    **overrides: Any,
) -> tuple[QualificationDecision, tuple[int | None, ...]]:
    missing_comment_event = overrides.pop("missing_comment_event", None)
    unentered = overrides.pop("unentered", ())
    comment_events = [
        {"id": comment["id"], "event": "commented", "created_at": comment["created_at"]}
        for comment in {entry["id"]: entry for entry in comments}.values()
        if comment["id"] != missing_comment_event
    ]
    options: dict[str, Any] = {
        "state": "open",
        "current_routing": EXECUTOR,
        "current_revision": LIVE_DEFAULT,
        "authorization_ancestry": ((B_DEFAULT, LIVE_DEFAULT),),
    }
    options.update(overrides)
    qualifier = build_qualification_input(
        issue_number=529,
        change=CHANGE,
        comments=comments,
        lifecycle_events=(*timeline, *comment_events),
        **options,
    )
    for witness in unentered:
        qualifier = bind_unrouted_openspec_review(qualifier, witness, tuple(comments))
    return qualify_current_formal_consequence(qualifier), tuple(
        event.comment_id for event in qualifier.events
    )


def test_current_receiver_ignores_live_branch_and_artifacts_but_keeps_raw_history() -> None:
    comments, timeline = snapshots()
    decision, raw = observe(comments, timeline)
    assert decision.qualified, decision
    assert decision.event is not None and decision.event.comment_id == 108
    assert decision.historical_unrouted_openspec_review is None
    assert raw == (100, 104, 108)


def test_findings_can_use_the_same_observed_successor_without_projected_tree() -> None:
    comments, timeline = snapshots(kind_a="findings", kind_b="findings", direct=True)
    decision, _ = observe(comments, timeline, current_routing=("lead", "resolve-question"))
    assert decision.qualified, decision


@pytest.mark.parametrize(
    ("older_kind", "fresh_kind", "actual_routing"),
    [
        ("findings", "pass", EXECUTOR),
        ("pass", "findings", ("lead", "resolve-question")),
    ],
)
def test_changed_verdict_uses_only_the_actual_fresh_successor(
    older_kind: str, fresh_kind: str, actual_routing: tuple[str, str]
) -> None:
    comments, timeline = snapshots(kind_a=older_kind, kind_b=fresh_kind)
    outcome, raw = observe(comments, timeline, current_routing=actual_routing)
    assert outcome.qualified and outcome.event is not None and outcome.event.comment_id == 108
    assert raw == (100, 104, 108)
    old_action = "implement-change" if older_kind == "pass" else "resolve-question"
    timeline[-1]["label"] = {"name": f"action:{old_action}"}
    old_routing = EXECUTOR if older_kind == "pass" else ("lead", "resolve-question")
    wrong, _ = observe(comments, timeline, current_routing=old_routing)
    assert not wrong.qualified


@pytest.mark.parametrize("older_kind", ["pass", "findings"])
def test_full_completed_and_closed_chain_still_needs_canonical_terminal_readback(
    older_kind: str,
) -> None:
    comments, timeline = snapshots(kind_a=older_kind)
    chain = (
        ("implement-change", "ready", "review-implementation"),
        ("review-implementation", "pass", "merge-implementation-pr"),
        ("merge-implementation-pr", "merged", "finalize-change"),
        ("finalize-change", "archive-ready", "review-archive"),
        ("review-archive", "pass", "merge-archive-pr"),
        ("merge-archive-pr", "merged", "finalize-archive"),
        ("finalize-archive", "lifecycle-complete", None),
    )
    for idx, (action, result, successor) in enumerate(chain):
        second = 12 + 3 * idx
        comments.append(
            formal(120 + idx * 2, 121 + idx * 2, second, action, result, B_HEAD, B_DEFAULT)
        )
        timeline.append(route(1100 + 2 * idx, second + 1, "unlabeled", action))
        timeline.append(
            route(1101 + 2 * idx, second + 1, "closed")
            if successor is None
            else route(1101 + 2 * idx, second + 1, "labeled", successor)
        )
    decision, raw = observe(comments, timeline, state="closed", current_routing=None)
    assert decision.qualified, decision
    assert decision.reason == "current-formal-terminal-qualified"
    assert decision.event is not None and decision.event.comment_id == 133
    assert raw[1:3] == (104, 108)

    no_close, _ = observe(comments, timeline[:-1], state="closed", current_routing=None)
    assert not no_close.qualified


@pytest.mark.parametrize("applied", [True, False])
def test_pending_b_cannot_gain_authority_from_passive_view(applied: bool) -> None:
    comments, timeline = snapshots()
    decision, _ = observe(
        comments,
        timeline if applied else timeline[:-2],
        mode="pending",
        current_routing=EXECUTOR if applied else REVIEW,
        source_routing=REVIEW,
        expected_routing=EXECUTOR,
        expected_result_kind="pass",
        expected_application_correlation=f"application:106:529:{CHANGE}:reviewer:review-openspec:pass:{B_DEFAULT}",
        allow_successor_frontier=applied,
    )
    assert not decision.qualified


@pytest.mark.parametrize("older_kind", ["pass", "findings"])
def test_later_pending_result_can_consume_the_observed_historical_edge(older_kind: str) -> None:
    comments, timeline = snapshots(kind_a=older_kind)
    comments.append(formal(110, 111, 12, "implement-change", "ready", B_HEAD, B_DEFAULT))
    decision, _ = observe(
        comments,
        timeline,
        mode="pending",
        source_routing=EXECUTOR,
        expected_routing=REVIEW_IMPLEMENTATION,
        expected_result_kind="ready",
        expected_application_correlation=f"application:110:529:{CHANGE}:executor:implement-change:ready:{B_DEFAULT}",
    )
    assert decision.qualified, decision
    assert decision.event is not None and decision.event.comment_id == 111


@pytest.mark.parametrize(
    "defect",
    [
        "before B",
        "tie B",
        "wrong removal",
        "missing removal",
        "wrong actor",
        "duplicate route",
        "aba",
        "receipt edited",
        "receipt wrong repo",
        "explicit repository mismatch",
        "accept wrong repo",
        "accept edited",
        "accept wrong author",
        "missing accept",
        "accept not on timeline",
        "duplicate accept",
        "duplicate formal",
        "wrong intent H",
        "same exact target",
        "wrong intent evidence",
        "third competing ACCEPT",
        "stale current default without ancestry",
    ],
)
def test_incomplete_or_competing_evidence_is_not_projected(defect: str) -> None:
    comments, timeline = snapshots()
    options: dict[str, object] = {}
    if defect == "before B":
        timeline[-2]["created_at"] = stamp(6)
    elif defect == "tie B":
        timeline[-2]["created_at"] = stamp(8)
    elif defect == "wrong removal":
        timeline[-2]["label"] = {"name": "action:resolve-question"}
    elif defect == "missing removal":
        timeline.pop(-2)
    elif defect == "wrong actor":
        timeline[-1]["actor"] = {"login": "collaborator"}
    elif defect == "duplicate route":
        timeline.append(route(1013, 11, "labeled", "implement-change"))
    elif defect == "aba":
        timeline.extend(
            (
                route(1004, 6, "unlabeled", "review-openspec"),
                route(1005, 6, "labeled", "review-openspec"),
            )
        )
    elif defect == "receipt edited":
        comments[2]["updated_at"] = stamp(6)
    elif defect == "receipt wrong repo":
        comments[2]["issue_url"] = ISSUE_URL.replace("owner", "other")
    elif defect == "explicit repository mismatch":
        options["repository"] = "owner/another-repo"
    elif defect == "accept wrong repo":
        comments[1]["issue_url"] = ISSUE_URL.replace("owner", "other")
    elif defect == "accept edited":
        comments[3]["updated_at"] = stamp(8)
    elif defect == "accept wrong author":
        comments[3]["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    elif defect == "missing accept":
        comments.pop(3)
    elif defect == "accept not on timeline":
        options["missing_comment_event"] = 107
    elif defect == "duplicate accept":
        comments.append({**comments[3], "id": 105})
    elif defect == "duplicate formal":
        comments.append({**comments[4], "id": 109, "created_at": stamp(9), "updated_at": stamp(9)})
    elif defect == "wrong intent H":
        comments[3] = acceptance(
            106,
            107,
            7,
            A_HEAD,
            B_DEFAULT,
            "pass",
            f"Default-Branch-Revision: {B_DEFAULT} Integration-Tree: {TREE}",
        )
    elif defect == "same exact target":
        evidence = f"Default-Branch-Revision: {A_DEFAULT} Integration-Tree: {TREE}"
        comments[3] = acceptance(106, 107, 7, A_HEAD, A_DEFAULT, "pass", evidence)
        comments[4] = formal(106, 108, 8, "review-openspec", "pass", A_HEAD, A_DEFAULT, evidence)
        options["authorization_ancestry"] = ((A_DEFAULT, LIVE_DEFAULT),)
    elif defect == "wrong intent evidence":
        comments[3] = acceptance(106, 107, 7, B_HEAD, B_DEFAULT, "pass", "wrong evidence")
    elif defect == "third competing ACCEPT":
        comments.append(acceptance(109, 110, 9, B_HEAD, B_DEFAULT, "pass", "third intent"))
    elif defect == "stale current default without ancestry":
        options["authorization_ancestry"] = ()
    else:
        raise AssertionError(defect)
    decision, _ = observe(comments, timeline, **options)
    assert not decision.qualified, (defect, decision)


def test_ordinary_route_needs_neither_live_no_call_proof_nor_paired_accepts() -> None:
    comments, timeline = snapshots()
    decision, raw = observe([comments[0], comments[4]], timeline)
    assert decision.qualified, decision
    assert raw == (100, 108)


def test_repeated_unentered_reviews_can_use_the_same_original_source() -> None:
    comments, timeline = snapshots()
    witnesses = []
    for accepted, receipt, request, default in (
        (comments[1], comments[2], 102, A_DEFAULT),
        (comments[3], comments[4], 106, B_DEFAULT),
    ):
        digest = sha(str(accepted["body"]))
        witnesses.append(
            UnroutedOpenSpecReviewObservation(
                REPO,
                int(str(receipt["id"])),
                sha(str(receipt["body"])),
                digest,
                f"application:{request}:529:{CHANGE}:reviewer:review-openspec:pass:{default}",
                TREE,
                LIVE_DEFAULT,
                RecoveryProofResult(
                    "NOT_APPLIED",
                    "SUCCESSOR",
                    CompleteNeverCalledWitness(request, 1, digest, ((request, 1, request),)),
                    "SUCCESSOR",
                    1,
                ),
            )
        )
    options = {
        "current_routing": REVIEW,
        "authorization_ancestry": ((A_DEFAULT, LIVE_DEFAULT), (B_DEFAULT, LIVE_DEFAULT)),
    }
    settled, raw = observe(comments, timeline[:-2], unentered=tuple(witnesses), **options)
    assert settled.qualified and settled.event is not None and settled.event.comment_id == 100
    assert raw == (100, 104, 108)
    incomplete, _ = observe(comments, timeline[:-2], unentered=tuple(witnesses[-1:]), **options)
    assert not incomplete.qualified


def test_actual_third_review_edge_remains_valid_without_prior_artifacts() -> None:
    comments, timeline = snapshots(kind_b="findings")
    comments.extend(
        (
            acceptance(110, 111, 12, TREE, LIVE_DEFAULT, "pass", "Current exact review."),
            formal(
                110, 112, 13, "review-openspec", "pass", TREE, LIVE_DEFAULT, "Current exact review."
            ),
        )
    )
    timeline = [
        *timeline[:-2],
        route(1013, 15, "unlabeled", "review-openspec"),
        route(1014, 15, "labeled", "implement-change"),
    ]
    outcome, raw = observe(comments, timeline)
    assert outcome.qualified and outcome.event is not None and outcome.event.comment_id == 112
    assert raw == (100, 104, 108, 112)
