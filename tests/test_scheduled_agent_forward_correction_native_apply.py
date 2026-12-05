"""Test First for an in-process native approved Application Carrier, without an artifact."""

import contextlib
import importlib
import json
import sys
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.request import Request

import pytest

from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_carrier as carrier
from investment_strategy.scheduled_agent_forward_correction_human import (
    ProspectiveApprovalSubject,
    ReservedProspectiveApproval,
    SameAccountReviewAttestation,
    prospective_decision_ref,
)
from investment_strategy.scheduled_agent_forward_correction_source import (
    AcceptedAudit,
    CurrentCorrectionTarget,
    IndependentManifestReview,
    ProspectiveManifest,
)

_TOKEN = "fixture-token"  # noqa: S105 - in-memory port only


def _subject() -> ProspectiveApprovalSubject:
    parent, default, normalization, authored = (digit * 40 for digit in "abcd")
    target = CurrentCorrectionTarget(
        repository="example/project",
        owner_login="example",
        owner_id=41,
        issue=90,
        change="sample",
        role="executor",
        route="implement-change",
        pull_request=92,
        ref="refs/heads/agent/sample",
        parent=parent,
        default_revision=default,
        default_branch="main",
    )
    manifest = ProspectiveManifest(
        repository=target.repository,
        issue=target.issue,
        change=target.change,
        pull_request=target.pull_request,
        ref=target.ref,
        parent=parent,
        default_revision=default,
        import_tree="e" * 40,
        target_tree="f" * 40,
        path="tests/test_sample.py",
        preimage="1" * 40,
        postimage="2" * 40,
        message="test: verify prospective correction",
    )
    return ProspectiveApprovalSubject(
        target=target,
        audit=AcceptedAudit(
            request_comment_id=18,
            accepted_sha256="9" * 64,
            issue=target.issue,
            change=target.change,
            created_at="2026-11-30T00:50:00Z",
            role=target.role,
            action=target.route,
            original_git_message="test: earlier save",
            files=manifest.files,
        ),
        review=IndependentManifestReview(
            review_id=25,
            reviewed_revision=parent,
            manifest=manifest,
            submitted_at="2026-11-30T00:55:00Z",
        ),
        normalization_sha=normalization,
        target_sha=authored,
        same_account_review=SameAccountReviewAttestation(
            review_node_id="PRR_exact_fixture",
            review_body_sha256="5" * 64,
            separate_context_sha256="6" * 64,
        ),
    )


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "lost",
        "unchanged",
        "changed-source",
        "unverified",
        "already-complete",
        "invalid-objects",
    ],
)
def test_exact_approved_in_process_consume(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    subject = _subject()
    approved = ReservedProspectiveApproval(
        subject,
        prospective_decision_ref(subject),
        10,
        11,
        "2026-11-30T01:00:00Z",
        "2026-11-30T01:05:00Z",
    )
    target, manifest = subject.target, subject.review.manifest
    ref = subject.target_sha if case == "already-complete" else target.parent
    writes: list[dict[str, object]] = []
    observed = materialization.MaterializationProof(
        "COMPLETE",
        target=materialization.ValidationResourceTarget(
            target.repository,
            subject.target_sha,
            "fixture",
            target.pull_request,
            target.change,
            True,
            target.ref.removeprefix("refs/heads/"),
        ),
        witness=materialization.MaterializationWitness(
            subject.target_sha,
            tuple((file.path, file.blob_sha) for file in manifest.files),
            materialization.MaterializationRevisions(
                target.default_revision,
                target.parent,
                subject.normalization_sha,
                target.default_revision,
            ),
        ),
    )

    def verify(*_args: object, **kw: object) -> None:
        assert kw["normalization_revision"] == subject.normalization_sha
        assert kw["authored_revision"] == subject.target_sha
        if case == "invalid-objects":
            raise RuntimeError("nested normalization is impure")

    monkeypatch.setattr(materialization, "_proof_forward_correction_objects", verify, raising=False)

    class Transport:
        def open(self, request: Request, *, timeout: int) -> BytesIO:
            nonlocal ref
            assert isinstance(request.data, bytes)
            doc = json.loads(request.data)["variables"]["input"]
            writes.append(doc)
            assert doc["refUpdates"] == [
                {
                    "name": target.ref,
                    "beforeOid": target.parent,
                    "afterOid": subject.target_sha,
                    "force": False,
                }
            ]
            if case != "unchanged":
                ref = subject.target_sha
            if case == "lost":
                raise TimeoutError()
            return BytesIO(
                json.dumps(
                    {"data": {"updateRefs": {"clientMutationId": doc["clientMutationId"]}}}
                ).encode()
            )

    monkeypatch.setattr(carrier, "build_opener", lambda _handler: Transport())
    monkeypatch.setattr(
        carrier,
        "parse_qualified_carrier_document",
        lambda _: pytest.fail("in-process release must not manufacture an artifact envelope"),
    )
    module = "investment_strategy.scheduled_agent_forward_correction_native_apply"
    try:
        apply = importlib.import_module(module).apply_approved_forward_correction
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        apply = None
    actual = "unproved"
    if apply is not None:
        with contextlib.suppress(RuntimeError):
            actual = apply(
                approved,
                token=_TOKEN,
                read_repository=lambda _: {
                    "node_id": "R_fixture",
                    "full_name": target.repository,
                    "default_branch": target.default_branch,
                },
                requalify=lambda: (
                    replace(approved, label_event_id=12) if case == "changed-source" else approved
                ),
                observe=lambda: (
                    observed if ref == subject.target_sha and case != "unverified" else None
                ),
            )
    assert actual == {
        "success": "executed-complete",
        "lost": "reconciled-complete",
        "already-complete": "already-complete",
    }.get(case, "unproved")
    assert len(writes) == int(case in {"success", "lost", "unchanged", "unverified"})


def test_real_application_label_entry_reaches_only_bound_forward_carrier(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from investment_strategy import scheduled_agent_application_bridge as bridge

    target = _subject().target
    event = {
        "action": "labeled",
        "label": {"name": "human:approved"},
        "issue": {"number": target.issue},
    }
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", target.default_revision)
    monkeypatch.setenv("GITHUB_REPOSITORY", target.repository)
    monkeypatch.setenv("GITHUB_TOKEN", _TOKEN)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "application",
            "--event-path",
            str(path),
            "--revision",
            target.default_revision,
            "--default-branch",
            target.default_branch,
        ],
    )
    calls: list[object] = []

    def consume(received: object, **kwargs: object) -> int:
        calls.append((received, kwargs))
        return 0

    monkeypatch.setattr(bridge, "_apply_native_reserved_forward_correction", consume, raising=False)
    monkeypatch.setattr(
        bridge,
        "parse_application_request",
        lambda *_: pytest.fail("never replay old requests"),
    )
    assert bridge._main_unprotected(bridge.ApplicationExceptionContext()) == 0
    assert calls == [
        (
            event,
            {
                "repository": target.repository,
                "token": _TOKEN,
                "current_revision": target.default_revision,
                "default_branch": target.default_branch,
            },
        )
    ]
