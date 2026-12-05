"""Regression for source-bound no-emission in complete Native Quality history."""

from collections.abc import Mapping
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_checkin import checkin_title

# Audited native caller workflow, with independently evolving planner bytes.
_BRIDGE_WORKFLOW = ".github/workflows/scheduled-agent-bridge.yml"
_QUALITY_WORKFLOW = ".github/workflows/quality.yml"
_PLANNER = "src/investment_strategy/issue_comment_bridge.py"
_HISTORICAL_BLOBS = {
    _BRIDGE_WORKFLOW: "f7f0cee6e03cfc14fb8f0c64c35bf2559d1e6252",
    _PLANNER: "309fc539aedca23192a9d21a0edad3abd638fafe",
}
_HISTORY, _CURRENT, _QUALITY = "a" * 40, "b" * 40, "c" * 40


@pytest.mark.parametrize(
    "case",
    [
        "exact",
        "exact-historical",
        "advanced-planner",
        "advanced-planner-historical",
        "edited-runtime",
        "edited-repair-marker",
        "real-request-emitted",
        "missing-upload-step",
        "unknown-producer",
        "unavailable-workflow",
        "eligible-plan",
        "duplicate-plan",
        "called-quality",
        "active-quality",
        "quality-skipped-with-steps",
        "unexpected-artifact",
        "incomplete-artifacts",
        "changed-evidence",
        "unsupported-rerun",
        "checkout-mismatch",
        "unavailable-log",
        "changed-source",
        "duplicate-source-before-accept-first",
        "duplicate-source-before-accept-last",
        "incomplete-jobs",
        "late-bridge-job",
        "late-handler-step",
    ],
)
def test_edited_source_is_excluded_only_with_complete_native_non_emission(case: str) -> None:
    repo, token = "owner/repo", "fixture-token"
    historical = case in {
        "exact-historical",
        "advanced-planner-historical",
        "late-bridge-job",
        "late-handler-step",
    }

    def at(second: int) -> str:
        return f"2026-09-03T03:45:{second:02d}Z"

    def comment(
        source: int, issue: int, body: str, created: int, updated: int
    ) -> dict[str, object]:
        return {
            "id": source,
            "issue_url": f"https://api.github.com/repos/{repo}/issues/{issue}",
            "user": {"login": "owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
            "body": body,
            "created_at": at(created),
            "updated_at": at(updated),
        }

    old = comment(
        90,
        9 if case == "edited-runtime" else 8,
        bridge.RUNTIME_REPAIR_REQUEST_WIRE.marker
        if case == "edited-repair-marker"
        else "Edited progress note",
        1,
        4,
    )
    own = comment(91, 9, bridge.render_dispatch_request(bridge.DispatchRequest(at(15))), 15, 15)

    def run(
        run_id: int, source: int, sha: str, created: int, finished: int, success: bool
    ) -> dict[str, object]:
        return {
            "id": run_id,
            "run_attempt": 1,
            "workflow_id": 10,
            "repository": {"full_name": repo},
            "head_repository": {"full_name": repo},
            "head_branch": "main",
            "head_sha": sha,
            "event": "issue_comment",
            "path": _BRIDGE_WORKFLOW,
            "display_title": bridge.render_dispatch_run_name(source),
            "created_at": at(created),
            "run_started_at": at(created),
            "updated_at": at(finished),
            "status": "completed" if success else "in_progress",
            "conclusion": "success" if success else None,
        }

    old_run = run(75, 90, _HISTORY, 2, 13, True)
    if case == "unsupported-rerun":
        old_run["run_attempt"] = 2
    own_run = run(77, 91, _CURRENT, 15, 19, historical)
    roles = (
        (2, "Check out authoritative default branch", "success", 5, 6),
        (5, "Record exact checked-out default-branch revision", "success", 7, 7),
        (
            6,
            "Plan exact correlated machine dispatch decision",
            "success",
            7,
            27 if case == "late-handler-step" else 8,
        ),
        (7, "Upload qualified non-writing Runtime repair admission", "skipped", None, None),
        (
            8,
            "Upload exact run-scoped machine dispatch result",
            "success" if case == "real-request-emitted" else "skipped",
            None,
            None,
        ),
    )
    steps: list[Mapping[str, object]] = [
        {
            "name": name,
            "number": number,
            "status": "completed",
            "conclusion": conclusion,
            "started_at": at(start) if start is not None else None,
            "completed_at": at(end) if end is not None else None,
        }
        for number, name, conclusion, start, end in roles
        if number != 7 or case != "missing-upload-step"
    ]
    common_job = {"run_id": 75, "run_attempt": 1, "head_sha": _HISTORY, "status": "completed"}
    jobs: list[Mapping[str, object]] = [
        {
            **common_job,
            "id": 750,
            "name": "bridge",
            "conclusion": "success",
            "started_at": at(3),
            "completed_at": at(27 if case == "late-bridge-job" else 12),
            "steps": steps,
        },
        {
            **common_job,
            "id": 751,
            "name": "verify_quality",
            "status": "in_progress" if case == "active-quality" else "completed",
            "conclusion": "success" if case == "called-quality" else "skipped",
            "steps": [{"name": "Unexpected"}] if case == "quality-skipped-with-steps" else [],
        },
    ]
    old_source_reads = 0
    old_log_reads = 0
    artifact_reads = 0
    planner_reads = 0

    def read(repository: str, credential: str, path: str) -> object:
        assert (repository, credential) == (repo, token)
        url = urlsplit(path)
        if path == "":
            return {"full_name": repo, "default_branch": "main"}
        if path == "git/ref/heads/main":
            return {"object": {"sha": _CURRENT}}
        if path == f"compare/{_HISTORY}...{_CURRENT}":
            return {"status": "ahead", "base_commit": {"sha": _HISTORY}}
        if url.path.startswith("contents/"):
            file = url.path.removeprefix("contents/")
            nonlocal planner_reads
            revision = parse_qs(url.query)["ref"]
            if file == _PLANNER:
                planner_reads += 1
            if file == _QUALITY_WORKFLOW:
                assert revision == [_CURRENT]
                blob = _QUALITY
            else:
                assert revision == [_HISTORY]
                if file == _BRIDGE_WORKFLOW and case == "unavailable-workflow":
                    return None
                if file == _BRIDGE_WORKFLOW and case == "unknown-producer":
                    blob = "d" * 40
                elif file == _PLANNER and case.startswith("advanced-planner"):
                    blob = "745815c3dae3b1d290c1e90f40ca9ef69b7ac11b"
                else:
                    blob = _HISTORICAL_BLOBS[file]
            return {"type": "file", "path": file, "sha": blob}
        if url.path == "issues/comments":
            return [old, own]
        if url.path == "issues/comments/90":
            nonlocal old_source_reads
            old_source_reads += 1
            if case == "changed-source" and old_source_reads > 1:
                return {**old, "body": "Edited again", "updated_at": at(17)}
            return old
        if url.path == "issues/comments/91":
            return own
        if path == "issues/8":
            return {"number": 8, "title": "Planning", "labels": []}
        if path == "issues/9":
            return {"number": 9, "title": checkin_title(datetime(2026, 9, 3).date()), "labels": []}
        if url.path == f"actions/workflows/{_QUALITY_WORKFLOW.rsplit('/', 1)[-1]}/runs":
            return {"total_count": 0, "workflow_runs": []}
        if url.path == f"actions/workflows/{_BRIDGE_WORKFLOW.rsplit('/', 1)[-1]}/runs":
            rows = [old_run, own_run]
            if case.startswith("duplicate-source-before-accept-"):
                pre_window = {**old_run, "id": 74, "created_at": "2026-09-03T03:44:59Z"}
                rows.insert(0 if case.endswith("-first") else len(rows), pre_window)
            return {"total_count": len(rows), "workflow_runs": rows}
        if path == "actions/runs/75/attempts/1":
            return old_run
        if path == "actions/runs/77/attempts/1":
            return own_run
        if url.path == "actions/runs/75/attempts/1/jobs":
            return {"total_count": 3 if case == "incomplete-jobs" else 2, "jobs": jobs}
        if url.path == "actions/runs/75/artifacts":
            nonlocal artifact_reads
            artifact_reads += 1
            if case == "unexpected-artifact":
                return {"total_count": 1, "artifacts": [{"name": "dispatch-result.json"}]}
            if case == "incomplete-artifacts":
                return {"total_count": 1, "artifacts": []}
            if case == "changed-evidence" and artifact_reads > 1:
                return {"total_count": 1, "artifacts": [{"name": "dispatch-result.json"}]}
            return {"total_count": 0, "artifacts": []}
        raise AssertionError(path)

    def log_read(repository: str, credential: str, job_id: int) -> str:
        nonlocal old_log_reads
        old_log_reads += 1
        assert (repository, credential, job_id) == (repo, token, 750)
        if case == "unavailable-log":
            raise TimeoutError("previous native Bridge job log not readable")
        checkout = _CURRENT if case == "checkout-mismatch" else _HISTORY
        return "\n".join(
            (
                "2026-09-03T03:45:05.000Z [command]/usr/bin/git log -1 --format=%H",
                f"2026-09-03T03:45:05.010Z {checkout}",
                "2026-09-03T03:45:07.000Z ##[group]Run uv run python -m "
                "investment_strategy.issue_comment_bridge --event-path fixture",
                f"2026-09-03T03:45:07.010Z   DEFAULT_BRANCH_REVISION: {_HISTORY}",
                (
                    '2026-09-03T03:45:08.000Z native_quality_plan={"quality_call":"true"}'
                    if case == "eligible-plan"
                    else "2026-09-03T03:45:08.000Z native_quality_plan=none"
                ),
                *(
                    ("2026-09-03T03:45:08.001Z native_quality_plan=none",)
                    if case == "duplicate-plan"
                    else ()
                ),
            )
        )

    result = bridge.plan_native_quality_verification(
        repo,
        token,
        revision=_CURRENT,
        branch="main",
        workflow_blob=_QUALITY,
        obligation_id="e" * 64,
        accepted_at=at(0),
        current_revision=_CURRENT,
        default_branch="main",
        request_comment_id=91,
        run_id=77,
        run_attempt=1,
        read=read,
        log_read=log_read,
        observe_only=historical,
        historical=historical,
        verdict_before=datetime(2026, 9, 3, 3, 45, 23, tzinfo=UTC) if historical else None,
    )
    if case in {"exact", "exact-historical", "advanced-planner", "advanced-planner-historical"}:
        assert result.outcome == "NO_VERDICT"
        assert result.attempts == ()
        assert artifact_reads == old_source_reads == old_log_reads == 2
        assert planner_reads == 0
        if not historical:
            assert result.call is not None and result.call["quality_source_comment_id"] == "91"
        else:
            assert result.call is None
    else:
        assert result.outcome == "INDETERMINATE"
        assert result.call is None
