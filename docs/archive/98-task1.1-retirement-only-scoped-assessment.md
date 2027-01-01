# #98 Task 1.1: scoped retirement-only procedure qualification (2026-12-31)

Status: isolated candidate correction and static assessment only; not a formal Reviewer record, admission, release, or deployment.

## Exact basis
Native Connector read at main `cca7b50d1e3e07033d7100a0eaa16ca868f8bb8e`:
- agents/skills/openspec-review/SKILL.md: blob d0830ebb4f1d6eb373c38ad7f28235b2ded22c45. Bytes equal existing isolated preimage.
- openspec/specs/repository-governance/spec.md: blob 48b88fb3b63c5e68507ac7ee9bcaa07168401901; L309, L317 and scenario L336–343.
- Skill Creator local resource blob 65b3a402dbd09b8e83f9d637c6b553875189085c, repository-governance reference blob 43dad664e536676490dc218d518a136f222820c0; no changes to these.
- Existing artifact libfile_3b42b23f6c9c8191ae1a5b4530de14e8 SHA256 ab2e6ae8a463904edb8562a0b65cea3248ef6ed9f13a88b00665220df110c594; revised draft libfile_9c4e5a4094c48191b19a5d5cc27050d8 SHA256 ce78e5ae1fac2ac13d4d811cd3c375cacb49720a1e21565d02bf4f469a813832. Draft D2 and task 1.1 require ordinary review to omit unconditional Skill Creator/reference while preserving material Skill review. Prior verification described four local source/procedure controls; no executable verification script was included. They cover ordinary and material cases without an explicit retirement-only operation.

## Finding and minimal repair
The previous candidate dropped unconditional loading but retained a condition restricted to material creation/modification. An approved change that only retires a Skill while transferring its responsibility to an unchanged existing owner is material removal without creation or modification of another Skill. Therefore the literal previous condition no longer guarantees the two procedural resources are loaded. Canonical governance L309 requires Added/Modified/Removed declarations; L317 requires justified declaration before implementation and exact-head match later; L336–343 requires Removed, replacement/supersession target, rationale that capability is preserved or intentionally removed, and archive survival.
 
Only adjust the existing conditional phrase to “materially adds, modifies, or removes a repository Skill”. The condition matches the canonical categories; material alterations to Skill artifacts affecting responsibility/semantics/composition/trigger/authority/maintenance remain modifications (L313); non-material wording/reference edits do not trigger solely because a file changed. Retain default-branch-only authority, semantic adapter, exact revision context, legal gate and traceability instructions unchanged. No additional gate, rule owner, checklist, or persistent script. Existing review owns checking these facts.

New postimage blob `3b83d35d697c5f197ab52ffc384dbb4f85d53af1`; one file, +3/-4 relative to deployed preimage, +1/-1 relative to previous candidate. Exact before/after/patch included.

## Single additional discriminating case
Input: approved proposal removes one existing repository Skill only; unchanged existing responsibility owner supersedes it. Declares Removed, approved source, responsibility before/after, rationale, replacement/supersession target, and preserved/intentionally removed capability; record must remain available after archive. Expect composition of both Skill Creator resources as procedural guidance, plus the semantic adapter. In the same case, missing Removed declaration or successor when applicable requires existing FINDINGS rather than PASS (canonical L309/L317/L336–343), while a complete declaration is not itself a formal PASS. This is semantic expectation from canonical source, not a newly implemented or observed Reviewer finding.

Static local resource discrimination (ordinary and material create/modify are previous controls; retirement-only is the single new control):
| input | deployed unconditional | prior candidate | corrected candidate |
|---|---:|---:|---:|
| ordinary non-Skill | 3 | 1 | 1 |
| material creation | 3 | 3 | 3 |
| material modification | 3 | 3 | 3 |
| material retirement-only | 3 | 1 (gap) | 3 |

PASS for static corrected declared-reference check against source. The prior artifact only includes its report, no executable checker, so this scoped check uses the same local source/procedure inspection with a temporary Python exact-text check; no new repository test. It does not observe real Reviewer decisions, actual context acquisition or true execution cost.

## Cost and unresolved qualification
Prior report measured two unnecessary ordinarily declared resources at 34,876 UTF-8 bytes / 5,423 whitespace words (reported static size, not actual loaded context). New condition makes no additional ordinary reference load; material retirement retains the same 3 references as deployed, restoring semantic completeness rather than counting omission as savings. Actual model tokens, native API source-acquisition/retries, elapsed time and lifecycle cost UNKNOWN; no selector claim. Existing draft needs real mapped before/after procedure outcome and comparable source-bound cost evidence, approved maintenance declaration, formal exact-head independent review and applicable quality checks/publication. No mutation to GitHub or activation/adoption; no claim of #98 completion.
