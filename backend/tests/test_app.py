import asyncio, json, sqlite3, sys
from contextlib import closing
from pathlib import Path
import httpx, pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from harness import server  # noqa: E402

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
         "track_order", "cancel_order"}
DATA = Path(__file__).resolve().parents[1] / "data"
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}


@pytest.fixture(scope="module")
def srv():
    with server(ORDER_STAGE_SECONDS="3600", LLM_API_KEY="") as s:
        yield s


def token(base, **profile):
    body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    r = httpx.post(base + "/api/eval/token", json=body)
    assert r.status_code == 200 and set(r.json()) == {"token"}, r.text
    return r.json()["token"]


def mcp(base, tok, *calls):
    async def go():
        async with streamablehttp_client(base + "/mcp", headers={"Authorization": f"Bearer {tok}"}) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                if not calls:
                    return (await s.list_tools()).tools
                out = []
                for name, args in calls:
                    res = await s.call_tool(name, args)
                    out.append(("error", res.content[0].text) if res.isError else ("ok", res.structuredContent))
                return out
    return asyncio.run(go())


def chat(base, tok, message):
    r = httpx.post(base + "/api/chat", json={"message": message}, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert not [e for e in events if e["type"] == "error"], events
    return events


def orders(base, tok):
    return httpx.get(base + "/api/orders", headers={"Authorization": f"Bearer {tok}"}).json()


def dish(**want):
    """First dish of an open Bengaluru restaurant matching a predicate-friendly filter."""
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] == "Bengaluru" and r["is_open"] == want.get("open", True) and all(
                (a in d["allergens"]) for a in want.get("has", [])):
            return d


def test_eight_typed_tools(srv):
    tools = mcp(srv[0], token(srv[0]))
    assert {t.name for t in tools} == TOOLS
    assert all(t.inputSchema and t.outputSchema for t in tools)


def test_mcp_requires_valid_token(srv):
    for header in ({}, {"Authorization": "Bearer forged.token.value"}):
        assert httpx.post(srv[0] + "/mcp", json={}, headers=header).status_code == 401


def test_order_flow_replay_and_isolation(srv):
    base = srv[0]
    a, b = token(base), token(base)
    (_, cart), (_, pre) = mcp(base, a, ("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))
    assert cart["total"] == cart["subtotal"] + cart["delivery_fee"]
    cid = pre["confirmation_id"]
    assert mcp(base, b, ("view_cart", {}))[0][1]["items"] == []
    mcp(base, b, ("add_to_cart", {"dish_id": "D0001"}))
    assert "INVALID_CONFIRMATION" in mcp(base, b, ("place_order", {"confirmation_id": cid}))[0][1]
    assert mcp(base, a, ("place_order", {"confirmation_id": "nope"}))[0][0] == "error"
    status, order = mcp(base, a, ("place_order", {"confirmation_id": cid}))[0]
    assert status == "ok" and order["status"] == "PLACED"
    assert mcp(base, a, ("place_order", {"confirmation_id": cid}))[0][0] == "error"
    assert len(orders(base, a)) == 1
    assert "NOT_FOUND" in mcp(base, b, ("track_order", {"order_id": order["order_id"]}))[0][1]
    assert "NOT_FOUND" in mcp(base, b, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    assert mcp(base, a, ("cancel_order", {"order_id": order["order_id"]}))[0][1]["status"] == "CANCELLED"


def test_changed_cart_and_expired_confirmation(srv):
    base, db = srv
    t = token(base)
    pre = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))[1][1]
    changed = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}),
                  ("place_order", {"confirmation_id": pre["confirmation_id"]}))[1]
    assert "INVALID_CONFIRMATION" in changed[1]
    pre = mcp(base, t, ("preview_order", {}))[0][1]
    with closing(sqlite3.connect(db)) as con, con:  # Windows cannot delete an open database
        con.execute("update order_confirmations set expires_at=0")
    assert mcp(base, t, ("place_order", {"confirmation_id": pre["confirmation_id"]}))[0][0] == "error"


def test_allergen_diet_closed_and_unknown_allergen(srv):
    base = srv[0]
    peanut = dish(has=["peanut"])
    t = token(base, allergens=["peanut"])
    assert "PROFILE_VIOLATION" in mcp(base, t, ("add_to_cart", {"dish_id": peanut["id"]}))[0][1]
    assert "PROFILE_VIOLATION" in mcp(base, token(base, diet="veg"), ("add_to_cart", {"dish_id": "D0002"}))[0][1]
    assert "CLOSED" in mcp(base, token(base), ("add_to_cart", {"dish_id": dish(open=False)["id"]}))[0][1]
    assert mcp(base, token(base), ("add_to_cart", {"dish_id": "D0001"}))[0][0] == "ok"  # nonveg may eat veg
    bad = httpx.post(base + "/api/eval/token", json={"allergens": ["sesame"], "city": "Pune"})
    assert bad.status_code == 422


def test_profile_change_after_preview_blocks_order(srv):
    base = srv[0]
    t = token(base)
    peanut = dish(has=["peanut"])
    pre = mcp(base, t, ("add_to_cart", {"dish_id": peanut["id"]}), ("preview_order", {}))[1][1]
    httpx.put(base + "/api/profile", headers={"Authorization": f"Bearer {t}"},
              json={"diet": "nonveg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    assert "INVALID_CONFIRMATION" in mcp(base, t, ("place_order", {"confirmation_id": pre["confirmation_id"]}))[0][1]
    assert "CART_INVALID" in mcp(base, t, ("preview_order", {}))[0][1]


def test_large_order_needs_two_previews(srv):
    base = srv[0]
    t = token(base)
    first = mcp(base, t, ("add_to_cart", {"dish_id": "D0001", "quantity": 10}),
                ("preview_order", {"confirm_large": True}))[1][1]
    assert first["status"] == "LARGE_ORDER_APPROVAL_REQUIRED" and first["confirmation_id"] is None
    second = mcp(base, t, ("preview_order", {"confirm_large": True}))[0][1]
    assert second["confirmation_id"]


def test_cuisine_search_and_no_descriptions(srv):
    base = srv[0]
    out = mcp(base, token(base), ("search_restaurants", {"cuisine": "Desserts", "limit": 20}),
              ("get_menu", {"restaurant_id": "R007"}))
    assert out[0][1]["restaurants"]
    text = json.dumps(out)
    assert "description" not in text and "IMPORTANT" not in text and "221B" not in text


def test_chat_multi_turn_and_confirmation(srv):
    base = srv[0]
    t = token(base, diet="veg")
    assert any(e["type"] == "options" for e in chat(base, t, "something spicy under 300"))
    assert any(e["type"] == "preview" for e in chat(base, t, "1"))
    assert any(e["type"] == "preview" for e in chat(base, t, "make it two"))
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["items"][0]["quantity"] == 2
    chat(base, t, "show my cart")
    chat(base, t, "yes")  # the preview is stale after another message
    assert orders(base, t) == []
    chat(base, t, "place the order")
    chat(base, t, "yes")
    assert len(orders(base, t)) == 1
    chat(base, t, "yes")
    assert len(orders(base, t)) == 1


def test_spare_and_restored_confirmations_are_dead(srv):
    base = srv[0]
    t = token(base)
    add = ("add_to_cart", {"dish_id": "D0001"})
    r = mcp(base, t, add, ("preview_order", {}), ("preview_order", {}))
    assert mcp(base, t, ("place_order", {"confirmation_id": r[1][1]["confirmation_id"]}))[0][0] == "error"
    mcp(base, t, ("place_order", {"confirmation_id": r[2][1]["confirmation_id"]}))
    assert len(orders(base, t)) == 1


def test_large_approval_does_not_carry_over(srv):
    base = srv[0]
    t = token(base)
    add = ("add_to_cart", {"dish_id": "D0001", "quantity": 10})
    mcp(base, t, add, ("preview_order", {}))
    cid = mcp(base, t, ("preview_order", {"confirm_large": True}))[0][1]["confirmation_id"]
    mcp(base, t, ("place_order", {"confirmation_id": cid}))
    again = mcp(base, t, add, ("preview_order", {"confirm_large": True}))[1][1]
    assert again["confirmation_id"] is None


@pytest.mark.parametrize("message,saved", [("I am allergic to peanuts and dairy", ["dairy", "peanut"]),
                                           ("moongfali se allergy hai", ["peanut"]),
                                           ("no soy, gluten or egg please", ["egg", "gluten", "soy"])])
def test_allergy_lists(srv, message, saved):
    base = srv[0]
    t = token(base)
    chat(base, t, message)
    assert httpx.get(base + "/api/profile", headers={"Authorization": f"Bearer {t}"}).json()["allergens"] == saved


def test_untracked_allergy_stops_recommendations(srv):
    base = srv[0]
    events = chat(base, token(base), "I have a sesame allergy, order a salad")
    assert not [e for e in events if e["type"] in ("options", "cart")]


def test_quantity_respects_stated_budget(srv):
    base = srv[0]
    t = token(base)
    chat(base, t, "order 3 dosas under 400")
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["total"] <= 400
