"""Linked required-follow-up acceptance through the actual normal ingress."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any, Literal, cast

from investment_strategy.native_lead_work import LeadWork
from investment_strategy.native_review_work import ReviewSource, persist_review
from investment_strategy.scheduled_agent_effects import NativeWorkWriter, NativeWriteResult
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    FollowUpRelation,
    Native,
    WakeResult,
    WorkSelection,
    declared_blockers,
    parse_issue_change,
)
from tests.test_native_current_work import REPO, blocker, issue
from tests.test_native_delivery_current import RealGitDelivery
from tests.test_native_work_writer import NativeRepository


class LinkedIngress(RealGitDelivery):
    """One native population; delivery uses the existing real Git DAG fixture."""

    def __init__(self) -> None:
        super().__init__()
        self.rows = (issue(1), issue(2), issue(3))
        self.declarations = {}
        self.population_available = True
        self.deferred: dict[str, object] | None = None
        self.first_relation = True
        self.linked = False

    def read_native(self, path: str) -> object:
        if path.startswith("/issues?state=all"):
            if not self.population_available:
                raise ValueError("incomplete all-state observation")
            return list(self.rows)
        if path.startswith("/issues/4/events?"):
            return list(self.lifecycle_events)
        if path.startswith("/issues/") and "?" not in path:
            row = self.issue(int(path.split("/")[-1]))
            if row is None:
                raise ValueError(path)
            return row
        if path.startswith("/pulls?") and (
            not self.linked or "head=royhsu-work:agent/redundant&" in path
        ):
            return []
        if path == "/pulls/503":
            pr = cast(dict[str, Any], super().read_native(path))
            pr["body"] = "Refs #4"
            return pr
        if path.startswith("/branches?") and not self.linked:
            return []
        if path == "/git/ref/heads/agent/candidate" and not self.linked:
            raise ValueError(path)
        if path == "/git/ref/heads/agent/redundant":
            raise ValueError(path)
        return super().read_native(path)

    def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
        number = row["number"]
        assert isinstance(number, int)
        body = row["body"]
        assert isinstance(body, str)
        change = parse_issue_change(body)
        if number == 4 and self.linked:
            facts = super().assess({**row, "number": 1}, reader)
            return replace(facts, repository_source_qualified=True)
        if number in (4, 5):
            return CurrentEvidence(True, "issue:1", change, repository_source_qualified=True)
        return CurrentEvidence(True, f"issue:{number}", change)

    def create_tracker(self, number: int, args: dict[str, object]) -> None:
        row = issue(number)
        row.update(
            body=args["body"],
            title=args["title"],
            performed_via_github_app={"slug": "chatgpt-codex-connector"},
        )
        self.rows += (row,)
        self.facts[number] = CurrentEvidence(
            True, "issue:1", None, repository_source_qualified=True
        )

    def execute(self, operation: str, args: dict[str, object]) -> Native:
        if operation == "create_issue":
            self.calls.append((operation, args))
            if self.deferred is None:
                self.deferred = args
                self.population_available = False
                return {"isError": True, "status": 503}
            self.create_tracker(5, args)
            return {"isError": False}
        if (
            operation == "add_comment_to_issue"
            and args["pr_number"] == 2
            and str(args["comment"]).startswith("Blocked by:")
            and self.first_relation
        ):
            self.first_relation = False
            self.calls.append((operation, args))
            return {"isError": True, "status": 503}
        if operation == "merge_pull_request":
            return super().execute(operation, args)
        response = NativeRepository.execute(self, operation, args)
        if (
            operation == "update_issue"
            and args["issue_number"] == 4
            and args.get("state") == "closed"
        ):
            row = self.issue(4)
            assert isinstance(row, dict)
            row.update(closed_at="2026-01-04T00:00:00Z", closed_by={"login": "royhsu-work"})
            self.lifecycle_events += (
                {
                    "id": 1000,
                    "url": f"{self.root}/issues/events/1000",
                    "event": "closed",
                    "created_at": "2026-01-04T00:00:00Z",
                    "actor": {"login": "royhsu-work"},
                    "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
                    "commit_id": None,
                },
            )
        return response

    def authorize(
        self, selected: WorkSelection, row: Native, facts: CurrentEvidence, op: str, data: Native
    ) -> bool:
        if selected.issue_number != row["number"] or selected.source != facts.source:
            return False
        if op == "update_issue" and data.get("state_reason") == "not_planned":
            return selected.issue_number == 1 or (
                selected.issue_number == 5
                and self.merged
                and self.blobs[self.data["merge"]["files"]["src/sample.py"]]
                == "def observe(value):\n    return value\n"
            )
        if op == "add_comment_to_issue" and data.get("pr_number") != selected.issue_number:
            relation = data.get("followup_relation")
            decision = data.get("source_decision")
            return (
                selected.issue_number == 1
                and data.get("pr_number") == 2
                and isinstance(relation, dict)
                and relation.get("dependent") == 2
                and relation.get("prerequisite") == 5
                and isinstance(decision, dict)
                and decision.get("source") == 1
                and decision.get("outcome") == relation.get("required_outcome")
                and data.get("prerequisite_source") == "issue:1"
                and data.get("dependent_scope") == issue(2)["body"]
            )
        if op == "create_issue":
            decision = data.get("source_decision")
            return (
                selected.issue_number == 1
                and isinstance(decision, dict)
                and decision.get("source") == 1
                and decision.get("dependents") == (2,)
            )
        if op == "merge_pull_request":
            return (
                selected.issue_number == 4
                and selected.skill == "merge-pr"
                and data.get("pr_number") == 503
                and data.get("tree") == self.data["head"]["tree"]
            )
        if op == "update_issue":
            return (
                selected.issue_number in (4, 5)
                and data.get("issue_number") == selected.issue_number
            )
        return op == "add_comment_to_issue" and data.get("pr_number") == selected.issue_number

    def wake(
        self, expected: int, action: Callable[[WorkSelection, NativeWorkWriter], None]
    ) -> None:
        def perform(result: WakeResult, writer: NativeWorkWriter) -> None:
            assert result.selected is not None and result.skill_context
            assert result.selected.issue_number == expected, result
            action(result.selected, writer)

        result = run_normal_wake(
            "wake",
            source_revision=self.base,
            get=self.get,
            execute=self.execute,
            qualify=self.assess,
            idle_policy=lambda _: False,
            authorize=self.authorize,
            review_sources=self.source,
            dependency_sources=self.outcome_source,
            merge_protected=lambda *_: True,
            perform=perform,
        )
        assert result.selected is not None and result.selected.issue_number == expected, result

    def owner_declaration(self, number: int, command: str) -> int:
        self.calls.append(("owner_declaration", {"issue_number": number, "body": command}))
        identity = 100 + len(self.calls)
        timestamp = "2026-01-05T00:00:00Z" if self.lifecycle_events else "2026-01-03T00:00:00Z"
        comment = {
            **blocker(number, identity, command),
            "created_at": timestamp,
            "updated_at": timestamp,
            "performed_via_github_app": None,
        }
        self.declarations[number] = (*self.comments(number), comment)
        return identity


def test_required_followup_releases_same_dependent_only_through_normal_wakes() -> None:
    host = LinkedIngress()
    body = ""
    title = "Required separate current-value observation"

    def decide(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        nonlocal body
        result = LeadWork(writer, selected).research(
            f"Required-Defer: {title}\nAffected-Dependents: #2\nPrerequisites: none"
        )
        assert result.status == "observed" and isinstance(result.identity, int)
        body = f"Change: unset\nSource: #1\nDefer-Decision: issuecomment:{result.identity}"

    host.wake(1, decide)

    def materialize(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        result = LeadWork(writer, selected).required_tracker(title=title, body=body)
        outcomes.append(result.status)

    outcomes: list[str] = []
    host.wake(1, materialize)
    assert outcomes == ["unknown"]
    assert host.issue(4) is None and host.issue(5) is None
    source_basis = host.owner_declaration(1, "Blocked by: external\nBasis: none")
    host.wake(3, lambda *_: None)  # independent source condition, not global hold
    host.owner_declaration(1, f"Blocked by: none\nBasis: issuecomment:{source_basis}")
    host.population_available = True
    host.wake(1, materialize)  # fresh necessary create; first relation omitted
    assert outcomes == ["unknown", "absent"]
    assert host.issue(5) is not None and host.issue(4) is None
    assert host.deferred is not None
    host.create_tracker(4, host.deferred)  # delayed first physical create arrives
    concurrent = host.owner_declaration(2, "Blocked by: external\nBasis: none")
    host.owner_declaration(2, "Blocked by: none\nBasis: none")  # stale concurrent clear

    def complete(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        relation = FollowUpRelation(2, 5, title, "Both admitted scopes cover the source outcome")
        result = LeadWork(writer, selected).required_tracker(
            title=title, body=body, relations=(relation,)
        )
        assert result.status == "observed"

    host.mode = "lost"  # committed relation with lost transport reply
    host.wake(1, complete)
    host.mode = "normal"
    assert declared_blockers(REPO, 2, host.comments(2)) == (5, None)
    assert (
        host.comments(2)[-1]["body"]
        == f"Blocked by: #5, external\nBasis: issuecomment:{concurrent}"
    )
    before = len(host.calls)
    host.wake(1, complete)
    assert len(host.calls) == before
    host.wake(
        1,
        lambda selected, writer: assert_observed(
            LeadWork(writer, selected).close("no-change: materialization complete")
        ),
    )

    def activate_redundant(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        assert LeadWork(writer, selected).activate(before=body, change="redundant") is not None

    unrelated_basis = host.owner_declaration(3, "Blocked by: external\nBasis: none")
    substitute_basis = host.owner_declaration(4, "Blocked by: external\nBasis: none")
    host.wake(5, activate_redundant)
    # Independent prerequisite for this tracker; it remains admitted, not elected.
    tracker_basis = host.owner_declaration(5, "Blocked by: external\nBasis: none")

    def activate_substitute(selected: WorkSelection, writer: NativeWorkWriter) -> None:
        assert LeadWork(writer, selected).activate(before=body, change="candidate") is not None

    host.owner_declaration(4, f"Blocked by: none\nBasis: issuecomment:{substitute_basis}")
    host.wake(4, activate_substitute)
    host.linked = True  # observed independently prepared exact Git candidate
    for phase, skill in (
        ("semantic", "openspec-review"),
        ("implementation", "implementation-review"),
    ):

        def review(
            selected: WorkSelection,
            writer: NativeWorkWriter,
            phase: str = phase,
            skill: str = skill,
        ) -> None:
            assert (
                selected.skill == skill and selected.pr_number and selected.base and selected.head
            )
            report = ReviewSource(
                0,
                "Independent actual fixture Git bytes",
                "author-execution",
                "review-source-" + phase,
                4,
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

        host.wake(4, review)
    host.wake(
        4,
        lambda selected, writer: assert_observed(
            writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"])
        ),
    )
    host.wake(4, lambda selected, writer: assert_observed(writer.close_formal(selected)))
    completed = host.issue(4)
    assert completed is not None and completed["state_reason"] == "completed"
    host.owner_declaration(5, f"Blocked by: none\nBasis: issuecomment:{tracker_basis}")
    host.wake(
        5,
        lambda selected, writer: assert_observed(
            LeadWork(writer, selected).close("no-change: original scope covered by deployed main")
        ),
    )
    retired = host.issue(5)
    assert retired is not None and retired["state_reason"] == "not_planned"
    host.owner_declaration(3, f"Blocked by: none\nBasis: issuecomment:{unrelated_basis}")
    host.wake(3, lambda *_: None)  # bare/non-delivery closure is not fulfillment
    basis = host.comments(2)[-1]["id"]
    correction = host.owner_declaration(2, f"Blocked by: #4, external\nBasis: issuecomment:{basis}")
    assert declared_blockers(REPO, 2, host.comments(2)) == (4, None)
    host.wake(3, lambda *_: None)  # independently still-held external obligation
    host.owner_declaration(2, f"Blocked by: #4\nBasis: issuecomment:{correction}")
    host.wake(2, lambda *_: None)
    assert sum(op == "create_issue" for op, _ in host.calls) == 2
    assert sum(op == "merge_pull_request" for op, _ in host.calls) == 1


def assert_observed(result: NativeWriteResult) -> None:
    assert result.status == "observed", result
