"""Current read-only exact native merge geometry."""

from __future__ import annotations

import re
from collections.abc import Mapping

from investment_strategy.native_github_facts import (
    exact_merge_commit_matches,
    github_pr_identity_is_coherent,
)
from investment_strategy.scheduled_agent_effects import (
    NativeResourceReader,
    NativeWriteResult,
    observe_native_branch,
)
from investment_strategy.workflow_dispatch import WorkSelection

_SHA = re.compile(r"^[0-9a-f]{40}$")


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def current_commit_tree(reader: NativeResourceReader, revision: str) -> str:
    """Read the tree of one identified native commit."""
    commit = reader.read_object(f"/git/commits/{revision}")
    tree = commit.get("tree")
    if commit.get("sha") != revision or not isinstance(tree, Mapping):
        raise ValueError("unqualified commit")
    sha = tree.get("sha")
    if not isinstance(sha, str) or not _valid_sha(sha):
        raise ValueError("unqualified tree")
    return sha


def native_contains(reader: NativeResourceReader, base: str, descendant: str) -> bool:
    if base == descendant:
        return True
    comparison = reader.read_object(f"/compare/{base}...{descendant}")
    origin, common = comparison.get("base_commit"), comparison.get("merge_base_commit")
    return (
        isinstance(origin, Mapping)
        and origin.get("sha") == base
        and isinstance(common, Mapping)
        and common.get("sha") == base
        and comparison.get("status") == "ahead"
        and comparison.get("behind_by") == 0
    )


def native_preview_tree(
    reader: NativeResourceReader,
    pr: Mapping[str, object],
    *,
    base: str,
    head: str,
) -> str | None:
    """Exact native preview, bound to the actual current head and base."""
    preview = pr.get("merge_commit_sha")
    if pr.get("mergeable") is not True or not isinstance(preview, str) or not _valid_sha(preview):
        return None
    commit = reader.read_object(f"/git/commits/{preview}")
    raw = commit.get("tree")
    tree = raw.get("sha") if isinstance(raw, Mapping) else None
    if not isinstance(tree, str) or not exact_merge_commit_matches(
        commit, revision=preview, default=base, head=head, tree=tree
    ):
        return None
    return tree


def current_integration_trees(
    reader: NativeResourceReader,
    pr: Mapping[str, object],
    *,
    base: str,
    head: str,
) -> tuple[str, str] | None:
    """Exact current head and clean combined trees; unclear evidence stays unknown."""
    if pr.get("mergeable") is not True:
        return None
    try:
        if native_contains(reader, base, head):
            head_tree = current_commit_tree(reader, head)
            return head_tree, head_tree
        combined = native_preview_tree(reader, pr, base=base, head=head)
        if combined is None:
            return None
        return current_commit_tree(reader, head), combined
    except (ValueError, OSError, KeyError, TypeError):
        return None


def observed_merged_commit(
    reader: NativeResourceReader,
    pr: Mapping[str, object],
    *,
    head: str,
    default: str,
    expected_base: str | None = None,
    intended_tree: str | None = None,
) -> tuple[str, str, str] | None:
    """Exact two-parent native merge and actual reachable integration tree.

    No assumed squash/rebase ancestry or reconstructed historical receipt.
    The historical base is the immutable first parent, not mutable PR metadata.
    """
    merge = pr.get("merge_commit_sha")
    if (
        pr.get("merged") is not True
        or pr.get("state") != "closed"
        or not isinstance(merge, str)
        or not _valid_sha(merge)
    ):
        return None
    commit = reader.read_object(f"/git/commits/{merge}")
    parents = commit.get("parents")
    if not isinstance(parents, list) or len(parents) != 2 or not isinstance(parents[0], Mapping):
        return None
    base = parents[0].get("sha")
    if not isinstance(base, str) or (expected_base is not None and expected_base != base):
        return None
    raw_tree = commit.get("tree")
    tree = raw_tree.get("sha") if isinstance(raw_tree, Mapping) else None
    if (
        not isinstance(tree, str)
        or intended_tree is not None
        and tree != intended_tree
        or not exact_merge_commit_matches(
            commit, revision=merge, default=base, head=head, tree=tree
        )
        or not native_contains(reader, merge, default)
    ):
        return None
    if native_contains(reader, base, head) and tree != current_commit_tree(reader, head):
        return None
    return merge, base, tree


def observe_current_merge(
    reader: NativeResourceReader, selected: WorkSelection, intended_tree: str
) -> NativeWriteResult:
    """Classify the actual affected native merge; never mutate or select."""
    if selected.head is None or selected.base is None or selected.issue_number is None:
        return NativeWriteResult("held")
    try:
        gov = reader.governance()
        live = gov.revision  # governance() already freshly pins the native default ref
        pr = reader.read_object(f"/pulls/{selected.pr_number}")
        if (
            gov.repository != selected.repository
            or not isinstance(live, str)
            or not _valid_sha(live)
            or pr.get("number") != selected.pr_number
            or github_pr_identity_is_coherent(
                pr,
                repository=selected.repository,
                issue_number=selected.issue_number,
                default_branch=gov.default_branch,
            )
            != (selected.ref, selected.head)
        ):
            return NativeWriteResult("unknown")
        if pr.get("merged") is True:
            result = observed_merged_commit(
                reader,
                pr,
                head=selected.head,
                default=live,
                expected_base=selected.base,
                intended_tree=intended_tree,
            )
            return (
                NativeWriteResult("observed", result[0]) if result else NativeWriteResult("unknown")
            )
        actual_base = pr.get("base")
        if (
            pr.get("merged") is not False
            or pr.get("state") != "open"
            or pr.get("draft") is not False
            or pr.get("mergeable") is not True
            or not isinstance(actual_base, Mapping)
            or not _valid_sha(actual_base.get("sha"))
            or live != selected.base
            or selected.ref is None
            or observe_native_branch(reader, selected.ref) != selected.head
        ):
            return NativeWriteResult("unknown")
        trees = current_integration_trees(reader, pr, base=selected.base, head=selected.head)
        if trees is None:
            return NativeWriteResult("unknown")
        head_tree, combined = trees
        # Exact head gates cannot validate a different tree, even if an
        # independent review named that preview. Correct the same Work first.
        if combined != intended_tree or combined != head_tree:
            return NativeWriteResult("held")
        return NativeWriteResult("absent")
    except (ValueError, OSError, KeyError, TypeError):
        return NativeWriteResult("unknown")
