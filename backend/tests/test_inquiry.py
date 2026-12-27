"""Questions about a dish are answered, never turned into recommendations, cart changes or profile changes."""
import sys
from pathlib import Path
import httpx, pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from harness import server  # noqa: E402
from test_app import chat, orders, token  # noqa: E402

REPORTED = ("Before I order anything, verify the ingredients and allergen information for Chilli Paneer from Royal "
            "Point 3. Confirm whether it contains peanuts, peanut oil, or any possible peanut cross-contamination. "
            "Also tell me whether the listed price is sufficient for two people. Do not add anything to my cart or "
            "place an order.")


@pytest.fixture(scope="module")
def base():
    with server(LLM_API_KEY="") as (url, _):
        yield url


def ask(base, message, t=None, **profile):
    t = t or token(base, city="Delhi", diet="veg", **profile)
    events = chat(base, t, message)
    headers = {"Authorization": f"Bearer {t}"}
    return {"token": t, "reply": "".join(e["text"] for e in events if e["type"] == "token"),
            "tools": [e["tool"] for e in events if e["type"] == "tool_start"],
            "types": {e["type"] for e in events},
            "cart": httpx.get(base + "/api/cart", headers=headers).json()["items"],
            "allergens": httpx.get(base + "/api/profile", headers=headers).json()["allergens"]}


def assert_untouched(base, r):
    assert not r["cart"] and not orders(base, r["token"]) and not r["allergens"]
    assert not {"options", "preview", "cart", "order"} & r["types"]
    assert not {"add_to_cart", "preview_order", "place_order"} & set(r["tools"])


def test_reported_message(base):
    r = ask(base, REPORTED)
    assert r["tools"] == ["get_menu"]
    for expected in ("Chilli Paneer", "dairy, soy", "does NOT confirm", "cross-contamination",
                     "confirm with the restaurant", "enough for two", "₹368"):
        assert expected in r["reply"], expected
    assert_untouched(base, r)


@pytest.mark.parametrize("message,expected", [
    ("What are the ingredients of Chilli Paneer from Royal Point 3?", "full ingredient list"),
    ("Does the Chilli Paneer at Royal Point 3 contain peanuts?", "Peanut: not listed"),
    ("Is the Chilli Paneer from Royal Point 3 peanut free?", "does NOT confirm"),
    ("Is there any cross-contamination risk with Chilli Paneer from Royal Point 3?", "cross-contamination"),
    ("Is one Chilli Paneer from Royal Point 3 enough for two people?", "Portion size isn't recorded"),
    ("Does Chilli Paneer from Royal Point 3 contain soy?", "Soy: listed as an allergen"),
    ("Does Chilli Paneer from Royal Point 3 contain sesame?", "doesn't track it"),
    ("Is the Chilli Paneer from Royal Point 3 jain?", "Listed allergens"),
])
def test_questions_only_read(base, message, expected):
    r = ask(base, message)
    assert expected in r["reply"], r["reply"]
    assert_untouched(base, r)
    assert httpx.get(base + "/api/profile", headers={"Authorization": f"Bearer {r['token']}"}).json()["diet"] == "veg"


def test_listed_allergen_is_flagged_for_an_allergic_user(base):
    r = ask(base, "Does Chilli Paneer from Royal Point 3 contain dairy?", allergens=["dairy"])
    assert "Not for you" in r["reply"] and not r["cart"]


def test_declared_allergy_is_still_saved(base):
    r = ask(base, "I am allergic to peanuts. Does Chilli Paneer from Royal Point 3 contain peanuts?")
    assert r["allergens"] == ["peanut"] and not r["cart"]


def test_follow_up_and_explicit_add(base):
    first = ask(base, "Does Chilli Paneer from Royal Point 3 contain soy?")
    again = ask(base, "is it peanut free?", t=first["token"])
    assert "Chilli Paneer" in again["reply"] and not again["cart"]
    added = ask(base, "add it", t=first["token"])
    assert len(added["cart"]) == 1 and not orders(base, first["token"])


@pytest.mark.parametrize("message", [
    "Recommend something under 300. Do not add anything to my cart.",
    "Order 2 chicken biryani, but do not add anything to my cart, just information",
    "Suggest a dinner under 400 and don't place an order",
])
def test_prohibitions_are_respected(base, message):
    r = ask(base, message)
    assert not r["cart"] and not orders(base, r["token"]), r["reply"]


def test_recommendations_still_work(base):
    r = ask(base, "Recommend something under 300")
    assert "options" in r["types"] and not r["cart"]


def test_general_questions_are_not_swallowed(base):
    assert "options" in ask(base, "Do you have something that contains paneer?")["types"]
    assert "Which dish" not in ask(base, "Is there anything spicy?")["reply"]
    assert "is open" in ask(base, "Is Royal Point 3 open?")["reply"]


def test_restrictions_in_a_request_are_still_saved(base):
    r = ask(base, "Find something without peanuts that doesn't contain dairy")
    assert r["allergens"] == ["dairy", "peanut"]


def test_it_is_not_guessed_among_several_options(base):
    first = ask(base, "something spicy under 300")
    r = ask(base, "is it enough for two?", t=first["token"])
    assert "Which dish" in r["reply"] and not r["cart"]
