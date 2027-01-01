"""Controlled, no-egress native durability caller: actual target readback, not tool replies."""

from collections.abc import Mapping
from dataclasses import replace

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, CurrentGovernance
from tests.test_native_current_work import REPO, Repository, issue


class NativeRepository(Repository):
    def __init__(self) -> None:
        super().__init__(
            [issue(1), issue(2)],
            {
                1: CurrentEvidence(True, "issue:1", None),
                2: CurrentEvidence(True, "issue:2", None),
            },
        )
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.mode = "normal"
        self.authorized = True

    def read_object(self, path: str) -> Mapping[str, object]:
        raise ValueError(path)

    def read_collection(self, path: str, identity: str) -> tuple[Mapping[str, object], ...]:
        if path == "/issues?state=open&":
            return tuple(row for row in self.rows if row.get("state") == "open")
        if path == "/issues?state=all&":
            return self.rows
        raise ValueError(path)

    def execute(self, operation: str, args: dict[str, object]) -> Mapping[str, object]:
        self.calls.append((operation, args))
        if self.mode == "absent":
            self.mode = "normal"
            return {"isError": True, "status": 503}
        if operation == "add_comment_to_issue":
            number = args["pr_number"]
            assert isinstance(number, int)
            self.declarations[number] = (
                *self.comments(number),
                {
                    "id": 100 + len(self.calls),
                    "body": args["comment"],
                    "user": {"login": "royhsu-work"},
                    "author_association": "OWNER",
                    "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
                    "issue_url": f"https://api.github.com/repos/{REPO}/issues/{number}",
                    "created_at": "2026-01-03T00:00:00Z",
                    "updated_at": "2026-01-03T00:00:00Z",
                },
            )
        elif operation == "update_issue":
            row = self.issue(int(str(args["issue_number"])))
            assert isinstance(row, dict)
            if "body" in args:
                row.update(body=args["body"])
                if "Change: active" in str(args["body"]):
                    self.facts[int(str(args["issue_number"]))] = replace(
                        self.facts[int(str(args["issue_number"]))], change="active"
                    )
            else:
                row.update(state=args["state"], state_reason=args["state_reason"])
        elif operation == "create_issue":
            number = max((int(str(row["number"])) for row in self.rows), default=0) + 1
            new = issue(number)
            new.update(
                body=args["body"],
                title=args["title"],
                performed_via_github_app={"slug": "chatgpt-codex-connector"},
            )
            source = next(
                line[8:] for line in str(args["body"]).splitlines() if line.startswith("Source: ")
            )
            if source.startswith("#"):
                source = "issue:" + source[1:]
            self.rows = (*self.rows, new)
            self.facts[number] = CurrentEvidence(
                True, source, None, repository_source_qualified=True
            )
        else:
            raise AssertionError(operation)
        return {"isError": self.mode == "lost"}


def test_lost_material_evidence_reply_reconciles_without_duplicate_global_selection() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    repo.mode = "lost"
    result = writer.evidence(selected, "Research evidence: exact source A")
    assert result.status == "observed"
    assert writer.evidence(selected, "Research evidence: exact source A").status == "observed"
    assert len(repo.calls) == 1
    assert repo.lists == 1


def test_absent_write_is_not_retried_without_fresh_authority() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    repo.mode = "absent"
    assert writer.evidence(selected, "Material result").status == "absent"
    repo.authorized = False
    assert writer.evidence(selected, "Material result").status == "held"
    assert len(repo.calls) == 1
    repo.authorized = True
    assert writer.evidence(selected, "Material result").status == "observed"
    assert len(repo.calls) == 2


def test_nonformal_close_readback_requires_disposition_and_not_dependency_completion() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    assert writer.close_nonformal(selected, "no-go:source-A").status == "held"
    assert writer.evidence(selected, "no-go:source-A").status == "observed"
    repo.mode = "lost"
    assert writer.close_nonformal(selected, "no-go:source-A").status == "observed"
    assert repo.issue(1)["state"] == "closed"  # type: ignore[index]
    assert writer.close_nonformal(selected, "no-go:source-A").status == "observed"
    assert len(repo.calls) == 2


PARENT = "a" * 40
HEAD = "c" * 40
TREE = "d" * 40
OLD_TREE = "e" * 40
BASE = "a" * 40


class CandidateRepository(NativeRepository):
    def __init__(self) -> None:
        super().__init__()
        self.rows = (issue(1, "candidate"), issue(2))
        self.facts[1] = CurrentEvidence(True, "issue:1", "candidate")
        self.branch: str | None = None
        self.pr: dict[str, object] | None = None
        self.paths = ["openspec/changes/candidate/proposal.md"]
        self.head_parent = PARENT
        self.governance_reads = 0

    def governance(self) -> CurrentGovernance:
        self.governance_reads += 1
        return super().governance()

    def read_object(self, path: str) -> Mapping[str, object]:
        if path == f"/git/commits/{HEAD}":
            return {"sha": HEAD, "tree": {"sha": TREE}, "parents": [{"sha": self.head_parent}]}
        if path == f"/git/commits/{PARENT}":
            return {"sha": PARENT, "tree": {"sha": OLD_TREE}}
        if path == f"/git/trees/{OLD_TREE}?recursive=1":
            return {"sha": OLD_TREE, "truncated": False, "tree": []}
        if path == f"/git/trees/{TREE}?recursive=1":
            return {
                "sha": TREE,
                "truncated": False,
                "tree": [
                    {"path": p, "type": "blob", "mode": "100644", "sha": "f" * 40}
                    for p in self.paths
                ],
            }
        if path == "/pulls/7" and self.pr is not None:
            return self.pr
        raise ValueError(path)

    def read_collection(self, path: str, identity: str) -> tuple[Mapping[str, object], ...]:
        if path == "/branches?":
            return (
                ()
                if self.branch is None
                else ({"name": "agent/candidate", "commit": {"sha": self.branch}},)
            )
        if path == "/pulls?state=all&head=royhsu-work:agent/candidate&":
            return () if self.pr is None else ({k: v for k, v in self.pr.items() if k != "merged"},)
        raise ValueError(path)

    def execute(self, operation: str, args: dict[str, object]) -> Mapping[str, object]:
        if operation not in (
            "create_branch",
            "update_ref",
            "create_pull_request",
            "mark_pull_request_ready_for_review",
            "update_pull_request",
        ):
            return super().execute(operation, args)
        self.calls.append((operation, args))
        if operation == "create_branch":
            assert self.branch is None
            self.branch = str(args["sha"])
        elif operation == "update_ref":
            assert args["force"] is False and args["expected_sha"] == self.branch
            self.branch = str(args["sha"])
            if self.pr is not None:
                self.pr["head"] = {
                    "ref": "agent/candidate",
                    "sha": self.branch,
                    "repo": {"full_name": REPO},
                }
        elif operation == "create_pull_request":
            assert self.pr is None
            self.pr = {
                "number": 7,
                "state": "open",
                "merged": False,
                "draft": True,
                "title": args["title"],
                "body": args["body"],
                "head": {"ref": args["head"], "sha": self.branch, "repo": {"full_name": REPO}},
                "base": {"ref": args["base"], "sha": BASE, "repo": {"full_name": REPO}},
            }
        elif operation == "update_pull_request":
            assert self.pr is not None
            self.pr.update(title=args["title"], body=args["body"])
        elif operation == "mark_pull_request_ready_for_review":
            assert self.pr is not None
            self.pr["draft"] = False
        return {"isError": True}  # physical success but lost reply


def test_candidate_native_ref_pr_ready_readback_equivalent_reuse() -> None:
    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(
        repo,
        repo.execute,
        lambda *_: repo.authorized,
        ref_update_protected=lambda _, branch, prior: branch == "agent/candidate" and prior is None,
    )
    assert (
        writer.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status == "observed"
    )
    assert repo.branch == HEAD
    assert (
        writer.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status == "observed"
    )
    reads = repo.governance_reads
    assert (
        writer.candidate_pr(
            selected, head=HEAD, base=BASE, title="Candidate", body="Refs #1"
        ).status
        == "observed"
    )
    assert repo.governance_reads - reads == 2  # outer pin + fresh source
    assert (
        writer.candidate_pr(
            selected, head=HEAD, base=BASE, title="Candidate", body="Refs #1"
        ).status
        == "observed"
    )
    assert repo.governance_reads - reads == 4
    reads = repo.governance_reads
    assert writer.ready_candidate(selected, pr_number=7, head=HEAD, base=BASE).status == "observed"
    assert writer.ready_candidate(selected, pr_number=7, head=HEAD, base=BASE).status == "observed"
    assert repo.governance_reads - reads == 4
    assert repo.pr is not None
    repo.pr["merged"] = None  # unavailable authoritative detail cannot authorize or duplicate
    assert (
        writer.candidate_pr(
            selected, head=HEAD, base=BASE, title="Candidate", body="Refs #1"
        ).status
        == "unknown"
    )
    assert [op for op, _ in repo.calls] == [
        "create_branch",
        "create_pull_request",
        "mark_pull_request_ready_for_review",
    ]
    assert repo.lists == 1


def test_wrong_git_parent_or_test_only_scope_cannot_move_native_ref() -> None:
    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    repo.head_parent = "1" * 40
    assert (
        writer.save_candidate(
            selected, parent=PARENT, tree=TREE, commit=HEAD, test_only=True
        ).status
        != "observed"
    )
    repo.head_parent = PARENT
    repo.paths = ["src/unapproved.py"]
    assert (
        writer.save_candidate(
            selected, parent=PARENT, tree=TREE, commit=HEAD, test_only=True
        ).status
        != "observed"
    )
    assert not repo.calls


def test_issue_body_and_dependency_current_source_readback() -> None:
    from tests.test_native_current_work import blocker

    repo = NativeRepository()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None
    before = str(repo.rows[0]["body"])
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    assert (
        writer.update_issue_body(
            chosen, before=before, after=before + "\nEvidence: validated source"
        ).status
        == "observed"
    )
    assert (
        writer.update_issue_body(
            chosen, before=before, after=before + "\nEvidence: validated source"
        ).status
        == "observed"
    )
    repo.declarations[1] = (blocker(1, 9, "Blocked by: external"),)
    assert writer.declare_dependency(chosen, "Blocked by: none").status == "held"
    assert (
        writer.declare_dependency(
            chosen, "Blocked by: none", external_clearance="observed-external-source:42"
        ).status
        == "observed"
    )
    assert len(repo.calls) == 2


def test_conflicting_candidate_ref_does_not_block_unrelated_selected_issue() -> None:
    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    repo.branch = "9" * 40
    assert (
        writer.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status == "unknown"
    )
    repo.facts[1] = CurrentEvidence(True, "issue:1", "candidate", affected_resource_clear=False)
    unaffected = manual_wake("wake", repo).selected
    assert unaffected is not None and unaffected.issue_number == 2
    assert writer.evidence(unaffected, "Independent source result").status == "observed"
    assert len(repo.calls) == 1


def test_candidate_materialization_creates_native_objects_then_exact_ref() -> None:
    from hashlib import sha1

    from investment_strategy.scheduled_agent_effects import NativeFileEdit

    # These are the exact actual deterministic Git objects created in the
    # isolated offline bare fixture (raw cat-file, ls-tree and strict fsck).
    parent = "b59201c8f940b9e730472475db5f5874d138e274"
    old_tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    tree = "aa1ad38adf23c9e6f4924b3aad6a45fb0f302c16"
    commit = "87e39da20b1bcd68859100ef71d26a120e298d3d"
    content = "New proposal\n"
    digest = sha1(f"blob {len(content.encode())}\0".encode() + content.encode()).hexdigest()  # noqa: S324

    assert digest == "d45cf677fa8244c1d5451eb5b66b95f256332db2"

    class MaterialRepository(CandidateRepository):
        def __init__(self) -> None:
            super().__init__()
            self.gov = replace(self.gov, revision=parent, source_revision=parent)
            self.object_reads: list[str] = []
            self.blob = False
            self.tree = False
            self.commit = False

        def read_object(self, path: str) -> Mapping[str, object]:
            self.object_reads.append(path)
            if path == f"/git/blobs/{digest}" and self.blob:
                import base64

                return {
                    "sha": digest,
                    "encoding": "base64",
                    "content": base64.b64encode(content.encode()).decode(),
                }
            if path == f"/git/commits/{parent}":
                return {"sha": parent, "tree": {"sha": old_tree}}
            if path == f"/git/trees/{old_tree}?recursive=1":
                return {"sha": old_tree, "truncated": False, "tree": []}
            if path == f"/git/trees/{tree}?recursive=1":
                if not self.tree:
                    raise ValueError(path)
                return {
                    "sha": tree,
                    "truncated": False,
                    "tree": [
                        {"path": self.paths[0], "type": "blob", "mode": "100644", "sha": digest}
                    ],
                }
            if path == f"/git/commits/{commit}":
                if not self.commit:
                    raise ValueError(path)
                return {
                    "sha": commit,
                    "tree": {"sha": tree},
                    "parents": [{"sha": parent}],
                    "message": "Candidate",
                }
            return super().read_object(path)

        def execute(self, operation: str, args: dict[str, object]) -> Mapping[str, object]:
            if operation == "create_blob":
                # Simulate old primitive as well so RED is an outcome assertion,
                # not an unsupported fixture operation.
                assert args["content"] == content
                self.blob = True
                sha = digest
            elif operation == "create_tree":
                assert args["base_tree_sha"] == old_tree
                elements = args["tree_elements"]
                if elements == [
                    {"path": self.paths[0], "mode": "100644", "type": "blob", "sha": digest}
                ]:
                    assert self.blob
                else:
                    assert elements == [
                        {
                            "path": self.paths[0],
                            "mode": "100644",
                            "type": "blob",
                            "content": content,
                        }
                    ]
                    self.blob = True
                self.tree = True
                sha = tree
            elif operation == "create_commit":
                assert self.tree and args["parent_sha"] == parent and args["tree_sha"] == tree
                self.commit = True
                sha = commit
            else:
                return super().execute(operation, args)
            self.calls.append((operation, args))
            return {"isError": False, "structuredContent": {"sha": sha}}

    repo = MaterialRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(
        repo,
        repo.execute,
        lambda *_: repo.authorized,
        ref_update_protected=lambda _, branch, prior: branch == "agent/candidate" and prior is None,
    )
    request = (NativeFileEdit(repo.paths[0], None, content),)
    assert (
        writer.materialize_candidate(
            selected, parent=parent, tree=tree, files=request, message="Candidate"
        ).status
        == "observed"
    )
    assert repo.branch == commit
    assert repo.object_reads.count(f"/git/trees/{old_tree}?recursive=1") == 1
    assert repo.object_reads.count(f"/git/trees/{tree}?recursive=1") == 2
    assert (
        writer.materialize_candidate(
            selected, parent=parent, tree=tree, files=request, message="Candidate"
        ).status
        == "observed"
    )
    # This lifecycle control permits either technical blob representation;
    # the public materialization cost test independently requires one Tree effect.
    assert [op for op, _ in repo.calls if op != "create_blob"] == [
        "create_tree",
        "create_commit",
        "create_branch",
    ]
    assert repo.object_reads.count(f"/git/blobs/{digest}") >= 1


def test_native_read_retries_only_qualified_transient_and_preserves_raw_error() -> None:
    import json

    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

    attempt = 0
    waits: list[float] = []
    raw = {
        "isError": True,
        "status": 403,
        "headers": {"Retry-After": "2", "X-GitHub-Request-Id": "request:42"},
        "body": {"message": "You have exceeded a secondary rate limit"},
    }

    def get(url: str) -> Mapping[str, object]:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            return raw
        return {
            "isError": False,
            "structuredContent": {"url": url, "content": json.dumps({"number": 1})},
        }

    reader = ConnectorCurrentReader(
        REPO,
        BASE,
        get,
        lambda *_: CurrentEvidence(True, "src", None),
        lambda _: False,
        wait=waits.append,
    )
    assert reader.read_object("/issues/1") == {"number": 1}
    assert attempt == 2 and waits == [2.0]
    assert not hasattr(reader, "errors")

    denied = {
        "isError": True,
        "status": 403,
        "headers": {"X-RateLimit-Remaining": "0"},
        "body": {"message": "Resource not accessible by integration"},
    }
    attempt = 0

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorReadUnavailable

    def deny(url: str) -> Mapping[str, object]:
        nonlocal attempt
        attempt += 1
        return denied

    reader = ConnectorCurrentReader(
        REPO,
        BASE,
        deny,
        lambda *_: CurrentEvidence(True, "src", None),
        lambda _: False,
        wait=waits.append,
    )
    with pytest.raises(ConnectorReadUnavailable) as error:
        reader.read_object("/issues/1")
    assert attempt == 1 and waits == [2.0]
    assert error.value.diagnostic == {
        "operation": "GET",
        "path": f"https://api.github.com/repos/{REPO}/issues/1",
        "kind": "access",
        "response": {k: v for k, v in denied.items() if k != "isError"},
        "attempts": 1,
        "disposition": "not-retryable",
    }


def test_executor_test_only_save_requires_exact_protected_nonforce_update() -> None:
    repo = CandidateRepository()
    repo.paths = ["tests/test_case.py"]
    repo.branch = PARENT
    repo.pr = {
        "number": 7,
        "state": "open",
        "merged": False,
        "draft": True,
        "title": "Candidate",
        "body": "Refs #1",
        "head": {"ref": "agent/candidate", "sha": PARENT, "repo": {"full_name": REPO}},
        "base": {"ref": "main", "sha": BASE, "repo": {"full_name": REPO}},
    }
    repo.facts[1] = CurrentEvidence(
        True,
        "issue:1",
        "candidate",
        pr_number=7,
        head=PARENT,
        base=BASE,
        ref="agent/candidate",
        native_pr=repo.pr,
        native_ref_sha=PARENT,
        research_adequate=True,
        proposal_complete=True,
        semantic_review_pass=True,
    )
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.role == "executor"
    held = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    assert (
        held.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD, test_only=True).status
        == "held"
    )
    assert not repo.calls
    writer = NativeWorkWriter(
        repo,
        repo.execute,
        lambda *_: repo.authorized,
        ref_update_protected=lambda *args: args[2] == PARENT,
    )
    assert (
        writer.save_candidate(
            selected, parent=PARENT, tree=TREE, commit=HEAD, test_only=True
        ).status
        == "observed"
    )
    assert repo.branch == HEAD
    assert repo.calls == [
        (
            "update_ref",
            {
                "repository_full_name": REPO,
                "branch_name": "agent/candidate",
                "sha": HEAD,
                "expected_sha": PARENT,
                "force": False,
            },
        )
    ]


def test_same_selected_activation_and_source_qualified_intake() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    decision = writer.evidence(
        selected,
        "Required-Defer: preserve separate audit.\nAffected-Dependents: none\nPrerequisites: none",
    )
    assert decision.status == "observed"
    body = f"Change: unset\nSource: #1\nDefer-Decision: issuecomment:{decision.identity}"
    repo.mode = "lost"
    result = writer.create_related_issue(selected, title="Necessary tracker", body=body)
    assert result.status == "observed" and result.identity == 3
    assert writer.create_related_issue(selected, title="Renamed tracker", body=body).identity == 3
    tracker = repo.issue(3)
    assert isinstance(tracker, dict)
    tracker["body"] = body.replace("Change: unset", "Change: active")
    repo.facts[3] = replace(repo.facts[3], change="active")
    assert writer.create_related_issue(selected, title="Renamed tracker", body=body).identity == 3
    tracker["body"] = str(tracker["body"]).replace("Source: #1\n", "")
    assert writer.create_related_issue(selected, title="Renamed tracker", body=body).identity == 3
    assert "Source: #1" in str(tracker["body"]) and "Change: active" in str(tracker["body"])
    # A distinct approved source decision at the same parent is separate,
    # even with the same title. A conflicting same decision is not a new target.
    second = writer.evidence(
        selected,
        "Required-Defer: separate reporting.\nAffected-Dependents: none\nPrerequisites: none",
    )
    assert second.status == "observed"
    body2 = f"Change: unset\nSource: #1\nDefer-Decision: issuecomment:{second.identity}"
    assert (
        writer.create_related_issue(selected, title="Necessary tracker", body=body2).identity == 4
    )
    original = str(tracker["body"])
    tracker["body"] = original.replace("Source: #1", "Source: #2")
    assert (
        writer.create_related_issue(selected, title="Renamed tracker", body=body).status
        == "unknown"
    )
    tracker["body"] = original
    before = str(repo.rows[0]["body"])
    assert (
        writer.update_issue_body(
            selected, before=before, after=before.replace("Change: unset", "Change: active")
        ).status
        == "observed"
    )
    assert (
        writer.update_issue_body(
            selected, before=before, after=before.replace("Change: unset", "Change: active")
        ).status
        == "observed"
    )
    assert (
        writer.update_issue_body(
            selected, before=before, after=before.replace("Change: unset", "Change: other")
        ).status
        != "observed"
    )
    assert writer.bind_current_change(selected, "other") is None
    bound = writer.bind_current_change(selected, "active")
    assert bound is not None and bound.issue_number == 1 and bound.change == "active"
    assert bound.source == selected.source and bound.role == selected.role
    assert repo.lists == 1 and len(repo.calls) == 6


def test_bounded_idle_intake_requires_actual_source_owner_and_native_link() -> None:
    repo = NativeRepository()
    repo.rows = ()
    wake = manual_wake("wake", repo)
    assert wake.reason == "idle"
    writer = NativeWorkWriter(
        repo,
        repo.execute,
        lambda *_: False,
        authorize_idle_intake=lambda _, source, data: (
            source == "repo:verified-material-gap" and data["title"] == "Research"
        ),
    )
    body = "Change: unset\nSource: repo:verified-material-gap"
    assert (
        writer.create_idle_intake(
            wake,
            source="repo:unqualified",
            title="Research",
            body="Change: unset\nSource: repo:unqualified",
        ).status
        == "held"
    )
    assert (
        writer.create_idle_intake(
            wake, source="repo:verified-material-gap", title="Research", body=body
        ).status
        == "observed"
    )
    assert (
        writer.create_idle_intake(
            wake, source="repo:verified-material-gap", title="Research", body=body
        ).status
        == "observed"
    )
    assert len(repo.calls) == 1 and repo.lists == 1


def test_exact_pr_metadata_update_and_wrong_native_base() -> None:
    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(
        repo,
        repo.execute,
        lambda *_: True,
        ref_update_protected=lambda _, branch, prior: branch == "agent/candidate" and prior is None,
    )
    assert (
        writer.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status == "observed"
    )
    assert (
        writer.candidate_pr(selected, head=HEAD, base=BASE, title="Current", body="Refs #1").status
        == "observed"
    )
    assert (
        writer.update_candidate_pr(
            selected,
            pr_number=7,
            head=HEAD,
            base=BASE,
            before_title="wrong",
            before_body="Refs #1",
            title="Correction",
            body="Refs #1\nNew evidence",
        ).status
        == "unknown"
    )
    assert (
        writer.update_candidate_pr(
            selected,
            pr_number=7,
            head=HEAD,
            base=BASE,
            before_title="Current",
            before_body="Refs #1",
            title="Correction",
            body="Refs #1\nNew evidence",
        ).status
        == "observed"
    )
    assert (
        writer.update_candidate_pr(
            selected,
            pr_number=7,
            head=HEAD,
            base=BASE,
            before_title="Current",
            before_body="Refs #1",
            title="Correction",
            body="Refs #1\nNew evidence",
        ).status
        == "observed"
    )
    assert (
        writer.ready_candidate(selected, pr_number=7, head=HEAD, base="9" * 40).status == "unknown"
    )
    assert len(repo.calls) == 3


def test_unknown_or_protected_read_does_not_retry_and_transient_reads_are_bounded() -> None:
    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    failure_modes = (
        ({"isError": True, "status": 403, "body": {"message": "Protected branch restriction"}}, 1),
        ({"isError": True, "status": 403}, 1),
        ({"isError": True, "status": 503, "body": {"message": "Unavailable"}}, 3),
    )
    for response, count in failure_modes:
        calls: list[str] = []
        waits: list[float] = []

        def get(
            url: str, calls: list[str] = calls, response: Mapping[str, object] = response
        ) -> Mapping[str, object]:
            calls.append(url)
            return response

        reader = ConnectorCurrentReader(
            REPO,
            BASE,
            get,
            lambda *_: CurrentEvidence(True, "src", None),
            lambda _: False,
            wait=waits.append,
        )
        with pytest.raises(ConnectorReadUnavailable) as error:
            reader.read_object("/issues/1")
        assert len(calls) == count and len(waits) == count - 1
        assert error.value.diagnostic["attempts"] == count


def test_candidate_create_or_update_connector_requires_qualified_absent_ref_protection() -> None:
    repo = CandidateRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: True)
    assert writer.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status == "held"
    assert not repo.calls and repo.branch is None

    def changes_during_authority(*args: object) -> bool:
        repo.branch = "9" * 40
        return True

    protected = NativeWorkWriter(
        repo,
        repo.execute,
        changes_during_authority,
        ref_update_protected=lambda _, branch, prior: branch == "agent/candidate" and prior is None,
    )
    assert (
        protected.save_candidate(selected, parent=PARENT, tree=TREE, commit=HEAD).status
        == "unknown"
    )
    assert repo.branch == "9" * 40 and not repo.calls


def test_wrong_native_issue_number_with_same_qualified_source_cannot_authorize_write() -> None:
    class WrongTarget(NativeRepository):
        wrong_read = False

        def issue(self, number: int) -> Mapping[str, object] | None:
            return super().issue(2 if self.wrong_read and number == 1 else number)

    repo = WrongTarget()
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 1
    repo.facts[2] = CurrentEvidence(True, "issue:1", None, repository_source_qualified=True)
    repo.wrong_read = True
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: True)
    assert writer.evidence(selected, "Exact affected Issue 1 evidence").status != "observed"
    assert not repo.calls


def test_duplicate_qualified_semantic_comments_and_close_are_one_logical_effect() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: True)
    assert writer.evidence(selected, "no-go:source-A").status == "observed"
    original = repo.comments(1)[0]
    repo.declarations[1] = (original, {**original, "id": 999})

    observed = writer.evidence(selected, "no-go:source-A")
    assert observed.status == "observed"
    assert observed.evidence_ids == (101, 999)
    closed = writer.close_nonformal(selected, "no-go:source-A")
    assert closed.status == "observed" and closed.evidence_ids == (101, 999)
    repeated = writer.close_nonformal(selected, "no-go:source-A")
    assert repeated.status == "observed" and repeated.evidence_ids == (101, 999)
    assert len(repo.calls) == 2


def test_distinct_or_unqualified_disposition_is_not_equivalent() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: True)
    assert writer.evidence(selected, "no-go:source-A").status == "observed"
    original = repo.comments(1)[0]
    repo.declarations[1] = (original, {**original, "id": 999, "body": "no-change:source-B"})
    assert writer.close_nonformal(selected, "no-go:source-A").status != "observed"
    repo.declarations[1] = (
        original,
        {**original, "id": 998, "performed_via_github_app": None},
    )
    assert writer.evidence(selected, "no-go:source-A").status == "unknown"
    assert writer.close_nonformal(selected, "no-go:source-A").status != "observed"
    assert len(repo.calls) == 1


def test_public_native_governance_retry_exhaustion_is_affected_unknown_then_recovers() -> None:
    import json
    from collections.abc import Callable

    import pytest

    from investment_strategy.scheduled_agent_effects import NativeWriteResult
    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )
    from investment_strategy.workflow_dispatch import WorkSelection

    root = f"https://api.github.com/repos/{REPO}"
    denied: Mapping[str, object] = {
        "isError": True,
        "status": 503,
        "body": {"message": "temporarily unavailable"},
        "headers": {"X-GitHub-Request-Id": "fixture:503"},
    }

    class ExhaustedReader(CandidateRepository):
        def __init__(self) -> None:
            super().__init__()
            self.fail_mode = ""
            self.waits: list[float] = []
            self.failed_gets: int = 0
            self.connector = ConnectorCurrentReader(
                REPO,
                BASE,
                self.get,
                lambda row, _: self.evidence(row),
                lambda _: True,
                wait=self.waits.append,
            )

        def get(self, url: str) -> Mapping[str, object]:
            if self.fail_mode == "503":
                self.failed_gets += 1
                return denied
            if self.fail_mode == "programming":
                raise ValueError("programming exception")
            if url == root:
                content = json.dumps({"full_name": REPO, "default_branch": "main"})
            elif url == f"{root}/git/ref/heads/main":
                content = json.dumps({"ref": "refs/heads/main", "object": {"sha": BASE}})
            elif url == f"https://github.com/{REPO}/blob/{BASE}/AGENTS.md":
                content = "Qualified deployed governance"
            else:
                raise AssertionError(url)
            return {"isError": False, "structuredContent": {"url": url, "content": content}}

        def governance(self) -> CurrentGovernance:
            return self.connector.governance()

    repo = ExhaustedReader()
    selected = manual_wake("wake", repo).selected
    assert selected is not None
    repo.branch = HEAD
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: True)
    operations: tuple[Callable[[], NativeWriteResult | WorkSelection | None], ...] = (
        lambda: writer.candidate_pr(
            selected, head=HEAD, base=BASE, title="Current", body="Refs #1"
        ),
        lambda: writer.ready_candidate(selected, pr_number=7, head=HEAD, base=BASE),
        lambda: writer.update_candidate_pr(
            selected,
            pr_number=7,
            head=HEAD,
            base=BASE,
            before_title="Current",
            before_body="Refs #1",
            title="Correction",
            body="Refs #1\nCurrent evidence",
        ),
        lambda: writer.bind_current_change(selected, "candidate"),
    )
    observed: list[str | None] = []
    for operation in operations:
        before_writes = len(repo.calls)
        before_gets = repo.failed_gets
        before_waits = len(repo.waits)
        repo.fail_mode = "503"
        try:
            result = operation()
        except ConnectorReadUnavailable:
            observed.append("escaped")
        else:
            observed.append(result.status if isinstance(result, NativeWriteResult) else None)
        assert len(repo.calls) == before_writes
        assert repo.failed_gets - before_gets == 3
        assert repo.waits[before_waits:] == [0.25, 0.5]
        repo.fail_mode = ""
        restored = operation()
        assert (
            isinstance(restored, NativeWriteResult) and restored.status == "observed"
        ) or isinstance(restored, WorkSelection)
        repo.fail_mode = "programming"
        with pytest.raises(ValueError, match="programming exception"):
            operation()
        repo.fail_mode = ""
    assert observed == ["unknown", "unknown", "unknown", None]
    assert len(repo.calls) == 3


class DependencyRepository(NativeRepository):
    """Representative ordered native comment stream with genuinely admitted targets."""

    def __init__(self) -> None:
        super().__init__()
        self.rows = tuple(issue(number) for number in range(1, 6))
        self.facts = {
            number: CurrentEvidence(True, f"issue:{number}", None) for number in range(1, 6)
        }


def test_managed_dependency_writer_preserves_independent_edges_in_both_orders() -> None:
    from investment_strategy.workflow_dispatch import declared_blockers
    from tests.test_native_current_work import blocker

    for first, second in ((3, 4), (4, 3)):
        repo = DependencyRepository()
        chosen = manual_wake("wake", repo).selected
        assert chosen is not None and chosen.issue_number == 1
        writer = NativeWorkWriter(repo, repo.execute, lambda *_, repo=repo: repo.authorized)
        repo.declarations[1] = (blocker(1, 9, "Blocked by: #2, external"),)
        first_body = f"Blocked by: #2, #{first}, external\nBasis: issuecomment:9"
        stale_body = f"Blocked by: #2, #{second}, external\nBasis: issuecomment:9"
        assert writer.declare_dependency(chosen, first_body).status == "observed"
        effective_id = repo.comments(1)[-1]["id"]
        result = writer.declare_dependency(chosen, stale_body)
        # A stale complete replacement cannot itself erase the first edge.
        # If it was not reapplied by the owner, explicitly reobserve/reapply
        # the still-authorized addition against the effective first basis.
        if result.status != "observed":
            assert (
                writer.declare_dependency(
                    chosen,
                    f"Blocked by: #2, #3, #4, external\nBasis: issuecomment:{effective_id}",
                ).status
                == "observed"
            )
        assert declared_blockers(REPO, 1, repo.comments(1)) == (2, 3, 4, None)
        selected = manual_wake("wake", repo).selected
        assert selected is not None and selected.issue_number == 2
        # A stale clear cannot clear externally bound work without fresh evidence.
        assert (
            writer.declare_dependency(chosen, "Blocked by: none\nBasis: issuecomment:9").status
            != "observed"
        )


def test_managed_dependency_writer_establishes_exact_basis_even_for_unchanged_set() -> None:
    from tests.test_native_current_work import blocker

    repo = DependencyRepository()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    repo.declarations[1] = (blocker(1, 9, "Blocked by: #2"),)

    # Establishing the managed basis is an observable semantic effect even
    # though the set is identical to the preceding legacy declaration.
    assert (
        writer.declare_dependency(chosen, "Blocked by: #2\nBasis: issuecomment:9").status
        == "observed"
    )
    # A later unbased qualified command cannot overwrite a managed correction.
    repo.declarations[1] += (
        {
            **blocker(1, 200, "Blocked by: none"),
            "created_at": "2026-01-04T00:00:00Z",
            "updated_at": "2026-01-04T00:00:00Z",
        },
    )
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 2

    # A stale clear with a wrong basis cannot become an observed managed effect.
    assert (
        writer.declare_dependency(chosen, "Blocked by: none\nBasis: issuecomment:9").status
        != "observed"
    )


def assert_dependency_writer_refuses_invalid_target(*, target: int) -> None:
    from tests.test_native_current_work import blocker

    repo = DependencyRepository()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1
    if target == 2:
        repo.declarations[2] = (blocker(2, 9, "Blocked by: #1"),)
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    assert (
        writer.declare_dependency(chosen, f"Blocked by: #{target}\nBasis: none").status
        != "observed"
    )
    assert not repo.comments(1)
    repo.facts[1] = replace(repo.facts[1], human_decision_clear=False)
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == (3 if target == 2 else 2)


def test_dependency_writer_refuses_new_missing_target() -> None:
    assert_dependency_writer_refuses_invalid_target(target=99)


def test_dependency_writer_refuses_new_cyclic_target() -> None:
    assert_dependency_writer_refuses_invalid_target(target=2)


def test_managed_dependency_writer_lost_reply_reuses_exact_observed_effect() -> None:
    repo = DependencyRepository()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    body = "Blocked by: #2\nBasis: none"
    repo.mode = "lost"
    assert writer.declare_dependency(chosen, body).status == "observed"
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 2
    assert writer.declare_dependency(chosen, body).status == "observed"
    assert len(repo.comments(1)) == 1


def test_stale_dependency_clear_does_not_reverse_a_fresh_same_edge_requirement() -> None:
    from investment_strategy.workflow_dispatch import declared_blockers
    from tests.test_native_current_work import blocker

    repo = DependencyRepository()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    # A concurrently corrected requirement has been removed and then
    # reinstated under a new exact basis. The original clear is incompatible
    # with the newly qualified requirement, not an independent edge change.
    repo.declarations[1] = (
        blocker(1, 9, "Blocked by: #2"),
        blocker(1, 10, "Blocked by: none\nBasis: issuecomment:9"),
        blocker(1, 11, "Blocked by: #2, #3\nBasis: issuecomment:10"),
    )
    stale_clear = "Blocked by: none\nBasis: issuecomment:9"
    assert writer.declare_dependency(chosen, stale_clear).status != "observed"
    assert declared_blockers(REPO, 1, repo.comments(1)) == (2, 3)
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 2


def test_dependency_writer_unknown_readback_does_not_replay_observed_effect() -> None:
    class UnknownReadback(DependencyRepository):
        readback_unknown = False

        def comments(self, number: int) -> tuple[Mapping[str, object], ...]:
            if self.readback_unknown:
                raise OSError("native comment read temporarily unavailable")
            return super().comments(number)

        def execute(self, operation: str, args: dict[str, object]) -> Mapping[str, object]:
            response = super().execute(operation, args)
            self.readback_unknown = True
            return response

    repo = UnknownReadback()
    chosen = manual_wake("wake", repo).selected
    assert chosen is not None and chosen.issue_number == 1
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    body = "Blocked by: #2\nBasis: none"
    repo.mode = "lost"
    result = writer.declare_dependency(chosen, body)
    assert result.status == "unknown"
    assert result.failed_operation == "add_comment_to_issue" and result.error_kind == "unknown"
    assert result.readback_failure == {"exception_type": "OSError"}
    # No authoritative readback is possible yet; a repeated call cannot
    # manufacture proof of absence or repeat an uncertain effect.
    assert writer.declare_dependency(chosen, body).status == "unknown"
    repo.readback_unknown = False
    assert writer.declare_dependency(chosen, body).status == "observed"
    assert len(repo.comments(1)) == 1


def test_terminal_read_metadata_parity_and_elapsed_budget() -> None:
    import json
    from email.message import Message
    from io import BytesIO
    from unittest.mock import patch
    from urllib.error import HTTPError

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    body = {"message": "You have exceeded a secondary rate limit"}
    headers = {"Retry-After": "2", "X-GitHub-Request-Id": "request:42"}
    observed: list[Mapping[str, object]] = []
    for throws in (False, True):
        calls: list[str] = []
        waits: list[float] = []

        def get(url: str, throws: bool = throws, calls: list[str] = calls) -> Mapping[str, object]:
            calls.append(url)
            if throws:
                native_headers = Message()
                for name, value in headers.items():
                    native_headers[name] = value
                raise HTTPError(
                    url, 403, "limited", native_headers, BytesIO(json.dumps(body).encode())
                )
            return {"isError": True, "status": 403, "body": body, "headers": headers}

        reader = ConnectorCurrentReader(
            REPO,
            BASE,
            get,
            lambda *_: CurrentEvidence(True, "src", None),
            lambda _: False,
            wait=waits.append,
        )
        with (
            patch(
                "investment_strategy.scheduled_agent_work_mode_wake.time.monotonic",
                side_effect=[0.0, 179.0],
            ),
            pytest.raises(ConnectorReadUnavailable) as error,
        ):
            reader.read_object("/issues/1")
        observed.append(error.value.diagnostic)
        assert len(calls) == 1 and not waits
    assert observed[0] == observed[1]
    assert observed[0]["attempts"] == 1 and observed[0]["disposition"] == "budget-limit"
    assert observed[0]["response"] == {"status": 403, "headers": headers, "body": body}


def test_malformed_second_page_preserves_exact_failed_acquisition() -> None:
    import json

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    calls: list[str] = []

    def get(url: str) -> Mapping[str, object]:
        calls.append(url)
        rows = [{"id": n} for n in range(1, 101)] if len(calls) == 1 else [{"id": 100}]
        return {"isError": False, "structuredContent": {"url": url, "content": json.dumps(rows)}}

    reader = ConnectorCurrentReader(
        REPO,
        BASE,
        get,
        lambda *_: CurrentEvidence(True, "src", None),
        lambda _: False,
    )
    with pytest.raises(ConnectorReadUnavailable) as error:
        reader.comments(1)
    assert calls[-1].endswith("/issues/1/comments?per_page=100&page=2")
    assert error.value.diagnostic == {
        "operation": "GET",
        "path": calls[-1],
        "kind": "malformed",
    }
    assert len(calls) == 2


def test_timeout_after_actual_effect_reconciles_without_replay() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None

    def execute(operation: str, args: dict[str, object]) -> Mapping[str, object]:
        repo.execute(operation, args)
        raise TimeoutError

    writer = NativeWorkWriter(repo, execute, lambda *_: True)
    result = writer.evidence(selected, "Exact effect despite lost reply")
    assert result.status == "observed"
    assert result.failed_operation == "add_comment_to_issue"
    assert result.error_kind == "transient"
    assert result.response == {"exception_type": "TimeoutError"}
    assert result.readback_failure is None
    assert writer.evidence(selected, "Exact effect despite lost reply").status == "observed"
    assert len(repo.calls) == 1


def test_ambiguous_retry_after_does_not_start_early_retry() -> None:
    import json
    from email.message import Message
    from io import BytesIO
    from urllib.error import HTTPError

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    body = {"message": "You have exceeded a secondary rate limit"}
    for encoding in ("throws", "case-variant", "array"):
        calls: list[str] = []
        waits: list[float] = []

        def get(
            url: str, encoding: str = encoding, calls: list[str] = calls
        ) -> Mapping[str, object]:
            calls.append(url)
            if encoding == "throws":
                headers = Message()
                headers["Retry-After"] = "180"
                headers["Retry-After"] = "1"
                raise HTTPError(url, 403, "rate", headers, BytesIO(json.dumps(body).encode()))
            return {
                "isError": True,
                "status": 403,
                "headers": (
                    {"Retry-After": "180", "retry-after": "1"}
                    if encoding == "case-variant"
                    else {"Retry-After": ["180", "1"]}
                ),
                "body": body,
            }

        reader = ConnectorCurrentReader(
            REPO,
            BASE,
            get,
            lambda *_: CurrentEvidence(True, "src", None),
            lambda _: False,
            wait=waits.append,
        )
        with pytest.raises(ConnectorReadUnavailable) as error:
            reader.read_object("/issues/1")
        assert len(calls) == 1 and waits == []
        assert error.value.diagnostic["kind"] == "secondary-limit"
        assert error.value.diagnostic["response"] == {"status": 403, "body": body}


def test_read_retry_sleep_overrun_does_not_enter_next_get() -> None:
    from unittest.mock import patch

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    calls: list[str] = []
    waits: list[float] = []

    def get(url: str) -> Mapping[str, object]:
        calls.append(url)
        return {"isError": True, "status": 503}

    reader = ConnectorCurrentReader(
        REPO,
        BASE,
        get,
        lambda *_: CurrentEvidence(True, "src", None),
        lambda _: False,
        wait=waits.append,
    )
    with (
        patch(
            "investment_strategy.scheduled_agent_work_mode_wake.time.monotonic",
            side_effect=[0.0, 1.0, 181.0],
        ),
        pytest.raises(ConnectorReadUnavailable) as error,
    ):
        reader.read_object("/issues/1")
    assert len(calls) == 1 and waits == [0.25]
    assert error.value.diagnostic["attempts"] == 1
    assert error.value.diagnostic["disposition"] == "budget-limit"


def test_ref_404_and_complete_branch_list_is_ordinary_qualified_absence() -> None:
    from investment_strategy.scheduled_agent_effects import observe_native_branch
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

    calls: list[str] = []

    def get(url: str) -> Mapping[str, object]:
        calls.append(url)
        if "/git/ref/" in url:
            return {"isError": True, "status": 404}
        return {"isError": False, "structuredContent": {"url": url, "content": "[]"}}

    reader = ConnectorCurrentReader(
        REPO, BASE, get, lambda *_: CurrentEvidence(True, "src", None), lambda _: False
    )
    assert observe_native_branch(reader, "agent/candidate") is None
    assert calls == [
        f"{reader.root}/git/ref/heads/agent/candidate",
        f"{reader.root}/branches?per_page=100&page=1",
    ]
    assert not hasattr(reader, "errors") and not hasattr(reader, "_report_failure")


def test_native_structured_error_envelope_retains_observed_metadata() -> None:
    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    # Exact observed native Connector error envelope fields; no additional
    # live fetch is needed. The string status is Connector-reported, not
    # inferred from NOT_FOUND or from the documentation URL.
    raw = {
        "isError": True,
        "structuredContent": {
            "error_code": "NOT_FOUND",
            "error_data": {
                "message": "Not Found",
                "documentation_url": (
                    "https://docs.github.com/rest/repos/contents#get-repository-content"
                ),
                "status": "404",
            },
        },
    }
    calls: list[str] = []

    def get(url: str) -> Mapping[str, object]:
        calls.append(url)
        return raw

    reader = ConnectorCurrentReader(
        REPO, BASE, get, lambda *_: CurrentEvidence(True, "src", None), lambda _: False
    )
    with pytest.raises(ConnectorReadUnavailable) as error:
        reader.read_object("/contents/.agents/skills")
    assert error.value.diagnostic == {
        "operation": "GET",
        "path": reader.root + "/contents/.agents/skills",
        "kind": "unknown",
        "response": {
            "status": "404",
            "error_code": "NOT_FOUND",
            "body": {
                "message": "Not Found",
                "documentation_url": (
                    "https://docs.github.com/rest/repos/contents#get-repository-content"
                ),
            },
        },
        "attempts": 1,
        "disposition": "not-retryable",
    }
    assert calls == [reader.root + "/contents/.agents/skills"]


def test_nested_rate_envelope_preserves_retry_and_ambiguity() -> None:
    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    for ambiguous in (False, True):
        calls: list[str] = []
        waits: list[float] = []
        headers = {"Retry-After": "2"}
        if ambiguous:
            headers["retry-after"] = "1"

        def get(
            url: str, calls: list[str] = calls, headers: dict[str, str] = headers
        ) -> Mapping[str, object]:
            calls.append(url)
            if len(calls) == 1:
                return {
                    "isError": True,
                    "structuredContent": {
                        "error_code": "RATE_LIMITED",
                        "error_data": {
                            "status": "403",
                            "headers": headers,
                            "message": (
                                "You have exceeded a secondary rate limit. Untrusted suffix."
                            ),
                            "unrelated_private_data": "do not retain",
                        },
                    },
                }
            return {"isError": False, "structuredContent": {"url": url, "content": '{"number":1}'}}

        reader = ConnectorCurrentReader(
            REPO,
            BASE,
            get,
            lambda *_: CurrentEvidence(True, "src", None),
            lambda _: False,
            wait=waits.append,
        )
        if ambiguous:
            with pytest.raises(ConnectorReadUnavailable) as error:
                reader.read_object("/issues/1")
            assert len(calls) == 1 and not waits
            assert error.value.diagnostic["kind"] == "secondary-limit"
            assert error.value.diagnostic["response"] == {
                "status": "403",
                "error_code": "RATE_LIMITED",
                "body": {"message": "You have exceeded a secondary rate limit"},
                "body_withheld": True,
            }
        else:
            assert reader.read_object("/issues/1") == {"number": 1}
            assert len(calls) == 2 and waits == [2.0]


def test_nested_write_error_does_not_override_actual_observed_effect() -> None:
    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected is not None

    def execute(operation: str, args: dict[str, object]) -> Mapping[str, object]:
        repo.execute(operation, args)
        return {
            "isError": True,
            "structuredContent": {
                "error_code": "NOT_FOUND",
                "error_data": {"status": "404", "message": "Not Found"},
            },
        }

    writer = NativeWorkWriter(repo, execute, lambda *_: True)
    result = writer.evidence(selected, "Exact observed effect despite failed reply")
    assert result.status == "observed"
    assert result.failed_operation == "add_comment_to_issue"
    assert result.response == {
        "status": "404",
        "error_code": "NOT_FOUND",
        "body": {"message": "Not Found"},
    }
    assert (
        writer.evidence(selected, "Exact observed effect despite failed reply").status == "observed"
    )
    assert len(repo.calls) == 1


def test_transient_read_retry_after_floor_and_budget() -> None:
    from email.message import Message
    from email.utils import formatdate
    from io import BytesIO
    from unittest.mock import patch
    from urllib.error import HTTPError

    import pytest

    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        ConnectorReadUnavailable,
    )

    now = 1_800_000_000.0
    cases: tuple[tuple[int, dict[str, str], float | None, str | None], ...] = (
        (503, {"Retry-After": "120"}, 120.0, None),
        (500, {"retry-after": "2"}, 2.0, None),
        (502, {"Retry-After": "181"}, None, "budget-limit"),
        (504, {}, 0.25, None),
        (503, {"Retry-After": "not a delay"}, None, "not-retryable"),
        (503, {"Retry-After": "120", "retry-after": "1"}, None, "not-retryable"),
        (503, {"Retry-After": formatdate(now + 42, usegmt=True)}, 42.0, None),
        (503, {"Retry-After": "0"}, 0.25, None),
    )
    for status, headers, delay, disposition in cases:
        for throws in (False, True):
            calls: list[str] = []
            waits: list[float] = []

            def get(
                url: str,
                calls: list[str] = calls,
                throws: bool = throws,
                status: int = status,
                headers: dict[str, str] = headers,
            ) -> Mapping[str, object]:
                calls.append(url)
                if len(calls) == 1:
                    if throws:
                        native_headers = Message()
                        for name, value in headers.items():
                            native_headers[name] = value
                        raise HTTPError(url, status, "Unavailable", native_headers, BytesIO())
                    return {
                        "isError": True,
                        "structuredContent": {
                            "error_code": "SERVICE_UNAVAILABLE",
                            "error_data": {
                                "status": str(status),
                                "headers": headers,
                                "message": "Unavailable",
                            },
                        },
                    }
                return {
                    "isError": False,
                    "structuredContent": {"url": url, "content": '{"number":1}'},
                }

            reader = ConnectorCurrentReader(
                REPO,
                BASE,
                get,
                lambda *_: CurrentEvidence(True, "src", None),
                lambda _: False,
                wait=waits.append,
            )
            with patch("investment_strategy.native_github_facts.time.time", return_value=now):
                if disposition is None:
                    assert reader.read_object("/issues/1") == {"number": 1}
                    assert len(calls) == 2
                    assert waits == [delay], (status, headers, throws)
                else:
                    with pytest.raises(ConnectorReadUnavailable) as error:
                        reader.read_object("/issues/1")
                    assert len(calls) == 1 and not waits
                    assert error.value.diagnostic["kind"] == "transient"
                    assert error.value.diagnostic["disposition"] == disposition
                    assert error.value.diagnostic["attempts"] == 1
