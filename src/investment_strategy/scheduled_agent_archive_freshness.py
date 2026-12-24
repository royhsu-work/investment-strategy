"""Read-only OpenSpec archive provenance checks shared by application owners.

An archive is a derived snapshot of the *current* active Change.  The
presence of a branch or a PR cannot independently establish that provenance.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from investment_strategy.scheduled_agent_formal_qualification import _canonical_sections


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


def archive_tree_evidence_complete(payload: object) -> bool:
    """Separate malformed or truncated Git evidence from a proven stale snapshot."""
    return archive_tree_blobs(payload) is not None


def archive_active_change_matches(source_tree: object, current_tree: object, change: str) -> bool:
    """Require the active Change bytes to remain exact after the Archive base."""

    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None:
        return False
    source_files = archive_tree_blobs(source_tree)
    current_files = archive_tree_blobs(current_tree)
    if source_files is None or current_files is None:
        return False
    prefix = f"openspec/changes/{change}/"
    source_change = {
        path.removeprefix(prefix): sha
        for path, sha in source_files.items()
        if path.startswith(prefix)
    }
    current_change = {
        path.removeprefix(prefix): sha
        for path, sha in current_files.items()
        if path.startswith(prefix)
    }
    return bool(source_change) and "tasks.md" in source_change and source_change == current_change


def archive_tree_matches_change(source_tree: object, archive_tree: object, change: str) -> bool:
    """Require a complete, byte-identical archived copy of the source Change.

    Git blob object IDs identify exact bytes.  An incomplete/truncated GitHub
    tree or multiple historical archive directories cannot prove the source.
    """

    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None:
        return False
    source_files = archive_tree_blobs(source_tree)
    archived_files = archive_tree_blobs(archive_tree)
    if source_files is None or archived_files is None:
        return False
    source_prefix = f"openspec/changes/{change}/"
    active = {
        path.removeprefix(source_prefix): sha
        for path, sha in source_files.items()
        if path.startswith(source_prefix)
    }
    if not active or "tasks.md" not in active:
        return False
    if any(path.startswith(source_prefix) for path in archived_files):
        return False
    snapshot = _archive_snapshot(archived_files, change)
    if snapshot is None or next(iter(snapshot.values())) != active:
        return False
    archive_file_paths = {
        f"openspec/changes/archive/{directory}/{path}"
        for directory, files in snapshot.items()
        for path in files
    }

    # Archive may remove its active source, add its exact historical snapshot,
    # and update canonical specs named by this approved Change.  Any other
    # blob mutation is not an OpenSpec archive consequence, even if its PR is
    # absent or its branch happens to be descended from current main.
    approved_canonical = _archive_canonical_paths(active)
    changed_paths = {
        path
        for path in set(source_files) | set(archived_files)
        if source_files.get(path) != archived_files.get(path)
    }
    return changed_paths <= (
        {source_prefix + relative for relative in active} | archive_file_paths | approved_canonical
    )


def _archive_canonical_paths(files: Mapping[str, str]) -> set[str]:
    return {
        f"openspec/specs/{parts[1]}/spec.md"
        for relative in files
        if (parts := relative.split("/"))[:1] == ["specs"]
        and len(parts) == 3
        and parts[2] == "spec.md"
    }


def _archive_snapshot(
    files: Mapping[str, str], change: str, *, allow_empty: bool = False
) -> dict[str, dict[str, str]] | None:
    prefix = "openspec/changes/archive/"
    groups: dict[str, dict[str, str]] = {}
    exact_directory = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-" + re.escape(change))
    for path, sha in files.items():
        if path.startswith(prefix):
            directory, separator, filename = path.removeprefix(prefix).partition("/")
            if separator and exact_directory.fullmatch(directory):
                groups.setdefault(directory, {})[filename] = sha
    if allow_empty and not groups:
        return {}
    if len(groups) != 1 or "tasks.md" not in next(iter(groups.values())):
        return None
    return groups


def archive_snapshot_namespace_matches(
    source_tree: object, current_tree: object, change: str
) -> bool:
    """Exact same-Change archive namespace; unrelated archived work is not a conflict."""
    source = archive_tree_blobs(source_tree)
    current = archive_tree_blobs(current_tree)
    if source is None or current is None or re.fullmatch(r"[a-z0-9][a-z0-9-]*", change) is None:
        return False
    original = _archive_snapshot(source, change, allow_empty=True)
    observed = _archive_snapshot(current, change, allow_empty=True)
    return original is not None and observed == original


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
