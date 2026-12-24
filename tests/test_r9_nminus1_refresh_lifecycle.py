"""Actual ordinary Lead refresh dispatch after complete historical pair."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as intake
from investment_strategy import scheduled_agent_runtime as runtime
from tests.test_r9_historical_owner_recovery import (
    ARCHIVE,
    CHANGE,
    MAIN,
    REPO,
    TOKEN,
    A,
    B,
    NativeStore,
    _raw_comment,
)

NEW_ARCHIVE = "e" * 40
NEW_TREE = "7" * 40
FUTURE_MAIN = "c" * 40


class _SettlementProof(Protocol):
    archive_head: str | None
    current_revision: str
    result_comment_ids: tuple[int, ...]
    route_event_ids: tuple[int, ...]


class _HistoricalArchiveQualification(Protocol):
    def qualify_historical_archive_successor(
        self,
        repository: str,
        token: str,
        *,
        issue_number: int,
        change: str,
        comments: tuple[Mapping[str, object], ...],
        current_revision: str,
        read: intake.GitHubReader,
        current_routing: tuple[str, str] | None = ("reviewer", "review-archive"),
    ) -> _SettlementProof | None: ...


# Describe the future interface instead of importing it from the preimage.
# Actual production ingress/routing assertions precede each proof call.
_qualification = cast(_HistoricalArchiveQualification, intake)


class RefreshStore(NativeStore):
    """Transport-level simulated Archive workflow completion and new PR head."""

    def __init__(self) -> None:
        super().__init__()
        self.refreshed = False
        self.advance_default = False

    def lead_event(self) -> dict[str, Any]:
        request = self._next_id()
        stamp = self._next_time()
        worker = {
            "issue_number": 529,
            "role": "lead",
            "action": "finalize-change",
            "change": CHANGE,
            "result_kind": "archive-ready",
            "result_content": "Archive review findings require a fresh Archive.",
            "requested_effects": [],
        }
        row = _raw_comment(
            {
                "id": request,
                "body": "WORKER_RESULT\n" + json.dumps(worker),
                "created_at": stamp,
                "updated_at": stamp,
                "user": {"login": "royhsu-work", "id": 38490879},
            },
            578,
            "chatgpt-codex-connector",
        )
        self.requests[request] = row
        return {
            "action": "created",
            "repository": {"full_name": REPO, "default_branch": "main"},
            "issue": self.issue(578),
            "sender": row["user"],
            "comment": row,
        }

    def read(self, repository: str, token: str, path: str, **kwargs: Any) -> Any:
        url = urlsplit(path)
        method = kwargs.get("method", "GET")
        if method == "POST" and url.path == "actions/workflows/openspec-archive.yml/dispatches":
            assert not self.refreshed
            inputs = kwargs["payload"]["inputs"]
            assert inputs == {
                "issue": "529",
                "change": CHANGE,
                "revision": MAIN,
                "request_key": f"archive-529-{MAIN}",
            }
            self.operations.append((method, path))
            self.writes.append((method, path, copy.deepcopy(kwargs["payload"])))
            # Native workflow effect, not a manually fabricated ACCEPT or result:
            # fresh output is content-compatible but no longer historical B head.
            self.refreshed = True
            return None
        if method == "GET" and url.path == f"compare/{MAIN}...{ARCHIVE}":
            return {
                "status": "diverged",
                "ahead_by": 1,
                "behind_by": 1,
                "base_commit": {"sha": MAIN},
            }
        if self.advance_default and method == "GET":
            if url.path in {"git/ref/heads/main", "git/refs/heads/main"}:
                return {"object": {"sha": FUTURE_MAIN}}
            if url.path.startswith("compare/") and url.path.endswith(f"...{FUTURE_MAIN}"):
                previous = url.path.split("/", 1)[1].split("...", 1)[0]
                prior = super().read(repository, token, f"compare/{previous}...{MAIN}", **kwargs)
                if prior is not None:
                    return {
                        "status": "ahead",
                        "ahead_by": 1,
                        "behind_by": 0,
                        "base_commit": {"sha": previous},
                        "merge_base_commit": {"sha": previous},
                    }
            if url.path.startswith("contents/") and parse_qs(url.query).get("ref") == [FUTURE_MAIN]:
                # A legitimate subsequent Runtime repair changes live source
                # qualification. The historical proof must not require these
                # files to equal the now-consumed maintenance head.
                return {"sha": "d" * 40, "type": "file"}
        if self.refreshed and method == "GET":
            if url.path in {
                f"git/ref/heads/agent/archive-{CHANGE}",
                f"git/refs/heads/agent/archive-{CHANGE}",
            }:
                self.operations.append((method, path))
                return {"object": {"sha": NEW_ARCHIVE}}
            if url.path == "pulls/558":
                result = super().read(repository, token, path, **kwargs)
                result["head"]["sha"] = NEW_ARCHIVE
                return result
            if url.path == f"compare/{MAIN}...{NEW_ARCHIVE}":
                return {
                    "status": "ahead",
                    "ahead_by": 1,
                    "behind_by": 0,
                    "base_commit": {"sha": MAIN},
                    "merge_base_commit": {"sha": MAIN},
                }
            if url.path == f"git/commits/{NEW_ARCHIVE}":
                return {"sha": NEW_ARCHIVE, "tree": {"sha": NEW_TREE}, "parents": [{"sha": MAIN}]}
            if url.path == f"git/trees/{NEW_TREE}":
                tree = self._tree(ARCHIVE)
                latest = self._tree(MAIN)
                for row in tree["tree"]:
                    if not row["path"].startswith("openspec/"):
                        row["sha"] = next(
                            r["sha"] for r in latest["tree"] if r["path"] == row["path"]
                        )
                tree["sha"] = NEW_TREE
                return tree
            if url.path == "actions/workflows/openspec-archive.yml/runs":
                response = super().read(repository, token, path, **kwargs)
                query = parse_qs(url.query)
                if query.get("head_sha", [MAIN]) == [MAIN] and query.get("page", ["1"]) == ["1"]:
                    response["workflow_runs"].append(
                        {
                            "id": 99990001,
                            "run_attempt": 1,
                            "head_sha": MAIN,
                            "display_title": f"OpenSpec Archive archive-529-{MAIN}",
                            "status": "completed",
                            "conclusion": "success",
                            "event": "workflow_dispatch",
                            "path": ".github/workflows/openspec-archive.yml",
                            "head_branch": "main",
                        }
                    )
                    response["total_count"] += 1
                return response
        return super().read(repository, token, path, **kwargs)


def test_original_owners_remain_settled_after_ordinary_archive_refresh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = RefreshStore()
    store.install(monkeypatch)
    assert store.wake(store.marker(B), monkeypatch, tmp_path) == 0
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    assert store.wake(store.reviewer_finding_event(), monkeypatch, tmp_path) == 0
    assert store.selector().selected_routing == ("lead", "finalize-change")
    refresh = store.lead_event()
    assert store.wake(refresh, monkeypatch, tmp_path) == 0
    assert store.refreshed, store.writes
    assert len(store.results(refresh["comment"]["id"])) == 1
    assert len(store.results(A)) == len(store.results(B)) == 1
    # Both old accepted owners must remain consumed after a new exact
    # ordinary Archive workflow changed the target head. No special recovery
    # or historical result replay is authorized.
    proof = _qualification.qualify_historical_archive_successor(
        REPO,
        TOKEN,
        issue_number=529,
        change=CHANGE,
        comments=tuple(store.comments),
        current_revision=MAIN,
        read=store.read,
        current_routing=("reviewer", "review-archive"),
    )
    assert proof is not None and proof.archive_head == ARCHIVE
    assert len(proof.result_comment_ids) == 2
    assert len(proof.route_event_ids) == 2
    assert store.selector().selected_routing == ("reviewer", "review-archive")
    # Exercise the next actual current source, not a non-current Lead
    # lookup while the Issue belongs to Reviewer.
    reviewer = store.reviewer_finding_event()
    reviewer["comment"]["body"] = reviewer["comment"]["body"].replace(ARCHIVE, NEW_ARCHIVE)
    assert store.wake(reviewer, monkeypatch, tmp_path) == 0
    assert len(store.results(reviewer["comment"]["id"])) == 1
    assert store.selector().selected_routing == ("lead", "finalize-change")
    completion = intake.qualify_application_completion(
        REPO,
        TOKEN,
        source=runtime.WorkerRequest(529, "lead", "finalize-change"),
        current_revision=MAIN,
        read=store.read,
    )
    assert completion.state == "NONE", completion


def test_consumed_repair_uses_settlement_revision_across_later_default_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = RefreshStore()
    store.install(monkeypatch)
    assert store.wake(store.marker(B), monkeypatch, tmp_path) == 0
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    assert store.wake(store.reviewer_finding_event(), monkeypatch, tmp_path) == 0
    assert store.wake(store.lead_event(), monkeypatch, tmp_path) == 0
    assert store.refreshed
    store.advance_default = True
    writes = list(store.writes)
    proof = _qualification.qualify_historical_archive_successor(
        REPO,
        TOKEN,
        issue_number=529,
        change=CHANGE,
        comments=tuple(store.comments),
        current_revision=FUTURE_MAIN,
        read=store.read,
        current_routing=("reviewer", "review-archive"),
    )
    assert proof is not None and proof.archive_head == ARCHIVE
    assert proof.current_revision == FUTURE_MAIN
    assert len(proof.result_comment_ids) == 2
    assert store.selector().selected_routing == ("reviewer", "review-archive")
    assert store.writes == writes
