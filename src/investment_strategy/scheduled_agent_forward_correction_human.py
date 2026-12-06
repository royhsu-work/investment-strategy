"""Reserved Human approval bound to a trusted fixed prospective Git consequence."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from investment_strategy.human_authority import (
    APPROVAL_LABEL,
    DECISION_REF_PREFIX,
    HUMAN_ACTOR,
    DecisionComment,
    decision_comment_from_raw,
    is_human_decision_approved,
    label_event_from_raw,
    parse_decision_ref,
)
from investment_strategy.scheduled_agent_carrier import github_paginated_mappings
from investment_strategy.scheduled_agent_forward_correction_source import (
    PROSPECTIVE_CORRECTION_APPROVAL_WIRE,
    AcceptedAudit,
    CurrentCorrectionTarget,
    IndependentManifestReview,
)
from investment_strategy.scheduled_agent_runtime import normalize_github_issue

GitHubRead = Callable[[str, str, str], object]
_OID = re.compile(r"[a-f0-9]{40}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True, slots=True)
class SameAccountReviewAttestation:
    """Exact native receipt and separately commissioned context, pending Human attestation."""

    review_node_id: str
    review_body_sha256: str
    separate_context_sha256: str


@dataclass(frozen=True, slots=True)
class ProspectiveApprovalSubject:
    """Already qualified live scope, native review, audit context and actual fixed T."""

    target: CurrentCorrectionTarget
    audit: AcceptedAudit
    review: IndependentManifestReview
    normalization_sha: str
    target_sha: str
    same_account_review: SameAccountReviewAttestation | None = None


@dataclass(frozen=True, slots=True)
class ReservedProspectiveApproval:
    """One exact approval proof; not a writer, CarrierPlan, or old acceptance."""

    subject: ProspectiveApprovalSubject
    decision_ref: str
    comment_id: int
    label_event_id: int
    approved_at: str
    effective_at: str


@dataclass(frozen=True, slots=True)
class HistoricalCorrectionObservation:
    """A provisional read cutoff, never a current Human approval."""

    cutoff: datetime
    forward_correction_comment_id: int
    revision: str


def _mapping(raw: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], raw) if isinstance(raw, Mapping) else {}


def _positive(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("approval time has no timezone")
    return stamp


def _owner(raw: object, target: CurrentCorrectionTarget) -> bool:
    actor = _mapping(raw)
    return (
        _positive(actor.get("id")) == target.owner_id
        and actor.get("login") == target.owner_login == HUMAN_ACTOR
        and actor.get("type") == "User"
    )


def prospective_decision_ref(subject: ProspectiveApprovalSubject) -> str:
    """Bind permission to the reviewed operation, not the earlier accepted write."""
    target, audit, review = subject.target, subject.audit, subject.review
    manifest = review.manifest
    if (
        (target.role, target.route) != ("executor", "implement-change")
        or (audit.issue, audit.change, audit.role, audit.action)
        != (target.issue, target.change, target.role, target.route)
        or _positive(audit.request_comment_id) is None
        or _positive(target.owner_id) is None
        or _positive(review.review_id) is None
        or review.reviewed_revision != target.parent
        or not _DIGEST.fullmatch(audit.accepted_sha256)
        or not _OID.fullmatch(subject.target_sha)
        or not _OID.fullmatch(subject.normalization_sha)
        or len(
            {target.parent, target.default_revision, subject.normalization_sha, subject.target_sha}
        )
        != 4
        or not audit.original_git_message.strip()
        or manifest.message.splitlines()[0].strip().casefold()
        == audit.original_git_message.splitlines()[0].strip().casefold()
        or (
            manifest.repository,
            manifest.issue,
            manifest.change,
            manifest.pull_request,
            manifest.ref,
            manifest.parent,
            manifest.default_revision,
        )
        != (
            target.repository,
            target.issue,
            target.change,
            target.pull_request,
            target.ref,
            target.parent,
            target.default_revision,
        )
    ):
        raise ValueError("prospective approval subject is not exact")
    payload = json.dumps(
        [
            target.repository,
            target.issue,
            target.change,
            target.pull_request,
            target.ref,
            target.parent,
            target.default_revision,
            subject.normalization_sha,
            subject.target_sha,
            manifest.sha256,
            audit.request_comment_id,
            audit.accepted_sha256,
            review.review_id,
            review.reviewed_revision,
        ],
        separators=(",", ":"),
    )
    if subject.same_account_review is not None:
        review_attestation = subject.same_account_review
        if (
            not re.fullmatch(r"[A-Za-z0-9_+=/-]{1,160}", review_attestation.review_node_id)
            or not _DIGEST.fullmatch(review_attestation.review_body_sha256)
            or not _DIGEST.fullmatch(review_attestation.separate_context_sha256)
        ):
            raise ValueError("same-account independence attestation identity is invalid")
        # Domain separate the optional proof without changing existing other-account refs.
        payload = json.dumps(
            [
                payload,
                "same-account-separately-reviewed",
                review_attestation.review_node_id,
                review_attestation.review_body_sha256,
                review_attestation.separate_context_sha256,
            ],
            separators=(",", ":"),
        )
    digest = hashlib.sha256(payload.encode()).hexdigest()
    return f"issue:{target.issue}:forward-correction:{digest}"


def approved_prospective_comment_body(subject: ProspectiveApprovalSubject) -> str:
    """One native receipt; the terminal reserved reference binds the whole envelope."""
    target, audit, review = subject.target, subject.audit, subject.review
    approval = PROSPECTIVE_CORRECTION_APPROVAL_WIRE.render(
        {
            "Issue": str(target.issue),
            "Change": target.change,
            "Accepted-Request-Comment": str(audit.request_comment_id),
            "Accepted-Decision-SHA256": audit.accepted_sha256,
            "Repair-PR": str(target.pull_request),
            "Expected-Head": target.parent,
            "Default-Revision": target.default_revision,
            "Independent-Review-ID": str(review.review_id),
            "Reviewed-Revision": review.reviewed_revision,
            "Manifest-SHA256": review.manifest.sha256,
        }
    )
    if subject.same_account_review is not None:
        approval += (
            "\nIndependent-Review-Context-SHA256: "
            + subject.same_account_review.separate_context_sha256
            + "\nIndependent-Review-Independence: separately-reviewed"
            + f"\nNormalization-Commit: {subject.normalization_sha}"
            + f"\nTarget-Commit: {subject.target_sha}"
        )
    return approval + "\n" + DECISION_REF_PREFIX + prospective_decision_ref(subject)


def _reserved_comments(
    raw_comments: tuple[Mapping[str, object], ...],
    *,
    target: CurrentCorrectionTarget,
    expected: str,
) -> tuple[tuple[DecisionComment, ...], Mapping[str, object]] | None:
    entries: list[DecisionComment] = []
    matches: list[Mapping[str, object]] = []
    url = f"https://api.github.com/repos/{target.repository}/issues/{target.issue}"
    for raw in raw_comments:
        body = raw.get("body")
        author = _mapping(raw.get("user"))
        if author.get("login") != target.owner_login or not isinstance(body, str):
            continue
        ref = parse_decision_ref(body)
        if ref is None and not any(
            line.startswith(DECISION_REF_PREFIX) for line in body.splitlines()
        ):
            continue
        if "performed_via_github_app" in raw and raw["performed_via_github_app"] is not None:
            continue
        if (
            not _owner(author, target)
            or raw.get("author_association") != "OWNER"
            or raw.get("issue_url") != url
            or "performed_via_github_app" not in raw
            or _positive(raw.get("id")) is None
            or ref is None
        ):
            return None
        entry = decision_comment_from_raw(raw)
        if any(prior.id == entry.id for prior in entries):
            return None
        entries.append(entry)
        if ref == expected:
            matches.append(raw)
    return (tuple(entries), matches[0]) if len(matches) == 1 else None


def _effective_label(
    raw_events: tuple[Mapping[str, object], ...],
    *,
    label_id: int | None,
) -> Mapping[str, object] | None:
    changes: dict[int, tuple[datetime, Mapping[str, object]]] = {}
    for raw in raw_events:
        label = _mapping(raw.get("label"))
        if raw.get("event") not in ("labeled", "unlabeled") or label.get("name") != APPROVAL_LABEL:
            continue
        # REST timeline represents the label by name; it need not expose its id.
        if label_id is not None and "id" in label and _positive(label.get("id")) != label_id:
            return None
        identity, created_at = _positive(raw.get("id")), raw.get("created_at")
        if identity is None or identity in changes or not isinstance(created_at, str):
            return None
        changes[identity] = (_time(created_at), raw)
    if not changes:
        return None
    _, latest = max(changes.items(), key=lambda item: (item[1][0], item[0]))[1]
    return latest if latest.get("event") == "labeled" else None


def qualify_reserved_prospective_approval(
    event: Mapping[str, object],
    *,
    subject: ProspectiveApprovalSubject,
    live_issue: Mapping[str, object],
    fresh_comment: Mapping[str, object],
    complete_comments: tuple[Mapping[str, object], ...],
    complete_issue_events: tuple[Mapping[str, object], ...],
) -> ReservedProspectiveApproval | None:
    """Verify this native branch from current GitHub facts; never synthesize a comment event."""
    target = subject.target
    payload, event_label = _mapping(event.get("issue")), _mapping(event.get("label"))
    repository = _mapping(event.get("repository"))
    label_id = _positive(event_label.get("id"))
    if (
        event.get("action") != "labeled"
        or "pull_request" in payload
        or _positive(payload.get("number")) != target.issue
        or not _owner(event.get("sender"), target)
        or event_label.get("name") != APPROVAL_LABEL
        or label_id is None
        or repository.get("full_name") != target.repository
        or repository.get("default_branch") != target.default_branch
    ):
        return None
    return _qualify_reserved_observables(
        subject=subject,
        live_issue=live_issue,
        fresh_comment=fresh_comment,
        complete_comments=complete_comments,
        complete_issue_events=complete_issue_events,
        label_id=label_id,
    )


def _qualify_reserved_observables(
    *,
    subject: ProspectiveApprovalSubject,
    live_issue: Mapping[str, object],
    fresh_comment: Mapping[str, object],
    complete_comments: tuple[Mapping[str, object], ...],
    complete_issue_events: tuple[Mapping[str, object], ...],
    label_id: int | None,
) -> ReservedProspectiveApproval | None:
    target = subject.target
    labels = live_issue.get("labels")
    observation = normalize_github_issue(live_issue)
    if (
        not subject.audit.matches(subject.review.manifest)
        or "pull_request" in live_issue
        or observation is None
        or not observation.authoritative
        or observation.state != "open"
        or (observation.issue_number, observation.change, observation.routing)
        != (target.issue, target.change, (target.role, target.route))
        or not isinstance(labels, list)
        or (
            label_id is not None
            and len(
                [
                    label
                    for label in map(_mapping, labels)
                    if label.get("name") == APPROVAL_LABEL
                    and _positive(label.get("id")) == label_id
                ]
            )
            != 1
        )
    ):
        return None
    try:
        expected = prospective_decision_ref(subject)
        comments = _reserved_comments(complete_comments, target=target, expected=expected)
        label_event = _effective_label(complete_issue_events, label_id=label_id)
        if comments is None or label_event is None:
            return None
        selected_comments, canonical_comment = comments
        comment_id = _positive(canonical_comment.get("id"))
        label_event_id = _positive(label_event.get("id"))
        if (
            comment_id is None
            or label_event_id is None
            or not _owner(label_event.get("actor"), target)
            or "performed_via_github_app" not in label_event
            or label_event["performed_via_github_app"] is not None
            or not _owner(fresh_comment.get("user"), target)
            or "performed_via_github_app" not in fresh_comment
            or fresh_comment["performed_via_github_app"] is not None
            or any(
                canonical_comment.get(key) != fresh_comment.get(key)
                for key in (
                    "id",
                    "body",
                    "created_at",
                    "updated_at",
                    "issue_url",
                    "author_association",
                )
            )
            or canonical_comment.get("created_at") != canonical_comment.get("updated_at")
        ):
            return None
        approved, native_label = (
            decision_comment_from_raw(fresh_comment),
            label_event_from_raw(label_event),
        )
        audit_at, reviewed_at = _time(subject.audit.created_at), _time(subject.review.submitted_at)
        if (
            approved.body.removesuffix("\n") != approved_prospective_comment_body(subject)
            or not audit_at < reviewed_at < approved.created_at < native_label.created_at
            or any(
                other.id != approved.id and other.created_at >= native_label.created_at
                for other in selected_comments
            )
            or not is_human_decision_approved(
                expected_ref=expected,
                approval_label_present=True,
                comments=selected_comments,
                label_events=(native_label,),
            )
        ):
            return None
        return ReservedProspectiveApproval(
            subject,
            expected,
            comment_id,
            label_event_id,
            approved.created_at.isoformat(),
            native_label.created_at.isoformat(),
        )
    except (TypeError, ValueError):
        return None


def read_reserved_prospective_approval(
    event: Mapping[str, object],
    *,
    subject: ProspectiveApprovalSubject,
    token: str,
    read: GitHubRead,
) -> ReservedProspectiveApproval | None:
    """Supply actual current Issue/refs, full native activity and a fresh receipt, GET only."""
    return _read_reserved_prospective_approval(subject=subject, token=token, read=read, event=event)


def read_observed_reserved_prospective_approval(
    *,
    subject: ProspectiveApprovalSubject,
    token: str,
    read: GitHubRead,
    observed_heads: tuple[str, str] | None = None,
    historical_cutoff: datetime | None = None,
) -> ReservedProspectiveApproval | None:
    """Read the same approval from native timeline, without forging a webhook.

    The subject still requires bound review and fixed N/T. Observed heads only
    pin the live snapshot: the materialization owner must prove descendant
    ancestry separately. Never use this read-only path to authorize a write.
    """
    return _read_reserved_prospective_approval(
        subject=subject,
        token=token,
        read=read,
        event=None,
        observed_heads=observed_heads,
        historical_cutoff=historical_cutoff,
    )


def _read_reserved_prospective_approval(
    *,
    subject: ProspectiveApprovalSubject,
    token: str,
    read: GitHubRead,
    event: Mapping[str, object] | None,
    observed_heads: tuple[str, str] | None = None,
    historical_cutoff: datetime | None = None,
) -> ReservedProspectiveApproval | None:
    target = subject.target

    def get(path: str) -> object:
        return read(target.repository, token, path)

    def pages(path: str) -> tuple[Mapping[str, object], ...]:
        return github_paginated_mappings(
            target.repository,
            token,
            path,
            read=read,
            incomplete_error="reserved approval history incomplete",
            malformed_error="reserved approval history malformed",
        )

    default_sha, carrier_sha = (
        observed_heads
        if event is None and observed_heads is not None
        else (target.default_revision, subject.target_sha if event is None else target.parent)
    )
    try:
        if (
            _mapping(_mapping(get(f"git/ref/heads/{target.default_branch}")).get("object")).get(
                "sha"
            )
            != default_sha
            or _mapping(
                _mapping(get("git/ref/" + target.ref.removeprefix("refs/"))).get("object")
            ).get("sha")
            != carrier_sha
        ):
            return None
        comments = pages(f"issues/{target.issue}/comments?sort=created&direction=asc")
        selected = _reserved_comments(
            comments, target=target, expected=prospective_decision_ref(subject)
        )
        if selected is None:
            return None
        comment_id = _positive(selected[1].get("id"))
        if comment_id is None:
            return None
        live_issue = _mapping(get(f"issues/{target.issue}"))
        fresh_comment = _mapping(get(f"issues/comments/{comment_id}"))
        events = pages(f"issues/{target.issue}/events")
        if event is not None:
            return qualify_reserved_prospective_approval(
                event,
                subject=subject,
                live_issue=live_issue,
                fresh_comment=fresh_comment,
                complete_comments=comments,
                complete_issue_events=events,
            )
        if historical_cutoff is not None:
            # Titles or later snapshots do not authorize replay. Reconstruct
            # only the earlier interval preceding the sealed successor.
            bound_ids = {comment.id for comment in selected[0]}
            prior_comments = []
            for row in comments:
                if row.get("id") not in bound_ids:
                    continue
                stamp = row.get("created_at")
                if not isinstance(stamp, str):
                    return None
                when = _time(stamp)
                if when == historical_cutoff:
                    return None
                if when < historical_cutoff:
                    prior_comments.append(row)
            prior_events = []
            event_times: list[datetime] = []
            label_ids = set()
            for row in events:
                label = _mapping(row.get("label"))
                if row.get("event") not in ("labeled", "unlabeled") or (
                    label.get("name") != APPROVAL_LABEL
                ):
                    continue
                stamp = row.get("created_at")
                if not isinstance(stamp, str):
                    return None
                when = _time(stamp)
                if when == historical_cutoff:
                    return None
                if when < historical_cutoff:
                    if "id" in label:
                        identity = _positive(label.get("id"))
                        if identity is None:
                            return None
                        label_ids.add(identity)
                    prior_events.append(row)
                    event_times.append(when)
            # A latest same-second tie cannot establish which label state
            # was effective. Event IDs identify records, not causal order.
            if len(label_ids) > 1 or (event_times and event_times.count(max(event_times)) != 1):
                return None
            return _qualify_reserved_observables(
                subject=subject,
                live_issue=live_issue,
                fresh_comment=fresh_comment,
                complete_comments=tuple(prior_comments),
                complete_issue_events=tuple(prior_events),
                label_id=None,
            )
        labels = live_issue.get("labels")
        if not isinstance(labels, list):
            return None
        approval_ids = [
            _positive(label.get("id"))
            for label in map(_mapping, labels)
            if label.get("name") == APPROVAL_LABEL
        ]
        if len(approval_ids) != 1 or (label_id := approval_ids[0]) is None:
            return None
        return _qualify_reserved_observables(
            subject=subject,
            live_issue=live_issue,
            fresh_comment=fresh_comment,
            complete_comments=comments,
            complete_issue_events=events,
            label_id=label_id,
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def apply_reserved_prospective_approval(
    event: Mapping[str, object],
    *,
    repository: str,
    token: str,
    current_revision: str,
    read: GitHubRead,
    subject: ProspectiveApprovalSubject | None = None,
    apply: Callable[[ReservedProspectiveApproval], int] | None = None,
) -> int:
    """Only the existing serialized Application may hand off verified authority."""
    if subject is None or (subject.target.repository, subject.target.default_revision) != (
        repository,
        current_revision,
    ):
        print("NO_WRITE: trusted-reviewed-prospective-subject-unavailable")
        return 1
    approved = read_reserved_prospective_approval(event, subject=subject, token=token, read=read)
    if approved is None:
        print("NO_WRITE: reserved-prospective-human-approval-unqualified")
        return 1
    if apply is None:
        print("NO_WRITE: existing-nested-application-executor-unavailable")
        return 1
    return apply(approved)
