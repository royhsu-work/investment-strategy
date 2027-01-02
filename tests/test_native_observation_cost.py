"""Each admitted Issue is observed once per decision, not across multiple wakes."""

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


def test_candidate_creation_does_not_cross_a_default_move_during_authorization() -> None:
    from dataclasses import replace

    from investment_strategy.scheduled_agent_effects import NativeWorkWriter
    from tests.test_native_work_writer import BASE, HEAD, CandidateRepository

    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected
    repo.branch = HEAD

    def authorize(*args: object) -> bool:
        repo.gov = replace(repo.gov, revision="f" * 40)
        return True

    writer = NativeWorkWriter(repo, repo.execute, authorize)
    result = writer.candidate_pr(selected, head=HEAD, base=BASE, title="New", body="Refs #1")
    assert result.status in ("unknown", "held")
    assert repo.pr is None and not repo.calls


def test_new_direct_human_input_during_review_authorization_holds_effect() -> None:
    from investment_strategy.native_review_work import ReviewSource, persist_review
    from investment_strategy.scheduled_agent_effects import NativeWorkWriter
    from tests.test_native_current_work import blocker

    host = RealGitDelivery()
    reader = host.reader()
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "openspec-review"
    assert selected.head and selected.base and selected.pr_number

    def authorize(*args: object) -> bool:
        human = dict(
            blocker(1, 601, "Please reconsider the approved scope before persisting PASS.")
        )
        human["performed_via_github_app"] = None
        host.declarations[1] = (*host.comments(1), human)
        return True

    review = ReviewSource(
        0,
        "Reviewed current proposal",
        "author",
        "reviewer",
        1,
        selected.pr_number,
        "candidate",
        selected.base,
        selected.head,
        "semantic",
        "PASS",
    )
    result = persist_review(
        NativeWorkWriter(reader, host.execute, authorize),
        selected,
        review,
        author_source="author",
        reviewer_source="reviewer",
    )
    assert result.status in ("unknown", "held")
    assert not host.calls
