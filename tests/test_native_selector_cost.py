"""Complete normal wake: acquire dependent-specific outcomes only as needed."""

from collections import Counter

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    manual_wake,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import DependencyBinding, Native, WakeResult
from tests.test_native_current_work import blocker, issue
from tests.test_native_delivery_current import RealGitDelivery, review_current


def test_normal_wake_qualifies_only_rank_relevant_dependency_outcomes() -> None:
    host = RealGitDelivery()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    reader = host.reader()
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "lifecycle-finalize"
    assert (
        NativeWorkWriter(reader, host.execute, lambda *_: True).close_formal(selected).status
        == "observed"
    )
    host.rows += tuple(issue(n) for n in range(3, 10))
    for number in range(3, 10):
        host.declarations[number] = (blocker(number, number + 100, "Blocked by: #1"),)
    # Oldest dependent becomes locally unknown; continue with the next, not
    # the later competing ready work. All use the same positively settled
    # native prerequisite, but each has distinct required-outcome authority.
    observed: list[int] = []
    performed: list[WakeResult] = []

    def outcome(
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        reader: ConnectorCurrentReader,
    ) -> str | None:
        observed.append(binding.dependent)
        if binding.dependent == 2:
            return None
        return host.outcome_source(binding, dependent, prerequisite, reader)

    host.native_reads.clear()
    host.calls.clear()
    result = run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: False,
        perform=lambda wake, _: performed.append(wake),
        review_sources=host.source,
        dependency_sources=outcome,
    )
    assert result.selected and result.selected.issue_number == 3
    assert result.selected.source == "issue:3" and result.selected.skill == "openspec-explore"
    assert performed == [result] and not host.calls
    assert host.native_reads.count(host.root + "/issues/1") == 1
    counts = Counter(url.removeprefix(host.root) for url in host.native_reads)
    print(f"reads={sum(counts.values())} outcome_assessments={observed} counts={counts}")
    assert observed == [2, 3]
