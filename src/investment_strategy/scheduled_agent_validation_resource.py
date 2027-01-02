"""Current exact native verification facts."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, cast
from urllib.parse import urlencode

import yaml

from investment_strategy.native_github_facts import (
    github_complete_job_inventory,
    github_current_workflow_run,
)

_SHA = re.compile(r"^[0-9a-f]{40}$")


_TASK_LINE = re.compile(r"^- \[(?P<state>[ x])\] (?P<id>\d+(?:\.\d+)+)\b")
_TASK_FENCE = re.compile(r" {0,3}(?P<delimiter>`{3,}|~{3,})(?P<tail>.*)")


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _valid_branch(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not value.startswith("refs/")
        and ".." not in value
        and "//" not in value
    )


def _as_mapping(value: object) -> Mapping[str, object] | None:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else None


@dataclass(frozen=True)
class _TaskMarkerDelta:
    checked: tuple[str, ...]
    cleared: tuple[str, ...]


def _task_marker_delta(current: str, candidate: str) -> _TaskMarkerDelta | None:
    """Compare the complete task file; only individual task status bytes may change."""
    current_lines = current.splitlines(keepends=True)
    candidate_lines = candidate.splitlines(keepends=True)
    if len(current_lines) != len(candidate_lines):
        return None

    seen_ids: set[str] = set()
    checked: list[str] = []
    cleared: list[str] = []
    for current_line, candidate_line in zip(current_lines, candidate_lines, strict=True):
        current_match = _TASK_LINE.match(current_line)
        if current_match is not None:
            task_id = current_match.group("id")
            if task_id in seen_ids:
                return None
            seen_ids.add(task_id)
        if current_line == candidate_line:
            continue
        candidate_match = _TASK_LINE.match(candidate_line)
        if (
            current_match is None
            or candidate_match is None
            or candidate_match.group("state") == current_match.group("state")
            or candidate_line != f"- [{candidate_match.group('state')}]" + current_line[5:]
        ):
            return None
        (cleared if candidate_match.group("state") == " " else checked).append(
            current_match.group("id")
        )
    return _TaskMarkerDelta(tuple(checked), tuple(cleared)) if checked or cleared else None


def _task_marker_update_is_checkbox_only(current: str, candidate: str) -> bool:
    """Accept only a non-empty update confined to task checkbox bytes."""

    current_lines = current.splitlines(keepends=True)
    candidate_lines = candidate.splitlines(keepends=True)
    if len(current_lines) != len(candidate_lines):
        return False

    fence: str | None = None
    changed = False
    markers = ("- [ ] ", "- [x] ")
    for before, after in zip(current_lines, candidate_lines, strict=True):
        if before == after:
            match = _TASK_FENCE.fullmatch(before.rstrip("\r\n"))
            if match is not None:
                delimiter, tail = match.group("delimiter", "tail")
                if fence is None:
                    if delimiter[0] == "~" or "`" not in tail:
                        fence = delimiter
                elif (
                    delimiter[0] == fence[0]
                    and len(delimiter) >= len(fence)
                    and not tail.strip(" \t")
                ):
                    fence = None
            continue
        if (
            fence is not None
            or not before.startswith(markers)
            or not after.startswith(markers)
            or before[3] == after[3]
            or before[5:] != after[5:]
        ):
            return False
        changed = True
    return changed


_NATIVE_QUALITY_SETUP_STEPS = (
    "Set up job",
    "Run actions/checkout@v4",
    "Prove exact quality checkout",
    "Run astral-sh/setup-uv@v6",
    "Run actions/setup-python@v5",
)


_NATIVE_QUALITY_STEPS = ("Ruff lint", "Ruff format check", "Mypy", "Run tests")


_NATIVE_QUALITY_CHECKOUT_LOG = "##[group]Run actual_sha=$(git rev-parse HEAD)"


_NATIVE_QUALITY_SETUP_LOG = "##[group]Run astral-sh/setup-uv@v6"


_ACTIONS_LOG_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\S+Z ")


def _native_quality_receipt(log: str, *, called: bool = False) -> list[str] | None:
    """Read the checkout witness only within the trusted pre-test step boundary."""

    lines = [_ACTIONS_LOG_TIMESTAMP.sub("", line) for line in log.splitlines()]
    if (
        lines.count(_NATIVE_QUALITY_CHECKOUT_LOG) != 1
        or lines.count(_NATIVE_QUALITY_SETUP_LOG) != 1
    ):
        return None
    start = lines.index(_NATIVE_QUALITY_CHECKOUT_LOG)
    end = lines.index(_NATIVE_QUALITY_SETUP_LOG)
    size = 9 if called else 7
    return lines[end - size : end] if end - size > start else None


def _native_quality_step_outcomes(job: Mapping[str, object]) -> tuple[str, ...] | None:
    """Return the complete, ordered native quality step conclusions."""
    required = _NATIVE_QUALITY_SETUP_STEPS + _NATIVE_QUALITY_STEPS
    raw_steps = job.get("steps")
    if not isinstance(raw_steps, list):
        return None
    steps: list[Mapping[str, object]] = []
    for raw in raw_steps:
        step = _as_mapping(raw)
        if step is None:
            return None
        if step.get("name") in required:
            steps.append(step)
    if tuple(step["name"] for step in steps) != required:
        return None
    numbers: list[int] = []
    for step in steps:
        number = step.get("number")
        if type(number) is not int or number <= 0 or step.get("status") != "completed":
            return None
        numbers.append(number)
    if numbers != sorted(set(numbers)):
        return None
    outcomes: list[str] = []
    for step in steps:
        conclusion = step.get("conclusion")
        if not isinstance(conclusion, str):
            return None
        outcomes.append(conclusion)
    return tuple(outcomes)


def native_quality_setup_failure_index(job: Mapping[str, object]) -> int | None:
    """Locate a positively observed fail-fast setup failure, not a verdict."""
    outcomes = _native_quality_step_outcomes(job)
    if job.get("conclusion") != "failure" or outcomes is None or "failure" not in outcomes:
        return None
    failed = outcomes.index("failure")
    skipped = ("skipped",) * (len(outcomes) - failed - 1)
    if (
        failed < len(_NATIVE_QUALITY_SETUP_STEPS)
        and outcomes == ("success",) * failed + ("failure",) + skipped
    ):
        return failed
    return None


def native_quality_witness_matches(
    log: str,
    *,
    repository: str,
    revision: str,
    definition_sha: str,
    run_id: int,
    run_attempt: int,
    source_comment_id: int | None = None,
    verification_correlation: str | None = None,
) -> bool:
    if (source_comment_id is None) != (verification_correlation is None):
        return False
    expected = [
        "##[endgroup]",
        f"quality_repository={repository}",
        f"quality_target_sha={revision}",
        f"quality_checkout_sha={revision}",
        f"quality_definition_sha={definition_sha}",
        f"quality_run_id={run_id}",
        f"quality_run_attempt={run_attempt}",
    ]
    if source_comment_id is not None:
        if (
            type(source_comment_id) is not int
            or source_comment_id <= 0
            or verification_correlation is None
            or re.fullmatch(r"[0-9a-f]{64}", verification_correlation) is None
        ):
            return False
        expected.extend(
            [
                f"quality_source_comment_id={source_comment_id}",
                f"quality_verification_correlation={verification_correlation}",
            ]
        )
    return _native_quality_receipt(log, called=source_comment_id is not None) == expected


def qualify_native_quality_job(
    job: Mapping[str, object],
    log: str,
    *,
    repository: str,
    revision: str,
    definition_sha: str,
    run_id: int,
    run_attempt: int,
    job_id: int,
    job_name: str,
    source_comment_id: int | None = None,
    verification_correlation: str | None = None,
) -> Literal["PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"] | None:
    """Interpret one exact job from a qualified producer and attempt.

    The caller must bind the job and complete job log to the native attempt
    inventory and independently qualify the producer. A pytest step failure
    supplies no claim about an intended assertion or a test-only revision.
    """
    identity = {"id": job_id, "run_id": run_id, "run_attempt": run_attempt}
    if (
        not repository
        or not job_name
        or not _valid_sha(revision)
        or not _valid_sha(definition_sha)
        or any(
            type(expected) is not int
            or expected <= 0
            or type(job.get(field)) is not int
            or job.get(field) != expected
            for field, expected in identity.items()
        )
        or job.get("name") != job_name
        or job.get("status") != "completed"
        or job.get("conclusion") not in ("success", "failure")
    ):
        return None

    step_outcomes = _native_quality_step_outcomes(job)
    if step_outcomes is None:
        return None
    setup_count = len(_NATIVE_QUALITY_SETUP_STEPS)
    if any(outcome != "success" for outcome in step_outcomes[:setup_count]):
        return None

    # Only consume the witness emitted between the checkout proof's command
    # group and the first tooling setup. Later candidate output cannot supply it.
    if not native_quality_witness_matches(
        log,
        repository=repository,
        revision=revision,
        definition_sha=definition_sha,
        run_id=run_id,
        run_attempt=run_attempt,
        source_comment_id=source_comment_id,
        verification_correlation=verification_correlation,
    ):
        return None

    outcomes = step_outcomes[setup_count:]
    if job["conclusion"] == "success":
        return "PASS" if outcomes == ("success",) * len(outcomes) else None
    if "failure" not in outcomes:
        return None
    failed = outcomes.index("failure")
    skipped = ("skipped",) * (len(outcomes) - failed - 1)
    if outcomes != ("success",) * failed + ("failure",) + skipped:
        return None
    return "PYTEST_STEP_FAILURE" if failed == len(outcomes) - 1 else "STATIC_STEP_FAILURE"


def read_native_quality_attempt(
    repository: str,
    token: str,
    *,
    revision: str,
    branch: str,
    workflow_blob: str,
    run_id: int,
    run_attempt: int,
    event: str,
    read: Callable[[str, str, str], object],
    log_read: Callable[[str, str, int], str],
    observe_terminal_job: Callable[[NativeQualityJobTiming], None] | None = None,
    proofs: ExactGateProofs | None = None,
) -> NativeQualityAttempt:
    """Read an exact ordinary attempt without conflating no verdict and missing evidence.

    The producer blob is selected by the gate owner. Active or incomplete
    evidence cannot authorize another invocation; a terminal no-verdict
    requires positively observed native run/job evidence.
    """
    unknown = NativeQualityAttempt(run_id, run_attempt, "INDETERMINATE")
    pending = NativeQualityAttempt(run_id, run_attempt, "PENDING")
    no_verdict = NativeQualityAttempt(run_id, run_attempt, "NO_VERDICT")
    if (
        not repository
        or not _valid_sha(revision)
        or not _valid_branch(branch)
        or not _valid_sha(workflow_blob)
        or type(run_id) is not int
        or run_id <= 0
        or type(run_attempt) is not int
        or run_attempt <= 0
        or event not in ("push", "pull_request")
    ):
        return unknown
    workflow_path = ".github/workflows/quality.yml"
    try:
        run = _as_mapping(read(repository, token, f"actions/runs/{run_id}/attempts/{run_attempt}"))
        if run is None:
            return unknown
        run_repo = _as_mapping(run.get("repository"))
        head_repo = _as_mapping(run.get("head_repository"))
        if (
            type(run.get("id")) is not int
            or run.get("id") != run_id
            or type(run.get("run_attempt")) is not int
            or run.get("run_attempt") != run_attempt
            or run_repo is None
            or run_repo.get("full_name") != repository
            or head_repo is None
            or head_repo.get("full_name") != repository
            or run.get("path") != workflow_path
            or run.get("event") != event
            or run.get("head_sha") != revision
            or run.get("head_branch") != branch
        ):
            return unknown
        status, conclusion = run.get("status"), run.get("conclusion")
        if status in ("queued", "in_progress", "requested", "waiting", "pending"):
            return pending if conclusion is None else unknown
        no_verdict_conclusions = (
            "cancelled",
            "skipped",
            "timed_out",
            "action_required",
            "startup_failure",
            "stale",
            "neutral",
        )
        if status != "completed" or conclusion not in (
            "success",
            "failure",
            *no_verdict_conclusions,
        ):
            return unknown
        jobs = github_complete_job_inventory(
            repository, token, run_id=run_id, run_attempt=run_attempt, read=read
        )
        if jobs is None:
            return unknown
        if not jobs:
            return no_verdict if conclusion in no_verdict_conclusions else unknown
        if len(jobs) != 1:
            return unknown
        job = jobs[0]
        job_id = job.get("id")
        if (
            type(job_id) is not int
            or job_id <= 0
            or type(job.get("run_id")) is not int
            or job.get("run_id") != run_id
            or type(job.get("run_attempt")) is not int
            or job.get("run_attempt") != run_attempt
            or job.get("head_sha") != revision
            or job.get("name") != "quality"
            or job.get("status") != "completed"
            or job.get("conclusion") != conclusion
        ):
            return unknown
        if conclusion in no_verdict_conclusions:
            return no_verdict

        # A proved fail-fast setup failure is not a mechanical quality verdict.
        # Failed checkout proof is ambiguous; after a successful proof the
        # same exact producer/witness qualification remains necessary.
        failed = native_quality_setup_failure_index(job)
        if failed is not None:
            if failed < 2:
                return no_verdict
            if failed == 2:
                return unknown
        # Native inventory/attempt and terminal job are re-observed above.
        # Only the positive proof of an identical exact executed job is reusable.
        proof_key = (
            repository,
            revision,
            branch,
            workflow_blob,
            run_id,
            run_attempt,
            event,
            json.dumps(job, sort_keys=True),
        )
        if proofs is not None and (prior := proofs.quality.get(proof_key)) is not None:
            if observe_terminal_job is not None:
                timing = native_quality_job_timing(prior, job)
                if timing is not None:
                    observe_terminal_job(timing)
            return prior
        log = log_read(repository, token, job_id)
        receipt = _native_quality_receipt(log)
        if receipt is None or not receipt[4].startswith("quality_definition_sha="):
            return unknown
        definition_sha = receipt[4].removeprefix("quality_definition_sha=")
        verdict = qualify_native_quality_job(
            job,
            log,
            repository=repository,
            revision=revision,
            definition_sha=definition_sha,
            run_id=run_id,
            run_attempt=run_attempt,
            job_id=job_id,
            job_name="quality",
        )
        if verdict is None and not (
            failed is not None
            and failed > 2
            and _valid_sha(definition_sha)
            and native_quality_witness_matches(
                log,
                repository=repository,
                revision=revision,
                definition_sha=definition_sha,
                run_id=run_id,
                run_attempt=run_attempt,
            )
        ):
            return unknown

        if event == "push":
            if definition_sha != revision:
                return unknown
        else:
            if definition_sha == revision:
                return unknown
            commit = _as_mapping(read(repository, token, f"git/commits/{definition_sha}"))
            if commit is None or commit.get("sha") != definition_sha:
                return unknown
            parents = commit.get("parents")
            if not isinstance(parents, list) or len(parents) != 2:
                return unknown
            base, head = (_as_mapping(parent) for parent in parents)
            if (
                base is None
                or not _valid_sha(base.get("sha"))
                or base.get("sha") == revision
                or head is None
                or head.get("sha") != revision
            ):
                return unknown

        # Read immutable Git content at both the selected target and executed
        # definition. Never use the current PR's mutable merge ref as evidence.
        for source in dict.fromkeys((revision, definition_sha)):
            file = _as_mapping(
                read(repository, token, f"contents/{workflow_path}?{urlencode({'ref': source})}")
            )
            if (
                file is None
                or file.get("path") != workflow_path
                or file.get("type") != "file"
                or file.get("sha") != workflow_blob
            ):
                return unknown
        # At this point the definition, exact checkout, attempt and job
        # are independently bound. Setup failure after checkout remains a
        # non-verdict, but its actual executed failing step is inspectable.
        steps = _NATIVE_QUALITY_SETUP_STEPS + _NATIVE_QUALITY_STEPS
        outcomes = _native_quality_step_outcomes(job)
        failed_step = (
            steps[outcomes.index("failure")]
            if outcomes is not None and "failure" in outcomes
            else None
        )
        result = NativeQualityAttempt(
            run_id,
            run_attempt,
            verdict if verdict is not None else "NO_VERDICT",
            job_id=job_id,
            checkout_revision=revision,
            definition_revision=definition_sha,
            failed_step=failed_step,
            log_path=f"/actions/jobs/{job_id}/logs",
        )
        if proofs is not None and result.gate_verdict is True:
            proofs.quality[proof_key] = result
        if observe_terminal_job is not None:
            timing = native_quality_job_timing(result, job)
            if timing is not None:
                observe_terminal_job(timing)
        return result
    except (OSError, RuntimeError, TypeError, ValueError):
        return unknown


@dataclass(frozen=True)
class HistoricalGateAttempt:
    """Exact original independently qualified native attempt, not a current-run choice."""

    run_id: int
    run_attempt: int
    event: Literal["push"]
    job_id: int
    definition_revision: str

    def valid_for(self, head: str) -> bool:
        return (
            self.event == "push"
            and self.definition_revision == head
            and all(
                type(value) is int and value > 0
                for value in (self.run_id, self.run_attempt, self.job_id)
            )
        )


def historical_job_precedes(started: object, completed: object, review: str) -> bool:
    """Original terminal gate evidence must have existed at the qualified review."""
    if not isinstance(started, str) or not isinstance(completed, str):
        return False
    try:
        begin, end, approved = (
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            for value in (started, completed, review)
        )
        return (
            all(value.tzinfo is not None for value in (begin, end, approved))
            and begin <= end < approved
        )
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class NativeQualityAttempt:
    """One attempt observation for an already selected exact quality gate."""

    run_id: int
    run_attempt: int
    outcome: Literal[
        "PASS",
        "STATIC_STEP_FAILURE",
        "PYTEST_STEP_FAILURE",
        "NO_VERDICT",
        "PENDING",
        "INDETERMINATE",
    ]
    job_id: int | None = None
    checkout_revision: str | None = None
    definition_revision: str | None = None
    source_comment_id: int | None = None
    failed_step: str | None = None
    log_path: str | None = None

    @property
    def gate_verdict(self) -> bool | None:
        if self.outcome == "PASS":
            return True
        if self.outcome in ("STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE"):
            return False
        return None


@dataclass(frozen=True)
class NativeQualityJobTiming:
    """One exact terminal job clock, local to its qualified observation."""

    attempt: NativeQualityAttempt
    started_at: str
    completed_at: str


def native_quality_job_timing(
    attempt: NativeQualityAttempt, job: Mapping[str, object]
) -> NativeQualityJobTiming | None:
    expected_head = (
        attempt.checkout_revision
        if attempt.source_comment_id is None
        else attempt.definition_revision
    )
    started, completed = job.get("started_at"), job.get("completed_at")
    if (
        attempt.outcome not in ("PASS", "STATIC_STEP_FAILURE", "PYTEST_STEP_FAILURE")
        or attempt.job_id is None
        or job.get("id") != attempt.job_id
        or job.get("run_id") != attempt.run_id
        or job.get("run_attempt") != attempt.run_attempt
        or job.get("head_sha") != expected_head
        or job.get("status") != "completed"
        or job.get("conclusion") != ("success" if attempt.outcome == "PASS" else "failure")
        or not isinstance(started, str)
        or not isinstance(completed, str)
    ):
        return None
    return NativeQualityJobTiming(attempt, started, completed)


def _native_strict_checkout_matches(
    log: str, repository: str, revision: str, *, target_field: str = "validation_target_sha"
) -> bool:
    """Match the executed exact checkout and Strict command, not association metadata."""

    def exact_output(field: str, value: str) -> bool:
        found = re.findall(
            rf"(?m)^(?:\d{{4}}-\d\d-\d\dT\S+Z )?{re.escape(field)}=([^\s\r\n]+)$",
            log,
        )
        return bool(found) and all(item == value for item in found)

    return (
        exact_output("validation_target_repository", repository)
        and exact_output(target_field, revision)
        and exact_output("validator_checkout_head", revision)
        and "Run openspec validate --all --strict --json --no-interactive" in log
    )


def _strict_aggregate(log: str) -> tuple[int, int] | None:
    """Read the executed OpenSpec report's aggregate (passed, failed) counts."""
    _, command, output = log.partition(
        "Run openspec validate --all --strict --json --no-interactive"
    )
    if not command:
        return None
    output = re.sub(r"(?m)^\d{4}-\d\d-\d\dT\S+Z ", "", output)
    starts = list(re.finditer(r"(?m)^\{", output))
    if len(starts) != 1:
        return None

    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields: dict[str, object] = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("Ambiguous OpenSpec report field")
            fields[key] = value
        return fields

    report_text = output[starts[0].start() :]
    try:
        value, end = json.JSONDecoder(object_pairs_hook=unique_fields).raw_decode(report_text)
    except ValueError:
        return None
    if report_text[end:].split("\n", 1)[0].strip():
        return None
    report = _as_mapping(value)
    if report is None or ("summary" in report and "totals" in report):
        return None
    # Bulk OpenSpec reports place totals inside summary. Retain the existing
    # direct totals representation; per-type counters never determine verdict.
    summary = _as_mapping(report.get("summary", report))
    totals = _as_mapping(summary.get("totals")) if summary is not None else None
    if totals is None:
        return None
    passed, failed = totals.get("passed"), totals.get("failed")
    if type(passed) is not int or type(failed) is not int or min(passed, failed) < 0:
        return None
    if "items" in totals and (
        type(totals["items"]) is not int or totals["items"] != passed + failed
    ):
        return None
    return passed, failed


def native_strict_checkout_witness(
    log: str, repository: str, revision: str, *, target_field: str = "validation_target_sha"
) -> bool:
    """Require executed checkout identity and successful Strict validation output."""
    if not _native_strict_checkout_matches(log, repository, revision, target_field=target_field):
        return False
    aggregate = _strict_aggregate(log)
    return aggregate is not None and aggregate[0] > 0 and aggregate[1] == 0


@dataclass
class ExactGateProofs:
    """Positive exact executed proofs, scoped to one existing exact-read lifetime.

    Fresh current run association, attempt metadata and complete job inventory
    establish applicability before use. No mutable current gate verdict, no
    cached failures or unknowns, no authority or state beyond the read scope.
    """

    quality: dict[tuple[object, ...], NativeQualityAttempt] = field(default_factory=dict)
    strict: set[tuple[object, ...]] = field(default_factory=set)


class CurrentStrictReader(Protocol):
    def read_object(self, path: str) -> Mapping[str, object]: ...
    def read_source(self, revision: str, path: str) -> str: ...
    def read_text(self, path: str) -> str: ...


# This is the producer's exact event partition, not a policy to prefer an older
# PASS over a current applicable run. Retain ordinary interpretation for other
# trusted definitions, including historical sources.
_GATE_EVENT_GUARD = (
    "github.event_name != 'push' || "
    "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
)


def current_gate_workflow_run(
    reader: CurrentStrictReader,
    inventory: Mapping[str, object],
    *,
    repository: str,
    base: str,
    head: str,
    branch: str,
    path: str,
    job_name: str,
) -> tuple[int, int, str] | None:
    """Remove only positively observed no-execution duplicate producer events.

    The complete inventory wins by existing ordering. A current applicable
    pending, failed, missing, changed-definition or ambiguous run cannot be
    displaced. The guarded push must have actually skipped its sole job.
    """
    current = github_current_workflow_run(inventory, head=head, branch=branch)
    if current is None or current[2] != "push":
        return current
    try:
        trusted = reader.read_source(base, path)
        if reader.read_source(head, path) != trusted:
            return current
        workflow = _as_mapping(yaml.safe_load(trusted))
        jobs = _as_mapping(workflow.get("jobs")) if workflow is not None else None
        job = _as_mapping(jobs.get(job_name)) if jobs is not None else None
        if (
            jobs is None
            or set(jobs) != {job_name}
            or job is None
            or job.get("if") != _GATE_EVENT_GUARD
            or any(field in job for field in ("needs", "strategy", "uses"))
        ):
            return current
        repo = reader.read_object("")
        default = repo.get("default_branch")
        if repo.get("full_name") != repository or not _valid_branch(default) or default == branch:
            return current
        rows = inventory["workflow_runs"]
        if not isinstance(rows, list):  # already qualified by the native owner
            return current
        remaining = list(rows)
        while current is not None and current[2] == "push":
            run_id, attempt, _ = current
            detail = reader.read_object(f"/actions/runs/{run_id}/attempts/{attempt}")
            if (
                type(detail.get("id")) is not int
                or detail.get("id") != run_id
                or type(detail.get("run_attempt")) is not int
                or detail.get("run_attempt") != attempt
                or detail.get("event") != "push"
                or detail.get("path") != path
                or detail.get("head_sha") != head
                or detail.get("head_branch") != branch
                or detail.get("status") != "completed"
                or detail.get("conclusion") not in ("success", "skipped")
                or any(
                    not isinstance(detail.get(field), Mapping)
                    or cast(Mapping[str, object], detail[field]).get("full_name") != repository
                    for field in ("repository", "head_repository")
                )
            ):
                return current
            observed = reader.read_object(f"/actions/runs/{run_id}/attempts/{attempt}/jobs")
            native_jobs = observed.get("jobs")
            if (
                type(observed.get("total_count")) is not int
                or observed.get("total_count") != 1
                or not isinstance(native_jobs, list)
                or len(native_jobs) != 1
            ):
                return current
            native = _as_mapping(native_jobs[0])
            if (
                native is None
                or type(native.get("id")) is not int
                or cast(int, native["id"]) <= 0
                or type(native.get("run_id")) is not int
                or native.get("run_id") != run_id
                or type(native.get("run_attempt")) is not int
                or native.get("run_attempt") != attempt
                or native.get("head_sha") != head
                or native.get("name") != job_name
                or native.get("status") != "completed"
                or native.get("conclusion") != "skipped"
                or native.get("steps") != []
            ):
                return current
            remaining = [row for row in remaining if row.get("id") != run_id]
            current = github_current_workflow_run(
                {"total_count": len(remaining), "workflow_runs": remaining},
                head=head,
                branch=branch,
            )
        return current
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
        # An unavailable producer/skip observation never licenses older evidence.
        return current


STRICT_GATE_INPUTS = (
    ".github/workflows/openspec-validate.yml",
    ".github/openspec-version",
    ".github/scripts/openspec_compatibility.py",
    ".github/scripts/openspec_archive.py",
)


@dataclass(frozen=True)
class NativeValidationDiagnostic:
    """One source-qualified executed validation failure, scoped to its revision."""

    revision: str
    definition_revision: str
    run_id: int
    run_attempt: int
    job_id: int
    failed_step: str
    log_path: str


def current_native_strict(
    reader: CurrentStrictReader,
    *,
    repository: str,
    base: str,
    head: str,
    branch: str,
    historical: tuple[HistoricalGateAttempt, str] | None = None,
) -> bool | None:
    """Retain the exact gate verdict interface."""
    attempt = current_native_strict_attempt(
        reader, repository=repository, base=base, head=head, branch=branch, historical=historical
    )
    return False if isinstance(attempt, NativeValidationDiagnostic) else attempt


def current_native_strict_attempt(
    reader: CurrentStrictReader,
    *,
    repository: str,
    base: str,
    head: str,
    branch: str,
    historical: tuple[HistoricalGateAttempt, str] | None = None,
    proofs: ExactGateProofs | None = None,
) -> Literal[True] | NativeValidationDiagnostic | None:
    """Read the exact native Strict attempt, current or independently approved historical."""
    path = ".github/workflows/openspec-validate.yml"
    try:
        if historical is None:
            rows = reader.read_object(
                "/actions/workflows/openspec-validate.yml/runs?"
                + urlencode({"head_sha": head, "branch": branch, "per_page": 100, "page": 1})
            )
            run = current_gate_workflow_run(
                reader,
                rows,
                repository=repository,
                base=base,
                head=head,
                branch=branch,
                path=path,
                job_name="validate",
            )
            if run is None:
                return None
            run_id, attempt, event = run
        else:
            original, _ = historical
            if not original.valid_for(head):
                return None
            run_id, attempt, event = original.run_id, original.run_attempt, original.event
        detail = reader.read_object(f"/actions/runs/{run_id}/attempts/{attempt}")
        if (
            detail.get("id") != run_id
            or detail.get("run_attempt") != attempt
            or detail.get("path") != path
            or detail.get("event") != event
            or detail.get("head_sha") != head
            or detail.get("head_branch") != branch
            or any(
                not isinstance(detail.get(field), Mapping)
                or cast(Mapping[str, object], detail[field]).get("full_name") != repository
                for field in ("repository", "head_repository")
            )
        ):
            return None
        if detail.get("status") != "completed":
            return None
        conclusion = detail.get("conclusion")
        if conclusion not in ("success", "failure"):
            return None
        if historical is None and any(
            reader.read_source(base, source) != reader.read_source(head, source)
            for source in STRICT_GATE_INPUTS
        ):
            return None
        inventory = reader.read_object(
            f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page=1"
        )
        jobs = inventory.get("jobs")
        if not isinstance(jobs, list) or inventory.get("total_count") != 1 or len(jobs) != 1:
            return None
        job = jobs[0]
        if (
            job.get("name") != "validate"
            or job.get("run_id") != run_id
            or job.get("run_attempt") != attempt
            or job.get("head_sha") != head
            or job.get("status") != "completed"
            or job.get("conclusion") != conclusion
            or type(job.get("id")) is not int
            or not isinstance(job.get("steps"), list)
        ):
            return None
        if historical is not None and (
            job["id"] != historical[0].job_id
            or not historical_job_precedes(
                job.get("started_at"), job.get("completed_at"), historical[1]
            )
        ):
            return None
        required = (
            "Checkout validation target",
            "Verify exact checkout revision",
            "Run actions/setup-node@v4",
            "Install qualified OpenSpec baseline",
            "Show OpenSpec version",
            "Qualify executable compatibility",
            "Show active changes",
            "Validate all OpenSpec artifacts",
        )
        executed = tuple(
            (step.get("name"), step.get("conclusion"))
            for step in job["steps"]
            if isinstance(step, Mapping)
            and step.get("name") in required
            and step.get("status") == "completed"
        )
        if executed != tuple((name, "success") for name in required[:-1]) + (
            (required[-1], conclusion),
        ):
            return None
        proof_key = (
            repository,
            base,
            head,
            branch,
            run_id,
            attempt,
            event,
            historical,
            json.dumps(job, sort_keys=True),
        )
        if proofs is not None and proof_key in proofs.strict:
            return True
        log_path = f"/actions/jobs/{job['id']}/logs"
        log = reader.read_text(log_path)
        if conclusion == "success":
            if not native_strict_checkout_witness(log, repository, head):
                return None
            if proofs is not None:
                proofs.strict.add(proof_key)
            return True
        aggregate = _strict_aggregate(log)
        if (
            _native_strict_checkout_matches(log, repository, head)
            and aggregate is not None
            and aggregate[1] > 0
        ):
            return NativeValidationDiagnostic(
                revision=head,
                definition_revision=head,
                run_id=run_id,
                run_attempt=attempt,
                job_id=job["id"],
                failed_step=required[-1],
                log_path=log_path,
            )
        return None
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        return None
