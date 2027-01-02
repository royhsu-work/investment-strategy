"""Formal non-delivery retirement at the actual Lead and native-writer boundary."""

from dataclasses import replace
from typing import Literal

import pytest

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    Native,
    WorkSelection,
)
from tests.test_native_current_work import REV, blocker, issue, native_pr
from tests.test_native_work_writer import NativeRepository

ORIGINAL = frozenset({"audit-input", "audit-output"})
HEAD = "b" * 40
REF = "agent/candidate"
DISPOSITION = (
    f"no-change: original audit-input and audit-output covered by deployed main {REV}; "
    "retire without delivery; preserve original Change and exact candidate history"
)


class RetirementRepository(NativeRepository):
    """Actual native service observations with a narrowly qualified semantic owner."""

    def __init__(self, *, candidate: bool, deployed: frozenset[str] = ORIGINAL) -> None:
        super().__init__()
        self.rows = (issue(1, "candidate"), issue(2), issue(3))
        self.facts[1] = CurrentEvidence(True, "issue:1", "candidate")
        self.facts[3] = CurrentEvidence(True, "issue:3", None)
        self.declarations[2] = (blocker(2, 10, "Blocked by: #1"),)
        self.deployed = deployed
        self.pr = dict(native_pr(7, 1, "candidate")) if candidate else None
        self.ref = HEAD if candidate else None
        self.protected = True
        self.retention_qualified = True
        self.interrupt_after: str | None = None
        self.unavailable = False
        if self.pr is not None:
            self.pr.update(merged_at=None, closed_at=None)

    def read_source(self, revision: str, path: str) -> str:
        if path != "src/audit.py":
            raise ValueError(path)
        if revision == self.gov.revision:
            return "\n".join(sorted(self.deployed))
        if revision == HEAD and self.pr is not None:
            # The unmerged candidate contains *both* outcomes even when main does not.
            return "\n".join(sorted(ORIGINAL))
        raise ValueError(revision)

    def evidence(
        self,
        row: Native,
        *,
        governance: CurrentGovernance | None = None,
        review_purpose: Literal["current", "identity", "checkpoint"] = "current",
    ) -> CurrentEvidence:
        facts = super().evidence(row, governance=governance, review_purpose=review_purpose)
        if row["number"] != 1 or self.pr is None:
            return facts
        if self.unavailable:
            return replace(facts, affected_resource_clear=None)
        return replace(
            facts,
            pr_number=7,
            head=HEAD,
            base=self.gov.revision,
            ref=REF,
            native_pr=self.pr,
            native_ref_sha=self.ref,
            cleanup_clear=self.pr["state"] == "closed" and self.retention_qualified,
        )

    def read_object(self, path: str) -> Native:
        if self.unavailable:
            raise ValueError("native target unavailable")
        if path == "/pulls/7" and self.pr is not None:
            return self.pr
        return super().read_object(path)

    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
        if self.unavailable:
            raise ValueError("native target unavailable")
        if path == "/branches?":
            return () if self.ref is None else ({"name": REF, "commit": {"sha": self.ref}},)
        if path.startswith("/pulls?"):
            return () if self.pr is None else (self.pr,)
        return super().read_collection(path, identity)

    def authorize(
        self, selected: WorkSelection, row: Native, facts: CurrentEvidence, op: str, data: Native
    ) -> bool:
        if selected.issue_number != 1 or row["number"] != 1 or not self.authorized:
            return False
        covered = set(self.read_source(self.gov.revision, "src/audit.py").splitlines())
        if op == "add_comment_to_issue":
            # Independent source-linked evidence may exist without authorizing closure.
            return True
        if covered != ORIGINAL or selected.revision != self.gov.revision:
            return False
        if op == "update_pull_request":
            return (
                self.pr is not None
                and self.protected
                and self.ref == HEAD
                and data.get("pr_number") == 7
                and data.get("state") == "closed"
                and self.pr["merged"] is False
            )
        if op == "update_issue":
            return (
                data.get("state") == "closed"
                and data.get("state_reason") == "not_planned"
                and (self.pr is None or self.pr["state"] == "closed" and self.retention_qualified)
            )
        return False

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "update_pull_request":
            assert self.pr is not None and self.pr["state"] == "open"
            self.calls.append((operation, args))
            self.pr.update(state="closed", closed_at="2026-01-06T00:00:00Z")
            response: Native = {"isError": False}
        else:
            response = super().execute(operation, args)
        if self.interrupt_after == operation:
            self.interrupt_after = None
            self.unavailable = True
            return {"isError": True, "status": 503, "body": "native reply lost"}
        return response


def _lead(repo: RetirementRepository) -> LeadWork:
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 1 and selected.role == "lead"
    return LeadWork(NativeWorkWriter(repo, repo.execute, repo.authorize), selected)


@pytest.mark.parametrize("candidate", [False, True])
def test_full_current_main_coverage_retires_admitted_work_without_delivery(candidate: bool) -> None:
    repo = RetirementRepository(candidate=candidate)
    original_body = repo.rows[0]["body"]
    lead = _lead(repo)
    result = lead.close(DISPOSITION)
    assert result.status == "observed", "fully redundant admitted formal Work did not retire"
    assert repo.rows[0]["state"] == "closed"
    assert repo.rows[0]["state_reason"] == "not_planned"
    assert repo.rows[0]["body"] == original_body
    assert any("no-change:" in str(comment["body"]) for comment in repo.comments(1))
    if candidate:
        assert repo.pr is not None
        assert repo.pr["state"] == "closed" and repo.pr["merged"] is False
        # Unique unmerged history must be retained; this fixture has qualified retention.
        assert repo.ref == HEAD
    assert not any(op == "merge_pull_request" for op, _ in repo.calls)
    selected = manual_wake("wake", repo).selected
    assert selected is not None and selected.issue_number == 3
    before = list(repo.calls)
    assert lead.close(DISPOSITION).status == "observed"
    assert repo.calls == before


@pytest.mark.parametrize("deployed", [frozenset(), frozenset({"audit-input"})])
def test_unmerged_or_partial_coverage_preserves_unmet_scope(deployed: frozenset[str]) -> None:
    repo = RetirementRepository(candidate=True, deployed=deployed)
    original_body = repo.rows[0]["body"]
    assert _lead(repo).close(DISPOSITION).status != "observed"
    assert repo.rows[0]["body"] == original_body and repo.rows[0]["state"] == "open"
    assert repo.pr is not None and repo.pr["state"] == "open"
    assert not any(op in ("update_pull_request", "update_issue") for op, _ in repo.calls)
    assert manual_wake("wake", repo).selected is not None


@pytest.mark.parametrize("fault", ["head", "protection", "retention", "required-effect"])
def test_retirement_cannot_discard_exact_candidate_or_independent_obligation(fault: str) -> None:
    repo = RetirementRepository(candidate=True)
    lead = _lead(repo)
    if fault == "head":
        repo.ref = "c" * 40
    elif fault == "protection":
        repo.protected = False
    elif fault == "retention":
        repo.retention_qualified = False
    else:
        repo.declarations[1] = (
            blocker(
                1,
                11,
                "Required-Defer: Separate accepted audit\nAffected-Dependents: none\n"
                "Prerequisites: none",
            ),
        )
    assert lead.close(DISPOSITION).status != "observed"
    assert repo.rows[0]["state"] == "open"
    assert repo.ref is not None
    if fault in ("head", "protection"):
        assert repo.pr is not None and repo.pr["state"] == "open"


def test_interrupted_exact_pr_retirement_reconstructs_only_remaining_suffix() -> None:
    repo = RetirementRepository(candidate=True)
    lead = _lead(repo)
    repo.interrupt_after = "update_pull_request"
    assert lead.close(DISPOSITION).status != "observed"
    assert repo.pr is not None and repo.pr["state"] == "closed"
    assert repo.rows[0]["state"] == "open"
    before = list(repo.calls)
    assert lead.close(DISPOSITION).status != "observed"
    assert repo.calls == before
    repo.unavailable = False
    # A fresh actual selection must recover the original admitted Work, not treat the
    # closed-unmerged PR as delivery or assign its still-held dependent.
    assert _lead(repo).close(DISPOSITION).status == "observed"
    assert repo.rows[0]["state_reason"] == "not_planned"
    assert repo.pr["merged"] is False and repo.ref == HEAD
    assert sum(op == "update_pull_request" for op, _ in repo.calls) == 1
