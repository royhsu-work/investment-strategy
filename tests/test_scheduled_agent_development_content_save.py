import json
from typing import cast

import pytest

from investment_strategy import scheduled_agent_application_bridge as application_bridge
from investment_strategy import scheduled_agent_application_carrier as carrier
from investment_strategy import scheduled_agent_application_materialization as materialization
from investment_strategy import scheduled_agent_effects as effects
from investment_strategy import scheduled_agent_merge_acceptance as acceptance
from investment_strategy import scheduled_agent_validation_resource as validation_resource
from investment_strategy.scheduled_agent_application_bridge import WorkerRequest
from investment_strategy.scheduled_agent_carrier import CarrierRequired
from investment_strategy.scheduled_agent_runtime import (
    GitHubIssueObservation,
    acquire_dispatch_preflight,
)
from tests.test_scheduled_agent_application_materialization import (
    _CHANGE,
    _TOKEN,
    _ProofGitRepository,
    _prove_git,
)
from tests.test_scheduled_agent_application_materialization import proof_git as proof_git


@pytest.mark.parametrize("case", ["exact-tree", "mode-drift", "post-construction-conflict"])
def test_ordinary_development_save_preserves_the_carrier_across_unrelated_clean_integration(
    proof_git: _ProofGitRepository, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Saving an exact RED is not a PR merge or an import from current default."""
    proof_git.source = WorkerRequest(322, "executor", "implement-change")
    proof_git.routing = proof_git.source.action
    proof_git.path = "tests/test_partial_work.py"
    tasks_path = f"openspec/changes/{_CHANGE}/tasks.md"
    overlap = "docs/upstream.txt"
    lines = "".join(f"unchanged context {number}\n" for number in range(8))
    fork = proof_git.commit(
        {proof_git.path: "prior test", overlap: f"old carrier\n{lines}old default\n"},
        "Shared predecessor",
        (proof_git.base,),
    )
    p = proof_git.commit(
        {
            overlap: f"new carrier\n{lines}old default\n",
            f"openspec/changes/{_CHANGE}/proposal.md": "Approved proposal",
            tasks_path: "- [ ] 1.1 Work\n",
        },
        "Reviewed carrier",
        (fork,),
    )
    d = proof_git.commit(
        {overlap: f"old carrier\n{lines}new default\n", "docs/default-only.txt": "default only"},
        "Independently deployed default",
        (fork,),
    )
    clean = proof_git.commit(
        {overlap: f"new carrier\n{lines}new default\n", "docs/default-only.txt": "default only"},
        "Separate integration witness (not requested)",
        (p, d),
    )
    assert proof_git.git("merge-tree", "--write-tree", p, d) == proof_git.git(
        "rev-parse", f"{clean}^{{tree}}"
    )
    proof_git.base = p
    proof_git.main = proof_git.authorization = d
    proof_git.set_head(p)
    proof_git.prs[0].update(mergeable=True, draft=False)
    cast(dict[str, object], proof_git.prs[0]["base"])["sha"] = fork
    proof_git.desired = proof_git.blob("def test_work():\n    assert False\n")
    proof_git.allow_writes = True

    comments: list[dict[str, object]] = []

    def read(repository: str, token: str, path: str, **kwargs: object) -> object:
        if path == "git/trees" and kwargs.get("method") == "POST" and case == "mode-drift":
            # Return a real Git tree with the same requested blob and a different mode.
            tree_payload = cast(dict[str, object], kwargs["payload"])
            entries = cast(list[dict[str, object]], tree_payload["tree"])
            kwargs["payload"] = {
                **tree_payload,
                "tree": [
                    {**entry, "mode": "100755"} if entry["path"] == proof_git.path else entry
                    for entry in entries
                ],
            }
        if path.startswith("pulls/324/files"):
            return proof_git.comparison(fork, proof_git.head)["files"]
        if path.startswith("issues/322/comments?"):
            return list(comments)
        if path == "issues/322/comments":
            assert kwargs.get("method") == "POST"
            body = cast(dict[str, object], kwargs["payload"])["body"]
            assert isinstance(body, str) and body.startswith("APPLICATION_DECISION\n")
            comment = {
                "id": 1001,
                "body": body,
                "user": {"login": "github-actions[bot]"},
                "performed_via_github_app": {"slug": "github-actions"},
            }
            comments.append(comment)
            return comment
        if path.startswith("issues/comments/"):
            comment_id = int(path.rsplit("/", 1)[1])
            return next(comment for comment in comments if comment["id"] == comment_id)
        result = proof_git.api(repository, token, path, **kwargs)
        if (
            path == "git/commits"
            and kwargs.get("method") == "POST"
            and case == "post-construction-conflict"
        ):
            # GitHub finishes its mergeability calculation after building W.
            # The accepted source, carrier head and default ref did not move.
            proof_git.prs[0]["mergeable"] = False
        return result

    for module in (application_bridge, carrier, effects, materialization, validation_resource):
        monkeypatch.setattr(module, "_github_json", read)
    preflight = acquire_dispatch_preflight(
        observations=(
            GitHubIssueObservation(
                issue_number=322,
                change=_CHANGE,
                routing=("executor", "implement-change"),
                state="open",
                created_order=1,
                authoritative=True,
            ),
        ),
        source_total_count=1,
        incomplete_results=False,
        exhausted=True,
    )
    monkeypatch.setattr(acceptance, "acquire_current_github_preflight", lambda *_: preflight)

    request_id = 901
    payload = proof_git.payload()
    worker = {
        "issue_number": 322,
        "role": "executor",
        "action": "implement-change",
        "change": _CHANGE,
        "result_kind": "more-implementation-required",
        "evidence_ref": "test-only-candidate",
        "result_content": "Save partial test work",
        "requested_effects": [{"kind": "github-mutation", "payload_json": json.dumps(payload)}],
    }
    body = "WORKER_RESULT\n" + json.dumps(worker) + "\n"
    request = application_bridge.canonicalize_raw_worker_result(
        body=body,
        source=proof_git.source,
        authorized_change=_CHANGE,
        repository=proof_git.repository,
        current_revision=d,
    )
    projected = application_bridge._fresh_application_worker_result(
        request.raw_worker_result,
        source=proof_git.source,
        change=_CHANGE,
        repository=proof_git.repository,
        token=_TOKEN,
        current_revision=d,
        default_branch="main",
        request_comment_id=request_id,
    )
    assert proof_git.git("rev-parse", f"refs/heads/{proof_git.branch}") == p

    def apply() -> None:
        acceptance.run_guarded_effect_application(
            projected,
            source=proof_git.source,
            repository=proof_git.repository,
            token=_TOKEN,
            current_revision=d,
            request_comment_id=request_id,
            application_request_body=body,
            authorization_revision=d,
            authorized_change=_CHANGE,
        )

    ref = f"refs/heads/{proof_git.branch}"
    if case != "exact-tree":
        with pytest.raises(RuntimeError) as rejected:
            apply()
        assert not isinstance(rejected.value, CarrierRequired), f"{case} must not reach Carrier"
        if case == "mode-drift":
            candidate_entry = proof_git.entries(proof_git.created_objects["git/trees"])[
                proof_git.path
            ]
            assert candidate_entry["mode"] == "100755"
            assert candidate_entry["sha"] == proof_git.desired
        else:
            assert proof_git.prs[0]["mergeable"] is False
            assert "git/commits" in proof_git.created_objects
            assert proof_git.main == d
        assert proof_git.git("rev-parse", ref) == p
        assert all(not path.startswith("git/refs") for path in proof_git.mutations)
        return

    with pytest.raises(CarrierRequired) as required:
        apply()
    plan = required.value.plan
    assert plan.expected["ref_sha"] == p
    assert plan.requested["commit_parents"] == [p]
    assert plan.requested["force"] is False and plan.force is False
    w = cast(str, plan.requested["sha"])
    assert proof_git.git("rev-parse", ref) == p
    assert proof_git.git("diff", "--name-only", p, w) == proof_git.path
    assert proof_git.entries(w) == {
        **proof_git.entries(p),
        proof_git.path: {**proof_git.entries(p)[proof_git.path], "sha": proof_git.desired},
    }
    proof_git.git("update-ref", ref, w, p)
    proof_git.head = w
    cast(dict[str, object], proof_git.prs[0]["head"])["sha"] = w
    writes = list(proof_git.mutations)

    witness = _prove_git(proof_git, accepted_intent=True)
    assert witness.disposition == "COMPLETE", witness
    assert witness.witness is not None and witness.witness.revision == w
    assert witness.witness.revisions.mutation_preimage == p
    assert witness.target is not None and witness.target.revision == w
    assert proof_git.git("rev-parse", ref) == w
    assert len(comments) == 1
    record = effects.parse_application_decision(comments[0]["body"])
    assert record is not None and record.disposition == "ACCEPTED"
    assert record.request_comment_id == request_id
    _, reconciled = acceptance.run_guarded_effect_application(
        record.raw_worker_result,
        source=proof_git.source,
        repository=proof_git.repository,
        token=_TOKEN,
        current_revision=d,
        authorized_change=_CHANGE,
        authorization_revision=record.authorization_revision,
        accepted_intent=True,
        reconcile_only=True,
        uncertain_effect_index=0,
    )
    assert reconciled.applied, reconciled
    assert proof_git.mutations == writes and len(comments) == 1
