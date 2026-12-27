# M8 completion report — final review and publication preparation

**Status: APPROVED by the repository owner on 2026-12-27. M8 is complete.**
This report exists because the README's own status table recorded
"M8 | Completion report | not started", and a milestone cannot close without
one. The engineering and publication-preparation closeout is **complete**.

In the same decision the owner **accepted public deployment as a permanent
deferral**. AgentFlow is a locally-run project by decision, not by oversight —
see §5.

**Written: 2026-12-19. Approved 2026-12-27.** Every figure below was produced
by a command that ran during this closure, or is cited from an artefact in
this repository with its location named. Where something was *not* re-run, it
says so. **The findings below are preserved as written and as approved** —
the 2026-12-27 approval updated this report's status and its closure
requirements, and changed none of its evidence, measurements or limitations.

---

## 1. Scope

M8 was final review and publication preparation: confirm the repository is fit
to be read by a stranger, that its claims match its code, that nothing
sensitive is committed, and that a clean clone reproduces.

It was **not** deployment. No hosting was provisioned and none was intended.

---

## 2. What was verified, and by whom

Two categories, kept apart deliberately. A green CI run is **corroboration,
not a substitute** for having executed a test — it is evidence that the test
passed on a runner, not evidence that anyone re-checked it here.

### 2a. Executed directly during this closure

Run on 2026-12-19 and re-run on 2026-12-20, both against commit `5ee29d1`
(= `origin/main` = HEAD). Identical results both times.

| Check | Command | Result |
|---|---|---|
| Backend tests | `uv run pytest -m "not integration"` | **282 passed, 8 skipped, 182 deselected** |
| Frontend tests | `pnpm test` | **58 passed, 10 files** |
| Frontend lint / types / build | `pnpm lint`, `typecheck`, `build` | pass |
| Backend lint | `uv run ruff check .` | pass |
| Backend format | `uv run ruff format --check .` | pass |
| Backend types | `uv run mypy app` | **no issues, 70 source files** |
| Architecture boundaries | `uv run lint-imports` | **4 contracts kept, 0 broken** |
| Frontend advisories, production | `pnpm audit --prod` | **no known vulnerabilities** |
| Frontend advisories, all | `pnpm audit` | **no known vulnerabilities** |
| Lockfile consistency | `pnpm install --frozen-lockfile` | succeeds, and leaves the lockfile unmodified |
| Browser suite enumerated | `playwright test --list` | **34 tests in 6 files** — 33 Chromium, 1 Firefox |

Within the 282 backend tests are **19 admission tests and 7 rate-limit
tests**, which are the tests covering deployment blockers 1–4 (§5).

### 2b. Inherited — passed in CI on this exact commit, NOT re-run here

Run `47636704817`, conclusion **success**, `headSha` confirmed equal to HEAD.
Five jobs, all green:

| Job | Covers | Re-run in this closure? |
|---|---|---|
| Backend (lint, types, boundaries, tests) | includes the **182 integration tests** needing PostgreSQL and Redis | **No** — services not started |
| Browser end-to-end (real stack, offline profile) | the 34 Playwright tests **executed** against a live stack | **No** — enumerated only, not executed |
| Frontend (lint, types, tests, build) | — | Yes, independently |
| Secret scan | full history | **No** |
| Dependency audit (advisory) | — | Yes, independently |

**What this means for approval.** The integration suite, the browser suite and
the secret scan are supported by CI on the exact commit and by nothing this
closure did. That is good evidence. It is not the same claim as §2a, and this
report does not merge the two.

---

## 3. The local clone was five commits behind, and is not any more

A defect found during the workspace reconciliation rather than during M8
itself, and worth recording because of how it hid.

`git status` reported a clean tree with nothing to push. Both statements were
true and together they were misleading: `origin/main..HEAD` was empty because
local HEAD was an **ancestor** of `origin/main`, not because the two matched.
A status check cannot detect this; `git log HEAD..origin/main` can.

The five commits were two real changes and three merge commits from two pull
requests:

```
5ee29d1  Merge pull request #1 from snmshahzaib/docs/recruiter-readme
343f5c4  Merge branch 'main' into docs/recruiter-readme
d87e11e  Merge pull request #2 from snmshahzaib/fix/frontend-advisories
c41b317  fix(deps): patch cross-spawn, dompurify and minimatch advisories
e8661fe  docs: add demo walkthrough and an at-a-glance summary to the README
```

Resolved by `git merge --ff-only origin/main` on 2026-12-19 — a pure
fast-forward, so no merge commit and no possibility of conflict. Exactly five
files changed: `README.md`, two demo media assets, `frontend/package.json`
and `frontend/pnpm-lock.yaml`. **No application source file was touched.**

The advisory fix adds pnpm `overrides` for `cross-spawn`, `dompurify` and
`minimatch`, with the lockfile regenerated. `pnpm audit` now reports no known
vulnerabilities, so the overrides are effective rather than merely present.

---

## 4. Documentation defects found and fixed

### `CLAUDE.md` was three milestones stale, for the second time

It read **"Milestone: M5 complete — M6 in progress"** while `README.md`
recorded M8. Its own next paragraph warned that it had been three milestones
stale when M6 audited it — so it had drifted by the same margin twice.

**Fixed by removing the status line rather than correcting it.** A status
statement in an instruction file is a statement nothing re-checks for
correctness; correcting it a third time would have set up a fourth drift. The
section now points at `README.md` and at the workspace-level
`PROJECT-INVENTORY.md`, and explains why.

### Three documents disagreed about completion

| Source | Said |
|---|---|
| Workspace `CLAUDE.md` | "Complete and PUBLIC" |
| This repository's `README.md` | M8 "complete — awaiting review"; completion report "not started"; "not publicly hosted yet" |
| This repository's `CLAUDE.md` | "M5 complete — M6 in progress" |

The README was correct. Both `CLAUDE.md` files have been corrected, and the
workspace now records AgentFlow as **in progress**, not complete.

**Historical reports were deliberately not rewritten.**
`docs/milestones/m6-report.md` still says five gates are open with "three
settings that currently do nothing", which was accurate at M6; M7A then
implemented four of the five. Editing an approved report to match a later
reality would destroy the evidence of what was known when it was signed off.

---

## 5. Deployment status — stated plainly

**This application has never run anywhere but a local Docker host.** There is
no hosted environment, no URL and no cloud resource. "Public repository" is
not "deployed", and the two must not be conflated.

Of the five deployment blockers in [`../security.md`](../security.md):

| # | Blocker | State |
|---|---|---|
| 1 | Access control for live research | implemented and tested (M7A) |
| 2 | Daily usage and spend ceilings | implemented and tested (M7A) |
| 3 | Per-session task limit | implemented and tested (M7A) |
| 4 | Rate limiting under concurrency and Redis failure | implemented and tested (M7A) |
| 5 | Secret handling for a hosted environment | **procedure written, never executed** |

Items 1–4 are enforced at admission and verified by `scripts/abuse-check.sh`
against a running stack. **That script was not re-run during this closure** —
it requires a live stack, and the workspace infrastructure policy permits one
active development stack at a time, which is currently CRM Voice Agent's live
service. Its own documentation states 21 checks; the script has nine static
`check` call sites, one of them inside a loop, so 21 is a plausible runtime
total that **this closure did not reproduce**. The M7A evidence stands as
approved; this report does not re-assert it.

Item 5 cannot be called done: no host exists, so nothing has been carried out.
**Hosted secret handling remains unexecuted.** The procedure is written and
reviewed, and it has never been run against a real hosted environment, because
there is no such environment to run it against. It is recorded as a permanently
deferred gate, **not a cleared one**, and nothing in this closure should be read
as saying the deployment controls were completed.

**Public deployment is permanently deferred by the owner's decision of
2026-12-27.** This followed an evaluation of Hetzner, Oracle Cloud Always Free
and Hostless, none of which qualified within the project's constraints — no
payment card, and the free tiers that remained were too small to run the stack.
The deferral is a decision, not an open task: blocker 5 is closed as deferred
and is no longer a closure requirement. Should a qualifying host appear later,
item 5 is the gate to execute first.

**The honest reading:** four gates are cleared, the fifth is permanently
deferred with its procedure unexecuted, and **the project is not deployed and
is not going to be** under the current decision.

---

## 6. What is NOT claimed

- **No deployment.** No hosted environment has ever existed, and public
  deployment is now permanently deferred by owner decision.
- **No public live demo.** There is no URL to visit.
- **Hosted secret handling was never executed.** The procedure exists on paper
  only; deployment blocker 5 is deferred, not completed. The deployment
  controls were not carried out.
- **No performance or load figures.** None are measured, so none are claimed.
- **Live evidence is from free models only.** The paid profile is implemented,
  disabled and untested. Free preview models are materially weaker.
- **Claim checking is not fact checking.** It establishes that a retrieved
  source *states* a claim. A wrong source yields a wrong claim marked
  "supported".
- **No screen-reader testing.** axe-core checks the semantics are present;
  nobody has driven the application with VoiceOver or NVDA.
- **Single browser engine for most tests.** Chromium runs all 33 specs;
  Firefox runs the critical journey only.
- **Retention has never deleted a real expired task.** The sweep is
  implemented, scheduled and tested, but nothing in any environment is yet
  seven days old.
- **The integration suite was not re-run in this closure** — see §2b.
- **The browser end-to-end suite was not executed in this closure**, only
  enumerated — see §2b.
- **The secret scan was not re-run in this closure** — see §2b.
- **`scripts/abuse-check.sh` was not re-run in this closure** — see §5.

---

## 7. Evidence index

| | |
|---|---|
| Publication checklist | [`m8-publication-checklist.md`](m8-publication-checklist.md) — checks run, with results, plus remaining risks |
| Publication readiness | [`m7b-publication-readiness.md`](m7b-publication-readiness.md) — security audit, verified test results, clean-clone reproducibility |
| Deployment gates | [`../security.md`](../security.md) §"Deployment blockers" |
| Live-model evidence | [`m3-live-evidence.json`](m3-live-evidence.json), [`m4-live-evidence.json`](m4-live-evidence.json) |
| Decisions | [`../decisions.md`](../decisions.md) — 20 ADRs |
| Workspace status register | `../../../PROJECT-INVENTORY.md` |

---

## 8. Closure

**Both closure requirements are settled.** The two items this section
previously listed as outstanding were the owner's approval of this report and
a decision on deployment; both were given on 2026-12-27 — approval of the
report, and acceptance of public deployment as a permanent deferral. Neither
is a closure requirement any longer, and no hosting work remains open.

`docs/career-evidence.md` was listed as a third item. It is **reclassified as
an optional portfolio enhancement, not a closure blocker** — it was always a
presentation artefact rather than a milestone deliverable. It exists, having
been committed in `94fba71`, and it is not a condition of M8 either way.

What closure does *not* mean is set out in §6 and §5: there is no deployment,
no public live demo, and hosted secret handling has never been executed. Those
disclosures stand unchanged.

---

## Status

**CLOSED — engineering complete; public deployment permanently deferred by
owner decision.**
