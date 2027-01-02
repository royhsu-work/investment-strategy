"""Message-only manual adapter; all remote reads use the host's native Connector."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from email.message import Message
from functools import wraps
from hashlib import sha1, sha256
from io import BytesIO
from typing import TYPE_CHECKING, ParamSpec, TypeVar, cast
from urllib.error import HTTPError
from urllib.parse import quote

from investment_strategy.native_github_facts import (
    _GITHUB_GET_WAIT_BUDGET,
    _github_rate_delay,
    github_exact_tree_blobs,
)
from investment_strategy.native_review_work import CorrectionSource, ReviewSource, current_reviews
from investment_strategy.scheduled_agent_validation_resource import ExactGateProofs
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


def connector_failure(response: Native, attempt: int = 0) -> tuple[str, float | None]:
    """Use existing transport retry policy on observable Connector metadata.

    Missing status/body/headers remain unknown; no inferred permission or
    rate-limit diagnosis based on a bare number in a tool message.
    """
    nested = response.get("structuredContent")
    fields = {**response, **nested} if isinstance(nested, Mapping) else response
    status = fields.get("status", fields.get("status_code"))
    if type(status) is not int:
        return "unknown", None
    if status in (500, 502, 503, 504):
        return "transient", 0.25 * (2**attempt)
    if status not in (403, 429):
        return ("access" if status == 401 else "unknown"), None
    headers = Message()
    raw_headers = fields.get("headers")
    if isinstance(raw_headers, Mapping):
        for key, value in raw_headers.items():
            if isinstance(key, str) and isinstance(value, str):
                headers[key] = value
    body = fields.get("body")
    if isinstance(body, Mapping):
        body = json.dumps(dict(body))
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


P = ParamSpec("P")
T = TypeVar("T")


@dataclass
class ExactNativeEvidence:
    """Caller-owned bounded exact proof inputs, not mutable Work state or authority.

    A host may carry the already-acquired native proof objects through legitimate
    same-Work wakes. Cold hosts acquire them normally; no hidden persistence.
    """

    repository: str
    commits: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    trees: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    bindings: dict[str, dict[str, str]] = field(default_factory=dict, init=False, repr=False)
    blobs: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    gates: ExactGateProofs = field(default_factory=ExactGateProofs, init=False, repr=False)


@dataclass
class _CurrentNativeInputs:
    """Raw affected native inputs in one uninterrupted observation interval."""

    combine_refs: bool = False
    objects: dict[str, Native] = field(default_factory=dict)
    collections: dict[tuple[str, str], tuple[Native, ...]] = field(default_factory=dict)
    matching_refs: dict[str, str] | None = None
    matching_refs_checked: bool = False

    def clear(self) -> None:
        self.objects.clear()
        self.collections.clear()
        self.matching_refs = None
        self.matching_refs_checked = False


def invalidate_current(reader: NativeReader) -> None:
    if isinstance(reader, ConnectorCurrentReader):
        reader.invalidate_current()


def external_boundary(reader: NativeReader, callback: Callable[P, T]) -> Callable[P, T]:
    """No acquired mutable native input crosses an opaque owner or writer callback."""

    @wraps(callback)
    def call(*args: P.args, **kwargs: P.kwargs) -> T:
        invalidate_current(reader)
        try:
            return callback(*args, **kwargs)
        finally:
            invalidate_current(reader)

    return call


@contextmanager
def observation_reads(reader: NativeReader, *, combine_refs: bool = False) -> Iterator[None]:
    if isinstance(reader, ConnectorCurrentReader):
        with reader.observation_reads(combine_refs=combine_refs):
            yield
    else:
        yield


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
    with invocation_reads(reader), observation_reads(reader):
        try:
            result = choose_current_work(reader)
            # Skill loading must pin again after complete current selection.
            invalidate_current(reader)
            if result.selected is not None:
                selection = result.selected
                context = reader.load_skill(selection.revision, selection.role, selection.skill)
                return replace(result, skill_context=context)
            if result.reason == "idle" and result.revision is not None:
                context = reader.load_skill(result.revision, "lead", "openspec-explore")
                return replace(result, skill_context=context)
            return result
        except ConnectorReadUnavailable:
            return WakeResult(None, "incomplete")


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
        exact_evidence: ExactNativeEvidence | None = None,
    ) -> None:
        if repository != "royhsu-work/investment-strategy":
            raise ValueError("unexpected repository")
        self.repository = repository
        if exact_evidence is not None and exact_evidence.repository != repository:
            raise ValueError("exact evidence repository mismatch")
        self._provided_exact_evidence = exact_evidence
        self._exact_evidence: ExactNativeEvidence | None = None
        self.source_revision = source_revision
        self._get = get
        self._qualify = external_boundary(self, qualify)
        self._idle_policy = external_boundary(self, idle_policy)
        self._wait = wait or time.sleep
        self._question_applies = (
            external_boundary(self, question_applies) if question_applies else None
        )
        self._review_sources = external_boundary(self, review_sources) if review_sources else None
        self._dependency_sources = (
            external_boundary(self, dependency_sources) if dependency_sources else None
        )
        self._current: _CurrentNativeInputs | None = None
        self.root = f"https://api.github.com/repos/{repository}"
        self.errors: list[tuple[str, Native]] = []
        self.gate_proofs: ExactGateProofs | None = None
        # A single current Issue qualification owns its raw comment input.
        # It cannot outlive that call or supply the post-authority observation.
        self._current_comments: tuple[int, tuple[Native, ...] | None] | None = None
        self._objects: dict[str, Native] | None = None
        self._sources: dict[tuple[str, str], str] | None = None
        self._settled_reviews: dict[tuple[object, ...], CurrentEvidence] | None = None
        self._settled_archives: (
            set[HistoricalArchiveBinding | OriginalApplicationBinding] | None
        ) = None

    def invalidate_current(self) -> None:
        if self._current is not None:
            self._current.clear()

    @contextmanager
    def observation_reads(self, *, combine_refs: bool = False) -> Iterator[None]:
        outer = self._current
        self.invalidate_current()
        self._current = _CurrentNativeInputs(combine_refs=combine_refs)
        try:
            yield
        finally:
            self._current = outer
            self.invalidate_current()

    def review_evidence(
        self, issue: Native
    ) -> tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]:
        return self._review_sources(issue, self) if self._review_sources else ((), ())

    @contextmanager
    def exact_reads(self) -> Iterator[None]:
        """Keep exact Git objects and source bytes only for the outer wake."""
        if self._objects is not None:
            yield
            return
        self._objects, self._sources = {}, {}
        self._exact_evidence = self._provided_exact_evidence or ExactNativeEvidence(self.repository)
        self.gate_proofs = self._exact_evidence.gates
        try:
            yield
        finally:
            self._objects = self._sources = None
            self._exact_evidence = None
            self.gate_proofs = None

    @contextmanager
    def immutable_reads(self) -> Iterator[None]:
        # Historical semantic settlement keeps its existing operation lifetime.
        # Only exact Git facts may span selection and the subsequent effect.
        with self.exact_reads():
            if self._settled_reviews is not None:
                yield
                return
            self._settled_reviews, self._settled_archives = {}, set()
            try:
                yield
            finally:
                self._settled_reviews = self._settled_archives = None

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
        waited = 0.0
        for attempt in range(3):
            response = self._get(url)
            structured = response.get("structuredContent")
            if (
                response.get("isError") is False
                and isinstance(structured, Mapping)
                and structured.get("url") == url
                and isinstance(content := structured.get("content"), str)
                and response.get("truncated") is not True
            ):
                return content
            self.errors.append((url, response))
            _, delay = connector_failure(response, attempt)
            if attempt >= 2 or delay is None or delay > _GITHUB_GET_WAIT_BUDGET - waited:
                break
            self._wait(delay)
            waited += delay
        raise ConnectorReadUnavailable(url)

    def _native(self, path: str) -> object:
        url = self.root + path
        content = self._text(url)

        def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for name, value in pairs:
                if name in result:
                    raise ValueError("duplicate native JSON field")
                result[name] = value
            return result

        try:
            return json.loads(content, object_pairs_hook=unique)
        except ValueError as exc:
            raise ConnectorReadUnavailable(url) from exc

    def source_blob(self, revision: str, path: str) -> str | None:
        evidence = self._exact_evidence
        if evidence is None or (commit := evidence.commits.get(revision)) is None:
            return None
        commit_row = json.loads(commit)
        tree = commit_row.get("tree", {}).get("sha")
        if not isinstance(tree, str):
            return None
        return evidence.bindings.get(tree, {}).get(path)

    def _remember_source_bytes(self, revision: str, path: str, source: str) -> None:
        evidence = self._exact_evidence
        blob = self.source_blob(revision, path)
        raw = source.encode()
        if evidence is not None and blob is not None:
            if sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest() != blob:
                raise ConnectorReadUnavailable("source bytes contradict verified native Git tree")
            evidence.blobs[blob] = source

    def read_object(self, path: str) -> Native:
        """Read exact native domain evidence with the same Connector owner."""
        if self._objects is not None and path in self._objects:
            return self._objects[path]
        evidence = self._exact_evidence
        exact_commit = re.fullmatch(r"/git/commits/([0-9a-f]{40})", path)
        exact_tree = re.fullmatch(r"/git/trees/([0-9a-f]{40})\?recursive=1", path)
        shared = (
            evidence.commits.get(exact_commit[1])
            if evidence is not None and exact_commit
            else evidence.trees.get(exact_tree[1])
            if evidence is not None and exact_tree
            else None
        )
        if shared is not None:
            result: Native = json.loads(shared)
            if self._objects is not None:
                self._objects[path] = result
            return result
        current = self._current
        current_target = current is not None and (
            path == "" or re.fullmatch(r"/(?:issues|pulls)/[1-9][0-9]*|/git/ref/heads/.+", path)
        )
        if current_target and current is not None and path in current.objects:
            return current.objects[path]
        value = self._native(path)
        if not isinstance(value, Mapping):
            raise ConnectorReadUnavailable(path)
        result = cast(Native, value)
        if evidence is not None and exact_commit and result.get("sha") == exact_commit[1]:
            tree = result.get("tree")
            if (
                isinstance(tree, Mapping)
                and isinstance(tree.get("sha"), str)
                and re.fullmatch(r"[0-9a-f]{40}", cast(str, tree["sha"]))
            ):
                evidence.commits[exact_commit[1]] = json.dumps(result)
        if evidence is not None and exact_tree and result.get("sha") == exact_tree[1]:
            bindings = github_exact_tree_blobs(result)
            if bindings is not None:
                evidence.trees[exact_tree[1]] = json.dumps(result)
                evidence.bindings[exact_tree[1]] = bindings
        if evidence is not None and self._sources is not None and (exact_commit or exact_tree):
            for (revision, source_path), content in self._sources.items():
                self._remember_source_bytes(revision, source_path, content)
        if current_target and current is not None:
            current.objects[path] = result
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
            value = self._native(f"{path}per_page=100&page={page}")
            if not isinstance(value, list) or len(value) > 100:
                raise ConnectorReadUnavailable(path)
            for row in value:
                if not isinstance(row, Mapping):
                    raise ConnectorReadUnavailable(path)
                number = row.get(identity)
                if identity in ("name", "sha"):
                    if (
                        not isinstance(number, str)
                        or not number
                        or number in seen
                        or (identity == "sha" and re.fullmatch(r"[0-9a-f]{40}", number) is None)
                    ):
                        raise ConnectorReadUnavailable(path)
                elif type(number) is not int or number <= 0 or number in seen:
                    raise ConnectorReadUnavailable(path)
                rows.append(cast(Native, row))
                seen.add(cast(int | str, number))
            if len(value) < 100:
                return tuple(rows)
            page += 1

    def read_collection(self, path: str, identity: str) -> tuple[Native, ...]:
        current = self._current
        current_target = current is not None and (
            path == "/branches?"
            or path.startswith("/pulls?")
            or re.fullmatch(
                r"/issues/[1-9][0-9]*/(?:comments|events)\?|/pulls/[1-9][0-9]*/commits\?", path
            )
        )
        key = (path, identity)
        if current_target and current is not None and key in current.collections:
            return current.collections[key]
        rows = self._paged(path, identity)
        if current_target and current is not None:
            current.collections[key] = rows
        return rows

    def _matching_heads(self, prefix: str) -> dict[str, str] | None:
        """Qualify the complete native prefix result; prefix-only is not exact presence."""
        path = "/git/matching-refs/" + quote(prefix, safe="/")
        try:
            rows = self._native(path)
        except ConnectorReadUnavailable:
            if self.errors and self.errors[-1][0] == self.root + path:
                kind, _ = connector_failure(self.errors[-1][1])
                if kind in ("access", "policy"):
                    raise
            return None
        # Bound the unpaginated native response; oversize/malformed data is
        # not absence and triggers a narrower independent native observation.
        if not isinstance(rows, list) or len(rows) >= 1000:
            return None
        result: dict[str, str] = {}
        for row in rows:
            if not isinstance(row, Mapping):
                return None
            ref, target = row.get("ref"), row.get("object")
            if (
                not isinstance(ref, str)
                or not ref.startswith("refs/" + prefix)
                or ref in result
                or not isinstance(target, Mapping)
                or target.get("type") != "commit"
                or not isinstance(sha := target.get("sha"), str)
                or re.fullmatch(r"[0-9a-f]{40}", sha) is None
            ):
                return None
            result[ref] = sha
        return result

    def matching_branch(self, branch: str) -> tuple[bool, str | None]:
        """One affected exact ref from the same current native input scope."""
        current = self._current
        if current is not None and current.combine_refs:
            if not current.matching_refs_checked:
                current.matching_refs_checked = True
                current.matching_refs = self._matching_heads("heads/")
            if current.matching_refs is not None:
                return True, current.matching_refs.get(f"refs/heads/{branch}")
        rows = self._matching_heads(f"heads/{branch}")
        return (False, None) if rows is None else (True, rows.get(f"refs/heads/{branch}"))

    def _pin(self) -> tuple[str, str]:
        repository = self.read_object("")
        branch = repository.get("default_branch")
        if (
            repository.get("full_name") != self.repository
            or not isinstance(branch, str)
            or not branch
            or branch.startswith("refs/")
        ):
            raise ConnectorReadUnavailable(self.root)
        if self._current is not None and self._current.combine_refs:
            observed, exact = self.matching_branch(branch)
            if observed:
                if exact is None:
                    raise ConnectorReadUnavailable("default ref absent")
                return branch, exact
        ref = self.read_object(f"/git/ref/heads/{branch}")
        revision = ref.get("object")
        sha = revision.get("sha") if isinstance(revision, Mapping) else None
        if (
            ref.get("ref") != f"refs/heads/{branch}"
            or not isinstance(sha, str)
            or re.fullmatch(r"[0-9a-f]{40}", sha) is None
        ):
            raise ConnectorReadUnavailable(self.root)
        return branch, sha

    def _source(self, revision: str, path: str) -> str:
        key = (revision, path)
        if self._sources is not None and key in self._sources:
            value = self._sources[key]
            self._remember_source_bytes(revision, path, value)
            return value
        evidence = self._exact_evidence
        blob = self.source_blob(revision, path)
        if evidence is not None and blob is not None and blob in evidence.blobs:
            value = evidence.blobs[blob]
            self._remember_source_bytes(revision, path, value)
        else:
            value = self._text(f"https://github.com/{self.repository}/blob/{revision}/{path}")
            self._remember_source_bytes(revision, path, value)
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
            raise ConnectorReadUnavailable(path)
        return self._source(revision, path)

    def source_governance(self) -> CurrentGovernance:
        branch, revision = self._pin()
        # The current governed source must be available, but idle authorization
        # is not a property needed for ordinary selected native effects.
        self._source(revision, "AGENTS.md")
        return CurrentGovernance(self.repository, branch, revision, self.source_revision, None)

    def governance(self) -> CurrentGovernance:
        current = self.source_governance()
        return replace(
            current, idle_allowed=self._idle_policy(self._source(current.revision, "AGENTS.md"))
        )

    def issues(self) -> tuple[tuple[Native, ...], EnumerationEvidence]:
        rows = self._paged("/issues?state=open&sort=created&direction=asc&", "number")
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

    def evidence(
        self,
        issue: Native,
        *,
        governance: CurrentGovernance | None = None,
        live_review: bool = True,
    ) -> CurrentEvidence:
        number = issue.get("number")
        if type(number) is not int or number <= 0:
            return CurrentEvidence(None, None, None, affected_resource_clear=None)
        previous_comments = self._current_comments
        self._current_comments = (number, None)
        try:
            # The host and native question/declaration consumers share the
            # exact current input acquired by this qualification, never the
            # snapshot from a prior decision boundary.
            facts = replace(self._qualify(issue, self), observed_comments=None)
            if facts.scope_qualified is not True:
                return facts
            from investment_strategy.native_lead_work import (
                current_question,
                qualify_current_native_target,
            )

            gov = (governance or self.source_governance()) if facts.change is not None else None
            facts = qualify_current_native_target(self, issue, facts, gov=gov)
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
                gov is not None and not _target_qualified(gov, number, facts, retirement=retirement)
            ):
                facts = replace(facts, affected_resource_clear=None)
            if facts.human_decision_clear is not True or facts.affected_resource_clear is not True:
                # Never export unqualified terminal claims. Do not spend
                # additional review/gate work on the unsettled target.
                return replace(
                    facts,
                    formal_terminal=None,
                    canonical_complete=None,
                    cleanup_clear=None,
                    observed_comments=comments,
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
            facts = replace(facts, human_decision_clear=question.clear, observed_comments=comments)
            if (
                question.clear is True
                and facts.proposal_complete is True
                and facts.identity_qualified is True
                and facts.merged is False
                and facts.pr_number is not None
            ):
                if live_review:
                    reviews, corrections = self.review_evidence(issue)
                    facts = current_reviews(self, number, facts, comments, reviews, corrections)
                else:
                    # Primitive source authorization does not qualify unrelated
                    # live review or CI. Unknown is not a previously selected PASS.
                    facts = replace(
                        facts,
                        semantic_review_pass=None,
                        independent_review_pass=None,
                        exact_checks_pass=None,
                        reviewed_tree=None,
                        merge_authorized=None,
                        verification_pending=None,
                        implementation_correction_required=None,
                        validation_diagnostics=(),
                        review_context=None,
                    )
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
        except ConnectorReadUnavailable:
            return CurrentEvidence(None, None, None, affected_resource_clear=None)
        finally:
            self._current_comments = previous_comments

    def dependency_outcome(
        self,
        binding: DependencyBinding,
        dependent: Native,
        prerequisite: Native,
        facts: CurrentEvidence,
    ) -> DependencyOutcome | None:
        """Verify exact native source lineage supplied by the existing domain owner."""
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
        gov = self.source_governance()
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
            item.original_requirement and item.current_requirement for item in assessment.evidence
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
                        binding.prerequisite_merge, item.original_path, item.original_requirement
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
        current = self._current_comments
        if current is not None and current[0] == number and current[1] is not None:
            return current[1]
        observed = self.read_collection(f"/issues/{number}/comments?", "id")
        if current is not None and current[0] == number:
            self._current_comments = (number, observed)
        return observed

    def load_skill(self, revision: str, role: str, skill: str) -> tuple[str, str]:
        # The same original selection is kept; a moved governance pin means
        # this invocation lacks current authority, not a second winner.
        _, current = self._pin()
        if current != revision or revision != self.source_revision:
            raise ConnectorReadUnavailable(self.root)
        return (
            self._source(revision, f"agents/roles/{role}.md"),
            self._source(revision, f".agents/skills/{skill}/SKILL.md"),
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
    exact_evidence: ExactNativeEvidence | None = None,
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
        exact_evidence=exact_evidence,
    )
    with reader.exact_reads():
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
