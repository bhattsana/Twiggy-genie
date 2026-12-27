"""Many simultaneous REST, MCP and chat requests must all finish. Database waits must never block the event loop."""
import asyncio, os, sys
from pathlib import Path
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from harness import server  # noqa: E402


async def hammer(base):
    limits = httpx.Limits(max_connections=64, max_keepalive_connections=32)
    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(60, pool=60), limits=limits) as c:
        token = (await c.post("/api/eval/token", json={"city": "Bengaluru"})).json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        await c.post("/api/cart/items", headers=h, json={"dish_id": "D0001"})
        cid = (await c.post("/api/orders/preview", headers=h, json={})).json()["confirmation_id"]
        oid = (await c.post("/api/orders/place", headers=h, json={
            "confirmation_id": cid, "explicit_confirmation": True
        })).json()["order_id"]
        mcp = {**h, "Accept": "application/json, text/event-stream"}
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "track_order", "arguments": {"order_id": oid}}}
        jobs = []
        for i in range(60):
            jobs += [c.get(f"/api/orders/{oid}", headers=h), c.post("/mcp", headers=mcp, json=call),
                     c.post("/api/chat", headers=h, json={"message": "track my order"}) if i % 6 == 0
                     else c.get("/api/cart", headers=h)]

        async def send_all():
            return await asyncio.gather(*jobs, return_exceptions=True)

        workload = asyncio.create_task(send_all())
        async with httpx.AsyncClient(base_url=base, timeout=5) as probe:
            health = await probe.get("/health")
        done = await asyncio.wait_for(workload, 90)
        return [r for r in done if isinstance(r, Exception) or r.status_code != 200], health


def test_concurrent_requests_all_finish():
    # set TEST_DATABASE_URL to an empty Postgres database to exercise real row locks
    extra = {"DATABASE_URL": os.environ["TEST_DATABASE_URL"]} if os.getenv("TEST_DATABASE_URL") else {}
    with server(LLM_API_KEY="", **extra) as (base, _):
        failed, health = asyncio.run(hammer(base))
    assert not failed, f"{len(failed)} requests failed: {failed[:2]}"
    assert health.status_code == 200
