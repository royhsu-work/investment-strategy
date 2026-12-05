"""Passive exact GitHub review evidence for one reviewed prospective manifest."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TypeGuard, cast

from investment_strategy.scheduled_agent_forward_correction_source import (
    CompleteProspectiveManifest,
    CurrentCorrectionTarget,
    IndependentManifestReview,
    ProspectiveManifest,
    parse_prospective_manifest,
)
from investment_strategy.scheduled_agent_wire import LineWireContract

MANIFEST_REVIEW_WIRE = LineWireContract(
    "FORWARD_CORRECTION_MANIFEST_REVIEW", ("Manifest-SHA256", "Manifest-JSON")
)


# Conservative read-side ceiling for a native review, not a claimed GitHub
# top-level review limit or a smaller manifest authorization boundary. The
# immutable ACCEPT carries the complete operation inside base64 comment data.
MAX_NATIVE_REVIEW_BODY_CHARS = 65_536
_MAX_LEGACY_REVIEW_BODY_CHARS = 12_000


def native_manifest_review_body(body: object) -> TypeGuard[str]:
    return isinstance(body, str) and len(body) <= MAX_NATIVE_REVIEW_BODY_CHARS


@dataclass(frozen=True, slots=True)
class ManifestReviewExpectation:
    """Trusted current carrier and actual deployed-D observation, not review claims."""

    target: CurrentCorrectionTarget
    review_id: int
    reviewed_revision: str
    manifest_sha256: str
    deployed_at: str
    observed_correction_head: str | None = None


@dataclass(frozen=True, slots=True)
class IndependentReviewerDesignation:
    """Positive external designation and actual manifest author; never from review prose."""

    reviewer_id: int
    reviewer_login: str
    manifest_author_id: int


def _map(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else {}


def _id(value: object) -> int | None:
    if type(value) is int:
        return value if value > 0 else None
    # The documented GitHub BigInt scalar can be a canonical decimal string.
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value):
        return int(value)
    return None


def _time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return time if time.tzinfo is not None else None


def parse_native_review_manifest(
    body: str, content: str, expected_digest: str
) -> ProspectiveManifest | CompleteProspectiveManifest | None:
    try:
        manifest = parse_prospective_manifest(content, expected_digest)
    except (TypeError, ValueError):
        return None
    if isinstance(manifest, ProspectiveManifest) and len(body) > _MAX_LEGACY_REVIEW_BODY_CHARS:
        return None
    return manifest


def _manifest(
    text: object, expected_digest: str
) -> ProspectiveManifest | CompleteProspectiveManifest | None:
    if not native_manifest_review_body(text):
        return None
    fields = MANIFEST_REVIEW_WIRE.parse(text)
    if fields is None or fields["Manifest-SHA256"] != expected_digest:
        return None
    return parse_native_review_manifest(text, fields["Manifest-JSON"], expected_digest)


def verify_independent_manifest_review(
    pull_request: object,
    expected: ManifestReviewExpectation,
    *,
    designation: IndependentReviewerDesignation | None,
) -> IndependentManifestReview | None:
    """Consume one fresh authenticated same-PR GraphQL observation, never a review claim.

    The caller verifies transport, native current PR identity, complete review
    pagination, actual deployed-at D and applicable Reviewer designation. The
    ports here do not create a Reviewer or prove independence from login alone.
    None is unqualified evidence, not a synthetic verdict or write authority.
    """
    if designation is None:
        return None
    pr = _map(pull_request)
    target = expected.target
    pr_author = _map(pr.get("author"))
    pr_author_id = _id(pr_author.get("databaseId"))
    deployed_at = _time(expected.deployed_at)
    live_head = target.parent
    if expected.observed_correction_head is not None:
        live_head = expected.observed_correction_head
        if not re.fullmatch(r"[a-f0-9]{40}", live_head) or live_head in (
            target.parent,
            target.default_revision,
        ):
            return None
    if (
        not re.fullmatch(r"[a-f0-9]{64}", expected.manifest_sha256)
        or expected.reviewed_revision != target.parent
        or _id(expected.review_id) is None
        or isinstance(expected.review_id, str)
        or deployed_at is None
        or type(designation.reviewer_id) is not int
        or designation.reviewer_id <= 0
        or not designation.reviewer_login
        or type(designation.manifest_author_id) is not int
        or designation.manifest_author_id <= 0
        or pr_author_id is None
        or pr_author.get("__typename") != "User"
        or not isinstance(pr_author.get("login"), str)
        or not pr_author.get("login")
        or designation.reviewer_id
        in (pr_author_id, target.owner_id, designation.manifest_author_id)
        or designation.reviewer_login in (pr_author.get("login"), target.owner_login)
        or _id(pr.get("number")) != target.pull_request
        or _map(pr.get("repository")).get("nameWithOwner") != target.repository
        or pr.get("state") != "OPEN"
        or pr.get("isDraft") is not False
        or pr.get("baseRefName") != target.default_branch
        or pr.get("headRefOid") != live_head
        or "refs/heads/" + str(pr.get("headRefName")) != target.ref
    ):
        return None
    inventory = _map(pr.get("reviews"))
    nodes = inventory.get("nodes")
    total = inventory.get("totalCount")
    if (
        not isinstance(nodes, list)
        or type(total) is not int
        or total != len(nodes)
        or _map(inventory.get("pageInfo")).get("hasNextPage") is not False
    ):
        return None
    current_reviews: dict[int, Mapping[str, object]] = {}
    for node in nodes:
        row = _map(node)
        identity = _id(row.get("fullDatabaseId"))
        if identity is None or identity in current_reviews:
            return None
        current_reviews[identity] = row
    review = current_reviews.get(expected.review_id)
    if review is None:
        return None
    author = _map(review.get("author"))
    submitted_at = review.get("submittedAt")
    reviewed_at = _time(submitted_at)
    if (
        review.get("state") != "APPROVED"
        or author.get("__typename") != "User"
        or _id(author.get("databaseId")) != designation.reviewer_id
        or author.get("login") != designation.reviewer_login
        or review.get("authorCanPushToRepository") is not True
        or _map(review.get("commit")).get("oid") != expected.reviewed_revision
        or "lastEditedAt" not in review
        or review["lastEditedAt"] is not None
        or "editor" not in review
        or review["editor"] is not None
        or review.get("includesCreatedEdit") is not False
        or review.get("isCopilotCodeReview") is not False
        or review.get("isMinimized") is not False
        or not isinstance(submitted_at, str)
        or reviewed_at is None
        or reviewed_at <= deployed_at
    ):
        return None
    # A later review cannot be ignored when the authorized reviewer changes
    # their verdict or another eligible reviewer contradicts it at this W.
    for review_id, other in current_reviews.items():
        if review_id == expected.review_id or _map(other.get("commit")).get("oid") != target.parent:
            continue
        same_reviewer = _id(_map(other.get("author")).get("databaseId")) == designation.reviewer_id
        if other.get("state") == "CHANGES_REQUESTED" or (
            same_reviewer and other.get("state") in ("APPROVED", "DISMISSED")
        ):
            other_time = _time(other.get("submittedAt"))
            if (other_time is None or other_time >= reviewed_at) and (
                same_reviewer or other.get("authorCanPushToRepository") is not False
            ):
                return None
    manifest = _manifest(review.get("body"), expected.manifest_sha256)
    if manifest is None or (
        manifest.repository,
        manifest.issue,
        manifest.change,
        manifest.pull_request,
        manifest.ref,
        manifest.parent,
        manifest.default_revision,
    ) != (
        target.repository,
        target.issue,
        target.change,
        target.pull_request,
        target.ref,
        target.parent,
        target.default_revision,
    ):
        return None
    return IndependentManifestReview(
        expected.review_id, expected.reviewed_revision, manifest, submitted_at
    )
