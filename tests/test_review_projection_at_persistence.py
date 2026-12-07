"""A current semantic PASS cannot outlive the native projection it reviews."""

import json

import pytest

import investment_strategy.scheduled_agent_application_bridge as application
from investment_strategy.scheduled_agent_application_carrier import (
    ImplementationCarrierQualification,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from investment_strategy.scheduled_agent_validation_resource import OpenSpecReviewProjection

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
def test_ordinary_preparation_consumes_current_applicable_projected_review(
    monkeypatch: pytest.MonkeyPatch, scope_changed: bool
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
    governed = f"openspec/changes/{CHANGE}/tasks.md"
    old_entries = {governed: ("100644", "blob", "1" * 40)}
    new_entries = {
        governed: ("100644", "blob", ("2" if scope_changed else "1") * 40),
        "docs/independent.md": ("100644", "blob", "3" * 40),
    }
    source = WorkerRequest(529, "executor", "implement-change")
    observed = {"number": 529, "state": "open"}

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "":
            return {"full_name": REPO, "default_branch": "main"}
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
            HEAD,
            "main",
            DEFAULT,
        ),
    )
    monkeypatch.setattr(
        dispatch,
        "_content_text_at",
        lambda *a, path, **k: (
            "## 1. Runtime\n\n- [ ] 1.1 Preserve authorized behavior\n"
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
        assert kwargs["head"] == HEAD and kwargs["default"] in {old_default, DEFAULT}
        old = kwargs["default"] == old_default
        return "9" * 40, SimpleNamespace(
            tree=TREE if old else "e" * 40,
            normalized=old_entries if old else new_entries,
            generated={},
        )

    monkeypatch.setattr(dispatch, "native_openspec_integration", project)
    assert dispatch.qualify_fresh_marker_preparation(
        REPO, REPO, source=source, change=CHANGE, current_revision=DEFAULT, read=read
    ) is (not scope_changed)
