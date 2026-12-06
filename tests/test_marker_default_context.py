from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Literal, TypedDict

import pytest

from investment_strategy import scheduled_agent_formal_qualification as formal

SPEC = "openspec/specs/scheduled-agent-workflow/spec.md"
OTHER_SPEC = "openspec/specs/repository-governance/spec.md"
CHANGE = "exact-scope"
ACTIVE = f"openspec/changes/{CHANGE}/"
DELTA = ACTIVE + "specs/scheduled-agent-workflow/spec.md"
TASK = ACTIVE + "tasks.md"
WORKFLOW = ".github/workflows/quality.yml"
RULE = (
    b"### Requirement: Entitled saves share exact Git proof without sharing effect authority\n\n"
    b"Only the known full marker rule SHALL apply.\n\n"
    b"#### Scenario: This is the full known scenario\n\n"
    b"- GIVEN exact evidence\n- WHEN proven\n- THEN allow qualification\n"
)
BODY = (
    b"### Requirement: Prior normative behavior survives\n\n"
    b"The prior body SHALL be preserved.\n\n"
    b"#### Scenario: The complete scenario survives\n\n"
    b"- GIVEN original evidence\n- WHEN verified\n- THEN qualify original behavior\n"
)
BASE = b"# Workflow Specification\n\n## Purpose\n\nThe whole purpose.\n\n## Requirements\n\n" + BODY
ADDED = (
    b"### Requirement: Approved delta\n\n"
    b"The approved delta SHALL be archived exactly.\n\n"
    b"#### Scenario: Successful archive\n\n"
    b"- GIVEN independent approval\n- WHEN archived\n- THEN preserve other bodies\n"
)
TASKS = b"## 1. Approved scope\n\n- [ ] 1.1 First criterion\n- [ ] 1.2 Second criterion\n"


class Inputs(TypedDict):
    historical_default: formal.MarkerContextTree
    actual_default: formal.MarkerContextTree
    reviewed: formal.MarkerContextTree
    head: formal.MarkerContextTree
    normalized: formal.MarkerContextTree


def _native_snapshot(base: Path, name: str, paths: dict[str, bytes]) -> formal.MarkerContextTree:
    checkout = base / name
    checkout.mkdir()

    executable = shutil.which("git")
    assert executable is not None

    def git(*command: str) -> str:
        return subprocess.check_output(  # noqa: S603 - fixed executable, temporary local repo
            (executable, *command), cwd=checkout, text=True
        ).strip()

    git("init", "-q")
    for relative, data in paths.items():
        target = checkout / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
    git("add", "-f", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", name)
    tree = git("rev-parse", "HEAD^{tree}")
    entries = {}
    for line in git("ls-tree", "-r", tree).splitlines():
        identity, path = line.split("\t", 1)
        mode, kind, sha = identity.split()
        entries[path] = (mode, kind, sha)
    return formal.MarkerContextTree(git("rev-parse", "HEAD"), tree, entries, paths)


@pytest.fixture
def evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Inputs:
    monkeypatch.setattr(formal, "_MARKER_REQUIREMENT_SHA256", hashlib.sha256(RULE).hexdigest())
    main = {SPEC: BASE, OTHER_SPEC: BASE, WORKFLOW: b"trusted workflow\n"}
    proposal = {
        ACTIVE + "proposal.md": b"approved proposal\n",
        ACTIVE + "design.md": b"approved design\n",
        ACTIVE + "traceability.md": b"approved traceability\n",
        TASK: TASKS,
        DELTA: b"## ADDED Requirements\n\n" + ADDED + b"\n" + BODY,
    }
    effective = {**main, SPEC: BASE + b"\n" + RULE, "src/implementation.py": b"release code\n"}
    return Inputs(
        historical_default=_native_snapshot(tmp_path, "A", main),
        actual_default=_native_snapshot(tmp_path, "D", effective),
        reviewed=_native_snapshot(tmp_path, "S", {**main, **proposal}),
        head=_native_snapshot(
            tmp_path, "H", {**main, **proposal, "src/implementation.py": b"authored\n"}
        ),
        normalized=_native_snapshot(tmp_path, "N", {**effective, **proposal}),
    )


def _applies(evidence: Inputs, *, ancestry: bool = True) -> bool:
    return formal.marker_default_context_applies(
        change=CHANGE,
        approved_scope=("1.1", "1.2"),
        historical_default_is_ancestor=ancestry,
        **evidence,
    )


def test_proves_only_the_marker_context_and_projects_exact_approved_archive(
    evidence: Inputs,
) -> None:
    assert _applies(evidence)
    projected = formal.project_marker_archive(evidence["normalized"], change=CHANGE)
    assert projected == {SPEC: BASE + b"\n" + RULE + b"\n" + ADDED, OTHER_SPEC: BASE}
    assert not _applies(evidence, ancestry=False)


@pytest.mark.parametrize(
    ("revision", "path", "replacement"),
    [
        (
            "actual_default",
            SPEC,
            BASE.replace(b"The whole purpose.", b"Different purpose.") + b"\n" + RULE,
        ),
        (
            "actual_default",
            SPEC,
            BASE + b"\n" + RULE.replace(b"only", b"all").replace(b"Only", b"All"),
        ),
        ("actual_default", SPEC, BASE + b"\n" + RULE + b"\n" + ADDED),
        ("actual_default", OTHER_SPEC, BASE.replace(b"prior body", b"prior scope")),
        ("actual_default", WORKFLOW, b"changed workflow\n"),
        ("normalized", TASK, TASKS.replace(b"[ ] 1.2", b"[x] 1.2")),
        ("normalized", ACTIVE + "traceability.md", b"changed traceability\n"),
        ("head", TASK, TASKS.replace(b"Second criterion", b"Different criterion")),
    ],
)
def test_rejects_exact_native_snapshots_with_drift(
    evidence: Inputs,
    tmp_path: Path,
    revision: Literal["actual_default", "head", "normalized"],
    path: str,
    replacement: bytes,
) -> None:
    snapshots = evidence.copy()
    original = snapshots[revision]
    snapshots[revision] = _native_snapshot(
        tmp_path, "altered", {**original.bodies, path: replacement}
    )
    assert not formal.marker_default_context_applies(
        change=CHANGE,
        approved_scope=("1.1", "1.2"),
        historical_default_is_ancestor=True,
        **snapshots,
    )


def test_incomplete_tree_and_unbound_bytes_are_not_evidence(evidence: Inputs) -> None:
    d = evidence["actual_default"]
    evidence["actual_default"] = replace(
        d, entries={path: value for path, value in d.entries.items() if path != WORKFLOW}
    )
    assert not _applies(evidence)
    evidence["actual_default"] = replace(d, bodies={SPEC: BASE, OTHER_SPEC: BASE})
    assert not _applies(evidence)


@pytest.mark.parametrize(
    "bad_delta",
    [
        b"## ADDED Requirements\n\n" + BODY.replace(b"prior body", b"prior behavior"),
        b"## MODIFIED Requirements\n\n" + RULE,
        b"## REMOVED Requirements\n\n" + BODY,
        b"## ADDED Requirements\n\n" + ADDED + b"\n## Unexpected\n\nOut of scope.\n",
    ],
)
def test_archive_uses_complete_approved_bodies_and_rejects_unsupported_or_conflicting_delta(
    tmp_path: Path, evidence: Inputs, bad_delta: bytes
) -> None:
    n = evidence["normalized"]
    changed = _native_snapshot(tmp_path, "archive-drift", {**n.bodies, DELTA: bad_delta})
    assert formal.project_marker_archive(changed, change=CHANGE) is None
