"""Candidate CI executes once; native exact applicability still fails closed."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from investment_strategy.native_review_work import current_quality_attempt
from investment_strategy.scheduled_agent_validation_resource import current_native_strict_attempt
from tests.test_native_review_current import Host, REPO, _fixture_oid, _with_git_snapshot

GUARD = "github.event_name != 'push' || github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"


def test_workflows_partition_candidate_and_default_without_fixed_branch() -> None:
    for name, job in (("quality", "quality"), ("openspec-validate", "validate")):
        parsed = yaml.safe_load(Path(f".github/workflows/{name}.yml").read_text())
        events = parsed[True]  # PyYAML YAML 1.1 interprets the key on as true.
        assert events["push"]["paths"] == events["pull_request"]["paths"]
        assert parsed["jobs"][job]["if"] == GUARD
        assert not any(k in events["push"] for k in ("branches", "branches-ignore"))
        assert events["pull_request"].get("types", ["opened", "synchronize", "reopened"]) == [
            "opened",
            "synchronize",
            "reopened",
        ]
        assert ("workflow_dispatch" in events) == (name == "openspec-validate")


class PartitionedGateHost(Host):
    def __init__(
        self,
        phase: str = "skipped",
        *,
        default: str = "production",
        producer: str = "guarded",
        pr_present: bool = True,
    ) -> None:
        super().__init__()
        self.phase = phase
        self.default = default
        self.pr_present = pr_present
        self.branch = "agent/candidate"
        maps = {}
        for revision in ("base", "head"):
            files = dict(self.data[revision]["files"])
            for name, job in (("quality", "quality"), ("openspec-validate", "validate")):
                path = f".github/workflows/{name}.yml"
                source = self.blobs[files[path]]
                if producer == "guarded" or producer == "changed" and revision == "head":
                    source = source.replace(f"  {job}:\n", f"  {job}:\n    if: {GUARD}\n", 1)
                oid = _fixture_oid("blob", source.encode())
                self.blobs[oid] = source
                files[path] = oid
            maps[revision] = files
        self.base = _with_git_snapshot(self, "partition_base", maps["base"], (), "Base")
        self.head = _with_git_snapshot(
            self, "partition_head", maps["head"], (self.base,), "Candidate"
        )
        self.definition = _with_git_snapshot(
            self, "partition_merge", maps["head"], (self.base, self.head), "PR definition"
        )
        self.data["base"] = self.data["partition_base"]

    def read_native(self, path: str) -> Any:
        if path == "":
            return {"full_name": REPO, "default_branch": self.default}
        if path.startswith("/actions/workflows/"):
            low = 90 if "openspec-validate" in path else 100
            rows = [
                {
                    "id": low + 100,
                    "run_attempt": 1,
                    "event": "push",
                    "head_sha": self.head,
                    "head_branch": self.branch,
                }
            ]
            if self.pr_present:
                rows.append(
                    {
                        "id": low,
                        "run_attempt": 1,
                        "event": "pull_request",
                        "head_sha": self.head,
                        "head_branch": self.branch,
                    }
                )
            return {"total_count": len(rows), "workflow_runs": rows}
        for low, name in ((90, "validate"), (100, "quality")):
            high = low + 100
            if path == f"/actions/runs/{low}/attempts/1":
                row = super().read_native(path)
                row["event"] = "pull_request"
                return row
            if path == f"/actions/runs/{high}/attempts/1":
                row = super().read_native(f"/actions/runs/{low}/attempts/1")
                row["id"] = high
                row["status"] = "in_progress" if self.phase == "pending" else "completed"
                row["conclusion"] = (
                    None
                    if self.phase == "pending"
                    else ("failure" if self.phase == "failure" else "success")
                )
                return row
            if path.startswith(f"/actions/runs/{high}/attempts/1/jobs"):
                row = {
                    "id": high + 1,
                    "run_id": high,
                    "run_attempt": 1,
                    "head_sha": self.head,
                    "name": name,
                    "status": "completed",
                    "conclusion": "skipped",
                    "steps": [],
                }
                if self.phase == "failure":
                    row["conclusion"] = "failure"
                if self.phase == "ambiguous":
                    row["steps"] = [{"name": "unexpected execution"}]
                if self.phase == "missing":
                    return {"total_count": 0, "jobs": []}
                return {"total_count": 1, "jobs": [row]}
        if path == "/actions/jobs/101/logs":
            return (
                super()
                .read_native(path)
                .replace(
                    f"quality_definition_sha={self.head}",
                    f"quality_definition_sha={self.definition}",
                )
            )
        return super().read_native(path)

    def verdicts(self) -> tuple[bool, bool]:
        reader = self.reader()
        strict = current_native_strict_attempt(
            reader,
            repository=REPO,
            base=self.base,
            head=self.head,
            branch=self.branch,
        )
        quality = current_quality_attempt(
            reader,
            base=self.base,
            head=self.head,
            branch=self.branch,
        )
        return strict is True, quality is not None and quality.gate_verdict is True


def test_newer_proven_inapplicable_guarded_push_does_not_displace_exact_pr() -> None:
    assert PartitionedGateHost().verdicts() == (True, True)


@pytest.mark.parametrize("phase", ["pending", "failure", "ambiguous", "missing"])
def test_newer_applicable_or_unqualified_push_cannot_be_bypassed(phase: str) -> None:
    assert PartitionedGateHost(phase).verdicts() == (False, False)


@pytest.mark.parametrize("producer", ["old", "changed"])
def test_unqualified_or_unguarded_workflow_never_licenses_skip(producer: str) -> None:
    assert PartitionedGateHost(producer=producer).verdicts() == (False, False)


def test_default_branch_skip_and_absent_draft_cannot_yield_pass() -> None:
    assert PartitionedGateHost(default="agent/candidate").verdicts() == (False, False)
    assert PartitionedGateHost(pr_present=False).verdicts() == (False, False)
