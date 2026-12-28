"""Exact rejected candidate withdrawal through the existing normal host entry."""

from typing import Protocol, cast, runtime_checkable

import pytest

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.scheduled_agent_effects import NativeWorkWriter, NativeWriteResult
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult, WorkSelection
from tests.test_native_current_work import REPO, blocker
from tests.test_native_review_current import Host


@runtime_checkable
class Withdrawal(Protocol):
    def withdraw_rejected_candidate(self, *, decision_id: int) -> NativeWriteResult: ...


class Rejected(Host):
    def __init__(self) -> None:
        super().__init__()
        self.old_head = self.head
        self.closed = False
        self.merged = False
        self.closed_at = "2026-01-05T00:00:00Z"
        self.unknown_after_write = False
        self.research_adequate = True
        self.lost_reply = False
        self.held_resources: set[str] = set()
        self.decision = blocker(1, 813, f"Reject #503 at {self.old_head}; replace on current main.")
        self.declarations[1] = (self.decision,)

    def read_native(self, path: str) -> object:
        if path.startswith("/pulls?"):
            return [
                {"number": 503, "state": "closed" if self.closed else "open", "merged_at": None}
            ]
        if path == "/pulls/503":
            if self.unknown_after_write and self.calls:
                raise ValueError("PR readback unavailable")
            pr = dict(cast(Native, super().read_native(path)))
            pr.update(
                state="closed" if self.closed else "open",
                merged=self.merged,
                merged_at=self.closed_at if self.merged else None,
                closed_at=self.closed_at if self.closed else None,
            )
            return pr
        return super().read_native(path)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row["number"] == 2:
            return CurrentEvidence(True, "issue:2", None)
        return CurrentEvidence(
            True,
            "issue:1",
            "candidate",
            research_adequate=self.research_adequate,
            proposal_complete=False,
        )

    def authorize(
        self, selected: WorkSelection, row: Native, facts: CurrentEvidence, op: str, data: Native
    ) -> bool:
        return (
            selected.issue_number == 1
            and row["state"] == "open"
            and "issue:1/pr:503" in self.held_resources
            and facts.change == "candidate"
            and op == "update_pull_request"
            and data.get("state") == "closed"
            and data.get("decision_id") == 813
            and data.get("head") == self.old_head
            and data.get("ref") == "agent/candidate"
            and self.decision["body"] == f"Reject #503 at {self.old_head}; replace on current main."
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        assert operation == "update_pull_request"
        assert args == {"repository_full_name": REPO, "pr_number": 503, "state": "closed"}
        self.calls.append((operation, args))
        self.closed = True
        return (
            {"isError": True, "status": 503, "body": "reply lost"}
            if self.lost_reply
            else {"isError": False}
        )


def test_qualified_rejection_retires_exact_unmerged_pr_before_replacement_readiness() -> None:
    host = Rejected()
    host.held_resources.add("issue:1/pr:503")
    results: list[NativeWriteResult] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        selected = wake.selected
        assert selected and selected.issue_number == 1 and selected.skill == "openspec-change"
        assert selected.pr_number == 503 and selected.head == host.old_head
        lead = LeadWork(writer, selected)
        # A runtime-checkable public capability permits testing a missing behavior
        # against the *unchanged* preimplementation source without a static error.
        if isinstance(lead, Withdrawal):
            results.append(lead.withdraw_rejected_candidate(decision_id=813))

    wake = run_normal_wake(
        "manual",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=host.authorize,
        perform=perform,
    )
    assert wake.selected is not None
    assert host.closed, "qualified rejected candidate was not observed closed-unmerged"
    assert results[0].status == "observed" and results[0].identity == 503
    assert len(host.calls) == 1
    assert host.head == host.old_head
    assert host.rows[0]["state"] == "open"
    assert "Change: candidate" in str(host.rows[0]["body"])


def test_exact_withdrawal_before_replacement_research_readiness_and_lost_response() -> None:
    host = Rejected()
    host.research_adequate = False
    host.lost_reply = True
    host.held_resources.add("issue:1/pr:503")
    results: list[NativeWriteResult] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        selected = wake.selected
        assert selected and selected.skill == "openspec-explore"
        lead = LeadWork(writer, selected)
        results.append(lead.withdraw_rejected_candidate(decision_id=813))
        results.append(lead.withdraw_rejected_candidate(decision_id=813))

    run_normal_wake(
        "manual",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=host.authorize,
        perform=perform,
    )
    assert host.closed and host.head == host.old_head
    assert [r.status for r in results] == ["observed", "observed"]
    assert len(host.calls) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "merged",
        "stale_head",
        "unprotected",
        "wrong_decision",
        "ordinary_correction",
    ],
)
def test_rejected_withdrawal_holds_contradictory_or_unqualified_affected_target(fault: str) -> None:
    host = Rejected()
    host.held_resources.add("issue:1/pr:503")
    results: list[NativeWriteResult] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
        decision = 813
        if fault == "merged":
            host.closed = host.merged = True
        elif fault == "stale_head":
            host.head = host.data["material"]["sha"]
        elif fault == "unprotected":
            host.held_resources.clear()
        elif fault == "wrong_decision":
            decision = 814
        elif fault == "ordinary_correction":
            host.decision = blocker(1, 813, "Correct existing proposal")
            host.declarations[1] = (host.decision,)
        results.append(
            LeadWork(writer, wake.selected).withdraw_rejected_candidate(decision_id=decision)
        )

    run_normal_wake(
        "manual",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=host.authorize,
        perform=perform,
    )
    assert results[0].status in ("held", "unknown")
    assert not host.calls
    assert host.rows[0]["state"] == "open"


def test_unavailable_withdrawal_readback_is_not_replayed_and_later_observed() -> None:
    host = Rejected()
    host.unknown_after_write = True
    host.held_resources.add("issue:1/pr:503")
    results: list[NativeWriteResult] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
        lead = LeadWork(writer, wake.selected)
        results.append(lead.withdraw_rejected_candidate(decision_id=813))
        results.append(lead.withdraw_rejected_candidate(decision_id=813))
        host.unknown_after_write = False
        results.append(lead.withdraw_rejected_candidate(decision_id=813))

    run_normal_wake(
        "manual",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=host.authorize,
        perform=perform,
    )
    assert results[0].status == "unknown"
    assert results[1].status in ("unknown", "held")
    assert results[2].status == "observed"
    assert host.closed and len(host.calls) == 1
