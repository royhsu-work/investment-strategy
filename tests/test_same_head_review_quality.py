"""Existing reducer contract for a native same-head validation/review renewal."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_formal_qualification import QualificationDecision
from investment_strategy.workflow_dispatch import ObservationProvenance

REPOSITORY = "royhsu-work/investment-strategy"
DEFAULT = "cc37cd7db2896c94ac98e0fb9f73ce63f7e9cda0"
HEAD = "7c0118ec67b876e9e173376f3a9aae507510ce29"
ISSUE = 529
CHANGE = "verify-complete-test-only-forward-correction"
BRANCH = f"agent/{CHANGE}"
SOURCE = bridge.WorkerRequest(ISSUE, "executor", "implement-change")
ORIGINAL = 7441902574
OLD_REVIEW = 7440508518
NEW_REVIEW = 7443373587
NEW_OWNER = 7443346801
BLOCKER = 7443084245
DISPATCH = 7443500001
MARKER = 7443500002
INFLIGHT = 7443500003


@pytest.mark.parametrize(
    ("mode", "reusable"),
    [
        ("old-frontier", True),
        ("same-head-renewal", True),
        ("changed-approved-plan", False),
        ("head-moved", False),
        ("quality-unknown", False),
        ("competing-current-ingress", False),
        ("unknown-current-ingress", False),
        ("unknown-earlier-ingress", False),
        ("missing-original-witness", False),
        ("no-marker-effect", False),
    ],
)
def test_same_head_review_does_not_discard_exact_quality_or_transfer_ownership(
    monkeypatch: pytest.MonkeyPatch, mode: str, reusable: bool
) -> None:
    """Use native ledger bytes; substitute external proof reads at their I/O boundary."""
    fixture = Path(__file__).with_name("fixtures") / "same_head_review_quality.json"
    raw = {int(key): value for key, value in json.loads(fixture.read_text()).items()}
    old = mode == "old-frontier"
    review = raw[OLD_REVIEW if old else NEW_REVIEW]
    comment = bridge.parse_formal_result(review, current_revision=DEFAULT)
    assert comment is not None and comment.valid
    frontier = bridge.CurrentFrontier(
        ISSUE,
        CHANGE,
        ("executor", "implement-change"),
        comment,
        QualificationDecision(ObservationProvenance.QUALIFIED, "fixture current route", comment),
    )
    accepted = bridge.parse_application_decision(raw[7441946319]["body"])
    assert accepted is not None
    worker = json.loads(raw[ORIGINAL]["body"].partition("\n")[2])
    target = "0" * 40 if mode == "head-moved" else HEAD
    worker["requested_effects"] = (
        [
            {
                "kind": "github-mutation",
                "payload_json": json.dumps(
                    {
                        "operation": "application-materialize",
                        "issue_number": ISSUE,
                        "pr_number": 530,
                        "branch": BRANCH,
                        "change": CHANGE,
                        "expected_change": CHANGE,
                        "base_sha": target,
                        "message": "Save qualified task markers",
                        "files": [
                            {
                                "path": f"openspec/changes/{CHANGE}/tasks.md",
                                "expected_sha": "8d38f10ae5ded52b600eebe6ee37d3ae579e8f18",
                                "blob_sha": "2" * 40,
                            }
                        ],
                    }
                ),
            }
        ]
        if mode != "no-marker-effect"
        else []
    )
    request_template = raw[ORIGINAL]
    own_at = "2026-12-05T18:45:55Z"
    own = {
        **request_template,
        "id": MARKER,
        "body": "WORKER_RESULT\n" + json.dumps(worker),
        "created_at": own_at,
        "updated_at": own_at,
    }
    dispatch = {
        **own,
        "id": DISPATCH,
        "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-05T18:44:00Z",
        "created_at": "2026-12-05T18:44:00Z",
        "updated_at": "2026-12-05T18:44:00Z",
    }
    shard = (dispatch, own)
    ledger = tuple(
        row
        for key, row in raw.items()
        if row["issue_url"].endswith("/529") and (not old or key <= 7441946319)
    )
    transport = (raw[ORIGINAL], *ledger, *shard)
    if not old:
        transport += tuple(raw[i] for i in (BLOCKER, 7443209972, NEW_OWNER))
    if mode in {"competing-current-ingress", "unknown-current-ingress", "unknown-earlier-ingress"}:
        transport += (
            {**own, "id": INFLIGHT if mode != "unknown-earlier-ingress" else ORIGINAL + 1},
        )

    obligation = bridge.NativeQualityObligation(
        HEAD,
        BRANCH,
        "f" * 40,
        "a" * 64,
        raw[7441946319]["created_at"],
        "main",
        HEAD,
        "ba2e59c2137aae0120704f218cc7e551bf20124b",
    )
    native = bridge.NativeQualityObservation(
        "PASS",
        (bridge.NativeQualityAttempt(47547473291, 1, "PASS", 145759253046, HEAD, HEAD, None),),
    )
    visits: list[int] = []
    verdict_visits: list[int] = []

    def paged(_repo: str, _token: str, url: str, **_: object) -> tuple[dict[str, Any], ...]:
        if url.startswith("issues/529/comments"):
            return ledger
        if url.startswith("issues/comments?"):
            return transport
        if url == "issues/529/timeline":
            return ()
        raise AssertionError(url)

    def read(_repo: str, _token: str, url: str) -> dict[str, Any]:
        if url == f"issues/{ISSUE}":
            return {"number": ISSUE, "state": "open"}
        if url == f"issues/comments/{MARKER}":
            return own
        if url.startswith("issues/comments/"):
            return raw[int(url.rsplit("/", 1)[-1])]
        raise AssertionError(url)

    def observe(**kw: Any) -> bridge.ApplicationCompletion:
        record = kw["record"]
        visits.append(record.request_comment_id)
        if record == accepted:
            if mode == "missing-original-witness":
                return bridge.ApplicationCompletion("INVALID", "unknown physical witness", ORIGINAL)
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "verification-obligation-pending",
                ORIGINAL,
                quality_obligation=obligation,
            )
        return bridge.ApplicationCompletion(
            "COMPLETE", "qualified formal consequence", record.request_comment_id
        )

    def settle(*_: object, **kw: Any) -> bridge.ApplicationCompletion:
        assert kw["record"] == accepted
        verdict_visits.append(kw["record"].request_comment_id)
        original = kw["completion"]
        if mode == "quality-unknown" or original.quality_obligation is None:
            return original
        assert original.quality_obligation == obligation
        return bridge.ApplicationCompletion(
            "COMPLETE",
            "exact settlement",
            ORIGINAL,
            accepted_record=accepted,
            accepted_decision_sha256=kw["accepted_decision_sha256"],
            quality_observation=native,
            settled_quality_obligation=obligation,
            settled_development_records=(accepted,),
        )

    def effects(**kw: Any) -> bridge.EffectBatch:
        return bridge.parse_effect_batch(
            kw["record"].raw_worker_result, kw["source"], authorized_change=CHANGE
        )

    def source(*_args: object, **kw: Any) -> bridge.DevelopmentDispatchSource:
        request = kw["request_comment_id"]
        assert request in (ORIGINAL, BLOCKER)
        return bridge.DevelopmentDispatchSource(
            request - 3, request, 1, request + 1, request + 2, "sha256:" + "1" * 64, DEFAULT
        )

    def planning(*_args: object, **kw: Any) -> datetime:
        hour, minute = (17, 8) if kw["receipt"].run_id == ORIGINAL else (18, 20)
        return datetime(2026, 12, 5, hour, minute, tzinfo=UTC)

    def classify(**kw: Any) -> str:
        return "LIVE_PREACCEPT" if mode == "competing-current-ingress" else "UNKNOWN"

    monkeypatch.setattr(bridge, "_paged_list", paged)
    monkeypatch.setattr(bridge, "_runtime_shard_comments", lambda *a, **kw: shard)
    monkeypatch.setattr(bridge, "_derive_frontier", lambda **kw: (frontier, True))
    monkeypatch.setattr(bridge, "_accepted_application_state", observe)
    monkeypatch.setattr(bridge, "_current_development_completion", settle)
    monkeypatch.setattr(bridge, "_continuation_transport_comment_ids", lambda **kw: ())
    monkeypatch.setattr(bridge, "_qualified_physical_original_accepted_effects", effects)
    monkeypatch.setattr(bridge, "_complete_workflow_runs", lambda *a, **kw: ())
    monkeypatch.setattr(
        bridge,
        "_development_acceptance_source",
        lambda *a, **kw: source(request_comment_id=kw["record"].request_comment_id),
    )
    monkeypatch.setattr(bridge, "qualify_development_dispatch_source", source)
    monkeypatch.setattr(bridge, "_development_planning_boundary", planning)
    monkeypatch.setattr(bridge, "_quality_workflow_blob", lambda *a, **kw: obligation.workflow_blob)
    monkeypatch.setattr(bridge, "plan_native_quality_verification", lambda *a, **kw: native)
    monkeypatch.setattr(bridge, "_quality_verdicts_precede", lambda *a, **kw: True)
    monkeypatch.setattr(bridge, "_classify_ingress_candidate", classify)
    monkeypatch.setattr(bridge, "_unbound_applications_are_terminal", lambda *a, **kw: True)
    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_validation_resource._github_json",
        lambda *a, **kw: {
            "base_commit": {"sha": obligation.carrier_base},
            "status": "ahead",
            "ahead_by": 1,
            "behind_by": 0,
            "files": [
                {
                    "filename": (
                        f"openspec/changes/{CHANGE}/tasks.md"
                        if mode == "changed-approved-plan"
                        else "openspec/specs/scheduled-agent-workflow/spec.md"
                    ),
                    "status": "modified",
                }
            ],
        },
    )
    result = bridge.qualify_application_completion(
        REPOSITORY,
        "fixture",
        source=SOURCE,
        current_revision=DEFAULT,
        read=read,
        current_dispatch_request_comment_id=DISPATCH,
        current_dispatch_issue_number=543,
        phase_a_request_comment_id=MARKER,
        now=datetime(2026, 12, 5, 18, 46, tzinfo=UTC),
    )
    assert result.qualified_carrier is None
    assert result.accepted_proof is None
    assert result.recovery_artifact is None
    if not old:
        assert visits[0] == NEW_OWNER  # current formal owner stays the Reviewer
    if reusable:
        assert result.state == "COMPLETE", (result.reason, visits)
        assert result.settled_quality_obligation == obligation
        assert result.quality_observation == native
        assert verdict_visits == [ORIGINAL]
        predecessor = bridge.development_predecessor_evidence(result, DEFAULT)
        assert predecessor is not None
        assert predecessor["request_comment_id"] == ORIGINAL
        assert (
            predecessor["accepted_decision_sha256"]
            == hashlib.sha256(raw[7441946319]["body"].encode()).hexdigest()
        )
    else:
        assert result.settled_quality_obligation is None
        assert bridge.development_predecessor_evidence(result, DEFAULT) is None
        if mode in {"competing-current-ingress", "unknown-current-ingress"}:
            assert result.state in {"INVALID", "RESUMABLE", "AMBIGUOUS"}
            assert ORIGINAL not in visits
