"""Bounded native candidate save: exact immutable bytes reused, mutable facts fresh."""

import base64
from collections import Counter, defaultdict
from hashlib import sha1
from typing import cast

import pytest

from investment_strategy.scheduled_agent_effects import NativeFileEdit, NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader, manual_wake
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    DependencyBinding,
    Native,
    WorkSelection,
)
from tests.test_native_current_work import REPO, blocker, issue
from tests.test_native_delivery_current import RealGitDelivery, review_current


def blob(content: str) -> str:
    raw = content.encode()
    return sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()


def tree_hash(rows: list[dict[str, str]]) -> str:
    """Git tree object hash, recursively grouping actual leaf names and modes."""
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    leaves: list[tuple[str, str, str]] = []
    for row in rows:
        if row["type"] == "tree":
            continue
        first, separator, rest = row["path"].partition("/")
        if separator:
            groups[first].append(dict(row, path=rest))
        else:
            leaves.append((first, row["mode"], row["sha"]))
    leaves.extend((name, "40000", tree_hash(group)) for name, group in groups.items())
    raw = b"".join(
        mode.encode() + b" " + name.encode() + b"\0" + bytes.fromhex(sha)
        for name, mode, sha in sorted(
            leaves, key=lambda leaf: leaf[0] + ("/" if leaf[1] == "40000" else "")
        )
    )
    return sha1(f"tree {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()


class MaterialDelivery(RealGitDelivery):
    """Actual native history proof plus deterministic Git-compatible candidate objects."""

    def __init__(self) -> None:
        super().__init__()
        self.materializing = False
        self.branch: str | None = None
        self.followup_pr: Native | None = None
        self.material_tree = "1" * 40
        self.material_commit = "2" * 40
        self.created_blobs: dict[str, str] = {}
        self.material_rows: list[dict[str, str]] | None = None
        self.commit_created = False
        self.bindings: list[DependencyBinding] = []
        self.interrupt: str | None = None
        self.assessments: Counter[int] = Counter()
        self.callback_ops: list[str] = []

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        if self.materializing:
            self.assessments[int(str(row["number"]))] += 1
            if row["number"] == 2:
                return CurrentEvidence(True, "issue:2", "followup", research_adequate=True)
        return super().assess(row, reader)

    def outcome_source(
        self,
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        reader: ConnectorCurrentReader,
    ) -> str | None:
        if self.materializing:
            self.bindings.append(binding)
            if (
                dependent["body"] != issue(2, "followup")["body"]
                or self.interrupt == "unknown"
                and self.created_blobs
                or self.interrupt == "new_binding"
                and binding.declaration_id == 11
            ):
                return None
            # The fixture's original approved downstream outcome is unchanged;
            # only its now-activated immutable Change differs.
            dependent = dict(dependent, body=issue(2)["body"])
        return super().outcome_source(binding, dependent, prerequisite, reader)

    def read_native(self, path: str) -> object:
        if self.materializing:
            if path.startswith("/pulls?") and "agent/followup" in path:
                return [] if self.followup_pr is None else [self.followup_pr]
            if path == "/pulls/504" and self.followup_pr is not None:
                return self.followup_pr
            if path == "/git/ref/heads/agent/followup":
                if self.branch is None or self.interrupt == "ref_readback_loss":
                    raise ValueError(path)
                return {
                    "ref": "refs/heads/agent/followup",
                    "object": {"sha": self.branch, "type": "commit"},
                }
            if path.startswith("/branches?"):
                if self.branch is not None and self.interrupt == "ref_readback_loss":
                    raise ValueError(path)
                return (
                    []
                    if self.branch is None
                    else [{"name": "agent/followup", "commit": {"sha": self.branch}}]
                )
            if path.startswith("/git/blobs/"):
                sha = path.rsplit("/", 1)[-1]
                if sha not in self.created_blobs:
                    raise ValueError(path)
                content = self.created_blobs[sha]
                if self.interrupt == "corrupt_blob":
                    content += "wrong bytes"
                return {
                    "sha": sha,
                    "encoding": "base64",
                    "content": base64.b64encode(content.encode()).decode(),
                }
            if path == f"/git/trees/{self.material_tree}?recursive=1":
                if self.material_rows is None:
                    raise ValueError(path)
                return {"sha": self.material_tree, "truncated": False, "tree": self.material_rows}
            if path == f"/git/commits/{self.material_commit}":
                if not self.commit_created:
                    raise ValueError(path)
                return {
                    "sha": self.material_commit,
                    "tree": {"sha": self.material_tree},
                    "parents": [{"sha": self.data["merge"]["sha"]}],
                    "message": "Follow-up",
                }
        return super().read_native(path)

    def interrupt_after_object(self) -> None:
        if self.interrupt == "declaration":
            self.declarations[2] += (blocker(2, 11, "Blocked by: external"),)
        elif self.interrupt == "new_binding":
            self.declarations[2] += (blocker(2, 11, "Blocked by: #1"),)
        elif self.interrupt == "reopened":
            prior = self.issue(1)
            assert isinstance(prior, dict)
            prior["state"] = "open"
        elif self.interrupt == "ref":
            self.branch = "3" * 40
        elif self.interrupt == "main":
            self.base = self.original_base
        elif self.interrupt == "unrelated":
            self.rows += (issue(3),)

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if not self.materializing:
            return super().execute(operation, args)
        self.calls.append((operation, args))
        if operation == "create_blob":
            content = str(args["content"])
            sha = blob(content)
            self.created_blobs[sha] = content
            if len(self.created_blobs) == 1:
                self.interrupt_after_object()
        elif operation == "create_tree":
            assert args["base_tree_sha"] == self.data["merge"]["tree"]
            elements = args["tree_elements"]
            assert isinstance(elements, list)
            if self.interrupt == "unsupported" and any("content" in e for e in elements):
                return {"isError": True}
            entries: list[dict[str, str]] = []
            for element in elements:
                entry = cast(dict[str, str], dict(element))
                if "content" in entry:
                    assert "sha" not in entry
                    content = entry.pop("content")
                    digest = blob(content)
                    self.created_blobs[digest] = content
                    entry["sha"] = digest
                else:
                    assert "sha" in entry
                entries.append(entry)
            if all("content" in element for element in elements):
                self.interrupt_after_object()
            self.material_rows = self.data["merge"]["rows"] + entries
            assert tree_hash(self.material_rows) == self.material_tree
            sha = self.material_tree
            if self.interrupt == "tree_reply_loss":
                return {"isError": True}
        elif operation == "create_commit":
            assert args["parent_sha"] == self.data["merge"]["sha"]
            assert args["tree_sha"] == self.material_tree
            self.commit_created = True
            sha = self.material_commit
            if self.interrupt == "commit_reply_loss":
                return {"isError": True}
        elif operation == "create_branch":
            assert self.branch is None and args["sha"] == self.material_commit
            self.branch = self.material_commit
            return {"isError": self.interrupt in ("ref_reply_loss", "ref_readback_loss")}
        elif operation == "create_pull_request":
            assert self.followup_pr is None and self.branch == self.material_commit
            self.followup_pr = {
                "number": 504,
                "state": "open",
                "merged": False,
                "draft": True,
                "title": args["title"],
                "body": args["body"],
                "head": {"ref": args["head"], "sha": self.branch, "repo": {"full_name": REPO}},
                "base": {"ref": args["base"], "sha": self.base, "repo": {"full_name": REPO}},
            }
            return {"isError": True}
        else:
            raise AssertionError(operation)
        return {"isError": False, "structuredContent": {"sha": sha}}


def materialize(interrupt: str | None = None, n: int = 2) -> tuple[MaterialDelivery, str]:
    host = MaterialDelivery()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert (
        selected
        and writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    reader = host.reader()
    close = manual_wake("wake", reader).selected
    assert (
        close
        and NativeWorkWriter(reader, host.execute, lambda *_: True).close_formal(close).status
        == "observed"
    )
    dependent = host.issue(2)
    assert isinstance(dependent, dict)
    dependent.update(issue(2, "followup"))
    host.materializing = True
    reader = host.reader()
    selected = manual_wake("wake", reader).selected
    assert selected and selected.issue_number == 2
    host.native_reads.clear()
    host.assessments.clear()
    host.bindings.clear()
    host.calls.clear()
    host.interrupt = interrupt
    files = tuple(
        NativeFileEdit(f"openspec/changes/followup/{i}.md", None, f"新增 content {i}\n")
        for i in range(n)
    )
    if interrupt == "out_of_scope":
        files = (NativeFileEdit("src/unapproved.py", None, "unapproved\n"),)
    elif interrupt == "duplicate_path":
        files = (files[0], files[0])
    prior_rows = cast(list[dict[str, str]], host.data["merge"]["rows"])
    assert tree_hash(prior_rows) == host.data["merge"]["tree"]
    expected_rows = [row for row in prior_rows if row["type"] != "tree"]
    expected_entries: list[dict[str, str]] = []
    for file in files:
        assert file.content is not None
        expected_rows.append(
            {"path": file.path, "type": "blob", "mode": "100644", "sha": blob(file.content)}
        )
        expected_entries.append(
            {"path": file.path, "type": "blob", "mode": "100644", "content": file.content}
        )
    host.material_tree = tree_hash(expected_rows)
    commit_bytes = (
        f"tree {host.material_tree}\nparent {host.data['merge']['sha']}\n"
        "author Trial <trial@localhost> 1700000000 +0000\n"
        "committer Trial <trial@localhost> 1700000000 +0000\n\nFollow-up\n"
    ).encode()
    host.material_commit = sha1(
        f"commit {len(commit_bytes)}\0".encode() + commit_bytes,
        usedforsecurity=False,
    ).hexdigest()

    def authorize_exact(
        current: WorkSelection, row: Native, facts: CurrentEvidence, operation: str, data: Native
    ) -> bool:
        host.callback_ops.append(operation)
        assert current == selected and row["number"] == 2
        assert data["parent"] == host.data["merge"]["sha"]
        assert data["tree"] == host.material_tree
        assert set(cast(tuple[str, ...], data["changed_paths"])) == {f.path for f in files}
        assert data["test_only"] is False
        if operation == "create_tree":
            assert data["base_tree_sha"] == host.data["merge"]["tree"]
            elements = cast(list[dict[str, str]], data["tree_elements"])
            if all("sha" in element for element in elements):
                assert elements == [
                    dict(path=e["path"], type=e["type"], mode=e["mode"], sha=blob(e["content"]))
                    for e in expected_entries
                ]
            else:
                assert elements == expected_entries
        elif operation == "create_blob":
            assert data["content"] in [entry["content"] for entry in expected_entries]
        elif operation == "create_commit":
            assert data["parent_sha"] == host.data["merge"]["sha"]
            assert data["tree_sha"] == host.material_tree and data["message"] == "Follow-up"
        elif operation == "create_branch":
            assert data["sha"] == host.material_commit
        else:
            raise AssertionError(operation)
        return host.interrupt != "authority_preparation" and (
            host.interrupt != "authority" or not host.created_blobs
        )

    writer = NativeWorkWriter(
        reader,
        host.execute,
        authorize_exact,
        ref_update_protected=lambda _, _branch, before: before is None,
    )
    result = writer.materialize_candidate(
        selected,
        operation="feature",
        parent=host.base,
        tree=host.material_tree,
        files=files,
        message="Follow-up",
    )
    return host, result.status


def test_materialization_bounds_preparation_and_refreshes_publication() -> None:
    history_reads = []
    native_reads = []
    current_binding_counts = []
    current_source_counts = []
    for n in (1, 2, 8):
        host, status = materialize(n=n)
        assert status == "observed"
        assert host.branch == host.material_commit
        counts = Counter(host.native_reads)
        history = counts[host.src + host.head + "/src/sample.py"]
        operations = [op for op, _ in host.calls]
        print(
            "candidate",
            n,
            "native reads",
            len(host.native_reads),
            "historical source reads",
            history,
            "current bindings",
            len(host.bindings),
            "current source assessments",
            dict(host.assessments),
            "writes",
            operations,
        )
        assert host.callback_ops == operations == ["create_tree", "create_commit", "create_branch"]
        current_binding_counts.append(len(host.bindings))
        current_source_counts.append(host.assessments[2])
        assert host.assessments[1] == len(host.bindings)
        assert len(set(host.bindings)) == 1
        assert host.created_blobs == {
            blob(f"新增 content {i}\n"): f"新增 content {i}\n" for i in range(n)
        }
        assert host.material_rows is not None
        assert tree_hash(host.material_rows) == host.material_tree
        assert all(
            sum(count for path, count in counts.items() if path.endswith(f"/git/blobs/{sha}")) == 1
            for sha in host.created_blobs
        )
        history_reads.append(history)
        native_reads.append(len(host.native_reads))
    # Exact reviewed historical source is identical throughout each invocation.
    # One finite immutable preparation and one fresh publication dependency
    # acquisition; host payload checks remain at each actual primitive. The
    # publication boundary can separately acquire the current dependent source.
    assert history_reads == [1, 1, 1]
    assert current_binding_counts == [2, 2, 2]
    assert all(count <= 3 for count in current_source_counts)
    assert native_reads[2] - native_reads[0] <= 7
    host, status = materialize("unsupported")
    assert status == "unknown"
    assert host.branch is None and not host.commit_created
    assert [op for op, _ in host.calls] == ["create_tree"]


@pytest.mark.parametrize(
    "reason", ["declaration", "reopened", "unknown", "main", "authority", "corrupt_blob"]
)
def test_changed_or_unavailable_binding_after_partial_candidate_is_held(reason: str) -> None:
    host, status = materialize(reason)
    assert status != "observed"
    assert host.branch is None
    # Changed mutable facts do not retroactively invalidate finite prepared
    # objects. Known authority denial or corrupt bytes must still stop preparation.
    if reason in ("authority", "corrupt_blob"):
        assert not host.commit_created
    assert all(op not in ("create_branch", "update_ref") for op, _ in host.calls)


@pytest.mark.parametrize("reason", ["out_of_scope", "duplicate_path", "authority_preparation"])
def test_invalid_preparation_cannot_upload_content(reason: str) -> None:
    host, status = materialize(reason)
    assert status != "observed"
    assert not host.calls and not host.created_blobs
    assert host.branch is None and not host.commit_created


def test_unrelated_work_does_not_revoke_qualified_preparation() -> None:
    host, status = materialize("unrelated")
    assert status == "observed" and host.branch == host.material_commit
    assert host.issue(3) == issue(3)
    assert [op for op, _ in host.calls] == ["create_tree", "create_commit", "create_branch"]


def test_competing_ref_is_not_overwritten_after_partial_candidate() -> None:
    host, status = materialize("ref")
    assert status != "observed"
    assert host.branch == "3" * 40
    assert all(operation not in ("create_branch", "update_ref") for operation, _ in host.calls)


def test_changed_declaration_binding_cannot_reuse_old_current_relation() -> None:
    host, status = materialize("new_binding")
    assert status != "observed"
    assert host.branch is None
    assert all(op not in ("create_branch", "update_ref") for op, _ in host.calls)
    assert {binding.declaration_id for binding in host.bindings} == {10, 11}
    assert len({binding.identity for binding in host.bindings}) == 2


@pytest.mark.parametrize("reason", ["tree_reply_loss", "ref_reply_loss"])
def test_observed_exact_native_reply_loss_does_not_replay(reason: str) -> None:
    host, status = materialize(reason)
    assert status == "observed"
    assert host.branch == host.material_commit
    operations = [op for op, _ in host.calls]
    assert operations.count("create_tree") == operations.count("create_commit") == 1
    assert operations.count("create_branch") == 1


def test_lost_commit_reply_stays_unknown_and_does_not_publish_ref() -> None:
    host, status = materialize("commit_reply_loss")
    assert status == "unknown"
    assert host.commit_created and host.branch is None
    operations = [op for op, _ in host.calls]
    assert operations.count("create_tree") == operations.count("create_commit") == 1
    assert "create_branch" not in operations


def test_interrupted_checkpoint_converges_from_fresh_native_observations() -> None:
    expected_files = tuple(
        NativeFileEdit(f"openspec/changes/followup/{i}.md", None, f"新增 content {i}\n")
        for i in range(2)
    )

    def fresh(host: MaterialDelivery) -> tuple[WorkSelection, NativeWorkWriter]:
        reader = host.reader()
        selected = manual_wake("wake", reader).selected
        assert selected and selected.issue_number == 2

        def authorize(
            current: WorkSelection,
            row: Native,
            facts: CurrentEvidence,
            operation: str,
            data: Native,
        ) -> bool:
            assert current == selected and row["number"] == 2
            host.callback_ops.append(operation)
            if operation == "create_commit":
                assert data["tree_sha"] == host.material_tree
                assert data["parent_sha"] == host.base
            elif operation == "create_branch":
                assert data["sha"] == host.material_commit
            elif operation == "create_pull_request":
                assert data["head"] == host.material_commit and data["base"] == host.base
            return facts.scope_qualified is True

        return selected, NativeWorkWriter(
            reader,
            host.execute,
            authorize,
            ref_update_protected=lambda _, _branch, before: before is None,
        )

    outputs = []
    for interruption in (None, "commit_reply_loss", "ref_readback_loss"):
        host, status = materialize(interruption)
        if interruption is None:
            assert status == "observed"
        else:
            assert status == "unknown"
        if interruption == "commit_reply_loss":
            assert host.branch is None and host.commit_created
            host.interrupt = None
            selected, writer = fresh(host)
            assert selected.head is None
            saved = writer.materialize_candidate(
                selected,
                operation="feature",
                parent=host.base,
                tree=host.material_tree,
                files=expected_files,
                message="Follow-up",
            )
            assert saved.status == "observed" and saved.identity == host.material_commit
        elif interruption == "ref_readback_loss":
            assert host.branch == host.material_commit
            before = list(host.calls)
            assert manual_wake("wake", host.reader()).selected is None
            assert host.calls == before
            host.interrupt = None
        selected, writer = fresh(host)
        assert selected.head == host.branch == host.material_commit
        assert selected.pr_number is None
        linked = writer.candidate_pr(
            selected,
            head=host.material_commit,
            base=host.base,
            title="Follow-up",
            body="Refs #2",
        )
        assert linked.status == "observed" and linked.identity == 504
        before = list(host.calls)
        selected, writer = fresh(host)
        assert selected.head == host.material_commit and selected.pr_number == 504
        linked = writer.candidate_pr(
            selected,
            head=host.material_commit,
            base=host.base,
            title="Follow-up",
            body="Refs #2",
        )
        assert linked.status == "observed" and linked.identity == 504
        assert host.calls == before

        assert host.material_rows is not None
        assert tree_hash(host.material_rows) == host.material_tree
        assert host.created_blobs == {
            blob(f"新增 content {i}\n"): f"新增 content {i}\n" for i in range(2)
        }
        assert host.followup_pr is not None
        outputs.append((host.branch, host.material_tree, host.followup_pr))
        operations = Counter(op for op, _ in host.calls)
        assert operations == {
            "create_tree": 1,
            "create_commit": 2 if interruption == "commit_reply_loss" else 1,
            "create_branch": 1,
            "create_pull_request": 1,
        }
        print(
            "checkpoint",
            interruption,
            "native reads",
            len(host.native_reads),
            "current bindings",
            len(host.bindings),
            "effects",
            dict(operations),
        )
    assert outputs[0] == outputs[1] == outputs[2]
