"""Exact source reuse across the public normal wake, not across wakes."""

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    manual_wake,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult, WorkSelection
from tests.test_native_current_work import blocker
from tests.test_native_delivery_current import RealGitDelivery
from tests.test_native_review_current import Host


def test_public_wake_reuses_exact_source_and_object_but_not_mutable_facts() -> None:
    host = Host()
    captured: list[ConnectorCurrentReader] = []
    source_url = host.src + host.base + "/AGENTS.md"
    object_path = "/git/commits/" + host.head
    object_url = host.root + object_path

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected and isinstance(writer.reader, ConnectorCurrentReader)
        reader = writer.reader
        captured.append(reader)
        counts = [host.native_reads.count(url) for url in (source_url, object_url)]
        assert all(count > 0 for count in counts)
        reader.read_source(host.base, "AGENTS.md")
        reader.read_object(object_path)
        assert [host.native_reads.count(url) for url in (source_url, object_url)] == counts

        assert not reader.comments(2)
        host.declarations[2] = (blocker(2, 99, "Blocked by: #1"),)
        assert reader.comments(2) == host.declarations[2]
        host.base = host.head
        assert reader.governance().revision == host.head

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: False,
        perform=perform,
        review_sources=host.source,
    )
    assert len(captured) == 1 and not host.calls
    # A retained reader cannot carry the previous invocation's exact facts.
    reader = captured[0]
    counts = [host.native_reads.count(url) for url in (source_url, object_url)]
    reader.read_source(source_url.removeprefix(host.src).split("/")[0], "AGENTS.md")
    reader.read_object(object_path)
    assert [host.native_reads.count(url) for url in (source_url, object_url)] == [
        count + 1 for count in counts
    ]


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


def test_existing_writer_fault_boundary_returns_unknown_without_writes() -> None:
    from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
    from tests.test_native_work_writer import BASE, HEAD, CandidateRepository

    for error in (OSError, ValueError):
        repo = CandidateRepository()
        selected = manual_wake("wake", repo).selected
        assert selected
        repo.branch = HEAD

        def failure(*args: object, error: type[Exception] = error, **kwargs: object) -> None:
            raise error("Temporary or malformed evidence")

        repo.evidence = failure  # type: ignore[method-assign, assignment]
        result = NativeWorkWriter(repo, repo.execute, lambda *_: True).candidate_pr(
            selected, head=HEAD, base=BASE, title="New", body="Refs #1"
        )
        assert result.status == "unknown" and not repo.calls


def test_review_boundary_ignores_transport_changes_but_not_input_identity() -> None:
    from investment_strategy.native_review_work import ReviewSource, persist_review

    for change, allowed in (
        ("reaction", True),
        ("profile", True),
        ("reordered", True),
        ("body", False),
        ("actor", False),
        ("actor_null", False),
        ("actor_missing_login", False),
        ("deleted", False),
        ("duplicate", False),
        ("timestamp", False),
        ("association", False),
        ("issue", False),
        ("missing_provenance", False),
        ("malformed_provenance", False),
        ("app_provenance", False),
        ("new_possible_direct", False),
    ):
        host = RealGitDelivery()
        reader = host.reader()
        human = dict(blocker(1, 601, "Already dispositioned relevant Human input."))
        human.update(performed_via_github_app=None, reactions={"total_count": 0})
        second = dict(blocker(1, 602, "Already dispositioned earlier input."))
        second["performed_via_github_app"] = None
        host.declarations[1] = (human, second)
        selected = manual_wake("wake", reader).selected
        assert selected and selected.skill == "openspec-review"
        assert selected.base and selected.head and selected.pr_number

        def authorize(
            *args: object,
            reader: ConnectorCurrentReader = reader,
            human: Native = human,
            second: Native = second,
            change: str = change,
            host: RealGitDelivery = host,
        ) -> bool:
            # The trusted host has observed and dispositioned the original
            # exact input. Simulate changes after that current decision.
            current = reader.comments(1)
            assert current == (human, second)
            changed = dict(human)
            if change == "reaction":
                changed["reactions"] = {"total_count": 1}
            elif change == "profile":
                changed["user"] = {"login": "royhsu-work", "avatar_url": "new"}
            elif change == "body":
                changed["body"] = "Materially changed Human input."
            elif change == "actor":
                changed["user"] = {"login": "different-user"}
            elif change == "actor_null":
                changed["user"] = None
            elif change == "actor_missing_login":
                changed["user"] = {}
            elif change == "timestamp":
                changed["updated_at"] = "2026-01-03T00:00:00Z"
            elif change == "association":
                changed["author_association"] = "MEMBER"
            elif change == "issue":
                changed["issue_url"] = host.root + "/issues/2"
            elif change == "missing_provenance":
                changed.pop("performed_via_github_app")
            elif change == "malformed_provenance":
                changed["performed_via_github_app"] = {}
            elif change == "app_provenance":
                changed["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
            updated: tuple[Native, ...] = (changed, second)
            if change == "reordered":
                updated = (second, changed)
            elif change == "deleted":
                updated = (second,)
            elif change == "duplicate":
                updated = (changed, changed, second)
            elif change == "new_possible_direct":
                third = dict(blocker(1, 603, "New input of uncertain direct provenance."))
                third.pop("performed_via_github_app")
                updated = (*updated, third)
            host.declarations[1] = updated
            return True

        report = ReviewSource(
            0,
            "Independent scope assessment",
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
            report,
            author_source="author",
            reviewer_source="reviewer",
        )
        if allowed:
            assert result.status == "observed", (change, result)
            assert [op for op, _ in host.calls] == ["add_comment_to_issue"]
        else:
            assert result.status in ("held", "unknown"), (change, result)
            assert not host.calls, change


def test_review_boundary_leaves_stable_ambiguous_history_to_semantic_authority() -> None:
    from datetime import datetime

    from investment_strategy.human_authority import (
        decision_comment_from_raw,
        evaluate_human_input_freshness,
    )
    from investment_strategy.native_review_work import ReviewSource, persist_review

    failures = []
    relied_at = datetime.fromisoformat("2026-01-01T00:00:00+00:00")
    for ambiguity, authorized in (
        ("null_user", True),
        ("missing_login", True),
        ("empty_app_slug", True),
        ("missing_app", True),
        ("missing_app", False),
        ("null_user", False),
    ):
        host = RealGitDelivery()
        reader = host.reader()
        old = dict(blocker(1, 601, "Historical input predating the relied-upon evidence."))
        timestamp = "2025-12-01T00:00:00Z" if authorized else "2026-01-02T00:00:00Z"
        old.update(
            created_at=timestamp,
            updated_at=timestamp,
            performed_via_github_app=None,
        )
        if ambiguity == "null_user":
            old["user"] = None
        elif ambiguity == "missing_login":
            old["user"] = {}
        elif ambiguity == "empty_app_slug":
            old["performed_via_github_app"] = {"slug": "", "id": 99}
        else:
            old.pop("performed_via_github_app")
        host.declarations[1] = (old,)
        selected = manual_wake("wake", reader).selected
        assert selected and selected.skill == "openspec-review"
        assert selected.base and selected.head and selected.pr_number
        called: list[bool] = []

        def authorize(
            *args: object,
            reader: ConnectorCurrentReader = reader,
            old: Native = old,
            called: list[bool] = called,
        ) -> bool:
            # This host explicitly observes/dispositions the exact old input.
            # An unresolved source has no authority solely from being stable.
            current = reader.comments(1)
            assert current == (old,)
            called.append(True)
            relevant = tuple(
                raw
                for raw in current
                if datetime.fromisoformat(str(raw["created_at"]).replace("Z", "+00:00")) > relied_at
            )
            try:
                qualified = tuple(decision_comment_from_raw(raw) for raw in relevant)
            except ValueError:
                return False
            return evaluate_human_input_freshness(
                comments=qualified, relied_upon_at=relied_at, dispositions=()
            ).clear

        report = ReviewSource(
            0,
            "Independent current assessment of post-2025 evidence",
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
            report,
            author_source="author",
            reviewer_source="reviewer",
        )
        expected = "observed" if authorized else "held"
        expected_writes = 1 if authorized else 0
        if (result.status, len(host.calls), called) != (expected, expected_writes, [True]):
            failures.append((ambiguity, authorized, result.status, len(host.calls), called))
    assert not failures, failures


def test_selector_reuses_current_comments_and_pinned_governance() -> None:
    host = Host()
    result = manual_wake("wake", host.reader())
    assert result.selected and result.selected.skill == "openspec-review"
    assert host.native_reads.count(host.root + "/issues/1/comments?per_page=100&page=1") == 1
    assert host.native_reads.count(host.root + "/issues/2/comments?per_page=100&page=1") == 1
    # Initial pin and final skill pin remain independent.
    assert host.native_reads.count(host.root + "/git/ref/heads/main") == 2


def test_writer_consumes_current_comments_without_reconstructing_gate_log() -> None:
    from investment_strategy.native_review_work import ReviewSource, persist_review

    host = Host()
    report = ReviewSource(
        0,
        "Reviewed current proposal",
        "author",
        "reviewer",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    strict_log = host.root + "/actions/jobs/91/logs"
    strict_run = host.root + "/actions/runs?"
    outcomes: list[str] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
        outcomes.append(
            persist_review(
                writer, wake.selected, report, author_source="author", reviewer_source="reviewer"
            ).status
        )

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: True,
        perform=perform,
        review_sources=host.source,
    )
    assert outcomes == ["observed"] and len(host.calls) == 1
    assert host.native_reads.count(strict_log) == 1
    # The applicable run is freshly observed; prior log is not routing authority.
    assert sum(url.startswith(strict_run) for url in host.native_reads) >= 2


def test_host_and_reader_consume_one_current_comment_observation() -> None:
    host = Host()

    def qualify(row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        number = row["number"]
        assert isinstance(number, int)
        reader.comments(number)
        return host.assess(row, reader)

    reader = ConnectorCurrentReader(
        "royhsu-work/investment-strategy",
        host.base,
        host.get,
        qualify,
        lambda _: False,
        review_sources=host.source,
    )
    assert manual_wake("wake", reader).selected
    path = host.root + "/issues/1/comments?per_page=100&page=1"
    assert host.native_reads.count(path) == 1
    # This is a later, independent observation, not the qualification snapshot.
    host.declarations[1] = (blocker(1, 8, "Blocked by: #2"),)
    assert reader.comments(1) == host.declarations[1]
    assert host.native_reads.count(path) == 2


def test_review_does_not_publish_after_exact_candidate_moves_during_authority() -> None:
    from investment_strategy.native_review_work import ReviewSource, persist_review

    host = Host()
    report = ReviewSource(
        0,
        "Exact independent review",
        "author",
        "reviewer",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )

    def authorize(*_args: object) -> bool:
        host.head = host.data["fixed"]["sha"]
        return True

    outcomes: list[str] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
        outcomes.append(
            persist_review(
                writer, wake.selected, report, author_source="author", reviewer_source="reviewer"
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
    )
    assert outcomes and outcomes[0] in ("held", "unknown") and not host.calls


def test_exact_gate_proof_does_not_skip_new_attempt_or_job_identity() -> None:
    from investment_strategy.native_review_work import current_quality_attempt
    from investment_strategy.scheduled_agent_validation_resource import (
        current_native_strict_attempt,
    )

    class Rerun(Host):
        rerun = False

        def read_native(self, path: str) -> object:
            if self.rerun and path in ("/actions/jobs/191/logs", "/actions/jobs/201/logs"):
                return "unqualified new attempt"
            actual = super().read_native(path.replace("/attempts/2", "/attempts/1"))
            if self.rerun and isinstance(actual, dict):
                if path.startswith("/actions/workflows/"):
                    actual["workflow_runs"][0]["run_attempt"] = 2
                if "/attempts/2" in path:
                    if "/jobs" in path:
                        actual["jobs"][0]["run_attempt"] = 2
                        actual["jobs"][0]["id"] += 100
                    else:
                        actual["run_attempt"] = 2
            return actual

    host = Rerun()
    reader = host.reader()
    strict_log = host.root + "/actions/jobs/91/logs"
    quality_log = host.root + "/actions/jobs/101/logs"
    with reader.exact_reads():
        for _ in range(2):
            quality = current_quality_attempt(
                reader, base=host.base, head=host.head, branch="agent/candidate"
            )
            assert quality is not None and quality.gate_verdict is True
            strict = current_native_strict_attempt(
                reader,
                repository=reader.repository,
                base=host.base,
                head=host.head,
                branch="agent/candidate",
                proofs=reader.gate_proofs,
            )
            assert strict is True
        assert host.native_reads.count(strict_log) == host.native_reads.count(quality_log) == 1
        host.rerun = True
        quality = current_quality_attempt(
            reader, base=host.base, head=host.head, branch="agent/candidate"
        )
        assert quality is not None and quality.gate_verdict is None
        strict = current_native_strict_attempt(
            reader,
            repository=reader.repository,
            base=host.base,
            head=host.head,
            branch="agent/candidate",
            proofs=reader.gate_proofs,
        )
        assert strict is None
        assert host.native_reads.count(host.root + "/actions/jobs/191/logs") == 1
        assert host.native_reads.count(host.root + "/actions/jobs/201/logs") == 1


def test_ready_authorizer_retains_complete_review_and_fresh_gate_projection() -> None:
    from tests.test_native_review_current import _current_review_host

    for changed in ("unchanged", "pending-attempt", "review-removed"):
        host, _ = _current_review_host()
        host.calls.clear()  # Native fixture setup, not this request.
        host.draft = True
        observed: list[CurrentEvidence] = []
        outcomes: list[str] = []

        def authorize(
            selected: WorkSelection,
            row: Native,
            facts: CurrentEvidence,
            operation: str,
            data: Native,
            *,
            host: Host = host,
            observed: list[CurrentEvidence] = observed,
        ) -> bool:
            assert selected.skill == "implementation" and row["number"] == 1
            assert operation == "mark_pull_request_ready_for_review"
            assert data["head"] == host.head
            observed.append(facts)
            return (
                facts.semantic_review_pass is True
                and facts.independent_review_pass is True
                and facts.exact_checks_pass is True
            )

        def perform(
            wake: WakeResult,
            writer: NativeWorkWriter,
            *,
            changed: str = changed,
            host: Host = host,
            outcomes: list[str] = outcomes,
        ) -> None:
            assert wake.selected and wake.selected.skill == "implementation"
            if changed == "pending-attempt":
                host.quality = "pending"
            elif changed == "review-removed":
                removed = host.reviews[-1].comment_id
                host.declarations[1] = tuple(
                    comment for comment in host.comments(1) if comment["id"] != removed
                )
            outcomes.append(
                writer.ready_candidate(
                    wake.selected, pr_number=503, head=host.head, base=host.base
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
        )
        assert len(observed) == len(outcomes) == 1
        facts = observed[0]
        assert facts.semantic_review_pass is True and facts.review_context is not None
        if changed == "unchanged":
            assert facts.independent_review_pass is True and facts.exact_checks_pass is True
            assert outcomes == ["observed"] and len(host.calls) == 1
        elif changed == "pending-attempt":
            assert facts.exact_checks_pass is None and facts.verification_pending is True
            assert outcomes == ["held"] and not host.calls
        else:
            assert facts.independent_review_pass is False
            assert outcomes == ["held"] and not host.calls
