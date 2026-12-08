"""Marker-only save: a same-plan observation must not require a new Carrier plan.

Only the hosted transport is modeled; the existing marker composition creates
and reads the full Git tree and exact PR/ref postcondition in a local Git repo.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import (
    scheduled_agent_application_materialization as materialization,
)
from investment_strategy.scheduled_agent_carrier import (
    CarrierPlan,
    carrier_plan_document,
)
from tests import test_marker_delivery_continuity as fixture
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository

ORIGINAL, ACCEPT, OBSERVER, COMPETITOR = 710, 711, 712, 713
PRE_RUN, OBS_RUN, COMPETING_RUN = 810, 811, 812
PLAN_ID, BEFORE_ID, TERMINAL_ID = 910, 911, 912
CARRIER_UPLOAD = "Upload exact external carrier plan"
EARLY_RECOVERY = "Upload exact application recovery evidence"
FINAL_RECOVERY = "Upload final exact application recovery evidence"


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _stamp(seconds: int) -> str:
    return f"2026-12-06T09:10:{seconds:02d}Z"


@pytest.mark.parametrize(
    "case",
    [
        "settled-same-plan",
        "bad-terminal-digest",
        "competing-leaf",
        "retained-successor",
        "moved-head-and-default",
        "moved-head-without-witness",
    ],
)
def test_exact_marker_readback_after_same_plan_observer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    monkeypatch.setattr(
        fixture, "_assert_accepted_marker_base_recovery", partial(_assert_observer_boundary, case)
    )
    fixture.test_exact_native_quality_follows_the_one_physical_marker_effect(
        tmp_path, monkeypatch, "recovery-same-default"
    )


def _assert_observer_boundary(
    case: str,
    git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    _fixture_case: str,
    marker: dict[str, object],
    plan: CarrierPlan,
    h: str,
    d: str,
    t: str,
    overlap: str,
    **_: str,
) -> None:
    source = git.source
    repo = git.repository
    worker = _canonical(
        {
            "issue_number": source.issue_number,
            "change": git.issue_change,
            "role": source.role,
            "action": source.action,
            "result_kind": "more-implementation-required",
            "evidence_ref": f"https://github.com/{repo}/commit/{h}",
            "result_content": "Save the accepted task markers.",
            "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(marker)}],
        }
    )
    worker_body = "WORKER_RESULT\n" + worker.decode()
    accept_body = "\n".join(
        (
            "APPLICATION_DECISION",
            f"Request-Comment: {ORIGINAL}",
            f"Request-Body-SHA256: {_sha(worker_body.encode())}",
            f"Authorization-Revision: {d}",
            f"Issue: {source.issue_number}",
            f"Role: {source.role}",
            f"Action: {source.action}",
            f"Change: {git.issue_change}",
            "Result-Kind: more-implementation-required",
            "Disposition: ACCEPTED",
            f"Worker-Result-SHA256: {_sha(worker)}",
            f"Application-Intent-B64: {base64.b64encode(worker).decode()}",
            "Reason: application accepted",
        )
    )
    record = bridge.parse_application_decision(accept_body)
    assert record is not None
    accept_digest = _sha(accept_body.encode())

    def comment(identity: int, body: str, at: int) -> dict[str, object]:
        actions = identity == ACCEPT
        return {
            "id": identity,
            "body": body,
            "created_at": _stamp(at),
            "updated_at": _stamp(at),
            "issue_url": f"https://api.github.com/repos/{repo}/issues/"
            f"{source.issue_number if actions else 544}",
            "user": {"login": "github-actions[bot]" if actions else repo.split("/")[0]},
            "performed_via_github_app": {
                "slug": "github-actions" if actions else "chatgpt-codex-connector",
            },
        }

    def run(identity: int, trigger: int, at: int) -> dict[str, object]:
        return {
            "id": identity,
            "run_attempt": 1,
            "head_sha": d,
            "head_branch": "main",
            "path": ".github/workflows/scheduled-agent-application.yml",
            "event": "issue_comment",
            "status": "completed",
            "conclusion": "success",
            "display_title": bridge.render_application_run_name(trigger),
            "repository": {"full_name": repo},
            "head_repository": {"full_name": repo},
            "created_at": _stamp(at),
            "run_started_at": _stamp(at),
            "updated_at": _stamp(at + 10),
        }

    original_run, observer_run = run(PRE_RUN, ORIGINAL, 1), run(OBS_RUN, OBSERVER, 22)
    before = {
        "reason": "carrier_required",
        "mutation_status": "not-complete",
        "unfinished_boundary": "carrier-required",
        "completed_effect_indexes": [],
        "completed_effect_sha256": [],
        "carrier_plan_id": plan.plan_id,
    }
    terminal = {
        "reason": "applied",
        "mutation_status": "unknown",
        "unfinished_boundary": "application-result",
        "completed_effect_indexes": [],
        "completed_effect_sha256": [],
    }
    before_hash = _sha(_canonical(before))
    episode = "9" * 64
    original_recovery = _canonical(
        {
            "schema": "scheduled-agent-application-recovery/v1",
            "repository": repo,
            "issue_number": source.issue_number,
            "role": source.role,
            "action": source.action,
            "request_comment_id": ORIGINAL,
            "accepted_decision_sha256": accept_digest,
            "trigger_comment_id": ORIGINAL,
            "run_id": PRE_RUN,
            "run_attempt": 1,
            "current_revision": d,
            "authorization_revision": d,
            "recovery_attempt": 1,
            "recovery_episode_sha256": episode,
            "prior_failure_evidence_sha256": [],
            "predecessor": None,
            "failure_evidence": before,
            "failure_evidence_sha256": before_hash,
            "continuation_eligible": True,
        }
    )
    before_digest = "sha256:" + _sha(original_recovery)
    predecessor = {
        "run_id": PRE_RUN,
        "run_attempt": 1,
        "job_id": PRE_RUN * 10,
        "artifact_id": BEFORE_ID,
        "artifact_digest": before_digest,
        "failure_evidence_sha256": before_hash,
        "recovery_attempt": 1,
    }
    continuation = bridge.render_application_continuation_request(
        repository=repo,
        issue_number=source.issue_number,
        original_request_comment_id=ORIGINAL,
        accepted_decision_sha256=accept_digest,
        predecessor_run_id=PRE_RUN,
        predecessor_run_attempt=1,
        predecessor_job_id=PRE_RUN * 10,
        predecessor_artifact_id=BEFORE_ID,
        predecessor_artifact_digest=before_digest,
        failure_evidence_sha256=before_hash,
        recovery_episode_sha256=episode,
    )
    observer_recovery = _canonical(
        {
            **json.loads(original_recovery),
            "trigger_comment_id": OBSERVER,
            "run_id": OBS_RUN,
            "recovery_attempt": 2,
            "prior_failure_evidence_sha256": [before_hash],
            "predecessor": predecessor,
            "failure_evidence": terminal,
            "failure_evidence_sha256": _sha(_canonical(terminal)),
            "continuation_eligible": False,
        }
    )
    downloads = {
        PLAN_ID: _canonical(carrier_plan_document(plan)),
        BEFORE_ID: original_recovery,
        TERMINAL_ID: observer_recovery,
    }

    def artifact(identity: int, run_id: int, name: str, at: int) -> dict[str, object]:
        sha = (
            "0" * 64
            if identity == TERMINAL_ID and case == "bad-terminal-digest"
            else _sha(downloads[identity])
        )
        return {
            "id": identity,
            "name": name,
            "expired": False,
            "digest": "sha256:" + sha,
            "created_at": _stamp(at),
            "workflow_run": {"id": run_id, "head_sha": d},
        }

    def job(run_id: int, at: int, *, produced_plan: bool) -> dict[str, object]:
        carrier = "success" if produced_plan else "skipped"
        # Match the native original/observer statuses, including the fact that
        # both write the early evidence artifact; final validation is skipped.
        step_outcomes = (
            (5, "Record exact checked-out default-branch revision", "success", 0),
            (7, "Freshly authorize and apply repository-owned effects", "success", 1),
            (9, EARLY_RECOVERY, "success", 3),
            (10, "Upload pre-ACCEPT or interrupted application exception evidence", "skipped", 4),
            (11, "Persist exact external carrier plan", carrier, 4),
            (12, CARRIER_UPLOAD, carrier, 5),
            (13, "End invocation at CarrierRequired boundary", carrier, 6),
            (14, "Select the exact application-owned validation target", "skipped", 7),
            (21, "Persist the derived successor after exact validation", "skipped", 7),
            (22, FINAL_RECOVERY, "skipped", 8),
            (23, "Upload post-validation application exception evidence", "skipped", 8),
        )
        return {
            "id": run_id * 10,
            "run_id": run_id,
            "run_attempt": 1,
            "head_sha": d,
            "name": "apply",
            "status": "completed",
            "conclusion": "success",
            "started_at": _stamp(at),
            "completed_at": _stamp(at + 9),
            "steps": [
                {
                    "number": i,
                    "name": name,
                    "status": "completed",
                    "conclusion": outcome,
                    "started_at": _stamp(at + offset),
                    "completed_at": _stamp(at + offset + 1),
                }
                for i, name, outcome, offset in step_outcomes
            ],
        }

    ingress, accepted = (
        comment(ORIGINAL, worker_body, 0),
        comment(ACCEPT, accept_body, 3),
    )
    observer = comment(OBSERVER, continuation, 20)
    rows = [original_run, observer_run]
    recent = [ingress, observer]
    if case == "competing-leaf":
        rows.append(run(COMPETING_RUN, COMPETITOR, 24))
        recent.append(comment(COMPETITOR, continuation, 21))

    def inventory(items: list[dict[str, object]], key: str) -> dict[str, object]:
        return {"total_count": len(items), key: items}

    original_artifacts = [
        artifact(PLAN_ID, PRE_RUN, "carrier-plan.json", 7),
        artifact(BEFORE_ID, PRE_RUN, "application-recovery-evidence", 5),
    ]
    observer_artifacts = [artifact(TERMINAL_ID, OBS_RUN, "application-recovery-evidence", 26)]
    fixture_reads: dict[str, object] = {
        "": {"full_name": repo, "default_branch": "main"},
        "actions/workflows/scheduled-agent-application.yml/runs": inventory(rows, "workflow_runs"),
        **{f"issues/comments/{row['id']}": row for row in (*recent, accepted)},
    }
    for run_id, row, exact_job, artifacts in (
        (PRE_RUN, original_run, job(PRE_RUN, 2, produced_plan=True), original_artifacts),
        (OBS_RUN, observer_run, job(OBS_RUN, 23, produced_plan=False), observer_artifacts),
    ):
        path = f"actions/runs/{run_id}"
        fixture_reads.update(
            {
                path: row,
                f"{path}/attempts/1": row,
                f"{path}/attempts/1/jobs": inventory([exact_job], "jobs"),
                f"{path}/artifacts": inventory(artifacts, "artifacts"),
                f"actions/jobs/{run_id * 10}": exact_job,
            }
        )
    git_read = materialization._github_json

    def read(repository: str, token: str, route: str) -> object:
        parsed = urlsplit(route)
        path = parsed.path
        if path == "actions/workflows/scheduled-agent-application.yml/runs":
            (created,) = parse_qs(parsed.query).get("created", [""])
            if ".." in created:
                lower, upper = created.split("..", 1)
                assert (lower, upper) == (_stamp(0), _stamp(3))
                return inventory(
                    [row for row in rows if lower <= cast(str, row["created_at"]) <= upper],
                    "workflow_runs",
                )
        if path in fixture_reads:
            return fixture_reads[path]
        return git_read(repository, token, route)

    def artifact_bytes(_repo: str, _token: str, route: str) -> bytes:
        return downloads[int(route.split("/")[2])]

    monkeypatch.setattr(bridge, "_github_json", read)
    monkeypatch.setattr(bridge, "read_github_artifact_bytes", artifact_bytes)
    # One isolated non-forced effect, before entering the readback-only observer.
    ref = f"refs/heads/{git.branch}"
    git.git("update-ref", ref, t, h)
    git.head = t
    cast(dict[str, object], git.prs[0]["head"])["sha"] = t
    git.allow_writes = False
    writes = tuple(git.mutations)

    issue_comments = (accepted,)
    basis = bridge._observed_accepted_ingress(
        repo, fixture.TOKEN, record, issue_comments, read=read
    )
    assert basis is not None
    terminal_artifact = bridge.read_application_recovery_artifact(
        repo,
        fixture.TOKEN,
        run_id=OBS_RUN,
        run_attempt=1,
        job_id=OBS_RUN * 10,
        request_comment_id=ORIGINAL,
        accepted_decision_sha256=accept_digest,
        read=read,
        artifact_reader=artifact_bytes,
    )
    if case == "bad-terminal-digest":
        assert terminal_artifact is None
    else:
        assert terminal_artifact is not None
        assert terminal_artifact.document["predecessor"] == predecessor
        assert not terminal_artifact.continuation_eligible

    def observe(
        read_recent: Callable[[str], tuple[dict[str, object], ...]],
    ) -> tuple[bridge.ApplicationCompletion, tuple[int, ...]] | None:
        return bridge._observe_bound_marker_application(
            repo,
            fixture.TOKEN,
            source=source,
            record=record,
            issue_comments=issue_comments,
            current_revision=d,
            default_branch="main",
            basis=basis,
            read=read,
            read_recent=read_recent,
        )

    # Positive control: this exact ACCEPT, original carrier bytes, H/N/T tree,
    # live ref and PR head already suffice in the original producer path.
    original = observe(lambda _: (ingress,))
    assert original is not None
    assert original[1] == ()
    baseline = original[0].quality_obligation
    assert baseline is not None, original[0]
    assert baseline.marker_effect_revision == t

    if case.startswith("moved-head-"):
        old_text = git.git("show", f"{d}:{overlap}")
        change = old_text.replace("return None", "return 17") + "\n"
        newer_default = git.commit({overlap: change}, "Advance default again", (d,))
        git.git("update-ref", "refs/heads/main", newer_default, d)
        git.main = newer_default
        old_bytes = git.git("show", f"{t}:{git.path}") + "\n"
        corrected = git.commit(
            {overlap: change, git.path: old_bytes},
            "Apply the currently reviewed correction",
            ((d if case.endswith("without-witness") else t),),
        )
        git.git("update-ref", ref, corrected, t)
        git.head = corrected
        cast(dict[str, object], git.prs[0]["head"])["sha"] = corrected
        assert git.entries(corrected)[git.path] == git.entries(t)[git.path]
        if case == "moved-head-and-default":
            assert git.git("merge-base", t, newer_default) == d
            with pytest.raises((OSError, RuntimeError, ValueError)):
                bridge.native_openspec_integration(
                    repo, fixture.TOKEN, head=t, default=newer_default
                )
            _projection_base, projection = bridge.native_openspec_integration(
                repo, fixture.TOKEN, head=corrected, default=newer_default
            )
            assert projection.tree == git.git("rev-parse", f"{corrected}^{{tree}}")

        def no_w_with_today_default(repo_: str, token: str, route: str) -> object:
            assert f"compare/{t}...{newer_default}" not in route
            return read(repo_, token, route)

        # Exercise original run/attempt/job/plan attribution via the existing
        # readback entry point. This observer owns no verdict about current H.
        retained = bridge._observe_bound_marker_application(
            repo,
            fixture.TOKEN,
            source=source,
            record=record,
            issue_comments=issue_comments,
            current_revision=newer_default,
            default_branch="main",
            basis=basis,
            read=no_w_with_today_default,
            read_recent=lambda _: (ingress,),
            prefer_observed_original=True,
        )
        assert git.git("rev-parse", ref) == corrected and tuple(git.mutations) == writes
        assert retained is not None
        result = retained[0]
        assert result.qualified_carrier is None and result.quality_observation is None
        assert result.accepted_proof is None and result.recovery_artifact is None
        if case.endswith("without-witness"):
            assert result.quality_obligation is None
        else:
            assert retained[1] == ()
            observed = result.quality_obligation
            assert observed is not None
            assert (
                observed.marker_effect_revision,
                observed.revision,
                observed.carrier_revision,
            ) == (t, t, corrected)
        return

    if case == "retained-successor":
        successor = ("reviewer", "review-implementation")
        git.routing = successor[1]
        monkeypatch.setattr(
            materialization,
            "_current_authorized_request",
            lambda *_: bridge.WorkerRequest(source.issue_number, *successor),
        )

        def no_old_transport_inventory(_boundary: str) -> tuple[dict[str, object], ...]:
            pytest.fail("retained exact producer must not need continuation history")

        retained = bridge._observe_bound_marker_application(
            repo,
            fixture.TOKEN,
            source=source,
            record=record,
            issue_comments=issue_comments,
            current_revision=d,
            default_branch="main",
            basis=basis,
            read=read,
            read_recent=no_old_transport_inventory,
            prefer_observed_original=True,
            observed_successor=successor,
        )
        assert retained is not None and retained[1] == ()
        assert retained[0].quality_obligation == baseline
        assert retained[0].qualified_carrier is None
        assert retained[0].accepted_proof is None and retained[0].recovery_artifact is None
        assert git.git("rev-parse", ref) == t and tuple(git.mutations) == writes
        return

    observation = observe(lambda _: tuple(recent))
    assert tuple(git.mutations) == writes
    assert git.git("rev-parse", ref) == t
    if case == "competing-leaf":
        assert observation is None
        return
    assert observation is not None
    result, transport_ids = observation
    assert transport_ids == (OBSERVER,)
    assert result.qualified_carrier is None and result.recovery_artifact is None
    if case == "bad-terminal-digest":
        assert result.quality_obligation is None
        return
    assert result.reason == "verification-obligation-pending", result
    assert result.state == "RESUMABLE"
    obligation = result.quality_obligation
    assert obligation is not None
    assert obligation.marker_normalized
    assert (
        obligation.revision,
        obligation.marker_effect_revision,
        obligation.carrier_revision,
    ) == (
        t,
        t,
        t,
    )
