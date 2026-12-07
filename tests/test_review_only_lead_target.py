"""Exercise the existing Lead no-file validation entry at the live pre-marker head."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_validation_resource as resource
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository
from tests.test_scheduled_agent_application_materialization import proof_git as proof_git


@pytest.mark.parametrize(
    "case", ("clean-overlap", "actual-conflict", "unknown-objects", "stale-request-head")
)
def test_no_file_lead_validation_uses_the_live_head_without_normalizing(
    proof_git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case: str,
) -> None:
    overlap = "src/ordinary.py"
    original = "first = 0\n" + "# unchanged\n" * 5 + "last = 0\n"
    fork = proof_git.commit({overlap: original}, "Common base", (proof_git.base,))
    head = proof_git.commit(
        {overlap: original.replace("first = 0", "first = 1"), proof_git.path: "Current proposal"},
        "Live governed PR",
        (fork,),
    )
    default_text = (
        original.replace("first = 0", "first = 2")
        if case == "actual-conflict"
        else original.replace("last = 0", "last = 2")
    )
    default = proof_git.commit({overlap: default_text}, "Exact current default", (fork,))
    proof_git.main = default
    proof_git.git("update-ref", "refs/heads/main", default)
    proof_git.set_head(head)
    proof_git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], proof_git.prs[0]["base"])["sha"] = fork

    if case == "actual-conflict":
        with pytest.raises(subprocess.CalledProcessError) as error:
            proof_git.git("merge-tree", "--write-tree", head, default)
        assert error.value.returncode == 1
    else:
        tree = proof_git.git("merge-tree", "--write-tree", head, default)
        assert proof_git.git("show", f"{tree}:{overlap}") == default_text.replace(
            "first = 0", "first = 1"
        ).rstrip("\n")

    monkeypatch.setattr(carrier, "_github_json", proof_git.api)
    original_run = resource._run_candidate_command

    def local_fetch(
        command: tuple[str, ...], *, cwd: Path, environment: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str] | None:
        url = f"https://github.com/{proof_git.repository}.git"
        upstream = (
            tmp_path / "unavailable.git" if case == "unknown-objects" else proof_git.directory
        )
        return original_run(
            tuple(upstream.resolve().as_uri() if arg == url else arg for arg in command),
            cwd=cwd,
            environment=environment,
        )

    monkeypatch.setattr(resource, "_run_candidate_command", local_fetch)
    request = {
        **proof_git.payload(),
        "base_sha": fork if case == "stale-request-head" else head,
        "message": "Validate the existing live revision",
        "files": [],
    }

    def apply_validation() -> resource.ValidationResourceTarget:
        return materialization.apply_materialization(
            request,
            proof_git.source,
            repository=proof_git.repository,
            token="fixture-value",  # noqa: S106
            current_revision=default,
            default_branch="main",
            accepted_authorization_revision=default,
            accepted_intent=True,
        )

    try:
        if case == "clean-overlap":
            target = apply_validation()
            assert target.validation_required
            assert (target.repository, target.revision, target.pr_number, target.branch) == (
                proof_git.repository,
                head,
                324,
                proof_git.branch,
            )
        else:
            with pytest.raises(RuntimeError):
                apply_validation()
    finally:
        assert proof_git.git("rev-parse", f"refs/heads/{proof_git.branch}") == head
        assert proof_git.git("rev-parse", "refs/heads/main") == default
        assert proof_git.mutations == []
