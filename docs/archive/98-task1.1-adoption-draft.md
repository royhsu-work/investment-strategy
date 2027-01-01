# #98 Task 1.1 — bounded adoption draft (not admitted/published)

Baseline: royhsu-work/investment-strategy main cca7b50d1e3e07033d7100a0eaa16ca868f8bb8e. Independent clean-context assessment 2026-12-31. #98 remains open, Change unset, tracker only. #85 closed/completed; archived proposal source blob 3d0949fe explicitly names the separate adapter conversion. Current adapter blob b09ab771 still supplies pinned CLI-unavailable fallback; canonical scheduled-agent-workflow L334–381, native_lead_work.py L447–457, native_review_work.py L467–483 consume the existing path.

## Proposal
Why: ordinary spec-driven review loads two Skill-maintenance references that need not be loaded unless the change materially adds, modifies or removes Skills.
What: make the existing openspec-review Skill load existing Skill Creator and governance references only when material Skill maintenance applies. Preserve ordinary semantic adapter and all applicable authority, independence and review requirements.
Scope: solely agents/skills/openspec-review/SKILL.md. Skill maintenance classification Modified; unchanged owner and responsibilities, no removed Skill or successor, no canonical semantic delta (existing skip_specs:true path). No new Skill, registry, dispatch, Runtime or gate.
Unclosed: original #85-required adapter conversion/reassessment remains #98 scope; do not claim Task 1.1 discharges it. Existing adapter cannot be deleted solely on overlapping normative wording.

## Design
Keep openspec-review the sole procedure owner and use its existing resource references conditionally. Ordinary review uses existing adapter; material Added/Modified/Removed includes both existing reference sources and existing retirement trace. Exact candidate +3/-4 from deployed, baseline preimage d0830ebb, corrected postimage 3b83d35d697c5f197ab52ffc384dbb4f85d53af1.
Fixed clean-context cases already observed:
- Ordinary spec-driven review: PASS/PASS; explicit resources 3 -> 1.
- Complete Skill retirement declaration: PASS/PASS; resources 3 -> 3.
- Missing necessary successor declaration: FINDINGS/FINDINGS.
34,876 raw source bytes omitted in ordinary case; actual full delivery tokens, API count and elapsed-time savings UNKNOWN. Preserve existing fixed evidence, no repeat of identical experiment.

## Tasks
- [ ] 1.1 Ordinary spec-driven review consumes only applicable resources; material Skill maintenance including retirement consumes the necessary references and yields unchanged qualified judgments. Incorporate precise existing candidate in the admitted Change, verify applicable current artifact and owner, mechanical conformance and existing meaningful regression/Strict on exact scope. No reviewer/merge/checklist-as-work artifact tasks.
Independent review and release remain separate actual owner responsibilities.

## Source and next step
Original #85 approved required-defer source may qualify bounded research if actual provenance is verified under scheduled-agent-workflow L1074; #98 does not self-authorize commitment, activation or release. Next existing Lead responsibility: qualify approved source, current scope and independent staged delivery, adopt bounded proposal for semantic review, then actual implementation/verification and publication. Do not use Independent Maintenance as a repair exception for this ordinary Skill optimization. No formal activation, mutation, release or new tests in this assessment.
Exact candidate + evidence: https://chatgpt.com/library?file_id=libfile_f4664d879ca08191b725dd70cafead3d
Paired proof: https://chatgpt.com/library?file_id=libfile_3817c09d8fd48191b057baed97e6d320
