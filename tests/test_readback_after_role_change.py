"""The original Git witness remains observable without a current write or route grant."""

import pytest

import investment_strategy.scheduled_agent_application_materialization as materialization
from investment_strategy.scheduled_agent_runtime import WorkerRequest
from tests.test_scheduled_agent_application_materialization import _ProofGitRepository, _prove_git
from tests.test_scheduled_agent_application_materialization import proof_git as proof_git


def test_settled_effect_can_be_observed_after_old_action_is_no_longer_current(
    proof_git: _ProofGitRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    accepted = proof_git.commit(
        {proof_git.path: "accepted content"}, proof_git.message, (proof_git.base,)
    )
    proof_git.set_head(accepted)
    original = _prove_git(proof_git, accepted_intent=True)
    assert original.witness is not None and original.witness.revision == accepted
    next_action = WorkerRequest(proof_git.source.issue_number, "reviewer", "review-openspec")
    proof_git.routing = next_action.action
    monkeypatch.setattr(materialization, "_current_authorized_request", lambda *_: next_action)

    observed = _prove_git(proof_git, accepted_intent=True)
    assert observed.historical_witness == original.witness, observed
    assert observed.target is None and observed.carrier_plan is None, observed
    assert _prove_git(proof_git).disposition == "CONTRADICTORY"
    assert proof_git.mutations == []
