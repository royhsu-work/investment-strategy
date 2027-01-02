"""Current decision observes each admitted Issue once, without carrying mutable evidence into another wake."""

from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from tests.test_native_delivery_current import RealGitDelivery


def test_same_decision_reuses_pin_and_comments_for_formal_selection() -> None:
    host = RealGitDelivery()
    reader = host.reader()
    result = manual_wake("wake", reader)
    assert result.selected and result.selected.issue_number == 1
    assert result.selected.skill == "openspec-review"
    # Both independent qualification and eligibility consume the same native
    # comments, within this single decision. Re-pin at skill dispatch remains.
    for number in (1, 2):
        endpoint = f"{host.root}/issues/{number}/comments?per_page=100&page=1"
        assert host.native_reads.count(endpoint) == 1
    assert host.native_reads.count(host.root + "/git/ref/heads/main") == 2
    host.native_reads.clear()
    changed = manual_wake("wake", reader)
    assert changed == result
    assert host.native_reads.count(host.root + "/issues/1/comments?per_page=100&page=1") == 1
