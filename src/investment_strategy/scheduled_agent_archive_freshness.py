"""Current canonical archive and completion facts."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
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
    *,
    original_application: bool = False,
    independently_reviewed: bool = False,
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
        actor_matches = (
            isinstance(actor, Mapping)
            and isinstance(closed_by, Mapping)
            and (
                actor.get("login") == owner
                and closed_by.get("login") == owner
                and (
                    isinstance(app, Mapping)
                    and app.get("slug") == "chatgpt-codex-connector"
                    or independently_reviewed
                    and "performed_via_github_app" in latest
                    and app is None
                )
                if not original_application
                else actor.get("login") == closed_by.get("login") == "github-actions[bot]"
                and actor.get("id") == closed_by.get("id") == 41898282
                and "performed_via_github_app" in latest
                and app is None
                and row.get("labels") == []
                and not any(entry[2].get("event") == "reopened" for entry in lifecycle)
            )
        )
        return (
            latest.get("event") == "closed"
            and when == closed_at
            and latest.get("url") == f"{reader.root}/issues/events/{identity}"
            and "commit_id" in latest
            and latest["commit_id"] is None
            and actor_matches
        )
    except (OSError, ValueError, TypeError, KeyError):
        # Missing/unknown provenance is not settlement. Available ordinary
        # exact proof may still establish the present completed obligations.
        return False


def _original_application_settlement(
    reader: ConnectorCurrentReader,
    row: Native,
    pr: Native,
    number: int,
    change: str,
    head: str,
    premerge: str,
    merge: str,
    comments: tuple[Native, ...],
) -> bool:
    """Read the native accepted archive/merge/finalization evidence as it existed.

    This qualifies a historical settlement, not a current review or authority.
    Native recorded Application ACCEPT is the original authority source; the
    retired request need not still be present. Never replay the old protocol.
    """
    if not _qualified_close_source(reader, row, pr, number, original_application=True):
        return False

    def time(raw: object) -> datetime:
        if not isinstance(raw, str):
            raise ValueError("missing time")
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError("missing timezone")
        return value

    def fields(body: str, marker: str, tail: str) -> dict[str, str] | None:
        prefix, sep, value = body.partition("\n" + tail + ": ")
        if not sep or not value.strip():
            return None
        lines = prefix.splitlines()
        if not lines or lines[0] != marker:
            return None
        result = {}
        for line in lines[1:]:
            key, sep, val = line.partition(": ")
            if not sep or key in result or not val:
                return None
            result[key] = val
        result[tail] = value
        return result

    # Source is pinned by the actual historical merge parents and result,
    # never drawn from candidate text or today's retired workflow policy.
    original_rule = (
        "qualified formal `finalize-archive` / `lifecycle-complete` and closed/no-routing evidence"
    )
    for revision in (premerge, merge):
        if original_rule not in " ".join(reader.read_source(revision, "agents/AGENTS.md").split()):
            return False

    stages = (
        (
            "reviewer",
            "review-archive",
            "pass",
            "PASS",
            "REVIEW_RESULT",
            head,
            premerge,
            premerge,
            "Executor / merge-archive-pr",
        ),
        (
            "executor",
            "merge-archive-pr",
            "merged",
            "MERGED",
            "MERGE_RESULT",
            merge,
            premerge,
            merge,
            "Lead / finalize-archive",
        ),
        (
            "lead",
            "finalize-archive",
            "lifecycle-complete",
            "LIFECYCLE_COMPLETE",
            "ACTION_RESULT",
            merge,
            merge,
            merge,
            "terminal",
        ),
    )
    decisions: dict[str, list[tuple[datetime, int, dict[str, str]]]] = {}
    results: dict[str, list[tuple[datetime, int, dict[str, str]]]] = {}
    for comment in comments:
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        marker = body.split("\n", 1)[0]
        if marker not in ("APPLICATION_DECISION", "REVIEW_RESULT", "MERGE_RESULT", "ACTION_RESULT"):
            continue
        # Only relevant actions, not unrelated historical iterations.
        if not any(f"\nAction: {stage[1]}\n" in body for stage in stages):
            continue
        identity, user, app = (
            comment.get("id"),
            comment.get("user"),
            comment.get("performed_via_github_app"),
        )
        if not (
            type(identity) is int
            and identity > 0
            and isinstance(user, Mapping)
            and user.get("login") == "github-actions[bot]"
            and user.get("id") == 41898282
            and isinstance(app, Mapping)
            and app.get("slug") == "github-actions"
            and app.get("id") == 15368
            and isinstance(app.get("owner"), Mapping)
            and app["owner"].get("login") == "github"
            and comment.get("url") == f"{reader.root}/issues/comments/{identity}"
            and comment.get("issue_url") == f"{reader.root}/issues/{number}"
            and comment.get("created_at") == comment.get("updated_at")
        ):
            # Untrusted lookalikes never qualify. Contradictory trusted
            # records are checked below, not ignored.
            continue
        parsed = fields(body, marker, "Reason" if marker == "APPLICATION_DECISION" else "Evidence")
        if parsed is None:
            return False
        action = parsed.get("Action")
        if action is None:
            return False
        parsed["marker"] = marker
        target = decisions if marker == "APPLICATION_DECISION" else results
        target.setdefault(action, []).append((time(comment.get("created_at")), identity, parsed))

    merged_at = time(pr.get("merged_at"))
    closed_at = time(row.get("closed_at"))
    previous: tuple[datetime, int] | None = None
    for role, action, kind, verdict, marker, revision, authorized, default, successor in stages:
        if not decisions.get(action) or not results.get(action):
            return False
        decision = max(decisions[action], key=lambda item: item[:2])
        result = max(results[action], key=lambda item: item[:2])
        accepted, decision_id, d = decision
        recorded, result_id, r = result
        if (
            previous is not None
            and previous >= (accepted, decision_id)
            or (accepted, decision_id) >= (recorded, result_id)
            or d.get("Disposition") != "ACCEPTED"
            or d.get("Issue") != str(number)
            or d.get("Change") != change
            or d.get("Role") != role
            or d.get("Result-Kind") != kind
            or d.get("Authorization-Revision") != authorized
            or r.get("marker") != marker
            or r.get("Workflow") != f"#{number}"
            or r.get("Change") != change
            or r.get("Role") != role
            or r.get("Result") != verdict
            or r.get("Revision") != revision
            or r.get("Default-Branch-Revision") != default
            or r.get("Repository-derived successor") != successor
            or not re.fullmatch(r"[0-9a-f]{64}", d.get("Request-Body-SHA256", ""))
        ):
            return False
        request = d.get("Request-Comment", "")
        if not re.fullmatch(r"[1-9][0-9]*", request) or int(request) >= decision_id:
            return False
        correlation = f"application:{request}:{number}:{change}:{role}:{action}:{kind}:"
        # The original merge renderer may bind the post-effect revision;
        # the ACCEPT separately preserves the actual pre-effect authority.
        if r.get("Application-Correlation") not in {
            correlation + authorized,
            correlation + default,
        }:
            return False
        wire = base64.b64decode(d["Application-Intent-B64"], validate=True)
        if sha256(wire).hexdigest() != d.get("Worker-Result-SHA256"):
            return False
        intent = json.loads(wire)
        evidence = r["Evidence"]
        evidence_revision = head if role == "executor" else revision
        if not isinstance(intent, dict) or type(intent.get("issue_number")) is not int:
            return False
        # The original Review renderer collapsed paragraph breaks; the
        # accepted source remains the digest-bound authoritative content.
        content = intent.get("result_content")
        if not isinstance(content, str) or (
            content.replace("\n\n", " ") != evidence and content != evidence
        ):
            return False
        if intent != {
            "_semantic_intent_version": 2,
            "action": action,
            "change": change,
            "evidence_ref": f"https://github.com/{reader.repository}/commit/{evidence_revision}",
            "issue_number": number,
            "requested_effects": [],
            "result_content": content,
            "result_kind": kind,
            "role": role,
        }:
            return False
        if (
            role == "reviewer"
            and recorded >= merged_at
            or role == "executor"
            and not accepted <= merged_at <= recorded
            or role == "lead"
            and not merged_at < recorded <= closed_at
        ):
            return False
        previous = recorded, result_id
    return True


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
        original_terminal = (
            facts.formal_terminal is True
            and facts.cleanup_clear is True
            and facts.canonical_complete is True
            and _original_application_settlement(
                reader, row, pr, number, change, head, premerge, revision, comments
            )
        )
        if not terminal and not original_terminal:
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
            # Current exact historical review and original gate evidence
            # independently establish the reviewed delivery; a matching
            # actual Owner close with explicit null app is then sufficient
            # corroboration, never actor-only authority or a new review.
            terminal = (
                facts.formal_terminal is True
                and facts.cleanup_clear is True
                and facts.canonical_complete is True
                and _qualified_close_source(reader, row, pr, number, independently_reviewed=True)
            )
        # A reviewed merge can establish open pre-close eligibility, but an
        # already closed row must have a qualified actual closure. Neither
        # unchanged canonical bytes nor a host completion claim can replace it.
        if row.get("state") == "closed" and not (terminal or original_terminal):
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
        # Actual closed settlement survives lawful canonical evolution.
        # Current dependent outcome qualification is a separate predicate;
        # active/unclosed work still requires its actual current obligations.
        if original_terminal or terminal:
            changes = {}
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
