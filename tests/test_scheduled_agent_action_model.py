from dataclasses import replace
from pathlib import Path

import pytest

from investment_strategy.scheduled_agent_action_model import (
    ACTION_ROLE,
    Action,
    ActionObservation,
    ActionSource,
    ApplicationDisposition,
    ApplicationRejectionKind,
    AuthoritativeObservations,
    BoundedActionResult,
    EffectObservation,
    InvalidTransition,
    InvalidTypedResult,
    IssueObservation,
    ObservationProvenance,
    ResultKind,
    Role,
    SelectionDisposition,
    ShadowComparison,
    ShadowDivergence,
    TypedResult,
    effect_is_current,
    next_action,
    plan_action_application,
    render_workflow_presentation,
    role_for,
    select_work,
    shadow_compare_selection,
)


def test_action_vocabulary_derives_roles_and_rejects_generic_merge() -> None:
    assert set(ACTION_ROLE) == set(Action)
    assert role_for(Action.REVIEW_OPENSPEC) is Role.REVIEWER
    assert role_for("merge-archive-pr") is Role.EXECUTOR
    with pytest.raises(ValueError):
        role_for("merge-pr")


@pytest.mark.parametrize(
    ("current", "result", "successor"),
    [
        (
            Action.IMPLEMENT_CHANGE,
            ResultKind.SPEC_BLOCKER,
            Action.RESOLVE_QUESTION,
        ),
        (
            Action.FINALIZE_CHANGE,
            ResultKind.SPEC_BLOCKER,
            Action.RESOLVE_QUESTION,
        ),
        (
            Action.RESOLVE_QUESTION,
            ResultKind.LIFECYCLE_READY,
            Action.FINALIZE_CHANGE,
        ),
        (
            Action.REVIEW_OPENSPEC,
            ResultKind.PASS,
            Action.IMPLEMENT_CHANGE,
        ),
        (
            Action.REVIEW_IMPLEMENTATION,
            ResultKind.PASS,
            Action.MERGE_IMPLEMENTATION_PR,
        ),
        (
            Action.REVIEW_ARCHIVE,
            ResultKind.PASS,
            Action.MERGE_ARCHIVE_PR,
        ),
        (
            Action.MERGE_IMPLEMENTATION_PR,
            ResultKind.MERGED,
            Action.FINALIZE_CHANGE,
        ),
        (
            Action.MERGE_ARCHIVE_PR,
            ResultKind.MERGED,
            Action.FINALIZE_ARCHIVE,
        ),
        (Action.FINALIZE_ARCHIVE, ResultKind.LIFECYCLE_COMPLETE, None),
    ],
)
def test_next_action_is_a_single_deterministic_transition(
    current: Action,
    result: ResultKind,
    successor: Action | None,
) -> None:
    assert next_action(current, TypedResult(result)) is successor


def test_invalid_transition_fails_closed() -> None:
    with pytest.raises(InvalidTransition):
        next_action(Action.IMPLEMENT_CHANGE, TypedResult(ResultKind.PASS))


@pytest.mark.parametrize(
    ("current", "result"),
    [
        (Action.FINALIZE_CHANGE, ResultKind.LIFECYCLE_READY),
        (Action.RESOLVE_QUESTION, ResultKind.SPEC_BLOCKER),
    ],
)
def test_unrelated_lifecycle_results_remain_illegal(current: Action, result: ResultKind) -> None:
    with pytest.raises(InvalidTransition):
        next_action(current, TypedResult(result))


def test_typed_result_has_no_successor_or_target_authority() -> None:
    assert set(TypedResult.__dataclass_fields__) == {"kind", "evidence_ref"}
    with pytest.raises(InvalidTypedResult):
        TypedResult("pass")  # type: ignore[arg-type]


def test_select_work_derives_role_from_one_formal_action() -> None:
    decision = select_work(
        AuthoritativeObservations(
            issues=(
                IssueObservation(
                    issue_number=138,
                    state="open",
                    change="simplify-scheduled-agent-control-plane",
                    action=Action.REVIEW_OPENSPEC,
                ),
            )
        )
    )
    assert decision.disposition is SelectionDisposition.AUTHORIZE
    assert decision.issue_number == 138
    assert decision.action is Action.REVIEW_OPENSPEC
    assert decision.role is Role.REVIEWER


def test_formal_resolve_research_keeps_same_change_and_action() -> None:
    revision = "a" * 40
    change = "simplify-scheduled-agent-control-plane"
    action = Action.RESOLVE_QUESTION
    decision = plan_action_application(
        ActionSource(138, change, action, revision),
        BoundedActionResult(138, change, action, TypedResult(ResultKind.RESEARCH_REQUIRED)),
        ActionObservation(138, change, action, revision),
    )
    assert decision.accepted
    assert decision.successor is Action.RESOLVE_QUESTION
    assert decision.successor_role is Role.LEAD


def test_accepted_intent_reconciles_only_its_derived_successor_frontier() -> None:
    revision = "a" * 40
    source = ActionSource(
        138,
        "simplify-scheduled-agent-control-plane",
        Action.FINALIZE_CHANGE,
        revision,
    )
    result = BoundedActionResult(
        138,
        "simplify-scheduled-agent-control-plane",
        Action.FINALIZE_CHANGE,
        TypedResult(ResultKind.ARCHIVE_READY),
    )
    successor_frontier = ActionObservation(
        138,
        "simplify-scheduled-agent-control-plane",
        Action.REVIEW_ARCHIVE,
        revision,
    )
    accepted = plan_action_application(
        source,
        result,
        successor_frontier,
        allow_successor_frontier=True,
    )
    assert accepted.disposition is ApplicationDisposition.ACCEPT
    assert accepted.successor is Action.REVIEW_ARCHIVE

    unrelated_frontier = replace(successor_frontier, action=Action.REVIEW_OPENSPEC)
    rejected = plan_action_application(
        source,
        result,
        unrelated_frontier,
        allow_successor_frontier=True,
    )
    assert rejected.disposition is ApplicationDisposition.REJECT
    assert rejected.rejection is not None
    assert rejected.rejection.classification is ApplicationRejectionKind.CURRENT_ACTION_MISMATCH


def test_select_work_uses_deterministic_preactivation_order() -> None:
    decision = select_work(
        AuthoritativeObservations(
            issues=(
                IssueObservation(12, "open", None, Action.EXPLORE_CHANGE, 2),
                IssueObservation(11, "open", "unset", Action.PROPOSE_CHANGE, 1),
            )
        )
    )
    assert decision.issue_number == 11
    assert decision.action is Action.PROPOSE_CHANGE
    assert decision.role is Role.LEAD


@pytest.mark.parametrize(
    "observations",
    [
        AuthoritativeObservations(issues=(IssueObservation(1, "open", "active", None),)),
        AuthoritativeObservations(
            issues=(IssueObservation(1, "open", None, Action.REVIEW_OPENSPEC),)
        ),
        AuthoritativeObservations(
            issues=(IssueObservation(1, "open", "active", "action:not-real"),)
        ),
        AuthoritativeObservations(
            issues=(IssueObservation(1, "open", "active", Action.IMPLEMENT_CHANGE),),
            complete=False,
        ),
        AuthoritativeObservations(
            issues=(IssueObservation(1, "open", "active", Action.IMPLEMENT_CHANGE),),
            provenance=ObservationProvenance.INDETERMINATE,
        ),
    ],
)
def test_selection_fails_closed_for_ambiguous_or_unqualified_state(
    observations: AuthoritativeObservations,
) -> None:
    decision = select_work(observations)
    assert decision.disposition is SelectionDisposition.FAIL_CLOSED
    assert decision.issue_number is None
    assert decision.action is None
    assert decision.role is None


@pytest.mark.parametrize("pair", [(435, 468), (900, 850)])
@pytest.mark.parametrize(
    ("change", "action"),
    [
        ("unset", Action.EXPLORE_CHANGE),
        ("unset", Action.PROPOSE_CHANGE),
        ("repair-scope", Action.REVIEW_OPENSPEC),
    ],
)
def test_dependency_suspends_formal_work_without_rewriting_it(
    pair: tuple[int, int], change: str, action: Action
) -> None:
    blocked, repair = pair
    observed = AuthoritativeObservations(
        issues=(
            IssueObservation(137, "open", "unset", Action.EXPLORE_CHANGE, 1),
            IssueObservation(blocked, "open", "restore-t1", Action.IMPLEMENT_CHANGE, 2),
            IssueObservation(repair, "open", change, action, 3),
        ),
        dependencies=((blocked, (repair,)),),
    )
    selected = select_work(observed)
    assert selected.disposition is SelectionDisposition.AUTHORIZE
    assert selected.issue_number == repair
    assert selected.action is action
    assert selected.reason == (
        "selected-preactivation-action" if change == "unset" else "selected-formal-action"
    )
    without_policy = select_work(replace(observed, dependencies=()))
    assert without_policy.issue_number == blocked
    assert (
        select_work(replace(observed, human_authorized=False)).reason == "human-authority-missing"
    )
    assert select_work(replace(observed, complete=False)).reason == "observations-unqualified"
    assert (
        select_work(replace(observed, dependencies=((repair, (repair,)),))).reason
        == "dependency-cycle"
    )


@pytest.mark.parametrize("pair", [(435, 468), (900, 850)])
def test_closed_prerequisite_is_not_implicitly_complete(pair: tuple[int, int]) -> None:
    blocked, repair = pair
    observed = AuthoritativeObservations(
        issues=(
            IssueObservation(blocked, "open", "restore-t1", Action.IMPLEMENT_CHANGE),
            IssueObservation(repair, "closed", "repair-scope", None),
        ),
        dependencies=((blocked, (repair,)),),
    )
    waiting = select_work(observed)
    assert waiting.disposition is SelectionDisposition.NO_WORK
    assert waiting.reason == "dependencies-unsatisfied"
    # The acquisition layer removes an edge only after terminal qualification.
    assert select_work(replace(observed, dependencies=())).issue_number == blocked


def test_multiple_runnable_formal_workflows_select_one_in_stable_order() -> None:
    observed = AuthoritativeObservations(
        issues=(
            IssueObservation(300, "open", "newer", Action.REVIEW_OPENSPEC, 2),
            IssueObservation(200, "open", "older", Action.IMPLEMENT_CHANGE, 1),
            IssueObservation(100, "open", "same-age", Action.IMPLEMENT_CHANGE, 1),
        ),
    )
    assert select_work(observed).issue_number == 100
    suspended = replace(observed, dependencies=((100, (None,)), (200, (None,))))
    assert select_work(suspended).issue_number == 300
    reversed_observations = replace(suspended, issues=tuple(reversed(suspended.issues)))
    assert select_work(reversed_observations) == select_work(suspended)


def test_graph_external_and_issue_prerequisites_share_runnable_policy() -> None:
    observed = AuthoritativeObservations(
        issues=(
            IssueObservation(10, "open", "original", Action.IMPLEMENT_CHANGE, 1),
            IssueObservation(20, "open", "repair", Action.IMPLEMENT_CHANGE, 2),
            IssueObservation(30, "open", "unset", Action.EXPLORE_CHANGE, 3),
        ),
        dependencies=((10, (20, None)), (20, (30,))),
    )
    assert select_work(observed).issue_number == 30
    waiting = replace(observed, dependencies=((10, (20, None)), (20, (30,)), (30, (None,))))
    assert select_work(waiting).reason == "dependencies-unsatisfied"
    cyclic = replace(observed, dependencies=((10, (20,)), (20, (30,)), (30, (10,))))
    assert select_work(cyclic).reason == "dependency-cycle"
    invalid = replace(observed, dependencies=None)
    assert select_work(invalid).reason == "dependency-observation-invalid"


def test_select_work_returns_no_work_for_unrouted_issues() -> None:
    decision = select_work(
        AuthoritativeObservations(
            issues=(
                IssueObservation(1, "open", None, None),
                IssueObservation(2, "closed", None, None),
            )
        )
    )
    assert decision.disposition is SelectionDisposition.NO_WORK
    assert decision.reason == "no-routed-work"


def test_effect_identity_guard_rejects_stale_revision_or_action() -> None:
    revision = "a" * 40
    current = EffectObservation(
        issue_number=138,
        observed_issue_number=138,
        expected_change="simplify-scheduled-agent-control-plane",
        observed_change="simplify-scheduled-agent-control-plane",
        expected_action=Action.IMPLEMENT_CHANGE,
        observed_action=Action.IMPLEMENT_CHANGE,
        expected_revision=revision,
        observed_revision=revision,
    )
    assert effect_is_current(current)
    assert not effect_is_current(replace(current, observed_revision="b" * 40))
    assert not effect_is_current(replace(current, observed_action=Action.RESOLVE_QUESTION))


def test_workflow_presentation_is_exactly_model_generated() -> None:
    workflow = Path("agents/workflow.md").read_text(encoding="utf-8")
    start_marker = "<!-- BEGIN GENERATED ACTION MODEL -->"
    end_marker = "<!-- END GENERATED ACTION MODEL -->"
    start = workflow.index(start_marker)
    end = workflow.index(end_marker, start) + len(end_marker)
    observed = workflow[start:end] + "\n"
    assert observed == render_workflow_presentation()


@pytest.mark.parametrize(
    ("observations", "expected_disposition", "expected_reason"),
    [
        (
            AuthoritativeObservations(
                issues=(IssueObservation(1, "open", "active", Action.IMPLEMENT_CHANGE),)
            ),
            SelectionDisposition.AUTHORIZE,
            "selected-formal-action",
        ),
        (
            AuthoritativeObservations(
                issues=(
                    IssueObservation(12, "open", None, Action.EXPLORE_CHANGE, 2),
                    IssueObservation(11, "open", "unset", Action.PROPOSE_CHANGE, 1),
                )
            ),
            SelectionDisposition.AUTHORIZE,
            "selected-preactivation-action",
        ),
        (
            AuthoritativeObservations(
                issues=(
                    IssueObservation(
                        1,
                        "closed",
                        "closed-debt",
                        Action.IMPLEMENT_CHANGE,
                        routing_debt=True,
                    ),
                ),
            ),
            SelectionDisposition.FAIL_CLOSED,
            "closed-routing-debt",
        ),
        (
            AuthoritativeObservations(
                issues=(IssueObservation(1, "open", "stale", Action.IMPLEMENT_CHANGE),),
                complete=False,
            ),
            SelectionDisposition.FAIL_CLOSED,
            "observations-unqualified",
        ),
        (
            AuthoritativeObservations(
                issues=(
                    IssueObservation(1, "open", "replay", Action.IMPLEMENT_CHANGE),
                    IssueObservation(1, "open", "replay", Action.IMPLEMENT_CHANGE),
                )
            ),
            SelectionDisposition.FAIL_CLOSED,
            "issue-identity-invalid",
        ),
        (
            AuthoritativeObservations(
                issues=(
                    IssueObservation(1, "open", "first", Action.IMPLEMENT_CHANGE),
                    IssueObservation(2, "open", "second", Action.REVIEW_OPENSPEC),
                )
            ),
            SelectionDisposition.AUTHORIZE,
            "selected-formal-action",
        ),
    ],
)
def test_shadow_comparison_covers_current_selection_cases(
    observations: AuthoritativeObservations,
    expected_disposition: SelectionDisposition,
    expected_reason: str,
) -> None:
    expected = select_work(observations)
    comparison = shadow_compare_selection(observations, expected)
    assert isinstance(comparison, ShadowComparison)
    assert comparison.matches
    assert comparison.divergences == ()
    assert comparison.expected.disposition is expected_disposition
    assert comparison.expected.reason == expected_reason


def test_shadow_comparison_preserves_exact_divergence_evidence() -> None:
    observations = AuthoritativeObservations(
        issues=(IssueObservation(1, "open", "active", Action.IMPLEMENT_CHANGE),)
    )
    expected = select_work(observations)
    observed = replace(expected, issue_number=999)

    comparison = shadow_compare_selection(observations, observed)

    assert not comparison.matches
    assert comparison.divergences == (ShadowDivergence("issue_number", "1", "999"),)
    assert comparison.expected == expected
    assert comparison.observed == observed


def test_selection_enforces_human_authority_and_finish_first() -> None:
    observations = AuthoritativeObservations(
        issues=(
            IssueObservation(1, "open", "active", Action.IMPLEMENT_CHANGE),
            IssueObservation(2, "open", None, Action.EXPLORE_CHANGE, 1),
        )
    )
    assert select_work(observations).issue_number == 1
    assert select_work(replace(observations, human_authorized=False)).disposition is (
        SelectionDisposition.FAIL_CLOSED
    )


# Connector-carried exact-head replay remains application-authorized.
