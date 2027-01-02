"""Lead's same-Issue semantic work through the existing narrow native writer.

A question is the actual Human-facing semantic artifact, not a workflow result.
The semantic Lead supplies content and judgment; no successor, route, or new
selection is accepted here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import quote

import yaml

from investment_strategy.human_authority import (
    decision_comment_from_raw,
    escalation_response_ref,
    is_human_decision_approved,
    label_event_from_raw,
    parse_decision_ref,
)
from investment_strategy.native_github_facts import github_comment_has_app_provenance
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    FollowUpRelation,
    Native,
    WorkSelection,
    _existing_repository_admission,
    parse_issue_change,
    replacement_ref,
)

if TYPE_CHECKING:
    from investment_strategy.scheduled_agent_effects import (
        NativeFileEdit,
        NativeIntegration,
        NativeResourceReader,
        NativeWorkWriter,
        NativeWriteResult,
    )
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader

_HEADER = "## HUMAN_DECISION_REQUIRED"


@dataclass(frozen=True)
class CurrentQuestion:
    clear: bool | None
    question_id: int | None = None
    answer_id: int | None = None


def current_question(
    reader: NativeResourceReader,
    row: Native,
    *,
    repository: str | None = None,
    applicable: Callable[[Native], bool | None] | None = None,
    observed_comments: tuple[Native, ...] | None = None,
) -> CurrentQuestion:
    """Observe the actual question and exact Human authority on this Issue.

    The latest canonical question is the current question. Ordinary prose
    and unrelated branch revisions are not evidence of a response.
    """
    try:
        number = row["number"]
        if type(number) is not int or number <= 0:
            return CurrentQuestion(None)
        repository = repository or reader.governance().repository
        owner = repository.split("/", 1)[0]
        url = f"https://api.github.com/repos/{repository}/issues/{number}"
        comments = reader.comments(number) if observed_comments is None else observed_comments
        questions = []
        for raw in comments:
            body = raw.get("body")
            if not isinstance(body, str) or not body.startswith(_HEADER + "\n"):
                continue
            if not github_comment_has_app_provenance(
                raw, actor=owner, app_slug="chatgpt-codex-connector"
            ):
                continue
            parsed = decision_comment_from_raw(raw)
            if raw.get("issue_url") != url or parsed.updated_at != parsed.created_at:
                return CurrentQuestion(None)
            questions.append(parsed)
        if not questions:
            return CurrentQuestion(True)
        latest = max(questions, key=lambda item: (item.created_at, item.id))
        # Equivalent native duplicate comments retain the earliest response
        # anchor, matching the existing writer's logical evidence identity.
        question = min(
            (item for item in questions if item.body == latest.body),
            key=lambda item: (item.created_at, item.id),
        )
        if applicable is not None:
            raw_question = next(raw for raw in comments if raw.get("id") == question.id)
            relevance = applicable(raw_question)
            if relevance is not True:
                return CurrentQuestion(None if relevance is None else True, question.id)
        ref = escalation_response_ref(question.id)
        # Parse only qualification-relevant responses; ordinary prose is not
        # an inferred decision. Retain the existing exact provenance predicate.
        decisions = tuple(
            decision_comment_from_raw(raw)
            for raw in comments
            if raw.get("issue_url") == url
            and isinstance(raw.get("body"), str)
            and parse_decision_ref(cast(str, raw["body"])) is not None
        )
        answers = tuple(
            answer
            for answer in decisions
            if parse_decision_ref(answer.body) == ref
            and answer.created_at > question.created_at
            and answer.author == owner
            and answer.provenance_available
            and answer.performed_via_github_app is None
        )
        if not answers:
            return CurrentQuestion(False, question.id)
        labels = row.get("labels")
        if not isinstance(labels, list):
            return CurrentQuestion(None, question.id)
        approval = any(
            isinstance(label, dict) and label.get("name") == "human:approved" for label in labels
        )
        events = tuple(
            label_event_from_raw(raw)
            for raw in reader.read_collection(f"/issues/{number}/events?", "id")
            if raw.get("event") == "labeled"
        )
        if not is_human_decision_approved(
            expected_ref=ref,
            approval_label_present=approval,
            comments=decisions,
            label_events=events,
        ):
            return CurrentQuestion(False, question.id)
        answer = max(answers, key=lambda item: (item.created_at, item.id))
        return CurrentQuestion(True, question.id, answer.id)
    except (KeyError, TypeError, ValueError):
        return CurrentQuestion(None)


def qualify_current_native_target(
    reader: ConnectorCurrentReader,
    row: Native,
    facts: CurrentEvidence,
    *,
    gov: CurrentGovernance | None = None,
) -> CurrentEvidence:
    """Replace structural target claims with the actual native current objects.

    Lead's semantic assessment may determine adequacy and material scope but
    cannot supply a PR/ref identity in place of native readback.
    """
    from investment_strategy.native_github_facts import github_pr_identity_is_coherent
    from investment_strategy.scheduled_agent_effects import (
        _source_branch,
        _valid_branch,
        observe_candidate_withdrawal,
        observe_native_branch,
        qualified_owner_decision_source,
    )

    try:
        body = row.get("body")
        number = row.get("number")
        if not isinstance(body, str) or type(number) is not int or number <= 0:
            return replace(facts, identity_qualified=None)
        declared = parse_issue_change(body)
        if declared != facts.change:
            return replace(facts, identity_qualified=False)
        if facts.repository_source_qualified is True and not _existing_repository_admission(
            reader.repository, row, facts
        ):
            # New derived intake must still prove the precise repository source.
            # Independent prior admission of this Work is not a new intake.
            links = [
                line.removeprefix("Source: ")
                for line in body.splitlines()
                if line.startswith("Source: ")
            ]
            if len(links) != 1 or facts.source is None:
                return replace(facts, repository_source_qualified=False)
            if links[0].startswith("#"):
                if not links[0][1:].isdigit() or facts.source != f"issue:{links[0][1:]}":
                    return replace(facts, repository_source_qualified=False)
                parent = reader.issue(int(links[0][1:]))
                if (
                    parent is None
                    or parent.get("number") != int(links[0][1:])
                    or parent.get("url") != f"{reader.root}/issues/{links[0][1:]}"
                    or int(links[0][1:]) == number
                ):
                    return replace(facts, repository_source_qualified=None)
                decisions = [
                    item for item in body.splitlines() if item.startswith("Defer-Decision:")
                ]
                decision = (
                    re.fullmatch(r"Defer-Decision: issuecomment:([1-9]\d*)", decisions[0])
                    if len(decisions) == 1
                    else None
                )
                if decision is None or not qualified_owner_decision_source(
                    reader, reader.repository, int(links[0][1:]), int(decision[1])
                ):
                    return replace(facts, repository_source_qualified=False)
            elif links[0] != facts.source:
                return replace(facts, repository_source_qualified=False)
            if not github_comment_has_app_provenance(
                row, actor=reader.repository.split("/", 1)[0], app_slug="chatgpt-codex-connector"
            ):
                return replace(facts, repository_source_qualified=False)
        if declared is None:
            if any(value is not None for value in (facts.pr_number, facts.head, facts.ref)):
                return replace(facts, identity_qualified=False)
            return facts
        canonical = _source_branch(declared)
        if canonical is None:
            return replace(facts, identity_qualified=False)
        gov = gov or reader.governance()
        owner = reader.repository.split("/", 1)[0]
        branches = [canonical]
        replacement: str | None = None
        rejected = facts.rejected_candidate
        if rejected is not None:
            if (
                type(rejected.pr_number) is not int
                or rejected.pr_number <= 0
                or type(rejected.decision_id) is not int
                or rejected.decision_id <= 0
                or not isinstance(rejected.head, str)
                or re.fullmatch(r"[0-9a-f]{40}", rejected.head) is None
                or not _valid_branch(rejected.ref)
                or rejected.ref == gov.default_branch
                or observe_candidate_withdrawal(
                    reader,
                    reader.repository,
                    number,
                    rejected.pr_number,
                    rejected.head,
                    rejected.ref,
                    rejected.decision_id,
                    gov,
                ).status
                != "observed"
            ):
                return replace(facts, identity_qualified=None)
            replacement = replacement_ref(declared, rejected.pr_number)
            if replacement == rejected.ref or not _valid_branch(replacement):
                return replace(facts, identity_qualified=None)
            branches = list(dict.fromkeys((canonical, rejected.ref, replacement)))
        hinted_pr: Native | None = None
        # The independently resolved current Work may already have a linked
        # native carrier from an earlier implementation. The host supplies
        # its actual PR identity as a read pointer, not a branch or result to
        # trust. Establish it by exact native identity and read both bounded
        # carrier inventories so an older merge cannot mask the live PR.
        if facts.pr_number is not None:
            if type(facts.pr_number) is not int or facts.pr_number <= 0:
                return replace(facts, identity_qualified=None)
            hinted_pr = reader.read_object(f"/pulls/{facts.pr_number}")
            linked = github_pr_identity_is_coherent(
                hinted_pr,
                repository=reader.repository,
                issue_number=number,
                default_branch=gov.default_branch,
            )
            if (
                hinted_pr.get("number") != facts.pr_number
                or linked is None
                or not _valid_branch(linked[0])
                or linked[0] == gov.default_branch
            ):
                return replace(facts, identity_qualified=None)
            if linked[0] not in branches:
                if not _existing_repository_admission(reader.repository, row, facts):
                    return replace(facts, identity_qualified=None)
                if replacement is not None:
                    return replace(facts, identity_qualified=None)
                branches.append(linked[0])
        prs: list[Native] = []
        branch_by_pr: dict[object, str] = {}
        for candidate in branches:
            for native_row in reader.read_collection(
                f"/pulls?state=all&head={owner}:{quote(candidate, safe='/')}&", "number"
            ):
                pr_id = native_row.get("number")
                if pr_id in branch_by_pr:
                    return replace(facts, identity_qualified=None)
                branch_by_pr[pr_id] = candidate
                prs.append(native_row)
        if hinted_pr is not None:
            hint_head = hinted_pr.get("head")
            hint_branch = hint_head.get("ref") if isinstance(hint_head, Mapping) else None
            if branch_by_pr.get(facts.pr_number) != hint_branch:
                return replace(facts, identity_qualified=None)
        branch = canonical
        if replacement is not None and rejected is not None:
            if branch_by_pr.get(rejected.pr_number) != rejected.ref or any(
                item.get("state") not in ("open", "closed")
                or item.get("state") == "open"
                and branch_by_pr.get(item.get("number")) != replacement
                for item in prs
            ):
                return replace(facts, identity_qualified=None)
            # The rejected PR and ref remain actual history, not current material.
            prs = [item for item in prs if branch_by_pr.get(item.get("number")) == replacement]
            branch = replacement
        # Physical cleanup needs observation of the actual selected native ref.
        head: str | None = None

        def unlinked() -> CurrentEvidence:
            return replace(
                facts,
                pr_number=None,
                native_pr=None,
                head=head,
                base=reader.source_revision if head is not None else None,
                ref=branch if head is not None or replacement is not None else None,
                native_ref_sha=head,
                proposal_complete=False,
                merged=False,
            )

        if not prs:
            head = observe_native_branch(reader, branch)
            return unlinked()
        # Native history does not become a second control plane. Only one
        # live PR may own this source branch; older merged PRs remain facts.
        # In the no-open case choose latest actual merge from native chronology.
        if len(prs) == 1:
            current_pr = prs[0]
        else:
            opened = [item for item in prs if item.get("state") == "open"]
            closed = [
                item
                for item in prs
                if item.get("state") == "closed"
                and "merged_at" in item
                and (item["merged_at"] is None or isinstance(item["merged_at"], str))
            ]
            if len(opened) > 1 or len(closed) + len(opened) != len(prs):
                return replace(facts, identity_qualified=None)
            merged = [item for item in closed if isinstance(item["merged_at"], str)]
            if not opened and not merged:
                # Closed-only history is not a resumable unlinked carrier.
                return replace(facts, identity_qualified=None)
            current_pr = (
                opened[0]
                if opened
                else max(
                    merged, key=lambda item: (str(item.get("merged_at")), int(str(item["number"])))
                )
            )
        pr_number = current_pr.get("number")
        if type(pr_number) is not int or pr_number <= 0:
            return replace(facts, identity_qualified=None)
        branch = branch_by_pr[pr_number]
        pr = (
            hinted_pr
            if hinted_pr is not None and pr_number == facts.pr_number
            else reader.read_object(f"/pulls/{pr_number}")
        )
        head = observe_native_branch(reader, branch)
        native = github_pr_identity_is_coherent(
            pr,
            repository=reader.repository,
            issue_number=number,
            default_branch=gov.default_branch,
        )
        base = pr.get("base")
        if (
            pr.get("number") != pr_number
            or native is None
            or native[0] != branch
            or not isinstance(base, Mapping)
            or not isinstance(base.get("sha"), str)
            or re.fullmatch(r"[0-9a-f]{40}", cast(str, base["sha"])) is None
            or type(pr.get("merged")) is not bool
            or (current_pr.get("state") is not None and current_pr.get("state") != pr.get("state"))
        ):
            return replace(facts, identity_qualified=None)
        if pr.get("state") == "closed" and pr.get("merged") is False:
            # Retain observed native identity for exact read-only withdrawal
            # reconciliation. It cannot qualify as an open or unlinked target.
            return replace(
                facts,
                pr_number=pr_number,
                native_pr=pr,
                head=native[1],
                base=gov.revision,
                ref=branch,
                native_ref_sha=head,
                proposal_complete=False,
                merged=False,
            )
        if (
            pr.get("merged") is True
            and head not in (None, native[1])
            and row.get("state") == "open"
        ):
            # A genuine follow-up has advanced the same Change branch from
            # the current default, after the previous integration settled.
            from investment_strategy.scheduled_agent_merge_acceptance import (
                native_contains,
                observed_merged_commit,
            )

            settled = observed_merged_commit(reader, pr, head=native[1], default=gov.revision)
            if not (settled and native_contains(reader, settled[0], head)):
                return replace(facts, identity_qualified=None)
            return replace(
                facts,
                pr_number=None,
                native_pr=None,
                head=head,
                base=gov.revision,
                ref=branch,
                native_ref_sha=head,
                proposal_complete=False,
                merged=False,
            )
        return replace(
            facts,
            pr_number=pr_number,
            native_pr=pr,
            head=native[1],
            # An open PR targets the actual current default ref. The raw
            # metadata SHA can lag; historical merged geometry is qualified
            # separately from the immutable native merge parents.
            base=gov.revision if pr.get("merged") is False else cast(str, base["sha"]),
            ref=branch,
            native_ref_sha=head,
            merged=cast(bool, pr["merged"]),
        )
    except (ValueError, OSError):
        return replace(facts, identity_qualified=None)


def current_authoring_config(source: Callable[[str, str], str], revision: str) -> str:
    """Actual supported semantic adapter context, not a guessed CLI schema."""
    config = source(revision, "openspec/config.yaml")
    parsed = yaml.safe_load(config)
    if not isinstance(parsed, Mapping) or parsed.get("schema") != "spec-driven":
        raise ValueError("unsupported OpenSpec schema")
    baseline = source(revision, ".github/openspec-version").strip()
    adapter = source(revision, ".agents/skills/openspec-semantic-adapter.md")
    if baseline != "1.9.0" or "2826b8889e5223a9a8095d4428b60b56597e1020" not in adapter:
        raise ValueError("unqualified semantic adapter")
    return config


def _missing_required_change_paths(paths: Mapping[str, str], change: str) -> tuple[str, ...]:
    prefix = f"openspec/changes/{change}/"
    return tuple(
        prefix + name
        for name in ("proposal.md", "design.md", "tasks.md")
        if not paths.get(prefix + name, "").strip()
    )


def complete_change_paths(paths: Mapping[str, str], change: str) -> bool:
    prefix = f"openspec/changes/{change}/"
    if _missing_required_change_paths(paths, change):
        return False
    specs = [
        body
        for path, body in paths.items()
        if re.fullmatch(re.escape(prefix) + r"specs/[^/]+/spec\.md", path)
    ]
    if specs:
        return all(body.strip() for body in specs)
    metadata = paths.get(prefix + ".openspec.yaml")
    if metadata is None:
        return False
    parsed = yaml.safe_load(metadata)
    return isinstance(parsed, Mapping) and parsed.get("skip_specs") is True


class LeadWork:
    """Direct callable used by Lead's current-work Skills, with one selection."""

    def __init__(self, writer: NativeWorkWriter, selected: WorkSelection) -> None:
        self.writer = writer
        self.selected = selected

    def _owns_authoring(self) -> bool:
        return self.selected.role == "lead" and self.selected.skill in (
            "openspec-explore",
            "openspec-change",
        )

    def question(self, body: str) -> NativeWriteResult:
        from investment_strategy.scheduled_agent_effects import NativeWriteResult

        if not self._owns_authoring() or not body.startswith(_HEADER + "\n"):
            return NativeWriteResult("held")
        return self.writer.evidence(self.selected, body)

    def close(self, disposition: str) -> NativeWriteResult:
        from investment_strategy.scheduled_agent_effects import NativeWriteResult

        if not self._owns_authoring():
            return NativeWriteResult("held")
        if self.selected.change is not None:
            return self.writer.retire_non_delivery(self.selected, disposition)
        if not disposition.startswith(("no-go:", "no-change:")):
            return NativeWriteResult("held")
        number = self.selected.issue_number
        row = self.writer.reader.issue(number) if number is not None else None
        if row is None:
            return NativeWriteResult("unknown")
        if row.get("state") == "closed":
            return self.writer.close_nonformal(self.selected, disposition)
        proof = self.writer.evidence(self.selected, disposition)
        if proof.status != "observed":
            return proof
        return self.writer.close_nonformal(self.selected, disposition)

    def research(self, evidence: str) -> NativeWriteResult:
        """Preserve actual source-backed findings, not a progress marker.

        An explicit required defer uses three lines: Required-Defer: <bounded
        outcome>, Affected-Dependents: <Issue set or none>, Prerequisites:
        <Issue set or none>. Sets are comma-separated #N native Issues.
        """
        from investment_strategy.scheduled_agent_effects import NativeWriteResult

        if not self._owns_authoring() or not evidence.strip():
            return NativeWriteResult("held")
        return self.writer.evidence(self.selected, evidence)

    def required_tracker(
        self, *, title: str, body: str, relations: tuple[FollowUpRelation, ...] = ()
    ) -> NativeWriteResult:
        """Recover this decision; explicitly qualify any ambiguous dependent relation."""
        from investment_strategy.scheduled_agent_effects import NativeWriteResult

        if not self._owns_authoring():
            return NativeWriteResult("held")
        return self.writer.create_related_issue(
            self.selected, title=title, body=body, relations=relations
        )

    def activate(self, *, before: str, change: str) -> WorkSelection | None:
        """Retain the same selected work and bind only the actual native Change."""
        import re

        if not self._owns_authoring() or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", change):
            return None
        if self.selected.change not in (None, change) or change == "unset":
            return None
        if self.selected.change is None:
            if before.splitlines().count("Change: unset") != 1:
                return None
            after = before.replace("Change: unset", f"Change: {change}", 1)
            effect = self.writer.update_issue_body(self.selected, before=before, after=after)
            if effect.status != "observed":
                return None
        return self.writer.bind_current_change(self.selected, change)

    def withdraw_rejected_candidate(self, *, decision_id: int) -> NativeWriteResult:
        """Withdraw only the exact candidate under the existing writer's authority."""
        return self.writer.withdraw_rejected_candidate(self.selected, decision_id=decision_id)

    def _candidate_context(
        self, parent: str, files: tuple[NativeFileEdit, ...]
    ) -> tuple[bool, bool, tuple[str, ...]]:
        """Return qualified context, complete-set readiness and absent artifacts."""
        reader = self.writer.reader
        source = getattr(reader, "read_source", None)
        if not callable(source) or self.selected.change is None:
            return False, False, ()
        gov = reader.governance()
        current_authoring_config(source, gov.revision)
        commit = reader.read_object(f"/git/commits/{parent}")
        tree = commit.get("tree")
        if (
            commit.get("sha") != parent
            or not isinstance(tree, Mapping)
            or not isinstance(tree.get("sha"), str)
        ):
            return False, False, ()
        known_paths = self.writer._tree(cast(str, tree["sha"]))
        prefix = f"openspec/changes/{self.selected.change}/"
        edits = {item.path: item.content for item in files}
        paths = {
            path: source(parent, path)
            for path in known_paths
            if path.startswith(prefix) and path not in edits
        }
        paths.update(
            {
                path: value
                for path, value in edits.items()
                if path.startswith(prefix) and value is not None
            }
        )
        if not paths and not edits:
            from investment_strategy.scheduled_agent_archive_freshness import _archive_snapshot

            archived = _archive_snapshot(
                {path: entry[2] for path, entry in known_paths.items()}, self.selected.change
            )
            if archived is not None:
                directory, contents = next(iter(archived.items()))
                paths = {
                    prefix + relative: source(
                        parent, f"openspec/changes/archive/{directory}/{relative}"
                    )
                    for relative in contents
                }
        # Read canonical input for every affected existing capability from
        # the actual current default tree. New ones have no canonical baseline.
        base_commit = reader.read_object(f"/git/commits/{gov.revision}")
        base_tree = base_commit.get("tree")
        if not isinstance(base_tree, Mapping) or not isinstance(base_tree.get("sha"), str):
            return False, False, ()
        base_paths = (
            known_paths
            if gov.revision == parent
            else self.writer._tree(cast(str, base_tree["sha"]))
        )
        for path in paths:
            if path.startswith(prefix + "specs/"):
                canonical = "openspec/" + path.removeprefix(prefix)
                if canonical in base_paths:
                    source(gov.revision, canonical)
        return (
            bool(paths),
            complete_change_paths(paths, self.selected.change),
            _missing_required_change_paths(paths, self.selected.change),
        )

    def link_existing_candidate(self, *, title: str, body: str) -> NativeWriteResult:
        """Resume a physically persisted branch whose linked Draft was not observed."""
        from investment_strategy.scheduled_agent_effects import NativeWriteResult

        if (
            not self._owns_authoring()
            or self.selected.skill != "openspec-change"
            or self.selected.head is None
            or self.selected.pr_number is not None
        ):
            return NativeWriteResult("held")
        try:
            qualified, complete, _ = self._candidate_context(self.selected.head, ())
            if not qualified or not complete:
                return NativeWriteResult("held")
        except (ValueError, OSError, yaml.YAMLError):
            return NativeWriteResult("unknown")
        return self.writer.candidate_pr(
            self.selected,
            head=self.selected.head,
            base=self.selected.base or self.selected.revision,
            title=title,
            body=body,
        )

    def persist_candidate(
        self,
        *,
        parent: str,
        tree: str,
        files: tuple[NativeFileEdit, ...],
        message: str,
        title: str,
        body: str,
        operation: Literal["feature", "integrate"],
        integration: NativeIntegration | None = None,
    ) -> NativeWriteResult:
        """Persist authored exact artifact bytes; link Draft only when complete.

        Strict and independent semantic review remain separate actual evidence;
        this method never claims either from a successful candidate write.
        """
        from investment_strategy.scheduled_agent_effects import (
            NativeWriteResult,
            _candidate_branch,
            candidate_file_request,
            candidate_refusal,
            with_completed_effects,
        )
        from investment_strategy.scheduled_agent_work_mode_wake import invocation_reads

        # One public authoring operation can reuse exact immutable inputs
        # across context, materialization, rebind and Draft linking. Mutable
        # authority and affected-target observations remain fresh.
        with invocation_reads(self.writer.reader):
            if not self._owns_authoring() or self.selected.skill != "openspec-change":
                return NativeWriteResult("held")
            if self.selected.change is None:
                return NativeWriteResult("held")
            try:
                qualified, complete, missing_paths = self._candidate_context(parent, files)
                if not qualified:
                    if missing_paths:
                        return candidate_refusal(
                            self.selected,
                            "persist_candidate",
                            "candidate_context",
                            {
                                "parent": parent,
                                "tree": tree,
                                "files": candidate_file_request(files),
                                "operation": operation,
                                "message": message,
                                "title": title,
                                "body": body,
                            },
                            {"observed": {"missing_paths": missing_paths}},
                        )
                    return NativeWriteResult("held")
            except (ValueError, OSError, yaml.YAMLError):
                return NativeWriteResult("unknown")
            saved = self.writer.materialize_candidate(
                self.selected,
                parent=parent,
                tree=tree,
                files=files,
                message=message,
                operation=operation,
                integration=integration,
            )
            if saved.status != "observed" or not isinstance(saved.identity, str):
                return saved
            # Keep the same selected responsibility, but advance its native
            # preimage only to the exact observed affected target. A competitor
            # arriving between save and bind cannot become continuation authority.
            rebound = self.writer.bind_current_change(self.selected, self.selected.change)
            if (
                rebound is None
                or rebound.head != saved.identity
                or rebound.pr_number != self.selected.pr_number
                or rebound.ref != _candidate_branch(self.selected)
                or rebound.base is None
            ):
                return with_completed_effects(NativeWriteResult("unknown"), saved.completed_effects)
            self.selected = rebound
            if not complete or self.selected.pr_number is not None:
                return saved
            linked = self.writer.candidate_pr(
                self.selected,
                head=saved.identity,
                base=self.selected.base or self.selected.revision,
                title=title,
                body=body,
            )
            return with_completed_effects(linked, saved.completed_effects)
