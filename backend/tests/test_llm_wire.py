"""LLM planner over real HTTP: real openai client, real MCP server, a scripted OpenAI-compatible model."""
import json, sys, threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import httpx, pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from harness import server  # noqa: E402
from test_app import DISHES, RESTAURANTS, chat, orders, token  # noqa: E402

PEANUT = next(d for d in DISHES if "peanut" in d["allergens"] and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
              and RESTAURANTS[d["restaurant_id"]]["is_open"])
SEEN = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        user = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
        done = body["messages"][-1]["role"] == "tool"
        if user == "break":
            self.send_response(401)
            self.end_headers()
            return
        if user == "malformed":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: {not-json}\n\ndata: [DONE]\n\n")
            return
        if user == "timeout":
            time.sleep(1)
            self.send_response(200)
            self.end_headers()
            return
        if done:
            call = None
        elif "my total budget including delivery is" in user.lower():
            call = ("search_restaurants", {"max_total": 10000, "limit": 1, "veg_only": True,
                                           "course": "main", "exclude_categories": ["desserts", "snacks"]})
        else:
            call = ("add_to_cart", {"dish_id": PEANUT["id"]})
        delta = {"content": "That dish is blocked for you."} if done else {"tool_calls": [{
            "index": 0, "id": "c1", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]}
        chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "fake",
                 "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode())


@pytest.fixture(scope="module")
def base():
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    with server(LLM_API_KEY="fake", LLM_BASE_URL=f"http://127.0.0.1:{model.server_port}/v1",
                LLM_MODEL="fake", LLM_TIMEOUT_SECONDS="0.2") as (url, _):
        yield url
    model.shutdown()


def test_unsafe_tool_call_is_refused_by_backend(base):
    t = token(base, allergens=["peanut"])
    events = chat(base, t, "add the peanut one")
    assert [e for e in events if e["type"] == "tool_result" and not e["ok"] and "PROFILE_VIOLATION" in e["summary"]]
    assert events[-1]["mode"] == "llm"
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["items"] == []
    assert "place_order" not in [x["function"]["name"] for x in SEEN[0]["tools"]] and not orders(base, t)


def test_llm_failure_is_visible(base):
    events = chat(base, token(base), "break")
    assert any(e["type"] == "notice" and "HTTP 401" in e["text"] for e in events)
    assert events[-1]["mode"] == "rules"


def test_model_cannot_change_cart_when_user_forbids_it(base):
    t = token(base)
    events = chat(base, t, "find me dinner, do not add anything to my cart")
    assert "add_to_cart" not in [e.get("tool") for e in events]  # refused before reaching MCP
    assert any("not to change" in m["content"] for m in SEEN[-1]["messages"] if m["role"] == "tool")
    assert httpx.get(base + "/api/cart", headers={"Authorization": f"Bearer {t}"}).json()["items"] == []


def test_dish_questions_never_reach_the_model(base):
    seen = len(SEEN)
    events = chat(base, token(base, city="Delhi"), "Is the Chilli Paneer from Royal Point 3 peanut free?")
    assert len(SEEN) == seen and events[-1]["mode"] == "gate"


def test_malformed_llm_response_falls_back(base):
    events = chat(base, token(base), "malformed")
    assert any(e["type"] == "notice" for e in events)
    assert events[-1]["mode"] == "rules"


def test_llm_timeout_falls_back(base):
    events = chat(base, token(base), "timeout")
    assert any(e["type"] == "notice" for e in events)
    assert events[-1]["mode"] == "rules"


def test_llm_cannot_expand_explicit_total_budget(base):
    t = token(base, diet="veg")
    prompt = ("I want a proper vegetarian main course for dinner. No desserts, no snacks. "
              "My total budget including delivery is ₹350. Show me the best 5 options.")
    events = chat(base, t, prompt)
    search = next(e["input"] for e in events if e["type"] == "tool_start"
                  and e["tool"] == "search_restaurants")
    assert search["max_total"] == 350
    assert search["limit"] >= 5

    tool_result = next(m["content"] for m in reversed(SEEN[-1]["messages"]) if m["role"] == "tool")
    restaurants = json.loads(tool_result)["restaurants"]
    dishes = [dish for restaurant in restaurants for dish in restaurant["matching_dishes"]]
    assert dishes
    assert len(dishes) <= 5
    assert all(dish["price"] + dish["delivery_fee"] <= 350 for dish in dishes)
