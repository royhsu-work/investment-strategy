"""Selected semantic owners receive source-qualified native diagnostics."""

from dataclasses import asdict

from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_work_mode_wake import run_normal_wake
from investment_strategy.workflow_dispatch import WakeResult
from tests.test_native_current_work import REPO
from tests.test_native_review_current import Host


class FailedStrict(Host):
    exact_checkout = True

    def read_native(self, path: str) -> object:
        if path == "/actions/jobs/91/logs":
            checkout = self.head if self.exact_checkout else self.base
            return (
                f"validation_target_repository={REPO}\n"
                f"validation_target_sha={self.head}\nvalidator_checkout_head={checkout}\n"
                "Run openspec validate --all --strict --json --no-interactive\n"
                '{"totals":{"passed":0,"failed":1},"results":'
                '[{"name":"candidate","issues":[{"message":"Missing requirement scenario"}]}]}'
            )
        observed = super().read_native(path)
        if path == "/actions/runs/90/attempts/1":
            assert isinstance(observed, dict)
            observed["conclusion"] = "failure"
        if path.startswith("/actions/runs/90/attempts/1/jobs"):
            assert isinstance(observed, dict)
            job = observed["jobs"][0]
            job["conclusion"] = "failure"
            job["steps"][-1]["conclusion"] = "failure"
        return observed


def test_exact_strict_failure_reaches_selected_lead_not_unqualified_checkout() -> None:
    host = FailedStrict()
    recipients: list[WakeResult] = []

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        recipients.append(wake)

    for exact in (False, True):
        host.exact_checkout = exact
        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: False,
            review_sources=host.source,
            perform=perform,
        )
        assert recipients[-1] == result
        selected = result.selected
        assert selected is not None
        if not exact:
            # Work 1 cannot attribute a failure to its approved target from
            # this log; the unaffected Work 2 remains the lawful recipient.
            assert selected.issue_number == 2
            assert not asdict(recipients[-1]).get("validation_diagnostics", ())
            continue
        assert (selected.issue_number, selected.role, selected.skill, selected.head) == (
            1,
            "lead",
            "openspec-change",
            host.head,
        )
        # Read the actual public callback payload, not an isolated parser.
        # Reflect the object rather than importing a not-yet-implemented type,
        # so the baseline executes and fails at the missing behavior.
        diagnostics = asdict(recipients[-1]).get("validation_diagnostics", ())
        assert len(diagnostics) == 1, "selected Lead lacks exact Strict failure observation"
        observed = diagnostics[0]
        expected = {
            "revision": host.head,
            "definition_revision": host.head,
            "run_id": 90,
            "run_attempt": 1,
            "job_id": 91,
            "failed_step": "Validate all OpenSpec artifacts",
            "log_path": "/actions/jobs/91/logs",
        }
        assert {key: observed.get(key) for key in expected} == expected
    assert len(recipients) == 2
    assert sum("/issues?state=open" in path for path in host.native_reads) == 2
    assert not host.calls
