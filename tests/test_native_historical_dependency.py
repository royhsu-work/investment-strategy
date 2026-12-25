"""Dependency outcomes stay scoped to the dependent Work, not the closed target."""

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from tests.test_native_current_work import issue
from tests.test_native_delivery_current import RealGitDelivery, review_current


def test_settled_dependency_does_not_release_unqualified_required_outcome() -> None:
    host = RealGitDelivery()
    host.rows += (issue(3),)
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
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    close = manual_wake("wake", reader).selected
    assert close and writer.close_formal(close).status == "observed"
    host.reviews = ()

    dependent = host.issue(2)
    assert isinstance(dependent, dict)
    dependent["body"] = "Change: unset\n\nRequires observe(4) to return 8."
    reader = host.reader()
    assert reader.read_source(host.base, "src/sample.py") == (
        "def observe(value):\n    return value\n"
    )
    prior = host.issue(1)
    assert prior is not None and reader.evidence(prior).formal_terminal is True
    host.calls.clear()

    # The old delivery actually fulfilled return-value identity, not doubling.
    # No qualified evidence covers the newly required outcome; only #2 holds.
    selected = manual_wake("wake", reader).selected
    assert not host.calls
    assert selected and selected.issue_number == 3, selected
