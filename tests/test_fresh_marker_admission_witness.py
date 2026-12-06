"""Current marker admission with real Git and native-shaped source/Quality evidence."""

import base64
import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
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
from tests.test_scheduled_agent_application_bridge import _effect_request, _event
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
    "case",
    [
        "qualified",
        "competing-ref",
        "git-conflict",
        "no-native-authority",
        "quality-conflict",
        "unreviewed",
        "ingress-edited",
        "issue-rerouted",
        "phase-a-mounted",
        "phase-a-clear-task",
        "phase-a-called-quality",
        "phase-a-called-quality-stale",
        "phase-a-called-quality-unknown",
        "phase-a-mixed-marker",
        "mixed-marker-no-strict",
        "mixed-marker-outside",
        "clear-marker-outside",
        "mixed-marker-partial-positive",
        "phase-a-stale-after-accept",
        "phase-a-raw",
        "phase-a-unknown-same-basis-accept",
        "phase-a-live-git-conflict",
        "phase-a-unknown-current-git",
        "phase-a-overlapping-older-accept",
        "phase-a-current-accept-different-head",
    ],
)
def test_fresh_marker_admission_is_scoped_to_current_exact_work(
    case: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git = _ProofGitRepository(tmp_path / "git")
    git.source = dispatch.WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    git.path = f"openspec/changes/{_CHANGE}/tasks.md"
    suffix = (
        "## 2. Later authorized separately\n- [ ] 2.1 Out of scope\n"
        if case in {"mixed-marker-outside", "clear-marker-outside"}
        else ""
    )
    unmarked = "## 1. Implementation\n\n- [ ] 1.1 Work\n- [ ] 1.2 Other task\n" + suffix
    if case == "mixed-marker-partial-positive":
        unmarked += "- [ ] 1.3 Other unfinished task\n"
    if case == "clear-marker-outside":
        unmarked = unmarked.replace("[ ] 2.1", "[x] 2.1")
    marked = unmarked.replace("[ ] 1.1", "[x] 1.1")
    clear = case in {"phase-a-clear-task", "clear-marker-outside"}
    mixed = "mixed-marker" in case
    called_quality = case.startswith("phase-a-called-quality")
    old, desired = (marked, unmarked) if clear or mixed else (unmarked, marked)
    if mixed:
        task_id = "2.1" if case == "mixed-marker-outside" else "1.2"
        desired = desired.replace(f"[ ] {task_id}", f"[x] {task_id}")
    if case == "clear-marker-outside":
        desired = old.replace("[x] 2.1", "[ ] 2.1")
    shared_lines = "".join(f"readme line {position}\n" for position in range(20))
    observed_pr_base = git.commit(
        {".github/workflows/quality.yml": "name: Quality\n", "README.md": shared_lines},
        "Default before PR",
        (git.base,),
    )
    git.main = git.commit(
        {"README.md": shared_lines.replace("readme line 0", "Default advance")},
        "Actual default advanced",
        (observed_pr_base,),
    )
    git.authorization = git.main
    prior_head = git.commit(
        {
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal\n",
            git.path: old,
        },
        "Earlier PR head",
        (observed_pr_base,),
    )
    git.base = git.commit(
        {
            "README.md": shared_lines.replace(
                "readme line 0"
                if case in {"git-conflict", "phase-a-live-git-conflict"}
                else "readme line 19",
                "Legitimate peer work to preserve",
            )
        },
        "Live PR preimage",
        (prior_head,),
    )
    cast(dict[str, object], git.prs[0]["base"])["sha"] = observed_pr_base
    git.prs[0]["mergeable"] = True
    git.set_head(git.base)
    git.allow_writes = True

    git.desired = git.blob(desired)
    correction = {**git.payload(), "message": "Independent exact correction"}
    phase_a = case.startswith("phase-a-")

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
            **(
                {
                    "_native_development_dispatch": {"forged": 1},
                    "_native_development_predecessor": {"forged": 2},
                }
                if phase_a and case != "phase-a-raw"
                else {}
            ),
        }

    body = (
        "WORKER_RESULT\n" + json.dumps(worker(correction))
        if case == "phase-a-raw"
        else _effect_request(worker(correction), revision=git.main)
    )
    event = cast(dict[str, Any], _event(body, comment_id=61, issue_number=50))
    event["issue"].update(title=checkin_title(date(2026, 12, 1)), created_at="2026-11-30T22:30:00Z")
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
            "disposition": "AUTHORIZE" if case != "no-native-authority" else "NO_WORK",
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
        "run_attempt": 2 if case == "quality-conflict" else 1,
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
    calls: list[tuple[str, str]] = []
    ingress_reads = 0
    quality_read = False
    published: list[dict[str, Any]] = []
    prior: list[dict[str, Any]] = []
    if case in {
        "phase-a-unknown-same-basis-accept",
        "phase-a-overlapping-older-accept",
        "phase-a-current-accept-different-head",
    }:
        competing_payload = dict(correction)
        if case == "phase-a-current-accept-different-head":
            competing_payload["base_sha"] = prior_head
        prior_raw = json.dumps(worker(competing_payload))
        prior.append(
            {
                "id": 1000,
                "body": effects._APPLICATION_DECISION_WIRE.render(
                    {
                        "Request-Comment": "55",
                        "Request-Body-SHA256": "e" * 64,
                        "Authorization-Revision": (
                            observed_pr_base
                            if case == "phase-a-overlapping-older-accept"
                            else git.main
                        ),
                        "Issue": "322",
                        "Role": "executor",
                        "Action": "implement-change",
                        "Change": _CHANGE,
                        "Result-Kind": "more-implementation-required",
                        "Disposition": "ACCEPTED",
                        "Worker-Result-SHA256": hashlib.sha256(prior_raw.encode()).hexdigest(),
                        "Application-Intent-B64": base64.b64encode(prior_raw.encode()).decode(),
                        "Reason": "exact accepted fixture",
                    }
                ),
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
            }
        )
    fixed = {
        "": {"full_name": git.repository, "default_branch": "main"},
        "issues/comments/60": dispatch_comment,
        "issues/50": event["issue"],
        "issues": [event["issue"]],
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
        nonlocal ingress_reads, quality_read
        parsed_path = urlsplit(path)
        endpoint = parsed_path.path
        calls.append((options.get("method", "GET"), path))
        if endpoint == "issues/comments/61":
            ingress_reads += 1
            if case == "ingress-edited" and ingress_reads > 1:
                return {**ingress, "body": body + "\n"}
            return ingress
        if endpoint == "issues/322" and case == "issue-rerouted" and quality_read:
            issue = git.api(repo, token, path, **options)
            assert isinstance(issue, dict)
            return {**issue, "state": "closed"}
        if endpoint == "actions/workflows/quality.yml/runs":
            quality_read = True
            query = parse_qs(parsed_path.query)
            assert query["head_sha"] == [git.base]
            rows = [quality_run] if query["event"] == ["push"] and not called_quality else []
            return {"total_count": len(rows), "workflow_runs": rows}
        if endpoint in {"actions/runs/80/attempts/1", "actions/runs/80/attempts/2"}:
            failed = case == "quality-conflict" and endpoint.endswith("/1")
            return {
                **quality_run,
                "run_attempt": int(endpoint[-1]),
                "conclusion": "failure" if failed else "success",
            }
        if endpoint in {"actions/runs/80/attempts/1/jobs", "actions/runs/80/attempts/2/jobs"}:
            attempt = int(endpoint.split("/")[-2])
            failed = case == "quality-conflict" and attempt == 1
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
        if endpoint == "git/blobs" and options.get("method") == "POST":
            payload = options["payload"]
            assert payload["encoding"] == "base64"
            git.mutations.append(path)
            return {"sha": git.blob(base64.b64decode(payload["content"]).decode())}
        if endpoint == "issues/322/comments" and options.get("method") == "POST":
            published.append(
                {
                    "id": 1001,
                    "body": options["payload"]["body"],
                    "user": {"login": "github-actions[bot]"},
                    "performed_via_github_app": {"slug": "github-actions"},
                }
            )
            if case == "phase-a-stale-after-accept":
                advanced = git.commit(
                    {"README.md": "Concurrent unrelated PR update"},
                    "Between ACCEPT and the mechanical guard",
                    (git.base,),
                )
                git.set_head(advanced)
            return published[-1]
        if endpoint == "issues/322/comments":
            return [*prior, *published]
        if endpoint == "issues/322/timeline":
            return []
        if endpoint == "issues/321/comments":
            pytest.fail("new current raw marker consulted an unrelated unavailable Issue history")
        if endpoint == "issues/comments/1001":
            return published[0]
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
        if endpoint == "pulls/324/files":
            return git.comparison(git.main, git.head)["files"]
        return git.api(repo, token, path, **options)

    def download(repo: str, token: str, path: str) -> bytes:
        assert repo == git.repository and path == "actions/artifacts/72/zip"
        return artifact

    def preflight(*_args: object) -> Any:
        observations: tuple[GitHubIssueObservation, ...] = (
            GitHubIssueObservation(
                issue_number=322,
                change=_CHANGE,
                routing=("executor", "implement-change"),
                state="open",
                created_order=1,
                authoritative=True,
            ),
        )
        if case == "phase-a-raw":
            observations += (
                GitHubIssueObservation(
                    issue_number=321,
                    change="unrelated-closed-issue",
                    routing=None,
                    state="closed",
                    created_order=0,
                    authoritative=True,
                ),
            )
        return acquire_dispatch_preflight(
            observations=observations,
            source_total_count=len(observations),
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
    run_command = validation_resource._run_candidate_command

    def local_git_fetch(command: tuple[str, ...], *, cwd: Path, environment: dict[str, str]) -> Any:
        if command[:2] == ("git", "fetch"):
            if case == "phase-a-unknown-current-git":
                return None  # The exact current Git objects are not observable.
            origin = f"https://github.com/{git.repository}.git"
            assert origin in command
            return run_command(
                tuple(git.directory.as_uri() if arg == origin else arg for arg in command),
                cwd=cwd,
                environment={**environment, "GIT_ALLOW_PROTOCOL": "file"},
            )
        return run_command(command, cwd=cwd, environment=environment)

    monkeypatch.setattr(validation_resource, "_run_candidate_command", local_git_fetch)
    scope_calls = []
    seen_proofs = []
    quality_seen = []
    real_proof = dispatch.prove_materialization

    def spy_proof(*args: Any, **kwargs: Any) -> Any:
        result = real_proof(*args, **kwargs)
        seen_proofs.append((result.disposition, result.reason, result.marker_normalization))
        return result

    monkeypatch.setattr(dispatch, "prove_materialization", spy_proof)

    real_ordinary_quality = dispatch.observe_fresh_marker_ordinary_quality

    def spy_ordinary_quality(*args: Any, **kwargs: Any) -> Any:
        result = real_ordinary_quality(*args, **kwargs)
        quality_seen.append((result.outcome, result.diagnostic, result.attempts))
        return result

    monkeypatch.setattr(dispatch, "observe_fresh_marker_ordinary_quality", spy_ordinary_quality)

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
        assert git.git("show", f"{git.base}:{git.path}") == old.rstrip()
        assert git.git("cat-file", "blob", file.blob_sha) == desired.rstrip()
        scope_calls.append(request)
        return case != "unreviewed"

    strict_calls = []
    if clear or mixed:
        # Supply an already qualified independent OpenSpec event. Do not
        # replace current ordinary scope derivation or the actual marker gate.
        review = dispatch.FormalLifecycleEvent(
            500,
            322,
            _CHANGE,
            "reviewer",
            "review-openspec",
            "pass",
            prior_head,
            git.main,
            "review-fixture",
            (git.source.role, git.source.action),
            False,
            True,
        )
        frontier = SimpleNamespace(change=_CHANGE, current_routing=review.successor, event=review)
        monkeypatch.setattr(dispatch, "_derive_frontier", lambda **_: (frontier, True))
        monkeypatch.setattr(
            dispatch, "build_qualification_input", lambda **_: SimpleNamespace(events=(review,))
        )

        def semantic_context(*_: object, **kwargs: Any) -> bool:
            normalized = kwargs["normalization"]
            assert kwargs["review"] == review
            assert (normalized.carrier_revision, normalized.default_revision) == (
                git.base,
                git.main,
            )
            assert kwargs["scope"] == (
                ("1.1", "1.2", "1.3") if case == "mixed-marker-partial-positive" else ("1.1", "1.2")
            )
            scope_calls.append(True)
            return True

        def strict(*_: object, **kwargs: Any) -> tuple[tuple[int, int, int], ...]:
            assert kwargs["revision"] == git.base
            strict_calls.append(git.base)
            return () if case == "mixed-marker-no-strict" else ((80, 1, 81),)

        monkeypatch.setattr(dispatch, "_normalized_marker_review_context", semantic_context)
        monkeypatch.setattr(dispatch, "_native_strict_marker_evidence", strict)
    else:
        monkeypatch.setattr(dispatch, "_qualify_marker_save_scope", scope)

    bounded: list[dispatch.ApplicationCompletion] = []

    def bounded_completion(*_: object, **kwargs: Any) -> dispatch.ApplicationCompletion:
        assert called_quality, "fresh marker must not open unrelated ACCEPT history"
        assert kwargs["_require_current_marker"] is True
        assert kwargs["current_dispatch_request_comment_id"] == 60
        assert kwargs["current_dispatch_issue_number"] == 50
        assert kwargs["phase_a_request_comment_id"] == 61
        kwargs["_observe_current_marker"](git.base, git.branch)  # It owns the exact current H.
        if case.endswith("-unknown"):
            result = dispatch.ApplicationCompletion(
                "INVALID", "development-current-marker-readback-unqualified"
            )
        else:
            previous_record = dispatch.ApplicationDecisionRecord(
                52,
                "2" * 64,
                git.main,
                322,
                "executor",
                "implement-change",
                _CHANGE,
                "more-implementation-required",
                "ACCEPTED",
                "1" * 64,
                "{}",
                "fixture",
            )
            preimage = prior_head if case.endswith("-stale") else git.base
            previous = dispatch.NativeQualityObligation(
                preimage,
                git.branch,
                git.blob("name: Quality\n"),
                "bound-gate",
                "2026-11-30T21:01:01Z",
                "main",
                preimage,
                prior_head,
                marker_effect_revision=preimage,
            )
            result = dispatch.ApplicationCompletion(
                "COMPLETE",
                "fixture: exact current native reducer",
                settled_quality_obligation=previous,
                accepted_record=previous_record,
                accepted_decision_sha256="0" * 64,
                fresh_marker_source=dispatch.DevelopmentDispatchSource(
                    49, 50, 1, 51, 52, digest, git.main
                ),
                quality_observation=dispatch.NativeQualityObservation(
                    "PASS",
                    (
                        validation_resource.NativeQualityAttempt(
                            53, 1, "PASS", 54, preimage, git.main, 47
                        ),
                    ),
                ),
            )
        bounded.append(result)
        return result

    monkeypatch.setattr(dispatch, "qualify_application_completion", bounded_completion)
    request = materialization.find_materialization_payload(correction, git.source)
    assert request is not None
    if case == "competing-ref":
        advanced = git.commit(
            {git.path: unmarked.replace("Other scope", "An unrelated normative edit")},
            "Current competing change",
            (git.base,),
        )
        git.set_head(advanced)
    original_ref = git.head
    if phase_a:
        real_admission = dispatch.qualify_fresh_marker_admission

        def local_admission(*args: Any, **kwargs: Any) -> Any:
            return real_admission(*args, **kwargs, log_read=log_read)

        monkeypatch.setattr(dispatch, "qualify_fresh_marker_admission", local_admission)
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
        if called_quality and case != "phase-a-called-quality":
            with pytest.raises(ValueError, match="no qualified exact preimage Quality verdict"):
                app.main()
            assert len(bounded) == 1
            assert not published and not git.mutations and git.head == git.base
            return
        if case in {"phase-a-live-git-conflict", "phase-a-unknown-current-git"}:
            monkeypatch.setenv("GITHUB_RUN_ID", "901")
            monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
            disposition = "CONTRADICTORY" if case == "phase-a-live-git-conflict" else "UNKNOWN"
            with pytest.raises(ValueError, match=f"fresh marker current Git {disposition}"):
                app.main()
            # An audit comment is not an accepted effect. Preserve evidence of the
            # failed attempt without granting it a ref update or a Carrier handoff.
            (audit,) = published
            lines = audit["body"].splitlines()
            assert lines[0] == "EXECUTION_EXCEPTION"
            assert "Exception-Correlation: application:901:1:61" in lines
            assert "Mutation-Outcome: NO_APPLICATION_WRITE_ATTEMPTED" in lines
            assert any(
                line.startswith(f"Raw-Error: fresh marker current Git {disposition}:")
                for line in lines
            )
            assert effects.parse_application_decision(audit["body"]) is None
            assert not output.exists() or "carrier_required=true" not in output.read_text()
            assert not git.mutations
            assert git.head == git.base
            return
        result = app.main()
        assert len(published) == 1
        record = effects.parse_application_decision(published[0]["body"])
        assert record is not None and record.disposition == "ACCEPTED"
        persisted = json.loads(record.raw_worker_result)
        assert persisted["_native_development_dispatch"]["run_id"] == 70
        if called_quality:
            assert len(bounded) == 1
            assert persisted["_native_development_predecessor"] == (
                dispatch.development_predecessor_evidence(bounded[0], git.main)
            )
            assert (
                persisted["_native_development_predecessor"]["attempts"][0]["source_comment_id"]
                == 47
            )
        else:
            assert "_native_development_predecessor" not in persisted
        assert scope_calls == ([True] if clear or mixed else [request])
        if clear:
            assert not quality_seen and not strict_calls
        elif called_quality:
            assert len(quality_seen) == 1 and quality_seen[0][0] == "NO_VERDICT"
        else:
            assert len(quality_seen) == 1 and quality_seen[0][0] == "PASS"
            if mixed:
                assert strict_calls == [git.base]
        outputs = dict(
            line.split("=", 1) for line in output.read_text().splitlines() if "=" in line
        )
        if case != "phase-a-stale-after-accept":
            assert result == 0
            assert outputs["carrier_required"] == "true"
            plan = json.loads(base64.b64decode(outputs["carrier_plan_b64"]))
            assert plan["expected"]["ref_sha"] == git.base and not plan["force"]
            assert git.head == git.base
        else:
            assert result == 1
            assert outputs["carrier_required"] == "false"
            assert git.head != git.base
            assert not git.mutations
        return

    witness = dispatch.qualify_fresh_marker_admission(
        git.repository,
        "local-only",
        request=request,
        source=git.source,
        request_comment_id=61,
        application_request_body=body,
        current_revision=git.main,
        default_branch="main",
        read=read,
        log_read=log_read,
    )
    if case == "qualified":
        assert witness is not None, (quality_seen, calls[-10:])
        assert witness.dispatch == dispatch.DevelopmentDispatchSource(
            60, 70, 1, 71, 72, digest, git.main
        )
        assert witness.request_body_sha256 == hashlib.sha256(body.encode()).hexdigest()
        assert witness.request_comment_id == 61
        normalization = witness.materialization.marker_normalization
        assert normalization is not None
        assert normalization.carrier_revision == git.base
        assert normalization.default_revision == git.main
        readme_blob = normalization.entries["README.md"][2]
        assert normalization.generated_blobs[readme_blob].decode() == shared_lines.replace(
            "readme line 0", "Default advance"
        ).replace("readme line 19", "Legitimate peer work to preserve")
        assert witness.quality is not None
        assert witness.quality.attempts == (
            validation_resource.NativeQualityAttempt(80, 1, "PASS", 81, git.base, git.base),
        )
    else:
        assert witness is None
    if case in {
        "mixed-marker-no-strict",
        "mixed-marker-outside",
        "mixed-marker-partial-positive",
        "clear-marker-outside",
    }:
        assert scope_calls == [True]
        assert strict_calls == ([git.base] if case == "mixed-marker-no-strict" else [])
        assert not quality_seen
        assert not published and not git.mutations and git.head == git.base
    if case == "quality-conflict":
        assert len(quality_seen) == 1
        assert quality_seen[0][0] == "CONFLICT"
    if case == "git-conflict":
        assert len(seen_proofs) == 1
        assert seen_proofs[0][0] == "CONTRADICTORY"
        reason = seen_proofs[0][1]
        assert reason is not None and "conflict" in reason
    if case in {"qualified", "quality-conflict", "unreviewed", "ingress-edited", "issue-rerouted"}:
        assert scope_calls == [request]
    elif not (clear or mixed):
        assert not scope_calls
    assert not git.mutations
    assert all(method == "GET" for method, _ in calls)
    assert git.git("rev-parse", f"refs/heads/{git.branch}") == original_ref
