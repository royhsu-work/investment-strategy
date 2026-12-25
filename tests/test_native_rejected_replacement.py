"""Actual Lead/writer replacement with representative no-egress native I/O."""

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.scheduled_agent_effects import (
    NativeFileEdit,
    NativeWorkWriter,
    NativeWriteResult,
)
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult, WorkSelection
from tests.test_native_current_work import REPO
from tests.test_native_rejected_withdrawal import Rejected


class Rejection(NamedTuple):
    pr_number: int
    head: str
    ref: str
    decision_id: int


@dataclass(frozen=True)
class ReplacementAssessment(CurrentEvidence):
    # The existing host supplies the independently resolved domain assessment.
    # Keep the fixture structurally compatible in the test-only revision before
    # the production evidence type supports this observation.
    rejected_candidate: Any = None


class ReplacementHost(Rejected):
    branch: str | None = None
    title = "Fresh material"
    body = "Refs #1"
    message = "Native complete proposal"

    def __init__(self) -> None:
        super().__init__()
        fixture = json.loads((Path(__file__).parent / "fixtures/native_lead_git.json").read_text())
        base, head = fixture["base"], fixture["head"]
        self.base = base["sha"]
        self.new_head = head["sha"]
        self.new_tree = head["tree"]
        self.authored = {
            path: content for path, content in head["files"].items() if path not in base["files"]
        }
        for name, record in (("fresh-base", base), ("fresh-head", head)):
            file_blobs = {row["path"]: row["sha"] for row in record["rows"]}
            self.blobs.update({file_blobs[path]: value for path, value in record["files"].items()})
            self.data[name] = {
                **record,
                "files": file_blobs,
                "parents": [] if name == "fresh-base" else [{"sha": self.base}],
            }
        self.new_ref: str | None = None
        self.new_pr: Native | None = None
        self.pr_reply_missing = True
        self.held_resources.add("issue:1/pr:503")

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row["number"] != 1 or not self.closed:
            return super().assess(row, reader)
        return ReplacementAssessment(
            True,
            "issue:1",
            "candidate",
            research_adequate=True,
            proposal_complete=False,
            rejected_candidate=Rejection(503, self.old_head, "agent/candidate", 813),
        )

    def read_native(self, path: str) -> object:
        if path.startswith("/pulls?") and "head=royhsu-work:agent/candidate&" not in path:
            return [] if self.new_pr is None else [self.new_pr]
        if path.startswith("/git/ref/heads/") and path not in (
            "/git/ref/heads/main",
            "/git/ref/heads/agent/candidate",
        ):
            if self.new_ref is None or path != f"/git/ref/heads/{self.branch}":
                raise ValueError(path)
            return {
                "ref": f"refs/heads/{self.branch}",
                "object": {"sha": self.new_ref, "type": "commit"},
            }
        if path.startswith("/branches?"):
            branches = [{"name": "agent/candidate", "commit": {"sha": self.old_head}}]
            if self.new_ref is not None and self.branch is not None:
                branches.append({"name": self.branch, "commit": {"sha": self.new_ref}})
            return branches
        if path == "/pulls/504" and self.new_pr is not None:
            return self.new_pr
        if path == f"/git/commits/{self.new_head}":
            return {
                "sha": self.new_head,
                "tree": {"sha": self.new_tree},
                "parents": [{"sha": self.base}],
                "message": self.message,
            }
        if path.startswith("/git/blobs/"):
            blob = path.rsplit("/", 1)[1]
            return {
                "sha": blob,
                "encoding": "base64",
                "content": base64.b64encode(self.blobs[blob].encode()).decode(),
            }
        return super().read_native(path)

    def authorize(
        self, selected: WorkSelection, row: Native, facts: CurrentEvidence, op: str, data: Native
    ) -> bool:
        if op == "update_pull_request":
            return super().authorize(selected, row, facts, op, data)
        return (
            self.closed
            and row["number"] == selected.issue_number == 1
            and row["state"] == "open"
            and facts.change == selected.change == "candidate"
            and selected.ref == self.branch
            and data.get("branch", data.get("branch_name")) == self.branch
            and op in ("create_commit", "create_branch", "create_pull_request")
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "update_pull_request":
            return super().execute(operation, args)
        self.calls.append((operation, args))
        if operation == "create_commit":
            assert args["parent_sha"] == self.base and args["tree_sha"] == self.new_tree
            return {"isError": False, "structuredContent": {"sha": self.new_head}}
        if operation == "create_branch":
            assert args["branch_name"] == self.branch and self.new_ref is None
            assert args["sha"] == self.new_head
            self.new_ref = self.new_head
        elif operation == "create_pull_request":
            assert args["head"] == self.branch and args["draft"] is True
            assert args["base"] == "main" and self.new_ref == self.new_head
            assert self.new_pr is None
            if self.pr_reply_missing:
                self.pr_reply_missing = False
            else:
                self.new_pr = {
                    "number": 504,
                    "state": "open",
                    "merged": False,
                    "merged_at": None,
                    "draft": True,
                    "title": args["title"],
                    "body": args["body"],
                    "head": {
                        "ref": self.branch,
                        "sha": self.new_ref,
                        "repo": {"full_name": REPO},
                    },
                    "base": {"ref": "main", "sha": self.base, "repo": {"full_name": REPO}},
                }
        else:
            raise AssertionError(operation)
        return {"isError": True, "status": 503, "body": "reply lost"}

    def wake(self, perform: Callable[[WakeResult, NativeWorkWriter], None]) -> WakeResult:
        return run_normal_wake(
            "manual",
            source_revision=self.base,
            get=self.get,
            execute=self.execute,
            qualify=self.assess,
            idle_policy=lambda _: False,
            authorize=self.authorize,
            perform=perform,
            ref_update_protected=lambda selected, branch, before: (
                selected.issue_number == 1 and branch == self.branch and before == self.new_ref
            ),
        )


def test_withdrawn_work_creates_fresh_material_and_recovers_partial_and_lost_pr() -> None:
    host = ReplacementHost()
    results: list[NativeWriteResult] = []

    def withdraw(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected and wake.selected.pr_number == 503
        results.append(LeadWork(writer, wake.selected).withdraw_rejected_candidate(decision_id=813))

    host.wake(withdraw)
    assert results[-1].status == "observed"
    assert host.closed and not host.merged and host.head == host.old_head

    def persist(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected and wake.selected.issue_number == 1
        assert wake.selected.source == "issue:1" and wake.selected.change == "candidate"
        assert wake.selected.pr_number is None
        assert (
            wake.selected.ref is not None
            and wake.selected.ref != "agent/candidate"
            and wake.selected.ref.count("/") <= 1
            and wake.selected.head is None
        ), "qualified withdrawal must select a fresh carrier, never the rejected ref"
        host.branch = wake.selected.ref
        results.append(
            LeadWork(writer, wake.selected).persist_candidate(
                parent=host.base,
                tree=host.new_tree,
                files=tuple(
                    NativeFileEdit(path, None, content) for path, content in host.authored.items()
                ),
                message=host.message,
                title=host.title,
                body=host.body,
            )
        )

    host.wake(persist)
    assert host.new_ref == host.new_head and host.new_pr is None
    assert results[-1].status != "observed"

    def link(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected and wake.selected.issue_number == 1
        assert wake.selected.pr_number is None and wake.selected.head == host.new_head
        assert wake.selected.ref == host.branch
        results.append(
            LeadWork(writer, wake.selected).link_existing_candidate(
                title=host.title, body=host.body
            )
        )

    host.wake(link)
    assert results[-1].status == "observed" and results[-1].identity == 504
    observed = host.wake(lambda *_: None).selected
    assert observed and observed.issue_number == 1 and observed.pr_number == 504
    assert observed.ref == host.branch and observed.head == host.new_head
    assert host.head == host.old_head and host.closed and host.rows[0]["state"] == "open"
    assert [op for op, _ in host.calls] == [
        "update_pull_request",
        "create_commit",
        "create_branch",
        "create_pull_request",
        "create_pull_request",
    ]
