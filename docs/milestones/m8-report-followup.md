# M8 report — follow-up pointer, 2026-12-23

[`m8-report.md`](m8-report.md) is **preserved as written**. It was accurate for
the commit it was written against, and the workspace policy is explicit: *"A
report that was accurate when approved stays as written; a later discrepancy is
recorded as a pointer, not by rewriting the record"*
(`ENGINEERING-STANDARDS.md` §4, workspace `CLAUDE.md` §"Preserved historical
documents"). This file is that pointer. It adds nothing to the original and
corrects nothing in it.

**What has moved since.** The report cites commit `5ee29d1` and CI run
`47636704817`. Both have been superseded.

| | At the report (`5ee29d1`) | Now (`8fc8c7f`) |
|---|---|---|
| Commit | `5ee29d1` | **`8fc8c7f`** (= `origin/main`) |
| CI run | `47636704817` | **`51417704929`**, conclusion success |
| Backend suite | 282 passed, 8 skipped, 182 deselected *(offline subset, §2a)* | **456 passed, 20 skipped** *(full suite, CI)* |
| Browser end-to-end | 34 enumerated, executed in CI only | **34 passed** in CI |
| Documentation audit | one run, all claims | **114 + 4 = 118** claims, split across two jobs |

The backend figures are not directly comparable: §2a of the report records an
**offline subset run locally** (`-m "not integration"`), while the figure above
is the **full suite in CI**, integration tests included. The suite has also
grown by four tests since, added with the idempotency work below.

**Eight commits landed after the report**, in order:

| Commit | Subject |
|---|---|
| `2bfa679` | docs(deploy): host hardening, and the published ports ufw cannot protect |
| `b21a0d9` | fix(deploy): only Caddy publishes host ports, regardless of .env |
| `79b7386` | docs(deploy): /health through the frontend is not a liveness check |
| `1a5efc3` | docs: the README quoted 33 browser specs; 34 are collected |
| `e69a85d` | test(abuse): concurrency tests need a session per request, not one shared |
| `4ea2025` | docs(deploy): the loopback prefixes are no longer what closes the ports |
| `6068f38` | fix(tasks): recover the winner when an idempotent retry loses the race |
| `8fc8c7f` | ci: run the browser test-count assertion where it can actually be collected |

Two of those change behaviour the report did not cover:

- **`6068f38`** fixed a production race in `TaskService.create`: concurrent
  retries of one idempotency key all passed the pre-insert lookup, and the
  losing requests raised rather than returning the task that won. Recorded as
  **ADR-021**. The defect was found by `e69a85d`, which gave the concurrency
  tests a session per request — before that they shared one `AsyncSession`, so
  every request errored and one of the two tests passed on the failure.
- **`b21a0d9`** removed the production Compose host port mappings for Postgres,
  Redis, the API and the frontend, so only Caddy publishes regardless of which
  `.env` is used.

**What has not changed.** The report's §5 deployment position still holds in
full: **AgentFlow has never run anywhere but a local Docker host**, four of the
five gates in [`../security.md`](../security.md) are cleared and the fifth
(hosted secret handling) remains a written procedure never executed. Its §8
item 1 also still holds — **the owner's approval of the report is outstanding**,
and nothing here supplies it.

**One of its §8 items is now done.** Item 3 asked for
`docs/career-evidence.md`; that document was written and committed in the same
commit as the report (`94fba71`). The report's own text predates it.

**Also added since:**
[`m8-acceptance-reconciliation.md`](m8-acceptance-reconciliation.md) — the
original acceptance contract checked criterion by criterion, which closes step 2
of `planning/agentflow-bounded-closure-plan.md`.

**Status is unchanged: AgentFlow is in progress.** Public is not deployed, and
neither is complete.

---

## Update — 2026-12-27: the §8 deployment decision is settled as deferred

§8 item 2 of the report left blocker 5 open with two ways to settle it: provision
a host, or accept it as a permanent deferral. **It is settled as deferred**, and
this records the basis rather than leaving the choice open.

**The brief hosting was researched against.** Zero recurring cost; **no payment
card and no verification hold**; always-on availability while the developer's
laptop is off; at least 4 GB of memory; persistent storage; and support for the
existing multi-container Compose stack — PostgreSQL, Redis, the API, the worker,
the frontend and Caddy.

**The outcome. No provider met all six.** Each candidate failed on an identified
requirement, not on judgement. The pattern is structural: free always-on compute
with real memory is a common target for abuse, so card verification is close to
universal, and the providers that skip it compensate by dropping always-on
operation, persistence or memory. Managed free PostgreSQL and Redis do exist
without a card, but the compute tier — API, worker, frontend and Caddy, always
on, with persistent storage and no card — has no home, so splitting the
architecture would not have rescued it either.

**Tailscale Funnel was considered and not adopted.** It satisfies every
requirement except availability: it is free, needs no card, carries the full
Compose stack with persistent storage, and serves public HTTPS — and it is
already proven elsewhere in this portfolio. But a Funnel depends on the
developer's laptop staying online, so it does not provide always-on availability
and was not adopted as the public deployment.

**What this does and does not mean.**

- **AgentFlow is implemented and locally runnable.** A clean clone runs with
  `docker compose up --build`, which is independently verified and unchanged by
  this decision.
- **Public deployment is deferred until a qualifying host becomes available.**
  Deferred, not abandoned, and not attempted and failed.
- **There is no production deployment and no public live demo**, and none is
  claimed anywhere in this repository.
- **The deployment instructions remain available.** [`../deployment.md`](../deployment.md)
  keeps the full procedure, prepared and locally verified, ready to execute if a
  qualifying host becomes available.
- **Blocker 5 stays open by definition.** Hosted secret handling cannot be
  executed without a host; deferring the host does not clear the gate.

**Project status is unchanged: in progress, not complete.** Deferring deployment
does not make the project complete — `PORTFOLIO-ROADMAP.md` §"The milestone
contract" requires a deployed, smoke-tested public environment with recorded URLs
before a *project* is complete, and that remains unmet. The M8 report itself is
unchanged; §8 item 1, the owner's approval, is still outstanding.

---

## Update — 2026-12-27: M8 is approved and closed

**The owner approved the M8 completion report on 2026-12-27 and accepted public
deployment as a permanent deferral.** Both of the closure requirements that the
report's §8 had listed as outstanding are now settled, and the report records
this directly.

The dated statements earlier in this document — "status is unchanged: in
progress", and deployment "deferred until a qualifying host becomes available" —
were accurate when written and are preserved as written. They are superseded by
this entry on two points: the deferral is now **permanent by decision** rather
than pending a host, and the owner's approval is no longer outstanding.

**What has not changed:**

- **Blocker 5 is still not cleared.** Hosted secret handling has never been
  executed, because no host exists. It is deferred, not completed, and the
  deployment controls were not carried out.
- **There is no production deployment and no public live demo.**
- **The measurements and limitations in the M8 report are untouched.** The
  approval changed that report's status and its closure requirements, not its
  evidence.
- **"Engineering complete" is not the milestone contract's "project
  complete".** `PORTFOLIO-ROADMAP.md` requires a deployed, smoke-tested public
  environment with recorded URLs before a *project* is complete, and the
  permanent deferral means AgentFlow does not meet that bar and is not claimed
  to. The closure status below is deliberately scoped to engineering.

**Status: CLOSED — engineering complete; public deployment permanently deferred
by owner decision.**
