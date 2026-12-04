import base64
import hashlib
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as application
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_application_bridge import WorkerRequest
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_effects import parse_application_decision
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
from tests.test_scheduled_agent_application_materialization import (
    _CHANGE,
    _TOKEN,
    _ProofGitRepository,
)
from tests.test_scheduled_agent_application_materialization import proof_git as proof_git

_REQUEST, _ACCEPT, _CONTINUATION = 902, 904, 905
_SHARD, _RUN, _JOB, _ARTIFACT = 320, 922, 927, 928
_DISPATCH, _BRIDGE_RUN, _BRIDGE_JOB, _BRIDGE_ARTIFACT = 901, 915, 916, 917
_APP_PATH = ".github/workflows/scheduled-agent-application.yml"
_BRIDGE_PATH = ".github/workflows/scheduled-agent-bridge.yml"
_TIME = "2026-09-03T02:00:"
_OVERLAP = "docs/concurrent-work.txt"
_TEXT = "def test_the_new_behavior():\n    assert False\n"


def _at(second: int) -> str:
    return f"{_TIME}{second:02d}Z"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _prepare_graph(git: _ProofGitRepository, current: str) -> str:
    git.source = WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    git.path = "tests/test_fixture_red.py"
    lines = "".join(f"unchanged context {number}\n" for number in range(8))
    fork = git.commit(
        {
            git.path: "prior test",
            _OVERLAP: f"old carrier\n{lines}old default\n",
            _APP_PATH: Path(_APP_PATH).read_text(encoding="utf-8"),
            _BRIDGE_PATH: Path(_BRIDGE_PATH).read_text(encoding="utf-8"),
        },
        "Shared preimage",
        (git.base,),
    )
    parent = git.commit(
        {
            _OVERLAP: f"new carrier\n{lines}old default\n",
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal",
            f"openspec/changes/{_CHANGE}/tasks.md": "- [ ] 1.1 Work\n",
        },
        "Approved carrier",
        (fork,),
    )
    old = git.commit(
        {_OVERLAP: f"old carrier\n{lines}new default\n"},
        "Historical deployed runtime",
        (fork,),
    )
    new = git.commit(
        {
            "src/investment_strategy/scheduled_agent_application_materialization.py": Path(
                materialization.__file__
            ).read_text(encoding="utf-8")
        },
        "Deploy the exact materialization planner on the same requested paths",
        (old,),
    )
    assert git.git("diff", "--name-only", fork, old) == _OVERLAP
    assert git.git("diff", "--name-only", parent, fork).splitlines().count(git.path) == 0
    assert git.git("merge-tree", "--write-tree", parent, old)
    git.base = parent
    git.authorization = old
    git.main = old if current == "unchanged" else new
    git.set_head(parent)
    git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], git.prs[0]["base"])["sha"] = fork
    git.desired = git.blob(_TEXT)
    if current in {"written", "duplicate"}:
        git.set_head(git.commit({git.path: _TEXT}, git.message, (parent,)))
    elif current == "drift":
        git.set_head(git.commit({git.path: "changed independently"}, "New ref", (parent,)))
    elif current == "revoked":
        git.routing = "review-implementation"
    return parent


def _comment(
    git: _ProofGitRepository, cid: int, issue: int, body: str, second: int, *, bot: bool = False
) -> dict[str, object]:
    return {
        "id": cid,
        "body": body,
        "created_at": _at(second),
        "updated_at": _at(second),
        "issue_url": f"https://api.github.com/repos/{git.repository}/issues/{issue}",
        "user": {"login": "github-actions[bot]" if bot else git.repository.split("/")[0]},
        "performed_via_github_app": {
            "slug": "github-actions" if bot else "chatgpt-codex-connector"
        },
    }


def _step(name: str, conclusion: str = "success") -> dict[str, object]:
    return {"name": name, "status": "completed", "conclusion": conclusion, "started_at": _at(5)}


def _native_run(
    git: _ProofGitRepository, run: int, title: str, path: str, result: str, start: int, end: int
) -> dict[str, object]:
    repository = {"full_name": git.repository}
    return {
        "id": run,
        "run_attempt": 1,
        "head_sha": git.authorization,
        "head_branch": "main",
        "path": path,
        "event": "issue_comment",
        "repository": repository,
        "head_repository": repository,
        "status": "completed",
        "conclusion": result,
        "display_title": title,
        "created_at": _at(start),
        "run_started_at": _at(start),
        "updated_at": _at(end),
    }


def _native_artifact(
    git: _ProofGitRepository, artifact: int, name: str, run: int, content: bytes, second: int
) -> dict[str, object]:
    return {
        "id": artifact,
        "name": name,
        "expired": False,
        "digest": f"sha256:{_sha(content)}",
        "workflow_run": {"id": run, "head_sha": git.authorization},
        "created_at": _at(second),
    }


@pytest.mark.parametrize(
    ("case", "continuation"),
    [
        ("eligible", "CONTINUE"),
        ("zero-counters-only", "OBSERVE"),
        ("unknown", "OBSERVE"),
        ("unchanged", "OBSERVE"),
        ("prior-carrier", None),
        ("written", "CONTINUE"),
        ("drift", "REJECT"),
        ("revoked", "REJECT"),
        ("duplicate", "CONTINUE"),
    ],
)
def test_interrupted_exact_test_save_admits_only_a_proven_missing_original(
    proof_git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    continuation: str | None,
) -> None:
    git = proof_git
    parent = _prepare_graph(git, case)
    root_run = _native_run(
        git, _RUN, f"Scheduled Agent Application {_REQUEST}", _APP_PATH, "failure", 20, 30
    )
    bridge_run = _native_run(
        git, _BRIDGE_RUN, f"Scheduled Agent Dispatch {_DISPATCH}", _BRIDGE_PATH, "success", 2, 9
    )
    original = {
        "issue_number": 322,
        "role": git.source.role,
        "action": git.source.action,
        "change": _CHANGE,
        "result_kind": "more-implementation-required",
        "evidence_ref": f"https://github.com/{git.repository}/actions/runs/{_BRIDGE_RUN}/artifacts/{_BRIDGE_ARTIFACT}",
        "result_content": "Save the single unverified test",
        "requested_effects": [
            {"kind": "github-mutation", "payload_json": json.dumps(git.payload())}
        ],
    }
    original_body = "WORKER_RESULT\n" + json.dumps(original)
    dispatch_body = f"DISPATCH_REQUEST\nRequested-At: {_at(1)}"
    dispatch_comment = _comment(git, _DISPATCH, _SHARD, dispatch_body, 1)
    original_comment = _comment(git, _REQUEST, _SHARD, original_body, 10)
    issue = {
        "number": _SHARD,
        "title": checkin_title(date(2026, 9, 3)),
        "state": "open",
        "labels": [],
    }
    preflight = acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=322,
                change=_CHANGE,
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
    dispatch_plan = dispatch.plan_dispatch_decision(
        event={"action": "created", "issue": issue, "comment": dispatch_comment},
        default_branch_revision=git.authorization,
        decision=dispatch.classify_dispatch(preflight),
    )
    assert dispatch_plan.result_body is not None
    dispatch_bytes = dispatch_plan.result_body.encode()
    bridge_artifact = _native_artifact(
        git, _BRIDGE_ARTIFACT, "dispatch-result.json", _BRIDGE_RUN, dispatch_bytes, 7
    )
    bridge_job = {
        "id": _BRIDGE_JOB,
        "name": "bridge",
        "run_id": _BRIDGE_RUN,
        "run_attempt": 1,
        "head_sha": git.authorization,
        "status": "completed",
        "conclusion": "success",
        "started_at": _at(3),
        "completed_at": _at(8),
        "steps": [
            _step(name)
            for name in (
                "Check out authoritative default branch",
                "Record exact checked-out default-branch revision",
                "Plan exact correlated machine dispatch decision",
                "Upload exact run-scoped machine dispatch result",
            )
        ],
    }
    durable_receipt = dispatch.DevelopmentDispatchSource(
        _DISPATCH,
        _BRIDGE_RUN,
        1,
        _BRIDGE_JOB,
        _BRIDGE_ARTIFACT,
        cast(str, bridge_artifact["digest"]),
        git.authorization,
    )
    accepted_raw = json.dumps(
        {
            **original,
            "_semantic_intent_version": 2,
            "_native_development_dispatch": asdict(durable_receipt),
        }
    ).encode()
    accepted_body = (
        "APPLICATION_DECISION\n"
        f"Request-Comment: {_REQUEST}\n"
        f"Request-Body-SHA256: {_sha(original_body.encode())}\n"
        f"Authorization-Revision: {git.authorization}\n"
        f"Issue: 322\nRole: executor\nAction: implement-change\nChange: {_CHANGE}\n"
        "Result-Kind: more-implementation-required\nDisposition: ACCEPTED\n"
        f"Worker-Result-SHA256: {_sha(accepted_raw)}\n"
        f"Application-Intent-B64: {base64.b64encode(accepted_raw).decode()}\n"
        "Reason: authorized exact physical-only test save\n"
    )
    record = parse_application_decision(accepted_body)
    assert record is not None and record.disposition == "ACCEPTED"
    accepted = _comment(git, _ACCEPT, 322, accepted_body, 21, bot=True)
    runtime_comments = [dispatch_comment, original_comment]
    proof_comments = [] if case == "zero-counters-only" else [accepted]
    document = {
        "schema": "scheduled-agent-execution-exception/v1",
        "repository": git.repository,
        "issue_number": 322,
        "role": "executor",
        "action": "implement-change",
        "change": _CHANGE,
        "revision": git.authorization,
        "request_comment_id": _REQUEST,
        "trigger_comment_id": _REQUEST,
        "run_id": _RUN,
        "run_attempt": 1,
        "attempted_operation": "application-effect-and-postcondition",
        "exception_type": "RuntimeError",
        "raw_error": "sanitized diagnostic",
        "raw_traceback": "diagnostic bytes omitted",
        "mutation_status": "UNKNOWN_REQUIRES_FRESH_RECONCILIATION",
        "write_calls": 1,
        "write_responses": 1,
        "git_write_calls": 0,
        "unfinished_boundary": "application-effect-and-postcondition",
        "classification": "UNCLASSIFIED_EXECUTION_EXCEPTION",
    }
    raw_exception = json.dumps(document, sort_keys=True).encode()
    artifacts = [
        _native_artifact(
            git, _ARTIFACT, "application-execution-exception.json", _RUN, raw_exception, 27
        )
    ]
    if case == "prior-carrier":
        artifacts.append(_native_artifact(git, 929, "carrier-plan.json", _RUN, b"old plan", 26))
    root_job = {
        "id": _JOB,
        "name": "apply",
        "run_id": _RUN,
        "run_attempt": 1,
        "head_sha": git.authorization,
        "status": "completed",
        "conclusion": "failure",
        "started_at": _at(20),
        "completed_at": _at(29),
        "steps": [
            _step("Check out authoritative default branch"),
            _step("Freshly authorize and apply repository-owned effects", "failure"),
            _step("Upload exact application recovery evidence", "skipped"),
            _step("Upload pre-ACCEPT or interrupted application exception evidence"),
            _step("Persist exact external carrier plan", "skipped"),
            _step("Upload exact external carrier plan", "skipped"),
            _step("Persist the derived successor after exact validation", "skipped"),
            _step("Upload final exact application recovery evidence", "skipped"),
        ],
    }

    def read(repository: str, token: str, path: str, **kwargs: object) -> object:
        assert kwargs.get("method", "GET") == "GET", f"read-only admission tried {path}"
        if path.startswith("pulls/324/files"):
            return git.comparison(git.git("merge-base", git.head, git.main), git.head)["files"]
        if path.startswith(f"issues/{_SHARD}/comments?"):
            return runtime_comments
        if path == f"issues/{_SHARD}":
            return issue
        if path.startswith("issues/322/comments?"):
            return proof_comments
        if path.startswith("issues/comments?"):
            return [*proof_comments, *runtime_comments]
        if path.startswith("issues/comments/"):
            cid = int(path.rsplit("/", 1)[1])
            return next(
                (item for item in [*runtime_comments, *proof_comments] if item["id"] == cid), None
            )
        if path.startswith(f"actions/workflows/{_APP_PATH.rsplit('/', 1)[1]}/runs?"):
            return {"total_count": 1, "workflow_runs": [root_run]}
        if path.startswith(f"actions/workflows/{_BRIDGE_PATH.rsplit('/', 1)[1]}/runs?"):
            return {"total_count": 1, "workflow_runs": [bridge_run]}
        if path.startswith(f"actions/runs/{_RUN}/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [root_job]}
        if path.startswith(f"actions/runs/{_BRIDGE_RUN}/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [bridge_job]}
        if path in {f"actions/runs/{_RUN}", f"actions/runs/{_RUN}/attempts/1"}:
            return root_run
        if path in {f"actions/runs/{_BRIDGE_RUN}", f"actions/runs/{_BRIDGE_RUN}/attempts/1"}:
            return bridge_run
        if path.startswith(f"actions/runs/{_RUN}/artifacts?"):
            return {"total_count": len(artifacts), "artifacts": artifacts}
        if path.startswith(f"actions/runs/{_BRIDGE_RUN}/artifacts?"):
            return {"total_count": 1, "artifacts": [bridge_artifact]}
        if path == f"actions/artifacts/{_BRIDGE_ARTIFACT}":
            return bridge_artifact
        if path == f"actions/artifacts/{_ARTIFACT}":
            return artifacts[0]
        if case == "unknown" and path.startswith("git/ref/heads/") and not path.endswith("/main"):
            raise OSError("authoritative carrier ref unavailable")
        return git.api(repository, token, path, **kwargs)

    def artifact_bytes(_repository: str, _token: str, path: str) -> bytes:
        if path == f"actions/artifacts/{_BRIDGE_ARTIFACT}/zip":
            return dispatch_bytes
        assert path == f"actions/artifacts/{_ARTIFACT}/zip", path
        return raw_exception

    for module in (application, carrier, dispatch, effects, materialization, validation):
        monkeypatch.setattr(module, "_github_json", read)
    monkeypatch.setattr(application, "read_github_artifact_bytes", artifact_bytes)
    monkeypatch.setattr(dispatch, "read_github_artifact_bytes", artifact_bytes)
    assert (
        dispatch.qualify_development_dispatch_source(
            git.repository,
            _TOKEN,
            source=git.source,
            request_comment_id=_REQUEST,
            current_revision=git.authorization,
            default_branch="main",
            read=read,
            expected_source=asdict(durable_receipt),
        )
        == durable_receipt
    )
    saved_head = git.head
    evidence = application.read_application_exception_artifact(
        git.repository,
        _TOKEN,
        run_id=_RUN,
        run_attempt=1,
        job_id=_JOB,
        record=record,
        accepted_decision_sha256=_sha(accepted_body.encode()),
        read=read,
        artifact_reader=artifact_bytes,
    )
    if continuation is None:
        assert evidence is None
        return
    assert evidence is not None
    result = application.classify_application_exception_recovery(
        record=record,
        artifact=evidence,
        repository=git.repository,
        token=_TOKEN,
    )
    observed = materialization.prove_materialization(
        git.payload(),
        git.source,
        repository=git.repository,
        token=_TOKEN,
        current_revision=git.main,
        default_branch="main",
        accepted_authorization_revision=git.authorization,
        allow_pending_continuation=True,
        accepted_intent=True,
    )
    if case in {"eligible", "zero-counters-only", "unchanged"}:
        assert observed.disposition == "INCOMPLETE", observed
    if case in {"written", "duplicate"}:
        assert observed.disposition == "COMPLETE", observed
        assert observed.witness is not None and observed.witness.revision == saved_head
    assert result.continuation == continuation, result
    if case == "eligible":
        assert result.disposition != "COMPLETE"
        assert git.head == parent
    elif case in {"written", "duplicate"}:
        assert result.disposition == "COMPLETE"
    body = application.render_application_continuation_request(
        repository=git.repository,
        issue_number=record.issue_number,
        original_request_comment_id=record.request_comment_id,
        accepted_decision_sha256=evidence.accepted_decision_sha256,
        predecessor_run_id=_RUN,
        predecessor_run_attempt=1,
        predecessor_job_id=_JOB,
        predecessor_artifact_id=evidence.artifact_id,
        predecessor_artifact_digest=evidence.artifact_digest,
        failure_evidence_sha256=evidence.failure_evidence_sha256,
        recovery_episode_sha256=evidence.recovery_episode_sha256,
    )
    parsed = application.parse_application_continuation_request(body)
    assert parsed is not None
    runtime_comments.append(_comment(git, _CONTINUATION, _SHARD, body, 36))
    if case == "duplicate":
        runtime_comments.append(_comment(git, _CONTINUATION + 1, _SHARD, body, 37))
    qualified = application.qualify_application_continuation_predecessor(
        git.repository,
        _TOKEN,
        parsed,
        current_comment_id=_CONTINUATION,
        transport_issue_number=_SHARD,
        current_revision=git.main,
        default_branch="main",
        read=read,
        artifact_reader=artifact_bytes,
    )
    if continuation == "CONTINUE" and case != "duplicate":
        assert qualified == evidence
    else:
        assert qualified is None
    assert git.mutations == []
    assert git.git("rev-parse", f"refs/heads/{git.branch}") == saved_head
