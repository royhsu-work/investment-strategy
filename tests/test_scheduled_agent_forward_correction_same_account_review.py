"""Same account is evidence only until the one direct Human attestation qualifies."""

import base64
import hashlib
import inspect
import json
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from typing import Protocol, TypedDict, cast

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_forward_correction_review as independent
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
from tests.test_issue_comment_bridge import _application_decision_comment, _effect_request_comment
from tests.test_scheduled_agent_forward_correction_human import (
    APPROVAL,
    MANIFEST,
    OWNER,
    SCOPE,
    Comment,
    NativeLabelEvent,
    fixture,
)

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


def test_legacy_scalar_review_keeps_its_existing_body_budget() -> None:
    old = replace(MANIFEST, message="test: " + "x" * 12_000)
    body = BODY.replace(MANIFEST.sha256, old.sha256).replace(MANIFEST_JSON, old.canonical_json)
    rest, graph = reviews()
    assert (
        same.observe_same_account_manifest_review(
            SCOPE.target,
            same_review={**rest, "body": body},
            native_review={**graph, "body": body},
            expected_review_id=SCOPE.review.review_id,
            expected_manifest_digest=old.sha256,
            expected_context_digest=CONTEXT,
        )
        is None
    )


@pytest.mark.parametrize("reader", ["same-account", "other-account", "graphql-transport"])
def test_native_review_accepts_complete_scope_beyond_legacy_singleton_budget(
    reader: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A complete 80-file replacement is well within the existing accepted
    # Worker/issue-comment envelope, but exceeds the old singleton review limit.
    document = asdict(MANIFEST)
    for field in ("path", "preimage", "postimage"):
        del document[field]
    files = [
        {"path": f"tests/test_correction_{i:03}.py", "expected_sha": "a" * 40, "blob_sha": "b" * 40}
        for i in range(80)
    ]
    document["files"] = files
    raw = json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    body = f"FORWARD_CORRECTION_MANIFEST_REVIEW\nManifest-SHA256: {digest}\nManifest-JSON: {raw}"
    assert 12_000 < len(body) < 16_000
    rest, graph = reviews()

    if reader == "other-account":
        graph.update(
            state="APPROVED",
            body=body,
            author={"__typename": "User", "databaseId": 321, "login": "fixture-reviewer"},
        )
        pr = {
            "number": PID,
            "repository": {"nameWithOwner": REPO},
            "author": {"__typename": "User", "databaseId": OWNER["id"], "login": OWNER["login"]},
            "state": "OPEN",
            "isDraft": False,
            "baseRefName": SCOPE.target.default_branch,
            "headRefOid": SCOPE.target.parent,
            "headRefName": SCOPE.target.ref.removeprefix("refs/heads/"),
            "reviews": {
                "nodes": [graph],
                "totalCount": 1,
                "pageInfo": {"hasNextPage": False},
            },
        }
        result = independent.verify_independent_manifest_review(
            pr,
            independent.ManifestReviewExpectation(
                SCOPE.target,
                SCOPE.review.review_id,
                SCOPE.target.parent,
                digest,
                SCOPE.audit.created_at,
            ),
            designation=independent.IndependentReviewerDesignation(
                321, "fixture-reviewer", OWNER["id"]
            ),
        )
    else:
        same_body = "\n".join(
            (
                body,
                f"Independent-Context-SHA256: {CONTEXT}",
                f"Normalization-Commit: {SCOPE.normalization_sha}",
                f"Target-Commit: {SCOPE.target_sha}",
            )
        )
        rest["body"] = graph["body"] = same_body
        if reader == "graphql-transport":

            class NativeResponse(BytesIO):
                def geturl(self) -> str:
                    return "https://api.github.com/graphql"

            # JSON may escape ASCII without changing the authoritative body.
            # Exercise the transport's actual bounded reader, not its output.
            marker = "unchanged-native-review-envelope-marker"
            graph["body"] = marker
            wrapped = json.dumps({"data": {"node": graph}}, separators=(",", ":"))
            escaped = "".join(f"\\u{ord(char):04x}" for char in same_body)
            response = wrapped.replace(marker, escaped).encode()
            assert len(response) > 64_000
            monkeypatch.setattr(same, "urlopen", lambda *_, **_kw: NativeResponse(response))
            observed_graph = same._read_graphql_review("fixture", NODE)
            assert isinstance(observed_graph, dict)
            graph = observed_graph
        observed = same.observe_same_account_manifest_review(
            SCOPE.target,
            same_review=rest,
            native_review=graph,
            expected_review_id=SCOPE.review.review_id,
            expected_manifest_digest=digest,
            expected_context_digest=CONTEXT,
        )
        result = None if observed is None else observed.review
    assert result is not None
    assert result.manifest.sha256 == digest
    assert json.loads(result.manifest.canonical_json)["files"] == files


@pytest.mark.parametrize(
    "history",
    [
        "unchanged",
        "withdrawn",
        "replaced",
        "missing-citation",
        "withdrawn-at-cut",
        "edited",
        "tied-old-label",
    ],
)
def test_existing_native_apply_and_later_observation_reuse_the_same_direct_attestation(
    history: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = "fixture"  # noqa: S105 - local fixture only
    selected, graph = reviews()
    observed = candidate()
    assert observed is not None
    subject = replace(SCOPE, same_account_review=observed.attestation)
    source = bridge.WorkerRequest(subject.target.issue, "executor", "implement-change")
    old_ingress = _effect_request_comment(
        comment_id=subject.audit.request_comment_id,
        created_at="2026-12-01T00:59:00Z",
        issue_number=source.issue_number,
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change=subject.target.change,
        authorization_revision=subject.target.default_revision,
    )
    old_comment = {
        **_application_decision_comment(old_ingress, comment_id=60),
        "created_at": subject.audit.created_at,
        "updated_at": subject.audit.created_at,
    }
    old_record = bridge.parse_application_decision(old_comment["body"])
    assert old_record is not None
    old_digest = hashlib.sha256(cast(str, old_comment["body"]).encode()).hexdigest()
    subject = replace(subject, audit=replace(subject.audit, accepted_sha256=old_digest))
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
        "": {"full_name": t.repository, "default_branch": t.default_branch},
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
    if history != "unchanged":
        # This prior T is not a proposed detached commit: the actual observer
        # above already recovered its exact completed head. Its later accepted
        # tranche cites the earlier exact-T Quality identity while that Human
        # approval is still effective. This is the existing predecessor shape,
        # not permission for another write or a new historical ledger.
        verdict = bridge.NativeQualityAttempt(
            50, 1, "PYTEST_STEP_FAILURE", job_id=51, checkout_revision=subject.target_sha
        )
        predecessor = {
            "request_comment_id": subject.audit.request_comment_id,
            "accepted_decision_sha256": subject.audit.accepted_sha256,
            "revision": subject.target_sha,
            "forward_correction_comment_id": approved.comment_id,
            "branch": t.ref.removeprefix("refs/heads/"),
            "workflow_blob": "a" * 40,
            "obligation_id": "old-gate",
            "authorization_revision": t.default_revision,
            "attempts": [asdict(verdict)],
        }
        reads["actions/runs/50/attempts/1/jobs"] = {
            "total_count": 1,
            "jobs": [
                {
                    "id": 51,
                    "name": "Python Quality",
                    "run_id": 50,
                    "run_attempt": 1,
                    "head_sha": predecessor["revision"],
                    "status": "completed",
                    "conclusion": "failure",
                    "started_at": "2026-12-01T01:04:00Z",
                    "completed_at": "2026-12-01T01:05:00Z",
                }
            ],
        }
        assert bridge._quality_verdicts_precede(
            t.repository,
            token,
            attempts=(verdict,),
            boundary=datetime(2026, 12, 1, 1, 6, tzinfo=UTC),
            accepted_at=approved.effective_at,
            read=get,
        )
        historical_body = receipt["body"]
        replacement_target = replace(t, parent=subject.target_sha)
        replacement_manifest = replace(
            MANIFEST,
            parent=subject.target_sha,
            preimage=MANIFEST.postimage,
            postimage="3" * 40,
            message="test: verify a separate later correction",
        )
        later = replace(
            subject,
            target=replacement_target,
            audit=replace(
                subject.audit,
                request_comment_id=44,
                accepted_sha256="7" * 64,
                created_at="2026-12-01T01:06:00Z",
                files=replacement_manifest.files,
            ),
            review=replace(
                subject.review,
                review_id=45,
                reviewed_revision=subject.target_sha,
                manifest=replacement_manifest,
                submitted_at="2026-12-01T01:07:00Z",
            ),
            normalization_sha="8" * 40,
            target_sha="9" * 40,
        )
        withdrawal: NativeLabelEvent = {
            **label,
            "id": 46,
            "event": "unlabeled",
            "created_at": (
                "2026-12-01T01:05:30Z" if history == "withdrawn-at-cut" else "2026-12-01T01:08:00Z"
            ),
        }
        history_comments: tuple[Comment, ...] = (receipt,)
        history_events: tuple[NativeLabelEvent, ...] = (label, withdrawal)
        if history == "tied-old-label":
            tied_unlabel: NativeLabelEvent = {
                **label,
                "id": label["id"] - 1,
                "event": "unlabeled",
            }
            history_events = (tied_unlabel, *history_events)
        if history == "replaced":
            replacement: Comment = {
                **receipt,
                "id": 47,
                "body": approved_prospective_comment_body(later),
                "created_at": "2026-12-01T01:09:00Z",
                "updated_at": "2026-12-01T01:09:00Z",
            }
            relabeled: NativeLabelEvent = {
                **label,
                "id": 48,
                "created_at": "2026-12-01T01:10:00Z",
            }
            history_comments += (replacement,)
            history_events += (relabeled,)
            assert (
                qualify_reserved_prospective_approval(
                    event,
                    subject=later,
                    live_issue=issue,
                    fresh_comment=replacement,
                    complete_comments=history_comments,
                    complete_issue_events=history_events,
                )
                is not None
            )
        else:
            issue["labels"] = [item for item in issue["labels"] if item != APPROVAL]
        reads[f"issues/{t.issue}/comments?sort=created&direction=asc&per_page=100&page=1"] = list(
            history_comments
        )
        reads[f"issues/{t.issue}/events?per_page=100&page=1"] = list(history_events)
        if history == "edited":
            receipt["updated_at"] = "2026-12-01T01:07:00Z"
        # Check the provenance gate independently of the existing T!=P live
        # ref refusal: the old label recipe must no longer authorize anything.
        assert (
            qualify_reserved_prospective_approval(
                event,
                subject=subject,
                live_issue=issue,
                fresh_comment=receipt,
                complete_comments=history_comments,
                complete_issue_events=history_events,
            )
            is None
        )
        assert same.read_native_reserved_prospective_approval(event, **exact) is None
        assert receipt["body"] == historical_body
        assert (
            same.read_native_observed_prospective_approval(
                **exact, observed_carrier_sha=subject.target_sha
            )
            is None
        ), "a visible fixed T alone cannot excuse withdrawal"
        new_ingress_at = "2026-12-01T01:05:45Z"
        new_request = _effect_request_comment(
            comment_id=later.audit.request_comment_id,
            created_at=new_ingress_at,
            issue_number=source.issue_number,
            action=source.action,
            role=source.role,
            result_kind="more-implementation-required",
            change=t.change,
            authorization_revision=t.default_revision,
        )
        wire = cast(str, new_request["body"]).splitlines()
        worker = json.loads(base64.b64decode(wire[2].removeprefix("Worker-Result-B64: ")))
        if history != "missing-citation":
            worker["_native_development_predecessor"] = predecessor
        wire[2] = f"Worker-Result-B64: {base64.b64encode(json.dumps(worker).encode()).decode()}"
        new_request["body"] = "\n".join(wire)
        new_comment = {
            **_application_decision_comment(new_request, comment_id=61),
            "created_at": later.audit.created_at,
            "updated_at": later.audit.created_at,
            "issue_url": f"https://api.github.com/repos/{t.repository}/issues/{t.issue}",
        }
        reads["issues/comments/61"] = new_comment
        new_record = bridge.parse_application_decision(new_comment["body"])
        assert new_record is not None
        latest = bridge.NativeQualityObligation(
            later.target_sha,
            t.ref.removeprefix("refs/heads/"),
            "a" * 40,
            "latest-gate",
            later.audit.created_at,
            t.default_branch,
            later.target_sha,
            subject.target_sha,
        )
        old_quality = bridge.NativeQualityObligation(
            subject.target_sha,
            t.ref.removeprefix("refs/heads/"),
            "a" * 40,
            "old-gate",
            subject.audit.created_at,
            t.default_branch,
            later.target_sha,
            t.parent,
            forward_correction_comment_id=approved.comment_id,
            quality_not_before=approved.effective_at,
        )
        old_completion = bridge.ApplicationCompletion(
            "RESUMABLE",
            "fixture historically observed correction",
            old_record.request_comment_id,
            quality_obligation=old_quality,
        )
        latest_completion = bridge.ApplicationCompletion(
            "RESUMABLE",
            "fixture retained latest save",
            new_record.request_comment_id,
            quality_obligation=latest,
        )

        def accepted_state(
            record: bridge.ApplicationDecisionRecord, _: bridge.WorkerRequest
        ) -> bridge.ApplicationCompletion:
            if record == new_record:
                return latest_completion
            checked = same.read_native_observed_prospective_approval(
                **exact, observed_carrier_sha=subject.target_sha
            )
            return (
                old_completion
                if checked == approved
                else replace(old_completion, quality_obligation=None)
            )

        class HistoricalHint(Protocol):
            cutoff: datetime
            forward_correction_comment_id: int

        def historical_owner(
            record: bridge.ApplicationDecisionRecord, _: bridge.WorkerRequest, hint: HistoricalHint
        ) -> bridge.ApplicationCompletion:
            # Compatibility Test First: old reducers have neither hook.
            assert record == old_record
            cutoff = hint.cutoff
            assert cutoff == datetime(2026, 12, 1, 1, 5, 30, tzinfo=UTC)
            assert hint.forward_correction_comment_id == approved.comment_id
            observer = cast(object, same.read_native_observed_prospective_approval)
            historical = cast("Callable[..., object]", observer)(
                **exact, observed_carrier_sha=subject.target_sha, historical_cutoff=cutoff
            )
            return (
                old_completion
                if historical == approved
                else replace(old_completion, quality_obligation=None)
            )

        monkeypatch.setattr(
            bridge,
            "_development_acceptance_source",
            lambda *_a, **kw: SimpleNamespace(
                dispatch_request_comment_id=kw["record"].request_comment_id
            ),
        )
        monkeypatch.setattr(
            bridge,
            "_development_planning_boundary",
            lambda *_a, **_kw: datetime(2026, 12, 1, 1, 5, 30, tzinfo=UTC),
        )
        monkeypatch.setattr(bridge, "_quality_workflow_blob", lambda *_a, **_kw: "a" * 40)

        def fixture_attempt(
            *_a: object,
            observe_terminal_job: Callable[[bridge.NativeQualityJobTiming], None] | None = None,
            **_kw: object,
        ) -> bridge.NativeQualityAttempt:
            if observe_terminal_job is not None:
                jobs = bridge.github_complete_job_inventory(
                    t.repository,
                    token,
                    run_id=verdict.run_id,
                    run_attempt=verdict.run_attempt,
                    read=get,
                )
                assert jobs is not None
                [job] = jobs
                timing = bridge.native_quality_job_timing(verdict, job)
                assert timing is not None
                observe_terminal_job(timing)
            return verdict

        monkeypatch.setattr(bridge, "read_native_quality_attempt", fixture_attempt)
        reads["actions/runs/50/attempts/1"] = {"event": "push"}
        fold = bridge._settled_development_prefix
        optional: dict[str, object] = {}
        if "historical_accepted_state" in inspect.signature(fold).parameters:
            optional["historical_accepted_state"] = historical_owner
        settled = cast("Callable[..., object]", fold)(
            t.repository,
            token,
            source=source,
            accepted=[old_record, new_record],
            decision_times={
                old_record.request_comment_id: subject.audit.created_at,
                new_record.request_comment_id: later.audit.created_at,
            },
            ingress_times={
                old_record.request_comment_id: old_ingress["created_at"],
                new_record.request_comment_id: new_ingress_at,
            },
            issue_comments=(old_comment, new_comment),
            accepted_state=accepted_state,
            current_revision=t.default_revision,
            dispatch_request_id=90,
            phase_a=True,
            current_issue=issue,
            lifecycle_events=(),
            read=get,
            **optional,
        )
        if history in ("missing-citation", "withdrawn-at-cut", "edited", "tied-old-label"):
            assert settled is None
        else:
            assert settled == (
                new_record,
                replace(latest_completion, settled_development_records=(old_record, new_record)),
            )
        return

    receipt["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    assert same.read_native_observed_prospective_approval(**exact) is None
