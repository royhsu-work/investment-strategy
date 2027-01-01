"""Controlled native service, exact local Git source, real public wake entry."""

from collections.abc import Callable
from pathlib import Path

import pytest

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult
from tests.test_native_current_work import issue
from tests.test_native_review_current import Host
from tests.test_native_work_writer import NativeRepository

SOURCE = "repo:canonical-idle-admission"
SECOND = "repo:canonical-idle-recovery"
SPEC = "openspec/specs/scheduled-agent-workflow/spec.md"
BASE = "250de456059f45002eeafab55a886b87f07cd39d"


def body(source: str) -> str:
    return f"Change: unset\nSource: {source}\nObserved default: {BASE}\nBounded idle research"


class IdleHost(Host):
    """Native issue effects and source-bound, controlled host assessment."""

    def __init__(self) -> None:
        super().__init__()
        self.base = BASE
        self.rows = ()
        self.allowed = {SOURCE, SECOND}
        self.closed_equivalent: dict[str, int] = {}
        self.pending: dict[str, object] | None = None
        self.hide_postcondition = False
        self.busy = False
        self.blocked = False
        self.incomplete_enumeration = False
        self.transient_enumeration = False

    def read_native(self, path: str) -> object:
        if path.startswith("/issues?"):
            return [row for row in self.rows if "state=all" in path or row["state"] == "open"]
        if path.startswith("/issues/") and "/comments?" not in path:
            return self.issue(int(path.split("/")[2]))
        return super().read_native(path)

    def get(self, url: str) -> Native:
        if self.hide_postcondition and "/issues?state=open&per_page=" in url:
            self.native_reads.append(url)
            return {"isError": True, "status": 404, "body": "fixture unavailable"}
        if "/issues?state=open&sort=" in url and (
            self.incomplete_enumeration or self.transient_enumeration
        ):
            self.native_reads.append(url)
            self.transient_enumeration = False
            return {
                "isError": True,
                "status": 503,
                "body": "service unavailable",
                "headers": {"X-GitHub-Request-Id": "fixture:503"},
            }
        if url.startswith(self.src):
            self.native_reads.append(url)
            revision, path = url.removeprefix(self.src).split("/", 1)
            assert revision == self.base
            value = (Path(__file__).parents[1] / path).read_text()
            return {"isError": False, "structuredContent": {"url": url, "content": value}}
        return super().get(url)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row.get("performed_via_github_app") is None:
            return CurrentEvidence(
                True, f"issue:{row['number']}", None, human_decision_clear=not self.blocked
            )
        source = str(row["body"]).splitlines()[1].removeprefix("Source: ")
        actual = reader.read_source(self.base, SPEC)
        qualified = (
            source in self.allowed and "Current work admission requires qualified scope" in actual
        )
        return CurrentEvidence(qualified, source, None, repository_source_qualified=qualified)

    def idle_authority(self, wake: WakeResult, source: str, data: Native) -> bool:
        # Controlled host has independent evidence of its qualification and
        # affected-source exclusion, not a production locking guarantee.
        prior_number = self.closed_equivalent.get(source)
        if prior_number is not None:
            prior = self.issue(prior_number)
            # Independently known bounded prior admission; changed title is irrelevant.
            assert prior and prior["state"] == "closed" and prior["body"] == body(source)
            return False
        return (
            wake.revision == self.base
            and source in self.allowed
            and not self.busy
            and data["body"] == body(source)
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if self.mode == "delayed":
            assert operation == "create_issue"
            self.calls.append((operation, args))
            self.pending = args
            return {"isError": True, "status": 503}
        if self.mode == "unavailable":
            result = NativeRepository.execute(self, operation, args)
            self.hide_postcondition = True
            return result
        return NativeRepository.execute(self, operation, args)

    def complete_delayed_effect(self) -> None:
        assert self.pending is not None
        created = issue(1)
        created.update(
            body=self.pending["body"],
            title=self.pending["title"],
            performed_via_github_app={"slug": "chatgpt-codex-connector"},
        )
        self.rows = (*self.rows, created)
        self.pending = None

    def wake(
        self, perform: Callable[[WakeResult, NativeWorkWriter], None], *, revision: str = BASE
    ) -> WakeResult:
        return run_normal_wake(
            "message does not select #999",
            source_revision=revision,
            get=self.get,
            execute=self.execute,
            qualify=self.assess,
            idle_policy=lambda governance: "Bounded idle discovery" in governance,
            authorize=lambda *_: False,
            authorize_idle_intake=self.idle_authority,
            perform=perform,
        )


def test_idle_admits_one_issue_read_back_then_separate_wake_selects_research() -> None:
    host = IdleHost()
    host.mode = "lost"

    def discover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.reason == "idle" and wake.selected is None
        assert wake.skill_context and "Explore" in wake.skill_context[1]
        result = writer.create_idle_intake(wake, source=SOURCE, title="Research", body=body(SOURCE))
        assert result.status == "observed" and result.identity == 1
        assert result.response and result.response["isError"] is True
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).identity
            == 1
        )

    host.wake(discover)
    assert len(host.rows) == len(host.calls) == 1
    assert host.rows[0]["body"] == body(SOURCE)
    assert sum("/issues?state=open&sort=" in url for url in host.native_reads) == 1
    selected = host.wake(lambda *_: None).selected
    assert selected and selected.issue_number == 1 and selected.skill == "openspec-explore"
    assert selected.source == SOURCE and selected.role == "lead"
    assert len(host.calls) == 1
    assert sum("/issues?state=open&sort=" in url for url in host.native_reads) == 2


@pytest.mark.parametrize("second", [SECOND, SOURCE])
def test_one_idle_wake_cannot_create_second_candidate_or_renamed_retry(second: str) -> None:
    host = IdleHost()

    def discover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == "observed"
        )
        result = writer.create_idle_intake(
            wake, source=second, title="Another title", body=body(second)
        )
        assert result.status in ("held", "unknown")

    host.wake(discover)
    assert len(host.calls) == len(host.rows) == 1


def test_ambiguous_post_does_not_replay_inside_wake_or_authorize_new_candidate() -> None:
    host = IdleHost()
    host.mode = "absent"  # controlled service knows POST did not persist; caller does not

    def attempt(wake: WakeResult, writer: NativeWorkWriter) -> None:
        first = writer.create_idle_intake(wake, source=SOURCE, title="Research", body=body(SOURCE))
        assert first.status == "unknown" and first.error_kind == "transient"
        assert first.response and first.response["status"] == 503
        second = writer.create_idle_intake(wake, source=SOURCE, title="Research", body=body(SOURCE))
        assert second.status == "unknown"

    host.wake(attempt)
    assert len(host.calls) == 1 and not host.rows

    def recover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        expected = "held" if host.busy else "observed"
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == expected
        )

    # Independently qualified host exclusion is withheld while a delayed
    # effect is possible, even though native collection looks empty.
    host.busy = True
    host.wake(recover)
    assert len(host.calls) == 1
    # A separately qualified proven missing effect and fresh authority.
    host.busy = False
    host.wake(recover)
    assert len(host.calls) == 2 and len(host.rows) == 1


@pytest.mark.parametrize("changed_title", [False, True])
def test_overlapping_wakes_observe_same_effect_without_duplicate(changed_title: bool) -> None:
    host = IdleHost()

    def inner(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.reason == "idle"
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == "observed"
        )

    def outer(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.reason == "idle"
        host.wake(inner)
        result = writer.create_idle_intake(
            wake,
            source=SOURCE,
            title="Renamed research" if changed_title else "Research",
            body=body(SOURCE),
        )
        assert result.status == ("unknown" if changed_title else "observed")
        if not changed_title:
            assert result.identity == 1

    host.wake(outer)
    assert len(host.calls) == len(host.rows) == 1
    assert sum("/issues?state=open&sort=" in url for url in host.native_reads) == 2


@pytest.mark.parametrize("condition", ["blocked", "incomplete", "stale"])
def test_no_idle_callback_for_blocked_incomplete_or_stale_source(condition: str) -> None:
    host = IdleHost()
    if condition == "blocked":
        host.rows = (issue(1),)
        host.blocked = True
    elif condition == "incomplete":
        host.incomplete_enumeration = True
    expected = "blocked" if condition == "blocked" else "incomplete"
    calls: list[WakeResult] = []
    assert (
        host.wake(
            lambda wake, _: calls.append(wake),
            revision="0" * 40 if condition == "stale" else BASE,
        ).reason
        == expected
    )
    assert not calls and not host.calls


def test_transient_enumeration_retry_then_actual_idle_and_unqualified_source_hold() -> None:
    host = IdleHost()
    host.transient_enumeration = True

    def discover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.reason == "idle"
        assert (
            writer.create_idle_intake(
                wake,
                source=SOURCE,
                title="Reserved commitment",
                body=body(SOURCE) + "\nHuman-reserved change in product scope",
            ).status
            == "held"
        )
        assert (
            writer.create_idle_intake(
                wake, source="repo:unqualified", title="Research", body=body("repo:unqualified")
            ).status
            == "held"
        )
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == "observed"
        )

    host.wake(discover)
    assert sum("/issues?state=open&sort=" in url for url in host.native_reads) == 2
    assert len(host.rows) == len(host.calls) == 1


def test_closed_equivalent_is_held_by_independent_host_source_qualification() -> None:
    host = IdleHost()
    previous = issue(4, closed=True)
    previous.update(
        body=body(SOURCE),
        title="Former research",
        performed_via_github_app={"slug": "chatgpt-codex-connector"},
    )
    host.rows = (previous,)
    host.closed_equivalent[SOURCE] = 4

    def discover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.reason == "idle"
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == "held"
        )

    host.wake(discover)
    assert len(host.rows) == 1 and not host.calls


@pytest.mark.parametrize("mode", ["delayed", "unavailable"])
def test_uncertain_effect_can_be_observed_later_without_resending(mode: str) -> None:
    host = IdleHost()
    host.mode = mode

    def discover(wake: WakeResult, writer: NativeWorkWriter) -> None:
        result = writer.create_idle_intake(wake, source=SOURCE, title="Research", body=body(SOURCE))
        assert result.status == "unknown"
        if mode == "delayed":
            host.complete_delayed_effect()
        else:
            host.hide_postcondition = False
        actual = writer.create_idle_intake(wake, source=SOURCE, title="Research", body=body(SOURCE))
        assert actual.status == "observed" and actual.identity == 1

    host.wake(discover)
    assert len(host.rows) == len(host.calls) == 1
    actual = host.wake(lambda *_: None).selected
    assert actual and actual.issue_number == 1


def test_overlapping_exact_reuse_does_not_open_second_idle_candidate() -> None:
    host = IdleHost()

    def inner(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert (
            writer.create_idle_intake(
                wake, source=SOURCE, title="Research", body=body(SOURCE)
            ).status
            == "observed"
        )

    def outer(wake: WakeResult, writer: NativeWorkWriter) -> None:
        host.wake(inner)
        inner(wake, writer)
        assert (
            writer.create_idle_intake(
                wake, source=SECOND, title="Different candidate", body=body(SECOND)
            ).status
            == "held"
        )

    host.wake(outer)
    assert len(host.calls) == len(host.rows) == 1
