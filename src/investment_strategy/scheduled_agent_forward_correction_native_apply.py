"""Consume an existing reserved prospective approval inside serialized Application."""

from __future__ import annotations

from collections.abc import Callable

from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy.scheduled_agent_carrier import (
    CarrierConsumeResult,
    CarrierQualification,
    _consume_carrier_once,
    _exact_carrier_ref_connector,
    make_carrier_plan,
)
from investment_strategy.scheduled_agent_forward_correction_human import (
    ReservedProspectiveApproval,
    prospective_decision_ref,
)
from investment_strategy.scheduled_agent_runtime import WorkerRequest


def apply_approved_forward_correction(
    approved: ReservedProspectiveApproval,
    *,
    token: str,
    read_repository: Callable[[str], object],
    requalify: Callable[[], ReservedProspectiveApproval | None],
    observe: Callable[[], materialization.MaterializationProof | None],
) -> CarrierConsumeResult:
    """Use canonical proof and one exact Carrier CAS with no synthetic artifact.

    The existing Application must authenticate and deduplicate the label
    occurrence and supply fresh exact authority/effect isolation through
    requalify. observe must supply native, distinct prospective readback, not
    the superseded legacy intent. No connector retry or alternate target.
    """
    subject = approved.subject
    target, manifest = subject.target, subject.review.manifest
    if (
        subject.same_account_review is None
        or approved.decision_ref != prospective_decision_ref(subject)
        or type(approved.comment_id) is not int
        or approved.comment_id <= 0
        or type(approved.label_event_id) is not int
        or approved.label_event_id <= 0
    ):
        raise RuntimeError("prospective carrier authority is not exact")
    source = WorkerRequest(target.issue, target.role, target.route)
    branch = target.ref.removeprefix("refs/heads/")
    request = materialization.parse_materialization_payload(
        {
            "operation": "application-materialize",
            "issue_number": target.issue,
            "expected_change": target.change,
            "change": target.change,
            "pr_number": target.pull_request,
            "branch": branch,
            "base_sha": target.parent,
            "message": manifest.message,
            "files": [
                {
                    "path": manifest.path,
                    "expected_sha": manifest.preimage,
                    "blob_sha": manifest.postimage,
                }
            ],
        },
        source,
    )

    def completed() -> bool:
        result = observe()
        if result is None or result.disposition != "COMPLETE":
            return False
        witness, observed = result.witness, result.target
        return (
            witness is not None
            and observed is not None
            and observed.repository == target.repository
            and observed.branch == branch
            and observed.pr_number == target.pull_request
            and observed.change == target.change
            and observed.revision == witness.revision == subject.target_sha
            and witness.revisions
            == materialization.MaterializationRevisions(
                target.default_revision,
                target.parent,
                subject.normalization_sha,
                target.default_revision,
            )
            and witness.desired_blobs == ((manifest.path, manifest.postimage),)
        )

    materialization._proof_forward_correction_objects(
        request,
        repository=target.repository,
        token=token,
        current_revision=target.default_revision,
        normalization_revision=subject.normalization_sha,
        authored_revision=subject.target_sha,
        reviewed_trees=(manifest.import_tree, manifest.target_tree),
        prospective_approval=approved,
    )
    # Issue, topology and only the reviewed physical change are fixed; neither
    # an original request nor a review assertion is a substitute for approval.
    plan = make_carrier_plan(
        repository=target.repository,
        issue_number=target.issue,
        change=target.change,
        action=target.route,
        authorization_revision=target.default_revision,
        operation="pull-request-head-update",
        target={
            "repository": target.repository,
            "ref": target.ref,
            "pull_request_number": target.pull_request,
        },
        expected={"ref": target.ref, "ref_sha": target.parent},
        requested={
            "ref": target.ref,
            "sha": subject.target_sha,
            "expected_head_sha": target.parent,
            "pull_request_number": target.pull_request,
            "force": False,
        },
        expected_postcondition={
            "ref": target.ref,
            "ref_sha": subject.target_sha,
            "pull_request_number": target.pull_request,
            "pull_request_head_sha": subject.target_sha,
            "state": "open",
            "merged": False,
            "base_ref": target.default_branch,
        },
    )
    connector = _exact_carrier_ref_connector(plan, read_repository=read_repository, token=token)
    entered = False

    def invoke() -> None:
        nonlocal entered
        entered = True
        connector()

    def qualify() -> CarrierQualification:
        if completed():
            return "COMPLETE"
        if entered:
            return "UNKNOWN"
        return "ELIGIBLE" if requalify() == approved else "BLOCKED"

    return _consume_carrier_once(qualify, invoke)
