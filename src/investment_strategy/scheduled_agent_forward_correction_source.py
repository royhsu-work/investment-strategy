"""Passive source identity for a narrow, distinct test-only Forward Correction.

Nothing here derives a Git mutation or consumes an existing accepted Effect.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import cast

from investment_strategy.native_closing_preflight import has_native_closing_reference
from investment_strategy.scheduled_agent_validation_resource import WorkProductFile
from investment_strategy.scheduled_agent_wire import LineWireContract

PROSPECTIVE_CORRECTION_APPROVAL_WIRE = LineWireContract(
    "FORWARD_CORRECTION_APPROVAL",
    (
        "Issue",
        "Change",
        "Accepted-Request-Comment",
        "Accepted-Decision-SHA256",
        "Repair-PR",
        "Expected-Head",
        "Default-Revision",
        "Independent-Review-ID",
        "Reviewed-Revision",
        "Manifest-SHA256",
    ),
)

_SHA = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_CHANGE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_TEST_PATH = re.compile(r"tests/test_[a-zA-Z0-9_]+\.py")
_TEST_SUBJECT = re.compile(r"test: [\w][\w .,/()'-]*")


def _positive(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _fullmatch(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _test_only_message(message: object, *, repository: str, issue: int) -> bool:
    """Permit only an ordinary test subject and an optional exact non-closing trace."""
    if not isinstance(message, str) or message != message.strip():
        return False
    subject, gap, trailer = message.partition("\n\n")
    return (
        _TEST_SUBJECT.fullmatch(subject) is not None
        and subject == subject.rstrip()
        and (not gap or trailer == f"Refs #{issue}")
        and not has_native_closing_reference(
            message, repository_full_name=repository, coordination_issue=issue
        )
    )


def valid_prospective_files(files: tuple[WorkProductFile, ...]) -> bool:
    """Only distinct replacements of existing allowed test files are eligible."""
    return (
        bool(files)
        and all(
            _fullmatch(_TEST_PATH, file.path)
            and _fullmatch(_SHA, file.expected_sha)
            and _fullmatch(_SHA, file.blob_sha)
            and file.expected_sha != file.blob_sha
            for file in files
        )
        and len({file.path for file in files}) == len(files)
    )


@dataclass(frozen=True, slots=True)
class _ProspectiveManifestTarget:
    repository: str
    issue: int
    change: str
    pull_request: int
    ref: str
    parent: str
    default_revision: str
    import_tree: str
    target_tree: str

    def _validate(self, message: str, files: tuple[WorkProductFile, ...]) -> None:
        if (
            not _fullmatch(_REPOSITORY, self.repository)
            or not _positive(self.issue)
            or not _positive(self.pull_request)
            or not _fullmatch(_CHANGE, self.change)
            or self.change == "unset"
            or self.ref != f"refs/heads/agent/{self.change}"
            or not all(
                _fullmatch(_SHA, oid)
                for oid in (self.parent, self.default_revision, self.import_tree, self.target_tree)
            )
            or self.parent == self.default_revision
            or self.import_tree == self.target_tree
            or not valid_prospective_files(files)
            or not _test_only_message(message, repository=self.repository, issue=self.issue)
        ):
            raise ValueError("invalid prospective physical test manifest")

    @property
    def canonical_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ProspectiveManifest(_ProspectiveManifestTarget):
    """Legacy singleton wire form; preserve its original exact bytes and digest."""

    path: str
    preimage: str
    postimage: str
    message: str

    @property
    def files(self) -> tuple[WorkProductFile, ...]:
        return (WorkProductFile(self.path, self.postimage, self.preimage),)

    def __post_init__(self) -> None:
        self._validate(self.message, self.files)


@dataclass(frozen=True, slots=True)
class CompleteProspectiveManifest(_ProspectiveManifestTarget):
    """Canonical whole-manifest wire form, with one entry per distinct path."""

    files: tuple[WorkProductFile, ...]
    message: str

    def __post_init__(self) -> None:
        self._validate(self.message, self.files)
        if len(self.files) < 2 or tuple(file.path for file in self.files) != tuple(
            sorted(file.path for file in self.files)
        ):
            raise ValueError("invalid complete prospective test manifest order or scope")


def parse_prospective_manifest(
    content: str, expected_digest: str
) -> ProspectiveManifest | CompleteProspectiveManifest:
    """Decode exactly one canonical wire form and verify its unchanged raw digest."""
    document = _mapping(json.loads(content))
    identity_fields = (
        "repository",
        "issue",
        "change",
        "pull_request",
        "ref",
        "parent",
        "default_revision",
        "import_tree",
        "target_tree",
    )
    common = {*identity_fields, "message"}
    fields = tuple(document.get(name) for name in identity_fields)
    identity = cast("tuple[str, int, str, int, str, str, str, str, str]", fields)
    message = cast(str, document.get("message"))
    manifest: ProspectiveManifest | CompleteProspectiveManifest
    if set(document) == common | {"path", "preimage", "postimage"}:
        manifest = ProspectiveManifest(
            *identity,
            cast(str, document["path"]),
            cast(str, document["preimage"]),
            cast(str, document["postimage"]),
            message,
        )
    elif set(document) == common | {"files"} and isinstance(raw_files := document["files"], list):
        files = []
        for item in raw_files:
            row = _mapping(item)
            if set(row) != {"path", "expected_sha", "blob_sha"}:
                raise ValueError("invalid prospective manifest file fields")
            files.append(
                WorkProductFile(
                    cast(str, row["path"]),
                    cast(str, row["blob_sha"]),
                    cast(str, row["expected_sha"]),
                )
            )
        manifest = CompleteProspectiveManifest(*identity, tuple(files), message)
    else:
        raise ValueError("invalid prospective manifest fields")
    # Exact raw equality rejects both duplicate JSON keys (at any depth)
    # and alternative encodings; never reserialize a recorded approval.
    if (
        content != manifest.canonical_json
        or hashlib.sha256(content.encode("utf-8")).hexdigest() != expected_digest
    ):
        raise ValueError("invalid prospective manifest bytes or digest")
    return manifest


@dataclass(frozen=True, slots=True)
class AcceptedAudit:
    """Old native ACCEPT identity after its existing binding proof; audit only."""

    request_comment_id: int
    accepted_sha256: str
    issue: int
    change: str
    created_at: str
    role: str
    action: str
    original_git_message: str
    files: tuple[WorkProductFile, ...] | None = None

    def matches(self, manifest: ProspectiveManifest | CompleteProspectiveManifest) -> bool:
        return (
            self.files is not None
            and valid_prospective_files(self.files)
            and frozenset(self.files) == frozenset(manifest.files)
        )


@dataclass(frozen=True, slots=True)
class IndependentManifestReview:
    """Input from the independent review owner, not a raw owner-login verdict."""

    review_id: int
    reviewed_revision: str
    manifest: ProspectiveManifest | CompleteProspectiveManifest
    submitted_at: str


@dataclass(frozen=True, slots=True)
class CurrentCorrectionTarget:
    """Input from fresh repository/Issue/carrier reads; not a safety decision."""

    repository: str
    owner_login: str
    owner_id: int
    issue: int
    change: str
    role: str
    route: str
    pull_request: int
    ref: str
    parent: str
    default_revision: str
    default_branch: str


@dataclass(frozen=True, slots=True)
class ProspectiveCorrectionSource:
    """Positive source identity only, not capability or an Effect/CarrierPlan."""

    human_comment_id: int
    audit: AcceptedAudit
    review: IndependentManifestReview


def _mapping(raw: object) -> Mapping[str, object]:
    return raw if isinstance(raw, Mapping) else {}


def _time(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return result if result.tzinfo is not None else None


def _same_author(raw: object, target: CurrentCorrectionTarget) -> bool:
    value = _mapping(raw)
    return (
        _positive(value.get("id"))
        and value.get("id") == target.owner_id
        and value.get("login") == target.owner_login
        and value.get("type") == "User"
    )


def _comment_identity(raw: Mapping[str, object]) -> tuple[object, ...]:
    return tuple(raw.get(key) for key in ("id", "body", "created_at", "updated_at"))


def _direct_inventory_unique(
    inventory: tuple[Mapping[str, object], ...],
    native: Mapping[str, object],
    *,
    target: CurrentCorrectionTarget,
    issue_url: str,
    accepted_at: datetime,
) -> bool:
    matches = 0
    for row in inventory:
        if row.get("id") == native.get("id"):
            if (
                _comment_identity(row) != _comment_identity(native)
                or not _same_author(row.get("user"), target)
                or row.get("issue_url") != issue_url
                or row.get("author_association") != "OWNER"
                or "performed_via_github_app" not in row
                or row["performed_via_github_app"] is not None
            ):
                return False
            matches += 1
            continue
        author = _mapping(row.get("user"))
        body = row.get("body")
        if (
            author.get("login") != target.owner_login
            or not isinstance(body, str)
            or body.splitlines()[:1] != [PROSPECTIVE_CORRECTION_APPROVAL_WIRE.marker]
        ):
            continue
        created_at = _time(row.get("created_at"))
        updated_at = _time(row.get("updated_at"))
        if (
            created_at is not None
            and created_at <= accepted_at
            and updated_at is not None
            and updated_at <= accepted_at
        ):
            continue
        # A competing or provenance-unknown Owner occurrence is not resolved
        # by newest-wins. A proven app-authored row cannot supply authority.
        if "performed_via_github_app" not in row or row["performed_via_github_app"] is None:
            return False
    return matches == 1


def verify_prospective_source(
    event: Mapping[str, object],
    *,
    native_comment: Mapping[str, object],
    issue_comment_inventory: tuple[Mapping[str, object], ...] | None,
    audit: AcceptedAudit,
    review: IndependentManifestReview,
    target: CurrentCorrectionTarget,
) -> ProspectiveCorrectionSource | None:
    """Qualify direct source evidence, without accepting or planning any Effect.

    The caller owns trusted live issue_comment event dispatch, completeness of
    freshly paginated Issue comments, review
    independence and frozen manifest provenance, canonical current target and
    immutable audit ACCEPT source. None can be sourced from the worker payload.
    The Application/Carrier still owns unique native run/attempt, related effects
    and competing writers, actual disjointness/trees, and CAS. An identical
    trusted event may prove the same source again; it never permits a re-run.
    """
    manifest = review.manifest
    if (
        issue_comment_inventory is None
        or not _positive(target.owner_id)
        or not audit.matches(manifest)
        or not _positive(audit.request_comment_id)
        or not _positive(audit.issue)
        or not _positive(target.issue)
        or not _positive(target.pull_request)
        or not _positive(review.review_id)
        or not _fullmatch(_SHA, review.reviewed_revision)
        or not _fullmatch(_DIGEST, audit.accepted_sha256)
        or not isinstance(audit.original_git_message, str)
        or not audit.original_git_message.strip()
        or manifest.message == audit.original_git_message
        or manifest.message.splitlines()[0].strip().casefold()
        == audit.original_git_message.splitlines()[0].strip().casefold()
        or (audit.issue, audit.change, audit.role, audit.action)
        != (target.issue, target.change, target.role, target.route)
        or (target.role, target.route) != ("executor", "implement-change")
        or (
            target.repository,
            target.issue,
            target.change,
            target.pull_request,
            target.ref,
            target.parent,
            target.default_revision,
        )
        != (
            manifest.repository,
            manifest.issue,
            manifest.change,
            manifest.pull_request,
            manifest.ref,
            manifest.parent,
            manifest.default_revision,
        )
        or target.repository.split("/", 1)[0] != target.owner_login
    ):
        return None
    native = native_comment
    raw_event_comment = _mapping(event.get("comment"))
    event_issue = _mapping(event.get("issue"))
    event_repo = _mapping(event.get("repository"))
    issue_url = f"https://api.github.com/repos/{target.repository}/issues/{target.issue}"
    accepted_at = _time(audit.created_at)
    reviewed_at = _time(review.submitted_at)
    approved_at = _time(native.get("created_at"))
    body = native.get("body")
    if (
        event.get("action") != "created"
        or not _positive(event_issue.get("number"))
        or event_issue.get("number") != target.issue
        or "pull_request" in event_issue
        or event_repo.get("full_name") != target.repository
        or event_repo.get("default_branch") != target.default_branch
        or not _same_author(event.get("sender"), target)
        or not _same_author(raw_event_comment.get("user"), target)
        or not _same_author(native.get("user"), target)
        or not _positive(native.get("id"))
        or not _positive(raw_event_comment.get("id"))
        or native.get("issue_url") != issue_url
        or ("issue_url" in raw_event_comment and raw_event_comment.get("issue_url") != issue_url)
        or _comment_identity(raw_event_comment) != _comment_identity(native)
        or native.get("author_association") != "OWNER"
        or "performed_via_github_app" not in native
        or native["performed_via_github_app"] is not None
        or raw_event_comment.get("performed_via_github_app") is not None
        or native.get("updated_at") != native.get("created_at")
        or accepted_at is None
        or reviewed_at is None
        or approved_at is None
        or not accepted_at < reviewed_at < approved_at
        or not isinstance(body, str)
    ):
        return None
    if PROSPECTIVE_CORRECTION_APPROVAL_WIRE.parse(body) != {
        "Issue": str(manifest.issue),
        "Change": manifest.change,
        "Accepted-Request-Comment": str(audit.request_comment_id),
        "Accepted-Decision-SHA256": audit.accepted_sha256,
        "Repair-PR": str(manifest.pull_request),
        "Expected-Head": manifest.parent,
        "Default-Revision": manifest.default_revision,
        "Independent-Review-ID": str(review.review_id),
        "Reviewed-Revision": review.reviewed_revision,
        "Manifest-SHA256": manifest.sha256,
    }:
        return None
    if not _direct_inventory_unique(
        issue_comment_inventory, native, target=target, issue_url=issue_url, accepted_at=accepted_at
    ):
        return None
    return ProspectiveCorrectionSource(cast(int, native["id"]), audit, review)
