"""Same account is evidence only until the one direct Human attestation qualifies."""

import hashlib
import json
from dataclasses import asdict, replace
from typing import TypedDict

import pytest

from investment_strategy import scheduled_agent_forward_correction_same_account_review as same
from investment_strategy.scheduled_agent_forward_correction_human import (
    approved_prospective_comment_body,
    prospective_decision_ref,
    qualify_reserved_prospective_approval,
)
from investment_strategy.scheduled_agent_forward_correction_source import (
    AcceptedAudit,
    CurrentCorrectionTarget,
)
from tests.test_scheduled_agent_forward_correction_human import MANIFEST, OWNER, SCOPE, fixture

CONTEXT = "6" * 64
NODE = "PRR_exact_review_fixture"
CREATED = SCOPE.review.submitted_at
PID = SCOPE.target.pull_request
REPO = SCOPE.target.repository
MANIFEST_JSON = json.dumps(
    asdict(MANIFEST), sort_keys=True, separators=(",", ":"), ensure_ascii=False
)
BODY = (
    "FORWARD_CORRECTION_MANIFEST_REVIEW\n"
    f"Manifest-SHA256: {MANIFEST.sha256}\n"
    f"Manifest-JSON: {MANIFEST_JSON}\n"
    f"Independent-Context-SHA256: {CONTEXT}\n"
    f"Normalization-Commit: {SCOPE.normalization_sha}\n"
    f"Target-Commit: {SCOPE.target_sha}"
)


def reviews() -> tuple[dict[str, object], dict[str, object]]:
    rest: dict[str, object] = {
        "id": SCOPE.review.review_id,
        "node_id": NODE,
        "commit_id": SCOPE.target.parent,
        "user": OWNER,
        "submitted_at": CREATED,
        "body": BODY,
        "state": "COMMENTED",
        "pull_request_url": f"https://api.github.com/repos/{REPO}/pulls/{PID}",
    }
    gql: dict[str, object] = {
        "id": NODE,
        "fullDatabaseId": str(SCOPE.review.review_id),
        "state": "COMMENTED",
        "author": {"__typename": "User", "databaseId": OWNER["id"], "login": OWNER["login"]},
        "authorCanPushToRepository": True,
        "body": BODY,
        "commit": {"oid": SCOPE.target.parent},
        "submittedAt": CREATED,
        "lastEditedAt": None,
        "editor": None,
        "includesCreatedEdit": False,
        "isMinimized": False,
        "isCopilotCodeReview": False,
        "pullRequest": {"number": PID, "repository": {"nameWithOwner": REPO}},
    }
    return rest, gql


def candidate(
    rest: dict[str, object] | None = None, gql: dict[str, object] | None = None
) -> same.ObservedSameAccountManifestReview | None:
    r, g = reviews()
    return same.observe_same_account_manifest_review(
        SCOPE.target,
        same_review=r if rest is None else rest,
        native_review=g if gql is None else gql,
        expected_review_id=SCOPE.review.review_id,
        expected_manifest_digest=MANIFEST.sha256,
        expected_context_digest=CONTEXT,
    )


def test_native_same_account_commented_does_not_create_authority_until_same_human_receipt() -> None:
    observed = candidate()
    assert observed is not None and observed.review == SCOPE.review
    assert not hasattr(observed, "can_write")
    assert observed.attestation.review_body_sha256 == hashlib.sha256(BODY.encode()).hexdigest()
    subject = replace(SCOPE, same_account_review=observed.attestation)
    assert prospective_decision_ref(SCOPE) != prospective_decision_ref(subject)
    event, issue, comment, label = fixture()
    assert (
        qualify_reserved_prospective_approval(
            event,
            subject=subject,
            live_issue=issue,
            fresh_comment=comment,
            complete_comments=(comment,),
            complete_issue_events=(label,),
        )
        is None
    )
    comment["body"] = approved_prospective_comment_body(subject)
    assert "Independent-Review-Independence: separately-reviewed" in comment["body"]
    assert f"Normalization-Commit: {SCOPE.normalization_sha}" in comment["body"]
    assert f"Target-Commit: {SCOPE.target_sha}" in comment["body"]
    assert (
        qualify_reserved_prospective_approval(
            event,
            subject=subject,
            live_issue=issue,
            fresh_comment=comment,
            complete_comments=(comment,),
            complete_issue_events=(label,),
        )
        is not None
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "APPROVED"),
        ("body", "same account says PASS"),
        ("user", {"id": 77, "login": "another", "type": "User"}),
    ],
)
def test_same_account_rest_without_exact_evidence_is_not_a_candidate(
    field: str, value: object
) -> None:
    rest, gql = reviews()
    assert candidate({**rest, field: value}, gql) is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("lastEditedAt", "2026-12-01T01:05:00Z"),
        ("includesCreatedEdit", True),
        ("body", "wrong body"),
        ("state", "DISMISSED"),
        ("authorCanPushToRepository", False),
    ],
)
def test_cross_channel_exact_unedited_readback_is_required(field: str, value: object) -> None:
    rest, gql = reviews()
    assert candidate(rest, {**gql, field: value}) is None


def test_review_source_does_not_assume_undocumented_app_attribution() -> None:
    rest, gql = reviews()
    assert candidate(rest, gql) is not None  # non-authorizing candidate only
    assert (
        candidate({**rest, "performed_via_github_app": {"slug": "chatgpt-codex-connector"}}, gql)
        is not None
    )


def test_existing_native_apply_and_later_observation_reuse_the_same_direct_attestation() -> None:
    token = "fixture"  # noqa: S105 - local fixture only
    selected, graph = reviews()
    observed = candidate()
    assert observed is not None
    subject = replace(SCOPE, same_account_review=observed.attestation)
    t = subject.target
    event, issue, receipt, label = fixture()
    receipt["body"] = approved_prospective_comment_body(subject)
    key = f"git/ref/{t.ref.removeprefix('refs/')}"
    pull: dict[str, object] = {
        "number": t.pull_request,
        "user": OWNER,
        "head": {"sha": t.parent},
    }
    parents = [{"sha": t.parent}, {"sha": t.default_revision}]
    normalization: dict[str, object] = {
        "sha": subject.normalization_sha,
        "tree": {"sha": MANIFEST.import_tree},
        "parents": parents,
        "message": "Reconcile default-branch ancestry for " + t.change,
    }
    reads: dict[str, object] = {
        f"issues/{t.issue}/comments?sort=created&direction=asc&per_page=100&page=1": [receipt],
        f"pulls/{t.pull_request}": pull,
        f"pulls/{t.pull_request}/reviews?per_page=100&page=1": [selected],
        f"pulls/{t.pull_request}/reviews/{subject.review.review_id}": selected,
        f"git/ref/heads/{t.default_branch}": {"object": {"sha": t.default_revision}},
        key: {"object": {"sha": t.parent}},
        f"git/commits/{subject.normalization_sha}": normalization,
        f"git/commits/{subject.target_sha}": {
            "sha": subject.target_sha,
            "tree": {"sha": MANIFEST.target_tree},
            "parents": [{"sha": subject.normalization_sha}],
            "message": MANIFEST.message,
        },
        f"issues/{t.issue}": issue,
        f"issues/comments/{receipt['id']}": receipt,
        f"issues/{t.issue}/events?per_page=100&page=1": [label],
    }

    def get(repo: str, credential: str, path: str) -> object:
        assert (repo, credential) == (t.repository, token)
        return reads.get(path)

    def graphql(credential: str, node: str) -> object:
        assert (credential, node) == (token, NODE)
        return graph

    class Discovery(TypedDict):
        target: CurrentCorrectionTarget
        audit: AcceptedAudit
        token: str
        read: same.GitHubRead
        read_review_graphql: same.GraphQLRead

    class Exact(Discovery):
        normalization_sha: str
        target_sha: str

    discovery: Discovery = dict(
        target=t,
        audit=subject.audit,
        token=token,
        read=get,
        read_review_graphql=graphql,
    )
    exact: Exact = dict(
        **discovery, normalization_sha=subject.normalization_sha, target_sha=subject.target_sha
    )
    approved = same.read_native_reserved_prospective_approval(event, **exact)
    assert approved is not None
    assert same.read_native_reserved_prospective_approval(event, **discovery) == approved
    fixed_n = f"git/commits/{subject.normalization_sha}"
    reads[fixed_n] = {**normalization, "parents": list(reversed(parents))}
    assert same.read_native_reserved_prospective_approval(event, **discovery) is None
    reads[fixed_n] = normalization
    assert (
        same.read_native_reserved_prospective_approval(
            event, **discovery, normalization_sha=subject.normalization_sha, target_sha="7" * 40
        )
        is None
    )
    assert same.read_native_observed_prospective_approval(**exact) is None
    reads[key] = {"object": {"sha": subject.target_sha}}
    pull["head"] = {"sha": subject.target_sha}
    assert same.read_native_observed_prospective_approval(**exact) == approved
    assert same.read_native_reserved_prospective_approval(event, **exact) is None
    receipt["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    assert same.read_native_observed_prospective_approval(**exact) is None
