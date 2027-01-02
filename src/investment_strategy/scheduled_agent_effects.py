"""Single native affected-source persistence owner."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from pathlib import PurePosixPath
from typing import Literal, Protocol, cast
from urllib.parse import quote

from investment_strategy.native_closing_preflight import (
    MergePresentationInput,
    MergeStrategy,
    evaluate_native_closing_preflight,
    explicit_merge_presentation,
)
from investment_strategy.native_github_facts import (
    exact_merge_commit_matches,
    github_comment_has_app_provenance,
    github_pr_has_nonclosing_issue_link,
    github_pr_identity_is_coherent,
)
from investment_strategy.scheduled_agent_work_mode_wake import (
    ConnectorCurrentReader,
    ConnectorReadUnavailable,
    connector_failure,
    invocation_reads,
)
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    FollowUpRelation,
    Native,
    NativeReader,
    RejectedCandidate,
    RequiredDefer,
    TrackerObservation,
    WakeResult,
    WorkSelection,
    _dependency_declaration,
    _native_issue_matches,
    _source_qualified,
    _split_dependency_command,
    _target_qualified,
    declared_blockers,
    missing_followup_edges,
    observe_required_trackers,
    parse_dependency_command,
    parse_issue_change,
    qualified_dependency_completion,
    qualified_terminal_delivery,
    required_defers,
    required_population,
    retirement_candidate_context,
    retirement_disposition,
)

_SHA = re.compile(r"^[0-9a-f]{40}$")


def _is_nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _valid_repo_path(value: object) -> bool:
    if not _is_nonempty_string(value):
        return False
    path = PurePosixPath(cast(str, value))
    return not path.is_absolute() and ".." not in path.parts and "." not in path.parts


def _valid_branch(value: object) -> bool:
    return (
        _is_nonempty_string(value)
        and not cast(str, value).startswith("refs/")
        and ".." not in cast(str, value)
        and "//" not in cast(str, value)
    )


def _source_branch(change: object) -> str | None:
    if not isinstance(change, str) or change in {"", "unset"}:
        return None
    branch = f"agent/{change}"
    return branch if _valid_branch(branch) else None


def _candidate_branch(selected: WorkSelection) -> str | None:
    # An already observed native carrier retains its exact ref. New work
    # without a native target uses the ordinary canonical Change branch.
    # The writer always requalifies this same affected ref before mutation.
    branch = selected.ref or _source_branch(selected.change)
    return branch if selected.change is not None and _valid_branch(branch) else None


@dataclass(frozen=True)
class NativeWriteObservation:
    """Exact affected request and actual evidence of its refusal."""

    operation: str
    predicate: str
    entered: bool
    request: Mapping[str, object]
    authority_data: Mapping[str, object]


@dataclass(frozen=True)
class NativeWriteResult:
    status: Literal["observed", "absent", "unknown", "held"]
    identity: str | int | None = None
    # Raw observable connector response after caller-side credential redaction.
    response: Mapping[str, object] | None = None
    error_kind: str | None = None
    evidence_ids: tuple[int, ...] = ()
    observation: NativeWriteObservation | None = None
    # Verified effects from this call, even when the next effect is held or unknown.
    completed_effects: tuple[dict[str, object], ...] = ()


def with_completed_effects(
    result: NativeWriteResult, effects: tuple[dict[str, object], ...]
) -> NativeWriteResult:
    """Carry observed partial effects through the existing result and refusal packet."""
    completed = effects + result.completed_effects
    observation = result.observation
    if observation is not None and (completed or "completed_effects" in observation.authority_data):
        observation = replace(
            observation,
            authority_data={**observation.authority_data, "completed_effects": completed},
        )
    return replace(result, completed_effects=completed, observation=observation)


@dataclass(frozen=True)
class NativeFileEdit:
    path: str
    expected_blob: str | None
    content: str | None


def candidate_file_request(files: tuple[NativeFileEdit, ...]) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "path": item.path,
            "expected_blob": item.expected_blob,
            "intended_content_sha256": (
                hashlib.sha256(item.content.encode()).hexdigest()
                if item.content is not None
                else None
            ),
        }
        for item in files
    )


def candidate_refusal(
    selected: WorkSelection,
    operation: str,
    predicate: str,
    request: Mapping[str, object],
    authority_data: Mapping[str, object],
    *,
    result: NativeWriteResult | None = None,
    entered: bool = False,
) -> NativeWriteResult:
    """Preserve established local facts on the existing public return contract."""
    return replace(
        result if result is not None else NativeWriteResult("held"),
        observation=NativeWriteObservation(
            operation=operation,
            predicate=predicate,
            entered=entered,
            request=request,
            authority_data={
                "selected": asdict(selected),
                "branch": _candidate_branch(selected),
                **authority_data,
            },
        ),
    )


@dataclass(frozen=True)
class NativeTreeEdit:
    """Exact immutable Git leaf delta; optional bytes for a newly merged blob."""

    path: str
    before: tuple[str, str, str] | None
    after: tuple[str, str, str] | None
    content: str | None = None


@dataclass(frozen=True)
class NativeIntegration:
    """Exact trusted-host Git resolution input, subject to existing writer authority."""

    base: str
    merge_base: str
    tree: str
    resolution_paths: tuple[str, ...]
    tree_edits: tuple[NativeTreeEdit, ...] = ()


@dataclass(frozen=True)
class _IntegrationPreimage:
    """Transient exact native tree, with immutable materialization if needed."""

    tree: str
    leaves: Mapping[str, tuple[str, str, str]]
    base_tree: str | None = None
    pending_edits: tuple[NativeTreeEdit, ...] = ()


class NativeResourceReader(NativeReader, Protocol):
    def read_object(self, path: str) -> Native: ...
    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]: ...


def observe_native_branch(reader: NativeResourceReader, branch: str) -> str | None:
    # A complete native matching-ref collection establishes exact absence,
    # even where prefix lookalikes exist. Incomplete/unsupported inventory
    # falls back to the existing fail-closed observation path.
    if isinstance(reader, ConnectorCurrentReader):
        complete, head = reader.matching_branch(branch)
        if complete:
            return head
    # An inaccessible individual ref/404 alone is not.
    try:
        ref = reader.read_object(f"/git/ref/heads/{quote(branch, safe='/')}")
    except (ValueError, OSError):
        ref = None
    if ref is not None:
        obj = ref.get("object")
        if (
            ref.get("ref") != f"refs/heads/{branch}"
            or not isinstance(obj, Mapping)
            or obj.get("type") != "commit"
            or not _valid_sha(obj.get("sha"))
        ):
            raise ValueError("unqualified exact native ref")
        return cast(str, obj["sha"])
    rows = reader.read_collection("/branches?", "name")
    matches = [row for row in rows if row.get("name") == branch]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("ambiguous ref")
    commit = matches[0].get("commit")
    value = commit.get("sha") if isinstance(commit, Mapping) else None
    if not _valid_sha(value):
        raise ValueError("unknown ref")
    return cast(str, value)


def qualified_owner_decision_source(
    reader: NativeResourceReader, repository: str, number: int, decision_id: int
) -> bool:
    """Actual exact immutable same-source decision; semantic approval belongs to Lead."""
    comments = [row for row in reader.comments(number) if row.get("id") == decision_id]
    if len(comments) != 1:
        return False
    raw = comments[0]
    owner = repository.split("/")[0]
    user = raw.get("user")
    return (
        raw.get("issue_url") == f"https://api.github.com/repos/{repository}/issues/{number}"
        and isinstance(user, Mapping)
        and user.get("login") == owner
        and raw.get("author_association") == "OWNER"
        and isinstance(raw.get("body"), str)
        and bool(cast(str, raw["body"]).strip())
        and isinstance(raw.get("created_at"), str)
        and raw.get("created_at") == raw.get("updated_at")
        and (
            github_comment_has_app_provenance(raw, actor=owner, app_slug="chatgpt-codex-connector")
            or "performed_via_github_app" in raw
            and raw["performed_via_github_app"] is None
        )
    )


def observe_candidate_withdrawal(
    reader: NativeResourceReader,
    repository: str,
    number: int,
    pr_number: int,
    head: str,
    branch: str,
    decision_id: int,
    governance: CurrentGovernance,
    *,
    cleaned_ref: bool = False,
) -> NativeWriteResult:
    """Exact shared withdrawal preimage and native closed-unmerged observation."""
    if not qualified_owner_decision_source(reader, repository, number, decision_id):
        return NativeWriteResult("held")
    pr = reader.read_object(f"/pulls/{pr_number}")
    if (
        pr.get("number") != pr_number
        or branch == governance.default_branch
        or github_pr_identity_is_coherent(
            pr,
            repository=repository,
            issue_number=number,
            default_branch=governance.default_branch,
        )
        != (branch, head)
        or pr.get("merged") is not False
        or "merged_at" not in pr
        or pr["merged_at"] is not None
    ):
        return NativeWriteResult("unknown")
    actual_ref = observe_native_branch(reader, branch)
    if pr.get("state") == "closed" and _is_nonempty_string(pr.get("closed_at")):
        if actual_ref == head or (cleaned_ref and actual_ref is None):
            return NativeWriteResult("observed", pr_number)
        return NativeWriteResult("unknown")
    if (
        actual_ref == head
        and pr.get("state") == "open"
        and "closed_at" in pr
        and pr["closed_at"] is None
    ):
        return NativeWriteResult("absent")
    return NativeWriteResult("unknown")


@dataclass(frozen=True)
class EffectAuthorizationContext:
    """Finite selected-source authorization request; never a durable grant."""

    selection: WorkSelection
    issue: Native
    evidence: CurrentEvidence
    operation: str
    payload: Native
    evidence_scope: Literal["review-record", "candidate-content", "full"]


@dataclass(frozen=True)
class EffectAuthorizer:
    """Explicit Host migration: a factual review record is not gate approval.

    Other effects retain their original complete current evidence until their
    authority contract can be qualified independently. Passing an ordinary
    callback retains the complete v1 contract.
    """

    decide: Callable[[EffectAuthorizationContext], bool]

    @staticmethod
    def scope(
        selected: WorkSelection,
        operation: str,
        data: Native,
    ) -> Literal["review-record", "candidate-content", "full"]:
        from investment_strategy.native_review_work import decode_review

        if (
            selected.role == "executor"
            and selected.skill == "implementation"
            and operation
            in ("create_blob", "create_tree", "create_commit", "create_branch", "update_ref")
        ):
            return "candidate-content"
        if operation != "add_comment_to_issue" or selected.role != "reviewer":
            return "full"
        phase = {"openspec-review": "semantic", "implementation-review": "implementation"}
        if selected.skill not in phase or not isinstance(body := data.get("comment"), str):
            return "full"
        try:
            raw = json.loads(body)
            if not isinstance(raw, Mapping):
                return "full"
            authors = raw.get("author_source"), raw.get("reviewer_source")
            if not all(isinstance(item, str) and item for item in authors):
                return "full"
            report = decode_review(
                body,
                comment_id=1,
                author_source=cast(str, authors[0]),
                reviewer_source=cast(str, authors[1]),
            )
            if (
                report is not None
                and report.typed
                and report.phase == phase[selected.skill]
                and (report.issue, report.pr_number, report.change, report.base, report.revision)
                == (
                    selected.issue_number,
                    selected.pr_number,
                    selected.change,
                    selected.base,
                    selected.head,
                )
            ):
                return "review-record"
        except (ValueError, TypeError):
            pass
        return "full"

    def __call__(
        self,
        selected: WorkSelection,
        row: Native,
        facts: CurrentEvidence,
        operation: str,
        data: Native,
    ) -> bool:
        return self.decide(
            EffectAuthorizationContext(
                selected, row, facts, operation, data, self.scope(selected, operation, data)
            )
        )


class NativeWorkWriter:
    """One native persistence boundary; no selector, carrier or durable workflow state.

    The host supplies the existing native reader, Connector operation executor,
    and current domain authority. The latter qualifies an exact operation and
    its data against observed scope, substantive Human input, and relevant
    resource-specific competition; it is not an instruction from a worker.
    """

    def __init__(
        self,
        reader: NativeResourceReader,
        execute: Callable[[str, dict[str, object]], Mapping[str, object]],
        authorize: Callable[[WorkSelection, Native, CurrentEvidence, str, Native], bool],
        ref_update_protected: Callable[[WorkSelection, str, str | None], bool] | None = None,
        authorize_idle_intake: Callable[[WakeResult, str, Native], bool] | None = None,
        merge_protected: Callable[[WorkSelection, str], bool] | None = None,
    ) -> None:
        self.reader = reader
        self.execute = execute
        self.authorize = authorize
        # None preimage means qualified create-only behavior / protected
        # absence; the Connector's create_branch can also update a ref.
        self.ref_update_protected = ref_update_protected
        self.authorize_idle_intake = authorize_idle_intake
        # Head precondition on the merge Connector is not base CAS. This
        # capability must be established from actual narrow native protection
        # or the existing qualified Publisher, not the worker's result.
        self.merge_protected = merge_protected

    def _read_governance(self) -> CurrentGovernance | None:
        try:
            return self.reader.governance()
        except ConnectorReadUnavailable:
            # Reader already exhausted its bounded GET policy and preserved
            # each observed failure. Unknown authority never becomes absence.
            return None

    def _source(
        self,
        selected: WorkSelection,
        *,
        allow_closed: bool = False,
        activation_after: str | None = None,
        withdrawal_readback: RejectedCandidate | None = None,
        live_review: bool = True,
        candidate_content: bool = False,
    ) -> tuple[CurrentGovernance, Native, CurrentEvidence] | None:
        number = selected.issue_number
        if number is None:
            return None
        row: Native | None
        if isinstance(self.authorize, EffectAuthorizer) and isinstance(
            self.reader, ConnectorCurrentReader
        ):
            current = self.reader.effect_source(
                number, live_review=live_review, candidate_content=candidate_content
            )
            if current is None:
                return None
            governance, row, facts = current
        else:
            governance = self.reader.governance()
            if (
                governance.repository != selected.repository
                or governance.revision != governance.source_revision
            ):
                return None
            row = self.reader.issue(number)
            if (
                row is None
                or not _native_issue_matches(governance, row, number)
                or row.get("state") not in (("open", "closed") if allow_closed else ("open",))
            ):
                return None
            facts = self.reader.evidence(row, governance=governance, live_review=live_review)
        if (
            row is None
            or governance.repository != selected.repository
            or governance.revision != governance.source_revision
            or not _native_issue_matches(governance, row, number)
            or row.get("state") not in (("open", "closed") if allow_closed else ("open",))
        ):
            return None
        historical = False
        if withdrawal_readback is not None:
            prior = facts.rejected_candidate
            target = (
                withdrawal_readback.pr_number,
                withdrawal_readback.head,
                withdrawal_readback.ref,
            )
            historical = (
                prior is not None
                and (prior.pr_number, prior.head, prior.ref) == target
                and prior.decision_id == withdrawal_readback.decision_id
            ) or (
                (facts.pr_number, facts.head, facts.ref) == target
                and facts.native_ref_sha == withdrawal_readback.head
                and facts.native_pr is not None
                and facts.native_pr.get("state") == "closed"
                and facts.native_pr.get("merged") is False
            )
        if (
            not _source_qualified(governance, row, facts)
            or facts.source != selected.source
            or (
                facts.change != selected.change
                and not (
                    selected.change is None
                    and activation_after is not None
                    and row.get("body") == activation_after
                    and facts.change == parse_issue_change(activation_after)
                )
            )
            or (
                not historical
                and (
                    facts.affected_resource_clear is not True
                    or (selected.ref is not None and facts.ref != selected.ref)
                    or (
                        selected.change is not None
                        and facts.ref not in (None, _candidate_branch(selected))
                    )
                )
            )
        ):
            return None
        return governance, row, facts

    def _depends_clear(
        self,
        governance: CurrentGovernance,
        number: int,
        *,
        dependent_source: tuple[Native, CurrentEvidence] | None = None,
        observed_comments: tuple[Native, ...] | None = None,
    ) -> bool:
        declaration = _dependency_declaration(
            governance.repository,
            number,
            self.reader.comments(number) if observed_comments is None else observed_comments,
        )
        if declaration is None:
            return True
        blockers = parse_dependency_command(cast(str, declaration["body"]), number)
        if not blockers:
            return True
        if dependent_source is None:
            dependent = self.reader.issue(number)
            if dependent is None:
                return False
            dependent_facts = self.reader.evidence(
                dependent, governance=governance, live_review=False
            )
        else:
            # Reuse only the affected source observed for this qualification,
            # not the selection or an earlier consequential effect's facts.
            dependent, dependent_facts = dependent_source
        for target in blockers:
            if target is None:
                return False
            row = self.reader.issue(target)
            if row is None or row.get("state") != "closed":
                return False
            facts = self.reader.evidence(row, governance=governance)
            if not qualified_dependency_completion(
                self.reader, governance, dependent, dependent_facts, declaration, row, facts, target
            ):
                return False
        return True

    def _perform(
        self,
        selected: WorkSelection,
        operation: str,
        parameters: dict[str, object],
        observe: Callable[[], NativeWriteResult],
        *,
        authority_data: Native | None = None,
        allow_closed: bool = False,
        dependency_command: bool = False,
        followup_relation: bool = False,
        activation_after: str | None = None,
        expected_base: str | None = None,
        expected_candidate: bool = False,
        withdrawal_readback: RejectedCandidate | None = None,
        expected_merge_tree: str | None = None,
        before_write: Callable[[], NativeWriteResult] | None = None,
        observe_source: Callable[
            [tuple[CurrentGovernance, Native, CurrentEvidence]], NativeWriteResult
        ]
        | None = None,
        observe_comments: Callable[[tuple[Native, ...]], NativeWriteResult] | None = None,
        prepared_source: tuple[CurrentGovernance, Native, CurrentEvidence] | None = None,
    ) -> NativeWriteResult:
        """Observe exact effect, then fresh authorize absence, write once, read back."""
        try:
            source = (
                prepared_source
                if prepared_source is not None
                else self._source(
                    selected,
                    allow_closed=allow_closed,
                    activation_after=activation_after,
                    withdrawal_readback=withdrawal_readback,
                    live_review=not (
                        isinstance(self.authorize, EffectAuthorizer)
                        and expected_candidate
                        and self.authorize.scope(selected, operation, parameters) == "review-record"
                    ),
                    candidate_content=(
                        isinstance(self.authorize, EffectAuthorizer)
                        and self.authorize.scope(selected, operation, parameters)
                        == "candidate-content"
                    ),
                )
            )
            if source is None:
                return NativeWriteResult("held")
            governance, row, facts = source
            if expected_base is not None and governance.revision != expected_base:
                return NativeWriteResult("unknown")
            if expected_candidate and (
                selected.head is None
                or selected.pr_number is None
                or (facts.head, facts.pr_number, facts.base)
                != (selected.head, selected.pr_number, selected.base)
                or facts.native_ref_sha != facts.head
                or facts.merged is not False
            ):
                return NativeWriteResult("unknown")
            if expected_merge_tree is not None:
                from investment_strategy.scheduled_agent_merge_acceptance import current_commit_tree

                if (
                    selected.head is None
                    or not all(
                        value is True
                        for value in (
                            facts.semantic_review_pass,
                            facts.implementation_complete,
                            facts.independent_review_pass,
                            facts.exact_checks_pass,
                            facts.merge_authorized,
                        )
                    )
                    or facts.reviewed_tree not in (None, expected_merge_tree)
                    or facts.reviewed_tree is None
                    and current_commit_tree(self.reader, selected.head) != expected_merge_tree
                ):
                    return NativeWriteResult("held")
            if (
                isinstance(self.authorize, EffectAuthorizer)
                and self.authorize.scope(selected, operation, parameters) == "candidate-content"
                and facts.merged is False
                and facts.proposal_complete is True
                and (
                    facts.semantic_review_pass is not True
                    or facts.verification_pending is not False
                    or facts.material_revision_required is not False
                )
            ):
                return NativeWriteResult("held")
            initial_comments = facts.observed_comments
            if observe_comments is not None and initial_comments is not None:
                before = observe_comments(initial_comments)
            else:
                before = observe_source(source) if observe_source is not None else observe()
            if facts.change != selected.change and before.status != "observed":
                # Reentry recognizes only the exact already-persisted activation,
                # never uses the post-activation source to authorize a new write.
                return NativeWriteResult("unknown")
            if before.status in ("unknown", "held"):
                return before
            if (
                withdrawal_readback is not None
                and (
                    facts.affected_resource_clear is not True
                    or facts.ref != selected.ref
                    or (facts.native_pr is not None and facts.native_pr.get("state") == "closed")
                )
                and before.status != "observed"
            ):
                # A historical identity permits only actual readback, never
                # interpreting reopened or uncertain history as missing effect.
                return NativeWriteResult("unknown")
            number = selected.issue_number
            if number is None:
                return NativeWriteResult("held")
            consequential = operation in (
                "mark_pull_request_ready_for_review",
                "merge_pull_request",
            )
            publication_boundary = expected_base is not None or (
                operation == "update_issue" and parameters.get("state") == "closed"
            )

            def possible_human_input(comments: tuple[Native, ...]) -> tuple[tuple[int, str], ...]:
                # Compare relevant raw identity, even if history is ambiguous.
                # The host, not this mechanical check, dispositions its meaning.
                def fields(row: Native, names: tuple[str, ...]) -> dict[str, object]:
                    return {name: row[name] for name in names if name in row}

                observed = []
                for comment in comments:
                    app = comment.get("performed_via_github_app")
                    if (
                        isinstance(app, Mapping)
                        and isinstance(app.get("slug"), str)
                        and app["slug"]
                    ):
                        continue
                    # Preserve missing fields distinctly from explicit nulls,
                    # including malformed identity representations.
                    relevant = fields(
                        comment,
                        (
                            "id",
                            "issue_url",
                            "body",
                            "created_at",
                            "updated_at",
                            "author_association",
                            "user",
                            "performed_via_github_app",
                        ),
                    )
                    user = relevant.get("user")
                    if isinstance(user, Mapping):
                        relevant["user"] = fields(user, ("login",))
                    if isinstance(app, Mapping):
                        app_identity = fields(app, ("slug", "id", "owner"))
                        owner = app_identity.get("owner")
                        if isinstance(owner, Mapping):
                            app_identity["owner"] = fields(owner, ("login",))
                        relevant["performed_via_github_app"] = app_identity
                    # Native enumeration validates unique IDs. Snapshot only
                    # these related fields, not mutable transport metadata.
                    observed.append(
                        (cast(int, comment["id"]), json.dumps(relevant, sort_keys=True))
                    )
                return tuple(sorted(observed))

            human_before = (
                possible_human_input(
                    initial_comments
                    if initial_comments is not None
                    else self.reader.comments(number)
                )
                if (publication_boundary or isinstance(self.authorize, EffectAuthorizer))
                and before.status == "absent"
                else None
            )
            data = parameters if authority_data is None else authority_data
            if not self.authorize(selected, row, facts, operation, data):
                return NativeWriteResult("held")
            if before.status == "observed":
                return before
            if row.get("state") != "open":
                return NativeWriteResult("held")

            def same_authorized_gate(current: CurrentEvidence) -> bool:
                # A fresh gate association or owner disposition is not an
                # authorization grant for a different evidence projection.
                return current.human_decision_clear is True and all(
                    getattr(current, field) == getattr(facts, field)
                    for field in (
                        "semantic_review_pass",
                        "independent_review_pass",
                        "exact_checks_pass",
                        "reviewed_tree",
                        "merge_authorized",
                        "verification_pending",
                        "material_revision_required",
                        "implementation_correction_required",
                        "validation_diagnostics",
                        "review_context",
                    )
                )

            post_source = None
            typed = isinstance(self.authorize, EffectAuthorizer)
            candidate_content = (
                typed and EffectAuthorizer.scope(selected, operation, data) == "candidate-content"
            )
            if typed and (consequential or candidate_content):
                post_source = self._source(selected, candidate_content=candidate_content)
                if post_source is None or post_source[0] != governance:
                    return NativeWriteResult("held")
                if not same_authorized_gate(post_source[2]):
                    return NativeWriteResult("held")
            if typed:
                current_row = (
                    post_source[1] if post_source is not None else self.reader.issue(number)
                )
                if current_row is None or any(
                    current_row.get(key) != row.get(key)
                    for key in (
                        "number",
                        "url",
                        "body",
                        "state",
                        "user",
                        "performed_via_github_app",
                    )
                ):
                    return NativeWriteResult("held")
            if (
                not dependency_command or followup_relation
            ) and facts.human_decision_clear is not True:
                return NativeWriteResult("held")
            # The qualified owner may have used additional current observations;
            # verify the exact affected preimage again, never a different winner.
            comments = self.reader.comments(number) if observe_comments is not None else None
            latest = (
                observe_comments(comments)
                if comments is not None and observe_comments is not None
                else (
                    observe_source(post_source)
                    if post_source is not None and observe_source is not None
                    else observe()
                )
            )
            if latest.status != "absent":
                return latest
            if (
                expected_candidate
                and operation != "merge_pull_request"
                and (
                    selected.pr_number is None
                    or selected.head is None
                    or selected.base is None
                    or selected.ref is None
                    or self._branch_head(selected.ref) != selected.head
                    or not self._candidate_pr_target(
                        selected,
                        self.reader.read_object(f"/pulls/{selected.pr_number}"),
                        selected.head,
                        selected.base,
                        governance,
                    )
                )
            ):
                return NativeWriteResult("unknown")
            if not dependency_command or followup_relation or human_before is not None:
                if comments is None and (consequential or human_before is not None):
                    comments = self.reader.comments(number)
                if human_before is not None and (
                    comments is None or possible_human_input(comments) != human_before
                ):
                    return NativeWriteResult("held")
                if (not dependency_command or followup_relation) and not self._depends_clear(
                    governance, number, observed_comments=comments
                ):
                    return NativeWriteResult("held")
                if consequential and not self._required_followups_complete(
                    governance, number, observed_comments=comments
                ):
                    return NativeWriteResult("held")
            if before_write is not None:
                boundary = before_write()
                if boundary.status != "absent":
                    return boundary
                if typed and consequential:
                    # Protection is an external authority callback, not a
                    # guarantee that CI, review or Human authority stayed
                    # unchanged while it ran. Reuse positive exact proof only
                    # after freshly requalifying applicability.
                    final_source = self._source(selected)
                    if (
                        final_source is None
                        or final_source[0] != governance
                        or not same_authorized_gate(final_source[2])
                        or final_source[1].get("state") != "open"
                        or final_source[1].get("body") != row.get("body")
                    ):
                        return NativeWriteResult("held")
                    final_comments = final_source[2].observed_comments
                    if (
                        final_comments is None
                        or human_before is not None
                        and possible_human_input(final_comments) != human_before
                        or not self._depends_clear(
                            governance, number, observed_comments=final_comments
                        )
                        or not self._required_followups_complete(
                            governance, number, observed_comments=final_comments
                        )
                    ):
                        return NativeWriteResult("held")
                    final = (
                        observe_source(final_source) if observe_source is not None else observe()
                    )
                    if final.status != "absent":
                        return final
            if (expected_base is not None or isinstance(self.authorize, EffectAuthorizer)) and (
                self.reader.governance() != governance
            ):
                return NativeWriteResult("unknown")
        except (OSError, ValueError):
            return NativeWriteResult("unknown")
        return self._write_once(operation, parameters, observe)

    def _write_once(
        self,
        operation: str,
        parameters: dict[str, object],
        observe: Callable[[], NativeWriteResult],
    ) -> NativeWriteResult:
        response = None
        with suppress(OSError, ValueError):
            response = self.execute(operation, parameters)
        try:
            result = observe()
            kind = None
            if response is not None and response.get("isError") is True:
                diagnostic = response
                body = response.get("body")
                if (
                    operation in ("create_branch", "update_ref")
                    and isinstance(body, str)
                    and body
                    and not body.lstrip().startswith(("{", "[", '"'))
                ):
                    # The native ref response may expose the diagnostic as
                    # plain text. Normalize only this classifier input; retain
                    # the original response and its request identity unchanged.
                    diagnostic = {**response, "body": {"message": body}}
                kind = connector_failure(diagnostic)[0]
            if (
                result.status == "absent"
                and response is not None
                and response.get("isError") is False
            ):
                # A reported success contradicts an absent postcondition.
                # Do not replay a potentially delayed or reversed write.
                result = NativeWriteResult("unknown")
            result = replace(result, response=response, error_kind=kind)
            if result.status == "observed" and operation in (
                "create_branch",
                "update_ref",
                "create_pull_request",
            ):
                return with_completed_effects(
                    result, ({"operation": operation, "identity": result.identity},)
                )
            return result
        except (OSError, ValueError):
            return NativeWriteResult("unknown", response=response)

    def _semantic_comments(
        self,
        selected: WorkSelection,
        body: str,
        *,
        disposition: bool = False,
        observed_comments: tuple[Native, ...] | None = None,
    ) -> NativeWriteResult:
        number = selected.issue_number
        if number is None:
            return NativeWriteResult("held")
        ids: list[int] = []
        comments = self.reader.comments(number) if observed_comments is None else observed_comments
        for row in comments:
            actual = row.get("body")
            if (
                disposition
                and isinstance(actual, str)
                and actual.startswith(("no-go:", "no-change:"))
                and actual != body
            ):
                # Distinct disposition is a different fact; no generic
                # preference/chronology may silently resolve the conflict.
                return NativeWriteResult("unknown")
            if actual != body:
                continue
            identity = row.get("id")
            if (
                type(identity) is not int
                or identity <= 0
                or identity in ids
                or row.get("issue_url")
                != f"https://api.github.com/repos/{selected.repository}/issues/{number}"
                or not github_comment_has_app_provenance(
                    row,
                    actor=selected.repository.split("/")[0],
                    app_slug="chatgpt-codex-connector",
                )
            ):
                return NativeWriteResult("unknown")
            ids.append(identity)
        if not ids:
            return NativeWriteResult("absent")
        # Physical duplicate POSTs of identical qualified semantic evidence
        # have one logical meaning, with every native observed ID preserved.
        return NativeWriteResult("observed", min(ids), evidence_ids=tuple(sorted(ids)))

    def evidence(
        self, selected: WorkSelection, body: str, *, candidate_bound: bool = False
    ) -> NativeWriteResult:
        number = selected.issue_number
        if number is None or not body.strip() or body.lstrip().startswith("Blocked by:"):
            return NativeWriteResult("held")

        return self._perform(
            selected,
            "add_comment_to_issue",
            {"repo_full_name": selected.repository, "pr_number": number, "comment": body},
            lambda: self._semantic_comments(selected, body),
            expected_base=selected.base if candidate_bound else None,
            expected_candidate=candidate_bound,
            observe_comments=lambda comments: self._semantic_comments(
                selected, body, observed_comments=comments
            ),
        )

    def _branch_head(self, branch: str) -> str | None:
        return observe_native_branch(self.reader, branch)

    def _tree(self, tree: str) -> dict[str, tuple[str, str, str]]:
        row = self.reader.read_object(f"/git/trees/{tree}?recursive=1")
        entries = row.get("tree")
        if (
            row.get("sha") != tree
            or row.get("truncated") is not False
            or not isinstance(entries, list)
        ):
            raise ValueError("incomplete tree")
        result = {}
        for entry in entries:
            if not isinstance(entry, Mapping):
                raise ValueError("invalid tree entry")
            path, kind, mode, sha = (entry.get(k) for k in ("path", "type", "mode", "sha"))
            if not _valid_repo_path(path) or not _valid_sha(sha) or not isinstance(mode, str):
                raise ValueError("invalid tree identity")
            if kind == "tree":
                continue
            if kind not in ("blob", "commit") or path in result:
                raise ValueError("ambiguous tree entry")
            result[cast(str, path)] = (cast(str, kind), mode, cast(str, sha))
        return result

    def _candidate_needs_integration(self, parent: str, base: str, previous: Native) -> bool:
        """Only actual native ancestry, never PR metadata, establishes containment."""
        from investment_strategy.scheduled_agent_merge_acceptance import native_contains

        if parent == base:
            return False
        parents = previous.get("parents")
        if isinstance(parents, list) and any(
            isinstance(item, Mapping) and item.get("sha") == base for item in parents
        ):
            return False
        return not native_contains(self.reader, base, parent)

    def _candidate_changes(
        self,
        selected: WorkSelection,
        parent: str,
        tree: str,
        commit: str,
        test_only: bool,
        integration: NativeIntegration | None,
    ) -> tuple[tuple[str, ...], str | None, _IntegrationPreimage | None] | NativeWriteResult:
        if not all(_valid_sha(value) for value in (parent, tree, commit)):
            raise ValueError("invalid candidate identity")
        revision = self.reader.read_object(f"/git/commits/{commit}")
        actual_tree = revision.get("tree")
        if (
            revision.get("sha") == commit
            and isinstance(actual_tree, Mapping)
            and _valid_sha(actual_tree.get("sha"))
            and actual_tree["sha"] != tree
        ):
            return candidate_refusal(
                selected,
                "save_candidate",
                "candidate_commit_tree",
                {"parent": parent, "tree": tree, "commit": commit, "test_only": test_only},
                {"observed": {"tree": actual_tree["sha"]}},
            )
        previous = self.reader.read_object(f"/git/commits/{parent}")
        parent_tree = previous.get("tree")
        if (
            previous.get("sha") != parent
            or not isinstance(parent_tree, Mapping)
            or not _valid_sha(parent_tree.get("sha"))
        ):
            raise ValueError("candidate parent/tree mismatch")
        base = selected.revision
        needs_integration = self._candidate_needs_integration(parent, base, previous)
        after = self._tree(tree)
        if self._candidate_revision_matches(revision, commit, parent, tree):
            if integration is not None or needs_integration:
                raise ValueError("candidate requires exact current-base integration ancestry")
            before = self._tree(cast(str, parent_tree["sha"]))
            return self._changed_scope(selected, before, after, test_only), None, None
        if (
            not needs_integration
            or selected.head != parent
            or selected.revision != base
            or base == parent
            or not self._candidate_revision_matches(revision, commit, parent, tree, base)
        ):
            raise ValueError("unqualified candidate integration")
        gov = self.reader.governance()
        if gov.revision != base:
            raise ValueError("current integration base moved")
        integrated = self._native_integration_tree(selected, parent, base, gov, integration)
        deployed = self._tree(self._commit_tree(base))
        changes = self._integrated_scope(selected, integrated.leaves, after, deployed, test_only)
        return changes, base, integrated

    def _commit_tree(self, revision: str) -> str:
        from investment_strategy.scheduled_agent_merge_acceptance import current_commit_tree

        return current_commit_tree(self.reader, revision)

    def _native_integration_tree(
        self,
        selected: WorkSelection,
        head: str,
        base: str,
        gov: CurrentGovernance,
        integration: NativeIntegration | None = None,
    ) -> _IntegrationPreimage:
        if selected.pr_number is None:
            source = self._source(selected)
            facts = source[2] if source is not None else None
            if (
                facts is None
                or facts.rejected_candidate is None
                or facts.pr_number is not None
                or facts.head != head
                or facts.native_ref_sha != head
                or integration is None
            ):
                raise ValueError("missing qualified unlinked replacement")
            prepared = self._resolved_integration_tree(selected, head, base, integration)
            # No linked PR preview exists yet. Independently compare the complete
            # three native trees and preserve actual partial and deployed leaves.
            common = self._tree(self._commit_tree(integration.merge_base))
            partial = self._tree(self._commit_tree(head))
            deployed = self._tree(self._commit_tree(base))
            expected = dict(deployed)
            for path in common.keys() | partial.keys():
                old, authored, current = common.get(path), partial.get(path), deployed.get(path)
                if authored == old:
                    continue
                self._candidate_path_scope(selected, (path,), False)
                if current not in (old, authored):
                    raise ValueError("conflicting partial replacement content")
                if authored is None:
                    expected.pop(path, None)
                else:
                    expected[path] = authored
            if prepared.leaves != expected:
                raise ValueError("partial replacement integration loses or adds material")
            return prepared
        if selected.issue_number is None:
            raise ValueError("missing native integration target")
        pr = self.reader.read_object(f"/pulls/{selected.pr_number}")
        preview = pr.get("merge_commit_sha")
        identity = github_pr_identity_is_coherent(
            pr,
            repository=selected.repository,
            issue_number=selected.issue_number,
            default_branch=gov.default_branch,
        )
        if (
            pr.get("number") != selected.pr_number
            or pr.get("state") != "open"
            or pr.get("merged") is not False
            or identity is None
            or identity[0] != _candidate_branch(selected)
        ):
            raise ValueError("unavailable native integration target")
        if integration is not None:
            return self._resolved_integration_tree(selected, head, base, integration)
        if pr.get("mergeable") is not True or not _valid_sha(preview):
            raise ValueError("unavailable native integration preview")
        native = self.reader.read_object(f"/git/commits/{preview}")
        raw = native.get("tree")
        if (
            not isinstance(raw, Mapping)
            or not _valid_sha(raw.get("sha"))
            or not exact_merge_commit_matches(
                native,
                revision=cast(str, preview),
                default=base,
                head=head,
                tree=cast(str, raw["sha"]),
            )
        ):
            raise ValueError("unqualified native integration preview")
        tree = cast(str, raw["sha"])
        return _IntegrationPreimage(tree, self._tree(tree))

    def _resolved_integration_tree(
        self,
        selected: WorkSelection,
        head: str,
        base: str,
        integration: NativeIntegration,
    ) -> _IntegrationPreimage:
        """Verify native object identities; existing authority qualifies actual Git resolution."""
        paths = integration.resolution_paths
        if (
            integration.base != base
            or not _valid_sha(integration.merge_base)
            or not _valid_sha(integration.tree)
            or not paths
            or len(paths) != len(set(paths))
            or any(not _valid_repo_path(path) for path in paths)
        ):
            raise ValueError("unqualified integration resolution")
        compare = self.reader.read_object(f"/compare/{head}...{base}")
        origin, ancestor = compare.get("base_commit"), compare.get("merge_base_commit")
        if (
            not isinstance(origin, Mapping)
            or origin.get("sha") != head
            or not isinstance(ancestor, Mapping)
            or ancestor.get("sha") != integration.merge_base
        ):
            raise ValueError("unqualified integration common ancestor")
        source = self._tree(self._commit_tree(head))
        base_tree = self._commit_tree(base)
        deployed = self._tree(base_tree)
        common = self._tree(self._commit_tree(integration.merge_base))
        manifest = integration.tree_edits
        expected = dict(deployed)
        if manifest:
            known = set(source.values()) | set(deployed.values()) | set(common.values())
            names = tuple(edit.path for edit in manifest)
            if len(names) != len(set(names)):
                raise ValueError("ambiguous integration manifest")
            for edit in manifest:
                if (
                    not _valid_repo_path(edit.path)
                    or expected.get(edit.path) != edit.before
                    or edit.before == edit.after
                ):
                    raise ValueError("integration preimage mismatch")
                if edit.after is None:
                    if edit.content is not None:
                        raise ValueError("invalid integration deletion")
                    expected.pop(edit.path)
                else:
                    if (
                        not isinstance(edit.after, tuple)
                        or len(edit.after) != 3
                        or edit.after[0] not in ("blob", "commit")
                        or not isinstance(edit.after[1], str)
                        or not _valid_sha(edit.after[2])
                    ):
                        raise ValueError("invalid integrated leaf identity")
                    if edit.content is not None:
                        raw = edit.content.encode()
                        blob = hashlib.sha1(
                            f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False
                        ).hexdigest()
                        if (
                            edit.after[0] != "blob"
                            or edit.after[2] != blob
                            or edit.after[1] not in ("100644", "100755", "120000")
                        ):
                            raise ValueError("unqualified integrated blob bytes")
                    elif edit.after not in known:
                        raise ValueError("unqualified integrated native leaf")
                    expected[edit.path] = edit.after
        try:
            resolved = self._tree(integration.tree)
        except (ValueError, OSError):
            if not manifest:
                raise
            # Creating the same content-addressed object is idempotent even
            # if its earlier presence is unknown. No mutable ref is moved.
            resolved = expected
            pending = manifest
        else:
            if manifest and resolved != expected:
                raise ValueError("native integrated tree differs from actual Git manifest")
            pending = ()
        for path in paths:
            if (
                path not in source
                and path not in deployed
                and path not in common
                and path not in resolved
            ):
                raise ValueError("resolution path has no native source")
            # Lead may restore same-Change artifacts, but resolution outside
            # that scope cannot author a replacement for deployed content.
            # Choosing exact current default resolves obsolete conflicting
            # historical branch content without creating a canonical edit.
            if resolved.get(path) != deployed.get(path):
                self._candidate_path_scope(selected, (path,), False)
        return _IntegrationPreimage(integration.tree, resolved, base_tree, pending)

    def _materialize_integration_preimage(
        self,
        selected: WorkSelection,
        parent: str,
        base: str,
        preimage: _IntegrationPreimage,
        integration: NativeIntegration | None,
        changed: tuple[str, ...],
        test_only: bool,
        completed_effects: list[dict[str, object]],
        prepared: tuple[Native, CurrentEvidence],
    ) -> NativeWriteResult:
        if not preimage.pending_edits:
            return NativeWriteResult("observed", preimage.tree)
        if integration is None or preimage.base_tree is None:
            return NativeWriteResult("held")
        intent = {
            "parent": parent,
            "tree": preimage.tree,
            "integration_base": base,
            "integrated_tree": preimage.tree,
            "changed_paths": changed,
            "test_only": test_only,
            **self._integration_authority(integration),
        }
        elements = []
        for edit in preimage.pending_edits:
            if edit.content is not None and edit.after is not None:
                result = self._ensure_blob(
                    selected, edit.after[2], edit.content, intent, completed_effects, prepared
                )
                if result.status != "observed":
                    return result
            entry = edit.after or edit.before
            if entry is None:
                return NativeWriteResult("held")
            elements.append(
                {
                    "path": edit.path,
                    "type": entry[0],
                    "mode": entry[1],
                    "sha": edit.after[2] if edit.after is not None else None,
                }
            )
        result = self._object_write(
            selected,
            "create_tree",
            {
                "repository_full_name": selected.repository,
                "base_tree_sha": preimage.base_tree,
                "tree_elements": elements,
            },
            intent,
            prepared,
        )
        if result.status == "held":
            return result
        try:
            if (
                result.identity not in (None, preimage.tree)
                or self._tree(preimage.tree) != preimage.leaves
            ):
                return NativeWriteResult("unknown", response=result.response)
        except (OSError, ValueError):
            return NativeWriteResult("unknown", response=result.response)
        completed_effects.append({"operation": "create_tree", "identity": preimage.tree})
        return NativeWriteResult("observed", preimage.tree, result.response)

    @staticmethod
    def _integration_authority(integration: NativeIntegration | None) -> Native:
        if integration is None:
            return {}
        return {
            "integration_merge_base": integration.merge_base,
            "integration_resolution_paths": integration.resolution_paths,
            "integration_tree_edits": tuple(asdict(edit) for edit in integration.tree_edits),
        }

    def _integrated_scope(
        self,
        selected: WorkSelection,
        before: Mapping[str, tuple[str, str, str]],
        after: Mapping[str, tuple[str, str, str]],
        deployed: Mapping[str, tuple[str, str, str]],
        test_only: bool,
    ) -> tuple[str, ...]:
        changes = tuple(
            sorted(
                path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
            )
        )
        if test_only and not changes:
            raise ValueError("test-only candidate has no authored test content")
        archive = (
            r"^openspec/changes/archive/\d{4}-\d{2}-\d{2}-" + re.escape(selected.change or "") + "/"
        )
        for path in changes:
            if (
                not test_only
                and selected.role == "lead"
                and selected.change is not None
                and path not in deployed
                and path not in after
                and re.match(archive, path)
            ):
                # Restore only this Change's unmerged archive artifact;
                # deployed archive history cannot be removed by Lead.
                continue
            self._candidate_path_scope(selected, (path,), test_only)
        return changes

    @staticmethod
    def _candidate_revision_matches(
        revision: Native, commit: str, parent: str, tree: str, additional_parent: str | None = None
    ) -> bool:
        target_tree = revision.get("tree")
        parents = revision.get("parents")
        return (
            revision.get("sha") == commit
            and isinstance(target_tree, Mapping)
            and target_tree.get("sha") == tree
            and isinstance(parents, list)
            and len(parents) == (1 if additional_parent is None else 2)
            and isinstance(parents[0], Mapping)
            and parents[0].get("sha") == parent
            and (
                additional_parent is None
                or isinstance(parents[1], Mapping)
                and parents[1].get("sha") == additional_parent
            )
        )

    def _changed_scope(
        self,
        selected: WorkSelection,
        before: Mapping[str, tuple[str, str, str]],
        after: Mapping[str, tuple[str, str, str]],
        test_only: bool,
    ) -> tuple[str, ...]:
        changed = tuple(
            sorted(
                path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
            )
        )
        self._candidate_path_scope(selected, changed, test_only)
        return changed

    def _candidate_path_scope(
        self, selected: WorkSelection, changed: tuple[str, ...], test_only: bool
    ) -> None:
        prefix = f"openspec/changes/{selected.change}/"
        if not changed or selected.change is None:
            raise ValueError("no candidate content")
        for path in changed:
            if (
                test_only
                and (
                    selected.role != "executor"
                    or not path.startswith("tests/")
                    or not path.endswith(".py")
                )
                or selected.role == "lead"
                and not path.startswith(prefix)
                or selected.role == "executor"
                and path.startswith("openspec/changes/")
                and not path.startswith(prefix)
                and not re.match(
                    rf"^openspec/changes/archive/\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(selected.change)}/",
                    path,
                )
                or selected.role not in ("lead", "executor")
            ):
                raise ValueError("candidate outside permitted scope")

    def _prepare_candidate_objects(
        self,
        selected: WorkSelection,
        expected_base: str,
        integration_base: str | None,
    ) -> tuple[Native, CurrentEvidence] | None:
        """Qualify the finite validated candidate preparation, not publication."""
        candidate_content = (
            isinstance(self.authorize, EffectAuthorizer)
            and self.authorize.scope(selected, "create_tree", {}) == "candidate-content"
        )
        source = self._source(selected, candidate_content=candidate_content)
        if source is None or selected.issue_number is None:
            return None
        gov, row, facts = source
        if (
            candidate_content
            and facts.merged is False
            and facts.proposal_complete is True
            and (
                facts.semantic_review_pass is not True
                or facts.verification_pending is not False
                or facts.material_revision_required is not False
            )
        ):
            return None
        if (
            gov.revision != expected_base
            or facts.human_decision_clear is not True
            or (integration_base is not None and facts.head != selected.head)
            or not self._depends_clear(
                gov,
                selected.issue_number,
                dependent_source=(row, facts),
                observed_comments=facts.observed_comments,
            )
        ):
            return None
        return row, facts

    def _object_write(
        self,
        selected: WorkSelection,
        operation: str,
        params: dict[str, object],
        intent: Native,
        prepared: tuple[Native, CurrentEvidence],
    ) -> NativeWriteResult:
        """Check the exact prepared payload; immutable construction cannot move a ref."""
        try:
            row, facts = prepared
            if not self.authorize(selected, row, facts, operation, {**params, **intent}):
                return NativeWriteResult("held")
            response = self.execute(operation, params)
        except (OSError, ValueError):
            return NativeWriteResult("unknown")
        payload = response.get("structuredContent")
        sha = payload.get("sha") if isinstance(payload, Mapping) else None
        return NativeWriteResult(
            "observed" if _valid_sha(sha) else "unknown",
            cast(str | None, sha) if _valid_sha(sha) else None,
            response,
        )

    def _ensure_blob(
        self,
        selected: WorkSelection,
        sha: str,
        content: str,
        intent: Native,
        completed_effects: list[dict[str, object]],
        prepared: tuple[Native, CurrentEvidence],
    ) -> NativeWriteResult:
        def matches() -> bool:
            value = self.reader.read_object(f"/git/blobs/{sha}")
            data = value.get("content")
            return (
                value.get("sha") == sha
                and value.get("encoding") == "base64"
                and isinstance(data, str)
                and base64.b64decode(data) == content.encode()
            )

        try:
            return NativeWriteResult("observed", sha) if matches() else NativeWriteResult("unknown")
        except (OSError, ValueError):
            pass
        result = self._object_write(
            selected,
            "create_blob",
            {"repository_full_name": selected.repository, "content": content, "encoding": "utf-8"},
            intent,
            prepared,
        )
        if result.status == "held":
            return result
        try:
            if result.identity not in (None, sha) or not matches():
                return NativeWriteResult("unknown", response=result.response)
        except (OSError, ValueError):
            return NativeWriteResult("unknown", response=result.response)
        completed_effects.append({"operation": "create_blob", "identity": sha})
        return NativeWriteResult("observed", sha, result.response)

    def _remaining_candidate(
        self,
        selected: WorkSelection,
        parent: str,
        current: str | None,
        gov: CurrentGovernance,
    ) -> bool:
        """An actual settled PR with genuinely remaining approved work."""
        from investment_strategy.scheduled_agent_merge_acceptance import native_contains

        if (
            (selected.role, selected.skill) != ("executor", "implementation")
            or selected.pr_number is None
            or selected.head is None
            or parent != gov.revision
            or current not in (None, selected.head)
        ):
            return False
        source = self._source(selected, live_review=False)
        if source is None:
            return False
        facts = source[2]
        return (
            facts.pr_number == selected.pr_number
            and facts.head == selected.head
            and facts.merged is True
            and (facts.canonical_complete is False or facts.archive_correction_required is True)
            and native_contains(self.reader, selected.head, parent)
        )

    def materialize_candidate(
        self,
        selected: WorkSelection,
        *,
        parent: str,
        tree: str,
        files: tuple[NativeFileEdit, ...],
        message: str,
        test_only: bool = False,
        integration: NativeIntegration | None = None,
    ) -> NativeWriteResult:
        with invocation_reads(self.reader):
            completed_effects: list[dict[str, object]] = []
            result = self._materialize_candidate(
                selected,
                parent=parent,
                tree=tree,
                files=files,
                message=message,
                test_only=test_only,
                integration=integration,
                completed_effects=completed_effects,
            )
            return with_completed_effects(result, tuple(completed_effects))

    def _materialize_candidate(
        self,
        selected: WorkSelection,
        *,
        parent: str,
        tree: str,
        files: tuple[NativeFileEdit, ...],
        message: str,
        test_only: bool,
        integration: NativeIntegration | None,
        completed_effects: list[dict[str, object]],
    ) -> NativeWriteResult:
        branch = _candidate_branch(selected)
        if branch is None or not message.strip() or not _valid_sha(parent) or not _valid_sha(tree):
            return NativeWriteResult("held")
        repo = selected.repository
        last_response: Native | None = None
        try:
            gov = self.reader.governance()
            current = self._branch_head(branch)
            remaining = self._remaining_candidate(selected, parent, current, gov)
            integration_base = None
            integrated_tree = None
            preimage = None
            if not remaining and selected.head not in (None, parent):
                return NativeWriteResult("held")
            prior = self.reader.read_object(f"/git/commits/{parent}")
            old = prior.get("tree")
            if (
                prior.get("sha") != parent
                or not isinstance(old, Mapping)
                or not _valid_sha(old.get("sha"))
            ):
                return NativeWriteResult("unknown")
            needs_integration = self._candidate_needs_integration(parent, gov.revision, prior)
            if integration is not None and not needs_integration:
                return NativeWriteResult("held")
            if not remaining and needs_integration:
                if selected.head != parent or selected.revision != gov.revision or current is None:
                    return NativeWriteResult("held")
                integration_base = gov.revision
                preimage = self._native_integration_tree(
                    selected, parent, integration_base, gov, integration
                )
                integrated_tree = preimage.tree
            if current is None and parent != gov.revision:
                return NativeWriteResult("held")
            old_tree = integrated_tree or cast(str, old["sha"])
            before = preimage.leaves if preimage is not None else self._tree(old_tree)
            expected = dict(before)
            paths = tuple(edit.path for edit in files)
            if len(set(paths)) != len(paths) or any(not _valid_repo_path(path) for path in paths):
                return NativeWriteResult("held")
            if integrated_tree is None:
                self._candidate_path_scope(selected, paths, test_only)
            elements: list[dict[str, object]] = []
            blobs: dict[str, str] = {}
            for edit in files:
                existing = before.get(edit.path)
                if (
                    (existing[2] if existing else None) != edit.expected_blob
                    or existing is not None
                    and existing[:2] != ("blob", "100644")
                ):
                    return candidate_refusal(
                        selected,
                        "materialize_candidate",
                        "file_preimage",
                        {
                            "parent": parent,
                            "tree": tree,
                            "files": candidate_file_request(files),
                            "message": message,
                            "test_only": test_only,
                        },
                        {
                            "observed_ref": current,
                            "preimage_tree": old_tree,
                            "observed": {"path": edit.path, "leaf": existing},
                        },
                    )
                if edit.content is None:
                    if existing is None:
                        return NativeWriteResult("held")
                    expected.pop(edit.path)
                    sha = None
                else:
                    raw = edit.content.encode()
                    sha = hashlib.sha1(
                        f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False
                    ).hexdigest()
                    blobs[sha] = edit.content
                    expected[edit.path] = ("blob", "100644", sha)
                elements.append({"path": edit.path, "type": "blob", "mode": "100644", "sha": sha})
            if integrated_tree is None:
                if before == expected:
                    return NativeWriteResult("held")
                changed = self._changed_scope(selected, before, expected, test_only)
            else:
                deployed = self._tree(self._commit_tree(gov.revision))
                changed = self._integrated_scope(selected, before, expected, deployed, test_only)
            if current not in (None, parent) and not remaining:
                candidate = self.reader.read_object(f"/git/commits/{current}")
                if (
                    candidate.get("message") != message
                    or not self._candidate_revision_matches(
                        candidate, current, parent, tree, integration_base
                    )
                    or self._tree(tree) != expected
                ):
                    return NativeWriteResult("unknown")
                return self._save_candidate_ref(
                    selected,
                    parent=parent,
                    tree=tree,
                    commit=current,
                    test_only=test_only,
                    changes=changed,
                    integration_base=integration_base,
                    integrated_tree=integrated_tree,
                    integration=integration,
                )
            if self.ref_update_protected is None or not self.ref_update_protected(
                selected, branch, current
            ):
                return NativeWriteResult("held")
            prepared = self._prepare_candidate_objects(selected, gov.revision, integration_base)
            if prepared is None:
                return NativeWriteResult("held")
            if preimage is not None and integration_base is not None:
                ready = self._materialize_integration_preimage(
                    selected,
                    parent,
                    integration_base,
                    preimage,
                    integration,
                    changed,
                    test_only,
                    completed_effects,
                    prepared,
                )
                if ready.status != "observed":
                    return ready
            intent = {
                "branch": branch,
                "parent": parent,
                "tree": tree,
                "changed_paths": paths,
                "test_only": test_only,
                "integration_base": integration_base,
                "integrated_tree": integrated_tree,
                **self._integration_authority(integration),
            }
            # Blobs and trees are immutable content-addressed data. Rewriting
            # equivalent bytes cannot move a ref or publish an extra semantic
            # effect; after response loss read their known content identity.
            tree_elements = elements
            if preimage is None:
                tree_elements = []
                for element in elements:
                    entry = dict(element)
                    entry_sha = entry.get("sha")
                    if isinstance(entry_sha, str) and entry_sha in blobs:
                        del entry["sha"]
                        entry["content"] = blobs[entry_sha]
                    tree_elements.append(entry)
            else:
                for sha, content in blobs.items():
                    result = self._ensure_blob(
                        selected, sha, content, intent, completed_effects, prepared
                    )
                    last_response = result.response
                    if result.status != "observed":
                        return result
            tree_entered = False
            try:
                observed_tree = self._tree(tree)
            except (OSError, ValueError):
                result = self._object_write(
                    selected,
                    "create_tree",
                    {
                        "repository_full_name": repo,
                        "base_tree_sha": old_tree,
                        "tree_elements": tree_elements,
                    },
                    intent,
                    prepared,
                )
                last_response = result.response
                if result.status == "held":
                    return result
                if result.identity not in (None, tree):
                    return NativeWriteResult("unknown", response=result.response)
                observed_tree = self._tree(tree)
                tree_entered = True
            if observed_tree != expected:
                return NativeWriteResult("unknown")
            if tree_entered:
                completed_effects.append({"operation": "create_tree", "identity": tree})
            if preimage is None:
                for sha, content in blobs.items():
                    value = self.reader.read_object(f"/git/blobs/{sha}")
                    encoded = value.get("content")
                    if (
                        value.get("sha") != sha
                        or value.get("encoding") != "base64"
                        or not isinstance(encoded, str)
                        or base64.b64decode(encoded) != content.encode()
                    ):
                        return NativeWriteResult("unknown")
            params: dict[str, object] = {
                "repository_full_name": repo,
                "parent_sha": parent,
                "tree_sha": tree,
                "message": message,
            }
            if integration_base is not None:
                params["additional_parent_shas"] = [integration_base]
            result = self._object_write(selected, "create_commit", params, intent, prepared)
            last_response = result.response
            if result.status != "observed" or not isinstance(result.identity, str):
                # A lost commit response cannot prove an unattached object SHA.
                # No mutable ref was advanced. A subsequent fresh invocation
                # may create an equivalent new object after observing the ref.
                return result
            commit = result.identity
            native = self.reader.read_object(f"/git/commits/{commit}")
            if native.get("message") != message or not self._candidate_revision_matches(
                native, commit, parent, tree, integration_base
            ):
                return NativeWriteResult("unknown", response=result.response)
            completed_effects.append({"operation": "create_commit", "identity": commit})
            return self._save_candidate_ref(
                selected,
                parent=parent,
                tree=tree,
                commit=commit,
                test_only=test_only,
                changes=changed,
                integration_base=integration_base,
                integrated_tree=integrated_tree,
                integration=integration,
            )
        except (OSError, ValueError):
            return NativeWriteResult("unknown", response=last_response)

    def save_candidate(
        self,
        selected: WorkSelection,
        *,
        parent: str,
        tree: str,
        commit: str,
        test_only: bool = False,
        integration: NativeIntegration | None = None,
    ) -> NativeWriteResult:
        with invocation_reads(self.reader):
            completed_effects: list[dict[str, object]] = []
            result = self._save_candidate(
                selected,
                parent=parent,
                tree=tree,
                commit=commit,
                test_only=test_only,
                integration=integration,
                completed_effects=completed_effects,
            )
            return with_completed_effects(result, tuple(completed_effects))

    def _save_candidate(
        self,
        selected: WorkSelection,
        *,
        parent: str,
        tree: str,
        commit: str,
        test_only: bool,
        integration: NativeIntegration | None,
        completed_effects: list[dict[str, object]],
    ) -> NativeWriteResult:
        if _candidate_branch(selected) is None:
            return NativeWriteResult("held")
        try:
            checked = self._candidate_changes(
                selected, parent, tree, commit, test_only, integration
            )
            if isinstance(checked, NativeWriteResult):
                return checked
            changes, integration_base, preimage = checked
            if preimage is not None and integration_base is not None and preimage.pending_edits:
                prepared = self._prepare_candidate_objects(
                    selected, integration_base, integration_base
                )
                if prepared is None:
                    return NativeWriteResult("held")
                ready = self._materialize_integration_preimage(
                    selected,
                    parent,
                    integration_base,
                    preimage,
                    integration,
                    changes,
                    test_only,
                    completed_effects,
                    prepared,
                )
                if ready.status != "observed":
                    return ready
            integrated_tree = preimage.tree if preimage is not None else None
        except (OSError, ValueError):
            return NativeWriteResult("unknown")
        return self._save_candidate_ref(
            selected,
            parent=parent,
            tree=tree,
            commit=commit,
            test_only=test_only,
            changes=changes,
            integration_base=integration_base,
            integrated_tree=integrated_tree,
            integration=integration,
        )

    def _save_candidate_ref(
        self,
        selected: WorkSelection,
        *,
        parent: str,
        tree: str,
        commit: str,
        test_only: bool,
        changes: tuple[str, ...],
        integration_base: str | None = None,
        integrated_tree: str | None = None,
        integration: NativeIntegration | None = None,
    ) -> NativeWriteResult:
        """Advance only the affected ref after actual immutable object qualification."""
        branch = _candidate_branch(selected)
        if branch is None:
            return NativeWriteResult("held")
        try:
            prepared = (
                self._source(
                    selected,
                    candidate_content=(
                        isinstance(self.authorize, EffectAuthorizer)
                        and self.authorize.scope(selected, "update_ref", {}) == "candidate-content"
                    ),
                )
                if isinstance(self.reader, ConnectorCurrentReader)
                else None
            )
            if prepared is None:
                governance = self.reader.governance()
                existing = self._branch_head(branch)
            else:
                governance, _, facts = prepared
                existing = facts.native_ref_sha
            remaining = self._remaining_candidate(selected, parent, existing, governance)
            # A settlement-domain qualification may itself invoke Host
            # callbacks. In that unusual recovery case reobserve before
            # entering _perform, rather than lend earlier observations.
            can_share = prepared is not None and not (
                (selected.role, selected.skill) == ("executor", "implementation")
                and selected.pr_number is not None
                and selected.head is not None
                and parent == governance.revision
                and existing in (None, selected.head)
            )
            if integration_base is not None and integration_base != governance.revision:
                return NativeWriteResult("unknown")
            if not remaining and (
                selected.head not in (None, parent)
                or (integration_base is None and selected.base not in (None, governance.revision))
            ):
                return NativeWriteResult("held")
            if existing is None and parent != governance.revision:
                return NativeWriteResult("held")
            if existing not in (None, parent, commit) and not remaining:
                return NativeWriteResult("unknown")
        except (OSError, ValueError):
            return NativeWriteResult("unknown")

        def classify(current: str | None, pr: Native | None) -> NativeWriteResult:
            if (
                selected.pr_number is not None
                and not remaining
                and (
                    pr is None
                    or pr.get("number") != selected.pr_number
                    or current is None
                    or not self._candidate_pr_target(
                        selected,
                        pr,
                        current,
                        governance.revision,
                        governance,
                    )
                )
            ):
                return NativeWriteResult("unknown")
            if current == commit:
                return NativeWriteResult("observed", commit)
            if current == existing:
                if self.ref_update_protected is None or not self.ref_update_protected(
                    selected, branch, current
                ):
                    return NativeWriteResult("held")
                return NativeWriteResult("absent")
            return NativeWriteResult("unknown")

        def observe() -> NativeWriteResult:
            current = self._branch_head(branch)
            pr = (
                self.reader.read_object(f"/pulls/{selected.pr_number}")
                if selected.pr_number is not None and not remaining
                else None
            )
            return classify(current, pr)

        params: dict[str, object] = {
            "repository_full_name": selected.repository,
            "branch_name": branch,
            "sha": commit,
        }
        operation = "create_branch" if existing is None else "update_ref"
        if operation == "update_ref":
            params.update(expected_sha=existing, force=False)
        result = self._perform(
            selected,
            operation,
            params,
            observe,
            authority_data={
                **params,
                "parent": parent,
                "tree": tree,
                "changed_paths": changes,
                "test_only": test_only,
                "integration_base": integration_base,
                "integrated_tree": integrated_tree,
                **self._integration_authority(integration),
            },
            expected_base=governance.revision,
            prepared_source=prepared if can_share else None,
            observe_source=(lambda source: classify(source[2].native_ref_sha, source[2].native_pr))
            if can_share
            else None,
        )
        if result.status == "absent" and result.error_kind in ("access", "policy"):
            # _perform entered the primitive; its observed absence includes
            # the existing exact ref protection and unchanged affected target.
            return candidate_refusal(
                selected,
                operation,
                "explicit_negative_response",
                params,
                {
                    "parent": parent,
                    "tree": tree,
                    "observed_ref": existing,
                    "completed_effects": (),
                },
                result=result,
                entered=True,
            )
        return result

    def _candidate_pr_target(
        self,
        selected: WorkSelection,
        pr: Native,
        head: str,
        base: str,
        governance: CurrentGovernance,
    ) -> bool:
        if selected.issue_number is None:
            return False
        pr_base = pr.get("base")
        return (
            governance.revision == base
            and github_pr_identity_is_coherent(
                pr,
                repository=selected.repository,
                issue_number=selected.issue_number,
                default_branch=governance.default_branch,
            )
            == (_candidate_branch(selected), head)
            and isinstance(pr_base, Mapping)
            and _valid_sha(pr_base.get("sha"))
            and pr.get("state") == "open"
            and pr.get("merged") is False
        )

    def candidate_pr(
        self,
        selected: WorkSelection,
        *,
        head: str,
        base: str,
        title: str,
        body: str,
    ) -> NativeWriteResult:
        branch = _candidate_branch(selected)
        if (
            branch is None
            or selected.issue_number is None
            or not github_pr_has_nonclosing_issue_link(body, selected.issue_number)
            or not _valid_sha(head)
            or not _valid_sha(base)
        ):
            return NativeWriteResult("held")
        prepared = None
        if isinstance(self.reader, ConnectorCurrentReader):
            try:
                prepared = self._source(selected)
            except (OSError, ValueError):
                return NativeWriteResult("unknown")
            if prepared is None:
                return NativeWriteResult("held")
            governance = prepared[0]
        else:
            observed_governance = self._read_governance()
            if observed_governance is None:
                return NativeWriteResult("unknown")
            governance = observed_governance
        if governance.revision != base:
            return NativeWriteResult("held")

        def observe() -> NativeWriteResult:
            if self._branch_head(branch) != head:
                return NativeWriteResult("unknown")
            owner = selected.repository.split("/")[0]
            prs = self.reader.read_collection(f"/pulls?state=all&head={owner}:{branch}&", "number")
            active = [row for row in prs if row.get("state") == "open"]
            if any(
                row.get("state") not in ("open", "closed")
                or row.get("state") == "closed"
                and (
                    "merged_at" not in row
                    or row["merged_at"] is not None
                    and not isinstance(row["merged_at"], str)
                )
                for row in prs
            ):
                return NativeWriteResult("unknown")
            if not active:
                return NativeWriteResult("absent")
            if len(active) != 1:
                return NativeWriteResult("unknown")
            number = active[0].get("number")
            if type(number) is not int or number <= 0:
                return NativeWriteResult("unknown")
            pr = self.reader.read_object(f"/pulls/{number}")
            if (
                pr.get("number") != number
                or not self._candidate_pr_target(selected, pr, head, base, governance)
                or pr.get("title") != title
                or pr.get("body") != body
                or selected.pr_number not in (None, number)
            ):
                return NativeWriteResult("unknown")
            return NativeWriteResult("observed", number)

        def observe_source(
            source: tuple[CurrentGovernance, Native, CurrentEvidence],
        ) -> NativeWriteResult:
            if source[2].rejected_candidate is not None:
                from investment_strategy.scheduled_agent_merge_acceptance import native_contains

                if not native_contains(self.reader, base, head):
                    return NativeWriteResult("held")
            facts = source[2]
            if not isinstance(self.reader, ConnectorCurrentReader):
                return observe()
            if facts.native_ref_sha != head:
                return NativeWriteResult("unknown")
            pr = facts.native_pr
            if pr is None or pr.get("state") == "closed" and pr.get("merged") is True:
                return NativeWriteResult("absent")
            number = pr.get("number")
            if (
                type(number) is not int
                or number <= 0
                or not self._candidate_pr_target(selected, pr, head, base, governance)
                or pr.get("title") != title
                or pr.get("body") != body
                or selected.pr_number not in (None, number)
            ):
                return NativeWriteResult("unknown")
            return NativeWriteResult("observed", number)

        return self._perform(
            selected,
            "create_pull_request",
            {
                "repository_full_name": selected.repository,
                "head": branch,
                "base": governance.default_branch,
                "title": title,
                "body": body,
                "draft": True,
            },
            observe,
            authority_data={
                "head": head,
                "base": base,
                "branch": branch,
                "title": title,
                "body": body,
                "draft": True,
            },
            expected_base=base,
            observe_source=observe_source,
            prepared_source=prepared,
        )

    def ready_candidate(
        self, selected: WorkSelection, *, pr_number: int, head: str, base: str
    ) -> NativeWriteResult:
        branch = _candidate_branch(selected)
        if branch is None or selected.pr_number not in (None, pr_number):
            return NativeWriteResult("held")

        prepared = None
        if isinstance(self.reader, ConnectorCurrentReader):
            try:
                prepared = self._source(selected)
            except (OSError, ValueError):
                return NativeWriteResult("unknown")
            if prepared is None:
                return NativeWriteResult("held")
            governance = prepared[0]
        else:
            observed_governance = self._read_governance()
            if observed_governance is None:
                return NativeWriteResult("unknown")
            governance = observed_governance

        def classify(pr: Native | None, observed: str | None) -> NativeWriteResult:
            if (
                pr is None
                or pr.get("number") != pr_number
                or observed != head
                or not self._candidate_pr_target(selected, pr, head, base, governance)
            ):
                return NativeWriteResult("unknown")
            if pr.get("draft") is False:
                return NativeWriteResult("observed", pr_number)
            return NativeWriteResult("absent" if pr.get("draft") is True else "unknown")

        def observe() -> NativeWriteResult:
            return classify(
                self.reader.read_object(f"/pulls/{pr_number}"), self._branch_head(branch)
            )

        return self._perform(
            selected,
            "mark_pull_request_ready_for_review",
            {"repository_full_name": selected.repository, "pr_number": pr_number},
            observe,
            authority_data={"pr_number": pr_number, "head": head, "base": base},
            expected_base=base,
            prepared_source=prepared,
            observe_source=(lambda source: classify(source[2].native_pr, source[2].native_ref_sha))
            if isinstance(self.reader, ConnectorCurrentReader)
            else None,
        )

    def update_issue_body(
        self, selected: WorkSelection, *, before: str, after: str
    ) -> NativeWriteResult:
        number = selected.issue_number
        if number is None or selected.role != "lead" or not after.strip():
            return NativeWriteResult("held")
        try:
            change = parse_issue_change(after)
            if parse_issue_change(before) != selected.change:
                return NativeWriteResult("held")
        except ValueError:
            return NativeWriteResult("held")
        if selected.change is not None and change != selected.change:
            return NativeWriteResult("held")

        def classify(gov: CurrentGovernance, row: Native | None) -> NativeWriteResult:
            if (
                row is None
                or not _native_issue_matches(gov, row, number)
                or row.get("state") != "open"
            ):
                return NativeWriteResult("unknown")
            actual = row.get("body")
            if actual == after:
                return NativeWriteResult("observed", number)
            return NativeWriteResult("absent" if actual == before else "unknown")

        def observe() -> NativeWriteResult:
            return classify(self.reader.governance(), self.reader.issue(number))

        params = {
            "repository_full_name": selected.repository,
            "issue_number": number,
            "body": after,
        }
        return self._perform(
            selected,
            "update_issue",
            params,
            observe,
            authority_data={**params, "expected_body": before},
            activation_after=after if selected.change is None and change is not None else None,
            observe_source=lambda source: classify(source[0], source[1]),
        )

    def _dependency_targets_valid(
        self, governance: CurrentGovernance, number: int, added: set[int]
    ) -> bool:
        """Qualify only newly introduced edges and their reachable active graph."""
        visiting = {number}
        visited: set[int] = set()

        def visit(target: int) -> bool:
            if target in visiting:
                return False
            if target in visited:
                return True
            row = self.reader.issue(target)
            if (
                row is None
                or row.get("state") not in ("open", "closed")
                or not _source_qualified(governance, row, self.reader.evidence(row))
                or not _native_issue_matches(governance, row, target)
            ):
                return False
            if row.get("state") == "open":
                visiting.add(target)
                declaration = _dependency_declaration(
                    governance.repository, target, self.reader.comments(target)
                )
                if declaration is not None and not all(
                    visit(edge)
                    for edge in parse_dependency_command(cast(str, declaration["body"]), target)
                    if edge is not None
                ):
                    return False
                visiting.remove(target)
            visited.add(target)
            return True

        return all(visit(target) for target in sorted(added))

    def declare_dependency(
        self, selected: WorkSelection, body: str, *, external_clearance: str | None = None
    ) -> NativeWriteResult:
        return self._declare_dependency(selected, body, external_clearance=external_clearance)

    def _declare_dependency(
        self,
        selected: WorkSelection,
        body: str,
        *,
        external_clearance: str | None = None,
        followup: tuple[RequiredDefer, FollowUpRelation] | None = None,
    ) -> NativeWriteResult:
        number = selected.issue_number if followup is None else followup[1].dependent
        if number is None or selected.role != "lead":
            return NativeWriteResult("held")

        def relation_context(governance: CurrentGovernance) -> Native | None:
            if followup is None:
                return {}
            decision, relation = followup
            if (
                decision.source != selected.issue_number
                or relation.required_outcome != decision.outcome
                or not relation.scope_evidence.strip()
                or decision
                not in required_defers(
                    selected.repository, decision.source, self.reader.comments(decision.source)
                )
            ):
                return None
            dependent = self.reader.issue(relation.dependent)
            prerequisite = self.reader.issue(relation.prerequisite)
            if dependent is None or prerequisite is None or dependent.get("state") != "open":
                return None
            dependent_facts = self.reader.evidence(dependent)
            prerequisite_facts = self.reader.evidence(prerequisite)
            if not (
                _source_qualified(governance, dependent, dependent_facts)
                and _source_qualified(governance, prerequisite, prerequisite_facts)
                and dependent_facts.affected_resource_clear is True
                and prerequisite_facts.affected_resource_clear is True
                and _target_qualified(governance, relation.dependent, dependent_facts)
                and _target_qualified(governance, relation.prerequisite, prerequisite_facts)
            ):
                return None
            tracker = (
                prerequisite
                if relation.dependent in decision.dependents
                else dependent
                if relation.prerequisite in decision.prerequisites
                else None
            )
            if (
                tracker is None
                or observe_required_trackers(
                    self.reader,
                    governance,
                    decision,
                    (tracker,),
                    {
                        relation.dependent: dependent_facts,
                        relation.prerequisite: prerequisite_facts,
                    },
                ).status
                != "observed"
            ):
                return None
            return {
                "source_decision": asdict(decision),
                "followup_relation": asdict(relation),
                "dependent_scope": dependent.get("body"),
                "dependent_source": dependent_facts.source,
                "dependent_change": dependent_facts.change,
                "dependent_head": dependent_facts.head,
                "prerequisite_scope": prerequisite.get("body"),
                "prerequisite_source": prerequisite_facts.source,
                "prerequisite_change": prerequisite_facts.change,
                "prerequisite_head": prerequisite_facts.head,
            }

        try:
            desired = parse_dependency_command(body, number)
            command, basis = _split_dependency_command(body)
            prior = _dependency_declaration(
                selected.repository, number, self.reader.comments(number)
            )
            prior_body = None if prior is None else cast(str, prior["body"])
            before = () if prior_body is None else parse_dependency_command(prior_body, number)
            expected_basis = "none" if prior is None else f"issuecomment:{prior['id']}"
            if basis is None:
                # Legacy caller requests can establish the first managed
                # declaration under fresh authority, never replace one.
                if prior_body is not None and _split_dependency_command(prior_body)[1] is not None:
                    return NativeWriteResult("held")
                basis = expected_basis
            body = f"{command}\nBasis: {basis}"
            if prior_body != body and basis != expected_basis:
                # The semantic owner must reobserve and submit a fresh scoped
                # complete set. A stale full replacement is not an edge delta.
                return NativeWriteResult("held")
            if None in before and None not in desired and not external_clearance:
                return NativeWriteResult("held")
            relation_data: Native = {}
            if followup is not None:
                # This narrow source responsibility can only add the one
                # explicitly justified edge; it cannot clear or replace others.
                _, relation = followup
                if set(desired) != set(before) | {relation.prerequisite}:
                    return NativeWriteResult("held")
                context = relation_context(self.reader.governance())
                if context is None:
                    return NativeWriteResult("held")
                relation_data = context
                if relation.prerequisite in before:
                    return NativeWriteResult("observed", number)
        except (ValueError, OSError):
            return NativeWriteResult("unknown")

        def observe() -> NativeWriteResult:
            current = _dependency_declaration(
                selected.repository, number, self.reader.comments(number)
            )
            if current is not None and current.get("body") == body:
                return NativeWriteResult("observed", number)
            return NativeWriteResult("absent" if current == prior else "unknown")

        def validate_targets() -> NativeWriteResult:
            governance = self.reader.governance()
            if (
                governance.repository != selected.repository
                or governance.revision != selected.revision
                or governance.revision != governance.source_revision
            ):
                return NativeWriteResult("held")
            added = {edge for edge in desired if edge is not None and edge not in before}
            if not self._dependency_targets_valid(governance, number, added):
                return NativeWriteResult("held")
            if followup is not None and relation_context(governance) != relation_data:
                return NativeWriteResult("held")
            return observe()

        params = {"repo_full_name": selected.repository, "pr_number": number, "comment": body}
        return self._perform(
            selected,
            "add_comment_to_issue",
            params,
            observe,
            dependency_command=True,
            followup_relation=followup is not None,
            authority_data={
                **params,
                "prior_dependencies": before,
                "desired_dependencies": desired,
                "external_clearance_source": external_clearance,
                "declaration_basis": basis,
                **relation_data,
            },
            before_write=validate_targets,
        )

    def bind_current_change(self, selected: WorkSelection, change: str) -> WorkSelection | None:
        """Continue the same selected Issue after its qualified native activation.

        Rebinding reads only the actually persisted immutable Change and
        affected native target. It neither chooses work nor changes Role.
        """
        number = selected.issue_number
        if number is None or selected.role != "lead" or selected.change not in (None, change):
            return None
        gov = self._read_governance()
        if gov is None:
            return None
        row = self.reader.issue(number)
        if row is None or not _native_issue_matches(gov, row, number) or row.get("state") != "open":
            return None
        facts = self.reader.evidence(row, governance=gov, live_review=False)
        if (
            gov.repository != selected.repository
            or gov.revision != gov.source_revision
            or not _source_qualified(gov, row, facts)
            or facts.source != selected.source
            or facts.change != change
            or facts.affected_resource_clear is not True
        ):
            return None
        return replace(
            selected,
            change=change,
            pr_number=facts.pr_number,
            head=facts.head,
            base=facts.base,
            ref=facts.ref,
        )

    def _observe_intake(
        self, repository: str, source: str, source_line: str, title: str, body: str
    ) -> NativeWriteResult:
        """Idle research intake retains its own exact source qualification."""
        rows = self.reader.read_collection("/issues?state=open&", "number")
        matches = [
            row
            for row in rows
            if "pull_request" not in row
            and isinstance(row.get("body"), str)
            and source_line in cast(str, row["body"]).splitlines()
            and row.get("title") == title
        ]
        if not matches:
            return NativeWriteResult("absent")
        if len(matches) != 1:
            return NativeWriteResult("unknown")
        row = matches[0]
        actual = row.get("number")
        gov = self.reader.governance()
        facts = self.reader.evidence(row, governance=gov, live_review=False)
        if (
            gov.repository != repository
            or type(actual) is not int
            or not _native_issue_matches(gov, row, actual)
            or not _source_qualified(gov, row, facts)
            or facts.repository_source_qualified is not True
            or facts.source != source
            or row.get("body") != body
            or facts.change is not None
        ):
            return NativeWriteResult("unknown")
        return NativeWriteResult("observed", actual)

    def create_related_issue(
        self,
        selected: WorkSelection,
        *,
        title: str,
        body: str,
        relations: tuple[FollowUpRelation, ...] = (),
    ) -> NativeWriteResult:
        number = selected.issue_number
        line = f"Source: #{number}"
        decisions = [item for item in body.splitlines() if item.startswith("Defer-Decision:")]
        match = (
            re.fullmatch(r"Defer-Decision: issuecomment:([1-9]\d*)", decisions[0])
            if len(decisions) == 1
            else None
        )
        if (
            number is None
            or selected.role != "lead"
            or not title.strip()
            or match is None
            or body.splitlines().count(line) != 1
            or sum(item.startswith("Source:") for item in body.splitlines()) != 1
        ):
            return NativeWriteResult("held")
        decision_id = int(match[1])

        def source_decision() -> RequiredDefer | None:
            return next(
                (
                    item
                    for item in required_defers(
                        selected.repository, number, self.reader.comments(number)
                    )
                    if item.decision_id == decision_id
                ),
                None,
            )

        try:
            decision = source_decision()
            if parse_issue_change(body) is not None or decision is None:
                return NativeWriteResult("held")
            proposed = {relation.dependent: relation for relation in relations}
            if len(proposed) != len(relations) or any(
                relation.dependent not in decision.dependents
                or relation.required_outcome != decision.outcome
                or not relation.scope_evidence.strip()
                for relation in relations
            ):
                return NativeWriteResult("held")

            def population() -> tuple[CurrentGovernance, tuple[Native, ...]]:
                governance = self.reader.governance()
                if (
                    governance.repository != selected.repository
                    or governance.revision != selected.revision
                    or governance.revision != governance.source_revision
                    or source_decision() != decision
                ):
                    raise ValueError("required source changed")
                return governance, required_population(self.reader)

            captured: tuple[CurrentGovernance, tuple[Native, ...], TrackerObservation] | None = None

            def observe() -> NativeWriteResult:
                nonlocal captured
                gov, rows = population()
                result = observe_required_trackers(self.reader, gov, decision, rows)
                captured = (gov, rows, result)
                identity = (
                    result.repair
                    if result.status == "held"
                    else (result.matches[0] if len(result.matches) == 1 else None)
                )
                return NativeWriteResult(result.status, identity)

            params: dict[str, object] = {
                "repository_full_name": selected.repository,
                "title": title,
                "body": body,
            }
            found = self._perform(
                selected,
                "create_issue",
                params,
                observe,
                authority_data={**params, "source_decision": asdict(decision)},
            )
            if found.status == "held" and type(found.identity) is int:
                target = found.identity
                row = self.reader.issue(target)
                before = None if row is None else row.get("body")
                if (
                    row is None
                    or not isinstance(before, str)
                    or decision.reference not in before.splitlines()
                    or any(item.startswith("Source:") for item in before.splitlines())
                ):
                    return NativeWriteResult("unknown")
                after = before.rstrip("\n") + "\n" + line
                params = {
                    "repository_full_name": selected.repository,
                    "issue_number": target,
                    "body": after,
                }

                def observe_repair() -> NativeWriteResult:
                    actual = self.reader.issue(target)
                    if actual is None:
                        return NativeWriteResult("unknown")
                    if actual.get("body") == after:
                        result = observe()
                        if result.status == "observed" and result.identity == target:
                            return result
                    elif actual.get("body") == before:
                        result = observe()
                        if result.status == "held" and result.identity == target:
                            return NativeWriteResult("absent")
                    return NativeWriteResult("unknown")

                found = self._perform(
                    selected,
                    "update_issue",
                    params,
                    observe_repair,
                    authority_data={
                        **params,
                        "expected_body": before,
                        "source_decision": asdict(decision),
                    },
                )
            if found.status != "observed":
                return found
            if captured is None:
                return NativeWriteResult("unknown")
            gov, rows, actual = captured
            if actual.status != "observed":
                return NativeWriteResult("unknown")
            matches = set(actual.matches)
            identity = actual.matches[0] if len(actual.matches) == 1 else None
            if not decision.dependents and not decision.prerequisites:
                return replace(found, identity=identity)

            def add_edge(relation: FollowUpRelation) -> NativeWriteResult:
                current = _dependency_declaration(
                    selected.repository,
                    relation.dependent,
                    self.reader.comments(relation.dependent),
                )
                before = (
                    ()
                    if current is None
                    else parse_dependency_command(cast(str, current["body"]), relation.dependent)
                )
                if relation.prerequisite in before:
                    return NativeWriteResult("observed", relation.dependent)
                basis = "none" if current is None else f"issuecomment:{current['id']}"
                edges = sorted(
                    {edge for edge in before if edge is not None} | {relation.prerequisite}
                )
                labels = [f"#{edge}" for edge in edges]
                if None in before:
                    labels.append("external")
                command = f"Blocked by: {', '.join(labels)}\nBasis: {basis}"
                return self._declare_dependency(selected, command, followup=(decision, relation))

            # Every still-open matching tracker independently retains its
            # applicable prerequisites, irrespective of physical duplication.
            for row in rows:
                tracker_number = row.get("number")
                if (
                    type(tracker_number) is int
                    and tracker_number in matches
                    and row.get("state") == "open"
                ):
                    for prerequisite in decision.prerequisites:
                        result = add_edge(
                            FollowUpRelation(
                                tracker_number, prerequisite, decision.outcome, decision.reference
                            )
                        )
                        if result.status != "observed":
                            return result
            for dependent in decision.dependents:
                current = declared_blockers(
                    selected.repository, dependent, self.reader.comments(dependent)
                )
                if matches.intersection(current):
                    continue
                relation = proposed.get(dependent)
                if relation is None and identity is not None:
                    relation = FollowUpRelation(
                        dependent, identity, decision.outcome, decision.reference
                    )
                if relation is None or relation.prerequisite not in matches:
                    return NativeWriteResult("held")
                result = add_edge(relation)
                if result.status != "observed":
                    return result
            # Reconstruct effective suffix from current evidence, rather than
            # relying on any earlier physical receipt.
            gov, rows = population()
            actual = observe_required_trackers(self.reader, gov, decision, rows)
            declarations = {
                target: declared_blockers(selected.repository, target, self.reader.comments(target))
                for target in set(decision.dependents) | set(actual.matches)
            }
            if actual.status != "observed" or missing_followup_edges(
                decision, actual, rows, declarations
            ):
                return NativeWriteResult("unknown")
            return replace(found, identity=actual.matches[0] if len(actual.matches) == 1 else None)
        except (ValueError, OSError, KeyError):
            return NativeWriteResult("unknown")

    def create_idle_intake(
        self, wake: WakeResult, *, source: str, title: str, body: str
    ) -> NativeWriteResult:
        """Issue intake from actual bounded idle research authorization.

        The idle owner qualifies its genuine repository source and current
        admission; the writer verifies physical source linkage. No invented
        selection, fixed ingress Issue, or generic worker result is introduced.
        """
        line = f"Source: {source}"
        if (
            wake.reason != "idle"
            or wake.selected is not None
            or not source.strip()
            or "\n" in source
            or not title.strip()
            or body.splitlines().count(line) != 1
            or sum(item.startswith("Source:") for item in body.splitlines()) != 1
            or self.authorize_idle_intake is None
        ):
            return NativeWriteResult("held")
        try:
            gov = self.reader.governance()
            if (
                gov.revision != gov.source_revision
                or wake.revision != gov.revision
                or not gov.idle_allowed
                or parse_issue_change(body) is not None
            ):
                return NativeWriteResult("held")
            params: dict[str, object] = {
                "repository_full_name": gov.repository,
                "title": title,
                "body": body,
            }
            before = self._observe_intake(gov.repository, source, line, title, body)
            if before.status == "unknown":
                return before
            if not self.authorize_idle_intake(wake, source, params):
                return NativeWriteResult("held")
            if before.status == "observed":
                return before
            latest = self._observe_intake(gov.repository, source, line, title, body)
            if latest.status != "absent":
                return latest
            return self._write_once(
                "create_issue",
                params,
                lambda: self._observe_intake(gov.repository, source, line, title, body),
            )
        except (ValueError, OSError):
            return NativeWriteResult("unknown")

    def withdraw_rejected_candidate(
        self, selected: WorkSelection, *, decision_id: int, disposition: str | None = None
    ) -> NativeWriteResult:
        """Retire the exact rejected candidate, never its Work or old ref.

        The trusted host authorizes this exact operation only while actual
        affected-resource coordination excludes conflicting authorized effects
        through the final read, close and readback. The Connector close itself
        does not provide expected-head CAS.
        """
        number, pr_number, head, branch = (
            selected.issue_number,
            selected.pr_number,
            selected.head,
            selected.ref,
        )
        if (
            selected.role != "lead"
            or selected.skill not in ("openspec-explore", "openspec-change")
            or selected.change is None
            or number is None
            or pr_number is None
            or not _valid_sha(head)
            or branch is None
            or not _valid_branch(branch)
            or type(decision_id) is not int
            or decision_id <= 0
        ):
            return NativeWriteResult("held")
        governance = self._read_governance()
        if governance is None:
            return NativeWriteResult("unknown")

        def observe() -> NativeWriteResult:
            return observe_candidate_withdrawal(
                self.reader,
                selected.repository,
                number,
                pr_number,
                cast(str, head),
                branch,
                decision_id,
                governance,
            )

        def observe_source(
            source: tuple[CurrentGovernance, Native, CurrentEvidence],
        ) -> NativeWriteResult:
            result = observe()
            facts = source[2]
            if result.status == "absent" and (
                (facts.pr_number, facts.head, facts.ref) != (pr_number, head, branch)
                or facts.native_ref_sha != head
                or facts.merged is not False
            ):
                return NativeWriteResult("unknown")
            return result

        params: dict[str, object] = {
            "repository_full_name": selected.repository,
            "pr_number": pr_number,
            "state": "closed",
        }

        def before_write() -> NativeWriteResult:
            if disposition is not None and not self._required_followups_complete(
                governance, number
            ):
                return NativeWriteResult("held")
            return observe()

        result = self._perform(
            selected,
            "update_pull_request",
            params,
            observe,
            observe_source=observe_source,
            authority_data={
                **params,
                "decision_id": decision_id,
                "head": head,
                "ref": branch,
                "base": selected.base,
                **({"disposition": disposition} if disposition is not None else {}),
            },
            expected_base=selected.revision if disposition is not None else governance.revision,
            before_write=before_write,
            withdrawal_readback=RejectedCandidate(pr_number, cast(str, head), branch, decision_id),
        )
        if result.status == "absent" and (
            result.response is None or result.error_kind in ("transient", "unknown")
        ):
            return replace(result, status="unknown")
        return result

    def update_candidate_pr(
        self,
        selected: WorkSelection,
        *,
        pr_number: int,
        head: str,
        base: str,
        before_title: str,
        before_body: str,
        title: str,
        body: str,
    ) -> NativeWriteResult:
        branch = _candidate_branch(selected)
        if (
            branch is None
            or selected.issue_number is None
            or selected.pr_number not in (None, pr_number)
            or not github_pr_has_nonclosing_issue_link(body, selected.issue_number)
        ):
            return NativeWriteResult("held")

        governance = self._read_governance()
        if governance is None:
            return NativeWriteResult("unknown")

        def observe() -> NativeWriteResult:
            pr = self.reader.read_object(f"/pulls/{pr_number}")
            if (
                pr.get("number") != pr_number
                or self._branch_head(branch) != head
                or not self._candidate_pr_target(selected, pr, head, base, governance)
            ):
                return NativeWriteResult("unknown")
            actual = pr.get("title"), pr.get("body")
            if actual == (title, body):
                return NativeWriteResult("observed", pr_number)
            return NativeWriteResult(
                "absent" if actual == (before_title, before_body) else "unknown"
            )

        params = {
            "repository_full_name": selected.repository,
            "pr_number": pr_number,
            "title": title,
            "body": body,
        }
        return self._perform(
            selected,
            "update_pull_request",
            params,
            observe,
            authority_data={
                **params,
                "head": head,
                "base": base,
                "expected_title": before_title,
                "expected_body": before_body,
            },
            expected_base=base,
        )

    def merge_candidate(self, selected: WorkSelection, *, intended_tree: str) -> NativeWriteResult:
        """Exact native merge, using the same writer and readback boundary."""
        with invocation_reads(self.reader):
            from investment_strategy.scheduled_agent_merge_acceptance import (
                observe_current_merge,
            )

            number, head, base = selected.pr_number, selected.head, selected.base
            if (
                selected.role != "executor"
                or selected.skill != "merge-pr"
                or selected.issue_number is None
                or selected.change is None
                or number is None
                or head is None
                or base is None
                or selected.ref is None
                or _candidate_branch(selected) is None
                or not all(_valid_sha(value) for value in (head, base, intended_tree))
            ):
                return NativeWriteResult("held")
            title = f"Merge reviewed work #{number}"
            message = f"Refs #{selected.issue_number}"

            def observe() -> NativeWriteResult:
                return observe_current_merge(self.reader, selected, intended_tree)

            try:
                # Once the exact merge already exists, the old selection and its
                # base cannot authorize a new write. Read only the actual effect.
                if isinstance(self.reader, ConnectorCurrentReader):
                    initial_pr = self.reader.read_object(f"/pulls/{number}")
                    if initial_pr.get("merged") is True:
                        return observe()
                    if initial_pr.get("merged") is not False:
                        return NativeWriteResult("unknown")
                else:
                    initial = observe()
                    if initial.status != "absent":
                        return initial
                if self.merge_protected is None:
                    return NativeWriteResult("held")

                def protected_prewrite() -> NativeWriteResult:
                    pr = self.reader.read_object(f"/pulls/{number}")
                    commits = self.reader.read_collection(f"/pulls/{number}/commits?", "sha")
                    messages = tuple(
                        item["message"]
                        for row in commits
                        if isinstance(item := row.get("commit"), Mapping)
                        and isinstance(item.get("message"), str)
                    )
                    if not (
                        len(messages) == len(commits) == pr.get("commits")
                        and commits
                        and commits[-1].get("sha") == head
                    ):
                        return NativeWriteResult("unknown")
                    presentation, complete = explicit_merge_presentation(title, message)
                    if not evaluate_native_closing_preflight(
                        MergePresentationInput(
                            repository_full_name=selected.repository,
                            coordination_issue=selected.issue_number or 0,
                            pr_number=number,
                            head_sha=head,
                            observed_head_sha=head,
                            lifecycle_context="current-delivery",
                            merge_strategy=MergeStrategy.MERGE,
                            pr_body=cast(str, pr.get("body")),
                            commit_messages=cast(tuple[str, ...], messages),
                            commit_enumeration_complete=True,
                            presentation_complete=complete,
                            generated_message=presentation,
                            commit_title=title,
                            commit_message=message,
                        )
                    ).allowed:
                        return NativeWriteResult("held")
                    if self.merge_protected is None or not self.merge_protected(
                        selected, intended_tree
                    ):
                        return NativeWriteResult("held")
                    return NativeWriteResult("absent")

                params = {
                    "repository_full_name": selected.repository,
                    "pr_number": number,
                    "expected_head_sha": head,
                    "merge_method": "merge",
                    "commit_title": title,
                    "commit_message": message,
                }
                return self._perform(
                    selected,
                    "merge_pull_request",
                    params,
                    observe,
                    expected_base=base,
                    expected_candidate=True,
                    expected_merge_tree=intended_tree,
                    before_write=protected_prewrite,
                    authority_data={**params, "base": base, "tree": intended_tree},
                    observe_source=(
                        lambda source: observe_current_merge(
                            self.reader,
                            selected,
                            intended_tree,
                            source=source,
                        )
                    )
                    if isinstance(self.reader, ConnectorCurrentReader)
                    else None,
                )
            except (ValueError, OSError, KeyError, TypeError):
                return NativeWriteResult("unknown")

    def _required_followups_complete(
        self,
        governance: CurrentGovernance,
        number: int,
        *,
        observed_comments: tuple[Native, ...] | None = None,
    ) -> bool:
        decisions = required_defers(
            governance.repository,
            number,
            self.reader.comments(number) if observed_comments is None else observed_comments,
        )
        if not decisions:
            return True
        rows = required_population(self.reader)
        for decision in decisions:
            actual = observe_required_trackers(self.reader, governance, decision, rows)
            if actual.status != "observed":
                return False
            declarations = {
                target: declared_blockers(
                    governance.repository, target, self.reader.comments(target)
                )
                for target in set(decision.dependents) | set(actual.matches)
            }
            if missing_followup_edges(decision, actual, rows, declarations):
                return False
        return True

    def close_formal(self, selected: WorkSelection) -> NativeWriteResult:
        """Only actual canonical completion and qualified cleanup allow closure."""
        with invocation_reads(self.reader):
            number = selected.issue_number
            if (
                number is None
                or selected.change is None
                or (selected.role, selected.skill) != ("lead", "lifecycle-finalize")
            ):
                return NativeWriteResult("held")

            def from_source(
                source: tuple[CurrentGovernance, Native, CurrentEvidence],
            ) -> NativeWriteResult:
                gov, row, facts = source
                if not qualified_terminal_delivery(gov, row, facts, number):
                    return NativeWriteResult("held")
                if row.get("state") == "open":
                    return NativeWriteResult(
                        "absent" if self._required_followups_complete(gov, number) else "held"
                    )
                if row.get("state_reason") == "completed":
                    return NativeWriteResult("observed", number)
                return NativeWriteResult("unknown")

            def observe() -> NativeWriteResult:
                source = self._source(selected, allow_closed=True)
                return from_source(source) if source is not None else NativeWriteResult("unknown")

            return self._perform(
                selected,
                "update_issue",
                {
                    "repository_full_name": selected.repository,
                    "issue_number": number,
                    "state": "closed",
                    "state_reason": "completed",
                },
                observe,
                allow_closed=True,
                observe_source=from_source,
            )

    def retire_non_delivery(self, selected: WorkSelection, disposition: str) -> NativeWriteResult:
        """Complete a qualified Lead non-delivery decision, never formal settlement.

        The current domain authority compares the original acceptance with deployed main,
        or qualifies an explicit authorized non-delivery decision. A candidate's contents
        and the existence of a disposition are not substitutes for that qualification.
        """
        number = selected.issue_number
        if (
            number is None
            or selected.change is None
            or selected.role != "lead"
            or selected.skill not in ("openspec-explore", "openspec-change")
            or not disposition.startswith(("no-change:", "no-go:"))
        ):
            return NativeWriteResult("held")
        close_params: dict[str, object] = {
            "repository_full_name": selected.repository,
            "issue_number": number,
            "state": "closed",
            "state_reason": "not_planned",
        }
        pr_number, head, branch = selected.pr_number, selected.head, selected.ref
        body = disposition + retirement_candidate_context(pr_number, head, branch)
        close_data = {
            **close_params,
            "disposition": disposition,
            "base": selected.revision,
            "change": selected.change,
            "pr_number": pr_number,
            "head": head,
            "ref": branch,
        }

        def current_target(source: tuple[CurrentGovernance, Native, CurrentEvidence]) -> bool:
            gov, _, facts = source
            return (
                gov.revision == selected.revision
                and facts.human_decision_clear is True
                and facts.formal_terminal is False
                and facts.merged is False
                and (facts.pr_number, facts.head, facts.ref) == (pr_number, head, branch)
                and _target_qualified(gov, number, facts, retirement=True)
            )

        def obligations_clear(
            source: tuple[CurrentGovernance, Native, CurrentEvidence],
            comments: tuple[Native, ...],
        ) -> bool:
            gov, row, facts = source
            return self._depends_clear(
                gov, number, dependent_source=(row, facts), observed_comments=comments
            ) and self._required_followups_complete(gov, number, observed_comments=comments)

        with invocation_reads(self.reader):
            try:
                source = self._source(selected, allow_closed=True)
                if source is None or not current_target(source):
                    return NativeWriteResult("held")
                gov, row, facts = source
                comments = self.reader.comments(number)
                proof = self._semantic_comments(
                    selected, body, disposition=True, observed_comments=comments
                )
                if proof.status == "unknown":
                    return proof
                if (
                    proof.status == "observed"
                    and retirement_disposition(selected.repository, number, facts, comments) != body
                ):
                    return NativeWriteResult("unknown")
                if row.get("state") == "open":
                    if not obligations_clear(source, comments):
                        return NativeWriteResult("held")
                    # Qualify before recording a definitive disposition, using the
                    # very same existing authority owner as the eventual effect.
                    if proof.status == "absent":
                        pending_pr = (
                            facts.native_pr is not None and facts.native_pr.get("state") == "open"
                        )
                        data = (
                            {**close_data, "state": "closed", "pr_number": pr_number}
                            if pending_pr
                            else close_data
                        )
                        if not self.authorize(
                            selected,
                            row,
                            facts,
                            "update_pull_request" if pending_pr else "update_issue",
                            data,
                        ):
                            return NativeWriteResult("held")
                        proof = self.evidence(selected, body)
                if proof.status != "observed" or type(proof.identity) is not int:
                    return NativeWriteResult("held") if proof.status == "absent" else proof
                decision_id = proof.identity

                def observe_pr(
                    current: tuple[CurrentGovernance, Native, CurrentEvidence],
                ) -> NativeWriteResult:
                    if pr_number is None or not _valid_sha(head) or branch is None:
                        return NativeWriteResult("unknown")
                    return observe_candidate_withdrawal(
                        self.reader,
                        selected.repository,
                        number,
                        pr_number,
                        cast(str, head),
                        branch,
                        decision_id,
                        current[0],
                        cleaned_ref=current[2].cleanup_clear is True,
                    )

                if pr_number is not None:
                    observed = observe_pr(source)
                    if observed.status == "absent":
                        observed = self.withdraw_rejected_candidate(
                            selected, decision_id=decision_id, disposition=disposition
                        )
                    if observed.status != "observed":
                        return observed

                def from_source(
                    current: tuple[CurrentGovernance, Native, CurrentEvidence],
                ) -> NativeWriteResult:
                    if not current_target(current):
                        return NativeWriteResult("unknown")
                    _, current_row, current_facts = current
                    current_comments = self.reader.comments(number)
                    if (
                        retirement_disposition(
                            selected.repository, number, current_facts, current_comments
                        )
                        != body
                    ):
                        return NativeWriteResult("unknown")
                    if pr_number is not None and observe_pr(current).status != "observed":
                        return NativeWriteResult("unknown")
                    if branch is not None and current_facts.cleanup_clear is not True:
                        return NativeWriteResult("held")
                    if current_row.get("state") == "open":
                        return NativeWriteResult(
                            "absent" if obligations_clear(current, current_comments) else "held"
                        )
                    return NativeWriteResult(
                        "observed"
                        if current_row.get("state_reason") == "not_planned"
                        else "unknown",
                        number,
                        evidence_ids=proof.evidence_ids,
                    )

                def observe_close() -> NativeWriteResult:
                    current = self._source(selected, allow_closed=True)
                    return (
                        from_source(current)
                        if current is not None
                        else NativeWriteResult("unknown")
                    )

                if row.get("state") == "closed":
                    return from_source(source)
                return self._perform(
                    selected,
                    "update_issue",
                    close_params,
                    observe_close,
                    allow_closed=True,
                    authority_data={**close_data, "decision_id": decision_id},
                    expected_base=selected.revision,
                    observe_source=from_source,
                )
            except (OSError, ValueError):
                return NativeWriteResult("unknown")

    def close_nonformal(self, selected: WorkSelection, disposition: str) -> NativeWriteResult:
        number = selected.issue_number
        if (
            number is None
            or selected.change is not None
            or selected.role != "lead"
            or not disposition.startswith(("no-go:", "no-change:"))
        ):
            return NativeWriteResult("held")

        def observe() -> NativeWriteResult:
            source = self._source(selected, allow_closed=True)
            if source is None:
                return NativeWriteResult("unknown")
            _, row, facts = source
            evidence = self._semantic_comments(selected, disposition, disposition=True)
            if evidence.status == "absent":
                return NativeWriteResult("held")
            if evidence.status != "observed":
                return evidence
            if (
                facts.change is not None
                or facts.pr_number is not None
                or facts.formal_terminal is not False
                or facts.merged is not False
                or not _target_qualified(source[0], number, facts)
            ):
                return NativeWriteResult("unknown")
            if row["state"] == "open":
                return NativeWriteResult(
                    "absent" if self._required_followups_complete(source[0], number) else "held",
                    evidence_ids=evidence.evidence_ids,
                )
            if row.get("state_reason") == "not_planned":
                return NativeWriteResult("observed", number, evidence_ids=evidence.evidence_ids)
            return NativeWriteResult("unknown")

        params = {
            "repository_full_name": selected.repository,
            "issue_number": number,
            "state": "closed",
            "state_reason": "not_planned",
        }
        return self._perform(
            selected,
            "update_issue",
            params,
            observe,
            allow_closed=True,
            authority_data={**params, "disposition": disposition},
        )
