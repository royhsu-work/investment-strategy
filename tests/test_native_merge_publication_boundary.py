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


@pytest.mark.parametrize("change", ("quality", "human", "head", "unavailable"))
def test_after_final_authority_native_only_revalidation_holds_changed_inputs(change: str) -> None:
    from tests.test_native_current_work import blocker

    host = RealGitDelivery()
    review_current(host, NativeWorkWriter(host.reader(), host.execute, lambda *_: True))
    host.calls.clear()
    granted = False
    outcomes: list[str] = []

    def qualify(row: Native, reader: object) -> CurrentEvidence:
        from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

        assert not granted, "opaque qualification after final authority"
        assert isinstance(reader, ConnectorCurrentReader)
        return host.assess(row, reader)

    def get(url: str) -> Native:
        if granted and change == "unavailable" and "/actions/runs/100/attempts/1" in url:
            return {"isError": True, "status": 403, "body": {"message": "unavailable"}}
        return host.get(url)

    def authorize(*_: object) -> bool:
        nonlocal granted
        granted = True
        if change == "quality":
            host.quality = "pending"
        elif change == "human":
            human = dict(blocker(1, 601, "Reconsider the approved scope"))
            human["performed_via_github_app"] = None
            host.declarations[1] = (*host.comments(1), human)
        elif change == "head":
            host.head = host.data["implementation"]["sha"]
        return True

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected is not None
        outcomes.append(
            writer.merge_candidate(
                wake.selected,
                intended_tree=host.data["head"]["tree"],
            ).status
        )

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=get,
        execute=host.execute,
        qualify=qualify,
        idle_policy=lambda _: False,
        authorize=authorize,
        perform=perform,
        review_sources=host.source,
        dependency_sources=host.outcome_source,
        merge_protected=lambda *_: True,
    )
    assert outcomes == (["unknown"] if change == "unavailable" else ["held"])
    assert not host.calls and not host.merged


def test_no_opaque_qualification_or_protection_between_final_grant_and_effect() -> None:
    from investment_strategy.native_review_work import CorrectionSource, ReviewSource
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

    host = RealGitDelivery()
    review_current(host, NativeWorkWriter(host.reader(), host.execute, lambda *_: True))
    host.calls.clear()
    granted = False
    written = False

    def qualify(row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        assert not granted or written
        return host.assess(row, reader)

    def idle_policy(_: str) -> bool:
        assert not granted or written
        return False

    def review_sources(
        row: Native, reader: ConnectorCurrentReader
    ) -> tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]:
        assert not granted or written
        return host.source(row, reader)

    def protect(*_: object) -> bool:
        assert not granted
        return True

    def authorize(*_: object) -> bool:
        nonlocal granted
        assert not granted
        granted = True
        return True

    def execute(op: str, params: dict[str, object]) -> Native:
        nonlocal written
        assert granted
        written = True
        return host.execute(op, params)

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected is not None
        assert (
            writer.merge_candidate(
                wake.selected,
                intended_tree=host.data["head"]["tree"],
            ).status
            == "observed"
        )

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=execute,
        qualify=qualify,
        idle_policy=idle_policy,
        authorize=authorize,
        perform=perform,
        review_sources=review_sources,
        dependency_sources=host.outcome_source,
        merge_protected=protect,
    )
    assert written and [op for op, _ in host.calls] == ["merge_pull_request"]
