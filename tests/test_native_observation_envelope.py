"""Shared current native decision observations, not mutable cross-boundary state."""

from collections.abc import Callable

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


def test_gate_inventory_paginates_complete_and_holds_truncated_population() -> None:
    for complete in (True, False):
        host, _ = _current_review_host()
        host.draft = True
        prior = host.read_native
        strict = prior("/actions/runs/90/attempts/1")
        quality = prior("/actions/runs/100/attempts/1")
        assert isinstance(strict, dict) and isinstance(quality, dict)
        others = [
            dict(strict, id=1000 + n, path=f".github/workflows/other-{n}.yml") for n in range(99)
        ]

        def read_native(
            path: str,
            *,
            complete: bool = complete,
            prior: Callable[[str], object] = prior,
            strict: dict[str, object] = strict,
            quality: dict[str, object] = quality,
            others: list[dict[str, object]] = others,
        ) -> object:
            if path.startswith("/actions/runs?"):
                if path.endswith("page=1"):
                    return {
                        "total_count": 101,
                        "workflow_runs": [strict, *others[: 99 if complete else 98]],
                    }
                return {"total_count": 101, "workflow_runs": [quality]}
            return prior(path)

        host.read_native = read_native  # type: ignore[method-assign]
        result = manual_wake("wake", host.reader())
        if complete:
            assert result.selected and result.selected.issue_number == 1
            assert result.selected.skill == "implementation"
        else:
            assert result.selected is None or result.selected.issue_number != 1
        assert sum("/actions/runs?" in url for url in host.native_reads) == (2 if complete else 1)


def test_matching_ref_prefix_only_never_becomes_exact_presence_and_malformed_wide_falls_back() -> (
    None
):
    from investment_strategy.scheduled_agent_effects import observe_native_branch

    host, _ = _current_review_host()
    prior = host.read_native
    exact = {"ref": "refs/heads/agent/candidate", "object": {"sha": host.head, "type": "commit"}}
    mode = "prefix"

    def read_native(path: str) -> object:
        if path == "/git/matching-refs/heads/":
            return [exact, exact]  # contradictory wide inventory
        if path == "/git/matching-refs/heads/agent/candidate":
            if mode == "prefix":
                return [dict(exact, ref="refs/heads/agent/candidate-lookalike")]
            return [exact]
        return prior(path)

    host.read_native = read_native  # type: ignore[method-assign]
    reader = host.reader()
    assert observe_native_branch(reader, "agent/candidate") is None
    assert sum("/git/matching-refs/" in url for url in host.native_reads) == 1
    mode = "fallback"
    with reader.observation_reads(combine_refs=True):
        assert observe_native_branch(reader, "agent/candidate") == host.head
    assert sum("/git/matching-refs/" in url for url in host.native_reads) == 3


def test_shared_empty_exact_proof_context_never_carries_current_attempt_between_wakes() -> None:
    from investment_strategy.scheduled_agent_work_mode_wake import ExactNativeEvidence
    from tests.test_native_current_work import REPO

    host, _ = _current_review_host()
    host.draft = True
    evidence = ExactNativeEvidence(REPO)
    first = run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: False,
        perform=lambda _wake, _writer: None,
        review_sources=host.source,
        exact_evidence=evidence,
    )
    assert first.selected and first.selected.issue_number == 1
    host.quality = "pending"
    second = run_normal_wake(
        "wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: False,
        perform=lambda _wake, _writer: None,
        review_sources=host.source,
        exact_evidence=evidence,
    )
    assert second.selected is None or second.selected.issue_number != 1
    assert sum("/actions/runs?" in url for url in host.native_reads) == 2
    assert host.native_reads.count(host.root + "/actions/jobs/101/logs") == 1


def test_verified_native_tree_rejects_contradictory_source_bytes() -> None:
    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorReadUnavailable

    host, _ = _current_review_host()
    path = ".github/workflows/quality.yml"
    prior = host.get

    def get(url: str) -> Native:
        if url.endswith("/" + path):
            return {"isError": False, "structuredContent": {"url": url, "content": "contradictory"}}
        return prior(url)

    host.get = get  # type: ignore[method-assign]
    reader = host.reader()
    with reader.exact_reads():
        commit = reader.read_object(f"/git/commits/{host.base}")
        tree = commit["tree"]
        assert isinstance(tree, dict)
        reader.read_object(f"/git/trees/{tree['sha']}?recursive=1")
        with pytest.raises(ConnectorReadUnavailable):
            reader.read_source(host.base, path)
