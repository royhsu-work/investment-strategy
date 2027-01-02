"""Exact native merge authority must follow the final opaque protection owner."""

import pytest

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import run_normal_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult, WorkSelection
from tests.test_native_delivery_current import RealGitDelivery, review_current


@pytest.mark.parametrize("change", ("quality", "authority"))
def test_final_protection_changed_gate_or_revoked_external_authority_holds_merge(
    change: str,
) -> None:
    host = RealGitDelivery()
    review_current(host, NativeWorkWriter(host.reader(), host.execute, lambda *_: True))
    host.calls.clear()
    authority = [True]
    results: list[str] = []
    authorizations: list[bool] = []

    def protect(
        *_: object,
        host: RealGitDelivery = host,
        authority: list[bool] = authority,
        change: str = change,
    ) -> bool:
        if change == "quality":
            host.quality = "pending"
        else:
            authority[0] = False
        return True

    def authorize(
        selected: WorkSelection,
        row: Native,
        facts: CurrentEvidence,
        operation: str,
        data: Native,
        *,
        authority: list[bool] = authority,
        authorizations: list[bool] = authorizations,
    ) -> bool:
        assert selected.skill == "merge-pr"
        assert operation == "merge_pull_request"
        authorizations.append(authority[0])
        return authority[0]

    def perform(
        wake: WakeResult,
        writer: NativeWorkWriter,
        *,
        host: RealGitDelivery = host,
        results: list[str] = results,
    ) -> None:
        assert wake.selected is not None and wake.selected.skill == "merge-pr"
        results.append(
            writer.merge_candidate(
                wake.selected,
                intended_tree=host.data["head"]["tree"],
            ).status
        )

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=authorize,
        perform=perform,
        review_sources=host.source,
        dependency_sources=host.outcome_source,
        merge_protected=protect,
    )
    assert results == ["held"] and not host.calls and not host.merged, change
    if change == "authority":
        assert authorizations == [False]


def test_unchanged_protection_grant_then_actual_lost_response_readback() -> None:
    host = RealGitDelivery()
    review_current(host, NativeWorkWriter(host.reader(), host.execute, lambda *_: True))
    host.calls.clear()
    events: list[str] = []

    def protect(*_: object) -> bool:
        events.append("protect")
        return True

    def authorize(*_: object) -> bool:
        events.append("authorize")
        return True

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected is not None and wake.selected.skill == "merge-pr"
        intended = host.data["head"]["tree"]
        assert writer.merge_candidate(wake.selected, intended_tree=intended).status == "observed"
        assert writer.merge_candidate(wake.selected, intended_tree=intended).status == "observed"

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=authorize,
        perform=perform,
        review_sources=host.source,
        dependency_sources=host.outcome_source,
        merge_protected=protect,
    )
    assert [op for op, _ in host.calls] == ["merge_pull_request"]
    assert events == ["protect", "authorize"]
