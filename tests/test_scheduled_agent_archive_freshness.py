"""Archive freshness is an independent source predicate, even before a PR."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

import investment_strategy.scheduled_agent_application_bridge as bridge
import investment_strategy.scheduled_agent_effects as effects
import investment_strategy.scheduled_agent_validation_resource as validation
from investment_strategy.scheduled_agent_archive_freshness import archive_tree_matches_change
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository
from tests.test_scheduled_agent_application_materialization import proof_git as proof_git

_CHANGE = "restore-no-work-idle-discovery"
_SOURCE = "a" * 40
_BRANCH = "b" * 40
_SOURCE_TREE_SHA = "c" * 40
_ARCHIVE_TREE_SHA = "d" * 40


def _tree(*, archived: bool, tasks_sha: str = "1" * 40) -> dict[str, object]:
    prefix = (
        f"openspec/changes/archive/2026-11-08-{_CHANGE}"
        if archived
        else f"openspec/changes/{_CHANGE}"
    )
    return {
        "truncated": False,
        "tree": [
            {"path": f"{prefix}/tasks.md", "type": "blob", "sha": tasks_sha},
            {"path": f"{prefix}/proposal.md", "type": "blob", "sha": "2" * 40},
            {"path": "README.md", "type": "blob", "sha": "3" * 40},
        ],
    }


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("exact", True),
        ("stale-tasks", False),
        ("incomplete-tree", False),
        ("extra-archived-file", False),
        ("two-archive-dirs", False),
        ("active-still-present", False),
        ("unrelated-branch-write", False),
        ("unapproved-canonical-write", False),
    ],
)
def test_archive_tree_requires_byte_identical_current_change(variant: str, expected: bool) -> None:
    source = _tree(archived=False)
    archive = _tree(archived=True, tasks_sha="0" * 40 if variant == "stale-tasks" else "1" * 40)
    entries = cast(list[dict[str, object]], archive["tree"])
    if variant == "incomplete-tree":
        archive["truncated"] = True
    elif variant == "extra-archived-file":
        entries.append(
            {
                "path": f"openspec/changes/archive/2026-11-08-{_CHANGE}/extra.md",
                "type": "blob",
                "sha": "4" * 40,
            }
        )
    elif variant == "two-archive-dirs":
        entries.append(
            {
                "path": f"openspec/changes/archive/2026-11-07-{_CHANGE}/tasks.md",
                "type": "blob",
                "sha": "1" * 40,
            }
        )
    elif variant == "active-still-present":
        entries.append(
            {
                "path": f"openspec/changes/{_CHANGE}/tasks.md",
                "type": "blob",
                "sha": "1" * 40,
            }
        )
    elif variant == "unrelated-branch-write":
        entries[-1]["sha"] = "5" * 40
    elif variant == "unapproved-canonical-write":
        entries.append(
            {
                "path": "openspec/specs/unapproved/spec.md",
                "type": "blob",
                "sha": "6" * 40,
            }
        )
    assert archive_tree_matches_change(source, archive, _CHANGE) is expected


def test_archive_tree_allows_only_canonicalized_change_capabilities() -> None:
    source, archive = _tree(archived=False), _tree(archived=True)
    cast(list[dict[str, object]], source["tree"]).append(
        {
            "path": f"openspec/changes/{_CHANGE}/specs/approved/spec.md",
            "type": "blob",
            "sha": "4" * 40,
        }
    )
    cast(list[dict[str, object]], archive["tree"]).append(
        {
            "path": f"openspec/changes/archive/2026-11-08-{_CHANGE}/specs/approved/spec.md",
            "type": "blob",
            "sha": "4" * 40,
        }
    )
    cast(list[dict[str, object]], archive["tree"]).append(
        {"path": "openspec/specs/approved/spec.md", "type": "blob", "sha": "7" * 40}
    )
    assert archive_tree_matches_change(source, archive, _CHANGE)


def _prepare_retained_archive_case(
    proof_git: _ProofGitRepository,
    *,
    integrated: bool,
    invocation_after_base: bool = False,
) -> tuple[str, str, str, str, str]:
    branch = f"agent/archive-{_CHANGE}"
    active = f"openspec/changes/{_CHANGE}/tasks.md"
    archived = f"openspec/changes/archive/2026-11-08-{_CHANGE}/tasks.md"
    task = "- [x] Approved work\n"
    proof_git.git("config", "diff.renames", "false")
    source = proof_git.commit({active: task, "README.md": "source snapshot"}, "Accepted source", ())
    archive_tree_source = proof_git.commit(
        {archived: task, "README.md": "source snapshot"}, "Archive snapshot", ()
    )
    archive_tree = proof_git.git("rev-parse", f"{archive_tree_source}^{{tree}}")
    archive_head = proof_git.git(
        "commit-tree", archive_tree, "-p", source, stdin="Archive approved change"
    )
    invocation_revision = source
    if invocation_after_base:
        maintenance = proof_git.commit(
            {"src/maintenance.py": "approved maintenance\n"},
            "Independent Maintenance",
            (source,),
        )
        invocation_revision = proof_git.commit(
            {"src/maintenance.py": "approved maintenance\n"},
            "Current invocation revision",
            (source, maintenance),
        )
    current_default = proof_git.commit(
        {"docs/unrelated-default.md": "unrelated default advance"},
        "Advance default independently",
        (invocation_revision,),
    )
    proof_git.main = current_default
    proof_git.git("update-ref", "refs/heads/main", current_default)
    head = archive_head
    if integrated:
        integration_tree = proof_git.git(
            "merge-tree", "--write-tree", current_default, archive_head
        )
        head = proof_git.git(
            "commit-tree",
            integration_tree,
            "-p",
            current_default,
            "-p",
            archive_head,
            stdin="Integrate retained Archive with current default",
        )
    proof_git.install_pr(325, branch, head)
    proof_git.prs[-1].update(
        title=f"Archive OpenSpec change {_CHANGE}", body="Refs #322", draft=False
    )
    cast(dict[str, object], proof_git.prs[-1]["base"])["sha"] = source
    return source, invocation_revision, current_default, archive_head, head


def _use_local_proof_git(
    monkeypatch: pytest.MonkeyPatch, proof_git: _ProofGitRepository
) -> list[tuple[str, ...]]:
    original_run = validation._run_candidate_command
    fixture_url = f"https://github.com/{proof_git.repository}.git"
    commands: list[tuple[str, ...]] = []

    def local_git(
        command: tuple[str, ...], *, cwd: Path, environment: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str] | None:
        commands.append(command)
        return original_run(
            tuple(proof_git.directory.as_uri() if arg == fixture_url else arg for arg in command),
            cwd=cwd,
            environment=environment,
        )

    monkeypatch.setattr(effects, "_github_json", proof_git.api)
    monkeypatch.setattr(validation, "_github_json", proof_git.api)
    monkeypatch.setattr(validation, "_run_candidate_command", local_git)
    return commands


@pytest.mark.parametrize(
    ("integrated", "expected"),
    [(False, False), (True, True)],
)
def test_archive_readiness_accepts_exact_stale_base_integration_after_invocation_revision(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
    integrated: bool,
    expected: bool,
) -> None:
    pr_base, invocation_revision, current_default, archive_head, head = (
        _prepare_retained_archive_case(proof_git, integrated=integrated, invocation_after_base=True)
    )
    commands = _use_local_proof_git(monkeypatch, proof_git)

    assert invocation_revision != pr_base
    assert current_default != invocation_revision
    assert proof_git.git("merge-base", invocation_revision, current_default) == invocation_revision
    assert proof_git.git("merge-base", archive_head, current_default) == pr_base
    assert proof_git.git("show", "-s", "--format=%P", archive_head).split() == [pr_base]
    assert proof_git.git("show", "-s", "--format=%P", head).split() == (
        [current_default, archive_head] if integrated else [pr_base]
    )
    assert cast(dict[str, object], proof_git.prs[-1]["base"])["sha"] == pr_base

    assert (
        effects.archive_pr_readiness_complete(
            repository=proof_git.repository,
            token="fixture",  # noqa: S106
            issue_number=322,
            change=_CHANGE,
            current_revision=invocation_revision,
        )
        is expected
    )
    if integrated:
        assert any(command[:3] == ("git", "fetch", "--quiet") for command in commands)
    assert proof_git.mutations == []


def test_archive_pr_identity_rejects_closing_reference_to_coordination_issue() -> None:
    branch = f"agent/archive-{_CHANGE}"
    payload: dict[str, object] = {
        "state": "open",
        "merged": False,
        "title": f"Archive OpenSpec change {_CHANGE}",
        "body": "Refs #322\nCloses #322",
        "head": {
            "ref": branch,
            "sha": _BRANCH,
            "repo": {"full_name": "owner/repo"},
        },
        "base": {
            "ref": "main",
            "sha": _SOURCE,
            "repo": {"full_name": "owner/repo"},
        },
    }

    assert not effects.archive_pr_identity_matches(
        payload,
        repository="owner/repo",
        issue_number=322,
        change=_CHANGE,
        branch=branch,
        branch_sha=_BRANCH,
        default_branch="main",
    )


@pytest.mark.parametrize(("integrated", "expected"), [(False, False), (True, True)])
def test_archive_readiness_requires_exact_default_integration_for_stale_base(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
    integrated: bool,
    expected: bool,
) -> None:
    source, invocation_revision, current_default, archive_head, head = (
        _prepare_retained_archive_case(proof_git, integrated=integrated)
    )
    commands = _use_local_proof_git(monkeypatch, proof_git)

    parents = proof_git.git("show", "-s", "--format=%P", head).split()
    assert parents == ([current_default, archive_head] if integrated else [source])
    if integrated:
        assert proof_git.git("rev-parse", f"{head}^{{tree}}") == proof_git.git(
            "merge-tree", "--write-tree", current_default, archive_head
        )

    assert (
        effects.archive_pr_readiness_complete(
            repository=proof_git.repository,
            token="fixture",  # noqa: S106
            issue_number=322,
            change=_CHANGE,
            current_revision=invocation_revision,
        )
        is expected
    )
    if integrated:
        assert any(command[:3] == ("git", "fetch", "--quiet") for command in commands)
    assert proof_git.mutations == []


@pytest.mark.parametrize(
    ("variant", "expected_status"),
    [
        ("exact", "FRESH"),
        ("diverged", "STALE"),
        ("stale-tasks", "STALE"),
        ("truncated", "INDETERMINATE"),
        ("missing-comparison", "INDETERMINATE"),
        ("incomplete-commit", "INDETERMINATE"),
        ("missing-active-source", "INDETERMINATE"),
    ],
)
def test_archive_source_proof_is_required_before_pr_lookup(
    monkeypatch: pytest.MonkeyPatch, variant: str, expected_status: str
) -> None:
    calls: list[str] = []

    def read(_repo: str, _token: str, path: str, **_kwargs: object) -> object:
        calls.append(path)
        if path == f"compare/{_SOURCE}...{_BRANCH}":
            if variant == "missing-comparison":
                return None
            return {
                "status": "diverged" if variant == "diverged" else "ahead",
                "behind_by": 0,
                "ahead_by": 1,
                "base_commit": {"sha": _SOURCE},
            }
        if path == f"git/commits/{_SOURCE}":
            return {"tree": {"sha": _SOURCE_TREE_SHA}}
        if path == f"git/commits/{_BRANCH}":
            if variant == "incomplete-commit":
                return {}
            return {"tree": {"sha": _ARCHIVE_TREE_SHA}}
        if path == f"git/trees/{_SOURCE_TREE_SHA}?recursive=1":
            return _tree(archived=variant == "missing-active-source")
        if path == f"git/trees/{_ARCHIVE_TREE_SHA}?recursive=1":
            tree = _tree(
                archived=True,
                tasks_sha="0" * 40 if variant == "stale-tasks" else "1" * 40,
            )
            if variant == "truncated":
                tree["truncated"] = True
            return tree
        raise AssertionError(f"unexpected API path: {path}")

    monkeypatch.setattr(effects, "_github_json", read)
    status = effects.archive_branch_source_status(
        repository="owner/repo",
        token="fixture",  # noqa: S106
        change=_CHANGE,
        source_sha=_SOURCE,
        branch_sha=_BRANCH,
    )
    assert status == expected_status
    assert effects.archive_branch_matches_current_source(
        repository="owner/repo",
        token="fixture",  # noqa: S106
        change=_CHANGE,
        source_sha=_SOURCE,
        branch_sha=_BRANCH,
    ) is (expected_status == "FRESH")
    assert not any("pulls" in path for path in calls)


@pytest.mark.parametrize("status", ["STALE", "INDETERMINATE"])
def test_stale_or_unknown_branch_never_becomes_missing_archive_pr_plan(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    branch = f"agent/archive-{_CHANGE}"
    monkeypatch.setattr(bridge, "_fresh_branch_head", lambda *_args: _BRANCH)
    monkeypatch.setattr(
        bridge,
        "archive_branch_source_status",
        lambda **_kwargs: status,
    )
    monkeypatch.setattr(
        bridge,
        "_fresh_pull_requests",
        lambda *_args, **_kwargs: pytest.fail("stale source cannot reach Archive PR lookup"),
    )
    expected = "stale-branch" if status == "STALE" else "indeterminate-branch"
    assert bridge._fresh_archive_state(
        "owner/repo",
        "fixture",
        issue_number=322,
        change=_CHANGE,
        current_revision=_SOURCE,
        default_branch="main",
    ) == (expected, branch, _BRANCH)


def test_historical_task_checkpoint_does_not_authorize_new_source_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = validation.WorkProductFile(f"openspec/changes/{_CHANGE}/tasks.md", "1" * 40, "1" * 40)
    new_source = validation.WorkProductFile("src/investment_strategy/runtime.py", "2" * 40, None)
    monkeypatch.setattr(validation, "_content_sha_at", lambda *_args, **_kwargs: "1" * 40)
    monkeypatch.setattr(
        validation,
        "_content_text_at",
        lambda *_args, **_kwargs: "## 6. Verified slice\n- [x] 6.1 Completed\n",
    )

    def predicate(files: tuple[validation.WorkProductFile, ...]) -> bool:
        return validation.completed_task_bookkeeping_is_current(
            "owner/repo",
            "fixture",
            change=_CHANGE,
            revision=_SOURCE,
            files=files,
        )

    assert predicate((task,))
    assert not predicate((task, new_source))
