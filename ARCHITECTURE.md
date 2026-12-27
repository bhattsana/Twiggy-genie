# Architecture

```mermaid
flowchart LR
  UI[React app] -->|REST + SSE| API[FastAPI]
  UI -->|/api/chat| G[Genie agent]
  G -->|MCP, user's bearer token| M[/mcp: 8 tools/]
  X[Claude Desktop / Inspector] --> M
  G -.tool schemas, no place_order.-> L[LLM]
  API --> S[service.py: all rules]
  M --> S
  S --> DB[(SQLite / Postgres)]
```

## Components
| File | Responsibility |
|---|---|
| `service.py` | Diet, allergen, availability, price, ETA, confirmation and order rules |
| `mcp_server.py` | Typed tool schemas; resolves the user from the token |
| `main.py` | REST, auth endpoints, SSE, serves the UI, mounts `/mcp` |
| `agent.py` | Planners (LLM and rules) plus the yes/no confirmation gate |

## Data model
- `users` (with profile) 1—N `cart_items` N—1 `dishes` N—1 `restaurants`
- `users` 1—N `order_confirmations`, `orders` 1—N `order_items`; status history is stored on the order
- `users` 1—1 `conversations` (agent state and messages)

A cart is the set of a user's rows: there is no cart id to steal. Schema is created at startup (no migration tool).

## Flows
**Auth:** password (scrypt) or eval profile → JWT → `Authorization: Bearer`. The user id only ever comes from the token. `/mcp` returns 401 without a valid one.

**Confirmation:** `preview_order` validates the cart and stores a random id with user, hash of (dishes, quantities, prices, total, address) and 10-minute expiry. `place_order` claims it with one conditional `UPDATE`, revalidates the cart, compares hashes and creates the order, all in one transaction. A unique constraint on `orders.confirmation_id` backs it up. Any cart or profile change, a newer preview, or a placed order kills older ids.

**Above ₹2,000:** the first preview never returns an id. A second call with `confirm_large` does. Genie strips that flag from LLM calls; only the user's "yes" sets it.

**Order status:** computed from elapsed time when read, so no worker process and restarts are harmless. History is persisted on read.

## Dish questions
Before either planner, `inquiry.py` detects questions about a dish. The answer is built from data by code (never by the model), and cart, preview and cancel tools are blocked for that turn and whenever the user says not to change the cart. A hidden (profile-blocked) dish is read directly from the catalogue so the reason can be explained.

## Concurrency
Database work reached from async code (MCP tools, token checks, agent state, SSE reads) runs in worker threads. Run on the event loop, one lock or connection-pool wait froze every request on Postgres. `tests/test_concurrency.py` guards this.

## Security
- Restaurant descriptions are never returned by any endpoint or tool, so injected text cannot reach a model through them. Other catalogue text is treated as data.
- No tool can change the delivery address.
- Unknown allergens are rejected rather than silently ignored.
- Chat can tighten a profile ("I'm allergic to soy") but never loosen it.

## Trade-offs
- **One service** for API, MCP and UI: one deploy and no drift; they cannot scale separately.
- **Agent calls MCP over loopback HTTP:** a little latency for exactly the path external clients use.
- **Rules fallback:** works with no key and is reproducible, but understands far less than an LLM.
- **Name-based reference matching** in the rules planner is simple and can misread unusual phrasing.
