"""Source-bound release preimage vs. Archive-owned canonical applicability."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from investment_strategy import scheduled_agent_effects as effects
from tests.test_r9_historical_owner_recovery import (
    CHANGE,
    MAIN,
    REPAIR_PR,
    REPO,
    TOKEN,
    A,
    B,
)
from tests.test_r9_historical_owner_recovery_negatives import FaultyNativeStore

SPEC = "openspec/specs/scheduled-agent-workflow/spec.md"
FIXTURE = Path(__file__).parent / "fixtures/r9_canonical_source_529.json.gz"


def _oid(content: bytes) -> str:
    return hashlib.sha1(
        f"blob {len(content)}\0".encode() + content, usedforsecurity=False
    ).hexdigest()


class CanonicalDeploymentStore(FaultyNativeStore):
    """Use exact observed canonical source and Archive bytes, actual local repair canon."""

    def __init__(self, fault: str | None = None) -> None:
        super().__init__()
        source = json.loads(gzip.decompress(FIXTURE.read_bytes()))
        original = source["source_body"].encode()
        archived = original + source["archive_append"].encode()
        # Freeze the actual maintenance revision, not today’s repository
        # canonical file: a later ordinary #529 Archive must not invalidate
        # this historical test fixture or become a permanent test blocker.
        current = (
            original[: source["repair_start"]]
            + source["repair_replacement"].encode()
            + original[source["repair_end"] :]
        )
        assert _oid(current) == source["repair_oid"] == "ac233eb52118529deab871fc53a5eed3a4869bf7"
        assert _oid(original) == source["source_oid"] == "9e5fac36b0be0736fa909c3e937536fdeb60b4e9"
        assert _oid(archived) == source["archive_oid"] == "f25ece3a278eee49d7dd03f03fb9e60c29248ee7"
        assert current != original and source["archive_append"].encode() not in current
        if fault == "owned-requirement":
            # #558 added this requirement; current main must not independently
            # claim the same name/preimage, even when all other scope matches.
            current += (
                source["archive_append"]
                .encode()
                .replace(b"single nonempty complete manifest", b"single incomplete manifest", 1)
            )
        self.canonical = (original, archived, current)
        for body in self.canonical:
            oid = _oid(body)
            self.changed_reads[f"git/blobs/{oid}"] = {
                "sha": oid,
                "type": "blob",
                "size": len(body),
                "encoding": "base64",
                "content": base64.b64encode(body).decode(),
            }
        if fault == "unknown-blob":
            del self.changed_reads[f"git/blobs/{_oid(current)}"]
        if fault == "wrong-blob":
            self.changed_reads[f"git/blobs/{_oid(current)}"]["content"] = base64.b64encode(
                archived
            ).decode()
            self.changed_reads[f"git/blobs/{_oid(current)}"]["size"] = len(archived)

    def read(self, repository: str, token: str, path: str, **kwargs: Any) -> Any:
        if path.split("?", 1)[0] == f"pulls/{REPAIR_PR}/files":
            value = super().read(repository, token, path, **kwargs)
            return [*value, {"filename": SPEC, "status": "modified"}] if value else value
        return super().read(repository, token, path, **kwargs)

    def _tree(self, revision: str) -> dict[str, Any]:
        tree = super()._tree(revision)
        for row in tree["tree"]:
            if row["path"] == "openspec/specs/workflow/spec.md":
                body = self.canonical[2 if revision == MAIN else 1 if row["sha"] == "9" * 40 else 0]
                row["path"], row["sha"] = SPEC, _oid(body)
            elif row["path"].endswith("/specs/workflow/spec.md"):
                row["path"] = row["path"].replace(
                    "/specs/workflow/spec.md", "/specs/scheduled-agent-workflow/spec.md"
                )
        return tree


def test_deployed_canonical_repair_preserves_original_archive_effect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = CanonicalDeploymentStore()
    store.install(monkeypatch)
    b = store.marker(B)
    assert store.wake(b, monkeypatch, tmp_path) == 0
    assert len(store.results(B)) == 1
    assert store.selector().disposition != "AUTHORIZE"
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    assert len(store.results(A)) == len(store.results(B)) == 1
    assert [(method, path) for method, path, _ in store.writes] == [
        ("PATCH", "issues/529"),
        ("POST", "issues/529/comments"),
        ("POST", "issues/529/comments"),
    ]
    assert store.selector().selected_routing == ("reviewer", "review-archive")
    # The ordinary gate is untouched; a historical settlement is not
    # fresh Archive readiness on the new deployed main.
    assert not effects.archive_pr_readiness_complete(
        repository=REPO,
        token=TOKEN,
        issue_number=529,
        change=CHANGE,
        current_revision=MAIN,
    )


@pytest.mark.parametrize("fault", ["owned-requirement", "unknown-blob", "wrong-blob"])
def test_deployed_repair_does_not_borrow_archive_input_authority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fault: str
) -> None:
    store = CanonicalDeploymentStore(fault)
    store.install(monkeypatch)
    store.wake(store.marker(B), monkeypatch, tmp_path)
    assert store.results(B) == []
    assert store.writes == []


class NamespaceDeploymentStore(CanonicalDeploymentStore):
    def __init__(self, competing: bool) -> None:
        super().__init__()
        self.competing = competing

    def _tree(self, revision: str) -> dict[str, Any]:
        tree = super()._tree(revision)
        if revision == MAIN:
            change = CHANGE if self.competing else "unrelated-completed-change"
            tree["tree"].append(
                {
                    "path": f"openspec/changes/archive/2026-12-24-{change}/tasks.md",
                    "sha": "f" * 40,
                    "type": "blob",
                    "mode": "100644",
                }
            )
        return tree


@pytest.mark.parametrize("competing", [True, False])
def test_current_archive_namespace_is_scoped_to_original_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, competing: bool
) -> None:
    store = NamespaceDeploymentStore(competing)
    store.install(monkeypatch)
    store.wake(store.marker(B), monkeypatch, tmp_path)
    if competing:
        assert store.writes == []
        assert store.results(B) == []
    else:
        assert len(store.results(B)) == 1
