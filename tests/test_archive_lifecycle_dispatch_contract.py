"""Read-only #552 production Runtime end-to-end selection with a fake HTTP transport."""

import base64
import json
from collections.abc import Sequence
from datetime import date
from io import BytesIO
from pathlib import Path
from shutil import which
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import Request

from investment_strategy import issue_comment_bridge as bridge
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy.scheduled_agent_checkin import checkin_title
from investment_strategy.workflow_dispatch import Routing, WorkflowDependencies, classify_dispatch

REPO = "royhsu-work/investment-strategy"
ROOT = f"https://api.github.com/repos/{REPO}"
OFFLINE = "offline-fixture"
PARENT = "decouple-normal-dispatch-from-daily-runtime"
CHILD = "verify-complete-test-only-forward-correction"
ARCHIVE_BRANCH = f"agent/archive-{CHILD}"
OWNER = {"login": "royhsu-work"}
BOT = {"login": "github-actions[bot]"}
BOT_APP = {"slug": "github-actions"}
TIMES = [f"2026-12-07T12:{i:02d}:00Z" for i in range(8)]
# The connector provides the actual command ID/text/author, but not required
# raw GitHub provenance, issue_url or timestamps. These are fixture metadata.
BLOCKER = {
    "id": 7401440421,
    "body": "Blocked by: #529",
    "user": OWNER,
    "author_association": "OWNER",
    "performed_via_github_app": None,
    "issue_url": ROOT + "/issues/525",
    "created_at": TIMES[1],
    "updated_at": TIMES[1],
}


def journal(i: int, body: str, t: int, trusted: bool = True) -> dict[str, object]:
    return {
        "id": i,
        "body": body,
        "created_at": TIMES[t],
        "updated_at": TIMES[t],
        "user": BOT,
        "performed_via_github_app": BOT_APP if trusted else {"slug": "chatgpt-codex-connector"},
    }


def event(i: int, kind: str, t: int, label: str | None = None) -> dict[str, object]:
    return {
        "id": i,
        "event": kind,
        "created_at": TIMES[t],
        **({} if label is None else {"label": {"name": label}}),
    }


def issue(i: int, change: str, state: str, names: Sequence[str]) -> dict[str, object]:
    return {
        "number": i,
        "body": f"Change: {change}\n",
        "state": state,
        "created_at": TIMES[0],
        "closed_at": TIMES[7] if state == "closed" else None,
        "labels": [{"name": n} for n in names],
    }


def review_525(revision: str) -> dict[str, object]:
    return journal(
        5251,
        f"REVIEW_RESULT\nWorkflow: #525\nChange: {PARENT}\n"
        "Role: reviewer\nAction: review-openspec\n"
        f"Result: PASS\nRevision: {revision}\nDefault-Branch-Revision: {revision}\n"
        f"Application-Correlation: application:5250:525:{PARENT}:"
        f"reviewer:review-openspec:pass:{revision}\n"
        "Repository-derived successor: Executor / implement-change\n"
        "Evidence: stable dependent fixture",
        2,
    )


def test_final_archive_completion_is_the_authoritative_dependency_boundary() -> None:
    with TemporaryDirectory(prefix="audit-496-next-dispatch-git-") as tmp:
        git_path = which("git")
        assert git_path is not None

        def raw_git(*args: str) -> bytes:
            # All arguments address fixture-generated revisions or files in this temp repo.
            return check_output([git_path, "-C", tmp, *args])  # noqa: S603

        def git(*args: str) -> str:
            return raw_git(*args).decode().strip()

        git("init", "-q", "-b", "main")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        git("config", "commit.gpgsign", "false")
        path = Path(tmp) / f"openspec/changes/{CHILD}/tasks.md"
        path.parent.mkdir(parents=True)
        path.write_text("- [x] done\n")
        canonical = Path(tmp) / "openspec/specs/child/spec.md"
        canonical.parent.mkdir(parents=True)

        def canonical_text(behavior: str, unrelated: str = "Unrelated behavior.") -> str:
            return (
                "# Child specification\n\n## Purpose\nDescribe the child.\n\n## Requirements\n"
                f"### Requirement: Governed result\n{behavior}\n\n"
                f"### Requirement: Unrelated example\n{unrelated}\n"
            )

        delta = path.parent / "specs" / "child" / "spec.md"
        delta.parent.mkdir(parents=True)
        delta.write_text(
            "## MODIFIED Requirements\n### Requirement: Governed result\nApproved behavior.\n"
        )
        canonical.write_text(canonical_text("Old behavior."))
        git("add", ".")
        git("commit", "-qm", "active Change")
        base = git("rev-parse", "HEAD")
        git("switch", "-q", "-c", ARCHIVE_BRANCH)
        dest = Path(tmp) / f"openspec/changes/archive/2026-12-07-{CHILD}/tasks.md"
        dest.parent.mkdir(parents=True)
        (path.parent / "specs").rename(dest.parent / "specs")
        path.rename(dest)
        canonical.write_text(canonical_text("Approved behavior."))
        git("add", "-A")
        git("commit", "-qm", "archive Change")
        archive = git("rev-parse", "HEAD")
        git("switch", "-q", "main")
        git("merge", "-q", "--no-ff", ARCHIVE_BRANCH, "-m", "merge archive")
        merged = git("rev-parse", "HEAD")
        canonical.write_text(canonical_text("Old behavior."))
        git("add", str(canonical))
        git("commit", "-qm", "revert archive applied canonical contract only")
        partial = git("rev-parse", "HEAD")
        assert dest.exists() and not path.exists()
        assert "Old behavior." in git("show", partial + ":openspec/specs/child/spec.md")
        git("reset", "--hard", merged)
        canonical.write_text(
            canonical_text("Approved behavior.", "Legitimate later edit in same file.")
        )
        unrelated_archive = (
            Path(tmp) / f"openspec/changes/archive/2026-12-07-other-{CHILD}/tasks.md"
        )
        unrelated_archive.parent.mkdir(parents=True)
        unrelated_archive.write_text("- [x] unrelated work\n")
        git("add", str(canonical), str(unrelated_archive))
        git("commit", "-qm", "later unrelated requirement and longer Change slug")
        unrelated = git("rev-parse", "HEAD")
        git("switch", "-q", "-c", "agent/successor-change", merged)
        canonical.write_text(canonical_text("Corrected successor behavior."))
        git("add", str(canonical))
        git("commit", "-qm", "later Change corrects the same requirement")
        git("switch", "-q", "main")
        git("reset", "--hard", merged)
        git("merge", "-q", "--no-ff", "agent/successor-change", "-m", "merge successor")
        successor = git("rev-parse", "HEAD")
        git("reset", "--hard", merged)
        git("revert", "-m", "1", "--no-edit", merged)
        reverted = git("rev-parse", "HEAD")
        assert path.exists() and not dest.exists()
        carrier = {
            "number": 551,
            "state": "closed",
            "merged": True,
            "merged_at": TIMES[2],
            "merge_commit_sha": merged,
            "title": f"Archive OpenSpec change {CHILD}",
            "body": "Refs #529",
            "head": {"sha": archive, "ref": ARCHIVE_BRANCH, "repo": {"full_name": REPO}},
            "base": {"ref": "main", "repo": {"full_name": REPO}},
        }

        def compare(a: str, b: str) -> dict[str, object]:
            n1, n2 = map(int, git("rev-list", "--left-right", "--count", f"{a}...{b}").split())
            return {
                "ahead_by": n2,
                "behind_by": n1,
                "status": "ahead"
                if n2 and not n1
                else "identical"
                if not n1 and not n2
                else "behind"
                if n1 and not n2
                else "diverged",
                "base_commit": {"sha": a},
            }

        def planner_read(repo: str, token: str, path: str, **kwargs: object) -> object:
            assert repo == REPO and kwargs.get("method", "GET") == "GET"
            if path.startswith("pulls?"):
                return [{"number": 551}]
            if path == "pulls/551":
                return carrier
            if path == "":
                return {"default_branch": "main"}
            if path.startswith("compare/"):
                return compare(*path[8:].split("..."))
            if path.startswith("git/blobs/"):
                oid = path.rsplit("/", 1)[1]
                return {
                    "sha": oid,
                    "content": base64.b64encode(raw_git("cat-file", "blob", oid)).decode(),
                    "encoding": "base64",
                }
            if path.startswith("git/commits/"):
                rev = path.rsplit("/", 1)[1]
                return {
                    "sha": rev,
                    "parents": [{"sha": r} for r in git("show", "-s", "--format=%P", rev).split()],
                    "tree": {"sha": git("rev-parse", rev + "^{tree}")},
                }
            if path.startswith("git/trees/"):
                tree = path.split("/")[-1].split("?")[0]
                return {
                    "truncated": False,
                    "tree": [
                        {
                            "type": line.split()[1],
                            "sha": line.split()[2],
                            "path": line.split("\t")[1],
                        }
                        for line in git("ls-tree", "-r", tree).splitlines()
                    ],
                }
            raise AssertionError(f"Planner unexpected read: {path}")

        def plan_terminal(now: str, claim: str) -> str:
            source = runtime.WorkerRequest(529, "lead", "finalize-archive")
            raw = json.dumps(
                {
                    "issue_number": 529,
                    "role": "lead",
                    "action": "finalize-archive",
                    "change": CHILD,
                    "result_kind": "lifecycle-complete",
                    "result_content": claim,
                    "requested_effects": [],
                    "_semantic_intent_version": 2,
                }
            )
            with (
                patch.object(app, "_github_json", planner_read),
                patch.object(effects, "_github_json", planner_read),
                patch(
                    "investment_strategy.scheduled_agent_validation_resource._github_json",
                    planner_read,
                ),
            ):
                planned = json.loads(
                    app._fresh_application_worker_result(
                        raw,
                        source=source,
                        change=CHILD,
                        repository=REPO,
                        token=OFFLINE,
                        current_revision=now,
                        default_branch="main",
                        request_comment_id=5290,
                    )
                )
            (body,) = [
                json.loads(r["payload_json"])["body"]
                for r in planned["requested_effects"]
                if r["kind"] == "issue-comment"
            ]
            assert f"Revision: {merged}" in body and f"Default-Branch-Revision: {now}" in body
            return body

        def measure(
            name: str,
            now: str,
            comments_529: Sequence[dict[str, object]],
            timeline_529: Sequence[dict[str, object]],
            expected: tuple[str, int | None, Routing | None, WorkflowDependencies | None],
        ) -> list[tuple[str, str]]:
            calls: list[tuple[str, str]] = []

            # Both modules exercise their real GitHub request encoder, decoder, and pagination
            # over this transport. Unexpected paths or any write are hard failures.
            def open_http(req: Request, *, timeout: float) -> BytesIO:
                assert req.get_method() == "GET" and req.full_url.startswith(ROOT)
                parts = urlsplit(req.full_url)
                path = parts.path.removeprefix(f"/repos/{REPO}")
                calls.append((path, parts.query))
                payload: object
                if path == "":
                    payload = {"default_branch": "main"}
                elif path == "/git/ref/heads/main":
                    payload = {"object": {"sha": now}}
                elif path == "/issues":
                    payload = [
                        issue(525, PARENT, "open", ["action:implement-change"]),
                        issue(529, CHILD, "closed", ["human:notified"]),
                    ]
                elif path == "/issues/525/comments":
                    payload = [review_525(base), BLOCKER]
                elif path == "/issues/525/timeline":
                    payload = [
                        event(5251, "commented", 2),
                        event(5252, "unlabeled", 3, "action:review-openspec"),
                        event(5253, "labeled", 4, "action:implement-change"),
                    ]
                elif path == "/issues/529/comments":
                    payload = comments_529
                elif path == "/issues/529/timeline":
                    payload = timeline_529
                elif path.startswith("/compare/"):
                    payload = compare(*path[9:].split("..."))
                else:
                    raise AssertionError(f"Dispatch unexpected read: {path}?{parts.query}")
                return BytesIO(json.dumps(payload).encode())

            with (
                patch.object(runtime, "urlopen", open_http),
                patch.object(bridge, "urlopen", open_http),
            ):
                preflight = runtime.acquire_current_github_preflight(REPO, "offline")
            decision = classify_dispatch(preflight)
            # Reuse run-correlated output rendering on a synthetic, valid check-in trigger.
            trigger = {
                "action": "created",
                "issue": {"number": 600, "title": checkin_title(date(2026, 12, 7)), "labels": []},
                "comment": {"id": 6000, "body": f"DISPATCH_REQUEST\nRequested-At: {TIMES[7]}"},
            }
            artifact = bridge.plan_dispatch_decision(
                event=trigger, default_branch_revision=now, decision=decision
            )
            assert artifact.should_emit and artifact.request_comment_id == 6000
            observed = (
                decision.disposition,
                decision.selected_issue_id,
                decision.selected_routing,
                preflight.dependencies,
            )
            print(f"{name}: {observed}; {decision.reason}; API reads={len(calls)}")
            assert observed == expected, (observed, expected)
            return calls

        remove = event(5292, "unlabeled", 6, "action:finalize-archive")
        close = event(5293, "closed", 7)
        real = [event(5291, "commented", 5), remove, close]
        blocked = ("NO_WORK", None, None, ((525, (529,)),))
        released: tuple[str, int, Routing, WorkflowDependencies] = (
            "AUTHORIZE",
            525,
            ("executor", "implement-change"),
            (),
        )
        measure("closed + no terminal journal", merged, [], [remove, close], blocked)
        good = plan_terminal(
            merged, "Archive content, tracker, cleanup and Human freshness checked in this fixture."
        )
        measure(
            "authoritative terminal journal then close/no routing",
            merged,
            [journal(5291, good, 5)],
            real,
            released,
        )
        try:
            plan_terminal(reverted, "Archive terminal conditions satisfied.")
        except RuntimeError as error:
            assert "final archive consequence is not successor-ready" in str(error), error
        else:
            raise AssertionError("Reverted Archive emitted lifecycle completion")
        measure(
            "revert creates no terminal journal and cannot release dependency",
            reverted,
            [],
            [remove, close],
            blocked,
        )
        measure("unauthoritative journal", merged, [journal(5291, good, 5, False)], real, blocked)
        measure(
            "competing duplicate close",
            merged,
            [journal(5291, good, 5)],
            real + [event(5294, "closed", 7)],
            blocked,
        )

        try:
            plan_terminal(
                partial,
                "Archive, tracker, cleanup and Human freshness checked at original merge.",
            )
        except RuntimeError as error:
            assert "final archive consequence is not successor-ready" in str(error), error
        else:
            raise AssertionError("Partial canonical revert incorrectly published terminal journal")
        measure(
            "partial canonical revert leaves dependency blocked",
            partial,
            [],
            [remove, close],
            blocked,
        )
        good_at_unrelated = plan_terminal(
            unrelated, "Current scope revalidated, same-file unrelated requirement differs."
        )
        measure(
            "same-file unrelated requirement preserves actual archive completion",
            unrelated,
            [journal(5291, good_at_unrelated, 5)],
            real,
            released,
        )

        # A later Change can update the same Requirement. Distinguish an
        # already settled lifecycle from a new claim after content changed.
        measure(
            "completed lifecycle survives subsequent native requirement correction",
            successor,
            [journal(5291, good, 5)],
            real,
            released,
        )
        measure(
            "same successor commit cannot substitute for missing terminal journal",
            successor,
            [],
            [remove, close],
            blocked,
        )
