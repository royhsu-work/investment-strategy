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
from investment_strategy import scheduled_agent_application_bridge as application
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_validation_resource as resource
from investment_strategy.scheduled_agent_action_model import (
    Action,
    ActionApplicationDecision,
    ActionSource,
    ApplicationDisposition,
    BoundedActionResult,
    ResultKind,
    TypedResult,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    CarrierRequired,
    QualifiedCarrierPlan,
    carrier_plan_document,
    carrier_pr_identity,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_formal_qualification import QualificationDecision
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from investment_strategy.workflow_dispatch import ObservationProvenance

from .test_issue_comment_bridge import _formal_frontier_comment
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


STRICT_STEPS = (
    "Checkout validation target",
    "Verify exact checkout revision",
    "Run actions/setup-node@v4",
    "Install qualified OpenSpec baseline",
    "Show OpenSpec version",
    "Qualify executable compatibility",
    "Show active changes",
    "Validate all OpenSpec artifacts",
)


@pytest.mark.parametrize(
    "case",
    [
        "exact-t",
        "projected-ready",
        "wrong-projection",
        "fresh-independent-successor",
        "fresh-current-spec-revised",
        "fresh-ready-after-findings",
        "fresh-ready-after-findings-wrong-premark-root-protected",
        "fresh-ready-after-findings-wrong-premark-role-protected",
        "fresh-ready-after-lead-save-settled",
        "fresh-ready-after-lead-save-multiple-commits",
        "fresh-ready-after-lead-save-wrong-protected",
        "fresh-ready-after-lead-save-wrong-validator-pin",
        "fresh-ready-after-lead-save-wrong-validator-compatibility",
        "fresh-ready-after-lead-save-wrong-validator-archive-helper",
        "fresh-ready-after-lead-save-wrong-task-scope",
        "fresh-ready-after-lead-save-wrong-review-head",
        "fresh-ready-after-lead-save-wrong-review-default",
        "fresh-ready-after-lead-save-wrong-review-tree",
        "fresh-ready-after-lead-save-unknown",
        "fresh-frontier-committed",
        "fresh-frontier-duplicate",
        "fresh-frontier-uncommitted",
        "fresh-frontier-missing-live-ingress",
        "fresh-direct-successor",
        "fresh-clear-red-prior-marker",
        "fresh-clear-red-prior-ordinary",
        "earlier-slice",
        "h-is-not-t",
        "same-path-drift",
        "repaired-fresh",
        "repaired-retained",
        "recovery-no-grant",
        "recovery-prior-grant",
        "recovery-unknown",
        "recovery-same-default",
        "recovery-replacement-readback",
        "recovery-replacement-old-plan-digest",
        "recovery-replacement-r3-public",
        "recovery-replacement-r3-public-after-main-advance",
        "recovery-replacement-r3-missing",
        "recovery-replacement-r3-ordinary-repair",
        "recovery-denied-native-planner",
        "recovery-prior-continuation",
        "recovery-unknown-title",
        "recovery-unrelated-non-emission",
    ],
)
def test_exact_native_quality_follows_the_one_physical_marker_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    settled_recurrence = case.endswith("-settled")
    findings_after_marker = case.startswith("fresh-ready-after-")
    lead_save = case.startswith("fresh-ready-after-lead-save")
    fresh = case.startswith("fresh-")
    clear = case.startswith("fresh-clear-")
    direct = case == "fresh-direct-successor"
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
    delta_path = f"openspec/changes/{git.issue_change}/specs/fixture-workflow/spec.md"
    proposal_path = f"openspec/changes/{git.issue_change}/proposal.md"
    design_path = f"openspec/changes/{git.issue_change}/design.md"
    duplicate = old_governed[old_governed.index("### Requirement:") :]
    distinct = duplicate.replace("Observed target", "Reviewed target").replace(
        "qualify the target", "preserve the observed target"
    )
    retained_delta = "## ADDED Requirements\n\n" + distinct
    fork = git.commit(
        {
            overlap: before + old_label,
            git.path: unchecked,
            QUALITY: "name: Quality\n",
            governed_path: old_governed,
            **(
                {bridge._MARKER_SPEC_PATH: old_governed}
                if case in {"projected-ready", "wrong-projection"}
                else {}
            ),
            ".github/workflows/openspec-validate.yml": "name: OpenSpec\n",
            ".github/openspec-version": "1.9.0\n",
            ".github/scripts/openspec_compatibility.py": "# Checked compatibility\n",
            ".github/scripts/openspec_archive.py": "# Checked archive helper\n",
            "AGENTS.md": "# Published authority\n",
            "agents/roles/executor.md": "# Published role\n",
        },
        "Common review base",
        (git.base,),
    )
    prior = git.commit(
        {
            design_path: "Approved change\n",
            **(
                {"AGENTS.md": "# Unrelated change to authority\n"}
                if case.endswith("-premark-root-protected")
                else {}
            ),
            **(
                {"agents/roles/executor.md": "# Unrelated change to role\n"}
                if case.endswith("-premark-role-protected")
                else {}
            ),
            **(
                {
                    proposal_path: "# Proposal\n\nPreserve caller behavior.\n",
                    delta_path: retained_delta + "\n" + duplicate,
                }
                if findings_after_marker
                else {}
            ),
        },
        "Approved OpenSpec",
        (fork,),
    )
    old_message = "Save implementation before marking"
    implementation = git.commit({overlap: after + old_label}, old_message, (prior,))
    earlier_mark_message = "Save previously verified progress"
    h = (
        git.commit({git.path: checked}, earlier_mark_message, (implementation,))
        if clear
        else implementation
    )
    change = {
        overlap: before + new_label,
        governed_path: old_governed.replace("qualify the target", "qualify the exact target"),
    }
    if fresh:
        change.pop(governed_path)
    if case == "same-path-drift":
        change[git.path] = unchecked + "\nNew acceptance text\n"
    d = fork if direct else git.commit(change, "Advance default independently", (fork,))
    review_default = (
        git.commit(
            {"docs/baseline.md": "Independent reviewed default"},
            "Advance default before renewed review",
            (d,),
        )
        if settled_recurrence
        else d
    )
    active_d = (
        git.commit(
            {"docs/unrelated.md": "Unrelated repository maintenance"},
            "Publish independent default change",
            (review_default,),
        )
        if settled_recurrence
        else d
    )
    git.base = h
    git.main = git.authorization = d
    git.set_head(h)
    git.git("update-ref", "refs/heads/main", d)
    git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], git.prs[0]["base"])["sha"] = fork
    git.message = (
        "Reopen exact task verification" if clear else "Mark the approved implementation task"
    )
    git.desired = git.blob(unchecked if clear else checked)
    marker = git.payload()
    ordinary = {
        **marker,
        "base_sha": prior,
        "message": old_message,
        "files": [
            {
                "path": overlap,
                "expected_sha": git.entries(prior)[overlap]["sha"],
                "blob_sha": git.entries(implementation)[overlap]["sha"],
            }
        ],
    }
    # Actual local blob is recognized through native fixture run/job/log reads.
    native: dict[int, tuple[str, str]] = {701: (h, h)}
    failing_native: set[int] = set()
    correction_runs: dict[int, str] = {}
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
                            "conclusion": "failure" if run in failing_native else "success",
                            "started_at": "2026-10-04T06:00:42Z"
                            if run in correction_runs
                            else "2026-10-04T06:00:59Z"
                            if run == 705
                            else "2026-10-04T06:00:32Z"
                            if fresh and run == 702
                            else "2026-10-04T06:00:18Z",
                            "completed_at": "2026-10-04T06:00:46Z"
                            if run in correction_runs
                            else "2026-10-04T06:01:00Z"
                            if run == 705
                            else "2026-10-04T06:00:36Z"
                            if fresh and run == 702
                            else "2026-10-04T06:00:24Z",
                            "steps": [
                                {
                                    "name": name,
                                    "number": index,
                                    "status": "completed",
                                    "conclusion": "failure"
                                    if run in failing_native and name == "Run tests"
                                    else "success",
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
                "event": "pull_request" if run in correction_runs else "push",
                "repository": {"full_name": repo},
                "head_repository": {"full_name": repo},
                "head_branch": git.branch,
                "head_sha": target,
                "status": "completed",
                "conclusion": "failure" if run in failing_native else "success",
                "created_at": "2026-10-04T06:00:41Z"
                if run in correction_runs
                else "2026-10-04T06:00:59Z"
                if run == 705
                else "2026-10-04T06:00:17Z"
                if run == 701
                else "2026-10-04T06:00:31Z",
                "updated_at": "2026-10-04T06:00:47Z"
                if run in correction_runs
                else "2026-10-04T06:01:01Z"
                if run == 705
                else "2026-10-04T06:00:25Z"
                if run == 701
                else "2026-10-04T06:00:37Z",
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
                f"quality_definition_sha={correction_runs.get(run, target)}",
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
    assert saved_h.target is not None and saved_h.target.revision == implementation, saved_h
    green_h = quality(h, 701)
    assert (green_h.outcome, green_h.checkout_revision) == ("PASS", h)
    prepared = prove_marker()
    if case == "same-path-drift":
        assert prepared.disposition == "CONTRADICTORY", prepared
        assert git.mutations == []
        assert git.head == h
        return
    assert (prepared.marker_normalization is None) == direct, prepared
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
    if case.startswith("recovery-"):
        _assert_accepted_marker_base_recovery(
            git,
            monkeypatch,
            case,
            marker,
            plan,
            h,
            d,
            t,
            overlap,
            next_default_content=before + new_label + "# new default-only recovery code\n",
        )
        return
    git.git("update-ref", ref, t, h)  # The sole isolated, non-force simulated Carrier effect.
    git.head = t
    cast(dict[str, object], git.prs[0]["head"])["sha"] = t
    assert not any(path.startswith("git/refs") for path in git.mutations)
    writes = tuple(git.mutations)
    proof = prove_marker()
    assert proof.target is not None and proof.witness is not None, proof
    assert proof.target.revision == t and proof.witness.native_marker_normalized != direct
    n = proof.witness.revisions.authored_parent if not direct else h
    if direct:
        assert git.git("show", "-s", "--format=%P", t).split() == [h]
    else:
        assert n is not None and git.git("show", "-s", "--format=%P", n).split() == [h, d]
    assert n is not None
    assert git.git("diff", "--name-only", n, t) == git.path
    assert git.entries(n)[git.path] == git.entries(h)[git.path]
    saved = prove_original()
    assert saved.target is not None and saved.target.revision == implementation, saved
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
    admission_result = json.dumps(
        {
            "schema": "scheduled-agent-dispatch-result/v1",
            "request_comment_id": 799,
            "disposition": "AUTHORIZE",
            "default_branch_revision": d,
            "issue_number": git.source.issue_number,
            "action": git.source.action,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    source_receipt = bridge.DevelopmentDispatchSource(
        799,
        798,
        1,
        7981,
        7991,
        "sha256:" + hashlib.sha256(admission_result).hexdigest(),
        d,
    )
    worker = "WORKER_RESULT\n" + json.dumps(value, sort_keys=True, separators=(",", ":"))
    if fresh:
        value["_native_development_dispatch"] = asdict(source_receipt)
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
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
        28 if fresh else 5,
    )
    decision = bridge.parse_application_decision(accept["body"])
    assert decision is not None
    cross_role = case.startswith("fresh-frontier-")
    revised_spec = case == "fresh-current-spec-revised" or cross_role or findings_after_marker
    projected_ready = case in {"projected-ready", "wrong-projection"} or revised_spec
    review_request = 703 if cross_role else 705
    review_tree = "0" * 40
    if case == "projected-ready" or revised_spec:
        projected = prepared.marker_normalization
        assert projected is not None
        review_tree = projected.tree
    review = comment(
        706 if projected_ready else 713,
        "\n".join(
            (
                "REVIEW_RESULT",
                "Workflow: #322",
                f"Change: {git.issue_change}",
                "Role: reviewer",
                "Action: review-openspec",
                "Result: PASS",
                f"Revision: {h if projected_ready else lead_target.revision}",
                f"Default-Branch-Revision: {d}",
                "Application-Correlation: "
                f"application:{review_request if projected_ready else 712}:322:"
                f"{git.issue_change}:"
                f"reviewer:review-openspec:pass:{d}",
                "Repository-derived successor: Executor / implement-change",
                *(
                    (f"Evidence: Default-Branch-Revision: {d} Integration-Tree: {review_tree}",)
                    if projected_ready
                    else ()
                ),
            )
        ),
        3 if projected_ready else 52,
    )
    old_review = comment(
        700 if projected_ready else 706,
        cast(str, review["body"])
        .replace(f"Revision: {t}", f"Revision: {h}")
        .replace(f"Default-Branch-Revision: {d}", f"Default-Branch-Revision: {fork}")
        .replace(
            f"application:{review_request if projected_ready else 712}:",
            f"application:{699 if projected_ready else 705}:",
        )
        .replace(f":review-openspec:pass:{d}", f":review-openspec:pass:{fork}"),
        0 if projected_ready else 2,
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

    dispatched_at = f"2026-10-04T06:00:{42 if settled_recurrence else 40}Z"
    dispatch_request = {
        **comment(
            801,
            f"DISPATCH_REQUEST\nRequested-At: {dispatched_at}",
            42 if settled_recurrence else 40,
        ),
        "issue_url": f"https://api.github.com/repos/{git.repository}/issues/802",
        "user": {"login": "proof-owner"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    dispatch_run = {
        **official_run,
        "id": 803,
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "event": "issue_comment",
        "head_sha": active_d,
        "head_branch": "main",
        "display_title": bridge.render_dispatch_run_name(801),
        "created_at": dispatched_at,
        "updated_at": "2026-10-04T06:00:49Z",
    }

    admission_comment = {
        **dispatch_request,
        **comment(799, "DISPATCH_REQUEST\nRequested-At: 2026-10-04T06:00:10Z", 10),
        "issue_url": dispatch_request["issue_url"],
        "user": dispatch_request["user"],
        "performed_via_github_app": dispatch_request["performed_via_github_app"],
    }
    admission_run = {
        **dispatch_run,
        "id": 798,
        "head_sha": d,
        "display_title": bridge.render_dispatch_run_name(799),
        "created_at": "2026-10-04T06:00:11Z",
        "updated_at": "2026-10-04T06:00:15Z",
    }
    admission_job = {
        "id": 7981,
        "run_id": 798,
        "run_attempt": 1,
        "head_sha": d,
        "name": "bridge",
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-10-04T06:00:12Z",
        "completed_at": "2026-10-04T06:00:15Z",
        "steps": [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in (
                "Check out authoritative default branch",
                "Record exact checked-out default-branch revision",
                "Plan exact correlated machine dispatch decision",
                "Upload exact run-scoped machine dispatch result",
            )
        ],
    }
    admission_ingress = {
        **comment(709, worker, 27),
        "issue_url": dispatch_request["issue_url"],
        "user": dispatch_request["user"],
        "performed_via_github_app": dispatch_request["performed_via_github_app"],
    }
    ready_planner_result = json.dumps(
        {
            "schema": "scheduled-agent-dispatch-result/v1",
            "request_comment_id": 801,
            "disposition": "AUTHORIZE",
            "default_branch_revision": active_d,
            "issue_number": git.source.issue_number,
            "action": git.source.action,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    ready_planner_artifact = {
        "id": 8038,
        "name": "dispatch-result.json",
        "expired": False,
        "digest": "sha256:" + hashlib.sha256(ready_planner_result).hexdigest(),
        "workflow_run": {"id": 803, "head_sha": active_d},
        "created_at": "2026-10-04T06:00:48Z",
    }
    observed_app_run = {
        **dispatch_run,
        "id": 810,
        "head_sha": d,
        "path": ".github/workflows/scheduled-agent-application.yml",
        "display_title": bridge.render_application_run_name(709),
        "created_at": "2026-10-04T06:00:27Z",
        "run_started_at": "2026-10-04T06:00:27Z",
        "updated_at": "2026-10-04T06:00:30Z",
    }
    observed_app_job = bridge.QualifiedApplicationJob(
        8101, "completed", "success", (("Upload exact external carrier plan", "success"),)
    )
    own_carrier_bytes = json.dumps(carrier_plan_document(plan), sort_keys=True).encode()
    admission_rows: dict[str, object] = {
        "issues/comments/709": admission_ingress,
        "issues/comments/799": admission_comment,
        "issues/802/comments": [admission_comment, admission_ingress, dispatch_request],
        "actions/runs/798": admission_run,
        "actions/runs/798/attempts/1": admission_run,
        "actions/runs/798/attempts/1/jobs": {"total_count": 1, "jobs": [admission_job]},
        "actions/runs/810/artifacts": {
            "total_count": 1,
            "artifacts": [
                {
                    "id": 8108,
                    "name": "carrier-plan.json",
                    "expired": False,
                    "digest": "sha256:" + hashlib.sha256(own_carrier_bytes).hexdigest(),
                    "workflow_run": {"id": 810, "head_sha": d},
                    "created_at": "2026-10-04T06:00:29Z",
                }
            ],
        },
        "actions/runs/803": dispatch_run,
        "actions/runs/803/artifacts": {"total_count": 1, "artifacts": [ready_planner_artifact]},
        "actions/artifacts/8038": ready_planner_artifact,
        "actions/artifacts/7991": {
            "id": 7991,
            "name": "dispatch-result.json",
            "expired": False,
            "digest": source_receipt.artifact_digest,
            "workflow_run": {"id": 798, "head_sha": d},
            "created_at": "2026-10-04T06:00:14Z",
        },
    }

    strict_queries: list[str] = []
    strict_runs = {703: official_run}
    fixture_artifacts: dict[str, bytes] = {}

    def publication_read(repo: str, token: str, route: str) -> object:
        url = urlsplit(route)
        if not route:
            return {"full_name": repo, "default_branch": "main"}
        if fresh and url.path in admission_rows:
            return admission_rows[url.path]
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
            runs = [admission_run, dispatch_run] if fresh else [dispatch_run]
            created = parse_qs(url.query).get("created")
            if created:
                start = created[0].removeprefix(">=")
                runs = [item for item in runs if str(item["created_at"]) >= start]
            return {"total_count": len(runs), "workflow_runs": runs}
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
                        "head_sha": active_d,
                        "name": "bridge",
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-10-04T06:00:44Z",
                        "completed_at": "2026-10-04T06:00:49Z",
                        "steps": [
                            {
                                "name": name,
                                "status": "completed",
                                "conclusion": "success",
                                "started_at": "2026-10-04T06:00:46Z",
                            }
                            for name in (
                                "Check out authoritative default branch",
                                "Record exact checked-out default-branch revision",
                                "Plan exact correlated machine dispatch decision",
                                "Upload exact run-scoped machine dispatch result",
                            )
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
                if revision == target_sha
                and query["event"] == (["pull_request"] if run in correction_runs else ["push"])
            ]
            return {"total_count": len(rows), "workflow_runs": rows}
        if url.path == f"contents/{strict_path}":
            ref_sha = parse_qs(url.query)["ref"][0]
            assert ref_sha in {t, d, git.main} | {revision for revision, _ in native.values()}
            return {
                "path": strict_path,
                "type": "file",
                "sha": git.entries(ref_sha)[strict_path]["sha"],
            }
        if url.path == "actions/workflows/openspec-validate.yml/runs":
            query = parse_qs(url.query)
            strict_queries.append(query["head_sha"][0])
            rows = [
                row
                for row in strict_runs.values()
                if [row["head_sha"]] == query["head_sha"] and [row["event"]] == query["event"]
            ]
            return {"total_count": len(rows), "workflow_runs": rows}
        path_segments = url.path.split("/")
        if path_segments[:2] == ["actions", "runs"] and len(path_segments) >= 5:
            strict_run = int(path_segments[2])
            row = strict_runs.get(strict_run)
            if row:
                if path_segments[-1] != "jobs":
                    return row
                hour = "06:00" if strict_run == 703 else "06:01"
                begin, end = ("30", "42") if strict_run == 703 else ("00", "10")
                first, last = ("35", "41") if strict_run == 703 else ("03", "09")
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": strict_run * 10 + 1,
                            "run_id": strict_run,
                            "run_attempt": 1,
                            "head_sha": row["head_sha"],
                            "name": "validate",
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": f"2026-10-04T{hour}:{begin}Z",
                            "completed_at": f"2026-10-04T{hour}:{end}Z",
                            "steps": [
                                {
                                    "name": name,
                                    "number": index,
                                    "status": "completed",
                                    "conclusion": "success",
                                    "started_at": f"2026-10-04T{hour}:{first}Z",
                                    "completed_at": f"2026-10-04T{hour}:{last}Z",
                                }
                                for index, name in enumerate(STRICT_STEPS, 1)
                            ],
                        }
                    ],
                }
        return read(repo, token, route)

    def strict_log(repo: str, token: str, job_id: int) -> str:
        row = strict_runs.get(job_id // 10)
        if row is None or job_id % 10 != 1:
            return log_read(repo, token, job_id)
        target = row["head_sha"]
        return "\n".join(
            (
                f"validation_target_repository={repo}",
                f"validation_target_sha={target}",
                f"validator_checkout_head={target}",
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
        run=observed_app_run,
        job=observed_app_job,
        read=publication_read,
    )
    assert obligation is not None and obligation.marker_normalized != direct
    assert green_t.checkout_revision == obligation.revision
    # Bind the original Dispatch receipt at the transport/provenance boundary;
    # the new planner's exact attempts, jobs, times, and checkout logs must
    # still independently qualify via the production Completion reducer.
    if fresh:

        def download(repo: str, _token: str, target: str) -> bytes:
            assert repo == git.repository
            if target in fixture_artifacts:
                return fixture_artifacts[target]
            if target == "actions/artifacts/7991/zip":
                return admission_result
            if target == "actions/artifacts/8038/zip":
                return ready_planner_result
            assert target == "actions/artifacts/8108/zip"
            return own_carrier_bytes

        monkeypatch.setattr(bridge, "read_github_artifact_bytes", download)
    else:
        monkeypatch.setattr(
            bridge, "_development_acceptance_source", lambda *_a, **_kw: source_receipt
        )
    monkeypatch.setattr(
        bridge,
        "plan_native_quality_verification",
        partial(bridge.plan_native_quality_verification, log_read=log_read),
    )
    if settled_recurrence:
        git.git("update-ref", "refs/heads/main", active_d, d)
        git.main = active_d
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
        current_revision=active_d,
        dispatch_request_id=801,
        phase_a=True,
        accepted_decision_sha256=accepted_digest,
        read=publication_read,
    )
    if settled_recurrence:
        git.git("update-ref", "refs/heads/main", d, active_d)
        git.main = d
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

    handoff: tuple[dict[str, object], ...] = ()
    if projected_ready:

        def transition(
            comment_id: int, role: str, action: str, kind: str, successor: str, second: int
        ) -> dict[str, object]:
            return comment(
                comment_id,
                "\n".join(
                    (
                        "ACTION_RESULT",
                        "Workflow: #322",
                        f"Change: {git.issue_change}",
                        f"Role: {role}",
                        f"Action: {action}",
                        f"Result: {kind}",
                        f"Revision: {h}",
                        f"Default-Branch-Revision: {d}",
                        f"Application-Correlation: application:{comment_id - 1}:322:"
                        f"{git.issue_change}:{role}:{action}:{kind.lower().replace('_', '-')}:{d}",
                        f"Repository-derived successor: {successor}",
                    )
                ),
                second,
            )

        handoff = (
            transition(
                702, "executor", "implement-change", "SPEC_BLOCKER", "Lead / resolve-question", 1
            ),
            transition(
                704,
                "lead",
                "resolve-question",
                "READY_FOR_OPENSPEC_REVIEW",
                "Reviewer / review-openspec",
                2,
            ),
        )
        old_review = comment(700, cast(str, old_review["body"]).split("\nEvidence:")[0], 0)

    def publication_binding(kind: str) -> dict[str, object] | None:
        return bridge._ordinary_marker_publication_binding(
            git.repository,
            TOKEN,
            source=git.source,
            frontier=frontier,
            record=decision,
            obligation=settled,
            comments=(old_review, *handoff, accept, review),
            lifecycle=(),
            current_revision=d,
            scope_renewal=None if projected_ready else (old_event, event),
            read=publication_read,
            result_kind=kind,
            fresh_marker_correction=projected_ready,
        )

    binding = publication_binding(result)
    if case == "wrong-projection":
        assert binding is None
        return
    if clear:
        assert binding is None
    else:
        assert binding is not None
        assert binding["scope_task_ids"] == ["1.1"] and binding["revision"] == t
        assert binding["reviewed_revision"] == (h if projected_ready else t)
        assert binding["marker_blob"] == git.desired
        assert binding["strict"] == [[703, 1, 7031]]
    later_defaults = (
        ("Advance only main", {"docs/independent.md": "Unrelated change\n"}, True),
        ("Change governed config", {"openspec/config.yaml": "schema: changed\n"}, False),
        (
            "Conflict with implementation",
            {overlap: after.replace("return value", "return 1") + new_label},
            False,
        ),
    )
    if case == "projected-ready":
        for subject, changes, reusable in later_defaults:
            advanced = git.commit(changes, subject, (d,))
            git.git("update-ref", "refs/heads/main", advanced, d)
            git.main = advanced
            later_binding = bridge._ordinary_marker_publication_binding(
                git.repository,
                TOKEN,
                source=git.source,
                frontier=frontier,
                record=decision,
                obligation=settled,
                comments=(old_review, *handoff, accept, review),
                lifecycle=(),
                current_revision=advanced,
                scope_renewal=None,
                read=publication_read,
                result_kind=result,
                fresh_marker_correction=True,
            )
            assert later_binding == (binding if reusable else None), subject
            if subject == "Change governed config":
                _, current_projection = bridge.native_openspec_integration(
                    git.repository, TOKEN, head=t, default=advanced
                )
                current_review = {
                    **review,
                    "body": cast(str, review["body"])
                    .replace(h, t)
                    .replace(d, advanced)
                    .split("Integration-Tree:")[0]
                    + f"Integration-Tree: {current_projection.tree}",
                }
                current_event = bridge.parse_formal_result(
                    current_review, current_revision=advanced
                )
                assert current_event is not None and current_event.valid
                for wrong_tree in (False, True):
                    receipt = (
                        {
                            **current_review,
                            "body": cast(str, current_review["body"]).replace(
                                current_projection.tree, "0" * 40
                            ),
                        }
                        if wrong_tree
                        else current_review
                    )
                    renewed = bridge._ordinary_marker_publication_binding(
                        git.repository,
                        TOKEN,
                        source=git.source,
                        frontier=replace(frontier, event=current_event),
                        record=decision,
                        obligation=settled,
                        comments=(old_review, *handoff, accept, receipt),
                        lifecycle=(),
                        current_revision=advanced,
                        scope_renewal=None,
                        read=publication_read,
                        result_kind=result,
                        fresh_marker_correction=True,
                    )
                    assert (renewed is not None) == (not wrong_tree)
                    if renewed is not None:
                        assert renewed["reviewed_revision"] == t
                        assert renewed["marker_revision"] == t
            assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
            git.git("update-ref", "refs/heads/main", d, advanced)
            git.main = d
    if not fresh:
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

    if fresh:
        scoped_frontier = frontier if revised_spec else replace(frontier, event=old_event)

        def successor(revision: str, *, with_effect: bool = False) -> dict[str, str]:
            body = {
                **value,
                "result_kind": "ready",
                "result_content": "Exact marker is ready.",
                "evidence_ref": f"https://github.com/{git.repository}/commit/{revision}",
                "requested_effects": value["requested_effects"] if with_effect else [],
            }
            body.pop("_native_development_dispatch", None)
            return {"body": "WORKER_RESULT\n" + json.dumps(body)}

        # Public reducer mount: the fixture supplies qualified formal
        # Stage-A/approved-scope evidence (separate contract tests cover that
        # semantic boundary). Application, native receipts, Git and Quality
        # are read through production code below.
        if not cross_role and not findings_after_marker:
            monkeypatch.setattr(bridge, "_derive_frontier", lambda **_kw: (scoped_frontier, True))
        if not revised_spec:
            monkeypatch.setattr(
                bridge, "_exact_fresh_marker_correction_context", lambda *_args: True
            )
        older = comment(
            708,
            cast(str, accept["body"]).replace("Request-Comment: 709", "Request-Comment: 707"),
            17,
        )
        if clear:
            earlier = (
                ordinary
                if case.endswith("-ordinary")
                else {
                    **marker,
                    "base_sha": implementation,
                    "message": earlier_mark_message,
                    "files": [
                        {
                            "path": git.path,
                            "expected_sha": git.entries(implementation)[git.path]["sha"],
                            "blob_sha": git.entries(h)[git.path]["sha"],
                        }
                    ],
                }
            )
            earlier_raw = json.dumps(
                {
                    **value,
                    "requested_effects": [
                        {"kind": "github-mutation", "payload_json": json.dumps(earlier)}
                    ],
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            older["body"] = (
                cast(str, older["body"])
                .replace(
                    hashlib.sha256(raw.encode()).hexdigest(),
                    hashlib.sha256(earlier_raw.encode()).hexdigest(),
                )
                .replace(
                    base64.b64encode(raw.encode()).decode(),
                    base64.b64encode(earlier_raw.encode()).decode(),
                )
            )
            failing_native.add(701)
            assert quality(h, 701).outcome == "PYTEST_STEP_FAILURE"
            observe_ancestry = bridge._proof_ancestry

            def no_older_ancestry(repo: str, token: str, base: str, after: str) -> frozenset[str]:
                assert (base, after) != (earlier["base_sha"], h), "older Git evidence unavailable"
                return observe_ancestry(repo, token, base, after)

            monkeypatch.setattr(bridge, "_proof_ancestry", no_older_ancestry)
        ready_ingress = {
            **comment(804, successor(t)["body"], 55),
            "issue_url": admission_ingress["issue_url"],
            "user": admission_ingress["user"],
            "performed_via_github_app": admission_ingress["performed_via_github_app"],
        }

        with_ready = False
        ready_acceptance: dict[str, object] | None = None
        repair_ingress: dict[str, object] | None = None
        repair_acceptance: dict[str, object] | None = None
        repair_followup = False
        followup_stamp = "2026-10-04T06:01:02Z"
        followup = {
            **dispatch_request,
            "id": 808,
            "body": f"DISPATCH_REQUEST\nRequested-At: {followup_stamp}",
            "created_at": followup_stamp,
            "updated_at": followup_stamp,
        }
        followup_run = {
            **dispatch_run,
            "id": 812,
            "display_title": bridge.render_dispatch_run_name(808),
            "status": "in_progress",
            "conclusion": None,
            "created_at": followup_stamp,
            "updated_at": "2026-10-04T06:01:08Z",
        }

        repaired_ready_ingress: dict[str, object] | None = None
        repaired_ready_acceptance: dict[str, object] | None = None
        followup_result = (
            ready_planner_result.decode()
            .replace('"request_comment_id":801', '"request_comment_id":808')
            .encode()
        )
        followup_artifact = {
            "id": 8128,
            "name": "dispatch-result.json",
            "expired": False,
            "digest": "sha256:" + hashlib.sha256(followup_result).hexdigest(),
            "workflow_run": {"id": 812, "head_sha": d},
            "created_at": "2026-10-04T06:01:09Z",
        }
        fixture_artifacts["actions/artifacts/8128/zip"] = followup_result

        source_content = bridge._content_text_at

        def read_fixture_content(repo: str, token: str, *, path: str, revision: str) -> str:
            if path == bridge._MARKER_SPEC_PATH:
                return (
                    "# Fixture\n\n## Purpose\n\nApproved scope.\n\n## Requirements\n\n"
                    "### Requirement: Valid guard\n\nShall preserve scope.\n"
                )
            return source_content(repo, token, path=path, revision=revision)

        monkeypatch.setattr(bridge, "_content_text_at", read_fixture_content)

        # The parent Reviewer ingress belongs to the pre-marker interval, not
        # to the bounded sample. Its ACCEPT and exact formal route move remain
        # on the source Issue, independently of the live transport suffix.
        review_raw = json.dumps(
            {
                "issue_number": git.source.issue_number,
                "change": git.issue_change,
                "role": "reviewer",
                "action": "review-openspec",
                "result_kind": "pass",
                "evidence_ref": f"https://github.com/{git.repository}/commit/{h}",
                "result_content": f"Default-Branch-Revision: {d} Integration-Tree: {review_tree}",
                "requested_effects": [],
                "_semantic_intent_version": 2,
            }
        )
        review_body = "WORKER_RESULT\n" + review_raw
        review_accept = comment(
            704,
            "\n".join(
                (
                    "APPLICATION_DECISION",
                    f"Request-Comment: {review_request}",
                    f"Request-Body-SHA256: {hashlib.sha256(review_body.encode()).hexdigest()}",
                    f"Authorization-Revision: {d}",
                    f"Issue: {git.source.issue_number}",
                    "Role: reviewer",
                    "Action: review-openspec",
                    f"Change: {git.issue_change}",
                    "Result-Kind: pass",
                    "Disposition: ACCEPTED",
                    f"Worker-Result-SHA256: {hashlib.sha256(review_raw.encode()).hexdigest()}",
                    f"Application-Intent-B64: {base64.b64encode(review_raw.encode()).decode()}",
                    "Reason: application accepted",
                )
            ),
            2,
        )
        proposal = comment(
            700,
            cast(
                str,
                _formal_frontier_comment(
                    700,
                    role="lead",
                    action="propose-change",
                    result="ready-for-openspec-review",
                    successor="Reviewer / review-openspec",
                    request_id=699,
                    issue_number=git.source.issue_number,
                    change=git.issue_change,
                    revision=d,
                )["body"],
            ),
            0,
        )

        def route_move(
            receipt: dict[str, object], before: str, after: str, second: int
        ) -> list[dict[str, object]]:
            stamp = f"2026-10-04T06:00:{second:02d}Z"
            return [
                {"id": receipt["id"], "event": "commented", "created_at": receipt["created_at"]},
                {
                    "id": 9000 + second * 2,
                    "event": "unlabeled",
                    "created_at": stamp,
                    "label": {"name": f"action:{before}"},
                },
                {
                    "id": 9001 + second * 2,
                    "event": "labeled",
                    "created_at": stamp,
                    "label": {"name": f"action:{after}"},
                },
            ]

        review_comments = [proposal, review_accept, review]
        if case == "fresh-frontier-duplicate":
            review_comments.insert(2, {**review_accept, "id": 705})
        review_timeline = route_move(proposal, "propose-change", "review-openspec", 1)
        review_timeline += route_move(review, "review-openspec", "implement-change", 4)
        if case == "fresh-frontier-uncommitted":
            review_timeline = review_timeline[:-2]

        # Distinct from the SPEC_BLOCKER renewal fixture above: an accepted
        # checked marker already exists before OpenSpec FINDINGS and a Lead
        # correction. The current PASS observes the post-correction target.
        actual_head = t
        post_save_review: list[dict[str, object]] = []
        post_save_timeline: list[dict[str, object]] = []
        correction_accept: dict[str, object] | None = None
        correction_ingress: dict[str, object] | None = None

        def signed_application(
            comment_id: int,
            at: int,
            ingress: Mapping[str, object],
            revision: str,
            action: Action,
            kind: ResultKind,
            *,
            semantic: bool = False,
            delivery: dict[str, object] | None = None,
        ) -> dict[str, object]:
            body = cast(str, ingress["body"])
            raw = body.removeprefix("WORKER_RESULT\n")
            if semantic:
                raw = effects.semantic_intent_payload(raw)
            if delivery is not None:
                raw = json.dumps({**json.loads(raw), "_native_implementation_delivery": delivery})
            typed = TypedResult(kind)
            successor = effects.next_action(action, typed)
            assert successor is not None
            return comment(
                comment_id,
                effects.render_application_decision_body(
                    request_comment_id=cast(int, ingress["id"]),
                    request_body=body,
                    authorization_revision=revision,
                    decision=ActionApplicationDecision(
                        ApplicationDisposition.ACCEPT,
                        ActionSource(322, git.issue_change, action, revision),
                        BoundedActionResult(322, git.issue_change, action, typed),
                        successor,
                        effects.role_for(successor),
                    ),
                    disposition="ACCEPTED",
                    raw_worker_result=raw,
                    reason="application accepted",
                ),
                at,
            )

        if findings_after_marker:
            if lead_save:
                correction_base = t
                if case.endswith("-multiple-commits"):
                    correction_base = git.commit(
                        {}, "Existing authorized no-tree-change checkpoint", (t,)
                    )
                scoped_changes = {}
                if case.endswith("-wrong-task-scope"):
                    scoped_changes[git.path] = checked.replace(
                        "Preserve the caller value", "Do not preserve caller value"
                    )
                if case.endswith("-wrong-protected"):
                    scoped_changes["AGENTS.md"] = "Unauthorized authority input."
                if case.endswith("-wrong-validator-pin"):
                    scoped_changes[".github/openspec-version"] = "1.8.0"
                if case.endswith("-wrong-validator-compatibility"):
                    scoped_changes[".github/scripts/openspec_compatibility.py"] = (
                        "# Skip compatibility"
                    )
                if case.endswith("-wrong-validator-archive-helper"):
                    scoped_changes[".github/scripts/openspec_archive.py"] = "# Skip archive proof"
                actual_head = git.commit(
                    {
                        proposal_path: "# Proposal\n\nPreserve caller behavior; omit duplicate.\n",
                        design_path: "Approved change; preserve implementation and tasks.\n",
                        delta_path: retained_delta,
                        **scoped_changes,
                    },
                    "Lead saves the authorized OpenSpec correction",
                    (correction_base,),
                )
                correction_runs[704] = git.git(
                    "commit-tree",
                    git.git("rev-parse", f"{actual_head}^{{tree}}"),
                    "-p",
                    d,
                    "-p",
                    actual_head,
                    stdin="Native pull_request workflow definition\n",
                )
                native[704] = (actual_head, actual_head)
                strict_runs[703] = {**official_run, "head_sha": actual_head}
                if not case.endswith("-wrong-task-scope"):
                    assert git.entries(actual_head)[git.path] == git.entries(t)[git.path]
                assert git.entries(actual_head)[overlap] == git.entries(t)[overlap]
                correction_manifest = {
                    **marker,
                    "base_sha": correction_base,
                    "message": "Lead saves the authorized OpenSpec correction",
                    "files": [
                        {
                            "path": path,
                            "expected_sha": git.entries(correction_base)[path]["sha"],
                            "blob_sha": git.entries(actual_head)[path]["sha"],
                        }
                        for path in (proposal_path, design_path, delta_path)
                    ],
                }
                correction_raw = json.dumps(
                    {
                        **{
                            key: item
                            for key, item in value.items()
                            if key != "_native_development_dispatch"
                        },
                        "role": "lead",
                        "action": "resolve-question",
                        "result_kind": "ready-for-openspec-review",
                        "result_content": "Remove only the duplicated requirement.",
                        "evidence_ref": f"https://github.com/{git.repository}/commit/{actual_head}",
                        "requested_effects": [
                            {
                                "kind": "github-mutation",
                                "payload_json": json.dumps(correction_manifest),
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
                correction_body = "WORKER_RESULT\n" + correction_raw
                correction_ingress = {
                    **admission_ingress,
                    "id": 720,
                    "body": correction_body,
                    "created_at": "2026-10-04T06:00:36Z",
                    "updated_at": "2026-10-04T06:00:36Z",
                }
                correction_accept = signed_application(
                    721,
                    37,
                    correction_ingress,
                    d,
                    Action.RESOLVE_QUESTION,
                    ResultKind.READY_FOR_OPENSPEC_REVIEW,
                )
            reviewed_h = t if case.endswith("wrong-review-head") else actual_head
            reviewed_d = "1" * 40 if case.endswith("wrong-review-default") else review_default
            reviewed_tree = (
                "0" * 40
                if case.endswith("wrong-review-tree")
                else git.git("rev-parse", reviewed_h + "^{tree}")
            )
            if settled_recurrence:
                reviewed_tree = git.git("merge-tree", "--write-tree", review_default, actual_head)
            planned = (
                (713, Action.IMPLEMENT_CHANGE, "spec-blocker", d, 31),
                (716, Action.RESOLVE_QUESTION, "ready-for-openspec-review", t, 33),
                (719, Action.REVIEW_OPENSPEC, "findings", t, 35),
                (722, Action.RESOLVE_QUESTION, "ready-for-openspec-review", actual_head, 38),
                (725, Action.REVIEW_OPENSPEC, "pass", reviewed_h, 39),
            )
            for identifier, action, kind, target, at in planned:
                following = effects.next_action(action, TypedResult(ResultKind(kind)))
                assert following is not None
                successor_role = effects.role_for(following).value.capitalize()
                record = _formal_frontier_comment(
                    identifier,
                    role=effects.role_for(action).value,
                    action=action.value,
                    result=kind,
                    successor=f"{successor_role} / {following.value}",
                    request_id=identifier - 2,
                    issue_number=git.source.issue_number,
                    change=git.issue_change,
                    revision=(review_default if identifier == 725 else d),
                )
                body = cast(str, record["body"]).replace(
                    f"Revision: {review_default if identifier == 725 else d}\n",
                    f"Revision: {target}\n",
                    1,
                )
                if action == Action.REVIEW_OPENSPEC:
                    body = body.replace("ACTION_RESULT", "REVIEW_RESULT", 1)
                if correction_accept and identifier == 722:
                    post_save_review.append(correction_accept)
                formal_comment = comment(identifier, body, at)
                post_save_review.append(formal_comment)
                post_save_timeline.extend(
                    route_move(formal_comment, action.value, following.value, at)
                )
            current_review = post_save_review[-1]
            current_review["body"] = (
                f"{current_review['body']}\nEvidence: Default-Branch-Revision: {reviewed_d} "
                f"Integration-Tree: {reviewed_tree}"
            )
            current_event = bridge.parse_formal_result(current_review, current_revision=d)
            assert current_event is not None and current_event.valid
            if settled_recurrence:
                post_save_timeline[:0] = route_move(
                    old_review, "review-openspec", "implement-change", 1
                )
                blocked_raw = json.dumps(
                    {
                        **{
                            key: item
                            for key, item in value.items()
                            if key != "_native_development_dispatch"
                        },
                        "result_kind": "blocked",
                        "result_content": "The exact delivery proof is not yet available.",
                        "evidence_ref": f"https://github.com/{git.repository}/commit/{review_default}",
                        "requested_effects": [],
                    }
                )
                blocked_body = "WORKER_RESULT\n" + blocked_raw
                blocked_ingress = {
                    **admission_ingress,
                    **comment(728, blocked_body, 41),
                    "issue_url": admission_ingress["issue_url"],
                    "user": admission_ingress["user"],
                    "performed_via_github_app": admission_ingress["performed_via_github_app"],
                }
                blocked_accept = signed_application(
                    729,
                    42,
                    blocked_ingress,
                    review_default,
                    Action.IMPLEMENT_CHANGE,
                    ResultKind.BLOCKED,
                    semantic=True,
                )
                blocked_worker = json.loads(
                    bridge._application_owned_worker_result(
                        blocked_raw,
                        source=git.source,
                        change=git.issue_change,
                        current_revision=review_default,
                        result_revision=review_default,
                        request_comment_id=728,
                    )
                )
                blocked_formal = comment(730, blocked_worker["result_content"], 43)
                post_save_review.extend((blocked_accept, blocked_formal))
                post_save_timeline.append(
                    {"id": 730, "event": "commented", "created_at": blocked_formal["created_at"]}
                )
            else:
                # Older fixture branches only exercise the delivery proof.
                monkeypatch.setattr(
                    bridge,
                    "_derive_frontier",
                    lambda **_kw: (replace(frontier, event=current_event), True),
                )
            ready_ingress["body"] = successor(actual_head)["body"]
        unknown_ingress = (
            {
                **admission_ingress,
                **comment(800, "WORKER_RESULT\n" + json.dumps({"issue_number": 322}), 52),
                "issue_url": admission_ingress["issue_url"],
                "user": admission_ingress["user"],
                "performed_via_github_app": admission_ingress["performed_via_github_app"],
            }
            if case.endswith("-unknown")
            else None
        )

        def mounted_read(repo: str, token: str, route: str) -> object:
            parts = urlsplit(route)
            endpoint = parts.path
            if endpoint == "issues/comments/809" and repaired_ready_ingress:
                return repaired_ready_ingress
            if endpoint == "issues/comments/813" and repaired_ready_acceptance:
                return repaired_ready_acceptance
            if repair_followup:
                if endpoint in ("actions/runs/812", "actions/runs/812/attempts/1"):
                    return followup_run
                if endpoint == "issues/comments/808":
                    return followup
                if endpoint == "actions/workflows/scheduled-agent-bridge.yml/runs":
                    since = parse_qs(parts.query).get("created")
                    assert since is not None
                    cutoff = since[0].removeprefix(">=")
                    rows = [
                        row
                        for row in (admission_run, dispatch_run, followup_run)
                        if str(row["created_at"]) >= cutoff
                    ]
                    return {"total_count": len(rows), "workflow_runs": rows}
                if endpoint == "actions/runs/812/artifacts":
                    return {"total_count": 1, "artifacts": [followup_artifact]}
                if endpoint == "actions/artifacts/8128":
                    return followup_artifact
                if endpoint == "actions/runs/812/attempts/1/jobs":
                    completed = followup_run["status"] == "completed"
                    required_steps = (
                        "Check out authoritative default branch",
                        "Record exact checked-out default-branch revision",
                        "Plan exact correlated machine dispatch decision",
                        "Upload exact run-scoped machine dispatch result",
                    )
                    steps = [
                        {
                            "name": name,
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": "2026-10-04T06:01:05Z",
                        }
                        for name in required_steps
                    ]
                    return {
                        "total_count": 1,
                        "jobs": [
                            {
                                "id": 8121,
                                "run_id": 812,
                                "run_attempt": 1,
                                "head_sha": d,
                                "name": "bridge",
                                "status": followup_run["status"],
                                "conclusion": followup_run["conclusion"],
                                "started_at": "2026-10-04T06:01:03Z",
                                "completed_at": "2026-10-04T06:01:11Z" if completed else None,
                                "steps": steps if completed else [steps[2]],
                            }
                        ],
                    }
            if cross_role and endpoint == f"issues/comments/{review_request}":
                raise AssertionError("committed predecessor ingress is outside the live suffix")
            if endpoint == "issues/322/comments":
                if findings_after_marker:
                    return [old_review, accept, *post_save_review]
                return (
                    (review_comments if cross_role else [old_review])
                    + [older, accept]
                    + ([review] if revised_spec and not cross_role else [])
                    + ([ready_acceptance] if ready_acceptance else [])
                    + ([repair_acceptance] if repair_acceptance else [])
                    + ([repaired_ready_acceptance] if repaired_ready_acceptance else [])
                )
            if endpoint == "issues/322/timeline":
                if findings_after_marker:
                    return post_save_timeline
                return review_timeline if cross_role else []
            if settled_recurrence and endpoint == "issues/comments/728":
                return blocked_ingress
            if correction_ingress and endpoint == "issues/comments/720":
                return correction_ingress
            if correction_accept and endpoint == "issues/comments/721":
                return correction_accept
            if findings_after_marker and endpoint in ("issues/322", "issues/802"):
                if endpoint == "issues/322":
                    issue_row = git.api(repo, token, endpoint)
                    assert isinstance(issue_row, dict)
                    return {
                        **issue_row,
                        "comments": 2 + len(post_save_review),
                        **(
                            {"labels": [{"name": f"action:{git.routing}"}]}
                            if settled_recurrence
                            else {}
                        ),
                    }
                shard = publication_read(repo, token, endpoint)
                assert isinstance(shard, dict)
                return {
                    **shard,
                    "comments": (
                        3
                        + int(with_ready)
                        + int(unknown_ingress is not None)
                        + int(correction_ingress is not None)
                        + int(settled_recurrence)
                    ),
                }
            if endpoint in ("issues/comments", "issues/802/comments"):
                if endpoint == "issues/comments" and not findings_after_marker:
                    assert parse_qs(parts.query).get("since") in (
                        ["2026-10-04T06:00:27Z"],
                        ["2026-10-04T06:00:28Z"],
                        ["2026-10-04T06:00:58Z"],
                    )
                return (
                    [admission_comment, admission_ingress]
                    + ([correction_ingress] if correction_ingress else [])
                    + ([unknown_ingress] if unknown_ingress else [])
                    + ([blocked_ingress] if settled_recurrence else [])
                    + [dispatch_request]
                    + ([ready_ingress] if with_ready else [])
                    + ([repair_ingress] if repair_ingress else [])
                    + ([followup] if repair_followup else [])
                    + ([repaired_ready_ingress] if repaired_ready_ingress else [])
                )
            if endpoint == "issues/comments/804":
                return repair_ingress or ready_ingress
            if endpoint == "issues/comments/806" and repair_acceptance:
                return repair_acceptance
            if endpoint == "issues/comments/707":
                raise AssertionError("older UNKNOWN transport must not be read")
            if endpoint == "actions/workflows/scheduled-agent-application.yml/runs":
                at = parse_qs(parts.query).get("created")
                if unknown_ingress is not None and at is None:
                    raise OSError("unobservable competing native Application")
                original = "2026-10-04T06:00:27Z"
                bounded = f"{original}..2026-10-04T06:00:28Z"
                assert at in ([f">={original}"], [">=2026-10-04T06:00:55Z"], [bounded])
                rows = [observed_app_run] if at in ([f">={original}"], [bounded]) else []
                if repair_ingress and at != [bounded]:
                    rows.append(
                        {
                            **observed_app_run,
                            "id": 811,
                            "display_title": bridge.render_application_run_name(804),
                            "created_at": "2026-10-04T06:00:56Z",
                            "run_started_at": "2026-10-04T06:00:56Z",
                            "updated_at": "2026-10-04T06:00:59Z",
                        }
                    )
                return {"total_count": len(rows), "workflow_runs": rows}
            if endpoint == "actions/runs/811/attempts/1/jobs":
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": 8111,
                            "run_id": 811,
                            "run_attempt": 1,
                            "name": "apply",
                            "status": "completed",
                            "conclusion": "success",
                            "steps": [],
                        },
                    ],
                }
            if endpoint == "actions/jobs/8101":
                return {
                    "id": 8101,
                    "run_id": 810,
                    "run_attempt": 1,
                    "head_sha": d,
                    "name": "apply",
                    "status": "completed",
                    "conclusion": "success",
                    "started_at": "2026-10-04T06:00:27Z",
                    "completed_at": "2026-10-04T06:00:30Z",
                    "steps": [
                        {
                            "name": "Upload exact external carrier plan",
                            "conclusion": "success",
                            "started_at": "2026-10-04T06:00:28Z",
                            "completed_at": "2026-10-04T06:00:29Z",
                        }
                    ],
                }
            if endpoint == "actions/runs/810/attempts/1/jobs":
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": 8101,
                            "run_id": 810,
                            "run_attempt": 1,
                            "name": "apply",
                            "status": "completed",
                            "conclusion": "success",
                            "steps": [
                                {
                                    "name": "Upload exact external carrier plan",
                                    "conclusion": "success",
                                }
                            ],
                        }
                    ],
                }
            return publication_read(repo, token, route)

        if findings_after_marker:
            git.set_head(actual_head)
            git.git("update-ref", "refs/heads/main", active_d, d)
            git.main = active_d
            with_ready = True

            def api(repo: str, token: str, route: str, **kw: object) -> object:
                assert kw.get("method", "GET") == "GET", route
                return mounted_read(repo, token, route)

            monkeypatch.setattr(bridge, "_github_json", api)
            monkeypatch.setattr(effects, "_github_json", api)
            monkeypatch.setattr(application, "_github_json", api)
            monkeypatch.setattr(
                bridge,
                "qualify_initial_implementation_delivery",
                partial(bridge.qualify_initial_implementation_delivery, read=api),
            )
            adapter = effects.GitHubEffectAdapter(
                git.repository,
                TOKEN,
                git.source,
                authorized_change=git.issue_change,
                current_revision=active_d,
                request_comment_id=804,
                expected_result_kind="ready",
            )
            if settled_recurrence:
                qualify_ready = partial(
                    bridge.qualify_initial_implementation_delivery,
                    git.repository,
                    TOKEN,
                    source=git.source,
                    change=git.issue_change,
                    revision=actual_head,
                    result_kind="ready",
                    request_comment_id=804,
                    current_revision=active_d,
                    default_branch="main",
                )
                # The canonical prior result exists before the Worker but
                # after the same planner on the adverse counterfactual.
                original_at = blocked_formal["created_at"]
                assert post_save_timeline[-1]["id"] == blocked_formal["id"]
                blocked_formal["created_at"] = blocked_formal["updated_at"] = post_save_timeline[
                    -1
                ]["created_at"] = "2026-10-04T06:00:53Z"
                assert qualify_ready() is None
                blocked_formal["created_at"] = blocked_formal["updated_at"] = post_save_timeline[
                    -1
                ]["created_at"] = original_at
                sealed = qualify_ready()
                assert sealed is not None and sealed["revision"] == actual_head
                assert (
                    sealed["review_comment_id"] == 725
                    and sealed["marker_request_comment_id"] == 709
                )
                accepted_ready = signed_application(
                    805,
                    56,
                    ready_ingress,
                    active_d,
                    Action.IMPLEMENT_CHANGE,
                    ResultKind.READY,
                    semantic=True,
                    delivery=sealed,
                )
                ready = _formal_frontier_comment(
                    806,
                    action="implement-change",
                    role="executor",
                    result="ready",
                    successor="Reviewer / review-implementation",
                    request_id=804,
                    issue_number=322,
                    change=git.issue_change,
                    revision=active_d,
                )
                ready_body = cast(str, ready["body"]).replace(
                    f"Revision: {active_d}\n",
                    f"Revision: {actual_head}\n",
                    1,
                )
                digest = hashlib.sha256(
                    json.dumps(sealed, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                observed_ready = comment(
                    806, f"{ready_body}\nEvidence: native-delivery:{digest}", 57
                )
                post_save_review.extend((accepted_ready, observed_ready))
                git.routing = "review-implementation"
                post_save_timeline.extend(
                    route_move(observed_ready, "implement-change", git.routing, 58)
                )
                ready_record = bridge.parse_application_decision(accepted_ready["body"])
                assert ready_record is not None
                assert application._review_predecessor_carrier(
                    git.repository,
                    TOKEN,
                    WorkerRequest(322, "reviewer", git.routing),
                    git.issue_change,
                    active_d,
                ) == (None, actual_head)
                assert (
                    bridge.qualify_retained_implementation_delivery(
                        git.repository,
                        TOKEN,
                        source=git.source,
                        record=ready_record,
                        current_revision=active_d,
                        default_branch="main",
                        read=api,
                    )
                    == sealed
                )
                assert qualify_ready() is None
                assert git.git("rev-parse", ref) == actual_head and tuple(git.mutations) == writes
                return
            effect = effects.StagedEffect(
                "issue-comment",
                json.dumps(
                    {"issue_number": 322, "body": f"ACTION_RESULT\nRevision: {actual_head}"}
                ),
            )
            accepted = adapter.validate_implementation_delivery(effect)
            assert git.git("rev-parse", ref) == actual_head and tuple(git.mutations) == writes
            if "-wrong-" in case or case.endswith("-unknown"):
                assert not accepted
            else:
                assert accepted, (
                    "The currently reviewed carrier has the already-settled task markers"
                )
                assert adapter.guard(effect)
            return

        if case == "fresh-frontier-committed":
            # Sanity-check the actual persisted consequence contract in
            # isolation. It has no transport and must need no job read.
            review_record = bridge.parse_application_decision(review_accept["body"])
            assert review_record is not None

            def committed_only(repo: str, token: str, path: str) -> object:
                assert not path.startswith(("actions/", "issues/comments")), path
                return mounted_read(repo, token, path)

            consequence = bridge._accepted_application_state(
                repository=git.repository,
                token=TOKEN,
                source=WorkerRequest(git.source.issue_number, "reviewer", "review-openspec"),
                record=review_record,
                issue_comments=tuple(review_comments),
                lifecycle_events=tuple(review_timeline),
                current_issue=cast(
                    Mapping[str, object], mounted_read(git.repository, TOKEN, "issues/322")
                ),
                current_revision=d,
                read=committed_only,
            )
            assert consequence.state == "COMPLETE", consequence
            assert consequence.request_comment_id == review_request

        missing_live = case == "fresh-frontier-missing-live-ingress"
        quality_before_clear_observation = len(observed)
        if not missing_live:
            mounted_result = bridge.qualify_application_completion(
                git.repository,
                TOKEN,
                source=git.source,
                current_revision=d,
                now=datetime(2026, 10, 4, 7, tzinfo=UTC),
                read=mounted_read,
                _require_current_marker=cross_role,
            )
            if case in ("fresh-frontier-duplicate", "fresh-frontier-uncommitted"):
                assert mounted_result.state in ("INVALID", "AMBIGUOUS"), mounted_result
                assert mounted_result.quality_obligation is None
                assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
                return
            assert mounted_result.state == "RESUMABLE", (
                mounted_result.reason,
                mounted_result.request_comment_id,
            )
            assert mounted_result.quality_obligation == obligation
            if clear:
                assert mounted_result.fresh_marker_source == source_receipt
                assert h not in observed[quality_before_clear_observation:]
                assert git.git("show", f"{t}:{git.path}") == unchecked.rstrip()

        with_ready = not missing_live
        mounted_ready = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=d,
            now=datetime(2026, 10, 4, 7, tzinfo=UTC),
            read=mounted_read,
            current_dispatch_request_comment_id=801,
            current_dispatch_issue_number=802,
            phase_a_request_comment_id=804,
            _require_current_marker=cross_role,
        )
        if cross_role:
            assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
            if missing_live:
                assert mounted_ready.state == "INVALID", mounted_ready
                assert mounted_ready.reason == "application-completion-phase-a-source-invalid"
                assert mounted_ready.qualified_delivery_evidence is None
                return
        if clear:
            assert mounted_ready.state == "INVALID", mounted_ready
            assert mounted_ready.qualified_delivery_evidence is None
            assert h not in observed[quality_before_clear_observation:]
            assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
            # The exact-T PASS can support the next ordinary implementation,
            # not formal delivery and not a re-use of preimage H Quality.
            with_ready = False
            ordinary_after_clear = {
                **value,
                "requested_effects": [
                    {
                        "kind": "github-mutation",
                        "payload_json": json.dumps(
                            {
                                **ordinary,
                                "base_sha": t,
                                "files": [
                                    {
                                        "path": overlap,
                                        "expected_sha": git.entries(t)[overlap]["sha"],
                                        "blob_sha": git.blob(after + new_label + "# Continue\n"),
                                    }
                                ],
                            }
                        ),
                    }
                ],
            }
            ordinary_after_clear.pop("_native_development_dispatch", None)
            repair_ingress = {
                **ready_ingress,
                "body": "WORKER_RESULT\n" + json.dumps(ordinary_after_clear),
            }
            continued = bridge.qualify_application_completion(
                git.repository,
                TOKEN,
                source=git.source,
                current_revision=d,
                now=datetime(2026, 10, 4, 7, tzinfo=UTC),
                read=mounted_read,
                current_dispatch_request_comment_id=801,
                current_dispatch_issue_number=802,
                phase_a_request_comment_id=804,
            )
            assert continued.state == "COMPLETE", continued
            assert bridge.development_predecessor_evidence(continued, d) == evidence
            positive_marker = {
                **ordinary_after_clear,
                "requested_effects": [
                    {
                        "kind": "github-mutation",
                        "payload_json": json.dumps(
                            {
                                **marker,
                                "base_sha": t,
                                "message": "Re-mark now verified task",
                                "files": [
                                    {
                                        "path": git.path,
                                        "expected_sha": git.entries(t)[git.path]["sha"],
                                        "blob_sha": git.entries(h)[git.path]["sha"],
                                    }
                                ],
                            }
                        ),
                    }
                ],
            }
            repair_ingress = {
                **ready_ingress,
                "body": "WORKER_RESULT\n" + json.dumps(positive_marker),
            }
            remarked = bridge.qualify_application_completion(
                git.repository,
                TOKEN,
                source=git.source,
                current_revision=d,
                now=datetime(2026, 10, 4, 7, tzinfo=UTC),
                read=mounted_read,
                current_dispatch_request_comment_id=801,
                current_dispatch_issue_number=802,
                phase_a_request_comment_id=804,
                _require_current_marker=True,
            )
            assert remarked.state == "COMPLETE", remarked
            assert bridge.development_predecessor_evidence(remarked, d) == evidence
            assert h not in observed[quality_before_clear_observation:]
            assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
            return
        assert mounted_ready.state == "COMPLETE", mounted_ready
        assert bridge.development_predecessor_evidence(mounted_ready, d) == evidence
        if cross_role:
            assert mounted_ready.fresh_marker_source == source_receipt
            assert mounted_ready.quality_observation is not None
            assert mounted_ready.quality_observation.attempts == (green_t,)
            return
        if revised_spec:
            assert mounted_ready.fresh_marker_source == source_receipt
            with_ready = False
            for subject, changes, reusable in later_defaults:
                advanced = git.commit(changes, subject, (d,))
                git.git("update-ref", "refs/heads/main", advanced, d)
                git.main = advanced
                if reusable:
                    assert (
                        bridge._saved_development_quality_obligation(
                            git.repository,
                            TOKEN,
                            record=decision,
                            accepted_decision_sha256=accepted_digest,
                            issue_comments=(accept, review),
                            current_revision=advanced,
                            run=observed_app_run,
                            job=observed_app_job,
                            read=publication_read,
                        )
                        == obligation
                    )
                observed_at_advanced_default = bridge.qualify_application_completion(
                    git.repository,
                    TOKEN,
                    source=git.source,
                    current_revision=advanced,
                    now=datetime(2026, 10, 4, 7, tzinfo=UTC),
                    read=mounted_read,
                    _require_current_marker=True,
                )
                # Current governed changes, or even a separate current
                # integration conflict, do not unwrite the original exact T.
                assert observed_at_advanced_default.state == "RESUMABLE"
                assert observed_at_advanced_default.fresh_marker_source == source_receipt
                assert observed_at_advanced_default.quality_obligation == obligation
                assert observed_at_advanced_default.qualified_carrier is None
                assert observed_at_advanced_default.accepted_proof is None
                assert observed_at_advanced_default.recovery_artifact is None
                assert observed_at_advanced_default.marker_continuation_body is None
                assert observed_at_advanced_default.qualified_delivery_evidence is None
                assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
                assert git.git("show", "-s", "--format=%P", f"{t}^") == f"{h} {d}"
                git.git("update-ref", "refs/heads/main", d, advanced)
                git.main = d
            return

        preserves = bridge._marker_governed_paths_preserved

        def approved_fixture_scope(*args: object, **kwargs: object) -> bool:
            if kwargs.get("fresh_marker_correction") is True:
                return True
            return bool(preserves(*args, **kwargs))  # type: ignore[arg-type]

        monkeypatch.setattr(bridge, "_marker_governed_paths_preserved", approved_fixture_scope)
        delivery = bridge.qualify_initial_implementation_delivery(
            git.repository,
            TOKEN,
            source=git.source,
            change=git.issue_change,
            revision=t,
            result_kind="ready",
            request_comment_id=804,
            current_revision=d,
            default_branch="main",
            read=mounted_read,
        )
        assert delivery is not None
        ready_projection = json.loads(cast(str, ready_ingress["body"]).partition("\n")[2])
        ready_projection["_native_implementation_delivery"] = delivery
        ready_raw = json.dumps(ready_projection, sort_keys=True, separators=(",", ":"))
        ready_acceptance = comment(
            805,
            cast(str, accept["body"])
            .replace("Request-Comment: 709", "Request-Comment: 804")
            .replace(
                hashlib.sha256(worker.encode()).hexdigest(),
                hashlib.sha256(cast(str, ready_ingress["body"]).encode()).hexdigest(),
            )
            .replace("Result-Kind: more-implementation-required", "Result-Kind: ready")
            .replace(
                hashlib.sha256(raw.encode()).hexdigest(),
                hashlib.sha256(ready_raw.encode()).hexdigest(),
            )
            .replace(
                base64.b64encode(raw.encode()).decode(),
                base64.b64encode(ready_raw.encode()).decode(),
            ),
            58,
        )
        published = bridge.parse_application_decision(ready_acceptance["body"])
        assert published is not None
        retained = bridge.qualify_retained_implementation_delivery(
            git.repository,
            TOKEN,
            source=git.source,
            record=published,
            current_revision=d,
            default_branch="main",
            read=mounted_read,
        )
        assert retained == delivery
        assert retained["marker_request_comment_id"] == 709
        assert retained["marker_revision"] == t
        # The original producer remains at D; only the currently observed
        # default advances. Exact T must stay bound to its authentic producer.
        retained_ready = ready_acceptance
        with_ready = False
        ready_acceptance = None
        advanced = git.commit(
            {"docs/independent.md": "Unrelated change\n"}, "Advance only main", (d,)
        )
        git.git("update-ref", "refs/heads/main", advanced, d)
        git.main = advanced
        observed_at_advanced_default = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=advanced,
            now=datetime(2026, 10, 4, 7, tzinfo=UTC),
            read=mounted_read,
        )
        assert observed_at_advanced_default.fresh_marker_source == source_receipt
        assert observed_at_advanced_default.quality_obligation == obligation
        git.git("update-ref", "refs/heads/main", d, advanced)
        git.main = d
        ready_acceptance = retained_ready
        with_ready = True
        assert ready_acceptance is not None
        # An unrecognized peer descendant cannot consume T's already green
        # verification, request auxiliary Quality on T, or publish READY.
        peer = git.commit(
            {"docs/peer.md": "Intervening authorized peer content\n"}, "Peer content", (t,)
        )
        with_ready = False
        ready_acceptance = None
        git.set_head(peer)
        assert git.git("rev-parse", ref) == peer
        moved = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=d,
            now=datetime(2026, 10, 4, 7, tzinfo=UTC),
            read=mounted_read,
        )
        assert moved.state == "INVALID"
        assert moved.quality_obligation is None and moved.settled_quality_obligation is None
        git.set_head(t)
        with_ready = True
        ready_acceptance = retained_ready
        assert ready_acceptance is not None
        # An independently accepted ordinary repair on top of the marker
        # retains real peer content; only this revision can own current Quality.
        repair_head = git.commit(
            {overlap: after + new_label + "# repair after exact T failure\n"},
            "Ordinary repair",
            (t,),
        )
        git.set_head(repair_head)
        failing_native.add(702)
        failed_t = quality(t, 702)
        assert failed_t.outcome == "PYTEST_STEP_FAILURE"
        repair_payload = {
            **marker,
            "base_sha": t,
            "message": "Ordinary repair",
            "files": [
                {
                    "path": overlap,
                    "expected_sha": git.entries(t)[overlap]["sha"],
                    "blob_sha": git.entries(repair_head)[overlap]["sha"],
                }
            ],
        }
        repair_worker = {
            **value,
            "evidence_ref": f"https://github.com/{git.repository}/commit/{repair_head}",
            "requested_effects": [
                {"kind": "github-mutation", "payload_json": json.dumps(repair_payload)}
            ],
        }
        repair_worker.pop("_native_development_dispatch", None)
        original_repair = "WORKER_RESULT\n" + json.dumps(repair_worker)
        repair_ingress = {**ready_ingress, "body": original_repair}
        repair_receipt = bridge.DevelopmentDispatchSource(
            801,
            803,
            1,
            8031,
            8038,
            "sha256:" + hashlib.sha256(ready_planner_result).hexdigest(),
            d,
        )
        repair_intent = json.dumps(
            {
                **repair_worker,
                "_native_development_dispatch": asdict(repair_receipt),
                "_native_development_predecessor": {**evidence, "attempts": [asdict(failed_t)]},
            }
        )
        repair_acceptance = comment(
            806,
            cast(str, accept["body"])
            .replace("Request-Comment: 709", "Request-Comment: 804")
            .replace(
                hashlib.sha256(worker.encode()).hexdigest(),
                hashlib.sha256(original_repair.encode()).hexdigest(),
            )
            .replace(
                hashlib.sha256(raw.encode()).hexdigest(),
                hashlib.sha256(repair_intent.encode()).hexdigest(),
            )
            .replace(
                base64.b64encode(raw.encode()).decode(),
                base64.b64encode(repair_intent.encode()).decode(),
            ),
            58,
        )
        with_ready = False
        ready_acceptance = None
        repaired = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=d,
            now=datetime(2026, 10, 4, 7, tzinfo=UTC),
            read=mounted_read,
        )
        assert repaired.state == "RESUMABLE", repaired
        assert repaired.quality_obligation is not None
        assert repaired.quality_obligation.revision == repair_head
        assert repaired.settled_quality_obligation is None and repaired.quality_observation is None
        assert repaired.normalized_marker_repair_origin is not None
        assert repaired.normalized_marker_repair_origin[0] == decision
        repair_followup = True
        native[705] = repair_head, repair_head
        verified_repair = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=d,
            now=datetime(2026, 10, 4, 7, tzinfo=UTC),
            read=mounted_read,
            current_dispatch_request_comment_id=808,
            current_dispatch_issue_number=802,
        )
        assert verified_repair.state == "COMPLETE", verified_repair
        assert verified_repair.settled_quality_obligation == repaired.quality_obligation
        assert verified_repair.quality_observation is not None
        assert verified_repair.quality_observation.outcome == "PASS"
        assert [
            row.checkout_revision for row in verified_repair.quality_observation.attempts or ()
        ] == [repair_head]
        # Even exact R Quality cannot substitute for strict validation of R.
        # Fixture publisher still has only T's native Strict. Its exact source
        # must not satisfy the ordinary marker publication binder for R.
        assert verified_repair.settled_quality_obligation is not None
        assert (
            bridge._ordinary_marker_publication_binding(
                git.repository,
                TOKEN,
                source=git.source,
                frontier=scoped_frontier,
                record=decision,
                obligation=verified_repair.settled_quality_obligation,
                result_kind="ready",
                comments=(old_review, accept),
                lifecycle=(),
                current_revision=d,
                scope_renewal=None,
                read=mounted_read,
                marker_obligation=repaired.normalized_marker_repair_origin[1],
                fresh_marker_correction=True,
            )
            is None
        )
        assert repair_head in strict_queries
        # Use the real ordinary governed-scope applicability at R. The
        # mounted formal review event and the provider corpus are fixtures.
        monkeypatch.setattr(bridge, "_marker_governed_paths_preserved", preserves)
        strict_runs[707] = {**official_run, "id": 707, "head_sha": repair_head}
        followup_run.update(
            status="completed", conclusion="success", updated_at="2026-10-04T06:01:11Z"
        )
        repaired_ready_ingress = {
            **ready_ingress,
            "id": 809,
            "body": successor(repair_head)["body"],
            "created_at": "2026-10-04T06:01:15Z",
            "updated_at": "2026-10-04T06:01:15Z",
        }
        repaired_delivery = bridge.qualify_initial_implementation_delivery(
            git.repository,
            TOKEN,
            source=git.source,
            change=git.issue_change,
            revision=repair_head,
            result_kind="ready",
            request_comment_id=809,
            current_revision=d,
            default_branch="main",
            read=mounted_read,
        )
        assert repaired_delivery is not None
        assert repaired_delivery["marker_revision"] == t
        assert repaired_delivery["revision"] == repair_head
        assert repaired_delivery["reviewed_revision"] == h
        r_dispatch = repaired_delivery["dispatch"]
        assert isinstance(r_dispatch, Mapping) and r_dispatch["dispatch_request_comment_id"] == 808
        assert repaired_delivery["strict"] == [[707, 1, 7071]]
        r_quality = repaired_delivery["quality"]
        assert isinstance(r_quality, Mapping) and r_quality["revision"] == repair_head
        assert r_quality["request_comment_id"] == 804
        r_ready_body = cast(str, repaired_ready_ingress["body"])
        r_ready_intent = json.loads(r_ready_body.partition("\n")[2])
        assert r_ready_intent["requested_effects"] == []
        r_ready_intent["_native_implementation_delivery"] = repaired_delivery
        r_ready_raw = json.dumps(r_ready_intent, sort_keys=True, separators=(",", ":"))
        repaired_ready_acceptance = {
            **comment(
                813,
                cast(str, accept["body"])
                .replace("Request-Comment: 709", "Request-Comment: 809")
                .replace(
                    hashlib.sha256(worker.encode()).hexdigest(),
                    hashlib.sha256(r_ready_body.encode()).hexdigest(),
                )
                .replace("Result-Kind: more-implementation-required", "Result-Kind: ready")
                .replace(
                    hashlib.sha256(raw.encode()).hexdigest(),
                    hashlib.sha256(r_ready_raw.encode()).hexdigest(),
                )
                .replace(
                    base64.b64encode(raw.encode()).decode(),
                    base64.b64encode(r_ready_raw.encode()).decode(),
                ),
                59,
            ),
            "created_at": "2026-10-04T06:01:18Z",
            "updated_at": "2026-10-04T06:01:18Z",
        }
        r_ready_record = bridge.parse_application_decision(repaired_ready_acceptance["body"])
        assert r_ready_record is not None
        assert (
            bridge.qualify_retained_implementation_delivery(
                git.repository,
                TOKEN,
                source=git.source,
                record=r_ready_record,
                current_revision=d,
                default_branch="main",
                read=mounted_read,
            )
            == repaired_delivery
        )
        assert git.git("rev-parse", ref) == repair_head
        assert tuple(git.mutations) == writes
        repaired_ready_ingress = repaired_ready_acceptance = None
        monkeypatch.setattr(bridge, "_marker_governed_paths_preserved", approved_fixture_scope)
        repair_followup = False
        git.set_head(t)
        failing_native.clear()
        repair_ingress = repair_acceptance = None
        ready_acceptance = retained_ready
        assert ready_acceptance is not None
        with_ready = True
        # A valid-shaped READY must not redirect the fresh owner's T/Quality
        # evidence to the unrelated older accepted marker.
        tampered = {**delivery, "marker_request_comment_id": 707}
        ready_projection["_native_implementation_delivery"] = tampered
        other_raw = json.dumps(ready_projection, sort_keys=True, separators=(",", ":"))
        ready_acceptance["body"] = (
            cast(str, ready_acceptance["body"])
            .replace(
                hashlib.sha256(ready_raw.encode()).hexdigest(),
                hashlib.sha256(other_raw.encode()).hexdigest(),
            )
            .replace(
                base64.b64encode(ready_raw.encode()).decode(),
                base64.b64encode(other_raw.encode()).decode(),
            )
        )
        attributed_to_old = bridge.parse_application_decision(ready_acceptance["body"])
        assert attributed_to_old is not None
        assert (
            bridge.qualify_retained_implementation_delivery(
                git.repository,
                TOKEN,
                source=git.source,
                record=attributed_to_old,
                current_revision=d,
                default_branch="main",
                read=mounted_read,
            )
            is None
        )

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
        assert binding is not None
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


def _assert_accepted_marker_base_recovery(
    git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    marker: dict[str, object],
    plan: CarrierPlan,
    h: str,
    d: str,
    t: str,
    overlap: str,
    *,
    next_default_content: str,
) -> None:
    """Real Git geometry, with bounded native Application and grant inventory I/O."""
    ref = f"refs/heads/{git.branch}"
    reported_base = dict(cast(Mapping[str, object], git.prs[0]["base"]))
    writes = tuple(git.mutations)
    assert git.git("rev-parse", ref) == h
    assert carrier_pr_identity(git.prs[0]) == plan.expected["pull_request"]
    same_default = case.endswith("same-default")
    r3 = "-r3-" in case
    replacement_readback = r3 or case.endswith(
        ("replacement-readback", "replacement-old-plan-digest")
    )
    d_prime = (
        d
        if same_default
        else git.commit(
            {overlap: next_default_content}, "Effective recovery implementation on default", (d,)
        )
    )
    git.git("update-ref", "refs/heads/main", d_prime, d)
    git.main = d_prime
    assert git.prs[0]["base"] == reported_base  # Historical GitHub PR anchor never moved.
    assert git.git("rev-parse", "refs/heads/main") == d_prime
    task = cast(list[dict[str, str]], marker["files"])[0]
    original_n = git.git("show", "-s", "--format=%P", t)
    assert git.git("show", "-s", "--format=%P", original_n).split() == [h, d]
    assert git.git("diff", "--name-only", original_n, t) == task["path"]
    assert git.entries(h)[task["path"]]["sha"] == task["expected_sha"]
    if not same_default:
        base_to_default = set(git.git("diff", "--name-only", d, d_prime).splitlines())
        base_to_target = set(git.git("diff", "--name-only", d, t).splitlines())
        assert base_to_default.intersection(base_to_target) == {overlap}
        assert overlap != task["path"]
        assert (
            carrier._divergence_evidence(
                git.repository,
                TOKEN,
                pr=git.prs[0],
                head_sha=t,
                default_revision=d_prime,
                read=git.api,
            )
            == "NEEDS_RECONCILIATION"
        )
        assert git.entries(h)[task["path"]] == git.entries(d_prime)[task["path"]]

    def json_bytes(value: object) -> bytes:
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

    def digest(value: bytes) -> str:
        return "sha256:" + hashlib.sha256(value).hexdigest()

    worker_id, old_accept, history_dispatch, dispatch = (
        7455533875,
        7455733488,
        7458155000,
        7458155001,
    )
    application_run, grant_run, application_job = 47636115196, 47638517869, 146039576359
    recovered_run, recovered_job = 47639040101, 146049200001
    old_carrier_id, recovery_id, history_artifact_id = 15982264750, 15982588120, 15982734854
    role, action = git.source.role, git.source.action
    receipt = bridge.DevelopmentDispatchSource(
        worker_id - 1,
        grant_run - 1,
        1,
        application_job - 1,
        history_artifact_id - 1,
        "sha256:" + "b" * 64,
        d,
    )
    original = json_bytes(
        {
            "issue_number": git.source.issue_number,
            "change": git.issue_change,
            "role": role,
            "action": action,
            "result_kind": "more-implementation-required",
            "evidence_ref": f"https://github.com/{git.repository}/commit/{h}",
            "result_content": "Save only the original task markers.",
            **({"_native_development_dispatch": asdict(receipt)} if r3 else {}),
            "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(marker)}],
        }
    )
    worker = json.loads(original)
    worker.pop("_native_development_dispatch", None)
    worker_body = b"WORKER_RESULT\n" + json_bytes(worker)
    accept_body = "\n".join(
        (
            "APPLICATION_DECISION",
            f"Request-Comment: {worker_id}",
            f"Request-Body-SHA256: {hashlib.sha256(worker_body).hexdigest()}",
            f"Authorization-Revision: {d}",
            f"Issue: {git.source.issue_number}",
            f"Role: {role}",
            f"Action: {action}",
            f"Change: {git.issue_change}",
            "Result-Kind: more-implementation-required",
            "Disposition: ACCEPTED",
            f"Worker-Result-SHA256: {hashlib.sha256(original).hexdigest()}",
            f"Application-Intent-B64: {base64.b64encode(original).decode()}",
            "Reason: application accepted",
        )
    )
    accepted = bridge.parse_application_decision(accept_body)
    assert accepted is not None
    accept_digest = hashlib.sha256(accept_body.encode()).hexdigest()

    def runtime_comment(identity: int, body: str, minute: str, *, shard: int) -> dict[str, object]:
        stamp = f"2026-12-06T09:{minute}:00Z"
        return {
            "id": identity,
            "body": body,
            "created_at": stamp,
            "updated_at": stamp,
            "issue_url": f"https://api.github.com/repos/{git.repository}/issues/{shard}",
            "user": {"login": "proof-owner"},
            "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
        }

    source_issue = git.source.issue_number
    original_worker = runtime_comment(worker_id, worker_body.decode(), "08", shard=543)
    old_decision = {
        **runtime_comment(old_accept, accept_body, "11", shard=source_issue),
        "user": {"login": "github-actions[bot]"},
        "performed_via_github_app": {"slug": "github-actions"},
    }
    former = runtime_comment(
        history_dispatch,
        "DISPATCH_REQUEST\nRequested-At: 2026-12-06T09:13:00Z",
        "13",
        shard=543,
    )
    active = runtime_comment(
        dispatch,
        "DISPATCH_REQUEST\nRequested-At: 2026-12-06T09:15:00Z",
        "15",
        shard=544,
    )
    app_run: dict[str, object] = {
        "id": application_run,
        "run_attempt": 1,
        "head_sha": d,
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
        "event": "issue_comment",
        "path": ".github/workflows/scheduled-agent-application.yml",
        "display_title": bridge.render_application_run_name(worker_id),
        "repository": {"full_name": git.repository},
        "head_repository": {"full_name": git.repository},
        "created_at": "2026-12-06T09:10:00Z",
        "updated_at": "2026-12-06T09:12:00Z",
    }
    prior_run = {
        **app_run,
        "id": grant_run,
        "workflow_id": 777,
        "head_sha": d,
        "path": ".github/workflows/scheduled-agent-bridge.yml",
        "display_title": bridge.render_dispatch_run_name(history_dispatch),
        "created_at": "2026-12-06T09:13:00Z",
        "run_started_at": "2026-12-06T09:13:01Z",
        "updated_at": "2026-12-06T09:14:00Z",
    }
    plan_bytes = json_bytes(carrier_plan_document(plan))
    qualified = QualifiedCarrierPlan(
        worker_id, application_run, 1, old_carrier_id, digest(plan_bytes), plan
    )
    old_plan_bytes = plan_bytes
    old_run = app_run
    original_failure = {
        "unfinished_boundary": "carrier-required",
        "mutation_status": "not-complete",
        "reason": "carrier_required",
        "completed_effect_indexes": [],
        "completed_effect_sha256": [],
        "carrier_plan_id": plan.plan_id,
    }
    failure_sha256 = hashlib.sha256(json_bytes(original_failure)).hexdigest()
    original_document = {
        "schema": "scheduled-agent-application-recovery/v1",
        "repository": git.repository,
        "issue_number": source_issue,
        "role": role,
        "action": action,
        "request_comment_id": worker_id,
        "accepted_decision_sha256": accept_digest,
        "trigger_comment_id": worker_id,
        "run_id": application_run,
        "run_attempt": 1,
        "current_revision": d,
        "authorization_revision": d,
        "recovery_attempt": 1,
        "recovery_episode_sha256": "9" * 64,
        "prior_failure_evidence_sha256": [],
        "predecessor": None,
        "failure_evidence": original_failure,
        "failure_evidence_sha256": failure_sha256,
        "continuation_eligible": True,
    }
    old_recovery_bytes = json_bytes(original_document)
    recovery_digest = digest(old_recovery_bytes)
    recovery = bridge.ApplicationRecoveryArtifact(
        application_run,
        1,
        application_job,
        recovery_id,
        recovery_digest,
        worker_id,
        accept_digest,
        failure_sha256,
        "9" * 64,
        1,
        True,
        original_document,
    )
    prior_continuation = bridge.render_application_continuation_request(
        repository=git.repository,
        issue_number=source_issue,
        original_request_comment_id=worker_id,
        accepted_decision_sha256=accept_digest,
        predecessor_run_id=application_run,
        predecessor_run_attempt=1,
        predecessor_job_id=application_job,
        predecessor_artifact_id=recovery_id,
        predecessor_artifact_digest=recovery_digest,
        failure_evidence_sha256=recovery.failure_evidence_sha256,
        recovery_episode_sha256=recovery.recovery_episode_sha256,
    )
    if case.endswith("prior-continuation"):
        prior_run["head_sha"] = d_prime
    prior_revision = cast(str, prior_run["head_sha"])
    prior_result = bridge.render_dispatch_result_document(
        request_comment_id=history_dispatch,
        default_branch_revision=prior_revision,
        decision=bridge.DispatchDecision(
            "COMPLETE",
            ObservationProvenance.QUALIFIED,
            (source_issue,),
            (),
            None,
            None,
            "FAIL_CLOSED",
            "application-completion-carrier-required"
            if case.endswith("prior-grant")
            else "application-completion-continuation-required"
            if case.endswith("prior-continuation")
            else "development-review-continuity-unqualified",
        ),
        qualified_carrier=qualified if case.endswith("prior-grant") else None,
        application_continuation=(
            prior_continuation if case.endswith(("prior-grant", "prior-continuation")) else None
        ),
    ).encode()
    original_recovery = recovery
    carrier_artifact_id = old_carrier_id
    artifact_calls: list[int] = []
    t_prime: str | None = None
    continuation_trigger: int | None = None
    runtime_comments: tuple[dict[str, object], ...] = (original_worker, former, active)
    replacement_bytes = b""
    if replacement_readback:
        # Exact local geometry only; staged receipt below models an already
        # legitimately authorized replacement for this readback contract test.
        tree = git.git("merge-tree", "--write-tree", h, d_prime).splitlines()[0]
        n_prime = git.git(
            "commit-tree",
            tree,
            "-p",
            h,
            "-p",
            d_prime,
            stdin=materialization._native_normalization_message(git.issue_change, marker_only=True),
        )
        t_prime = git.commit(
            {task["path"]: git.git("cat-file", "blob", task["blob_sha"]) + "\n"},
            cast(str, marker["message"]),
            (n_prime,),
        )
        assert git.git("show", "-s", "--format=%P", n_prime).split() == [h, d_prime]
        assert git.git("diff", "--name-only", n_prime, t_prime) == task["path"]
        assert git.entries(t_prime)[task["path"]]["sha"] == task["blob_sha"]
        assert git.git("merge-base", d_prime, t_prime) == d_prime
        assert git.entries(n_prime)[task["path"]] == git.entries(h)[task["path"]]
        trigger = dispatch + 1
        continuation_trigger = trigger
        trigger_comment = runtime_comment(trigger, prior_continuation, "16", shard=544)
        runtime_comments += (trigger_comment,)
        new_tree = git.git("rev-parse", f"{t_prime}^{{tree}}")
        replacement_plan = make_carrier_plan(
            repository=plan.repository,
            issue_number=plan.issue_number,
            change=plan.change,
            action=plan.action,
            authorization_revision=d_prime,
            operation=plan.operation,
            target=plan.target,
            expected={**plan.expected, "commit_parents": [n_prime], "commit_tree_sha": new_tree},
            requested={
                **plan.requested,
                "sha": t_prime,
                "commit_parents": [n_prime],
                "commit_tree_sha": new_tree,
            },
            expected_postcondition={
                **plan.expected_postcondition,
                "ref_sha": t_prime,
                "pull_request_head_sha": t_prime,
                "commit_sha": t_prime,
                "commit_parents": [n_prime],
                "commit_tree_sha": new_tree,
            },
        )
        plan_bytes = json_bytes(carrier_plan_document(replacement_plan))
        carrier_artifact_id += 100
        app_run = {
            **app_run,
            "id": recovered_run,
            "head_sha": d_prime,
            "display_title": bridge.render_application_run_name(trigger),
            "created_at": "2026-12-06T09:16:00Z",
            "updated_at": "2026-12-06T09:17:00Z",
            "run_started_at": "2026-12-06T09:16:01Z",
        }
        recovery = replace(
            recovery,
            run_id=recovered_run,
            job_id=recovered_job,
            artifact_id=recovery_id + 100,
            artifact_digest="sha256:" + "a" * 64,
            recovery_attempt=2,
            failure_evidence_sha256="b" * 64,
            document={
                **recovery.document,
                "trigger_comment_id": trigger,
                "current_revision": d_prime,
                "failure_evidence": {
                    **cast(Mapping[str, object], recovery.document["failure_evidence"]),
                    "carrier_plan_id": replacement_plan.plan_id,
                },
                "predecessor": {
                    "run_id": application_run,
                    "run_attempt": 1,
                    "job_id": application_job,
                    "artifact_id": recovery_id,
                    "artifact_digest": recovery_digest,
                    "failure_evidence_sha256": original_recovery.failure_evidence_sha256,
                    "recovery_attempt": 1,
                },
            },
        )
        replacement_document = {
            **recovery.document,
            "run_id": recovered_run,
            "recovery_attempt": 2,
            "prior_failure_evidence_sha256": [original_recovery.failure_evidence_sha256],
            "failure_evidence_sha256": hashlib.sha256(
                json_bytes(recovery.document["failure_evidence"])
            ).hexdigest(),
        }
        replacement_bytes = json_bytes(replacement_document)
        # Model exact observed postcondition in the isolated Git fixture, not an
        # application exercise that would manufacture authorization at D′.
        git.set_head(t_prime)
        assert git.prs[0]["base"] == reported_base
        # Verify the existing downstream validation-only eligibility once the
        # detached test geometry actually includes D′. No further ref write.
        executor = git.source
        lead = WorkerRequest(source_issue, "lead", "resolve-question")
        git.source, git.routing = lead, lead.action
        target = resource.resolve_validation_resource_target(
            resource.ValidationResourcePlan(
                True,
                source=lead,
                pr_number=324,
                expected_change=git.issue_change,
            ),
            repository=git.repository,
            token=TOKEN,
            default_branch="main",
        )
        assert target.revision == t_prime
        git.source, git.routing = executor, executor.action
        assert git.git("rev-parse", ref) == t_prime and tuple(git.mutations) == writes

    unrelated_id, unrelated_run_id = dispatch + 10, grant_run + 10
    unrelated = runtime_comment(unrelated_id, "Read-only #496 evidence note", "17", shard=496)
    unrelated_run = {
        **prior_run,
        "id": unrelated_run_id,
        "display_title": bridge.render_dispatch_run_name(unrelated_id),
        "created_at": "2026-12-06T09:17:00Z",
        "run_started_at": "2026-12-06T09:17:01Z",
        "updated_at": "2026-12-06T09:18:00Z",
    }
    if case.endswith("unrelated-non-emission"):
        runtime_comments += (unrelated,)

    def inventory_read(repo: str, token: str, route: str) -> object:
        if route == "":
            return {"full_name": git.repository, "default_branch": "main"}
        path = urlsplit(route).path
        if path == f"contents/{QUALITY}":
            blob = git.api(repo, token, route)
            return {**blob, "path": QUALITY} if isinstance(blob, Mapping) else blob
        if path == "actions/workflows/scheduled-agent-application.yml/runs":
            if r3:
                assert parse_qs(urlsplit(route).query).get("created") == [">=2026-12-06T09:08:00Z"]
                observations["app"] += 1
                return {"total_count": 2, "workflow_runs": [app_run, old_run]}
            return {"total_count": 1, "workflow_runs": [app_run]}
        if path == "actions/workflows/scheduled-agent-bridge.yml/runs":
            runs = [prior_run]
            if case.endswith("unknown-title"):
                runs.append({**prior_run, "id": grant_run + 1, "display_title": "Unbound Dispatch"})
            if case.endswith("unrelated-non-emission"):
                runs.append(unrelated_run)
            return {"total_count": len(runs), "workflow_runs": runs}
        if path == "issues/496":
            return {"number": 496, "title": "Architecture evidence", "labels": []}
        if path == f"actions/runs/{unrelated_run_id}/attempts/1":
            return unrelated_run
        workflow_path = ".github/workflows/scheduled-agent-bridge.yml"
        if path == f"contents/{workflow_path}" and case.endswith("unrelated-non-emission"):
            return {"path": workflow_path, "type": "file", "sha": bridge._NO_EMISSION_WORKFLOW_BLOB}
        if path == f"actions/runs/{unrelated_run_id}/attempts/1/jobs":
            job = {
                "id": unrelated_run_id + 100,
                "run_id": unrelated_run_id,
                "run_attempt": 1,
                "head_sha": d,
                "name": "bridge",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-06T09:17:01Z",
                "completed_at": "2026-12-06T09:17:59Z",
            }
            names = (
                (2, "Check out authoritative default branch", "success"),
                (5, "Record exact checked-out default-branch revision", "success"),
                (6, "Plan exact correlated machine dispatch decision", "success"),
                (7, "Upload qualified non-writing Runtime repair admission", "skipped"),
                (8, "Upload exact run-scoped machine dispatch result", "skipped"),
            )
            return {
                "total_count": 2,
                "jobs": [
                    {
                        **job,
                        "steps": [
                            {
                                "number": number,
                                "name": name,
                                "status": "completed",
                                "conclusion": conclusion,
                                "started_at": f"2026-12-06T09:17:{number:02d}Z",
                                "completed_at": f"2026-12-06T09:17:{number:02d}Z",
                            }
                            for number, name, conclusion in names
                        ],
                    },
                    {
                        **job,
                        "id": unrelated_run_id + 101,
                        "name": "verify_quality",
                        "conclusion": "skipped",
                        "steps": [],
                    },
                ],
            }
        if path == f"actions/runs/{unrelated_run_id}/artifacts":
            return {"total_count": 0, "artifacts": []}
        if path == f"actions/runs/{grant_run}/attempts/1/jobs":
            planner_steps = (
                "Check out authoritative default branch",
                "Record exact checked-out default-branch revision",
                "Plan exact correlated machine dispatch decision",
                "Upload exact run-scoped machine dispatch result",
            )
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": grant_run + 100,
                        "name": "bridge",
                        "run_id": grant_run,
                        "run_attempt": 1,
                        "head_sha": prior_revision,
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-12-06T09:13:01Z",
                        "completed_at": "2026-12-06T09:13:59Z",
                        "steps": [
                            {
                                "name": name,
                                "status": "completed",
                                "conclusion": (
                                    "failure"
                                    if name == planner_steps[-1]
                                    and case.endswith("denied-native-planner")
                                    else "success"
                                ),
                            }
                            for name in planner_steps
                        ],
                    }
                ],
            }
        if path == f"actions/runs/{application_run}":
            return old_run
        if r3 and path == f"actions/runs/{recovered_run}":
            return app_run
        if r3 and path == f"actions/jobs/{recovered_job}":
            return current_apply_job
        if path in {
            f"actions/runs/{app_run['id']}/attempts/1/jobs",
            f"actions/runs/{application_run}/attempts/1/jobs",
        }:
            historic = path == f"actions/runs/{application_run}/attempts/1/jobs"
            if r3 and not historic:
                return {"total_count": 1, "jobs": [current_apply_job]}
            observed_run = old_run if historic else app_run
            return {
                "total_count": 1,
                "jobs": [
                    {
                        "id": application_job if historic else recovery.job_id,
                        "run_id": observed_run["id"],
                        "run_attempt": 1,
                        "head_sha": observed_run["head_sha"],
                        "name": "apply",
                        "status": "completed",
                        "conclusion": "success",
                        "steps": [
                            {
                                "name": "Upload exact external carrier plan",
                                "conclusion": "success",
                                "number": 1,
                            },
                            {
                                "name": "Upload exact application recovery evidence",
                                "conclusion": "success",
                                "number": 2,
                            },
                        ],
                    }
                ],
            }
        if route.startswith("actions/runs/") and "/artifacts?" in route:
            run_id = int(route.split("/")[2])
            if run_id == grant_run:
                artifact = {
                    "id": history_artifact_id,
                    "name": "dispatch-result.json",
                    "expired": False,
                    "digest": "sha256:" + "0" * 64
                    if case.endswith("unknown")
                    else digest(prior_result),
                    "created_at": "2026-12-06T09:13:58Z",
                    "workflow_run": {"id": grant_run, "head_sha": prior_revision},
                }
            elif replacement_readback and run_id == application_run:
                return {
                    "total_count": 2,
                    "artifacts": [
                        {
                            "id": aid,
                            "name": name,
                            "expired": False,
                            "digest": (
                                "sha256:" + "0" * 64
                                if aid == old_carrier_id and case.endswith("old-plan-digest")
                                else digest(content)
                            ),
                            "workflow_run": {"id": application_run, "head_sha": d},
                        }
                        for aid, name, content in (
                            (old_carrier_id, "carrier-plan.json", old_plan_bytes),
                            (recovery_id, "application-recovery-evidence", old_recovery_bytes),
                        )
                    ],
                }
            else:
                assert run_id == app_run["id"]
                artifact = {
                    "id": carrier_artifact_id,
                    "name": "carrier-plan.json",
                    "expired": False,
                    "digest": digest(plan_bytes),
                    "workflow_run": {"id": run_id, "head_sha": app_run["head_sha"]},
                }
            if r3 and run_id == recovered_run:
                artifact["created_at"] = "2026-12-06T09:16:34Z"
                return {
                    "total_count": 2,
                    "artifacts": [
                        artifact,
                        {
                            **artifact,
                            "id": recovery.artifact_id,
                            "name": "application-recovery-evidence",
                            "digest": "sha256:" + "0" * 64
                            if case.endswith("missing")
                            else digest(replacement_bytes),
                        },
                    ],
                }
            return {"total_count": 1, "artifacts": [artifact]}
        if route.startswith("issues/comments/"):
            rows = (*runtime_comments, old_decision)
            return next(row for row in rows if row["id"] == int(route.rsplit("/", 1)[1]))
        return git.api(repo, token, route)

    def artifact_bytes(_repo: str, _token: str, route: str) -> bytes:
        identity = int(route.split("/")[2])
        artifact_calls.append(identity)
        if identity == history_artifact_id:
            return prior_result
        if replacement_readback and identity == old_carrier_id:
            return old_plan_bytes
        if replacement_readback and identity == recovery_id:
            return old_recovery_bytes
        if r3 and identity == recovery.artifact_id:
            return replacement_bytes
        assert identity == carrier_artifact_id
        return plan_bytes

    monkeypatch.setattr(bridge, "read_github_artifact_bytes", artifact_bytes)
    if case.endswith("unrelated-non-emission"):
        monkeypatch.setattr(
            bridge,
            "_github_job_log",
            lambda *_: "\n".join(
                (
                    "[command]/usr/bin/git log -1 --format=%H",
                    d,
                    "##[group]Run uv run python -m investment_strategy.issue_comment_bridge ",
                    f"DEFAULT_BRANCH_REVISION: {d}",
                    "native_quality_plan=none",
                )
            ),
        )
    if r3:
        assert t_prime is not None
        observed_default = d_prime
        if case.endswith("after-main-advance"):
            # The continuation and its exact artifacts remain at D′; only the
            # observed default ref and the subsequent Dispatch checkout move.
            unrelated_doc = "docs/recovery-observation.md"
            observed_default = git.commit(
                {unrelated_doc: "Unrelated main advance after the finished replacement\n"},
                "Advance main after settled replacement",
                (d_prime,),
            )
            git.git("update-ref", "refs/heads/main", observed_default, d_prime)
            git.main = observed_default
            assert git.git("diff", "--name-only", d_prime, observed_default) == unrelated_doc
            assert git.prs[0]["base"] == reported_base
            assert git.git("rev-parse", ref) == t_prime
        observations = {"app": 0, "comments": 0, "quality": 0}
        older = {
            **old_decision,
            "id": old_accept - 1,
            "body": accept_body.replace(
                f"Request-Comment: {worker_id}", f"Request-Comment: {worker_id - 2}"
            ),
            "created_at": "2026-12-06T09:02:00Z",
            "updated_at": "2026-12-06T09:02:00Z",
        }
        old_review_comment = worker_id - 10
        review_event = bridge.FormalLifecycleEvent(
            comment_id=old_review_comment,
            application_correlation=None,
            successor=(role, action),
            terminal=False,
            role="reviewer",
            action="review-openspec",
            change=git.issue_change,
            result_kind="pass",
            revision=h,
            default_branch_revision=d,
            issue_number=source_issue,
            valid=True,
        )
        frontier = bridge.CurrentFrontier(
            source_issue,
            git.issue_change,
            (role, action),
            review_event,
            QualificationDecision(
                ObservationProvenance.QUALIFIED, "fixture exact review", review_event
            ),
        )
        monkeypatch.setattr(bridge, "_derive_frontier", lambda **_: (frontier, True))
        monkeypatch.setattr(bridge, "_marker_governed_paths_preserved", lambda *_, **__: True)
        monkeypatch.setattr(
            bridge,
            "_development_acceptance_source",
            lambda *_, **kw: (
                receipt if kw["record"] == accepted and kw["bound_to_source_time"] else None
            ),
        )
        current_apply_job = {
            "id": recovered_job,
            "run_id": recovered_run,
            "run_attempt": 1,
            "head_sha": d_prime,
            "name": "apply",
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-12-06T09:16:04Z",
            "completed_at": "2026-12-06T09:16:57Z",
            "steps": [
                {
                    "name": "Upload exact external carrier plan",
                    "conclusion": "success",
                    "started_at": "2026-12-06T09:16:30Z",
                    "completed_at": "2026-12-06T09:16:38Z",
                },
                {"name": "Upload exact application recovery evidence", "conclusion": "success"},
            ],
        }
        repair_case = case.endswith("ordinary-repair")
        repair_request, repair_result_id = dispatch + 12, dispatch + 13
        repair_receipt = bridge.DevelopmentDispatchSource(
            dispatch + 8,
            grant_run + 8,
            1,
            grant_run + 108,
            997,
            "sha256:" + "c" * 64,
            observed_default,
        )
        repair_ingress: dict[str, object] | None = None
        repair_acceptance: dict[str, object] | None = None
        expose_repair = False
        repair_head = t_prime
        if repair_case:
            repair_head = git.commit(
                {overlap: git.git("show", f"{t_prime}:{overlap}") + "\n# ordinary repair\n"},
                "Repair exact replacement Quality failure",
                (t_prime,),
            )
            git.set_head(repair_head)
            repair_payload = {
                **marker,
                "base_sha": t_prime,
                "message": "Repair exact replacement Quality failure",
                "files": [
                    {
                        "path": overlap,
                        "expected_sha": git.entries(t_prime)[overlap]["sha"],
                        "blob_sha": git.entries(repair_head)[overlap]["sha"],
                    }
                ],
            }
            repair_worker = {
                **worker,
                "evidence_ref": f"https://github.com/{git.repository}/commit/{repair_head}",
                "requested_effects": [
                    {"kind": "github-mutation", "payload_json": json.dumps(repair_payload)}
                ],
            }
            body = b"WORKER_RESULT\n" + json_bytes(repair_worker)
            workflow_blob = cast(str, git.entries(observed_default)[QUALITY]["sha"])
            repair_intent = json_bytes(
                {
                    **repair_worker,
                    "_native_development_dispatch": asdict(repair_receipt),
                    "_native_development_predecessor": {
                        "request_comment_id": worker_id,
                        "accepted_decision_sha256": accept_digest,
                        "revision": t_prime,
                        "branch": git.branch,
                        "workflow_blob": workflow_blob,
                        "obligation_id": bridge._development_quality_gate_id(
                            git.repository,
                            accepted,
                            accept_digest,
                            t_prime,
                            git.branch,
                            workflow_blob,
                        ),
                        "authorization_revision": observed_default,
                        "attempts": [
                            asdict(
                                bridge.NativeQualityAttempt(
                                    990, 1, "PYTEST_STEP_FAILURE", 991, t_prime, t_prime
                                )
                            )
                        ],
                    },
                }
            )
            repair_ingress = runtime_comment(repair_request, body.decode(), "20", shard=544)
            accepted_body = (
                accept_body.replace(
                    f"Request-Comment: {worker_id}", f"Request-Comment: {repair_request}"
                )
                .replace(
                    f"Authorization-Revision: {d}", f"Authorization-Revision: {observed_default}"
                )
                .replace(hashlib.sha256(worker_body).hexdigest(), hashlib.sha256(body).hexdigest())
                .replace(
                    hashlib.sha256(original).hexdigest(), hashlib.sha256(repair_intent).hexdigest()
                )
                .replace(
                    base64.b64encode(original).decode(), base64.b64encode(repair_intent).decode()
                )
            )
            repair_acceptance = {
                **runtime_comment(repair_result_id, accepted_body, "21", shard=source_issue),
                "user": old_decision["user"],
                "performed_via_github_app": old_decision["performed_via_github_app"],
            }
            repair_record = bridge.parse_application_decision(accepted_body)
            assert repair_record is not None
            monkeypatch.setattr(
                bridge,
                "_development_acceptance_source",
                lambda *_, **kw: (
                    receipt
                    if kw["record"] == accepted and kw["bound_to_source_time"]
                    else repair_receipt
                    if kw["record"] == repair_record and kw["bound_to_source_time"]
                    else None
                ),
            )

        final_id = dispatch + (16 if repair_case else 8)
        final_minute = "23" if repair_case else "19"
        final_stamp = f"2026-12-06T09:{final_minute}:00Z"
        final_dispatch = runtime_comment(
            final_id, f"DISPATCH_REQUEST\nRequested-At: {final_stamp}", final_minute, shard=544
        )
        final_run_id = grant_run + (16 if repair_case else 8)
        final_run = {
            **prior_run,
            "id": final_run_id,
            "head_sha": observed_default,
            "status": "in_progress",
            "conclusion": None,
            "display_title": bridge.render_dispatch_run_name(final_id),
            "created_at": final_stamp,
            "updated_at": f"2026-12-06T09:{final_minute}:02Z",
        }
        result_quality = bridge.NativeQualityAttempt(990, 1, "PASS", 991, t_prime, t_prime)

        def verified_quality(
            repo: str, token: str, **kwargs: object
        ) -> bridge.NativeQualityObservation:
            assert kwargs["request_comment_id"] == final_id
            assert kwargs["bounded_current_marker"] is True
            observations["quality"] += 1
            if repair_case:
                assert kwargs["revision"] == repair_head
                assert kwargs["accepted_at"] == "2026-12-06T09:21:00Z"
                return original_quality(repo, token, log_read=exact_quality_log, **kwargs)  # type: ignore[arg-type]
            assert kwargs["revision"] == t_prime
            assert kwargs["accepted_at"] == "2026-12-06T09:16:30Z"
            return bridge.NativeQualityObservation("PASS", (result_quality,))

        def old_head_quality(
            repo: str, token: str, revision: str, **kwargs: object
        ) -> tuple[bridge.NativeQualityAttempt, ...] | None:
            if revision == h:
                assert kwargs.get("verdict_before") == datetime(2026, 12, 6, 9, 11, tzinfo=UTC)
                return (bridge.NativeQualityAttempt(980, 1, "PASS", 981, h, h),)
            return original_quality_history(repo, token, revision, **kwargs)  # type: ignore[arg-type]

        original_quality = bridge.plan_native_quality_verification
        original_quality_history = bridge.read_native_quality_history
        monkeypatch.setattr(bridge, "plan_native_quality_verification", verified_quality)
        monkeypatch.setattr(bridge, "read_native_quality_history", old_head_quality)
        notes = (*runtime_comments, final_dispatch)
        repair_run = {
            **old_run,
            "id": recovered_run + 1,
            "head_sha": observed_default,
            "display_title": bridge.render_application_run_name(repair_request),
            "created_at": "2026-12-06T09:20:01Z",
            "run_started_at": "2026-12-06T09:20:01Z",
            "updated_at": "2026-12-06T09:21:01Z",
        }

        def quality_inventory(run_id: int) -> tuple[dict[str, object], dict[str, object]]:
            revision = t_prime if run_id == 990 else repair_head
            failing = run_id == 990 and repair_case
            conclusion = "failure" if failing else "success"
            minute = "18" if run_id == 990 else "22"
            attempt = {
                **prior_run,
                "id": run_id,
                "path": QUALITY,
                "event": "push",
                "head_branch": git.branch,
                "head_sha": revision,
                "conclusion": conclusion,
                "created_at": f"2026-12-06T09:{minute}:00Z",
                "updated_at": f"2026-12-06T09:{minute}:03Z",
            }
            job = {
                "id": run_id + 1,
                "name": "quality",
                "status": "completed",
                "conclusion": conclusion,
                "run_id": run_id,
                "run_attempt": 1,
                "head_sha": revision,
                "started_at": f"2026-12-06T09:{minute}:01Z",
                "completed_at": f"2026-12-06T09:{minute}:02Z",
                "steps": [
                    {
                        "name": name,
                        "number": index,
                        "status": "completed",
                        "conclusion": "failure" if failing and name == "Run tests" else "success",
                    }
                    for index, name in enumerate(QUALITY_STEPS, 1)
                ],
            }
            return attempt, job

        def exact_quality_log(repo: str, _token: str, job_id: int) -> str:
            attempt, _ = quality_inventory(job_id - 1)
            return "\n".join(
                (
                    "##[group]Run actual_sha=$(git rev-parse HEAD)",
                    "##[endgroup]",
                    f"quality_repository={repo}",
                    f"quality_target_sha={attempt['head_sha']}",
                    f"quality_checkout_sha={attempt['head_sha']}",
                    f"quality_definition_sha={attempt['head_sha']}",
                    f"quality_run_id={attempt['id']}",
                    "quality_run_attempt=1",
                    "##[group]Run astral-sh/setup-uv@v6",
                )
            )

        if repair_case:
            monkeypatch.setattr(bridge, "_github_job_log", exact_quality_log)

        def public_read(repo: str, token: str, route: str) -> object:
            request = urlsplit(route)
            if request.path == f"issues/{source_issue}/comments":
                return [older, old_decision] + ([repair_acceptance] if expose_repair else [])
            if request.path == f"issues/{source_issue}/timeline":
                return []
            if request.path in ("issues/comments", "issues/544/comments"):
                if request.path == "issues/comments":
                    since = parse_qs(request.query).get("since")
                    if repair_case and since == ["2026-12-06T09:21:00Z"]:
                        return [final_dispatch]
                    assert since == ["2026-12-06T09:08:00Z"], "old global history blocked"
                    observations["comments"] += 1
                return list(notes) + ([repair_ingress] if expose_repair else [])
            if request.path == f"issues/comments/{final_id}":
                return final_dispatch
            if request.path == "issues/544" and repair_case:
                return {
                    "number": 544,
                    "title": checkin_title(date(2026, 12, 6)),
                    "state": "open",
                    "labels": [],
                }
            if request.path == "actions/workflows/scheduled-agent-bridge.yml/runs":
                assert parse_qs(request.query).get("created") in (
                    [f">={final_stamp}"],
                    [">=2026-12-06T09:21:00Z"],
                )
                return {"total_count": 1, "workflow_runs": [final_run]}
            if request.path == f"actions/runs/{final_run_id}/attempts/1":
                return final_run
            if request.path in (
                f"actions/runs/{final_run_id}/attempts/1/jobs",
                f"actions/runs/{repair_receipt.run_id}/attempts/1/jobs",
            ):
                plan_repair = repair_case and (
                    request.path == f"actions/runs/{repair_receipt.run_id}/attempts/1/jobs"
                )
                run = repair_receipt.run_id if plan_repair else final_run_id
                minute = "19" if plan_repair else final_minute
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": run + 100,
                            "run_id": run,
                            "run_attempt": 1,
                            "head_sha": observed_default,
                            "name": "bridge",
                            "status": "completed" if plan_repair else "in_progress",
                            "conclusion": "success" if plan_repair else None,
                            "started_at": f"2026-12-06T09:{minute}:01Z",
                            "completed_at": f"2026-12-06T09:{minute}:03Z" if plan_repair else None,
                            "steps": [
                                {
                                    "name": "Plan exact correlated machine dispatch decision",
                                    "started_at": f"2026-12-06T09:{minute}:02Z",
                                }
                            ],
                        }
                    ],
                }
            if (
                request.path == "actions/workflows/scheduled-agent-application.yml/runs"
                and repair_case
            ):
                created = parse_qs(request.query).get("created")
                if created == [">=2026-12-06T09:20:00Z"]:
                    assert expose_repair
                    return {"total_count": 1, "workflow_runs": [repair_run]}
                if expose_repair and created == [">=2026-12-06T09:08:00Z"]:
                    observations["app"] += 1
                    return {"total_count": 3, "workflow_runs": [old_run, app_run, repair_run]}
            if request.path == f"actions/runs/{repair_run['id']}/attempts/1/jobs":
                return {
                    "total_count": 1,
                    "jobs": [
                        {
                            "id": recovered_job + 1,
                            "run_id": repair_run["id"],
                            "run_attempt": 1,
                            "name": "apply",
                            "status": "completed",
                            "conclusion": "success",
                            "steps": [],
                        }
                    ],
                }
            if request.path == f"issues/comments/{repair_request}":
                return repair_ingress
            if request.path == f"issues/comments/{repair_result_id}":
                return repair_acceptance
            for run_no in (990, 992):
                if request.path == f"actions/runs/{run_no}/attempts/1/jobs":
                    return {"total_count": 1, "jobs": [quality_inventory(run_no)[1]]}
                if request.path == f"actions/runs/{run_no}/attempts/1":
                    return quality_inventory(run_no)[0]
            if request.path == "actions/workflows/quality.yml/runs":
                query = parse_qs(request.query)
                assert query.get("head_sha") == [repair_head], "old T′ is not current"
                rows = [quality_inventory(992)[0]] if query.get("event") == ["push"] else []
                return {"total_count": len(rows), "workflow_runs": rows}
            return inventory_read(repo, token, route)

        if repair_case:
            unknown = bridge.qualify_application_completion(
                git.repository,
                TOKEN,
                source=git.source,
                current_revision=observed_default,
                current_dispatch_request_comment_id=final_id,
                current_dispatch_issue_number=544,
                read=public_read,
            )
            assert unknown.state == "INVALID" and unknown.quality_obligation is None, unknown
            assert unknown.settled_quality_obligation is None
            assert unknown.qualified_carrier is None and unknown.recovery_artifact is None
            assert observations == {"app": 1, "comments": 1, "quality": 0}
            observations.update(app=0, comments=0)
            expose_repair = True
        settled = bridge.qualify_application_completion(
            git.repository,
            TOKEN,
            source=git.source,
            current_revision=observed_default,
            current_dispatch_request_comment_id=final_id,
            current_dispatch_issue_number=544,
            read=public_read,
        )
        assert tuple(git.mutations) == writes
        assert git.git("rev-parse", ref) == repair_head
        assert settled.qualified_carrier is None and settled.recovery_artifact is None
        if case.endswith("missing"):
            assert settled.state == "INVALID" and settled.quality_obligation is None, settled
            assert observations == {"app": 1, "comments": 1, "quality": 0}
        elif repair_case:
            assert settled.state == "COMPLETE", settled
            assert settled.settled_quality_obligation is not None
            assert settled.settled_quality_obligation.revision == repair_head
            assert settled.quality_observation is not None
            assert [
                row.checkout_revision for row in settled.quality_observation.attempts or ()
            ] == [repair_head]
            assert settled.quality_observation.outcome == "PASS"
            assert settled.normalized_marker_repair_origin is not None
            assert settled.normalized_marker_repair_origin[0] == accepted
            assert settled.normalized_marker_repair_origin[1].revision == t_prime
            assert settled.settled_development_records == (accepted, repair_record)
            evidence = bridge.development_predecessor_evidence(settled, observed_default)
            assert evidence is not None
            assert evidence["request_comment_id"] == repair_request
            assert evidence["revision"] == repair_head

            strict_path = ".github/workflows/openspec-validate.yml"
            strict_head = t_prime

            def strict_read(repo: str, token: str, route: str) -> object:
                request = urlsplit(route)
                if request.path == f"contents/{strict_path}":
                    row = git.api(repo, token, route)
                    return {**row, "path": strict_path} if isinstance(row, Mapping) else row
                strict_run, _ = quality_inventory(994)
                strict_run.update(path=strict_path, head_sha=strict_head)
                if request.path == "actions/workflows/openspec-validate.yml/runs":
                    query = parse_qs(request.query)
                    rows = (
                        [strict_run]
                        if query["head_sha"] == [strict_head] and query["event"] == ["push"]
                        else []
                    )
                    return {"total_count": len(rows), "workflow_runs": rows}
                if request.path == "actions/runs/994/attempts/1":
                    return strict_run
                if request.path == "actions/runs/994/attempts/1/jobs":
                    return {
                        "total_count": 1,
                        "jobs": [
                            {
                                "id": 995,
                                "run_id": 994,
                                "run_attempt": 1,
                                "head_sha": strict_head,
                                "name": "validate",
                                "status": "completed",
                                "conclusion": "success",
                                "steps": [
                                    {"name": name, "status": "completed", "conclusion": "success"}
                                    for name in STRICT_STEPS
                                ],
                            }
                        ],
                    }
                return public_read(repo, token, route)

            def strict_checkout(repo: str, _token: str, job_id: int) -> str:
                assert job_id == 995
                return "\n".join(
                    (
                        f"validation_target_repository={repo}",
                        f"validation_target_sha={strict_head}",
                        f"validator_checkout_head={strict_head}",
                        "Run openspec validate --all --strict --json --no-interactive",
                        '{"totals": {"passed": 1, "failed": 0}}',
                    )
                )

            # A real qualified review event is mounted at the fixture boundary.
            # The existing publication binder still rederives scope, task preimage,
            # exact current task blob and native Strict on R itself.
            formal_review = {
                **old_decision,
                "id": old_review_comment,
                "body": "\n".join(
                    (
                        "REVIEW_RESULT",
                        f"Workflow: #{source_issue}",
                        f"Change: {git.issue_change}",
                        "Role: reviewer",
                        "Action: review-openspec",
                        "Result: PASS",
                        f"Revision: {h}",
                        f"Default-Branch-Revision: {d}",
                        f"Application-Correlation: application:{old_review_comment - 1}:"
                        f"{source_issue}:{git.issue_change}:reviewer:review-openspec:pass:{d}",
                        "Repository-derived successor: Executor / implement-change",
                    )
                ),
                "created_at": "2026-12-06T09:01:00Z",
                "updated_at": "2026-12-06T09:01:00Z",
            }
            parsed_review = bridge.parse_formal_result(
                formal_review, current_revision=observed_default
            )
            assert parsed_review is not None and parsed_review.valid
            monkeypatch.setattr(bridge, "_github_json", strict_read)
            monkeypatch.setattr(bridge, "_github_job_log", strict_checkout)

            def ready_binding() -> dict[str, object] | None:
                assert settled.settled_quality_obligation is not None
                assert settled.normalized_marker_repair_origin is not None
                return bridge._ordinary_marker_publication_binding(
                    git.repository,
                    TOKEN,
                    source=git.source,
                    frontier=replace(frontier, event=parsed_review),
                    record=accepted,
                    obligation=settled.settled_quality_obligation,
                    result_kind="ready",
                    comments=(formal_review, old_decision),
                    lifecycle=(),
                    current_revision=observed_default,
                    scope_renewal=None,
                    read=strict_read,
                    marker_obligation=settled.normalized_marker_repair_origin[1],
                    fresh_marker_correction=True,
                )

            assert ready_binding() is None  # Old T′ Strict cannot verify R.
            strict_head = repair_head
            delivery = ready_binding()
            assert delivery is not None
            assert delivery["revision"] == repair_head
            assert delivery["marker_revision"] == t_prime
            assert delivery["strict"] == [[994, 1, 995]]

        else:
            assert settled.state == "COMPLETE", settled
            assert settled.settled_quality_obligation is not None
            assert settled.settled_quality_obligation.revision == repair_head
            assert settled.quality_observation == bridge.NativeQualityObservation(
                "PASS", (result_quality,)
            )
            assert observations == {"app": 1, "comments": 1, "quality": 1}
        return

    monkeypatch.setattr(bridge, "read_application_recovery_artifact", lambda *_a, **_kw: recovery)
    # Local Git/fixture readback is authoritative for positive completion; no
    # fabricated RERUN/Carrier report is used to make a production gate green.
    result = bridge._application_job(
        git.repository,
        TOKEN,
        worker_id,
        read=inventory_read,
        record=accepted,
        accepted_decision_sha256=accept_digest,
        current_revision=d_prime,
        current_dispatch_request_comment_id=dispatch,
        transport_comment_ids=() if continuation_trigger is None else (continuation_trigger,),
        recent_comments=runtime_comments,
        issue_comments=(old_decision,),
    )
    assert tuple(git.mutations) == writes
    assert git.git("rev-parse", ref) == (t_prime or h)
    assert git.prs[0]["base"] == reported_base
    if case.endswith("old-plan-digest"):
        assert result.state == "INVALID" and result.qualified_carrier is None
        assert result.quality_obligation is None
        return
    if replacement_readback:
        assert result.quality_obligation is not None, result
        assert result.quality_obligation.revision == t_prime
        assert result.quality_obligation.carrier_revision == t_prime
        assert result.quality_obligation.marker_effect_revision == t_prime
        assert result.quality_obligation.marker_normalized
        assert result.qualified_carrier is None
        return
    if case.endswith(("denied-native-planner", "unknown-title")):
        assert artifact_calls == [old_carrier_id]
        assert result.state == "INVALID" and result.qualified_carrier is None
        assert result.reason == (
            "application-completion-carrier-prior-dispatch-artifact-unavailable"
            if case.endswith("denied-native-planner")
            else "application-completion-carrier-prior-dispatch-incomplete"
        )
        return
    assert artifact_calls == [old_carrier_id, history_artifact_id]
    if case.endswith("prior-continuation"):
        assert result.state == "INVALID" and result.qualified_carrier is None
        assert result.reason == "application-completion-marker-continuation-already-issued"
    elif same_default:
        assert result.state == "RESUMABLE" and result.qualified_carrier == qualified
        assert result.reason == "application-completion-carrier-required"
    elif case.endswith(("prior-grant", "unknown")):
        assert result.state == "INVALID" and result.qualified_carrier is None
        assert result.reason in (
            "application-completion-carrier-outcome-missing",
            "application-completion-carrier-prior-dispatch-artifact-unavailable",
        )
    else:
        assert result.state == "RESUMABLE", result
        assert result.reason == "application-completion-continuation-required", result
        assert result.qualified_carrier is None and result.recovery_artifact == original_recovery
        assert result.quality_obligation is None
