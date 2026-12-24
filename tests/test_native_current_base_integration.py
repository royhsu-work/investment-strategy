"""Current linked Work integration: native reader/writer over actual local Git objects."""

import os
import shutil
import subprocess
from pathlib import Path

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader, manual_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, Native
from tests.test_native_current_work import REPO, native_pr
from tests.test_native_review_current import Host


def test_current_linked_archive_integrates_actual_default_without_force(tmp_path: Path) -> None:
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
    branch = "agent/archive-candidate"
    initial_files = {
        active: "Original proposal\n",
        canonical: "Old first\nUnchanged middle\nOld last\n",
    }
    initial = git("commit-tree", tree(initial_files), "-m", "Original base")
    head_files = {
        archive: "Original proposal\n",
        canonical: "Branch first\nUnchanged middle\nOld last\n",
    }
    head = git("commit-tree", tree(head_files), "-p", initial, "-m", "Unmerged archive")
    base_files = {
        active: "Original proposal\n",
        canonical: "Old first\nUnchanged middle\nDeployed last\n",
    }
    base = git("commit-tree", tree(base_files), "-p", initial, "-m", "Advance deployed main")
    git("update-ref", "refs/heads/main", base)
    git("update-ref", f"refs/heads/{branch}", head)
    # Real Git three-way integration: the branch's archive and current
    # default's canonical modification both survive. The original Lead
    # restores only the same unmerged Change for material correction.
    integration = git("merge-tree", "--write-tree", head, base)
    assert git("show", f"{integration}:{archive}") == "Original proposal"
    integrated_content = "Branch first\nUnchanged middle\nDeployed last"
    assert git("show", f"{integration}:{canonical}") == integrated_content
    # Exact native merge-preview object, not a claimed caller-supplied result.
    preview = git("commit-tree", integration, "-p", base, "-p", head, "-m", "Git integration")
    expected = tree({active: "Corrected proposal\n", canonical: integrated_content + "\n"})
    commit = git("commit-tree", expected, "-p", head, "-p", base, "-m", "Integrate current work")
    # Two parents and correct Change scope do not authorize discarding a
    # non-authored deployed path.
    wrong_tree = tree(
        {active: "Corrected proposal\n", canonical: "Branch first\nUnchanged middle\nOld last\n"}
    )
    wrong = git("commit-tree", wrong_tree, "-p", head, "-p", base, "-m", "Discard deployed change")

    class IntegrationHost(Host):
        def __init__(self) -> None:
            super().__init__()
            self.base = base
            self.head = head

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
                proposal_complete=False,
            )

        def read_native(self, path: str) -> object:
            if path == "/pulls/503":
                data = dict(native_pr(503, 1, "candidate"))
                data["head"] = {
                    "ref": branch,
                    "sha": git("rev-parse", f"refs/heads/{branch}"),
                    "repo": {"full_name": REPO},
                }
                # The linked native PR's raw base SHA is historical metadata.
                data["base"] = {"ref": "main", "sha": initial, "repo": {"full_name": REPO}}
                data["mergeable"] = True
                data["merge_commit_sha"] = preview
                return data
            if path.startswith("/pulls?"):
                return [{"number": 503, "state": "open"}] if f":{branch}&" in path else []
            if path == f"/git/ref/heads/{branch}":
                return {
                    "ref": f"refs/heads/{branch}",
                    "object": {"type": "commit", "sha": git("rev-parse", f"refs/heads/{branch}")},
                }
            if path.startswith("/git/commits/"):
                sha = path.split("/")[-1]
                return {
                    "sha": git("rev-parse", sha),
                    "tree": {"sha": git("rev-parse", f"{sha}^{{tree}}")},
                    "parents": [{"sha": p} for p in git("show", "-s", "--format=%P", sha).split()],
                    "message": git("show", "-s", "--format=%B", sha),
                }
            if path.startswith("/git/trees/"):
                sha = path.split("/")[-1].split("?")[0]
                rows = []
                for line in git("ls-tree", "-r", sha).splitlines():
                    entry, name = line.split("\t")
                    mode, kind, blob = entry.split()
                    rows.append({"mode": mode, "type": kind, "sha": blob, "path": name})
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
            return super().read_native(path)

        def execute(self, operation: str, args: dict[str, object]) -> Native:
            assert operation == "update_ref"
            assert args["branch_name"] == branch and args["force"] is False
            assert args["expected_sha"] == git("rev-parse", f"refs/heads/{branch}")
            target = str(args["sha"])
            git("merge-base", "--is-ancestor", str(args["expected_sha"]), target)
            git("update-ref", f"refs/heads/{branch}", target, str(args["expected_sha"]))
            self.calls.append((operation, args))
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
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, ref_update_protected=lambda *_: True
    )
    assert writer.save_candidate(selected, parent=head, tree=wrong_tree, commit=wrong).status != (
        "observed"
    )
    assert not host.calls
    saved = writer.save_candidate(selected, parent=head, tree=expected, commit=commit)
    assert saved.status == "observed"
    assert saved.identity == commit
    assert git("rev-parse", f"refs/heads/{branch}") == commit
    assert git("rev-parse", "refs/heads/main") == base
    assert git("show", f"{commit}:{canonical}") == integrated_content
    assert git("show", f"{commit}:{active}") == "Corrected proposal"
    assert len(host.calls) == 1
    assert writer.save_candidate(selected, parent=head, tree=expected, commit=commit).status == (
        "observed"
    )
    assert len(host.calls) == 1
