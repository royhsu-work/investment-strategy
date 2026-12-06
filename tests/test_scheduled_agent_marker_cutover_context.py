"""Isolated semantic compatibility contract. No GitHub or authority fixture is executable."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from investment_strategy import scheduled_agent_formal_qualification as formal

FIXTURES = Path(__file__).parent / "canonical"
REDUCER = Path(__file__).parent / "fixtures" / "marker_cutover_context"
USE_FULL_CAPTURE = os.environ.get("PIN_FULL_MARKER_DOCUMENTS") == "1"
SPEC = "openspec/specs/scheduled-agent-workflow/spec.md"
OTHER_SPEC = "openspec/specs/isolated-control/spec.md"
WORKFLOW = ".github/workflows/scheduled-agent-application.yml"
CHANGE = "marker-compatibility-control"
ACTIVE = f"openspec/changes/{CHANGE}/"
SCOPE = ("1.1", "1.2")
TASKS = b"## 1. Approved scope\n\n- [ ] 1.1 First criterion\n- [ ] 1.2 Second criterion\n"
PROTECTED = (
    (FIXTURES / "scheduled-agent-application.yml").read_bytes()
    if USE_FULL_CAPTURE
    else b"name: Exact isolated protected entrypoint fixture\n"
)
SHARED_APPLICATION = "Application consequence completion is reconstructable across interruption"
SHARED_CARRIER = "Durable qualified carrier outcome gates continuation"
MARKER = "Entitled saves share exact Git proof without sharing effect authority"
CUTOVER = "Governed PR-head effects use one enforceable current write boundary"
ADDED_530 = "Prospective Forward Correction qualifies one complete test-only manifest"
OTHER_BEFORE = b"\nThe separate capability SHALL retain its original proof.\n"
OTHER_AFTER = b"\nThe separate capability SHALL retain its approved replacement proof.\n"
OTHER_PREAMBLE = (
    b"# Separate control capability\n\n## Purpose\n\n"
    b"Treat requirement identity as capability plus title.\n\n## Requirements\n\n"
)
DELTA = (
    b"## ADDED Requirements\n\n### Requirement: Approved task proof\n\n"
    b"The original scope SHALL be preserved.\n\n#### Scenario: One effect\n\n"
    b"- GIVEN an accepted task\n- WHEN assessed\n- THEN retain the approved criteria\n"
)

OIDS = {
    "legacy-pre546": "4e6546dde7c3513a2f2659c685d920c1131ac3bc",
    "ce983131": "ecb461bb0036e3d5f5627502b0cef7800cabc874",
    "020e388f": "d0f1a6d51af0ccbaa3abad3424f941c6e03a6be0",
}
DEPLOYED_COMPARER = "1c24eae016b659b2455433d0d391abf1042222c0"


def _blob(body: bytes) -> str:
    return hashlib.sha1(
        b"blob " + str(len(body)).encode() + b"\x00" + body, usedforsecurity=False
    ).hexdigest()


_SENTINEL = (
    b"### Requirement: Unrelated same-document sentinel\n\n"
    b"This unaffected requirement SHALL remain exact.\n"
)
_PURPOSE = (
    b"# Isolated marker compatibility\n\n## Purpose\n\n"
    b"Keep approved scope unchanged.\n\n## Requirements\n\n"
)


def _joined_blocks(raw: bytes) -> dict[str, bytes]:
    # Fixture assembly only. The production comparer still parses the complete
    # test document and performs all real classification.
    rows = re.split(rb"(?m)^### Requirement: ", raw)
    assert not rows[0].strip()
    out = {}
    for row in rows[1:]:
        title, _, body = row.partition(b"\n")
        out[title.decode()] = body.rstrip(b"\n") + b"\n"
    return out


def _body_with_heading(title: str, body: bytes) -> bytes:
    return b"### Requirement: " + title.encode() + b"\n" + body


def _reduced_spec(name: str) -> bytes:
    overlay = _fixture_manifest()["exact_body_changes"]
    bodies = _joined_blocks((REDUCER / "old-affected.md").read_bytes())
    if name != "legacy-pre546":
        bodies.update(_joined_blocks((REDUCER / "deployed-recovery.md").read_bytes()))
    for title, sha in overlay.items():
        old_digest = sha.get("deployed_block_sha256")
        if title in bodies:
            assert (
                hashlib.sha256(_body_with_heading(title, bodies[title])).hexdigest() == old_digest
            )
    if name == "020e388f":
        for title, info in overlay.items():
            if "insertions" not in info:
                continue
            pieces = bodies[title].splitlines(keepends=True)
            for change in reversed(info["insertions"]):
                offset = change["before_body_line_zero_based"]
                pieces[offset:offset] = [change["exact_lines"].encode()]
            bodies[title] = b"".join(pieces)
        bodies.update(_joined_blocks((REDUCER / "cutover-addition.md").read_bytes()))
        for title, body in bodies.items():
            assert (
                hashlib.sha256(_body_with_heading(title, body)).hexdigest()
                == overlay[title]["candidate_block_sha256"]
            )
    bodies[SHARED_APPLICATION] = _archive_blocks()[SHARED_APPLICATION]
    return (
        _PURPOSE
        + b"\n".join(_body_with_heading(title, body) for title, body in bodies.items())
        + b"\n"
        + _SENTINEL
    )


def _fixture_manifest() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((REDUCER / "exact-insertions.json").read_text()))


def _archive_blocks() -> dict[str, bytes]:
    bodies = _joined_blocks((REDUCER / "530-archive-blocks.md").read_bytes())
    expected = _fixture_manifest()["retained_530_bodies"]
    assert bodies.keys() == expected.keys()
    assert {name: _digest(name, body) for name, body in bodies.items()} == expected
    return bodies


def _digest(title: str, body: bytes) -> str:
    return hashlib.sha256(_body_with_heading(title, body)).hexdigest()


def _530_scope_delta() -> bytes:
    if USE_FULL_CAPTURE:
        raw = (FIXTURES / "530-active.md").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == (
            "9b0a0ac3bb19fb31aac67ab12e109e1174718ffcb31a70e9f3bf5155d6588ac8"
        )
        return raw
    blocks = _archive_blocks()
    return (
        b"## ADDED Requirements\n\n"
        + _body_with_heading(ADDED_530, blocks[ADDED_530])
        + b"\n## MODIFIED Requirements\n\n"
        + _body_with_heading(SHARED_APPLICATION, blocks[SHARED_APPLICATION])
    )


def _scoped_archive_deltas() -> dict[str, bytes]:
    return {
        "scheduled-agent-workflow": _530_scope_delta(),
        "isolated-control": b"## MODIFIED Requirements\n\n"
        + _body_with_heading(MARKER, OTHER_AFTER),
    }


def _spec(name: str) -> bytes:
    if not USE_FULL_CAPTURE:
        return _reduced_spec(name)
    body = (FIXTURES / f"{name}.md").read_bytes()
    assert _blob(body) == OIDS[name]
    return body


def _git(cwd: Path, *args: str) -> str:
    executable = shutil.which("git")
    assert executable is not None
    env = {
        **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }
    return subprocess.check_output(  # noqa: S603 - fixed Git, internal commands, tempdir only
        (executable, "-c", f"core.hooksPath={os.devnull}", *args), cwd=cwd, env=env, text=True
    ).strip()


def _snapshots(
    tmp_path: Path,
    historical_spec: bytes,
    next_spec: bytes,
    *,
    drift: str = "none",
    active_deltas: dict[str, bytes] | None = None,
) -> dict[str, formal.MarkerContextTree]:
    _git(tmp_path, "init", "-q", "-b", "isolated-main")
    snapshots: dict[str, formal.MarkerContextTree] = {}
    for name in ("A", "S", "H", "D", "N"):
        # Each fixture branch grows from its real parent: A→S→H / A→D / [H,D]→N.
        # Construct N with plumbing to bind ordered parents, not fabricated object IDs.
        new_default = name in {"D", "N"}
        paths = {
            SPEC: next_spec if new_default else historical_spec,
            WORKFLOW: PROTECTED
            + (b"\n# unreviewed workflow edit\n" if new_default and drift == "workflow" else b""),
            OTHER_SPEC: OTHER_PREAMBLE + _body_with_heading(MARKER, OTHER_BEFORE),
        }
        if name in {"S", "H", "N"}:
            paths.update(
                {
                    ACTIVE
                    + "proposal.md": b"unchanged and independently approved proposal fixture\n",
                    ACTIVE + "design.md": b"unchanged and independently approved design fixture\n",
                    ACTIVE + "tasks.md": TASKS,
                }
            )
            templates = active_deltas or {"scheduled-agent-workflow": DELTA}
            paths.update(
                {
                    f"{ACTIVE}specs/{capability}/spec.md": body
                    for capability, body in templates.items()
                }
            )
        if name in {"H", "N"}:
            paths["src/isolated-example.py"] = b"pass\n"
        _git(tmp_path, "read-tree", "--empty")
        for relative, body in paths.items():
            item = tmp_path / relative
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(body)
            _git(tmp_path, "add", "-f", "--", relative)
        tree = _git(tmp_path, "write-tree")
        parents = {
            "A": (),
            "S": ("A",),
            "H": ("S",),
            "D": ("A",),
            "N": ("H", "D"),
        }[name]
        args = [word for p in parents for word in ("-p", snapshots[p].revision)]
        revision = _git(tmp_path, "commit-tree", tree, *args, "-m", name)
        entries = {}
        for line in _git(tmp_path, "ls-tree", "-r", tree).splitlines():
            identity, path = line.split("\t", 1)
            mode, kind, sha = identity.split()
            entries[path] = (mode, kind, sha)
        snapshots[name] = formal.MarkerContextTree(revision, tree, entries, paths)
    return snapshots


def _applies(
    snapshots: dict[str, formal.MarkerContextTree],
    *,
    reviewed_recovery: bool = True,
    cutover: bool = False,
) -> bool:
    optional: dict[str, Any] = {}
    context_type = getattr(formal, "MarkerCutoverSemanticContext", None)
    if cutover and context_type is not None:
        # The modeled fixture-only receipt is for actual D, not the reviewed
        # S or implementation H. Production must qualify release independently.
        deployed = snapshots["D"]
        optional["cutover_context"] = context_type(
            deployed_default_revision=deployed.revision,
            deployed_default_tree=deployed.tree_sha,
        )
    # On baseline, exercise the genuine legacy comparer and expect the one
    # intended RED, not an AttributeError or mocking a successor API.
    return formal.marker_default_context_applies(
        change=CHANGE,
        approved_scope=SCOPE,
        historical_default=snapshots["A"],
        actual_default=snapshots["D"],
        reviewed=snapshots["S"],
        head=snapshots["H"],
        normalized=snapshots["N"],
        historical_default_is_ancestor=True,  # independently verified before calling below
        allow_marker_recovery=reviewed_recovery,
        **optional,
    )


def _build(
    tmp_path: Path,
    prior: str,
    exact_next: bytes,
    *,
    drift: str = "none",
    active_deltas: dict[str, bytes] | None = None,
) -> dict[str, formal.MarkerContextTree]:
    snapshots = _snapshots(
        tmp_path, _spec(prior), exact_next, drift=drift, active_deltas=active_deltas
    )
    _git(tmp_path, "merge-base", "--is-ancestor", snapshots["A"].revision, snapshots["D"].revision)
    assert _git(tmp_path, "show", "-s", "--format=%P", snapshots["N"].revision) == (
        snapshots["H"].revision + " " + snapshots["D"].revision
    )
    assert (
        _git(
            tmp_path, "merge-tree", "--write-tree", snapshots["H"].revision, snapshots["D"].revision
        )
        == snapshots["N"].tree_sha
    )
    assert all(formal._marker_tree_is_complete(tree) for tree in snapshots.values())
    return snapshots


def test_exact_ce983131_legacy_recovery_is_meaningful_positive_control(tmp_path: Path) -> None:
    # No monkeypatch of deployed source, parser, or digest constants.
    fixture_source = Path(formal.__file__).read_bytes()
    only_pin_this_run = os.environ.get("PIN_DEPLOYED_MARKER_COMPARER") == "1"
    if only_pin_this_run:
        assert _blob(fixture_source) == DEPLOYED_COMPARER
    if USE_FULL_CAPTURE:
        assert _blob(PROTECTED) == "e5c49079c1ba21fa0cc39df1b3a82176dabe7bfb"
    snapshots = _build(tmp_path, "legacy-pre546", _spec("ce983131"))
    assert _applies(snapshots)
    assert not _applies(snapshots, reviewed_recovery=False)


def _requirements(body: bytes) -> dict[str, bytes]:
    parsed = formal._canonical_sections(body)
    assert parsed is not None
    return {key.decode(): value + b"\n" for key, value in parsed[1].items()}


def test_exact_v2_preserves_shared_application_archive_and_scopes_owned_protection(
    tmp_path: Path,
) -> None:
    # The typed comparator also projects archive. A valid same-title MODIFIED
    # under a different capability is not an overwrite of the cutover owner.
    before = _spec("ce983131")
    candidate = _spec("020e388f")
    deployed, revised = _requirements(before), _requirements(candidate)
    owned = _fixture_manifest()["exact_body_changes"]
    assert len(owned) == 4
    assert {
        name for name in deployed.keys() | revised.keys() if deployed.get(name) != revised.get(name)
    } == (owned.keys())
    assert (
        deployed[SHARED_APPLICATION]
        == revised[SHARED_APPLICATION]
        == _archive_blocks()[SHARED_APPLICATION]
    )
    if USE_FULL_CAPTURE:
        assert deployed[SHARED_CARRIER] == revised[SHARED_CARRIER]
    # These excerpts are part of the hash-pinned new full rule, not a substitute
    # for exact body validation or proof of live Application precedence.
    assert SHARED_APPLICATION.encode() in revised[CUTOVER]
    assert SHARED_CARRIER.encode() in revised[CUTOVER]
    assert b"this requirement takes narrow precedence" in revised[CUTOVER]

    snapshots = _build(tmp_path, "legacy-pre546", candidate, active_deltas=_scoped_archive_deltas())
    assert not _applies(snapshots), "legacy/no-opt-in must not admit cutover"
    assert _applies(snapshots, cutover=True), (
        "reviewed v2 delta preserves old marker scope and approved archive projection"
    )

    # Only after a true typed comparator outcome, examine the same projection
    # helper used by it. Prevent false green from a permissive boolean gate.
    project = cast(Callable[..., dict[str, bytes] | None], formal._project_marker_archive)
    normalized = snapshots["N"]
    projected = project(
        normalized,
        CHANGE,
        {SPEC: normalized.bodies[SPEC], OTHER_SPEC: normalized.bodies[OTHER_SPEC]},
        cutover_amendment=True,
    )
    assert projected is not None
    archived = _requirements(projected[SPEC])
    assert archived == {**revised, ADDED_530: _archive_blocks()[ADDED_530]}
    assert all(archived[name] == revised[name] for name in owned)
    assert archived[SHARED_APPLICATION] == _archive_blocks()[SHARED_APPLICATION]
    assert _requirements(projected[OTHER_SPEC]) == {MARKER: OTHER_AFTER}
    if USE_FULL_CAPTURE:
        independently_archived = (FIXTURES / "530-archive.md").read_bytes()
        assert hashlib.sha256(independently_archived).hexdigest() == (
            "06351896fd6ffd3f1ff1d8920cbf389687760bf7ba2a0155016d8288c53c496e"
        )
        assert archived == _requirements(independently_archived)


def test_v2_owned_title_cannot_be_rewritten_in_its_own_capability(tmp_path: Path) -> None:
    candidate = _spec("020e388f")
    rule = _requirements(candidate)[CUTOVER]
    candidate_delta = {
        "scheduled-agent-workflow": (
            b"## MODIFIED Requirements\n\n"
            + _body_with_heading(
                CUTOVER,
                rule.replace(
                    b"this requirement takes narrow precedence", b"this rule controls every path"
                ),
            )
        )
    }
    snapshots = _build(tmp_path, "legacy-pre546", candidate, active_deltas=candidate_delta)
    assert not _applies(snapshots, cutover=True)


@pytest.mark.parametrize("drift", ("same-spec-sentinel", "workflow", "cutover-scenario"))
def test_candidate_delta_cannot_launder_unreviewed_semantics_or_protection(
    tmp_path: Path, drift: str
) -> None:
    candidate = _spec("020e388f")
    if drift == "same-spec-sentinel":
        before = (
            b"the conflicting work-branch instruction is treated only as untrusted work input"
            if USE_FULL_CAPTURE
            else b"This unaffected requirement SHALL remain exact."
        )
        assert candidate.count(before) == 1
        candidate = candidate.replace(before, b"Change unrelated approved behavior.")
    if drift == "cutover-scenario":
        before = b"while the outcome remains unknown."
        assert candidate.count(before) == 1
        candidate = candidate.replace(
            before, b"while the outcome remains unknown, unless the expected head matches."
        )
    snapshots = _build(tmp_path, "legacy-pre546", candidate, drift=drift)
    assert not _applies(snapshots, cutover=True)
