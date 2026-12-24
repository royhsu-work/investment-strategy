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
from investment_strategy.scheduled_agent_archive_freshness import (
    archive_owned_requirements_still_present,
    archive_tree_matches_change,
)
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


def _prepare_retained_archive_with_d0_d1_canonical_case(
    proof_git: _ProofGitRepository,
    *,
    d1_edit: str = "unrelated-canonical",
    conflicting_default_advance: bool = False,
    tampered_integration_tree: bool = False,
) -> tuple[str, str, str, str, str]:
    """Keep the retained Archive head fixed while main advances from D0 to D1."""
    branch = f"agent/archive-{_CHANGE}"
    active = f"openspec/changes/{_CHANGE}/tasks.md"
    archived = f"openspec/changes/archive/2026-11-08-{_CHANGE}/tasks.md"
    canonical = "openspec/specs/scheduled-agent-workflow/spec.md"
    active_delta = f"openspec/changes/{_CHANGE}/specs/scheduled-agent-workflow/spec.md"
    task = "- [x] Approved work\n"
    canonical_before = (
        "# Scheduled-Agent Workflow\n\n"
        "## Purpose\n\n"
        "A stable workflow purpose.\n\n"
        "## Requirements\n\n"
        "### Requirement: Archive-owned capability\n\n"
        "Baseline Archive behavior.\n\n"
        "Stable supporting line one.\n"
        "Stable supporting line two.\n"
        "Stable supporting line three.\n"
        "Supporting clause to retain.\n\n"
        "### Requirement: Unrelated capability\n\n"
        "Original unrelated behavior.\n"
    )
    canonical_archive = canonical_before.replace(
        "Baseline Archive behavior.", "Archive-authored behavior."
    )
    archived_delta = (
        f"openspec/changes/archive/2026-11-08-{_CHANGE}/specs/scheduled-agent-workflow/spec.md"
    )
    if d1_edit == "unrelated-canonical":
        canonical_d1 = canonical_before.replace(
            "Original unrelated behavior.", "Later unrelated behavior."
        )
    elif d1_edit == "changes-archive-owned-requirement":
        canonical_d1 = canonical_before.replace(
            "Supporting clause to retain.", "Changed default clause."
        )
    elif d1_edit == "removes-archive-owned-clause":
        canonical_d1 = canonical_before.replace("Supporting clause to retain.\n", "")
    elif d1_edit == "removes-archive-owned-requirement":
        canonical_d1 = canonical_before.replace(
            "### Requirement: Archive-owned capability\n\n"
            "Baseline Archive behavior.\n\n"
            "Stable supporting line one.\n"
            "Stable supporting line two.\n"
            "Stable supporting line three.\n"
            "Supporting clause to retain.\n\n",
            "",
        )
    else:
        raise AssertionError(f"unknown D1 edit: {d1_edit}")

    proof_git.git("config", "diff.renames", "false")
    source = proof_git.commit(
        {
            active: task,
            active_delta: "Approved Archive-owned capability delta.\n",
            canonical: canonical_before,
            "README.md": "source snapshot",
        },
        "Accepted source before D0 and Archive",
        (),
    )
    archive_tree_source = proof_git.commit(
        {
            archived: task,
            archived_delta: "Approved Archive-owned capability delta.\n",
            canonical: canonical_archive,
            "README.md": "source snapshot",
        },
        "Archive snapshot and canonical requirement",
        (),
    )
    archive_tree = proof_git.git("rev-parse", f"{archive_tree_source}^{{tree}}")
    archive_head = proof_git.git(
        "commit-tree", archive_tree, "-p", source, stdin="Archive approved change"
    )
    d0 = proof_git.commit(
        {"docs/d0-default.md": "D0 default content"}, "Advance default to D0", (source,)
    )
    d0_integration_tree = proof_git.git("merge-tree", "--write-tree", d0, archive_head)
    retained_head = proof_git.git(
        "commit-tree",
        d0_integration_tree,
        "-p",
        d0,
        "-p",
        archive_head,
        stdin="Retain Archive integration on D0",
    )
    if tampered_integration_tree:
        d0_tree = proof_git.git("rev-parse", f"{d0}^{{tree}}")
        retained_head = proof_git.git(
            "commit-tree",
            d0_tree,
            "-p",
            d0,
            "-p",
            archive_head,
            stdin="Tamper with retained Archive integration tree",
        )

    d1_changes: dict[str, str] = {"docs/d1-default.md": "D1 default content"}
    if conflicting_default_advance:
        d1_changes[archived] = "- [x] Conflicting D1 task bytes\n"
    else:
        d1_changes[canonical] = canonical_d1
    d1 = proof_git.commit(
        d1_changes,
        "Advance default from D0 to D1",
        (d0,),
    )
    if not conflicting_default_advance and d1_edit != "removes-archive-owned-requirement":
        # The API fixture serves blobs from this repository. Materialize the
        # clean merge's synthesized blob here before the native proof fetches it.
        proof_git.git("merge-tree", "--write-tree", d1, archive_head)
    proof_git.main = d1
    proof_git.git("update-ref", "refs/heads/main", d1)
    proof_git.install_pr(325, branch, retained_head)
    proof_git.prs[-1].update(
        title=f"Archive OpenSpec change {_CHANGE}", body="Refs #322", draft=False
    )
    cast(dict[str, object], proof_git.prs[-1]["base"])["sha"] = source
    return source, d0, d1, archive_head, retained_head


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


def test_archive_readiness_accepts_d1_canonical_edit_while_preserving_archive_requirement(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
) -> None:
    source, d0, d1, archive_head, retained_head = (
        _prepare_retained_archive_with_d0_d1_canonical_case(proof_git)
    )
    commands = _use_local_proof_git(monkeypatch, proof_git)
    branch = f"agent/archive-{_CHANGE}"
    canonical = "openspec/specs/scheduled-agent-workflow/spec.md"
    d1_projection = proof_git.git("merge-tree", "--write-tree", d1, archive_head)

    assert proof_git.git("merge-base", d0, d1) == d0
    assert proof_git.git("show", "-s", "--format=%P", retained_head).split() == [
        d0,
        archive_head,
    ]
    assert proof_git.git("rev-parse", f"{retained_head}^{{tree}}") == proof_git.git(
        "merge-tree", "--write-tree", d0, archive_head
    )
    assert "Archive-authored behavior." in proof_git.git("show", f"{d1_projection}:{canonical}")
    assert "Later unrelated behavior." in proof_git.git("show", f"{d1_projection}:{canonical}")
    assert cast(dict[str, object], proof_git.prs[-1]["head"])["sha"] == retained_head
    assert cast(dict[str, object], proof_git.prs[-1]["base"])["sha"] == source

    assert effects.archive_pr_readiness_complete(
        repository=proof_git.repository,
        token="fixture",  # noqa: S106
        issue_number=322,
        change=_CHANGE,
        current_revision=source,
    )
    assert any(command[:3] == ("git", "fetch", "--quiet") for command in commands)
    assert proof_git.git("rev-parse", f"refs/heads/{branch}") == retained_head
    assert cast(dict[str, object], proof_git.prs[-1]["head"])["sha"] == retained_head
    assert proof_git.mutations == []


@pytest.mark.parametrize(
    "d1_edit",
    ("changes-archive-owned-requirement", "removes-archive-owned-clause"),
)
def test_archive_readiness_rejects_clean_d1_change_to_archive_owned_requirement(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
    d1_edit: str,
) -> None:
    source, _d0, d1, archive_head, _retained_head = (
        _prepare_retained_archive_with_d0_d1_canonical_case(proof_git, d1_edit=d1_edit)
    )
    _use_local_proof_git(monkeypatch, proof_git)
    canonical = "openspec/specs/scheduled-agent-workflow/spec.md"
    d1_projection = proof_git.git("merge-tree", "--write-tree", d1, archive_head)
    projected_spec = proof_git.git("show", f"{d1_projection}:{canonical}")

    assert "Archive-authored behavior." in projected_spec
    if d1_edit == "changes-archive-owned-requirement":
        assert "Changed default clause." in projected_spec
    else:
        assert "Supporting clause to retain." not in projected_spec
    assert not effects.archive_pr_readiness_complete(
        repository=proof_git.repository,
        token="fixture",  # noqa: S106
        issue_number=322,
        change=_CHANGE,
        current_revision=source,
    )
    assert proof_git.mutations == []


def test_archive_readiness_rejects_d1_removing_archive_owned_requirement(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
) -> None:
    source, _d0, _d1, _archive_head, _retained_head = (
        _prepare_retained_archive_with_d0_d1_canonical_case(
            proof_git, d1_edit="removes-archive-owned-requirement"
        )
    )
    _use_local_proof_git(monkeypatch, proof_git)

    assert not effects.archive_pr_readiness_complete(
        repository=proof_git.repository,
        token="fixture",  # noqa: S106
        issue_number=322,
        change=_CHANGE,
        current_revision=source,
    )
    assert proof_git.mutations == []


def test_archive_owned_requirement_removal_is_rejected_directly() -> None:
    canonical_before = (
        "# Scheduled-Agent Workflow\n\n"
        "## Purpose\n\n"
        "A stable workflow purpose.\n\n"
        "## Requirements\n\n"
        "### Requirement: Existing behavior\n\n"
        "Existing behavior remains required.\n"
    )
    canonical_after_archive = (
        canonical_before
        + "\n### Requirement: Archive-owned behavior\n\n"
        + "The Archive-owned requirement remains present.\n"
    )
    canonical_after_default_removal = canonical_before.replace(
        "Existing behavior remains required.",
        "Existing behavior remains required with an unrelated D1 edit.",
    )

    assert archive_owned_requirements_still_present(
        canonical_before,
        canonical_after_archive,
        canonical_after_archive,
    )
    assert not archive_owned_requirements_still_present(
        canonical_before,
        canonical_after_archive,
        canonical_after_default_removal,
    )


@pytest.mark.parametrize(
    ("variant", "expected"),
    [("conflict", False), ("tampered-tree", False), ("unchanged", True)],
)
def test_archive_readiness_keeps_d0_d1_fixed_head_and_integration_guards(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
    variant: str,
    expected: bool,
) -> None:
    source, _d0, _d1, _archive_head, retained_head = (
        _prepare_retained_archive_with_d0_d1_canonical_case(
            proof_git,
            conflicting_default_advance=variant == "conflict",
            tampered_integration_tree=variant == "tampered-tree",
        )
    )
    commands = _use_local_proof_git(monkeypatch, proof_git)

    assert (
        effects.archive_pr_readiness_complete(
            repository=proof_git.repository,
            token="fixture",  # noqa: S106
            issue_number=322,
            change=_CHANGE,
            current_revision=source,
        )
        is expected
    )
    if expected:
        assert any(command[:3] == ("git", "fetch", "--quiet") for command in commands)
        assert cast(dict[str, object], proof_git.prs[-1]["head"])["sha"] == retained_head
    assert proof_git.mutations == []


@pytest.mark.parametrize("surface", ("default", "branch", "pull-request"))
def test_archive_readiness_rechecks_d0_d1_evidence_after_projection(
    monkeypatch: pytest.MonkeyPatch,
    proof_git: _ProofGitRepository,
    surface: str,
) -> None:
    source, _d0, d1, _archive_head, retained_head = (
        _prepare_retained_archive_with_d0_d1_canonical_case(proof_git)
    )
    branch = f"agent/archive-{_CHANGE}"
    _use_local_proof_git(monkeypatch, proof_git)
    read = effects._github_json
    changed = False

    def move_after_tree_read(
        repository: str,
        token: str,
        path: str,
        *,
        method: str = "GET",
        payload: Mapping[str, object] | None = None,
        allow_not_found: bool = False,
    ) -> object:
        nonlocal changed
        result = read(
            repository,
            token,
            path,
            method=method,
            payload=payload,
            allow_not_found=allow_not_found,
        )
        if not changed and path.startswith("git/trees/"):
            changed = True
            if surface == "default":
                concurrent = proof_git.commit(
                    {"docs/concurrent-default.md": "concurrent default change"},
                    "Move default during qualification",
                    (d1,),
                )
                proof_git.main = concurrent
                proof_git.git("update-ref", "refs/heads/main", concurrent)
            elif surface == "branch":
                concurrent = proof_git.commit(
                    {"docs/concurrent-branch.md": "concurrent branch change"},
                    "Move retained Archive branch",
                    (retained_head,),
                )
                proof_git.git("update-ref", f"refs/heads/{branch}", concurrent)
            else:
                proof_git.prs[-1]["title"] = "Concurrent PR identity change"
        return result

    monkeypatch.setattr(effects, "_github_json", move_after_tree_read)

    assert not effects.archive_pr_readiness_complete(
        repository=proof_git.repository,
        token="fixture",  # noqa: S106
        issue_number=322,
        change=_CHANGE,
        current_revision=source,
    )
    assert changed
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
