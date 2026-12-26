"""Same-head mixed finding correction via the existing selected host."""

from collections.abc import Callable
from dataclasses import replace

from investment_strategy.native_review_work import (
    CorrectionSource,
    Finding,
    persist_correction,
    persist_review,
)
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import run_normal_wake
from investment_strategy.workflow_dispatch import WakeResult, WorkSelection
from tests.test_native_review_current import _current_review_host
from tests.test_native_t21_roundtrip import _execution


def test_same_head_mixed_findings_each_reach_their_lawful_owner() -> None:
    host, prior = _current_review_host()
    host.reviews = host.reviews[:1]
    author = _execution("original-implementation")
    reviewer = _execution("independent-assessment")
    lead = _execution("lead-material-corrector")
    executor = _execution("executor-behavior-corrector")
    material = Finding(
        "A",
        "Clear meaning",
        "Ambiguous",
        "openspec/specs/example.md",
        "Resolve meaning",
        "implementation",
        material=True,
    )
    ordinary = Finding(
        "B", "Correct value", "Unproven", "src/sample.py", "Show B", "implementation"
    )

    def wake(skill: str, callback: Callable[[WorkSelection, NativeWorkWriter], None]) -> None:
        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected is not None
            assert wake.selected.skill == skill, (
                f"Expected {skill} for independently addressable obligation; "
                f"observed {wake.selected.skill}"
            )
            callback(wake.selected, writer)

        result = run_normal_wake(
            "manual",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        assert result.selected is not None and result.selected.skill == skill

    def report_mixed(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        report = replace(
            prior,
            comment_id=0,
            verdict="FINDINGS",
            findings=(material, ordinary),
            material_question=True,
            author_source=author,
            reviewer_source=reviewer,
        )
        posted = persist_review(
            writer, selected, report, author_source=author, reviewer_source=reviewer
        )
        assert posted.status == "observed" and isinstance(posted.identity, int)
        host.reviews += (replace(report, comment_id=posted.identity),)

    original = host.head
    wake("implementation-review", report_mixed)
    mixed_id = host.reviews[-1].comment_id

    def correct(item: Finding, source: str) -> Callable[[WorkSelection, NativeWorkWriter], None]:
        def callback(selected: WorkSelection, writer: NativeWorkWriter) -> None:
            evidence = CorrectionSource(
                0,
                f"Exact same-head counterevidence for {item.criterion}",
                mixed_id,
                1,
                503,
                "candidate",
                host.head,
                (item.key,),
                "implementation",
                "counterevidence",
                source,
            )
            other = ordinary if item == material else material
            assert (
                persist_correction(
                    writer,
                    selected,
                    replace(evidence, finding_keys=(other.key,)),
                    author_source=source,
                ).status
                == "held"
            )
            posted = persist_correction(writer, selected, evidence, author_source=source)
            assert posted.status == "observed" and isinstance(posted.identity, int)
            host.corrections += (replace(evidence, comment_id=posted.identity),)

        return callback

    def semantic_review(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        report = replace(
            prior,
            comment_id=0,
            phase="semantic",
            evidence="Independent assessment resolves approved meaning only.",
            author_source=lead,
            reviewer_source=reviewer,
        )
        posted = persist_review(
            writer, selected, report, author_source=lead, reviewer_source=reviewer
        )
        assert posted.status == "observed" and isinstance(posted.identity, int)
        host.reviews += (replace(report, comment_id=posted.identity),)

    wake("openspec-change", correct(material, lead))
    # Lead cannot address B and must not remain selected once its A evidence
    # is available for independent semantic adjudication.
    wake("openspec-review", semantic_review)
    # The qualified semantic PASS for A neither erases nor authorizes B.
    wake("implementation", correct(ordinary, executor))
    wake("implementation-review", lambda *_: None)
    assert host.head == original
