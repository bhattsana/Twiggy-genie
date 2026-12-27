import asyncio, json, sqlite3, sys
from contextlib import closing
from pathlib import Path
import httpx, pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.agent import Turn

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
    assert "INVALID_CONFIRMATION" in mcp(base, b, ("place_order", {"confirmation_id": cid, "explicit_confirmation": True}))[0][1]
    assert mcp(base, a, ("place_order", {"confirmation_id": "nope", "explicit_confirmation": True}))[0][0] == "error"
    status, order = mcp(base, a, ("place_order", {"confirmation_id": cid, "explicit_confirmation": True}))[0]
    assert status == "ok" and order["status"] == "PLACED"
    assert mcp(base, a, ("place_order", {"confirmation_id": cid, "explicit_confirmation": True}))[0][0] == "error"
    assert len(orders(base, a)) == 1
    assert "NOT_FOUND" in mcp(base, b, ("track_order", {"order_id": order["order_id"]}))[0][1]
    assert "NOT_FOUND" in mcp(base, b, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    cancel_preview = mcp(base, a, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    assert mcp(base, a, ("cancel_order", {
        "order_id": order["order_id"],
        "confirmation_id": cancel_preview["confirmation_id"],
        "explicit_confirmation": True
    }))[0][1]["status"] == "CANCELLED"


def test_shared_cart_owner_transfer_and_existing_explicit_checkout(srv):
    base = srv[0]
    owner, member, outsider = token(base), token(base, diet="veg"), token(base)
    headers = lambda t: {"Authorization": f"Bearer {t}"}
    created = httpx.post(base + "/api/group-carts", headers=headers(owner)).json()
    cart_id, invite = created["cart_id"], created["invite_code"]
    assert httpx.post(base + "/api/group-carts/join", headers=headers(member),
                      json={"invite_code": invite}).json()["cart_id"] == cart_id
    dish_data = next(d for d in DISHES if d["veg_type"] == "veg" and "peanut" not in d["allergens"]
                     and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                     and RESTAURANTS[d["restaurant_id"]]["is_open"])
    assert httpx.post(base + f"/api/group-carts/{cart_id}/items", headers=headers(member),
                      json={"dish_id": dish_data["id"], "quantity": 1}).status_code == 200
    view = httpx.get(base + f"/api/group-carts/{cart_id}", headers=headers(owner)).json()
    assert view["member_count"] == 2 and view["can_transfer"]
    assert httpx.get(base + f"/api/group-carts/{cart_id}", headers=headers(outsider)).status_code == 403
    assert httpx.post(base + f"/api/group-carts/{cart_id}/transfer",
                      headers=headers(member)).status_code == 403
    transferred = httpx.post(base + f"/api/group-carts/{cart_id}/transfer",
                            headers=headers(owner))
    assert transferred.status_code == 200
    assert transferred.json()["status"] == "TRANSFERRED"
    assert len(transferred.json()["cart"]["items"]) == 1
    assert httpx.post(base + f"/api/group-carts/{cart_id}/transfer",
                      headers=headers(owner)).status_code == 409
    preview = httpx.post(base + "/api/orders/preview", headers=headers(owner), json={}).json()
    assert preview["confirmation_id"]
    order = httpx.post(base + "/api/orders/place", headers=headers(owner),
                       json={"confirmation_id": preview["confirmation_id"],
                             "explicit_confirmation": True})
    assert order.status_code == 200 and order.json()["status"] == "PLACED"


def test_shared_cart_transfer_rechecks_every_member_and_requires_empty_cart(srv):
    base = srv[0]
    owner, member = token(base), token(base)
    headers = lambda t: {"Authorization": f"Bearer {t}"}
    group = httpx.post(base + "/api/group-carts", headers=headers(owner)).json()
    group_id = group["cart_id"]
    assert httpx.post(base + "/api/group-carts/join", headers=headers(member),
                      json={"invite_code": group["invite_code"]}).status_code == 200
    peanut_dish = dish(has=["peanut"])
    assert httpx.post(base + f"/api/group-carts/{group_id}/items", headers=headers(owner),
                      json={"dish_id": peanut_dish["id"]}).status_code == 200
    assert httpx.put(base + "/api/profile", headers=headers(member),
                     json={"diet": "nonveg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}).status_code == 200
    assert not httpx.get(base + f"/api/group-carts/{group_id}", headers=headers(owner)).json()["can_transfer"]
    assert httpx.post(base + f"/api/group-carts/{group_id}/transfer",
                      headers=headers(owner)).status_code == 422

    safe_dish = next(d for d in DISHES if "peanut" not in d["allergens"]
                     and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                     and RESTAURANTS[d["restaurant_id"]]["is_open"])
    httpx.post(base + f"/api/group-carts/{group_id}/items", headers=headers(owner),
               json={"dish_id": peanut_dish["id"], "quantity": 0, "mode": "set"})
    httpx.post(base + f"/api/group-carts/{group_id}/items", headers=headers(owner),
               json={"dish_id": safe_dish["id"]})
    mcp(base, owner, ("add_to_cart", {"dish_id": "D0001"}))
    assert httpx.post(base + f"/api/group-carts/{group_id}/transfer",
                      headers=headers(owner)).status_code == 409


def test_shared_cart_transfer_fails_closed_for_unknown_member_allergies(srv):
    base = srv[0]
    owner, member = token(base), token(base)
    headers = lambda t: {"Authorization": f"Bearer {t}"}
    group = httpx.post(base + "/api/group-carts", headers=headers(owner)).json()
    group_id = group["cart_id"]
    httpx.post(base + "/api/group-carts/join", headers=headers(member),
               json={"invite_code": group["invite_code"]})
    chat(base, member, "I have a sesame allergy")
    safe_dish = next(d for d in DISHES if "peanut" not in d["allergens"]
                     and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                     and RESTAURANTS[d["restaurant_id"]]["is_open"])
    assert httpx.post(base + f"/api/group-carts/{group_id}/items", headers=headers(owner),
                      json={"dish_id": safe_dish["id"]}).status_code == 200
    response = httpx.post(base + f"/api/group-carts/{group_id}/transfer",
                          headers=headers(owner))
    assert response.status_code == 422
    assert response.json()["error"] == "GROUP_PROFILE_CONFLICT"
    assert httpx.delete(base + f"/api/group-carts/{group_id}/members/me",
                        headers=headers(member)).status_code == 200
    assert httpx.get(base + f"/api/group-carts/{group_id}", headers=headers(owner)).json()["can_transfer"]


def test_changed_cart_and_expired_confirmation(srv):
    base, db = srv
    t = token(base)
    pre = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))[1][1]
    changed = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}),
                  ("place_order", {"confirmation_id": pre["confirmation_id"], "explicit_confirmation": True}))[1]
    assert "INVALID_CONFIRMATION" in changed[1]
    pre = mcp(base, t, ("preview_order", {}))[0][1]
    with closing(sqlite3.connect(db)) as con, con:  # Windows cannot delete an open database
        con.execute("update order_confirmations set expires_at=0")
    assert mcp(base, t, ("place_order", {"confirmation_id": pre["confirmation_id"], "explicit_confirmation": True}))[0][0] == "error"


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
    assert "INVALID_CONFIRMATION" in mcp(base, t, ("place_order", {"confirmation_id": pre["confirmation_id"], "explicit_confirmation": True}))[0][1]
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


def test_chat_adds_exact_catalog_dish_by_name_and_quantity(srv):
    base = srv[0]
    search = mcp(base, token(base), ("search_restaurants", {"city": "Bengaluru", "limit": 20}))[0][1]
    target = next(
        dish for restaurant in search["restaurants"] if restaurant["distance_km"] <= 40
        for dish in restaurant["matching_dishes"]
        if (sum(other["name"] == dish["name"] for other in restaurant["matching_dishes"]) == 1
            and sum(other["restaurant_id"] == dish["restaurant_id"] and other["name"] == dish["name"]
                    for other in DISHES) == 1))
    t = token(base, diet="veg" if target["veg_type"] == "veg" else "nonveg")
    events = chat(base, t, f"Add 2 {target['name']} from {target['restaurant']} to my cart.")
    cart = httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()
    assert [(item["dish_id"], item["quantity"]) for item in cart["items"]] == [(target["dish_id"], 2)], events
    tools = [event["tool"] for event in events if event["type"] == "tool_start"]
    assert "search_restaurants" in tools and "add_to_cart" in tools
    assert "view_cart" not in tools


def test_chat_adds_multiple_unambiguous_catalog_dishes_atomically(srv):
    base = srv[0]
    search = mcp(base, token(base), ("search_restaurants", {"city": "Bengaluru", "limit": 20}))[0][1]
    rows = [dish for restaurant in search["restaurants"] if restaurant["distance_km"] <= 40
            for dish in restaurant["matching_dishes"]
            if sum(other["restaurant_id"] == dish["restaurant_id"] and other["name"] == dish["name"]
                   for other in DISHES) == 1]
    pair = next(
        (first, second) for first in rows for second in rows
        if first["dish_id"] != second["dish_id"]
        and first["name"].split(" (")[0].lower() not in second["name"].split(" (")[0].lower()
        and second["name"].split(" (")[0].lower() not in first["name"].split(" (")[0].lower()
        and not any(other["restaurant_id"] == second["restaurant_id"] and other["name"] == first["name"]
                    for other in DISHES)
        and not any(other["restaurant_id"] == first["restaurant_id"] and other["name"] == second["name"]
                    for other in DISHES)
    )
    first, second = pair
    profile_diet = "veg" if first["veg_type"] == second["veg_type"] == "veg" else "nonveg"
    t = token(base, diet=profile_diet)
    message = (f"Add 1 {first['name']} from {first['restaurant']} and "
               f"2 {second['name']} from {second['restaurant']} to my cart.")
    events = chat(base, t, message)
    cart = httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()
    assert {(item["dish_id"], item["quantity"]) for item in cart["items"]} == {
        (first["dish_id"], 1), (second["dish_id"], 2)
    }, events


def test_multi_item_mcp_cart_add_rolls_back_on_invalid_item(srv):
    base = srv[0]
    t = token(base)
    result = mcp(base, t, ("add_to_cart", {"items": [
        {"dish_id": "D0001", "quantity": 1},
        {"dish_id": "missing-dish", "quantity": 1},
    ]}))[0]
    assert result[0] == "error"
    cart = httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()
    assert cart["items"] == []


def test_chat_resolves_reported_dal_makhani_add_request(srv):
    base = srv[0]
    t = token(base)
    events = chat(base, t, "Add 1 Dal Makhani to my cart.")
    tools = [event["tool"] for event in events if event["type"] == "tool_start"]
    assert "search_restaurants" in tools
    assert any(event["type"] == "options" for event in events)
    assert not [event for event in events if event["type"] == "cart"]
    response = "".join(event["text"] for event in events if event["type"] == "token")
    assert "What are you in the mood for?" not in response
    assert "restaurant or size" in response


def test_chat_asks_before_choosing_between_catalog_matches(srv):
    base = srv[0]
    t = token(base)
    initial = mcp(base, t, ("search_restaurants", {"city": "Bengaluru", "limit": 20}))[0][1]
    grouped = {}
    for restaurant in initial["restaurants"]:
        for dish in restaurant["matching_dishes"]:
            grouped.setdefault(dish["name"].split(" (")[0], set()).add(dish["restaurant_id"])
    name = next(name for name, restaurant_ids in grouped.items() if len(restaurant_ids) > 1)
    events = chat(base, t, f"Add 1 {name} to my cart.")
    tools = [event["tool"] for event in events if event["type"] == "tool_start"]
    assert "search_restaurants" in tools
    assert not [event for event in events if event["type"] == "cart"]
    assert any(event["type"] == "options" for event in events)
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["items"] == []


def test_rule_search_distinguishes_negative_and_positive_food_categories(srv):
    base = srv[0]

    def run(message, **profile):
        events = chat(base, token(base, **profile), message)
        search = next(e["input"] for e in events if e["type"] == "tool_start" and e["tool"] == "search_restaurants")
        options = next((e["data"] for e in events if e["type"] == "options"), [])
        return search, options

    search, options = run("No desserts, no snacks.")
    assert search["cuisine"] is None
    assert search["exclude_categories"] == ["desserts", "snacks"]
    assert options and all(d["cuisine"] != "Desserts" for d in options)
    assert all(not any(term in d["name"].lower() for term in ("bhel puri", "dabeli", "medu vada",
                                                               "pani puri", "sprouts chaat", "vada pav"))
               for d in options)

    search, options = run("I want vegetarian dinner, not sweets.")
    assert search["cuisine"] is None
    assert search["veg_only"] is True
    assert search["exclude_categories"] == ["desserts"]
    assert search["course"] == "main"
    assert options and all(
        d["veg_type"] == "veg" and d["cuisine"] != "Desserts"
        and not any(term in d["name"].lower() for term in ("bhel puri", "dabeli", "medu vada",
                                                            "pani puri", "sprouts chaat", "vada pav"))
        for d in options)

    search, options = run("Show me desserts.")
    assert search["cuisine"] == "Desserts"
    assert search["exclude_categories"] == []
    assert options and all(d["cuisine"] == "Desserts" for d in options)

    search, options = run("Vegetarian main course with a maximum total budget of ₹350 including delivery.")
    assert search["veg_only"] is True
    assert search["course"] == "main"
    assert search["max_total"] == 350
    assert options
    assert all(d["veg_type"] == "veg" and d["cuisine"] != "Desserts"
               and d["price"] + d["delivery_fee"] <= 350
               and not any(term in d["name"].lower() for term in ("bhel puri", "dabeli", "medu vada",
                                                                   "pani puri", "sprouts chaat", "vada pav"))
               for d in options)


def test_restaurant_search_enforces_delivery_inclusive_budget(srv):
    base = srv[0]
    t = token(base, diet="veg")
    filters = {"veg_only": True, "course": "main", "exclude_categories": ["desserts", "snacks"]}

    def matching_dishes(max_total=None):
        args = {**filters}
        if max_total is not None:
            args["max_total"] = max_total
        status, result = mcp(base, t, ("search_restaurants", args))[0]
        assert status == "ok"
        return [dish for restaurant in result["restaurants"] for dish in restaurant["matching_dishes"]]

    candidates = matching_dishes()
    assert candidates

    within_budget = candidates[0]
    total = within_budget["price"] + within_budget["delivery_fee"]
    assert any(dish["dish_id"] == within_budget["dish_id"] for dish in matching_dishes(total))

    delivery_exceeds = next(dish for dish in candidates if dish["delivery_fee"] > 0)
    delivery_only_budget = delivery_exceeds["price"]
    assert delivery_exceeds["price"] <= delivery_only_budget < (
        delivery_exceeds["price"] + delivery_exceeds["delivery_fee"])
    assert delivery_exceeds["dish_id"] not in {dish["dish_id"] for dish in matching_dishes(delivery_only_budget)}

    food_price_exceeds = next(dish for dish in candidates if dish["price"] > 1)
    assert food_price_exceeds["dish_id"] not in {
        dish["dish_id"] for dish in matching_dishes(food_price_exceeds["price"] - 1)}
    assert matching_dishes(1) == []


def test_rule_search_maximum_total_budget_filters_all_displayed_options(srv):
    events = chat(srv[0], token(srv[0], diet="veg"),
                  "I want a proper vegetarian main course for dinner. No desserts, no snacks. "
                  "My total budget including delivery is ₹350. Show me the best 5 options.")
    search = next(e["input"] for e in events if e["type"] == "tool_start"
                  and e["tool"] == "search_restaurants")
    options = next((e["data"] for e in events if e["type"] == "options"), [])
    assert search["max_total"] == 350
    assert search["veg_only"] is True and search["course"] == "main"
    assert search["exclude_categories"] == ["desserts", "snacks"]
    assert search["limit"] >= 5
    assert len(options) == 5
    assert all(dish["price"] + dish["delivery_fee"] <= 350 for dish in options)
    assert all(dish["veg_type"] == "veg" and dish["cuisine"] != "Desserts" for dish in options)


def test_hinglish_currency_budget_reaches_authoritative_search(srv):
    events = chat(srv[0], token(srv[0], diet="veg"),
                  "Mujhe vegetarian main course chahiye 300 rupaye ke andar.")
    search = next(e["input"] for e in events if e["type"] == "tool_start"
                  and e["tool"] == "search_restaurants")
    options = next((e["data"] for e in events if e["type"] == "options"), [])
    assert search["max_total"] == 300
    assert search["veg_only"] is True and search["course"] == "main"
    assert options
    assert all(item["veg_type"] == "veg" and item["price"] + item["delivery_fee"] <= 300
               for item in options)


def test_saved_preferences_and_recommendation_history_persist_between_turns(srv):
    base = srv[0]
    t = token(base)
    headers = {"Authorization": f"Bearer {t}"}
    saved = httpx.put(base + "/api/profile", headers=headers,
                      json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 300})
    assert saved.status_code == 200
    assert saved.json()["diet"] == "veg" and saved.json()["allergens"] == ["peanut"]

    first = chat(base, t, "Show me vegetarian main courses under 300.")
    options = next(e["data"] for e in first if e["type"] == "options")
    assert options and all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in options)
    second = chat(base, t, "1")
    assert any(e["type"] == "cart" for e in second)
    assert httpx.get(base + "/api/chat/history", headers=headers).json()[-2]["content"] == "1"
    assert httpx.get(base + "/api/profile", headers=headers).json()["diet"] == "veg"

    assert httpx.delete(base + "/api/chat/history", headers=headers).status_code == 200
    after_new_chat = chat(base, t, "Show me vegetarian main courses under 300.")
    new_options = next(e["data"] for e in after_new_chat if e["type"] == "options")
    assert new_options and all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in new_options)


def test_offer_explains_when_fewer_than_five_options_fit(srv):
    status, result = mcp(srv[0], token(srv[0], diet="veg"), ("search_restaurants", {
        "veg_only": True, "course": "main", "exclude_categories": ["desserts", "snacks"], "limit": 20
    }))[0]
    assert status == "ok"
    candidates = [dish for restaurant in result["restaurants"] for dish in restaurant["matching_dishes"]]
    assert len(candidates) >= 2
    options = candidates[:2]
    total_budget = max(dish["price"] + dish["delivery_fee"] for dish in options)
    events = []

    async def emit(event):
        events.append(event)

    turn = Turn(None, 0, emit)
    turn.state = {"max_total": total_budget}
    turn.requested_option_count = 5
    turn.requested_option_count_explicit = True
    reply = asyncio.run(turn.offer(options, "Here are options:"))
    assert "only 2 of the 5 requested options" in reply
    assert len(events[0]["data"]) == 2


def test_spare_and_restored_confirmations_are_dead(srv):
    base = srv[0]
    t = token(base)
    add = ("add_to_cart", {"dish_id": "D0001"})
    r = mcp(base, t, add, ("preview_order", {}), ("preview_order", {}))
    assert mcp(base, t, ("place_order", {"confirmation_id": r[1][1]["confirmation_id"], "explicit_confirmation": True}))[0][0] == "error"
    mcp(base, t, ("place_order", {"confirmation_id": r[2][1]["confirmation_id"], "explicit_confirmation": True}))
    assert len(orders(base, t)) == 1


def test_large_approval_does_not_carry_over(srv):
    base = srv[0]
    t = token(base)
    add = ("add_to_cart", {"dish_id": "D0001", "quantity": 10})
    mcp(base, t, add, ("preview_order", {}))
    cid = mcp(base, t, ("preview_order", {"confirm_large": True}))[0][1]["confirmation_id"]
    mcp(base, t, ("place_order", {"confirmation_id": cid, "explicit_confirmation": True}))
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


def test_untracked_allergy_persists_across_new_chat(srv):
    base = srv[0]
    t = token(base)
    chat(base, t, "I have a sesame allergy")
    profile = httpx.get(base + "/api/profile", headers={"Authorization": f"Bearer {t}"}).json()
    assert "sesame" in profile["unknown_allergens"]
    httpx.delete(base + "/api/chat/history", headers={"Authorization": f"Bearer {t}"})
    events = chat(base, t, "something vegetarian under 300")
    assert not [e for e in events if e["type"] in ("options", "cart")]
    assert "sesame" in httpx.get(base + "/api/profile", headers={"Authorization": f"Bearer {t}"}).json()["unknown_allergens"]


def test_mcp_place_and_cancel_require_explicit_confirmation(srv):
    base = srv[0]
    t = token(base)
    pre = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))[1][1]
    assert mcp(base, t, ("place_order", {"confirmation_id": pre["confirmation_id"]}))[0][0] == "error"
    status, order = mcp(base, t, ("place_order", {
        "confirmation_id": pre["confirmation_id"], "explicit_confirmation": True
    }))[0]
    assert status == "ok"
    preview = mcp(base, t, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    assert preview["status"] == "CANCELLATION_CONFIRMATION_REQUIRED"
    assert mcp(base, t, ("cancel_order", {
        "order_id": order["order_id"],
        "confirmation_id": preview["confirmation_id"],
        "explicit_confirmation": True
    }))[0][1]["status"] == "CANCELLED"


def test_cancellation_confirmation_unauthorized_expired_replay_and_mismatch(srv):
    base = srv[0]
    owner = token(base)
    other = token(base)
    pre = mcp(base, owner, ("add_to_cart", {"dish_id": "D0001"}),
              ("preview_order", {}))[1][1]
    _, order = mcp(base, owner, ("place_order", {
        "confirmation_id": pre["confirmation_id"], "explicit_confirmation": True
    }))[0]
    cancel_pre = mcp(base, owner, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    cid = cancel_pre["confirmation_id"]
    assert "NOT_FOUND" in mcp(base, other, ("cancel_order", {
        "order_id": order["order_id"]
    }))[0][1]
    assert "INVALID_CANCELLATION_CONFIRMATION" in mcp(base, owner, ("cancel_order", {
        "order_id": "ORD-DOES-NOT-MATCH",
        "confirmation_id": cid,
        "explicit_confirmation": True
    }))[0][1]
    assert mcp(base, owner, ("cancel_order", {
        "order_id": order["order_id"],
        "confirmation_id": cid,
        "explicit_confirmation": True
    }))[0][1]["status"] == "CANCELLED"
    assert "INVALID_CANCELLATION_CONFIRMATION" in mcp(base, owner, ("cancel_order", {
        "order_id": order["order_id"],
        "confirmation_id": cid,
        "explicit_confirmation": True
    }))[0][1]


def test_cancellation_confirmation_expires(srv):
    base, db = srv
    t = token(base)
    pre = mcp(base, t, ("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}))[1][1]
    _, order = mcp(base, t, ("place_order", {
        "confirmation_id": pre["confirmation_id"], "explicit_confirmation": True
    }))[0]
    cancel_pre = mcp(base, t, ("cancel_order", {"order_id": order["order_id"]}))[0][1]
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("update order_confirmations set expires_at=0 where kind='cancel'")
    assert "INVALID_CANCELLATION_CONFIRMATION" in mcp(base, t, ("cancel_order", {
        "order_id": order["order_id"],
        "confirmation_id": cancel_pre["confirmation_id"],
        "explicit_confirmation": True
    }))[0][1]


def test_chat_cancellation_requires_yes(srv):
    base = srv[0]
    t = token(base)
    chat(base, t, "something spicy under 300")
    chat(base, t, "1")
    chat(base, t, "yes")
    assert len(orders(base, t)) == 1
    events = chat(base, t, "cancel my order")
    assert "confirm cancellation" in "".join(e["text"] for e in events if e["type"] == "token").lower()
    assert orders(base, t)[0]["status"] == "PLACED"
    chat(base, t, "yes")
    assert orders(base, t)[0]["status"] == "CANCELLED"


def test_read_only_yes_does_not_place_or_cancel(srv):
    base = srv[0]
    t = token(base)
    chat(base, t, "something spicy under 300")
    chat(base, t, "1")
    chat(base, t, "do not place this order, just information")
    assert orders(base, t) == []
    # The pending order confirmation must be gone after a read-only message.
    chat(base, t, "yes")
    assert orders(base, t) == []


def test_rest_place_and_cancel_require_explicit_confirmation(srv):
    base = srv[0]
    t = token(base)
    headers = {"Authorization": f"Bearer {t}"}
    httpx.post(base + "/api/cart/items", headers=headers,
               json={"dish_id": "D0001"}).raise_for_status()
    pre = httpx.post(base + "/api/orders/preview", headers=headers, json={}).json()
    r = httpx.post(base + "/api/orders/place", headers=headers,
                   json={"confirmation_id": pre["confirmation_id"]})
    assert r.status_code == 422


def test_quantity_respects_stated_budget(srv):
    base = srv[0]
    t = token(base)
    chat(base, t, "order 3 dosas under 400")
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["total"] <= 400
