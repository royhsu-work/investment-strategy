"""One coherent local Git lifecycle via the common public native entry.

External GitHub/CI/independent-source judgments are controlled stand-ins;
Git objects, ref changes, ancestry, RED and GREEN commands are actual.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from investment_strategy.native_lead_work import LeadWork, complete_change_paths
from investment_strategy.native_review_work import (
    CorrectionSource,
    Finding,
    ReviewSource,
    current_quality_attempt,
    persist_correction,
    persist_review,
)
from investment_strategy.scheduled_agent_effects import NativeFileEdit, NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    Native,
    WakeResult,
    WorkSelection,
    parse_issue_change,
)
from tests.test_native_current_work import REPO, blocker, issue, native_pr
from tests.test_native_delivery_current import RealGitDelivery
from tests.test_native_review_current import current_authoring_files


def test_single_native_work_lifecycle(tmp_path: Path) -> None:
    git_dir = tmp_path / "git"
    git_dir.mkdir()
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Fixture Author",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_NAME="Fixture Author",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
        GIT_AUTHOR_DATE="2026-01-01T01:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T01:00:00Z",
    )

    executable = shutil.which("git")
    assert executable is not None

    def git(*args: str, content: str | None = None, preserve: bool = False) -> str:
        # Only this isolated locally-created repository and fixture-native identities.
        # No shell, remote, credential, user-provided command or external service.
        output = subprocess.check_output(  # noqa: S603 - fixed git executable and local test fixture
            [executable, "-C", str(git_dir), *args],
            input=content,
            text=True,
            env=env,
            stderr=subprocess.DEVNULL,
        )
        return output if preserve else output.strip()

    git("init", "-q")
    fixtures = Path(__file__).parent / "fixtures"
    review = json.loads((fixtures / "native_review_git.json").read_text())
    delivery = json.loads((fixtures / "native_delivery_git.json").read_text())

    def files(fixture: dict[str, Any], key: str) -> dict[str, str]:
        return {p: fixture["blobs"][blob] for p, blob in fixture["commits"][key]["files"].items()}

    base_files = current_authoring_files(files(review, "base"))
    broken = files(review, "broken")
    proposal = {p: c for p, c in files(review, "head").items() if p.startswith("openspec/changes/")}
    assert complete_change_paths(proposal, "candidate")
    base_files["src/sample.py"] = broken["src/sample.py"]
    source_root = Path(__file__).parents[1]
    for path in [
        source_root / "AGENTS.md",
        *(source_root / "agents/roles").glob("*.md"),
        *(source_root / ".agents/skills").glob("*/SKILL.md"),
    ]:
        base_files[str(path.relative_to(source_root))] = path.read_text()

    def tree(values: dict[str, str]) -> str:
        git("read-tree", "--empty")
        for path, content in values.items():
            blob = git("hash-object", "-w", "--stdin", content=content)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        return git("write-tree")

    def commit(parent: str, values: dict[str, str], message: str) -> tuple[str, str]:
        target = tree(values)
        sha = git("commit-tree", target, "-p", parent, "-m", message)
        return sha, target

    initial = git("commit-tree", tree(base_files), "-m", "Existing incorrect observation")
    git("update-ref", "refs/heads/main", initial)

    class Host(RealGitDelivery):
        def __init__(self) -> None:
            super().__init__()
            self.rows = (issue(1), issue(2), issue(3))
            self.declarations[2] = (blocker(2, 10, "Blocked by: #1"),)
            self.declarations[3] = ()
            self.base = initial
            self.original_base = initial
            self.head = initial
            self.deleted = True
            self.linked = False
            self.draft = True
            self.title = ""
            self.body = ""
            self.merge_sha: str | None = None
            self.ci: dict[str, str] = {}
            self.link_attempts = 0
            self.deny_ref = False
            self.uncertain_ref = False
            self.readback_unknown = False

        def ref(self) -> str | None:
            try:
                return git("rev-parse", "--verify", "refs/heads/agent/candidate")
            except subprocess.CalledProcessError:
                return None

        def read_native(self, path: str) -> object:
            if path == "/git/ref/heads/agent/candidate":
                ref = self.ref()
                if ref is None:
                    raise ValueError(path)
                return {
                    "object": {"sha": ref, "type": "commit"},
                    "ref": "refs/heads/agent/candidate",
                }
            if path.startswith("/pulls?"):
                return (
                    [{"number": 503, "state": "closed" if self.merged else "open"}]
                    if self.linked
                    else []
                )
            if path == "/pulls/503":
                if not self.linked:
                    raise ValueError(path)
                pr = dict(native_pr(503, 1, "candidate"))
                pr.update(
                    title=self.title,
                    body=self.body,
                    draft=self.draft,
                    merged=self.merged,
                    state="closed" if self.merged else "open",
                    merged_at="2026-01-02T00:00:00Z" if self.merged else None,
                    merge_commit_sha=self.merge_sha,
                    mergeable=self.mergeable,
                    commits=len(
                        git("rev-list", "--reverse", f"{initial}..{self.head}").splitlines()
                    ),
                )
                pr["head"] = {
                    "ref": "agent/candidate",
                    "sha": self.head,
                    "repo": {"full_name": REPO},
                }
                pr["base"] = {"ref": "main", "sha": initial, "repo": {"full_name": REPO}}
                return pr
            if path.startswith("/pulls/503/commits?"):
                return [
                    {"sha": sha, "commit": {"message": git("show", "-s", "--format=%B", sha)}}
                    for sha in git("rev-list", "--reverse", f"{initial}..{self.head}").splitlines()
                ]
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
                    fields, name = line.split("\t")
                    mode, kind, blob = fields.split()
                    rows.append({"mode": mode, "type": kind, "sha": blob, "path": name})
                return {"sha": sha, "truncated": False, "tree": rows}
            if path.startswith("/git/blobs/"):
                import base64

                sha = path.split("/")[-1]
                data = git("cat-file", "blob", sha, preserve=True).encode()
                return {
                    "sha": sha,
                    "encoding": "base64",
                    "content": base64.b64encode(data).decode(),
                }
            if path.startswith("/compare/"):
                left, right = path.removeprefix("/compare/").split("...")
                ancestor = git("merge-base", left, right)
                return {
                    "base_commit": {"sha": left},
                    "merge_base_commit": {"sha": ancestor},
                    "status": "ahead" if ancestor == left else "diverged",
                    "behind_by": 0 if ancestor == left else 1,
                }
            if path.startswith("/contents/.github/workflows/quality.yml?ref="):
                rev = path.split("=")[-1]
                return {
                    "path": ".github/workflows/quality.yml",
                    "type": "file",
                    "sha": git("rev-parse", f"{rev}:.github/workflows/quality.yml"),
                }
            return super().read_native(path)

        def get(self, url: str) -> Native:
            if self.readback_unknown and (
                "/git/ref/heads/agent/candidate" in url or "/branches?" in url
            ):
                return {
                    "isError": True,
                    "status": 403,
                    "headers": {"X-GitHub-Request-Id": "ref-readback"},
                }
            if url.startswith(self.src):
                self.native_reads.append(url)
                revision, path = url.removeprefix(self.src).split("/", 1)
                try:
                    value = git("show", f"{revision}:{path}", preserve=True)
                    return {"isError": False, "structuredContent": {"url": url, "content": value}}
                except subprocess.CalledProcessError:
                    return {"isError": True, "status": 404}
            return super().get(url)

        def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
            number = row["number"]
            if number != 1:
                return CurrentEvidence(True, f"issue:{number}", None)
            change = parse_issue_change(str(row["body"]))
            adequate = any(str(c.get("body", "")).startswith("Research:") for c in self.comments(1))
            if change is None or not self.linked:
                return CurrentEvidence(True, "issue:1", change, research_adequate=adequate)
            path = "openspec/changes/" + (
                "archive/2026-01-01-candidate" if self.head == archive_sha else "candidate"
            )
            task = reader.read_source(self.head, path + "/tasks.md")
            impl = reader.read_source(self.head, "src/sample.py")
            complete = "return value\n" in impl
            canonical = (
                self.merged
                and self.head == archive_sha
                and "Current observation"
                in reader.read_source(self.base, "openspec/specs/sample/spec.md")
            )
            return CurrentEvidence(
                True,
                "issue:1",
                change,
                research_adequate=adequate,
                proposal_complete=bool(task),
                implementation_complete=complete,
                merge_authorized=True,
                canonical_complete=canonical,
                cleanup_clear=self.deleted,
                formal_terminal=canonical and self.deleted,
            )

        def execute(self, operation: str, args: dict[str, object]) -> Native:
            if operation == "create_commit":
                sha = git(
                    "commit-tree",
                    str(args["tree_sha"]),
                    "-p",
                    str(args["parent_sha"]),
                    "-m",
                    str(args["message"]),
                )
                self.calls.append((operation, args))
                return {"isError": False, "structuredContent": {"sha": sha}}
            if operation in ("create_branch", "update_ref"):
                sha = str(args["sha"])
                before = self.ref()
                if self.uncertain_ref:
                    self.calls.append((operation, args))
                    self.readback_unknown = True
                    raise TimeoutError
                if self.deny_ref:
                    self.calls.append((operation, args))
                    return {
                        "isError": True,
                        "status": 403,
                        "body": "Resource not accessible by integration",
                        "headers": {"x-github-request-id": "fixture-ref-denial"},
                    }
                if operation == "update_ref":
                    assert before == args["expected_sha"] and args["force"] is False
                git("update-ref", "refs/heads/agent/candidate", sha, before or "0" * 40)
                self.head, self.deleted = sha, False
                self.calls.append((operation, args))
                return {"isError": True}
            if operation == "create_pull_request":
                self.link_attempts += 1
                if self.link_attempts == 1:
                    self.calls.append((operation, args))
                    return {"isError": True, "status": 503}
                assert self.ref() == self.head and args["draft"] is True
                self.linked = True
                self.title, self.body = str(args["title"]), str(args["body"])
                self.calls.append((operation, args))
                return {"isError": True}
            if operation == "merge_pull_request":
                assert args["expected_head_sha"] == self.ref() == self.head
                self.merge_sha = git(
                    "commit-tree",
                    git("rev-parse", f"{self.head}^{{tree}}"),
                    "-p",
                    self.base,
                    "-p",
                    self.head,
                    "-m",
                    "Reviewed delivery",
                )
                git("update-ref", "refs/heads/main", self.merge_sha, self.base)
                git("update-ref", "-d", "refs/heads/agent/candidate", self.head)
                self.base, self.merged, self.deleted = self.merge_sha, True, True
                self.calls.append((operation, args))
                return {"isError": True}
            return super().execute(operation, args)

    host = Host()
    archive_sha = ""
    history: list[tuple[str, int, int, int, list[str]]] = []

    def wake(
        skill: str, action: Callable[[WorkSelection, NativeWorkWriter], None], number: int = 1
    ) -> None:
        before = len(host.native_reads)
        writes = len(host.calls)

        def perform(result: WakeResult, writer: NativeWorkWriter) -> None:
            assert (
                result.selected
                and result.selected.issue_number == number
                and result.selected.skill == skill
            ), result
            assert result.selected.revision == host.base and result.skill_context
            action(result.selected, writer)

        result = run_normal_wake(
            "Manual" if len(history) % 2 == 0 else "Schedule",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            dependency_sources=host.outcome_source,
            ref_update_protected=lambda _, branch, prior: (
                branch == "agent/candidate" and prior == host.ref()
            ),
            merge_protected=lambda *_: True,
            perform=perform,
        )
        reads = host.native_reads[before:]
        assert result.selected and result.selected.issue_number == number
        assert sum("/issues?state=open" in x for x in reads) == 1
        history.append(
            (skill, number, len(reads), len(set(reads)), [op for op, _ in host.calls[writes:]])
        )

    def research(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        content = git("show", f"{initial}:src/sample.py", preserve=True)
        result = subprocess.check_output(
            [sys.executable, "-c", "import sys; exec(sys.stdin.read()); print(observe(7))"],
            input=content,
            text=True,
        ).strip()
        assert result == "8"
        assert (
            LeadWork(writer, selected)
            .research(
                f"Research: existing observe(7) returns {result}; observation must preserve 7."
            )
            .status
            == "observed"
        )

    wake("openspec-explore", research)
    proposal_files = dict(base_files, **proposal)
    proposal_tree = tree(proposal_files)

    refusal_observations: list[tuple[str, object]] = []

    def author(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        lead = LeadWork(writer, selected)
        bound = lead.activate(before=str(host.rows[0]["body"]), change="candidate")
        assert bound
        edits = tuple(NativeFileEdit(p, None, c) for p, c in proposal.items())
        missing_path = "openspec/changes/candidate/proposal.md"
        writes = len(host.calls)
        incomplete = LeadWork(writer, bound).persist_candidate(
            parent=initial,
            tree=proposal_tree,
            files=tuple(edit for edit in edits if edit.path != missing_path),
            message="Incomplete proposal",
            title="Observation",
            body="Refs #1",
        )
        assert incomplete.status == "held" and len(host.calls) == writes and host.ref() is None
        refusal_observations.append(("lead", asdict(incomplete)["observation"]))

        # A completed immutable commit remains a fact even if a later ref
        # execute and its actual readback both fail. Neither failure proves refusal.
        host.uncertain_ref = True
        uncertain = LeadWork(writer, bound).persist_candidate(
            parent=initial,
            tree=proposal_tree,
            files=edits,
            message="Unknown ref reply",
            title="Observation",
            body="Refs #1",
        )
        host.uncertain_ref = host.readback_unknown = False
        assert uncertain.status == "unknown" and uncertain.observation is None
        assert [operation for operation, _ in host.calls[writes:]] == [
            "create_commit",
            "create_branch",
        ]
        assert uncertain.completed_effects == (
            {"operation": "create_commit", "identity": host.calls[-1][1]["sha"]},
        )
        assert uncertain.failed_operation == "create_branch" and uncertain.error_kind == "transient"
        assert uncertain.readback_failure is not None
        assert str(uncertain.readback_failure["path"]).endswith("/branches?per_page=100&page=1")
        assert uncertain.readback_failure["response"] == {
            "status": 403,
            "headers": {"X-GitHub-Request-Id": "ref-readback"},
        }
        assert host.ref() is None
        writes = len(host.calls)

        # The exact tree already exists, but the candidate commit is genuinely
        # created by this request. A protected, explicit permission refusal at
        # ref creation cannot erase that observed earlier immutable effect.
        host.deny_ref = True
        denied = LeadWork(writer, bound).persist_candidate(
            parent=initial,
            tree=proposal_tree,
            files=edits,
            message="Ref refused candidate",
            title="Observation",
            body="Refs #1",
        )
        host.deny_ref = False
        assert denied.status != "observed" and host.ref() is None
        assert [operation for operation, _ in host.calls[writes:]] == [
            "create_commit",
            "create_branch",
        ]
        denied_commit = str(host.calls[-1][1]["sha"])
        assert git("rev-parse", f"{denied_commit}^{{tree}}") == proposal_tree
        assert denied.response is not None
        assert denied.response["body"] == "Resource not accessible by integration"
        assert denied.response["headers"] == {"x-github-request-id": "fixture-ref-denial"}
        refusal_observations.append(("primitive", asdict(denied)["observation"]))

        saved = LeadWork(writer, bound).persist_candidate(
            parent=initial,
            tree=proposal_tree,
            files=tuple(NativeFileEdit(p, None, c) for p, c in proposal.items()),
            message="Complete scoped proposal",
            title="Observation",
            body="Refs #1",
        )
        assert saved.status == "absent" and host.ref() == host.head and not host.linked
        # The existing later lost PR reply is not an independently attributable
        # definitive primitive refusal simply because no linked PR is visible.
        assert saved.response is not None and saved.response["status"] == 503
        assert saved.observation is None

    wake("openspec-change", author)
    proposal_head = host.head

    def relink(s: WorkSelection, w: NativeWorkWriter) -> None:
        path = "openspec/changes/candidate/proposal.md"
        actual = git("rev-parse", f"{proposal_head}:{path}")
        expected = "f" * 40
        desired = proposal[path] + "\n"
        intended = tree(dict(proposal_files, **{path: desired}))
        writes = len(host.calls)
        refused = LeadWork(w, s).persist_candidate(
            parent=proposal_head,
            tree=intended,
            files=(NativeFileEdit(path, expected, desired),),
            message="Corrected proposal",
            title="Observation",
            body="Refs #1",
        )
        assert refused.status == "held" and len(host.calls) == writes
        assert host.ref() == proposal_head
        observation = asdict(refused).get("observation")
        assert observation is not None
        assert observation["operation"] == "materialize_candidate"
        assert observation["predicate"] == "file_preimage"
        assert not observation["entered"]
        assert observation["request"]["parent"] == proposal_head
        assert observation["request"]["tree"] == intended
        assert observation["authority_data"]["observed"] == {
            "path": path,
            "leaf": ("blob", "100644", actual),
        }
        assert observation["request"]["files"] == (
            {
                "path": path,
                "expected_blob": expected,
                "intended_content_sha256": sha256(desired.encode()).hexdigest(),
            },
        )
        assert (
            LeadWork(w, s).link_existing_candidate(title="Observation", body="Refs #1").status
            == "observed"
        )

    wake("openspec-change", relink)
    assert host.head == proposal_head and host.link_attempts == 2

    def review_action(
        phase: Literal["semantic", "implementation"], verdict: Literal["PASS", "FINDINGS"] = "PASS"
    ) -> Callable[[WorkSelection, NativeWorkWriter], None]:
        def perform(selected: WorkSelection, writer: NativeWorkWriter) -> None:
            report = ReviewSource(
                0,
                "Controlled independent exact source assessment",
                "author-source",
                "independent-review-source",
                1,
                503,
                "candidate",
                initial,
                host.head,
                phase,
                verdict,
                findings=(
                    Finding(
                        "Return value",
                        "Preserve negatives",
                        "Negative behavior unproven",
                        "src/sample.py",
                        "Verify negative values too",
                        "implementation",
                    ),
                )
                if verdict == "FINDINGS"
                else (),
            )
            posted = persist_review(
                writer,
                selected,
                report,
                author_source="author-source",
                reviewer_source="independent-review-source",
            )
            assert posted.status == "observed" and isinstance(posted.identity, int)
            host.reviews += (replace(report, comment_id=posted.identity),)

        return perform

    wake("openspec-review", review_action("semantic"))
    red_files = dict(
        proposal_files, **{"tests/test_sample.py": files(review, "red")["tests/test_sample.py"]}
    )
    red_sha, red_tree = commit(host.head, red_files, "Test only: preserve observed value")

    def save(
        selected: WorkSelection,
        writer: NativeWorkWriter,
        sha: str,
        target: str,
        test_only: bool = False,
    ) -> None:
        assert (
            writer.save_candidate(
                selected, parent=host.head, tree=target, commit=sha, test_only=test_only
            ).status
            == "observed"
        )

    def save_red(s: WorkSelection, w: NativeWorkWriter) -> None:
        writes = len(host.calls)
        # Same correct commit and parent, deliberately incorrect requested tree.
        mismatch = w.save_candidate(
            s, parent=host.head, tree=proposal_tree, commit=red_sha, test_only=True
        )
        assert mismatch.status != "observed" and len(host.calls) == writes
        assert host.ref() == proposal_head
        refusal_observations.append(("save", asdict(mismatch)["observation"]))
        save(s, w, red_sha, red_tree, True)

    wake("implementation", save_red)

    # One shared caller-return contract across the three actual boundaries;
    # assert after all requests and the original safety/positive controls ran.
    assert [boundary for boundary, _ in refusal_observations] == ["lead", "primitive", "save"]
    lead_observation, primitive_observation, save_observation = [
        value for _, value in refusal_observations
    ]
    assert isinstance(lead_observation, dict), "Lead preflight missing exact refusal observation"
    assert lead_observation["operation"] == "persist_candidate"
    assert lead_observation["predicate"] == "candidate_context"
    assert lead_observation["entered"] is False
    assert lead_observation["request"]["parent"] == initial
    assert lead_observation["request"]["tree"] == proposal_tree
    assert (
        "openspec/changes/candidate/proposal.md"
        in lead_observation["authority_data"]["observed"]["missing_paths"]
    )

    assert isinstance(primitive_observation, dict), "primitive denial missing refusal observation"
    assert primitive_observation["operation"] == "create_branch"
    assert primitive_observation["predicate"]
    assert primitive_observation["entered"] is True
    assert primitive_observation["request"]["branch_name"] == "agent/candidate"
    refused_commit = primitive_observation["request"]["sha"]
    assert git("rev-parse", f"{refused_commit}^{{tree}}") == proposal_tree
    assert primitive_observation["authority_data"]["observed_ref"] is None
    assert primitive_observation["authority_data"]["completed_effects"] == (
        {"operation": "create_commit", "identity": refused_commit},
    )

    assert isinstance(save_observation, dict), "save preflight missing exact refusal observation"
    assert save_observation["operation"] == "save_candidate"
    assert save_observation["predicate"] == "candidate_commit_tree"
    assert save_observation["entered"] is False
    assert save_observation["request"]["parent"] == proposal_head
    assert save_observation["request"]["tree"] == proposal_tree
    assert save_observation["request"]["commit"] == red_sha
    assert save_observation["authority_data"]["observed"]["tree"] == red_tree

    def actual_quality(sha: str, expected: int) -> None:
        check = tmp_path / ("checkout-" + sha[:12])
        check.mkdir()
        for name in ("src/sample.py", "tests/test_sample.py"):
            target = check / name
            target.parent.mkdir(exist_ok=True)
            target.write_text(git("show", f"{sha}:{name}", preserve=True))
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "-q",
                "tests/test_sample.py",
            ],
            cwd=check,
            env=dict(os.environ, PYTHONPATH=str(check / "src"), PYTHONDONTWRITEBYTECODE="1"),
            capture_output=True,
            text=True,
        )
        print("actual local Quality", sha, run.returncode, run.stdout)
        assert run.returncode == expected
        if expected:
            assert "assert 8 == 7" in run.stdout
        host.quality = "pytest-failure" if expected else "pass"

    actual_quality(red_sha, 1)
    attempt = current_quality_attempt(
        host.reader(), base=initial, head=red_sha, branch="agent/candidate"
    )
    assert (
        attempt
        and attempt.outcome == "PYTEST_STEP_FAILURE"
        and attempt.checkout_revision == red_sha
    )

    green_files = dict(red_files, **{"src/sample.py": files(review, "green")["src/sample.py"]})
    green_sha, green_tree = commit(host.head, green_files, "Implement approved observation")
    wake("implementation", lambda s, w: save(s, w, green_sha, green_tree))
    actual_quality(green_sha, 0)
    wake("implementation-review", review_action("implementation", "FINDINGS"))
    finding = host.reviews[-1]

    def correct(s: WorkSelection, w: NativeWorkWriter) -> None:
        checked = subprocess.check_output(
            [sys.executable, "-c", "import sys; exec(sys.stdin.read()); assert observe(-7) == -7"],
            input=git("show", f"{host.head}:src/sample.py", preserve=True),
            text=True,
        )
        assert checked == ""
        source = CorrectionSource(
            0,
            "Same-head counterexample: negative values are returned unchanged.",
            finding.comment_id,
            1,
            503,
            "candidate",
            host.head,
            finding_keys=tuple(finding.blocking_keys),
            phase="implementation",
            disposition="counterevidence",
            author_source="author-source",
        )
        posted = persist_correction(w, s, source, author_source="author-source")
        assert posted.status == "observed" and isinstance(posted.identity, int)
        host.corrections = (replace(source, comment_id=posted.identity),)

    wake("implementation", correct)
    wake("implementation-review", review_action("implementation"))
    archived = files(delivery, "head")
    archive_files = {
        p: c for p, c in green_files.items() if not p.startswith("openspec/changes/candidate/")
    }
    archive_files.update(
        {
            p: c
            for p, c in archived.items()
            if p.startswith("openspec/") and p != "openspec/config.yaml"
        }
    )
    archive_sha, archive_tree = commit(host.head, archive_files, "Canonical archive")
    wake("implementation", lambda s, w: save(s, w, archive_sha, archive_tree))
    actual_quality(archive_sha, 0)
    wake("openspec-review", review_action("semantic"))
    wake("implementation-review", review_action("implementation"))

    def ready(s: WorkSelection, w: NativeWorkWriter) -> None:
        assert (
            w.ready_candidate(s, pr_number=503, head=host.head, base=initial).status == "observed"
        )

    wake("implementation", ready)
    host.mergeable = None
    wake("openspec-explore", lambda s, w: None, 3)
    host.mergeable = False
    wake("implementation", lambda s, w: None)
    assert not any(op == "merge_pull_request" for op, _ in host.calls)
    host.mergeable = True

    def merge(s: WorkSelection, w: NativeWorkWriter) -> None:
        assert w.merge_candidate(s, intended_tree=archive_tree).status == "observed"
        assert w.merge_candidate(s, intended_tree=archive_tree).status == "observed"

    wake("merge-pr", merge)
    assert (
        host.merge_sha
        and git("rev-parse", "refs/heads/main") == host.merge_sha
        and host.ref() is None
    )

    def close(s: WorkSelection, w: NativeWorkWriter) -> None:
        assert w.close_formal(s).status == "observed"

    wake("lifecycle-finalize", close)
    wake("openspec-explore", lambda s, w: None, 2)
    assert host.rows[0]["state"] == "closed" and host.rows[1]["state"] == "open"
    assert sum(op == "merge_pull_request" for op, _ in host.calls) == 1
    print("DAG", initial, proposal_head, red_sha, green_sha, archive_sha, host.merge_sha)
    print("actual native reads/writes", history)
    print(git("log", "--graph", "--oneline", "main"))
