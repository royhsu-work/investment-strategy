"""Prototype Host interface: no old Host qualification is inferred."""

from investment_strategy.native_review_work import ReviewSource, persist_review
from investment_strategy.scheduled_agent_effects import (
    EffectAuthorizationContext,
    EffectAuthorizer,
    NativeWorkWriter,
    observe_native_branch,
)
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    ExactHostSources,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import WakeResult
from tests.test_native_current_work import blocker
from tests.test_native_review_current import Host


def _session(host: Host) -> ExactHostSources:
    return ExactHostSources("royhsu-work/investment-strategy")


def test_typed_review_authority_does_not_consume_unrelated_gate_or_bypass_human() -> None:
    for changed in ("unchanged", "human", "head", "issue"):
        host = Host()
        outcomes: list[str] = []
        contexts: list[EffectAuthorizationContext] = []

        def authorize(
            context: EffectAuthorizationContext,
            *,
            host: Host = host,
            changed: str = changed,
            contexts: list[EffectAuthorizationContext] = contexts,
        ) -> bool:
            contexts.append(context)
            assert context.evidence_scope == "review-record"
            assert context.evidence.exact_checks_pass is None
            assert context.evidence.semantic_review_pass is None
            assert context.evidence.human_decision_clear is True
            if changed == "human":
                human = dict(blocker(1, 601, "Consider new Human direction"))
                human["performed_via_github_app"] = None
                host.declarations[1] = (*host.comments(1), human)
            elif changed == "head":
                host.head = host.data["fixed"]["sha"]
            elif changed == "issue":
                host.rows[0]["body"] = "Change: another"
            return True

        def perform(
            wake: WakeResult, writer: NativeWorkWriter, *, outcomes: list[str] = outcomes
        ) -> None:
            selection = wake.selected
            assert selection and selection.head and selection.base and selection.pr_number
            report = ReviewSource(
                0,
                "Independent current scope",
                "author",
                "reviewer",
                1,
                503,
                "candidate",
                selection.base,
                selection.head,
                "semantic",
                "PASS",
            )
            outcomes.append(
                persist_review(
                    writer,
                    selection,
                    report,
                    author_source="author",
                    reviewer_source="reviewer",
                ).status
            )

        run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=EffectAuthorizer(authorize),
            perform=perform,
            review_sources=host.source,
            exact_host_sources=_session(host),
        )
        assert len(contexts) == len(outcomes) == 1
        if changed == "unchanged":
            assert outcomes == ["observed"] and len(host.calls) == 1
        else:
            assert outcomes[0] in ("held", "unknown") and not host.calls, changed


class InventoryHost(Host):
    mode = "complete"

    def read_native(self, path: str) -> object:
        if path.startswith("/git/matching-refs/heads/"):
            if self.mode == "incomplete":
                return [{"ref": "refs/heads/agent/candidate"}]
            return [
                {
                    "ref": "refs/heads/agent/candidate-lookalike",
                    "object": {"type": "commit", "sha": self.head},
                }
            ]
        if path.startswith("/actions/runs?"):
            strict = super().read_native("/actions/runs/90/attempts/1")
            quality = super().read_native("/actions/runs/100/attempts/1")
            if self.mode == "later":
                # Other exact-head workflows on a complete first page.
                assert isinstance(strict, dict)
                others = [
                    {**strict, "id": n, "path": ".github/workflows/other.yml"}
                    for n in range(1000, 1100)
                ]
                return {
                    "total_count": 102,
                    "workflow_runs": others if path.endswith("&page=1") else [strict, quality],
                }
            return {
                "total_count": 3 if self.mode == "incomplete" else 2,
                "workflow_runs": [strict, quality],
            }
        return super().read_native(path)


def test_complete_run_inventory_reaches_later_page_and_fallback_stays_fresh() -> None:
    from investment_strategy.native_review_work import current_quality_attempt
    from investment_strategy.scheduled_agent_validation_resource import (
        current_native_strict_attempt,
    )

    for mode in ("complete", "later", "incomplete"):
        host = InventoryHost()
        host.mode = mode
        reader = ConnectorCurrentReader(
            "royhsu-work/investment-strategy",
            host.base,
            host.get,
            host.assess,
            lambda _: False,
            review_sources=host.source,
            exact_host_sources=_session(host),
        )
        with reader.exact_reads(), reader.current_gate_inputs(host.head, "agent/candidate"):
            strict = current_native_strict_attempt(
                reader,
                repository=reader.repository,
                base=host.base,
                head=host.head,
                branch="agent/candidate",
                proofs=reader.gate_proofs,
            )
            quality = current_quality_attempt(
                reader,
                base=host.base,
                head=host.head,
                branch="agent/candidate",
            )
            assert strict is True and quality is not None and quality.gate_verdict is True
        combined = [url for url in host.native_reads if "/actions/runs?" in url]
        assert len(combined) == (2 if mode == "later" else 1)
        assert any("/actions/workflows/" in url for url in host.native_reads) == (
            mode == "incomplete"
        )
        assert any("/attempts/1" in url and "/jobs" not in url for url in host.native_reads) == (
            mode == "incomplete"
        )


def test_matching_ref_filters_prefix_only_and_falls_back_on_incomplete() -> None:
    for mode in ("complete", "incomplete"):
        host = InventoryHost()
        host.mode = mode
        reader = ConnectorCurrentReader(
            "royhsu-work/investment-strategy",
            host.base,
            host.get,
            host.assess,
            lambda _: False,
            exact_host_sources=_session(host),
        )
        assert observe_native_branch(reader, "agent/candidate") == (
            host.head if mode == "incomplete" else None
        )
        assert any("/git/ref/heads/" in url for url in host.native_reads) == (mode == "incomplete")


def test_typed_ready_cannot_apply_after_gate_changes_during_authority() -> None:
    from tests.test_native_review_current import _current_review_host

    for change in (False, True):
        host, _ = _current_review_host()
        host.calls.clear()
        host.draft = True
        results: list[str] = []

        def authorize(
            context: EffectAuthorizationContext, *, host: Host = host, change: bool = change
        ) -> bool:
            assert context.evidence_scope == "full"
            assert context.evidence.semantic_review_pass is True
            assert context.evidence.independent_review_pass is True
            assert context.evidence.exact_checks_pass is True
            if change:
                host.quality = "pending"
            return True

        def perform(
            wake: WakeResult,
            writer: NativeWorkWriter,
            *,
            host: Host = host,
            results: list[str] = results,
        ) -> None:
            assert wake.selected is not None
            results.append(
                writer.ready_candidate(
                    wake.selected,
                    pr_number=503,
                    head=host.head,
                    base=host.base,
                ).status
            )

        run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=EffectAuthorizer(authorize),
            perform=perform,
            review_sources=host.source,
            exact_host_sources=_session(host),
        )
        assert results == (["held"] if change else ["observed"])
        assert len(host.calls) == (0 if change else 1)


def test_typed_merge_cannot_apply_after_gate_changes_during_protection() -> None:
    from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
    from tests.test_native_delivery_current import RealGitDelivery, review_current

    host = RealGitDelivery()
    original_reader = host.reader()
    review_current(host, NativeWorkWriter(original_reader, host.execute, lambda *_: True))
    host.calls.clear()
    reader = ConnectorCurrentReader(
        "royhsu-work/investment-strategy",
        host.base,
        host.get,
        host.assess,
        lambda _: False,
        review_sources=host.source,
        exact_host_sources=_session(host),
    )
    selected = manual_wake("wake", reader).selected
    assert selected is not None and selected.skill == "merge-pr"

    def protect(*_: object) -> bool:
        host.quality = "pending"
        return True

    writer = NativeWorkWriter(
        reader,
        host.execute,
        EffectAuthorizer(lambda _: True),
        merge_protected=protect,
    )
    result = writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"])
    assert result.status == "held" and not host.calls
