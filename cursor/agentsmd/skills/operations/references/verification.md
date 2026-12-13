
# Verification

Proof comes from the Issue/authorized task, project instructions, selected
procedure or external Skill, and risk. Use TDD for bug reproductions and high-risk behavioral seams; otherwise
test the highest practical seam. Before editing a test file or designing
behavioral proof, read [test design](test-design.md) in full; it owns faithful seams, independent oracles, and failing-before
evidence. Use [code-review](../procedures/code-review/index.md) for review method and impact analysis. Self-review the complete diff for acceptance, rules,
scope, secrets, generated files, and unrelated changes. Verify the final artifact
when lower-level checks cannot prove required behavior.

When an existing test fails after an intended change, decide what it protects
before editing it. Delete a test that protects no valid requirement. Rewrite one
that froze incidental detail, such as exact lists, counts, order, or whole
snapshots, to assert the requirement so the next compatible addition passes.
Otherwise fix the code. Never only update expected values to the new output.
Report which case applied.

For a claimed reproduction or fix, name the expected state, broken state, and
observation that distinguishes them. Inspect evidence, not just its existence or
a worker's summary. The planner accepts delegated work; an unavailable agent or
tool never waives required proof. [project-verification](../procedures/project-verification/index.md) owns reusable product-driving recipes
and [observations](../procedures/project-verification/references/observations.md).
For a visual-preservation contract, read [visual parity](visual-parity.md) in full.
For an explicitly requested model/workflow evaluation, read [evaluation](evaluation.md) in full.
These methods do not add synthetic behavioral release gates or override a
Project's declared proof boundary.

Before driving the product, read its existing verification pointer from project
`AGENTS.md`, or `.toolboxmd/verification/index.md` when present. Pass that exact
path to workers and read it directly in full; delegated agents may not discover project
skills. If missing support prevents a reliable observation, select
[Project verification](../procedures/project-verification/index.md). Ordinary
repository checks need no new verification procedure.

Record retained observations on the owning Issue or PR. CI results
and runner-owned reports keep their existing durable owners.

## Live Verification

When required, exercise the exact artifact/commit through the production public
path and runtime, with real APIs, accounts, auth, permissions, quotas, and credits
where applicable and explicitly authorized. Tests, mocks, fake harnesses, synthetic
responses, and shallow smoke checks are not Live Verification. If prerequisites
are unavailable/unauthorized, report not live-verified; required Live Verification
remains blocked.

## Independent review

A reviewer that only reads a diff creates no worktree; only test runs need one.

Each authored implementation slice needs independent review of its exact SHA by
an agent that did not author it, delegated under core execution routing. The exception is a slice consisting solely of an exact
user-approved prose replacement, matching expected-text assertions, and required version
bookkeeping; self-review and relevant checks still apply.

Paste this blocking bar verbatim into every reviewer brief (do not rely on a
link to `code-review`, because reviewers may not load it):

```text
Classify each finding as `blocking` or `note`. A finding is `blocking` only
when it breaks an acceptance criterion, loses data, or opens a security hole
on a reachable path with a named reaching input or event that the system's
real users, deployment, and data sources can produce (who can supply the
value at the reviewed boundary, an untrusted caller included, and what enforces
a limit there; or a concrete event such as a restart between two writes or two
concurrent calls the deployment actually makes). Everything else is a `note`
and never fails the round, including speculative edge cases, cases with no
named reaching input or event, and triggers outside that real use, such as a
millisecond race or a multi-user collision in a single-user tool. Also report
when the diff has grown far past what the Issue needs.
```

Only `blocking` findings fail the round. File `note` findings as follow-up
Issues or drop them; do not fix them in the same PR by default. After three
consecutive review rounds produce `blocking` findings in the same area, stop
patching in place: split that part into its own Issue or redesign it, and
report to the user.

On GitHub, record the verdict as commit status `review/independent` on the
exact reviewed SHA through the repository's authenticated `gh` account. The
reviewer posts it. When the reviewer cannot write, the planner posts `pending`
at dispatch and relays the reviewer's findings and verdict unchanged, as the
comment and the status. Post `pending` when review starts, linking the PR.
When it ends, first publish the findings as a PR comment or review, then post
`success` when no blocking finding remains or `failure` otherwise, with a
one-line summary under 140 characters linking those findings. `gh` fills
`{owner}` and `{repo}` from the current checkout:

```sh
gh api repos/{owner}/{repo}/statuses/<sha> -f state=<pending|success|failure|error> \
  -f context=review/independent -f description='<one-line verdict>' \
  -f target_url=<PR or findings URL>
```

If review stops without a verdict, post `error` with the reason, so `pending`
never stays on an abandoned review; tools read `error` as a failure. A new push
starts without this status; review its head again. An exempt slice posts no
status, so tools show it as waiting for review; record its exemption on the PR.

A deterministically generated promotion PR may use generated-scope validation only
when a trusted generator reproduces its exact diff from reviewed inputs, all changes
lie within declared generated paths, and exact-candidate validation proves this.
Authored changes retain review. Before applying review fixes to dependent layers,
read [orchestration](orchestration.md) in full for the stack-fix procedure.

## Machines and complete coverage

Use GitHub-hosted runners for ordinary CI/release builds; Project proof adapters
may choose machines for reusable affected tests. Development machines serve agent work
and platform proof, human workstations acceptance. Production-connected machines
serve only authorized trusted-artifact activation, health checks, and rollback;
never run untrusted PR code there.

The complete merge gate covers the whole merge unit. The complete release gate
binds coverage and identity to the exact release SHA. Before declaring/reusing
scoped proof, read [its contract](scoped-proof.md) in full: a trusted explicit
Project policy may combine unaffected complete-baseline coverage with current
affected/artifact proof. Ordinary changed-scope checks remain feedback. Unsupported
scope stops with a reason; explicitly choose complete proof. Report executed,
reused, and unverified coverage separately. Retain independent review and fresh
external-state checks.

## Evidence and reuse

Bind evidence to Issue/task, branch, exact base/head, commands/results, reviewer/
verdict, version transition, artifact digest, external target, authority, timestamps where state can drift, and lifecycle state. Summaries or earlier runs cannot
replace exact current proof.

Assign each check an owner and retain command, result, and exact candidate.
Coordinator/worker may reuse that proof without duplicate runs when candidate,
relevant environment, and input assumptions are unchanged. Changed inputs, stale
external state, or incomplete evidence require affected revalidation under scoped
policy, otherwise complete proof. Reuse never waives independent review, release
identity, complete coverage, or fresh external-state checks.
