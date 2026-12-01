"""Native aggregate and exact-attempt observations have distinct update clocks."""

import hashlib
import json
from datetime import date
from urllib.parse import urlsplit

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_checkin import checkin_title

_REPO = "owner/repo"
_HEAD = "a" * 40
_SHARD = "https://api.github.com/repos/owner/repo/issues/50"
_RUN_CREATED = "2026-11-30T22:41:17Z"
_INGRESS_CREATED = "2026-11-30T23:01:13Z"
_JOB_DONE = "2026-11-30T22:44:34Z"
_ATTEMPT_UPDATED = "2026-11-30T22:44:35Z"
_NAMES = (
    "Check out authoritative default branch",
    "Record exact checked-out default-branch revision",
    "Plan exact correlated machine dispatch decision",
    "Upload exact run-scoped machine dispatch result",
)


@pytest.mark.parametrize(
    "case,qualified",
    [
        ("same-clock", True),
        ("observed-distinct-clock", True),
        ("inverse-distinct-clock", True),
        ("aggregate-missing-clock", False),
        ("attempt-unparseable-clock", False),
        ("aggregate-at-ingress", False),
        ("attempt-at-ingress", False),
        ("aggregate-before-job-done", False),
        ("attempt-before-job-done", False),
        ("disagree-on-created", False),
        ("disagree-on-attempt", False),
        ("disagree-on-head", False),
        ("disagree-on-status", False),
        ("aggregate-reread-updated", False),
        ("aggregate-reread-created", False),
        ("missing-upload", False),
        ("wrong-digest", False),
        ("competing-ingress", False),
    ],
)
def test_development_authority_qualifies_each_native_run_view_clock(
    monkeypatch: pytest.MonkeyPatch, case: str, qualified: bool
) -> None:
    """Use the observed failure chronology with separate, synthetic source IDs."""
    dispatch = {
        "id": 60,
        "issue_url": _SHARD,
        "body": "DISPATCH_REQUEST\nRequested-At: 2026-11-30T22:41:12Z\n",
        "created_at": "2026-11-30T22:41:13Z",
        "updated_at": "2026-11-30T22:41:13Z",
        "user": {"login": "owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    ingress = {
        **dispatch,
        "id": 61,
        "body": "WORKER_RESULT\n{}",
        "created_at": _INGRESS_CREATED,
        "updated_at": _INGRESS_CREATED,
    }
    comments = [dispatch, ingress]
    if case == "competing-ingress":
        comments.append(
            {
                **ingress,
                "id": 62,
                "created_at": "2026-11-30T22:54:00Z",
                "updated_at": "2026-11-30T22:54:00Z",
            }
        )

    run = {
        "id": 70,
        "run_attempt": 1,
        "head_sha": _HEAD,
        "head_branch": "main",
        "event": "issue_comment",
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "repository": {"full_name": _REPO},
        "head_repository": {"full_name": _REPO},
        "status": "completed",
        "conclusion": "success",
        "display_title": bridge.render_dispatch_run_name(60),
        "created_at": _RUN_CREATED,
        "run_started_at": _RUN_CREATED,
        "updated_at": _JOB_DONE,
    }
    attempt = dict(run)
    if case == "observed-distinct-clock":
        attempt["updated_at"] = _ATTEMPT_UPDATED
    if case == "inverse-distinct-clock":
        run["updated_at"], attempt["updated_at"] = "2026-11-30T22:52:00Z", _JOB_DONE
    if case == "aggregate-missing-clock":
        run.pop("updated_at")
    if case == "attempt-unparseable-clock":
        attempt["updated_at"] = "malformed"
    if case == "aggregate-at-ingress":
        run["updated_at"] = _INGRESS_CREATED
    if case == "attempt-at-ingress":
        attempt["updated_at"] = _INGRESS_CREATED
    if case == "aggregate-before-job-done":
        run["updated_at"] = "2026-11-30T22:44:33Z"
    if case == "attempt-before-job-done":
        attempt["updated_at"] = "2026-11-30T22:44:33Z"
    if case == "disagree-on-created":
        attempt["created_at"] = "2026-11-30T22:41:18Z"
    if case == "disagree-on-attempt":
        attempt["run_attempt"] = 2
    if case == "disagree-on-head":
        attempt["head_sha"] = "f" * 40
    if case == "disagree-on-status":
        attempt["conclusion"] = "failure"
    final_run = dict(run)
    if case == "aggregate-reread-updated":
        final_run["updated_at"] = "2026-11-30T22:44:37Z"
    if case == "aggregate-reread-created":
        final_run["created_at"] = "2026-11-30T22:41:16Z"
    job = {
        "id": 71,
        "name": "bridge",
        "run_id": 70,
        "run_attempt": 1,
        "head_sha": _HEAD,
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-11-30T22:41:20Z",
        "completed_at": _JOB_DONE,
        "steps": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in (_NAMES[:-1] if case == "missing-upload" else _NAMES)
        ],
    }
    artifact = json.dumps(
        {
            "schema": "scheduled-agent-dispatch-result/v1",
            "request_comment_id": 60,
            "disposition": "AUTHORIZE",
            "default_branch_revision": _HEAD,
            "issue_number": 49,
            "action": "implement-change",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    digest = "sha256:" + hashlib.sha256(artifact).hexdigest()
    metadata = {
        "id": 72,
        "name": "dispatch-result.json",
        "expired": False,
        "digest": "sha256:" + "f" * 64 if case == "wrong-digest" else digest,
        "workflow_run": {"id": 70, "head_sha": _HEAD},
        "created_at": "2026-11-30T22:44:31Z",
    }
    calls: list[str] = []

    def read(repository: str, _credential: str, path: str) -> object:
        assert repository == _REPO
        endpoint = urlsplit(path).path
        calls.append(endpoint)
        values = {
            "issues/comments/60": dispatch,
            "issues/comments/61": ingress,
            "issues/50": {"number": 50, "title": checkin_title(date(2026, 12, 1)), "labels": []},
            "issues/50/comments": comments,
            "actions/workflows/scheduled-agent-bridge.yml/runs": {
                "total_count": 1,
                "workflow_runs": [run],
            },
            "actions/runs/70": final_run,
            "actions/runs/70/attempts/1": attempt,
            "actions/runs/70/attempts/1/jobs": {"total_count": 1, "jobs": [job]},
            "actions/runs/70/artifacts": {"total_count": 1, "artifacts": [metadata]},
        }
        return values[endpoint]

    def download(repository: str, _credential: str, path: str) -> bytes:
        assert (repository, path) == (_REPO, "actions/artifacts/72/zip")
        calls.append(path)
        return artifact

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", download)
    proof = bridge.qualify_development_dispatch_source(
        _REPO,
        "fixture-credential",
        source=bridge.WorkerRequest(49, "executor", "implement-change"),
        request_comment_id=61,
        current_revision=_HEAD,
        default_branch="main",
        read=read,
    )
    if not qualified:
        assert proof is None
        return
    assert proof == bridge.DevelopmentDispatchSource(60, 70, 1, 71, 72, digest, _HEAD)
    assert calls == [
        "issues/comments/61",
        "issues/50",
        "issues/50/comments",
        "issues/comments/60",
        "actions/workflows/scheduled-agent-bridge.yml/runs",
        "actions/runs/70/attempts/1",
        "actions/runs/70/attempts/1/jobs",
        "actions/runs/70/artifacts",
        "actions/artifacts/72/zip",
        "actions/runs/70",
    ]
