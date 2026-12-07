"""Archived #529 Reviewer frontier; the only fault is a history GET.

This is an isolated I/O replay, not a reconstruction of the native runner's
full inventory and not a reset or reenactment of the live #529 frontier.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy.scheduled_agent_checkin import checkin_title

REPO = "royhsu-work/investment-strategy"
HOST = f"https://api.github.com/repos/{REPO}"
FIXTURES = Path(__file__).with_name("fixtures")
SOURCE_FIXTURES = Path(bridge.__file__).parents[2] / "tests/fixtures"


@pytest.mark.parametrize("case", ["current", "not-bound", "same-action-accept"])
def test_current_openspec_review_does_not_require_historical_effect_inventory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: Literal["current", "not-bound", "same-action-accept"],
) -> None:
    replay = json.loads((FIXTURES / "ordinary_review_frontier.json").read_bytes())
    exact = json.loads((SOURCE_FIXTURES / "same_head_review_quality.json").read_bytes())
    timeline = replay["timeline"]
    issue = {**replay["issue"], "labels": [timeline[-1]["label"]]}
    scoped = [exact[str(row["id"])] for row in timeline if row["event"] == "commented"]
    if case == "not-bound":
        # The live label on its own does not prove the existing Lead handoff.
        timeline = timeline[:-1]
    if case == "same-action-accept":
        # Real #529 acceptance, after this Lead handoff and just before the
        # real Reviewer formal result. Do not claim prior effect settlement.
        event_row = replay["later_reviewer_accept_timeline"]
        timeline = [*timeline, event_row]
        original = exact[str(event_row["id"])]
        accepted = bridge.parse_application_decision(original["body"])
        assert accepted is not None
        assert (
            accepted.disposition,
            accepted.request_comment_id,
            accepted.role,
            accepted.action,
        ) == (
            "ACCEPTED",
            7443346801,
            "reviewer",
            "review-openspec",
        )
        scoped.append(original)
    native = bridge.parse_dispatch_result_document(json.dumps(replay["native_authorize"]))
    assert (native.disposition, native.issue_number, native.role, native.action) == (
        "AUTHORIZE",
        529,
        "reviewer",
        "review-openspec",
    )
    revision = native.default_branch_revision

    # Only the ingress envelope is synthetic. Keep it separate from the exact
    # historical native request and never submit or consume it on GitHub.
    timestamp = "2026-12-05T18:43:16Z" if case == "same-action-accept" else "2026-12-05T18:38:00Z"
    shard = {
        "number": 999,
        "title": checkin_title(date(2026, 12, 6)),
        "state": "open",
        "labels": [{"name": "runtime:checkin"}],
    }
    comment = {
        "id": 1000,
        "body": f"DISPATCH_REQUEST\nRequested-At: {timestamp}",
        "issue_url": f"{HOST}/issues/999",
        "created_at": timestamp,
        "updated_at": timestamp,
        "user": {"login": "royhsu-work"},
        "performed_via_github_app": {"slug": "chatgpt-codex-connector"},
    }
    reads: list[str] = []

    def read(req: Request, **_kwargs: object) -> bytes:
        assert req.get_method() == "GET" and req.full_url.startswith(HOST)
        parsed = urlsplit(req.full_url.removeprefix(HOST).lstrip("/"))
        route = parsed.path
        reads.append(route)
        query = parse_qs(parsed.query)
        page = int(query.get("page", ["1"])[0])
        if route == "issues/comments":
            raise OSError("historical effect inventory unavailable")
        observations = {
            "": {"full_name": REPO, "default_branch": "main"},
            "git/ref/heads/main": {"object": {"sha": revision}},
            "issues": [issue, shard],
            "issues/529": issue,
            "issues/529/comments": scoped,
            "issues/529/timeline": timeline,
            "issues/999": shard,
            "issues/999/comments": [comment],
            "issues/comments/1000": comment,
            "issues/comments/7443346801": exact["7443346801"],
            "issues/comments/7443372941": exact["7443372941"],
        }
        assert route in observations, req.full_url
        value = observations[route]
        return json.dumps([] if isinstance(value, list) and page > 1 else value).encode()

    monkeypatch.setattr(runtime, "github_read_bytes_with_retry", read)
    monkeypatch.setattr(bridge, "github_read_bytes_with_retry", read)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_WORKFLOW_SHA", revision)

    preflight = runtime.acquire_current_github_preflight(REPO, "fixture")
    before = bridge.classify_dispatch(preflight)
    assert before.selected_routing == (
        ("reviewer", "review-openspec") if case != "not-bound" else None
    )

    event = tmp_path / "event.json"
    event.write_text(json.dumps({"action": "created", "issue": shard, "comment": comment}))
    result_file = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bridge",
            "--event-path",
            str(event),
            "--revision",
            revision,
            "--github-output",
            str(tmp_path / "output"),
            "--result-payload",
            str(result_file),
        ],
    )
    assert bridge.main() == 0
    result = bridge.parse_dispatch_result_document(result_file.read_bytes())
    assert result.application_continuation is None and result.qualified_carrier is None
    if case != "current":
        assert result.disposition in {"FAIL_CLOSED", "NO_WORK"}
        assert result.issue_number is None
    else:
        assert result.disposition == "AUTHORIZE", (result, reads)
        assert (result.issue_number, result.role, result.action) == (
            native.issue_number,
            native.role,
            native.action,
        )
        assert "issues/comments" not in reads
