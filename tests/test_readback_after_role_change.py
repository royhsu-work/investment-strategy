"""The original Git witness remains observable without a current write or route grant."""

import pytest

import investment_strategy.scheduled_agent_application_materialization as materialization
import investment_strategy.scheduled_agent_effects as effects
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

    monkeypatch.setattr(effects, "_github_json", proof_git.api)
    consumer = effects.GitHubEffectAdapter(
        proof_git.repository,
        proof_git.repository,
        proof_git.source,
        authorized_change=proof_git.issue_change,
        current_revision=proof_git.main,
        authorization_revision=proof_git.authorization,
        accepted_intent=True,
    )
    observed = consumer.observe_materialization_proof(proof_git.payload())
    assert observed.historical_witness == original.witness, observed
    assert observed.target is None and observed.carrier_plan is None, observed
    assert _prove_git(proof_git).disposition == "CONTRADICTORY"
    assert proof_git.mutations == []
