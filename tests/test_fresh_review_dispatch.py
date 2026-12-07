"""Exercise the public Dispatch reader on an isolated eligible marker scope.

The formal tail shape is derived from observed #529, rebound to synthetic Git
objects in a disposable repo. This is not a replay or a claim about #530.
"""

from __future__ import annotations

import base64
import json
import sys
from datetime import date
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy import scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_checkin import checkin_title
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository

SPEC = "openspec/specs/scheduled-agent-workflow/spec.md"
STAMP = "2026-12-05T18:44:00Z"
PREFIX = "https://api.github.com/repos/"


@pytest.mark.parametrize("case", ("applicable-scope", "opaque", "current-review"))
def test_dispatch_reuses_current_marker_scope_without_historical_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    git = _ProofGitRepository(tmp_path / "physical")
    git.routing = "implement-change"
    current_marker_canonical = (
        Path(__file__).with_name("fixtures") / "pre_review_continuity_marker_specs.md"
    ).read_text()
    task = f"openspec/changes/{git.issue_change}/tasks.md"
    fork = git.commit(
        {
            SPEC: current_marker_canonical,
            task: "## 1. Implement\n\n- [x] 1.1 Perform the approved work\n",
        },
        "Reviewed default",
        (git.base,),
    )
    head = git.commit(
        {
            git.path: "Review and implement the approved work.\n",
            f"openspec/changes/{git.issue_change}/design.md": "Preserve the approved design.\n",
        },
        "Previously reviewed carrier",
        (fork,),
    )
    default_spec = current_marker_canonical
    if case == "current-review":
        default_spec = default_spec.replace(
            "Actual T MUST earn its own exact native Quality and strict OpenSpec gates.",
            "Actual T MUST earn exact native Quality and strict OpenSpec validation.",
            1,
        )
        assert default_spec != current_marker_canonical
    default = git.commit(
        {"notes.txt": "Advance default.", SPEC: default_spec},
        "Advance default",
        (fork,),
    )
    reviewed_default = default if case == "current-review" else fork
    git.main = default
    git.git("update-ref", "refs/heads/main", default)
    git.set_head(head)
    git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], git.prs[0]["base"])["sha"] = fork

    review = {
        "id": 13,
        "created_at": "2026-12-05T18:43:18Z",
        "updated_at": "2026-12-05T18:43:18Z",
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
        "issue_url": f"{PREFIX}{git.repository}/issues/322",
        "body": (
            "REVIEW_RESULT\nWorkflow: #322\n"
            f"Change: {git.issue_change}\nRole: reviewer\nAction: review-openspec\n"
            f"Result: PASS\nRevision: {head}\nDefault-Branch-Revision: {reviewed_default}\n"
            f"Application-Correlation: application:11:322:{git.issue_change}:reviewer:"
            f"review-openspec:pass:{reviewed_default}\n"
            "Repository-derived successor: Executor / implement-change\n"
            "Evidence: exact previously approved artifacts.\n"
        ),
    }
    timeline = [
        {"id": 13, "event": "commented", "created_at": review["created_at"]},
        {
            "id": 14,
            "event": "unlabeled",
            "label": {"name": "action:review-openspec"},
            "created_at": "2026-12-05T18:43:23Z",
        },
        {
            "id": 15,
            "event": "labeled",
            "label": {"name": "action:implement-change"},
            "created_at": "2026-12-05T18:43:23Z",
        },
    ]
    runtime_issue = {
        "number": 500,
        "title": checkin_title(date(2026, 12, 6)),
        "state": "open",
        "labels": [{"name": "runtime:checkin"}],
    }
    request = {
        "id": 20,
        "body": f"DISPATCH_REQUEST\nRequested-At: {STAMP}",
        "issue_url": f"{PREFIX}{git.repository}/issues/500",
        "created_at": STAMP,
        "updated_at": STAMP,
        "user": {"login": git.repository.split("/")[0]},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"action": "created", "issue": runtime_issue, "comment": request}))
    payload = tmp_path / "result.json"
    output = tmp_path / "output"

    reads: list[str] = []

    def read(repository: str, token: str, path: str, **kwargs: object) -> object:
        parsed = urlsplit(path)
        params = parse_qs(parsed.query)
        endpoint = parsed.path
        reads.append(endpoint)
        page = params.get("page", ["1"])[0]
        if endpoint == "":
            return {"full_name": repository, "default_branch": "main"}
        if endpoint == "issues":
            return [git.api(repository, token, "issues/322"), runtime_issue] if page == "1" else []
        if endpoint == "issues/500":
            return runtime_issue
        if endpoint == "issues/comments":
            # Unrelated repository history is unavailable; the current
            # scoped Issue, timeline and registered shard queue are complete.
            raise OSError("repository-wide historical comments are unavailable")
        if endpoint == "issues/500/comments":
            return [request] if page == "1" else []
        if endpoint == "issues/comments/20":
            return request
        if endpoint == "issues/322/comments":
            return [review] if page == "1" else []
        if endpoint == "issues/322/timeline":
            return timeline if page == "1" else []
        if endpoint.startswith("actions/") and endpoint.endswith("/runs"):
            return {"total_count": 0, "workflow_runs": []}
        if endpoint == f"contents/{SPEC}" and params.get("ref") == [default] and case == "opaque":
            raise OSError("exact governed candidate bytes are inaccessible")
        if endpoint.startswith("contents/"):
            revision = params["ref"][0]
            git_path = endpoint.removeprefix("contents/")
            entry = git.entries(revision).get(git_path)
            if entry is not None:
                # Preserve exact object bytes, not Git CLI fixture's trimmed text.
                raw = base64.b64encode(
                    {
                        (fork, SPEC): current_marker_canonical,
                        (default, SPEC): default_spec,
                    }.get((revision, git_path), git.git("show", f"{revision}:{git_path}")).encode()
                ).decode()
                return {"sha": entry["sha"], "encoding": "base64", "content": raw}
        return git.api(repository, token, path, **kwargs)

    def read_bytes(req: Request, **_kwargs: object) -> bytes:
        assert req.get_method() == "GET"
        assert req.full_url.startswith(f"{PREFIX}{git.repository}")
        path = req.full_url.removeprefix(f"{PREFIX}{git.repository}").lstrip("/")
        return json.dumps(read(git.repository, "local", path)).encode()

    monkeypatch.setattr(bridge, "github_read_bytes_with_retry", read_bytes)
    monkeypatch.setattr(validation, "github_read_bytes_with_retry", read_bytes)
    monkeypatch.setattr(
        runtime,
        "_github_get_object",
        lambda url, token: read(
            git.repository, token, url.removeprefix(f"{PREFIX}{git.repository}").lstrip("/")
        ),
    )
    monkeypatch.setattr(
        runtime,
        "_github_get_list_page",
        lambda url, token: read(
            git.repository, token, url.removeprefix(f"{PREFIX}{git.repository}").lstrip("/")
        ),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", git.repository)
    monkeypatch.setenv("GITHUB_TOKEN", "local")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", default)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bridge",
            "--event-path",
            str(event),
            "--revision",
            default,
            "--github-output",
            str(output),
            "--result-payload",
            str(payload),
        ],
    )
    assert bridge.main() == 0
    result = bridge.parse_dispatch_result_document(payload.read_bytes())
    assert not git.mutations
    if case == "opaque":
        assert result.disposition == "FAIL_CLOSED", result
        assert result.issue_number is None
    else:
        assert result.disposition == "AUTHORIZE", (result, reads)
        assert "issues/comments" not in reads, reads
        assert (result.issue_number, result.role, result.action) == (
            322,
            "executor",
            "implement-change",
        )
        assert result.application_continuation is None
