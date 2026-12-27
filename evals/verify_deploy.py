"""Check a running deployment through its public endpoints. Usage: python evals/verify_deploy.py https://your-app"""
import asyncio, sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main(base):
    health = httpx.get(base + "/health", timeout=90).json()
    print("health:", health)
    r = httpx.post(base + "/api/eval/token", json={"diet": "veg", "city": "Bengaluru", "budget": 500}, timeout=60)
    r.raise_for_status()
    assert httpx.post(base + "/mcp", json={}).status_code == 401, "/mcp must reject anonymous calls"
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    async with streamablehttp_client(base + "/mcp", headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            assert len((await s.list_tools()).tools) == 8

            async def call(name, ok=True, **args):
                res = await s.call_tool(name, args)
                assert res.isError != ok, f"{name}: {res.content}"
                print(("PASS " if ok else "PASS (refused) ") + name)
                return res.structuredContent

            found = await call("search_restaurants", max_total=400)
            place = found["restaurants"][0]
            await call("get_menu", restaurant_id=place["restaurant_id"])
            await call("add_to_cart", dish_id=place["matching_dishes"][0]["dish_id"])
            await call("view_cart")
            await call("place_order", ok=False, confirmation_id="made-up", explicit_confirmation=True)
            preview = await call("preview_order")
            order = await call("place_order", confirmation_id=preview["confirmation_id"], explicit_confirmation=True)
            await call("place_order", ok=False, confirmation_id=preview["confirmation_id"], explicit_confirmation=True)
            await call("track_order", order_id=order["order_id"])
            cancel_preview = await call("cancel_order", order_id=order["order_id"])
            await call("cancel_order", order_id=order["order_id"],
                       confirmation_id=cancel_preview["confirmation_id"], explicit_confirmation=True)
    print("ALL CHECKS PASSED for", base)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles lack ₹
    asyncio.run(main(sys.argv[1].rstrip("/")))
