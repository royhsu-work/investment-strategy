"""One immutable affirmative qualification decision for current formal consequences.

This module is deliberately a small pure decision boundary. It reconstructs only
the repository-owned formal result and Issue lifecycle evidence needed to decide
whether the current route, or one pending derived consequence, is qualified. It
owns no workflow state, cursor, registry, or carrier.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal, cast

from investment_strategy.scheduled_agent_action_model import (
    Action,
    ResultKind,
    TypedResult,
    next_action,
    role_for,
)
from investment_strategy.scheduled_agent_carrier import (
    github_original_request_matches,
    github_repository_api_url,
)
from investment_strategy.scheduled_agent_formal_result import (
    _CORRELATION,
    _GITHUB_ACTIONS_BOT,
    _WORKFLOW,
    FormalLifecycleEvent,
    _field,
    _is_github_actions_comment,
    _marker,
    _normalize_action,
    _normalize_result,
    _normalize_role,
    _valid_sha,
    parse_formal_result,
    reviewed_default_revision,
    reviewed_integration_tree,
)
from investment_strategy.scheduled_agent_wire import (
    ApplicationDecisionRecord,
    parse_application_decision,
)
from investment_strategy.workflow_dispatch import ObservationProvenance

if TYPE_CHECKING:
    from investment_strategy.scheduled_agent_application_bridge import RecoveryProofResult

_REVIEW_OPENSPEC = ("reviewer", "review-openspec")
_NATIVE_ISSUE_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")

_LIFECYCLE_EVENTS = frozenset({"commented", "closed", "labeled", "reopened", "unlabeled"})
_ACTION_LABEL_PREFIX = "action:"
_RECOVERY_MARKER = "APPLICATION_RECOVERY"
_RECOVERY_REASON = "partial-first-activation"
_RECOVERY_SOURCE = ("lead", "propose-change")
_RECOVERY_TARGET = ("lead", "resolve-question")
_MERGE_RECOVERY_REASON = "accepted-merge-precondition-rejected"
_MERGE_RECOVERY_ACTIONS = frozenset({"merge-implementation-pr", "merge-archive-pr"})
_EXCEPTION_322_REQUEST_PREFIX = (
    "application:6568245475:322:restore-no-work-idle-discovery:executor:implement-change:ready:"
)


_MARKER_SPEC_PATH = "openspec/specs/scheduled-agent-workflow/spec.md"
_MARKER_REQUIREMENT = b"Entitled saves share exact Git proof without sharing effect authority"
# The full reviewed Requirement and every Scenario, not a title/version check.
_MARKER_REQUIREMENT_SHA256 = "92b04fa1902a1419a950d1429df20f01d8b9d598816870d3e002da4e023c5b80"
_MARKER_RECOVERY_REQUIREMENT = (
    b"Ungranted normalized marker plan recovery preserves the accepted effect"
)
_MARKER_RECOVERY_SHA256 = "4257f9de480c58839eca16d84455e735b0165445da224471545fdf77d7dfe2bf"

# These exact normative bodies affect which old review remains applicable;
# they never establish current execution authority.
_FRESH_MARKER_REQUIREMENT = b"Authorized completion marking recovers through current PR delivery"
_FRESH_MARKER_REQUIREMENT_SHA256 = (
    "964ca563499014147a279e988864bda45189456d6feda3221cc440a1f73cfd24"
)

_CANONICAL_SPEC = re.compile(r"openspec/specs/[a-z0-9][a-z0-9-]*/spec\.md")
_REQ_HEADING = re.compile(rb"(?m)^### Requirement: ([^\r\n]+)\n")
_SECTION_HEADING = re.compile(rb"(?m)^## ([^\r\n]+)\n")
_ARCHIVE_DELTA = {b"ADDED Requirements", b"MODIFIED Requirements"}
# Existing protected documents, native execution definition, and authority
# primitives. The implementations consuming them may change in the release.
_PROTECTED_AUTHORITY_PATHS = frozenset(
    {
        "AGENTS.md",
        "src/investment_strategy/human_authority.py",
        "src/investment_strategy/scheduled_agent_action_model.py",
        "src/investment_strategy/scheduled_agent_effect_contract.py",
    }
)


@dataclass(frozen=True, slots=True)
class MarkerContextTree:
    """Complete exact Git tree plus required bodies from already bound native evidence.

    Entry identity uses the native integration proof's order (mode, type, oid)
    and contains only flattened leaves. Projected N has a tree but need not
    have a commit yet; in that case the tree SHA is also its revision field.
    """

    revision: str
    tree_sha: str
    entries: Mapping[str, tuple[str, str, str]]
    bodies: Mapping[str, bytes]


def _git_object_oid(kind: bytes, body: bytes) -> str:
    return hashlib.sha1(  # noqa: S324 - exact repository Git object identity, not a security hash
        kind + f" {len(body)}\0".encode("ascii") + body
    ).hexdigest()


def _marker_tree_is_complete(snapshot: MarkerContextTree) -> bool:
    if not _valid_sha(snapshot.revision) or not _valid_sha(snapshot.tree_sha):
        return False
    leaves: dict[str, list[tuple[bytes, bytes]]] = {"": []}
    for path, (mode, kind, oid) in snapshot.entries.items():
        parts = path.split("/")
        if (
            any(part in {"", ".", ".."} or "\0" in part for part in parts)
            or not _valid_sha(oid)
            or (mode, kind)
            not in {
                ("100644", "blob"),
                ("100755", "blob"),
                ("120000", "blob"),
                ("160000", "commit"),
            }
        ):
            return False
        directory = "/".join(parts[:-1])
        try:
            name = parts[-1].encode("utf-8")
        except UnicodeError:
            return False
        leaves.setdefault(directory, []).append(
            (name, f"{mode} ".encode("ascii") + name + b"\0" + bytes.fromhex(oid))
        )
        while directory:
            directory = directory.rpartition("/")[0]
            leaves.setdefault(directory, [])
    for directory in sorted(leaves, key=lambda path: path.count("/") + bool(path), reverse=True):
        records = leaves[directory]
        oid = _git_object_oid(b"tree", b"".join(record for _, record in sorted(records)))
        if not directory:
            return oid == snapshot.tree_sha
        parent, _, basename = directory.rpartition("/")
        if directory in snapshot.entries:
            return False  # A leaf and directory cannot share a name.
        try:
            name = basename.encode("utf-8")
        except UnicodeError:
            return False
        leaves[parent].append((name + b"/", b"40000 " + name + b"\0" + bytes.fromhex(oid)))
    return False


def _marker_blob(snapshot: MarkerContextTree, path: str) -> bytes | None:
    body = snapshot.bodies.get(path)
    if body is None or snapshot.entries.get(path) != (
        "100644",
        "blob",
        _git_object_oid(b"blob", body),
    ):
        return None
    return body


def _canonical_marker_bodies(snapshot: MarkerContextTree) -> dict[str, bytes] | None:
    result: dict[str, bytes] = {}
    for path in snapshot.entries:
        if path.startswith("openspec/specs/"):
            body = _marker_blob(snapshot, path)
            if _CANONICAL_SPEC.fullmatch(path) is None or body is None:
                return None
            result[path] = body
    return result if _MARKER_SPEC_PATH in result else None


def _requirement_blocks(body: bytes) -> dict[bytes, bytes] | None:
    headings = list(_REQ_HEADING.finditer(body))
    if not headings or body[: headings[0].start()].strip():
        return None
    blocks = {}
    for index, heading in enumerate(headings):
        name = heading[1]
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        block = body[heading.end() : end].rstrip(b"\n")
        if (
            name != b" ".join(name.split())
            or name in blocks
            or not block.strip()
            or re.search(rb"(?m)^#{1,3}(?: |$)", block) is not None
        ):
            return None
        blocks[name] = block
    return blocks


def _canonical_sections(body: bytes) -> tuple[bytes, dict[bytes, bytes]] | None:
    headings = list(_SECTION_HEADING.finditer(body))
    if (
        b"\r" in body
        or len(headings) != 2
        or [heading[1] for heading in headings] != [b"Purpose", b"Requirements"]
        or re.fullmatch(rb"# [^\n]+\n\n", body[: headings[0].start()]) is None
    ):
        return None
    purpose = body[: headings[1].start()].rstrip(b"\n")
    if not body[headings[0].end() : headings[1].start()].strip():
        return None
    requirements = _requirement_blocks(body[headings[1].end() :])
    return None if requirements is None else (purpose, requirements)


def _has_exact_marker_rule(requirements: Mapping[bytes, bytes]) -> bool:
    block = requirements.get(_MARKER_REQUIREMENT)
    if block is None:
        return False
    exact = b"### Requirement: " + _MARKER_REQUIREMENT + b"\n" + block + b"\n"
    return hashlib.sha256(exact).hexdigest() == _MARKER_REQUIREMENT_SHA256


def _exact_marker_recovery_addition(
    prior: tuple[bytes, dict[bytes, bytes]],
    observed: tuple[bytes, dict[bytes, bytes]],
) -> bool:
    """The exact released recovery amendment, not permission for new marker ingress."""
    previous, current = prior[1], observed[1]
    addition = current.get(_MARKER_RECOVERY_REQUIREMENT)
    if (
        prior[0] != observed[0]
        or addition is None
        or _MARKER_RECOVERY_REQUIREMENT in previous
        or not _has_exact_marker_rule(current)
        or hashlib.sha256(
            b"### Requirement: " + _MARKER_RECOVERY_REQUIREMENT + b"\n" + addition
        ).hexdigest()
        != _MARKER_RECOVERY_SHA256
    ):
        return False
    removed = {_MARKER_RECOVERY_REQUIREMENT}
    if _MARKER_REQUIREMENT not in previous:
        removed.add(_MARKER_REQUIREMENT)
    return previous == {name: body for name, body in current.items() if name not in removed}


def _exact_fresh_marker_correction_context(
    prior: tuple[bytes, dict[bytes, bytes]],
    observed: tuple[bytes, dict[bytes, bytes]],
) -> bool:
    """Permit only approved #544/#547 changes to an already reviewed task scope."""
    previous, current = prior[1], observed[1]
    fresh = current.get(_FRESH_MARKER_REQUIREMENT)
    if (
        prior[0] != observed[0]
        or fresh is None
        or _MARKER_RECOVERY_REQUIREMENT in current
        or not _has_exact_marker_rule(current)
        or hashlib.sha256(
            b"### Requirement: " + _FRESH_MARKER_REQUIREMENT + b"\n" + fresh
        ).hexdigest()
        != _FRESH_MARKER_REQUIREMENT_SHA256
    ):
        return False
    previous_legacy = previous.get(_MARKER_RECOVERY_REQUIREMENT)
    if previous_legacy is not None and (
        _MARKER_REQUIREMENT not in previous
        or _FRESH_MARKER_REQUIREMENT in previous
        or hashlib.sha256(
            b"### Requirement: " + _MARKER_RECOVERY_REQUIREMENT + b"\n" + previous_legacy
        ).hexdigest()
        != _MARKER_RECOVERY_SHA256
    ):
        return False
    permitted_additions = {_MARKER_REQUIREMENT, _FRESH_MARKER_REQUIREMENT} - previous.keys()
    # No unrelated Requirement can disappear, move capability, or drift.
    return {
        name: body for name, body in previous.items() if name != _MARKER_RECOVERY_REQUIREMENT
    } == {name: body for name, body in current.items() if name not in permitted_additions}


def project_marker_archive(
    normalized: MarkerContextTree, *, change: str
) -> dict[str, bytes] | None:
    """Compute only the archive's canonical body projection; write nothing.

    This narrow existing-capability ADDED/MODIFIED proof is calibrated against
    pinned OpenSpec archive mechanics. No other delta shapes receive the
    marker exception or affect the later archive owner's validation.
    """

    if (
        re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None
        or change in {"archive", "unset"}
        or not _marker_tree_is_complete(normalized)
    ):
        return None
    canonical = _canonical_marker_bodies(normalized)
    return None if canonical is None else _project_marker_archive(normalized, change, canonical)


def _project_marker_archive(
    normalized: MarkerContextTree,
    change: str,
    canonical: Mapping[str, bytes],
    *,
    fresh_marker_correction: bool = False,
) -> dict[str, bytes] | None:
    marker_context = _canonical_sections(canonical[_MARKER_SPEC_PATH])
    if marker_context is None or not _has_exact_marker_rule(marker_context[1]):
        return None
    prefix = f"openspec/changes/{change}/specs/"
    archive = dict(canonical)
    for path in normalized.entries:
        if not path.startswith(prefix):
            continue
        target = "openspec/specs/" + path.removeprefix(prefix)
        raw = _marker_blob(normalized, path)
        if target not in canonical or raw is None or b"\r" in raw:
            return None
        prior = _canonical_sections(canonical[target])
        sections = list(_SECTION_HEADING.finditer(raw))
        if (
            prior is None
            or not sections
            or raw[: sections[0].start()].strip()
            or len(sections) != len({heading[1] for heading in sections})
            or not {heading[1] for heading in sections} <= _ARCHIVE_DELTA
        ):
            return None
        expected = dict(prior[1])
        applied: set[bytes] = set()
        for index, section in enumerate(sections):
            end = sections[index + 1].start() if index + 1 < len(sections) else len(raw)
            blocks = _requirement_blocks(raw[section.end() : end])
            if blocks is None:
                return None
            for name, block in blocks.items():
                if (
                    name == _MARKER_REQUIREMENT
                    or name in applied
                    or (
                        fresh_marker_correction
                        and target == _MARKER_SPEC_PATH
                        and name in {_FRESH_MARKER_REQUIREMENT, _MARKER_RECOVERY_REQUIREMENT}
                    )
                ):
                    return None
                applied.add(name)
                if section[1] == b"MODIFIED Requirements":
                    if name not in prior[1]:
                        return None
                elif name in prior[1] and prior[1][name] != block:
                    return (
                        None  # The pinned CLI only tolerates an exact idempotent ADDED collision.
                    )
                expected[name] = block
        if expected != prior[1]:
            archive[target] = (
                prior[0]
                + b"\n\n## Requirements\n\n"
                + b"\n\n".join(
                    b"### Requirement: " + name + b"\n" + block for name, block in expected.items()
                )
                + b"\n"
            )
    return archive


def marker_default_context_applies(
    *,
    change: str,
    approved_scope: tuple[str, ...],
    historical_default: MarkerContextTree,
    actual_default: MarkerContextTree,
    reviewed: MarkerContextTree,
    head: MarkerContextTree,
    normalized: MarkerContextTree,
    historical_default_is_ancestor: bool,
    allow_marker_recovery: bool = False,
    fresh_marker_correction: bool = False,
) -> bool:
    """Prove only that old approved slice semantics apply to this marker write.

    Caller must first bind the original attributed independent PASS, A/S,
    Issue/Change, source scope and dependencies, observe D as the actual
    current default ref with native A→D ancestry, bind live H and prove N,
    and supply the approved active delta bodies for the complete archive projection.
    This function confers no effect authority and never qualifies READY.
    """

    if (
        re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None
        or change in {"archive", "unset"}
        or historical_default_is_ancestor is not True
        or historical_default.revision == actual_default.revision
        or (allow_marker_recovery and fresh_marker_correction)
        or not approved_scope
        or not all(
            _marker_tree_is_complete(snapshot)
            for snapshot in (
                historical_default,
                actual_default,
                reviewed,
                head,
                normalized,
            )
        )
    ):
        return False
    change_prefix = f"openspec/changes/{change}/"
    task_path = change_prefix + "tasks.md"

    old_canonical = _canonical_marker_bodies(historical_default)
    default_canonical = _canonical_marker_bodies(actual_default)
    if (
        old_canonical is None
        or default_canonical is None
        or old_canonical.keys() != default_canonical.keys()
        or _canonical_marker_bodies(reviewed) != old_canonical
        or _canonical_marker_bodies(head) != old_canonical
        or _canonical_marker_bodies(normalized) != default_canonical
        or any(
            body != default_canonical[path]
            for path, body in old_canonical.items()
            if path != _MARKER_SPEC_PATH
        )
    ):
        return False

    old = old_canonical[_MARKER_SPEC_PATH]
    new = default_canonical[_MARKER_SPEC_PATH]
    parsed_old = _canonical_sections(old)
    parsed_new = _canonical_sections(new)
    if parsed_old is None or parsed_new is None:
        return False
    if fresh_marker_correction:
        if not _exact_fresh_marker_correction_context(parsed_old, parsed_new):
            return False
    elif allow_marker_recovery:
        if not _exact_marker_recovery_addition(parsed_old, parsed_new):
            return False
    elif (
        _MARKER_REQUIREMENT in parsed_old[1]
        or not _has_exact_marker_rule(parsed_new[1])
        or not new.startswith(
            old.rstrip(b"\n") + b"\n\n### Requirement: " + _MARKER_REQUIREMENT + b"\n"
        )
        or parsed_old[0] != parsed_new[0]
        or parsed_old[1]
        != {name: block for name, block in parsed_new[1].items() if name != _MARKER_REQUIREMENT}
    ):
        return False

    def protected(snapshot: MarkerContextTree) -> dict[str, tuple[str, str, str]]:
        return {
            path: identity
            for path, identity in snapshot.entries.items()
            if path in _PROTECTED_AUTHORITY_PATHS
            or path.startswith((".github/", "agents/"))
            or (
                path.startswith("openspec/")
                and not path.startswith(
                    ("openspec/specs/", change_prefix, "openspec/changes/archive/")
                )
            )
        }

    protected_at_review = protected(historical_default)
    if not protected_at_review or any(
        protected(snapshot) != protected_at_review
        for snapshot in (actual_default, reviewed, head, normalized)
    ):
        return False

    def change_entries(snapshot: MarkerContextTree) -> dict[str, tuple[str, str, str]]:
        return {
            path: identity
            for path, identity in snapshot.entries.items()
            if path.startswith(change_prefix) and path != task_path
        }

    approved_change = change_entries(reviewed)
    if (
        not {change_prefix + "proposal.md", change_prefix + "design.md"} <= approved_change.keys()
        or any(identity[:2] != ("100644", "blob") for identity in approved_change.values())
        or change_entries(head) != approved_change
        or change_entries(normalized) != approved_change
    ):
        return False

    approved_tasks = _marker_blob(reviewed, task_path)
    live_tasks = _marker_blob(head, task_path)
    if (
        approved_tasks is None
        or live_tasks is None
        or live_tasks != _marker_blob(normalized, task_path)
    ):
        return False
    # Reuse the existing task contract rather than adding a second task parser.
    # Import locally because validation resources already import the formal
    # qualifier through the Runtime.
    from investment_strategy.scheduled_agent_validation_resource import (  # noqa: PLC0415
        _first_incomplete_slice_task_ids,
        _task_marker_delta,
        _task_slices,
    )

    try:
        approved_text = approved_tasks.decode("utf-8")
        live_text = live_tasks.decode("utf-8")
    except UnicodeError:
        return False
    delta = _task_marker_delta(approved_text, live_text)
    scope_is_approved = (
        any(
            tuple(task_id for task_id, _ in group) == approved_scope
            for group in _task_slices(live_text) or ()
        )
        if fresh_marker_correction
        else _first_incomplete_slice_task_ids(live_text) == approved_scope
    )
    return (
        (
            approved_tasks == live_tasks
            or delta is not None
            and (fresh_marker_correction or not delta.cleared)
        )
        and scope_is_approved
        and _project_marker_archive(
            normalized,
            change,
            default_canonical,
            fresh_marker_correction=fresh_marker_correction,
        )
        is not None
    )


@dataclass(frozen=True, slots=True)
class IssueLifecycleEvent:
    """One relevant event from the GitHub Issue timeline."""

    event_id: int | None
    event: str | None
    label: str | None
    created_at: str | None
    valid: bool
    actor: str | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class AdministrativeRecoveryEvent:
    """One repository-Actions repair of a stranded first formal activation."""

    comment_id: int | None
    issue_number: int | None
    change: str | None
    source: tuple[str, str] | None
    target: tuple[str, str] | None
    default_branch_revision: str | None
    failed_authorization_revision: str | None
    request_comment_id: int | None
    reason: str | None
    valid: bool
    accepted_decision_sha256: str | None = None
    failure_evidence_sha256: str | None = None
    pr_number: int | None = None
    pr_head_sha: str | None = None


@dataclass(frozen=True, slots=True)
class UnroutedOpenSpecReviewObservation:
    """Application-owned native observations; never a formal event or a write grant.

    The producer has already read the positive Formal source object, qualified
    the exact accepted successor no-call chain, and reobserved live H/D. This
    input is ephemeral, not a persisted lifecycle event or caller assertion
    that some comment can simply be ignored.
    """

    repository: str
    formal_comment_id: int
    formal_body_sha256: str
    accepted_decision_sha256: str
    application_correlation: str
    current_head: str
    current_revision: str
    successor_proof: RecoveryProofResult


@dataclass(frozen=True, slots=True)
class HistoricalArchiveSettlement:
    """Invocation-local proof of the bounded accepted-owner settlement."""

    issue_number: int
    change: str
    current_revision: str
    owner_request_id: int | None = None
    owner_authorization_revision: str | None = None
    archive_head: str | None = None
    route_event_ids: tuple[int, ...] = ()
    result_comment_ids: tuple[int, ...] = ()
    routing_marker_created_at: str | None = None


@dataclass(frozen=True, slots=True)
class QualificationInput:
    """The complete immutable evidence set consumed by one qualification."""

    issue_number: int
    change: str
    state: str
    current_routing: tuple[str, str] | None
    expected_routing: tuple[str, str] | None
    expected_terminal: bool
    source_routing: tuple[str, str] | None
    expected_result_kind: str | None
    expected_application_correlation: str | None
    current_revision: str | None
    mode: Literal["current", "pending"]
    events: tuple[FormalLifecycleEvent, ...]
    recovery_events: tuple[AdministrativeRecoveryEvent, ...]
    lifecycle_events: tuple[IssueLifecycleEvent, ...]
    authorization_ancestry: tuple[tuple[str, str], ...] = ()
    allow_successor_frontier: bool = False
    one_time_human_handoff: bool = False
    initial_source_admission: IssueLifecycleEvent | None = None
    # A scoped, read-only view of already observed routing. Never a write
    # grant, inferred API attribution, or replacement for native no-call proof.
    _settled_openspec_review_nontransitions: tuple[
        tuple[FormalLifecycleEvent, FormalLifecycleEvent], ...
    ] = ()
    # Only the authenticated builder may bind this view. The historical
    # events tuple stays complete for other evidence consumers.
    _unrouted_openspec_reviews: tuple[
        tuple[FormalLifecycleEvent, UnroutedOpenSpecReviewObservation], ...
    ] = ()
    historical_archive: HistoricalArchiveSettlement | None = None


@dataclass(frozen=True, slots=True)
class QualificationDecision:
    """The only formal consequence decision exposed to consumers."""

    provenance: ObservationProvenance
    reason: str
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent | None = None
    # Only bound receipts omitted from a successfully qualified routing fold.
    historical_unrouted_openspec_reviews: tuple[UnroutedOpenSpecReviewObservation, ...] = ()

    @property
    def historical_unrouted_openspec_review(self) -> UnroutedOpenSpecReviewObservation | None:
        return next(iter(reversed(self.historical_unrouted_openspec_reviews)), None)

    @property
    def qualified(self) -> bool:
        return self.provenance is ObservationProvenance.QUALIFIED


@dataclass(frozen=True, slots=True)
class CurrentFrontier:
    """The repository-derived owner of the currently routed frontier.

    This is only a view of the existing formal qualification decision.  It is
    deliberately not persisted and does not introduce an occurrence counter
    or another workflow state.  ``event`` is the latest qualified formal
    consequence (or administrative recovery); a pre-activation frontier has
    no predecessor event.
    """

    issue_number: int
    change: str
    current_routing: tuple[str, str] | None
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent | None
    decision: QualificationDecision
    occurrence_anchor: IssueLifecycleEvent | None = None


def _positive_decimal(value: str | None) -> int | None:
    if value is None or not value.isdigit() or value.startswith("0"):
        return None
    parsed = int(value)
    return parsed if parsed > 0 else None


def _recovery_event_from_payload(
    payload: Mapping[str, object],
    *,
    current_revision: str | None,
) -> AdministrativeRecoveryEvent | None:
    body = payload.get("body")
    if not isinstance(body, str) or _marker(body) != _RECOVERY_MARKER:
        return None
    if not _is_github_actions_comment(payload):
        return AdministrativeRecoveryEvent(
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            False,
        )

    raw_workflow = _field(body, "Workflow")
    workflow_match = None if raw_workflow is None else _WORKFLOW.fullmatch(raw_workflow)
    issue_number = None if workflow_match is None else int(workflow_match.group(1))
    change = _field(body, "Change")
    source_role, source_action = _normalize_action(_field(body, "Source"))
    target_role, target_action = _normalize_action(_field(body, "Target"))
    source = None if source_role is None or source_action is None else (source_role, source_action)
    target = None if target_role is None or target_action is None else (target_role, target_action)
    default_branch_revision = _field(body, "Default-Branch-Revision")
    failed_authorization_revision = _field(body, "Failed-Authorization-Revision")
    request_comment_id = _positive_decimal(_field(body, "Request-Comment-ID"))
    reason = _field(body, "Reason")
    accepted_sha = _field(body, "Accepted-Decision-SHA256")
    failure_sha = _field(body, "Failure-Evidence-SHA256")
    pr_number = _positive_decimal(_field(body, "PR-Number"))
    pr_head = _field(body, "PR-Head-SHA")
    comment_id = payload.get("id")
    valid_comment_id = (
        isinstance(comment_id, int) and not isinstance(comment_id, bool) and comment_id > 0
    )
    merge_recovery = (
        source is not None
        and source[0] == "executor"
        and source[1] in _MERGE_RECOVERY_ACTIONS
        and reason == _MERGE_RECOVERY_REASON
    )
    expected_merge_target = None
    if merge_recovery and source is not None:
        successor = next_action(Action(source[1]), TypedResult(ResultKind.LIFECYCLE_VIOLATION))
        expected_merge_target = (
            None if successor is None else (role_for(successor).value, successor.value)
        )
    valid = (
        valid_comment_id
        and issue_number is not None
        and change not in {None, "", "unset"}
        and (
            (
                source == _RECOVERY_SOURCE
                and target == _RECOVERY_TARGET
                and reason == _RECOVERY_REASON
            )
            or (
                merge_recovery
                and target == expected_merge_target
                and isinstance(accepted_sha, str)
                and re.fullmatch(r"[0-9a-f]{64}", accepted_sha) is not None
                and isinstance(failure_sha, str)
                and re.fullmatch(r"[0-9a-f]{64}", failure_sha) is not None
                and pr_number is not None
                and _valid_sha(pr_head)
            )
        )
        and _valid_sha(default_branch_revision)
        and _valid_sha(failed_authorization_revision)
        and request_comment_id is not None
        and current_revision is not None
    )
    return AdministrativeRecoveryEvent(
        comment_id=cast(int | None, comment_id) if valid_comment_id else None,
        issue_number=issue_number,
        change=change,
        source=source,
        target=target,
        default_branch_revision=(
            default_branch_revision if _valid_sha(default_branch_revision) else None
        ),
        failed_authorization_revision=(
            failed_authorization_revision if _valid_sha(failed_authorization_revision) else None
        ),
        request_comment_id=request_comment_id,
        reason=reason,
        valid=valid,
        accepted_decision_sha256=accepted_sha if merge_recovery else None,
        failure_evidence_sha256=failure_sha if merge_recovery else None,
        pr_number=pr_number if merge_recovery else None,
        pr_head_sha=pr_head if merge_recovery and _valid_sha(pr_head) else None,
    )


def _accepted_merge_recovery_link_is_bound(
    recovery: AdministrativeRecoveryEvent,
    comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[IssueLifecycleEvent, ...],
) -> bool:
    """Bind an application repair to the preceding immutable ACCEPTED MERGED intent."""

    if (
        recovery.reason != _MERGE_RECOVERY_REASON
        or recovery.source is None
        or recovery.accepted_decision_sha256 is None
        or recovery.request_comment_id is None
    ):
        return False
    matches = []
    for comment in comments:
        body = comment.get("body")
        if (
            not isinstance(body, str)
            or _marker(body) != "APPLICATION_DECISION"
            or not _is_github_actions_comment(comment)
            or hashlib.sha256(body.encode("utf-8")).hexdigest() != recovery.accepted_decision_sha256
            or _field(body, "Disposition") != "ACCEPTED"
            or _field(body, "Result-Kind") != "merged"
            or _field(body, "Issue") != str(recovery.issue_number)
            or _field(body, "Role") != recovery.source[0]
            or _field(body, "Action") != recovery.source[1]
            or _field(body, "Change") != recovery.change
            or _field(body, "Request-Comment") != str(recovery.request_comment_id)
        ):
            continue
        decision_id = comment.get("id")
        if not isinstance(decision_id, int) or isinstance(decision_id, bool):
            continue
        decision_order = _comment_order_key(
            AdministrativeRecoveryEvent(
                decision_id, None, None, None, None, None, None, None, None, False
            ),
            lifecycle,
        )
        recovery_order = _comment_order_key(recovery, lifecycle)
        if (
            decision_order is not None
            and recovery_order is not None
            and decision_order < recovery_order
        ):
            matches.append(decision_id)
    return len(matches) == 1


def _event_from_checkpoint(
    payload: Mapping[str, object],
    *,
    current_revision: str | None,
) -> FormalLifecycleEvent | None:
    """Reconstruct a legacy implementation completion from its bound checkpoint."""

    body = payload.get("body")
    if not isinstance(body, str) or _marker(body) != "SLICE_CHECKPOINT":
        return None
    if not _is_github_actions_comment(payload):
        return None
    raw_workflow = _field(body, "Workflow")
    workflow_match = None if raw_workflow is None else _WORKFLOW.fullmatch(raw_workflow)
    issue_number = None if workflow_match is None else int(workflow_match.group(1))
    change = _field(body, "Change")
    role_field = _normalize_role(_field(body, "Role"))
    action_role, action = _normalize_action(_field(body, "Action"))
    role = role_field if role_field is not None else action_role
    revision = _field(body, "Revision")
    correlation = _field(body, "Application-Correlation")
    parsed_correlation = None if correlation is None else _CORRELATION.fullmatch(correlation)
    comment_id = payload.get("id")
    valid_comment_id = (
        isinstance(comment_id, int) and not isinstance(comment_id, bool) and comment_id > 0
    )
    default_branch_revision = None if parsed_correlation is None else parsed_correlation.group(7)
    result = None if parsed_correlation is None else _normalize_result(parsed_correlation.group(6))
    successor: tuple[str, str] | None = None
    terminal = False
    transition_valid = False
    if action is not None and result is not None:
        try:
            model_action = Action(action)
            if role != role_for(model_action).value:
                raise ValueError
            expected_successor_action = next_action(model_action, TypedResult(result))
            terminal = expected_successor_action is None
            successor = (
                None
                if expected_successor_action is None
                else (
                    role_for(expected_successor_action).value,
                    expected_successor_action.value,
                )
            )
            transition_valid = True
        except (TypeError, ValueError):
            transition_valid = False
    valid = (
        valid_comment_id
        and issue_number is not None
        and change is not None
        and action == Action.IMPLEMENT_CHANGE.value
        and role == role_for(Action.IMPLEMENT_CHANGE).value
        and result
        in {
            ResultKind.MORE_IMPLEMENTATION_REQUIRED,
            ResultKind.READY,
        }
        and _valid_sha(revision)
        and _valid_sha(default_branch_revision)
        and parsed_correlation is not None
        and parsed_correlation.group(2) == str(issue_number)
        and parsed_correlation.group(3) == change
        and parsed_correlation.group(4) == role
        and parsed_correlation.group(5) == action
        and parsed_correlation.group(7) == revision
        and transition_valid
    )
    return FormalLifecycleEvent(
        comment_id=cast(int | None, comment_id) if valid_comment_id else None,
        issue_number=issue_number,
        change=change,
        role=role,
        action=action,
        result_kind=None if result is None else result.value,
        revision=revision if _valid_sha(revision) else None,
        default_branch_revision=(
            default_branch_revision if _valid_sha(default_branch_revision) else None
        ),
        application_correlation=correlation,
        successor=successor,
        terminal=terminal,
        valid=valid,
    )


def _issue_lifecycle_event_from_payload(
    payload: Mapping[str, object],
) -> IssueLifecycleEvent | None:
    raw_event = payload.get("event")
    if not isinstance(raw_event, str) or not raw_event.strip():
        # A malformed event is evidence of an incomplete history, not an unrelated event.
        return IssueLifecycleEvent(None, None, None, None, False)
    if raw_event not in _LIFECYCLE_EVENTS:
        return None
    raw_id = payload.get("id")
    raw_created_at = payload.get("created_at")
    valid_id = isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0
    valid_created_at = isinstance(raw_created_at, str) and bool(raw_created_at.strip())
    label: str | None = None
    valid = valid_id and valid_created_at
    if raw_event in {"labeled", "unlabeled"}:
        raw_label = payload.get("label")
        label_payload = raw_label if isinstance(raw_label, Mapping) else None
        label_value = None if label_payload is None else label_payload.get("name")
        label = label_value if isinstance(label_value, str) else None
        # Human approvals and other unrelated labels do not mutate Action
        # routing. Preserve them for their own evidence consumers without
        # poisoning the routing lifecycle's completeness predicate.
        if isinstance(label, str) and not label.startswith(_ACTION_LABEL_PREFIX):
            return None
        valid = (
            valid
            and label is not None
            and label.startswith(_ACTION_LABEL_PREFIX)
            and len(label) > len(_ACTION_LABEL_PREFIX)
        )
        if valid:
            if label is None:
                valid = False
            else:
                try:
                    Action(label[len(_ACTION_LABEL_PREFIX) :])
                except ValueError:
                    valid = False
    actor = payload.get("actor")
    actor_login = actor.get("login") if isinstance(actor, Mapping) else None
    return IssueLifecycleEvent(
        event_id=cast(int | None, raw_id) if valid_id else None,
        event=cast(str | None, raw_event),
        label=label,
        created_at=cast(str | None, raw_created_at) if valid_created_at else None,
        valid=valid,
        actor=actor_login if isinstance(actor_login, str) else None,
    )


def _lifecycle_order_key(event: IssueLifecycleEvent) -> tuple[str, int]:
    return (
        "" if event.created_at is None else event.created_at,
        10**30 if event.event_id is None else event.event_id,
    )


def _formal_order_key(
    event: FormalLifecycleEvent,
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
) -> tuple[str, int]:
    if event.comment_id is not None:
        matching = tuple(
            item
            for item in lifecycle_events
            if item.event == "commented" and item.event_id == event.comment_id
        )
        if len(matching) == 1:
            return _lifecycle_order_key(matching[0])
        return "", event.comment_id
    return "", 10**30


def _recovery_order_key(
    event: AdministrativeRecoveryEvent,
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
) -> tuple[str, int]:
    if event.comment_id is not None:
        matching = tuple(
            item
            for item in lifecycle_events
            if item.event == "commented" and item.event_id == event.comment_id
        )
        if len(matching) == 1:
            return _lifecycle_order_key(matching[0])
        return "", event.comment_id
    return "", 10**30


def _review_target_evidence_is_bound(body: str, default_revision: str | None) -> bool:
    evidence = _field(body, "Evidence")
    if evidence is None:
        return False
    carries_default = "Default-Branch-Revision:" in evidence
    carries_tree = "Integration-Tree:" in evidence
    if carries_default and reviewed_default_revision(body, formal_receipt=True) != default_revision:
        return False
    return not carries_tree or (
        carries_default and reviewed_integration_tree(body, formal_receipt=True) is not None
    )


@dataclass(frozen=True, slots=True)
class _NativeReviewReceipt:
    repository: str
    result_body: str
    result_at: str
    accept_id: int
    accept_body: str
    accept_at: str
    accept: ApplicationDecisionRecord


def _bind_native_review_receipt(
    event: FormalLifecycleEvent,
    comments: tuple[Mapping[str, object], ...],
    lifecycle: tuple[IssueLifecycleEvent, ...],
    repository: str | None,
) -> _NativeReviewReceipt | None:
    """Bind immutable comment bytes and their existing native ACCEPT."""
    corr = _CORRELATION.fullmatch(event.application_correlation or "")
    receipts = tuple(row for row in comments if row.get("id") == event.comment_id)
    if (
        not event.valid
        or corr is None
        or corr[7] != event.default_branch_revision
        or len(receipts) != 1
    ):
        return None
    receipt = receipts[0]
    issue_url = receipt.get("issue_url")
    body = receipt.get("body")
    receipt_order = _comment_order_key(event, lifecycle)
    if not isinstance(issue_url, str) or not isinstance(body, str) or receipt_order is None:
        return None
    if repository is None:
        # Both native API snapshots are already scoped by their caller to one
        # Issue. Recover the root for older callers that did not pass it.
        match = re.fullmatch(
            r"https://api\.github\.com/repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/[1-9][0-9]*",
            issue_url,
        )
        if match is None:
            return None
        repository = match[1]
    if (
        not _is_github_actions_comment(receipt)
        or issue_url != github_repository_api_url(repository, f"issues/{event.issue_number}")
        or receipt.get("created_at") != receipt_order[0]
        or receipt.get("updated_at") != receipt_order[0]
        or not _review_target_evidence_is_bound(body, event.default_branch_revision)
    ):
        return None

    request_id = int(corr[1])
    decisions = tuple(
        (row, accept)
        for row in comments
        if _is_github_actions_comment(row)
        and (accept := parse_application_decision(row.get("body"))) is not None
        and accept.request_comment_id == request_id
    )
    if len(decisions) != 1:
        return None
    row, accepted = decisions[0]
    accept_id = row.get("id")
    accept_body = row.get("body")
    accept_at = row.get("created_at")
    if (
        accepted.disposition != "ACCEPTED"
        or (
            accepted.issue_number,
            accepted.change,
            accepted.role,
            accepted.action,
            accepted.result_kind,
        )
        != (event.issue_number, event.change, event.role, event.action, event.result_kind)
        or accepted.authorization_revision != event.default_branch_revision
        or row.get("issue_url") != issue_url
        or not isinstance(accept_body, str)
        or not isinstance(accept_id, int)
        or isinstance(accept_id, bool)
        or accept_id <= 0
        or not isinstance(accept_at, str)
        or row.get("updated_at") != accept_at
        or accept_at >= receipt_order[0]
    ):
        return None
    return _NativeReviewReceipt(
        repository, body, receipt_order[0], accept_id, accept_body, accept_at, accepted
    )


def _bind_unrouted_openspec_review(
    observation: UnroutedOpenSpecReviewObservation,
    comments: tuple[Mapping[str, object], ...],
    events: tuple[FormalLifecycleEvent, ...],
    lifecycle: tuple[IssueLifecycleEvent, ...],
    *,
    issue_number: int,
    change: str,
    current_revision: str | None,
) -> tuple[FormalLifecycleEvent, UnroutedOpenSpecReviewObservation] | None:
    # Application imports this module. Import its proof types only at this
    # explicit consumer boundary, never call the recovery producer here.
    from investment_strategy.scheduled_agent_application_bridge import (
        CompleteNeverCalledWitness,
        RecoveryProofResult,
    )

    proof = observation.successor_proof
    correlation = _CORRELATION.fullmatch(observation.application_correlation)
    if (
        not isinstance(proof, RecoveryProofResult)
        or (proof.disposition, proof.obligation, proof.remaining_obligation, proof.frontier_index)
        != ("NOT_APPLIED", "SUCCESSOR", "SUCCESSOR", 1)
        or not isinstance(proof.witness, CompleteNeverCalledWitness)
        or proof.witness.target_index != 1
        or not proof.witness.artifact_chain
        or proof.witness.accepted_decision_sha256 != observation.accepted_decision_sha256
        or correlation is None
        or correlation[1] != str(proof.witness.request_comment_id)
        or not _valid_sha(observation.current_head)
        or not _valid_sha(observation.current_revision)
        or observation.current_revision != current_revision
    ):
        return None
    matching = tuple(
        event
        for event in events
        if event.application_correlation == observation.application_correlation
    )
    if len(matching) != 1:
        return None
    event = matching[0]
    if (
        not event.valid
        or event.comment_id != observation.formal_comment_id
        or (event.issue_number, event.change, event.role, event.action)
        != (issue_number, change, *_REVIEW_OPENSPEC)
        or event.result_kind not in {"pass", "findings"}
        or event.terminal
        or event.successor in (None, _REVIEW_OPENSPEC)
        or correlation[7] != event.default_branch_revision
        or (event.revision, event.default_branch_revision)
        == (observation.current_head, current_revision)
    ):
        return None
    receipt = _bind_native_review_receipt(event, comments, lifecycle, observation.repository)
    if (
        receipt is None
        or hashlib.sha256(receipt.result_body.encode()).hexdigest()
        != observation.formal_body_sha256
        or hashlib.sha256(receipt.accept_body.encode()).hexdigest()
        != observation.accepted_decision_sha256
    ):
        return None
    return event, observation


def bind_unrouted_openspec_review(
    qualification: QualificationInput,
    observation: UnroutedOpenSpecReviewObservation,
    comments: tuple[Mapping[str, object], ...],
) -> QualificationInput:
    """Bind the exact observed disposition without dropping the historical events."""
    bound = _bind_unrouted_openspec_review(
        observation,
        comments,
        qualification.events,
        qualification.lifecycle_events,
        issue_number=qualification.issue_number,
        change=qualification.change,
        current_revision=qualification.current_revision,
    )
    if bound is None or any(
        item[0] == bound[0] for item in qualification._unrouted_openspec_reviews
    ):
        return qualification
    return replace(
        qualification, _unrouted_openspec_reviews=(*qualification._unrouted_openspec_reviews, bound)
    )


def build_qualification_input(
    *,
    issue_number: int,
    change: str,
    state: str,
    current_routing: tuple[str, str] | None,
    comments: Iterable[Mapping[str, object]],
    current_revision: str | None,
    mode: Literal["current", "pending"] = "current",
    expected_routing: tuple[str, str] | None = None,
    expected_terminal: bool = False,
    source_routing: tuple[str, str] | None = None,
    expected_result_kind: str | None = None,
    expected_application_correlation: str | None = None,
    lifecycle_events: Iterable[Mapping[str, object]] = (),
    authorization_ancestry: tuple[tuple[str, str], ...] = (),
    allow_successor_frontier: bool = False,
    original_request: Mapping[str, object] | None = None,
    repository: str | None = None,
    unrouted_openspec_review: UnroutedOpenSpecReviewObservation | None = None,
) -> QualificationInput:
    """Reconstruct one complete current/pending qualification input."""

    lifecycle: list[IssueLifecycleEvent] = []
    for raw_event in lifecycle_events:
        if isinstance(raw_event, Mapping):
            lifecycle_event = _issue_lifecycle_event_from_payload(raw_event)
            if lifecycle_event is not None:
                lifecycle.append(lifecycle_event)
        else:
            lifecycle.append(IssueLifecycleEvent(None, None, None, None, False))
    lifecycle_tuple = tuple(sorted(lifecycle, key=_lifecycle_order_key))

    events: list[FormalLifecycleEvent] = []
    checkpoint_events: list[FormalLifecycleEvent] = []
    recovery_events: list[AdministrativeRecoveryEvent] = []
    human_handoffs = 0
    comment_snapshot = tuple(comments)
    for comment in comment_snapshot:
        actor = comment.get("user")
        if (
            comment.get("id") == 6569195457
            and isinstance(actor, Mapping)
            and actor.get("login") == "royhsu-work"
            and isinstance(comment.get("body"), str)
            and "一次性 Lead 接管紀錄" in cast(str, comment["body"])
        ):
            human_handoffs += 1
        recovery_event = _recovery_event_from_payload(
            comment,
            current_revision=current_revision,
        )
        if recovery_event is not None:
            recovery_events.append(recovery_event)
            continue
        formal_event = parse_formal_result(comment, current_revision=current_revision)
        if formal_event is not None:
            events.append(formal_event)
            continue
        checkpoint_event = _event_from_checkpoint(comment, current_revision=current_revision)
        if checkpoint_event is not None:
            checkpoint_events.append(checkpoint_event)
    formal_correlations = {
        event.application_correlation
        for event in events
        if event.application_correlation is not None
    }
    events.extend(
        event
        for event in checkpoint_events
        if event.application_correlation not in formal_correlations
    )
    events.sort(key=lambda item: _formal_order_key(item, lifecycle_tuple))
    recovery_events = [
        replace(
            event,
            valid=event.valid
            and _accepted_merge_recovery_link_is_bound(event, comment_snapshot, lifecycle_tuple),
        )
        if event.reason == _MERGE_RECOVERY_REASON
        else event
        for event in recovery_events
    ]
    recovery_events.sort(key=lambda item: _recovery_order_key(item, lifecycle_tuple))
    qualification = QualificationInput(
        issue_number=issue_number,
        change=change,
        state=state,
        current_routing=current_routing,
        expected_routing=expected_routing,
        expected_terminal=expected_terminal,
        source_routing=source_routing,
        expected_result_kind=expected_result_kind,
        expected_application_correlation=expected_application_correlation,
        current_revision=current_revision,
        mode=mode,
        events=tuple(events),
        recovery_events=tuple(recovery_events),
        lifecycle_events=lifecycle_tuple,
        authorization_ancestry=authorization_ancestry,
        allow_successor_frontier=allow_successor_frontier,
        one_time_human_handoff=human_handoffs == 1,
        _settled_openspec_review_nontransitions=(
            _settled_openspec_review_nontransitions(
                tuple(events),
                lifecycle_tuple,
                comment_snapshot,
                repository=repository,
                issue_number=issue_number,
                change=change,
            )
            if not recovery_events
            else ()
        ),
        initial_source_admission=(
            _initial_source_admission(
                tuple(events),
                lifecycle_tuple,
                comment_snapshot,
                original_request=original_request,
                repository=repository,
                authorization_ancestry=authorization_ancestry,
                current_revision=current_revision,
            )
            if change == "unset" and events
            else None
        ),
    )

    if isinstance(unrouted_openspec_review, UnroutedOpenSpecReviewObservation):
        return bind_unrouted_openspec_review(
            qualification, unrouted_openspec_review, comment_snapshot
        )
    return qualification


def _indeterminate(
    reason: str,
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent | None = None,
) -> QualificationDecision:
    return QualificationDecision(
        ObservationProvenance.INDETERMINATE,
        reason,
        event,
    )


def _qualified(
    reason: str,
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent,
) -> QualificationDecision:
    return QualificationDecision(
        ObservationProvenance.QUALIFIED,
        reason,
        event,
    )


def _normalized_kind(value: str | None) -> str | None:
    if value is None:
        return None
    return value.lower().replace("_", "-")


def _comment_order_key(
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent,
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
) -> tuple[str, int] | None:
    if event.comment_id is None:
        return None
    matches = tuple(
        item
        for item in lifecycle_events
        if item.event == "commented" and item.event_id == event.comment_id
    )
    if len(matches) != 1 or not matches[0].valid:
        return None
    return _lifecycle_order_key(matches[0])


def _event_interval(
    event: FormalLifecycleEvent | AdministrativeRecoveryEvent,
    next_event: FormalLifecycleEvent | AdministrativeRecoveryEvent | None,
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
) -> tuple[IssueLifecycleEvent, ...] | None:
    start = _comment_order_key(event, lifecycle_events)
    if start is None:
        return None
    end = None if next_event is None else _comment_order_key(next_event, lifecycle_events)
    if next_event is not None and end is None:
        return None
    return tuple(
        item
        for item in lifecycle_events
        if item.valid
        and _lifecycle_order_key(item) > start
        and (end is None or _lifecycle_order_key(item) < end)
    )


def _interval_binds_successor(
    interval: tuple[IssueLifecycleEvent, ...],
    successor: tuple[str, str] | None,
    terminal: bool,
    *,
    terminal_action: str | None = None,
) -> bool:
    relevant = tuple(
        item for item in interval if item.event in {"closed", "labeled", "reopened", "unlabeled"}
    )
    if terminal:
        closes = tuple(item for item in relevant if item.event == "closed")
        if len(closes) != 1 or any(item.event in {"labeled", "reopened"} for item in relevant):
            return False
        removals = tuple(item for item in relevant if item.event == "unlabeled")
        return not removals or (
            terminal_action is not None
            and len(removals) == 1
            and removals[0].label == f"{_ACTION_LABEL_PREFIX}{terminal_action}"
        )
    if successor is None:
        return False
    # Only action labels change workflow routing.  Human approval and other
    # unrelated labels must not invalidate an independently bound successor.
    relevant = tuple(
        item
        for item in relevant
        if item.event not in {"labeled", "unlabeled"}
        or (item.label is not None and item.label.startswith(_ACTION_LABEL_PREFIX))
    )
    expected_label = f"{_ACTION_LABEL_PREFIX}{successor[1]}"
    label_indexes = tuple(index for index, item in enumerate(relevant) if item.event == "labeled")
    if not label_indexes or any(relevant[index].label != expected_label for index in label_indexes):
        return False
    first_label_index = label_indexes[0]
    if any(item.event != "unlabeled" for item in relevant[:first_label_index]):
        return False

    # An administrative close/reopen that keeps the same action label is also
    # inert: the closed Issue was ineligible, and the current route is still
    # the originally bound successor.  A close+unroute/reopen+restore cycle
    # remains supported.  Any different action, partial cycle, or extra route
    # mutation remains unqualified; no semantic replay is authorized.
    cursor = first_label_index + 1
    while cursor < len(relevant):
        if (
            cursor + 1 < len(relevant)
            and relevant[cursor].event == "closed"
            and relevant[cursor + 1].event == "reopened"
        ):
            cursor += 2
            continue
        cycle = relevant[cursor : cursor + 4]
        if len(cycle) != 4:
            return False
        closed, unlabeled, reopened, relabeled = cycle
        if (
            closed.event != "closed"
            or unlabeled.event != "unlabeled"
            or unlabeled.label != expected_label
            or reopened.event != "reopened"
            or relabeled.event != "labeled"
            or relabeled.label != expected_label
        ):
            return False
        cursor += 4
    return True


def _lifecycle_integrity(events: tuple[IssueLifecycleEvent, ...]) -> bool:
    ids = tuple(event.event_id for event in events)
    return (
        bool(events)
        and all(event.valid for event in events)
        and all(event_id is not None for event_id in ids)
        and len(set(ids)) == len(ids)
        and tuple(sorted(events, key=_lifecycle_order_key)) == events
    )


def _routing_admission_event(
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
    routing: tuple[str, str] | None,
) -> IssueLifecycleEvent | None:
    """Derive the active, unique route admission at an evidence boundary."""

    if routing is None or not _lifecycle_integrity(lifecycle_events):
        return None
    active: dict[str, IssueLifecycleEvent] = {}
    opened = True
    for event in lifecycle_events:
        if event.event == "labeled":
            if event.label is None or event.label in active:
                return None
            active[event.label] = event
        elif event.event == "unlabeled":
            if event.label is None or event.label not in active:
                return None
            del active[event.label]
        elif event.event == "closed":
            if not opened:
                return None
            opened = False
        elif event.event == "reopened":
            if opened:
                return None
            opened = True
    expected = f"{_ACTION_LABEL_PREFIX}{routing[1]}"
    if not opened or set(active) != {expected}:
        return None
    return active[expected]


def _current_routing_admission_event(
    qualification: QualificationInput,
) -> IssueLifecycleEvent | None:
    """Derive the first occurrence's source without persisting another state."""

    return _routing_admission_event(qualification.lifecycle_events, qualification.current_routing)


def _initial_source_admission(
    events: tuple[FormalLifecycleEvent, ...],
    lifecycle: tuple[IssueLifecycleEvent, ...],
    comments: tuple[Mapping[str, object], ...],
    *,
    original_request: Mapping[str, object] | None,
    repository: str | None,
    authorization_ancestry: tuple[tuple[str, str], ...],
    current_revision: str | None,
) -> IssueLifecycleEvent | None:
    """Bind the first consequence to its admitted source, not its successor.

    A unique original admission can anchor legacy evidence. If routing has
    changed before the first result, the exact accepted decision must bind the
    active admission before that result. Neither label equality nor a later
    re-admission can repair an unbound earlier occurrence.
    """

    first = events[0]
    if not first.valid or first.role is None or first.action is None:
        return None
    result_order = _comment_order_key(first, lifecycle)
    correlation = _CORRELATION.fullmatch(first.application_correlation or "")
    if result_order is None or correlation is None:
        return None
    decisions: list[tuple[str, int]] = []
    accepted = None
    for comment in comments:
        body = comment.get("body")
        if (
            not isinstance(body, str)
            or _marker(body) != "APPLICATION_DECISION"
            or not _is_github_actions_comment(comment)
            or _field(body, "Request-Comment") != correlation.group(1)
        ):
            continue
        record = parse_application_decision(body)
        if record is None or (
            record.disposition,
            record.issue_number,
            record.change,
            record.role,
            record.action,
            record.result_kind,
        ) != (
            "ACCEPTED",
            first.issue_number,
            first.change,
            first.role,
            first.action,
            first.result_kind,
        ):
            return None
        application_revision = correlation.group(7)
        if current_revision is None or any(
            before != after and (before, after) not in authorization_ancestry
            for before, after in (
                (record.authorization_revision, application_revision),
                (application_revision, current_revision),
            )
        ):
            return None
        accepted = record
        matches = tuple(
            item
            for item in lifecycle
            if item.event == "commented" and item.event_id == comment.get("id") and item.valid
        )
        if len(matches) != 1:
            return None
        decisions.append(_lifecycle_order_key(matches[0]))
    if len(decisions) > 1:
        return None
    boundary = decisions[0] if decisions else result_order
    if decisions and boundary >= result_order:
        return None
    prefix = tuple(item for item in lifecycle if _lifecycle_order_key(item) < boundary)
    admission = _routing_admission_event(prefix, (first.role, first.action))
    if admission is None:
        return None
    routing_events = {"closed", "labeled", "reopened", "unlabeled"}
    if sum(item.event in routing_events for item in prefix) != 1:
        # With re-admission, ACCEPTED alone cannot tell whether the original
        # ingress belonged to a superseded occurrence. Cross-Issue timestamps
        # must establish causality; unrelated event/comment IDs cannot break
        # a same-second tie. The unique initial admission retains its legacy
        # evidence boundary (including immutable intent after an ingress edit).
        if (
            accepted is None
            or original_request is None
            or repository is None
            or not github_original_request_matches(original_request, accepted, repository)
        ):
            return None
        created = original_request.get("created_at")
        if (
            not isinstance(created, str)
            or admission.created_at is None
            or not admission.created_at < created < boundary[0]
        ):
            return None
    if any(
        item.event in routing_events and boundary < _lifecycle_order_key(item) < result_order
        for item in lifecycle
    ):
        return None
    return admission


def bind_initial_source_admission(
    qualification: QualificationInput,
    comments: tuple[Mapping[str, object], ...],
    *,
    original_request: Mapping[str, object] | None,
    repository: str,
) -> QualificationInput:
    """Re-evaluate the same pure predicate with newly observed source evidence."""

    if qualification.change != "unset" or not qualification.events:
        return qualification
    return replace(
        qualification,
        initial_source_admission=_initial_source_admission(
            qualification.events,
            qualification.lifecycle_events,
            comments,
            original_request=original_request,
            repository=repository,
            authorization_ancestry=qualification.authorization_ancestry,
            current_revision=qualification.current_revision,
        ),
    )


def _qualify_preactivation_consequence(
    qualification: QualificationInput,
) -> QualificationDecision:
    """Use the shared consequence contract with the initial admission anchor."""

    if not qualification.events:
        if qualification.mode != "current":
            return _indeterminate("formal-lifecycle-evidence-missing")
        # Structural pre-activation compatibility; dispatch occurrence ownership
        # is separately derived from the actual active admission.
        return QualificationDecision(
            ObservationProvenance.QUALIFIED,
            "preactivation-change-unset",
        )
    latest = qualification.events[-1]
    if not _valid_sha(qualification.current_revision) or not _lifecycle_integrity(
        qualification.lifecycle_events
    ):
        return _indeterminate("preactivation-lifecycle-evidence-incomplete")
    if any(
        not event.valid
        or event.issue_number != qualification.issue_number
        or event.change != qualification.change
        for event in qualification.events
    ):
        return _indeterminate("latest-formal-evidence-incomplete", latest)
    if qualification.initial_source_admission is None:
        return _indeterminate("initial-source-admission-unqualified", latest)
    if (
        latest.default_branch_revision != qualification.current_revision
        and (
            latest.default_branch_revision,
            qualification.current_revision,
        )
        not in qualification.authorization_ancestry
    ):
        return _indeterminate("latest-formal-evidence-stale", latest)
    return _qualify_lifecycle_projection(
        qualification, qualification.events, initial_source_bound=True
    )


def _same_application_intent(
    left: FormalLifecycleEvent,
    right: FormalLifecycleEvent,
) -> bool:
    """Recognize a re-emission of one accepted application intent.

    The final correlation revision may change when recovery observes a newer
    default branch. The request prefix plus the complete semantic consequence
    remains the immutable intent identity. A different request id is therefore
    never collapsed merely because it uses the same Action.
    """

    return (
        left.valid
        and right.valid
        and left.issue_number == right.issue_number
        and left.change == right.change
        and (
            left.role,
            left.action,
            left.result_kind,
            left.successor,
            left.terminal,
        )
        == (
            right.role,
            right.action,
            right.result_kind,
            right.successor,
            right.terminal,
        )
        and left.application_correlation is not None
        and right.application_correlation is not None
        and left.application_correlation.rsplit(":", 1)[0]
        == right.application_correlation.rsplit(":", 1)[0]
    )


def _terminal_result_precedes_effects(
    result: FormalLifecycleEvent, lifecycle_events: tuple[IssueLifecycleEvent, ...]
) -> bool:
    result_order = _comment_order_key(result, lifecycle_events)
    if result_order is None:
        return False
    result_at = result_order[0]
    terminal_label = f"{_ACTION_LABEL_PREFIX}{result.action}"
    prior_route_event: str | None = None
    for item in lifecycle_events:
        if not item.valid or item.created_at is None:
            continue
        if item.created_at > result_at:
            break
        # Comment and issue-event IDs cannot order a tied result and effect.
        if item.created_at == result_at and item.event in {"closed", "unlabeled"}:
            return False
        if item.label == terminal_label and item.event in {"labeled", "unlabeled"}:
            prior_route_event = item.event
    # A recorded removal before the result is not compatible close-only
    # evidence unless the Action was admitted again before that result.
    return prior_route_event != "unlabeled"


def _formal_interval_is_bound(
    events: tuple[FormalLifecycleEvent, ...],
    index: int,
    lifecycle_events: tuple[IssueLifecycleEvent, ...],
    *,
    initial_source_bound: bool = False,
) -> bool:
    current_event = events[index]
    if current_event.terminal and not _terminal_result_precedes_effects(
        current_event, lifecycle_events
    ):
        return False
    next_event = None if index + 1 >= len(events) else events[index + 1]
    interval = _event_interval(current_event, next_event, lifecycle_events)
    if interval is not None and not any(
        item.event in {"closed", "labeled", "reopened", "unlabeled"} for item in interval
    ):
        # A same-Action result has no label write. Its source must already be
        # established by the preceding bound transition; equality alone cannot
        # seed a qualification chain. All preceding intervals are checked by
        # the same decision, so an intervening ABA cannot be hidden here.
        current = events[index]
        source = (current.role, current.action)
        if index == 0:
            return initial_source_bound and not current.terminal and current.successor == source
        previous = events[index - 1]
        if not current.terminal and current.successor == source and previous.successor == source:
            return True
        # Recovery may re-emit the same canonical result after its successor
        # routing was already durably bound. Reuse that exact prior binding
        # only for the same accepted intent; a different request remains a
        # separate occurrence.
        return (
            _same_application_intent(previous, current)
            and previous.successor == current.successor
            and _formal_interval_is_bound(
                events,
                index - 1,
                lifecycle_events,
                initial_source_bound=initial_source_bound,
            )
        )
    return interval is not None and _interval_binds_successor(
        interval,
        events[index].successor,
        events[index].terminal,
        terminal_action=events[index].action,
    )


def _qualify_administrative_recovery(
    qualification: QualificationInput,
) -> QualificationDecision | None:
    if qualification.mode != "current" or not qualification.recovery_events:
        return None
    recovery = qualification.recovery_events[-1]
    merge_recovery = recovery.reason == _MERGE_RECOVERY_REASON
    competing_merge_recoveries = sum(
        event.reason == _MERGE_RECOVERY_REASON
        and event.request_comment_id == recovery.request_comment_id
        for event in qualification.recovery_events
    )
    if (
        (not merge_recovery and len(qualification.recovery_events) != 1)
        or (merge_recovery and competing_merge_recoveries != 1)
        or not recovery.valid
        or recovery.issue_number != qualification.issue_number
        or recovery.change != qualification.change
        or (
            not merge_recovery
            and (
                recovery.source != _RECOVERY_SOURCE
                or recovery.target != _RECOVERY_TARGET
                or recovery.reason != _RECOVERY_REASON
            )
        )
    ):
        return _indeterminate("administrative-recovery-evidence-incomplete", recovery)
    if merge_recovery:
        recovery_order = _comment_order_key(recovery, qualification.lifecycle_events)
        preceding = tuple(
            event
            for event in qualification.events
            if _comment_order_key(event, qualification.lifecycle_events) is not None
            and recovery_order is not None
            and cast(
                tuple[str, int],
                _comment_order_key(event, qualification.lifecycle_events),
            )
            < recovery_order
        )
        last = preceding[-1] if preceding else None
        interval = (
            None
            if last is None
            else _event_interval(last, recovery, qualification.lifecycle_events)
        )
        review_handoff = (
            last is not None
            and last.result_kind == "pass"
            and last.action in {"review-implementation", "review-archive"}
        )
        blocked_merge_handoff = (
            last is not None
            and last.result_kind == "blocked"
            and last.action in _MERGE_RECOVERY_ACTIONS
        )
        self_loop_bound = (
            blocked_merge_handoff
            and len(preceding) >= 2
            and preceding[-2].valid
            and preceding[-2].successor == recovery.source
            and interval is not None
            and not any(
                item.event in {"labeled", "unlabeled", "closed", "reopened"} for item in interval
            )
        )
        if (
            last is None
            or not last.valid
            or last.successor != recovery.source
            or not (review_handoff or blocked_merge_handoff)
            or interval is None
            or not (_interval_binds_successor(interval, recovery.source, False) or self_loop_bound)
        ):
            return _indeterminate("merge-recovery-predecessor-unqualified", recovery)
    if (
        recovery.default_branch_revision != qualification.current_revision
        and (
            recovery.default_branch_revision,
            qualification.current_revision,
        )
        not in qualification.authorization_ancestry
    ):
        return _indeterminate("administrative-recovery-evidence-stale", recovery)
    if (
        qualification.state != "open"
        or qualification.current_routing != recovery.target
        or recovery.target is None
    ):
        return _indeterminate("administrative-recovery-postcondition-not-qualified", recovery)
    interval = _event_interval(recovery, None, qualification.lifecycle_events)
    if interval is None or not _interval_binds_successor(interval, recovery.target, False):
        return _indeterminate("administrative-recovery-binding-incomplete", recovery)
    return _qualified("current-administrative-recovery-route-qualified", recovery)


def _qualify_administrative_recovery_predecessor(
    qualification: QualificationInput,
    formal_event: FormalLifecycleEvent,
) -> QualificationDecision:
    """Qualify recovery as the predecessor of a later formal consequence.

    Recovery is an application-owned repair of a partially persisted first
    activation.  A later formal result for the same Change is therefore the
    continuation of that repair when the repository timeline proves that the
    recovery established its source route before the formal comment.  The
    formal result still has to pass the normal qualification below; this
    helper only proves the predecessor relationship.
    """

    recovery = qualification.recovery_events[-1]
    merge_recovery = recovery.reason == _MERGE_RECOVERY_REASON
    competing_merge_recoveries = sum(
        event.reason == _MERGE_RECOVERY_REASON
        and event.request_comment_id == recovery.request_comment_id
        for event in qualification.recovery_events
    )
    if (
        (not merge_recovery and len(qualification.recovery_events) != 1)
        or (merge_recovery and competing_merge_recoveries != 1)
        or not recovery.valid
        or recovery.issue_number != qualification.issue_number
        or recovery.change != qualification.change
        or (
            not merge_recovery
            and (
                recovery.source != _RECOVERY_SOURCE
                or recovery.target != _RECOVERY_TARGET
                or recovery.reason != _RECOVERY_REASON
            )
        )
    ):
        return _indeterminate("administrative-recovery-evidence-incomplete", recovery)
    if (
        recovery.default_branch_revision != qualification.current_revision
        and (
            recovery.default_branch_revision,
            qualification.current_revision,
        )
        not in qualification.authorization_ancestry
    ):
        return _indeterminate("administrative-recovery-evidence-stale", recovery)
    if (
        not formal_event.valid
        or recovery.target is None
        or formal_event.issue_number != qualification.issue_number
        or formal_event.change != qualification.change
        or formal_event.role != recovery.target[0]
        or formal_event.action != recovery.target[1]
    ):
        return _indeterminate(
            "administrative-recovery-competing-formal-evidence",
            formal_event,
        )
    recovery_order = _comment_order_key(recovery, qualification.lifecycle_events)
    formal_order = _comment_order_key(formal_event, qualification.lifecycle_events)
    if recovery_order is None or formal_order is None or recovery_order >= formal_order:
        return _indeterminate(
            "administrative-recovery-formal-ordering-incomplete",
            formal_event,
        )
    interval = _event_interval(recovery, formal_event, qualification.lifecycle_events)
    if interval is None or not _interval_binds_successor(interval, recovery.target, False):
        return _indeterminate(
            "administrative-recovery-predecessor-binding-incomplete",
            recovery,
        )
    return _qualified("administrative-recovery-precedes-formal", recovery)


def _one_time_322_handoff_interval(
    qualification: QualificationInput,
    previous: FormalLifecycleEvent,
    current: FormalLifecycleEvent,
) -> bool:
    """Permit only the proven Human Lead detour before the original READY.

    No synthetic formal is created. Every subsequent Action and its label
    binding still passes through the unchanged qualifier.
    """

    if not (
        qualification.one_time_human_handoff
        and qualification.issue_number == 322
        and qualification.change == "restore-no-work-idle-discovery"
        and previous.comment_id == 6567424875
        and previous.role == "reviewer"
        and previous.action == "review-implementation"
        and previous.result_kind == "findings"
        and previous.successor == ("executor", "implement-change")
        and current.role == "executor"
        and current.action == "implement-change"
        and current.result_kind == "ready"
        and current.revision == "ddd6b3f5a19b879e427aee313334aeab6a43a241"
        and current.successor == ("reviewer", "review-implementation")
        and isinstance(current.application_correlation, str)
        and current.application_correlation.startswith(_EXCEPTION_322_REQUEST_PREFIX)
        and isinstance(current.comment_id, int)
        and current.comment_id > 6569195457
    ):
        return False
    interval = _event_interval(previous, current, qualification.lifecycle_events)
    if interval is None or any(item.event in {"closed", "reopened"} for item in interval):
        return False
    return any(
        item.event == "labeled" and item.label == "action:resolve-question" for item in interval
    ) and any(
        item.event == "labeled" and item.label == "action:implement-change" for item in interval
    )


def _accepted_review_matches_receipt(
    receipt: _NativeReviewReceipt, event: FormalLifecycleEvent
) -> bool:
    # Use the existing typed worker boundary. ACCEPT stores semantic input;
    # the invocation-local REVIEW_RESULT isn't retained in that envelope.
    from investment_strategy.scheduled_agent_runtime import WorkerRequest
    from investment_strategy.scheduled_agent_worker import parse_worker_result

    record = receipt.accept
    try:
        worker = parse_worker_result(
            record.raw_worker_result,
            WorkerRequest(record.issue_number, record.role, record.action),
            authorized_change=record.change,
        )
    except ValueError:
        return False
    typed = worker.typed_result.result
    evidence = " ".join(
        (_field(worker.result_content, "Evidence") or worker.result_content).split()
    )
    return (
        not worker.requested_effects
        and typed.kind.value == event.result_kind
        and typed.evidence_ref == f"https://github.com/{receipt.repository}/commit/{event.revision}"
        and _field(receipt.result_body, "Evidence") == (evidence or typed.evidence_ref)
    )


def _settled_openspec_review_nontransitions(
    events: tuple[FormalLifecycleEvent, ...],
    lifecycle: tuple[IssueLifecycleEvent, ...],
    comments: tuple[Mapping[str, object], ...],
    *,
    repository: str | None,
    issue_number: int,
    change: str,
) -> tuple[tuple[FormalLifecycleEvent, FormalLifecycleEvent], ...]:
    """A and B published distinct exact reviews but only one routing edge.

    The sole observed edge must match B's independently qualified result,
    whether or not A had the same successor. This assigns no physical call
    ownership and preserves both raw results.
    """
    if len(events) < 3 or not _lifecycle_integrity(lifecycle):
        return ()
    timestamps = {item.event_id: item.created_at for item in lifecycle if item.event == "commented"}
    routing = tuple(item for item in lifecycle if item.event != "commented")
    result: list[tuple[FormalLifecycleEvent, FormalLifecycleEvent]] = []

    def is_review(item: FormalLifecycleEvent) -> bool:
        return (
            item.valid
            and (item.issue_number, item.change, item.role, item.action)
            == (issue_number, change, *_REVIEW_OPENSPEC)
            and item.result_kind in {"pass", "findings"}
            and item.successor is not None
        )

    for index in range(1, len(events) - 1):
        prior = events[index - 1]
        if (
            not prior.valid
            or (prior.issue_number, prior.change) != (issue_number, change)
            or prior.successor != _REVIEW_OPENSPEC
            or not _formal_interval_is_bound(events, index - 1, lifecycle)
        ):
            continue
        stop = index
        while stop < len(events) and is_review(events[stop]):
            stop += 1
        reviews = events[index:stop]
        if len(reviews) < 2:
            continue
        fresh = reviews[-1]
        receipts: list[_NativeReviewReceipt] = []
        for event in reviews:
            receipt = _bind_native_review_receipt(event, comments, lifecycle, repository)
            if (
                receipt is None
                or not receipt.accept.request_comment_id
                < receipt.accept_id
                < (event.comment_id or 0)
                or timestamps.get(receipt.accept_id) != receipt.accept_at
                or sum(row.get("id") == receipt.accept_id for row in comments) != 1
                or sum(
                    (item.application_correlation or "").startswith(
                        f"application:{receipt.accept.request_comment_id}:"
                    )
                    for item in events
                )
                != 1
                or not _accepted_review_matches_receipt(receipt, event)
            ):
                break
            receipts.append(receipt)
        if len(receipts) != len(reviews):
            continue
        pairs = tuple(zip(reviews, receipts, strict=True))
        if any(
            left.repository != right.repository
            or not (left_event.comment_id or 0) < right.accept.request_comment_id
            or left.result_at >= right.accept_at
            or (left_event.revision, left_event.default_branch_revision)
            == (right_event.revision, right_event.default_branch_revision)
            for (left_event, left), (right_event, right) in zip(pairs, pairs[1:], strict=False)
        ) or len({receipt.accept.request_body_sha256 for receipt in receipts}) != len(receipts):
            continue
        a, b = receipts[0], receipts[-1]
        limit = "9999-12-31T23:59:59Z"
        prior_at = timestamps.get(prior.comment_id) or ""
        next_at = timestamps.get(events[stop].comment_id) or "" if stop < len(events) else limit
        if not prior_at < a.accept_at < a.result_at < b.accept_at < b.result_at < next_at or any(
            _NATIVE_ISSUE_TIME.fullmatch(time or "") is None
            for time in (
                prior_at,
                a.accept_at,
                *(
                    value
                    for receipt in receipts
                    for value in (receipt.accept_at, receipt.result_at)
                ),
                next_at,
                *(item.created_at for item in routing),
            )
        ):
            continue
        # Between unlike event kinds only native times order records. The
        # removal/addition may be co-timed and ordered by native event IDs.
        admitted = [
            (item.event, item.label)
            for item in routing
            if prior_at < (item.created_at or "") < a.accept_at
        ]
        movement = [item for item in routing if a.accept_at <= (item.created_at or "") <= next_at]
        if (
            fresh.successor is None
            or admitted[-1:] != [("labeled", "action:review-openspec")]
            or [(item.event, item.label, item.actor) for item in movement]
            != [
                ("unlabeled", "action:review-openspec", _GITHUB_ACTIONS_BOT),
                ("labeled", f"action:{fresh.successor[1]}", _GITHUB_ACTIONS_BOT),
            ]
            or not b.result_at < (movement[0].created_at or "")
            or not (movement[-1].created_at or "") < next_at
        ):
            continue
        # Native Reviewer ACCEPTs outside this sequence may not compete.
        accepted_reviews = tuple(receipt.accept for receipt in receipts)
        if any(
            _is_github_actions_comment(row)
            and (other := parse_application_decision(row.get("body"))) is not None
            and other.disposition == "ACCEPTED"
            and (other.issue_number, other.change, other.role, other.action)
            == (issue_number, change, *_REVIEW_OPENSPEC)
            and other not in accepted_reviews
            and (
                not isinstance(other_at := row.get("created_at"), str)
                or _NATIVE_ISSUE_TIME.fullmatch(other_at) is None
                or prior_at <= other_at <= (movement[-1].created_at or "")
            )
            for row in comments
        ):
            continue
        result.extend((omitted, fresh) for omitted in reviews[:-1])
    return tuple(result)


def _effective_formal_routing_events(
    qualification: QualificationInput,
) -> tuple[FormalLifecycleEvent, ...]:
    """One view for current and pending label qualification; keep full history."""

    events = qualification.events
    witnesses = dict(qualification._unrouted_openspec_reviews)
    for event in qualification.events:
        if (bound := witnesses.get(event)) is not None:
            events = _without_unentered_openspec_review(qualification, events, event, bound)
    return events


def _without_unentered_openspec_review(
    qualification: QualificationInput,
    events: tuple[FormalLifecycleEvent, ...],
    retired: FormalLifecycleEvent,
    observation: UnroutedOpenSpecReviewObservation,
) -> tuple[FormalLifecycleEvent, ...]:
    if (
        observation.current_revision != qualification.current_revision
        or qualification.recovery_events
        or qualification.state != "open"
        or events.count(retired) != 1
    ):
        return events
    if (retired.issue_number, retired.change) != (qualification.issue_number, qualification.change):
        return events
    index = events.index(retired)
    if index == 0:
        return events  # Never manufacture the missing Reviewer admission.
    prior = events[index - 1]
    if (
        not prior.valid
        or prior.issue_number != qualification.issue_number
        or prior.change != qualification.change
        or prior.successor != _REVIEW_OPENSPEC
        or not _formal_interval_is_bound(events, index - 1, qualification.lifecycle_events)
    ):
        return events
    if index + 1 == len(events):
        if qualification.current_routing != _REVIEW_OPENSPEC:
            return events  # Ordinary readback owns any actual successor movement.
        next_order = None
    else:
        following = events[index + 1]
        # Only a separately attributed Reviewer result can follow this
        # unchanged occurrence. Keep any unrelated or unqualified result in
        # the ordinary fold, which will expose its contradiction.
        if (
            not following.valid
            or (following.issue_number, following.change, following.role, following.action)
            != (qualification.issue_number, qualification.change, *_REVIEW_OPENSPEC)
            or following.application_correlation is None
            or _same_application_intent(retired, following)
            or (following.revision, following.default_branch_revision)
            == (retired.revision, retired.default_branch_revision)
        ):
            return events
        next_order = _comment_order_key(following, qualification.lifecycle_events)
        if next_order is None:
            return events
    retired_order = _comment_order_key(retired, qualification.lifecycle_events)
    if retired_order is None or (next_order is not None and next_order[0] <= retired_order[0]):
        return events
    for item in qualification.lifecycle_events:
        if (
            item.created_at is not None
            and item.created_at >= retired_order[0]
            and (next_order is None or item.created_at <= next_order[0])
            and (
                item.event in {"closed", "reopened"}
                or (
                    item.event in {"labeled", "unlabeled"}
                    and item.label is not None
                    and item.label.startswith(_ACTION_LABEL_PREFIX)
                )
            )
        ):
            # A real movement (even an ABA or a timestamp tie) cannot be
            # erased by knowing this Application never entered its mutator.
            return events
    return events[:index] + events[index + 1 :]


def qualify_current_formal_consequence(
    qualification: QualificationInput,
) -> QualificationDecision:
    """Evaluate exactly once whether one current formal consequence is qualified."""

    if qualification.change == "unset":
        return _qualify_preactivation_consequence(qualification)
    if (
        not isinstance(qualification.issue_number, int)
        or qualification.issue_number <= 0
        or qualification.state not in {"open", "closed"}
        or qualification.mode not in {"current", "pending"}
        or not isinstance(qualification.allow_successor_frontier, bool)
        or not _valid_sha(qualification.current_revision)
    ):
        return _indeterminate("qualification-input-incomplete")
    if not _lifecycle_integrity(qualification.lifecycle_events):
        return _indeterminate("issue-lifecycle-evidence-incomplete")
    if qualification.recovery_events:
        latest_recovery = qualification.recovery_events[-1]
        recovery_order = _comment_order_key(latest_recovery, qualification.lifecycle_events)
        if recovery_order is None:
            return _indeterminate("administrative-recovery-order-unavailable", latest_recovery)
        competing = tuple(
            event
            for event in qualification.events
            if event.change == qualification.change
            and (
                latest_recovery.reason != _MERGE_RECOVERY_REASON
                or (
                    _comment_order_key(event, qualification.lifecycle_events) is not None
                    and cast(
                        tuple[str, int],
                        _comment_order_key(event, qualification.lifecycle_events),
                    )
                    > recovery_order
                )
            )
        )
        if competing:
            predecessor = _qualify_administrative_recovery_predecessor(
                qualification,
                competing[0],
            )
            if not predecessor.qualified:
                return predecessor
        else:
            recovery = _qualify_administrative_recovery(qualification)
            if recovery is not None:
                return recovery
    routing_events = _effective_formal_routing_events(qualification)
    if routing_events == qualification.events:
        no_call_evidence: tuple[UnroutedOpenSpecReviewObservation, ...] = ()
    else:
        no_call_evidence = tuple(
            observation
            for original, observation in qualification._unrouted_openspec_reviews
            if original not in routing_events
        )
    if routing_events and qualification._settled_openspec_review_nontransitions:
        historical_only = {
            stale
            for stale, settled in qualification._settled_openspec_review_nontransitions
            # This cannot qualify pending B, even at B's accepted successor.
            # A later pending result may consume B as an already proven edge.
            if qualification.mode == "current" or settled != routing_events[-1]
        }
        routing_events = tuple(event for event in routing_events if event not in historical_only)
    if not routing_events:
        return _indeterminate("formal-lifecycle-evidence-missing")

    latest = routing_events[-1]
    if (
        not latest.valid
        or latest.issue_number != qualification.issue_number
        or latest.change != qualification.change
    ):
        return _indeterminate("latest-formal-evidence-incomplete", latest)
    if (
        latest.default_branch_revision != qualification.current_revision
        and (
            latest.default_branch_revision,
            qualification.current_revision,
        )
        not in qualification.authorization_ancestry
    ):
        return _indeterminate("latest-formal-evidence-stale", latest)
    relevant_suffix: list[FormalLifecycleEvent] = []
    last_recovery_order = (
        None
        if not qualification.recovery_events
        else _comment_order_key(qualification.recovery_events[-1], qualification.lifecycle_events)
    )
    for event in reversed(routing_events):
        if (
            last_recovery_order is not None
            and _comment_order_key(event, qualification.lifecycle_events) is not None
            and cast(
                tuple[str, int],
                _comment_order_key(event, qualification.lifecycle_events),
            )
            < last_recovery_order
        ):
            break
        if (
            not event.valid
            or event.issue_number != qualification.issue_number
            or event.change != qualification.change
        ):
            break
        relevant_suffix.append(event)
    relevant_suffix.reverse()
    suffix = tuple(relevant_suffix)
    decision = _qualify_lifecycle_projection(qualification, suffix)
    if decision.qualified and no_call_evidence:
        decision = replace(decision, historical_unrouted_openspec_reviews=no_call_evidence)
    return decision


def _qualify_lifecycle_projection(
    qualification: QualificationInput,
    suffix: tuple[FormalLifecycleEvent, ...],
    *,
    initial_source_bound: bool = False,
) -> QualificationDecision:
    """One current/pending/terminal projection contract for a bound chain."""

    latest = suffix[-1]
    historical = qualification.historical_archive
    historical_indexes: tuple[int, ...] = ()
    historical_route_ids: frozenset[int] = frozenset()
    if historical is not None:
        if (
            historical.issue_number != qualification.issue_number
            or historical.change != qualification.change
            or historical.current_revision != qualification.current_revision
            or historical.archive_head is None
            or len(historical.result_comment_ids) != 2
            or len(historical.route_event_ids) != 2
        ):
            return _indeterminate("historical-archive-owners-unsettled", latest)
        historical_indexes = tuple(
            index
            for index, event in enumerate(suffix)
            if event.comment_id in historical.result_comment_ids
        )
        if len(historical_indexes) != 2 or historical_indexes[1] != historical_indexes[0] + 1:
            return _indeterminate("historical-archive-formal-binding-invalid", latest)
        first, second = (suffix[index] for index in historical_indexes)
        if (
            tuple(event.comment_id for event in (first, second)) != historical.result_comment_ids
            or any(
                (event.role, event.action, event.result_kind, event.successor)
                != ("lead", "finalize-change", "archive-ready", ("reviewer", "review-archive"))
                or event.revision != historical.archive_head
                or event.application_correlation is None
                for event in (first, second)
            )
            or _same_application_intent(first, second)
        ):
            return _indeterminate("historical-archive-result-identity-invalid", latest)
        historical_route_ids = frozenset(historical.route_event_ids)
        route_events = tuple(
            event
            for event in qualification.lifecycle_events
            if event.event_id in historical_route_ids
        )
        first_at = _comment_order_key(first, qualification.lifecycle_events)
        if (
            len(route_events) != 2
            or first_at is None
            or tuple((event.event, event.label) for event in route_events)
            != (("unlabeled", "action:finalize-change"), ("labeled", "action:review-archive"))
            or any(
                event.created_at is None or event.created_at > first_at[0] for event in route_events
            )
        ):
            return _indeterminate("historical-archive-routing-unqualified", latest)

    for index in range(len(suffix) - 1):
        previous = suffix[index]
        current = suffix[index + 1]
        if previous.successor != (current.role, current.action) and not (
            (
                _same_application_intent(previous, current)
                and previous.successor == current.successor
            )
            or (historical_indexes == (index, index + 1))
        ):
            return _indeterminate("lifecycle-ordering-incomplete", current)

    def interval_bound(index: int) -> bool:
        lifecycle = qualification.lifecycle_events
        if historical_indexes:
            if index in historical_indexes:
                interval = _event_interval(
                    suffix[index], suffix[index + 1] if index + 1 < len(suffix) else None, lifecycle
                )
                return interval is not None and not any(
                    event.event in {"closed", "labeled", "reopened", "unlabeled"}
                    for event in interval
                )
            if index + 1 == historical_indexes[0]:
                lifecycle = tuple(
                    event for event in lifecycle if event.event_id not in historical_route_ids
                )
        return _formal_interval_is_bound(
            suffix,
            index,
            lifecycle,
            initial_source_bound=initial_source_bound,
        ) or (
            index + 1 < len(suffix)
            and _one_time_322_handoff_interval(qualification, suffix[index], suffix[index + 1])
        )

    if qualification.mode == "current":
        for index in range(len(suffix)):
            if not interval_bound(index):
                return _indeterminate("issue-lifecycle-binding-incomplete", suffix[index])
        if qualification.state == "open":
            if (
                qualification.current_routing is None
                or latest.terminal
                or latest.successor != qualification.current_routing
            ):
                return _indeterminate("current-postcondition-not-qualified", latest)
            return _qualified("current-formal-route-qualified", latest)
        if qualification.current_routing is not None or not latest.terminal:
            return _indeterminate("current-terminal-postcondition-not-qualified", latest)
        return _qualified("current-formal-terminal-qualified", latest)

    if qualification.state != "open":
        return _indeterminate("pending-source-is-not-open", latest)
    if (
        qualification.source_routing is None
        or (latest.role, latest.action) != qualification.source_routing
    ):
        return _indeterminate("pending-source-routing-not-qualified", latest)
    at_source_frontier = qualification.current_routing == qualification.source_routing
    at_accepted_successor_frontier = (
        qualification.allow_successor_frontier
        and qualification.expected_routing is not None
        and qualification.current_routing == qualification.expected_routing
        and qualification.current_routing != qualification.source_routing
    )
    if not at_source_frontier and not at_accepted_successor_frontier:
        return _indeterminate("pending-source-routing-not-qualified", latest)
    if qualification.expected_result_kind is None or latest.result_kind != _normalized_kind(
        qualification.expected_result_kind
    ):
        return _indeterminate("pending-result-not-qualified", latest)
    if (
        qualification.expected_application_correlation is None
        or latest.application_correlation != qualification.expected_application_correlation
    ):
        return _indeterminate("pending-application-correlation-not-qualified", latest)

    latest_interval = _event_interval(latest, None, qualification.lifecycle_events)
    if latest_interval is None:
        return _indeterminate("pending-comment-lifecycle-missing", latest)
    if at_source_frontier:
        if any(
            item.event in {"closed", "labeled", "reopened", "unlabeled"} for item in latest_interval
        ):
            return _indeterminate("pending-lifecycle-superseded", latest)
    elif not _interval_binds_successor(
        latest_interval,
        qualification.expected_routing,
        False,
    ):
        duplicate_reuses_bound_successor = (
            len(suffix) > 1
            and _same_application_intent(suffix[-2], latest)
            and suffix[-2].successor == latest.successor
            and not any(
                item.event in {"closed", "labeled", "reopened", "unlabeled"}
                for item in latest_interval
            )
            and _formal_interval_is_bound(
                suffix,
                len(suffix) - 2,
                qualification.lifecycle_events,
                initial_source_bound=initial_source_bound,
            )
        )
        if not duplicate_reuses_bound_successor:
            return _indeterminate("accepted-successor-lifecycle-binding-incomplete", latest)
    for index in range(len(suffix) - 1):
        if not interval_bound(index):
            return _indeterminate("issue-lifecycle-binding-incomplete", suffix[index])

    if qualification.expected_terminal:
        if not latest.terminal:
            return _indeterminate("pending-terminal-not-qualified", latest)
        return _qualified("pending-terminal-qualified", latest)
    if (
        qualification.expected_routing is None
        or latest.terminal
        or latest.successor != qualification.expected_routing
    ):
        return _indeterminate("pending-successor-not-qualified", latest)
    if at_accepted_successor_frontier:
        return _qualified("accepted-successor-postcondition-qualified", latest)
    return _qualified("pending-successor-qualified", latest)


def derive_current_frontier(
    qualification: QualificationInput,
) -> CurrentFrontier | None:
    """Derive the current frontier from the existing formal qualifier.

    Consumers must use the returned predecessor event to scope an application
    occurrence.  A historical result is never a current occurrence merely
    because its Role/Action equals the current route.
    """

    if qualification.mode != "current":
        return None
    decision = qualify_current_formal_consequence(qualification)
    if not decision.qualified:
        return None
    occurrence_anchor = (
        None if decision.event is not None else _current_routing_admission_event(qualification)
    )
    # A structurally eligible route is not proof of a current occurrence.
    # Without either source witness the consumer cannot prove absence of work.
    if decision.event is None and occurrence_anchor is None:
        return None
    return CurrentFrontier(
        issue_number=qualification.issue_number,
        change=qualification.change,
        current_routing=qualification.current_routing,
        event=decision.event,
        decision=decision,
        occurrence_anchor=occurrence_anchor,
    )


__all__ = [
    "AdministrativeRecoveryEvent",
    "CurrentFrontier",
    "FormalLifecycleEvent",
    "IssueLifecycleEvent",
    "MarkerContextTree",
    "QualificationDecision",
    "QualificationInput",
    "build_qualification_input",
    "derive_current_frontier",
    "marker_default_context_applies",
    "project_marker_archive",
    "qualify_current_formal_consequence",
]
