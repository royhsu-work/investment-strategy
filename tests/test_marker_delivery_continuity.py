"""Compact local composition from physical H/T evidence into exact native Quality.

Only the GitHub transport is synthetic. The isolated commits and native read
predicates are real; none of this is a hosted run or deployment record.
"""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import TypedDict, cast
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_validation_resource as resource
from investment_strategy.scheduled_agent_carrier import CarrierRequired
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_formal_qualification import QualificationDecision
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from investment_strategy.workflow_dispatch import ObservationProvenance

from .test_scheduled_agent_application_materialization import _ProofGitRepository

TOKEN = "local-test-token"  # noqa: S105
QUALITY = ".github/workflows/quality.yml"
QUALITY_STEPS = (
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


class _MaterializationContext(TypedDict):
    repository: str
    token: str
    current_revision: str
    default_branch: str
    accepted_intent: bool


@pytest.mark.parametrize(
    "case",
    [
        "exact-t",
        "earlier-slice",
        "h-is-not-t",
        "same-path-drift",
        "repaired-fresh",
        "repaired-retained",
    ],
)
def test_exact_native_quality_follows_the_one_physical_marker_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    git = _ProofGitRepository(tmp_path / "git")
    git.source = WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action
    git.path = f"openspec/changes/{git.issue_change}/tasks.md"
    unchecked = "## 1. Implementation\n\n- [ ] 1.1 Preserve the caller value\n"
    checked = unchecked.replace("[ ]", "[x]")
    if case == "earlier-slice":
        later_scope = "\n## 2. Independent verification\n\n- [ ] 2.1 Confirm distinct behavior\n"
        unchecked += later_scope
        checked += later_scope
    overlap = "src/overlap.py"
    context = "\n".join(f"# unchanged context {i}" for i in range(12))
    before = f"def preserve(value):\n    return None\n{context}\n"
    after = before.replace("return None", "return value")
    old_label = "DEFAULT_LABEL = 'old'\n"
    new_label = "DEFAULT_LABEL = 'new'\n"
    governed_path = "openspec/specs/fixture-workflow/spec.md"
    old_governed = (
        "# Fixture Workflow\n\n## Purpose\n\nQualify the exact workflow.\n\n## Requirements\n\n"
        "### Requirement: Observed target\n"
        "The workflow SHALL qualify the target.\n\n"
        "#### Scenario: Saved result\n\n"
        "- THEN the workflow records the target.\n"
    )
    fork = git.commit(
        {
            overlap: before + old_label,
            git.path: unchecked,
            QUALITY: "name: Quality\n",
            governed_path: old_governed,
            ".github/workflows/openspec-validate.yml": "name: OpenSpec\n",
        },
        "Common review base",
        (git.base,),
    )
    prior = git.commit(
        {f"openspec/changes/{git.issue_change}/design.md": "Approved change\n"},
        "Approved OpenSpec",
        (fork,),
    )
    old_message = "Save implementation before marking"
    h = git.commit({overlap: after + old_label}, old_message, (prior,))
    change = {
        overlap: before + new_label,
        governed_path: old_governed.replace("qualify the target", "qualify the exact target"),
    }
    if case == "same-path-drift":
        change[git.path] = unchecked + "\nNew acceptance text\n"
    d = git.commit(change, "Advance default independently", (fork,))
    git.base = h
    git.main = git.authorization = d
    git.set_head(h)
    git.git("update-ref", "refs/heads/main", d)
    git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], git.prs[0]["base"])["sha"] = fork
    git.message = "Mark the approved implementation task"
    git.desired = git.blob(checked)
    marker = git.payload()
    ordinary = {
        **marker,
        "base_sha": prior,
        "message": old_message,
        "files": [
            {
                "path": overlap,
                "expected_sha": git.entries(prior)[overlap]["sha"],
                "blob_sha": git.entries(h)[overlap]["sha"],
            }
        ],
    }
    # Actual local blob is recognized through native fixture run/job/log reads.
    native: dict[int, tuple[str, str]] = {701: (h, h)}
    observed: list[str] = []

    def read(repo: str, token: str, route: str, **kw: object) -> object:
        url = urlsplit(route)
        if url.path.startswith("pulls/324/files"):
            return git.comparison(fork, git.head)["files"]
        if url.path.startswith("contents/"):
            result = git.api(repo, token, route, **kw)
            if isinstance(result, dict):
                path = url.path.removeprefix("contents/")
                revision = parse_qs(url.query)["ref"][0]
                raw_content = subprocess.check_output(  # noqa: S603
                    ["git", "-C", str(git.directory), "show", f"{revision}:{path}"]  # noqa: S607
                )
                return {**result, "path": path, "content": base64.b64encode(raw_content).decode()}
            return result
        if route.startswith("actions/runs/"):
            parts = url.path.split("/")
            run = int(parts[2])
            target, checkout = native[run]
            if parts[-1] == "jobs":
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": run * 10 + 1,
                            "run_id": run,
                            "run_attempt": 1,
                            "head_sha": target,
                            "name": "quality",
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": "2026-10-04T06:00:18Z",
                            "completed_at": "2026-10-04T06:00:24Z",
                            "steps": [
                                {
                                    "name": name,
                                    "number": index,
                                    "status": "completed",
                                    "conclusion": "success",
                                }
                                for index, name in enumerate(QUALITY_STEPS, 1)
                            ],
                        }
                    ],
                }
            assert target == checkout or case == "h-is-not-t"
            return {
                "id": run,
                "run_attempt": 1,
                "path": QUALITY,
                "event": "push",
                "repository": {"full_name": repo},
                "head_repository": {"full_name": repo},
                "head_branch": git.branch,
                "head_sha": target,
                "status": "completed",
                "conclusion": "success",
            }
        if route.startswith("git/blobs/"):
            oid = route.removeprefix("git/blobs/")
            raw = subprocess.check_output(  # noqa: S603
                ["git", "-C", str(git.directory), "cat-file", "blob", oid]  # noqa: S607
            )
            return {
                "sha": oid,
                "encoding": "base64",
                "size": len(raw),
                "content": base64.b64encode(raw).decode(),
            }
        if route == "git/blobs" and kw.get("method") == "POST":
            blob = cast(dict[str, str], kw["payload"])
            assert blob["encoding"] == "base64"
            git.mutations.append(route)
            return {"sha": git.blob(base64.b64decode(blob["content"]).decode())}
        return git.api(repo, token, route, **kw)

    original_run = resource._run_candidate_command

    def local_fetch(
        command: tuple[str, ...], *, cwd: Path, environment: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str] | None:
        hosted = f"https://github.com/{git.repository}.git"
        return original_run(
            tuple(git.directory.resolve().as_uri() if arg == hosted else arg for arg in command),
            cwd=cwd,
            environment=environment,
        )

    def log_read(repo: str, _token: str, job_id: int) -> str:
        run, attempt = divmod(job_id, 10)
        target, checkout = native[run]
        observed.append(checkout)
        return "\n".join(
            (
                "##[group]Run actual_sha=$(git rev-parse HEAD)",
                "##[endgroup]",
                f"quality_repository={repo}",
                f"quality_target_sha={target}",
                f"quality_checkout_sha={checkout}",
                f"quality_definition_sha={target}",
                f"quality_run_id={run}",
                f"quality_run_attempt={attempt}",
                "##[group]Run astral-sh/setup-uv@v6",
            )
        )

    for module in (carrier, materialization, resource):
        monkeypatch.setattr(module, "_github_json", read)
    for module in (materialization, resource):
        # The isolated transport carries an already authorized routed source.
        monkeypatch.setattr(module, "_current_authorized_request", lambda *_: git.source)
    monkeypatch.setattr(resource, "_run_candidate_command", local_fetch)
    git.allow_writes = True
    common = _MaterializationContext(
        repository=git.repository,
        token=TOKEN,
        current_revision=d,
        default_branch="main",
        accepted_intent=True,
    )

    def quality(revision: str, run: int) -> bridge.NativeQualityAttempt:
        return bridge.read_native_quality_attempt(
            git.repository,
            TOKEN,
            revision=revision,
            branch=git.branch,
            workflow_blob=cast(str, git.entries(revision)[QUALITY]["sha"]),
            run_id=run,
            run_attempt=1,
            event="push",
            read=read,
            log_read=log_read,
        )

    def prove_marker() -> materialization.MaterializationProof:
        return materialization.prove_materialization(
            marker,
            git.source,
            **common,
            accepted_authorization_revision=d,
            physical_marker_save=True,
        )

    def prove_original() -> materialization.MaterializationProof:
        return materialization.prove_materialization(
            ordinary,
            git.source,
            **common,
            accepted_authorization_revision=fork,
            original_development_witness=True,
        )

    saved_h = prove_original()
    assert saved_h.target is not None and saved_h.target.revision == h, saved_h
    green_h = quality(saved_h.target.revision, 701)
    assert (green_h.outcome, green_h.checkout_revision) == ("PASS", h)
    prepared = prove_marker()
    if case == "same-path-drift":
        assert prepared.disposition == "CONTRADICTORY", prepared
        assert git.mutations == []
        assert git.head == h
        return
    assert prepared.marker_normalization is not None, prepared
    with pytest.raises(CarrierRequired) as pending:
        materialization.apply_materialization(
            marker,
            git.source,
            **common,
            accepted_authorization_revision=d,
            physical_marker_save=True,
            expected_marker_normalization=prepared.marker_normalization,
        )
    plan = pending.value.plan
    t = cast(str, plan.requested["sha"])
    ref = f"refs/heads/{git.branch}"
    assert plan.expected["ref_sha"] == h and plan.force is False
    git.git("update-ref", ref, t, h)  # The sole isolated, non-force simulated Carrier effect.
    git.head = t
    cast(dict[str, object], git.prs[0]["head"])["sha"] = t
    assert not any(path.startswith("git/refs") for path in git.mutations)
    writes = tuple(git.mutations)
    proof = prove_marker()
    assert proof.target is not None and proof.witness is not None, proof
    assert proof.target.revision == t and proof.witness.native_marker_normalized
    n = proof.witness.revisions.authored_parent
    assert n is not None and git.git("show", "-s", "--format=%P", n).split() == [h, d]
    assert git.git("diff", "--name-only", n, t) == git.path
    assert git.entries(n)[git.path] == git.entries(h)[git.path]
    saved = prove_original()
    assert saved.target is not None and saved.target.revision == h, saved
    assert saved.witness is not None and saved.witness.observed_carrier_revision == t

    native[702] = (proof.target.revision, h if case == "h-is-not-t" else t)
    green_t = quality(proof.target.revision, 702)
    assert observed == [h, native[702][1]]
    if case == "h-is-not-t":
        assert green_t.outcome != "PASS"
    else:
        assert (green_t.outcome, green_t.checkout_revision) == ("PASS", t)
    assert tuple(git.mutations) == writes

    if case == "h-is-not-t":
        return

    # Lead's validation-only scope targets the already materialized T.
    # Its existing carrier must not move or be reconstructed.
    lead = WorkerRequest(322, "lead", "resolve-question")
    git.source, git.routing = lead, lead.action
    validation_manifest = {
        **marker,
        "base_sha": t,
        "files": [],
        "message": "Validate the existing task-marker revision",
    }
    lead_target = materialization.apply_materialization(
        validation_manifest,
        lead,
        **common,
        accepted_authorization_revision=d,
    )
    assert lead_target.revision == t and lead_target.validation_required
    assert tuple(git.mutations) == writes
    git.source = WorkerRequest(322, "executor", "implement-change")
    git.routing = git.source.action

    def comment(comment_id: int, body: str, second: int) -> dict[str, object]:
        at = f"2026-10-04T06:00:{second:02d}Z"
        return {
            "id": comment_id,
            "body": body,
            "created_at": at,
            "updated_at": at,
            "issue_url": f"https://api.github.com/repos/{git.repository}/issues/322",
            "user": {"login": "github-actions[bot]"},
            "performed_via_github_app": {"slug": "github-actions"},
        }

    value = {
        "issue_number": 322,
        "change": git.issue_change,
        "role": "executor",
        "action": "implement-change",
        "result_kind": "more-implementation-required",
        "result_content": "Task marker saved without publication.",
        "evidence_ref": f"https://github.com/{git.repository}/commit/{t}",
        "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(marker)}],
    }
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
    worker = "WORKER_RESULT\n" + raw
    accept = comment(
        710,
        "\n".join(
            (
                "APPLICATION_DECISION",
                "Request-Comment: 709",
                f"Request-Body-SHA256: {hashlib.sha256(worker.encode()).hexdigest()}",
                f"Authorization-Revision: {d}",
                "Issue: 322",
                "Role: executor",
                "Action: implement-change",
                f"Change: {git.issue_change}",
                "Result-Kind: more-implementation-required",
                "Disposition: ACCEPTED",
                f"Worker-Result-SHA256: {hashlib.sha256(raw.encode()).hexdigest()}",
                f"Application-Intent-B64: {base64.b64encode(raw.encode()).decode()}",
                "Reason: application accepted",
            )
        ),
        5,
    )
    decision = bridge.parse_application_decision(accept["body"])
    assert decision is not None
    review = comment(
        713,
        "\n".join(
            (
                "REVIEW_RESULT",
                "Workflow: #322",
                f"Change: {git.issue_change}",
                "Role: reviewer",
                "Action: review-openspec",
                "Result: PASS",
                f"Revision: {lead_target.revision}",
                f"Default-Branch-Revision: {d}",
                f"Application-Correlation: application:712:322:{git.issue_change}:"
                f"reviewer:review-openspec:pass:{d}",
                "Repository-derived successor: Executor / implement-change",
            )
        ),
        52,
    )
    old_review = comment(
        706,
        cast(str, review["body"])
        .replace(f"Revision: {t}", f"Revision: {h}")
        .replace(f"Default-Branch-Revision: {d}", f"Default-Branch-Revision: {fork}")
        .replace("application:712:", "application:705:")
        .replace(f":review-openspec:pass:{d}", f":review-openspec:pass:{fork}"),
        2,
    )
    old_event = bridge.parse_formal_result(old_review, current_revision=d)
    assert old_event is not None and old_event.valid
    event = bridge.parse_formal_result(review, current_revision=d)
    assert event is not None and event.valid
    frontier = bridge.CurrentFrontier(
        322,
        git.issue_change,
        ("executor", "implement-change"),
        event,
        QualificationDecision(ObservationProvenance.QUALIFIED, "local attributed review", event),
    )
    strict_path = ".github/workflows/openspec-validate.yml"
    strict_steps = (
        "Checkout validation target",
        "Verify exact checkout revision",
        "Run actions/setup-node@v4",
        "Install qualified OpenSpec baseline",
        "Show OpenSpec version",
        "Qualify executable compatibility",
        "Show active changes",
        "Validate all OpenSpec artifacts",
    )
    official_run = {
        "id": 703,
        "run_attempt": 1,
        "path": strict_path,
        "event": "push",
        "repository": {"full_name": git.repository},
        "head_repository": {"full_name": git.repository},
        "head_branch": git.branch,
        "head_sha": t,
        "status": "completed",
        "conclusion": "success",
    }

    dispatched_at = "2026-10-04T06:00:40Z"
    dispatch_request = {
        **comment(801, f"DISPATCH_REQUEST\nRequested-At: {dispatched_at}", 40),
        "issue_url": f"https://api.github.com/repos/{git.repository}/issues/802",
        "user": {"login": "proof-owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    dispatch_run = {
        **official_run,
        "id": 803,
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "event": "issue_comment",
        "head_sha": d,
        "head_branch": "main",
        "display_title": bridge.render_dispatch_run_name(801),
        "created_at": dispatched_at,
    }

    def publication_read(repo: str, token: str, route: str) -> object:
        url = urlsplit(route)
        if not route:
            return {"full_name": repo, "default_branch": "main"}
        if url.path == "issues/comments":
            return [dispatch_request]
        if url.path == "issues/comments/709":
            return {
                **comment(709, worker, 4),
                "user": {"login": "proof-owner"},
                "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
            }
        if url.path == "issues/comments/710":
            return accept
        if url.path == "issues/comments/801":
            return dispatch_request
        if url.path == "issues/802":
            return {
                "number": 802,
                "title": checkin_title(date(2026, 10, 4)),
                "state": "open",
                "labels": [],
            }
        if url.path == "actions/workflows/scheduled-agent-bridge.yml/runs":
            return {"total_count": 1, "workflow_runs": [dispatch_run]}
        if url.path == "actions/runs/803/attempts/1":
            return dispatch_run
        if url.path == "actions/runs/803/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 8031,
                        "run_id": 803,
                        "run_attempt": 1,
                        "head_sha": d,
                        "name": "bridge",
                        "started_at": "2026-10-04T06:00:44Z",
                        "steps": [
                            {
                                "name": "Plan exact correlated machine dispatch decision",
                                "started_at": "2026-10-04T06:00:46Z",
                            }
                        ],
                    }
                ],
            }
        if url.path == "actions/workflows/quality.yml/runs":
            query = parse_qs(url.query)
            target_sha = query["head_sha"][0]
            rows = [
                read(repo, token, f"actions/runs/{run}/attempts/1")
                for run, (revision, _) in native.items()
                if revision == target_sha and query["event"] == ["push"]
            ]
            return {"total_count": len(rows), "workflow_runs": rows}
        if url.path == f"contents/{strict_path}":
            ref_sha = parse_qs(url.query)["ref"][0]
            assert ref_sha in {t, d}
            return {
                "path": strict_path,
                "type": "file",
                "sha": git.entries(ref_sha)[strict_path]["sha"],
            }
        if url.path == "actions/workflows/openspec-validate.yml/runs":
            query = parse_qs(url.query)
            assert query["head_sha"] == [t]
            rows = [official_run] if query["event"] == ["push"] else []
            return {"total_count": len(rows), "workflow_runs": rows}
        if url.path == "actions/runs/703/attempts/1":
            return official_run
        if url.path == "actions/runs/703/attempts/1/jobs":
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": 7031,
                        "run_id": 703,
                        "run_attempt": 1,
                        "head_sha": t,
                        "name": "validate",
                        "status": "completed",
                        "conclusion": "success",
                        "steps": [
                            {
                                "name": name,
                                "number": index,
                                "status": "completed",
                                "conclusion": "success",
                            }
                            for index, name in enumerate(strict_steps, 1)
                        ],
                    }
                ],
            }
        return read(repo, token, route)

    def strict_log(repo: str, token: str, job_id: int) -> str:
        if job_id != 7031:
            return log_read(repo, token, job_id)
        return "\n".join(
            (
                f"validation_target_repository={repo}",
                f"validation_target_sha={t}",
                f"validator_checkout_head={t}",
                "Run openspec validate --all --strict --json --no-interactive",
                '{"totals": {"passed": 1, "failed": 0}}',
            )
        )

    monkeypatch.setattr(bridge, "_github_job_log", strict_log)
    monkeypatch.setattr(bridge, "_github_json", publication_read)
    accepted_digest = hashlib.sha256(cast(str, accept["body"]).encode()).hexdigest()
    obligation = bridge._saved_development_quality_obligation(
        git.repository,
        TOKEN,
        record=decision,
        accepted_decision_sha256=accepted_digest,
        issue_comments=(accept, review),
        current_revision=d,
        run={**dispatch_run, "path": ".github/workflows/scheduled-agent-application.yml"},
        job=bridge.QualifiedApplicationJob(8101, "completed", "success", ()),
        read=publication_read,
    )
    assert obligation is not None and obligation.marker_normalized
    assert green_t.checkout_revision == obligation.revision
    # Bind the original Dispatch receipt at the transport/provenance boundary;
    # the new planner's exact attempts, jobs, times, and checkout logs must
    # still independently qualify via the production Completion reducer.
    source_receipt = bridge.DevelopmentDispatchSource(
        799, 798, 1, 7981, 7991, "sha256:" + "a" * 64, d
    )
    monkeypatch.setattr(bridge, "_development_acceptance_source", lambda *_a, **_kw: source_receipt)
    monkeypatch.setattr(
        bridge,
        "plan_native_quality_verification",
        partial(bridge.plan_native_quality_verification, log_read=log_read),
    )
    completion = bridge._current_development_completion(
        git.repository,
        TOKEN,
        source=git.source,
        record=decision,
        completion=bridge.ApplicationCompletion(
            "RESUMABLE",
            "verification-obligation-pending",
            709,
            quality_obligation=obligation,
        ),
        current_revision=d,
        dispatch_request_id=801,
        phase_a=True,
        accepted_decision_sha256=accepted_digest,
        read=publication_read,
    )
    assert completion.state == "COMPLETE", getattr(
        completion.quality_observation, "diagnostic", "missing"
    )
    settled = completion.settled_quality_obligation
    assert settled is obligation
    evidence = bridge.development_predecessor_evidence(completion, d)
    assert evidence is not None and evidence["revision"] == t
    assert completion.quality_observation is not None
    assert completion.quality_observation.attempts == (green_t,)
    result = "more-implementation-required" if case == "earlier-slice" else "ready"
    other_result = "ready" if case == "earlier-slice" else "more-implementation-required"

    def publication_binding(kind: str) -> dict[str, object] | None:
        return bridge._ordinary_marker_publication_binding(
            git.repository,
            TOKEN,
            source=git.source,
            frontier=frontier,
            record=decision,
            obligation=settled,
            comments=(old_review, accept, review),
            lifecycle=(),
            current_revision=d,
            scope_renewal=(old_event, event),
            read=publication_read,
            result_kind=kind,
        )

    binding = publication_binding(result)
    assert binding is not None
    assert binding["scope_task_ids"] == ["1.1"] and binding["revision"] == t
    assert binding["reviewed_revision"] == t and binding["marker_blob"] == git.desired
    assert binding["strict"] == [[703, 1, 7031]]
    assert (
        bridge._ordinary_marker_publication_binding(
            git.repository,
            TOKEN,
            source=git.source,
            frontier=replace(frontier, event=old_event),
            record=decision,
            obligation=settled,
            comments=(old_review, accept),
            lifecycle=(),
            current_revision=d,
            scope_renewal=None,
            read=publication_read,
            result_kind=result,
        )
        is None
    )  # A materially advanced default makes the reviewed H context insufficient.
    assert publication_binding(other_result) is None
    assert git.git("rev-parse", ref) == t
    assert tuple(git.mutations) == writes

    if case.startswith("repaired-"):
        # Keep the real, uniquely accepted native N→T marker and append a
        # detached ordinary repair to its live carrier. The repair owns current
        # Quality, not the marker effect.
        r = git.commit(
            {overlap: after + new_label + "# fixed exact T Quality\n"}, "Correct exact T", (t,)
        )
        git.set_head(r)
        native[704] = (r, r)
        green_r = quality(r, 704)
        assert (green_r.outcome, green_r.checkout_revision) == ("PASS", r)
        marker_witness = prove_marker()
        assert marker_witness.target is not None and marker_witness.target.revision == r
        assert marker_witness.witness is not None and marker_witness.witness.revision == t
        assert marker_witness.witness.native_marker_normalized

        r_review = {
            **review,
            "body": cast(str, review["body"]).replace(f"Revision: {t}", f"Revision: {r}"),
        }
        r_event = bridge.parse_formal_result(r_review, current_revision=d)
        assert r_event is not None and r_event.valid
        r_frontier = replace(frontier, event=r_event)
        marker_obligation = replace(settled, carrier_revision=r)
        repair_obligation = replace(
            settled,
            revision=r,
            carrier_revision=r,
            carrier_base=t,
            obligation_id="b" * 64,
            accepted_at="2026-10-04T06:00:12Z",
            marker_normalized=False,
            marker_effect_revision=None,
        )
        failed_t = replace(green_t, outcome="PYTEST_STEP_FAILURE")
        receipts = {
            709: source_receipt,
            721: bridge.DevelopmentDispatchSource(
                720, 7211, 1, 7212, 7213, "sha256:" + "c" * 64, d
            ),
            731: bridge.DevelopmentDispatchSource(
                730, 7311, 1, 7312, 7313, "sha256:" + "d" * 64, d
            ),
        }

        def internal_record(
            request: int, accepted_id: int, intent: dict[str, object], second: int
        ) -> tuple[bridge.ApplicationDecisionRecord, dict[str, object]]:
            typed_json = json.dumps(intent, sort_keys=True, separators=(",", ":"))
            raw_body = "WORKER_RESULT\n" + typed_json
            body = cast(str, accept["body"])
            replacements = {
                "Request-Comment": str(request),
                "Request-Body-SHA256": hashlib.sha256(raw_body.encode()).hexdigest(),
                "Result-Kind": str(intent["result_kind"]),
                "Worker-Result-SHA256": hashlib.sha256(typed_json.encode()).hexdigest(),
                "Application-Intent-B64": base64.b64encode(typed_json.encode()).decode(),
            }
            body = "\n".join(
                f"{name}: {replacements[name]}"
                if (name := line.partition(":")[0]) in replacements
                else line
                for line in body.splitlines()
            )
            row = comment(accepted_id, body, second)
            record = bridge.parse_application_decision(body)
            assert record is not None
            return record, row

        marker_evidence = {
            "request_comment_id": 709,
            "accepted_decision_sha256": accepted_digest,
            "revision": t,
            "branch": git.branch,
            "workflow_blob": settled.workflow_blob,
            "obligation_id": settled.obligation_id,
            "authorization_revision": d,
            "attempts": [asdict(failed_t)],
        }
        repair_payload = {
            **marker,
            "base_sha": t,
            "message": "Repair exact native T",
            "files": [
                {
                    "path": overlap,
                    "expected_sha": git.entries(t)[overlap]["sha"],
                    "blob_sha": git.entries(r)[overlap]["sha"],
                }
            ],
        }
        repair_record, repair_comment = internal_record(
            721,
            722,
            {
                **value,
                "evidence_ref": f"https://github.com/{git.repository}/commit/{r}",
                "requested_effects": [
                    {"kind": "github-mutation", "payload_json": json.dumps(repair_payload)}
                ],
                "_native_development_predecessor": marker_evidence,
            },
            12,
        )
        repair_digest = hashlib.sha256(cast(str, repair_comment["body"]).encode()).hexdigest()
        repair_quality = {
            **marker_evidence,
            "request_comment_id": 721,
            "accepted_decision_sha256": repair_digest,
            "revision": r,
            "obligation_id": repair_obligation.obligation_id,
            "attempts": [asdict(green_r)],
        }
        publication = {
            **binding,
            "revision": r,
            "reviewed_revision": r,
            "quality": repair_quality,
            "dispatch": asdict(receipts[731]),
        }
        publish_record, publish_comment = internal_record(
            731,
            732,
            {
                **value,
                "result_kind": "ready",
                "evidence_ref": f"https://github.com/{git.repository}/commit/{r}",
                "requested_effects": [],
                "_native_implementation_delivery": publication,
            },
            56,
        )
        evidence_comments = (old_review, accept, repair_comment, r_review, publish_comment)
        current_issue = {"number": 322, "state": "open"}

        def read_r(repo: str, token: str, route: str) -> object:
            if route == "issues/322":
                return current_issue
            if route == "issues/comments/731":
                return {
                    **comment(731, "WORKER_RESULT", 55),
                    "issue_url": f"https://api.github.com/repos/{git.repository}/issues/802",
                }
            return publication_read(repo, token, route)

        def observe_record(
            accepted: bridge.ApplicationDecisionRecord,
            _source: WorkerRequest,
        ) -> bridge.ApplicationCompletion:
            bound = (
                marker_obligation
                if accepted == decision
                else repair_obligation
                if accepted == repair_record
                else None
            )
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "exact physical/native observation",
                accepted.request_comment_id,
                quality_obligation=bound,
            )

        def time_at(second: int) -> datetime:
            return datetime(2026, 10, 4, 6, 0, second, tzinfo=UTC)

        monkeypatch.setattr(
            bridge,
            "_development_acceptance_source",
            lambda *_a, **kw: receipts[kw["record"].request_comment_id],
        )
        monkeypatch.setattr(
            bridge,
            "_development_planning_boundary",
            lambda *_a, **kw: time_at(10 if kw["receipt"].run_id == 7211 else 54),
        )
        monkeypatch.setattr(
            bridge,
            "_historical_development_verdict",
            lambda *_a, **kw: (
                (kw["obligation"] == marker_obligation and kw["evidence"] == marker_evidence)
                or (kw["obligation"] == repair_obligation and kw["evidence"] == repair_quality)
            ),
        )
        monkeypatch.setattr(
            bridge,
            "_qualified_physical_original_accepted_effects",
            lambda **kw: bridge.parse_effect_batch(
                kw["record"].raw_worker_result,
                kw["source"],
                authorized_change=git.issue_change,
            ),
        )
        monkeypatch.setattr(
            bridge,
            "_native_strict_marker_evidence",
            lambda *_a, **kw: ((703, 1, 7031),) if kw["revision"] == r else (),
        )
        monkeypatch.setattr(bridge, "_derive_frontier", lambda **_kw: (r_frontier, True))
        monkeypatch.setattr(
            bridge,
            "_paged_list",
            lambda *_a, **_kw: evidence_comments if "comments" in _a[2] else (),
        )
        monkeypatch.setattr(
            bridge, "qualify_development_dispatch_source", lambda *_a, **_kw: receipts[731]
        )

        def completion_for_publication(*_a: object, **kw: object) -> bridge.ApplicationCompletion:
            accepted_ready = kw.get("_publication_probe") is not None
            records = [decision, repair_record] + ([publish_record] if accepted_ready else [])
            folded = bridge._settled_development_prefix(
                git.repository,
                TOKEN,
                source=git.source,
                accepted=records,
                decision_times={
                    709: time_at(5).isoformat(),
                    721: time_at(12).isoformat(),
                    731: time_at(56).isoformat(),
                },
                ingress_times={
                    709: time_at(4).isoformat(),
                    721: time_at(11).isoformat(),
                    731: time_at(55).isoformat(),
                },
                issue_comments=evidence_comments,
                accepted_state=observe_record,
                current_revision=d,
                dispatch_request_id=730,
                phase_a=not accepted_ready,
                current_issue=current_issue,
                lifecycle_events=(),
                read=read_r,
                publication_frontier=r_frontier,
            )
            if folded is None:
                return bridge.ApplicationCompletion("INVALID", "repaired publication fold rejected")
            owner, result_at_head = folded
            if accepted_ready:
                assert owner == publish_record
                return result_at_head
            assert owner == repair_record
            return replace(
                result_at_head,
                state="COMPLETE",
                quality_obligation=None,
                accepted_record=repair_record,
                accepted_decision_sha256=repair_digest,
                settled_quality_obligation=repair_obligation,
                quality_observation=bridge.NativeQualityObservation("PASS", (green_r,)),
            )

        monkeypatch.setattr(bridge, "qualify_application_completion", completion_for_publication)
        try:
            if case == "repaired-fresh":
                assert (
                    bridge.qualify_initial_implementation_delivery(
                        git.repository,
                        TOKEN,
                        source=git.source,
                        change=git.issue_change,
                        revision=r,
                        result_kind="ready",
                        request_comment_id=731,
                        current_revision=d,
                        default_branch="main",
                        read=read_r,
                    )
                    == publication
                )
            else:
                assert (
                    bridge.qualify_retained_implementation_delivery(
                        git.repository,
                        TOKEN,
                        source=git.source,
                        record=publish_record,
                        current_revision=d,
                        default_branch="main",
                        read=read_r,
                    )
                    == publication
                )
        finally:
            assert git.git("rev-parse", ref) == r
            assert tuple(git.mutations) == writes
        return

    # Independently qualify the lead's zero-ref-write native validation
    # occurrence. A later completion is not evidence at a prior handoff.
    lead_record = replace(decision, request_comment_id=811, role="lead", action="resolve-question")
    native_application = {
        **dispatch_run,
        "id": 812,
        "path": ".github/workflows/scheduled-agent-application.yml",
        "display_title": bridge.render_application_run_name(811),
    }
    validation_steps = (
        "Select the exact application-owned validation target",
        "Checkout exact validation target",
        "Verify exact validation checkout revision",
        "Validate exact OpenSpec target strictly",
        "Persist the derived successor after exact validation",
    )
    skipped_steps = (
        "Persist exact external carrier plan",
        "Upload exact external carrier plan",
        "End invocation at CarrierRequired boundary",
        "Upload pre-ACCEPT or interrupted application exception evidence",
        "Upload exact application recovery evidence",
        "Upload final exact application recovery evidence",
        "Upload post-validation application exception evidence",
    )
    step_times = [(29, 29), (29, 30), (30, 30), (30, 31), (31, 32), (32, 34), (34, 36)]
    job = {
        "id": 8121,
        "run_id": 812,
        "run_attempt": 1,
        "head_sha": d,
        "name": "apply",
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-10-04T06:00:29Z",
        "completed_at": "2026-10-04T06:00:37Z",
        "steps": [
            {
                "name": name,
                "conclusion": "success",
                "status": "completed",
                "started_at": f"2026-10-04T06:00:{start:02d}Z",
                "completed_at": f"2026-10-04T06:00:{end:02d}Z",
            }
            for name, (start, end) in zip(
                (
                    "Record exact checked-out default-branch revision",
                    "Freshly authorize and apply repository-owned effects",
                    *validation_steps,
                ),
                step_times,
                strict=True,
            )
        ]
        + [{"name": name, "conclusion": "skipped"} for name in skipped_steps],
    }

    def renewal_read(repo: str, token: str, route: str) -> object:
        if route == "actions/runs/812/attempts/1":
            return native_application
        if urlsplit(route).path == "actions/runs/812/attempts/1/jobs":
            return {"total_count": 1, "jobs": [job]}
        return publication_read(repo, token, route)

    def lead_log(repo: str, token: str, job_id: int) -> str:
        return (
            strict_log(repo, token, 7031).replace(
                "validation_target_sha=", "validation_target_revision="
            )
            if job_id == 8121
            else strict_log(repo, token, job_id)
        )

    monkeypatch.setattr(bridge, "_github_job_log", lead_log)

    def lead_before(second: int) -> datetime | None:
        return bridge._renewal_native_application(
            git.repository,
            TOKEN,
            record=lead_record,
            default_branch="main",
            formal_at=datetime(2026, 10, 4, 6, 0, second, tzinfo=UTC),
            ingress_at=datetime(2026, 10, 4, 6, 0, 28, tzinfo=UTC),
            accepted_at=datetime(2026, 10, 4, 6, 0, 30, tzinfo=UTC),
            validation_revision=t,
            read=renewal_read,
            runs=(native_application,),
        )

    route_ready = lead_before(35)
    assert route_ready == datetime(2026, 10, 4, 6, 0, 36, tzinfo=UTC)
    assert route_ready < datetime(2026, 10, 4, 6, 0, 40, tzinfo=UTC)
    assert lead_before(33) is None  # The formal claim preceded exact strict completion.
