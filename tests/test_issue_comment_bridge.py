from __future__ import annotations

import base64
import hashlib
import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_application_bridge as application
from investment_strategy import scheduled_agent_carrier as carrier
from investment_strategy.scheduled_agent_application_bridge import render_application_request
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_idle_admission import (
    IdleCandidate,
    IdleDispatchEnvelope,
    make_idle_admission_request,
    parse_idle_admission_event,
    qualify_idle_handoff,
    render_idle_admission_request,
)
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
from investment_strategy.workflow_dispatch import (
    DispatchDecision,
    ObservationProvenance,
    Routing,
)

WORKFLOW_PATH = Path(".github/workflows/scheduled-agent-bridge.yml")
REQUEST_BODY = "DISPATCH_REQUEST\nRequested-At: 2026-09-03T03:45:00Z"
REVISION = "cb8f9ec12d826e0d71897a4c73ece961d00df59e"
_RECOVERY_TEST_FIELDS = {
    "predecessor_run_id": 7001,
    "predecessor_run_attempt": 1,
    "predecessor_job_id": 7002,
    "predecessor_artifact_id": 7003,
    "predecessor_artifact_digest": "sha256:" + "1" * 64,
    "failure_evidence_sha256": "2" * 64,
    "recovery_episode_sha256": "3" * 64,
}


@pytest.mark.parametrize("status", [502, 503, 504])
def test_dispatch_github_read_retries_transient_gateway_failure(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    attempts: list[str] = []
    delays: list[float] = []

    def urlopen(request: Request, *, timeout: int) -> BytesIO:
        assert timeout == 30
        assert request.get_method() == "GET"
        attempts.append(request.full_url)
        if len(attempts) <= 2:
            raise HTTPError(request.full_url, status, "transient", Message(), None)
        return BytesIO(b'{"number":322}')

    monkeypatch.setattr(bridge, "urlopen", urlopen)
    monkeypatch.setattr(bridge.time, "sleep", delays.append)
    assert bridge._github_json("owner/repo", "test-token", "issues/322") == {"number": 322}
    assert len(attempts) == 3
    assert delays == [0.25, 0.5]


def test_workflow_run_history_reads_beyond_filtered_thousand_without_weakening_identity() -> None:
    """A 1,000-result search cap must not hide an older matching Action run."""

    application_title = bridge.render_application_run_name(901)
    dispatch_title = bridge.render_dispatch_run_name(902)
    runs = [
        {
            "id": index,
            "event": "push" if index == 1 else "issue_comment",
            "display_title": (
                application_title
                if index in {1, 1206}
                else dispatch_title
                if index == 1205
                else "unrelated"
            ),
        }
        for index in range(1, 1207)
    ]
    paths: list[str] = []

    def read(repository: str, token: str, path: str) -> object:
        assert repository == "royhsu-work/investment-strategy"
        assert token
        paths.append(path)
        query = parse_qs(urlsplit(path).query)
        page = int(query["page"][0])
        filtered = query.get("event") == ["issue_comment"]
        selected = [run for run in runs if run["event"] == "issue_comment"] if filtered else runs
        return {
            "total_count": len(selected),
            "workflow_runs": selected[(page - 1) * 100 : page * 100],
        }

    assert [
        run["id"]
        for run in bridge._application_runs(  # noqa: SLF001
            "royhsu-work/investment-strategy", "token", 901, read=read
        )
        or ()
    ] == [1206]
    assert [
        run["id"]
        for run in bridge._dispatch_runs_for_request(  # noqa: SLF001
            "royhsu-work/investment-strategy", "token", 902, read=read
        )
        or ()
    ] == [1205]
    assert any("event=issue_comment" in path for path in paths)
    assert any("event=issue_comment" not in path for path in paths)


def test_workflow_run_history_fails_closed_on_concurrent_pagination_drift() -> None:
    def read(repository: str, token: str, path: str) -> object:
        query = parse_qs(urlsplit(path).query)
        page = int(query["page"][0])
        filtered = query.get("event") == ["issue_comment"]
        count = 1201 if filtered else 1202
        if not filtered and page == 2:
            count += 1
        return {
            "total_count": count,
            "workflow_runs": [
                {"id": index, "event": "issue_comment", "display_title": "unrelated"}
                for index in range((page - 1) * 100 + 1, min(page * 100, count) + 1)
            ],
        }

    assert (
        bridge._application_runs(  # noqa: SLF001
            "royhsu-work/investment-strategy", "token", 901, read=read
        )
        is None
    )


def test_unfiltered_workflow_history_rejects_missing_event_provenance() -> None:
    runs: list[dict[str, object]] = [
        {"id": index, "event": "issue_comment", "display_title": "other"}
        for index in range(1, 1102)
    ]
    runs[101]["event"] = None
    runs[101]["display_title"] = bridge.render_application_run_name(901)

    def read(repository: str, token: str, path: str) -> object:
        query = parse_qs(urlsplit(path).query)
        page = int(query["page"][0])
        selected = (
            [run for run in runs if run["event"] == "issue_comment"]
            if query.get("event") == ["issue_comment"]
            else runs
        )
        return {
            "total_count": len(selected),
            "workflow_runs": selected[(page - 1) * 100 : page * 100],
        }

    assert (
        bridge._application_runs(  # noqa: SLF001
            "royhsu-work/investment-strategy", "token", 901, read=read
        )
        is None
    )


@pytest.mark.parametrize("fault", ["short", "duplicate", "changed_count"])
def test_small_workflow_run_history_requires_complete_stable_pages(fault: str) -> None:
    def read(repository: str, token: str, path: str) -> object:
        query = parse_qs(urlsplit(path).query)
        page = int(query["page"][0])
        count = 102 if fault == "changed_count" and page == 2 else 101
        runs = (
            [{"id": n, "display_title": "other"} for n in range(1, 101)]
            if page == 1
            else []
            if fault == "short"
            else [{"id": 1 if fault == "duplicate" else 101, "display_title": "other"}]
        )
        return {"total_count": count, "workflow_runs": runs}

    assert (
        bridge._application_runs(  # noqa: SLF001
            "royhsu-work/investment-strategy", "token", 901, read=read
        )
        is None
    )


@pytest.mark.parametrize(
    "case",
    [
        "complete",
        "no-runs",
        "fork",
        "no-count",
        "short",
        "wrong-event",
        "wrong-head",
        "wrong-repo",
        "missing-head-repo",
        "duplicate",
        "capped",
    ],
)
def test_native_quality_inventory_requires_complete_exact_source_runs(case: str) -> None:
    repository = "royhsu-work/investment-strategy"

    def run(run_id: int, event: str) -> dict[str, object]:
        return {
            "id": run_id,
            "event": event,
            "head_sha": REVISION,
            "run_attempt": 1,
            "path": ".github/workflows/quality.yml",
            "repository": {"full_name": repository},
            "head_repository": {"full_name": repository},
        }

    def read(repo: str, token: str, path: str) -> object:
        assert repo == repository and token
        url = urlsplit(path)
        assert url.path == "actions/workflows/quality.yml/runs"
        query = parse_qs(url.query)
        assert query["per_page"] == ["100"]
        page = int(query["page"][0])
        event = query.get("event", [None])[0]
        if case == "capped":
            if event == "push":
                assert query["head_sha"] == [REVISION]
                return {
                    "total_count": 1000,
                    "workflow_runs": [run(i, "push") for i in range(1, 101)],
                }
            if event is None:
                assert "head_sha" not in query
                history = [run(i, "push") for i in range(1, 1002)] + [run(1002, "pull_request")]
                history[0]["head_sha"] = "a" * 40
                history.append(run(1003, "push"))
                return {
                    "total_count": len(history),
                    "workflow_runs": history[(page - 1) * 100 : page * 100],
                }
        assert query["head_sha"] == [REVISION]
        assert event == "push" or event == "pull_request", query
        selected = run(1 if event == "push" else 2, event)
        if case == "capped":
            selected["id"] = 1002
        if case == "no-runs":
            return {"total_count": 0, "workflow_runs": []}
        if event == "pull_request":
            return {"total_count": 1, "workflow_runs": [selected]}

        if case == "no-count":
            return {"workflow_runs": [selected]}
        if case == "short":
            return {"total_count": 2, "workflow_runs": [selected]}
        if case == "wrong-event":
            selected["event"] = "pull_request"
        if case == "wrong-head":
            selected["head_sha"] = "a" * 40
        if case == "wrong-repo":
            selected["repository"] = {"full_name": "other/repository"}
        if case == "missing-head-repo":
            del selected["head_repository"]
        if case == "fork":
            selected["head_repository"] = {"full_name": "other/repository"}
        if case == "duplicate":
            selected["id"] = 2
        return {"total_count": 1, "workflow_runs": [selected]}

    collect = getattr(bridge, "read_native_quality_runs", None)
    assert callable(collect), "Bridge must collect the exact native quality run inventory"
    runs = collect(repository, "token", REVISION, read=read)
    if case in {"complete", "no-runs", "fork", "capped"}:
        assert runs is not None
        ids = {item["id"] for item in runs}
        expected = {
            "complete": {1, 2},
            "no-runs": set(),
            "fork": {2},
            "capped": set(range(2, 1004)),
        }
        assert ids == expected[case]
    else:
        assert runs is None


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("empty", ()),
        ("pass", ((75, 1, "PASS"),)),
        ("retry-conflict", ((75, 1, "PYTEST_STEP_FAILURE"), (75, 2, "PASS"))),
        ("cancel-retry", ((75, 1, "NO_VERDICT"), (75, 2, "PASS"))),
        ("pending-retry", ((75, 1, "PASS"), (75, 2, "PENDING"))),
        ("missing-attempt", ((75, 1, "INDETERMINATE"), (75, 2, "PASS"))),
        ("prior-active", None),
        ("late-pr", None),
        ("attempt-changed", None),
        ("wrong-ref", ()),
        ("unknown-ref", None),
        ("contradictory-summary", None),
        ("short-list", None),
        ("two-producers", ((75, 1, "PASS"), (76, 1, "PASS"))),
    ],
)
def test_native_quality_history_preserves_every_exact_attempt(
    case: str, expected: tuple[tuple[int, int, str], ...] | None
) -> None:
    repository = "royhsu-work/investment-strategy"
    branch = "agent/example"
    workflow_path = ".github/workflows/quality.yml"
    workflow_blob = "a" * 40
    merge_definition = "b" * 40
    current_default = "c" * 40
    pr_updates = 0
    advance_after_verdict = False
    retries = {"retry-conflict", "cancel-retry", "pending-retry", "missing-attempt", "prior-active"}
    latest = 2 if case in retries else 1
    names = (
        "Set up job",
        "Run actions/checkout@v4",
        "Prove exact quality checkout",
        "Run astral-sh/setup-uv@v6",
        "Run actions/setup-python@v5",
        "Ruff lint",
        "Ruff format check",
        "Mypy",
        "Run tests",
    )
    reads = {"push": 0, "pull_request": 0}

    def source(run_id: int, attempt: int) -> dict[str, object]:
        status, conclusion = "completed", "success"
        conclusion_value: str | None = conclusion
        if case in {"retry-conflict", "contradictory-summary"} and attempt == 1:
            conclusion = "failure"
        if case == "cancel-retry" and attempt == 1:
            conclusion = "cancelled"
        if (case == "pending-retry" and attempt == 2) or (case == "prior-active" and attempt == 1):
            status, conclusion_value = "in_progress", None
        if status == "completed":
            conclusion_value = conclusion
        return {
            "id": run_id,
            "run_attempt": attempt,
            "event": "push" if run_id == 75 else "pull_request",
            "path": workflow_path,
            "repository": {"full_name": repository},
            "head_repository": {"full_name": repository},
            "head_sha": REVISION,
            "head_branch": branch,
            "status": status,
            "conclusion": conclusion_value,
        }

    def read(repo: str, token: str, path: str) -> object:
        nonlocal pr_updates
        assert repo == repository and token
        if path == "":
            return {"full_name": repository, "default_branch": "main"}
        if path == "pulls/77":
            pr_updates += 1
            moved = advance_after_verdict and pr_updates == 2
            return {
                "number": 77,
                "state": "open",
                "merged": False,
                "head": {
                    "ref": branch,
                    "sha": "e" * 40 if moved else REVISION,
                    "repo": {"full_name": repository},
                },
                "base": {
                    "ref": "main",
                    "sha": "d" * 40,  # PR base observation may lag the actual main ref
                    "repo": {"full_name": repository},
                },
            }
        if path == f"git/ref/heads/{branch}":
            return {"object": {"sha": REVISION}}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_default}}
        url = urlsplit(path)
        if url.path == "actions/workflows/quality.yml/runs":
            query = parse_qs(url.query)
            event = query["event"][0]
            assert event in reads and query["head_sha"] == [REVISION]
            reads[event] += 1
            runs: list[dict[str, object]] = []
            if event == "push" and case != "empty":
                attempt = latest + 1 if case == "attempt-changed" and reads[event] > 1 else latest
                row = source(75, attempt)
                if case == "wrong-ref":
                    row["head_branch"] = "other"
                if case == "unknown-ref":
                    del row["head_branch"]
                if case == "contradictory-summary":
                    row["conclusion"] = "success"
                runs.append(row)
            if event == "pull_request" and (
                case == "two-producers" or (case == "late-pr" and reads[event] > 1)
            ):
                runs.append(source(76, 1))
            return {
                "total_count": len(runs) + (case == "short-list"),
                "workflow_runs": runs,
            }
        if path == f"git/commits/{merge_definition}":
            return {
                "sha": merge_definition,
                "parents": [{"sha": "c" * 40}, {"sha": REVISION}],
            }
        if url.path == f"contents/{workflow_path}":
            assert parse_qs(url.query)["ref"][0] in {REVISION, merge_definition, current_default}
            return {"path": workflow_path, "type": "file", "sha": workflow_blob}
        if url.path.startswith("actions/runs/"):
            parts = url.path.split("/")
            run_id, attempt = int(parts[2]), int(parts[4])
            assert run_id in {75, 76}
            row = source(run_id, attempt)
            if len(parts) == 5:
                return None if case == "missing-attempt" and attempt == 1 else row
            assert parts[5:] == ["jobs"]
            conclusion = row["conclusion"]
            assert conclusion in {"success", "failure", "cancelled"}
            outcomes = ["success"] * len(names)
            outcomes[-1] = cast(str, conclusion)
            job = {
                "id": run_id * 10 + attempt,
                "run_id": run_id,
                "run_attempt": attempt,
                "head_sha": REVISION,
                "name": "quality",
                "status": "completed",
                "conclusion": conclusion,
                "steps": [
                    {
                        "name": name,
                        "number": number,
                        "status": "completed",
                        "conclusion": outcome,
                    }
                    for number, (name, outcome) in enumerate(zip(names, outcomes, strict=True), 1)
                ],
            }
            return {"total_count": 1, "jobs": [job]}
        raise AssertionError(path)

    def log_read(repo: str, token: str, job_id: int) -> str:
        assert repo == repository and token
        run_id, attempt = divmod(job_id, 10)
        definition = REVISION if run_id == 75 else merge_definition
        return "\n".join(
            [
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={repository}",
                f"quality_target_sha={REVISION}",
                f"quality_checkout_sha={REVISION}",
                f"quality_definition_sha={definition}",
                f"quality_run_id={run_id}",
                f"quality_run_attempt={attempt}",
                "##[group]Run astral-sh/setup-uv@v6",
            ]
        )

    observe = getattr(bridge, "read_native_quality_history", None)
    assert callable(observe), "Bridge must reconstruct every exact native quality attempt"
    history = observe(
        repository,
        "token",
        REVISION,
        branch=branch,
        workflow_blob=workflow_blob,
        read=read,
        log_read=log_read,
    )
    actual = (
        None
        if history is None
        else tuple((item.run_id, item.run_attempt, item.outcome) for item in history)
    )
    assert actual == expected
    if history is not None:
        for item in history:
            if item.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"):
                assert getattr(item, "job_id", None) == item.run_id * 10 + item.run_attempt
                assert getattr(item, "checkout_revision", None) == REVISION
                expected_definition = REVISION if item.run_id == 75 else merge_definition
                assert getattr(item, "definition_revision", None) == expected_definition

    request = bridge.MaterializationRequest(
        322, "example", "example", branch, REVISION, "mark", (), 77
    )
    reads.update({"push": 0, "pull_request": 0})
    observed = bridge.observe_fresh_marker_ordinary_quality(
        repository,
        "token",
        request=request,
        current_revision=current_default,
        default_branch="main",
        read=read,
        log_read=log_read,
    )
    assert observed.attempts == history
    assert observed.call is None
    assert observed.outcome == (
        "INDETERMINATE" if history is None else bridge.reduce_native_quality_attempts(history)
    )
    if case == "two-producers":
        pr_updates = 0
        advance_after_verdict = True
        reads.update({"push": 0, "pull_request": 0})
        advanced = bridge.observe_fresh_marker_ordinary_quality(
            repository,
            "token",
            request=request,
            current_revision=current_default,
            default_branch="main",
            read=read,
            log_read=log_read,
        )
        assert advanced.outcome == "INDETERMINATE"
        assert advanced.diagnostic == "fresh-marker-quality-head-changed"


@pytest.mark.parametrize(
    ("case", "expected", "will_call"),
    [
        ("empty", "NO_VERDICT", True),
        ("observe-pass", "PASS", False),
        ("observe-fail", "FAIL", False),
        ("observe-empty", "NO_VERDICT", False),
        ("observe-active", "INDETERMINATE", False),
        ("observe-failed-dispatch", "INDETERMINATE", False),
        ("missing-run", "INDETERMINATE", False),
        ("deleted-source", "INDETERMINATE", False),
        ("edited-source", "INDETERMINATE", False),
        ("unrelated-comment", "NO_VERDICT", True),
        ("active", "PENDING", False),
        ("skipped", "NO_VERDICT", True),
        ("not-invoked", "NO_VERDICT", True),
        ("cancelled", "NO_VERDICT", True),
        ("pass", "PASS", False),
        ("pytest", "FAIL", False),
        ("static", "FAIL", False),
        ("setup-checkout", "NO_VERDICT", True),
        ("setup-uv", "NO_VERDICT", True),
        ("setup-failed-proof", "INDETERMINATE", False),
        ("setup-wrong-witness", "INDETERMINATE", False),
        ("rerun-conflict", "CONFLICT", False),
        ("rerun-cancelled", "PASS", False),
        ("missing-plan", "INDETERMINATE", False),
        ("wrong-plan", "INDETERMINATE", False),
        ("wrong-target", "INDETERMINATE", False),
        ("wrong-job-attempt", "INDETERMINATE", False),
        ("missing-jobs", "INDETERMINATE", False),
        ("changed-attempt", "INDETERMINATE", False),
        ("foreign-current", "INDETERMINATE", False),
        ("stale-main", "INDETERMINATE", False),
        ("read-timeout", "INDETERMINATE", False),
        ("prior-log-timeout", "INDETERMINATE", False),
        ("wrong-source", "INDETERMINATE", False),
        ("unknown-count", "INDETERMINATE", False),
    ],
)
def test_native_quality_obligation_plans_only_after_complete_caller_history(
    case: str, expected: str, will_call: bool
) -> None:
    repository = "royhsu-work/investment-strategy"
    target, producer = "a" * 40, "b" * 40
    obligation = "c" * 64
    accepted_at = "2026-09-03T03:30:00Z"
    definition = REVISION
    api = f"https://api.github.com/repos/{repository}"
    prior = case not in {"empty", "observe-empty", "foreign-current", "stale-main", "wrong-source"}
    latest = 2 if case in {"rerun-conflict", "rerun-cancelled"} else 1
    run_reads = 0
    names = (
        "Set up job",
        "Run actions/checkout@v4",
        "Prove exact quality checkout",
        "Run astral-sh/setup-uv@v6",
        "Run actions/setup-python@v5",
        "Ruff lint",
        "Ruff format check",
        "Mypy",
        "Run tests",
    )

    def comment(source: int) -> dict[str, object]:
        return {
            "id": source,
            "body": (
                "Ordinary discussion"
                if source == 900 and case in {"edited-source", "unrelated-comment"}
                else REQUEST_BODY
            ),
            "created_at": "2026-09-03T03:40:00Z" if source == 900 else "2026-09-03T03:45:00Z",
            "updated_at": (
                "2026-09-03T03:40:00Z"
                if source == 900 and case != "edited-source"
                else "2026-09-03T03:45:00Z"
            ),
            "issue_url": f"{api}/issues/142",
            "user": {"login": "royhsu-work"},
            "performed_via_github_app": {
                "slug": "untrusted" if case == "wrong-source" else "chatgpt-codex-connector"
            },
        }

    def conclusion(attempt: int) -> str:
        if (
            case in {"pytest", "static", "observe-fail"}
            or case.startswith("setup-")
            or (case == "rerun-conflict" and attempt == 1)
        ):
            return "failure"
        if case == "cancelled" or (case == "rerun-cancelled" and attempt == 2):
            return "cancelled"
        return "success"

    def run(run_id: int, attempt: int) -> dict[str, object]:
        source = 901 if run_id == 77 else 900
        active = (run_id == 77 and not case.startswith("observe-")) or case == "active"
        active = active or (run_id == 77 and case == "observe-active")
        result = conclusion(attempt)
        if run_id == 77:
            if case == "observe-failed-dispatch":
                result = "failure"
            elif case == "observe-fail":
                result = "success"
        return {
            "id": run_id,
            "run_attempt": attempt,
            "display_title": f"Scheduled Agent Dispatch {source}",
            "head_sha": definition,
            "head_branch": "main",
            "event": "issue_comment",
            "path": ".github/workflows/scheduled-agent-bridge.yml",
            "repository": {"full_name": repository},
            "head_repository": {
                "full_name": "other/repo" if case == "foreign-current" else repository
            },
            "created_at": comment(source)["created_at"],
            "status": "in_progress" if active else "completed",
            "conclusion": None if active else result,
        }

    def correlation(source: int, run_id: int, attempt: int) -> str:
        return hashlib.sha256(
            f"{obligation}:{definition}:{source}:{run_id}:{attempt}".encode()
        ).hexdigest()

    def call(source: int, run_id: int, attempt: int) -> dict[str, str]:
        return {
            "quality_obligation": obligation,
            "quality_target_repository": repository,
            "quality_target_revision": target,
            "quality_definition_revision": definition,
            "quality_verification_correlation": correlation(source, run_id, attempt),
            "quality_source_comment_id": str(source),
            "quality_run_id": str(run_id),
            "quality_run_attempt": str(attempt),
            "quality_call": "true",
            "quality_result": "verification-obligation-pending",
        }

    def jobs(attempt: int) -> list[dict[str, object]]:
        planner = {
            "id": 750 + attempt * 2,
            "run_id": 75,
            "run_attempt": attempt,
            "head_sha": definition,
            "name": "bridge",
            "status": "completed",
            "conclusion": "success",
            "steps": [
                {"name": name, "number": n, "status": "completed", "conclusion": "success"}
                for n, name in enumerate(
                    (
                        "Check out authoritative default branch",
                        "Record exact checked-out default-branch revision",
                        "Plan exact correlated machine dispatch decision",
                        "Upload exact run-scoped machine dispatch result",
                    ),
                    1,
                )
            ],
        }
        if case == "not-invoked":
            return [planner]
        verdict = "skipped" if case == "skipped" else conclusion(attempt)
        outcomes = ["success"] * len(names)
        if case == "static":
            outcomes[-3:] = ["failure", "skipped", "skipped"]
        elif case.startswith("setup-"):
            failed = {"setup-checkout": 1, "setup-failed-proof": 2}.get(case, 3)
            outcomes[failed:] = ["failure"] + ["skipped"] * (len(names) - failed - 1)
        else:
            outcomes[-1] = verdict
        quality = {
            "id": 751 + attempt * 2,
            "run_id": 75,
            "run_attempt": 1 if case == "wrong-job-attempt" else attempt,
            "head_sha": definition,
            "name": "verify_quality / quality",
            "status": "completed",
            "conclusion": verdict,
            "steps": [
                {"name": name, "number": n, "status": "completed", "conclusion": outcome}
                for n, (name, outcome) in enumerate(zip(names, outcomes, strict=True), 1)
            ],
        }
        if case == "wrong-job-attempt":
            quality["run_attempt"] = attempt + 1
        return [planner, quality]

    def read(repo: str, token: str, path: str) -> object:
        nonlocal run_reads
        assert repo == repository and token
        url = urlsplit(path)
        if path == "":
            return {"full_name": repository, "default_branch": "main"}
        if path == "git/ref/heads/main":
            if case == "read-timeout":
                raise TimeoutError("private read error fixture")
            return {"object": {"sha": "f" * 40 if case == "stale-main" else definition}}
        if url.path == "contents/.github/workflows/quality.yml":
            assert parse_qs(url.query)["ref"][0] in {definition, target}
            return {"type": "file", "path": url.path.removeprefix("contents/"), "sha": producer}
        if url.path == "issues/comments":
            return ([comment(900)] if prior and case != "deleted-source" else []) + [comment(901)]
        if url.path.startswith("issues/comments/"):
            source = int(url.path.rsplit("/", 1)[1])
            return None if source == 900 and case == "deleted-source" else comment(source)
        if path == "issues/142":
            return _event()["issue"]
        if url.path == "actions/workflows/quality.yml/runs":
            return {"total_count": 0, "workflow_runs": []}
        if url.path == "actions/workflows/scheduled-agent-bridge.yml/runs":
            run_reads += 1
            number = latest + 1 if case == "changed-attempt" and run_reads > 1 else latest
            rows = [run(77, 1)]
            if prior and case != "missing-run":
                rows.append(run(75, number))
            result: dict[str, object] = {"workflow_runs": rows}
            if case != "unknown-count":
                result["total_count"] = len(rows)
            return result
        if url.path.startswith("actions/runs/"):
            parts = url.path.split("/")
            run_id, attempt = int(parts[2]), int(parts[4])
            if len(parts) == 5:
                return run(run_id, attempt)
            assert run_id == 75 and parts[5:] == ["jobs"]
            rows = jobs(attempt)
            return {"total_count": len(rows) + (case == "missing-jobs"), "jobs": rows}
        raise AssertionError(path)

    def log_read(repo: str, token: str, job_id: int) -> str:
        assert repo == repository and token
        attempt = (job_id - 750) // 2
        if job_id % 2 == 0:
            if case == "prior-log-timeout":
                raise TimeoutError("private log error fixture")
            if case == "missing-plan":
                return "no receipt"
            receipt = call(900, 75, attempt)
            if case == "wrong-plan":
                receipt["quality_verification_correlation"] = "d" * 64
            if case == "wrong-target":
                receipt["quality_target_revision"] = "f" * 40
            if case in {"skipped", "not-invoked"}:
                return "native_quality_plan=none"
            return "native_quality_plan=" + json.dumps(receipt, sort_keys=True)
        if case in {"setup-checkout", "setup-failed-proof"}:
            return "No successful checkout proof"
        return "\n".join(
            [
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={repository}",
                f"quality_target_sha={target}",
                f"quality_checkout_sha={'f' * 40 if case == 'setup-wrong-witness' else target}",
                f"quality_definition_sha={definition}",
                "quality_run_id=75",
                f"quality_run_attempt={attempt}",
                "quality_source_comment_id=900",
                f"quality_verification_correlation={correlation(900, 75, attempt)}",
                "##[group]Run astral-sh/setup-uv@v6",
            ]
        )

    observe = getattr(bridge, "plan_native_quality_verification", None)
    assert callable(observe), "Bridge must qualify caller history before planning native quality"
    result = observe(
        repository,
        "token",
        revision=target,
        branch="agent/example",
        workflow_blob=producer,
        obligation_id=obligation,
        accepted_at=accepted_at,
        current_revision=definition,
        default_branch="main",
        request_comment_id=901,
        run_id=77,
        run_attempt=1,
        read=read,
        log_read=log_read,
        **({"observe_only": True} if case.startswith("observe-") else {}),
    )
    assert result.outcome == expected
    assert result.call == (call(901, 77, 1) if will_call else None)
    if case == "stale-main":
        assert result.diagnostic == "planner-default-revision"
    if case in {"read-timeout", "prior-log-timeout"}:
        assert result.diagnostic == "planner-evidence-read-failed"
        assert result.read_context == (
            ("default-reference", "main-preflight", "timeout")
            if case == "read-timeout"
            else ("job-log", "prior-attempts", "timeout")
        )
    if result.attempts is not None:
        for item in result.attempts:
            if item.outcome in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"):
                assert getattr(item, "job_id", None) == 751 + item.run_attempt * 2
                assert getattr(item, "checkout_revision", None) == target
                assert getattr(item, "definition_revision", None) == definition
                assert getattr(item, "source_comment_id", None) == 900


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("exact", "FAIL"),
        ("omitted-detail-attempt", "FAIL"),
        ("wrong-listed-attempt", "INDETERMINATE"),
        ("wrong-listed-head", "INDETERMINATE"),
        ("incomplete-list", "INDETERMINATE"),
        ("late-verdict", "INDETERMINATE"),
        ("wrong-witness", "INDETERMINATE"),
    ],
)
def test_native_quality_static_failure_settles_from_exact_attempt_inventory(
    case: str, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ordinary push/PR static FAILs precede a fresh dispatch after a no-plan wake."""
    repository = "royhsu-work/investment-strategy"
    target, producer, merge_definition = "a" * 40, "b" * 40, "d" * 40
    branch = "agent/example"
    accepted_at = "2026-09-03T03:30:00Z"
    boundary = datetime(2026, 9, 3, 3, 45, 10, tzinfo=UTC)
    api = f"https://api.github.com/repos/{repository}"
    quality_path = ".github/workflows/quality.yml"
    names = (
        "Set up job",
        "Run actions/checkout@v4",
        "Prove exact quality checkout",
        "Run astral-sh/setup-uv@v6",
        "Run actions/setup-python@v5",
        "Ruff lint",
        "Ruff format check",
        "Mypy",
        "Run tests",
    )
    outcomes = ("success",) * 6 + ("failure", "skipped", "skipped")

    def comment(source: int) -> dict[str, object]:
        stamp = "2026-09-03T03:40:00Z" if source == 900 else "2026-09-03T03:45:00Z"
        return {
            "id": source,
            "body": f"DISPATCH_REQUEST\nRequested-At: {stamp}",
            "created_at": stamp,
            "updated_at": stamp,
            "issue_url": f"{api}/issues/142",
            "user": {"login": "royhsu-work"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }

    def run(run_id: int) -> dict[str, object]:
        ordinary = run_id in {80, 81}
        source = 900 if run_id == 75 else 901
        active = run_id == 77
        return {
            "id": run_id,
            "run_attempt": 1,
            "display_title": (
                "Saved development work" if ordinary else bridge.render_dispatch_run_name(source)
            ),
            "head_sha": target if ordinary else REVISION,
            "head_branch": branch if ordinary else "main",
            "event": ("push" if run_id == 80 else "pull_request") if ordinary else "issue_comment",
            "path": quality_path if ordinary else str(WORKFLOW_PATH),
            "repository": {"full_name": repository},
            "head_repository": {"full_name": repository},
            "created_at": "2026-09-03T03:32:00Z" if ordinary else comment(source)["created_at"],
            "status": "in_progress" if active else "completed",
            "conclusion": None if active else "failure" if ordinary else "success",
        }

    def quality_job(run_id: int) -> dict[str, object]:
        job: dict[str, object] = {
            "id": run_id * 10 + 1,
            "run_id": run_id,
            "run_attempt": 1,
            "head_sha": target,
            "name": "quality",
            "status": "completed",
            "conclusion": "failure",
            "started_at": "2026-09-03T03:33:00Z",
            "completed_at": "2026-09-03T03:34:00Z",
            "steps": [
                {"name": name, "number": n, "status": "completed", "conclusion": outcome}
                for n, (name, outcome) in enumerate(zip(names, outcomes, strict=True), 1)
            ],
        }
        if run_id == 80:
            if case == "wrong-listed-attempt":
                job["run_attempt"] = 2
            elif case == "wrong-listed-head":
                job["head_sha"] = REVISION
            elif case == "late-verdict":
                job["completed_at"] = "2026-09-03T03:45:11Z"
        return job

    def read(repo: str, token: str, path: str) -> object:
        assert repo == repository and token
        url = urlsplit(path)
        if path == "":
            return {"full_name": repository, "default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": REVISION}}
        if path == f"git/commits/{merge_definition}":
            return {
                "sha": merge_definition,
                "parents": [{"sha": REVISION}, {"sha": target}],
            }
        if url.path == f"contents/{quality_path}":
            assert parse_qs(url.query)["ref"][0] in {REVISION, target, merge_definition}
            return {"type": "file", "path": quality_path, "sha": producer}
        if url.path == "issues/comments":
            return [comment(900), comment(901)]
        if path in {"issues/comments/900", "issues/comments/901"}:
            return comment(int(path.rsplit("/", 1)[1]))
        if path == "issues/142":
            return _event()["issue"]
        if url.path == "actions/workflows/quality.yml/runs":
            query = parse_qs(url.query)
            assert query["head_sha"] == [target]
            run_id = 80 if query["event"] == ["push"] else 81
            return {"total_count": 1, "workflow_runs": [run(run_id)]}
        if url.path == "actions/workflows/scheduled-agent-bridge.yml/runs":
            return {"total_count": 2, "workflow_runs": [run(75), run(77)]}
        if path in {"actions/jobs/801", "actions/jobs/811"}:
            job = quality_job(int(path.rsplit("/", 1)[1]) // 10)
            if case == "omitted-detail-attempt":
                del job["run_attempt"]
            return job
        if url.path.startswith("actions/runs/"):
            parts = url.path.split("/")
            run_id = int(parts[2])
            assert parts[3:5] == ["attempts", "1"]
            if len(parts) == 5:
                return run(run_id)
            assert parts[5:] == ["jobs"]
            if run_id in {80, 81}:
                return {
                    "total_count": 2 if case == "incomplete-list" and run_id == 80 else 1,
                    "jobs": [quality_job(run_id)],
                }
            assert run_id == 75
            return {
                "total_count": 2,
                "jobs": [
                    {
                        "id": 751,
                        "run_id": 75,
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "name": "bridge",
                        "status": "completed",
                        "conclusion": "success",
                        "steps": [
                            {"name": name, "status": "completed", "conclusion": "success"}
                            for name in (
                                "Check out authoritative default branch",
                                "Record exact checked-out default-branch revision",
                                "Plan exact correlated machine dispatch decision",
                                "Upload exact run-scoped machine dispatch result",
                            )
                        ],
                    },
                    {
                        "id": 752,
                        "run_id": 75,
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "name": "verify_quality",
                        "status": "completed",
                        "conclusion": "skipped",
                        "steps": [],
                    },
                ],
            }
        raise AssertionError(path)

    def log_read(repo: str, token: str, job_id: int) -> str:
        assert repo == repository and token
        if job_id == 751:
            return "native_quality_plan=none"
        assert job_id in {801, 811}
        definition = target if job_id == 801 else merge_definition
        return "\n".join(
            [
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={repository}",
                f"quality_target_sha={target}",
                f"quality_checkout_sha={REVISION if case == 'wrong-witness' else target}",
                f"quality_definition_sha={definition}",
                f"quality_run_id={job_id // 10}",
                "quality_run_attempt=1",
                "##[group]Run astral-sh/setup-uv@v6",
            ]
        )

    observation = bridge.plan_native_quality_verification(
        repository,
        "token",
        revision=target,
        branch=branch,
        workflow_blob=producer,
        obligation_id="c" * 64,
        accepted_at=accepted_at,
        current_revision=REVISION,
        default_branch="main",
        request_comment_id=901,
        run_id=77,
        run_attempt=1,
        read=read,
        log_read=log_read,
        verdict_before=boundary,
    )
    assert observation.outcome == expected
    assert observation.call is None
    if expected == "FAIL":
        assert observation.attempts is not None
        assert [(item.run_id, item.outcome) for item in observation.attempts] == [
            (80, "STATIC_STEP_FAILURE"),
            (81, "STATIC_STEP_FAILURE"),
            (75, "NO_VERDICT"),
        ]

    if case == "exact":
        from dataclasses import asdict

        assert observation.attempts is not None
        evidence = {
            "attempts": [asdict(a) for a in observation.attempts if a.outcome != "NO_VERDICT"],
            "workflow_blob": producer,
            "obligation_id": "c" * 64,
            "authorization_revision": REVISION,
        }
        obligation = bridge.NativeQualityObligation(
            target, branch, producer, "c" * 64, accepted_at, "main", target, REVISION
        )
        seen: list[str] = []

        def observed_reader(repo: str, token: str, path: str) -> object:
            seen.append(path)
            return read(repo, token, path)

        monkeypatch.setattr(bridge, "_github_job_log", log_read)
        assert bridge._historical_development_verdict(
            repository,
            "token",
            obligation=obligation,
            evidence=evidence,
            boundary=boundary,
            read=observed_reader,
        )
        assert [
            seen.count(f"actions/runs/{run_id}/attempts/1{endpoint}")
            for run_id in (80, 81)
            for endpoint in ("", "/jobs")
        ] == [1, 1, 1, 1]


def test_prior_dispatch_handoff_indexes_run_history_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = (91, 92)
    artifacts: dict[int, bytes] = {
        request_id + 500: json.dumps(
            {
                "schema": bridge.DISPATCH_RESULT_SCHEMA,
                "request_comment_id": request_id,
                "default_branch_revision": REVISION,
                "disposition": "AUTHORIZE",
                "issue_number": 322,
                "action": "review-implementation",
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        for request_id in previous
    }
    history_reads = 0

    def read(repository: str, token: str, path: str) -> object:
        nonlocal history_reads
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            history_reads += 1
            return {
                "total_count": 2,
                "workflow_runs": [
                    {
                        "id": request_id + 400,
                        "display_title": bridge.render_dispatch_run_name(request_id),
                        "status": "completed",
                        "head_sha": REVISION,
                    }
                    for request_id in previous
                ],
            }
        for request_id in previous:
            if path == f"actions/runs/{request_id + 400}/artifacts?per_page=100":
                raw = artifacts[request_id + 500]
                return {
                    "total_count": 1,
                    "artifacts": [
                        {
                            "id": request_id + 500,
                            "name": "dispatch-result.json",
                            "expired": False,
                            "digest": f"sha256:{hashlib.sha256(raw).hexdigest()}",
                            "workflow_run": {"id": request_id + 400, "head_sha": REVISION},
                        }
                    ],
                }
        raise AssertionError(path)

    monkeypatch.setattr(
        bridge,
        "read_github_artifact_bytes",
        lambda repository, token, path: artifacts[int(path.split("/")[2])],
    )
    assert (
        bridge._prior_dispatch_handoff_reason(  # noqa: SLF001
            "owner/repo",
            "token",
            recent_comments=tuple(
                _trusted_connector_comment(
                    request_id, "DISPATCH_REQUEST\nRequested-At: 2026-10-30T00:00:00Z"
                )
                for request_id in previous
            ),
            owner="owner",
            current_dispatch_request_comment_id=93,
            plan_id="carrier-plan-" + "e" * 64,
            read=read,
        )
        is None
    )
    assert history_reads == 1


def _event(
    *,
    issue_number: int = 142,
    comment_id: int = 987,
    body: str = REQUEST_BODY,
    state: Literal["open", "closed"] = "open",
    labels: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "action": "created",
        "issue": {
            "number": issue_number,
            "title": checkin_title(date(2026, 9, 3)),
            "state": state,
            "labels": [] if labels is None else labels,
        },
        "comment": {"id": comment_id, "body": body},
    }


def _decision(
    disposition: Literal["AUTHORIZE", "NO_WORK", "FAIL_CLOSED"],
    *,
    issue_number: int | None = None,
    routing: Routing | None = None,
) -> DispatchDecision:
    return DispatchDecision(
        completeness="COMPLETE",
        observation_provenance=ObservationProvenance.QUALIFIED,
        formal_issue_ids=(() if issue_number is None else (issue_number,)),
        preactivation_candidate_ids=(),
        selected_issue_id=issue_number,
        selected_routing=routing,
        disposition=disposition,
        reason="test decision",
    )


def test_bridge_is_run_scoped_transport_without_mailbox_semantics() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")

    assert "issue_comment:" in workflow
    assert "types: [created]" in workflow
    assert "run-name: Scheduled Agent Dispatch ${{ github.event.comment.id }}" in workflow
    assert "issues: read" in workflow
    assert "actions: write" in workflow
    assert "application_resume_job_id" not in bridge.BridgePlan.__dataclass_fields__
    assert "Resume exact incomplete application before semantic dispatch" not in workflow
    assert "/rerun" not in workflow  # completed application jobs are never re-executed
    assert "ref: ${{ github.event.repository.default_branch }}" in workflow
    assert "persist-credentials: false" in workflow
    assert "uv run python -m investment_strategy.issue_comment_bridge" in workflow
    assert '--result-payload "$RUNNER_TEMP/dispatch-result.json"' in workflow
    assert "actions/upload-artifact@v7" in workflow
    assert "name: dispatch-result.json" in workflow
    assert "archive: false" in workflow
    assert "Build plaintext JSON dispatch result" not in workflow
    assert "DISPATCH_DECISION" not in workflow
    assert "BEGIN_SCHEDULED_AGENT_DISPATCH_RESULT" not in workflow
    assert "END_SCHEDULED_AGENT_DISPATCH_RESULT" not in workflow
    for forbidden in ("AGENT_RUNTIME_CHECKIN_ISSUE", "--comments-path", "ISSUE_NUMBER"):
        assert forbidden not in workflow


@pytest.mark.parametrize("fault", [OSError, RuntimeError, TypeError, ValueError])
def test_bridge_preserves_pre_dispatch_repair_evidence_without_authorizing_action(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fault: type[Exception],
) -> None:
    """Native bridge must have a durable, machine-readable fail-closed proof boundary."""

    event_path = tmp_path / "event.json"
    result_path = tmp_path / "dispatch-result.json"
    output_path = tmp_path / "github-output"
    event_path.write_text(json.dumps({"action": "created"}), encoding="utf-8")

    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "private-credential")
    monkeypatch.setattr(bridge, "_request_identity", lambda _event: (442, 987))
    monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_a: None)
    monkeypatch.setattr(
        bridge,
        "classify_dispatch",
        lambda _p: _decision(
            "AUTHORIZE", issue_number=435, routing=("executor", "implement-change")
        ),
    )

    def broken_completion(*_args: object, **_kw: object) -> bridge.ApplicationCompletion:
        raise fault("sensitive private-credential in GitHub proof failure")

    monkeypatch.setattr(bridge, "qualify_application_completion", broken_completion)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scheduled-agent-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            REVISION,
            "--github-output",
            str(output_path),
            "--result-payload",
            str(result_path),
        ],
    )
    assert bridge.main() == 0
    result = bridge.parse_dispatch_result_document(result_path.read_text(encoding="utf-8"))
    assert result.disposition == "FAIL_CLOSED"
    assert result.request_comment_id == 987
    assert result.default_branch_revision == REVISION
    assert result.reason == "application-completion-proof-exception:issue-435:implement-change"
    assert result.issue_number is None and result.action is None
    assert result.application_continuation is None and result.qualified_carrier is None
    assert output_path.read_text(encoding="utf-8").startswith(
        "should_emit=true\nissue_number=442\nrequest_comment_id=987\n"
    )
    out = capsys.readouterr()
    assert fault.__name__ in out.err
    assert "private-credential" not in result_path.read_text(encoding="utf-8")
    assert "private-credential" not in out.err


def test_request_and_run_name_parsers_require_exact_identity() -> None:
    request = bridge.parse_dispatch_request(REQUEST_BODY)
    assert request is not None
    assert request.requested_at == "2026-09-03T03:45:00Z"
    assert bridge.render_dispatch_run_name(987) == "Scheduled Agent Dispatch 987"
    assert bridge.parse_dispatch_run_name("Scheduled Agent Dispatch 987") == 987
    assert bridge.parse_dispatch_run_name("Scheduled Agent Dispatch 0987") is None
    assert bridge.render_application_run_name(654) == "Scheduled Agent Application 654"
    assert bridge.parse_application_run_name("Scheduled Agent Application 654") == 654
    assert bridge.parse_application_run_name("Scheduled Agent Application 0654") is None

    for body in (
        "DISPATCH_REQUEST",
        "DISPATCH_REQUEST\nRequested-At:",
        f"{REQUEST_BODY}\nExtra: nope",
        " DISPATCH_REQUEST\nRequested-At: 2026-09-03T03:45:00Z",
    ):
        assert bridge.parse_dispatch_request(body) is None


def test_dispatch_request_wire_round_trip_accepts_one_terminal_newline_only() -> None:
    request = bridge.parse_dispatch_request(REQUEST_BODY)
    assert request is not None
    rendered = bridge.render_dispatch_request(request)
    assert bridge.parse_dispatch_request(rendered) == request
    assert bridge.parse_dispatch_request(rendered + "\n") == request
    assert bridge.parse_dispatch_request(rendered + "\n\n") is None
    assert bridge.parse_dispatch_request(rendered + "\nUnknown: value") is None


def test_dispatch_result_document_round_trips_one_machine_decision() -> None:
    decision = _decision(
        "AUTHORIZE",
        issue_number=138,
        routing=("executor", "implement-change"),
    )
    rendered = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=decision,
    )
    payload = json.loads(rendered)

    assert payload == {
        "schema": "scheduled-agent-dispatch-result/v1",
        "request_comment_id": 987,
        "default_branch_revision": REVISION,
        "disposition": "AUTHORIZE",
        "issue_number": 138,
        "action": "implement-change",
    }
    assert "role" not in payload

    parsed = bridge.parse_dispatch_result_document(rendered)
    assert parsed.issue_number == 138
    assert parsed.role == "executor"
    assert parsed.action == "implement-change"


def test_dispatch_result_document_rejects_invalid_action_and_extra_role() -> None:
    rendered = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=_decision(
            "AUTHORIZE",
            issue_number=138,
            routing=("executor", "merge-implementation-pr"),
        ),
    )
    payload = json.loads(rendered)

    payload["action"] = "merge-pr"
    with pytest.raises(RuntimeError, match="Action is invalid"):
        bridge.parse_dispatch_result_document(json.dumps(payload))

    payload["action"] = "merge-implementation-pr"
    payload["role"] = "executor"
    with pytest.raises(RuntimeError, match="schema is invalid"):
        bridge.parse_dispatch_result_document(json.dumps(payload))


@pytest.mark.parametrize("disposition", ["NO_WORK", "FAIL_CLOSED"])
def test_non_authorizing_decisions_have_no_selected_work(
    disposition: Literal["NO_WORK", "FAIL_CLOSED"],
) -> None:
    rendered = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=_decision(disposition),
    )
    parsed = bridge.parse_dispatch_result_document(rendered)
    assert parsed.disposition == disposition
    assert parsed.issue_number is None
    assert parsed.action is None
    assert parsed.reason == "test decision"


def test_retry_limit_dispatch_result_carries_one_content_addressed_continuation() -> None:
    continuation = bridge.render_application_continuation_request(
        repository="owner/repo",
        issue_number=138,
        original_request_comment_id=987,
        accepted_decision_sha256="a" * 64,
        predecessor_run_id=7001,
        predecessor_run_attempt=1,
        predecessor_job_id=7002,
        predecessor_artifact_id=7003,
        predecessor_artifact_digest="sha256:" + "1" * 64,
        failure_evidence_sha256="2" * 64,
        recovery_episode_sha256="3" * 64,
    )
    decision = _decision("FAIL_CLOSED")
    decision = DispatchDecision(
        completeness=decision.completeness,
        observation_provenance=decision.observation_provenance,
        formal_issue_ids=decision.formal_issue_ids,
        preactivation_candidate_ids=decision.preactivation_candidate_ids,
        selected_issue_id=decision.selected_issue_id,
        selected_routing=decision.selected_routing,
        disposition=decision.disposition,
        reason="application-completion-continuation-required",
    )

    rendered = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=decision,
        application_continuation=continuation,
    )
    parsed = bridge.parse_dispatch_result_document(rendered)

    assert parsed.application_continuation == continuation
    with pytest.raises(ValueError, match="only valid"):
        bridge.render_dispatch_result_document(
            request_comment_id=987,
            default_branch_revision=REVISION,
            decision=_decision("NO_WORK"),
            application_continuation=continuation,
        )
    malformed = json.loads(rendered)
    malformed["application_continuation"] = "APPLICATION_CONTINUATION\nmalformed"
    with pytest.raises(RuntimeError, match="application continuation"):
        bridge.parse_dispatch_result_document(json.dumps(malformed))


def test_production_shaped_no_work_bootstrap_reaches_one_typed_idle_ingress() -> None:
    """The bridge artifact is consumed once, then Lead's candidate is typed."""

    decision_fixture = _decision("NO_WORK")
    no_work = DispatchDecision(
        completeness=decision_fixture.completeness,
        observation_provenance=decision_fixture.observation_provenance,
        formal_issue_ids=decision_fixture.formal_issue_ids,
        preactivation_candidate_ids=decision_fixture.preactivation_candidate_ids,
        selected_issue_id=decision_fixture.selected_issue_id,
        selected_routing=decision_fixture.selected_routing,
        disposition=decision_fixture.disposition,
        reason="no-routed-work",
    )
    artifact = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=no_work,
    )
    parsed = bridge.parse_dispatch_result_document(artifact)
    assert parsed.disposition == "NO_WORK"
    assert qualify_idle_handoff(no_work)

    envelope = IdleDispatchEnvelope(
        repository="owner/repo",
        default_branch="main",
        request_comment_id=parsed.request_comment_id,
        dispatch_run_id=202,
        dispatch_artifact_id=303,
        dispatch_artifact_sha256="a" * 64,
        default_branch_revision=parsed.default_branch_revision,
    )
    candidate = IdleCandidate(
        kind="new",
        source_kind="canonical-requirement",
        source_ref="openspec/spec.md#idle",
        source_revision=REVISION,
        evidence="bounded production-shaped finding",
        title="Explore the bounded finding",
        body="Change: unset\n\nEvidence: bounded production-shaped finding",
        labels=("action:explore-change",),
    )
    request = make_idle_admission_request(envelope, candidate)
    body = render_idle_admission_request(request)
    event = {
        "action": "created",
        "issue": {
            "number": 77,
            "title": "[Agent Runtime] 2026-09-29",
            "state": "open",
            "labels": [],
        },
        "comment": {
            "id": 404,
            "body": body,
            "user": {"login": "owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        },
    }
    assert parse_idle_admission_event(event, repository="owner/repo") == request

    for disposition in ("AUTHORIZE", "FAIL_CLOSED"):
        decision = _decision(cast(Literal["AUTHORIZE", "FAIL_CLOSED"], disposition))
        assert not qualify_idle_handoff(decision)


def test_dispatch_plan_uses_only_current_day_shard_identity() -> None:
    decision = _decision(
        "AUTHORIZE",
        issue_number=138,
        routing=("executor", "implement-change"),
    )
    plan = bridge.plan_dispatch_decision(
        event=_event(),
        default_branch_revision=REVISION,
        decision=decision,
    )
    assert plan.should_emit is True
    assert plan.issue_number == 142
    assert plan.request_comment_id == 987
    assert plan.result_body is not None
    payload = json.loads(plan.result_body)
    assert payload["issue_number"] == 138
    assert payload["action"] == "implement-change"
    assert "role" not in payload

    formal_shard = _event(labels=[{"name": "action:implement-change"}])
    assert (
        bridge.plan_dispatch_decision(
            event=formal_shard,
            default_branch_revision=REVISION,
            decision=_decision("NO_WORK"),
        ).should_emit
        is False
    )


def test_production_dispatch_delegates_to_fresh_runtime_acquisition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preflight = object()
    decision = _decision("NO_WORK")
    observed: dict[str, object] = {}

    def fake_acquire(repository: str, token: str) -> object:
        observed["repository"] = repository
        observed["token"] = token
        return preflight

    def fake_classify(value: object) -> DispatchDecision:
        observed["preflight"] = value
        return decision

    monkeypatch.setattr(bridge, "acquire_current_github_preflight", fake_acquire)
    monkeypatch.setattr(bridge, "classify_dispatch", fake_classify)

    assert bridge.acquire_production_dispatch_decision("owner/repo", "token") is decision
    assert observed == {
        "repository": "owner/repo",
        "token": "token",
        "preflight": preflight,
    }


def test_shard_date_is_timezone_bound_and_not_workflow_state() -> None:
    from investment_strategy.scheduled_agent_checkin import parse_checkin_day, taipei_day

    assert taipei_day(datetime(2026, 9, 2, 16, 30, tzinfo=UTC)) == date(2026, 9, 3)
    payload = {
        "number": 142,
        "title": checkin_title(date(2026, 9, 3)),
        "state": "open",
        "labels": [],
    }
    assert parse_checkin_day(payload) == date(2026, 9, 3)
    assert parse_checkin_day({**payload, "labels": [{"name": "action:implement-change"}]}) is None


def _effect_request_comment(
    *,
    comment_id: int,
    created_at: str,
    action: str = "explore-change",
    role: str = "lead",
    result_kind: str = "proposal-ready",
    issue_number: int = 138,
    change: str = "unset",
    authorization_revision: str = REVISION,
) -> dict[str, object]:
    import base64

    worker_result = {
        "issue_number": issue_number,
        "role": role,
        "action": action,
        "change": change,
        "result_kind": result_kind,
        "evidence_ref": "same-evidence",
        "result_content": "same semantic payload",
        "requested_effects": [],
    }
    raw = json.dumps(worker_result, sort_keys=True, separators=(",", ":"))
    encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return {
        "id": comment_id,
        "body": "\n".join(
            (
                "EFFECT_REQUEST",
                f"Authorization-Revision: {authorization_revision}",
                f"Worker-Result-B64: {encoded}",
            )
        ),
        "created_at": created_at,
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }


def _application_decision_comment(
    request: dict[str, object],
    *,
    disposition: str = "ACCEPTED",
    comment_id: int = 700,
) -> dict[str, object]:
    body = request["body"]
    assert isinstance(body, str)
    lines = body.splitlines()
    authorization_revision = lines[1].removeprefix("Authorization-Revision: ")
    encoded = lines[2].removeprefix("Worker-Result-B64: ")
    raw = base64.b64decode(encoded.encode("ascii"), validate=True).decode("utf-8")
    worker = json.loads(raw)
    return {
        "id": comment_id,
        "body": "\n".join(
            (
                "APPLICATION_DECISION",
                f"Request-Comment: {request['id']}",
                f"Request-Body-SHA256: {hashlib.sha256(body.encode('utf-8')).hexdigest()}",
                f"Authorization-Revision: {authorization_revision}",
                f"Issue: {worker['issue_number']}",
                f"Role: {worker['role']}",
                f"Action: {worker['action']}",
                f"Change: {worker['change']}",
                f"Result-Kind: {worker['result_kind']}",
                f"Disposition: {disposition}",
                f"Worker-Result-SHA256: {hashlib.sha256(raw.encode('utf-8')).hexdigest()}",
                f"Application-Intent-B64: {encoded}",
                "Reason: test",
            )
        ),
        "created_at": "2026-09-18T01:30:00Z",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }


def _current_source_issue() -> dict[str, object]:
    return {
        "number": 138,
        "title": checkin_title(date(2026, 9, 3)),
        "state": "open",
        "created_at": "2026-09-17T00:00:00Z",
        "closed_at": None,
        "labels": [{"name": "action:explore-change"}],
        "body": "Change: unset",
    }


def _preactivation_admission() -> list[dict[str, object]]:
    """Authoritative current-route admission for first pre-activation tests."""

    return [
        {
            "id": 42,
            "event": "labeled",
            "created_at": "2026-09-18T00:00:00Z",
            "label": {"name": "action:explore-change"},
        }
    ]


def _formal_frontier_comment(
    comment_id: int,
    *,
    action: str,
    role: str,
    result: str,
    successor: str,
    request_id: int,
    change: str,
    issue_number: int = 138,
    revision: str = REVISION,
) -> dict[str, object]:
    body = "\n".join(
        (
            "ACTION_RESULT",
            f"Workflow: #{issue_number}",
            f"Change: {change}",
            f"Action: {action}",
            f"Role: {role}",
            f"Result: {result.upper().replace('-', '_')}",
            f"Revision: {revision}",
            f"Default-Branch-Revision: {revision}",
            "Application-Correlation: "
            f"application:{request_id}:{issue_number}:{change}:{role}:{action}:{result}:{revision}",
            f"Repository-derived successor: {successor}",
        )
    )
    return {
        "id": comment_id,
        "body": body,
        "created_at": f"2026-09-18T02:00:{comment_id // 10:02d}Z",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }


def _frontier_lifecycle(
    transitions: list[tuple[int, str, str | None]],
) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for index, (comment_id, current_action, successor_action) in enumerate(transitions):
        second = index + 1
        events.append(
            {
                "id": comment_id,
                "event": "commented",
                "created_at": f"2026-09-18T02:00:{comment_id // 10:02d}Z",
            }
        )
        if successor_action is None:
            continue
        # A -> A has no label write at the second occurrence.  The formal
        # qualifier proves that recurrence from the preceding bound result.
        if second > 1 and successor_action == current_action:
            continue
        events.extend(
            (
                {
                    "id": 1000 + index * 2,
                    "event": "unlabeled",
                    "created_at": f"2026-09-18T02:00:{comment_id // 10 + 1:02d}Z",
                    "label": {"name": f"action:{current_action}"},
                },
                {
                    "id": 1001 + index * 2,
                    "event": "labeled",
                    "created_at": f"2026-09-18T02:00:{comment_id // 10 + 1:02d}Z",
                    "label": {"name": f"action:{successor_action}"},
                },
            )
        )
    return events


@pytest.mark.parametrize(
    ("topology", "formal_comments", "transitions"),
    (
        (
            "A->A",
            (
                _formal_frontier_comment(
                    80,
                    action="implement-change",
                    role="executor",
                    result="more-implementation-required",
                    successor="Executor / implement-change",
                    request_id=80,
                    change="recurrence-a-a",
                ),
                _formal_frontier_comment(
                    100,
                    action="implement-change",
                    role="executor",
                    result="more-implementation-required",
                    successor="Executor / implement-change",
                    request_id=100,
                    change="recurrence-a-a",
                ),
            ),
            [
                (80, "review-implementation", "implement-change"),
                (100, "implement-change", "implement-change"),
            ],
        ),
        (
            "A->B->A",
            (
                _formal_frontier_comment(
                    80,
                    action="implement-change",
                    role="executor",
                    result="spec-blocker",
                    successor="Lead / resolve-question",
                    request_id=80,
                    change="recurrence-a-b-a",
                ),
                _formal_frontier_comment(
                    100,
                    action="resolve-question",
                    role="lead",
                    result="ready",
                    successor="Executor / implement-change",
                    request_id=100,
                    change="recurrence-a-b-a",
                ),
            ),
            [
                (80, "implement-change", "resolve-question"),
                (100, "resolve-question", "implement-change"),
            ],
        ),
    ),
)
def test_historical_same_action_application_does_not_block_current_frontier(
    topology: str,
    formal_comments: tuple[dict[str, object], ...],
    transitions: list[tuple[int, str, str | None]],
) -> None:
    del topology
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = str(formal_comments[-1]["body"]).split("Change: ", 1)[1].splitlines()[0]
    historical_request = _effect_request_comment(
        comment_id=50,
        created_at="2026-09-18T01:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="more-implementation-required",
        issue_number=138,
        change=change,
    )
    historical_decision = _application_decision_comment(historical_request, comment_id=60)
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:implement-change"}],
        "body": f"Change: {change}",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [historical_request]
        if path.startswith("issues/138/comments?"):
            return [historical_decision, *formal_comments]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle(transitions)
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


def test_same_action_frontier_acceptance_binds_its_own_formal_result() -> None:
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "recurrence-a-a-current"
    current_request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T02:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="more-implementation-required",
        issue_number=138,
        change=change,
    )
    decision = _application_decision_comment(current_request, comment_id=91)
    predecessor = _formal_frontier_comment(
        80,
        action="implement-change",
        role="executor",
        result="more-implementation-required",
        successor="Executor / implement-change",
        request_id=70,
        change=change,
    )
    current = _formal_frontier_comment(
        100,
        action="implement-change",
        role="executor",
        result="more-implementation-required",
        successor="Executor / implement-change",
        request_id=90,
        change=change,
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:implement-change"}],
        "body": f"Change: {change}",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [current_request]
        if path.startswith("issues/138/comments?"):
            return [decision, predecessor, current]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle(
                [
                    (80, "review-implementation", "implement-change"),
                    (100, "implement-change", "implement-change"),
                ]
            )
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion.state == "COMPLETE"
    assert completion.reason == "application-completion-complete"
    assert completion.request_comment_id == 90


@pytest.mark.parametrize("duplicate_count", (1, 2, 3))
def test_duplicate_formal_reemission_of_one_accepted_intent_releases_successor(
    duplicate_count: int,
) -> None:
    source = bridge.WorkerRequest(138, "reviewer", "review-archive")
    change = f"duplicate-formal-intent-{duplicate_count}"
    request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T02:00:00Z",
        action="finalize-change",
        role="lead",
        result_kind="archive-ready",
        issue_number=138,
        change=change,
    )
    decision = _application_decision_comment(request, comment_id=91)
    formal_comments = [
        _formal_frontier_comment(
            100 + index * 10,
            action="finalize-change",
            role="lead",
            result="archive-ready",
            successor="Reviewer / review-archive",
            request_id=90,
            change=change,
        )
        for index in range(duplicate_count)
    ]
    lifecycle = _frontier_lifecycle([(100, "finalize-change", "review-archive")])
    lifecycle.extend(
        {
            "id": 100 + index * 10,
            "event": "commented",
            "created_at": f"2026-09-18T02:00:{12 + index:02d}Z",
        }
        for index in range(1, duplicate_count)
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:review-archive"}],
        "body": f"Change: {change}",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision, *formal_comments]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return lifecycle
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


def test_accepted_intent_qualifies_formal_result_after_safe_main_advance() -> None:
    source = bridge.WorkerRequest(138, "reviewer", "review-archive")
    formal_revision = "b" * 40
    advanced_revision = "a" * 40
    change = "formal-evidence-descendant-proof"
    request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T02:00:00Z",
        action="finalize-change",
        role="lead",
        result_kind="archive-ready",
        issue_number=138,
        change=change,
        authorization_revision=REVISION,
    )
    decision = _application_decision_comment(request, comment_id=91)
    formal = _formal_frontier_comment(
        100,
        action="finalize-change",
        role="lead",
        result="archive-ready",
        successor="Reviewer / review-archive",
        request_id=90,
        change=change,
    )
    body = str(formal["body"])
    formal["body"] = (
        body.replace(f"Revision: {REVISION}", f"Revision: {formal_revision}")
        .replace(
            f"Default-Branch-Revision: {REVISION}",
            f"Default-Branch-Revision: {formal_revision}",
        )
        .replace(
            f":{REVISION}\nRepository-derived successor:",
            f":{formal_revision}\nRepository-derived successor:",
        )
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:review-archive"}],
        "body": f"Change: {change}",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision, formal]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(100, "finalize-change", "review-archive")])
        if path in {
            f"compare/{REVISION}...{advanced_revision}",
            f"compare/{formal_revision}...{advanced_revision}",
        }:
            base_sha = path.removeprefix("compare/").split("...")[0]
            return {"status": "ahead", "base_commit": {"sha": base_sha}}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=advanced_revision,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


def test_accepted_formal_result_waits_for_consequence_postconditions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "reviewer", "review-archive")
    change = "archive-postcondition-recovery"
    requested_effects = [
        {
            "kind": "issue-comment",
            "payload_json": json.dumps(
                {
                    "issue_number": 138,
                    "body": (
                        "ARCHIVE_REQUEST\n"
                        "Workflow: #138\n"
                        f"Change: {change}\n"
                        "Action: finalize-change\n"
                        f"Revision: {REVISION}"
                    ),
                },
                sort_keys=True,
            ),
        },
        {
            "kind": "github-mutation",
            "payload_json": json.dumps(
                {
                    "issue_number": 138,
                    "operation": "workflow-dispatch",
                    "workflow_id": "openspec-archive.yml",
                    "ref": "main",
                    "inputs": {
                        "change": change,
                        "issue": "138",
                        "revision": REVISION,
                        "request_key": f"archive-138-{REVISION}",
                    },
                },
                sort_keys=True,
            ),
        },
    ]
    worker = {
        "issue_number": 138,
        "role": "lead",
        "action": "finalize-change",
        "change": change,
        "result_kind": "archive-ready",
        "evidence_ref": "archive-evidence",
        "result_content": "archive evidence",
        "requested_effects": requested_effects,
    }
    raw = json.dumps(worker, sort_keys=True, separators=(",", ":"))
    encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    request = {
        "id": 90,
        "body": "\n".join(
            (
                "EFFECT_REQUEST",
                f"Authorization-Revision: {REVISION}",
                f"Worker-Result-B64: {encoded}",
            )
        ),
        "created_at": "2026-09-18T02:00:00Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    decision = _application_decision_comment(request, comment_id=91)
    formal = _formal_frontier_comment(
        100,
        action="finalize-change",
        role="lead",
        result="archive-ready",
        successor="Reviewer / review-archive",
        request_id=90,
        change=change,
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:review-archive"}],
        "body": f"Change: {change}",
    }
    monkeypatch.setattr(
        bridge,
        "consequence_postconditions_complete",
        lambda *_args, **_kwargs: False,
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision, formal]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(100, "finalize-change", "review-archive")])
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 90",
                        "status": "completed",
                        "conclusion": "success",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "success",
                    }
                ],
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion.state == "RESUMABLE"
    assert completion.reason == "application-completion-successor-pending"
    assert completion.request_comment_id == 90
    assert completion.job_id is None


def test_committed_ready_releases_fresh_dispatch_without_reopening_checkpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A committed formal READY is monotonic while current carrier proof stays fresh."""
    source = bridge.WorkerRequest(322, "reviewer", "review-implementation")
    change = "restore-no-work-idle-discovery"
    checkpoint = "\n".join(
        (
            "SLICE_CHECKPOINT",
            "Workflow: #322",
            f"Change: {change}",
            "Action: implement-change",
            "Role: executor",
            "Completed-Tasks: 6.1,6.2,6.3,6.4",
            f"Revision: {REVISION}",
            "Application-Correlation: checkpoint-correlation",
            "Gate-Evidence: current exact-head checks passed",
            "Remaining-Approved-Boundary: implementation review and merge",
        )
    )
    worker = {
        "issue_number": 322,
        "role": "executor",
        "action": "implement-change",
        "change": change,
        "result_kind": "ready",
        "evidence_ref": "https://github.com/royhsu-work/investment-strategy/pull/408",
        "result_content": "READY after the verified 6.1-6.4 slice.",
        "requested_effects": [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(
                    {
                        "issue_number": 322,
                        "operation": "application-materialize",
                        "expected_change": change,
                        "change": change,
                        "branch": "agent/restore-no-work-idle-discovery-continuation-398",
                        "base_sha": REVISION,
                        "pr_number": 408,
                        "files": [
                            {
                                "path": "openspec/changes/restore-no-work-idle-discovery/tasks.md",
                                "blob_sha": "a" * 40,
                                "expected_sha": "b" * 40,
                            }
                        ],
                    },
                    sort_keys=True,
                ),
            },
            {
                "kind": "issue-comment",
                "payload_json": json.dumps(
                    {"issue_number": 322, "body": checkpoint}, sort_keys=True
                ),
            },
        ],
    }
    raw = json.dumps(worker, sort_keys=True, separators=(",", ":"))
    request = {
        "id": 90,
        "body": "\n".join(
            (
                "EFFECT_REQUEST",
                f"Authorization-Revision: {REVISION}",
                f"Worker-Result-B64: {base64.b64encode(raw.encode()).decode('ascii')}",
            )
        ),
        "created_at": "2026-09-18T01:00:00Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    decision = _application_decision_comment(request, comment_id=91)
    formal = _formal_frontier_comment(
        100,
        action="implement-change",
        role="executor",
        result="ready",
        successor="Reviewer / review-implementation",
        request_id=90,
        change=change,
        issue_number=322,
    )
    comments = [request, decision, formal]
    issue = {
        **_current_source_issue(),
        "number": 322,
        "title": "Explore restoring NO_WORK idle discovery after Action-only dispatch",
        "labels": [
            {"name": "human:approved"},
            {"name": "action:review-implementation"},
        ],
        "body": f"Change: {change}",
    }
    observed: list[bool] = []

    def settled_consequence(_raw: str, **kwargs: object) -> bool:
        observed.append(kwargs.get("formal_result_observed") is True)
        return kwargs.get("formal_result_observed") is True

    monkeypatch.setattr(bridge, "consequence_postconditions_complete", settled_consequence)
    monkeypatch.setattr(
        bridge,
        "_application_job",
        lambda *_args, **_kwargs: bridge.ApplicationCompletion(
            "NONE", "application-completion-none"
        ),
    )

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return comments
        if path.startswith("issues/322/comments?"):
            return comments
        if path == "issues/322":
            return issue
        if path.startswith("issues/322/timeline?"):
            return _frontier_lifecycle([(100, "implement-change", "review-implementation")])
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")
    assert observed == [True]


def test_completed_formal_result_at_safe_ancestor_is_not_resumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "reviewer", "review-archive")
    formal_revision = "b" * 40
    advanced_revision = "a" * 40
    change = "formal-result-safe-ancestor"
    request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T02:00:00Z",
        action="finalize-change",
        role="lead",
        result_kind="archive-ready",
        issue_number=138,
        change=change,
        authorization_revision=REVISION,
    )
    decision = _application_decision_comment(request, comment_id=91)
    formal = _formal_frontier_comment(
        100,
        action="finalize-change",
        role="lead",
        result="archive-ready",
        successor="Reviewer / review-archive",
        request_id=90,
        change=change,
    )
    body = str(formal["body"])
    formal["body"] = (
        body.replace(f"Revision: {REVISION}", f"Revision: {formal_revision}")
        .replace(
            f"Default-Branch-Revision: {REVISION}",
            f"Default-Branch-Revision: {formal_revision}",
        )
        .replace(
            f":{REVISION}\nRepository-derived successor:",
            f":{formal_revision}\nRepository-derived successor:",
        )
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:review-archive"}],
        "body": f"Change: {change}",
    }
    observed_revisions: list[str] = []
    observed_accepted_intent: list[bool] = []

    def fake_postconditions(*_args: object, **kwargs: object) -> bool:
        revision = cast(str, kwargs["current_revision"])
        observed_revisions.append(revision)
        observed_accepted_intent.append(cast(bool, kwargs["accepted_intent"]))
        return revision == formal_revision

    monkeypatch.setattr(bridge, "consequence_postconditions_complete", fake_postconditions)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision, formal]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(100, "finalize-change", "review-archive")])
        if path in {
            f"compare/{REVISION}...{advanced_revision}",
            f"compare/{formal_revision}...{advanced_revision}",
        }:
            base_sha = path.removeprefix("compare/").split("...")[0]
            return {"status": "ahead", "base_commit": {"sha": base_sha}}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=advanced_revision,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion(
        "NONE",
        "application-completion-none",
    )
    assert observed_revisions == [advanced_revision]
    assert observed_accepted_intent == [True]


def test_predecessor_is_not_resumed_after_merged_successor_consumes_carrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(234, "reviewer", "review-archive")
    worker = bridge.parse_worker_result(
        json.dumps(
            {
                "issue_number": 234,
                "role": "reviewer",
                "action": "review-archive",
                "change": "archive-change",
                "result_kind": "pass",
                "evidence_ref": "pr#313@head",
                "result_content": "review pass",
                "requested_effects": [],
            }
        ),
        source,
        authorized_change="archive-change",
    )

    class Observation:
        routing = ("executor", "merge-archive-pr")

    monkeypatch.setattr(bridge, "normalize_github_issue", lambda _issue: Observation())
    monkeypatch.setattr(
        bridge,
        "merged_pr_readiness_complete",
        lambda **kwargs: kwargs["action"] == "merge-archive-pr",
    )

    assert bridge._successor_consequence_supersedes(
        repository="owner/repo",
        token=str(REVISION),
        source=source,
        worker=worker,
        current_issue={},
        change="archive-change",
        current_revision=REVISION,
    )


@pytest.mark.parametrize(
    ("predecessor_disposition", "disposition"),
    [
        ("ACCEPTED", "ACCEPTED"),
        ("ACCEPTED", "REJECTED"),
        ("REJECTED", "REJECTED"),
        (None, "REJECTED"),
    ],
)
def test_completed_predecessor_acceptance_does_not_compete_with_new_frontier(
    disposition: str,
    predecessor_disposition: str | None,
) -> None:
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "recurrence-a-a-new-occurrence"
    predecessor_request = _effect_request_comment(
        comment_id=70,
        created_at="2026-09-18T01:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="more-implementation-required",
        issue_number=138,
        change=change,
    )
    predecessor_decision = _application_decision_comment(
        predecessor_request, comment_id=71, disposition=predecessor_disposition or "ACCEPTED"
    )
    predecessor_frontier = _formal_frontier_comment(
        80,
        action="implement-change",
        role="executor",
        result="more-implementation-required",
        successor="Executor / implement-change",
        request_id=70,
        change=change,
    )
    current_request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T03:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="more-implementation-required",
        issue_number=138,
        change=change,
    )
    current_decision = _application_decision_comment(
        current_request, comment_id=91, disposition=disposition
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:implement-change"}],
        "body": f"Change: {change}",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [predecessor_request, current_request]
        if path.startswith("issues/138/comments?"):
            return [
                *([] if predecessor_disposition is None else [predecessor_decision]),
                predecessor_frontier,
                current_decision,
            ]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(80, "review-implementation", "implement-change")])
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 90",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}]}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 4, 0, tzinfo=UTC),
    )

    if predecessor_disposition != "ACCEPTED":
        # A missing or explicitly rejected owner cannot prove a consequence.
        assert completion.state == "INVALID"
        assert completion.reason == "application-completion-consequence-without-acceptance"
        return
    assert completion.state == ("INVALID" if disposition == "ACCEPTED" else "REJECTED")
    assert completion.reason == (
        "application-completion-recovery-evidence-missing"
        if disposition == "ACCEPTED"
        else "application-completion-rejected"
    )
    assert completion.request_comment_id == 90
    assert completion.job_id is None


def test_current_frontier_reuses_formal_ancestry_after_main_advances() -> None:
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    advanced_revision = "a" * 40
    formal = _formal_frontier_comment(
        100,
        action="implement-change",
        role="executor",
        result="more-implementation-required",
        successor="Executor / implement-change",
        request_id=90,
        change="frontier-main-advance",
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:implement-change"}],
        "body": "Change: frontier-main-advance",
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return []
        if path.startswith("issues/138/comments?"):
            return [formal]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(100, "implement-change", "implement-change")])
        if path == f"compare/{REVISION}...{advanced_revision}":
            return {"status": "ahead", "base_commit": {"sha": REVISION}}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=advanced_revision,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


@pytest.mark.parametrize(
    ("wire", "created_at"),
    [
        ("legacy", "2026-09-18T01:00:00Z"),
        ("native", "2026-09-18T01:00:00Z"),
        ("native-minimal", "2026-09-18T01:00:00Z"),
        ("native-foreign-claim", "2026-09-18T01:00:00Z"),
        ("legacy", "2026-09-18T00:00:00Z"),
        ("native", "2026-09-18T00:00:00Z"),
        ("legacy", "2026-09-17T23:59:59Z"),
        ("native", "2026-09-17T23:59:59Z"),
    ],
)
@pytest.mark.parametrize("run_visible", [True, False])
def test_preaccept_application_cannot_be_redispatched(
    wire: str, created_at: str, run_visible: bool
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at=created_at,
        authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
    )

    if wire != "legacy":
        raw = json.loads(base64.b64decode(str(request["body"]).splitlines()[-1].split(": ", 1)[1]))
        if wire == "native-minimal":
            for field in ("issue_number", "role", "action", "change"):
                del raw[field]
        if wire == "native-foreign-claim":
            raw["issue_number"] = 139
        request["body"] = "WORKER_RESULT\n" + json.dumps(raw)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            if not run_visible:
                return {"workflow_runs": []}
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "in_progress",
                        "run_attempt": 1,
                    }
                ]
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    if created_at == "2026-09-17T23:59:59Z":
        assert completion.state == "NONE"
    elif run_visible and wire in {"legacy", "native"}:
        assert completion.state == "RESUMABLE"
        assert completion.reason == "application-completion-preaccept-in-progress"
    else:
        assert completion.state == "INVALID"
    assert completion.job_id is None


@pytest.mark.parametrize(
    ("decision_kind", "created_at"),
    [
        ("accepted", "2026-09-18T01:00:00Z"),
        ("rejected", "2026-09-18T01:00:00Z"),
        ("foreign-copy", "2026-09-18T01:00:00Z"),
        ("duplicate", "2026-09-18T01:00:00Z"),
        ("wrong-digest", "2026-09-18T01:00:00Z"),
        ("local-conflict", "2026-09-18T01:00:00Z"),
        ("wrong-digest", "2026-09-18T00:00:00Z"),
    ],
)
def test_native_minimal_history_needs_exact_machine_source_binding(
    decision_kind: str, created_at: str
) -> None:
    """A source-less raw comment is not a second owner after its durable decision."""
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at=created_at,
        issue_number=139,
    )
    decision = _application_decision_comment(
        request, disposition="REJECTED" if decision_kind == "rejected" else "ACCEPTED"
    )
    body = str(request["body"])
    raw = json.loads(base64.b64decode(body.splitlines()[-1].split(": ", 1)[1]))
    for field in ("issue_number", "role", "action", "change"):
        del raw[field]
    native_body = "WORKER_RESULT\n" + json.dumps(raw)
    request["body"] = native_body
    decision["body"] = str(decision["body"]).replace(
        hashlib.sha256(body.encode()).hexdigest(), hashlib.sha256(native_body.encode()).hexdigest()
    )
    decision["issue_url"] = "https://api.github.com/repos/owner/repo/issues/" + (
        "140" if decision_kind == "foreign-copy" else "139"
    )
    if decision_kind == "wrong-digest":
        decision["body"] = str(decision["body"]).replace(
            hashlib.sha256(native_body.encode()).hexdigest(), "f" * 64
        )
    local: list[dict[str, object]] = []
    if decision_kind == "local-conflict":
        local = [
            {
                **decision,
                "id": 702,
                "body": str(decision["body"]).replace("Issue: 139", "Issue: 138"),
            }
        ]
    recent = [request, decision]
    if decision_kind == "duplicate":
        recent.append({**decision, "id": 701})

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return recent
        if path.startswith("issues/138/comments?"):
            return local
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": []}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )
    assert completion.state == ("NONE" if decision_kind in {"accepted", "rejected"} else "INVALID")
    if decision_kind == "local-conflict":
        assert completion.reason == "application-completion-preaccept-evidence-unknown"


@pytest.mark.parametrize(
    ("observation", "expected"),
    [
        ("global-cap-mismatch", "NONE"),
        ("exact-cap", "NONE"),
        ("split-fresh-tail", "NONE"),
        ("split-tail-duplicate", "INVALID"),
        ("legacy-global-complete", "NONE"),
        ("late-unrelated", "NONE"),
        ("late-duplicate", "INVALID"),
        ("late-rerun", "INVALID"),
        ("late-attempt-bool", "INVALID"),
        ("late-attempt-float", "INVALID"),
        ("late-page-count-float", "INVALID"),
        ("late-page-count-changed", "INVALID"),
        ("missing", "INVALID"),
        ("short-page", "INVALID"),
        ("duplicate-id", "INVALID"),
        ("invalid-id", "INVALID"),
        ("uncounted", "INVALID"),
        ("saturated-second", "INVALID"),
        ("split-lost-count", "INVALID"),
        ("split-lost-probe-id", "INVALID"),
        ("probe-title", "INVALID"),
        ("probe-live", "INVALID"),
        ("probe-rerun", "INVALID"),
        ("probe-bool-attempt", "INVALID"),
        ("probe-float-attempt", "INVALID"),
        ("probe-missing-title", "INVALID"),
        ("probe-unrelated-change", "NONE"),
        ("cross-window-duplicate", "INVALID"),
        ("event-wrong", "INVALID"),
        ("event-missing", "INVALID"),
        ("unrelated-event-wrong", "INVALID"),
        ("missing-created", "INVALID"),
        ("out-of-window", "INVALID"),
        ("before-own-ingress", "INVALID"),
        ("bad-issue-url", "INVALID"),
        ("edited-ingress", "INVALID"),
        ("missing-ingress-time", "INVALID"),
        ("conflicting-ingress-time", "INVALID"),
        ("contradictory-ingress-copy", "INVALID"),
    ],
)
def test_unbound_application_history_fold(
    observation: str,
    expected: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise the production reducer with fresh causal, counted Action observations."""
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    comment_ids = tuple(range(654, 669))
    ingress_start = "2026-09-18T01:00:00Z"
    later_ingress = "2026-09-18T01:00:01Z"
    requests = [
        {
            "id": comment_id,
            "body": "WORKER_RESULT\n" + json.dumps({"result_kind": "proposal-ready"}),
            "created_at": (created := ingress_start if comment_id == 654 else later_ingress),
            "updated_at": created,
            "issue_url": "https://api.github.com/repos/owner/repo/issues/138",
            "user": {"login": "owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }
        for comment_id in comment_ids
    ]
    local = [dict(requests[0])]
    if observation == "conflicting-ingress-time":
        local[0].update(created_at=later_ingress, updated_at=later_ingress)
    if observation == "contradictory-ingress-copy":
        local[0]["performed_via_github_app"] = {"slug": "other-app"}
    if observation == "edited-ingress":
        requests[-1]["updated_at"] = "2026-09-18T01:00:02Z"
    if observation == "missing-ingress-time":
        del requests[-1]["created_at"]
    if observation == "legacy-global-complete":
        del requests[-1]["updated_at"]
    if observation == "bad-issue-url":
        requests[-1]["issue_url"] = "https://api.github.com/repos/other/repo/issues/138"

    def row(run_id: int, request_id: int, created_at: str) -> dict[str, object]:
        return {
            "id": run_id,
            "display_title": f"Scheduled Agent Application {request_id}",
            "event": "issue_comment",
            "created_at": created_at,
            "head_sha": REVISION,
            "status": "completed",
            "conclusion": "failure",
            "run_attempt": 1,
        }

    run_ids = {9000 + index: comment_id for index, comment_id in enumerate(comment_ids)}
    jobs: list[int] = []
    pages: list[tuple[str, int]] = []
    retrospective_counts: list[int] = []
    saturated = observation.startswith("probe-") or observation in {
        "exact-cap",
        "split-fresh-tail",
        "split-tail-duplicate",
        "saturated-second",
        "split-lost-count",
        "split-lost-probe-id",
        "cross-window-duplicate",
    }
    size = 1000 if saturated else 120
    head = "2026-09-18T01:00:04Z" if saturated else later_ingress

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return requests
        if path.startswith("issues/138/comments?"):
            return local
        if path.startswith("issues/142/comments?"):
            return [{"id": 987, "body": REQUEST_BODY}]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/") and "/runs?" in path:
            params = parse_qs(urlsplit(path).query)
            page = int(params["page"][0])
            bound = params.get("created", [""])[0]
            pages.append((bound, page))
            if not bound:
                if observation == "legacy-global-complete":
                    retrospective_counts.append(len(run_ids))
                    return {
                        "total_count": len(run_ids),
                        "workflow_runs": [
                            row(run_id, comment_id, later_ingress)
                            for run_id, comment_id in run_ids.items()
                        ],
                    }
                # Reproduce the deployed shape: filtered global page reports
                # >1,000 and the unfiltered count is larger by one. Direction
                # in the actual native refusal is unknown.
                total = 1001 if "event" in params else 1002
                retrospective_counts.append(total)
                return {
                    "total_count": total,
                    "workflow_runs": [
                        row(i, i + 150_000, "2026-09-01T00:00:00Z")
                        for i in range((page - 1) * 100 + 1, min(page * 100, total) + 1)
                    ],
                }
            assert path.startswith("actions/workflows/scheduled-agent-application.yml/runs?")
            assert params["event"] == ["issue_comment"]
            assert params["per_page"] == ["100"]
            assert not ({"head_sha", "status", "branch"} & params.keys())
            low, high = (bound[2:], None) if bound.startswith(">=") else bound.split("..")
            rows = [
                row(
                    run_id,
                    comment_id,
                    ingress_start
                    if comment_id == 654 or observation == "before-own-ingress"
                    else head
                    if comment_id == comment_ids[-1] and observation.startswith("probe-")
                    else later_ingress,
                )
                for run_id, comment_id in run_ids.items()
                if observation != "missing" or comment_id != comment_ids[-1]
            ]
            rows.extend(
                row(
                    i,
                    i + 100_000,
                    (
                        later_ingress
                        if observation == "saturated-second"
                        else f"2026-09-18T01:00:0{1 + i % 4}Z"
                    )
                    if saturated
                    else later_ingress,
                )
                for i in range(1, size - len(rows) + 1)
            )
            if jobs:
                if observation in {
                    "late-duplicate",
                    "late-unrelated",
                    "split-fresh-tail",
                    "split-tail-duplicate",
                }:
                    rows.append(
                        row(
                            10_000,
                            comment_ids[-1]
                            if observation in {"late-duplicate", "split-tail-duplicate"}
                            else 109_000,
                            "2026-09-18T02:00:01Z"
                            if observation in {"split-fresh-tail", "split-tail-duplicate"}
                            else head,
                        )
                    )
                if observation in {"late-rerun", "late-attempt-bool", "late-attempt-float"}:
                    changed = next(item for item in rows if item["id"] == max(run_ids))
                    if observation == "late-rerun":
                        changed.update(run_attempt=2, status="in_progress", conclusion=None)
                    else:
                        changed["run_attempt"] = True if observation == "late-attempt-bool" else 1.0
                if observation == "unrelated-event-wrong":
                    rows[-1]["event"] = "workflow_dispatch"
            if observation == "saturated-second":
                rows.extend(row(i, i + 200_000, later_ingress) for i in range(7000, 7030))
            if observation == "split-lost-count" and high is not None:
                rows.pop()
            if observation == "split-lost-probe-id" and high is not None:
                # Keep the count but replace a run observed in the parent probe.
                changed = next(item for item in rows if item["id"] == 983)
                changed["id"] = 30_000
            if observation == "cross-window-duplicate":
                changed = next(item for item in rows if item["created_at"] == head)
                changed["id"] = rows[0]["id"]
            rows = [
                item
                for item in rows
                if low <= str(item["created_at"])
                and (high is None or str(item["created_at"]) <= high)
            ]
            rows.sort(key=lambda item: (str(item["created_at"]), str(item["id"])), reverse=True)
            if observation.startswith("probe-") and bound == f">={ingress_start}":
                # Keep identity and creation invariant while introducing a
                # contradictory observation before bounded leaf pages.
                relevant = next(item for item in rows[:100] if item["id"] == max(run_ids))
                if observation == "probe-title":
                    relevant["display_title"] = "Scheduled Agent Application 100000"
                elif observation == "probe-live":
                    relevant.update(status="in_progress", conclusion=None)
                elif observation == "probe-rerun" and jobs:
                    relevant.update(run_attempt=2, status="in_progress", conclusion=None)
                elif observation == "probe-bool-attempt":
                    relevant["run_attempt"] = True
                elif observation == "probe-float-attempt":
                    relevant["run_attempt"] = 1.0
                elif observation == "probe-missing-title":
                    del relevant["display_title"]
                elif observation == "probe-unrelated-change":
                    unrelated = next(item for item in rows[:100] if item["id"] not in run_ids)
                    unrelated.update(status="in_progress", conclusion=None, run_attempt=2)
            if observation == "duplicate-id":
                rows[-1]["id"] = rows[0]["id"]
            if observation == "invalid-id":
                rows[0]["id"] = 0
            if observation == "event-wrong":
                rows[0]["event"] = "push"
            if observation == "event-missing":
                del rows[0]["event"]
            if observation == "missing-created":
                del rows[0]["created_at"]
            if observation == "out-of-window":
                rows[0]["created_at"] = "2026-09-01T00:00:00Z"
            page_rows = rows[:1000][(page - 1) * 100 : page * 100]
            if observation == "short-page" and page == 2:
                page_rows.pop()
            if observation == "uncounted":
                return {"workflow_runs": page_rows}
            count: int | float = len(rows)
            if observation == "late-page-count-float" and jobs and page == 2:
                count = float(count)
            if observation == "late-page-count-changed" and jobs and page == 2:
                count += 1
            return {"total_count": count, "workflow_runs": page_rows}
        parts = path.split("/")
        if parts[:2] == ["actions", "runs"] and parts[3:] == ["attempts", "1", "jobs"]:
            run_id = int(parts[2])
            jobs.append(run_id)
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": run_id + 100,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        raise AssertionError(path)

    # Drive both the fixed native refusal and a late-duplicate control through
    # the actual CLI and authenticated GET adapter. Only outside source selection
    # and the remote HTTP boundary are faked; the proof and result are real.
    through_cli = observation in {"global-cap-mismatch", "split-tail-duplicate"}
    if through_cli:

        def urlopen(request: Request, *, timeout: int) -> BytesIO:
            assert timeout == 30 and request.get_method() == "GET"
            prefix = "https://api.github.com/repos/owner/repo/"
            assert request.full_url.startswith(prefix)
            return BytesIO(
                json.dumps(read("owner/repo", "token", request.full_url[len(prefix) :])).encode()
            )

        monkeypatch.setattr(bridge, "urlopen", urlopen)
        monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_: None)
        monkeypatch.setattr(
            bridge,
            "classify_dispatch",
            lambda _: _decision("AUTHORIZE", issue_number=138, routing=("lead", "explore-change")),
        )
        monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
        monkeypatch.setenv("GITHUB_TOKEN", "token")
        monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
        event = tmp_path / "event.json"
        event.write_text(json.dumps(_event()), encoding="utf-8")
        result_path = tmp_path / "dispatch-result.json"
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "bridge",
                "--event-path",
                str(event),
                "--revision",
                REVISION,
                "--github-output",
                str(tmp_path / "outputs"),
                "--result-payload",
                str(result_path),
            ],
        )
        assert bridge.main() == 0
        result = bridge.parse_dispatch_result_document(result_path.read_bytes())
        assert result.disposition == ("AUTHORIZE" if expected == "NONE" else "FAIL_CLOSED")
        assert result.request_comment_id == 987 and result.default_branch_revision == REVISION
        if expected == "NONE":
            assert result.issue_number == 138 and result.action == "explore-change"
        else:
            assert result.reason == "application-completion-unbound-transport-unresolved"
        assert result.application_continuation is None and result.qualified_carrier is None
    else:
        completion = bridge.qualify_application_completion(
            "owner/repo",
            "token",
            source=source,
            current_revision=REVISION,
            read=read,
            now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
        )
        assert completion.state == expected
        if expected == "INVALID":
            assert completion.reason == "application-completion-unbound-transport-unresolved"

    untrusted_bound = observation in {
        "bad-issue-url",
        "edited-ingress",
        "missing-ingress-time",
        "conflicting-ingress-time",
        "contradictory-ingress-copy",
    }
    assert bool(retrospective_counts) is (
        untrusted_bound or observation == "legacy-global-complete"
    )
    diagnostic = capsys.readouterr().err
    if expected == "INVALID":
        assert "unbound_application_refusal=" in diagnostic
    else:
        assert "unbound_application_refusal=" not in diagnostic
        assert sorted(jobs) == sorted(run_ids)
        assert (
            pages.count(
                ("" if observation == "legacy-global-complete" else f">={ingress_start}", 1)
            )
            == 2
        )
    if observation == "global-cap-mismatch":
        assert pages == [(f">={ingress_start}", n) for n in (1, 2, 1, 2)]
    if observation in {"exact-cap", "split-fresh-tail"}:
        # Two independent sweeps, disjoint inclusive-second leaves and no page 11.
        assert all(n <= 10 for _, n in pages)
        assert any(".." in bound for bound, _ in pages)
        assert any(bound > f">={ingress_start}" and bound.startswith(">=") for bound, _ in pages)
    if untrusted_bound:
        assert not any(bound for bound, _ in pages) and not jobs
    expected_refusal = {
        "late-duplicate": "recheck:relevant-runs-changed",
        "split-tail-duplicate": "recheck:relevant-runs-changed",
        "late-rerun": "recheck:relevant-runs-changed",
        "late-page-count-float": "recheck:causal-page-count-invalid",
        "late-page-count-changed": "recheck:causal-page-count-invalid",
        "missing": "terminal:application-completion-run-not-yet-observable",
        "short-page": "initial:causal-page-size-mismatch",
        "saturated-second": "initial:causal-second-saturated",
        "split-lost-count": "initial:causal-partition-coverage-mismatch",
        "split-lost-probe-id": "initial:causal-partition-coverage-mismatch",
        "probe-title": "initial:causal-probe-relevant-run-changed",
        "probe-live": "initial:causal-probe-relevant-run-changed",
        "probe-rerun": "recheck:causal-probe-relevant-run-changed",
        "probe-bool-attempt": "initial:causal-probe-relevant-run-changed",
        "probe-float-attempt": "initial:causal-probe-relevant-run-changed",
        "probe-missing-title": "initial:causal-run-title-invalid",
        "cross-window-duplicate": "initial:causal-cross-window-duplicate",
        "before-own-ingress": "initial:candidate-precedes-ingress",
    }.get(observation)
    if expected_refusal is not None:
        assert diagnostic.splitlines() == [f"unbound_application_refusal={expected_refusal}"]


def _completion_matrix_reader(
    requests: list[dict[str, object]],
    *,
    live_ids: set[int] | None = None,
    accepted_ids: set[int] | None = None,
    rejected_ids: set[int] | None = None,
    terminal_conclusion: str = "failure",
) -> bridge.GitHubReader:
    live_ids = set() if live_ids is None else live_ids
    accepted_ids = set() if accepted_ids is None else accepted_ids
    rejected_ids = set() if rejected_ids is None else rejected_ids
    request_ids = [int(cast(int, request["id"])) for request in requests]
    decisions = [
        _application_decision_comment(
            request,
            disposition="ACCEPTED" if int(cast(int, request["id"])) in accepted_ids else "REJECTED",
            comment_id=700 + index,
        )
        for index, request in enumerate(requests)
        if int(cast(int, request["id"])) in accepted_ids
        or int(cast(int, request["id"])) in rejected_ids
    ]
    run_by_request = {request_id: 9000 + index for index, request_id in enumerate(request_ids)}
    runs = [
        {
            "id": run_by_request[cast(int, request["id"])],
            "display_title": f"Scheduled Agent Application {request['id']}",
            "status": "in_progress" if request["id"] in live_ids else "completed",
            "conclusion": None if request["id"] in live_ids else terminal_conclusion,
            "run_attempt": 1,
        }
        for request in requests
    ]

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return requests
        if path.startswith("issues/138/comments?"):
            return decisions
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": runs}
        if path.startswith("actions/runs/") and path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path.startswith("actions/runs/") and path.endswith("/jobs"):
            run_id = int(path.split("/")[2])
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": run_id + 100,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": terminal_conclusion,
                    }
                ],
            }
        raise AssertionError(path)

    return fake_read


@pytest.mark.parametrize(
    ("changed", "expected_state", "expected_reason"),
    [
        (None, "INVALID", "application-completion-execution-exception-requires-lead"),
        (
            "README.md",
            "INVALID",
            "application-completion-execution-exception-requires-lead",
        ),
        (
            "src/investment_strategy/scheduled_agent_application_bridge.py",
            "REJECTED",
            "application-completion-terminal-no-accept",
        ),
    ],
)
def test_preaccept_exception_blocks_unchanged_code_but_recovers_after_application_repair(
    changed: str | None, expected_state: str, expected_reason: str
) -> None:
    """A stable executable defect does not cause hourly semantic redispatch."""

    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request_revision = bridge._APPLICATION_DECISION_PROTOCOL_REVISION
    current_revision = request_revision if changed is None else "a" * 40
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        authorization_revision=request_revision,
    )
    exception_body = "\n".join(
        (
            "EXECUTION_EXCEPTION",
            "Workflow: #138",
            "Change: unset",
            "Action: explore-change",
            "Role: lead",
            f"Revision: {request_revision}",
            "Request-Comment-ID: 654",
            "Run-ID: 9000",
            "Run-Attempt: 1",
            "Exception-Correlation: application:9000:1:654",
            "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED",
            "Classification: UNCLASSIFIED_EXECUTION_EXCEPTION",
        )
    )
    exception_comment = {
        "id": 701,
        "body": exception_body,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    base_read = _completion_matrix_reader([request])

    def read(repository: str, token: str, path: str) -> object:
        if path.startswith("issues/138/comments?"):
            return [exception_comment]
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9000,
                        "display_title": "Scheduled Agent Application 654",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                        "head_sha": request_revision,
                    }
                ]
            }
        if path == f"compare/{request_revision}...{current_revision}":
            return {
                "status": "ahead",
                "base_commit": {"sha": request_revision},
                "files": [{"filename": changed}],
            }
        return base_read(repository, token, path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=current_revision,
        read=read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )
    assert (completion.state, completion.reason) == (expected_state, expected_reason)
    assert completion.request_comment_id == 654


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("bare-sha", "TERMINAL_NO_ACCEPT"),
        ("wrong-repository", "TERMINAL_NO_ACCEPT"),
        ("missing-evidence", "TERMINAL_NO_ACCEPT"),
        ("canonical-stale", "NEEDS_REPAIR"),
        ("not-carrier-review", "NEEDS_REPAIR"),
        ("wrong-action", "NEEDS_REPAIR"),
        ("unavailable-input", "NEEDS_REPAIR"),
        ("edited-input", "NEEDS_REPAIR"),
        ("conflicting-input", "NEEDS_REPAIR"),
        ("unknown-write", "INVALID"),
        ("unobserved-attempt", "NEEDS_REPAIR"),
        ("missing-exception", "TERMINAL_NO_ACCEPT"),
        ("wrong-run-head", "NEEDS_REPAIR"),
        ("late-rerun", "NEEDS_REPAIR"),
        ("late-run-unavailable", "NEEDS_REPAIR"),
        ("late-rerun-advanced", "NEEDS_REPAIR"),
        ("late-run-unavailable-advanced", "NEEDS_REPAIR"),
        ("edited-input-advanced", "NEEDS_REPAIR"),
        ("canonical-stale-advanced", "NEEDS_REPAIR"),
        ("unrelated-exception-advanced", "TERMINAL_NO_ACCEPT"),
        ("already-accepted", "ACCEPTED"),
    ],
)
def test_raw_carrier_review_no_accept_consumes_the_exact_failed_wire(
    case: str, expected: str
) -> None:
    """A failed raw review does not create an EFFECT_REQUEST or a later replay."""

    repository = "owner/repo"
    source = bridge.WorkerRequest(138, "reviewer", "review-openspec")
    revision = "d" * 40
    target = "a" * 40
    current = "b" * 40 if case.endswith("-advanced") else revision
    case = case.removesuffix("-advanced")
    evidence = {
        "wrong-repository": f"https://github.com/another/repo/commit/{target}",
        "missing-evidence": None,
        "canonical-stale": f"https://github.com/{repository}/commit/{target}",
    }.get(case, target)
    body = "WORKER_RESULT\n" + json.dumps(
        {
            "issue_number": 138,
            "role": "reviewer",
            "action": "review-implementation" if case == "wrong-action" else source.action,
            "change": "example-change",
            "result_kind": "blocked" if case == "not-carrier-review" else "findings",
            "evidence_ref": evidence,
            "result_content": "Independent assessment.",
            "requested_effects": [],
        }
    )
    request_time = "2026-11-07T16:51:32Z"
    terminal_time = "2026-11-07T16:53:00Z"
    comment = {
        "id": 654,
        "body": body + (" " if case == "conflicting-input" else ""),
        "created_at": request_time,
        "updated_at": terminal_time if case == "edited-input" else request_time,
        "issue_url": f"https://api.github.com/repos/{repository}/issues/137",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    exception = {
        "id": 700,
        "created_at": terminal_time,
        "updated_at": terminal_time,
        "issue_url": f"https://api.github.com/repos/{repository}/issues/138",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "body": "\n".join(
            (
                "EXECUTION_EXCEPTION",
                "Workflow: #138",
                "Change: example-change",
                "Action: review-openspec",
                "Role: reviewer",
                "Result: execution-exception",
                f"Revision: {revision}",
                "Request-Comment-ID: 654",
                "Run-ID: 9000",
                "Run-Attempt: 1",
                "Exception-Correlation: application:9000:1:654",
                "Attempted-Operation: pre-accept-worker-result-qualification",
                (
                    "Raw-Error: unrelated runtime defect"
                    if case == "unrelated-exception"
                    else "Raw-Error: review target evidence is invalid"
                ),
                (
                    "Mutation-Outcome: UNKNOWN"
                    if case == "unknown-write"
                    else "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED"
                ),
                "Unfinished-Work: pre-accept-worker-result-qualification",
                "Classification: UNCLASSIFIED_EXECUTION_EXCEPTION",
            )
        ),
    }
    issue = {
        "number": 138,
        "state": "open",
        "created_at": "2026-08-01T00:00:00Z",
        "closed_at": None,
        "body": "Change: example-change",
        "labels": [{"name": f"action:{source.action}"}],
    }
    attempt = 2 if case == "unobserved-attempt" else 1
    run = {
        "id": 9000,
        "display_title": "Scheduled Agent Application 654",
        "run_attempt": attempt,
        "status": "completed",
        "conclusion": "failure",
        "head_sha": "c" * 40 if case == "wrong-run-head" else revision,
        "event": "issue_comment",
        "created_at": "2026-11-07T16:51:34Z",
    }
    jobs_observed = False

    def read(_repository: str, _token: str, path: str) -> object:
        nonlocal jobs_observed
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == "actions/runs/9000":
            if jobs_observed and case == "late-run-unavailable":
                return None
            if jobs_observed and case == "late-rerun":
                return {**run, "run_attempt": 2, "status": "in_progress", "conclusion": None}
            return run
        if path == f"actions/runs/9000/attempts/{attempt}/jobs":
            jobs_observed = True
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 1,
                        "name": "apply",
                        "run_attempt": attempt,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        if path == "issues/comments/654":
            return None if case == "unavailable-input" else comment
        if current != revision and path == f"compare/{revision}...{current}":
            return {
                "status": "ahead",
                "base_commit": {"sha": revision},
                "files": [
                    {"filename": "src/investment_strategy/scheduled_agent_application_bridge.py"},
                ],
            }
        raise AssertionError(path)

    decisions = (
        {654: (replace(_accepted_carrier_record(), request_comment_id=654),)}
        if case == "already-accepted"
        else {}
    )
    assert (
        bridge._classify_ingress_candidate(
            repository=repository,
            token="token",  # noqa: S106 - fixture-only test credential
            source=source,
            candidate=bridge._IngressCandidate(654, body, request_time, None, None),
            decisions_by_request=decisions,
            issue_comments=() if case == "missing-exception" else (exception,),
            current_revision=current,
            read=read,
            current_issue=issue,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("malformed", "TERMINAL_NO_ACCEPT"),
        ("valid-worker", "NEEDS_REPAIR"),
        ("wrong-head", "NEEDS_REPAIR"),
        ("missing-stage", "NEEDS_REPAIR"),
        ("wrong-result", "NEEDS_REPAIR"),
        ("wrong-change", "NEEDS_REPAIR"),
        ("missing-correlation", "NEEDS_REPAIR"),
        ("missing-attempt", "NEEDS_REPAIR"),
        ("write-unknown", "INVALID"),
        ("already-accepted", "ACCEPTED"),
    ],
)
def test_native_malformed_worker_preaccept_exception_retires_without_main_advance(
    case: str, expected: str
) -> None:
    """The #322-style invalid typed result is terminal before ACCEPT, not a code retry."""

    source = bridge.WorkerRequest(322, "executor", "implement-change")
    revision = "90a8d36202e6c7422fe3a0f937769ed0574807e8"
    request = _effect_request_comment(
        comment_id=6710179912,
        created_at="2026-11-07T16:51:32Z",
        action=source.action,
        role=source.role,
        result_kind="ready",
        issue_number=source.issue_number,
        change="restore-no-work-idle-discovery",
        authorization_revision=revision,
    )
    body = cast(str, request["body"])
    encoded = body.split("\n")[-1].removeprefix("Worker-Result-B64: ")
    worker = json.loads(base64.b64decode(encoded))
    worker["evidence_ref"] = (
        "pr#429@head"
        if case == "valid-worker"
        else "PR #429 source-and-tests blob manifest, nine exact file preimages"
    )
    raw = json.dumps(worker, sort_keys=True, separators=(",", ":"))
    request["body"] = body.replace(encoded, base64.b64encode(raw.encode()).decode())
    correlation_line = (
        "Dispatch-Correlation: "
        + bridge.dispatch_correlation_for("owner/repo", source, revision)
        + "\n"
    )
    request["body"] = cast(str, request["body"]).replace(
        f"Authorization-Revision: {revision}\n",
        f"Authorization-Revision: {revision}\n" + correlation_line,
    )
    if case == "missing-correlation":
        request["body"] = cast(str, request["body"]).replace(
            correlation_line,
            "",
        )
    ingress = bridge.parse_application_request(cast(str, request["body"]))
    assert ingress is not None
    exception = {
        "id": 6710189306,
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "body": "\n".join(
            (
                "EXECUTION_EXCEPTION",
                "Workflow: #322",
                "Change: restore-no-work-idle-discovery",
                "Action: implement-change",
                "Role: executor",
                "Result: execution-exception",
                f"Revision: {revision}",
                "Request-Comment-ID: 6710179912",
                "Run-ID: 42393397526",
                "Run-Attempt: 1",
                "Exception-Correlation: application:42393397526:1:6710179912",
                "Attempted-Operation: pre-accept-worker-result-qualification",
                "Raw-Error: result evidence reference is invalid",
                "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED",
                "Unfinished-Work: pre-accept-worker-result-qualification",
                "Classification: UNCLASSIFIED_EXECUTION_EXCEPTION",
            )
        ),
    }
    if case == "missing-stage":
        exception["body"] = cast(str, exception["body"]).replace(
            "Attempted-Operation: pre-accept-worker-result-qualification",
            "Attempted-Operation: later-effect-application",
        )
    if case == "wrong-result":
        exception["body"] = cast(str, exception["body"]).replace(
            "Result: execution-exception", "Result: success"
        )
    if case == "wrong-change":
        exception["body"] = cast(str, exception["body"]).replace(
            "Change: restore-no-work-idle-discovery", "Change: another-change"
        )
    if case == "write-unknown":
        exception["body"] = cast(str, exception["body"]).replace(
            "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED", "Mutation-Outcome: UNKNOWN"
        )

    current_issue: dict[str, object] = {
        "number": 322,
        "state": "open",
        "created_at": "2026-08-01T00:00:00Z",
        "closed_at": None,
        "body": "Change: restore-no-work-idle-discovery",
        "labels": [{"name": "action:implement-change"}],
    }

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 42393397526,
                        "display_title": "Scheduled Agent Application 6710179912",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 2 if case == "missing-attempt" else 1,
                        "head_sha": "f" * 40 if case == "wrong-head" else revision,
                    }
                ]
            }
        if (
            path
            == f"actions/runs/42393397526/attempts/{2 if case == 'missing-attempt' else 1}/jobs"
        ):
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 1,
                        "name": "apply",
                        "run_attempt": 2 if case == "missing-attempt" else 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        if path == "issues/322":
            return current_issue
        raise AssertionError(path)

    candidate = bridge._IngressCandidate(
        6710179912,
        cast(str, request["body"]),
        "2026-11-07T16:51:32Z",
        revision,
        ingress,
    )
    decisions = (
        {
            6710179912: (
                replace(
                    _accepted_carrier_record(),
                    request_comment_id=6710179912,
                    authorization_revision=revision,
                ),
            )
        }
        if case == "already-accepted"
        else {}
    )
    assert (
        bridge._classify_ingress_candidate(
            repository="owner/repo",
            token="token",  # noqa: S106 - fixture-only test credential
            source=source,
            candidate=candidate,
            decisions_by_request=decisions,
            issue_comments=(exception,),
            current_revision=revision,
            read=read,
            current_issue=current_issue,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("attempts", "latest_attempt", "repaired", "expected"),
    [
        ((1, 2), 2, False, "BLOCKED"),
        ((1, 2), 2, True, "REPAIRED"),
        ((1,), 2, True, "REPAIRED"),
        ((1, 1), 2, True, "INVALID"),
        ((1, 3), 2, True, "INVALID"),
    ],
)
def test_preaccept_execution_exception_distinguishes_reruns_from_duplicate_receipts(
    attempts: tuple[int, ...], latest_attempt: int, repaired: bool, expected: str
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    revision = bridge._APPLICATION_DECISION_PROTOCOL_REVISION
    current_revision = "a" * 40 if repaired else revision
    comments = []
    for index, attempt in enumerate(attempts):
        comments.append(
            {
                "id": 800 + index,
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "body": "\n".join(
                    (
                        "EXECUTION_EXCEPTION",
                        "Workflow: #138",
                        "Change: unset",
                        "Action: explore-change",
                        "Role: lead",
                        f"Revision: {revision}",
                        "Request-Comment-ID: 654",
                        "Run-ID: 9000",
                        f"Run-Attempt: {attempt}",
                        f"Exception-Correlation: application:9000:{attempt}:654",
                        "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED",
                        "Classification: UNCLASSIFIED_EXECUTION_EXCEPTION",
                    )
                ),
            }
        )

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9000,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": latest_attempt,
                    }
                ]
            }
        if path == f"compare/{revision}...{current_revision}":
            return {
                "status": "ahead",
                "base_commit": {"sha": revision},
                "files": [
                    {"filename": "src/investment_strategy/scheduled_agent_application_bridge.py"}
                ],
            }
        raise AssertionError(path)

    result = bridge._preaccept_exception_repair_status(
        repository="owner/repo",
        token=REVISION,
        source=source,
        request_comment_id=654,
        issue_comments=tuple(comments),
        current_revision=current_revision,
        read=read,
    )
    assert result == expected


@pytest.mark.parametrize("count", (1, 2, 3))
@pytest.mark.parametrize("terminal_conclusion", ("failure", "cancelled", "timed_out", "skipped"))
def test_terminal_preactcept_candidates_do_not_compete_by_raw_cardinality(
    count: int, terminal_conclusion: str
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    requests = [
        _effect_request_comment(
            comment_id=654 + index,
            created_at=f"2026-09-18T01:0{index}:00Z",
            authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        )
        for index in range(count)
    ]

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=_completion_matrix_reader(requests, terminal_conclusion=terminal_conclusion),
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "REJECTED"
    assert completion.reason == "application-completion-terminal-no-accept"
    assert completion.state != "AMBIGUOUS"


@pytest.mark.parametrize("wire", ["legacy", "native"])
def test_same_second_preaccept_releases_on_exact_terminal_evidence(wire: str) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T00:00:00Z",
        authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
    )
    if wire == "native":
        raw = base64.b64decode(str(request["body"]).splitlines()[-1].split(": ", 1)[1])
        request["body"] = "WORKER_RESULT\n" + raw.decode("utf-8")

    for live_ids, expected in [({654}, "RESUMABLE"), (set(), "REJECTED")]:
        completion = bridge.qualify_application_completion(
            "owner/repo",
            "token",
            source=source,
            current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
            read=_completion_matrix_reader([request], live_ids=live_ids),
            now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
        )
        assert completion.state == expected
        assert completion.request_comment_id == 654
        if not live_ids:
            assert completion.reason == "application-completion-terminal-no-accept"


def test_terminal_preactcept_candidate_survives_archived_authorization_revision() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        authorization_revision="5ef5fd95e57c563a03a96df85248cdb4f3c5f502",
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9000,
                        "display_title": "Scheduled Agent Application 654",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/9000/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 9100,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        if path.startswith("compare/"):
            raise OSError("archived commit is no longer observable")
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "REJECTED"
    assert completion.reason == "application-completion-terminal-no-accept"


def test_terminal_noise_plus_one_live_candidate_waits_for_live_ingress() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    requests = [
        _effect_request_comment(
            comment_id=654 + index,
            created_at=f"2026-09-18T01:0{index}:00Z",
            authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        )
        for index in range(3)
    ]

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=_completion_matrix_reader(requests, live_ids={656}),
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "RESUMABLE"
    assert completion.reason == "application-completion-preaccept-in-progress"
    assert completion.request_comment_id == 656


def test_rejected_noise_plus_one_live_candidate_does_not_release_ownership() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    requests = [
        _effect_request_comment(
            comment_id=654 + index,
            created_at=f"2026-09-18T01:0{index}:00Z",
            authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        )
        for index in range(3)
    ]

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=_completion_matrix_reader(
            requests,
            live_ids={656},
            rejected_ids={654, 655},
        ),
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "RESUMABLE"
    assert completion.request_comment_id == 656


def test_terminal_noise_plus_one_accepted_intent_owns_continuation() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    requests = [
        _effect_request_comment(
            comment_id=654 + index,
            created_at=f"2026-09-18T01:0{index}:00Z",
            authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        )
        for index in range(3)
    ]

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=_completion_matrix_reader(requests, accepted_ids={654}),
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-recovery-evidence-missing"
    assert completion.request_comment_id == 654
    assert completion.job_id is None


def test_deleted_ingress_after_accept_uses_immutable_intent() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
    )
    decision = _application_decision_comment(request)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return []
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "in_progress",
                        "run_attempt": 1,
                    }
                ]
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "RESUMABLE"
    assert completion.request_comment_id == 654
    assert completion.reason == "application-completion-in-progress"


def test_edited_ingress_after_accept_cannot_block_immutable_intent() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    original = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
    )
    edited = {**original, "body": "EFFECT_REQUEST\nmalformed-after-accept"}
    decision = _application_decision_comment(original)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [edited]
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "in_progress",
                        "run_attempt": 1,
                    }
                ]
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "RESUMABLE"
    assert completion.request_comment_id == 654
    assert completion.reason == "application-completion-in-progress"


def test_missing_acceptance_is_not_resumed_before_semantic_replay() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": []}
        if path.startswith("compare/"):
            return {}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-preaccept-evidence-unknown"


@pytest.mark.parametrize(
    "encoding",
    ["legacy-envelope", "raw-source", "malformed-json", "obsolete-identity", "truncated"],
)
@pytest.mark.parametrize("admitted", [True, False])
def test_unrelated_legacy_ingress_does_not_own_current_occurrence(
    encoding: str, admitted: bool
) -> None:
    """Source filtering cannot substitute for independently qualified occurrence evidence."""
    source = bridge.WorkerRequest(138, "lead", "explore-change")

    def legacy_comment(comment_id: int, lines: tuple[str, ...]) -> dict[str, object]:
        return {
            "id": comment_id,
            "body": "\n".join(("EFFECT_REQUEST", *lines)),
            "created_at": "2026-09-18T00:59:00Z",
            "user": {"login": "owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }

    if encoding == "raw-source":
        unrelated = legacy_comment(
            652, ("Workflow: #234", "Action: resolve-question", "Worker-Result: legacy raw payload")
        )
    elif encoding == "legacy-envelope":
        original = _effect_request_comment(
            comment_id=653, created_at="2026-09-18T00:59:00Z", issue_number=999
        )
        body = original["body"]
        assert isinstance(body, str)
        unrelated = legacy_comment(
            653,
            (
                "Dispatch-Request-Comment-ID: 100",
                "Dispatch-Run-ID: 200",
                body.splitlines()[2],
            ),
        )
    else:
        if encoding == "malformed-json":
            raw = (
                '{"issue_number": 999, "role": "executor", "action": "merge-pr", '
                '"result_content": "unterminated'
            )
        elif encoding == "obsolete-identity":
            raw = json.dumps(
                {
                    "issue_nuber": 998,
                    "role": "executor",
                    "action": "merge-pr",
                    "result_content": "obsolete action vocabulary",
                    "requested_effects": [],
                }
            )
        else:
            raw = json.dumps(
                {
                    "issue_number": 999,
                    "role": "lead",
                    "action": "explore-change",
                    "result_content": "historical payload " + ("x" * 7000),
                    "requested_effects": [],
                },
                separators=(",", ":"),
            )
        encoded = base64.b64encode(raw.encode()).decode("ascii")
        if encoding == "truncated":
            encoded = encoded[:160] + "..."
        unrelated = legacy_comment(
            659,
            (
                "Dispatch-Request-Comment-ID: 100",
                "Dispatch-Decision-Comment-ID: 200",
                f"Worker-Result-B64: {encoded}",
            ),
        )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [unrelated]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission() if admitted else []
        # Foreign ingress must not trigger a source-local run/authorization read.
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    expected = (
        bridge.ApplicationCompletion("NONE", "application-completion-none")
        if admitted
        else bridge.ApplicationCompletion(
            "INVALID", "application-completion-current-frontier-invalid"
        )
    )
    assert completion == expected


@pytest.mark.parametrize("admission", ["valid", "missing", "wrong", "ambiguous"])
def test_preactivation_empty_ingress_requires_qualified_frontier(
    admission: str,
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    timeline = _preactivation_admission()
    if admission == "missing":
        timeline = []
    elif admission == "wrong":
        timeline[0]["label"] = {"name": "action:propose-change"}
    elif admission == "ambiguous":
        timeline.append(
            {
                "id": 43,
                "event": "labeled",
                "created_at": "2026-09-18T00:00:01Z",
                "label": {"name": "action:propose-change"},
            }
        )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return []
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return timeline
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )
    expected = (
        bridge.ApplicationCompletion("NONE", "application-completion-none")
        if admission == "valid"
        else bridge.ApplicationCompletion(
            "INVALID", "application-completion-current-frontier-invalid"
        )
    )
    assert completion == expected


def test_preactivation_ingress_before_routing_admission_is_historical() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    historical = _effect_request_comment(
        comment_id=653,
        created_at="2026-09-17T23:59:59Z",
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [historical]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


def test_unbound_terminal_transport_is_inert_history() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    unbound = {
        "id": 654,
        "body": "EFFECT_REQUEST\nlegacy malformed transport",
        "created_at": "2026-09-18T01:00:00Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [unbound]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9654,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/9654/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 9754,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion("NONE", "application-completion-none")


def test_unbound_live_transport_blocks_without_source_ownership() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    unbound = {
        "id": 655,
        "body": "EFFECT_REQUEST\nlegacy malformed transport",
        "created_at": "2026-09-18T01:00:00Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [unbound]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9655,
                        "display_title": "Scheduled Agent Application 655",
                        "status": "in_progress",
                        "run_attempt": 1,
                    }
                ]
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion(
        "INVALID",
        "application-completion-unbound-transport-unresolved",
    )


def test_raw_current_source_request_is_classified_after_source_binding() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = {
        "id": 656,
        "body": "\n".join(
            (
                "EFFECT_REQUEST",
                "Workflow: #138",
                "Action: explore-change",
                "Worker-Result: legacy raw payload",
            )
        ),
        "created_at": "2026-09-18T01:00:00Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 9656,
                        "display_title": "Scheduled Agent Application 656",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/9656/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 9756,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion(
        "REJECTED",
        "application-completion-terminal-no-accept",
        request_comment_id=656,
    )


def test_same_source_malformed_legacy_request_still_fails_closed() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    malformed = _effect_request_comment(
        comment_id=653,
        created_at="2026-09-18T00:59:00Z",
    )
    body = malformed["body"]
    assert isinstance(body, str)
    encoded = body.splitlines()[2].removeprefix("Worker-Result-B64: ")
    malformed["body"] = "\n".join(
        (
            "EFFECT_REQUEST",
            "Dispatch-Request-Comment-ID: 100",
            "Dispatch-Run-ID: 200",
            f"Worker-Result-B64: {encoded}",
        )
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [malformed]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": []}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-preaccept-evidence-unknown"


def test_protocol_request_without_acceptance_returns_source_ownership() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-19T06:08:00Z",
        authorization_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
    )

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return []
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": []}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=fake_read,
        now=datetime(2026, 9, 19, 7, 0, tzinfo=UTC),
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-preaccept-evidence-unknown"


def test_preprotocol_inert_request_is_retired_without_semantic_replay() -> None:
    source = bridge.WorkerRequest(234, "lead", "resolve-question")
    legacy_revision = "6ffd99baee9289090b5c2178a5ce6801d8f1f335"
    change = "source-decision-explore-materialization"
    request = _effect_request_comment(
        comment_id=5729806158,
        created_at="2026-09-18T12:09:34Z",
        action="resolve-question",
        role="lead",
        result_kind="ready-for-openspec-review",
        issue_number=234,
        change=change,
        authorization_revision=legacy_revision,
    )
    issue = {
        "number": 234,
        "state": "open",
        "created_at": "2026-09-09T10:59:41Z",
        "closed_at": None,
        "labels": [{"name": "action:resolve-question"}],
        "body": f"Change: {change}",
    }
    predecessor = {
        "id": 10,
        "body": "\n".join(
            (
                "ACTION_RESULT",
                "Workflow: #234",
                f"Change: {change}",
                "Role: executor",
                "Action: implement-change",
                "Result: SPEC_BLOCKER",
                f"Revision: {bridge._APPLICATION_DECISION_PROTOCOL_REVISION}",
                f"Default-Branch-Revision: {bridge._APPLICATION_DECISION_PROTOCOL_REVISION}",
                "Application-Correlation: "
                f"application:1:234:{change}:executor:implement-change:spec-blocker:"
                f"{bridge._APPLICATION_DECISION_PROTOCOL_REVISION}",
                "Repository-derived successor: Lead / resolve-question",
            )
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    predecessor_timeline = [
        {"id": 10, "event": "commented", "created_at": "2026-09-18T12:00:00Z"},
        {
            "id": 11,
            "event": "unlabeled",
            "created_at": "2026-09-18T12:00:01Z",
            "label": {"name": "action:implement-change"},
        },
        {
            "id": 12,
            "event": "labeled",
            "created_at": "2026-09-18T12:00:01Z",
            "label": {"name": "action:resolve-question"},
        },
    ]

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/234/comments?"):
            return [predecessor]
        if path.startswith("issues/234/timeline?"):
            return predecessor_timeline
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 5729806158",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        if path == f"compare/{legacy_revision}...{bridge._APPLICATION_DECISION_PROTOCOL_REVISION}":
            return {"status": "ahead", "base_commit": {"sha": legacy_revision}}
        if path == "issues/234":
            return issue
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=bridge._APPLICATION_DECISION_PROTOCOL_REVISION,
        read=fake_read,
        now=datetime(2026, 9, 19, 7, 0, tzinfo=UTC),
    )

    assert completion.state == "REJECTED"
    assert completion.reason == "application-completion-rejected"
    assert completion.request_comment_id == 5729806158


def test_one_accepted_intent_is_resumed_before_semantic_replay() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
    )
    decision = _application_decision_comment(request)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 654",
                        "status": "completed",
                        "run_attempt": 1,
                    }
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}]}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-recovery-evidence-missing"
    assert completion.request_comment_id == 654
    assert completion.job_id is None


@pytest.mark.parametrize(
    (
        "current_action",
        "application_run_count",
        "accepted_decision_count",
        "trusted_accepted_decision",
        "expected",
    ),
    (
        (
            "propose-change",
            1,
            1,
            True,
            ("INVALID", "application-completion-recovery-evidence-missing"),
        ),
        (
            "propose-change",
            2,
            1,
            True,
            ("INVALID", "application-completion-run-identity-ambiguous"),
        ),
        (
            "propose-change",
            1,
            2,
            True,
            ("AMBIGUOUS", "application-completion-invalid-frontier-accepted-intents-ambiguous"),
        ),
        (
            "review-openspec",
            1,
            1,
            True,
            ("INVALID", "application-completion-current-frontier-invalid"),
        ),
        (
            "propose-change",
            1,
            1,
            False,
            ("INVALID", "application-completion-current-frontier-invalid"),
        ),
    ),
)
def test_current_accepted_application_stops_replaying_after_repeated_failed_attempt(
    current_action: str,
    application_run_count: int,
    accepted_decision_count: int,
    trusted_accepted_decision: bool,
    expected: tuple[str, str],
) -> None:
    """Stop replay after the exact production prefix has already been retried."""

    current_revision = "e617a05ada51af9ff8f20697bbf07c4bfc8ec19e"
    authorization_revision = "2e00e236f24ba41302c9ba18c685acdf4cebe4ed"
    source = bridge.WorkerRequest(322, "lead", "propose-change")

    def request(comment_id: int, action: str, result_kind: str) -> dict[str, object]:
        item = _effect_request_comment(
            comment_id=comment_id,
            created_at="2026-09-22T16:51:57Z",
            issue_number=322,
            action=action,
            role="lead",
            result_kind=result_kind,
            authorization_revision=authorization_revision,
        )
        body = cast(str, item["body"])
        lines = body.splitlines()
        raw = base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")).decode("utf-8")
        worker = json.loads(raw)
        worker["_semantic_intent_version"] = 2
        encoded = base64.b64encode(
            json.dumps(worker, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        item["body"] = "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}"))
        return item

    explore_request = request(5780481954, "explore-change", "proposal-ready")
    explore_decision = _application_decision_comment(
        explore_request,
        comment_id=5780489187,
    )
    explore_decision["created_at"] = "2026-09-22T16:52:28Z"
    explore_result = _formal_frontier_comment(
        5780489851,
        action="explore-change",
        role="lead",
        result="proposal-ready",
        successor="Lead / propose-change",
        request_id=5780481954,
        change="unset",
        issue_number=322,
        revision=current_revision,
    )
    explore_result["created_at"] = "2026-09-22T16:52:31Z"

    accepted_request = request(5781255019, "propose-change", "ready-for-openspec-review")
    accepted_decision = _application_decision_comment(
        accepted_request,
        comment_id=5781260361,
    )
    accepted_decision["created_at"] = "2026-09-22T17:48:32Z"
    if not trusted_accepted_decision:
        accepted_decision["user"] = {"login": "attacker"}
        accepted_decision.pop("performed_via_github_app", None)
    # This is the observed current GitHub ACTION_RESULT: its application
    # correlation is absent, so it cannot qualify the accepted intent.
    uncorrelated_result = {
        "id": 5781309198,
        "created_at": "2026-09-22T17:52:19Z",
        "body": "\n".join(
            (
                "ACTION_RESULT",
                "Workflow: #322",
                "Change: unset",
                "Role: lead",
                "Action: propose-change",
                "Result: READY_FOR_OPENSPEC_REVIEW",
                f"Revision: {current_revision}",
                f"Default-Branch-Revision: {current_revision}",
                "Evidence: ACTION_RESULT Workflow: #322 Change: unset",
            )
        ),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    issue = {
        "number": 322,
        "title": "Explore restoring NO_WORK idle discovery after Action-only dispatch",
        "state": "open",
        "created_at": "2026-09-22T15:39:54Z",
        "closed_at": None,
        "labels": [{"name": f"action:{current_action}"}],
        "body": "Change: unset",
    }
    lifecycle = [
        {
            "id": 31612089246,
            "event": "labeled",
            "created_at": "2026-09-22T15:39:56Z",
            "label": {"name": "action:explore-change"},
        },
        {"id": 5780489187, "event": "commented", "created_at": "2026-09-22T16:52:28Z"},
        {"id": 5780489851, "event": "commented", "created_at": "2026-09-22T16:52:31Z"},
        {
            "id": 31616529231,
            "event": "unlabeled",
            "created_at": "2026-09-22T16:52:34Z",
            "label": {"name": "action:explore-change"},
        },
        {
            "id": 31616529287,
            "event": "labeled",
            "created_at": "2026-09-22T16:52:34Z",
            "label": {"name": "action:propose-change"},
        },
        {"id": 5781260361, "event": "commented", "created_at": "2026-09-22T17:48:32Z"},
        {"id": 5781309198, "event": "commented", "created_at": "2026-09-22T17:52:19Z"},
        {
            "id": 31620014721,
            "event": "unlabeled",
            "created_at": "2026-09-22T17:52:21Z",
            "label": {"name": "action:propose-change"},
        },
        {
            "id": 31620014750,
            "event": "labeled",
            "created_at": "2026-09-22T17:52:21Z",
            "label": {"name": "action:review-openspec"},
        },
        {
            "id": 31647225754,
            "event": "unlabeled",
            "created_at": "2026-09-23T03:05:36Z",
            "label": {"name": "action:review-openspec"},
        },
        {
            "id": 31647225775,
            "event": "labeled",
            "created_at": "2026-09-23T03:05:36Z",
            "label": {"name": "action:propose-change"},
        },
    ]

    issue_comment_list = [explore_decision, explore_result, accepted_decision, uncorrelated_result]
    if accepted_decision_count == 2:
        issue_comment_list.append(
            {
                **accepted_decision,
                "id": 5781260362,
                "created_at": "2026-09-22T17:48:33Z",
            }
        )
    application_run_reads = 0

    def fake_read(_repository: str, _token: str, path: str) -> object:
        nonlocal application_run_reads
        if path.startswith("issues/comments?"):
            return [explore_request, accepted_request]
        if path.startswith("issues/322/comments?"):
            return issue_comment_list
        if path == "issues/322":
            return issue
        if path.startswith("issues/322/timeline?"):
            return lifecycle
        if path.startswith("compare/"):
            base = path.removeprefix("compare/").split("...", 1)[0]
            return {"status": "ahead", "base_commit": {"sha": base}}
        if path.startswith("actions/workflows/"):
            application_run_reads += 1
            return {
                "workflow_runs": [
                    {
                        "id": 35762997171 + index,
                        "display_title": "Scheduled Agent Application 5781255019",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 6,
                    }
                    for index in range(application_run_count)
                ]
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == "actions/runs/35762997171/attempts/6/jobs":
            return {
                "total_count": 1,
                "jobs": [{"id": 107028234822, "name": "apply", "run_attempt": 6}],
            }
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=current_revision,
        read=fake_read,
        now=datetime(2026, 9, 23, 4, 0, tzinfo=UTC),
    )

    assert (completion.state, completion.reason) == expected
    if expected[0] == "RESUMABLE":
        assert completion.request_comment_id == 5781255019
        assert completion.job_id == 107028234822
    elif expected[1] in {
        "application-completion-run-identity-ambiguous",
        "application-completion-rerun-limit",
        "application-completion-continuation-required",
        "application-completion-recovery-evidence-missing",
    }:
        assert application_run_reads > 0
    else:
        assert application_run_reads == 0


def test_live_322_accepted_request_does_not_resume_completed_failed_application_job() -> None:
    """A repeated #322 application attempt must stop the scheduled retry loop."""

    fixture_path = Path(__file__).parent / "fixtures" / "issue322-application-recovery.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    revision = cast(str, fixture["source_revision"])
    request = cast(dict[str, object], fixture["request_comment"])
    issue = cast(dict[str, object], fixture["issue"])
    issue_comments = cast(list[dict[str, object]], fixture["issue_comments"])
    lifecycle = cast(list[dict[str, object]], fixture["timeline"])
    comparisons = cast(dict[str, dict[str, object]], fixture["comparisons"])
    run = cast(dict[str, object], fixture["application_run"])
    job = cast(dict[str, object], fixture["application_job"])
    request_id = cast(int, request["id"])
    run_id = cast(int, run["id"])
    job_id = cast(int, job["id"])
    source = bridge.WorkerRequest(322, "lead", "resolve-question")
    observed: list[str] = []

    def fake_read(_repository: str, _token: str, path: str) -> object:
        observed.append(path)
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/322/comments?"):
            return issue_comments
        if path == "issues/322":
            return issue
        if path.startswith("issues/322/timeline?"):
            return lifecycle
        if path.startswith("compare/"):
            base = path.removeprefix("compare/").split("...", 1)[0]
            if base == revision:
                return {
                    "status": "identical",
                    "base_commit": {"sha": revision},
                    "ahead_by": 0,
                    "behind_by": 0,
                    "files": [],
                }
            return comparisons[base]
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path.endswith("/artifacts?per_page=100"):
            return {"total_count": 0, "artifacts": []}
        if path == f"actions/runs/{run_id}/attempts/{run['run_attempt']}/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=run["run_attempt"])]}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "royhsu-work/investment-strategy",
        "fixture",
        source=source,
        current_revision=revision,
        read=fake_read,
        now=datetime(2026, 9, 24, 13, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion(
        "INVALID",
        "application-completion-recovery-evidence-missing",
        request_comment_id=request_id,
    )
    assert request_id == 5810765007
    assert run_id == 35976411803
    assert job_id == 107664011251
    assert run["run_attempt"] == 7
    assert any(path.startswith("actions/workflows/") for path in observed)
    assert f"actions/runs/{run_id}/attempts/{run['run_attempt']}/jobs" in observed


def test_new_evidence_continues_past_the_former_attempt_threshold() -> None:
    source = bridge.WorkerRequest(322, "lead", "resolve-question")
    request = _effect_request_comment(
        comment_id=5810765007,
        created_at="2026-09-23T03:00:00Z",
        issue_number=322,
        action=source.action,
        role=source.role,
        result_kind="ready-for-openspec-review",
    )
    decision = _application_decision_comment(request, comment_id=5810765008)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/322/comments?"):
            return [decision]
        if path.startswith("issues/comments?"):
            return []
        raise AssertionError(path)

    accepted_sha256 = hashlib.sha256(cast(str, decision["body"]).encode("utf-8")).hexdigest()
    predecessor = bridge.ApplicationRecoveryArtifact(
        run_id=7001,
        run_attempt=1,
        job_id=7002,
        artifact_id=7003,
        artifact_digest="sha256:" + "1" * 64,
        request_comment_id=5810765007,
        accepted_decision_sha256=accepted_sha256,
        failure_evidence_sha256="2" * 64,
        recovery_episode_sha256="3" * 64,
        recovery_attempt=4,
        continuation_eligible=True,
        document={"prior_failure_evidence_sha256": ["6" * 64, "7" * 64, "8" * 64]},
    )
    body = bridge._application_continuation_body(
        repository="owner/repo",
        token=REVISION,
        source=source,
        request_comment_id=5810765007,
        predecessor_evidence=predecessor,
        read=fake_read,
    )

    assert body is not None
    parsed = bridge.parse_application_continuation_request(body)
    assert parsed is not None
    assert parsed.issue_number == source.issue_number
    assert parsed.original_request_comment_id == 5810765007
    assert (
        parsed.accepted_decision_sha256
        == hashlib.sha256(cast(str, decision["body"]).encode("utf-8")).hexdigest()
    )

    repeated = bridge.ApplicationRecoveryArtifact(
        run_id=7002,
        run_attempt=1,
        job_id=7003,
        artifact_id=7004,
        artifact_digest="sha256:" + "4" * 64,
        request_comment_id=5810765007,
        accepted_decision_sha256=accepted_sha256,
        failure_evidence_sha256="2" * 64,
        recovery_episode_sha256="3" * 64,
        recovery_attempt=5,
        continuation_eligible=True,
        document={"prior_failure_evidence_sha256": ["6" * 64, "7" * 64, "8" * 64, "2" * 64]},
    )
    assert (
        bridge._application_continuation_body(
            repository="owner/repo",
            token=REVISION,
            source=source,
            request_comment_id=5810765007,
            predecessor_evidence=repeated,
            read=fake_read,
        )
        is None
    )

    # The source Issue contains no continuation; another Runtime shard has
    # already consumed the exact predecessor. Never emit its correlation twice.
    already_consumed = _trusted_connector_comment(901, body)

    def cross_shard_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/322/comments?"):
            return [decision]
        if path.startswith("issues/comments?"):
            return [already_consumed]
        raise AssertionError(path)

    assert (
        bridge._application_continuation_body(
            repository="owner/repo",
            token=REVISION,
            source=source,
            request_comment_id=5810765007,
            predecessor_evidence=predecessor,
            read=cross_shard_read,
        )
        is None
    )


def test_rejected_intent_returns_ownership_to_later_semantic_dispatch() -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
    )
    decision = _application_decision_comment(request, disposition="REJECTED")

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "REJECTED"
    assert completion.reason == "application-completion-rejected"


@pytest.mark.parametrize("first_state", ["INVALID", "ABORTED"])
@pytest.mark.parametrize("semantic_intent", [True, False])
def test_accepted_frontier_reuses_one_application_job_observation(
    monkeypatch: pytest.MonkeyPatch,
    first_state: Literal["INVALID", "ABORTED"],
    semantic_intent: bool,
) -> None:
    """Never overwrite one native job's proof via a second non-atomic read."""
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(comment_id=654, created_at="2026-09-18T01:00:00Z")
    if semantic_intent:
        lines = cast(str, request["body"]).splitlines()
        worker = json.loads(base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")).decode())
        worker["_semantic_intent_version"] = 2
        encoded = base64.b64encode(
            json.dumps(worker, sort_keys=True, separators=(",", ":")).encode()
        ).decode("ascii")
        request["body"] = "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}"))
    decision = _application_decision_comment(request, comment_id=700)
    record = bridge.parse_application_decision(cast(str, decision["body"]))
    assert record is not None
    observed: list[int] = []

    def application_job(
        _repository: str, _token: str, request_id: int, **_kwargs: object
    ) -> bridge.ApplicationCompletion:
        observed.append(request_id)
        if len(observed) > 1:
            return bridge.ApplicationCompletion(
                "RESUMABLE", "different non-atomic snapshot", request_id
            )
        return bridge.ApplicationCompletion(first_state, "first native proof", request_id)

    monkeypatch.setattr(bridge, "_application_job", application_job)
    monkeypatch.setattr(bridge, "_formal_consequence", lambda **_kwargs: False)
    monkeypatch.setattr(bridge, "_successor_consequence_supersedes", lambda **_kwargs: False)
    test_token = "test-token"  # noqa: S105
    result = bridge._accepted_application_state(
        repository="owner/repo",
        token=test_token,
        source=source,
        record=record,
        issue_comments=(decision,),
        lifecycle_events=(),
        current_issue=_current_source_issue(),
        current_revision=REVISION,
        read=lambda *_args: pytest.fail("same revision requires no extra GET"),
    )
    assert result == bridge.ApplicationCompletion(first_state, "first native proof", 654)
    assert observed == [654]


def test_distinct_accepted_requests_never_alias_by_equal_payload(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    requests = [
        _effect_request_comment(
            comment_id=654,
            created_at="2026-09-18T01:00:00Z",
        ),
        _effect_request_comment(
            comment_id=655,
            created_at="2026-09-18T01:01:00Z",
        ),
    ]
    decisions = [
        _application_decision_comment(requests[0], comment_id=700),
        _application_decision_comment(requests[1], comment_id=701),
    ]

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return requests
        if path.startswith("issues/138/comments?"):
            return decisions
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )

    assert completion.state == "AMBIGUOUS"
    assert completion.reason == "application-completion-accepted-ambiguous"
    assert capsys.readouterr().err == "development-prefix-rejected gate=source-scope ordinal=0\n"


@pytest.mark.parametrize("alteration", ["copied", "duplicate", "missing-time"])
def test_accepted_ordering_never_uses_untrusted_or_ambiguous_decision_time(
    monkeypatch: pytest.MonkeyPatch, alteration: str
) -> None:
    """Only the unique Actions decision event can timestamp an ACCEPTED intent."""
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    old_request = _effect_request_comment(comment_id=654, created_at="2026-09-18T01:00:00Z")
    # This ingress precedes the old ACCEPTED decision, despite a later ACCEPT
    # decision for the competing request.
    new_request = _effect_request_comment(comment_id=655, created_at="2026-09-18T01:15:00Z")
    old_decision = {
        **_application_decision_comment(old_request, comment_id=700),
        "created_at": "2026-09-18T01:30:00Z",
    }
    new_decision = {
        **_application_decision_comment(new_request, comment_id=701),
        "created_at": "2026-09-18T01:31:00Z",
    }
    decisions = [old_decision, new_decision]
    if alteration == "copied":
        # A non-Actions actor re-posts the exact accepted record with an
        # earlier timestamp. It must not overwrite the trusted 01:30 source.
        decisions.append(
            {
                **old_decision,
                "id": 702,
                "created_at": "2026-09-18T01:10:00Z",
                "user": {"login": "unrelated-user"},
                "performed_via_github_app": None,
            }
        )
    elif alteration == "duplicate":
        decisions.append({**old_decision, "id": 702, "created_at": "2026-09-18T01:10:00Z"})
    else:
        decisions[0] = {**old_decision, "created_at": None}

    # Neither an early ingress nor a copied/ambiguous timestamp can authorize
    # pre-write retirement, even if a job could otherwise prove ABORTED.
    observed_jobs: list[int] = []

    def application_job(
        _repository: str, _token: str, request_id: int, **_kwargs: object
    ) -> bridge.ApplicationCompletion:
        observed_jobs.append(request_id)
        return bridge.ApplicationCompletion("ABORTED", "test-no-effect", request_id)

    monkeypatch.setattr(bridge, "_application_job", application_job)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [old_request, new_request]
        if path.startswith("issues/138/comments?"):
            return decisions
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )
    assert completion.state == "AMBIGUOUS"
    assert completion.reason == "application-completion-accepted-ambiguous"
    assert observed_jobs == []


def test_proven_prewrite_abort_yields_to_qualified_later_ingress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    old_request = _effect_request_comment(comment_id=654, created_at="2026-09-18T01:00:00Z")
    new_request = _effect_request_comment(comment_id=655, created_at="2026-09-18T01:10:00Z")
    old_decision = {
        **_application_decision_comment(old_request, comment_id=700),
        "created_at": "2026-09-18T01:05:00Z",
    }
    new_decision = {
        **_application_decision_comment(new_request, comment_id=701),
        "created_at": "2026-09-18T01:20:00Z",
    }
    aborted_ids: list[int] = []
    resumed_ids: list[int] = []

    def application_job(
        _repository: str, _token: str, request_id: int, **_kwargs: object
    ) -> bridge.ApplicationCompletion:
        aborted_ids.append(request_id)
        return bridge.ApplicationCompletion("ABORTED", "proven-no-write", request_id)

    def accepted_state(**kwargs: object) -> bridge.ApplicationCompletion:
        record = kwargs["record"]
        assert isinstance(record, bridge.ApplicationDecisionRecord)
        resumed_ids.append(record.request_comment_id)
        return bridge.ApplicationCompletion("RESUMABLE", "test-current", record.request_comment_id)

    monkeypatch.setattr(bridge, "_application_job", application_job)
    monkeypatch.setattr(bridge, "_accepted_application_state", accepted_state)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [old_request, new_request]
        if path.startswith("issues/138/comments?"):
            return [old_decision, new_decision]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=fake_read,
        now=datetime(2026, 9, 18, 2, 0, tzinfo=UTC),
    )
    assert completion == bridge.ApplicationCompletion("RESUMABLE", "test-current", 655)
    assert aborted_ids == [654]
    assert resumed_ids == [655]


def test_completed_formal_result_uses_fresh_revision_for_postconditions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "reviewer", "review-archive")
    formal_evidence_revision = "b" * 40
    application_observation_revision = "c" * 40
    advanced_revision = "a" * 40
    change = "formal-result-observation-revision"
    request = _effect_request_comment(
        comment_id=90,
        created_at="2026-09-18T02:00:00Z",
        action="finalize-change",
        role="lead",
        result_kind="archive-ready",
        issue_number=138,
        change=change,
        authorization_revision=REVISION,
    )
    decision = _application_decision_comment(request, comment_id=91)
    formal = _formal_frontier_comment(
        100,
        action="finalize-change",
        role="lead",
        result="archive-ready",
        successor="Reviewer / review-archive",
        request_id=90,
        change=change,
    )
    body = str(formal["body"])
    formal["body"] = (
        body.replace(f"Revision: {REVISION}", f"Revision: {formal_evidence_revision}")
        .replace(
            f"Default-Branch-Revision: {REVISION}",
            f"Default-Branch-Revision: {formal_evidence_revision}",
        )
        .replace(
            f":{REVISION}\nRepository-derived successor:",
            f":{application_observation_revision}\nRepository-derived successor:",
        )
    )
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:review-archive"}],
        "body": f"Change: {change}",
    }
    observed_revisions: list[str] = []

    def fake_postconditions(*_args: object, **kwargs: object) -> bool:
        revision = cast(str, kwargs["current_revision"])
        observed_revisions.append(revision)
        return revision == application_observation_revision

    monkeypatch.setattr(bridge, "consequence_postconditions_complete", fake_postconditions)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision, formal]
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return _frontier_lifecycle([(100, "finalize-change", "review-archive")])
        if path in {
            f"compare/{REVISION}...{advanced_revision}",
            f"compare/{formal_evidence_revision}...{advanced_revision}",
            f"compare/{application_observation_revision}...{advanced_revision}",
        }:
            base_sha = path.removeprefix("compare/").split("...")[0]
            return {"status": "ahead", "base_commit": {"sha": base_sha}}
        raise AssertionError(path)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=advanced_revision,
        read=fake_read,
        now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
    )

    assert completion == bridge.ApplicationCompletion(
        "NONE",
        "application-completion-none",
    )
    assert observed_revisions == [advanced_revision]


def _carrier_plan_fixture(authorization_revision: str = REVISION) -> carrier.CarrierPlan:
    return carrier.make_carrier_plan(
        repository="owner/repo",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        action="implement-change",
        authorization_revision=authorization_revision,
        operation="pull-request-head-update",
        target={
            "repository": "owner/repo",
            "pull_request_number": 353,
            "ref": "refs/heads/agent/change",
        },
        expected={"ref_sha": "a" * 40},
        requested={
            "ref": "refs/heads/agent/change",
            "sha": "b" * 40,
            "force": False,
        },
        expected_postcondition={
            "ref": "refs/heads/agent/change",
            "ref_sha": "b" * 40,
            "pull_request_number": 353,
            "pull_request_head_sha": "b" * 40,
        },
    )


@pytest.mark.parametrize(
    ("origin", "proof_disposition", "state", "reason"),
    [
        ("EXCEPTION", "COMPLETE", None, None),
        ("EXCEPTION", "INDETERMINATE", "RESUMABLE", "application-completion-exception-observing"),
        ("EXCEPTION", "NOT_APPLIED", "INVALID", "application-completion-exception-unsafe"),
        ("EXCEPTION", "UNSAFE", "INVALID", "application-completion-exception-unsafe"),
        ("POST_EFFECT", "COMPLETE", None, None),
        (
            "POST_EFFECT",
            "INDETERMINATE",
            "RESUMABLE",
            "application-completion-post-effect-observing",
        ),
        (
            "POST_EFFECT",
            "NOT_APPLIED",
            "INVALID",
            "application-completion-original-effect-incomplete",
        ),
        ("POST_EFFECT", "UNSAFE", "INVALID", "application-completion-original-effect-unsafe"),
        ("READ_ONLY", "COMPLETE", None, None),
        ("READ_ONLY", "INDETERMINATE", "RESUMABLE", "application-completion-read-only-observing"),
        ("READ_ONLY", "NOT_APPLIED", "INVALID", "application-completion-read-only-proof-conflict"),
        ("READ_ONLY", "UNSAFE", "INVALID", "application-completion-read-only-proof-conflict"),
    ],
)
def test_accepted_recovery_proof_has_one_non_authorizing_completion_projection(
    origin: str, proof_disposition: str, state: str | None, reason: str | None
) -> None:
    proof = application.AcceptedPostEffectProof(
        cast(Literal["COMPLETE", "INDETERMINATE", "NOT_APPLIED", "UNSAFE"], proof_disposition),
        "read-only witness",
    )
    result = bridge._unresolved_accepted_proof_completion(
        proof,
        origin=cast(Literal["EXCEPTION", "POST_EFFECT", "READ_ONLY"], origin),
        request_comment_id=90,
        recovery_artifact=None,
    )
    if state is None:
        assert result is None
    else:
        assert result == bridge.ApplicationCompletion(
            cast(Literal["RESUMABLE", "INVALID"], state),
            cast(str, reason),
            request_comment_id=90,
            accepted_proof=proof,
        )


def _accepted_carrier_record() -> bridge.ApplicationDecisionRecord:
    return bridge.ApplicationDecisionRecord(
        request_comment_id=90,
        request_body_sha256="1" * 64,
        authorization_revision=REVISION,
        issue_number=322,
        role="executor",
        action="implement-change",
        change="restore-no-work-idle-discovery",
        result_kind="more-implementation-required",
        disposition="ACCEPTED",
        worker_result_sha256="2" * 64,
        raw_worker_result="{}",
        reason="application accepted",
    )


@pytest.mark.parametrize(
    ("proof", "expected_state", "expected_reason"),
    [
        ("COMPLETE", "RESUMABLE", "application-completion-continuation-required"),
        ("INDETERMINATE", "RESUMABLE", "application-completion-exception-observing"),
        ("UNSAFE", "INVALID", "application-completion-exception-unsafe"),
        ("NOT_APPLIED", "INVALID", "application-completion-exception-unsafe"),
    ],
)
@pytest.mark.parametrize("source_kind", ["activation", "implementation"])
@pytest.mark.parametrize("exception_stage", ["pre", "post"])
@pytest.mark.parametrize("artifact_identity_valid", [True, False])
def test_exception_only_application_completion_requires_fresh_original_proof(
    monkeypatch: pytest.MonkeyPatch,
    proof: str,
    expected_state: str,
    expected_reason: str,
    source_kind: str,
    exception_stage: str,
    artifact_identity_valid: bool,
) -> None:
    record = (
        replace(
            _accepted_carrier_record(),
            issue_number=435,
            role="lead",
            action="propose-change",
            change="unset",
            result_kind="proposal-ready",
            request_comment_id=6760870154,
        )
        if source_kind == "activation"
        else replace(
            _accepted_carrier_record(),
            issue_number=435,
            result_kind="blocked",
            request_comment_id=6796616018,
            raw_worker_result=json.dumps(
                {
                    "requested_effects": [
                        {
                            "kind": "github-mutation",
                            "payload_json": json.dumps(
                                {
                                    "operation": "application-materialize",
                                    "issue_number": 435,
                                }
                            ),
                        }
                    ]
                }
            ),
        )
    )
    evidence = application.ApplicationExceptionArtifact(
        run_id=42827477053,
        run_attempt=1,
        job_id=129868554969,
        artifact_id=13768983651,
        artifact_digest="sha256:" + "a" * 64,
        request_comment_id=record.request_comment_id,
        accepted_decision_sha256="b" * 64,
        failure_evidence_sha256="c" * 64,
        recovery_episode_sha256="d" * 64,
        document={
            "issue_number": record.issue_number if artifact_identity_valid else 436,
            "role": record.role,
            "action": record.action,
            "change": record.change,
        },
    )
    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_a, **_kw: (
            {
                "id": evidence.run_id,
                "run_attempt": 1,
                "status": "completed",
                "conclusion": "failure",
                "head_sha": REVISION,
            },
        ),
    )

    def read(_repo: str, _token: str, path: str) -> object:
        assert path == "actions/runs/42827477053/attempts/1/jobs"
        return {
            "total_count": 1,
            "jobs": [
                {
                    "id": evidence.job_id,
                    "name": "apply",
                    "run_attempt": 1,
                    "status": "completed",
                    "conclusion": "failure",
                    "steps": [
                        {
                            "name": "Upload exact application recovery evidence",
                            "conclusion": "skipped",
                        },
                        {
                            "name": (
                                "Upload pre-ACCEPT or interrupted application exception evidence"
                            ),
                            "conclusion": "success" if exception_stage == "pre" else "skipped",
                        },
                        {
                            "name": "Upload post-validation application exception evidence",
                            "conclusion": "success" if exception_stage == "post" else "skipped",
                        },
                    ],
                }
            ],
        }

    monkeypatch.setattr(
        bridge, "_qualified_unapplied_terminal_carrier_effect", lambda *_a, **_kw: False
    )
    monkeypatch.setattr(bridge, "read_application_exception_artifact", lambda *_a, **_kw: evidence)
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_a, **_kw: pytest.fail("wrong artifact type selected"),
    )
    fresh_calls: list[int] = []

    def fresh_original(
        accepted: application.ApplicationDecisionRecord, *, repository: str, token: str
    ) -> application.AcceptedPostEffectProof:
        assert accepted is record
        assert repository == "royhsu-work/investment-strategy"
        fresh_calls.append(accepted.request_comment_id)
        return application.AcceptedPostEffectProof(
            cast(Literal["COMPLETE", "INDETERMINATE", "UNSAFE", "NOT_APPLIED"], proof),
            "observed",
        )

    # Do not mock the classifier: exercise the actual immutable-source admission
    # boundary and its existing non-authorizing Bridge projection.
    monkeypatch.setattr(application, "_fresh_accepted_activation_proof", fresh_original)
    result = bridge._application_job(
        "royhsu-work/investment-strategy",
        "token",
        record.request_comment_id,
        read=read,
        record=record,
        accepted_decision_sha256=evidence.accepted_decision_sha256,
    )
    assert result.state == (expected_state if artifact_identity_valid else "INVALID")
    assert result.reason == (
        expected_reason if artifact_identity_valid else "application-completion-exception-unsafe"
    )
    assert result.recovery_artifact is evidence
    assert fresh_calls == ([record.request_comment_id] if artifact_identity_valid else [])


@pytest.mark.parametrize(
    ("original_case", "exception_selected"),
    [
        ("materialization", True),
        ("physically-zero", True),
        ("carrier-merge", False),
        ("tampered-source", False),
    ],
)
def test_elided_original_exception_selection_preserves_carrier_ownership(
    monkeypatch: pytest.MonkeyPatch, original_case: str, exception_selected: bool
) -> None:
    """A signed v2 projection cannot erase original ownership or invent zero writes."""

    repository = "royhsu-work/investment-strategy"
    change = "restore-t1-dispatch-artifact-consumption"
    source = bridge.WorkerRequest(435, "executor", "implement-change")
    original = {
        "issue_number": source.issue_number,
        "role": source.role,
        "action": source.action,
        "change": change,
        "result_kind": "blocked",
        "evidence_ref": "native-original",
        "result_content": "immutable accepted result",
        "requested_effects": [],
    }
    if original_case != "physically-zero":
        operation = (
            "pull-request-merge" if original_case == "carrier-merge" else "application-materialize"
        )
        original["requested_effects"] = [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(
                    {"operation": operation, "issue_number": source.issue_number}
                ),
            }
        ]
    original_body = render_application_request(
        bridge.ApplicationRequest(
            authorization_revision=REVISION,
            raw_worker_result=json.dumps(original),
            dispatch_correlation=bridge.dispatch_correlation_for(repository, source, REVISION),
        )
    )
    projected = dict(original, requested_effects=[], _semantic_intent_version=2)
    accepted_raw = json.dumps(projected)
    record = replace(
        _accepted_carrier_record(),
        request_comment_id=90,
        request_body_sha256=hashlib.sha256(original_body.encode()).hexdigest(),
        authorization_revision=REVISION,
        issue_number=source.issue_number,
        role=source.role,
        action=source.action,
        change=change,
        result_kind="blocked",
        raw_worker_result=accepted_raw,
        worker_result_sha256=hashlib.sha256(accepted_raw.encode()).hexdigest(),
    )
    exception = application.ApplicationExceptionArtifact(
        run_id=777,
        run_attempt=1,
        job_id=888,
        artifact_id=999,
        artifact_digest="sha256:" + "a" * 64,
        request_comment_id=record.request_comment_id,
        accepted_decision_sha256="b" * 64,
        failure_evidence_sha256="c" * 64,
        recovery_episode_sha256="d" * 64,
        document={
            "issue_number": record.issue_number,
            "role": record.role,
            "action": record.action,
            "change": record.change,
        },
    )
    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_args, **_kwargs: (
            {
                "id": 777,
                "run_attempt": 1,
                "status": "completed",
                "conclusion": "failure",
                "head_sha": REVISION,
            },
        ),
    )
    monkeypatch.setattr(
        bridge, "_qualified_unapplied_terminal_carrier_effect", lambda *_a, **_k: False
    )
    selected: list[str] = []

    def read(_repository: str, _token: str, path: str) -> object:
        assert _repository == repository
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                        "steps": [
                            {
                                "name": "Upload exact application recovery evidence",
                                "conclusion": "skipped",
                            },
                            {
                                "name": (
                                    "Upload pre-ACCEPT or interrupted "
                                    "application exception evidence"
                                ),
                                "conclusion": "success",
                            },
                        ],
                    }
                ],
            }
        if path == "issues/comments/90":
            return {
                "id": 90,
                "body": original_body + (" " if original_case == "tampered-source" else ""),
                "user": {"login": "royhsu-work"},
                "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
            }
        raise AssertionError(f"unexpected source read: {path}")

    def read_exception(
        *_args: object, **_kwargs: object
    ) -> application.ApplicationExceptionArtifact:
        selected.append("exception")
        return exception

    def read_recovery(*_args: object, **_kwargs: object) -> None:
        selected.append("recovery")
        return None

    monkeypatch.setattr(bridge, "read_application_exception_artifact", read_exception)
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", read_recovery)
    monkeypatch.setattr(
        application,
        "_fresh_accepted_activation_proof",
        lambda *_args, **_kwargs: application.AcceptedPostEffectProof(
            "COMPLETE", "positive original observation"
        ),
    )

    observed = bridge._application_job(
        repository,
        "token",
        record.request_comment_id,
        read=read,
        record=record,
        accepted_decision_sha256=exception.accepted_decision_sha256,
    )
    assert selected == (["exception"] if exception_selected else ["recovery"])
    assert observed.state == ("RESUMABLE" if exception_selected else "INVALID")
    if exception_selected:
        assert observed.reason == "application-completion-continuation-required"
    else:
        assert observed.reason == "application-completion-recovery-evidence-missing"


def test_exception_continuation_uses_existing_wire_and_cross_shard_no_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(435, "lead", "propose-change")
    record = replace(
        _accepted_carrier_record(),
        issue_number=435,
        role="lead",
        action="propose-change",
        change="unset",
        request_comment_id=6760870154,
    )
    accepted_body = "qualified original ACCEPTED decision"
    decision_sha = hashlib.sha256(accepted_body.encode()).hexdigest()
    evidence = application.ApplicationExceptionArtifact(
        run_id=42827477053,
        run_attempt=1,
        job_id=129868554969,
        artifact_id=13768983651,
        artifact_digest="sha256:" + "a" * 64,
        request_comment_id=record.request_comment_id,
        accepted_decision_sha256=decision_sha,
        failure_evidence_sha256="b" * 64,
        recovery_episode_sha256="c" * 64,
        document={"schema": "scheduled-agent-execution-exception/v1"},
    )
    original = {
        "id": 90001,
        "body": accepted_body,
        "created_at": "2026-11-10T13:00:00Z",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    history: list[dict[str, object]] = []
    seen_queries: list[str] = []

    def paged(_repository: str, _token: str, path: str, *, read: object) -> list[dict[str, object]]:
        seen_queries.append(path)
        if path.startswith("issues/435/comments?"):
            return [original]
        if path.startswith("issues/comments?"):
            return history
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "_paged_list", paged)
    monkeypatch.setattr(
        bridge,
        "parse_application_decision",
        lambda body: record if body == accepted_body else None,
    )
    monkeypatch.setattr(
        bridge,
        "classify_application_exception_recovery",
        lambda **_kw: application.AcceptedPostEffectProof("COMPLETE", "original proven"),
    )
    first = bridge._application_continuation_body(
        repository="royhsu-work/investment-strategy",
        token=cast(str, "token"),
        source=source,
        request_comment_id=record.request_comment_id,
        predecessor_evidence=evidence,
    )
    assert first is not None
    parsed = application.parse_application_continuation_request(first)
    assert parsed is not None and parsed.predecessor_artifact_id == evidence.artifact_id
    assert any("since=2026-11-10T13%3A00%3A00Z" in path for path in seen_queries)
    # The first continuation was posted on *yesterday's* Runtime shard;
    # today's read must not emit a duplicate of the accepted predecessor.
    history.append(
        {
            "id": 6769000000,
            "body": first,
            "user": {"login": "royhsu-work"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }
    )
    assert (
        bridge._application_continuation_body(
            repository="royhsu-work/investment-strategy",
            token=cast(str, "token"),
            source=source,
            request_comment_id=record.request_comment_id,
            predecessor_evidence=evidence,
        )
        is None
    )


def _first_change_carrier_intent(
    *,
    materialization_change: str = "first-change",
    materialization_branch: str = "agent/first-change",
    expected_change: str = "unset",
    include_materialization: bool = True,
) -> bridge.ApplicationDecisionRecord:
    materialization = {
        "operation": "application-materialize",
        "issue_number": 322,
        "expected_change": expected_change,
        "change": materialization_change,
        "branch": materialization_branch,
        "base_sha": REVISION,
        "message": "Materialize first OpenSpec change",
        "files": [
            {
                "path": f"openspec/changes/{materialization_change}/proposal.md",
                "blob_sha": "a" * 40,
                "expected_sha": None,
            }
        ],
        "pr_number": None,
    }
    intent = {
        "issue_number": 322,
        "role": "lead",
        "action": "propose-change",
        "change": "unset",
        "result_kind": "ready-for-openspec-review",
        "result_content": "Approved proposal with materialized files",
        "requested_effects": (
            [{"kind": "github-mutation", "payload_json": json.dumps(materialization)}]
            if include_materialization
            else []
        ),
    }
    raw = json.dumps(intent, sort_keys=True)
    return replace(
        _accepted_carrier_record(),
        role="lead",
        action="propose-change",
        change="unset",
        result_kind="ready-for-openspec-review",
        raw_worker_result=raw,
        worker_result_sha256=hashlib.sha256(raw.encode()).hexdigest(),
    )


def _first_change_carrier_plan(
    *,
    change: str = "first-change",
    branch: str = "agent/first-change",
    operation: str = "pull-request-create",
) -> carrier.CarrierPlan:
    return carrier.make_carrier_plan(
        repository="owner/repo",
        issue_number=322,
        change=change,
        action="propose-change",
        authorization_revision=REVISION,
        operation=operation,
        target={"repository": "owner/repo", "head_ref": branch, "base_ref": "main"},
        expected={"head_ref": branch, "head_sha": "b" * 40},
        requested={"head": branch, "base": "main", "head_sha": "b" * 40},
        expected_postcondition={"head_ref": branch, "head_sha": "b" * 40},
    )


def _qualified_recovery_fixture(
    *,
    accepted_decision_sha256: str = "a" * 64,
    run_id: int = 777,
    run_attempt: int = 1,
    job_id: int = 888,
    artifact_id: int = 999,
    request_comment_id: int = 90,
    recovery_attempt: int = 1,
    continuation_eligible: bool = True,
    prior_failures: tuple[str, ...] = (),
) -> bridge.ApplicationRecoveryArtifact:
    return bridge.ApplicationRecoveryArtifact(
        run_id=run_id,
        run_attempt=run_attempt,
        job_id=job_id,
        artifact_id=artifact_id,
        artifact_digest="sha256:" + "3" * 64,
        request_comment_id=request_comment_id,
        accepted_decision_sha256=accepted_decision_sha256,
        failure_evidence_sha256="4" * 64,
        recovery_episode_sha256="5" * 64,
        recovery_attempt=recovery_attempt,
        continuation_eligible=continuation_eligible,
        document={"prior_failure_evidence_sha256": list(prior_failures)},
    )


def test_interrupted_merge_recovery_is_relayed_by_existing_dispatch_wake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Normal dispatch relays the original ACCEPTED intent, not a fresh MERGED Action.

    This covers the durable recovery-comment / missing-route window without
    introducing another cron, synthetic result, or repository mutation.
    """

    source = bridge.WorkerRequest(138, "executor", "merge-implementation-pr")
    original_request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        issue_number=source.issue_number,
        role=source.role,
        action=source.action,
        result_kind="merged",
    )
    decision_comment = _application_decision_comment(original_request)
    decision_body = cast(str, decision_comment["body"])
    decision_digest = hashlib.sha256(decision_body.encode()).hexdigest()
    recovery = _qualified_recovery_fixture(
        accepted_decision_sha256=decision_digest,
        request_comment_id=654,
    )
    preflight = acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=138,
                state="open",
                change="restore-no-work-idle-discovery",
                routing=("executor", "merge-implementation-pr"),
                created_order=1,
                authoritative=True,
                current_state_provenance=ObservationProvenance.INDETERMINATE,
            ),
        ),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
    )
    observed: list[bridge.WorkerRequest] = []

    def completion(
        _repo: str, _token: str, *, source: bridge.WorkerRequest, **_kw: object
    ) -> bridge.ApplicationCompletion:
        observed.append(source)
        return bridge.ApplicationCompletion(
            "RESUMABLE",
            "application-completion-continuation-required",
            request_comment_id=654,
            recovery_artifact=recovery,
        )

    monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_args: preflight)
    monkeypatch.setattr(bridge, "qualify_application_completion", completion)
    monkeypatch.setattr(bridge, "_paged_list", lambda *_args, **_kwargs: (decision_comment,))
    monkeypatch.setattr(bridge, "apply_derived_human_wait", lambda decision, **_kw: decision)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    event_path = tmp_path / "dispatch-event.json"
    outputs_path = tmp_path / "dispatch-outputs"
    payload_path = tmp_path / "dispatch-result.json"
    event_path.write_text(json.dumps(_event()), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue-comment-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            REVISION,
            "--github-output",
            str(outputs_path),
            "--result-payload",
            str(payload_path),
        ],
    )

    assert bridge.main() == 0
    assert observed == [source]
    result = bridge.parse_dispatch_result_document(payload_path.read_bytes())
    assert result.disposition == "FAIL_CLOSED"
    assert result.reason == "application-completion-continuation-required"
    assert result.application_continuation is not None
    continuation = bridge.parse_application_continuation_request(result.application_continuation)
    assert continuation is not None
    assert continuation.original_request_comment_id == 654
    assert continuation.accepted_decision_sha256 == decision_digest
    assert continuation.predecessor_artifact_id == recovery.artifact_id
    assert continuation.failure_evidence_sha256 == recovery.failure_evidence_sha256
    assert "should_emit=true" in outputs_path.read_text(encoding="utf-8")


def _trusted_connector_comment(comment_id: int, body: str) -> dict[str, object]:
    return {
        "id": comment_id,
        "body": body,
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }


def _carrier_outcome_fixture(
    plan: carrier.CarrierPlan,
    recovery: bridge.ApplicationRecoveryArtifact,
    *,
    carrier_artifact_id: int,
    carrier_artifact_digest: str,
    outcome: Literal["COMPLETE", "REFUSED"] = "COMPLETE",
) -> carrier.CarrierOutcomeReport:
    complete = outcome == "COMPLETE"
    return carrier.CarrierOutcomeReport(
        repository="owner/repo",
        issue_number=322,
        request_comment_id=90,
        accepted_decision_sha256=recovery.accepted_decision_sha256,
        continuation_correlation=bridge.application_continuation_correlation(
            "owner/repo",
            322,
            90,
            recovery.accepted_decision_sha256,
            recovery.run_id,
            recovery.run_attempt,
            recovery.job_id,
            recovery.artifact_id,
            recovery.artifact_digest,
            recovery.failure_evidence_sha256,
            recovery.recovery_episode_sha256,
        ),
        predecessor_run_id=recovery.run_id,
        predecessor_run_attempt=recovery.run_attempt,
        predecessor_job_id=recovery.job_id,
        recovery_artifact_id=recovery.artifact_id,
        recovery_artifact_digest=recovery.artifact_digest,
        failure_evidence_sha256=recovery.failure_evidence_sha256,
        recovery_episode_sha256=recovery.recovery_episode_sha256,
        carrier_artifact_id=carrier_artifact_id,
        carrier_artifact_digest=carrier_artifact_digest,
        plan_id=plan.plan_id,
        operation=plan.operation,
        outcome=outcome,
        mutation_status="COMPLETED" if complete else "NO_WRITE",
        precondition="MATCH",
        observed_precondition_json=json.dumps(
            dict(plan.expected), sort_keys=True, separators=(",", ":")
        ),
        postcondition="COMPLETE" if complete else "INCOMPLETE",
        unfinished_boundary="none" if complete else "carrier-operation",
        failure_code="none" if complete else "connector-refused",
        failure_summary="none" if complete else "connector refused",
    )


def _carrier_dispatch_result_bytes(
    qualified: carrier.QualifiedCarrierPlan,
    *,
    request_comment_id: int = 91,
) -> bytes:
    continuation = bridge.render_application_continuation_request(
        repository="owner/repo",
        issue_number=322,
        original_request_comment_id=90,
        accepted_decision_sha256="a" * 64,
        predecessor_run_id=777,
        predecessor_run_attempt=1,
        predecessor_job_id=888,
        predecessor_artifact_id=997,
        predecessor_artifact_digest="sha256:" + "3" * 64,
        failure_evidence_sha256="4" * 64,
        recovery_episode_sha256="5" * 64,
    )
    payload = {
        "schema": bridge.DISPATCH_RESULT_SCHEMA,
        "request_comment_id": request_comment_id,
        "default_branch_revision": REVISION,
        "disposition": "FAIL_CLOSED",
        "reason": "application-completion-carrier-required",
        "application_continuation": continuation,
        "qualified_carrier": carrier.qualified_carrier_document(qualified),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _carrier_completion_reader(
    *,
    carrier_digest: str,
    dispatch_bytes: bytes | None = None,
) -> bridge.GitHubReader:
    dispatch_digest = (
        None if dispatch_bytes is None else f"sha256:{hashlib.sha256(dispatch_bytes).hexdigest()}"
    )

    def read(_repository: str, _token: str, path: str) -> object:
        if path == f"compare/{REVISION}...{REVISION}":
            return {"status": "identical", "base_commit": {"sha": REVISION}}
        if path.startswith("actions/workflows/scheduled-agent-application.yml/runs?"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 90",
                        "status": "completed",
                        "run_attempt": 1,
                        "head_sha": REVISION,
                    }
                ]
            }
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "steps": [
                            {
                                "name": "Upload exact external carrier plan",
                                "conclusion": "success",
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/777/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 999,
                        "name": "carrier-plan.json",
                        "expired": False,
                        "digest": carrier_digest,
                        "workflow_run": {"id": 777, "head_sha": REVISION},
                    }
                ],
            }
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            if dispatch_bytes is None:
                return {"workflow_runs": []}
            return {
                "workflow_runs": [
                    {
                        "id": 555,
                        "display_title": "Scheduled Agent Dispatch 91",
                        "status": "completed",
                        "conclusion": "success",
                        "head_sha": REVISION,
                    }
                ]
            }
        if path == "actions/runs/555/artifacts?per_page=100" and dispatch_bytes is not None:
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 556,
                        "name": "dispatch-result.json",
                        "expired": False,
                        "digest": dispatch_digest,
                        "workflow_run": {"id": 555, "head_sha": REVISION},
                    }
                ],
            }
        raise AssertionError(path)

    return read


@pytest.mark.parametrize(
    ("plan_revision", "ancestry_status", "eligible"),
    [
        (REVISION, "ahead", True),
        ("d" * 40, "ahead", True),
        ("d" * 40, "behind", False),
        ("d" * 40, None, False),
    ],
)
def test_completed_application_prefers_saved_qualified_carrier_over_producer_resume(
    monkeypatch: pytest.MonkeyPatch,
    plan_revision: str,
    ancestry_status: str | None,
    eligible: bool,
) -> None:
    plan = _carrier_plan_fixture(plan_revision)
    raw = json.dumps(
        carrier.carrier_plan_document(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path == f"compare/{REVISION}...{plan_revision}":
            return {"status": ancestry_status, "base_commit": {"sha": REVISION}}
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": "Scheduled Agent Application 90",
                        "status": "completed",
                        "run_attempt": 1,
                        "head_sha": REVISION,
                    }
                ]
            }
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "steps": [
                            {
                                "name": "Upload exact external carrier plan",
                                "conclusion": "success",
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/777/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 999,
                        "name": "carrier-plan.json",
                        "expired": False,
                        "digest": digest,
                        "workflow_run": {"id": 777, "head_sha": REVISION},
                    }
                ],
            }
        raise AssertionError(path)

    recovery = _qualified_recovery_fixture()
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: recovery,
    )
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", lambda *_args: raw)
    completion = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=fake_read,
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
    )

    if not eligible:
        assert completion.state == "INVALID"
        assert completion.reason == "application-completion-carrier-evidence-invalid"
        assert completion.qualified_carrier is None
        assert completion.job_id is None
        return
    assert completion.state == "RESUMABLE"
    assert completion.reason == "application-completion-carrier-required"
    assert completion.job_id is None
    assert completion.qualified_carrier is not None
    assert completion.qualified_carrier.plan == plan
    assert completion.qualified_carrier.artifact_digest == digest


@pytest.mark.parametrize(
    ("case", "eligible"),
    [
        ("valid", True),
        ("wrong-accepted-change", False),
        ("wrong-source-change", False),
        ("absent-materialization", False),
        ("wrong-carrier-change", False),
        ("wrong-carrier-branch", False),
        ("wrong-carrier-operation", False),
    ],
)
def test_completed_first_change_qualifies_only_accepted_materialization_carrier(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    eligible: bool,
) -> None:
    """Change: unset is source state, while the accepted effect names the new Change."""

    record = _first_change_carrier_intent(
        materialization_change=(
            "different-change" if case == "wrong-accepted-change" else "first-change"
        ),
        expected_change="different-change" if case == "wrong-source-change" else "unset",
        include_materialization=case != "absent-materialization",
    )
    plan = _first_change_carrier_plan(
        change="different-change" if case == "wrong-carrier-change" else "first-change",
        branch="agent/unrelated" if case == "wrong-carrier-branch" else "agent/first-change",
        operation=(
            "pull-request-head-update"
            if case == "wrong-carrier-operation"
            else "pull-request-create"
        ),
    )
    raw = json.dumps(carrier.carrier_plan_document(plan), sort_keys=True).encode()
    digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path == "actions/runs/777/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 999,
                        "name": "carrier-plan.json",
                        "expired": False,
                        "digest": digest,
                        "workflow_run": {"id": 777, "head_sha": REVISION},
                    }
                ],
            }
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", lambda *_args: raw)
    qualified_job = carrier.QualifiedApplicationJob(
        id=778,
        status="completed",
        conclusion="success",
        steps=(("Upload exact external carrier plan", "success"),),
    )
    if eligible:
        qualified = bridge._qualified_carrier_for_application_run(
            "owner/repo",
            "token",
            90,
            run={"head_sha": REVISION},
            run_id=777,
            run_attempt=1,
            job=qualified_job,
            record=record,
            read=fake_read,
        )
        assert qualified is not None
        assert qualified.plan == plan
    else:
        with pytest.raises(RuntimeError, match="accepted intent"):
            bridge._qualified_carrier_for_application_run(
                "owner/repo",
                "token",
                90,
                run={"head_sha": REVISION},
                run_id=777,
                run_attempt=1,
                job=qualified_job,
                record=record,
                read=fake_read,
            )


def test_first_change_application_handoff_is_resumable_without_replaying_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The normal completion entry point must consume the already-accepted carrier."""

    record = _first_change_carrier_intent()
    plan = _first_change_carrier_plan()
    raw = json.dumps(carrier.carrier_plan_document(plan), sort_keys=True).encode()
    digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"
    paths: list[str] = []

    def fake_read(_repository: str, _token: str, path: str) -> object:
        paths.append(path)
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": bridge.render_application_run_name(90),
                        "status": "completed",
                        "run_attempt": 1,
                        "head_sha": REVISION,
                    }
                ]
            }
        if path == "actions/runs/777/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 888,
                        "name": "apply",
                        "run_attempt": 1,
                        "steps": [
                            {
                                "name": "Upload exact external carrier plan",
                                "conclusion": "success",
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/777/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 999,
                        "name": "carrier-plan.json",
                        "expired": False,
                        "digest": digest,
                        "workflow_run": {"id": 777, "head_sha": REVISION},
                    }
                ],
            }
        raise AssertionError(path)

    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: _qualified_recovery_fixture(),
    )
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", lambda *_args: raw)
    completion = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=fake_read,
        record=record,
        accepted_decision_sha256="a" * 64,
    )
    assert completion.state == "RESUMABLE"
    assert completion.reason == "application-completion-carrier-required"
    assert completion.qualified_carrier is not None
    assert completion.qualified_carrier.plan == plan
    assert all(path.startswith("actions/") for path in paths)


def test_completed_application_consumes_only_exact_complete_carrier_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _carrier_plan_fixture()
    carrier_raw = json.dumps(
        carrier.carrier_plan_document(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    carrier_digest = f"sha256:{hashlib.sha256(carrier_raw).hexdigest()}"
    recovery = _qualified_recovery_fixture(artifact_id=997)
    report = _carrier_outcome_fixture(
        plan,
        recovery,
        carrier_artifact_id=999,
        carrier_artifact_digest=carrier_digest,
    )
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )
    previous_dispatch = _carrier_dispatch_result_bytes(qualified)
    comments = (
        _trusted_connector_comment(
            91,
            "DISPATCH_REQUEST\nRequested-At: 2026-10-08T05:49:00Z",
        ),
        _trusted_connector_comment(
            92,
            carrier.render_carrier_outcome_report(report),
        ),
    )
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: recovery,
    )

    def read_artifact(_repository: str, _token: str, path: str) -> bytes:
        if path == "actions/artifacts/999/zip":
            return carrier_raw
        if path == "actions/artifacts/556/zip":
            return previous_dispatch
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", read_artifact)
    completion = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=_carrier_completion_reader(
            carrier_digest=carrier_digest,
            dispatch_bytes=previous_dispatch,
        ),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recent_comments=comments,
        current_dispatch_request_comment_id=100,
    )

    assert completion.state == "RESUMABLE"
    assert completion.reason == "application-completion-continuation-required"
    assert completion.qualified_carrier is None
    assert completion.recovery_artifact == recovery


@pytest.mark.parametrize("first_publication_rejected", [False, True])
def test_read_only_reconciliation_reobserves_later_complete_without_replay(
    monkeypatch: pytest.MonkeyPatch, first_publication_rejected: bool
) -> None:
    """A stable unknown is observed again; only new COMPLETE proof dispatches."""
    failure: dict[str, object] = {
        "reason": "indeterminate accepted effects require reconciliation",
        "mutation_status": "unknown",
        "unfinished_boundary": "effect-reconciliation",
        "failed_effect_index": 1,
        "failed_effect_kind": "issue-comment",
        "failed_effect_sha256": "b" * 64,
        "completed_effect_indexes": [0],
        "completed_effect_sha256": ["c" * 64],
        "rejection": None,
    }
    if first_publication_rejected:
        failure.update(
            {
                "reason": "fresh native implementation delivery gates",
                "mutation_status": "not-complete",
                "unfinished_boundary": "effect-precondition",
                "failed_effect_index": 0,
                "completed_effect_indexes": [],
                "completed_effect_sha256": [],
                "rejection": {"classification": "effect-precondition-unsatisfied"},
                "operation_stage": "BEFORE-WRITE",
                "write_call_entered": False,
            }
        )
    assert application._accepted_recovery_boundary(failure) == "READ_ONLY"
    recovery = replace(
        _qualified_recovery_fixture(continuation_eligible=True),
        document={
            "prior_failure_evidence_sha256": ["a" * 64],
            "failure_evidence": failure,
        },
    )
    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_a, **_kw: (
            {"id": 777, "run_attempt": 1, "status": "completed", "head_sha": REVISION},
        ),
    )
    monkeypatch.setattr(
        bridge, "_qualified_unapplied_terminal_carrier_effect", lambda *_a, **_kw: False
    )
    monkeypatch.setattr(bridge, "_qualified_carrier_for_application_run", lambda *_a, **_kw: None)
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: recovery)
    observed = {"complete": False, "conflict": False}
    read_count = [0]

    def observe(**_kwargs: object) -> application.AcceptedPostEffectProof:
        read_count[0] += 1
        if observed["conflict"]:
            return application.AcceptedPostEffectProof("UNSAFE", "immutable checkpoint conflicts")
        frontier = None
        if first_publication_rejected and observed["complete"]:
            frontier = application.RecoveryProofResult(
                "NOT_APPLIED",
                "FORMAL_RESULT",
                application.CompleteNeverCalledWitness(90, 0, "a" * 64, ((777, 1, 999),)),
                "FORMAL_RESULT",
                0,
            )
        return application.AcceptedPostEffectProof(
            "COMPLETE" if observed["complete"] else "INDETERMINATE",
            "fresh accepted proof",
            pending_frontier_proof=frontier,
        )

    monkeypatch.setattr(bridge, "classify_accepted_read_only_effects", observe)

    def fake_read(_repository: str, _token: str, path: str) -> object:
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}]}
        if path == "":
            return {"default_branch": "main"}
        raise AssertionError(path)

    def classify() -> bridge.ApplicationCompletion:
        return bridge._application_job(
            "owner/repo",
            "token",
            90,
            read=fake_read,
            record=_accepted_carrier_record(),
            accepted_decision_sha256="a" * 64,
            current_revision=REVISION,
        )

    first = classify()
    second = classify()
    assert first.state == second.state == "RESUMABLE"
    assert first.reason == second.reason == "application-completion-read-only-observing"
    assert read_count[0] == 2
    # No additional ACTION run is selected while the previous GET was
    # inconclusive, but later genuine GitHub proof can resume the same intent.
    observed["complete"] = True
    third = classify()
    assert third.state == "RESUMABLE"
    assert third.reason == "application-completion-continuation-required"
    assert third.recovery_artifact is recovery
    if first_publication_rejected:
        assert third.accepted_proof is not None
        assert third.accepted_proof.pending_frontier_proof is not None
        assert third.accepted_proof.pending_frontier_proof.frontier_index == 0
    assert read_count[0] == 3
    # An actual contradiction cannot be mislabeled as a transient GET.
    # This does not select a new semantic Action or replay an Effect.
    observed["conflict"] = True
    fourth = classify()
    assert fourth.state == "INVALID"
    assert fourth.reason == "application-completion-read-only-proof-conflict"
    assert fourth.recovery_artifact is recovery
    assert read_count[0] == 4


@pytest.mark.parametrize(
    ("initial", "state", "reason"),
    [
        ("INDETERMINATE", "RESUMABLE", "application-completion-post-effect-observing"),
        ("NOT_APPLIED", "INVALID", "application-completion-original-effect-incomplete"),
        ("UNSAFE", "INVALID", "application-completion-original-effect-unsafe"),
        ("MISSING_PR", "RESUMABLE", "application-completion-continuation-required"),
    ],
)
def test_legacy_post_effect_result_only_resumes_after_fresh_proof(
    monkeypatch: pytest.MonkeyPatch,
    initial: str,
    state: str,
    reason: str,
) -> None:
    failure = {
        "reason": "applied",
        "mutation_status": "unknown",
        "unfinished_boundary": "application-result",
        "completed_effect_indexes": [],
        "completed_effect_sha256": [],
    }
    recovery = replace(
        _qualified_recovery_fixture(continuation_eligible=False),
        document={"prior_failure_evidence_sha256": [], "failure_evidence": failure},
    )
    record = _accepted_carrier_record()
    proof = {"value": initial}
    called: list[int] = []

    def verify(**kwargs: object) -> application.AcceptedPostEffectProof:
        called.append(cast(bridge.ApplicationDecisionRecord, kwargs["record"]).request_comment_id)
        assert kwargs["artifact"] is recovery
        if proof["value"] == "MISSING_PR":
            return application.AcceptedPostEffectProof(
                "MISSING_PR", "verified missing PR", _carrier_plan_fixture()
            )
        return application.AcceptedPostEffectProof(
            cast(Literal["COMPLETE", "NOT_APPLIED", "INDETERMINATE", "UNSAFE"], proof["value"]),
            "proof from accepted owner",
        )

    monkeypatch.setattr(bridge, "classify_post_effect_result_recovery", verify)
    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_a, **_kw: (
            {"id": 777, "run_attempt": 1, "status": "completed", "head_sha": REVISION},
        ),
    )
    monkeypatch.setattr(
        bridge, "_qualified_unapplied_terminal_carrier_effect", lambda *_a, **_kw: False
    )
    monkeypatch.setattr(bridge, "_qualified_carrier_for_application_run", lambda *_a, **_kw: None)
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: recovery)

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}]}
        raise AssertionError(path)

    def classify() -> bridge.ApplicationCompletion:
        return bridge._application_job(
            "owner/repo",
            "token",
            90,
            read=read,
            record=record,
            accepted_decision_sha256="a" * 64,
            current_revision=REVISION,
        )

    first = classify()
    assert first.state == state
    assert first.reason == reason
    assert first.recovery_artifact is recovery
    proof["value"] = "COMPLETE"
    final = classify()
    assert final.state == "RESUMABLE"
    assert final.reason == "application-completion-continuation-required"
    assert final.recovery_artifact is recovery
    assert called == [record.request_comment_id, record.request_comment_id]
    assert recovery.continuation_eligible is False


def test_legacy_post_effect_result_continuation_body_requires_new_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _effect_request_comment(
        comment_id=90,
        created_at="2026-11-10T08:00:00Z",
        action="propose-change",
        result_kind="ready-for-openspec-review",
    )
    accepted = _application_decision_comment(request)
    accepted_body = cast(str, accepted["body"])
    recovery = replace(
        _qualified_recovery_fixture(
            accepted_decision_sha256=hashlib.sha256(accepted_body.encode()).hexdigest(),
            continuation_eligible=False,
        ),
        document={"prior_failure_evidence_sha256": []},
    )
    monkeypatch.setattr(bridge, "_paged_list", lambda *_a, **_kw: (accepted,))
    proven = {"value": False}
    monkeypatch.setattr(
        bridge,
        "classify_post_effect_result_recovery",
        lambda **_kwargs: application.AcceptedPostEffectProof(
            "COMPLETE" if proven["value"] else "INDETERMINATE", "test contract"
        ),
    )

    def continuation() -> str | None:
        return bridge._application_continuation_body(
            repository="owner/repo",
            token=REVISION,
            source=bridge.WorkerRequest(138, "lead", "propose-change"),
            request_comment_id=90,
            predecessor_evidence=recovery,
        )

    assert continuation() is None
    proven["value"] = True
    result = continuation()
    assert isinstance(result, str)
    parsed = bridge.parse_application_continuation_request(result)
    assert parsed is not None
    assert parsed.original_request_comment_id == 90
    assert parsed.predecessor_artifact_id == recovery.artifact_id
    assert recovery.continuation_eligible is False


def test_completed_application_blocks_a_previous_unreported_carrier_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _carrier_plan_fixture()
    carrier_raw = json.dumps(
        carrier.carrier_plan_document(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    carrier_digest = f"sha256:{hashlib.sha256(carrier_raw).hexdigest()}"
    recovery = _qualified_recovery_fixture(artifact_id=997)
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )
    previous_dispatch = _carrier_dispatch_result_bytes(qualified)
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: recovery,
    )

    def read_artifact(_repository: str, _token: str, path: str) -> bytes:
        if path == "actions/artifacts/999/zip":
            return carrier_raw
        if path == "actions/artifacts/556/zip":
            return previous_dispatch
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", read_artifact)
    completion = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=_carrier_completion_reader(
            carrier_digest=carrier_digest,
            dispatch_bytes=previous_dispatch,
        ),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recent_comments=(
            _trusted_connector_comment(
                91,
                "DISPATCH_REQUEST\nRequested-At: 2026-10-08T05:49:00Z",
            ),
        ),
        current_dispatch_request_comment_id=100,
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-carrier-outcome-missing"
    assert completion.qualified_carrier is None


@pytest.mark.parametrize(
    "history",
    [
        "none",
        "unproven-failed-skipped",
        "possibly-emitting",
        "incomplete-jobs",
        "late-rerun",
        "before-first-emission",
        "before-first-emission-unavailable",
        "uncounted-workflow-history",
        "capped-duplicate-run",
        "earlier-equivalent",
        "earlier-unresolved",
        "unknown-producer",
        "rerun-during-readback",
        "retained-a1-after-partial-a2",
    ],
)
def test_accepted_lead_carrier_history_keeps_only_potential_emissions(
    monkeypatch: pytest.MonkeyPatch, history: str
) -> None:
    """The proven first possible emission, not a failed job, bounds relevance."""
    repo = "owner/repo"
    issue = 322
    change = "restore-no-work-idle-discovery"
    branch = f"agent/{change}"
    ref = f"refs/heads/{branch}"
    now = "2026-10-08T05:55:00Z"
    path = f"openspec/changes/{change}/specs/workflow/spec.md"
    w, target = "a" * 40, "b" * 40
    message = "Amend the exact approved requirement"
    chronological = history in {
        "before-first-emission",
        "before-first-emission-unavailable",
        "uncounted-workflow-history",
        "capped-duplicate-run",
        "earlier-equivalent",
        "earlier-unresolved",
        "unknown-producer",
        "rerun-during-readback",
        "retained-a1-after-partial-a2",
    }
    raw_worker = {
        "issue_number": issue,
        "role": "lead",
        "action": "resolve-question",
        "change": change,
        "result_kind": "ready-for-openspec-review",
        "evidence_ref": "resolved-open-question",
        "result_content": "Amend existing OpenSpec",
        "requested_effects": [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(
                    {
                        "operation": "application-materialize",
                        "issue_number": issue,
                        "expected_change": change,
                        "change": change,
                        "branch": branch,
                        "base_sha": w,
                        "message": message,
                        "pr_number": 353,
                        "files": [{"path": path, "blob_sha": "c" * 40, "expected_sha": "d" * 40}],
                    }
                ),
            }
        ],
    }
    worker = _effect_request_comment(
        comment_id=90,
        created_at="2026-10-08T05:50:00Z",
        role="lead",
        action="resolve-question",
        result_kind="ready-for-openspec-review",
        issue_number=issue,
        change=change,
    )
    worker["body"] = (
        f"EFFECT_REQUEST\nAuthorization-Revision: {REVISION}\nWorker-Result-B64: "
        + base64.b64encode(json.dumps(raw_worker).encode()).decode()
    )
    worker["updated_at"] = worker["created_at"]
    worker["issue_url"] = f"https://api.github.com/repos/{repo}/issues/{issue}"
    accepted = _application_decision_comment(worker, comment_id=92)
    accepted.update(created_at="2026-10-08T05:51:00Z", updated_at="2026-10-08T05:51:00Z")
    accepted["issue_url"] = worker["issue_url"]
    assert isinstance(accepted_body := accepted["body"], str)
    record = bridge.parse_application_decision(accepted_body)
    assert record is not None
    accepted_digest = hashlib.sha256(accepted_body.encode()).hexdigest()
    issue_comments: tuple[dict[str, object], ...] = (worker, accepted)
    if chronological:
        # The first prior accepted authored message is provably different. A
        # later equivalent or unresolvable prior ACCEPT must still veto the cut.
        [effect] = cast(list[dict[str, str]], raw_worker["requested_effects"])

        def prior(comment_id: int, prior_message: str | None) -> dict[str, object]:
            previous_worker = {**worker, "id": comment_id - 10}
            previous_result = raw_worker.copy()
            payload = json.loads(effect["payload_json"])
            payload["message"] = prior_message
            previous_result["requested_effects"] = (
                [] if prior_message is None else [{**effect, "payload_json": json.dumps(payload)}]
            )
            previous_worker["body"] = (
                f"EFFECT_REQUEST\nAuthorization-Revision: {REVISION}\nWorker-Result-B64: "
                + base64.b64encode(json.dumps(previous_result).encode()).decode()
            )
            previous = _application_decision_comment(previous_worker, comment_id=comment_id)
            timestamp = f"2026-10-08T05:{30 + comment_id - 81:02}:00Z"
            previous.update(
                created_at=timestamp,
                updated_at=timestamp,
                issue_url=worker["issue_url"],
            )
            return previous

        earlier: tuple[dict[str, object], ...] = (
            prior(81, "Save an earlier and different change"),
        )
        if history in {"earlier-equivalent", "earlier-unresolved"}:
            earlier += (prior(82, message if history == "earlier-equivalent" else None),)
        issue_comments = (*earlier, worker, accepted)
    plan = carrier.make_carrier_plan(
        repository=repo,
        issue_number=issue,
        change=change,
        action=record.action,
        authorization_revision=REVISION,
        operation="pull-request-head-update",
        target={"repository": repo, "pull_request_number": 353, "ref": ref},
        expected={"ref": ref, "ref_sha": w},
        requested={
            "ref": ref,
            "sha": target,
            "expected_head_sha": w,
            "pull_request_number": 353,
            "force": False,
            **({"commit_message": message} if chronological else {}),
        },
        expected_postcondition={
            "ref": ref,
            "ref_sha": target,
            "pull_request_number": 353,
            "pull_request_head_sha": target,
            "state": "open",
            "merged": False,
        },
    )
    plan_bytes = json.dumps(carrier.carrier_plan_document(plan)).encode()
    digest = f"sha256:{hashlib.sha256(plan_bytes).hexdigest()}"
    predecessor = _qualified_recovery_fixture(
        artifact_id=997, accepted_decision_sha256=accepted_digest
    )
    recovery = replace(
        predecessor,
        document={
            **predecessor.document,
            "failure_evidence": {
                "reason": "carrier_required",
                "mutation_status": "not-complete",
                "unfinished_boundary": "carrier-required",
                "carrier_plan_id": plan.plan_id,
                "completed_effect_indexes": [],
                "completed_effect_sha256": [],
            },
        },
    )
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: recovery)
    base_read = _carrier_completion_reader(carrier_digest=digest)
    old_id = 85
    early = {
        **_trusted_connector_comment(
            old_id, "DISPATCH_REQUEST\nRequested-At: 2026-10-08T05:40:00Z"
        ),
        "issue_url": f"https://api.github.com/repos/{repo}/issues/399",
        "created_at": "2026-10-08T05:40:00Z",
        "updated_at": "2026-10-08T05:40:00Z",
    }
    current = {
        **_trusted_connector_comment(100, f"DISPATCH_REQUEST\nRequested-At: {now}"),
        "issue_url": early["issue_url"],
        "created_at": now,
        "updated_at": now,
    }
    prefix = "actions/workflows/scheduled-agent-bridge.yml/runs?"
    old_run_id = 555
    retained = history == "retained-a1-after-partial-a2"
    rerun = history == "late-rerun" or retained
    potentially_emitting = history == "possibly-emitting" or chronological
    early_run: dict[str, object] = {
        "id": old_run_id,
        "workflow_id": 600,
        "display_title": bridge.render_dispatch_run_name(old_id),
        "path": str(WORKFLOW_PATH),
        "event": "issue_comment",
        "repository": {"full_name": repo},
        "head_repository": {"full_name": repo},
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success" if potentially_emitting else "failure",
        "head_sha": "f" * 40 if history == "unknown-producer" else REVISION,
        "run_attempt": 1,
        "created_at": "2026-10-08T05:40:01Z",
        "run_started_at": "2026-10-08T05:40:07Z",
        "updated_at": "2026-10-08T05:43:00Z",
    }
    late = {
        **early_run,
        "run_attempt": 2,
        "conclusion": "failure",
        "run_started_at": "2026-10-08T05:53:00Z",
        "updated_at": "2026-10-08T05:54:50Z",
    }
    latest_run = late if rerun else early_run
    old_steps = [
        ("Check out authoritative default branch", "success"),
        ("Record exact checked-out default-branch revision", "success"),
        (
            "Plan exact correlated machine dispatch decision",
            "success" if potentially_emitting else "failure",
        ),
        ("Upload qualified non-writing Runtime repair admission", "skipped"),
        (
            "Upload exact run-scoped machine dispatch result",
            "success" if potentially_emitting else "skipped",
        ),
    ]
    paths: list[str] = []
    old_dispatch = json.dumps(
        {
            "schema": bridge.DISPATCH_RESULT_SCHEMA,
            "request_comment_id": old_id,
            "default_branch_revision": REVISION,
            "disposition": "NO_WORK",
            "reason": "no-eligible-issue",
        }
    ).encode()

    if retained:
        old_dispatch = _carrier_dispatch_result_bytes(
            carrier.QualifiedCarrierPlan(90, 777, 1, 999, digest, plan),
            request_comment_id=old_id,
        )

    def read(namespace: str, token: str, endpoint: str) -> object:
        paths.append(endpoint)
        if endpoint == "":
            return {"full_name": repo, "default_branch": "main"}
        if endpoint.startswith(prefix):
            if history == "uncounted-workflow-history":
                return {"workflow_runs": [latest_run]}
            if history == "capped-duplicate-run":
                query = parse_qs(urlsplit(endpoint).query)
                page_number = int(query["page"][0])
                rows = [
                    latest_run,
                    *(
                        {
                            "id": 10_000 + i,
                            "display_title": f"unrelated {i}",
                            "event": "issue_comment",
                        }
                        for i in range(999)
                    ),
                ]
                if "event" not in query:
                    rows.append({**latest_run, "id": 20_001})
                return {
                    "total_count": len(rows),
                    "workflow_runs": rows[(page_number - 1) * 100 : page_number * 100],
                }
            observed = (
                late
                if history == "rerun-during-readback" and paths.count(endpoint) > 1
                else latest_run
            )
            return {"total_count": 1, "workflow_runs": [observed]}
        if endpoint == f"actions/runs/{old_run_id}":
            return late if history == "rerun-during-readback" else latest_run
        if endpoint == f"contents/{WORKFLOW_PATH}?ref={REVISION}":
            return {
                "type": "file",
                "path": str(WORKFLOW_PATH),
                "sha": "f7f0cee6e03cfc14fb8f0c64c35bf2559d1e6252",
            }
        if endpoint == f"actions/runs/{old_run_id}/attempts/1":
            return early_run
        if endpoint == f"actions/runs/{old_run_id}/attempts/2":
            return latest_run
        if endpoint.partition("?")[0] == f"actions/runs/{old_run_id}/attempts/1/jobs":
            return {
                "total_count": 3 if history == "incomplete-jobs" else 2,
                "jobs": [
                    {
                        "id": 552,
                        "name": "bridge",
                        "run_id": old_run_id,
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "status": "completed",
                        "conclusion": early_run["conclusion"],
                        "started_at": "2026-10-08T05:40:10Z",
                        "completed_at": "2026-10-08T05:42:55Z",
                        "steps": [
                            {
                                "number": index,
                                "name": name,
                                "status": "completed",
                                "conclusion": conclusion,
                            }
                            for index, (name, conclusion) in zip(
                                (2, 5, 6, 7, 8), old_steps, strict=True
                            )
                        ],
                    },
                    {
                        "id": 553,
                        "name": "verify_quality",
                        "run_id": old_run_id,
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "status": "completed",
                        "conclusion": "skipped",
                        "steps": [],
                    },
                ],
            }
        if endpoint == f"actions/runs/{old_run_id}/attempts/2/jobs":
            return None  # The terminal summary alone cannot settle a later attempt.
        if endpoint.startswith(f"actions/runs/{old_run_id}/artifacts"):
            if history == "before-first-emission" or retained:
                return {
                    "total_count": 1,
                    "artifacts": [
                        {
                            "id": 556,
                            "name": "dispatch-result.json",
                            "expired": False,
                            "digest": "sha256:" + hashlib.sha256(old_dispatch).hexdigest(),
                            "workflow_run": {"id": old_run_id, "head_sha": REVISION},
                        }
                    ],
                }
            return None  # Earlier bytes cannot be read or assumed absent.
        if endpoint == "issues/comments/90":
            return worker
        if endpoint == "issues/comments/92":
            return accepted
        if endpoint.startswith("actions/workflows/scheduled-agent-application.yml/runs?"):
            return {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": bridge.render_application_run_name(90),
                        "path": ".github/workflows/scheduled-agent-application.yml",
                        "event": "issue_comment",
                        "repository": {"full_name": repo},
                        "head_repository": {"full_name": repo},
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "created_at": "2026-10-08T05:50:05Z",
                        "run_started_at": "2026-10-08T05:50:06Z",
                        "updated_at": "2026-10-08T05:52:30Z",
                    }
                ],
            }
        return base_read(namespace, token, endpoint)

    def read_artifact(_repository: str, _token: str, endpoint: str) -> bytes:
        paths.append(endpoint)
        if endpoint == "actions/artifacts/556/zip":
            return old_dispatch
        assert endpoint == "actions/artifacts/999/zip"
        return plan_bytes

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", read_artifact)
    completion = bridge._application_job(
        repo,
        "token",
        90,
        read=read,
        record=record,
        accepted_decision_sha256=accepted_digest,
        issue_comments=issue_comments,
        recent_comments=(current,) if history == "none" else (early, current),
        current_dispatch_request_comment_id=100,
        current_revision="e" * 40 if history.startswith("before-first-emission") else REVISION,
    )
    assert "actions/artifacts/999/zip" in paths, "the current exact Carrier was read"
    if history in {"none", "before-first-emission", "before-first-emission-unavailable"}:
        assert completion.state == "RESUMABLE", (
            "a terminal A1 before the proven first possible emission cannot block the Carrier"
        )
        assert completion.reason == "application-completion-carrier-required"
        assert completion.qualified_carrier is not None
        assert completion.qualified_carrier.plan == plan
    else:
        assert completion.state == "INVALID"
        assert completion.qualified_carrier is None
    if retained:
        assert completion.reason == "application-completion-carrier-outcome-missing"
        assert "actions/artifacts/556/zip" in paths
    if history == "before-first-emission-unavailable":
        assert not any(f"runs/{old_run_id}/artifacts" in endpoint for endpoint in paths)
        assert "actions/artifacts/556/zip" not in paths
    assert not any(f"runs/{old_run_id}/attempts/" in endpoint for endpoint in paths)


def test_completed_application_blocks_refused_carrier_outcome_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _carrier_plan_fixture()
    carrier_raw = json.dumps(
        carrier.carrier_plan_document(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    carrier_digest = f"sha256:{hashlib.sha256(carrier_raw).hexdigest()}"
    recovery = _qualified_recovery_fixture(artifact_id=997)
    report = _carrier_outcome_fixture(
        plan,
        recovery,
        carrier_artifact_id=999,
        carrier_artifact_digest=carrier_digest,
        outcome="REFUSED",
    )
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: recovery,
    )
    monkeypatch.setattr(
        bridge,
        "read_github_artifact_bytes",
        lambda *_args: carrier_raw,
    )
    completion = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=_carrier_completion_reader(carrier_digest=carrier_digest),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recent_comments=(
            _trusted_connector_comment(
                92,
                carrier.render_carrier_outcome_report(report),
            ),
        ),
        current_dispatch_request_comment_id=100,
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-carrier-outcome-incomplete"
    assert completion.qualified_carrier is None


@pytest.mark.parametrize(
    ("case", "carrier_error"),
    [
        ("non-mapping", "application carrier artifact listing is incomplete"),
        ("incomplete", "application carrier artifact listing is incomplete"),
        ("duplicate", "application carrier artifact identity is ambiguous"),
        ("expired", "application carrier Artifact identity is invalid"),
        ("wrong-run", "application carrier Artifact identity is invalid"),
        ("wrong-head", "application carrier Artifact identity is invalid"),
        ("invalid-digest", "application carrier Artifact identity is invalid"),
    ],
)
def test_shared_run_artifact_metadata_preserves_both_consumer_failures(
    monkeypatch: pytest.MonkeyPatch, case: str, carrier_error: str
) -> None:
    """Both consumers reject the same bad metadata without downloading or replaying."""

    def inventory(name: str) -> object:
        if case == "non-mapping":
            return []
        artifact: dict[str, object] = {
            "id": 999,
            "name": name,
            "expired": case == "expired",
            "digest": "sha256:" + "a" * 64,
            "workflow_run": {
                "id": 778 if case == "wrong-run" else 777,
                "head_sha": "b" * 40 if case == "wrong-head" else REVISION,
            },
        }
        if case == "invalid-digest":
            artifact["digest"] = "sha256:not-a-digest"
        entries = [artifact]
        if case == "duplicate":
            entries.append(dict(artifact))
        return {
            "total_count": len(entries) + (1 if case == "incomplete" else 0),
            "artifacts": entries,
        }

    def no_artifact_download(*_args: object) -> bytes:
        raise AssertionError("invalid metadata must not request Artifact bytes")

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", no_artifact_download)

    def carrier_read(_repository: str, _token: str, path: str) -> object:
        assert path == "actions/runs/777/artifacts?per_page=100"
        return inventory("carrier-plan.json")

    job = carrier.QualifiedApplicationJob(
        id=888,
        status="completed",
        conclusion="success",
        steps=(("Upload exact external carrier plan", "success"),),
    )
    with pytest.raises(RuntimeError, match=f"^{carrier_error}$"):
        bridge._qualified_carrier_for_application_run(
            "owner/repo",
            "token",
            90,
            run={"head_sha": REVISION},
            run_id=777,
            run_attempt=1,
            job=job,
            record=_accepted_carrier_record(),
            read=carrier_read,
        )

    def prior_read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            return {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "id": 777,
                        "display_title": bridge.render_dispatch_run_name(91),
                        "status": "completed",
                        "head_sha": REVISION,
                    }
                ],
            }
        assert path == "actions/runs/777/artifacts?per_page=100"
        return inventory("dispatch-result.json")

    assert (
        bridge._prior_dispatch_handoff_reason(
            "owner/repo",
            "token",
            recent_comments=(_trusted_connector_comment(91, REQUEST_BODY),),
            owner="owner",
            current_dispatch_request_comment_id=100,
            plan_id="carrier-plan-" + "e" * 64,
            read=prior_read,
        )
        == "application-completion-carrier-prior-dispatch-artifact-unavailable"
    )


def test_completed_application_distinguishes_absent_from_incomplete_carrier_listing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _accepted_carrier_record()
    recovery = _qualified_recovery_fixture(
        recovery_attempt=4,
        prior_failures=("6" * 64, "7" * 64, "8" * 64),
    )
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: recovery,
    )

    def reader(total_count: int) -> bridge.GitHubReader:
        def fake_read(_repository: str, _token: str, path: str) -> object:
            if path.startswith("actions/workflows/"):
                return {
                    "workflow_runs": [
                        {
                            "id": 777,
                            "display_title": "Scheduled Agent Application 90",
                            "status": "completed",
                            "run_attempt": 50,
                            "head_sha": REVISION,
                        }
                    ]
                }
            if path == "actions/runs/777/attempts/50/jobs":
                return {"total_count": 1, "jobs": [{"id": 888, "name": "apply", "run_attempt": 50}]}
            if path == "actions/runs/777/artifacts?per_page=100":
                return {"total_count": total_count, "artifacts": []}
            raise AssertionError(path)

        return fake_read

    absent = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=reader(0),
        record=record,
        accepted_decision_sha256="a" * 64,
    )
    incomplete = bridge._application_job(
        "owner/repo",
        "token",
        90,
        read=reader(1),
        record=record,
        accepted_decision_sha256="a" * 64,
    )

    assert (absent.state, absent.reason, absent.job_id) == (
        "RESUMABLE",
        "application-completion-continuation-required",
        None,
    )
    assert (incomplete.state, incomplete.reason) == (
        "INVALID",
        "application-completion-carrier-evidence-invalid",
    )


def test_qualified_carrier_consumer_executes_connector_and_skips_complete() -> None:
    plan = _carrier_plan_fixture()
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest="sha256:" + "3" * 64,
        plan=plan,
    )
    remote = {"sha": "a" * 40}
    calls: list[str] = []

    def qualify(_qualified: carrier.QualifiedCarrierPlan) -> carrier.CarrierQualification:
        return "COMPLETE" if remote["sha"] == "b" * 40 else "ELIGIBLE"

    def connector(exact_plan: carrier.CarrierPlan) -> None:
        calls.append(exact_plan.plan_id)
        remote["sha"] = cast(str, exact_plan.requested["sha"])

    assert (
        carrier.consume_qualified_carrier(qualified, qualify=qualify, connector=connector)
        == "executed-complete"
    )
    assert calls == [plan.plan_id]
    assert (
        carrier.consume_qualified_carrier(qualified, qualify=qualify, connector=connector)
        == "already-complete"
    )
    assert calls == [plan.plan_id]


def test_qualified_carrier_consumer_reconciles_lost_response_without_resend() -> None:
    plan = _carrier_plan_fixture()
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest="sha256:" + "4" * 64,
        plan=plan,
    )
    remote = {"sha": "a" * 40}
    calls = 0

    def qualify(_qualified: carrier.QualifiedCarrierPlan) -> carrier.CarrierQualification:
        return "COMPLETE" if remote["sha"] == "b" * 40 else "ELIGIBLE"

    def connector(exact_plan: carrier.CarrierPlan) -> None:
        nonlocal calls
        calls += 1
        remote["sha"] = cast(str, exact_plan.requested["sha"])
        raise TimeoutError("response lost after server write")

    assert (
        carrier.consume_qualified_carrier(qualified, qualify=qualify, connector=connector)
        == "reconciled-complete"
    )
    assert calls == 1


def test_carrier_outcome_report_round_trips_exact_lineage() -> None:
    report = carrier.CarrierOutcomeReport(
        repository="owner/repo",
        issue_number=322,
        request_comment_id=90,
        accepted_decision_sha256="a" * 64,
        continuation_correlation="b" * 64,
        predecessor_run_id=777,
        predecessor_run_attempt=1,
        predecessor_job_id=888,
        recovery_artifact_id=997,
        recovery_artifact_digest="sha256:" + "3" * 64,
        failure_evidence_sha256="4" * 64,
        recovery_episode_sha256="5" * 64,
        carrier_artifact_id=999,
        carrier_artifact_digest="sha256:" + "6" * 64,
        plan_id=_carrier_plan_fixture().plan_id,
        operation="pull-request-head-update",
        outcome="COMPLETE",
        mutation_status="COMPLETED",
        precondition="MATCH",
        observed_precondition_json=json.dumps(
            dict(_carrier_plan_fixture().expected), sort_keys=True, separators=(",", ":")
        ),
        postcondition="COMPLETE",
        unfinished_boundary="none",
        failure_code="none",
        failure_summary="none",
    )

    body = carrier.render_carrier_outcome_report(report)

    assert body.splitlines()[0] == "APPLICATION_CARRIER_OUTCOME"
    assert carrier.parse_carrier_outcome_report(body) == report


def test_carrier_outcome_report_rejects_malformed_evidence_and_parses_shape_only() -> None:
    report = carrier.CarrierOutcomeReport(
        repository="owner/repo",
        issue_number=322,
        request_comment_id=90,
        accepted_decision_sha256="a" * 64,
        continuation_correlation="b" * 64,
        predecessor_run_id=777,
        predecessor_run_attempt=1,
        predecessor_job_id=888,
        recovery_artifact_id=997,
        recovery_artifact_digest="sha256:" + "3" * 64,
        failure_evidence_sha256="4" * 64,
        recovery_episode_sha256="5" * 64,
        carrier_artifact_id=999,
        carrier_artifact_digest="sha256:" + "6" * 64,
        plan_id=_carrier_plan_fixture().plan_id,
        operation="pull-request-head-update",
        outcome="COMPLETE",
        mutation_status="COMPLETED",
        precondition="MATCH",
        observed_precondition_json=json.dumps(
            dict(_carrier_plan_fixture().expected), sort_keys=True, separators=(",", ":")
        ),
        postcondition="COMPLETE",
        unfinished_boundary="none",
        failure_code="none",
        failure_summary="none",
    )
    body = carrier.render_carrier_outcome_report(report)

    assert carrier.parse_carrier_outcome_report(body + "\n") is None
    assert (
        carrier.parse_carrier_outcome_report(
            body.replace("Postcondition: COMPLETE", "Postcondition: UNKNOWN")
        )
        is None
    )
    other_repository_body = body.replace("Repository: owner/repo", "Repository: other/repo")
    assert carrier.parse_carrier_outcome_report(other_repository_body) is not None

    short_report = replace(report, observed_precondition_json='{"a":1}')
    short_body = carrier.render_carrier_outcome_report(short_report)
    encoded_line = next(
        line
        for line in short_body.splitlines()
        if line.startswith("Observed-Precondition-JSON-B64: ")
    )
    encoded = encoded_line.removeprefix("Observed-Precondition-JSON-B64: ")
    assert len(encoded) % 4 == 2
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    final_index = alphabet.index(encoded[-1])
    noncanonical_index = (final_index & 0b110000) | ((final_index + 1) & 0b001111)
    noncanonical = encoded[:-1] + alphabet[noncanonical_index]
    padding = "=" * (-len(encoded) % 4)
    assert base64.urlsafe_b64decode(encoded + padding) == base64.urlsafe_b64decode(
        noncanonical + padding
    )
    assert (
        carrier.parse_carrier_outcome_report(
            short_body.replace(encoded_line, encoded_line.removesuffix(encoded) + noncanonical)
        )
        is None
    )


def test_carrier_documents_reject_tampering_and_dispatch_round_trips_handoff() -> None:
    plan = _carrier_plan_fixture()
    document = carrier.carrier_plan_document(plan)
    tampered = dict(document)
    tampered_requested = dict(cast(dict[str, object], document["requested"]))
    tampered_requested["sha"] = "c" * 40
    tampered["requested"] = tampered_requested
    with pytest.raises(ValueError, match="content address"):
        carrier.parse_carrier_plan_document(tampered)

    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest="sha256:" + "5" * 64,
        plan=plan,
    )
    continuation = bridge.render_application_continuation_request(
        repository="owner/repo",
        issue_number=322,
        original_request_comment_id=90,
        accepted_decision_sha256="6" * 64,
        predecessor_run_id=7001,
        predecessor_run_attempt=1,
        predecessor_job_id=7002,
        predecessor_artifact_id=7003,
        predecessor_artifact_digest="sha256:" + "1" * 64,
        failure_evidence_sha256="2" * 64,
        recovery_episode_sha256="3" * 64,
    )
    failed = _decision("FAIL_CLOSED")
    failed = DispatchDecision(
        completeness=failed.completeness,
        observation_provenance=failed.observation_provenance,
        formal_issue_ids=failed.formal_issue_ids,
        preactivation_candidate_ids=failed.preactivation_candidate_ids,
        selected_issue_id=None,
        selected_routing=None,
        disposition="FAIL_CLOSED",
        reason="application-completion-carrier-required",
    )
    rendered = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=failed,
        application_continuation=continuation,
        qualified_carrier=qualified,
    )
    parsed = bridge.parse_dispatch_result_document(rendered)

    assert parsed.application_continuation == continuation
    assert parsed.qualified_carrier == qualified


def test_continuation_chain_selects_one_leaf_and_preserves_branches() -> None:
    latest_runs = (
        {
            "id": 700,
            "display_title": "Scheduled Agent Application 90",
            "run_attempt": 50,
        },
        {
            "id": 701,
            "display_title": "Scheduled Agent Application 101",
            "run_attempt": 1,
        },
        {
            "id": 702,
            "display_title": "Scheduled Agent Application 102",
            "run_attempt": 1,
        },
    )
    linear_leaf = bridge._continuation_leaf_comment_ids(
        request_comment_id=90,
        continuation_predecessors={101: (700, 1), 102: (701, 1)},
        workflow_runs=latest_runs,
    )
    assert linear_leaf == (102,)

    branched_leaves = bridge._continuation_leaf_comment_ids(
        request_comment_id=90,
        continuation_predecessors={101: (700, 50), 102: (700, 50)},
        workflow_runs=latest_runs,
    )
    assert branched_leaves == (101, 102)

    incomplete = bridge._continuation_leaf_comment_ids(
        request_comment_id=90,
        continuation_predecessors={101: (700, 1)},
        workflow_runs=(latest_runs[0],),
    )
    assert incomplete is None


def test_322_legacy_continuation_transports_are_not_new_failure_qualified_transitions() -> None:
    """Old continuation transports cannot qualify a new failure transition."""

    body = (
        "APPLICATION_CONTINUATION\n"
        "Issue: 322\n"
        "Original-Request-Comment: 6019133874\n"
        "Accepted-Decision-SHA256: "
        "9c545558249285ec6d4fa632970dfa7157774d75bf2b6e46889e240a175cbd54\n"
        "Continuation-Correlation: "
        "54ae08a7d74fc4a73820abce47a38c49b918827d905e1725b3cd9d869a41bb5a"
    )

    # Actual #364 and #365 comments use the same five-line legacy envelope.
    # Recognizing their run names is read-only historical reconstruction;
    # it cannot invent predecessor run/job, artifact, or fresh failure digest.
    for comment_id in (6029741785, 6047718564):
        title = f"Scheduled Agent Application {comment_id}"
        assert bridge.parse_application_run_name(title) == comment_id
        assert bridge.parse_application_continuation_request(body) is None

    assert (
        bridge._continuation_leaf_comment_ids(
            request_comment_id=6019133874,
            continuation_predecessors={},
            workflow_runs=(),
        )
        == ()
    )


def test_application_continuation_binds_exact_failure_transition() -> None:
    render = bridge.render_application_continuation_request
    first = render(
        repository="owner/repo",
        issue_number=322,
        original_request_comment_id=987,
        accepted_decision_sha256="a" * 64,
        predecessor_run_id=12345,
        predecessor_run_attempt=2,
        predecessor_job_id=23456,
        predecessor_artifact_id=34567,
        predecessor_artifact_digest="sha256:" + "b" * 64,
        failure_evidence_sha256="c" * 64,
        recovery_episode_sha256="d" * 64,
    )
    duplicate = render(
        repository="owner/repo",
        issue_number=322,
        original_request_comment_id=987,
        accepted_decision_sha256="a" * 64,
        predecessor_run_id=12345,
        predecessor_run_attempt=2,
        predecessor_job_id=23456,
        predecessor_artifact_id=34567,
        predecessor_artifact_digest="sha256:" + "b" * 64,
        failure_evidence_sha256="c" * 64,
        recovery_episode_sha256="d" * 64,
    )
    parsed = bridge.parse_application_continuation_request(first)

    assert first == duplicate
    assert parsed is not None
    assert getattr(parsed, "predecessor_run_id", None) == 12345
    assert getattr(parsed, "predecessor_run_attempt", None) == 2
    assert getattr(parsed, "predecessor_job_id", None) == 23456
    assert getattr(parsed, "predecessor_artifact_id", None) == 34567
    assert getattr(parsed, "predecessor_artifact_digest", None) == "sha256:" + "b" * 64
    assert getattr(parsed, "failure_evidence_sha256", None) == "c" * 64
    assert getattr(parsed, "recovery_episode_sha256", None) == "d" * 64

    next_body = render(
        repository="owner/repo",
        issue_number=322,
        original_request_comment_id=987,
        accepted_decision_sha256="a" * 64,
        predecessor_run_id=12346,
        predecessor_run_attempt=1,
        predecessor_job_id=23457,
        predecessor_artifact_id=34568,
        predecessor_artifact_digest="sha256:" + "e" * 64,
        failure_evidence_sha256="f" * 64,
        recovery_episode_sha256="d" * 64,
    )
    next_parsed = bridge.parse_application_continuation_request(next_body)

    assert next_body != first
    assert next_parsed is not None
    assert getattr(next_parsed, "recovery_episode_sha256", None) == getattr(
        parsed, "recovery_episode_sha256", None
    )
    assert getattr(next_parsed, "continuation_correlation", None) != getattr(
        parsed, "continuation_correlation", None
    )


def test_unreported_carrier_handoff_is_found_before_later_noncarrier_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _carrier_plan_fixture()
    carrier_raw = json.dumps(
        carrier.carrier_plan_document(plan),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    carrier_digest = f"sha256:{hashlib.sha256(carrier_raw).hexdigest()}"
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )
    older_result = _carrier_dispatch_result_bytes(
        qualified,
        request_comment_id=91,
    )
    newer_result = bridge.render_dispatch_result_document(
        request_comment_id=98,
        default_branch_revision=REVISION,
        decision=_decision("FAIL_CLOSED"),
    ).encode("utf-8")
    artifacts = {
        5601: older_result,
        5602: newer_result,
    }
    digests = {
        artifact_id: f"sha256:{hashlib.sha256(raw).hexdigest()}"
        for artifact_id, raw in artifacts.items()
    }

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            return {
                "workflow_runs": [
                    {
                        "id": 555,
                        "display_title": bridge.render_dispatch_run_name(91),
                        "status": "completed",
                        "head_sha": REVISION,
                    },
                    {
                        "id": 558,
                        "display_title": bridge.render_dispatch_run_name(98),
                        "status": "completed",
                        "head_sha": REVISION,
                    },
                ]
            }
        if path == "actions/runs/555/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 5601,
                        "name": "dispatch-result.json",
                        "expired": False,
                        "digest": digests[5601],
                        "workflow_run": {"id": 555, "head_sha": REVISION},
                    }
                ],
            }
        if path == "actions/runs/558/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 5602,
                        "name": "dispatch-result.json",
                        "expired": False,
                        "digest": digests[5602],
                        "workflow_run": {"id": 558, "head_sha": REVISION},
                    }
                ],
            }
        raise AssertionError(path)

    monkeypatch.setattr(
        bridge,
        "read_github_artifact_bytes",
        lambda _repository, _token, path: artifacts[int(path.split("/")[2])],
    )
    status = bridge._prior_dispatch_handoff_reason(
        "owner/repo",
        "token",
        recent_comments=(
            _trusted_connector_comment(91, REQUEST_BODY),
            _trusted_connector_comment(98, REQUEST_BODY),
        ),
        owner="owner",
        current_dispatch_request_comment_id=100,
        plan_id=plan.plan_id,
        read=read,
    )

    assert status == "application-completion-carrier-outcome-missing"


def test_qualifier_uses_full_runtime_shard_history_for_prior_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    change = "runtime-shard-history-beyond-thirty-days"
    request = _effect_request_comment(
        comment_id=102,
        created_at="2026-09-18T01:00:00Z",
        action="explore-change",
        role="lead",
        issue_number=138,
        change=change,
    )
    decision = _application_decision_comment(request, comment_id=103)
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:explore-change"}],
        "body": f"Change: {change}",
    }
    first_page = [
        {
            "id": comment_id,
            "body": "unrelated runtime comment",
            "created_at": "2026-06-01T00:00:00Z",
            "user": {"login": "human"},
        }
        for comment_id in range(1, 101)
    ]
    older_request = {
        **_trusted_connector_comment(
            101,
            "DISPATCH_REQUEST\nRequested-At: 2026-07-01T00:00:00Z",
        ),
        "created_at": "2026-07-01T00:00:00Z",
    }
    current_request = _trusted_connector_comment(
        104,
        "DISPATCH_REQUEST\nRequested-At: 2026-10-08T00:00:00Z",
    )
    shard_query_paths: list[str] = []
    captured_runtime_comments: list[tuple[Mapping[str, object], ...]] = []

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [request]
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path.startswith("issues/142/comments?"):
            shard_query_paths.append(path)
            assert "since=" not in path
            if path.endswith("page=1"):
                return first_page
            if path.endswith("page=2"):
                return [older_request, current_request]
            raise AssertionError(path)
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return []
        raise AssertionError(path)

    def no_frontier(**_kwargs: object) -> tuple[None, bool]:
        return None, False

    def no_continuations(**_kwargs: object) -> tuple[int, ...]:
        return ()

    def capture_runtime_comments(
        *,
        recent_comments: tuple[Mapping[str, object], ...],
        **_kwargs: object,
    ) -> bridge.ApplicationCompletion:
        captured_runtime_comments.append(recent_comments)
        return bridge.ApplicationCompletion("INVALID", "captured-runtime-history")

    monkeypatch.setattr(bridge, "_derive_frontier", no_frontier)
    monkeypatch.setattr(bridge, "_continuation_transport_comment_ids", no_continuations)
    monkeypatch.setattr(bridge, "_accepted_application_state", capture_runtime_comments)

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        read=read,
        current_dispatch_request_comment_id=104,
        current_dispatch_issue_number=142,
        now=datetime(2026, 10, 8, tzinfo=UTC),
    )

    assert completion.reason == "captured-runtime-history"
    assert len(shard_query_paths) == 2
    assert shard_query_paths[0].endswith("page=1")
    assert shard_query_paths[1].endswith("page=2")
    assert len(captured_runtime_comments) == 1
    runtime_comments = captured_runtime_comments[0]
    assert len(runtime_comments) == 102
    assert tuple(comment["id"] for comment in runtime_comments[-2:]) == (101, 104)
    assert runtime_comments[-2]["created_at"] == "2026-07-01T00:00:00Z"

    status = bridge._prior_dispatch_handoff_reason(
        "owner/repo",
        "token",
        recent_comments=runtime_comments,
        owner="owner",
        current_dispatch_request_comment_id=104,
        plan_id=_carrier_plan_fixture().plan_id,
        read=lambda _repository, _token, path: (
            {"workflow_runs": []}
            if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?")
            else (_ for _ in ()).throw(AssertionError(path))
        ),
    )
    assert status == "application-completion-carrier-prior-dispatch-incomplete"


def test_qualifier_resolves_continuation_on_prior_runtime_shard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = bridge.WorkerRequest(138, "lead", "explore-change")
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        issue_number=138,
        role=source.role,
        action=source.action,
    )
    decision = _application_decision_comment(request)
    decision_digest = hashlib.sha256(cast(str, decision["body"]).encode()).hexdigest()
    continuation = bridge.render_application_continuation_request(
        repository="owner/repo",
        issue_number=138,
        original_request_comment_id=654,
        accepted_decision_sha256=decision_digest,
        predecessor_run_id=800,
        predecessor_run_attempt=1,
        predecessor_job_id=801,
        predecessor_artifact_id=802,
        predecessor_artifact_digest="sha256:" + "3" * 64,
        failure_evidence_sha256="4" * 64,
        recovery_episode_sha256="5" * 64,
    )
    prior_shard_continuation = _trusted_connector_comment(901, continuation)
    prior_shard_continuation["created_at"] = "2026-09-18T02:00:00Z"
    current_shard_request = _trusted_connector_comment(
        902, "DISPATCH_REQUEST\nRequested-At: 2026-10-21T01:00:00Z"
    )
    observed: list[tuple[int, ...] | None] = []

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("issues/138/comments?"):
            return [decision]
        if path.startswith("issues/comments?"):
            assert "2026-09-18" in path  # ACCEPT predates the 30-day window.
            return [request, prior_shard_continuation]
        if path.startswith("issues/142/comments?"):
            return [current_shard_request]
        if path == "issues/138":
            return _current_source_issue()
        if path.startswith("issues/138/timeline?"):
            return _preactivation_admission()
        raise AssertionError(path)

    def capture_accepted(**kwargs: object) -> bridge.ApplicationCompletion:
        observed.append(cast(tuple[int, ...] | None, kwargs["continuation_transport_comment_ids"]))
        assert kwargs["recent_comments"] == (current_shard_request,)
        return bridge.ApplicationCompletion("INVALID", "observed-cross-shard-lineage")

    monkeypatch.setattr(bridge, "_derive_frontier", lambda **_kw: (None, False))
    monkeypatch.setattr(bridge, "_accepted_application_state", capture_accepted)
    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_args, **_kwargs: (
            {"display_title": "Scheduled Agent Application 654", "id": 800, "run_attempt": 1},
            {"display_title": "Scheduled Agent Application 901", "id": 803, "run_attempt": 1},
        ),
    )

    completion = bridge.qualify_application_completion(
        "owner/repo",
        "token",
        source=source,
        current_revision=REVISION,
        current_dispatch_request_comment_id=902,
        current_dispatch_issue_number=142,
        now=datetime(2026, 10, 21, tzinfo=UTC),
        read=read,
    )

    assert completion.reason == "observed-cross-shard-lineage"
    assert observed == [(901,)]


def test_prior_dispatch_without_a_visible_run_fails_closed_before_carrier_reissue() -> None:
    status = bridge._prior_dispatch_handoff_reason(
        "owner/repo",
        "token",
        recent_comments=(_trusted_connector_comment(91, REQUEST_BODY),),
        owner="owner",
        current_dispatch_request_comment_id=100,
        plan_id=_carrier_plan_fixture().plan_id,
        read=lambda _repository, _token, path: (
            {"workflow_runs": []}
            if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?")
            else (_ for _ in ()).throw(AssertionError(path))
        ),
    )

    assert status == "application-completion-carrier-prior-dispatch-incomplete"


def test_malformed_prior_dispatch_handoff_cannot_disappear_from_history() -> None:
    """An orphaned connector dispatch marker is not proof of no prior plan."""
    reads: list[str] = []

    def read(_repository: str, _token: str, path: str) -> object:
        reads.append(path)
        return {"workflow_runs": []}

    status = bridge._prior_dispatch_handoff_reason(
        "owner/repo",
        "token",
        recent_comments=(
            _trusted_connector_comment(90, f"{REQUEST_BODY}\nExtra: orphaned"),
            _trusted_connector_comment(91, REQUEST_BODY),
        ),
        owner="owner",
        current_dispatch_request_comment_id=100,
        plan_id=_carrier_plan_fixture().plan_id,
        read=read,
    )

    assert status == "application-completion-carrier-prior-dispatch-incomplete"
    assert reads == []


def test_unanswered_human_question_wait_is_derived_before_semantic_ingress() -> None:
    change = "human-wait-test"
    formal = _formal_frontier_comment(
        100,
        action="resolve-question",
        role="lead",
        result="human-decision-required",
        successor="Lead / resolve-question",
        request_id=90,
        change=change,
    )
    formal["updated_at"] = formal["created_at"]
    predecessor = _formal_frontier_comment(
        80,
        action="implement-change",
        role="executor",
        result="spec-blocker",
        successor="Lead / resolve-question",
        request_id=70,
        change=change,
    )
    predecessor["updated_at"] = predecessor["created_at"]
    current_issue = {
        "number": 138,
        "title": "Human wait regression",
        "state": "open",
        "created_at": "2026-09-17T00:00:00Z",
        "closed_at": None,
        "body": f"Change: {change}",
        "labels": [{"name": "action:resolve-question"}],
        "updated_at": formal["created_at"],
    }
    timeline = [
        {"id": 80, "event": "commented", "created_at": predecessor["created_at"]},
        {
            "id": 998,
            "event": "unlabeled",
            "created_at": "2026-09-18T02:00:09Z",
            "label": {"name": "action:implement-change"},
        },
        {
            "id": 999,
            "event": "labeled",
            "created_at": "2026-09-18T02:00:09Z",
            "label": {"name": "action:resolve-question"},
        },
        {"id": 100, "event": "commented", "created_at": formal["created_at"]},
    ]
    comments = [predecessor, formal]

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "issues/138":
            return current_issue
        if path.startswith("issues/138/comments?"):
            return comments
        if path.startswith("issues/138/timeline?"):
            return timeline
        if path == f"compare/{REVISION}...{'d' * 40}":
            return {"status": "ahead", "base_commit": {"sha": REVISION}}
        raise AssertionError(path)

    source = bridge.WorkerRequest(138, "lead", "resolve-question")
    fixture_value = "unused-by-fake-reader"
    qualification = bridge.build_qualification_input(
        issue_number=138,
        change=change,
        state="open",
        current_routing=("lead", "resolve-question"),
        comments=tuple(comments),
        current_revision=REVISION,
        lifecycle_events=tuple(timeline),
    )
    assert bridge.qualify_current_formal_consequence(qualification).qualified, (
        bridge.qualify_current_formal_consequence(qualification)
    )
    frontier, qualified = bridge._derive_frontier(
        repository="owner/repo",
        token=fixture_value,
        source=source,
        current_issue=current_issue,
        issue_comments=tuple(comments),
        lifecycle_events=tuple(timeline),
        current_revision=REVISION,
        read=read,
    )
    assert qualified, frontier
    assert (
        bridge.derive_unanswered_human_wait(
            "owner/repo",
            fixture_value,
            source=source,
            current_revision=REVISION,
            read=read,
        )
        is True
    )
    # The exact unchanged request never receives semantic ingress on a later wake.
    decision = _decision("AUTHORIZE", issue_number=138, routing=("lead", "resolve-question"))
    suppressed = bridge.apply_derived_human_wait(
        decision,
        repository="owner/repo",
        token=fixture_value,
        current_revision=REVISION,
        read=read,
    )
    assert suppressed.disposition == "FAIL_CLOSED"
    assert suppressed.reason == "human-question-awaiting-new-evidence"
    machine = bridge.plan_dispatch_decision(
        event=_event(),
        default_branch_revision=REVISION,
        decision=suppressed,
    )
    assert machine.should_emit
    assert machine.result_body is not None
    machine_result = json.loads(machine.result_body)
    assert machine_result["disposition"] == "FAIL_CLOSED"
    assert "action" not in machine_result
    assert "issue_number" not in machine_result

    comments.append(
        {
            "id": 101,
            "created_at": "2026-09-18T02:00:11Z",
            "updated_at": "2026-09-18T02:00:11Z",
            "body": "Please continue",
            "user": {"login": "human"},
            "performed_via_github_app": None,
        }
    )
    current_issue["updated_at"] = "2026-09-18T02:00:11Z"
    resumed = bridge.apply_derived_human_wait(
        decision,
        repository="owner/repo",
        token=fixture_value,
        current_revision=REVISION,
        read=read,
    )
    assert resumed == decision

    comments.pop()
    current_issue["updated_at"] = formal["created_at"]
    timeline.append({"id": 1002, "event": "renamed", "created_at": "2026-09-18T02:00:11Z"})
    assert (
        bridge.apply_derived_human_wait(
            decision,
            repository="owner/repo",
            token=fixture_value,
            current_revision=REVISION,
            read=read,
        )
        == decision
    )
    timeline.pop()
    # A new authoritative main revision is conservatively re-evaluated, not
    # silenced by the old unanswered question.
    assert (
        bridge.apply_derived_human_wait(
            decision,
            repository="owner/repo",
            token=fixture_value,
            current_revision="d" * 40,
            read=read,
        )
        == decision
    )


def test_unanswered_human_wait_never_suppresses_other_actions() -> None:
    decision = _decision("AUTHORIZE", issue_number=138, routing=("executor", "implement-change"))
    fixture_value = "unused-by-fake-reader"
    assert (
        bridge.apply_derived_human_wait(
            decision,
            repository="owner/repo",
            token=fixture_value,
            current_revision=REVISION,
            read=lambda *_args: pytest.fail("irrelevant actions must not read Human wait evidence"),
        )
        == decision
    )


def test_carrier_outcome_consumer_blocks_duplicate_identical_reports() -> None:
    plan = _carrier_plan_fixture()
    recovery = _qualified_recovery_fixture(artifact_id=997)
    carrier_digest = "sha256:" + "6" * 64
    report_body = carrier.render_carrier_outcome_report(
        _carrier_outcome_fixture(
            plan,
            recovery,
            carrier_artifact_id=999,
            carrier_artifact_digest=carrier_digest,
        )
    )
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )

    outcome, reason = bridge._carrier_outcome_status(
        recent_comments=(
            _trusted_connector_comment(92, report_body),
            _trusted_connector_comment(93, report_body),
        ),
        owner="owner",
        repository="owner/repo",
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recovery_artifact=recovery,
        qualified_carrier=qualified,
    )

    assert outcome == "BLOCKED"
    assert reason == "application-completion-carrier-outcome-ambiguous"


@pytest.mark.parametrize("missing_plan_id", [False, True])
@pytest.mark.parametrize("contradictory_first", [False, True])
def test_carrier_outcome_blocks_same_lineage_plan_conflict_even_with_complete_report(
    missing_plan_id: bool,
    contradictory_first: bool,
) -> None:
    plan = _carrier_plan_fixture()
    recovery = _qualified_recovery_fixture(artifact_id=997)
    carrier_digest = "sha256:" + "6" * 64
    report = _carrier_outcome_fixture(
        plan,
        recovery,
        carrier_artifact_id=999,
        carrier_artifact_digest=carrier_digest,
    )
    valid_body = carrier.render_carrier_outcome_report(report)
    if missing_plan_id:
        contradictory_body = valid_body.replace(f"Plan-ID: {report.plan_id}\n", "")
        expected_reason = "application-completion-carrier-outcome-invalid"
    else:
        contradictory_body = carrier.render_carrier_outcome_report(
            replace(report, plan_id="carrier-plan-" + "f" * 64)
        )
        expected_reason = "application-completion-carrier-outcome-plan-reused"
    assert contradictory_body != valid_body
    bodies = (
        (contradictory_body, valid_body)
        if contradictory_first
        else (valid_body, contradictory_body)
    )
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )

    outcome, reason = bridge._carrier_outcome_status(
        recent_comments=tuple(
            _trusted_connector_comment(92 + index, body) for index, body in enumerate(bodies)
        ),
        owner="owner",
        repository="owner/repo",
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recovery_artifact=recovery,
        qualified_carrier=qualified,
    )

    assert outcome == "BLOCKED"
    assert reason == expected_reason


def test_carrier_outcome_consumer_ignores_unrelated_repository_lineage() -> None:
    plan = _carrier_plan_fixture()
    recovery = _qualified_recovery_fixture(artifact_id=997)
    carrier_digest = "sha256:" + "6" * 64
    report = replace(
        _carrier_outcome_fixture(
            plan,
            recovery,
            carrier_artifact_id=999,
            carrier_artifact_digest=carrier_digest,
        ),
        repository="other/repo",
    )
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest=carrier_digest,
        plan=plan,
    )

    outcome, reason = bridge._carrier_outcome_status(
        recent_comments=(
            _trusted_connector_comment(
                92,
                carrier.render_carrier_outcome_report(report),
            ),
        ),
        owner="owner",
        repository="owner/repo",
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recovery_artifact=recovery,
        qualified_carrier=qualified,
    )

    assert outcome == "NONE"
    assert reason is None


def test_carrier_outcome_cannot_claim_matching_precondition_with_other_observation() -> None:
    plan = _carrier_plan_fixture()
    recovery = _qualified_recovery_fixture(artifact_id=997)
    report = _carrier_outcome_fixture(
        plan,
        recovery,
        carrier_artifact_id=999,
        carrier_artifact_digest="sha256:" + "6" * 64,
    )
    mismatched_report = replace(
        report,
        observed_precondition_json=json.dumps(
            {"ref_sha": "c" * 40},
            sort_keys=True,
            separators=(",", ":"),
        ),
    )
    qualified = carrier.QualifiedCarrierPlan(
        request_comment_id=90,
        run_id=777,
        run_attempt=1,
        artifact_id=999,
        artifact_digest="sha256:" + "6" * 64,
        plan=plan,
    )

    outcome, reason = bridge._carrier_outcome_status(
        recent_comments=(
            _trusted_connector_comment(
                92,
                carrier.render_carrier_outcome_report(mismatched_report),
            ),
        ),
        owner="owner",
        repository="owner/repo",
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
        recovery_artifact=recovery,
        qualified_carrier=qualified,
    )

    assert outcome == "BLOCKED"
    assert reason == "application-completion-carrier-outcome-invalid"


@pytest.mark.parametrize("missing_count", [False, True])
def test_application_job_rejects_incomplete_job_inventory_before_recovery(
    monkeypatch: pytest.MonkeyPatch, missing_count: bool
) -> None:
    """A valid-looking first apply job does not prove an exhaustive inventory."""

    run = {
        "id": 777,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
    }
    monkeypatch.setattr(bridge, "_application_runs", lambda *_args, **_kwargs: [run])

    def read(_repo: str, _token: str, path: str) -> object:
        if path.startswith("actions/runs/777/attempts/1/jobs"):
            response: dict[str, object] = {
                "total_count": 2,
                "jobs": [{"id": 888, "name": "apply", "run_attempt": 1}],
            }
            if missing_count:
                del response["total_count"]
            return response
        raise AssertionError(path)

    completion = bridge._application_job("owner/repo", "token", 90, read=read)
    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-job-list-incomplete"


@pytest.mark.parametrize(
    ("run_id", "run_attempt", "job_id", "transport_comment_id"),
    [
        (37484224666, 1, 112340001372, None),
        (37484224666, 2, 112577054083, None),
        (37563005754, 2, 112607809410, 6029741785),
        (37693412638, 1, 113038961936, 6047718564),
    ],
)
@pytest.mark.parametrize("upload_step_present", [False, True])
def test_completed_legacy_application_job_preserves_historical_identity_without_replay(
    monkeypatch: pytest.MonkeyPatch,
    run_id: int,
    run_attempt: int,
    job_id: int,
    transport_comment_id: int | None,
    upload_step_present: bool,
) -> None:
    """Original and legacy continuation attempts cannot replay the same accepted intent."""
    request_id = 6019133874
    transport_id = request_id if transport_comment_id is None else transport_comment_id
    run_head = (
        "ac7aebd7c2ac81b3227986350544307cadb221cc"
        if transport_comment_id is None
        else "cd8d45f64e901cdb8e5e8b42358d6081a293d08f"
    )
    steps = [
        {"name": "Set up job", "conclusion": "success"},
        {
            "name": "Freshly authorize and apply repository-owned effects",
            "conclusion": "failure",
        },
    ]
    if upload_step_present:
        steps.append(
            {"name": "Upload exact application recovery evidence", "conclusion": "skipped"}
        )
    steps.append({"name": "Complete job", "conclusion": "success"})
    requested: list[str] = []

    def read(_repo: str, _token: str, path: str) -> object:
        requested.append(path)
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": run_id,
                        "display_title": f"Scheduled Agent Application {transport_id}",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": run_attempt,
                        "head_sha": run_head,
                    }
                ]
            }
        if path == f"actions/runs/{run_id}/attempts/{run_attempt}/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": job_id,
                        "name": "apply",
                        "run_attempt": run_attempt,
                        "status": "completed",
                        "conclusion": "failure",
                        "steps": steps,
                    }
                ],
            }
        raise AssertionError(f"unexpected read: {path}")

    monkeypatch.setattr(
        bridge, "read_application_recovery_artifact", lambda *_args, **_kwargs: None
    )
    completion = bridge._application_job(
        "royhsu-work/investment-strategy",
        "test-token",
        request_id,
        read=read,
        record=replace(
            _accepted_carrier_record(),
            request_comment_id=request_id,
            authorization_revision="ac7aebd7c2ac81b3227986350544307cadb221cc",
            result_kind="ready",
        ),
        accepted_decision_sha256="9c545558249285ec6d4fa632970dfa7157774d75bf2b6e46889e240a175cbd54",
        transport_comment_ids=(() if transport_comment_id is None else (transport_comment_id,)),
    )

    assert completion.state == "INVALID"
    assert completion.request_comment_id == request_id
    if upload_step_present:
        assert completion.reason == "application-completion-recovery-evidence-missing"
        assert completion.job_id is None
    else:
        assert completion.reason == "application-completion-legacy-recovery-upload-unavailable"
        assert completion.job_id == job_id
    assert requested == [
        "actions/workflows/scheduled-agent-application.yml/runs?event=issue_comment&per_page=100&page=1",
        f"actions/runs/{run_id}/attempts/{run_attempt}/jobs",
    ]
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "/rerun" not in workflow


def test_recovery_artifact_read_failure_is_not_legacy_missing_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed authoritative evidence read is not proof that the artifact never existed."""

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 37563005754,
                        "display_title": "Scheduled Agent Application 90",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                        "head_sha": REVISION,
                    }
                ]
            }
        if path == "actions/runs/37563005754/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 112607809410,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "failure",
                        "steps": [
                            {
                                "name": "Freshly authorize and apply repository-owned effects",
                                "conclusion": "failure",
                            },
                            {"name": "Complete job", "conclusion": "success"},
                        ],
                    }
                ],
            }
        raise AssertionError(f"unexpected read: {path}")

    def failed_evidence_read(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("incomplete GitHub artifact listing")

    monkeypatch.setattr(bridge, "read_application_recovery_artifact", failed_evidence_read)
    completion = bridge._application_job(
        "royhsu-work/investment-strategy",
        "test-token",
        90,
        read=read,
        record=_accepted_carrier_record(),
        accepted_decision_sha256="a" * 64,
    )

    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-recovery-evidence-unavailable"
    assert completion.job_id is None


def _failed_prewrite_merge_fixture(
    action: str = "merge-implementation-pr",
) -> tuple[
    bridge.ApplicationDecisionRecord,
    dict[str, object],
    dict[str, object],
    bytes,
    dict[str, object],
]:
    """Production-shaped ACCEPTED projection bound to its immutable request."""

    intent = {
        "issue_number": 322,
        "role": "executor",
        "action": action,
        "change": "restore-no-work-idle-discovery",
        "result_kind": "merged",
        "result_content": "exact reviewed PR merge, subject to application postconditions",
        "evidence_ref": "https://github.com/royhsu-work/investment-strategy/pull/418",
        "requested_effects": [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(
                    {
                        "issue_number": 322,
                        "operation": "pull-request-merge",
                        "number": 418,
                        "expected_head_sha": "3" * 40,
                        "merge_method": "squash",
                    }
                ),
            }
        ],
    }
    semantic_intent = dict(intent, _semantic_intent_version=2, requested_effects=[])
    accepted_raw = json.dumps(semantic_intent, sort_keys=True, separators=(",", ":"))
    original_request_body = render_application_request(
        bridge.ApplicationRequest(
            authorization_revision=REVISION,
            raw_worker_result=json.dumps(intent),
            dispatch_correlation=bridge.dispatch_correlation_for(
                "royhsu-work/investment-strategy",
                bridge.WorkerRequest(322, "executor", action),
                REVISION,
            ),
        )
    )
    ingress_comment = {
        "id": 90,
        "body": original_request_body,
        "user": {"login": "royhsu-work"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    record = replace(
        _accepted_carrier_record(),
        role="executor",
        action=action,
        result_kind="merged",
        raw_worker_result=accepted_raw,
        worker_result_sha256=hashlib.sha256(accepted_raw.encode("utf-8")).hexdigest(),
        request_body_sha256=hashlib.sha256(original_request_body.encode("utf-8")).hexdigest(),
        authorization_revision=REVISION,
    )
    run = {
        "id": 777,
        "run_attempt": 1,
        "display_title": "Scheduled Agent Application 90",
        "head_sha": REVISION,
        "status": "completed",
        "conclusion": "failure",
    }
    job = {
        "id": 888,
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
                "conclusion": "success",
            },
            {"name": "Persist exact external carrier plan", "conclusion": "skipped"},
            {"name": "Upload exact external carrier plan", "conclusion": "skipped"},
            {
                "name": "Persist the derived successor after exact validation",
                "conclusion": "skipped",
            },
            {"name": "Upload final exact application recovery evidence", "conclusion": "skipped"},
        ],
    }
    document = {
        "schema": "scheduled-agent-execution-exception/v1",
        "repository": "royhsu-work/investment-strategy",
        "issue_number": 322,
        "role": "executor",
        "action": action,
        "change": "restore-no-work-idle-discovery",
        "revision": REVISION,
        "request_comment_id": 90,
        "trigger_comment_id": 90,
        "run_id": 777,
        "run_attempt": 1,
        "attempted_operation": "application-effect-and-postcondition",
        "mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION",
        "exception_type": "HTTPError",
        "raw_error": "HTTP Error 504: Gateway Timeout",
        "raw_traceback": (
            "Traceback (most recent call last):\n"
            "  in _carrier_plan_for_github_mutation\n"
            "  in _source_pull_request\n"
            "  in _github_json\n"
        ),
    }
    return record, run, job, json.dumps(document).encode("utf-8"), ingress_comment


def _terminal_carrier_issue(action: str) -> dict[str, object]:
    return {
        "number": 322,
        "title": "Restore NO_WORK idle discovery",
        "state": "open",
        "created_at": "2026-09-22T15:39:54Z",
        "closed_at": None,
        "body": "Change: restore-no-work-idle-discovery",
        "labels": [{"name": f"action:{action}"}, {"name": "human:approved"}],
    }


@pytest.mark.parametrize(
    "alteration",
    [
        "none",
        "missing-exception-artifact",
        "digest",
        "expired",
        "duplicate-artifact",
        "incomplete-artifact-list",
        "missing-exception-upload",
        "duplicate-step",
        "later-successful-write-step",
        "carrier-artifact-present",
        "recovery-artifact-present",
        "missing-final-upload-step",
        "run-succeeded",
        "wrong-run-attempt",
        "more-than-one-effect",
        "missing-request",
        "untrusted-request",
        "changed-request-body",
        "wrong-dispatch-correlation",
        "missing-dispatch-correlation",
        "raw-original",
        "different-semantic-result",
        "wrong-accepted-authorization",
        "changed-action",
        "wrong-exception-action",
        "wrong-traceback",
        "wrong-status-code",
        "wrong-source-repo",
        "malformed-exception-json",
        "merged-pr",
        "closed-unmerged-pr",
        "missing-pr",
        "partial-formal-write",
        "successor-routing-write",
        "terminal-comment-read-failed",
        "terminal-comment-list-truncated",
        "terminal-issue-read-failed",
        "terminal-issue-unavailable",
    ],
)
@pytest.mark.parametrize("action", ["merge-implementation-pr", "merge-archive-pr"])
def test_terminal_merge_effect_reconciles_without_error_semantics(
    monkeypatch: pytest.MonkeyPatch, alteration: str, action: str
) -> None:
    record, run, job, raw_document, ingress_comment = _failed_prewrite_merge_fixture(action)
    artifacts = [
        {
            "id": 999,
            "name": "application-execution-exception.json",
            "expired": False,
            "digest": f"sha256:{hashlib.sha256(raw_document).hexdigest()}",
            "workflow_run": {"id": 777, "head_sha": REVISION},
        }
    ]
    if alteration == "digest":
        artifacts[0]["digest"] = "sha256:" + "0" * 64
    if alteration == "missing-exception-artifact":
        artifacts.clear()
    if alteration == "expired":
        artifacts[0]["expired"] = True
    if alteration == "duplicate-artifact":
        artifacts.append(dict(artifacts[0], id=1000))
    if alteration == "missing-exception-upload":
        cast(list[dict[str, str]], job["steps"])[2]["conclusion"] = "skipped"
    if alteration == "carrier-artifact-present":
        artifacts.append({"id": 1001, "name": "carrier-plan.json"})
    if alteration == "recovery-artifact-present":
        artifacts.append({"id": 1002, "name": "application-recovery-evidence"})
    if alteration == "missing-final-upload-step":
        cast(list[dict[str, str]], job["steps"]).pop()
    if alteration == "run-succeeded":
        run["conclusion"] = "success"
        job["conclusion"] = "success"
    if alteration == "duplicate-step":
        cast(list[dict[str, str]], job["steps"]).append(
            {"name": "Upload exact application recovery evidence", "conclusion": "skipped"}
        )
    if alteration == "later-successful-write-step":
        cast(list[dict[str, str]], job["steps"])[3]["conclusion"] = "success"
    if alteration == "wrong-run-attempt":
        run["run_attempt"] = 2
    if alteration == "more-than-one-effect":
        request = bridge.parse_application_request(cast(str, ingress_comment["body"]))
        assert request is not None
        intent = json.loads(request.raw_worker_result)
        intent["requested_effects"].append(intent["requested_effects"][0])
        ingress_comment["body"] = render_application_request(
            replace(request, raw_worker_result=json.dumps(intent))
        )
        record = replace(
            record,
            request_body_sha256=hashlib.sha256(
                cast(str, ingress_comment["body"]).encode("utf-8")
            ).hexdigest(),
        )
    if alteration == "untrusted-request":
        ingress_comment["performed_via_github_app"] = {"slug": "untrusted"}
    if alteration == "changed-request-body":
        ingress_comment["body"] = cast(str, ingress_comment["body"]) + "\n"
    if alteration == "raw-original":
        request = bridge.parse_application_request(cast(str, ingress_comment["body"]))
        assert request is not None
        intent = json.loads(request.raw_worker_result)
        intent.pop("_semantic_intent_version", None)
        raw_body = f"WORKER_RESULT\n{json.dumps(intent)}"
        application.canonicalize_raw_worker_result(
            body=raw_body,
            source=bridge.WorkerRequest(322, "executor", action),
            authorized_change=record.change,
            repository="royhsu-work/investment-strategy",
            current_revision=record.authorization_revision,
        )
        ingress_comment["body"] = raw_body
        record = replace(
            record,
            request_body_sha256=hashlib.sha256(raw_body.encode("utf-8")).hexdigest(),
        )
    if alteration in {"wrong-dispatch-correlation", "missing-dispatch-correlation"}:
        request = bridge.parse_application_request(cast(str, ingress_comment["body"]))
        assert request is not None
        correlation = "0" * 64 if alteration == "wrong-dispatch-correlation" else None
        ingress_comment["body"] = render_application_request(
            replace(request, dispatch_correlation=correlation)
        )
        record = replace(
            record,
            request_body_sha256=hashlib.sha256(
                cast(str, ingress_comment["body"]).encode("utf-8")
            ).hexdigest(),
        )
    if alteration == "different-semantic-result":
        request = bridge.parse_application_request(cast(str, ingress_comment["body"]))
        assert request is not None
        intent = json.loads(request.raw_worker_result)
        intent["result_content"] = "different semantic outcome"
        ingress_comment["body"] = render_application_request(
            replace(request, raw_worker_result=json.dumps(intent))
        )
        record = replace(
            record,
            request_body_sha256=hashlib.sha256(
                cast(str, ingress_comment["body"]).encode("utf-8")
            ).hexdigest(),
        )
    if alteration == "wrong-accepted-authorization":
        record = replace(record, authorization_revision="a" * 40)
    if alteration == "changed-action":
        record = replace(record, action="implement-change")
    if alteration in {
        "wrong-exception-action",
        "wrong-traceback",
        "wrong-status-code",
        "wrong-source-repo",
    }:
        document = json.loads(raw_document)
        if alteration == "wrong-exception-action":
            document["action"] = "review-implementation"
        if alteration == "wrong-traceback":
            document["raw_traceback"] = "in _github_json\nin _perform_merge_write"
        if alteration == "wrong-status-code":
            document["raw_error"] = "HTTP Error 422: Unprocessable Entity"
        if alteration == "wrong-source-repo":
            document["repository"] = "other/repo"
        raw_document = json.dumps(document).encode("utf-8")
        artifacts[0]["digest"] = f"sha256:{hashlib.sha256(raw_document).hexdigest()}"
    if alteration == "malformed-exception-json":
        raw_document = b"not JSON"

    reads: list[str] = []
    source_comments: tuple[Mapping[str, object], ...] = ()
    current_issue = _terminal_carrier_issue(action)
    if alteration == "partial-formal-write":
        source_comments = (
            {
                "id": 101,
                "body": (
                    "ACTION_RESULT\n"
                    "Application-Correlation: application:90:322:executor:"
                    f"{action}:merged:{REVISION}\n"
                ),
            },
        )
    if alteration == "successor-routing-write":
        current_issue["labels"] = [
            {"name": "action:resolve-question"},
            {"name": "human:approved"},
        ]

    def read(repository: str, token: str, path: str) -> object:
        assert repository == "royhsu-work/investment-strategy"
        assert bool(token)
        reads.append(path)
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == f"actions/runs/777/attempts/{run['run_attempt']}/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=1)]}
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            if alteration == "terminal-comment-read-failed":
                raise OSError("terminal source history unavailable")
            if alteration == "terminal-comment-list-truncated":
                return {"incomplete": True}
            return list(source_comments)
        if path == "issues/322":
            if alteration == "terminal-issue-read-failed":
                raise OSError("terminal routing unavailable")
            if alteration == "terminal-issue-unavailable":
                return None
            return current_issue
        if path == "actions/runs/777/artifacts?per_page=100":
            return {
                "total_count": len(artifacts) + (alteration == "incomplete-artifact-list"),
                "artifacts": artifacts,
            }
        if path == "issues/comments/90":
            return None if alteration == "missing-request" else ingress_comment
        if path == "pulls/418":
            if alteration == "missing-pr":
                return None
            return {
                "number": 418,
                "state": (
                    "closed" if alteration in {"merged-pr", "closed-unmerged-pr"} else "open"
                ),
                "merged": alteration == "merged-pr",
                "head": {"repo": {"full_name": repository}, "sha": "4" * 40},
                "base": {"repo": {"full_name": repository}, "ref": "main"},
            }
        raise AssertionError(f"unexpected read: {path}")

    # Diagnostic bytes are not a source of effect truth. A failed attempt to
    # read this optional artifact must never change the outcome.
    monkeypatch.setattr(
        bridge,
        "read_github_artifact_bytes",
        lambda *_args: (_ for _ in ()).throw(AssertionError("diagnostic read attempted")),
    )
    monkeypatch.setattr(
        bridge,
        "read_application_recovery_artifact",
        lambda *_args, **_kwargs: None,
    )
    completion = bridge._application_job(
        "royhsu-work/investment-strategy",
        "test-token",
        90,
        read=read,
        record=record,
        accepted_decision_sha256="a" * 64,
    )

    if alteration in {
        "none",
        "missing-exception-artifact",
        "digest",
        "expired",
        "duplicate-artifact",
        "missing-exception-upload",
        "wrong-exception-action",
        "wrong-traceback",
        "wrong-status-code",
        "wrong-source-repo",
        "malformed-exception-json",
    }:
        assert completion == bridge.ApplicationCompletion(
            "ABORTED", "application-completion-terminal-effect-not-applied", 90
        )
        # Current PR HEAD deliberately differs from the historical accepted
        # head: the next dispatch must freshly qualify it rather than replay.
        assert "pulls/418" in reads
    else:
        assert completion.state == "INVALID"
        assert completion.reason != "application-completion-terminal-effect-not-applied"


@pytest.mark.parametrize(
    ("operation", "postcondition_absent", "expected_state"),
    [
        ("pull-request-create", True, "ABORTED"),
        ("pull-request-create", False, "INVALID"),
        ("pull-request-update", True, "INVALID"),
        ("pull-request-update", False, "INVALID"),
        ("pull-request-ready", True, "INVALID"),
        ("pull-request-ready", False, "INVALID"),
        ("issue-update", True, "INVALID"),
    ],
)
def test_terminal_carrier_effect_reconciles_by_operation_postcondition(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    postcondition_absent: bool,
    expected_state: str,
) -> None:
    record, run, job, _raw_document, ingress_comment = _failed_prewrite_merge_fixture()
    request = bridge.parse_application_request(cast(str, ingress_comment["body"]))
    assert request is not None
    intent = json.loads(request.raw_worker_result)
    intent["action"] = "implement-change"
    intent["result_kind"] = "ready"
    payload = {
        "issue_number": 322,
        "operation": operation,
        "number": 418,
        "expected_head_sha": "3" * 40,
    }
    if operation == "pull-request-create":
        payload = {
            "issue_number": 322,
            "operation": operation,
            "title": "implementation",
            "head": "agent/restore-no-work-idle-discovery",
            "base": "main",
        }
    elif operation == "pull-request-update":
        payload["fields"] = {"title": "reviewed implementation"}
    elif operation == "issue-update":
        payload = {"issue_number": 322, "operation": operation, "fields": {"title": "new"}}
    intent["requested_effects"][0]["payload_json"] = json.dumps(payload)
    ingress_comment["body"] = render_application_request(
        replace(
            request,
            raw_worker_result=json.dumps(intent),
            dispatch_correlation=bridge.dispatch_correlation_for(
                "royhsu-work/investment-strategy",
                bridge.WorkerRequest(322, "executor", "implement-change"),
                REVISION,
            ),
        )
    )
    semantic = dict(intent, requested_effects=[], _semantic_intent_version=2)
    accepted_raw = json.dumps(semantic)
    record = replace(
        record,
        action="implement-change",
        result_kind="ready",
        raw_worker_result=accepted_raw,
        worker_result_sha256=hashlib.sha256(accepted_raw.encode()).hexdigest(),
        request_body_sha256=hashlib.sha256(cast(str, ingress_comment["body"]).encode()).hexdigest(),
    )

    def read(repository: str, _token: str, path: str) -> object:
        assert repository == "royhsu-work/investment-strategy"
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=1)]}
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            return []
        if path == "issues/322":
            return _terminal_carrier_issue("implement-change")
        if path == "issues/comments/90":
            return ingress_comment
        if path == "actions/runs/777/artifacts?per_page=100":
            return {"total_count": 0, "artifacts": []}
        if path.startswith("pulls?state=all&head="):
            return [] if postcondition_absent else [{"number": 418}]
        if path == "pulls/418":
            return {
                "number": 418,
                "state": "open",
                "merged": False,
                "draft": postcondition_absent,
                "title": "old title" if postcondition_absent else "reviewed implementation",
                "head": {"repo": {"full_name": repository}, "sha": "4" * 40},
                "base": {"repo": {"full_name": repository}, "ref": "main"},
            }
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: None)
    completion = bridge._application_job(
        "royhsu-work/investment-strategy",
        "test-token",
        90,
        read=read,
        record=record,
        accepted_decision_sha256="a" * 64,
    )
    assert completion.state == expected_state
    if expected_state == "ABORTED":
        assert completion.reason == "application-completion-terminal-effect-not-applied"


def test_merge_prewrite_reconciliation_refuses_unavailable_github_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, run, job, _raw_document, ingress_comment = _failed_prewrite_merge_fixture()

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=1)]}
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            return []
        if path == "issues/322":
            return _terminal_carrier_issue("merge-implementation-pr")
        if path == "issues/comments/90":
            return ingress_comment
        if path == "actions/runs/777/artifacts?per_page=100":
            raise RuntimeError("GitHub read unavailable")
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: None)
    completion = bridge._application_job(
        "royhsu-work/investment-strategy",
        "test-token",
        90,
        read=read,
        record=record,
        accepted_decision_sha256="a" * 64,
    )
    assert completion.state == "INVALID"
    assert completion.reason == "application-completion-effect-evidence-unavailable"


@pytest.mark.parametrize(
    ("partial_formal", "successor_routing", "retired"),
    [
        (False, False, {90}),
        (True, False, set()),
        (False, True, set()),
        (True, True, set()),
    ],
)
def test_new_ingress_cannot_retire_an_accepted_partial_write(
    monkeypatch: pytest.MonkeyPatch,
    partial_formal: bool,
    successor_routing: bool,
    retired: set[int],
) -> None:
    """Exercise predecessor retirement through the actual terminal job owner."""

    old, run, job, _diagnostic, ingress = _failed_prewrite_merge_fixture()
    issue = _terminal_carrier_issue("merge-implementation-pr")
    if successor_routing:
        issue["labels"] = [
            {"name": "action:resolve-question"},
            {"name": "human:approved"},
        ]
    terminal_comments: tuple[Mapping[str, object], ...] = (
        (
            {
                "id": 115,
                "body": (
                    "ACTION_RESULT\n"
                    "Application-Correlation: application:90:322:executor:"
                    "merge-implementation-pr:merged:shadow\n"
                ),
            },
        )
        if partial_formal
        else ()
    )

    reads: list[str] = []

    def read(repository: str, _token: str, path: str) -> object:
        assert repository == "royhsu-work/investment-strategy"
        reads.append(path)
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=1)]}
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            assert "actions/runs/777/attempts/1/jobs" in reads
            return list(terminal_comments)
        if path == "issues/322":
            assert "actions/runs/777/attempts/1/jobs" in reads
            return issue
        if path == "issues/comments/90":
            return ingress
        if path == "actions/runs/777/artifacts?per_page=100":
            return {"total_count": 0, "artifacts": []}
        if path == "pulls/418":
            return {
                "number": 418,
                "state": "open",
                "merged": False,
                "head": {"repo": {"full_name": repository}, "sha": "4" * 40},
                "base": {"repo": {"full_name": repository}, "ref": "main"},
            }
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "_accepted_decision_sha256", lambda *_args: "a" * 64)
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: None)
    assert (
        bridge._proven_aborted_predecessors(
            "royhsu-work/investment-strategy",
            "test-token",
            records=[old],
            ingress_times={91: "2026-11-06T03:00:01Z"},
            decision_times={90: "2026-11-06T03:00:00Z"},
            # The caller's earlier snapshot can predate a formal result;
            # the terminal writer's completed state must be followed by a
            # new complete source-Issue observation.
            issue_comments=(),
            read=read,
        )
        == retired
    )


@pytest.mark.parametrize(
    ("retargeted", "late_formal", "expected_retired"),
    [
        (False, False, {90}),
        (True, False, set()),
        (False, True, set()),
        (True, True, set()),
    ],
)
def test_create_retarget_and_post_terminal_formal_race_do_not_retire_accepted(
    monkeypatch: pytest.MonkeyPatch,
    retargeted: bool,
    late_formal: bool,
    expected_retired: set[int],
) -> None:
    """A pre-terminal comment snapshot and mutable PR base cannot prove no write."""

    record, run, job, _diagnostic, ingress = _failed_prewrite_merge_fixture()
    request = bridge.parse_application_request(cast(str, ingress["body"]))
    assert request is not None
    intent = json.loads(request.raw_worker_result)
    intent["action"] = "implement-change"
    intent["result_kind"] = "ready"
    intent["requested_effects"][0]["payload_json"] = json.dumps(
        {
            "issue_number": 322,
            "operation": "pull-request-create",
            "title": "implementation",
            "head": "agent/restore-no-work-idle-discovery",
            "base": "main",
        }
    )
    ingress["body"] = render_application_request(
        replace(
            request,
            raw_worker_result=json.dumps(intent),
            dispatch_correlation=bridge.dispatch_correlation_for(
                "royhsu-work/investment-strategy",
                bridge.WorkerRequest(322, "executor", "implement-change"),
                REVISION,
            ),
        )
    )
    semantic = dict(intent, requested_effects=[], _semantic_intent_version=2)
    accepted_raw = json.dumps(semantic)
    record = replace(
        record,
        action="implement-change",
        result_kind="ready",
        raw_worker_result=accepted_raw,
        worker_result_sha256=hashlib.sha256(accepted_raw.encode()).hexdigest(),
        request_body_sha256=hashlib.sha256(cast(str, ingress["body"]).encode()).hexdigest(),
    )

    # The source comments seen by the outer completion classifier were empty
    # *before* the terminal job was observed. A formal comment can appear
    # between these reads; only the post-terminal source read can exclude it.
    terminal_comments = (
        [
            {
                "id": 115,
                "body": (
                    "ACTION_RESULT\n"
                    "Application-Correlation: application:90:322:"
                    "restore-no-work-idle-discovery:executor:implement-change:ready:shadow\n"
                ),
            }
        ]
        if late_formal
        else []
    )
    reads: list[str] = []

    def read(repository: str, _token: str, path: str) -> object:
        assert repository == "royhsu-work/investment-strategy"
        reads.append(path)
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": [run]}
        if path == "actions/runs/777/attempts/1/jobs":
            return {"total_count": 1, "jobs": [dict(job, run_attempt=1)]}
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            assert "actions/runs/777/attempts/1/jobs" in reads
            return terminal_comments
        if path == "issues/322":
            assert "actions/runs/777/attempts/1/jobs" in reads
            return _terminal_carrier_issue("implement-change")
        if path == "issues/comments/90":
            return ingress
        if path == "actions/runs/777/artifacts?per_page=100":
            return {"total_count": 0, "artifacts": []}
        if path.startswith("pulls?state=all&head="):
            assert "&base=" not in path
            assert "actions/runs/777/attempts/1/jobs" in reads
            return (
                [
                    {
                        "number": 418,
                        "state": "open",
                        "head": {
                            "ref": "agent/restore-no-work-idle-discovery",
                            "repo": {"full_name": repository},
                            "sha": "3" * 40,
                        },
                        # Same PR was successfully created but later retargeted.
                        "base": {"ref": "maintenance"},
                    }
                ]
                if retargeted
                else []
            )
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "_accepted_decision_sha256", lambda *_a: "a" * 64)
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_k: None)
    assert (
        bridge._proven_aborted_predecessors(
            "royhsu-work/investment-strategy",
            "test-token",
            records=[record],
            ingress_times={91: "2026-11-06T03:00:01Z"},
            decision_times={90: "2026-11-06T03:00:00Z"},
            issue_comments=(),  # stale pre-terminal snapshot
            read=read,
        )
        == expected_retired
    )
    assert "issues/322/comments?sort=created&direction=asc&per_page=100&page=1" in reads


@pytest.mark.parametrize(
    ("new_ingress_time", "new_decision_time", "completion_state", "expected_retired"),
    [
        ("2026-11-06T03:00:01Z", "2026-11-06T03:00:02Z", "ABORTED", {90}),
        ("2026-11-06T03:00:01Z", "2026-11-06T03:00:02Z", "INVALID", set()),
        # A later decision does NOT turn an earlier ingress into a new request.
        ("2026-11-06T02:59:59Z", "2026-11-06T03:00:01Z", "ABORTED", set()),
        ("2026-11-06T03:00:00Z", "2026-11-06T03:00:01Z", "ABORTED", set()),
        (None, "2026-11-06T03:00:01Z", "ABORTED", set()),
        ("2026-11-06T03:00:01Z", None, "ABORTED", set()),
    ],
)
def test_fresh_no_write_abort_retires_only_an_earlier_accepted_occurrence(
    monkeypatch: pytest.MonkeyPatch,
    new_ingress_time: str | None,
    new_decision_time: str | None,
    completion_state: str,
    expected_retired: set[int],
) -> None:
    old, _, _, _, _ = _failed_prewrite_merge_fixture()
    new = replace(old, request_comment_id=91)
    observed_requests: list[int] = []

    def application_job(
        _repository: str, _token: str, request_id: int, **_kwargs: object
    ) -> bridge.ApplicationCompletion:
        observed_requests.append(request_id)
        return bridge.ApplicationCompletion(
            "ABORTED" if completion_state == "ABORTED" else "INVALID",
            "test-only",
            request_id,
        )

    monkeypatch.setattr(bridge, "_application_job", application_job)
    monkeypatch.setattr(bridge, "_accepted_decision_sha256", lambda *_args: "a" * 64)
    retired = bridge._proven_aborted_predecessors(
        "royhsu-work/investment-strategy",
        "test-token",
        records=[old, new],
        ingress_times={91: new_ingress_time},
        decision_times={90: "2026-11-06T03:00:00Z", 91: new_decision_time},
        issue_comments=(),
        read=lambda *_args: pytest.fail("mock application job should own the reads"),
    )
    assert retired == expected_retired
    expected_observed = (
        [90] if new_ingress_time == "2026-11-06T03:00:01Z" and new_decision_time is not None else []
    )
    assert observed_requests == expected_observed


@pytest.mark.parametrize("terminal", ["cancelled", "timed_out", "skipped"])
def test_pending_capacity_cancel_before_accept_recovers_on_fresh_dispatch(
    terminal: str,
) -> None:
    """A cancelled pending apply job is not ACCEPT; later selection stays executable."""
    request_comment_id = 56789

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 90001,
                        "display_title": f"Scheduled Agent Application {request_comment_id}",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": terminal,
                    }
                ]
            }
        if path == "actions/runs/90001/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 90002,
                        "name": "apply",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": terminal,
                    }
                ],
            }
        raise AssertionError(path)

    incomplete = bridge._preaccept_application_state(
        "royhsu-work/investment-strategy",
        "token",
        request_comment_id,
        read=read,
    )
    assert incomplete is not None
    assert incomplete.state == "REJECTED"
    assert incomplete.reason == "application-completion-preaccept-terminal-no-accept"

    from investment_strategy.scheduled_agent_runtime import (
        GitHubIssueObservation,
        acquire_dispatch_preflight,
    )
    from investment_strategy.workflow_dispatch import classify_dispatch

    preflight = acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=322,
                change="restore-no-work-idle-discovery",
                routing=("executor", "implement-change"),
                state="open",
                created_order=1,
                authoritative=True,
            ),
        ),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
        human_authorized=True,
    )
    decision = classify_dispatch(preflight)
    assert decision.disposition == "AUTHORIZE"
    assert decision.selected_issue_id == 322
    assert decision.selected_routing == ("executor", "implement-change")
    fresh = bridge.plan_dispatch_decision(
        event=_event(),
        default_branch_revision=REVISION,
        decision=decision,
    )
    assert fresh.should_emit and fresh.result_body is not None
    rendered = json.loads(fresh.result_body)
    assert rendered["disposition"] == "AUTHORIZE"
    assert rendered["action"] == "implement-change"
    assert rendered["request_comment_id"] == 987


def test_capacity_run_unobservable_fails_closed_not_false_no_accept() -> None:
    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {"workflow_runs": []}
        raise AssertionError(path)

    result = bridge._preaccept_application_state(
        "royhsu-work/investment-strategy", "token", 56789, read=read
    )
    assert result is not None
    assert result.state == "INVALID"
    assert result.reason == "application-completion-run-not-yet-observable"


@pytest.mark.parametrize("conclusion", ("cancelled", "timed_out", "skipped"))
def test_preactcept_cancel_before_apply_job_is_terminal_no_accept(
    conclusion: str,
) -> None:
    """A uniquely canceled first run with conclusively zero jobs did not apply."""
    request_id = 67891

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 90021,
                        "display_title": f"Scheduled Agent Application {request_id}",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": conclusion,
                    }
                ]
            }
        if path == "actions/runs/90021/attempts/1/jobs":
            return {"total_count": 0, "jobs": []}
        raise AssertionError(path)

    result = bridge._preaccept_application_state(
        "royhsu-work/investment-strategy",
        "token",
        request_id,
        read=read,
    )
    assert result is not None
    assert result.state == "REJECTED"
    assert result.reason == "application-completion-preaccept-terminal-no-accept"


@pytest.mark.parametrize(
    ("run_attempt", "conclusion", "total_count"),
    [
        (1, "failure", 0),
        (2, "cancelled", 0),
        (1, "cancelled", None),
        (1, "cancelled", 1),
        (True, "cancelled", 0),
        (1.0, "cancelled", 0),
    ],
)
def test_unqualified_no_apply_job_never_proves_terminal_no_accept(
    run_attempt: int | float | bool,
    conclusion: str,
    total_count: int | None,
) -> None:
    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 90021,
                        "display_title": "Scheduled Agent Application 67891",
                        "run_attempt": run_attempt,
                        "status": "completed",
                        "conclusion": conclusion,
                    }
                ]
            }
        if path in {
            "actions/runs/90021/attempts/1/jobs",
            "actions/runs/90021/attempts/1/jobs?per_page=100&page=1",
            "actions/runs/90021/attempts/2/jobs",
            "actions/runs/90021/attempts/2/jobs?per_page=100&page=1",
        }:
            return {"total_count": total_count, "jobs": []}
        raise AssertionError(path)

    result = bridge._preaccept_application_state(
        "royhsu-work/investment-strategy", "token", 67891, read=read
    )
    assert result is not None
    assert result.state == "INVALID"


@pytest.mark.parametrize(
    ("job_ids", "expected_state"),
    [
        ((2101, 2101), "INVALID"),
        ((2101, None), "INVALID"),
        ((2101, 2102), "REJECTED"),
    ],
)
def test_no_apply_job_inventory_requires_unique_positive_ids(
    job_ids: tuple[int | None, int | None],
    expected_state: str,
) -> None:
    """A complete no-apply inventory must identify every job uniquely."""
    request_id = 67891

    def read(_repository: str, _token: str, path: str) -> object:
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 90021,
                        "display_title": f"Scheduled Agent Application {request_id}",
                        "run_attempt": 1,
                        "status": "completed",
                        "conclusion": "cancelled",
                    }
                ]
            }
        if path == "actions/runs/90021/attempts/1/jobs":
            return {
                "total_count": 2,
                "jobs": [
                    {"id": job_ids[0], "name": "prepare", "run_attempt": 1},
                    {"id": job_ids[1], "name": "idle-admission", "run_attempt": 1},
                ],
            }
        raise AssertionError(path)

    result = bridge._preaccept_application_state(
        "royhsu-work/investment-strategy", "token", request_id, read=read
    )
    assert result is not None
    assert result.state == expected_state


_RECOVERY_R = "54af6323d224c96e42792b6fe83fd31158b88e8c"
_RECOVERY_BASE = "5d5edd88357824722887ce9eba8da96b08f2aeb3"
_RECOVERY_REVIEW_ID = "PRR_kwDOT0Uyc88AAAABTsE88Q"
_RECOVERY_OLD_R = "553eccce7169785c6836abc1a03dee8fdf1b33ba"


def _recovery_review_sources() -> dict[str, object]:
    reviewed_at = "2026-10-22T14:58:07Z"
    human_at = "2026-10-22T15:13:01Z"
    receipt = (
        "RECOVERY_OPENSPEC_REVIEW\n"
        "Repository: royhsu-work/investment-strategy\n"
        "Issue: 322\n"
        "Change: restore-no-work-idle-discovery\n"
        "PR: 340\n"
        f"Revision: {_RECOVERY_R}\n"
        f"Baseline: {_RECOVERY_BASE}\n"
        "Human-Decision-Comment: 6313995887\n"
        "Validator-Run: 39795457767\n"
        "Disposition: PASS\n\nIndependent semantic re-review."
    )
    decision_ref = f"issue:322:recovery-openspec-review:{_RECOVERY_R}:{_RECOVERY_REVIEW_ID}"
    return {
        "reviews": [
            {
                "id": 5616254193,
                "node_id": _RECOVERY_REVIEW_ID,
                "user": {"login": "royhsu-work"},
                "commit_id": _RECOVERY_R,
                "submitted_at": reviewed_at,
                "state": "COMMENTED",
                "body": receipt,
            }
        ],
        "commit": {"author": {"login": "royhsu-work"}},
        "original_human_comment": {
            "id": 6313995887,
            "user": {"login": "royhsu-work"},
            "body": "Marker: HUMAN_APPROVED_FORWARD_RECOVERY_CONVERGENCE_20261021",
            "created_at": "2026-10-21T10:42:08Z",
            "updated_at": "2026-10-21T10:42:08Z",
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        },
        "issue_comments": [
            {
                "id": 6344199684,
                "user": {"login": "royhsu-work"},
                "body": f"Human-Decision-For: {decision_ref}\n"
                "Recovery-Review-Independence: separately-reviewed\n",
                "created_at": human_at,
                "updated_at": human_at,
                "performed_via_github_app": None,
            }
        ],
        "events": [
            {
                "id": 33964035959,
                "event": "labeled",
                "actor": {"login": "royhsu-work"},
                "label": {"name": "human:approved"},
                "created_at": "2026-10-22T15:13:33Z",
                "performed_via_github_app": None,
            }
        ],
        "validator": {"id": 39795457767, "conclusion": "success"},
        "validator_job": {"id": 119881578427, "name": "validate", "conclusion": "success"},
        "validator_log": (
            "validation_target_repository=royhsu-work/investment-strategy\n"
            f"validation_target_sha={_RECOVERY_R}\n"
            f"validator_checkout_head={_RECOVERY_R}\n"
            "Run openspec validate --all --strict --json --no-interactive\n"
            '"totals": { "items": 8, "passed": 8, "failed": 0 }'
        ),
        "comparison": {"status": "identical"},
        "baseline_comparison": {"status": "ahead", "base_commit": {"sha": _RECOVERY_BASE}},
        "reviewed_blobs": {"openspec/changes/restore-no-work-idle-discovery/design.md": "a" * 40},
        "current_blobs": {"openspec/changes/restore-no-work-idle-discovery/design.md": "a" * 40},
        "threads": [],
    }


def _recovery_prior_findings() -> dict[str, object]:
    """The actual historical old-revision FINDINGS preceding the reviewed PASS."""
    current = cast(list[dict[str, object]], _recovery_review_sources()["reviews"])[0]
    return {
        **current,
        "id": 5613393788,
        "node_id": "PRR_kwDOT0Uyc88AAAABTpWXfA",
        "commit_id": _RECOVERY_OLD_R,
        "submitted_at": "2026-10-22T12:10:00Z",
        "body": cast(str, current["body"])
        .replace(_RECOVERY_R, _RECOVERY_OLD_R)
        .replace("Disposition: PASS", "Disposition: FINDINGS"),
    }


def test_322_recovery_review_latest_revision_pass_supersedes_historical_findings_red() -> None:
    evidence = _recovery_review_sources()
    cast(list[dict[str, object]], evidence["reviews"]).insert(0, _recovery_prior_findings())
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        **evidence,
    )
    assert result.disposition == "COMPLETE", result.reason
    assert result.revision == _RECOVERY_R


@pytest.mark.parametrize("case", ["same-revision-conflict", "later-findings"])
def test_322_review_keeps_applicable_duplicate_and_latest_findings_blocked(case: str) -> None:
    evidence = _recovery_review_sources()
    earlier = _recovery_prior_findings()
    if case == "same-revision-conflict":
        earlier["commit_id"] = _RECOVERY_R
        earlier["body"] = cast(str, earlier["body"]).replace(_RECOVERY_OLD_R, _RECOVERY_R)
    else:
        earlier["submitted_at"] = "2026-10-22T16:00:00Z"
    cast(list[dict[str, object]], evidence["reviews"]).insert(0, earlier)
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        **evidence,
    )
    assert result.disposition == "CONFLICT"


def test_322_recovery_review_human_attestation_adoption_red() -> None:
    evidence = _recovery_review_sources()
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        **evidence,
    )
    assert result.disposition == "COMPLETE"
    assert result.review_id == _RECOVERY_REVIEW_ID


def test_322_recovery_original_human_reference_can_be_connector_recorded() -> None:
    """The original decision reference is not the reserved Human attestation."""

    evidence = _recovery_review_sources()
    cast(dict[str, object], evidence["original_human_comment"])["performed_via_github_app"] = {
        "slug": "chatgpt-codex-connector"
    }
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        **evidence,
    )
    assert result.disposition == "COMPLETE", result.reason


def test_322_review_adopts_disjoint_code_only_descendant_without_sha_lock() -> None:
    sources = _recovery_review_sources()
    head = "b" * 40
    sources["comparison"] = {"status": "ahead", "base_commit": {"sha": _RECOVERY_R}}
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=head,
        approval_label_present=True,
        **sources,
    )
    assert result.disposition == "COMPLETE"
    assert result.revision == _RECOVERY_R


def test_322_distinct_authenticated_review_actor_needs_no_same_login_attestation() -> None:
    sources = _recovery_review_sources()
    cast(list[dict[str, object]], sources["reviews"])[0]["user"] = {
        "login": "separate-independent-reviewer"
    }
    sources["issue_comments"] = []
    sources["events"] = []
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=False,
        **sources,
    )
    assert result.disposition == "COMPLETE"


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("missing-attestation", "UNKNOWN"),
        ("edited-attestation", "UNKNOWN"),
        ("connector-attestation", "UNKNOWN"),
        ("competing-attestation", "CONFLICT"),
        ("missing-approval", "UNKNOWN"),
        ("wrong-checkout", "CONFLICT"),
        ("changed-normative-blob", "CONFLICT"),
        ("findings", "CONFLICT"),
        ("unresolved-thread", "CONFLICT"),
        ("missing-original-human", "UNKNOWN"),
        ("wrong-baseline", "CONFLICT"),
    ],
)
def test_322_recovery_review_rejects_unqualified_sources_red(mutation: str, expected: str) -> None:
    evidence = _recovery_review_sources()
    comments = cast(list[dict[str, object]], evidence["issue_comments"])
    if mutation == "missing-attestation":
        comments.clear()
    elif mutation == "edited-attestation":
        comments[0]["updated_at"] = "2026-10-22T15:14:00Z"
    elif mutation == "connector-attestation":
        comments[0]["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    elif mutation == "competing-attestation":
        comments.append({**comments[0], "id": 6344199685})
    elif mutation == "missing-approval":
        evidence["events"] = []
    elif mutation == "wrong-checkout":
        evidence["validator_log"] = cast(str, evidence["validator_log"]).replace(
            f"validator_checkout_head={_RECOVERY_R}", "validator_checkout_head=" + "b" * 40
        )
    elif mutation == "changed-normative-blob":
        evidence["current_blobs"] = {
            "openspec/changes/restore-no-work-idle-discovery/design.md": "b" * 40
        }
    elif mutation == "findings":
        cast(list[dict[str, object]], evidence["reviews"])[0]["body"] = cast(
            str, cast(list[dict[str, object]], evidence["reviews"])[0]["body"]
        ).replace("Disposition: PASS", "Disposition: FINDINGS")
    elif mutation == "unresolved-thread":
        evidence["threads"] = [
            {
                "is_resolved": False,
                "is_outdated": False,
                "comments": [{"body": "RECOVERY_OPENSPEC_FINDING material"}],
            }
        ]
    elif mutation == "missing-original-human":
        evidence["original_human_comment"] = None
    elif mutation == "wrong-baseline":
        evidence["baseline_comparison"] = {"status": "diverged"}
    result = bridge.qualify_recovery_openspec_review(
        repository="royhsu-work/investment-strategy",
        issue_number=322,
        change="restore-no-work-idle-discovery",
        pr_number=340,
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        **evidence,
    )
    assert result.disposition == expected, result.reason


def test_322_review_source_reader_adopts_exact_r_without_formal_result() -> None:
    """Exercise the actual reader/consumer path, including trees and executed log."""
    sources = _recovery_review_sources()
    cast(list[dict[str, object]], sources["reviews"]).insert(0, _recovery_prior_findings())
    paths: list[str] = []

    def read(_repository: str, _token: str, path: str) -> object:
        paths.append(path)
        if path == "pulls/340/reviews?per_page=100&page=1":
            return sources["reviews"]
        if path == f"commits/{_RECOVERY_R}":
            return sources["commit"]
        if path == "issues/comments/6313995887":
            return sources["original_human_comment"]
        if path == "issues/322/timeline?per_page=100&page=1":
            return sources["events"]
        if path == "actions/runs/39795457767":
            return sources["validator"]
        if path == "actions/runs/39795457767/jobs?per_page=100":
            return {"total_count": 1, "jobs": [sources["validator_job"]]}
        if path == f"compare/{_RECOVERY_BASE}...{_RECOVERY_R}":
            return sources["baseline_comparison"]
        if path == f"git/commits/{_RECOVERY_R}":
            return {"tree": {"sha": "c" * 40}}
        if path == f"git/trees/{'c' * 40}?recursive=1":
            return {
                "truncated": False,
                "tree": [
                    {
                        "type": "blob",
                        "path": "openspec/changes/restore-no-work-idle-discovery/design.md",
                        "sha": "a" * 40,
                    }
                ],
            }
        raise AssertionError(f"unexpected source: {path}")

    result = bridge.read_recovery_openspec_review(
        "royhsu-work/investment-strategy",
        "token",
        head_sha=_RECOVERY_R,
        approval_label_present=True,
        issue_comments=tuple(cast(list[dict[str, object]], sources["issue_comments"])),
        read=read,
        log_read=lambda *_: cast(str, sources["validator_log"]),
        thread_read=lambda *_: [],
    )
    assert result.disposition == "COMPLETE"
    assert result.review_id == _RECOVERY_REVIEW_ID
    assert "issues/322/timeline?per_page=100&page=1" in paths
    assert f"git/trees/{'c' * 40}?recursive=1" in paths


@pytest.mark.parametrize(
    ("unfinished", "expected"),
    [(True, "INCOMPLETE"), (False, "COMPLETE")],
)
@pytest.mark.parametrize("duplicate_checks", [False, True])
@pytest.mark.parametrize("duplicate_formal", [False, True])
@pytest.mark.parametrize("target_state", ["ok", "unreadable", "conflict", "missing-effect"])
@pytest.mark.parametrize("carrier_merged", [False, True])
def test_original_ready_preformal_entry_has_no_result_cycle(
    unfinished: bool,
    expected: str,
    duplicate_checks: bool,
    duplicate_formal: bool,
    target_state: str,
    carrier_merged: bool,
) -> None:
    """Real accepted-result parser, live consumer and absent ACTION_RESULT shape."""
    request = _effect_request_comment(
        comment_id=6019133874,
        created_at="2026-10-07T02:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="ready",
        issue_number=322,
        change="restore-no-work-idle-discovery",
    )
    decision = _application_decision_comment(request, comment_id=6019173711)
    record = bridge.parse_application_decision(decision["body"])
    assert record is not None
    tasks = (
        "## 0G. Forward Recovery\n"
        f"- [{' ' if unfinished else 'x'}] 0.42 **RED:** regression\n"
        "- [x] 0.43 **GREEN:** implementation\n"
        "- [x] 0.44 **REFACTOR/VERIFY:** gates\n"
    )
    issue = {
        "number": 322,
        "title": "Explore restoring NO_WORK idle discovery after Action-only dispatch",
        "state": "open",
        "created_at": "2026-09-22T15:39:54Z",
        "closed_at": None,
        "body": "Change: restore-no-work-idle-discovery",
        "labels": [
            {"name": "action:implement-change"},
            {"name": "human:approved"},
        ],
    }
    head = "d" * 40
    merge_sha = "7" * 40
    task_sha = "f" * 40
    correction_files = {
        "openspec/changes/restore-no-work-idle-discovery/tasks.md": task_sha,
        "src/investment_strategy/issue_comment_bridge.py": "a" * 40,
        "src/investment_strategy/scheduled_agent_effects.py": "b" * 40,
        "tests/test_issue_comment_bridge.py": "c" * 40,
        "tests/test_scheduled_agent_effects.py": "e" * 40,
    }
    comments = [decision]
    if duplicate_formal:
        raw = bridge._application_owned_worker_result(
            record.raw_worker_result,
            source=bridge.WorkerRequest(322, "executor", "implement-change"),
            change="restore-no-work-idle-discovery",
            current_revision=_RECOVERY_BASE,
            result_revision=head,
            request_comment_id=6019133874,
        )
        worker = bridge.parse_worker_result(
            raw, bridge.WorkerRequest(322, "executor", "implement-change")
        )
        result_body = json.loads(worker.requested_effects[-1].payload_json)["body"]
        comments.extend(
            [
                {
                    "id": 6300000000 + index,
                    "body": result_body,
                    "created_at": f"2026-10-22T16:00:0{index}Z",
                    "user": {"login": "github-actions[bot]"},
                    "performed_via_github_app": {"slug": "github-actions"},
                }
                for index in (1, 2)
            ]
        )

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "pulls/340":
            return {
                "number": 340,
                "state": "closed" if carrier_merged else "open",
                "merged": carrier_merged,
                "merged_at": "2026-10-23T15:54:38Z" if carrier_merged else None,
                "merge_commit_sha": merge_sha if carrier_merged else None,
                "draft": False,
                "head": {
                    "sha": head,
                    "ref": "agent/report-materialization-postcondition-failure",
                    "repo": {"full_name": "royhsu-work/investment-strategy"},
                },
                "base": {
                    "ref": "main",
                    "sha": "1" * 40 if carrier_merged else _RECOVERY_BASE,
                    "repo": {"full_name": "royhsu-work/investment-strategy"},
                },
            }
        if path == "git/ref/heads/agent/report-materialization-postcondition-failure":
            if carrier_merged:
                raise AssertionError("merged recovery must not require deleted source ref")
            if target_state == "unreadable":
                return None
            return {
                "object": {"sha": head if target_state in {"ok", "missing-effect"} else "b" * 40}
            }
        if path == (
            "contents/openspec/changes/restore-no-work-idle-discovery/tasks.md?ref=" + head
        ):
            return {
                "encoding": "base64",
                "content": base64.b64encode(tasks.encode()).decode(),
                "sha": task_sha,
            }
        if path == f"compare/{_RECOVERY_R}...{head}":
            return {
                "status": "ahead",
                "ahead_by": 1,
                "base_commit": {"sha": _RECOVERY_R},
                "commits": [{"sha": head}],
                "files": [
                    {"filename": name, "sha": sha, "status": "modified"}
                    for name, sha in correction_files.items()
                    if target_state != "missing-effect"
                    or name != "tests/test_scheduled_agent_effects.py"
                ],
            }
        if path == f"git/commits/{head}":
            return {
                "sha": head,
                "parents": [{"sha": _RECOVERY_R}],
                "tree": {"sha": "9" * 40},
            }
        if path == f"git/commits/{merge_sha}":
            if target_state == "unreadable":
                return None
            return {
                "sha": merge_sha,
                "parents": [
                    {"sha": _RECOVERY_BASE},
                    {"sha": "b" * 40 if target_state == "conflict" else head},
                ],
            }
        if path == f"compare/{merge_sha}...{merge_sha}":
            return {
                "status": "identical",
                "behind_by": 0,
                "base_commit": {"sha": merge_sha},
            }
        if path == f"git/trees/{'9' * 40}?recursive=1":
            return {
                "truncated": False,
                "tree": [
                    {"type": "blob", "path": name, "sha": sha}
                    for name, sha in correction_files.items()
                ],
            }
        if path == f"commits/{head}/check-runs?per_page=100":
            checks = [
                {
                    "name": name,
                    "head_sha": head,
                    "conclusion": "success",
                    "details_url": (
                        "https://github.com/royhsu-work/investment-strategy/"
                        "actions/runs/39795457767/job/119881578427"
                    ),
                }
                for name in ("quality", "validate")
            ]
            if duplicate_checks:
                checks.extend([dict(check) for check in checks])
            return {
                "total_count": len(checks),
                "check_runs": checks,
            }
        if path == "actions/jobs/119881578427":
            return {"id": 119881578427, "name": "validate", "conclusion": "success"}
        raise AssertionError(path)

    result = bridge.qualify_original_322_pre_formal(
        repository="royhsu-work/investment-strategy",
        token=REVISION,
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=record,
        issue_comments=tuple(comments),
        current_issue=issue,
        current_revision=merge_sha if carrier_merged else _RECOVERY_BASE,
        read=read,
        expected_decision_digest=hashlib.sha256(cast(str, decision["body"]).encode()).hexdigest(),
    )
    target_disposition = (
        "CONFLICT"
        if target_state == "conflict"
        else "UNKNOWN"
        if target_state == "unreadable"
        else expected
    )
    assert result.disposition == ("CONFLICT" if duplicate_formal else target_disposition), (
        result.predicates
    )
    assert dict(result.predicates)["F"] == ("CONFLICT" if duplicate_formal else "COMPLETE")
    assert dict(result.predicates)["S"] == "COMPLETE"  # no old checkpoint replay
    assert result.blocking_predicates == tuple(
        name
        for name in ("M", "F")
        if (name == "M" and (unfinished or target_state in {"unreadable", "conflict"}))
        or (name == "F" and duplicate_formal)
    )


@pytest.mark.parametrize(
    "variant", [None, "head-moved", "human-missing", "competing", "lost-before-formal"]
)
def test_one_time_322_exception_reuses_existing_owner_without_git_writes(
    monkeypatch: pytest.MonkeyPatch,
    variant: str | None,
) -> None:
    change = "restore-no-work-idle-discovery"
    head = "ddd6b3f5a19b879e427aee313334aeab6a43a241"
    branch = "agent/restore-no-work-idle-discovery-continuation-398"
    revision = "e8556f2da1126e6bbef0e8595a1c51a1e21169cf"
    request = _effect_request_comment(
        comment_id=6568245475,
        created_at="2026-11-02T00:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="ready",
        issue_number=322,
        change=change,
    )
    decision = _application_decision_comment(request, comment_id=6568278353)
    comments = [
        {
            "id": 6567424875,
            "body": (
                "REVIEW_RESULT\nWorkflow: #322\n"
                f"Change: {change}\nRole: reviewer\nAction: review-implementation\n"
                "Result: FINDINGS\n"
                f"Revision: {'8' * 40}\nDefault-Branch-Revision: {revision}\n"
                f"Application-Correlation: application:6567405847:322:{change}:"
                f"reviewer:review-implementation:findings:{revision}\n"
                "Repository-derived successor: Executor / implement-change"
            ),
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        },
        decision,
        {
            "id": 6569195457,
            "body": "## #322 一次性 Lead 接管紀錄",
            "user": {"login": "royhsu-work"},
        },
    ]
    if variant == "competing":
        comments.append(_application_decision_comment(request, comment_id=6569200000))
    issue = {
        "number": 322,
        "title": "Restore idle",
        "state": "open",
        "created_at": "2026-09-22T00:00:00Z",
        "closed_at": None,
        "body": f"Change: {change}",
        "labels": [{"name": "action:resolve-question"}, {"name": "human:approved"}],
    }
    if variant == "human-missing":
        issue["labels"] = [{"name": "action:resolve-question"}]
    pr = {
        "number": 408,
        "state": "open",
        "draft": False,
        "merged": False,
        "head": {
            "sha": "f" * 40 if variant == "head-moved" else head,
            "ref": branch,
            "repo": {"full_name": "royhsu-work/investment-strategy"},
        },
        "base": {"ref": "main"},
    }
    mutations: list[str] = []

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "issues/322":
            return json.loads(json.dumps(issue))
        if path.startswith("issues/322/comments?"):
            return list(comments) if "page=1" in path else []
        if path.startswith("issues/322/timeline?"):
            return []
        if path == "pulls/408":
            return pr
        if path == f"git/ref/heads/{branch}":
            return {"object": {"sha": head}}
        raise AssertionError(path)

    def write(_repo: str, _token: str, path: str, **kwargs: object) -> object:
        mutations.append(path)
        assert path == "issues/322"
        assert kwargs["method"] == "PATCH"
        payload = kwargs["payload"]
        assert isinstance(payload, dict)
        issue["labels"] = [{"name": name} for name in payload["labels"]]
        return issue

    applications: list[int] = []

    def existing_owner(_repo: str, _token: str, **kwargs: object) -> bridge.ApplicationCompletion:
        assert kwargs["request_id"] == 6568245475
        applications.append(6568245475)
        assert kwargs["decision_digest"] == bridge._EXCEPTION_322_DECISION_DIGEST
        assert kwargs["carrier_pr"] == 408
        assert kwargs["prequalified_accepted_head"] == head
        if variant == "lost-before-formal" and len(applications) == 1:
            return bridge.ApplicationCompletion("INVALID", "interrupted")
        assert issue["labels"] in (
            [{"name": "human:approved"}, {"name": "action:implement-change"}],
            [{"name": "human:approved"}, {"name": "action:review-implementation"}],
        )
        issue["labels"] = [
            {"name": "human:approved"},
            {"name": "action:review-implementation"},
        ]
        return bridge.ApplicationCompletion("COMPLETE", "existing-owner-completed")

    monkeypatch.setattr(bridge, "_authorization_ancestry", lambda *args, **kwargs: ())
    monkeypatch.setattr(
        bridge, "_accepted_decision_sha256", lambda *args: bridge._EXCEPTION_322_DECISION_DIGEST
    )
    monkeypatch.setattr(bridge, "_materialization_effects", lambda *args, **kwargs: ({},))
    monkeypatch.setattr(
        bridge,
        "find_materialization_payload",
        lambda *args: SimpleNamespace(pr_number=408, branch=branch, files=(object(),) * 7),
    )
    monkeypatch.setattr(bridge, "_proof_witness", lambda *args, **kwargs: head)
    monkeypatch.setattr(bridge, "apply_original_322_recovery_exit", existing_owner)
    formal = bridge.FormalLifecycleEvent(
        comment_id=6573000000,
        issue_number=322,
        change=change,
        role="executor",
        action="implement-change",
        result_kind="ready",
        revision=head,
        default_branch_revision=revision,
        application_correlation=f"application:6568245475:322:{change}:executor:implement-change:ready:{revision}",
        successor=("reviewer", "review-implementation"),
        terminal=False,
        valid=True,
    )
    monkeypatch.setattr(
        bridge,
        "_derive_frontier",
        lambda **kwargs: (SimpleNamespace(event=formal), True),
    )

    def invoke() -> bridge.ApplicationCompletion:
        return bridge.apply_one_time_322_exception(
            "royhsu-work/investment-strategy",
            "test",
            current_revision=revision,
            read=read,
            write=write,
        )

    first = invoke()
    if variant in {"head-moved", "human-missing", "competing"}:
        assert first.state == "INVALID"
        assert mutations == [] and applications == []
        return
    if variant == "lost-before-formal":
        assert first.state == "INVALID"
        assert mutations == ["issues/322"]
    else:
        assert first.state == "COMPLETE", first
    assert invoke().state == "COMPLETE"
    assert mutations == ["issues/322"]
    assert applications == [6568245475, 6568245475]


def test_one_time_322_exception_requires_native_human_comment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue_comment_bridge",
            "--revision",
            "e" * 40,
            "--recovery-exit-request-comment-id",
            "6568245475",
        ],
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", "royhsu-work/investment-strategy")
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    with pytest.raises(RuntimeError, match="native issue_comment"):
        bridge.main()
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_EVENT_PATH", "accepted322-one-time-event.json")
    event = {
        "action": "created",
        "issue": {"number": 322},
        "repository": {"full_name": "royhsu-work/investment-strategy"},
        "comment": {
            "body": "RECOVERY_EXIT_REQUEST 6568245475",
            "user": {"login": "untrusted-user"},
        },
    }
    monkeypatch.setattr(bridge, "_load_json", lambda path: event)
    with pytest.raises(RuntimeError, match="Human-authorized"):
        bridge.main()
    cast(dict[str, object], event["comment"])["user"] = {"login": "royhsu-work"}
    calls: list[int] = []

    def apply_exception(*args: object, **kwargs: object) -> bridge.ApplicationCompletion:
        calls.append(6568245475)
        return bridge.ApplicationCompletion("COMPLETE", "qualified")

    monkeypatch.setattr(bridge, "apply_one_time_322_exception", apply_exception)
    assert bridge.main() == 0
    assert calls == [6568245475]


@pytest.mark.parametrize("lost_after_formal_post", [False, True])
@pytest.mark.parametrize("exception_accepted", [False, True])
def test_original_322_exit_materializes_once_then_reconciles_without_replay(
    monkeypatch: pytest.MonkeyPatch,
    lost_after_formal_post: bool,
    exception_accepted: bool,
) -> None:
    """The actual application entry never replays the accepted physical plan."""
    exception_head = "ddd6b3f5a19b879e427aee313334aeab6a43a241"
    exception_branch = "agent/restore-no-work-idle-discovery-continuation-398"
    request_id = 6568245475 if exception_accepted else 6019133874
    expected_head = exception_head if exception_accepted else "e" * 40
    request = _effect_request_comment(
        comment_id=request_id,
        created_at="2026-10-07T02:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="ready",
        issue_number=322,
        change="restore-no-work-idle-discovery",
    )
    decision = _application_decision_comment(request, comment_id=6019173711)
    comments = [decision]
    issue = {
        "number": 322,
        "title": "Explore restoring NO_WORK idle discovery after Action-only dispatch",
        "state": "open",
        "created_at": "2026-09-22T15:39:54Z",
        "closed_at": None,
        "body": "Change: restore-no-work-idle-discovery",
        "labels": [{"name": "action:implement-change"}, {"name": "human:approved"}],
    }

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            return list(comments)
        if path == "issues/322":
            return dict(issue)
        if path == "pulls/340":
            return {"head": {"sha": _RECOVERY_R}}
        if path == "pulls/408" and exception_accepted:
            return {"state": "open", "merged": False, "head": {"sha": exception_head}}
        if path == f"git/ref/heads/{exception_branch}" and exception_accepted:
            return {"object": {"sha": exception_head}}
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "_authorization_ancestry", lambda *_args, **_kw: ())
    monkeypatch.setattr(
        bridge,
        "_materialization_effects",
        lambda *_args, **_kwargs: ({"operation": "application-materialize"},),
    )
    monkeypatch.setattr(
        bridge,
        "find_materialization_payload",
        lambda *_args: SimpleNamespace(
            change="restore-no-work-idle-discovery",
            pr_number=408 if exception_accepted else 353,
            branch=exception_branch if exception_accepted else "agent/unused",
        ),
    )
    monkeypatch.setattr(
        bridge,
        "qualify_implementation_carrier",
        lambda **kwargs: (
            SimpleNamespace(
                disposition="HISTORICAL_MERGED",
                head_sha="e" * 40,  # Not the maintenance PR #340 HEAD.
            )
            if not exception_accepted and kwargs["pr_number"] == 353
            else None
        ),
    )
    monkeypatch.setattr(
        bridge,
        "qualify_original_322_pre_formal",
        lambda **_kw: bridge.RecoveryPreFormalQualification(
            "COMPLETE", tuple((name, "COMPLETE") for name in "IRMVSF")
        ),
    )
    requested: list[list[str]] = []

    def apply(raw: str, **kwargs: object) -> tuple[object, bridge.ApplyResult]:
        assert kwargs["original_322_recovery"] is True
        assert kwargs["accepted_intent"] is True
        worker = bridge.parse_worker_result(
            raw,
            bridge.WorkerRequest(322, "executor", "implement-change"),
            authorized_change="restore-no-work-idle-discovery",
        )
        effects = [effect.kind for effect in worker.requested_effects]
        requested.append(effects)
        if effects:
            payload = json.loads(worker.requested_effects[0].payload_json)
            comments.append(
                {
                    "id": 6999999999,
                    "body": payload["body"],
                    "created_at": "2026-10-22T17:00:00Z",
                    "user": {"login": "github-actions[bot]"},
                    "performed_via_github_app": {"slug": "github-actions"},
                }
            )
            if lost_after_formal_post:
                return object(), bridge.ApplyResult(False, "response-lost-after-formal")
        issue["labels"] = [
            {"name": "action:review-implementation"},
            {"name": "human:approved"},
        ]
        return object(), bridge.ApplyResult(True, "applied")

    def invoke() -> bridge.ApplicationCompletion:
        return bridge.apply_original_322_recovery_exit(
            "royhsu-work/investment-strategy",
            "token",
            current_revision=_RECOVERY_BASE,
            read=read,
            effect_apply=apply,
            request_id=request_id,
            decision_digest=(
                bridge._EXCEPTION_322_DECISION_DIGEST
                if exception_accepted
                else bridge._ORIGINAL_322_DECISION_DIGEST
            ),
            carrier_pr=408 if exception_accepted else 340,
            carrier_branch=(
                exception_branch
                if exception_accepted
                else "agent/report-materialization-postcondition-failure"
            ),
            prequalified_accepted_head=exception_head if exception_accepted else None,
        )

    first = invoke()
    assert first.state == ("INVALID" if lost_after_formal_post else "COMPLETE"), first
    assert requested == [["issue-comment"]]
    assert "Revision: " + expected_head in str(comments[-1]["body"])
    assert "Revision: " + _RECOVERY_R not in str(comments[-1]["body"])
    second = invoke()
    assert second.state == "COMPLETE", second
    assert requested == ([["issue-comment"], []] if lost_after_formal_post else [["issue-comment"]])


@pytest.mark.parametrize(
    "scenario",
    [
        "normal",
        "merged",
        "production-history",
        "lost-response",
        "disjoint",
        "conflict",
        "incomplete",
        "unknown",
        "no-current-approval",
        "missing-current-file",
    ],
)
def test_original_322_recovery_exit_real_owners_from_ready_to_successor(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    """Real application/review/effect/dispatch owners; only GitHub I/O is simulated."""
    from investment_strategy import scheduled_agent_effects as effects
    from investment_strategy import scheduled_agent_runtime as runtime

    repository = "royhsu-work/investment-strategy"
    head = "d" * 40
    merge_sha = "7" * 40
    head_tree = "9" * 40
    review_tree = "8" * 40
    task_sha = "f" * 40
    correction_files = {
        "openspec/changes/restore-no-work-idle-discovery/tasks.md": task_sha,
        "src/investment_strategy/issue_comment_bridge.py": "a" * 40,
        "src/investment_strategy/scheduled_agent_effects.py": "b" * 40,
        "tests/test_issue_comment_bridge.py": "c" * 40,
        "tests/test_scheduled_agent_effects.py": "e" * 40,
    }
    tasks = "\n".join(
        (
            "## 0G. Forward Recovery",
            "- [x] 0.42 **RED:** regression",
            "- [x] 0.43 **GREEN:** implement",
            "- [x] 0.44 **REFACTOR/VERIFY:** gates",
        )
    )
    original_fixture = json.loads(
        Path("tests/fixtures/issue322-application-recovery.json").read_text(encoding="utf-8")
    )
    decision = cast(dict[str, object], original_fixture["original_accepted_decision"])
    record = bridge.parse_application_decision(decision["body"])
    assert record is not None
    assert record.request_comment_id == 6019133874
    assert hashlib.sha256(cast(str, decision["body"]).encode()).hexdigest() == (
        "9c545558249285ec6d4fa632970dfa7157774d75bf2b6e46889e240a175cbd54"
    )
    # The original accepted intent includes non-idempotent physical effects;
    # only its formal projection may run in this recovery.
    assert len(json.loads(record.raw_worker_result)["requested_effects"]) == 2
    evidence = _recovery_review_sources()
    cast(list[dict[str, object]], evidence["reviews"]).insert(0, _recovery_prior_findings())
    merged_carrier = scenario in {"merged", "production-history"}
    issue: dict[str, object] = {
        "number": 322,
        "title": "Explore restoring NO_WORK idle discovery after Action-only dispatch",
        "state": "open",
        "created_at": "2026-09-22T15:39:54Z",
        "closed_at": None,
        "body": "Change: restore-no-work-idle-discovery",
        "labels": [{"name": "action:implement-change"}, {"name": "human:approved"}],
    }
    if scenario == "no-current-approval":
        issue["labels"] = [{"name": "action:implement-change"}]
    comments: list[dict[str, object]] = [
        decision,
        *cast(list[dict[str, object]], evidence["issue_comments"]),
    ]
    timeline: list[dict[str, object]] = list(cast(list[dict[str, object]], evidence["events"]))
    if scenario == "production-history":
        # Actual #322 boundary: a previous formal FINDINGS, followed by an
        # unchanged action route, an unrelated Human label, and two automatic
        # close/reopen cycles before the new accepted READY projection.
        previous = {
            "id": 6014954647,
            "body": (
                "REVIEW_RESULT\nWorkflow: #322\n"
                "Change: restore-no-work-idle-discovery\n"
                "Role: reviewer\nAction: review-implementation\nResult: FINDINGS\n"
                f"Revision: {head}\nDefault-Branch-Revision: {merge_sha}\n"
                "Application-Correlation: application:6014936846:322:"
                "restore-no-work-idle-discovery:reviewer:review-implementation:"
                f"findings:{merge_sha}\n"
                "Repository-derived successor: Executor / implement-change"
            ),
            "created_at": "2026-10-06T11:09:52Z",
            "updated_at": "2026-10-06T11:09:52Z",
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        }
        comments.insert(0, previous)
        timeline[:0] = [
            {"id": 6014954647, "event": "commented", "created_at": "2026-10-06T11:09:52Z"},
            {
                "id": 32592174244,
                "event": "unlabeled",
                "created_at": "2026-10-06T11:10:04Z",
                "label": {"name": "action:review-implementation"},
            },
            {
                "id": 32592174308,
                "event": "labeled",
                "created_at": "2026-10-06T11:10:04Z",
                "label": {"name": "action:implement-change"},
                "actor": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
            },
        ]
        timeline.append(
            {"id": 34556655624, "event": "closed", "created_at": "2026-10-29T06:57:35Z"}
        )
        timeline.append(
            {"id": 34556840412, "event": "reopened", "created_at": "2026-10-29T07:00:23Z"}
        )
    if merged_carrier:
        # Exact production consequence of the one-time merge: GitHub closed
        # #322 through a historic commit keyword, then it was reopened with
        # its action labels unchanged. Neither event is an ACTION_RESULT.
        timeline.extend(
            (
                {
                    "id": 34068056850,
                    "event": "closed",
                    "created_at": "2026-10-23T15:54:42Z",
                    "commit_id": "553eccce7169785c6836abc1a03dee8fdf1b33ba",
                },
                {
                    "id": 34068301236,
                    "event": "reopened",
                    "created_at": "2026-10-23T15:57:23Z",
                },
            )
        )
    if scenario == "production-history":
        timeline.sort(key=lambda item: (cast(str, item["created_at"]), cast(int, item["id"])))
    comment_posts = 0
    route_patches = 0
    posted_at = (
        "2026-10-29T09:21:48Z"
        if scenario == "production-history"
        else "2026-10-23T16:00:01Z"
        if merged_carrier
        else "2026-10-22T16:00:01Z"
    )
    unlabel_at = (
        "2026-10-29T09:21:49Z"
        if scenario == "production-history"
        else "2026-10-23T16:00:02Z"
        if merged_carrier
        else "2026-10-22T16:00:02Z"
    )
    label_at = (
        "2026-10-29T09:21:50Z"
        if scenario == "production-history"
        else "2026-10-23T16:00:03Z"
        if merged_carrier
        else "2026-10-22T16:00:03Z"
    )

    def read(_repository: str, _token: str, path: str) -> object:
        assert _repository == repository
        if path == "":
            return {"default_branch": "main"}
        if path == "issues/322":
            return dict(issue)
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            return list(comments)
        if path.startswith("issues/322/comments?per_page=100&sort=created&direction=desc"):
            return list(reversed(comments))
        if path == "issues/322/timeline?per_page=100&page=1":
            return list(timeline)
        if path == "issues/comments/6313995887":
            return evidence["original_human_comment"]
        if path.startswith("issues/comments/"):
            comment_id = int(path.rsplit("/", 1)[1])
            return next((dict(item) for item in comments if item["id"] == comment_id), None)
        if path == "pulls/340":
            return {
                "number": 340,
                "state": "closed" if merged_carrier else "open",
                "merged": merged_carrier,
                "merged_at": "2026-10-23T15:54:38Z" if merged_carrier else None,
                "merge_commit_sha": merge_sha if merged_carrier else None,
                "draft": False,
                "head": {
                    "sha": head,
                    "ref": "agent/report-materialization-postcondition-failure",
                    "repo": {"full_name": repository},
                },
                "base": {
                    "ref": "main",
                    "sha": "1" * 40 if merged_carrier else _RECOVERY_BASE,
                    "repo": {"full_name": repository},
                },
            }
        if path == "git/ref/heads/agent/report-materialization-postcondition-failure":
            if merged_carrier:
                raise AssertionError("merged PR's deleted head ref must not be required")
            return {"object": {"sha": head}}
        if path == "git/ref/heads/main":
            return {"object": {"sha": merge_sha if merged_carrier else _RECOVERY_BASE}}
        if path == f"contents/openspec/changes/restore-no-work-idle-discovery/tasks.md?ref={head}":
            return {
                "encoding": "base64",
                "content": base64.b64encode(tasks.encode()).decode(),
                "sha": task_sha,
            }
        if path == "pulls/340/reviews?per_page=100&page=1":
            return evidence["reviews"]
        if path == f"commits/{_RECOVERY_R}":
            return evidence["commit"]
        if path == "actions/runs/39795457767":
            return evidence["validator"]
        if path == "actions/runs/39795457767/jobs?per_page=100":
            return {"total_count": 1, "jobs": [evidence["validator_job"]]}
        if path == "actions/jobs/119881578427":
            return evidence["validator_job"]
        if path == "actions/jobs/111111111111":
            return {"id": 111111111111, "name": "validate", "conclusion": "success"}
        if path == f"compare/{_RECOVERY_BASE}...{_RECOVERY_R}":
            return evidence["baseline_comparison"]
        if path == f"compare/{_RECOVERY_R}...{head}":
            if scenario == "unknown":
                return None
            compared_files = [
                {"filename": name, "sha": sha, "status": "modified"}
                for name, sha in correction_files.items()
                if scenario != "incomplete" or name != "tests/test_scheduled_agent_effects.py"
            ]
            if scenario in {"disjoint", "conflict"}:
                compared_files.append(
                    {
                        "filename": "README.md",
                        "sha": "6" * 40 if scenario == "disjoint" else "5" * 40,
                        "status": "modified",
                    }
                )
            return {
                "status": "ahead",
                "ahead_by": 1,
                "base_commit": {"sha": _RECOVERY_R},
                "commits": [{"sha": head}],
                "files": compared_files,
            }
        expected_current_sha = merge_sha if merged_carrier else _RECOVERY_BASE
        if path == f"compare/{record.authorization_revision}...{expected_current_sha}":
            return {
                "status": "ahead",
                "behind_by": 0,
                "base_commit": {"sha": record.authorization_revision},
            }
        if path == f"git/commits/{merge_sha}":
            return {"sha": merge_sha, "parents": [{"sha": _RECOVERY_BASE}, {"sha": head}]}
        if path == f"compare/{merge_sha}...{merge_sha}":
            return {
                "status": "identical",
                "behind_by": 0,
                "base_commit": {"sha": merge_sha},
            }
        if path == f"git/commits/{_RECOVERY_R}":
            return {"tree": {"sha": review_tree}}
        if path == f"git/commits/{head}":
            return {
                "sha": head,
                "parents": [{"sha": _RECOVERY_R}],
                "tree": {"sha": head_tree},
            }
        if path == f"git/trees/{review_tree}?recursive=1":
            return {
                "truncated": False,
                "tree": [
                    {
                        "type": "blob",
                        "path": "openspec/changes/restore-no-work-idle-discovery/design.md",
                        "sha": "7" * 40,
                    }
                ],
            }
        if path == f"git/trees/{head_tree}?recursive=1":
            return {
                "truncated": False,
                "tree": [
                    {
                        "type": "blob",
                        "path": "openspec/changes/restore-no-work-idle-discovery/design.md",
                        "sha": "7" * 40,
                    },
                    *[
                        {"type": "blob", "path": name, "sha": sha}
                        for name, sha in correction_files.items()
                        if scenario != "missing-current-file"
                        or name != "src/investment_strategy/scheduled_agent_effects.py"
                    ],
                    {"type": "blob", "path": "README.md", "sha": "6" * 40},
                ],
            }
        if path == f"commits/{head}/check-runs?per_page=100":
            checks = [
                {
                    "name": name,
                    "head_sha": head,
                    "conclusion": "success",
                    "details_url": f"https://github.com/{repository}/actions/runs/39795457767/job/111111111111",
                }
                for name in ("quality", "validate")
            ]
            return {"total_count": 2, "check_runs": checks}
        raise AssertionError(f"unexpected GitHub read: {path}")

    def github_io(
        repo: str,
        token: str,
        path: str,
        *,
        method: str = "GET",
        payload: Mapping[str, object] | None = None,
        allow_not_found: bool = False,
    ) -> object:
        nonlocal comment_posts, route_patches
        assert isinstance(allow_not_found, bool)
        if method == "POST" and path == "issues/322/comments":
            assert payload is not None and isinstance(payload.get("body"), str)
            comment_posts += 1
            comment = {
                "id": 6900000000,
                "body": payload["body"],
                "created_at": posted_at,
                "updated_at": posted_at,
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
            }
            comments.append(comment)
            timeline.append(
                {"id": 6900000000, "event": "commented", "created_at": comment["created_at"]}
            )
            if scenario == "lost-response":
                raise OSError("GitHub saved formal comment; client response lost")
            return comment
        if method == "PATCH" and path == "issues/322":
            assert payload is not None
            assert "action:review-implementation" in cast(list[str], payload["labels"])
            issue["labels"] = [{"name": label} for label in cast(list[str], payload["labels"])]
            timeline.extend(
                (
                    {
                        "id": 6900000001,
                        "event": "unlabeled",
                        "created_at": unlabel_at,
                        "label": {"name": "action:implement-change"},
                    },
                    {
                        "id": 6900000002,
                        "event": "labeled",
                        "created_at": label_at,
                        "label": {"name": "action:review-implementation"},
                        "actor": {"login": "github-actions[bot]"},
                        "performed_via_github_app": {"slug": "github-actions"},
                    },
                )
            )
            route_patches += 1
            return dict(issue)
        assert method == "GET"
        return read(repo, token, path)

    def transport_list(url: str, token: str) -> tuple[Mapping[str, object], ...]:
        assert token == REVISION
        assert url.startswith(f"https://api.github.com/repos/{repository}/")
        path = url.split(f"/{repository}/", 1)[1]
        if path == "issues?state=all&per_page=100&page=1":
            return (dict(issue),)
        if path == "issues/322/comments?per_page=100&sort=created&direction=desc":
            return tuple(reversed(comments))
        if path == "issues/322/timeline?per_page=100&page=1":
            return tuple(timeline)
        raise AssertionError(f"unexpected runtime listing: {path}")

    def transport_object(url: str, token: str) -> Mapping[str, object]:
        assert token == REVISION
        path = url.split(f"/{repository}", 1)[1].removeprefix("/")
        result = read(repository, token, path)
        assert isinstance(result, Mapping)
        return result

    def checkout_log(_repo: str, _token: str, job_id: int) -> str:
        assert job_id in {119881578427, 111111111111}
        log = cast(str, evidence["validator_log"])
        return log if job_id == 119881578427 else log.replace(_RECOVERY_R, head)

    monkeypatch.setattr(bridge, "_github_json", github_io)
    monkeypatch.setattr(
        bridge,
        "qualify_implementation_carrier",
        lambda **kwargs: (
            SimpleNamespace(
                disposition="HISTORICAL_MERGED" if merged_carrier else "QUALIFIED",
                head_sha=head,
            )
            if kwargs["pr_number"] == 353
            else None
        ),
    )
    monkeypatch.setattr(effects, "_github_json", github_io)
    monkeypatch.setattr(runtime, "_github_get_list_page", transport_list)
    monkeypatch.setattr(runtime, "_github_get_object", transport_object)
    review_defaults = bridge.read_recovery_openspec_review.__kwdefaults__
    assert review_defaults is not None
    monkeypatch.setitem(review_defaults, "log_read", checkout_log)
    monkeypatch.setitem(review_defaults, "thread_read", lambda *_: [])

    def invoke() -> bridge.ApplicationCompletion:
        return bridge.apply_original_322_recovery_exit(
            repository,
            REVISION,
            current_revision=merge_sha if merged_carrier else _RECOVERY_BASE,
            read=github_io,
            effect_apply=bridge.run_guarded_effect_application,
        )

    adoption = bridge.read_recovery_openspec_review(
        repository,
        REVISION,
        head_sha=head,
        approval_label_present=True,
        issue_comments=tuple(comments),
        read=github_io,
        log_read=checkout_log,
        thread_read=lambda *_: [],
    )
    assert adoption.disposition == ("UNKNOWN" if scenario == "unknown" else "COMPLETE"), adoption
    pre = bridge.qualify_original_322_pre_formal(
        repository=repository,
        token=REVISION,
        source=bridge.WorkerRequest(322, "executor", "implement-change"),
        record=record,
        issue_comments=tuple(comments),
        current_issue=issue,
        current_revision=merge_sha if merged_carrier else _RECOVERY_BASE,
        read=github_io,
    )
    # The deliberately conflicting, incomplete or unavailable historical
    # review-to-correction compare is irrelevant to this fresh formal effect.
    # A qualified current carrier and task frontier remain mandatory.
    assert pre.disposition == (
        "CONFLICT"
        if scenario == "no-current-approval"
        else "INCOMPLETE"
        if scenario == "missing-current-file"
        else "COMPLETE"
    ), pre.predicates
    assert "V" not in dict(pre.predicates)
    first = invoke()
    assert first.state == (
        "INVALID"
        if scenario in {"lost-response", "no-current-approval", "missing-current-file"}
        else "COMPLETE"
    ), first
    if scenario in {"no-current-approval", "missing-current-file"}:
        assert comment_posts == 0
        assert route_patches == 0
        return
    assert comment_posts == 1
    assert route_patches == (0 if scenario == "lost-response" else 1)
    second = invoke()
    assert second.state == "COMPLETE", second
    assert comment_posts == 1  # fresh-read reconciliation, no duplicate formal write
    assert route_patches == 1
    assert "action:review-implementation" in [
        label["name"] for label in cast(list[dict[str, object]], issue["labels"])
    ]
    fresh_wake = runtime.classify_dispatch(
        runtime.acquire_current_github_preflight(repository, REVISION)
    )
    assert fresh_wake.disposition == "AUTHORIZE", fresh_wake
    assert fresh_wake.selected_issue_id == 322
    assert fresh_wake.selected_routing == ("reviewer", "review-implementation")


def test_original_322_exit_incomplete_does_not_call_effect_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _effect_request_comment(
        comment_id=6019133874,
        created_at="2026-10-07T02:00:00Z",
        action="implement-change",
        role="executor",
        result_kind="ready",
        issue_number=322,
        change="restore-no-work-idle-discovery",
    )
    decision = _application_decision_comment(request, comment_id=6019173711)

    def read(_repository: str, _token: str, path: str) -> object:
        if path == "issues/322/comments?sort=created&direction=asc&per_page=100&page=1":
            return [decision]
        if path == "issues/322":
            return {"number": 322}
        raise AssertionError(path)

    monkeypatch.setattr(bridge, "_authorization_ancestry", lambda *_args, **_kw: ())
    monkeypatch.setattr(
        bridge,
        "qualify_original_322_pre_formal",
        lambda **_kw: bridge.RecoveryPreFormalQualification(
            "INCOMPLETE",
            (
                ("I", "COMPLETE"),
                ("R", "COMPLETE"),
                ("M", "INCOMPLETE"),
                ("V", "COMPLETE"),
                ("S", "COMPLETE"),
                ("F", "COMPLETE"),
            ),
        ),
    )
    result = bridge.apply_original_322_recovery_exit(
        "royhsu-work/investment-strategy",
        "token",
        current_revision=_RECOVERY_BASE,
        read=read,
        effect_apply=lambda *_args, **_kw: pytest.fail("incomplete must have NO_WRITE"),
    )
    assert result.state == "INVALID"
    assert result.reason == "recovery-exit-incomplete-M"


@pytest.mark.parametrize("line_ending", ["", "\n"])
def test_runtime_repair_request_wire_uses_shared_canonical_codec(line_ending: str) -> None:
    fields = {
        "Issue": "435",
        "Change": "restore-t1-dispatch-artifact-consumption",
        "Action": "implement-change",
        "Accepted-Request-Comment": "6796616018",
        "Accepted-Decision-SHA256": "b" * 64,
        "Repair-PR": "443",
        "Repair-HEAD": REVISION,
    }
    wire = bridge.RUNTIME_REPAIR_REQUEST_WIRE
    body = wire.render(fields)
    assert wire.parse(body + line_ending) == fields
    assert wire.parse(body + "\n\n") is None
    assert wire.parse(body.replace("\n", "\r\n")) is None
    assert wire.parse(body.replace("Repair-HEAD:", "Head:")) is None


def _native_runtime_repair_sources() -> tuple[
    dict[str, object], dict[str, object], dict[str, object], dict[str, object]
]:
    repository = "royhsu-work/investment-strategy"
    change = "restore-t1-dispatch-artifact-consumption"
    request = _effect_request_comment(
        comment_id=6796616018,
        created_at="2026-11-14T01:01:00Z",
        action="implement-change",
        role="executor",
        result_kind="blocked",
        issue_number=435,
        change=change,
    )
    decision = _application_decision_comment(request, comment_id=6796662999)
    decision_body = cast(str, decision["body"])
    body = bridge.RUNTIME_REPAIR_REQUEST_WIRE.render(
        {
            "Issue": "435",
            "Change": change,
            "Action": "implement-change",
            "Accepted-Request-Comment": "6796616018",
            "Accepted-Decision-SHA256": hashlib.sha256(decision_body.encode()).hexdigest(),
            "Repair-PR": "443",
            "Repair-HEAD": REVISION,
        }
    )
    comment: dict[str, object] = {
        "id": 9001,
        "body": body,
        "user": {"login": "royhsu-work", "id": 77, "type": "User"},
        "performed_via_github_app": None,
    }
    event: dict[str, object] = {
        "action": "created",
        "repository": {"full_name": repository, "default_branch": "main"},
        "issue": {"number": 435},
        "sender": {"login": "royhsu-work", "id": 77, "type": "User"},
        "comment": comment,
    }
    native = {
        **comment,
        "issue_url": f"https://api.github.com/repos/{repository}/issues/435",
    }
    return (
        event,
        native,
        decision,
        {
            "number": 435,
            "title": "T1 recovery",
            "state": "open",
            "created_at": "2026-11-10T01:00:00Z",
            "closed_at": None,
            "body": f"Change: {change}",
            "labels": [{"name": "action:implement-change"}],
        },
    )


def _native_r9_recovery_artifact(
    accepted_comment: Mapping[str, object],
) -> application.ApplicationRecoveryArtifact:
    body = accepted_comment.get("body")
    assert isinstance(body, str)
    record = bridge.parse_application_decision(body)
    assert record is not None
    return application.ApplicationRecoveryArtifact(
        run_id=7001,
        run_attempt=1,
        job_id=7002,
        artifact_id=7003,
        artifact_digest="sha256:" + "d" * 64,
        request_comment_id=record.request_comment_id,
        accepted_decision_sha256=hashlib.sha256(body.encode()).hexdigest(),
        failure_evidence_sha256="e" * 64,
        recovery_episode_sha256="f" * 64,
        recovery_attempt=1,
        continuation_eligible=True,
        document={
            "issue_number": record.issue_number,
            "role": record.role,
            "action": record.action,
            "authorization_revision": record.authorization_revision,
        },
    )


def _native_r9_exception_artifact(
    accepted_comment: Mapping[str, object],
) -> application.ApplicationExceptionArtifact:
    """Native exception shape differs from recovery: change, not auth revision."""

    source = _native_r9_recovery_artifact(accepted_comment)
    decision = bridge.parse_application_decision(cast(str, accepted_comment["body"]))
    assert decision is not None
    return application.ApplicationExceptionArtifact(
        run_id=source.run_id,
        run_attempt=source.run_attempt,
        job_id=source.job_id,
        artifact_id=source.artifact_id,
        artifact_digest=source.artifact_digest,
        request_comment_id=source.request_comment_id,
        accepted_decision_sha256=source.accepted_decision_sha256,
        failure_evidence_sha256=source.failure_evidence_sha256,
        recovery_episode_sha256=source.recovery_episode_sha256,
        document={
            "schema": "scheduled-agent-execution-exception/v1",
            "repository": "royhsu-work/investment-strategy",
            "issue_number": decision.issue_number,
            "role": decision.role,
            "action": decision.action,
            "change": decision.change,
            "revision": REVISION,
            "request_comment_id": decision.request_comment_id,
            "trigger_comment_id": 9001,
            "run_id": 7001,
            "run_attempt": 1,
            "attempted_operation": "application-effect-preparation",
            "exception_type": "RuntimeError",
            "raw_error": "accepted implementation checkpoint identity is incomplete",
            "raw_traceback": "(redacted)",
            "mutation_status": "NO_APPLICATION_WRITE_ATTEMPTED",
            "unfinished_boundary": "application-effect-preparation",
            "classification": "UNCLASSIFIED_EXECUTION_EXCEPTION",
        },
    )


@pytest.mark.parametrize(
    ("fault", "admitted"),
    [
        ("valid", True),
        ("foreign-actor", False),
        ("app-actor", False),
        ("changed-comment", False),
        ("changed-decision", False),
        ("stale-main", False),
        ("stale-pr", False),
        ("missing-merged-state", False),
        ("null-merged-state", False),
        ("changed-route", False),
        ("invalid-action", False),
        ("duplicate-decision", False),
        ("ordinary-continuation", False),
        ("completed", False),
        ("unknown-original", False),
        ("entered-original", True),
        ("missing-entry-witness", False),
        ("pending-formal", True),
        ("pending-successor", True),
        ("pending-formal-get", False),
        ("pending-successor-get", False),
        ("missing-native-artifact", False),
        ("different-native-artifact-decision", False),
        ("different-native-artifact-request", False),
        ("different-native-artifact-source", False),
        ("exception-artifact", True),
        ("exception-incomplete-materialization", True),
        ("exception-foreign-change", False),
        ("exception-different-request", False),
        ("exception-unqualified-proof", False),
        ("exception-transient-get", False),
        ("unqualified-proof", False),
        ("wrong-completion-request", False),
        ("wrong-proof-state", False),
        ("positive-proof", False),
        ("never-called-proof", False),
        ("missing-proof-frontier", False),
        ("missing-frontier-index", False),
        ("negative-frontier-index", False),
        ("bool-frontier-index", False),
        ("pending-formal-missing-frontier-index", False),
    ],
)
def test_native_r9_repair_admission_reuses_real_bridge_and_application_owner(
    monkeypatch: pytest.MonkeyPatch, fault: str, admitted: bool
) -> None:
    repository = "royhsu-work/investment-strategy"
    event, native, accepted, issue = _native_runtime_repair_sources()
    accepted_record = bridge.parse_application_decision(cast(str, accepted["body"]))
    assert accepted_record is not None
    accepted_decision_sha = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
    artifact: application.ApplicationRecoveryArtifact | application.ApplicationExceptionArtifact
    if fault.startswith("exception-"):
        artifact = _native_r9_exception_artifact(accepted)
    else:
        artifact = _native_r9_recovery_artifact(accepted)
    if fault == "exception-foreign-change":
        artifact = replace(artifact, document={**artifact.document, "change": "unrelated-change"})
    elif fault == "exception-different-request":
        artifact = replace(artifact, request_comment_id=artifact.request_comment_id + 1)
    elif fault == "different-native-artifact-decision":
        artifact = replace(artifact, accepted_decision_sha256="0" * 64)
    elif fault == "different-native-artifact-request":
        artifact = replace(artifact, request_comment_id=artifact.request_comment_id + 1)
    elif fault == "different-native-artifact-source":
        artifact = replace(
            artifact,
            document={**artifact.document, "action": "review-implementation"},
        )
    pr = {
        "number": 443,
        "state": "open",
        "merged": False,
        "head": {"sha": REVISION, "repo": {"full_name": repository}},
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }
    if fault == "foreign-actor":
        event_comment = cast(dict[str, object], event["comment"])
        event_actor = cast(dict[str, object], event_comment["user"])
        event_actor["login"] = "attacker"
    if fault == "app-actor":
        native["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
    if fault == "changed-comment":
        native["body"] = "changed on GitHub"
    if fault == "changed-decision":
        accepted["body"] = "APPLICATION_DECISION\nforged"
    if fault == "stale-pr":
        cast(dict[str, object], pr["head"])["sha"] = "f" * 40
    if fault == "missing-merged-state":
        del pr["merged"]
    if fault == "null-merged-state":
        pr["merged"] = None
    if fault == "changed-route":
        issue["labels"] = [{"name": "action:resolve-question"}]
    if fault == "invalid-action":
        cast(dict[str, object], event["comment"])["body"] = cast(
            str, cast(dict[str, object], event["comment"])["body"]
        ).replace("Action: implement-change", "Action: fake-action")
        native["body"] = cast(dict[str, object], event["comment"])["body"]
    observed_calls: list[str] = []

    def read(source_repo: str, token: str, path: str) -> object:
        assert source_repo == repository and token == REVISION
        observed_calls.append(path)
        if path == "issues/comments/9001":
            return native
        if path == "git/ref/heads/main":
            return {"object": {"sha": "f" * 40 if fault == "stale-main" else REVISION}}
        if path == "issues/435":
            return issue
        if path == "pulls/443":
            return pr
        raise AssertionError(path)

    completion_calls: list[str] = []

    def qualify(
        _repo: str, _token: str, *, source: object, current_revision: str, read: object
    ) -> bridge.ApplicationCompletion:
        assert source == bridge.WorkerRequest(435, "executor", "implement-change")
        assert current_revision == REVISION
        completion_calls.append("qualified")
        if fault == "ordinary-continuation":
            return bridge.ApplicationCompletion(
                "RESUMABLE", "application-completion-continuation-required", 6796616018
            )
        if fault == "completed":
            return bridge.ApplicationCompletion("COMPLETE", "already complete", 6796616018)
        if fault in {"unqualified-proof", "exception-unqualified-proof"}:
            return bridge.ApplicationCompletion(
                "INVALID",
                "application-completion-read-only-proof-conflict",
                6796616018,
                recovery_artifact=artifact,
            )

        # Exercise the real Application DAG/Result and Application→Bridge
        # projection rather than blessing arbitrary status/reason strings.
        if fault in {
            "valid",
            "missing-frontier-index",
            "negative-frontier-index",
            "bool-frontier-index",
            "exception-artifact",
            "exception-foreign-change",
            "exception-different-request",
        }:
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT", None, None, source_conflict=True
            )
        elif fault == "exception-incomplete-materialization":
            payload = {
                "operation": "application-materialize",
                "issue_number": 435,
                "expected_change": accepted_record.change,
                "change": accepted_record.change,
                "branch": f"agent/{accepted_record.change}",
                "base_sha": REVISION,
                "pr_number": 437,
                "message": "Refs #435",
                "files": [],
            }
            request = application.find_materialization_payload(
                payload, application.WorkerRequest(435, "executor", "implement-change")
            )
            assert request is not None
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT",
                application.StagedEffect("github-mutation", json.dumps(payload)),
                False,
                materialization_observation=application.MaterializationProof(
                    "INCOMPLETE", application_request=request
                ),
            )
        elif fault == "positive-proof":
            fact = application.RecoveryEvidenceNode("ORIGINAL_EFFECT", None, True)
        elif fault == "never-called-proof":
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT",
                None,
                False,
                never_called_evidence=application.CompleteNeverCalledWitness(
                    6796616018, 0, "b" * 64, ((1, 1, 1),)
                ),
            )
        elif fault in {"entered-original", "missing-entry-witness"}:
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT",
                application.StagedEffect(
                    "issue-comment", json.dumps({"issue_number": 435, "body": "accepted"})
                ),
                False,
                write_call_entered=True,
            )
            if fault == "missing-entry-witness":
                fact = replace(fact, write_call_entered=None)
        else:
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT",
                None,
                None,
                never_called_evidence=application.TypedEvidenceError(
                    "UNKNOWN", "NATIVE_GET", "read-only observation unavailable", 6796616018
                ),
            )
        typed = replace(application.evaluate_recovery_evidence(fact), frontier_index=0)
        if fault == "missing-proof-frontier":
            typed = application.RecoveryProofResult(
                "UNKNOWN", "ORIGINAL_EFFECT", typed.witness, None
            )
        if fault == "missing-frontier-index":
            typed = replace(typed, frontier_index=None)
        elif fault == "negative-frontier-index":
            typed = replace(typed, frontier_index=-1)
        elif fault == "bool-frontier-index":
            typed = replace(typed, frontier_index=True)
        pending = None
        if fault in {
            "pending-formal",
            "pending-formal-missing-frontier-index",
            "pending-successor",
            "pending-formal-get",
            "pending-successor-get",
        }:
            # Preserve the independently satisfied Original witness while the
            # real pending Application frontier is a later typed DAG node.
            original = application.evaluate_recovery_evidence(
                application.RecoveryEvidenceNode("ORIGINAL_EFFECT", None, True)
            )
            obligation: application.RecoveryObligation = (
                "FORMAL_RESULT" if fault.startswith("pending-formal") else "SUCCESSOR"
            )
            pending = application.evaluate_recovery_evidence(
                application.RecoveryEvidenceNode(
                    obligation,
                    None,
                    None,
                    never_called_evidence=application.TypedEvidenceError(
                        "UNKNOWN",
                        "SOURCE_GET" if fault.endswith("-get") else "CALL_ENTRY",
                        "native history unresolved",
                        6796616018,
                        7003,
                        intervention_required=not fault.endswith("-get"),
                    ),
                    depends_on=(application.RecoveryEvidenceNode("ORIGINAL_EFFECT", None, True),),
                )
            )
            pending = replace(pending, frontier_index=1 if obligation == "FORMAL_RESULT" else 2)
            if fault == "pending-formal-missing-frontier-index":
                pending = replace(pending, frontier_index=None)
            typed = original
        proof_disposition: Literal["UNSAFE", "INDETERMINATE"] = (
            "UNSAFE" if typed.disposition == "CONFLICT" else "INDETERMINATE"
        )
        proof = application.AcceptedPostEffectProof(
            proof_disposition,
            "qualified Application typed proof",
            original_effect_proof=typed,
            pending_frontier_proof=pending,
        )
        completion = bridge._unresolved_accepted_proof_completion(
            proof,
            origin="EXCEPTION" if fault.startswith("exception-") else "READ_ONLY",
            request_comment_id=(6796616019 if fault == "wrong-completion-request" else 6796616018),
            recovery_artifact=None,
        )
        if completion is None:
            return bridge.ApplicationCompletion(
                "RESUMABLE", "application-completion-continuation-required", 6796616018
            )
        if fault == "wrong-proof-state":
            return replace(completion, state="COMPLETE")
        # An Application substitute must carry its native ACCEPTED witness;
        # revoked or duplicate decisions never supply that source proof.
        source_record = (
            None if fault in {"changed-decision", "duplicate-decision"} else accepted_record
        )
        return replace(
            completion,
            recovery_artifact=None if fault == "missing-native-artifact" else artifact,
            accepted_record=source_record,
            accepted_decision_sha256=(None if source_record is None else accepted_decision_sha),
        )

    result = bridge.qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=REVISION,
        current_revision=REVISION,
        read=read,
        qualify=qualify,
    )
    assert (result is not None) is admitted
    if admitted:
        assert result is not None
        assert result.source == bridge.WorkerRequest(435, "executor", "implement-change")
        assert result.change == accepted_record.change
        assert result.authorization_revision == accepted_record.authorization_revision
        assert result.accepted_request_comment_id == 6796616018
        assert result.repair_pr == 443 and result.repair_head == REVISION
        assert result.source_artifact is artifact
        assert (result.source_artifact.run_id, result.source_artifact.job_id) == (7001, 7002)
        expected_frontier = {
            "valid": "ORIGINAL_EFFECT:CONFLICT",
            "exception-artifact": "ORIGINAL_EFFECT:CONFLICT",
            "pending-formal": "FORMAL_RESULT:UNKNOWN",
            "pending-successor": "SUCCESSOR:UNKNOWN",
        }.get(fault, "ORIGINAL_EFFECT:UNKNOWN")
        frontier = cast(
            Mapping[str, object],
            bridge._runtime_repair_admission_document(result, repository=repository)["frontier"],
        )
        assert f"{frontier['obligation']}:{frontier['disposition']}" == expected_frontier
        if fault == "exception-incomplete-materialization":
            assert frontier["evidence_stage"] == "MATERIALIZATION_INCOMPLETE"
            assert result.result_state == "RESUMABLE"
        assert frontier["ordinal"] == (
            1 if fault == "pending-formal" else 2 if fault == "pending-successor" else 0
        )
        parsed = bridge.parse_application_decision(cast(str, accepted["body"]))
        assert parsed is not None
        assert result.accepted_worker_sha256 == parsed.worker_result_sha256
    # No apply, routing mutation, duplicate PR creation or fresh Action dispatch.
    assert all(
        path in {"issues/comments/9001", "git/ref/heads/main", "issues/435", "pulls/443"}
        for path in observed_calls
    )
    if fault in {"valid", "unknown-original", "ordinary-continuation", "completed"}:
        assert "issues/435/comments?sort=created&direction=asc" not in observed_calls
        assert completion_calls == ["qualified"]


def test_native_r9_repair_ingress_requalifies_after_external_source_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Native-shaped event enters the real Bridge; later reads never replay.

    Only the repository observations are simulated here. This does not claim
    that a production Human repair or a later scheduled wake has occurred.
    """
    repository = "royhsu-work/investment-strategy"
    event, native, decision, issue = _native_runtime_repair_sources()
    accepted_record = bridge.parse_application_decision(cast(str, decision["body"]))
    assert accepted_record is not None
    accepted_decision_sha = hashlib.sha256(cast(str, decision["body"]).encode()).hexdigest()
    artifact = _native_r9_recovery_artifact(decision)
    pr = {
        "number": 443,
        "state": "open",
        "merged": False,
        "head": {"sha": REVISION, "repo": {"full_name": repository}},
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }
    stage = {"value": "source-unavailable"}
    reads: list[str] = []

    def read(source_repo: str, token: str, path: str) -> object:
        assert (source_repo, token) == (repository, "test-token")
        reads.append(path)
        if path == "issues/comments/9001":
            return native
        if path == "git/ref/heads/main":
            return {"object": {"sha": REVISION}}
        if path == "issues/435":
            return issue
        if path == "pulls/443":
            return pr
        raise AssertionError(f"unexpected native read: {path}")

    def qualify(
        source_repo: str, token: str, *, source: object, current_revision: str, read: object
    ) -> bridge.ApplicationCompletion:
        assert (source_repo, token, current_revision) == (repository, "test-token", REVISION)
        assert source == bridge.WorkerRequest(435, "executor", "implement-change")
        if stage["value"] == "repaired":
            return bridge.ApplicationCompletion(
                "COMPLETE", "re-observed complete", 6796616018, recovery_artifact=artifact
            )
        if stage["value"] == "source-unavailable":
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT",
                None,
                None,
                never_called_evidence=application.TypedEvidenceError(
                    "UNKNOWN", "SOURCE_GET", "temporary native read error", 6796616018, 7003
                ),
            )
        else:
            fact = application.RecoveryEvidenceNode(
                "ORIGINAL_EFFECT", None, None, source_conflict=True
            )
        proof = application.AcceptedPostEffectProof(
            "INDETERMINATE" if stage["value"] == "source-unavailable" else "UNSAFE",
            "qualified read-only observation",
            original_effect_proof=replace(
                application.evaluate_recovery_evidence(fact), frontier_index=0
            ),
        )
        completion = bridge._unresolved_accepted_proof_completion(
            proof,
            origin="READ_ONLY",
            request_comment_id=6796616018,
            recovery_artifact=artifact,
        )
        assert completion is not None
        return replace(
            completion,
            accepted_record=(None if stage["value"] == "source-withdrawn" else accepted_record),
            accepted_decision_sha256=(
                None if stage["value"] == "source-withdrawn" else accepted_decision_sha
            ),
        )

    original_qualifier = bridge.qualify_runtime_repair_admission

    def native_qualifier(
        event: Mapping[str, object], *, repository: str, token: str, current_revision: str
    ) -> bridge.RuntimeRepairAdmission | None:
        return original_qualifier(
            event,
            repository=repository,
            token=token,
            current_revision=current_revision,
            read=read,
            qualify=qualify,
        )

    monkeypatch.setattr(bridge, "qualify_runtime_repair_admission", native_qualifier)
    monkeypatch.setattr(
        bridge,
        "acquire_current_github_preflight",
        lambda *_a, **_kw: pytest.fail("native maintenance must not dispatch"),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", repository)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    event_path = tmp_path / "native-event.json"
    event_path.write_text(json.dumps(event), encoding="utf-8")
    output = tmp_path / "github-output"
    payload = tmp_path / "dispatch-result.json"
    repair_admission_payload = tmp_path / "runtime-repair-admission.json"
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue-comment-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            REVISION,
            "--github-output",
            str(output),
            "--result-payload",
            str(payload),
            "--repair-admission-payload",
            str(repair_admission_payload),
        ],
    )

    assert bridge.main() == 1  # Transient GET error: observation only.
    assert not output.exists()
    assert not summary.exists()
    assert not repair_admission_payload.exists()

    stage["value"] = "qualified-conflict"
    assert bridge.main() == 0  # Same native event, now exact evidence-backed intake.
    assert output.read_text() == "should_emit=false\nrepair_admission=true\n"
    assert not payload.exists()
    note = summary.read_text(encoding="utf-8")
    assert "Native Application run: 7001 / attempt 1" in note
    assert "Native evidence kind: recovery" in note
    assert "Evidence Artifact ID: 7003" in note
    assert note.count("Non-writing R9 Human/Runtime repair intake") == 1
    document = json.loads(repair_admission_payload.read_text(encoding="utf-8"))
    assert document["schema"] == "scheduled-agent-runtime-repair-admission/v1"
    assert document["effect_authority"] == "NONE"
    assert document["native_application"]["artifact_id"] == 7003
    assert document["frontier"]["obligation"] == "ORIGINAL_EFFECT"
    assert document["frontier"]["disposition"] == "CONFLICT"
    assert document["source"]["accepted_request_comment_id"] == 6796616018
    repair_admission_payload.unlink()  # A separate wake has a separate temporary directory.

    stage["value"] = "repaired"
    assert bridge.main() == 1  # Re-observation withdraws the stale repair candidate.
    assert summary.read_text(encoding="utf-8") == note
    assert not payload.exists()

    # A later native event observation must use current source, not the
    # previous invocation's ACCEPTED comment list or repair admission.
    stage["value"] = "source-withdrawn"
    assert bridge.main() == 1
    assert summary.read_text(encoding="utf-8") == note
    assert not payload.exists()
    assert reads.count("issues/comments/9001") == 4


def test_real_issue_comment_bridge_consumes_qualified_repair_event_without_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    event, _native, accepted, _issue = _native_runtime_repair_sources()
    source_artifact = _native_r9_recovery_artifact(accepted)
    source = tmp_path / "github-event.json"
    source.write_text(json.dumps(event), encoding="utf-8")
    output = tmp_path / "github-output"
    result = tmp_path / "dispatch-result.json"
    repair_admission_payload = tmp_path / "runtime-repair-admission.json"
    summary = tmp_path / "step-summary.md"
    admission = bridge.RuntimeRepairAdmission(
        source=bridge.WorkerRequest(435, "executor", "implement-change"),
        change="restore-t1-dispatch-artifact-consumption",
        authorization_revision=REVISION,
        trigger_comment_id=9001,
        accepted_request_comment_id=6796616018,
        accepted_decision_sha256="b" * 64,
        accepted_worker_sha256="c" * 64,
        repair_pr=443,
        repair_head=REVISION,
        result_state="INVALID",
        reason="application-completion-read-only-proof-conflict",
        frontier_proof=replace(
            application.evaluate_recovery_evidence(
                application.RecoveryEvidenceNode(
                    "ORIGINAL_EFFECT",
                    None,
                    None,
                    never_called_evidence=application.TypedEvidenceError(
                        "UNKNOWN",
                        "CALL_ENTRY",
                        "native historical write uncertain",
                        6796616018,
                        7003,
                        intervention_required=True,
                    ),
                )
            ),
            frontier_index=0,
        ),
        source_artifact=source_artifact,
    )
    monkeypatch.setattr(bridge, "qualify_runtime_repair_admission", lambda *_a, **_kw: admission)
    monkeypatch.setattr(
        bridge,
        "acquire_current_github_preflight",
        lambda *_a, **_kw: pytest.fail("R9 intake must not enter normal dispatch"),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", "royhsu-work/investment-strategy")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue_comment_bridge",
            "--event-path",
            str(source),
            "--revision",
            REVISION,
            "--github-output",
            str(output),
            "--result-payload",
            str(result),
            "--repair-admission-payload",
            str(repair_admission_payload),
        ],
    )
    assert bridge.main() == 0
    assert output.read_text() == "should_emit=false\nrepair_admission=true\n"
    assert not result.exists()
    document = json.loads(repair_admission_payload.read_text(encoding="utf-8"))
    assert document["schema"] == "scheduled-agent-runtime-repair-admission/v1"
    assert document["source"]["human_comment_id"] == 9001
    assert document["source"]["change"] == "restore-t1-dispatch-artifact-consumption"
    assert document["source"]["authorization_revision"] == REVISION
    assert document["repair_target"] == {"pr_number": 443, "head_sha": REVISION}
    assert document["native_application"]["run_id"] == 7001
    assert document["native_application"]["artifact_id"] == 7003
    assert document["frontier"] == {
        "obligation": "ORIGINAL_EFFECT",
        "disposition": "UNKNOWN",
        "ordinal": 0,
        "witness_kind": "TypedEvidenceError",
        "evidence_stage": "CALL_ENTRY",
    }
    assert document["effect_authority"] == "NONE"
    assert (
        "Pending original/formal/successor frontier: "
        f"{document['frontier']['obligation']}:{document['frontier']['disposition']}"
        in summary.read_text(encoding="utf-8")
    )
    assert f"Exact PR HEAD: {REVISION}" in summary.read_text()
    assert "Native Application run: 7001 / attempt 1" in summary.read_text()
    assert "Native Application job: 7002" in summary.read_text()
    assert "Native evidence kind: recovery" in summary.read_text()
    assert "Evidence Artifact ID: 7003" in summary.read_text()
    assert "Evidence Artifact digest: sha256:" + "d" * 64 in summary.read_text()
    assert "Verified Effect ordinal: 0" in summary.read_text()
    assert "Evidence error stage: CALL_ENTRY" in summary.read_text()
    assert "Typed witness: TypedEvidenceError" in summary.read_text()
    assert "authorizes NO Effect" in summary.read_text()


def test_r9_real_application_qualifier_reobserves_across_fresh_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Native Human event -> Application reader -> fresh Bridge requalification.

    Replace only outbound GitHub JSON and Artifact bytes. Never inject a
    synthetic ApplicationCompletion, recovery proof or Action authority.
    """
    from investment_strategy import scheduled_agent_effects as effects

    repository = "royhsu-work/investment-strategy"
    change = "restore-t1-dispatch-artifact-consumption"
    event, native, _old_decision, issue = _native_runtime_repair_sources()
    request = _effect_request_comment(
        comment_id=6796616018,
        created_at="2026-11-14T01:01:00Z",
        action="implement-change",
        role="executor",
        result_kind="blocked",
        issue_number=435,
        change=change,
    )
    payload_json = json.dumps(
        {
            "operation": "application-materialize",
            "issue_number": 435,
            "change": change,
            "expected_change": change,
            "branch": f"agent/{change}",
            "base_sha": REVISION,
            "pr_number": 437,
            "message": "source-qualified native R9 original",
            "files": [
                {
                    "path": "src/investment_strategy/scheduled_agent_carrier.py",
                    "blob_sha": "a" * 40,
                    "expected_sha": "b" * 40,
                }
            ],
        },
        sort_keys=True,
    )
    encoded = cast(str, request["body"]).splitlines()[2].split(": ", 1)[1]
    worker = json.loads(base64.b64decode(encoded, validate=True))
    worker["requested_effects"] = [{"kind": "github-mutation", "payload_json": payload_json}]
    worker_raw = json.dumps(worker, sort_keys=True, separators=(",", ":"))
    request["body"] = (
        "EFFECT_REQUEST\n"
        f"Authorization-Revision: {REVISION}\n"
        f"Worker-Result-B64: {base64.b64encode(worker_raw.encode()).decode()}"
    )
    request["user"] = {"login": "royhsu-work"}
    decision = _application_decision_comment(request, comment_id=6796662999)
    decision["created_at"] = "2026-11-14T01:03:00Z"
    decision_sha = hashlib.sha256(cast(str, decision["body"]).encode()).hexdigest()
    repair_body = bridge.RUNTIME_REPAIR_REQUEST_WIRE.render(
        {
            "Issue": "435",
            "Change": change,
            "Action": "implement-change",
            "Accepted-Request-Comment": "6796616018",
            "Accepted-Decision-SHA256": decision_sha,
            "Repair-PR": "443",
            "Repair-HEAD": REVISION,
        }
    )
    cast(dict[str, object], event["comment"])["body"] = repair_body
    native["body"] = repair_body

    failure = {
        "unfinished_boundary": "effect-reconciliation",
        "mutation_status": "unknown",
        "failed_effect_index": 0,
        "failed_effect_kind": "github-mutation",
        "failed_effect_sha256": hashlib.sha256(payload_json.encode()).hexdigest(),
        "completed_effect_indexes": [],
        "completed_effect_sha256": [],
        "attempted_effects": [
            {"kind": "github-mutation", "payload_json": payload_json, "derived": False}
        ],
        "attempt_revision": REVISION,
        "write_call_entered": True,
    }
    recovery = {
        "schema": "scheduled-agent-application-recovery/v1",
        "repository": repository,
        "issue_number": 435,
        "role": "executor",
        "action": "implement-change",
        "request_comment_id": 6796616018,
        "accepted_decision_sha256": decision_sha,
        "trigger_comment_id": 6796616018,
        "run_id": 7001,
        "run_attempt": 1,
        "current_revision": REVISION,
        "authorization_revision": REVISION,
        "recovery_attempt": 1,
        "recovery_episode_sha256": "c" * 64,
        "prior_failure_evidence_sha256": [],
        "predecessor": None,
        "failure_evidence": failure,
        "failure_evidence_sha256": application._canonical_sha256(failure),
        "continuation_eligible": True,
    }
    raw_artifact = json.dumps(recovery, sort_keys=True, separators=(",", ":")).encode()
    digest = "sha256:" + hashlib.sha256(raw_artifact).hexdigest()
    metadata: dict[str, object] = {
        "id": 7003,
        "name": "application-recovery-evidence",
        "expired": False,
        "digest": digest,
        "workflow_run": {"id": 7001, "head_sha": REVISION},
    }
    run = {
        "id": 7001,
        "run_attempt": 1,
        "head_sha": REVISION,
        "display_title": "Scheduled Agent Application 6796616018",
        "status": "completed",
        "conclusion": "failure",
    }
    job = {
        "id": 7002,
        "name": "apply",
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
        "steps": [
            {
                "name": "Freshly authorize and apply repository-owned effects",
                "conclusion": "failure",
            },
            {"name": "Upload exact application recovery evidence", "conclusion": "success"},
        ],
    }
    repair_pr = {
        "number": 443,
        "state": "open",
        "merged": False,
        "head": {"sha": REVISION, "repo": {"full_name": repository}},
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }
    reads: list[str] = []

    def read(source_repo: str, token: str, api_path: str, **kwargs: object) -> object:
        assert (source_repo, token) == (repository, REVISION)
        assert kwargs.get("method", "GET") == "GET", "repair may never replay an Effect"
        reads.append(api_path)
        if api_path == "":
            return {"default_branch": "main"}
        if api_path == "issues/comments/9001":
            return native
        if api_path == "issues/comments/6796616018":
            return request
        if api_path == "git/ref/heads/main":
            return {"object": {"sha": REVISION}}
        if api_path == "issues/435":
            return issue
        if api_path == "pulls/443":
            return repair_pr
        if api_path.startswith("issues/435/comments?"):
            return [decision] if api_path.endswith("page=1") else []
        if api_path.startswith("issues/comments?"):
            return [request] if api_path.endswith("page=1") else []
        if api_path.startswith("issues/435/timeline?"):
            return []
        if api_path.startswith("actions/workflows/"):
            return (
                {"total_count": 1, "workflow_runs": [run]}
                if api_path.endswith("page=1")
                else {"total_count": 1, "workflow_runs": []}
            )
        if api_path == "actions/runs/7001":
            return run
        if api_path == "actions/runs/7001/attempts/1/jobs":
            return {"total_count": 1, "jobs": [job]}
        if api_path == "actions/runs/7001/artifacts?per_page=100":
            return {"total_count": 1, "artifacts": [metadata]}
        # No independent positive Git postcondition can be inferred from a
        # missing Effect target, even when an earlier run recorded call-entry.
        return None

    def artifact_get(source_repo: str, token: str, api_path: str) -> bytes:
        assert (source_repo, token, api_path) == (
            repository,
            REVISION,
            "actions/artifacts/7003/zip",
        )
        return raw_artifact

    def failed_git_read(*_a: object, **_kw: object) -> object:
        raise OSError("temporary Git source read failure")

    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_application_materialization._github_json",
        failed_git_read,
    )
    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_validation_resource._github_json",
        failed_git_read,
    )
    monkeypatch.setattr(application, "_github_json", read)
    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", artifact_get)

    first = bridge.qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=REVISION,
        current_revision=REVISION,
        read=read,
        qualify=bridge.qualify_application_completion,
    )
    assert first is not None
    assert first.frontier_proof.disposition == "UNKNOWN"
    assert first.frontier_proof.remaining_obligation == "ORIGINAL_EFFECT"
    assert first.frontier_proof.frontier_index == 0
    assert first.source_artifact.artifact_id == 7003
    snapshot = bridge._runtime_repair_admission_document(first, repository=repository)
    assert snapshot["effect_authority"] == "NONE"
    source_identity = cast(Mapping[str, object], snapshot["source"])
    assert source_identity["accepted_decision_sha256"] == decision_sha

    # A later fresh invocation uses the same real Application owner, not
    # the first invocation's completion object or a trusted old snapshot.
    second = bridge.qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=REVISION,
        current_revision=REVISION,
        read=read,
        qualify=bridge.qualify_application_completion,
    )
    assert second is not None
    assert second.source_artifact.artifact_digest == digest
    assert bridge._runtime_repair_admission_document(second, repository=repository) == snapshot
    assert reads.count("issues/comments/9001") == 2
    assert "actions/runs/7001/attempts/1/jobs" in reads

    # A changed native Artifact cannot inherit the old accepted handoff.
    metadata["digest"] = "sha256:" + "f" * 64
    assert (
        bridge.qualify_runtime_repair_admission(
            event,
            repository=repository,
            token=REVISION,
            current_revision=REVISION,
            read=read,
            qualify=bridge.qualify_application_completion,
        )
        is None
    )


def test_native_r9_handoff_cannot_substitute_for_real_application_qualifier() -> None:
    """A valid Human event/ACCEPT is not proof of a completed native Application.

    Use the real Application completion reader and R9 ingress classifier.
    Only outbound GitHub GET responses are simulated; no domain proof,
    repair write, synthetic dispatch, or application result is injected.
    """
    repository = "royhsu-work/investment-strategy"
    event, native, accepted, issue = _native_runtime_repair_sources()
    pr = {
        "number": 443,
        "state": "open",
        "merged": False,
        "head": {"sha": REVISION, "repo": {"full_name": repository}},
        "base": {"ref": "main", "repo": {"full_name": repository}},
    }
    read_paths: list[str] = []

    def read(source_repo: str, _token: str, path: str) -> object:
        assert source_repo == repository
        read_paths.append(path)
        if path == "issues/comments/9001":
            return native
        if path == "git/ref/heads/main":
            return {"object": {"sha": REVISION}}
        if path == "issues/435":
            return issue
        if path == "pulls/443":
            return pr
        if path.startswith("issues/435/comments?"):
            return [accepted] if path.endswith("page=1") else []
        if path.startswith("issues/comments?") or path.startswith("issues/435/timeline?"):
            return []
        if path.startswith("actions/workflows/"):
            # No qualified original Application run/job/Artifact exists.
            return {"workflow_runs": []}
        if path.startswith("compare/"):
            return {"status": "identical", "base_commit": {"sha": REVISION}}
        if path == "":
            return {"default_branch": "main"}
        return None

    admission = bridge.qualify_runtime_repair_admission(
        event,
        repository=repository,
        token=REVISION,
        current_revision=REVISION,
        read=read,
        qualify=bridge.qualify_application_completion,
    )

    assert admission is None
    # This distinguishes an actual Application source re-read from a test that
    # replaces the completion qualifier with a convenient synthetic result.
    assert any(path.startswith("issues/comments?") for path in read_paths)
    assert "issues/comments/9001" in read_paths
    assert "git/ref/heads/main" in read_paths
    assert all(not path.startswith(("POST ", "PATCH ", "DELETE ")) for path in read_paths)


@pytest.mark.parametrize(
    ("case", "expected", "will_call"),
    [
        ("valid", "NO_WORK", True),
        ("pending", "NO_WORK", False),
        ("unknown", "NO_WORK", False),
        ("diagnostic", "NO_WORK", False),
        ("wrong-call-binding", "NO_WORK", False),
        ("stale-definition", "NO_WORK", False),
        ("incomplete-write", "FAIL_CLOSED", False),
        ("historical-save", "FAIL_CLOSED", False),
        ("active-application", "FAIL_CLOSED", False),
        ("separate-correction", "NO_WORK", True),
        ("separate-correction-old-read-conflict", "NO_WORK", True),
        ("stale-separate-correction", "FAIL_CLOSED", False),
    ],
)
def test_saved_development_obligation_drives_native_bridge_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
    expected: str,
    will_call: bool,
) -> None:
    from investment_strategy.scheduled_agent_application_materialization import (
        MaterializationProof,
        MaterializationRevisions,
        MaterializationWitness,
    )
    from investment_strategy.scheduled_agent_validation_resource import ValidationResourceTarget

    repository = "owner/repo"
    test_token = "test-token"  # noqa: S105
    saved, producer = "a" * 40, "b" * 40
    correction = "separate-correction" in case
    old_read_conflict = case == "separate-correction-old-read-conflict"
    correction_at = "2026-09-18T02:00:00Z"
    parent = "3" * 40 if correction else REVISION
    current_carrier = "c" * 40 if case == "historical-save" else saved
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "native-quality"
    branch = "agent/native-quality"
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change=change,
    )
    lines = cast(str, request["body"]).splitlines()
    worker = json.loads(base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")))
    payload = {
        "issue_number": source.issue_number,
        "operation": "application-materialize",
        "expected_change": change,
        "change": change,
        "branch": branch,
        "base_sha": parent,
        "message": "Save test work",
        "files": [
            {
                "path": "tests/test_native_quality.py",
                "expected_sha": "1" * 40,
                "blob_sha": "2" * 40,
            }
        ],
        "pr_number": 139,
    }
    worker["requested_effects"] = [{"kind": "github-mutation", "payload_json": json.dumps(payload)}]
    encoded = base64.b64encode(json.dumps(worker).encode()).decode()
    request["body"] = "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}"))
    accepted = _application_decision_comment(request)
    accepted["updated_at"] = accepted["created_at"]
    accepted["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
    record = bridge.parse_application_decision(cast(str, accepted["body"]))
    assert record is not None
    issue = {
        **_current_source_issue(),
        "title": "Implement native quality",
        "body": f"Change: {change}",
        "labels": [{"name": "action:implement-change"}],
    }
    run = {
        "id": 75,
        "run_attempt": 1,
        "status": "in_progress" if case == "active-application" else "completed",
        "conclusion": None
        if case == "active-application"
        else "failure"
        if correction
        else "success",
        "head_sha": REVISION,
        "head_branch": "main",
        "repository": {"full_name": repository},
        "head_repository": {"full_name": repository},
        "path": ".github/workflows/scheduled-agent-application.yml",
        "event": "issue_comment",
        "display_title": bridge.render_application_run_name(654),
    }

    old_exception = application.ApplicationExceptionArtifact(
        75,
        1,
        76,
        77,
        "sha256:" + "c" * 64,
        record.request_comment_id,
        hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest(),
        "d" * 64,
        "e" * 64,
        {"mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"},
    )
    old_proof = application.AcceptedPostEffectProof(
        "UNSAFE" if old_read_conflict else "INDETERMINATE",
        "accepted original Effect postconditions unproven",
    )

    exception_step = "Upload pre-ACCEPT or interrupted application exception evidence"

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "":
            return {"full_name": repository, "default_branch": "main"}
        if path == "issues/comments/654":
            return request
        if path == "issues/comments/700":
            return accepted
        if path.startswith("contents/.github/workflows/quality.yml?"):
            return {
                "type": "file",
                "path": ".github/workflows/quality.yml",
                "sha": producer,
            }
        if path == "git/ref/heads/main":
            return {"object": {"sha": REVISION}}
        if path.startswith("actions/runs/75/attempts/1/jobs"):
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 76,
                        "name": "apply",
                        "status": "completed",
                        "conclusion": "failure" if correction else "success",
                        "steps": [
                            {
                                "name": "Freshly authorize and apply repository-owned effects",
                                "conclusion": "failure" if correction else "success",
                            },
                            *(
                                [
                                    {
                                        "name": exception_step,
                                        "conclusion": "success",
                                    }
                                ]
                                if correction
                                else []
                            ),
                        ],
                    }
                ],
            }
        if path.startswith("actions/runs/75/artifacts"):
            return {"total_count": 0, "artifacts": []}
        return None

    def prove(
        materialization: Mapping[str, object], observed: bridge.WorkerRequest, **kw: object
    ) -> MaterializationProof:
        assert materialization == payload
        assert observed == source and kw["accepted_intent"] is True
        if case == "incomplete-write" or correction:
            return MaterializationProof("INCOMPLETE")
        return MaterializationProof(
            "COMPLETE",
            target=ValidationResourceTarget(
                repository, current_carrier, "correlation", 139, change, branch=branch
            ),
            witness=MaterializationWitness(
                saved,
                (("tests/test_native_quality.py", "2" * 40),),
                MaterializationRevisions(REVISION, REVISION, REVISION, REVISION),
            ),
        )

    def readback(**kw: object) -> object:
        assert kw["record"] == record and kw["original_payload"] == payload
        assert kw["current_revision"] == REVISION and kw["source"] == source
        target = ValidationResourceTarget(
            repository,
            saved,
            "prospective",
            140 if case == "stale-separate-correction" else 139,
            change,
            branch=branch,
        )
        return SimpleNamespace(
            human_comment_id=890,
            repair_pr=139,
            repair_head=saved,
            prospective=True,
            qualified_at=correction_at,
            materialization=MaterializationProof(
                "COMPLETE",
                target=target,
                witness=MaterializationWitness(
                    saved,
                    (("tests/test_native_quality.py", "2" * 40),),
                    MaterializationRevisions(REVISION, parent, "d" * 40, REVISION),
                ),
            ),
        )

    if correction:
        monkeypatch.setattr(
            bridge, "_qualified_forward_correction_witness", readback, raising=False
        )
        monkeypatch.setattr(bridge, "application_artifact_stage", lambda _steps: "PRE_EXCEPTION")
        monkeypatch.setattr(
            bridge, "read_application_exception_artifact", lambda *_a, **_kw: old_exception
        )
        monkeypatch.setattr(
            bridge, "classify_application_exception_recovery", lambda **_kw: old_proof
        )

    observed_completions: list[bridge.ApplicationCompletion] = []

    def qualify(*_args: object, **_kw: object) -> bridge.ApplicationCompletion:
        completion = bridge._accepted_application_state(
            repository=repository,
            token=test_token,
            source=source,
            record=record,
            issue_comments=(accepted,),
            lifecycle_events=(),
            current_issue=issue,
            current_revision=REVISION,
            read=read,
            current_dispatch_request_comment_id=987,
        )
        observed_completions.append(completion)
        return completion

    planned: list[str] = []

    def plan(_repo: str, _token: str, **kw: object) -> bridge.NativeQualityObservation:
        assert kw["revision"] == saved
        assert kw["workflow_blob"] == producer
        assert kw["branch"] == branch
        assert kw["accepted_at"] == (correction_at if correction else accepted["created_at"])
        assert kw["request_comment_id"] == 987
        assert kw["run_id"] == 77 and kw["run_attempt"] == 1
        obligation = cast(str, kw["obligation_id"])
        assert len(obligation) == 64
        planned.append(obligation)
        if case == "pending":
            return bridge.NativeQualityObservation("PENDING")
        if case == "unknown":
            return bridge.NativeQualityObservation("INDETERMINATE")
        if case == "diagnostic":
            return bridge.NativeQualityObservation(
                "INDETERMINATE",
                diagnostic="planner-evidence-read-failed",
                read_context=("job-log", "prior-attempts", "timeout"),
            )
        call_run = 78 if case == "wrong-call-binding" else 77
        return bridge.NativeQualityObservation(
            "NO_VERDICT",
            call=bridge._quality_call_fields(
                repository, saved, REVISION, obligation, 987, call_run, 1
            ),
        )

    monkeypatch.setattr(bridge, "prove_materialization", prove, raising=False)
    monkeypatch.setattr(bridge, "_application_runs", lambda *_a, **_kw: (run,))
    monkeypatch.setattr(bridge, "_formal_consequence", lambda **_kw: False)
    monkeypatch.setattr(bridge, "_successor_consequence_supersedes", lambda **_kw: False)
    monkeypatch.setattr(bridge, "qualify_application_completion", qualify)
    monkeypatch.setattr(bridge, "plan_native_quality_verification", plan)
    monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_a: None)
    monkeypatch.setattr(
        bridge,
        "classify_dispatch",
        lambda _p: _decision(
            "AUTHORIZE", issue_number=138, routing=("executor", "implement-change")
        ),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", repository)
    monkeypatch.setenv("GITHUB_TOKEN", test_token)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", "f" * 40 if case == "stale-definition" else REVISION)
    event_path, outputs, result_path = (
        tmp_path / "event.json",
        tmp_path / "outputs",
        tmp_path / "dispatch-result.json",
    )
    event_path.write_text(json.dumps(_event()), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bridge",
            "--event-path",
            str(event_path),
            "--revision",
            REVISION,
            "--github-output",
            str(outputs),
            "--result-payload",
            str(result_path),
        ],
    )
    assert bridge.main() == 0
    result = bridge.parse_dispatch_result_document(result_path.read_bytes())
    assert result.disposition == expected
    assert result.issue_number is None and result.action is None
    assert result.application_continuation is None and result.qualified_carrier is None
    if correction:
        observed = observed_completions[0]
        assert observed.recovery_artifact is old_exception and observed.accepted_proof is old_proof
        assert observed.state == ("INVALID" if old_read_conflict else "RESUMABLE")
        assert observed.reason == (
            "application-completion-exception-unsafe"
            if old_read_conflict
            else "application-completion-exception-observing"
        )
        if case != "stale-separate-correction":
            assert observed.quality_obligation is not None
            assert (
                getattr(observed.quality_obligation, "forward_correction_comment_id", None) == 890
            )
            assert observed.quality_obligation.revision == saved
        else:
            assert observed.quality_obligation is None
    output = outputs.read_text(encoding="utf-8")
    if expected == "NO_WORK":
        assert result.reason == "verification-obligation-pending"
    assert ("quality_call=true" in output) == will_call
    logs = capsys.readouterr()
    expected_refusal = {
        "pending": "observation-pending",
        "unknown": "observation-indeterminate",
        "diagnostic": "planner-evidence-read-failed",
        "wrong-call-binding": "observation-call-run-binding",
        "stale-definition": "native-workflow-revision",
    }.get(case)
    refusals = [
        line for line in logs.err.splitlines() if line.startswith("native_quality_refusal=")
    ]
    assert refusals == (
        [] if expected_refusal is None else [f"native_quality_refusal={expected_refusal}"]
    )
    contexts = [
        line for line in logs.err.splitlines() if line.startswith("native_quality_read_context=")
    ]
    context_line = "native_quality_read_context=job-log/prior-attempts/timeout"
    assert contexts == ([context_line] if case == "diagnostic" else [])
    artifact_text = result_path.read_text(encoding="utf-8")
    for label in ("native_quality_refusal", "native_quality_read_context"):
        assert label not in logs.out
        assert label not in output
        assert label not in artifact_text
    receipt = next(
        line for line in logs.out.splitlines() if line.startswith("native_quality_plan=")
    )
    if will_call:
        assert len(planned) == 1
        fields = json.loads(receipt.split("=", 1)[1])
        assert fields["quality_obligation"] == planned[0]
        assert f"quality_target_revision={saved}" in output
        assert "quality_result=verification-obligation-pending" in output
    else:
        assert receipt == "native_quality_plan=none"
        if case == "historical-save":
            assert not planned
            assert len(observed_completions) == 1
            obligation = observed_completions[0].quality_obligation
            assert obligation is not None
            assert obligation.revision == saved
            assert getattr(obligation, "carrier_revision", None) == current_carrier
            assert getattr(obligation, "carrier_base", None) == REVISION


@pytest.mark.parametrize(
    "case",
    [
        "exact",
        "closed-shard",
        "replayed",
        "same-second",
        "late-run",
        "foreign-run",
        "wrong-action",
        "wrong-definition",
        "wrong-digest",
        "missing-job",
        "incomplete-runs",
        "edited-dispatch",
        "historical-rerun",
        "historical-wrong-attempt",
        "historical-wrong-digest",
    ],
)
def test_development_ingress_requires_one_exact_native_dispatch_source(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    repository = "owner/repo"
    token = "token"  # noqa: S105
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    issue_url = "https://api.github.com/repos/owner/repo/issues/142"
    dispatch = {
        "id": 987,
        "body": REQUEST_BODY,
        "created_at": "2026-09-03T03:45:00Z",
        "updated_at": "2026-09-03T03:45:00Z",
        "issue_url": issue_url,
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    ingress = _effect_request_comment(
        comment_id=986,
        created_at="2026-09-03T03:47:00Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change="native-quality",
    )
    ingress.update(updated_at=ingress["created_at"], issue_url=issue_url)
    comments = [dispatch, ingress]
    if case == "replayed":
        comments.append(
            {
                **ingress,
                "id": 985,
                "created_at": "2026-09-03T03:46:30Z",
                "updated_at": "2026-09-03T03:46:30Z",
            }
        )
    if case == "same-second":
        dispatch["created_at"] = ingress["created_at"]
        dispatch["updated_at"] = ingress["created_at"]
    if case == "edited-dispatch":
        dispatch["updated_at"] = "2026-09-03T03:46:00Z"
    run = {
        "id": 77,
        "run_attempt": 1,
        "head_sha": "f" * 40 if case == "wrong-definition" else REVISION,
        "head_branch": "main",
        "event": "issue_comment",
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "repository": {"full_name": repository},
        "head_repository": {"full_name": "foreign/repo" if case == "foreign-run" else repository},
        "status": "completed",
        "conclusion": "success",
        "display_title": bridge.render_dispatch_run_name(987),
        "created_at": "2026-09-03T03:45:01Z",
        "updated_at": ("2026-09-03T03:48:00Z" if case == "late-run" else "2026-09-03T03:46:00Z"),
    }
    job = {
        "id": 78,
        "name": "bridge",
        "run_id": 77,
        "run_attempt": 1,
        "head_sha": run["head_sha"],
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-09-03T03:45:05Z",
        "completed_at": "2026-09-03T03:45:59Z",
        "steps": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in (
                "Check out authoritative default branch",
                "Record exact checked-out default-branch revision",
                "Plan exact correlated machine dispatch decision",
                "Upload exact run-scoped machine dispatch result",
            )
        ],
    }
    artifact = bridge.render_dispatch_result_document(
        request_comment_id=987,
        default_branch_revision=REVISION,
        decision=_decision(
            "AUTHORIZE",
            issue_number=138,
            routing=(
                ("lead", "explore-change")
                if case == "wrong-action"
                else ("executor", "implement-change")
            ),
        ),
    ).encode()
    digest = "sha256:" + hashlib.sha256(artifact).hexdigest()
    metadata = {
        "id": 79,
        "name": "dispatch-result.json",
        "expired": False,
        "digest": "sha256:" + "0" * 64 if case == "wrong-digest" else digest,
        "workflow_run": {"id": 77, "head_sha": run["head_sha"]},
        "created_at": "2026-09-03T03:45:58Z",
    }

    historical = case.startswith("historical-")
    latest_run = (
        {**run, "run_attempt": 2, "updated_at": "2026-09-03T03:50:00Z"} if historical else run
    )
    expected_source = (
        {
            "dispatch_request_comment_id": 987,
            "run_id": 77,
            "run_attempt": 2 if case == "historical-wrong-attempt" else 1,
            "job_id": 78,
            "artifact_id": 79,
            "artifact_digest": (
                "sha256:" + "0" * 64 if case == "historical-wrong-digest" else digest
            ),
            "authorization_revision": REVISION,
        }
        if historical
        else None
    )

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "issues/comments/986":
            return ingress
        if path == "issues/comments/987":
            return dispatch
        if path == "issues/142":
            return _event(state="closed" if case == "closed-shard" else "open")["issue"]
        if path.startswith("issues/142/comments?"):
            return comments
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            return {
                "total_count": 2 if case == "incomplete-runs" else 1,
                "workflow_runs": [latest_run],
            }
        if path == "actions/runs/77":
            return latest_run
        if path == "actions/runs/77/attempts/1":
            return run
        if path == "actions/runs/77/attempts/2":
            return latest_run
        if path == "actions/artifacts/79":
            return metadata
        if path.startswith("actions/runs/77/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [] if case == "missing-job" else [job]}
        if path.startswith("actions/runs/77/artifacts?"):
            return {"total_count": 1, "artifacts": [metadata]}
        return None

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", lambda *_args: artifact)
    qualify = getattr(bridge, "qualify_development_dispatch_source", None)
    assert callable(qualify), "Application must bind a new save to its exact native dispatch"
    proof = qualify(
        repository,
        token,
        source=source,
        request_comment_id=986,
        current_revision=REVISION,
        default_branch="main",
        read=read,
        expected_source=expected_source,
    )
    if case in {"exact", "closed-shard", "historical-rerun"}:
        assert proof is not None
        assert proof.dispatch_request_comment_id == 987
        assert proof.run_id == 77 and proof.run_attempt == 1
        assert proof.job_id == 78 and proof.artifact_id == 79
        assert proof.artifact_digest == digest
        assert proof.authorization_revision == REVISION
    else:
        assert proof is None


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("pass", "COMPLETE"),
        ("red", "COMPLETE"),
        ("conflict", "COMPLETE"),
        ("pending", "RESUMABLE"),
        ("no-verdict", "RESUMABLE"),
        ("unknown", "RESUMABLE"),
    ],
)
def test_current_saved_development_verdict_qualifies_shared_frontier(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, case: str, expected: str
) -> None:
    _assert_saved_development_frontier(monkeypatch, phase_a, case, expected)


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize(
    ("history", "expected"),
    [
        ("red", "COMPLETE"),
        ("marker-red", "COMPLETE"),
        ("missing", "AMBIGUOUS"),
        ("late", "AMBIGUOUS"),
        ("wrong-base", "AMBIGUOUS"),
        ("replay", "AMBIGUOUS"),
        ("unknown-write", "AMBIGUOUS"),
        ("ambiguous-order", "AMBIGUOUS"),
        ("latest-pending", "RESUMABLE"),
        ("latest-unknown", "INVALID"),
        ("publication-pending", "RESUMABLE"),
        ("publication-unknown", "INVALID"),
        ("publication-invalidated", "COMPLETE"),
        ("publication-invalidated-pending", "RESUMABLE"),
        ("publication-invalidated-partial", "RESUMABLE"),
        ("publication-invalidated-pass", "RESUMABLE"),
        ("publication-invalidated-stale", "COMPLETE"),
        ("publication-invalidated-stale-unknown", "RESUMABLE"),
        ("publication-invalidated-stale-republished", "RESUMABLE"),
        ("publication-invalidated-stale-republished-partial", "AMBIGUOUS"),
        ("publication-invalidated-republished", "AMBIGUOUS"),
        ("publication-invalidated-corrected", "COMPLETE"),
        ("publication-invalidated-corrected-without-negative", "AMBIGUOUS"),
        ("publication-invalidated-corrected-partial", "AMBIGUOUS"),
        ("invalidated-input", "AMBIGUOUS"),
        ("rollover", "COMPLETE"),
    ],
)
def test_development_frontier_retires_only_causal_saved_prefix(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, history: str, expected: str
) -> None:
    case = "pass"
    if history in ("publication-invalidated", "publication-invalidated-partial"):
        case = "conflict"
    elif history == "publication-invalidated-pending":
        case = "pending"
    elif history == "publication-invalidated-stale-unknown":
        case = "unknown"
    _assert_saved_development_frontier(monkeypatch, phase_a, case, expected, history)


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize("case", ["pass", "red"])
def test_saved_work_survives_completed_non_delivery(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, case: str
) -> None:
    _assert_saved_development_frontier(monkeypatch, phase_a, case, "COMPLETE", non_delivery="valid")


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize("history_case", ["late-verdict", "unknown-write", "reused-dispatch"])
def test_non_delivery_cannot_erase_unsettled_saved_work(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, history_case: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "FAIL_CLOSED", non_delivery=history_case
    )


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize("history", ["publication-pending", "publication-unknown"])
def test_non_delivery_cannot_erase_unsettled_publication(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, history: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "FAIL_CLOSED", history, non_delivery="valid"
    )


@pytest.mark.parametrize("phase_a", [False, True])
def test_non_delivery_requalifies_changed_quality_producer(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "COMPLETE", non_delivery="changed-producer"
    )


@pytest.mark.parametrize(
    "delivery", ["marker", "publication-next", "publication-final", "reviewed-correction"]
)
@pytest.mark.parametrize("phase_a", [False, True])
def test_native_saved_work_delivery_after_non_delivery(
    monkeypatch: pytest.MonkeyPatch, delivery: str, phase_a: bool
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "COMPLETE", non_delivery="valid", delivery=delivery
    )


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize(
    "delivery", ["marker", "publication-next", "publication-final", "reviewed-correction"]
)
def test_native_saved_work_delivery_after_historical_dispatch_rerun(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, delivery: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "COMPLETE", non_delivery="historical-rerun", delivery=delivery
    )


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize(
    "non_delivery",
    [
        "historical-rerun-missing-attempt",
        "historical-rerun-missing-job",
        "historical-rerun-wrong-job-attempt",
        "historical-rerun-missing-artifact",
        "historical-rerun-wrong-digest",
        "historical-rerun-duplicate-artifact",
        "historical-rerun-ambiguous-time",
        "historical-rerun-overlap",
        "historical-rerun-edited-dispatch",
        "historical-rerun-competing-ingress",
    ],
)
def test_native_historical_dispatch_rerun_rejects_unqualified_original_source(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, non_delivery: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", "FAIL_CLOSED", non_delivery=non_delivery, delivery="marker"
    )


@pytest.mark.parametrize("phase_a", [False, True])
@pytest.mark.parametrize(
    ("non_delivery", "expected"),
    [
        ("historical-rerun-active", "PENDING"),
        ("historical-rerun-incomplete-later-jobs", "INDETERMINATE"),
    ],
)
def test_native_historical_dispatch_rerun_does_not_settle_unknown_current_attempt(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool, non_delivery: str, expected: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch, phase_a, "pass", expected, non_delivery=non_delivery, delivery="marker"
    )


@pytest.mark.parametrize("phase_a", [False, True])
def test_historical_dispatch_receipts_share_one_counted_inventory(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool
) -> None:
    _assert_saved_development_frontier(
        monkeypatch,
        phase_a,
        "pass",
        "COMPLETE",
        non_delivery="historical-rerun",
        delivery="reviewed-correction",
        historical_inventory="metered",
    )


@pytest.mark.parametrize("fault", ["late-duplicate", "incomplete"])
def test_counted_historical_dispatch_inventory_rejects_late_page_fault(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    _assert_saved_development_frontier(
        monkeypatch,
        False,
        "pass",
        "FAIL_CLOSED",
        non_delivery="historical-rerun",
        delivery="reviewed-correction",
        historical_inventory=fault,
    )


def _assert_saved_development_frontier(
    monkeypatch: pytest.MonkeyPatch,
    phase_a: bool,
    case: str,
    expected: str,
    history: str | None = None,
    *,
    non_delivery: str | None = None,
    delivery: str | None = None,
    historical_inventory: str | None = None,
) -> None:
    """Both ingress and dispatch consume the same saved-work qualification."""
    from dataclasses import asdict

    repository = "owner/repo"
    token = "test-token"  # noqa: S105
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "native-quality"
    saved, producer = "a" * 40, "b" * 40
    prior_saved = "c" * 40
    reviewed = delivery == "reviewed-correction"
    has_base = reviewed or (history is not None and history != "wrong-base")
    invalidated = history is not None and history.startswith("publication-invalidated")
    publication = history in ("publication-pending", "publication-unknown") or invalidated
    corrected = history is not None and history.startswith("publication-invalidated-corrected")
    stale = history is not None and history.startswith("publication-invalidated-stale")
    republished = history is not None and "republished" in history
    has_successor = corrected or republished
    changed_producer = non_delivery == "changed-producer"
    current_main = "f" * 40 if stale or changed_producer else REVISION
    current_producer = "d" * 40 if changed_producer else producer
    target = prior_saved if publication and not corrected else saved
    branch = "agent/native-quality"
    shard_url = f"https://api.github.com/repos/{repository}/issues/142"
    request = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        action=source.action,
        role=source.role,
        change=change,
        result_kind="more-implementation-required",
    )
    request["updated_at"] = request["created_at"]
    request["issue_url"] = shard_url
    lines = cast(str, request["body"]).splitlines()
    worker = json.loads(base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")))
    payload = {
        "issue_number": 138,
        "operation": "application-materialize",
        "expected_change": change,
        "change": change,
        "branch": branch,
        "base_sha": prior_saved if has_base else REVISION,
        "message": "Save test work",
        "files": [
            {
                "path": "tests/test_native_quality.py",
                "expected_sha": "1" * 40,
                "blob_sha": "2" * 40,
            }
        ],
        "pr_number": 139,
    }
    task_path = f"openspec/changes/{change}/tasks.md"
    task_file = {"path": task_path, "expected_sha": "1" * 40, "blob_sha": "2" * 40}
    if delivery in ("publication-next", "publication-final"):
        payload["files"] = [task_file]
    worker["requested_effects"] = [{"kind": "github-mutation", "payload_json": json.dumps(payload)}]
    encoded = base64.b64encode(json.dumps(worker).encode()).decode()
    request["body"] = "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}"))
    artifacts: dict[int, bytes] = {}

    def native_receipt(
        receipt: bridge.DevelopmentDispatchSource,
    ) -> bridge.DevelopmentDispatchSource:
        result = bridge.render_dispatch_result_document(
            request_comment_id=receipt.dispatch_request_comment_id,
            default_branch_revision=receipt.authorization_revision,
            decision=_decision(
                "AUTHORIZE", issue_number=138, routing=("executor", "implement-change")
            ),
        ).encode()
        artifacts[receipt.artifact_id] = result
        return replace(receipt, artifact_digest="sha256:" + hashlib.sha256(result).hexdigest())

    original_receipt = bridge.DevelopmentDispatchSource(
        601, 60, 1, 61, 62, "sha256:" + "1" * 64, REVISION
    )
    if delivery is not None:
        original_receipt = native_receipt(original_receipt)
    worker["_native_development_dispatch"] = asdict(original_receipt)
    worker["_semantic_intent_version"] = 2
    prior_receipt = bridge.DevelopmentDispatchSource(
        501, 50, 1, 51, 52, "sha256:" + "2" * 64, REVISION
    )
    prior_worker = dict(worker)
    prior_worker.pop("_native_development_dispatch")
    prior_worker.pop("_semantic_intent_version")
    prior_payload = {**payload, "base_sha": REVISION}
    if history == "marker-red" or publication:
        prior_payload["files"] = [
            {
                "path": f"openspec/changes/{change}/tasks.md",
                "expected_sha": "7" * 40,
                "blob_sha": "8" * 40,
            }
        ]
        prior_payload["message"] = "Save verified marker before its independent quality gate"
    prior_effect = {
        "kind": "github-mutation",
        "payload_json": json.dumps(prior_payload),
    }
    if reviewed:
        prior_payload["files"] = [task_file]
        prior_effect["payload_json"] = json.dumps(prior_payload)
    prior_worker["requested_effects"] = [prior_effect]
    prior_raw = base64.b64encode(json.dumps(prior_worker).encode()).decode()
    prior_request = {
        **request,
        "id": 554,
        "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {prior_raw}")),
        "created_at": "2026-09-18T00:00:00Z",
        "updated_at": "2026-09-18T00:00:00Z",
    }
    if reviewed or non_delivery:
        prior_request["created_at"] = "2026-09-18T00:05:00Z"
        prior_request["updated_at"] = prior_request["created_at"]
    if history == "rollover":
        prior_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/141"
    prior_worker["_native_development_dispatch"] = asdict(prior_receipt)
    prior_worker["_semantic_intent_version"] = 2
    prior_encoded = base64.b64encode(json.dumps(prior_worker).encode()).decode()
    prior_projection = {
        **prior_request,
        "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {prior_encoded}")),
    }
    prior = _application_decision_comment(prior_projection, comment_id=555 if reviewed else 600)
    prior["created_at"] = (
        "2026-09-18T01:30:00Z" if history == "ambiguous-order" else "2026-09-18T00:30:00Z"
    )
    if reviewed:
        prior["created_at"] = "2026-09-18T00:06:00Z"
    prior["updated_at"] = prior["created_at"]
    prior["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
    prior["body"] = cast(str, prior["body"]).replace(
        hashlib.sha256(cast(str, prior_projection["body"]).encode()).hexdigest(),
        hashlib.sha256(cast(str, prior_request["body"]).encode()).hexdigest(),
    )
    prior_digest = hashlib.sha256(cast(str, prior["body"]).encode()).hexdigest()
    prior_obligation = bridge.NativeQualityObligation(
        prior_saved,
        branch,
        producer,
        "4" * 64,
        cast(str, prior["created_at"]),
        "main",
        prior_saved if history == "latest-pending" or (publication and not corrected) else saved,
        REVISION,
    )
    prior_verdict = bridge.NativeQualityAttempt(
        57,
        1,
        "PASS" if publication or reviewed else "PYTEST_STEP_FAILURE",
        58,
        prior_saved,
        prior_saved,
        None,
    )
    if history is not None and history != "missing":
        worker["_native_development_predecessor"] = {
            "request_comment_id": 554,
            "accepted_decision_sha256": prior_digest,
            "revision": prior_saved,
            "branch": branch,
            "workflow_blob": "d" * 40 if history == "invalidated-input" else producer,
            "obligation_id": prior_obligation.obligation_id,
            "authorization_revision": REVISION,
            "attempts": [asdict(prior_verdict)],
        }
    if publication:
        worker["requested_effects"] = []
        raw_publication = {key: value for key, value in worker.items() if not key.startswith("_")}
        encoded = base64.b64encode(json.dumps(raw_publication).encode()).decode()
        request["body"] = "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}"))
        worker["_native_implementation_delivery"] = {
            "scope_task_ids": ["1.1"],
            "revision": prior_saved,
            "pr_number": 139,
            "branch": branch,
            "reviewed_revision": REVISION,
            "review_comment_id": 500,
            "marker_request_comment_id": 554,
            "marker_accepted_decision_sha256": prior_digest,
            "marker_revision": prior_saved,
            "marker_blob": "8" * 40,
            "quality": worker.pop("_native_development_predecessor"),
            "strict": [[41, 1, 42]],
            "dispatch": worker.pop("_native_development_dispatch"),
            "result_kind": "more-implementation-required",
        }
    if history == "replay":
        worker["_native_development_dispatch"] = asdict(prior_receipt)
    accepted_encoded = base64.b64encode(json.dumps(worker).encode()).decode()
    projected_request = {
        **request,
        "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {accepted_encoded}")),
    }
    accepted = _application_decision_comment(projected_request)
    projected_body = cast(str, projected_request["body"])
    original_body = cast(str, request["body"])
    accepted["body"] = cast(str, accepted["body"]).replace(
        hashlib.sha256(projected_body.encode()).hexdigest(),
        hashlib.sha256(original_body.encode()).hexdigest(),
    )
    accepted["updated_at"] = accepted["created_at"]
    accepted["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
    decision = bridge.parse_application_decision(accepted["body"])
    assert decision is not None
    obligation = bridge.NativeQualityObligation(
        saved,
        branch,
        producer,
        "3" * 64,
        cast(str, accepted["created_at"]),
        "main",
        saved,
        prior_saved if has_base else REVISION,
    )
    historical_gate = obligation.obligation_id
    if changed_producer:
        digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()

        def gate(blob: str) -> str:
            return hashlib.sha256(
                json.dumps(
                    [repository, 138, change, 654, digest, saved, branch, blob],
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()

        historical_gate = gate(producer)
        obligation = replace(
            obligation, workflow_blob=current_producer, obligation_id=gate(current_producer)
        )
    correction_receipt = bridge.DevelopmentDispatchSource(
        701, 70, 1, 71, 72, "sha256:" + "3" * 64, REVISION if changed_producer else current_main
    )
    if delivery is not None:
        correction_receipt = native_receipt(correction_receipt)
    current_receipt = bridge.DevelopmentDispatchSource(
        987, 77, 1, 78, 79, "sha256:" + "9" * 64, current_main
    )
    if delivery is not None:
        current_receipt = native_receipt(current_receipt)
    correction_verdict = bridge.NativeQualityAttempt(
        87, 1, "PYTEST_STEP_FAILURE", 88, prior_saved, prior_saved, None
    )
    correction_request = {
        **request,
        "id": 754,
        "created_at": "2026-09-18T01:56:00Z",
        "updated_at": "2026-09-18T01:56:00Z",
    }
    correction_worker = {key: value for key, value in worker.items() if not key.startswith("_")}
    correction_worker["requested_effects"] = (
        [] if republished else [{"kind": "github-mutation", "payload_json": json.dumps(payload)}]
    )
    correction_raw = base64.b64encode(json.dumps(correction_worker).encode()).decode()
    authorization_line = f"Authorization-Revision: {current_main}"
    correction_request["body"] = "\n".join(
        (lines[0], authorization_line, f"Worker-Result-B64: {correction_raw}")
    )
    correction_worker["_semantic_intent_version"] = 2
    correction_worker["_native_development_dispatch"] = asdict(correction_receipt)
    correction_worker["_native_development_predecessor"] = {
        **worker.get("_native_implementation_delivery", {}).get("quality", {}),
        "attempts": [
            asdict(
                prior_verdict
                if history == "publication-invalidated-corrected-without-negative"
                else correction_verdict
            )
        ],
    }
    if republished:
        correction_worker.pop("_native_development_dispatch")
        correction_worker.pop("_native_development_predecessor")
        correction_worker["_native_implementation_delivery"] = {
            **worker["_native_implementation_delivery"],
            "quality": {
                **worker["_native_implementation_delivery"]["quality"],
                "authorization_revision": current_main,
            },
            "dispatch": asdict(correction_receipt),
        }
    correction_encoded = base64.b64encode(json.dumps(correction_worker).encode()).decode()
    correction_projection = {
        **correction_request,
        "body": "\n".join(
            (lines[0], authorization_line, f"Worker-Result-B64: {correction_encoded}")
        ),
    }
    correction_accepted = _application_decision_comment(correction_projection, comment_id=800)
    correction_accepted["body"] = cast(str, correction_accepted["body"]).replace(
        hashlib.sha256(cast(str, correction_projection["body"]).encode()).hexdigest(),
        hashlib.sha256(cast(str, correction_request["body"]).encode()).hexdigest(),
    )
    correction_accepted["created_at"] = "2026-09-18T01:58:00Z"
    correction_accepted["updated_at"] = correction_accepted["created_at"]
    correction_accepted["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
    if corrected:
        obligation = replace(obligation, accepted_at=cast(str, correction_accepted["created_at"]))
    dispatch = {
        **request,
        "id": 987,
        "body": "DISPATCH_REQUEST\nRequested-At: 2026-09-18T02:00:00Z",
        "created_at": "2026-09-18T02:00:00Z",
        "updated_at": "2026-09-18T02:00:00Z",
    }
    own = {
        **request,
        "id": 989,
        "created_at": "2026-09-18T02:05:00Z",
        "updated_at": "2026-09-18T02:05:00Z",
    }
    if delivery is not None:
        next_worker = json.loads(base64.b64decode(encoded))
        next_worker["requested_effects"] = (
            [
                {
                    "kind": "github-mutation",
                    "payload_json": json.dumps(
                        {**payload, "base_sha": saved, "files": [task_file]}
                    ),
                }
            ]
            if delivery == "marker"
            else []
        )
        next_worker["result_kind"] = (
            "ready"
            if delivery in ("publication-final", "reviewed-correction")
            else "more-implementation-required"
        )
        own["body"] = "WORKER_RESULT\n" + json.dumps(next_worker)
    shard = [request, dispatch, *([own] if phase_a else [])]
    accepted_comments = [accepted]
    if history is not None:
        if history != "rollover":
            shard.insert(0, prior_request)
        accepted_comments.insert(0, prior)
    if has_successor:
        shard.insert(2, correction_request)
        accepted_comments.append(correction_accepted)
    lifecycle: list[dict[str, object]] = []
    reviewed_requests: list[dict[str, object]] = []
    if non_delivery:
        review = _formal_frontier_comment(
            500,
            action="review-openspec",
            role="reviewer",
            result="pass",
            successor="Executor / implement-change",
            request_id=499,
            change=change,
        )
        review["body"] = cast(str, review["body"]).replace("ACTION_RESULT", "REVIEW_RESULT", 1)
        review["created_at"] = "2026-09-18T00:00:00Z"
        review["updated_at"] = review["created_at"]
        wait = _effect_request_comment(
            comment_id=800,
            created_at="2026-09-18T01:54:00Z",
            action=source.action,
            role=source.role,
            result_kind="blocked",
            change=change,
        )
        wait["issue_url"] = shard_url
        wait["updated_at"] = wait["created_at"]
        wait_accepted = _application_decision_comment(wait, comment_id=810)
        wait_accepted["created_at"] = "2026-09-18T01:55:00Z"
        wait_accepted["updated_at"] = wait_accepted["created_at"]
        wait_accepted["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
        wait_formal = _formal_frontier_comment(
            820,
            action=source.action,
            role=source.role,
            result="blocked",
            successor="Executor / implement-change",
            request_id=800,
            change=change,
        )
        wait_formal["body"] = cast(str, wait_formal["body"]) + "\nEvidence: same semantic payload"
        wait_formal["created_at"] = "2026-09-18T01:56:00Z"
        wait_formal["updated_at"] = wait_formal["created_at"]
        wait_dispatch = {
            **dispatch,
            "id": correction_receipt.dispatch_request_comment_id,
            "body": "DISPATCH_REQUEST\nRequested-At: 2026-09-18T01:51:00Z",
            "created_at": "2026-09-18T01:51:00Z",
            "updated_at": "2026-09-18T01:51:00Z",
        }
        if non_delivery == "historical-rerun-edited-dispatch":
            wait_dispatch["updated_at"] = "2026-09-18T01:52:00Z"
        shard[1:1] = [wait_dispatch, wait]
        if non_delivery == "historical-rerun-competing-ingress":
            shard.insert(
                2,
                {
                    **wait,
                    "id": 799,
                    "created_at": "2026-09-18T01:53:55Z",
                    "updated_at": "2026-09-18T01:53:55Z",
                },
            )
        accepted_comments = [review, *accepted_comments, wait_accepted, wait_formal]
        transitions: list[tuple[int, str, str | None]] = [(500, "review-openspec", source.action)]
        if reviewed:
            # A previously delivered scope is returned by a bound FINDINGS.
            # The correction W then settles before the independent BLOCKED.
            source_url = f"https://api.github.com/repos/{repository}/issues/138"
            previous = _effect_request_comment(
                comment_id=560,
                created_at="2026-09-18T00:15:00Z",
                action=source.action,
                role=source.role,
                result_kind="ready",
                change=change,
            )
            previous["issue_url"] = shard_url
            previous["updated_at"] = previous["created_at"]
            previous_lines = cast(str, previous["body"]).splitlines()
            previous_worker = json.loads(
                base64.b64decode(previous_lines[2].removeprefix("Worker-Result-B64: "))
            )
            previous_delivery = {
                "scope_task_ids": ["1.1"],
                "revision": prior_saved,
                "pr_number": 139,
                "branch": branch,
                "reviewed_revision": REVISION,
                "review_comment_id": 500,
                "marker_request_comment_id": 554,
                "marker_accepted_decision_sha256": prior_digest,
                "marker_revision": prior_saved,
                "marker_blob": task_file["blob_sha"],
                "quality": {
                    "request_comment_id": 554,
                    "accepted_decision_sha256": prior_digest,
                    "revision": prior_saved,
                    "branch": branch,
                    "workflow_blob": producer,
                    "obligation_id": prior_obligation.obligation_id,
                    "authorization_revision": REVISION,
                    "attempts": [asdict(prior_verdict)],
                },
                "strict": [[41, 1, 42]],
                "dispatch": asdict(
                    replace(
                        prior_receipt,
                        dispatch_request_comment_id=557,
                        run_id=55,
                        job_id=56,
                        artifact_id=59,
                        artifact_digest="sha256:" + "7" * 64,
                    )
                ),
                "result_kind": "ready",
            }
            previous_worker["_native_implementation_delivery"] = previous_delivery
            previous_encoded = base64.b64encode(json.dumps(previous_worker).encode()).decode()
            previous_projection = {
                **previous,
                "body": "\n".join(
                    (previous_lines[0], previous_lines[1], f"Worker-Result-B64: {previous_encoded}")
                ),
            }
            previous_accepted = _application_decision_comment(previous_projection, comment_id=561)
            previous_accepted["body"] = cast(str, previous_accepted["body"]).replace(
                hashlib.sha256(cast(str, previous_projection["body"]).encode()).hexdigest(),
                hashlib.sha256(cast(str, previous["body"]).encode()).hexdigest(),
            )
            previous_accepted["created_at"] = "2026-09-18T00:16:00Z"
            previous_accepted["updated_at"] = previous_accepted["created_at"]
            previous_accepted["issue_url"] = source_url
            delivered = _formal_frontier_comment(
                570,
                action=source.action,
                role=source.role,
                result="ready",
                successor="Reviewer / review-implementation",
                request_id=560,
                change=change,
            )
            digest = hashlib.sha256(
                json.dumps(previous_delivery, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            delivered["body"] = (
                cast(str, delivered["body"]).replace(
                    f"\nRevision: {REVISION}\n", f"\nRevision: {prior_saved}\n"
                )
                + f"\nEvidence: native-delivery:{digest}"
            )
            delivered["created_at"] = "2026-09-18T00:17:00Z"
            delivered["updated_at"] = delivered["created_at"]
            finding_request = _effect_request_comment(
                comment_id=580,
                created_at="2026-09-18T00:25:00Z",
                role="reviewer",
                action="review-implementation",
                result_kind="findings",
                change=change,
            )
            finding_request["issue_url"] = shard_url
            finding_request["updated_at"] = finding_request["created_at"]
            finding_lines = cast(str, finding_request["body"]).splitlines()
            finding_worker = json.loads(
                base64.b64decode(finding_lines[2].removeprefix("Worker-Result-B64: "))
            )
            finding_content = "F1: approved task 1.1 requires content correction."
            finding_worker["evidence_ref"] = f"https://github.com/{repository}/commit/{prior_saved}"
            finding_worker["result_content"] = finding_content
            finding_worker["reviewed_task_ids"] = ["1.1"]
            finding_encoded = base64.b64encode(json.dumps(finding_worker).encode()).decode()
            finding_request["body"] = "\n".join(
                (finding_lines[0], finding_lines[1], f"Worker-Result-B64: {finding_encoded}")
            )
            finding_accepted = _application_decision_comment(finding_request, comment_id=581)
            finding_accepted["created_at"] = "2026-09-18T00:26:00Z"
            finding_accepted["updated_at"] = finding_accepted["created_at"]
            finding_accepted["issue_url"] = source_url
            finding = _formal_frontier_comment(
                590,
                action="review-implementation",
                role="reviewer",
                result="findings",
                successor="Executor / implement-change",
                request_id=580,
                change=change,
            )
            finding["body"] = (
                cast(str, finding["body"])
                .replace("ACTION_RESULT", "REVIEW_RESULT", 1)
                .replace(f"\nRevision: {REVISION}\n", f"\nRevision: {prior_saved}\n")
                + f"\nEvidence: {finding_content}"
            )
            finding["created_at"] = "2026-09-18T00:27:00Z"
            finding["updated_at"] = finding["created_at"]
            reviewed_requests = [prior_request, previous, finding_request]
            accepted_comments[1:1] = [
                prior,
                previous_accepted,
                delivered,
                finding_accepted,
                finding,
            ]
            transitions.extend(
                [
                    (570, source.action, "review-implementation"),
                    (590, "review-implementation", source.action),
                ]
            )
        transitions.append((820, source.action, source.action))
        lifecycle = _frontier_lifecycle(transitions)
        formal_stamp = ""
        for event in lifecycle:
            if event["event"] == "commented":
                formal_stamp = next(
                    cast(str, item["created_at"])
                    for item in accepted_comments
                    if item["id"] == event["id"]
                )
                event["created_at"] = formal_stamp
            else:
                event["created_at"] = (
                    (datetime.fromisoformat(formal_stamp) + timedelta(seconds=1))
                    .isoformat()
                    .replace("+00:00", "Z")
                )
    if delivery is not None:
        shard.insert(
            0,
            {
                **dispatch,
                "id": 601,
                "body": "DISPATCH_REQUEST\nRequested-At: 2026-09-18T00:48:00Z",
                "created_at": "2026-09-18T00:48:00Z",
                "updated_at": "2026-09-18T00:48:00Z",
            },
        )
    shard[0:0] = reviewed_requests
    global_comments = [*shard, *accepted_comments]
    if history == "rollover":
        global_comments.insert(0, prior_request)
    issue = {
        **_current_source_issue(),
        "body": f"Change: {change}",
        "labels": [{"name": "action:implement-change"}],
    }
    run = {
        "id": 77,
        "run_attempt": 1,
        "status": "completed" if phase_a else "in_progress",
        "conclusion": "success" if phase_a else None,
        "head_sha": current_main,
        "head_branch": "main",
        "repository": {"full_name": repository},
        "head_repository": {"full_name": repository},
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "event": "issue_comment",
        "display_title": bridge.render_dispatch_run_name(987),
        "created_at": "2026-09-18T02:00:00Z",
        "updated_at": "2026-09-18T02:02:00Z",
    }
    planner = {
        "id": 78,
        "run_id": 77,
        "run_attempt": 1,
        "head_sha": current_main,
        "name": "bridge",
        "status": run["status"],
        "conclusion": run["conclusion"],
        "started_at": "2026-09-18T02:00:01Z",
        "completed_at": "2026-09-18T02:02:00Z" if phase_a else None,
        "steps": [
            {
                "name": "Plan exact correlated machine dispatch decision",
                "started_at": "2026-09-18T02:00:10Z",
            }
        ],
    }
    quality_job = {
        "id": 88,
        "run_id": 87,
        "run_attempt": 1,
        "head_sha": target,
        "name": "quality",
        "status": "completed",
        "conclusion": "success" if case == "pass" else "failure",
        "started_at": "2026-09-18T01:40:00Z",
        "completed_at": "2026-09-18T01:50:00Z",
    }

    native_rows: list[dict[str, object]] = []
    native_reads: dict[str, object] = {}
    ordinary: dict[str, object] = {}
    if delivery is not None:
        # Real native receipt and quality classifiers consume source-shaped
        # inventories, exact attempt jobs, artifact bytes and checkout logs.
        for receipt, start, planning, finish in (
            (original_receipt, "00:49:00", "00:50:00", "00:59:00"),
            (correction_receipt, "01:51:10", "01:52:00", "01:53:50"),
            (current_receipt, "02:00:01", "02:00:10", "02:01:50"),
        ):
            running = receipt.run_id == 77 and not phase_a
            started_at = f"2026-09-18T{start}Z"
            completed_at = f"2026-09-18T{finish}Z"
            row: dict[str, object] = {
                **run,
                "id": receipt.run_id,
                "head_sha": receipt.authorization_revision,
                "display_title": bridge.render_dispatch_run_name(
                    receipt.dispatch_request_comment_id
                ),
                "created_at": started_at,
                "updated_at": started_at if running else completed_at,
                "status": "in_progress" if running else "completed",
                "conclusion": None if running else "success",
            }
            job = {
                **planner,
                "id": receipt.job_id,
                "run_id": receipt.run_id,
                "head_sha": receipt.authorization_revision,
                "started_at": started_at,
                "completed_at": None if running else completed_at,
                "status": row["status"],
                "conclusion": row["conclusion"],
                "steps": [
                    {
                        "name": name,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": f"2026-09-18T{planning}Z",
                    }
                    for name in (
                        "Check out authoritative default branch",
                        "Record exact checked-out default-branch revision",
                        "Plan exact correlated machine dispatch decision",
                        "Upload exact run-scoped machine dispatch result",
                    )
                ],
            }
            metadata = {
                "id": receipt.artifact_id,
                "name": "dispatch-result.json",
                "expired": False,
                "digest": receipt.artifact_digest,
                "created_at": completed_at,
                "workflow_run": {
                    "id": receipt.run_id,
                    "head_sha": receipt.authorization_revision,
                },
            }
            native_rows.append(row)
            prefix = f"actions/runs/{receipt.run_id}"
            native_reads[prefix] = row
            native_reads[f"{prefix}/attempts/1"] = row
            native_reads[f"{prefix}/attempts/1/jobs"] = {"total_count": 1, "jobs": [job]}
            native_reads[f"{prefix}/artifacts"] = {"total_count": 1, "artifacts": [metadata]}
            native_reads[f"actions/artifacts/{receipt.artifact_id}"] = metadata
            if (
                non_delivery
                and non_delivery.startswith("historical-rerun")
                and receipt == correction_receipt
            ):
                # The original attempt completed and its artifact was used before
                # BLOCKED ingress. A later cancelled attempt had no jobs or artifact.
                rerun = {
                    **row,
                    "run_attempt": 2,
                    "run_started_at": "2026-09-18T01:57:00Z",
                    "updated_at": "2026-09-18T01:58:00Z",
                    "conclusion": "cancelled",
                }
                native_rows[-1] = rerun
                native_reads[prefix] = rerun
                native_reads[f"{prefix}/attempts/2"] = rerun
                native_reads[f"{prefix}/attempts/2/jobs"] = {"total_count": 0, "jobs": []}
                if non_delivery == "historical-rerun-missing-attempt":
                    native_reads[f"{prefix}/attempts/1"] = None
                elif non_delivery == "historical-rerun-missing-job":
                    native_reads[f"{prefix}/attempts/1/jobs"] = {"total_count": 1, "jobs": []}
                elif non_delivery == "historical-rerun-wrong-job-attempt":
                    job["run_attempt"] = 2
                elif non_delivery == "historical-rerun-missing-artifact":
                    native_reads[f"{prefix}/artifacts"] = {"total_count": 0, "artifacts": []}
                elif non_delivery == "historical-rerun-wrong-digest":
                    metadata["digest"] = "sha256:" + "0" * 64
                elif non_delivery == "historical-rerun-duplicate-artifact":
                    native_reads[f"{prefix}/artifacts"] = {
                        "total_count": 2,
                        "artifacts": [metadata, {**metadata, "id": receipt.artifact_id + 100}],
                    }
                elif non_delivery == "historical-rerun-ambiguous-time":
                    rerun["run_started_at"] = "2026-09-18T01:54:00Z"
                elif non_delivery == "historical-rerun-overlap":
                    rerun["run_started_at"] = "2026-09-18T01:53:00Z"
                elif non_delivery == "historical-rerun-active":
                    rerun.update(status="in_progress", conclusion=None)
                elif non_delivery == "historical-rerun-incomplete-later-jobs":
                    native_reads[f"{prefix}/attempts/2/jobs"] = {"total_count": 1, "jobs": []}
        ordinary = {
            **run,
            "id": 90,
            "event": "push",
            "path": ".github/workflows/quality.yml",
            "head_sha": saved,
            "head_branch": branch,
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-09-18T01:39:00Z",
            "updated_at": "2026-09-18T01:50:00Z",
        }
        ordinary_job = {
            **quality_job,
            "id": 89,
            "run_id": 90,
            "conclusion": "success",
            "steps": [
                {"name": name, "number": n, "status": "completed", "conclusion": "success"}
                for n, name in enumerate(
                    (
                        "Set up job",
                        "Run actions/checkout@v4",
                        "Prove exact quality checkout",
                        "Run astral-sh/setup-uv@v6",
                        "Run actions/setup-python@v5",
                        "Ruff lint",
                        "Ruff format check",
                        "Mypy",
                        "Run tests",
                    ),
                    1,
                )
            ],
        }
        native_reads.update(
            {
                "actions/runs/90/attempts/1": ordinary,
                "actions/runs/90/attempts/1/jobs": {"total_count": 1, "jobs": [ordinary_job]},
                "actions/workflows/scheduled-agent-bridge.yml/runs": {
                    "total_count": len(native_rows),
                    "workflow_runs": native_rows,
                },
            }
        )

    bridge_inventory_path = "actions/workflows/scheduled-agent-bridge.yml/runs"
    counted_rows: list[dict[str, object]] = []
    prefix_groups: list[tuple[list[str], list[str], list[int], list[str]]] = []
    prefix_group: tuple[list[str], list[str], list[int], list[str]] | None = None
    inside_quality_plan = False
    if historical_inventory is not None:
        counted_rows = [
            *native_rows,
            *(
                {**native_rows[0], "id": n, "display_title": f"Unrelated fixture run {n}"}
                for n in range(2000, 2000 + 1001 - len(native_rows))
            ),
        ]
        native_prefix = bridge._settled_development_prefix
        native_dispatch_qualifier = bridge.qualify_development_dispatch_source

        def observe_prefix(
            *args: Any, **kwargs: Any
        ) -> tuple[bridge.ApplicationDecisionRecord, bridge.ApplicationCompletion] | None:
            nonlocal prefix_group
            assert prefix_group is None
            prefix_group = ([], [], [], [])
            prefix_groups.append(prefix_group)
            try:
                return native_prefix(*args, **kwargs)
            finally:
                prefix_group = None

        def observe_receipt(*args: Any, **kwargs: Any) -> bridge.DevelopmentDispatchSource | None:
            if prefix_group is not None:
                prefix_group[2].append(kwargs["request_comment_id"])
            return native_dispatch_qualifier(*args, **kwargs)

        monkeypatch.setattr(bridge, "_settled_development_prefix", observe_prefix)
        monkeypatch.setattr(bridge, "qualify_development_dispatch_source", observe_receipt)

    def read(_repo: str, _token: str, path: str) -> object:
        if delivery is not None:
            url = urlsplit(path)
            if prefix_group is not None:
                prefix_group[3].append(path)
            if url.path == bridge_inventory_path and "created" in parse_qs(url.query):
                query = parse_qs(url.query)
                lower = query["created"][0]
                assert lower.startswith(">=")
                rows = [
                    row
                    for row in (counted_rows or native_rows)
                    if cast(str, row["created_at"]) >= lower[2:]
                ]
                page = int(query["page"][0])
                return {
                    "total_count": len(rows),
                    "workflow_runs": rows[100 * (page - 1) : 100 * page],
                }
            if counted_rows and url.path == bridge_inventory_path:
                query = parse_qs(url.query)
                page = int(query["page"][0])
                rows = counted_rows[100 * (page - 1) : 100 * page]
                if prefix_group is not None:
                    if inside_quality_plan:
                        prefix_group[1].append(path)
                    else:
                        prefix_group[0].append(path)
                    if page == 11 and historical_inventory == "late-duplicate":
                        rows = [{**native_rows[0], "id": 9999}]
                    elif page == 11 and historical_inventory == "incomplete":
                        rows = []
                return {"total_count": len(counted_rows), "workflow_runs": rows}
            if url.path == "actions/workflows/quality.yml/runs":
                rows = [ordinary] if parse_qs(url.query)["event"] == ["push"] else []
                return {"total_count": len(rows), "workflow_runs": rows}
            if url.path in native_reads:
                return native_reads[url.path]
            if path == "issues/142":
                return _event()["issue"]
        if path.startswith("issues/138/comments?"):
            return accepted_comments
        if path.startswith("issues/142/comments?"):
            return shard
        if path.startswith("issues/comments?"):
            return global_comments
        if path == "issues/138":
            return issue
        if path.startswith("issues/138/timeline?"):
            return lifecycle
        if path.startswith("issues/comments/"):
            return next(item for item in global_comments if path.endswith(f"/{item['id']}"))
        if path == "actions/runs/50/attempts/1/jobs" and non_delivery:
            return {
                "total_count": 1,
                "jobs": [
                    {
                        **planner,
                        "id": 51,
                        "run_id": 50,
                        "head_sha": REVISION,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-09-18T00:02:00Z",
                        "completed_at": "2026-09-18T00:04:00Z",
                        "steps": [
                            {
                                "name": "Plan exact correlated machine dispatch decision",
                                "started_at": "2026-09-18T00:03:00Z",
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/60/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        **planner,
                        "id": 61,
                        "run_id": 60,
                        "head_sha": REVISION,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-09-18T00:49:00Z",
                        "completed_at": "2026-09-18T00:59:00Z",
                        "steps": [
                            {
                                "name": "Plan exact correlated machine dispatch decision",
                                "started_at": "2026-09-18T00:50:00Z",
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/57/attempts/1":
            return {
                **run,
                "id": 57,
                "head_sha": prior_saved,
                "head_branch": branch,
                "event": "push",
                "status": "completed",
                "conclusion": "success" if publication else "failure",
            }
        if path == "actions/runs/57/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        **quality_job,
                        "id": 58,
                        "run_id": 57,
                        "head_sha": prior_saved,
                        "conclusion": "success" if publication else "failure",
                        "started_at": "2026-09-18T00:35:00Z",
                        "completed_at": (
                            "2026-09-18T00:51:00Z" if history == "late" else "2026-09-18T00:45:00Z"
                        ),
                    }
                ],
            }
        if path == "actions/runs/70/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        **planner,
                        "id": 71,
                        "run_id": 70,
                        "head_sha": REVISION if changed_producer else current_main,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": (
                            "2026-09-18T01:51:10Z" if non_delivery else "2026-09-18T01:54:00Z"
                        ),
                        "completed_at": (
                            "2026-09-18T01:53:50Z" if non_delivery else "2026-09-18T01:55:50Z"
                        ),
                        "steps": [
                            {
                                "name": "Plan exact correlated machine dispatch decision",
                                "started_at": (
                                    "2026-09-18T01:52:00Z"
                                    if non_delivery
                                    else "2026-09-18T01:55:00Z"
                                ),
                            }
                        ],
                    }
                ],
            }
        if path == "actions/runs/87/attempts/1" and corrected:
            return {
                **run,
                "id": 87,
                "head_sha": prior_saved,
                "head_branch": branch,
                "event": "push",
                "status": "completed",
                "conclusion": "failure",
            }
        if path == "actions/jobs/888" and has_successor:
            return {
                "id": 888,
                "run_id": 777,
                "run_attempt": 1,
                "status": "completed",
                "conclusion": "failure",
                "completed_at": "2026-09-18T01:52:00Z",
            }
        if path == "actions/runs/77/attempts/1/jobs":
            return {"total_count": 1, "jobs": [planner]}
        if path in ("actions/runs/77", "actions/runs/77/attempts/1"):
            return run
        if path == "actions/jobs/78":
            return planner
        if path == "actions/runs/87/attempts/1/jobs":
            job = (
                {**quality_job, "head_sha": prior_saved, "conclusion": "failure"}
                if corrected
                else quality_job
            )
            return {"total_count": 1, "jobs": [job]}
        if path == "actions/runs/90/attempts/1/jobs":
            job = {**quality_job, "id": 89, "run_id": 90, "conclusion": "success"}
            if corrected:
                job["started_at"] = "2026-09-18T01:58:10Z"
                job["completed_at"] = "2026-09-18T01:59:50Z"
            if non_delivery == "late-verdict":
                job["completed_at"] = "2026-09-18T01:53:00Z"
            return {"total_count": 1, "jobs": [job]}
        if path == "":
            return {"full_name": repository, "default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": current_main}}
        if reviewed and path == f"compare/{prior_saved}...{saved}":
            return {"status": "ahead", "base_commit": {"sha": prior_saved}}
        if (stale or changed_producer) and path == f"compare/{REVISION}...{current_main}":
            return {"status": "ahead", "base_commit": {"sha": REVISION}}
        if path.startswith("actions/workflows/scheduled-agent-application.yml/runs?"):
            # No separate producer is mounted by this legacy reducer fixture.
            return {"total_count": 0, "workflow_runs": []}
        if path.startswith("contents/"):
            ref = parse_qs(urlsplit(path).query)["ref"][0]
            blob = current_producer if ref == current_main else producer
            return {"sha": blob, "type": "file", "path": ".github/workflows/quality.yml"}
        raise AssertionError(path)

    def observe(*_args: object, **kwargs: object) -> bridge.NativeQualityObservation:
        if changed_producer:
            historical = kwargs.get("historical") is True
            assert kwargs["workflow_blob"] == (producer if historical else current_producer)
            assert kwargs["obligation_id"] == (
                historical_gate if historical else obligation.obligation_id
            )
            assert kwargs["current_revision"] == (REVISION if historical else current_main)
        red = bridge.NativeQualityAttempt(87, 1, "PYTEST_STEP_FAILURE", 88, target, target, None)
        green = bridge.NativeQualityAttempt(90, 1, "PASS", 89, target, target, None)
        if case == "red":
            return bridge.NativeQualityObservation("FAIL", (red,))
        if case == "pass":
            return bridge.NativeQualityObservation("PASS", (green,))
        if case == "conflict":
            return bridge.NativeQualityObservation("CONFLICT", (red, green))
        if case == "pending":
            return bridge.NativeQualityObservation("PENDING")
        if case == "no-verdict":
            return bridge.NativeQualityObservation("NO_VERDICT")
        return bridge.NativeQualityObservation("INDETERMINATE")

    if not non_delivery:
        monkeypatch.setattr(
            bridge,
            "_derive_frontier",
            lambda **_kw: (
                SimpleNamespace(
                    event=SimpleNamespace(comment_id=500, application_correlation=None)
                ),
                True,
            ),
        )

    def observe_accepted(**kw: object) -> bridge.ApplicationCompletion:
        record = kw["record"]
        assert isinstance(record, bridge.ApplicationDecisionRecord)
        if reviewed and record.request_comment_id in (554, 560, 580):
            return bridge.ApplicationCompletion(
                "COMPLETE", "historical delivery", record.request_comment_id
            )
        if non_delivery and record.request_comment_id == 800:
            return bridge.ApplicationCompletion("COMPLETE", "completed coordination", 800)
        if record.request_comment_id == 754 and republished:
            return bridge.ApplicationCompletion("RESUMABLE", "pending-write", 754, job_id=81)
        if record.request_comment_id == 654:
            if non_delivery == "unknown-write":
                return bridge.ApplicationCompletion("INVALID", "unknown-write", 654)
            if history in ("latest-pending", "publication-pending"):
                return bridge.ApplicationCompletion("RESUMABLE", "pending-write", 654, job_id=81)
            if history in ("latest-unknown", "publication-unknown"):
                return bridge.ApplicationCompletion("INVALID", "unknown-write", 654)
            if invalidated:
                digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
                recovery = replace(
                    _qualified_recovery_fixture(continuation_eligible=True),
                    request_comment_id=654,
                    accepted_decision_sha256=digest,
                    document={
                        "failure_evidence": {
                            "unfinished_boundary": "effect-precondition",
                            "mutation_status": "not-complete",
                            "failed_effect_index": 0,
                            "failed_effect_kind": "issue-comment",
                            "failed_effect_sha256": "b" * 64,
                            "completed_effect_indexes": [],
                            "completed_effect_sha256": [],
                            "operation_stage": "BEFORE-WRITE",
                            "write_call_entered": False,
                            "rejection": {
                                "classification": "effect-precondition-unsatisfied",
                                "expected": "fresh native implementation delivery gates",
                            },
                        }
                    },
                )
                witness = application.CompleteNeverCalledWitness(
                    654, 0, digest, ((recovery.run_id, recovery.run_attempt, recovery.artifact_id),)
                )
                frontier_proof = application.RecoveryProofResult(
                    "NOT_APPLIED", "FORMAL_RESULT", witness, "FORMAL_RESULT", 0
                )
                return bridge.ApplicationCompletion(
                    "RESUMABLE",
                    "application-completion-continuation-required",
                    654,
                    recovery_artifact=recovery,
                    accepted_proof=application.AcceptedPostEffectProof(
                        "COMPLETE",
                        "fresh accepted proof",
                        pending_frontier_proof=(
                            None
                            if history
                            in (
                                "publication-invalidated-partial",
                                "publication-invalidated-corrected-partial",
                                "publication-invalidated-stale-republished-partial",
                            )
                            else frontier_proof
                        ),
                    ),
                    accepted_record=record,
                    accepted_decision_sha256=digest,
                )
        return bridge.ApplicationCompletion(
            "RESUMABLE",
            "verification-obligation-pending",
            record.request_comment_id,
            quality_obligation=(
                (None if history == "unknown-write" else prior_obligation)
                if record.request_comment_id == 554
                else obligation
            ),
        )

    monkeypatch.setattr(bridge, "_accepted_application_state", observe_accepted)
    if delivery is None:
        monkeypatch.setattr(
            bridge,
            "_qualified_physical_original_accepted_effects",
            lambda **kw: bridge.parse_effect_batch(
                kw["record"].raw_worker_result, source, authorized_change=change
            ),
        )
        monkeypatch.setattr(bridge, "_complete_workflow_runs", lambda *_a, **_kw: (run,))
        monkeypatch.setattr(
            bridge,
            "qualify_development_dispatch_source",
            lambda *_a, **kw: (
                prior_receipt
                if kw["request_comment_id"] == 554 or history == "replay"
                else correction_receipt
                if kw["request_comment_id"] == 754
                or (kw["request_comment_id"] == 800 and non_delivery != "reused-dispatch")
                else original_receipt
            ),
        )

        def fixture_attempt(
            repo: str,
            credential: str,
            *,
            run_id: int,
            observe_terminal_job: Callable[[bridge.NativeQualityJobTiming], None] | None = None,
            **_kw: object,
        ) -> bridge.NativeQualityAttempt:
            verdict = correction_verdict if run_id == 87 else prior_verdict
            if observe_terminal_job is not None:
                jobs = bridge.github_complete_job_inventory(
                    repo, credential, run_id=run_id, run_attempt=verdict.run_attempt, read=read
                )
                assert jobs is not None
                [job] = jobs
                timing = bridge.native_quality_job_timing(verdict, job)
                if timing is not None:
                    observe_terminal_job(timing)
            return verdict

        monkeypatch.setattr(bridge, "read_native_quality_attempt", fixture_attempt)
        monkeypatch.setattr(bridge, "plan_native_quality_verification", observe)
    else:
        # The same accepted-application witness is also consumed by the abort
        # probe; it must not manufacture a missing Application run or ABORTED.
        monkeypatch.setattr(bridge, "_application_job", lambda *a, **kw: observe_accepted(**kw))
        native_plan = bridge.plan_native_quality_verification

        def native_log_read(_repo: str, _token: str, job_id: int) -> str:
            if job_id in (61, 71, 78):
                return "native_quality_plan=none"
            assert job_id == 89
            return "\n".join(
                [
                    "##[group]Run actual_sha=$(git rev-parse HEAD)",
                    "##[endgroup]",
                    f"quality_repository={repository}",
                    f"quality_target_sha={saved}",
                    f"quality_checkout_sha={saved}",
                    f"quality_definition_sha={saved}",
                    "quality_run_id=90",
                    "quality_run_attempt=1",
                    "##[group]Run astral-sh/setup-uv@v6",
                ]
            )

        monkeypatch.setattr(
            bridge,
            "read_github_artifact_bytes",
            lambda _repo, _token, path: artifacts[int(path.split("/")[-2])],
        )

        def observe_native_plan(*args: Any, **kwargs: Any) -> bridge.NativeQualityObservation:
            nonlocal inside_quality_plan
            inside_quality_plan = True
            try:
                return native_plan(*args, **kwargs, log_read=native_log_read)
            finally:
                inside_quality_plan = False

        monkeypatch.setattr(bridge, "plan_native_quality_verification", observe_native_plan)
    if invalidated:
        monkeypatch.setattr(
            bridge,
            "qualify_implementation_carrier",
            lambda **_kw: SimpleNamespace(
                disposition="QUALIFIED", branch=branch, head_sha=prior_saved
            ),
        )
    completion = bridge.qualify_application_completion(
        repository,
        token,
        source=source,
        current_revision=current_main,
        current_dispatch_request_comment_id=987,
        current_dispatch_issue_number=142,
        phase_a_request_comment_id=989 if phase_a else None,
        read=read,
        now=datetime(2026, 9, 18, 2, 6, tzinfo=UTC),
    )
    if expected == "FAIL_CLOSED":
        assert completion.state in ("INVALID", "AMBIGUOUS"), completion.reason
        assert completion.settled_quality_obligation is None
        assert not completion.settled_development_records
        return
    if expected in ("PENDING", "INDETERMINATE"):
        assert completion.state == "RESUMABLE", completion.reason
        assert completion.settled_quality_obligation is None
        assert completion.quality_observation is not None
        assert completion.quality_observation.outcome == expected
        return
    assert completion.state == expected, completion.reason
    if non_delivery:
        assert completion.settled_quality_obligation == obligation
        assert tuple(
            item.request_comment_id for item in completion.settled_development_records
        ) == (654,)
        assert completion.quality_observation is not None
        assert completion.quality_observation.outcome == ("PASS" if case == "pass" else "FAIL")
        predecessor = bridge.development_predecessor_evidence(completion, current_main)
        assert predecessor is not None
        assert predecessor["request_comment_id"] == 654
        assert predecessor["revision"] == saved
        assert predecessor["workflow_blob"] == current_producer
        assert predecessor["obligation_id"] == obligation.obligation_id
        assert completion.quality_observation.attempts is not None
        assert predecessor["attempts"] == [asdict(completion.quality_observation.attempts[0])]
        if delivery is not None and phase_a:
            from investment_strategy import scheduled_agent_validation_resource as resources

            before = "## Slice 1\n- [ ] 1.1 First\n"
            if delivery == "publication-next":
                before += "\n## Slice 2\n- [ ] 2.1 Next\n"
            after = before.replace("- [ ] 1.1", "- [x] 1.1")
            for module in (bridge, resources):
                monkeypatch.setattr(
                    module,
                    "_content_text_at",
                    lambda *a, **kw: (
                        after
                        if kw["revision"] in (saved, prior_saved) and delivery != "marker"
                        else before
                    ),
                )
                monkeypatch.setattr(
                    module,
                    "_content_sha_at",
                    lambda *a, **kw: (
                        "2" * 40
                        if kw["revision"] in (saved, prior_saved) and delivery != "marker"
                        else "1" * 40
                    ),
                )
            monkeypatch.setattr(resources, "_blob_text", lambda *a: after)
            monkeypatch.setattr(
                bridge,
                "qualify_implementation_carrier",
                lambda **kw: SimpleNamespace(
                    disposition="QUALIFIED", branch=branch, head_sha=saved
                ),
            )
            monkeypatch.setattr(bridge, "openspec_review_revision_applies", lambda *a, **kw: True)
            monkeypatch.setattr(
                bridge, "_native_strict_marker_evidence", lambda *a, **kw: ((91, 1, 92),)
            )
            if delivery == "marker":
                assert bridge.qualify_initial_marker_save(
                    repository,
                    token,
                    request=bridge.MaterializationRequest(
                        138,
                        change,
                        change,
                        branch,
                        saved,
                        "Save first marker",
                        (resources.WorkProductFile(task_path, "2" * 40, "1" * 40),),
                        139,
                    ),
                    source=source,
                    request_comment_id=989,
                    current_revision=current_main,
                    default_branch="main",
                    read=read,
                )
            else:
                monkeypatch.setattr(
                    bridge,
                    "prove_materialization",
                    lambda *a, **kw: SimpleNamespace(
                        disposition="COMPLETE",
                        target=SimpleNamespace(revision=saved, branch=branch, pr_number=139),
                        witness=SimpleNamespace(
                            revision=prior_saved if reviewed else saved,
                            desired_blobs=((task_path, "2" * 40),),
                        ),
                    ),
                )
                kind = (
                    "ready"
                    if delivery in ("publication-final", "reviewed-correction")
                    else "more-implementation-required"
                )
                result = bridge.qualify_initial_implementation_delivery(
                    repository,
                    token,
                    source=source,
                    change=change,
                    revision=saved,
                    result_kind=kind,
                    request_comment_id=989,
                    current_revision=current_main,
                    default_branch="main",
                    read=read,
                )
                assert result is not None
                assert result["marker_request_comment_id"] == (554 if reviewed else 654)
                if reviewed:
                    assert result["marker_revision"] == prior_saved
                assert result["scope_task_ids"] == ["1.1"]
                assert result["revision"] == saved
                assert result["dispatch"] == asdict(current_receipt)
                quality = result["quality"]
                assert isinstance(quality, dict) and quality["request_comment_id"] == 654
        if historical_inventory == "metered":
            assert len(prefix_groups) == (2 if phase_a else 1)
            per_inventory = [
                f"{bridge_inventory_path}?event=issue_comment&per_page=100&page=1",
                *(f"{bridge_inventory_path}?per_page=100&page={page}" for page in range(1, 12)),
            ]
            for dispatch_inventory, quality_inventory, receipts, reads in prefix_groups:
                assert receipts == [654, 800]
                assert {
                    "issues/comments/654",
                    "issues/comments/601",
                    "actions/runs/60/attempts/1/jobs",
                    "actions/artifacts/62",
                    "issues/comments/800",
                    "issues/comments/701",
                    "actions/runs/70/attempts/1/jobs",
                    "actions/runs/70/artifacts?per_page=100",
                }.issubset(reads)
                # Keep distinct Quality before/after reads independent of this history.
                assert sorted(quality_inventory) == sorted(per_inventory * 2)
                assert sorted(dispatch_inventory) == sorted(per_inventory), (
                    f"historical inventory GETs: {len(dispatch_inventory)}; "
                    f"expected {len(per_inventory)} for settled receipts {receipts}"
                )
        return
    if expected == "COMPLETE":
        assert completion.quality_obligation is None
        if history in ("publication-invalidated", "publication-invalidated-stale"):
            assert completion.request_comment_id == 554
            assert completion.quality_observation is not None
            assert completion.quality_observation.outcome == ("PASS" if stale else "CONFLICT")
            assert tuple(
                item.request_comment_id for item in completion.settled_development_records
            ) == (554,)
        elif corrected:
            assert completion.request_comment_id == 754
            assert completion.quality_observation is not None
            assert completion.quality_observation.outcome == "PASS"
            assert tuple(
                item.request_comment_id for item in completion.settled_development_records
            ) == (554, 754)
        else:
            assert completion.request_comment_id == 654
    elif republished:
        if expected == "RESUMABLE":
            assert completion.request_comment_id == 754
            assert completion.quality_obligation is None
            assert completion.job_id == 81
        else:
            assert completion.request_comment_id is None
    elif corrected:
        assert completion.request_comment_id is None
    elif invalidated:
        assert completion.request_comment_id == 654
        assert completion.quality_obligation is None
    elif history in (
        "latest-pending",
        "latest-unknown",
        "publication-pending",
        "publication-unknown",
    ):
        assert completion.request_comment_id == 654
        assert completion.quality_obligation is None
        if history in ("latest-pending", "publication-pending"):
            assert completion.job_id == 81
    elif expected == "RESUMABLE":
        assert completion.quality_obligation == obligation


@pytest.mark.parametrize(
    "prior_evidence",
    [
        "valid",
        "missing",
        "wrong-hash",
        "returned",
        "returned-missing",
        "legacy",
        "legacy-missing-checkpoint",
        "legacy-wrong-scope",
    ],
)
@pytest.mark.parametrize(
    "operation", ["marker", "publish", "wrong-kind", "wrong-head", "fail", "corrected", "pending"]
)
def test_next_slice_requires_bound_prior_native_delivery(
    monkeypatch: pytest.MonkeyPatch, prior_evidence: str, operation: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(monkeypatch, prior_evidence, operation)


def test_reviewed_single_slice_correction_reuses_its_delivered_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(monkeypatch, "finding", "corrected")


def test_reviewed_multi_slice_correction_reuses_last_delivered_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi", "corrected"
    )


@pytest.mark.parametrize("phase_a", [False, True])
def test_reviewed_earlier_slice_correction_preserves_later_markers(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi-earlier", "corrected", reconcile_phase_a=phase_a
    )


def test_reviewed_correction_rejects_finding_outside_approved_task_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-wrong-scope", "corrected"
    )


@pytest.mark.parametrize("phase_a", [False, True])
def test_reviewed_correction_publication_preserves_accepted_owner(
    monkeypatch: pytest.MonkeyPatch, phase_a: bool
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding", "corrected", reconcile_phase_a=phase_a
    )


@pytest.mark.parametrize("prior_evidence", ["finding", "finding-multi-earlier"])
@pytest.mark.parametrize(
    "operation", ["evidence-only", "evidence-only-fail", "evidence-only-owned"]
)
def test_reviewed_same_head_supplements_evidence_without_another_save(
    monkeypatch: pytest.MonkeyPatch, prior_evidence: str, operation: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(monkeypatch, prior_evidence, operation)


def test_repeated_finding_after_earlier_slice_delivery_keeps_original_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi-earlier", "corrected", repeat_finding=True
    )


@pytest.mark.parametrize(
    "explanation",
    [
        "F1: Slice 1.1 needs correction; reference task 9.9 is incidental.",
        "F1: 任務 1.1 需要修正，版本 9.9 並非任務範圍。",
    ],
)
def test_reviewed_structured_scope_is_independent_of_finding_prose(
    monkeypatch: pytest.MonkeyPatch, explanation: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi-earlier", "corrected", finding_explanation=explanation
    )


def test_reviewed_structured_scope_must_match_original_accepted_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi-earlier", "corrected", scope_conflict=True
    )


def test_reviewed_missing_structured_scope_does_not_default_to_only_slice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding",
        "corrected",
        omit_scope=True,
        finding_explanation="F1: Scope absent.",
    )


@pytest.mark.parametrize("operation", ["corrected", "evidence-only"])
def test_reviewed_affected_groups_deliver_first_group_before_ready(
    monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch, "finding-multi-earlier", operation, affected_groups=True
    )


@pytest.mark.parametrize("operation", ["corrected", "evidence-only", "evidence-only-owned"])
@pytest.mark.parametrize("invalid_binding", [False, True])
def test_reviewed_affected_groups_continue_after_first_formal_delivery(
    monkeypatch: pytest.MonkeyPatch, operation: str, invalid_binding: bool
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi",
        operation,
        affected_groups=True,
        continued_correction=True,
        invalid_binding=invalid_binding,
    )


@pytest.mark.parametrize("wrapper", ["standard", "guarded"])
@pytest.mark.parametrize("case", ["valid", "missing", "unknown", "mixed", "stale"])
def test_native_review_scope_is_qualified_before_application(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi",
        "evidence-only",
        affected_groups=True,
        review_ingress=wrapper,
        review_case=case,
    )


@pytest.mark.parametrize("invalid_binding", [False, True])
def test_later_independent_review_does_not_inherit_previous_round_completion(
    monkeypatch: pytest.MonkeyPatch, invalid_binding: bool
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi",
        "evidence-only",
        affected_groups=True,
        continued_correction=True,
        invalid_binding=invalid_binding,
        later_round=True,
    )


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "missing",
        "wrong-digest",
        "wrong-head",
        "wrong-plan",
        "unknown",
        "duplicate",
        "missing-original",
    ],
)
def test_historical_unmapped_finding_uses_only_exact_lead_clarification(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case=case,
    )


@pytest.mark.parametrize("wrapper", ["guarded", "direct"])
@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "missing",
        "wrong-digest",
        "wrong-head",
        "wrong-plan",
        "unknown",
        "duplicate",
        "missing-original",
    ],
)
def test_native_lead_scope_clarification_is_qualified_before_application(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case=case,
        clarification_ingress=wrapper,
    )


@pytest.mark.parametrize("operation", ["corrected", "evidence-only"])
@pytest.mark.parametrize("continued", [False, True])
@pytest.mark.parametrize("blocked_case", ["valid", "missing-source"])
def test_review_blocked_before_finding_preserves_scoped_delivery(
    monkeypatch: pytest.MonkeyPatch, operation: str, continued: bool, blocked_case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi" if continued else "finding-multi-earlier",
        operation,
        affected_groups=True,
        continued_correction=continued,
        review_blocked=blocked_case,
    )


@pytest.mark.parametrize("wrapper", ["standard", "guarded"])
@pytest.mark.parametrize(
    "blocked_case", ["valid", "missing-source", "wrong-evidence", "duplicate-owner"]
)
def test_review_blocked_predecessor_is_qualified_before_finding_accept(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, blocked_case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi",
        "evidence-only",
        affected_groups=True,
        review_ingress=wrapper,
        review_blocked=blocked_case,
    )


@pytest.mark.parametrize("wrapper", ["guarded", "direct"])
@pytest.mark.parametrize("blocked_case", ["valid", "missing-source"])
def test_review_blocked_before_historical_clarification_accept(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, blocked_case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case="valid",
        clarification_ingress=wrapper,
        review_blocked=blocked_case,
    )


@pytest.mark.parametrize("blocked_case", ["valid", "missing-source"])
def test_review_blocked_before_historical_clarification_delivery(
    monkeypatch: pytest.MonkeyPatch, blocked_case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case="valid",
        review_blocked=blocked_case,
    )


@pytest.mark.parametrize("continued", [False, True])
@pytest.mark.parametrize("operation", ["corrected", "evidence-only"])
@pytest.mark.parametrize("waits", [("blocked",), ("blocked", "blocked")])
def test_native_correction_keeps_scope_across_executor_non_delivery(
    monkeypatch: pytest.MonkeyPatch, continued: bool, operation: str, waits: tuple[str, ...]
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi" if continued else "finding-multi-earlier",
        operation,
        affected_groups=True,
        continued_correction=continued,
        non_delivery=waits,
    )


@pytest.mark.parametrize(
    "case", ["missing-source", "wrong-evidence", "duplicate-owner", "wrong-revision", "effect"]
)
def test_native_correction_rejects_unqualified_non_delivery(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        affected_groups=True,
        non_delivery=("blocked",),
        non_delivery_case=case,
    )


def test_native_correction_keeps_unsettled_non_delivery_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi",
        "evidence-only-owned",
        affected_groups=True,
        continued_correction=True,
        non_delivery=("blocked",),
    )


@pytest.mark.parametrize("wrapper", ["guarded", "direct"])
@pytest.mark.parametrize("waits", [("blocked",), ("human-decision-required", "blocked")])
@pytest.mark.parametrize("case", ["valid", "missing", "wrong-digest"])
def test_historical_scope_clarification_survives_lead_non_delivery(
    monkeypatch: pytest.MonkeyPatch, wrapper: str, waits: tuple[str, ...], case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case=case,
        clarification_ingress=wrapper,
        non_delivery=waits,
    )


@pytest.mark.parametrize("wrapper", ["guarded", "direct"])
def test_historical_scope_clarification_rejects_unqualified_lead_wait(
    monkeypatch: pytest.MonkeyPatch, wrapper: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case="valid",
        clarification_ingress=wrapper,
        non_delivery=("human-decision-required",),
        non_delivery_case="missing-source",
    )


@pytest.mark.parametrize("waits", [("blocked",), ("human-decision-required", "blocked")])
@pytest.mark.parametrize("case", ["valid", "missing-source"])
def test_historical_scope_delivery_after_qualified_lead_wait(
    monkeypatch: pytest.MonkeyPatch, waits: tuple[str, ...], case: str
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case="valid",
        non_delivery=waits,
        non_delivery_case=case,
    )


@pytest.mark.parametrize("continued", [False, True])
@pytest.mark.parametrize("waits", [("blocked",), ("blocked", "blocked")])
def test_native_correction_requalifies_dispatch_and_phase_a(
    monkeypatch: pytest.MonkeyPatch, continued: bool, waits: tuple[str, ...]
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi" if continued else "finding-multi-earlier",
        "evidence-only",
        affected_groups=True,
        continued_correction=continued,
        non_delivery=waits,
        native_dispatch=True,
    )


@pytest.mark.parametrize("waits", [("blocked",), ("human-decision-required", "blocked")])
def test_historical_clarification_requalifies_dispatch_and_phase_a(
    monkeypatch: pytest.MonkeyPatch, waits: tuple[str, ...]
) -> None:
    _assert_next_slice_requires_bound_prior_native_delivery(
        monkeypatch,
        "finding-multi-earlier",
        "evidence-only",
        omit_scope=True,
        clarification_case="valid",
        non_delivery=waits,
        native_dispatch=True,
    )


def _assert_next_slice_requires_bound_prior_native_delivery(
    monkeypatch: pytest.MonkeyPatch,
    prior_evidence: str,
    operation: str,
    *,
    reconcile_phase_a: bool | None = None,
    repeat_finding: bool = False,
    finding_explanation: str | None = None,
    scope_conflict: bool = False,
    omit_scope: bool = False,
    affected_groups: bool = False,
    continued_correction: bool = False,
    invalid_binding: bool = False,
    review_ingress: str | None = None,
    review_case: str = "valid",
    later_round: bool = False,
    clarification_case: str | None = None,
    clarification_ingress: str | None = None,
    review_blocked: str | None = None,
    non_delivery: tuple[str, ...] = (),
    non_delivery_case: str = "valid",
    native_dispatch: bool = False,
) -> None:
    from investment_strategy import scheduled_agent_validation_resource as resources

    repository = "royhsu-work/investment-strategy"
    token = "token"  # noqa: S105 - synthetic test credential
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "native-next-slice"
    branch = f"agent/{change}"
    prior_head = "d" * 40
    prior_marker_base = "a" * 40
    prior_marker_preimage = "6" * 40
    evidence_only = operation.startswith("evidence-only")
    head = prior_head if evidence_only else "b" * 40
    current_marker_base = "c" * 40
    earlier_finding = prior_evidence == "finding-multi-earlier"
    multi_finding = earlier_finding or prior_evidence == "finding-multi"
    finding_correction = multi_finding or prior_evidence in ("finding", "finding-wrong-scope")
    prior_task = "2.1" if multi_finding else "1.1"
    target_task = "1.1" if earlier_finding else prior_task
    first_head, first_base, first_preimage = "11" * 20, "12" * 20, "13" * 20
    prior_result_kind = "ready" if finding_correction else "more-implementation-required"
    marker_head = "e" * 40 if operation == "corrected" else head
    if finding_correction:
        marker_head = prior_head
    publishing = operation != "marker"
    task_blob, candidate_blob = "1" * 40, "2" * 40
    path = f"openspec/changes/{change}/tasks.md"
    task_text = "## Slice 1\n- [x] 1.1 First\n\n## Slice 2\n- [ ] 2.1 Next\n"
    candidate = task_text.replace("- [ ] 2.1", "- [x] 2.1")
    if finding_correction:
        if not multi_finding:
            candidate = "## Slice 1\n- [x] 1.1 First\n"
        task_text = candidate
        candidate_blob = task_blob
    review = _formal_frontier_comment(
        10,
        action="review-openspec",
        role="reviewer",
        result="pass",
        successor="Executor / implement-change",
        request_id=9,
        change=change,
    )
    review["body"] = cast(str, review["body"]).replace("ACTION_RESULT", "REVIEW_RESULT", 1)
    marker_request = _effect_request_comment(
        comment_id=30,
        created_at="2026-09-18T02:00:03Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change=change,
    )
    marker_request["user"] = {"login": "royhsu-work"}
    marker_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
    marker_request["updated_at"] = marker_request["created_at"]
    marker_lines = cast(str, marker_request["body"]).splitlines()
    marker_worker = json.loads(
        base64.b64decode(marker_lines[2].removeprefix("Worker-Result-B64: "))
    )
    marker_payload = {
        "operation": "application-materialize",
        "issue_number": source.issue_number,
        "expected_change": change,
        "change": change,
        "pr_number": 139,
        "branch": branch,
        "base_sha": prior_marker_base,
        "message": "Save first verified markers",
        "files": [{"path": path, "expected_sha": prior_marker_preimage, "blob_sha": task_blob}],
    }
    marker_worker["requested_effects"] = [
        {"kind": "github-mutation", "payload_json": json.dumps(marker_payload)}
    ]
    marker_encoded = base64.b64encode(json.dumps(marker_worker).encode()).decode()
    marker_request["body"] = "\n".join(
        (marker_lines[0], marker_lines[1], f"Worker-Result-B64: {marker_encoded}")
    )
    marker_accepted = _application_decision_comment(marker_request, comment_id=40)
    marker_accepted["created_at"] = "2026-09-18T02:00:04Z"
    marker_accepted["updated_at"] = marker_accepted["created_at"]
    marker_digest = hashlib.sha256(cast(str, marker_accepted["body"]).encode()).hexdigest()
    prior_request = _effect_request_comment(
        comment_id=70,
        created_at="2026-09-18T02:00:06Z",
        action=source.action,
        role=source.role,
        result_kind=prior_result_kind,
        change=change,
    )
    prior_request["user"] = {"login": "royhsu-work"}
    prior_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
    prior_request["updated_at"] = prior_request["created_at"]
    evidence = {
        "scope_task_ids": [prior_task],
        "revision": prior_head,
        "pr_number": 139,
        "branch": branch,
        "reviewed_revision": REVISION,
        "review_comment_id": 10,
        "marker_request_comment_id": 30,
        "marker_accepted_decision_sha256": marker_digest,
        "marker_revision": prior_head,
        "marker_blob": task_blob,
        "quality": {
            "request_comment_id": 30,
            "accepted_decision_sha256": marker_digest,
            "revision": prior_head,
            "branch": branch,
            "workflow_blob": "4" * 40,
            "obligation_id": "5" * 64,
            "authorization_revision": REVISION,
            "attempts": [
                {
                    "run_id": 43,
                    "run_attempt": 1,
                    "outcome": "PASS",
                    "job_id": 44,
                    "checkout_revision": prior_head,
                    "definition_revision": prior_head,
                    "source_comment_id": None,
                }
            ],
        },
        "strict": [[41, 1, 42]],
        "dispatch": {
            "dispatch_request_comment_id": 50,
            "run_id": 51,
            "run_attempt": 1,
            "job_id": 52,
            "artifact_id": 53,
            "artifact_digest": "sha256:" + "1" * 64,
            "authorization_revision": REVISION,
        },
        "result_kind": prior_result_kind,
    }
    original_body = cast(str, prior_request["body"])
    lines = original_body.splitlines()
    worker = json.loads(base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")))
    legacy = prior_evidence.startswith("legacy")
    checkpoint_body = "\n".join(
        (
            "SLICE_CHECKPOINT",
            "Workflow: #138",
            f"Change: {change}",
            "Action: implement-change",
            "Role: executor",
            "Completed-Tasks: 1.1",
            f"Revision: {prior_marker_base}",
            "Application-Correlation: pending-application-binding",
            "Gate-Evidence: historical accepted candidate verifier",
            "Remaining-Approved-Boundary: Slice 2",
        )
    )
    if legacy:
        worker["requested_effects"] = [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(marker_payload),
            },
            {
                "kind": "issue-comment",
                "payload_json": json.dumps({"issue_number": 138, "body": checkpoint_body}),
            },
        ]
        original_body = "\n".join(
            (
                lines[0],
                lines[1],
                f"Worker-Result-B64: {base64.b64encode(json.dumps(worker).encode()).decode()}",
            )
        )
        prior_request["body"] = original_body
    elif prior_evidence not in ("missing", "returned-missing"):
        worker["_native_implementation_delivery"] = evidence
    encoded = base64.b64encode(json.dumps(worker).encode()).decode()
    projected_request = {
        **prior_request,
        "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {encoded}")),
    }
    accepted = _application_decision_comment(projected_request, comment_id=80)
    accepted["body"] = cast(str, accepted["body"]).replace(
        hashlib.sha256(cast(str, projected_request["body"]).encode()).hexdigest(),
        hashlib.sha256(original_body.encode()).hexdigest(),
    )
    accepted["created_at"] = "2026-09-18T02:00:07Z"
    accepted["updated_at"] = accepted["created_at"]
    delivered = _formal_frontier_comment(
        100,
        action=source.action,
        role=source.role,
        result=prior_result_kind,
        successor=(
            "Reviewer / review-implementation"
            if finding_correction
            else "Executor / implement-change"
        ),
        request_id=70,
        change=change,
    )
    evidence_digest = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if prior_evidence == "wrong-hash":
        evidence_digest = "0" * 64
    delivered["body"] = (
        cast(str, delivered["body"]).replace(
            f"\nRevision: {REVISION}\n", f"\nRevision: {prior_head}\n"
        )
        + f"\nEvidence: native-delivery:{evidence_digest}"
    )
    delivered["updated_at"] = delivered["created_at"]
    comments: tuple[dict[str, object], ...] = (review, marker_accepted, accepted, delivered)
    if legacy:
        correlation = (
            f"application:70:138:{change}:executor:implement-change:"
            f"more-implementation-required:{REVISION}"
        )
        observed_checkpoint = {
            **delivered,
            "id": 90,
            "created_at": "2026-09-18T02:00:09Z",
            "updated_at": "2026-09-18T02:00:09Z",
            "body": checkpoint_body.replace(
                f"Revision: {prior_marker_base}", f"Revision: {prior_head}"
            ).replace("pending-application-binding", correlation),
        }
        if prior_evidence == "legacy-wrong-scope":
            observed_checkpoint["body"] = cast(str, observed_checkpoint["body"]).replace(
                "Completed-Tasks: 1.1", "Completed-Tasks: 2.1"
            )
        delivered["body"] = cast(str, delivered["body"]).split("\nEvidence:", 1)[0]
        comments = (review, accepted, delivered)
        if prior_evidence != "legacy-missing-checkpoint":
            comments = (review, accepted, observed_checkpoint, delivered)
    transitions: list[tuple[int, str, str | None]] = [
        (10, "review-openspec", "implement-change"),
        (100, source.action, "review-implementation" if finding_correction else source.action),
    ]
    older_requests: dict[str, dict[str, object]] = {}
    if multi_finding:
        # Earlier completion has its own accepted marker, bytes and formal event.
        review["created_at"] = "2026-09-18T01:59:01Z"
        older_marker = {**marker_request, "id": 11, "created_at": "2026-09-18T01:59:03Z"}
        older_marker["updated_at"] = older_marker["created_at"]
        older_payload = {
            **marker_payload,
            "base_sha": first_base,
            "files": [
                {"path": path, "expected_sha": first_preimage, "blob_sha": prior_marker_preimage}
            ],
        }
        older_worker = {
            **marker_worker,
            "requested_effects": [
                {"kind": "github-mutation", "payload_json": json.dumps(older_payload)}
            ],
        }
        older_encoded = base64.b64encode(json.dumps(older_worker).encode()).decode()
        older_marker["body"] = "\n".join(
            (marker_lines[0], marker_lines[1], f"Worker-Result-B64: {older_encoded}")
        )
        older_marker_accepted = _application_decision_comment(older_marker, comment_id=12)
        older_marker_accepted["created_at"] = "2026-09-18T01:59:04Z"
        older_marker_accepted["updated_at"] = older_marker_accepted["created_at"]
        older_digest = hashlib.sha256(cast(str, older_marker_accepted["body"]).encode()).hexdigest()
        older_request = {**prior_request, "id": 13, "created_at": "2026-09-18T01:59:06Z"}
        older_request["updated_at"] = older_request["created_at"]
        older_original = json.loads(base64.b64decode(lines[2].removeprefix("Worker-Result-B64: ")))
        older_original["result_kind"] = "more-implementation-required"
        older_encoded = base64.b64encode(json.dumps(older_original).encode()).decode()
        older_request["body"] = "\n".join(
            (lines[0], lines[1], f"Worker-Result-B64: {older_encoded}")
        )
        older_quality = cast(dict[str, object], evidence["quality"])
        older_attempts = cast(list[dict[str, object]], older_quality["attempts"])
        older_evidence = {
            **evidence,
            "scope_task_ids": ["1.1"],
            "revision": first_head,
            "marker_request_comment_id": 11,
            "marker_accepted_decision_sha256": older_digest,
            "marker_revision": first_head,
            "marker_blob": prior_marker_preimage,
            "quality": {
                **older_quality,
                "request_comment_id": 11,
                "accepted_decision_sha256": older_digest,
                "revision": first_head,
                "attempts": [
                    {
                        **older_attempts[0],
                        "run_id": 31,
                        "job_id": 32,
                        "checkout_revision": first_head,
                        "definition_revision": first_head,
                    }
                ],
            },
            "strict": [[33, 1, 34]],
            "dispatch": {
                "dispatch_request_comment_id": 15,
                "run_id": 16,
                "run_attempt": 1,
                "job_id": 17,
                "artifact_id": 18,
                "artifact_digest": "sha256:" + "2" * 64,
                "authorization_revision": REVISION,
            },
            "result_kind": "more-implementation-required",
        }
        older_projected = {**older_original, "_native_implementation_delivery": older_evidence}
        older_encoded = base64.b64encode(json.dumps(older_projected).encode()).decode()
        older_projection = {
            **older_request,
            "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {older_encoded}")),
        }
        older_accepted = _application_decision_comment(older_projection, comment_id=14)
        older_accepted["body"] = cast(str, older_accepted["body"]).replace(
            hashlib.sha256(cast(str, older_projection["body"]).encode()).hexdigest(),
            hashlib.sha256(cast(str, older_request["body"]).encode()).hexdigest(),
        )
        older_accepted["created_at"] = "2026-09-18T01:59:07Z"
        older_accepted["updated_at"] = older_accepted["created_at"]
        older_delivered = _formal_frontier_comment(
            20,
            action=source.action,
            role=source.role,
            result="more-implementation-required",
            successor="Executor / implement-change",
            request_id=13,
            change=change,
        )
        older_evidence_digest = hashlib.sha256(
            json.dumps(older_evidence, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        older_delivered["body"] = (
            cast(str, older_delivered["body"]).replace(
                f"\nRevision: {REVISION}\n", f"\nRevision: {first_head}\n"
            )
            + f"\nEvidence: native-delivery:{older_evidence_digest}"
        )
        older_delivered["created_at"] = "2026-09-18T01:59:10Z"
        older_delivered["updated_at"] = older_delivered["created_at"]
        comments = (review, older_marker_accepted, older_accepted, older_delivered, *comments[1:])
        transitions.insert(1, (20, source.action, source.action))
        older_requests = {"issues/comments/11": older_marker, "issues/comments/13": older_request}
    if review_blocked is not None:
        assert finding_correction
        blocked_request = _effect_request_comment(
            comment_id=110,
            created_at="2026-09-18T02:00:11Z",
            action="review-implementation",
            role="reviewer",
            result_kind="blocked",
            change=change,
        )
        blocked_request["user"] = {"login": "royhsu-work"}
        blocked_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
        blocked_request["updated_at"] = blocked_request["created_at"]
        blocked_accepted = _application_decision_comment(blocked_request, comment_id=115)
        blocked_accepted["created_at"] = "2026-09-18T02:00:11Z"
        blocked_accepted["updated_at"] = blocked_accepted["created_at"]
        blocked = _formal_frontier_comment(
            120,
            action="review-implementation",
            role="reviewer",
            result="blocked",
            successor="Reviewer / review-implementation",
            request_id=110,
            change=change,
        )
        blocked["body"] = (
            cast(str, blocked["body"]).replace("ACTION_RESULT", "REVIEW_RESULT", 1)
            + "\nEvidence: same semantic payload"
        )
        if review_blocked == "wrong-evidence":
            blocked["body"] = cast(str, blocked["body"]).replace(
                "same semantic payload", "contradictory semantic evidence"
            )
        blocked["updated_at"] = blocked["created_at"]
        comments = (*comments, blocked_accepted)
        if review_blocked == "duplicate-owner":
            comments = (*comments, {**blocked_accepted, "id": 116})
        comments = (*comments, blocked)
        transitions.append((120, "review-implementation", "review-implementation"))
        older_requests["issues/comments/110"] = (
            {} if review_blocked == "missing-source" else blocked_request
        )
    finding_request = _effect_request_comment(
        comment_id=130,
        created_at="2026-09-18T02:00:12Z",
        action="review-implementation",
        role="reviewer",
        result_kind="findings",
        change=change,
    )
    if finding_correction:
        finding_request["user"] = {"login": "royhsu-work"}
        finding_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
        finding_request["updated_at"] = finding_request["created_at"]
        finding_lines = cast(str, finding_request["body"]).splitlines()
        finding_worker = json.loads(
            base64.b64decode(finding_lines[2].removeprefix("Worker-Result-B64: "))
        )
        finding_worker["evidence_ref"] = f"https://github.com/{repository}/commit/{prior_head}"
        task_id = "9.9" if prior_evidence == "finding-wrong-scope" else target_task
        finding_content = (
            f"F1: approved task {task_id} lacks verification evidence."
            if evidence_only
            else f"F1: approved task {task_id} requires content correction."
        )
        if finding_explanation is not None:
            finding_content = finding_explanation
        finding_worker["result_content"] = finding_content
        if affected_groups:
            finding_worker["reviewed_task_ids"] = ["2.1", "1.1"]
        elif not omit_scope:
            finding_worker["reviewed_task_ids"] = ["2.1"] if scope_conflict else [task_id]
        finding_encoded = base64.b64encode(json.dumps(finding_worker).encode()).decode()
        finding_request["body"] = "\n".join(
            (finding_lines[0], finding_lines[1], f"Worker-Result-B64: {finding_encoded}")
        )
        finding_accepted = _application_decision_comment(finding_request, comment_id=135)
        if scope_conflict:
            projected_worker = {**finding_worker, "reviewed_task_ids": [task_id]}
            encoded_projection = base64.b64encode(json.dumps(projected_worker).encode()).decode()
            finding_projection = {
                **finding_request,
                "body": "\n".join(
                    (finding_lines[0], finding_lines[1], f"Worker-Result-B64: {encoded_projection}")
                ),
            }
            finding_accepted = _application_decision_comment(finding_projection, comment_id=135)
            finding_accepted["body"] = cast(str, finding_accepted["body"]).replace(
                hashlib.sha256(cast(str, finding_projection["body"]).encode()).hexdigest(),
                hashlib.sha256(cast(str, finding_request["body"]).encode()).hexdigest(),
            )
        finding_accepted["created_at"] = "2026-09-18T02:00:13Z"
        finding_accepted["updated_at"] = finding_accepted["created_at"]
        finding = _formal_frontier_comment(
            140,
            action="review-implementation",
            role="reviewer",
            result="findings",
            successor="Executor / implement-change",
            request_id=130,
            change=change,
        )
        finding["body"] = (
            cast(str, finding["body"])
            .replace("ACTION_RESULT", "REVIEW_RESULT", 1)
            .replace(f"\nRevision: {REVISION}\n", f"\nRevision: {prior_head}\n")
            + f"\nEvidence: {finding_content}"
        )
        finding["updated_at"] = finding["created_at"]
        comments = (*comments, finding_accepted, finding)
        transitions.append((140, "review-implementation", source.action))
    if clarification_case is not None:
        clarification: dict[str, object] = {
            "finding_application_correlation": (
                f"application:130:138:{change}:reviewer:review-implementation:findings:{REVISION}"
            ),
            "finding_accepted_decision_sha256": hashlib.sha256(
                cast(str, finding_accepted["body"]).encode()
            ).hexdigest(),
            "finding_revision": prior_head,
            "task_plan_blob": task_blob,
            "reviewed_task_ids": ["2.1", "1.1"],
        }
        if clarification_case == "wrong-digest":
            clarification["finding_accepted_decision_sha256"] = "0" * 64
        elif clarification_case == "wrong-head":
            clarification["finding_revision"] = first_head
        elif clarification_case == "wrong-plan":
            clarification["task_plan_blob"] = prior_marker_preimage
        elif clarification_case == "unknown":
            clarification["reviewed_task_ids"] = ["1.1", "9.9"]
        elif clarification_case == "duplicate":
            clarification["reviewed_task_ids"] = ["1.1", "1.1"]
        coordination = (
            (
                155,
                165,
                180,
                "16",
                "executor",
                "implement-change",
                "spec-blocker",
                "Lead / resolve-question",
                "Historical accepted finding requires scope clarification.",
            ),
            (
                190,
                195,
                210,
                "19",
                "lead",
                "resolve-question",
                "ready",
                "Executor / implement-change",
                "Original finding clarified without plan mutation.",
            ),
        )
        for entry in coordination:
            request_id, decision_id, formal_id, stamp, role, action, kind, successor, prose = entry
            coordination_request = _effect_request_comment(
                comment_id=request_id,
                created_at=f"2026-09-18T02:00:{stamp}Z",
                action=action,
                role=role,
                result_kind=kind,
                change=change,
            )
            coordination_request["user"] = {"login": "royhsu-work"}
            coordination_request["issue_url"] = (
                f"https://api.github.com/repos/{repository}/issues/140"
            )
            coordination_request["updated_at"] = coordination_request["created_at"]
            request_lines = cast(str, coordination_request["body"]).splitlines()
            coordination_worker = json.loads(
                base64.b64decode(request_lines[2].removeprefix("Worker-Result-B64: "))
            )
            coordination_worker["result_content"] = prose
            if role == "lead" and clarification_case != "missing":
                coordination_worker["finding_scope_clarification"] = clarification
            coordination_encoded = base64.b64encode(
                json.dumps(coordination_worker).encode()
            ).decode()
            coordination_request["body"] = "\n".join(
                (request_lines[0], request_lines[1], f"Worker-Result-B64: {coordination_encoded}")
            )
            coordination_accepted = _application_decision_comment(
                coordination_request, comment_id=decision_id
            )
            coordination_accepted["created_at"] = f"2026-09-18T02:00:{int(stamp) + 1:02d}Z"
            coordination_accepted["updated_at"] = coordination_accepted["created_at"]
            coordination_formal = _formal_frontier_comment(
                formal_id,
                action=action,
                role=role,
                result=kind,
                successor=successor,
                request_id=request_id,
                change=change,
            )
            coordination_formal["body"] = (
                cast(str, coordination_formal["body"]) + f"\nEvidence: {prose}"
            )
            coordination_formal["updated_at"] = coordination_formal["created_at"]
            comments = (*comments, coordination_accepted, coordination_formal)
            transitions.append((formal_id, action, successor.split(" / ")[1]))
            older_requests[f"issues/comments/{request_id}"] = coordination_request
    if repeat_finding or continued_correction:
        # The first correction was delivered at the reviewed head.
        assert earlier_finding or continued_correction
        repeated_kind = "ready"
        repeated_successor = "Reviewer / review-implementation"
        if continued_correction:
            repeated_kind = "more-implementation-required"
            repeated_successor = "Executor / implement-change"
        repeated_evidence = {
            **older_evidence,
            "revision": prior_head,
            "current_task_blob": task_blob,
            "quality": evidence["quality"],
            "strict": evidence["strict"],
            "dispatch": {
                "dispatch_request_comment_id": 151,
                "run_id": 152,
                "run_attempt": 1,
                "job_id": 153,
                "artifact_id": 154,
                "artifact_digest": "sha256:" + "3" * 64,
                "authorization_revision": REVISION,
            },
            "result_kind": repeated_kind,
        }
        if continued_correction:
            finding_body = cast(str, finding_accepted["body"])
            origin_digest = hashlib.sha256(finding_body.encode()).hexdigest()
            if invalid_binding:
                origin_digest = "0" * 64
            repeated_evidence.update(
                {
                    "finding_application_correlation": (
                        f"application:130:138:{change}:reviewer:review-implementation:"
                        f"findings:{REVISION}"
                    ),
                    "finding_accepted_decision_sha256": origin_digest,
                    "finding_revision": prior_head,
                }
            )
        repeated_request = {
            **prior_request,
            "id": 155,
            "created_at": "2026-09-18T02:00:16Z",
            "updated_at": "2026-09-18T02:00:16Z",
        }
        repeated_original = json.loads(
            base64.b64decode(lines[2].removeprefix("Worker-Result-B64: "))
        )
        repeated_original["result_kind"] = repeated_kind
        original_encoded = base64.b64encode(json.dumps(repeated_original).encode()).decode()
        repeated_request["body"] = "\n".join(
            (lines[0], lines[1], f"Worker-Result-B64: {original_encoded}")
        )
        repeated_worker = {
            **repeated_original,
            "_native_implementation_delivery": repeated_evidence,
        }
        repeated_encoded = base64.b64encode(json.dumps(repeated_worker).encode()).decode()
        repeated_projection = {
            **repeated_request,
            "body": "\n".join(
                (
                    lines[0],
                    lines[1],
                    f"Worker-Result-B64: {repeated_encoded}",
                )
            ),
        }
        repeated_accepted = _application_decision_comment(repeated_projection, comment_id=165)
        repeated_accepted["body"] = cast(str, repeated_accepted["body"]).replace(
            hashlib.sha256(cast(str, repeated_projection["body"]).encode()).hexdigest(),
            hashlib.sha256(cast(str, repeated_request["body"]).encode()).hexdigest(),
        )
        repeated_accepted["created_at"] = "2026-09-18T02:00:17Z"
        repeated_accepted["updated_at"] = repeated_accepted["created_at"]
        repeated_delivery = _formal_frontier_comment(
            180,
            action=source.action,
            role=source.role,
            result=repeated_kind,
            successor=repeated_successor,
            request_id=155,
            change=change,
        )
        repeated_digest = hashlib.sha256(
            json.dumps(repeated_evidence, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        repeated_delivery["body"] = (
            cast(str, repeated_delivery["body"]).replace(
                f"\nRevision: {REVISION}\n", f"\nRevision: {prior_head}\n"
            )
            + f"\nEvidence: native-delivery:{repeated_digest}"
        )
        repeated_delivery["updated_at"] = repeated_delivery["created_at"]
        if continued_correction:
            comments = (*comments, repeated_accepted, repeated_delivery)
            transitions.append((180, source.action, source.action))
            older_requests["issues/comments/155"] = repeated_request
            if later_round:
                # Complete the first review round with S2 READY. The next
                # independently accepted finding is a new S1 occurrence.
                final_evidence = {
                    **repeated_evidence,
                    **evidence,
                    "current_task_blob": task_blob,
                    "dispatch": {
                        "dispatch_request_comment_id": 181,
                        "run_id": 182,
                        "run_attempt": 1,
                        "job_id": 183,
                        "artifact_id": 184,
                        "artifact_digest": "sha256:" + "4" * 64,
                        "authorization_revision": REVISION,
                    },
                }
                final_request = {
                    **prior_request,
                    "id": 190,
                    "created_at": "2026-09-18T02:00:19Z",
                    "updated_at": "2026-09-18T02:00:19Z",
                }
                final_encoded = base64.b64encode(
                    json.dumps(
                        {**worker, "_native_implementation_delivery": final_evidence}
                    ).encode()
                ).decode()
                final_projection = {
                    **final_request,
                    "body": "\n".join((lines[0], lines[1], f"Worker-Result-B64: {final_encoded}")),
                }
                final_accepted = _application_decision_comment(final_projection, comment_id=195)
                final_accepted["body"] = cast(str, final_accepted["body"]).replace(
                    hashlib.sha256(cast(str, final_projection["body"]).encode()).hexdigest(),
                    hashlib.sha256(cast(str, final_request["body"]).encode()).hexdigest(),
                )
                final_accepted["created_at"] = "2026-09-18T02:00:20Z"
                final_accepted["updated_at"] = final_accepted["created_at"]
                final_delivery = _formal_frontier_comment(
                    210,
                    action=source.action,
                    role=source.role,
                    result="ready",
                    successor="Reviewer / review-implementation",
                    request_id=190,
                    change=change,
                )
                final_digest = hashlib.sha256(
                    json.dumps(final_evidence, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                final_delivery["body"] = (
                    cast(str, final_delivery["body"]).replace(
                        f"\nRevision: {REVISION}\n", f"\nRevision: {prior_head}\n"
                    )
                    + f"\nEvidence: native-delivery:{final_digest}"
                )
                final_delivery["updated_at"] = final_delivery["created_at"]
                new_worker = {**finding_worker, "reviewed_task_ids": ["1.1"]}
                new_encoded = base64.b64encode(json.dumps(new_worker).encode()).decode()
                new_request = {
                    **finding_request,
                    "id": 230,
                    "created_at": "2026-09-18T02:00:23Z",
                    "updated_at": "2026-09-18T02:00:23Z",
                    "body": "\n".join(
                        (finding_lines[0], finding_lines[1], f"Worker-Result-B64: {new_encoded}")
                    ),
                }
                new_accepted = _application_decision_comment(new_request, comment_id=235)
                new_accepted["created_at"] = "2026-09-18T02:00:24Z"
                new_accepted["updated_at"] = new_accepted["created_at"]
                new_finding = {
                    **finding,
                    "id": 250,
                    "created_at": "2026-09-18T02:00:25Z",
                    "updated_at": "2026-09-18T02:00:25Z",
                    "body": cast(str, finding["body"]).replace(
                        "application:130:", "application:230:"
                    ),
                }
                comments = (*comments, final_accepted, final_delivery, new_accepted, new_finding)
                transitions.extend(
                    [
                        (210, source.action, "review-implementation"),
                        (250, "review-implementation", source.action),
                    ]
                )
                older_requests.update(
                    {
                        "issues/comments/190": final_request,
                        "issues/comments/230": new_request,
                    }
                )
        else:
            second_finding_request = {
                **finding_request,
                "id": 210,
                "created_at": "2026-09-18T02:00:20Z",
                "updated_at": "2026-09-18T02:00:20Z",
            }
            second_finding_accepted = _application_decision_comment(
                second_finding_request, comment_id=215
            )
            second_finding_accepted["created_at"] = "2026-09-18T02:00:21Z"
            second_finding_accepted["updated_at"] = second_finding_accepted["created_at"]
            second_finding = {
                **finding,
                "id": 220,
                "created_at": "2026-09-18T02:00:22Z",
                "updated_at": "2026-09-18T02:00:22Z",
                "body": cast(str, finding["body"]).replace("application:130:", "application:210:"),
            }
            comments = (
                *comments,
                repeated_accepted,
                repeated_delivery,
                second_finding_accepted,
                second_finding,
            )
            transitions.extend(
                [
                    (180, source.action, "review-implementation"),
                    (220, "review-implementation", source.action),
                ]
            )
            older_requests.update(
                {
                    "issues/comments/155": repeated_request,
                    "issues/comments/210": second_finding_request,
                }
            )
    if prior_evidence in ("returned", "returned-missing"):
        blocker = _formal_frontier_comment(
            120,
            action=source.action,
            role=source.role,
            result="spec-blocker",
            successor="Lead / resolve-question",
            request_id=110,
            change=change,
        )
        resolution = _formal_frontier_comment(
            140,
            action="resolve-question",
            role="lead",
            result="ready",
            successor="Executor / implement-change",
            request_id=130,
            change=change,
        )
        comments = (*comments, blocker, resolution)
        transitions.extend(
            [(120, source.action, "resolve-question"), (140, "resolve-question", source.action)]
        )
    wait_request_id: int | None = None
    if non_delivery:
        assert finding_correction and not later_round and not repeat_finding
        lead_wait = clarification_case is not None
        role, action = ("lead", "resolve-question") if lead_wait else (source.role, source.action)
        # Insert actual accepted coordination consequences, with independent
        # chronological source/ACCEPT/formal timestamps and no delivery effect.
        # Keep the original finding and marker identities unchanged.
        insert_at = len(comments)
        transition_at = len(transitions)
        if lead_wait:
            insert_at = comments.index(coordination_accepted)
            transition_at -= 1
            for item, stamp in (
                (coordination_request, "28"),
                (coordination_accepted, "29"),
                (coordination_formal, "30"),
            ):
                item["created_at"] = f"2026-09-18T02:00:{stamp}Z"
                item["updated_at"] = item["created_at"]
        offset = 180 if lead_wait or continued_correction else 140
        start = 20 if lead_wait or continued_correction else 16
        for index, kind in enumerate(non_delivery):
            request_id = offset + 1 + index * 3
            wait_second = start + index * 3
            wait = _effect_request_comment(
                comment_id=request_id,
                created_at=f"2026-09-18T02:00:{wait_second:02d}Z",
                action=action,
                role=role,
                result_kind=kind,
                change=change,
            )
            wait["user"] = {"login": "royhsu-work"}
            wait["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
            wait["updated_at"] = wait["created_at"]
            if non_delivery_case == "effect":
                wait_lines = cast(str, wait["body"]).splitlines()
                wait_worker = json.loads(
                    base64.b64decode(wait_lines[2].removeprefix("Worker-Result-B64: "))
                )
                wait_worker["requested_effects"] = [
                    {
                        "kind": "issue-comment",
                        "payload_json": json.dumps({"issue_number": 138, "body": "extra effect"}),
                    }
                ]
                wait_encoded = base64.b64encode(json.dumps(wait_worker).encode()).decode()
                wait["body"] = "\n".join(
                    (wait_lines[0], wait_lines[1], f"Worker-Result-B64: {wait_encoded}")
                )
            accepted_wait = _application_decision_comment(wait, comment_id=request_id + 1)
            accepted_wait["created_at"] = f"2026-09-18T02:00:{wait_second + 1:02d}Z"
            accepted_wait["updated_at"] = accepted_wait["created_at"]
            wait_formal = _formal_frontier_comment(
                request_id + 2,
                action=action,
                role=role,
                result=kind,
                successor=f"{role.capitalize()} / {action}",
                request_id=request_id,
                change=change,
            )
            wait_formal["created_at"] = f"2026-09-18T02:00:{wait_second + 2:02d}Z"
            wait_formal["updated_at"] = wait_formal["created_at"]
            wait_formal["body"] = (
                cast(str, wait_formal["body"]) + "\nEvidence: same semantic payload"
            )
            if non_delivery_case == "wrong-evidence":
                wait_formal["body"] = cast(str, wait_formal["body"]).replace(
                    "same semantic payload", "different evidence"
                )
            if non_delivery_case == "wrong-revision":
                wait_formal["body"] = cast(str, wait_formal["body"]).replace(
                    f"\nRevision: {REVISION}\n", f"\nRevision: {prior_head}\n"
                )
            wait_comments: tuple[dict[str, object], ...] = (accepted_wait, wait_formal)
            if non_delivery_case == "duplicate-owner":
                wait_comments = (
                    accepted_wait,
                    {**accepted_wait, "id": request_id + 1000},
                    wait_formal,
                )
            comments = (*comments[:insert_at], *wait_comments, *comments[insert_at:])
            insert_at += len(wait_comments)
            transitions.insert(transition_at, (request_id + 2, action, action))
            transition_at += 1
            older_requests[f"issues/comments/{request_id}"] = (
                {} if non_delivery_case == "missing-source" else wait
            )
            wait_request_id = request_id

    def fixture_lifecycle(
        items: list[tuple[int, str, str | None]],
    ) -> tuple[dict[str, object], ...]:
        events = _frontier_lifecycle(items)
        if multi_finding:
            for item in events:
                if item["id"] in (10, 1000, 1001):
                    item["created_at"] = cast(str, item["created_at"]).replace("02:00:", "01:59:")
                elif item["id"] == 20:
                    item["created_at"] = "2026-09-18T01:59:10Z"
        if non_delivery:
            # Use the observed fixture event times, not the numeric IDs.
            stamp = ""
            for item in events:
                if item["event"] == "commented":
                    stamp = next(
                        cast(str, comment["created_at"])
                        for comment in comments
                        if comment["id"] == item["id"]
                    )
                    item["created_at"] = stamp
                else:
                    item["created_at"] = (
                        (
                            datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                            + timedelta(seconds=1)
                        )
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
        return tuple(events)

    lifecycle = fixture_lifecycle(transitions)
    issue = {
        **_current_source_issue(),
        "labels": [{"name": "action:implement-change"}],
        "body": f"Change: {change}",
    }

    # The supplemental integration cases exercise the native receipt and the
    # actual Phase A reducer over one fresh read-only GitHub transport fixture.
    runtime_comments: list[dict[str, object]] = []
    native_run: dict[str, object] = {}
    native_job: dict[str, object] = {}
    native_metadata: dict[str, object] = {}

    def read(_repository: str, _token: str, api_path: str) -> object:
        if native_dispatch:
            if api_path == "issues/140":
                return _event(issue_number=140)["issue"]
            if api_path.startswith("issues/140/comments?"):
                return runtime_comments
            if api_path in ("issues/comments/170", "issues/comments/200"):
                return next(
                    (item for item in runtime_comments if item["id"] == int(api_path[16:])),
                    None,
                )
            if api_path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
                return {"total_count": 1, "workflow_runs": [native_run]}
            if api_path in ("actions/runs/171", "actions/runs/171/attempts/1"):
                return native_run
            if api_path.startswith("actions/runs/171/attempts/1/jobs"):
                return {"total_count": 1, "jobs": [native_job]}
            if api_path.startswith("actions/runs/171/artifacts?"):
                return {"total_count": 1, "artifacts": [native_metadata]}
            if api_path == "actions/artifacts/173":
                return native_metadata
        if api_path in older_requests:
            return older_requests[api_path]
        if non_delivery and api_path.startswith("issues/comments?"):
            return [
                marker_request,
                prior_request,
                finding_request,
                *older_requests.values(),
                *comments,
                *runtime_comments,
            ]
        if multi_finding and api_path in (
            f"compare/{first_head}...{head}",
            f"compare/{first_head}...{prior_head}",
        ):
            return {"status": "ahead", "base_commit": {"sha": first_head}}
        if api_path == "issues/comments/200":
            return {"id": 200, "issue_url": f"https://api.github.com/repos/{repository}/issues/140"}
        if api_path == "issues/comments/30":
            return marker_request
        if api_path == "issues/comments/70":
            return prior_request
        if api_path == "issues/comments/130" and finding_correction:
            return {} if clarification_case == "missing-original" else finding_request
        if api_path == "issues/138":
            return issue
        if api_path.startswith("issues/138/comments?"):
            return list(comments)
        if api_path.startswith("issues/138/timeline?"):
            return list(lifecycle)
        if api_path == f"compare/{prior_head}...{head}":
            return {"status": "ahead", "base_commit": {"sha": prior_head}}
        raise AssertionError(api_path)

    frontier, qualified = bridge._derive_frontier(  # noqa: SLF001
        repository=repository,
        token=token,
        source=source,
        current_issue=issue,
        issue_comments=comments,
        lifecycle_events=lifecycle,
        current_revision=REVISION,
        read=read,
    )
    assert qualified and frontier is not None
    record = bridge.parse_application_decision(accepted["body"])
    assert record is not None
    assert (
        bridge._qualified_physical_original_accepted_effects(  # noqa: SLF001
            record=record, source=source, repository=repository, token=token, read=read
        )
        is not None
    )
    receipt = bridge.DevelopmentDispatchSource(
        170, 171, 1, 172, 173, "sha256:" + "1" * 64, REVISION
    )
    if native_dispatch:
        assert evidence_only and non_delivery and non_delivery_case == "valid"
        issue_url = f"https://api.github.com/repos/{repository}/issues/140"
        dispatch_body = "DISPATCH_REQUEST\nRequested-At: 2026-09-18T02:00:43Z"
        dispatch = {
            "id": 170,
            "body": dispatch_body,
            "created_at": "2026-09-18T02:00:43Z",
            "updated_at": "2026-09-18T02:00:43Z",
            "issue_url": issue_url,
            "user": {"login": "royhsu-work"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }
        runtime_comments.append(dispatch)
        preflight = acquire_dispatch_preflight(
            observations=(
                GitHubIssueObservation(
                    issue_number=138,
                    change=change,
                    routing=("executor", "implement-change"),
                    state="open",
                    created_order=1,
                    authoritative=True,
                ),
            ),
            source_total_count=1,
            incomplete_results=False,
            exhausted=True,
            human_authorized=True,
        )
        decision = bridge.classify_dispatch(preflight)
        assert decision.disposition == "AUTHORIZE"
        dispatch_completion = bridge.qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=REVISION,
            current_dispatch_request_comment_id=170,
            current_dispatch_issue_number=140,
            read=read,
            now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
        )
        assert dispatch_completion.state == (
            "COMPLETE" if clarification_case is None else "NONE"
        ), dispatch_completion.reason
        if clarification_case is None:
            assert dispatch_completion.request_comment_id == wait_request_id
        plan = bridge.plan_dispatch_decision(
            event=_event(issue_number=140, comment_id=170, body=dispatch_body),
            default_branch_revision=REVISION,
            decision=decision,
        )
        assert plan.should_emit and plan.result_body is not None
        artifact = plan.result_body.encode()
        digest = "sha256:" + hashlib.sha256(artifact).hexdigest()
        native_run.update(
            {
                "id": 171,
                "run_attempt": 1,
                "head_sha": REVISION,
                "head_branch": "main",
                "event": "issue_comment",
                "path": ".github/workflows/scheduled-agent-bridge.yml",
                "repository": {"full_name": repository},
                "head_repository": {"full_name": repository},
                "status": "completed",
                "conclusion": "success",
                "display_title": bridge.render_dispatch_run_name(170),
                "created_at": "2026-09-18T02:00:44Z",
                "updated_at": "2026-09-18T02:00:49Z",
            }
        )
        native_job.update(
            {
                "id": 172,
                "name": "bridge",
                "run_id": 171,
                "run_attempt": 1,
                "head_sha": REVISION,
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-09-18T02:00:44Z",
                "completed_at": "2026-09-18T02:00:48Z",
                "steps": [
                    {
                        "name": name,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-09-18T02:00:45Z",
                    }
                    for name in (
                        "Check out authoritative default branch",
                        "Record exact checked-out default-branch revision",
                        "Plan exact correlated machine dispatch decision",
                        "Upload exact run-scoped machine dispatch result",
                    )
                ],
            }
        )
        native_metadata.update(
            {
                "id": 173,
                "name": "dispatch-result.json",
                "expired": False,
                "digest": digest,
                "workflow_run": {"id": 171, "head_sha": REVISION},
                "created_at": "2026-09-18T02:00:47Z",
            }
        )
        raw = {
            "issue_number": 138,
            "role": source.role,
            "action": source.action,
            "change": change,
            "result_kind": "ready" if continued_correction else "more-implementation-required",
            "evidence_ref": f"https://github.com/{repository}/commit/{head}",
            "result_content": "Verified the next affected scope",
            "requested_effects": [],
        }
        request_body = "WORKER_RESULT\n" + json.dumps(raw)
        application.canonicalize_raw_worker_result(
            body=request_body,
            source=source,
            authorized_change=change,
            repository=repository,
            current_revision=REVISION,
        )
        runtime_comments.append(
            {
                **dispatch,
                "id": 200,
                "body": request_body,
                "created_at": "2026-09-18T02:00:50Z",
                "updated_at": "2026-09-18T02:00:50Z",
            }
        )
        monkeypatch.setattr(bridge, "read_github_artifact_bytes", lambda *_args: artifact)
        observed_receipt = bridge.qualify_development_dispatch_source(
            repository,
            token,
            source=source,
            request_comment_id=200,
            current_revision=REVISION,
            default_branch="main",
            read=read,
        )
        receipt = replace(receipt, artifact_digest=digest)
        assert observed_receipt == receipt
        phase_a = bridge.qualify_application_completion(
            repository,
            token,
            source=source,
            current_revision=REVISION,
            current_dispatch_request_comment_id=170,
            current_dispatch_issue_number=140,
            phase_a_request_comment_id=200,
            read=read,
            now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
        )
        assert phase_a == dispatch_completion
    saved_request = _effect_request_comment(
        comment_id=150,
        created_at="2026-09-18T02:00:16Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change=change,
    )
    if publishing:
        saved_request["user"] = {"login": "royhsu-work"}
        saved_request["issue_url"] = f"https://api.github.com/repos/{repository}/issues/140"
        saved_request["updated_at"] = saved_request["created_at"]
        saved_lines = cast(str, saved_request["body"]).splitlines()
        saved_worker = json.loads(
            base64.b64decode(saved_lines[2].removeprefix("Worker-Result-B64: "))
        )
        saved_payload = {
            **marker_payload,
            "base_sha": current_marker_base,
            "message": "Save verified next markers",
            "files": [{"path": path, "expected_sha": task_blob, "blob_sha": candidate_blob}],
        }
        saved_worker["requested_effects"] = [
            {"kind": "github-mutation", "payload_json": json.dumps(saved_payload)}
        ]
        saved_encoded = base64.b64encode(json.dumps(saved_worker).encode()).decode()
        saved_request["body"] = "\n".join(
            (saved_lines[0], saved_lines[1], f"Worker-Result-B64: {saved_encoded}")
        )
    saved = _application_decision_comment(saved_request, comment_id=160)
    saved["created_at"] = "2026-09-18T02:00:17Z"
    saved["updated_at"] = saved["created_at"]
    if not finding_correction:
        comments = (*comments, saved)
    saved_record = bridge.parse_application_decision(saved["body"])
    assert saved_record is not None
    settled: tuple[bridge.ApplicationDecisionRecord, ...] = (saved_record,)
    latest = saved_record
    latest_comment = saved
    if operation == "corrected":
        correction_stamp = "2026-09-18T02:00:18Z"
        if repeat_finding or continued_correction:
            correction_stamp = "2026-09-18T02:00:26Z"
        if non_delivery:
            correction_stamp = "2026-09-18T02:00:40Z"
        correction_request = {
            **saved_request,
            "id": 190,
            "created_at": correction_stamp,
            "updated_at": correction_stamp,
        }
        correction_lines = cast(str, correction_request["body"]).splitlines()
        correction_worker = json.loads(
            base64.b64decode(correction_lines[2].removeprefix("Worker-Result-B64: "))
        )
        correction_payload = {
            **marker_payload,
            "base_sha": marker_head,
            "message": "Correct failed marked slice without another marker write",
            "files": [
                {
                    "path": "tests/test_native_next.py",
                    "expected_sha": "7" * 40,
                    "blob_sha": "8" * 40,
                }
            ],
        }
        correction_worker["requested_effects"] = [
            {"kind": "github-mutation", "payload_json": json.dumps(correction_payload)}
        ]
        correction_encoded = base64.b64encode(json.dumps(correction_worker).encode()).decode()
        correction_request["body"] = "\n".join(
            (correction_lines[0], correction_lines[1], f"Worker-Result-B64: {correction_encoded}")
        )
        corrected = _application_decision_comment(correction_request, comment_id=195)
        corrected["created_at"] = "2026-09-18T02:00:19Z"
        if repeat_finding or continued_correction:
            corrected["created_at"] = "2026-09-18T02:00:27Z"
        if non_delivery:
            corrected["created_at"] = "2026-09-18T02:00:41Z"
        corrected["updated_at"] = corrected["created_at"]
        comments = (*comments, corrected)
        correction_record = bridge.parse_application_decision(corrected["body"])
        assert correction_record is not None
        settled = (correction_record,) if finding_correction else (saved_record, correction_record)
        latest = correction_record
        latest_comment = corrected
    save_accepted_at = "2026-09-18T02:00:17Z"
    if continued_correction:
        save_accepted_at = cast(str, latest_comment["created_at"])
    completion = bridge.ApplicationCompletion(
        "RESUMABLE" if operation == "pending" else "COMPLETE",
        "qualified current saved work",
        request_comment_id=latest.request_comment_id,
        accepted_record=latest,
        accepted_decision_sha256=hashlib.sha256(
            cast(str, latest_comment["body"]).encode()
        ).hexdigest(),
        settled_quality_obligation=bridge.NativeQualityObligation(
            prior_head if operation == "wrong-head" else head,
            branch,
            "4" * 40,
            "5" * 64,
            save_accepted_at,
            "main",
            head,
            prior_head,
        ),
        quality_observation=bridge.NativeQualityObservation(
            "PENDING" if operation == "pending" else "FAIL" if operation == "fail" else "PASS",
            (
                bridge.NativeQualityAttempt(
                    180,
                    1,
                    "PYTEST_STEP_FAILURE" if operation == "fail" else "PASS",
                    181,
                    head,
                    head,
                    None,
                ),
            ),
        ),
        settled_development_records=settled,
    )
    if evidence_only:
        historical_quality_record = bridge.parse_application_decision(marker_accepted["body"])
        assert historical_quality_record is not None
        latest = historical_quality_record
        historical_obligation = bridge.NativeQualityObligation(
            prior_head,
            branch,
            "4" * 40,
            "5" * 64,
            cast(str, marker_accepted["created_at"]),
            "main",
            prior_head,
            prior_marker_base,
        )
        completion = bridge.ApplicationCompletion(
            "RESUMABLE" if operation == "evidence-only-owned" else "NONE",
            "current occurrence observation",
        )
        if continued_correction:
            # Same-Action Phase A may observe the already completed formal
            # predecessor, not NONE. An unsettled owner still blocks progress.
            completion = bridge.ApplicationCompletion(
                "RESUMABLE" if operation == "evidence-only-owned" else "COMPLETE",
                "application-completion-complete",
                request_comment_id=155,
            )

        if non_delivery and clarification_case is None and not native_dispatch:
            # Observe the real shared completion reducer on the persisted
            # recurrence history before qualifying the new delivery. Only
            # an actually completed predecessor can support evidence-only.
            if non_delivery_case == "valid" and operation == "evidence-only":
                completion = bridge.qualify_application_completion(
                    repository,
                    token,
                    source=source,
                    current_revision=REVISION,
                    read=read,
                    now=datetime(2026, 9, 18, 3, 0, tzinfo=UTC),
                )
                assert completion.state == "COMPLETE", completion.reason
                assert completion.request_comment_id == wait_request_id
            else:
                completion = bridge.ApplicationCompletion(
                    "RESUMABLE" if operation == "evidence-only-owned" else "COMPLETE",
                    "application-completion-complete",
                    request_comment_id=wait_request_id,
                )

        def observe_historical_job(*args: object, **kwargs: object) -> bridge.ApplicationCompletion:
            assert args[:3] == (repository, token, 30)
            assert kwargs["record"] == historical_quality_record
            assert kwargs["accepted_decision_sha256"] == marker_digest
            assert kwargs["current_revision"] == REVISION
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "verification-obligation-pending",
                request_comment_id=30,
                quality_obligation=historical_obligation,
            )

        def observe_historical_gate(
            *args: object, **kwargs: object
        ) -> bridge.NativeQualityObservation:
            assert kwargs["revision"] == prior_head
            assert kwargs["branch"] == branch
            assert kwargs["accepted_at"] == marker_accepted["created_at"]
            assert kwargs["workflow_blob"] == historical_obligation.workflow_blob
            assert kwargs["obligation_id"] == historical_obligation.obligation_id
            assert kwargs["request_comment_id"] == receipt.dispatch_request_comment_id
            assert kwargs["run_id"] == receipt.run_id
            assert kwargs["run_attempt"] == receipt.run_attempt
            assert kwargs["observe_only"] is True
            return bridge.NativeQualityObservation(
                "FAIL" if operation == "evidence-only-fail" else "PASS",
                (
                    bridge.NativeQualityAttempt(
                        43,
                        1,
                        "PYTEST_STEP_FAILURE" if operation == "evidence-only-fail" else "PASS",
                        44,
                        prior_head,
                        prior_head,
                        None,
                    ),
                ),
            )

        monkeypatch.setattr(bridge, "_application_job", observe_historical_job)
        monkeypatch.setattr(
            bridge,
            "_development_acceptance_source",
            lambda *a, **kw: bridge.DevelopmentDispatchSource(
                50, 51, 1, 52, 53, "sha256:" + "1" * 64, REVISION
            ),
        )
        if not native_dispatch:
            monkeypatch.setattr(
                bridge,
                "_complete_workflow_runs",
                lambda *a, **kw: ({"display_title": bridge.render_dispatch_run_name(170)},),
            )
            monkeypatch.setattr(
                bridge,
                "_quality_bridge_run",
                lambda *a, **kw: (171, 1, REVISION, "completed", "success"),
            )
            planning_stamp = "2026-09-18T02:00:16Z"
            if continued_correction or clarification_case is not None:
                planning_stamp = "2026-09-18T02:00:25Z"
            if non_delivery:
                planning_stamp = "2026-09-18T02:00:45Z"
            monkeypatch.setattr(
                bridge,
                "github_complete_job_inventory",
                lambda *a, **kw: (
                    {
                        "name": "bridge",
                        "run_id": 171,
                        "run_attempt": 1,
                        "head_sha": REVISION,
                        "started_at": "2026-09-18T02:00:15Z",
                        "steps": [
                            {
                                "name": "Plan exact correlated machine dispatch decision",
                                "started_at": planning_stamp,
                            }
                        ],
                    },
                ),
            )
        monkeypatch.setattr(bridge, "_quality_verdicts_precede", lambda *a, **kw: True)
        monkeypatch.setattr(bridge, "plan_native_quality_verification", observe_historical_gate)
    if not native_dispatch:
        monkeypatch.setattr(bridge, "qualify_development_dispatch_source", lambda *a, **kw: receipt)
        monkeypatch.setattr(bridge, "qualify_application_completion", lambda *a, **kw: completion)
    monkeypatch.setattr(
        bridge,
        "qualify_implementation_carrier",
        lambda **kw: SimpleNamespace(disposition="QUALIFIED", branch=branch, head_sha=head),
    )
    monkeypatch.setattr(bridge, "openspec_review_revision_applies", lambda *a, **kw: True)
    monkeypatch.setattr(bridge, "_native_strict_marker_evidence", lambda *a, **kw: ((182, 1, 183),))

    def content_sha(*args: object, revision: str, **kwargs: object) -> str:
        if multi_finding and revision == first_base:
            return first_preimage
        if multi_finding and revision == first_head:
            return prior_marker_preimage
        if revision == prior_marker_base:
            return prior_marker_preimage
        return candidate_blob if publishing and revision in (head, marker_head) else task_blob

    def content_text(*args: object, revision: str, **kwargs: object) -> str:
        if multi_finding and revision == first_base:
            return task_text.replace("- [x]", "- [ ]")
        if revision == prior_marker_base or (multi_finding and revision == first_head):
            return task_text.replace(f"- [x] {prior_task}", f"- [ ] {prior_task}")
        return candidate if publishing and revision in (head, marker_head) else task_text

    for module in (bridge, resources):
        monkeypatch.setattr(module, "_content_sha_at", content_sha)
        monkeypatch.setattr(module, "_content_text_at", content_text)
    monkeypatch.setattr(
        resources,
        "_blob_text",
        lambda *a: (
            task_text.replace("- [x] 2.1", "- [ ] 2.1")
            if multi_finding and a[-1] == prior_marker_preimage
            else task_text
            if a[-1] == task_blob
            else candidate
        ),
    )
    if later_round:
        parsed_slices = bridge._task_slices(candidate)  # noqa: SLF001
        assert parsed_slices is not None
        correction = bridge._reviewed_correction_marker(  # noqa: SLF001
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=parsed_slices,
            branch=branch,
            revision=prior_head,
            current_revision=REVISION,
            read=read,
        )
        if invalid_binding:
            assert correction is None
        else:
            assert correction is not None
            assert correction[1].request_comment_id == 11
            assert correction[4]["scope_task_ids"] == ["1.1"]
            assert correction[6] == "ready"
            assert correction[7]["finding_application_correlation"] == (
                f"application:230:138:{change}:reviewer:review-implementation:findings:{REVISION}"
            )
            assert (
                correction[7]["finding_accepted_decision_sha256"]
                == hashlib.sha256(cast(str, new_accepted["body"]).encode()).hexdigest()
            )
        return
    if review_ingress is not None or clarification_ingress is not None:
        from investment_strategy import scheduled_agent_effects as effects
        from investment_strategy import scheduled_agent_merge_acceptance as merge_acceptance

        # Reconstruct the actual predecessor before the proposed acceptance.
        if clarification_ingress is not None:
            lead = bridge.WorkerRequest(138, "lead", "resolve-question")
            ingress_source = lead
            ingress_id = 190
            ingress_wrapper = clarification_ingress
            ingress_case = clarification_case
            ingress_revision = REVISION
            comments = comments[: comments.index(coordination_accepted)]
            raw = dict(coordination_worker)
            raw["evidence_ref"] = f"https://github.com/{repository}/commit/{REVISION}"
            request_body = "WORKER_RESULT\n" + json.dumps(raw)
            if clarification_case == "duplicate":
                with pytest.raises(ValueError):
                    application.canonicalize_raw_worker_result(
                        body=request_body,
                        source=lead,
                        authorized_change=change,
                        repository=repository,
                        current_revision=REVISION,
                    )
                return
            raw = json.loads(
                application.canonicalize_raw_worker_result(
                    body=request_body,
                    source=lead,
                    authorized_change=change,
                    repository=repository,
                    current_revision=REVISION,
                ).raw_worker_result
            )
        else:
            ingress_source = bridge.WorkerRequest(138, "reviewer", "review-implementation")
            ingress_id = 130
            assert review_ingress is not None
            ingress_wrapper = review_ingress
            ingress_case = review_case
            ingress_revision = prior_head
            comments = comments[: comments.index(finding_accepted)]
            raw = dict(finding_worker)
            if review_case == "missing":
                raw.pop("reviewed_task_ids")
            elif review_case == "unknown":
                raw["reviewed_task_ids"] = ["9.9"]
            elif review_case == "mixed":
                raw["reviewed_task_ids"] = ["1.1", "9.9"]
            elif review_case == "stale":
                raw["evidence_ref"] = f"https://github.com/{repository}/commit/{first_head}"
            request_body = cast(str, finding_request["body"])
        lifecycle = fixture_lifecycle(transitions[:-1])
        issue["labels"] = [{"name": f"action:{ingress_source.action}"}]
        raw_result = bridge._application_owned_worker_result(  # noqa: SLF001
            json.dumps(raw),
            source=ingress_source,
            change=change,
            current_revision=REVISION,
            result_revision=ingress_revision,
            request_comment_id=ingress_id,
        )
        preflight = acquire_dispatch_preflight(
            observations=(
                GitHubIssueObservation(
                    issue_number=138,
                    change=change,
                    routing=cast(Routing, (ingress_source.role, ingress_source.action)),
                    state="open",
                    created_order=1,
                    authoritative=True,
                ),
            ),
            source_total_count=1,
            incomplete_results=False,
            exhausted=True,
            human_authorized=True,
        )
        applied: list[effects.StagedEffect] = []
        dispositions: list[str] = []

        def persist(*args: object, **kwargs: object) -> bool:
            dispositions.append(cast(str, kwargs["disposition"]))
            return True

        for module in (effects, merge_acceptance):
            monkeypatch.setattr(module, "acquire_current_github_preflight", lambda *a: preflight)
        monkeypatch.setattr(effects, "_github_json", read)
        monkeypatch.setattr(effects.GitHubEffectAdapter, "_default_branch", lambda self: "main")
        monkeypatch.setattr(
            effects.GitHubEffectAdapter, "_default_branch_still_current", lambda self: True
        )
        monkeypatch.setattr(effects.GitHubEffectAdapter, "guard", lambda self, effect: True)
        monkeypatch.setattr(
            effects.GitHubEffectAdapter, "apply", lambda self, effect: applied.append(effect)
        )
        monkeypatch.setattr(
            effects.GitHubEffectAdapter,
            "observe_postcondition",
            lambda self, effect: effect in applied,
        )
        monkeypatch.setattr(effects.GitHubEffectAdapter, "persist_application_decision", persist)
        if ingress_wrapper == "guarded":
            _, result = merge_acceptance.run_guarded_effect_application(
                raw_result,
                source=ingress_source,
                repository=repository,
                token=token,
                current_revision=REVISION,
                request_comment_id=ingress_id,
                application_request_body=request_body,
                authorization_revision=REVISION,
            )
        else:
            _, result = effects.run_effect_application(
                raw_result,
                source=ingress_source,
                repository=repository,
                token=token,
                current_revision=REVISION,
                request_comment_id=ingress_id,
                authorization_revision=REVISION,
            )
        if (
            ingress_case == "valid"
            and review_blocked in (None, "valid")
            and non_delivery_case == "valid"
        ):
            assert result.applied, result.reason
            assert [effect.kind for effect in applied] == ["issue-comment", "routing-transition"]
            if ingress_wrapper == "guarded":
                assert dispositions == ["ACCEPTED"]
        else:
            assert not result.applied
            assert not applied
            assert "ACCEPTED" not in dispositions
        return
    if finding_correction and clarification_case is None:
        qualification = bridge.build_qualification_input(
            issue_number=source.issue_number,
            change=change,
            state="open",
            current_routing=frontier.current_routing,
            comments=comments,
            current_revision=REVISION,
            lifecycle_events=lifecycle,
        )
        expected_events = 4 if multi_finding else 3
        if repeat_finding:
            expected_events = 6
        if continued_correction:
            expected_events = 5
        assert len(qualification.events) == (
            expected_events + int(review_blocked is not None) + len(non_delivery)
        )
        reviewed = qualification.events[0]
        # Assert the known original READY and FINDINGS identities independently
        # of an intervening same-Action coordination result.
        historical, current_finding = qualification.events[-2:]
        if continued_correction:
            historical, current_finding = qualification.events[-3:-1]
        if review_blocked is not None or non_delivery:
            historical = next(event for event in qualification.events if event.comment_id == 100)
        if non_delivery:
            current_finding = next(
                event for event in qualification.events if event.comment_id == 140
            )
        assert qualification.events[-1] == frontier.event
        assert current_finding.revision == historical.revision == prior_head
        assert current_finding.default_branch_revision == REVISION
        decisions = bridge._application_decisions(comments)  # noqa: SLF001
        finding_owners = bridge._frontier_application_decisions(  # noqa: SLF001
            decisions, replace(frontier, event=current_finding)
        )
        assert len(finding_owners) == 1
        reviewer = bridge.WorkerRequest(138, "reviewer", "review-implementation")
        finding_record = finding_owners[0]
        original_finding = bridge._qualified_physical_original_accepted_effects(  # noqa: SLF001
            record=finding_record, source=reviewer, repository=repository, token=token, read=read
        )
        if not scope_conflict:
            assert original_finding is not None and not original_finding.effects
        projected = json.loads(
            bridge._application_owned_worker_result(  # noqa: SLF001
                finding_record.raw_worker_result,
                source=reviewer,
                change=change,
                current_revision=REVISION,
                result_revision=prior_head,
                request_comment_id=finding_record.request_comment_id,
            )
        )
        observed_body = next(
            cast(str, comment["body"])
            for comment in comments
            if comment["id"] == current_finding.comment_id
        )
        projected_body = projected["result_content"]
        assert [line for line in projected_body.splitlines() if line.startswith("Evidence:")] == [
            line for line in observed_body.splitlines() if line.startswith("Evidence:")
        ]
        assert bridge._bound_native_delivery_scope(  # noqa: SLF001
            repository,
            token,
            source=source,
            frontier=frontier,
            event=historical,
            review=reviewed,
            scope=(target_task if repeat_finding else prior_task,),
            comments=comments,
            branch=branch,
            pr_number=139,
            revision=head,
            current_revision=REVISION,
            read=read,
        )
        if earlier_finding or continued_correction:
            assert bridge._bound_native_delivery_scope(  # noqa: SLF001
                repository,
                token,
                source=source,
                frontier=frontier,
                event=qualification.events[1],
                review=reviewed,
                scope=("1.1",),
                comments=comments,
                branch=branch,
                pr_number=139,
                revision=head,
                current_revision=REVISION,
                read=read,
            )
        parsed_slices = bridge._task_slices(candidate)  # noqa: SLF001
        assert parsed_slices == (
            ((("1.1", True),), (("2.1", True),)) if multi_finding else ((("1.1", True),),)
        )
        historical_marker = bridge._reviewed_correction_marker(  # noqa: SLF001
            repository,
            token,
            source=source,
            frontier=frontier,
            comments=comments,
            lifecycle=lifecycle,
            slices=parsed_slices,
            branch=branch,
            revision=head,
            current_revision=REVISION,
            read=read,
        )
        if (
            prior_evidence != "finding-wrong-scope"
            and not multi_finding
            and not omit_scope
            and not scope_conflict
        ):
            assert historical_marker is not None
            assert historical_marker[1].request_comment_id == 30

    if publishing:
        monkeypatch.setattr(
            bridge,
            "prove_materialization",
            lambda *a, **kw: SimpleNamespace(
                disposition="COMPLETE",
                target=SimpleNamespace(revision=head, branch=branch, pr_number=139),
                witness=SimpleNamespace(
                    revision=first_head if earlier_finding else marker_head,
                    desired_blobs=(
                        (path, prior_marker_preimage if earlier_finding else candidate_blob),
                    ),
                ),
            ),
        )
        expected_kind = "ready"
        if (affected_groups and not continued_correction) or clarification_case is not None:
            expected_kind = "more-implementation-required"
        requested_kind = expected_kind
        if operation == "wrong-kind":
            requested_kind = "more-implementation-required"
        evidence_result = bridge.qualify_initial_implementation_delivery(
            repository,
            token,
            source=source,
            change=change,
            revision=head,
            result_kind=requested_kind,
            request_comment_id=200,
            current_revision=REVISION,
            default_branch="main",
            read=read,
        )
        if (
            prior_evidence == "finding-wrong-scope"
            or scope_conflict
            or (omit_scope and clarification_case is None)
            or clarification_case not in (None, "valid")
            or invalid_binding
            or review_blocked not in (None, "valid")
            or non_delivery_case != "valid"
            or operation in ("evidence-only-fail", "evidence-only-owned")
        ):
            assert evidence_result is None
            return
        if finding_correction:
            assert evidence_result is not None
            assert evidence_result["scope_task_ids"] == [target_task]
            assert evidence_result["revision"] == head
            assert evidence_result["result_kind"] == expected_kind
            if affected_groups or clarification_case == "valid":
                assert evidence_result["finding_application_correlation"] == (
                    f"application:130:138:{change}:reviewer:review-implementation:"
                    f"findings:{REVISION}"
                )
                finding_body = cast(str, finding_accepted["body"])
                finding_digest = hashlib.sha256(finding_body.encode()).hexdigest()
                assert evidence_result["finding_accepted_decision_sha256"] == finding_digest
                assert evidence_result["finding_revision"] == prior_head
                wrong_kind = "more-implementation-required" if continued_correction else "ready"
                wrong_delivery = bridge.qualify_initial_implementation_delivery(
                    repository,
                    token,
                    source=source,
                    change=change,
                    revision=head,
                    result_kind=wrong_kind,
                    request_comment_id=200,
                    current_revision=REVISION,
                    default_branch="main",
                    read=read,
                )
                assert wrong_delivery is None
            assert evidence_result["marker_revision"] == (
                first_head if earlier_finding else prior_head
            )
            assert evidence_result["marker_request_comment_id"] == (11 if earlier_finding else 30)
            if earlier_finding:
                assert evidence_result["marker_blob"] == prior_marker_preimage
                assert evidence_result["current_task_blob"] == task_blob
            quality = evidence_result["quality"]
            assert isinstance(quality, dict)
            assert quality["request_comment_id"] == latest.request_comment_id
            if reconcile_phase_a is not None:
                from dataclasses import asdict

                publication_request = _effect_request_comment(
                    comment_id=200,
                    created_at="2026-09-18T02:00:22Z",
                    action=source.action,
                    role=source.role,
                    result_kind="ready",
                    change=change,
                )
                publication_request["user"] = {"login": "royhsu-work"}
                publication_request["issue_url"] = (
                    f"https://api.github.com/repos/{repository}/issues/140"
                )
                publication_request["updated_at"] = publication_request["created_at"]
                publication_body = cast(str, publication_request["body"])
                publication_lines = publication_body.splitlines()
                publication_worker = json.loads(
                    base64.b64decode(publication_lines[2].removeprefix("Worker-Result-B64: "))
                )
                publication_worker["_native_implementation_delivery"] = evidence_result
                publication_encoded = base64.b64encode(
                    json.dumps(publication_worker).encode()
                ).decode()
                projection = {
                    **publication_request,
                    "body": "\n".join(
                        (
                            publication_lines[0],
                            publication_lines[1],
                            f"Worker-Result-B64: {publication_encoded}",
                        )
                    ),
                }
                publication_accept = _application_decision_comment(projection, comment_id=205)
                publication_accept["body"] = cast(str, publication_accept["body"]).replace(
                    hashlib.sha256(cast(str, projection["body"]).encode()).hexdigest(),
                    hashlib.sha256(publication_body.encode()).hexdigest(),
                )
                publication_accept["created_at"] = "2026-09-18T02:00:23Z"
                publication_accept["updated_at"] = publication_accept["created_at"]
                publication = bridge.parse_application_decision(publication_accept["body"])
                assert publication is not None
                comments = (*comments, publication_accept)
                obligation = completion.settled_quality_obligation
                assert obligation is not None
                save_stamp = cast(str, latest_comment["created_at"])
                settled_save = replace(
                    completion,
                    state="RESUMABLE",
                    quality_obligation=replace(obligation, accepted_at=save_stamp),
                    settled_quality_obligation=None,
                )
                pending = bridge.ApplicationCompletion(
                    "RESUMABLE", "pending-write", publication.request_comment_id, job_id=201
                )
                latest_receipt = replace(receipt, dispatch_request_comment_id=160)

                def read_recovery(repo: str, auth: str, api_path: str) -> object:
                    if api_path == "issues/comments/200":
                        return publication_request
                    return read(repo, auth, api_path)

                assert evidence_result["dispatch"] == asdict(receipt)
                monkeypatch.setattr(
                    bridge,
                    "_development_acceptance_source",
                    lambda *a, **kw: latest_receipt if kw["record"] == latest else receipt,
                )
                monkeypatch.setattr(
                    bridge,
                    "_development_planning_boundary",
                    lambda *a, **kw: datetime(2026, 9, 18, 2, 0, 21, tzinfo=UTC),
                )
                monkeypatch.setattr(
                    bridge, "_quality_workflow_blob", lambda *a, **kw: obligation.workflow_blob
                )
                monkeypatch.setattr(
                    bridge, "_historical_development_verdict", lambda *a, **kw: True
                )
                recovered = bridge._settled_development_prefix(  # noqa: SLF001
                    repository,
                    token,
                    source=source,
                    accepted=[latest, publication],
                    decision_times={
                        latest.request_comment_id: save_stamp,
                        publication.request_comment_id: "2026-09-18T02:00:23Z",
                    },
                    ingress_times={
                        latest.request_comment_id: "2026-09-18T02:00:18Z",
                        publication.request_comment_id: "2026-09-18T02:00:22Z",
                    },
                    issue_comments=comments,
                    accepted_state=lambda record, _: settled_save if record == latest else pending,
                    current_revision=REVISION,
                    dispatch_request_id=210,
                    phase_a=reconcile_phase_a,
                    current_issue=issue,
                    lifecycle_events=lifecycle,
                    read=read_recovery,
                )
                assert recovered == (publication, pending)
        elif prior_evidence in ("valid", "returned", "legacy") and operation in (
            "publish",
            "corrected",
        ):
            assert evidence_result is not None
            assert evidence_result["scope_task_ids"] == ["2.1"]
            assert evidence_result["revision"] == head
            assert evidence_result["result_kind"] == "ready"
            assert evidence_result["marker_revision"] == marker_head
            assert evidence_result["marker_request_comment_id"] == 150
            quality = evidence_result["quality"]
            assert isinstance(quality, dict)
            assert quality["request_comment_id"] == latest.request_comment_id
        else:
            assert evidence_result is None
        return
    request = bridge.MaterializationRequest(
        138,
        change,
        change,
        branch,
        head,
        "Save next verified markers",
        (resources.WorkProductFile(path, candidate_blob, task_blob),),
        139,
    )
    assert bridge.qualify_initial_marker_save(
        repository,
        token,
        request=request,
        source=source,
        request_comment_id=200,
        current_revision=REVISION,
        default_branch="main",
        read=read,
    ) is (prior_evidence in ("valid", "returned", "legacy"))


@pytest.mark.parametrize("task_state", ["ordinary", "earlier-correction", "stale-correction"])
@pytest.mark.parametrize(
    ("verdict", "strict_pass"),
    [("PASS", True), ("CONFLICT", True), ("PENDING", True), ("PASS", False)],
)
def test_native_delivery_reobserves_quality_before_publication(
    monkeypatch: pytest.MonkeyPatch,
    verdict: Literal["PASS", "CONFLICT", "PENDING"],
    strict_pass: bool,
    task_state: str,
) -> None:
    from investment_strategy import scheduled_agent_effects as effects

    repository = "royhsu-work/investment-strategy"
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    change = "native-delivery"
    branch = f"agent/{change}"
    revision, blob = "b" * 40, "c" * 40
    request = _effect_request_comment(
        comment_id=70,
        created_at="2026-09-18T02:00:06Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change=change,
    )
    accepted = _application_decision_comment(request, comment_id=80)
    accepted["updated_at"] = accepted["created_at"]
    accepted["issue_url"] = f"https://api.github.com/repos/{repository}/issues/138"
    digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
    attempt = bridge.NativeQualityAttempt(43, 1, "PASS", 44, revision, revision, None)
    evidence: dict[str, object] = {
        "revision": revision,
        "branch": branch,
        "pr_number": 139,
        "marker_blob": blob,
        "result_kind": "ready",
        "quality": {
            "request_comment_id": 70,
            "accepted_decision_sha256": digest,
            "revision": revision,
            "branch": branch,
            "workflow_blob": "4" * 40,
            "obligation_id": "5" * 64,
            "authorization_revision": REVISION,
            "attempts": [
                {
                    "run_id": 43,
                    "run_attempt": 1,
                    "outcome": "PASS",
                    "job_id": 44,
                    "checkout_revision": revision,
                    "definition_revision": revision,
                    "source_comment_id": None,
                }
            ],
        },
        "dispatch": {
            "dispatch_request_comment_id": 50,
            "run_id": 51,
            "run_attempt": 1,
            "job_id": 52,
            "artifact_id": 53,
            "artifact_digest": "sha256:" + "1" * 64,
            "authorization_revision": REVISION,
        },
        "strict": [[41, 1, 42]],
    }

    current_blob = blob
    if task_state != "ordinary":
        evidence["current_task_blob"] = "d" * 40
        if task_state == "earlier-correction":
            current_blob = "d" * 40

    def read(_repo: str, _token: str, path: str) -> object:
        if path.startswith("issues/138/comments?"):
            return [accepted]
        if path == "issues/comments/80":
            return accepted
        raise AssertionError(path)

    def observe(*args: object, **kwargs: object) -> bridge.NativeQualityObservation:
        assert kwargs["revision"] == revision
        assert kwargs["branch"] == branch
        assert kwargs["accepted_at"] == accepted["created_at"]
        assert kwargs["request_comment_id"] == 50
        assert kwargs["run_id"] == 51
        assert kwargs["run_attempt"] == 1
        assert kwargs["observe_only"] is True
        return bridge.NativeQualityObservation(verdict, (attempt,))

    monkeypatch.setattr(
        bridge, "qualify_initial_implementation_delivery", lambda *a, **kw: evidence
    )
    monkeypatch.setattr(bridge, "plan_native_quality_verification", observe)
    monkeypatch.setattr(
        bridge,
        "_native_strict_marker_evidence",
        lambda *a, **kw: ((41, 1, 42),) if strict_pass else (),
    )
    monkeypatch.setattr(effects, "_github_json", read)
    monkeypatch.setattr(
        effects,
        "qualify_implementation_carrier",
        lambda **kw: SimpleNamespace(disposition="QUALIFIED", branch=branch, head_sha=revision),
    )
    monkeypatch.setattr(effects, "_content_sha_at", lambda *a, **kw: current_blob)
    adapter = effects.GitHubEffectAdapter(
        repository,
        "test-token",  # noqa: S106 - synthetic test credential
        source,
        authorized_change=change,
        current_revision=REVISION,
        expected_result_kind="ready",
        request_comment_id=90,
    )
    monkeypatch.setattr(adapter, "_source_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_default_branch_still_current", lambda: True)
    monkeypatch.setattr(adapter, "_default_branch", lambda: "main")
    formal = _formal_frontier_comment(
        100,
        action=source.action,
        role=source.role,
        result="ready",
        successor="Reviewer / review-implementation",
        request_id=90,
        change=change,
        revision=revision,
    )
    effect = effects.StagedEffect(
        kind="issue-comment",
        payload_json=json.dumps({"issue_number": 138, "body": formal["body"]}),
    )
    if task_state == "stale-correction":
        assert not adapter.validate_implementation_delivery(effect)
        return
    assert adapter.validate_implementation_delivery(effect)
    assert adapter.guard(effect) is (verdict == "PASS" and strict_pass)
    if verdict != "PASS" or not strict_pass:
        from investment_strategy import scheduled_agent_application_bridge as application

        rejection = adapter.effect_rejection()
        assert rejection is not None
        recovery = effects.EffectRecoveryEvidence(
            failed_effect_index=0,
            failed_effect_kind=effect.kind,
            failed_effect_sha256=hashlib.sha256(effect.payload_json.encode()).hexdigest(),
            completed_effect_indexes=(),
            completed_effect_sha256=(),
            mutation_status="not-complete",
            unfinished_boundary="effect-precondition",
            rejection=rejection,
            operation_stage="BEFORE-WRITE",
            write_call_entered=False,
        )
        failure = application._recovery_failure_document(
            effects.ApplyResult(False, "effect precondition rejected", recovery_evidence=recovery)
        )
        assert application._accepted_recovery_boundary(failure) == "READ_ONLY"


@pytest.mark.parametrize("verdict", ["PASS", "FAIL", "CONFLICT", "NO_VERDICT", "WRONG_HEAD"])
def test_prospective_correction_verdict_is_distinct_fresh_development_baseline(
    monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    repository = "owner/repo"
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    raw = _effect_request_comment(
        comment_id=654,
        created_at="2026-09-18T01:00:00Z",
        action=source.action,
        role=source.role,
        result_kind="more-implementation-required",
        change="native-quality",
    )
    accepted = _application_decision_comment(raw)
    record = bridge.parse_application_decision(cast(str, accepted["body"]))
    assert record is not None
    digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
    exact_t, parent, blob = "a" * 40, "b" * 40, "c" * 40
    gate = bridge._development_quality_gate_id(
        repository,
        record,
        digest,
        exact_t,
        "agent/native-quality",
        blob,
        forward_correction_comment_id=890,
    )
    assert gate != bridge._development_quality_gate_id(
        repository, record, digest, exact_t, "agent/native-quality", blob
    )
    obligation = bridge.NativeQualityObligation(
        exact_t,
        "agent/native-quality",
        blob,
        gate,
        "2026-09-18T02:00:00Z",
        "main",
        exact_t,
        parent,
        forward_correction_comment_id=890,
    )
    error = application.ApplicationExceptionArtifact(
        75,
        1,
        76,
        77,
        "sha256:" + "c" * 64,
        record.request_comment_id,
        digest,
        "d" * 64,
        "e" * 64,
        {"mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"},
    )
    accepted_proof = application.AcceptedPostEffectProof("INDETERMINATE", "old UNKNOWN")
    current = bridge.ApplicationCompletion(
        "RESUMABLE",
        "application-completion-exception-observing",
        request_comment_id=record.request_comment_id,
        recovery_artifact=error,
        accepted_proof=accepted_proof,
        accepted_record=record,
        accepted_decision_sha256=digest,
        quality_obligation=obligation,
    )
    monkeypatch.setattr(
        bridge,
        "_development_acceptance_source",
        lambda *_a, **_kw: SimpleNamespace(dispatch_request_comment_id=987),
    )
    run = {
        "id": 77,
        "run_attempt": 1,
        "head_sha": REVISION,
        "repository": {"full_name": repository},
        "head_repository": {"full_name": repository},
        "event": "issue_comment",
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "head_branch": "main",
        "display_title": bridge.render_dispatch_run_name(901),
        "status": "completed",
        "conclusion": "success",
    }
    monkeypatch.setattr(bridge, "_complete_workflow_runs", lambda *_a, **_kw: (run,))
    planner = {
        "name": "bridge",
        "run_id": 77,
        "run_attempt": 1,
        "head_sha": REVISION,
        "started_at": "2026-09-18T03:00:00Z",
        "steps": [
            {
                "name": "Plan exact correlated machine dispatch decision",
                "started_at": "2026-09-18T03:01:00Z",
            }
        ],
    }
    monkeypatch.setattr(bridge, "github_complete_job_inventory", lambda *_a, **_kw: (planner,))
    attempts = (
        bridge.NativeQualityAttempt(
            80,
            1,
            "PYTEST_STEP_FAILURE" if verdict == "FAIL" else "PASS",
            job_id=81,
            checkout_revision=parent if verdict == "WRONG_HEAD" else exact_t,
        ),
    )

    def observe(*_a: object, **kw: object) -> bridge.NativeQualityObservation:
        assert kw["revision"] == exact_t and kw["accepted_at"] == obligation.accepted_at
        assert kw["obligation_id"] == gate and kw["observe_only"] is True
        if verdict == "FAIL":
            return bridge.NativeQualityObservation("FAIL", attempts)
        if verdict == "CONFLICT":
            return bridge.NativeQualityObservation("CONFLICT", attempts)
        if verdict == "NO_VERDICT":
            return bridge.NativeQualityObservation("NO_VERDICT")
        return bridge.NativeQualityObservation("PASS", attempts)

    monkeypatch.setattr(bridge, "plan_native_quality_verification", observe)
    monkeypatch.setattr(bridge, "_quality_verdicts_precede", lambda *_a, **_kw: True)

    def forbidden(*_a: object, **_kw: object) -> object:
        raise AssertionError("the observer has no write, carrier or worker path")

    completion = bridge._current_development_completion(
        repository,
        "test-token",
        source=source,
        record=record,
        completion=current,
        current_revision=REVISION,
        dispatch_request_id=901,
        phase_a=True,
        accepted_decision_sha256=digest,
        read=forbidden,
    )
    evidence = bridge.development_predecessor_evidence(completion, REVISION)
    assert completion.accepted_proof is accepted_proof and completion.recovery_artifact is error
    if verdict in {"PASS", "FAIL"}:
        assert completion.reason == "application-completion-forward-correction-verdict-settled"
        assert completion.settled_quality_obligation is obligation
        assert evidence is not None
        assert evidence["forward_correction_comment_id"] == 890
        assert evidence["revision"] == exact_t and evidence["branch"] == obligation.branch
        assert evidence["accepted_decision_sha256"] == digest
        assert evidence["attempts"] == [bridge.asdict(attempts[0])]
    else:
        assert evidence is None and completion.state == "RESUMABLE"


@pytest.mark.parametrize("quality_case", ["after-label", "before-label", "unavailable"])
@pytest.mark.parametrize("old_read_is_conflicting", [True, False])
def test_settled_development_prefix_orders_old_accept_but_rechecks_corrected_quality_clock(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    quality_case: Literal["after-label", "before-label", "unavailable"],
    old_read_is_conflicting: bool,
) -> None:
    source = bridge.WorkerRequest(138, "executor", "implement-change")
    branch, change = "agent/native-quality", "native-quality"
    t, w, p, blob = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
    old_at = "2026-09-18T01:30:00Z"
    human_at = "2026-09-18T02:00:00Z"
    new_at = "2026-09-18T03:10:00Z"
    original = _effect_request_comment(
        comment_id=651,
        created_at="2026-09-18T01:00:00Z",
        result_kind="more-implementation-required",
        role=source.role,
        action=source.action,
        change=change,
    )
    next_raw = _effect_request_comment(
        comment_id=652,
        created_at="2026-09-18T03:05:00Z",
        result_kind="more-implementation-required",
        role=source.role,
        action=source.action,
        change=change,
    )
    old_comment = _application_decision_comment(original)
    old = bridge.parse_application_decision(old_comment["body"])
    assert old is not None
    digest = hashlib.sha256(cast(str, old_comment["body"]).encode()).hexdigest()
    attempt = bridge.NativeQualityAttempt(80, 1, "PASS", job_id=81, checkout_revision=t)
    gate = bridge._development_quality_gate_id(
        "owner/repo", old, digest, t, branch, blob, forward_correction_comment_id=890
    )
    predecessor = {
        "request_comment_id": old.request_comment_id,
        "accepted_decision_sha256": digest,
        "revision": t,
        "branch": branch,
        "workflow_blob": blob,
        "obligation_id": gate,
        "authorization_revision": REVISION,
        "attempts": [bridge.asdict(attempt)],
        "forward_correction_comment_id": 890,
    }
    wire = cast(str, next_raw["body"]).splitlines()
    worker = json.loads(base64.b64decode(wire[2].removeprefix("Worker-Result-B64: ")))
    worker["_native_development_predecessor"] = predecessor
    wire[2] = f"Worker-Result-B64: {base64.b64encode(json.dumps(worker).encode()).decode()}"
    next_raw["body"] = "\n".join(wire)
    new_comment = {**_application_decision_comment(next_raw, comment_id=701), "created_at": new_at}
    new = bridge.parse_application_decision(new_comment["body"])
    assert new is not None
    old_qual = bridge.NativeQualityObligation(
        t,
        branch,
        blob,
        gate,
        old_at,
        "main",
        w,
        p,
        forward_correction_comment_id=890,
        quality_not_before=human_at,
    )
    new_qual = bridge.NativeQualityObligation(w, branch, blob, "new", new_at, "main", w, t)
    old_proof = application.AcceptedPostEffectProof(
        "UNSAFE" if old_read_is_conflicting else "INDETERMINATE", "original still unresolved"
    )
    old_artifact = application.ApplicationExceptionArtifact(
        75,
        1,
        76,
        77,
        "sha256:" + "c" * 64,
        old.request_comment_id,
        digest,
        "d" * 64,
        "e" * 64,
        {"mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION"},
    )
    unresolved = bridge._unresolved_accepted_proof_completion(
        old_proof,
        origin="EXCEPTION",
        request_comment_id=old.request_comment_id,
        recovery_artifact=old_artifact,
        accepted_record=old,
        accepted_decision_sha256=digest,
    )
    assert unresolved is not None
    completion = {
        old: replace(unresolved, quality_obligation=old_qual),
        new: bridge.ApplicationCompletion(
            "RESUMABLE", "new-is-verifying", new.request_comment_id, quality_obligation=new_qual
        ),
    }
    monkeypatch.setattr(
        bridge,
        "_development_acceptance_source",
        lambda *_a, **kw: SimpleNamespace(
            dispatch_request_comment_id=kw["record"].request_comment_id
        ),
    )
    planned: list[int] = []

    def planning(*_a: object, receipt: SimpleNamespace, **_kw: object) -> datetime:
        planned.append(receipt.dispatch_request_comment_id)
        if receipt.dispatch_request_comment_id == old.request_comment_id:
            return datetime(2026, 9, 18, 0, 59, 30, tzinfo=UTC)
        return datetime(2026, 9, 18, 3, tzinfo=UTC)

    monkeypatch.setattr(bridge, "_development_planning_boundary", planning)
    monkeypatch.setattr(bridge, "_quality_workflow_blob", lambda *_a, **_kw: blob)
    monkeypatch.setattr(
        bridge, "_authorization_ancestry", lambda *_a, **_kw: {"status": "identical"}
    )
    clock_job = {
        "id": 81,
        "run_id": 80,
        "run_attempt": 1,
        "head_sha": t,
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-09-18T02:01:00Z"
        if quality_case == "after-label"
        else "2026-09-18T01:59:00Z",
        "completed_at": "2026-09-18T02:02:00Z",
    }

    def fixture_attempt(
        *_a: object,
        observe_terminal_job: Callable[[bridge.NativeQualityJobTiming], None] | None = None,
        **_kw: object,
    ) -> bridge.NativeQualityAttempt:
        if observe_terminal_job is not None:
            timing = bridge.native_quality_job_timing(attempt, clock_job)
            assert timing is not None
            observe_terminal_job(timing)
        return attempt

    monkeypatch.setattr(bridge, "read_native_quality_attempt", fixture_attempt)
    monkeypatch.setattr(bridge, "github_complete_job_inventory", lambda *_a, **_kw: (clock_job,))

    def read(_repository: str, _token: str, path: str) -> object:
        assert path == "actions/runs/80/attempts/1"
        if quality_case == "unavailable":
            raise OSError("EXACT_PRIVATE_SENTINEL https://sensitive.invalid/actions/runs/80")
        return {"event": "push"}

    settled = bridge._settled_development_prefix(
        "owner/repo",
        "test-token",
        source=source,
        accepted=[old, new],
        decision_times={old.request_comment_id: old_at, new.request_comment_id: new_at},
        ingress_times={
            old.request_comment_id: cast(str, original["created_at"]),
            new.request_comment_id: cast(str, next_raw["created_at"]),
        },
        issue_comments=(old_comment, new_comment),
        accepted_state=lambda record, _: completion[record],
        current_revision=REVISION,
        dispatch_request_id=651,
        phase_a=True,
        current_issue={},
        lifecycle_events=(),
        read=read,
        scope_started_at=datetime(2026, 9, 18, 0, 59, tzinfo=UTC),
    )
    diagnostic = capsys.readouterr().err
    if quality_case != "after-label":
        assert settled is None
        assert diagnostic == (
            "development-prefix-rejected gate=predecessor-quality-proof ordinal=2\n"
        )
    else:
        assert diagnostic == ""
        assert settled is not None
        assert settled[0] == new
        assert settled[1].settled_development_records == (old, new)
        assert planned == [old.request_comment_id, new.request_comment_id]


@pytest.mark.parametrize(
    "reported_base",
    [
        "advanced",
        "unchanged",
        "complete",
        "exact-refusal",
        "exact-refusal-complete",
        "missing-report",
        "replacement-complete",
    ],
)
def test_bridge_recovers_the_same_accepted_lead_save_when_its_plan_becomes_stale(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reported_base: str
) -> None:
    """Only actual PR-base invalidation can displace the old, unwritten Carrier."""

    from investment_strategy import scheduled_agent_application_materialization as materialization
    from investment_strategy import scheduled_agent_validation_resource as resources

    repo, token = "owner/repo", cast(str, "fixture")
    issue = 322
    change = "restore-no-work-idle-discovery"
    source = bridge.WorkerRequest(issue, "lead", "resolve-question")
    replacement_create = reported_base == "replacement-complete"
    effect_complete = reported_base in {"complete", "exact-refusal-complete"}
    prior_grant = reported_base in {"exact-refusal", "exact-refusal-complete", "missing-report"}
    branch = f"agent/{change}" + ("-supersedes-352" if replacement_create else "")
    ref = f"refs/heads/{branch}"
    advanced, head, target = "a" * 40, "b" * 40, "c" * 40
    path = f"openspec/changes/{change}/proposal.md"
    preimage, replacement = "d" * 40, "e" * 40
    pr_number = 353
    worker_id, accepted_id, dispatch_id = 90, 92, 100
    worker_time, accept_time, dispatch_time = [f"2026-09-03T03:{m}:00Z" for m in (40, 41, 45)]
    materialize = {
        "operation": "application-materialize",
        "issue_number": issue,
        "expected_change": change,
        "change": change,
        "branch": branch,
        "base_sha": REVISION if replacement_create else head,
        "message": "Amend the existing proposal",
        "pr_number": None if replacement_create else pr_number,
        "files": [{"path": path, "blob_sha": replacement, "expected_sha": preimage}],
    }
    worker_json = {
        "issue_number": issue,
        "role": source.role,
        "action": source.action,
        "change": change,
        "result_kind": "ready-for-openspec-review",
        "evidence_ref": "resolved-open-question",
        "result_content": "Amend the existing proposal",
        "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(materialize)}],
    }
    worker = {
        **_trusted_connector_comment(
            worker_id,
            f"EFFECT_REQUEST\nAuthorization-Revision: {REVISION}\nWorker-Result-B64: "
            + base64.b64encode(json.dumps(worker_json).encode()).decode(),
        ),
        "created_at": worker_time,
        "updated_at": worker_time,
        "issue_url": f"https://api.github.com/repos/{repo}/issues/142",
    }
    accepted = _application_decision_comment(worker, comment_id=accepted_id)
    accepted.update(
        created_at=accept_time,
        updated_at=accept_time,
        issue_url=f"https://api.github.com/repos/{repo}/issues/{issue}",
    )
    accepted_digest = hashlib.sha256(cast(str, accepted["body"]).encode()).hexdigest()
    source_issue = {
        **_current_source_issue(),
        "number": issue,
        "body": f"Change: {change}",
        "labels": [{"name": f"action:{source.action}"}],
    }
    pr = {
        "number": pr_number,
        "state": "open",
        "merged": False,
        "draft": False,
        "title": f"OpenSpec: {change}",
        "body": f"Refs #{issue}\n\nChange: {change}",
        "head": {"ref": branch, "sha": head, "repo": {"full_name": repo}},
        "base": {"ref": "main", "sha": REVISION, "repo": {"full_name": repo}},
    }
    old_plan = carrier.make_carrier_plan(
        repository=repo,
        issue_number=issue,
        change=change,
        action=source.action,
        authorization_revision=REVISION,
        operation="pull-request-head-update",
        target={"repository": repo, "pull_request_number": pr_number, "ref": ref},
        expected={"ref": ref, "ref_sha": head, "pull_request": carrier.carrier_pr_identity(pr)},
        requested={
            "ref": ref,
            "sha": target,
            "expected_head_sha": head,
            "pull_request_number": pr_number,
            "force": False,
        },
        expected_postcondition={
            "ref": ref,
            "ref_sha": target,
            "pull_request_number": pr_number,
            "pull_request_head_sha": target,
            "state": "open",
            "merged": False,
        },
    )

    if replacement_create:
        request = materialization.find_materialization_payload(materialize, source)
        assert request is not None and request.pr_number is None
        old_plan = materialization._new_carrier_pr_plan(
            request,
            source,
            repository=repo,
            default_branch="main",
            authorization_revision=REVISION,
            revision=target,
        )

    def encoded(value: object) -> bytes:
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

    carrier_bytes = encoded(carrier.carrier_plan_document(old_plan))
    artifact_names = {997: "application-recovery-evidence", 999: "carrier-plan.json"}
    artifact_bytes = {999: carrier_bytes}

    def digest(raw: bytes) -> str:
        return f"sha256:{hashlib.sha256(raw).hexdigest()}"

    run = {
        "id": 777,
        "display_title": bridge.render_application_run_name(worker_id),
        "path": ".github/workflows/scheduled-agent-application.yml",
        "event": "issue_comment",
        "repository": {"full_name": repo},
        "head_repository": {"full_name": repo},
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "head_sha": REVISION,
        "created_at": "2026-09-03T03:40:05Z",
        "run_started_at": "2026-09-03T03:40:06Z",
        "updated_at": "2026-09-03T03:42:30Z",
    }
    dispatch = {
        **_trusted_connector_comment(
            dispatch_id, f"DISPATCH_REQUEST\nRequested-At: {dispatch_time}"
        ),
        "issue_url": worker["issue_url"],
        "created_at": dispatch_time,
        "updated_at": dispatch_time,
    }
    pr_base = REVISION if reported_base == "unchanged" else advanced
    live_head = target if effect_complete else head
    live_pr = {
        **pr,
        "base": {"ref": "main", "sha": pr_base, "repo": {"full_name": repo}},
        "head": {"ref": branch, "sha": live_head, "repo": {"full_name": repo}},
    }
    runtime_comments = [worker, dispatch]
    parents = {advanced: REVISION, head: REVISION, target: head}
    tree_ids = {REVISION: "4" * 40, advanced: "5" * 40, head: "6" * 40, target: "7" * 40}
    trees = {
        REVISION: {path: preimage, "README.md": "8" * 40},
        advanced: {path: preimage, "README.md": "9" * 40},
        head: {path: preimage, "README.md": "8" * 40, "src/work.py": "0" * 40},
        target: {path: replacement, "README.md": "8" * 40, "src/work.py": "0" * 40},
    }
    paths: list[str] = []

    def ancestry(revision: str) -> list[str]:
        return [*ancestry(parents[revision]), revision] if revision in parents else [revision]

    objects = {
        tree_ids[rev]: {
            "sha": tree_ids[rev],
            "truncated": False,
            "tree": [
                {"mode": "100644", "type": "blob", "path": name, "sha": blob}
                for name, blob in snapshot.items()
            ],
        }
        for rev, snapshot in trees.items()
    }
    commits = {
        rev: {
            "sha": rev,
            "tree": {"sha": tree_ids[rev]},
            "parents": [{"sha": parent}],
            "message": materialize["message"] if rev == target else "Other commit",
        }
        for rev, parent in parents.items()
    }
    reads = {
        "": {"full_name": repo, "default_branch": "main"},
        f"issues/{issue}": source_issue,
        f"issues/{issue}/comments": [accepted],
        "issues/142/comments": runtime_comments,
        f"issues/{issue}/timeline": [],
        "issues/142/timeline": [],
        f"pulls/{pr_number}": live_pr,
        "pulls": [live_pr],
        f"pulls/{pr_number}/files": [{"filename": path}, {"filename": "src/work.py"}],
        "git/ref/heads/main": {"object": {"sha": advanced}},
        f"git/ref/heads/{branch}": {"object": {"sha": live_head}},
        "actions/workflows/scheduled-agent-application.yml/runs": {
            "total_count": 1,
            "workflow_runs": [run],
        },
        "actions/runs/777": run,
        "actions/runs/777/attempts/1/jobs": {
            "total_count": 1,
            "jobs": [
                {
                    "id": 888,
                    "name": "apply",
                    "run_id": 777,
                    "run_attempt": 1,
                    "head_sha": REVISION,
                    "status": "completed",
                    "conclusion": "success",
                    "steps": [
                        {"name": step, "conclusion": "success"}
                        for step in (
                            "Upload exact application recovery evidence",
                            "Upload exact external carrier plan",
                        )
                    ],
                }
            ],
        },
        **{f"git/commits/{sha}": info for sha, info in commits.items()},
        **{f"git/trees/{sha}": info for sha, info in objects.items()},
    }

    def read(_repo: str, _token: str, endpoint: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET", endpoint
        paths.append(endpoint)
        route, _, query = endpoint.partition("?")
        if route == "issues/comments":
            return sorted((accepted, *runtime_comments), key=lambda c: cast(int, c["id"]))
        if route.startswith("issues/comments/"):
            by_id = {str(c["id"]): c for c in (accepted, *runtime_comments)}
            return by_id[route.rsplit("/", 1)[1]]
        if route in {"actions/runs/444/artifacts", "actions/runs/445/artifacts"}:
            run_id = int(route.split("/")[2])
            artifact_id = 996 if run_id == 444 else 995
            run_head = REVISION if run_id == 444 else advanced
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": artifact_id,
                        "name": "dispatch-result.json",
                        "expired": False,
                        "digest": digest(artifact_bytes[artifact_id]),
                        "workflow_run": {"id": run_id, "head_sha": run_head},
                    }
                ],
            }
        if route == "actions/runs/777/artifacts":
            return {
                "total_count": len(artifact_names),
                "artifacts": [
                    {
                        "id": aid,
                        "name": artifact_names[aid],
                        "expired": False,
                        "digest": digest(raw),
                        "workflow_run": {"id": 777, "head_sha": REVISION},
                    }
                    for aid, raw in artifact_bytes.items()
                    if aid in artifact_names
                ],
            }
        if route.startswith("contents/"):
            file = route.removeprefix("contents/")
            blob = trees[parse_qs(query)["ref"][0]].get(file)
            return {"type": "file", "sha": blob} if blob is not None else None
        if route.startswith("compare/"):
            left, right = route.removeprefix("compare/").split("...")
            fork = next(rev for rev in reversed(ancestry(left)) if rev in ancestry(right))
            ahead = [rev for rev in ancestry(right) if rev not in ancestry(left)]
            behind = [rev for rev in ancestry(left) if rev not in ancestry(right)]
            status = (
                ("diverged" if behind else "ahead")
                if ahead
                else ("behind" if behind else "identical")
            )
            paths_changed = sorted(trees[fork].keys() | trees[right].keys())
            return {
                "status": status,
                "base_commit": {"sha": left},
                "merge_base_commit": {"sha": fork},
                "ahead_by": len(ahead),
                "behind_by": len(behind),
                "total_commits": len(ahead),
                "commits": [commits[rev] for rev in ahead],
                "files": [
                    {"filename": name, "status": "modified" if name in trees[fork] else "added"}
                    for name in paths_changed
                    if trees[fork].get(name) != trees[right].get(name)
                ],
            }
        return reads[route]

    def download(_repo: str, _token: str, route: str) -> bytes:
        paths.append(route)
        return artifact_bytes[int(route.split("/")[2])]

    # Inject read adapters, not a precomputed admission, qualified Plan, or continuation.
    qualify = bridge.qualify_application_completion
    continuation_body = bridge._application_continuation_body
    monkeypatch.setattr(
        bridge, "qualify_application_completion", lambda *a, **kw: qualify(*a, read=read, **kw)
    )
    monkeypatch.setattr(
        bridge, "_application_continuation_body", lambda **kw: continuation_body(read=read, **kw)
    )
    monkeypatch.setattr(bridge, "_github_json", read)
    monkeypatch.setattr(application, "_github_json", read)
    monkeypatch.setattr(materialization, "_github_json", read)
    monkeypatch.setattr(resources, "_github_json", read)
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", download)
    recovery_path = tmp_path / "recovery.json"
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "application-outputs"))
    assert application._write_application_recovery_evidence(
        str(recovery_path),
        result=application.ApplyResult(False, "carrier_required", carrier_plan=old_plan),
        repository=repo,
        token=token,
        source=source,
        request_comment_id=worker_id,
        trigger_comment_id=worker_id,
        authorization_revision=REVISION,
        current_revision=REVISION,
        run_attempt=1,
        continuation=None,
        predecessor=None,
    )
    artifact_bytes[997] = recovery_path.read_bytes()
    recovery = json.loads(artifact_bytes[997])
    if not replacement_create:
        proof = materialization.prove_materialization(
            materialize,
            source,
            repository=repo,
            token=token,
            current_revision=advanced,
            default_branch="main",
            accepted_authorization_revision=REVISION,
            allow_pending_continuation=True,
            accepted_intent=True,
        )
        assert proof.disposition == ("COMPLETE" if effect_complete else "INCOMPLETE"), (
            proof.reason,
            paths,
        )
        if effect_complete:
            assert proof.witness is not None and proof.witness.revision == target
    if effect_complete or prior_grant or replacement_create:
        original_recovery = application.read_application_recovery_artifact(
            repo,
            "fixture",
            run_id=777,
            run_attempt=1,
            job_id=888,
            request_comment_id=worker_id,
            accepted_decision_sha256=accepted_digest,
            read=read,
            artifact_reader=download,
            strict_read=True,
        )
        assert original_recovery is not None
        outcome = _carrier_outcome_fixture(
            old_plan,
            original_recovery,
            carrier_artifact_id=999,
            carrier_artifact_digest=digest(carrier_bytes),
        )
        old_continuation = application.render_application_continuation_request(
            repository=repo,
            issue_number=issue,
            original_request_comment_id=worker_id,
            accepted_decision_sha256=accepted_digest,
            predecessor_run_id=777,
            predecessor_run_attempt=1,
            predecessor_job_id=888,
            predecessor_artifact_id=997,
            predecessor_artifact_digest=digest(artifact_bytes[997]),
            failure_evidence_sha256=original_recovery.failure_evidence_sha256,
            recovery_episode_sha256=original_recovery.recovery_episode_sha256,
        )
        if prior_grant:
            prior_time = "2026-09-03T03:43:00Z"
            prior = {
                **_trusted_connector_comment(97, f"DISPATCH_REQUEST\nRequested-At: {prior_time}"),
                "issue_url": worker["issue_url"],
                "created_at": prior_time,
                "updated_at": prior_time,
            }
            runtime_comments.insert(1, prior)
            old_dispatch = {
                **run,
                "id": 444,
                "workflow_id": 441,
                "display_title": bridge.render_dispatch_run_name(97),
                "path": ".github/workflows/scheduled-agent-bridge.yml",
                "created_at": prior_time,
                "run_started_at": "2026-09-03T03:43:01Z",
                "updated_at": "2026-09-03T03:43:40Z",
            }
            reads["actions/workflows/scheduled-agent-bridge.yml/runs"] = {
                "total_count": 1,
                "workflow_runs": [old_dispatch],
            }
            artifact_bytes[996] = bridge.render_dispatch_result_document(
                request_comment_id=97,
                default_branch_revision=REVISION,
                decision=replace(
                    _decision("FAIL_CLOSED"), reason="application-completion-carrier-required"
                ),
                application_continuation=old_continuation,
                qualified_carrier=carrier.QualifiedCarrierPlan(
                    worker_id, 777, 1, 999, digest(carrier_bytes), old_plan
                ),
            ).encode()
            outcome = replace(
                outcome,
                outcome="REFUSED",
                mutation_status="NO_WRITE",
                precondition="MISMATCH",
                observed_precondition_json=encoded(
                    {
                        **old_plan.expected,
                        "pull_request": carrier.carrier_pr_identity(
                            {**live_pr, "head": pr["head"]}
                        ),
                    }
                ).decode(),
                postcondition="INCOMPLETE",
                unfinished_boundary="precondition-read",
                failure_code="precondition-mismatch",
                failure_summary="reported pull request base changed",
            )
        if reported_base != "missing-report":
            runtime_comments.insert(
                -1,
                {
                    **_trusted_connector_comment(
                        98, carrier.render_carrier_outcome_report(outcome)
                    ),
                    "issue_url": worker["issue_url"],
                    "created_at": "2026-09-03T03:44:00Z",
                    "updated_at": "2026-09-03T03:44:00Z",
                },
            )
    paths.clear()
    preflight = acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=issue,
                state="open",
                change=change,
                routing=("lead", "resolve-question"),
                created_order=1,
                authoritative=True,
                current_state_provenance=ObservationProvenance.INDETERMINATE,
            ),
        ),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
    )
    monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_args: preflight)
    monkeypatch.setenv("GITHUB_REPOSITORY", repo)
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    event_path, output_path, result_path = (
        tmp_path / "event.json",
        tmp_path / "output",
        tmp_path / "result.json",
    )
    event = _event(comment_id=dispatch_id, body=cast(str, dispatch["body"]))
    event["comment"] = dispatch
    event_path.write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue-comment-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            advanced,
            "--github-output",
            str(output_path),
            "--result-payload",
            str(result_path),
        ],
    )

    assert bridge.main() == 0
    result = bridge.parse_dispatch_result_document(result_path.read_bytes())
    assert result.disposition == "FAIL_CLOSED", paths
    assert result.issue_number is None and result.role is None and result.action is None
    assert "actions/artifacts/997/zip" in paths and "actions/artifacts/999/zip" in paths, (
        result.reason,
        paths,
    )
    if reported_base == "unchanged":
        assert result.reason == "application-completion-carrier-required"
        assert result.qualified_carrier is not None and result.qualified_carrier.plan == old_plan
        return
    assert result.qualified_carrier is None, (
        "recovery must not reissue an invalidated or completed Plan"
    )
    if reported_base == "missing-report":
        assert result.application_continuation is None
        assert result.reason == "application-completion-carrier-outcome-missing"
        return
    assert result.reason == "application-completion-continuation-required"
    assert result.application_continuation is not None
    continuation = application.parse_application_continuation_request(
        result.application_continuation
    )
    assert continuation is not None
    assert continuation == application.parse_application_continuation_request(
        application.render_application_continuation_request(
            repository=repo,
            issue_number=issue,
            original_request_comment_id=worker_id,
            accepted_decision_sha256=accepted_digest,
            predecessor_run_id=777,
            predecessor_run_attempt=1,
            predecessor_job_id=888,
            predecessor_artifact_id=997,
            predecessor_artifact_digest=digest(artifact_bytes[997]),
            failure_evidence_sha256=cast(str, recovery["failure_evidence_sha256"]),
            recovery_episode_sha256=cast(str, recovery["recovery_episode_sha256"]),
        )
    )
    if reported_base in {"exact-refusal", "exact-refusal-complete", "replacement-complete"}:
        if prior_grant:
            artifact_bytes[995] = result_path.read_bytes()
            reads["actions/workflows/scheduled-agent-bridge.yml/runs"] = {
                "total_count": 2,
                "workflow_runs": [
                    old_dispatch,
                    {
                        **old_dispatch,
                        "id": 445,
                        "display_title": bridge.render_dispatch_run_name(dispatch_id),
                        "head_sha": advanced,
                        "created_at": dispatch_time,
                        "run_started_at": "2026-09-03T03:45:01Z",
                        "updated_at": "2026-09-03T03:45:40Z",
                    },
                ],
            }
        runtime_comments.append(_trusted_connector_comment(101, result.application_continuation))
        admission: list[Mapping[str, object] | None] = []
        predecessor = application.qualify_application_continuation_predecessor(
            repo,
            token,
            continuation,
            transport_issue_number=142,
            current_comment_id=101,
            current_revision=advanced,
            default_branch="main",
            read=read,
            artifact_reader=download,
            on_lead_carrier_admission=admission.append,
        )
        assert predecessor is not None, "real Application must preserve the authorized continuation"
        if replacement_create:
            assert admission == []
        else:
            assert admission == [None if effect_complete else carrier.carrier_pr_identity(live_pr)]


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("current", "PENDING"),
        ("exact-refusal", "BASE_REFUSED"),
        ("lagging-base", "BASE_REFUSED"),
        ("lag-with-no-report", "BLOCKED"),
        ("missing", "BLOCKED"),
        ("edited", "BLOCKED"),
        ("ambiguous", "BLOCKED"),
        ("wrong-runtime", "BLOCKED"),
        ("wrong-base-ref", "BLOCKED"),
        ("further-advance", "BASE_REFUSED"),
        ("rollover", "BASE_REFUSED"),
        ("changed-pr", "BLOCKED"),
        ("unknown", "BLOCKED"),
        ("effect", "COMPLETE"),
        ("effect-after-no-write", "BLOCKED"),
        ("legacy-implementation-bound-complete", "COMPLETE"),
        ("legacy-archive-bound-complete", "COMPLETE"),
        ("legacy-archive-rollover-bound-complete", "COMPLETE"),
        ("legacy-archive-wrong-shard-bound-complete", "BLOCKED"),
        ("legacy-archive-edited-bound-complete", "BLOCKED"),
        ("legacy-archive-missing-outcome", "COMPLETE"),
        ("legacy-archive-ancestor-missing-outcome", "COMPLETE"),
        ("legacy-archive-different-tree-missing-outcome", "BLOCKED"),
        ("legacy-archive-unknown-held", "BLOCKED"),
        ("legacy-archive-unavailable-tree-missing-outcome", "BLOCKED"),
        ("wrong-effect", "BLOCKED"),
    ],
)
def test_split_merge_carrier_uses_exact_refusal_or_git_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str, expected: str
) -> None:
    """A real Git-integrated tree, merged commit and independently moved main."""
    import shutil
    import subprocess

    rollover = variant in {"rollover", "legacy-archive-rollover-bound-complete"}
    executable = shutil.which("git")
    assert executable is not None

    def git(*args: str) -> str:
        return subprocess.check_output(  # noqa: S603 - generated local fixture arguments
            [executable, *args], cwd=tmp_path, stderr=subprocess.PIPE, text=True
        ).strip()

    def save(path: str, content: str) -> str:
        (tmp_path / path).write_text(content, encoding="utf-8")
        git("add", path)
        git("commit", "-m", path)
        return git("rev-parse", "HEAD")

    git("init", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    base = save("common", "same\n")
    ancestor = variant == "legacy-archive-ancestor-missing-outcome"
    if ancestor:
        old_default = save("old", "initial integration base\n")
    git("switch", "-c", "agent/first-change")
    head = save("feature", "implementation\n")
    git("switch", "main")
    if not ancestor:
        old_default = save("old", "initial integration base\n")
    tree = git("merge-tree", "--write-tree", old_default, head)
    git("merge", "--no-ff", "agent/first-change", "-m", "Merge reviewed work")
    merged = git("rev-parse", "HEAD")
    assert git("rev-parse", "HEAD^{tree}") == tree
    git("reset", "--hard", old_default)
    new_default = save("new", "legitimate unrelated advance\n")
    new_tree = git("merge-tree", "--write-tree", new_default, head)
    further_default = save("further", "additional independent advance\n")
    assert new_tree != tree and old_default != base

    def pr(revision: str, *, settled: bool = False) -> dict[str, object]:
        return {
            "number": 530,
            "state": "closed" if settled else "open",
            "merged": settled,
            "draft": False,
            "title": "Original implementation",
            "body": "Refs #322",
            "head": {
                "ref": "agent/first-change",
                "sha": head,
                "repo": {"full_name": "owner/repo"},
            },
            "base": {
                "ref": "main",
                "sha": base if variant.startswith("lag") else revision,
                "repo": {"full_name": "owner/repo"},
            },
            "merge_commit_sha": merged if settled else None,
            "merged_at": "2026-12-07T00:00:05Z" if settled else None,
        }

    plan = carrier.make_carrier_plan(
        repository="owner/repo",
        issue_number=322,
        change="first-change",
        action="merge-archive-pr"
        if variant.startswith("legacy-archive")
        else "merge-implementation-pr",
        authorization_revision=old_default,
        operation="pull-request-merge",
        target={"pull_request_number": 530},
        expected={"pull_request": carrier.carrier_pr_identity(pr(old_default))},
        requested={"expected_head_sha": head, "merge_method": "merge"},
        expected_postcondition={
            "pr": 530,
            "state": "closed",
            "merged": True,
            "head_sha": head,
            **(
                {}
                if variant.startswith("legacy-")
                else {
                    "merged_tree_sha": tree,
                    "merged_parents": [old_default, head],
                }
            ),
        },
    )
    original = _effect_request_comment(
        comment_id=90,
        created_at="2026-12-07T00:00:01Z",
        action=plan.action,
        role="executor",
        result_kind="merged",
        issue_number=322,
        change=plan.change,
        authorization_revision=old_default,
    )
    decision = _application_decision_comment(original)
    decision_body = cast(str, decision["body"])
    record = application.parse_application_decision(decision_body)
    assert record is not None
    accepted_digest = hashlib.sha256(decision_body.encode()).hexdigest()
    recovery = _qualified_recovery_fixture(
        artifact_id=997, accepted_decision_sha256=accepted_digest
    )
    recovery = replace(
        recovery,
        document={
            **recovery.document,
            "failure_evidence": {
                "carrier_plan_id": plan.plan_id,
                "unfinished_boundary": "carrier-required",
                "reason": "carrier_required",
                "mutation_status": "not-complete",
                "completed_effect_indexes": [],
                "completed_effect_sha256": [],
            },
        },
    )
    plan_bytes = json.dumps(carrier.carrier_plan_document(plan)).encode()
    digest = f"sha256:{hashlib.sha256(plan_bytes).hexdigest()}"
    qualified = carrier.QualifiedCarrierPlan(90, 777, 1, 999, digest, plan)
    reported_pr = pr(new_default)
    if variant == "wrong-base-ref":
        cast(dict[str, object], reported_pr["base"])["ref"] = "other"
    report = replace(
        _carrier_outcome_fixture(
            plan,
            recovery,
            carrier_artifact_id=999,
            carrier_artifact_digest=qualified.artifact_digest,
            outcome="REFUSED",
        ),
        precondition="MISMATCH",
        observed_precondition_json=json.dumps(
            {"pull_request": carrier.carrier_pr_identity(reported_pr)},
            sort_keys=True,
            separators=(",", ":"),
        ),
        unfinished_boundary="precondition-read",
        failure_code="precondition-mismatch",
    )
    if variant == "lagging-base":
        report = replace(report, precondition="MATCH", failure_code="connector-refused")
    if variant.endswith("-bound-complete"):
        report = replace(
            report,
            outcome="COMPLETE",
            mutation_status="COMPLETED",
            precondition="MATCH",
            observed_precondition_json=json.dumps(
                dict(plan.expected), sort_keys=True, separators=(",", ":")
            ),
            postcondition="COMPLETE",
            unfinished_boundary="none",
            failure_code="none",
            failure_summary="none",
        )
    if variant in {"unknown", "legacy-archive-unknown-held"}:
        report = replace(
            report,
            outcome="UNKNOWN",
            mutation_status="UNKNOWN",
            precondition="MATCH",
            observed_precondition_json=json.dumps(
                dict(plan.expected), sort_keys=True, separators=(",", ":")
            ),
            postcondition="UNKNOWN",
            unfinished_boundary="carrier-operation",
            failure_code="write-outcome-unknown",
        )
    runtime_url = "https://api.github.com/repos/owner/repo/issues/99"
    row = {
        **_trusted_connector_comment(92, carrier.render_carrier_outcome_report(report)),
        "created_at": "2026-12-07T00:00:10Z",
        "updated_at": ("2026-12-07T00:00:11Z" if "edited" in variant else "2026-12-07T00:00:10Z"),
        "issue_url": (
            runtime_url + "9"
            if variant in {"wrong-runtime", "legacy-archive-wrong-shard-bound-complete"}
            else runtime_url
        ),
    }
    rows: tuple[Mapping[str, object], ...] = (row,)
    if variant in {
        "missing",
        "current",
        "effect",
        "wrong-effect",
        "lag-with-no-report",
    } or variant.endswith("-missing-outcome"):
        rows = ()
    elif variant == "ambiguous":
        rows += ({**row, "id": 93},)

    settled = variant in {"effect", "wrong-effect", "effect-after-no-write"} or (
        variant.startswith("legacy-") and variant != "legacy-archive-unknown-held"
    )
    revision = (
        merged
        if settled
        else old_default
        if variant == "current"
        else further_default
        if variant == "further-advance"
        else new_default
    )

    def read(_repo: str, _token: str, path: str) -> object:
        if path == "pulls/530":
            current = pr(revision, settled=settled)
            return (
                {**current, "title": "Different PR title"} if variant == "changed-pr" else current
            )
        if path == "git/ref/heads/main":
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": revision}}
        if path == f"git/commits/{merged}":
            actual_tree = git("rev-parse", f"{merged}^{{tree}}")
            return {
                "sha": merged,
                "tree": {
                    "sha": new_tree
                    if variant in {"wrong-effect", "legacy-archive-different-tree-missing-outcome"}
                    else actual_tree
                },
                "parents": [
                    {"sha": part} for part in git("show", "-s", "--format=%P", merged).split()
                ],
            }
        if path == f"git/commits/{head}":
            return {"sha": head, "tree": {"sha": git("rev-parse", f"{head}^{{tree}}")}}
        if path == f"compare/{old_default}...{head}":
            common = git("merge-base", old_default, head)
            return {
                "status": "ahead" if common == old_default else "diverged",
                "behind_by": 0 if common == old_default else 1,
                "base_commit": {"sha": old_default},
                "merge_base_commit": {"sha": common},
            }
        if path == f"compare/{old_default}...{revision}":
            assert git("merge-base", old_default, revision) == old_default
            return {"status": "ahead", "base_commit": {"sha": old_default}}
        raise AssertionError(path)

    # Use the existing production completion selector; only live GitHub
    # inventory/bytes transport is stubbed. It must not hand off the old Plan
    # again, nor block an exact terminal refusal with a qualified prior grant.
    previous_dispatch = json.loads(_carrier_dispatch_result_bytes(qualified))
    previous_dispatch["default_branch_revision"] = old_default
    previous_dispatch["application_continuation"] = continuation = (
        bridge.render_application_continuation_request(
            repository=plan.repository,
            issue_number=plan.issue_number,
            original_request_comment_id=record.request_comment_id,
            accepted_decision_sha256=accepted_digest,
            predecessor_run_id=recovery.run_id,
            predecessor_run_attempt=recovery.run_attempt,
            predecessor_job_id=recovery.job_id,
            predecessor_artifact_id=recovery.artifact_id,
            predecessor_artifact_digest=recovery.artifact_digest,
            failure_evidence_sha256=recovery.failure_evidence_sha256,
            recovery_episode_sha256=recovery.recovery_episode_sha256,
        )
    )
    previous_bytes = json.dumps(previous_dispatch).encode()
    fallback = _carrier_completion_reader(carrier_digest=digest, dispatch_bytes=previous_bytes)
    prior_source = {
        **_trusted_connector_comment(91, "DISPATCH_REQUEST\nRequested-At: 2026-12-07T00:00:05Z"),
        "created_at": "2026-12-07T00:00:05Z",
        "updated_at": "2026-12-07T00:00:05Z",
        "issue_url": runtime_url,
    }
    continuation_shard = 100 if rollover else 99
    current_source = {
        **_trusted_connector_comment(94, "DISPATCH_REQUEST\nRequested-At: 2026-12-07T00:00:15Z"),
        "created_at": "2026-12-07T00:00:15Z",
        "updated_at": "2026-12-07T00:00:15Z",
        "issue_url": f"https://api.github.com/repos/owner/repo/issues/{continuation_shard}",
    }
    app_run = {
        "id": 777,
        "display_title": bridge.render_application_run_name(90),
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "head_sha": old_default,
        "head_branch": "main",
        "updated_at": "2026-12-07T00:00:04Z",
        **({"created_at": "2026-12-07T00:00:02Z"} if rollover else {}),
        "event": "issue_comment",
        "repository": {"full_name": "owner/repo"},
        "head_repository": {"full_name": "owner/repo"},
        "path": ".github/workflows/scheduled-agent-application.yml",
    }
    dispatch_run = {
        "id": 555,
        "workflow_id": 600,
        "display_title": bridge.render_dispatch_run_name(91),
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "head_sha": old_default,
        "head_branch": "main",
        "created_at": "2026-12-07T00:00:06Z",
        "run_started_at": "2026-12-07T00:00:07Z",
        "updated_at": "2026-12-07T00:00:08Z",
        "event": "issue_comment",
        "repository": {"full_name": "owner/repo"},
        "head_repository": {"full_name": "owner/repo"},
        "path": ".github/workflows/scheduled-agent-bridge.yml",
    }

    continuation_dispatch_run = {
        **dispatch_run,
        "id": 557,
        "display_title": bridge.render_dispatch_run_name(94),
        "head_sha": revision,
        "created_at": "2026-12-07T00:00:16Z",
        "run_started_at": "2026-12-07T00:00:17Z",
        "updated_at": "2026-12-07T00:00:18Z",
    }
    continuation_dispatch_bytes = (
        json.dumps(
            {
                **previous_dispatch,
                "request_comment_id": 94,
                "default_branch_revision": revision,
                "reason": "application-completion-continuation-required",
                "qualified_carrier": None,
            }
        )
        .replace(', "qualified_carrier": null', "")
        .encode()
    )
    continuation_dispatch_digest = hashlib.sha256(continuation_dispatch_bytes).hexdigest()
    at_application_ingress = False

    def machine_read(repo: str, token: str, path: str) -> object:
        if path.startswith("actions/workflows/scheduled-agent-application.yml/runs?"):
            return {"total_count": 1, "workflow_runs": [app_run]}
        if path.startswith("issues/comments?") and rollover:
            return list(runtime_comments)
        if path == "actions/runs/777":
            return app_run
        if path.startswith("actions/workflows/scheduled-agent-bridge.yml/runs?"):
            if "event=issue_comment" not in path:
                raise AssertionError(path)
            runs = [] if variant == "current" else [dispatch_run]
            if at_application_ingress:
                runs.append(continuation_dispatch_run)
            return {"total_count": len(runs), "workflow_runs": runs}
        if path in (
            "actions/runs/777/artifacts?per_page=100",
            "actions/runs/555/artifacts?per_page=100",
        ):
            doc = cast(dict[str, Any], fallback(repo, token, path))
            doc["artifacts"][0]["workflow_run"]["head_sha"] = old_default
            return doc
        if path == "actions/runs/557/artifacts?per_page=100":
            return {
                "total_count": 1,
                "artifacts": [
                    {
                        "id": 558,
                        "name": "dispatch-result.json",
                        "expired": False,
                        "workflow_run": {"id": 557, "head_sha": revision},
                        "digest": f"sha256:{continuation_dispatch_digest}",
                    }
                ],
            }
        if path == "actions/runs/777/attempts/1/jobs":
            doc = cast(dict[str, Any], fallback(repo, token, path))
            doc["jobs"][0]["status"] = "completed"
            doc["jobs"][0]["conclusion"] = "success"
            return doc
        return read(repo, token, path)

    def artifact_read(_repo: str, _token: str, path: str) -> bytes:
        return {
            "actions/artifacts/999/zip": plan_bytes,
            "actions/artifacts/556/zip": previous_bytes,
            "actions/artifacts/558/zip": continuation_dispatch_bytes,
        }[path]

    def native_projection(
        _repo: str, _token: str, *, head: str, default: str
    ) -> tuple[str, SimpleNamespace]:
        if variant == "legacy-archive-unavailable-tree-missing-outcome":
            raise RuntimeError("fixture native object unavailable")
        return git("merge-base", default, head), SimpleNamespace(
            tree=git("merge-tree", "--write-tree", default, head)
        )

    monkeypatch.setattr(bridge, "native_openspec_integration", native_projection)
    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_merge_acceptance.native_openspec_integration",
        native_projection,
        raising=False,
    )
    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: recovery)
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", artifact_read)
    runtime_comments = (
        (prior_source, *rows, current_source) if variant != "current" else (current_source,)
    )
    completion = bridge._application_job(
        "owner/repo",
        "unused",
        90,
        read=machine_read,
        record=record,
        accepted_decision_sha256=recovery.accepted_decision_sha256,
        recent_comments=runtime_comments,
        current_dispatch_request_comment_id=94,
        current_revision=revision,
    )
    if expected in {"BASE_REFUSED", "COMPLETE"}:
        assert completion.state == "RESUMABLE", completion
        assert completion.reason == "application-completion-continuation-required"
        assert completion.qualified_carrier is None
    elif expected == "PENDING":
        assert completion.state == "RESUMABLE", completion
        assert completion.reason == "application-completion-carrier-required"
        assert completion.qualified_carrier == qualified
    else:
        assert completion.state == "INVALID", completion
        assert completion.qualified_carrier is None

    # Exercise Application's independent re-admission from the same wire data.
    recovery = replace(recovery, document={**recovery.document, "trigger_comment_id": 90})
    admitted = []
    completed: list[carrier.SettledMergeCarrier] = []
    allowed = bridge.qualify_merge_carrier_continuation(
        "owner/repo",
        "unused",
        record=record,
        recovery=recovery,
        current_revision=revision,
        default_branch="main",
        continuation_correlation=report.continuation_correlation,
        current_comment_id=94,
        runtime_comments=(current_source,) if rollover else runtime_comments,
        read=machine_read,
        artifact_reader=artifact_read,
        on_refusal=lambda returned, pr_view: admitted.append((returned, pr_view)),
        on_complete=completed.append,
    )
    assert allowed is (expected in {"BASE_REFUSED", "COMPLETE"})
    assert admitted == (
        [(qualified, carrier.carrier_pr_identity(reported_pr))]
        if expected == "BASE_REFUSED"
        else []
    )

    assert completed == (
        [carrier.SettledMergeCarrier(qualified, merged, tree)] if expected == "COMPLETE" else []
    )

    if expected != "BASE_REFUSED":
        return

    if rollover:
        formal = _formal_frontier_comment(
            80,
            action="review-implementation",
            role="reviewer",
            result="pass",
            successor="Executor / merge-implementation-pr",
            request_id=71,
            change=plan.change,
            issue_number=322,
            revision=old_default,
        )
        stamp = "2026-12-06T23:59:00Z"
        formal["created_at"] = formal["updated_at"] = stamp
        formal["body"] = str(formal["body"]).replace("ACTION_RESULT", "REVIEW_RESULT")
        decision.update(created_at="2026-12-07T00:00:03Z", updated_at="2026-12-07T00:00:03Z")
        original.update(issue_url=runtime_url, updated_at=original["created_at"])
        issue = dict(
            _current_source_issue(),
            number=322,
            body="Change: " + plan.change,
            labels=[{"name": "action:merge-implementation-pr"}, {"name": "human:approved"}],
        )
        timeline = _frontier_lifecycle([(80, "review-implementation", "merge-implementation-pr")])
        for item, t in zip(
            timeline, (stamp, "2026-12-06T23:59:01Z", "2026-12-06T23:59:01Z"), strict=True
        ):
            item["created_at"] = t

        unrelated = {
            **_trusted_connector_comment(
                93, "DISPATCH_REQUEST\nRequested-At: 2026-12-07T00:00:13Z"
            ),
            "issue_url": "https://api.github.com/repos/owner/repo/issues/101",
            "created_at": "2026-12-07T00:00:13Z",
            "updated_at": "2026-12-07T00:00:13Z",
        }

        def read_outer(repo: str, token: str, path: str) -> object:
            if path.startswith("issues/322/comments?"):
                return [formal, decision]
            if path.startswith("issues/322/timeline?"):
                return timeline
            if path.startswith(f"issues/{continuation_shard}/comments?"):
                return [current_source]
            if path.startswith("issues/comments?"):
                return [original, *runtime_comments, unrelated]
            if path == "issues/322":
                return issue
            return machine_read(repo, token, path)

        outer = bridge.qualify_application_completion(
            "owner/repo",
            "unused",
            source=bridge.WorkerRequest(322, record.role, record.action),
            current_revision=revision,
            read=read_outer,
            current_dispatch_request_comment_id=94,
            current_dispatch_issue_number=continuation_shard,
            now=datetime(2026, 12, 7, 0, 1, tzinfo=UTC),
        )
        assert outer.state == "RESUMABLE", outer
        assert outer.reason == "application-completion-continuation-required"

    # Feed the real continuation to the native Application program. Replace
    # GitHub transport, not its admission, route mutation, or effect planner.
    at_application_ingress = True
    ingress = _trusted_connector_comment(95, continuation)
    formal_comments = [decision]
    writes: list[tuple[str, str]] = []
    labels = ["human:approved", "action:merge-implementation-pr"]

    def api(
        repo: str,
        token: str,
        path: str,
        *,
        method: str = "GET",
        allow_not_found: bool = False,
        payload: Mapping[str, object] | None = None,
    ) -> object:
        if method != "GET":
            writes.append((method, path))
            assert payload is not None
            if method == "POST" and path == "issues/322/comments":
                saved = {
                    "id": 1200,
                    "body": payload["body"],
                    "user": {"login": "github-actions[bot]"},
                    "performed_via_github_app": {"slug": "github-actions"},
                }
                formal_comments.append(saved)
                return saved
            if method == "PATCH" and path == "issues/322":
                labels[:] = cast(list[str], payload["labels"])
            else:
                pytest.fail(f"unexpected mutation: {method} {path}")
        if path == "issues/322":
            return {
                "number": 322,
                "state": "open",
                "title": "Workflow #322",
                "created_at": "2026-12-07T00:00:00Z",
                "closed_at": None,
                "body": "Change: first-change",
                "labels": [{"name": label} for label in labels],
            }
        if path == "issues/comments/90":
            return original
        if path == "issues/comments/1200":
            return formal_comments[-1]
        return machine_read(repo, token, path)

    def comments(_repo: str, _token: str, path: str) -> tuple[Mapping[str, object], ...]:
        if path.startswith("issues/322/comments"):
            return tuple(formal_comments)
        if path.startswith(f"issues/{continuation_shard}/comments"):
            return (current_source, ingress) if rollover else (*runtime_comments, ingress)
        raise AssertionError(path)

    def dispatch(_preflight: object) -> object:
        role, action = (
            ("executor", "merge-implementation-pr")
            if "action:merge-implementation-pr" in labels
            else ("lead", "resolve-question")
        )
        return SimpleNamespace(
            disposition="AUTHORIZE", selected_issue_id=322, selected_routing=(role, action)
        )

    monkeypatch.setattr(application, "_github_json", api)
    monkeypatch.setattr(application, "_paged_github_list", comments)
    monkeypatch.setattr(application, "read_github_artifact_bytes", artifact_read)
    monkeypatch.setattr(
        application, "_read_bound_continuation_predecessor", lambda *_args, **_kwargs: recovery
    )
    monkeypatch.setattr(application, "_fresh_event_observation", lambda *_args: False)
    monkeypatch.setattr(application, "acquire_current_github_preflight", lambda *_args: object())
    monkeypatch.setattr(application, "classify_dispatch", dispatch)
    monkeypatch.setattr(
        application, "_find_application_decision_from_current_frontier", lambda **_kwargs: record
    )
    monkeypatch.setattr(
        application,
        "run_guarded_effect_application",
        lambda *_args, **_kwargs: pytest.fail(
            "REFUSED Carrier cannot re-enter the old Effect runner"
        ),
    )
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "created",
                "issue": {"number": continuation_shard},
                "comment": ingress,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", plan.repository)
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "application-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            revision,
            "--default-branch",
            "main",
        ],
    )
    assert application._main_unprotected(application.ApplicationExceptionContext()) == 0
    assert writes == [("POST", "issues/322/comments"), ("PATCH", "issues/322")]
    assert labels == ["human:approved", "action:resolve-question"]
    assert formal_comments[0] == decision
    body = cast(str, formal_comments[-1]["body"])
    assert body.startswith("APPLICATION_RECOVERY\n")
    assert f"Accepted-Decision-SHA256: {accepted_digest}" in body
    assert f"Failure-Evidence-SHA256: {recovery.failure_evidence_sha256}" in body


def test_outer_dispatch_rejects_two_current_merge_accepts() -> None:
    source = bridge.WorkerRequest(138, "executor", "merge-implementation-pr")
    change = "merge-independent-probe"
    role = source.role
    action = source.action
    old, competitor = [
        _effect_request_comment(
            comment_id=cid,
            created_at=stamp,
            role=role,
            action=action,
            result_kind="merged",
            change=change,
        )
        for cid, stamp in [(654, "2026-09-18T02:01:00Z"), (655, "2026-09-18T02:02:00Z")]
    ]
    decisions = [
        dict(
            _application_decision_comment(request, comment_id=cid),
            created_at=stamp,
            updated_at=stamp,
        )
        for request, cid, stamp in [
            (old, 700, "2026-09-18T02:01:43Z"),
            (competitor, 701, "2026-09-18T02:02:42Z"),
        ]
    ]
    passed = _formal_frontier_comment(
        620,
        action="review-implementation",
        role="reviewer",
        result="pass",
        successor="Executor / merge-implementation-pr",
        request_id=610,
        change=change,
    )
    passed["created_at"] = passed["updated_at"] = "2026-09-18T02:00:00Z"
    passed["body"] = str(passed["body"]).replace("ACTION_RESULT", "REVIEW_RESULT")
    current = dict(
        _current_source_issue(),
        body="Change: " + change,
        labels=[{"name": "action:" + action}, {"name": "human:approved"}],
    )
    timeline = _frontier_lifecycle([(620, "review-implementation", action)])
    for row, stamp in zip(
        timeline,
        ["2026-09-18T02:00:00Z", "2026-09-18T02:00:03Z", "2026-09-18T02:00:03Z"],
        strict=True,
    ):
        row["created_at"] = stamp
    old.update(issue_url="https://api.github.com/repos/owner/repo/issues/99")
    competitor.update(issue_url="https://api.github.com/repos/owner/repo/issues/99")
    dispatcher = dict(
        _trusted_connector_comment(706, "DISPATCH_REQUEST\nRequested-At: 2026-09-18T02:04:00Z"),
        issue_url="https://api.github.com/repos/owner/repo/issues/99",
        created_at="2026-09-18T02:04:00Z",
        updated_at="2026-09-18T02:04:00Z",
    )

    def read(repo: str, token: str, path: str) -> object:
        if path.startswith("issues/comments?"):
            return [old, competitor, dispatcher]
        if path.startswith("issues/99/comments?"):
            return [old, competitor, dispatcher]
        if path.startswith("issues/138/comments?"):
            return [passed, *decisions]
        if path.startswith("issues/138/timeline?"):
            return timeline
        if path == "issues/138":
            return current
        if path.startswith("actions/workflows/"):
            return {"total_count": 0, "workflow_runs": []}
        raise AssertionError(path)

    result = bridge.qualify_application_completion(
        "owner/repo",
        "test",
        source=source,
        current_revision=REVISION,
        read=read,
        current_dispatch_request_comment_id=706,
        current_dispatch_issue_number=99,
        now=datetime(2026, 9, 18, 2, 5, tzinfo=UTC),
    )
    assert result.state == "AMBIGUOUS", result
    assert result.reason == "application-completion-accepted-ambiguous"
