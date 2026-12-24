import base64
import hashlib
import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import cast
from urllib.request import Request

import pytest

from investment_strategy import issue_comment_bridge as dispatch
from investment_strategy import scheduled_agent_application_bridge as application
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_carrier as carrier_transport
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_merge_acceptance as acceptance
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_application_bridge import WorkerRequest
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_effects import parse_application_decision
from investment_strategy.scheduled_agent_runtime import (
    DispatchPreflight,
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
_HISTORICAL_APP_WORKFLOW = (
    Path(__file__).parent / "fixtures/initial-test-save-workflow-e5c49079.yml"
)
_BRIDGE_PATH = ".github/workflows/scheduled-agent-bridge.yml"
_QUALITY_PATH = ".github/workflows/quality.yml"
_CHILD_RUN, _CHILD_JOB, _CHILD_PLAN, _CHILD_RECOVERY = 940, 942, 941, 943
_LATER_REQUEST, _LATER_ACCEPT, _LATER_RUN, _LATER_JOB = 950, 951, 952, 953
_CHILD_COMPLETED_SECOND = 48
_MATERIALIZATION_FRAME = (
    "/home/runner/work/repo/repo/src/investment_strategy/"
    "scheduled_agent_application_materialization.py"
)
_TIME = "2026-09-03T02:00:"
_OVERLAP = "docs/concurrent-work.txt"
_EXTRA_OVERLAP = "docs/another-concurrent-work.txt"
_SAME_SAVE_CASES = {
    "eligible",
    "changed-conflict",
    "changed-and-added-conflict",
    "only-side-branch-edited",
    "directory-sibling-change",
    "old-workflow-current",
    "unknown-current-workflow",
}
_TEXT = "def test_the_new_behavior():\n    assert False\n"


def _at(second: int) -> str:
    return f"{_TIME}{second:02d}Z"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _prepare_graph(git: _ProofGitRepository, current: str) -> str:
    git.source = WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    prefix_case = current in {"transient-prefix-obstruction", "directory-sibling-change"}
    git.path = "tests/nested/test_fixture_red.py" if prefix_case else "tests/test_fixture_red.py"
    lines = "".join(f"unchanged context {number}\n" for number in range(8))
    historical_workflow = _HISTORICAL_APP_WORKFLOW.read_text(encoding="utf-8")
    assert git.blob(historical_workflow) == "e5c49079c1ba21fa0cc39df1b3a82176dabe7bfb"
    current_workflow = (
        historical_workflow
        if current == "old-workflow-current"
        else Path(_APP_PATH).read_text(encoding="utf-8")
    )
    if current == "unknown-current-workflow":
        current_workflow += "\n# Unqualified separate workflow edit.\n"
    fork = git.commit(
        {
            **({} if prefix_case else {git.path: "prior test"}),
            _OVERLAP: f"old carrier\n{lines}old default\n",
            _EXTRA_OVERLAP: "shared outside preimage\n",
            _APP_PATH: historical_workflow,
            _BRIDGE_PATH: Path(_BRIDGE_PATH).read_text(encoding="utf-8"),
            _QUALITY_PATH: Path(_QUALITY_PATH).read_text(encoding="utf-8"),
        },
        "Shared preimage",
        (git.base,),
    )
    parent = git.commit(
        {
            _OVERLAP: f"new carrier\n{lines}old default\n",
            _EXTRA_OVERLAP: "carrier-only outside change\n",
            **({git.path: "prior test"} if prefix_case else {}),
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal",
            f"openspec/changes/{_CHANGE}/tasks.md": "- [ ] 1.1 Work\n",
        },
        "Approved carrier",
        (fork,),
    )
    old = git.commit(
        (
            {"docs/default-only.txt": "disjoint historical change\n"}
            if current == "no-historical-conflict"
            else {_OVERLAP: f"old carrier\n{lines}new default\n"}
        ),
        "Historical deployed runtime",
        (fork,),
    )
    transient = (
        git.commit({git.path: "an intervening default-side test edit\n"}, "Touch manifest", (old,))
        if current in {"transient-requested-overlap", "only-side-branch-edited"}
        else old
    )
    new = git.commit(
        {
            "src/investment_strategy/scheduled_agent_application_materialization.py": Path(
                materialization.__file__
            ).read_text(encoding="utf-8"),
            _APP_PATH: current_workflow,
            **(
                {_OVERLAP: f"old carrier\n{lines}another default change\n"}
                if current
                in {"changed-conflict", "changed-and-added-conflict", "no-historical-conflict"}
                else {}
            ),
            **(
                {_EXTRA_OVERLAP: "default outside change must never be imported\n"}
                if current == "changed-and-added-conflict"
                else {}
            ),
            **(
                {git.path: "default changed the requested test\n"}
                if current == "requested-overlap"
                else {}
            ),
            **(
                {_OVERLAP: f"new carrier\n{lines}old default\n"}
                if current == "now-would-import"
                else {}
            ),
            **({git.path: "prior test"} if current == "transient-requested-overlap" else {}),
            **(
                {"tests/nested/sibling_test.py": "unrelated default sibling\n"}
                if current == "directory-sibling-change"
                else {}
            ),
        },
        "Deploy the exact materialization planner on the same requested paths",
        (old, transient) if current == "only-side-branch-edited" else (transient,),
    )
    if current == "transient-prefix-obstruction":
        obstruction = git.commit(
            {"tests/nested": "file obstructing the qualified manifest's namespace\n"},
            "Temporarily obstruct the requested directory",
            (old,),
        )
        new = git.git(
            "commit-tree",
            f"{new}^{{tree}}",
            "-p",
            obstruction,
            stdin="Remove obstruction and deploy the actual materialization planner",
        )
    assert git.git("diff", "--name-only", fork, old) == (
        "docs/default-only.txt" if current == "no-historical-conflict" else _OVERLAP
    )
    assert git.git("diff", "--name-only", parent, fork).splitlines().count(git.path) == (
        1 if prefix_case else 0
    )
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
        ("different-link", "CONTINUE"),
        ("admission-revoked", "CONTINUE"),
        ("unknown-producer", "OBSERVE"),
        ("pre-overlay", "OBSERVE"),
        ("forged-traceback-suffix", "OBSERVE"),
        ("pending-worker", "OBSERVE"),
        ("orphan-app-run", "OBSERVE"),
        ("orphan-skipped-rerun", "OBSERVE"),
        ("edited-app-run", "OBSERVE"),
        ("changed-conflict", "CONTINUE"),
        ("changed-and-added-conflict", "CONTINUE"),
        ("no-historical-conflict", "OBSERVE"),
        ("requested-overlap", "REJECT"),
        ("now-would-import", "OBSERVE"),
        ("incomplete-historical-tree", "OBSERVE"),
        ("transient-requested-overlap", "OBSERVE"),
        ("only-side-branch-edited", "CONTINUE"),
        ("transient-prefix-obstruction", "OBSERVE"),
        ("directory-sibling-change", "CONTINUE"),
        ("old-workflow-current", "CONTINUE"),
        ("unknown-current-workflow", "CONTINUE"),
    ],
)
def test_interrupted_exact_test_save_admits_only_a_proven_missing_original(
    proof_git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    continuation: str | None,
    tmp_path: Path,
) -> None:
    git = proof_git
    parent = _prepare_graph(git, case)
    root_run = _native_run(
        git, _RUN, f"Scheduled Agent Application {_REQUEST}", _APP_PATH, "failure", 20, 30
    )
    application_runs = [root_run]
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
    other_shard_comments: list[dict[str, object]] = []
    proof_comments = [] if case == "zero-counters-only" else [accepted]
    if case == "pending-worker":
        other_shard_comments.append(_comment(git, 944, _SHARD + 1, original_body, 37))
    if case in {"orphan-app-run", "orphan-skipped-rerun", "edited-app-run"}:
        later = _native_run(
            git, 945, "Scheduled Agent Application 944", _APP_PATH, "success", 38, 39
        )
        if case == "orphan-skipped-rerun":
            application_runs.append({**later, "run_attempt": 2})
        else:
            application_runs.append({**later, "status": "in_progress"})
        if case == "edited-app-run":
            edited = _comment(git, 944, _SHARD + 1, "Edited transport", 37)
            other_shard_comments.append({**edited, "updated_at": _at(38)})
    child_run = _native_run(
        git,
        _CHILD_RUN,
        f"Scheduled Agent Application {_CONTINUATION}",
        _APP_PATH,
        "success",
        41,
        49,
    )
    child_run.update(status="in_progress", head_sha=git.main, conclusion=None)
    later_run: dict[str, object] | None = None
    child_artifacts: list[dict[str, object]] = []
    child_bytes: dict[str, bytes] = {}
    child_steps = [
        _step("Check out authoritative default branch"),
        _step("Record exact checked-out default-branch revision"),
        _step("Freshly authorize and apply repository-owned effects"),
    ]
    source_frames = (
        f'  File "{_MATERIALIZATION_FRAME}", line 1526, in _materialize_implementation_target\n'
        f'  File "{_MATERIALIZATION_FRAME}", line 1168, in _reconciliation_overlay\n'
    )
    traceback_frames = source_frames
    if case in {"pre-overlay", "forged-traceback-suffix"}:
        traceback_frames = (
            f'  File "{_MATERIALIZATION_FRAME}", line 1522, in _materialize_implementation_target\n'
            f'  File "{_MATERIALIZATION_FRAME}", line 1102, '
            "in _verify_implementation_manifest_freshness\n"
        )
    traceback_text = (
        "Traceback (most recent call last):\n"
        + traceback_frames
        + "RuntimeError: diagnostic bytes omitted"
    )
    if case == "forged-traceback-suffix":
        # An exception message can contain stack-shaped lines; none is a real frame.
        traceback_text += "\n" + source_frames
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
        "raw_traceback": traceback_text,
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
    # Native historical tree inventory; the provider's detached SHA record is
    # independent of the miniature Git graph used for the materialization oracle.
    historical_tree = git.git("rev-parse", f"{git.authorization}^{{tree}}")
    historical_entries = [
        {
            "path": name,
            "type": "tree" if directory else "blob",
            "mode": "040000" if directory else "100644",
            "sha": "f" * 40 if case == "unknown-producer" and name == "src" else sha,
        }
        for name, directory, sha in (
            (".github", True, "0ba106eee8ceeabb5b517cef5feac9ffd6367306"),
            ("src", True, "c88b736b16de933114b2a461e8b6ead7d9ad4097"),
            ("pyproject.toml", False, "91efd3ad0a481068590b58603d677b4dae723699"),
            ("uv.lock", False, "006b0d07febb28a51fa5e5d63a4673ae9148ebdf"),
        )
    ]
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
            _step("Record exact checked-out default-branch revision"),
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
        if kwargs.get("method", "GET") != "GET":
            assert path in {"git/trees", "git/commits"}, f"non-Carrier ref or comment write {path}"
            return git.api(repository, token, path, **kwargs)
        if path == "":
            return {"full_name": git.repository, "default_branch": "main"}
        if path == f"git/trees/{historical_tree}":
            return {"sha": historical_tree, "truncated": False, "tree": historical_entries}
        if (
            case == "incomplete-historical-tree"
            and path == f"git/trees/{historical_tree}?recursive=1"
        ):
            return {"sha": historical_tree, "truncated": True, "tree": []}
        if path.startswith("pulls/324/files"):
            return git.comparison(git.git("merge-base", git.head, git.main), git.head)["files"]
        if path.startswith(f"issues/{_SHARD}/comments?"):
            return runtime_comments
        if path == f"issues/{_SHARD}":
            return issue
        if path.startswith("issues/322/comments?"):
            return proof_comments
        if path.startswith("issues/comments?"):
            return [*proof_comments, *runtime_comments, *other_shard_comments]
        if path.startswith("issues/comments/"):
            cid = int(path.rsplit("/", 1)[1])
            return next(
                (
                    item
                    for item in [*runtime_comments, *proof_comments, *other_shard_comments]
                    if item["id"] == cid
                ),
                None,
            )
        if path.startswith(f"actions/workflows/{_APP_PATH.rsplit('/', 1)[1]}/runs?"):
            return {"total_count": len(application_runs), "workflow_runs": application_runs}
        if path.startswith(f"actions/workflows/{_BRIDGE_PATH.rsplit('/', 1)[1]}/runs?"):
            return {"total_count": 1, "workflow_runs": [bridge_run]}
        if case == "orphan-skipped-rerun" and path.startswith("actions/runs/945/attempts/"):
            attempt = int(path.split("/")[4].split("?")[0])
            assert attempt in {1, 2}
            orphan = application_runs[-1]
            if "/jobs" not in path:
                return {**orphan, "run_attempt": attempt}
            steps = [
                _step("Freshly authorize and apply repository-owned effects"),
                _step("Upload exact external carrier plan"),
            ]
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 945 + attempt,
                        "name": "apply",
                        "run_id": 945,
                        "run_attempt": attempt,
                        "head_sha": orphan["head_sha"],
                        "status": "completed",
                        "conclusion": "success" if attempt == 1 else "skipped",
                        "steps": steps if attempt == 1 else [],
                    }
                ],
            }
        if path.startswith(f"actions/runs/{_RUN}/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [root_job]}
        if path.startswith(f"actions/runs/{_BRIDGE_RUN}/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [bridge_job]}
        if path in {f"actions/runs/{_RUN}", f"actions/runs/{_RUN}/attempts/1"}:
            return root_run
        if path in {f"actions/runs/{_CHILD_RUN}", f"actions/runs/{_CHILD_RUN}/attempts/1"}:
            return child_run
        if path.startswith(f"actions/runs/{_CHILD_RUN}/attempts/1/jobs"):
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": _CHILD_JOB,
                        "name": "apply",
                        "run_id": _CHILD_RUN,
                        "run_attempt": 1,
                        "head_sha": git.main,
                        "status": child_run["status"],
                        "conclusion": child_run["conclusion"],
                        "started_at": _at(42),
                        "completed_at": _at(_CHILD_COMPLETED_SECOND),
                        "steps": child_steps,
                    }
                ],
            }
        if later_run is not None:
            if path in {f"actions/runs/{_LATER_RUN}", f"actions/runs/{_LATER_RUN}/attempts/1"}:
                return later_run
            if path.startswith(f"actions/runs/{_LATER_RUN}/attempts/1/jobs"):
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": _LATER_JOB,
                            "name": "apply",
                            "run_id": _LATER_RUN,
                            "run_attempt": 1,
                            "head_sha": git.main,
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": _at(52),
                            "completed_at": _at(56),
                            "steps": [
                                _step("Freshly authorize and apply repository-owned effects"),
                            ],
                        }
                    ],
                }
        if path.startswith(f"actions/runs/{_CHILD_RUN}/artifacts?"):
            return {"total_count": len(child_artifacts), "artifacts": child_artifacts}
        if path.startswith("actions/artifacts/") and path.endswith(
            (
                f"/{_CHILD_PLAN}",
                f"/{_CHILD_RECOVERY}",
            )
        ):
            return next(
                entry for entry in child_artifacts if str(entry["id"]) == path.rsplit("/", 1)[1]
            )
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
        observed = git.api(repository, token, path, **kwargs)
        if path.startswith("contents/") and isinstance(observed, Mapping):
            return {"path": path.removeprefix("contents/").split("?", 1)[0], **observed}
        return observed

    def artifact_bytes(_repository: str, _token: str, path: str) -> bytes:
        if path == f"actions/artifacts/{_BRIDGE_ARTIFACT}/zip":
            return dispatch_bytes
        if path in child_bytes:
            return child_bytes[path]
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
    if case in _SAME_SAVE_CASES | {"zero-counters-only", "unchanged"}:
        assert observed.disposition == "INCOMPLETE", observed
    if case in {"written", "duplicate"}:
        assert observed.disposition == "COMPLETE", observed
        assert observed.witness is not None and observed.witness.revision == saved_head
    assert result.continuation == continuation, result
    if case in _SAME_SAVE_CASES | {"different-link", "admission-revoked"}:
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

    def planned_body() -> str | None:
        return dispatch._application_continuation_body(
            repository=git.repository,
            token=_TOKEN,
            source=git.source,
            request_comment_id=record.request_comment_id,
            predecessor_evidence=evidence,
            read=read,
        )

    if case in _SAME_SAVE_CASES | {"different-link", "admission-revoked"}:
        assert planned_body() == body
    parsed = application.parse_application_continuation_request(body)
    assert parsed is not None
    runtime_comments.append(_comment(git, _CONTINUATION, _SHARD, body, 36))
    if case == "duplicate":
        runtime_comments.append(_comment(git, _CONTINUATION + 1, _SHARD, body, 37))
    if case == "different-link":
        # An altered diagnostic hash produces a different wire correlation.
        # Repository-wide acceptance lineage, not that hash, owns exclusion.
        competing_body = application.render_application_continuation_request(
            repository=git.repository,
            issue_number=record.issue_number,
            original_request_comment_id=record.request_comment_id,
            accepted_decision_sha256=evidence.accepted_decision_sha256,
            predecessor_run_id=_RUN,
            predecessor_run_attempt=1,
            predecessor_job_id=_JOB,
            predecessor_artifact_id=evidence.artifact_id,
            predecessor_artifact_digest=evidence.artifact_digest,
            failure_evidence_sha256="f" * 64,
            recovery_episode_sha256=evidence.recovery_episode_sha256,
        )
        assert competing_body != body
        other_shard_comments.append(
            _comment(git, _CONTINUATION + 1, _SHARD + 1, competing_body, 37)
        )
        assert planned_body() is None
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
    if continuation == "CONTINUE" and case not in {"duplicate", "different-link"}:
        assert qualified == evidence
    else:
        assert qualified is None
    assert git.mutations == []
    assert git.git("rev-parse", f"refs/heads/{git.branch}") == saved_head
    if case in _SAME_SAVE_CASES | {"written", "admission-revoked"}:
        application_runs.append(child_run)

        def publish_terminal_job(carrier_plan: bytes | None, recovery: bytes | None) -> None:
            child_run.update(status="completed", conclusion="success")
            child_steps.extend(
                [
                    _step(
                        "Upload exact application recovery evidence",
                        "success" if recovery else "skipped",
                    ),
                    _step(
                        "Upload pre-ACCEPT or interrupted application exception evidence", "skipped"
                    ),
                    _step(
                        "Persist exact external carrier plan",
                        "success" if carrier_plan else "skipped",
                    ),
                    _step(
                        "Upload exact external carrier plan",
                        "success" if carrier_plan else "skipped",
                    ),
                    _step("Persist the derived successor after exact validation", "skipped"),
                    _step("Upload final exact application recovery evidence", "skipped"),
                ]
            )
            for aid, name, content, second in (
                (_CHILD_PLAN, "carrier-plan.json", carrier_plan, 46),
                (_CHILD_RECOVERY, "application-recovery-evidence", recovery, 45),
            ):
                if content is not None:
                    item = _native_artifact(git, aid, name, _CHILD_RUN, content, second)
                    item["workflow_run"] = {"id": _CHILD_RUN, "head_sha": git.main}
                    child_artifacts.append(item)
                    child_bytes[f"actions/artifacts/{aid}/zip"] = content

        def observe_dispatch() -> dispatch.ApplicationCompletion:
            return dispatch._application_job(
                git.repository,
                _TOKEN,
                record.request_comment_id,
                read=read,
                record=record,
                current_revision=git.main,
                transport_comment_ids=(_CONTINUATION,),
                accepted_decision_sha256=evidence.accepted_decision_sha256,
                issue_comments=tuple(proof_comments),
                recent_comments=tuple(runtime_comments),
            )

        def publish_later_accepted_work() -> None:
            # This separate Worker/ACCEPT is only visible after the earlier
            # exact Carrier write is durable. Its requests must not be confused
            # with competing live work before the earlier Application closed.
            nonlocal later_run
            assert child_run["status"] == "completed"
            assert git.head != parent
            assert _CHILD_COMPLETED_SECOND < 51 < 52 < 53 < 56
            later_payload = {
                **git.payload(),
                "base_sha": git.head,
                "message": "Separate later requested materialization",
                "files": [
                    {
                        "path": git.path,
                        "expected_sha": git.entries(git.head)[git.path]["sha"],
                        "blob_sha": git.entries(parent)[git.path]["sha"],
                    }
                ],
            }
            later_worker = {
                **original,
                "result_content": "Independently accepted later work",
                "requested_effects": [
                    {"kind": "github-mutation", "payload_json": json.dumps(later_payload)}
                ],
            }
            later_body = "WORKER_RESULT\n" + json.dumps(later_worker)
            later_raw = json.dumps({**later_worker, "_semantic_intent_version": 2}).encode()
            later_decision = (
                "APPLICATION_DECISION\n"
                f"Request-Comment: {_LATER_REQUEST}\n"
                f"Request-Body-SHA256: {_sha(later_body.encode())}\n"
                f"Authorization-Revision: {git.main}\n"
                f"Issue: {record.issue_number}\nRole: {record.role}\n"
                f"Action: {record.action}\nChange: {record.change}\n"
                f"Result-Kind: {record.result_kind}\nDisposition: ACCEPTED\n"
                f"Worker-Result-SHA256: {_sha(later_raw)}\n"
                f"Application-Intent-B64: {base64.b64encode(later_raw).decode()}\n"
                "Reason: later independently accepted occurrence\n"
            )
            later = parse_application_decision(later_decision)
            assert later is not None and later.disposition == "ACCEPTED"
            assert later.change == record.change and later.request_comment_id != _REQUEST
            runtime_comments.append(_comment(git, _LATER_REQUEST, _SHARD, later_body, 51))
            proof_comments.append(
                _comment(git, _LATER_ACCEPT, record.issue_number, later_decision, 53, bot=True)
            )
            later_run = _native_run(
                git,
                _LATER_RUN,
                f"Scheduled Agent Application {_LATER_REQUEST}",
                _APP_PATH,
                "success",
                52,
                57,
            )
            later_run["head_sha"] = git.main
            application_runs.append(later_run)

        _apply_continuation_and_read_back(
            git,
            monkeypatch,
            tmp_path,
            preflight=preflight,
            event={"action": "created", "issue": issue, "comment": runtime_comments[-1]},
            record=record,
            parent=parent,
            already_written=case == "written",
            withdraw_before_apply=case == "admission-revoked",
            unqualified_workflow=case == "unknown-current-workflow",
            publish_terminal_job=publish_terminal_job,
            observe_dispatch=observe_dispatch,
            publish_later_accepted_work=publish_later_accepted_work,
        )


def _apply_continuation_and_read_back(
    git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    tmp: Path,
    *,
    preflight: DispatchPreflight,
    event: Mapping[str, object],
    record: effects.ApplicationDecisionRecord,
    parent: str,
    already_written: bool,
    withdraw_before_apply: bool,
    unqualified_workflow: bool,
    publish_terminal_job: Callable[[bytes | None, bytes | None], None],
    observe_dispatch: Callable[[], dispatch.ApplicationCompletion],
    publish_later_accepted_work: Callable[[], None],
) -> None:
    event_file, output_file = tmp / "event.json", tmp / "output"
    event_file.write_text(json.dumps(event))
    args = [
        "application",
        "--event-path",
        str(event_file),
        "--revision",
        git.main,
        "--default-branch",
        "main",
        "--run-attempt",
        "1",
        "--recovery-evidence-path",
        str(tmp / "recovery.json"),
        "--exception-evidence-path",
        str(tmp / "exception.json"),
    ]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setenv("GITHUB_REPOSITORY", git.repository)
    monkeypatch.setenv("GITHUB_TOKEN", _TOKEN)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
    monkeypatch.setenv("GITHUB_RUN_ID", "940")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", git.main)
    for module in (application, acceptance):
        monkeypatch.setattr(module, "acquire_current_github_preflight", lambda *_: preflight)
    git.allow_writes = True
    if withdraw_before_apply:
        git.routing = "review-implementation"
        with pytest.raises(ValueError, match="predecessor evidence is invalid"):
            application.main()
        assert git.mutations == []
        assert git.git("rev-parse", f"refs/heads/{git.branch}") == parent
        return
    if unqualified_workflow:
        # The otherwise-qualified original ACCEPT still cannot enter a new
        # Carrier write under an unaudited current workflow definition.
        with pytest.raises(RuntimeError, match="not an exact native invocation"):
            application._main_unprotected(application.ApplicationExceptionContext())
        assert git.mutations == []
        assert git.git("rev-parse", f"refs/heads/{git.branch}") == parent
        return
    assert application.main() == 0
    assert not (tmp / "exception.json").exists()
    outputs = dict(line.split("=", 1) for line in output_file.read_text().splitlines())
    recovery_path = tmp / "recovery.json"
    if already_written:
        assert outputs["carrier_required"] == "false"
        assert not recovery_path.exists()
        publish_terminal_job(None, None)
        _assert_dispatch_quality(observe_dispatch(), git.head)
        assert git.mutations == []
        return

    assert outputs["carrier_required"] == "true"
    assert git.mutations == ["git/trees", "git/commits"]
    recovery_bytes = recovery_path.read_bytes()
    recovery = json.loads(recovery_bytes)
    assert recovery["request_comment_id"] == record.request_comment_id
    assert recovery["trigger_comment_id"] == _CONTINUATION
    assert recovery["accepted_decision_sha256"] is not None
    raw_plan = base64.b64decode(outputs["carrier_plan_b64"])
    plan = carrier_transport.parse_carrier_plan_document(json.loads(raw_plan))
    assert plan.requested["commit_parents"] == [parent]
    ref = f"refs/heads/{git.branch}"
    desired = cast(str, plan.requested["sha"])
    assert git.git("rev-parse", ref) == parent
    assert git.git("diff", "--name-only", parent, desired) == git.path
    assert git.entries(desired) == {
        **git.entries(parent),
        git.path: {**git.entries(parent)[git.path], "sha": git.desired},
    }

    # Real Dispatch must expose the exact native Carrier artifact before CAS.
    publish_terminal_job(raw_plan, recovery_bytes)
    before = observe_dispatch()
    assert before.reason == "application-completion-carrier-required", before
    qualified = before.qualified_carrier
    assert qualified is not None and qualified.plan == plan
    cas_calls: list[dict[str, object]] = []

    def sandbox_cas(request: Request, **_unused: object) -> bytes:
        assert isinstance(request.data, bytes)
        content = json.loads(request.data)
        update = content["variables"]["input"]["refUpdates"]
        assert update == [{"name": ref, "beforeOid": parent, "afterOid": desired, "force": False}]
        cas_calls.append(update[0])
        git.git("update-ref", ref, desired, parent)
        git.head = desired
        cast(dict[str, object], git.prs[0]["head"])["sha"] = desired
        # An unreadable connector response after the one applied ref update.
        raise OSError("sandbox lost response")

    def qualify(
        _: carrier_transport.QualifiedCarrierPlan,
    ) -> carrier_transport.CarrierQualification:
        current = materialization.prove_materialization(
            git.payload(),
            git.source,
            repository=git.repository,
            token=_TOKEN,
            current_revision=git.main,
            default_branch="main",
            accepted_authorization_revision=record.authorization_revision,
            allow_pending_continuation=True,
            accepted_intent=True,
        )
        if (
            current.disposition == "COMPLETE"
            and current.witness is not None
            and current.witness.revision == desired
        ):
            return "COMPLETE"
        if current.disposition == "INCOMPLETE" and git.git("rev-parse", ref) == parent:
            return "ELIGIBLE"
        return "BLOCKED" if current.disposition == "CONTRADICTORY" else "UNKNOWN"

    def repository_identity(_name: str) -> object:
        return {"full_name": git.repository, "default_branch": "main", "node_id": "R_sandbox"}

    monkeypatch.setattr(carrier_transport, "github_write_bytes", sandbox_cas)
    git.routing = "review-implementation"
    with pytest.raises(RuntimeError, match="not executable"):
        carrier_transport.consume_qualified_ref_cas(
            qualified, qualify=qualify, read_repository=repository_identity, token=_TOKEN
        )
    assert cas_calls == [] and git.git("rev-parse", ref) == parent
    git.routing = git.source.action
    assert (
        carrier_transport.consume_qualified_ref_cas(
            qualified, qualify=qualify, read_repository=repository_identity, token=_TOKEN
        )
        == "reconciled-complete"
    )
    assert (
        carrier_transport.consume_qualified_ref_cas(
            qualified, qualify=qualify, read_repository=repository_identity, token=_TOKEN
        )
        == "already-complete"
    )
    assert len(cas_calls) == 1 and git.git("rev-parse", ref) == desired
    old_w = observe_dispatch()
    _assert_dispatch_quality(old_w, desired)
    publish_later_accepted_work()
    reopened_history = observe_dispatch()
    _assert_dispatch_quality(reopened_history, desired)
    assert reopened_history.quality_obligation == old_w.quality_obligation
    assert len(cas_calls) == 1 and git.git("rev-parse", ref) == desired
    assert git.mutations == ["git/trees", "git/commits"]


def _assert_dispatch_quality(completion: dispatch.ApplicationCompletion, desired: str) -> None:
    assert completion.reason == "verification-obligation-pending", completion
    assert completion.request_comment_id == _REQUEST
    assert completion.qualified_carrier is None
    quality = completion.quality_obligation
    assert quality is not None
    assert quality.revision == desired and quality.carrier_revision == desired
