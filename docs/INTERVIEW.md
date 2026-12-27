# Walkthrough preparation

Say what is true: Claude (AI) wrote the code and tests from your brief. Explain what you checked, ran and changed yourself. Before the interview, run the tests and break one guard on purpose (for example delete the `consumed_at` condition in `place_order`) to see which test fails.

## Files to have open, in order
| File | Look at |
|---|---|
| `ARCHITECTURE.md` | diagram |
| `backend/app/service.py` | `violation`, `revoke`, `preview_order`, `place_order`, `_advance` |
| `backend/app/mcp_server.py` | `_run`, one tool, the Pydantic models |
| `backend/app/auth.py` | `make_token`, `user_id_from_header` |
| `backend/app/agent.py` | `Turn.run`, `confirm`, `llm`, `rules` |
| `evals/run_evals.py` | `run_one` |
| `backend/tests/` | replay, isolation, hostile-model tests |

## 20-minute script
**0–2 What it is.** "Food ordering across six cities. A commerce backend, an MCP server with eight tools, and a web agent that uses those same tools. The hard part is being safe when the thing calling you is a language model."

**2–4 Architecture.** One FastAPI service serves UI, REST and `/mcp`. Every path ends in `service.py`, so rules exist once. Trade-off: one deploy and no drift, but no independent scaling.

**4–6 MCP.** A standard protocol: a client discovers tools and their schemas, then calls them, so Claude Desktop and Genie need no custom integration. Transport is Streamable HTTP, stateless. Input schemas come from type hints, output schemas from Pydantic models. Flow: search → menu → add → view → preview → place → track/cancel.

**6–8 Auth and isolation.** Passwords use scrypt. A signed JWT carries the user id. No tool accepts a user or cart id. Orders are queried by id AND user id, so another user gets NOT_FOUND.

**8–11 Confirmation.** Preview stores a random id with the user, a hash of items, prices, total and address, and an expiry. Place claims it with a conditional UPDATE inside one transaction, revalidates, compares the hash, creates the order. Cart changes, newer previews and placed orders revoke older ids. Above ₹2,000 two previews are needed.

**11–13 Ask or act.** `Turn.run`: tighten the profile, handle yes/no in code, then the LLM, else rules. The model gets no `place_order` and `confirm_large` is stripped. It is told to ask one question when dish, quantity or target is unclear. Rules planner asks when there is no food signal, no referent, or several targets.

**13–15 Guardrails.** `violation()` runs at search, menu, add, preview and place. Unknown allergies are not guessed. Restaurant descriptions are never returned, so injected text has no route to the model. Closed restaurants are refused on add and rechecked at preview and place.

**15–17 Evaluation.** 40 intents through the real chat endpoint; constraints rechecked against the raw dataset, not the app's functions. Rule planner: 38/40, zero violations. Both misses are ₹150 desserts with no qualifying option. I would not call this an unseen-data score, since the same intents guided fixes. State your LLM numbers only if you have run them.

**17–19 A real bug.** Previewing twice left two valid ids. After ordering, re-adding the same dish made the hash match again, so the spare placed a second order with no preview. Fix: `revoke()` plus a regression test. Lesson: matching the content is not the same as matching what the user just saw.

**19–20 Limits and next.** The server cannot prove a human saw a preview when an external client drives. No rate limiting. Delivery distance is straight-line. Next: unseen eval set, preference memory.

## Second real bug: the server froze on Postgres
180 mixed requests: 179 failed and `/health` stopped answering. SQLite passed, so local tests missed it. Database calls on the event loop could block it while the request holding the lock or connection needed that loop to finish. Fix: `asyncio.to_thread` (see `_run` in `mcp_server.py`). Lesson: load-test on the production database.

## Questions and follow-ups
**Why is a prompt instruction not enough?** A model can ignore or be talked out of it, and external clients have their own prompts.
*What if `place_order` only checked that the id exists?* Another user's id, an expired or used one, or one for a different cart would all work.
*Two requests at the same instant?* Only one conditional UPDATE matches a row with `consumed_at IS NULL`. Eight parallel calls on Postgres produced one order.
*The transaction fails after claiming?* The claim rolls back with it.
*Can a model approve a large order itself?* In Genie, no. An external client can call preview twice; that is a known limit. A fix would be approval on a channel the model cannot reach, such as a button in our UI.
*Can a stolen token be revoked?* Not individually. It lasts 30 days. Changing the secret revokes all.
*Why scrypt, why JWT?* Slow, salted, memory-hard hashing; stateless verification.
*Why does chat only tighten restrictions?* A false tightening is an annoyance; a false loosening can hurt someone.
*What about a dish whose allergen data is wrong?* The system trusts the catalogue's list. It cannot detect errors in it.
*Why compute order status from time?* No worker, survives restarts. A real system would be driven by events.
*Is the rules planner just keyword matching?* Yes, largely. It is the no-key baseline. Say so.
*Where is AI used, where not?* The LLM interprets language and chooses tools. Identity, money, diet and order placement are deterministic code. AI also wrote the code.
*What would you change at scale?* Migrations, rate limits, SQL-side filtering instead of Python loops, a separate agent service.
