"""Actual retained Quality checkout witness, independent of the retired workflow."""

import os
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml


def test_quality_workflow_checks_the_exact_pull_request_head() -> None:
    workflow = Path(".github/workflows/quality.yml").read_text(encoding="utf-8")

    assert "github.event.pull_request.head.sha || github.sha }}" in workflow


@pytest.mark.parametrize("matching", [False, True])
def test_quality_proves_checkout_before_running_quality_commands(matching: bool) -> None:
    workflow = yaml.safe_load(Path(".github/workflows/quality.yml").read_text(encoding="utf-8"))
    steps = cast(list[dict[str, object]], workflow["jobs"]["quality"]["steps"])
    proof = next((step for step in steps if step.get("id") == "quality_checkout"), None)
    assert proof is not None, "Python Quality must prove its actual checkout before testing"
    checkout = next(step for step in steps if step.get("uses") == "actions/checkout@v4")
    required_steps = ["Ruff lint", "Ruff format check", "Mypy", "Run tests"]
    checks = [step for step in steps if step.get("name") in required_steps]
    assert [step.get("name") for step in checks] == required_steps
    assert steps.index(checkout) < steps.index(proof) < steps.index(checks[0])

    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()  # noqa: S603, S607
    target = actual if matching else ("0" if actual[0] != "0" else "1") + actual[1:]
    witness = subprocess.run(  # noqa: S603 - execute the checked-in workflow step locally
        ["bash", "-e", "-o", "pipefail", "-c", cast(str, proof["run"])],  # noqa: S607
        env={
            **os.environ,
            "EXPECTED_QUALITY_SHA": target,
            "GITHUB_REPOSITORY": "owner/repository",
            "GITHUB_WORKFLOW_SHA": "a" * 40,
            "GITHUB_RUN_ID": "12345",
            "GITHUB_RUN_ATTEMPT": "2",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if matching:
        assert witness.returncode == 0, witness.stderr
        assert witness.stdout.splitlines() == [
            "quality_repository=owner/repository",
            f"quality_target_sha={target}",
            f"quality_checkout_sha={actual}",
            f"quality_definition_sha={'a' * 40}",
            "quality_run_id=12345",
            "quality_run_attempt=2",
        ]
    else:
        assert witness.returncode != 0
        assert "quality_checkout_sha=" not in witness.stdout
