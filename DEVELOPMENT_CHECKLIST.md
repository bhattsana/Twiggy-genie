# Development Checklist

## Completed features
- Existing React, FastAPI, SQLite/Postgres, MCP, chat, commerce, and SSE flows preserved.
- Added persistent unknown-allergy protection on user profiles.
- Centralized diet and allergen checks remain in the backend service used by REST and MCP.
- MCP `place_order` and `cancel_order` now require explicit confirmation fields.
- REST order placement and cancellation require explicit confirmation in the request body.
- Added MCP and REST replay protection through single-use confirmation IDs.
- Added a lightweight SQLite migration for the unknown-allergy profile column.
- Added GitHub Actions CI with PostgreSQL 16, backend pytest, Python dependency checks, npm audit, frontend tests/build, and rule-based plus conversation evaluations; it runs on branch pushes, pull requests, and manual dispatch.
- Added a two-step cancellation preview/confirmation nonce bound to user and order ID.
- Added PostgreSQL concurrency integration coverage, conditionally skipped unless TEST_DATABASE_URL is configured.
- Added Vitest/Testing Library frontend tests and upgraded Vite to a patched release.
- Added mock-HTTP OpenAI-compatible timeout and malformed-response fallback tests.
- Catalog-grounded add-by-name now supports multiple dishes in one request; MCP cart batches are transactional and roll back together on invalid items.
- Added a local PostgreSQL 16 Compose stack with a persistent volume and health checks.
- Added explicit loading and error states for restaurant discovery, cart loading, and order history; added SSE order-tracking UI coverage.
- Added visible browser voice fallbacks for unsupported recognition/synthesis APIs and speech errors; recognized speech remains editable before sending.
- Added microphone-permission preflight, secure-context checks, standard and WebKit recognition detection, and explicit startup/listening states; permission and speech-service failures now have distinct messages.
- Added English (India) and Hindi (India) selection for browser speech recognition; text entry remains available in every voice state.
- Added authenticated shared carts with one-time hashed invite codes, member-owned contributions, member-profile safety checks, owner-only transfer, and reuse of the existing explicit-confirmation checkout.
- Added opt-in foreground order alerts from the existing order SSE stream; alerts are explicitly limited to an open Orders page and do not claim background Web Push.
- Persisted conversation recommendations across chat requests and verified that clearing history does not clear account profile preferences.

## Bugs fixed
- Unknown allergy declarations are now saved on the user, not only in temporary conversation state.
- New chats no longer lose unknown-allergy protection.
- Dish search and menu output return no recommendations when an unknown allergy cannot be verified.
- Cart additions are blocked for untracked allergies; cart removal remains allowed.
- The LLM tool list excludes `cancel_order` and `place_order`; placing is controlled by explicit chat confirmation.
- REST and MCP mutations are executed in database transaction contexts.
- REST profile and cart operations now preserve persisted unknown-allergy restrictions.
- Deployment verification and eval scripts updated for explicit place/cancel confirmation.
- Rule-based cancellation now asks for an explicit yes and does not execute on the first cancellation request.
- Added refresh-on-lock behavior for profile-sensitive operations.
- Existing SQLite databases and PostgreSQL users tables receive the unknown_allergens column migration.
- Frontend cancellation now previews first and requires a second explicit UI confirmation.
- Rule-based search distinguishes negative dessert/sweet/snack constraints from positive dessert requests.
- Restaurant search enforces dessert/snack exclusions and main-course filtering; `max_total` includes delivery.
- Natural-language maximum-total budgets are parsed and enforced against dish price plus delivery before recommendations are emitted.
- Explicit requests for up to five options are returned up to the requested count, with a clear explanation when fewer qualify.
- LLM-generated restaurant-search budgets are capped by the user's parsed total budget before reaching the backend service.
- Multiple named-dish additions resolve against the live city catalogue and are committed atomically; ambiguous selections are not silently guessed.
- Hinglish numeric budgets such as “300 rupaye ke andar” now normalize to the same authoritative total-budget filter as English requests.
- Group-cart transfer revalidates current diet/allergy profiles for every member, so a profile changed after contribution and an untracked allergy both block checkout.

## Tests executed
- Full backend suite, with `TEST_DATABASE_URL` temporarily derived from the running local test-only container: `python -m pytest -q` — **69 passed, 0 skipped, 60 warnings**. The real PostgreSQL concurrency test ran; the URL targeted only localhost, database/user `twiggy_test`, and the temporary environment variable was removed afterward. Warnings are MCP SDK deprecations.
- PostgreSQL module: `python -m pytest -q tests/test_postgres_concurrency.py` with the same isolated URL — **2 passed**, including concurrent cart updates/order replay and the production-database rejection guard.
- Focused regressions: `python -m pytest -q tests/test_app.py -k "shared_cart or hinglish_currency or saved_preferences"` — **5 passed, 32 deselected**. Covers group membership, current-profile revalidation, unknown allergies, owner transfer/checkout, Hinglish budget parsing, and persisted preferences/recommendation history.
- Focused safety: `python -m pytest -q tests/test_app.py -k "mcp_requires_valid_token or order_flow_replay_and_isolation or allergen_diet_closed_and_unknown_allergen or restaurant_search_enforces_delivery_inclusive_budget or rule_search_maximum_total_budget_filters_all_displayed_options or llm_cannot or model_cannot_change_cart_when_user_forbids_it or unsafe_tool_call_is_refused_by_backend or read_only_yes_does_not_place_or_cancel or mcp_place_and_cancel_require_explicit_confirmation"` — **7 passed, 30 deselected**.
- Prompt-injection and LLM guard suite: `python -m pytest -q tests/test_llm_guard.py tests/test_llm_wire.py` — **8 passed**. These tests cover hostile tool calls, refusal to add when the user forbids cart changes, model attempts to place/approve, malformed output, timeout fallback, and explicit-budget caps.
- Frontend: `npm test` — **24 passed, 0 failed, 0 skipped**. `npx vitest run src/test/chat.test.tsx` — **11 passed**, including English/Hindi recognition selection and fallback states.
- Production build: `npm run build` — **passed** (TypeScript check and Vite production bundle).
- Dependency audit: `npm audit --audit-level=low` — **0 vulnerabilities** (no frontend dependency changes were made in this gap-closing pass).
- Rule evaluation: `python evals/run_evals.py` — **38/40 passed**, 0 allergy/diet/budget/confirmation violations. Scenarios 20 and 34 are catalogue no-result cases, detailed below.
- Multi-turn evaluation: `python evals/conversations.py` — **20/20 passed**.
- Compose clean restart: `docker compose down` (without `-v`) followed by `docker compose up --build -d` — app and PostgreSQL 16 started healthy on `127.0.0.1:18767`; the existing local volume was preserved.
- Compose endpoints: `/health` returned HTTP 200 with `{"status":"ok","planner":"rules"}` and `/` returned HTTP 200. `python evals/verify_deploy.py http://127.0.0.1:18767` passed all eight MCP tools, including anonymous rejection, invalid/replayed confirmation refusal, placement, tracking, and confirmed cancellation.
- Browser smoke on the local Compose app: demo authentication succeeded, chat navigation loaded, restaurant discovery rendered its filters and catalogue results, and logout returned to the public home page. No production account or data was used.
- A separate two-user Compose PostgreSQL smoke flow passed: create invite, join, contribute a catalog dish, owner transfer, and member leave. No production data was used.
- CI workflow: YAML parsing, least-privilege permission, and required-step structure checks passed. `python -m pip check` reported no broken requirements; `npm audit --audit-level=low` reported **0 vulnerabilities**. Initial remote run #1 on `fa95346` failed at backend concurrency: **68 passed, 1 failed, 60 warnings**; subsequent frontend/audit/build/evaluation steps were skipped. The test launched 180 concurrent requests through the default client pool and timed out on the hosted runner. It now caps active client connections at 64, increases the request timeout, and probes `/health` concurrently through an independent client. Focused PostgreSQL concurrency test — **1 passed**; full backend suite after the fix — **69 passed, 0 skipped, 60 warnings**. Remote runs #2, #3, and #4 passed all workflow steps (backend, dependency checks, frontend audit/build/tests, and both evaluations): [run #2](https://github.com/bhattsana/Twiggy-genie/actions/runs/52144123657), [run #3](https://github.com/bhattsana/Twiggy-genie/actions/runs/52144578055), [run #4](https://github.com/bhattsana/Twiggy-genie/actions/runs/52146159527).
- Terminal EOFError investigation: `rg -n -i "EOFError|Unexpected EOF|Exception in ASGI|Traceback" backend frontend` found no source match. The last 30 container log lines contained normal MCP and `/health` requests only. Ten consecutive health probes returned HTTP 200; Docker reports the app healthy with **0 restarts**, and the shared browser page reloaded and exposed the Group order route. The EOFError was not reproduced; without its original terminal traceback its cause cannot be established. A larger Docker log-tail request did not complete, so no claim is made about the entire log history.
- Browser voice check (Chrome 150 / Electron 43): secure localhost, online, standard/WebKit recognition APIs present, and microphone permission granted; recognition returned the browser `network` error. No speech transcript or hardware capture was verified. Browser TTS did complete using 8 voices.
- Mocked UI tests verify the opt-in Notification/SSE transition behavior. Native OS notification delivery and background Web Push were not tested or implemented.
- Live LLM provider verification: **not run** because no API key was configured. The OpenAI-compatible mock HTTP tests ran as part of the backend suite; they are not live-model results.

## Known remaining limitations
- The two rule-eval failures are dataset limitations, not safety-rule or implementation failures:
  - Scenarios 20 (Mumbai) and 34 (Hyderabad) request a dessert under ₹150 with a vegetarian, tree-nut-free profile.
  - The catalogue has no dessert-cuisine restaurant/menu entries in either city, so neither request has a valid catalog result. The system correctly returned no recommendation rather than inventing a dish or violating restrictions.
- Unknown allergens cannot be verified against the catalogue; the system blocks recommendations and tells the user to confirm with the restaurant.
- Menu data has no formal course/category field; current dessert and snack exclusion classification uses known cuisine labels and dish-name patterns, so newly added catalogue items may need category metadata or classifier updates.
- MCP external clients must set `explicit_confirmation=true`; the backend cannot prove that a human visually saw a preview outside Twiggy Genie.
- There is no real payment integration.
- Group carts use owner-mediated checkout, not split payments: the owner transfers the combined cart into their empty personal cart and uses the normal preview and explicit confirmation.
- Order alerts are foreground browser notifications tied to SSE while the Orders page is open; service-worker/Web Push delivery in the background is not implemented.
- No production database or public deployment was used.
- Real LLM availability and live deployment were not verified in this session.
- Speech recognition did not produce a transcript: the browser-native recognition service returned `network` despite online status, secure localhost, supported APIs, and granted microphone permission. The web API does not expose which remote endpoint failed, so a provider outage, proxy, or network restriction cannot be distinguished here. Microphone hardware reliability and successful speech-to-text remain unverified.

## Deployment status
- `render.yaml`, Dockerfile, Compose configuration, health endpoint, environment variables, and MCP route were inspected. Compose configuration and rebuilt Docker image passed; local app and PostgreSQL containers are healthy and the application/MCP flows were exercised.
- The feature branch was pushed; no public Render deployment was verified or claimed. The Render dashboard is not connected here, and `DATABASE_URL` remains a dashboard-supplied value.
- No production database or deployment was used. The local Compose stack uses its own PostgreSQL volume and test-only credentials.
- Deployment verification script now calls the tools with explicit confirmation arguments.
- Required production configuration: `DATABASE_URL`, `SECRET_KEY` of at least 32 characters, optional `LLM_*` values, and `CORS_ORIGINS`.
- GitHub Actions workflow is active; run #4 on commit `0bf5655` passed: [run #4](https://github.com/bhattsana/Twiggy-genie/actions/runs/52146159527). The project is not publicly deployed.

## Rubric assessment

The supplied sprint brief identifies the work areas below but does not provide criterion point values or a separately numbered judging scorecard. These are evidence-based workstream assessments, not claims of official scores.

| Core workstream | Implementation status | Exact verification command and actual result | Evidence and remaining limitation |
|---|---|---|---|
| Secure accounts and per-user data | Implemented: authentication, ownership checks, saved profiles, unknown-allergy persistence | Backend `python -m pytest -q` — **69 passed, 0 skipped** with isolated PostgreSQL configured | Includes cross-user MCP, profile persistence, history clearing, and unknown-allergy tests; local only |
| Restaurant discovery and commerce | Implemented: catalog search, delivery-inclusive budgets, cart, preview, order, tracking, cancellation | Backend suite **69 passed**; frontend `npm test` — **24 passed**; `npm run build` — **passed** | Compose order flow passed; no payment gateway |
| MCP integration | Eight typed tools implemented with auth, ownership, and confirmation rules | `python evals/verify_deploy.py http://127.0.0.1:18767` — **all 8 tools passed** | Local Compose only; external clients cannot prove a human saw their preview |
| Conversational agent and intent handling | Rule planner, multi-turn context, saved preferences, Hinglish normalization, mock OpenAI-compatible integration | `python evals/conversations.py` — **20/20**; focused backend intent/preferences command — **5 passed, 32 deselected** | Live LLM not tested (no key); Hinglish speech transcription unverified |
| Safety and policy enforcement | Backend diet/allergy/budget checks, read-only handling, explicit confirmation, replay defense, group-member revalidation | Backend suite — **69 passed, 0 skipped**; rule evaluation — **38/40, zero safety violations** | Local only; unknown allergens still require restaurant confirmation; no production security assessment |
| Evaluation and quality | Backend/frontend regressions, group-order tests, and order-alert UI tests | `python evals/run_evals.py` — **38/40**; `python evals/conversations.py` — **20/20**; `npm test` — **24 passed**; PostgreSQL module — **2 passed** | Two catalogue no-result scenarios remain; browser STT and background push are gaps |
| Deployment and operational readiness | Docker/Compose, health endpoint, env documentation, Render config, GitHub Actions workflow | Clean Compose build/start — **passed**; `/health` and `/` — **HTTP 200**; deployment verifier — **all 8 tools passed**; GitHub Actions run #4 — **passed** | Initial CI attempt failed in the high-concurrency test; the test was stabilized and remote runs #2–#4 are green ([run #4](https://github.com/bhattsana/Twiggy-genie/actions/runs/52146159527)). No Render connector, production database URL, or verified public service URL is available; no public deployment is claimed. |

Bonus-feature evidence: English/Hindi recognition-language selection and text fallback are implemented; the Hindi selection test is not a successful Hinglish speech transcript. Browser TTS completed, but browser STT returned `network` despite permission and support. Recommendation context and shared group carts have regression coverage; group checkout is owner-mediated. Order notifications are tested with mocked SSE/Notification APIs and work only while the page is open; background push is absent. No bonus score is claimed without an official rubric and externally verifiable evidence.

## Final submission readiness
- [x] Existing branch kept: `audit/hardening-2026-12-27`
- [x] Critical backend safety fixes implemented
- [x] MCP and REST confirmation/replay protections implemented
- [x] Unknown-allergy persistence implemented
- [x] Backend suite, frontend tests/build, and evaluation suites verified locally
- [x] Local Compose application, database, health check, browser order flow, and eight MCP tools verified
- [x] CI workflow added
- [x] Remote GitHub Actions workflow green: run #4 passed after the verification refresh
- [x] Persistent account preferences/recommendation context, Hinglish currency parsing, shared-cart safety, and foreground order alerts implemented with regressions
- [ ] Live LLM smoke test (requires credentials)
- [ ] Successful speech-recognition transcript / microphone verification
- [ ] Background Web Push (not in current scope)
- [ ] Public deployment (awaiting Render dashboard DATABASE_URL configuration and public URL)
