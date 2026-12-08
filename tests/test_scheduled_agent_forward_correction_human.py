"""Test First for standard reserved Human binding on the existing Application job."""

from dataclasses import replace
from typing import NotRequired, TypedDict

import pytest

from investment_strategy import scheduled_agent_forward_correction_human as human
from investment_strategy.human_authority import DecisionComment, LabelEvent
from investment_strategy.scheduled_agent_forward_correction_source import (
    AcceptedAudit,
    CurrentCorrectionTarget,
    IndependentManifestReview,
    ProspectiveManifest,
)


class Owner(TypedDict):
    id: int
    login: str
    type: str


class IssueLabel(TypedDict):
    name: str
    id: int


class Issue(TypedDict):
    number: int
    state: str
    body: str
    created_at: str
    closed_at: None
    labels: list[IssueLabel]


class Event(TypedDict):
    action: str
    sender: Owner
    issue: Issue
    label: IssueLabel
    repository: dict[str, str]


class Comment(TypedDict):
    id: int
    body: str
    user: Owner
    issue_url: str
    author_association: str
    performed_via_github_app: dict[str, str] | None
    created_at: str
    updated_at: str


class NativeLabelEvent(TypedDict):
    id: int
    event: str
    actor: Owner
    label: IssueLabel
    performed_via_github_app: NotRequired[dict[str, str] | None]
    created_at: str


REPO = "royhsu-work/investment-strategy"
P, D, T = (v * 40 for v in "abc")
OWNER: Owner = {"id": 41, "login": "royhsu-work", "type": "User"}
APPROVAL: IssueLabel = {"name": "human:approved", "id": 16}
TARGET = CurrentCorrectionTarget(
    REPO,
    OWNER["login"],
    41,
    90,
    "example",
    "executor",
    "implement-change",
    92,
    "refs/heads/agent/example",
    P,
    D,
    "main",
)
MANIFEST = ProspectiveManifest(
    REPO,
    90,
    "example",
    92,
    TARGET.ref,
    P,
    D,
    "d" * 40,
    "e" * 40,
    "tests/test_case.py",
    "f" * 40,
    "1" * 40,
    "test: verify new correction",
)
SCOPE = human.ProspectiveApprovalSubject(
    TARGET,
    AcceptedAudit(
        18,
        "9" * 64,
        90,
        "example",
        "2026-12-01T01:00:00Z",
        "executor",
        "implement-change",
        "test: old save",
        files=MANIFEST.files,
    ),
    IndependentManifestReview(25, P, MANIFEST, "2026-12-01T01:01:00Z"),
    "2" * 40,
    T,
)
URL = f"https://api.github.com/repos/{REPO}/issues/90"


def fixture() -> tuple[Event, Issue, Comment, NativeLabelEvent]:
    issue: Issue = {
        "number": 90,
        "state": "open",
        "body": "Change: example",
        "created_at": "2026-12-01T00:55:00Z",
        "closed_at": None,
        "labels": [APPROVAL, {"name": "action:implement-change", "id": 21}],
    }
    event: Event = {
        "action": "labeled",
        "sender": OWNER,
        "issue": issue,
        "label": APPROVAL,
        "repository": {"full_name": REPO, "default_branch": "main"},
    }
    comment: Comment = {
        "id": 32,
        "body": human.approved_prospective_comment_body(SCOPE),
        "user": OWNER,
        "issue_url": URL,
        "author_association": "OWNER",
        "performed_via_github_app": None,
        "created_at": "2026-12-01T01:02:00Z",
        "updated_at": "2026-12-01T01:02:00Z",
    }
    labeled: NativeLabelEvent = {
        "id": 41,
        "event": "labeled",
        "actor": OWNER,
        "label": APPROVAL,
        "performed_via_github_app": None,
        "created_at": "2026-12-01T01:03:00Z",
    }
    return event, issue, comment, labeled


def evaluate(
    *,
    event: Event | None = None,
    issue: Issue | None = None,
    comment: Comment | None = None,
    comments: tuple[Comment, ...] | None = None,
    events: tuple[NativeLabelEvent, ...] | None = None,
    subject: human.ProspectiveApprovalSubject = SCOPE,
) -> human.ReservedProspectiveApproval | None:
    e, i, c, label = fixture()
    return human.qualify_reserved_prospective_approval(
        e if event is None else event,
        subject=subject,
        live_issue=i if issue is None else issue,
        fresh_comment=c if comment is None else comment,
        complete_comments=(c,) if comments is None else comments,
        complete_issue_events=(label,) if events is None else events,
    )


def test_exact_direct_decision_precedes_native_human_only_label_and_reuses_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked: list[str] = []
    canonical = human.is_human_decision_approved

    def observe(
        *,
        expected_ref: str,
        approval_label_present: bool,
        comments: tuple[DecisionComment, ...],
        label_events: tuple[LabelEvent, ...],
    ) -> bool:
        invoked.append(expected_ref)
        return canonical(
            expected_ref=expected_ref,
            approval_label_present=approval_label_present,
            comments=comments,
            label_events=label_events,
        )

    monkeypatch.setattr(human, "is_human_decision_approved", observe)
    qualified = evaluate()
    assert qualified is not None
    assert qualified.comment_id == 32 and qualified.label_event_id == 41
    assert invoked == [human.prospective_decision_ref(SCOPE)]


def test_scope_has_no_unpinned_optional_ids() -> None:
    original = human.prospective_decision_ref(SCOPE)
    assert original != human.prospective_decision_ref(replace(SCOPE, target_sha="8" * 40))
    assert original != human.prospective_decision_ref(replace(SCOPE, normalization_sha="7" * 40))
    assert original != human.prospective_decision_ref(
        replace(SCOPE, audit=replace(SCOPE.audit, accepted_sha256="8" * 64))
    )
    assert original != human.prospective_decision_ref(
        replace(SCOPE, review=replace(SCOPE.review, review_id=26))
    )


@pytest.mark.parametrize(
    "defect",
    [
        "comment created after label",
        "edited",
        "comment app",
        "label app",
        "label app absent",
        "different label ID",
        "unlabeled later",
        "new bot label",
        "duplicate human ref",
        "stale target digest",
        "other user",
        "not actually labeled",
    ],
)
def test_comment_or_owner_status_cannot_bypass_chronology_or_provenance(defect: str) -> None:
    e, i, c, label = fixture()
    comments: tuple[Comment, ...] = (c,)
    events: tuple[NativeLabelEvent, ...] = (label,)
    subject = SCOPE
    if defect == "comment created after label":
        c["created_at"] = c["updated_at"] = label["created_at"]
    elif defect == "edited":
        c["updated_at"] = label["created_at"]
    elif defect == "comment app":
        c["performed_via_github_app"] = {"slug": "connector"}
    elif defect == "label app":
        label["performed_via_github_app"] = {"slug": "connector"}
    elif defect == "label app absent":
        del label["performed_via_github_app"]
    elif defect == "different label ID":
        e["label"] = {**APPROVAL, "id": 20}
    elif defect == "unlabeled later":
        events += ({**label, "id": 45, "event": "unlabeled", "created_at": "2026-12-01T01:04:00Z"},)
    elif defect == "new bot label":
        events += (
            {
                **label,
                "id": 45,
                "performed_via_github_app": {"slug": "github-actions"},
                "created_at": "2026-12-01T01:04:00Z",
            },
        )
    elif defect == "duplicate human ref":
        comments += ({**c, "id": 33},)
    elif defect == "stale target digest":
        subject = replace(SCOPE, target_sha="8" * 40)
    elif defect == "other user":
        e["sender"] = {**OWNER, "id": 47}
    else:
        i = {**i, "labels": i["labels"][1:]}
    assert (
        evaluate(event=e, issue=i, comment=c, comments=comments, events=events, subject=subject)
        is None
    )


def test_one_canonical_comment_terminal_reserved_reference_no_second_direct_comment() -> None:
    event, issue, comment, label = fixture()
    full = comment["body"]
    comment["body"] = full.splitlines()[-1]
    assert (
        evaluate(event=event, issue=issue, comment=comment, comments=(comment,), events=(label,))
        is None
    )
    comment["body"] = full
    approved = evaluate(
        event=event, issue=issue, comment=comment, comments=(comment,), events=(label,)
    )
    assert approved is not None
    assert approved.approved_at == "2026-12-01T01:02:00+00:00"
    assert approved.effective_at == "2026-12-01T01:03:00+00:00"
    assert approved.subject.normalization_sha == SCOPE.normalization_sha
    assert approved.subject.target_sha == T


@pytest.mark.parametrize(
    "case", ["exact", "still-p", "wrong-t", "wrong-d", "missing-app-provenance", "revoked"]
)
def test_passive_postapply_requalifies_same_native_label_and_receipt(case: str) -> None:
    _, issue, comment, label = fixture()
    historical = evaluate()
    assert historical is not None
    if case == "missing-app-provenance":
        del label["performed_via_github_app"]
    events = [label]
    if case == "revoked":
        events += [
            {
                **label,
                "id": label["id"] + 1,
                "event": "unlabeled",
                "created_at": "2026-12-01T01:04:00Z",
            }
        ]
    values = {
        "git/ref/heads/main": {
            "object": {"sha": "9" * 40 if case == "wrong-d" else SCOPE.target.default_revision}
        },
        "git/ref/" + SCOPE.target.ref.removeprefix("refs/"): {
            "object": {
                "sha": {"still-p": SCOPE.target.parent, "wrong-t": "9" * 40}.get(
                    case, SCOPE.target_sha
                )
            }
        },
        "issues/90": issue,
        "issues/comments/32": comment,
    }

    def read(repository: str, token: str, path: str) -> object:
        assert repository == SCOPE.target.repository and token == str(32)
        if path.startswith("issues/90/comments?"):
            return [comment]
        if path.startswith("issues/90/events?"):
            return events
        return values[path]

    assert human.read_observed_reserved_prospective_approval(
        subject=SCOPE,
        token=str(32),
        read=read,
    ) == (historical if case == "exact" else None)
