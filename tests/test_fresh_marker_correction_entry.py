"""Public Application entry control and Test First RED, on disposable Git objects."""

import base64
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_carrier as carrier_core
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_formal_qualification as formal
from investment_strategy import scheduled_agent_merge_acceptance as acceptance
from investment_strategy import scheduled_agent_validation_resource as validation_resource
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
from tests.test_marker_default_context import BASE as CANONICAL_FIXTURE
from tests.test_marker_default_context import RULE as MARKER_FIXTURE
from tests.test_marker_default_context import _synthetic_rule
from tests.test_scheduled_agent_application_bridge import _accepted_record, _effect_request, _event
from tests.test_scheduled_agent_application_materialization import _CHANGE, _ProofGitRepository

RUN_AT = "2026-11-30T22:41:17Z"
JOB_AT = "2026-11-30T22:44:34Z"
INGRESS_AT = "2026-11-30T23:01:13Z"
WORKFLOW = ".github/workflows/scheduled-agent-bridge.yml"
STEPS = (
    "Check out authoritative default branch",
    "Record exact checked-out default-branch revision",
    "Plan exact correlated machine dispatch decision",
    "Upload exact run-scoped machine dispatch result",
)


@pytest.mark.parametrize(
    ("prior_unknown", "advance_after_accept", "direct_r3"),
    [(False, False, False), (True, False, False), (True, True, False), (True, False, True)],
    ids=[
        "clean-frontier-control",
        "older-unknown-red",
        "default-advances-after-own-accept",
        "direct-r3",
    ],
)
def test_fresh_independently_authorized_marker_enters_application(
    prior_unknown: bool,
    advance_after_accept: bool,
    direct_r3: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git = _ProofGitRepository(tmp_path / "git")
    git.source = dispatch.WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    git.path = f"openspec/changes/{_CHANGE}/tasks.md"
    unmarked = "## 1. Implementation\n\n- [ ] 1.1 Work\n- [ ] 1.2 Other scope\n"
    marked = unmarked.replace("[ ] 1.1", "[x] 1.1")
    shared_lines = "".join(f"readme line {position}\n" for position in range(20))
    baseline_content = {
        ".github/workflows/quality.yml": "name: Quality\n",
        "README.md": shared_lines,
    }
    if direct_r3:
        fresh = _synthetic_rule(
            formal._FRESH_MARKER_REQUIREMENT, b"public same-source marker correction fixture"
        )
        monkeypatch.setattr(
            formal, "_MARKER_REQUIREMENT_SHA256", hashlib.sha256(MARKER_FIXTURE).hexdigest()
        )
        monkeypatch.setattr(
            formal,
            "_FRESH_MARKER_REQUIREMENT_SHA256",
            hashlib.sha256(fresh.rstrip(b"\n")).hexdigest(),
        )
        baseline_content[dispatch._MARKER_SPEC_PATH] = (
            CANONICAL_FIXTURE + b"\n" + MARKER_FIXTURE + b"\n" + fresh
        ).decode()
    actual_pr_base = git.commit(
        baseline_content,
        "Default before PR",
        (git.base,),
    )
    git.main = (
        git.commit(
            {"README.md": shared_lines.replace("readme line 0", "Actual default advance")},
            "Current default advanced",
            (actual_pr_base,),
        )
        if prior_unknown and not direct_r3
        else actual_pr_base
    )
    git.authorization = git.main
    prior_head = git.commit(
        {
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal",
            git.path: unmarked,
        },
        "Earlier PR head",
        (actual_pr_base,),
    )
    git.base = git.commit(
        {"README.md": shared_lines.replace("readme line 19", "Legitimate peer work to preserve")},
        "Live PR preimage",
        (prior_head,),
    )
    cast(dict[str, object], git.prs[0]["base"])["sha"] = actual_pr_base
    git.prs[0]["mergeable"] = True
    git.set_head(git.base)
    git.allow_writes = True

    git.desired = git.blob(marked)
    correction = {**git.payload(), "message": "Independent exact correction"}
    old = {
        **git.payload(),
        "message": "Earlier separately accepted task 1.2 marker never settled",
        "base_sha": prior_head,
        "files": [
            {
                **cast(list[dict[str, object]], git.payload()["files"])[0],
                "blob_sha": git.blob(unmarked.replace("[ ] 1.2", "[x] 1.2")),
            }
        ],
    }

    def worker(payload: dict[str, object]) -> dict[str, Any]:
        return {
            "issue_number": 322,
            "role": "executor",
            "action": "implement-change",
            "change": _CHANGE,
            "result_kind": "more-implementation-required",
            "evidence_ref": "exact-disposable-candidate",
            "result_content": "Mark only completed task 1.1 on the same implementation PR",
            "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(payload)}],
        }

    old_worker = worker(old)
    old_body = _effect_request(old_worker, revision=git.main)
    old_request = app.parse_application_request(old_body)
    assert old_request is not None
    old_accept = replace(
        _accepted_record(
            old_request.raw_worker_result,
            old_body,
            source=git.source,
            change=_CHANGE,
            result_kind=old_worker["result_kind"],
            request_comment_id=55,
        ),
        authorization_revision=git.main,
    )
    settled = replace(old_accept, request_comment_id=54)
    body = _effect_request(worker(correction), revision=git.main)
    event = cast(dict[str, Any], _event(body, comment_id=61, issue_number=50))
    event["issue"].update(title=checkin_title(date(2026, 12, 1)))
    shard_url = f"https://api.github.com/repos/{git.repository}/issues/50"
    event["comment"].update(
        issue_url=shard_url,
        created_at=INGRESS_AT,
        updated_at=INGRESS_AT,
        user={"login": git.repository.split("/")[0]},
    )
    ingress = event["comment"]
    dispatch_comment = {
        **ingress,
        "id": 60,
        "body": "DISPATCH_REQUEST\nRequested-At: 2026-11-30T22:41:12Z\n",
        "created_at": "2026-11-30T22:41:13Z",
        "updated_at": "2026-11-30T22:41:13Z",
    }
    run = {
        "id": 70,
        "run_attempt": 1,
        "head_sha": git.main,
        "head_branch": "main",
        "event": "issue_comment",
        "path": WORKFLOW,
        "repository": {"full_name": git.repository},
        "head_repository": {"full_name": git.repository},
        "status": "completed",
        "conclusion": "success",
        "display_title": dispatch.render_dispatch_run_name(60),
        "created_at": RUN_AT,
        "run_started_at": RUN_AT,
        "updated_at": JOB_AT,
    }
    job = {
        "id": 71,
        "name": "bridge",
        "run_id": 70,
        "run_attempt": 1,
        "head_sha": git.main,
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-11-30T22:41:20Z",
        "completed_at": JOB_AT,
        "steps": [{"name": name, "status": "completed", "conclusion": "success"} for name in STEPS],
    }
    artifact = json.dumps(
        {
            "schema": "scheduled-agent-dispatch-result/v1",
            "request_comment_id": 60,
            "disposition": "AUTHORIZE",
            "default_branch_revision": git.main,
            "issue_number": 322,
            "action": "implement-change",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    digest = "sha256:" + hashlib.sha256(artifact).hexdigest()
    artifact_metadata = {
        "id": 72,
        "name": "dispatch-result.json",
        "expired": False,
        "digest": digest,
        "workflow_run": {"id": 70, "head_sha": git.main},
        "created_at": "2026-11-30T22:44:31Z",
    }
    quality_path = ".github/workflows/quality.yml"
    quality_run = {
        **run,
        "id": 80,
        "path": quality_path,
        "head_branch": git.branch,
        "head_sha": git.base,
        "event": "push",
        "run_attempt": 1,
    }
    quality_steps = (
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
    published: list[dict[str, Any]] = []
    calls = []
    fixed = {
        "": {"full_name": git.repository, "default_branch": "main"},
        "issues/comments/60": dispatch_comment,
        "issues/comments/61": ingress,
        "issues/50": event["issue"],
        "issues/50/comments": [dispatch_comment, ingress],
        "actions/workflows/scheduled-agent-bridge.yml/runs": {
            "total_count": 1,
            "workflow_runs": [run],
        },
        "actions/runs/70": run,
        "actions/runs/70/attempts/1": run,
        "actions/runs/70/attempts/1/jobs": {"total_count": 1, "jobs": [job]},
        "actions/runs/70/artifacts": {"total_count": 1, "artifacts": [artifact_metadata]},
    }

    def read(repo: str, token: str, path: str, **options: Any) -> object:
        endpoint = urlsplit(path).path
        calls.append((options.get("method", "GET"), path))
        if endpoint == "actions/workflows/quality.yml/runs":
            query = parse_qs(urlsplit(path).query)
            assert query["head_sha"] == [git.base]
            rows = [quality_run] if query["event"] == ["push"] else []
            return {"total_count": len(rows), "workflow_runs": rows}
        if endpoint in {"actions/runs/80/attempts/1", "actions/runs/80/attempts/2"}:
            failed = False
            return {
                **quality_run,
                "run_attempt": int(endpoint[-1]),
                "conclusion": "failure" if failed else "success",
            }
        if endpoint in {"actions/runs/80/attempts/1/jobs", "actions/runs/80/attempts/2/jobs"}:
            attempt = int(endpoint.split("/")[-2])
            failed = False
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 80 + attempt,
                        "run_id": 80,
                        "run_attempt": attempt,
                        "head_sha": git.base,
                        "name": "quality",
                        "status": "completed",
                        "conclusion": "failure" if failed else "success",
                        "steps": [
                            {
                                "name": name,
                                "number": index,
                                "status": "completed",
                                "conclusion": "failure"
                                if failed and name == "Run tests"
                                else "success",
                            }
                            for index, name in enumerate(quality_steps, 1)
                        ],
                    }
                ],
            }
        if endpoint in fixed:
            return fixed[endpoint]
        if endpoint.startswith("contents/"):
            raw = git.api(repo, token, path, **options)
            path_at = endpoint.removeprefix("contents/")
            revision = parse_qs(urlsplit(path).query)["ref"][0]
            if isinstance(raw, dict):
                return {
                    **raw,
                    "path": path_at,
                    "encoding": "base64",
                    "content": base64.b64encode(
                        git.git("show", f"{revision}:{path_at}").encode() + b"\n"
                    ).decode(),
                }
            return raw
        if endpoint.startswith("git/blobs/"):
            oid = endpoint.removeprefix("git/blobs/")
            raw = subprocess.check_output(  # noqa: S603 - exact local Git fixture
                ["git", "-C", str(git.directory), "cat-file", "blob", oid]  # noqa: S607
            )
            return {
                "sha": oid,
                "encoding": "base64",
                "size": len(raw),
                "content": base64.b64encode(raw).decode(),
            }
        if endpoint == "git/blobs" and options.get("method") == "POST":
            request = options["payload"]
            assert request["encoding"] == "base64"
            git.mutations.append(path)
            return {"sha": git.blob(base64.b64decode(request["content"]).decode())}
        if endpoint == "pulls/324/files":
            return git.comparison(git.main, git.head)["files"]
        if endpoint == "issues/322/comments" and options.get("method") == "POST":
            body_sent = options["payload"]["body"]
            comment = {
                "id": 1001 + len(published),
                "body": body_sent,
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
                "created_at": "2026-11-30T23:02:00Z",
                "updated_at": "2026-11-30T23:02:00Z",
                "issue_url": f"https://api.github.com/repos/{git.repository}/issues/322",
            }
            published.append(comment)
            return comment
        if endpoint == "issues/322/comments":
            return list(published)
        if endpoint == "issues/comments/1001":
            return published[0]
        return git.api(repo, token, path, **options)

    artifact_downloads = {"actions/artifacts/72/zip": artifact}

    def download(repo: str, token: str, path: str) -> bytes:
        assert repo == git.repository
        return artifact_downloads[path]

    def preflight(*_args: object) -> Any:
        return acquire_dispatch_preflight(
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
        )

    for module in (
        app,
        carrier,
        materialization,
        effects,
        dispatch,
        acceptance,
        validation_resource,
    ):
        if hasattr(module, "_github_json"):
            monkeypatch.setattr(module, "_github_json", read)
    monkeypatch.setattr(app, "acquire_current_github_preflight", preflight)
    monkeypatch.setattr(acceptance, "acquire_current_github_preflight", preflight)
    monkeypatch.setattr(validation_resource, "acquire_current_github_preflight", preflight)
    monkeypatch.setattr(dispatch, "read_github_artifact_bytes", download)
    producer_definition = git.main
    real_qualify = dispatch.qualify_development_dispatch_source

    def qualify(*args: Any, **kw: Any) -> dispatch.DevelopmentDispatchSource:
        result = real_qualify(*args, **{**kw, "read": read})
        assert result == dispatch.DevelopmentDispatchSource(
            60, 70, 1, 71, 72, digest, producer_definition
        )
        return result

    monkeypatch.setattr(dispatch, "qualify_development_dispatch_source", qualify)
    observed = []
    seen_proofs = []
    real_proof = effects.prove_materialization

    def spy_proof(*args: Any, **kwargs: Any) -> Any:
        result = real_proof(*args, **kwargs)
        seen_proofs.append((result.disposition, result.reason))
        return result

    monkeypatch.setattr(effects, "prove_materialization", spy_proof)
    scope_calls = []
    obligation = dispatch.NativeQualityObligation(
        revision=git.base,
        branch=git.branch,
        workflow_blob=cast(str, git.entries(git.base)[".github/workflows/quality.yml"]["sha"]),
        obligation_id="a" * 64,
        accepted_at=RUN_AT,
        default_branch="main",
        carrier_revision=git.base,
        carrier_base=git.main,
    )
    green = dispatch.NativeQualityObservation(
        "PASS",
        attempts=(validation_resource.NativeQualityAttempt(80, 1, "PASS", 81, git.base, git.base),),
    )
    clean = dispatch.ApplicationCompletion(
        "COMPLETE",
        "modeled upstream exact-H green for the currently approved task",
        request_comment_id=settled.request_comment_id,
        accepted_record=settled,
        accepted_decision_sha256="c" * 64,
        settled_quality_obligation=obligation,
        quality_observation=green,
    )

    run_command = validation_resource._run_candidate_command

    def local_git_fetch(command: tuple[str, ...], *, cwd: Path, environment: dict[str, str]) -> Any:
        if command[:2] == ("git", "fetch"):
            origin = f"https://github.com/{git.repository}.git"
            assert origin in command
            return run_command(
                tuple(git.directory.as_uri() if arg == origin else arg for arg in command),
                cwd=cwd,
                environment={**environment, "GIT_ALLOW_PROTOCOL": "file"},
            )
        return run_command(command, cwd=cwd, environment=environment)

    monkeypatch.setattr(validation_resource, "_run_candidate_command", local_git_fetch)

    def log_read(repo: str, token: str, job_id: int) -> str:
        assert repo == git.repository and token and job_id in (81, 82)
        return "\n".join(
            (
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={repo}",
                f"quality_target_sha={git.base}",
                f"quality_checkout_sha={git.base}",
                f"quality_definition_sha={git.base}",
                "quality_run_id=80",
                f"quality_run_attempt={job_id - 80}",
                "##[group]Run astral-sh/setup-uv@v6",
            )
        )

    # Only the transport/log adapter is substituted; the current admission
    # helper (when available) must validate the actual native artifact, exact
    # ordinary checkout and proposed current Git result itself.
    native_admission = getattr(dispatch, "qualify_fresh_marker_admission", None)
    if native_admission is not None:

        def local_admission(*args: Any, **kwargs: Any) -> Any:
            return native_admission(*args, **kwargs, log_read=log_read)

        monkeypatch.setattr(dispatch, "qualify_fresh_marker_admission", local_admission)

    # Model only the inherited independent review/Strict fixture; verify the exact
    # approval scope (1.1), PR, revisions, file and accepted task preimage for real.
    def scope(
        repo: str,
        cred: str,
        *,
        request: Any,
        source: dispatch.WorkerRequest,
        current_revision: str,
        default_branch: str,
        **_: object,
    ) -> bool:
        assert (repo, source, current_revision, default_branch) == (
            git.repository,
            git.source,
            git.main,
            "main",
        )
        assert (request.pr_number, request.branch, request.base_sha, request.change) == (
            324,
            git.branch,
            git.base,
            _CHANGE,
        )
        (file,) = request.files
        assert file.path == git.path
        assert file.expected_sha == git.entries(git.base)[git.path]["sha"]
        assert file.blob_sha == git.desired
        assert git.git("show", f"{git.base}:{git.path}") == unmarked.rstrip()
        assert git.git("cat-file", "blob", file.blob_sha) == marked.rstrip()
        scope_calls.append(request)
        return True

    monkeypatch.setattr(dispatch, "_qualify_marker_save_scope", scope)

    # Supply the previous decision classifier's contract output at this seam.
    # Do not stub the public Application acceptance branch, source qualification,
    # request/decision parsing, real Git materialization, or Carrier handoff.
    def history(*_: object, **kw: object) -> dispatch.ApplicationCompletion:
        assert kw["current_dispatch_request_comment_id"] == 60
        assert kw["phase_a_request_comment_id"] == 61
        frontier = (
            dispatch.ApplicationCompletion(
                "INVALID",
                "application-completion-historical-save-unsettled",
                request_comment_id=55,
                accepted_record=old_accept,
                accepted_decision_sha256="e" * 64,
                quality_observation=green,
                settled_quality_obligation=obligation,
            )
            if prior_unknown
            else clean
        )
        observed.append(frontier)
        return frontier

    monkeypatch.setattr(dispatch, "qualify_application_completion", history)
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(event))
    output = tmp_path / "output.txt"
    monkeypatch.setenv("GITHUB_REPOSITORY", git.repository)
    monkeypatch.setenv("GITHUB_TOKEN", "local-only")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_RUN_ID", "200")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "application",
            "--event-path",
            str(event_path),
            "--revision",
            git.main,
            "--default-branch",
            "main",
            "--recovery-evidence-path",
            str(tmp_path / "recovery.json"),
        ],
    )
    try:
        result = app.main()
    except ValueError as exc:
        if (
            not prior_unknown
            or str(exc) != "development ingress has an unsettled or competing predecessor"
        ):
            raise
        assert len(observed) == 1 and observed[0].accepted_record == old_accept
        # Native CI supplies a run ID, so the normal rejection path may write an
        # EXECUTION_EXCEPTION report in the fake transport. It is not acceptance.
        assert all(row["body"].startswith("EXECUTION_EXCEPTION\n") for row in published)
        assert not git.mutations and not output.exists()
        assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base
        pytest.fail(
            f"Independent correction rejected before fresh ACCEPT: {exc}",
            pytrace=False,
        )
    assert result == 0, (seen_proofs, list(reversed(calls[-15:])), published, git.mutations)
    assert scope_calls
    if prior_unknown:
        assert not observed  # old unknown [or incomplete] is not the new authority
    else:
        assert len(observed) >= 1
    (decision,) = [effects.parse_application_decision(row["body"]) for row in published]
    assert decision is not None and decision.disposition == "ACCEPTED"
    assert decision.request_comment_id == 61
    assert decision.request_body_sha256 == hashlib.sha256(body.encode()).hexdigest()
    immutable = json.loads(decision.raw_worker_result)
    assert immutable["_native_development_dispatch"]["run_id"] == 70
    assert ("_native_development_predecessor" in immutable) is not prior_unknown
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)
    assert outputs["carrier_required"] == "true"
    plan = json.loads(base64.b64decode(outputs["carrier_plan_b64"]))
    assert plan["target"]["pull_request_number"] == 324
    assert not plan["force"] and not plan["requested"]["force"]
    assert plan["expected"]["ref_sha"] == git.base
    saved = plan["requested"]["sha"]
    parent = git.git("show", "-s", "--format=%P", saved)
    expected = git.entries(git.base)
    if prior_unknown and not direct_r3:
        assert git.git("show", "-s", "--format=%P", parent) == f"{git.base} {git.main}"
        merged_readme = shared_lines.replace("readme line 0", "Actual default advance").replace(
            "readme line 19", "Legitimate peer work to preserve"
        )
        expected["README.md"] = {**expected["README.md"], "sha": git.blob(merged_readme)}
    else:
        assert parent == git.base
    assert git.entries(saved) == {
        **expected,
        git.path: {**expected[git.path], "sha": git.desired},
    }
    assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

    qualified = None
    if prior_unknown:
        original_fixed = fixed.copy()
        recovery_raw = (tmp_path / "recovery.json").read_bytes()
        plan_raw = base64.b64decode(outputs["carrier_plan_b64"])
        app_run = {
            **run,
            "id": 200,
            "workflow_id": 2,
            "path": ".github/workflows/scheduled-agent-application.yml",
            "display_title": dispatch.render_application_run_name(61),
            "created_at": "2026-11-30T23:01:20Z",
            "run_started_at": "2026-11-30T23:01:21Z",
            "updated_at": "2026-11-30T23:03:00Z",
        }
        app_job = {
            **job,
            "id": 201,
            "run_id": 200,
            "name": "apply",
            "started_at": "2026-11-30T23:01:22Z",
            "completed_at": "2026-11-30T23:02:55Z",
            "steps": [
                {"name": "Upload exact application recovery evidence", "conclusion": "success"},
                {
                    "name": "Upload exact external carrier plan",
                    "conclusion": "success",
                    "started_at": "2026-11-30T23:02:14Z",
                    "completed_at": "2026-11-30T23:02:40Z",
                },
            ],
        }
        app_artifacts = [
            {
                "id": artifact_id,
                "name": name,
                "expired": False,
                "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
                "workflow_run": {"id": 200, "head_sha": git.main},
                "created_at": "2026-11-30T23:02:20Z",
            }
            for artifact_id, name, raw in (
                (202, "application-recovery-evidence", recovery_raw),
                (203, "carrier-plan.json", plan_raw),
            )
        ]
        artifact_downloads.update(
            {
                "actions/artifacts/202/zip": recovery_raw,
                "actions/artifacts/203/zip": plan_raw,
            }
        )
        now_at = "2026-11-30T23:05:00Z"
        current_request = {
            **dispatch_comment,
            "id": 62,
            "body": "DISPATCH_REQUEST\nRequested-At: " + now_at,
            "created_at": now_at,
            "updated_at": now_at,
        }
        if advance_after_accept:
            git.main = git.commit(
                {"release-note.txt": "An unrelated deployed advance"},
                "Independent default advance after own marker ACCEPT",
                (producer_definition,),
            )
        current_run = {
            **run,
            "head_sha": git.main,
            "id": 74,
            "workflow_id": 1,
            "display_title": dispatch.render_dispatch_run_name(62),
            "created_at": now_at,
            "run_started_at": now_at,
            "updated_at": now_at,
            "status": "in_progress",
            "conclusion": None,
        }
        stale = {
            **run,
            "id": 69,
            "workflow_id": 1,
            "head_sha": "a" * 40,
            "display_title": dispatch.render_dispatch_run_name(45),
            "updated_at": "2026-11-30T22:42:00Z",
        }
        # WORKER_RESULT issue_comment also triggered the Bridge, whose
        # authenticated no-emission finished before the ACCEPT.
        unrelated = {
            **run,
            "id": 73,
            "workflow_id": 1,
            "display_title": dispatch.render_dispatch_run_name(61),
            "created_at": INGRESS_AT,
            "run_started_at": INGRESS_AT,
            "updated_at": "2026-11-30T23:01:30Z",
        }
        fixed.update(
            {
                "issues/322": {"number": 322, "state": "open"},
                "issues/322/timeline": [],
                "issues/comments/62": current_request,
                "issues/50/comments": [dispatch_comment, ingress, current_request],
                "issues/comments": [dispatch_comment, ingress, *published, current_request],
                "actions/runs/70": {**run, "workflow_id": 1},
                "actions/artifacts/72": artifact_metadata,
                "actions/workflows/scheduled-agent-bridge.yml/runs": {
                    "total_count": 4,
                    "workflow_runs": [current_run, unrelated, {**run, "workflow_id": 1}, stale],
                },
                "actions/workflows/scheduled-agent-application.yml/runs": {
                    "total_count": 1,
                    "workflow_runs": [app_run],
                },
                "actions/runs/200": app_run,
                "actions/jobs/201": app_job,
                "actions/runs/200/attempts/1/jobs": {"total_count": 1, "jobs": [app_job]},
                "actions/runs/200/artifacts": {"total_count": 2, "artifacts": app_artifacts},
            }
        )
        with monkeypatch.context() as dispatch_patch:
            # Model only the unchanged selected preparation frontier and review
            # predicates; all sourced acceptance / Application / grant / Git and
            # serialized continuation matching below are real production code.
            real_content = dispatch._content_text_at
            dispatch_patch.setattr(
                dispatch,
                "_content_text_at",
                lambda *a, **kw: (
                    "canonical"
                    if kw["path"] == dispatch._MARKER_SPEC_PATH
                    else real_content(*a, **kw)
                ),
            )
            dispatch_patch.setattr(dispatch, "_canonical_sections", lambda *_: {})
            dispatch_patch.setattr(
                dispatch, "_exact_fresh_marker_correction_context", lambda *_: True
            )
            dispatch_patch.setattr(
                dispatch, "_derive_frontier", lambda **_: (SimpleNamespace(change=_CHANGE), True)
            )
            dispatch_patch.setattr(
                dispatch, "_claimed_open_carriers", lambda *_, **__: ({"number": 324},)
            )
            dispatch_patch.setattr(
                dispatch,
                "qualify_implementation_carrier",
                lambda **_: SimpleNamespace(
                    disposition="QUALIFIED",
                    reason=None,
                    branch=git.branch,
                    head_sha=git.base,
                    default_branch="main",
                    default_revision=git.main,
                ),
            )
            dispatch_patch.setattr(
                dispatch, "_ordinary_implementation_scope", lambda *_, **__: (None, 0)
            )
            dispatch_patch.setattr(dispatch, "acquire_current_github_preflight", preflight)
            dispatch_patch.setattr(
                dispatch, "observe_fresh_marker_ordinary_quality", lambda *_, **__: green
            )
            dispatch_patch.setattr(
                dispatch,
                "qualify_application_completion",
                lambda *_, **__: pytest.fail(
                    "the old accepted completion reducer must not own this marker"
                ),
            )
            dispatch_event = tmp_path / "dispatch.json"
            dispatch_output = tmp_path / "dispatch-output.json"
            dispatch_event.write_text(json.dumps({**event, "comment": current_request}))
            dispatch_patch.setenv("GITHUB_RUN_ID", "74")
            dispatch_patch.setenv("GITHUB_RUN_ATTEMPT", "1")
            dispatch_patch.setenv("GITHUB_WORKFLOW_SHA", git.main)
            dispatch_patch.setenv("GITHUB_SHA", git.main)
            dispatch_patch.setattr(
                sys,
                "argv",
                [
                    "dispatch",
                    "--event-path",
                    str(dispatch_event),
                    "--revision",
                    git.main,
                    "--github-output",
                    str(tmp_path / "dispatch-output"),
                    "--result-payload",
                    str(dispatch_output),
                ],
            )
            assert dispatch.main() == 0
            handoff = dispatch.parse_dispatch_result_document(dispatch_output.read_bytes())
            assert handoff.reason == "application-completion-carrier-required", (
                handoff,
                calls[-35:],
            )
            assert (
                handoff.qualified_carrier is not None
                and handoff.qualified_carrier.plan.plan_id == plan["plan_id"]
            )
            qualified = handoff.qualified_carrier
            assert handoff.application_continuation is not None
            transport = dispatch.parse_application_continuation_request(
                handoff.application_continuation
            )
            assert transport is not None and transport.original_request_comment_id == 61
            assert (
                transport.predecessor_run_id,
                transport.predecessor_job_id,
                transport.predecessor_artifact_id,
            ) == (200, 201, 202)
            assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

            # GitHub has the prior grant result, but there is still no ACK or
            # ref change. Redispatch must not issue the same plan again.
            first_raw = dispatch_output.read_bytes()
            first_run = {
                **current_run,
                "status": "completed",
                "conclusion": "success",
                "updated_at": "2026-11-30T23:06:00Z",
            }
            later_stamp = "2026-11-30T23:07:00Z"
            later_request = {
                **current_request,
                "id": 63,
                "body": "DISPATCH_REQUEST\nRequested-At: " + later_stamp,
                "created_at": later_stamp,
                "updated_at": later_stamp,
            }
            later_run = {
                **current_run,
                "id": 75,
                "display_title": dispatch.render_dispatch_run_name(63),
                "created_at": later_stamp,
                "run_started_at": later_stamp,
                "updated_at": later_stamp,
            }
            fixed.update(
                {
                    "issues/comments/63": later_request,
                    "issues/50/comments": [
                        dispatch_comment,
                        ingress,
                        current_request,
                        later_request,
                    ],
                    "issues/comments": [
                        dispatch_comment,
                        ingress,
                        *published,
                        current_request,
                        later_request,
                    ],
                    "actions/workflows/scheduled-agent-bridge.yml/runs": {
                        "total_count": 5,
                        "workflow_runs": [
                            later_run,
                            first_run,
                            unrelated,
                            {**run, "workflow_id": 1},
                            stale,
                        ],
                    },
                    "actions/runs/74/attempts/1/jobs": {
                        "total_count": 1,
                        "jobs": [
                            {
                                **job,
                                "id": 76,
                                "run_id": 74,
                                "head_sha": git.main,
                                "started_at": now_at,
                                "completed_at": first_run["updated_at"],
                            }
                        ],
                    },
                    "actions/runs/74/artifacts": {
                        "total_count": 1,
                        "artifacts": [
                            {
                                **artifact_metadata,
                                "id": 77,
                                "digest": "sha256:" + hashlib.sha256(first_raw).hexdigest(),
                                "workflow_run": {"id": 74, "head_sha": git.main},
                                "created_at": "2026-11-30T23:05:40Z",
                            }
                        ],
                    },
                }
            )
            artifact_downloads["actions/artifacts/77/zip"] = first_raw
            dispatch_event.write_text(json.dumps({**event, "comment": later_request}))
            dispatch_patch.setenv("GITHUB_RUN_ID", "75")
            assert dispatch.main() == 0
            repeated = dispatch.parse_dispatch_result_document(dispatch_output.read_bytes())
            assert repeated.reason == "application-completion-carrier-outcome-missing"
            assert repeated.qualified_carrier is None and repeated.application_continuation is None
            assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

            if not advance_after_accept:
                # A positive exact refusal (not current H or no ACK alone)
                # retires the old grant under fresh distinct D′.
                before_terminal = fixed.copy()
                old_main, old_base = git.main, cast(dict[str, object], git.prs[0]["base"])["sha"]
                git.main = git.commit(
                    {"release-note.txt": "Fresh current definition after prior grant"},
                    "Advance exact provider base before existing Carrier reads",
                    (old_main,),
                )
                cast(dict[str, object], git.prs[0]["base"])["sha"] = git.main
                report = carrier_core.CarrierOutcomeReport(
                    repository=git.repository,
                    issue_number=322,
                    request_comment_id=61,
                    accepted_decision_sha256=transport.accepted_decision_sha256,
                    continuation_correlation=transport.continuation_correlation,
                    predecessor_run_id=transport.predecessor_run_id,
                    predecessor_run_attempt=transport.predecessor_run_attempt,
                    predecessor_job_id=transport.predecessor_job_id,
                    recovery_artifact_id=transport.predecessor_artifact_id,
                    recovery_artifact_digest=transport.predecessor_artifact_digest,
                    failure_evidence_sha256=transport.failure_evidence_sha256,
                    recovery_episode_sha256=transport.recovery_episode_sha256,
                    carrier_artifact_id=qualified.artifact_id,
                    carrier_artifact_digest=qualified.artifact_digest,
                    plan_id=qualified.plan.plan_id,
                    operation=qualified.plan.operation,
                    outcome="REFUSED",
                    mutation_status="NO_WRITE",
                    precondition="MISMATCH",
                    observed_precondition_json=json.dumps(
                        {
                            **qualified.plan.expected,
                            "pull_request": carrier_core.carrier_pr_identity(git.prs[0]),
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    postcondition="INCOMPLETE",
                    unfinished_boundary="precondition-read",
                    failure_code="precondition-mismatch",
                    failure_summary="Exact PR base changed",
                )
                report_stamp = "2026-11-30T23:06:15Z"
                refusal_note = {
                    **current_request,
                    "id": 65,
                    "body": carrier_core.render_carrier_outcome_report(report),
                    "created_at": report_stamp,
                    "updated_at": report_stamp,
                }
                fixed["issues/comments"] = [
                    dispatch_comment,
                    ingress,
                    *published,
                    current_request,
                    refusal_note,
                    later_request,
                ]
                fixed["actions/workflows/scheduled-agent-bridge.yml/runs"] = {
                    "total_count": 5,
                    "workflow_runs": [
                        {**later_run, "head_sha": git.main},
                        first_run,
                        unrelated,
                        {**run, "workflow_id": 1},
                        stale,
                    ],
                }
                dispatch_patch.setenv("GITHUB_WORKFLOW_SHA", git.main)
                dispatch_patch.setenv("GITHUB_SHA", git.main)
                argv = sys.argv.copy()
                sys.argv[4] = git.main
                try:
                    assert dispatch.main() == 0
                    fresh_after_refusal = dispatch.parse_dispatch_result_document(
                        dispatch_output.read_bytes()
                    )
                    assert fresh_after_refusal.disposition == "AUTHORIZE", (
                        fresh_after_refusal,
                        calls[-40:],
                    )
                    assert fresh_after_refusal.default_branch_revision == git.main
                    assert (
                        fresh_after_refusal.issue_number == 322
                        and fresh_after_refusal.action == "implement-change"
                    )
                    assert fresh_after_refusal.qualified_carrier is None
                    assert fresh_after_refusal.application_continuation is None
                    assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

                    # The exact refusal was recorded at the prior D′. A
                    # second permitted base-only advance must not revive it.
                    git.main = git.commit(
                        {"second-release-note.txt": "Another legitimate default change"},
                        "Advance current base again after the refusal",
                        (git.main,),
                    )
                    cast(dict[str, object], git.prs[0]["base"])["sha"] = git.main
                    native_dispatch_list = fixed[
                        "actions/workflows/scheduled-agent-bridge.yml/runs"
                    ]
                    cast(list[dict[str, object]], native_dispatch_list["workflow_runs"])[0][
                        "head_sha"
                    ] = git.main
                    dispatch_patch.setenv("GITHUB_WORKFLOW_SHA", git.main)
                    dispatch_patch.setenv("GITHUB_SHA", git.main)
                    sys.argv[4] = git.main
                    assert dispatch.main() == 0
                    after_second_advance = dispatch.parse_dispatch_result_document(
                        dispatch_output.read_bytes()
                    )
                    assert after_second_advance.disposition == "AUTHORIZE"
                    assert after_second_advance.default_branch_revision == git.main
                    assert after_second_advance.qualified_carrier is None
                    assert after_second_advance.application_continuation is None
                    assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

                    # A decisive no-write does not fabricate a running job or
                    # authorize prep against RED H. Leave that case to the
                    # unchanged ordinary Quality/completion decision tail.
                    ordinary_failure = dispatch.ApplicationCompletion(
                        "INVALID", "application-completion-native-quality-failed"
                    )
                    with dispatch_patch.context() as red_patch:
                        red_patch.setattr(
                            dispatch,
                            "observe_fresh_marker_ordinary_quality",
                            lambda *_, **__: dispatch.NativeQualityObservation("FAIL"),
                        )
                        red_patch.setattr(
                            dispatch,
                            "qualify_application_completion",
                            lambda *_, **__: ordinary_failure,
                        )
                        assert dispatch.main() == 0
                        with_red = dispatch.parse_dispatch_result_document(
                            dispatch_output.read_bytes()
                        )
                        assert with_red.disposition == "FAIL_CLOSED"
                        assert with_red.reason == ordinary_failure.reason
                        assert (
                            with_red.qualified_carrier is None
                            and with_red.application_continuation is None
                        )
                finally:
                    sys.argv[:] = argv
                    git.main = old_main
                    cast(dict[str, object], git.prs[0]["base"])["sha"] = old_base
                    dispatch_patch.setenv("GITHUB_WORKFLOW_SHA", git.main)
                    dispatch_patch.setenv("GITHUB_SHA", git.main)
                    fixed.clear()
                    fixed.update(before_terminal)

            # If the exact correlation has since entered Application on a
            # continuation, Dispatch must observe that leaf, not reprepare or
            # abandon the source merely because a continuation exists.
            continuation_at = "2026-11-30T23:06:18Z"
            continuation_note = {
                **current_request,
                "id": 64,
                "body": handoff.application_continuation,
                "created_at": continuation_at,
                "updated_at": continuation_at,
            }
            leaf_run = {
                **app_run,
                "id": 204,
                "head_sha": git.main,
                "display_title": dispatch.render_application_run_name(64),
                "status": "in_progress",
                "conclusion": None,
                "created_at": "2026-11-30T23:06:22Z",
                "run_started_at": "2026-11-30T23:06:24Z",
                "updated_at": "2026-11-30T23:06:24Z",
            }
            fixed["issues/comments"] = [
                dispatch_comment,
                ingress,
                *published,
                current_request,
                continuation_note,
                later_request,
            ]
            fixed["issues/comments/64"] = continuation_note
            fixed["actions/workflows/scheduled-agent-application.yml/runs"] = {
                "total_count": 2,
                "workflow_runs": [leaf_run, app_run],
            }
            assert dispatch.main() == 0
            waiting = dispatch.parse_dispatch_result_document(dispatch_output.read_bytes())
            assert waiting.reason == "application-completion-in-progress"
            assert waiting.qualified_carrier is None and waiting.application_continuation is None
            assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base

        fixed.clear()
        fixed.update(original_fixed)
        git.main = producer_definition

    # Exercise the real Carrier consumer after Application prepared the exact
    # plan. Only the provider transport and ingress evidence use fixtures.
    parsed_plan = carrier_core.parse_carrier_plan_document(plan)
    q = qualified or carrier_core.QualifiedCarrierPlan(
        61, 70, 1, 71, "sha256:" + "a" * 64, parsed_plan
    )
    ref = f"refs/heads/{git.branch}"
    submitted: list[str] = []

    def qualify_ref(value: carrier_core.QualifiedCarrierPlan) -> carrier_core.CarrierQualification:
        assert value == q
        result = materialization.prove_materialization(
            correction,
            git.source,
            repository=git.repository,
            token=os.environ["GITHUB_TOKEN"],
            current_revision=git.main,
            default_branch="main",
            accepted_authorization_revision=git.main,
            accepted_intent=True,
            physical_marker_save=True,
        )
        if result.disposition == "COMPLETE":
            assert result.witness is not None
            if prior_unknown:
                assert result.witness.native_marker_normalized is not direct_r3
            assert result.witness is not None and result.witness.revision == saved
            return "COMPLETE"
        if result.disposition == "INCOMPLETE" and git.git("rev-parse", ref) == git.base:
            return "ELIGIBLE"
        return "UNKNOWN"

    def lose_response(request: Request, **_: object) -> bytes:
        assert isinstance(request.data, bytes)
        change = json.loads(request.data)["variables"]["input"]["refUpdates"]
        assert change == [{"name": ref, "beforeOid": git.base, "afterOid": saved, "force": False}]
        git.git("update-ref", ref, saved, git.base)
        git.set_head(saved)
        submitted.append(saved)
        raise OSError("fixture: response lost after the Git ref update")

    monkeypatch.setattr(carrier_core, "github_write_bytes", lose_response)
    result_label = carrier_core.consume_qualified_ref_cas(
        q,
        qualify=qualify_ref,
        read_repository=lambda repo: {
            "full_name": repo,
            "node_id": "R_1",
            "default_branch": "main",
        },
        token=os.environ["GITHUB_TOKEN"],
    )
    assert result_label == "reconciled-complete"
    assert submitted == [saved]
    assert git.git("rev-parse", ref) == saved
    assert git.entries(saved)["README.md"] == expected["README.md"]
    assert git.git("show", f"{saved}:{git.path}") == marked.rstrip()
