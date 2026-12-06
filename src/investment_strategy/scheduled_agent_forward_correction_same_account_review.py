"""Bind an authenticated same-account review to one separate Human attestation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.request import Request, urlopen

from investment_strategy.human_authority import DECISION_REF_PREFIX
from investment_strategy.scheduled_agent_carrier import github_paginated_mappings
from investment_strategy.scheduled_agent_forward_correction_human import (
    GitHubRead,
    ProspectiveApprovalSubject,
    ReservedProspectiveApproval,
    SameAccountReviewAttestation,
    read_observed_reserved_prospective_approval,
    read_reserved_prospective_approval,
)
from investment_strategy.scheduled_agent_forward_correction_review import (
    MAX_NATIVE_REVIEW_BODY_CHARS,
    _id,
    _map,
    _time,
    native_manifest_review_body,
    parse_native_review_manifest,
)
from investment_strategy.scheduled_agent_forward_correction_source import (
    PROSPECTIVE_CORRECTION_APPROVAL_WIRE,
    AcceptedAudit,
    CurrentCorrectionTarget,
    IndependentManifestReview,
)
from investment_strategy.scheduled_agent_validation_resource import _reconciliation_message
from investment_strategy.scheduled_agent_wire import LineWireContract

SAME_ACCOUNT_MANIFEST_REVIEW_WIRE = LineWireContract(
    "FORWARD_CORRECTION_MANIFEST_REVIEW",
    (
        "Manifest-SHA256",
        "Manifest-JSON",
        "Independent-Context-SHA256",
        "Normalization-Commit",
        "Target-Commit",
    ),
)
CONTEXT_PREFIX = "Independent-Review-Context-SHA256: "
SEPARATE_CONTEXT_ATTESTATION = "Independent-Review-Independence: separately-reviewed"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_OID = re.compile(r"[0-9a-f]{40}")
N_PREFIX = "Normalization-Commit: "
T_PREFIX = "Target-Commit: "
_NODE = re.compile(r"[A-Za-z0-9_+=/-]{1,160}")
GraphQLRead = Callable[[str, str], object]


@dataclass(frozen=True, slots=True)
class ObservedSameAccountManifestReview:
    """Observation only; same GitHub account supplies no independence by itself."""

    review: IndependentManifestReview
    attestation: SameAccountReviewAttestation
    normalization_sha: str
    target_sha: str


def _native_owner_id(raw: object, target: CurrentCorrectionTarget) -> bool:
    actor = _map(raw)
    return (
        actor.get("type") == "User"
        and _id(actor.get("id")) == target.owner_id
        and actor.get("login") == target.owner_login
    )


def observe_same_account_manifest_review(
    target: CurrentCorrectionTarget,
    *,
    same_review: object,
    native_review: object,
    expected_review_id: int,
    expected_manifest_digest: str,
    expected_context_digest: str,
) -> ObservedSameAccountManifestReview | None:
    """Check exact same-PR native receipt; never promote it alone to independent PASS."""
    rest, graph = _map(same_review), _map(native_review)
    node_id, body, submitted = rest.get("node_id"), rest.get("body"), rest.get("submitted_at")
    author, pr = _map(graph.get("author")), _map(graph.get("pullRequest"))
    if (
        _id(rest.get("id")) != expected_review_id
        or _id(graph.get("fullDatabaseId")) != expected_review_id
        or not isinstance(node_id, str)
        or not _NODE.fullmatch(node_id)
        or graph.get("id") != node_id
        or rest.get("state") != "COMMENTED"
        or graph.get("state") != "COMMENTED"
        or not _native_owner_id(rest.get("user"), target)
        or author.get("__typename") != "User"
        or _id(author.get("databaseId")) != target.owner_id
        or author.get("login") != target.owner_login
        or graph.get("authorCanPushToRepository") is not True
        or rest.get("pull_request_url")
        != f"https://api.github.com/repos/{target.repository}/pulls/{target.pull_request}"
        or _id(pr.get("number")) != target.pull_request
        or _map(pr.get("repository")).get("nameWithOwner") != target.repository
        or rest.get("commit_id") != target.parent
        or _map(graph.get("commit")).get("oid") != target.parent
        or "lastEditedAt" not in graph
        or graph["lastEditedAt"] is not None
        or "editor" not in graph
        or graph["editor"] is not None
        or graph.get("includesCreatedEdit") is not False
        or graph.get("isMinimized") is not False
        or graph.get("isCopilotCodeReview") is not False
        or not isinstance(submitted, str)
        or _time(submitted) is None
        or _time(graph.get("submittedAt")) != _time(submitted)
        or not native_manifest_review_body(body)
        or graph.get("body") != body
    ):
        return None
    fields = SAME_ACCOUNT_MANIFEST_REVIEW_WIRE.parse(body)
    if (
        fields is None
        or not _DIGEST.fullmatch(expected_context_digest)
        or fields["Independent-Context-SHA256"] != expected_context_digest
        or fields["Manifest-SHA256"] != expected_manifest_digest
    ):
        return None
    normalization_sha, target_sha = fields["Normalization-Commit"], fields["Target-Commit"]
    if (
        not _OID.fullmatch(normalization_sha)
        or not _OID.fullmatch(target_sha)
        or len({target.parent, target.default_revision, normalization_sha, target_sha}) != 4
    ):
        return None
    manifest = parse_native_review_manifest(body, fields["Manifest-JSON"], expected_manifest_digest)
    if manifest is None:
        return None
    if (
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
    return ObservedSameAccountManifestReview(
        IndependentManifestReview(expected_review_id, target.parent, manifest, submitted),
        SameAccountReviewAttestation(
            node_id, hashlib.sha256(body.encode()).hexdigest(), expected_context_digest
        ),
        normalization_sha,
        target_sha,
    )


_REVIEW_QUERY = """
query ($id: ID!) {
  node(id: $id) {
    ... on PullRequestReview {
      id fullDatabaseId state author { __typename ... on User { databaseId login } }
      authorCanPushToRepository body commit { oid } submittedAt
      lastEditedAt editor { login } includesCreatedEdit isMinimized isCopilotCodeReview
      pullRequest { number repository { nameWithOwner } }
    }
  }
}
"""


# A code point can occupy two escaped UTF-16 units in the JSON envelope.
# Allow the complete bounded review body plus the fixed query's metadata.
_MAX_GRAPHQL_REVIEW_BYTES = MAX_NATIVE_REVIEW_BODY_CHARS * 12 + 16_384


def _read_graphql_review(token: str, node_id: str) -> object:
    """Same existing GitHub credential, fixed endpoint, a read-only GraphQL query."""
    if not _NODE.fullmatch(node_id):
        return None
    query = Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": _REVIEW_QUERY, "variables": {"id": node_id}}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    query.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(query, timeout=20) as response:  # noqa: S310 - fixed GitHub API endpoint
        if response.geturl() != "https://api.github.com/graphql":
            return None
        raw = response.read(_MAX_GRAPHQL_REVIEW_BYTES + 1)
    if len(raw) > _MAX_GRAPHQL_REVIEW_BYTES:
        return None
    result = _map(json.loads(raw))
    if result.get("errors"):
        return None
    return _map(result.get("data")).get("node")


@dataclass(frozen=True, slots=True)
class SameAccountReceiptCandidate:
    """Untrusted discovery fields only, never a review or an authorization."""

    issue_number: int
    change: str
    pull_request: int
    parent_sha: str
    default_revision: str
    accepted_request_id: int
    accepted_digest: str
    reviewed_revision: str
    review_id: int
    manifest_digest: str
    context_digest: str
    normalization_sha: str
    target_sha: str


def parse_same_account_prospective_receipt(body: object) -> SameAccountReceiptCandidate | None:
    """Parse the one exact envelope to discover which objects require trusted reads."""
    if not isinstance(body, str) or len(body) > 12_000:
        return None
    lines = body.removesuffix("\n").split("\n")
    if (
        len(lines) < 6
        or not lines[-5].startswith(CONTEXT_PREFIX)
        or lines[-4] != SEPARATE_CONTEXT_ATTESTATION
        or not lines[-3].startswith(N_PREFIX)
        or not lines[-2].startswith(T_PREFIX)
        or not lines[-1].startswith(DECISION_REF_PREFIX)
    ):
        return None
    fields = PROSPECTIVE_CORRECTION_APPROVAL_WIRE.parse("\n".join(lines[:-5]))
    if fields is None:
        return None
    issue, pr, accepted, review = (
        _id(fields[name])
        for name in ("Issue", "Repair-PR", "Accepted-Request-Comment", "Independent-Review-ID")
    )
    n, t = lines[-3].removeprefix(N_PREFIX), lines[-2].removeprefix(T_PREFIX)
    context = lines[-5].removeprefix(CONTEXT_PREFIX)
    p, d = fields["Expected-Head"], fields["Default-Revision"]
    if (
        issue is None
        or pr is None
        or accepted is None
        or review is None
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", fields["Change"])
        or fields["Change"] == "unset"
        or not re.fullmatch(
            rf"{DECISION_REF_PREFIX}issue:{issue}:forward-correction:[0-9a-f]{{64}}", lines[-1]
        )
        or not all(_OID.fullmatch(sha) for sha in (p, d, n, t))
        or len({p, d, n, t}) != 4
        or fields["Reviewed-Revision"] != p
        or not all(
            _DIGEST.fullmatch(digest)
            for digest in (fields["Accepted-Decision-SHA256"], fields["Manifest-SHA256"], context)
        )
    ):
        return None
    return SameAccountReceiptCandidate(
        issue,
        fields["Change"],
        pr,
        p,
        d,
        accepted,
        fields["Accepted-Decision-SHA256"],
        fields["Reviewed-Revision"],
        review,
        fields["Manifest-SHA256"],
        context,
        n,
        t,
    )


def _receipt_request(
    raw_comments: tuple[Mapping[str, object], ...],
    target: CurrentCorrectionTarget,
    audit: AcceptedAudit,
    *,
    observe_history: bool,
) -> SameAccountReceiptCandidate | None:
    matches: list[SameAccountReceiptCandidate] = []
    expected = (
        target.issue,
        target.change,
        target.pull_request,
        target.parent,
        audit.request_comment_id,
        audit.accepted_sha256,
        target.parent,
    )
    for row in raw_comments:
        if not _native_owner_id(row.get("user"), target):
            continue
        candidate = parse_same_account_prospective_receipt(row.get("body"))
        if (
            candidate is not None
            and (
                candidate.issue_number,
                candidate.change,
                candidate.pull_request,
                candidate.parent_sha,
                candidate.accepted_request_id,
                candidate.accepted_digest,
                candidate.reviewed_revision,
            )
            == expected
            and (observe_history or candidate.default_revision == target.default_revision)
        ):
            matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _matches_reviewed_git_objects(
    target: CurrentCorrectionTarget,
    observed: ObservedSameAccountManifestReview,
    get: Callable[[str], object],
) -> bool:
    """The two published IDs must resolve to the independently reviewed exact graph."""
    manifest = observed.review.manifest
    n, t = observed.normalization_sha, observed.target_sha
    requirements = (
        (
            n,
            (target.parent, target.default_revision),
            manifest.import_tree,
            _reconciliation_message(target.change),
        ),
        (t, (n,), manifest.target_tree, manifest.message),
    )
    for oid, order, tree, message in requirements:
        commit = _map(get(f"git/commits/{oid}"))
        parents = commit.get("parents")
        if (
            commit.get("sha") != oid
            or _map(commit.get("tree")).get("sha") != tree
            or commit.get("message") != message
            or not isinstance(parents, list)
            or tuple(_map(parent).get("sha") for parent in parents) != order
        ):
            return False
    return True


def _native_same_account_subject(
    *,
    target: CurrentCorrectionTarget,
    audit: AcceptedAudit,
    normalization_sha: str | None,
    target_sha: str | None,
    token: str,
    read: GitHubRead,
    read_review_graphql: GraphQLRead,
    before_write: bool,
    observed_carrier_sha: str | None = None,
) -> ProspectiveApprovalSubject | None:
    repo = target.repository

    def get(path: str) -> object:
        return read(repo, token, path)

    def pages(path: str) -> tuple[Mapping[str, object], ...]:
        return github_paginated_mappings(
            repo,
            token,
            path,
            read=read,
            incomplete_error="same-account exact review inventory incomplete",
            malformed_error="same-account exact review inventory malformed",
        )

    request = _receipt_request(
        pages(f"issues/{target.issue}/comments?sort=created&direction=asc"),
        target,
        audit,
        observe_history=observed_carrier_sha is not None and not before_write,
    )
    if request is None:
        return None
    n, t = request.normalization_sha, request.target_sha
    target = replace(target, default_revision=request.default_revision)
    expected_head = target.parent if before_write else (observed_carrier_sha or t)
    if (normalization_sha is not None and normalization_sha != n) or (
        target_sha is not None and target_sha != t
    ):
        return None
    review_id = request.review_id
    pr = _map(get(f"pulls/{target.pull_request}"))
    if (
        _id(pr.get("number")) != target.pull_request
        or not _native_owner_id(pr.get("user"), target)
        or _map(pr.get("head")).get("sha") != expected_head
    ):
        return None
    all_reviews = pages(f"pulls/{target.pull_request}/reviews")
    matches = [row for row in all_reviews if _id(row.get("id")) == review_id]
    selected = _map(get(f"pulls/{target.pull_request}/reviews/{review_id}"))
    node_id = selected.get("node_id")
    chronology = _time(selected.get("submitted_at"))
    if (
        len(matches) != 1
        or not isinstance(node_id, str)
        or chronology is None
        or any(
            matches[0].get(k) != selected.get(k)
            for k in (
                "id",
                "node_id",
                "commit_id",
                "body",
                "user",
                "submitted_at",
                "state",
                "pull_request_url",
            )
        )
    ):
        return None
    for item in all_reviews:
        if _id(item.get("id")) == review_id or item.get("commit_id") != target.parent:
            continue
        content = item.get("body")
        if item.get("state") == "CHANGES_REQUESTED" or (
            _native_owner_id(item.get("user"), target)
            and isinstance(content, str)
            and content.startswith(SAME_ACCOUNT_MANIFEST_REVIEW_WIRE.marker)
        ):
            when = _time(item.get("submitted_at"))
            if when is None or when >= chronology:
                return None
    observed = observe_same_account_manifest_review(
        target,
        same_review=selected,
        native_review=read_review_graphql(token, node_id),
        expected_review_id=review_id,
        expected_manifest_digest=request.manifest_digest,
        expected_context_digest=request.context_digest,
    )
    if (
        observed is None
        or (observed.normalization_sha, observed.target_sha) != (n, t)
        or not _matches_reviewed_git_objects(target, observed, get)
    ):
        return None
    return ProspectiveApprovalSubject(
        target,
        audit,
        observed.review,
        n,
        t,
        same_account_review=observed.attestation,
    )


def read_native_observed_prospective_approval(
    *,
    target: CurrentCorrectionTarget,
    audit: AcceptedAudit,
    normalization_sha: str | None = None,
    target_sha: str | None = None,
    observed_carrier_sha: str | None = None,
    historical_cutoff: datetime | None = None,
    token: str,
    read: GitHubRead,
    read_review_graphql: GraphQLRead | None = None,
) -> ReservedProspectiveApproval | None:
    """Read the same native approval; the materialization owner must prove any descendants."""
    try:
        subject = _native_same_account_subject(
            target=target,
            audit=audit,
            normalization_sha=normalization_sha,
            target_sha=target_sha,
            token=token,
            read=read,
            before_write=False,
            observed_carrier_sha=observed_carrier_sha,
            read_review_graphql=_read_graphql_review
            if read_review_graphql is None
            else read_review_graphql,
        )
        return (
            None
            if subject is None
            else read_observed_reserved_prospective_approval(
                subject=subject,
                token=token,
                read=read,
                historical_cutoff=historical_cutoff,
                observed_heads=None
                if observed_carrier_sha is None
                else (target.default_revision, observed_carrier_sha),
            )
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def read_native_reserved_prospective_approval(
    event: Mapping[str, object],
    *,
    target: CurrentCorrectionTarget,
    audit: AcceptedAudit,
    normalization_sha: str | None = None,
    target_sha: str | None = None,
    token: str,
    read: GitHubRead,
    read_review_graphql: GraphQLRead | None = None,
) -> ReservedProspectiveApproval | None:
    """Before any ref mutation, use the same receipt on the existing Human-only label event."""
    try:
        subject = _native_same_account_subject(
            target=target,
            audit=audit,
            normalization_sha=normalization_sha,
            target_sha=target_sha,
            token=token,
            read=read,
            before_write=True,
            read_review_graphql=_read_graphql_review
            if read_review_graphql is None
            else read_review_graphql,
        )
        return (
            None
            if subject is None
            else read_reserved_prospective_approval(event, subject=subject, token=token, read=read)
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return None
