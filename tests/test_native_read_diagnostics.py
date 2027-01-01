"""Caller-visible native read diagnostics; controlled native seams, no egress."""

import unittest

from investment_strategy.scheduled_agent_effects import (
    NativeWorkWriter,
    NativeWriteResult,
    observe_native_branch,
)
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    ConnectorReadUnavailable,
    run_normal_wake,
)
from investment_strategy.workflow_dispatch import Native, WakeResult
from tests.test_native_review_current import Host


class ReadDiagnostics(unittest.TestCase):
    def test_repository_permission_failure(self) -> None:
        host = Host()
        reads: list[str] = []
        performed: list[bool] = []

        def get(url: str) -> Native:
            reads.append(url)
            return {
                "isError": True,
                "status": 403,
                "body": {"message": "Resource not accessible by integration"},
                "headers": {"X-GitHub-Request-Id": "ABCD:0123", "X-RateLimit-Remaining": "19"},
            }

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: performed.append(True),
        )
        self.assertEqual((result.reason, result.selected), ("incomplete", None))
        self.assertEqual((reads, performed, host.calls), ([host.root], [], []))
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.url, diagnostic.kind, diagnostic.status), (host.root, "access", 403)
        )
        self.assertEqual((diagnostic.attempts, diagnostic.outcome), (1, "not-retried"))
        self.assertIn(("x-github-request-id", "ABCD:0123"), diagnostic.headers)
        self.assertEqual(diagnostic.body_message, "Resource not accessible by integration")

    def test_malformed_identity_is_not_transport_failure(self) -> None:
        host = Host()
        reads: list[str] = []

        def get(url: str) -> Native:
            reads.append(url)
            return {
                "isError": False,
                "structuredContent": {
                    "url": url,
                    "content": '{"full_name":"wrong","default_branch":"main"}',
                },
            }

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        self.assertEqual((result.reason, result.selected, host.calls), ("incomplete", None, []))
        self.assertEqual(reads, [host.root])
        (diagnostic,) = result.read_diagnostics
        self.assertEqual((diagnostic.url, diagnostic.kind), (host.root, "invalid-evidence"))

    def test_recovered_read_preserves_attempts_and_selection(self) -> None:
        host = Host()
        attempts: list[str] = []

        def get(url: str) -> Native:
            if url == host.root and not attempts:
                attempts.append(url)
                return {"isError": True, "status": 503}
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        assert result.selected is not None
        self.assertEqual((result.reason, result.selected.issue_number), ("selected", 1))
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.kind, diagnostic.status, diagnostic.attempts, diagnostic.outcome),
            ("transient", 503, 2, "recovered"),
        )
        self.assertEqual(diagnostic.waited_seconds, 0.25)

    def test_budget_stops_retry_without_inventing_absence(self) -> None:
        host = Host()
        reads: list[str] = []

        def get(url: str) -> Native:
            reads.append(url)
            return {"isError": True, "status": 429, "headers": {"Retry-After": "999999"}}

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        self.assertEqual((result.reason, result.selected), ("incomplete", None))
        self.assertEqual(reads, [host.root])
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.kind, diagnostic.attempts, diagnostic.outcome),
            ("rate-limit", 1, "budget-stopped"),
        )

    def test_affected_qualification_does_not_block_independent_work(self) -> None:
        host = Host()

        def get(url: str) -> Native:
            if url == host.root + "/pulls/503":
                return {
                    "isError": True,
                    "status": 403,
                    "body": {"message": "Resource not accessible by integration"},
                }
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        assert result.selected is not None
        self.assertEqual((result.reason, result.selected.issue_number), ("selected", 2))
        (diagnostic,) = result.read_diagnostics
        self.assertEqual((diagnostic.url, diagnostic.kind), (host.root + "/pulls/503", "access"))
        self.assertFalse(host.calls)

    def test_writer_read_outcomes_scoped_to_affected_operation(self) -> None:
        def check_case(phase: str, expected_executes: int) -> None:
            with self.subTest(phase=phase):
                host = Host()
                performing = False
                results: list[NativeWriteResult] = []

                def get(url: str) -> Native:
                    if (
                        performing
                        and "/issues/1/comments?" in url
                        and (phase == "precondition" or host.calls)
                    ):
                        return {
                            "isError": True,
                            "status": 403,
                            "body": {"message": "Resource not accessible by integration"},
                        }
                    return host.get(url)

                def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
                    nonlocal performing
                    performing = True
                    assert wake.selected is not None
                    self.assertEqual(wake.selected.issue_number, 1)
                    results.append(writer.evidence(wake.selected, "Current material evidence"))

                wake = run_normal_wake(
                    "wake",
                    source_revision=host.base,
                    get=get,
                    execute=host.execute,
                    qualify=host.assess,
                    idle_policy=lambda _: False,
                    authorize=lambda *_: True,
                    review_sources=host.source,
                    perform=perform,
                )
                self.assertFalse(wake.read_diagnostics)
                (result,) = results
                self.assertEqual(result.status, "unknown")
                self.assertEqual(len(host.calls), expected_executes)
                (diagnostic,) = result.read_diagnostics
                self.assertEqual((diagnostic.phase, diagnostic.kind), (phase, "access"))
                self.assertIn("/issues/1/comments?", diagnostic.url)
                if phase == "postcondition":
                    self.assertEqual(result.response, {"isError": False})
                else:
                    self.assertIsNone(result.response)

        for phase, expected_executes in (("precondition", 0), ("postcondition", 1)):
            check_case(phase, expected_executes)

    def test_caught_dependency_and_chooser_comments_failures_remain_local(self) -> None:
        from tests.test_native_current_work import blocker

        def check_case(mode: str) -> None:
            with self.subTest(mode=mode):
                host = Host()
                if mode == "dependency":
                    host.declarations[1] = (blocker(1, 42, "Blocked by: #999"),)
                comments = 0
                failed: list[str] = []

                def get(url: str) -> Native:
                    nonlocal comments
                    if "/issues/1/comments?" in url:
                        comments += 1
                    if (mode == "dependency" and url.endswith("/issues/999")) or (
                        mode == "chooser-comments"
                        and "/issues/1/comments?" in url
                        and comments == 2
                    ):
                        failed.append(url)
                        return {"isError": True}
                    return host.get(url)

                result = run_normal_wake(
                    "wake",
                    source_revision=host.base,
                    get=get,
                    execute=host.execute,
                    qualify=host.assess,
                    idle_policy=lambda _: False,
                    authorize=lambda *_: True,
                    review_sources=host.source,
                    perform=lambda *_: None,
                )
                assert result.selected is not None
                self.assertEqual((result.reason, result.selected.issue_number), ("selected", 2))
                (diagnostic,) = result.read_diagnostics
                self.assertEqual(
                    (diagnostic.url, diagnostic.kind, diagnostic.attempts),
                    (failed[0], "unknown", 1),
                )
                self.assertEqual(len(failed), 1)

        for mode in ("dependency", "chooser-comments"):
            check_case(mode)

    def test_duplicate_global_list_is_incomplete(self) -> None:
        import json

        host = Host()

        def get(url: str) -> Native:
            if "/issues?state=open" in url:
                return {
                    "isError": False,
                    "structuredContent": {
                        "url": url,
                        "content": json.dumps([host.rows[0], host.rows[0]]),
                    },
                }
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        self.assertEqual((result.reason, result.selected), ("incomplete", None))
        (diagnostic,) = result.read_diagnostics
        self.assertIn("page=1", diagnostic.url)
        self.assertEqual(diagnostic.kind, "invalid-evidence")

    def test_selection_diagnostic_does_not_leak_to_writer_success(self) -> None:
        host = Host()
        observed: list[NativeWriteResult] = []

        def get(url: str) -> Native:
            if "/issues/2/comments?" in url:
                return {"isError": True}
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected is not None
            observed.append(writer.evidence(wake.selected, "Current evidence"))

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        assert result.selected is not None
        self.assertEqual((result.reason, result.selected.issue_number), ("selected", 1))
        self.assertTrue(result.read_diagnostics)
        (writer_result,) = observed
        self.assertEqual(writer_result.status, "observed")
        self.assertFalse(writer_result.read_diagnostics)
        self.assertEqual(len(host.calls), 1)

    def test_save_candidate_public_precondition_retains_read(self) -> None:
        host = Host()
        performing = False
        results: list[NativeWriteResult] = []

        def get(url: str) -> Native:
            if performing and "/git/commits/" in url:
                return {
                    "isError": True,
                    "status": 403,
                    "body": {"message": "Resource not accessible by integration"},
                }
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            nonlocal performing
            performing = True
            assert wake.selected
            results.append(
                writer.save_candidate(
                    wake.selected,
                    parent=host.base,
                    tree=host.data["head"]["tree"],
                    commit=host.head,
                )
            )

        wake = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        self.assertEqual(wake.reason, "selected")
        (result,) = results
        self.assertEqual(result.status, "unknown")
        self.assertFalse(host.calls)
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.phase, diagnostic.effect_operation, diagnostic.kind),
            ("precondition", "save_candidate", "access"),
        )
        self.assertIn("/git/commits/", diagnostic.url)

    def test_mixed_retry_keeps_bounded_attempt_evidence(self) -> None:
        host = Host()
        errors = [
            {
                "isError": True,
                "status": 429,
                "headers": {"Retry-After": "0", "X-GitHub-Request-Id": "ABCD:1234"},
            },
            {"isError": True, "status": 503, "headers": {"X-GitHub-Request-Id": "EEEE:1234"}},
        ]

        def get(url: str) -> Native:
            if url == host.root and errors:
                return errors.pop(0)
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        self.assertEqual(result.reason, "selected")
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.attempts, diagnostic.waited_seconds, diagnostic.outcome),
            (3, 0.5, "recovered"),
        )
        first, second = diagnostic.transport_failures
        self.assertEqual((first.attempt, first.kind, first.status), (1, "rate-limit", 429))
        self.assertIn(("retry-after", "0"), first.headers)
        self.assertIn(("x-github-request-id", "ABCD:1234"), first.headers)
        self.assertEqual((second.attempt, second.kind, second.status), (2, "transient", 503))
        self.assertIn(("x-github-request-id", "EEEE:1234"), second.headers)

    def test_retry_then_malformed_payload_is_not_recovered(self) -> None:
        host = Host()
        calls: list[str] = []

        def get(url: str) -> Native:
            calls.append(url)
            if len(calls) == 1:
                return {"isError": True, "status": 503}
            return {"isError": False, "structuredContent": {"url": url, "content": "{"}}

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        self.assertEqual((result.reason, len(calls)), ("incomplete", 2))
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.kind, diagnostic.outcome, diagnostic.attempts, diagnostic.waited_seconds),
            ("invalid-evidence", "invalid-evidence", 2, 0.25),
        )
        self.assertEqual(diagnostic.transport_failures[0].kind, "transient")

    def test_mutation_error_class_survives_failed_readback(self) -> None:
        host = Host()
        calls: list[str] = []
        results: list[NativeWriteResult] = []
        denied: Native = {
            "isError": True,
            "status": 403,
            "body": {"message": "Resource not accessible by integration"},
        }

        def execute(operation: str, _args: dict[str, object]) -> Native:
            calls.append(operation)
            return denied

        def get(url: str) -> Native:
            if calls and "/issues/1/comments?" in url:
                return {"isError": True, "status": 404}
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected
            results.append(writer.evidence(wake.selected, "Current evidence"))

        run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        (result,) = results
        self.assertEqual(
            (result.status, result.response, result.error_kind), ("unknown", denied, "access")
        )
        self.assertEqual(calls, ["add_comment_to_issue"])
        (diagnostic,) = result.read_diagnostics
        self.assertEqual((diagnostic.status, diagnostic.phase), (404, "postcondition"))

    def test_branch_diagnostic_requires_complete_qualified_fallback(self) -> None:
        host = Host()
        ref = host.root + "/git/ref/heads/agent/candidate"
        page = host.root + "/branches?per_page=100&page=1"
        for complete in (True, False):
            with self.subTest(complete=complete):

                def get(url: str, complete: bool = complete) -> Native:
                    if url == ref:
                        return {"isError": True, "status": 404}
                    if url == page and complete:
                        return {
                            "isError": False,
                            "structuredContent": {"url": url, "content": "[]"},
                        }
                    return {"isError": True, "status": 403}

                reader = ConnectorCurrentReader(
                    repository=host.root.split("/repos/")[1],
                    source_revision=host.base,
                    get=get,
                    qualify=host.assess,
                    idle_policy=lambda _: False,
                )
                if complete:
                    self.assertIsNone(observe_native_branch(reader, "agent/candidate"))
                else:
                    with self.assertRaises(ConnectorReadUnavailable):
                        observe_native_branch(reader, "agent/candidate")
                direct = reader.read_diagnostics[0]
                self.assertEqual(
                    (direct.url, direct.status, direct.outcome), (ref, 404, "not-retried")
                )
                self.assertEqual(direct.resolved_by, host.root + "/branches?" if complete else None)
                self.assertEqual(direct.unresolved, not complete)
                if not complete:
                    self.assertTrue(reader.read_diagnostics[1].unresolved)

    def test_malformed_envelope_and_final_hard_refusal(self) -> None:
        def check_case(response: Native) -> None:
            with self.subTest(response=response):
                host = Host()
                reads: list[str] = []

                def get(url: str) -> Native:
                    reads.append(url)
                    structured = response["structuredContent"]
                    assert isinstance(structured, dict)
                    return {**response, "structuredContent": {**structured, "url": url}}

                result = run_normal_wake(
                    "wake",
                    source_revision=host.base,
                    get=get,
                    execute=host.execute,
                    qualify=host.assess,
                    idle_policy=lambda _: False,
                    authorize=lambda *_: True,
                    perform=lambda *_: self.fail("unexpected perform"),
                )
                (diagnostic,) = result.read_diagnostics
                self.assertEqual(
                    (diagnostic.kind, diagnostic.attempts, len(reads)), ("invalid-evidence", 1, 1)
                )

        for response in (
            {"structuredContent": {"url": "irrelevant", "content": "{}"}},
            {
                "isError": False,
                "structuredContent": {
                    "truncated": True,
                    "content": (
                        '{"full_name":"royhsu-work/investment-strategy","default_branch":"main"}'
                    ),
                },
            },
        ):
            check_case(response)

        host = Host()
        replies: list[Native] = [
            {"isError": True, "status": 429, "headers": {"Retry-After": "0"}},
            {"isError": True, "status": 429, "headers": {"Retry-After": "0"}},
            {
                "isError": True,
                "status": 403,
                "body": {"message": "Resource not accessible by integration"},
            },
        ]

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=lambda _: replies.pop(0),
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.kind, diagnostic.outcome, diagnostic.attempts), ("access", "not-retried", 3)
        )

    def test_wrong_immutable_sha_is_affected_evidence_not_transport(self) -> None:
        import json

        host = Host()
        wrong_url = host.root + "/git/commits/" + host.head

        def get(url: str) -> Native:
            if url == wrong_url:
                return {
                    "isError": False,
                    "structuredContent": {
                        "url": url,
                        "content": json.dumps(
                            {
                                "sha": "0" * 40,
                                "tree": {"sha": host.data["head"]["tree"]},
                                "parents": host.data["head"]["parents"],
                            }
                        ),
                    },
                }
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        assert result.selected
        self.assertEqual(result.selected.issue_number, 2)
        (diagnostic,) = result.read_diagnostics
        self.assertEqual((diagnostic.url, diagnostic.kind), (wrong_url, "invalid-evidence"))

    def test_wrong_dependency_issue_number_is_not_absence(self) -> None:
        import json

        from tests.test_native_current_work import blocker, issue

        host = Host()
        host.declarations[1] = (blocker(1, 42, "Blocked by: #999"),)
        wrong_url = host.root + "/issues/999"

        def get(url: str) -> Native:
            if url == wrong_url:
                return {
                    "isError": False,
                    "structuredContent": {
                        "url": url,
                        "content": json.dumps(issue(100, closed=True)),
                    },
                }
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        assert result.selected
        self.assertEqual(result.selected.issue_number, 2)
        (diagnostic,) = result.read_diagnostics
        self.assertEqual((diagnostic.url, diagnostic.kind), (wrong_url, "invalid-evidence"))

    def test_idle_intake_early_precondition_retains_diagnostic(self) -> None:
        host = Host()
        host.rows = ()
        performing = False
        results: list[NativeWriteResult] = []

        def get(url: str) -> Native:
            if performing and url == host.root:
                return {
                    "isError": True,
                    "status": 403,
                    "body": {"message": "Resource not accessible by integration"},
                }
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            nonlocal performing
            performing = True
            results.append(
                writer.create_idle_intake(
                    wake,
                    source="repository:bounded",
                    title="audit",
                    body="Change: unset\nSource: repository:bounded",
                )
            )

        wake = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: True,
            authorize=lambda *_: True,
            authorize_idle_intake=lambda *_: True,
            perform=perform,
        )
        self.assertEqual(wake.reason, "idle")
        (result,) = results
        self.assertEqual(result.status, "unknown")
        self.assertFalse(host.calls)
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.phase, diagnostic.effect_operation), ("precondition", "create_idle_intake")
        )

    def test_related_issue_suffix_retains_applied_effect_and_response(self) -> None:
        from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader
        from investment_strategy.workflow_dispatch import CurrentEvidence
        from tests.test_native_current_work import blocker, issue

        class RelatedHost(Host):
            def __init__(self) -> None:
                super().__init__()
                self.rows = (issue(1), issue(2))
                self.declarations[1] = (
                    blocker(
                        1,
                        42,
                        "Required-Defer: preserve audit\n"
                        "Affected-Dependents: none\nPrerequisites: #2",
                    ),
                )

            def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
                number = row["number"]
                assert isinstance(number, int)
                return self.facts[number]

            def read_native(self, path: str) -> object:
                if path == "/issues/3":
                    return self.issue(3)
                return super().read_native(path)

        host = RelatedHost()
        count = 0
        results: list[NativeWriteResult] = []

        def get(url: str) -> Native:
            nonlocal count
            if host.calls and "/issues/3/comments?" in url:
                count += 1
                if count == 2:
                    return {
                        "isError": True,
                        "status": 403,
                        "body": {"message": "Resource not accessible by integration"},
                    }
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected and wake.selected.role == "lead"
            results.append(
                writer.create_related_issue(
                    wake.selected,
                    title="audit",
                    body="Change: unset\nSource: #1\nDefer-Decision: issuecomment:42",
                )
            )

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        self.assertEqual(result.reason, "selected")
        (writer_result,) = results
        self.assertEqual(
            (writer_result.status, writer_result.response), ("unknown", {"isError": False})
        )
        self.assertEqual([operation for operation, _ in host.calls], ["create_issue"])
        self.assertEqual(
            writer_result.completed_effects, ({"operation": "create_issue", "identity": 3},)
        )
        (diagnostic,) = writer_result.read_diagnostics
        self.assertEqual(
            (diagnostic.phase, diagnostic.effect_operation),
            ("precondition", "add_comment_to_issue"),
        )
        self.assertEqual(writer_result.response_operation, "create_issue")

    def test_materialize_early_read_and_next_writer_call_are_isolated(self) -> None:
        host = Host()
        fault = False
        results: list[NativeWriteResult] = []

        def get(url: str) -> Native:
            if fault and "/git/commits/" in url:
                return {
                    "isError": True,
                    "status": 403,
                    "body": {"message": "Resource not accessible by integration"},
                }
            return host.get(url)

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            nonlocal fault
            assert wake.selected
            fault = True
            results.append(
                writer.materialize_candidate(
                    wake.selected,
                    parent=host.head,
                    tree=host.data["head"]["tree"],
                    files=(),
                    message="candidate",
                )
            )
            self.assertFalse(host.calls)
            fault = False
            results.append(writer.evidence(wake.selected, "Current source evidence"))

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
        )
        self.assertEqual(result.reason, "selected")
        materialize, observed = results
        self.assertEqual(materialize.status, "unknown")
        (diagnostic,) = materialize.read_diagnostics
        self.assertEqual(
            (diagnostic.phase, diagnostic.effect_operation),
            ("precondition", "materialize_candidate"),
        )
        self.assertEqual(observed.status, "observed")
        self.assertFalse(observed.read_diagnostics)
        self.assertEqual([operation for operation, _ in host.calls], ["add_comment_to_issue"])

    def test_immutable_mutation_class_and_readback_are_distinct(self) -> None:
        from investment_strategy.scheduled_agent_effects import NativeFileEdit
        from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader
        from investment_strategy.workflow_dispatch import CurrentEvidence

        class FreshHost(Host):
            def assess(self, row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
                number = row["number"]
                return CurrentEvidence(
                    True,
                    f"issue:{number}",
                    "candidate" if number == 1 else None,
                    research_adequate=True,
                )

            def read_native(self, path: str) -> object:
                if path.startswith(("/pulls?", "/branches?")):
                    return []
                if path == "/git/ref/heads/agent/candidate":
                    raise ValueError(path)
                return super().read_native(path)

        host = FreshHost()
        calls: list[str] = []
        results: list[NativeWriteResult] = []
        denied: Native = {
            "isError": True,
            "status": 403,
            "body": {"message": "Resource not accessible by integration"},
        }

        def execute(operation: str, _args: dict[str, object]) -> Native:
            calls.append(operation)
            return denied

        def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
            assert wake.selected and wake.selected.role == "lead"
            results.append(
                writer.materialize_candidate(
                    wake.selected,
                    parent=host.base,
                    tree="1" * 40,
                    files=(NativeFileEdit("openspec/changes/candidate/new.md", None, "new"),),
                    message="candidate",
                )
            )

        wake = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=perform,
            ref_update_protected=lambda *_: True,
        )
        self.assertEqual(wake.reason, "selected")
        (result,) = results
        self.assertEqual(
            (result.status, result.response, result.error_kind), ("unknown", denied, "access")
        )
        self.assertEqual(calls, ["create_tree"])
        tree_reads = [d for d in result.read_diagnostics if "/git/trees/" in d.url]
        self.assertEqual(
            [(d.phase, d.effect_operation) for d in tree_reads],
            [("precondition", "create_tree"), ("postcondition", "create_tree")],
        )
        self.assertEqual(result.response_operation, "create_tree")

    def test_moved_valid_ref_after_transport_recovery_is_not_invalid_evidence(self) -> None:
        import json

        host = Host()
        pin_reads = 0
        ref_url = host.root + "/git/ref/heads/main"

        def get(url: str) -> Native:
            nonlocal pin_reads
            if url == ref_url:
                pin_reads += 1
                if pin_reads == 3:
                    return {"isError": True, "status": 503}
                if pin_reads == 4:
                    return {
                        "isError": False,
                        "structuredContent": {
                            "url": url,
                            "content": json.dumps(
                                {
                                    "ref": "refs/heads/main",
                                    "object": {"sha": "f" * 40},
                                }
                            ),
                        },
                    }
            return host.get(url)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: self.fail("unexpected perform"),
        )
        self.assertEqual((result.reason, result.selected, pin_reads), ("incomplete", None, 4))
        self.assertFalse(host.calls)
        (diagnostic,) = result.read_diagnostics
        self.assertEqual(
            (diagnostic.kind, diagnostic.outcome, diagnostic.attempts),
            ("transient", "recovered", 2),
        )

    def test_invalid_local_source_argument_does_not_invent_get(self) -> None:
        from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader
        from investment_strategy.workflow_dispatch import CurrentEvidence

        host = Host()

        def qualify(row: Native, reader: ConnectorCurrentReader) -> CurrentEvidence:
            if row["number"] == 1:
                reader.read_source("invalid", "../invalid")
            return host.assess(row, reader)

        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=qualify,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            perform=lambda *_: None,
        )
        assert result.selected
        self.assertEqual(result.selected.issue_number, 2)
        self.assertFalse(result.read_diagnostics)
        self.assertFalse(any("invalid" in url for url in host.native_reads))

    def test_save_refusal_uses_qualified_alternative_observation(self) -> None:
        import json
        from dataclasses import replace

        from investment_strategy.native_review_work import ReviewSource, persist_review
        from investment_strategy.scheduled_agent_work_mode_wake import manual_wake

        def check_case(case: str) -> None:
            with self.subTest(case=case):
                host = Host()
                ref_url = host.root + "/git/ref/heads/agent/candidate"
                page_url = host.root + "/branches?per_page=100&page=1"
                denied: Native = {
                    "isError": True,
                    "status": 403,
                    "body": {"message": "Resource not accessible by integration"},
                    "headers": {"X-GitHub-Request-Id": "fixture-denial"},
                }
                entered: list[str] = []
                authorizations: list[str] = []
                post_reads: list[str] = []

                def get(url: str) -> Native:
                    if entered and url == ref_url:
                        post_reads.append(url)
                        if case == "missing":
                            return {"isError": True, "status": 404}
                        if case == "transient":
                            return {"isError": True, "status": 503}
                        if case == "wrong-domain":
                            value = {
                                "ref": "refs/heads/other",
                                "object": {"sha": host.head, "type": "commit"},
                            }
                            content = json.dumps(value)
                        else:
                            content = "{"
                        return {
                            "isError": False,
                            "structuredContent": {
                                "url": url + "-other" if case == "wrong-envelope" else url,
                                "content": content,
                            },
                        }
                    if entered and url == page_url:
                        post_reads.append(url)
                        if case == "incomplete":
                            return {"isError": True, "status": 403}
                        return {
                            "isError": False,
                            "structuredContent": {
                                "url": url,
                                "content": json.dumps(
                                    [
                                        {
                                            "name": "agent/candidate",
                                            "commit": {
                                                "sha": "invalid"
                                                if case == "invalid-target"
                                                else host.head
                                            },
                                        }
                                    ]
                                ),
                            },
                        }
                    return host.get(url)

                def execute(operation: str, args: dict[str, object]) -> Native:
                    if operation == "update_ref":
                        entered.append(operation)
                        self.assertEqual(args["expected_sha"], host.head)
                        self.assertFalse(args["force"])
                        return denied
                    return host.execute(operation, args)

                def authorize(
                    _selected: object, _row: object, _facts: object, operation: str, _args: object
                ) -> bool:
                    if operation == "update_ref":
                        authorizations.append(operation)
                    return host.authorized

                reader = ConnectorCurrentReader(
                    repository=host.root.split("/repos/")[1],
                    source_revision=host.base,
                    get=get,
                    qualify=host.assess,
                    idle_policy=lambda _: False,
                    review_sources=host.source,
                )
                writer = NativeWorkWriter(
                    reader,
                    execute,
                    authorize,
                    ref_update_protected=lambda *args: args[2] == host.head,
                )
                selected = manual_wake("manual", reader).selected
                assert selected and selected.skill == "openspec-review"
                prior = host.head
                report = ReviewSource(
                    0,
                    "Independent review of approved scope.",
                    "author",
                    "reviewer",
                    1,
                    503,
                    "candidate",
                    host.base,
                    prior,
                    "semantic",
                    "PASS",
                )
                posted = persist_review(
                    writer,
                    selected,
                    report,
                    author_source="author",
                    reviewer_source="reviewer",
                )
                assert posted.status == "observed" and isinstance(posted.identity, int)
                host.reviews = (replace(report, comment_id=posted.identity),)
                implementation = manual_wake("manual", reader).selected
                assert implementation and implementation.skill == "implementation"
                result = writer.save_candidate(
                    implementation,
                    parent=prior,
                    tree=host.data["checked"]["tree"],
                    commit=host.data["checked"]["sha"],
                )
                self.assertEqual(entered, ["update_ref"])
                self.assertEqual(authorizations, entered)
                self.assertEqual(host.head, prior)
                self.assertEqual((result.error_kind, result.response), ("access", denied))
                if case in ("wrong-domain", "incomplete", "invalid-target"):
                    self.assertEqual(result.status, "unknown")
                    self.assertIsNone(result.observation)
                    if case == "wrong-domain":
                        self.assertEqual(post_reads, [ref_url])
                    else:
                        self.assertTrue(result.read_diagnostics[0].unresolved)
                else:
                    self.assertEqual(result.status, "absent")
                    assert result.observation is not None
                    self.assertTrue(result.observation.entered)
                    self.assertEqual(result.observation.predicate, "explicit_negative_response")
                    self.assertEqual(result.observation.authority_data["observed_ref"], prior)
                    (diagnostic,) = result.read_diagnostics
                    self.assertEqual(diagnostic.resolved_by, host.root + "/branches?")
                    self.assertFalse(diagnostic.unresolved)
                    if case == "transient":
                        self.assertEqual(
                            (diagnostic.attempts, diagnostic.outcome), (3, "exhausted")
                        )
                        self.assertEqual(post_reads, [ref_url] * 3 + [page_url])
                    else:
                        self.assertEqual(post_reads, [ref_url, page_url])
                    if case in ("malformed-json", "wrong-envelope"):
                        self.assertEqual(diagnostic.kind, "invalid-evidence")
                        self.assertIsNotNone(diagnostic.malformed_response)

        for case in (
            "missing",
            "transient",
            "malformed-json",
            "wrong-envelope",
            "wrong-domain",
            "incomplete",
            "invalid-target",
        ):
            check_case(case)
