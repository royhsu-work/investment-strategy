"""Message-only manual adapter; all remote reads use the host's native Connector."""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from email.message import Message
from hashlib import sha1, sha256
from io import BytesIO
from typing import TYPE_CHECKING, cast
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from investment_strategy.native_github_facts import (
    _GITHUB_GET_WAIT_BUDGET,
    _github_rate_delay,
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
    with invocation_reads(reader):
        try:
            result = choose_current_work(reader)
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


@dataclass
class ExactHostSources:
    """Host-session content-addressed evidence, never current effect existence.

    No mutable branch, Issue, PR or run identity belongs here. The Host may
    discard this data at any time; a cold reader recovers from the Connector.
    The existing trusted Host controls the session and its repository scope.
    """

    repository: str
    sources: dict[tuple[str, str], str] = field(default_factory=dict)
    gate_proofs: ExactGateProofs = field(default_factory=ExactGateProofs)
    tree_paths: dict[str, dict[str, str]] = field(default_factory=dict)
    blobs: dict[str, str] = field(default_factory=dict)


@dataclass
class CurrentGateInputs:
    """One fresh, complete native run enumeration for one review decision."""

    head: str
    branch: str
    attempted: bool = False
    rows: tuple[Native, ...] | None = None
    selected: dict[tuple[int, int], Native] = field(default_factory=dict)


@dataclass
class EffectCurrentInputs:
    """One affected source acquisition before any effect authority callback."""

    number: int
    governance: CurrentGovernance | None = None
    refs: dict[str, str] | None = None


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
        exact_host_sources: ExactHostSources | None = None,
    ) -> None:
        if repository != "royhsu-work/investment-strategy":
            raise ValueError("unexpected repository")
        if exact_host_sources is not None and exact_host_sources.repository != repository:
            raise ValueError("host exact sources belong to a different repository")
        self._exact_host_sources = exact_host_sources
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
        self.errors: list[tuple[str, Native]] = []
        self.gate_proofs: ExactGateProofs | None = None
        # A single current Issue qualification owns its raw comment input.
        # It cannot outlive that call or supply the post-authority observation.
        self._current_comments: tuple[int, tuple[Native, ...] | None] | None = None
        self._current_gate_inputs: CurrentGateInputs | None = None
        self._effect_current: EffectCurrentInputs | None = None
        self._objects: dict[str, Native] | None = None
        self._sources: dict[tuple[str, str], str] | None = None
        self._settled_reviews: dict[tuple[object, ...], CurrentEvidence] | None = None
        self._settled_archives: (
            set[HistoricalArchiveBinding | OriginalApplicationBinding] | None
        ) = None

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
        # Content and positive proof may be reused by an explicitly retained
        # trusted Host. Native effect existence stays invocation-local.
        session = self._exact_host_sources
        self._objects = {}
        self._sources = session.sources if session is not None else {}
        self.gate_proofs = session.gate_proofs if session is not None else ExactGateProofs()
        try:
            yield
        finally:
            self._objects = self._sources = None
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
        with self.current_gate_inputs(facts.head, facts.ref):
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
                and structured.get("truncated") is not True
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

    @contextmanager
    def current_gate_inputs(self, head: str | None, branch: str | None) -> Iterator[None]:
        previous = self._current_gate_inputs
        # The explicit Host migration enables the native inventory producer.
        # Old hosts retain their exact existing native read contract.
        self._current_gate_inputs = (
            CurrentGateInputs(head, branch)
            if self._exact_host_sources is not None and head and branch
            else None
        )
        try:
            yield
        finally:
            self._current_gate_inputs = previous

    def _complete_gate_runs(self, inputs: CurrentGateInputs) -> tuple[Native, ...] | None:
        rows: list[Native] = []
        seen: set[int] = set()
        expected: int | None = None
        try:
            for page in range(1, 11):
                value = self._native(
                    "/actions/runs?"
                    + urlencode(
                        {
                            "head_sha": inputs.head,
                            "branch": inputs.branch,
                            "per_page": 100,
                            "page": page,
                        }
                    )
                )
                if not isinstance(value, Mapping):
                    return None
                count, items = value.get("total_count"), value.get("workflow_runs")
                if (
                    type(count) is not int
                    or not 0 <= count < 1000
                    or expected is not None
                    and count != expected
                    or not isinstance(items, list)
                    or len(items) > 100
                ):
                    return None
                expected = count
                for row in items:
                    if not isinstance(row, Mapping):
                        return None
                    identity = row.get("id")
                    if (
                        type(identity) is not int
                        or identity <= 0
                        or identity in seen
                        or row.get("head_sha") != inputs.head
                        or row.get("head_branch") != inputs.branch
                        or not isinstance(row.get("path"), str)
                    ):
                        return None
                    seen.add(identity)
                    rows.append(cast(Native, row))
                if len(rows) == expected:
                    return tuple(rows)
                if len(rows) > expected or len(items) != 100:
                    return None
        except (ConnectorReadUnavailable, ValueError, OSError):
            pass
        return None

    def _gate_project(self, path: str) -> Native | None:
        inputs = self._current_gate_inputs
        if inputs is None:
            return None
        match = re.fullmatch(
            r"/actions/workflows/(quality.yml|openspec-validate.yml)/runs\?(.*)", path
        )
        if match:
            expected_query = urlencode(
                {
                    "head_sha": inputs.head,
                    "branch": inputs.branch,
                    "per_page": 100,
                    "page": 1,
                }
            )
            if match[2] != expected_query:
                return None
            if not inputs.attempted:
                inputs.attempted = True
                inputs.rows = self._complete_gate_runs(inputs)
            if inputs.rows is None:
                return None
            workflow = ".github/workflows/" + match[1]
            # Path suffixes are not silently normalized. An unclear
            # association uses the existing exact workflow-specific read.
            if any(cast(str, row["path"]).startswith(workflow + "@") for row in inputs.rows):
                return None
            rows = [row for row in inputs.rows if row.get("path") == workflow]
            from investment_strategy.native_github_facts import github_current_workflow_run

            response: Native = {"total_count": len(rows), "workflow_runs": rows}
            selected = github_current_workflow_run(response, head=inputs.head, branch=inputs.branch)
            if selected is not None:
                identity = selected[:2]
                chosen = next(row for row in rows if row["id"] == identity[0])
                if all(
                    field in chosen
                    for field in (
                        "status",
                        "conclusion",
                        "repository",
                        "head_repository",
                        "path",
                    )
                ):
                    inputs.selected[identity] = chosen
            return response
        attempt = re.fullmatch(r"/actions/runs/(\d+)/attempts/(\d+)", path)
        if attempt:
            return inputs.selected.get((int(attempt[1]), int(attempt[2])))
        return None

    def read_object(self, path: str) -> Native:
        """Read exact native domain evidence with the same Connector owner."""
        metadata = re.fullmatch(
            r"/contents/(\.github/workflows/quality.yml)\?ref=([0-9a-f]{40})", path
        )
        if metadata and (metadata_oid := self._tree_source(metadata[2], metadata[1])) is not None:
            return {"path": metadata[1], "type": "file", "sha": metadata_oid}
        projected = self._gate_project(path)
        if projected is not None:
            return projected
        if self._objects is not None and path in self._objects:
            return self._objects[path]
        value = self._native(path)
        if not isinstance(value, Mapping):
            raise ConnectorReadUnavailable(path)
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
        return self._paged(path, identity)

    def matching_branch(self, branch: str) -> tuple[bool, str | None]:
        """Qualified exact presence or absence from a complete native prefix inventory."""
        if self._exact_host_sources is None:
            return False, None
        current = self._effect_current
        if current is not None and current.refs is not None:
            return True, current.refs.get("refs/heads/" + branch)
        try:
            prefix = "refs/heads/" + branch
            value = self._native("/git/matching-refs/heads/" + quote(branch, safe="/"))
            if not isinstance(value, list):
                return False, None
            seen: set[str] = set()
            exact: str | None = None
            for row in value:
                if not isinstance(row, Mapping):
                    return False, None
                name, obj = row.get("ref"), row.get("object")
                if (
                    not isinstance(name, str)
                    or not name.startswith(prefix)
                    or name in seen
                    or not isinstance(obj, Mapping)
                    or obj.get("type") != "commit"
                    or not isinstance(sha := obj.get("sha"), str)
                    or re.fullmatch(r"[0-9a-f]{40}", sha) is None
                ):
                    return False, None
                seen.add(name)
                if name == prefix:
                    exact = sha
            return True, exact
        except (ConnectorReadUnavailable, ValueError, OSError):
            return False, None

    def _pin(self, *, both_refs: bool = False) -> tuple[str, str]:
        repository = self.read_object("")
        branch = repository.get("default_branch")
        if (
            repository.get("full_name") != self.repository
            or not isinstance(branch, str)
            or not branch
            or branch.startswith("refs/")
        ):
            raise ConnectorReadUnavailable(self.root)
        current = self._effect_current
        if both_refs and current is not None:
            try:
                value = self._native("/git/matching-refs/heads/")
                refs: dict[str, str] = {}
                if not isinstance(value, list):
                    raise ConnectorReadUnavailable(self.root)
                for row in value:
                    if not isinstance(row, Mapping):
                        raise ConnectorReadUnavailable(self.root)
                    name, obj = row.get("ref"), row.get("object")
                    if (
                        not isinstance(name, str)
                        or not name.startswith("refs/heads/")
                        or name in refs
                        or not isinstance(obj, Mapping)
                        or obj.get("type") != "commit"
                        or not isinstance(sha := obj.get("sha"), str)
                        or re.fullmatch(r"[0-9a-f]{40}", sha) is None
                    ):
                        raise ConnectorReadUnavailable(self.root)
                    refs[name] = sha
                if f"refs/heads/{branch}" in refs:
                    current.refs = refs
                    return branch, refs[f"refs/heads/{branch}"]
            except (ConnectorReadUnavailable, ValueError, OSError):
                pass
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

    @staticmethod
    def _git_oid(kind: str, value: bytes) -> str:
        # Git native object identity (not password hashing or signature).
        return sha1(f"{kind} {len(value)}\0".encode() + value, usedforsecurity=False).hexdigest()

    def _tree_source(self, revision: str, path: str) -> str | None:
        session = self._exact_host_sources
        if session is None or not re.fullmatch(r"[0-9a-f]{40}", revision):
            return None
        if revision not in session.tree_paths:
            try:
                commit = self.read_object("/git/commits/" + revision)
                actual = commit.get("tree")
                if (
                    commit.get("sha") != revision
                    or not isinstance(actual, Mapping)
                    or not isinstance(tree := actual.get("sha"), str)
                    or re.fullmatch(r"[0-9a-f]{40}", tree) is None
                ):
                    return None
                response = self.read_object("/git/trees/" + tree + "?recursive=1")
                rows = response.get("tree")
                if (
                    response.get("sha") != tree
                    or response.get("truncated") is not False
                    or not isinstance(rows, list)
                ):
                    return None
                entries: dict[str, tuple[str, str, str]] = {}
                groups: dict[str, list[tuple[str, str, str]]] = {"": []}
                for row in rows:
                    if not isinstance(row, Mapping):
                        return None
                    name, mode, kind, oid = (row.get(k) for k in ("path", "mode", "type", "sha"))
                    if (
                        not isinstance(name, str)
                        or any(part in ("", ".", "..") for part in name.split("/"))
                        or name in entries
                        or not isinstance(mode, str)
                        or not isinstance(kind, str)
                        or not isinstance(oid, str)
                        or re.fullmatch(r"[0-9a-f]{40}", oid) is None
                        or (mode, kind)
                        not in (
                            ("040000", "tree"),
                            ("100644", "blob"),
                            ("100755", "blob"),
                            ("120000", "blob"),
                            ("160000", "commit"),
                        )
                    ):
                        return None
                    entries[name] = (mode, kind, oid)
                    parent, _, basename = name.rpartition("/")
                    groups.setdefault(parent, []).append((basename, mode, oid))
                    if kind == "tree":
                        groups.setdefault(name, [])
                for parent, children in groups.items():
                    expected = tree if not parent else entries.get(parent, ("", "", ""))[2]
                    if parent and entries.get(parent, ("", "", ""))[1] != "tree":
                        return None
                    content = b"".join(
                        f"{mode.lstrip('0')} {name}\0".encode() + bytes.fromhex(oid)
                        for name, mode, oid in sorted(
                            children,
                            key=lambda item: (
                                item[0] + ("/" if item[1] == "040000" else "")
                            ).encode(),
                        )
                    )
                    if self._git_oid("tree", content) != expected:
                        return None
                session.tree_paths[revision] = {
                    name: oid
                    for name, (mode, kind, oid) in entries.items()
                    if kind == "blob" and mode in ("100644", "100755")
                }
            except (ValueError, OSError, TypeError):
                return None
        return session.tree_paths[revision].get(path)

    def _blob_source(self, oid: str) -> str:
        session = self._exact_host_sources
        if session is None:
            raise ConnectorReadUnavailable(oid)
        if oid not in session.blobs:
            raw = self.read_object("/git/blobs/" + oid)
            content = raw.get("content")
            if (
                raw.get("sha") != oid
                or raw.get("encoding") != "base64"
                or not isinstance(content, str)
            ):
                raise ConnectorReadUnavailable(oid)
            try:
                value = base64.b64decode("".join(content.split()), validate=True)
                if self._git_oid("blob", value) != oid:
                    raise ConnectorReadUnavailable(oid)
                session.blobs[oid] = value.decode()
            except (ValueError, UnicodeDecodeError) as exc:
                raise ConnectorReadUnavailable(oid) from exc
        return session.blobs[oid]

    def _source(self, revision: str, path: str) -> str:
        key = (revision, path)
        if self._sources is not None and key in self._sources:
            return self._sources[key]
        # Governance and Skill discovery retain their existing native exact
        # source transport; material/Git producer paths share verified content.
        oid = (
            self._tree_source(revision, path)
            if path.startswith((".github/", "openspec/", "src/"))
            else None
        )
        if oid is not None:
            try:
                value = self._blob_source(oid)
            except ConnectorReadUnavailable:
                value = self._text(f"https://github.com/{self.repository}/blob/{revision}/{path}")
                if self._git_oid("blob", value.encode()) != oid:
                    raise ConnectorReadUnavailable(path) from None
        else:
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
            raise ConnectorReadUnavailable(path)
        return self._source(revision, path)

    def governance(self) -> CurrentGovernance:
        branch, revision = self._pin()
        text = self._source(revision, "AGENTS.md")
        return CurrentGovernance(
            self.repository, branch, revision, self.source_revision, self._idle_policy(text)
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

    def effect_source(
        self,
        number: int,
        *,
        live_review: bool,
        candidate_content: bool = False,
    ) -> tuple[CurrentGovernance, Native, CurrentEvidence] | None:
        """Acquire the affected Issue and joined default/candidate preimage once.

        Host semantic qualification runs before the native ref inventory; no
        inventory survives this call, the subsequent authorizer, or any write.
        """
        if self._exact_host_sources is None:
            gov = self.governance()
            row = self.issue(number)
            return (
                (gov, row, self.evidence(row, governance=gov, live_review=live_review))
                if row is not None
                else None
            )
        previous = self._effect_current
        current = EffectCurrentInputs(number)
        self._effect_current = current
        try:
            row = self.issue(number)
            if row is None:
                return None
            facts = self.evidence(
                row,
                live_review=live_review,
                candidate_content=candidate_content,
                effect_inputs=current,
            )
            if current.governance is None:
                return None
            return current.governance, row, facts
        finally:
            self._effect_current = previous

    def evidence(
        self,
        issue: Native,
        *,
        governance: CurrentGovernance | None = None,
        live_review: bool = True,
        candidate_content: bool = False,
        effect_inputs: EffectCurrentInputs | None = None,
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

            current = effect_inputs
            gov: CurrentGovernance | None
            if current is not None and current.number == number and current.governance is None:
                branch, revision = self._pin(both_refs=facts.change is not None)
                text = self._source(revision, "AGENTS.md")
                current.governance = CurrentGovernance(
                    self.repository, branch, revision, self.source_revision, self._idle_policy(text)
                )
                gov = current.governance
            else:
                gov = (governance or self.governance()) if facts.change is not None else None
            facts = qualify_current_native_target(self, issue, facts, gov=gov)
            # Later review/authority work may call other Host callbacks; the
            # joined inventory belongs only to native target qualification.
            if current is not None and current.number == number:
                current.refs = None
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
                    with self.current_gate_inputs(facts.head, facts.ref):
                        facts = current_reviews(
                            self,
                            number,
                            facts,
                            comments,
                            reviews,
                            corrections,
                            candidate_content=candidate_content,
                        )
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
        observed = self._paged(f"/issues/{number}/comments?", "id")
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
    exact_host_sources: ExactHostSources | None = None,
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
    from investment_strategy.scheduled_agent_effects import EffectAuthorizer, NativeWorkWriter

    reader = ConnectorCurrentReader(
        "royhsu-work/investment-strategy",
        source_revision,
        get,
        qualify,
        idle_policy,
        question_applies=question_applies,
        review_sources=review_sources,
        dependency_sources=dependency_sources,
        exact_host_sources=exact_host_sources,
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

        scoped_authority = (
            EffectAuthorizer(
                lambda context: selected_authority(
                    context.selection,
                    context.issue,
                    context.evidence,
                    context.operation,
                    context.payload,
                )
            )
            if isinstance(authorize, EffectAuthorizer)
            else selected_authority
        )
        writer = NativeWorkWriter(
            reader,
            execute,
            scoped_authority,
            ref_update_protected,
            idle_authority,
            merge_protected,
        )
        perform(wake, writer)
        return wake
