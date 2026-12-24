"""Independent focused defect controls after exact 3b1d4e4e integration."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from tests.test_r9_historical_owner_recovery import (
    ARCHIVE,
    CHANGE,
    MAIN,
    PRIOR,
    REPAIR,
    REPAIR_MERGE,
    A,
    B,
    NativeStore,
    _raw_comment,
)


class FaultyNativeStore(NativeStore):
    """Perturb raw native observations, never an admission or effect predicate."""

    def __init__(self) -> None:
        super().__init__()
        self.changed_reads: dict[str, Any] = {}
        self.changed_semantic_path: str | None = None

    def read(self, repository: str, token: str, path: str, **kwargs: Any) -> Any:
        method = kwargs.get("method", "GET")
        if method == "GET" and path in self.changed_reads:
            self.reads.append(path)
            self.operations.append((method, path))
            return copy.deepcopy(self.changed_reads[path])
        return super().read(repository, token, path, **kwargs)

    def _tree(self, revision: str) -> dict[str, Any]:
        tree = super()._tree(revision)
        if revision == MAIN and self.changed_semantic_path:
            for blob in tree["tree"]:
                if blob["path"] == self.changed_semantic_path:
                    blob["sha"] = "f" * 40
        return tree


def _settle_b(
    store: FaultyNativeStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[str, Any]:
    event = store.marker(B)
    assert store.wake(event, monkeypatch, tmp_path) == 0
    assert len(store.results(B)) == 1
    return event


def _assert_no_new_effects(
    store: FaultyNativeStore,
    event: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    before = len(store.writes)
    store.wake(event, monkeypatch, tmp_path)
    assert store.writes[before:] == []


def test_extra_valid_b_marker_cannot_hide_behind_settled_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    _settle_b(store, monkeypatch, tmp_path)
    store.marker(B)  # fresh distinct marker, no proven admission/settlement lineage
    a = store.marker(A)
    _assert_no_new_effects(store, a, monkeypatch, tmp_path)


@pytest.mark.parametrize("fault", ["head", "correlation", "native-readback"])
def test_a_requires_b_exact_formal_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fault: str,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    _settle_b(store, monkeypatch, tmp_path)
    result = store.results(B)[0]
    if fault == "head":
        result["body"] = result["body"].replace(f"Revision: {ARCHIVE}", f"Revision: {'f' * 40}")
    elif fault == "correlation":
        result["body"] = result["body"].replace(f"application:{B}:", "application:333333:")
    else:
        store.changed_reads[f"issues/comments/{result['id']}"] = {
            **result,
            "body": result["body"].replace("ARCHIVE_READY", "BLOCKED"),
        }
    a = store.marker(A)
    _assert_no_new_effects(store, a, monkeypatch, tmp_path)


def test_unrelated_repair_head_not_deployed_despite_matching_blob_hashes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    store.changed_reads[f"git/commits/{REPAIR_MERGE}"] = {
        "sha": REPAIR_MERGE,
        "parents": [{"sha": "f" * 40}],
        "tree": {"sha": "d" * 40},
    }
    store.changed_reads[f"compare/{REPAIR}...{REPAIR_MERGE}"] = {
        "status": "diverged",
        "behind_by": 1,
        "ahead_by": 1,
        "base_commit": {"sha": REPAIR},
        "merge_base_commit": {"sha": "e" * 40},
    }
    store.changed_reads[f"compare/{REPAIR}...{MAIN}"] = {
        "status": "diverged",
        "behind_by": 1,
        "ahead_by": 1,
        "base_commit": {"sha": REPAIR},
        "merge_base_commit": {"sha": "e" * 40},
    }
    b = store.marker(B)
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)


@pytest.mark.parametrize(
    "fault", ["event-app-absent", "native-app-absent", "native-user-null", "native-type-null"]
)
def test_marker_missing_raw_actor_or_app_provenance_is_not_authority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fault: str,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    b = copy.deepcopy(store.marker(B))
    row = b["comment"]
    native = copy.deepcopy(store.native_comment(row["id"]))
    if fault == "event-app-absent":
        row.pop("performed_via_github_app")
    elif fault == "native-app-absent":
        native.pop("performed_via_github_app")
    elif fault == "native-user-null":
        native["user"] = None
    else:
        native["user"]["type"] = None
    store.changed_reads[f"issues/comments/{row['id']}"] = native
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)


def test_conflicting_duplicate_is_neither_missing_nor_settled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    b = _settle_b(store, monkeypatch, tmp_path)
    result = store.results(B)[0]
    duplicate = {
        **result,
        "id": result["id"] + 1,
        "body": result["body"].replace("Result: ARCHIVE_READY", "Result: BLOCKED"),
        "created_at": "2026-12-24T02:00:00Z",
        "updated_at": "2026-12-24T02:00:00Z",
    }
    store.comments.append(duplicate)
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)
    a = store.marker(A)
    _assert_no_new_effects(store, a, monkeypatch, tmp_path)


@pytest.mark.parametrize(
    "semantic_path",
    [
        f"openspec/changes/{CHANGE}/tasks.md",
        "openspec/specs/workflow/spec.md",
    ],
)
def test_changed_archive_semantic_input_holds_recovery(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    semantic_path: str,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    store.changed_semantic_path = semantic_path
    b = store.marker(B)
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)


def test_ordinary_multiple_accepted_owners_with_no_recovery_pair_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FaultyNativeStore()
    # Distinct ordinary accepted request with exactly the old immutable
    # no-recovery PR-create intent, no historical R9 marker/archive pair.
    store.comments = [row for row in store.comments if row["id"] in {7509876448, 7510136005}]
    store.requests = {PRIOR: store.requests[PRIOR]}
    store.route_events = store.route_events[:2]
    store.labels = ["action:review-archive"]
    new_req = 9100001000
    original = store.requests[PRIOR]
    store.requests[new_req] = {
        **original,
        "id": new_req,
        "created_at": "2026-12-24T00:01:00Z",
        "updated_at": "2026-12-24T00:01:00Z",
    }
    previous = store.native_comment(7509876448)
    store.comments.append(
        _raw_comment(
            {
                **previous,
                "id": 9100001001,
                "body": previous["body"].replace(
                    f"Request-Comment: {PRIOR}", f"Request-Comment: {new_req}"
                ),
                "created_at": "2026-12-24T00:02:00Z",
                "updated_at": "2026-12-24T00:02:00Z",
            },
            529,
            "github-actions",
        )
    )
    store.install(monkeypatch)
    assert store.selector().disposition != "AUTHORIZE"
    assert store.writes == []


def test_ordinary_causally_settled_multiple_owners_no_pair_select_normally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FaultyNativeStore()
    # Prior settled owner, native Reviewer PASS and rejected merge legally
    # lead to another ordinary finalize occurrence with the same request shape.
    store.comments = [
        row
        for row in store.comments
        if row["id"] in {7509876448, 7510136005, 7510356939, 7510850625}
    ]
    store.requests = {PRIOR: store.requests[PRIOR]}
    store.labels = ["action:review-archive"]
    new_req = 9100001000
    original = store.requests[PRIOR]
    store.requests[new_req] = {
        **original,
        "id": new_req,
        "created_at": "2026-12-24T00:01:00Z",
        "updated_at": "2026-12-24T00:01:00Z",
    }
    old_decision = store.native_comment(7509876448)
    old_result = store.native_comment(7510136005)
    for row, marker, comment_id, timestamp in (
        (old_decision, "Request-Comment: ", new_req + 1, "2026-12-24T00:02:00Z"),
        (old_result, "application:", new_req + 2, "2026-12-24T00:03:00Z"),
    ):
        store.comments.append(
            _raw_comment(
                {
                    **row,
                    "id": comment_id,
                    "body": row["body"].replace(f"{marker}{PRIOR}", f"{marker}{new_req}"),
                    "created_at": timestamp,
                    "updated_at": timestamp,
                },
                529,
                "github-actions",
            ),
        )
    for event, label in (
        ("unlabeled", "action:finalize-change"),
        ("labeled", "action:review-archive"),
    ):
        store.route_events.append(
            {
                "id": 820000 + len(store.route_events),
                "event": event,
                "label": {"name": label},
                "created_at": "2026-12-24T00:03:01Z",
                "actor": {"login": "github-actions[bot]"},
            },
        )
    store.install(monkeypatch)
    selection = store.selector()
    assert (selection.disposition, selection.selected_issue_id, selection.selected_routing) == (
        "AUTHORIZE",
        529,
        ("reviewer", "review-archive"),
    )
    assert store.writes == []


def test_current_route_aba_after_both_settled_is_not_selector_authority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    _settle_b(store, monkeypatch, tmp_path)
    a = store.marker(A)
    assert store.wake(a, monkeypatch, tmp_path) == 0
    assert store.selector().disposition == "AUTHORIZE"
    # Current route is unchanged, but newly observed administrative ABA is
    # contradictory lifecycle evidence and cannot be overwritten by R9 proof.
    for kind, label in (
        ("unlabeled", "action:review-archive"),
        ("labeled", "action:finalize-change"),
        ("unlabeled", "action:finalize-change"),
        ("labeled", "action:review-archive"),
    ):
        store.route_events.append(
            {
                "id": 830000 + len(store.route_events),
                "event": kind,
                "label": {"name": label},
                "created_at": f"2026-12-24T03:00:{len(store.route_events):02d}Z",
                "actor": {"login": "royhsu-work"},
            }
        )
    assert store.selector().disposition != "AUTHORIZE"


def test_earlier_settled_accept_cannot_be_consumed_with_wrong_original_body(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    store.requests[PRIOR]["body"] += "\nchanged after the original ACCEPT"
    b = store.marker(B)
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)


@pytest.mark.parametrize("fault", ["edit", "actor"])
def test_prior_settled_result_requires_exact_native_readback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fault: str,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    result = copy.deepcopy(store.native_comment(7510136005))
    if fault == "edit":
        result["updated_at"] = "2026-12-23T00:00:00Z"
    else:
        result["performed_via_github_app"] = None
    store.changed_reads["issues/comments/7510136005"] = result
    b = store.marker(B)
    _assert_no_new_effects(store, b, monkeypatch, tmp_path)


def test_actual_review_archive_application_frontier_after_both_settled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from investment_strategy import issue_comment_bridge
    from investment_strategy.scheduled_agent_runtime import WorkerRequest
    from tests.test_r9_historical_owner_recovery import REPO, TOKEN

    store = FaultyNativeStore()
    store.install(monkeypatch)
    _settle_b(store, monkeypatch, tmp_path)

    def review_completion() -> Any:
        return issue_comment_bridge.qualify_application_completion(
            REPO,
            TOKEN,
            source=WorkerRequest(529, "reviewer", "review-archive"),
            current_revision=MAIN,
            read=store.read,
        )

    before_a = review_completion()
    assert before_a.state != "NONE", before_a
    a = store.marker(A)
    assert store.wake(a, monkeypatch, tmp_path) == 0
    assert store.selector().disposition == "AUTHORIZE"
    after_a = review_completion()
    assert after_a.state == "NONE", (after_a, store.unsupported)


def test_current_native_run_cannot_bind_another_marker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    event = store.marker(B)
    marker = event["comment"]["id"]
    run_id = marker * 10 + 3
    # Same real-looking run, attempt and current head; direct native readback
    # conflicts with the actual event identity by referring to a different marker.
    store.changed_reads[f"actions/runs/{run_id}"] = {
        "id": run_id,
        "run_attempt": 1,
        "head_sha": MAIN,
        "display_title": f"Scheduled Agent Application {marker + 1}",
        "status": "in_progress",
        "conclusion": None,
        "event": "issue_comment",
        "head_branch": "main",
        "path": ".github/workflows/scheduled-agent-application.yml",
    }
    _assert_no_new_effects(store, event, monkeypatch, tmp_path)


@pytest.mark.parametrize("ambiguous_artifact", [False, True])
def test_delegated_application_failed_marker_requires_exact_no_admission_proof(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    ambiguous_artifact: bool,
) -> None:
    store = FaultyNativeStore()
    store.install(monkeypatch)
    failed = store.marker(B)
    marker = failed["comment"]["id"]
    run_id = marker * 10 + 3
    job_id = run_id * 10 + 1
    # New architecture: Bridge delegates without a repair proof Artifact.
    # The actual Application failed before any effect. Preserve raw native
    # failure evidence independently from a future fresh marker's execution.
    store.current_runs[run_id] = {
        "id": run_id,
        "run_attempt": 1,
        "head_sha": MAIN,
        "display_title": f"Scheduled Agent Application {marker}",
        "status": "completed",
        "conclusion": "failure",
        "event": "issue_comment",
        "head_branch": "main",
        "path": ".github/workflows/scheduled-agent-application.yml",
    }
    store.changed_reads[f"actions/runs/{run_id}/attempts/1/jobs"] = {
        "total_count": 1,
        "jobs": [
            {
                "id": job_id,
                "run_id": run_id,
                "run_attempt": 1,
                "name": "apply",
                "status": "completed",
                "conclusion": "failure",
                "steps": [
                    {
                        "name": "Freshly authorize and apply repository-owned effects",
                        "conclusion": "failure",
                    },
                    {"name": "Upload exact application recovery evidence", "conclusion": "skipped"},
                    {
                        "name": "Upload pre-ACCEPT or interrupted application exception evidence",
                        "conclusion": "skipped",
                    },
                ],
            }
        ],
    }
    store.changed_reads[f"actions/jobs/{job_id}/logs"] = (
        "2026-12-24T00:00:00Z NO_WRITE: runtime-repair-source-unqualified"
    )
    if ambiguous_artifact:
        store.changed_reads[f"actions/runs/{run_id}/artifacts?per_page=100"] = {
            "total_count": 1,
            "artifacts": [{"name": "application-recovery-evidence"}],
        }
    fresh = store.marker(B)
    if ambiguous_artifact:
        _assert_no_new_effects(store, fresh, monkeypatch, tmp_path)
    else:
        assert store.wake(fresh, monkeypatch, tmp_path) == 0
        assert len(store.results(B)) == 1
        assert [(method, path) for method, path, _ in store.writes] == [
            ("PATCH", "issues/529"),
            ("POST", "issues/529/comments"),
        ]
