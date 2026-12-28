"""Single native affected-source persistence owner."""

from __future__ import annotations

import base64
import hashlib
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
    ConnectorReadUnavailable,
    connector_failure,
    invocation_reads,
)
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    Native,
    NativeReader,
    RejectedCandidate,
    WakeResult,
    WorkSelection,
    _dependency_declaration,
    _native_issue_matches,
    _source_qualified,
    _split_dependency_command,
    _target_qualified,
    parse_dependency_command,
    parse_issue_change,
    qualified_dependency_completion,
    qualified_terminal_delivery,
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
    # A complete native branch collection is absence proof. An inaccessible
    # individual ref/404 alone is not.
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
        or observe_native_branch(reader, branch) != head
        or pr.get("merged") is not False
        or "merged_at" not in pr
        or pr["merged_at"] is not None
    ):
        return NativeWriteResult("unknown")
    if pr.get("state") == "closed" and _is_nonempty_string(pr.get("closed_at")):
        return NativeWriteResult("observed", pr_number)
    if pr.get("state") == "open" and "closed_at" in pr and pr["closed_at"] is None:
        return NativeWriteResult("absent")
    return NativeWriteResult("unknown")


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
    ) -> tuple[CurrentGovernance, Native, CurrentEvidence] | None:
        governance = self.reader.governance()
        number = selected.issue_number
        if (
            number is None
            or governance.repository != selected.repository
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
        facts = self.reader.evidence(row)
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
    ) -> bool:
        declaration = _dependency_declaration(
            governance.repository, number, self.reader.comments(number)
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
            dependent_facts = self.reader.evidence(dependent)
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
            facts = self.reader.evidence(row)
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
    ) -> NativeWriteResult:
        """Observe exact effect, then fresh authorize absence, write once, read back."""
        try:
            source = self._source(
                selected,
                allow_closed=allow_closed,
                activation_after=activation_after,
                withdrawal_readback=withdrawal_readback,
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
            data = parameters if authority_data is None else authority_data
            if not self.authorize(selected, row, facts, operation, data):
                return NativeWriteResult("held")
            if before.status == "observed":
                return before
            if row.get("state") != "open":
                return NativeWriteResult("held")
            number = selected.issue_number
            if number is None:
                return NativeWriteResult("held")
            if not dependency_command and facts.human_decision_clear is not True:
                return NativeWriteResult("held")
            # The qualified owner may have used additional current observations;
            # verify the exact affected preimage again, never a different winner.
            latest = observe()
            if latest.status != "absent":
                return latest
            if not dependency_command and not self._depends_clear(governance, number):
                return NativeWriteResult("held")
            if before_write is not None:
                boundary = before_write()
                if boundary.status != "absent":
                    return boundary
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
        self, selected: WorkSelection, body: str, *, disposition: bool = False
    ) -> NativeWriteResult:
        number = selected.issue_number
        if number is None:
            return NativeWriteResult("held")
        ids: list[int] = []
        for row in self.reader.comments(number):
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
        gov = self.reader.governance()
        base = gov.revision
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
        source = self._source(selected)
        if source is None or selected.issue_number is None:
            return None
        gov, row, facts = source
        if (
            gov.revision != expected_base
            or facts.human_decision_clear is not True
            or (integration_base is not None and facts.head != selected.head)
            or not self._depends_clear(gov, selected.issue_number, dependent_source=(row, facts))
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
        source = self._source(selected)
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
            governance = self.reader.governance()
            existing = self._branch_head(branch)
            remaining = self._remaining_candidate(selected, parent, existing, governance)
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

        def observe() -> NativeWriteResult:
            current = self._branch_head(branch)
            if selected.pr_number is not None and not remaining:
                pr = self.reader.read_object(f"/pulls/{selected.pr_number}")
                if (
                    pr.get("number") != selected.pr_number
                    or current is None
                    or not self._candidate_pr_target(
                        selected,
                        pr,
                        current,
                        governance.revision,
                        governance,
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
        governance = self._read_governance()
        if governance is None:
            return NativeWriteResult("unknown")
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
            return observe()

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
        )

    def ready_candidate(
        self, selected: WorkSelection, *, pr_number: int, head: str, base: str
    ) -> NativeWriteResult:
        branch = _candidate_branch(selected)
        if branch is None or selected.pr_number not in (None, pr_number):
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
            if pr.get("draft") is False:
                return NativeWriteResult("observed", pr_number)
            return NativeWriteResult("absent" if pr.get("draft") is True else "unknown")

        return self._perform(
            selected,
            "mark_pull_request_ready_for_review",
            {"repository_full_name": selected.repository, "pr_number": pr_number},
            observe,
            authority_data={"pr_number": pr_number, "head": head, "base": base},
            expected_base=base,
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

        def observe() -> NativeWriteResult:
            gov = self.reader.governance()
            row = self.reader.issue(number)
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
        number = selected.issue_number
        if number is None or selected.role != "lead":
            return NativeWriteResult("held")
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
            return observe()

        params = {"repo_full_name": selected.repository, "pr_number": number, "comment": body}
        return self._perform(
            selected,
            "add_comment_to_issue",
            params,
            observe,
            dependency_command=True,
            authority_data={
                **params,
                "prior_dependencies": before,
                "desired_dependencies": desired,
                "external_clearance_source": external_clearance,
                "declaration_basis": basis,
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
        facts = self.reader.evidence(row)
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
        self,
        repository: str,
        source: str,
        source_line: str,
        title: str,
        body: str,
        *,
        defer_decision: str | None = None,
    ) -> NativeWriteResult:
        # Exact source decision is the durable identity for required follow-up.
        # The idle intake path still uses its separately qualified exact source.
        rows = self.reader.read_collection("/issues?state=open&", "number")
        identity_line = source_line if defer_decision is None else defer_decision
        matches = [
            row
            for row in rows
            if "pull_request" not in row
            and isinstance(row.get("body"), str)
            and identity_line in cast(str, row["body"]).splitlines()
            and (defer_decision is not None or row.get("title") == title)
        ]
        if not matches:
            return NativeWriteResult("absent")
        if len(matches) != 1:
            return NativeWriteResult("unknown")
        row = matches[0]
        actual = row.get("number")
        gov = self.reader.governance()
        actual_body = cast(str, row["body"])
        if (
            gov.repository != repository
            or type(actual) is not int
            or not _native_issue_matches(gov, row, actual)
        ):
            return NativeWriteResult("unknown")
        if defer_decision is not None:
            source_lines = [line for line in actual_body.splitlines() if line.startswith("Source:")]
            decisions = [
                line for line in actual_body.splitlines() if line.startswith("Defer-Decision:")
            ]
            if decisions != [defer_decision] or not github_comment_has_app_provenance(
                row, actor=repository.split("/")[0], app_slug="chatgpt-codex-connector"
            ):
                return NativeWriteResult("unknown")
            if not source_lines:
                # An exact unique native tracker is identifiable, but its
                # missing source must be repaired through the same writer.
                return NativeWriteResult("held", actual)
            if source_lines != [source_line]:
                return NativeWriteResult("unknown")
        facts = self.reader.evidence(row)
        if (
            not _source_qualified(gov, row, facts)
            or facts.repository_source_qualified is not True
            or facts.source != source
            or (defer_decision is None and (actual_body != body or facts.change is not None))
        ):
            return NativeWriteResult("unknown")
        return NativeWriteResult("observed", actual)

    def create_related_issue(
        self, selected: WorkSelection, *, title: str, body: str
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
        decision = decisions[0]
        decision_id = int(match[1])
        try:
            if parse_issue_change(body) is not None:
                return NativeWriteResult("held")
            # Verify native exact parent decision, not a title or guessed
            # scope. Existing domain authority qualifies its approved meaning.
            if not qualified_owner_decision_source(
                self.reader, selected.repository, number, decision_id
            ):
                return NativeWriteResult("unknown")

            def observe() -> NativeWriteResult:
                if not qualified_owner_decision_source(
                    self.reader, selected.repository, number, decision_id
                ):
                    return NativeWriteResult("unknown")
                return self._observe_intake(
                    selected.repository,
                    f"issue:{number}",
                    line,
                    title,
                    body,
                    defer_decision=decision,
                )

            found = observe()
            if found.status == "held" and type(found.identity) is int:
                target = found.identity
                row = self.reader.issue(target)
                before = None if row is None else row.get("body")
                if (
                    row is None
                    or not isinstance(before, str)
                    or decision not in before.splitlines()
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
                        return NativeWriteResult("unknown")
                    if actual.get("body") == before:
                        result = observe()
                        if result.status == "held" and result.identity == target:
                            return NativeWriteResult("absent")
                    return NativeWriteResult("unknown")

                return self._perform(
                    selected,
                    "update_issue",
                    params,
                    observe_repair,
                    authority_data={**params, "expected_body": before, "defer_decision": decision},
                )
            return self._perform(
                selected,
                "create_issue",
                {"repository_full_name": selected.repository, "title": title, "body": body},
                observe,
            )
        except (ValueError, OSError):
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
        self, selected: WorkSelection, *, decision_id: int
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
            },
            expected_base=governance.revision,
            before_write=observe,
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
                )
            except (ValueError, OSError, KeyError, TypeError):
                return NativeWriteResult("unknown")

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
                    return NativeWriteResult("absent")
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
                return NativeWriteResult("absent", evidence_ids=evidence.evidence_ids)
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
