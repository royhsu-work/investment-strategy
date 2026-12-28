"""A lawful new revision must expose applicable prior findings to its reviewer."""

from collections.abc import Callable
from dataclasses import replace

from investment_strategy.native_review_work import Finding, ReviewSource, persist_review
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import run_normal_wake
from investment_strategy.workflow_dispatch import WakeResult
from tests.test_native_review_current import Host, _native_history
from tests.test_native_t21_roundtrip import _execution


def test_fresh_reviewer_receives_prior_finding_after_lawful_save() -> None:
    host = Host()
    host.head = host.data["checked"]["sha"]
    author = _execution("original-author")
    reviewer = _execution("independent-reviewer")
    semantic = ReviewSource(
        0,
        "Independent approved meaning",
        author,
        reviewer,
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    host.reviews = (_native_history(host, semantic),)
    finding = Finding(
        "Preserve value",
        "Return observed value",
        "Unproven for a relevant input",
        "src/sample.py",
        "Demonstrate the value for that input",
        "implementation",
    )
    previous_head = host.head

    def wake(skill: str, callback: Callable[[WakeResult, NativeWorkWriter], None]) -> None:
        def perform(result: WakeResult, writer: NativeWorkWriter) -> None:
            assert result.selected and result.selected.skill == skill
            callback(result, writer)

        result = run_normal_wake(
            "manual",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            ref_update_protected=lambda *args: args[2] == host.head,
            perform=perform,
        )
        assert result.selected and result.selected.skill == skill

    def report(result: WakeResult, writer: NativeWorkWriter) -> None:
        assert result.selected is not None
        review = replace(semantic, phase="implementation", verdict="FINDINGS", findings=(finding,))
        posted = persist_review(
            writer, result.selected, review, author_source=author, reviewer_source=reviewer
        )
        assert posted.status == "observed" and isinstance(posted.identity, int)
        host.reviews += (replace(review, comment_id=posted.identity),)

    def revise(result: WakeResult, writer: NativeWorkWriter) -> None:
        assert result.selected is not None
        fixed = host.data["fixed"]
        saved = writer.save_candidate(
            result.selected, parent=previous_head, tree=fixed["tree"], commit=fixed["sha"]
        )
        assert saved.status == "observed" and host.head == fixed["sha"]

    def assess_revision(result: WakeResult, writer: NativeWorkWriter) -> None:
        assert result.selected and result.selected.head == host.head != previous_head
        context = getattr(result, "review_context", None)
        assert context is not None, "fresh exact reviewer lacks qualified prior finding context"
        assert host.reviews[-1] in context.reviews
        assert host.reviews[0] in context.reviews

    wake("implementation-review", report)
    wake("implementation", revise)
    wake("implementation-review", assess_revision)
