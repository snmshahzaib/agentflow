# AgentFlow — career evidence

**What this document is.** A record of what AgentFlow demonstrates, with every
claim pointing at a file, a command or a CI run that a reader can inspect.

**What it is not.** AgentFlow is a **personal portfolio project**. It has no
users, serves no business, processes no customer data, and **has never been
deployed anywhere but a local Docker host**. Nothing here describes
professional employment experience, commercial deployment or business impact.

That distinction is not a disclaimer to be skimmed — it is what makes the rest
credible.

**Originally verified 2026-12-20** against commit `5ee29d1`, which was
`origin/main` at the time. **Refreshed 2026-12-23** against commit `8fc8c7f`
(= `origin/main`), CI run `51417704929`. Statements carrying the earlier date
record what was checked then and are left as written; §7 and §8 carry the
work done since.

Markers: ✅ executed or inspected directly · 🟡 real but narrower than it
sounds · ⚠️ not demonstrated.

---

## 1. The problem, and the design response

An LLM asked to research something produces a confident, well-formatted answer
whether or not it has grounds for one. The failure is not that the prose is
bad; it is that a reader cannot tell which sentences are supported, which are
extrapolated and which are invented. For anything consequential a person has
to redo the work to find out.

AgentFlow's response is to make the *grounding* inspectable rather than hiding
it behind fluent output, and to keep a human at the point where a decision is
actually made:

- Every claim is bound to evidence that was actually retrieved. The model
  emits citation labels; **application code re-resolves them against source
  rows in the database**, drops anything that does not resolve, and
  **downgrades a "supported" verdict with no resolvable source to
  "unsupported"**.
- The report discloses its own limits — source count, subtasks, unsupported
  claims, which model wrote it, which provider retrieved the sources, and the
  spend — all generated from the run's own rows, so the prose cannot drift
  from what happened.
- **A human approves before anything leaves.** Export returns `409` until a
  reviewer approves.
- **Nothing is called verified.** Claim checking establishes that a retrieved
  source *states* a claim. It is not a fact check, and the code, UI and docs
  all say so.

---

## 2. Architecture and design decisions

| Decision | Evidence | Marker |
|---|---|---|
| **Two process types over one codebase and one image** — `uvicorn` serves HTTP and never calls an LLM; `arq` workers own every model and search call. The API enqueues, the worker executes | `backend/app/main.py`, `backend/app/workers/`; ADR-001 | ✅ |
| **Architecture boundaries enforced in CI, not by convention** — the domain layer imports no framework; vendor SDKs are reachable only inside `app.adapters` | `uv run lint-imports` → **4 contracts kept, 0 broken**, executed this session | ✅ |
| **LangGraph confined by contract** so the orchestrator can be replaced without touching node functions — nodes are plain `async def node(state, deps)` returning a partial delta | `backend/app/graph/nodes/` (5 nodes); ADR-002 "LangGraph, narrowly scoped" | ✅ |
| **Provider-agnostic LLM gateway over an OpenAI-compatible transport**; **no model id appears in application code** — each stage's model resolves from an environment variable and is validated against the provider catalogue at startup | `backend/app/adapters/llm/registry.py`, `app/core/config.py`; enforced by a pre-commit hook; ADR-003 | ✅ |
| **Capability negotiation with three output tiers and fail-fast validation** | ADR-004 | ✅ |
| **Pinned model slugs, not provider aliases** — a provider-side rename must not silently change which model ran | ADR-005 | ✅ |
| **Dependency injection at the composition root** — `app.graph.builder` binds `NodeDeps`, so nodes stay orchestrator-agnostic | `backend/app/graph/deps.py`, `binding.py` | ✅ |
| **Report body treated as hostile input** — `react-markdown` without `rehype-raw`, a `http`/`https`/`mailto` URL allowlist, `rel="noopener noreferrer"`, no `dangerouslySetInnerHTML` anywhere | ADR-019; `frontend/src/lib/urls.ts`; pinned by 15 component tests and 4 browser tests | ✅ |
| **21 architecture decision records**, each naming the rejected alternative | `docs/decisions.md`, ADR-001 … ADR-021 — count verified | ✅ |

---

## 3. LangGraph workflow orchestration

✅ **Five graph stages**, each a separate module: `plan.py`, `research.py`,
`analyse.py`, `citation_check.py`, `draft.py` — verified present in
`backend/app/graph/nodes/`.

✅ **The orchestration is deliberately shallow.** `langgraph` is imported in
`app/graph/builder.py` and `app/workers` only, and the import contract fails CI
if that changes. Node functions take `(state, deps)` and return a partial
state delta rather than mutating state.

✅ **Per-node guard rails**, enforced in code rather than asked for in a
prompt: a budget check *before* each model call so a node fails cleanly rather
than overrunning; a `workflow_steps` row plus domain rows written in **one
transaction with the graph checkpoint**; a stub response required for every
node so the graph runs offline, with a **missing entry failing loudly by
design** — an incomplete offline demo must not look complete.

✅ **Bounded output.** `max_subtasks` ≤ 8, `llm_max_calls_per_task`,
`llm_max_tokens_per_task`, `node_max_attempts`, `max_revision_rounds` — all
typed and range-validated in `app/core/config.py`.

---

## 4. Human-in-the-loop implementation

✅ **A durable pause, not a held thread.** `app/graph/builder.py` imports
`interrupt` from `langgraph.types`; its own module docstring states the point:
*"the approval interrupt and the revision loop… `interrupt()` ends the job"*.
The job **ends** rather than blocking a process, so the pause consumes no
compute and survives a restart of every component.

✅ **The gate is enforced server-side.** Export returns `409` until a reviewer
approves — a UI that hid the button would not be sufficient and is not what
this relies on.

✅ **A revision loop**, bounded by `max_revision_rounds`.

✅ **Tested**, not just implemented: `backend/tests/test_workflow.py`,
`test_graph.py` and `test_recovery.py` cover the approval gate, revision and
restart recovery. All passed in this session's 282-test run.

---

## 5. Backend engineering

✅ Python with FastAPI, Starlette, Pydantic, SQLAlchemy + asyncpg, Alembic,
arq, Redis, httpx, structlog — verified from `backend/pyproject.toml`.

| Capability | Evidence | Marker |
|---|---|---|
| Async throughout the IO-bound path | async SQLAlchemy, httpx, arq | ✅ |
| Real migrations | Alembic; `tests/test_db_schema.py` | ✅ |
| Single-flight job locking | `tests/test_worker_locks.py` — a task's rows are written only by the worker holding its Redis lock | ✅ |
| One error envelope | `{"error": {"code", "message", "details", "correlation_id"}}`; routers never build ad-hoc bodies; `app/api/errors.py` | ✅ |
| Adapter errors normalised to retryable vs terminal | `app/adapters/llm/errors.py` — node code never branches on a vendor error shape | ✅ |
| Structured JSON logging with correlation ids | `tests/test_logging.py`; worker lines also carry `task_id` | ✅ |
| Rate limiting, admission control, spend ceilings | `app/services/admission.py`; **19 admission + 7 rate-limit tests**, all passing | ✅ |
| Data retention sweep | `tests/test_retention.py` | 🟡 implemented, scheduled and tested, but **has never deleted a real expired task** — nothing is yet seven days old |
| Prompt-injection handling | `tests/test_injection.py`; untrusted content is delimited and labelled as data, no tools offered at synthesis | 🟡 **containment, not prevention** — whether a model obeys an injected instruction is not measured |

---

## 6. Frontend engineering

✅ React + TypeScript, built and tested in CI. `pnpm lint`, `typecheck`,
`build` and `test` all pass — executed this session.

✅ **58 component tests across 10 files**, executed this session.

✅ **A browser suite of 34 tests in 6 files**, enumerated this session with
`playwright test --list`: `a11y`, `journey`, `navigation`, `responsive`,
`security`, `states`. **33 run on Chromium; 1 — the critical journey — also
runs on Firefox.**

✅ **Fixture output is labelled as fixture output.** The review interface shows
an amber banner when the run used the deterministic stub and the committed
fixture corpus, rather than presenting fixture content as AI research.

🟡 **Accessibility is automated only.** axe-core checks the semantics are
present. **Nobody has driven the application with VoiceOver or NVDA.**

---

## 7. Testing and quality assurance

✅ **25 backend test files**, organised by concern — adapters, admission,
graph, injection, recovery, retention, worker locks, workflow, evaluation, and
the production deployment configuration.

✅ **Executed in this session, twice, with identical results:**

```
backend   282 passed, 8 skipped, 182 deselected
frontend   58 passed (10 files)
ruff check / ruff format --check / mypy app (70 files) / lint-imports (4 contracts)  — all pass
```

🟡 **The 182 deselected tests are the integration suite** (PostgreSQL + Redis).
They were **not run in the 2026-12-20 session**; CI run `47636704817`, on the
commit that session verified, covers them and is green. That is corroboration,
not a substitute. The full suite — integration included — has since run in CI
run `51417704929` on `8fc8c7f`, which reported 456 passed and 20 skipped. The
suite has since grown and now stands at **459 passed, 20 skipped**.

🟡 **The browser suite was enumerated, not executed**, in this session. Same
CI run covers its execution against a real stack.

✅ **A grounding evaluation harness** with falsifiable invariants —
`tests/test_evaluation.py` asserts that an unresolvable citation **fails** the
invariant and that a partly fabricated citation set **fails**. Tests that
prove the check can fail, rather than only that it can pass.

✅ **Live-model evidence, with provenance.** `docs/milestones/m4-live-evidence.json`:
11 tasks, 45 calls, 65,300 prompt and 201,076 completion tokens,
`cost_usd_reported: 0.0`, 101 sources (35 live web, 66 fixture), 133 claims of
which **5 unsupported**. Free-tier models only.

✅ **A test that passed because it was broken, found and corrected.**
`TestConcurrentSubmissions` drove five and eight concurrent requests through a
single `AsyncSession`, which cannot be used from several tasks at once, so every
request raised `InvalidRequestError` and nothing under test ran. One of the two
tests then *passed on that failure*: "the number admitted never exceeds the
limit" is satisfied by admitting nothing. Corrected in `e69a85d` — a session per
request, mirroring the production dependency — and both tests now assert that
work actually happened, so a repeat cannot read as success. Rollback isolation
was traded for explicit cleanup, since real concurrency needs real connections
and real commits.

✅ **The production defect that correction exposed.** With genuine concurrency,
concurrent retries of one idempotency key all passed the pre-insert lookup; the
`uq_research_tasks_idempotency` constraint rejected the duplicates, and nothing
caught the rejection, so the losing requests raised instead of returning the
task that won. Fixed in `6068f38` (**ADR-021**): the insert runs inside a
savepoint and recovery is conditional on the violated constraint being exactly
that one, so a different unique violation still surfaces.

Two details were established by measurement rather than assumption — `add` must
happen *inside* the savepoint, or a failed flush leaves the session in
`PendingRollbackError`; and the constraint name lives on `exc.orig.__cause__`,
not `exc.orig`. Coverage then showed the five-way test does not reliably reach
the recovery branch, so three further tests stage the race in the window between
lookup and insert, and two of them were negative-controlled by forcing the
discriminator to accept everything.

✅ **A documentation assertion that silently skipped, made real.** The browser
test-count check ran in a CI job with no Node, so collection failed, the check
printed "skipped" and the job passed — which is how the README claimed 33
Playwright specs against 34 collected through a green run. `8fc8c7f` moved it to
the job that can collect the suite and made failure to collect a hard error. CI
now prints `chromium 33 + firefox 1 = 34 tests collected`.

---

## 8. CI/CD and dependency security

✅ **Four CI jobs, all blocking**: Secret scan · Backend (lint, types,
boundaries, tests) · Frontend (lint, types, tests, build, JavaScript
dependency audit) · Browser end-to-end against a real stack, offline profile.
**There is no `continue-on-error` job**, so a red check means something is
actually wrong. On HEAD `8fc8c7f` (run `51417704929`) backend reported 456
passed and 20 skipped and browser end-to-end 34 passed; the backend suite now
stands at **459 passed, 20 skipped**.

⚠️ **An advisory job was removed rather than left permanently red.** Through
M8 a fifth `continue-on-error` job audited both ecosystems, and it failed
continuously on four `orjson 3.13.0` advisories that have **no fix in either
direction** — no release above 3.13.0 exists, and the floors required by
`langgraph-checkpoint-postgres`, `langgraph-sdk` and `langsmith` rule out a
downgrade. On 2026-12-27 the job was deleted, its JavaScript half was moved
into the Frontend job as a **blocking** step, and the Python audit became a
documented manual command. The orjson finding is **open and recorded**, not
suppressed: `docs/security.md` carries the advisories, the reachability
measurement and the reason no fix was applied.

The engineering point is the one the removal exposed. Making the JavaScript
half blocking immediately surfaced a **high-severity `parse5` advisory**
(GHSA-wp8c-jm64-5g84) that had been sitting unnoticed behind the always-red
job — a fixed release existed the whole time. It was resolved by raising
`jsdom` to `^27.0.1`, which pulls the patched `parse5` 8.1.1, verified against
the lockfile with all 58 frontend tests still passing. A check nobody can act
on is worse than no check, because it hides the ones that are actionable.

✅ **Secrets never committed.** Only `*.example` files are tracked; gitleaks
runs pre-commit and in CI; hooks are never bypassed.

✅ **A transitive-advisory fix verified effective, not merely present.**
`frontend/package.json` carries pnpm `overrides` for `cross-spawn`,
`dompurify` and `minimatch`; `pnpm audit` and `pnpm audit --prod` both report
**no known vulnerabilities**, executed this session.

✅ **Lockfile integrity.** `pnpm install --frozen-lockfile` succeeds and leaves
the lockfile unmodified — manifest and lockfile agree.

✅ **A real Git hygiene problem, found and fixed.** The local clone was five
commits behind `origin/main` while `git status` reported a clean tree with
nothing to push — true and misleading, because `origin/main..HEAD` was empty
on account of HEAD being an *ancestor*. Resolved by `git merge --ff-only`,
which refuses rather than merging if anything has diverged. **A status check
cannot detect this; `git log HEAD..origin/main` can.**

---

## 9. Documentation and engineering decisions

✅ **26 Markdown documents under `docs/`** (counted recursively on
2026-12-23), **21 ADRs**, and **16 files** under `docs/milestones/` —
including the M8 completion report, its dated follow-up pointer, and the
acceptance reconciliation.

An earlier revision of this line said "22 documents". That was the same
count taken at commit `5ee29d1`, before this document and the M8 report were
added; the basis is unchanged and only the total has moved.

✅ **Historical reports are preserved, not rewritten.**
`docs/milestones/m6-report.md` still records five open deployment gates with
"three settings that currently do nothing" — accurate at M6, superseded at M7A
when four were implemented. Editing an approved report to match a later
reality would destroy the evidence of what was known when it was signed off.

✅ **A status line was deleted rather than corrected.** `CLAUDE.md` had read
"M5 complete — M6 in progress" while the README recorded M8 — three milestones
stale, twice. It now points at the README and the workspace status register
instead of keeping its own copy, because a status line in an instruction file
is one nothing re-checks.

---

## 10. Honest limitations

- ⚠️ **Not deployed.** Local Docker host only. No hosted environment, no URL,
  no cloud resource has ever existed.
- ⚠️ **No performance or load figures.** None measured, none claimed.
- 🟡 **Live evidence from free preview models only.** The paid profile is
  implemented, disabled and untested; free preview models are materially
  weaker.
- 🟡 **Claim checking is not fact checking.** A wrong source yields a wrong
  claim marked "supported".
- 🟡 **Prompt-injection containment, not prevention.**
- 🟡 **No screen-reader testing.**
- 🟡 **Retention has never deleted a real expired task.**
- ⚠️ **One deployment blocker remains open** — hosted secret handling, a
  written procedure that cannot be executed because no host exists.
- ⚠️ **M8 is not approved.** The completion report awaits the owner's review.

---

## 11. Defensible statements

Each is true as written. **The qualifiers are part of the statement.**

> ✅ Built a human-in-the-loop multi-agent research orchestrator in which the
> approval pause is **durable**: the job ends rather than holding a process,
> and survives a restart of every component.
> *Evidence:* `app/graph/builder.py`, `tests/test_workflow.py`,
> `tests/test_recovery.py`.

> ✅ Implemented claim-to-source grounding that **downgrades** an unsupported
> claim rather than presenting it as supported — citation labels are
> re-resolved in application code against retrieved rows and unresolvable ones
> dropped.
> *Evidence:* `m4-live-evidence.json` — 133 claims, 5 unsupported, 101 sources.
> *Qualifier:* this is claim checking, **not** fact checking.

> ✅ Enforced architecture boundaries as **CI gates** rather than conventions:
> the domain layer imports no framework and vendor SDKs are reachable only
> through adapters.
> *Evidence:* `uv run lint-imports` → 4 contracts kept, 0 broken.

> ✅ Built a provider-agnostic model gateway in which **no model id appears in
> application code**, validated against the provider catalogue at startup and
> enforced by a pre-commit hook.
> *Evidence:* `app/adapters/llm/registry.py`; ADR-003, ADR-005.

> ✅ Ran a live multi-agent pipeline on free-tier models **at zero cost**, with
> a token and spend ledger generated from the run's own database rows.
> *Evidence:* 45 calls, 65,300/201,076 tokens, `cost_usd_reported: 0.0`.

> ✅ Treated model-written output as hostile input in the browser — no raw HTML
> parsing, a URL-scheme allowlist, and no `dangerouslySetInnerHTML` — with each
> property pinned by tests **because every one is a library default a future
> change could silently remove**.
> *Evidence:* ADR-019; 15 component tests, 4 browser tests.

> ✅ Diagnosed a Git state that `git status` reported as clean while the local
> clone was five commits behind the remote, including an unapplied dependency
> advisory fix.
> *Evidence:* §8 above; resolved by a fast-forward-only merge.

### Must not be written

Production usage · users · uptime · cost savings or business impact · cloud
deployment · model training · performance benchmarks · team leadership or
mentoring (this is solo work) · "complete" (M8 is not approved).

---

## 12. Interview material

**"Why does the approval pause not hold a process?"**
Because a held process is a liability: it consumes a worker for an unbounded
human-shaped interval and dies with a deploy. LangGraph's `interrupt()` over a
Postgres checkpointer ends the job and persists the graph state; resuming is a
fresh job that loads the checkpoint. The pause costs nothing and survives a
restart of every component. Export returns `409` until approval, enforced
server-side rather than by hiding a button.

**"How do you stop a model inventing a citation?"**
You do not stop it — you make the invention unable to survive. The model emits
citation labels; application code re-resolves each against the source rows
actually retrieved for that task, drops anything unresolvable, and downgrades a
"supported" verdict with no resolvable source to "unsupported". The
evaluation harness asserts the **failure** direction: an unresolvable citation
must fail the invariant, and a partly fabricated set must fail. A check only
ever tested for passing has not been tested.

**"Why confine LangGraph to two modules?"**
So the orchestrator is replaceable. Node functions are plain
`async def node(state, deps)` returning a partial delta — they do not import
the graph library, and an import contract fails CI if they start to. The cost
is some ceremony binding dependencies at the composition root; the benefit is
that the five nodes are ordinary testable functions.

**"What would you fix first if this went to production?"**
It has not, and that matters to the answer. The honest first item is the one
open deployment blocker: hosted secret handling is a written procedure that has
never been executed, because there is no host. After that, the things this
project measures nothing about — performance and load — and the accessibility
gap, which is automated-only today.
