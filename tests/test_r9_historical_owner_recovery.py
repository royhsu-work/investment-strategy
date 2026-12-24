"""Persistent native-object integration fixture for R9 historical owners.

Bodies, IDs, timestamps and original recovery bytes are captured Connector evidence.
The raw-only provenance, pagination, deployment, carrier and recovery writes are
explicitly simulated, not evidence of native production completion.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from investment_strategy import issue_comment_bridge as intake
from investment_strategy import scheduled_agent_application_bridge as app
from investment_strategy import scheduled_agent_runtime as runtime
from investment_strategy.scheduled_agent_formal_result import parse_formal_result
from investment_strategy.workflow_dispatch import classify_dispatch

REPO = "royhsu-work/investment-strategy"
TOKEN = "fixture-token"  # noqa: S105 - not a credential
CHANGE = "verify-complete-test-only-forward-correction"
A, B, PRIOR = 7511981558, 7978919048, 7509829903
A_REV = "3b5410244e2406560c40af16d6067693ba93802c"
B_REV = "05e1d334b7fee11a6c91505243e25db9d3086b95"
PRIOR_REV = "268bdc9a5b444d909be1ff1895e4a850a0887aea"
# Synthetic future eligible deployment, NOT #503, #565 or an actual GitHub head.
MAIN = "1" * 40
REPAIR = "2" * 40
REPAIR_MERGE = "3" * 40
REPAIR_PR = 9001
ARCHIVE = "1bce86bb4dc181c3c7b622f09740f43ce05ccbf2"
A_ARCHIVE = "d6ebc919e2eef4860a84ae7f6337f711268bf6fb"
ARCHIVE_HEADS = {A: A_ARCHIVE, B: ARCHIVE}
ARCHIVE_JOB_IDS = {A: 147343316206, B: 158290083402}
ARCHIVE_WORKFLOW_BLOB = "ee53ce69bc699ac496c088a97d18fb692d576bdc"
TREE_IDS = {
    A_REV: "a" * 40,
    B_REV: "b" * 40,
    MAIN: "c" * 40,
    A_ARCHIVE: "d" * 40,
    ARCHIVE: "e" * 40,
}
REPAIR_FILES = (
    "src/investment_strategy/issue_comment_bridge.py",
    "src/investment_strategy/scheduled_agent_application_bridge.py",
    "src/investment_strategy/scheduled_agent_effects.py",
    ".github/workflows/scheduled-agent-application.yml",
)
OLD_MARKERS = (7983681914, 7983818055)
FIXTURE = Path(__file__).parent / "fixtures/r9_historical_native.json"
ARTIFACTS = {A: 16152421446, B: 17624593850}
RUNS = {A: 48027051976, B: 51244500152}
ARCHIVE_RUNS = {A: 48027364732, B: 51244920698}
REVISIONS = {A: A_REV, B: B_REV}


def _hash(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


def _raw_comment(row: dict[str, Any], issue: int, app_slug: str | None) -> dict[str, Any]:
    """Add raw-only fields to observed normalized records in the simulated API."""
    return {
        **row,
        "user": {**row["user"], "type": "Bot" if app_slug == "github-actions" else "User"},
        "issue_url": f"https://api.github.com/repos/{REPO}/issues/{issue}",
        "author_association": "OWNER" if app_slug is None else "NONE",
        "performed_via_github_app": None if app_slug is None else {"slug": app_slug},
    }


class NativeStore:
    """Native-shaped, fail-closed transport; all mutations persist across wakes."""

    def __init__(self) -> None:
        self.data = json.loads(FIXTURE.read_text())
        self.requests = {
            row["id"]: _raw_comment(row, row["fixture_issue_number"], "chatgpt-codex-connector")
            for row in self.data["requests"]
        }
        self.comments = [
            _raw_comment(
                row,
                529,
                None if row["body"].startswith("RUNTIME_REPAIR_REQUEST") else "github-actions",
            )
            for row in self.data["normalized_issue_comments"]
        ]
        self.decisions = {A: 7512034475, B: 7978983081, PRIOR: 7509876448}
        self.labels = ["action:finalize-change"]
        self.reads: list[str] = []
        self.writes: list[tuple[str, str, object]] = []
        self.unsupported: list[str] = []
        self.operations: list[tuple[str, str]] = []
        self.archive_runs = set(ARCHIVE_RUNS)
        self.interrupt_result = False
        self.same_second_route_result = False
        self.current_runs: dict[int, dict[str, Any]] = {}
        self.route_events: list[dict[str, Any]] = [
            {
                "id": 800001,
                "event": "unlabeled",
                "label": {"name": "action:finalize-change"},
                "created_at": "2026-12-08T07:53:28Z",
                "actor": {"login": "github-actions[bot]"},
            },
            {
                "id": 800002,
                "event": "labeled",
                "label": {"name": "action:review-archive"},
                "created_at": "2026-12-08T07:53:28Z",
                "actor": {"login": "github-actions[bot]"},
            },
            {
                "id": 800003,
                "event": "unlabeled",
                "label": {"name": "action:review-archive"},
                "created_at": "2026-12-08T08:03:30Z",
                "actor": {"login": "github-actions[bot]"},
            },
            {
                "id": 800004,
                "event": "labeled",
                "label": {"name": "action:merge-archive-pr"},
                "created_at": "2026-12-08T08:03:30Z",
                "actor": {"login": "github-actions[bot]"},
            },
            {
                "id": 800005,
                "event": "unlabeled",
                "label": {"name": "action:merge-archive-pr"},
                "created_at": "2026-12-08T08:24:35Z",
                "actor": {"login": "github-actions[bot]"},
            },
            {
                "id": 800006,
                "event": "labeled",
                "label": {"name": "action:finalize-change"},
                "created_at": "2026-12-08T08:24:35Z",
                "actor": {"login": "github-actions[bot]"},
            },
        ]

    def all_comments(self) -> list[dict[str, Any]]:
        return sorted(self.comments + list(self.requests.values()), key=lambda c: c["created_at"])

    def native_comment(self, comment_id: int) -> dict[str, Any]:
        return next(c for c in self.all_comments() if c["id"] == comment_id)

    def issue(self, number: int = 529) -> dict[str, Any]:
        if number in {554, 577, 578}:
            date = {554: "2026-12-08", 577: "2026-12-23", 578: "2026-12-24"}[number]
            return {
                "number": number,
                "state": "closed" if number == 554 else "open",
                "created_at": date + "T00:00:00Z",
                "title": f"[Agent Runtime] {date}",
                "body": (
                    f"<!-- scheduled-agent-runtime-checkin -->\nTimezone: Asia/Taipei\n"
                    f"Local date: {date}\n"
                    "Purpose: repository-owned scheduled-agent wake transport.\n"
                ),
                "labels": [],
            }
        assert number == 529
        return {
            "number": 529,
            "state": "open",
            "created_at": "2026-12-01T00:00:00Z",
            "closed_at": None,
            "title": "Verify complete test-only forward correction",
            "body": f"Change: {CHANGE}",
            "labels": [{"name": label} for label in self.labels],
        }

    def event(self, marker_id: int) -> dict[str, Any]:
        comment = self.native_comment(marker_id)
        return {
            "action": "created",
            "repository": {"full_name": REPO, "default_branch": "main"},
            "issue": self.issue(),
            "sender": comment["user"],
            "comment": comment,
        }

    def _next_id(self) -> int:
        return max(9100000000, *(row["id"] for row in self.all_comments())) + 1

    def _next_time(self, minimum: datetime = datetime(2026, 12, 24, tzinfo=UTC)) -> str:
        previous = max(datetime.fromisoformat(row["created_at"]) for row in self.all_comments())
        return max(minimum, previous + timedelta(seconds=1)).isoformat().replace("+00:00", "Z")

    def marker(self, request: int) -> dict[str, Any]:
        decision = self.native_comment(self.decisions[request])
        comment_id = self._next_id()
        body = intake.RUNTIME_REPAIR_REQUEST_WIRE.render(
            {
                "Issue": "529",
                "Change": CHANGE,
                "Action": "finalize-change",
                "Accepted-Request-Comment": str(request),
                "Accepted-Decision-SHA256": _hash(decision["body"]),
                "Repair-PR": str(REPAIR_PR),
                "Repair-HEAD": REPAIR,
            }
        )
        timestamp = self._next_time()
        self.comments.append(
            _raw_comment(
                {
                    "id": comment_id,
                    "body": body,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                    "user": {"login": "royhsu-work", "id": 38490879},
                },
                529,
                None,
            )
        )
        return self.event(comment_id)

    def reviewer_finding_event(self, *, authorized: bool = True) -> dict[str, Any]:
        # Ordinary fresh ingress: a trusted Connector WORKER_RESULT on its
        # unique current-day Runtime shard, not an R9 marker.
        comment_id = self._next_id()
        timestamp = self._next_time()
        worker = {
            "issue_number": 529,
            "role": "reviewer",
            "action": "review-archive",
            "change": CHANGE,
            "result_kind": "findings",
            "evidence_ref": f"https://github.com/{REPO}/commit/{ARCHIVE}",
            "result_content": "Exact-head findings: current archive source needs reconciliation.",
            "requested_effects": [],
        }
        row = _raw_comment(
            {
                "id": comment_id,
                "body": "WORKER_RESULT\n" + json.dumps(worker),
                "created_at": timestamp,
                "updated_at": timestamp,
                "user": {"login": "royhsu-work", "id": 38490879},
            },
            578,
            "chatgpt-codex-connector" if authorized else None,
        )
        self.requests[comment_id] = row
        return {
            "action": "created",
            "repository": {"full_name": REPO, "default_branch": "main"},
            "issue": self.issue(578),
            "sender": row["user"],
            "comment": row,
        }

    def results(self, request: int) -> list[dict[str, Any]]:
        return [
            row
            for row in self.comments
            if (parsed := parse_formal_result(row, current_revision=None)) is not None
            and parsed.valid
            and (parsed.application_correlation or "").startswith(f"application:{request}:")
        ]

    def read(
        self,
        repository: str,
        token: str,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        **_kwargs: Any,
    ) -> Any:
        assert (repository, token) == (REPO, TOKEN)
        self.operations.append((method, path))
        if method != "GET":
            self.writes.append((method, path, copy.deepcopy(payload)))
            assert payload is not None
            if (method, path) == ("PATCH", "issues/529"):
                before = self.labels[:]
                self.labels = payload["labels"][:]
                route_time = self._next_time(minimum=datetime(2026, 12, 24, 0, 59, 59, tzinfo=UTC))
                if self.same_second_route_result and before == ["action:finalize-change"]:
                    route_time = "2026-12-24T01:00:00Z"
                for event, labels in (
                    ("unlabeled", set(before) - set(self.labels)),
                    ("labeled", set(self.labels) - set(before)),
                ):
                    for label in sorted(labels):
                        self.route_events.append(
                            {
                                "id": 810000 + len(self.route_events),
                                "event": event,
                                "label": {"name": label},
                                "created_at": route_time,
                                "actor": {"login": "github-actions[bot]"},
                            }
                        )
                return self.issue()
            if (method, path) == ("POST", "issues/529/comments"):
                body = payload["body"]
                if body.startswith("ACTION_RESULT") and self.interrupt_result:
                    self.interrupt_result = False
                    raise OSError("simulated process interruption before result publication")
                assert body.startswith(
                    ("ACTION_RESULT", "REVIEW_RESULT", "APPLICATION_DECISION")
                ), f"unexpected comment: {body[:80]}"
                timestamp = self._next_time(minimum=datetime(2026, 12, 24, 1, tzinfo=UTC))
                row = _raw_comment(
                    {
                        "id": self._next_id(),
                        "body": body,
                        "created_at": timestamp,
                        "updated_at": timestamp,
                        "user": {"login": "github-actions[bot]", "id": 41898282},
                    },
                    529,
                    "github-actions",
                )
                self.comments.append(row)
                return copy.deepcopy(row)
            pytest.fail(f"unexpected mutation: {method} {path}")

        self.reads.append(path)
        u = urlsplit(path)
        url = u.path
        query = parse_qs(u.query)
        page = int(query.get("page", ["1"])[0])

        def paged(rows: list[Any]) -> list[Any]:
            return copy.deepcopy(rows if page == 1 else [])

        if url == "":
            return {"full_name": REPO, "default_branch": "main"}
        if url == "issues":
            return paged([self.issue(), self.issue(554), self.issue(577), self.issue(578)])
        if url == "issues/comments":
            return paged(self.all_comments())
        if url == "issues/529/comments":
            return paged(sorted(self.comments, key=lambda c: c["created_at"]))
        if url in {"issues/554/comments", "issues/577/comments", "issues/578/comments"}:
            return paged(
                [
                    x
                    for x in self.requests.values()
                    if x["issue_url"].endswith(url.removesuffix("/comments"))
                ]
            )
        if url.startswith("issues/comments/"):
            return copy.deepcopy(self.native_comment(int(url.rsplit("/", 1)[1])))
        if url == "issues/529/timeline":
            comments = [
                {
                    "id": c["id"],
                    "event": "commented",
                    "created_at": c["created_at"],
                    "actor": c["user"],
                }
                for c in self.comments
            ]
            return paged(
                sorted(comments + self.route_events, key=lambda c: (c["created_at"], c["id"]))
            )
        if url.endswith("/timeline") or url.endswith("/events"):
            return []
        if url in {"issues/529", "issues/554", "issues/577", "issues/578"}:
            return self.issue(int(url.split("/")[-1]))
        if url == "git/ref/heads/main" or url == "git/refs/heads/main":
            return {"object": {"sha": MAIN}}
        if url.startswith("git/ref/heads/agent/archive-") or url.startswith(
            "git/refs/heads/agent/archive-"
        ):
            return {"object": {"sha": ARCHIVE}}
        if url.startswith("pulls/") and url.count("/") == 1:
            number = int(url.split("/")[-1])
            repo = {"full_name": REPO}
            if number == 558:
                return {
                    "number": 558,
                    "state": "open",
                    "draft": False,
                    "merged": False,
                    "title": f"Archive OpenSpec change {CHANGE}",
                    "body": "Refs #529",
                    "head": {"sha": ARCHIVE, "ref": f"agent/archive-{CHANGE}", "repo": repo},
                    "base": {"sha": MAIN, "ref": "main", "repo": repo},
                }
            if number in {565, REPAIR_PR, 503}:
                return {
                    "number": number,
                    "state": "closed" if number == REPAIR_PR else "open",
                    "merged": number == REPAIR_PR,
                    "draft": number == 565,
                    "merge_commit_sha": REPAIR_MERGE if number == REPAIR_PR else None,
                    "title": "Repair historical accepted owner recovery",
                    "body": "Independent Maintenance; Refs #529",
                    "head": {
                        "sha": REPAIR
                        if number != 565
                        else "6b0a759a25f3a4f034c4b93d6d138e9ba4c5818c",
                        "ref": "repair/r9",
                        "repo": repo,
                    },
                    "base": {"ref": "main", "sha": MAIN, "repo": repo},
                }
        if url == f"pulls/{REPAIR_PR}/files":
            return paged(
                [{"filename": filename, "status": "modified"} for filename in REPAIR_FILES]
            )
        if url == "contents/.github/workflows/openspec-archive.yml":
            if query.get("ref", [""])[0] in {A_REV, B_REV, MAIN}:
                return {
                    "sha": ARCHIVE_WORKFLOW_BLOB,
                    "type": "file",
                    "path": url.removeprefix("contents/"),
                }
            return None
        if url.startswith("contents/") and url.removeprefix("contents/") in REPAIR_FILES:
            filename = url.removeprefix("contents/")
            if query.get("ref", [""])[0] in {REPAIR, MAIN}:
                return {
                    "sha": hashlib.sha1(filename.encode(), usedforsecurity=False).hexdigest(),
                    "type": "file",
                    "path": filename,
                }
            return None
        if url == "pulls":
            return paged([self.read(REPO, token, "pulls/558")])
        if url.startswith("actions/workflows/") and url.endswith("/runs"):
            if "openspec-archive" in url:
                rows = [self._archive_run(req) for req in (A, B) if req in self.archive_runs]
            else:
                rows = []
                if "scheduled-agent-bridge" in url:
                    rows = [self._marker_run(marker, "bridge") for marker in OLD_MARKERS]
                else:
                    rows = [self._application_run(req) for req in (A, B)]
                    rows += [self._marker_run(marker, "application") for marker in OLD_MARKERS]
                    rows += list(self.current_runs.values())
            if query.get("head_sha"):
                rows = [row for row in rows if row["head_sha"] == query["head_sha"][0]]
            if query.get("event"):
                rows = [row for row in rows if row["event"] == query["event"][0]]
            return {"total_count": len(rows), "workflow_runs": paged(rows)}
        if url.startswith("actions/jobs/") and url.endswith("/logs"):
            job_id = int(url.split("/")[2])
            for req, archive_job_id in ARCHIVE_JOB_IDS.items():
                if job_id == archive_job_id:
                    return self._archive_log(req)
            return "Native R9 repair intake is not source-qualified; no work emitted."
        if url.startswith("actions/runs/"):
            parts = url.split("/")
            run_id = int(parts[2])
            if run_id in self.current_runs:
                run = self.current_runs[run_id]
                if parts[-1] == "jobs":
                    if (
                        len(parts) >= 6
                        and parts[3] == "attempts"
                        and int(parts[4]) != run["run_attempt"]
                    ):
                        return {"total_count": 0, "jobs": []}
                    job = {
                        "id": run_id * 10 + 1,
                        "run_id": run_id,
                        "run_attempt": run["run_attempt"],
                        "name": "apply",
                        "status": run["status"],
                        "conclusion": run["conclusion"],
                        "steps": [
                            {
                                "name": "Freshly authorize and apply repository-owned effects",
                                "status": run["status"],
                                "conclusion": run["conclusion"],
                            }
                        ],
                    }
                    return {"total_count": 1, "jobs": paged([job])}
                if parts[-1] == "artifacts":
                    return {"total_count": 0, "artifacts": []}
                return copy.deepcopy(run)
            for marker in OLD_MARKERS:
                for workflow in ("bridge", "application"):
                    candidate = self._marker_run(marker, workflow)
                    if candidate["id"] != run_id:
                        continue
                    if parts[-1] == "jobs":
                        job = self._marker_job(marker, workflow)
                        return {"total_count": 1, "jobs": paged([job])}
                    if parts[-1] == "artifacts":
                        return {"total_count": 0, "artifacts": []}
                    return candidate
            if run_id in RUNS.values():
                req = next(r for r, n in RUNS.items() if n == run_id)
                if parts[-1] == "jobs":
                    jobs = self.data["latest_attempt_first_page_jobs"]["A" if req == A else "B"][
                        "jobs"
                    ]
                    return {"total_count": len(jobs), "jobs": paged(jobs)}
                if parts[-1] == "artifacts":
                    artifact_id = ARTIFACTS[req]
                    rows = [
                        {
                            "id": artifact_id,
                            "name": "application-recovery-evidence",
                            "expired": False,
                            "digest": "sha256:"
                            + _hash(self.data["artifact_bytes"][str(artifact_id)]),
                            "workflow_run": {"id": run_id, "head_sha": REVISIONS[req]},
                        }
                    ]
                    return {"total_count": 1, "artifacts": paged(rows)}
                return self._application_run(req)
            if run_id in ARCHIVE_RUNS.values():
                req = next(r for r, n in ARCHIVE_RUNS.items() if n == run_id)
                if parts[-1] == "jobs":
                    return {"total_count": 1, "jobs": paged([self._archive_job(req)])}
                if parts[-1] == "artifacts":
                    return {"total_count": 0, "artifacts": []}
                return self._archive_run(req)
        if url.startswith("compare/"):
            left, right = url.removeprefix("compare/").split("...")
            # Exact deliberate synthetic ancestry only. Unknown relations must
            # not accidentally satisfy a production ancestry gate.
            ancestors = {
                A_REV: {PRIOR_REV},
                B_REV: {A_REV, PRIOR_REV},
                REPAIR: {B_REV, A_REV, PRIOR_REV},
                REPAIR_MERGE: {REPAIR, B_REV, A_REV, PRIOR_REV},
                MAIN: {REPAIR_MERGE, REPAIR, B_REV, A_REV, PRIOR_REV},
                A_ARCHIVE: {A_REV, PRIOR_REV},
                ARCHIVE: {B_REV, A_REV, PRIOR_REV, A_ARCHIVE},
            }
            if left != right and left not in ancestors.get(right, set()):
                self.unsupported.append(path)
                return None
            return {
                "status": "identical" if left == right else "ahead",
                "ahead_by": 0 if left == right else 1,
                "behind_by": 0,
                "base_commit": {"sha": left},
                "merge_base_commit": {"sha": left},
            }
        if url.startswith("git/commits/"):
            sha = url.rsplit("/", 1)[-1]
            return {
                "sha": sha,
                "tree": {"sha": TREE_IDS.get(sha, "f" * 40)},
                "parents": [{"sha": REPAIR}, {"sha": B_REV}]
                if sha == REPAIR_MERGE
                else [{"sha": A_REV}]
                if sha == A_ARCHIVE
                else [{"sha": B_REV}, {"sha": A_ARCHIVE}]
                if sha == ARCHIVE
                else [{"sha": B_REV}],
                "message": "Synthetic fixture deployment of source-scope correction",
            }
        if url.startswith("git/trees/"):
            tree = url.rsplit("/", 1)[-1]
            revision = next((rev for rev, tree_id in TREE_IDS.items() if tree_id == tree), None)
            if revision is not None:
                return self._tree(revision)
            return None
        # Missing transport observations are unknown, never fabricated success.
        self.unsupported.append(path)
        return None

    def _marker_run(self, marker: int, workflow: str) -> dict[str, Any]:
        # Synthetic raw observations for legacy markers: no Application run
        # admission inferred merely from malformed body or current PR state.
        bridge = workflow == "bridge"
        return {
            "id": marker * 10 + int(bridge),
            "run_attempt": 1,
            "head_sha": B_REV,
            "display_title": f"Scheduled Agent {'Dispatch' if bridge else 'Application'} {marker}",
            "path": f".github/workflows/scheduled-agent-{workflow}.yml",
            "status": "completed",
            "conclusion": "failure" if bridge else "skipped",
            "event": "issue_comment",
            "head_branch": "main",
        }

    def _marker_job(self, marker: int, workflow: str) -> dict[str, Any]:
        run = self._marker_run(marker, workflow)
        bridge = workflow == "bridge"
        steps = (
            [
                ("Plan exact correlated machine dispatch decision", "failure"),
                ("Upload qualified non-writing Runtime repair admission", "skipped"),
                ("Upload exact run-scoped machine dispatch result", "skipped"),
            ]
            if bridge
            else []
        )
        return {
            "id": run["id"] + 5,
            "run_id": run["id"],
            "run_attempt": 1,
            "name": "bridge" if bridge else "apply",
            "status": "completed",
            "conclusion": "failure" if bridge else "skipped",
            "steps": [
                {"name": name, "status": "completed", "conclusion": conclusion}
                for name, conclusion in steps
            ],
        }

    def _application_run(self, req: int) -> dict[str, Any]:
        return {
            "id": RUNS[req],
            "run_attempt": 1,
            "head_sha": REVISIONS[req],
            "display_title": f"Scheduled Agent Application {req}",
            "status": "completed",
            "conclusion": "failure",
            "event": "issue_comment",
            "path": ".github/workflows/scheduled-agent-application.yml",
            "head_branch": "main",
        }

    def _archive_run(self, req: int) -> dict[str, Any]:
        revision = REVISIONS[req]
        return {
            "id": ARCHIVE_RUNS[req],
            "run_attempt": 1,
            "head_sha": revision,
            "display_title": f"OpenSpec Archive archive-529-{revision}",
            "status": "completed",
            "conclusion": "success",
            "event": "workflow_dispatch",
            "path": ".github/workflows/openspec-archive.yml",
            "head_branch": "main",
        }

    def _archive_job(self, req: int) -> dict[str, Any]:
        names = (
            "Checkout archive evaluation snapshot",
            "Fresh-read current default-branch archive source",
            "Verify exact archive request revision",
            "Verify archive request source Issue",
            "Check change completion",
            "Verify change before archive",
            "Prepare or reuse archive branch",
            "Archive change with OpenSpec CLI",
            "Verify archive result",
            "Commit and push archive branch",
            "Prepare non-closing Archive PR linkage",
            "Emit exact Archive carrier handoff",
        )
        return {
            "id": ARCHIVE_JOB_IDS[req],
            "run_id": ARCHIVE_RUNS[req],
            "run_attempt": 1,
            "name": "archive",
            "status": "completed",
            "conclusion": "success",
            "steps": [
                {"name": name, "number": number, "status": "completed", "conclusion": "success"}
                for number, name in enumerate(names, start=1)
            ],
        }

    def _archive_log(self, req: int) -> str:
        # Deliberately synthetic exact workflow output, not captured log text.
        head = ARCHIVE_HEADS[req]
        observed_timestamp = (
            "2026-12-08T09:15:08.6211401Z" if req == A else "2026-12-23T04:13:58.7660980Z"
        )
        return "\n".join(
            [
                f"{observed_timestamp} archive_change={CHANGE}",
                f"{observed_timestamp} archive_issue=529",
                f"{observed_timestamp} archive_branch=agent/archive-{CHANGE}",
                f"{observed_timestamp} archive_head_sha={head}",
                f"{observed_timestamp} archive_carrier_mode=reuse-open",
            ]
        )

    def _tree(self, revision: str) -> dict[str, Any]:
        archived = revision in ARCHIVE_HEADS.values()
        active = {
            "proposal.md": "4" * 40,
            "design.md": "5" * 40,
            "tasks.md": "6" * 40,
            "specs/workflow/spec.md": "7" * 40,
        }
        prefix = (
            f"openspec/changes/archive/2026-12-23-{CHANGE}/"
            if archived
            else f"openspec/changes/{CHANGE}/"
        )
        blobs = {prefix + path: sha for path, sha in active.items()}
        blobs["openspec/specs/workflow/spec.md"] = ("9" if archived else "8") * 40
        blobs[".github/workflows/openspec-archive.yml"] = ARCHIVE_WORKFLOW_BLOB
        # Source and matching archive each have the same non-archive code.
        # MAIN includes source-scope repair, but exact active/canonical inputs
        # stay compatible with both original source revisions.
        for filename in REPAIR_FILES:
            blobs[filename] = hashlib.sha1(
                (filename + ("-deployed" if revision == MAIN else "-old")).encode(),
                usedforsecurity=False,
            ).hexdigest()
        return {
            "sha": TREE_IDS[revision],
            "truncated": False,
            "tree": [
                {"path": path, "sha": sha, "type": "blob", "mode": "100644"}
                for path, sha in sorted(blobs.items())
            ],
        }

    def artifact(self, repository: str, token: str, path: str) -> bytes:
        assert (repository, token) == (REPO, TOKEN)
        return self.data["artifact_bytes"][path.split("/")[2]].encode()

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Intercept actual transport functions, including Runtime's distinct
        # urllib acquisition functions. Do not substitute domain predicates.
        def transport_bytes(request: Any, **_kwargs: Any) -> bytes:
            prefix = f"https://api.github.com/repos/{REPO}"
            assert request.full_url == prefix or request.full_url.startswith(prefix + "/")
            native_path = request.full_url.removeprefix(prefix).removeprefix("/")
            if native_path.startswith("actions/artifacts/") and native_path.endswith("/zip"):
                return self.artifact(REPO, TOKEN, native_path)
            value = self.read(REPO, TOKEN, native_path)
            return value.encode() if native_path.endswith("/logs") else json.dumps(value).encode()

        def forbidden_network(*_args: Any, **_kwargs: Any) -> Any:
            pytest.fail("fixture attempted actual network transport")

        for name, module in list(sys.modules.items()):
            if name.startswith("investment_strategy.") and module is not None:
                if hasattr(module, "_github_json"):
                    monkeypatch.setattr(module, "_github_json", self.read)
                if hasattr(module, "github_read_bytes_with_retry"):
                    monkeypatch.setattr(module, "github_read_bytes_with_retry", transport_bytes)
                if hasattr(module, "urlopen"):
                    monkeypatch.setattr(module, "urlopen", forbidden_network)
        monkeypatch.setattr(intake, "read_github_artifact_bytes", self.artifact)
        monkeypatch.setattr(
            intake,
            "_github_job_log",
            lambda repo, token, job: self.read(repo, token, f"actions/jobs/{job}/logs"),
        )
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
        monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")

    def admit(self, event: dict[str, Any]) -> Any:
        return intake.qualify_runtime_repair_admission(
            event,
            repository=REPO,
            token=TOKEN,
            current_revision=MAIN,
            read=self.read,
            qualify=intake.qualify_application_completion,
        )

    def wake(self, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> int:
        path = tmp_path / "event.json"
        path.write_text(json.dumps(event))
        marker_id = event["comment"]["id"]
        run_id = marker_id * 10 + 3
        attempt = self.current_runs.get(run_id, {}).get("run_attempt", 0) + 1
        run = {
            "id": run_id,
            "run_attempt": attempt,
            "head_sha": MAIN,
            "display_title": f"Scheduled Agent Application {marker_id}",
            "status": "in_progress",
            "conclusion": None,
            "event": "issue_comment",
            "head_branch": "main",
            "path": ".github/workflows/scheduled-agent-application.yml",
        }
        self.current_runs[run_id] = run
        monkeypatch.setenv("GITHUB_RUN_ID", str(run_id))
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "application",
                "--event-path",
                str(path),
                "--revision",
                MAIN,
                "--default-branch",
                "main",
                "--run-attempt",
                str(attempt),
            ],
        )
        try:
            result = app._main_unprotected(app.ApplicationExceptionContext())
        except BaseException:
            run.update(status="completed", conclusion="failure")
            raise
        run.update(status="completed", conclusion="success" if result == 0 else "failure")
        return result

    def selector(self) -> Any:
        return classify_dispatch(runtime.acquire_current_github_preflight(REPO, TOKEN))


def test_historical_source_bytes_are_exact() -> None:
    store = NativeStore()
    for request, decision_id in store.decisions.items():
        record = app.parse_application_decision(store.native_comment(decision_id)["body"])
        assert record is not None
        assert record.request_body_sha256 == _hash(store.requests[request]["body"])
        if request in ARTIFACTS:
            evidence = json.loads(
                store.artifact(REPO, TOKEN, f"actions/artifacts/{ARTIFACTS[request]}/zip")
            )
            assert evidence["accepted_decision_sha256"] == _hash(
                store.native_comment(decision_id)["body"]
            )
            assert evidence["failure_evidence"]["completed_effect_indexes"] == [0]
            assert evidence["failure_evidence"]["write_call_entered"] is False
    assert len(store.results(PRIOR)) == 1


def test_actual_565_marker_is_non_authorizing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    event = store.event(7983818055)
    assert store.admit(event) is None
    store.wake(event, monkeypatch, tmp_path)
    assert store.writes == []
    assert not any(path.startswith("issues?state=all") for path in store.reads)


def test_historical_pair_recovers_own_results_across_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    b = store.marker(B)
    admission = store.admit(b)
    assert admission is not None, f"native read gaps: {store.unsupported}"
    assert admission.accepted_request_comment_id == B
    assert admission.source_artifact.artifact_id == ARTIFACTS[B]
    assert store.writes == []
    # An observed artifact is not sufficient if E0 cannot be re-observed.
    store.archive_runs.remove(B)
    assert store.wake(b, monkeypatch, tmp_path) != 0
    assert store.writes == []
    store.archive_runs.add(B)

    # Simulate interruption after E1 durable readback and before any result POST commits.
    store.interrupt_result = True
    with suppress(OSError):
        store.wake(b, monkeypatch, tmp_path)
    assert store.labels == ["action:review-archive"]
    assert store.results(B) == []
    write_at = store.operations.index(("PATCH", "issues/529"))
    result_at = store.operations.index(("POST", "issues/529/comments"), write_at)
    assert ("GET", "issues/529") in store.operations[write_at + 1 : result_at]
    assert any(
        path.startswith("actions/workflows/openspec-archive")
        for _, path in store.operations[:write_at]
    )
    assert sum(method == "PATCH" for method, _, _ in store.writes) == 1
    assert store.selector().disposition != "AUTHORIZE"

    assert store.wake(b, monkeypatch, tmp_path) == 0
    assert len(store.results(B)) == 1
    assert sum(method == "PATCH" for method, _, _ in store.writes) == 1
    writes_after_b = len(store.writes)
    store.wake(b, monkeypatch, tmp_path)
    assert len(store.writes) == writes_after_b
    assert len(store.results(B)) == 1
    assert store.selector().disposition != "AUTHORIZE"
    marked_comments = store.comments[:]
    store.comments = [
        c for c in store.comments if not c["body"].startswith("RUNTIME_REPAIR_REQUEST")
    ]
    assert store.selector().disposition != "AUTHORIZE"
    store.comments = marked_comments
    a = store.marker(A)
    assert store.admit(a) is not None
    store.archive_runs.remove(A)
    before = len(store.writes)
    store.wake(a, monkeypatch, tmp_path)
    assert len(store.writes) == before
    assert not store.results(A)
    store.archive_runs.add(A)
    before = len(store.writes)
    assert store.wake(a, monkeypatch, tmp_path) == 0
    assert len(store.results(A)) == len(store.results(B)) == len(store.results(PRIOR)) == 1
    assert [(method, path) for method, path, _ in store.writes[before:]] == [
        ("POST", "issues/529/comments")
    ]
    assert store.wake(a, monkeypatch, tmp_path) == 0
    assert len(store.results(A)) == 1
    selection = store.selector()
    assert (selection.disposition, selection.selected_issue_id, selection.selected_routing) == (
        "AUTHORIZE",
        529,
        ("reviewer", "review-archive"),
    )


def test_ordinary_archive_successor_uses_unchanged_selector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = NativeStore()
    store.comments = [c for c in store.comments if c["id"] in {7509876448, 7510136005}]
    store.requests = {PRIOR: store.requests[PRIOR]}
    store.route_events = store.route_events[:2]
    store.labels = ["action:review-archive"]
    store.install(monkeypatch)
    selection = store.selector()
    assert (selection.disposition, selection.selected_issue_id, selection.selected_routing) == (
        "AUTHORIZE",
        529,
        ("reviewer", "review-archive"),
    )
    assert store.writes == []


def test_a_owner_cannot_recover_while_b_is_pending(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    event = store.marker(A)
    assert store.admit(event) is None
    store.wake(event, monkeypatch, tmp_path)
    assert store.writes == []
    assert not any(path.startswith("issues?state=all") for path in store.reads)


def test_same_second_settlement_qualifies_successor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.same_second_route_result = True
    store.install(monkeypatch)
    b = store.marker(B)
    store.interrupt_result = True
    with suppress(OSError):
        store.wake(b, monkeypatch, tmp_path)
    assert store.labels == ["action:review-archive"]
    assert store.results(B) == []
    assert store.wake(b, monkeypatch, tmp_path) == 0
    b_result = store.results(B)[0]
    assert all(row["created_at"] == b_result["created_at"] for row in store.route_events[-2:])
    assert store.current_runs[b["comment"]["id"] * 10 + 3]["run_attempt"] == 2
    a = store.marker(A)
    assert store.wake(a, monkeypatch, tmp_path) == 0
    assert store.selector().selected_routing == ("reviewer", "review-archive")


def test_settled_pair_accepts_real_ordinary_reviewer_return(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    assert store.wake(store.marker(B), monkeypatch, tmp_path) == 0
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    assert store.selector().selected_routing == ("reviewer", "review-archive")
    ordinary = store.reviewer_finding_event()
    assert store.wake(ordinary, monkeypatch, tmp_path) == 0
    result = store.results(ordinary["comment"]["id"])
    assert len(result) == 1
    assert result[0]["body"].startswith("REVIEW_RESULT")
    assert "Result: FINDINGS" in result[0]["body"]
    assert store.labels == ["action:finalize-change"]
    selection = store.selector()
    assert (selection.disposition, selection.selected_routing) == (
        "AUTHORIZE",
        ("lead", "finalize-change"),
    )
    completion = intake.qualify_application_completion(
        REPO,
        TOKEN,
        source=runtime.WorkerRequest(529, "lead", "finalize-change"),
        current_revision=MAIN,
        read=store.read,
    )
    assert completion.state == "NONE", (completion, store.unsupported)


def test_missing_connector_authority_cannot_return_ordinary_review(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    assert store.wake(store.marker(B), monkeypatch, tmp_path) == 0
    assert store.wake(store.marker(A), monkeypatch, tmp_path) == 0
    ordinary = store.reviewer_finding_event(authorized=False)
    before = len(store.writes)
    with suppress(ValueError, RuntimeError):
        store.wake(ordinary, monkeypatch, tmp_path)
    assert len(store.writes) == before
    assert store.labels == ["action:review-archive"]


def test_bridge_delegates_finalize_marker_without_native_history_reads(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = NativeStore()
    store.install(monkeypatch)
    marker = store.marker(B)
    event_path = tmp_path / "bridge-event.json"
    event_path.write_text(json.dumps(marker))
    output = tmp_path / "github-output"
    payload = tmp_path / "dispatch-result.json"
    repair_payload = tmp_path / "repair-admission.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue-comment-bridge",
            "--event-path",
            str(event_path),
            "--revision",
            MAIN,
            "--github-output",
            str(output),
            "--result-payload",
            str(payload),
            "--repair-admission-payload",
            str(repair_payload),
        ],
    )
    assert intake.main() == 0
    assert output.read_text() == "should_emit=false\n"
    assert not payload.exists() and not repair_payload.exists()
    assert store.reads == []
    assert store.writes == []
