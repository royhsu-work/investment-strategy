"""Editing progress does not itself qualify the formal slice checkpoint."""

import pytest

from investment_strategy import scheduled_agent_validation_resource as resource


@pytest.mark.parametrize(
    ("old_markers", "new_markers", "is_completion"),
    [
        (("x", "x"), (" ", "x"), False),  # Clear.
        (("x", " "), (" ", "x"), False),  # Mixed; not a completion.
        ((" ", "x"), ("x", "x"), True),  # Re-mark the remaining criterion.
    ],
)
def test_only_reverified_positive_delta_can_close_the_scope(
    monkeypatch: pytest.MonkeyPatch,
    old_markers: tuple[str, str],
    new_markers: tuple[str, str],
    is_completion: bool,
) -> None:
    change = "reverify-progress"
    base = "a" * 40
    path = f"openspec/changes/{change}/tasks.md"
    task = resource.WorkProductFile(path, "b" * 40, base)

    def tasks(states: tuple[str, str]) -> str:
        return f"## 1. Scope\n- [{states[0]}] 1.1 First\n- [{states[1]}] 1.2 Second\n"

    monkeypatch.setattr(resource, "_content_sha_at", lambda *_, **__: base)
    monkeypatch.setattr(resource, "_content_text_at", lambda *_, **__: tasks(old_markers))
    monkeypatch.setattr(resource, "_blob_text", lambda *_, **__: tasks(new_markers))

    assert (
        resource.task_checkpoint_is_exact(
            "owner/project",
            "fixture-only",
            expected_change=change,
            base_sha=base,
            file=task,
            completed_task_ids=("1.1", "1.2"),
        )
        is is_completion
    )
