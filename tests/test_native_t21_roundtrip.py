"""Native-shaped selected host roundtrip, not actual hosted provenance."""

import json
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from typing import Any

from investment_strategy import native_review_work as review
from investment_strategy.native_review_work import CorrectionSource, ReviewSource
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import Native, WakeResult, WorkSelection
from tests.test_native_review_current import _current_review_host


def _execution(name: str) -> str:
    provenance = {"execution": name}
    raw = json.dumps(provenance, sort_keys=True, separators=(",", ":")).encode()
    return "host-execution-sha256:" + sha256(raw).hexdigest()


def test_selected_native_typed_review_and_correction_roundtrip() -> None:
    host, prior = _current_review_host()
    host.reviews = host.reviews[:1]
    author = _execution("original-author")
    reviewer = _execution("independent-reviewer")
    corrector = _execution("selected-correction")
    reviews: list[ReviewSource] = []
    corrections: list[CorrectionSource] = []
    api = vars(review)
    finding_type = api.get("Finding")
    # The old producer can represent the same two semantic claims only as
    # coarse prose. Exercise its actual native carrier, not an import failure.
    findings: tuple[Any, ...] = ("A: preserve value", "B: preserve negative value")
    if finding_type is not None:
        a = finding_type("A", "Same value", "Unproven", "src/sample.py", "Show A", "implementation")
        b = replace(a, criterion="B", closure="Show B")
        findings = (a, b)

    def native_body(identity: int) -> str:
        row = next(item for item in host.comments(1) if item["id"] == identity)
        body = row["body"]
        assert isinstance(body, str)
        return body

    def source(
        row: Native, reader: ConnectorCurrentReader
    ) -> tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]:
        if not reviews:
            return host.reviews, ()
        decode_review = api["decode_review"]
        decode_correction = api["decode_correction"]
        recovered: list[ReviewSource] = []
        recovered_corrections: list[CorrectionSource] = []
        for record in reviews:
            decoded = decode_review(
                native_body(record.comment_id),
                comment_id=record.comment_id,
                author_source=author,
                reviewer_source=reviewer,
            )
            assert decoded == record
            recovered.append(decoded)
        for correction in corrections:
            decoded_correction = decode_correction(
                native_body(correction.comment_id),
                comment_id=correction.comment_id,
                author_source=corrector,
            )
            assert decoded_correction == correction
            recovered_corrections.append(decoded_correction)
        return host.reviews + tuple(recovered), tuple(recovered_corrections)

    def wake(skill: str, callback: Callable[[WorkSelection, NativeWorkWriter], None]) -> None:
        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected and wake.selected.skill == skill
            callback(wake.selected, writer)

        result = run_normal_wake(
            "manual",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=source,
            perform=perform,
        )
        assert result.selected and result.selected.skill == skill

    def post_review(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        report = replace(
            prior,
            comment_id=0,
            verdict="FINDINGS",
            findings=findings,
            author_source=author,
            reviewer_source=reviewer,
        )
        producer = api["persist_review"]
        if finding_type is None:
            posted = producer(writer, selected, report)
        else:
            for malformed in (
                replace(report, reviewer_source="worker-self-report"),
                replace(report, findings=(findings[0], findings[0])),
                replace(report, findings=(replace(findings[0], subject="semantic"),)),
                replace(report, issue=2),
            ):
                assert (
                    producer(
                        writer, selected, malformed, author_source=author, reviewer_source=reviewer
                    ).status
                    == "held"
                )
            posted = producer(
                writer, selected, report, author_source=author, reviewer_source=reviewer
            )
        assert posted.status == "observed" and isinstance(posted.identity, int)
        actual_body = native_body(posted.identity)
        assert actual_body == report.body
        items = json.loads(actual_body)["findings"]
        assert all(isinstance(item, dict) and isinstance(item.get("key"), str) for item in items), (
            "actual persisted review must have two individually addressable typed findings"
        )
        assert len(items) == 2 and items[0]["key"] != items[1]["key"]
        decode_review = api["decode_review"]
        assert (
            decode_review(
                actual_body,
                comment_id=posted.identity,
                author_source=author,
                reviewer_source="forged",
            )
            is None
        )
        malformed = replace(report, issue=True)
        assert (
            decode_review(
                malformed.body,
                comment_id=posted.identity,
                author_source=author,
                reviewer_source=reviewer,
            )
            is None
        )
        reviews.append(replace(report, comment_id=posted.identity))

    wake("implementation-review", post_review)

    def post_correction(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        keys = tuple(item.key for item in findings)
        constructor = api["CorrectionSource"]
        correction = constructor(
            0,
            "Evidence for A and B",
            reviews[0].comment_id,
            1,
            503,
            "candidate",
            host.head,
            keys,
            "implementation",
            "counterevidence",
            corrector,
        )
        producer = api["persist_correction"]
        for malformed in (
            replace(correction, finding_keys=("0" * 64,)),
            replace(correction, finding_keys=(keys[0], keys[0])),
            replace(correction, phase="semantic"),
            replace(correction, issue=2),
            replace(correction, author_source="worker-self-report"),
        ):
            assert producer(writer, selected, malformed, author_source=corrector).status == "held"
        posted = producer(writer, selected, correction, author_source=corrector)
        assert posted.status == "observed" and isinstance(posted.identity, int)
        body = native_body(posted.identity)
        assert body == correction.body and json.loads(body)["finding_keys"] == list(keys)
        decoder = api["decode_correction"]
        for malformed in (
            replace(correction, finding_comment_id=True),
            replace(correction, revision="not-a-sha"),
        ):
            assert (
                decoder(malformed.body, comment_id=posted.identity, author_source=corrector) is None
            )
        corrections.append(replace(correction, comment_id=posted.identity))

    original = host.head
    wake("implementation", post_correction)
    wake("implementation-review", lambda *_: None)
    assert host.head == original
    assert len(reviews) == 1 and len(corrections) == 1


def test_same_head_partial_corrections_preserve_unanswered_findings() -> None:
    host, prior = _current_review_host()
    host.reviews = host.reviews[:1]
    author = _execution("original-implementation")
    reviewer = _execution("independent-assessment")
    corrector = _execution("same-head-corrector")
    a = review.Finding(
        "A", "Correct value", "Unproven", "src/sample.py", "Show A", "implementation"
    )
    b = replace(a, criterion="B", closure="Show B")
    advisory = replace(a, criterion="C", blocking=False)

    def wake(skill: str, callback: Callable[[WorkSelection, NativeWorkWriter], None]) -> None:
        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected is not None and wake.selected.skill == skill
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

    def post_review(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        report = replace(
            prior,
            comment_id=0,
            verdict="FINDINGS",
            findings=(a, b, advisory),
            author_source=author,
            reviewer_source=reviewer,
        )
        posted = review.persist_review(
            writer, selected, report, author_source=author, reviewer_source=reviewer
        )
        assert posted.status == "observed" and isinstance(posted.identity, int)
        host.reviews += (replace(report, comment_id=posted.identity),)

    def correct(item: review.Finding) -> Callable[[WorkSelection, NativeWorkWriter], None]:
        def callback(selected: WorkSelection, writer: NativeWorkWriter) -> None:
            correction = CorrectionSource(
                0,
                f"Exact same-head counterevidence for {item.criterion}",
                host.reviews[-1].comment_id,
                1,
                503,
                "candidate",
                host.head,
                (item.key,),
                "implementation",
                "counterevidence",
                corrector,
            )
            posted = review.persist_correction(
                writer, selected, correction, author_source=corrector
            )
            assert posted.status == "observed" and isinstance(posted.identity, int)
            host.corrections += (replace(correction, comment_id=posted.identity),)

        return callback

    original = host.head
    wake("implementation-review", post_review)
    wake("implementation", correct(a))
    # B is still unanswered; A's correction cannot dispose of it.
    wake("implementation", correct(b))
    assert host.head == original
    # The two individually bound corrections now permit independent assessment,
    # not another author correction, a dummy commit, or independent PASS.
    wake("implementation-review", lambda *_: None)
    assert host.head == original
