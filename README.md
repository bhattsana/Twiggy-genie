# Twiggy Genie

Food ordering for six Indian cities: a commerce API, an authenticated MCP server, and Genie, a web agent that orders through that same MCP server. One service serves the UI, `/api` and `/mcp`.

**Live URL:** _not deployed yet_

**Demo login:** `demo@twiggy.example` / `TwiggyDemo123` (public, shared)

## Stack
React, TypeScript, Vite, Tailwind · FastAPI, SQLAlchemy, SQLite/Postgres · official MCP Python SDK (Streamable HTTP) · any OpenAI-compatible LLM

## Run locally
```bash
cd frontend && npm install && npm run build && cd ..
cd backend && python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```
Open http://localhost:8000. Tables are created and the dataset is seeded on first start. MCP is at `/mcp` on the same process. For hot reload, run `npm run dev` in `frontend` (port 5173). If you use a port other than 8000, set `PORT` so the agent can reach `/mcp`.

Environment variables are listed in `.env.example`. Set them in the shell or host dashboard (the file is not auto-loaded).

## Tests and evaluation
```bash
cd backend && python -m pytest -q          # 41 tests
# optional: set TEST_DATABASE_URL to an empty Postgres database to run the concurrency test against it
cd .. && python evals/run_evals.py
python evals/conversations.py   # 20 multi-turn conversations
python evals/verify_deploy.py https://your-app   # all 8 tools against a live URL
```
With a real model (set `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`; run from the repo root with the backend environment active):
```bash
python evals/llm_smoke.py                  # read the transcript
# free tier rate limited? set EVAL_DELAY_SECONDS=10 first
python evals/run_evals.py --require-llm    # writes evals/REPORT-llm.md; aborts if any turn fell back
```
Latest measured run (rule-based planner, local SQLite, **no LLM**): 38/40 (95%), 0 allergen, diet, budget or confirmation violations, 3.1 tool calls per scenario, about 0.1 s per turn, $0 LLM cost. Full report: `evals/REPORT.md`.

The two failures are "a dessert under 150" where nothing qualifies: Hyderabad's cheapest vegetarian, tree-nut-free dish is ₹184, and in Mumbai the delivery fee pushes the total past ₹150. Genie says nothing fits; the scorer still counts that as a failure.

These scenarios were also used while fixing the agent, so treat 95% as a development score, not as an estimate for unseen requests.

The 20 multi-turn conversations pass 20/20 (rule-based planner). They are scripted by the same author as the agent.

## Test token and MCP clients
```bash
curl -X POST $URL/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
MCP Inspector: transport *Streamable HTTP*, URL `$URL/mcp`, header `Authorization: Bearer <token>`.

Claude Desktop (`claude_desktop_config.json`):
```json
{"mcpServers": {"twiggy": {"command": "npx",
  "args": ["-y", "mcp-remote", "$URL/mcp", "--header", "Authorization:${AUTH}"],
  "env": {"AUTH": "Bearer <token>"}}}}
```
Tested so far: MCP Python client and MCP Inspector CLI (local). Claude Desktop is not yet tested.

## MCP tools
| Tool | Input | Output |
|---|---|---|
| search_restaurants | city, cuisine, veg_only, max_price, max_total, min_rating, max_eta_minutes, dish_query, min_spice, max_spice, limit | restaurants with safe matching dishes |
| get_menu | restaurant_id, max_price, max_spice | dishes safe for the profile |
| add_to_cart | dish_id, quantity, mode (`set` + 0 removes) | cart |
| view_cart | none | cart |
| preview_order | confirm_large | cart + confirmation_id |
| place_order | confirmation_id | order |
| track_order / cancel_order | order_id | order |

## REST API
Interactive docs at `/docs`. `POST /api/auth/signup|login`, `GET|PUT /api/profile`, `GET /api/restaurants[/{id}/menu]`, `GET /api/cart`, `POST /api/cart/items`, `POST /api/orders/preview|place`, `GET /api/orders[/{id}]`, `GET /api/orders/{id}/events` (SSE), `POST /api/orders/{id}/cancel`, `POST /api/chat` (SSE), `POST /api/eval/token`.

## Deploy
1. Create a free Postgres database (e.g. Neon) and copy its connection URL.
2. Push this folder to a public GitHub repo. In Render: New > Blueprint > pick the repo.
3. Set `DATABASE_URL`, and the `LLM_*` variables if you have a key. For Gemini: `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/` and a current tool-calling Flash model as `LLM_MODEL`.
4. Check `/health` (it shows `llm` or `rules`), sign up in an incognito window, connect MCP Inspector to the public `/mcp`.

A free Render service sleeps when idle, so the first request is slow; an uptime pinger on `/health` helps.
The frontend can optionally go on Vercel (root `frontend`, `VITE_API_URL=<backend>`, backend `CORS_ORIGINS=<vercel URL>`).

## Separate frontend on Vercel (optional)
Import the repo, set Root Directory to `frontend`, add `VITE_API_URL=https://<render-app>` (no trailing slash), deploy, then set `CORS_ORIGINS=https://<vercel-app>` on Render and redeploy. Verified locally across two origins, not on Vercel. The Render URL alone also serves the UI.

## Feature status
| Feature | Status |
|---|---|
| Auth, profiles, commerce API, 8 MCP tools, confirmation, guardrails | Done, tested locally |
| Chat with tool trace, multi-turn edits, cart, tracking over SSE | Done, browser-tested |
| Rule-based planner | Done; this is what the eval numbers measure |
| LLM planner (streaming tool calls) | Tested over HTTP with a scripted OpenAI-compatible model; **not run against a real LLM** |
| Hinglish | Basic phrase mapping |
| Voice in/out | Browser speech APIs; **not tested with a microphone** |
| Preference memory, group orders, time/weather suggestions | Not built |
| Docker image, public deployment | **Not yet built or deployed** |

## Known limits
- Dish questions are detected by phrasing and answered from listed allergens and price only. The dataset has no ingredient list, oils, cross-contamination or portion size. Unusual wording may not be recognised.
- The server can prove a preview preceded an order, but not that a human saw it when an external MCP client is driving. Genie enforces the human "yes" in code.
- An allergy the dataset does not track (e.g. sesame) is warned about in chat but not stored in the profile; a new chat forgets it.
- No rate limiting. `/api/eval/token` is open because the challenge contract requires it.
- `is_open` decides availability; `open_hours` is not enforced.
- Delivery: straight-line distance at 20 km/h plus the longest prep time; fee ₹20 up to 5 km, then ₹4/km, per restaurant. Without coordinates, the city centre is used.
- The browser keeps the token in localStorage.

## AI usage log
- Claude (Anthropic) wrote the application code, tests, eval script and docs from my brief and the dataset, and ran the tests reported here.
- What I reviewed, changed and verified myself: _fill in before submitting_
