from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Literal, TypedDict

import pytest

from investment_strategy import issue_comment_bridge as bridge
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


def _synthetic_rule(title: bytes, subject: bytes) -> bytes:
    return b"### Requirement: " + title + b"\n\nThe " + subject + b" SHALL stay exact.\n"


@pytest.mark.parametrize(
    ("basis", "change", "expected"),
    [
        ("original", "none", True),
        ("marker", "none", True),
        ("superseded", "none", True),
        ("already-current", "none", True),
        ("superseded", "legacy-only", False),
        ("superseded", "retain-old-and-new", False),
        ("original", "fresh-rule-drift", False),
        ("original", "marker-rule-drift", False),
        ("original", "unrelated-body-drift", False),
        ("original", "protected-workflow-drift", False),
        ("original", "approved-task-drift", False),
        ("original", "archive-modifies-fresh-rule", False),
        ("original", "unrelated-canonical-drift", False),
        ("corrupt-legacy", "none", False),
        ("corrupt-fresh", "none", False),
    ],
)
def test_fresh_marker_only_reuses_review_under_exact_current_rule(
    evidence: Inputs,
    basis: str,
    change: str,
    expected: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = _synthetic_rule(
        b"Ungranted normalized marker plan recovery preserves the accepted effect", b"old rule"
    )
    fresh = _synthetic_rule(
        b"Authorized completion marking recovers through current PR delivery", b"current rule"
    )
    monkeypatch.setattr(
        formal, "_MARKER_RECOVERY_SHA256", hashlib.sha256(legacy.rstrip(b"\n")).hexdigest()
    )
    monkeypatch.setattr(
        formal, "_FRESH_MARKER_REQUIREMENT_SHA256", hashlib.sha256(fresh.rstrip(b"\n")).hexdigest()
    )
    history = BASE
    if basis != "original":
        history += b"\n" + RULE
    if basis in ("superseded", "corrupt-legacy"):
        history += b"\n" + (legacy if basis == "superseded" else legacy.replace(b"old", b"stale"))
    if basis in ("already-current", "corrupt-fresh"):
        history += b"\n" + (
            fresh if basis == "already-current" else fresh.replace(b"current rule", b"weaker rule")
        )
    current = BASE + b"\n" + RULE + b"\n" + fresh
    if change == "legacy-only":
        current = BASE + b"\n" + RULE + b"\n" + legacy
    elif change == "retain-old-and-new":
        current += b"\n" + legacy
    elif change == "fresh-rule-drift":
        current = current.replace(b"current rule SHALL", b"current rule MAY")
    elif change == "marker-rule-drift":
        current = current.replace(b"Only the known", b"Only the proposed")
    elif change == "unrelated-body-drift":
        current = current.replace(b"The prior body", b"The subsequent body")
    history_keys: tuple[Literal["historical_default", "reviewed", "head"], ...] = (
        "historical_default",
        "reviewed",
        "head",
    )
    for key in history_keys:
        evidence[key] = _native_snapshot(
            tmp_path, f"revision-{key}", {**evidence[key].bodies, SPEC: history}
        )

    actual = {**evidence["actual_default"].bodies, SPEC: current}
    normalized = {**evidence["normalized"].bodies, SPEC: current}
    if change == "protected-workflow-drift":
        actual[WORKFLOW] = normalized[WORKFLOW] = b"modified Quality\n"
    elif change == "unrelated-canonical-drift":
        actual[OTHER_SPEC] = normalized[OTHER_SPEC] = BASE + b"\n" + ADDED
    elif change == "approved-task-drift":
        normalized[TASK] = TASKS.replace(b"Second criterion", b"Weakened criterion")
    elif change == "archive-modifies-fresh-rule":
        normalized[DELTA] = b"## MODIFIED Requirements\n\n" + fresh.replace(
            b"current rule", b"weaker rule"
        )
        active_keys: tuple[Literal["reviewed", "head"], ...] = ("reviewed", "head")
        for key in active_keys:
            evidence[key] = _native_snapshot(
                tmp_path,
                f"archive-{key}",
                {**evidence[key].bodies, DELTA: normalized[DELTA]},
            )
    evidence["actual_default"] = _native_snapshot(tmp_path, "fresh-default", actual)
    evidence["normalized"] = _native_snapshot(tmp_path, "fresh-normalized", normalized)

    def qualifies(*, fresh: bool, legacy: bool = False) -> bool:
        return formal.marker_default_context_applies(
            change=CHANGE,
            approved_scope=("1.1", "1.2"),
            historical_default_is_ancestor=True,
            fresh_marker_correction=fresh,
            allow_marker_recovery=legacy,
            **evidence,
        )

    assert qualifies(fresh=True) is expected
    assert not qualifies(fresh=True, legacy=True)
    assert not qualifies(fresh=False)

    historical = evidence["historical_default"]
    live = evidence["actual_default"]

    def read_content(repo: str, token: str, *, path: str, revision: str) -> str:
        assert repo == "fixture/repo" and token
        snapshot = historical if revision == historical.revision else live
        return snapshot.bodies[path].decode()

    changed = frozenset(
        path
        for path in historical.bodies.keys() | live.bodies.keys()
        if historical.bodies.get(path) != live.bodies.get(path)
    )
    monkeypatch.setattr(bridge, "_content_text_at", read_content)
    monkeypatch.setattr(bridge, "_ancestor_comparison_paths", lambda *_a, **_k: changed)

    # The successor review uses the same canonical predicate; active-scope
    # changes above are separately rejected by the full write-context check.
    reviewed_paths = bridge._marker_governed_paths_preserved(
        "fixture/repo",
        "local-only",
        before=historical.revision,
        after=live.revision,
        fresh_marker_correction=True,
    )
    assert reviewed_paths is (
        expected or change in {"approved-task-drift", "archive-modifies-fresh-rule"}
    )


def test_amended_repository_spec_cannot_use_the_historical_marker_exception() -> None:
    """Current review may not turn changed canonical meaning into old marker scope."""
    spec = (Path(__file__).resolve().parents[1] / SPEC).read_bytes()
    sections = formal._canonical_sections(spec)
    assert sections is not None
    purpose, bodies = sections
    before_marker_correction = {
        name: body for name, body in bodies.items() if name != formal._FRESH_MARKER_REQUIREMENT
    }

    # The amended body must not qualify as the exact archived #544/#547 rule,
    # even if the review side matches every other body or the same current bytes.
    assert not formal._exact_fresh_marker_correction_context(
        (purpose, before_marker_correction), sections
    )
    assert not formal._exact_fresh_marker_correction_context(sections, sections)
