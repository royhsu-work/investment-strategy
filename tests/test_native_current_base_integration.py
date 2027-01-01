"""Current linked Work integration: native reader/writer over actual local Git objects."""

import base64
import json
import os
import shutil
import subprocess
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

import pytest

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.native_openspec_sections import _canonical_sections
from investment_strategy.native_review_work import ReviewSource, persist_review
from investment_strategy.scheduled_agent_effects import (
    NativeFileEdit,
    NativeIntegration,
    NativeTreeEdit,
    NativeWorkWriter,
)
from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader, manual_wake
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    DependencyBinding,
    DependencyOutcome,
    Native,
    OutcomeEvidence,
)
from tests.test_native_current_work import REPO, blocker, issue, native_pr
from tests.test_native_review_current import Host, current_authoring_files


@pytest.mark.parametrize(
    "mode",
    [
        "save",
        "lead-materialize",
        "lead-dirty-resolution",
        "lead-dirty-tree-missing",
        "lead-dirty-tree-missing-ref-denied",
        "save-dirty-tree-missing-ref-denied",
        "lead-current-raw-base",
        "feature-local-save",
        "feature-local-materialize",
        "feature-local-stale-selection",
        "feature-local-lead-stale-selection",
        "feature-local-ref-race",
        "feature-local-denied",
        "feature-local-preimage",
        "feature-local-base-advance",
        "feature-local-op-mismatch",
        "correction-clean-green",
        "correction-clean-pending",
        "correction-clean-red",
        "correction-conflict-pending",
        "correction-preview-unknown",
        "correction-malformed-head",
        "correction-strict-pending",
    ],
)
def test_current_linked_archive_integrates_actual_default_without_force(
    tmp_path: Path, mode: str
) -> None:
    materialize = not mode.startswith("save")
    dirty = "-dirty" in mode or mode == "correction-conflict-pending"
    missing = "-tree-missing" in mode
    denied = mode.endswith("-ref-denied")
    raw_base_current = mode == "lead-current-raw-base" or mode.startswith("feature-local")
    executable = shutil.which("git")
    assert executable
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Fixture Author",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_NAME="Fixture Author",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
    )

    def git(*args: str, content: str | None = None) -> str:
        return subprocess.check_output(  # noqa: S603 - fixed Git, isolated local repository
            [executable, "-C", str(tmp_path), *args],
            text=True,
            input=content,
            env=env,
        ).strip()

    def tree(files: dict[str, str]) -> str:
        git("read-tree", "--empty")
        for path, data in files.items():
            blob = git("hash-object", "-w", "--stdin", content=data)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        return git("write-tree")

    git("init", "-q")
    active = "openspec/changes/candidate/proposal.md"
    archive = "openspec/changes/archive/2026-01-01-candidate/proposal.md"
    canonical = "openspec/specs/sample/spec.md"

    def spec(content: str) -> str:
        return (
            "# Sample Specification\n\n## Purpose\nPreserve authored and deployed meaning.\n\n"
            "## Requirements\n### Requirement: Current observation\n" + content
        )

    branch = "agent/archive-candidate"
    fixture = json.loads((Path(__file__).parent / "fixtures/native_review_git.json").read_text())
    source_files = current_authoring_files(
        {path: fixture["blobs"][blob] for path, blob in fixture["commits"]["base"]["files"].items()}
    )
    if missing:
        source_files["notes.txt"] = "Old first\nUnchanged middle\nOld last\n"
    authored = {
        path: fixture["blobs"][blob]
        for path, blob in fixture["commits"]["head"]["files"].items()
        if path.startswith("openspec/changes/candidate/")
    }
    authored[active] = "Original proposal\n"
    archived = {
        path.replace(
            "openspec/changes/candidate/", "openspec/changes/archive/2026-01-01-candidate/"
        ): value
        for path, value in authored.items()
    }
    corrected = dict(authored, **{active: "Corrected proposal\n"})
    initial_files = {
        **source_files,
        **authored,
        canonical: spec("Old first\nUnchanged middle\nOld last\n"),
    }
    initial = git("commit-tree", tree(initial_files), "-m", "Original base")
    head_files = {
        **source_files,
        **archived,
        canonical: spec(
            "Old first\nUnchanged middle\nObsolete branch last\n"
            if dirty
            else "Branch first\nUnchanged middle\nOld last\n"
        ),
    }
    if missing:
        head_files["notes.txt"] = "Branch first\nUnchanged middle\nOld last\n"
    head = git("commit-tree", tree(head_files), "-p", initial, "-m", "Unmerged archive")
    base_files = {
        **source_files,
        **authored,
        canonical: spec("Old first\nUnchanged middle\nDeployed last\n"),
    }
    if missing:
        base_files["notes.txt"] = "Old first\nUnchanged middle\nDeployed last\n"
    base = git("commit-tree", tree(base_files), "-p", initial, "-m", "Advance deployed main")
    git("update-ref", "refs/heads/main", base)
    git("update-ref", f"refs/heads/{branch}", head)
    # Real Git three-way integration: the branch's archive and current
    # default's canonical modification both survive. The original Lead
    # restores only the same unmerged Change for material correction.
    resolution = None
    preview = None
    if dirty:
        git("checkout", "--force", "--detach", head)
        with pytest.raises(subprocess.CalledProcessError):
            git("merge", "--no-commit", "--no-ff", base)
        assert git("diff", "--name-only", "--diff-filter=U") == canonical
        # The old unmerged branch's conflicting obsolete canonical meaning
        # is not Lead-authored material. Resolve to exact deployed canonical.
        git("checkout", "--theirs", "--", canonical)
        git("add", "--", canonical)
        integration = git("write-tree")
        integrated_content = git("show", f"{base}:{canonical}")
        assert git("merge-base", head, base) == initial
        resolution = NativeIntegration(base, initial, integration, (canonical,))
    else:
        integration = git("merge-tree", "--write-tree", head, base)
        integrated_content = spec("Branch first\nUnchanged middle\nDeployed last")
        # Exact native merge-preview object, not a claimed caller-supplied result.
        preview = git("commit-tree", integration, "-p", base, "-p", head, "-m", "Git integration")
    assert git("show", f"{integration}:{archive}") == "Original proposal"
    assert git("show", f"{integration}:{canonical}") == integrated_content

    def leaves(revision: str) -> dict[str, tuple[str, str, str]]:
        result = {}
        for line in git("ls-tree", "-r", revision).splitlines():
            entry, name = line.split("\t")
            file_mode, kind, blob = entry.split()
            result[name] = (kind, file_mode, blob)
        return result

    new_blobs: dict[str, str] = {}
    if missing:
        assert resolution is not None and executable is not None
        old_entries, integrated_entries = leaves(base), leaves(integration)
        known = set(leaves(base).values()) | set(leaves(head).values())
        manifest = []
        for path in sorted(old_entries.keys() | integrated_entries.keys()):
            prior, value = old_entries.get(path), integrated_entries.get(path)
            if prior == value:
                continue
            content = None
            if value is not None and value not in known:
                content = subprocess.check_output(  # noqa: S603 - exact local Git bytes
                    [executable, "-C", str(tmp_path), "cat-file", "blob", value[2]],
                    text=True,
                    env=env,
                )
                new_blobs[value[2]] = content
            manifest.append(NativeTreeEdit(path, prior, value, content))
        assert len(new_blobs) == 1
        source_files["notes.txt"] = "Branch first\nUnchanged middle\nDeployed last\n"
        resolution = replace(resolution, tree_edits=tuple(manifest))
    expected = tree({**source_files, **corrected, canonical: integrated_content + "\n"})
    commit = git("commit-tree", expected, "-p", head, "-p", base, "-m", "Integrate current work")
    # Two parents and correct Change scope do not authorize discarding a
    # non-authored deployed path.
    wrong_tree = tree(
        {**source_files, **corrected, canonical: spec("Branch first\nUnchanged middle\nOld last\n")}
    )
    wrong = git("commit-tree", wrong_tree, "-p", head, "-p", base, "-m", "Discard deployed change")

    class IntegrationHost(Host):
        def __init__(self) -> None:
            super().__init__()
            self.base = base
            self.head = head
            self.after_save = False
            self.malformed_head = False
            self.merge_sha: str | None = None
            self.archive_ready = False
            self.merge_tree = expected
            self.integration_visible = not missing
            self.visible_blobs: set[str] = set()
            self.lifecycle_events: tuple[Native, ...] = ()

        def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
            if row["number"] == 2:
                return CurrentEvidence(True, "issue:2", None)
            return CurrentEvidence(
                True,
                "issue:1",
                "candidate",
                pr_number=503,
                repository_source_qualified=True,
                research_adequate=True,
                proposal_complete=self.after_save,
                implementation_complete=self.archive_ready,
                merge_authorized=self.archive_ready,
                canonical_complete=self.merge_sha is not None and self.archive_ready,
                cleanup_clear=self.merge_sha is not None,
                formal_terminal=self.merge_sha is not None and self.archive_ready,
            )

        def outcome_source(
            self,
            binding: DependencyBinding,
            dependent: Native,
            prerequisite: Native,
            reader: ConnectorCurrentReader,
        ) -> str | None:
            if dependent.get("body") != issue(binding.dependent)["body"]:
                return None
            content = reader.read_source(binding.prerequisite_merge, canonical)
            if content != integrated_content + "\n":
                return None
            parsed = _canonical_sections(content.encode())
            assert parsed is not None
            requirement = "Current observation"
            digest = sha256(parsed[1][requirement.encode()]).hexdigest()
            return DependencyOutcome(
                binding,
                "Preserve reviewed integrated canonical meaning",
                "fulfilled",
                (
                    OutcomeEvidence(
                        canonical,
                        digest,
                        canonical,
                        digest,
                        binding.prerequisite,
                        binding.prerequisite_merge,
                        requirement,
                        requirement,
                    ),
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

        def get(self, url: str) -> Native:
            if url.startswith(self.src):
                revision, path = url.removeprefix(self.src).split("/", 1)
                if (
                    path in source_files
                    or path in authored
                    or path in archived
                    or path == canonical
                ):
                    assert executable is not None
                    value = subprocess.check_output(  # noqa: S603 - exact bytes, local fixture
                        [executable, "-C", str(tmp_path), "show", f"{revision}:{path}"],
                        env=env,
                        text=True,
                    )
                    return {"isError": False, "structuredContent": {"url": url, "content": value}}
            return super().get(url)

        def read_native(self, path: str) -> object:
            if path.startswith("/issues?"):
                return [row for row in self.rows if row["state"] == "open"]
            if path.startswith("/issues/1/events?"):
                return list(self.lifecycle_events)
            if path.startswith("/branches?"):
                return (
                    []
                    if self.merge_sha is not None
                    else [
                        {
                            "name": branch,
                            "commit": {"sha": git("rev-parse", f"refs/heads/{branch}")},
                        }
                    ]
                )
            if path.startswith("/git/blobs/"):
                assert executable is not None
                sha = path.split("/")[-1]
                if sha in new_blobs and sha not in self.visible_blobs:
                    raise ValueError(path)
                raw = subprocess.check_output(  # noqa: S603 - fixed local Git fixture
                    [executable, "-C", str(tmp_path), "cat-file", "blob", sha], env=env
                )
                return {"sha": sha, "encoding": "base64", "content": base64.b64encode(raw).decode()}
            if path == "/pulls/503":
                data = dict(native_pr(503, 1, "candidate"))
                data["head"] = {
                    "ref": branch,
                    "sha": self.head
                    if self.merge_sha
                    else git("rev-parse", f"refs/heads/{branch}"),
                    "repo": {"full_name": REPO},
                }
                # The linked native PR's raw base SHA is historical metadata.
                data["base"] = {
                    "ref": "main",
                    "sha": base if raw_base_current else initial,
                    "repo": {"full_name": REPO},
                }
                data["mergeable"] = (
                    not dirty
                    if mode == "correction-conflict-pending"
                    else self.after_save or not dirty
                )
                data["merge_commit_sha"] = (
                    None if mode == "correction-preview-unknown" else self.merge_sha or preview
                )
                data["commits"] = len(
                    git("rev-list", "--reverse", f"{base}..{self.head}").splitlines()
                )
                if self.merge_sha is not None:
                    data.update(merged=True, state="closed", merged_at="2026-01-02T00:00:00Z")
                return data
            if path.startswith("/pulls/503/commits?"):
                return [
                    {"sha": sha, "commit": {"message": git("show", "-s", "--format=%B", sha)}}
                    for sha in git("rev-list", "--reverse", f"{base}..{self.head}").splitlines()
                ]
            if path.startswith("/pulls?"):
                state = "closed" if self.merge_sha else "open"
                return [{"number": 503, "state": state}] if f":{branch}&" in path else []
            if path == f"/git/ref/heads/{branch}":
                if self.merge_sha is not None:
                    raise ValueError(path)
                return {
                    "ref": f"refs/heads/{branch}",
                    "object": {"type": "commit", "sha": git("rev-parse", f"refs/heads/{branch}")},
                }
            if path.startswith("/git/commits/"):
                sha = path.split("/")[-1]
                return {
                    "sha": "0" * 40
                    if self.malformed_head and sha == head
                    else git("rev-parse", sha),
                    "tree": {"sha": git("rev-parse", f"{sha}^{{tree}}")},
                    "parents": [{"sha": p} for p in git("show", "-s", "--format=%P", sha).split()],
                    "message": git("show", "-s", "--format=%B", sha),
                }
            if path.startswith("/git/trees/"):
                sha = path.split("/")[-1].split("?")[0]
                if sha == integration and not self.integration_visible:
                    raise ValueError(path)
                rows = []
                for line in git("ls-tree", "-r", sha).splitlines():
                    entry, name = line.split("\t")
                    file_mode, kind, blob = entry.split()
                    rows.append({"mode": file_mode, "type": kind, "sha": blob, "path": name})
                return {"sha": sha, "truncated": False, "tree": rows}
            if path.startswith("/compare/"):
                left, right = path.removeprefix("/compare/").split("...")
                ancestor = git("merge-base", left, right)
                return {
                    "base_commit": {"sha": left},
                    "merge_base_commit": {"sha": ancestor},
                    "status": "ahead" if left == ancestor else "diverged",
                    "behind_by": int(git("rev-list", "--count", f"{right}..{left}")),
                }
            result = super().read_native(path)
            if path.startswith("/actions/") and isinstance(result, dict):
                # The controlled native CI service binds actual checked-out
                # commit, branch and pinned source bytes for each fresh head.
                result = json.loads(json.dumps(result).replace("agent/candidate", branch))
            return result

        def execute(self, operation: str, args: dict[str, object]) -> Native:
            if operation in ("add_comment_to_issue", "update_issue"):
                previous = self.issue(1)
                was_open = previous is not None and previous.get("state") == "open"
                response = super().execute(operation, args)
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
                                "performed_via_github_app": None,
                                "commit_id": None,
                            },
                        )
                return response
            if operation == "merge_pull_request":
                assert args["expected_head_sha"] == self.head and args["merge_method"] == "merge"
                self.merge_sha = git(
                    "commit-tree", self.merge_tree, "-p", base, "-p", self.head, "-m", "Refs #1"
                )
                git("update-ref", "refs/heads/main", self.merge_sha, base)
                self.base = self.merge_sha
                git("update-ref", "-d", f"refs/heads/{branch}", self.head)
                self.calls.append((operation, args))
                return {"isError": True}
            if operation == "create_blob":
                assert missing
                content = str(args["content"])
                oid = git("hash-object", "-w", "--stdin", content=content)
                assert new_blobs[oid] == content
                self.visible_blobs.add(oid)
                self.calls.append((operation, args))
                return {"isError": False, "structuredContent": {"sha": oid}}
            if operation == "create_tree":
                assert missing and not self.integration_visible
                assert args["base_tree_sha"] == git("rev-parse", f"{base}^{{tree}}")
                elements = args["tree_elements"]
                assert isinstance(elements, list)
                git("read-tree", base)
                for element in elements:
                    assert isinstance(element, dict)
                    path = str(element["path"])
                    if element["sha"] is None:
                        git("update-index", "--force-remove", "--", path)
                    else:
                        oid = str(element["sha"])
                        assert oid not in new_blobs or oid in self.visible_blobs
                        git(
                            "update-index",
                            "--add",
                            "--cacheinfo",
                            f"{element['mode']},{oid},{path}",
                        )
                oid = git("write-tree")
                assert oid == integration
                self.integration_visible = True
                self.calls.append((operation, args))
                return {"isError": False, "structuredContent": {"sha": oid}}
            if operation == "create_commit":
                assert args["parent_sha"] == head
                if mode.startswith("correction-"):
                    assert args["additional_parent_shas"] == [base]
                    assert args["tree_sha"] == integration
                    candidate = git(
                        "commit-tree",
                        integration,
                        "-p",
                        head,
                        "-p",
                        base,
                        "-m",
                        str(args["message"]),
                    )
                    self.calls.append((operation, args))
                    return {"isError": False, "structuredContent": {"sha": candidate}}
                if mode.startswith("feature-local"):
                    assert "additional_parent_shas" not in args
                    candidate = git(
                        "commit-tree", str(args["tree_sha"]), "-p", head, "-m", str(args["message"])
                    )
                else:
                    assert args["additional_parent_shas"] == [base]
                    assert args["tree_sha"] == expected
                    candidate = git(
                        "commit-tree", expected, "-p", head, "-p", base, "-m", str(args["message"])
                    )
                self.calls.append((operation, args))
                return {"isError": False, "structuredContent": {"sha": candidate}}
            assert operation == "update_ref"
            assert args["branch_name"] == branch and args["force"] is False
            assert args["expected_sha"] == git("rev-parse", f"refs/heads/{branch}")
            target = str(args["sha"])
            if denied:
                self.calls.append((operation, args))
                return {
                    "isError": True,
                    "status": 403,
                    "body": "Resource not accessible by integration",
                    "headers": {"x-github-request-id": "fixture-integration-ref-denial"},
                }
            git("merge-base", "--is-ancestor", str(args["expected_sha"]), target)
            git("update-ref", f"refs/heads/{branch}", target, str(args["expected_sha"]))
            self.calls.append((operation, args))
            if self.after_save:
                self.head = target
            return {"isError": True}  # lost reply: actual native ref decides the outcome

    host = IntegrationHost()
    reader = host.reader()
    selected = manual_wake("manual", reader).selected
    assert selected is not None
    assert (selected.role, selected.skill, selected.pr_number, selected.ref, selected.head) == (
        "lead",
        "openspec-change",
        503,
        branch,
        head,
    )
    assert selected.revision == base

    def authorize(*args: object) -> bool:
        if not dirty or (mode.startswith("correction-") and args[-2] == "add_comment_to_issue"):
            return True
        data = args[-1]
        assert isinstance(data, dict)
        return (
            data.get("integration_base") == base
            and data.get("integrated_tree") == integration
            and data.get("integration_merge_base") == initial
            and data.get("integration_resolution_paths") == (canonical,)
            and data.get("parent") == head
        )

    writer = NativeWorkWriter(reader, host.execute, authorize, ref_update_protected=lambda *_: True)
    if mode.startswith("correction-"):
        host.after_save = True
        host.archive_ready = True
        review = manual_wake("manual", reader).selected
        assert review and review.skill == "openspec-review"
        report = ReviewSource(
            0,
            "Applicable feature semantic review",
            "lead-source",
            "review-source",
            1,
            503,
            "candidate",
            base,
            head,
            "semantic",
            "PASS",
        )
        result = persist_review(
            writer, review, report, author_source="lead-source", reviewer_source="review-source"
        )
        assert result.status == "observed" and isinstance(result.identity, int)
        host.reviews = (replace(report, comment_id=result.identity),)
        if mode == "correction-strict-pending":
            host.strict = "pending"
        if mode.endswith("pending") and mode != "correction-strict-pending":
            host.quality = "pending"
        elif mode == "correction-clean-red":
            host.quality = "pytest-failure"
        if mode == "correction-malformed-head":
            assert preview is not None and git("rev-parse", f"{preview}^{{tree}}") == integration
            assert git("rev-parse", f"{head}^{{tree}}") != integration
            host.malformed_head = True
        correction = manual_wake("manual", reader).selected
        if mode == "correction-malformed-head":
            assert (
                correction
                and correction.issue_number == 2
                and correction.skill == "openspec-explore"
            )
            facts = reader.evidence(host.rows[0])
            assert facts.implementation_correction_required is None
            assert facts.merge_authorized is None
            assert [op for op, _ in host.calls] == ["add_comment_to_issue"]
        elif mode in ("correction-strict-pending", "correction-preview-unknown"):
            assert correction is None or correction.issue_number != 1
        else:
            assert correction and correction.issue_number == 1
            assert correction.skill == "implementation"
            # The old head may have a green Quality run, but the actual clean
            # combined tree is distinct; direct stale merge cannot publish it.
            assert (
                writer.merge_candidate(
                    replace(correction, skill="merge-pr"), intended_tree=integration
                ).status
                != "observed"
            )
            # Actual same-Work correction: no fictitious extra CI path, no
            # content edits required for a clean native combined tree.
            saved = writer.materialize_candidate(
                correction,
                parent=head,
                tree=integration,
                files=(),
                message="Exact integration correction",
                operation="integrate",
                integration=resolution,
            )
            assert saved.status == "observed" and isinstance(saved.identity, str)
            integrated_head = saved.identity
            assert git("rev-list", "--parents", "-n", "1", integrated_head) == (
                f"{integrated_head} {head} {base}"
            )
            assert git("rev-parse", f"{integrated_head}^{{tree}}") == integration
            assert git("rev-parse", "refs/heads/main") == base
            assert git("show", f"{integrated_head}:{canonical}") == integrated_content
            before = len(host.calls)
            assert (
                writer.save_candidate(
                    correction,
                    parent=head,
                    tree=integration,
                    commit=integrated_head,
                    integration=resolution,
                ).status
                == "observed"
            )
            assert len(host.calls) == before
            host.merge_tree = integration
            if dirty:
                # Existing independent conflict-resolution and replay boundary
                # are already proved here; actual subsequent PR preview must
                # observe clean geometry at the new integrated head.
                return
            # New I is a separate exact check target. No inherited feature green.
            host.quality = "pending"
            next_work = manual_wake("manual", reader).selected
            if next_work and next_work.issue_number == 1 and next_work.skill == "openspec-review":
                current = replace(report, revision=integrated_head)
                result = persist_review(
                    writer,
                    next_work,
                    current,
                    author_source="lead-source",
                    reviewer_source="review-source",
                )
                assert result.status == "observed" and isinstance(result.identity, int)
                host.reviews += (replace(current, comment_id=result.identity),)
            next_work = manual_wake("manual", reader).selected
            assert next_work is None or next_work.issue_number != 1
            host.quality = "pytest-failure"
            next_work = manual_wake("manual", reader).selected
            assert next_work and next_work.issue_number == 1 and next_work.skill == "implementation"
            host.quality = "pass"
            next_work = manual_wake("manual", reader).selected
            assert (
                next_work
                and next_work.issue_number == 1
                and next_work.skill == "implementation-review"
            )
            implementation = replace(
                report,
                revision=integrated_head,
                phase="implementation",
                reviewer_source="independent-implementation-review",
                integration_tree=integration,
            )
            result = persist_review(
                writer,
                next_work,
                implementation,
                author_source="lead-source",
                reviewer_source="independent-implementation-review",
            )
            assert result.status == "observed" and isinstance(result.identity, int)
            host.reviews += (replace(implementation, comment_id=result.identity),)
            merge = manual_wake("manual", reader).selected
            assert merge and merge.skill == "merge-pr"
            consumer = NativeWorkWriter(
                reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
            )
            result = consumer.merge_candidate(merge, intended_tree=integration)
            assert result.status == "observed"
            assert git("rev-parse", "refs/heads/main^{tree}") == integration
            assert consumer.merge_candidate(merge, intended_tree=integration).status == "observed"
            assert [op for op, _ in host.calls].count("merge_pull_request") == 1
        return

    if mode.startswith("feature-local"):
        # Local authoring preserves the feature preimage and leaves main alone.
        assert git("merge-base", head, base) == initial
        stale_tree = tree({**head_files, active: "Corrected proposal\n"})
        stale_commit = git("commit-tree", stale_tree, "-p", head, "-m", "Discard integration")
        if mode == "feature-local-stale-selection":
            selected = replace(selected, revision=initial, base=initial)
        if mode == "feature-local-lead-stale-selection":
            # Real prior public selection, then current governance advances.
            host.base = initial
            git("update-ref", "refs/heads/main", initial, base)
            prior_selection = manual_wake("manual", host.reader()).selected
            assert (
                prior_selection
                and prior_selection.revision == initial
                and prior_selection.head == head
            )
            host.base = base
            git("update-ref", "refs/heads/main", base, initial)
            selected = prior_selection
        if mode == "feature-local-ref-race":
            competing = git("commit-tree", stale_tree, "-p", head, "-m", "Competing edit")
            git("update-ref", f"refs/heads/{branch}", competing)
        else:
            competing = head
        if mode == "feature-local-denied":
            writer = NativeWorkWriter(
                reader, host.execute, lambda *_: False, ref_update_protected=lambda *_: True
            )
        if mode == "feature-local-base-advance":
            advanced = git("commit-tree", tree(base_files), "-p", base, "-m", "New governance")

            def advance(*args: object) -> bool:
                host.base = advanced
                git("update-ref", "refs/heads/main", advanced)
                return True

            writer = NativeWorkWriter(
                reader, host.execute, advance, ref_update_protected=lambda *_: True
            )
        if mode == "feature-local-lead-stale-selection":
            lead = LeadWork(writer, selected)
            result = lead.persist_candidate(
                operation="feature",
                parent=head,
                tree=stale_tree,
                files=(NativeFileEdit(active, None, "Corrected proposal\n"),),
                message="Discard integration",
                title="Same Change",
                body="Refs #1",
            )
            assert result.status == "observed"
            assert isinstance(result.identity, str)
            stale_commit = result.identity
            assert lead.selected == replace(selected, head=stale_commit, base=base)
        elif mode in (
            "feature-local-materialize",
            "feature-local-preimage",
            "feature-local-op-mismatch",
        ):
            result = writer.materialize_candidate(
                selected,
                parent=head,
                tree=stale_tree,
                files=(
                    NativeFileEdit(
                        active,
                        "0" * 40 if mode == "feature-local-preimage" else None,
                        "Corrected proposal\n",
                    ),
                ),
                message="Discard integration",
                operation="integrate" if mode == "feature-local-op-mismatch" else "feature",
            )
            if mode == "feature-local-materialize" and result.status == "observed":
                assert isinstance(result.identity, str)
                stale_commit = result.identity
        else:
            result = writer.save_candidate(
                selected, parent=head, tree=stale_tree, commit=stale_commit
            )
        if mode in (
            "feature-local-ref-race",
            "feature-local-denied",
            "feature-local-preimage",
            "feature-local-base-advance",
            "feature-local-op-mismatch",
        ):
            assert result.status != "observed"
            if mode == "feature-local-preimage":
                other = writer.materialize_candidate(
                    selected,
                    parent=head,
                    tree=stale_tree,
                    files=(NativeFileEdit(active, "0" * 40, "Corrected proposal\n"),),
                    message="Discard integration",
                    operation="integrate",
                )
                assert result.status == other.status == "held"
                assert result.observation and other.observation
                feature_request = result.observation.request
                integrated_request = other.observation.request
                assert feature_request["operation"] == "feature"
                assert integrated_request == {**feature_request, "operation": "integrate"}
                assert result.observation.authority_data["preimage_tree"] != integration
                assert other.observation.authority_data["preimage_tree"] == integration
            assert not host.calls
            assert git("rev-parse", f"refs/heads/{branch}") == competing
            return
        assert result.status == "observed"
        assert git("rev-parse", f"refs/heads/{branch}") == stale_commit
        assert git("rev-parse", "refs/heads/main") == base
        assert git("rev-list", "--parents", "-n", "1", stale_commit) == f"{stale_commit} {head}"
        assert git("show", f"{stale_commit}:{canonical}") == git("show", f"{head}:{canonical}")
        assert git("show", f"{stale_commit}:{active}") == "Corrected proposal"
        assert [op for op, _ in host.calls] == (
            ["create_commit", "update_ref"]
            if mode in ("feature-local-materialize", "feature-local-lead-stale-selection")
            else ["update_ref"]
        )
        return
    assert (
        writer.save_candidate(
            selected, parent=head, tree=wrong_tree, commit=wrong, integration=resolution
        ).status
        != "observed"
    )
    assert not host.calls
    if materialize:
        edits = tuple(
            [NativeFileEdit(path, None, data) for path, data in corrected.items()]
            + [
                NativeFileEdit(path, git("rev-parse", f"{integration}:{path}"), None)
                for path in archived
            ]
        )
        lead = LeadWork(writer, selected)
        saved = lead.persist_candidate(
            operation="integrate",
            parent=head,
            tree=expected,
            files=edits,
            message="Integrate current work",
            title="Same Change",
            body="Refs #1",
            integration=resolution,
        )
    else:
        saved = writer.save_candidate(
            selected, parent=head, tree=expected, commit=commit, integration=resolution
        )
    if denied:
        assert saved.status == "absent"
        assert saved.response is not None
        assert saved.response["headers"] == {
            "x-github-request-id": "fixture-integration-ref-denial"
        }
        assert git("rev-parse", f"refs/heads/{branch}") == head
        assert git("rev-parse", "refs/heads/main") == base
        assert host.integration_visible
        assert host.visible_blobs == set(new_blobs)
        effects: list[dict[str, object]] = [
            {"operation": "create_blob", "identity": next(iter(new_blobs))},
            {"operation": "create_tree", "identity": integration},
        ]
        if materialize:
            created = str(host.calls[-1][1]["sha"])
            assert git("rev-parse", f"{created}^{{tree}}") == expected
            effects.append({"operation": "create_commit", "identity": created})
        assert [op for op, _ in host.calls] == [
            *(str(effect["operation"]) for effect in effects),
            "update_ref",
        ]
        observation = asdict(saved)["observation"]
        assert isinstance(observation, dict)
        assert observation["operation"] == "update_ref"
        assert observation["entered"] is True
        assert observation["authority_data"]["observed_ref"] == head
        assert observation["authority_data"]["completed_effects"] == tuple(effects)
        return
    assert saved.status == "observed"
    assert isinstance(saved.identity, str)
    commit = saved.identity
    assert git("rev-parse", f"refs/heads/{branch}") == commit
    assert git("rev-parse", "refs/heads/main") == base
    assert git("show", f"{commit}:{canonical}") == integrated_content
    assert git("show", f"{commit}:{active}") == "Corrected proposal"
    assert [op for op, _ in host.calls] == (
        ["create_blob", "create_tree", "create_commit", "update_ref"]
        if missing
        else ["create_commit", "update_ref"]
        if materialize
        else ["update_ref"]
    )
    count = len(host.calls)
    assert (
        writer.save_candidate(
            selected, parent=head, tree=expected, commit=commit, integration=resolution
        ).status
        == "observed"
    )
    assert len(host.calls) == count
    if not dirty or missing:
        return

    # GitHub retains historical PR base metadata. A fresh normal wake must
    # nevertheless use the actual pinned default for independent review,
    # exact gates, merge and reconstructable historical Archive applicability.
    host.after_save = True
    host.head = commit
    host.declarations[2] = (blocker(2, 10, "Blocked by: #1"),)
    reviewer = manual_wake("manual", host.reader()).selected
    assert reviewer is not None
    assert (reviewer.issue_number, reviewer.skill, reviewer.base, reviewer.head) == (
        1,
        "openspec-review",
        base,
        commit,
    )
    consumer = NativeWorkWriter(
        host.reader(),
        host.execute,
        lambda *_: True,
        ref_update_protected=lambda *_: True,
        merge_protected=lambda *_: True,
    )
    report = ReviewSource(
        0,
        "Exact current material meaning",
        "lead-source",
        "independent-review-source",
        1,
        503,
        "candidate",
        base,
        commit,
        "semantic",
        "PASS",
    )
    assert (
        persist_review(
            consumer,
            reviewer,
            replace(report, base=initial),
            author_source="lead-source",
            reviewer_source="independent-review-source",
        ).status
        == "held"
    )
    observed = persist_review(
        consumer,
        reviewer,
        report,
        author_source="lead-source",
        reviewer_source="independent-review-source",
    )
    assert observed.status == "observed" and isinstance(observed.identity, int)
    host.reviews = (replace(report, comment_id=observed.identity),)
    executor = manual_wake("manual", host.reader()).selected
    assert executor and executor.skill == "implementation" and executor.base == base
    archive_files = {
        path.replace(
            "openspec/changes/candidate/", "openspec/changes/archive/2026-01-01-candidate/"
        ): value
        for path, value in corrected.items()
    }
    archive_expected = tree({**source_files, **archive_files, canonical: integrated_content + "\n"})
    archive_head = git("commit-tree", archive_expected, "-p", commit, "-m", "Complete archive")
    assert (
        consumer.save_candidate(
            executor, parent=commit, tree=archive_expected, commit=archive_head
        ).status
        == "observed"
    )
    host.archive_ready = True
    host.merge_tree = archive_expected
    reviewer = manual_wake("manual", host.reader()).selected
    assert reviewer and reviewer.skill == "openspec-review" and reviewer.base == base
    report = replace(report, revision=archive_head)
    observed = persist_review(
        consumer,
        reviewer,
        report,
        author_source="lead-source",
        reviewer_source="independent-review-source",
    )
    assert observed.status == "observed" and isinstance(observed.identity, int)
    host.reviews += (replace(report, comment_id=observed.identity),)
    reviewer = manual_wake("manual", host.reader()).selected
    assert reviewer and reviewer.skill == "implementation-review" and reviewer.base == base
    implementation = replace(
        report,
        phase="implementation",
        reviewer_source="distinct-implementation-review",
        integration_tree=archive_expected,
    )
    observed = persist_review(
        consumer,
        reviewer,
        implementation,
        author_source="lead-source",
        reviewer_source="distinct-implementation-review",
    )
    assert observed.status == "observed" and isinstance(observed.identity, int)
    host.reviews += (replace(implementation, comment_id=observed.identity),)
    executor = manual_wake("manual", host.reader()).selected
    assert executor and executor.skill == "merge-pr" and executor.base == base
    merged = consumer.merge_candidate(executor, intended_tree=archive_expected)
    assert merged.status == "observed" and merged.identity == host.merge_sha
    assert git("rev-parse", "refs/heads/main") == host.merge_sha
    assert consumer.merge_candidate(executor, intended_tree=archive_expected).status == "observed"
    assert [op for op, _ in host.calls].count("merge_pull_request") == 1
    final_reader = host.reader()
    finalize = manual_wake("manual", final_reader).selected
    assert finalize and finalize.issue_number == 1 and finalize.skill == "lifecycle-finalize"
    final_writer = NativeWorkWriter(final_reader, host.execute, lambda *_: True)
    assert final_writer.close_formal(finalize).status == "observed"
    following = manual_wake("manual", final_reader).selected
    assert following and following.issue_number == 2
