"""Current canonical archive and completion facts."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from investment_strategy.native_review_work import CorrectionSource, ReviewSource
    from investment_strategy.scheduled_agent_work_mode_wake import ConnectorCurrentReader
    from investment_strategy.workflow_dispatch import CurrentEvidence, CurrentGovernance, Native
from investment_strategy.native_openspec_sections import _canonical_sections


def archive_tree_blobs(payload: object) -> dict[str, str] | None:
    if not isinstance(payload, Mapping) or payload.get("truncated") is not False:
        return None
    items = payload.get("tree")
    if not isinstance(items, list):
        return None
    seen: set[str] = set()
    blobs: dict[str, str] = {}
    for item in items:
        if not isinstance(item, Mapping):
            return None
        path, kind = item.get("path"), item.get("type")
        if not isinstance(path, str) or path in seen or kind not in ("tree", "blob", "commit"):
            return None
        seen.add(path)
        if kind == "blob":
            sha = item.get("sha")
            if not isinstance(sha, str) or re.fullmatch(r"[0-9a-f]{40}", sha) is None:
                return None
            blobs[path] = sha
    return blobs


def _archive_canonical_paths(files: Mapping[str, str]) -> set[str]:
    return {
        f"openspec/specs/{parts[1]}/spec.md"
        for relative in files
        if (parts := relative.split("/"))[:1] == ["specs"]
        and len(parts) == 3
        and parts[2] == "spec.md"
    }


def _archive_snapshot(files: Mapping[str, str], change: str) -> dict[str, dict[str, str]] | None:
    prefix = "openspec/changes/archive/"
    groups: dict[str, dict[str, str]] = {}
    exact_directory = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-" + re.escape(change))
    for path, sha in files.items():
        if path.startswith(prefix):
            directory, separator, filename = path.removeprefix(prefix).partition("/")
            if separator and exact_directory.fullmatch(directory):
                groups.setdefault(directory, {})[filename] = sha
    if len(groups) != 1 or "tasks.md" not in next(iter(groups.values())):
        return None
    return groups


def archive_canonical_changes_after_merge(
    merged_tree: object, current_tree: object, change: str
) -> dict[str, tuple[str | None, str | None]] | None:
    """Return only canonical capabilities covered by an intact archive snapshot."""

    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None:
        return None
    merged, current = archive_tree_blobs(merged_tree), archive_tree_blobs(current_tree)
    if merged is None or current is None:
        return None
    active_prefix = f"openspec/changes/{change}/"
    if any(path.startswith(active_prefix) for path in (*merged, *current)):
        return None
    snapshot = _archive_snapshot(merged, change)
    if snapshot is None or _archive_snapshot(current, change) != snapshot:
        return None
    return {
        path: (merged.get(path), current.get(path))
        for path in sorted(_archive_canonical_paths(next(iter(snapshot.values()))))
        if merged.get(path) != current.get(path)
    }


def archive_owned_requirements_still_present(
    pre_merge: str | None, merged: str | None, current: str | None
) -> bool:
    """Compare only requirements changed by Archive, not all edits in a spec."""

    parsed: list[tuple[bytes | None, dict[bytes, bytes]] | None] = [
        (None, {}) if body is None else _canonical_sections(body.encode())
        for body in (pre_merge, merged, current)
    ]
    old, settled, live = parsed
    if old is None or settled is None or live is None:
        return False
    old_purpose, before = old
    merged_purpose, after = settled
    live_purpose, now = live
    # Existing OpenSpec syntax binds normalized capabilities; an unrelated
    # later requirement can change without invalidating this archived result.
    if old_purpose != merged_purpose and merged_purpose != live_purpose:
        return False
    return all(
        now.get(name) == after.get(name)
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    )


def _qualified_close_source(
    reader: ConnectorCurrentReader,
    row: Native,
    pr: Native,
    number: int,
) -> bool:
    """Native last close/reopen evidence for a previously settled direct close.

    An event's actor is not authority. Only the applicable same-Issue last
    direct Connector closure after the observed merge can corroborate the
    source-qualified settlement; actual canonical/cleanup/obligations are
    independently checked for this same current delivery.
    """
    if row.get("state") != "closed" or row.get("state_reason") != "completed":
        return False
    try:
        closed_raw, merged_raw = row.get("closed_at"), pr.get("merged_at")
        if not isinstance(closed_raw, str) or not isinstance(merged_raw, str):
            return False
        closed_at = datetime.fromisoformat(closed_raw.replace("Z", "+00:00"))
        merged_at = datetime.fromisoformat(merged_raw.replace("Z", "+00:00"))
        if closed_at.tzinfo is None or merged_at.tzinfo is None or closed_at <= merged_at:
            return False
        lifecycle = []
        for event in reader.read_collection(f"/issues/{number}/events?", "id"):
            if event.get("event") not in ("closed", "reopened"):
                continue
            raw = event.get("created_at")
            identity = event.get("id")
            if not isinstance(raw, str) or type(identity) is not int or identity <= 0:
                return False
            when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if when.tzinfo is None:
                return False
            lifecycle.append((when, identity, event))
        if not lifecycle:
            return False
        when, identity, latest = max(lifecycle, key=lambda entry: entry[:2])
        actor, app, closed_by = (
            latest.get("actor"),
            latest.get("performed_via_github_app"),
            row.get("closed_by"),
        )
        owner = reader.repository.split("/")[0]
        return (
            latest.get("event") == "closed"
            and when == closed_at
            and latest.get("url") == f"{reader.root}/issues/events/{identity}"
            and "commit_id" in latest
            and latest["commit_id"] is None
            and isinstance(actor, Mapping)
            and actor.get("login") == owner
            and isinstance(closed_by, Mapping)
            and closed_by.get("login") == owner
            and isinstance(app, Mapping)
            and app.get("slug") == "chatgpt-codex-connector"
        )
    except (OSError, ValueError, TypeError, KeyError):
        # Missing/unknown provenance is not settlement. Available ordinary
        # exact proof may still establish the present completed obligations.
        return False


def qualify_native_completion(
    reader: ConnectorCurrentReader,
    row: Native,
    facts: CurrentEvidence,
    comments: tuple[Native, ...],
    review_sources: Callable[[], tuple[tuple[ReviewSource, ...], tuple[CorrectionSource, ...]]],
    *,
    gov: CurrentGovernance,
) -> CurrentEvidence:
    """Verify physical merge, canonical archive and cleanup for the current Change.

    Domain authority still owns completeness of approved obligations and
    retention reasons. Native bytes must corroborate that assessment. A stale
    historical Action result cannot substitute for a missing canonical tree.
    """
    from investment_strategy.native_github_facts import github_comment_has_app_provenance
    from investment_strategy.scheduled_agent_merge_acceptance import (
        current_commit_tree,
        native_contains,
        observed_merged_commit,
    )

    def uncertain() -> CurrentEvidence:
        return replace(facts, canonical_complete=None, cleanup_clear=None, formal_terminal=None)

    try:
        change, head, pr = facts.change, facts.head, facts.native_pr
        if change is None or head is None or pr is None or facts.merged is not True:
            return uncertain()
        merged = observed_merged_commit(reader, pr, head=head, default=gov.revision)
        if merged is None:
            return uncertain()
        revision, premerge, merged_tree_sha = merged
        number = row.get("number")
        if type(number) is not int:
            return uncertain()
        # Applicable current obligations cannot be discharged by old
        # settlement. Do not read unrelated history to hold this outcome.
        if facts.human_decision_clear is not True or facts.archive_correction_required is not False:
            return replace(facts, formal_terminal=False)
        # Native close/reopen provenance corroborates a source-qualified
        # prior settlement, not a closed row or actor alone. If unavailable,
        # fall back to ordinary exact review proof of the actual merge.
        terminal = (
            facts.formal_terminal is True
            and facts.cleanup_clear is True
            and facts.canonical_complete is True
            and _qualified_close_source(reader, row, pr, number)
        )
        if not terminal:
            reviews, corrections = review_sources()
            qualified = reader.historical_reviews(
                number,
                replace(facts, base=premerge),
                comments,
                reviews,
                corrections,
                historical_base=premerge,
                historical_merge_tree=merged_tree_sha,
            )
            if not (
                qualified.independent_review_pass is True
                and qualified.exact_checks_pass is True
                and qualified.semantic_review_pass is True
                and (
                    qualified.reviewed_tree == merged_tree_sha
                    or qualified.reviewed_tree is None
                    and native_contains(reader, premerge, head)
                    and current_commit_tree(reader, head) == merged_tree_sha
                )
            ):
                return uncertain()
        merge_tree = reader.read_object(f"/git/trees/{merged_tree_sha}?recursive=1")
        live_tree_sha = current_commit_tree(reader, gov.revision)
        live_tree = (
            merge_tree
            if gov.revision == revision
            else reader.read_object(f"/git/trees/{live_tree_sha}?recursive=1")
        )
        if merge_tree.get("sha") != merged_tree_sha or live_tree.get("sha") != live_tree_sha:
            return uncertain()
        files = archive_tree_blobs(merge_tree)
        if files is None or archive_tree_blobs(live_tree) is None:
            return uncertain()
        if _archive_snapshot(files, change) is None or any(
            path.startswith(f"openspec/changes/{change}/") for path in files
        ):
            return replace(facts, canonical_complete=False, formal_terminal=False)
        changes = archive_canonical_changes_after_merge(merge_tree, live_tree, change)
        if changes is None:
            return replace(facts, canonical_complete=False, formal_terminal=False)
        before = reader.read_object(
            f"/git/trees/{current_commit_tree(reader, premerge)}?recursive=1"
        )
        before_files = archive_tree_blobs(before)
        if before_files is None:
            return uncertain()
        # The original identity and complete final approved archive are
        # invariant; a legitimate independently reviewed material correction
        # can add/remove artifact paths before the final merge.
        active_prefix = f"openspec/changes/{change}/"
        snapshot = _archive_snapshot(files, change)
        if snapshot is None:
            return uncertain()
        directory, archived = next(iter(snapshot.items()))
        from investment_strategy.native_lead_work import complete_change_paths

        archived_paths = {
            active_prefix + relative: reader.read_source(
                revision, f"openspec/changes/archive/{directory}/{relative}"
            )
            for relative in archived
        }
        if not complete_change_paths(archived_paths, change):
            return replace(facts, canonical_complete=False, formal_terminal=False)
        # Require actual canonical content for every covered capability. Exact
        # independent scope review establishes approved requirement semantics;
        # this readback establishes those bytes actually became canonical.
        for path in _archive_canonical_paths(archived):
            if path not in files or not reader.read_source(revision, path).strip():
                return replace(facts, canonical_complete=False, formal_terminal=False)
        for path, (settled, live) in changes.items():
            prior = before_files.get(path)
            if not archive_owned_requirements_still_present(
                reader.read_source(premerge, path) if prior else None,
                reader.read_source(revision, path) if settled else None,
                reader.read_source(gov.revision, path) if live else None,
            ):
                return replace(facts, canonical_complete=False, formal_terminal=False)
        if facts.canonical_complete is not True:
            return replace(facts, formal_terminal=False)
        branch = facts.ref
        if branch is None:
            return uncertain()
        native_head = facts.native_ref_sha
        if native_head is None:
            return replace(
                facts,
                cleanup_clear=facts.cleanup_clear,
                formal_terminal=facts.formal_terminal if facts.cleanup_clear is True else False,
            )
        # Retention is an explicit applicable, source-qualified reason, not
        # automatic completion merely because branch deletion was unavailable.
        prefix = f"Retain ref: {branch}@{native_head}\nReason: "
        retained = any(
            isinstance(body := comment.get("body"), str)
            and body.startswith(prefix)
            and bool(body[len(prefix) :].strip())
            and comment.get("issue_url") == f"{reader.root}/issues/{number}"
            and comment.get("created_at") == comment.get("updated_at")
            and github_comment_has_app_provenance(
                comment, actor=reader.repository.split("/")[0], app_slug="chatgpt-codex-connector"
            )
            for comment in comments
        )
        if not retained or facts.cleanup_clear is not True:
            return replace(facts, cleanup_clear=False, formal_terminal=False)
        return facts
    except (OSError, ValueError, KeyError, TypeError):
        return uncertain()
