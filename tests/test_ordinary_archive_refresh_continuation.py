"""Ordinary Archive refresh: native async effect, durable recovery, formal successor."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from investment_strategy import issue_comment_bridge as intake
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_runtime as runtime
from tests.test_r9_historical_owner_recovery import ARCHIVE, MAIN, REPO, TOKEN, A, B, _raw_comment
from tests.test_r9_nminus1_refresh_lifecycle import NEW_ARCHIVE, RefreshStore


class AsyncRefreshStore(RefreshStore):
    def __init__(self) -> None:
        super().__init__()
        self.dispatched = False
        self.wrong_source = False
        self.recovery: dict[int, bytes] = {}

    def read(self, repository: str, token: str, path: str, **kwargs: Any) -> Any:
        url = urlsplit(path).path
        if kwargs.get("method") == "POST" and url.endswith("openspec-archive.yml/dispatches"):
            assert not self.dispatched
            self.dispatched = True
            result = super().read(repository, token, path, **kwargs)
            # Dispatch acknowledgement is not Archive completion.
            self.refreshed = False
            return result
        if self.wrong_source and url == f"compare/{MAIN}...{NEW_ARCHIVE}":
            return {"status": "diverged", "ahead_by": 1, "behind_by": 1}
        if url.startswith("actions/runs/"):
            parts = url.split("/")
            run_id = int(parts[2])
            if run_id in self.recovery:
                raw = self.recovery[run_id]
                if parts[-1] == "artifacts":
                    return {
                        "total_count": 1,
                        "artifacts": [
                            {
                                "id": run_id * 10 + 2,
                                "name": "application-recovery-evidence",
                                "expired": False,
                                "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
                                "workflow_run": {"id": run_id, "head_sha": MAIN},
                            }
                        ],
                    }
                if parts[-1] == "jobs":
                    result = super().read(repository, token, path, **kwargs)
                    for job in result["jobs"]:
                        job["steps"].append(
                            {
                                "name": "Upload exact application recovery evidence",
                                "status": "completed",
                                "conclusion": "success",
                            }
                        )
                    return result
        return super().read(repository, token, path, **kwargs)

    def artifact(self, repository: str, token: str, path: str) -> bytes:
        artifact_id = int(path.split("/")[2])
        if artifact_id // 10 in self.recovery:
            return self.recovery[artifact_id // 10]
        return super().artifact(repository, token, path)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().install(monkeypatch)
        monkeypatch.setattr(app, "read_github_artifact_bytes", self.artifact)
        monkeypatch.setattr(effects.time, "sleep", lambda _: None)

    def wake(self, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> int:
        path = tmp_path / ("recovery-" + str(event["comment"]["id"]) + ".json")
        output = tmp_path / ("output-" + str(event["comment"]["id"]))
        real_main = app._main_unprotected

        def capture(context: app.ApplicationExceptionContext) -> int:
            sys.argv += ["--recovery-evidence-path", str(path)]
            monkeypatch.setenv("GITHUB_OUTPUT", str(output))
            return real_main(context)

        with monkeypatch.context() as scoped:
            scoped.setattr(app, "_main_unprotected", capture)
            result = super().wake(event, scoped, tmp_path)
        if path.exists():
            self.recovery[event["comment"]["id"] * 10 + 3] = path.read_bytes()
        return result

    def continuation_event(self, body: str) -> dict[str, Any]:
        identifier = self._next_id()
        stamp = self._next_time()
        row = _raw_comment(
            {
                "id": identifier,
                "body": body,
                "user": {"login": "royhsu-work", "id": 38490879},
                "created_at": stamp,
                "updated_at": stamp,
            },
            578,
            "chatgpt-codex-connector",
        )
        self.requests[identifier] = row
        return {
            "action": "created",
            "repository": {"full_name": REPO, "default_branch": "main"},
            "issue": self.issue(578),
            "sender": row["user"],
            "comment": row,
        }


def test_ordinary_archive_refresh_continuation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = AsyncRefreshStore()
    store.install(monkeypatch)
    assert store.wake(store.marker(B), monkeypatch, tmp_path) == 0
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    assert store.wake(store.reviewer_finding_event(), monkeypatch, tmp_path) == 0
    refresh = store.lead_event()
    owner = refresh["comment"]["id"]
    store.wake(refresh, monkeypatch, tmp_path)
    assert store.dispatched
    assert not store.refreshed
    assert not store.results(owner)
    assert store.labels == ["action:finalize-change"]
    recovery = json.loads(store.recovery[owner * 10 + 3])
    assert recovery["failure_evidence"]["failed_effect_index"] == 0
    assert recovery["failure_evidence"]["failed_effect_kind"] == "github-mutation"

    source = runtime.WorkerRequest(529, "lead", "finalize-change")
    unchanged_writes = len(store.writes)
    pending = intake.qualify_application_completion(
        REPO, TOKEN, source=source, current_revision=MAIN, read=store.read
    )
    assert (
        pending.accepted_proof is not None and pending.accepted_proof.continuation == "OBSERVE"
    ), pending
    assert len(store.writes) == unchanged_writes

    # An exact run acknowledgement alone is insufficient: new Archive
    # branch and PR must derive from the currently authorized source.
    store.refreshed = True
    store.wrong_source = True
    stale = intake.qualify_application_completion(
        REPO, TOKEN, source=source, current_revision=MAIN, read=store.read
    )
    assert stale.accepted_proof is not None and stale.accepted_proof.continuation == "OBSERVE", (
        stale
    )
    assert len(store.writes) == unchanged_writes
    store.wrong_source = False
    completion = intake.qualify_application_completion(
        REPO, TOKEN, source=source, current_revision=MAIN, read=store.read
    )
    assert completion.request_comment_id == owner
    assert completion.state == "RESUMABLE", completion
    body = intake._application_continuation_body(
        repository=REPO,
        token=TOKEN,
        source=source,
        request_comment_id=owner,
        predecessor_evidence=completion.recovery_artifact,
        read=store.read,
        current_revision=MAIN,
    )
    assert body is not None
    assert store.wake(store.continuation_event(body), monkeypatch, tmp_path) == 0
    assert len(store.results(owner)) == 1
    assert f"Revision: {NEW_ARCHIVE}" in store.results(owner)[0]["body"]
    assert store.labels == ["action:review-archive"]
    assert (
        len([row for row in store.writes if row[1].endswith("openspec-archive.yml/dispatches")])
        == 1
    )
    assert store.selector().selected_routing == ("reviewer", "review-archive")
    reviewer = store.reviewer_finding_event()
    reviewer["comment"]["body"] = reviewer["comment"]["body"].replace(ARCHIVE, NEW_ARCHIVE)
    assert store.wake(reviewer, monkeypatch, tmp_path) == 0
    assert len(store.results(reviewer["comment"]["id"])) == 1
    assert store.selector().selected_routing == ("lead", "finalize-change")
