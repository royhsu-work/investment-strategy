## MODIFIED Requirements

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
