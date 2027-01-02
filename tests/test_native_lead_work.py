"""Actual native lead caller: use no-egress native source and writer fixtures."""

from dataclasses import replace
from pathlib import Path

import pytest

from investment_strategy.native_lead_work import LeadWork, current_question
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, CurrentGovernance, Native
from tests.test_native_work_writer import NativeRepository

QUESTION = """## HUMAN_DECISION_REQUIRED
Question: Permit the additional external service cost?
Options: keep existing service; introduce service
Trade-off: operating cost
Recommendation: keep existing service
Response: choose one option using the exact question reference."""


class LeadRepository(NativeRepository):
    def evidence(
        self,
        row: Native,
        *,
        governance: CurrentGovernance | None = None,
        live_review: bool = True,
    ) -> CurrentEvidence:
        facts = super().evidence(row, governance=governance, live_review=live_review)
        return replace(facts, human_decision_clear=current_question(self, row).clear)

    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
        if path == "/issues/1/events?":
            return self.events
        return super().read_collection(path, identity)

    events: tuple[Native, ...] = ()


def test_manual_research_question_waits_without_repeating_and_independent_work_proceeds() -> None:
    repo = LeadRepository()
    first = manual_wake("wake", repo)
    assert first.selected and first.selected.issue_number == 1
    writer = NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized)
    lead = LeadWork(writer, first.selected)
    question = lead.question(QUESTION)
    assert question.status == "observed"
    assert len(repo.calls) == 1
    waiting = manual_wake("wake", repo)
    assert waiting.selected and waiting.selected.issue_number == 2
    assert lead.question(QUESTION).status == "observed"
    assert len(repo.calls) == 1
    comment = dict(repo.comments(1)[0])
    comment.update(id=102, body="Looks good, unrelated.", performed_via_github_app=None)
    repo.declarations[1] += (comment,)
    chosen = manual_wake("wake", repo).selected
    assert chosen and chosen.issue_number == 2
    comment = dict(
        comment,
        id=103,
        body=f"Human-Decision-For: issuecomment:{question.identity}\nKeep existing service.",
        created_at="2026-01-04T00:00:00Z",
        updated_at="2026-01-04T00:00:00Z",
    )
    repo.declarations[1] += (comment,)
    repo.rows[0]["labels"] = [{"name": "human:approved"}]
    repo.events = (
        {
            "id": 10,
            "event": "labeled",
            "actor": {"login": "royhsu-work"},
            "label": {"name": "human:approved"},
            "performed_via_github_app": None,
            "created_at": "2026-01-05T00:00:00Z",
        },
    )
    assert current_question(repo, repo.rows[0]).answer_id == 103
    chosen = manual_wake("wake", repo).selected
    assert chosen and chosen.issue_number == 1


def test_manual_no_change_closes_native_issue_and_no_pr() -> None:
    repo = LeadRepository()
    selected = manual_wake("wake", repo).selected
    assert selected
    lead = LeadWork(NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized), selected)
    result = lead.close("no-change: current canonical source proves already supported")
    assert result.status == "observed"
    assert repo.rows[0]["state"] == "closed"
    assert [op for op, _ in repo.calls] == ["add_comment_to_issue", "update_issue"]
    assert (
        lead.close("no-change: current canonical source proves already supported").status
        == "observed"
    )
    assert len(repo.calls) == 2


def test_actual_connector_reader_qualifies_current_human_wait_from_native_source() -> None:
    import json

    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader
    from investment_strategy.workflow_dispatch import CurrentEvidence
    from tests.test_native_current_work import REPO, REV

    repo = LeadRepository()
    selected = manual_wake("wake", repo).selected
    assert selected
    lead = LeadWork(NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized), selected)
    assert lead.question(QUESTION).status == "observed"
    root = f"https://api.github.com/repos/{REPO}"
    raw = f"https://github.com/{REPO}/blob/{REV}"
    source = {
        root: {"full_name": REPO, "default_branch": "main"},
        root + "/git/ref/heads/main": {"ref": "refs/heads/main", "object": {"sha": REV}},
        root + "/issues?state=open&sort=created&direction=asc&per_page=100&page=1": list(repo.rows),
        root + "/issues/1/comments?per_page=100&page=1": list(repo.comments(1)),
        root + "/issues/2/comments?per_page=100&page=1": [],
        raw + "/AGENTS.md": "Exact deployed governance",
        raw + "/agents/roles/lead.md": "Exact Lead",
        raw + "/.agents/skills/openspec-explore/SKILL.md": "Exact Explore",
    }
    reads = []

    def get(url: str) -> Native:
        reads.append(url)
        value: object
        if url == root + "/issues/1":
            value = repo.issue(1)
        elif url == root + "/issues/1/comments?per_page=100&page=1":
            value = list(repo.comments(1))
        elif url == root + "/issues/1/events?per_page=100&page=1":
            value = list(repo.events)
        else:
            value = source[url]
        return {
            "isError": False,
            "structuredContent": {
                "url": url,
                "content": value if isinstance(value, str) else json.dumps(value),
            },
        }

    def assess(row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        # The Lead assesses bounded admitted research scope, not Human approval.
        assert reader.repository == REPO
        return CurrentEvidence(True, f"issue:{row['number']}", None)

    policy_path = "openspec/specs/service/spec.md"
    source[raw + "/" + policy_path] = "External service cost remains a choice."

    def relevant(row: Native, question: Native, reader: ConnectorCurrentReader) -> bool | None:
        assert row["number"] == 1 and question["body"] == QUESTION
        policy = reader.read_source(reader.source_revision, policy_path)
        return policy != "External service retired by approved scope; no choice remains."

    reader = ConnectorCurrentReader(
        REPO, REV, get, assess, lambda _: False, question_applies=relevant
    )
    wake = manual_wake("manual", reader)
    assert wake.selected and wake.selected.issue_number == 2
    assert wake.skill_context == ("Exact Lead", "Exact Explore")
    assert (
        reads.count(root + "/issues?state=open&sort=created&direction=asc&per_page=100&page=1") == 1
    )
    unrelated_rev = "b" * 40
    unrelated_raw = f"https://github.com/{REPO}/blob/{unrelated_rev}"
    for key, value in list(source.items()):
        if key.startswith(raw):
            source[key.replace(raw, unrelated_raw, 1)] = value
    source[unrelated_raw + "/unrelated"] = "A different document changed."
    source[root + "/git/ref/heads/main"] = {
        "ref": "refs/heads/main",
        "object": {"sha": unrelated_rev},
    }
    unchanged_reader = ConnectorCurrentReader(
        REPO, unrelated_rev, get, assess, lambda _: False, question_applies=relevant
    )
    unrelated = manual_wake("manual", unchanged_reader).selected
    assert unrelated and unrelated.issue_number == 2
    # New observed canonical scope actually retires the service; the old
    # cost choice is obsolete, not answered and not an authority expansion.
    new_rev = "c" * 40
    new_raw = f"https://github.com/{REPO}/blob/{new_rev}"
    for key, value in list(source.items()):
        if key.startswith(unrelated_raw):
            source[key.replace(unrelated_raw, new_raw, 1)] = value
    source[new_raw + "/" + policy_path] = (
        "External service retired by approved scope; no choice remains."
    )
    source[root + "/git/ref/heads/main"] = {"ref": "refs/heads/main", "object": {"sha": new_rev}}
    new_question = QUESTION.replace(
        "Permit the additional external service cost?", "Approve retention extension?"
    )

    def changed_relevance(
        row: Native, question: Native, reader: ConnectorCurrentReader
    ) -> bool | None:
        assert row["number"] == 1
        if question["body"] == new_question:
            return True
        assert question["body"] == QUESTION
        return (
            reader.read_source(new_rev, policy_path)
            != "External service retired by approved scope; no choice remains."
        )

    updated = ConnectorCurrentReader(
        REPO, new_rev, get, assess, lambda _: False, question_applies=changed_relevance
    )
    released = manual_wake("manual", updated).selected
    assert released and released.issue_number == 1
    writer = NativeWorkWriter(updated, repo.execute, lambda *_: repo.authorized)
    next_question = LeadWork(writer, released).question(new_question)
    assert (
        next_question.status == "observed" and next_question.identity != repo.comments(1)[0]["id"]
    )
    old_answer = dict(
        repo.comments(1)[0],
        id=103,
        body="Human-Decision-For: issuecomment:101\nKeep existing service.",
        performed_via_github_app=None,
        created_at="2026-01-04T00:00:00Z",
        updated_at="2026-01-04T00:00:00Z",
    )
    repo.declarations[1] += (old_answer,)
    repo.rows[0]["labels"] = [{"name": "human:approved"}]
    repo.events = (
        {
            "id": 10,
            "event": "labeled",
            "actor": {"login": "royhsu-work"},
            "label": {"name": "human:approved"},
            "performed_via_github_app": None,
            "created_at": "2026-01-05T00:00:00Z",
        },
    )
    still_waiting = manual_wake("manual", updated).selected
    assert still_waiting and still_waiting.issue_number == 2
    answer = dict(
        old_answer,
        id=104,
        body=(
            f"Human-Decision-For: issuecomment:{next_question.identity}\nRetain existing duration."
        ),
        created_at="2026-01-06T00:00:00Z",
        updated_at="2026-01-06T00:00:00Z",
    )
    repo.declarations[1] += (answer,)
    repo.events += (dict(repo.events[0], id=11, created_at="2026-01-07T00:00:00Z"),)
    resumed = manual_wake("manual", updated).selected
    assert resumed and resumed.issue_number == 1


@pytest.mark.parametrize("partial", [False, True])
def test_complete_same_issue_native_authoring_candidate_and_current_phase(
    tmp_path: Path, partial: bool
) -> None:
    import base64
    import json
    from hashlib import sha1
    from shutil import which
    from subprocess import check_output
    from urllib.parse import urlsplit

    from investment_strategy.native_lead_work import complete_change_paths
    from investment_strategy.scheduled_agent_effects import NativeFileEdit
    from investment_strategy.scheduled_agent_work_mode_wake import (
        ConnectorCurrentReader,
        run_normal_wake,
    )
    from investment_strategy.workflow_dispatch import (
        CurrentEvidence,
        WakeResult,
        parse_issue_change,
    )
    from tests.test_native_current_work import REPO, issue
    from tests.test_native_work_writer import CandidateRepository

    fixture = json.loads((Path(__file__).parent / "fixtures/native_lead_git.json").read_text())
    base, head = fixture["base"], fixture["head"]
    changed = {p: c for p, c in head["files"].items() if p not in base["files"]}
    assert len(changed) == 4
    # Fixed concrete new-capability semantic case (not a second schema parser).
    assert changed["openspec/changes/candidate/specs/sample/spec.md"].startswith(
        "## Purpose\nExpose the observed current value without writing progress metadata."
    )

    # Create genuine local Git objects for the complete and staged paths. The
    # native I/O seam independently verifies each requested tree and parent.
    executable = which("git")
    assert executable is not None

    def git(*args: str) -> str:
        return check_output(  # noqa: S603 - fixed executable, isolated fixture
            [executable, "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-q")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "user.name", "Fixture")

    def snapshot(files: dict[str, str], message: str) -> dict:
        for name, content in files.items():
            destination = tmp_path / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content)
        git("add", ".")
        git("commit", "-qm", message)
        sha = git("rev-parse", "HEAD")
        tree = git("rev-parse", "HEAD^{tree}")
        rows = []
        for entry in git("ls-tree", "-r", "HEAD").splitlines():
            identity, path = entry.split("\t")
            mode, kind, blob = identity.split()
            rows.append({"path": path, "mode": mode, "type": kind, "sha": blob})
        return {"sha": sha, "tree": tree, "rows": rows, "files": files.copy(), "message": message}

    original_head = head
    base = snapshot(base["files"], "Base")
    prefix = "openspec/changes/candidate/"
    groups = (
        [
            {prefix + "proposal.md": changed[prefix + "proposal.md"]},
            {
                path: content
                for path, content in changed.items()
                if path.endswith(("spec.md", "design.md"))
            },
            {prefix + "tasks.md": changed[prefix + "tasks.md"]},
        ]
        if partial
        else [changed]
    )
    revisions = [base]
    for index, group in enumerate(groups):
        stage = snapshot(revisions[-1]["files"] | group, f"Authoring stage {index + 1}")
        stage["parent"] = revisions[-1]["sha"]
        revisions.append(stage)
    head = revisions[-1]
    base_sha, head_sha = base["sha"], head["sha"]
    assert head["tree"] == original_head["tree"]
    by_sha = {stage["sha"]: stage for stage in revisions}

    class Host(CandidateRepository):
        def __init__(self) -> None:
            super().__init__()
            self.gov = replace(self.gov, revision=base_sha, source_revision=base_sha)
            self.blobs: dict[str, str] = {}
            self.trees_created = {base["tree"]}
            self.commits_created = {base_sha}
            self.phase = "pending"
            self.pr_missing = True
            self.rows = (issue(1), issue(2))

        def read_object(self, path: str) -> Native:
            if path.startswith("/compare/"):
                origin, descendant = path.removeprefix("/compare/").split("...")
                common = git("merge-base", origin, descendant)
                return {
                    "base_commit": {"sha": origin},
                    "merge_base_commit": {"sha": common},
                    "status": "ahead" if common == origin else "diverged",
                    "behind_by": int(git("rev-list", "--count", f"{descendant}..{origin}")),
                }
            if path.startswith("/git/commits/"):
                sha = path.rsplit("/", 1)[1]
                if sha in self.commits_created:
                    item = by_sha[sha]
                    return {
                        "sha": sha,
                        "tree": {"sha": item["tree"]},
                        "parents": [{"sha": item["parent"]}] if "parent" in item else [],
                        "message": item["message"],
                    }
            for item in revisions:
                if path == f"/git/trees/{item['tree']}?recursive=1" and (
                    item["tree"] in self.trees_created
                ):
                    return {"sha": item["tree"], "truncated": False, "tree": item["rows"]}
            if path.startswith("/git/blobs/"):
                blob = path.split("/")[-1]
                if blob in self.blobs:
                    return {
                        "sha": blob,
                        "encoding": "base64",
                        "content": base64.b64encode(self.blobs[blob].encode()).decode(),
                    }
            if path == "/git/ref/heads/agent/candidate" and self.branch:
                return {
                    "ref": "refs/heads/agent/candidate",
                    "object": {"type": "commit", "sha": self.branch},
                }
            if path.startswith("/actions/workflows/openspec-validate.yml/runs?"):
                return {
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "id": 90,
                            "run_attempt": 1,
                            "event": "pull_request",
                            "head_sha": head_sha,
                            "head_branch": "agent/candidate",
                        }
                    ],
                }
            if path == "/actions/runs/90/attempts/1":
                return {
                    "id": 90,
                    "run_attempt": 1,
                    "path": ".github/workflows/openspec-validate.yml",
                    "event": "pull_request",
                    "head_sha": head_sha,
                    "head_branch": "agent/candidate",
                    "repository": {"full_name": REPO},
                    "head_repository": {"full_name": REPO},
                    "status": "in_progress" if self.phase == "pending" else "completed",
                    "conclusion": None
                    if self.phase == "pending"
                    else "failure"
                    if self.phase in ("strict-fail", "failed-wrong-checkout")
                    else "success",
                }
            if path.startswith("/actions/runs/90/attempts/1/jobs?"):
                steps = (
                    "Checkout validation target",
                    "Verify exact checkout revision",
                    "Run actions/setup-node@v4",
                    "Install qualified OpenSpec baseline",
                    "Show OpenSpec version",
                    "Qualify executable compatibility",
                    "Show active changes",
                    "Validate all OpenSpec artifacts",
                )
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": 91,
                            "run_id": 90,
                            "run_attempt": 1,
                            "head_sha": head_sha,
                            "name": "validate",
                            "status": "completed",
                            "conclusion": "failure"
                            if self.phase in ("strict-fail", "failed-wrong-checkout")
                            else "success",
                            "steps": [
                                {
                                    "name": s,
                                    "status": "completed",
                                    "conclusion": "failure"
                                    if s == steps[-1]
                                    and self.phase in ("strict-fail", "failed-wrong-checkout")
                                    else "success",
                                }
                                for s in steps
                            ],
                        }
                    ],
                }
            return super().read_object(path)

        def execute(self, operation: str, args: dict[str, object]) -> Native:
            if operation == "create_blob":
                content = str(args["content"])
                blob = sha1(
                    f"blob {len(content.encode())}\0".encode() + content.encode(),
                    usedforsecurity=False,
                ).hexdigest()
                assert content in changed.values()
                self.blobs[blob] = content
                sha = blob
            elif operation == "create_tree":
                before = next(item for item in revisions if item["tree"] == args["base_tree_sha"])
                target = next(item for item in revisions if item.get("parent") == before["sha"])
                elements = args["tree_elements"]
                assert isinstance(elements, list)
                for element in elements:
                    content = element.get("content")
                    if isinstance(content, str):
                        assert content == changed[element["path"]] and "sha" not in element
                        assert element["type"] == "blob" and element["mode"] == "100644"
                        raw = content.encode()
                        digest = sha1(
                            f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False
                        ).hexdigest()
                        self.blobs[digest] = content
                assert set(changed) & set(target["files"]) == {
                    row["path"] for row in target["rows"] if row["sha"] in self.blobs
                }
                self.trees_created.add(target["tree"])
                sha = target["tree"]
            elif operation == "create_commit":
                target = next(
                    item for item in revisions if item.get("parent") == args["parent_sha"]
                )
                assert args["tree_sha"] == target["tree"]
                assert args["message"] == target["message"]
                sha = target["sha"]
                self.commits_created.add(sha)
            else:
                if operation == "create_pull_request" and self.pr_missing:
                    self.pr_missing = False
                    self.calls.append((operation, args))
                    return {"isError": True, "status": 503}
                result = super().execute(operation, args)
                if operation == "create_pull_request":
                    assert self.pr
                    self.pr["base"]["sha"] = base_sha  # type: ignore[index]
                return result
            self.calls.append((operation, args))
            return {"isError": False, "structuredContent": {"sha": sha}}

    host = Host()
    root = f"https://api.github.com/repos/{REPO}"
    source_root = f"https://github.com/{REPO}/blob/"
    research = (
        "Research: actual existing scope needs deterministic observation; evidence current source."
    )

    native_reads: list[str] = []

    def get(url: str) -> Native:
        native_reads.append(url)
        value: object
        try:
            if url.startswith(source_root):
                revision, path = url.removeprefix(source_root).split("/", 1)
                if path == "AGENTS.md":
                    value = "Exact current governance."
                elif path.startswith("agents/roles/") or (
                    path.startswith(".agents/skills/openspec-") and path.endswith("/SKILL.md")
                ):
                    value = "Actual role or skill."
                else:
                    value = by_sha[revision]["files"][path]
            elif url == root:
                value = {"full_name": REPO, "default_branch": "main"}
            else:
                path = url.removeprefix(root)
                if path == "/git/ref/heads/main":
                    value = {"ref": "refs/heads/main", "object": {"sha": base_sha}}
                elif path.startswith("/issues?"):
                    value = list(host.rows)
                elif path.startswith("/issues/") and "/comments?" in path:
                    value = list(host.comments(int(urlsplit(path).path.split("/")[2])))
                elif path in ("/issues/1", "/issues/2"):
                    value = host.issue(int(path[-1]))
                elif path.startswith("/pulls?") or path.startswith("/branches?"):
                    value = list(
                        host.read_collection(path.removesuffix("per_page=100&page=1"), "number")
                    )
                elif path == "/actions/jobs/91/logs":
                    checkout = head_sha if host.phase in ("pass", "strict-fail") else "0" * 40
                    value = (
                        f"validation_target_repository={REPO}\nvalidation_target_sha={head_sha}\n"
                        f"validator_checkout_head={checkout}\n"
                        "Run openspec validate --all --strict --json --no-interactive\n"
                        + (
                            '{"totals":{"passed":0,"failed":1}}'
                            if host.phase in ("strict-fail", "failed-wrong-checkout")
                            else '{"totals":{"passed":1,"failed":0}}'
                        )
                    )
                else:
                    value = host.read_object(path)
            return {
                "isError": False,
                "structuredContent": {
                    "url": url,
                    "content": value if isinstance(value, str) else json.dumps(value),
                },
            }
        except (KeyError, ValueError):
            return {"isError": True, "status": 404}

    def assess(row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        number = int(str(row["number"]))
        available = any(item["body"] == research for item in reader.comments(number))
        complete = (
            host.pr is not None
            and number == 1
            and complete_change_paths(
                {p: reader.read_source(head_sha, p) for p in changed}, "candidate"
            )
        )
        return CurrentEvidence(
            True,
            f"issue:{number}",
            parse_issue_change(str(row["body"])),
            research_adequate=available,
            proposal_complete=complete,
        )

    reader = ConnectorCurrentReader(REPO, base_sha, get, assess, lambda _: False)
    selection = manual_wake("manual", reader).selected
    assert selection and selection.issue_number == 1 and selection.skill == "openspec-explore"
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: host.authorized, ref_update_protected=lambda *_: True
    )
    assert LeadWork(writer, selection).research(research).status == "observed"
    selection = manual_wake("manual", reader).selected
    assert selection and selection.issue_number == 1 and selection.skill == "openspec-change"
    bound = LeadWork(writer, selection).activate(
        before=str(host.rows[0]["body"]), change="candidate"
    )
    assert bound and bound.issue_number == 1 and bound.change == "candidate"
    lead = LeadWork(writer, bound)

    def persist_stage(index: int, lead: LeadWork, *, expected_pinned_reads: int) -> None:
        before, target = revisions[index : index + 2]
        files = tuple(NativeFileEdit(p, None, c) for p, c in groups[index].items())
        if partial and index == 1:
            assert lead.link_existing_candidate(title="Candidate", body="Refs #1").status == "held"
            assert host.pr is None
            host.authorized = False
            denied = lead.persist_candidate(
                operation="feature",
                parent=before["sha"],
                tree=target["tree"],
                files=files,
                message=target["message"],
                title="Candidate",
                body="Refs #1",
            )
            assert denied.status == "held" and host.branch == before["sha"]
            host.authorized = True
        reads_before_save = len(native_reads)
        result = lead.persist_candidate(
            operation="feature",
            parent=before["sha"],
            tree=target["tree"],
            files=files,
            message=target["message"],
            title="Candidate",
            body="Refs #1",
        )
        # A direct public save owns its exact read scope; a save reached from
        # the already-pinned outer wake reuses that exact source observation.
        # All mutable boundary checks remain independent.
        save_reads = native_reads[reads_before_save:]
        assert sum(url.endswith("/AGENTS.md") for url in save_reads) == expected_pinned_reads
        assert host.branch == target["sha"]
        if index < len(groups) - 1:
            assert result.status == "observed" and result.identity == target["sha"]
            assert host.pr is None
        else:
            assert result.status == "absent" and host.pr is None

    persist_stage(0, lead, expected_pinned_reads=1)
    if partial:
        performed = 0

        def continue_authoring(wake: WakeResult, current_writer: NativeWorkWriter) -> None:
            nonlocal performed
            performed += 1
            resumed = wake.selected
            assert resumed and resumed.head == revisions[1]["sha"] and resumed.issue_number == 1
            current_lead = LeadWork(current_writer, resumed)
            persist_stage(1, current_lead, expected_pinned_reads=0)
            # No second chooser, no new writer, no new selected responsibility.
            persist_stage(2, current_lead, expected_pinned_reads=0)

        reads_before = len(native_reads)
        run_normal_wake(
            "manual",
            source_revision=base_sha,
            get=get,
            execute=host.execute,
            qualify=assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: host.authorized,
            ref_update_protected=lambda _, branch, prior: (
                branch == "agent/candidate" and prior == host.branch
            ),
            perform=continue_authoring,
        )
        assert performed == 1
        wake_reads = native_reads[reads_before:]
        assert sum(url.endswith("/AGENTS.md") for url in wake_reads) == 1
        assert sum("/issues?state=open" in url for url in wake_reads) == 1
    resumed = manual_wake("manual", reader).selected
    assert resumed and resumed.issue_number == 1 and resumed.head == head_sha
    assert (
        LeadWork(writer, resumed).link_existing_candidate(title="Candidate", body="Refs #1").status
        == "observed"
    )
    assert host.pr
    assert [op for op, _ in host.calls if op != "create_blob"] == [
        "add_comment_to_issue",
        "update_issue",
        "create_tree",
        "create_commit",
        "create_branch",
        *(["create_tree", "create_commit", "update_ref"] * 2 if partial else []),
        "create_pull_request",
        "create_pull_request",
    ]
    pending = manual_wake("manual", reader).selected
    assert pending and pending.issue_number == 2
    host.phase = "wrong-checkout"
    wrong = manual_wake("manual", reader).selected
    assert wrong and wrong.issue_number == 2
    host.phase = "failed-wrong-checkout"
    wrong_failure = manual_wake("manual", reader).selected
    assert wrong_failure and wrong_failure.issue_number == 2
    host.phase = "strict-fail"
    correction = manual_wake("manual", reader).selected
    assert correction and correction.issue_number == 1 and correction.skill == "openspec-change"
    assert correction.head == head_sha
    host.phase = "pass"
    review = manual_wake("manual", reader).selected
    assert review and review.issue_number == 1 and review.skill == "openspec-review"
    assert review.head == head_sha

    # A semantic assessor claiming PASS without actual independently authored
    # native evidence must not turn a mechanical Strict success into acceptance.
    def unqualified(row: Native, actual_reader: ConnectorCurrentReader) -> CurrentEvidence:
        return replace(assess(row, actual_reader), semantic_review_pass=True)

    untrusted = ConnectorCurrentReader(REPO, base_sha, get, unqualified, lambda _: False)
    selected = manual_wake("manual", untrusted).selected
    assert selected and selected.skill == "openspec-review"
    print(
        f"authoring cost partial={partial}: native logical reads={len(native_reads)}, "
        f"writes={len(host.calls)}"
    )


def test_required_tracker_is_same_source_and_ambiguous_duplicate_does_not_write() -> None:
    from tests.test_native_work_writer import NativeRepository

    repo = NativeRepository()
    selected = manual_wake("wake", repo).selected
    assert selected
    lead = LeadWork(NativeWorkWriter(repo, repo.execute, lambda *_: repo.authorized), selected)
    # Optional suggestion lacks an approved separate source, and cannot create work.
    assert lead.required_tracker(title="Maybe later", body="Optional non-goal").status == "held"
    assert not repo.calls
    decision = lead.research(
        "Required-Defer: separate audit\nAffected-Dependents: none\nPrerequisites: none"
    )
    assert isinstance(decision.identity, int)
    body = f"Change: unset\nSource: #1\nDefer-Decision: issuecomment:{decision.identity}"
    created = lead.required_tracker(title="Required audit", body=body)
    assert created.status == "observed" and created.identity == 3
    assert lead.required_tracker(title="Renamed", body=body).identity == 3
    duplicate = dict(repo.rows[-1])
    duplicate.update(number=4, url=str(duplicate["url"]).replace("/3", "/4"))
    repo.rows = (*repo.rows, duplicate)
    assert lead.required_tracker(title="Required audit", body=body).status == "unknown"
    assert [op for op, _ in repo.calls] == ["add_comment_to_issue", "create_issue"]
