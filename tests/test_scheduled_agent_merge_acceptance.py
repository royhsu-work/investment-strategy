"""Regressions for application-time merge acceptance."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

import investment_strategy.scheduled_agent_merge_acceptance as merge_acceptance
from investment_strategy.native_closing_preflight import (
    MergePresentationInput,
    MergeStrategy,
    NativeClosingPreflightResult,
    evaluate_native_closing_preflight,
    has_native_closing_reference,
)
from investment_strategy.scheduled_agent_carrier import (
    QualifiedCarrierPlan,
    SettledMergeCarrier,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_effects import ApplyResult, EffectBatch
from investment_strategy.scheduled_agent_merge_acceptance import (
    MergeAcceptanceSnapshot,
    merge_acceptance_allows,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from investment_strategy.workflow_dispatch import (
    DispatchPreflight,
    EnumerationEvidence,
    ObservationProvenance,
    RepositoryIssueSnapshot,
)

HEAD = "367ec125f919546443e2f006bec2a1ae1a78d4ce"
STALE_HEAD = "0000000000000000000000000000000000000000"
CORRECTED_HEAD = "1111111111111111111111111111111111111111"


def _bound_reviews(comments: tuple[dict[str, object], ...]) -> tuple[dict[str, object], ...]:
    """Supply complete application-produced envelopes for legacy shape fixtures."""
    bound: list[dict[str, object]] = []
    for comment in comments:
        body = str(comment["body"])
        action = "review-archive" if "review-archive" in body else "review-implementation"
        match = re.search(r"Default-Branch-Revision: ([0-9a-f]{40})", body)
        revision = "a" * 40 if match is None else match.group(1)
        if not body.startswith("## REVIEW_RESULT"):
            body = "REVIEW_RESULT\n" + body
        body += (
            "\nWorkflow: #159\nChange: prevent-native-closing-bypass\nRole: reviewer"
            + (f"\nDefault-Branch-Revision: {revision}" if match is None else "")
            + f"\nApplication-Correlation: application:{comment['id']}:159:"
            f"prevent-native-closing-bypass:reviewer:{action}:pass:{revision}"
            + f"\nRepository-derived successor: Executor / {action.replace('review-', 'merge-')}-pr"
        )
        bound.append({**comment, "body": body})
    return tuple(bound)


def _accepted(**overrides: object) -> MergeAcceptanceSnapshot:
    values: dict[str, object] = {
        "pr_open": True,
        "current_head_sha": HEAD,
        "expected_head_sha": HEAD,
        "reviewer_pass_head_sha": HEAD,
        "required_checks_pass": True,
        "non_closing_linkage": True,
        "native_closing_preflight_allowed": True,
        "contradictory_evidence": False,
        "human_input_fresh": True,
        "complete": True,
    }
    values.update(overrides)
    return MergeAcceptanceSnapshot(**values)  # type: ignore[arg-type]


def _merge_worker_result() -> str:
    return json.dumps(
        {
            "issue_number": 159,
            "role": "executor",
            "action": "merge-implementation-pr",
            "change": "prevent-native-closing-bypass",
            "result_kind": "merged",
            "result_content": "MERGE_RESULT",
            "requested_effects": [
                {
                    "kind": "github-mutation",
                    "payload_json": json.dumps(
                        {
                            "issue_number": 159,
                            "operation": "pull-request-merge",
                            "number": 167,
                            "expected_head_sha": HEAD,
                            "merge_method": "merge",
                        }
                    ),
                }
            ],
        }
    )


def _merge_dispatch_preflight() -> DispatchPreflight:
    return DispatchPreflight(
        issues=(
            RepositoryIssueSnapshot(
                issue_number=159,
                change="prevent-native-closing-bypass",
                routing=("executor", "merge-implementation-pr"),  # type: ignore[arg-type]
                created_order=1,
            ),
        ),
        enumeration=EnumerationEvidence(
            observed_count=1,
            source_total_count=1,
            incomplete_results=False,
            exhausted=True,
            observation_provenance=ObservationProvenance.QUALIFIED,
        ),
    )


def test_merge_acceptance_allows_only_fresh_exact_accepted_state() -> None:
    assert merge_acceptance_allows(_accepted())


def test_merge_acceptance_rejects_changed_acceptance_with_unchanged_head() -> None:
    cases = (
        _accepted(reviewer_pass_head_sha=STALE_HEAD),
        _accepted(required_checks_pass=False),
        _accepted(non_closing_linkage=False),
        _accepted(native_closing_preflight_allowed=False),
        _accepted(contradictory_evidence=True),
        _accepted(human_input_fresh=False),
        _accepted(complete=False),
    )
    assert all(not merge_acceptance_allows(case) for case in cases)


def test_merge_acceptance_rejects_closed_or_changed_head() -> None:
    assert not merge_acceptance_allows(_accepted(pr_open=False))
    assert not merge_acceptance_allows(_accepted(current_head_sha="new-head"))


def test_corrected_successor_requires_new_exact_head_review_checks_and_preflight() -> None:
    old_review = _accepted(
        current_head_sha=CORRECTED_HEAD,
        expected_head_sha=CORRECTED_HEAD,
        reviewer_pass_head_sha=HEAD,
    )
    new_review_without_checks = _accepted(
        current_head_sha=CORRECTED_HEAD,
        expected_head_sha=CORRECTED_HEAD,
        reviewer_pass_head_sha=CORRECTED_HEAD,
        required_checks_pass=False,
    )
    new_review_without_preflight = _accepted(
        current_head_sha=CORRECTED_HEAD,
        expected_head_sha=CORRECTED_HEAD,
        reviewer_pass_head_sha=CORRECTED_HEAD,
        native_closing_preflight_allowed=False,
    )
    fully_regated = _accepted(
        current_head_sha=CORRECTED_HEAD,
        expected_head_sha=CORRECTED_HEAD,
        reviewer_pass_head_sha=CORRECTED_HEAD,
    )

    assert not merge_acceptance_allows(old_review)
    assert not merge_acceptance_allows(new_review_without_checks)
    assert not merge_acceptance_allows(new_review_without_preflight)
    assert merge_acceptance_allows(fully_regated)


def test_merge_acceptance_allows_explicit_historical_merged_carrier() -> None:
    accepted = _accepted(
        pr_open=False,
        historical_merged_carrier_allowed=True,
    )
    assert merge_acceptance_allows(accepted)
    assert not merge_acceptance_allows(
        _accepted(
            pr_open=False,
            historical_merged_carrier_allowed=True,
            current_head_sha="new-head",
        )
    )


def test_only_exact_accepted_merge_is_not_invalidated_by_later_check_runs() -> None:
    # Current checks protect a fresh action even if its PR already merged.
    # Observing the exact original accepted merge is not a new merge action.
    fresh = _accepted(
        pr_open=False, historical_merged_carrier_allowed=True, required_checks_pass=False
    )
    assert not merge_acceptance_allows(fresh)
    assert merge_acceptance_allows(replace(fresh, exact_accepted_merge_observed=True))
    assert not merge_acceptance_allows(_accepted(required_checks_pass=False))


def test_merge_action_requires_its_matching_review_action() -> None:
    comments = (
        {
            "id": 1,
            "created_at": "2026-08-27T06:00:00Z",
            "body": (f"Action: Reviewer / review-archive\nResult: PASS\nRevision: {HEAD}"),
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        },
    )

    implementation = merge_acceptance._latest_matching_pass(
        _bound_reviews(comments),
        HEAD,
        issue_number=159,
        change="prevent-native-closing-bypass",
        required_review_action="review-implementation",
    )
    archive = merge_acceptance._latest_matching_pass(
        _bound_reviews(comments),
        HEAD,
        issue_number=159,
        change="prevent-native-closing-bypass",
        required_review_action="review-archive",
    )

    assert implementation[0] is None
    assert archive[0] == HEAD


def test_application_authored_plain_review_pass_is_merge_evidence() -> None:
    comments = (
        {
            "id": 1,
            "created_at": "2026-08-27T06:00:00Z",
            "body": f"Action: review-implementation\nResult: PASS\nRevision: {HEAD}",
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        },
    )

    record = merge_acceptance._latest_matching_pass(
        _bound_reviews(comments),
        HEAD,
        issue_number=159,
        change="prevent-native-closing-bypass",
        required_review_action="review-implementation",
    )

    assert record[0] == HEAD
    assert record[1] == "review-implementation"


def test_review_pass_carries_current_default_branch_revision() -> None:
    default_revision = "a" * 40
    comments = (
        {
            "id": 1,
            "created_at": "2026-08-27T06:00:00Z",
            "body": (
                "Action: Reviewer / review-implementation\n"
                "Result: PASS\n"
                f"Revision: {HEAD}\n"
                f"Default-Branch-Revision: {default_revision}"
            ),
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        },
    )
    record = merge_acceptance._latest_matching_pass(
        _bound_reviews(comments),
        HEAD,
        issue_number=159,
        change="prevent-native-closing-bypass",
        required_review_action="review-implementation",
    )
    assert record[0] == HEAD
    assert record[5] == default_revision


def test_connector_authored_review_pass_is_not_merge_evidence() -> None:
    comments = (
        {
            "id": 1,
            "created_at": "2026-08-27T06:00:00Z",
            "body": (f"Action: Reviewer / review-implementation\nResult: PASS\nRevision: {HEAD}"),
            "user": {"login": "royhsu-work"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        },
    )

    record = merge_acceptance._latest_matching_pass(
        _bound_reviews(comments),
        HEAD,
        issue_number=159,
        change="prevent-native-closing-bypass",
        required_review_action="review-implementation",
    )

    assert record[0] is None
    assert record[4] is False


def test_historical_merged_carrier_requires_current_main_ancestry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current_revision = "a" * 40
    merge_commit = "b" * 40
    repository = "owner/repo"
    payload = {
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merge_commit,
        "merged_at": "2026-08-27T06:00:00Z",
        "head": {
            "ref": "agent/prevent-native-closing-bypass",
            "sha": HEAD,
            "repo": {"full_name": repository},
        },
        "base": {
            "ref": "main",
            "repo": {"full_name": repository},
        },
    }
    reads: list[str] = []

    def fake_github_json(_repository: str, _token: str, path: str) -> object:
        reads.append(path)
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_revision}}
        if path == f"compare/{merge_commit}...main":
            return {"status": "ahead", "behind_by": 0}
        raise AssertionError(f"unexpected GitHub read: {path}")

    monkeypatch.setattr(merge_acceptance, "_github_json", fake_github_json)
    assert merge_acceptance._historical_merged_carrier_allowed(
        payload,
        repository=repository,
        token="",
        expected_head_sha=HEAD,
        current_revision=current_revision,
        expected_branch="agent/prevent-native-closing-bypass",
        reviewer_pass_default_branch_revision=current_revision,
    )
    assert reads == ["", "git/ref/heads/main", f"compare/{merge_commit}...main"]


@pytest.mark.parametrize(
    ("default_files", "expected"),
    [
        ([{"filename": "src/bootstrap.py"}], True),
        ([{"filename": "src/carrier.py"}], False),
        (
            [{"filename": "src/new.py", "previous_filename": "src/carrier.py"}],
            False,
        ),
        (None, False),
    ],
)
def test_historical_carrier_accepts_only_disjoint_ancestor_advance(
    monkeypatch: pytest.MonkeyPatch,
    default_files: list[dict[str, object]] | None,
    expected: bool,
) -> None:
    repository = "owner/repo"
    current_revision = "a" * 40
    reviewer_revision = "c" * 40
    merge_commit = "b" * 40
    merge_parent = "d" * 40
    payload = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merge_commit,
        "merged_at": "2026-08-27T06:00:00Z",
        "head": {
            "ref": "agent/prevent-native-closing-bypass",
            "sha": HEAD,
            "repo": {"full_name": repository},
        },
        "base": {
            "ref": "main",
            "sha": reviewer_revision,
            "repo": {"full_name": repository},
        },
    }
    reads: list[str] = []

    def fake_github_json(_repository: str, _token: str, path: str) -> object:
        reads.append(path)
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_revision}}
        if path == f"compare/{merge_commit}...main":
            return {"status": "ahead", "behind_by": 0}
        if path == f"commits/{merge_commit}":
            return {"parents": [{"sha": merge_parent}]}
        if path == f"compare/{reviewer_revision}...{merge_parent}":
            result: dict[str, object] = {"status": "ahead", "behind_by": 0}
            if default_files is not None:
                result["files"] = default_files
            return result
        if path.startswith(f"pulls/{payload['number']}/files?"):
            return [{"filename": "src/carrier.py"}]
        raise AssertionError(f"unexpected GitHub read: {path}")

    monkeypatch.setattr(merge_acceptance, "_github_json", fake_github_json)
    allowed = merge_acceptance._historical_merged_carrier_allowed(
        payload,
        repository=repository,
        token="",
        expected_head_sha=HEAD,
        current_revision=current_revision,
        expected_branch="agent/prevent-native-closing-bypass",
        reviewer_pass_default_branch_revision=reviewer_revision,
    )

    assert allowed is expected


def test_native_close_recurrence_is_rejected_before_durable_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(issue_number=159, role="executor", action="merge-implementation-pr")
    rejected = _accepted(native_closing_preflight_allowed=False)
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_merge_acceptance_snapshot",
        lambda **_kwargs: rejected,
    )

    def forbidden_durable_apply(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("durable merge application must not run after preflight rejection")

    monkeypatch.setattr(merge_acceptance, "run_effect_application", forbidden_durable_apply)

    _batch, result = merge_acceptance.run_guarded_effect_application(
        _merge_worker_result(),
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
    )

    assert not result.applied
    assert result.reason == "fresh merge acceptance rejected"


def test_guarded_application_passes_only_native_delivery_validator_to_shared_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(issue_number=159, role="executor", action="implement-change")
    raw_worker_result = json.dumps(
        {
            "issue_number": 159,
            "role": "executor",
            "action": "implement-change",
            "change": "checkpoint-change",
            "result_kind": "more-implementation-required",
            "result_content": "Slice 1 verified",
            "requested_effects": [],
        }
    )
    captured: dict[str, object] = {}

    def capture_validator(_batch: object, **kwargs: object) -> merge_acceptance.ApplyResult:
        captured["validator"] = kwargs.get("validate_implementation_delivery")
        assert "validate_implementation_checkpoint" not in kwargs
        return merge_acceptance.ApplyResult(False, "captured")

    monkeypatch.setattr(merge_acceptance, "apply_effect_batch", capture_validator)

    _batch, result = merge_acceptance.run_guarded_effect_application(
        raw_worker_result,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
        current_revision=HEAD,
    )

    assert not result.applied
    assert result.reason == "captured"
    assert callable(captured["validator"])


def test_merge_effect_rechecks_acceptance_on_real_application_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(issue_number=159, role="executor", action="merge-implementation-pr")
    generated_messages = iter(
        (
            "Merge pull request #167\n\nRefs #159",
            "Merge pull request #167\n\nResolve #159",
        )
    )
    comments: tuple[dict[str, object], ...] = (
        {
            "id": 1,
            "created_at": "2026-08-27T06:00:00Z",
            "body": (
                "## REVIEW_RESULT\n"
                "Action: `Reviewer / review-implementation`\n"
                "Result: `PASS`\n"
                f"Revision: `{HEAD}`"
            ),
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        },
    )

    def fake_github_json(repository: str, token: str, api_path: str) -> object:
        del repository, token
        if api_path == "issues/159":
            return {"number": 159, "body": "Change: prevent-native-closing-bypass"}
        if api_path == "pulls/167":
            return {
                "state": "open",
                "head": {"sha": HEAD},
                "body": "Refs #159",
            }
        if api_path == f"commits/{HEAD}/check-runs?per_page=100":
            return {
                "total_count": 2,
                "check_runs": [
                    {"status": "completed", "conclusion": "success"},
                    {"status": "completed", "conclusion": "success"},
                ],
            }
        raise AssertionError(f"unexpected GitHub read: {api_path}")

    def fake_native_closing_result(
        *,
        repository: str,
        token: str,
        coordination_issue: int,
        pr_number: int,
        expected_head_sha: str,
        lifecycle_context: str,
        merge_strategy: MergeStrategy,
        commit_title: str | None = None,
        commit_message: str | None = None,
    ) -> NativeClosingPreflightResult:
        del token
        return evaluate_native_closing_preflight(
            MergePresentationInput(
                repository_full_name=repository,
                coordination_issue=coordination_issue,
                pr_number=pr_number,
                head_sha=expected_head_sha,
                observed_head_sha=expected_head_sha,
                lifecycle_context=lifecycle_context,
                merge_strategy=merge_strategy,
                pr_body="Refs #159",
                commit_messages=("Safe implementation commit",),
                commit_enumeration_complete=True,
                presentation_complete=True,
                generated_message=next(generated_messages),
                commit_title=commit_title,
                commit_message=commit_message,
            )
        )

    monkeypatch.setattr(merge_acceptance, "_github_json", fake_github_json)
    monkeypatch.setattr(
        merge_acceptance,
        "_paged_github_list",
        lambda *_args, **_kwargs: _bound_reviews(comments),
    )
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_native_closing_merge_result",
        fake_native_closing_result,
    )
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_current_github_preflight",
        lambda *_args, **_kwargs: _merge_dispatch_preflight(),
    )
    monkeypatch.setattr(
        merge_acceptance.GitHubEffectAdapter,
        "_source_still_current",
        lambda _self: True,
    )
    monkeypatch.setattr(
        merge_acceptance.GitHubEffectAdapter,
        "_default_branch_still_current",
        lambda _self: True,
    )
    monkeypatch.setattr(
        merge_acceptance.GitHubEffectAdapter,
        "_guard_github_mutation",
        lambda _self, _payload: True,
    )

    applied: list[object] = []

    def forbidden_apply(_self: object, effect: object) -> None:
        applied.append(effect)
        raise AssertionError("merge adapter must not run after mutation-adjacent rejection")

    monkeypatch.setattr(merge_acceptance.GitHubEffectAdapter, "apply", forbidden_apply)
    monkeypatch.setattr(
        merge_acceptance.GitHubEffectAdapter,
        "observe_postcondition",
        lambda _self, _effect: True,
    )

    _batch, result = merge_acceptance.run_guarded_effect_application(
        _merge_worker_result(),
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
        current_revision=HEAD,
    )

    assert not result.applied
    assert result.reason == "effect precondition became stale"
    assert result.recovery_evidence is not None
    assert result.recovery_evidence.rejection == result.rejection
    assert result.recovery_evidence.write_call_entered is False
    assert result.recovery_evidence.operation_stage == "BEFORE-WRITE"
    assert applied == []


@pytest.mark.parametrize(
    "text",
    (
        "Resolve #159",
        "resolves #159.",
        "Resolved: #159",
        "Fix #159",
        "fixes: #159",
        "Fixed #159,",
        "Close #159",
        "closes: #159",
        "Closed #159.",
    ),
)
def test_native_closing_classifier_detects_exact_coordination_issue(text: str) -> None:
    assert has_native_closing_reference(
        text,
        repository_full_name="royhsu-work/investment-strategy",
        coordination_issue=159,
    )


@pytest.mark.parametrize(
    "text",
    (
        "Refs #159",
        "Related to #159",
        "Resolve #158",
        "Fixes #160",
        "The word resolve appears without an issue reference.",
        "`Resolve #159`",
        "```text\nResolve #159\n```",
    ),
)
def test_native_closing_classifier_preserves_non_closing_and_code_boundaries(text: str) -> None:
    assert not has_native_closing_reference(
        text,
        repository_full_name="royhsu-work/investment-strategy",
        coordination_issue=159,
    )


def test_native_closing_classifier_matches_same_repository_qualified_reference() -> None:
    assert has_native_closing_reference(
        "Resolves royhsu-work/investment-strategy#159",
        repository_full_name="royhsu-work/investment-strategy",
        coordination_issue=159,
    )
    assert not has_native_closing_reference(
        "Resolves other/repository#159",
        repository_full_name="royhsu-work/investment-strategy",
        coordination_issue=159,
    )


def test_run_effect_application_forwards_current_revision_to_effect_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(issue_number=159, role="executor", action="merge-implementation-pr")
    captured: dict[str, object] = {}

    class FakeAdapter:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args
            captured.update(kwargs)

        def guard(self, _effect: object) -> bool:
            return True

        def apply(self, _effect: object) -> None:
            return None

        def observe_postcondition(self, _effect: object) -> bool:
            return True

        def validate_implementation_checkpoint(
            self,
            _request: object,
            _completed_task_ids: object,
        ) -> bool:
            return True

    monkeypatch.setattr(merge_acceptance, "GitHubEffectAdapter", FakeAdapter)
    monkeypatch.setattr(
        merge_acceptance,
        "apply_effect_batch",
        lambda *args, **kwargs: merge_acceptance.ApplyResult(True, "applied"),
    )

    _batch, result = merge_acceptance.run_effect_application(
        _merge_worker_result(),
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
        current_revision=HEAD,
    )

    assert result.applied
    assert captured["current_revision"] == HEAD


def test_archive_merge_acceptance_binds_archive_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = WorkerRequest(issue_number=138, role="executor", action="merge-archive-pr")
    change = "simplify-scheduled-agent-control-plane"
    effect = merge_acceptance.StagedEffect(
        kind="github-mutation",
        payload_json=json.dumps(
            {
                "issue_number": 138,
                "operation": "pull-request-merge",
                "number": 200,
                "expected_head_sha": HEAD,
                "merge_method": "merge",
            }
        ),
    )
    captured: dict[str, object] = {}

    def fake_snapshot(**kwargs: object) -> MergeAcceptanceSnapshot:
        captured.update(kwargs)
        return _accepted()

    monkeypatch.setattr(
        merge_acceptance,
        "acquire_merge_acceptance_snapshot",
        fake_snapshot,
    )

    assert merge_acceptance._merge_effect_allows(
        effect,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
        current_revision=CORRECTED_HEAD,
        expected_change=change,
    )
    assert captured["expected_branch"] == f"agent/archive-{change}"


def test_historical_merged_carrier_accepts_current_main_bound_re_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current_revision = "a" * 40
    merge_commit = "b" * 40
    premerge_revision = "c" * 40
    payload = {
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merge_commit,
        "merged_at": "2026-09-06T20:32:36Z",
        "head": {
            "ref": "agent/preserve-openspec-parent-outcome-final",
            "sha": HEAD,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "main",
            "sha": premerge_revision,
            "repo": {"full_name": "owner/repo"},
        },
    }

    def fake_github_json(_repository: str, _token: str, path: str) -> object:
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_revision}}
        if path == f"compare/{merge_commit}...main":
            return {"status": "ahead", "behind_by": 0}
        if path == f"git/commits/{merge_commit}":
            return {"parents": [{"sha": premerge_revision}]}
        raise AssertionError(f"unexpected GitHub read: {path}")

    monkeypatch.setattr(merge_acceptance, "_github_json", fake_github_json)
    assert merge_acceptance._historical_merged_carrier_allowed(
        payload,
        repository="owner/repo",
        token="",
        expected_head_sha=HEAD,
        current_revision=current_revision,
        expected_branch="agent/preserve-openspec-parent-outcome-final",
        reviewer_pass_default_branch_revision=current_revision,
    )


@pytest.mark.parametrize("accepted_intent", [False, True])
def test_guarded_application_binds_checkpoint_to_verified_materialization_revision(
    monkeypatch: pytest.MonkeyPatch, accepted_intent: bool
) -> None:
    """Only Phase-B accepted effects may use a fresh materialized checkpoint SHA."""
    source = WorkerRequest(issue_number=159, role="executor", action="implement-change")
    raw_worker_result = json.dumps(
        {
            "issue_number": 159,
            "role": "executor",
            "action": "implement-change",
            "change": "checkpoint-change",
            "result_kind": "more-implementation-required",
            "result_content": "Slice verified",
            "requested_effects": [],
        }
    )
    revision = "d" * 40
    observed: list[object] = []

    def capture_batch(_batch: object, **kwargs: object) -> merge_acceptance.ApplyResult:
        observed.append(kwargs.get("durable_checkpoint_revision"))
        return merge_acceptance.ApplyResult(False, "captured")

    monkeypatch.setattr(merge_acceptance, "apply_effect_batch", capture_batch)
    _batch, result = merge_acceptance.run_guarded_effect_application(
        raw_worker_result,
        source=source,
        repository="royhsu-work/investment-strategy",
        token=HEAD,
        current_revision=HEAD,
        validated_materialization_revision=revision,
        accepted_intent=accepted_intent,
    )
    assert result.reason == "captured"
    assert observed == ([revision] if accepted_intent else [None])


def _accepted_merge_plan(
    repo: str, branch: str, default: str, tree: str, *, request_id: int = 900
) -> SettledMergeCarrier:
    plan = make_carrier_plan(
        repository=repo,
        issue_number=159,
        change="prevent-native-closing-bypass",
        action="merge-implementation-pr",
        authorization_revision=default,
        operation="pull-request-merge",
        target={"pull_request_number": 167},
        expected={"pull_request": {"head": {"ref": branch}}},
        requested={"expected_head_sha": HEAD, "merge_method": "merge"},
        expected_postcondition={"merged_tree_sha": tree, "merged_parents": [default, HEAD]},
    )
    return SettledMergeCarrier(
        QualifiedCarrierPlan(request_id, 901, 1, 902, "0" * 64, plan), "c" * 40, tree
    )


@pytest.mark.parametrize("case", ["exact", "wrong-tree", "wrong-parent", "missing-object"])
def test_reviewed_merge_readback_demands_the_exact_git_observation(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A known merge effect advances only with the existing reviewed tree."""
    reviewed_default, merged, descendant, tree = "b" * 40, "c" * 40, "d" * 40, "e" * 40
    repo = "owner/repo"
    branch = "agent/prevent-native-closing-bypass"
    pr = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merged,
        "merged_at": "2026-08-27T06:00:00Z",
        "head": {"ref": branch, "sha": HEAD, "repo": {"full_name": repo}},
        "base": {"ref": "main", "sha": reviewed_default, "repo": {"full_name": repo}},
    }

    comments = _bound_reviews(
        (
            {
                "id": 811,
                "created_at": "2026-08-27T05:00:00Z",
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "body": (
                    "Action: Reviewer / review-implementation\nResult: PASS\n"
                    f"Revision: {HEAD}\nDefault-Branch-Revision: {reviewed_default}\n"
                    f"Evidence: Integration-Tree: {tree}"
                ),
            },
        )
    )

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "pulls/167":
            return pr
        if path == "issues/159":
            return {"number": 159, "body": "Change: prevent-native-closing-bypass"}
        # The legacy duplicate filename check has no exact proof. In
        # particular, an older main-vs-PR comparison can have same-path edits.
        if path == f"commits/{merged}":
            return {"parents": [{"sha": reviewed_default}]}
        if path == f"compare/{reviewed_default}...{reviewed_default}":
            return {"status": "identical", "behind_by": 0, "files": []}
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": descendant}}
        if path == f"compare/{merged}...main":
            return {"status": "ahead", "behind_by": 0}
        if path == f"git/commits/{merged}":
            return (
                {}
                if case == "missing-object"
                else {
                    "sha": merged,
                    "parents": [
                        {"sha": reviewed_default if case != "wrong-parent" else "f" * 40},
                        {"sha": HEAD},
                    ],
                    "tree": {"sha": tree if case != "wrong-tree" else "f" * 40},
                }
            )
        raise AssertionError(f"unnecessary or unexpected evidence: {path}")

    monkeypatch.setattr(merge_acceptance, "_github_json", read)
    monkeypatch.setattr(
        merge_acceptance,
        "_paged_github_list",
        lambda *_: comments,
    )
    monkeypatch.setattr(merge_acceptance, "_required_checks_pass", lambda *_: (True, True))
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_native_closing_merge_result",
        lambda **_: SimpleNamespace(allowed=True, disposition="PASS"),
    )
    snapshot = merge_acceptance.acquire_merge_acceptance_snapshot(
        repository=repo,
        token="",
        issue_number=159,
        pr_number=167,
        expected_head_sha=HEAD,
        merge_strategy=MergeStrategy.MERGE,
        required_review_action="review-implementation",
        current_revision=descendant,
        expected_branch=branch,
        settled_accepted_merge=_accepted_merge_plan(repo, branch, reviewed_default, tree),
    )
    assert snapshot.exact_accepted_merge_observed is (case == "exact")


@pytest.mark.parametrize(
    ("accepted_intent", "proof", "fresh_pass", "checks_pass", "expected"),
    [
        (True, "exact", False, False, True),
        (True, "none", False, True, False),
        (True, "wrong-request", False, True, False),
        (True, "wrong-plan", False, True, False),
        (True, "legacy-no-tree", False, True, False),
        (False, "exact", False, True, False),
        (False, "none", False, True, False),
        (False, "none", True, True, True),
        (False, "none", True, False, False),
    ],
)
def test_closed_merge_requires_current_pass_or_exact_accepted_occurrence(
    monkeypatch: pytest.MonkeyPatch,
    accepted_intent: bool,
    proof: str,
    fresh_pass: bool,
    checks_pass: bool,
    expected: bool,
) -> None:
    """A known merge effect advances only with the existing reviewed tree."""
    case = "exact"
    reviewed_default, merged, descendant, tree = "b" * 40, "c" * 40, "d" * 40, "e" * 40
    repo = "owner/repo"
    branch = "agent/prevent-native-closing-bypass"
    pr = {
        "number": 167,
        "body": "Refs #159",
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merged,
        "merged_at": "2026-08-27T06:00:00Z",
        "head": {"ref": branch, "sha": HEAD, "repo": {"full_name": repo}},
        "base": {"ref": "main", "sha": reviewed_default, "repo": {"full_name": repo}},
    }

    comments = _bound_reviews(
        (
            {
                "id": 811,
                "created_at": "2026-08-27T05:00:00Z",
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "body": (
                    "Action: Reviewer / review-implementation\nResult: PASS\n"
                    f"Revision: {HEAD}\n"
                    f"Default-Branch-Revision: {descendant if fresh_pass else reviewed_default}"
                    + ("" if fresh_pass else f"\nEvidence: Integration-Tree: {tree}")
                ),
            },
        )
    )

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "pulls/167":
            return pr
        if path == "issues/159":
            return {"number": 159, "body": "Change: prevent-native-closing-bypass"}
        # The legacy duplicate filename check has no exact proof. In
        # particular, an older main-vs-PR comparison can have same-path edits.
        if path == f"commits/{merged}":
            return {"parents": [{"sha": reviewed_default}]}
        if path == f"compare/{reviewed_default}...{reviewed_default}":
            return {"status": "identical", "behind_by": 0, "files": []}
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": descendant}}
        if path == f"compare/{merged}...main":
            return {"status": "ahead", "behind_by": 0}
        if path == f"git/commits/{merged}":
            return (
                {}
                if case == "missing-object"
                else {
                    "sha": merged,
                    "parents": [
                        {"sha": reviewed_default if case != "wrong-parent" else "f" * 40},
                        {"sha": HEAD},
                    ],
                    "tree": {"sha": tree if case != "wrong-tree" else "f" * 40},
                }
            )
        raise AssertionError(f"unnecessary or unexpected evidence: {path}")

    monkeypatch.setattr(merge_acceptance, "_github_json", read)
    monkeypatch.setattr(
        merge_acceptance,
        "_paged_github_list",
        lambda *_: comments,
    )
    monkeypatch.setattr(merge_acceptance, "_required_checks_pass", lambda *_: (checks_pass, True))
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_native_closing_merge_result",
        lambda **_: SimpleNamespace(allowed=True, disposition="PASS"),
    )
    calls = []

    def run_effect(_raw: str, **kwargs: object) -> tuple[None, ApplyResult]:
        calls.append(kwargs["accepted_intent"])
        return None, merge_acceptance.ApplyResult(True, "reached-effect-layer")

    monkeypatch.setattr(merge_acceptance, "run_effect_application", run_effect)
    binding = (
        None
        if proof == "none"
        else _accepted_merge_plan(
            repo,
            branch,
            reviewed_default,
            "f" * 40 if proof == "wrong-plan" else tree,
            request_id=899 if proof == "wrong-request" else 900,
        )
    )
    if proof == "legacy-no-tree" and binding is not None:
        binding = replace(
            binding,
            qualified=replace(
                binding.qualified, plan=replace(binding.qualified.plan, expected_postcondition={})
            ),
        )
    _batch, result = merge_acceptance.run_guarded_effect_application(
        _merge_worker_result(),
        source=WorkerRequest(159, "executor", "merge-implementation-pr"),
        repository=repo,
        token="",
        current_revision=descendant,
        accepted_intent=accepted_intent,
        request_comment_id=900,
        settled_accepted_merge=binding,
    )
    assert calls == ([accepted_intent] if expected else []), result
    assert result.applied is expected


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize(
    "binding",
    ["none", "settled-receipt", "wrong-parent", "changed-merge-object", "current-review"],
)
def test_ordinary_closed_merge_compatibility_requires_bound_occurrence(
    monkeypatch: pytest.MonkeyPatch, archive: bool, binding: str
) -> None:
    repo, change = "owner/repo", "prevent-native-closing-bypass"
    phase = "archive" if archive else "implementation"
    action = f"merge-{phase}-pr"
    review = f"review-{phase}"
    branch = f"agent/archive-{change}" if archive else f"agent/{change}"
    before, merged, tree = "b" * 40, "c" * 40, "d" * 40
    reviewed = merged if binding == "current-review" else before
    pr = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "draft": False,
        "merge_commit_sha": merged,
        "merged_at": "2026-08-27T06:00:00Z",
        "body": "Refs #159",
        "head": {"ref": branch, "sha": HEAD, "repo": {"full_name": repo}},
        "base": {"ref": "main", "sha": before, "repo": {"full_name": repo}},
    }
    comments = _bound_reviews(
        (
            {
                "id": 811,
                "created_at": "2026-08-27T05:00:00Z",
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "body": f"Action: Reviewer / {review}\nResult: PASS\n"
                f"Revision: {HEAD}\nDefault-Branch-Revision: {reviewed}",
            },
        )
    )
    values = {
        "pulls/167": pr,
        "issues/159": {"number": 159, "body": f"Change: {change}"},
        "": {"default_branch": "main"},
        "git/ref/heads/main": {"object": {"sha": merged}},
        f"compare/{merged}...main": {"status": "identical", "behind_by": 0},
        f"git/commits/{merged}": {
            "sha": merged,
            "parents": [{"sha": "f" * 40 if binding == "wrong-parent" else before}, {"sha": HEAD}],
            "tree": {"sha": tree},
        },
    }
    monkeypatch.setattr(merge_acceptance, "_github_json", lambda _r, _t, path: values[path])
    monkeypatch.setattr(merge_acceptance, "_paged_github_list", lambda *_: comments)
    monkeypatch.setattr(
        merge_acceptance, "_required_checks_pass", lambda *_: (binding == "current-review", True)
    )
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_native_closing_merge_result",
        lambda **_: SimpleNamespace(allowed=True, disposition="PASS"),
    )
    legitimate_receipt = binding in {"settled-receipt", "wrong-parent", "changed-merge-object"}
    qualified = None
    if legitimate_receipt:
        plan = make_carrier_plan(
            repository=repo,
            issue_number=159,
            change=change,
            action=action,
            authorization_revision=before,
            operation="pull-request-merge",
            target={"pull_request_number": 167},
            expected={"pull_request": {"head": {"ref": branch}}},
            requested={"expected_head_sha": HEAD, "merge_method": "merge"},
            expected_postcondition={"pr": 167, "state": "closed", "merged": True, "head_sha": HEAD},
        )
        qualified = SettledMergeCarrier(
            QualifiedCarrierPlan(900, 901, 1, 902, "0" * 64, plan),
            "f" * 40 if binding == "changed-merge-object" else merged,
            tree,
        )
    raw = json.loads(_merge_worker_result())
    raw["action"] = action
    payload = json.loads(raw["requested_effects"][0]["payload_json"])
    payload["readback_only"] = True
    raw["requested_effects"][0]["payload_json"] = json.dumps(payload)
    reached = []

    def run_effect(_raw: str, **kwargs: object) -> tuple[None, ApplyResult]:
        reached.append(kwargs["accepted_intent"])
        return None, merge_acceptance.ApplyResult(True, "reached-effect-layer")

    monkeypatch.setattr(merge_acceptance, "run_effect_application", run_effect)
    _batch, result = merge_acceptance.run_guarded_effect_application(
        json.dumps(raw),
        source=WorkerRequest(159, "executor", action),
        repository=repo,
        token="",
        current_revision=merged,
        request_comment_id=900,
        accepted_intent=qualified is not None,
        settled_accepted_merge=qualified,
    )
    expected = binding in {"settled-receipt", "current-review"}
    assert result.applied is expected
    assert reached == ([qualified is not None] if expected else [])


def test_independent_fresh_semantic_merge_cannot_create_a_formal_result_from_old_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from investment_strategy import scheduled_agent_application_bridge as app
    from investment_strategy import scheduled_agent_effects as effects

    old, merge, current, tree = "b" * 40, "c" * 40, "d" * 40, "e" * 40
    repo = "owner/repo"
    change = "prevent-native-closing-bypass"
    branch = "agent/" + change
    source = WorkerRequest(159, "executor", "merge-implementation-pr")
    pr = {
        "number": 167,
        "state": "closed",
        "merged": True,
        "draft": False,
        "merge_commit_sha": merge,
        "merged_at": "2026-08-27T06:00:00Z",
        "body": "Refs #159",
        "head": {"ref": branch, "sha": HEAD, "repo": {"full_name": repo}},
        "base": {"ref": "main", "sha": old, "repo": {"full_name": repo}},
    }
    issue = {
        "number": 159,
        "state": "open",
        "title": "Prevent native closing bypass",
        "created_at": "2026-08-27T00:00:00Z",
        "closed_at": None,
        "body": "Change: " + change,
        "labels": [
            {"name": "human:approved"},
            {"name": "action:merge-implementation-pr"},
        ],
    }
    old_pass = _bound_reviews(
        (
            {
                "id": 811,
                "created_at": "2026-08-27T05:00:00Z",
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "body": "Action: Reviewer / review-implementation\nResult: PASS\n"
                f"Revision: {HEAD}\nDefault-Branch-Revision: {old}\n"
                f"Evidence: Integration-Tree: {tree}",
            },
        )
    )
    reads = []

    def read(_repo: str, _token: str, path: str, **kwargs: object) -> object:
        reads.append(path)
        assert kwargs.get("method", "GET") == "GET"
        if path == "":
            return {"default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current}}
        if path == "git/ref/heads/" + branch:
            return None
        if path == "issues/159":
            return issue
        if path.startswith("issues/159/comments"):
            return list(old_pass)
        if path == "pulls/167":
            return pr
        if path.startswith("pulls?state=closed&"):
            return [] if "continuation" in path else [pr]
        if path.startswith("pulls?state=all&"):
            return [pr]
        if path.startswith("pulls/167/files"):
            return [{"filename": "openspec/changes/" + change + "/tasks.md"}]
        if path == f"compare/{old}...{current}":
            return {"status": "ahead", "behind_by": 0, "base_commit": {"sha": old}}
        if path == f"compare/{merge}...{current}":
            return {"status": "ahead", "behind_by": 0, "base_commit": {"sha": merge}}
        if path == f"git/commits/{merge}":
            return {"sha": merge, "tree": {"sha": tree}, "parents": [{"sha": old}, {"sha": HEAD}]}
        raise AssertionError(path)

    monkeypatch.setattr(app, "_github_json", read)
    raw = json.loads(_merge_worker_result())
    raw["requested_effects"] = []
    origin = app.canonicalize_raw_worker_result(
        body="WORKER_RESULT\n" + json.dumps(raw),
        source=source,
        authorized_change=change,
        repository=repo,
        current_revision=current,
    )
    writes = []
    projected = app._fresh_application_worker_result(
        origin.raw_worker_result,
        source=source,
        change=change,
        repository=repo,
        token="",
        current_revision=current,
        default_branch="main",
        request_comment_id=900,
    )

    def effect_layer(projected: str, **kwargs: object) -> tuple[EffectBatch, ApplyResult]:
        assert not kwargs["accepted_intent"]
        applied = effects.parse_effect_batch(projected, source, authorized_change=change)
        for effect in applied.effects:
            payload = json.loads(effect.payload_json)
            if effect.kind == "issue-comment" and "Result: MERGED" in payload["body"]:
                writes.append((effect.kind, payload["body"]))
        return applied, merge_acceptance.ApplyResult(True, "reached-effect-layer")

    monkeypatch.setattr(merge_acceptance, "run_effect_application", effect_layer)
    monkeypatch.setattr(merge_acceptance, "_github_json", read)
    monkeypatch.setattr(merge_acceptance, "_paged_github_list", lambda *_a: old_pass)
    monkeypatch.setattr(merge_acceptance, "_required_checks_pass", lambda *_a: (True, True))
    monkeypatch.setattr(
        merge_acceptance,
        "acquire_native_closing_merge_result",
        lambda **_: SimpleNamespace(allowed=True, disposition="PASS"),
    )
    merge_acceptance.run_guarded_effect_application(
        projected,
        source=source,
        repository=repo,
        token="",
        current_revision=current,
        accepted_intent=False,
        authorized_change=change,
    )
    assert not writes, writes
