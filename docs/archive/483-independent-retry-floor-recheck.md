# #483 independent exact isolated retry-floor correction recheck
2027-01-01; independent continuation of report libfile_f1c19bd6617881918ed793e680278954. This is bounded engineering requalification, not formal proposal/implementation review, native gate, admission or release.

## Verdict
**PASS / previous specific finding CLOSED** for isolated candidate exact restoration, scoped correction and observable retry-floor behavior. The corrected candidate remains comparative/engineering evidence only; actual Dot normal general trusted-host binding, manual/scheduled selected execution, writer acceptance, actual CI, dependency/current applicability, formal admission and release/deployment remain UNKNOWN. No native calls, writes, normal wake or #593 action during this recheck.

## Exact source identity
Independently transferred from Library libfile_ca3e885f47b48191ae91b51ab8ed5d28, version0, 1,722,000 bytes, SHA256 95184cedacf553a21d11c0591a4f83c21c392c89030ebaa1662e8b9377026f2a confirmed using Library transfer helper. ZIP CRC and all five manifest checks exact. Fresh clone of contained bundle: candidate e43ec4bd62e569ddfa1ebfd7996660955a926068, tree 4b3a2e527b6e4e2e91c89870afd16b5433c85a82. Test-only parent a5b3e05bebde106669f1f28cd7efe7c7a04cc1da; exact previous candidate grandparent dc759e76c7905b0f355cac401c10162e5e70a469, tree 66dde66f841e9cb02a9ae1bac39362c500bf961e; native main exact source tree 00feaf1353e7bfbd0bceaa5a1dc1b133a34f3bae (synthetic local parent, not native commit identity). Clean checkout, git fsck --full --strict PASS. Parent/candidate archived manifests match actual git ls-tree -r (457/457 each). Correction is exactly two files, scheduled_agent_work_mode_wake.py and test_native_work_writer.py (114 insertions, 26 deletions). Overall six-file scope relative to deployed main unchanged, #597/root AGENTS/standard .agents/skills/canonical unchanged. Native writer implementation exact unchanged from prior independently reviewed candidate.

## Independent behavioral discriminator(s)
The previous independently reproduced 503 Retry-After defect occurred because early transient return bypassed parser. Correction uses existing header parser and existing delta/date parser, at shared connector_failure owner for all previously retryable transient HTTP statuses 500/502/503/504, raw and normalized native envelopes; takes max(backoff, observed delay), blocks malformed/ambiguous header, retains same three-attempt/180s existing elapsed/wait budget. Existing 403/429 rate parser continues, not replaced. No new counter, retry owner, workflow state, authority or mutation replay. RFC9110 §10.2.3: https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3. The shared classifier can classify a write error but the writer still calls execute at most once and uses existing exact readback, as no writer code changed.

On independently restored exact source, public ConnectorCurrentReader.read_object, controlled get/wait/monotonic substitutes:
1. Original nested structured status '503' Retry-After=120: GET, WAIT120.0, GET, result success {number:483}. Previous .25s behavior gone.
2. Sequential nested 503 Retry-After=100, then 100: GET, WAIT100, GET, budget-limit UNKNOWN, no third request.
3. Raw HTTPError 502 Retry-After=120, first service advances elapsed clock 61s: one GET, no wait or subsequent request, budget-limit UNKNOWN.
4. Raw 500 conflicting case-variant Retry-After=5 and 1: one GET, no wait, not-retryable UNKNOWN.
5. Nested 504 duplicate conflicting case-variant headers: same held outcome.
6. Nested 504 with header absent: GET, WAIT.25, GET, normal observed success.
All six independently constructed controls passed. They establish caller behavior under represented inputs, not real service latency, naturally observed HTTP errors, full host callback compatibility, or general service economics. No unrelated tests repeated. Scope-specific actionable finding is closed.

## Archived evidence inspection
ZIP includes source-bound test-only RED a5b3e05 (expected 120, observed .25 under prior production source; one failed), exact correction GREEN e43ec4b, 52 tests passed 0.73 sec, Ruff/format/Mypy two paths PASS. Inspected recorded identity/logs and verified actual Git source lineage; these are local author checks, not new hosted CI/Test First evidence. New targeted independent controls above are separately executed. Existing prior 206-test evidence remains tied to previous candidate, not relabeled exact full candidate test run.
