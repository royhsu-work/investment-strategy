"""Existing native Work admission and current carrier, from actual #529/#473 facts.

The host's independently established admission and affected scope are controlled
stand-ins; fixture native PR facts are the exact native #529/#530/#558 identities.
No historical effect is executed or historical result used as new authority.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WakeResult
from tests.test_native_current_work import REPO, issue
from tests.test_native_delivery_current import HEAD, TREE, Delivery, selection
from tests.test_native_review_current import Host

CHANGE = "verify-complete-test-only-forward-correction"
OLD_HEAD = "3655066c30ab762e056fd338082b5f4ae307264d"
ARCHIVE_HEAD = "1bce86bb4dc181c3c7b622f09740f43ce05ccbf2"
ARCHIVE_BASE = "268bdc9a5b444d909be1ff1895e4a850a0887aea"
CURRENT_MAIN = "60c880fe252f2e5f3a06ebdfcf67fd30d58c907a"
CANONICAL = f"agent/{CHANGE}"
ARCHIVE = f"agent/archive-{CHANGE}"


class ExistingWork(Host):
    def __init__(self, number: int = 529) -> None:
        super().__init__()
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/native_existing_admission.json").read_text()
        )
        unrelated = issue(2)
        unrelated["created_at"] = "2026-12-25T00:00:00Z"
        self.rows = (fixture[f"issue{number}"], unrelated)
        self.number = number
        self.base = CURRENT_MAIN
        self.admission = fixture["admission529"]
        self.followup_source = fixture["source473"]
        self.proven = True
        self.active_conflict = False
        self.malformed = False
        self.pr_hint = 558
        self.draft = False

    def read_native(self, path: str) -> object:
        if path.startswith("/issues?"):
            return list(self.rows)
        if path == f"/issues/{self.number}":
            return self.rows[0]
        if path == "/issues/comments/7402723633":
            return self.admission
        if path.startswith("/issues/comments/") and path.rsplit("/", 1)[1] in self.followup_source:
            return self.followup_source[path.rsplit("/", 1)[1]]
        if path.startswith(f"/issues/{self.number}/comments?"):
            return [self.admission] if self.number == 529 else []
        if path.startswith("/pulls?"):
            if f"head=royhsu-work:{CANONICAL}&" in path:
                return [
                    {
                        "number": 530,
                        "state": "open" if self.active_conflict else "closed",
                        "merged_at": None if self.active_conflict else "2026-12-08T07:23:24Z",
                    }
                ]
            if f"head=royhsu-work:{ARCHIVE}&" in path:
                return [{"number": 558, "state": "open", "merged_at": None}]
            return []
        if path in ("/pulls/530", "/pulls/558"):
            archive = path.endswith("558")
            opened = archive or self.active_conflict
            body = (
                f"Archive OpenSpec change `{CHANGE}`.\n\n"
                "This pull request is the repository-owned final archive snapshot. "
                "Its non-closing linkage preserves traceability while the coordination Issue "
                "remains open; independent Reviewer PASS, unchanged-head verification, current "
                "gates, and Lead terminal finalization remain required.\n\nRefs #529\n"
                if archive
                else f"Formalize OpenSpec change `{CHANGE}`.\n\nRefs #529"
            )
            if archive and self.malformed:
                body = "Refs #999"
            return {
                "number": 558 if archive else 530,
                "state": "open" if opened else "closed",
                "merged": not opened,
                "merged_at": None if opened else "2026-12-08T07:23:24Z",
                "draft": self.draft if archive else False,
                "body": body,
                "head": {
                    "ref": ARCHIVE if archive else CANONICAL,
                    "sha": ARCHIVE_HEAD if archive else OLD_HEAD,
                    "repo": {"full_name": REPO},
                },
                "base": {
                    "ref": "main",
                    "sha": ARCHIVE_BASE if archive else "f11bd0e4724d1a9054ef8388e85d5bcdf2620be3",
                    "repo": {"full_name": REPO},
                },
            }
        if path == f"/git/ref/heads/{ARCHIVE}":
            return {
                "ref": f"refs/heads/{ARCHIVE}",
                "object": {"sha": ARCHIVE_HEAD, "type": "commit"},
            }
        if path == f"/git/ref/heads/{CANONICAL}":
            if not self.active_conflict:
                raise ValueError(path)
            return {
                "ref": f"refs/heads/{CANONICAL}",
                "object": {"sha": OLD_HEAD, "type": "commit"},
            }
        if path.startswith("/branches?"):
            return [{"name": ARCHIVE, "commit": {"sha": ARCHIVE_HEAD}}]
        return super().read_native(path)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row["number"] == 2:
            return CurrentEvidence(True, "issue:2", None)
        # Existing trusted host proves the exact same Work from independently
        # established past admission. The actual source observation is not a
        # current effect or progress decision. Unknown proof remains unknown.
        if self.number == 529:
            source = reader.read_object("/issues/comments/7402723633")
            prior_admitted = (
                self.proven
                and source["id"] == 7402723633
                and source["issue_url"] == f"{self.root}/issues/529"
                and source["updated_at"] == source["created_at"]
                and source["body"] == self.admission["body"]
            )
            return CurrentEvidence(
                True,
                "issue:529",
                CHANGE,
                repository_source_qualified=prior_admitted,
                pr_number=self.pr_hint,
                research_adequate=True,
            )
        # Bounded #473 Human-directed required follow-up was already admitted;
        # its source was independently resolved from #470, not this row's
        # actor, labels or literal source grammar. No prior Action result
        # supplies a fresh authority. Distinct test variation assumes the
        # relevant external prerequisites are cleared.
        source = reader.read_object("/issues/comments/7128792382")
        assert source["issue_url"] == f"{self.root}/issues/470"
        assert source["created_at"] == source["updated_at"]
        assert "7128792382" in str(row["body"])
        return CurrentEvidence(
            True,
            "issue:473",
            None,
            repository_source_qualified=self.proven,
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "mark_pull_request_ready_for_review":
            assert args["pr_number"] == 558
            self.draft = False
            self.calls.append((operation, args))
            return {"isError": False}
        return super().execute(operation, args)

    def wake(self) -> WakeResult:

        def observe(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected is not None

        return run_normal_wake(
            "Manual wake",
            source_revision=self.base,
            get=self.get,
            execute=self.execute,
            qualify=self.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: False,
            perform=observe,
        )


def test_existing_admitted_no_source_selects_current_archive_not_previous_merged_pr() -> None:
    host = ExistingWork()
    assert not any(line.startswith("Source:") for line in str(host.rows[0]["body"]).splitlines())
    result = host.wake()
    assert result.selected is not None
    assert result.selected.issue_number == 529
    assert result.selected.pr_number == 558
    assert result.selected.head == ARCHIVE_HEAD
    assert result.selected.ref == ARCHIVE
    assert not host.calls


def test_existing_admitted_preactivation_with_composite_source_is_not_new_defer() -> None:
    host = ExistingWork(473)
    assert "Source: #470 /" in str(host.rows[0]["body"])
    result = host.wake()
    assert result.selected is not None and result.selected.issue_number == 473
    assert result.selected.change is None
    assert not host.calls


@pytest.mark.parametrize("problem", ["unknown-admission", "competing-open", "malformed-link"])
def test_affected_uncertainty_does_not_block_unrelated_work(problem: str) -> None:
    host = ExistingWork()
    host.proven = problem != "unknown-admission"
    host.active_conflict = problem == "competing-open"
    host.malformed = problem == "malformed-link"
    result = host.wake()
    assert result.selected is not None and result.selected.issue_number == 2
    assert not host.calls


def test_current_carrier_writer_requires_fresh_authority_and_observes_existing_ref() -> None:
    host = ExistingWork()
    # Controlled per-target current base at the exact existing PR base, not a
    # claim that actual live #558 is currently refreshed or ready for release.
    host.base = ARCHIVE_BASE
    host.draft = True
    allow = False

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected is not None and wake.selected.pr_number == 558
        result = writer.ready_candidate(
            wake.selected, pr_number=558, head=ARCHIVE_HEAD, base=ARCHIVE_BASE
        )
        assert result.status == ("observed" if allow else "held")

    for authorized in (False, True):
        allow = authorized
        run_normal_wake(
            "Manual wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_, authorized=authorized: authorized,
            perform=perform,
        )
    assert [name for name, _ in host.calls] == ["mark_pull_request_ready_for_review"]
    assert not host.draft


def test_previously_admitted_direct_owner_can_reuse_actual_carrier() -> None:
    host = ExistingWork()
    host.rows[0]["performed_via_github_app"] = None
    result = host.wake()
    assert result.selected is not None and result.selected.ref == ARCHIVE
    assert result.selected.pr_number == 558


def test_new_competing_carrier_holds_old_selected_writer_without_reselection() -> None:
    host = ExistingWork()
    host.base = ARCHIVE_BASE
    host.draft = True

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        assert wake.selected is not None and wake.selected.pr_number == 558
        host.active_conflict = True
        assert (
            writer.ready_candidate(
                wake.selected, pr_number=558, head=ARCHIVE_HEAD, base=ARCHIVE_BASE
            ).status
            != "observed"
        )

    run_normal_wake(
        "Manual wake",
        source_revision=host.base,
        get=host.get,
        execute=host.execute,
        qualify=host.assess,
        idle_policy=lambda _: False,
        authorize=lambda *_: True,
        perform=perform,
    )
    assert not host.calls


def test_exact_existing_branch_merge_readback_without_replay() -> None:
    branch = "agent/previously-observed-native-ref"

    class ExistingDelivery(Delivery):
        def __init__(self) -> None:
            super().__init__()
            self.rows[0]["performed_via_github_app"] = {"slug": "chatgpt-codex-connector"}
            native_head = self.pr["head"]
            assert isinstance(native_head, dict)
            native_head["ref"] = branch
            self.facts[1] = replace(
                self.facts[1],
                repository_source_qualified=True,
                ref=branch,
            )

        def read_object(self, path: str) -> Native:
            if path == f"/git/ref/heads/{branch}":
                return {"ref": f"refs/heads/{branch}", "object": {"sha": HEAD, "type": "commit"}}
            return super().read_object(path)

    native = ExistingDelivery()
    selected = replace(selection(), ref=branch)
    writer = NativeWorkWriter(
        native, native.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    assert writer.merge_candidate(selected, intended_tree=TREE).status == "observed"
    assert writer.merge_candidate(selected, intended_tree=TREE).status == "observed"
    assert [name for name, _ in native.calls] == ["merge_pull_request"]
