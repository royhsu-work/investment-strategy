"""Selected semantic owners receive source-qualified native diagnostics."""

import json
from dataclasses import asdict, replace

from investment_strategy.native_review_work import ReviewSource, persist_review
from investment_strategy.scheduled_agent_effects import NativeWorkWriter
from investment_strategy.scheduled_agent_validation_resource import NativeValidationDiagnostic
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


def test_strict_bulk_report_delivers_aggregate_failure_to_exact_selected_owner() -> None:
    """OpenSpec 1.9.0 bulk summary has independent type and aggregate counts."""

    def mixed_report(failed_type: str) -> str:
        items = [
            {
                "id": name,
                "type": kind,
                "valid": kind != failed_type,
                "issues": (
                    [{"level": "ERROR", "path": "spec.md", "message": "Missing scenario"}]
                    if kind == failed_type
                    else []
                ),
                "durationMs": 1,
            }
            for name, kind in (("candidate", "change"), ("existing", "spec"))
        ]
        return json.dumps(
            {
                "items": items,
                "summary": {
                    "totals": {"items": 2, "passed": 1, "failed": 1},
                    "byType": {
                        kind: {
                            "items": 1,
                            "passed": int(kind != failed_type),
                            "failed": int(kind == failed_type),
                        }
                        for kind in ("change", "spec")
                    },
                },
                "version": "1.0",
            },
            indent=2,
        )

    class BulkStrict(FailedStrict):
        report = ""
        exact_checkout = True

        def read_native(self, path: str) -> object:
            observed = super().read_native(path)
            if path != "/actions/jobs/91/logs":
                return observed
            assert isinstance(observed, str)
            prefix = observed.split("{", 1)[0]
            # Native Actions decorates each line, including pretty JSON output.
            return "\n".join(
                "2026-01-01T00:00:00.0000000Z " + line
                for line in (
                    prefix + self.report + "\n##[error]Process completed with exit code 1."
                ).splitlines()
            )

    change_failed = mixed_report("change")
    spec_failed = mixed_report("spec")
    passed = json.loads(change_failed)
    passed["summary"]["totals"] = {"items": 2, "passed": 2, "failed": 0}
    cases = (
        ("change failure", change_failed, True, True),
        ("spec failure", spec_failed, True, True),
        ("wrong checkout", change_failed, False, False),
        ("aggregate not failed", json.dumps(passed), True, False),
        ("truncated report", change_failed[:-1], True, False),
        ("ambiguous reports", change_failed + "\n" + spec_failed, True, False),
        ("no aggregate", '{"summary":{"byType":{"change":{"failed":1}}}}', True, False),
    )
    actual = []
    expected = []
    recipients: list[WakeResult] = []
    for name, report, exact, qualified in cases:
        host = BulkStrict()
        host.report, host.exact_checkout = report, exact
        recipients.clear()
        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: False,
            review_sources=host.source,
            perform=lambda wake, writer: recipients.append(wake),
        )
        assert recipients == [result]
        assert result.selected is not None
        actual.append(
            (
                name,
                result.selected.issue_number,
                result.selected.role,
                result.selected.skill,
                result.validation_diagnostics,
            )
        )
        expected.append(
            (
                name,
                1 if qualified else 2,
                "lead",
                "openspec-change" if qualified else "openspec-explore",
                (
                    NativeValidationDiagnostic(
                        revision=host.head,
                        definition_revision=host.head,
                        run_id=90,
                        run_attempt=1,
                        job_id=91,
                        failed_step="Validate all OpenSpec artifacts",
                        log_path="/actions/jobs/91/logs",
                    ),
                )
                if qualified
                else (),
            )
        )
        assert not host.calls
    assert actual == expected


class QualityDiagnosticHost(Host):
    """Same real Git candidate lineage, native-shaped fail-fast job resources."""

    failed_step = ""
    quality_run_id = 100

    def read_native(self, path: str) -> object:
        # A new revision has its own run identity; earlier run is never reused.
        translated = path.replace(
            f"/actions/runs/{self.quality_run_id}/", "/actions/runs/100/"
        ).replace(f"/actions/jobs/{self.quality_run_id + 1}/logs", "/actions/jobs/101/logs")
        observed = super().read_native(translated)
        if path.startswith("/actions/workflows/quality.yml/runs?"):
            assert isinstance(observed, dict)
            observed["workflow_runs"][0]["id"] = self.quality_run_id
        if translated == "/actions/runs/100/attempts/1":
            assert isinstance(observed, dict)
            observed["id"] = self.quality_run_id
            if self.failed_step:
                observed["conclusion"] = "failure"
        if translated.startswith("/actions/runs/100/attempts/1/jobs"):
            assert isinstance(observed, dict)
            job = observed["jobs"][0]
            job["run_id"] = self.quality_run_id
            job["id"] = self.quality_run_id + 1
            if self.failed_step:
                job["conclusion"] = "failure"
                failed = False
                for step in job["steps"]:
                    if step["name"] == self.failed_step:
                        step["conclusion"] = "failure"
                        failed = True
                    else:
                        step["conclusion"] = "skipped" if failed else "success"
        if translated == "/actions/jobs/101/logs":
            assert isinstance(observed, str)
            observed = observed.replace(
                "quality_run_id=100", f"quality_run_id={self.quality_run_id}"
            )
            # Native fixture's exact receipt is emitted before a tooling failure.
            if self.failed_step == "Run tests":
                observed += "\nFAILED tests/test_sample.py::test_observe - AssertionError"
        return observed


def test_incomplete_candidate_owner_receives_exact_quality_and_preserves_completion_gate() -> None:
    host = QualityDiagnosticHost()
    host.head = host.data["broken"]["sha"]
    recipients: list[WakeResult] = []
    phase = "review"

    def perform(wake: WakeResult, writer: NativeWorkWriter) -> None:
        recipients.append(wake)
        selected = wake.selected
        assert selected is not None
        if phase == "review":
            assert selected.skill == "openspec-review"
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
        elif phase in ("save-red", "save-green"):
            target = host.data["red" if phase == "save-red" else "green"]
            saved = writer.save_candidate(
                selected,
                parent=host.head,
                tree=target["tree"],
                commit=target["sha"],
                test_only=phase == "save-red",
            )
            assert saved.status == "observed"

    def wake() -> WakeResult:
        result = run_normal_wake(
            "wake",
            source_revision=host.base,
            get=host.get,
            execute=host.execute,
            qualify=host.assess,
            idle_policy=lambda _: False,
            authorize=lambda *_: True,
            review_sources=host.source,
            ref_update_protected=lambda *args: args[2] == host.head,
            perform=perform,
        )
        assert result == recipients[-1]
        return result

    wake()
    phase = "save-red"
    wake()
    red = host.data["red"]["sha"]
    assert host.head == red
    phase = "observe"
    before = len(host.calls)
    for quality, step, outcome in (
        ("pending", "", "PENDING"),
        ("pass", "Run astral-sh/setup-uv@v6", "NO_VERDICT"),
        ("pass", "Mypy", "STATIC_STEP_FAILURE"),
        ("wrong-checkout", "Run tests", "INDETERMINATE"),
        ("pytest-failure", "Run tests", "PYTEST_STEP_FAILURE"),
        ("pass", "", "PASS"),
    ):
        host.quality, host.failed_step = quality, step
        result = wake()
        selected = result.selected
        assert selected and (selected.issue_number, selected.skill, selected.head) == (
            1,
            "implementation",
            red,
        )
        observations = asdict(result).get("validation_diagnostics", ())
        assert len(observations) == 1, "selected Executor lacks current Quality attempt"
        observed = observations[0]
        assert observed["outcome"] == outcome
        assert observed["run_id"] == 100
        assert observed["run_attempt"] == 1
        if outcome in ("NO_VERDICT", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE", "PASS"):
            assert observed["checkout_revision"] == red
            assert observed["definition_revision"] == red
            assert observed["job_id"] == 101
            assert observed["failed_step"] == (step or None)
            assert observed["log_path"] == "/actions/jobs/101/logs"
        else:
            assert observed["checkout_revision"] is None
            assert observed["failed_step"] is None
        assert len(host.calls) == before

    phase = "save-green"
    host.quality, host.failed_step = "pytest-failure", "Run tests"
    wake()
    assert host.head == host.data["green"]["sha"]
    phase = "observe"
    host.quality_run_id = 200
    host.quality, host.failed_step = "pending", ""
    other = wake().selected
    assert other and other.issue_number == 2
    host.quality = "pass"
    result = wake()
    selected = result.selected
    assert selected and (selected.issue_number, selected.skill, selected.head) == (
        1,
        "implementation-review",
        host.head,
    )
    observed = asdict(result)["validation_diagnostics"][0]
    assert observed["outcome"] == "PASS"
    assert observed["checkout_revision"] == host.head
    assert observed["run_id"] == 200
    assert observed["failed_step"] is None
    assert "- [ ] 1.1" in host.reader().read_source(
        host.head, "openspec/changes/candidate/tasks.md"
    )
    assert len(host.calls) == before + 1
    assert sum("/issues?state=open" in path for path in host.native_reads) == len(recipients)
