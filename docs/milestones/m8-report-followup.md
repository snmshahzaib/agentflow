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
