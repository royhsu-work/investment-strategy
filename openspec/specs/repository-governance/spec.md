# repository-governance Specification

## Purpose

Define repository governance authority and ownership boundaries, single-source-of-truth reference rules, and current-versus-history boundaries so approved governance remains traceable without competing normative copies.

## Requirements

### Requirement: Non-authoritative orientation is distinguishable from normative authority

A non-authoritative surface MAY contain a brief orientation or link to help Human readers navigate the repository, but it MUST make the authoritative destination clear and MUST NOT restate detailed MUST/SHALL lifecycle semantics in a way that can conflict with the owning surface.

#### Scenario: README explains the development lifecycle

- GIVEN README needs to explain that the repository uses Scheduled Agents and OpenSpec
- WHEN it presents the development workflow
- THEN it may provide a concise overview and link to the authoritative governance
- AND detailed routing, role priority, Human escalation, retry, or terminal-state rules remain authoritative only in their owning governance surfaces

### Requirement: Reviewer and Executor use ownership boundaries during changes

Reviewer SHALL treat duplicate normative authority, stale copies, and ownership drift within the current change scope as reviewable governance defects. Executor SHALL modify only the authorized authoritative surface for a rule category and SHALL update dependent references only when needed, rather than maintaining parallel normative copies.

#### Scenario: Change modifies a shared runtime invariant

- GIVEN an approved change modifies a cross-role runtime invariant
- WHEN Executor implements it
- THEN the authoritative shared governance surface is modified
- AND role/skill files are changed only for references or true responsibility-specific specialization
- AND Reviewer checks that no stale competing normative copy remains in the affected scope

### Requirement: Repository design applies project-wide proportionality and simplicity

Repository design SHALL prefer the smallest sufficient design that preserves required capabilities and safety properties across production code, architecture, persisted state, APIs, configuration, dependencies, tests/tooling, GitHub Actions, OpenSpec design, and Agent/workflow governance.

Before adding a concept or mechanism, the change SHALL identify a current approved requirement, concrete safety property, or demonstrated failure mode that requires the added complexity. When an existing concept is within the current change scope, the design SHALL prefer removal, consolidation, or an existing ownership layer when required capabilities and safety properties still hold without that concept.

For affected existing capabilities, the repository SHALL preserve or improve execution and delivery cost for comparable required outcomes and workloads. Acquire only the complete evidence needed for the applicable decision; positively established immutable facts with unchanged exact applicable bindings SHALL be reused rather than unnecessarily re-fetched or re-qualified, while relevant mutable facts and authority SHALL still be freshly qualified at their required boundaries. When a change materially affects cost, compare representative source-bound evidence for the complete outcome, including relevant native operations, computation, waiting, validation, model context and lifecycle maintenance, accounting for costs moved to other callers, roles or CI. A material increase in a cost dimension MAY be retained when justified by a current approved outcome, safety or recovery need, or a substantiated overall lifecycle trade-off, without weakening required behavior, safety, recoverability, authority or applicable verification. Independent Reviewer SHALL assess material cost evidence within the existing review and return a finding for a demonstrated unjustified material regression; incomparable or unavailable measurements SHALL be reported as unknown, not as demonstrated improvement or regression. This requirement does not impose a universal timing or operation-count ceiling, an extra validation gate, or a separate evidence system.

This evaluation MUST remain bounded to the current change's relevant scope and MUST NOT turn ordinary change work into an unrelated repository-wide simplification audit.

#### Scenario: New abstraction has no demonstrated need

- GIVEN a proposed change introduces a new abstraction or persistent mechanism
- AND no current requirement, safety property, or demonstrated failure mode requires that mechanism
- WHEN Lead and Reviewer evaluate the design
- THEN the proposal does not retain the mechanism for hypothetical future generality alone
- AND the design prefers removal, consolidation, or an existing ownership layer

#### Scenario: Existing complexity is necessary

- GIVEN a concept within the current change scope appears removable
- WHEN removing it would violate a required capability or safety property
- THEN the design may retain the concept
- AND the requirement or safety property that justifies it is identifiable from current evidence

#### Scenario: An equivalent outcome has an unnecessary cost regression

- GIVEN a candidate and applicable baseline produce the same required outcome on a comparable representative workload and retain equivalent applicable safety and recovery properties
- AND source-bound evidence shows a material cost increase from repeated qualification of an already positively established immutable fact with an unchanged binding, without a justified lifecycle trade-off
- WHEN independent Reviewer assesses the exact candidate
- THEN Reviewer records a substantiated finding under the existing review contract
- AND the correction reuses the applicable proof while preserving necessary fresh mutable observations and required verification

#### Scenario: A material cost increase has a necessary or justified trade-off

- GIVEN an affected capability requires an approved new outcome, a demonstrated safety or recovery improvement, or a substantiated lifecycle trade-off
- WHEN a material cost increase in one dimension is assessed against equivalent applicable obligations and the full outcome, including costs moved to other responsibilities and validation
- THEN the necessary or justified increase may be retained without weakening required behavior or independent verification
- AND non-comparable or unavailable measurements are identified as unknown rather than presented as demonstrated improvement or regression

### Requirement: Skill maintenance uses bounded progressive disclosure and existing authority layers

Repository Skill authoring and maintenance SHALL keep each `SKILL.md` focused on the executable procedure for its bounded applicable work. Conditionally needed detail MAY be moved to clearly referenced bundled/shared resources when that improves progressive disclosure, and guidance reused by multiple Skills SHOULD be extracted to one reusable source when genuine cross-Skill reuse exists.

Skill resources MUST NOT become a competing owner for shared Scheduled-Agent runtime invariants or role authority. Shared runtime invariants remain owned by `agents/AGENTS.md`; Lead, Reviewer and Executor semantic authority remains owned by repository governance; responsibility guidance may be provided in `agents/roles/*` without persistent routing authority; procedure for that work remains owned by the applicable Skill.

External mutable Skill-authoring references MAY inform a governed change, but scheduled runtime MUST NOT depend on fetching or obeying those external sources as authority. Adopted behavior SHALL be represented in current default-branch repository governance/artifacts before it can govern execution.

#### Scenario: Skill grows with conditionally needed detail

- GIVEN a mapped Skill contains detail needed only for a specific execution condition
- WHEN keeping that detail inline would make the main procedure unnecessarily large or obscure the common path
- THEN the Skill may reference a bundled or shared resource loaded only for that condition
- AND the main `SKILL.md` retains the responsibility's compact executable procedure

#### Scenario: Guidance is shared by multiple Skills

- GIVEN materially identical procedural guidance is needed by multiple Skills
- WHEN maintaining copies would create synchronization-by-convention
- THEN the repository prefers one explicit reusable guidance source with clear loading conditions
- AND does not move shared runtime invariants or role authority into that Skill resource

#### Scenario: External skill guidance changes upstream

- GIVEN an external Skill-authoring reference changes after repository approval
- WHEN a Scheduled Agent executes repository work
- THEN the external change does not alter runtime behavior
- AND any adopted update must enter the repository's governed change lifecycle before becoming authoritative

### Requirement: Python static security extends the existing Ruff quality gate

The repository SHALL enforce Ruff's non-preview `S` security rule family through the existing Python Quality Ruff lint gate rather than requiring a parallel static-analysis lifecycle. The selected security family SHALL apply to repository Python code under the normal Ruff scope. Test files under `tests/**` MAY ignore `S101` so ordinary test assertions remain valid, but production/source code and repository Python scripts MUST NOT receive a blanket `S101` exemption. Any additional security-rule ignore MUST be narrowly scoped and justified by concrete repository context; the `S` family MUST NOT be globally disabled to avoid remediation. Bandit, Semgrep, or another static-security scanner MUST NOT be required by this contract unless a separately demonstrated capability gap shows the existing Ruff gate cannot satisfy a required security property.

#### Scenario: Stable security rule is applicable

- GIVEN repository Python code violates a non-preview rule selected by Ruff's `S` family
- WHEN the existing Python Quality Ruff lint step runs
- THEN the same Ruff gate reports the violation
- AND no second static-analysis lifecycle is required for that coverage

#### Scenario: Test assertion is linted

- GIVEN a Python file is under `tests/**`
- AND it uses an ordinary `assert` statement for test verification
- WHEN Ruff evaluates `S101`
- THEN the configured test-only exception permits that assertion
- AND the exception does not grant a blanket `S101` exemption to production/source code or repository Python scripts

#### Scenario: Preview security rule exists

- GIVEN Ruff exposes a security rule that is still preview-only
- WHEN the repository selects the `S` family under this contract
- THEN this change does not enable Ruff preview mode merely to activate that rule
- AND preview-rule adoption requires separate evidence before becoming part of the quality contract

#### Scenario: Additional security finding appears

- GIVEN enabling the `S` family exposes a stable security finding
- WHEN Executor implements the approved change
- THEN the finding is remediated where feasible
- AND any exception is narrowly scoped and justified by the concrete repository pattern
- AND the `S` family is not globally disabled to make the gate pass

#### Scenario: Security lint configuration regresses

- GIVEN the repository has adopted the Ruff security-family policy
- WHEN a later change removes `S` from the configured lint families or broadens the test-only `S101` exception into production scope
- THEN focused repository regression coverage fails
- AND the existing Python Quality workflow surfaces the regression without a second scanner job

#### Scenario: Another scanner is proposed

- GIVEN Bandit, Semgrep, or another static-security scanner is proposed in addition to Ruff
- WHEN no concrete required capability gap in Ruff has been demonstrated
- THEN the repository does not add the duplicate scanner lifecycle under this requirement
- AND a separately evidenced need is required before such an expansion is governed

### Requirement: Executable OpenSpec baseline is pinned and compatibility-qualified

The repository MUST use one repository-owned executable OpenSpec version baseline for all governed OpenSpec validation and archive automation. Validation and archive workflows MUST consume the same pinned baseline and MUST NOT independently float or silently diverge to different OpenSpec versions.

A baseline upgrade MUST be qualified against deterministic repository compatibility evidence for the OpenSpec behaviors on which current governance depends, including complete `MODIFIED` requirement scenario preservation, strict spec-driven validation behavior, archive/canonicalization behavior, and exact canonical Purpose preservation. A newer upstream release MUST NOT weaken repository Human authority, role separation, exact-revision validation, fail-closed archive semantics, or validated archive-branch ownership.

Repository-side semantic safeguards that enforce an independently required repository contract MUST remain in force even when a newer OpenSpec release adds overlapping validation. A compatibility guard MAY be removed only when the repository contract it protects is either no longer required or is deterministically enforced at an equal-or-stronger authoritative boundary without leaving a coverage gap.

Executable baseline provenance MUST identify the selected OpenSpec release/version and immutable upstream source revision sufficiently for a later compatibility reassessment. The executable version MAY differ from immutable semantic-adapter provenance only when the adapter explicitly records that distinction and its represented material semantics remain compatible.

#### Scenario: Validation and archive use the qualified baseline

- GIVEN the repository has selected a qualified executable OpenSpec baseline
- WHEN OpenSpec validation and archive automation install or invoke OpenSpec
- THEN both consume the same repository-owned pinned version
- AND neither workflow silently floats to an unqualified newer version

#### Scenario: Modified requirement would lose a surviving scenario

- GIVEN a canonical requirement has multiple still-applicable scenarios
- AND a proposed `MODIFIED` delta omits one surviving scenario
- WHEN the qualified compatibility/validation boundary evaluates the change
- THEN the incomplete modified requirement is rejected before successful archive canonicalization
- AND the repository does not rely on archive-time data loss to discover the defect

#### Scenario: Archive canonicalization changes Purpose unexpectedly

- GIVEN an approved change has an exact canonical Purpose contract
- WHEN the selected OpenSpec baseline archives or canonicalizes the change
- THEN deterministic repository compatibility protection verifies the resulting Purpose contract
- AND an unknown, blank, generated-placeholder, duplicated, or otherwise unexpected Purpose transformation fails closed before a validated archive branch is published

#### Scenario: Upstream adds overlapping safety validation

- GIVEN a newer OpenSpec release natively detects a failure class also covered by repository semantic safeguards
- WHEN the repository evaluates whether to simplify its compatibility layer
- THEN overlapping validation alone does not automatically delete the repository safeguard
- AND removal is allowed only when deterministic evidence proves the required repository safety property remains fully enforced without that guard

#### Scenario: Future OpenSpec release becomes available

- GIVEN upstream publishes a release newer than the repository's qualified baseline
- WHEN repository automation runs without an approved compatibility change
- THEN it continues using the currently qualified pinned baseline
- AND adopting the newer release requires a deliberate compatibility reassessment with refreshed immutable provenance

### Requirement: Repository Skill maintenance uses a pinned standard skill-creator baseline

The repository SHALL provide `agents/skills/skill-creator/SKILL.md` as a reusable default-branch Skill-authoring and Skill-maintenance baseline derived from an immutable upstream Anthropic `skills/skill-creator/` revision. The adopted baseline SHALL preserve the complete upstream package resources required by the pinned Skill's advertised behavior rather than substituting a repository-authored prose approximation.

The repository MUST record immutable source provenance sufficient to reconstruct the adopted upstream repository, path, commit, and package tree. Upstream files copied into the baseline MUST remain distinguishable from repository-authored changes. The provenance record MUST contain an explicit Added / Deleted / Modified ledger relative to the pinned upstream subtree; every non-empty entry MUST state the concrete repository reason, and an empty category MUST be recorded as `none` rather than omitted. A later mutable upstream change MUST NOT alter repository runtime behavior until a governed repository change deliberately adopts a new immutable baseline.

The upstream license/attribution file included with the pinned package MUST be preserved with the adopted Skill.

#### Scenario: Scheduled Agent loads the adopted Skill after merge

- GIVEN the pinned `skill-creator` package has been reviewed and merged to the default branch
- WHEN a governed action needs the reusable Skill-authoring or Skill-maintenance procedure
- THEN it loads the repository-owned default-branch `agents/skills/skill-creator/SKILL.md`
- AND it does not fetch mutable upstream `main` as runtime authority

#### Scenario: Upstream package contains bundled behavior resources

- GIVEN the pinned upstream `skill-creator` uses bundled agents, references, assets, viewer code, or scripts for advertised behavior
- WHEN the repository establishes the adopted baseline
- THEN the required pinned resources are preserved under `agents/skills/skill-creator/`
- AND the repository does not silently narrow the baseline to only `SKILL.md`

#### Scenario: Upstream changes after adoption

- GIVEN Anthropic changes `skills/skill-creator/` after the repository's recorded pinned revision
- WHEN a Scheduled Agent executes repository work before a governed baseline-update change is merged
- THEN the repository continues using the currently pinned default-branch Skill package
- AND the mutable upstream change has no authority over current execution

#### Scenario: Vendored package differs from the pinned upstream subtree

- GIVEN the repository-owned Skill directory contains any file addition, upstream-file deletion, or upstream-file modification relative to the pinned subtree
- WHEN provenance for that adopted baseline is inspected
- THEN each Added / Deleted / Modified category is explicitly present
- AND every difference states why the repository requires it
- AND a category with no differences is recorded as `none`

#### Scenario: Adopted package is redistributed in the repository

- GIVEN the pinned upstream package includes its license or attribution artifact
- WHEN the package is vendored into `agents/skills/skill-creator/`
- THEN that artifact remains present with the vendored package
- AND repository provenance identifies the immutable upstream source

### Requirement: Repository-specific Skill governance remains explicit and separate from the vendored baseline

Repository-specific authority and integration guidance needed when using the adopted `skill-creator` SHALL remain clearly identified as repository-authored local content and SHALL NOT be represented as unchanged Anthropic upstream content. The repository SHALL preserve the existing authority ownership boundaries: shared Scheduled-Agent runtime invariants remain owned by `agents/AGENTS.md`, semantic responsibility remains owned by repository governance, and applicable Skills own their bounded procedure and evidence meaning without selection or mutation authority.

Repository-specific guidance MAY be a progressive-disclosure resource beneath `agents/skills/skill-creator/` when it is needed specifically while composing that reusable Skill. The repository MUST record such local additions in the Added ledger with their concrete repository reason. A root-level pseudo-skill document MUST NOT be retained solely as a duplicate general Skill-authoring baseline once its material repository-only guidance has a clear local owner under the adopted Skill.

#### Scenario: Local governance must accompany the upstream baseline

- GIVEN the repository has authority boundaries that are not part of Anthropic's upstream package
- WHEN a governed responsibility composes `skill-creator` for repository work
- THEN the applicable repository-authored governance resource is loaded as a local specialization
- AND the upstream `SKILL.md` is not rewritten merely to embed those repository-specific rules

#### Scenario: Provenance is inspected later

- GIVEN a later maintainer needs to compare the vendored Skill with its upstream baseline
- WHEN they read the repository-owned provenance metadata
- THEN they can distinguish the pinned upstream files from every repository-authored Added / Deleted / Modified difference
- AND every difference has a durable reason instead of relying on conversation memory

#### Scenario: Existing root skill-maintenance guidance is superseded as a baseline

- GIVEN the original Anthropic `skill-creator` is adopted as the standard reusable baseline
- AND material repository-only guidance from `agents/skills/skill-maintenance.md` is preserved under a clear local owner
- WHEN the adoption is implemented
- THEN the root pseudo-skill document is removed rather than retained as a parallel Skill-authoring baseline

### Requirement: Governed Skill work composes skill-creator without changing action authority

Existing governed work SHALL conditionally load the default-branch `skill-creator` when its current scope materially investigates, specifies, authors, modifies, or reviews repository Skill artifacts. The reusable Skill SHALL provide Skill-creation/maintenance procedure and evaluation guidance only; it MUST NOT create a new selection mechanism, determine current work, override the applicable Skill, or acquire semantic/mutation authority.

Unsupported optional upstream mechanics such as a required external CLI, browser, or subagent facility MUST NOT become an unconditional prerequisite for ordinary repository workflow. Governed work SHALL use applicable supported portions of the adopted Skill and SHALL follow its available-environment fallback when the pinned upstream procedure provides one; higher-authority repository/system constraints continue to apply.

#### Scenario: Lead explores a repository Skill problem

- GIVEN `Lead / explore-change` is legally selected for a problem about repository Skills
- WHEN the Lead investigates Skill anatomy, composition, or maintenance behavior
- THEN it conditionally loads the default-branch `skill-creator`
- AND `Lead / explore-change` remains the owner of Explore authority and disposition

#### Scenario: Lead specifies a repository Skill change

- GIVEN `Lead / propose-change` is authoring a formal change whose target materially includes repository Skills
- WHEN it develops the proposal/spec/design/tasks
- THEN it conditionally consumes the default-branch `skill-creator` as Skill-domain procedure/evidence
- AND OpenSpec authoring authority remains with the mapped Propose action and applicable repository governance

#### Scenario: Executor modifies a repository Skill

- GIVEN `Executor / implement-change` has an approved task that creates or modifies repository Skills
- WHEN it performs that task
- THEN it conditionally loads the default-branch `skill-creator` and applicable local Skill-governance specialization
- AND it changes only the approved scope under the mapped implementation action

#### Scenario: Reviewer evaluates Skill-related work

- GIVEN an OpenSpec or implementation review materially concerns repository Skill artifacts
- WHEN Reviewer performs the applicable governed review
- THEN Reviewer may conditionally load the default-branch `skill-creator` to evaluate the Skill-domain contract
- AND Reviewer still produces only the result authorized by the mapped review action

#### Scenario: Optional upstream evaluation facility is unavailable

- GIVEN the adopted upstream Skill describes an optional evaluation mechanism that requires an unavailable CLI, browser, or subagent capability
- WHEN a governed repository action does not require that optional mechanism to satisfy its approved acceptance criteria
- THEN the action does not invent a new runtime dependency or fail solely because that optional facility is unavailable
- AND it uses the pinned Skill's applicable fallback or omits the explicitly conditional facility

### Requirement: Material repository Skill changes carry durable maintenance traceability

Each governed OpenSpec Change that materially adds, modifies, or removes repository Skills SHALL durably declare every materially affected Skill as `Added`, `Modified`, or `Removed` within that Change's own archived traceability. For each declared Skill, the Change SHALL identify the approved source/reference, the responsibility boundary before and after the change or explicitly state that responsibility is preserved, the rationale for the change, and any replacement or supersession target when applicable.

The declaration SHALL be independent from capability delta cardinality. A single capability requirement MAY drive multiple Skill changes, and the repository MUST NOT fabricate one OpenSpec capability delta per Skill file merely to satisfy Skill maintenance traceability.

Wording, formatting, reference-only, or other non-material edits that do not alter Skill responsibility, semantics, composition, trigger behavior, authority, or maintenance meaning MUST NOT require maintenance-trace entries solely because a Skill file changed.

For Skills derived from an external upstream baseline, immutable upstream provenance and current local divergence remain separately owned by the applicable `UPSTREAM.md` contract. Skill-maintenance traceability MUST NOT replace or falsify that upstream provenance layer. Repository-authored Skills with no external upstream MUST NOT receive fictional upstream metadata merely to satisfy this requirement.

Lead SHALL make the material Skill-maintenance declaration part of the approved Change meaning before implementation. Reviewer SHALL verify during OpenSpec review that the declared Skill changes are justified by approved scope and during implementation review that the exact-head material Skill changes match the approved declaration. An undeclared material Skill change, a changed classification/responsibility boundary, or an unexplained removal/addition is a review finding unless the approved Change meaning is revised through the existing governed specification path.

Historical repair introduced after a prior Change SHALL be explicitly retrospective, SHALL link the original durable source evidence, and SHALL NOT rewrite archived artifacts to make the earlier Change appear to have followed a later rule. When an approved repair defines a bounded historical window, every merged implementation Change in that window SHALL be evaluated for material repository Skill Added/Modified/Removed effects; material effects SHALL be declared and non-material or no-Skill effects SHALL be explicitly excludable with rationale rather than silently grandfathered.

#### Scenario: One capability change modifies two Skills

- GIVEN one approved capability requirement requires action-local changes in two existing repository Skills
- WHEN Lead authors and Reviewer evaluates the governed Change
- THEN both Skills are declared as material Skill-maintenance entries with their individual responsibility treatment and rationale
- AND the repository does not require two artificial capability deltas solely because two Skill files change

#### Scenario: Repository-authored Skill is materially modified

- GIVEN a repository-authored Skill has no external upstream baseline
- AND its responsibility, semantics, composition, trigger behavior, authority, or maintenance meaning materially changes
- WHEN the Change is prepared for implementation
- THEN the Skill is declared `Modified` with approved source, before/after or preserved responsibility boundary, and rationale
- AND no fictional `UPSTREAM.md` provenance is required

#### Scenario: Skill is removed because another Skill supersedes it

- GIVEN an approved Change removes a repository Skill
- AND another Skill or responsibility owner supersedes its material responsibility
- WHEN the Change is reviewed
- THEN the removed Skill is declared `Removed`
- AND the declaration identifies the replacement/supersession target and why required capability is preserved or intentionally removed
- AND the maintenance record remains available after archive even though the Skill directory no longer exists

#### Scenario: Skill responsibility is decomposed

- GIVEN an approved Change splits one Skill responsibility across multiple governed Skills
- WHEN the Change is reviewed
- THEN the maintenance declaration identifies the old responsibility boundary and the new owners
- AND each material Added/Modified/Removed Skill is classified without inventing duplicate capability requirements

#### Scenario: Pure wording cleanup is non-material

- GIVEN a Skill edit changes only wording, formatting, or a reference with no semantic effect
- AND responsibility, semantics, composition, trigger behavior, authority, and maintenance meaning remain unchanged
- WHEN maintenance traceability is evaluated
- THEN no Added/Modified/Removed declaration is required solely for that edit

#### Scenario: Upstream-adapted Skill is refreshed

- GIVEN a Skill has immutable external upstream provenance
- AND a governed Change materially updates the repository Skill
- WHEN maintenance traceability is evaluated
- THEN the Change records the material Skill maintenance class/rationale
- AND the applicable upstream provenance/current-local-divergence record is reassessed separately when its represented divergence changes
- AND neither layer substitutes for the other

#### Scenario: Implementation head contains an undeclared material Skill change

- GIVEN Reviewer inspects an exact implementation head
- AND that head materially changes a repository Skill not covered by the approved Skill-maintenance declaration
- WHEN `Reviewer / review-implementation` applies the gate
- THEN the review returns a finding
- AND internal capability Proposal↔Specs↔Design↔Tasks consistency does not excuse the unexplained Skill drift

#### Scenario: Later Change repairs a bounded historical window

- GIVEN older completed Changes materially modified repository Skills before this requirement existed
- AND a later governed Change is explicitly approved to repair traceability across a bounded historical window
- WHEN the later Change records the historical maintenance explanation
- THEN every merged implementation Change in that window is evaluated
- AND material Skill effects reference their original Issue/implementation/archive evidence and are identified as retrospective
- AND a source Change with no material Skill effect may be explicitly excluded with rationale
- AND the repair does not edit older archived Changes to imply the newer rule existed at that time

### Requirement: Test-first delivery and independent engineering review preserve observable behavior

For executable feature or defect-correction work, Executor SHALL use the repository-owned TDD procedure to develop one observable behavior at a time through a relevant public test seam: a test with independently derived expected behavior, an intended target RED before implementation, and the minimum sufficient implementation yielding GREEN. The next behavior cycle SHALL follow the prior cycle rather than batching tests and implementation horizontally. A test double SHALL preserve the contract of the substituted boundary; implementation-coupled tests SHALL NOT be used as a substitute for relevant observable behavior coverage.

For each executable behavior developed under this requirement, actual repository-supported CI evidence SHALL establish that the test was executed against a revision before the target implementation and failed for the missing or incorrect target behavior, and that the corrected behavior subsequently passes. Static, syntax, import, setup, fixture and unrelated failures MUST NOT qualify as intended RED. A test added only after implementation MUST NOT be reported as Test First. Previously developed behavior retains its actual history; prior verified work MUST NOT be replayed merely to fabricate retrospective RED evidence. The existing approved CI-only, static-first and normal development iteration contracts remain applicable; this requirement MUST NOT add a CI mode, runner, durable TDD state or new selection mechanism. A test cycle may save durable partial work but does not establish actual task completion; current qualified task criteria and applicable exact-revision, full regression/quality, independent review and publication gates remain required.

For material changes to Skill or procedural decision behavior with no new executable behavior, the changed behavior SHALL be evaluated using applicable Skill/config inputs, fixed discriminating cases and actual before/after decisions, not a claim of executable CI RED. Non-material wording, formatting, reference-only or other documentation changes without changed procedural behavior do not require this evaluation. Existing mechanical verification and independent exact-revision review SHALL still apply. A text-presence assertion alone MUST NOT establish semantic Skill behavior. Unavailable execution evidence MUST NOT be represented as a successful test or used to reduce approved requirements.

Independent Implementation Review SHALL own proactive refactoring assessment of the exact reviewed implementation and test evidence. Executor SHALL retain responsibility for minimum sufficient correct implementation, actual regression correction and substantiated in-scope finding correction, not independent acceptance of its own work. Reviewer MUST NOT modify its own reviewed target or introduce a blocking condition for merely advisory improvement. Necessary corrections SHALL use the existing evidence-based finding closure contract, including independent re-review of the corrected exact revision.

OpenSpec Review and Implementation Review SHALL consume the repository-owned shared engineering knowledge appropriate to the reviewed stage. OpenSpec Review considers observable design and slice feasibility risks before implementation; Implementation Review considers actual implementation, architecture, test quality and refactoring opportunities. Engineering principles, design patterns, smells and general standards supplied as knowledge are advisory heuristics; they SHALL NOT create additional binding requirements, mechanical gates, fixed review checklists or mandatory item-by-item reports. Blocking findings remain governed by existing approved requirements or applicable invariants, exact evidence, stage and observable closure.

Within the affected scope, tests SHALL be retained, rewritten, consolidated or retired according to the existing authoring and review ownership rules. Retirement or replacement SHALL preserve still-applicable behavior, unique regression, supported compatibility and safety guarantees through verified equivalent or stronger coverage, or authoritative evidence of contract retirement. Tests MUST NOT be weakened, skipped or redefined merely to achieve GREEN, and obsolete implementation need not be preserved solely to satisfy obsolete assertions. The existing delivery evidence SHALL identify the affected guarantee, rationale and replacement or retirement evidence for independent review, without a new test registry or repository-wide cleanup obligation.

Author verification SHALL evaluate completeness, correctness and consistency of the actual approved outcome: Lead checks the full material artifacts and independently observable caller/owner slices against the applicable contract; Executor verifies actual behavior, affected design responsibilities, safety and required retirement using current source and evidence, including actual archive content when applicable. A checked task or green mechanical gate alone SHALL NOT establish complete behavior. Author verification SHALL localize omitted or incorrect criteria and missing or contradictory evidence to the appropriate existing correction responsibility before claiming completion; it does not create independent Review PASS or an extra gate. An independent Reviewer SHALL derive expectation from approved meaning and exact subject in a distinct trusted clean execution, rather than treating author conclusions or tests as the oracle. For changed material procedures use discriminating actual before/after cases and controls at the real adapted responsibility, preserving known valid alternatives and existing ownership.

#### Scenario: A focused behavior establishes genuine Test First

- GIVEN an approved Slice requires multiple observable behaviors
- WHEN Executor develops one behavior through an agreed public seam and repository CI establishes the intended missing-behavior failure before implementation
- THEN Executor implements only enough behavior to achieve GREEN before the next behavior cycle
- AND the exact CI and revision evidence supports Test First
- AND partial work may be saved while qualified task completion remains subject to all required current criteria

#### Scenario: An unrelated failure or retrospective test does not establish RED

- GIVEN a failing test run is caused by a static, syntax, import, fixture, setup or unrelated regression failure, or the purported test-only revision already contains the target implementation
- WHEN the TDD evidence is assessed
- THEN the evidence does not qualify as intended Test First RED
- AND no successful RED or qualified task completion is manufactured

#### Scenario: Behavior test uses a representative public seam

- GIVEN an interface changes and an internal test double does not implement a required operation
- WHEN Executor and Reviewer assess the affected regression
- THEN they preserve the meaningful observable guarantee and correct the interface mismatch using an appropriate real collaborator or representative boundary substitute
- AND they do not remove the regression solely because an implementation-specific test double fails

#### Scenario: Skill behavior is evaluated without pretending Python RED

- GIVEN a governed change materially changes Skill or procedural decision behavior and introduces no new executable behavior
- WHEN Executor evaluates identical discriminating inputs before and after the relevant Skill change
- THEN the actual decisions and consulted source revisions establish the target semantic behavior evidence
- AND the existing mechanical quality gates and independent review remain required
- AND the semantic evaluation is not reported as executable CI RED

#### Scenario: OpenSpec Review examines a foreseeable delivery risk

- GIVEN a proposed Slice combines coupled interfaces and postpones behavior verification, while another plan has an appropriately small verifiable scope
- WHEN independent OpenSpec Review consumes the shared engineering knowledge and reviews the design and task plan
- THEN it can identify a demonstrable approved-requirement or delivery-feasibility violation before implementation
- AND a harmless alternative design or heuristic smell is advisory rather than a new acceptance gate

#### Scenario: Independent implementation review owns necessary refactoring assessment

- GIVEN the implementation has GREEN evidence and the exact reviewed revision contains an evidenced in-scope design or test defect
- WHEN Implementation Review assesses the revision
- THEN Reviewer records a substantiated finding using the existing closure contract
- AND Executor performs or substantiates the correction without self-clearing the finding
- AND independent Reviewer verifies closure on the exact corrected revision
- AND an unrelated aesthetic suggestion does not block PASS

#### Scenario: Superseded test differs from unique regression protection

- GIVEN an affected test asserts an obsolete implementation detail and another test protects a still-applicable unique safety or regression guarantee
- WHEN Executor evaluates test retirement and Reviewer independently inspects the evidence
- THEN the obsolete assertion may be retired with verified replacement coverage or authoritative contract retirement
- AND the unique applicable guarantee remains verified
- AND deleting or weakening a valid expectation merely to achieve GREEN is not accepted

#### Scenario: Green checked implementation omits a requirement
- GIVEN approved behaviors include an observable outcome absent from a green candidate whose tasks are checked
- WHEN the author verifies and an independent Reviewer assesses the actual current caller against approved meaning
- THEN the omitted requirement is localized with expected and observed evidence and an observable closure condition
- AND the responsible owner corrects within approved scope rather than treating markers as completion.

#### Scenario: Practical slice and archive verification
- GIVEN an authored plan has a slice that cannot independently prove its outcome on N-1, or a final archive omits an applicable canonical scenario
- WHEN the existing author and independent reviewer assess the actual respective artifacts
- THEN the affected criterion and feasible correction are identified before acceptance
- AND a verified valid alternative or a complete preserved archive is not rejected merely for different implementation or presentation.

### Requirement: Governance authority has one owner per native work responsibility

Normative governance SHALL be read from current default branch. Canonical OpenSpec and approved material artifacts own meaning; repository executable chooser owns deterministic selection; existing trusted writer owns exact native authorization and mutation; native work facts own observable progress, skills own procedures and Lead/Reviewer/Executor own semantic responsibility, Human owns reserved decisions. No prose topology, persisted route, second selector, mailbox, or carrier progress authority. Human-readable views SHALL remain derived/non-authoritative and cannot grant progress or authority. Quality and trusted exact review remain independent; external cadence is transport only. README is orientation, agents/AGENTS.md shared execution invariants, applicable Skill procedure, current default-branch executable chooser selection, trusted writer actual mutation authorization and observation, OpenSpec approved meaning, external product schedule cadence. A consumer MUST reuse the applicable authoritative evidence rather than reproduce the same normative decision; documentation SHALL link to owners and avoid copy synchronization. Source tests verify behavior rather than prose topology.

#### Scenario: Skill, view and schedule do not select or authorize
- GIVEN conflict among a rendered workflow, local skill advice, historical route or scheduling metadata and current default-branch authority and native facts
- WHEN normal work is considered
- THEN the one chooser determines eligible useful work and the narrow writer independently checks exact affected-source authority
- AND the other surfaces cannot choose a successor or grant mutation.

#### Scenario: Mutation actuator cannot become an orchestration owner
- GIVEN an applicable native operation needs a separate actuator
- WHEN invoked by the authorized writer
- THEN it performs only that exact allowed operation and returns actual observations
- AND no independent workflow, progress metadata, approval or successor comes from the actuator.

### Requirement: Repository Skills preserve standard anatomy and bounded responsibility provenance

Every repository-authored Skill package under `agents/skills/` that is consumed as a Skill SHALL provide a `SKILL.md` with YAML frontmatter containing at least a stable `name` and a trigger-oriented `description` consistent with the Skill's actual bounded responsibility. Adding standard Skill metadata MUST NOT itself expand selection, responsibility authority, Human authority, or approved work semantics.

When a repository Skill materially derives from, adapts, decomposes, or composes behavior from an actual upstream Skill, the repository SHALL keep reproducible Skill-local provenance identifying the upstream repository, exact Skill path, and immutable upstream revision inspected. That provenance SHALL classify the local relationship and SHALL record every material local Add, Delete-or-omit, and Modify responsibility difference with a concrete repository policy, role split, environment/tool, or ownership reason and a maintenance implication.

A repository-original Skill with no actual upstream Skill equivalent MUST NOT invent an upstream mapping merely to satisfy provenance uniformity. Reusable upstream responsibility moved to another local owner SHALL identify that owner rather than appearing as an unexplained omission.

#### Scenario: Mapped repository Skill lacks standard frontmatter

- GIVEN a repository-authored mapped Skill has executable work procedure content
- AND its `SKILL.md` does not contain required YAML frontmatter with `name` and `description`
- WHEN repository Skill-conformance regression evaluates the Skill
- THEN the Skill fails structural conformance
- AND the repository does not treat historical routing metadata elsewhere as a substitute for standard Skill anatomy

#### Scenario: Standard metadata preserves existing responsibility authority

- GIVEN an applicable work Skill receives standard `name` and `description` frontmatter
- WHEN the normalized Skill is consumed by Scheduled-Agent execution
- THEN its applicable procedure, responsibility, approved scope and evidence meaning remain governed by the current default branch and appropriate Skill; no selection or effect authority derives from metadata
- AND the metadata does not create a new selection mechanism or broaden the Skill's legal mutation scope

#### Scenario: OpenSpec-derived Skill records immutable responsibility provenance

- GIVEN a repository Skill materially adapts an upstream OpenSpec Skill
- WHEN its provenance is inspected
- THEN the record identifies the upstream repository, exact Skill path, and immutable revision
- AND it classifies the local relationship such as semantic adaptation or repository-specific composition
- AND every material local addition, omission, or modification states the concrete reason and maintenance implication

#### Scenario: Upstream responsibility is intentionally decomposed across repository owners

- GIVEN an upstream Skill responsibility is split across repository Lead, Reviewer, Executor, automation, or multiple mapped Skills
- WHEN the local delta ledger records that difference
- THEN it identifies the exact local owner of each moved responsibility
- AND explains the repository role/stage or environment reason for the decomposition
- AND the decomposition is not represented as unexplained upstream drift

#### Scenario: Repository-original Skill has no upstream equivalent

- GIVEN a repository Skill implements a repository-specific responsibility with no actual upstream Skill equivalent
- WHEN provenance requirements are evaluated
- THEN the repository records or classifies it as repository-original where needed for maintenance
- AND it does not fabricate an upstream path, commit, or semantic mapping

#### Scenario: Future upstream refresh can distinguish intentional local deltas

- GIVEN a later maintainer compares a repository Skill with a newer upstream Skill revision
- WHEN they inspect the Skill-local provenance and delta ledger
- THEN they can distinguish unchanged upstream responsibility from intentional local additions, omissions, and modifications
- AND unexplained differences remain review findings rather than being accepted as historical customization

### Requirement: Independent implementation review findings bind approved scope and observable closure

For independent implementation review, every blocking Finding SHALL identify (1) the violated Human-approved requirement or currently applicable invariant, (2) reproducible or inspectable evidence tied to the exact reviewed revision, (3) the delivery stage and gate whose current exit criterion is unsatisfied, and (4) an observable, testable closure condition. The Reviewer MUST separate a demonstrated defect from a suggested implementation mechanism and MUST evaluate an alternate implementation or valid counterevidence against the same original closure condition. A suggestion or advisory improvement MUST NOT become an additional binding requirement without an approved semantic/scope change.

For Executor, a Reviewer Finding SHALL be independently checked against approved meaning, exact evidence and the applicable delivery stage before code or Skill changes. Executor SHALL correct only substantiated, in-scope defects with the smallest sufficient implementation and SHALL verify the original failure/counterexample or equivalent evidence. Executor MUST retain contradictory evidence or a demonstrated alternative in the existing review record for independent Reviewer adjudication and MUST NOT self-clear Reviewer PASS. If correction requires materially changing approved semantics, responsibility or scope, Executor MUST stop and return the material question to Lead for authorized semantic correction and renewed independent semantic acceptance before implementation resumes. Existing exact-head review, required downstream checks, non-idempotent no-replay, and mutation authorization remain in force.

The same evidence and closure semantics SHALL apply to independent OpenSpec review and conditional archive scope within the existing review phases, with the appropriate semantic author or Executor owning correction. For every blocking finding the independent Reviewer SHALL identify the approved criterion, expected and observed behavior or explicit missing evidence, precise reviewed source, applicable review boundary and observable closure. The author SHALL assess and address each associated claim without self-clearing it; independent adjudication SHALL distinguish accepted evidence, unapplied or unresolved claims, material questions and advisory suggestions. Material meaning remains Lead-owned under current authorization; no new review authority or gate is introduced.

#### Scenario: Current materialization preimage contradicts the requested write

- GIVEN the currently reviewed materialization requests a path whose intended exact preimage does not match current observed content, as in PR #455
- WHEN Reviewer judges the relevant materialization/safety gate
- THEN the mismatched preimage is a substantiated `CONTRADICTORY` condition and the original actual preimage and requested-effect evidence are preserved
- AND zero unauthorized Git mutations are accepted as closure
- AND Reviewer does not require a preferred alternative mechanism if an independently proven correction satisfies the same invariant and closure condition

#### Scenario: RED-stage diagnostic is assessed at its own stage boundary

- GIVEN an approved RED-stage counterexample is under review, as in PR #453
- WHEN the observed failure is the intended failure caused by the missing target behavior
- THEN Reviewer evaluates that RED evidence against RED's exit criterion
- AND Reviewer MUST NOT block RED merely because later GREEN, regression, type-check or merge gates have not yet completed
- AND those later-stage gates remain mandatory at their own applicable boundaries

#### Scenario: Historical UNKNOWN does not grant replay or perpetual unrelated blockage

- GIVEN an earlier accepted non-idempotent Effect has an unresolved historical `UNKNOWN`, as in Issue #435
- AND a separately authorized correction is proposed without replaying that original Effect
- WHEN Reviewer considers whether the historical uncertainty blocks the correction
- THEN the original non-idempotent Effect remains subject to no-replay and no unfounded inference of completion or absence is made
- AND a blocking Finding identifies the concrete currently conflicting target/effect and observable release condition rather than relying only on hypothetical historical uncertainty
- AND the affected unresolved effect remains under its actual no-replay and applicable authority/postcondition boundary

#### Scenario: Executor produces counterevidence or a valid alternative repair

- GIVEN Reviewer has recorded a blocking Finding with an approved invariant, exact revision, stage and observable closure condition
- AND Executor independently verifies the evidence and produces either an in-scope alternative fix or counterevidence
- WHEN implementation is submitted for independent re-review
- THEN the Reviewer adjudicates against the original closure condition, not a newly preferred mechanism
- AND Executor does not mark its own Finding resolved or expand the scope
- AND any material spec or approved-scope change is returned to Lead for authorized semantic correction and renewed independent semantic review

#### Scenario: Shared correction respects subject ownership
- GIVEN a proposal contains an unsupported delivery slice and an implementation or archive contains an independently demonstrated missing approved behavior
- WHEN the corresponding independent review identifies the exact evidence and closure condition
- THEN the existing Lead corrects proposal meaning and the existing Executor corrects in-scope implementation or archive content
- AND neither author can self-accept or silently downgrade a material question, and independent Reviewer accepts valid alternatives against the original condition.
