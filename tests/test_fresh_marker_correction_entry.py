"""Public Application entry control and Test First RED, on disposable Git objects."""

import base64
import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_merge_acceptance as acceptance
from investment_strategy import scheduled_agent_validation_resource as validation_resource
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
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
    "prior_unknown", [False, True], ids=["clean-frontier-control", "older-unknown-red"]
)
def test_fresh_independently_authorized_marker_enters_application(
    prior_unknown: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git = _ProofGitRepository(tmp_path / "git")
    git.source = dispatch.WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    git.path = f"openspec/changes/{_CHANGE}/tasks.md"
    unmarked = "## 1. Implementation\n\n- [ ] 1.1 Work\n- [ ] 1.2 Other scope\n"
    marked = unmarked.replace("[ ] 1.1", "[x] 1.1")
    git.main = git.commit(
        {".github/workflows/quality.yml": "name: Quality\n"}, "Default", (git.base,)
    )
    git.authorization = git.main
    prior_head = git.commit(
        {
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal\n",
            git.path: unmarked,
        },
        "Earlier PR head",
        (git.main,),
    )
    git.base = git.commit(
        {"README.md": "Legitimate peer work to preserve\n"}, "Live PR preimage", (prior_head,)
    )
    cast(dict[str, object], git.prs[0]["base"])["sha"] = git.main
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
    published: list[dict[str, Any]] = []
    calls = []
    fixed = {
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
            }
            published.append(comment)
            return comment
        if endpoint == "issues/322/comments":
            return list(published)
        if endpoint == "issues/comments/1001":
            return published[0]
        return git.api(repo, token, path, **options)

    def download(repo: str, token: str, path: str) -> bytes:
        assert repo == git.repository and path == "actions/artifacts/72/zip"
        return artifact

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
    real_qualify = dispatch.qualify_development_dispatch_source

    def qualify(*args: Any, **kw: Any) -> dispatch.DevelopmentDispatchSource:
        result = real_qualify(*args, **{**kw, "read": read})
        assert result == dispatch.DevelopmentDispatchSource(60, 70, 1, 71, 72, digest, git.main)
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
    assert len(observed) >= 1 and scope_calls
    (decision,) = [effects.parse_application_decision(row["body"]) for row in published]
    assert decision is not None and decision.disposition == "ACCEPTED"
    assert decision.request_comment_id == 61
    assert decision.request_body_sha256 == hashlib.sha256(body.encode()).hexdigest()
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)
    assert outputs["carrier_required"] == "true"
    plan = json.loads(base64.b64decode(outputs["carrier_plan_b64"]))
    assert plan["target"]["pull_request_number"] == 324
    assert not plan["force"] and not plan["requested"]["force"]
    assert plan["expected"]["ref_sha"] == git.base
    saved = plan["requested"]["sha"]
    assert git.git("show", "-s", "--format=%P", saved) == git.base
    assert git.entries(saved) == {
        **git.entries(git.base),
        git.path: {**git.entries(git.base)[git.path], "sha": git.desired},
    }
    assert git.git("rev-parse", f"refs/heads/{git.branch}") == git.base
