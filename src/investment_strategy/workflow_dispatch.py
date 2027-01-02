"""Deterministic current native work chooser."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from typing import TYPE_CHECKING, Literal, Protocol, cast

from investment_strategy.native_github_facts import (
    github_comment_has_app_provenance,
    github_pr_identity_is_coherent,
)
from investment_strategy.scheduled_agent_validation_resource import (
    NativeQualityAttempt,
    NativeValidationDiagnostic,
)

if TYPE_CHECKING:
    from investment_strategy.native_review_work import CurrentReviewContext
    from investment_strategy.scheduled_agent_effects import NativeWriteResult


class ObservationProvenance(StrEnum):
    """Whether authorization-bearing observations are complete and qualified."""

    QUALIFIED = "QUALIFIED"
    INDETERMINATE = "INDETERMINATE"


@dataclass(frozen=True)
class EnumerationEvidence:
    """Structural completeness and provenance, independent of formal frontier proof."""

    observed_count: int
    source_total_count: int | None
    incomplete_results: bool
    exhausted: bool
    observation_provenance: ObservationProvenance

    @property
    def complete(self) -> bool:
        return (
            self.observation_provenance is ObservationProvenance.QUALIFIED
            and not self.incomplete_results
            and self.exhausted
            and self.source_total_count is not None
            and self.observed_count == self.source_total_count
        )


Truth = bool | None


Native = Mapping[str, object]


@dataclass(frozen=True)
class RejectedCandidate:
    """Current independently qualified original Owner disposition source."""

    pr_number: int
    head: str
    ref: str
    decision_id: int


def replacement_ref(change: str, withdrawn_pr: int) -> str:
    """Deterministic nonnested locator, not a separate Work identity."""
    return f"agent/{change}-replacement-{withdrawn_pr}"


@dataclass(frozen=True)
class CurrentEvidence:
    """Domain qualification interface; None means unavailable, never absent.

    Each property describes current evidence, not an Action or stored progress.
    The authoritative reader qualifies these against actual artifacts, native
    PR/ref, reviews, gates and canonical content; later domain owners implement
    those qualifications behind this interface.
    """

    scope_qualified: Truth
    source: str | None
    change: str | None
    identity_qualified: Truth = True
    # A connector-created Issue requires independent source qualification.
    # For previously admitted scope the independently qualified immutable Work
    # is issue:<number>; a new derived intake instead identifies its distinct
    # actual source. Neither form grants current operation authority.
    repository_source_qualified: Truth = False
    pr_number: int | None = None
    head: str | None = None
    base: str | None = None
    ref: str | None = None
    native_pr: Native | None = None
    native_ref_sha: str | None = None
    research_adequate: Truth = False
    human_decision_clear: Truth = True
    proposal_complete: Truth = False
    semantic_review_pass: Truth = False
    implementation_complete: Truth = False
    independent_review_pass: Truth = False
    reviewed_tree: str | None = None
    exact_checks_pass: Truth = False
    merge_authorized: Truth = False
    merged: Truth = False
    canonical_complete: Truth = False
    cleanup_clear: Truth = False
    formal_terminal: Truth = False
    # Current domain observation of a specific lawful remaining coordination
    # operation (e.g. a qualified retention reason or required tracker that
    # can actually be established). Not a persisted lifecycle marker.
    completion_actionable: Truth = False
    affected_resource_clear: Truth = True
    material_revision_required: Truth = False
    implementation_correction_required: Truth = False
    verification_pending: Truth = False
    archive_correction_required: Truth = False
    # Host qualification is a read pointer, not replacement/close authority.
    # The native reader observes the actual retired target before using it.
    rejected_candidate: RejectedCandidate | None = None
    validation_diagnostics: tuple[NativeValidationDiagnostic | NativeQualityAttempt, ...] = ()
    review_context: CurrentReviewContext | None = None
    # Exact refusal already qualified by the trusted host for this current Work.
    # This is diagnostic input, never eligibility or mutation authority.
    candidate_refusal: NativeWriteResult | None = None
    # Raw current comments acquired by this evidence observation. Consumers
    # within the same read boundary use this exact snapshot; a later boundary
    # observes again. Never a stored authority claim.
    observed_comments: tuple[Native, ...] | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class CurrentGovernance:
    repository: str
    default_branch: str
    revision: str
    source_revision: str
    # Obtained by the current default branch reader, not from work input.
    idle_allowed: bool


@dataclass(frozen=True)
class DependencyBinding:
    """Exact affected relation; not globally cached prerequisite eligibility."""

    repository: str
    revision: str
    dependent: int
    dependent_source: str
    dependent_change: str | None
    dependent_head: str | None
    scope_sha256: str
    declaration_id: int
    declaration_sha256: str
    prerequisite: int
    prerequisite_source: str
    prerequisite_change: str
    prerequisite_head: str
    prerequisite_pr: int
    prerequisite_merge: str

    @property
    def identity(self) -> str:
        return sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class OutcomeEvidence:
    """One independently assessed original/current outcome lineage."""

    original_path: str
    original_sha256: str
    current_path: str
    current_sha256: str
    successor_issue: int
    successor_merge: str
    original_requirement: str | None = None
    current_requirement: str | None = None


@dataclass(frozen=True)
class DependencyOutcome:
    """Trusted domain assessment, bounded to exact native relation and sources."""

    binding: DependencyBinding
    required_outcome: str
    disposition: Literal["fulfilled", "not-fulfilled", "unknown"]
    evidence: tuple[OutcomeEvidence, ...]

    @property
    def body(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)

    @classmethod
    def decode(cls, raw: object) -> DependencyOutcome | None:
        if not isinstance(raw, str):
            return None
        try:
            value = json.loads(raw)
            result = cls(
                DependencyBinding(**value["binding"]),
                value["required_outcome"],
                value["disposition"],
                tuple(OutcomeEvidence(**item) for item in value["evidence"]),
            )
            # Reject alternate/extra wire fields as well as malformed values.
            if (
                result.body != raw
                or not isinstance(result.required_outcome, str)
                or result.disposition not in ("fulfilled", "not-fulfilled", "unknown")
                or not result.evidence
                or any(
                    type(item.successor_issue) is not int
                    or item.successor_issue <= 0
                    or re.fullmatch(r"[0-9a-f]{40}", item.successor_merge) is None
                    or re.fullmatch(r"[0-9a-f]{64}", item.original_sha256) is None
                    or re.fullmatch(r"[0-9a-f]{64}", item.current_sha256) is None
                    or not isinstance(item.original_path, str)
                    or not isinstance(item.current_path, str)
                    or item.original_requirement is not None
                    and not isinstance(item.original_requirement, str)
                    or item.current_requirement is not None
                    and not isinstance(item.current_requirement, str)
                    for item in result.evidence
                )
            ):
                return None
            return result
        except (ValueError, KeyError, TypeError):
            return None


class NativeReader(Protocol):
    def governance(self) -> CurrentGovernance: ...
    def issues(self) -> tuple[tuple[Native, ...], EnumerationEvidence]: ...
    def issue(self, number: int) -> Native | None: ...
    def evidence(
        self,
        issue: Native,
        *,
        governance: CurrentGovernance | None = None,
        live_review: bool = True,
    ) -> CurrentEvidence: ...
    def comments(self, number: int) -> tuple[Native, ...]: ...
    def dependency_outcome(
        self,
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        facts: CurrentEvidence,
    ) -> DependencyOutcome | None: ...
    def load_skill(self, revision: str, role: str, skill: str) -> tuple[str, str] | None: ...


@dataclass(frozen=True)
class WorkSelection:
    repository: str
    revision: str
    issue_number: int | None
    change: str | None
    role: str
    skill: str
    source: str | None
    pr_number: int | None = None
    head: str | None = None
    base: str | None = None
    ref: str | None = None


@dataclass(frozen=True)
class WakeResult:
    selected: WorkSelection | None
    reason: Literal["selected", "blocked", "incomplete", "idle", "no-work"]
    revision: str | None = None
    skill_context: tuple[str, str] | None = None
    validation_diagnostics: tuple[NativeValidationDiagnostic | NativeQualityAttempt, ...] = ()
    review_context: CurrentReviewContext | None = None
    candidate_refusal: NativeWriteResult | None = None


def _valid_timestamp(value: str) -> bool:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def _dependency_declaration(
    repository: str, issue_number: int, comments: tuple[Mapping[str, object], ...]
) -> Native | None:
    """Fold qualified complete sets against their effective native comment basis."""
    owner = repository.split("/", 1)[0]
    commands: list[tuple[datetime, int, Mapping[str, object]]] = []
    seen: set[int] = set()
    for raw in comments:
        body = raw.get("body")
        user = raw.get("user")
        if (
            not isinstance(body, str)
            or not body.strip().startswith("Blocked by:")
            or raw.get("author_association") != "OWNER"
            or not isinstance(user, Mapping)
            or user.get("login") != owner
        ):
            continue
        if "performed_via_github_app" not in raw:
            raise ValueError("maintenance declaration provenance unavailable")
        if raw["performed_via_github_app"] is not None and not github_comment_has_app_provenance(
            raw, actor=owner, app_slug="chatgpt-codex-connector"
        ):
            continue
        comment_id = raw.get("id")
        created = raw.get("created_at")
        if (
            not isinstance(comment_id, int)
            or isinstance(comment_id, bool)
            or comment_id <= 0
            or comment_id in seen
            or raw.get("issue_url")
            != f"https://api.github.com/repos/{repository}/issues/{issue_number}"
            or not isinstance(created, str)
            or not _valid_timestamp(created)
        ):
            raise ValueError("maintenance declaration identity invalid")
        seen.add(comment_id)
        commands.append((datetime.fromisoformat(created.replace("Z", "+00:00")), comment_id, raw))
    current: Native | None = None
    managed = False
    for _, _, raw in sorted(commands):
        command, basis = _split_dependency_command(cast(str, raw["body"]))
        if basis is None:
            if not managed:
                current = raw
            continue
        expected = "none" if current is None else f"issuecomment:{current['id']}"
        if basis != expected:
            continue
        if current is not None and current.get("created_at") != current.get("updated_at"):
            raise ValueError("maintenance declaration was edited")
        if raw.get("created_at") != raw.get("updated_at"):
            raise ValueError("maintenance declaration was edited")
        parse_dependency_command(command, issue_number)
        current = raw
        managed = True
    if current is not None and current.get("created_at") != current.get("updated_at"):
        raise ValueError("maintenance declaration was edited")
    return current


def _split_dependency_command(body: str) -> tuple[str, str | None]:
    lines = body.strip().splitlines()
    if len(lines) == 2:
        match = re.fullmatch(r"Basis: (none|issuecomment:[1-9][0-9]*)", lines[1])
        if match is not None:
            return lines[0], match[1]
    return body.strip(), None


def declared_blockers(
    repository: str, issue_number: int, comments: tuple[Native, ...]
) -> tuple[int | None, ...]:
    current = _dependency_declaration(repository, issue_number, comments)
    if current is None:
        return ()
    return parse_dependency_command(cast(str, current["body"]), issue_number)


def parse_dependency_command(body: str, issue_number: int) -> tuple[int | None, ...]:
    command, _ = _split_dependency_command(body)
    if command == "Blocked by: none":
        return ()
    item_pattern = r"(?:#[1-9][0-9]*|external)"
    if re.fullmatch(rf"Blocked by: {item_pattern}(?:, *{item_pattern})*", command) is None:
        raise ValueError("maintenance declaration invalid")
    blockers = tuple(sorted({int(number) for number in re.findall(r"#([0-9]+)", command)}))
    if issue_number in blockers:
        raise ValueError("maintenance dependency cannot block itself")
    # None denotes a declared external prerequisite, never a fabricated Issue.
    return (*blockers, None) if "external" in command else blockers


def _native_issue_matches(governance: CurrentGovernance, row: Native, number: object) -> bool:
    """One same-repository native Issue identity for enumeration and targeted reads."""
    return (
        type(number) is int
        and number > 0
        and type(row.get("number")) is int
        and row["number"] == number
        and "pull_request" not in row
        and row.get("url")
        == f"https://api.github.com/repos/{governance.repository}/issues/{number}"
    )


def parse_issue_change(body: str) -> str | None:
    """One canonical native Change declaration, including a known unset."""
    declarations = [line for line in body.splitlines() if line.startswith("Change:")]
    if len(declarations) > 1:
        raise ValueError("ambiguous or malformed Change declaration")
    if declarations:
        match = re.fullmatch(r"Change: ([a-zA-Z0-9][a-zA-Z0-9._-]*)", declarations[0])
        if match is None:
            raise ValueError("ambiguous or malformed Change declaration")
        declared = None if match[1] == "unset" else match[1]
    else:
        declared = None
    return declared


def _owner_issue_source(repository: str, row: Native, facts: CurrentEvidence) -> bool:
    user = row.get("user")
    return (
        isinstance(user, Mapping)
        and user.get("login") == repository.split("/", 1)[0]
        and row.get("author_association") == "OWNER"
        and facts.source == f"issue:{row.get('number')}"
    )


def _existing_repository_admission(repository: str, row: Native, facts: CurrentEvidence) -> bool:
    """Trusted, independently qualified prior admission of this immutable Work.

    The host establishes actual source/applicable scope from bounded native
    evidence; actor, label, prior transition and the Issue ID alone do not
    constitute that qualification. This is not current write permission.
    """
    app = row.get("performed_via_github_app")
    return (
        facts.repository_source_qualified is True
        and _owner_issue_source(repository, row, facts)
        and "performed_via_github_app" in row
        and (
            app is None
            or github_comment_has_app_provenance(
                row, actor=repository.split("/", 1)[0], app_slug="chatgpt-codex-connector"
            )
        )
    )


def _source_qualified(governance: CurrentGovernance, row: Native, facts: CurrentEvidence) -> bool:
    if (
        facts.scope_qualified is not True
        or not facts.source
        or facts.identity_qualified is not True
    ):
        return False
    if not _native_issue_matches(governance, row, row.get("number")):
        return False
    body = row.get("body")
    if not isinstance(body, str):
        return False
    try:
        declared = parse_issue_change(body)
    except ValueError:
        return False
    if declared != facts.change:
        return False
    direct = (
        _owner_issue_source(governance.repository, row, facts)
        and "performed_via_github_app" in row
        and row["performed_via_github_app"] is None
    )
    return (
        direct
        or _existing_repository_admission(governance.repository, row, facts)
        or (facts.repository_source_qualified is True and facts.source != f"issue:{row['number']}")
    )


def retirement_candidate_context(
    pr_number: int | None, head: str | None, branch: str | None
) -> str:
    # Exact native attribution in the existing Lead disposition, not a new receipt.
    return (
        f"\n\nCandidate PR #{pr_number}, head `{head}`, ref `{branch}`."
        if pr_number is not None
        else ""
    )


def retirement_disposition(
    repository: str, number: int, facts: CurrentEvidence, comments: tuple[Native, ...]
) -> str | None:
    """Existing attributable Lead disposition, not authority to retire."""
    bodies: set[str] = set()
    for row in comments:
        body = row.get("body")
        if not isinstance(body, str) or not body.startswith(("no-change:", "no-go:")):
            continue
        identity = row.get("id")
        if (
            type(identity) is not int
            or identity <= 0
            or row.get("issue_url") != f"https://api.github.com/repos/{repository}/issues/{number}"
            or row.get("author_association") != "OWNER"
            or not isinstance(row.get("created_at"), str)
            or row.get("created_at") != row.get("updated_at")
            or not github_comment_has_app_provenance(
                row, actor=repository.split("/")[0], app_slug="chatgpt-codex-connector"
            )
        ):
            return None
        if not body.endswith(retirement_candidate_context(facts.pr_number, facts.head, facts.ref)):
            return None
        bodies.add(body)
    return next(iter(bodies)) if len(bodies) == 1 else None


def _target_qualified(
    governance: CurrentGovernance,
    number: int,
    facts: CurrentEvidence,
    *,
    retirement: bool = False,
) -> bool:
    pr = facts.native_pr
    if pr is None:
        replacement = (
            facts.change is not None
            and facts.rejected_candidate is not None
            and facts.ref
            == f"agent/{facts.change}-replacement-{facts.rejected_candidate.pr_number}"
        )
        if replacement and facts.head is None:
            return (
                facts.merged is False
                and facts.proposal_complete is False
                and facts.pr_number is None
                and facts.native_ref_sha is None
                and facts.base is None
            )
        # Native branch creation may complete before the linked PR. The
        # existing immutable Change remains the same work, and only the exact
        # observed ref can be resumed. No new candidate may replace it.
        if facts.change is not None and (
            facts.ref == f"agent/{facts.change}"
            or replacement
            or (
                facts.repository_source_qualified is True
                and facts.source == f"issue:{number}"
                and isinstance(facts.ref, str)
                and facts.ref != governance.default_branch
            )
        ):
            return (
                facts.merged is False
                and facts.proposal_complete is False
                and facts.pr_number is None
                and facts.head == facts.native_ref_sha
                and isinstance(facts.head, str)
                and re.fullmatch(r"[0-9a-f]{40}", facts.head) is not None
                and facts.base == governance.revision
            )
        return (
            facts.merged is False
            and facts.proposal_complete is False
            and all(
                value is None
                for value in (
                    facts.pr_number,
                    facts.head,
                    facts.base,
                    facts.ref,
                    facts.native_ref_sha,
                )
            )
        )
    if facts.change is None or type(facts.pr_number) is not int or facts.pr_number <= 0:
        return False
    identity = github_pr_identity_is_coherent(
        pr,
        repository=governance.repository,
        issue_number=number,
        default_branch=governance.default_branch,
    )
    base = pr.get("base")
    if (
        identity is None
        or identity != (facts.ref, facts.head)
        or pr.get("number") != facts.pr_number
        or not isinstance(base, Mapping)
        or not isinstance(facts.base, str)
        or re.fullmatch(r"[0-9a-f]{40}", facts.base) is None
        or not isinstance(base.get("sha"), str)
        or re.fullmatch(r"[0-9a-f]{40}", str(base.get("sha"))) is None
        or type(pr.get("merged")) is not bool
        or pr.get("merged") is not facts.merged
    ):
        return False
    if facts.merged is True:
        return pr.get("state") == "closed" and facts.base == base.get("sha")
    return (
        pr.get("state") == "open"
        and facts.native_ref_sha == facts.head
        or retirement
        and pr.get("state") == "closed"
        and pr.get("merged_at") is None
        and "merged_at" in pr
        and isinstance(pr.get("closed_at"), str)
        and (
            facts.native_ref_sha == facts.head
            or (facts.native_ref_sha is None and facts.cleanup_clear is True)
        )
    ) and facts.base == governance.revision


def qualified_terminal_delivery(
    governance: CurrentGovernance, row: Native, facts: CurrentEvidence, number: int
) -> bool:
    """The one source-qualified actual completion predicate, before or after close."""
    return (
        _source_qualified(governance, row, facts)
        and _target_qualified(governance, number, facts)
        and facts.change is not None
        and facts.affected_resource_clear is True
        and facts.formal_terminal is True
        and facts.merged is True
        and facts.canonical_complete is True
        and facts.cleanup_clear is True
        and facts.human_decision_clear is True
        and facts.archive_correction_required is False
    )


def qualified_dependency_completion(
    reader: NativeReader,
    governance: CurrentGovernance,
    dependent: Native,
    dependent_facts: CurrentEvidence,
    declaration: Native | None,
    row: Native,
    facts: CurrentEvidence,
    number: int,
) -> bool:
    """Shared affected relation qualification for chooser and immediate writer."""
    try:
        dependent_number = dependent.get("number")
        if (
            type(dependent_number) is not int
            or dependent_facts.source is None
            or not _source_qualified(governance, dependent, dependent_facts)
            or row.get("state") != "closed"
            or row.get("state_reason") != "completed"
            or not qualified_terminal_delivery(governance, row, facts, number)
            or declaration is None
            or number
            not in parse_dependency_command(cast(str, declaration["body"]), dependent_number)
            or facts.source is None
            or facts.change is None
            or facts.head is None
            or facts.pr_number is None
        ):
            return False
        merge = facts.native_pr.get("merge_commit_sha") if facts.native_pr else None
        if not isinstance(merge, str):
            return False
        binding = DependencyBinding(
            governance.repository,
            governance.revision,
            dependent_number,
            dependent_facts.source,
            dependent_facts.change,
            dependent_facts.head,
            sha256(cast(str, dependent["body"]).encode()).hexdigest(),
            cast(int, declaration["id"]),
            sha256(cast(str, declaration["body"]).encode()).hexdigest(),
            number,
            facts.source,
            facts.change,
            facts.head,
            facts.pr_number,
            merge,
        )
        outcome = reader.dependency_outcome(binding, dependent, row, facts)
        return (
            outcome is not None
            and outcome.binding == binding
            and bool(outcome.required_outcome.strip())
            and outcome.disposition == "fulfilled"
            and bool(outcome.evidence)
        )
    except (ValueError, TypeError, KeyError, OSError):
        return False


@dataclass(frozen=True)
class RequiredDefer:
    """The existing native source comment identifies one bounded obligation."""

    source: int
    decision_id: int
    outcome: str
    dependents: tuple[int, ...]
    prerequisites: tuple[int, ...]

    @property
    def reference(self) -> str:
        return f"Defer-Decision: issuecomment:{self.decision_id}"


@dataclass(frozen=True)
class FollowUpRelation:
    """Lead's explicit relation assessment, not assignment of a tracker owner."""

    dependent: int
    prerequisite: int
    required_outcome: str
    scope_evidence: str


@dataclass(frozen=True)
class TrackerObservation:
    status: Literal["observed", "absent", "held", "unknown"]
    matches: tuple[int, ...] = ()
    repair: int | None = None


def required_defers(
    repository: str, number: int, comments: tuple[Native, ...]
) -> tuple[RequiredDefer, ...]:
    """Read only explicit structured, source-qualified required decisions."""
    owner = repository.split("/")[0]
    result: list[RequiredDefer] = []
    seen: set[int] = set()
    for row in comments:
        body = row.get("body")
        if not isinstance(body, str) or not body.startswith("Required-Defer:"):
            continue
        user = row.get("user")
        if (
            not isinstance(user, Mapping)
            or user.get("login") != owner
            or row.get("author_association") != "OWNER"
        ):
            continue
        if "performed_via_github_app" not in row:
            raise ValueError("required decision provenance unavailable")
        if row["performed_via_github_app"] is not None and not github_comment_has_app_provenance(
            row, actor=owner, app_slug="chatgpt-codex-connector"
        ):
            continue
        decision_id = row.get("id")
        created = row.get("created_at")
        if (
            type(decision_id) is not int
            or decision_id <= 0
            or decision_id in seen
            or row.get("issue_url") != f"https://api.github.com/repos/{repository}/issues/{number}"
            or not isinstance(created, str)
            or not _valid_timestamp(created)
            or created != row.get("updated_at")
        ):
            raise ValueError("required decision identity invalid")
        seen.add(decision_id)
        lines = body.splitlines()
        if (
            len(lines) != 3
            or not lines[0].startswith("Required-Defer: ")
            or not lines[0].removeprefix("Required-Defer: ").strip()
            or not lines[1].startswith("Affected-Dependents: ")
            or not lines[2].startswith("Prerequisites: ")
        ):
            raise ValueError("required decision scope incomplete")

        def ids(line: str) -> tuple[int, ...]:
            values = parse_dependency_command("Blocked by: " + line, number)
            if None in values:
                raise ValueError("required decision needs explicit Issue targets")
            return tuple(value for value in values if value is not None)

        result.append(
            RequiredDefer(
                number,
                decision_id,
                lines[0].removeprefix("Required-Defer: ").strip(),
                ids(lines[1].removeprefix("Affected-Dependents: ")),
                ids(lines[2].removeprefix("Prerequisites: ")),
            )
        )
    return tuple(result)


def required_population(reader: NativeReader) -> tuple[Native, ...]:
    """All-state page exhaustion is needed only for an affected obligation."""
    read = getattr(reader, "read_collection", None)
    if not callable(read):
        raise ValueError("required tracker population unavailable")
    return cast(tuple[Native, ...], read("/issues?state=all&", "number"))


def observe_required_trackers(
    reader: NativeReader,
    governance: CurrentGovernance,
    decision: RequiredDefer,
    rows: tuple[Native, ...],
    open_facts: Mapping[int, CurrentEvidence] | None = None,
) -> TrackerObservation:
    """Only exact matching carriers need full domain evidence."""
    matches: list[int] = []
    repairs: list[int] = []
    unfulfilled_closed = False
    seen: set[int] = set()
    for row in rows:
        if "pull_request" in row:
            continue
        number, body = row.get("number"), row.get("body")
        if (
            type(number) is not int
            or number in seen
            or not _native_issue_matches(governance, row, number)
            or row.get("state") not in ("open", "closed")
        ):
            return TrackerObservation("unknown")
        seen.add(number)
        if not isinstance(body, str) or decision.reference not in body.splitlines():
            continue
        lines = body.splitlines()
        source = [line for line in lines if line.startswith("Source:")]
        references = [line for line in lines if line.startswith("Defer-Decision:")]
        if (
            number == decision.source
            or references != [decision.reference]
            or not github_comment_has_app_provenance(
                row, actor=governance.repository.split("/")[0], app_slug="chatgpt-codex-connector"
            )
        ):
            return TrackerObservation("unknown")
        if not source and row.get("state") == "open":
            repairs.append(number)
            continue
        if source != [f"Source: #{decision.source}"]:
            return TrackerObservation("unknown")
        facts = (
            open_facts[number]
            if open_facts is not None and number in open_facts
            else reader.evidence(row, governance=governance)
        )
        retired = (
            row.get("state") == "closed"
            and row.get("state_reason") == "not_planned"
            and facts.change is not None
        )
        if (
            not _source_qualified(governance, row, facts)
            or facts.source != f"issue:{decision.source}"
            or facts.repository_source_qualified is not True
            or facts.affected_resource_clear is not True
            or not _target_qualified(governance, number, facts, retirement=retired)
        ):
            return TrackerObservation("unknown")
        if retired and (
            facts.merged is not False
            or facts.formal_terminal is not False
            or (facts.native_pr is not None and facts.native_pr.get("state") != "closed")
            or (facts.ref is not None and facts.cleanup_clear is not True)
            or retirement_disposition(governance.repository, number, facts, reader.comments(number))
            is None
        ):
            return TrackerObservation("unknown")
        if row.get("state") == "closed" and (
            row.get("state_reason") != "completed"
            or not qualified_terminal_delivery(governance, row, facts, number)
        ):
            unfulfilled_closed = True
            continue
        matches.append(number)
    if repairs:
        if len(repairs) == 1 and not matches and not unfulfilled_closed:
            return TrackerObservation("held", repair=repairs[0])
        return TrackerObservation("unknown")
    if matches:
        return TrackerObservation("observed", tuple(matches))
    return TrackerObservation("held" if unfulfilled_closed else "absent")


def missing_followup_edges(
    decision: RequiredDefer,
    observation: TrackerObservation,
    rows: tuple[Native, ...],
    declarations: Mapping[int, tuple[int | None, ...] | None],
) -> set[int]:
    """Actual effective declarations, never guessed tracker election."""
    blocked: set[int] = set()
    if observation.status != "observed":
        return set(decision.dependents)
    matches = set(observation.matches)
    for dependent in decision.dependents:
        edges = declarations.get(dependent)
        if edges is None or not matches.intersection(edges):
            blocked.add(dependent)
    for row in rows:
        number = row.get("number")
        if type(number) is int and number in matches and row.get("state") == "open":
            edges = declarations.get(number)
            if edges is None or not set(decision.prerequisites).issubset(edges):
                blocked.add(number)
    return blocked


def _needed_skill(facts: CurrentEvidence) -> tuple[str, str] | None:
    """Ordered current facts, not a transition table or persisted state."""
    if facts.merged is True:
        if facts.canonical_complete is False or facts.archive_correction_required is True:
            # Actual missing material archive/implementation is ordinary
            # implementation work, not a mandatory refresh or finalize stage.
            return ("executor", "implementation")
        if facts.canonical_complete is True and (
            (facts.cleanup_clear is True and facts.formal_terminal is True)
            or facts.completion_actionable is True
        ):
            return ("lead", "lifecycle-finalize")
        return None
    if facts.merged is None:
        return None
    if facts.research_adequate is False:
        return ("lead", "openspec-explore")
    if facts.research_adequate is None:
        return None
    if facts.proposal_complete is False or facts.material_revision_required is True:
        return ("lead", "openspec-change")
    if facts.proposal_complete is None or facts.material_revision_required is None:
        return None
    if facts.semantic_review_pass is False:
        return ("reviewer", "openspec-review") if facts.verification_pending is False else None
    if facts.semantic_review_pass is None or facts.verification_pending is not False:
        return None
    if facts.implementation_complete is False or facts.implementation_correction_required is True:
        return ("executor", "implementation")
    if (
        facts.implementation_complete is None
        or facts.implementation_correction_required is None
        or facts.verification_pending is not False
        or facts.exact_checks_pass is None
    ):
        return None
    if facts.exact_checks_pass is False:
        return ("executor", "implementation")
    if facts.independent_review_pass is False:
        return ("reviewer", "implementation-review")
    if facts.independent_review_pass is True:
        if facts.native_pr is not None and facts.native_pr.get("draft") is True:
            return ("executor", "implementation")
        if (
            facts.merge_authorized is True
            and facts.native_pr is not None
            and facts.native_pr.get("draft") is False
        ):
            return ("executor", "merge-pr")
    return None


def choose_current_work(
    reader: NativeReader, *, experimental_bound: WorkSelection | None = None
) -> WakeResult:
    # Counterfactual only. A bound continuation is deliberately not a complete
    # global enumeration or a fresh global winner. Do not deploy this branch.
    governance = reader.governance()
    if (
        governance.repository != "royhsu-work/investment-strategy"
        or not governance.default_branch
        or re.fullmatch(r"[0-9a-f]{40}", governance.revision) is None
        or governance.revision != governance.source_revision
    ):
        return WakeResult(None, "incomplete")
    if experimental_bound is None:
        rows, enumeration = reader.issues()
        if not enumeration.complete or enumeration.observed_count != len(rows):
            return WakeResult(None, "incomplete")
    else:
        if (
            experimental_bound.repository != governance.repository
            or experimental_bound.issue_number is None
            or experimental_bound.source is None
        ):
            return WakeResult(None, "incomplete")
        bound_row = reader.issue(experimental_bound.issue_number)
        if bound_row is None or not _native_issue_matches(
            governance, bound_row, experimental_bound.issue_number
        ):
            return WakeResult(None, "incomplete")
        if bound_row.get("state") != "open":
            return WakeResult(None, "blocked")
        rows = (bound_row,)
    indexed: dict[int, Native] = {}
    created_at: dict[int, datetime] = {}
    for row in rows:
        # GitHub's Issue list includes pull requests. A PR is never an Issue
        # admission, nor may it satisfy an Issue prerequisite.
        if "pull_request" in row:
            continue
        number = row.get("number")
        created = row.get("created_at")
        if (
            type(number) is not int
            or number <= 0
            or number in indexed
            or not isinstance(created, str)
            or not _valid_timestamp(created)
            or row.get("state") != "open"
        ):
            return WakeResult(None, "incomplete")
        indexed[number] = row
        created_at[number] = datetime.fromisoformat(created.replace("Z", "+00:00"))
    open_facts: dict[int, CurrentEvidence] = {}
    declarations: dict[int, tuple[int | None, ...] | None] = {}
    closed_targets: dict[int, tuple[Native, CurrentEvidence]] = {}
    declaration_sources: dict[int, Native | None] = {}
    followups: dict[int, tuple[RequiredDefer, ...]] = {}
    retiring: set[int] = set()
    for number, row in indexed.items():
        if row.get("state") != "open":
            continue
        facts = reader.evidence(row, governance=governance)
        if facts.scope_qualified is False:
            continue
        open_facts[number] = facts
        if not _source_qualified(governance, row, facts):
            continue
        if experimental_bound is not None and (
            facts.source,
            facts.change,
            facts.pr_number,
            facts.head,
            facts.ref,
        ) != (
            experimental_bound.source,
            experimental_bound.change,
            experimental_bound.pr_number,
            experimental_bound.head,
            experimental_bound.ref,
        ):
            return WakeResult(None, "blocked")
        try:
            comments = facts.observed_comments
            if comments is None:
                comments = reader.comments(number)
            if (
                facts.change is not None
                and facts.native_pr is not None
                and facts.native_pr.get("state") == "closed"
                and facts.merged is False
                and retirement_disposition(governance.repository, number, facts, comments)
                is not None
            ):
                retiring.add(number)
            source = _dependency_declaration(governance.repository, number, comments)
            decisions = required_defers(governance.repository, number, comments)
            if decisions:
                # The existing relationship graph needs actual global population.
                # This experiment cannot infer that completeness from one Work.
                if experimental_bound is not None:
                    return WakeResult(None, "blocked")
                followups[number] = decisions
            declaration_sources[number] = source
            declarations[number] = (
                ()
                if source is None
                else parse_dependency_command(cast(str, source["body"]), number)
            )
        except ValueError:
            declarations[number] = None

    # Uniqueness of the admitted native Work/Change and linked target must
    # survive overlapping wakes. An arbitrary unqualified Issue cannot fence
    # a separately admitted work merely by mentioning its Change.
    admitted = {number: open_facts[number] for number in declarations}
    changes = Counter(facts.change for facts in admitted.values() if facts.change is not None)
    prs = Counter(facts.pr_number for facts in admitted.values() if facts.pr_number is not None)
    refs = Counter(facts.ref for facts in admitted.values() if facts.ref is not None)
    for number, facts in admitted.items():
        if (
            (facts.change is not None and changes[facts.change] > 1)
            or (facts.pr_number is not None and prs[facts.pr_number] > 1)
            or (facts.ref is not None and refs[facts.ref] > 1)
        ):
            declarations[number] = None

    # Closed history is not enumerated by this normal path. Read only exact
    # dependency targets missing from the complete open enumeration, once.
    targets = {
        target
        for dependencies in declarations.values()
        if dependencies is not None
        for target in dependencies
        if target is not None and target not in indexed
    }
    for number in sorted(targets):
        target_row = reader.issue(number)
        if target_row is None or not _native_issue_matches(governance, target_row, number):
            continue
        if target_row.get("state") == "open":
            # For a scoped read this is a known unresolved prerequisite, not
            # a contradiction of global enumeration (which was never made).
            if experimental_bound is not None:
                continue
            return WakeResult(None, "incomplete")
        if target_row.get("state") != "closed":
            continue
        facts = reader.evidence(target_row, governance=governance)
        closed_targets[number] = (target_row, facts)

    def satisfied(dependent: int, number: int | None) -> bool:
        if number is None or number not in closed_targets:
            return False
        target_row, target_facts = closed_targets[number]
        return qualified_dependency_completion(
            reader,
            governance,
            indexed[dependent],
            open_facts[dependent],
            declaration_sources.get(dependent),
            target_row,
            target_facts,
            number,
        )

    # Reachable still-admitted prerequisites of formal work take precedence
    # over ordinary preactivation work. Traversal is finite even for cycles.
    prerequisite_ids: set[int] = set()
    stack = [
        number
        for number, facts in open_facts.items()
        if facts.change is not None and facts.scope_qualified is True
    ]
    visited: set[int] = set()
    while stack:
        number = stack.pop()
        if number in visited:
            continue
        visited.add(number)
        for target in declarations.get(number) or ():
            if target is not None and target in open_facts:
                prerequisite_ids.add(target)
                stack.append(target)

    pending_followups: set[int] = set()
    held_followups: set[int] = set()
    blocked_sources: set[int] = set()
    if followups:
        try:
            population = required_population(reader)
        except (ValueError, OSError):
            population = None
        for source_number, decisions in followups.items():
            for decision in decisions:
                affected_declarations = dict(declarations)
                if population is not None:
                    for row in population:
                        dependent_number = row.get("number")
                        if (
                            type(dependent_number) is int
                            and dependent_number in decision.dependents
                            and dependent_number not in affected_declarations
                            and row.get("state") == "closed"
                        ):
                            try:
                                facts = reader.evidence(row, governance=governance)
                                if _source_qualified(governance, row, facts):
                                    affected_declarations[dependent_number] = declared_blockers(
                                        governance.repository,
                                        dependent_number,
                                        facts.observed_comments
                                        if facts.observed_comments is not None
                                        else reader.comments(dependent_number),
                                    )
                            except (ValueError, OSError, KeyError):
                                pass
                try:
                    observation = (
                        TrackerObservation("unknown")
                        if population is None
                        else observe_required_trackers(
                            reader, governance, decision, population, open_facts
                        )
                    )
                except (ValueError, OSError, KeyError):
                    observation = TrackerObservation("unknown")
                missing = missing_followup_edges(
                    decision, observation, population or (), affected_declarations
                )
                if observation.status != "observed" or missing:
                    held_followups.update(missing)
                    if (
                        observation.status == "held"
                        and observation.repair is None
                        or observation.status == "unknown"
                        and open_facts[source_number].change is not None
                    ):
                        blocked_sources.add(source_number)
                    else:
                        pending_followups.add(source_number)
                    # Even when all-state evidence is incomplete, known open
                    # matching carriers must not bypass their prerequisites.
                    if observation.status != "observed":
                        held_followups.update(
                            number
                            for number, row in indexed.items()
                            if isinstance(row.get("body"), str)
                            and decision.reference in cast(str, row["body"]).splitlines()
                        )

    # All admission, competition, declarations, target-state contradictions
    # and follow-up obligations have been observed before ranking. An
    # outcome for a less-preferred Work cannot alter the first eligible
    # selection. Qualify its dependent-specific outcome only if needed.
    ordered = sorted(
        open_facts,
        key=lambda number: (
            0 if open_facts[number].change is not None else 1 if number in prerequisite_ids else 2,
            created_at[number],
            number,
        ),
    )
    for number in ordered:
        facts = open_facts[number]
        dependencies = declarations.get(number)
        if (
            dependencies is None
            or number in held_followups
            or number in blocked_sources
            and number not in pending_followups
            or facts.human_decision_clear is not True
            or facts.affected_resource_clear is not True
            or facts.source is None
            or not _target_qualified(governance, number, facts, retirement=number in retiring)
        ):
            continue
        needed = (
            ("lead", "openspec-change" if facts.change is not None else "openspec-explore")
            if number in pending_followups or number in retiring
            else _needed_skill(facts)
        )
        if needed is None or not all(satisfied(number, target) for target in dependencies):
            continue
        role, skill = needed
        selected = WorkSelection(
            governance.repository,
            governance.revision,
            number,
            facts.change,
            role,
            skill,
            facts.source,
            facts.pr_number,
            facts.head,
            facts.base,
            facts.ref,
        )
        return WakeResult(
            selected,
            "selected",
            validation_diagnostics=facts.validation_diagnostics,
            review_context=facts.review_context,
            candidate_refusal=facts.candidate_refusal,
        )
    if open_facts or experimental_bound is not None:
        return WakeResult(None, "blocked")
    return WakeResult(None, "idle" if governance.idle_allowed else "no-work", governance.revision)
