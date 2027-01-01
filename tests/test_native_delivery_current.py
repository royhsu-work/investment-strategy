"""No-egress tests of the native merge and closure boundary."""

import json
import shutil
import subprocess
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, cast

from investment_strategy.native_review_work import (
    HistoricalGateApproval,
    NativePRReview,
    ReviewSource,
    persist_review,
)
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_validation_resource import HistoricalGateAttempt
from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader, manual_wake
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    DependencyBinding,
    DependencyOutcome,
    Native,
    OutcomeEvidence,
    WorkSelection,
)
from tests.test_native_current_work import REPO, blocker, issue, native_pr
from tests.test_native_review_current import Host, current_authoring_history
from tests.test_native_work_writer import NativeRepository

BASE = "a" * 40
HEAD = "b" * 40
TREE = "c" * 40
MERGE = "d" * 40


class Delivery(NativeRepository):
    def __init__(self) -> None:
        super().__init__()
        self.rows = (issue(1, "candidate"), issue(2))
        self.pr = dict(native_pr(7, 1, "candidate"))
        self.pr["head"] = {"ref": "agent/candidate", "sha": HEAD, "repo": {"full_name": REPO}}
        self.pr["base"] = {"ref": "main", "sha": BASE, "repo": {"full_name": REPO}}
        self.pr["draft"] = False
        self.pr["mergeable"] = True
        self.pr["commits"] = 1
        self.pr["merge_commit_sha"] = None
        self.main = BASE
        self.unavailable = False
        self.facts[1] = CurrentEvidence(
            True,
            "issue:1",
            "candidate",
            pr_number=7,
            native_pr=self.pr,
            ref="agent/candidate",
            head=HEAD,
            base=BASE,
            native_ref_sha=HEAD,
            proposal_complete=True,
            semantic_review_pass=True,
            independent_review_pass=True,
            implementation_complete=True,
            exact_checks_pass=True,
            merge_authorized=True,
        )

    def governance(self) -> CurrentGovernance:
        return replace(super().governance(), revision=self.main)

    def read_object(self, path: str) -> Native:
        if path == "/pulls/7":
            return self.pr
        if path == "/git/ref/heads/main":
            return {"ref": "refs/heads/main", "object": {"sha": self.main, "type": "commit"}}
        if path == "/git/ref/heads/agent/candidate":
            return {"ref": "refs/heads/agent/candidate", "object": {"sha": HEAD, "type": "commit"}}
        if path == f"/git/commits/{HEAD}":
            return {"sha": HEAD, "tree": {"sha": TREE}, "parents": [{"sha": BASE}]}
        if path == f"/git/commits/{MERGE}":
            if self.unavailable:
                raise ValueError("temporarily unavailable commit")
            return {"sha": MERGE, "tree": {"sha": TREE}, "parents": [{"sha": BASE}, {"sha": HEAD}]}
        if path == f"/compare/{BASE}...{HEAD}":
            return {
                "base_commit": {"sha": BASE},
                "merge_base_commit": {"sha": BASE},
                "status": "ahead",
                "behind_by": 0,
            }
        raise ValueError(path)

    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
        if path == "/pulls/7/commits?":
            return ({"sha": HEAD, "commit": {"message": "Implementation"}},)
        return super().read_collection(path, identity)

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "merge_pull_request":
            self.calls.append((operation, args))
            assert args["expected_head_sha"] == HEAD
            if self.mode == "absent":
                self.mode = "normal"
                return {"isError": True, "status": 503}
            if self.mode == "unknown":
                self.unavailable = True
            self.pr.update(state="closed", merged=True, merge_commit_sha=MERGE)
            self.main = MERGE
            self.facts[1] = replace(self.facts[1], merged=True)
            return {"isError": True}  # lost response; facts are authoritative
        return super().execute(operation, args)


def selection() -> WorkSelection:
    return WorkSelection(
        REPO,
        BASE,
        1,
        "candidate",
        "executor",
        "merge-pr",
        "issue:1",
        7,
        HEAD,
        BASE,
        "agent/candidate",
    )


def test_merge_lost_response_recognizes_actual_exact_merge_without_replay() -> None:
    native = Delivery()
    writer = NativeWorkWriter(
        native, native.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "observed"
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "observed"
    assert len(native.calls) == 1


def test_no_native_protection_no_merge() -> None:
    native = Delivery()
    writer = NativeWorkWriter(native, native.execute, lambda *_: True)
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "held"
    assert not native.calls


def test_conflict_or_wrong_expected_tree_never_writes() -> None:
    native = Delivery()
    writer = NativeWorkWriter(
        native, native.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    assert writer.merge_candidate(selection(), intended_tree="e" * 40).status != "observed"
    native.pr["mergeable"] = False
    assert writer.merge_candidate(selection(), intended_tree=TREE).status != "observed"
    native.pr["mergeable"] = True
    native.main = "e" * 40
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "unknown"
    native.main = BASE
    native.pr["body"] = "Refs #1\nCloses #1"
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "held"
    assert not native.calls


class RealGitDelivery(Host):
    """Network-free native service fixture backed by independently generated Git objects."""

    def __init__(self) -> None:
        super().__init__()
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/native_delivery_git.json").read_text()
        )
        self.data, self.blobs = fixture["commits"], fixture["blobs"]
        self.base = self.data["base"]["sha"]
        self.original_base = self.base
        self.head = self.data["head"]["sha"]
        self.merged = False
        self.deleted = False
        self.retention_approved = False
        self.actual_remaining_archive = False
        self.lifecycle_events: tuple[Native, ...] = ()
        self.required_tracker: int | None = None
        self.mergeable: bool | None = True
        self.declarations[2] = (blocker(2, 10, "Blocked by: #1"),)

    def read_native(self, path: str) -> object:
        if path.startswith("/issues?"):
            return [row for row in self.rows if row["state"] == "open"]
        if path.startswith("/issues/1/events?"):
            return list(self.lifecycle_events)
        if path == "/issues/3":
            row = self.issue(3)
            if row is None:
                raise ValueError(path)
            return row
        if path.startswith("/pulls?"):
            return [{"number": 503}]
        if path == "/pulls/503":
            result = cast(dict[str, Any], super().read_native(path))
            result["base"]["sha"] = self.original_base
            result.update(
                mergeable=self.mergeable,
                merged=self.merged,
                merged_at="2026-01-02T00:00:00Z" if self.merged else None,
                state="closed" if self.merged else "open",
                merge_commit_sha=self.data["merge"]["sha"] if self.merged else None,
                commits=2,
            )
            return result
        if path.startswith("/pulls/503/commits?"):
            return [
                {"sha": self.data[x]["sha"], "commit": {"message": self.data[x]["message"]}}
                for x in ("implementation", "head")
            ]
        if path.startswith("/compare/"):
            left, right = path.removeprefix("/compare/").split("...")
            parents = {
                entry["sha"]: [p["sha"] for p in entry["parents"]] for entry in self.data.values()
            }
            pending = [right]
            seen = set()
            while pending:
                candidate = pending.pop()
                if candidate not in seen:
                    seen.add(candidate)
                    pending.extend(parents.get(candidate, ()))
            return {
                "base_commit": {"sha": left},
                "merge_base_commit": {"sha": left},
                "status": "ahead" if left in seen else "diverged",
                "behind_by": 0 if left in seen else 1,
            }
        if path == "/git/ref/heads/agent/candidate" and self.deleted:
            raise ValueError(path)
        if path.startswith("/branches?"):
            return (
                [] if self.deleted else [{"name": "agent/candidate", "commit": {"sha": self.head}}]
            )
        return super().read_native(path)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row["number"] != 1:
            return CurrentEvidence(True, f"issue:{row['number']}", None)
        archive = "openspec/changes/archive/2026-01-01-candidate/"
        task = reader.read_source(self.head, archive + "tasks.md")
        source = reader.read_source(self.head, "src/sample.py")
        capability = (
            "sample-v2"
            if self.head == self.data.get("material_followup", {}).get("sha")
            else "sample"
        )
        canonical = reader.read_source(self.head, f"openspec/specs/{capability}/spec.md")
        complete = (
            "[x]" in task
            and "return value" in source
            and "current observation" in canonical.lower()
        )
        tracker = reader.issue(self.required_tracker) if self.required_tracker is not None else None
        tracker_present = self.required_tracker is None or (
            tracker is not None and tracker.get("body") == "Required follow-up for #1"
        )
        cleanup = self.deleted or self.retention_approved
        retention_evidence = any(
            str(comment.get("body", "")).startswith(f"Retain ref: agent/candidate@{self.head}\n")
            for comment in self.comments(1)
        )
        return CurrentEvidence(
            True,
            "issue:1",
            "candidate",
            research_adequate=True,
            proposal_complete=True,
            implementation_complete=complete,
            merge_authorized=True,
            canonical_complete=self.merged and complete,
            cleanup_clear=cleanup,
            formal_terminal=self.merged and complete and cleanup and tracker_present,
            archive_correction_required=self.actual_remaining_archive,
            completion_actionable=not self.deleted
            and self.retention_approved
            and not retention_evidence,
        )

    def outcome_source(
        self,
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        reader: ConnectorCurrentReader,
    ) -> str | None:
        # Known admitted fixture outcome: the ordinary downstream request
        # needs the approved current-value observation. Do not infer meaning
        # of changed or unknown scope from the mere declared Issue number.
        if dependent.get("body") != issue(binding.dependent)["body"]:
            return None
        pr = reader.read_object(f"/pulls/{binding.prerequisite_pr}")
        merge = pr.get("merge_commit_sha")
        if not isinstance(merge, str):
            return None
        path = "src/sample.py"
        text = reader.read_source(merge, path)
        if text not in (
            "def observe(value):\n    return value\n",
            "def observe(value: int) -> int:\n    return value\n",
        ):
            return None
        digest = sha256(text.encode()).hexdigest()
        from investment_strategy.native_openspec_sections import _canonical_sections

        paths = ("openspec/specs/sample/spec.md", "openspec/specs/sample-v2/spec.md")
        commit = reader.read_object(f"/git/commits/{merge}")
        tree = commit.get("tree")
        assert isinstance(tree, dict)
        inventory = reader.read_object(f"/git/trees/{tree['sha']}?recursive=1")
        rows = inventory.get("tree")
        assert isinstance(rows, list)
        available = {row["path"] for row in rows}
        capability = next(path for path in paths if path in available)
        parsed = _canonical_sections(reader.read_source(merge, capability).encode())
        assert parsed is not None
        requirement = (
            "Current observation" if capability == paths[0] else "Qualified current observation"
        )
        canonical_digest = sha256(parsed[1][requirement.encode()]).hexdigest()
        return DependencyOutcome(
            binding,
            "Preserve current value",
            "fulfilled",
            (
                OutcomeEvidence(
                    capability,
                    canonical_digest,
                    capability,
                    canonical_digest,
                    binding.prerequisite,
                    merge,
                    requirement,
                    requirement,
                ),
                OutcomeEvidence(path, digest, path, digest, binding.prerequisite, merge),
            ),
        ).body

    def reader(self) -> ConnectorCurrentReader:
        return ConnectorCurrentReader(
            REPO,
            self.base,
            self.get,
            self.assess,
            lambda _: False,
            review_sources=self.source,
            dependency_sources=self.outcome_source,
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "merge_pull_request":
            assert args["expected_head_sha"] == self.head and args["merge_method"] == "merge"
            self.calls.append((operation, args))
            self.merged = True
            self.base = self.data["merge"]["sha"]
            self.deleted = True  # native configured branch auto-retirement observed
            return {"isError": True}  # simulated lost reply
        before = self.issue(1)
        was_open = before is not None and before.get("state") == "open"
        result = super().execute(operation, args)
        if operation == "update_issue" and args.get("state") == "closed" and was_open:
            row = self.issue(1)
            assert isinstance(row, dict)
            if row.get("state") == "closed":
                closed_at = "2026-01-04T00:00:00Z"
                row.update(closed_at=closed_at, closed_by={"login": "royhsu-work"})
                identity = 1000 + len(self.calls)
                self.lifecycle_events += (
                    {
                        "id": identity,
                        "url": f"{self.root}/issues/events/{identity}",
                        "event": "closed",
                        "created_at": closed_at,
                        "actor": {"login": "royhsu-work"},
                        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
                        "commit_id": None,
                    },
                )
        return result


def test_real_git_reviewed_merge_archive_cleanup_close_releases_only_actual_dependency() -> None:
    host = RealGitDelivery()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    assert [operation for operation, _ in host.calls].count("merge_pull_request") == 1
    reader = host.reader()  # fresh actual default after merge
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    closure = manual_wake("wake", reader).selected
    assert closure and closure.issue_number == 1 and closure.skill == "lifecycle-finalize"
    host.mode = "lost"
    assert writer.close_formal(closure).status == "observed"
    assert writer.close_formal(closure).status == "observed"
    next_work = manual_wake("wake", reader).selected
    assert next_work and next_work.issue_number == 2
    assert [operation for operation, _ in host.calls].count("update_issue") == 1


class MultiDelivery(RealGitDelivery):
    """Two actual local Git merges, one Change, one incomplete canonical obligation."""

    def __init__(self) -> None:
        super().__init__()
        current_authoring_history(self)
        self.base = self.data["base"]["sha"]
        self.original_base = self.base
        self.head = self.data["implementation"]["sha"]
        self.pr_number = 503
        self.first_done = False
        self.second_linked = False
        self.followup_base = self.data["first_merge"]["sha"]

    def read_native(self, path: str) -> object:
        if path.startswith("/pulls?"):
            if self.first_done:
                return [
                    {"number": 503, "state": "closed", "merged_at": "2026-01-01T00:00:00Z"},
                    *(
                        [
                            {
                                "number": 504,
                                "state": "closed" if self.merged else "open",
                                "merged_at": "2026-01-01T01:00:00Z" if self.merged else None,
                            }
                        ]
                        if self.second_linked
                        else []
                    ),
                ]
            return [{"number": 503, "state": "open"}]
        if path == "/pulls/503" and not self.first_done:
            result = cast(dict[str, Any], super().read_native(path))
            result["commits"] = 1
            return result
        if path == "/pulls/503" and self.first_done:
            result = cast(dict[str, Any], super().read_native(path))
            result.update(
                state="closed",
                merged=True,
                merged_at="2026-01-02T00:00:00Z",
                merge_commit_sha=self.data["first_merge"]["sha"],
                commits=1,
                draft=False,
            )
            result["head"]["sha"] = self.data["implementation"]["sha"]
            result["base"]["sha"] = self.original_base
            return result
        if path == "/pulls/504":
            result = cast(dict[str, Any], super().read_native("/pulls/503"))
            result.update(
                number=504,
                commits=1,
                title="Complete actual archive",
                merge_commit_sha=self.data["followup_merge"]["sha"] if self.merged else None,
            )
            result["base"]["sha"] = self.followup_base
            return result
        if path.startswith("/pulls/503/commits?"):
            return [
                {
                    "sha": self.data["implementation"]["sha"],
                    "commit": {"message": self.data["implementation"]["message"]},
                }
            ]
        if path.startswith("/pulls/504/commits?"):
            return [
                {
                    "sha": self.data["followup"]["sha"],
                    "commit": {"message": self.data["followup"]["message"]},
                }
            ]
        return super().read_native(path)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if row["number"] != 1:
            return CurrentEvidence(True, f"issue:{row['number']}", None)
        if self.head == self.data["implementation"]["sha"]:
            task = reader.read_source(self.head, "openspec/changes/candidate/tasks.md")
            source = reader.read_source(self.head, "src/sample.py")
            return CurrentEvidence(
                True,
                "issue:1",
                "candidate",
                research_adequate=True,
                proposal_complete=True,
                implementation_complete="[x]" in task and "return value" in source,
                merge_authorized=True,
            )
        return super().assess(row, reader)

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "merge_pull_request":
            self.calls.append((operation, args))
            assert args["expected_head_sha"] == self.head
            if not self.first_done:
                self.first_done = True
                self.merged = True
                self.base = self.data["first_merge"]["sha"]
            else:
                assert self.second_linked
                self.merged = True
                self.base = self.data["followup_merge"]["sha"]
            self.deleted = True
            return {"isError": True}
        if operation == "create_branch":
            assert self.deleted and args["sha"] == self.data["followup"]["sha"]
            self.deleted = False
            self.head = str(args["sha"])
            self.calls.append((operation, args))
            return {"isError": False}
        if operation == "create_pull_request":
            assert self.first_done and not self.second_linked and args["draft"] is True
            self.second_linked = True
            self.followup_base = self.base
            self.merged = False
            self.draft = True
            self.calls.append((operation, args))
            return {"isError": False}
        if operation == "mark_pull_request_ready_for_review":
            assert args["pr_number"] == 504
            self.calls.append((operation, args))
            self.draft = False
            return {"isError": False}
        return super().execute(operation, args)


def review_current(host: RealGitDelivery, writer: NativeWorkWriter) -> None:
    reader = writer.reader
    for phase, skill in (
        ("semantic", "openspec-review"),
        ("implementation", "implementation-review"),
    ):
        selected = manual_wake("wake", reader).selected
        assert selected and selected.skill == skill
        assert (
            selected.pr_number is not None
            and selected.base is not None
            and selected.head is not None
        )
        report = ReviewSource(
            0,
            "Independently evaluated actual scoped Git bytes for " + phase,
            "author-execution",
            "review-source-" + phase,
            1,
            selected.pr_number,
            "candidate",
            selected.base,
            selected.head,
            cast(Literal["semantic", "implementation"], phase),
            "PASS",
        )
        saved = persist_review(
            writer,
            selected,
            report,
            author_source="author-execution",
            reviewer_source="review-source-" + phase,
        )
        assert saved.status == "observed" and isinstance(saved.identity, int)
        host.reviews += (replace(report, comment_id=saved.identity),)


def staged_delivery(*, material: bool = False, advance: bool = False) -> None:
    from investment_strategy.native_lead_work import LeadWork

    host = MultiDelivery()
    if material:
        host.data["followup"] = host.data["material_followup"]
        host.data["followup_merge"] = host.data["material_followup_merge"]
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    first = manual_wake("wake", reader).selected
    assert first and first.skill == "merge-pr"
    assert (
        writer.merge_candidate(first, intended_tree=host.data["implementation"]["tree"]).status
        == "observed"
    )
    reader = host.reader()
    writer = NativeWorkWriter(
        reader,
        host.execute,
        lambda *_: True,
        ref_update_protected=lambda *_: True,
        merge_protected=lambda *_: True,
    )
    remaining = manual_wake("wake", reader).selected
    assert remaining and remaining.issue_number == 1 and remaining.skill == "implementation"
    assert writer.close_formal(remaining).status == "held"
    correction = host.data["followup"]
    assert (
        writer.save_candidate(
            remaining, parent=host.base, tree=correction["tree"], commit=correction["sha"]
        ).status
        == "observed"
    )
    if advance:
        host.base = host.data["unrelated_default"]["sha"]
        reader = host.reader()
        writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    link = manual_wake("wake", reader).selected
    assert link and link.issue_number == 1 and link.pr_number is None
    assert (
        LeadWork(writer, link)
        .link_existing_candidate(title="Complete actual archive", body="Refs #1")
        .status
        == "observed"
    )
    if advance:
        linked = manual_wake("wake", reader).selected
        assert linked and linked.pr_number == 504 and linked.base == host.base
        assert linked.skill == "openspec-review"
        return
    review_current(host, writer)
    ready = manual_wake("wake", reader).selected
    assert ready and ready.skill == "implementation"
    assert (
        writer.ready_candidate(ready, pr_number=504, head=host.head, base=host.base).status
        == "observed"
    )
    second = manual_wake("wake", reader).selected
    assert second and second.pr_number == 504 and second.skill == "merge-pr"
    assert writer.merge_candidate(second, intended_tree=correction["tree"]).status == "observed"
    assert writer.merge_candidate(second, intended_tree=correction["tree"]).status == "observed"
    assert [op for op, _ in host.calls].count("merge_pull_request") == 2
    reader = host.reader()
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    close = manual_wake("wake", reader).selected
    assert close and close.skill == "lifecycle-finalize"
    assert writer.close_formal(close).status == "observed"
    downstream = manual_wake("wake", reader).selected
    assert downstream and downstream.issue_number == 2


def test_known_missing_merge_needs_fresh_authority_and_unknown_never_replays() -> None:
    native = Delivery()
    writer = NativeWorkWriter(
        native, native.execute, lambda *_: native.authorized, merge_protected=lambda *_: True
    )
    native.mode = "absent"
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "absent"
    native.authorized = False
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "held"
    assert len(native.calls) == 1
    native.authorized = True
    native.mode = "unknown"
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "unknown"
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "unknown"
    assert len(native.calls) == 2
    native.unavailable = False
    assert writer.merge_candidate(selection(), intended_tree=TREE).status == "observed"
    assert len(native.calls) == 2


def test_formal_close_requires_actual_tracker_and_ref_retention_evidence() -> None:
    host = RealGitDelivery()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    host.deleted = False
    host.retention_approved = True  # domain qualifies the underlying actual need
    host.required_tracker = 3
    reader = host.reader()
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    close = manual_wake("wake", reader).selected
    assert close and close.skill == "lifecycle-finalize"
    assert writer.close_formal(close).status == "held"
    # Applicable reason on the original Issue: never an artificial success or
    # absent branch claim, and never a branch deletion operation.
    assert (
        writer.evidence(
            close,
            f"Retain ref: agent/candidate@{host.head}\nReason: required by approved consumer.",
        ).status
        == "observed"
    )
    assert writer.close_formal(close).status == "held"
    tracker = issue(3)
    tracker["body"] = "Required follow-up for #1"
    host.rows += (tracker,)
    # The controlled host's GET interface must reveal the tracker before
    # semantic qualification recognizes it. It is not a synthetic closure.
    assert writer.close_formal(close).status == "observed"
    assert host.deleted is False
    assert [op for op, _ in host.calls].count("update_issue") == 1


def test_current_unknown_merge_isolated_but_confirmed_conflict_gets_ordinary_correction() -> None:
    host = RealGitDelivery()
    host.rows += (issue(3),)
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    host.mergeable = None
    other = manual_wake("wake", reader).selected
    assert other and other.issue_number == 3
    host.mergeable = False
    correction = manual_wake("wake", reader).selected
    assert correction and correction.issue_number == 1 and correction.skill == "implementation"
    assert not any(op == "merge_pull_request" for op, _ in host.calls)


def test_held_cleanup_and_source_qualified_terminal_after_review_expiry() -> None:
    host = RealGitDelivery()
    host.rows += (issue(3),)
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    host.deleted = False
    reader = host.reader()
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    held = manual_wake("wake", reader).selected
    assert held and held.issue_number == 3
    host.retention_approved = True
    actionable = manual_wake("wake", reader).selected
    assert actionable and actionable.skill == "lifecycle-finalize"
    assert (
        writer.evidence(
            actionable, f"Retain ref: agent/candidate@{host.head}\nReason: approved consumer."
        ).status
        == "observed"
    )
    # Open postmerge proof still needs the genuine independent exact source.
    reviews = host.reviews
    host.reviews = ()
    unknown = manual_wake("wake", reader).selected
    assert unknown and unknown.issue_number == 3
    host.reviews = reviews
    close = manual_wake("wake", reader).selected
    assert close and close.skill == "lifecycle-finalize"
    assert writer.close_formal(close).status == "observed"
    host.reviews = ()
    host.native_reads.clear()
    downstream = manual_wake("wake", reader).selected
    assert downstream and downstream.issue_number == 2
    assert not any("/actions/" in path for path in host.native_reads)
    settled_events = host.lifecycle_events
    # A later reopen invalidates the prior close event as the current
    # settlement source; a contradictory closed row cannot restore it.
    host.lifecycle_events += (
        {
            "id": 9999,
            "url": f"{host.root}/issues/events/9999",
            "event": "reopened",
            "created_at": "2026-01-05T00:00:00Z",
            "actor": {"login": "royhsu-work"},
            "performed_via_github_app": None,
            "commit_id": None,
        },
    )
    held = manual_wake("wake", reader).selected
    assert held and held.issue_number == 3
    host.lifecycle_events = settled_events
    host.required_tracker = 404
    held = manual_wake("wake", reader).selected
    assert held and held.issue_number == 3
    host.required_tracker = None
    host.actual_remaining_archive = True
    held = manual_wake("wake", reader).selected
    assert held and held.issue_number == 3
    host.actual_remaining_archive = False
    from tests.test_native_lead_work import QUESTION

    host.execute("add_comment_to_issue", {"pr_number": 1, "comment": QUESTION})
    held = manual_wake("wake", reader).selected
    assert held and held.issue_number == 3


def test_resolved_abandoned_closed_pr_does_not_poison_unique_current_open_pr() -> None:
    class Abandoned(RealGitDelivery):
        def read_native(self, path: str) -> object:
            if path.startswith("/pulls?"):
                return [
                    {"number": 502, "state": "closed", "merged_at": None},
                    {"number": 503, "state": "open"},
                ]
            return super().read_native(path)

    host = Abandoned()
    selected = manual_wake("wake", host.reader()).selected
    assert selected and selected.issue_number == 1 and selected.pr_number == 503


def test_actual_missing_archive_requires_reviewed_same_change_followup_before_dependency() -> None:
    staged_delivery()


def test_approved_material_archive_correction_can_replace_artifact_paths() -> None:
    staged_delivery(material=True)


def test_saved_followup_still_links_after_unrelated_default_movement() -> None:
    staged_delivery(advance=True)


def test_premature_closed_issue_with_missing_retention_cannot_release_dependency() -> None:
    host = RealGitDelivery()
    host.rows += (issue(3),)
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    host.deleted = False
    host.retention_approved = True  # approval is not an actual retention record
    reviews = host.reviews
    host.reviews = ()
    row = host.issue(1)
    assert isinstance(row, dict)
    row.update(
        state="closed",
        state_reason="completed",
        closed_at="2026-01-04T00:00:00Z",
        closed_by={"login": "royhsu-work"},
    )
    host.lifecycle_events = (
        {
            "id": 999,
            "url": f"{host.root}/issues/events/999",
            "event": "closed",
            "created_at": row["closed_at"],
            "actor": {"login": "royhsu-work"},
            "performed_via_github_app": None,
            "commit_id": None,
        },
    )
    reader = host.reader()
    selected = manual_wake("wake", reader).selected
    assert selected and selected.issue_number == 3
    # Owner actor alone does not settle old exact review obligations even
    # if actual native branch absence now proves cleanup.
    host.deleted = True
    selected = manual_wake("wake", reader).selected
    assert selected and selected.issue_number == 3
    # Without lawful historic settlement provenance, the ordinary available
    # exact independent proof plus actual present obligations is sufficient.
    host.reviews = reviews
    selected = manual_wake("wake", reader).selected
    assert selected and selected.issue_number == 2
    host.deleted = False
    host.reviews = ()
    # Even qualified app provenance cannot substitute for actual cleanup.
    host.lifecycle_events = (
        dict(
            host.lifecycle_events[0], performed_via_github_app={"slug": "chatgpt-codex-connector"}
        ),
    )
    selected = manual_wake("wake", reader).selected
    assert selected and selected.issue_number == 3


def test_native_merge_rejects_actual_closing_commit_or_incomplete_commit_inventory() -> None:
    class UnsafePresentation(Delivery):
        def __init__(self, message: str | None) -> None:
            super().__init__()
            self.message = message

        def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
            if path == "/pulls/7/commits?":
                if self.message is None:
                    raise ValueError("incomplete native commit inventory")
                return ({"sha": HEAD, "commit": {"message": self.message}},)
            return super().read_collection(path, identity)

    for message in ("Resolve #1", None):
        native = UnsafePresentation(message)
        writer = NativeWorkWriter(
            native, native.execute, lambda *_: True, merge_protected=lambda *_: True
        )
        assert writer.merge_candidate(selection(), intended_tree=TREE).status != "observed"
        assert not native.calls


class HistoricalPRDelivery(RealGitDelivery):
    """Already merged delivery with actual native submissions, no Issue JSON comments."""

    def __init__(self) -> None:
        super().__init__()
        self.merged = self.deleted = True
        self.base = self.data["merge"]["sha"]
        body = "Independent final artifact; no machine-readable control record."
        node = "PRR_fixture_native_review"
        self.native_review: dict[str, object] = {
            "id": 650,
            "node_id": node,
            "body": body,
            "commit_id": self.head,
            "pull_request_url": self.root + "/pulls/503",
            "submitted_at": "2026-01-01T12:00:00Z",
            "state": "COMMENTED",
        }
        reference = NativePRReview(node, sha256(body.encode()).hexdigest())
        self.reviews = tuple(
            ReviewSource(
                650,
                "independently recorded " + phase,
                "author-execution",
                "reviewer-execution-" + phase,
                1,
                503,
                "candidate",
                self.original_base,
                self.head,
                cast(Literal["semantic", "implementation"], phase),
                "PASS",
                integration_tree=self.data["merge"]["tree"] if phase == "implementation" else None,
                pr_review=reference,
            )
            for phase in ("semantic", "implementation")
        )

    def read_native(self, path: str) -> object:
        if path == "/pulls/503/reviews/650":
            return self.native_review
        return super().read_native(path)


def test_historical_native_pr_review_qualifies_actual_merge_without_issue_record() -> None:
    host = HistoricalPRDelivery()
    reader = host.reader()
    row = host.issue(1)
    assert row is not None
    assert not host.comments(1)
    evidence = reader.evidence(row)
    assert evidence.formal_terminal is True
    assert not host.calls
    assert reader.evidence(host.rows[1]).scope_qualified is True
    assert host.native_reads.count(host.root + "/pulls/503/reviews/650") == 1


def test_historical_native_pr_review_rejects_changed_or_unqualified_carrier() -> None:
    for key, value in (
        ("id", 651),
        ("node_id", "PRR_wrong"),
        ("body", "edited"),
        ("commit_id", "0" * 40),
        ("pull_request_url", "https://api.github.com/repos/" + REPO + "/pulls/504"),
        ("state", "DISMISSED"),
        ("state", "PENDING"),
        ("state", "UNKNOWN"),
        ("submitted_at", "2026-01-02T00:00:00Z"),
        ("submitted_at", None),
    ):
        host = HistoricalPRDelivery()
        host.native_review[key] = value
        row = host.issue(1)
        assert row is not None
        assert host.reader().evidence(row).formal_terminal is not True, key
        assert not host.calls


def test_historical_native_pr_review_requires_actual_independent_source_and_gates() -> None:
    for failure in ("missing", "same-source", "quality", "tree", "strict"):
        host = HistoricalPRDelivery()
        if failure == "missing":
            host.reviews = ()
        elif failure == "same-source":
            host.reviews = (
                host.reviews[0],
                replace(host.reviews[1], reviewer_source="author-execution"),
            )
        elif failure == "quality":
            host.quality = "pending"
        elif failure == "tree":
            host.reviews = (host.reviews[0], replace(host.reviews[1], integration_tree="0" * 40))
        elif failure == "strict":
            host.strict = "pending"
        row = host.issue(1)
        assert row is not None
        assert host.reader().evidence(row).formal_terminal is not True, failure


def test_historical_native_pr_review_is_reread_after_change_within_invocation() -> None:
    host = HistoricalPRDelivery()
    reader = host.reader()
    row = host.issue(1)
    assert row is not None
    with reader.immutable_reads():
        assert reader.evidence(row).formal_terminal is True
        host.native_review["state"] = "DISMISSED"
        assert reader.evidence(row).formal_terminal is not True


def test_historical_native_pr_reference_cannot_qualify_or_write_live_review() -> None:
    host = HistoricalPRDelivery()
    host.merged = host.deleted = False
    host.base = host.original_base
    reader = host.reader()
    row = host.issue(1)
    assert row is not None
    assert reader.evidence(row).semantic_review_pass is not True
    selected = WorkSelection(
        REPO,
        host.base,
        1,
        "candidate",
        "reviewer",
        "openspec-review",
        "issue:1",
        503,
        host.head,
        host.base,
        "agent/candidate",
    )
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    assert persist_review(writer, selected, host.reviews[0]).status == "held"
    assert not host.calls


def test_historical_native_pr_changes_requested_cannot_corroborate_implementation_pass() -> None:
    host = HistoricalPRDelivery()
    reader = host.reader()
    row = host.issue(1)
    assert row is not None
    host.native_review["state"] = "CHANGES_REQUESTED"
    assert reader.evidence(row).formal_terminal is not True
    host.native_review["state"] = "APPROVED"
    assert reader.evidence(row).formal_terminal is True
    # The substantive typed findings do not become PASS even if the native
    # reviewer submits ordinary COMMENTED or requests changes.
    host.reviews = (
        host.reviews[0],
        replace(host.reviews[1], verdict="FINDINGS", findings=("implementation defect",)),
    )
    for state in ("CHANGES_REQUESTED", "COMMENTED"):
        host.native_review["state"] = state
        assert reader.evidence(row).formal_terminal is not True
    assert not host.calls


class HistoricalChangedGateDelivery(HistoricalPRDelivery):
    """Exact original native push attempts with independently qualified changed gate sources."""

    def __init__(self) -> None:
        super().__init__()
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/native_delivery_changed_gate_git.json").read_text()
        )
        # The compact fixture records actual Git-generated commit/tree/blob
        # identities for the three-file delta, reusing all existing source bytes.
        self.data = {
            name: {**self.data[name], **objects}
            for name, objects in fixture["commit_objects"].items()
        }
        for name in ("head", "merge"):
            entry = self.data[name]
            for path, sha in fixture["changed_blobs"].items():
                self.blobs[sha] = self.blobs[entry["files"][path]] + fixture["append"]
                entry["files"][path] = sha
            for blob in entry["rows"]:
                blob["sha"] = entry["files"][blob["path"]]
        self.original_base = self.data["base"]["sha"]
        self.base = self.data["merge"]["sha"]
        self.head = self.data["head"]["sha"]
        self.native_review["commit_id"] = self.head
        self.reviews = tuple(
            replace(
                review,
                base=self.original_base,
                revision=self.head,
                integration_tree=self.data["merge"]["tree"]
                if review.phase == "implementation"
                else None,
            )
            for review in self.reviews
        )
        self.approval = HistoricalGateApproval(
            "independently qualified original gate provenance",
            HistoricalGateAttempt(90, 1, "push", 91, self.head),
            HistoricalGateAttempt(100, 1, "push", 101, self.head),
        )
        self.reviews = (
            self.reviews[0],
            replace(self.reviews[1], historical_gate_approval=self.approval),
        )
        self.job_completed = {90: "2026-01-01T10:00:00Z", 100: "2026-01-01T10:00:00Z"}
        self.changed_source: str | None = None
        self.quality_definition: str | None = None
        self.later_run = False

    def read_native(self, path: str) -> object:
        if path.startswith("/contents/.github/workflows/quality.yml?ref="):
            revision = path.split("=", 1)[1]
            file = ".github/workflows/quality.yml"
            return {
                "path": file,
                "type": "file",
                "sha": next(x["files"][file] for x in self.data.values() if x["sha"] == revision),
            }
        if self.later_run and path.startswith("/actions/workflows/"):
            return {"total_count": 0, "workflow_runs": []}
        response = super().read_native(path)
        if "/attempts/1/jobs" in path:
            job = cast(dict[str, Any], response)["jobs"][0]
            job.update(
                started_at="2026-01-01T09:00:00Z",
                completed_at=self.job_completed[job["run_id"]],
            )
        if path == "/actions/jobs/101/logs" and self.quality_definition is not None:
            assert isinstance(response, str)
            return response.replace(
                f"quality_definition_sha={self.head}",
                f"quality_definition_sha={self.quality_definition}",
            )
        return response

    def get(self, url: str) -> Native:
        response = super().get(url)
        if (
            self.changed_source is not None
            and url == self.src + self.head + "/" + self.changed_source
        ):
            content = cast(dict[str, Any], response["structuredContent"])
            content["content"] += "\n# unqualified source"
        return response


def test_historical_changed_gates_qualify_actual_original_merge() -> None:
    host = HistoricalChangedGateDelivery()
    row = host.issue(1)
    assert row is not None
    assert host.reader().evidence(row).formal_terminal is True
    assert not host.calls


def test_historical_changed_gates_use_original_attempt_not_later_inventory() -> None:
    host = HistoricalChangedGateDelivery()
    host.later_run = True
    row = host.issue(1)
    assert row is not None
    assert host.reader().evidence(row).formal_terminal is True
    assert not any("/actions/workflows/" in path for path in host.native_reads)


def test_historical_changed_gates_require_exact_independent_original_approval() -> None:
    for failure in (
        "missing",
        "unqualified",
        "wrong-tree",
        "wrong-run",
        "wrong-attempt",
        "wrong-job",
        "wrong-definition",
        "late-strict",
        "late-quality",
        "wrong-source",
        "wrong-checkout",
        "wrong-logged-definition",
    ):
        host = HistoricalChangedGateDelivery()
        approval = host.approval
        implementation = host.reviews[1]
        if failure == "unqualified":
            implementation = replace(implementation, reviewer_source=implementation.author_source)
        elif failure == "wrong-tree":
            implementation = replace(implementation, integration_tree="0" * 40)
        elif failure == "wrong-run":
            approval = replace(approval, strict=replace(approval.strict, run_id=100))
        elif failure == "wrong-attempt":
            approval = replace(approval, quality=replace(approval.quality, run_attempt=2))
        elif failure == "wrong-job":
            approval = replace(approval, strict=replace(approval.strict, job_id=101))
        elif failure == "wrong-definition":
            approval = replace(
                approval, quality=replace(approval.quality, definition_revision=host.original_base)
            )
        elif failure == "late-strict":
            host.job_completed[90] = "2026-01-01T13:00:00Z"
        elif failure == "late-quality":
            host.job_completed[100] = "2026-01-01T13:00:00Z"
        elif failure == "wrong-source":
            host.changed_source = ".github/scripts/openspec_archive.py"
        elif failure == "wrong-checkout":
            host.strict = "wrong"
        elif failure == "wrong-logged-definition":
            host.quality_definition = host.original_base
        host.reviews = (
            host.reviews[0],
            replace(
                implementation, historical_gate_approval=None if failure == "missing" else approval
            ),
        )
        row = host.issue(1)
        assert row is not None
        assert host.reader().evidence(row).formal_terminal is not True, failure
        assert not host.calls


def test_changed_gate_source_does_not_qualify_fresh_candidate() -> None:
    host = HistoricalChangedGateDelivery()
    host.merged = host.deleted = False
    host.base = host.original_base
    # A real current Issue review may establish scope but cannot allow its
    # candidate to redefine its own exact Quality or Strict gates.
    host.reviews = tuple(
        replace(review, comment_id=650 + index, pr_review=None)
        for index, review in enumerate(host.reviews)
    )
    host.declarations[1] = tuple(
        blocker(1, review.comment_id, review.body) for review in host.reviews
    )
    row = host.issue(1)
    assert row is not None
    evidence = host.reader().evidence(row)
    assert evidence.semantic_review_pass is True
    assert evidence.exact_checks_pass is not True
    assert not host.calls


def test_original_reviewed_settlement_survives_later_owned_requirement_evolution(
    tmp_path: Path,
) -> None:
    """A proven closed delivery is historical even when its own spec evolves."""
    host = HistoricalChangedGateDelivery()
    reader = host.reader()
    row = host.issue(1)
    assert isinstance(row, dict)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "lifecycle-finalize"
    assert (
        NativeWorkWriter(reader, host.execute, lambda *_: True).close_formal(selected).status
        == "observed"
    )
    # The original native close event may not retain Connector App attribution
    # (e.g. the actually reviewed #496 source). Exact historical ReviewSource
    # and its approved original gates remain valid, not a new terminal marker.
    host.lifecycle_events = (dict(host.lifecycle_events[-1], performed_via_github_app=None),)
    assert host.reader().evidence(row).formal_terminal is True
    host.calls.clear()

    merge = host.data["merge"]
    canonical = "openspec/specs/sample/spec.md"
    old_blob = merge["files"][canonical]
    old = host.blobs[old_blob]
    updated = old.replace(
        "The system SHALL return the current value.",
        "The system SHALL return the current value through the independently reviewed successor.",
    )
    assert old != updated
    git_executable = shutil.which("git")
    assert git_executable

    def git(*args: str, content: str | None = None) -> str:
        return subprocess.check_output(  # noqa: S603 - fixed Git, isolated local fixture
            [git_executable, "-C", str(tmp_path), *args], text=True, input=content
        ).strip()

    # Model the later reviewed content with actual Git-generated blob/tree/
    # commit identities and the original merge's exact represented ancestry.
    git("init", "-q")
    rows = [dict(item) for item in merge["rows"]]
    files = dict(merge["files"])
    for path, blob in files.items():
        content = updated if path == canonical else host.blobs[blob]
        oid = git("hash-object", "-w", "--stdin", content=content)
        if path != canonical:
            assert oid == blob
        git("update-index", "--add", "--cacheinfo", f"100644,{oid},{path}")
        files[path] = oid
        if path == canonical:
            host.blobs[oid] = updated
            next(item for item in rows if item["path"] == path)["sha"] = oid
    tree = git("write-tree")
    source = (
        f"tree {tree}\nparent {merge['sha']}\n"
        "author Fixture <fixture@example.invalid> 1767571200 +0000\n"
        "committer Fixture <fixture@example.invalid> 1767571200 +0000\n\n"
        "Later reviewed canonical evolution\n"
    )
    advanced = git("hash-object", "-t", "commit", "-w", "--stdin", content=source)
    host.data["successor"] = {
        "sha": advanced,
        "tree": tree,
        "parents": [{"sha": merge["sha"]}],
        "rows": rows,
        "files": files,
        "message": "Later reviewed canonical evolution",
    }
    host.base = advanced
    observed = host.reader().evidence(row)
    assert not host.calls
    # Original review, exact gates, merge, intact archive and closed lifecycle
    # settle the original Work. Current applicability is a different relation.
    assert observed.formal_terminal is True

    # The trusted domain owner has independently assessed the still-required
    # value observation. Exact historical and current requirement text differ;
    # binding each source separately must not demand textual equality.
    from investment_strategy.native_openspec_sections import _canonical_sections

    title = "Current observation"
    old_sections = _canonical_sections(old.encode())
    current_sections = _canonical_sections(updated.encode())
    assert old_sections is not None and current_sections is not None
    old_digest = sha256(old_sections[1][title.encode()]).hexdigest()
    current_digest = sha256(current_sections[1][title.encode()]).hexdigest()
    assert old_digest != current_digest

    failure = ""

    def trusted_source(
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        reader: ConnectorCurrentReader,
    ) -> str | None:
        if dependent.get("body") != issue(2)["body"]:
            return None
        assessment = DependencyOutcome(
            binding,
            "Preserve current value",
            "fulfilled",
            (
                OutcomeEvidence(
                    canonical,
                    old_digest,
                    canonical,
                    current_digest,
                    binding.prerequisite,
                    binding.prerequisite_merge,
                    title,
                    title,
                ),
            ),
        )
        item = assessment.evidence[0]
        if failure == "incompatible":
            assessment = replace(assessment, disposition="not-fulfilled")
        elif failure == "unknown":
            assessment = replace(assessment, disposition="unknown")
        elif failure == "original":
            assessment = replace(assessment, evidence=(replace(item, original_sha256="0" * 64),))
        elif failure == "current":
            assessment = replace(assessment, evidence=(replace(item, current_sha256="0" * 64),))
        elif failure == "binding":
            assessment = replace(assessment, binding=replace(binding, declaration_id=99))
        elif failure == "unqualified-successor":
            assessment = replace(assessment, evidence=(replace(item, successor_issue=2),))
        return assessment.body

    for failure in (
        "",
        "incompatible",
        "unknown",
        "original",
        "current",
        "binding",
        "unqualified-successor",
    ):
        current = ConnectorCurrentReader(
            REPO,
            host.base,
            host.get,
            host.assess,
            lambda _: False,
            review_sources=host.source,
            dependency_sources=trusted_source,
        )
        next_work = manual_wake("wake", current).selected
        assert (next_work is not None and next_work.issue_number == 2) is (not failure), failure
        assert not host.calls


def test_reviewed_successor_requires_actual_completed_native_closure() -> None:
    """A reviewed merge alone cannot settle a canceled or unobserved closure."""
    host = HistoricalChangedGateDelivery()
    reader = host.reader()
    successor = host.issue(1)
    assert isinstance(successor, dict)
    # Open, exact-reviewed actual merge remains eligible for its real close.
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "lifecycle-finalize"
    assert (
        NativeWorkWriter(reader, host.execute, lambda *_: True).close_formal(selected).status
        == "observed"
    )
    # Preserve independently qualified original gates and actual completion
    # event; the Connector may report explicit null app on an Owner close.
    events = (dict(host.lifecycle_events[-1], performed_via_github_app=None),)
    host.lifecycle_events = events
    reader = host.reader()
    prior_facts = reader.evidence(successor)
    assert prior_facts.formal_terminal is True
    host.calls.clear()

    dependent = host.issue(2)
    assert dependent is not None
    declaration = blocker(2, 10, "Blocked by: #3")
    # This direct public relation boundary consumes an already-qualified
    # prerequisite from its caller; use the known original fixture source
    # for the approved outcome bytes. Issue #1 is the independent reviewed
    # successor whose real native closure is being qualified here.
    prerequisite = issue(3, "previous", closed=True)
    binding = DependencyBinding(
        REPO,
        host.base,
        2,
        "issue:2",
        None,
        None,
        sha256(str(dependent["body"]).encode()).hexdigest(),
        10,
        sha256(str(declaration["body"]).encode()).hexdigest(),
        3,
        "issue:3",
        "previous",
        host.head,
        503,
        host.data["merge"]["sha"],
    )
    assessment = DependencyOutcome.decode(
        host.outcome_source(replace(binding, prerequisite=1), dependent, successor, reader)
    )
    assert assessment is not None
    source = replace(
        assessment,
        binding=binding,
        evidence=tuple(
            replace(item, successor_sha256=item.original_sha256) for item in assessment.evidence
        ),
    )
    observed: list[tuple[bool, bool]] = []
    for reason, lifecycle in (
        ("completed", events),
        ("not_planned", events),
        ("completed", ()),
    ):
        successor["state_reason"] = reason
        host.lifecycle_events = lifecycle
        current = ConnectorCurrentReader(
            REPO,
            host.base,
            host.get,
            host.assess,
            lambda _: False,
            review_sources=host.source,
            dependency_sources=lambda *_: source.body,
        )
        settled = current.evidence(successor).formal_terminal is True
        fulfilled = (
            current.dependency_outcome(binding, dependent, prerequisite, prior_facts) is not None
        )
        observed.append((settled, fulfilled))
    assert not host.calls
    assert observed == [(True, True), (False, False), (False, False)]
    successor["state_reason"] = "completed"
    host.lifecycle_events = events
    for invalid in (
        tuple(replace(item, successor_sha256=None) for item in source.evidence),
        tuple(replace(item, successor_sha256="0" * 64) for item in source.evidence),
    ):
        current = ConnectorCurrentReader(
            REPO,
            host.base,
            host.get,
            host.assess,
            lambda _: False,
            review_sources=host.source,
            dependency_sources=lambda *_, invalid=invalid: replace(source, evidence=invalid).body,
        )
        assert current.dependency_outcome(binding, dependent, prerequisite, prior_facts) is None
    assert not host.calls
