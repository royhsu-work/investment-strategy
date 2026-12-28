"""Public manual reader/chooser/writer with no-egress native response fixtures.

All candidate source IDs and tree entries derive from real local Git objects.
CI and independently resolved host source records below are controlled stand-ins
for the hosted services, not actual native review or gate evidence.
"""

import json
from dataclasses import replace
from hashlib import sha1
from pathlib import Path
from urllib.parse import urlsplit

from investment_strategy.native_review_work import (
    CorrectionSource,
    Finding,
    ReviewSource,
    current_quality_attempt,
    persist_correction,
    persist_review,
)
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader, manual_wake
from investment_strategy.workflow_dispatch import CurrentEvidence, Native
from tests.test_native_current_work import REPO, issue, native_pr
from tests.test_native_work_writer import NativeRepository


class Host(NativeRepository):
    def __init__(self) -> None:
        super().__init__()
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/native_review_git.json").read_text()
        )
        self.data = fixture["commits"]
        self.blobs = fixture["blobs"]
        self.base = self.data["base"]["sha"]
        self.change = self.data["head"]["sha"]
        self.head = self.change
        self.rows = (issue(1, "candidate"), issue(2))
        self.strict = "pass"
        self.quality = "pass"
        self.draft = False
        self.reviews: tuple[ReviewSource, ...] = ()
        self.corrections: tuple[CorrectionSource, ...] = ()
        self.root = f"https://api.github.com/repos/{REPO}"
        self.src = f"https://github.com/{REPO}/blob/"
        self.native_reads: list[str] = []

    def read_native(self, path: str) -> object:
        if path == "":
            return {"full_name": REPO, "default_branch": "main"}
        if path == "/git/ref/heads/main":
            return {"ref": "refs/heads/main", "object": {"sha": self.base}}
        if path == "/git/ref/heads/agent/candidate":
            return {
                "ref": "refs/heads/agent/candidate",
                "object": {"sha": self.head, "type": "commit"},
            }
        if path.startswith("/issues?"):
            return list(self.rows)
        if path.startswith("/issues/") and "/comments?" in path:
            return list(self.comments(int(urlsplit(path).path.split("/")[2])))
        if path in ("/issues/1", "/issues/2"):
            return self.issue(int(path[-1]))
        if path.startswith("/pulls?"):
            return [{"number": 503}]
        if path == "/pulls/503":
            pr = dict(native_pr(503, 1, "candidate"))
            pr["head"] = {"ref": "agent/candidate", "sha": self.head, "repo": {"full_name": REPO}}
            pr["base"] = {"ref": "main", "sha": self.base, "repo": {"full_name": REPO}}
            pr["draft"] = self.draft
            pr["mergeable"] = True
            return pr
        if path.startswith("/compare/"):
            left, right = path.removeprefix("/compare/").split("...")
            # The fixture stores genuine Git DAG parents. Supply the new
            # public native ancestry observation, not a raw PR base shortcut.
            parents = {
                entry["sha"]: [p["sha"] for p in entry["parents"]] for entry in self.data.values()
            }

            def ancestors(sha: str) -> set[str]:
                pending = [sha]
                seen: set[str] = set()
                while pending:
                    item = pending.pop()
                    if item not in seen:
                        seen.add(item)
                        pending.extend(parents[item])
                return seen

            before, after = ancestors(left), ancestors(right)
            shared = before & after
            common = [
                sha
                for sha in shared
                if not any(sha != other and sha in ancestors(other) for other in shared)
            ]
            if len(common) != 1:
                raise ValueError("fixture ancestry is not unique")
            return {
                "base_commit": {"sha": left},
                "merge_base_commit": {"sha": common[0]},
                "status": "identical"
                if left == right
                else "ahead"
                if left in after
                else "behind"
                if right in before
                else "diverged",
                "behind_by": len(before - after),
                "ahead_by": len(after - before),
            }
        for value in self.data.values():
            if path == "/git/commits/" + value["sha"]:
                return {
                    "sha": value["sha"],
                    "tree": {"sha": value["tree"]},
                    "parents": value["parents"],
                }
            if path == "/git/trees/" + value["tree"] + "?recursive=1":
                return {"sha": value["tree"], "truncated": False, "tree": value["rows"]}
        if path.startswith("/actions/workflows/"):
            run = 90 if "openspec-validate" in path else 100
            return {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "id": run,
                        "run_attempt": 1,
                        "event": "push",
                        "head_sha": self.head,
                        "head_branch": "agent/candidate",
                    }
                ],
            }
        for run, kind, phase in (
            (90, "openspec-validate", self.strict),
            (100, "quality", self.quality),
        ):
            if path == f"/actions/runs/{run}/attempts/1":
                return {
                    "id": run,
                    "run_attempt": 1,
                    "path": f".github/workflows/{kind}.yml",
                    "event": "push",
                    "head_sha": self.head,
                    "head_branch": "agent/candidate",
                    "repository": {"full_name": REPO},
                    "head_repository": {"full_name": REPO},
                    "status": "in_progress" if phase == "pending" else "completed",
                    "conclusion": None
                    if phase == "pending"
                    else "failure"
                    if phase == "pytest-failure"
                    else "success",
                }
            if path.startswith(f"/actions/runs/{run}/attempts/1/jobs"):
                names = (
                    (
                        "Checkout validation target",
                        "Verify exact checkout revision",
                        "Run actions/setup-node@v4",
                        "Install qualified OpenSpec baseline",
                        "Show OpenSpec version",
                        "Qualify executable compatibility",
                        "Show active changes",
                        "Validate all OpenSpec artifacts",
                    )
                    if run == 90
                    else (
                        "Set up job",
                        "Run actions/checkout@v4",
                        "Prove exact quality checkout",
                        "Run astral-sh/setup-uv@v6",
                        "Run actions/setup-python@v5",
                        "Ruff lint",
                        "Ruff format check",
                        "Mypy",
                        "Run tests",
                    )
                )
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": run + 1,
                            "run_id": run,
                            "run_attempt": 1,
                            "head_sha": self.head,
                            "name": "validate" if run == 90 else "quality",
                            "status": "completed",
                            "conclusion": "failure" if phase == "pytest-failure" else "success",
                            "steps": [
                                {
                                    "name": name,
                                    "status": "completed",
                                    "number": i,
                                    "conclusion": "failure"
                                    if phase == "pytest-failure" and name == "Run tests"
                                    else "success",
                                }
                                for i, name in enumerate(names, 1)
                            ],
                        }
                    ],
                }
        if path == "/actions/jobs/91/logs":
            checkout = self.head if self.strict == "pass" else "0" * 40
            return (
                f"validation_target_repository={REPO}\nvalidation_target_sha={self.head}\n"
                f"validator_checkout_head={checkout}\n"
                "Run openspec validate --all --strict --json --no-interactive\n"
                '{"totals":{"passed":1,"failed":0}}'
            )
        if path == "/actions/jobs/101/logs":
            checkout = self.head if self.quality in ("pass", "pytest-failure") else "0" * 40
            lines = [
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={REPO}",
                f"quality_target_sha={self.head}",
                f"quality_checkout_sha={checkout}",
                f"quality_definition_sha={self.head}",
                "quality_run_id=100",
                "quality_run_attempt=1",
                "##[group]Run astral-sh/setup-uv@v6",
            ]
            return "\n".join("2026-01-01T00:00:00Z " + line for line in lines)
        if path.startswith("/contents/.github/workflows/quality.yml?ref="):
            raw = self.blobs[self.data["base"]["files"][".github/workflows/quality.yml"]].encode()
            sha = sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()
            return {"path": ".github/workflows/quality.yml", "type": "file", "sha": sha}
        raise KeyError(path)

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "update_ref":
            assert args["force"] is False and args["expected_sha"] == self.head
            assert args["branch_name"] == "agent/candidate"
            self.head = str(args["sha"])
            self.calls.append((operation, args))
            return {"isError": False}
        if operation == "mark_pull_request_ready_for_review":
            assert args["pr_number"] == 503
            self.draft = False
            self.calls.append((operation, args))
            return {"isError": False}
        return super().execute(operation, args)

    def get(self, url: str) -> Native:
        self.native_reads.append(url)
        try:
            value: object
            if url.startswith(self.src):
                revision, path = url.removeprefix(self.src).split("/", 1)
                if (
                    path == "agents/AGENTS.md"
                    or path.startswith(("agents/roles/", "agents/skills/"))
                    and path.endswith("SKILL.md")
                ):
                    value = "Current exact source"
                elif path.startswith("agents/roles/"):
                    value = "Current exact role"
                else:
                    value = self.blobs[
                        next(x["files"][path] for x in self.data.values() if x["sha"] == revision)
                    ]
            else:
                value = self.read_native(url.removeprefix(self.root))
            return {
                "isError": False,
                "structuredContent": {
                    "url": url,
                    "content": value if isinstance(value, str) else json.dumps(value),
                },
            }
        except (KeyError, ValueError, StopIteration):
            return {"isError": True, "status": 404}

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        number = row["number"]
        if number == 2:
            return CurrentEvidence(True, "issue:2", None)
        # The controlled semantic assessor consults actual currently linked
        # candidate artifacts. This fixture knows the three simple, independently
        # exercised implementations that preserve the observed value, not the
        # checkbox status. The real host assesses arbitrary approved criteria.
        pr = reader.read_object("/pulls/503")
        native_head = pr["head"]
        assert isinstance(native_head, dict)
        head = native_head["sha"]
        assert isinstance(head, str)
        tasks = reader.read_source(head, "openspec/changes/candidate/tasks.md")
        commit = reader.read_object(f"/git/commits/{head}")
        tree = commit["tree"]
        assert isinstance(tree, dict)
        inventory = reader.read_object(f"/git/trees/{tree['sha']}?recursive=1")
        assert inventory["truncated"] is False and isinstance(inventory["tree"], list)
        paths = {entry["path"] for entry in inventory["tree"]}
        source = reader.read_source(head, "src/sample.py") if "src/sample.py" in paths else ""
        complete = "Return the observed value without changing it." in tasks and source in (
            "def observe(value):\n    return value\n",
            "def observe(value):\n    result = value\n    return result\n",
            "def observe(value: int) -> int:\n    return value\n",
        )
        return CurrentEvidence(
            True,
            "issue:1",
            "candidate",
            research_adequate=True,
            proposal_complete=True,
            implementation_complete=complete,
            merge_authorized=True,
        )

    def source(
        self, row: Native, reader: ConnectorCurrentReader
    ) -> tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]:
        return self.reviews, self.corrections

    def reader(self) -> ConnectorCurrentReader:
        return ConnectorCurrentReader(
            REPO, self.base, self.get, self.assess, lambda _: False, review_sources=self.source
        )


def test_native_review_and_same_head_correction_then_fresh_exact_review() -> None:
    host = Host()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader,
        host.execute,
        lambda *_: host.authorized,
        ref_update_protected=lambda *args: args[2] == host.head,
    )

    # Actual same account for all native writes; separate sources are provided
    # by the fixture's trusted host, not inferred from login.
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "openspec-review"
    report = ReviewSource(
        0,
        "Independent reverse/forward trace: full approved meaning.",
        "author-execution",
        "independent-review-execution",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    forged = replace(report, reviewer_source=report.author_source)
    assert (
        persist_review(
            writer,
            selected,
            forged,
            author_source="author-execution",
            reviewer_source="independent-review-execution",
        ).status
        == "held"
    )
    posted = persist_review(
        writer,
        selected,
        report,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert posted.status == "observed" and isinstance(posted.identity, int)
    # A connector comment alone does not prove review independence.
    assert manual_wake("manual", reader).selected == selected
    host.reviews = (replace(report, comment_id=posted.identity),)
    implementation = manual_wake("manual", reader).selected
    assert implementation and implementation.skill == "implementation"

    # Real local Git checkbox+implementation head; unchanged meaning remains
    # independently approved, but actual exact Quality remains separately required.
    saved = writer.save_candidate(
        implementation,
        parent=host.head,
        tree=host.data["checked"]["tree"],
        commit=host.data["checked"]["sha"],
    )
    assert saved.status == "observed" and host.head == host.data["checked"]["sha"]
    host.quality = "pending"
    other = manual_wake("manual", reader).selected
    assert other and other.issue_number == 2
    host.quality = "wrong-checkout"
    other = manual_wake("manual", reader).selected
    assert other and other.issue_number == 2
    host.quality = "pass"
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation-review"
    finding = replace(
        report,
        revision=host.head,
        phase="implementation",
        verdict="FINDINGS",
        findings=(
            Finding(
                "Return value",
                "Preserve negative value",
                "Not proven for negatives",
                "src/sample.py",
                "Prove negative counterexample",
                "implementation",
            ),
        ),
        evidence="Actual behavior concern.",
    )
    posted = persist_review(
        writer,
        selected,
        finding,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert posted.status == "observed" and isinstance(posted.identity, int)
    finding = replace(finding, comment_id=posted.identity)
    host.reviews += (finding,)
    correction = manual_wake("manual", reader).selected
    assert correction and correction.skill == "implementation"
    counter = CorrectionSource(
        0,
        "Exact same-head counterexample and verification evidence.",
        finding.comment_id,
        1,
        503,
        "candidate",
        host.head,
        finding_keys=tuple(finding.blocking_keys),
        phase="implementation",
        disposition="counterevidence",
        author_source="author-execution",
    )
    writes_before = len(host.calls)
    posted = persist_correction(writer, correction, counter, author_source="author-execution")
    assert posted.status == "observed" and isinstance(posted.identity, int)
    host.corrections = (replace(counter, comment_id=posted.identity),)
    rereview = manual_wake("manual", reader).selected
    assert rereview and rereview.skill == "implementation-review"
    assert [op for op, _ in host.calls[writes_before:]] == ["add_comment_to_issue"]
    clean = replace(
        finding,
        comment_id=0,
        verdict="PASS",
        findings=(),
        evidence="Independent exact re-review of evidence.",
    )
    posted = persist_review(
        writer,
        rereview,
        clean,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert posted.status == "observed" and isinstance(posted.identity, int)
    host.reviews += (replace(clean, comment_id=posted.identity),)
    merge = manual_wake("manual", reader).selected
    assert merge and merge.skill == "merge-pr"

    # Real Draft/Ready is a native consequence, not a formal result.
    host.draft = True
    ready = manual_wake("manual", reader).selected
    assert ready and ready.skill == "implementation"
    assert (
        writer.ready_candidate(ready, pr_number=503, head=host.head, base=host.base).status
        == "observed"
    )
    merge = manual_wake("manual", reader).selected
    assert merge and merge.skill == "merge-pr"

    # A subsequent current finding can need a real content correction.
    selected = replace(rereview, head=host.head)
    again = replace(finding, comment_id=0, evidence="New independent counterexample")
    posted = persist_review(
        writer,
        selected,
        again,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert posted.status == "observed" and isinstance(posted.identity, int)
    host.reviews += (replace(again, comment_id=posted.identity),)
    correction = manual_wake("manual", reader).selected
    assert correction and correction.skill == "implementation"
    saved = writer.save_candidate(
        correction,
        parent=host.head,
        tree=host.data["fixed"]["tree"],
        commit=host.data["fixed"]["sha"],
    )
    assert saved.status == "observed" and host.head == host.data["fixed"]["sha"]
    host.quality = "wrong-checkout"
    other = manual_wake("manual", reader).selected
    assert other and other.issue_number == 2
    host.quality = "pass"
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation-review"
    # Material question (not a stale checker marker) returns this same Issue to Lead.
    question = replace(
        again,
        comment_id=0,
        revision=host.head,
        material_question=True,
        findings=tuple(
            replace(item, material=True) for item in again.findings if isinstance(item, Finding)
        ),
        evidence="A new meaning decision, not a code-only fix",
    )
    posted = persist_review(
        writer,
        selected,
        question,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert posted.status == "observed" and isinstance(posted.identity, int)
    host.reviews += (replace(question, comment_id=posted.identity),)
    lead = manual_wake("manual", reader).selected
    assert lead and lead.issue_number == 1 and lead.skill == "openspec-change"
    saved = writer.save_candidate(
        lead,
        parent=host.head,
        tree=host.data["material"]["tree"],
        commit=host.data["material"]["sha"],
    )
    assert saved.status == "observed" and host.head == host.data["material"]["sha"]
    review_again = manual_wake("manual", reader).selected
    assert review_again and review_again.skill == "openspec-review"
    material_pass = replace(
        report,
        comment_id=0,
        revision=host.head,
        evidence="Fresh independent review of complete corrected material meaning.",
    )
    posted = persist_review(
        writer,
        review_again,
        material_pass,
        author_source="author-execution",
        reviewer_source="independent-review-execution",
    )
    assert isinstance(posted.identity, int)
    host.reviews += (replace(material_pass, comment_id=posted.identity),)
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation-review"


def test_native_test_only_save_and_exact_attempt_evidence() -> None:
    host = Host()
    host.head = host.data["broken"]["sha"]
    reader = host.reader()
    writer = NativeWorkWriter(
        reader,
        host.execute,
        lambda *_: host.authorized,
        ref_update_protected=lambda *args: args[2] == host.head,
    )
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "openspec-review"
    report = ReviewSource(
        0,
        "Independent approved meaning",
        "author-source",
        "independent-source",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    posted = persist_review(
        writer,
        selected,
        report,
        author_source="author-source",
        reviewer_source="independent-source",
    )
    assert isinstance(posted.identity, int)
    host.reviews = (replace(report, comment_id=posted.identity),)
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation"
    red = host.data["red"]
    saved = writer.save_candidate(
        selected,
        parent=host.head,
        tree=red["tree"],
        commit=red["sha"],
        test_only=True,
    )
    assert saved.status == "observed" and host.head == red["sha"]
    host.quality = "pytest-failure"
    verdict = current_quality_attempt(
        reader, base=host.base, head=host.head, branch="agent/candidate"
    )
    assert (
        verdict
        and verdict.outcome == "PYTEST_STEP_FAILURE"
        and verdict.checkout_revision == red["sha"]
    )
    # The simulated native job alone does not claim intended assertion RED.
    # The real local Git fixture has the corresponding observed assertion
    # failure and separate exact GREEN run retained in raw engineering evidence.
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation"
    green = host.data["green"]
    saved = writer.save_candidate(
        selected,
        parent=host.head,
        tree=green["tree"],
        commit=green["sha"],
    )
    assert saved.status == "observed" and host.head == green["sha"]
    host.quality = "pass"
    verdict = current_quality_attempt(
        reader, base=host.base, head=host.head, branch="agent/candidate"
    )
    assert verdict and verdict.outcome == "PASS" and verdict.checkout_revision == green["sha"]
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation-review"
    assert "- [ ] 1.1" in reader.read_source(host.head, "openspec/changes/candidate/tasks.md")


def _native_history(host: Host, report: ReviewSource) -> ReviewSource:
    """Observe a previous independent result in the simulated native inventory."""
    host.execute("add_comment_to_issue", {"pr_number": 1, "comment": report.body})
    comment_id = host.comments(1)[-1]["id"]
    assert isinstance(comment_id, int)
    return replace(report, comment_id=comment_id)


def _current_review_host() -> tuple[Host, ReviewSource]:
    host = Host()
    host.head = host.data["material"]["sha"]
    semantic = ReviewSource(
        0,
        "Complete reviewed current meaning",
        "author-source",
        "independent-source",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    implementation = replace(
        semantic, phase="implementation", evidence="Exact current implementation"
    )
    host.reviews = (_native_history(host, semantic), _native_history(host, implementation))
    return host, implementation


def test_obsolete_edited_or_missing_review_does_not_poison_current_pass() -> None:
    host, implementation = _current_review_host()
    old = host.data["head"]["sha"]
    obsolete_semantic = replace(
        implementation, phase="semantic", revision=old, evidence="Obsolete old meaning"
    )
    obsolete_implementation = replace(
        implementation, revision=old, evidence="Obsolete old implementation"
    )
    edited = _native_history(host, obsolete_semantic)
    row = host.comments(1)[-1]
    assert isinstance(row, dict)
    row["body"] = "Edited historical comment"
    missing = replace(obsolete_implementation, comment_id=8888)
    host.reviews += (edited, missing)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "merge-pr"


def test_delayed_old_exact_pass_cannot_displace_current_independent_pass() -> None:
    host, implementation = _current_review_host()
    old_pass = replace(
        implementation, revision=host.data["fixed"]["sha"], evidence="Delayed old head PASS"
    )
    host.reviews += (_native_history(host, old_pass),)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "merge-pr"
    # A current finding still defeats current PASS.
    finding = replace(
        implementation,
        verdict="FINDINGS",
        findings=("Current behavior defect",),
        evidence="Fresh independent current finding",
    )
    host.reviews += (_native_history(host, finding),)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "implementation"
    # A relevant current malformed record must not become independent PASS.
    newer = _native_history(host, replace(implementation, evidence="Current re-review"))
    row = host.comments(1)[-1]
    assert isinstance(row, dict)
    row["body"] = "Edited current review"
    host.reviews += (newer,)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill != "merge-pr"
    # A fresh, later qualified full review supersedes the earlier edited
    # applicable record. Competing evidence for that same native identity
    # remains ambiguous rather than accepting its convenient version.
    fresh = _native_history(host, replace(implementation, evidence="Fresh current exact review"))
    host.reviews += (fresh,)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "merge-pr"
    host.reviews += (replace(fresh, evidence="Competing body for same native identity"),)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "implementation-review"


def test_actual_criterion_clear_and_recheck_uses_current_artifacts() -> None:
    host = Host()
    host.head = host.data["fixed"]["sha"]
    reader = host.reader()
    writer = NativeWorkWriter(
        reader,
        host.execute,
        lambda *_: host.authorized,
        ref_update_protected=lambda *args: args[2] == host.head,
    )
    semantic = ReviewSource(
        0,
        "Independent current meaning",
        "author-source",
        "independent-source",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    finding = replace(
        semantic,
        phase="implementation",
        verdict="FINDINGS",
        findings=("Task criterion needs actual correction",),
    )
    host.reviews = (_native_history(host, semantic), _native_history(host, finding))
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation"
    current = host.data["cleared"]
    saved = writer.save_candidate(
        selected, parent=host.head, tree=current["tree"], commit=current["sha"]
    )
    assert saved.status == "observed" and host.head == current["sha"]
    task = "openspec/changes/candidate/tasks.md"
    assert "- [ ] 1.1" in reader.read_source(host.head, task)
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation"
    current = host.data["rechecked"]
    saved = writer.save_candidate(
        selected, parent=host.head, tree=current["tree"], commit=current["sha"]
    )
    assert saved.status == "observed" and host.head == current["sha"]
    assert "- [x] 1.1" in reader.read_source(host.head, task)
    selected = manual_wake("manual", reader).selected
    assert selected and selected.skill == "implementation-review"


def test_actual_native_gate_rejects_duplicate_job_attempt_wrong_order_and_missing_log() -> None:
    class AmbiguousGate(Host):
        defect: str = ""

        def read_native(self, path: str) -> object:
            observed = super().read_native(path)
            if path.startswith("/actions/runs/100/attempts/1/jobs"):
                assert isinstance(observed, dict)
                jobs = observed["jobs"]
                assert isinstance(jobs, list)
                if self.defect == "duplicate-job":
                    observed["jobs"] = jobs + jobs
                    observed["total_count"] = 2
                elif self.defect == "missing-job":
                    observed["jobs"] = []
                elif self.defect == "wrong-order":
                    jobs[0]["steps"][2], jobs[0]["steps"][3] = (
                        jobs[0]["steps"][3],
                        jobs[0]["steps"][2],
                    )
                elif self.defect == "cross-attempt":
                    jobs[0]["run_attempt"] = 2
            if path == "/actions/jobs/101/logs" and self.defect == "missing-log":
                raise ValueError("native job log unavailable")
            return observed

    host = AmbiguousGate()
    for defect in ("duplicate-job", "missing-job", "wrong-order", "cross-attempt", "missing-log"):
        host.defect = defect
        attempt = current_quality_attempt(
            host.reader(), base=host.base, head=host.head, branch="agent/candidate"
        )
        assert attempt is None or attempt.outcome == "INDETERMINATE"


def test_native_gate_current_run_inventory_requires_complete_unique_consistent_identity() -> None:
    from investment_strategy.scheduled_agent_validation_resource import current_native_strict

    class Inventory(Host):
        variant = "valid"

        def read_native(self, path: str) -> object:
            raw = super().read_native(path)
            if path.startswith("/actions/workflows/"):
                assert isinstance(raw, dict)
                row = raw["workflow_runs"][0]
                if self.variant == "duplicate":
                    return {"total_count": 2, "workflow_runs": [row, row]}
                if self.variant == "conflicting":
                    return {"total_count": 2, "workflow_runs": [row, dict(row, run_attempt=2)]}
                if self.variant == "incomplete":
                    return {"total_count": 2, "workflow_runs": [row]}
                if self.variant == "wrong-current":
                    return {
                        "total_count": 2,
                        "workflow_runs": [dict(row, id=1, head_sha=self.base), row],
                    }
                if self.variant == "wrong-event":
                    return {
                        "total_count": 2,
                        "workflow_runs": [dict(row, id=1, event="workflow_dispatch"), row],
                    }
            return raw

    host = Inventory()
    reader = host.reader()
    for variant in (
        "valid",
        "duplicate",
        "conflicting",
        "incomplete",
        "wrong-current",
        "wrong-event",
    ):
        host.variant = variant
        quality = current_quality_attempt(
            reader, base=host.base, head=host.head, branch="agent/candidate"
        )
        strict = current_native_strict(
            reader, repository=REPO, base=host.base, head=host.head, branch="agent/candidate"
        )
        assert (quality is not None and quality.outcome == "PASS") == (variant == "valid"), variant
        assert strict is (True if variant == "valid" else None), variant


def test_review_applicability_preserves_checkbox_only_markdown_task() -> None:
    host = Host()
    task = "openspec/changes/candidate/tasks.md"
    variants = json.loads(
        (Path(__file__).parent / "fixtures/native_review_marker_git.json").read_text()
    )
    # Only the task blob and ancestor trees differ from existing genuine Git
    # snapshots. Reuse the unchanged rows rather than duplicating fixture trees.
    for name, entry in variants.items():
        source = host.data[entry["source"]]
        host.blobs[entry["blob"]] = entry["body"]
        host.data[name] = {
            "sha": entry["sha"],
            "tree": entry["tree"],
            "parents": [{"sha": entry["parent"]}],
            "files": {**source["files"], task: entry["blob"]},
            "rows": [
                {**row, "sha": entry["changed_rows"].get(row["path"], row["sha"])}
                for row in source["rows"]
            ],
        }

    host.head = host.data["markup_unchecked"]["sha"]
    semantic = ReviewSource(
        0,
        "Independent approved task meaning",
        "author-source",
        "independent-source",
        1,
        503,
        "candidate",
        host.base,
        host.head,
        "semantic",
        "PASS",
    )
    host.reviews = (_native_history(host, semantic),)
    host.head = host.data["markup_checked"]["sha"]
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "implementation-review"

    for variant in ("markup_malformed", "markup_material", "markup_added"):
        host.head = host.data[variant]["sha"]
        selected = manual_wake("manual", host.reader()).selected
        assert selected and selected.skill == "openspec-review"

    host.head = host.data["markup_example_before"]["sha"]
    example = replace(
        semantic, revision=host.head, evidence="Independent approved fenced example"
    )
    host.reviews += (_native_history(host, example),)
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "implementation-review"
    host.head = host.data["markup_example_after"]["sha"]
    selected = manual_wake("manual", host.reader()).selected
    assert selected and selected.skill == "openspec-review"
