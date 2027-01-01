"""Required follow-up recovery through the existing Lead, writer and chooser."""

from collections.abc import Mapping
from dataclasses import replace

import pytest

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from investment_strategy.workflow_dispatch import CurrentEvidence
from tests.test_native_current_work import REV, blocker, issue, native_pr
from tests.test_native_work_writer import NativeRepository

TITLE = "Required separate audit"
DECISION = "Required-Defer: Required separate audit\nAffected-Dependents: #2\nPrerequisites: #4"
APP = {"slug": "chatgpt-codex-connector"}


class FollowUpRepository(NativeRepository):
    """Represent actual all-state native I/O, including lost and delayed effects."""

    def __init__(self) -> None:
        super().__init__()
        self.rows += (issue(3), issue(4))
        self.facts[3] = CurrentEvidence(True, "issue:3", None)
        self.facts[4] = CurrentEvidence(True, "issue:4", None, human_decision_clear=False)
        self.declarations[2] = (blocker(2, 1, "Blocked by: #3"),)
        self.population_available = True
        self.fail_dependency_once = False
        self.delay_create_once = False

    def read_collection(self, path: str, identity: str) -> tuple[Mapping[str, object], ...]:
        if path == "/issues?state=all&":
            if not self.population_available:
                raise ValueError("Incomplete relevant population")
            return self.rows
        return super().read_collection(path, identity)

    def execute(self, operation: str, args: dict[str, object]) -> Mapping[str, object]:
        if self.delay_create_once and operation == "create_issue":
            self.delay_create_once = False
            self.population_available = False
            self.mode = "absent"
        if (
            self.fail_dependency_once
            and operation == "add_comment_to_issue"
            and args["pr_number"] == 2
            and str(args["comment"]).startswith("Blocked by:")
        ):
            self.fail_dependency_once = False
            self.mode = "absent"
        return super().execute(operation, args)

    def tracker(
        self, number: int, body: str, *, closed: bool = False, delivered: bool = False
    ) -> None:
        change = f"audit-{number}" if delivered else "unset"
        row = issue(number, change, closed=closed)
        row.update(
            body=body.replace("Change: unset", f"Change: {change}"),
            title=TITLE,
            performed_via_github_app=APP,
        )
        self.rows += (row,)
        facts = CurrentEvidence(
            True, "issue:1", change if delivered else None, repository_source_qualified=True
        )
        if delivered:
            facts = replace(
                facts,
                merged=True,
                canonical_complete=True,
                cleanup_clear=True,
                formal_terminal=True,
                pr_number=number + 20,
                head="b" * 40,
                base=REV,
                ref=f"agent/{change}",
                native_pr={
                    **native_pr(number + 20, number, change, merged=True),
                    "merge_commit_sha": "e" * 40,
                },
            )
        self.facts[number] = facts


def _lead(repo: FollowUpRepository) -> LeadWork:
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 1
    assert selected.role == "lead"
    return LeadWork(NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized), selected)


def _record(repo: FollowUpRepository, decision: str = DECISION) -> tuple[LeadWork, str]:
    lead = _lead(repo)
    result = lead.research(decision)
    assert result.status == "observed" and isinstance(result.identity, int)
    return lead, f"Change: unset\nSource: #1\nDefer-Decision: issuecomment:{result.identity}"


def _writes(repo: FollowUpRepository, operation: str) -> list[dict[str, object]]:
    return [args for op, args in repo.calls if op == operation]


@pytest.mark.parametrize("observation", ["closed-delivered", "closed-unqualified", "incomplete"])
def test_required_follow_up_uses_qualified_all_state_population(observation: str) -> None:
    repo = FollowUpRepository()
    lead, body = _record(
        repo,
        "Required-Defer: Required separate audit\nAffected-Dependents: none\nPrerequisites: none",
    )
    if observation == "incomplete":
        repo.population_available = False
    else:
        repo.tracker(5, body, closed=True, delivered=observation == "closed-delivered")
    result = lead.required_tracker(title=TITLE, body=body)
    # An actual complete successor can supply the required outcome; bare closure
    # or an unavailable population cannot justify a replacement or invented proof.
    if observation == "closed-delivered":
        assert result.status == "observed"
    else:
        assert result.status in ("held", "unknown")
    assert not _writes(repo, "create_issue")


def test_required_follow_up_recovers_partial_effects_from_same_decision() -> None:
    repo = FollowUpRepository()
    lead, body = _record(repo)
    repo.mode = "absent"
    first = lead.required_tracker(title=TITLE, body=body)
    assert first.status != "observed"
    # No result receipt is retained. Fresh native state contains the decision only.
    repo.fail_dependency_once = True
    interrupted = _lead(repo).required_tracker(title=TITLE, body=body)
    assert interrupted.status != "observed"
    assert interrupted.technical_mutation is not None
    assert interrupted.technical_mutation.operation == "add_comment_to_issue"
    assert "pr_number=2" in interrupted.technical_mutation.target
    assert {"operation": "create_issue", "identity": 5} in interrupted.completed_effects
    assert {
        "operation": "add_comment_to_issue",
        "identity": 5,
        "prerequisite": 4,
    } in interrupted.completed_effects
    assert not any(
        item.operation == "create_issue" and item.outcome == "complete"
        for item in interrupted.diagnostics
    )
    assert len(_writes(repo, "create_issue")) == 2
    assert repo.issue(5) is not None
    # Another independent owner added an edge after the interrupted operation.
    repo.declarations[2] += (blocker(2, 2, "Blocked by: #3, #4\nBasis: issuecomment:1"),)
    recovered = _lead(repo).required_tracker(title=TITLE, body=body)
    assert recovered.status == "observed"
    assert len(_writes(repo, "create_issue")) == 2
    # The necessary new relation is attached to its exact dependent, not the source,
    # and independent prerequisite #3/#4 remains. Tracker itself requires #4.
    assert repo.comments(2)[-1]["body"] == "Blocked by: #3, #4, #5\nBasis: issuecomment:2"
    assert str(repo.comments(5)[-1]["body"]).splitlines()[0] == "Blocked by: #4"
    # Actual selection must not release the source's dependent or the blocked tracker.
    repo.facts[1] = replace(repo.facts[1], human_decision_clear=False)
    repo.facts[3] = replace(repo.facts[3], human_decision_clear=False)
    assert manual_wake("wake", repo).selected is None


def test_delayed_create_duplicates_do_not_elect_dependency_target() -> None:
    repo = FollowUpRepository()
    lead, body = _record(
        repo,
        "Required-Defer: Required separate audit\nAffected-Dependents: none\nPrerequisites: none",
    )
    repo.delay_create_once = True
    assert lead.required_tracker(title=TITLE, body=body).status != "observed"
    repo.population_available = True
    assert _lead(repo).required_tracker(title=TITLE, body=body).status == "observed"
    repo.tracker(6, body)  # older physical POST arrives after later observed creation
    before = list(repo.calls)
    result = _lead(repo).required_tracker(title=TITLE, body=body)
    assert result.status == "observed" and result.identity is None
    assert repo.calls == before
    # A real contradiction is not another legitimate physical result.
    contradictory = repo.issue(6)
    assert isinstance(contradictory, dict)
    contradictory["body"] = body.replace("Source: #1", "Source: #2")
    assert _lead(repo).required_tracker(title=TITLE, body=body).status != "observed"
    assert repo.calls == before


def test_required_decision_qualification_and_precise_source_repair() -> None:
    repo = FollowUpRepository()
    lead, optional = _record(repo, "Optional non-goal: audit someday")
    before = list(repo.calls)
    assert lead.required_tracker(title=TITLE, body=optional).status != "observed"
    assert repo.calls == before
    missing_decision = "Change: unset\nSource: #1\nDefer-Decision: issuecomment:999"
    assert lead.required_tracker(title=TITLE, body=missing_decision).status != "observed"
    assert repo.calls == before

    lead, body = _record(repo)
    missing = body.replace("Source: #1\n", "")
    repo.tracker(5, missing)
    result = lead.required_tracker(title=TITLE, body=body)
    assert result.status == "observed"
    tracker = repo.issue(5)
    assert isinstance(tracker, dict) and "Source: #1" in str(tracker["body"]).splitlines()
    assert not _writes(repo, "create_issue")
    assert len(_writes(repo, "update_issue")) == 1


def test_pending_follow_up_selects_bounded_lead_not_ordinary_readiness() -> None:
    repo = FollowUpRepository()
    _, body = _record(repo)
    row = repo.issue(1)
    assert isinstance(row, dict)
    row["body"] = str(row["body"]).replace("Change: unset", "Change: source")
    repo.facts[1] = replace(
        repo.facts[1],
        change="source",
        research_adequate=True,
        proposal_complete=True,
        pr_number=20,
        head="b" * 40,
        base=REV,
        ref="agent/source",
        native_ref_sha="b" * 40,
        native_pr=native_pr(20, 1, "source", merged=False),
    )
    # A formal source would ordinarily be sent for semantic review. Missing tracker
    # and declarations instead require the existing bounded Lead materialization.
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1 and chosen.role == "lead"
    lead = LeadWork(NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized), chosen)
    assert lead.required_tracker(title=TITLE, body=body).status == "observed"
    ready = manual_wake("wake", repo).selected
    assert ready is not None and ready.issue_number == 1 and ready.role == "reviewer"
    # With the same pending source decision in a separately observed population,
    # an independent unresolved prerequisite still blocks its recovery eligibility.
    blocked = FollowUpRepository()
    _record(blocked)
    blocked_row = blocked.issue(1)
    assert isinstance(blocked_row, dict)
    blocked_row.update(body=row["body"])
    blocked.facts[1] = repo.facts[1]
    blocked.declarations[1] = (blocker(1, 1, "Blocked by: #4"),)
    next_work = manual_wake("wake", blocked).selected
    assert next_work is not None and next_work.issue_number != 1


@pytest.mark.parametrize(
    "retirement", ["qualified", "contradictory", "unavailable", "no-successor"]
)
def test_required_follow_up_reuses_delivery_after_protected_tracker_retirement(
    retirement: str,
) -> None:
    repo = FollowUpRepository()
    lead, body = _record(repo)
    repo.tracker(5, body, closed=True)
    retired = repo.issue(5)
    assert isinstance(retired, dict)
    retired.update(
        body=body.replace("Change: unset", "Change: redundant"),
        state_reason="not_planned",
        closed_at="2026-01-06T00:00:00Z",
        closed_by={"login": "royhsu-work"},
    )
    repo.facts[5] = replace(
        repo.facts[5],
        change="redundant",
        pr_number=25,
        head="b" * 40,
        base=REV,
        ref="agent/redundant",
        native_pr={
            **native_pr(25, 5, "redundant"),
            "state": "closed",
            "merged_at": None,
            "closed_at": "2026-01-05T00:00:00Z",
        },
        native_ref_sha="c" * 40 if retirement == "contradictory" else "b" * 40,
        cleanup_clear=True,
        affected_resource_clear=None if retirement == "unavailable" else True,
    )
    repo.declarations[5] = (
        blocker(
            5,
            20,
            f"no-change: original scope covered by deployed main {REV}; retain exact history."
            f"\n\nCandidate PR #25, head `{'b' * 40}`, ref `agent/redundant`.",
        ),
    )
    if retirement != "no-successor":
        repo.tracker(6, body, closed=True, delivered=True)
    target = 5 if retirement == "no-successor" else 6
    repo.declarations[2] += (blocker(2, 21, f"Blocked by: #3, #{target}\nBasis: issuecomment:1"),)
    before = list(repo.calls)
    result = lead.required_tracker(title=TITLE, body=body)
    if retirement == "qualified":
        assert result.status == "observed", result
    elif retirement == "no-successor":
        assert result.status != "observed"
    else:
        assert result.status == "unknown", result
    assert repo.calls == before
    source = repo.issue(1)
    assert isinstance(source, dict) and source["state"] == "open"
    source["body"] = str(source["body"]).replace("Change: unset", "Change: source")
    repo.facts[1] = replace(
        repo.facts[1],
        change="source",
        research_adequate=True,
        proposal_complete=True,
        pr_number=30,
        head="b" * 40,
        base=REV,
        ref="agent/source",
        native_ref_sha="b" * 40,
        native_pr=native_pr(30, 1, "source"),
    )
    selected = manual_wake("wake", repo).selected
    if retirement == "qualified":
        assert selected is not None and selected.issue_number == 1 and selected.role == "reviewer"
    else:
        assert selected is not None and selected.issue_number == 3
    repo.facts[1] = replace(repo.facts[1], human_decision_clear=False)
    # The separate independent #3 prerequisite must remain; neither tracker retirement
    # nor the qualified replacement may release D ahead of it.
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 3
