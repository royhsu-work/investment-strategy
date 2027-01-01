from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "agents"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _normalized(path: Path) -> str:
    return " ".join(_read(path).split())


def test_readme_is_orientation_and_names_authority_surfaces() -> None:
    readme = _normalized(ROOT / "README.md")
    for required in (
        "AGENTS.md",
        "agents/workflow.md",
        "NativeWorkWriter",
        "run_normal_wake",
    ):
        assert required in readme
    assert "role_for(Action)" not in readme
    # Current repository-relative workflow references are not historical links.
    workflow_paths = re.findall(r"`(\.github/workflows/[^`\s]+\.yml)`", readme)
    missing = [path for path in workflow_paths if not (ROOT / path).is_file()]
    assert not missing, missing


def test_shared_governance_keeps_independent_safety_boundaries() -> None:
    shared = _normalized(ROOT / "AGENTS.md")
    for required in (
        "Human authority",
        "WIP=1",
        "formal-first",
        "exact native preimage",
        "actual observed effect",
        "No write-as-probe",
        "Independent Maintenance",
        "actual canonical/history completion",
        "No legacy replay",
    ):
        assert required in shared


def test_schedule_remains_external_and_manual_is_first() -> None:
    migration = _normalized(AGENTS / "scheduled-task-migration.md")
    assert "External scheduled configuration stays separate and disabled" in migration
    assert "run_normal_wake(message, ...)" in migration
    assert (
        "Do not enable scheduled calls until actual deployed manual normal lifecycle" in migration
    )


def test_native_entry_and_workflows_have_no_legacy_normal_control_path() -> None:
    import ast
    from importlib.util import find_spec

    root = ROOT / "src/investment_strategy"
    for module in (
        "scheduled_agent_action_model",
        "scheduled_agent_runtime",
        "scheduled_agent_checkin",
        "issue_comment_bridge",
        "scheduled_agent_application_bridge",
        "scheduled_agent_carrier",
    ):
        assert find_spec("investment_strategy." + module) is None
    wake = ast.parse((root / "scheduled_agent_work_mode_wake.py").read_text())
    assert (
        sum(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "choose_current_work"
            for node in ast.walk(wake)
        )
        == 1
    )
    writer = ast.parse((root / "scheduled_agent_effects.py").read_text())
    assert (
        sum(
            isinstance(node, ast.ClassDef) and node.name == "NativeWorkWriter"
            for node in ast.walk(writer)
        )
        == 1
    )
    assert not any(
        isinstance(node, ast.Name) and node.id == "choose_current_work" for node in ast.walk(writer)
    )
    workflows = ROOT / ".github/workflows"
    assert {p.name for p in workflows.glob("*.yml")} == {
        "quality.yml",
        "openspec-validate.yml",
        "decision.yml",
        "backtest.yml",
    }
    quality = _read(workflows / "quality.yml")
    assert "persist-credentials: false" in quality
    assert "workflow_call:" not in quality
    assert "issue_comment:" not in quality


def test_repository_governance_canonical_spec_preserves_archiveable_purpose() -> None:
    spec_path = ROOT / "openspec/specs/repository-governance/spec.md"
    spec = _read(spec_path)
    assert spec.count("## Purpose") == 1
    purpose = spec.split("## Purpose", 1)[1].split("## Requirements", 1)[0].strip()
    assert purpose
