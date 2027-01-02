"""Shared current native decision observations, not mutable cross-boundary state."""

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake, run_normal_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult, WorkSelection
from tests.test_native_review_current import _current_review_host


def test_current_review_requires_one_complete_native_gate_inventory() -> None:
    host, _ = _current_review_host()
    host.draft = True
    base_method = host.read_native

    def read_native(path: str) -> object:
        if path.startswith("/actions/runs?"):
            rows = [
                base_method("/actions/runs/90/attempts/1"),
                base_method("/actions/runs/100/attempts/1"),
            ]
            return {"total_count": 2, "workflow_runs": rows}
        return base_method(path)

    host.read_native = read_native  # type: ignore[method-assign]
    result = manual_wake("wake", host.reader())
    assert result.selected and result.selected.skill == "implementation"
    assert sum("/actions/runs?" in url for url in host.native_reads) == 1
    assert not any("/actions/workflows/" in url for url in host.native_reads)
    assert not any(url.endswith("/attempts/1") for url in host.native_reads)


def test_held_current_attempt_cannot_inherit_prior_valid_inventory() -> None:
    host, _ = _current_review_host()
    host.draft = True
    prior = host.read_native
    observations: list[CurrentEvidence] = []
    outcomes: list[str] = []

    def read_native(path: str) -> object:
        if path.startswith("/actions/runs?"):
            rows = [prior("/actions/runs/90/attempts/1"), prior("/actions/runs/100/attempts/1")]
            return {"total_count": 2, "workflow_runs": rows}
        return prior(path)

    host.read_native = read_native  # type: ignore[method-assign]

    def authorize(
        selected: WorkSelection, row: Native, facts: CurrentEvidence, operation: str, data: Native
    ) -> bool:
        assert selected.skill == "implementation" and row["number"] == 1
        assert operation == "mark_pull_request_ready_for_review" and data["head"] == host.head
        observations.append(facts)
        return facts.exact_checks_pass is True

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
        host.quality = "pending"
        outcomes.append(
            writer.ready_candidate(
                wake.selected, pr_number=503, head=host.head, base=host.base
            ).status
        )

    host.calls.clear()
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
    assert outcomes == ["held"] and not host.calls
    assert len(observations) == 1 and observations[0].verification_pending is True
    assert sum("/actions/runs?" in url for url in host.native_reads) >= 2


def test_selected_work_does_not_invoke_unrelated_idle_policy() -> None:
    host, _ = _current_review_host()
    called: list[str] = []

    def idle(source: str) -> bool:
        called.append(source)
        return False

    run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=idle,
        authorize=lambda *_: True,
        perform=lambda _wake, _writer: None,
        review_sources=host.source,
    )
    assert not called


def test_equal_exact_native_blob_is_one_source_acquisition_not_path_cache() -> None:
    host, _ = _current_review_host()
    reader = host.reader()
    path = ".github/workflows/quality.yml"
    with reader.exact_reads():
        for revision in (host.base, host.head):
            commit = reader.read_object(f"/git/commits/{revision}")
            tree = commit["tree"]
            assert isinstance(tree, dict)
            reader.read_object(f"/git/trees/{tree['sha']}?recursive=1")
        left = reader.read_source(host.base, path)
        right = reader.read_source(host.head, path)
        assert left == right
        assert sum(url.endswith("/" + path) for url in host.native_reads) == 1


def test_ready_rechecks_gate_when_opaque_authorizer_changes_current_attempt() -> None:
    host, _ = _current_review_host()
    host.draft = True
    host.calls.clear()
    outcomes: list[str] = []

    def authorize(
        selected: WorkSelection, row: Native, facts: CurrentEvidence, operation: str, data: Native
    ) -> bool:
        assert selected.skill == "implementation" and row["number"] == 1
        assert operation == "mark_pull_request_ready_for_review" and facts.exact_checks_pass is True
        # The previous complete PASS is not current after this opaque callback.
        host.quality = "pending"
        return True

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected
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
    assert outcomes == ["held"] and not host.calls
