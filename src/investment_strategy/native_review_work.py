"""Current native review evidence, not a review-transition or historical ledger."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from hashlib import sha1, sha256
from typing import TYPE_CHECKING, Literal, cast

from investment_strategy.native_github_facts import (
    github_comment_has_app_provenance,
)
from investment_strategy.scheduled_agent_archive_freshness import archive_tree_blobs
from investment_strategy.scheduled_agent_validation_resource import (
    STRICT_GATE_INPUTS,
    HistoricalGateAttempt,
    NativeQualityAttempt,
    NativeQualityJobTiming,
    NativeValidationDiagnostic,
    _task_marker_update_is_checkbox_only,
    current_gate_runs,
    current_native_strict_attempt,
    gate_input_blobs,
    historical_job_precedes,
    read_native_quality_attempt,
)
from investment_strategy.workflow_dispatch import CurrentEvidence, Native, WorkSelection

if TYPE_CHECKING:
    from investment_strategy.scheduled_agent_effects import NativeWorkWriter, NativeWriteResult
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader


@dataclass(frozen=True)
class NativePRReview:
    """Independently recorded native PR submission identity and original body digest."""

    node_id: str
    body_sha256: str


@dataclass(frozen=True)
class HistoricalGateApproval:
    """Original separately qualified gate-source and attempt evidence from the trusted host."""

    evidence: str
    strict: HistoricalGateAttempt
    quality: HistoricalGateAttempt


def _positive_identity(value: object) -> bool:
    return type(value) is int and value > 0


def _carrier_identity(value: object) -> bool:
    return type(value) is int and value >= 0


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _revision(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


@dataclass(frozen=True)
class Finding:
    """Semantic values from the independent reviewer; key is program-owned."""

    criterion: str
    expected: str
    observed: str
    locator: str
    closure: str
    subject: Literal["semantic", "implementation", "archive"]
    blocking: bool = True
    material: bool = False

    def valid(self) -> bool:
        return (
            all(
                isinstance(value, str) and value.strip()
                for value in (
                    self.criterion,
                    self.expected,
                    self.observed,
                    self.locator,
                    self.closure,
                )
            )
            and self.subject in ("semantic", "implementation", "archive")
            and type(self.blocking) is bool
            and type(self.material) is bool
            and (not self.material or self.blocking)
        )

    @property
    def key(self) -> str:
        encoded = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False).encode()
        return sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ReviewSource:
    """Existing trusted host's independently established assessment.

    Source identities are independently resolved host executions, not GitHub
    usernames or worker-authored claims. The exact native carrier is read back
    separately; its untrusted prose may not manufacture this object.
    """

    comment_id: int
    evidence: str
    author_source: str
    reviewer_source: str
    issue: int
    pr_number: int
    change: str
    base: str
    revision: str
    phase: Literal["semantic", "implementation"]
    verdict: Literal["PASS", "FINDINGS"]
    findings: tuple[str | Finding, ...] = ()
    material_question: bool = False
    integration_tree: str | None = None
    pr_review: NativePRReview | None = None
    historical_gate_approval: HistoricalGateApproval | None = None

    def valid(self) -> bool:
        return (
            _carrier_identity(self.comment_id)
            and _positive_identity(self.issue)
            and _positive_identity(self.pr_number)
            and all(
                _nonempty(value)
                for value in (self.evidence, self.author_source, self.reviewer_source, self.change)
            )
            and self.author_source != self.reviewer_source
            and _revision(self.base)
            and _revision(self.revision)
            and type(self.material_question) is bool
            and isinstance(self.findings, tuple)
            and self.verdict in ("PASS", "FINDINGS")
            and (self.verdict == "FINDINGS")
            == any(
                isinstance(item, str) or (isinstance(item, Finding) and item.blocking)
                for item in self.findings
            )
            and self.phase in ("semantic", "implementation")
            and (not self.material_question or self.verdict == "FINDINGS")
            and (
                all(isinstance(item, str) and item.strip() for item in self.findings)
                or (
                    all(
                        isinstance(item, Finding)
                        and item.valid()
                        and ((self.phase == "semantic") == (item.subject == "semantic"))
                        for item in self.findings
                    )
                    and len({item.key for item in self.findings if isinstance(item, Finding)})
                    == len(self.findings)
                    and self.material_question
                    == any(isinstance(item, Finding) and item.material for item in self.findings)
                )
            )
            and (
                self.pr_review is None
                or (
                    self.comment_id > 0
                    and bool(self.pr_review.node_id.strip())
                    and re.fullmatch(r"[0-9a-f]{64}", self.pr_review.body_sha256) is not None
                )
            )
            and (
                self.integration_tree is None
                or (self.phase == "implementation" and _revision(self.integration_tree))
            )
        )

    @property
    def typed(self) -> bool:
        return all(isinstance(item, Finding) for item in self.findings)

    @property
    def blocking_keys(self) -> frozenset[str]:
        return frozenset(
            item.key for item in self.findings if isinstance(item, Finding) and item.blocking
        )

    @property
    def material_keys(self) -> frozenset[str]:
        return frozenset(
            item.key for item in self.findings if isinstance(item, Finding) and item.material
        )

    @property
    def body(self) -> str:
        record = asdict(self)
        record["findings"] = [
            dict(asdict(item), key=item.key) if isinstance(item, Finding) else item
            for item in self.findings
        ]
        del record["comment_id"]
        del record["pr_review"]
        del record["historical_gate_approval"]
        if record["integration_tree"] is None:
            del record["integration_tree"]
        return json.dumps(record, sort_keys=True, ensure_ascii=False)


@dataclass(frozen=True)
class CorrectionSource:
    """Current author evidence, never an independent PASS."""

    comment_id: int
    evidence: str
    finding_comment_id: int
    issue: int
    pr_number: int
    change: str
    revision: str
    finding_keys: tuple[str, ...] = ()
    phase: Literal["semantic", "implementation"] | None = None
    disposition: Literal["partial", "alternative", "counterevidence"] | None = None
    author_source: str | None = None

    def valid(self) -> bool:
        return (
            _carrier_identity(self.comment_id)
            and _positive_identity(self.finding_comment_id)
            and _positive_identity(self.issue)
            and _positive_identity(self.pr_number)
            and _nonempty(self.evidence)
            and _nonempty(self.change)
            and _revision(self.revision)
            and self.phase in ("semantic", "implementation")
            and self.disposition in ("partial", "alternative", "counterevidence")
            and _nonempty(self.author_source)
            and isinstance(self.finding_keys, tuple)
            and bool(self.finding_keys)
            and all(
                isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) is not None
                for key in self.finding_keys
            )
            and len(set(self.finding_keys)) == len(self.finding_keys)
        )

    def refers_to(self, report: ReviewSource) -> bool:
        return (
            self.valid()
            and report.typed
            and (self.finding_comment_id, self.issue, self.pr_number, self.change, self.phase)
            == (report.comment_id, report.issue, report.pr_number, report.change, report.phase)
            and set(self.finding_keys) <= report.blocking_keys
            and self.author_source != report.reviewer_source
        )

    @property
    def body(self) -> str:
        record = asdict(self)
        del record["comment_id"]
        if (
            not self.finding_keys
            and self.phase is None
            and self.disposition is None
            and self.author_source is None
        ):
            for key in ("finding_keys", "phase", "disposition", "author_source"):
                del record[key]
        return json.dumps(record, sort_keys=True, ensure_ascii=False)


@dataclass(frozen=True)
class CurrentReviewContext:
    """Qualified source context for the selected owner, not current PASS."""

    reviews: tuple[ReviewSource, ...]
    corrections: tuple[CorrectionSource, ...]
    unavailable_review_ids: tuple[int, ...] = ()


def decode_review(
    body: str, *, comment_id: int, author_source: str, reviewer_source: str
) -> ReviewSource | None:
    """Decode exact native body using separately established source identities."""
    try:
        fields = json.loads(body)
        if not _positive_identity(comment_id) or not isinstance(fields, dict):
            return None
        if (
            fields.get("author_source") != author_source
            or fields.get("reviewer_source") != reviewer_source
        ):
            return None
        items = fields["findings"]
        findings: list[Finding | str] = []
        if not isinstance(items, list):
            return None
        for item in items:
            if isinstance(item, str):
                findings.append(item)
                continue
            key = item.pop("key")
            finding = Finding(**item)
            if not finding.valid() or key != finding.key:
                return None
            findings.append(finding)
        fields["findings"] = tuple(findings)
        report = ReviewSource(comment_id=comment_id, **fields)
        return report if report.valid() and report.body == body else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def decode_correction(body: str, *, comment_id: int, author_source: str) -> CorrectionSource | None:
    """Decode a typed correction, without treating carrier actor as author proof."""
    try:
        fields = json.loads(body)
        if (
            not _positive_identity(comment_id)
            or not isinstance(fields, dict)
            or fields.get("author_source") != author_source
        ):
            return None
        keys = fields["finding_keys"]
        if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
            return None
        fields["finding_keys"] = tuple(keys)
        result = CorrectionSource(comment_id=comment_id, **fields)
        return result if result.valid() and result.body == body else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def persist_review(
    writer: NativeWorkWriter,
    selected: WorkSelection,
    report: ReviewSource,
    *,
    author_source: str | None = None,
    reviewer_source: str | None = None,
) -> NativeWriteResult:
    """Persist only the host-authorized independent assessment of this candidate."""
    from investment_strategy.scheduled_agent_effects import NativeWriteResult

    phase = {"openspec-review": "semantic", "implementation-review": "implementation"}
    if (
        selected.role != "reviewer"
        or not _nonempty(author_source)
        or not _nonempty(reviewer_source)
        or (author_source, reviewer_source) != (report.author_source, report.reviewer_source)
        or phase.get(selected.skill) != report.phase
        or (
            selected.issue_number,
            selected.pr_number,
            selected.change,
            selected.base,
            selected.head,
        )
        != (report.issue, report.pr_number, report.change, report.base, report.revision)
        or report.pr_review is not None
        or report.historical_gate_approval is not None
        or not report.typed
        or not report.valid()
    ):
        return NativeWriteResult("held")
    return writer.evidence(selected, report.body, candidate_bound=True)


def persist_correction(
    writer: NativeWorkWriter,
    selected: WorkSelection,
    evidence: CorrectionSource,
    *,
    author_source: str | None = None,
) -> NativeWriteResult:
    """Publish author counterevidence for fresh review, never independent acceptance."""
    from investment_strategy.scheduled_agent_effects import NativeWriteResult

    if (
        (selected.role, selected.skill)
        not in (("executor", "implementation"), ("lead", "openspec-change"))
        or (selected.issue_number, selected.pr_number, selected.change, selected.head)
        != (evidence.issue, evidence.pr_number, evidence.change, evidence.revision)
        or not _nonempty(author_source)
        or author_source != evidence.author_source
        or not evidence.valid()
        or (selected.role == "executor" and evidence.phase != "implementation")
    ):
        return NativeWriteResult("held")
    # Use the same independently qualified review-source callback as the reader;
    # a syntactically valid reference alone confers no authority.
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

    reader = writer.reader
    if not isinstance(reader, ConnectorCurrentReader):
        return NativeWriteResult("held")
    row = reader.issue(evidence.issue)
    if row is None:
        return NativeWriteResult("held")
    reviews, _ = reader.review_evidence(row)
    matches = [report for report in reviews if report.comment_id == evidence.finding_comment_id]
    if len(matches) != 1:
        return NativeWriteResult("held")
    report = matches[0]
    if (
        not report.valid()
        or not evidence.refers_to(report)
        or _native_bound(
            reader, reader.comments(evidence.issue), evidence.issue, report.comment_id, report.body
        )
        is None
        or (
            selected.role == "lead"
            and report.phase == "implementation"
            and not set(evidence.finding_keys) <= report.material_keys
        )
        or (selected.role == "executor" and bool(set(evidence.finding_keys) & report.material_keys))
    ):
        return NativeWriteResult("held")
    if report.base != selected.base:
        if report.phase != "semantic" or selected.base is None:
            return NativeWriteResult("held")
        try:
            equivalent = _same_meaning(reader, report.base, selected.base, report.change)
        except ValueError:
            return NativeWriteResult("held")
        if not equivalent:
            return NativeWriteResult("held")
    return writer.evidence(selected, evidence.body, candidate_bound=True)


def _files(
    reader: ConnectorCurrentReader,
    revision: str,
    *,
    known_tree: tuple[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorReadUnavailable

    commit = reader.read_object(f"/git/commits/{revision}")
    tree = commit.get("tree")
    if commit.get("sha") != revision or not isinstance(tree, Mapping):
        raise ConnectorReadUnavailable("unknown commit")
    oid = tree.get("sha")
    if not isinstance(oid, str) or re.fullmatch(r"[0-9a-f]{40}", oid) is None:
        raise ConnectorReadUnavailable("unknown tree")
    if known_tree is not None and oid == known_tree[0]:
        return known_tree[1]
    raw = reader.read_object(f"/git/trees/{oid}?recursive=1")
    files = archive_tree_blobs(raw)
    if raw.get("sha") != oid or files is None:
        raise ConnectorReadUnavailable("incomplete tree")
    return files


def _same_meaning(reader: ConnectorCurrentReader, old: str, head: str, change: str) -> bool:
    if old == head:
        return True
    prefix = f"openspec/changes/{change}/"
    previous, current = _files(reader, old), _files(reader, head)

    # All active Change artifacts plus canonical meaning and semantic adapter
    # context, not just the proposal or the task checkbox count.
    def relevant(path: str) -> bool:
        return path.startswith((prefix, "openspec/specs/")) or path in (
            "openspec/config.yaml",
            # Retain the exact historical adapter address for pre-migration review evidence.
            # No old path is loaded from the current layout. Cross-layout comparisons require
            # a fresh semantic review because their relevant context keys differ.
            "agents/skills/openspec-semantic-adapter.md",
            ".agents/skills/openspec-semantic-adapter.md",
        )

    left = {path: sha for path, sha in previous.items() if relevant(path)}
    right = {path: sha for path, sha in current.items() if relevant(path)}
    task = prefix + "tasks.md"
    if left.keys() != right.keys():
        return False
    if any(left[path] != right[path] for path in left if path != task):
        return False
    return left.get(task) == right.get(task) or _task_marker_update_is_checkbox_only(
        reader.read_source(old, task), reader.read_source(head, task)
    )


def _issue_carrier(
    reader: ConnectorCurrentReader, comments: tuple[Native, ...], number: int, identity: int
) -> Native | None:
    rows = [row for row in comments if row.get("id") == identity]
    if (
        len(rows) == 1
        and rows[0].get("issue_url") == f"{reader.root}/issues/{number}"
        and isinstance(rows[0].get("created_at"), str)
    ):
        return rows[0]
    return None


def _native_bound(
    reader: ConnectorCurrentReader,
    comments: tuple[Native, ...],
    number: int,
    identity: int,
    body: str,
) -> Native | None:
    row = _issue_carrier(reader, comments, number, identity)
    if (
        row is None
        or row.get("body") != body
        or row.get("created_at") != row.get("updated_at")
        or not github_comment_has_app_provenance(
            row, actor=reader.repository.split("/")[0], app_slug="chatgpt-codex-connector"
        )
    ):
        return None
    return row


def current_reviews(
    reader: ConnectorCurrentReader,
    number: int,
    facts: CurrentEvidence,
    comments: tuple[Native, ...],
    review_sources: tuple[ReviewSource, ...],
    corrections: tuple[CorrectionSource, ...],
    *,
    historical_base: str | None = None,
    historical_merge_tree: str | None = None,
    checkpoint: bool = False,
) -> CurrentEvidence:
    """Qualify current applicability; stale PASS is never a progress marker."""
    change, head, base, branch = facts.change, facts.head, facts.base, facts.ref
    if not change or not head or not base or not branch:
        return replace(
            facts,
            semantic_review_pass=None,
            independent_review_pass=None,
            exact_checks_pass=None,
            reviewed_tree=None,
        )
    if base != (historical_base if historical_base is not None else reader.source_revision):
        return replace(
            facts,
            semantic_review_pass=None,
            independent_review_pass=None,
            exact_checks_pass=None,
            reviewed_tree=None,
        )
    # Implementation review binds the exact base and head. Semantic review
    # binds the meaning at both reviewed inputs, including applicable base
    # context absent from an unintegrated candidate. Fresh exact assessments
    # do not require reconstructing older ordered sources.
    candidates: dict[str, list[tuple[str, int, ReviewSource]]] = {
        "semantic": [],
        "implementation": [],
    }
    unordered: dict[str, list[ReviewSource]] = {"semantic": [], "implementation": []}
    meanings: dict[tuple[str, str], bool] = {}
    pr_rows: dict[int, Native] = {}

    def exact(record: ReviewSource) -> bool:
        return (record.base, record.revision) == (base, head)

    def same(old: str, new: str) -> bool:
        if old == new:
            return True
        pair = (old, new)
        if pair not in meanings:
            meanings[pair] = _same_meaning(reader, old, new, change)
        return meanings[pair]

    def carrier(record: ReviewSource) -> tuple[Native, str] | None:
        if record.pr_review is None:
            row = _issue_carrier(reader, comments, number, record.comment_id)
            return None if row is None else (row, cast(str, row["created_at"]))
        # This source corroborates a completed native submission, never
        # authorizes a new review write or qualifies a live candidate.
        if historical_base is None or facts.native_pr is None or record.revision != head:
            return None
        if record.comment_id not in pr_rows:
            pr_rows[record.comment_id] = reader.read_object(
                f"/pulls/{record.pr_number}/reviews/{record.comment_id}"
            )
        row = pr_rows[record.comment_id]
        submitted, merged = row.get("submitted_at"), facts.native_pr.get("merged_at")
        if not isinstance(submitted, str) or not isinstance(merged, str):
            return None
        try:
            submission = datetime.fromisoformat(submitted.replace("Z", "+00:00"))
            merge = datetime.fromisoformat(merged.replace("Z", "+00:00"))
        except ValueError:
            return None
        if (
            submission.tzinfo is None
            or merge.tzinfo is None
            or submission >= merge
            or submission.isoformat(timespec="seconds").replace("+00:00", "Z") != submitted
        ):
            return None
        return row, submitted

    def bound(record: ReviewSource) -> bool:
        if record.pr_review is None:
            return (
                _native_bound(reader, comments, number, record.comment_id, record.body) is not None
            )
        observed = carrier(record)
        if observed is None:
            return False
        row, _ = observed
        body = row.get("body")
        return (
            type(row.get("id")) is int
            and row.get("id") == record.comment_id
            and row.get("node_id") == record.pr_review.node_id
            and row.get("pull_request_url") == f"{reader.root}/pulls/{record.pr_number}"
            and row.get("commit_id") == record.revision
            and row.get("state") in ("COMMENTED", "APPROVED", "CHANGES_REQUESTED")
            and not (
                row.get("state") == "CHANGES_REQUESTED"
                and record.phase == "implementation"
                and record.verdict == "PASS"
            )
            and isinstance(body, str)
            and sha256(body.encode()).hexdigest() == record.pr_review.body_sha256
        )

    if historical_base is None:
        # Preserve source-bound prior assessments at their original revision.
        # They are context for fresh review, not current eligibility or PASS.
        context_reviews: dict[int, ReviewSource] = {}
        unavailable: set[int] = set()
        for record in review_sources:
            if (record.issue, record.pr_number, record.change) != (
                number,
                facts.pr_number,
                change,
            ) or record.pr_review is not None:
                continue
            if not record.valid() or not bound(record):
                unavailable.add(record.comment_id)
                continue
            previous = context_reviews.get(record.comment_id)
            if previous is not None and previous != record:
                unavailable.add(record.comment_id)
            context_reviews[record.comment_id] = record
        for identity in unavailable:
            context_reviews.pop(identity, None)
        context_corrections = tuple(
            evidence
            for evidence in corrections
            if (report := context_reviews.get(evidence.finding_comment_id)) is not None
            and evidence.refers_to(report)
            and _native_bound(reader, comments, number, evidence.comment_id, evidence.body)
            is not None
        )
        facts = replace(
            facts,
            review_context=CurrentReviewContext(
                tuple(context_reviews.values()), context_corrections, tuple(sorted(unavailable))
            ),
        )

    for record in review_sources:
        if (record.issue, record.pr_number, record.change) != (
            number,
            facts.pr_number,
            change,
        ) or record.phase not in candidates:
            continue
        if record.phase == "implementation" and not exact(record):
            continue
        if record.pr_review is not None and (historical_base is None or not exact(record)):
            continue
        observed = carrier(record)
        if observed is None:
            unordered[record.phase].append(record)
            continue
        candidates[record.phase].append((observed[1], record.comment_id, record))

    def applicable(record: ReviewSource) -> bool:
        if record.phase == "implementation":
            return exact(record)
        return same(record.revision, head) and same(record.base, base)

    def current(phase: str) -> tuple[str, int, ReviewSource] | None:
        # Evaluate newest observed sources first. A fresh complete current
        # assessment makes older ordered evidence irrelevant; do not fetch its
        # historical source merely to prove supersession.
        ordered = sorted({item[:2] for item in candidates[phase]}, reverse=True)
        for order in ordered:
            tied = {
                item[2] for item in candidates[phase] if item[:2] == order and applicable(item[2])
            }
            if not tied:
                continue
            if len(tied) != 1:
                return None
            record = next(iter(tied))
            # Numeric IDs order submissions within their own carrier, not
            # between Issue comments and PR reviews in the same second.
            if any(
                other[0] == order[0]
                and (other[2].pr_review is None) != (record.pr_review is None)
                and applicable(other[2])
                for other in candidates[phase]
            ):
                return None
            if not record.valid() or not bound(record):
                return None
            # Missing/ambiguous evidence for the exact current head remains
            # unresolved. An inherited semantic review also cannot override an
            # unorderable source of equivalent meaning. A full exact current
            # review does not depend on missing old-head comments without an
            # observed later applicable assessment.
            if any(
                exact(item) or (not exact(record) and applicable(item)) for item in unordered[phase]
            ):
                return None
            return (*order, record)
        return None

    selected = current("semantic")
    sem_pass = selected is not None and selected[2].verdict == "PASS"
    original_gate_required = historical_merge_tree is not None and any(
        record.historical_gate_approval is not None for record in review_sources
    )
    prior = current("implementation") if original_gate_required and sem_pass else None
    approval = prior[2].historical_gate_approval if prior is not None else None
    original: tuple[HistoricalGateApproval, str] | None = None
    if approval is not None:
        # A historical gate replacement is authorized by the independently
        # qualified original review, never by the candidate's own workflow.
        if (
            selected is None
            or not exact(selected[2])
            or selected[2].pr_review is None
            or prior is None
            or prior[2].pr_review is None
            or prior[2].verdict != "PASS"
            or prior[2].integration_tree != historical_merge_tree
            or not approval.evidence.strip()
            or not _historical_gate_sources(reader, head, historical_merge_tree)
        ):
            return replace(facts, independent_review_pass=False, exact_checks_pass=None)
        original = approval, prior[0]
    current_runs = None
    if original is None:
        try:
            current_runs = current_gate_runs(reader, head=head, branch=branch) or {}
        except (ValueError, OSError):
            current_runs = {}
    strict_attempt = current_native_strict_attempt(
        reader,
        repository=reader.repository,
        base=base,
        head=head,
        branch=branch,
        historical=(original[0].strict, original[1]) if original is not None else None,
        proofs=reader.gate_proofs,
        current_runs=current_runs,
    )

    strict = False if isinstance(strict_attempt, NativeValidationDiagnostic) else strict_attempt

    def has_correction(
        prior: tuple[str, int, ReviewSource], keys: frozenset[str] | None = None
    ) -> bool:
        if prior[2].pr_review is not None:
            return False
        covered: set[str] = set()
        for evidence in corrections:
            if (
                evidence.issue,
                evidence.pr_number,
                evidence.change,
                evidence.revision,
                evidence.finding_comment_id,
            ) != (number, facts.pr_number, change, head, prior[2].comment_id):
                continue
            row = _native_bound(reader, comments, number, evidence.comment_id, evidence.body)
            if row is not None and (cast(str, row["created_at"]), evidence.comment_id) > prior[:2]:
                report = prior[2]
                if not report.typed:
                    if not evidence.finding_keys:
                        return True
                elif evidence.refers_to(report):
                    covered.update(evidence.finding_keys)
        required = prior[2].blocking_keys if keys is None else keys
        return prior[2].typed and required <= covered

    sem_finding = (
        selected is not None and selected[2].verdict == "FINDINGS" and not has_correction(selected)
    )
    facts = replace(
        facts,
        semantic_review_pass=sem_pass,
        independent_review_pass=False,
        reviewed_tree=None,
        exact_checks_pass=False,
        implementation_correction_required=False,
        verification_pending=strict is None,
        validation_diagnostics=(
            (strict_attempt,) if isinstance(strict_attempt, NativeValidationDiagnostic) else ()
        ),
        material_revision_required=(
            True if sem_finding or strict is False else facts.material_revision_required
        ),
    )
    if not sem_pass or strict is not True or facts.material_revision_required is not False:
        return facts

    # Observe an applicable attempt even before implementation completion.
    # Incomplete candidates retain their existing eligibility and gate state;
    # the attempt supplies evidence to the selected owner, never completion.
    quality_attempt = (
        None
        if checkpoint and historical_base is None
        else current_quality_attempt(
            reader,
            base=base,
            head=head,
            branch=branch,
            historical=(original[0].quality, original[1]) if original is not None else None,
            current_runs=current_runs,
        )
    )
    if quality_attempt is not None:
        facts = replace(facts, validation_diagnostics=(quality_attempt,))

    if not original_gate_required:
        prior = current("implementation")
    if prior is not None and prior[2].verdict == "FINDINGS":
        record = prior[2]
        if record.material_question and (selected is None or selected[:2] <= prior[:2]):
            if has_correction(prior, record.material_keys if record.typed else None):
                return replace(facts, semantic_review_pass=False)
            return replace(facts, material_revision_required=True)
        corrected = has_correction(
            prior, record.blocking_keys - record.material_keys if record.typed else None
        )
        # A new exact head is independently assessed without carrying an old
        # head finding as a progress gate. Same-head evidence can resolve the
        # author-side investigation without a dummy commit.
        if not corrected:
            return replace(facts, implementation_correction_required=True)
    if facts.implementation_complete is not True:
        return facts
    quality = quality_attempt.gate_verdict if quality_attempt is not None else None
    passed = prior is not None and prior[2].verdict == "PASS"
    conflict = facts.native_pr is not None and facts.native_pr.get("mergeable") is False
    return replace(
        facts,
        exact_checks_pass=quality,
        verification_pending=quality is None,
        independent_review_pass=passed,
        reviewed_tree=prior[2].integration_tree if passed and prior is not None else None,
        implementation_correction_required=conflict,
        merge_authorized=(
            facts.merge_authorized
            if facts.native_pr is not None and facts.native_pr.get("mergeable") is True
            else None
        ),
    )


def _source_blob(source: str) -> str:
    raw = source.encode()
    return sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()


def _historical_gate_sources(
    reader: ConnectorCurrentReader,
    head: str,
    merged_tree: str | None,
) -> bool:
    """Bind all exact gate inputs to the original approved actual integration tree."""
    if merged_tree is None:
        return False
    raw = reader.read_object(f"/git/trees/{merged_tree}?recursive=1")
    files = archive_tree_blobs(raw)
    if raw.get("sha") != merged_tree or files is None:
        return False
    target = _files(reader, head, known_tree=(merged_tree, files))
    return all(
        path in files
        and target.get(path) == files[path]
        and _source_blob(reader.read_source(head, path)) == files[path]
        for path in (*STRICT_GATE_INPUTS, ".github/workflows/quality.yml")
    )


def current_quality_attempt(
    reader: ConnectorCurrentReader,
    *,
    base: str,
    head: str,
    branch: str,
    historical: tuple[HistoricalGateAttempt, str] | None = None,
    current_runs: Mapping[str, Mapping[str, object]] | None = None,
) -> NativeQualityAttempt | None:
    """Use the mature native attempt owner, preserving source-bound evidence for TDD."""
    path = ".github/workflows/quality.yml"
    try:
        if historical is None:
            trusted = gate_input_blobs(reader, base, (path,))
            if trusted is None or gate_input_blobs(reader, head, (path,)) != trusted:
                return None
            workflow_blob = trusted[0]
            runs = (
                current_runs
                if current_runs is not None
                else current_gate_runs(reader, head=head, branch=branch)
            )
            current = runs.get(path) if runs is not None else None
            if current is None:
                return None
            run_id, run_attempt, event = (
                current.get("id"),
                current.get("run_attempt"),
                current.get("event"),
            )
            if (
                type(run_id) is not int
                or type(run_attempt) is not int
                or not isinstance(event, str)
            ):
                return None
        else:
            current = None
            original, _ = historical
            if not original.valid_for(head):
                return None
            trusted = gate_input_blobs(reader, original.definition_revision, (path,))
            if trusted is None:
                return None
            workflow_blob = trusted[0]
            run_id, run_attempt, event = original.run_id, original.run_attempt, original.event
        timing: list[NativeQualityJobTiming] = []
        result = read_native_quality_attempt(
            reader.repository,
            "",
            revision=head,
            branch=branch,
            workflow_blob=workflow_blob,
            run_id=run_id,
            run_attempt=run_attempt,
            event=event,
            read=lambda _repo, _token, path: reader.read_object("/" + path),
            log_read=lambda _repo, _token, job: reader.read_text(f"/actions/jobs/{job}/logs"),
            observe_terminal_job=timing.append if historical is not None else None,
            proofs=reader.gate_proofs,
            current_run=current,
        )
        if historical is not None and (
            result.job_id != historical[0].job_id
            or result.definition_revision != historical[0].definition_revision
            or len(timing) != 1
            or not historical_job_precedes(
                timing[0].started_at, timing[0].completed_at, historical[1]
            )
        ):
            return None
        return result
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        return None


def current_quality(
    reader: ConnectorCurrentReader,
    *,
    base: str,
    head: str,
    branch: str,
    historical: tuple[HistoricalGateAttempt, str] | None = None,
) -> bool | None:
    attempt = current_quality_attempt(
        reader, base=base, head=head, branch=branch, historical=historical
    )
    return attempt.gate_verdict if attempt is not None else None
