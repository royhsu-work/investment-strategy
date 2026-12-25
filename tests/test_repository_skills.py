from __future__ import annotations

import runpy
from collections.abc import Callable
from pathlib import Path

import yaml

from investment_strategy.scheduled_agent_action_model import TRANSITIONS, Action

MAPPED_REPOSITORY_SKILLS = (
    "archive-review",
    "implementation-review",
    "implementation",
    "lifecycle-finalize",
    "merge-pr",
    "openspec-change",
    "openspec-explore",
    "openspec-review",
)

UPSTREAM_REVISION = "2826b8889e5223a9a8095d4428b60b56597e1020"
UPSTREAM_DERIVED_SKILLS = {
    "archive-review": "skills/openspec-archive-change/",
    "implementation-review": "skills/openspec-verify-change/",
    "implementation": "skills/openspec-apply-change/",
    "lifecycle-finalize": "skills/openspec-archive-change/",
    "merge-pr": "skills/openspec-archive-change/",
    "openspec-change": "skills/openspec-propose/",
    "openspec-explore": "skills/openspec-explore/",
}


def _frontmatter(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} must start with YAML frontmatter"
    _, raw, _ = text.split("---", 2)
    parsed = yaml.safe_load(raw)
    assert isinstance(parsed, dict), f"{path} frontmatter must be a mapping"
    return parsed


def _adopted_validator() -> Callable[[Path], tuple[bool, str]]:
    namespace = runpy.run_path("agents/skills/skill-creator/scripts/quick_validate.py")
    validate = namespace["validate_skill"]
    assert callable(validate)
    return validate


def test_mapped_repository_skills_have_standard_frontmatter() -> None:
    root = Path("agents/skills")
    names: list[str] = []

    for skill in MAPPED_REPOSITORY_SKILLS:
        metadata = _frontmatter(root / skill / "SKILL.md")
        name = metadata.get("name")
        description = metadata.get("description")
        assert isinstance(name, str) and name.strip(), f"{skill} requires a non-empty name"
        assert isinstance(description, str) and description.strip(), (
            f"{skill} requires a non-empty description"
        )
        assert name == skill, f"{skill} must keep stable package name metadata"
        names.append(name)

    assert len(names) == len(set(names)), "mapped repository Skill names must be unique"


def test_mapped_repository_skills_pass_adopted_quick_validation() -> None:
    root = Path("agents/skills")
    validate = _adopted_validator()

    for skill in MAPPED_REPOSITORY_SKILLS:
        valid, message = validate(root / skill)
        assert valid, f"{skill} failed adopted skill-creator validation: {message}"


def test_openspec_derived_skills_have_reconstructable_upstream_ledgers() -> None:
    root = Path("agents/skills")

    for skill, upstream_path in UPSTREAM_DERIVED_SKILLS.items():
        ledger_path = root / skill / "UPSTREAM.md"
        assert ledger_path.is_file(), f"{skill} requires Skill-local UPSTREAM.md provenance"
        ledger = ledger_path.read_text(encoding="utf-8")
        assert "Fission-AI/OpenSpec" in ledger
        assert UPSTREAM_REVISION in ledger
        assert upstream_path in ledger
        assert "Relationship:" in ledger or "## Relationship" in ledger
        assert "## Added responsibilities" in ledger or "## Current local delta" in ledger
        assert (
            "## Deleted or omitted responsibilities" in ledger or "## Current local delta" in ledger
        )
        assert "## Modified responsibilities" in ledger or "## Current local delta" in ledger
        assert "Maintenance implication" in ledger or "immutable upstream source" in ledger


def test_repository_original_openspec_review_does_not_fabricate_upstream_mapping() -> None:
    assert not Path("agents/skills/openspec-review/UPSTREAM.md").exists()


def test_standard_metadata_procedures_preserve_current_responsibility() -> None:
    root = Path("agents/skills")
    for skill in MAPPED_REPOSITORY_SKILLS:
        body = (root / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "Mapped Action:" not in body
        assert "Mapped Actions:" not in body


def test_semantic_adapter_remains_a_separate_follow_up_resource() -> None:
    root = Path("agents/skills")
    assert (root / "openspec-semantic-adapter.md").is_file()
    assert not (root / "openspec-semantic-adapter" / "SKILL.md").exists()


def test_openspec_review_exposes_ordered_independent_method() -> None:
    text = Path("agents/skills/openspec-review/SKILL.md").read_text(encoding="utf-8")

    markers = ("**DERIVE**", "**CONFORMANCE**", "**CHALLENGE**", "**TRACE**", "**DECIDE**")
    positions = [text.index(marker) for marker in markers]
    assert positions == sorted(positions)
    assert text.count("## Review method") == 1
    assert "each material acceptance predicate" in text
    assert text.index("REALIZE:") < text.index("CLOSE:") < text.index("**TRACE**")
    assert "current default/review execution" in text
    assert "exact candidate revision" in text
    assert "review-implementation" in text
    assert "OpenSpec review closes design/spec/task-level meaning" in text


def test_review_findings_use_current_gate_and_evidence() -> None:
    skill_path = Path("agents/skills/implementation-review/SKILL.md")
    body = " ".join(skill_path.read_text(encoding="utf-8").split())
    requirements = (
        "violated approved requirement or invariant",
        "evidence at the reviewed revision",
        "delivery stage or gate it blocks",
        "observable condition that would close it",
        "approved stage against its own exit criteria",
        "downstream acceptance forward to its applicable gate",
    )
    for requirement in requirements:
        assert requirement in body


def test_review_alternatives_preserve_original_closure() -> None:
    skill_path = Path("agents/skills/implementation-review/SKILL.md")
    body = " ".join(skill_path.read_text(encoding="utf-8").split())
    requirements = (
        "Distinguish the defect from any suggested implementation",
        "alternative fixes and counterevidence",
        "same closure condition",
        "new acceptance conditions",
        "independent re-review",
    )
    for requirement in requirements:
        assert requirement in body


def test_executor_independently_checks_review_findings() -> None:
    skill_path = Path("agents/skills/implementation/SKILL.md")
    body = " ".join(skill_path.read_text(encoding="utf-8").split())
    requirements = (
        "Read current exact finding",
        "Assess all relevant findings",
        "applicable approved requirement",
        "in-scope",
        "defects minimally",
        "verify the discriminating behavior",
    )
    for requirement in requirements:
        assert requirement in body


def test_executor_retains_reviewer_and_lead_boundaries() -> None:
    skill_path = Path("agents/skills/implementation/SKILL.md")
    body = " ".join(skill_path.read_text(encoding="utf-8").split())
    requirements = (
        "Assess all relevant findings",
        "fresh independent implementation review",
        "Material semantic or scope changes belong to Lead",
        "including alternatives and counterevidence",
        "expands Human authority",
        "alone determines whether their closure conditions are satisfied",
        "No mandatory separate archive refresh or replay of completed work",
    )
    for requirement in requirements:
        assert requirement in body


def test_implementation_review_result_vocabulary_matches_model() -> None:
    expected = {result.name for result in TRANSITIONS[Action.REVIEW_IMPLEMENTATION]}
    prefix = "For review-implementation, legal results are "
    for path in ("agents/roles/reviewer.md", "agents/skills/implementation-review/SKILL.md"):
        body = Path(path).read_text(encoding="utf-8")
        assert body.count(prefix) == 1
        declared = body.split(prefix, 1)[1].split(".", 1)[0]
        assert set(declared.split(", ")) == expected
