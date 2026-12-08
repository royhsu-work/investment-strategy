"""A current semantic PASS cannot outlive the native projection it reviews."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

import investment_strategy.scheduled_agent_application_bridge as application
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from investment_strategy.scheduled_agent_validation_resource import (
    OpenSpecReviewProjection,
    OpenSpecReviewTarget,
)

REPO = "proof-owner/proof-repository"
CHANGE = "prove-current-review"
HEAD = "a" * 40
DEFAULT = "b" * 40
TREE = "c" * 40


@pytest.mark.parametrize(
    "mode",
    [
        "current",
        "moved",
        "wrong-tree",
        "no-tree",
        "disjoint",
        "lost-evidence",
        "no-default",
        "wrong-default",
        "wrong-head",
        "no-longer-diverged",
        "findings-wrong-default",
        "findings-conflict",
    ],
)
def test_current_semantic_pass_rechecks_diverged_target_before_formal_persistence(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    source = WorkerRequest(529, "reviewer", "review-openspec")
    observed = ImplementationCarrierQualification(
        "QUALIFIED" if mode in {"disjoint", "no-longer-diverged"} else "RECONCILIATION_REQUIRED",
        {
            "disjoint": "carrier-qualified-after-disjoint-mergeable-default-advance",
            "no-longer-diverged": "carrier-qualified",
            "findings-conflict": "carrier-confirmed-git-merge-conflict",
        }.get(mode, "initial-carrier-requires-default-reconciliation"),
        REPO,
        source.issue_number,
        CHANGE,
        source.action,
        530,
        f"agent/{CHANGE}",
        HEAD,
        "main",
        DEFAULT,
    )
    monkeypatch.setattr(application, "_paged_github_list", lambda *_: [{"number": 530}])
    monkeypatch.setattr(application, "qualify_change_carrier", lambda **_: observed)
    checks: list[tuple[str | None, str | None]] = []

    def project(*_args: object, **_kwargs: object) -> OpenSpecReviewProjection:
        checks.append((observed.head_sha, observed.default_revision))
        if mode == "moved":
            raise RuntimeError("review projection changed")
        return OpenSpecReviewProjection(
            REPO, 530, CHANGE, f"agent/{CHANGE}", HEAD, "main", DEFAULT, "e" * 40, TREE
        )

    # Actual native Git overlap/ref proof is covered at the validation-resource
    # interface. This control verifies whether Application consumes that proof.
    monkeypatch.setattr(
        application, "_prove_clean_diverged_openspec_target", project, raising=False
    )
    declared_tree = (
        TREE
        if mode
        in {
            "current",
            "moved",
            "no-default",
            "wrong-default",
            "wrong-head",
            "findings-wrong-default",
        }
        else "f" * 40
    )
    content = "Independently verified the current integration and Archive content."
    if mode != "no-default":
        declared_default = (
            "d" * 40 if mode in {"wrong-default", "findings-wrong-default"} else DEFAULT
        )
        content += f" Default-Branch-Revision: {declared_default}"
    if mode not in {"no-tree", "findings-conflict"}:
        if mode == "lost-evidence":
            content = f"Evidence: {content}\nIntegration-Tree: {TREE}"
        else:
            content += f" Integration-Tree: {declared_tree}"
    reviewed_head = "d" * 40 if mode == "wrong-head" else HEAD
    raw = json.dumps(
        {
            "result_kind": "findings" if mode.startswith("findings-") else "pass",
            "evidence_ref": f"https://github.com/{REPO}/commit/{reviewed_head}",
            "result_content": content,
            "requested_effects": [],
        }
    )

    def derive_revision() -> str:
        return application._machine_result_revision(
            raw,
            source,
            change=CHANGE,
            repository=REPO,
            token=REPO,
            current_revision=DEFAULT,
            default_branch="main",
        )

    if mode == "current":
        assert derive_revision() == HEAD
    elif mode == "findings-conflict":
        assert derive_revision() == HEAD
        assert not checks
        return
    elif mode == "no-longer-diverged":
        with pytest.raises(RuntimeError, match="review projection no longer matches the carrier"):
            derive_revision()
        assert not checks
        return
    elif mode in {"no-default", "wrong-default", "wrong-head", "findings-wrong-default"}:
        with pytest.raises(
            RuntimeError,
            match="review evidence does not identify the exact current head and default",
        ):
            derive_revision()
        assert not checks
        return
    else:
        expected = (
            "review projection changed"
            if mode == "moved"
            else "review evidence does not identify the exact integration tree"
        )
        with pytest.raises(RuntimeError, match=expected):
            derive_revision()
    assert checks == [(HEAD, DEFAULT)]


@pytest.mark.parametrize("mode", ["same", "mismatch", "edited", "edited-stripped", "malformed"])
def test_current_projection_is_consumed_by_the_normalized_marker(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_application_materialization import (
        NativeMarkerNormalization,
    )
    from investment_strategy.scheduled_agent_formal_qualification import (
        CurrentFrontier,
        ObservationProvenance,
        QualificationDecision,
    )
    from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent

    source = WorkerRequest(529, "executor", "implement-change")
    review = FormalLifecycleEvent(
        comment_id=17,
        issue_number=529,
        change=CHANGE,
        role="reviewer",
        action="review-openspec",
        result_kind="pass",
        revision=HEAD,
        default_branch_revision=DEFAULT,
        application_correlation=f"application:14:529:{CHANGE}:reviewer:review-openspec:pass:{DEFAULT}",
        successor=("executor", "implement-change"),
        terminal=False,
        valid=True,
    )
    frontier = CurrentFrontier(
        529,
        CHANGE,
        ("executor", "implement-change"),
        review,
        QualificationDecision(ObservationProvenance.QUALIFIED, "fixture review", review),
    )
    tree = "f" * 40 if mode == "mismatch" else TREE
    stamp = "2026-12-07T05:00:00Z"
    claim = {
        "malformed": "Integration-Tree: invalid",
        "edited-stripped": "Edited receipt without a tree",
    }.get(mode, f"Integration-Tree: {tree}")

    def read(*_args: object, **_kwargs: object) -> object:
        pytest.fail("an exact current projection must not read the old review or old canon")

    monkeypatch.setattr(dispatch, "_content_text_at", read)
    result = dispatch._normalized_marker_review_context(
        REPO,
        REPO,
        source=source,
        frontier=frontier,
        review=review,
        scope=("1.1",),
        normalization=NativeMarkerNormalization(HEAD, DEFAULT, TREE, {}, {}),
        default_branch="main",
        comments=(
            {
                "id": 17,
                "body": f"REVIEW_RESULT\nEvidence: {claim}",
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "created_at": stamp,
                "updated_at": "2026-12-07T05:01:00Z" if mode.startswith("edited") else stamp,
            },
        ),
        read=read,
        fresh_marker_correction=True,
    )
    assert result is (mode == "same")


@pytest.mark.parametrize("prior_delivery", [False, True])
def test_new_review_only_reconstructs_history_when_deliveries_can_be_carried(
    monkeypatch: pytest.MonkeyPatch,
    prior_delivery: bool,
) -> None:
    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent

    def event(
        event_id: int, role: str, action: str, result: str, revision: str
    ) -> FormalLifecycleEvent:
        return FormalLifecycleEvent(
            comment_id=event_id,
            issue_number=529,
            change=CHANGE,
            role=role,
            action=action,
            result_kind=result,
            revision=revision,
            default_branch_revision=DEFAULT,
            application_correlation=None,
            successor=None,
            terminal=False,
            valid=True,
        )

    old_review = event(1, "reviewer", "review-openspec", "pass", "d" * 40)
    new_review = event(4, "reviewer", "review-openspec", "pass", HEAD)
    events: tuple[FormalLifecycleEvent, ...] = (
        old_review,
        event(2, "executor", "implement-change", "spec-blocker", HEAD),
        event(3, "lead", "resolve-question", "ready-for-openspec-review", HEAD),
        new_review,
    )

    if prior_delivery:
        previous = event(5, "executor", "implement-change", "more-implementation-required", HEAD)
        events = (events[0], previous, *events[1:])
    observations = []

    def review_renewal(*_args: object, **kwargs: object) -> str:
        observations.append((kwargs["original"], kwargs["renewed"]))
        return "PRESERVED"

    monkeypatch.setattr(dispatch, "_review_renewal_scope", review_renewal)
    assert dispatch._scope_review_origin(
        REPO, REPO, change=CHANGE, events=events, latest_review_index=len(events) - 1
    ) == (old_review if prior_delivery else new_review)
    assert observations == ([(old_review, new_review)] if prior_delivery else [])


@pytest.mark.parametrize("governed_same", [True, False])
def test_prior_projected_review_compares_governed_inputs_not_unrelated_default_movement(
    monkeypatch: pytest.MonkeyPatch, governed_same: bool
) -> None:
    from types import SimpleNamespace

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_application_materialization import (
        NativeMarkerNormalization,
    )
    from investment_strategy.scheduled_agent_formal_qualification import (
        CurrentFrontier,
        ObservationProvenance,
        QualificationDecision,
    )
    from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent

    previous_default = "d" * 40
    current_tree = "e" * 40
    governed = f"openspec/changes/{CHANGE}/tasks.md"
    old_entries = {governed: ("100644", "blob", "1" * 40)}
    new_entries = {
        governed: ("100644", "blob", ("1" if governed_same else "2") * 40),
        "README.md": ("100644", "blob", "3" * 40),
    }
    source = WorkerRequest(529, "executor", "implement-change")
    review = FormalLifecycleEvent(
        comment_id=17,
        issue_number=529,
        change=CHANGE,
        role="reviewer",
        action="review-openspec",
        result_kind="pass",
        revision=HEAD,
        default_branch_revision=previous_default,
        application_correlation=None,
        successor=("executor", "implement-change"),
        terminal=False,
        valid=True,
    )
    frontier = CurrentFrontier(
        529,
        CHANGE,
        ("executor", "implement-change"),
        review,
        QualificationDecision(ObservationProvenance.QUALIFIED, "current attributed review", review),
    )
    timestamp = "2026-12-07T05:00:00Z"
    comments = (
        {
            "id": 17,
            "body": (
                f"REVIEW_RESULT\nEvidence: Default-Branch-Revision: {previous_default} "
                f"Integration-Tree: {TREE}"
            ),
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
            "created_at": timestamp,
            "updated_at": timestamp,
        },
    )

    def project(*_args: object, **kwargs: object) -> tuple[str, SimpleNamespace]:
        assert kwargs["head"] == HEAD and kwargs["default"] == previous_default
        return "9" * 40, SimpleNamespace(tree=TREE, normalized=old_entries)

    def no_history(*_args: object, **_kwargs: object) -> object:
        pytest.fail("an attributed current review must not reconstruct historical review transport")

    monkeypatch.setattr(dispatch, "native_openspec_integration", project, raising=False)
    monkeypatch.setattr(dispatch, "_application_decisions", no_history)
    assert (
        dispatch._normalized_marker_review_context(
            REPO,
            REPO,
            source=source,
            frontier=frontier,
            review=review,
            scope=("1.1",),
            normalization=NativeMarkerNormalization(HEAD, DEFAULT, current_tree, new_entries, {}),
            default_branch="main",
            comments=comments,
            read=no_history,
            fresh_marker_correction=True,
        )
        is governed_same
    )


@pytest.mark.parametrize("scope_changed", [False, True])
@pytest.mark.parametrize("settled_marker_head", [False, True])
def test_ordinary_preparation_consumes_current_applicable_projected_review(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scope_changed: bool,
    settled_marker_head: bool,
) -> None:
    from types import SimpleNamespace

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_formal_qualification import (
        CurrentFrontier,
        ObservationProvenance,
        QualificationDecision,
    )
    from investment_strategy.scheduled_agent_formal_result import FormalLifecycleEvent

    old_default = "d" * 40
    live_head = "f" * 40 if settled_marker_head else HEAD
    checkmark = "x" if settled_marker_head else " "
    governed = f"openspec/changes/{CHANGE}/tasks.md"
    old_entries = {governed: ("100644", "blob", "1" * 40)}
    new_entries = {
        governed: ("100644", "blob", ("2" if scope_changed else "1") * 40),
        "docs/independent.md": ("100644", "blob", "3" * 40),
    }
    source = WorkerRequest(529, "executor", "implement-change")
    observed = {"number": 529, "state": "open", "comments": 1}

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "":
            return {"full_name": REPO, "default_branch": "main"}
        if path == f"compare/{DEFAULT}...{live_head}":
            return {"status": "diverged", "base_commit": {"sha": DEFAULT}}
        assert path == "issues/529", path
        return observed

    review = FormalLifecycleEvent(
        comment_id=17,
        issue_number=529,
        change=CHANGE,
        role="reviewer",
        action="review-openspec",
        result_kind="pass",
        revision=HEAD,
        default_branch_revision=old_default,
        application_correlation=None,
        successor=("executor", "implement-change"),
        terminal=False,
        valid=True,
    )
    frontier = CurrentFrontier(
        529,
        CHANGE,
        ("executor", "implement-change"),
        review,
        QualificationDecision(ObservationProvenance.QUALIFIED, "fixture current frontier", review),
    )
    timestamp = "2026-12-07T05:00:00Z"
    receipt = {
        "id": 17,
        "body": (
            f"REVIEW_RESULT\nEvidence: Default-Branch-Revision: {old_default} "
            f"Integration-Tree: {TREE}"
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    monkeypatch.setattr(
        dispatch,
        "_paged_list",
        lambda _r, _t, route, **_kw: (receipt,) if route.endswith("/comments") else (),
    )
    monkeypatch.setattr(dispatch, "_derive_frontier", lambda **_: (frontier, True))
    monkeypatch.setattr(dispatch, "_claimed_open_carriers", lambda *a, **k: ({"number": 530},))
    monkeypatch.setattr(
        dispatch,
        "qualify_implementation_carrier",
        lambda **_: ImplementationCarrierQualification(
            "RECONCILIATION_REQUIRED",
            "initial-carrier-requires-default-reconciliation",
            REPO,
            529,
            CHANGE,
            source.action,
            530,
            f"agent/{CHANGE}",
            live_head,
            "main",
            DEFAULT,
        ),
    )
    monkeypatch.setattr(
        dispatch,
        "_content_text_at",
        lambda *a, path, **k: (
            f"## 1. Runtime\n\n- [{checkmark}] 1.1 Preserve authorized behavior\n"
            if path == governed
            else (
                "# Workflow\n\n## Purpose\n\nRuntime.\n\n## Requirements\n\n"
                "### Requirement: Current\n\nPreserve scope.\n"
            )
        ),
    )
    monkeypatch.setattr(
        dispatch,
        "_ordinary_implementation_scope",
        lambda *a, semantic_context, **k: (
            (review, 0) if semantic_context(review, ("1.1",)) else None
        ),
    )
    monkeypatch.setattr(dispatch, "_reviewed_correction_marker", lambda *a, **k: None)
    monkeypatch.setattr(dispatch, "_marker_governed_path_scope", lambda *a, **k: None)
    monkeypatch.setattr(dispatch, "openspec_review_revision_applies", lambda *a, **k: True)
    monkeypatch.setattr(
        dispatch,
        "observe_fresh_marker_ordinary_quality",
        lambda *a, **k: SimpleNamespace(
            outcome="PASS",
            attempts=(
                SimpleNamespace(
                    outcome="PASS", checkout_revision=HEAD, source_comment_id=None, job_id=37
                ),
            ),
        ),
    )

    def project(*_args: object, **kwargs: object) -> tuple[str, SimpleNamespace]:
        assert kwargs["head"] in {HEAD, live_head} and kwargs["default"] in {old_default, DEFAULT}
        old = kwargs["default"] == old_default
        return "9" * 40, SimpleNamespace(
            tree=TREE if old else "e" * 40,
            normalized=old_entries if old else new_entries,
            generated={},
        )

    monkeypatch.setattr(dispatch, "native_openspec_integration", project)
    if settled_marker_head:
        monkeypatch.setattr(dispatch, "_ancestor_comparison_paths", lambda *a, **k: set())
        monkeypatch.setattr(dispatch, "_content_sha_at", lambda *a, **k: None)
        monkeypatch.setattr(dispatch, "_executor_formal_slot_clear", lambda *a, **k: True)
        monkeypatch.setattr(dispatch, "openspec_review_projection_is_current", lambda *a, **k: True)
        if scope_changed:
            _assert_dispatch_authorizes_exact_no_file_owner(monkeypatch, tmp_path, read=read)
            _assert_application_accepts_exact_no_file_handoff(
                monkeypatch, tmp_path, read=read, live_head=live_head
            )
        targets: list[OpenSpecReviewTarget] = []
        assert (
            dispatch.qualify_fresh_marker_preparation(
                REPO,
                REPO,
                source=source,
                change=CHANGE,
                current_revision=DEFAULT,
                read=read,
                review_gap_only=True,
                observe_review_gap=targets.append,
            )
            is scope_changed
        )
        assert len(targets) == int(scope_changed)
        if targets:
            assert (targets[0].head_sha, targets[0].default_revision) == (live_head, DEFAULT)
        return
    assert dispatch.qualify_fresh_marker_preparation(
        REPO, REPO, source=source, change=CHANGE, current_revision=DEFAULT, read=read
    ) is (not scope_changed)


def _assert_dispatch_authorizes_exact_no_file_owner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, read: Any
) -> None:
    from datetime import date

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_checkin import checkin_title
    from investment_strategy.scheduled_agent_runtime import (
        GitHubIssueObservation,
        acquire_dispatch_preflight,
    )
    from investment_strategy.workflow_dispatch import ObservationProvenance

    event_path, result_path = tmp_path / "dispatch-event.json", tmp_path / "dispatch-result.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "created",
                "issue": {
                    "number": 500,
                    "title": checkin_title(date(2026, 12, 6)),
                    "labels": [{"name": "runtime:checkin"}],
                },
                "comment": {
                    "id": 22,
                    "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-06T03:45:00Z",
                },
            }
        )
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bridge",
            "--event-path",
            str(event_path),
            "--revision",
            DEFAULT,
            "--github-output",
            str(tmp_path / "dispatch-output"),
            "--result-payload",
            str(result_path),
        ],
    )
    for key, value in {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_TOKEN": "local",
        "GITHUB_EVENT_NAME": "issue_comment",
        "GITHUB_WORKFLOW_SHA": DEFAULT,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(dispatch, "_github_json", read)
    monkeypatch.setattr(
        dispatch,
        "acquire_current_github_preflight",
        lambda *_: acquire_dispatch_preflight(
            observations=(
                GitHubIssueObservation(
                    issue_number=529,
                    change=CHANGE,
                    routing=("executor", "implement-change"),
                    state="open",
                    created_order=1,
                    authoritative=True,
                    current_state_provenance=ObservationProvenance.QUALIFIED,
                ),
            ),
            source_total_count=1,
            incomplete_results=False,
            exhausted=True,
        ),
    )

    def no_historical_replay(*_: object, **__: object) -> None:
        pytest.fail("exact current no-file authorization must not need old transport history")

    monkeypatch.setattr(dispatch, "qualify_application_completion", no_historical_replay)
    assert dispatch.main() == 0
    wire = json.loads(result_path.read_text())
    assert wire["disposition"] == "AUTHORIZE"
    assert wire["issue_number"] == 529 and wire["action"] == "implement-change"
    assert wire["default_branch_revision"] == DEFAULT


def _assert_application_accepts_exact_no_file_handoff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, read: Any, live_head: str
) -> None:
    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_effects import EffectBatch, StagedEffect
    from tests.test_scheduled_agent_application_bridge import (
        _effect_request,
        _event,
        _preflight,
        _worker_result,
    )

    source = WorkerRequest(529, "executor", "implement-change")
    worker = _worker_result(action=source.action, role=source.role, result_kind="spec-blocker")
    worker.update(
        issue_number=source.issue_number,
        change=CHANGE,
        evidence_ref=f"https://github.com/{REPO}/commit/{live_head}",
        result_content=f"Need current review. Default-Branch-Revision: {DEFAULT}",
        requested_effects=[],
    )
    worker_json = json.dumps(worker)
    event_file = tmp_path / "app-event.json"
    event_file.write_text(json.dumps(_event(_effect_request(worker, revision=DEFAULT))))
    monkeypatch.setattr(
        sys,
        "argv",
        ["app", "--event-path", str(event_file), "--default-branch", "main", "--revision", DEFAULT],
    )
    for key, value in {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_TOKEN": "local",
        "GITHUB_EVENT_NAME": "issue_comment",
        "GITHUB_WORKFLOW_SHA": DEFAULT,
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        application,
        "acquire_current_github_preflight",
        lambda *_: _preflight(action=source.action, issue_number=529, change=CHANGE),
    )
    monkeypatch.setattr(
        application,
        "plan_application",
        lambda **_: application.ApplicationPlan(
            should_apply=True,
            source=source,
            raw_worker_result=worker_json,
            request_comment_id=102,
            change=CHANGE,
        ),
    )
    monkeypatch.setattr(application, "_fresh_event_observation", lambda *a, **k: None)
    monkeypatch.setattr(application, "_machine_result_revision", lambda *a, **k: DEFAULT)
    monkeypatch.setattr(application, "_github_json", read)
    monkeypatch.setattr(
        dispatch,
        "qualify_development_dispatch_source",
        lambda *a, **k: dispatch.DevelopmentDispatchSource(
            101, 201, 1, 202, 203, "sha256:" + "f" * 64, DEFAULT
        ),
    )
    observations = []

    def observe_target(value: OpenSpecReviewTarget, **_: object) -> bool:
        observations.append((value.pr_number, value.head_sha, value.default_revision))
        return True

    monkeypatch.setattr(application, "openspec_review_projection_is_current", observe_target)

    def simulate_guarded_effects(
        raw: str, **kwargs: Any
    ) -> tuple[EffectBatch, application.ApplyResult]:
        effects = json.loads(raw)["requested_effects"]
        assert [effect["kind"] for effect in effects] == ["issue-comment"]
        assert "SPEC_BLOCKER" in effects[0]["payload_json"]
        guard = kwargs["pre_apply_guard"]
        assert guard(StagedEffect("issue-comment", "{}"))
        assert guard(StagedEffect("routing-transition", "{}", True))
        return EffectBatch(source, ()), application.ApplyResult(False, "offline-no-write")

    monkeypatch.setattr(application, "run_guarded_effect_application", simulate_guarded_effects)
    assert application.main() == 1  # End at the isolated last-owner test seam.
    assert observations == [(530, live_head, DEFAULT)]


def test_historical_review_cannot_borrow_the_exact_current_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy.scheduled_agent_application_materialization import (
        NativeMarkerNormalization,
    )

    prior_head, prior_default, live_tree = "d" * 40, "e" * 40, "f" * 40
    visits = []

    def historical(*_: object, head: str, default: str) -> tuple[str, SimpleNamespace]:
        visits.append((head, default))
        return "1" * 40, SimpleNamespace(tree=TREE, normalized={})

    monkeypatch.setattr(dispatch, "native_openspec_integration", historical)
    assert not dispatch._same_projected_review_scope(
        REPO,
        "local",
        change=CHANGE,
        head=HEAD,
        reviewed_head=prior_head,
        reviewed_default=prior_default,
        reviewed_tree=live_tree,
        current=NativeMarkerNormalization(HEAD, DEFAULT, live_tree, {}, {}),
    )
    assert visits == [(prior_head, prior_default)]


@pytest.mark.parametrize(
    "mode", ["governed-drift", "applicable", "moved", "conflict", "current-tree-incomplete"]
)
def test_projected_review_preparation_uses_exact_live_tree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    import subprocess
    from collections.abc import Mapping

    from investment_strategy import issue_comment_bridge as dispatch
    from investment_strategy import scheduled_agent_application_materialization as materialization
    from investment_strategy import scheduled_agent_validation_resource as resource
    from investment_strategy.scheduled_agent_formal_qualification import (
        CurrentFrontier,
        ObservationProvenance,
        QualificationDecision,
    )
    from tests.test_scheduled_agent_application_materialization import _ProofGitRepository

    git = _ProofGitRepository(tmp_path / "review-git")
    source = WorkerRequest(322, "executor", "implement-change")
    git.source, git.routing = source, source.action
    change = git.issue_change
    task_path = f"openspec/changes/{change}/tasks.md"
    tasks = "## 1. Implementation\n\n- [ ] 1.1 Preserve the caller value\n"
    canonical = (
        "# Scheduled workflow\n\n## Purpose\n\nRuntime.\n\n## Requirements\n\n"
        "### Requirement: Current\n\nPreserve scope.\n"
    )
    common = git.commit(
        {task_path: tasks, dispatch._MARKER_SPEC_PATH: canonical, "src/shared.py": "value = 0\n"},
        "Approved scope",
        (git.base,),
    )
    old_default = git.commit({"docs/old.md": "Old default\n"}, "Old default", (common,))
    reviewed = git.commit({"src/shared.py": "value = 1\n"}, "Reviewed head", (common,))
    reviewed_tree = git.git("merge-tree", "--write-tree", old_default, reviewed)
    updates = {"docs/new.md": "Current default\n"}
    if mode == "conflict":
        updates["src/shared.py"] = "value = 2\n"
    elif mode != "applicable":
        updates[dispatch._MARKER_SPEC_PATH] = canonical.replace(
            "Preserve scope.", "Preserve scope and archive."
        )
    current_default = git.commit(updates, "Current default", (old_default,))
    if mode == "conflict":
        live_head = git.commit({task_path: tasks.replace("[ ]", "[x]")}, "Marker", (reviewed,))
    else:
        current_tree = git.git("merge-tree", "--write-tree", current_default, reviewed)
        normalization = git.git(
            "commit-tree", current_tree, "-p", reviewed, "-p", current_default, stdin="Normalize"
        )
        live_head = git.commit({task_path: tasks.replace("[ ]", "[x]")}, "Marker", (normalization,))
        assert git.git("merge-base", current_default, live_head) == current_default
    git.main = current_default
    git.git("update-ref", "refs/heads/main", current_default)
    git.prs.clear()
    git.install_pr(324, git.branch, live_head)
    git.prs[0].update(draft=False, mergeable=mode != "conflict")
    stamp = "2026-12-07T05:00:00Z"
    receipt = {
        "id": 17,
        "body": (
            f"REVIEW_RESULT\nWorkflow: #322\nChange: {change}\n"
            "Role: reviewer\nAction: review-openspec\nResult: PASS\n"
            f"Revision: {reviewed}\nDefault-Branch-Revision: {old_default}\n"
            f"Application-Correlation: application:16:322:{change}:"
            f"reviewer:review-openspec:pass:{old_default}\n"
            "Repository-derived successor: Executor / implement-change\n"
            f"Evidence: Default-Branch-Revision: {old_default} Integration-Tree: {reviewed_tree}"
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "created_at": stamp,
        "updated_at": stamp,
    }
    event = dispatch.parse_formal_result(receipt, current_revision=current_default)
    assert event is not None and event.valid
    frontier = CurrentFrontier(
        322,
        change,
        ("executor", "implement-change"),
        event,
        QualificationDecision(ObservationProvenance.QUALIFIED, "exact attributed fixture", event),
    )
    targets: list[OpenSpecReviewTarget] = []
    live_tree = git.git("rev-parse", f"{live_head}^{{tree}}")

    def read(repository: str, token: str, endpoint: str, **kw: object) -> object:
        if endpoint == "":
            return {"full_name": git.repository, "default_branch": "main"}
        if endpoint == "issues/322":
            assert isinstance(issue := git.api(repository, token, endpoint, **kw), dict)
            return {**issue, "comments": 1}
        if endpoint.startswith("issues/322/comments"):
            return [receipt]
        if endpoint.startswith("issues/322/timeline"):
            return []
        if mode == "moved" and targets and endpoint == f"git/ref/heads/{git.branch}":
            return {"object": {"sha": reviewed}}
        if mode == "current-tree-incomplete" and endpoint.startswith(f"git/trees/{live_tree}?"):
            return {"sha": live_tree, "truncated": True, "tree": []}
        return git.api(repository, token, endpoint, **kw)

    for module in (dispatch, materialization, resource):
        monkeypatch.setattr(module, "_github_json", read)
    monkeypatch.setattr(dispatch, "_derive_frontier", lambda **_: (frontier, True))

    original_run = resource._run_candidate_command

    def local_fetch(
        command: tuple[str, ...], *, cwd: Path, environment: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str] | None:
        hosted = f"https://github.com/{git.repository}.git"
        return original_run(
            tuple(git.directory.as_uri() if arg == hosted else arg for arg in command),
            cwd=cwd,
            environment=environment,
        )

    monkeypatch.setattr(resource, "_run_candidate_command", local_fetch)
    arguments: dict[str, Any] = {
        "source": source,
        "change": change,
        "current_revision": current_default,
        "read": read,
    }
    assert dispatch.qualify_fresh_marker_preparation(
        git.repository,
        "local",
        review_gap_only=True,
        observe_review_gap=targets.append,
        **arguments,
    ) is (mode == "governed-drift")
    expected = OpenSpecReviewTarget(
        git.repository, 324, change, git.branch, live_head, "main", current_default
    )
    assert targets == ([expected] if mode in {"governed-drift", "moved"} else [])
    if mode == "applicable":
        assert (
            dispatch.qualify_fresh_marker_preparation(git.repository, "local", **arguments) is True
        )
    assert not git.mutations
