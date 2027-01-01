"""Message-only manual adapter; all remote reads use the host's native Connector."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from email.message import Message
from hashlib import sha256
from io import BytesIO
from typing import TYPE_CHECKING, cast
from urllib.error import HTTPError

from investment_strategy.native_github_facts import (
    _GITHUB_GET_WAIT_BUDGET,
    ConnectorAttempt,
    ConnectorObservation,
    _github_rate_delay,
    connector_attempt,
    connector_read_target,
)
from investment_strategy.native_review_work import CorrectionSource, ReviewSource, current_reviews
from investment_strategy.workflow_dispatch import (
    CurrentEvidence,
    CurrentGovernance,
    DependencyBinding,
    DependencyOutcome,
    EnumerationEvidence,
    Native,
    NativeReader,
    ObservationProvenance,
    WakeResult,
    WorkSelection,
    _target_qualified,
    choose_current_work,
    qualified_terminal_delivery,
    retirement_disposition,
)

if TYPE_CHECKING:
    from investment_strategy.scheduled_agent_archive_freshness import (
        HistoricalArchiveBinding,
        OriginalApplicationBinding,
    )
    from investment_strategy.scheduled_agent_effects import NativeWorkWriter


def connector_failure(response: Native | HTTPError, attempt: int = 0) -> tuple[str, float | None]:
    """Use existing transport retry policy on observable Connector metadata.

    Missing status/body/headers remain unknown; no inferred permission or
    rate-limit diagnosis based on a bare number in a tool message.
    """
    status: object
    if isinstance(response, HTTPError):
        status = response.code
        fields: Native = {}
    else:
        nested = response.get("structuredContent")
        fields = {**response, **nested} if isinstance(nested, Mapping) else response
        status = fields.get("status", fields.get("status_code"))
    if type(status) is not int:
        return "unknown", None
    if status in (500, 502, 503, 504):
        return "transient", 0.25 * (2**attempt)
    if status not in (403, 429):
        return ("access" if status == 401 else "unknown"), None
    if isinstance(response, HTTPError):
        kind, delay, _, _ = _github_rate_delay(response, attempt)
        return kind, delay
    headers = Message()
    raw_headers = fields.get("headers")
    if isinstance(raw_headers, Mapping):
        for key, value in raw_headers.items():
            if isinstance(key, str) and isinstance(value, str):
                headers[key] = value
    body = fields.get("body")
    if isinstance(body, Mapping):
        try:
            body = json.dumps(dict(body))
        except (TypeError, ValueError):
            return "unknown", None
    if status == 403 and not isinstance(body, str):
        return "unknown", None
    err = HTTPError(
        "",
        status,
        "",
        headers,
        BytesIO((body or "").encode()) if isinstance(body, str) else BytesIO(),
    )
    kind, delay, _, _ = _github_rate_delay(err, attempt)
    return kind, delay


class ConnectorReadUnavailable(ValueError):
    """Affected native evidence could not be read; never equivalent to absence."""

    def __init__(self, target: str, diagnostic: ConnectorObservation | None = None) -> None:
        super().__init__(target)
        self.diagnostic = diagnostic

    def retain_unattributed(self, diagnostics: list[ConnectorObservation], phase: str) -> None:
        if self.diagnostic is None:
            diagnostics.append(
                ConnectorObservation(
                    "GET",
                    "unknown",
                    "incomplete",
                    "unattributed-source-failure",
                    phase=phase,
                )
            )


@contextmanager
def invocation_diagnostics(
    reader: NativeReader, phase: str = "selection"
) -> Iterator[list[ConnectorObservation]]:
    """Use the actual Reader's invocation-local observation collection."""
    if isinstance(reader, ConnectorCurrentReader):
        with reader.diagnostic_scope(phase) as diagnostics:
            yield diagnostics
    else:
        yield []


@contextmanager
def invocation_reads(reader: NativeReader) -> Iterator[None]:
    """Reuse only exact immutable evidence within one bounded call."""
    if isinstance(reader, ConnectorCurrentReader):
        with reader.immutable_reads():
            yield
    else:
        yield


def manual_wake(message: str, reader: NativeReader) -> WakeResult:
    """The message triggers work but cannot supply identity or authority."""
    with invocation_diagnostics(reader) as diagnostics, invocation_reads(reader):
        try:
            result = choose_current_work(reader)
            if result.selected is not None:
                selection = result.selected
                context = reader.load_skill(selection.revision, selection.role, selection.skill)
                result = replace(result, skill_context=context)
            elif result.reason == "idle" and result.revision is not None:
                context = reader.load_skill(result.revision, "lead", "openspec-explore")
                result = replace(result, skill_context=context)
        except ConnectorReadUnavailable as exc:
            exc.retain_unattributed(diagnostics, "selection")
            result = WakeResult(None, "incomplete")
        return replace(result, diagnostics=tuple(diagnostics))


class ConnectorCurrentReader:
    """Acquire raw native facts, with the host's existing GitHub fetch callable.

    No token, direct API shell, workflow dispatch, receipt, or durable state.
    Semantic/current qualification and idle policy are independently supplied
    by the existing domain owners; they cannot select a different work item.
    """

    def __init__(
        self,
        repository: str,
        source_revision: str,
        get: Callable[[str], Native],
        qualify: Callable[[Native, ConnectorCurrentReader], CurrentEvidence],
        idle_policy: Callable[[str], bool],
        wait: Callable[[float], None] | None = None,
        question_applies: Callable[[Native, Native, ConnectorCurrentReader], bool | None]
        | None = None,
        review_sources: Callable[
            [Native, ConnectorCurrentReader],
            tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]],
        ]
        | None = None,
        dependency_sources: Callable[
            [DependencyBinding, Native, Native, ConnectorCurrentReader], str | None
        ]
        | None = None,
    ) -> None:
        if repository != "royhsu-work/investment-strategy":
            raise ValueError("unexpected repository")
        self.repository = repository
        self.source_revision = source_revision
        self._get = get
        self._qualify = qualify
        self._idle_policy = idle_policy
        self._wait = wait or time.sleep
        self._question_applies = question_applies
        self._review_sources = review_sources
        self._dependency_sources = dependency_sources
        self.root = f"https://api.github.com/repos/{repository}"
        self._diagnostics: list[ConnectorObservation] = []
        self._diagnostic_active = False
        self.diagnostic_phase = "read"
        self._latest: ConnectorObservation | str | None = None
        self._objects: dict[str, Native] | None = None
        self._sources: dict[tuple[str, str], str] | None = None
        self._settled_reviews: dict[tuple[object, ...], CurrentEvidence] | None = None
        self._settled_archives: (
            set[HistoricalArchiveBinding | OriginalApplicationBinding] | None
        ) = None

    @property
    def diagnostics(self) -> tuple[ConnectorObservation, ...]:
        return tuple(self._diagnostics)

    @contextmanager
    def diagnostic_scope(self, phase: str = "read") -> Iterator[list[ConnectorObservation]]:
        if self._diagnostic_active:
            yield self._diagnostics
            return
        self._diagnostics = []
        self._latest = None
        self._diagnostic_active = True
        self.diagnostic_phase = phase
        try:
            yield self._diagnostics
        finally:
            self._diagnostic_active = False
            self.diagnostic_phase = "read"
            self._latest = None

    def unavailable(
        self, target: str, reason: str, *, entered: bool = True
    ) -> ConnectorReadUnavailable:
        if not entered and not self._diagnostic_active:
            self._diagnostics = []
        if target.startswith("/"):
            target = self.root + target
        prior = self._latest
        target = connector_read_target(target)
        if entered and isinstance(prior, str) and connector_read_target(prior) == target:
            record = ConnectorObservation(
                "GET",
                target,
                "incomplete",
                reason,
                (ConnectorAttempt(None, response_present=True),),
                entered=True,
                response_present=True,
                phase=self.diagnostic_phase,
            )
            self._diagnostics.append(record)
        elif entered and isinstance(prior, ConnectorObservation) and prior.target == target:
            record = replace(prior, outcome="incomplete", reason=reason)
            if self._diagnostics and self._diagnostics[-1] is prior:
                self._diagnostics[-1] = record
            else:
                self._diagnostics.append(record)
        else:
            record = ConnectorObservation(
                "GET",
                target,
                "incomplete",
                reason,
                entered=False if not entered else None,
                phase=self.diagnostic_phase,
            )
            self._diagnostics.append(record)
        self._latest = None
        return ConnectorReadUnavailable(target, record)

    def review_evidence(
        self, issue: Native
    ) -> tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]:
        return self._review_sources(issue, self) if self._review_sources else ((), ())

    @contextmanager
    def immutable_reads(self) -> Iterator[None]:
        if self._objects is not None:
            yield
            return
        self._objects, self._sources, self._settled_reviews = {}, {}, {}
        self._settled_archives = set()
        try:
            yield
        finally:
            self._objects = self._sources = self._settled_reviews = None
            self._settled_archives = None

    def historical_archive(self, binding: HistoricalArchiveBinding) -> bool | None:
        """Consume positively qualified immutable archive proof in this operation."""
        from investment_strategy.scheduled_agent_archive_freshness import qualify_archive

        if self._settled_archives is not None and binding in self._settled_archives:
            return True
        result = qualify_archive(self, binding, settled=True)
        if result is True and self._settled_archives is not None:
            self._settled_archives.add(binding)
        return result

    def historical_application(
        self,
        archive: HistoricalArchiveBinding,
        merged_at: str,
        closed_at: str,
        comments: tuple[Native, ...],
    ) -> bool:
        """Reuse original semantic ACCEPT evidence only for the fresh exact source."""
        from investment_strategy.scheduled_agent_archive_freshness import (
            OriginalApplicationBinding,
            _original_application_settlement,
            original_application_sources,
        )

        sources = original_application_sources(comments)
        binding = OriginalApplicationBinding(
            archive, merged_at, closed_at, json.dumps(sources, sort_keys=True)
        )
        if self._settled_archives is not None and binding in self._settled_archives:
            return True
        result = _original_application_settlement(self, binding, sources)
        if result and self._settled_archives is not None:
            self._settled_archives.add(binding)
        return result

    def historical_reviews(
        self,
        number: int,
        facts: CurrentEvidence,
        comments: tuple[Native, ...],
        reviews: tuple[ReviewSource, ...],
        corrections: tuple[CorrectionSource, ...],
        *,
        historical_base: str,
        historical_merge_tree: str,
    ) -> CurrentEvidence:
        # Within this invocation only, exact finalized review and CI evidence
        # of the actual historical merge is reusable while source identities,
        # comments and applicable material facts still match. Fresh current
        # issue, authority, PR, refs and obligations are never cached.
        key = (
            number,
            facts.change,
            facts.pr_number,
            facts.head,
            historical_base,
            historical_merge_tree,
            facts.ref,
            facts.implementation_complete,
            facts.material_revision_required,
            reviews,
            corrections,
            json.dumps(comments, sort_keys=True),
        )
        # PR review submissions can be dismissed or edited after the merge.
        # Unlike already-fresh Issue comments, their native content must be
        # observed anew on each qualification.
        cacheable = not any(report.pr_review is not None for report in reviews)
        if cacheable and self._settled_reviews is not None and key in self._settled_reviews:
            return self._settled_reviews[key]
        result = current_reviews(
            self,
            number,
            facts,
            comments,
            reviews,
            corrections,
            historical_base=historical_base,
            historical_merge_tree=historical_merge_tree,
        )
        if (
            cacheable
            and self._settled_reviews is not None
            and result.independent_review_pass is True
            and result.exact_checks_pass is True
            and result.semantic_review_pass is True
        ):
            self._settled_reviews[key] = result
        return result

    def _text(self, url: str) -> str:
        if not self._diagnostic_active:
            self._diagnostics = []
        self._latest = None
        waited = 0.0
        began = time.monotonic()
        attempts: list[ConnectorAttempt] = []
        retry = "declined"
        reason = "transport-unavailable"
        for attempt in range(3):
            try:
                response = self._get(url)
            except HTTPError as exc:
                kind, delay = connector_failure(exc, attempt)
                attempts.append(connector_attempt(exc, kind))
                reason = "http-error"
            except (OSError, ValueError):
                attempts.append(connector_attempt(None, "unknown"))
                reason = "callback-exception"
                break
            else:
                if not isinstance(response, Mapping):
                    attempts.append(connector_attempt(None, "unknown"))
                    reason = "malformed-envelope"
                    break
                structured = response.get("structuredContent")
                if (
                    response.get("isError") is False
                    and isinstance(structured, Mapping)
                    and structured.get("url") == url
                    and isinstance(content := structured.get("content"), str)
                    and response.get("truncated") is not True
                ):
                    if not attempts:
                        self._latest = url
                        return content
                    attempts.append(connector_attempt(response, None))
                    record = ConnectorObservation(
                        "GET",
                        connector_read_target(url),
                        "complete",
                        "recovered",
                        tuple(attempts),
                        "recovered",
                        waited,
                        time.monotonic() - began,
                        True,
                        True,
                        phase=self.diagnostic_phase,
                    )
                    self._latest = record
                    self._diagnostics.append(record)
                    return content
                kind, delay = connector_failure(response, attempt)
                attempts.append(connector_attempt(response, kind))
                reason = "transport-unavailable"
                if response.get("isError") is False:
                    reason = (
                        "response-identity-mismatch"
                        if isinstance(structured, Mapping) and structured.get("url") != url
                        else "truncated-response"
                        if response.get("truncated") is True
                        else "malformed-envelope"
                    )
            if attempt >= 2:
                retry = "attempt-budget-exhausted"
                break
            if delay is None:
                retry = "no-qualified-delay"
                break
            if delay > _GITHUB_GET_WAIT_BUDGET - waited:
                retry = "wait-budget-exhausted"
                break
            self._wait(delay)
            waited += delay
        target = connector_read_target(url)
        record = ConnectorObservation(
            "GET",
            target,
            "incomplete",
            reason,
            tuple(attempts),
            retry,
            waited,
            time.monotonic() - began,
            True,
            phase=self.diagnostic_phase,
        )
        self._diagnostics.append(record)
        raise ConnectorReadUnavailable(target, record)

    def _native(self, path: str) -> object:
        url = self.root + path
        content = self._text(url)
        duplicate = False

        def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
            nonlocal duplicate
            result: dict[str, object] = {}
            for name, value in pairs:
                if name in result:
                    duplicate = True
                    raise ValueError("duplicate native JSON field")
                result[name] = value
            return result

        try:
            return json.loads(content, object_pairs_hook=unique)
        except ValueError as exc:
            raise self.unavailable(
                url, "duplicate-json-field" if duplicate else "malformed-json"
            ) from exc

    def read_object(self, path: str) -> Native:
        """Read exact native domain evidence with the same Connector owner."""
        if self._objects is not None and path in self._objects:
            self._latest = None
            return self._objects[path]
        value = self._native(path)
        if not isinstance(value, Mapping):
            raise self.unavailable(path, "malformed-object")
        result = cast(Native, value)
        if self._objects is not None:
            oid = re.fullmatch(r"/git/(?:commits|trees)/([0-9a-f]{40})(?:\?recursive=1)?", path)
            comparison = re.fullmatch(r"/compare/([0-9a-f]{40})\.\.\.[0-9a-f]{40}", path)
            if (
                oid
                and result.get("sha") == oid[1]
                and result.get("truncated") is not True
                or (
                    comparison
                    and isinstance(base := result.get("base_commit"), Mapping)
                    and base.get("sha") == comparison[1]
                )
            ):
                self._objects[path] = result
        return result

    def _paged(self, path: str, identity: str) -> tuple[Native, ...]:
        rows: list[Native] = []
        seen: set[int | str] = set()
        page = 1
        while True:
            page_path = f"{path}per_page=100&page={page}"
            value = self._native(page_path)
            if not isinstance(value, list) or len(value) > 100:
                raise self.unavailable(page_path, "malformed-page")
            for row in value:
                if not isinstance(row, Mapping):
                    raise self.unavailable(page_path, "malformed-page-row")
                number = row.get(identity)
                if identity in ("name", "sha"):
                    if (
                        not isinstance(number, str)
                        or not number
                        or number in seen
                        or (identity == "sha" and re.fullmatch(r"[0-9a-f]{40}", number) is None)
                    ):
                        raise self.unavailable(
                            page_path,
                            "duplicate-page-identity"
                            if isinstance(number, (int, str)) and number in seen
                            else "malformed-page-identity",
                        )
                elif type(number) is not int or number <= 0 or number in seen:
                    raise self.unavailable(
                        page_path,
                        "duplicate-page-identity"
                        if type(number) is int and number in seen
                        else "malformed-page-identity",
                    )
                rows.append(cast(Native, row))
                seen.add(cast(int | str, number))
            if len(value) < 100:
                return tuple(rows)
            page += 1

    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
        with self.diagnostic_scope():
            return self._paged(path, identity)

    def _pin(self) -> tuple[str, str]:
        repository = self.read_object("")
        branch = repository.get("default_branch")
        if (
            repository.get("full_name") != self.repository
            or not isinstance(branch, str)
            or not branch
            or branch.startswith("refs/")
        ):
            raise self.unavailable(self.root, "repository-identity-mismatch")
        ref = self.read_object(f"/git/ref/heads/{branch}")
        revision = ref.get("object")
        sha = revision.get("sha") if isinstance(revision, Mapping) else None
        if (
            ref.get("ref") != f"refs/heads/{branch}"
            or not isinstance(sha, str)
            or re.fullmatch(r"[0-9a-f]{40}", sha) is None
        ):
            raise self.unavailable(f"/git/ref/heads/{branch}", "ref-identity-mismatch")
        return branch, sha

    def _source(self, revision: str, path: str) -> str:
        key = (revision, path)
        if self._sources is not None and key in self._sources:
            self._latest = None
            return self._sources[key]
        value = self._text(f"https://github.com/{self.repository}/blob/{revision}/{path}")
        if self._sources is not None and re.fullmatch(r"[0-9a-f]{40}", revision):
            self._sources[key] = value
        return value

    def read_text(self, path: str) -> str:
        return self._text(self.root + path)

    def read_source(self, revision: str, path: str) -> str:
        """Exact native source bytes for applicable canonical/config/artifact context."""
        if (
            re.fullmatch(r"[0-9a-f]{40}", revision) is None
            or not path
            or any(part in ("", ".", "..") for part in path.split("/"))
        ):
            raise self.unavailable("source", "invalid-source-input", entered=False)
        return self._source(revision, path)

    def governance(self) -> CurrentGovernance:
        with self.diagnostic_scope():
            branch, revision = self._pin()
            text = self._source(revision, "agents/AGENTS.md")
            return CurrentGovernance(
                self.repository, branch, revision, self.source_revision, self._idle_policy(text)
            )

    def issues(self) -> tuple[tuple[Native, ...], EnumerationEvidence]:
        rows = self.read_collection("/issues?state=open&sort=created&direction=asc&", "number")
        # Native collection page exhaustion supplies completeness; no
        # search-index count or all-state historical inventory is required.
        return rows, EnumerationEvidence(
            len(rows), len(rows), False, True, ObservationProvenance.QUALIFIED
        )

    def issue(self, number: int) -> Native | None:
        try:
            return self.read_object(f"/issues/{number}")
        except ConnectorReadUnavailable:
            return None

    def evidence(self, issue: Native) -> CurrentEvidence:
        with self.diagnostic_scope():
            try:
                facts = self._qualify(issue, self)
                if facts.scope_qualified is not True:
                    return facts
                from investment_strategy.native_lead_work import (
                    current_question,
                    qualify_current_native_target,
                )

                gov = self.governance() if facts.change is not None else None
                facts = qualify_current_native_target(self, issue, facts, gov=gov)
                number = issue.get("number")
                if type(number) is not int:
                    raise self.unavailable("issue", "invalid-issue-identity", entered=False)
                # Actual native observations must qualify the affected target for
                # both selection and later writes. A formerly selected PR can
                # move or become unobservable before a write, even when a trusted
                # semantic assessment still considers its material scope valid.
                # Complete native absence is an ordinary unlinked current target;
                # a coherent current PR/ref is actual progress, not old route
                # completion. Preserve any independently qualified host hold.
                comments = None
                retirement = False
                if (
                    gov is not None
                    and facts.identity_qualified is True
                    and facts.native_pr is not None
                    and facts.native_pr.get("state") == "closed"
                    and facts.merged is False
                ):
                    comments = self.comments(number)
                    retirement = (
                        retirement_disposition(self.repository, number, facts, comments) is not None
                    )
                if facts.identity_qualified is not True or (
                    gov is not None
                    and not _target_qualified(gov, number, facts, retirement=retirement)
                ):
                    facts = replace(facts, affected_resource_clear=None)
                if (
                    facts.human_decision_clear is not True
                    or facts.affected_resource_clear is not True
                ):
                    # Never export unqualified terminal claims. Do not spend
                    # additional review/gate work on the unsettled target.
                    return replace(
                        facts, formal_terminal=None, canonical_complete=None, cleanup_clear=None
                    )
                applies = self._question_applies
                comments = self.comments(number) if comments is None else comments
                question = current_question(
                    self,
                    issue,
                    repository=self.repository,
                    applicable=(None if applies is None else lambda raw: applies(issue, raw, self)),
                    observed_comments=comments,
                )
                facts = replace(facts, human_decision_clear=question.clear)
                if (
                    question.clear is True
                    and facts.proposal_complete is True
                    and facts.identity_qualified is True
                    and facts.merged is False
                    and facts.pr_number is not None
                ):
                    reviews, corrections = self.review_evidence(issue)
                    facts = current_reviews(self, number, facts, comments, reviews, corrections)
                if facts.merged is True and facts.identity_qualified is True:
                    from investment_strategy.scheduled_agent_archive_freshness import (
                        qualify_native_completion,
                    )

                    if gov is None:
                        return CurrentEvidence(None, None, None)

                    def review_sources() -> tuple[
                        tuple[ReviewSource, ...], tuple[CorrectionSource, ...]
                    ]:
                        return self.review_evidence(issue)

                    facts = qualify_native_completion(
                        self, issue, facts, comments, review_sources, gov=gov
                    )
                return facts
            except ConnectorReadUnavailable as exc:
                exc.retain_unattributed(self._diagnostics, self.diagnostic_phase)
                return CurrentEvidence(None, None, None, affected_resource_clear=None)

    def dependency_outcome(
        self,
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        facts: CurrentEvidence,
    ) -> DependencyOutcome | None:
        """Verify exact native source lineage supplied by the existing domain owner."""
        with self.diagnostic_scope():
            from investment_strategy.native_openspec_sections import _canonical_sections

            source = self._dependency_sources
            if source is None:
                return None
            assessment = DependencyOutcome.decode(source(binding, dependent, prerequisite, self))
            if (
                assessment is None
                or assessment.binding != binding
                or not assessment.required_outcome.strip()
                or not assessment.evidence
                or assessment.disposition != "fulfilled"
            ):
                return None
            gov = self.governance()
            if gov.revision != binding.revision or gov.source_revision != binding.revision:
                return None
            if facts.native_pr is None:
                return None
            prior_merge = facts.native_pr.get("merge_commit_sha")
            if prior_merge != binding.prerequisite_merge:
                return None

            def digest(revision: str, path: str, requirement: str | None) -> str:
                data = self.read_source(revision, path).encode()
                if requirement is not None:
                    if re.fullmatch(r"openspec/specs/[^/]+/spec\.md", path) is None:
                        raise ValueError("not a canonical requirement")
                    sections = _canonical_sections(data)
                    if sections is None or requirement.encode() not in sections[1]:
                        raise ValueError("required canonical source absent")
                    data = sections[1][requirement.encode()]
                return sha256(data).hexdigest()

            # The typed assessment must identify an approved canonical lineage; an
            # arbitrary source-file digest alone cannot assert required semantics.
            if not any(
                item.original_requirement and item.current_requirement
                for item in assessment.evidence
            ):
                return None
            try:
                for item in assessment.evidence:
                    successor_merge: object
                    if item.successor_issue == binding.prerequisite:
                        successor_merge = prior_merge
                    else:
                        successor = self.issue(item.successor_issue)
                        if successor is None or successor.get("state") != "closed":
                            return None
                        successor_facts = self.evidence(successor)
                        if (
                            not qualified_terminal_delivery(
                                gov, successor, successor_facts, item.successor_issue
                            )
                            or successor_facts.native_pr is None
                        ):
                            return None
                        successor_merge = successor_facts.native_pr.get("merge_commit_sha")
                    if successor_merge != item.successor_merge:
                        return None
                    if (
                        digest(
                            binding.prerequisite_merge,
                            item.original_path,
                            item.original_requirement,
                        )
                        != item.original_sha256
                        or digest(item.successor_merge, item.current_path, item.current_requirement)
                        != item.current_sha256
                        or digest(gov.revision, item.current_path, item.current_requirement)
                        != item.current_sha256
                    ):
                        return None
                return assessment
            except (OSError, ValueError, TypeError, KeyError):
                return None

    def comments(self, number: int) -> tuple[Native, ...]:
        return self.read_collection(f"/issues/{number}/comments?", "id")

    def load_skill(self, revision: str, role: str, skill: str) -> tuple[str, str]:
        # The same original selection is kept; a moved governance pin means
        # this invocation lacks current authority, not a second winner.
        with self.diagnostic_scope():
            branch, current = self._pin()
            if current != revision or revision != self.source_revision:
                raise self.unavailable(f"/git/ref/heads/{branch}", "source-changed")
            return (
                self._source(revision, f"agents/roles/{role}.md"),
                self._source(revision, f"agents/skills/{skill}/SKILL.md"),
            )


def run_normal_wake(
    message: str,
    *,
    source_revision: str,
    get: Callable[[str], Native],
    execute: Callable[[str, dict[str, object]], Native],
    qualify: Callable[[Native, ConnectorCurrentReader], CurrentEvidence],
    idle_policy: Callable[[str], bool],
    authorize: Callable[[WorkSelection, Native, CurrentEvidence, str, Native], bool],
    perform: Callable[[WakeResult, NativeWorkWriter], None],
    question_applies: Callable[[Native, Native, ConnectorCurrentReader], bool | None] | None = None,
    review_sources: Callable[
        [Native, ConnectorCurrentReader],
        tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]],
    ]
    | None = None,
    ref_update_protected: Callable[[WorkSelection, str, str | None], bool] | None = None,
    authorize_idle_intake: Callable[[WakeResult, str, Native], bool] | None = None,
    merge_protected: Callable[[WorkSelection, str], bool] | None = None,
    dependency_sources: Callable[
        [DependencyBinding, Native, Native, ConnectorCurrentReader], str | None
    ]
    | None = None,
) -> WakeResult:
    """Common live host entry: one message, one selection, same affected writer.

    The existing trusted host supplies its checked-out source identity, native
    Connector and actual substantive qualification and execution. These are
    not fields parsed from the message or an Issue. The semantic responsibility
    runs once with exact pinned Role/Skill and can only qualify the selected
    source, including legal same-Issue Change activation. A subsequent wake
    re-observes actual results; no successor, generic receipt or state write.
    The host qualifier supplies candidate_refusal only from exact, source-qualified
    and currently applicable definitive refusal evidence, never from an uncertain
    effect or an unverified comment. The selected callback receives that result
    unchanged; fresh writer authority still applies to any correction.
    """
    from investment_strategy.scheduled_agent_effects import NativeWorkWriter

    reader = ConnectorCurrentReader(
        "royhsu-work/investment-strategy",
        source_revision,
        get,
        qualify,
        idle_policy,
        question_applies=question_applies,
        review_sources=review_sources,
        dependency_sources=dependency_sources,
    )
    wake = manual_wake(message, reader)
    if wake.reason not in ("selected", "idle") or wake.skill_context is None:
        return wake

    def selected_authority(
        selected: WorkSelection, row: Native, facts: CurrentEvidence, op: str, data: Native
    ) -> bool:
        original = wake.selected
        return (
            original is not None
            and selected.repository == original.repository
            and selected.revision == original.revision
            and selected.issue_number == original.issue_number
            and selected.source == original.source
            and selected.role == original.role
            and selected.skill == original.skill
            and (original.change is None or selected.change == original.change)
            and authorize(selected, row, facts, op, data)
        )

    def idle_authority(current: WakeResult, source: str, data: Native) -> bool:
        return (
            wake.reason == "idle"
            and current == wake
            and authorize_idle_intake is not None
            and authorize_idle_intake(current, source, data)
        )

    writer = NativeWorkWriter(
        reader,
        execute,
        selected_authority,
        ref_update_protected,
        idle_authority,
        merge_protected,
    )
    perform(wake, writer)
    return wake
