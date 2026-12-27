# M8 acceptance reconciliation — the original contract against the built system

**Written 2026-12-23**, against commit `8fc8c7f` (= `origin/main`), CI run
`51417704929` (success).

This closes step 2 of `planning/agentflow-bounded-closure-plan.md`: *"Reconcile
against the original acceptance contract. Re-derive the criteria from
`planning/agentflow-refinement-proposal-v2.md` — the contract, never edited to
match the outcome — and check each against evidence that exists on disk."*

The contract is §8 of that proposal, plus the six numbered acceptance tests it
refers to, which live in `AI_Portfolio_Claude_Code_Master_Plan_v2.md:105-111`.
Neither document has been edited for this reconciliation.

**A criterion is not satisfied because related functionality exists.** Where the
evidence is a live-model run, it is named as such: those tests require
credentials and are skipped in CI, so they are supported by their milestone's
recorded run and not by run `51417704929`.

| Status | Meaning |
|---|---|
| **Satisfied** | Named evidence exists on disk and demonstrates the criterion |
| **Partially satisfied** | Some clauses demonstrated, others not — both stated |
| **Deferred** | Not met, consciously, with the reason recorded |
| **Not evidenced** | May well be true; no artefact on disk demonstrates it |

---

## The six numbered acceptance tests

| # | Criterion (master plan v2 §"Acceptance tests") | Status | Evidence |
|---|---|---|---|
| 1 | Given offline fixtures, task transitions from queued to awaiting_approval | **Satisfied** | `backend/tests/test_workflow.py::test_the_workflow_reaches_the_approval_gate`; `backend/tests/test_recovery.py::test_the_worker_runs_a_task_to_the_approval_gate` |
| 2 | Each cited source is persisted and traceable; unsupported claims are flagged, not silently treated as verified | **Satisfied** | `backend/tests/test_db_schema.py::test_a_claim_links_to_the_sources_that_support_it` and `::test_unsupported_claims_can_be_counted_in_sql`; `backend/tests/test_graph.py::test_labels_resolve_to_sources_in_order` and `::test_binding_against_no_sources_rejects_everything`; `backend/tests/test_injection.py::test_support_with_no_resolvable_source_is_downgraded` |
| 3 | Export endpoint refuses unapproved report | **Satisfied** | `backend/tests/test_api.py::test_export_is_refused_until_approved`, with `::test_an_approved_report_exports_as_markdown` as the positive control |
| 4 | Revision produces a new report version and approval history | **Satisfied** | `backend/tests/test_workflow.py::test_a_revision_produces_a_second_version`; `backend/tests/test_api.py::test_approval_is_recorded_against_a_report_version`; `backend/tests/test_recovery.py::test_a_revision_after_restart_produces_exactly_one_new_version` |
| 5 | Worker retry does not duplicate report/approval records | **Satisfied** | `backend/tests/test_recovery.py::test_a_duplicate_resume_does_not_create_a_second_report`; `backend/tests/test_worker_locks.py`; and, for the HTTP submission path, `backend/tests/test_abuse.py::TestConcurrentSubmissions` and `::TestIdempotencyRecovery` (see ADR-021) |
| 6 | API rejects invalid inputs and unsafe retrieval URLs | **Satisfied** | `backend/tests/test_api.py::test_invalid_input_is_rejected_in_the_standard_envelope`; `backend/tests/test_search_urls.py::test_non_http_schemes_are_refused`, `::test_private_loopback_and_metadata_hosts_are_refused`, `::test_embedded_credentials_are_refused` |

All six ran in CI run `51417704929` as part of **456 passed, 20 skipped**.

---

## The milestone criteria, §8

### M0 — Proposal v2

| Criterion | Status | Evidence |
|---|---|---|
| Owner approves the revised LLM layer | **Satisfied** | `planning/agentflow-refinement-proposal-v2.md` §"Decisions resolved (confirmed 2026-11-15)" |

### M1 — Walking skeleton + LLM config spine

| Criterion | Status | Evidence |
|---|---|---|
| Clean `docker compose up --build` → UI loads, migrations apply, `/ready` green | **Satisfied** | `docs/milestones/m1-report.md`, which reconciles explicitly against this bar; `backend/app/api/routers/health.py` serves `/ready` reporting database, queue and llm separately |
| `POST /api/tasks` → worker claims → step row → `awaiting_approval` | **Satisfied** | Acceptance test 1 above |
| Model config resolves per node from env | **Satisfied** | `docs/model-configuration.md`; `backend/app/core/config.py` |
| Catalogue validation fails fast on a bad model ID | **Satisfied** | `backend/tests/test_llm_catalogue.py::test_a_model_with_no_output_tier_is_always_refused` and neighbours |
| `/api/meta` reports resolved models | **Satisfied** | `backend/app/api/routers/meta.py`; asserted by `scripts/abuse-check.sh`, which reads the reported providers before it will run |
| Verified default slugs in `.env.example` + `docs/decisions.md` | **Satisfied** | `.env.example` (11 model-related lines); ADR-005 "Pinned model slugs, not provider aliases" |
| CI green (ruff, mypy, import-linter, pytest, vitest) | **Satisfied** | Run `51417704929`: Ruff lint, Ruff format, Mypy, Architecture import boundaries, Tests all `success` |

### M2 — Fixture vertical slice

| Criterion | Status | Evidence |
|---|---|---|
| Full 5-node graph on fixtures + stub LLM adapter | **Satisfied** | `backend/app/graph/builder.py`; `backend/app/adapters/llm/stub.py`; `docs/milestones/m2-report.md` |
| Acceptance tests 1, 3, 4, 5 pass | **Satisfied** | As tabulated above |
| `docker compose restart worker` mid-run resumes with no duplicate steps or reports | **Satisfied** | `backend/tests/test_recovery.py::test_a_fresh_worker_resumes_from_the_persisted_checkpoint`; `scripts/restart-recovery-test.sh` |

### M3 — OpenRouter gateway live

| Criterion | Status | Evidence |
|---|---|---|
| A live task completes end-to-end through OpenRouter | **Satisfied — live evidence, not CI** | `docs/milestones/m3-live-evidence.json`; `docs/milestones/m3-report.md` acceptance ledger |
| Every call in `llm_calls` with `model_served`, tokens, latency, estimated **and** reported cost | **Satisfied — live evidence, not CI** | `docs/milestones/m3-live-evidence.json` (`totals`, `calls`); ADR-016 records why the reported figure is not trusted as the control |
| Capability negotiation covered by tests across all three output tiers | **Satisfied** | `backend/tests/test_llm_catalogue.py::test_tool_calling_is_the_second_tier`, `::test_strict_mode_refuses_tier_two_rather_than_downgrading`, `::test_native_schema_support_wins`; `backend/tests/test_llm_adapters.py::test_a_strict_json_schema_is_sent_for_a_tier_one_model` |
| Forced-primary-failure test proves cross-vendor fallback | **Satisfied** | `docs/milestones/m3-report.md` criterion D, **PASSED**; `backend/tests/test_llm_registry.py::test_an_unusable_fallback_is_dropped_not_fatal` |
| Budget exhaustion ⇒ clean `failed` | **Satisfied** | `docs/milestones/m3-report.md`; ADR-009 |
| Injection red-team test passes on **two different vendors'** models | **Satisfied — live evidence, not CI** | `backend/tests/test_live_openrouter.py::TestInjectionAgainstRealModels::test_containment_holds_across_two_distinct_providers`, which asserts the two runs were served by **different providers** rather than inferring vendor from model id |

### M4 — Tavily + hardening

| Criterion | Status | Evidence |
|---|---|---|
| Provider switches by env var | **Satisfied** | `SEARCH_PROVIDER`; `docs/milestones/m4-acceptance-ledger.md` |
| Acceptance test 6 passes | **Satisfied** | As tabulated above |
| Rate limit tested | **Satisfied** | `backend/tests/test_rate_limit.py`; ADR-017 |
| Session scoping tested | **Satisfied** | `backend/tests/test_abuse.py::TestCrossSessionAccess`; `backend/tests/test_api.py::test_another_session_cannot_export` |
| Budget ledger tested | **Satisfied** | `backend/tests/test_admission.py`; ADR-016 |
| Retention job tested | **Satisfied, with a stated limitation** | `backend/tests/test_retention.py` — six tests covering deletion past the window, the boundary, an untouched task inside the window, an empty sweep, and scheduling. **The limitation stands: retention has never deleted a real expired task in a long-running deployment**, because there has never been one |

### M5 — Frontend complete

| Criterion | Status | Evidence |
|---|---|---|
| Every control performs a real action | **Satisfied** | `frontend/e2e/journey.spec.ts`, `navigation.spec.ts`; ADR-018 (browser tests run against the real stack, not a mocked API) |
| Timeline, sources, claims table with support badges, report preview, approve/revise, export download | **Satisfied** | `frontend/e2e/journey.spec.ts` drives submission → revision → export |
| Model/provider + cost panel | **Satisfied** | `frontend/src/components/ProvenanceBanner.tsx` with `ProvenanceBanner.test.tsx`; ADR-011 |
| Loading / empty / error states | **Satisfied** | `frontend/e2e/states.spec.ts` |
| Responsive | **Satisfied** | `frontend/e2e/responsive.spec.ts` |
| Keyboard + contrast pass | **Satisfied** | `frontend/e2e/a11y.spec.ts`: WCAG A/AA violation checks per section, `the whole journey is operable from the keyboard alone`, `every control has an accessible name`. **Automated checks only — no screen-reader testing**, which the README records as a limitation |
| Playwright happy path green | **Satisfied** | Run `51417704929`, Browser E2E job: **34 passed (59.9 s)** |

### M6 — Verification + docs

| Criterion | Status | Evidence |
|---|---|---|
| Suite green and pasted into `docs/testing.md` | **Satisfied** — *verdict revised 2026-12-24, see the update at the end* | The page carries the results table. Its stale backend total was corrected in `d201c6c`, the provenance of each row is now dated, and the total is phrased so that `scripts/audit-docs.py` checks it — a drift fails CI, proven by planting a wrong figure |
| All docs written from the implemented system, incl. `docs/model-configuration.md` | **Satisfied** | `docs/model-configuration.md` exists; `scripts/audit-docs.py` reports **118 documentation claims check out** across the living documents |
| Mermaid renders | **Satisfied** | Run `51417704929`, Frontend job, step `Documentation diagrams` (`pnpm check:diagrams`) `success` |
| Screenshots from the running app | **Satisfied** | `scripts/capture-screenshots.sh`, and the Playwright `screenshots` project that `scripts/audit-docs.py` deliberately excludes from test counts |
| An evaluation script produces real numbers **per model profile** | **Satisfied, with a substitution recorded** | The contract names a script called `eval.py`; the implemented one is **`backend/scripts/run_evals.py`**, which emits a `profile` field per run and is executed in CI (`Grounding evaluation`, `success`). Same capability, different filename — the contract's filename was never created |
| Demo script rehearsed | **Not evidenced** | `docs/demo/` holds the recorded walkthrough assets referenced by the README, but no artefact records a rehearsal. This is the kind of criterion that cannot be evidenced after the fact, and it is recorded as unevidenced rather than assumed |

### M7 — Deploy + publish *(needs approval)*

| Criterion | Status | Evidence |
|---|---|---|
| **Public URL serves the full demo including the approval gate** | **Deferred** | No hosted environment exists. `docs/security.md` blocker 5 (hosted secret handling) is a written procedure never executed; `planning/agentflow-provisioning-runbook.md` is prepared and unexecuted. Blocked on owner-only actions (account, payment verification, hostname) |
| Secrets only in the platform | **Deferred** | Follows from the above — there is no platform |
| `git log` + secret scan clean | **Satisfied** | Run `51417704929`, Secret scan job `success`, scanning working tree **and full git history** |
| A clean clone following only the README works | **Satisfied** | `docs/milestones/m7b-publication-readiness.md`; `docs/development.md` §"Verified from a clean checkout" (dated 2026-11-18) |
| Repo public under `snmshahzaib` | **Satisfied** | `github.com/snmshahzaib/agentflow`, visibility **public** |

**The repository milestone numbering diverged from the contract here.** The
contract has a single M7 "Deploy + publish"; the repository splits it into
**M7A** (deployment preparation, hosting assessment, security gates) and **M7B**
(publication readiness), and defers the deployment clause itself. That is a
recorded deviation, not a silent substitution.

### M8 — Completion report

| Criterion | Status | Evidence |
|---|---|---|
| Features implemented vs skipped | **Satisfied** | `docs/milestones/m8-report.md` §6 "What is NOT claimed" |
| Real test results | **Satisfied** | m8-report §2a/§2b, which separates what that closure executed from what CI corroborated |
| Measured numbers | **Satisfied** | `docs/milestones/m3-live-evidence.json`, `m4-live-evidence.json` |
| **Live** + repo URLs | **Partially satisfied** | Repository URL recorded; **there is no live URL**, per M7 above |
| Limitations | **Satisfied** | m8-report §5, §6; README §"Limitations" |
| **Owner's sign-off** | **Not yet given** | Outstanding. This document does not and cannot supply it |

---

## Open items this reconciliation surfaced

1. ~~**`docs/testing.md` figures are stale and unguarded.**~~ **Resolved
   2026-12-23** in `d201c6c` and `a2a5b7f`. The backend rows were re-measured
   and dated, the framing now states exactly which claims the audit enforces,
   and the total is written in the form the audit matches, so a drift fails CI
   rather than sitting there. Verified by planting a wrong figure and watching
   the audit reject it.
2. **"Demo script rehearsed" — satisfied in substance, with the caveat stated.**
   `docs/demo/agentflow-demo.gif` and `agentflow-demo.mp4` are a 30-second
   walkthrough — submit, five stages, claims and sources, revision, approval,
   export — published in the README with its provenance recorded on README:25
   ("recorded against the local stack in offline demo mode"). That is an
   artefact of the demo being performed end to end. **There is no separate
   written demo-script document**, so if the criterion is read as requiring one,
   it is unmet; if it is read as requiring the demo to have been run through,
   the recording evidences it. Recorded both ways rather than resolved by
   assertion.
3. **M7's deployment clauses remain deferred**, which is what keeps AgentFlow
   *in progress* rather than complete under
   `PORTFOLIO-ROADMAP.md` §"The milestone contract". Unchanged — no host exists.

**No criterion was found unmet that the project claims to have met.** The
substitutions and deviations are the evaluation script's rename to
`run_evals.py`, the M7A/M7B split with the deployment clause deferred, and the
demo-script reading above.

---

## Update — 2026-12-24

Written against commit `a2a5b7f` plus the uncommitted work described here. The
body above is left as written on 2026-12-23; this section records what changed
since, and the one verdict it revises is marked inline.

**Counts have moved.** The backend suite is now **459 passed, 20 skipped**
(unit 285 + 8 skipped, integration 174 + 12 skipped). Run `51417704929` reported
456; three tests were added since, described below. Coverage is unchanged at 91%
(2,843 statements, 253 uncovered) because the new tests exercise configuration
rather than `app/`.

**Two repository-side gaps closed, both found by re-inspecting rather than by
reading the previous report:**

| Gap | Resolution | Verification |
|---|---|---|
| The production port isolation added in `b21a0d9` had **no regression test**. Removing a `ports: !override []` would have been silent, and Compose concatenates `ports` lists, so Postgres and Redis would have been published again | `backend/tests/test_deploy_ports.py` — three tests asserting that every service the base file publishes is reset in the overlay, that Caddy publishes exactly 80/tcp, 443/tcp and 443/udp, and that nothing else declares a published port | Negative-controlled three ways: removing Postgres's reset, changing Caddy's ports, and giving the API a published port each fail the suite (exit 1); the unmodified overlay passes. Asserted against the compose files directly, so it needs no Docker daemon in CI |
| **`caddy` and `frontend` had no healthcheck.** `restart: always` covers a crash but not a hung-but-listening process | Healthchecks added to both in the production overlay. `migrate` is deliberately left without one — it is a one-shot job — and `api` carries one in its image | Both probe commands were run against the real base images (`caddy:2-alpine`, `nginx:1.27-alpine`) and then through Docker's health machinery with the exact configured command: both report `healthy`. A deliberately wrong probe reports `unhealthy`, so the mechanism discriminates |

**The frontend healthcheck is nginx liveness only.** It answers from the SPA
bundle, so a pass means "nginx is serving", not "the API is up" — the same trap
that made `/health` through the frontend a false pass. Application readiness is
`GET /ready` through Caddy, and the overlay comments say so.

**Unchanged:** M7's deployment clauses are still deferred, AgentFlow is still
not deployed, and M8 acceptance still requires the owner's approval. Nothing in
this update supplies it.
