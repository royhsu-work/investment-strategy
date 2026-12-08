"""Existing reducer contract for a native same-head validation/review renewal."""

import base64
import gzip
import hashlib
import json
import sys
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy.scheduled_agent_carrier import make_carrier_plan
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.scheduled_agent_formal_qualification import QualificationDecision
from investment_strategy.workflow_dispatch import ObservationProvenance

REPOSITORY = "royhsu-work/investment-strategy"
DEFAULT = "cc37cd7db2896c94ac98e0fb9f73ce63f7e9cda0"
DEPLOYED_MARKER_RULE = "4f8726a5a16cbcf242e46875d5bf65c32ff8053f"
SPEC_PATH = "openspec/specs/scheduled-agent-workflow/spec.md"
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
PUBLISH_ACCEPTED = 7443500004
PUBLISH_FORMAL = 7443500005
PRIOR_SLICE = OLD_REVIEW + 10
PREVIOUS_SLICE = NEW_REVIEW + 10
PRE_MARKER_REVISION = "e" * 40
PRE_MARKER_REQUEST = 7441000001
PRE_MARKER_ACCEPTED = 7441000002
POST_MARKER_T = "d" * 40
REPAIR_R = "b" * 40
REPAIR_ACCEPTED = 7443500014
REPAIR_DISPATCH = 7443500020
MARKER_ACCEPTED = MARKER + 1
POST_MARKER_DISPATCH = MARKER + 10
POST_MARKER_INGRESS = MARKER + 11
MARKER_BLOB = "2" * 40
ORIGINAL_DECISION = 7441946319
TASK_PATH = f"openspec/changes/{CHANGE}/tasks.md"


@pytest.mark.parametrize(
    ("mode", "reusable"),
    [
        ("old-frontier", True),
        ("same-head-renewal", True),
        ("additive-rule-dispatch", True),
        ("additive-rule-after-t-pending", True),
        ("additive-rule-after-t-carrier-ready", True),
        ("additive-rule-after-t-carrier-complete", True),
        ("additive-rule-after-t-carrier-wrong-source", False),
        ("additive-rule-after-t-carrier-wrong-ref", False),
        ("additive-rule-after-t-carrier-missing-recovery", False),
        ("additive-rule-after-t-carrier-missing-plan", False),
        ("additive-rule-after-t-carrier-wrong-digest", False),
        ("additive-rule-after-t-carrier-unknown", False),
        ("additive-rule-after-t-green", True),
        ("additive-rule-after-t-fail-dispatch", True),
        ("additive-rule-after-t-fail-repair", True),
        ("additive-rule-after-t-fail-neutral-repair", True),
        ("additive-rule-after-t-fail-repaired-r", True),
        ("additive-rule-after-t-fail-wrong-head", False),
        ("additive-rule-after-t-fail-replay-marker", False),
        ("additive-rule-after-t-disjoint", False),
        ("additive-rule-after-t-missing-effect", False),
        ("additive-rule-after-t-unproved-h", False),
        ("additive-rule-after-t-replay-marker", False),
        ("additive-rule-after-t-premature-ready", False),
        ("additive-rule-marker", True),
        ("additive-rule-ready", False),
        ("additive-rule-code-save", False),
        ("additive-rule-canonical-drift", False),
        ("additive-rule-workflow-drift", False),
        ("native-lead-regular-recovery-uploads", True),
        ("native-reviewer-regular-recovery-upload", True),
        ("native-lead-exception-upload", False),
        ("changed-approved-plan", False),
        ("head-moved", False),
        ("quality-unknown", False),
        ("competing-current-ingress", False),
        ("unknown-current-ingress", False),
        ("unknown-earlier-ingress", False),
        ("missing-original-witness", False),
        ("no-marker-effect", False),
        ("lead-without-native-checkout", False),
        ("lead-native-ref-write", False),
        ("review-native-unknown", False),
        ("fresh-ready-at-t", True),
        ("fresh-ready-at-t-after-earlier-round", True),
        ("fresh-ready-at-t-after-earlier-round-unknown", False),
        ("fresh-ready-at-t-after-earlier-round-unrelated", False),
        ("accepted-ready-at-t", True),
        ("accepted-ready-with-later-strict-success", True),
        ("accepted-ready-with-later-uncited-strict-cancelled", True),
        ("accepted-ready-with-strict-after-accept", False),
        ("accepted-ready-with-strict-job-cleanup-after-accept", True),
        ("observed-ready-at-t", True),
        ("accepted-ready-with-h-quality", False),
        ("accepted-ready-with-altered-scope", False),
        ("direct-ready-nonsemantic", True),
        ("direct-ready-material-change", False),
        ("fresh-ready-subsequent-slice", True),
        ("fresh-ready-earlier-slice-unknown", False),
        ("handoff-original-quality-late", False),
        ("handoff-older-than-lookback", True),
        ("intervening-dependency-change", False),
        ("review-dispatched-before-lead-route-persisted", False),
        ("fresh-ready-after-exact-h-then-t", True),
        ("fresh-ready-after-failed-h-then-t", False),
        ("direct-ready-third-slice-after-renewal", True),
    ],
)
def test_same_head_review_does_not_discard_exact_quality_or_transfer_ownership(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str, reusable: bool
) -> None:
    """Use native ledger bytes; substitute external proof reads at their I/O boundary."""
    fixture = Path(__file__).with_name("fixtures") / "same_head_review_quality.json"
    raw = {int(key): value for key, value in json.loads(fixture.read_text()).items()}
    earlier_round = mode.startswith("fresh-ready-at-t-after-earlier-round")
    if earlier_round:
        # Synthetic earlier completed coordination of the same Action shapes.
        # It is not an owner of the later physical marker.
        for offset, (source_id, minute) in enumerate(
            ((OLD_REVIEW, 10), (7443106210, 15), (7443287229, 20)), start=1
        ):
            identity = OLD_REVIEW - 100 + offset * 10
            item = raw[source_id]
            lines = item["body"].splitlines()
            correlation = next(
                line for line in lines if line.startswith("Application-Correlation:")
            )
            prefix, _, route = correlation.partition("application:")
            raw[identity] = {
                **item,
                "id": identity,
                "body": item["body"].replace(
                    correlation, f"{prefix}application:{identity - 1}:{route.partition(':')[2]}"
                ),
                "created_at": f"2026-12-05T15:{minute}:00Z",
                "updated_at": f"2026-12-05T15:{minute}:00Z",
            }
    additive = mode.startswith("additive-rule-")
    after_marker = mode.startswith("additive-rule-after-t-")
    failed_t = mode.startswith("additive-rule-after-t-fail-")
    carrier_handoff = mode.startswith("additive-rule-after-t-carrier-")
    repaired_t = mode.endswith("repaired-r")
    repair_accept_time = "2026-12-05T18:50:10Z"
    repair_decision = None
    live_revision = (
        REPAIR_R
        if repaired_t
        else HEAD
        if carrier_handoff and not mode.endswith("carrier-complete")
        else POST_MARKER_T
    )
    marker_decision = None
    post_accept_time = "2026-12-05T18:46:03Z"
    h_attempt = bridge.NativeQualityAttempt(47547473291, 1, "PASS", 145759253046, HEAD, HEAD, None)
    current_default = DEPLOYED_MARKER_RULE if additive else DEFAULT
    no_ingress = additive and mode not in (
        "additive-rule-marker",
        "additive-rule-ready",
        "additive-rule-code-save",
    )
    direct_ready = mode.startswith("direct-ready")
    third = mode == "direct-ready-third-slice-after-renewal"
    old = mode == "old-frontier" or (direct_ready and not third)
    ready = "ready-" in mode
    accepted_ready = ready and mode.startswith(("accepted-ready", "observed-ready"))
    native_strict_case = mode in (
        "accepted-ready-with-later-strict-success",
        "accepted-ready-with-later-uncited-strict-cancelled",
        "accepted-ready-with-strict-after-accept",
        "accepted-ready-with-strict-job-cleanup-after-accept",
    )
    original_strict_run, later_strict_run = 47547473292, 47547473293
    original_strict_job, later_strict_job = 145759253047, 145759253048
    strict_path = ".github/workflows/openspec-validate.yml"
    observed_ready = mode == "observed-ready-at-t"
    later_slice = third or mode in (
        "fresh-ready-subsequent-slice",
        "fresh-ready-earlier-slice-unknown",
    )
    scope_id = "3.1" if third else "2.1" if later_slice else "1.1"
    dual_save = mode in ("fresh-ready-after-exact-h-then-t", "fresh-ready-after-failed-h-then-t")
    prior_failed = mode == "fresh-ready-after-failed-h-then-t"
    review = raw[OLD_REVIEW if old else NEW_REVIEW]
    if earlier_round:
        current_tree = "8" * 40
        formal, _, _prior_evidence = review["body"].partition("\nEvidence:")
        review["body"] = (
            f"{formal}\nEvidence: Default-Branch-Revision: {DEFAULT} "
            f"Integration-Tree: {current_tree}"
        )
    comment = bridge.parse_formal_result(review, current_revision=DEFAULT)
    assert comment is not None and comment.valid
    frontier = bridge.CurrentFrontier(
        ISSUE,
        CHANGE,
        ("executor", "implement-change"),
        comment,
        QualificationDecision(ObservationProvenance.QUALIFIED, "fixture current route", comment),
    )
    original_accepted_template = raw[ORIGINAL_DECISION]
    accepted = bridge.parse_application_decision(original_accepted_template["body"])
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

    def render_decision(source_body: str, intent: dict[str, Any], request: int) -> str:
        as_json = json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()
        replacements = {
            "Request-Comment": str(request),
            "Request-Body-SHA256": hashlib.sha256(source_body.encode()).hexdigest(),
            "Result-Kind": intent["result_kind"],
            "Worker-Result-SHA256": hashlib.sha256(as_json).hexdigest(),
            "Application-Intent-B64": base64.b64encode(as_json).decode(),
        }
        if after_marker and request in (MARKER, POST_MARKER_INGRESS):
            replacements["Authorization-Revision"] = current_default
        return "\n".join(
            f"{name}: {replacements[name]}"
            if (name := line.partition(":")[0]) in replacements
            else line
            for line in original_accepted_template["body"].splitlines()
        )

    if ready:
        original_worker = json.loads(raw[ORIGINAL]["body"].partition("\n")[2])
        acquired_manifest = json.loads(worker["requested_effects"][0]["payload_json"])
        acquired_manifest["base_sha"] = (
            PRE_MARKER_REVISION if dual_save else accepted.authorization_revision
        )
        original_worker["requested_effects"] = [
            {"kind": "github-mutation", "payload_json": json.dumps(acquired_manifest)}
        ]
        original_body = "WORKER_RESULT\n" + json.dumps(original_worker)
        approved = json.loads(accepted.raw_worker_result)
        approved["requested_effects"] = original_worker["requested_effects"]
        if dual_save:
            raw[PRE_MARKER_REQUEST] = {
                **raw[ORIGINAL],
                "id": PRE_MARKER_REQUEST,
                "created_at": "2026-12-05T16:11:00Z",
                "updated_at": "2026-12-05T16:11:00Z",
            }
            raw[PRE_MARKER_ACCEPTED] = {
                **original_accepted_template,
                "id": PRE_MARKER_ACCEPTED,
                "body": render_decision(
                    raw[PRE_MARKER_REQUEST]["body"],
                    json.loads(accepted.raw_worker_result),
                    PRE_MARKER_REQUEST,
                ),
                "created_at": "2026-12-05T16:12:00Z",
                "updated_at": "2026-12-05T16:12:00Z",
            }
            approved["_native_development_predecessor"] = {
                "request_comment_id": PRE_MARKER_REQUEST,
                "accepted_decision_sha256": hashlib.sha256(
                    raw[PRE_MARKER_ACCEPTED]["body"].encode()
                ).hexdigest(),
                "revision": PRE_MARKER_REVISION,
                "branch": BRANCH,
                "workflow_blob": "f" * 40,
                "obligation_id": "a" * 64,
                "authorization_revision": DEFAULT,
                "attempts": [
                    asdict(
                        bridge.NativeQualityAttempt(
                            47540473290,
                            1,
                            "PYTEST_STEP_FAILURE" if prior_failed else "PASS",
                            145709253045,
                            PRE_MARKER_REVISION,
                            PRE_MARKER_REVISION,
                            None,
                        )
                    )
                ],
            }
        raw[ORIGINAL] = {**raw[ORIGINAL], "body": original_body}
        raw[ORIGINAL_DECISION] = {
            **raw[ORIGINAL_DECISION],
            "body": render_decision(original_body, approved, ORIGINAL),
        }
        accepted = bridge.parse_application_decision(raw[ORIGINAL_DECISION]["body"])
        assert accepted is not None
        worker["result_kind"] = "ready"
        worker["result_content"] = "Published once at the witnessed exact marker commit."
        worker["evidence_ref"] = f"https://github.com/{REPOSITORY}/commit/{HEAD}"
        worker["requested_effects"] = []

    if mode == "additive-rule-ready":
        worker["result_kind"] = "ready"
        worker["evidence_ref"] = f"https://github.com/{REPOSITORY}/commit/{HEAD}"
        worker["requested_effects"] = []
    if mode == "additive-rule-code-save":
        save = worker["requested_effects"][0]
        payload = json.loads(save["payload_json"])
        payload["files"][0]["path"] = "src/investment_strategy/example.py"
        save["payload_json"] = json.dumps(payload)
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
    if accepted_ready:
        deployment_receipt = bridge.DevelopmentDispatchSource(
            DISPATCH, MARKER, 1, MARKER + 1, MARKER + 2, "sha256:" + "1" * 64, DEFAULT
        )
        accepted_quality = {
            "request_comment_id": ORIGINAL,
            "accepted_decision_sha256": hashlib.sha256(
                raw[ORIGINAL_DECISION]["body"].encode()
            ).hexdigest(),
            "revision": DEFAULT if mode == "accepted-ready-with-h-quality" else HEAD,
            "branch": BRANCH,
            "workflow_blob": "f" * 40,
            "obligation_id": "a" * 64,
            "authorization_revision": DEFAULT,
            "attempts": [
                asdict(
                    bridge.NativeQualityAttempt(
                        47547473291,
                        1,
                        "PASS",
                        145759253046,
                        HEAD,
                        HEAD,
                        None,
                    )
                )
            ],
        }
        evidence = {
            "scope_task_ids": ["0.1"] if mode == "accepted-ready-with-altered-scope" else ["1.1"],
            "revision": HEAD,
            "pr_number": 530,
            "branch": BRANCH,
            "reviewed_revision": HEAD,
            "review_comment_id": NEW_REVIEW,
            "marker_request_comment_id": ORIGINAL,
            "marker_accepted_decision_sha256": accepted_quality["accepted_decision_sha256"],
            "marker_revision": HEAD,
            "marker_blob": MARKER_BLOB,
            "strict": [[47547473292, 1, 145759253047]],
            "quality": accepted_quality,
            "dispatch": asdict(deployment_receipt),
            "result_kind": "ready",
        }
        digest_bound = {**worker, "_native_implementation_delivery": evidence}
        raw[PUBLISH_ACCEPTED] = {
            **original_accepted_template,
            "id": PUBLISH_ACCEPTED,
            "body": render_decision(own["body"], digest_bound, MARKER),
            "created_at": "2026-12-05T18:46:01Z",
            "updated_at": "2026-12-05T18:46:01Z",
        }
        if observed_ready:
            delivery_hash = hashlib.sha256(
                json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            raw[PUBLISH_FORMAL] = {
                **raw[7443106210],
                "id": PUBLISH_FORMAL,
                "body": (
                    f"ACTION_RESULT\nWorkflow: #{ISSUE}\nChange: {CHANGE}\n"
                    f"Role: executor\nAction: implement-change\nResult: READY\nRevision: {HEAD}\n"
                    f"Default-Branch-Revision: {DEFAULT}\n"
                    f"Application-Correlation: application:{MARKER}:{ISSUE}:{CHANGE}:"
                    f"executor:implement-change:ready:{DEFAULT}\n"
                    "Repository-derived successor: Reviewer / review-implementation\n"
                    f"Evidence: native-delivery:{delivery_hash}"
                ),
                "created_at": "2026-12-05T18:46:05Z",
                "updated_at": "2026-12-05T18:46:05Z",
            }

    shard: tuple[dict[str, Any], ...]
    if after_marker:
        marker_body = own["body"]
        attempts = [asdict(h_attempt)]
        marker_intent = {
            **worker,
            "_native_development_predecessor": {
                "request_comment_id": ORIGINAL,
                "accepted_decision_sha256": hashlib.sha256(
                    raw[ORIGINAL_DECISION]["body"].encode()
                ).hexdigest(),
                "revision": HEAD,
                "branch": BRANCH,
                "workflow_blob": "f" * 40,
                "obligation_id": "a" * 64,
                "authorization_revision": current_default,
                "attempts": attempts,
            },
        }
        rendered = render_decision(marker_body, marker_intent, MARKER)
        raw[MARKER_ACCEPTED] = {
            **original_accepted_template,
            "id": MARKER_ACCEPTED,
            "body": rendered,
            "created_at": post_accept_time,
            "updated_at": post_accept_time,
        }
        marker_decision = bridge.parse_application_decision(rendered)
        assert marker_decision is not None
        assert marker_decision.authorization_revision == current_default
        current_dispatch = {
            **dispatch,
            "id": POST_MARKER_DISPATCH,
            "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-05T18:49:00Z",
            "created_at": "2026-12-05T18:49:00Z",
            "updated_at": "2026-12-05T18:49:00Z",
        }
        shard = (dispatch, own, current_dispatch)
        if mode.endswith(
            ("repair", "repaired-r", "wrong-head", "replay-marker", "premature-ready")
        ):
            effect = not mode.endswith("premature-ready")
            future = {
                **worker,
                "result_kind": "more-implementation-required" if effect else "ready",
                "result_content": "Use only an independently qualified predecessor at T.",
                "evidence_ref": f"https://github.com/{REPOSITORY}/commit/{POST_MARKER_T}",
                "requested_effects": worker["requested_effects"] if effect else [],
            }
            if effect:
                save = future["requested_effects"][0]
                payload = json.loads(save["payload_json"])
                payload["base_sha"] = HEAD if mode.endswith("wrong-head") else POST_MARKER_T
                if mode.endswith(("repair", "repaired-r", "wrong-head")):
                    payload["files"][0]["path"] = "tests/test_exact_t_repair.py"
                save["payload_json"] = json.dumps(payload)
            own = {
                **own,
                "id": POST_MARKER_INGRESS,
                "body": "WORKER_RESULT\n" + json.dumps(future),
                "created_at": "2026-12-05T18:50:00Z",
                "updated_at": "2026-12-05T18:50:00Z",
            }
            shard += (own,)
            if repaired_t:
                repair_intent = {
                    **future,
                    "_native_development_predecessor": {
                        "request_comment_id": MARKER,
                        "accepted_decision_sha256": hashlib.sha256(rendered.encode()).hexdigest(),
                        "revision": POST_MARKER_T,
                        "branch": BRANCH,
                        "workflow_blob": "f" * 40,
                        "obligation_id": "c" * 64,
                        "authorization_revision": current_default,
                        "attempts": [
                            asdict(
                                bridge.NativeQualityAttempt(
                                    47547473301,
                                    1,
                                    "PYTEST_STEP_FAILURE",
                                    145759253051,
                                    POST_MARKER_T,
                                    POST_MARKER_T,
                                    None,
                                )
                            )
                        ],
                    },
                }
                repair_body = render_decision(own["body"], repair_intent, POST_MARKER_INGRESS)
                repair_decision = bridge.parse_application_decision(repair_body)
                assert repair_decision is not None
                raw[REPAIR_ACCEPTED] = {
                    **raw[MARKER_ACCEPTED],
                    "id": REPAIR_ACCEPTED,
                    "body": repair_body,
                    "created_at": repair_accept_time,
                    "updated_at": repair_accept_time,
                }
                shard += (
                    {
                        **current_dispatch,
                        "id": REPAIR_DISPATCH,
                        "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-05T18:52:00Z",
                        "created_at": "2026-12-05T18:52:00Z",
                        "updated_at": "2026-12-05T18:52:00Z",
                    },
                )
    else:
        shard = (dispatch,) if no_ingress else (dispatch, own)
    if later_slice:
        raw[PRIOR_SLICE] = {
            **raw[7443106210],
            "id": PRIOR_SLICE,
            "body": (
                f"ACTION_RESULT\nWorkflow: #{ISSUE}\nChange: {CHANGE}\n"
                "Role: executor\nAction: implement-change\nResult: MORE_IMPLEMENTATION_REQUIRED\n"
                f"Revision: {'1' * 40}\nDefault-Branch-Revision: {DEFAULT}\n"
                f"Application-Correlation: application:{PRIOR_SLICE - 1}:{ISSUE}:{CHANGE}:"
                f"executor:implement-change:more-implementation-required:{DEFAULT}\n"
                "Repository-derived successor: Executor / implement-change"
            ),
            "created_at": "2026-12-05T16:00:00Z",
            "updated_at": "2026-12-05T16:00:00Z",
        }
    if third:
        raw[PREVIOUS_SLICE] = {
            **raw[PRIOR_SLICE],
            "id": PREVIOUS_SLICE,
            "body": raw[PRIOR_SLICE]["body"].replace(
                f"application:{PRIOR_SLICE - 1}:", f"application:{PREVIOUS_SLICE - 1}:"
            ),
            "created_at": "2026-12-05T18:43:25Z",
            "updated_at": "2026-12-05T18:43:25Z",
        }
        continued = bridge.parse_formal_result(raw[PREVIOUS_SLICE], current_revision=DEFAULT)
        assert continued is not None and continued.valid
        frontier = replace(frontier, event=continued)
        raw[ORIGINAL] = {
            **raw[ORIGINAL],
            "created_at": "2026-12-05T18:43:38Z",
            "updated_at": "2026-12-05T18:43:38Z",
        }
        raw[ORIGINAL_DECISION] = {
            **raw[ORIGINAL_DECISION],
            "created_at": "2026-12-05T18:43:51Z",
            "updated_at": "2026-12-05T18:43:51Z",
        }
        # Github IDs are evidence identities. Place the new source after its
        # proven progress owner, as its native timestamps already show.
        new_original = PREVIOUS_SLICE + 3
        original_item = raw.pop(ORIGINAL)
        raw[new_original] = {**original_item, "id": new_original}
        raw[ORIGINAL_DECISION]["body"] = render_decision(
            original_item["body"], json.loads(accepted.raw_worker_result), new_original
        )
        compared = bridge.parse_application_decision(raw[ORIGINAL_DECISION]["body"])
        assert compared is not None
        accepted = compared
    else:
        new_original = ORIGINAL
    ledger = tuple(
        row
        for key, row in raw.items()
        if row["issue_url"].endswith("/529") and (not old or key <= 7441946319)
    )
    transport = (raw[new_original], *ledger, *shard)
    if dual_save:
        transport += (raw[PRE_MARKER_REQUEST],)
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
        live_revision if after_marker else HEAD,
        PRE_MARKER_REVISION if dual_save else "ba2e59c2137aae0120704f218cc7e551bf20124b",
        marker_effect_revision=HEAD if ready else None,
        marker_normalized=dual_save or earlier_round,
        marker_projection=(DEFAULT, "9" * 40, "8" * 40) if earlier_round else None,
    )
    historical_obligation = replace(
        obligation,
        revision=PRE_MARKER_REVISION,
        carrier_base="ba2e59c2137aae0120704f218cc7e551bf20124b",
        marker_effect_revision=None,
        marker_normalized=False,
        accepted_at="2026-12-05T16:12:00Z",
    )
    native = bridge.NativeQualityObservation("PASS", (h_attempt,))
    t_obligation = replace(
        obligation,
        revision=POST_MARKER_T,
        carrier_revision=live_revision,
        carrier_base=HEAD,
        accepted_at=post_accept_time,
        obligation_id="c" * 64,
        marker_normalized=not mode.endswith("disjoint"),
        marker_effect_revision=POST_MARKER_T,
    )
    t_native = bridge.NativeQualityObservation(
        "FAIL" if failed_t else "PASS",
        (
            bridge.NativeQualityAttempt(
                47547473301,
                1,
                "PYTEST_STEP_FAILURE" if failed_t else "PASS",
                145759253051,
                POST_MARKER_T,
                POST_MARKER_T,
                None,
            ),
        ),
    )
    if mode.endswith("neutral-repair"):
        assert t_native.attempts is not None
        t_native = replace(
            t_native,
            attempts=(
                *t_native.attempts,
                bridge.NativeQualityAttempt(47547473302, 1, "NO_VERDICT"),
            ),
        )
    repaired_obligation = replace(
        t_obligation,
        revision=REPAIR_R,
        carrier_revision=REPAIR_R,
        carrier_base=POST_MARKER_T,
        accepted_at=repair_accept_time,
        marker_normalized=False,
        marker_effect_revision=None,
        obligation_id="e" * 64,
    )
    carrier_evidence: bridge.QualifiedCarrierPlan | None = None
    recovery_evidence: bridge.ApplicationRecoveryArtifact | None = None
    pr_preimage: dict[str, Any] = {}
    if carrier_handoff:
        ref = (
            "refs/heads/agent/wrong-carrier"
            if mode.endswith("wrong-ref")
            else f"refs/heads/{BRANCH}"
        )
        normalized = "5" * 40
        tree = "8" * 40
        message = "Save qualified task markers"
        pr_preimage = {
            "number": 530,
            "state": "open",
            "merged": False,
            "draft": False,
            "title": "Exact implementation carrier",
            "body": f"Change: {CHANGE}",
            "head": {"ref": BRANCH, "sha": HEAD, "repo": {"full_name": REPOSITORY}},
            "base": {"ref": "main", "sha": DEFAULT, "repo": {"full_name": REPOSITORY}},
        }
        plan = make_carrier_plan(
            repository=REPOSITORY,
            issue_number=ISSUE,
            change=CHANGE,
            action=SOURCE.action,
            authorization_revision=current_default,
            operation="pull-request-head-update",
            target={"repository": REPOSITORY, "pull_request_number": 530, "ref": ref},
            expected={
                "ref": ref,
                "ref_sha": HEAD,
                "pull_request": bridge.carrier_pr_identity(pr_preimage),
                "commit_parents": [normalized],
                "commit_tree_sha": tree,
                "commit_message": message,
            },
            requested={
                "ref": ref,
                "sha": POST_MARKER_T,
                "force": False,
                "pull_request_number": 530,
                "expected_head_sha": HEAD,
                "commit_parents": [normalized],
                "commit_tree_sha": tree,
                "commit_message": message,
            },
            expected_postcondition={
                "ref": ref,
                "ref_sha": POST_MARKER_T,
                "pull_request_number": 530,
                "pull_request_head_sha": POST_MARKER_T,
                "state": "open",
                "merged": False,
                "commit_sha": POST_MARKER_T,
                "commit_parents": [normalized],
                "commit_tree_sha": tree,
                "commit_message": message,
                "base_ref": "main",
            },
        )
        carrier_evidence = bridge.QualifiedCarrierPlan(
            ORIGINAL if mode.endswith("wrong-source") else MARKER,
            47636115196,
            1,
            15982264750,
            "sha256:" + "4" * 64,
            plan,
        )
        recovery_evidence = bridge.ApplicationRecoveryArtifact(
            run_id=carrier_evidence.run_id,
            run_attempt=1,
            job_id=146051000001,
            artifact_id=15982588120,
            artifact_digest="sha256:" + "3" * 64,
            request_comment_id=MARKER,
            accepted_decision_sha256=(
                "a" * 64
                if mode.endswith("wrong-digest")
                else hashlib.sha256(raw[MARKER_ACCEPTED]["body"].encode()).hexdigest()
            ),
            failure_evidence_sha256="b" * 64,
            recovery_episode_sha256="c" * 64,
            recovery_attempt=1,
            continuation_eligible=True,
            document={
                "prior_failure_evidence_sha256": [],
                "failure_evidence": {
                    "unfinished_boundary": "carrier-required",
                    "mutation_status": "not-complete",
                    "reason": "carrier_required",
                    "carrier_plan_id": plan.plan_id,
                    "completed_effect_indexes": [],
                    "completed_effect_sha256": [],
                },
            },
        )
    visits: list[int] = []
    verdict_visits: list[int] = []

    def paged(_repo: str, _token: str, url: str, **_: object) -> tuple[dict[str, Any], ...]:
        if url.startswith("issues/529/comments"):
            return ledger
        if url.startswith("issues/comments?"):
            return transport
        if url == "issues/529/timeline":
            return (
                ({"event": "blocked_by", "created_at": "2026-12-05T18:30:00Z"},)
                if mode == "intervening-dependency-change"
                else ()
            )
        raise AssertionError(url)

    def attempt_row(request_id: int) -> dict[str, object]:
        return {
            "id": request_id,
            "run_attempt": 1,
            "path": ".github/workflows/scheduled-agent-application.yml",
            "display_title": bridge.render_application_run_name(request_id),
            "event": "issue_comment",
            "head_branch": "main",
            "head_sha": DEFAULT,
            "status": "completed",
            "conclusion": "success",
            "repository": {"full_name": REPOSITORY},
            "head_repository": {"full_name": REPOSITORY},
        }

    def application_inventory(request_id: int) -> tuple[dict[str, object], ...]:
        lead = request_id == 7443209972
        steps = {
            "Record exact checked-out default-branch revision": "success",
            "Freshly authorize and apply repository-owned effects": "success",
            "Persist exact external carrier plan": "skipped",
            "Upload exact external carrier plan": (
                "success" if lead and mode == "lead-native-ref-write" else "skipped"
            ),
            "End invocation at CarrierRequired boundary": "skipped",
            "Upload pre-ACCEPT or interrupted application exception evidence": (
                "success" if lead and mode == "native-lead-exception-upload" else "skipped"
            ),
            # Observed Lead 47554291285 / job 145780857794 and
            # Reviewer 47555207083 / job 145783752645: regular diagnostics
            # can upload even when all external Carrier steps are skipped.
            "Upload exact application recovery evidence": (
                "success"
                if lead
                and mode == "native-lead-regular-recovery-uploads"
                or request_id == NEW_OWNER
                and mode == "native-reviewer-regular-recovery-upload"
                else "skipped"
            ),
            "Upload final exact application recovery evidence": (
                "success" if lead and mode == "native-lead-regular-recovery-uploads" else "skipped"
            ),
            "Upload post-validation application exception evidence": "skipped",
            **{
                name: "success" if lead else "skipped"
                for name in (
                    "Select the exact application-owned validation target",
                    "Checkout exact validation target",
                    "Verify exact validation checkout revision",
                    "Validate exact OpenSpec target strictly",
                    "Persist the derived successor after exact validation",
                )
            },
        }
        terminal_formal_id = (
            7443287229 if lead else 7443106210 if request_id == BLOCKER else NEW_REVIEW
        )
        began = raw[request_id]["created_at"]
        formal = raw[terminal_formal_id]["created_at"]
        completed = (
            "2026-12-05T18:42:06Z"
            if lead and mode == "review-dispatched-before-lead-route-persisted"
            else formal
        )
        apply_finished = "2026-12-05T18:35:00Z" if lead else formal
        return (
            {
                "id": request_id,
                "run_id": request_id,
                "run_attempt": 1,
                "name": "apply",
                "head_sha": DEFAULT,
                "status": "completed",
                "conclusion": "success",
                "started_at": began,
                "completed_at": completed,
                "steps": [
                    {
                        "name": name,
                        "conclusion": conclusion,
                        "status": "completed",
                        "started_at": (
                            began
                            if name
                            in (
                                "Record exact checked-out default-branch revision",
                                "Freshly authorize and apply repository-owned effects",
                            )
                            else apply_finished
                        ),
                        "completed_at": (
                            began
                            if name == "Record exact checked-out default-branch revision"
                            else completed
                            if name == "Persist the derived successor after exact validation"
                            else apply_finished
                        ),
                    }
                    for name, conclusion in steps.items()
                ],
            },
        )

    def strict_row(run_id: int) -> dict[str, object]:
        return {
            **attempt_row(run_id),
            "path": strict_path,
            "event": "push",
            "head_branch": BRANCH,
            "head_sha": HEAD,
            "created_at": (
                "2026-12-05T18:44:09Z" if run_id == original_strict_run else "2026-12-05T18:46:03Z"
            ),
            "conclusion": (
                "cancelled"
                if run_id == later_strict_run
                and mode == "accepted-ready-with-later-uncited-strict-cancelled"
                else "success"
            ),
        }

    def job_inventory(run_id: int) -> tuple[dict[str, object], ...]:
        if not native_strict_case or run_id not in (original_strict_run, later_strict_run):
            return application_inventory(run_id)
        cited = run_id == original_strict_run
        if not cited and mode == "accepted-ready-with-later-uncited-strict-cancelled":
            raise AssertionError("the later uncited run was cancelled before any job started")
        # Cited positive finishes after Dispatch planning (18:44), but before
        # immutable ACCEPT (18:46:01). An uncited success occurs on a later wake.
        job_start = datetime.fromisoformat(
            "2026-12-05T18:44:10Z" if cited else "2026-12-05T18:46:04Z"
        )
        late_step = mode == "accepted-ready-with-strict-after-accept"
        late_cleanup = mode == "accepted-ready-with-strict-job-cleanup-after-accept"
        validation_end = (
            "2026-12-05T18:46:16Z"
            if not cited
            else "2026-12-05T18:46:08Z"
            if late_step
            else "2026-12-05T18:45:25Z"
        )
        names = (
            "Checkout validation target",
            "Verify exact checkout revision",
            "Run actions/setup-node@v4",
            "Install qualified OpenSpec baseline",
            "Show OpenSpec version",
            "Qualify executable compatibility",
            "Show active changes",
        )
        steps = [
            {
                "name": name,
                "status": "completed",
                "conclusion": "success",
                "started_at": (job_start + timedelta(seconds=index)).isoformat(),
                "completed_at": (job_start + timedelta(seconds=index + 1)).isoformat(),
            }
            for index, name in enumerate(names, start=1)
        ]
        steps.append(
            {
                "name": "Validate all OpenSpec artifacts",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-05T18:44:30Z" if cited else "2026-12-05T18:46:13Z",
                "completed_at": validation_end,
            }
        )
        return (
            {
                "id": original_strict_job if cited else later_strict_job,
                "run_id": run_id,
                "run_attempt": 1,
                "name": "validate",
                "head_sha": HEAD,
                "status": "completed",
                "conclusion": "success",
                "started_at": job_start.isoformat(),
                "completed_at": (
                    "2026-12-05T18:46:17Z"
                    if not cited
                    else "2026-12-05T18:46:15Z"
                    if late_step or late_cleanup
                    else "2026-12-05T18:45:30Z"
                ),
                "steps": steps,
            },
        )

    def read(_repo: str, _token: str, url: str) -> dict[str, Any]:
        if carrier_handoff:
            if url == "git/ref/heads/main":
                return {
                    "ref": "refs/heads/main",
                    "object": {"type": "commit", "sha": current_default},
                }
            if url == f"git/ref/heads/{BRANCH}":
                return {
                    "ref": f"refs/heads/{BRANCH}",
                    "object": {"type": "commit", "sha": live_revision},
                }
            if url == "pulls/530":
                return {
                    **pr_preimage,
                    "head": {**pr_preimage["head"], "sha": live_revision},
                }
        if additive and url == f"compare/{DEFAULT}...{DEPLOYED_MARKER_RULE}":
            return compare(_repo, _token, url)
        if not url:
            return {"full_name": REPOSITORY, "default_branch": "main"}
        if url == f"issues/{ISSUE}":
            return {
                "number": ISSUE,
                "state": "open",
                "body": f"Change: {CHANGE}",
                "created_at": "2026-12-01T00:00:00Z",
                "labels": [
                    {
                        "name": "action:review-implementation"
                        if observed_ready
                        else "action:implement-change"
                    }
                ],
            }
        if url in {f"issues/comments/{MARKER}", f"issues/comments/{POST_MARKER_INGRESS}"}:
            return own
        if url.startswith("issues/comments/"):
            return raw[int(url.rsplit("/", 1)[-1])]
        if url.startswith(f"contents/{strict_path}?"):
            return {"type": "file", "path": strict_path, "sha": "f" * 40}
        if url.startswith("actions/workflows/scheduled-agent-application.yml/runs?"):
            # This legacy ledger fixture supplies accepted effects via observe(),
            # not via a distinct bounded producer readback. The latter's absence
            # cannot replace or manufacture the former fixture's evidence.
            return {"total_count": 0, "workflow_runs": []}
        if url.startswith("actions/runs/"):
            run_id = int(url.split("/")[2])
            if run_id in (original_strict_run, later_strict_run):
                return strict_row(run_id)
            return attempt_row(run_id)
        raise AssertionError(url)

    def observe(**kw: Any) -> bridge.ApplicationCompletion:
        record = kw["record"]
        visits.append(record.request_comment_id)
        if record.request_comment_id == PRE_MARKER_REQUEST:
            assert dual_save
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "historical saved H",
                PRE_MARKER_REQUEST,
                quality_obligation=historical_obligation,
            )
        if repair_decision is not None and record == repair_decision:
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "verification-obligation-pending",
                POST_MARKER_INGRESS,
                quality_obligation=repaired_obligation,
            )
        if marker_decision is not None and record == marker_decision:
            if carrier_handoff:
                assert carrier_evidence is not None and recovery_evidence is not None
                blocked = mode.endswith("unknown")
                readback = mode.endswith("carrier-complete")
                draft_recovery = None if mode.endswith("missing-recovery") else recovery_evidence
                draft_carrier = None if mode.endswith("missing-plan") else carrier_evidence

                # This reducer fixture has synthetic commit IDs; supply the
                # canonical detached Git proof at the same boundary as its
                # other native observations. Do not replace the Plan/live-PR
                # classifier or infer completion from the mocked report.
                def native_marker_witness(request: Any, **facts: Any) -> bool:
                    assert request.base_sha == HEAD and request.branch == BRANCH
                    assert (
                        facts["authored"],
                        facts["normalization"],
                        facts["accepted_revision"],
                    ) == (
                        POST_MARKER_T,
                        normalized,
                        current_default,
                    )
                    assert facts["marker_only"] is True
                    return True

                def authored_commit(
                    _repo: str, _token: str, revision: str
                ) -> tuple[dict[str, object], tuple[str, ...]]:
                    assert revision == POST_MARKER_T
                    return {"sha": POST_MARKER_T, "tree": {"sha": tree}, "message": message}, (
                        normalized,
                    )

                # Actual application completion classifier, with native
                # Artifact/current-attempt verdicts at their read boundary.
                with monkeypatch.context() as local:
                    local.setattr(bridge, "_proof_commit", authored_commit)
                    # The pre-change Binder does not have this proof import.
                    if hasattr(bridge, "_proof_native_implementation_witness"):
                        local.setattr(
                            bridge, "_proof_native_implementation_witness", native_marker_witness
                        )
                    local.setattr(
                        bridge,
                        "_application_runs",
                        lambda *_a, **_kw: (
                            {
                                **attempt_row(MARKER),
                                "id": carrier_evidence.run_id,
                                "head_sha": current_default,
                            },
                        ),
                    )
                    local.setattr(
                        bridge,
                        "github_complete_run_jobs",
                        lambda *_a, **_kw: SimpleNamespace(
                            single_apply=bridge.QualifiedApplicationJob(
                                recovery_evidence.job_id,
                                "completed",
                                "success",
                                (
                                    ("Upload exact external carrier plan", "success"),
                                    ("Upload exact application recovery evidence", "success"),
                                ),
                            )
                        ),
                    )
                    local.setattr(
                        bridge, "_saved_development_quality_obligation", lambda *_a, **_kw: None
                    )
                    local.setattr(
                        bridge,
                        "_qualified_unapplied_terminal_carrier_effect",
                        lambda *_a, **_kw: False,
                    )
                    local.setattr(
                        bridge,
                        "read_application_recovery_artifact",
                        lambda *_a, **_kw: draft_recovery,
                    )
                    local.setattr(
                        bridge,
                        "_qualified_carrier_for_application_run",
                        lambda *_a, **_kw: draft_carrier,
                    )
                    local.setattr(
                        bridge,
                        "_carrier_outcome_status",
                        lambda **_kw: (
                            ("BLOCKED", "application-completion-carrier-outcome-missing")
                            if blocked
                            else ("COMPLETE", None)
                            if readback
                            else ("NONE", None)
                        ),
                    )
                    local.setattr(bridge, "_prior_dispatch_handoff_reason", lambda *_a, **_kw: None)
                    return bridge._application_job(
                        REPOSITORY,
                        "fixture",
                        MARKER,
                        read=read,
                        record=record,
                        accepted_decision_sha256=hashlib.sha256(
                            raw[MARKER_ACCEPTED]["body"].encode()
                        ).hexdigest(),
                        current_revision=current_default,
                        current_dispatch_request_comment_id=POST_MARKER_DISPATCH,
                        issue_comments=ledger,
                    )
            if mode.endswith("missing-effect"):
                return bridge.ApplicationCompletion("INVALID", "marker effect unobserved", MARKER)
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "verification-obligation-pending",
                MARKER,
                quality_obligation=t_obligation,
            )
        if record == accepted:
            if mode == "missing-original-witness":
                return bridge.ApplicationCompletion("INVALID", "unknown physical witness", ORIGINAL)
            return bridge.ApplicationCompletion(
                "RESUMABLE",
                "verification-obligation-pending",
                new_original,
                quality_obligation=obligation,
            )
        return bridge.ApplicationCompletion(
            "COMPLETE", "qualified formal consequence", record.request_comment_id
        )

    def settle(*_: object, **kw: Any) -> bridge.ApplicationCompletion:
        if repaired_t and kw["record"] == repair_decision:
            result = kw["completion"]
            verdict_visits.append(POST_MARKER_INGRESS)
            assert result.quality_obligation == repaired_obligation
            return replace(result, quality_observation=bridge.NativeQualityObservation("PENDING"))
        if kw["record"].request_comment_id == MARKER and (accepted_ready or after_marker):
            result = kw["completion"]
            if not after_marker or result.quality_obligation is None:
                return result
            assert result.quality_obligation == t_obligation
            verdict_visits.append(MARKER)
            if mode.endswith("pending"):
                return replace(
                    result, quality_observation=bridge.NativeQualityObservation("PENDING")
                )
            return replace(
                result,
                state="COMPLETE",
                reason="exact T verdict settled",
                quality_obligation=None,
                quality_observation=t_native,
                settled_quality_obligation=t_obligation,
                accepted_record=marker_decision,
                accepted_decision_sha256=kw["accepted_decision_sha256"],
            )
        assert kw["record"] == accepted
        verdict_visits.append(kw["record"].request_comment_id)
        original = kw["completion"]
        if mode == "quality-unknown" or original.quality_obligation is None:
            return original
        assert original.quality_obligation == obligation
        return bridge.ApplicationCompletion(
            "COMPLETE",
            "exact settlement",
            new_original,
            accepted_record=accepted,
            accepted_decision_sha256=kw["accepted_decision_sha256"],
            quality_observation=native,
            settled_quality_obligation=obligation,
            settled_development_records=(accepted,),
            scope_renewal=original.scope_renewal,
        )

    def effects(**kw: Any) -> bridge.EffectBatch:
        return bridge.parse_effect_batch(
            kw["record"].raw_worker_result, kw["source"], authorized_change=CHANGE
        )

    def source(*_args: object, **kw: Any) -> bridge.DevelopmentDispatchSource:
        request = kw["request_comment_id"]
        if request == POST_MARKER_INGRESS and repaired_t:
            return bridge.DevelopmentDispatchSource(
                POST_MARKER_DISPATCH,
                request,
                1,
                request + 1,
                request + 2,
                "sha256:" + "1" * 64,
                current_default,
            )
        if request == MARKER:
            return bridge.DevelopmentDispatchSource(
                DISPATCH, MARKER, 1, MARKER + 1, MARKER + 2, "sha256:" + "1" * 64, current_default
            )
        assert request in (new_original, BLOCKER, 7443209972, NEW_OWNER, PRE_MARKER_REQUEST)
        return bridge.DevelopmentDispatchSource(
            request - 3, request, 1, request + 1, request + 2, "sha256:" + "1" * 64, DEFAULT
        )

    def planning(*_args: object, **kw: Any) -> datetime:
        match kw["receipt"].run_id:
            case 7441902574:
                hour, minute = (17, 8)
            case number if third and number == new_original:
                return datetime(2026, 12, 5, 18, 43, 34, tzinfo=UTC)
            case 7441000001:
                hour, minute = (16, 10)
            case 7443500002:
                hour, minute = (18, 44)
            case number if repaired_t and number == POST_MARKER_INGRESS:
                return datetime(2026, 12, 5, 18, 49, 30, tzinfo=UTC)
            case 7443209972:
                hour, minute = (18, 28)
            case 7443346801:
                hour, minute = (18, 40)
            case _:
                hour, minute = (18, 20)
        return datetime(2026, 12, 5, hour, minute, tzinfo=UTC)

    def classify(**kw: Any) -> str:
        return "LIVE_PREACCEPT" if mode == "competing-current-ingress" else "UNKNOWN"

    monkeypatch.setattr(
        bridge,
        "_application_runs",
        lambda *_a, **_kw: tuple(
            attempt_row(request)
            for request in _kw.get("transport_comment_ids", (_a[2],))
            if mode != "review-native-unknown" or request != NEW_OWNER
        ),
    )
    monkeypatch.setattr(
        bridge,
        "github_complete_job_inventory",
        lambda *_a, **kw: job_inventory(kw["run_id"]),
    )
    checked_out = HEAD if mode != "lead-without-native-checkout" else DEFAULT

    def job_log(_repo: str, _token: str, job_id: int) -> str:
        strict = job_id in {original_strict_job, later_strict_job}
        target = "validation_target_sha" if strict else "validation_target_revision"
        return (
            f"validation_target_repository={REPOSITORY}\n"
            f"{target}={HEAD}\n"
            f"validator_checkout_head={HEAD if strict else checked_out}\n"
            "Run openspec validate --all --strict --json --no-interactive\n"
            '{"totals":{"passed":7,"failed":0}}'
        )

    monkeypatch.setattr(bridge, "_github_job_log", job_log)
    monkeypatch.setattr(bridge, "_paged_list", paged)
    monkeypatch.setattr(bridge, "_runtime_shard_comments", lambda *a, **kw: shard)

    def derive(**kw: Any) -> tuple[bridge.CurrentFrontier, bool]:
        if observed_ready and kw["source"].action == "review-implementation":
            event = bridge.parse_formal_result(raw[PUBLISH_FORMAL], current_revision=DEFAULT)
            assert event is not None and event.valid
            return replace(
                frontier, event=event, current_routing=("reviewer", "review-implementation")
            ), True
        return frontier, True

    monkeypatch.setattr(bridge, "_derive_frontier", derive)
    if earlier_round:

        def settle_original(*_a: object, **_kw: Any) -> bridge._FreshMarkerSettlement | None:
            if mode.endswith("unknown"):
                return None
            record = (
                replace(accepted, change="another-approved-change")
                if mode.endswith("unrelated")
                else accepted
            )
            return bridge._FreshMarkerSettlement(
                record,
                source(request_comment_id=ORIGINAL),
                bridge.ApplicationCompletion(
                    "RESUMABLE",
                    "verification-obligation-pending",
                    ORIGINAL,
                    quality_obligation=obligation,
                ),
                raw[ORIGINAL]["created_at"],
                bridge._TaskMarkerDelta(("1.1",), ()),
            )

        monkeypatch.setattr(bridge, "_fresh_marker_settlement", settle_original)

    monkeypatch.setattr(bridge, "_accepted_application_state", observe)
    monkeypatch.setattr(bridge, "_current_development_completion", settle)
    monkeypatch.setattr(bridge, "_continuation_transport_comment_ids", lambda **kw: ())
    monkeypatch.setattr(bridge, "_qualified_physical_original_accepted_effects", effects)
    monkeypatch.setattr(
        bridge,
        "_complete_workflow_runs",
        lambda *a, **kw: (
            (strict_row(original_strict_run), strict_row(later_strict_run))
            if native_strict_case and kw.get("event") == "push" and kw.get("head_sha") == HEAD
            else ()
        ),
    )
    monkeypatch.setattr(
        bridge,
        "_development_acceptance_source",
        lambda *a, **kw: source(request_comment_id=kw["record"].request_comment_id),
    )
    monkeypatch.setattr(bridge, "qualify_development_dispatch_source", source)
    monkeypatch.setattr(bridge, "_development_planning_boundary", planning)
    monkeypatch.setattr(bridge, "_quality_workflow_blob", lambda *a, **kw: obligation.workflow_blob)
    monkeypatch.setattr(
        bridge,
        "plan_native_quality_verification",
        lambda *a, **kw: (
            bridge.NativeQualityObservation("PENDING")
            if mode == "handoff-original-quality-late"
            else native
        ),
    )
    monkeypatch.setattr(bridge, "_quality_verdicts_precede", lambda *a, **kw: True)
    monkeypatch.setattr(bridge, "_classify_ingress_candidate", classify)
    monkeypatch.setattr(bridge, "_unbound_applications_are_terminal", lambda *a, **kw: True)

    def compare(*a: Any, **kw: Any) -> dict[str, object]:
        route = a[2] if len(a) > 2 else kw["path"]
        if additive and route == f"compare/{DEFAULT}...{DEPLOYED_MARKER_RULE}":
            paths = {
                SPEC_PATH: "modified",
                "src/investment_strategy/issue_comment_bridge.py": "modified",
                "src/investment_strategy/scheduled_agent_application_bridge.py": "modified",
                "src/investment_strategy/"
                "scheduled_agent_application_materialization.py": "modified",
                "src/investment_strategy/scheduled_agent_effects.py": "modified",
                "src/investment_strategy/scheduled_agent_formal_qualification.py": "modified",
                "src/investment_strategy/scheduled_agent_validation_resource.py": "modified",
                "tests/fixtures/same_head_review_quality.json": "added",
                "tests/test_marker_default_context.py": "added",
                "tests/test_marker_delivery_continuity.py": "added",
                "tests/test_same_head_review_quality.py": "added",
                "tests/test_scheduled_agent_application_materialization.py": "modified",
                "tests/test_scheduled_agent_effects.py": "modified",
            }
            if mode == "additive-rule-workflow-drift":
                paths[".github/workflows/quality.yml"] = "modified"
            return {
                "base_commit": {"sha": DEFAULT},
                "status": "ahead",
                "ahead_by": 2,
                "behind_by": 0,
                "files": [{"filename": path, "status": status} for path, status in paths.items()],
            }
        return {
            "base_commit": {"sha": route.removeprefix("compare/").partition("...")[0]},
            "status": "ahead",
            "ahead_by": 1,
            "behind_by": 0,
            "files": [
                {
                    "filename": TASK_PATH
                    if mode == "changed-approved-plan"
                    else "openspec/specs/scheduled-agent-workflow/spec.md",
                    "status": "modified",
                }
            ],
        }

    monkeypatch.setattr(
        "investment_strategy.scheduled_agent_validation_resource._github_json", compare
    )
    if additive:
        # Stored actual D blob. Recover the sole additive change's prior byte image
        # and verify the complete native A and D Git blob identities independently.
        snapshot = fixture.with_name("marker_continuity_exact_d_spec.md.gz")
        deployed = gzip.decompress(snapshot.read_bytes())
        previous, marker, _ = deployed.partition(
            b"\n### Requirement: Entitled saves share exact Git proof"
        )
        assert marker
        for data, expected in (
            (previous, "50b47ce1b3a2f83ac7f459b546c3cf43cb3c2e1a"),
            (deployed, "4e6546dde7c3513a2f2659c685d920c1131ac3bc"),
        ):
            git_blob = f"blob {len(data)}\0".encode() + data
            assert hashlib.sha1(git_blob, usedforsecurity=False).hexdigest() == expected

        def exact_content(*_a: object, **kw: Any) -> str:
            assert kw["path"] == SPEC_PATH
            if kw["revision"] == DEFAULT:
                return previous.decode()
            assert kw["revision"] == DEPLOYED_MARKER_RULE
            if mode == "additive-rule-canonical-drift":
                return deployed.decode().replace(
                    "MUST NOT accept the deployment", "MAY accept the deployment", 1
                )
            return deployed.decode()

        monkeypatch.setattr(bridge, "_content_text_at", exact_content)
    if ready:

        def content(*_a: object, **kw: Any) -> str:
            if kw["path"] == TASK_PATH:
                tasks = "## 1. Marker\n\n- [x] 1.1 validated"
                if later_slice:
                    tasks += "\n\n## 2. Marker\n\n- [x] 2.1 validated"
                if third:
                    tasks += "\n\n## 3. Marker\n\n- [x] 3.1 validated"
                return tasks
            canonical = (
                "# Workflow Specification\n\n## Purpose\n\nOne workflow.\n\n"
                "## Requirements\n\n### Requirement: Original gate\n"
                "The original workflow MUST qualify evidence.\n\n"
                "#### Scenario: Terminal observation\n\n"
                "- THEN the exact evidence is qualified\n"
            )
            if mode == "direct-ready-nonsemantic" and kw["revision"] == HEAD:
                return canonical.replace("\n", "\r\n") + "\r\n"
            if mode == "direct-ready-material-change" and kw["revision"] == HEAD:
                return canonical.replace("MUST qualify", "MAY skip")
            return canonical

        monkeypatch.setattr(bridge, "_content_text_at", content)
        monkeypatch.setattr(bridge, "_content_sha_at", lambda *_a, **kw: MARKER_BLOB)
        monkeypatch.setattr(
            bridge,
            "_bound_native_delivery_scope",
            lambda *_a, **kw: (
                later_slice
                and mode != "fresh-ready-earlier-slice-unknown"
                and (kw["scope"], kw["event"].comment_id, kw["review"].comment_id)
                in {(("1.1",), PRIOR_SLICE, OLD_REVIEW), (("2.1",), PREVIOUS_SLICE, NEW_REVIEW)}
            ),
        )
        monkeypatch.setattr(
            bridge,
            "task_checkpoint_is_exact",
            lambda *_a, **kw: (
                kw["completed_task_ids"] == (scope_id,) and kw["path"] == TASK_PATH
                if "path" in kw
                else kw["completed_task_ids"] == (scope_id,)
            ),
        )
        if not native_strict_case:
            monkeypatch.setattr(
                bridge,
                "_native_strict_marker_evidence",
                lambda *_a, **kw: (
                    ((original_strict_run, 1, original_strict_job),)
                    if kw["revision"] == HEAD
                    else ()
                ),
            )
        historical_rows: list[str] = []

        def historical(*_a: object, **kw: Any) -> bool:
            saved = kw["obligation"].revision
            historical_rows.append(saved)
            # Source proof can truthfully observe a failed H. Only the
            # marker-successor Gate may decide that this isn't admissible.
            return (
                kw["evidence"]["revision"] == saved
                and kw["evidence"]["attempts"][0]["checkout_revision"] == saved
            )

        monkeypatch.setattr(bridge, "_historical_development_verdict", historical)
        if not accepted_ready:
            binding = bridge.qualify_initial_implementation_delivery(
                REPOSITORY,
                "fixture",
                source=SOURCE,
                change=CHANGE,
                revision=HEAD,
                result_kind="ready",
                request_comment_id=MARKER,
                current_revision=DEFAULT,
                default_branch="main",
                read=read,
            )
            if not reusable:
                assert binding is None
                if prior_failed:
                    assert historical_rows == []
                return
            if dual_save:
                assert historical_rows == [PRE_MARKER_REVISION]
            assert binding is not None
            assert binding["marker_request_comment_id"] == new_original
            assert binding["scope_task_ids"] == [scope_id]
            assert binding["marker_revision"] == HEAD
            assert binding["review_comment_id"] == (OLD_REVIEW if old else NEW_REVIEW)
            assert verdict_visits == [new_original]
        else:
            publication = bridge.parse_application_decision(raw[PUBLISH_ACCEPTED]["body"])
            assert publication is not None
            observed_binding = bridge.qualify_retained_implementation_delivery(
                REPOSITORY,
                "fixture",
                source=SOURCE,
                record=publication,
                current_revision=DEFAULT,
                default_branch="main",
                read=read,
            )
            if reusable:
                assert observed_binding == evidence
            else:
                assert observed_binding is None
        return

    if after_marker:

        def historical_marker_predecessor(*_a: object, **kw: Any) -> bool:
            if repaired_t and kw["obligation"] == t_obligation:
                assert kw["boundary"] == datetime(2026, 12, 5, 18, 49, 30, tzinfo=UTC)
                assert kw["evidence"]["attempts"] == [
                    asdict(attempt) for attempt in t_native.attempts or ()
                ]
                return True
            assert kw["obligation"] == obligation
            assert kw["boundary"] == datetime(2026, 12, 5, 18, 44, tzinfo=UTC)
            assert kw["evidence"]["attempts"] == [asdict(h_attempt)]
            return not mode.endswith("unproved-h")

        monkeypatch.setattr(
            bridge, "_historical_development_verdict", historical_marker_predecessor
        )

    if mode == "additive-rule-after-t-fail-dispatch" or carrier_handoff:
        # Run the native Dispatch entry point: inject only preflight/read
        # observations while preserving Binder and actual dispatch rendering.
        binder = bridge.qualify_application_completion
        monkeypatch.setattr(
            bridge,
            "qualify_application_completion",
            lambda *_a, **kw: binder(
                REPOSITORY,
                "fixture",
                read=read,
                now=datetime(2026, 12, 5, 18, 50, tzinfo=UTC),
                **kw,
            ),
        )
        monkeypatch.setattr(bridge, "acquire_current_github_preflight", lambda *_a: None)
        monkeypatch.setattr(
            bridge,
            "classify_dispatch",
            lambda _a: bridge.DispatchDecision(
                "COMPLETE",
                ObservationProvenance.QUALIFIED,
                (ISSUE,),
                (),
                ISSUE,
                ("executor", "implement-change"),
                "AUTHORIZE",
                "existing current route",
            ),
        )
        monkeypatch.setattr(bridge, "_completion_source", lambda *_a: SOURCE)
        monkeypatch.setattr(bridge, "apply_derived_human_wait", lambda plan, **_kw: plan)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
        monkeypatch.setenv("GITHUB_TOKEN", "fixture")
        event = tmp_path / "dispatch-event.json"
        event.write_text(
            json.dumps(
                {
                    "action": "created",
                    "issue": {
                        "number": 543,
                        "title": checkin_title(date(2026, 12, 5)),
                        "labels": [],
                        "state": "open",
                    },
                    "comment": {
                        "id": POST_MARKER_DISPATCH,
                        "body": "DISPATCH_REQUEST\nRequested-At: 2026-12-05T18:49:00Z",
                    },
                }
            )
        )
        outputs, payload = tmp_path / "native-outputs", tmp_path / "dispatch-result.json"
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "bridge",
                "--event-path",
                str(event),
                "--revision",
                current_default,
                "--github-output",
                str(outputs),
                "--result-payload",
                str(payload),
            ],
        )
        assert bridge.main() == 0
        result_doc = bridge.parse_dispatch_result_document(payload.read_bytes())
        if carrier_handoff:
            assert visits.count(MARKER) == 1  # Actual causal prefix reaches original ACCEPT.
            assert result_doc.disposition == "FAIL_CLOSED"
            assert result_doc.issue_number is None and result_doc.action is None
            if reusable:
                readback = mode.endswith("carrier-complete")
                assert result_doc.reason == (
                    "application-completion-continuation-required"
                    if readback
                    else "application-completion-carrier-required"
                )
                assert result_doc.qualified_carrier == (None if readback else carrier_evidence)
                assert result_doc.application_continuation is not None
                continuation = bridge.parse_application_continuation_request(
                    result_doc.application_continuation
                )
                assert continuation is not None and recovery_evidence is not None
                assert continuation.original_request_comment_id == MARKER
                assert (
                    continuation.accepted_decision_sha256
                    == recovery_evidence.accepted_decision_sha256
                )
            else:
                assert result_doc.qualified_carrier is None
                assert result_doc.application_continuation is None
            return
        assert result_doc.disposition == "AUTHORIZE", result_doc.reason
        assert (result_doc.issue_number, result_doc.role, result_doc.action) == (
            ISSUE,
            "executor",
            "implement-change",
        )
        assert result_doc.application_continuation is None and result_doc.qualified_carrier is None
        assert verdict_visits == [MARKER]
        return

    result = bridge.qualify_application_completion(
        REPOSITORY,
        "fixture",
        source=SOURCE,
        current_revision=current_default,
        read=read,
        current_dispatch_request_comment_id=(
            REPAIR_DISPATCH if repaired_t else POST_MARKER_DISPATCH if after_marker else DISPATCH
        ),
        current_dispatch_issue_number=543,
        phase_a_request_comment_id=(
            POST_MARKER_INGRESS
            if after_marker and not repaired_t and own["id"] == POST_MARKER_INGRESS
            else None
            if no_ingress
            else MARKER
        ),
        now=(
            datetime(2027, 1, 10, tzinfo=UTC)
            if mode == "handoff-older-than-lookback"
            else datetime(2026, 12, 5, 18, 46, tzinfo=UTC)
        ),
    )
    if after_marker:
        assert result.qualified_carrier is None
        assert result.accepted_proof is None
        assert result.recovery_artifact is None
        assert result.qualified_delivery_evidence is None
        assert MARKER in visits  # The real causal fold examined the marker ACCEPT.
        if reusable:
            if repaired_t:
                assert verdict_visits == [POST_MARKER_INGRESS]
                assert result.state == "RESUMABLE", result.reason
                assert result.quality_obligation == repaired_obligation
                assert result.request_comment_id == POST_MARKER_INGRESS
                return
            assert verdict_visits == [MARKER]
            if mode.endswith("pending"):
                assert result.state == "RESUMABLE", result.reason
                assert result.quality_obligation == t_obligation
                assert result.request_comment_id == MARKER
            else:
                assert result.state == "COMPLETE", result.reason
                assert result.settled_quality_obligation == t_obligation
                assert result.accepted_record == marker_decision
                assert result.quality_observation == t_native
                if mode.endswith("fail-repair"):
                    projected = bridge.development_predecessor_evidence(result, current_default)
                    assert projected is not None
                    assert projected["request_comment_id"] == MARKER
                    assert projected["revision"] == POST_MARKER_T
                    assert projected["attempts"] == [
                        asdict(attempt)
                        for attempt in t_native.attempts or ()
                        if attempt.outcome != "NO_VERDICT"
                    ]
                    assert result.request_comment_id is None and result.job_id is None
        else:
            assert result.state in {"AMBIGUOUS", "INVALID"}, result
            assert result.settled_quality_obligation is None
            assert result.quality_obligation is None
            assert bridge.development_predecessor_evidence(result, current_default) is None
        return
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
        if additive:
            assert result.request_comment_id is None
            assert result.job_id is None
        predecessor = bridge.development_predecessor_evidence(result, current_default)
        assert predecessor is not None
        assert predecessor["request_comment_id"] == ORIGINAL
        assert (
            predecessor["accepted_decision_sha256"]
            == hashlib.sha256(raw[7441946319]["body"].encode()).hexdigest()
        )
    else:
        assert result.settled_quality_obligation is None
        assert bridge.development_predecessor_evidence(result, current_default) is None
        if additive:
            assert result.reason == "development-review-continuity-unqualified"
        if mode in {"competing-current-ingress", "unknown-current-ingress"}:
            assert result.state in {"INVALID", "RESUMABLE", "AMBIGUOUS"}
            assert ORIGINAL not in visits
