"""Dependency outcomes stay scoped to the dependent Work, not the closed target."""

import base64
import json
from hashlib import sha256

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import manual_wake
from investment_strategy.workflow_dispatch import Native
from tests.test_native_current_work import REPO, issue
from tests.test_native_delivery_current import RealGitDelivery, review_current


def test_settled_dependency_does_not_release_unqualified_required_outcome() -> None:
    host = RealGitDelivery()
    host.rows += (issue(3),)
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    reader = host.reader()
    writer = NativeWorkWriter(reader, host.execute, lambda *_: True)
    close = manual_wake("wake", reader).selected
    assert close and writer.close_formal(close).status == "observed"
    host.reviews = ()

    dependent = host.issue(2)
    assert isinstance(dependent, dict)
    dependent["body"] = "Change: unset\n\nRequires observe(4) to return 8."
    reader = host.reader()
    assert reader.read_source(host.base, "src/sample.py") == (
        "def observe(value):\n    return value\n"
    )
    prior = host.issue(1)
    assert prior is not None and reader.evidence(prior).formal_terminal is True
    host.calls.clear()

    # The old delivery actually fulfilled return-value identity, not doubling.
    # No qualified evidence covers the newly required outcome; only #2 holds.
    selected = manual_wake("wake", reader).selected
    assert not host.calls
    assert selected and selected.issue_number == 3, selected


def test_original_native_accepted_archive_and_terminal_are_valid_historical_source() -> None:
    """Model actual old native Application provenance, never a current ReviewSource."""

    class OriginalNativeDelivery(RealGitDelivery):
        def get(self, url: str) -> Native:
            if url in (
                f"{self.src}{self.original_base}/agents/AGENTS.md",
                f"{self.src}{self.base}/agents/AGENTS.md",
            ):
                return {
                    "isError": False,
                    "structuredContent": {
                        "url": url,
                        "content": (
                            "A referenced Issue satisfies its prerequisite only on independently "
                            "qualified formal `finalize-archive` / `lifecycle-complete` "
                            "and closed/no-routing evidence."
                        ),
                    },
                }
            return super().get(url)

    host = OriginalNativeDelivery()
    reader = host.reader()
    writer = NativeWorkWriter(
        reader, host.execute, lambda *_: True, merge_protected=lambda *_: True
    )
    review_current(host, writer)
    selected = manual_wake("wake", reader).selected
    assert selected and selected.skill == "merge-pr"
    assert (
        writer.merge_candidate(selected, intended_tree=host.data["head"]["tree"]).status
        == "observed"
    )
    reader = host.reader()
    close = manual_wake("wake", reader).selected
    assert close
    assert (
        NativeWorkWriter(reader, host.execute, lambda *_: True).close_formal(close).status
        == "observed"
    )

    prior = host.issue(1)
    assert isinstance(prior, dict)
    prior.update(
        labels=[],
        closed_by={"login": "github-actions[bot]", "id": 41898282},
    )
    host.lifecycle_events = (
        dict(
            host.lifecycle_events[-1],
            actor={"login": "github-actions[bot]", "id": 41898282},
            performed_via_github_app=None,
        ),
    )
    head = host.head
    base = host.original_base
    merge = host.base

    def native_comment(identity: int, body: str, timestamp: str) -> Native:
        return {
            "id": identity,
            "body": body,
            "url": f"{host.root}/issues/comments/{identity}",
            "issue_url": f"{host.root}/issues/1",
            "user": {"login": "github-actions[bot]", "id": 41898282},
            "author_association": "CONTRIBUTOR",
            "performed_via_github_app": {
                "slug": "github-actions",
                "id": 15368,
                "owner": {"login": "github"},
            },
            "created_at": timestamp,
            "updated_at": timestamp,
        }

    def original_pair(
        identity: int,
        role: str,
        action: str,
        result: str,
        kind: str,
        revision: str,
        authorized: str,
        default: str,
        successor: str,
        record: str,
        accepted_at: str,
        result_at: str,
    ) -> tuple[Native, Native]:
        # Created synthetic native records represent the original accepted
        # effect contract; they are not actual #481 IDs or new ReviewSources.
        evidence_revision = head if role == "executor" else revision
        intent = {
            "_semantic_intent_version": 2,
            "action": action,
            "change": "candidate",
            "evidence_ref": f"https://github.com/{REPO}/commit/{evidence_revision}",
            "issue_number": 1,
            "requested_effects": [],
            "result_content": "Independent original native evidence.",
            "result_kind": kind,
            "role": role,
        }
        wire = json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()
        digest = sha256(wire).hexdigest()
        request = identity - 1
        decision = "\n".join(
            (
                "APPLICATION_DECISION",
                f"Request-Comment: {request}",
                f"Request-Body-SHA256: {digest}",
                f"Authorization-Revision: {authorized}",
                "Issue: 1",
                f"Role: {role}",
                f"Action: {action}",
                "Change: candidate",
                f"Result-Kind: {kind}",
                "Disposition: ACCEPTED",
                f"Worker-Result-SHA256: {digest}",
                f"Application-Intent-B64: {base64.b64encode(wire).decode()}",
                "Reason: application accepted",
            )
        )
        result_body = "\n".join(
            (
                record,
                "Workflow: #1",
                "Change: candidate",
                f"Role: {role}",
                f"Action: {action}",
                f"Result: {result}",
                f"Revision: {revision}",
                f"Default-Branch-Revision: {default}",
                f"Application-Correlation: application:{request}:1:candidate:"
                f"{role}:{action}:{kind}:{authorized}",
                f"Repository-derived successor: {successor}",
                "Evidence: Independent original native evidence.",
            )
        )
        return (
            native_comment(identity, decision, accepted_at),
            native_comment(identity + 1, result_body, result_at),
        )

    # Original exact review, merge and completion source, correlated to the
    # already observed fixture archive merge and final native closure.
    host.declarations[1] = (
        *original_pair(
            100,
            "reviewer",
            "review-archive",
            "PASS",
            "pass",
            head,
            base,
            base,
            "Executor / merge-archive-pr",
            "REVIEW_RESULT",
            "2026-01-01T23:58:00Z",
            "2026-01-01T23:58:01Z",
        ),
        *original_pair(
            200,
            "executor",
            "merge-archive-pr",
            "MERGED",
            "merged",
            merge,
            base,
            merge,
            "Lead / finalize-archive",
            "MERGE_RESULT",
            "2026-01-01T23:59:00Z",
            "2026-01-02T00:00:01Z",
        ),
        *original_pair(
            300,
            "lead",
            "finalize-archive",
            "LIFECYCLE_COMPLETE",
            "lifecycle-complete",
            merge,
            merge,
            merge,
            "terminal",
            "ACTION_RESULT",
            "2026-01-03T00:00:00Z",
            "2026-01-03T00:00:01Z",
        ),
    )
    host.reviews = ()
    host.calls.clear()
    reader = host.reader()
    observed = reader.evidence(prior)
    assert not host.calls
    assert observed.formal_terminal is True, observed.formal_terminal
